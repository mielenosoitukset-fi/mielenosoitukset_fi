package main

// Edge warming for the most-read public pages (see edge_purge.go and
// frontend/src/app/edge-cache.ts).
//
// The site has little traffic, so most visitors arrive after the edge copy of
// a page has expired or been purged and wait for the origin to render it. The
// warmer asks the edge for a few fixed public pages just after each copy
// expires, and again shortly after a change purged them, so the next visitor
// gets the stored copy.
//
// It only reads pages through the public address, like an anonymous visitor
// without cookies: it can only make the edge store what the React host already
// marks as cacheable for everyone. It never purges and never extends a copy's
// lifetime; the purge and the lifetime cap stay the only staleness bounds.
//
// Off unless EDGE_WARM_ENABLED=on. It backs off on any answer that is not a
// plain 200, and for longer on 403, 429 or an edge challenge, so it never
// competes with edge protection.

import (
	"context"
	"io"
	"log/slog"
	"math/rand/v2"
	"net/http"
	"net/url"
	"os"
	"strconv"
	"strings"
	"time"
)

// edgeWarmPaths are the public pages most visitors open first. Every one is
// marked cacheable by the React host (frontend/src/app/edge-cache.ts).
var edgeWarmPaths = []string{"/", "/demonstrations", "/mielenosoitukset-tanaan", "/cities"}

const (
	// The edge lifetime the host gives a page (EDGE_TTL_MAX_SECONDS); a copy
	// may expire sooner near Helsinki midnight, then the next round refills it.
	edgeWarmTTL = 300 * time.Second
	// Asked this long after the copy expires, so the request does not land on
	// the still-valid copy.
	edgeWarmSlack   = 2 * time.Second
	edgeWarmMinWait = 10 * time.Second
	// After a change: once the purger's repeat has run, even when the first
	// purge waited for the broad-purge spacing.
	edgeWarmAfterChange = edgeBroadPurgeSpacing + edgeRepurgeAfter + 10*time.Second
	// An answer that is not a stored or storable 200: try again much later.
	edgeWarmBackoff = 10 * time.Minute
	// 403, 429 or an edge challenge: leave the edge alone for longer.
	edgeWarmProtectedBackoff = 30 * time.Minute
	edgeWarmTimeout          = 10 * time.Second
	edgeWarmBodyLimit        = 2 << 20
	edgeWarmUserAgent        = "mielenosoitukset-edge-warm/1"
)

type edgeWarmer struct {
	client *http.Client
	pages  []string
	// afterChange is edgeWarmAfterChange; tests shorten it.
	afterChange time.Duration
	// wakes holds one buffered channel per page loop, so a change that comes
	// while a loop is busy is kept, not lost.
	wakes []chan struct{}
}

// newEdgeWarmer returns nil unless enabled with an absolute https origin (the
// purger's first front page URL, so a test host never warms production); a nil
// warmer ignores every call.
func newEdgeWarmer(enabled bool, origin string) *edgeWarmer {
	if !enabled {
		return nil
	}
	base, err := url.Parse(origin)
	if err != nil || base.Scheme != "https" || base.Host == "" || base.User != nil {
		slog.Error("edge warm: EDGE_WARM_ENABLED is on but there is no https front page URL; warming stays off")
		return nil
	}
	w := &edgeWarmer{
		client: &http.Client{
			Timeout: edgeWarmTimeout,
			// A redirect means the page is not what the edge stores; do not follow it.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		afterChange: edgeWarmAfterChange,
	}
	for _, path := range edgeWarmPaths {
		w.pages = append(w.pages, base.Scheme+"://"+base.Host+path)
		w.wakes = append(w.wakes, make(chan struct{}, 1))
	}
	slog.Info("edge warm: on", "pages", len(w.pages))
	return w
}

func edgeWarmEnabledFromEnv() bool { return os.Getenv("EDGE_WARM_ENABLED") == "on" }

// run starts one loop per page; they stop when ctx ends.
func (w *edgeWarmer) run(ctx context.Context) {
	if w == nil {
		return
	}
	for i, page := range w.pages {
		// Spread the first requests so the pages are not all asked at once.
		go w.loop(ctx, page, time.Duration(i)*3*time.Second, w.wakes[i])
	}
}

// contentChanged re-warms every page once the purge for a change has run. It
// never blocks: a loop that already has a change pending keeps that one.
func (w *edgeWarmer) contentChanged() {
	if w == nil {
		return
	}
	for _, wake := range w.wakes {
		select {
		case wake <- struct{}{}:
		default:
		}
	}
}

// loop asks for one page when its edge copy expires (next) and once after each
// change (rewarm). Neither may come before a back-off ends (floor), so a change
// never overrides a 403, 429 or challenge back-off.
func (w *edgeWarmer) loop(ctx context.Context, page string, wait time.Duration, wake <-chan struct{}) {
	next := time.Now().Add(wait)
	var rewarm, floor time.Time
	for {
		target := next
		if !rewarm.IsZero() && rewarm.Before(target) {
			target = rewarm
		}
		if target.Before(floor) {
			target = floor
		}
		timer := time.NewTimer(time.Until(target))
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-wake:
			timer.Stop()
			// The latest change decides; expiry warming goes on meanwhile.
			rewarm = time.Now().Add(w.afterChange)
			continue
		case <-timer.C:
		}
		started := time.Now()
		after := w.warm(ctx, page)
		next = time.Now().Add(after)
		if !rewarm.IsZero() && !rewarm.After(started) {
			rewarm = time.Time{}
		}
		floor = time.Time{}
		if after >= edgeWarmBackoff {
			floor = next
		}
	}
}

// warm asks for one page and returns how long to wait before the next request.
func (w *edgeWarmer) warm(ctx context.Context, page string) time.Duration {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, page, nil)
	if err != nil {
		return edgeWarmBackoff
	}
	request.Header.Set("User-Agent", edgeWarmUserAgent)
	request.Header.Set("Accept", "text/html")
	response, err := w.client.Do(request)
	if err != nil {
		if ctx.Err() == nil {
			slog.Warn("edge warm: request failed", "page", page)
		}
		return edgeWarmBackoff
	}
	_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, edgeWarmBodyLimit))
	response.Body.Close()
	return edgeWarmNext(response.StatusCode, response.Header)
}

// edgeWarmNext decides the wait after one answer: just past the copy's expiry
// when the edge stored it, a long back-off otherwise.
func edgeWarmNext(status int, header http.Header) time.Duration {
	if status == http.StatusForbidden || status == http.StatusTooManyRequests || header.Get("Cf-Mitigated") != "" {
		return edgeWarmProtectedBackoff
	}
	if status != http.StatusOK {
		return edgeWarmBackoff
	}
	switch strings.ToUpper(header.Get("Cf-Cache-Status")) {
	case "HIT", "MISS", "EXPIRED", "REVALIDATED", "UPDATING", "STALE":
	default:
		// BYPASS, DYNAMIC or none: the edge does not store this page now.
		return edgeWarmBackoff
	}
	age, err := strconv.Atoi(strings.TrimSpace(header.Get("Age")))
	if err != nil || age < 0 {
		age = 0
	}
	wait := edgeWarmTTL - time.Duration(age)*time.Second + edgeWarmSlack
	if wait < edgeWarmMinWait {
		wait = edgeWarmMinWait
	}
	if wait > edgeWarmTTL+edgeWarmSlack {
		wait = edgeWarmTTL + edgeWarmSlack
	}
	// Up to a second of jitter, so the loops drift apart.
	return wait + time.Duration(rand.IntN(1000))*time.Millisecond
}

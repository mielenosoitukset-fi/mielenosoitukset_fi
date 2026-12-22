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
	"os"
	"strconv"
	"strings"
	"sync"
	"time"
)

// edgeWarmPages are the public pages most visitors open first. Every one is
// marked cacheable by the React host (frontend/src/app/edge-cache.ts).
var edgeWarmPages = []string{
	"https://mielenosoitukset.fi/",
	"https://mielenosoitukset.fi/demonstrations",
	"https://mielenosoitukset.fi/mielenosoitukset-tanaan",
	"https://mielenosoitukset.fi/cities",
}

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
	// changed wakes every page loop after a purge.
	mu      sync.Mutex
	changed chan struct{}
}

// newEdgeWarmer returns nil unless EDGE_WARM_ENABLED=on; a nil warmer ignores every call.
func newEdgeWarmer(enabled bool) *edgeWarmer {
	if !enabled {
		return nil
	}
	slog.Info("edge warm: on", "pages", len(edgeWarmPages))
	return &edgeWarmer{
		client: &http.Client{
			Timeout: edgeWarmTimeout,
			// A redirect means the page is not what the edge stores; do not follow it.
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		pages:   edgeWarmPages,
		changed: make(chan struct{}),
	}
}

func edgeWarmEnabledFromEnv() bool { return os.Getenv("EDGE_WARM_ENABLED") == "on" }

// run starts one loop per page; they stop when ctx ends.
func (w *edgeWarmer) run(ctx context.Context) {
	if w == nil {
		return
	}
	for i, page := range w.pages {
		// Spread the first requests so the pages are not all asked at once.
		go w.loop(ctx, page, time.Duration(i)*3*time.Second)
	}
}

// contentChanged re-warms every page once the purge for a change has run.
func (w *edgeWarmer) contentChanged() {
	if w == nil {
		return
	}
	w.mu.Lock()
	close(w.changed)
	w.changed = make(chan struct{})
	w.mu.Unlock()
}

func (w *edgeWarmer) changedSignal() <-chan struct{} {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.changed
}

func (w *edgeWarmer) loop(ctx context.Context, page string, wait time.Duration) {
	due := time.Now().Add(wait)
	for {
		changed := w.changedSignal()
		timer := time.NewTimer(time.Until(due))
		select {
		case <-ctx.Done():
			timer.Stop()
			return
		case <-changed:
			timer.Stop()
			// A change only brings the next request forward, so a stream of
			// changes cannot postpone it forever.
			if soon := time.Now().Add(edgeWarmAfterChange); soon.Before(due) {
				due = soon
			}
			continue
		case <-timer.C:
		}
		due = time.Now().Add(w.warm(ctx, page))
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

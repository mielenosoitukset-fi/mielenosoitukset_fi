package main

// Cloudflare purge for edge-cached public HTML
// (docs/performance/velocity/html-edge-cache.md).
//
// The React host may mark anonymous public pages cacheable at the edge with
// Cache-Tag values: `html` on every page, `html-events` on pages that show
// events (home, lists, today, calendar, cities, organizations, details) and
// `html-demo-<id>` on a detail page. This purger removes them when content
// changes: a cancellation, request or restore (the invalidate route), any
// demonstration change the cache watch sees, a lockdown (all HTML plus the
// front page URLs) and a deploy (all HTML, through the loopback trigger). It
// never purges the whole zone: that would also empty long-lived caches of
// other hosts in the zone, such as images.
//
// The front page URLs are purged by URL as well as by tag because an older
// cache rule may store the front page without the host's Cache-Tag.
//
// Off unless EDGE_PURGE_ENABLED=on with CLOUDFLARE_ZONE_ID and
// CLOUDFLARE_PURGE_TOKEN (a token with only Zone > Cache Purge on this zone).
// Purges are coalesced, broad tag purges are spaced, failures retry with
// backoff, and every purge is repeated once after the host's own caches have
// expired, so a refill raced with the first purge cannot outlive the bound.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/url"
	"os"
	"sort"
	"strings"
	"sync"
	"time"
)

const (
	edgePurgeDebounce     = 2 * time.Second
	edgeBroadPurgeSpacing = 30 * time.Second
	// Longer than the React host's longest in-process cache (60 s), so the
	// repeat cannot be refilled from a copy that predates the change.
	edgeRepurgeAfter    = 65 * time.Second
	edgePurgeTagsPerAPI = 30
	edgePurgeTimeout    = 10 * time.Second
)

var edgePurgeRetries = []time.Duration{time.Second, 4 * time.Second, 15 * time.Second}

// Tags whose purge empties many pages, spaced by edgeBroadPurgeSpacing.
var edgeBroadTags = map[string]bool{"html": true, "html-events": true}

type edgePurgeConfig struct {
	Enabled      bool
	Zone         string
	Token        string
	APIBase      string
	HostClearURL string
	// FrontURLs are purged by URL on a lockdown (EDGE_PURGE_FRONT_URLS,
	// comma separated absolute https URLs).
	FrontURLs []string
}

const defaultEdgeFrontURLs = "https://mielenosoitukset.fi/,https://www.mielenosoitukset.fi/"

// edgeFrontURLs keeps only absolute https URLs; anything else is dropped.
func edgeFrontURLs(value string) []string {
	urls := []string{}
	for _, raw := range strings.Split(value, ",") {
		raw = strings.TrimSpace(raw)
		parsed, err := url.Parse(raw)
		if err != nil || parsed.Scheme != "https" || parsed.Host == "" || parsed.User != nil {
			if raw != "" {
				slog.Warn("edge purge: ignoring a front page URL that is not absolute https")
			}
			continue
		}
		urls = append(urls, parsed.String())
	}
	return urls
}

func edgePurgeConfigFromEnv() edgePurgeConfig {
	return edgePurgeConfig{
		Enabled:      os.Getenv("EDGE_PURGE_ENABLED") == "on",
		Zone:         strings.TrimSpace(os.Getenv("CLOUDFLARE_ZONE_ID")),
		Token:        strings.TrimSpace(os.Getenv("CLOUDFLARE_PURGE_TOKEN")),
		APIBase:      env("CLOUDFLARE_API_BASE", "https://api.cloudflare.com/client/v4"),
		HostClearURL: env("PUBLIC_HOST_CACHE_CLEAR_URL", "http://127.0.0.1:8090/internal/cache/clear"),
		FrontURLs:    edgeFrontURLs(env("EDGE_PURGE_FRONT_URLS", defaultEdgeFrontURLs)),
	}
}

type edgePurgeBatch struct {
	tags   map[string]bool
	files  map[string]bool
	repeat bool
}

type edgePurger struct {
	cfg    edgePurgeConfig
	client *http.Client
	after  func(time.Duration, func())
	now    func() time.Time
	sleep  func(time.Duration)

	mu         sync.Mutex
	pending    edgePurgeBatch
	repeats    edgePurgeBatch
	scheduled  bool
	lastBroad  time.Time
	lastOK     time.Time
	failures   int
	inProgress sync.Mutex
}

// newEdgePurger returns nil when purging is off or incomplete; a nil purger
// ignores every call.
func newEdgePurger(cfg edgePurgeConfig) *edgePurger {
	if !cfg.Enabled {
		return nil
	}
	if cfg.Zone == "" || cfg.Token == "" || !edgePurgeAPIBaseAllowed(cfg.APIBase) {
		slog.Error("edge purge: EDGE_PURGE_ENABLED is on but the zone, token or API base is missing; purging stays off")
		return nil
	}
	slog.Info("edge purge: on", "tags_per_request", edgePurgeTagsPerAPI, "repeat_after", edgeRepurgeAfter.String())
	return &edgePurger{
		cfg:    cfg,
		client: &http.Client{Timeout: edgePurgeTimeout},
		after:  func(d time.Duration, f func()) { time.AfterFunc(d, f) },
		now:    time.Now,
		sleep:  time.Sleep,
	}
}

// edgePurgeAPIBaseAllowed accepts HTTPS, or plain HTTP only to the exact
// loopback address (tests). A prefix check would also pass a host such as
// 127.0.0.1.example.net and send the token over plain HTTP.
func edgePurgeAPIBaseAllowed(base string) bool {
	parsed, err := url.Parse(base)
	if err != nil || parsed.Host == "" || parsed.User != nil {
		return false
	}
	return parsed.Scheme == "https" || parsed.Scheme == "http" && parsed.Hostname() == "127.0.0.1"
}

func (p *edgePurger) purgeTags(tags ...string) {
	if p == nil {
		return
	}
	p.enqueue(edgePurgeBatch{tags: setOf(tags)}, false)
}

// purgeLockdown empties every marked page (tag html) and the front page by
// URL. It never purges the whole zone.
func (p *edgePurger) purgeLockdown() {
	if p == nil {
		return
	}
	p.enqueue(edgePurgeBatch{tags: setOf([]string{"html"}), files: setOf(p.cfg.FrontURLs)}, false)
}

func setOf(values []string) map[string]bool {
	set := map[string]bool{}
	for _, value := range values {
		if value = strings.TrimSpace(value); value != "" {
			set[value] = true
		}
	}
	return set
}

func (b edgePurgeBatch) empty() bool { return len(b.tags) == 0 && len(b.files) == 0 }

func (b edgePurgeBatch) broad() bool {
	for tag := range b.tags {
		if edgeBroadTags[tag] {
			return true
		}
	}
	return false
}

func mergeBatch(into *edgePurgeBatch, from edgePurgeBatch) {
	if into.tags == nil {
		into.tags = map[string]bool{}
	}
	if into.files == nil {
		into.files = map[string]bool{}
	}
	for tag := range from.tags {
		into.tags[tag] = true
	}
	for file := range from.files {
		into.files[file] = true
	}
}

func (p *edgePurger) enqueue(batch edgePurgeBatch, repeat bool) {
	if batch.empty() {
		return
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	if repeat {
		mergeBatch(&p.repeats, batch)
	} else {
		mergeBatch(&p.pending, batch)
	}
	if p.scheduled {
		return
	}
	p.scheduled = true
	delay := edgePurgeDebounce
	if batch.broad() && !p.lastBroad.IsZero() {
		if wait := p.lastBroad.Add(edgeBroadPurgeSpacing).Sub(p.now()); wait > delay {
			delay = wait
		}
	}
	p.after(delay, p.flush)
}

// flush sends what has accumulated: fresh changes first clear the host's own
// caches, then purge, then schedule one repeat.
func (p *edgePurger) flush() {
	p.inProgress.Lock()
	defer p.inProgress.Unlock()
	p.mu.Lock()
	fresh, repeat := p.pending, p.repeats
	p.pending, p.repeats, p.scheduled = edgePurgeBatch{}, edgePurgeBatch{}, false
	batch := edgePurgeBatch{}
	mergeBatch(&batch, fresh)
	mergeBatch(&batch, repeat)
	if batch.broad() {
		p.lastBroad = p.now()
	}
	p.mu.Unlock()
	if batch.empty() {
		return
	}
	p.clearHost()
	err := p.sendWithRetry(batch)
	p.mu.Lock()
	if err == nil {
		p.lastOK, p.failures = p.now(), 0
	} else {
		p.failures++
	}
	failures := p.failures
	p.mu.Unlock()
	if err != nil {
		// The page lifetimes still bound staleness; see the design document.
		slog.Error("edge purge failed; edge copies expire with their lifetime", "consecutive_failures", failures, "tags", len(batch.tags), "files", len(batch.files))
	}
	if !fresh.empty() {
		p.after(edgeRepurgeAfter, func() { p.enqueue(fresh, true) })
	}
}

func (p *edgePurger) clearHost() {
	if p.cfg.HostClearURL == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, p.cfg.HostClearURL, nil)
	if err != nil {
		return
	}
	response, err := p.client.Do(request)
	if err != nil {
		slog.Warn("edge purge: host cache clear failed")
		return
	}
	_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 4096))
	response.Body.Close()
	if response.StatusCode != http.StatusOK {
		slog.Warn("edge purge: host cache clear refused", "status", response.StatusCode)
	}
}

func (p *edgePurger) sendWithRetry(batch edgePurgeBatch) error {
	err := p.send(batch)
	for _, wait := range edgePurgeRetries {
		if err == nil {
			return nil
		}
		p.sleep(wait)
		err = p.send(batch)
	}
	return err
}

// edgePurgeBodies splits a batch into Cloudflare API bodies: tags and URLs
// go in separate requests, at most edgePurgeTagsPerAPI values each.
func edgePurgeBodies(batch edgePurgeBatch) []map[string]any {
	bodies := []map[string]any{}
	for _, kind := range []struct {
		key    string
		values map[string]bool
	}{{"tags", batch.tags}, {"files", batch.files}} {
		values := make([]string, 0, len(kind.values))
		for value := range kind.values {
			values = append(values, value)
		}
		sort.Strings(values)
		for start := 0; start < len(values); start += edgePurgeTagsPerAPI {
			end := min(start+edgePurgeTagsPerAPI, len(values))
			bodies = append(bodies, map[string]any{kind.key: values[start:end]})
		}
	}
	return bodies
}

func (p *edgePurger) send(batch edgePurgeBatch) error {
	for _, body := range edgePurgeBodies(batch) {
		data, _ := json.Marshal(body)
		ctx, cancel := context.WithTimeout(context.Background(), edgePurgeTimeout)
		request, err := http.NewRequestWithContext(ctx, http.MethodPost,
			strings.TrimRight(p.cfg.APIBase, "/")+"/zones/"+p.cfg.Zone+"/purge_cache", bytes.NewReader(data))
		if err != nil {
			cancel()
			return err
		}
		request.Header.Set("Authorization", "Bearer "+p.cfg.Token)
		request.Header.Set("Content-Type", "application/json")
		response, err := p.client.Do(request)
		if err != nil {
			cancel()
			return errors.New("purge request failed")
		}
		var result struct {
			Success bool `json:"success"`
		}
		decodeErr := json.NewDecoder(io.LimitReader(response.Body, 64*1024)).Decode(&result)
		response.Body.Close()
		cancel()
		if response.StatusCode != http.StatusOK || decodeErr != nil || !result.Success {
			return fmt.Errorf("purge refused with status %d", response.StatusCode)
		}
	}
	return nil
}

// edgePurgeTriggerPath lets the deploy purge all HTML after a release, so no
// cached page points at assets that are gone. Loopback only (not proxied) and
// guarded by the same token as the invalidate route.
const edgePurgeTriggerPath = "/internal/cache/edge-purge"

func edgePurgeTriggerHandler(next http.Handler, token string, purger *edgePurger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != edgePurgeTriggerPath {
			next.ServeHTTP(w, r)
			return
		}
		if token == "" {
			writeError(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodPost {
			w.Header().Set("Allow", "POST")
			writeError(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		if !validCacheToken(r.Header.Get("X-Cache-Token"), token) {
			writeError(w, http.StatusForbidden, "forbidden")
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		purger.purgeTags("html")
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "scheduled": purger != nil})
	})
}

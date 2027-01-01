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
//
// Urgent purges (an explicit change reported by Flask: cancel, restore, edit,
// move, publish, unpublish, takedown, merge; and a lockdown) skip the debounce
// and the broad spacing and go out within edgeUrgentDebounce. Every request,
// urgent or not, spends a token from a local budget kept below Cloudflare's
// purge limit (per account, shared by every zone on the same plan). With the
// budget spent, work waits for the next token instead of being refused. A 429
// answer is not retried at once: the batch is queued again after Retry-After.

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
	"strconv"
	"strings"
	"sync"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

const (
	edgePurgeDebounce     = 2 * time.Second
	edgeBroadPurgeSpacing = 30 * time.Second
	// Longer than the React host's longest in-process cache (60 s), so the
	// repeat cannot be refilled from a copy that predates the change.
	edgeRepurgeAfter = 65 * time.Second
	// A purge that still fails after its quick retries is tried again this
	// often, with one round per try, until edgePurgeGiveUpAfter has passed since
	// the change: by then every copy from before it has expired by itself
	// (EDGE_TTL_MAX_SECONDS in frontend/src/app/edge-cache.ts plus the host's
	// 60 s, and a margin). The interval keeps the retries within the budget.
	edgeFailedPurgeRetryAfter = time.Minute
	edgePurgeGiveUpAfter      = 7 * time.Minute
	edgePurgeTagsPerAPI       = 30
	edgePurgeTimeout          = 10 * time.Second
	// Just longer than listsChangedDelay, so the invalidate route's list
	// reload has started before the purge lets the edge refill.
	edgeUrgentDebounce = 1500 * time.Millisecond
	// Local purge budget: a burst of edgeBudgetBurst requests, then one per
	// edgeBudgetRefill, below the plan's purge limit so a purge from another
	// zone of the account still has room.
	edgeBudgetBurst  = 10
	edgeBudgetRefill = 15 * time.Second
	// Wait after a 429 without a usable Retry-After.
	edgeRateLimitedWait = time.Minute
	// More changed detail pages than this at once are purged through their
	// shared tag html-events (every detail page carries it) in one request.
	edgeDetailTagLimit = edgePurgeTagsPerAPI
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
	urgent bool
	// giveUp is when a failing purge of this batch stops being retried.
	giveUp time.Time
}

type edgePurger struct {
	cfg    edgePurgeConfig
	client *http.Client
	after  func(time.Duration, func())
	now    func() time.Time
	sleep  func(time.Duration)

	mu      sync.Mutex
	pending edgePurgeBatch
	repeats edgePurgeBatch
	// deadline is when the earliest scheduled flush runs (zero: none). A timer
	// whose time is not the deadline has been superseded and does nothing.
	deadline   time.Time
	tokens     float64 // may go below zero: requests already sent on credit
	refilledAt time.Time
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
		tokens: edgeBudgetBurst,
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

// purgeUrgent purges without the debounce or the broad spacing, for explicit
// changes a visitor must not see late, a cancellation above all.
func (p *edgePurger) purgeUrgent(tags ...string) {
	if p == nil {
		return
	}
	p.enqueue(edgePurgeBatch{tags: setOf(tags), urgent: true}, false)
}

// purgeDemonstrations purges every list and the detail pages of the given
// demonstrations. Past edgeDetailTagLimit ids it purges html-events alone,
// which every detail page also carries, so one request still covers them all.
func (p *edgePurger) purgeDemonstrations(ids []bson.ObjectID) {
	if p == nil {
		return
	}
	tags := []string{"html-events"}
	if len(ids) <= edgeDetailTagLimit {
		for _, id := range ids {
			tags = append(tags, "html-demo-"+id.Hex())
		}
	}
	p.purgeTags(tags...)
}

// invalidatePurgeHook is the invalidate route's purge: an explicit change
// from Flask (cancel, restore, edit, move, publish, unpublish, take-down,
// merge) purges the page and every list urgently.
func invalidatePurgeHook(p *edgePurger) func(bson.ObjectID) {
	return func(id bson.ObjectID) { p.purgeUrgent("html-demo-"+id.Hex(), "html-events") }
}

// purgeLockdown empties every marked page (tag html) and the front page by
// URL, urgently. It never purges the whole zone.
func (p *edgePurger) purgeLockdown() {
	if p == nil {
		return
	}
	p.enqueue(edgePurgeBatch{tags: setOf([]string{"html"}), files: setOf(p.cfg.FrontURLs), urgent: true}, false)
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
	into.urgent = into.urgent || from.urgent
	if from.giveUp.After(into.giveUp) {
		into.giveUp = from.giveUp
	}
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
		batch.urgent = false
		mergeBatch(&p.repeats, batch)
	} else {
		batch.giveUp = p.now().Add(edgePurgeGiveUpAfter)
		mergeBatch(&p.pending, batch)
	}
	debounce := edgePurgeDebounce
	if p.pending.urgent {
		debounce = edgeUrgentDebounce
	}
	p.scheduleLocked(max(debounce, p.holdLocked()))
}

func (p *edgePurger) queuedLocked() edgePurgeBatch {
	queued := edgePurgeBatch{}
	mergeBatch(&queued, p.pending)
	mergeBatch(&queued, p.repeats)
	return queued
}

// holdLocked is how long queued work must still wait apart from its debounce:
// for a budget token, and for the broad spacing unless it is urgent.
func (p *edgePurger) holdLocked() time.Duration {
	wait := p.budgetWaitLocked()
	queued := p.queuedLocked()
	if !queued.urgent && queued.broad() && !p.lastBroad.IsZero() {
		wait = max(wait, p.lastBroad.Add(edgeBroadPurgeSpacing).Sub(p.now()))
	}
	return wait
}

// scheduleLocked makes sure a flush runs within delay. An earlier flush
// already scheduled is kept; a later one is superseded by this one.
func (p *edgePurger) scheduleLocked(delay time.Duration) {
	at := p.now().Add(delay)
	if !p.deadline.IsZero() && !at.Before(p.deadline) {
		return
	}
	p.deadline = at
	p.after(delay, func() { p.flushAt(at) })
}

// refillLocked adds the tokens earned since the last refill, up to the burst.
func (p *edgePurger) refillLocked() {
	now := p.now()
	if p.refilledAt.IsZero() || now.Before(p.refilledAt) {
		if p.refilledAt.IsZero() {
			p.refilledAt = now
		}
		return
	}
	p.tokens = min(float64(edgeBudgetBurst), p.tokens+float64(now.Sub(p.refilledAt))/float64(edgeBudgetRefill))
	p.refilledAt = now
}

// budgetWaitLocked is how long until one token is available.
func (p *edgePurger) budgetWaitLocked() time.Duration {
	p.refillLocked()
	if p.tokens >= 1 {
		return 0
	}
	wait := time.Duration((1 - p.tokens) * float64(edgeBudgetRefill))
	if p.now().Before(p.refilledAt) { // a 429 pushed the refill into the future
		wait += p.refilledAt.Sub(p.now())
	}
	return wait
}

// spend takes one token per request. The balance may go below zero
// (a batch is never split): later work then waits longer.
func (p *edgePurger) spend() {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.refillLocked()
	p.tokens--
}

// flushAt runs the flush scheduled for at, unless an earlier one replaced it.
func (p *edgePurger) flushAt(at time.Time) {
	p.mu.Lock()
	if !p.deadline.Equal(at) {
		p.mu.Unlock()
		return
	}
	p.deadline = time.Time{}
	p.mu.Unlock()
	p.flush()
}

// flush sends what has accumulated: fresh changes first clear the host's own
// caches, then purge, then schedule one repeat. Work that may not go yet (no
// budget token, or the broad spacing) is scheduled again instead.
func (p *edgePurger) flush() {
	p.inProgress.Lock()
	defer p.inProgress.Unlock()
	p.mu.Lock()
	if hold := p.holdLocked(); hold > 0 {
		if !p.queuedLocked().empty() {
			p.scheduleLocked(hold)
		}
		p.mu.Unlock()
		return
	}
	fresh, repeat := p.pending, p.repeats
	p.pending, p.repeats = edgePurgeBatch{}, edgePurgeBatch{}
	batch := edgePurgeBatch{}
	mergeBatch(&batch, fresh)
	mergeBatch(&batch, repeat)
	collapseDetailTags(&batch)
	if batch.broad() {
		p.lastBroad = p.now()
	}
	p.mu.Unlock()
	if batch.empty() {
		return
	}
	p.clearHost()
	err := p.sendWithRetry(batch)
	var limited *edgeRateLimited
	p.mu.Lock()
	switch {
	case err == nil:
		p.lastOK, p.failures = p.now(), 0
	case errors.As(err, &limited):
		// Nothing more goes out until Cloudflare's wait is over: the next
		// token is earned when it ends (at least one refill from now).
		p.tokens = 0
		p.refilledAt = p.now().Add(limited.wait - edgeBudgetRefill)
		p.failures++
	default:
		p.failures++
	}
	failures := p.failures
	p.mu.Unlock()
	switch {
	case limited != nil:
		// Queued again (as a repeat, so it does not start another repeat
		// chain); the edge lifetime still bounds staleness meanwhile.
		slog.Warn("edge purge rate limited; queued again", "wait", limited.wait.String(), "consecutive_failures", failures)
		p.enqueue(batch, true)
	case err != nil:
		// The page lifetimes still bound staleness; see the design document.
		// Until they have passed, keep trying: a recovered purge ends it sooner.
		retry := p.now().Add(edgeFailedPurgeRetryAfter).Before(batch.giveUp)
		slog.Error("edge purge failed; edge copies expire with their lifetime", "consecutive_failures", failures, "tags", len(batch.tags), "files", len(batch.files), "retry", retry)
		if retry {
			p.after(edgeFailedPurgeRetryAfter, func() { p.enqueue(batch, true) })
		}
	}
	if !fresh.empty() {
		p.after(edgeRepurgeAfter, func() { p.enqueue(fresh, true) })
	}
}

// collapseDetailTags drops the html-demo-* tags of a batch that also purges
// html-events (or html) when there are more than edgeDetailTagLimit of them:
// every detail page carries html-events, so nothing is missed, and a bulk
// change (merge, series update) costs one request instead of one per 30
// pages, leaving the budget for the next cancellation.
func collapseDetailTags(batch *edgePurgeBatch) {
	if !batch.tags["html-events"] && !batch.tags["html"] {
		return
	}
	details := 0
	for tag := range batch.tags {
		if strings.HasPrefix(tag, "html-demo-") {
			details++
		}
	}
	if details <= edgeDetailTagLimit {
		return
	}
	for tag := range batch.tags {
		if strings.HasPrefix(tag, "html-demo-") {
			delete(batch.tags, tag)
		}
	}
}

// edgeRateLimited is a 429 from Cloudflare: wait before sending anything.
type edgeRateLimited struct{ wait time.Duration }

func (e *edgeRateLimited) Error() string { return "purge rate limited" }

// retryAfter reads a Retry-After header in seconds; anything else gives the
// default wait. The wait is kept between 1 s and 10 minutes.
func retryAfter(value string) time.Duration {
	seconds, err := strconv.Atoi(strings.TrimSpace(value))
	if err != nil || seconds < 1 {
		return edgeRateLimitedWait
	}
	return min(time.Duration(seconds)*time.Second, 10*time.Minute)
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
		var limited *edgeRateLimited
		if err == nil || errors.As(err, &limited) {
			return err // a 429 is never retried at once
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
		p.spend()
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
		if response.StatusCode == http.StatusTooManyRequests {
			return &edgeRateLimited{wait: retryAfter(response.Header.Get("Retry-After"))}
		}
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

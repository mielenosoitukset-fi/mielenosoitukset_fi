package main

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

type purgeRecorder struct {
	mu     sync.Mutex
	events []string
	fail   int
	// failStatus answers a failing request (default 500); retryAfter goes with it.
	failStatus int
	retryAfter string
}

func (r *purgeRecorder) add(event string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.events = append(r.events, event)
}

func (r *purgeRecorder) list() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]string{}, r.events...)
}

// testPurger runs against a fake Cloudflare API and host, with a manual clock
// and scheduler: scheduled holds the pending timers in order.
type testPurger struct {
	*edgePurger
	recorder  *purgeRecorder
	clock     time.Time
	scheduled []scheduledCall
	slept     []time.Duration
}

type scheduledCall struct {
	delay time.Duration
	run   func()
}

func newTestPurger(t *testing.T) *testPurger {
	t.Helper()
	recorder := &purgeRecorder{}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.URL.Path == "/internal/cache/clear":
			recorder.add("host-clear")
			w.WriteHeader(http.StatusOK)
		case strings.HasSuffix(r.URL.Path, "/zones/zone-1/purge_cache"):
			if r.Header.Get("Authorization") != "Bearer purge-token" || r.Method != http.MethodPost {
				t.Errorf("bad purge request: %s %s", r.Method, r.Header.Get("Authorization"))
			}
			body, _ := io.ReadAll(r.Body)
			recorder.add("purge " + string(body))
			recorder.mu.Lock()
			failing := recorder.fail > 0
			if failing {
				recorder.fail--
			}
			recorder.mu.Unlock()
			if failing {
				recorder.mu.Lock()
				status, retry := recorder.failStatus, recorder.retryAfter
				recorder.mu.Unlock()
				if status == 0 {
					status = http.StatusInternalServerError
				}
				if retry != "" {
					w.Header().Set("Retry-After", retry)
				}
				w.WriteHeader(status)
				_, _ = w.Write([]byte(`{"success":false}`))
				return
			}
			_, _ = w.Write([]byte(`{"success":true}`))
		default:
			t.Errorf("unexpected request %s", r.URL.Path)
		}
	}))
	t.Cleanup(server.Close)
	purger := newEdgePurger(edgePurgeConfig{Enabled: true, Zone: "zone-1", Token: "purge-token",
		APIBase: server.URL, HostClearURL: server.URL + "/internal/cache/clear"})
	if purger == nil {
		t.Fatal("purger not created")
	}
	tp := &testPurger{edgePurger: purger, recorder: recorder, clock: time.Unix(1_000_000, 0)}
	purger.now = func() time.Time { return tp.clock }
	purger.after = func(delay time.Duration, run func()) { tp.scheduled = append(tp.scheduled, scheduledCall{delay, run}) }
	purger.sleep = func(d time.Duration) { tp.slept = append(tp.slept, d) }
	return tp
}

// runNext advances the clock by the next timer's delay and runs it.
func (tp *testPurger) runNext(t *testing.T) time.Duration {
	t.Helper()
	if len(tp.scheduled) == 0 {
		t.Fatal("nothing scheduled")
	}
	next := tp.scheduled[0]
	tp.scheduled = tp.scheduled[1:]
	tp.clock = tp.clock.Add(next.delay)
	next.run()
	return next.delay
}

func TestEdgePurgerOffOrIncomplete(t *testing.T) {
	for _, cfg := range []edgePurgeConfig{
		{},
		{Enabled: true, Token: "t", APIBase: "https://api.cloudflare.com/client/v4"},
		{Enabled: true, Zone: "z", APIBase: "https://api.cloudflare.com/client/v4"},
		{Enabled: true, Zone: "z", Token: "t", APIBase: "http://example.test"},
		{Enabled: true, Zone: "z", Token: "t", APIBase: "http://127.0.0.1.example.test"},
		{Enabled: true, Zone: "z", Token: "t", APIBase: "http://127.0.0.1@example.test"},
	} {
		if newEdgePurger(cfg) != nil {
			t.Fatalf("purger created for %+v", cfg)
		}
	}
	var off *edgePurger
	off.purgeTags("html")
	off.purgeLockdown()
	t.Setenv("EDGE_PURGE_ENABLED", "")
	if newEdgePurger(edgePurgeConfigFromEnv()) != nil {
		t.Fatal("purging must be off by default")
	}
}

// A change clears the host's own caches, then purges once for everything
// queued, then repeats the purge once after the host caches have expired.
func TestEdgePurgerCoalescesClearsHostAndRepeats(t *testing.T) {
	tp := newTestPurger(t)
	tp.purgeTags("html-demo-1", "html-events")
	tp.purgeTags("html-events", "html-demo-2")
	if len(tp.scheduled) != 1 || tp.scheduled[0].delay != edgePurgeDebounce {
		t.Fatalf("purges not coalesced: %+v", tp.scheduled)
	}
	tp.runNext(t)
	want := []string{"host-clear", `purge {"tags":["html-demo-1","html-demo-2","html-events"]}`}
	if got := tp.recorder.list(); strings.Join(got, "|") != strings.Join(want, "|") {
		t.Fatalf("first purge: %v", got)
	}
	if len(tp.scheduled) != 1 || tp.scheduled[0].delay != edgeRepurgeAfter {
		t.Fatalf("repeat not scheduled: %+v", tp.scheduled)
	}
	tp.runNext(t) // the repeat enqueues itself
	if len(tp.scheduled) != 1 {
		t.Fatalf("repeat not queued: %+v", tp.scheduled)
	}
	tp.runNext(t)
	got := tp.recorder.list()
	if len(got) != 4 || got[3] != want[1] {
		t.Fatalf("repeat purge: %v", got)
	}
	if len(tp.scheduled) != 0 {
		t.Fatalf("a repeat must not repeat again: %+v", tp.scheduled)
	}
	if tp.lastOK.IsZero() || tp.failures != 0 {
		t.Fatal("success not recorded")
	}
}

func TestEdgePurgerRetriesAndReportsFailure(t *testing.T) {
	tp := newTestPurger(t)
	tp.recorder.fail = 2
	tp.purgeTags("html")
	tp.runNext(t)
	purges := 0
	for _, event := range tp.recorder.list() {
		if event == `purge {"tags":["html"]}` {
			purges++
		}
	}
	if purges != 3 || len(tp.slept) != 2 || tp.slept[0] != time.Second || tp.slept[1] != 4*time.Second || tp.failures != 0 {
		t.Fatalf("retry: purges=%d slept=%v failures=%d", purges, tp.slept, tp.failures)
	}
	tp.recorder.fail = 10
	tp.slept = nil
	tp.scheduled = nil
	tp.purgeTags("html-demo-3")
	tp.runNext(t)
	if tp.failures != 1 || len(tp.slept) != len(edgePurgeRetries) {
		t.Fatalf("exhausted retries: failures=%d slept=%v", tp.failures, tp.slept)
	}
	if len(tp.scheduled) != 2 || tp.scheduled[0].delay != edgeFailedPurgeRetryAfter || tp.scheduled[1].delay != edgeRepurgeAfter {
		t.Fatalf("a failed purge must be tried again and still be repeated: %+v", tp.scheduled)
	}
}

// runDue runs every timer in time order until none is left or the clock has
// passed limit, and returns how many purge requests were sent.
func (tp *testPurger) runDue(t *testing.T, limit time.Duration) int {
	t.Helper()
	type timer struct {
		at  time.Time
		run func()
	}
	end := tp.clock.Add(limit)
	timers := []timer{}
	collect := func() {
		for _, call := range tp.scheduled {
			timers = append(timers, timer{tp.clock.Add(call.delay), call.run})
		}
		tp.scheduled = nil
	}
	before := len(tp.recorder.list())
	for collect(); len(timers) > 0; collect() {
		first := 0
		for i := range timers {
			if timers[i].at.Before(timers[first].at) {
				first = i
			}
		}
		next := timers[first]
		timers = append(timers[:first], timers[first+1:]...)
		if next.at.After(end) {
			break
		}
		if next.at.After(tp.clock) {
			tp.clock = next.at
		}
		next.run()
	}
	sent := 0
	for _, event := range tp.recorder.list()[before:] {
		if strings.HasPrefix(event, "purge ") {
			sent++
		}
	}
	return sent
}

// An outage longer than the quick retries and the 65 s repeat: the purge goes
// out once Cloudflare answers again, not only when the edge lifetime ends.
func TestFailedPurgeIsRetriedUntilItRecovers(t *testing.T) {
	tp := newTestPurger(t)
	tp.recorder.fail = 9 // the first round and the next (4 each), and one more
	start := tp.clock
	tp.purgeUrgent("html-demo-1", "html-events")
	tp.runDue(t, 30*time.Minute)
	if tp.failures != 0 || tp.lastOK.IsZero() {
		t.Fatalf("the purge never recovered: failures=%d", tp.failures)
	}
	if waited := tp.lastOK.Sub(start); waited > 4*time.Minute {
		t.Fatalf("recovered only after %v", waited)
	}
}

// Retries stop once every copy from before the change has expired by itself.
func TestFailedPurgeRetriesStop(t *testing.T) {
	tp := newTestPurger(t)
	tp.recorder.fail = 1_000_000
	start := tp.clock
	tp.purgeUrgent("html-demo-1", "html-events")
	sent := tp.runDue(t, 2*time.Hour)
	if len(tp.scheduled) != 0 || tp.clock.Sub(start) > edgePurgeGiveUpAfter+2*time.Minute {
		t.Fatalf("still retrying after %v: %+v", tp.clock.Sub(start), tp.scheduled)
	}
	if limit := edgeBudgetBurst + int(edgePurgeGiveUpAfter/edgeBudgetRefill) + 8; sent > limit {
		t.Fatalf("%d requests exceed the purge budget (%d)", sent, limit)
	}
}

func TestEdgePurgerSpacesBroadPurges(t *testing.T) {
	tp := newTestPurger(t)
	tp.purgeTags("html-events")
	tp.runNext(t)
	tp.scheduled = nil // drop the repeat
	tp.clock = tp.clock.Add(5 * time.Second)
	tp.purgeTags("html-events")
	if got := tp.scheduled[0].delay; got != edgeBroadPurgeSpacing-5*time.Second {
		t.Fatalf("broad purge not spaced: %v", got)
	}
	narrow := newTestPurger(t)
	narrow.lastBroad = narrow.clock
	narrow.purgeTags("html-demo-9")
	if got := narrow.scheduled[0].delay; got != edgePurgeDebounce {
		t.Fatalf("a narrow purge must not wait for the broad spacing: %v", got)
	}
}

func TestEdgePurgeBodiesChunkTags(t *testing.T) {
	tags := map[string]bool{}
	for i := 0; i < 65; i++ {
		tags["html-demo-"+strconv.Itoa(i)] = true
	}
	bodies := edgePurgeBodies(edgePurgeBatch{tags: tags})
	if len(bodies) != 3 || len(bodies[0]["tags"].([]string)) != 30 || len(bodies[2]["tags"].([]string)) != 5 {
		t.Fatalf("chunks: %d", len(bodies))
	}
	files := map[string]bool{"https://mielenosoitukset.fi/": true}
	if mixed := edgePurgeBodies(edgePurgeBatch{tags: map[string]bool{"html": true}, files: files}); len(mixed) != 2 ||
		mixed[0]["tags"] == nil || mixed[1]["files"] == nil {
		t.Fatalf("tags and URLs need separate requests: %v", mixed)
	}
}

// A lockdown purges all marked pages and the front page by URL, never the
// whole zone (that would also empty other hosts' long-lived caches).
func TestLockdownPurgeIsScoped(t *testing.T) {
	tp := newTestPurger(t)
	tp.cfg.FrontURLs = edgeFrontURLs(defaultEdgeFrontURLs)
	tp.purgeLockdown()
	tp.runNext(t)
	want := []string{"host-clear", `purge {"tags":["html"]}`,
		`purge {"files":["https://mielenosoitukset.fi/","https://www.mielenosoitukset.fi/"]}`}
	got := tp.recorder.list()
	if strings.Join(got, "|") != strings.Join(want, "|") {
		t.Fatalf("lockdown purge: %v", got)
	}
	for _, event := range got {
		if strings.Contains(event, "purge_everything") {
			t.Fatal("never purge the whole zone")
		}
	}
	if urls := edgeFrontURLs("http://mielenosoitukset.fi/, /, https://user@x.test/, https://ok.test/a"); len(urls) != 1 || urls[0] != "https://ok.test/a" {
		t.Fatalf("front URL filter: %v", urls)
	}
}

func TestInvalidateRouteRunsPurgeHook(t *testing.T) {
	var got []bson.ObjectID
	id := bson.NewObjectID()
	handler := cacheInvalidateHandler(http.NotFoundHandler(), "secret-token", &fakeDetail{}, nil,
		func(invalidated bson.ObjectID) { got = append(got, invalidated) })
	w := httptest.NewRecorder()
	r := httptest.NewRequest(http.MethodPost, cacheInvalidatePath, strings.NewReader(`{"id":"`+id.Hex()+`"}`))
	r.Header.Set("X-Cache-Token", "secret-token")
	handler.ServeHTTP(w, r)
	if w.Code != http.StatusOK || len(got) != 1 || got[0] != id {
		t.Fatalf("hook: %d %v", w.Code, got)
	}
	w = httptest.NewRecorder()
	r = httptest.NewRequest(http.MethodPost, cacheInvalidatePath, strings.NewReader(`{"id":"`+id.Hex()+`"}`))
	r.Header.Set("X-Cache-Token", "wrong")
	handler.ServeHTTP(w, r)
	if w.Code != http.StatusForbidden || len(got) != 1 {
		t.Fatal("a refused call must not purge")
	}
}

func TestEdgePurgeTriggerRoute(t *testing.T) {
	tp := newTestPurger(t)
	handler := edgePurgeTriggerHandler(http.NotFoundHandler(), "secret-token", tp.edgePurger)
	for _, c := range []struct {
		method, token string
		status        int
	}{{http.MethodGet, "secret-token", 405}, {http.MethodPost, "", 403}, {http.MethodPost, "nope", 403}, {http.MethodPost, "secret-token", 200}} {
		w := httptest.NewRecorder()
		r := httptest.NewRequest(c.method, edgePurgeTriggerPath, nil)
		r.Header.Set("X-Cache-Token", c.token)
		handler.ServeHTTP(w, r)
		if w.Code != c.status {
			t.Fatalf("%s %q: %d", c.method, c.token, w.Code)
		}
	}
	if len(tp.scheduled) != 1 {
		t.Fatalf("trigger must schedule exactly one purge: %d", len(tp.scheduled))
	}
	tp.runNext(t)
	if got := tp.recorder.list(); got[len(got)-1] != `purge {"tags":["html"]}` {
		t.Fatalf("trigger purge: %v", got)
	}
	w := httptest.NewRecorder()
	edgePurgeTriggerHandler(http.NotFoundHandler(), "", nil).ServeHTTP(w, httptest.NewRequest(http.MethodPost, edgePurgeTriggerPath, nil))
	if w.Code != http.StatusNotFound {
		t.Fatal("the trigger must not exist without a token")
	}
}

// The edge copy of a page must never outlive a lockdown: closing the gate
// purges once per closing.
func TestLockdownClosingPurgesOnce(t *testing.T) {
	current := time.Unix(2_000_000, 0)
	previous := clock
	clock = func() time.Time { return current }
	defer func() { clock = previous }()
	locked := false
	closes := make(chan struct{}, 8)
	handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(200) }),
		func(context.Context) (bool, error) { return locked, nil }, func() { closes <- struct{}{} })
	read := func() {
		current = current.Add(2 * time.Second)
		handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/api/public-status", nil))
	}
	count := func() int {
		time.Sleep(20 * time.Millisecond) // hooks run in their own goroutine
		return len(closes)
	}
	read()
	if count() != 0 {
		t.Fatal("an open gate must not purge")
	}
	locked = true
	read()
	read()
	if count() != 1 {
		t.Fatalf("closing must purge exactly once, got %d", len(closes))
	}
	locked = false
	read()
	locked = true
	read()
	if count() != 2 {
		t.Fatalf("a second closing must purge again, got %d", len(closes))
	}
}

// The repeat must come after every in-process page cache of the React host
// has expired, or a refill racing the first purge could serve a stale copy.
func TestEdgeRepurgeOutlastsHostCaches(t *testing.T) {
	files, err := filepath.Glob("../frontend/src/app/*.ts*")
	if err != nil || len(files) == 0 {
		t.Fatal("host sources not found")
	}
	call := regexp.MustCompile(`ttlCache<[^>]*>\(\s*([A-Za-z_][A-Za-z0-9_]*|[0-9_]+)`)
	longest := time.Duration(0)
	found := 0
	for _, file := range files {
		if filepath.Base(file) == "server-cache.ts" { // the definition, not a cache
			continue
		}
		source, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		for _, match := range call.FindAllStringSubmatch(string(source), -1) {
			value := match[1]
			if !regexp.MustCompile(`^[0-9_]+$`).MatchString(value) {
				constant := regexp.MustCompile(`const ` + value + `\s*=\s*([0-9_ *]+);`).FindStringSubmatch(string(source))
				if constant == nil {
					t.Fatalf("%s: cannot resolve %s", file, value)
				}
				value = constant[1]
			}
			product := int64(1)
			for _, factor := range strings.Split(strings.ReplaceAll(value, "_", ""), "*") {
				n, err := strconv.ParseInt(strings.TrimSpace(factor), 10, 64)
				if err != nil {
					t.Fatalf("%s: %q", file, value)
				}
				product *= n
			}
			found++
			longest = max(longest, time.Duration(product)*time.Millisecond)
		}
	}
	if found < 5 || longest <= 0 {
		t.Fatalf("host caches not found (%d)", found)
	}
	if edgeRepurgeAfter <= longest {
		t.Fatalf("repeat purge after %v does not outlast host cache %v", edgeRepurgeAfter, longest)
	}
}

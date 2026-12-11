package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// versionedSource answers home, cities and calendar reads with the current
// version, read when the load starts. A load can be held open with hold.
type versionedSource struct {
	fakeStore
	version atomic.Int64
	mu      sync.Mutex
	hold    chan struct{} // when set, the next home load waits for it to close
	entered chan struct{} // closed when a held load has read its version
}

func (s *versionedSource) wait() {
	s.mu.Lock()
	hold, entered := s.hold, s.entered
	s.hold, s.entered = nil, nil
	s.mu.Unlock()
	if hold != nil {
		close(entered)
		<-hold
	}
}

func (s *versionedSource) FindHome(context.Context, string) (bson.M, error) {
	version := s.version.Load()
	s.wait()
	return bson.M{"version": version}, nil
}

func (s *versionedSource) FindCities(_ context.Context, day string) (citiesPayload, error) {
	return citiesPayload{Day: day + "-v" + strconv.FormatInt(s.version.Load(), 10)}, nil
}

func (s *versionedSource) FindCalendar(_ context.Context, month calendarMonth) (calendarPayload, error) {
	return calendarPayload{Year: month.Year, Month: month.Month, Total: s.version.Load()}, nil
}

// memoryResponses stands in for the shared Redis tier.
type memoryResponses struct {
	mu    sync.Mutex
	items map[string]cachedResponse
}

func (m *memoryResponses) get(_ context.Context, key string) (cachedResponse, bool) {
	m.mu.Lock()
	defer m.mu.Unlock()
	value, ok := m.items[key]
	return value, ok
}

func (m *memoryResponses) put(_ context.Context, key string, value cachedResponse) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.items[key] = value
}

func (m *memoryResponses) clear(context.Context) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.items = map[string]cachedResponse{}
	return nil
}

func (m *memoryResponses) stored(prefix string) []string {
	m.mu.Lock()
	defer m.mu.Unlock()
	var bodies []string
	for key, value := range m.items {
		if strings.HasPrefix(key, prefix) {
			bodies = append(bodies, string(value.Body))
		}
	}
	return bodies
}

func shortListsDelay(t *testing.T, delay time.Duration) {
	old := listsChangedDelay
	listsChangedDelay = delay
	t.Cleanup(func() { listsChangedDelay = old })
}

// The front page, the city directory and the calendar are answered from the
// real Go store behind the shared response tier. Between an invalidation and
// the list reload, the old copies are answered but never stored in the shared
// tier (they would stay there for its lifetime), and after the reload the new
// version is served and stored.
func TestInvalidateGapDoesNotStoreOldLists(t *testing.T) {
	shortListsDelay(t, 300*time.Millisecond)
	source := &versionedSource{}
	source.version.Store(1)
	store := newCachedDetailStore(source)
	t.Cleanup(store.cancel)
	shared := &memoryResponses{items: map[string]cachedResponse{}}
	handler := cacheInvalidateHandler(publicResponseCache((&API{store: store}).handler(), shared), "secret-token", store, shared)
	get := func(path string) *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		if w.Code != http.StatusOK {
			t.Fatalf("%s: %d %s", path, w.Code, w.Body.String())
		}
		return w
	}
	paths := map[string]struct{ prefix, old, current string }{
		"/api/home":            {"/api/home:", `"version":1`, `"version":2`},
		"/api/cities":          {"/api/cities:", `-v1"`, `-v2"`},
		"/api/calendar/2026/5": {"/api/calendar/v2:", `"total":1`, `"total":2`},
	}
	for path, want := range paths {
		if body := get(path).Body.String(); !strings.Contains(body, want.old) {
			t.Fatalf("%s before the change: %s", path, body)
		}
		if len(shared.stored(want.prefix)) != 1 {
			t.Fatalf("%s was not stored in the shared tier", path)
		}
	}

	source.version.Store(2)
	w := httptest.NewRecorder()
	r := httptest.NewRequest(http.MethodPost, cacheInvalidatePath, strings.NewReader(`{"id":"`+bson.NewObjectID().Hex()+`"}`))
	r.Header.Set("X-Cache-Token", "secret-token")
	handler.ServeHTTP(w, r)
	if w.Code != http.StatusOK {
		t.Fatalf("invalidate: %d", w.Code)
	}

	// In the gap: whatever the lists answer must not reach the shared tier.
	for path, want := range paths {
		answer := get(path)
		if strings.Contains(answer.Body.String(), want.old) && answer.Header().Get("Cache-Control") != "no-store" {
			t.Fatalf("%s answered an old copy as cacheable: %q", path, answer.Header().Get("Cache-Control"))
		}
		for _, body := range shared.stored(want.prefix) {
			if strings.Contains(body, want.old) {
				t.Fatalf("%s: old copy stored in the shared tier during the gap", path)
			}
		}
	}

	// After the reload the new version is served and may be stored again.
	waitFor(t, func() bool {
		for path, want := range paths {
			if !strings.Contains(get(path).Body.String(), want.current) {
				return false
			}
		}
		return true
	})
	for path, want := range paths {
		for _, body := range shared.stored(want.prefix) {
			if strings.Contains(body, want.old) {
				t.Fatalf("%s: old copy in the shared tier after the reload", path)
			}
		}
	}
}

// A copy read just before the mark can be stored after the route's first
// clear; the clear after the reload removes it.
func TestInvalidateClearsSharedTierAgainAfterReload(t *testing.T) {
	shortListsDelay(t, 50*time.Millisecond)
	source := &versionedSource{}
	store := newCachedDetailStore(source)
	t.Cleanup(store.cancel)
	shared := &memoryResponses{items: map[string]cachedResponse{}}
	handler := cacheInvalidateHandler(http.NotFoundHandler(), "secret-token", store, shared)
	w := httptest.NewRecorder()
	r := httptest.NewRequest(http.MethodPost, cacheInvalidatePath, strings.NewReader(`{"id":"`+bson.NewObjectID().Hex()+`"}`))
	r.Header.Set("X-Cache-Token", "secret-token")
	handler.ServeHTTP(w, r)
	shared.put(context.Background(), "/api/home:fi:late", cachedResponse{Body: []byte(`{"late":true}`)})
	waitFor(t, func() bool { return len(shared.stored("/api/home:")) == 0 })
}

// A home load that started before a change must not end the refresh: the
// cache loads again on its own, without waiting for a visitor.
func TestHomeLoadRunningDuringChangeIsReloaded(t *testing.T) {
	source := &versionedSource{}
	source.version.Store(1)
	cache := newHomeCache(source, context.Background())
	if _, _, err := cache.GetState(context.Background(), "fi"); err != nil {
		t.Fatal(err)
	}
	hold, entered := make(chan struct{}), make(chan struct{})
	source.mu.Lock()
	source.hold, source.entered = hold, entered
	source.mu.Unlock()
	cache.markStale() // a refresh starts and reads version 1, then waits
	<-entered
	source.version.Store(2)
	cache.markChanged() // the change lands while that load runs
	if _, changed, _ := cache.GetState(context.Background(), "fi"); !changed {
		t.Fatal("copy from before the change was not reported as changed")
	}
	close(hold)
	waitFor(t, func() bool {
		v := cache.slots[0].cur.Load()
		return v != nil && strings.Contains(string(v.data), `"version":2`) && v.gen == cache.gen.Load()
	})
	if _, changed, _ := cache.GetState(context.Background(), "fi"); changed {
		t.Fatal("reloaded copy still reported as changed")
	}
}

type heldListingSource struct {
	version atomic.Int64
	hold    chan struct{}
	entered chan struct{}
}

func (s *heldListingSource) FindListing(context.Context, listingQuery) (listingPage, error) {
	version := s.version.Load()
	if s.hold != nil {
		close(s.entered)
		<-s.hold
	}
	return listingPage{Total: version}, nil
}

// A listing load that started before a change keeps the entry stale, so it is
// not served as fresh (and stored in shared caches) for the fresh lifetime.
func TestListingLoadRunningDuringChangeStaysStale(t *testing.T) {
	source := &heldListingSource{hold: make(chan struct{}), entered: make(chan struct{})}
	source.version.Store(1)
	cache := newListingCache(source, context.Background())
	query, err := parseListingQuery("", time.Now())
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan bool, 1)
	go func() {
		_, stale, _ := cache.get(context.Background(), query)
		done <- stale
	}()
	<-source.entered
	cache.markStale()
	close(source.hold)
	if stale := <-done; !stale {
		t.Fatal("a list loaded across a change was answered as fresh")
	}
	key, _ := jsonKey(query)
	if _, _, refresh := cache.read(key); !refresh {
		t.Fatal("a list loaded across a change was stored as fresh")
	}
}

// A trigger that arrives while the coalesced run is running schedules one more
// run, so a change during a reload is not lost.
func TestCoalescerRunsAgainWhenTriggeredDuringRun(t *testing.T) {
	var c coalescer
	var runs atomic.Int32
	running, release := make(chan struct{}), make(chan struct{})
	c.trigger(time.Millisecond, func() {
		runs.Add(1)
		close(running)
		<-release
	})
	<-running
	c.trigger(time.Millisecond, func() { runs.Add(1) })
	close(release)
	waitFor(t, func() bool { return runs.Load() == 2 })
}

// The list reload must start before the edge purge flushes, or the purge's own
// refill would read the old lists.
func TestListsReloadBeforeEdgePurge(t *testing.T) {
	if listsChangedDelay >= edgePurgeDebounce {
		t.Fatalf("list reload delay %s is not shorter than the purge debounce %s", listsChangedDelay, edgePurgeDebounce)
	}
}

// A burst of invalidations marks the lists once at its first call and once in
// the coalesced run, not once per call: each mark makes reads reload the lists,
// so marking per call would tie the database load to the call rate.
func TestBurstOfInvalidationsMarksListsTwice(t *testing.T) {
	shortListsDelay(t, 200*time.Millisecond)
	source := &versionedSource{}
	store := newCachedDetailStore(source)
	t.Cleanup(store.cancel)
	var runs atomic.Int32
	for range 50 {
		store.listsChanged(func() { runs.Add(1) })
	}
	if got := store.home.gen.Load(); got != 1 {
		t.Fatalf("50 calls in one burst marked the lists %d times before the run, want 1", got)
	}
	waitFor(t, func() bool { return runs.Load() == 1 })
	if got := store.home.gen.Load(); got != 2 {
		t.Fatalf("after the run the lists were marked %d times, want 2", got)
	}
}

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
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// seriesVersionSource answers every series with the current version, read when
// the load starts. A load can be held open with hold.
type seriesVersionSource struct {
	fakeStore
	version atomic.Int64
	mu      sync.Mutex
	hold    chan struct{}
	entered chan struct{}
	fail    atomic.Bool // answer as a database outage
}

func (s *seriesVersionSource) FindSeries(_ context.Context, parent bson.ObjectID) (seriesPayload, error) {
	if s.fail.Load() {
		return seriesPayload{}, mongo.CommandError{Labels: []string{"NetworkError"}}
	}
	version := s.version.Load()
	s.mu.Lock()
	hold, entered := s.hold, s.entered
	s.hold, s.entered = nil, nil
	s.mu.Unlock()
	if hold != nil {
		close(entered)
		<-hold
	}
	id := "v" + strconv.FormatInt(version, 10)
	return seriesPayload{ID: parent.Hex(), Occurrences: []seriesOccurrence{{ID: id}}}, nil
}

// seriesSharedTier stands in for the shared Redis response tier.
type seriesSharedTier struct {
	mu    sync.Mutex
	items map[string]cachedResponse
}

func (m *seriesSharedTier) get(_ context.Context, key string) (cachedResponse, bool) {
	m.mu.Lock()
	defer m.mu.Unlock()
	value, ok := m.items[key]
	return value, ok
}

func (m *seriesSharedTier) put(_ context.Context, key string, value cachedResponse) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.items[key] = value
}

func (m *seriesSharedTier) clear() {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.items = map[string]cachedResponse{}
}

func (m *seriesSharedTier) holds(text string) bool {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, value := range m.items {
		if strings.Contains(string(value.Body), text) {
			return true
		}
	}
	return false
}

// After a change, the series page's first answer comes from the old copy while
// it reloads. That answer must not reach the shared tier, which stores series
// answers for five minutes; once reloaded, the new list is served and stored.
func TestOutdatedSeriesAnswerIsNotSharedCached(t *testing.T) {
	source := &seriesVersionSource{}
	source.version.Store(1)
	store := newCachedDetailStore(source)
	t.Cleanup(store.cancel)
	shared := &seriesSharedTier{items: map[string]cachedResponse{}}
	handler := publicResponseCache((&API{store: store}).handler(), shared)
	path := "/api/series/" + bson.NewObjectID().Hex()
	get := func() *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		if w.Code != http.StatusOK {
			t.Fatalf("%d %s", w.Code, w.Body.String())
		}
		return w
	}
	if !strings.Contains(get().Body.String(), `"v1"`) || !shared.holds(`"v1"`) {
		t.Fatal("the first answer was not stored in the shared tier")
	}

	source.version.Store(2)
	store.series.markStale()
	shared.clear() // as the invalidate route does
	answer := get()
	if strings.Contains(answer.Body.String(), `"v1"`) && answer.Header().Get("Cache-Control") != seriesOutdatedCacheControl {
		t.Fatalf("old answer sent as %q", answer.Header().Get("Cache-Control"))
	}
	if shared.holds(`"v1"`) {
		t.Fatal("old series answer stored in the shared tier")
	}
	waitFor(t, func() bool { return strings.Contains(get().Body.String(), `"v2"`) })
	if !shared.holds(`"v2"`) || shared.holds(`"v1"`) {
		t.Fatal("the reloaded answer was not the one stored")
	}
}

// A series load that started before a change does not leave its result fresh:
// it is reported out of date, and the next request reloads it.
func TestSeriesLoadAcrossChangeIsOutdated(t *testing.T) {
	source := &seriesVersionSource{}
	source.version.Store(1)
	cache := newSeriesCache(source)
	parent := bson.NewObjectID()
	hold, entered := make(chan struct{}), make(chan struct{})
	source.mu.Lock()
	source.hold, source.entered = hold, entered
	source.mu.Unlock()
	done := make(chan bool, 1)
	go func() {
		_, outdated, _ := cache.findState(context.Background(), parent)
		done <- outdated
	}()
	<-entered // the load has read version 1
	source.version.Store(2)
	cache.markStale()
	close(hold)
	if !<-done {
		t.Fatal("a list loaded across a change was reported current")
	}
	if _, outdated, _ := cache.findState(context.Background(), parent); !outdated {
		t.Fatal("a list loaded across a change was kept as fresh")
	}
	waitFor(t, func() bool {
		payload, outdated, _ := cache.findState(context.Background(), parent)
		return !outdated && payload.Occurrences[0].ID == "v2"
	})
}

// During a database outage a series list from an earlier day is still answered,
// but as out of date: it is not stored in the shared tier, so every read during
// the outage is answered from the in-process copy (its database retries are
// bounded by the per-series single flight).
func TestSeriesOutageFallbackIsNotSharedCached(t *testing.T) {
	source := &seriesVersionSource{}
	source.version.Store(1)
	store := newCachedDetailStore(source)
	t.Cleanup(store.cancel)
	clock := &fakeClock{now: time.Date(2026, 11, 12, 10, 0, 0, 0, time.UTC)}
	store.series.now = clock.Now
	shared := &seriesSharedTier{items: map[string]cachedResponse{}}
	handler := publicResponseCache((&API{store: store}).handler(), shared)
	path := "/api/series/" + bson.NewObjectID().Hex()
	get := func() *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
		return w
	}
	if w := get(); w.Code != http.StatusOK || !shared.holds(`"v1"`) {
		t.Fatalf("warm-up: %d, stored %v", w.Code, shared.holds(`"v1"`))
	}
	shared.clear()
	clock.add(20 * time.Hour) // the next Helsinki day, within the stale limit
	source.fail.Store(true)
	for range 2 {
		w := get()
		if w.Code != http.StatusOK || !strings.Contains(w.Body.String(), `"v1"`) {
			t.Fatalf("outage answer: %d %s", w.Code, w.Body.String())
		}
		if got := w.Header().Get("Cache-Control"); got != seriesOutdatedCacheControl {
			t.Fatalf("outage answer sent as %q", got)
		}
		if shared.holds(`"v1"`) {
			t.Fatal("outage answer stored in the shared tier")
		}
	}
}

// A caller that gives up while a slow load runs gets an earlier day's list,
// reported as out of date.
func TestSeriesGiveUpFallbackIsOutdated(t *testing.T) {
	source := &seriesVersionSource{}
	source.version.Store(1)
	cache := newSeriesCache(source)
	clock := &fakeClock{now: time.Date(2026, 11, 12, 10, 0, 0, 0, time.UTC)}
	cache.now = clock.Now
	parent := bson.NewObjectID()
	if _, outdated, err := cache.findState(context.Background(), parent); err != nil || outdated {
		t.Fatalf("warm-up: outdated=%v err=%v", outdated, err)
	}
	clock.add(20 * time.Hour)
	hold, entered := make(chan struct{}), make(chan struct{})
	source.mu.Lock()
	source.hold, source.entered = hold, entered
	source.mu.Unlock()
	defer close(hold)
	ctx, cancel := context.WithCancel(context.Background())
	go func() {
		<-entered
		cancel()
	}()
	payload, outdated, err := cache.findState(ctx, parent)
	if err != nil || !outdated || payload.Occurrences[0].ID != "v1" {
		t.Fatalf("got %+v outdated=%v err=%v", payload, outdated, err)
	}
}

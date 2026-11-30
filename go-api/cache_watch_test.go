package main

import (
	"context"
	"errors"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestListingServesStaleAtOnceWhileOneLoadRefreshes(t *testing.T) {
	ctx := context.Background()
	source := &fakeListingStore{}
	cache := newListingCache(source, ctx)
	query, _ := parseListingQuery("per_page=12", time.Now())
	if _, stale, err := cache.get(ctx, query); err != nil || stale {
		t.Fatalf("cold load: stale=%t err=%v", stale, err)
	}
	now := time.Now()
	cache.now = func() time.Time { return now.Add(listingFreshTTL + time.Second) }
	source.gate = make(chan struct{}) // the refresh now blocks
	done := make(chan struct{})
	go func() {
		defer close(done)
		for range 5 {
			if _, stale, err := cache.get(ctx, query); err != nil || !stale {
				t.Errorf("stale read blocked or failed: stale=%t err=%v", stale, err)
			}
		}
	}()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("readers waited for the database")
	}
	waitFor(t, func() bool { return source.loads.Load() == 2 })
	close(source.gate)
	waitFor(t, func() bool {
		_, stale, _ := cache.get(ctx, query)
		return !stale
	})
	if source.loads.Load() != 2 {
		t.Fatalf("five stale readers caused %d loads", source.loads.Load())
	}
}

func TestListingMarkStaleReloadsHotListsOnly(t *testing.T) {
	ctx := context.Background()
	source := &fakeListingStore{}
	cache := newListingCache(source, ctx)
	hot, _ := parseListingQuery("per_page=12", time.Now())
	cold, _ := parseListingQuery("per_page=12&search=cold", time.Now())
	for _, query := range []listingQuery{hot, hot, hot, cold} {
		if _, _, err := cache.get(ctx, query); err != nil {
			t.Fatal(err)
		}
	}
	// cold has one read, hot three. Pretend every read since the last round was counted once.
	cache.markStale()
	if _, stale, _ := cache.get(ctx, hot); !stale {
		t.Fatal("a changed demonstration did not make the list stale")
	}
	waitFor(t, func() bool { return source.loads.Load() >= 3 })
	waitFor(t, func() bool {
		_, stale, _ := cache.get(ctx, hot)
		return !stale
	})
	loadsBefore := source.loads.Load()
	cache.markStale()
	cache.warm() // reloads the lists that were read, at most listingWarmTop
	if source.loads.Load() <= loadsBefore {
		t.Fatal("warm did not reload a read list")
	}
	// Reads decay: after enough rounds with no reads nothing is reloaded.
	for range 8 {
		cache.warm()
	}
	cache.markStale()
	loadsBefore = source.loads.Load()
	cache.warm()
	if source.loads.Load() != loadsBefore {
		t.Fatal("lists nobody reads any more are still reloaded")
	}
}

type fakeCitiesSource struct{ loads atomic.Int32 }

func (s *fakeCitiesSource) FindCities(context.Context, string) (citiesPayload, error) {
	s.loads.Add(1)
	return citiesPayload{}, nil
}

func TestCitiesStaleAfterChangeAnswersAtOnce(t *testing.T) {
	ctx := context.Background()
	source := &fakeCitiesSource{}
	cache := &citiesCache{source: source, base: ctx, now: time.Now}
	if _, err := cache.get(ctx); err != nil {
		t.Fatal(err)
	}
	cache.markStale()
	if _, err := cache.get(ctx); err != nil {
		t.Fatal(err)
	}
	waitFor(t, func() bool { return source.loads.Load() == 2 })
	waitFor(t, func() bool {
		_, fresh := cache.read(localDay(time.Now()))
		return fresh
	})
}

type fakeFingerprint struct {
	mu     sync.Mutex
	values []string
	err    error
	calls  int
}

func (f *fakeFingerprint) DemonstrationFingerprint(context.Context) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.err != nil {
		return "", f.err
	}
	f.calls++
	return f.values[min(f.calls-1, len(f.values)-1)], nil
}

func TestChangeLoopFiresOnlyOnChange(t *testing.T) {
	store := newCachedDetailStore(&fakeStore{})
	defer store.Close()
	source := &fakeFingerprint{values: []string{"1:10", "1:10", "2:20", "2:20"}}
	var fired atomic.Int32
	go store.changeLoop(source, nil, []func(){func() { fired.Add(1) }}, 5*time.Millisecond)
	waitFor(t, func() bool {
		source.mu.Lock()
		defer source.mu.Unlock()
		return source.calls >= 4
	})
	if fired.Load() != 1 {
		t.Fatalf("hook ran %d times, want once for the single change", fired.Load())
	}
}

func TestChangeLoopSurvivesFingerprintErrors(t *testing.T) {
	store := newCachedDetailStore(&fakeStore{})
	defer store.Close()
	source := &fakeFingerprint{err: errors.New("db down")}
	var fired atomic.Int32
	go store.changeLoop(source, nil, []func(){func() { fired.Add(1) }}, 5*time.Millisecond)
	time.Sleep(50 * time.Millisecond)
	if fired.Load() != 0 {
		t.Fatal("a failed read counted as a change")
	}
}

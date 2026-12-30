package main

import (
	"context"
	"encoding/json"
	"errors"
	"sync/atomic"
	"time"

	"golang.org/x/sync/singleflight"
)

// The home route is short-lived data (upcoming events + recommendations), so it
// gets a separate, much shorter policy than the demo detail cache: no batch, no
// 24h lifetime. There are only three possible responses (fi, en, sv), so memory
// is fixed and attackers cannot grow it or bypass it with different parameters.
const (
	homeSoftTTL     = 60 * time.Second // after this: serve stale, refresh in background
	homeHardTTL     = 15 * time.Minute // after this: stale copy is no longer served
	homeLoadTimeout = 3 * time.Second
)

var homeLangs = [3]string{"fi", "en", "sv"}

type homeJSONStore interface {
	FindHomeJSON(ctx context.Context, lang string) ([]byte, bool, error)
}

type homeValue struct {
	data       []byte // final JSON, newline-terminated
	hardExpiry int64  // unix nanos
	day        string // Helsinki day of the upcoming-event selection
	gen        uint64 // the cache generation when the load started
}

// homeLoaded is one load's result and the generation it started in.
type homeLoaded struct {
	data []byte
	gen  uint64
}

// homeReloadAttempts bounds the reloads after a change arrives mid-load.
const homeReloadAttempts = 3

type homeSlot struct {
	cur          atomic.Pointer[homeValue]
	refreshAfter atomic.Int64 // unix nanos; pushed out after failures (backoff)
	refreshing   atomic.Bool
	failures     atomic.Int32
}

type homeCache struct {
	source homeStore
	base   context.Context
	group  singleflight.Group
	slots  [3]homeSlot
	// gen rises when a demonstration changes: a copy loaded from an older
	// generation is still served, but reported as changed and reloaded.
	gen atomic.Uint64
}

func newHomeCache(source homeStore, base context.Context) *homeCache {
	return &homeCache{source: source, base: base}
}

func homeSlotIndex(lang string) int {
	switch lang {
	case "en":
		return 1
	case "sv":
		return 2
	}
	return 0
}

// Get returns the JSON for lang. At most three DB loads (one per language) can
// ever be in flight, however much traffic arrives.
func (h *homeCache) Get(ctx context.Context, lang string) ([]byte, error) {
	data, _, err := h.GetState(ctx, lang)
	return data, err
}

// GetState is Get plus whether the copy predates the latest change. A changed
// copy must not be stored in a shared cache: a reload is already running.
func (h *homeCache) GetState(ctx context.Context, lang string) ([]byte, bool, error) {
	idx := homeSlotIndex(lang)
	slot := &h.slots[idx]
	now := time.Now().UnixNano()

	if v := slot.cur.Load(); v != nil && now < v.hardExpiry && v.day == localDay(time.Now()) {
		changed := v.gen != h.gen.Load()
		if changed || now >= slot.refreshAfter.Load() {
			h.refreshAsync(idx)
		}
		return v.data, changed, nil
	}

	select {
	case r := <-h.load(idx):
		if r.Err != nil {
			return nil, false, r.Err
		}
		loaded := r.Val.(homeLoaded)
		return loaded.data, loaded.gen != h.gen.Load(), nil
	case <-ctx.Done():
		return nil, false, ctx.Err() // only this caller gives up; the load still fills the cache
	}
}

func (h *homeCache) load(idx int) <-chan singleflight.Result {
	lang := homeLangs[idx] // canonical value only: arbitrary input never reaches the source
	slot := &h.slots[idx]
	return h.group.DoChan(lang, func() (any, error) {
		// The generation is read before the database, so a change that lands
		// while this load runs leaves the result marked as changed.
		gen := h.gen.Load()
		day := localDay(time.Now())
		ctx, cancel := context.WithTimeout(h.base, homeLoadTimeout)
		defer cancel()
		result, err := h.source.FindHome(ctx, lang)
		if err != nil {
			return nil, err
		}
		data, err := json.Marshal(result)
		if err != nil {
			return nil, err
		}
		data = append(data, '\n')
		now := time.Now()
		slot.cur.Store(&homeValue{data: data, hardExpiry: now.Add(homeHardTTL).UnixNano(), day: day, gen: gen})
		if gen == h.gen.Load() {
			slot.refreshAfter.Store(now.Add(jitter(homeSoftTTL)).UnixNano())
		} else {
			slot.refreshAfter.Store(0)
		}
		slot.failures.Store(0)
		return homeLoaded{data: data, gen: gen}, nil
	})
}

// reloadSlot loads one language until the copy is from the current generation,
// so a load that was already running when a change arrived does not end the
// refresh. It gives up after homeReloadAttempts or on an error.
func (h *homeCache) reloadSlot(idx int) error {
	for range homeReloadAttempts {
		r := <-h.load(idx)
		if r.Err != nil {
			return r.Err
		}
		if r.Val.(homeLoaded).gen == h.gen.Load() {
			return nil
		}
	}
	return nil
}

// refreshAsync refreshes one language in the background. On failure it backs
// off (10s, 20s, ... capped at 2m) while the stale copy keeps serving.
func (h *homeCache) refreshAsync(idx int) {
	slot := &h.slots[idx]
	if !slot.refreshing.CompareAndSwap(false, true) {
		return
	}
	go func() {
		defer slot.refreshing.Store(false)
		if err := h.reloadSlot(idx); err != nil {
			n := min(slot.failures.Add(1), 5)
			delay := min(5*time.Second<<n, 2*time.Minute)
			slot.refreshAfter.Store(time.Now().Add(delay).UnixNano())
		}
	}()
}

// markChanged marks every language changed without loading anything: the copies
// are still served, but reported as changed until a reload replaces them.
func (h *homeCache) markChanged() {
	h.gen.Add(1)
	for idx := range h.slots {
		h.slots[idx].refreshAfter.Store(0)
	}
}

// markStale makes every language reload at once; the old copy is served meanwhile.
func (h *homeCache) markStale() {
	h.markChanged()
	for idx := range h.slots {
		if h.slots[idx].cur.Load() != nil {
			h.refreshAsync(idx)
		}
	}
}

// reload replaces every loaded language with a copy from the current
// generation and returns when done (or after homeReloadAttempts each).
func (h *homeCache) reload() {
	for idx := range h.slots {
		if h.slots[idx].cur.Load() != nil {
			_ = h.reloadSlot(idx)
		}
	}
}

// Warm loads all three languages so the first real requests are cache hits.
func (h *homeCache) Warm(ctx context.Context) {
	for _, lang := range homeLangs {
		if ctx.Err() != nil {
			return
		}
		_, _ = h.Get(ctx, lang)
	}
}

// FindHomeJSON makes cachedDetailStore satisfy homeJSONStore.
// changed is true when the copy predates the latest change (see GetState).
func (s *cachedDetailStore) FindHomeJSON(ctx context.Context, lang string) ([]byte, bool, error) {
	if s.home == nil {
		return nil, false, errors.New("home store unavailable")
	}
	return s.home.GetState(ctx, lang)
}

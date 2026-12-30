package main

import (
	"container/list"
	"context"
	"encoding/json"
	"errors"
	"sort"
	"sync"
	"time"

	"golang.org/x/sync/singleflight"
)

const (
	listingFreshTTL = 30 * time.Second
	// A stale list younger than this is answered at once while one background
	// load replaces it, so a busy list never makes a visitor wait for the database.
	listingServeStaleTTL = 2 * time.Minute
	// Older copies are only used when the database fails.
	listingHardTTL  = 10 * time.Minute
	listingMaxBytes = 8 << 20
	listingMaxItems = 128
	// The most-read lists are reloaded on a timer, so they are never cold.
	listingWarmTop      = 24
	listingWarmInterval = 15 * time.Second
)

type listingEntry struct {
	key        string
	query      listingQuery
	data       []byte
	loaded     time.Time
	retryAfter time.Time
	gen        uint64
	hits       int
}

type listingResult struct {
	data  []byte
	stale bool
}

type listingCache struct {
	source listingStore
	base   context.Context
	now    func() time.Time
	mu     sync.Mutex
	items  map[string]*list.Element
	order  *list.List
	bytes  int
	group  singleflight.Group
	sem    chan struct{}
	queue  chan struct{}
	// gen rises when any demonstration changes: older entries count as stale.
	gen uint64
}

func newListingCache(source listingStore, base context.Context) *listingCache {
	return &listingCache{source: source, base: base, now: time.Now,
		items: map[string]*list.Element{}, order: list.New(),
		sem: make(chan struct{}, 4), queue: make(chan struct{}, 16)}
}

func (c *listingCache) remove(element *list.Element) {
	entry := element.Value.(*listingEntry)
	delete(c.items, entry.key)
	c.bytes -= len(entry.key) + len(entry.data)
	c.order.Remove(element)
}

// read returns a stored list. ready is true when it may be served now; refresh
// is true when it is stale and a background load should replace it.
func (c *listingCache) read(key string) (result listingResult, ready, refresh bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	element := c.items[key]
	if element == nil {
		return listingResult{}, false, false
	}
	entry := element.Value.(*listingEntry)
	now := c.now()
	age := now.Sub(entry.loaded)
	if age >= listingHardTTL {
		c.remove(element)
		return listingResult{}, false, false
	}
	c.order.MoveToFront(element)
	entry.hits++
	if age < listingFreshTTL && entry.gen == c.gen {
		return listingResult{entry.data, false}, true, false
	}
	if now.Before(entry.retryAfter) {
		return listingResult{entry.data, true}, true, false
	}
	if age < listingServeStaleTTL {
		return listingResult{entry.data, true}, true, true
	}
	return listingResult{entry.data, true}, false, false
}

// markStale makes every stored list stale at once. They keep being served while
// the most-read ones reload, and the rest reload on their next request.
func (c *listingCache) markStale() {
	c.mu.Lock()
	c.gen++
	c.mu.Unlock()
}

func (c *listingCache) staleAfterFailure(key string) (listingResult, bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if element := c.items[key]; element != nil {
		entry := element.Value.(*listingEntry)
		if now := c.now(); now.Before(entry.loaded.Add(listingHardTTL)) {
			entry.retryAfter = now.Add(5 * time.Second)
			return listingResult{entry.data, true}, true
		}
		c.remove(element)
	}
	return listingResult{}, false
}

// put stores a loaded list with the generation its load started in, so a
// change that landed during the load leaves the entry stale.
func (c *listingCache) put(key string, query listingQuery, data []byte, gen uint64) {
	// Large pages can be returned but cannot evict the whole useful working set.
	if len(key)+len(data) > 256<<10 {
		return
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	// A reload keeps the entry's read count, so a list visitors read stays in the
	// set that the timer and invalidations reload.
	hits := 0
	if old := c.items[key]; old != nil {
		hits = old.Value.(*listingEntry).hits
		c.remove(old)
	}
	c.items[key] = c.order.PushFront(&listingEntry{key: key, query: query, data: data, loaded: c.now(), gen: gen, hits: hits})
	c.bytes += len(key) + len(data)
	for len(c.items) > listingMaxItems || c.bytes > listingMaxBytes {
		c.remove(c.order.Back())
	}
}

// load reads one list from the database, at most one load per key at a time.
// Running reads and queued distinct loads are both bounded.
func (c *listingCache) load(key string, query listingQuery) <-chan singleflight.Result {
	return c.group.DoChan(key, func() (any, error) {
		if result, ready, refresh := c.read(key); ready && !refresh {
			return result, nil
		}
		select {
		case c.queue <- struct{}{}:
			defer func() { <-c.queue }()
		default:
			if stale, ok := c.staleAfterFailure(key); ok {
				return stale, nil
			}
			return nil, errors.New("listing queue full")
		}
		c.mu.Lock()
		gen := c.gen
		c.mu.Unlock()
		loadCtx, cancel := context.WithTimeout(c.base, 3*time.Second)
		defer cancel()
		select {
		case c.sem <- struct{}{}:
			defer func() { <-c.sem }()
		case <-loadCtx.Done():
			if stale, ok := c.staleAfterFailure(key); ok {
				return stale, nil
			}
			return nil, loadCtx.Err()
		}
		page, err := c.source.FindListing(loadCtx, query)
		if err != nil {
			if stale, ok := c.staleAfterFailure(key); ok {
				return stale, nil
			}
			return nil, err
		}
		data, err := json.Marshal(page)
		if err != nil {
			return nil, err
		}
		data = append(data, '\n')
		c.put(key, query, data, gen)
		c.mu.Lock()
		stale := gen != c.gen
		c.mu.Unlock()
		return listingResult{data: data, stale: stale}, nil
	})
}

func jsonKey(query listingQuery) (string, error) {
	serialized, err := json.Marshal(query)
	return string(serialized), err
}

// markHot counts one read so the list is reloaded on the warm timer even if no
// visitor has asked for it yet.
func (c *listingCache) markHot(key string) {
	c.mu.Lock()
	if element := c.items[key]; element != nil {
		element.Value.(*listingEntry).hits++
	}
	c.mu.Unlock()
}

func (c *listingCache) get(ctx context.Context, query listingQuery) ([]byte, bool, error) {
	key, _ := jsonKey(query)
	if result, ready, refresh := c.read(key); ready {
		if refresh {
			go func() { <-c.load(key, query) }()
		}
		return result.data, result.stale, nil
	}
	result := c.load(key, query)
	select {
	case loaded := <-result:
		if loaded.Err != nil {
			return nil, false, loaded.Err
		}
		value := loaded.Val.(listingResult)
		return value.data, value.stale, nil
	case <-ctx.Done():
		return nil, false, ctx.Err()
	}
}

// warm reloads the most-read lists that are not fresh. It runs every
// listingWarmInterval, and at once after a demonstration changes, so popular
// pages (all demonstrations, today, the big cities) never wait for the database.
func (c *listingCache) warm() { c.reloadHot(true) }

// reloadChanged reloads the most-read lists after an invalidation without aging
// the read counts (see reloadHot).
func (c *listingCache) reloadChanged() { c.reloadHot(false) }

// reloadHot reloads the most-read lists that are not fresh. With age, read
// counts are halved, so a list nobody reads any more stops being reloaded; only
// the timer ages them, so invalidation bursts do not.
func (c *listingCache) reloadHot(age bool) {
	type hot struct {
		key   string
		query listingQuery
		hits  int
	}
	c.mu.Lock()
	var due []hot
	now := c.now()
	for _, element := range c.items {
		entry := element.Value.(*listingEntry)
		if entry.hits > 0 && (entry.gen != c.gen || now.Sub(entry.loaded) >= listingFreshTTL/2) {
			due = append(due, hot{entry.key, entry.query, entry.hits})
		}
	}
	if age {
		for _, element := range c.items {
			element.Value.(*listingEntry).hits /= 2
		}
	}
	c.mu.Unlock()
	sort.Slice(due, func(i, j int) bool { return due[i].hits > due[j].hits })
	if len(due) > listingWarmTop {
		due = due[:listingWarmTop]
	}
	for _, item := range due {
		if c.base.Err() != nil {
			return
		}
		<-c.load(item.key, item.query)
	}
}

func (c *listingCache) warmLoop() {
	ticker := time.NewTicker(listingWarmInterval)
	defer ticker.Stop()
	for {
		select {
		case <-c.base.Done():
			return
		case <-ticker.C:
			c.warm()
		}
	}
}

func (s *cachedDetailStore) FindListingJSON(ctx context.Context, query listingQuery) ([]byte, bool, error) {
	if s.listing == nil {
		return nil, false, errors.New("listing store unavailable")
	}
	return s.listing.get(ctx, query)
}

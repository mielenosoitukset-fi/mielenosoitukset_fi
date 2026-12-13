package main

import (
	"context"
	"errors"
	"sync"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"golang.org/x/sync/singleflight"
)

// A series page is four database reads. A list is fresh for five minutes; after
// that, within the same Helsinki day it is served at once while one background
// load refreshes it. A list from an earlier day waits for the new load, but is
// still served if the database fails: a day-old occurrence list is more useful
// than an error page. Not-public answers are remembered for a minute.
const (
	seriesFreshTTL    = 5 * time.Minute
	seriesStaleTTL    = 24 * time.Hour
	seriesNegativeTTL = time.Minute
	seriesMaxItems    = 2000
)

type seriesCacheEntry struct {
	payload  seriesPayload
	notFound bool
	day      string
	savedAt  time.Time
	gen      uint64 // the cache generation when the load started
}

// seriesLoaded is one load's result and the generation it started in.
type seriesLoaded struct {
	payload seriesPayload
	gen     uint64
}

type seriesCache struct {
	source seriesStore
	now    func() time.Time
	mu     sync.Mutex
	items  map[bson.ObjectID]seriesCacheEntry
	group  singleflight.Group
	// gen rises when demonstrations change: a list loaded in an older
	// generation is no longer fresh, even if it was loaded a moment ago.
	gen uint64
}

// cacheLoadTimeout bounds a database load that no longer has a waiting caller.
const cacheLoadTimeout = 5 * time.Second

func newSeriesCache(source seriesStore) *seriesCache {
	return &seriesCache{source: source, now: time.Now, items: map[bson.ObjectID]seriesCacheEntry{}}
}

func (c *seriesCache) find(ctx context.Context, parent bson.ObjectID) (seriesPayload, error) {
	payload, _, err := c.findState(ctx, parent)
	return payload, err
}

// findState is find plus whether the answer may be out of date: an old copy
// served while its reload runs, during an outage, or loaded across a change.
// Such an answer must not be stored in a shared cache.
func (c *seriesCache) findState(ctx context.Context, parent bson.ObjectID) (seriesPayload, bool, error) {
	now := c.now()
	c.mu.Lock()
	entry, hit := c.items[parent]
	current := c.gen
	c.mu.Unlock()
	usable := hit && !entry.notFound && now.Sub(entry.savedAt) < seriesStaleTTL
	if hit {
		age := now.Sub(entry.savedAt)
		switch {
		case entry.notFound && age < seriesNegativeTTL:
			return seriesPayload{}, false, mongo.ErrNoDocuments
		case usable && age < seriesFreshTTL && entry.day == localDay(now) && entry.gen == current:
			return entry.payload, false, nil
		}
	}
	// One detached load per parent: it outlives a caller that gives up, so the
	// next request finds the result.
	result := c.group.DoChan(parent.Hex(), func() (any, error) {
		// The generation is read before the database, so a change that lands
		// while this load runs leaves the result out of date.
		c.mu.Lock()
		gen := c.gen
		c.mu.Unlock()
		loadCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), cacheLoadTimeout)
		defer cancel()
		payload, err := c.source.FindSeries(loadCtx, parent)
		loadedAt := c.now()
		switch {
		case err == nil:
			c.store(parent, seriesCacheEntry{payload: payload, day: localDay(loadedAt), savedAt: loadedAt, gen: gen})
		case errors.Is(err, mongo.ErrNoDocuments):
			c.store(parent, seriesCacheEntry{notFound: true, savedAt: loadedAt, gen: gen})
		}
		return seriesLoaded{payload: payload, gen: gen}, err
	})
	if usable && entry.day == localDay(now) {
		// Same day, older than five minutes or from before a change: answer
		// now, the refresh runs on.
		return entry.payload, true, nil
	}
	select {
	case <-ctx.Done():
		if usable {
			return entry.payload, true, nil
		}
		return seriesPayload{}, false, ctx.Err()
	case done := <-result:
		switch {
		case done.Err == nil:
			loaded := done.Val.(seriesLoaded)
			c.mu.Lock()
			outdated := loaded.gen != c.gen
			c.mu.Unlock()
			return loaded.payload, outdated, nil
		case usable && !errors.Is(done.Err, mongo.ErrNoDocuments):
			// Yesterday's list beats an error page while the database is failing.
			return entry.payload, true, nil
		default:
			return seriesPayload{}, false, done.Err
		}
	}
}

func (c *seriesCache) store(parent bson.ObjectID, entry seriesCacheEntry) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if _, exists := c.items[parent]; !exists && len(c.items) >= seriesMaxItems {
		c.items = map[bson.ObjectID]seriesCacheEntry{}
	}
	c.items[parent] = entry
}

// markStale ends the fresh time of every stored series list, so the next
// request answers with it at once (reported as out of date) while one
// background load replaces it. Loads already running end out of date too.
func (c *seriesCache) markStale() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.gen++
}

package main

import (
	"context"
	"encoding/json"
	"errors"
	"sync"
	"time"

	"golang.org/x/sync/singleflight"
)

type citiesCache struct {
	source citiesStore
	base   context.Context
	now    func() time.Time
	mu     sync.RWMutex
	day    string
	data   []byte
	loaded time.Time
	// gen rises when a demonstration changes; loadedGen is the one loaded under.
	gen, loadedGen uint64
	group          singleflight.Group
}

// A directory up to citiesServeStaleTTL old is answered at once while one
// background load replaces it; markStale (a demonstration changed) does the same.
const (
	citiesFreshTTL      = time.Minute
	citiesServeStaleTTL = 5 * time.Minute
)

// citiesLoaded is one load's result and the generation it started in.
type citiesLoaded struct {
	data []byte
	gen  uint64
}

// read returns the stored directory for day. fresh is false when a reload is
// due; changed is true when the copy predates the latest change.
func (c *citiesCache) read(day string) (data []byte, fresh, changed bool) {
	c.mu.RLock()
	defer c.mu.RUnlock()
	if c.day != day || c.data == nil {
		return nil, false, false
	}
	age := c.now().Sub(c.loaded)
	if age >= citiesServeStaleTTL {
		return nil, false, false
	}
	return c.data, age < citiesFreshTTL && c.gen == c.loadedGen, c.gen != c.loadedGen
}

func (c *citiesCache) markStale() {
	c.mu.Lock()
	c.gen++
	c.mu.Unlock()
}

func (c *citiesCache) load(day string) <-chan singleflight.Result {
	return c.group.DoChan(day, func() (any, error) {
		c.mu.RLock()
		gen := c.gen
		c.mu.RUnlock()
		if data, fresh, _ := c.read(day); data != nil && fresh {
			return citiesLoaded{data, gen}, nil
		}
		load, cancel := context.WithTimeout(c.base, 3*time.Second)
		defer cancel()
		payload, err := c.source.FindCities(load, day)
		if err != nil {
			return nil, err
		}
		data, err := json.Marshal(payload)
		if err != nil {
			return nil, err
		}
		data = append(data, '\n')
		c.mu.Lock()
		c.day = day
		c.data = data
		c.loaded = c.now()
		c.loadedGen = gen
		c.mu.Unlock()
		return citiesLoaded{data, gen}, nil
	})
}

// get returns today's directory and whether it predates the latest change.
func (c *citiesCache) get(ctx context.Context) ([]byte, bool, error) {
	day := localDay(c.now())
	if data, fresh, changed := c.read(day); data != nil {
		if !fresh {
			go func() { <-c.load(day) }()
		}
		return data, changed, nil
	}
	result := c.load(day)
	select {
	case loaded := <-result:
		if loaded.Err != nil {
			return nil, false, loaded.Err
		}
		value := loaded.Val.(citiesLoaded)
		c.mu.RLock()
		changed := value.gen != c.gen
		c.mu.RUnlock()
		return value.data, changed, nil
	case <-ctx.Done():
		return nil, false, ctx.Err()
	}
}

// warm keeps today's directory loaded so no visitor waits for it.
func (c *citiesCache) warm() { <-c.load(localDay(c.now())) }

func (s *cachedDetailStore) FindCitiesJSON(ctx context.Context) ([]byte, bool, error) {
	if s.cities == nil {
		return nil, false, errors.New("city directory unavailable")
	}
	return s.cities.get(ctx)
}

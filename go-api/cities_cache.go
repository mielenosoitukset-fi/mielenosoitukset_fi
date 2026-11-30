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

// read returns the stored directory for day. fresh is false when a reload is due.
func (c *citiesCache) read(day string) (data []byte, fresh bool) {
	c.mu.RLock()
	defer c.mu.RUnlock()
	if c.day != day || c.data == nil {
		return nil, false
	}
	age := c.now().Sub(c.loaded)
	if age >= citiesServeStaleTTL {
		return nil, false
	}
	return c.data, age < citiesFreshTTL && c.gen == c.loadedGen
}

func (c *citiesCache) markStale() {
	c.mu.Lock()
	c.gen++
	c.mu.Unlock()
}

func (c *citiesCache) load(day string) <-chan singleflight.Result {
	return c.group.DoChan(day, func() (any, error) {
		if data, fresh := c.read(day); data != nil && fresh {
			return data, nil
		}
		c.mu.RLock()
		gen := c.gen
		c.mu.RUnlock()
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
		return data, nil
	})
}

func (c *citiesCache) get(ctx context.Context) ([]byte, error) {
	day := localDay(c.now())
	if data, fresh := c.read(day); data != nil {
		if !fresh {
			go func() { <-c.load(day) }()
		}
		return data, nil
	}
	result := c.load(day)
	select {
	case loaded := <-result:
		if loaded.Err != nil {
			return nil, loaded.Err
		}
		return loaded.Val.([]byte), nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

// warm keeps today's directory loaded so no visitor waits for it.
func (c *citiesCache) warm() { <-c.load(localDay(c.now())) }

func (s *cachedDetailStore) FindCitiesJSON(ctx context.Context) ([]byte, error) {
	if s.cities == nil {
		return nil, errors.New("city directory unavailable")
	}
	return s.cities.get(ctx)
}

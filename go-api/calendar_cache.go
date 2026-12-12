package main

import (
	"context"
	"encoding/json"
	"errors"
	"sync"
	"time"

	"golang.org/x/sync/singleflight"
)

type calendarEntry struct {
	data   []byte
	loaded time.Time
	gen    uint64
}
type calendarCache struct {
	source calendarStore
	base   context.Context
	mu     sync.Mutex
	items  map[calendarMonth]calendarEntry
	gen    uint64 // rises when a demonstration changes
	group  singleflight.Group
	sem    chan struct{}
}

const (
	calendarFreshTTL      = time.Minute
	calendarServeStaleTTL = 5 * time.Minute
)

// calendarLoaded is one load's result and the generation it started in.
type calendarLoaded struct {
	data []byte
	gen  uint64
}

// read returns the stored month. fresh is false when a reload is due; changed
// is true when the copy predates the latest change.
func (c *calendarCache) read(month calendarMonth) (data []byte, fresh, changed bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	entry := c.items[month]
	if entry.data == nil {
		return nil, false, false
	}
	age := time.Since(entry.loaded)
	if age >= calendarServeStaleTTL {
		return nil, false, false
	}
	return entry.data, age < calendarFreshTTL && entry.gen == c.gen, entry.gen != c.gen
}

func (c *calendarCache) markStale() {
	c.mu.Lock()
	c.gen++
	c.mu.Unlock()
}

// warm reloads the months that were read recently, at most a few per call.
func (c *calendarCache) warm() {
	c.mu.Lock()
	var due []calendarMonth
	for month, entry := range c.items {
		if time.Since(entry.loaded) < calendarServeStaleTTL && (entry.gen != c.gen || time.Since(entry.loaded) >= calendarFreshTTL/2) {
			due = append(due, month)
		}
	}
	c.mu.Unlock()
	if len(due) > 8 {
		due = due[:8]
	}
	for _, month := range due {
		<-c.load(month)
	}
}

func (c *calendarCache) load(month calendarMonth) <-chan singleflight.Result {
	return c.group.DoChan(month.key(), func() (any, error) {
		c.mu.Lock()
		gen := c.gen
		c.mu.Unlock()
		if data, fresh, _ := c.read(month); data != nil && fresh {
			return calendarLoaded{data, gen}, nil
		}
		select {
		case c.sem <- struct{}{}:
			defer func() { <-c.sem }()
		default:
			return nil, errors.New("calendar busy")
		}
		load, cancel := context.WithTimeout(c.base, 3*time.Second)
		defer cancel()
		payload, err := c.source.FindCalendar(load, month)
		if err != nil {
			return nil, err
		}
		data, err := json.Marshal(payload)
		if err != nil {
			return nil, err
		}
		c.mu.Lock()
		if len(c.items) >= 64 {
			var oldest calendarMonth
			var at time.Time
			for key, entry := range c.items {
				if at.IsZero() || entry.loaded.Before(at) {
					oldest, at = key, entry.loaded
				}
			}
			delete(c.items, oldest)
		}
		c.items[month] = calendarEntry{data: data, loaded: time.Now(), gen: gen}
		c.mu.Unlock()
		return calendarLoaded{data, gen}, nil
	})
}

// get returns the month and whether it predates the latest change.
func (c *calendarCache) get(ctx context.Context, month calendarMonth) ([]byte, bool, error) {
	if data, fresh, changed := c.read(month); data != nil {
		if !fresh {
			go func() { <-c.load(month) }()
		}
		return data, changed, nil
	}
	result := c.load(month)
	select {
	case loaded := <-result:
		if loaded.Err != nil {
			return nil, false, loaded.Err
		}
		value := loaded.Val.(calendarLoaded)
		c.mu.Lock()
		changed := value.gen != c.gen
		c.mu.Unlock()
		return value.data, changed, nil
	case <-ctx.Done():
		return nil, false, ctx.Err()
	}
}

func (s *cachedDetailStore) FindCalendarJSON(ctx context.Context, month calendarMonth) ([]byte, bool, error) {
	if s.calendar == nil {
		return nil, false, errors.New("calendar unavailable")
	}
	return s.calendar.get(ctx, month)
}

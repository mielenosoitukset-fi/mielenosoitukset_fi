package main

// Keeps the public caches current without asking every writer to tell us.
//
// Demonstrations change from many places: Flask admin pages, decisions, the
// Go submission paths and scripts. Instead of hooking each one, this watches a
// cheap fingerprint of the collection (document count and newest updated_at,
// the same version field the detail batch uses). When it changes, every
// in-process list is marked stale and the shared Redis namespace is cleared.
// Stale lists keep being served for a moment while the most-read ones reload,
// so a visitor never waits for the database and an edit shows within seconds.
// A writer that does not bump updated_at is not seen here and falls back to
// the normal cache lifetimes.

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"log/slog"
	"sync/atomic"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	changeWatchInterval = 10 * time.Second
	changeBatchSpacing  = 30 * time.Second
)

// changeSource is what the Store adds to enable the watch.
type changeSource interface {
	DemonstrationFingerprint(ctx context.Context) (string, error)
}

// DemonstrationFingerprint is the collection's document count (metadata only),
// the newest version value (one document) and the moderation flags of the
// series parents (a small projection of recu_demos).
func (s mongoStore) DemonstrationFingerprint(ctx context.Context) (string, error) {
	count, err := s.collection.EstimatedDocumentCount(ctx)
	if err != nil {
		return "", err
	}
	var newest bson.M
	err = s.collection.FindOne(ctx, bson.M{}, options.FindOne().
		SetSort(bson.D{{Key: versionField, Value: -1}}).
		SetProjection(bson.M{versionField: 1})).Decode(&newest)
	if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
		return "", err
	}
	// A failed series read must not stop the demonstration part from being
	// watched: it reads as "unavailable", so the next good read counts as a
	// change and purges once.
	series, err := s.seriesModerationFingerprint(ctx)
	if err != nil {
		series = "unavailable"
	}
	return fmt.Sprintf("%d:%d:%s", count, versionNumber(newest[versionField]), series), nil
}

// seriesModerationFingerprint digests the moderation flags of every series
// parent in recu_demos (approved, hide, rejected), which decide whether a
// series page is public at all. Writers of recu_demos do not keep a version
// field, so the flags themselves are read: a series hidden, rejected or
// unapproved by any writer then changes the fingerprint, and the watch purges
// html-events, which every edge-cached series page carries.
func (s mongoStore) seriesModerationFingerprint(ctx context.Context) (string, error) {
	cursor, err := s.collection.Database().Collection("recu_demos").Find(ctx, bson.M{},
		options.Find().SetProjection(bson.M{"approved": 1, "hide": 1, "rejected": 1}).SetSort(bson.D{{Key: "_id", Value: 1}}))
	if err != nil {
		return "", err
	}
	defer cursor.Close(ctx)
	digest := sha256.New()
	for cursor.Next(ctx) {
		digest.Write(cursor.Current)
	}
	if err := cursor.Err(); err != nil {
		return "", err
	}
	return hex.EncodeToString(digest.Sum(nil))[:16], nil
}

// StartChangeWatch returns at once. onChange hooks run after each detected
// change (for example clearing the shared Redis namespace).
func (s *cachedDetailStore) StartChangeWatch(onChange ...func()) error {
	source, ok := s.source.(changeSource)
	if !ok {
		return errors.New("change watch: source does not implement changeSource")
	}
	batch, _ := s.source.(batchSource)
	go s.changeLoop(source, batch, onChange, changeWatchInterval)
	go s.warmLoop()
	return nil
}

func (s *cachedDetailStore) changeLoop(source changeSource, batch batchSource, hooks []func(), interval time.Duration) {
	var last string
	var seen bool
	var failedAt time.Time
	timer := time.NewTimer(0)
	defer timer.Stop()
	for {
		select {
		case <-s.base.Done():
			return
		case <-timer.C:
		}
		ctx, cancel := context.WithTimeout(s.base, 3*time.Second)
		current, err := source.DemonstrationFingerprint(ctx)
		cancel()
		switch {
		case err != nil:
			if time.Since(failedAt) > 5*time.Minute {
				failedAt = time.Now()
				slog.Warn("cache watch: fingerprint read failed", "err", err)
			}
		case seen && current != last:
			last = current
			s.demonstrationsChanged(batch, hooks)
		default:
			last, seen = current, true
		}
		timer.Reset(jitter(interval))
	}
}

// demonstrationsChanged marks every cached list stale, clears the shared tier
// and reloads what visitors read most. It is safe to call concurrently.
func (s *cachedDetailStore) demonstrationsChanged(batch batchSource, hooks []func()) {
	for _, hook := range hooks {
		hook()
	}
	if s.listing != nil {
		s.listing.markStale()
	}
	if s.cities != nil {
		s.cities.markStale()
	}
	if s.calendar != nil {
		s.calendar.markStale()
	}
	if s.home != nil {
		s.home.markStale()
	}
	if s.series != nil {
		s.series.markStale()
	}
	if batch != nil {
		s.kickBatch(batch)
	}
	go s.warmAll()
}

// listsChangedDelay coalesces the reloads after invalidations: a loop of saves
// or decisions reloads the lists at most about once a second, not once per
// demonstration. The lists are marked changed at once (copies from before the
// change are not stored in shared caches); only the reload waits. It is
// shorter than the edge purge debounce, so the reload usually ends before the
// purge clears the host and the edge (a test keeps it shorter).
var listsChangedDelay = time.Second

// coalescer runs fn once after delay, however many times trigger is called
// meanwhile. A trigger that arrives while fn runs schedules one more run, so
// no change is missed.
type coalescer struct{ pending atomic.Bool }

// trigger schedules fn after delay unless a run is already pending, and
// reports whether it scheduled one (the first call of a burst).
func (c *coalescer) trigger(delay time.Duration, fn func()) bool {
	if !c.pending.CompareAndSwap(false, true) {
		return false
	}
	time.AfterFunc(delay, func() {
		c.pending.Store(false)
		fn()
	})
	return true
}

// listsChanged is the invalidate route's list refresh, for changes the watch
// cannot see (writes that do not bump updated_at). The first call of a burst
// marks every cached list changed at once, without loading anything: from then
// on their copies are still answered but not stored in Redis or marked
// cacheable. One coalesced run follows: it marks the lists again (covering the
// later calls of the burst), reloads the most-read ones and then calls after
// (the route clears Redis again there, so a copy stored after the first clear
// is gone). Marking only twice per run keeps the reloads that reads start
// bounded however fast the calls come.
func (s *cachedDetailStore) listsChanged(after func()) {
	scheduled := s.listsCoalesce.trigger(listsChangedDelay, func() {
		s.markListsChanged()
		s.reloadChangedLists()
		if after != nil {
			after()
		}
	})
	if scheduled {
		s.markListsChanged()
	}
}

// markListsChanged raises every list's generation without loading anything.
func (s *cachedDetailStore) markListsChanged() {
	if s.listing != nil {
		s.listing.markStale()
	}
	if s.cities != nil {
		s.cities.markStale()
	}
	if s.calendar != nil {
		s.calendar.markStale()
	}
	if s.home != nil {
		s.home.markChanged()
	}
	if s.series != nil {
		s.series.markStale()
	}
}

// reloadChangedLists reloads the lists visitors read most and returns when they
// are from the current generation. Unlike the timer's warm, it does not age the
// read counts, so a burst of invalidations does not push lists out of the hot set.
func (s *cachedDetailStore) reloadChangedLists() {
	if s.home != nil {
		s.home.reload()
	}
	if s.listing != nil {
		s.listing.reloadChanged()
	}
	if s.cities != nil {
		s.cities.warm()
	}
	if s.calendar != nil {
		s.calendar.warm()
	}
}

// kickBatch refreshes the detail entries that changed, at most once per
// changeBatchSpacing and never two at a time.
func (s *cachedDetailStore) kickBatch(batch batchSource) {
	now := time.Now().UnixNano()
	last := s.lastBatchKick.Load()
	if now-last < int64(changeBatchSpacing) || !s.lastBatchKick.CompareAndSwap(last, now) {
		return
	}
	if !s.batchRunning.CompareAndSwap(false, true) {
		return
	}
	go func() {
		defer s.batchRunning.Store(false)
		ctx, cancel := context.WithTimeout(s.base, 2*time.Minute)
		defer cancel()
		if err := s.refreshBatch(ctx, batch); err != nil {
			slog.Warn("cache watch: detail refresh failed", "err", err)
		}
	}()
}

func (s *cachedDetailStore) warmAll() {
	if s.listing != nil {
		s.listing.warm()
	}
	if s.cities != nil {
		s.cities.warm()
	}
	if s.calendar != nil {
		s.calendar.warm()
	}
}

// warmLoop reloads the most-read lists before they go stale, so the pages that
// matter most are always answered from memory.
func (s *cachedDetailStore) warmLoop() {
	if s.listing != nil {
		// A fresh process starts with the front list, not an empty cache.
		if query, err := parseListingQuery("", time.Now()); err == nil {
			key, _ := jsonKey(query)
			<-s.listing.load(key, query)
			s.listing.markHot(key)
		}
	}
	ticker := time.NewTicker(listingWarmInterval)
	defer ticker.Stop()
	for {
		select {
		case <-s.base.Done():
			return
		case <-ticker.C:
			s.warmAll()
		}
	}
}

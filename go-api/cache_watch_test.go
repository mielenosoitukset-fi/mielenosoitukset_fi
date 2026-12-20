package main

import (
	"context"
	"errors"
	"os"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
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
	if _, _, err := cache.get(ctx); err != nil {
		t.Fatal(err)
	}
	cache.markStale()
	if _, _, err := cache.get(ctx); err != nil {
		t.Fatal(err)
	}
	waitFor(t, func() bool { return source.loads.Load() == 2 })
	waitFor(t, func() bool {
		_, fresh, _ := cache.read(localDay(time.Now()))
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

func TestMongoFingerprintChangesOnInsertEditAndDelete(t *testing.T) {
	uri := os.Getenv("TEST_MONGODB_URI")
	if uri == "" {
		t.Skip("set TEST_MONGODB_URI for isolated MongoDB fingerprint integration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	defer client.Disconnect(context.Background())
	db := ciMongoDB(t, client, "moso_go_fingerprint_test_"+bson.NewObjectID().Hex(), "main")
	defer db.Drop(context.Background())
	collection := db.Collection("demonstrations")
	store := mongoStore{collection, client}
	read := func() string {
		value, err := store.DemonstrationFingerprint(ctx)
		if err != nil {
			t.Fatal(err)
		}
		return value
	}
	empty := read()
	id := bson.NewObjectID()
	base := time.Now().UTC()
	if _, err := collection.InsertOne(ctx, bson.M{"_id": id, "title": "One", versionField: base}); err != nil {
		t.Fatal(err)
	}
	inserted := read()
	if inserted == empty {
		t.Fatal("an insert did not change the fingerprint")
	}
	if _, err := collection.UpdateOne(ctx, bson.M{"_id": id}, bson.M{"$set": bson.M{"title": "Two", versionField: base.Add(time.Second)}}); err != nil {
		t.Fatal(err)
	}
	edited := read()
	if edited == inserted {
		t.Fatal("an edit that bumps updated_at did not change the fingerprint")
	}
	if read() != edited {
		t.Fatal("the fingerprint changed without a write")
	}
	if _, err := collection.DeleteOne(ctx, bson.M{"_id": id}); err != nil {
		t.Fatal(err)
	}
	if read() == edited {
		t.Fatal("a delete did not change the fingerprint")
	}
	deleted := read()
	parents := db.Collection("recu_demos")
	parent := bson.NewObjectID()
	if _, err := parents.InsertOne(ctx, bson.M{"_id": parent, "title": "Series", "approved": true}); err != nil {
		t.Fatal(err)
	}
	approved := read()
	if approved == deleted {
		t.Fatal("a new series parent did not change the fingerprint")
	}
	if _, err := parents.UpdateOne(ctx, bson.M{"_id": parent}, bson.M{"$set": bson.M{"title": "Renamed"}}); err != nil {
		t.Fatal(err)
	}
	if read() != approved {
		t.Fatal("a series edit that leaves moderation alone changed the fingerprint")
	}
	for _, change := range []bson.M{{"hide": true}, {"hide": false, "rejected": true}, {"rejected": false, "approved": false}} {
		before := read()
		if _, err := parents.UpdateOne(ctx, bson.M{"_id": parent}, bson.M{"$set": change}); err != nil {
			t.Fatal(err)
		}
		if read() == before {
			t.Fatalf("series moderation change %v did not change the fingerprint", change)
		}
	}
}

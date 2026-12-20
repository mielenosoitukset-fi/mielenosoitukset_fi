package main

import (
	"context"
	"net/http"
	"strconv"
	"strings"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// A cancellation (or any explicit change from Flask) is purged at once: no
// 2 s debounce, and never held behind the spacing of an earlier broad purge.
func TestUrgentPurgeSkipsDebounceAndSpacing(t *testing.T) {
	tp := newTestPurger(t)
	tp.purgeTags("html-events")
	tp.runNext(t)
	tp.scheduled = nil // drop the repeat
	tp.clock = tp.clock.Add(time.Second)
	tp.purgeTags("html-events") // waits for the spacing
	if tp.scheduled[0].delay != edgeBroadPurgeSpacing-time.Second {
		t.Fatalf("broad purge not spaced: %v", tp.scheduled[0].delay)
	}
	tp.purgeUrgent("html-demo-abc", "html-events")
	urgent := tp.scheduled[len(tp.scheduled)-1]
	if urgent.delay != edgeUrgentDebounce {
		t.Fatalf("urgent purge must go out at once, got %v", urgent.delay)
	}
	tp.recorder.mu.Lock()
	tp.recorder.events = nil
	tp.recorder.mu.Unlock()
	tp.scheduled = tp.scheduled[:len(tp.scheduled)-1]
	tp.clock = tp.clock.Add(urgent.delay)
	urgent.run()
	want := []string{"host-clear", `purge {"tags":["html-demo-abc","html-events"]}`}
	if got := tp.recorder.list(); strings.Join(got, "|") != strings.Join(want, "|") {
		t.Fatalf("urgent purge: %v", got)
	}
	tp.runNext(t) // the superseded spaced timer
	if got := tp.recorder.list(); len(got) != 2 {
		t.Fatalf("a superseded timer must not purge again: %v", got)
	}
}

func TestLockdownPurgeIsUrgent(t *testing.T) {
	tp := newTestPurger(t)
	tp.lastBroad = tp.clock
	tp.purgeLockdown()
	if tp.scheduled[0].delay != edgeUrgentDebounce {
		t.Fatalf("lockdown must purge at once: %v", tp.scheduled[0].delay)
	}
}

// The local budget keeps purges under Cloudflare's per-account limit: after
// the burst, work waits for a token instead of being sent and refused.
func TestPurgeBudgetHoldsWorkUntilATokenIsFree(t *testing.T) {
	tp := newTestPurger(t)
	for i := 0; i < edgeBudgetBurst; i++ {
		tp.purgeUrgent("html-demo-" + strconv.Itoa(i))
		tp.runNext(t)
		tp.scheduled = nil // drop repeats
	}
	sent := len(tp.recorder.list())
	tp.purgeUrgent("html-demo-late")
	if delay := tp.scheduled[0].delay; delay < edgeBudgetRefill-2*time.Second || delay > edgeBudgetRefill {
		t.Fatalf("with the budget spent, the purge must wait for a token: %v", delay)
	}
	tp.runNext(t)
	got := tp.recorder.list()
	if len(got) != sent+2 || got[len(got)-1] != `purge {"tags":["html-demo-late"]}` {
		t.Fatalf("held purge not sent once a token was free: %v", got[sent:])
	}
}

// A 429 is not retried at once: the batch is queued again after Retry-After.
func TestRateLimitedPurgeWaitsForRetryAfter(t *testing.T) {
	tp := newTestPurger(t)
	tp.recorder.fail, tp.recorder.failStatus, tp.recorder.retryAfter = 1, http.StatusTooManyRequests, "40"
	tp.purgeUrgent("html-demo-1", "html-events")
	tp.runNext(t)
	if len(tp.slept) != 0 {
		t.Fatalf("a 429 must not be retried at once: %v", tp.slept)
	}
	var requeue *scheduledCall
	for i := range tp.scheduled {
		if tp.scheduled[i].delay != edgeRepurgeAfter {
			requeue = &tp.scheduled[i]
		}
	}
	if requeue == nil || requeue.delay < 40*time.Second || requeue.delay > 41*time.Second {
		t.Fatalf("not queued again after Retry-After: %+v", tp.scheduled)
	}
	tp.clock = tp.clock.Add(requeue.delay)
	requeue.run()
	got := tp.recorder.list()
	if got[len(got)-1] != `purge {"tags":["html-demo-1","html-events"]}` {
		t.Fatalf("requeued purge: %v", got)
	}
	if retryAfter("nonsense") != edgeRateLimitedWait || retryAfter("99999") != 10*time.Minute {
		t.Fatal("Retry-After parsing")
	}
}

// The batch comparison reports changed and withdrawn demonstrations, which
// are purged with their detail tag; a large change falls back to html-events.
func TestBatchDiffPurgesChangedDetails(t *testing.T) {
	a, b, c, d := bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID()
	previous := map[bson.ObjectID]int64{a: 1, b: 2, c: 3, d: 0}
	current := map[bson.ObjectID]int64{a: 1, b: 5, d: 0, bson.NewObjectID(): 7}
	changed := changedPublicIDs(previous, current)
	got := map[bson.ObjectID]bool{}
	for _, id := range changed {
		got[id] = true
	}
	if len(changed) != 2 || !got[b] || !got[c] {
		t.Fatalf("changed: %v", changed)
	}
	tp := newTestPurger(t)
	tp.purgeDemonstrations([]bson.ObjectID{b})
	tp.runNext(t)
	if got := tp.recorder.list(); got[1] != `purge {"tags":["html-demo-`+b.Hex()+`","html-events"]}` {
		t.Fatalf("detail purge: %v", got)
	}
	many := make([]bson.ObjectID, edgeDetailTagLimit+1)
	for i := range many {
		many[i] = bson.NewObjectID()
	}
	wide := newTestPurger(t)
	wide.purgeDemonstrations(many)
	wide.runNext(t)
	if got := wide.recorder.list(); got[1] != `purge {"tags":["html-events"]}` {
		t.Fatalf("many changes must purge html-events in one request: %v", got)
	}
}

type fakeVersions struct{ versions map[bson.ObjectID]int64 }

func (f *fakeVersions) PublicVersions(context.Context) (map[bson.ObjectID]int64, error) {
	copied := map[bson.ObjectID]int64{}
	for id, v := range f.versions {
		copied[id] = v
	}
	return copied, nil
}

func (f *fakeVersions) FindPublicMany(_ context.Context, ids []bson.ObjectID) (map[bson.ObjectID]bson.M, error) {
	docs := map[bson.ObjectID]bson.M{}
	for _, id := range ids {
		docs[id] = bson.M{"_id": id, "title": "x"}
	}
	return docs, nil
}

// refreshBatch reports edited and withdrawn demonstrations to the purge hook,
// from the second batch on (the first has nothing to compare with).
func TestRefreshBatchReportsChangedDetails(t *testing.T) {
	edited, withdrawn, same := bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID()
	source := &fakeVersions{versions: map[bson.ObjectID]int64{edited: 1, withdrawn: 1, same: 1}}
	store := newCachedDetailStore(&fakeStore{})
	defer store.Close()
	var reported [][]bson.ObjectID
	hook := func(ids []bson.ObjectID) { reported = append(reported, ids) }
	store.detailsChanged.Store(&hook)
	if err := store.refreshBatch(context.Background(), source); err != nil || len(reported) != 0 {
		t.Fatalf("first batch: %v %v", err, reported)
	}
	source.versions[edited] = 2        // an edit, a cancellation or a move bumps updated_at
	delete(source.versions, withdrawn) // unpublished, taken down or deleted
	if err := store.refreshBatch(context.Background(), source); err != nil || len(reported) != 1 {
		t.Fatalf("second batch: %v %v", err, reported)
	}
	got := map[bson.ObjectID]bool{}
	for _, id := range reported[0] {
		got[id] = true
	}
	if len(got) != 2 || !got[edited] || !got[withdrawn] {
		t.Fatalf("reported %v", reported[0])
	}
	if err := store.refreshBatch(context.Background(), source); err != nil || len(reported) != 1 {
		t.Fatalf("an unchanged batch must report nothing: %v", reported)
	}
}

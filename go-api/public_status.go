package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Gate policy when the lockdown status read fails (timeout, connection error):
//   - A read that says "locked" applies at once and is sticky: a failed read
//     never reopens a site that was locked.
//   - After a read that said "not locked", a failed read keeps that answer for
//     availabilityGrace (default 15 minutes, PUBLIC_GATE_STALE_SECONDS). After
//     that the gate fails closed.
//   - A process that never had a successful answer (restart during a database
//     outage) stays open.
//   - The local emergency override closes the gate on every failed read, in
//     every state above.
//
// The lockdown lives in the same database, so an outage cannot be used to
// bypass it: a locked answer is sticky and a new lockdown cannot be written
// while the database is down. See docs/decisions.md.
var availabilityGrace = gateStaleWindow()

func gateStaleWindow() time.Duration {
	if n, err := strconv.Atoi(os.Getenv("PUBLIC_GATE_STALE_SECONDS")); err == nil && n > 0 {
		return time.Duration(n) * time.Second
	}
	return 15 * time.Minute
}

// lockdownOverride reports the local emergency override: environment
// PUBLIC_LOCKDOWN_OVERRIDE=closed, or the file named by
// PUBLIC_LOCKDOWN_OVERRIDE_FILE (default /etc/mielenosoitukset/lockdown-override)
// existing. It only applies while status reads fail; a successful read wins.
var lockdownOverride = func() bool {
	if os.Getenv("PUBLIC_LOCKDOWN_OVERRIDE") == "closed" {
		return true
	}
	path := os.Getenv("PUBLIC_LOCKDOWN_OVERRIDE_FILE")
	if path == "" {
		path = "/etc/mielenosoitukset/lockdown-override"
	}
	_, err := os.Stat(path)
	return err == nil
}

// gateReadFailures counts failed status reads since start (logged, not exported).
var gateReadFailures atomic.Int64

// clock is replaceable in tests.
var clock = time.Now

// gateWaitBudget is how long a request waits for a status read already in
// flight once an earlier read has finished. A slow database then costs each request
// at most this much instead of the whole read; a read that is not back in time
// is used by the requests after it. Replaceable in tests.
var gateWaitBudget = 50 * time.Millisecond

// stuckReadAfter is when a status read that ignored its one-second timeout
// counts as failed, once the gate has had a successful answer: the failed-read
// rules below then decide and a new read starts. The stuck read's late answer is
// dropped, except a late "locked", which always applies. Replaceable in tests.
var stuckReadAfter = 2 * time.Second

var errStuckRead = errors.New("lockdown status read did not finish")

// The gate is outside response caches, including Redis. One coalesced Mongo
// read per second per process bounds activation latency without a read per hit.
// onClose hooks run once each time the gate turns from open to closed (the
// edge purge empties every marked page and the front page, whose cached
// copies never reach this gate).
// The read runs on its own, not under the lock: while it is in flight, other
// requests use the last answer (after waiting at most gateWaitBudget), so a slow
// database does not queue every request, cached ones included, behind one read.
// With the local override present, a request that finds the read still in
// flight after that wait is closed, as it was when every request waited for the
// read. Until the gate has had a successful answer, every request waits for the
// read in flight however long it takes, as before, so a process started during
// a lockdown never serves before it has asked.
func publicAvailability(next http.Handler, read func(context.Context) (bool, error), onClose ...func()) http.Handler {
	var mu sync.Mutex
	var checked, lastOpen, lastLog, readStarted time.Time
	var locked, answered, everLocked, wasClosed bool
	var readErr error
	var inflight chan struct{}
	var generation uint64
	readSafely := func() (isLocked bool, err error) {
		// The read runs outside any request, where a panic would end the
		// process; it counts as a failed read instead.
		defer func() {
			if p := recover(); p != nil {
				err = fmt.Errorf("lockdown status read panicked: %v", p)
			}
		}()
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		return read(ctx)
	}
	// apply records a read's outcome. Called with mu held.
	apply := func(isLocked bool, err error) {
		locked, readErr = isLocked, err
		checked = clock()
		switch {
		case readErr != nil:
			n := gateReadFailures.Add(1)
			if checked.Sub(lastLog) >= 30*time.Second {
				lastLog = checked
				log.Printf("public gate: lockdown status read failed (%d since start, answered=%t, locked=%t): %v", n, answered, everLocked, readErr)
			}
		case locked:
			answered, everLocked, lastOpen = true, true, time.Time{}
		default:
			answered, everLocked, lastOpen = true, false, checked
		}
	}
	refresh := func(done chan struct{}, mine uint64) {
		isLocked, err := readSafely()
		mu.Lock()
		defer mu.Unlock()
		if mine != generation {
			// Abandoned as stuck; its waiters were released then. A late
			// "locked" still applies, so a lockdown is never dropped; a late
			// "open" or failure is dropped, as a newer read may have answered.
			if err == nil && isLocked {
				apply(true, nil)
			}
			return
		}
		apply(isLocked, err)
		inflight = nil
		close(done)
	}
	// abandonStuck gives up on a read in flight for stuckReadAfter. Before the
	// first successful answer it never does: requests wait for the read, as
	// before. Called with mu held.
	abandonStuck := func() {
		if answered && inflight != nil && clock().Sub(readStarted) >= stuckReadAfter {
			generation++
			apply(false, errStuckRead)
			close(inflight)
			inflight = nil
		}
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// The campaign page stays readable during a lockdown (it is what the
		// maintenance page links to), so its two read endpoints pass.
		if r.URL.Path == "/health" || r.URL.Path == "/api/status" ||
			r.URL.Path == campaignPublicationPath || r.URL.Path == fundraisingDetailsPath {
			next.ServeHTTP(w, r)
			return
		}
		mu.Lock()
		abandonStuck()
		if inflight == nil && clock().Sub(checked) >= time.Second {
			inflight = make(chan struct{})
			generation++
			readStarted = clock()
			go refresh(inflight, generation)
		}
		wait, waitAll := inflight, !answered
		mu.Unlock()
		waitedOut, gone := false, false
		switch {
		case wait == nil:
		case waitAll:
			select {
			case <-wait:
			case <-r.Context().Done():
				gone = true
			}
		default:
			timer := time.NewTimer(gateWaitBudget)
			select {
			case <-wait:
			case <-timer.C:
				waitedOut = true
			}
			timer.Stop()
		}
		mu.Lock()
		abandonStuck()
		unavailable := locked
		if readErr != nil {
			switch {
			case lockdownOverride(), everLocked:
				unavailable = true
			case !answered:
				unavailable = false
			default:
				unavailable = clock().Sub(lastOpen) > availabilityGrace
			}
		}
		if (waitedOut && inflight == wait && lockdownOverride()) || gone {
			// The override closes while a read is still pending, as when
			// every request waited for it; a client that left gets no page.
			unavailable = true
		}
		closing := unavailable && !wasClosed
		wasClosed = unavailable
		mu.Unlock()
		if closing {
			for _, hook := range onClose {
				go hook()
			}
		}
		if r.URL.Path == "/api/public-status" {
			w.Header().Set("Cache-Control", "no-store")
			writeJSON(w, http.StatusOK, map[string]bool{"available": !unavailable})
			return
		}
		if unavailable {
			w.Header().Set("Cache-Control", "no-store")
			w.Header().Set("Retry-After", "60")
			writeError(w, http.StatusServiceUnavailable, "service temporarily unavailable")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func readPublicLockdown(db *mongo.Database) func(context.Context) (bool, error) {
	return func(ctx context.Context) (bool, error) {
		count, err := db.Collection("panic").CountDocuments(ctx, bson.M{
			"name": bson.M{"$in": bson.A{"global", "security"}}, "panic": true,
		})
		return count > 0, err
	}
}

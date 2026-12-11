package main

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestPublicGatePrecedesCachedResponsesAndPreservesHealth(t *testing.T) {
	lockdownOverride = func() bool { return true }
	defer func() { lockdownOverride = func() bool { return false } }()
	for _, failed := range []bool{false, true} {
		calls, served := 0, 0
		handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			served++
			w.WriteHeader(200)
		}), func(context.Context) (bool, error) {
			calls++
			if failed {
				return false, errors.New("database unavailable")
			}
			return true, nil
		})
		for _, path := range []string{"/api/home", "/api/demonstrations", "/api/submit"} {
			w := httptest.NewRecorder()
			handler.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
			if w.Code != 503 || w.Header().Get("Cache-Control") != "no-store" {
				t.Fatal(path, w.Code)
			}
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/health", nil))
		if served != 1 || calls != 1 || w.Code != 200 {
			t.Fatal(served, calls, w.Code)
		}
		// The campaign page the maintenance page links to keeps its reads.
		for _, path := range []string{campaignPublicationPath, fundraisingDetailsPath} {
			w = httptest.NewRecorder()
			handler.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
			if w.Code != 200 {
				t.Fatal(path, w.Code)
			}
		}
		served -= 2
		w = httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/public-status", nil))
		if w.Code != 200 || w.Body.String() != "{\"available\":false}\n" {
			t.Fatal(w.Code, w.Body.String())
		}
	}
}

func gateHarness(t *testing.T) (status func() int, set func(locked bool, err error), advance func(time.Duration)) {
	now := time.Date(2026, 11, 17, 12, 0, 0, 0, time.UTC)
	clock = func() time.Time { return now }
	lockdownOverride = func() bool { return false }
	// The fake reads answer at once; a long budget keeps every request on the fresh answer.
	gateWaitBudget = 5 * time.Second
	t.Cleanup(func() { clock = time.Now; gateWaitBudget = 50 * time.Millisecond })
	var locked bool
	var err error
	handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(context.Context) (bool, error) { return locked, err })
	status = func() int {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/home", nil))
		return w.Code
	}
	set = func(l bool, e error) { locked, err = l, e }
	advance = func(d time.Duration) { now = now.Add(d) }
	return
}

var errDown = errors.New("database unavailable")

func TestGateStaysOpenWhenReadFailsAfterOpen(t *testing.T) {
	status, set, advance := gateHarness(t)
	set(false, nil)
	if status() != 200 {
		t.Fatal("open read opens")
	}
	set(false, errDown)
	advance(2 * time.Second)
	if status() != 200 {
		t.Fatal("failed read keeps the open answer")
	}
	advance(availabilityGrace - 10*time.Second)
	if status() != 200 {
		t.Fatal("still open inside the window")
	}
	advance(time.Minute)
	if status() != 503 {
		t.Fatal("a failure outlasting the window closes")
	}
	set(false, nil)
	advance(2 * time.Second)
	if status() != 200 {
		t.Fatal("recovery reopens")
	}
}

func TestGateStaysLockedWhenReadFailsAfterLock(t *testing.T) {
	status, set, advance := gateHarness(t)
	set(false, nil)
	status()
	set(true, nil)
	advance(2 * time.Second)
	if status() != 503 {
		t.Fatal("lockdown applies at once")
	}
	set(false, errDown)
	for i := 0; i < 3; i++ {
		advance(availabilityGrace)
		if status() != 503 {
			t.Fatal("a failed read must not reopen a locked site")
		}
	}
	set(false, nil)
	advance(2 * time.Second)
	if status() != 200 {
		t.Fatal("an explicit open read reopens")
	}
}

func TestGateRestartDuringOutage(t *testing.T) {
	status, set, advance := gateHarness(t)
	set(false, errDown)
	if status() != 200 {
		t.Fatal("no answer yet and no override: stay open")
	}
	advance(time.Hour)
	if status() != 200 {
		t.Fatal("still open: nothing ever said locked")
	}
	lockdownOverride = func() bool { return true }
	advance(2 * time.Second)
	if status() != 503 {
		t.Fatal("emergency override closes")
	}
	set(false, nil)
	advance(2 * time.Second)
	if status() != 200 {
		t.Fatal("a successful open read wins over the override")
	}
}

func TestOverrideClosesAfterOpenAnswerWhenReadFails(t *testing.T) {
	status, set, advance := gateHarness(t)
	set(false, nil)
	if status() != 200 {
		t.Fatal("open")
	}
	set(false, errDown)
	advance(2 * time.Second)
	lockdownOverride = func() bool { return true }
	if status() != 503 {
		t.Fatal("override must close within the stale window")
	}
}

// A slow status read must not hold every request: once a read has finished,
// requests wait at most the budget and use the last answer, and only one read is
// in flight. The slow read's answer applies as soon as it arrives.
func TestSlowStatusReadDoesNotQueueRequests(t *testing.T) {
	now := time.Date(2026, 12, 11, 12, 0, 0, 0, time.UTC)
	var nowMu sync.Mutex
	clock = func() time.Time { nowMu.Lock(); defer nowMu.Unlock(); return now }
	lockdownOverride = func() bool { return false }
	gateWaitBudget = 20 * time.Millisecond
	t.Cleanup(func() { clock = time.Now; gateWaitBudget = 50 * time.Millisecond })
	var calls atomic.Int64
	release := make(chan struct{})
	var slow atomic.Bool
	handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(ctx context.Context) (bool, error) {
			calls.Add(1)
			if slow.Load() {
				select {
				case <-release:
					return true, nil // the slow read reports a lockdown
				case <-ctx.Done():
					return false, ctx.Err()
				}
			}
			return false, nil
		})
	status := func() int {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/home", nil))
		return w.Code
	}
	if status() != 200 || calls.Load() != 1 {
		t.Fatal("first read answers open")
	}
	slow.Store(true)
	nowMu.Lock()
	now = now.Add(2 * time.Second)
	nowMu.Unlock()
	var wg sync.WaitGroup
	start := time.Now()
	for range 50 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if code := status(); code != 200 {
				t.Errorf("request during the slow read got %d", code)
			}
		}()
	}
	wg.Wait()
	if took := time.Since(start); took > 500*time.Millisecond {
		t.Fatalf("requests waited %v for a slow status read", took)
	}
	if calls.Load() != 2 {
		t.Fatalf("%d reads in flight, want one coalesced read", calls.Load()-1)
	}
	close(release)
	deadline := time.Now().Add(2 * time.Second)
	for status() != 503 {
		if time.Now().After(deadline) {
			t.Fatal("the lockdown from the slow read never applied")
		}
		time.Sleep(5 * time.Millisecond)
	}
}

// Until a first read has finished, requests wait for it, so a process started
// during a lockdown never serves an answer it has not asked for.
func TestFirstReadIsAwaited(t *testing.T) {
	lockdownOverride = func() bool { return false }
	gateWaitBudget = time.Millisecond
	t.Cleanup(func() { gateWaitBudget = 50 * time.Millisecond })
	handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(context.Context) (bool, error) { time.Sleep(30 * time.Millisecond); return true, nil })
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/home", nil))
	if w.Code != 503 {
		t.Fatalf("first request during a lockdown got %d", w.Code)
	}
}

// slowGate is a gate whose reads the test controls: each read returns the
// current answer, or, while hold is set, blocks until released (honouring its
// context only when honourCtx is set).
type slowGate struct {
	t         *testing.T
	handler   http.Handler
	mu        sync.Mutex
	now       time.Time
	locked    bool
	err       error
	hold      chan struct{}
	honourCtx bool
	calls     atomic.Int64
}

func newSlowGate(t *testing.T, override bool) *slowGate {
	g := &slowGate{t: t, now: time.Date(2026, 12, 11, 12, 0, 0, 0, time.UTC)}
	clock = func() time.Time { g.mu.Lock(); defer g.mu.Unlock(); return g.now }
	lockdownOverride = func() bool { return override }
	gateWaitBudget = 20 * time.Millisecond
	t.Cleanup(func() { clock = time.Now; gateWaitBudget = 50 * time.Millisecond; stuckReadAfter = 2 * time.Second })
	g.handler = publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(ctx context.Context) (bool, error) {
			g.calls.Add(1)
			g.mu.Lock()
			hold, honour := g.hold, g.honourCtx
			g.mu.Unlock()
			if hold != nil {
				if honour {
					select {
					case <-hold:
					case <-ctx.Done():
						return false, ctx.Err()
					}
				} else {
					<-hold
				}
			}
			g.mu.Lock()
			defer g.mu.Unlock()
			return g.locked, g.err
		})
	return g
}

func (g *slowGate) status() int {
	w := httptest.NewRecorder()
	g.handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/home", nil))
	return w.Code
}

func (g *slowGate) set(locked bool, err error) {
	g.mu.Lock()
	g.locked, g.err = locked, err
	g.mu.Unlock()
}
func (g *slowGate) advance(d time.Duration) { g.mu.Lock(); g.now = g.now.Add(d); g.mu.Unlock() }
func (g *slowGate) holdReads(honourCtx bool) chan struct{} {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.hold, g.honourCtx = make(chan struct{}), honourCtx
	return g.hold
}

// statuses sends n concurrent requests and returns their codes.
func (g *slowGate) statuses(n int) []int {
	codes := make([]int, n)
	var wg sync.WaitGroup
	for i := range n {
		wg.Add(1)
		go func() { defer wg.Done(); codes[i] = g.status() }()
	}
	wg.Wait()
	return codes
}

// settle waits until a released read's answer shows, so no read is still
// running when the test restores the package clock.
func (g *slowGate) settle(want int) {
	deadline := time.Now().Add(2 * time.Second)
	for g.status() != want {
		if time.Now().After(deadline) {
			g.t.Fatalf("the released read never applied (want %d)", want)
		}
		time.Sleep(2 * time.Millisecond)
	}
}

func allEqual(codes []int, want int) bool {
	for _, c := range codes {
		if c != want {
			return false
		}
	}
	return true
}

// While a slow read is in flight, a lockdown already read keeps every request out.
func TestSlowReadKeepsKnownLockdown(t *testing.T) {
	g := newSlowGate(t, false)
	g.set(true, nil)
	if g.status() != 503 {
		t.Fatal("a lockdown read closes the gate")
	}
	g.set(false, nil) // the slow read would reopen, but has not answered yet
	release := g.holdReads(true)
	g.advance(2 * time.Second)
	if codes := g.statuses(20); !allEqual(codes, 503) {
		t.Fatalf("requests during a slow read after a lockdown got %v", codes)
	}
	close(release)
	g.settle(200)
}

// After a failed read with the local override present, a slow read in flight
// does not reopen the gate.
func TestSlowReadKeepsOverrideAfterFailure(t *testing.T) {
	g := newSlowGate(t, true)
	g.set(false, nil)
	if g.status() != 200 {
		t.Fatal("an open read opens even with the override present")
	}
	g.set(false, errDown)
	g.advance(2 * time.Second)
	if g.status() != 503 {
		t.Fatal("a failed read with the override present closes the gate")
	}
	release := g.holdReads(true)
	g.advance(2 * time.Second)
	if codes := g.statuses(20); !allEqual(codes, 503) {
		t.Fatalf("requests during a slow read after a failed read got %v", codes)
	}
	g.set(false, nil)
	close(release)
	g.settle(200)
}

// A read that ignores its timeout counts as failed once stuckReadAfter has
// passed: the failed-read rules decide, a new read starts and the stuck read's
// late answer is dropped.
func TestStuckReadCountsAsFailed(t *testing.T) {
	g := newSlowGate(t, false)
	if g.status() != 200 {
		t.Fatal("first read answers open")
	}
	failures := gateReadFailures.Load()
	stuck := g.holdReads(false)
	g.advance(2 * time.Second)
	if g.status() != 200 || g.calls.Load() != 2 {
		t.Fatal("the last answer serves while the read is slow")
	}
	g.advance(stuckReadAfter)
	if g.status() != 200 {
		t.Fatal("a stuck read after an open answer stays open inside the grace window")
	}
	if gateReadFailures.Load() != failures+1 {
		t.Fatal("a stuck read counts as a failed read")
	}
	g.mu.Lock()
	g.hold = nil
	g.mu.Unlock()
	g.set(true, nil)
	g.advance(2 * time.Second)
	if g.status() != 503 || g.calls.Load() != 3 {
		t.Fatalf("a new read starts after a stuck one (%d reads)", g.calls.Load())
	}
	g.set(false, nil)
	close(stuck) // the stuck read now answers "open"; its answer is dropped
	time.Sleep(20 * time.Millisecond)
	if g.status() != 503 {
		t.Fatal("a stuck read's late answer overrode a newer lockdown")
	}
	g.advance(2 * time.Second)
	if g.status() != 200 {
		t.Fatal("a fresh open read reopens")
	}
}

// returnsWithin reports whether f returns within d of real time, so a test can
// show that a request is still waiting for a held read.
func returnsWithin(d time.Duration, f func() int) (int, bool) {
	got := make(chan int, 1)
	go func() { got <- f() }()
	select {
	case code := <-got:
		return code, true
	case <-time.After(d):
		return 0, false
	}
}

// waitFor polls status (without moving the clock, so no new read starts) until
// it returns want.
func (g *slowGate) waitFor(want int, why string) {
	deadline := time.Now().Add(2 * time.Second)
	for g.status() != want {
		if time.Now().After(deadline) {
			g.t.Fatalf("%s: want %d", why, want)
		}
		time.Sleep(2 * time.Millisecond)
	}
}

// A stuck read after a known lockdown counts as failed and never reopens the
// gate; its late "open" answer is dropped.
func TestStuckReadAfterKnownLockdownStaysClosed(t *testing.T) {
	g := newSlowGate(t, false)
	g.set(true, nil)
	if g.status() != 503 {
		t.Fatal("a lockdown read closes the gate")
	}
	g.set(false, nil) // the stuck read will answer "open" when released
	release := g.holdReads(false)
	g.advance(2 * time.Second)
	if g.status() != 503 {
		t.Fatal("a known lockdown holds while the read is slow")
	}
	failures := gateReadFailures.Load()
	g.advance(stuckReadAfter)
	if g.status() != 503 {
		t.Fatal("a stuck read after a known lockdown reopened the gate")
	}
	if gateReadFailures.Load() != failures+1 {
		t.Fatal("a stuck read counts as a failed read")
	}
	close(release)
	time.Sleep(20 * time.Millisecond)
	if g.status() != 503 {
		t.Fatal("a stuck read's late 'open' reopened a known lockdown")
	}
}

// A stuck read's late "locked" answer applies: a lockdown is never dropped.
func TestStuckReadLateLockedApplies(t *testing.T) {
	g := newSlowGate(t, false)
	if g.status() != 200 {
		t.Fatal("first read answers open")
	}
	g.set(true, nil) // the stuck read will answer "locked" when released
	release := g.holdReads(false)
	g.advance(2 * time.Second)
	if g.status() != 200 {
		t.Fatal("the last answer serves while the read is slow")
	}
	g.advance(stuckReadAfter)
	if g.status() != 200 {
		t.Fatal("a stuck read after an open answer stays open inside the grace window")
	}
	close(release)
	g.waitFor(503, "a stuck read's late 'locked' must apply")
}

// With the local override present, a request that finds a read still in flight
// after the wait budget is closed, as when every request waited for the read.
func TestOverrideClosesWhileReadPending(t *testing.T) {
	g := newSlowGate(t, true)
	if g.status() != 200 {
		t.Fatal("a successful open read wins over the override")
	}
	release := g.holdReads(false)
	g.advance(2 * time.Second)
	if codes := g.statuses(20); !allEqual(codes, 503) {
		t.Fatalf("with the override, requests during a pending read got %v", codes)
	}
	close(release)
	g.waitFor(200, "the pending read answered open")
}

// Until the gate has had a successful answer, a request waits for the read in
// flight however long it takes, as before: it never serves "open" on a stuck
// first read, and a lockdown that read returns applies to it.
func TestFirstReadIsAwaitedPastTheStuckLimit(t *testing.T) {
	g := newSlowGate(t, false)
	g.set(true, nil)
	release := g.holdReads(false)
	waiting := make(chan int, 1)
	go func() { waiting <- g.status() }()
	time.Sleep(20 * time.Millisecond)
	g.advance(stuckReadAfter + time.Second)
	if _, done := returnsWithin(50*time.Millisecond, g.status); done {
		t.Fatal("a request served before the first read answered")
	}
	close(release)
	if code := <-waiting; code != 503 {
		t.Fatalf("the first request during a lockdown got %d", code)
	}
	g.waitFor(503, "the first read's lockdown applies")
}

// After a failed first read (a restart during a database outage), the next
// read is awaited too: with no successful answer yet, nothing serves "open"
// while a read is pending.
func TestReadAfterFailedFirstReadIsAwaited(t *testing.T) {
	g := newSlowGate(t, false)
	g.set(false, errDown)
	if g.status() != 200 {
		t.Fatal("no answer yet: a failed read stays open")
	}
	g.set(true, nil)
	release := g.holdReads(false)
	g.advance(2 * time.Second)
	if _, done := returnsWithin(50*time.Millisecond, g.status); done {
		t.Fatal("a request served open while the read after a failed first read was pending")
	}
	close(release)
	g.waitFor(503, "the read's lockdown applies")
}

// Requests overlap reads that are completing, so the answer step must read the
// gate state under its lock. Run with -race: without the lock the detector
// reports the races.
func TestConcurrentRequestsWhileReadsComplete(t *testing.T) {
	var ticks atomic.Int64
	base := time.Date(2026, 12, 11, 12, 0, 0, 0, time.UTC)
	clock = func() time.Time { return base.Add(time.Duration(ticks.Add(int64(300 * time.Millisecond)))) }
	lockdownOverride = func() bool { return false }
	gateWaitBudget = time.Millisecond
	var reads atomic.Int64
	handler := publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(context.Context) (bool, error) { reads.Add(1); return false, nil })
	var wg sync.WaitGroup
	var bad atomic.Int64
	for range 8 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for range 500 {
				w := httptest.NewRecorder()
				handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/home", nil))
				if w.Code != 200 {
					bad.Add(1)
				}
			}
		}()
	}
	wg.Wait()
	time.Sleep(50 * time.Millisecond) // let the last reads finish before the clock is restored
	t.Cleanup(func() { clock = time.Now; gateWaitBudget = 50 * time.Millisecond })
	if bad.Load() != 0 {
		t.Fatalf("%d requests were closed with every read answering open", bad.Load())
	}
	if reads.Load() < 100 {
		t.Fatalf("reads kept completing during the requests: %d", reads.Load())
	}
}

func TestPanickingStatusReadCountsAsFailure(t *testing.T) {
	g := newSlowGate(t, false)
	var panicked atomic.Bool
	g.handler = publicAvailability(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(200) }),
		func(context.Context) (bool, error) {
			g.calls.Add(1)
			if !panicked.Swap(true) {
				panic("boom")
			}
			return true, nil
		})
	failures := gateReadFailures.Load()
	if code := g.status(); code != 200 {
		t.Fatalf("a panicking first read is a failed read and stays open, got %d", code)
	}
	if gateReadFailures.Load() != failures+1 {
		t.Fatal("a panicking read counts as a failed read")
	}
	g.advance(2 * time.Second)
	if g.status() != 503 || g.calls.Load() != 2 {
		t.Fatal("reads continue after a panic")
	}
}

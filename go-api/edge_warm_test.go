package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func warmHeader(values ...string) http.Header {
	header := http.Header{}
	for i := 0; i+1 < len(values); i += 2 {
		header.Set(values[i], values[i+1])
	}
	return header
}

func TestEdgeWarmNextWaitsUntilJustAfterExpiry(t *testing.T) {
	cases := []struct {
		name     string
		status   int
		header   http.Header
		min, max time.Duration
	}{
		{"fresh miss waits a full lifetime", 200, warmHeader("Cf-Cache-Status", "MISS"), edgeWarmTTL + edgeWarmSlack, edgeWarmTTL + edgeWarmSlack + time.Second},
		{"hit waits for the rest of the lifetime", 200, warmHeader("Cf-Cache-Status", "HIT", "Age", "100"), 202 * time.Second, 203 * time.Second},
		{"old hit waits the minimum", 200, warmHeader("Cf-Cache-Status", "HIT", "Age", "299"), edgeWarmMinWait, edgeWarmMinWait + time.Second},
		{"age past the lifetime waits the minimum", 200, warmHeader("Cf-Cache-Status", "HIT", "Age", "9000"), edgeWarmMinWait, edgeWarmMinWait + time.Second},
		{"bad age counts as zero", 200, warmHeader("Cf-Cache-Status", "EXPIRED", "Age", "x"), edgeWarmTTL + edgeWarmSlack, edgeWarmTTL + edgeWarmSlack + time.Second},
		{"bypass backs off", 200, warmHeader("Cf-Cache-Status", "BYPASS"), edgeWarmBackoff, edgeWarmBackoff},
		{"dynamic backs off", 200, warmHeader("Cf-Cache-Status", "DYNAMIC"), edgeWarmBackoff, edgeWarmBackoff},
		{"no edge backs off", 200, warmHeader(), edgeWarmBackoff, edgeWarmBackoff},
		{"server error backs off", 503, warmHeader("Cf-Cache-Status", "MISS"), edgeWarmBackoff, edgeWarmBackoff},
		{"redirect backs off", 308, warmHeader("Cf-Cache-Status", "HIT"), edgeWarmBackoff, edgeWarmBackoff},
		{"forbidden leaves the edge alone", 403, warmHeader(), edgeWarmProtectedBackoff, edgeWarmProtectedBackoff},
		{"rate limit leaves the edge alone", 429, warmHeader(), edgeWarmProtectedBackoff, edgeWarmProtectedBackoff},
		{"challenge leaves the edge alone", 200, warmHeader("Cf-Mitigated", "challenge", "Cf-Cache-Status", "HIT"), edgeWarmProtectedBackoff, edgeWarmProtectedBackoff},
	}
	for _, tc := range cases {
		got := edgeWarmNext(tc.status, tc.header)
		if got < tc.min || got > tc.max {
			t.Errorf("%s: wait %s, want %s..%s", tc.name, got, tc.min, tc.max)
		}
	}
}

func testWarmer(t *testing.T) *edgeWarmer {
	t.Helper()
	w := newEdgeWarmer(true, "https://example.test/ignored/path")
	if w == nil {
		t.Fatal("warmer off with an https origin")
	}
	w.afterChange = 50 * time.Millisecond
	return w
}

// warmServer answers with the given status and cache status and reports each request.
func warmServer(t *testing.T, status int, cache string, hold <-chan struct{}) (*httptest.Server, <-chan string) {
	t.Helper()
	requests := make(chan string, 16)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests <- r.URL.Path
		if hold != nil {
			<-hold
		}
		w.Header().Set("Cf-Cache-Status", cache)
		w.WriteHeader(status)
	}))
	t.Cleanup(server.Close)
	return server, requests
}

func expectRequest(t *testing.T, requests <-chan string, within time.Duration, what string) {
	t.Helper()
	select {
	case <-requests:
	case <-time.After(within):
		t.Fatalf("no request: %s", what)
	}
}

func expectNoRequest(t *testing.T, requests <-chan string, during time.Duration, what string) {
	t.Helper()
	select {
	case <-requests:
		t.Fatalf("unexpected request: %s", what)
	case <-time.After(during):
	}
}

func TestEdgeWarmAsksLikeAnAnonymousVisitor(t *testing.T) {
	var seen *http.Request
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		seen = r
		if r.URL.Path == "/moved" {
			http.Redirect(w, r, "/elsewhere", http.StatusFound)
			return
		}
		w.Header().Set("Cf-Cache-Status", "HIT")
		w.Header().Set("Age", "290")
		_, _ = w.Write([]byte("<html></html>"))
	}))
	defer server.Close()
	warmer := testWarmer(t)
	if got := warmer.warm(context.Background(), server.URL+"/"); got > edgeWarmMinWait+time.Second+edgeWarmSlack {
		t.Fatalf("wait %s after an old hit", got)
	}
	if seen.Header.Get("Cookie") != "" || seen.Header.Get("Authorization") != "" || seen.Header.Get("Dnt") != "" {
		t.Fatalf("warm request carried visitor state: %v", seen.Header)
	}
	if seen.Header.Get("User-Agent") != edgeWarmUserAgent {
		t.Fatalf("user agent %q", seen.Header.Get("User-Agent"))
	}
	if got := warmer.warm(context.Background(), server.URL+"/moved"); got != edgeWarmBackoff || seen.URL.Path != "/moved" {
		t.Fatalf("redirect followed or not backed off: wait %s, last path %s", got, seen.URL.Path)
	}
}

func TestEdgeWarmOffUnlessEnabledWithAnHTTPSOrigin(t *testing.T) {
	if newEdgeWarmer(false, "https://example.test") != nil {
		t.Fatal("warmer on without EDGE_WARM_ENABLED")
	}
	for _, origin := range []string{"", "http://example.test", "https://user@example.test", "/relative"} {
		if newEdgeWarmer(true, origin) != nil {
			t.Fatalf("warmer on with origin %q", origin)
		}
	}
	var off *edgeWarmer
	off.run(context.Background())
	off.contentChanged()
	t.Setenv("EDGE_WARM_ENABLED", "yes")
	if edgeWarmEnabledFromEnv() {
		t.Fatal("only the exact value on enables warming")
	}
	t.Setenv("EDGE_WARM_ENABLED", "on")
	if !edgeWarmEnabledFromEnv() {
		t.Fatal("on does not enable warming")
	}
}

func TestEdgeWarmPagesFollowTheOrigin(t *testing.T) {
	w := testWarmer(t)
	if len(w.pages) != len(edgeWarmPaths) || w.pages[0] != "https://example.test/" || w.pages[1] != "https://example.test/demonstrations" {
		t.Fatalf("pages %v", w.pages)
	}
}

func TestEdgeWarmChangeRewarmsAfterThePurge(t *testing.T) {
	server, requests := warmServer(t, 200, "MISS", nil)
	w := testWarmer(t)
	w.wakes = w.wakes[:1]
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go w.loop(ctx, server.URL+"/", time.Hour, w.wakes[0])
	w.contentChanged()
	expectNoRequest(t, requests, 20*time.Millisecond, "a change must wait for the purge")
	expectRequest(t, requests, time.Second, "re-warm after a change")
}

func TestEdgeWarmChangeNeverOverridesABackoff(t *testing.T) {
	server, requests := warmServer(t, 429, "", nil)
	w := testWarmer(t)
	w.wakes = w.wakes[:1]
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go w.loop(ctx, server.URL+"/", 0, w.wakes[0])
	expectRequest(t, requests, time.Second, "first request")
	time.Sleep(20 * time.Millisecond)
	w.contentChanged()
	expectNoRequest(t, requests, 300*time.Millisecond, "a change during a 429 back-off")
}

func TestEdgeWarmKeepsAChangeThatCameDuringARequest(t *testing.T) {
	hold := make(chan struct{})
	server, requests := warmServer(t, 200, "MISS", hold)
	w := testWarmer(t)
	w.wakes = w.wakes[:1]
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go w.loop(ctx, server.URL+"/", 0, w.wakes[0])
	expectRequest(t, requests, time.Second, "first request")
	w.contentChanged()
	close(hold)
	expectRequest(t, requests, time.Second, "re-warm for the change made during the request")
}

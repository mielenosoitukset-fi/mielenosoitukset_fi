package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"regexp"
	"strings"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/event"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

var serverTimingPart = regexp.MustCompile(`^(db;dur=\d+\.\d;desc="\d+ ops"|redis;dur=\d+\.\d|encode;dur=\d+\.\d|cache;desc=(hit|miss|bypass)|total;dur=\d+\.\d)$`)

func checkServerTimingFormat(t *testing.T, header string) {
	t.Helper()
	if header == "" {
		t.Fatal("Server-Timing missing")
	}
	for _, part := range strings.Split(header, ", ") {
		if !serverTimingPart.MatchString(part) {
			t.Fatalf("unexpected Server-Timing part %q in %q", part, header)
		}
	}
	if !strings.Contains(header, "total;dur=") {
		t.Fatalf("total missing: %q", header)
	}
}

func TestServerTimingHeaderFormat(t *testing.T) {
	start := time.Unix(1000, 0)
	timing := newRequestTiming(start)
	timing.add("db", 1500*time.Microsecond)
	timing.add("db", 2*time.Millisecond)
	timing.add("redis", 300*time.Microsecond)
	timing.add("secret-name", time.Second)
	timing.add("encode", -time.Millisecond)
	var missing *requestTiming
	missing.add("db", time.Millisecond) // a request without timing is a no-op
	got := timing.header(start.Add(12*time.Millisecond), "HIT")
	if got != `db;dur=3.5;desc="2 ops", redis;dur=0.3, cache;desc=hit, total;dur=12.0` {
		t.Fatalf("header: %q", got)
	}
	if got := timing.header(start, "something-else"); strings.Contains(got, "cache") {
		t.Fatalf("unknown cache outcome leaked: %q", got)
	}
}

// The handler times encoding through the cache buffer, and the shared cache
// reports its Redis time and outcome; nothing from the request appears.
func TestServerTimingThroughSharedCache(t *testing.T) {
	cache, _ := testResponseCache(t)
	source := &fakeListingStore{}
	handler := serverTimingHandler(publicResponseCache((&API{store: source}).handler(), cache))
	read := func() *httptest.ResponseRecorder {
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations?search=private-words&per_page=12", nil))
		if w.Code != http.StatusOK {
			t.Fatal(w.Code, w.Body)
		}
		return w
	}
	miss := read().Header().Get("Server-Timing")
	checkServerTimingFormat(t, miss)
	for _, want := range []string{"redis;dur=", "encode;dur=", "cache;desc=miss"} {
		if !strings.Contains(miss, want) {
			t.Fatalf("miss lacks %s: %q", want, miss)
		}
	}
	hit := read().Header().Get("Server-Timing")
	checkServerTimingFormat(t, hit)
	if !strings.Contains(hit, "cache;desc=hit") || strings.Contains(hit, "encode") {
		t.Fatalf("hit timing: %q", hit)
	}
	for _, header := range []string{miss, hit} {
		if strings.Contains(header, "private-words") || strings.Contains(header, "demonstrations") {
			t.Fatalf("request data in Server-Timing: %q", header)
		}
	}
}

func TestServerTimingOnErrorsAndPlainHandlers(t *testing.T) {
	handler := serverTimingHandler(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		timingFrom(r.Context()).add("db", time.Millisecond)
		writeError(w, http.StatusNotFound, "not found")
	}))
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations/missing", nil))
	header := w.Header().Get("Server-Timing")
	checkServerTimingFormat(t, header)
	if !strings.Contains(header, `db;dur=1.0;desc="1 ops"`) {
		t.Fatalf("db time lost: %q", header)
	}
	// A handler that writes a body without WriteHeader still gets the header.
	bare := serverTimingHandler(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte("ok")) }))
	w = httptest.NewRecorder()
	bare.ServeHTTP(w, httptest.NewRequest("GET", "/health", nil))
	checkServerTimingFormat(t, w.Header().Get("Server-Timing"))
}

func TestTimingMonitorAttributesCommandsToTheirRequest(t *testing.T) {
	timing := newRequestTiming(time.Now())
	ctx := context.WithValue(context.Background(), serverTimingKey{}, timing)
	calls := 0
	other := &event.CommandMonitor{Started: func(context.Context, *event.CommandStartedEvent) { calls++ }}
	monitor := combineMonitors(nil, other, timingMonitor())
	monitor.Started(ctx, &event.CommandStartedEvent{})
	monitor.Succeeded(ctx, &event.CommandSucceededEvent{CommandFinishedEvent: event.CommandFinishedEvent{Duration: 4 * time.Millisecond}})
	monitor.Failed(ctx, &event.CommandFailedEvent{CommandFinishedEvent: event.CommandFinishedEvent{Duration: time.Millisecond}})
	monitor.Succeeded(context.Background(), &event.CommandSucceededEvent{CommandFinishedEvent: event.CommandFinishedEvent{Duration: time.Hour}})
	if calls != 1 {
		t.Fatalf("other monitor called %d times", calls)
	}
	if got := timing.header(timing.started, ""); !strings.HasPrefix(got, `db;dur=5.0;desc="2 ops"`) {
		t.Fatalf("db attribution: %q", got)
	}
	if combineMonitors(nil, nil) != nil {
		t.Fatal("no monitors must stay nil")
	}
}

// The real driver passes the operation's context to the monitor.
func TestTimingMonitorWithMongo(t *testing.T) {
	uri := os.Getenv("TEST_MONGODB_URI")
	if uri == "" {
		t.Skip("set TEST_MONGODB_URI for isolated MongoDB integration")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri).SetMonitor(combineMonitors(timingMonitor())))
	if err != nil {
		t.Fatal(err)
	}
	defer client.Disconnect(context.Background())
	timing := newRequestTiming(time.Now())
	ctx, cancel := context.WithTimeout(context.WithValue(context.Background(), serverTimingKey{}, timing), 10*time.Second)
	defer cancel()
	db := ciMongoDB(t, client, "moso_go_timing_test_"+bson.NewObjectID().Hex(), "main")
	defer db.Drop(context.Background())
	if _, err := db.Collection("demonstrations").CountDocuments(ctx, bson.M{}); err != nil {
		t.Fatal(err)
	}
	if got := timing.header(time.Now(), ""); !strings.HasPrefix(got, "db;dur=") {
		t.Fatalf("driver command not attributed: %q", got)
	}
}

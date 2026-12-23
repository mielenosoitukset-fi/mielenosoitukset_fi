package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/event"
)

// The same vectors run in tests/test_audit_trail.py, so both services redact alike.
func TestAuditRedactionVectors(t *testing.T) {
	data, err := os.ReadFile("testdata/audit_redaction.json")
	if err != nil {
		t.Fatal(err)
	}
	var vectors []struct {
		Name, Mode, Collection string
		Input, Expected        any
	}
	if err := json.Unmarshal(data, &vectors); err != nil {
		t.Fatal(err)
	}
	for _, v := range vectors {
		mode := auditRedactMode{filter: v.Mode == "filter", secretCollection: v.Mode == "change" && auditSecretCollections[v.Collection]}
		got := auditRedact(v.Input, mode, "", 0)
		gotJSON, _ := json.Marshal(got)
		var normalized any
		_ = json.Unmarshal(gotJSON, &normalized)
		if !reflect.DeepEqual(normalized, v.Expected) {
			t.Errorf("%s:\n got  %s\n want %v", v.Name, gotJSON, v.Expected)
		}
	}
}

func rawCommand(t *testing.T, doc bson.D) bson.Raw {
	t.Helper()
	raw, err := bson.Marshal(doc)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func TestAuditMonitorRecordsRequestWrites(t *testing.T) {
	trail := newAuditTrail()
	var written []auditWrite
	done := make(chan struct{}, 4)
	trail.write = func(_ context.Context, w auditWrite) error {
		written = append(written, w)
		done <- struct{}{}
		return nil
	}
	trail.run(nil)
	monitor := trail.monitor()

	id := bson.NewObjectID()
	var ctx context.Context
	handler := auditRequestHandler(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) { ctx = r.Context() }))
	handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("POST", "/kampanja/confirm/AbCdEfGhIjKlMnOpQrStUv", nil))
	ctx = context.WithValue(ctx, principalKey{}, Principal{Authenticated: true, ActorID: "u1", Name: "Secret Name"})

	cmd := bson.D{{Key: "update", Value: "volunteers"}, {Key: "updates", Value: bson.A{
		bson.D{{Key: "q", Value: bson.D{{Key: "_id", Value: id}}}, {Key: "u", Value: bson.D{{Key: "$set", Value: bson.D{{Key: "confirmed", Value: true}, {Key: "token_hash", Value: "abc"}}}}}},
	}}}
	monitor.Started(ctx, &event.CommandStartedEvent{Command: rawCommand(t, cmd), DatabaseName: "db", CommandName: "update", RequestID: 7, ConnectionID: "c1"})
	reply := rawCommand(t, bson.D{{Key: "ok", Value: 1.0}, {Key: "n", Value: int32(1)}, {Key: "nModified", Value: int32(1)}})
	monitor.Succeeded(ctx, &event.CommandSucceededEvent{CommandFinishedEvent: event.CommandFinishedEvent{CommandName: "update", DatabaseName: "db", RequestID: 7, ConnectionID: "c1", Duration: time.Millisecond}, Reply: reply})

	// A claim that matched nothing is not an edit.
	monitor.Started(ctx, &event.CommandStartedEvent{Command: rawCommand(t, cmd), DatabaseName: "db", CommandName: "update", RequestID: 8, ConnectionID: "c1"})
	noop := rawCommand(t, bson.D{{Key: "ok", Value: 1.0}, {Key: "n", Value: int32(0)}, {Key: "nModified", Value: int32(0)}})
	monitor.Succeeded(ctx, &event.CommandSucceededEvent{CommandFinishedEvent: event.CommandFinishedEvent{CommandName: "update", RequestID: 8, ConnectionID: "c1"}, Reply: noop})

	// Reads are not recorded.
	find := bson.D{{Key: "find", Value: "volunteers"}, {Key: "filter", Value: bson.D{}}}
	monitor.Started(ctx, &event.CommandStartedEvent{Command: rawCommand(t, find), DatabaseName: "db", CommandName: "find", RequestID: 9, ConnectionID: "c1"})

	trail.close(time.Second)
	if len(written) != 1 {
		t.Fatalf("want 1 event, got %d", len(written))
	}
	doc := written[0].doc
	if doc["collection"] != "volunteers" || doc["op"] != "update" {
		t.Fatalf("unexpected event %v", doc)
	}
	if actor := doc["actor"].(bson.M); actor["kind"] != "user" || actor["user_id"] != "u1" || len(actor) != 2 {
		t.Fatalf("actor must be the user id only: %v", actor)
	}
	via := doc["via"].(bson.M)
	if via["kind"] != "http" || via["method"] != "POST" || via["rule"] != "/kampanja/confirm/:token" {
		t.Fatalf("via must name the route without the link token: %v", via)
	}
	change, _ := json.Marshal(doc["change"])
	if string(change) == "" || !json.Valid(change) || strings.Contains(string(change), `"abc"`) {
		t.Fatalf("secret leaked into change: %s", change)
	}
	if ids := doc["doc_ids"].(bson.A); len(ids) != 1 || ids[0] != id {
		t.Fatalf("doc ids: %v", ids)
	}
}

func TestAuditJobContextAndShutdown(t *testing.T) {
	ctx := withAuditJob(context.Background(), "submission-recovery")
	fields := auditContext(ctx)
	if fields["actor"].(bson.M)["name"] != "submission-recovery" || fields["via"].(bson.M)["kind"] != "job" {
		t.Fatalf("job context: %v", fields)
	}
	trail := newAuditTrail()
	trail.write = func(context.Context, auditWrite) error { return nil }
	trail.run(nil)
	trail.close(time.Second)
	trail.enqueue(auditWrite{db: "db", doc: bson.M{"op": "update"}}) // must not panic after close
}

func TestAuditDescribeSchemaChanges(t *testing.T) {
	drop := auditDescribe("drop", bson.D{{Key: "drop", Value: "cases"}})
	if drop["op"] != "ddl:drop" || drop["collection"] != "cases" {
		t.Fatalf("drop: %v", drop)
	}
	if auditDescribe("insert", bson.D{{Key: "insert", Value: "admin_logs"}}) != nil {
		t.Fatal("log inserts are records already")
	}
	if auditDescribe("update", bson.D{{Key: "update", Value: "site_analytics"}}) != nil {
		t.Fatal("telemetry counters are skipped")
	}
	out := auditDescribe("aggregate", bson.D{{Key: "aggregate", Value: "demonstrations"}, {Key: "pipeline", Value: bson.A{bson.D{{Key: "$out", Value: "copy"}}}}})
	if out["op"] != "aggregate_out" || out["collection"] != "copy" {
		t.Fatalf("aggregate $out: %v", out)
	}
}

func TestAuditChangedNothingSkipsUnmodifiedUpdates(t *testing.T) {
	ok := func(extra bson.M) bson.M {
		out := bson.M{"ok": true}
		for k, v := range extra {
			out[k] = v
		}
		return out
	}
	cases := []struct {
		op      string
		outcome bson.M
		want    bool
	}{
		{"update", ok(bson.M{"n": int64(0)}), true},
		{"update", ok(bson.M{"n": int64(1), "modified": int64(0)}), true},
		{"update", ok(bson.M{"n": int64(1), "modified": int64(1)}), false},
		{"update", ok(bson.M{"n": int64(1), "modified": int64(0), "upserted": bson.A{1}}), false},
		{"delete", ok(bson.M{"n": int64(0)}), true},
		{"delete", ok(bson.M{"n": int64(1)}), false},
		{"update", bson.M{"ok": false, "n": int64(0), "errors": bson.A{11000}}, false},
	}
	for i, c := range cases {
		if got := auditChangedNothing(c.op, c.outcome); got != c.want {
			t.Errorf("case %d: auditChangedNothing(%q, %v) = %v, want %v", i, c.op, c.outcome, got, c.want)
		}
	}
}

func TestAuditRedactMasksPrivateOrganizers(t *testing.T) {
	organizers := bson.A{
		bson.M{"name": "Julkinen yhdistys", "organization_id": "o1", "is_private": false},
		bson.M{"name": "Salainen Henkilö", "email": "x@example.org", "organization_id": "o2", "is_private": true},
	}
	got := auditRedact(bson.M{"$set": bson.M{"organizers": organizers, "title": "T"}}, auditRedactMode{}, "", 0)
	text := fmt.Sprintf("%v", got)
	for _, leak := range []string{"Salainen", "x@example.org"} {
		if strings.Contains(text, leak) {
			t.Fatalf("private organizer leaked %q: %s", leak, text)
		}
	}
	for _, keep := range []string{"Julkinen yhdistys", "o2", "T"} {
		if !strings.Contains(text, keep) {
			t.Fatalf("expected %q to stay: %s", keep, text)
		}
	}
}

func TestAuditRedactMasksOrganiserDetailsAtEveryLevel(t *testing.T) {
	unlinked := bson.M{"name": "Testi Henkilö", "email": "testi@example.test"}
	private := bson.D{{Key: "name", Value: "Malli Toinen"}, {Key: "organization_id", Value: "o2"}, {Key: "is_private", Value: true},
		{Key: "social_media_links", Value: bson.M{"web": "https://example.test/malli"}}, {Key: "aliases", Value: bson.A{"Malli Kolmas"}}}
	public := bson.M{"name": "Julkinen yhdistys", "organization_id": "o1"}
	for _, change := range []bson.M{
		{"organizers": bson.A{unlinked, private, public}},
		{"organizers": bson.A{"Testi Henkilö"}},
		{"$push": bson.M{"organizers": bson.M{"$each": bson.A{unlinked, private}}}},
		{"$set": bson.M{"organizers.0": unlinked, "organizers.1.name": "Testi Henkilö"}},
	} {
		text := fmt.Sprintf("%v", auditRedact(change, auditRedactMode{}, "", 0))
		for _, leak := range []string{"Testi Henkilö", "testi@example.test", "Malli Toinen", "example.test/malli", "Malli Kolmas"} {
			if strings.Contains(text, leak) {
				t.Fatalf("organiser detail leaked %q: %s", leak, text)
			}
		}
	}
	kept := fmt.Sprintf("%v", auditRedact(bson.M{"organizers": bson.A{public}}, auditRedactMode{}, "", 0))
	if !strings.Contains(kept, "Julkinen yhdistys") {
		t.Fatalf("linked public organiser must stay readable: %s", kept)
	}
}

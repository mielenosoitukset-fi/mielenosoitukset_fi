package main

import (
	"context"
	"net/http/httptest"
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

type fakeRelatedStore struct {
	fakeStore
	rows []relatedDemonstration
	err  error
	lang string
}

func (s *fakeRelatedStore) FindRelated(ctx context.Context, id bson.ObjectID, lang string) ([]relatedDemonstration, error) {
	if _, ok := ctx.Deadline(); !ok {
		panic("missing query deadline")
	}
	s.lang = lang
	return s.rows, s.err
}

func TestRelatedEntryUsesLanguageAndSharedFields(t *testing.T) {
	id, parent := bson.NewObjectID(), bson.NewObjectID()
	doc := bson.M{"_id": id, "title": "Ilmastomarssi", "city": "Helsinki", "date": "2026-12-05",
		"start_time": "14:00", "slug": "ilmastomarssi", "parent": parent, "cancelled": true,
		"translations": bson.M{"en": bson.M{"title": " Climate march "}}}
	entry, ok := relatedEntry(doc, "en")
	if !ok || entry.Title != "Climate march" || entry.ID != id.Hex() || entry.Parent != parent.Hex() ||
		entry.City != "Helsinki" || entry.Date != "2026-12-05" || !entry.Cancelled || entry.Slug != "ilmastomarssi" {
		t.Fatalf("unexpected entry %+v", entry)
	}
	if fi, _ := relatedEntry(doc, "fi"); fi.Title != "Ilmastomarssi" {
		t.Fatalf("fallback title %q", fi.Title)
	}
	if _, ok := relatedEntry(bson.M{"_id": id, "title": "  "}, "fi"); ok {
		t.Fatal("blank title must be dropped")
	}
}

func TestRelatedHTTPContract(t *testing.T) {
	store := &fakeRelatedStore{rows: []relatedDemonstration{{ID: "66fa58601102367d5d52887f", Title: "Sama tapahtuma", Date: "2026-12-05"}}}
	store.resolveErr = nil
	a := &API{store: store}
	w := httptest.NewRecorder()
	a.handler().ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations/"+demoID+"/related?lang=en", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "Sama tapahtuma") || store.lang != "en" {
		t.Fatalf("status %d body %s lang %q", w.Code, w.Body.String(), store.lang)
	}
	if got := w.Header().Get("Cache-Control"); got != "public, max-age=60" {
		t.Fatalf("cache-control %q", got)
	}
	store.rows = nil
	w = httptest.NewRecorder()
	a.handler().ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations/"+demoID+"/related", nil))
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"related":[]`) {
		t.Fatalf("empty list must be [], got %s", w.Body.String())
	}
	store.err = mongo.ErrNoDocuments
	w = httptest.NewRecorder()
	a.handler().ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations/"+demoID+"/related", nil))
	if w.Code != 404 {
		t.Fatalf("missing demonstration: %d", w.Code)
	}
	w = httptest.NewRecorder()
	a.handler().ServeHTTP(w, httptest.NewRequest("GET", "/api/demonstrations/bad_id!/related", nil))
	if w.Code != 400 {
		t.Fatalf("invalid id: %d", w.Code)
	}
}

package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

type fakeDetail struct{ dropped []bson.ObjectID }

func (f *fakeDetail) Invalidate(id bson.ObjectID) { f.dropped = append(f.dropped, id) }

type fakeShared struct{ cleared int }

func (f *fakeShared) get(context.Context, string) (cachedResponse, bool) {
	return cachedResponse{}, false
}
func (f *fakeShared) put(context.Context, string, cachedResponse) {}
func (f *fakeShared) clear(context.Context) error                 { f.cleared++; return nil }

func invalidateRequest(h http.Handler, method, token, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, cacheInvalidatePath, strings.NewReader(body))
	if token != "" {
		req.Header.Set("X-Cache-Token", token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

func TestCacheInvalidate(t *testing.T) {
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(299) })
	id := bson.NewObjectID()
	detail, shared := &fakeDetail{}, &fakeShared{}
	h := cacheInvalidateHandler(next, "secret", detail, shared)
	body := `{"id":"` + id.Hex() + `"}`

	if got := invalidateRequest(h, "POST", "wrong", body).Code; got != 403 {
		t.Fatalf("wrong token got %d", got)
	}
	if got := invalidateRequest(h, "POST", "", body).Code; got != 403 {
		t.Fatalf("missing token got %d", got)
	}
	if got := invalidateRequest(h, "GET", "secret", body).Code; got != 405 {
		t.Fatalf("GET got %d", got)
	}
	if got := invalidateRequest(h, "POST", "secret", `{"id":"nope"}`).Code; got != 400 {
		t.Fatalf("bad id got %d", got)
	}
	if len(detail.dropped) != 0 || shared.cleared != 0 {
		t.Fatal("a refused request changed a cache")
	}
	if rec := invalidateRequest(h, "POST", "secret", body); rec.Code != 200 || len(detail.dropped) != 1 || detail.dropped[0] != id || shared.cleared != 1 {
		t.Fatalf("valid request got %d dropped=%v cleared=%d", rec.Code, detail.dropped, shared.cleared)
	}
	if got := httptest.NewRecorder(); true {
		h.ServeHTTP(got, httptest.NewRequest("GET", "/api/home", nil))
		if got.Code != 299 {
			t.Fatalf("other paths must pass through, got %d", got.Code)
		}
	}
}

func TestCacheInvalidateOffWithoutToken(t *testing.T) {
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {})
	h := cacheInvalidateHandler(next, "", &fakeDetail{}, nil)
	if got := invalidateRequest(h, "POST", "anything", `{"id":"`+bson.NewObjectID().Hex()+`"}`).Code; got != 404 {
		t.Fatalf("disabled route got %d", got)
	}
}

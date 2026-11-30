package main

// Local cache invalidation for one demonstration (docs/go-public-cache.md).
//
// Flask calls this on the loopback address right after it cancels, restores or
// moves a demonstration, so the public page stops showing the old state at once
// instead of after the cache lifetimes. It drops the in-process detail entry and
// clears this application's Redis response namespace (at most 256 short-lived
// responses, rebuilt on the next reads). Cloudflare is purged separately.
//
// The route is off unless PUBLIC_CACHE_INVALIDATE_TOKEN is set. It needs that
// token in X-Cache-Token, takes POST only, and is not proxied publicly (the
// Apache and Caddy rules forward /api/ paths only). The token is a keyed hash
// Flask derives from its secret; it cannot read or change any data.

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"io"
	"net/http"
	"os"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

const cacheInvalidatePath = "/internal/cache/demonstration"

type cacheInvalidator interface {
	Invalidate(bson.ObjectID)
}

type namespaceClearer interface {
	clear(context.Context) error
}

func cacheInvalidateHandler(next http.Handler, token string, detail cacheInvalidator, shared responseCache) http.Handler {
	clearer, _ := shared.(namespaceClearer)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != cacheInvalidatePath {
			next.ServeHTTP(w, r)
			return
		}
		if token == "" {
			writeError(w, http.StatusNotFound, "not found")
			return
		}
		if r.Method != http.MethodPost {
			w.Header().Set("Allow", "POST")
			writeError(w, http.StatusMethodNotAllowed, "method not allowed")
			return
		}
		if subtle.ConstantTimeCompare([]byte(r.Header.Get("X-Cache-Token")), []byte(token)) != 1 {
			writeError(w, http.StatusForbidden, "forbidden")
			return
		}
		var body struct {
			ID string `json:"id"`
		}
		data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 1024))
		if err == nil {
			err = json.Unmarshal(data, &body)
		}
		id, idErr := bson.ObjectIDFromHex(body.ID)
		if err != nil || idErr != nil || id.IsZero() {
			writeError(w, http.StatusBadRequest, "invalid request")
			return
		}
		detail.Invalidate(id)
		cleared := false
		if clearer != nil {
			ctx, cancel := context.WithTimeout(r.Context(), 500*time.Millisecond)
			cleared = clearer.clear(ctx) == nil
			cancel()
		}
		w.Header().Set("Cache-Control", "no-store")
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "detail_dropped": true, "redis_cleared": cleared})
	})
}

func cacheInvalidateTokenFromEnv() string { return os.Getenv("PUBLIC_CACHE_INVALIDATE_TOKEN") }

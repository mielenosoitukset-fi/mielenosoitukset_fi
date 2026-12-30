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
	"log"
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

// listInvalidator is implemented by the detail store: the in-process lists
// (home, listing, cities, calendar, series) are marked changed too, so a page
// that lists the changed demonstration is rebuilt without waiting for its
// cache lifetime. after runs once the coalesced reload has finished.
type listInvalidator interface {
	listsChanged(after func())
}

// validCacheToken compares a loopback cache route's token in constant time.
func validCacheToken(got, want string) bool {
	return want != "" && subtle.ConstantTimeCompare([]byte(got), []byte(want)) == 1
}

// onInvalidate hooks run after the local caches dropped the demonstration
// (the edge purge, when it is on).
func cacheInvalidateHandler(next http.Handler, token string, detail cacheInvalidator, shared responseCache, onInvalidate ...func(bson.ObjectID)) http.Handler {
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
		if !validCacheToken(r.Header.Get("X-Cache-Token"), token) {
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
		// The lists are marked changed before Redis is cleared, so a copy read
		// from them after the clear is not stored again. Redis is cleared once
		// more after the reload, for a copy stored before the run's mark (a read
		// just before the mark, or during a burst whose later calls do not mark).
		if lists, ok := detail.(listInvalidator); ok {
			lists.listsChanged(func() {
				if clearer != nil {
					ctx, cancel := context.WithTimeout(context.Background(), 500*time.Millisecond)
					defer cancel()
					if err := clearer.clear(ctx); err != nil {
						// Such copies then stay until their Redis lifetime ends (5 minutes).
						log.Print("Cache invalidate: shared cache clear after the list reload failed")
					}
				}
			})
		}
		cleared := false
		if clearer != nil {
			ctx, cancel := context.WithTimeout(r.Context(), 500*time.Millisecond)
			cleared = clearer.clear(ctx) == nil
			cancel()
		}
		for _, hook := range onInvalidate {
			hook(id)
		}
		w.Header().Set("Cache-Control", "no-store")
		writeJSON(w, http.StatusOK, map[string]any{"status": "success", "detail_dropped": true, "redis_cleared": cleared})
	})
}

func cacheInvalidateTokenFromEnv() string { return os.Getenv("PUBLIC_CACHE_INVALIDATE_TOKEN") }

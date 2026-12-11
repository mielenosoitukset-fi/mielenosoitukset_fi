package main

// Server-Timing on API responses (docs/performance/velocity/server-timing.md).
//
// Every response says where its time went: MongoDB commands issued on the
// request's own context, the shared Redis response cache, JSON encoding, the
// response cache outcome and the total until headers were written. Names are
// fixed and values are durations, so nothing about the request or the data
// appears in the header. Work done by a coalesced or background loader for
// several requests is not counted for the request that waited on it; `total`
// still includes that wait.

import (
	"context"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"go.mongodb.org/mongo-driver/v2/event"
)

type serverTimingKey struct{}

type timingMetric struct {
	duration time.Duration
	count    int
}

type requestTiming struct {
	mu      sync.Mutex
	started time.Time
	metrics map[string]*timingMetric
}

var serverTimingNames = []string{"db", "redis", "encode"}

func newRequestTiming(now time.Time) *requestTiming {
	return &requestTiming{started: now, metrics: map[string]*timingMetric{}}
}

func timingFrom(ctx context.Context) *requestTiming {
	if ctx == nil {
		return nil
	}
	timing, _ := ctx.Value(serverTimingKey{}).(*requestTiming)
	return timing
}

func (t *requestTiming) add(name string, duration time.Duration) {
	if t == nil || duration < 0 {
		return
	}
	known := false
	for _, allowed := range serverTimingNames {
		known = known || allowed == name
	}
	if !known {
		return
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	metric := t.metrics[name]
	if metric == nil {
		metric = &timingMetric{}
		t.metrics[name] = metric
	}
	metric.duration += duration
	metric.count++
}

func milliseconds(duration time.Duration) string {
	return strconv.FormatFloat(float64(duration)/float64(time.Millisecond), 'f', 1, 64)
}

// header renders the metrics; cache is the X-Public-Cache outcome, if any.
func (t *requestTiming) header(now time.Time, cache string) string {
	t.mu.Lock()
	defer t.mu.Unlock()
	parts := []string{}
	for _, name := range serverTimingNames {
		metric := t.metrics[name]
		if metric == nil {
			continue
		}
		part := name + ";dur=" + milliseconds(metric.duration)
		if name == "db" {
			part += `;desc="` + strconv.Itoa(metric.count) + ` ops"`
		}
		parts = append(parts, part)
	}
	switch outcome := strings.ToLower(cache); outcome {
	case "hit", "miss", "bypass":
		parts = append(parts, "cache;desc="+outcome)
	}
	parts = append(parts, "total;dur="+milliseconds(now.Sub(t.started)))
	return strings.Join(parts, ", ")
}

// timingWriter sets Server-Timing when the headers are written.
type timingWriter struct {
	http.ResponseWriter
	timing  *requestTiming
	written bool
}

func (w *timingWriter) stamp() {
	if w.written {
		return
	}
	w.written = true
	w.ResponseWriter.Header().Set("Server-Timing", w.timing.header(time.Now(), w.ResponseWriter.Header().Get("X-Public-Cache")))
}

func (w *timingWriter) WriteHeader(status int) {
	w.stamp()
	w.ResponseWriter.WriteHeader(status)
}

func (w *timingWriter) Write(data []byte) (int, error) {
	w.stamp()
	return w.ResponseWriter.Write(data)
}

// recordEncode lets writeJSON report its encoding time through any writer.
func (w *timingWriter) recordEncode(duration time.Duration) { w.timing.add("encode", duration) }

type encodeRecorder interface{ recordEncode(time.Duration) }

func recordEncode(w http.ResponseWriter, duration time.Duration) {
	if recorder, ok := w.(encodeRecorder); ok {
		recorder.recordEncode(duration)
	}
}

func serverTimingHandler(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		timing := newRequestTiming(time.Now())
		writer := &timingWriter{ResponseWriter: w, timing: timing}
		next.ServeHTTP(writer, r.WithContext(context.WithValue(r.Context(), serverTimingKey{}, timing)))
	})
}

// timingMonitor adds each MongoDB command's duration to the request whose
// context issued it.
func timingMonitor() *event.CommandMonitor {
	return &event.CommandMonitor{
		Succeeded: func(ctx context.Context, e *event.CommandSucceededEvent) {
			timingFrom(ctx).add("db", e.Duration)
		},
		Failed: func(ctx context.Context, e *event.CommandFailedEvent) {
			timingFrom(ctx).add("db", e.Duration)
		},
	}
}

// combineMonitors runs every non-nil monitor's callbacks in order.
func combineMonitors(monitors ...*event.CommandMonitor) *event.CommandMonitor {
	active := []*event.CommandMonitor{}
	for _, monitor := range monitors {
		if monitor != nil {
			active = append(active, monitor)
		}
	}
	if len(active) == 0 {
		return nil
	}
	return &event.CommandMonitor{
		Started: func(ctx context.Context, e *event.CommandStartedEvent) {
			for _, monitor := range active {
				if monitor.Started != nil {
					monitor.Started(ctx, e)
				}
			}
		},
		Succeeded: func(ctx context.Context, e *event.CommandSucceededEvent) {
			for _, monitor := range active {
				if monitor.Succeeded != nil {
					monitor.Succeeded(ctx, e)
				}
			}
		},
		Failed: func(ctx context.Context, e *event.CommandFailedEvent) {
			for _, monitor := range active {
				if monitor.Failed != nil {
					monitor.Failed(ctx, e)
				}
			}
		},
	}
}

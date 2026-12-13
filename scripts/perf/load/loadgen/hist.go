package main

import (
	"math"
	"sort"
	"sync/atomic"
)

// hist is a log-bucketed latency histogram with about 2% relative precision.
// Bucket i covers microseconds in [growth^i, growth^(i+1)).
type hist struct {
	buckets map[int]int64
	n       int64
	max     float64
}

const histGrowth = 1.02

func newHist() *hist { return &hist{buckets: map[int]int64{}} }

func (h *hist) add(micros float64) {
	if micros < 1 {
		micros = 1
	}
	h.buckets[int(math.Log(micros)/math.Log(histGrowth))]++
	h.n++
	if micros > h.max {
		h.max = micros
	}
}

func (h *hist) merge(o *hist) {
	for k, v := range o.buckets {
		h.buckets[k] += v
	}
	h.n += o.n
	if o.max > h.max {
		h.max = o.max
	}
}

// quantile returns the upper bound of the bucket holding quantile q, in milliseconds.
func (h *hist) quantile(q float64) float64 {
	if h.n == 0 {
		return 0
	}
	keys := make([]int, 0, len(h.buckets))
	for k := range h.buckets {
		keys = append(keys, k)
	}
	sort.Ints(keys)
	target := int64(math.Ceil(q * float64(h.n)))
	if target < 1 {
		target = 1
	}
	var acc int64
	for _, k := range keys {
		acc += h.buckets[k]
		if acc >= target {
			upper := math.Pow(histGrowth, float64(k+1)) / 1000
			return math.Min(upper, h.max/1000)
		}
	}
	return h.max / 1000
}

func (h *hist) summary() map[string]float64 {
	round := func(v float64) float64 { return math.Round(v*10) / 10 }
	return map[string]float64{
		"p50": round(h.quantile(0.50)), "p90": round(h.quantile(0.90)), "p95": round(h.quantile(0.95)),
		"p99": round(h.quantile(0.99)), "p999": round(h.quantile(0.999)), "max": round(h.max / 1000),
	}
}

// storeMax raises m to n unless it already holds a larger value. Concurrent
// stream schedulers call it, so a plain load and store could lose an update.
func storeMax(m *atomic.Int64, n int64) {
	for {
		cur := m.Load()
		if n <= cur || m.CompareAndSwap(cur, n) {
			return
		}
	}
}

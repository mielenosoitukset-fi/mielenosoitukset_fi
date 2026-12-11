// Command loadgen is an open-model (arrival-rate) HTTP load generator for the
// local mielenosoitukset.fi stack. It never targets production: see safety.go.
//
//	loadgen run -config scenarios.json -scenario peak -out result.json
//	loadgen proxy -listen tcp:127.0.0.1:27118 -upstream tcp:127.0.0.1:27117 -control 127.0.0.1:27199
//
// Arrivals follow a seeded Poisson process per stream, so a run is reproducible
// request for request. Latency is measured from the scheduled arrival, not from
// when a request was sent, so overload shows as latency instead of hiding as
// a slower send rate (no coordinated omission).
package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"hash/fnv"
	"io"
	"math"
	"math/rand"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

type Template struct {
	Name     string            `json:"name"`
	Class    string            `json:"class"` // essential | optional | background
	Upstream string            `json:"upstream"`
	Method   string            `json:"method"`
	Path     string            `json:"path"`
	Weight   float64           `json:"weight"`
	Body     string            `json:"body"`
	Headers  map[string]string `json:"headers"`
	OK       []int             `json:"ok_status"` // default: any 2xx or 3xx
}

type Stage struct {
	DurationS float64 `json:"duration_s"`
	From      float64 `json:"from"` // arrival rate at the start of the stage, per second
	To        float64 `json:"to"`   // arrival rate at the end (linear), per second
}

type Stream struct {
	Name        string  `json:"name"`
	Mix         string  `json:"mix"`
	Stages      []Stage `json:"stages"`
	CookieShare float64 `json:"cookie_share"` // share of requests carrying a Cookie header
	HotShare    float64 `json:"hot_share"`    // share of {detail} picks that take the hot item
	Clients     int     `json:"clients"`      // size of the X-Forwarded-For address pool
	Scale       float64 `json:"-"`
}

type Scenario struct {
	Description string   `json:"description"`
	Streams     []Stream `json:"streams"`
	TimeoutMS   int      `json:"timeout_ms"`
	MaxInflight int      `json:"max_inflight"`
}

type Config struct {
	Seed      int64                 `json:"seed"`
	Upstreams map[string]string     `json:"upstreams"`
	Data      map[string][]string   `json:"data"`
	Mixes     map[string][]Template `json:"mixes"`
	Scenarios map[string]Scenario   `json:"scenarios"`
}

// family aggregates one template's results.
type family struct {
	mu       sync.Mutex
	class    string
	hist     *hist
	count    int64
	ok       int64
	statuses map[int]int64
	errs     map[string]int64
}

type second struct {
	sent, ok, bad int64
	hist          *hist
	essOK, essBad int64
	essHist       *hist
}

type recorder struct {
	mu       sync.Mutex
	start    time.Time
	families map[string]*family
	seconds  map[string]map[int]*second // stream -> second -> stats
}

func (r *recorder) family(t *Template) *family {
	r.mu.Lock()
	defer r.mu.Unlock()
	f := r.families[t.Name]
	if f == nil {
		f = &family{class: t.Class, hist: newHist(), statuses: map[int]int64{}, errs: map[string]int64{}}
		r.families[t.Name] = f
	}
	return f
}

func (r *recorder) record(stream string, t *Template, scheduled time.Time, status int, errKind string, latency time.Duration) {
	f := r.family(t)
	ok := errKind == "" && statusOK(t, status)
	micros := float64(latency.Microseconds())
	f.mu.Lock()
	f.count++
	if errKind != "" {
		f.errs[errKind]++
	} else {
		f.statuses[status]++
		f.hist.add(micros)
	}
	if ok {
		f.ok++
	}
	f.mu.Unlock()

	sec := int(scheduled.Sub(r.start) / time.Second)
	r.mu.Lock()
	byStream := r.seconds[stream]
	if byStream == nil {
		byStream = map[int]*second{}
		r.seconds[stream] = byStream
	}
	s := byStream[sec]
	if s == nil {
		s = &second{hist: newHist(), essHist: newHist()}
		byStream[sec] = s
	}
	s.sent++
	if ok {
		s.ok++
	} else {
		s.bad++
	}
	if errKind == "" {
		s.hist.add(micros)
	}
	if t.Class == "essential" {
		if ok {
			s.essOK++
			s.essHist.add(micros)
		} else {
			s.essBad++
		}
	}
	r.mu.Unlock()
}

func statusOK(t *Template, status int) bool {
	if len(t.OK) == 0 {
		return status >= 200 && status < 400
	}
	for _, s := range t.OK {
		if s == status {
			return true
		}
	}
	return false
}

func classifyErr(err error) string {
	var netErr net.Error
	switch {
	case errors.Is(err, context.DeadlineExceeded), errors.As(err, &netErr) && netErr.Timeout():
		return "timeout"
	case errors.Is(err, syscall.ECONNREFUSED):
		return "refused"
	case errors.Is(err, syscall.ECONNRESET), errors.Is(err, io.EOF), errors.Is(err, io.ErrUnexpectedEOF):
		return "reset"
	case errors.Is(err, syscall.EADDRNOTAVAIL), errors.Is(err, syscall.EMFILE):
		return "client_resources"
	}
	return "other"
}

// client builds one transport per upstream; unix:/path upstreams dial the socket.
// Every TCP connection goes through localDialer, which refuses any address that
// is not loopback at connect time.
func clients(upstreams map[string]string, timeout time.Duration) (map[string]*http.Client, map[string]string) {
	out, bases := map[string]*http.Client{}, map[string]string{}
	for name, raw := range upstreams {
		tr := &http.Transport{MaxIdleConns: 4096, MaxIdleConnsPerHost: 4096, MaxConnsPerHost: 0, IdleConnTimeout: 30 * time.Second, DisableCompression: false}
		tr.DialContext = localDialer(0).DialContext
		base := raw
		if strings.HasPrefix(raw, "unix:") {
			path := strings.TrimPrefix(raw, "unix:")
			tr.DialContext = func(ctx context.Context, _, _ string) (net.Conn, error) {
				return localDialer(0).DialContext(ctx, "unix", path)
			}
			base = "http://localhost"
		}
		out[name] = &http.Client{Transport: tr, Timeout: timeout, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		bases[name] = strings.TrimRight(base, "/")
	}
	return out, bases
}

type picker struct {
	templates []Template
	cum       []float64
}

func newPicker(ts []Template) picker {
	p := picker{templates: ts}
	sum := 0.0
	for _, t := range ts {
		sum += t.Weight
		p.cum = append(p.cum, sum)
	}
	for i := range p.cum {
		p.cum[i] /= sum
	}
	return p
}

func (p picker) pick(rng *rand.Rand) *Template {
	x := rng.Float64()
	i := sort.SearchFloat64s(p.cum, x)
	if i >= len(p.templates) {
		i = len(p.templates) - 1
	}
	return &p.templates[i]
}

var placeholderName = regexp.MustCompile(`^[a-z_]+$`)

// expand fills {name} placeholders from the data lists. {detail} takes the first
// (hot) value with probability hotShare, otherwise a uniformly random value.
func expand(s string, data map[string][]string, rng *rand.Rand, hotShare float64) string {
	if !strings.Contains(s, "{") {
		return s
	}
	var b strings.Builder
	for {
		i := strings.IndexByte(s, '{')
		if i < 0 {
			b.WriteString(s)
			return b.String()
		}
		j := strings.IndexByte(s[i:], '}')
		if j < 0 {
			b.WriteString(s)
			return b.String()
		}
		b.WriteString(s[:i])
		key := s[i+1 : i+j]
		if !placeholderName.MatchString(key) {
			// Not a placeholder (for example a JSON brace): keep the brace, scan on.
			b.WriteByte('{')
			s = s[i+1:]
			continue
		}
		switch values := data[key]; {
		case key == "rand":
			fmt.Fprintf(&b, "%08x", rng.Uint32())
		case len(values) == 0:
			b.WriteString("{" + key + "}")
		case key == "detail" && rng.Float64() < hotShare:
			b.WriteString(values[0])
		default:
			b.WriteString(values[rng.Intn(len(values))])
		}
		s = s[i+j+1:]
	}
}

// clientAddress picks an X-Forwarded-For address from documentation ranges.
// Low indexes are picked more often, modelling shared (mobile/NAT) addresses.
func clientAddress(rng *rand.Rand, spread int) string {
	if spread <= 0 {
		spread = 1000
	}
	i := int(math.Floor(math.Pow(rng.Float64(), 2) * float64(spread)))
	switch i % 3 {
	case 0:
		return fmt.Sprintf("198.51.100.%d", 1+(i/3)%254)
	case 1:
		return fmt.Sprintf("203.0.113.%d", 1+(i/3)%254)
	default:
		return fmt.Sprintf("2001:db8::%x", 1+i/3)
	}
}

func rateAt(stages []Stage, t float64) (float64, bool) {
	for _, s := range stages {
		if t < s.DurationS {
			return s.From + (s.To-s.From)*t/s.DurationS, true
		}
		t -= s.DurationS
	}
	return 0, false
}

func seedFor(seed int64, name string) int64 {
	h := fnv.New64a()
	h.Write([]byte(name))
	return seed ^ int64(h.Sum64())
}

type job struct {
	stream    string
	t         *Template
	url       string
	method    string
	body      string
	headers   map[string]string
	scheduled time.Time
}

func run(args []string) error {
	fs := flag.NewFlagSet("run", flag.ExitOnError)
	configPath := fs.String("config", "scenarios.json", "scenario configuration")
	name := fs.String("scenario", "", "scenario name")
	outPath := fs.String("out", "", "write JSON results here")
	label := fs.String("label", "", "free-text label stored in the result")
	scale := fs.Float64("scale", 1, "multiply every stream rate")
	dataPath := fs.String("data", "", "JSON file with extra placeholder values (merged into config data)")
	cookieShare := fs.Float64("cookie-share", -1, "override every stream's cookie share (0..1); negative keeps the config")
	var overrides multiFlag
	fs.Var(&overrides, "upstream", "override an upstream: name=url (repeatable)")
	fs.Parse(args)

	raw, err := os.ReadFile(*configPath)
	if err != nil {
		return err
	}
	var cfg Config
	if err := json.Unmarshal(raw, &cfg); err != nil {
		return fmt.Errorf("config: %w", err)
	}
	if *dataPath != "" {
		extra, err := os.ReadFile(*dataPath)
		if err != nil {
			return err
		}
		var more map[string][]string
		if err := json.Unmarshal(extra, &more); err != nil {
			return fmt.Errorf("data: %w", err)
		}
		if cfg.Data == nil {
			cfg.Data = map[string][]string{}
		}
		for k, v := range more {
			cfg.Data[k] = v
		}
	}
	for _, o := range overrides {
		k, v, ok := strings.Cut(o, "=")
		if !ok {
			return fmt.Errorf("upstream override %q: want name=url", o)
		}
		cfg.Upstreams[k] = v
	}
	sc, ok := cfg.Scenarios[*name]
	if !ok {
		return fmt.Errorf("unknown scenario %q", *name)
	}
	for k, v := range cfg.Upstreams {
		if err := checkTarget(v); err != nil {
			return fmt.Errorf("upstream %s: %w", k, err)
		}
	}
	if err := checkTemplates(cfg.Mixes); err != nil {
		return err
	}
	for _, st := range sc.Streams {
		for _, t := range cfg.Mixes[st.Mix] {
			if _, ok := cfg.Upstreams[t.Upstream]; !ok {
				return fmt.Errorf("mix %s template %s: unknown upstream %q", st.Mix, t.Name, t.Upstream)
			}
		}
		if len(cfg.Mixes[st.Mix]) == 0 {
			return fmt.Errorf("stream %s: empty or unknown mix %q", st.Name, st.Mix)
		}
	}
	timeout := time.Duration(sc.TimeoutMS) * time.Millisecond
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	maxInflight := int64(sc.MaxInflight)
	if maxInflight <= 0 {
		maxInflight = 4096
	}
	httpClients, bases := clients(cfg.Upstreams, timeout)
	rec := &recorder{families: map[string]*family{}, seconds: map[string]map[int]*second{}}
	var inflight, overflow, maxSeen atomic.Int64
	var wg sync.WaitGroup
	rec.start = time.Now().Add(200 * time.Millisecond)

	send := func(j job) {
		defer wg.Done()
		defer inflight.Add(-1)
		ctx, cancel := context.WithTimeout(context.Background(), timeout)
		defer cancel()
		var body io.Reader
		if j.body != "" {
			body = strings.NewReader(j.body)
		}
		req, err := http.NewRequestWithContext(ctx, j.method, j.url, body)
		if err != nil {
			rec.record(j.stream, j.t, j.scheduled, 0, "other", 0)
			return
		}
		for k, v := range j.headers {
			if strings.EqualFold(k, "Host") {
				req.Host = v
			} else {
				req.Header.Set(k, v)
			}
		}
		resp, err := httpClients[j.t.Upstream].Do(req)
		if err != nil {
			rec.record(j.stream, j.t, j.scheduled, 0, classifyErr(err), time.Since(j.scheduled))
			return
		}
		_, err = io.Copy(io.Discard, resp.Body)
		resp.Body.Close()
		if err != nil {
			rec.record(j.stream, j.t, j.scheduled, 0, classifyErr(err), time.Since(j.scheduled))
			return
		}
		rec.record(j.stream, j.t, j.scheduled, resp.StatusCode, "", time.Since(j.scheduled))
	}

	var schedulers sync.WaitGroup
	var planned atomic.Int64
	for _, st := range sc.Streams {
		st := st
		if *cookieShare >= 0 {
			st.CookieShare = *cookieShare
		}
		pick := newPicker(cfg.Mixes[st.Mix])
		rng := rand.New(rand.NewSource(seedFor(cfg.Seed, *name+"/"+st.Name)))
		schedulers.Add(1)
		go func() {
			defer schedulers.Done()
			t := 0.0
			for {
				rate, ok := rateAt(st.Stages, t)
				if !ok {
					return
				}
				rate *= *scale
				if rate <= 0 {
					t += 0.01
					continue
				}
				t += rng.ExpFloat64() / rate
				if _, ok := rateAt(st.Stages, t); !ok {
					return
				}
				tpl := pick.pick(rng)
				headers := map[string]string{}
				for k, v := range tpl.Headers {
					headers[k] = expand(v, cfg.Data, rng, st.HotShare)
				}
				headers["X-Forwarded-For"] = clientAddress(rng, st.Clients)
				headers["User-Agent"] = "moso-loadgen/1 (" + tpl.Class + ")"
				if rng.Float64() < st.CookieShare {
					headers["Cookie"] = fmt.Sprintf("__cf_bm=%016x", rng.Uint64())
				}
				j := job{stream: st.Name, t: tpl, method: tpl.Method, headers: headers,
					url:  bases[tpl.Upstream] + expand(tpl.Path, cfg.Data, rng, st.HotShare),
					body: expand(tpl.Body, cfg.Data, rng, st.HotShare)}
				if j.method == "" {
					j.method = http.MethodGet
				}
				j.scheduled = rec.start.Add(time.Duration(t * float64(time.Second)))
				planned.Add(1)
				if wait := time.Until(j.scheduled); wait > 0 {
					time.Sleep(wait)
				}
				if n := inflight.Add(1); n > maxInflight {
					inflight.Add(-1)
					overflow.Add(1)
					rec.record(j.stream, j.t, j.scheduled, 0, "client_overflow", 0)
					continue
				} else {
					storeMax(&maxSeen, n)
				}
				wg.Add(1)
				go send(j)
			}
		}()
	}
	schedulers.Wait()
	wg.Wait()
	elapsed := time.Since(rec.start)
	result := buildResult(rec, &cfg, sc, *name, *label, raw, elapsed, overflow.Load(), maxSeen.Load(), planned.Load(), *scale, *cookieShare)
	printSummary(result)
	if *outPath != "" {
		data, _ := json.MarshalIndent(result, "", " ")
		return writeResultFile(*outPath, append(data, '\n'))
	}
	return nil
}

// writeResultFile writes the raw result file readable by its owner only: results
// stay private to the person who ran the load. The data goes to a new file
// created next to the final name (exclusively, mode 0600) and is then renamed
// over it, so the write never goes through whatever already has the final
// name: a symbolic link or a second name for another file is replaced, and the
// file it pointed to is left as it was.
func writeResultFile(path string, data []byte) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), ".loadgen-result-*")
	if err != nil {
		return err
	}
	name := tmp.Name()
	_, err = tmp.Write(data)
	if closeErr := tmp.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(name, path)
	}
	if err != nil {
		os.Remove(name)
	}
	return err
}

func buildResult(rec *recorder, cfg *Config, sc Scenario, name, label string, raw []byte, elapsed time.Duration, overflow, maxInflight, planned int64, scale, cookieOverride float64) map[string]any {
	sum := sha256.Sum256(raw)
	fams := map[string]any{}
	classes := map[string]*struct {
		count, ok int64
		hist      *hist
	}{}
	for fname, f := range rec.families {
		errRate := 0.0
		if f.count > 0 {
			errRate = 1 - float64(f.ok)/float64(f.count)
		}
		statuses := map[string]int64{}
		for k, v := range f.statuses {
			statuses[fmt.Sprint(k)] = v
		}
		fams[fname] = map[string]any{"class": f.class, "count": f.count, "ok": f.ok, "fail_rate": math.Round(errRate*10000) / 10000,
			"status": statuses, "errors": f.errs, "latency_ms": f.hist.summary()}
		c := classes[f.class]
		if c == nil {
			c = &struct {
				count, ok int64
				hist      *hist
			}{hist: newHist()}
			classes[f.class] = c
		}
		c.count += f.count
		c.ok += f.ok
		c.hist.merge(f.hist)
	}
	classOut := map[string]any{}
	for k, c := range classes {
		rate := 0.0
		if c.count > 0 {
			rate = 1 - float64(c.ok)/float64(c.count)
		}
		classOut[k] = map[string]any{"count": c.count, "ok": c.ok, "fail_rate": math.Round(rate*10000) / 10000,
			"throughput_ok_per_s": math.Round(float64(c.ok)/elapsed.Seconds()*10) / 10, "latency_ms": c.hist.summary()}
	}
	timeline := []map[string]any{}
	for stream, secs := range rec.seconds {
		keys := make([]int, 0, len(secs))
		for k := range secs {
			keys = append(keys, k)
		}
		sort.Ints(keys)
		for _, k := range keys {
			s := secs[k]
			timeline = append(timeline, map[string]any{"t": k, "stream": stream, "sent": s.sent, "ok": s.ok, "bad": s.bad,
				"p50": math.Round(s.hist.quantile(.5)*10) / 10, "p95": math.Round(s.hist.quantile(.95)*10) / 10, "p99": math.Round(s.hist.quantile(.99)*10) / 10,
				"ess_ok": s.essOK, "ess_bad": s.essBad, "ess_p95": math.Round(s.essHist.quantile(.95)*10) / 10})
		}
	}
	return map[string]any{
		"tool": "scripts/perf/load/loadgen", "scenario": name, "label": label, "description": sc.Description,
		"config_sha256": hex.EncodeToString(sum[:]), "seed": cfg.Seed, "scale": scale,
		"started_at": rec.start.UTC().Format(time.RFC3339), "elapsed_s": math.Round(elapsed.Seconds()*10) / 10,
		"cookie_share_override": cookieOverride, "planned_requests": planned, "client_overflow": overflow, "max_inflight_seen": maxInflight,
		"classes": classOut, "families": fams, "timeline": timeline,
	}
}

func printSummary(r map[string]any) {
	fmt.Printf("scenario %v: %v s, planned %v, overflow %v, max in flight %v\n", r["scenario"], r["elapsed_s"], r["planned_requests"], r["client_overflow"], r["max_inflight_seen"])
	classes := r["classes"].(map[string]any)
	keys := make([]string, 0, len(classes))
	for k := range classes {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	for _, k := range keys {
		c := classes[k].(map[string]any)
		l := c["latency_ms"].(map[string]float64)
		fmt.Printf("  %-10s n=%-7v ok/s=%-7v fail=%-6v p50=%-6v p95=%-7v p99=%-7v max=%v ms\n", k, c["count"], c["throughput_ok_per_s"], c["fail_rate"], l["p50"], l["p95"], l["p99"], l["max"])
	}
}

type multiFlag []string

func (m *multiFlag) String() string     { return strings.Join(*m, ",") }
func (m *multiFlag) Set(v string) error { *m = append(*m, v); return nil }

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: loadgen run|proxy [flags]")
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "run":
		err = run(os.Args[2:])
	case "proxy":
		err = proxy(os.Args[2:])
	default:
		err = fmt.Errorf("unknown command %q", os.Args[1])
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "loadgen:", err)
		os.Exit(1)
	}
}

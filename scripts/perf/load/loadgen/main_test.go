package main

import (
	"math/rand"
	"strings"
	"testing"
)

func TestCheckTargetRefusesProductionAndRemoteHosts(t *testing.T) {
	refused := []string{
		"https://mielenosoitukset.fi", "https://www.mielenosoitukset.fi/", "https://api.mielenosoitukset.fi/api",
		"https://MIELENOSOITUKSET.FI", "https://mielenosoitukset.fi.", "https://mielenosoitukset.fi:443",
		"https://user@mielenosoitukset.fi", "https://cdn2.mielenosoitukset.fi", "https://admin.mielenosoitukset.fi",
		"https://pr-5.mielenosoitukset.fi", "https://pr-5.cdn2.mielenosoitukset.fi", "https://pr-5.mielenosoitukset.fi.",
		"https://pr-5.evil.com", "https://pr-1.8.8.8.8.nip.io", "https://127.0.0.1.nip.io",
		"https://example.com", "http://10.0.0.1:8090", "http://192.0.2.1", "http://8.8.8.8", "http://0.0.0.0:8090",
		"http://localhost@evil.com", "http://localhost.", "http://foo.localhost.", "ftp://127.0.0.1", "not a url",
	}
	for _, target := range refused {
		if err := checkTarget(target); err == nil {
			t.Errorf("%s was allowed", target)
		}
	}
	allowed := []string{"http://127.0.0.1:8090", "http://[::1]:8091", "http://localhost:1", "https://miekkari.localhost:8443",
		"http://stack.test", "unix:/tmp/x.sock"}
	for _, target := range allowed {
		if err := checkTarget(target); err != nil {
			t.Errorf("%s refused: %v", target, err)
		}
	}
}

func TestExpandIsDeterministicAndUsesHotItem(t *testing.T) {
	data := map[string][]string{"detail": {"hot", "a", "b", "c"}, "city": {"helsinki"}}
	a := rand.New(rand.NewSource(7))
	b := rand.New(rand.NewSource(7))
	for range 50 {
		x := expand("/demonstration/{detail}?c={city}&r={rand}", data, a, 0.5)
		y := expand("/demonstration/{detail}?c={city}&r={rand}", data, b, 0.5)
		if x != y {
			t.Fatalf("same seed, different expansion: %s vs %s", x, y)
		}
	}
	rng := rand.New(rand.NewSource(1))
	hot := 0
	for range 1000 {
		if expand("{detail}", data, rng, 1) == "hot" {
			hot++
		}
	}
	if hot != 1000 {
		t.Fatalf("hot share 1 picked hot %d/1000", hot)
	}
	if got := expand(`{"demo_id":"{city}"}`, data, rng, 0); got != `{"demo_id":"helsinki"}` {
		t.Fatalf("placeholder inside JSON not expanded: %s", got)
	}
	if got := expand("/x/{unknown}", data, rng, 0); got != "/x/{unknown}" {
		t.Fatalf("unknown placeholder changed: %s", got)
	}
}

func TestHistQuantiles(t *testing.T) {
	h := newHist()
	for i := 1; i <= 1000; i++ {
		h.add(float64(i * 1000)) // 1..1000 ms
	}
	for q, want := range map[float64]float64{0.5: 500, 0.99: 990} {
		got := h.quantile(q)
		if got < want*0.97 || got > want*1.03 {
			t.Errorf("q%.2f = %.1f ms, want about %.0f", q, got, want)
		}
	}
	if h.quantile(1) != 1000 {
		t.Errorf("max quantile %.1f", h.quantile(1))
	}
}

func TestRateAtStages(t *testing.T) {
	stages := []Stage{{DurationS: 10, From: 0, To: 100}, {DurationS: 5, From: 100, To: 100}}
	if r, _ := rateAt(stages, 5); r != 50 {
		t.Errorf("ramp midpoint %v", r)
	}
	if r, _ := rateAt(stages, 12); r != 100 {
		t.Errorf("hold %v", r)
	}
	if _, ok := rateAt(stages, 15); ok {
		t.Error("past the end still running")
	}
}

func TestClientAddressUsesDocumentationRanges(t *testing.T) {
	rng := rand.New(rand.NewSource(3))
	for range 500 {
		a := clientAddress(rng, 5000)
		if !strings.HasPrefix(a, "198.51.100.") && !strings.HasPrefix(a, "203.0.113.") && !strings.HasPrefix(a, "2001:db8::") {
			t.Fatalf("address outside documentation ranges: %s", a)
		}
	}
}

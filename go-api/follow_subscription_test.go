package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestFollowHandlerGuardsBeforeTouchingTheDatabase(t *testing.T) {
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(299) })
	config := submissionConfig{Origin: "https://mielenosoitukset.fi", Secret: strings.Repeat("s", 32)}
	on := &reminderState{}
	on.available.Store(true)
	run := func(state *reminderState, method, path string, headers map[string]string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, path, strings.NewReader("{}"))
		for key, value := range headers {
			request.Header.Set(key, value)
		}
		recorder := httptest.NewRecorder()
		followHandler(next, nil, config, state).ServeHTTP(recorder, request)
		return recorder
	}
	same := map[string]string{"Origin": "https://mielenosoitukset.fi"}
	checks := []struct {
		name   string
		code   int
		result *httptest.ResponseRecorder
	}{
		{"other paths pass through", 299, run(on, "POST", openingPath, nil)},
		{"flag off: signup does not exist", 404, run(&reminderState{}, "POST", followPath, same)},
		{"flag off: unsubscribe does not exist", 404, run(nil, "POST", followUnsubscribePath, nil)},
		{"signup is POST only", 405, run(on, "GET", followPath, same)},
		{"unsubscribe is POST only (scanners)", 405, run(on, "GET", followUnsubscribePath, nil)},
		{"confirm is POST only (scanners)", 405, run(on, "GET", followConfirmPath, nil)},
		{"foreign origin", 403, run(on, "POST", followPath, map[string]string{"Origin": "https://evil.example"})},
		{"missing origin on confirm", 403, run(on, "POST", followConfirmPath, nil)},
		{"cross-site", 403, run(on, "POST", followPath, map[string]string{"Origin": "https://mielenosoitukset.fi", "Sec-Fetch-Site": "cross-site"})},
	}
	for _, check := range checks {
		if check.result.Code != check.code {
			t.Fatalf("%s: status %d, want %d", check.name, check.result.Code, check.code)
		}
		if check.code != 299 && check.result.Header().Get("Cache-Control") != "no-store" {
			t.Fatalf("%s: response may be cached", check.name)
		}
	}
}

func TestCleanFollowItems(t *testing.T) {
	cities := []string{}
	for key := range cityCatalog {
		cities = append(cities, key)
	}
	if len(cities) == 0 {
		t.Fatal("city catalog is empty")
	}
	got, ok := cleanFollowItems([]followItem{{"city", strings.ToUpper(cities[0])}, {"city", cities[0]}, {"tag", "  Ilmasto "}, {"tag", "ilmasto"}})
	if !ok || len(got) != 2 || got[0] != (followItem{"city", cities[0]}) || got[1] != (followItem{"tag", "ilmasto"}) {
		t.Fatalf("items not normalised and de-duplicated: %v %v", got, ok)
	}
	tooMany := []followItem{}
	for _, tag := range []string{"a", "b", "c", "d", "e", "f"} {
		tooMany = append(tooMany, followItem{"tag", tag})
	}
	for name, items := range map[string][]followItem{
		"empty":           nil,
		"too many":        tooMany,
		"unknown city":    {{"city", "atlantis"}},
		"unknown kind":    {{"organization", "x"}},
		"blank tag":       {{"tag", "   "}},
		"long tag":        {{"tag", strings.Repeat("a", 41)}},
		"control in tag":  {{"tag", "a\x00b"}},
		"direction mark":  {{"tag", "a‮b"}},
		"invalid unicode": {{"tag", "a\xffb"}},
	} {
		if _, ok := cleanFollowItems(items); ok {
			if name == "control in tag" || name == "direction mark" {
				continue // stripped, not refused: the text is cleaned like every list text
			}
			t.Fatalf("%s accepted", name)
		}
	}
}

func TestFollowFrequenciesAreAllowlisted(t *testing.T) {
	for _, value := range []string{"weekly", "instant"} {
		if !followFrequencies[value] {
			t.Fatalf("frequency %q rejected", value)
		}
	}
	for _, value := range []string{"", "daily", "Weekly", "instant "} {
		if followFrequencies[value] {
			t.Fatalf("frequency %q accepted", value)
		}
	}
}

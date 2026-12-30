package main

import (
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

func TestDescriptionHTMLKeepsEditorVocabulary(t *testing.T) {
	cases := map[string]string{
		"":                          "",
		"   ":                       "",
		"Plain text & more":         "Plain text &amp; more",
		"<p>Hei</p><p><br></p>":     "<p>Hei</p><p><br></p>",
		"<h2>Otsikko</h2><hr>":      "<h2>Otsikko</h2><hr>",
		"<ul><li>a</li></ul>":       "<ul><li>a</li></ul>",
		"<ol><li>b</li></ol>":       "<ol><li>b</li></ol>",
		"<pre><code>x</code></pre>": "<pre><code>x</code></pre>",
		// The parser drops the newline right after <pre>; the output adds none back,
		// like the browser sanitizer's innerHTML, so both re-parse to the same text.
		"<pre>\n\nkept</pre>":   "<pre>\nkept</pre>",
		"<pre>\n\n\nkept</pre>": "<pre>\n\nkept</pre>",
		"<blockquote><em>q</em> <i>i</i> <b>b</b></blockquote>": "<blockquote><em>q</em> <i>i</i> <b>b</b></blockquote>",
		// Unknown elements are unwrapped; their text stays.
		`<div class="x"><span style="color:red">kept</span></div>`: "kept",
		`<p class="ql-align-center" style="x">p</p>`:               "<p>p</p>",
		// Entities are decoded by the parser and escaped again.
		"<p>&lt;script&gt; &amp;amp; &eacute;</p>": "<p>&lt;script&gt; &amp;amp; é</p>",
		// The parser closes and nests tags the way a browser does.
		"<p>unclosed<p>next": "<p>unclosed</p><p>next</p>",
		"<b>a<p>b</b>c":      "<b>a</b><p><b>b</b>c</p>",
	}
	for input, want := range cases {
		if got := describe(input); got != want {
			t.Errorf("descriptionHTML(%q) = %q, want %q", input, got, want)
		}
	}
	if describe(nil) != "" || describe(42) != "" {
		t.Error("non-string descriptions must give an empty string")
	}
}

// describe is descriptionHTML for inputs the parser accepts.
func describe(value any) string {
	described, _ := descriptionHTML(value)
	return described
}

func TestDescriptionHTMLDropsActiveContent(t *testing.T) {
	cases := map[string]string{
		"<script>alert(1)</script>ok":                          "ok",
		"<style>p{}</style>ok":                                 "ok",
		`<img src=x onerror="alert(1)">ok`:                     "ok",
		`<p onclick="alert(1)">ok</p>`:                         "<p>ok</p>",
		"<iframe src=//evil></iframe>ok":                       "ok",
		"<svg><script>alert(1)</script><text>t</text></svg>ok": "ok",
		"<math><mi>x</mi></math>ok":                            "ok",
		"<form><input value=x><button>b</button></form>ok":     "ok",
		"<template><p>t</p></template>ok":                      "ok",
		// In the body, so the discard list (not the move to <head>) drops them.
		"x<template><p>t</p></template>y": "xy",
		"x<style>p{color:red}</style>y":   "xy",
		"x<script>alert(1)</script>y":     "xy",
		// Without their discard entries these would be unwrapped and keep their text.
		"x<iframe>t</iframe>y":                     "xy",
		"x<form><p>t</p></form>y":                  "xy",
		"x<button>t</button>y":                     "xy",
		"<object data=x>o</object><embed src=x>ok": "ok",
		"<textarea><p>t</p></textarea><select><option>o</option></select>ok": "ok",
		"<!-- comment -->ok": "ok",
		// Scripting is off, as in DOMParser: noscript content is markup, not raw text.
		"<noscript><p>n</p></noscript>": "<p>n</p>",
		// Leading head content goes to <head>, which the browser sanitizer skips too.
		"<title>t</title>ok": "ok",
		// In the body, a raw-text element outside the list keeps only escaped text.
		"x<title><b>t</b></title>ok": "x&lt;b&gt;t&lt;/b&gt;ok",
	}
	for input, want := range cases {
		if got := describe(input); got != want {
			t.Errorf("descriptionHTML(%q) = %q, want %q", input, got, want)
		}
	}
}

func TestDescriptionHTMLLinks(t *testing.T) {
	cases := map[string]string{
		`<a href="https://example.test/x?a=1&amp;b=2" target="_blank" onclick="x">l</a>`: `<a href="https://example.test/x?a=1&amp;b=2" rel="noopener noreferrer">l</a>`,
		`<a href="https://example.test">l</a>`:                                           `<a href="https://example.test/" rel="noopener noreferrer">l</a>`,
		`<a href=" /demonstrations ">l</a>`:                                              `<a href="/demonstrations" rel="noopener noreferrer">l</a>`,
		`<a href="#kohta">l</a>`:                                                         `<a href="#kohta" rel="noopener noreferrer">l</a>`,
		`<a href="javascript:alert(1)">l</a>`:                                            `<a>l</a>`,
		`<a href="JaVaScRiPt:alert(1)">l</a>`:                                            `<a>l</a>`,
		`<a href="jav&#x61;script:alert(1)">l</a>`:                                       `<a>l</a>`,
		"<a href=\"java\tscript:alert(1)\">l</a>":                                        `<a>l</a>`,
		`<a href="data:text/html,x">l</a>`:                                               `<a>l</a>`,
		// A host but another scheme: only the scheme check refuses these.
		`<a href="javascript://example.test/%0aalert(document.domain)">l</a>`: `<a>l</a>`,
		`<a href="data://text/html,x">l</a>`:                                  `<a>l</a>`,
		`<a href="ftp://example.test/x">l</a>`:                                `<a>l</a>`,
		// An http(s) scheme without "//" has no host; the browser would resolve it
		// against the page, so it is refused rather than guessed.
		`<a href="https:example.test">l</a>`: `<a>l</a>`,
		// A browser removes tabs and newlines from URLs, which would turn this
		// site-relative path into the protocol-relative //evil.example.
		`<a href="/&#9;/evil.example">l</a>`:                             `<a>l</a>`,
		`<a href="/&#10;/evil.example">l</a>`:                            `<a>l</a>`,
		`<a href="mailto:a@example.test">l</a>`:                          `<a>l</a>`,
		`<a href="//evil.test/x">l</a>`:                                  `<a>l</a>`,
		`<a href="/\evil.test">l</a>`:                                    `<a>l</a>`,
		`<a href="www.example.test">l</a>`:                               `<a>l</a>`,
		`<a>l</a>`:                                                       `<a>l</a>`,
		`<a href="https://example.test/&quot;onmouseover=&quot;x">l</a>`: `<a href="https://example.test/%22onmouseover=%22x" rel="noopener noreferrer">l</a>`,
	}
	for input, want := range cases {
		if got := describe(input); got != want {
			t.Errorf("descriptionHTML(%q) = %q, want %q", input, got, want)
		}
	}
}

func TestDescriptionHTMLOutputHasOnlyAllowedMarkup(t *testing.T) {
	inputs := []string{
		`<p>a<scr<script>ipt>alert(1)</script></p>`,
		`<<p>>x<</p>>`,
		`<a href="https://e.test/"><img src=x onerror=alert(1)></a>`,
		`<p title="</p><script>alert(1)</script>">x</p>`,
		`<svg><p>breaks out of svg</p></svg>`,
		"<![CDATA[<script>alert(1)</script>]]>",
		`<math><mtext><table><mglyph><style><img src=x onerror=alert(1)>`,
	}
	for _, input := range inputs {
		got := describe(input)
		for _, forbidden := range []string{"<script", "<img", "<svg", "<math", "<style", "onerror", "<table", "title="} {
			if strings.Contains(strings.ToLower(got), forbidden) {
				t.Errorf("descriptionHTML(%q) = %q contains %s", input, got, forbidden)
			}
		}
	}
}

func TestDetailPayloadCarriesDescriptionHTML(t *testing.T) {
	doc := bson.M{"_id": bson.NewObjectID(), "title": "Otsikko", "description": "<p>Alkuperäinen<script>x</script></p>",
		"translations": bson.M{"en": bson.M{"description": "<p><strong>English</strong></p>"}}}
	if got := demonstrationPayload(doc, "fi")["description_html"]; got != "<p>Alkuperäinen</p>" {
		t.Errorf("fi description_html = %#v", got)
	}
	if got := demonstrationPayload(doc, "en")["description_html"]; got != "<p><strong>English</strong></p>" {
		t.Errorf("translated description_html must follow the served description, got %#v", got)
	}
	if got := demonstrationPayload(bson.M{"_id": bson.NewObjectID(), "title": "T"}, "fi")["description_html"]; got != "" {
		t.Errorf("missing description gives %#v, want empty string", got)
	}
	if _, listed := publicPayload(doc, "fi")["description_html"]; listed {
		t.Error("only the detail payload carries description_html")
	}
	long := strings.Repeat("<p>Pitkä kuvaus.</p>", descriptionHTMLMaxBytes/len("<p>Pitkä kuvaus.</p>")+1)
	if _, present := demonstrationPayload(bson.M{"_id": bson.NewObjectID(), "title": "T", "description": long}, "fi")["description_html"]; present {
		t.Error("a description_html over the size limit must be left out, so the page falls back to the browser sanitizer")
	}
	// The limit counts the JSON encoding, two quotes included.
	atLimit := strings.Repeat("a", descriptionHTMLMaxBytes-2)
	if got := demonstrationPayload(bson.M{"_id": bson.NewObjectID(), "title": "T", "description": atLimit}, "fi")["description_html"]; got != atLimit {
		t.Error("a description_html whose encoding is at the size limit is kept")
	}
	// 8,000 ampersands are 40,000 bytes of markup (&amp;) but over 80,000 bytes once
	// encoding/json writes each & as a six-byte escape.
	escaped := strings.Repeat("&", 8000)
	if raw, _ := descriptionHTML(escaped); len(raw) >= descriptionHTMLMaxBytes {
		t.Fatalf("test input should be under the limit before encoding, got %d bytes", len(raw))
	}
	if _, present := demonstrationPayload(bson.M{"_id": bson.NewObjectID(), "title": "T", "description": escaped}, "fi")["description_html"]; present {
		t.Error("a description_html whose JSON encoding is over the limit must be left out")
	}
}

func TestDescriptionHTMLParseErrorLeavesFieldOut(t *testing.T) {
	deep := strings.Repeat("<div>", 600) + "x"
	if got, ok := descriptionHTML(deep); ok || got != "" {
		t.Fatalf("descriptionHTML(600 open elements) = %q, %v; want the parser's refusal", got, ok)
	}
	if _, present := demonstrationPayload(bson.M{"_id": bson.NewObjectID(), "title": "T", "description": deep}, "fi")["description_html"]; present {
		t.Error("a description the parser refuses must leave description_html out, not serve escaped markup")
	}
}

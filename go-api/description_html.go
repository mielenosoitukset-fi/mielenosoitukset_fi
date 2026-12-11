package main

import (
	stdhtml "html"
	"net/url"
	"regexp"
	"strings"

	"golang.org/x/net/html"
)

// The detail page's rich-text vocabulary. It mirrors sanitizeDescription in
// frontend/src/components/detail/content.ts, so a server-rendered page and a
// browser-rendered one show the same description.
var descriptionAllowed = map[string]bool{
	"p": true, "br": true, "ul": true, "ol": true, "li": true, "strong": true, "b": true, "em": true, "i": true,
	"blockquote": true, "h2": true, "h3": true, "h4": true, "hr": true, "code": true, "pre": true, "a": true,
}

// Elements whose whole subtree is dropped, text included.
var descriptionDiscarded = map[string]bool{
	"script": true, "style": true, "iframe": true, "object": true, "embed": true, "form": true, "input": true,
	"button": true, "textarea": true, "select": true, "template": true, "svg": true, "math": true,
}

var descriptionControl = regexp.MustCompile(`[\x00-\x1f\x7f]`)

// descriptionHTMLMaxBytes bounds the field. A longer result is left out of the
// payload, and the detail page sanitizes the description in the browser as it
// did before, so the rare very long description cannot push a response past the
// shared cache's entry limit (responseMaxBytes, 256 KiB).
const descriptionHTMLMaxBytes = 64 << 10

// descriptionHref mirrors safeHref in content.ts: site-relative paths and
// fragments, or absolute http(s) URLs. Anything else gives no link target.
func descriptionHref(value string) string {
	href := strings.TrimSpace(value)
	if href == "" || descriptionControl.MatchString(href) || strings.HasPrefix(href, "//") || strings.Contains(href, `\`) {
		return ""
	}
	if strings.HasPrefix(href, "/") || strings.HasPrefix(href, "#") {
		return href
	}
	parsed, err := url.Parse(href)
	if err != nil || (parsed.Scheme != "https" && parsed.Scheme != "http") || parsed.Host == "" {
		return ""
	}
	// Serialize like the browser's URL: lower-case host, at least a "/" path.
	parsed.Host = strings.ToLower(parsed.Host)
	if parsed.Path == "" {
		parsed.Path = "/"
	}
	return parsed.String()
}

// descriptionHTML rebuilds a stored description from the allowed vocabulary
// only: no attributes except a checked link target, never input markup. The
// result is safe to insert as HTML. It parses like a browser's DOMParser
// (scripting off), so the tree matches what the detail page builds itself.
func descriptionHTML(value any) string {
	stored, _ := value.(string)
	if strings.TrimSpace(stored) == "" {
		return ""
	}
	root, err := html.ParseWithOptions(strings.NewReader(stored), html.ParseOptionEnableScripting(false))
	if err != nil {
		return stdhtml.EscapeString(stored)
	}
	var output strings.Builder
	var walk func(*html.Node)
	walk = func(node *html.Node) {
		switch node.Type {
		case html.TextNode:
			output.WriteString(stdhtml.EscapeString(node.Data))
			return
		case html.ElementNode:
		default:
			return
		}
		if descriptionDiscarded[node.Data] {
			return
		}
		tag := node.Namespace == "" && descriptionAllowed[node.Data]
		if tag {
			output.WriteString("<" + node.Data)
			if node.Data == "a" {
				for _, attr := range node.Attr {
					if attr.Namespace == "" && attr.Key == "href" {
						if href := descriptionHref(attr.Val); href != "" {
							output.WriteString(` href="` + stdhtml.EscapeString(href) + `" rel="noopener noreferrer"`)
						}
						break
					}
				}
			}
			// No extra newline after <pre>: the browser sanitizer's innerHTML adds none
			// either, so a leading newline is dropped when either string is parsed.
			output.WriteString(">")
		}
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
		if tag && node.Data != "br" && node.Data != "hr" {
			output.WriteString("</" + node.Data + ">")
		}
	}
	if body := descriptionBody(root); body != nil {
		for child := body.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	return output.String()
}

// descriptionBody finds <body> in a parsed document; the browser sanitizer
// reads only the body's children too.
func descriptionBody(node *html.Node) *html.Node {
	if node.Type == html.ElementNode && node.Data == "body" && node.Namespace == "" {
		return node
	}
	for child := node.FirstChild; child != nil; child = child.NextSibling {
		if found := descriptionBody(child); found != nil {
			return found
		}
	}
	return nil
}

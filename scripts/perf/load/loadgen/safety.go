package main

import (
	"fmt"
	"net"
	"net/url"
	"regexp"
	"strings"
)

// Production names are refused even when an allow pattern would match them.
var productionHosts = regexp.MustCompile(`(?i)^(www\.|api\.)?mielenosoitukset\.fi$`)

// previewHost matches the per-pull-request preview hostnames (pr-<id>.<domain>).
var previewHost = regexp.MustCompile(`(?i)^pr-[0-9]+\.`)

// checkTarget refuses every target that is not this machine, a .localhost/.test
// name, or (with allowPreview) a pull request preview host. Load tests must never
// reach production or a third party.
func checkTarget(raw string, allowPreview bool) error {
	if strings.HasPrefix(raw, "unix:") {
		return nil
	}
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" {
		return fmt.Errorf("invalid target %q", raw)
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return fmt.Errorf("target %q: only http, https and unix: are supported", raw)
	}
	host := strings.ToLower(u.Hostname())
	if productionHosts.MatchString(host) {
		return fmt.Errorf("target %q is production: refused", raw)
	}
	if host == "localhost" || strings.HasSuffix(host, ".localhost") || strings.HasSuffix(host, ".test") {
		return nil
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return nil
	}
	if allowPreview && previewHost.MatchString(host) {
		return nil
	}
	return fmt.Errorf("target %q is not local (loopback, *.localhost, *.test) or an allowed preview host: refused", raw)
}

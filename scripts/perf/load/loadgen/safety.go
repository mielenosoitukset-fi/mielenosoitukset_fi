package main

import (
	"errors"
	"fmt"
	"net"
	"net/url"
	"regexp"
	"strings"
	"syscall"
	"time"
)

// The site's own domain and every name under it are refused before anything
// else, whatever the case and with or without a trailing dot.
var siteDomain = regexp.MustCompile(`(?i)(^|\.)mielenosoitukset\.fi\.?$`)

// checkTarget refuses every target that is not this machine: a Unix socket, a
// loopback address, localhost, or a .localhost or .test name. Load tests must
// never reach production, a preview environment or a third party.
func checkTarget(raw string) error {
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
	if siteDomain.MatchString(host) {
		return fmt.Errorf("target %q is the site's domain: refused", raw)
	}
	if host == "localhost" || strings.HasSuffix(host, ".localhost") || strings.HasSuffix(host, ".test") {
		return nil
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return nil
	}
	return fmt.Errorf("target %q is not local (unix:, loopback, localhost, *.localhost, *.test): refused", raw)
}

// checkTemplates requires every request template's path to start with "/".
// The request URL is the checked base plus the expanded path, so a path that
// started with "@" (or with a placeholder whose value does) would turn the
// checked base into userinfo and send the request to another host.
func checkTemplates(mixes map[string][]Template) error {
	for mix, templates := range mixes {
		for _, t := range templates {
			if !strings.HasPrefix(t.Path, "/") {
				return fmt.Errorf("mix %s template %s: path %q must start with \"/\"", mix, t.Name, t.Path)
			}
		}
	}
	return nil
}

// loopbackControl runs after a name has been resolved and before the socket
// connects, so it sees the address actually dialled. It refuses every TCP
// address that is not loopback: checkTarget and checkUpstream check the
// configured text, and a hosts-file entry, a search domain or a resolver can
// still map a local-looking name to another machine.
func loopbackControl(network, address string, _ syscall.RawConn) error {
	if strings.HasPrefix(network, "unix") {
		return nil
	}
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return fmt.Errorf("connect %q: %v", address, err)
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return nil
	}
	return fmt.Errorf("connect to %s refused: %w", address, errNotLoopback)
}

var errNotLoopback = errors.New("not a loopback address")

// dialResolver is nil (the system resolver) except in tests, which use it to
// make a local-looking name resolve to another machine.
var dialResolver *net.Resolver

// localDialer is the only dialer loadgen and the fault proxy use.
func localDialer(timeout time.Duration) *net.Dialer {
	return &net.Dialer{Timeout: timeout, Control: loopbackControl, Resolver: dialResolver}
}

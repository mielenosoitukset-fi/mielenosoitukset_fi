package main

import (
	"crypto/subtle"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// faultState is shared by every proxied connection and changed through the
// control endpoint while a load test runs.
type faultState struct {
	delayMS atomic.Int64 // added once per request/response round trip
	down    atomic.Bool  // refuse new connections and close open ones
	token   string       // required, in X-Fault-Token, to change the state
	mu      sync.Mutex
	conns   map[net.Conn]struct{}
}

func splitAddr(raw string) (network, address string) {
	if rest, ok := strings.CutPrefix(raw, "unix:"); ok {
		return "unix", rest
	}
	return "tcp", strings.TrimPrefix(raw, "tcp:")
}

// checkUpstream allows only a unix socket or a loopback TCP address, so the
// fault proxy cannot forward to another machine.
func checkUpstream(raw string) error {
	network, address := splitAddr(raw)
	if network == "unix" {
		if address == "" {
			return fmt.Errorf("upstream %q: empty socket path", raw)
		}
		return nil
	}
	host, _, err := net.SplitHostPort(address)
	if err != nil {
		return fmt.Errorf("upstream %q: %v", raw, err)
	}
	if strings.EqualFold(host, "localhost") {
		return nil
	}
	if ip := net.ParseIP(host); ip != nil && ip.IsLoopback() {
		return nil
	}
	return fmt.Errorf("upstream %q is not on this machine (unix: or loopback only): refused", raw)
}

// proxy forwards a TCP or unix socket and can add latency or simulate an
// outage. It only listens on, and forwards to, loopback addresses or unix
// sockets. The control endpoint reports the state on GET and changes it only
// on POST with the token from LOADGEN_CONTROL_TOKEN.
func proxy(args []string) error {
	fs := flag.NewFlagSet("proxy", flag.ExitOnError)
	listen := fs.String("listen", "", "tcp:127.0.0.1:port or unix:/path")
	upstream := fs.String("upstream", "", "tcp:127.0.0.1:port or unix:/path")
	control := fs.String("control", "", "loopback host:port for POST /fault?delay_ms=N&down=0|1 (X-Fault-Token header)")
	delay := fs.Int64("delay-ms", 0, "initial added latency per round trip")
	fs.Parse(args)
	if err := checkUpstream(*upstream); err != nil {
		return err
	}
	ln, err := listenLoopback(*listen)
	if err != nil {
		return err
	}
	state := &faultState{conns: map[net.Conn]struct{}{}, token: os.Getenv("LOADGEN_CONTROL_TOKEN")}
	state.delayMS.Store(*delay)
	if *control != "" {
		host, _, err := net.SplitHostPort(*control)
		if ip := net.ParseIP(host); err != nil || ip == nil || !ip.IsLoopback() {
			return fmt.Errorf("control %q must be a loopback address", *control)
		}
		if len(state.token) < 16 {
			return fmt.Errorf("control endpoint needs LOADGEN_CONTROL_TOKEN (16 characters or more)")
		}
		go func() { log.Fatal(http.ListenAndServe(*control, state)) }()
	}
	upNet, upAddr := splitAddr(*upstream)
	log.Printf("proxy %s -> %s (delay %d ms)", *listen, *upstream, *delay)
	for {
		c, err := ln.Accept()
		if err != nil {
			return err
		}
		if state.down.Load() {
			c.Close()
			continue
		}
		go state.serve(c, upNet, upAddr)
	}
}

func listenLoopback(raw string) (net.Listener, error) {
	network, address := splitAddr(raw)
	if network == "unix" {
		if err := removeStaleSocket(address); err != nil {
			return nil, err
		}
		return net.Listen("unix", address)
	}
	host, _, err := net.SplitHostPort(address)
	if ip := net.ParseIP(host); err != nil || ip == nil || !ip.IsLoopback() {
		return nil, fmt.Errorf("listen %q must be a loopback address", raw)
	}
	return net.Listen("tcp", address)
}

// removeStaleSocket clears the way for a unix listener. A socket left by an
// earlier run is removed; any other file at the path (a regular file, a
// directory or a symbolic link, even one to a socket) is left alone and the
// listen is refused, so a mistyped path cannot delete someone's file.
func removeStaleSocket(path string) error {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return fmt.Errorf("listen unix:%s: %v", path, err)
	}
	if info.Mode()&os.ModeSocket == 0 {
		return fmt.Errorf("listen unix:%s: something other than a socket is at that path: refused", path)
	}
	if err := os.Remove(path); err != nil {
		return fmt.Errorf("listen unix:%s: removing the stale socket: %v", path, err)
	}
	return nil
}

func (s *faultState) track(c net.Conn, add bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if add {
		s.conns[c] = struct{}{}
	} else {
		delete(s.conns, c)
	}
}

func (s *faultState) serve(client net.Conn, network, address string) {
	defer client.Close()
	up, err := localDialer(3*time.Second).Dial(network, address)
	if err != nil {
		if errors.Is(err, errNotLoopback) {
			log.Printf("proxy: %v", err)
		}
		return
	}
	defer up.Close()
	s.track(client, true)
	defer s.track(client, false)
	// pending marks a request sent upstream whose first response bytes have not
	// been delayed yet, so the delay applies once per round trip, not per chunk.
	var pending atomic.Bool
	done := make(chan struct{}, 2)
	go func() {
		buf := make([]byte, 64*1024)
		for {
			n, err := client.Read(buf)
			if n > 0 {
				pending.Store(true)
				if _, werr := up.Write(buf[:n]); werr != nil {
					break
				}
			}
			if err != nil {
				break
			}
		}
		done <- struct{}{}
	}()
	go func() {
		buf := make([]byte, 64*1024)
		for {
			n, err := up.Read(buf)
			if n > 0 {
				if pending.Swap(false) {
					if d := s.delayMS.Load(); d > 0 {
						time.Sleep(time.Duration(d) * time.Millisecond)
					}
				}
				if _, werr := client.Write(buf[:n]); werr != nil {
					break
				}
			}
			if err != nil {
				if err != io.EOF {
					break
				}
				break
			}
		}
		done <- struct{}{}
	}()
	<-done
}

func (s *faultState) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		// Read-only status, so a script can wait for the proxy to come up.
		if r.URL.RawQuery != "" {
			http.Error(w, "changes need POST", http.StatusMethodNotAllowed)
			return
		}
		s.writeStatus(w)
		return
	case http.MethodPost:
		got := r.Header.Get("X-Fault-Token")
		if s.token == "" || subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) != 1 {
			http.Error(w, "bad or missing X-Fault-Token", http.StatusForbidden)
			return
		}
	default:
		http.Error(w, "GET or POST only", http.StatusMethodNotAllowed)
		return
	}
	if v := r.URL.Query().Get("delay_ms"); v != "" {
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 0 {
			http.Error(w, "bad delay_ms", http.StatusBadRequest)
			return
		}
		s.delayMS.Store(n)
	}
	if v := r.URL.Query().Get("down"); v != "" {
		s.down.Store(v == "1")
		if v == "1" {
			s.mu.Lock()
			for c := range s.conns {
				c.Close()
			}
			s.mu.Unlock()
		}
	}
	s.writeStatus(w)
}

func (s *faultState) writeStatus(w http.ResponseWriter) {
	s.mu.Lock()
	open := len(s.conns)
	s.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"delay_ms": s.delayMS.Load(), "down": s.down.Load(), "open_connections": open})
}

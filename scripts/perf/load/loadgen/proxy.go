package main

import (
	"encoding/json"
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
	mu      sync.Mutex
	conns   map[net.Conn]struct{}
}

func splitAddr(raw string) (network, address string) {
	if rest, ok := strings.CutPrefix(raw, "unix:"); ok {
		return "unix", rest
	}
	return "tcp", strings.TrimPrefix(raw, "tcp:")
}

// proxy forwards a TCP or unix socket and can add latency or simulate an
// outage. It only listens on loopback addresses or unix sockets.
func proxy(args []string) error {
	fs := flag.NewFlagSet("proxy", flag.ExitOnError)
	listen := fs.String("listen", "", "tcp:127.0.0.1:port or unix:/path")
	upstream := fs.String("upstream", "", "tcp:127.0.0.1:port or unix:/path")
	control := fs.String("control", "", "loopback host:port for GET /fault?delay_ms=N&down=0|1")
	delay := fs.Int64("delay-ms", 0, "initial added latency per round trip")
	fs.Parse(args)
	ln, err := listenLoopback(*listen)
	if err != nil {
		return err
	}
	state := &faultState{conns: map[net.Conn]struct{}{}}
	state.delayMS.Store(*delay)
	if *control != "" {
		host, _, err := net.SplitHostPort(*control)
		if ip := net.ParseIP(host); err != nil || ip == nil || !ip.IsLoopback() {
			return fmt.Errorf("control %q must be a loopback address", *control)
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
		_ = os.Remove(address)
		return net.Listen("unix", address)
	}
	host, _, err := net.SplitHostPort(address)
	if ip := net.ParseIP(host); err != nil || ip == nil || !ip.IsLoopback() {
		return nil, fmt.Errorf("listen %q must be a loopback address", raw)
	}
	return net.Listen("tcp", address)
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
	up, err := net.DialTimeout(network, address, 3*time.Second)
	if err != nil {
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
	s.mu.Lock()
	open := len(s.conns)
	s.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"delay_ms": s.delayMS.Load(), "down": s.down.Load(), "open_connections": open})
}

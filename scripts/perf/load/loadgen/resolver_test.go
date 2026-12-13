package main

import (
	"context"
	"encoding/binary"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// fakeDNS answers every A query with one fixed IPv4 address and every other
// query with no answers. It is enough for Go's own resolver.
func fakeDNS(t *testing.T, answer net.IP) *net.Resolver {
	t.Helper()
	pc, err := net.ListenPacket("udp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { pc.Close() })
	go func() {
		buf := make([]byte, 512)
		for {
			n, from, err := pc.ReadFrom(buf)
			if err != nil {
				return
			}
			if n < 12 {
				continue
			}
			q := buf[12:n]
			end := 0
			for end < len(q) && q[end] != 0 {
				end += int(q[end]) + 1
			}
			if end+5 > len(q) {
				continue
			}
			question := q[:end+5]
			qtype := binary.BigEndian.Uint16(question[end+1:])
			resp := make([]byte, 0, 512)
			resp = append(resp, buf[0], buf[1]) // id
			resp = append(resp, 0x81, 0x80)     // response, recursion desired and available, no error
			resp = binary.BigEndian.AppendUint16(resp, 1)
			ancount := uint16(0)
			if qtype == 1 {
				ancount = 1
			}
			resp = binary.BigEndian.AppendUint16(resp, ancount)
			resp = append(resp, 0, 0, 0, 0)
			resp = append(resp, question...)
			if ancount == 1 {
				resp = append(resp, 0xc0, 12) // name: pointer to the question
				resp = binary.BigEndian.AppendUint16(resp, 1)
				resp = binary.BigEndian.AppendUint16(resp, 1)
				resp = binary.BigEndian.AppendUint32(resp, 60)
				resp = binary.BigEndian.AppendUint16(resp, 4)
				resp = append(resp, answer.To4()...)
			}
			pc.WriteTo(resp, from)
		}
	}()
	addr := pc.LocalAddr().String()
	return &net.Resolver{PreferGo: true, Dial: func(ctx context.Context, _, _ string) (net.Conn, error) {
		var d net.Dialer
		return d.DialContext(ctx, "udp", addr)
	}}
}

// The reviewer's second probe: a *.test or *.localhost name passes
// checkTarget by spelling, but a resolver answer can point it at another
// machine. The connect-time check sees the resolved address and refuses it.
func TestLocalLookingNameResolvingElsewhereIsRefused(t *testing.T) {
	for _, name := range []string{"probe.test", "probe.localhost"} {
		if err := checkTarget("http://" + name + ":9"); err != nil {
			t.Fatalf("%s should pass the spelling check: %v", name, err)
		}
	}
	dialResolver = fakeDNS(t, net.ParseIP("192.0.2.1"))
	defer func() { dialResolver = nil }()
	for _, name := range []string{"probe.test", "probe.localhost"} {
		cs, bases := clients(map[string]string{"x": "http://" + name + ":9"}, 2*time.Second)
		start := time.Now()
		_, err := cs["x"].Get(bases["x"] + "/")
		if err == nil || !strings.Contains(err.Error(), "not a loopback address") {
			t.Errorf("%s: want a connect-time refusal, got %v", name, err)
		}
		if time.Since(start) > time.Second {
			t.Errorf("%s: refusal took %v", name, time.Since(start))
		}
	}
}

func TestLocalLookingNameResolvingToLoopbackWorks(t *testing.T) {
	var hits atomic.Int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { hits.Add(1) }))
	defer srv.Close()
	_, port, _ := net.SplitHostPort(srv.Listener.Addr().String())
	dialResolver = fakeDNS(t, net.ParseIP("127.0.0.1"))
	defer func() { dialResolver = nil }()
	cs, bases := clients(map[string]string{"x": "http://probe.test:" + port}, 2*time.Second)
	resp, err := cs["x"].Get(bases["x"] + "/")
	if err != nil {
		t.Fatalf("loopback answer refused: %v", err)
	}
	resp.Body.Close()
	if hits.Load() != 1 {
		t.Errorf("server got %d requests, want 1", hits.Load())
	}
}

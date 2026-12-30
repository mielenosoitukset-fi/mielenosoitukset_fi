package main

import (
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
)

func TestListenLoopbackReplacesOnlyAStaleSocket(t *testing.T) {
	// macOS caps socket paths at 104 bytes, so t.TempDir() is too long here.
	dir, err := os.MkdirTemp("/tmp", "lg")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)

	// A stale socket: Go unlinks a socket on Close unless told otherwise.
	staleSocket := func(name string) string {
		path := filepath.Join(dir, name)
		ln, err := net.Listen("unix", path)
		if err != nil {
			t.Fatal(err)
		}
		ln.(*net.UnixListener).SetUnlinkOnClose(false)
		ln.Close()
		return path
	}

	file := filepath.Join(dir, "file.sock")
	if err := os.WriteFile(file, []byte("keep"), 0o600); err != nil {
		t.Fatal(err)
	}
	sub := filepath.Join(dir, "dir.sock")
	if err := os.Mkdir(sub, 0o700); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "link.sock")
	if err := os.Symlink(staleSocket("target.sock"), link); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{file, sub, link} {
		if ln, err := listenLoopback("unix:" + path); err == nil {
			ln.Close()
			t.Fatalf("listenLoopback replaced %s, which is not a socket", filepath.Base(path))
		}
		if _, err := os.Lstat(path); err != nil {
			t.Fatalf("%s was removed: %v", filepath.Base(path), err)
		}
	}
	if b, err := os.ReadFile(file); err != nil || string(b) != "keep" {
		t.Fatalf("the regular file changed: %q, %v", b, err)
	}

	for _, path := range []string{staleSocket("stale.sock"), filepath.Join(dir, "new.sock")} {
		ln, err := listenLoopback("unix:" + path)
		if err != nil {
			t.Fatalf("listenLoopback(%s): %v", filepath.Base(path), err)
		}
		ln.Close()
	}
}

func TestCheckUpstreamAllowsOnlyThisMachine(t *testing.T) {
	for _, ok := range []string{"tcp:127.0.0.1:27017", "127.0.0.1:1", "tcp:[::1]:6379", "tcp:localhost:5000", "unix:/tmp/x.sock"} {
		if err := checkUpstream(ok); err != nil {
			t.Errorf("checkUpstream(%q) refused: %v", ok, err)
		}
	}
	for _, bad := range []string{
		"tcp:10.0.0.5:27017", "tcp:192.0.2.1:80", "tcp:8.8.8.8:53", "tcp:0.0.0.0:80", "tcp:db.example.org:27017",
		"tcp:mielenosoitukset.fi:443", "tcp:localhost.evil.com:80", "tcp:127.0.0.1", "unix:", "",
	} {
		if err := checkUpstream(bad); err == nil {
			t.Errorf("checkUpstream(%q) allowed", bad)
		}
	}
}

func TestControlEndpointNeedsPostAndToken(t *testing.T) {
	s := &faultState{conns: map[net.Conn]struct{}{}, token: "0123456789abcdef-token"}
	do := func(method, target, token string) int {
		r := httptest.NewRequest(method, target, nil)
		if token != "" {
			r.Header.Set("X-Fault-Token", token)
		}
		w := httptest.NewRecorder()
		s.ServeHTTP(w, r)
		return w.Code
	}
	if code := do(http.MethodGet, "/fault", ""); code != http.StatusOK {
		t.Fatalf("status read: %d", code)
	}
	// A cross-site page can send a GET or a token-less POST; neither may change anything.
	if code := do(http.MethodGet, "/fault?down=1", ""); code != http.StatusMethodNotAllowed {
		t.Fatalf("GET with a change: %d", code)
	}
	if code := do(http.MethodPost, "/fault?down=1&delay_ms=500", ""); code != http.StatusForbidden {
		t.Fatalf("POST without token: %d", code)
	}
	if code := do(http.MethodPost, "/fault?down=1", "wrong-token-wrong-token"); code != http.StatusForbidden {
		t.Fatalf("POST with a wrong token: %d", code)
	}
	if s.down.Load() || s.delayMS.Load() != 0 {
		t.Fatalf("state changed without the token: down=%v delay=%d", s.down.Load(), s.delayMS.Load())
	}
	if code := do(http.MethodPost, "/fault?down=1&delay_ms=500", s.token); code != http.StatusOK {
		t.Fatalf("POST with the token: %d", code)
	}
	if !s.down.Load() || s.delayMS.Load() != 500 {
		t.Fatalf("state not changed with the token: down=%v delay=%d", s.down.Load(), s.delayMS.Load())
	}
	empty := &faultState{conns: map[net.Conn]struct{}{}}
	r := httptest.NewRequest(http.MethodPost, "/fault?down=1", nil)
	w := httptest.NewRecorder()
	empty.ServeHTTP(w, r)
	if w.Code != http.StatusForbidden || empty.down.Load() {
		t.Fatalf("a proxy without a token accepted a change: %d", w.Code)
	}
}

func TestStoreMaxKeepsTheLargestUnderConcurrency(t *testing.T) {
	var m atomic.Int64
	var wg sync.WaitGroup
	for g := 0; g < 8; g++ {
		wg.Add(1)
		go func(g int) {
			defer wg.Done()
			for i := int64(0); i < 10000; i++ {
				storeMax(&m, i*8+int64(g))
			}
		}(g)
	}
	wg.Wait()
	if got := m.Load(); got != 9999*8+7 {
		t.Fatalf("max = %d, want %d", got, 9999*8+7)
	}
	storeMax(&m, 3)
	if m.Load() != 9999*8+7 {
		t.Fatal("storeMax lowered the value")
	}
}

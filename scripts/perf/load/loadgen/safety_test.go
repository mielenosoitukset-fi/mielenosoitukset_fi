package main

import (
	"bytes"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// Documentation addresses (RFC 5737, RFC 3849): never routed, so a mutant
// without the connect-time check fails these tests instead of reaching a host.
const offMachine = "192.0.2.1:9"

func TestTemplatePathsMustStartWithSlash(t *testing.T) {
	for _, path := range []string{"@" + offMachine + "/", "{detail}", "", "demonstrations"} {
		mixes := map[string][]Template{"m": {{Name: "t", Path: path}}}
		if err := checkTemplates(mixes); err == nil {
			t.Errorf("path %q was accepted", path)
		}
	}
	ok := map[string][]Template{"m": {{Name: "a", Path: "/"}, {Name: "b", Path: "/demonstration/{detail}"}}}
	if err := checkTemplates(ok); err != nil {
		t.Errorf("valid paths refused: %v", err)
	}
}

// run itself must refuse such a config before it sends anything.
func TestRunRefusesTemplatePathWithoutSlash(t *testing.T) {
	var hits atomic.Int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { hits.Add(1) }))
	defer srv.Close()
	cfg := `{"seed": 1, "upstreams": {"x": "` + srv.URL + `"},
	 "mixes": {"m": [{"name": "t", "class": "essential", "upstream": "x", "path": "@` + srv.Listener.Addr().String() + `/", "weight": 1}]},
	 "scenarios": {"s": {"streams": [{"name": "s", "mix": "m", "clients": 1, "stages": [{"duration_s": 1, "from": 50, "to": 50}]}]}}}`
	path := filepath.Join(t.TempDir(), "c.json")
	if err := os.WriteFile(path, []byte(cfg), 0o600); err != nil {
		t.Fatal(err)
	}
	err := run([]string{"-config", path, "-scenario", "s"})
	if err == nil || !strings.Contains(err.Error(), "must start with") {
		t.Errorf("want the template path refused, got %v", err)
	}
	if got := hits.Load(); got != 0 {
		t.Errorf("%d requests were sent", got)
	}
}

func TestLoopbackControlRefusesEveryOtherAddress(t *testing.T) {
	for _, addr := range []string{offMachine, "198.51.100.7:80", "203.0.113.9:443", "[2001:db8::1]:80", "0.0.0.0:80", "[::]:80", "[fe80::1%lo0]:80"} {
		if err := loopbackControl("tcp4", addr, nil); err == nil {
			t.Errorf("%s was allowed", addr)
		}
	}
	for _, addr := range []string{"127.0.0.1:80", "127.0.0.2:8080", "[::1]:80"} {
		if err := loopbackControl("tcp", addr, nil); err != nil {
			t.Errorf("%s refused: %v", addr, err)
		}
	}
	if err := loopbackControl("unix", "/tmp/x.sock", nil); err != nil {
		t.Errorf("unix socket refused: %v", err)
	}
}

// The reviewer's probe: a path starting with "@" turned the checked base into
// userinfo and the request went to the address after it. The template rule
// refuses such a path; the connect-time check refuses the address even if a
// URL like that is built some other way.
func TestClientRefusesOffMachineAddressAtConnect(t *testing.T) {
	var hits atomic.Int64
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { hits.Add(1) }))
	defer srv.Close()
	cs, bases := clients(map[string]string{"x": srv.URL}, 2*time.Second)

	resp, err := cs["x"].Get(bases["x"] + "/ok")
	if err != nil {
		t.Fatalf("loopback request failed: %v", err)
	}
	resp.Body.Close()

	for _, url := range []string{bases["x"] + "@" + offMachine + "/", "http://" + offMachine + "/"} {
		start := time.Now()
		_, err := cs["x"].Get(url)
		if err == nil || !strings.Contains(err.Error(), "not a loopback address") {
			t.Errorf("%s: want a connect-time refusal, got %v", url, err)
		}
		if time.Since(start) > time.Second {
			t.Errorf("%s: refusal took %v; it must come before any connect attempt", url, time.Since(start))
		}
	}
	if got := hits.Load(); got != 1 {
		t.Errorf("checked listener got %d requests, want 1 (the loopback one)", got)
	}
}

// The fault proxy's own forwarding path must use the checked dialer too.
func TestProxyServeRefusesOffMachineUpstream(t *testing.T) {
	var buf bytes.Buffer
	log.SetOutput(&buf)
	defer log.SetOutput(os.Stderr)
	client, other := net.Pipe()
	defer other.Close()
	s := &faultState{conns: map[net.Conn]struct{}{}}
	done := make(chan struct{})
	go func() { s.serve(client, "tcp", offMachine); close(done) }()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Fatal("serve did not return")
	}
	if !strings.Contains(buf.String(), "not a loopback address") {
		t.Errorf("serve did not refuse the off-machine upstream; log: %q", buf.String())
	}
}

func TestProxyDialerRefusesOffMachineUpstream(t *testing.T) {
	if _, err := localDialer(time.Second).Dial("tcp", offMachine); err == nil || !strings.Contains(err.Error(), "not a loopback address") {
		t.Fatalf("want a refusal, got %v", err)
	}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	c, err := localDialer(time.Second).Dial("tcp", ln.Addr().String())
	if err != nil {
		t.Fatalf("loopback dial refused: %v", err)
	}
	c.Close()
	dir, err := os.MkdirTemp("/tmp", "lg") // short: macOS caps socket paths at 104 bytes
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	sock := filepath.Join(dir, "s.sock")
	uln, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	defer uln.Close()
	uc, err := localDialer(time.Second).Dial("unix", sock)
	if err != nil {
		t.Fatalf("unix dial refused: %v", err)
	}
	uc.Close()
}

func TestResultFileIsReadableByItsOwnerOnly(t *testing.T) {
	path := filepath.Join(t.TempDir(), "busy.loadgen.json")
	if err := writeResultFile(path, []byte("{}\n")); err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if mode := info.Mode().Perm(); mode != 0o600 {
		t.Fatalf("result file mode = %o, want 600", mode)
	}
}

func TestResultFileReplacesAWiderExistingFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "busy.loadgen.json")
	if err := os.WriteFile(path, []byte("old\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, 0o640); err != nil {
		t.Fatal(err)
	}
	if err := writeResultFile(path, []byte("new\n")); err != nil {
		t.Fatal(err)
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if mode := info.Mode().Perm(); mode != 0o600 {
		t.Fatalf("result file mode = %o, want 600", mode)
	}
	if got, _ := os.ReadFile(path); string(got) != "new\n" {
		t.Fatalf("result = %q", got)
	}
}

// A second name or a link at the result's name must not make the write change
// another file: the name is replaced and the other file stays as it was.
func TestResultFileIsNeverWrittenThroughAnotherName(t *testing.T) {
	for _, kind := range []string{"hard link", "symbolic link"} {
		t.Run(kind, func(t *testing.T) {
			dir := t.TempDir()
			victim := filepath.Join(dir, "victim")
			if err := os.WriteFile(victim, []byte("keep\n"), 0o600); err != nil {
				t.Fatal(err)
			}
			path := filepath.Join(dir, "busy.loadgen.json")
			var err error
			if kind == "hard link" {
				err = os.Link(victim, path)
			} else {
				err = os.Symlink(victim, path)
			}
			if err != nil {
				t.Fatal(err)
			}
			if err := writeResultFile(path, []byte("result\n")); err != nil {
				t.Fatal(err)
			}
			if got, _ := os.ReadFile(victim); string(got) != "keep\n" {
				t.Fatalf("the file behind the other name changed: %q", got)
			}
			if got, _ := os.ReadFile(path); string(got) != "result\n" {
				t.Fatalf("result = %q", got)
			}
			info, err := os.Lstat(path)
			if err != nil || !info.Mode().IsRegular() {
				t.Fatalf("result name is not a regular file: %v %v", info, err)
			}
		})
	}
}

func TestResultFileLeavesNoTemporaryFileBehind(t *testing.T) {
	dir := t.TempDir()
	if err := writeResultFile(filepath.Join(dir, "busy.loadgen.json"), []byte("{}\n")); err != nil {
		t.Fatal(err)
	}
	// A directory at the result's name makes the rename fail; nothing is left either.
	taken := filepath.Join(dir, "taken")
	if err := os.Mkdir(taken, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := writeResultFile(taken, []byte("{}\n")); err == nil {
		t.Fatal("writing over a directory succeeded")
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if entry.Name() != "busy.loadgen.json" && entry.Name() != "taken" {
			t.Fatalf("left behind: %s", entry.Name())
		}
	}
}

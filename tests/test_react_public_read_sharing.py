"""VELOCITY ssr-ttfb: the React host shares and keeps short-lived public reads.

Runs the built React host (`npm run app:build`) against a stub of the public API;
no MongoDB or Flask is involved. Only the home batch and a city's coverage band
are checked here; listing pages already have their own single-flight.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER_BUILD = ROOT / "frontend" / "dist" / "server" / "render.js"
CLIENT_MANIFEST = ROOT / "frontend" / "dist" / "client" / ".vite" / "manifest.json"

pytestmark = pytest.mark.skipif(
    not SERVER_BUILD.exists() or not CLIENT_MANIFEST.exists() or not shutil.which("node"),
    reason="Run `npm run app:build` with Node available to test the React host.",
)

STATE = {"hits": {}, "admin_status": 200, "no_store": False, "delay": 0.0}
LOCK = threading.Lock()


def _count(name):
    with LOCK:
        STATE["hits"][name] = STATE["hits"].get(name, 0) + 1


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, extra=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/home":
            _count("home")
            time.sleep(STATE["delay"])
            self._send(200, {"events": [], "recommended": False})
        elif path.endswith("/admin-status"):
            _count("admin-status")
            time.sleep(STATE["delay"])
            extra = {"Cache-Control": "no-store"} if STATE["no_store"] else {}
            self._send(STATE["admin_status"], {"status": "team"}, extra)
        elif path == "/api/demonstrations":
            self._send(200, {"page": 1, "per_page": 12, "total": 0, "total_pages": 1,
                             "result_start": 0, "result_end": 0, "results": []})
        elif path == "/session":
            self._send(200, {"authenticated": False, "locale": "fi", "locales": [{"code": "fi", "name": "Suomi"}]})
        elif path == "/api/public-status":
            self._send(200, {"available": True})
        else:
            self._send(404, {})


@pytest.fixture
def host():
    STATE.update(hits={}, admin_status=200, no_store=False, delay=0.0)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{server.server_address[1]}"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {**os.environ, "APP_PORT": str(port), "PUBLIC_API_BASE": f"{api}/api", "SESSION_URL": f"{api}/session",
           "STATIC_DIR": str(ROOT / "mielenosoitukset_fi" / "static")}
    process = subprocess.Popen(["node", "frontend/server.mjs"], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"{base}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            pytest.fail("React host did not start")
        _clear(base)
        STATE["hits"] = {}
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)
        server.shutdown()


def _get(base, path):
    with urllib.request.urlopen(f"{base}{path}", timeout=5) as response:
        response.read()
        return response.status


def _clear(base):
    request = urllib.request.Request(f"{base}/internal/cache/clear", method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


def _hits(name):
    return STATE["hits"].get(name, 0)


def test_concurrent_home_visitors_share_one_batch_read(host):
    STATE["delay"] = 0.3
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: _get(host, "/"), range(8))) == [200] * 8
    assert _hits("home") == 1


def test_concurrent_city_visitors_share_one_coverage_read(host):
    STATE["delay"] = 0.3
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: _get(host, "/city/helsinki"), range(8))) == [200] * 8
    assert _hits("admin-status") == 1


def test_coverage_band_is_kept_until_the_api_clears_caches(host):
    _get(host, "/city/helsinki")
    _get(host, "/city/helsinki")
    assert _hits("admin-status") == 1
    assert _clear(host)["cleared"] >= 1
    _get(host, "/city/helsinki")
    assert _hits("admin-status") == 2


def test_a_failed_coverage_read_is_not_kept(host):
    STATE["admin_status"] = 500
    assert _get(host, "/city/helsinki") == 200
    STATE["admin_status"] = 200
    _get(host, "/city/helsinki")
    _get(host, "/city/helsinki")
    assert _hits("admin-status") == 2


def test_a_no_store_coverage_answer_is_used_once_not_kept(host):
    STATE["no_store"] = True
    _get(host, "/city/helsinki")
    _get(host, "/city/helsinki")
    assert _hits("admin-status") == 2


def test_a_read_started_before_a_cache_clear_is_neither_joined_nor_kept(host):
    # A change (for example a cancellation) clears the caches while a home read is
    # still running. A visitor arriving after the clear must start a fresh read,
    # and the older answer must not be stored for later visitors.
    STATE["delay"] = 0.6
    with ThreadPoolExecutor(2) as pool:
        early = pool.submit(_get, host, "/")
        time.sleep(0.2)
        _clear(host)
        late = pool.submit(_get, host, "/")
        assert early.result() == 200 and late.result() == 200
    assert _hits("home") == 2
    STATE["delay"] = 0.0
    _get(host, "/")
    # The read that began after the clear is kept; the earlier one was not stored
    # over it, so a third visitor is served from the cache.
    assert _hits("home") == 2

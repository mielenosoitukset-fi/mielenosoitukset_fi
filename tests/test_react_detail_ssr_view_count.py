"""A server-rendered detail page counts its view once and keeps its description.

Runs the built React host (`npm run app:build`) against a stub of the public Go
API; no MongoDB or Flask is involved. The page hydrates the server's event and
then refreshes it in the background. That refresh must not send a second view
beacon, whether or not the event changed in between.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

WITH_HTML = "66fa58601102367d5d5287a1"
CHANGED = "66fa58601102367d5d5287a2"
OLD_PAYLOAD = "66fa58601102367d5d5287a3"
READS: dict[str, int] = {}


def _event(identifier: str, read: int) -> dict:
    event = {
        "_id": identifier, "title": "Testimielenosoitus", "slug": identifier, "running_number": None,
        "date": "2099-06-01", "start_time": "14:00", "end_time": "15:00", "cancelled": False,
        "city": "Helsinki", "address": "Mannerheimintie 1", "preview_image": None, "parent": None,
        "description": "<p>Selaimen <strong>kuvaus</strong> tässä</p>", "description_html": "<p>Palvelimen kuvaus</p>",
        "tags": ["rauha"], "likes": 0,
        "organizers": [{"name": "Rauhanliike", "email": None, "logo": None, "is_private": False,
                        "website": None, "organization_id": None}],
    }
    if identifier == CHANGED and read > 1:
        # Changed between the server's read and the browser's refresh.
        event["likes"] = 5
        event["cancelled"] = True
    if identifier == OLD_PAYLOAD:
        # An API response from before description_html existed.
        del event["description_html"]
    return event


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/demonstrations/") and path.endswith("/related"):
            body = {"related": []}
        elif path.startswith("/api/demonstrations/"):
            identifier = path.rsplit("/", 1)[-1]
            READS[identifier] = READS.get(identifier, 0) + 1
            body = _event(identifier, READS[identifier])
        elif path == "/session":
            body = {"authenticated": False, "locale": "fi", "locales": [{"code": "fi", "name": "Suomi"}]}
        elif path == "/api/public-status":
            body = {"available": True}
        else:
            body = {}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def detail_host():
    READS.clear()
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
                with urllib.request.urlopen(f"{base}/", timeout=1) as response:
                    if response.status == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            pytest.fail("React host did not start")
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)
        server.shutdown()


# Count view beacons in the page; the fetch fallback is counted from the network.
COUNT_BEACONS = """
window.__viewBeacons = 0;
navigator.sendBeacon = (url) => { if (String(url).includes('track_view')) window.__viewBeacons++; return true; };
"""


def _views_after_refresh(page, base, identifier):
    posts = []
    page.on("request", lambda request: posts.append(request.url)
            if request.method == "POST" and "track_view" in request.url else None)
    page.add_init_script(COUNT_BEACONS)
    page.goto(f"{base}/demonstration/{identifier}")
    # The server read the event once; wait for the browser's background refresh.
    deadline = time.time() + 10
    while READS.get(identifier, 0) < 2 and time.time() < deadline:
        page.wait_for_timeout(100)
    assert READS.get(identifier, 0) >= 2, "The page refreshes the server's event in the background"
    page.wait_for_timeout(1000)
    return page.evaluate("window.__viewBeacons") + len(posts)


@pytest.mark.parametrize("identifier", [WITH_HTML, CHANGED, OLD_PAYLOAD])
def test_a_server_rendered_view_is_counted_once(detail_host, browser_page, identifier):
    assert _views_after_refresh(browser_page, detail_host, identifier) == 1


def test_a_refresh_with_a_new_status_still_counts_once_and_shows_it(detail_host, browser_page):
    assert _views_after_refresh(browser_page, detail_host, CHANGED) == 1
    browser_page.wait_for_selector(".detail-cancelled")


def test_an_older_payload_keeps_the_description_after_hydration(detail_host, browser_page):
    with urllib.request.urlopen(f"{detail_host}/demonstration/{OLD_PAYLOAD}", timeout=5) as response:
        assert '<div class="detail-prose"></div>' in response.read().decode()
    READS.clear()
    _views_after_refresh(browser_page, detail_host, OLD_PAYLOAD)
    # The API's description is HTML; without description_html the browser sanitizes it.
    assert browser_page.inner_text(".detail-prose").strip() == "Selaimen kuvaus tässä"
    assert browser_page.locator(".detail-prose strong").inner_text() == "kuvaus"

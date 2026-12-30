"""Card pictures with smaller copies (cover_variants) in the React listing.

Runs the built React host (`npm run app:build`) against a stub of the public Go
API; no MongoDB or Flask is involved.
"""
from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time
from urllib.parse import urlparse
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER_BUILD = ROOT / "frontend" / "dist" / "server" / "render.js"
CLIENT_MANIFEST = ROOT / "frontend" / "dist" / "client" / ".vite" / "manifest.json"

pytestmark = pytest.mark.skipif(
    not SERVER_BUILD.exists() or not CLIENT_MANIFEST.exists() or not shutil.which("node"),
    reason="Run `npm run app:build` with Node available to test the React host.",
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")
CDN = "https://cdn.test"
ORIGINAL = f"{CDN}/DEM/demo_pics-7.jpg"
VARIANTS = {
    "width": 4080, "height": 1718,
    "webp": [{"url": f"{CDN}/DEM/v1/demo_pics-7/w{w}.webp", "w": w} for w in (400, 800, 1200, 1600)],
    "jpeg": {"url": f"{CDN}/DEM/v1/demo_pics-7/w800.jpg", "w": 800},
}


def _event(index, **extra):
    return {"_id": f"{index:024x}", "title": f"Tapahtuma {index}", "date": "2099-01-01", "start_time": "12:00",
            "city": "Helsinki", "tags": [], "detail_url": f"/demonstration/{index:024x}", **extra}


ROWS = [
    _event(1, cover_image=ORIGINAL, cover_variants=VARIANTS),
    _event(2, cover_image=f"{CDN}/DEM/demo_pics-8.jpg"),
    # An unusable payload is ignored. Whether copies belong to the picture is checked in Go (card_variants.go).
    _event(3, cover_image=f"{CDN}/DEM/demo_pics-9.jpg", cover_variants={**VARIANTS, "webp": "broken"}),
]


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/demonstrations":
            body = {"page": 1, "per_page": 3, "total": 3, "total_pages": 1, "results": ROWS,
                    "result_start": 1, "result_end": 3}
        elif url.path == "/session":
            body = {"authenticated": False, "locale": "fi", "locales": [{"code": "fi", "name": "Suomi"}]}
        elif url.path == "/api/public-status":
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
def listing_host():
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


def _card_images(html):
    start = html.index('id="demos-grid"')
    return [chunk.split("</div>", 1)[0] for chunk in html[start:].split('<div class="demo-card-image">')[1:]]


def test_server_renders_card_copies_up_to_800_px_with_the_original_size(listing_host):
    with urllib.request.urlopen(f"{listing_host}/demonstrations?per_page=3", timeout=5) as response:
        html = response.read().decode()
    first, second, third = _card_images(html)
    assert '<picture style="display:contents"><source type="image/webp"' in first
    assert (f'srcSet="{CDN}/DEM/v1/demo_pics-7/w400.webp 400w, {CDN}/DEM/v1/demo_pics-7/w800.webp 800w"'
            in first)
    assert "w1200" not in first and "w1600" not in first
    assert 'sizes="(min-width: 1200px) 370px' in first
    assert f'src="{CDN}/DEM/v1/demo_pics-7/w800.jpg"' in first
    assert 'width="4080"' in first and 'height="1718"' in first
    # The first card keeps its priority on the copy.
    assert 'loading="eager"' in first and 'fetchPriority="high"' in first
    for plain, url in ((second, f"{CDN}/DEM/demo_pics-8.jpg"), (third, f"{CDN}/DEM/demo_pics-9.jpg")):
        assert "<picture" not in plain and f'src="{url}"' in plain


def test_a_failed_copy_falls_back_to_the_original_picture(listing_host, browser_page):
    requested = []

    def cdn(route):
        requested.append(route.request.url)
        if "/DEM/v1/" in route.request.url:
            route.fulfill(status=404, body="")
        else:
            route.fulfill(status=200, body=PNG, content_type="image/png")

    browser_page.route(f"{CDN}/**", cdn)
    browser_page.goto(f"{listing_host}/demonstrations?per_page=3")
    browser_page.wait_for_function(
        "() => { const img = document.querySelector('.demo-card-image img');"
        " return img && img.complete && img.naturalWidth > 0; }")
    first = browser_page.eval_on_selector(".demo-card-image img", "img => [img.currentSrc, img.closest('picture') === null]")
    assert first == [ORIGINAL, True]
    copies = [url for url in requested if "/DEM/v1/demo_pics-7/" in url]
    assert copies

    # A search renders the cards again; the card must not ask for the copy that already failed.
    with browser_page.expect_response(lambda response: "/api/demonstrations" in response.url and "search=" in response.url):
        browser_page.locator("#demo-search").fill("uusi")
        browser_page.locator("#demo-search").press("Enter")
    browser_page.wait_for_function(
        "() => { const img = document.querySelector('.demo-card-image img');"
        " return img && img.complete && img.naturalWidth > 0; }")
    again = browser_page.eval_on_selector(".demo-card-image img", "img => [img.currentSrc, img.closest('picture') === null]")
    assert again == [ORIGINAL, True]
    assert [url for url in requested if "/DEM/v1/demo_pics-7/" in url] == copies

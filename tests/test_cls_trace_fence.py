"""The CLS lab tool stays off production.

`scripts/perf/cls_trace.py` runs against loopback hosts only and keeps every
mielenosoitukset.fi host out of the lab browser. These cases need no browser.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "perf" / "cls_trace.py"

pytest.importorskip("playwright")
_spec = importlib.util.spec_from_file_location("cls_trace", TOOL)
cls_trace = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cls_trace)


@pytest.mark.parametrize("url, expected", [
    ("https://mielenosoitukset.fi/", True),
    ("https://MIELENOSOITUKSET.FI/", True),
    ("https://mielenosoitukset.fi./", True),
    ("https://cdn2.mielenosoitukset.fi.:443/vendor/x.css", True),
    ("http://www.mielenosoitukset.fi:8080/", True),
    ("https://user:secret@api.mielenosoitukset.fi/api", True),
    ("//cdn2.mielenosoitukset.fi/a.css", True),
    ("wss://api.mielenosoitukset.fi/socket", True),
    ("https://evilmielenosoitukset.fi/", False),
    ("https://mielenosoitukset.fi.example.com/", False),
    ("http://127.0.0.1:8091/", False),
])
def test_production_hosts_are_recognised(url, expected):
    assert cls_trace.is_production(url) is expected


@pytest.mark.parametrize("url, expected", [
    ("http://127.0.0.1:8091", True),
    ("http://127.1.2.3:80/", True),
    ("http://localhost:8091", True),
    ("http://LOCALHOST.:8091/", True),
    ("http://[::1]:8091/", True),
    ("https://127.0.0.1:8443", True),
    ("https://mielenosoitukset.fi", False),
    ("http://mielenosoitukset.fi.", False),
    ("http://localhost.mielenosoitukset.fi/", False),
    ("http://10.0.0.5:8091", False),
    ("http://192.168.1.10/", False),
    ("http://0.0.0.0:8091", False),
    ("http://user@127.0.0.1@mielenosoitukset.fi/", False),
    ("//127.0.0.1:8091", False),
    ("ftp://127.0.0.1/", False),
    ("127.0.0.1:8091", False),
])
def test_only_loopback_bases_are_allowed(url, expected):
    assert cls_trace.is_loopback(url) is expected


def test_the_lab_browser_cannot_resolve_production_names():
    assert cls_trace.RESOLVER_FENCE == (
        "--host-resolver-rules=MAP *.mielenosoitukset.fi ~NOTFOUND, MAP mielenosoitukset.fi ~NOTFOUND, "
        "MAP *.mielenosoitukset.fi. ~NOTFOUND, MAP mielenosoitukset.fi. ~NOTFOUND")


class _Stop(Exception):
    """Ends the fake run once the first context is created."""


def test_main_launches_the_fence_and_blocks_service_workers(monkeypatch, tmp_path):
    calls = {}

    class Page:
        def evaluate(self, _script):
            return "Mozilla/5.0 HeadlessChrome/0"

        def close(self):
            pass

    class Browser:
        def new_page(self):
            return Page()

        def new_context(self, **options):
            calls["context"] = options
            raise _Stop

    class Chromium:
        def launch(self, **options):
            calls["launch"] = options
            return Browser()

    class Playwright:
        chromium = Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(cls_trace, "sync_playwright", Playwright)
    monkeypatch.setattr(sys, "argv", ["cls_trace.py", "--base", "http://127.0.0.1:1", "--routes", "/",
                                      "--profiles", "mobile", "--runs", "1", "--output", str(tmp_path / "out.json")])
    with pytest.raises(_Stop):
        cls_trace.main()
    assert cls_trace.RESOLVER_FENCE in calls["launch"]["args"]
    assert calls["context"]["service_workers"] == "block"
    assert calls["context"]["user_agent"].endswith(" " + cls_trace.UA_MARKER)


def test_fence_serves_bootstrap_and_aborts_production_and_beacons():
    class Request:
        def __init__(self, url):
            self.url = url

    class Route:
        def __init__(self, url):
            self.request, self.outcome = Request(url), None

        def fulfill(self, **response):
            self.outcome = ("fulfill", response)

        def abort(self):
            self.outcome = ("abort", None)

    class Context:
        def route(self, matcher, handler):
            self.matcher, self.handler = matcher, handler

    context = Context()
    fence = cls_trace.install_fence(context)
    served = Route(cls_trace.BOOTSTRAP_URL)
    context.handler(served)
    assert served.outcome[0] == "fulfill"
    assert served.outcome[1]["body"] == cls_trace.VENDOR_BOOTSTRAP.read_bytes()
    assert fence["bootstrap_fulfilled"] == 1
    for url in ("https://api.mielenosoitukset.fi/api/demonstrations",
                "https://cdn2.mielenosoitukset.fi/vendor/bootstrap/5.3.0/bootstrap.bundle.min.js",
                "https://MIELENOSOITUKSET.FI./robots.txt"):
        assert context.matcher(url)
        aborted = Route(url)
        context.handler(aborted)
        assert aborted.outcome == ("abort", None)
    assert len(fence["production_aborted"]) == 3
    beacon = "http://127.0.0.1:8091/api/analytics/vitals"
    assert context.matcher(beacon)
    context.handler(Route(beacon))
    assert len(fence["production_aborted"]) == 3
    assert not context.matcher("http://127.0.0.1:8091/static/css/public-detail.css")


@pytest.mark.parametrize("flag, base", [
    ("--base", "https://mielenosoitukset.fi"),
    ("--base", "http://10.0.0.5:8091"),
    ("--baseline", "https://cdn2.mielenosoitukset.fi."),
])
def test_tool_refuses_before_launching_a_browser(tmp_path, flag, base):
    arguments = ["--base", "http://127.0.0.1:1", "--routes", "/", "--output", str(tmp_path / "out.json")]
    if flag == "--base":
        arguments[1] = base
    else:
        arguments += ["--baseline", base]
    result = subprocess.run([sys.executable, str(TOOL), *arguments], capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "not a loopback host" in result.stderr
    assert not (tmp_path / "out.json").exists()

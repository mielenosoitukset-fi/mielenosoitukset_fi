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
        "--host-resolver-rules=MAP *.mielenosoitukset.fi ~NOTFOUND, MAP mielenosoitukset.fi ~NOTFOUND")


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

"""VELOCITY: the public pages ask the browser to prefetch only anonymous public pages.

The rules must stay prefetch-only (no prerender, which would run scripts for pages the
visitor never opens), must not fetch eagerly, and must list only paths the Cloudflare
public HTML cache rule already treats as public.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
RENDER = (ROOT / "frontend" / "src" / "app" / "render.tsx").read_text()
CACHE_RULE = json.loads((ROOT / "deploy" / "cloudflare" / "public-html-cache-rule.json").read_text())


def _prefetch_paths():
    block = re.search(r"export const PREFETCH_PATHS = \[(.*?)\] as const;", RENDER, re.S)
    assert block, "PREFETCH_PATHS not found in render.tsx"
    return re.findall(r"'([^']+)'", block.group(1))


def _public_paths():
    expression = CACHE_RULE.get("expression") or json.dumps(CACHE_RULE)
    exact = set(re.findall(r'path eq \\?"([^"\\]+)\\?"', expression))
    for group in re.findall(r"path in \{([^}]*)\}", expression):
        exact.update(re.findall(r'\\?"([^"\\]+)\\?"', group))
    prefixes = set(re.findall(r'starts_with\(http\.request\.uri\.path, \\?"([^"\\]+)\\?"\)', expression))
    return exact, prefixes


def test_prefetch_paths_are_all_public_cacheable_pages():
    exact, prefixes = _public_paths()
    assert exact and prefixes
    for path in _prefetch_paths():
        if path.endswith("/*"):
            assert path[:-1] in prefixes, path
        else:
            assert path in exact, path


def test_private_and_state_changing_paths_are_never_prefetched():
    paths = _prefetch_paths()
    for private in ("/admin", "/users", "/auth", "/set_language", "/api", "/logout",
                    "/cancel", "/hallinto", "/kaupunkiadmin", "/cases", "/account"):
        assert not any(path.startswith(private) for path in paths), private


def test_rules_are_prefetch_only_and_moderate():
    rules = re.search(r"export const SPECULATION_RULES = JSON\.stringify\((\{.*?\})\);", RENDER, re.S).group(1)
    assert "prerender" not in rules
    assert "eagerness: 'moderate'" in rules
    assert "immediate" not in rules and "'eager'" not in rules
    assert '<script type="speculationrules">${SPECULATION_RULES}</script>' in RENDER


def test_rendered_page_carries_valid_rules():
    """The built React host puts parseable rules into a real public page."""
    import pytest

    from tests.test_react_public_read_sharing import SERVER_BUILD, CLIENT_MANIFEST

    if not SERVER_BUILD.exists() or not CLIENT_MANIFEST.exists():
        pytest.skip("Run `npm run app:build` to test the React host.")
    import importlib

    sharing = importlib.import_module("tests.test_react_public_read_sharing")
    fixture = sharing.host.__wrapped__()
    base = next(fixture)
    try:
        import urllib.request

        with urllib.request.urlopen(f"{base}/demonstrations", timeout=5) as response:
            html = response.read().decode()
    finally:
        fixture.close()
    found = re.findall(r'<script type="speculationrules">(.*?)</script>', html, re.S)
    assert len(found) == 1
    rules = json.loads(found[0])
    assert list(rules) == ["prefetch"]
    patterns = rules["prefetch"][0]["where"]["and"][0]["href_matches"]
    assert {pattern["pathname"] for pattern in patterns} == set(_prefetch_paths())

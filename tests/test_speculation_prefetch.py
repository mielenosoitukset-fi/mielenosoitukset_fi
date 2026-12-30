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


EVALUATOR = r"""
const rules = JSON.parse(process.argv[1]);
const base = 'https://mielenosoitukset.fi/demonstrations';
const hrefs = JSON.parse(process.argv[2]);
function matches(where, href) {
  if (where.and) return where.and.every(part => matches(part, href));
  if (where.not) return !matches(where.not, href);
  if (where.or) return where.or.some(part => matches(part, href));
  if (where.href_matches) {
    const list = Array.isArray(where.href_matches) ? where.href_matches : [where.href_matches];
    return list.some(init => new URLPattern({ ...init, baseURL: base }).test(new URL(href, base).href));
  }
  if (where.selector_matches) return false;  // plain links in this check carry no such attributes
  throw new Error('unknown predicate ' + JSON.stringify(where));
}
const where = rules.prefetch[0].where;
console.log(JSON.stringify(Object.fromEntries(hrefs.map(href => [href, matches(where, href)]))));
"""


def test_rules_prefetch_only_edge_cacheable_links(tmp_path):
    """Evaluated as the browser does: only links the host marks edge-cacheable are fetched ahead."""
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("Node is needed to evaluate URL patterns.")
    source = re.search(r"export const SPECULATION_RULES = JSON\.stringify\((\{.*?\})\);", RENDER, re.S).group(1)
    paths = json.dumps(_prefetch_paths())
    script = tmp_path / "rules.mjs"
    script.write_text(
        f"const PREFETCH_PATHS = {paths};\n"
        f"process.stdout.write(JSON.stringify({source}));\n"
    )
    rules = subprocess.run(["node", str(script)], capture_output=True, text=True, check=True).stdout
    expected = {
        "/": True,
        "/demonstrations": True,
        "/demonstration/6b23f842588cfd162be421dd": True,
        "/city/helsinki": True,
        "/demonstration/66fa58601102367d5d52887f/children?occurrence=tulitauko-nyt-87": True,
        "/demonstration/66fa58601102367d5d52887f/children": True,
        "/demonstration/66fa58601102367d5d52887f/children?occurrence=a&page=2": False,
        "/demonstration/66fa58601102367d5d52887f/children?page=2": False,
        "/demonstrations?page=2": False,
        "/?utm_source=x": False,
        "/users/auth/login": False,
        "/set_language/en?next=%2F": False,
        "/admin/dashboard": False,
        "/submit": False,
    }
    probe = subprocess.run(["node", "-e", "process.exit(typeof URLPattern === 'function' ? 0 : 3)"])
    if probe.returncode == 3:
        pytest.skip("This Node has no URLPattern (Node 23.8 or newer has it).")
    result = subprocess.run(["node", "-e", EVALUATOR, rules, json.dumps(list(expected))],
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == expected

"""The Cloudflare rule for anonymous public HTML stays safe if it is ever enabled.

See docs/performance/velocity/html-edge-cache.md. The host marks cacheable
responses; this rule must only ever cache what the host marked, never override
the origin, and must bypass every request that could be personal.
"""
import json
import re
from pathlib import Path

RULE = json.loads(Path("deploy/cloudflare/public-html-cache-rule.json").read_text(encoding="utf-8"))
EXPRESSION = RULE["expression"]


def test_rule_ships_disabled_and_only_respects_the_origin():
    assert RULE["enabled"] is False, "activation needs the maintainer's approval"
    params = RULE["action_parameters"]
    assert RULE["action"] == "set_cache_settings" and params["cache"] is True
    # Without the host's Cloudflare-CDN-Cache-Control nothing is cached.
    assert params["edge_ttl"] == {"mode": "bypass_by_default"}
    assert params["browser_ttl"] == {"mode": "respect_origin"}
    assert params["serve_stale"] == {"disable_stale_while_updating": True}
    # The full URL, query included, stays the cache key.
    assert "cache_key" not in params


def test_rule_bypasses_personal_requests():
    assert 'http.host eq "mielenosoitukset.fi"' in EXPRESSION
    assert 'http.request.method eq "GET"' in EXPRESSION, "HEAD must never store an empty body"
    for guard in (
        'not http.cookie contains "session"',
        'not http.cookie contains "remember"',
        'not any(http.request.headers["authorization"][*] ne "")',
        'not any(http.request.headers["dnt"][*] eq "1")',
        'not http.request.uri.query contains "preview"',
    ):
        assert guard in EXPRESSION, guard
    assert " or " not in EXPRESSION.split(" and (", 1)[0], "the guards must all apply"


def test_rule_paths_are_public_pages_only():
    allowlist = EXPRESSION.split(" and (", 1)[1]
    paths = set(re.findall(r'"(/[^"]*)"', allowlist))
    assert paths, "path allowlist missing"
    forbidden = ("/users", "/admin", "/api", "/submit", "/contact", "/kampanja", "/ker", "/auth",
                 "/hallinto", "/status", "/developer", "/vastaa", "/upcoming", "/set_language", "/static")
    for path in paths:
        assert not path.startswith(forbidden), path
    assert {"/", "/demonstrations", "/demonstration/", "/city/", "/tag/", "/calendar/"} <= paths

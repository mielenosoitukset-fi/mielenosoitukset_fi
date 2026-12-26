"""Render signal counters: rules (standard library only) with made-up data.

``python3 tests/test_render_signals.py`` runs the rule tests without the app.
"""

import ast
import importlib.util
import re
import unittest
from datetime import datetime, timezone
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi/utils/render_signals.py"
_spec = importlib.util.spec_from_file_location("render_signals_under_test", _PATH)
rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rules)


def _counts(method="GET", signal="all", kind="home", headers=None, declared_bot=False):
    return rules.should_count(method, signal, kind, headers or {}, declared_bot)


class _Collection:
    def __init__(self):
        self.calls = []

    def update_one(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class RenderSignalRules(unittest.TestCase):
    def test_every_listed_signal_and_kind_counts(self):
        self.assertEqual(rules.SIGNALS, {"all", "script", "noscript", "canary"})
        self.assertEqual(
            rules.KINDS,
            {"home", "listing", "detail", "calendar", "information", "other"},
        )
        for signal in rules.SIGNALS:
            for kind in rules.KINDS:
                self.assertTrue(_counts(signal=signal, kind=kind))

    def test_unknown_signal_or_kind_counts_nothing(self):
        for value in (None, "", "ALL", "all ", "made-up"):
            self.assertFalse(_counts(signal=value), value)
            self.assertFalse(_counts(kind=value), value)

    def test_dnt_counts_nothing(self):
        self.assertFalse(_counts(headers={"DNT": "1"}))
        self.assertTrue(_counts(headers={"DNT": "0"}))

    def test_sec_gpc_counts_nothing(self):
        self.assertFalse(_counts(headers={"Sec-GPC": "1"}))

    def test_cross_site_counts_nothing(self):
        self.assertFalse(_counts(headers={"Sec-Fetch-Site": "cross-site"}))
        for site in ("same-origin", "same-site", "none"):
            self.assertTrue(_counts(headers={"Sec-Fetch-Site": site}), site)

    def test_declared_bot_counts_nothing(self):
        self.assertFalse(_counts(declared_bot=True))

    def test_head_counts_nothing(self):
        self.assertFalse(_counts(method="HEAD"))

    def test_both_switches_are_needed(self):
        on = {"SITE_ANALYTICS_ENABLED": True,
              "SITE_ANALYTICS_RENDER_SIGNALS_ENABLED": True}
        self.assertTrue(rules.signals_enabled(on))
        self.assertFalse(rules.signals_enabled({}))
        self.assertFalse(rules.signals_enabled({"SITE_ANALYTICS_ENABLED": True}))
        for key in on:
            self.assertFalse(rules.signals_enabled({**on, key: False}), key)

    def test_helsinki_date_changes_at_2200_utc_in_winter(self):
        for tz in (timezone.utc, None):
            before = datetime(2026, 12, 26, 21, 59, tzinfo=tz)
            after = datetime(2026, 12, 26, 22, 0, tzinfo=tz)
            self.assertEqual(rules.helsinki_date(before).isoformat(), "2026-12-26")
            self.assertEqual(rules.helsinki_date(after).isoformat(), "2026-12-27")

    def test_stored_fields_and_retention(self):
        collection = _Collection()
        rules.count_signal(collection, "noscript", "detail",
                           datetime(2026, 12, 26, 22, 0, tzinfo=timezone.utc))
        (query, update), options = collection.calls[0]
        self.assertEqual(
            query, {"date": "2026-12-27", "kind": "detail", "signal": "noscript"})
        self.assertEqual(update["$inc"], {"count": 1})
        self.assertEqual(set(update), {"$inc", "$setOnInsert"})
        self.assertEqual(set(update["$setOnInsert"]), {"expires_at"})
        expires = update["$setOnInsert"]["expires_at"]
        self.assertEqual((expires.date() - datetime(2026, 12, 27).date()).days, 400)
        self.assertEqual(options, {"upsert": True})


class RenderSignalRouteSource(unittest.TestCase):
    def test_basic_routes_leaves_the_session_interface_alone(self):
        source = _PATH.parents[1] / "basic_routes.py"
        self.assertNotIn("session_interface", source.read_text(encoding="utf-8"))


class RenderSignalAudit(unittest.TestCase):
    def test_counter_is_not_audited_in_python_go_or_the_document(self):
        root = Path(__file__).resolve().parents[1]
        read = lambda path: (root / path).read_text(encoding="utf-8")

        python = ast.parse(read("mielenosoitukset_fi/utils/audit_trail.py"))
        skipped, = [node.value for node in python.body
                    if isinstance(node, ast.Assign)
                    and [ast.unparse(t) for t in node.targets] == ["SKIPPED_COLLECTIONS"]]
        names = [node.value for node in ast.walk(skipped) if isinstance(node, ast.Constant)]
        self.assertIn("render_signal_daily", names, "Python set")

        go_map = re.search(r"^var auditSkippedCollections = map\[string\]bool\{$(.*?)^\}",
                           read("go-api/audit_trail.go"), re.M | re.S).group(1)
        self.assertRegex(go_map, re.compile(r'^\s*"render_signal_daily":\s*true,', re.M), "Go map")

        section = read("docs/audit-trail.md").split("### Not recorded, on purpose\n")[1].split("\n#")[0]
        items = re.findall(r"^- .*(?:\n  .*)*", section, re.M)
        self.assertIn("`render_signal_daily`", "\n".join(items), "document list")


# The tests below use the project's pytest fixtures (Flask and a database);
# running this file directly does not run them.

_URL = "/api/analytics/render-signal"
_BROWSER = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/124"}


def _switches(app, enabled=True):
    app.config.update(SITE_ANALYTICS_ENABLED=True,
                      SITE_ANALYTICS_RENDER_SIGNALS_ENABLED=enabled)


def _assert_gif(response, cookie_allowed=False):
    assert response.status_code == 200
    assert response.mimetype == "image/gif"
    assert response.data.startswith(b"GIF89a\x01\x00\x01\x00")
    assert response.headers["Cache-Control"] == "no-store"
    if not cookie_allowed:
        assert "Set-Cookie" not in response.headers


def test_route_counts_one_signal_and_nothing_else(client, app, db):
    _switches(app)
    for name in ("render_signal_daily", "site_analytics", "site_analytics_visitors"):
        db[name].delete_many({})
    with client.session_transaction() as session:
        session.permanent = True
        session["marker"] = "made-up"
        # Flask-Login's session protection, run by an app-wide hook, would
        # otherwise add this key itself.
        session["_fresh"] = False
        before = dict(session)
    _assert_gif(client.get(_URL + "?s=all&k=home", headers=_BROWSER),
                cookie_allowed=True)
    rows = list(db.render_signal_daily.find())
    assert len(rows) == 1
    assert set(rows[0]) == {"_id", "date", "kind", "signal", "count", "expires_at"}
    assert rows[0]["count"] == 1
    assert "made-up" not in repr(rows)
    assert db.site_analytics.count_documents({}) == 0
    assert db.site_analytics_visitors.count_documents({}) == 0
    with client.session_transaction() as session:
        assert dict(session) == before


def test_route_sets_no_cookie_without_a_session(client, app, db):
    _switches(app)
    db.render_signal_daily.delete_many({})
    for _ in range(2):
        _assert_gif(client.get(_URL + "?s=all&k=home", headers=_BROWSER))
    assert [row["count"] for row in db.render_signal_daily.find()] == [2]


def test_route_counts_nothing_when_not_eligible(client, app, db):
    db.render_signal_daily.delete_many({})
    _switches(app, enabled=False)
    _assert_gif(client.get(_URL + "?s=all&k=home", headers=_BROWSER))
    _switches(app)
    app.config["SITE_ANALYTICS_ENABLED"] = False
    _assert_gif(client.get(_URL + "?s=all&k=home", headers=_BROWSER))
    _switches(app)
    for query in ("", "?s=made-up&k=home", "?s=all&k=made-up"):
        _assert_gif(client.get(_URL + query, headers=_BROWSER))
    for extra in ({"DNT": "1"}, {"Sec-GPC": "1"},
                  {"Sec-Fetch-Site": "cross-site"}, {"User-Agent": "Googlebot"}):
        _assert_gif(client.get(_URL + "?s=all&k=home", headers={**_BROWSER, **extra}))
    assert db.render_signal_daily.count_documents({}) == 0


def test_migration_is_registered_and_creates_the_indexes(db):
    from mielenosoitukset_fi.utils import migration_runner
    from mielenosoitukset_fi.utils.migrations import migration_011_render_signals

    assert "011_render_signals" in [item["id"] for item in migration_runner.MIGRATIONS]
    migration_011_render_signals.migrate_render_signals(db)
    indexes = db.render_signal_daily.index_information()
    unique = indexes["render_signal_daily_date_kind_signal"]
    assert unique["unique"]
    assert [name for name, _ in unique["key"]] == ["date", "kind", "signal"]
    assert indexes["render_signal_daily_expiry"]["expireAfterSeconds"] == 0


if __name__ == "__main__":
    unittest.main()

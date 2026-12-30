"""Anthropic client config: optional workspace id header (20 Dec 2026)."""

import pytest

from mielenosoitukset_fi.utils import demo_auto_translate as mod
from mielenosoitukset_fi.utils.anthropic_client import build_client


def _reader(**values):
    return lambda name, default=None: values.get(name, default)


def test_workspace_header_sent_when_configured():
    client = build_client(_reader(ANTHROPIC_API_KEY="k", ANTHROPIC_WORKSPACE_ID=" wrkspc_1 "), timeout=5.0)
    assert client.default_headers["anthropic-workspace-id"] == "wrkspc_1"


def test_no_workspace_header_by_default():
    client = build_client(_reader(ANTHROPIC_API_KEY="k"), timeout=5.0)
    assert "anthropic-workspace-id" not in client.default_headers


def _patch_main(monkeypatch, counts):
    monkeypatch.setattr(mod, "is_enabled", lambda: True)
    monkeypatch.setattr(mod, "reset_workspace_failures", lambda db: 0)
    monkeypatch.setattr(mod, "run_once", lambda db: counts)

    class _Mgr:
        @staticmethod
        def get_instance():
            return type("I", (), {"get_db": staticmethod(lambda: object())})()

    monkeypatch.setattr("mielenosoitukset_fi.database_manager.DatabaseManager", _Mgr)


def test_job_raises_when_every_translation_fails(monkeypatch):
    _patch_main(monkeypatch, {"translated": 0, "failed": 3, "skipped": 0, "capped": 0})
    with pytest.raises(RuntimeError):
        mod.main()


def test_precheck_builds_client_through_build_client(monkeypatch):
    from mielenosoitukset_fi.utils import demo_ai_precheck as pre

    seen = {}

    class _Stop(Exception):
        pass

    def fake_build(setting, *, timeout):
        seen["timeout"] = timeout
        raise _Stop

    monkeypatch.setattr("mielenosoitukset_fi.utils.anthropic_client.build_client", fake_build)
    with pytest.raises(_Stop):
        pre.ask_claude({})
    assert seen["timeout"] == 90.0


def test_job_returns_counts_when_some_succeed(monkeypatch):
    _patch_main(monkeypatch, {"translated": 1, "failed": 2})
    assert mod.main()["translated"] == 1


def test_job_returns_counts_when_nothing_failed(monkeypatch):
    _patch_main(monkeypatch, {"translated": 0, "failed": 0})
    assert mod.main()["failed"] == 0


def test_reset_does_nothing_without_workspace_id(monkeypatch):
    monkeypatch.setattr(mod, "_setting", lambda name, default=None: default)

    class _Boom:
        def __getattr__(self, name):
            raise AssertionError("db touched")

    assert mod.reset_workspace_failures(_Boom()) == 0


def test_reset_query_targets_only_workspace_header_errors_not_made_with_current_id(monkeypatch):
    monkeypatch.setattr(mod, "_setting", lambda name, default=None: "wrkspc_1" if name == "ANTHROPIC_WORKSPACE_ID" else default)
    queries = []

    class _Coll:
        def update_many(self, query, update):
            queries.append((query, update))
            return type("R", (), {"modified_count": 0})()

    db = type("DB", (), {"recu_demos": _Coll(), "demonstrations": _Coll()})()
    mod.reset_workspace_failures(db)
    query, update = queries[0]
    assert query["auto_translation.en.status"] == "failed"
    assert query["auto_translation.en.last_error"] == {"$regex": "anthropic-workspace-id"}
    assert query["auto_translation.en.workspace"] == {"$ne": "wrkspc_1"}
    assert update == {"$unset": {"auto_translation.en": ""}}


def test_failure_record_stores_workspace_id(monkeypatch):
    monkeypatch.setattr(mod, "_setting", lambda name, default=None: "wrkspc_1" if name == "ANTHROPIC_WORKSPACE_ID" else default)
    written = {}

    class _Coll:
        def update_one(self, query, update):
            written.update(update["$set"])

    db = type("DB", (), {"demonstrations": _Coll()})()
    mod._record_failure(db, "demonstrations", {"_id": 1}, "en", "boom", None)
    assert written["auto_translation.en"]["workspace"] == "wrkspc_1"
    assert written["auto_translation.en"]["attempts"] == 1

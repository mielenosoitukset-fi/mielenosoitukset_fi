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


def test_job_raises_when_every_translation_fails(monkeypatch):
    monkeypatch.setattr(mod, "is_enabled", lambda: True)
    monkeypatch.setattr(mod, "reset_workspace_failures", lambda db: 0)
    monkeypatch.setattr(mod, "run_once", lambda db: {"translated": 0, "failed": 3, "skipped": 0, "capped": 0})

    class _Mgr:
        @staticmethod
        def get_instance():
            return type("I", (), {"get_db": staticmethod(lambda: object())})()

    monkeypatch.setattr("mielenosoitukset_fi.database_manager.DatabaseManager", _Mgr)
    with pytest.raises(RuntimeError):
        mod.main()

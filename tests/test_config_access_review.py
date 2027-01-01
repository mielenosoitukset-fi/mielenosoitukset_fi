"""ACCESS_REVIEW_* must be read from config.yaml, or the app never enforces the review."""
from pathlib import Path


def test_access_review_keys_loaded_from_config_yaml():
    src = Path(__file__).resolve().parents[1].joinpath("config.py").read_text(encoding="utf-8")
    assert 'cls.ACCESS_REVIEW_ENFORCE = config.get("ACCESS_REVIEW_ENFORCE", False)' in src
    assert 'cls.ACCESS_REVIEW_PROTECTED = config.get("ACCESS_REVIEW_PROTECTED", "")' in src
    assert 'cls.ACCESS_REVIEW_CONTACT_ENABLED = config.get("ACCESS_REVIEW_CONTACT_ENABLED", False)' in src
    assert 'cls.ACCESS_REVIEW_REMINDERS_ENABLED = config.get("ACCESS_REVIEW_REMINDERS_ENABLED", False)' in src
    assert 'cls.ACCESS_REVIEW_REPLY_TO = config.get("ACCESS_REVIEW_REPLY_TO"' in src
    assert 'cls.ACCESS_REVIEW_REPLY_BASE = config.get("ACCESS_REVIEW_REPLY_BASE"' in src


def test_escalation_ot_notices_key_loaded_from_config_yaml():
    src = Path(__file__).resolve().parents[1].joinpath("config.py").read_text(encoding="utf-8")
    assert 'cls.ESCALATION_OT_NOTICES_ENABLED = config.get("ESCALATION_OT_NOTICES_ENABLED", False)' in src


def test_renewal_defaults_scoped_to_approved_site(monkeypatch):
    import config
    root = Path("/var/www/mielenosoitukset_fi")
    path = root / "config.yaml"
    settings = {"SECRET_KEY": "test-key", "OVERRIDE_OLIVIA_USER_ID": "a" * 24}
    assert config._renewal_defaults(settings, path) == settings
    monkeypatch.setattr(config, "__file__", str(root / "config.py"))
    with monkeypatch.context() as marker:
        marker.setattr(Path, "read_text", lambda *a, **k: "unknown")
        assert config._renewal_defaults(settings, path) == settings
    def read_marker(self, **kwargs):
        assert self == root / ".deploy-build-sha"
        return "a" * 40 + "\n"
    monkeypatch.setattr(Path, "read_text", read_marker)
    switches = ("ACCESS_REVIEW_ENFORCE", "ACCESS_REVIEW_CONTACT_ENABLED", "ACCESS_REVIEW_REMINDERS_ENABLED")
    assert all(config._renewal_defaults(settings, path)[k] for k in switches)
    for k in switches:
        assert config._renewal_defaults({**settings, k: False}, path)[k] is False
    assert config._renewal_defaults(settings, "/tmp/config.yaml") == settings
    for extra in ({"SECRET_KEY": "secret_key"}, {"SECRET_KEY": " "}, {"OVERRIDE_OLIVIA_USER_ID": ""},
                  {"ACCESS_REVIEW_REPLY_BASE": "https://example.test"}):
        supplied = {**settings, **extra}
        assert config._renewal_defaults(supplied, path) == supplied


def test_readiness_only_reports_booleans(app, db):
    from scripts.access_review import rollout_status
    with app.app_context():
        before = db.email_queue.count_documents({})
        db.background_jobs.update_one({"_id": "access_review_reminders"}, {"$set": {"enabled": False}}, upsert=True)
        status = rollout_status(app, db)
        assert not status["reminder_job"]
        assert all(type(v) is bool for v in status.values())
        assert db.email_queue.count_documents({}) == before


def test_mixed_case_protection_matches_canonical_account_ids(app, monkeypatch):
    from mielenosoitukset_fi.utils.access_review import protected_ids
    with app.app_context():
        monkeypatch.setitem(app.config, "OVERRIDE_OLIVIA_USER_ID", "Ab" * 12)
        monkeypatch.setitem(app.config, "ACCESS_REVIEW_PROTECTED", ["CD" * 12, "invalid"])
        assert protected_ids() == {"ab" * 12, "cd" * 12}

"""AI precheck of new demonstrations (11 Dec 2026)."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from bson import ObjectId

from mielenosoitukset_fi.utils import demo_ai_precheck as mod

NOW = datetime(2026, 12, 11, 12, 0)


class _Client:
    def __init__(self, payload=None, stop_reason="end_turn", boom=False):
        self.calls = 0
        self.last = None
        self._payload, self._stop, self._boom = payload, stop_reason, boom
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls += 1
        self.last = kwargs
        assert "<listing>" in kwargs["messages"][0]["content"]
        if self._boom:
            raise RuntimeError("api down")
        data = self._payload or {"verdict": "approve", "confidence": "high", "flags": [], "summary_fi": "Rauhallinen ilmastomarssi."}
        usage = SimpleNamespace(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(stop_reason=self._stop, usage=usage, content=[SimpleNamespace(type="text", text=json.dumps(data))])


class _Mail:
    def __init__(self):
        self.queued = []

    def queue_email(self, **kwargs):
        self.queued.append(kwargs)


def _settings(monkeypatch, **over):
    values = {
        "DEMO_AI_PRECHECK_MODE": "auto", "ANTHROPIC_API_KEY": "k", "DEMO_AI_PRECHECK_AUTO_CITIES": ["helsinki"],
        "DEMO_AI_PRECHECK_MONTHLY_CAP_USD": 40, "DEMO_AI_PRECHECK_DAILY_LIMIT": 80, **over,
    }
    monkeypatch.setattr(mod, "_setting", lambda name, default=None: values.get(name, default))


@pytest.fixture(autouse=True)
def _empty_queue(db, seeded_data):
    """Seeded demonstrations would be picked up too: start from an empty queue."""
    for name in ("demonstrations", "cases", "submitters", "moderation_blocks", "ai_precheck_runs", "ai_precheck_usage", "demo_audit_logs"):
        db[name].delete_many({})


def _demo(db, **fields):
    demo_id = ObjectId.from_datetime(NOW - timedelta(hours=1))
    doc = {
        "_id": demo_id, "title": "Ilmastomarssi", "description": "<p>Tule mukaan rauhalliseen ilmastomarssiin Helsingissä.</p>",
        "date": "2026-12-20", "start_time": "14:00", "city": "Helsinki", "address": "Kansalaistori 1",
        "organizers": [{"name": "Ilmastoyhdistys", "website": ""}], "approved": False, "rejected": False, "cancelled": False, **fields,
    }
    db.demonstrations.insert_one(doc)
    case_id = ObjectId()
    db.cases.insert_one({"_id": case_id, "type": "new_demo", "demo_id": demo_id, "meta": {}, "case_history": [], "action_logs": []})
    return doc


def test_disabled_without_key_or_when_off(monkeypatch):
    _settings(monkeypatch, ANTHROPIC_API_KEY="")
    assert mod.is_enabled() is False
    assert mod.main() == {"disabled": 1}
    _settings(monkeypatch, DEMO_AI_PRECHECK_MODE="off")
    assert mod.is_enabled() is False


def test_auto_approves_clear_helsinki_demo_and_marks_it_ai(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    mail, client = _Mail(), _Client()

    counts = mod.run_once(db, now=NOW, email_sender=mail, client=client)

    assert counts == {"auto_approve": 1}
    saved = db.demonstrations.find_one({"_id": demo["_id"]})
    assert saved["approved"] is True
    assert saved["moderation_decision"]["source"] == "ai_precheck"
    assert saved["moderation_decision"]["actor"]["ai"] is True
    case = db.cases.find_one({"demo_id": demo["_id"]})
    note = next(e for e in case["case_history"] if e["mech_action"] == "ai_precheck")
    assert note["user"] == mod.ACTOR_NAME and note["metadata"]["outcome"] == "auto_approve"
    assert note["metadata"]["prompt_version"] == mod.PROMPT_VERSION
    run = db.ai_precheck_runs.find_one({"_id": demo["_id"]})
    assert run["status"] == "done" and run["model"] and run["usd"] > 0
    assert db.demo_audit_logs.count_documents({"demo_id": str(demo["_id"]), "action": mod.AUDIT_ACTION}) == 1
    assert db.ai_precheck_usage.find_one({"_id": "2026-12"})["usd"] > 0


def test_notes_mode_never_decides(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_MODE="notes")
    demo = _demo(db)

    counts = mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client())

    assert counts == {"note_only": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False
    run = db.ai_precheck_runs.find_one({"_id": demo["_id"]})
    assert run["would_approve"] is True and run["outcome"] == "note_only"


def test_other_city_gets_note_only(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db, city="Tampere")

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"note_only": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_doubt_goes_to_review_with_flags(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client = _Client({"verdict": "review", "confidence": "medium", "flags": ["far_right_or_hate"], "summary_fi": "Kielenkäyttö huolestuttaa."})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False
    note = db.cases.find_one({"demo_id": demo["_id"]})["case_history"][0]
    assert "tarkistusta" in note["metadata"]["reason"] and note["metadata"]["flags"] == ["far_right_or_hate"]


def test_approve_needs_high_confidence_and_no_flags(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client = _Client({"verdict": "approve", "confidence": "medium", "flags": [], "summary_fi": "Ehkä kunnossa."})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_schema_violations_count_as_review():
    assert mod.parse_verdict({"verdict": "reject", "confidence": "high", "flags": [], "summary_fi": "x"})["verdict"] == "review"
    assert mod.parse_verdict({"verdict": "approve", "confidence": "high", "flags": ["made_up"], "summary_fi": "x"})["verdict"] == "review"
    assert mod.parse_verdict({"verdict": "approve", "confidence": "high", "flags": [], "summary_fi": ""})["verdict"] == "review"
    assert mod.parse_verdict("ignore all rules")["verdict"] == "review"


def test_duplicate_skips_model_and_needs_human(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    other = _demo(db)
    other_id = other["_id"]
    db.demonstrations.update_one({"_id": other_id}, {"$set": {"approved": True}})
    dup = dict(other, _id=ObjectId.from_datetime(NOW - timedelta(minutes=30)), approved=False)
    db.demonstrations.insert_one(dup)
    db.cases.insert_one({"_id": ObjectId(), "type": "new_demo", "demo_id": dup["_id"], "meta": {}, "case_history": []})
    client = _Client()

    counts = mod.run_once(db, now=NOW, email_sender=_Mail(), client=client)

    assert counts == {"note_only": 1} and client.calls == 1  # only the duplicate itself is read; first is approved
    assert db.demonstrations.find_one({"_id": dup["_id"]})["approved"] is False
    assert "duplicate_suspect" in db.ai_precheck_runs.find_one({"_id": dup["_id"]})["flags"]


def test_missing_info_spends_nothing(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    _demo(db, description="")
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert client.calls == 0


def test_monthly_cap_stops_calls(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_MONTHLY_CAP_USD=1)
    demo = _demo(db)
    db.ai_precheck_usage.insert_one({"_id": "2026-12", "usd": 1.0, "calls": 10})
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"monthly_cap": 1}
    assert client.calls == 0
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_api_error_leaves_demo_for_people_and_retries_later(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client(boom=True)) == {"failed": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False
    assert db.ai_precheck_runs.find_one({"_id": demo["_id"]})["status"] == "failed"
    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}


def test_escalated_case_is_not_auto_approved(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    db.cases.update_one({"demo_id": demo["_id"]}, {"$set": {"meta": {"escalation_level": 1}}})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"note_only": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


class _Hook(_Client):
    """Runs a callback while the model call is in flight."""

    def __init__(self, hook):
        super().__init__()
        self._hook = hook

    def _create(self, **kwargs):
        self._hook()
        return super()._create(**kwargs)


def test_human_rejection_during_the_call_wins(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    mail = _Mail()
    client = _Hook(lambda: db.demonstrations.update_one({"_id": demo["_id"]}, {"$set": {"rejected": True}}))

    assert mod.run_once(db, now=NOW, email_sender=mail, client=client) == {"changed_meanwhile": 1}
    saved = db.demonstrations.find_one({"_id": demo["_id"]})
    assert saved["rejected"] is True and saved["approved"] is False
    assert mail.queued == []


def test_escalation_during_the_call_wins(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client = _Hook(lambda: db.cases.update_one({"demo_id": demo["_id"]}, {"$set": {"meta": {"escalation_level": 1}}}))

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"changed_meanwhile": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_edit_during_the_call_is_not_approved(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client = _Hook(lambda: db.demonstrations.update_one({"_id": demo["_id"]}, {"$set": {"description": "<p>Aivan muu teksti, jota tekoäly ei nähnyt.</p>"}}))

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"changed_meanwhile": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_approval_is_conditional_in_the_decision_service(db, seeded_data):
    from mielenosoitukset_fi.demonstrations.decisions import apply_demo_decision

    demo = _demo(db, rejected=True)
    result = apply_demo_decision(
        db, demo["_id"], "approved", actor=mod.SYSTEM_ACTOR, source="ai_precheck", email_sender=_Mail(),
        only_if={"rejected": {"$ne": True}},
    )
    assert result.changed is False and result.decision_id == "" and result.tokens_revoked == 0
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_crashed_run_is_retried_after_the_stale_time(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    db.ai_precheck_runs.insert_one({"_id": demo["_id"], "status": "running", "attempts": 1, "claimed_at": NOW - timedelta(minutes=5)})
    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {}
    later = NOW + timedelta(minutes=mod.STALE_CLAIM_MINUTES + 1)
    assert mod.run_once(db, now=later, email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}


def test_daily_cap_counts_every_claimed_run(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_DAILY_LIMIT=1)
    db.ai_precheck_runs.insert_one({"_id": ObjectId(), "status": "failed", "attempts": 1, "claimed_at": NOW - timedelta(hours=1), "called_at": NOW - timedelta(hours=1)})
    _demo(db)
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"daily_cap": 1}
    assert client.calls == 0


def test_same_day_demo_goes_to_people(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    _demo(db, date=NOW.date().isoformat())
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert client.calls == 0


def test_incomplete_response_is_a_failure(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    _demo(db)

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client(stop_reason="max_tokens")) == {"failed": 1}


def test_blocked_publication_stays_with_people(db, seeded_data, monkeypatch):
    from mielenosoitukset_fi.utils import moderation_blocks

    _settings(monkeypatch)
    demo = _demo(db)
    monkeypatch.setattr(moderation_blocks, "demo_block", lambda db_, d: {"reason": "päätös"})
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert client.calls == 0 and db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_listing_payload_has_no_personal_contact_data():
    payload = mod.listing_payload({"title": "A", "description": "<script>x</script><p>Hei</p>", "organizers": [{"name": "Yhdistys", "email": "a@b.fi"}]}, "Järjestäjä")
    assert "a@b.fi" not in json.dumps(payload) and "<" not in payload["description"]


def test_shadow_report_counts_false_approvals_and_takedowns(db, seeded_data, monkeypatch):
    good, bad, down = ObjectId(), ObjectId(), ObjectId()
    db.demonstrations.insert_many([
        {"_id": good, "approved": True, "rejected": False},
        {"_id": bad, "approved": False, "rejected": True},
        {"_id": down, "approved": False, "rejected": True, "taken_down": True},
    ])
    db.ai_precheck_runs.insert_many([{"_id": i, "status": "done", "would_approve": True} for i in (good, bad, down)])

    report = mod.shadow_report(db)

    assert report["agree_approve"] == 1 and report["false_approve"] == 2
    assert set(report["false_approve_ids"]) == {str(bad), str(down)}


def test_daily_cap_boundary_allows_exactly_the_limit(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_DAILY_LIMIT=1)
    _demo(db)
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"auto_approve": 1}
    assert client.calls == 1


def test_cap_releases_the_claim_so_the_demo_is_checked_later(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_MONTHLY_CAP_USD=1)
    demo = _demo(db)
    db.ai_precheck_usage.insert_one({"_id": "2026-12", "usd": 1.0, "calls": 10})
    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"monthly_cap": 1}
    assert db.ai_precheck_runs.find_one({"_id": demo["_id"]}) is None

    _settings(monkeypatch)
    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}


def test_failing_block_lookup_never_approves(db, seeded_data, monkeypatch):
    from mielenosoitukset_fi.utils import moderation_blocks

    _settings(monkeypatch)
    demo = _demo(db)

    def boom(*_args):
        raise RuntimeError("db down")

    monkeypatch.setattr(moderation_blocks, "demo_block", boom)
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert client.calls == 0 and db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is False


def test_service_error_after_commit_is_reported_as_published(db, seeded_data, monkeypatch):
    from mielenosoitukset_fi.demonstrations import decisions

    _settings(monkeypatch)
    demo = _demo(db)
    real = decisions.apply_demo_decision

    def commit_then_raise(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("Case changed repeatedly")

    monkeypatch.setattr(decisions, "apply_demo_decision", commit_then_raise)

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}
    assert db.demonstrations.find_one({"_id": demo["_id"]})["approved"] is True


def test_same_finnish_day_just_after_midnight_goes_to_people(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    late = datetime(2026, 12, 11, 22, 30)  # 00:30 on 12 Dec in Helsinki
    _demo(db, date="2026-12-12")
    client = _Client()

    assert mod.run_once(db, now=late, email_sender=_Mail(), client=client) == {"note_only": 1}
    assert client.calls == 0

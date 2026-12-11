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
    assert mod.parse_verdict({"verdict": "banish", "confidence": "high", "flags": [], "summary_fi": "x"})["verdict"] == "review"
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


def test_daily_cap_is_exact_and_counts_retries(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_DAILY_LIMIT=2)
    demo = _demo(db)

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client(boom=True)) == {"failed": 1}
    assert db.ai_precheck_usage.find_one({"_id": "day:2026-12-11"})["calls"] == 1
    later = NOW + timedelta(minutes=1)
    assert mod.run_once(db, now=later, email_sender=_Mail(), client=_Client(boom=True)) == {"failed": 1}
    assert db.ai_precheck_usage.find_one({"_id": "day:2026-12-11"})["calls"] == 2
    client = _Client()
    assert mod.run_once(db, now=later, email_sender=_Mail(), client=client) == {"daily_cap": 1}
    assert client.calls == 0 and db.ai_precheck_runs.find_one({"_id": demo["_id"]})["attempts"] == 2


def test_capped_demo_leaves_no_row_and_is_checked_next_day(db, seeded_data, monkeypatch):
    _settings(monkeypatch, DEMO_AI_PRECHECK_DAILY_LIMIT=1)
    db.ai_precheck_usage.insert_one({"_id": "day:2026-12-11", "calls": 1})
    demo = _demo(db)

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"daily_cap": 1}
    assert db.ai_precheck_runs.find_one({"_id": demo["_id"]}) is None
    assert mod.run_once(db, now=NOW + timedelta(days=1), email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}


def test_old_skipped_rows_are_reclaimed_and_do_not_block_new_demos(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    old = _demo(db)
    db.ai_precheck_runs.insert_one({"_id": old["_id"], "status": "skipped", "attempts": 1, "claimed_at": NOW - timedelta(days=1)})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client()) == {"auto_approve": 1}


def test_service_error_after_commit_flags_the_run_for_repair(db, seeded_data, monkeypatch):
    from mielenosoitukset_fi.demonstrations import decisions

    _settings(monkeypatch)
    demo = _demo(db)
    real = decisions.apply_demo_decision

    def commit_then_raise(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("Case changed repeatedly")

    monkeypatch.setattr(decisions, "apply_demo_decision", commit_then_raise)
    mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client())

    assert db.ai_precheck_runs.find_one({"_id": demo["_id"]})["needs_repair"] is True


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


# --- all case kinds, reject suggestions, banner, backtest (11 Dec 2026) ---

def _case(db, kind, **fields):
    case_id = ObjectId()
    db.cases.insert_one({"_id": case_id, "type": kind, "meta": {}, "case_history": [], "action_logs": [],
                         "created_at": NOW - timedelta(minutes=30), **fields})
    return case_id


def test_reject_is_only_a_suggestion_on_a_new_demo(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client = _Client({"verdict": "reject", "confidence": "high", "flags": ["misleading"], "summary_fi": "Tiedot ovat ilmeisen harhaanjohtavia."})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    saved = db.demonstrations.find_one({"_id": demo["_id"]})
    assert saved["approved"] is False and saved["rejected"] is False
    note = db.cases.find_one({"demo_id": demo["_id"]})["case_history"][0]
    assert "hylkäämistä" in note["metadata"]["reason"] and "harhaanjohtava" in note["metadata"]["reason"]
    assert note["metadata"]["verdict"] == "reject"


def test_reject_without_flags_gets_a_flag():
    parsed = mod.parse_verdict({"verdict": "reject", "confidence": "high", "flags": [], "summary_fi": "Roskaa."})
    assert parsed["verdict"] == "reject" and parsed["flags"] == ["other_concern"]


def test_edit_suggestion_gets_a_note_and_changes_nothing(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db, approved=True)
    sug_id = ObjectId()
    db.demo_suggestions.insert_one({
        "_id": sug_id, "demo_id": str(demo["_id"]), "suggested_fields": {"address": "Mannerheimintie 5"},
        "original_values": {"address": "Kansalaistori 1"}, "reporter_comment": "Osoite väärin", "reporter_email": "a@b.fi", "ip": "1.2.3.4",
    })
    case_id = _case(db, "demo_edit_suggestion", meta={"suggestion_id": str(sug_id)})
    client = _Client({"verdict": "reject", "confidence": "medium", "flags": ["vandalism"], "summary_fi": "Näyttää ilkivallalta."})

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 1}
    sent = client.last["messages"][0]["content"]
    assert "demo_edit_suggestion" in sent and "Mannerheimintie 5" in sent
    assert "a@b.fi" not in sent and "1.2.3.4" not in sent
    note = db.cases.find_one({"_id": case_id})["case_history"][0]
    assert note["metadata"]["verdict"] == "reject" and note["mech_action"] == "ai_precheck"
    assert db.demo_suggestions.find_one({"_id": sug_id}).get("status") is None
    assert db.ai_precheck_runs.find_one({"_id": case_id})["kind"] == "demo_edit_suggestion"


def test_error_report_cancellation_and_org_suggestion_are_prechecked(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db, approved=True)
    org_id, sug_id = ObjectId(), ObjectId()
    db.organizations.insert_one({"_id": org_id, "name": "Yhdistys ry"})
    db.org_edit_suggestions.insert_one({"_id": sug_id, "fields": {"website": "https://example.org", "email": "x@y.fi"}, "meta": {"ip": "9.9.9.9"}})
    _case(db, "demo_error_report", demo_id=demo["_id"], meta={"error": "Aika on väärä", "report_type": "demonstration", "reporter_email": "r@x.fi"})
    _case(db, "demo_cancellation_request", demo_id=demo["_id"], meta={"reason": "Peruttu sään vuoksi", "official_contact": True})
    _case(db, "organization_edit_suggestion", organization_id=org_id, meta={"suggestion_id": str(sug_id)})
    _case(db, "support_ticket", suggestion={"message": "Henkilökohtaista asiaa", "subject": "x"})
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {"note_only": 3}
    assert client.calls == 3  # support tickets carry mail bodies and are not sent to the model
    assert db.cases.count_documents({"type": "support_ticket", "case_history.0": {"$exists": True}}) == 0


def test_closed_cases_are_skipped(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    _case(db, "demo_error_report", meta={"error": "Väärin", "closed": True})
    client = _Client()

    assert mod.run_once(db, now=NOW, email_sender=_Mail(), client=client) == {}
    assert client.calls == 0


def test_case_page_shows_the_suggestion_banner(admin_client, db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    client_ai = _Client({"verdict": "reject", "confidence": "high", "flags": ["far_right_or_hate"], "summary_fi": "Näyttää vihapuheelta."})
    mod.run_once(db, now=NOW, email_sender=_Mail(), client=client_ai)
    case = db.cases.find_one({"demo_id": demo["_id"]})
    db.cases.update_one({"_id": case["_id"]}, {"$set": {
        "running_num": 100901, "created_at": NOW, "updated_at": NOW, "organization_id": None, "submitter": None,
        "error_report": {}, "suggestion": {}, "meta": {"urgency": "high"},
    }})

    page = admin_client.get(f"/admin/case/{case['_id']}/")

    body = page.get_data(as_text=True)
    assert page.status_code == 200 and 'id="ai-precheck"' in body
    assert "Tekoäly ehdottaa hylkäämistä" in body and "alert-danger" in body


def test_backtest_reports_false_approvals_and_writes_nothing(db, seeded_data):
    good, bad = _demo(db, approved=True), None
    other = dict(good, _id=ObjectId(), approved=False, rejected=True, title="Aivan eri mielenosoitus", address="Rautatientori 9", start_time="09:00")
    db.demonstrations.insert_one(other)
    client = _Client()  # approves everything with high confidence
    before = db.ai_precheck_usage.count_documents({})

    result = mod.backtest(db, limit=10, kinds=("new_demo",), client=client)

    stats = result["kinds"]["new_demo"]
    assert stats["checked"] == 2 and stats["agree_approve"] == 1 and stats["false_approve"] == 1
    assert stats["false_approve_ids"] == [str(other["_id"])] and result["usd"] > 0
    assert db.ai_precheck_usage.count_documents({}) == before and db.ai_precheck_runs.count_documents({}) == 0


def test_backtest_stops_at_its_own_cap(db, seeded_data):
    _demo(db, approved=True)
    assert mod.backtest(db, limit=10, kinds=("new_demo",), client=_Client(), cap_usd=0.0)["capped"] is True


def test_organiser_emails_never_reach_the_model(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db, approved=True)
    sug_id = ObjectId()
    db.demo_suggestions.insert_one({
        "_id": sug_id, "demo_id": str(demo["_id"]),
        "suggested_fields": {"organizers": [{"name": "Uusi ry", "email": "uusi@example.org", "website": "https://x.fi"}], "description": "Kysy: info@example.org"},
        "original_values": {"organizers": [{"name": "Vanha ry", "email": "vanha@example.org"}, "Matti <matti@example.org>"]},
    })
    _case(db, "demo_edit_suggestion", meta={"suggestion_id": str(sug_id)})
    client = _Client()

    mod.run_once(db, now=NOW, email_sender=_Mail(), client=client)

    sent = client.last["messages"][0]["content"]
    assert "@" not in sent and "Uusi ry" in sent and "Vanha ry" in sent


def test_cases_without_data_do_not_starve_real_ones(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    for _ in range(35):
        _case(db, "demo_error_report", meta={})  # recurring-parent reports carry no text
    demo = _demo(db, approved=True)
    real = _case(db, "demo_error_report", demo_id=demo["_id"], meta={"error": "Aika väärin"}, created_at=NOW - timedelta(minutes=5))
    client = _Client()

    first = mod.run_once(db, now=NOW, email_sender=_Mail(), client=client)
    second = mod.run_once(db, now=NOW, email_sender=_Mail(), client=client)

    assert first.get("no_data") == 30 and second.get("no_data") == 5
    assert second.get("note_only", 0) + first.get("note_only", 0) == 1
    assert db.cases.find_one({"_id": real})["case_history"]


def test_lost_claim_gives_the_reserved_call_back(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    db.ai_precheck_runs.insert_one({"_id": demo["_id"], "status": "done", "attempts": 1})
    case = db.cases.find_one({"demo_id": demo["_id"]})

    assert mod.process_demo(db, demo, case, now=NOW, email_sender=_Mail(), client=_Client()) == "claimed"
    assert db.ai_precheck_usage.find_one({"_id": "day:2026-12-11"})["calls"] == 0


def test_banner_hides_once_the_case_is_closed(admin_client, db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo = _demo(db)
    mod.run_once(db, now=NOW, email_sender=_Mail(), client=_Client({"verdict": "reject", "confidence": "high", "flags": ["misleading"], "summary_fi": "x"}))
    case = db.cases.find_one({"demo_id": demo["_id"]})
    db.cases.update_one({"_id": case["_id"]}, {"$set": {
        "running_num": 100902, "created_at": NOW, "updated_at": NOW, "organization_id": None, "submitter": None,
        "error_report": {}, "suggestion": {}, "meta": {"urgency": "high"},
    }})
    assert 'id="ai-precheck"' in admin_client.get(f"/admin/case/{case['_id']}/").get_data(as_text=True)
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.closed": True}})
    assert 'id="ai-precheck"' not in admin_client.get(f"/admin/case/{case['_id']}/").get_data(as_text=True)

"""Claude machine translation of untranslated demonstrations (29 Nov 2026)."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from bson import ObjectId

from mielenosoitukset_fi.utils import demo_auto_translate as mod

NOW = datetime(2026, 11, 29, 12, 0)


class _Client:
    def __init__(self, payload=None, stop_reason="end_turn", boom=False):
        self.calls = 0
        self._payload, self._stop, self._boom = payload, stop_reason, boom
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls += 1
        assert "<listing>" in kwargs["messages"][0]["content"]
        if self._boom:
            raise RuntimeError("api down")
        data = self._payload or {"title": "March for climate", "description": "<p>Join us</p><script>x()</script>", "tags": ["climate"]}
        return SimpleNamespace(stop_reason=self._stop, content=[SimpleNamespace(type="text", text=json.dumps(data))])


def _settings(monkeypatch, **over):
    values = {
        "DEMO_AUTO_TRANSLATE_ENABLED": True, "ANTHROPIC_API_KEY": "k", "DEMO_AUTO_TRANSLATE_LANGUAGES": ["en"],
        "BABEL_SUPPORTED_LOCALES": ["fi", "en", "sv"], "DEMO_AUTO_TRANSLATE_GRACE_HOURS": 24,
        "DEMO_AUTO_TRANSLATE_DAILY_LIMIT": 30, "DEMO_AUTO_TRANSLATE_BATCH": 5, **over,
    }
    monkeypatch.setattr(mod, "_setting", lambda name, default=None: values.get(name, default))


def _demo(db, **fields):
    demo_id = ObjectId()
    db.demonstrations.insert_one({
        "_id": demo_id, "title": "Ilmastomarssi", "description": "<p>Tule mukaan</p>", "tags": ["ilmasto"],
        "date": "2026-12-05", "approved": True, "created_datetime": NOW - timedelta(days=2), "default_language": "fi", **fields,
    })
    return demo_id


def test_disabled_without_key(monkeypatch):
    _settings(monkeypatch, ANTHROPIC_API_KEY="")
    assert mod.is_enabled() is False
    assert mod.main() == {"disabled": 1}


def test_translates_publishes_with_note_and_queues_proposal(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo_id = _demo(db)
    client = _Client()

    counts = mod.run_once(db, now=NOW, client=client)

    assert counts["translated"] >= 1
    doc = db.demonstrations.find_one({"_id": demo_id})
    en = doc["translations"]["en"]
    assert en["title"] == "March for climate"
    assert en["description"].startswith("<p><em>Machine translation")
    assert "script" not in en["description"]
    proposal = doc["translation_proposals"]["en"]
    assert proposal["status"] == "pending" and proposal["machine"] is True
    assert "Machine translation" not in proposal["description"]
    assert db.demo_audit_logs.count_documents({"demo_id": str(demo_id), "action": mod.AUDIT_ACTION}) == 1

    before = client.calls
    mod.run_once(db, now=NOW, client=client)
    assert client.calls == before  # already translated: never again


def test_humans_and_grace_period_come_first(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    fresh = _demo(db, created_datetime=NOW - timedelta(hours=2))
    proposed = _demo(db, translation_proposals={"en": {"status": "pending", "title": "x"}})
    translated = _demo(db, translations={"en": {"title": "Done"}})
    past = _demo(db, date="2026-11-01")
    unapproved = _demo(db, approved=False)
    client = _Client()

    mod.run_once(db, now=NOW, client=client)

    for demo_id in (fresh, proposed, translated, past, unapproved):
        assert "machine" not in (db.demonstrations.find_one({"_id": demo_id}).get("translation_proposals", {}).get("en", {}))
    assert db.demonstrations.find_one({"_id": translated})["translations"]["en"] == {"title": "Done"}
    assert db.demonstrations.find_one({"_id": fresh}).get("translations") is None


def test_failures_stop_after_max_attempts_and_daily_cap(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    demo_id = _demo(db)
    client = _Client(boom=True)
    for _ in range(5):
        mod.run_once(db, now=NOW, client=client)
    assert client.calls <= mod.MAX_ATTEMPTS * db.demonstrations.count_documents({"approved": True})
    doc = db.demonstrations.find_one({"_id": demo_id})
    assert doc["auto_translation"]["en"]["status"] == "failed" and doc["auto_translation"]["en"]["attempts"] == mod.MAX_ATTEMPTS
    assert "translations" not in doc

    _settings(monkeypatch, DEMO_AUTO_TRANSLATE_DAILY_LIMIT=0)
    assert mod.run_once(db, now=NOW, client=_Client())["capped"] == 1


def test_result_that_differs_from_its_source_waits_for_a_human(db, seeded_data, monkeypatch):
    _settings(monkeypatch)
    purged = []
    monkeypatch.setattr(mod.public_cache, "invalidate_public_demo", purged.append)
    demo_id = _demo(db)
    client = _Client({"title": "March for climate", "description": '<p>Join <a href="https://other.example/x">us</a></p>', "tags": ["climate"]})

    counts = mod.run_once(db, now=NOW, client=client)

    doc = db.demonstrations.find_one({"_id": demo_id})
    assert counts["held"] >= 1 and demo_id not in purged
    assert "translations" not in doc and "updated_at" not in doc
    proposal = doc["translation_proposals"]["en"]
    assert proposal["status"] == "pending" and proposal["machine"] is True
    assert doc["auto_translation"]["en"]["reason"] == "new_contact"
    entry = db.demo_audit_logs.find_one({"demo_id": str(demo_id), "action": mod.AUDIT_ACTION})
    assert entry is not None

    before = client.calls
    mod.run_once(db, now=NOW, client=client)
    assert client.calls == before  # held: a human decides, no new attempt


SOURCE = {
    "title": "Ilmastomarssi",
    "description": '<p>Tule 5.12.2026 klo 14.00 <a href="https://www.jarjesto.fi/marssi?a=1&amp;b=2">mukaan</a>. '
                   "Kysy: info@jarjesto.fi, 040 123 4567</p>",
    "tags": ["ilmasto", "marssi"],
}


def test_faithful_translations_pass():
    good = {
        "title": "Climate march",
        "description": '<p>Join <a href="https://www.jarjesto.fi/marssi?a=1&amp;b=2">us</a> on 5 December 2026 at 2 p.m. '
                       "Ask: info@jarjesto.fi, 040 1234567 or jarjesto.fi/marssi?a=1&amp;b=2.</p>",
        "tags": ["climate", "march"],
    }
    assert mod.review_reason(SOURCE, good) is None
    # A missing space after a full stop is not a domain.
    assert mod.review_reason(SOURCE, {**good, "description": "<p>The march is over.Come along, e.g. with friends.</p>"}) is None
    assert mod.review_reason({"title": "Marssi"}, {"title": "March", "description": "", "tags": []}) is None


def test_additions_and_large_differences_need_review():
    base = {"title": "Climate march", "description": "<p>Join us</p>", "tags": ["climate"]}
    cases = {
        "new_contact": [
            {"title": "Climate march, see other.example"},
            {"tags": ["www.other.example"]},
            {"description": "<p>Write to someone@other.example</p>"},
            {"description": '<p><a href="mailto:x@other.example">Ask</a></p>'},
            {"description": '<p><a href="https://www.jarjesto.fi/lahjoita">Join</a></p>'},
        ],
        "new_number": [{"description": "<p>Call 050 765 4321</p>"}],
        "new_tags": [{"tags": ["a", "b", "c"]}],
        "length": [{"description": "<p>" + "word " * 200 + "</p>"}],
    }
    for reason, changes in cases.items():
        for change in changes:
            assert mod.review_reason(SOURCE, {**base, **change}) == reason, change
    long_source = {**SOURCE, "description": "<p>" + "sana " * 200 + "</p>"}
    assert mod.review_reason(long_source, base) == "length"


def test_link_targets_must_be_the_sources_own():
    source = {"title": "Marssi", "description": '<p><a href="https://www.jarjesto.fi/a">Tule</a> https://www.jarjesto.fi/a</p>', "tags": []}

    def reason(target, text="Come"):
        return mod.review_reason(source, {"title": "March", "description": f'<p><a href="{target}">{text}</a></p>', "tags": []})

    assert reason("https://www.jarjesto.fi/a") is None
    for target in (
        "https://www.jarjesto.fi'@other.example/", "https://www.jarjesto.fi/a'@other.example/",
        "https://www.jarjesto.fi@other.example/a", "https://www.jarjesto.fi/a?next=x", "https://www.jarjesto.fi.other.example/a",
        "https://www.jarjesto.fi\\@other.example/", "https://other.example/https://www.jarjesto.fi/a", "http://www.jarjesto.fi/a",
        "https://[::1]/", "https://xn--other.example/", "mailto:www.jarjesto.fi/a",
    ):
        assert reason(target) == "new_contact", target
    assert reason("https://www.jarjesto.fi/a", "https://www.jarjesto.fi/a'@other.example") == "new_contact"
    assert reason("https://www.jarjesto.fi/a", "oth<strong>er.exa</strong>mple") == "new_contact"

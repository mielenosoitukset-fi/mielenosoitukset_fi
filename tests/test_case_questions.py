"""Questions to the submitter of a demonstration and the private answer page (issue #976).

Real Mongo and Flask; the mail queue is a recorder, so these tests show what is queued,
not provider delivery.
"""
import re
from datetime import timedelta

import pytest
from bson import ObjectId

from mielenosoitukset_fi.utils import case_questions
from mielenosoitukset_fi.utils.time_utils import utcnow


class Sender:
    def __init__(self, fail=False):
        self.mails, self.fail = [], fail

    def queue_email(self, **kwargs):
        if self.fail:
            return None
        self.mails.append(kwargs)
        return ObjectId()


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv(case_questions.ENV_FLAG, "1")


@pytest.fixture
def case(db, seeded_data):
    demo_id = seeded_data["pending_demo_id"]
    db.submitters.delete_many({"demonstration_id": demo_id})
    db.submitters.insert_one({"demonstration_id": demo_id, "submitter_email": "sub@example.test"})
    db.cases.insert_one({"type": "new_demo", "demo_id": demo_id, "running_num": 100777, "meta": {},
                         "case_history": [], "action_logs": []})
    return db.cases.find_one({"type": "new_demo", "demo_id": demo_id})


AUTHOR = {"id": ObjectId(), "label": "handler"}


def _token(sender):
    return re.search(r"/vastaa#([A-Za-z0-9_-]+)", sender.mails[-1]["context"]["page_url"]).group(1)


def test_question_is_queued_stored_and_link_hashed(db, case):
    sender = Sender()
    question = case_questions.ask(db, case, AUTHOR, "  Mikä on kokoontumispaikka?  ", sender)
    assert sender.mails[0]["recipients"] == ["sub@example.test"]
    token = _token(sender)
    stored = db.case_questions.find_one({"_id": question["_id"]})
    assert stored["recipient_email"] == "sub@example.test" and stored["author_label"] == "handler"
    assert stored["body"] == "Mikä on kokoontumispaikka?" and stored["queue"]["state"] == "queued"
    link = db.case_answer_links.find_one({"case_id": case["_id"]})
    assert link["token_hash"] == case_questions.hash_token(token) and token not in str(link)
    after = db.cases.find_one({"_id": case["_id"]})
    assert after["meta"]["info_state"] == "awaiting"
    # No raw token or e-mail address in the case history.
    assert token not in str(after["case_history"]) and "sub@example.test" not in str(after["case_history"])


def test_ask_refuses_wrong_case_empty_long_closed_duplicate_and_failed_queue(db, case):
    sender = Sender()
    for body, code in (("", "empty"), ("x" * 2001, "too_long")):
        with pytest.raises(case_questions.QuestionError) as error:
            case_questions.ask(db, case, AUTHOR, body, sender)
        assert error.value.code == code
    with pytest.raises(case_questions.QuestionError):
        case_questions.ask(db, {**case, "type": "support_ticket"}, AUTHOR, "hi", sender)
    with pytest.raises(case_questions.QuestionError):
        case_questions.ask(db, {**case, "meta": {"closed": True}}, AUTHOR, "hi", sender)
    case_questions.ask(db, case, AUTHOR, "Sama?", sender)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.ask(db, case, AUTHOR, "Sama?", sender)
    assert error.value.code == "duplicate" and len(sender.mails) == 1
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.ask(db, case, AUTHOR, "Toinen?", Sender(fail=True))
    assert error.value.code == "queue_failed"
    # The failed mail left its own link unusable; the earlier valid link is untouched.
    assert db.case_answer_links.count_documents({"case_id": case["_id"], "revoked_at": None}) == 1


def test_new_question_rotates_the_link(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    old = _token(sender)
    case_questions.ask(db, case, AUTHOR, "Kaksi?", sender)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resolve(db, old)
    assert error.value.code == "replaced"
    assert case_questions.resolve(db, _token(sender))[1]["_id"] == case["_id"]


@pytest.mark.parametrize("token", ["", None, "short", "a" * 43, "x/../y" * 10])
def test_unknown_and_forged_tokens_are_invalid(db, case, token):
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resolve(db, token)
    assert error.value.code == "invalid"


def test_other_purpose_token_or_expired_link_is_refused(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resolve(db, token, now=utcnow() + timedelta(days=31))
    assert error.value.code == "expired"
    # A demonstration edit/approval token hash is never found here.
    db.magic_links.insert_one({"token_hash": case_questions.hash_token("m" * 43), "action": "case"})
    with pytest.raises(case_questions.QuestionError):
        case_questions.resolve(db, "m" * 43)


def test_answer_is_stored_once_and_marks_the_case(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    first = case_questions.answer(db, token, "Torilla klo 12", "req-12345678")
    retry = case_questions.answer(db, token, "Torilla klo 12", "req-12345678")
    same_text = case_questions.answer(db, token, "Torilla klo 12", None)
    assert first["stored"] and not retry["stored"] and not same_text["stored"]
    assert db.case_questions.count_documents({"case_id": case["_id"], "direction": "in"}) == 1
    meta = db.cases.find_one({"_id": case["_id"]})["meta"]
    assert meta["info_state"] == "answered"


def test_answer_needs_a_question_and_an_open_case(db, case, seeded_data):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.closed": True}})
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.answer(db, token, "Myöhässä", None)
    assert error.value.code == "closed"


def test_deadline_is_not_touched(db, case, seeded_data):
    db.demonstrations.update_one({"_id": seeded_data["pending_demo_id"]},
                                 {"$set": {"city_assignment.review_deadline_at": utcnow() + timedelta(hours=5)}})
    before = db.demonstrations.find_one({"_id": seeded_data["pending_demo_id"]})["city_assignment"]["review_deadline_at"]
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    case_questions.answer(db, _token(sender), "Vastaus", None)
    assert db.demonstrations.find_one({"_id": seeded_data["pending_demo_id"]})["city_assignment"]["review_deadline_at"] == before


# --- public API ---------------------------------------------------------------------


def test_api_status_and_reply_show_only_public_data(app, db, case, client):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    db.cases.update_one({"_id": case["_id"]}, {"$push": {"action_logs": {"note": "sisäinen muistiinpano"}}})
    token = _token(sender)
    status = client.post("/api/case-answer/status", json={"token": token})
    body = status.get_data(as_text=True)
    assert status.status_code == 200 and "Yksi?" in body
    assert "sisäinen" not in body and "handler" not in body and "sub@example.test" not in body
    assert status.headers["Cache-Control"] == "no-store" and "noindex" in status.headers["X-Robots-Tag"]
    assert status.get_json()["status"] == "awaiting_answer" and status.get_json()["can_reply"]
    reply = client.post("/api/case-answer/reply", json={"token": token, "body": "Torilla", "request_id": "abcdefgh12"})
    assert reply.status_code == 200 and reply.get_json()["stored"] is True
    assert client.post("/api/case-answer/reply", json={"token": token, "body": "Torilla", "request_id": "abcdefgh12"}).get_json()["stored"] is False
    page = client.post("/api/case-answer/status", json={"token": token}).get_json()
    assert [m["direction"] for m in page["messages"]] == ["out", "in"]


def test_api_negatives(app, db, case, client):
    assert client.post("/api/case-answer/status", json={"token": "a" * 43}).status_code == 404
    assert client.post("/api/case-answer/status", data="token=x").status_code == 400
    assert client.post("/api/case-answer/status", json={"token": "a" * 43},
                       headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/case-answer/status").status_code == 405
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    assert client.post("/api/case-answer/reply", json={"token": token, "body": " "}).get_json()["error"] == "empty"
    assert client.post("/api/case-answer/reply", json={"token": token, "body": "x" * 2001}).get_json()["error"] == "too_long"
    db.case_answer_links.update_many({}, {"$set": {"revoked_at": utcnow()}})
    assert client.post("/api/case-answer/status", json={"token": token}).status_code == 410


def test_api_is_off_without_the_flag(app, db, case, client, monkeypatch):
    monkeypatch.setenv(case_questions.ENV_FLAG, "0")
    assert client.post("/api/case-answer/status", json={"token": "a" * 43}).status_code == 404


def test_reply_notifies_current_handlers_only(app, db, case, client, seeded_data):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    client.post("/api/case-answer/reply", json={"token": _token(sender), "body": "Vastaus"})
    notices = list(db.notifications.find({"type": "case_answer"}))
    assert notices and all(n["payload"]["case_id"] == case["_id"] for n in notices)
    assert "Vastaus" not in str(notices)
    assert str(seeded_data["user_id"]) not in {str(n["user_id"]) for n in notices}


# --- admin ---------------------------------------------------------------------------


def test_admin_asks_and_page_shows_history(app, db, case, admin_client, monkeypatch):
    sender = Sender()
    from mielenosoitukset_fi.emailer.EmailSender import EmailSender

    # Patch the class: the route's module-level sender is an EmailSender instance.
    monkeypatch.setattr(EmailSender, "queue_email", lambda self, **kwargs: sender.queue_email(**kwargs))
    url = f"/admin/case/{case['_id']}/"
    response = admin_client.post(url + "ask_submitter/", data={"question": "Minne kokoonnutaan?"})
    assert response.status_code == 302 and len(sender.mails) == 1
    page = admin_client.get(url).get_data(as_text=True)
    assert "Minne kokoonnutaan?" in page and "Odottaa ilmoittajan vastausta" in page and "Peruuta vastauslinkki" in page
    assert admin_client.post(url + "revoke_submitter_link/").status_code == 302
    assert case_questions.active_link(db, case["_id"]) is None


def test_asking_needs_rights_and_the_flag(app, db, case, user_client, admin_client, monkeypatch):
    url = f"/admin/case/{case['_id']}/ask_submitter/"
    assert user_client.post(url, data={"question": "Hei"}).status_code in (302, 401, 403)
    assert db.case_questions.count_documents({}) == 0
    monkeypatch.setenv(case_questions.ENV_FLAG, "0")
    assert admin_client.post(url, data={"question": "Hei"}).status_code == 404



def test_every_case_type_with_a_contact_can_be_written_to(db, seeded_data):
    sender = Sender()
    cases = {
        "demo_error_report": {"meta": {"reporter_email": "a@example.test"}},
        "demo_cancellation_request": {"submitter": {"email": "b@example.test"}},
        "organization_edit_suggestion": {"submitter": {"submitter_email": "c@example.test"}},
        "account_deletion_request": {"submitter_id": seeded_data["user_id"]},
    }
    for case_type, extra in cases.items():
        doc = {"type": case_type, "running_num": 1, "meta": {}, "case_history": [], **extra}
        doc["_id"] = db.cases.insert_one(doc).inserted_id
        case_questions.ask(db, doc, AUTHOR, f"Viesti {case_type}", sender)
        assert sender.mails[-1]["recipients"][0]
        # The reporter's page shows only case state, never the demonstration's decision.
        link, case = case_questions.resolve(db, _token(sender))
        assert case_questions.public_view(db, link, case)["status"] == "awaiting_answer"
    assert db.cases.count_documents({"meta.info_state": "awaiting"}) == len(cases)


def test_support_tickets_and_contactless_cases_are_refused(db, seeded_data):
    sender = Sender()
    for doc in ({"type": "support_ticket", "submitter": {"submitter_email": "a@example.test"}},
                {"type": "demo_error_report", "meta": {}}):
        doc = {**doc, "running_num": 2, "case_history": []}
        doc["_id"] = db.cases.insert_one(doc).inserted_id
        with pytest.raises(case_questions.QuestionError):
            case_questions.ask(db, doc, AUTHOR, "Hei", sender)
    assert not sender.mails


def test_error_report_status_ignores_the_demonstration_decision(db, seeded_data):
    sender = Sender()
    doc = {"type": "demo_error_report", "demo_id": seeded_data["pending_demo_id"], "running_num": 3,
           "meta": {"reporter_email": "a@example.test"}, "case_history": []}
    doc["_id"] = db.cases.insert_one(doc).inserted_id
    case_questions.ask(db, doc, AUTHOR, "Tarkennus?", sender)
    db.demonstrations.update_one({"_id": seeded_data["pending_demo_id"]}, {"$set": {"approved": True}})
    link, case = case_questions.resolve(db, _token(sender))
    assert case_questions.public_view(db, link, case)["status"] == "awaiting_answer"


def test_abuse_limits_and_clean_text(db, case):
    sender = Sender()
    for number in range(case_questions.MAX_HANDLER_MESSAGES_PER_DAY):
        case_questions.ask(db, case, AUTHOR, f"Viesti {number}", sender)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.ask(db, case, AUTHOR, "Yksi liikaa", sender)
    assert error.value.code == "rate_limited"
    token = _token(sender)
    for number in range(case_questions.MAX_ANSWERS):
        case_questions.answer(db, token, f"Vastaus {number}", None)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.answer(db, token, "Yksi liikaa", None)
    assert error.value.code == "limit"
    assert case_questions.clean_body("a\u202eb\u200bc\x7fd\r\ne") == "abcd\ne"


def test_answer_mail_goes_out_once_per_interval(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    assert case_questions.answer(db, token, "Eka", None)["mail"] is True
    assert case_questions.answer(db, token, "Toka", None)["mail"] is False


def test_flag_is_on_unless_switched_off(monkeypatch):
    monkeypatch.delenv(case_questions.ENV_FLAG, raising=False)
    assert case_questions.is_enabled()
    for value in ("0", "false", "No", "OFF"):
        monkeypatch.setenv(case_questions.ENV_FLAG, value)
        assert not case_questions.is_enabled()


def test_replaced_link_is_told_apart_and_can_be_renewed(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    old = _token(sender)
    case = db.cases.find_one({"_id": case["_id"]})
    db.case_answer_links.update_many({}, {"$set": {"revoked_at": utcnow(), "revoked_reason": "rotated"}})
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resolve(db, old)
    assert error.value.code == "replaced"
    mails = Sender()
    assert case_questions.resend_link(db, old, mails)
    assert len(mails.mails) == 1 and mails.mails[0]["recipients"] == ["sub@example.test"]
    new = _token(mails)
    assert new != old and case_questions.resolve(db, new)
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resend_link(db, old, Sender())
    assert error.value.code == "wait"


def test_revoked_or_closed_links_are_not_renewed(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    token = _token(sender)
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.closed": True}})
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resend_link(db, token, Sender())
    assert error.value.code == "closed"
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resolve(db, token)
    assert error.value.code == "closed"
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.closed": False}})
    db.case_answer_links.update_many({}, {"$set": {"revoked_at": utcnow(), "revoked_reason": "revoked"}})
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.resend_link(db, token, Sender())
    assert error.value.code == "revoked"
    with pytest.raises(case_questions.QuestionError):
        case_questions.resend_link(db, "x" * 43, Sender())


def test_links_carry_the_token_in_the_fragment(db, case):
    sender = Sender()
    case_questions.ask(db, case, AUTHOR, "Yksi?", sender)
    url = sender.mails[-1]["context"]["page_url"]
    assert "/vastaa#" in url and "?" not in url and "/vastaa/" not in url


def test_a_second_send_is_refused_while_the_first_is_running(db, case):
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.link_lock": utcnow()}})
    with pytest.raises(case_questions.QuestionError) as error:
        case_questions.ask(db, case, AUTHOR, "Yksi?", Sender())
    assert error.value.code == "busy"
    # A stale lock does not block, and the lock is released after a send.
    db.cases.update_one({"_id": case["_id"]}, {"$set": {"meta.link_lock": utcnow() - timedelta(minutes=5)}})
    case_questions.ask(db, case, AUTHOR, "Yksi?", Sender())
    assert "link_lock" not in (db.cases.find_one({"_id": case["_id"]})["meta"] or {})


def test_private_links_are_scrubbed_from_delivered_mail_rows():
    from mielenosoitukset_fi.emailer.EmailSender import scrub_private_links
    token = "a" * 43
    assert token not in scrub_private_links(f"https://x.test/vastaa#{token} ja /vastaa/{token}")
    assert scrub_private_links("https://x.test/muu/" + token) == "https://x.test/muu/" + token

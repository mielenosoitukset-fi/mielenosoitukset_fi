"""Admin account review before 1.1.2027: stamp, lapse on read, confirm by order."""

from datetime import datetime, timedelta

import pytest
from bson import ObjectId

from mielenosoitukset_fi.users.models import User
from mielenosoitukset_fi.utils import access_review
from tests.conftest import _user_doc
from tests.test_flask_orders import ORDER, _order, _roster, _send, _terms, _verifier, orders  # noqa: F401  (orders is a fixture)
from tests.test_hallinto_city_grant_api import STATE, api  # noqa: F401

AFTER = access_review.DEADLINE + timedelta(minutes=1)
# Stamping skips a round closer than MIN_NOTICE_DAYS, so tests must not depend on the real clock.
STAMP_NOW = access_review.DEADLINE - timedelta(days=60)


@pytest.fixture
def clean_users(db):
    db.users.delete_many({})
    db.email_queue.delete_many({})
    yield


def _add(db, name, **fields):
    uid = ObjectId()
    db.users.insert_one(_user_doc(name, f"{name}@example.test", "Passw0rd!x", _id=uid, **fields))
    return uid


def test_stamp_finds_every_source_of_admin_rights(app, db, clean_users):
    with app.app_context():
        admin = _add(db, "ylla", role="admin", global_permissions=["VIEW_LOGS"])
        flag = _add(db, "lippu", global_admin=True)
        perms = _add(db, "oikeudet", global_permissions=["EDIT_DEMO"])
        translator = _add(db, "kaantaja", global_permissions=["TRANSLATE_UI"])
        _add(db, "tavallinen")
        _add(db, "orgtili", role="admin")  # organisation admins carry the role without site rights
        _add(db, "poissa", role="admin", active=False)
        dry = access_review.stamp(db)
        assert {a["username"] for a in dry["accounts"]} == {"ylla", "lippu", "oikeudet", "kaantaja"}
        assert dry["newly_stamped"] == 0 and not db.users.find_one({"_id": admin}).get("access_review")
        done = access_review.stamp(db, apply=True)
        assert done["newly_stamped"] == 4
        again = access_review.stamp(db, apply=True)
        assert again["newly_stamped"] == 0
        by = {a["username"]: a["holds"] for a in done["accounts"]}
        assert "Yleisoikeudet (koko sivusto)" in by["oikeudet"] and by["kaantaja"] == ["Kääntäjä"]


def test_unreviewed_account_lapses_after_deadline_only_when_enforced(app, db, clean_users):
    with app.app_context():
        uid = _add(db, "ylla", role="admin", global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True, now=STAMP_NOW)
        doc = db.users.find_one({"_id": uid})
        assert not access_review.lapsed_doc(doc, AFTER)  # switch off
        app.config["ACCESS_REVIEW_ENFORCE"] = True
        assert not access_review.lapsed_doc(doc, access_review.DEADLINE - timedelta(minutes=1))
        assert access_review.lapsed_doc(doc, AFTER)
        user = User.from_db({**doc, "access_review": {**doc["access_review"], "deadline": datetime(2020, 1, 1)}})
        assert user.role == "user" and user.global_permissions == [] and not user.has_admin_access()


STORED_RIGHTS = {
    "superuser": {"role": "superuser", "global_admin": True, "global_permissions": ["VIEW_LOGS"]},
    "global_admin": {"role": "global_admin", "global_admin": True, "global_permissions": []},
    "city_admin": {"role": "city_admin", "global_admin": False, "global_permissions": []},
    "admin": {"role": "admin", "global_admin": False, "global_permissions": ["VIEW_LOGS"]},
    "permissions_only": {"role": "user", "global_admin": False, "global_permissions": ["VIEW_LOGS"]},
    "flag_only": {"role": "user", "global_admin": True, "global_permissions": []},
    "god": {"role": "god", "global_admin": True, "global_permissions": []},
}

# The ways an account is saved.
ACCOUNT_WRITES = {
    "settings_or_admin_edit": lambda user, other: user.save(),
    "password_reset_or_change": lambda user, other: user._change_password("Example-password-for-tests-0123456789-long"),
    "second_factor_added": lambda user, other: (setattr(user, "mfa_enabled", True), user.save()),
    "second_factor_removed": lambda user, other: (setattr(user, "mfa_enabled", False), user.save()),
    "follow": lambda user, other: user.follow_user(other),
    "unfollow": lambda user, other: user.unfollow_user(other),
    "follow_organization": lambda user, other: user.follow_organization(other),
    "unfollow_organization": lambda user, other: user.unfollow_organization(other),
    "follow_recurring": lambda user, other: user.follow_recurring_demo(other),
    "unfollow_recurring": lambda user, other: user.unfollow_recurring_demo(other),
    "ban": lambda user, other: user.ban_user(),
    "unban": lambda user, other: user.unban_user(),
}


@pytest.mark.parametrize("write", ACCOUNT_WRITES)
@pytest.mark.parametrize("held", STORED_RIGHTS)
def test_save_keeps_stored_account_fields(app, db, clean_users, held, write):
    with app.app_context():
        rights = STORED_RIGHTS[held]
        uid = _add(db, "tallentaja", **rights)
        db.users.update_one({"_id": uid}, {"$set": {
            "access_review": {"required": True, "deadline": datetime(2020, 1, 1)}}})
        app.config["ACCESS_REVIEW_ENFORCE"] = True
        user = User.from_db(db.users.find_one({"_id": uid}))
        assert user.access_lapsed and not user.has_admin_access()
        ACCOUNT_WRITES[write](user, ObjectId())
        stored = db.users.find_one({"_id": uid})
        assert {key: stored.get(key) for key in rights} == rights


@pytest.mark.parametrize("lapsed", [False, True])
def test_account_is_judged_by_its_stored_standing(app, db, clean_users, lapsed):
    """An administrator may not touch a higher account, whether or not that account reads as lapsed."""
    from mielenosoitukset_fi.admin.admin_user_bp import compare_user_levels

    with app.app_context():
        actor = User.from_db(db.users.find_one({"_id": _add(db, "toimija", role="admin", global_permissions=["EDIT_USER"])}))
        uid = _add(db, "kohde", role="global_admin", global_admin=True)
        db.users.update_one({"_id": uid}, {"$set": {
            "access_review": {"required": True, "deadline": datetime(2020, 1, 1)}}})
        app.config["ACCESS_REVIEW_ENFORCE"] = lapsed
        target = User.from_db(db.users.find_one({"_id": uid}))
        assert target.access_lapsed is lapsed
        assert not compare_user_levels(actor, target)


def test_protected_and_confirmed_accounts_never_lapse(app, db, clean_users, monkeypatch):
    monkeypatch.setattr(access_review, "utcnow", lambda: STAMP_NOW)
    with app.app_context():
        olivia = _add(db, "olivia", role="global_admin")
        other = _add(db, "toinen", role="global_admin")
        reviewed = _add(db, "tarkistettu", role="admin", global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True, now=STAMP_NOW)
        app.config.update(ACCESS_REVIEW_ENFORCE=True, OVERRIDE_OLIVIA_USER_ID=str(olivia))
        contact = access_review.contact_reply(db, str(reviewed), "keep", "holder", now=STAMP_NOW, via="link")
        assert access_review.confirm(db, [str(reviewed)], decision_id="d1", decision_revision=1, order_id="o1",
                                     actor_id=olivia, review_deadline=access_review._iso(access_review.DEADLINE),
                                     review_reply_at=contact["reply_at"])
        for uid, lapsed in ((olivia, False), (other, True), (reviewed, False)):
            assert access_review.lapsed_doc(db.users.find_one({"_id": uid}), AFTER) is lapsed
        states = {i["username"]: i["state"] for i in access_review.hallinto_list(db, AFTER)}
        assert states == {"olivia": "protected", "toinen": "awaiting_reply", "tarkistettu": "confirmed"}
        # The confirmed account's next deadline is one round on: 1.7.2027, then it is open again near it.
        stored = db.users.find_one({"_id": reviewed})["access_review"]
        assert stored["deadline"] == datetime(2027, 6, 30, 21, 0)
        near = stored["deadline"] - timedelta(days=10)
        assert not access_review.confirmable(db, [str(reviewed)], AFTER)
        assert not access_review.confirmable(db, [str(reviewed)], near)  # Previous answer cannot carry over.


def test_rounds_are_1_1_and_1_7(app):
    nxt = access_review.next_round
    assert nxt(datetime(2026, 11, 22)) == datetime(2026, 12, 31, 22, 0)
    assert nxt(datetime(2026, 12, 31, 22, 0)) == datetime(2027, 6, 30, 21, 0)
    assert nxt(datetime(2027, 6, 30, 21, 0)) == datetime(2027, 12, 31, 22, 0)


def test_reminders_only_on_reminder_days(app, db, clean_users):
    with app.app_context():
        _add(db, "ylla", role="admin", global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True, now=STAMP_NOW)
        app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = True
        day = access_review.DEADLINE - timedelta(days=7)
        assert access_review.send_reminders(db, day, dry_run=True)["queued"] == 0
        assert access_review.send_reminders(db, day, dry_run=False)["queued"] == 1
        access_review.send_reminders(db, day, dry_run=False)
        assert db.email_queue.count_documents({}) == 1  # one mail per person, deadline and day
        assert access_review.send_reminders(db, access_review.DEADLINE - timedelta(days=5), dry_run=False)["queued"] == 0


def test_order_confirms_stamped_accounts_and_refuses_others(orders):
    env = orders
    app, client, db, seeded, person = env[:5]
    a, b = person("aino", role="admin", global_permissions=["VIEW_LOGS"]), person("eero")
    with app.app_context():
        access_review.stamp(db, apply=True)
        assert db.users.find_one({"_id": b}).get("access_review") is None
        reply = access_review.contact_reply(db, str(a), "keep", "holder", via="link")
        item = next(i for i in access_review.hallinto_list(db) if i["id"] == str(a))
        binding = dict(review_deadline=item["deadline"], review_reply_at=reply["reply_at"])
    body, digest = _order("access_review", roster=_roster(a), **binding)
    response, _ = _send(env, body, digest)
    assert response.status_code == 200, response.get_json()
    receipt = response.get_json()
    assert receipt["status"] == "confirmed" and receipt["effective"] == {"roster": _roster(a)}
    assert db.users.find_one({"_id": a})["access_review"]["decision_id"] == "synthetic-order"
    body, digest = _order("access_review", order_id="hallinto-order-0000000000002", roster=_roster(b), **binding)
    response, _ = _send(env, body, digest, key="hallinto-order-0000000000002")
    assert response.get_json().get("status") != "confirmed"
    assert db.users.find_one({"_id": b}).get("access_review") is None


def test_list_reports_removable_roles_and_marks_removed_accounts(app, db, clean_users):
    with app.app_context():
        uid = _add(db, "poistuva", role="admin", global_admin=True, global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True)
        item = access_review.hallinto_list(db)[0]
        assert item["state"] == "open" and item["roles"] == ["admin", "global_admin"]
        db.users.update_one({"_id": uid}, {"$set": {"role": "user", "global_admin": False, "global_permissions": []}})
        item = access_review.hallinto_list(db)[0]
        assert item["state"] == "removed" and item["roles"] == []
        assert not access_review.confirmable(db, [str(uid)])


def test_list_reports_global_admin_for_national_team_access(app, db, clean_users, monkeypatch):
    # A national moderator holds Kansallinen moderaattori through the system team
    # only; the removal list must still offer global_admin for that account.
    monkeypatch.setattr("mielenosoitukset_fi.utils.system_teams.user_team_access",
                        lambda _db, _uid: frozenset({"national"}))
    with app.app_context():
        _add(db, "kansallinen", role="user", global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True)
        assert access_review.hallinto_list(db)[0]["roles"] == ["global_admin"]


def test_contact_is_off_by_default_and_records_one_mail_per_round(app, db, clean_users):
    with app.app_context():
        uid = str(_add(db, "kontakti", role="city_admin", global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        assert access_review.hallinto_list(db)[0]["contact"] is None
        preview = access_review.contact_preview(db, uid)
        assert set(preview) == {"subject", "body"} and "@" not in preview["body"]
        app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = False
        with pytest.raises(access_review.ContactError) as off:
            access_review.contact_send(db, uid, "olivia")
        assert off.value.code == "disabled" and db.email_queue.count_documents({}) == 0
        app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = True
        try:
            contact = access_review.contact_send(db, uid, "olivia")
            assert contact["by"] == "olivia" and contact["reply"] == ""
            assert db.email_queue.count_documents({}) == 1
            with pytest.raises(access_review.ContactError) as twice:
                access_review.contact_send(db, uid, "olivia")
            assert twice.value.code == "already_contacted" and db.email_queue.count_documents({}) == 1
        finally:
            app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = False


def test_contact_reply_by_hand_and_old_rounds_do_not_count(app, db, clean_users):
    with app.app_context():
        uid = str(_add(db, "vastaaja", role="city_admin", global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        with pytest.raises(access_review.ContactError):
            access_review.contact_reply(db, uid, "maybe", "olivia")
        got = access_review.contact_reply(db, uid, "keep", "olivia", "Tarvitsee Tampereella")
        assert got["reply"] == "keep" and got["note"] == "Tarvitsee Tampereella" and got["reply_at"]
        assert access_review.hallinto_list(db)[0]["contact"]["reply"] == "keep"
        # A confirmed account is no longer open and the next round starts clean.
        db.users.update_one({"_id": ObjectId(uid)}, {"$set": {"access_review.deadline": access_review.DEADLINE - timedelta(days=400),
                                                               "access_review.confirmed_at": access_review.DEADLINE - timedelta(days=500)}})
        assert access_review.hallinto_list(db)[0]["contact"] is None
        with pytest.raises(access_review.ContactError) as unknown:
            access_review.contact_preview(db, str(ObjectId()))
        assert unknown.value.code == "not_found"


def test_list_carries_evidence_of_use(app, db, clean_users):
    with app.app_context():
        db.demo_audit_logs.delete_many({})
        uid = _add(db, "aktiivinen", role="city_admin", global_permissions=["VIEW_LOGS"],
                   last_login=datetime(2026, 11, 1, 12, 0))
        _add(db, "hiljainen", role="city_admin", global_permissions=["VIEW_LOGS"])
        access_review.stamp(db, apply=True)
        now = datetime(2026, 11, 22)
        for demo, when, auto in (("d1", datetime(2026, 10, 1), False), ("d1", datetime(2026, 10, 2), False),
                                 ("d2", datetime(2026, 9, 1), False), ("d3", datetime(2026, 9, 2), True),
                                 ("d4", datetime(2025, 1, 1), False)):
            db.demo_audit_logs.insert_one({"demo_id": demo, "user_id": str(uid), "timestamp": when, "automatic": auto})
        rows = {r["username"]: r["evidence"] for r in access_review.hallinto_list(db, now)}
        assert rows["aktiivinen"] == {"last_login": "2026-11-01T12:00:00Z", "last_admin_action": "2026-10-02T00:00:00Z",
                                      "admin_actions_6m": 3, "demos_handled_6m": 2, "cities_handled": []}
        assert rows["hiljainen"]["last_admin_action"] is None and rows["hiljainen"]["admin_actions_6m"] == 0
        db.demo_audit_logs.delete_many({})


def test_contact_reply_takes_a_situation_with_roles_and_date(app, db, clean_users):
    with app.app_context():
        uid = str(_add(db, "tilanne", role="city_admin", global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        bad = [dict(situation="partial"), dict(situation="needs", roles=["city_admin"]), dict(situation="inactive"),
               dict(situation="inactive", until="2020-01-01"), dict(situation="needs", until="2027-01-01"),
               dict(situation="nonsense"), dict(situation="give_up", reply="keep"), dict(situation="partial", roles=["a|b"])]
        for kwargs in bad:
            with pytest.raises(access_review.ContactError) as err:
                access_review.contact_reply(db, uid, kwargs.pop("reply", None), "olivia", **kwargs)
            assert err.value.status == 400, kwargs
        got = access_review.contact_reply(db, uid, None, "olivia", "vain Tampere", situation="partial", roles=["city_admin"])
        assert (got["reply"], got["situation"], got["roles"], got["until"]) == ("keep", "partial", ["city_admin"], "")
        until = (datetime.utcnow() + timedelta(days=60)).strftime("%Y-%m-%d")
        got = access_review.contact_reply(db, uid, None, "olivia", situation="inactive", until=until)
        assert (got["reply"], got["situation"], got["until"], got["roles"]) == ("drop", "inactive", until, [])
        assert access_review.hallinto_list(db)[0]["contact"]["situation"] == "inactive"
        with pytest.raises(access_review.ContactError, match="already_answered"):
            access_review.contact_reply(db, uid, "none", "olivia")


def _send_enabled(app, db, uid):
    app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = True
    try:
        return access_review.contact_send(db, uid, "olivia")
    finally:
        app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = False


def test_mail_carries_reply_to_and_a_signed_link_that_records_the_answer(app, db, clean_users):
    with app.app_context():
        uid = str(_add(db, "linkki", role="city_admin", global_admin=True, global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        _send_enabled(app, db, uid)
        mail = db.email_queue.find_one({})
        assert mail["extra_headers"]["Reply-To"] == "hallinto@mielenosoitukset.fi"
        assert "/ylla-vastaus/" in mail["body"] and "[henkilökohtainen" not in mail["body"]
        token = mail["body"].split("/ylla-vastaus/")[1].split()[0]
        client = app.test_client()
        page = client.get(f"/ylla-vastaus/{token}")
        assert page.status_code == 200 and "Cache-Control" in page.headers and "no-store" in page.headers["Cache-Control"]
        assert access_review.hallinto_list(db)[0]["contact"]["reply"] == ""  # opening the page records nothing
        bad = client.post(f"/ylla-vastaus/{token}", data={"situation": "partial"})
        assert bad.status_code == 400
        ok = client.post(f"/ylla-vastaus/{token}", data={"situation": "partial", "roles": ["city_admin", "god"], "note": "vain kaupunki"})
        assert ok.status_code == 200
        contact = access_review.hallinto_list(db)[0]["contact"]
        assert (contact["reply"], contact["situation"], contact["roles"], contact["via"]) == ("keep", "partial", ["city_admin"], "link")
        assert contact["by"] == "olivia" and contact["note"] == "vain kaupunki"  # the mailer stays the contact's author
        assert client.get("/ylla-vastaus/not-a-token").status_code == 404
        assert client.get(f"/ylla-vastaus/{token[:-3]}abc").status_code == 404


def test_link_dies_with_the_round_and_followup_mails_once(app, db, clean_users):
    with app.app_context():
        uid = str(_add(db, "myohassa", role="city_admin", global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        with pytest.raises(access_review.ContactError) as early:
            access_review.contact_followup(db, uid, "olivia")
        assert early.value.code == "disabled"
        app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = True
        try:
            with pytest.raises(access_review.ContactError) as none_yet:
                access_review.contact_followup(db, uid, "olivia")
            assert none_yet.value.code == "not_contacted"
            access_review.contact_send(db, uid, "olivia")
            access_review.contact_followup(db, uid, "olivia")
            assert db.email_queue.count_documents({}) == 2
            with pytest.raises(access_review.ContactError) as twice:
                access_review.contact_followup(db, uid, "olivia")
            assert twice.value.code == "already_followed_up"
            token = access_review.reply_token(db.users.find_one({"_id": ObjectId(uid)}))
            assert access_review.reply_doc(db, token) is not None
            # The next round's deadline makes the old token useless.
            db.users.update_one({"_id": ObjectId(uid)}, {"$set": {"access_review.deadline": access_review.DEADLINE + timedelta(days=180)}})
            assert access_review.reply_doc(db, token) is None
        finally:
            app.config["ACCESS_REVIEW_CONTACT_ENABLED"] = False


def test_timely_reply_survives_deadline_and_later_edits(app, db, clean_users, monkeypatch):
    with app.app_context():
        monkeypatch.setitem(app.config, "ACCESS_REVIEW_ENFORCE", True)
        uid = _add(db, "ajoissa", role="city_admin")
        access_review.stamp(db, apply=True, now=STAMP_NOW)
        reply = access_review.contact_reply(db, str(uid), "keep", "self", via="link",
                                              now=access_review.DEADLINE - timedelta(milliseconds=1))
        doc = db.users.find_one({"_id": uid})
        assert not access_review.lapsed_doc(doc, AFTER)
        assert not access_review.needs_reply(doc, AFTER, db=db)
        with pytest.raises(access_review.ContactError, match="already_answered"):
            access_review.contact_reply(db, str(uid), "drop", "reviewer", now=AFTER)
        assert access_review.hallinto_list(db, AFTER)[0]["state"] == "open"
        old = dict(review_deadline=access_review._iso(access_review.DEADLINE),
                   review_reply_at=reply["reply_at"])
        assert access_review.confirmable(db, [str(uid)], AFTER, **old)
        assert not access_review.confirmable(db, [str(uid)], AFTER, reactivation_group_id=access_review.OT_GROUP_ID, **old)
        access_review.contact_reply(db, str(uid), "drop", "self", via="link", now=AFTER)
        assert not access_review.lapsed_doc(db.users.find_one({"_id": uid}), AFTER)
        assert not access_review.confirmable(db, [str(uid)], AFTER, **old)


def test_late_answer_requires_ot_for_the_same_round_and_reply(orders, monkeypatch):
    app, _, db, seeded, person = orders[:5]
    uid = person("myohassa", role="admin", global_permissions=["VIEW_LOGS"])
    roster = _roster(uid)
    with app.app_context():
        monkeypatch.setitem(app.config, "ACCESS_REVIEW_ENFORCE", True)
        monkeypatch.setattr(access_review, "utcnow", lambda: AFTER)
        monkeypatch.setitem(app.config, "ACCESS_REVIEW_PROTECTED", str(seeded["admin_id"]))
        access_review.stamp(db, apply=True, now=STAMP_NOW)
        def holder():
            return db.users.find_one({"_id": uid})

        def state():
            return next(i["state"] for i in access_review.hallinto_list(db) if i["id"] == str(uid))

        assert state() == "awaiting_reply"
        access_review.contact_reply(db, str(uid), None, "reviewer", situation="unreachable")
        assert access_review.needs_reply(holder(), db=db)
        with pytest.raises(access_review.ContactError, match="holder_required"):
            access_review.contact_reply(db, str(uid), "keep", "reviewer")
        data = dict(review_deadline=access_review._iso(access_review.DEADLINE),
                    reactivation_group_id=access_review.OT_GROUP_ID)
        for situation in ("give_up", "partial", "needs"):
            result = access_review.contact_reply(db, str(uid), None, "holder", situation=situation,
                                                roles=["admin"] if situation == "partial" else [], via="login")
            assert not access_review.needs_reply(holder(), db=db)
            assert access_review.lapsed_doc(holder())
            assert holder()["global_permissions"] == ["VIEW_LOGS"]
            if situation != "needs":
                assert not access_review.confirmable(db, roster, review_reply_at=result["reply_at"], **data)
        assert state() == "awaiting_ot"
        data["review_reply_at"] = result["reply_at"]
        assert access_review.confirmable(db, roster, **data)
        for change in ({"review_deadline": "2025-12-31T22:00:00Z"}, {"review_reply_at": "2026-01-01T00:00:00Z"},
                       {"reactivation_group_id": "different"}, {"reactivation_group_id": None}):
            assert not access_review.confirmable(db, roster, **{**data, **change})
        with pytest.raises(access_review.ContactError, match="stale_reply"):
            access_review.contact_reply(db, str(uid), "drop", "holder", via="login",
                                        expected_round=access_review.DEADLINE, expected_reply_at=None)

        # A signed ordinary order still cannot reactivate a late respondent.
        ordinary = {k: v for k, v in data.items() if k != "reactivation_group_id"}
        key = "hallinto-order-0000000000004"
        wrong, digest = _order("access_review", order_id=key, roster=roster, **ordinary)
        response, _ = _send(orders, wrong, digest, key=key)
        assert response.get_json().get("code") == "unsupported_scope", response.get_json()
        assert access_review.lapsed_doc(holder())

    order, digest = _order("access_review", roster=roster, **data)
    verifier = _verifier(app, seeded["admin_id"])
    fields = {k: v for k, v in order.items() if k != "authority_attestation"}
    query = {"r": _terms(fields), "state": STATE}
    assert verifier.get("/admin/hallinto/approve", query_string=query).status_code == 200
    response, _ = _send(orders, order, digest)
    assert response.get_json()["status"] == "confirmed", response.get_json()
    assert holder()["access_review"]["order_id"] == ORDER
    assert holder()["access_review"]["reactivation_group_id"] == access_review.OT_GROUP_ID
    with app.app_context():
        assert not access_review.lapsed_doc(holder())
        assert state() == "confirmed"
    assert verifier.get("/admin/hallinto/approve", query_string=query).status_code == 409


def test_hand_partial_can_request_one_confirmation_link(app, db, clean_users, monkeypatch):
    with app.app_context():
        monkeypatch.setitem(app.config, "ACCESS_REVIEW_CONTACT_ENABLED", True)
        uid = str(_add(db, "rajaus", role="city_admin", global_permissions=["VIEW_LOGS"]))
        access_review.stamp(db, apply=True)
        reply = access_review.contact_reply(db, uid, "keep", "ot", situation="partial", roles=["city_admin"])
        assert access_review.send_reminders(db, dry_run=False)["queued"] == 0
        sent = access_review.contact_followup(db, uid, "ot")
        assert sent["reply_at"] == reply["reply_at"] and sent["situation"] == "partial"
        assert db.email_queue.find_one()["subject"] == "Tarkista jäljellä olevat ylläpito-oikeutesi"
        with pytest.raises(access_review.ContactError, match="already_followed_up"):
            access_review.contact_followup(db, uid, "ot")

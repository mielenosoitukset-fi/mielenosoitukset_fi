"""Direct tests for the organisation suggestion notice (utils/org_notice.py).

The database, the mailer and the functions imported from admin.org_outreach and
utils.access_review are small stand-ins, so nothing is stored or sent.
"""

import sys
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
from types import ModuleType

from mielenosoitukset_fi.utils import org_notice

ADDRESS = "contact@example.invalid"
OPEN_STATUSES = ("received", "verifying", "in_review", "needs_info")


@contextmanager
def _stand_ins(refusal=None, under_cap=True):
    """Replace the modules that org_notice imports inside its functions."""
    rate_calls = []

    def _under_rate(db, name, bucket, limit, ttl):
        rate_calls.append((name, bucket, limit, ttl))
        return under_cap

    outreach = ModuleType("mielenosoitukset_fi.admin.org_outreach")
    outreach.check_address = lambda db, address: refusal
    outreach.address_hash = lambda address: "made-up-hash"
    outreach._under_rate = _under_rate
    access = ModuleType("mielenosoitukset_fi.utils.access_review")
    access.reply_to = lambda: "replies@example.invalid"

    fakes = {module.__name__: module for module in (outreach, access)}
    saved = {name: sys.modules.get(name) for name in fakes}
    sys.modules.update(fakes)
    try:
        yield rate_calls
    finally:
        for name, module in saved.items():
            if module is None:
                del sys.modules[name]
            else:
                sys.modules[name] = module


def _parent(doc, path):
    *parents, key = path.split(".")
    for part in parents:
        doc = doc.setdefault(part, {})
    return doc, key


def _matches(doc, query):
    for path, wanted in query.items():
        value, found = doc, True
        for part in path.split("."):
            found = isinstance(value, dict) and part in value
            value = value[part] if found else None
            if not found:
                break
        if isinstance(wanted, dict) and "$exists" in wanted:
            if found != wanted["$exists"]:
                return False
        elif isinstance(wanted, dict) and "$in" in wanted:
            if value not in wanted["$in"]:
                return False
        elif value != wanted:
            return False
    return True


class _Requests:
    def __init__(self, *rows):
        self.rows = [deepcopy(row) for row in rows]

    def _first(self, query):
        return next((row for row in self.rows if _matches(row, query)), None)

    def find_one(self, query, projection=None):
        return deepcopy(self._first(query))

    def update_one(self, query, update):
        row = self._first(query)
        if row is None:
            return
        for path, value in update.get("$set", {}).items():
            target, key = _parent(row, path)
            target[key] = deepcopy(value)
        for path in update.get("$unset", {}):
            target, key = _parent(row, path)
            target.pop(key, None)
        for path, value in update.get("$push", {}).items():
            target, key = _parent(row, path)
            target.setdefault(key, []).append(deepcopy(value))

    def find_one_and_update(self, query, update, projection=None, return_document=False):
        row = self._first(query)
        if row is None:
            return None
        before = deepcopy(row)
        self.update_one(query, update)
        return deepcopy(row) if return_document else before


class _Db:
    def __init__(self, *rows):
        self.organization_requests = _Requests(*rows)


class _Mailer:
    def __init__(self, fails=False):
        self.fails = fails
        self.mails = []

    def queue_email(self, **kwargs):
        if self.fails:
            raise RuntimeError("queue unavailable")
        self.mails.append(kwargs)


def _row(**changes):
    row = {"_id": "request-1", "status": "received", "represents": False,
           "organization": {"name": "Example Association", "email": ADDRESS}}
    row.update(changes)
    return row


# 1. eligible

def test_eligible_accepts_a_suggestion_with_an_address_in_each_open_status():
    for status in OPEN_STATUSES:
        assert org_notice.eligible(_row(status=status)) is True


def test_eligible_rejects_other_kinds_missing_address_and_other_statuses():
    assert org_notice.eligible(_row(kind="access_recovery")) is False
    assert org_notice.eligible(_row(represents=True)) is False
    assert org_notice.eligible(_row(organization={"name": "Example Association"})) is False
    assert org_notice.eligible(_row(organization={"email": ""})) is False
    assert org_notice.eligible(_row(organization=None)) is False
    for status in ("approved", "rejected", "made-up-status", None):
        assert org_notice.eligible(_row(status=status)) is False


# 2. view

def test_view_gives_the_dates_and_never_the_address():
    row = _row(notice={"sent_at": datetime(2030, 12, 28, 23, 30), "address_hash": "made-up-hash",
                       "objected_at": datetime(2030, 12, 30, 8, 0)})
    shown = org_notice.view(row, True)
    assert shown == {"required": True, "sent_on": "2030-12-28", "ends_on": "2031-01-04",
                     "objected_on": "2030-12-30"}
    assert ADDRESS not in str(shown)


def test_view_before_and_after_sending_with_the_switch_on_and_off():
    empty = {"sent_on": None, "ends_on": None, "objected_on": None}
    assert org_notice.view(_row(), True) == {"required": True, **empty}
    assert org_notice.view(_row(represents=True), True) == {"required": False, **empty}
    # A sent notice stays visible after the switch is off and the request is closed.
    sent = _row(status="approved", notice={"sent_at": datetime(2030, 3, 1, 12, 0)})
    assert org_notice.view(sent, False) == {"required": True, "sent_on": "2030-03-01",
                                            "ends_on": "2030-03-08", "objected_on": None}


# 3. send refusals and repeats

def _assert_refused(row, request_id, failure, **stand_ins):
    db, mailer = _Db(row), _Mailer()
    with _stand_ins(**stand_ins):
        assert org_notice.send(db, request_id, "actor-1", mailer) == (None, failure)
    assert mailer.mails == []
    assert db.organization_requests.rows == [row]


def test_send_returns_not_found_for_an_unknown_request():
    _assert_refused(_row(), "unknown", ("not_found", 404))


def test_send_returns_not_eligible():
    _assert_refused(_row(status="approved"), "request-1", ("not_eligible", 409))


def test_send_returns_address_not_usable():
    for reason in ("invalid_address", "suppressed"):
        _assert_refused(_row(), "request-1", ("address_not_usable", 409), refusal=reason)


def test_send_returns_limit_when_the_site_cap_is_full():
    _assert_refused(_row(), "request-1", ("limit", 429), under_cap=False)


def test_send_second_call_sends_nothing_and_uses_no_quota():
    db, mailer = _Db(_row()), _Mailer()
    with _stand_ins() as rate_calls:
        first, _ = org_notice.send(db, "request-1", "actor-1", mailer)
        second, failure = org_notice.send(db, "request-1", "actor-2", mailer)
    assert failure is None and second == first
    assert len(mailer.mails) == 1
    assert len(rate_calls) == 1
    name, _bucket, limit, ttl = rate_calls[0]
    assert (name, limit, ttl) == ("notice", org_notice.SITE_PER_DAY, timedelta(days=2))


def test_send_that_loses_a_concurrent_reservation_sends_nothing():
    class _Raced(_Requests):
        def find_one_and_update(self, query, update, projection=None, return_document=False):
            # Another call records its notice between the read and this write.
            self.rows[0]["notice"] = {"sent_at": datetime(2030, 1, 1), "sent_by": "actor-other"}
            return super().find_one_and_update(query, update, projection, return_document)

    db, mailer = _Db(), _Mailer()
    db.organization_requests = _Raced(_row())
    with _stand_ins():
        row, failure = org_notice.send(db, "request-1", "actor-1", mailer)
    assert failure is None and row["notice"]["sent_by"] == "actor-other"
    assert mailer.mails == []


# 4. successful and failed queueing

def test_send_records_the_hash_and_queues_one_mail_with_the_end_date():
    db, mailer = _Db(_row()), _Mailer()
    with _stand_ins():
        row, failure = org_notice.send(db, "request-1", "actor-1", mailer)
    assert failure is None
    stored = db.organization_requests.rows[0]
    assert row == stored
    sent_at = stored["notice"]["sent_at"]
    assert stored["notice"] == {"sent_at": sent_at, "sent_by": "actor-1", "address_hash": "made-up-hash"}
    assert stored["history"] == [{"status": "received", "at": sent_at, "by": "actor-1", "notice": "sent"}]
    assert ADDRESS not in str(stored["notice"]) + str(stored["history"])

    assert len(mailer.mails) == 1
    mail = mailer.mails[0]
    ends = sent_at.date() + timedelta(days=7)
    end_text = f"{ends.day}.{ends.month}.{ends.year}"
    assert mail["template_name"] == "org_objection_notice.html"
    assert mail["subject"] == org_notice.SUBJECT
    assert mail["recipients"] == [ADDRESS]
    assert mail["context"] == {"organization_name": "Example Association", "ends_on": end_text,
                               "reply_to": "replies@example.invalid"}
    assert end_text in mail["plain_body"]


def test_send_removes_the_notice_when_the_mailer_raises_and_can_be_retried():
    db = _Db(_row())
    with _stand_ins():
        result = org_notice.send(db, "request-1", "actor-1", _Mailer(fails=True))
        assert result == (None, ("mail_failed", 503))
        assert "notice" not in db.organization_requests.rows[0]

        mailer = _Mailer()
        _, failure = org_notice.send(db, "request-1", "actor-1", mailer)
    assert failure is None and len(mailer.mails) == 1
    assert "notice" in db.organization_requests.rows[0]


# 5. record_objection

def _noticed(**changes):
    return _row(notice={"sent_at": datetime(2030, 1, 1)}, **changes)


def test_record_objection_records_once_and_keeps_the_first_record_on_repeat():
    db = _Db(_noticed())
    first, failure = org_notice.record_objection(db, "request-1", "actor-1", True)
    assert failure is None
    assert first["notice"]["objected_by"] == "actor-1" and first["notice"]["objected_at"]
    second, failure = org_notice.record_objection(db, "request-1", "actor-2", True)
    assert failure is None and second == first
    assert db.organization_requests.rows == [first]


def test_record_objection_clears_and_a_repeated_clear_is_harmless():
    db = _Db(_noticed())
    org_notice.record_objection(db, "request-1", "actor-1", True)
    for _ in range(2):
        row, failure = org_notice.record_objection(db, "request-1", "actor-2", False)
        assert failure is None
        assert row["notice"] == {"sent_at": datetime(2030, 1, 1)}
    assert db.organization_requests.rows == [row]


def test_record_objection_returns_not_found_or_no_notice():
    for received in (True, False):
        db = _Db(_row())
        assert org_notice.record_objection(db, "unknown", "actor-1", received) == (None, ("not_found", 404))
        assert org_notice.record_objection(db, "request-1", "actor-1", received) == (None, ("no_notice", 409))
        assert db.organization_requests.rows == [_row()]


def test_record_objection_returns_no_notice_for_a_new_objection_on_a_closed_request():
    db = _Db(_noticed(status="approved"))
    assert org_notice.record_objection(db, "request-1", "actor-1", True) == (None, ("no_notice", 409))
    assert db.organization_requests.rows == [_noticed(status="approved")]

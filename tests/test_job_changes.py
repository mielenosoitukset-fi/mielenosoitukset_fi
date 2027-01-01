"""Background job runs record what they changed, in full, without secrets."""

from datetime import datetime, timezone
from types import SimpleNamespace

from bson import ObjectId

from mielenosoitukset_fi.utils import job_changes
from mielenosoitukset_fi.utils.audit_trail import REDACTED, AuditCommandListener, audit_scope


class _Store:
    """In-memory sink: documents by collection, plus what was written."""

    def __init__(self, docs=None):
        self.docs = docs or {}
        self.events = []
        self.changes = []

    def write(self, db_name, event):
        self.events.append(event)

    def write_job_change(self, db_name, change):
        self.changes.append(change)

    def read_docs(self, db_name, collection, flt, limit):
        rows = list(self.docs.get(collection, []))
        ids = flt.get("_id")
        if isinstance(ids, dict):
            rows = [r for r in rows if r["_id"] in ids["$in"]]
        elif ids is not None:
            rows = [r for r in rows if r["_id"] == ids]
        elif flt:
            rows = [r for r in rows if all(r.get(k) == v for k, v in flt.items())]
        return [dict(r) for r in rows[:limit]]


def _run(listener, store, name, command, reply, mutate=None):
    ev = SimpleNamespace(command_name=name, command=command, database_name="db", request_id=1,
                         connection_id=("h", 1))
    listener.started(ev)
    if mutate:
        mutate()
    listener.succeeded(SimpleNamespace(command_name=name, reply=reply, request_id=1,
                                       connection_id=("h", 1), duration_micros=1))


def test_update_records_before_and_after_for_every_changed_field():
    doc_id = ObjectId()
    store = _Store({"demonstrations": [{"_id": doc_id, "title": "A", "hide": False, "city": "Espoo"}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["demonstrations"][0].update(hide=True, updated_at=datetime.now(timezone.utc))

    with audit_scope("job", "hide_past", run_id="r1", triggered_by="scheduler"):
        _run(listener, store, "update",
             {"update": "demonstrations", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"hide": True}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    (change,) = store.changes
    assert change["job_key"] == "hide_past" and change["run_id"] == "r1"
    assert change["collection"] == "demonstrations" and change["op"] == "update"
    (doc,) = change["docs"]
    assert doc["id"] == doc_id and doc["kind"] == "update"
    # Only the field that really changed; the timestamp bookkeeping is left out.
    assert doc["fields"] == [{"field": "hide", "before": False, "after": True}]
    assert "_before" not in store.events[0] and "job_only" not in store.events[0]


def test_personal_secret_and_network_values_never_reach_the_kept_log():
    doc_id = ObjectId()
    store = _Store({"users": [{"_id": doc_id, "email": "a@example.org", "displayname": "x",
                               "password_hash": "$2b$12$abc", "note": "write to b@example.org",
                               "last_ip": "10.0.0.1", "role": "user"}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["users"][0].update(email="", displayname="", password_hash="", note="b@example.org",
                                      last_ip="", role="deleted")

    with audit_scope("job", "purge_inactive_accounts", run_id="r2"):
        _run(listener, store, "update",
             {"update": "users", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"role": "deleted"}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    text = str(store.changes)
    for leak in ("a@example.org", "b@example.org", "$2b$12$abc", "10.0.0.1"):
        assert leak not in text
    fields = {f["field"]: f for f in store.changes[0]["docs"][0]["fields"]}
    assert fields["email"]["before"] == job_changes.PERSONAL
    assert fields["password_hash"]["before"] == REDACTED
    assert fields["note"]["before"].startswith("[teksti, ")
    assert fields["role"] == {"field": "role", "before": "user", "after": "deleted"}


def test_insert_and_delete_list_the_document():
    store = _Store()
    listener = AuditCommandListener(sink=store)
    new_id = ObjectId()
    store.docs["cases"] = [{"_id": new_id, "status": "open", "kind": "demo"}]
    with audit_scope("job", "deliver_case_notices", run_id="r3"):
        _run(listener, store, "insert", {"insert": "cases", "documents": [{"_id": new_id, "status": "open"}]},
             {"ok": 1, "n": 1})
    (change,) = store.changes
    assert change["op"] == "insert" and change["docs"][0]["kind"] == "create"
    assert {"field": "status", "after": "open"} in change["docs"][0]["fields"]

    store2 = _Store({"cases": [{"_id": new_id, "status": "closed"}]})
    listener2 = AuditCommandListener(sink=store2)
    with audit_scope("job", "auto_close_cases", run_id="r4"):
        _run(listener2, store2, "delete", {"delete": "cases", "deletes": [{"q": {"_id": new_id}, "limit": 1}]},
             {"ok": 1, "n": 1}, lambda: store2.docs["cases"].clear())
    doc = store2.changes[0]["docs"][0]
    assert doc["kind"] == "delete" and doc["fields"] == [{"field": "status", "before": "closed"}]


def test_inserts_into_append_only_logs_are_recorded_for_jobs_only():
    store = _Store()
    listener = AuditCommandListener(sink=store)
    cmd = {"insert": "admin_logs", "documents": [{"_id": ObjectId(), "event": "x"}]}
    _run(listener, store, "insert", cmd, {"ok": 1, "n": 1})
    assert store.events == [] and store.changes == []
    with audit_scope("job", "repeat_main", run_id="r5"):
        _run(listener, store, "insert", cmd, {"ok": 1, "n": 1})
    assert store.events == []  # not duplicated into audit_events
    assert store.changes and store.changes[0]["collection"] == "admin_logs"


def test_job_bookkeeping_and_non_job_writes_are_not_job_changes():
    store = _Store()
    listener = AuditCommandListener(sink=store)
    with audit_scope("job", "x", run_id="r6"):
        _run(listener, store, "insert", {"insert": "background_job_runs", "documents": [{"_id": 1}]},
             {"ok": 1, "n": 1})
    _run(listener, store, "insert", {"insert": "cases", "documents": [{"_id": 1}]}, {"ok": 1, "n": 1})
    assert store.changes == []


def test_large_updates_keep_the_first_documents_and_say_so():
    rows = [{"_id": i, "v": 0} for i in range(job_changes.DOC_CAP + 20)]
    store = _Store({"things": rows})
    listener = AuditCommandListener(sink=store)

    def mutate():
        for r in store.docs["things"]:
            r["v"] = 1

    with audit_scope("job", "x", run_id="r7"):
        _run(listener, store, "update",
             {"update": "things", "updates": [{"q": {"v": 0}, "u": {"$set": {"v": 1}}, "multi": True}]},
             {"ok": 1, "n": len(rows), "nModified": len(rows)}, mutate)
    change = store.changes[0]
    assert len(change["docs"]) == job_changes.DOC_CAP and change["docs_truncated"] is True


def test_command_bodies_and_nested_lists_are_scrubbed_too():
    doc_id = ObjectId()
    store = _Store({"cases": [{"_id": doc_id, "status": "open"}]})
    listener = AuditCommandListener(sink=store)
    cmd = {"update": "cases", "updates": [{
        "q": {"_id": doc_id},
        "u": {"$set": {"reporter_email": "r@example.org", "status": "closed",
                       "participants": [{"name": "Matti Meikäläinen", "phone": "040 123 4567"}],
                       "note": "soita 040 123 4567 tai +358 40 123 4567"}}}]}
    with audit_scope("job", "auto_close_cases", run_id="r8"):
        _run(listener, store, "update", cmd, {"ok": 1, "n": 1, "nModified": 1},
             lambda: store.docs["cases"][0].update(status="closed"))
    text = str(store.changes)
    for leak in ("r@example.org", "Matti", "040 123 4567", "+358 40 123 4567"):
        assert leak not in text, leak
    setop = store.changes[0]["change"][0]["$set"]
    assert setop["status"] == "closed" and setop["reporter_email"] == job_changes.PERSONAL


def test_insert_command_body_hides_contact_details_and_keeps_dates():
    store = _Store()
    listener = AuditCommandListener(sink=store)
    doc = {"_id": ObjectId(), "email": "a@example.org", "name": "Liisa", "note": "2026-12-20 12:00 klo"}
    with audit_scope("job", "x", run_id="r9"):
        _run(listener, store, "insert", {"insert": "tickets", "documents": [doc]}, {"ok": 1, "n": 1})
    body = store.changes[0]["change"][0]
    assert body["email"] == job_changes.PERSONAL and body["name"] == job_changes.PERSONAL
    assert body["note"] == "[teksti, 20 merkkiä]"  # free text is reduced to its length


def test_document_diff_scrubs_nested_lists_and_free_text_and_credential_collections():
    doc_id = ObjectId()
    body = "Pitkä vapaa teksti, jossa voi olla mitä tahansa henkilön omia tietoja ja muuta."
    store = _Store({
        "reports": [{"_id": doc_id, "body": body, "status": "open",
                     "participants": [{"name": "Matti", "city": "Turku"}]}],
        "magic_links": [{"_id": "l1", "link": "https://x/t/abc123", "used": False, "user_id": doc_id}],
    })
    listener = AuditCommandListener(sink=store)
    with audit_scope("job", "purge_personal_logs", run_id="r10"):
        _run(listener, store, "delete", {"delete": "reports", "deletes": [{"q": {"_id": doc_id}, "limit": 1}]},
             {"ok": 1, "n": 1}, lambda: store.docs["reports"].clear())
        _run(listener, store, "delete", {"delete": "magic_links", "deletes": [{"q": {"_id": "l1"}, "limit": 1}]},
             {"ok": 1, "n": 1}, lambda: store.docs["magic_links"].clear())
    text = str(store.changes)
    for leak in ("Matti", "vapaa teksti", "abc123"):
        assert leak not in text, leak
    fields = {f["field"]: f for f in store.changes[0]["docs"][0]["fields"]}
    assert fields["body"]["before"].startswith("[teksti, ")
    assert fields["status"]["before"] == "open"
    link_fields = {f["field"]: f for f in store.changes[1]["docs"][0]["fields"]}
    assert link_fields["link"]["before"] == REDACTED and link_fields["used"]["before"] is False


def test_bulk_with_many_statements_says_it_is_incomplete():
    docs = [{"_id": i, "v": 0} for i in range(10)]
    store = _Store({"things": docs})
    listener = AuditCommandListener(sink=store)
    updates = [{"q": {"_id": i}, "u": {"$set": {"v": 1}}} for i in range(10)]
    with audit_scope("job", "x", run_id="r11"):
        _run(listener, store, "update", {"update": "things", "updates": updates},
             {"ok": 1, "n": 10, "nModified": 10})
    change = store.changes[0]
    assert change["docs_truncated"] is True and change["docs_known"] is False


def test_delete_one_with_many_matches_records_only_the_document_that_went():
    rows = [{"_id": i, "status": "expired"} for i in range(5)]
    store = _Store({"things": rows})
    listener = AuditCommandListener(sink=store)

    def mutate():
        del store.docs["things"][0]  # delete_one took the first match only

    with audit_scope("job", "x", run_id="r12"):
        _run(listener, store, "delete",
             {"delete": "things", "deletes": [{"q": {"status": "expired"}, "limit": 1}]},
             {"ok": 1, "n": 1}, mutate)
    (change,) = store.changes
    assert [d["id"] for d in change["docs"]] == [0]
    assert change["docs_truncated"] is False


def test_failed_write_attributes_no_documents():
    store = _Store({"things": [{"_id": 1, "status": "a"}]})
    listener = AuditCommandListener(sink=store)
    with audit_scope("job", "x", run_id="r13"):
        _run(listener, store, "delete", {"delete": "things", "deletes": [{"q": {"_id": 1}, "limit": 1}]},
             {"ok": 1, "n": 0, "writeErrors": [{"code": 11000}]})
    (change,) = store.changes
    assert change["docs"] == [] and change["docs_known"] is False


def test_numbers_and_dates_under_personal_keys_are_hidden_and_long_lists_capped():
    doc_id = ObjectId()
    store = _Store({"people": [{"_id": doc_id, "phone": 401234567, "birth_date": datetime(1990, 1, 1),
                                "age": 33, "tags": list(range(200))}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["people"][0].update(phone=0, birth_date=None, age=34, tags=list(range(201)))

    with audit_scope("job", "x", run_id="r14"):
        _run(listener, store, "update",
             {"update": "people", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"age": 34}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    fields = {f["field"]: f for f in store.changes[0]["docs"][0]["fields"]}
    assert fields["phone"]["before"] == job_changes.PERSONAL
    assert fields["birth_date"]["before"] == job_changes.PERSONAL
    assert fields["age"] == {"field": "age", "before": 33, "after": 34}
    assert len(fields["tags"]["before"]) == job_changes.MAX_LIST + 1


def test_numeric_secrets_are_redacted_but_timestamps_and_counters_stay():
    doc_id = ObjectId()
    expires = datetime(2026, 12, 31, tzinfo=timezone.utc)
    store = _Store({
        "users": [{"_id": doc_id, "otp": 123456, "pin": 4242, "api_key": 99887766, "login_count": 3}],
        "magic_links": [{"_id": "m", "pin": 4242, "serial": 777, "tries": 1, "expires_at": expires,
                         "used": False}],
    })
    listener = AuditCommandListener(sink=store)

    def mutate_user():
        store.docs["users"][0].update(otp=654321, pin=1111, api_key=11223344, login_count=4)

    def mutate_link():
        store.docs["magic_links"][0].update(pin=1, serial=778, tries=2, used=True,
                                            expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc))

    with audit_scope("job", "x", run_id="r15"):
        _run(listener, store, "update",
             {"update": "users", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"login_count": 4}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate_user)
        _run(listener, store, "update",
             {"update": "magic_links", "updates": [{"q": {"_id": "m"}, "u": {"$set": {"used": True}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate_link)
    users = {f["field"]: f for f in store.changes[0]["docs"][0]["fields"]}
    for name in ("otp", "pin", "api_key"):
        assert users[name] == {"field": name, "before": REDACTED, "after": REDACTED}
    assert users["login_count"] == {"field": "login_count", "before": 3, "after": 4}
    links = {f["field"]: f for f in store.changes[1]["docs"][0]["fields"]}
    assert links["pin"]["before"] == REDACTED and links["serial"]["before"] == REDACTED
    assert links["tries"] == {"field": "tries", "before": 1, "after": 2}
    assert links["expires_at"]["before"] == expires  # timestamps stay in credential collections
    assert links["used"] == {"field": "used", "before": False, "after": True}
    text = str(store.changes)
    for leak in ("123456", "4242", "99887766", "777"):
        assert leak not in text, leak


def test_kill_switch_skips_the_reads_but_keeps_the_audit_event(monkeypatch):
    monkeypatch.setenv("JOB_CHANGE_CAPTURE_DISABLED", "1")
    doc_id = ObjectId()
    store = _Store({"things": [{"_id": doc_id, "v": 0}]})
    listener = AuditCommandListener(sink=store)
    with audit_scope("job", "x", run_id="r16"):
        _run(listener, store, "update",
             {"update": "things", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"v": 1}}}]},
             {"ok": 1, "n": 1, "nModified": 1})
    assert len(store.events) == 1
    assert store.changes[0]["docs"] == []


def test_record_is_cut_to_fit_the_size_cap(monkeypatch):
    monkeypatch.setattr(job_changes, "MAX_DOCS_BYTES", 500)
    docs = [{"id": i, "kind": "update", "fields": [{"field": "status", "after": "x" * 30}] * 5} for i in range(20)]
    kept, truncated = job_changes._fit_size(docs, False)
    assert truncated is True and 0 < len(kept) < len(docs)


def test_raw_before_images_never_reach_audit_events_on_failure():
    doc_id = ObjectId()
    store = _Store({"users": [{"_id": doc_id, "email": "secret@example.org"}]})
    listener = AuditCommandListener(sink=store)
    ev = SimpleNamespace(command_name="update", database_name="db", request_id=7, connection_id=("h", 1),
                         command={"update": "users", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"x": 1}}}]})
    with audit_scope("job", "x", run_id="r17"):
        listener.started(ev)
        listener.failed(SimpleNamespace(command_name="update", failure={"code": 11000}, request_id=7,
                                        connection_id=("h", 1), duration_micros=1))
    assert store.events and "_before" not in store.events[0] and "secret@example.org" not in str(store.events)


def test_updates_that_only_move_bookkeeping_leave_no_record():
    doc_id = ObjectId()
    store = _Store({"demonstrations": [{"_id": doc_id, "organizers": [{"name": "A"}], "updated_at": 1}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["demonstrations"][0]["updated_at"] = 2

    with audit_scope("job", "update_main", run_id="r18"):
        _run(listener, store, "update",
             {"update": "demonstrations", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {
                 "organizers": [{"name": "A"}], "updated_at": 2}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    assert store.changes == []
    assert len(store.events) == 1  # the command itself stays in audit_events


def test_real_organizer_change_shows_and_private_organizer_is_masked_everywhere():
    doc_id = ObjectId()
    old = [{"name": "Julkinen", "organization_id": "o1", "is_private": False}]
    new = [{"name": "Salainen Henkilö", "email": "x@example.org", "url": "https://x.example/p",
            "organization_id": "o2", "is_private": True}]
    store = _Store({"demonstrations": [{"_id": doc_id, "organizers": old}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["demonstrations"][0]["organizers"] = new

    with audit_scope("job", "update_main", run_id="r19"):
        _run(listener, store, "update",
             {"update": "demonstrations", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"organizers": new}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    (change,) = store.changes
    assert change["docs"][0]["fields"][0]["field"] == "organizers"
    text = str(store.changes)
    for leak in ("Salainen", "x@example.org", "x.example"):
        assert leak not in text, leak
    assert "Julkinen" in text  # public organizer names stay in the public listing
    assert change["change"][0]["$set"]["organizers"][0]["organization_id"] == "o2"


def test_long_digit_strings_that_are_ids_or_times_are_kept_but_phone_numbers_are_not():
    doc_id = ObjectId()
    store = _Store({"things": [{"_id": doc_id, "ref": "0", "label": "x"}]})
    listener = AuditCommandListener(sink=store)

    def mutate():
        store.docs["things"][0].update(ref="1766250000000", label="0401234567")

    with audit_scope("job", "x", run_id="r20"):
        _run(listener, store, "update",
             {"update": "things", "updates": [{"q": {"_id": doc_id}, "u": {"$set": {"ref": "1"}}}]},
             {"ok": 1, "n": 1, "nModified": 1}, mutate)
    fields = {f["field"]: f for f in store.changes[0]["docs"][0]["fields"]}
    assert "1766250000000" in str(fields["ref"]) or fields["ref"]["after"].startswith("[teksti")
    assert "0401234567" not in str(store.changes)


def test_organiser_fields_in_change_records():
    from mielenosoitukset_fi.utils.job_changes import scrub_tree

    linked = {"organization_id": "abc", "name": "Linked Example", "is_private": False}
    unlinked = {"name": "Fake Value", "is_private": False, "social_media_links": {"web": "https://example.test/fake"}}
    flagged = dict(unlinked, organization_id="abc", is_private=True)
    for command in (
        {"$set": {"organizers": [unlinked, flagged]}},
        {"$set": {"organizers.0.name": "Fake Value"}},
        {"$push": {"organizers": unlinked}},
    ):
        assert "ake" not in str(scrub_tree(command, "", "demonstrations")).replace("[henkilötieto]", ""), command
    assert "Linked Example" in str(scrub_tree({"$set": {"organizers": [linked]}}, "", "demonstrations"))


def test_plain_string_organisers_are_hidden_in_commands_filters_and_documents():
    from mielenosoitukset_fi.utils.job_changes import doc_entry, scrub_tree

    name = "Fake Organiser"
    for command in (
        {"$set": {"organizers": [name]}},
        {"$set": {"organizers": name}},
        {"$set": {"organizers.0": name}},
        {"$push": {"organizers": name}},
        {"$push": {"organizers": {"$each": [name]}}},
        {"$pull": {"organizers": name}},
        {"organizers": {"$in": [name]}},
        {"organizers": name},
    ):
        assert name not in str(scrub_tree(command, "", "demonstrations")), command
    for stored in ([name], name):
        assert name not in str(doc_entry(None, {"_id": ObjectId(), "organizers": stored}, "demonstrations"))


def test_every_level_of_a_private_document_record():
    from mielenosoitukset_fi.utils.job_changes import doc_entry

    doc = {"_id": 1, "is_private": True, "links": ["https://example.test/fake"],
           "extra": {"items": [{"title": "Fake Value"}]}}
    entry = doc_entry(None, doc, "organizations")
    assert "ake" not in str(entry["fields"]).replace("[henkilötieto]", "")

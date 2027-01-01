import base64
import io
from email.message import EmailMessage
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from mielenosoitukset_fi.scripts import process_support_tickets as tickets
from mielenosoitukset_fi.utils import ticket_files
from tests.test_admin_mcp import _mcp_client, _mcp_headers, _rpc


def picture(fmt):
    out = io.BytesIO()
    image = Image.new("RGB", (380, 150), "white")
    ImageDraw.Draw(image).line([(10, 125), (85, 50), (225, 75), (355, 15)], fill="blue", width=5)
    image.save(out, fmt)
    return out.getvalue()


def email(reply=False):
    mail = EmailMessage()
    mail["Subject"] = "Kulkureitti"
    mail["From"] = "Testi <test@example.test>"
    mail["Message-ID"] = "<second@example.test>" if reply else "<first@example.test>"
    mail.set_content("Tässä on uusi versio." if reply else "Kartta on liitteenä.")
    if reply:
        mail["In-Reply-To"] = "<first@example.test>"
        mail.add_attachment(picture("PDF"), maintype="application", subtype="pdf", filename="reitti.pdf")
        mail.add_attachment(b"bad", maintype="image", subtype="png", filename="virhe.png")
    else:
        mail.add_attachment(picture("PNG"), maintype="image", subtype="png",
                            filename="../kävely-" + "kaupunginosa" * 4 + ".png", disposition="inline")
    return mail


def seed(db):
    for reply in (False, True):
        raw = email(reply).as_bytes()
        number = tickets._process_email(raw, db, None, SimpleNamespace())
        assert tickets._process_email(raw, db, None, SimpleNamespace()) is None
    return db.cases.find_one({"running_num": number})


def test_import_and_download(admin_client, user_client, client, db, seeded_data):
    doc = seed(db)
    original, reply = ticket_files.incoming(doc)
    image, = original["attachments"]
    pdf, invalid = reply["attachments"]
    assert invalid["status"] == "invalid"
    assert image["filename"].startswith("kävely-")
    assert image["size"] == len(picture("PNG"))
    assert db.ticket_files.count_documents({"_id": {"$in": [image["id"], pdf["id"]]}}) == 2
    path = f"/admin/case/{doc['_id']}/"
    url = path + "attachments/" + image["id"]
    page = admin_client.get(path).get_data(as_text=True)
    assert page.index(image["filename"]) < page.index("Jatkoviestit") < page.index("reitti.pdf")
    assert "Liite ei ole saatavilla" in page
    assert client.get(url).status_code in (302, 401, 403)
    assert user_client.get(url).status_code == 403
    assert admin_client.get(f"/admin/case/{seeded_data['case_id']}/attachments/{image['id']}").status_code == 404
    response = admin_client.get(url)
    assert response.data == picture("PNG")
    assert response.headers["Content-Disposition"].startswith("attachment")
    assert "no-store" in response.cache_control.to_header()
    preview = admin_client.get(path + "attachments/" + pdf["id"] + "?preview=1")
    assert preview.data.startswith(b"\x89PNG")
    assert admin_client.get(path + "attachments/" + pdf["id"]).data.startswith(b"%PDF-")
    assert preview.headers["Content-Disposition"].startswith("inline")
    db.ticket_files.delete_one({"_id": image["id"]})
    assert admin_client.get(url).status_code == 404
    assert url not in admin_client.get(path).get_data(as_text=True)


@pytest.mark.parametrize("scopes,status", [(["read"], 200), (["unrelated"], 403)])
def test_mcp_files(app_factory, seeded_data, db, scopes, status):
    client, token, _ = _mcp_client(app_factory, seeded_data, scopes=scopes)
    doc = seed(db)
    args = {"case_id": str(doc["_id"])}
    def call(name):
        return client.post("/api/admin/mcp", headers=_mcp_headers(token),
                           json=_rpc("tools/call", {"name": name, "arguments": args}))
    item = doc["suggestion"]["attachments"][0]
    if status == 200:
        assert call("get_case").json["result"]["structuredContent"]["suggestion"]["attachments"] == [item]
    args["attachment_id"] = item["id"]
    result = call("get_case_attachment")
    assert result.status_code == status
    if status == 200:
        assert base64.b64decode(result.json["result"]["structuredContent"]["base64"]) == picture("PNG")
        args["case_id"] = str(seeded_data["case_id"])
        assert call("get_case_attachment").status_code == 404


def test_recovery_checks_identity_and_only_updates_unchecked_inbound_messages(admin_client, db):
    from mielenosoitukset_fi.scripts.recover_ticket_files import recover

    doc = seed(db)
    number = doc["running_num"]
    db.cases.update_one({"_id": doc["_id"]}, {"$unset": {
        "suggestion.attachments": "", "suggestion.messages.0.attachments": ""}})
    db.cases.update_one({"_id": doc["_id"]}, {"$push": {
        "suggestion.messages": {"direction": "out", "message_id": "<out@example.test>"}}})

    class Mailbox:
        hits = b""
        wrong_sender = False

        def uid(self, command, *args):
            if command == "SEARCH":
                assert args[1:3] == ("HEADER", "Message-ID")
                self.reply = "second" in args[3]
                return "OK", [self.hits]
            assert command == "FETCH" and "BODY.PEEK" in args[1]
            message = email(self.reply)
            if self.wrong_sender:
                message.replace_header("From", "other@example.test")
            return "OK", [(b"", message.as_bytes())]

    mailbox = Mailbox()
    for mailbox.hits in (b"", b"7 8"):
        assert recover(db, mailbox, number, apply=True) == {"unavailable": 2}
    mailbox.hits = b"7"
    mailbox.wrong_sender = True
    assert recover(db, mailbox, number, apply=True) == {"unavailable": 2}
    mailbox.wrong_sender = False
    before = db.ticket_files.count_documents({})
    assert recover(db, mailbox, number)["available"] == 2
    assert db.ticket_files.count_documents({}) == before
    assert recover(db, mailbox, number, apply=True)["updated"] == 2
    assert recover(db, mailbox, number, apply=True) == {"already_checked": 2}
    restored = db.cases.find_one({"_id": doc["_id"]})
    assert restored["suggestion"]["attachments"][0]["type"] == "image/png"
    assert restored["suggestion"]["messages"][0]["attachments"][0]["type"] == "application/pdf"
    assert "attachments" not in restored["suggestion"]["messages"][1]


def test_limits_text_isolation_and_no_message_id(admin_client, db, monkeypatch):
    mail = email()
    del mail["Message-ID"]
    mail.add_attachment("URGENT", filename="private.txt")
    mail.add_attachment(b"fake", maintype="image", subtype="png", filename="fake.png")
    monkeypatch.setattr(ticket_files, "MAX_FILE", 16)
    monkeypatch.setattr(ticket_files, "MAX_FILES", 2)
    raw = mail.as_bytes()
    number = tickets._process_email(raw, db, None, SimpleNamespace())
    assert tickets._process_email(raw, db, None, SimpleNamespace()) is None
    doc = db.cases.find_one({"running_num": number})
    assert not doc["meta"]["urgent"]
    assert doc["suggestion"]["message"] == "Kartta on liitteenä."
    assert [item["status"] for item in doc["suggestion"]["attachments"]] == [
        "size_limit", "available", "count_limit"]


def test_poll_retries_storage_failure_without_marking_seen(admin_client, db, monkeypatch):
    raw = email().as_bytes()

    class Inbox:
        seen = False

        def login(self, *_):
            pass

        def select(self, *_):
            pass

        def search(self, *_):
            return "OK", [b"1"]

        def fetch(self, num, query):
            assert "BODY.PEEK" in query
            return "OK", [(b"", raw)]

        def store(self, *_):
            self.seen = True

        def logout(self):
            pass

    inbox = Inbox()
    monkeypatch.setattr(tickets.imaplib, "IMAP4_SSL", lambda *_: inbox)
    config = SimpleNamespace(TICKET_INGRESS_ENABLED=True, TICKET_IMAP_USERNAME="test@site.test",
                             TICKET_IMAP_PASSWORD="dummy")
    def fail(*args, **kwargs):
        raise OSError("Temporary storage failure")

    with monkeypatch.context() as context:
        context.setattr(ticket_files, "import_files", fail)
        assert tickets.poll_once(config, db, object())["failed"] == 1
        assert not inbox.seen
    assert tickets.poll_once(config, db, object())["created"] == 1
    assert inbox.seen

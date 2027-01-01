"""Recover one ticket's missing attachment metadata without replaying mail side effects."""
import argparse
import hashlib
import imaplib
import re
from collections import Counter
from contextlib import contextmanager

from config import Config
from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.scripts.process_support_tickets import _parse_message
from mielenosoitukset_fi.utils import ticket_files


def _original(client, mid, sender, message):
    # HEADER search is a substring search. Reject ambiguous results and never
    # interpolate arbitrary header bytes into an IMAP command.
    if not sender or not mid or not mid.isascii() or not re.fullmatch(r'<[^"\\\s<>\x00-\x1f\x7f-\uffff]{1,512}>', mid):
        return None
    status, hits = client.uid("SEARCH", None, "HEADER", "Message-ID", f'"{mid}"')
    if status != "OK" or not hits[0] or len(hits[0].split()) != 1:
        return None
    status, parts = client.uid("FETCH", hits[0].strip(), f"(BODY.PEEK[]<0.{ticket_files.MAX_MAIL + 1}>)")
    if status != "OK" or not parts or not isinstance(parts[0], tuple):
        return None
    raw = parts[0][1]
    parsed = _parse_message(raw, "")
    if (parsed["oversized"] or parsed["message_id"] != mid or
            parsed["sender_email"].casefold() != sender.casefold() or
            parsed["body"] != message.get("message") or parsed["subject"] != message.get("subject")):
        return None
    return parsed["mime"], hashlib.sha256(raw).hexdigest()


def recover(db, client, number, *, apply=False):
    doc = db.cases.find_one({"type": "support_ticket", "running_num": number})
    if not doc:
        raise LookupError("Support ticket not found")
    ticket = (doc.get("meta") or {}).get("ticket") or {}
    root = doc.get("suggestion") or {}
    targets = [("suggestion", root, ticket.get("message_id"),
                (doc.get("submitter") or {}).get("submitter_email"), "meta.ticket.message_id")]
    for index, message in enumerate(root.get("messages") or []):
        if message.get("direction") != "out":
            path = f"suggestion.messages.{index}"
            targets.append((path, message, message.get("message_id"), message.get("from_email"), path + ".message_id"))
    counts = Counter()
    for path, message, mid, sender, id_path in targets:
        if "attachments" in message:
            counts["already_checked"] += 1
            continue
        match = _original(client, mid, sender, message)
        if not match:
            counts["unavailable"] += 1
            continue
        files = ticket_files.import_files(db, *match, dry_run=not apply)
        counts["matched"] += 1
        counts.update(item["status"] for item in files)
        if apply:
            field = path + ".attachments"
            result = db.cases.update_one(
                {"_id": doc["_id"], id_path: mid, path + ".message": message.get("message"),
                 field: {"$exists": False}},
                {"$set": {field: files}},
            )
            counts["updated"] += result.modified_count
    return dict(counts)


@contextmanager
def mailbox(timeout=30):
    """Use only the configured support mailbox. Never mark mail read."""
    with imaplib.IMAP4_SSL(Config.TICKET_IMAP_SERVER, Config.TICKET_IMAP_PORT, timeout=timeout) as client:
        client.login(Config.TICKET_IMAP_USERNAME, Config.TICKET_IMAP_PASSWORD)
        status, _ = client.select(Config.TICKET_IMAP_MAILBOX, readonly=True)
        if status != "OK":
            raise RuntimeError("Cannot open ticket mailbox")
        yield client


def lookup_message(doc, index):
    """Resolve the same inbound ordinal shown in the case. Never accept client-supplied headers."""
    messages = list(ticket_files.incoming(doc))
    if not 0 <= index < len(messages):
        raise LookupError
    message = messages[index]
    if "attachments" in message:
        raise LookupError
    if index == 0:
        mid = ((doc.get("meta") or {}).get("ticket") or {}).get("message_id")
        sender = (doc.get("submitter") or {}).get("submitter_email")
    else:
        mid = message.get("message_id")
        sender = message.get("from_email")
    if not mid or not sender:
        return None
    with mailbox(timeout=8) as client:
        return _original(client, mid, sender, message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("number", type=int)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    db = DatabaseManager().get_instance().get_db()
    with mailbox() as client:
        print(recover(db, client, args.number, apply=args.apply))


if __name__ == "__main__":
    main()

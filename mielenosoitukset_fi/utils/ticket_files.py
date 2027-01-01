"""Private email parts. Cases carry metadata only, never bytes or public URLs."""
import hashlib
import io
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from email.header import decode_header, make_header

from PIL import Image

MAX_FILE = 8 * 1024**2
MAX_TOTAL = 16 * 1024**2
MAX_FILES = 12
MAX_MAIL = 25 * 1024**2
FORMATS = {
    "image/png": ("png",),
    "image/jpeg": ("jpg", "jpeg"),
    "image/webp": ("webp",),
    "image/gif": ("gif",),
    "application/pdf": ("pdf",),
    "text/plain": ("txt",),
}


def is_file(part):
    return (part.get_content_disposition() == "attachment" or part.get_filename() is not None
            or part.get_content_maintype() not in ("text", "multipart")
            or part.get_content_type() not in ("text/plain", "text/html") and not part.is_multipart())


def _parts(message):
    if is_file(message):
        yield message
    elif message.is_multipart():
        for child in message.get_payload():
            yield from _parts(child)


def _filename(part, number):
    name = part.get_filename() or ""
    try:
        name = str(make_header(decode_header(name)))
    except (LookupError, UnicodeError, ValueError):
        name = ""
    name = re.split(r"[/\\]", name)[-1]
    name = "".join(c for c in name if not unicodedata.category(c).startswith("C")).strip(" .")
    extension = FORMATS.get(part.get_content_type(), ("bin",))[0]
    return name[-180:] or f"attachment-{number}.{extension}"


def _valid(data, mime, filename):
    if not data or filename.lower().rpartition(".")[2] not in FORMATS.get(mime, ()):
        return False
    if mime == "application/pdf":
        return bool(re.match(rb"%PDF-(?:1\.[0-7]|2\.0)\s", data)
                    and re.search(rb"startxref\s+\d+\s+%%EOF\s*$", data[-1024:]))
    if mime == "text/plain":
        try:
            return "\0" not in data.decode("utf-8")
        except UnicodeError:
            return False
    try:
        with Image.open(io.BytesIO(data), formats=[mime.split("/")[1].upper()]) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                return False
            image.load()
        return True
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        return False


def _pdf_preview(data):
    try:
        job = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("ticket_pdf.py"))],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=7, check=True, env={},
        )
        return job.stdout
    except (subprocess.SubprocessError, OSError):
        return None


def import_files(db, message, digest, *, dry_run=False):
    def persist(item, blob):
        db.ticket_files.update_one({"_id": item["id"]}, {"$setOnInsert": blob}, upsert=True)

    return read_files(message, digest, on_file=None if dry_run else persist)


def read_files(message, digest, *, on_file=None):
    """Apply identical limits and validation for imports and read-only mailbox views."""
    files = []
    remaining = MAX_TOTAL
    for index, part in enumerate(_parts(message), 1):
        if index > MAX_FILES:
            files.append({"status": "count_limit"})
            break
        data = part.get_payload(decode=True) or b""
        mime = part.get_content_type()
        name = _filename(part, index)
        item = {"filename": name, "type": mime if mime in FORMATS else "application/octet-stream",
                "size": len(data), "status": "invalid"}
        files.append(item)
        if len(data) > min(MAX_FILE, remaining):
            item["status"] = "size_limit"
        elif not part.defects and _valid(data, mime, name):
            blob = {"data": data}
            if mime == "application/pdf":
                preview = _pdf_preview(data)
                if not preview:
                    continue
                blob["preview"] = preview
            remaining -= len(data)
            # Same raw message and part on retry, even after a failed case write.
            key = hashlib.sha256(f"{digest}:{index}".encode()).hexdigest()
            item.update(id=key, status="available")
            if on_file:
                on_file(item, blob)
    return files


def incoming(doc):
    suggestion = doc.get("suggestion") or {}
    yield suggestion
    for message in suggestion.get("messages") or []:
        if message.get("direction") != "out":
            yield message


def annotate(db, doc):
    """Mark legacy messages and missing blobs on the response copy only."""
    if doc.get("type") != "support_ticket":
        return
    ticket = (doc.get("meta") or {}).get("ticket") or {}
    messages = list(incoming(doc))
    ids = []
    for message in messages:
        if "attachments" not in message and (message.get("message_id") or ticket.get("source") == "email"):
            message["attachments"] = [{"status": "unknown"}]
        ids.extend(f["id"] for f in message.get("attachments", []) if f.get("id"))
    if ids:
        found = {row["_id"] for row in db.ticket_files.find({"_id": {"$in": ids}}, {"_id": 1})}
        for message in messages:
            for item in message.get("attachments", []):
                if item.get("id") and item["id"] not in found:
                    item["status"] = "missing"


def retrieve(db, doc, key, *, preview=False):
    if doc and doc.get("type") == "support_ticket" and isinstance(key, str) and key:
        for message in incoming(doc):
            for item in message.get("attachments", []):
                if item.get("id") == key and item["status"] == "available":
                    blob = db.ticket_files.find_one({"_id": key})
                    if blob:
                        if preview and item["type"] == "application/pdf":
                            return dict(item, type="image/png", filename="preview.png"), blob["preview"]
                        return item, blob["data"]
    raise LookupError("Attachment unavailable")

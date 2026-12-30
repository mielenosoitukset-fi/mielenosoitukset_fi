"""Smaller copies of demonstration pictures for cards and the detail cover.

Design: docs/performance/velocity/image-variants-design.md.

Originals (``DEM/<type>-<N>.jpg``) are never rewritten. Each original gets
WebP copies at up to four widths and one JPEG fallback, stored under the
versioned prefix ``DEM/v1/<type>-<N>/``. The ``media_variants`` collection has
one document per original key; it only describes stored files, so it can be
dropped and rebuilt from storage.

A new upload is queued (``status: "pending"``) and the background job
``build_image_variants`` encodes it, so the upload request never waits for
encoding and a failed job leaves the original in use. Readers only offer the
copies of documents whose ``status`` is ``"done"``.

Statuses: ``pending`` (queued), ``building`` (claimed by the job or the
backfill; ``attempts`` already counts this try), ``done``, ``failed`` and
``removed`` (taken down with ``scripts/remove_image_variants.py``; never
rebuilt, except after a new upload under the same key).
"""

from __future__ import annotations

import io
import re
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from PIL import Image, ImageOps
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from mielenosoitukset_fi.utils.logger import logger
from mielenosoitukset_fi.utils.time_utils import utcnow

VERSION = 1
PREFIX = f"DEM/v{VERSION}/"
COLLECTION = "media_variants"
WEBP_WIDTHS = (400, 800, 1200, 1600)
JPEG_WIDTH = 800
WEBP_QUALITY = 78
JPEG_QUALITY = 82
CACHE_CONTROL = "public, max-age=31536000, immutable"
MAX_ATTEMPTS = 3
JOB_BATCH = 10
# Most pixels decoded for one original, the same cap as public submissions
# (go-api/submission_input.go). JPEG originals are decoded at a reduced scale
# first (``draft``), so the cap applies to what is actually decoded. Larger
# originals get no copies and keep being shown as they are.
MAX_PIXELS = 40_000_000
# A claim older than this is taken to be a crashed build and may be retried.
STALE_CLAIM = timedelta(minutes=30)

# Keys are checked with fullmatch and ASCII classes: ``$`` would accept a
# trailing newline and ``\d`` accepts non-ASCII digits.
_ORIGINAL_KEY = re.compile(r"DEM/([a-z_]+-[0-9]+)\.jpg")
_VARIANT_KEY = re.compile(rf"DEM/v{VERSION}/([a-z_]+-[0-9]+)/w([0-9]+)\.(webp|jpg)")


class TooLarge(ValueError):
    """The original has more pixels than ``MAX_PIXELS``; it is never retried."""


class ClaimLost(RuntimeError):
    """The build no longer holds its claim (taken down or taken over); it stops without writing."""


# What remove() reports.
REMOVED, TOOK_OVER, BUSY = "removed", "took_over", "busy"


def is_original_key(key: Any) -> bool:
    return isinstance(key, str) and _ORIGINAL_KEY.fullmatch(key) is not None


def is_variant_key(key: Any, stem: str | None = None) -> bool:
    """True for ``DEM/v1/<type>-<N>/w<width>.<webp|jpg>``, of ``stem`` when given."""
    match = _VARIANT_KEY.fullmatch(key) if isinstance(key, str) else None
    return match is not None and (stem is None or match.group(1) == stem)


def original_stem(key: str) -> str:
    """``DEM/demo_pics-60809.jpg`` -> ``demo_pics-60809``."""
    match = _ORIGINAL_KEY.fullmatch(key or "")
    if not match:
        raise ValueError(f"not an original picture key: {key!r}")
    return match.group(1)


def variant_prefix(key: str) -> str:
    """The storage prefix that holds every copy of ``key``, with its trailing slash."""
    return f"{PREFIX}{original_stem(key)}/"


def original_key(url: Any, cdn_base_url: str | None = None) -> str | None:
    """Return the storage key of a CDN picture URL, or None for anything else.

    Only originals under ``DEM/`` on the configured CDN count; legacy
    ``/static/...`` paths, other hosts and existing variants return None.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    if cdn_base_url is None:
        from config import Config

        cdn_base_url = getattr(Config, "CDN_BASE_URL", "") or ""
    base = urlsplit(cdn_base_url.rstrip("/"))
    parts = urlsplit(url.strip())
    if not base.netloc or parts.netloc != base.netloc:
        return None
    key = parts.path.lstrip("/")
    return key if is_original_key(key) else None


def picture_urls(value: Any) -> list[str]:
    """Split a picture field the way the API does: a list, or newline-separated text."""
    if isinstance(value, str):
        return [part.strip() for part in value.splitlines() if part.strip()]
    if isinstance(value, (list, tuple)):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []


def variant_key(key: str, width: int, fmt: str) -> str:
    """``DEM/demo_pics-60809.jpg`` -> ``DEM/v1/demo_pics-60809/w800.webp``."""
    return f"{variant_prefix(key)}w{int(width)}.{fmt}"


def planned_widths(width: int) -> tuple[list[int], int]:
    """WebP widths and the JPEG width for an original ``width`` pixels wide.

    Never upscales: a narrower original contributes its own width instead.
    """
    webp = sorted({min(target, width) for target in WEBP_WIDTHS})
    return webp, min(JPEG_WIDTH, width)


# EXIF orientations that turn the picture a quarter turn, so width and height swap.
_SWAPPED = {5, 6, 7, 8}


def encode_variants(data: bytes) -> tuple[int, int, list[tuple[int, str, bytes]]]:
    """Return (width, height, [(width, format, bytes), ...]) for an original.

    ``width`` and ``height`` are the original's, upright. The copies carry no
    metadata: no EXIF (location included), XMP or colour profile.
    """
    try:
        opened = Image.open(io.BytesIO(data))
    except Image.DecompressionBombError as exc:
        raise TooLarge(str(exc)) from exc
    with opened:
        raw_width, raw_height = opened.size
        swapped = opened.getexif().get(0x0112) in _SWAPPED
        width, height = (raw_height, raw_width) if swapped else (raw_width, raw_height)
        webp_widths, jpeg_width = planned_widths(width)
        needed = max(webp_widths + [jpeg_width])
        # JPEG only: decode at the smallest 1/2, 1/4 or 1/8 scale that keeps the
        # upright width at least ``needed``; other formats ignore this.
        opened.draft("RGB", (1, needed) if swapped else (needed, 1))
        if opened.size[0] * opened.size[1] > MAX_PIXELS:  # checked before any pixel is decoded
            raise TooLarge(f"{raw_width}x{raw_height} is over the pixel limit")
        image = ImageOps.exif_transpose(opened).convert("RGB")
    image.info = {}  # resize() copies info, so every copy starts without metadata

    copies: dict[int, Image.Image] = {}
    current = image
    for target in sorted(set(webp_widths) | {jpeg_width}, reverse=True):
        if target < current.width:  # each step resizes the previous, smaller one
            current = current.resize((target, max(1, round(current.height * target / current.width))), Image.LANCZOS)
            current.info = {}
        copies[target] = current

    out: list[tuple[int, str, bytes]] = []
    for target in webp_widths:
        buffer = io.BytesIO()
        copies[target].save(buffer, "WEBP", quality=WEBP_QUALITY, method=4, exif=b"", icc_profile=None)
        out.append((target, "webp", buffer.getvalue()))
    buffer = io.BytesIO()
    copies[jpeg_width].save(buffer, "JPEG", quality=JPEG_QUALITY, progressive=True, optimize=True,
                            exif=b"", icc_profile=None)
    out.append((jpeg_width, "jpg", buffer.getvalue()))
    return width, height, out


def put_variant(client, bucket: str, key: str, body: bytes, fmt: str) -> None:
    """Store one variant. Refuses any key that is not exactly a variant key of ``fmt``."""
    match = _VARIANT_KEY.fullmatch(key) if isinstance(key, str) else None
    if match is None or match.group(3) != fmt:
        raise ValueError(f"refusing to write a key that is not a {fmt} variant: {key!r}")
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="image/webp" if fmt == "webp" else "image/jpeg",
        CacheControl=CACHE_CONTROL,
    )


_BUILT_FIELDS = {"variants": "", "url": "", "width": "", "height": "", "bytes": "", "built_at": "",
                 "error": "", "claimed_at": "", "claim_id": "", "removed_at": ""}


def queue(db, key: str) -> bool:
    """Ask the job to build variants for a new upload. Returns False for other keys.

    The record is reset even if it exists: a key used again (for example after
    the id counter was restored) belongs to a new picture, so an old ``done``
    record must not offer copies of the old one.
    """
    if not is_original_key(key):
        return False
    db[COLLECTION].update_one(
        {"_id": key},
        {"$set": {"status": "pending", "version": VERSION, "attempts": 0, "queued_at": utcnow()},
         "$unset": _BUILT_FIELDS},
        upsert=True,
    )
    return True


def is_done(doc: dict | None, stored_keys: set[str] | None = None) -> bool:
    """True when ``doc`` describes a finished set for the current version.

    With ``stored_keys`` (from a storage listing), every recorded variant must
    also exist in storage.
    """
    if not doc or doc.get("status") != "done" or doc.get("version") != VERSION:
        return False
    variants = doc.get("variants") or []
    if not variants:
        return False
    if stored_keys is not None:
        return all(item.get("key") in stored_keys for item in variants)
    return True


def claim(db, key: str, manual: bool = False, now=None) -> str | None:
    """Mark ``key`` as being built and count the attempt before any work starts.

    Returns the claim's id, or None when the record cannot be claimed. The
    build keeps checking that id (see ``build``), so a build whose claim was
    taken over or whose record was taken down stops writing.

    Counting at claim time bounds the retries even when a build crashes the
    process. The job claims only queued records, failed ones with attempts
    left and stale claims. The backfill (``manual``) may also claim a missing
    or incomplete record. A ``removed`` record and a fresh claim are never taken.
    """
    now = now or utcnow()
    claim_id = uuid.uuid4().hex
    stale = {"status": "building", "claimed_at": {"$lt": now - STALE_CLAIM}}
    if manual:
        condition = {"$or": [{"status": {"$nin": ["removed", "building"]}}, stale]}
    else:
        condition = {"$or": [{"status": "pending"}, {"status": "failed"}, stale],
                     "attempts": {"$lt": MAX_ATTEMPTS}}
    try:
        doc = db[COLLECTION].find_one_and_update(
            {"_id": key, **condition},
            {"$set": {"status": "building", "version": VERSION, "claimed_at": now, "claim_id": claim_id},
             "$inc": {"attempts": 1}},
            upsert=manual,
            return_document=ReturnDocument.AFTER,
        )
    except DuplicateKeyError:  # the record exists but may not be claimed
        return None
    return claim_id if doc is not None else None


def remove(db, key: str, now=None) -> str:
    """Mark ``key`` as taken down (``removed``), unless a build holds a fresh claim on it.

    A running build stores its objects before it marks the record done, so a
    takedown that flipped the record under it would leave copies in storage
    that nobody lists. Returns ``BUSY`` when a build holds a claim younger than
    ``STALE_CLAIM`` (nothing is changed; try again in a minute), ``TOOK_OVER``
    when it replaced an older claim (that build may still be running; it stops
    at its next check, but copies it stores in between are not known to the
    caller, so the caller must look again later) and ``REMOVED`` otherwise.
    """
    now = now or utcnow()
    unclaimed = {"$or": [{"status": {"$ne": "building"}}, {"claimed_at": {"$lt": now - STALE_CLAIM}}]}
    try:
        before = db[COLLECTION].find_one_and_update(
            {"_id": key, **unclaimed},
            {"$set": {"status": "removed", "version": VERSION, "removed_at": now},
             "$unset": {"claimed_at": "", "claim_id": ""}},
            upsert=True,
            return_document=ReturnDocument.BEFORE,
        )
    except DuplicateKeyError:  # the record exists and the filter did not match: a build holds it
        return BUSY
    return TOOK_OVER if before and before.get("status") == "building" else REMOVED


def holds_claim(db, key: str, claim_id: str) -> bool:
    return db[COLLECTION].count_documents({"_id": key, "status": "building", "claim_id": claim_id}, limit=1) == 1


def build(db, client, bucket: str, key: str, claim_id: str, cdn_base_url: str | None = None) -> dict:
    """Encode and store the variants of one original claimed as ``claim_id``, then record them as done.

    The document is marked done only after every object is stored, so a
    reader never offers a copy that is not there yet. ``url`` is the original's
    public address: readers offer the copies only for that exact URL.

    Before each object is stored, and when the record is marked done, the
    build checks that it still holds its claim: a takedown or a newer claim
    replaces the claim, and the build then raises ``ClaimLost`` without writing
    more. A put already under way when that happens can still land, once.
    """
    if cdn_base_url is None:
        from config import Config

        cdn_base_url = getattr(Config, "CDN_BASE_URL", "") or ""
    data = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    width, height, encoded = encode_variants(data)
    variants = []
    for target, fmt, body in encoded:
        if not holds_claim(db, key, claim_id):
            raise ClaimLost(key)
        target_key = variant_key(key, target, fmt)
        put_variant(client, bucket, target_key, body, fmt)
        variants.append({"w": target, "format": fmt, "key": target_key, "bytes": len(body)})
    doc = {
        "status": "done",
        "version": VERSION,
        "url": f"{cdn_base_url.rstrip('/')}/{key}",
        "width": width,
        "height": height,
        "bytes": len(data),
        "variants": variants,
        "built_at": utcnow(),
    }
    result = db[COLLECTION].update_one({"_id": key, "status": "building", "claim_id": claim_id},
                                       {"$set": doc, "$unset": {"error": "", "claimed_at": "", "claim_id": ""}})
    if result.matched_count == 0:
        raise ClaimLost(key)
    return doc


def build_one_safely(db, client, bucket: str, key: str, manual: bool = False) -> bool | None:
    """Claim and build one original. True when built, False when it failed,
    None when it could not be claimed (taken down, being built, or out of attempts)
    or when the claim was lost while building (taken down or taken over)."""
    claim_id = claim(db, key, manual=manual)
    if claim_id is None:
        return None
    try:
        build(db, client, bucket, key, claim_id)
        return True
    except ClaimLost:
        logger.warning("Image variants for %s stopped: the claim was taken over or the picture was taken down", key)
        return None
    except Exception as exc:  # one bad file must not stop the batch
        logger.warning("Image variants failed for %s: %s", key, exc)
        update: dict[str, Any] = {"$set": {"status": "failed", "error": str(exc)[:300]},
                                  "$unset": {"claimed_at": "", "claim_id": ""}}
        if isinstance(exc, TooLarge):
            update["$max"] = {"attempts": MAX_ATTEMPTS}  # retrying cannot help
        db[COLLECTION].update_one({"_id": key, "status": "building", "claim_id": claim_id}, update)
        return False


def pending_keys(db, limit: int = JOB_BATCH, now=None) -> list[str]:
    now = now or utcnow()
    cursor = db[COLLECTION].find(
        {"attempts": {"$lt": MAX_ATTEMPTS}, "$or": [
            {"status": "pending"}, {"status": "failed"},
            {"status": "building", "claimed_at": {"$lt": now - STALE_CLAIM}},
        ]},
        {"_id": 1},
    ).limit(limit)
    return [row["_id"] for row in cursor]


def run_job() -> dict:
    """Background job: build variants for at most ``JOB_BATCH`` queued originals."""
    from config import Config
    from mielenosoitukset_fi.database_manager import DatabaseManager
    from mielenosoitukset_fi.utils import s3

    client = s3.s3_variants_client()
    if client is None:
        logger.warning("Image variants: no storage client")
        return {"built": 0, "failed": 0}
    db = DatabaseManager().get_instance().get_db()
    bucket = getattr(Config, "S3_BUCKET", "mielenosoitukset.fi")
    built = failed = 0
    for key in pending_keys(db):
        outcome = build_one_safely(db, client, bucket, key)
        if outcome is True:
            built += 1
        elif outcome is False:
            failed += 1
    return {"built": built, "failed": failed}

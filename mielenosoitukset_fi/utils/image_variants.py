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
"""

from __future__ import annotations

import io
import re
from typing import Any
from urllib.parse import urlsplit

from PIL import Image, ImageOps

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

_ORIGINAL_KEY = re.compile(r"^DEM/([a-z_]+-\d+)\.jpg$")


def is_original_key(key: Any) -> bool:
    return isinstance(key, str) and bool(_ORIGINAL_KEY.match(key))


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
    match = _ORIGINAL_KEY.match(key or "")
    if not match:
        raise ValueError(f"not an original picture key: {key!r}")
    return f"{PREFIX}{match.group(1)}/w{width}.{fmt}"


def planned_widths(width: int) -> tuple[list[int], int]:
    """WebP widths and the JPEG width for an original ``width`` pixels wide.

    Never upscales: a narrower original contributes its own width instead.
    """
    webp = sorted({min(target, width) for target in WEBP_WIDTHS})
    return webp, min(JPEG_WIDTH, width)


def encode_variants(data: bytes) -> tuple[int, int, list[tuple[int, str, bytes]]]:
    """Return (width, height, [(width, format, bytes), ...]) for an original."""
    with Image.open(io.BytesIO(data)) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
    width, height = image.size
    webp_widths, jpeg_width = planned_widths(width)

    def resized(target: int) -> Image.Image:
        if target >= width:
            return image
        return image.resize((target, max(1, round(height * target / width))), Image.LANCZOS)

    out: list[tuple[int, str, bytes]] = []
    for target in webp_widths:
        buffer = io.BytesIO()
        resized(target).save(buffer, "WEBP", quality=WEBP_QUALITY, method=4)
        out.append((target, "webp", buffer.getvalue()))
    buffer = io.BytesIO()
    resized(jpeg_width).save(buffer, "JPEG", quality=JPEG_QUALITY, progressive=True, optimize=True)
    out.append((jpeg_width, "jpg", buffer.getvalue()))
    return width, height, out


def put_variant(client, bucket: str, key: str, body: bytes, fmt: str) -> None:
    """Store one variant. Refuses any key outside the variant prefix."""
    if not key.startswith(PREFIX) or ".." in key:
        raise ValueError(f"refusing to write outside {PREFIX}: {key!r}")
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=body,
        ContentType="image/webp" if fmt == "webp" else "image/jpeg",
        CacheControl=CACHE_CONTROL,
    )


def queue(db, key: str) -> bool:
    """Ask the job to build variants for ``key``. Returns False for other keys."""
    if not is_original_key(key):
        return False
    db[COLLECTION].update_one(
        {"_id": key},
        {"$setOnInsert": {"status": "pending", "version": VERSION, "attempts": 0, "queued_at": utcnow()}},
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


def build(db, client, bucket: str, key: str, cdn_base_url: str | None = None) -> dict:
    """Encode and store the variants of one original, then record them as done.

    The document is marked done only after every object is stored, so a
    reader never offers a copy that is not there yet. ``url`` is the original's
    public address: readers offer the copies only for that exact URL.
    """
    if cdn_base_url is None:
        from config import Config

        cdn_base_url = getattr(Config, "CDN_BASE_URL", "") or ""
    data = client.get_object(Bucket=bucket, Key=key)["Body"].read()
    width, height, encoded = encode_variants(data)
    variants = []
    for target, fmt, body in encoded:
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
    db[COLLECTION].update_one({"_id": key}, {"$set": doc, "$unset": {"error": ""}}, upsert=True)
    return doc


def build_one_safely(db, client, bucket: str, key: str) -> bool:
    """Build one original; on failure record the error and count the attempt."""
    try:
        build(db, client, bucket, key)
        return True
    except Exception as exc:  # one bad file must not stop the batch
        logger.warning("Image variants failed for %s: %s", key, exc)
        db[COLLECTION].update_one(
            {"_id": key},
            {
                "$set": {"status": "failed", "version": VERSION, "error": str(exc)[:300]},
                "$inc": {"attempts": 1},
            },
            upsert=True,
        )
        return False


def pending_keys(db, limit: int = JOB_BATCH) -> list[str]:
    cursor = db[COLLECTION].find(
        {"$or": [{"status": "pending"}, {"status": "failed", "attempts": {"$lt": MAX_ATTEMPTS}}]},
        {"_id": 1},
    ).limit(limit)
    return [row["_id"] for row in cursor]


def run_job() -> dict:
    """Background job: build variants for at most ``JOB_BATCH`` queued originals."""
    from config import Config
    from mielenosoitukset_fi.database_manager import DatabaseManager
    from mielenosoitukset_fi.utils import s3

    client = s3._s3_client
    if client is None:
        logger.warning("Image variants: no storage client")
        return {"built": 0, "failed": 0}
    db = DatabaseManager().get_instance().get_db()
    bucket = getattr(Config, "S3_BUCKET", "mielenosoitukset.fi")
    built = failed = 0
    for key in pending_keys(db):
        if build_one_safely(db, client, bucket, key):
            built += 1
        else:
            failed += 1
    return {"built": built, "failed": failed}


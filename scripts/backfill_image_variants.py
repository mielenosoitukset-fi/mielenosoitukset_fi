"""Make smaller copies of the demonstration pictures that already exist.

Design: docs/performance/velocity/image-variants-design.md.

Dry run by default: it reads the database and one listing of the ``DEM/``
storage prefix, prints what it would do and writes nothing. ``--apply`` needs
the maintainer's approval first; it writes only new objects under ``DEM/v1/``
and upserts ``media_variants`` documents. Originals are never changed.

Guards: it runs only at night (Helsinki time), dry run included, because it
reads every public event; it prints the database, bucket and CDN it will use
before reading anything; ``--apply`` asks for the database name to be typed;
it stops at the end of the night or when the stop file appears; it lowers its
own priority. It does not start the web app, so no email worker, scheduler or
rate limiter runs in this process.

Run on the production app host from the app directory with the app's Python:

    sudo -u www-data env PYTHONPATH=. python3 scripts/backfill_image_variants.py
    sudo -u www-data env PYTHONPATH=. python3 scripts/backfill_image_variants.py --apply --limit 20
    sudo -u www-data env PYTHONPATH=. python3 scripts/backfill_image_variants.py --apply

Stop it at any time by creating the stop file (see ``--stop-file``). It can be
run again: originals whose variants are recorded as done and present in
storage are skipped, originals that failed on every attempt are skipped
unless ``--retry-failed`` is given, and taken-down originals are never
rebuilt.

Rollback: revert the code; delete the objects listed under ``DEM/v1/`` (compare
the count with ``media_variants``); drop ``media_variants``.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from datetime import datetime
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

from config import Config

FIELDS = ("img", "cover_picture", "cover_image", "images", "gallery_images", "preview_image")
COLLECTIONS = ("demonstrations", "recu_demos")
SIZE_BUCKETS = ((200_000, "under 200 KB"), (1_000_000, "200 KB to 1 MB"), (None, "over 1 MB"))
HELSINKI = ZoneInfo("Europe/Helsinki")
NIGHT_START_HOUR, NIGHT_END_HOUR = 23, 6  # Helsinki time, end exclusive
DEFAULT_STOP_FILE = os.path.join(tempfile.gettempdir(), "backfill_image_variants.stop")

# The public listing's rule (go-api publicVisibility): approved, and neither
# hidden nor rejected. Pictures of other events are left alone.
PUBLIC = {"approved": True, "$and": [
    {"$or": [{"hide": {"$exists": False}}, {"hide": False}]},
    {"$or": [{"rejected": {"$exists": False}}, {"rejected": False}]},
]}


def is_night(now: datetime) -> bool:
    hour = now.astimezone(HELSINKI).hour
    return hour >= NIGHT_START_HOUR or hour < NIGHT_END_HOUR


def referenced_keys(db, original_key, picture_urls) -> dict[str, bool]:
    """Original keys used by any public event, mapped to True when an upcoming event uses it."""
    keys: dict[str, bool] = {}
    projection = {field: 1 for field in FIELDS} | {"in_past": 1}
    for name in COLLECTIONS:
        for doc in db[name].find(PUBLIC, projection).batch_size(500):
            upcoming = doc.get("in_past") is False
            for field in FIELDS:
                for url in picture_urls(doc.get(field)):
                    key = original_key(url)
                    if key:
                        keys[key] = keys.get(key, False) or upcoming
    return keys


def stored_objects(client, bucket: str) -> dict[str, int]:
    """Every object under ``DEM/`` with its size, from one paged listing."""
    sizes: dict[str, int] = {}
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix="DEM/"):
        for item in page.get("Contents", []) or []:
            sizes[item["Key"]] = int(item.get("Size", 0))
    return sizes


def plan(keys: dict[str, bool], sizes: dict[str, int], docs: dict[str, Any], is_done, retry_failed: bool = False) -> dict:
    from mielenosoitukset_fi.utils.image_variants import MAX_ATTEMPTS

    stored = set(sizes)
    missing = sorted(key for key in keys if key not in stored)
    removed = {key for key in keys if (docs.get(key) or {}).get("status") == "removed"}
    done = {key for key in keys if key in stored and is_done(docs.get(key), stored)}
    # Originals the job gave up on (all attempts used) are left alone unless --retry-failed is given.
    exhausted = {key for key in keys if (docs.get(key) or {}).get("status") in ("failed", "building")
                 and int((docs.get(key) or {}).get("attempts") or 0) >= MAX_ATTEMPTS}
    skipped = set() if retry_failed else exhausted
    todo = [key for key in keys if key in stored and key not in done and key not in removed and key not in skipped]
    todo.sort(key=lambda key: (not keys[key], key))  # upcoming events first
    buckets = {label: 0 for _, label in SIZE_BUCKETS}
    for key in todo:
        for limit, label in SIZE_BUCKETS:
            if limit is None or sizes[key] < limit:
                buckets[label] += 1
                break
    return {
        "referenced": len(keys),
        "upcoming": sum(1 for used in keys.values() if used),
        "missing_from_storage": missing,
        "already_done": len(done),
        "taken_down": len(removed),
        "gave_up_on": len(exhausted - done - removed) if not retry_failed else 0,
        "to_process": todo,
        "to_process_upcoming": sum(1 for key in todo if keys[key]),
        "bytes_to_read": sum(sizes[key] for key in todo),
        "size_buckets": buckets,
    }


def report(result: dict, variants_per_original: int, out=sys.stdout) -> None:
    todo = result["to_process"]
    print(f"originals referenced by public events: {result['referenced']} ({result['upcoming']} by upcoming events)", file=out)
    print(f"missing from storage: {len(result['missing_from_storage'])}", file=out)
    for key in result["missing_from_storage"][:20]:
        print(f"  {key}", file=out)
    print(f"already done: {result['already_done']}", file=out)
    print(f"taken down (never rebuilt): {result['taken_down']}", file=out)
    if result["gave_up_on"]:
        print(f"failed after every attempt, skipped: {result['gave_up_on']} (pass --retry-failed to try them again)", file=out)
    print(f"to process: {len(todo)} ({result['to_process_upcoming']} upcoming first)", file=out)
    for label, count in result["size_buckets"].items():
        print(f"  {label}: {count}", file=out)
    print(f"original bytes to read: {result['bytes_to_read']}", file=out)
    print(f"objects to write: at most {len(todo) * variants_per_original} (under DEM/v1/ only)", file=out)


def run(args: argparse.Namespace, db, client, bucket: str, out=sys.stdout,
        now: Callable[[], datetime] | None = None) -> dict:
    from mielenosoitukset_fi.utils import image_variants as iv

    now = now or (lambda: datetime.now(HELSINKI))
    keys = referenced_keys(db, iv.original_key, iv.picture_urls)
    sizes = stored_objects(client, bucket)
    docs = {doc["_id"]: doc for doc in db[iv.COLLECTION].find({"_id": {"$in": list(keys)}})} if keys else {}
    result = plan(keys, sizes, docs, iv.is_done, retry_failed=getattr(args, "retry_failed", False))
    report(result, len(iv.WEBP_WIDTHS) + 1, out)
    todo = result["to_process"][: args.limit] if args.limit else result["to_process"]
    if not args.apply:
        print("dry run: nothing written; pass --apply to build", file=out)
        return {**result, "built": 0, "failed": 0, "skipped": 0, "stopped": None}
    built = failed = skipped = 0
    stopped = None
    delay = 1.0 / args.rate if args.rate > 0 else 0.0
    for index, key in enumerate(todo, 1):
        if os.path.exists(args.stop_file):
            stopped = "stop file"
            break
        if not is_night(now()):
            stopped = "end of the night window"
            break
        outcome = iv.build_one_safely(db, client, bucket, key, manual=True)
        if outcome is True:
            built += 1
        elif outcome is False:
            failed += 1
        else:
            skipped += 1
        if index % 25 == 0:
            print(f"progress {index}/{len(todo)} built={built} failed={failed} skipped={skipped}", file=out, flush=True)
        if delay:
            time.sleep(delay)
    if stopped:
        hint = "remove the stop file, then run again" if stopped == "stop file" else "run again the next night"
        print(f"stopped ({stopped}); {hint} to continue", file=out)
    print(f"built {built}, failed {failed}, skipped {skipped}", file=out)
    return {**result, "built": built, "failed": failed, "skipped": skipped, "stopped": stopped}


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write variants (needs the maintainer's approval)")
    parser.add_argument("--limit", type=int, default=0, help="process at most this many originals")
    parser.add_argument("--retry-failed", action="store_true", help="also try originals that failed on every attempt")
    parser.add_argument("--rate", type=float, default=0.5, help="originals a second at most (default 0.5)")
    parser.add_argument("--stop-file", default=DEFAULT_STOP_FILE, help=f"stop when this file exists (default {DEFAULT_STOP_FILE})")
    return parser.parse_args(argv)


def quiet_process() -> None:
    """Switch off everything a one-off process must not start, before any app import."""
    Config.ENABLE_BACKGROUND_JOBS = False
    Config.DISABLE_BACKGROUND_JOBS = True
    Config.ENABLE_PANIC_THREAD = False
    Config.ENABLE_EMAIL_WORKER = False
    Config.ENFORCE_RATELIMIT = False


def main(argv: Iterable[str] | None = None, now: Callable[[], datetime] | None = None,
         ask: Callable[[str], str] = input, out=sys.stdout) -> int:
    args = parse_args(argv)
    now = now or (lambda: datetime.now(HELSINKI))
    if not is_night(now()):
        print(f"refusing to run outside {NIGHT_START_HOUR}:00-{NIGHT_END_HOUR:02d}:00 Helsinki time: "
              "it reads every public event", file=out)
        return 3
    quiet_process()
    # Only the database and storage modules: create_app() would start the email
    # worker and the rate limiter's storage, which keeps the process from exiting.
    from mielenosoitukset_fi.database_manager import DatabaseManager
    from mielenosoitukset_fi.utils import s3

    client = s3.s3_variants_client()
    if client is None:
        print("no storage client", file=sys.stderr)
        return 2
    db = DatabaseManager().get_instance().get_db()
    bucket = getattr(Config, "S3_BUCKET", "mielenosoitukset.fi")
    print(f"database: {db.name}", file=out)
    print(f"bucket: {bucket}", file=out)
    print(f"CDN: {getattr(Config, 'CDN_BASE_URL', '')}", file=out)
    if args.apply and ask("type the database name to write variants: ").strip() != db.name:
        print("not confirmed; nothing written", file=out)
        return 4
    try:
        os.nice(10)
    except OSError:
        pass
    result = run(args, db, client, bucket, out, now)
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())

"""Make smaller copies of the demonstration pictures that already exist.

Design: docs/performance/velocity/image-variants-design.md.

Dry run by default: it reads the database and one listing of the ``DEM/``
storage prefix, prints what it would do and writes nothing. ``--apply`` needs
the maintainer's approval first; it writes only new objects under ``DEM/v1/``
and upserts ``media_variants`` documents. Originals are never changed.

Run on the production app host from the app directory with the app's Python,
at night:

    sudo -u www-data env PYTHONPATH=. python3 scripts/backfill_image_variants.py
    sudo -u www-data env PYTHONPATH=. nice python3 scripts/backfill_image_variants.py --apply --limit 20
    sudo -u www-data env PYTHONPATH=. nice python3 scripts/backfill_image_variants.py --apply --rate 2

It can be stopped and run again at any point: originals whose variants are
recorded as done and present in storage are skipped.

Rollback: revert the code; delete the objects listed under ``DEM/v1/`` (compare
the count with ``media_variants``); drop ``media_variants``.
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Iterable

from config import Config

FIELDS = ("img", "cover_picture", "cover_image", "images", "gallery_images", "preview_image")
COLLECTIONS = ("demonstrations", "recu_demos")
SIZE_BUCKETS = ((200_000, "under 200 KB"), (1_000_000, "200 KB to 1 MB"), (None, "over 1 MB"))


def referenced_keys(db, original_key, picture_urls) -> dict[str, bool]:
    """Original keys used by any event, mapped to True when an upcoming event uses it."""
    keys: dict[str, bool] = {}
    projection = {field: 1 for field in FIELDS} | {"in_past": 1}
    for name in COLLECTIONS:
        for doc in db[name].find({}, projection):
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


def plan(keys: dict[str, bool], sizes: dict[str, int], docs: dict[str, Any], is_done) -> dict:
    stored = set(sizes)
    missing = sorted(key for key in keys if key not in stored)
    done = {key for key in keys if key in stored and is_done(docs.get(key), stored)}
    todo = [key for key in keys if key in stored and key not in done]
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
        "to_process": todo,
        "to_process_upcoming": sum(1 for key in todo if keys[key]),
        "bytes_to_read": sum(sizes[key] for key in todo),
        "size_buckets": buckets,
    }


def report(result: dict, variants_per_original: int, out=sys.stdout) -> None:
    todo = result["to_process"]
    print(f"originals referenced by events: {result['referenced']} ({result['upcoming']} by upcoming events)", file=out)
    print(f"missing from storage: {len(result['missing_from_storage'])}", file=out)
    for key in result["missing_from_storage"][:20]:
        print(f"  {key}", file=out)
    print(f"already done: {result['already_done']}", file=out)
    print(f"to process: {len(todo)} ({result['to_process_upcoming']} upcoming first)", file=out)
    for label, count in result["size_buckets"].items():
        print(f"  {label}: {count}", file=out)
    print(f"original bytes to read: {result['bytes_to_read']}", file=out)
    print(f"objects to write: at most {len(todo) * variants_per_original} (under DEM/v1/ only)", file=out)


def run(args: argparse.Namespace, db, client, bucket: str, out=sys.stdout) -> dict:
    from mielenosoitukset_fi.utils import image_variants as iv

    keys = referenced_keys(db, iv.original_key, iv.picture_urls)
    sizes = stored_objects(client, bucket)
    docs = {doc["_id"]: doc for doc in db[iv.COLLECTION].find({"_id": {"$in": list(keys)}})} if keys else {}
    result = plan(keys, sizes, docs, iv.is_done)
    report(result, len(iv.WEBP_WIDTHS) + 1, out)
    todo = result["to_process"][: args.limit] if args.limit else result["to_process"]
    if not args.apply:
        print("dry run: nothing written; pass --apply to build", file=out)
        return {**result, "built": 0, "failed": 0}
    built = failed = 0
    delay = 1.0 / args.rate if args.rate > 0 else 0.0
    for index, key in enumerate(todo, 1):
        if iv.build_one_safely(db, client, bucket, key):
            built += 1
        else:
            failed += 1
        if index % 25 == 0:
            print(f"progress {index}/{len(todo)} built={built} failed={failed}", file=out, flush=True)
        if delay:
            time.sleep(delay)
    print(f"built {built}, failed {failed}", file=out)
    return {**result, "built": built, "failed": failed}


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true", help="write variants (needs the maintainer's approval)")
    parser.add_argument("--limit", type=int, default=0, help="process at most this many originals")
    parser.add_argument("--rate", type=float, default=2.0, help="originals a second (default 2)")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    # A one-off process must not start the scheduler or the panic thread.
    Config.ENABLE_BACKGROUND_JOBS = False
    Config.DISABLE_BACKGROUND_JOBS = True
    Config.ENABLE_PANIC_THREAD = False
    from mielenosoitukset_fi.app import create_app

    app = create_app()
    with app.app_context():
        from mielenosoitukset_fi.database_manager import DatabaseManager
        from mielenosoitukset_fi.utils import s3

        if s3._s3_client is None:
            print("no storage client", file=sys.stderr)
            return 2
        db = DatabaseManager().get_instance().get_db()
        result = run(args, db, s3._s3_client, getattr(Config, "S3_BUCKET", "mielenosoitukset.fi"))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())

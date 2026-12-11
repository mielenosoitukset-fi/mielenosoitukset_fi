"""Take down the card copies of one demonstration picture.

Runbook: "Taking down one picture's copies" in
docs/performance/velocity/image-variants-design.md.

Dry run by default: it shows the record and lists the copies stored under
``DEM/v1/<type>-<N>/``, and changes nothing. ``--apply`` asks for the database
name to be typed, then:

1. sets the ``media_variants`` record to ``removed``, so the API stops linking
   the copies and neither the job nor the backfill ever rebuilds them;
2. deletes the listed copies, each checked to be a copy of this picture;
3. prints the copy addresses to purge from the CDN.

It never touches the original (``DEM/<type>-<N>.jpg``); removing that is a
separate decision. Pages still cached in the API or the browser may link a
deleted copy for a while; such a card falls back to the original.

    sudo -u www-data env PYTHONPATH=. python3 scripts/remove_image_variants.py DEM/demo_pics-123.jpg
    sudo -u www-data env PYTHONPATH=. python3 scripts/remove_image_variants.py DEM/demo_pics-123.jpg --apply
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable, Iterable

from config import Config


def resolve_key(value: str) -> str | None:
    from mielenosoitukset_fi.utils import image_variants as iv

    value = (value or "").strip()
    return value if iv.is_original_key(value) else iv.original_key(value)


def stored_copies(client, bucket: str, key: str) -> tuple[list[str], list[str]]:
    """(copies of ``key``, other keys under its prefix that are left alone)."""
    from mielenosoitukset_fi.utils import image_variants as iv

    stem = iv.original_stem(key)
    copies, other = [], []
    paginator = client.get_paginator("list_objects_v2")
    # The trailing slash keeps demo_pics-1 from matching demo_pics-10.
    for page in paginator.paginate(Bucket=bucket, Prefix=iv.variant_prefix(key)):
        for item in page.get("Contents", []) or []:
            (copies if iv.is_variant_key(item["Key"], stem) else other).append(item["Key"])
    return sorted(copies), sorted(other)


def run(key: str, db, client, bucket: str, cdn_base_url: str, apply: bool, out=sys.stdout) -> dict:
    from mielenosoitukset_fi.utils import image_variants as iv
    from mielenosoitukset_fi.utils.time_utils import utcnow

    record = db[iv.COLLECTION].find_one({"_id": key})
    copies, other = stored_copies(client, bucket, key)
    print(f"picture: {key}", file=out)
    print(f"record: {record.get('status') if record else 'none'}", file=out)
    print(f"copies in storage: {len(copies)}", file=out)
    for copy in copies:
        print(f"  {copy}", file=out)
    for item in other:
        print(f"  left alone (not a copy of this picture): {item}", file=out)
    if not apply:
        print("dry run: nothing changed; pass --apply to take the copies down", file=out)
        return {"copies": copies, "deleted": [], "record": record.get("status") if record else None}
    db[iv.COLLECTION].update_one(
        {"_id": key},
        {"$set": {"status": "removed", "version": iv.VERSION, "removed_at": utcnow()}},
        upsert=True,
    )
    deleted = []
    for copy in copies:
        if copy == key or not iv.is_variant_key(copy, iv.original_stem(key)):
            raise RuntimeError(f"refusing to delete {copy!r}")
        client.delete_object(Bucket=bucket, Key=copy)
        deleted.append(copy)
    print(f"record set to removed; deleted {len(deleted)} copies", file=out)
    print("purge these addresses from the CDN:", file=out)
    for copy in deleted:
        print(f"  {cdn_base_url.rstrip('/')}/{copy}", file=out)
    return {"copies": copies, "deleted": deleted, "record": "removed"}


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("picture", help="the original's storage key (DEM/<type>-<N>.jpg) or its CDN address")
    parser.add_argument("--apply", action="store_true", help="take the copies down")
    return parser.parse_args(argv)


def main(argv: Iterable[str] | None = None, ask: Callable[[str], str] = input, out=sys.stdout) -> int:
    args = parse_args(argv)
    from scripts.backfill_image_variants import quiet_process

    quiet_process()
    key = resolve_key(args.picture)
    if not key:
        print(f"not a demonstration picture: {args.picture!r}", file=out)
        return 2
    from mielenosoitukset_fi.database_manager import DatabaseManager
    from mielenosoitukset_fi.utils import s3

    client = s3._s3_client
    if client is None:
        print("no storage client", file=sys.stderr)
        return 2
    db = DatabaseManager().get_instance().get_db()
    bucket = getattr(Config, "S3_BUCKET", "mielenosoitukset.fi")
    cdn = getattr(Config, "CDN_BASE_URL", "") or ""
    print(f"database: {db.name}", file=out)
    print(f"bucket: {bucket}", file=out)
    if args.apply and ask("type the database name to take the copies down: ").strip() != db.name:
        print("not confirmed; nothing changed", file=out)
        return 4
    run(key, db, client, bucket, cdn, args.apply, out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

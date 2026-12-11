"""Take down the card copies of one demonstration picture.

Runbook: "Taking down one picture's copies" in
docs/performance/velocity/image-variants-design.md.

Dry run by default: it shows the record and lists the copies stored under
``DEM/v1/<type>-<N>/``, and changes nothing. ``--apply`` asks for the database
name to be typed, then:

1. sets the ``media_variants`` record to ``removed``, so the API stops linking
   the copies and neither the job nor the backfill ever rebuilds them. If a
   build of this picture is running it changes and deletes nothing and exits
   with code 5: retry in a minute;
2. only then lists and deletes the copies, each checked to be a copy of this
   picture, and lists again: copies still present (exit code 6) mean run it
   again;
3. prints the copy addresses to purge from the CDN.

It never touches the original (``DEM/<type>-<N>.jpg``); removing that is a
separate decision. If the picture itself is the problem, take it off the
event first. Pages still cached in the API or the browser may link a deleted
copy for a while; such a card falls back to the original.

    sudo -u www-data env PYTHONPATH=. python3 scripts/remove_image_variants.py DEM/demo_pics-123.jpg
    sudo -u www-data env PYTHONPATH=. python3 scripts/remove_image_variants.py DEM/demo_pics-123.jpg --apply
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable, Iterable

from config import Config

EXIT_BUILD_RUNNING = 5  # a build holds the record: nothing was changed
EXIT_COPIES_LEFT = 6  # copies were still in storage after the delete: run again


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

    stem = iv.original_stem(key)
    record = db[iv.COLLECTION].find_one({"_id": key})
    status = record.get("status") if record else None
    print(f"picture: {key}", file=out)
    print(f"record: {status or 'none'}", file=out)
    if not apply:
        copies, other = stored_copies(client, bucket, key)
        print_copies(copies, other, out)
        if status == "building":
            print("a build of this picture is running (or crashed); --apply waits for it to finish", file=out)
        print("dry run: nothing changed; pass --apply to take the copies down", file=out)
        return {"code": 0, "copies": copies, "deleted": [], "record": status}
    # The record is flipped first, and only when no build holds it: a running build stores its copies
    # before it marks the record done, so they would otherwise appear after the listing below.
    if not iv.remove(db, key):
        print("a build of this picture is running: nothing changed, nothing deleted; retry in a minute", file=out)
        return {"code": EXIT_BUILD_RUNNING, "copies": [], "deleted": [], "record": "building"}
    copies, other = stored_copies(client, bucket, key)
    print_copies(copies, other, out)
    deleted = []
    for copy in copies:
        if copy == key or not iv.is_variant_key(copy, stem):
            raise RuntimeError(f"refusing to delete {copy!r}")
        client.delete_object(Bucket=bucket, Key=copy)
        deleted.append(copy)
    print(f"record set to removed; deleted {len(deleted)} copies", file=out)
    print("purge these addresses from the CDN:", file=out)
    for copy in deleted:
        print(f"  {cdn_base_url.rstrip('/')}/{copy}", file=out)
    left, _ = stored_copies(client, bucket, key)  # a crashed-claim build may still have been running
    if left:
        print(f"copies are still in storage ({len(left)}); run this again in a minute and purge these too:", file=out)
        for copy in left:
            print(f"  {cdn_base_url.rstrip('/')}/{copy}", file=out)
        return {"code": EXIT_COPIES_LEFT, "copies": copies, "deleted": deleted, "record": "removed", "left": left}
    return {"code": 0, "copies": copies, "deleted": deleted, "record": "removed"}


def print_copies(copies: list[str], other: list[str], out) -> None:
    print(f"copies in storage: {len(copies)}", file=out)
    for copy in copies:
        print(f"  {copy}", file=out)
    for item in other:
        print(f"  left alone (not a copy of this picture): {item}", file=out)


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
    return run(key, db, client, bucket, cdn, args.apply, out)["code"]


if __name__ == "__main__":
    sys.exit(main())

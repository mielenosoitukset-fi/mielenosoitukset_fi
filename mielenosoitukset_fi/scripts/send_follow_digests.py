"""Background job and command: weekly and instant digests for follow subscriptions.

    python -m mielenosoitukset_fi.scripts.send_follow_digests --dry-run

counts how many digests would be queued and sends nothing. A real run needs
FOLLOW_DIGEST_ENABLED (docs/follow-subscriptions.md).
"""
import argparse
import json

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils.follow_subscriptions import report, send_digests
from mielenosoitukset_fi.utils.logger import logger


def main(db=None, dry_run=False):
    db = db if db is not None else DatabaseManager().get_instance().get_db()
    result = send_digests(db, dry_run=dry_run)
    if result.get("queued"):
        logger.info("Queued %s follow digest(s)", result["queued"])
    if dry_run:
        result["report"] = report(db)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="count only, send nothing")
    print(json.dumps(main(dry_run=parser.parse_args().dry_run), default=str))

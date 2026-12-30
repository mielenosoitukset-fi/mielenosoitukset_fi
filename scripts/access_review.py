"""Ops tool for the admin account review (dry run unless --apply).

  python scripts/access_review.py stamp [--apply]     list/mark accounts with admin rights
  python scripts/access_review.py remind [--send]     preview or queue invitations and reminders
Prints ids, usernames and plain labels only: no emails or tokens.
"""
import argparse
import json
import sys
from pathlib import Path

from flask import Flask

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mielenosoitukset_fi.database_manager import DatabaseManager
from mielenosoitukset_fi.utils import access_review


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["stamp", "remind"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    # Match the web process's signing key, reply address, protected accounts and
    # flags without starting the web app, worker threads or scheduled jobs.
    app = Flask(__name__)
    app.config.from_object("config.Config")
    with app.app_context():
        db = DatabaseManager.get_instance().get_db()
        if args.command == "stamp":
            result = access_review.stamp(db, apply=args.apply)
        else:
            result = access_review.send_reminders(db, dry_run=not args.send)
            if args.send and not result["enabled"]:
                parser.error("Sending requires ACCESS_REVIEW_CONTACT_ENABLED and a configured SECRET_KEY.")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

"""Ops tool for the admin account review (dry run unless --apply).

  python scripts/access_review.py status              check switches and job registration, read-only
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


def rollout_status(app, db):
    """No personal information, mail or changes to the job registry."""
    def registered(key):
        return bool(db.background_jobs.find_one({"_id": key, "enabled": True}, {"_id": 1}))

    return {
        "enforced": access_review.enforced(),
        "mail": access_review._mail_enabled(),
        "reminders": str(app.config.get("ACCESS_REVIEW_REMINDERS_ENABLED")).lower() in {"1", "true", "on", "yes"},
        "scheduler": bool(app.config.get("ENABLE_BACKGROUND_JOBS") and not app.config.get("DISABLE_BACKGROUND_JOBS")),
        "reminder_job": registered("access_review_reminders"),
        "mail_job": registered("process_email_queue"),
        "enrolled": bool(db.users.find_one({"access_review.required": True}, {"_id": 1})),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["stamp", "remind", "status"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    # Match the web process's signing key, reply address, protected accounts and
    # flags without starting the web app, worker threads or scheduled jobs.
    app = Flask(__name__)
    app.config.from_object("config.Config")
    with app.app_context():
        db = DatabaseManager.get_instance().get_db()
        if args.command == "status":
            result = rollout_status(app, db)
        elif args.command == "stamp":
            result = access_review.stamp(db, apply=args.apply)
        else:
            result = access_review.send_reminders(db, dry_run=not args.send)
            if args.send and not result["enabled"]:
                parser.error("Sending requires ACCESS_REVIEW_CONTACT_ENABLED and a configured SECRET_KEY.")
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

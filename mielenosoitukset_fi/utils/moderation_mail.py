"""One private registered action-link family per moderation mail recipient."""
import re
from bson import ObjectId
from flask import current_app, has_request_context
from mielenosoitukset_fi.utils.system_teams import national_recipients


MAX_ATTEMPTS = 5


def preparing_submission(db, demo_id):
    """Go preparation may retry before the initial moderation job exists."""
    return db.demo_notifications_queue.find_one({
        "demo_id": demo_id, "notification_type": "go_submission_prepare",
        "$or": [
            {"status": {"$in": ["pending", "processing"]}},
            {"status": "error", "attempts": {"$lt": MAX_ATTEMPTS}},
        ],
    }, {"_id": 1}) is not None


def _initial_jobs(db, demo_id):
    ids = [str(demo_id)]
    if ObjectId.is_valid(str(demo_id)):
        ids.append(ObjectId(str(demo_id)))
    return db.demo_notifications_queue.find({
        "demo_id": {"$in": ids},
        "notification_type": {"$in": ["initial_submission", "city_assignment"]},
        "status": {"$in": ["pending", "processing", "completed", "delivery_unknown", "error"]},
    }, {"messages.recipients": 1, "status": 1, "attempts": 1, "delivered_indices": 1})


def _still_queued(job):
    return job["status"] in ("pending", "processing") or (
        job["status"] == "error" and job.get("attempts", 0) < MAX_ATTEMPTS)


def _addresses(messages):
    return {addr.strip().casefold() for message in messages for addr in message.get("recipients", []) if addr}


def initial_recipients(db, demo_id):
    """Return addresses the initial review mail has reached, excluding reminders.

    For a job that is still queued, only what it has delivered counts.
    """
    covered = set()
    for job in _initial_jobs(db, demo_id):
        messages = job.get("messages", [])
        if _still_queued(job) or job["status"] == "error":
            messages = [m for i, m in enumerate(messages) if i in job.get("delivered_indices", [])]
        covered |= _addresses(messages)
    return covered


def queued_recipients(db, demo_id):
    """Return addresses the initial review mail has yet to reach."""
    waiting = set()
    for job in _initial_jobs(db, demo_id):
        if _still_queued(job):
            waiting |= _addresses(m for i, m in enumerate(job.get("messages", []))
                                  if i not in job.get("delivered_indices", []))
    return waiting - initial_recipients(db, demo_id)


def _recipient_links(demo_id, recipient):
    """Build external links from background jobs that have no request context."""
    from mielenosoitukset_fi.admin.admin_demo_bp import (
        generate_demo_approve_link, generate_demo_preview_link, generate_demo_reject_link,
    )
    if has_request_context():
        return (generate_demo_approve_link(str(demo_id), recipient=recipient),
                generate_demo_preview_link(str(demo_id), recipient=recipient),
                generate_demo_reject_link(str(demo_id), recipient=recipient))
    base = current_app.config.get("GOD_AUTH_ORIGIN") or "https://mielenosoitukset.fi"
    with current_app.test_request_context(base_url=base):
        return (generate_demo_approve_link(str(demo_id), recipient=recipient),
                generate_demo_preview_link(str(demo_id), recipient=recipient),
                generate_demo_reject_link(str(demo_id), recipient=recipient))


def personalize_moderation_messages(db, demo_id, messages, *, national=False):
    result = []
    for message in messages:
        recipients = national_recipients(db) if national else [{"email": value} for value in message["recipients"]]
        seen = set()
        for recipient in recipients:
            email = recipient["email"].strip()
            if not email or email.casefold() in seen:
                continue
            seen.add(email.casefold())
            if not recipient.get("user_id"):
                user = db.users.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}, {"username": 1})
                if user:
                    recipient = {**recipient, "user_id": str(user["_id"]), "username": user.get("username")}
            approve_link, preview_link, reject_link = _recipient_links(demo_id, recipient)
            context = {**message["context"],
                "approve_link": approve_link, "preview_link": preview_link, "reject_link": reject_link}
            result.append({**message, "recipients": [email], "context": context})
    return result

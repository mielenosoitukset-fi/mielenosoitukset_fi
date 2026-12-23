"""Organiser details shown on the fundraising page, edited in campaign admin."""

from flask import current_app
from pymongo.errors import PyMongoError

ORGANISERS_ID = "fundraising_organisers"
MAX_NAMES = 1000
MAX_CONTACT = 300


def fundraising_organisers(db):
    """Stored details; empty strings when unset or unreadable."""
    try:
        state = db.campaign_settings.find_one({"_id": ORGANISERS_ID}) or {}
    except PyMongoError:
        current_app.logger.exception("Could not read fundraising organisers")
        state = {}
    return {
        key: value.strip() if isinstance(value, str) else ""
        for key, value in (("names", state.get("names")), ("contact", state.get("contact")))
    }

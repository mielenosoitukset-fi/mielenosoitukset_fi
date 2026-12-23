"""Organiser details shown on the fundraising page, edited in campaign admin."""

import re

from flask import current_app
from pymongo.errors import PyMongoError

ORGANISERS_ID = "fundraising_organisers"
MAX_NAMES = 1000
MAX_CONTACT = 300
# An e-mail address or a phone number; the same pattern as `contactParts` in frontend/src/app/fundraising.ts.
_LINKABLE = re.compile(
    r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|(?<![\w+])(?:\+|0)\d(?:[ -]?\d){5,13}(?!\w))", re.ASCII)


def contact_parts(contact):
    """``(text, href)`` pairs; only clear addresses and numbers get an href."""
    parts = []
    for index, text in enumerate(_LINKABLE.split(contact)):
        href = ""
        if index % 2:
            href = f"mailto:{text}" if "@" in text else "tel:" + re.sub(r"[ -]", "", text)
        if text:
            parts.append((text, href))
    return parts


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

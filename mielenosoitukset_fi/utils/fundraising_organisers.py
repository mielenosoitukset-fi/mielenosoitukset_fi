"""Organiser details shown on the fundraising page, edited in campaign admin."""

import re

from flask import current_app
from pymongo.errors import PyMongoError

ORGANISERS_ID = "fundraising_organisers"
MAX_NAMES = 1000
MAX_CONTACT = 300
# Linking rules; the same as `contactParts` in frontend/src/app/fundraising.ts.
# A wrong link is worse than none: whatever is not clearly whole stays plain text.
_SEGMENTS = re.compile(r"([,;()|]| / )")
_WORDS = re.compile(r"([ \t\r\n]+)")
_EMAIL = re.compile(r"(<?)([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})([.:!?>]*)")
# The number must end its segment and may only follow words without digits.
_PHONE = re.compile(
    r"([^0-9+]*[ \t\r\n:.]|[ \t\r\n]*)"
    r"(\+[0-9]+(?: [0-9]{1,3})?(?:[ -][0-9]{3,})*|0[0-9]+(?:[ -][0-9]{3,})?(?: [0-9]{3,})*)"
    r"(\.?[ \t\r\n]*)")


def _phone_parts(text):
    match = _PHONE.fullmatch(text)
    if match:
        number = re.sub(r"[ -]", "", match[2])
        digits = len(number.lstrip("+"))
        if (8 <= digits <= 15) if number.startswith("+") else (6 <= digits <= 11):
            return [(match[1], ""), (match[2], f"tel:{number}"), (match[3], "")]
    return [(text, "")]


def _segment_parts(segment):
    parts, rest = [], ""
    for word in _WORDS.split(segment):
        match = _EMAIL.fullmatch(word)
        if match:
            parts += _phone_parts(rest) + [(match[1], ""), (match[2], f"mailto:{match[2]}"), (match[3], "")]
            rest = ""
        else:
            rest += word
    return parts + _phone_parts(rest)


def contact_parts(contact):
    """``(text, href)`` pairs; only clear addresses and numbers get an href."""
    parts = []
    for index, segment in enumerate(_SEGMENTS.split(contact)):
        for text, href in [(segment, "")] if index % 2 else _segment_parts(segment):
            if not text:
                continue
            if parts and not href and not parts[-1][1]:
                parts[-1] = (parts[-1][0] + text, "")
            else:
                parts.append((text, href))
    return parts


def fundraising_organisers(db):
    """Stored details; empty strings when unset. ``unreadable`` marks a failed read."""
    unreadable = False
    try:
        state = db.campaign_settings.find_one({"_id": ORGANISERS_ID}) or {}
    except PyMongoError:
        current_app.logger.exception("Could not read fundraising organisers")
        state, unreadable = {}, True
    return {
        "unreadable": unreadable,
        **{
        key: value.strip() if isinstance(value, str) else ""
        for key, value in (("names", state.get("names")), ("contact", state.get("contact")))
        },
    }

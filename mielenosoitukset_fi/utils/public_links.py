"""Public links to demonstrations that answer without a redirect.

An occurrence of a public recurring series lives on the series page: the public
host answers ``/demonstration/<occurrence>`` with a 301 to
``/demonstration/<parent>/children?occurrence=<slug or id>``. Links we send out
(notifications, emails) point at that page directly, so a click does not pay a
redirect round trip first. The occurrence path keeps working through the 301.

The visibility rule is the sitemap's: the parent must match ``DEMO_FILTER`` in
``recu_demos``. Callers pass their own database handle so tests that replace a
module's ``mongo`` keep working.
"""

from __future__ import annotations

import re
from urllib.parse import quote

from bson import ObjectId
from flask import g, has_app_context, url_for

from mielenosoitukset_fi.utils.database import DEMO_FILTER
from mielenosoitukset_fi.utils.mail_links import mail_url_for

# The public API's identifier rule (go-api validIdentifier): a slug outside it
# is never used as an occurrence key, the id is.
_IDENTIFIER = re.compile(r"[A-Za-z0-9-]{1,200}")


def parent_series_publicly_visible(parent_id, db) -> bool:
    """Whether the recurring parent series is publicly visible (sitemap rule)."""
    if not parent_id or not ObjectId.is_valid(str(parent_id)):
        return False

    parent_oid = ObjectId(str(parent_id))
    cache = None
    if has_app_context():
        cache = getattr(g, "_series_visibility_cache", None)
        if cache is None:
            cache = g._series_visibility_cache = {}
        elif str(parent_oid) in cache:
            return cache[str(parent_oid)]

    visible = bool(db.recu_demos.find_one({"_id": parent_oid, **DEMO_FILTER}, {"_id": 1}))
    if cache is not None:
        cache[str(parent_oid)] = visible
    return visible


def _occurrence_key(demo: dict) -> str:
    slug = demo.get("slug")
    return slug if isinstance(slug, str) and _IDENTIFIER.fullmatch(slug) else str(demo.get("_id"))


def occurrence_page_url(demo: dict, db, *, external: bool = False) -> str | None:
    """The series page with this occurrence selected, or None.

    None means the demonstration is not an occurrence of a public series, and
    its own detail page is the right link. Needs an app context (``url_for``).
    ``external`` gives the absolute link for an email.
    """
    parent_id = demo.get("parent")
    if not parent_id or not parent_series_publicly_visible(parent_id, db):
        return None
    build = mail_url_for if external else url_for
    return build("siblings_meeting", parent=str(parent_id), occurrence=_occurrence_key(demo))


def public_demo_path(demo: dict, db) -> str:
    """Site-relative link to a demonstration's public page, without a redirect.

    Works outside a request (scheduled jobs build absolute links from it): the
    series page for an occurrence of a public series, else ``/demonstration/<id>``.
    """
    parent_id = demo.get("parent")
    if parent_id and parent_series_publicly_visible(parent_id, db):
        return f"/demonstration/{quote(str(parent_id), safe='')}/children?occurrence={quote(_occurrence_key(demo), safe='')}"
    return f"/demonstration/{quote(str(demo.get('_id')), safe='')}"

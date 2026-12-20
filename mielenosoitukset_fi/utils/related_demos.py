"""Links between demonstrations that are practically the same event.

An admin links two demonstrations (for example one occurrence of a recurring
series and a standalone listing of the same march). The link is stored on both
documents as ``related_demos``, a list of ObjectIds, so each public page can show
"Liittyy mielenosoitukseen: X". Titles and dates are never copied: the public
API resolves them at read time (``go-api/related.go``), so they cannot go stale.

The data model is deliberately plain (a symmetric list of ids) so other tools,
such as suggestions from moderation, can reuse it.
"""

from urllib.parse import parse_qs, urlsplit

from bson import ObjectId

from mielenosoitukset_fi.utils import public_cache
from mielenosoitukset_fi.utils.react_detail import resolve_any

MAX_RELATED = 10
FIELD = "related_demos"


class RelatedDemoError(ValueError):
    """The link cannot be made; the message is shown to the admin (Finnish)."""


def _identifier_from_text(raw: str):
    """Accept an id, slug, running number or a public demonstration URL."""
    raw = (raw or "").strip()
    if not raw or len(raw) > 500:
        return None
    if "/" not in raw and "?" not in raw:
        return raw
    parts = urlsplit(raw if "//" in raw else "//" + raw)
    occurrence = (parse_qs(parts.query).get("occurrence") or [""])[0].strip()
    if occurrence:
        return occurrence
    segments = [segment for segment in parts.path.split("/") if segment]
    if "demonstration" in segments:
        index = segments.index("demonstration")
        if index + 1 < len(segments):
            return segments[index + 1]
    return segments[-1] if segments else None


def resolve_target(db, raw: str):
    """Return the demonstration a pasted link, id, slug or number points to."""
    identifier = _identifier_from_text(raw)
    return resolve_any(db, identifier) if identifier else None


def related_ids(doc) -> list:
    values = (doc or {}).get(FIELD)
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, ObjectId)]


def link(db, first_id, second_id):
    """Link two demonstrations both ways. Returns True when something changed."""
    first_id, second_id = ObjectId(str(first_id)), ObjectId(str(second_id))
    if first_id == second_id:
        raise RelatedDemoError("Mielenosoitusta ei voi liittää itseensä.")
    first = db.demonstrations.find_one({"_id": first_id}, {FIELD: 1})
    second = db.demonstrations.find_one({"_id": second_id}, {FIELD: 1})
    if not first or not second:
        raise RelatedDemoError("Mielenosoitusta ei löytynyt.")
    if second_id in related_ids(first) and first_id in related_ids(second):
        return False
    if len(related_ids(first)) >= MAX_RELATED or len(related_ids(second)) >= MAX_RELATED:
        raise RelatedDemoError(f"Mielenosoitukseen voi liittää enintään {MAX_RELATED} toista mielenosoitusta.")
    db.demonstrations.update_one({"_id": first_id}, {"$addToSet": {FIELD: second_id}})
    db.demonstrations.update_one({"_id": second_id}, {"$addToSet": {FIELD: first_id}})
    # The related-demonstrations block shows on both pages.
    public_cache.invalidate_public_demo(first_id)
    public_cache.invalidate_public_demo(second_id)
    return True


def unlink(db, first_id, second_id):
    """Remove the link from both sides. Returns True when something changed."""
    first_id, second_id = ObjectId(str(first_id)), ObjectId(str(second_id))  # second may no longer exist
    changed = 0
    changed += db.demonstrations.update_one({"_id": first_id}, {"$pull": {FIELD: second_id}}).modified_count
    changed += db.demonstrations.update_one({"_id": second_id}, {"$pull": {FIELD: first_id}}).modified_count
    public_cache.invalidate_public_demo(first_id)
    public_cache.invalidate_public_demo(second_id)
    return bool(changed)


def admin_rows(db, doc) -> list[dict]:
    """The linked demonstrations as the command center lists them (any state)."""
    ids = related_ids(doc)
    if not ids:
        return []
    rows = {row["_id"]: row for row in db.demonstrations.find(
        {"_id": {"$in": ids}}, {"title": 1, "date": 1, "city": 1, "slug": 1, "approved": 1, "cancelled": 1})}
    return [{"id": str(rows[item]["_id"]), "title": rows[item].get("title"), "date": rows[item].get("date"),
             "city": rows[item].get("city"), "approved": bool(rows[item].get("approved")),
             "cancelled": bool(rows[item].get("cancelled"))}
            for item in ids if item in rows]


def repoint_after_merge(db, primary_id, secondary_ids) -> None:
    """After a merge deleted the secondaries, move their links to the primary.

    Demonstrations that were linked to a deleted secondary end up linked to the
    primary instead (both ways); no entry is left pointing at a missing demo.
    """
    primary = ObjectId(str(primary_id))
    gone = [ObjectId(str(value)) for value in secondary_ids if ObjectId.is_valid(str(value))]
    gone = [value for value in gone if value != primary]
    if not gone:
        return
    holders = list(db.demonstrations.find({FIELD: {"$in": gone}}, {"_id": 1}))
    for holder in holders:
        if holder["_id"] == primary:
            continue
        db.demonstrations.update_one({"_id": holder["_id"]}, {"$addToSet": {FIELD: primary}})
        db.demonstrations.update_one({"_id": primary}, {"$addToSet": {FIELD: holder["_id"]}})
    db.demonstrations.update_many({FIELD: {"$in": gone}}, {"$pull": {FIELD: {"$in": gone}}})
    for affected in {primary, *(holder["_id"] for holder in holders)}:
        public_cache.invalidate_public_demo(affected)

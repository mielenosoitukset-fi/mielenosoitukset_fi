"""Moderator rules and guidelines with a git-like version history.

``moderation_rules`` holds the current text of each rule. ``moderation_rule_versions``
is insert-only: every save adds one row (slug, version number, full text, change
note, author, time), so any earlier text can be read and compared. Two admins
cannot both write the same version number: a unique index on (slug, version)
rejects the second save with ``RuleConflict``.

A case note or a reject/close reason can link to a rule. The link stores the
slug, title and version at that moment (``rule_ref``), so the case keeps pointing
at the wording that was in force when the decision was made.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError

from mielenosoitukset_fi.utils.time_utils import utcnow

RULES = "moderation_rules"
VERSIONS = "moderation_rule_versions"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
TITLE_MAX = 120
BODY_MAX = 20000
NOTE_MAX = 300
MAX_VERSION = 1_000_000


def can_read(user) -> bool:
    """Who may read rules and attach them to cases: global case access only.

    Organisation admins and city-scoped users have case access of their own but
    never see the internal rules, so they cannot attach them either.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    from mielenosoitukset_fi.utils.wrappers import has_global_permission

    return has_global_permission(user, "LIST_CASES")


class RuleError(ValueError):
    """Input that cannot be saved; the message is shown to the admin."""


class RuleConflict(RuleError):
    """Someone else saved a newer version first."""


def ensure_indexes(db) -> None:
    db[RULES].create_index("slug", unique=True)
    db[VERSIONS].create_index([("slug", 1), ("version", -1)], unique=True)


def _clean(title: Any, body: Any, note: Any) -> tuple[str, str, str]:
    title = str(title or "").strip()
    body = str(body or "").replace("\r\n", "\n").strip()
    note = str(note or "").strip()
    if not title:
        raise RuleError("Anna säännölle otsikko.")
    if len(title) > TITLE_MAX:
        raise RuleError(f"Otsikko on liian pitkä (enintään {TITLE_MAX} merkkiä).")
    if not body:
        raise RuleError("Kirjoita säännön teksti.")
    if len(body) > BODY_MAX:
        raise RuleError(f"Teksti on liian pitkä (enintään {BODY_MAX} merkkiä).")
    if not note:
        raise RuleError("Kirjoita muutosmerkintä: mitä muutit ja miksi.")
    if len(note) > NOTE_MAX:
        raise RuleError(f"Muutosmerkintä on liian pitkä (enintään {NOTE_MAX} merkkiä).")
    return title, body, note


def list_rules(db) -> List[dict]:
    return list(db[RULES].find({}, {"body": 0}).sort("title", 1))


def get_rule(db, slug: str) -> Optional[dict]:
    if not SLUG_RE.match(str(slug or "")):
        return None
    return db[RULES].find_one({"slug": slug})


def get_version(db, slug: str, version: int) -> Optional[dict]:
    return db[VERSIONS].find_one({"slug": slug, "version": int(version)})


def versions(db, slug: str) -> List[dict]:
    """All versions, newest first, without the full text."""
    return list(db[VERSIONS].find({"slug": slug}, {"body": 0}).sort("version", -1))


def _record(db, slug, version, title, body, note, user) -> dict:
    doc = {
        "slug": slug,
        "version": version,
        "title": title,
        "body": body,
        "change_note": note,
        "author": user,
        "at": utcnow(),
    }
    db[VERSIONS].insert_one(doc)
    return doc


def create_rule(db, slug, title, body, note, user: str) -> dict:
    slug = str(slug or "").strip().lower()
    if not SLUG_RE.match(slug):
        raise RuleError("Tunnus saa sisältää vain pieniä kirjaimia a–z, numeroita ja viivoja (2–63 merkkiä).")
    title, body, note = _clean(title, body, note)
    ensure_indexes(db)
    try:
        doc = _record(db, slug, 1, title, body, note, user)
    except DuplicateKeyError:
        raise RuleConflict("Tällä tunnuksella on jo sääntö.")
    db[RULES].insert_one(
        {"slug": slug, "title": title, "body": body, "version": 1,
         "created_at": doc["at"], "updated_at": doc["at"], "updated_by": user}
    )
    return doc


def update_rule(db, slug, title, body, note, user: str, expected_version: int) -> dict:
    current = get_rule(db, slug)
    if not current:
        raise RuleError("Sääntöä ei löytynyt.")
    if int(current["version"]) != int(expected_version):
        raise RuleConflict("Joku muu ehti tallentaa uuden version. Lataa sivu uudelleen ja tee muutos uudestaan.")
    title, body, note = _clean(title, body, note)
    if title == current["title"] and body == current["body"]:
        raise RuleError("Mikään ei muuttunut.")
    ensure_indexes(db)
    new_version = int(current["version"]) + 1
    try:
        doc = _record(db, slug, new_version, title, body, note, user)
    except DuplicateKeyError:
        raise RuleConflict("Joku muu ehti tallentaa uuden version. Lataa sivu uudelleen ja tee muutos uudestaan.")
    db[RULES].update_one(
        {"slug": slug},
        {"$set": {"title": title, "body": body, "version": new_version,
                  "updated_at": doc["at"], "updated_by": user}},
    )
    return doc


def diff_lines(old: str, new: str) -> List[dict]:
    """Line diff as ``[{"kind": "add"|"del"|"same", "text": ...}]``."""
    rows = []
    for line in difflib.ndiff(old.splitlines(), new.splitlines()):
        tag, text = line[:2], line[2:]
        if tag == "? ":
            continue
        rows.append({"kind": {"+ ": "add", "- ": "del"}.get(tag, "same"), "text": text})
    return rows


def rule_ref(db, slug: Any) -> Optional[dict]:
    """The link stored on a case: slug, title and the version in force now.

    Returns ``None`` for an empty slug and raises ``RuleError`` for an unknown one.
    """
    slug = str(slug or "").strip()
    if not slug:
        return None
    rule = get_rule(db, slug)
    if not rule:
        raise RuleError("Valittua sääntöä ei löytynyt.")
    return {"slug": rule["slug"], "title": rule["title"], "version": int(rule["version"])}


def choices(db) -> List[tuple]:
    return [(r["slug"], r["title"]) for r in list_rules(db)]


def count_case_links(db, slug: str) -> int:
    return db.cases.count_documents(
        {"$or": [{"action_logs.rule.slug": slug}, {"case_history.metadata.rule.slug": slug}]}
    )

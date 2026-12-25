"""Full change record of background job runs (``background_job_changes``).

``audit_events`` holds the command a job sent (the update operators) and ages
out after ``AUDIT_RETENTION_DAYS``. The detailed log of every background job
should show what the job actually changed, for every job and every collection,
and be kept in full. So each write made inside a
job run (``audit_scope("job", ...)``) is also recorded here, with the stored
documents read before and after the write:

* ``docs``: one entry per touched document with the fields that really changed
  (old and new value). Created documents list their fields, deleted documents
  the fields they had.
* no TTL index: these records are kept for good, like the other security logs.

What is never stored: values under secret-looking keys, password hashes,
network identifiers (all handled by ``audit_trail.redact``) and personal
details. A field that holds an e-mail address, phone number, name or street
address, or a string shaped like an e-mail address or phone number, is shown as
``[henkilötieto]``: the log says the field changed, not what it held. That keeps
the retention jobs honest: a job that wipes personal data cannot leave a copy of
it in a log that never expires.

Values are stored on an allowlist basis: ids, numbers, booleans, timestamps and
short strings are kept (after the personal-data rules); long free text in
collections other than public listings is replaced by its length, and the
credential collections keep only ids, timestamps and flags. Deleted and created
documents follow the same rules.

The documents are read before the write and again after it, not atomically: a
write by another process in between is attributed to the job. Reading needs two
extra queries per write, only inside job runs.
A write that touches more than ``DOC_CAP`` documents is recorded with the first
``DOC_CAP`` and ``docs_truncated`` set; the command itself stays in full in
``change``.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from bson import ObjectId

from mielenosoitukset_fi.utils.audit_trail import (
    AUDIT_COLLECTION,
    SECRET_COLLECTIONS,
    MAX_LIST,
    REDACTED,
    redact,
)

JOB_CHANGES_COLLECTION = "background_job_changes"
DOC_CAP = 100
PERSONAL = "[henkilötieto]"

# Collections a job run writes about itself; not changes made by the job.
JOB_BOOKKEEPING = frozenset(
    {AUDIT_COLLECTION, JOB_CHANGES_COLLECTION, "background_job_runs", "background_jobs",
     "background_job_leader"}
)
# Bookkeeping fields every save touches.
_NOISE_FIELDS = {"_id", "updated_at", "last_modified", "modified_at"}

_PERSONAL_KEY = re.compile(
    r"(e_?mail|sahkoposti|phone|puhelin|tel$|(^|_)(first|last|full|real|display)_?name|"
    r"^name$|username|address|osoite|street|postal|zip|birth|syntym|contact|reporter|"
    r"recipient|sender)",
    re.IGNORECASE,
)
_PERSONAL_VALUE = re.compile(
    r"^[^@\s]+@[^@\s]+\.[^@\s]+$|^(\+\d|0)[\d\s\-]{7,}$"  # phone-shaped: leading + or 0, not ids or epoch times
)
# Public listings carry venue addresses and organiser names on purpose; only
# direct contact details are hidden there.
_PUBLIC_COLLECTIONS = frozenset({"demonstrations", "organizations"})
_CONTACT_KEY = re.compile(
    r"(e_?mail|sahkoposti|phone|puhelin|tel$|submitter|reporter|reported_by|author_name|creator_name|sender)",
    re.IGNORECASE,
)


def _flat(value: Any, prefix: str = "", out: Optional[Dict[str, Any]] = None, depth: int = 0) -> Dict[str, Any]:
    """Nested dicts to dotted paths; lists and scalars stay whole."""
    out = {} if out is None else out
    if isinstance(value, dict) and value and depth < 6:
        for key, item in value.items():
            _flat(item, f"{prefix}.{key}" if prefix else str(key), out, depth + 1)
    elif prefix:
        out[prefix] = value
    return out


# Outside public listings a string is kept only under a key that holds a code or
# a state, never free text. Everything else is reduced to its length.
_SAFE_TEXT_KEY = re.compile(
    r"(^|\.|_)(status|state|type|kind|role|result|outcome|stage|phase|level|priority|category|"
    r"action|event|source|channel|lang|language|locale|slug|key|job|mode|method|trigger|"
    r"reason_code|city_key|cities)(s|_id|_key)?$|_ids?$|^_?id$",
    re.IGNORECASE,
)
SHORT_TEXT = 40
_NUMERIC_SECRET_KEY = re.compile(
    r"(pass|pwd|hash|secret|token|cookie|session|otp|totp|(^|_)pin($|_)|recovery|(^|_)codes?($|_)|"
    r"api_?key|private|signature|nonce|challenge|seal|credential)",
    re.IGNORECASE,
)
_COUNTER_KEY = re.compile(r"(count|tries|attempts|uses|version|ttl|max|limit|age)", re.IGNORECASE)


def _value(field: str, value: Any, collection: str) -> Any:
    """One stored value, safe for a log that never expires (allowlist rules)."""
    if value is None or isinstance(value, (bool, ObjectId)):
        return value
    last = field.rsplit(".", 1)[-1]
    pattern = _CONTACT_KEY if collection in _PUBLIC_COLLECTIONS else _PERSONAL_KEY
    if isinstance(value, datetime):
        return PERSONAL if pattern.search(last) else value  # timestamps are kept (a birth date is not)
    if isinstance(value, (int, float)):
        # Numeric secrets (a PIN, an OTP, a numeric token) and the numbers of credential collections;
        # counters stay visible. Phone numbers and similar under personal keys.
        if _NUMERIC_SECRET_KEY.search(last):
            return REDACTED
        if collection in SECRET_COLLECTIONS and not _COUNTER_KEY.search(last):
            return REDACTED
        return PERSONAL if pattern.search(last) else value
    if isinstance(value, (dict, list, tuple)):
        return scrub_tree(value, field, collection)
    if isinstance(value, str) and _ORGANISER_ENTRY.search(field):
        return PERSONAL  # an organiser stored as plain text has no organisation link
    if collection in SECRET_COLLECTIONS:
        return redact(value, secret_collection=True, key=field)
    if pattern.search(last):
        return PERSONAL
    scrubbed = _personal_values(redact(value, key=field))
    if isinstance(scrubbed, str) and collection not in _PUBLIC_COLLECTIONS:
        if scrubbed in (PERSONAL, REDACTED):
            return scrubbed
        if not (_SAFE_TEXT_KEY.search(field) and len(scrubbed) <= SHORT_TEXT):
            return f"[teksti, {len(scrubbed)} merkkiä]"
    return scrubbed


_EMAIL_IN_TEXT = re.compile(r"[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+")


_PHONE_IN_TEXT = re.compile(r"(?<![\w.+-])(?:\+\d{1,3}|0)[\s-]?\d{1,3}(?:[\s-]?\d{2,4}){2,3}(?![\w-])")


def _personal_values(value: Any) -> Any:
    if isinstance(value, str):
        if _PERSONAL_VALUE.match(value.strip()):
            return PERSONAL
        return _PHONE_IN_TEXT.sub(PERSONAL, _EMAIL_IN_TEXT.sub(PERSONAL, value))
    if isinstance(value, list):
        return [_personal_values(v) for v in value]
    if isinstance(value, dict):
        return {k: _personal_values(v) for k, v in value.items()}
    return value


# An organiser entry of a demonstration, and a field addressed inside one.
_ORGANISER_ENTRY = re.compile(r"(^|\.)organizers(\.(\d+|\$(\[\w*\])?))?$")
_ORGANISER_FIELD = re.compile(r"(^|\.)organizers\.")


def scrub_tree(value: Any, key: str, collection: str, hidden: bool = False) -> Any:
    """Apply the personal-data rules to a nested structure (commands, filters, lists).

    Keys are checked at every level, also inside lists of records and under
    update operators (``$set`` passes its parent key on), so the command body
    keeps nothing the document view would hide. Organiser details are readable
    only for an organiser that is linked to an organisation and not private;
    ``hidden`` carries that down to every nested value.
    """
    if isinstance(value, dict):
        if value.get("is_private") is True:
            hidden = True
        elif (_ORGANISER_ENTRY.search(key) and not value.get("organization_id")
              and not all(str(k).startswith("$") for k in value)):
            hidden = True
        out = {}
        for k, v in value.items():
            k = str(k)
            child = key if k.startswith("$") else (f"{key}.{k}" if key else k)
            inside = hidden or bool(_ORGANISER_FIELD.search(k))
            if inside and isinstance(v, str) and not _SAFE_TEXT_KEY.search(k):
                out[k] = PERSONAL
                continue
            out[k] = scrub_tree(v, child, collection, inside)
        return out
    if isinstance(value, (list, tuple)):
        items = [PERSONAL if hidden and isinstance(v, str) and not _SAFE_TEXT_KEY.search(key)
                 else scrub_tree(v, key, collection, hidden) for v in list(value)[:MAX_LIST]]
        if len(value) > MAX_LIST:
            items.append(f"…[{len(value)} items]")
        return items
    return _value(key, value, collection) if key else _personal_values(value)


def _hide_text(value: Any, key: str) -> Any:
    """A value of a private document: text is hidden at every level, codes and ids stay."""
    if isinstance(value, dict):
        return {k: _hide_text(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_hide_text(v, key) for v in value]
    if isinstance(value, str) and not _SAFE_TEXT_KEY.search(key):
        return PERSONAL
    return value


def doc_entry(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]], collection: str) -> Optional[Dict[str, Any]]:
    """Fields that differ between two stored versions, or None when nothing real changed."""
    doc_id = (after or before or {}).get("_id")
    if doc_id is None:
        return None
    flat_before = _flat(before) if before else {}
    flat_after = _flat(after) if after else {}
    fields: List[Dict[str, Any]] = []
    for field in sorted(set(flat_before) | set(flat_after)):
        if field in _NOISE_FIELDS or field.rsplit(".", 1)[-1] in _NOISE_FIELDS:
            continue
        old, new = flat_before.get(field), flat_after.get(field)
        if before and after and old == new:
            continue
        entry: Dict[str, Any] = {"field": field}
        if before is not None and field in flat_before:
            entry["before"] = _value(field, old, collection)
        if after is not None and field in flat_after:
            entry["after"] = _value(field, new, collection)
        fields.append(entry)
    if before and after and not fields:
        return None  # only bookkeeping timestamps moved
    if (before or {}).get("is_private") is True or (after or {}).get("is_private") is True:
        for entry in fields:
            for side in ("before", "after"):
                if side in entry:
                    entry[side] = _hide_text(entry[side], entry["field"])
    kind = "create" if before is None else ("delete" if after is None else "update")
    return {"id": doc_id, "kind": kind, "fields": fields[:MAX_LIST * 2]}


# --------------------------------------------------------------------------- #
# Reading the documents around a write
# --------------------------------------------------------------------------- #
MAX_FILTERS = 5


def _filters(command_name: str, command: Dict[str, Any]) -> List[tuple]:
    """(filter, how many documents the statement can touch: 1 or many)."""
    if command_name == "update":
        return [(u.get("q") or {}, DOC_CAP + 1 if u.get("multi") else 1) for u in (command.get("updates") or [])]
    if command_name == "delete":
        return [(d.get("q") or {}, DOC_CAP + 1 if d.get("limit", 1) == 0 else 1)
                for d in (command.get("deletes") or [])]
    if command_name in ("findAndModify", "findandmodify"):
        return [(command.get("query") or {}, 1)]
    return []


def capture_before(sink: Any, db_name: str, collection: str, command_name: str,
                   command: Dict[str, Any]) -> Dict[str, Any]:
    """Documents a write is about to change, read before it runs."""
    reader = getattr(sink, "read_docs", None)
    docs: Dict[Any, Dict[str, Any]] = {}
    truncated = False
    if reader is None:
        return {"docs": docs, "truncated": False, "known": False}
    known = True
    filters = _filters(command_name, command)
    if len(filters) > MAX_FILTERS:
        truncated = True
        known = False  # the rest of a large bulk is not read
    for flt, limit in filters[:MAX_FILTERS]:
        found = reader(db_name, collection, flt, limit)
        if found is None:
            known = False
            continue
        for doc in found:
            if len(docs) >= DOC_CAP:
                truncated = True
                break
            docs[doc["_id"]] = doc
    return {"docs": docs, "truncated": truncated, "known": known}


MAX_DOCS_BYTES = 2_000_000  # far below MongoDB's 16 MB document limit


def _fit_size(docs: List[Dict[str, Any]], truncated: bool):
    """Drop trailing documents until the record is safe to insert."""
    import json

    while docs and len(json.dumps(docs, default=str)) > MAX_DOCS_BYTES:
        docs = docs[: max(1, len(docs) // 2)] if len(docs) > 1 else []
        truncated = True
    return docs, truncated


def build_change(entry: Dict[str, Any], before: Dict[str, Any], sink: Any, db_name: str) -> Optional[Dict[str, Any]]:
    """The ``background_job_changes`` document for one finished write, or None."""
    collection = entry.get("collection")
    op = entry.get("op")
    via = entry.get("via") or {}
    outcome = entry.get("outcome") or {}
    if via.get("kind") != "job" or not collection or collection in JOB_BOOKKEEPING:
        return None
    if str(op).startswith("ddl:") or op == "aggregate_out":
        docs: List[Dict[str, Any]] = []
        truncated = False
        known = True
    else:
        before_docs = (before or {}).get("docs") or {}
        truncated = bool((before or {}).get("truncated"))
        known = bool((before or {}).get("known", True))
        after_docs: Dict[Any, Dict[str, Any]] = {}
        if op == "insert":
            ids = list(entry.get("doc_ids") or [])
            known = True
        else:
            ids = list(before_docs) + [i for i in (outcome.get("upserted") or []) if i not in before_docs]
            if outcome.get("doc_id") is not None and outcome["doc_id"] not in ids:
                ids.append(outcome["doc_id"])
        fetch = getattr(sink, "read_docs", None)
        failed = not outcome.get("ok", True) or bool(outcome.get("errors"))
        after_known = fetch is not None and bool(ids)
        if after_known and not failed:
            found = fetch(db_name, collection, {"_id": {"$in": ids[:DOC_CAP]}}, DOC_CAP)
            if found is None:
                after_known = False
            else:
                after_docs = {d["_id"]: d for d in found}
        if failed or (ids and not after_known):
            known = False  # nothing reliable to attribute to this write
            ids = []
        docs = []
        for doc_id in ids[:DOC_CAP]:
            old = before_docs.get(doc_id)
            new = after_docs.get(doc_id)
            if op == "delete" and new is not None:
                continue  # still there: the delete did not take this one
            if old is None and new is None:
                continue
            item = doc_entry(old, new, collection)
            if item:
                docs.append(item)
    if op == "update" and not docs and known and not truncated and outcome.get("ok", True):
        return None  # the write only moved bookkeeping fields (updated_at): no change to record
    docs, truncated = _fit_size(docs, truncated)
    run_id = via.get("run_id")
    change = {
        "v": 1,
        "at": entry.get("at"),
        "job_key": via.get("name"),
        "run_id": str(run_id) if run_id else None,
        "triggered_by": via.get("triggered_by"),
        "collection": collection,
        "op": op,
        "doc_ids": entry.get("doc_ids") or [],
        "docs": docs,
        "docs_truncated": truncated,
        "docs_known": known,
        "count": entry.get("count"),
        "outcome": outcome,
        "change": scrub_tree(entry.get("change"), "", collection),
        "filter": scrub_tree(entry.get("filter"), "", collection),
        "host": via.get("host"),
        "pid": via.get("pid"),
    }
    return change


def summarize(db, job_key: str, run_ids: Iterable[str]) -> Dict[str, Dict[str, int]]:
    """run_id -> {"events": n, "docs": n} for the run list."""
    ids = [str(r) for r in run_ids if r]
    if not ids:
        return {}
    rows = db[JOB_CHANGES_COLLECTION].aggregate([
        {"$match": {"job_key": job_key, "run_id": {"$in": ids}}},
        {"$group": {"_id": "$run_id", "events": {"$sum": 1},
                    "docs": {"$sum": {"$size": {"$ifNull": ["$docs", []]}}}}},
    ])
    return {r["_id"]: {"events": r["events"], "docs": r["docs"]} for r in rows}

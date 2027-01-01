"""Reduced, JSON-safe view of the background jobs for read-only clients.

Takes the dictionaries from ``BackgroundJobManager.list_jobs()`` and copies only
the fields named below. Run messages, who triggered a run and any other stored
field are deliberately left out. Uses only the standard library.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from typing import Any

PLAIN_FIELDS = (
    "key",
    "name",
    "enabled",
    "allow_manual_trigger",
    "trigger",
    "trigger_args",
    "last_run_status",
    "last_duration_seconds",
)
TIME_FIELDS = ("last_run_started_at", "last_run_finished_at", "next_run_at")


def _iso_time(value: Any) -> str | None:
    """Return ISO 8601 text with an offset; a time without a zone is UTC."""
    if not isinstance(value, datetime):
        return None
    if value.utcoffset() is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, datetime):
        return _iso_time(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if value is None or isinstance(value, (str, int)):
        return value
    return str(value)


def shape_job(job: dict[str, Any]) -> dict[str, Any]:
    """Return the allowed fields of one job."""
    shaped = {field: _json_safe(job.get(field)) for field in PLAIN_FIELDS}
    shaped.update({field: _iso_time(job.get(field)) for field in TIME_FIELDS})
    return shaped


def job_status(jobs: list[dict[str, Any]], key: str | None = None) -> dict[str, Any]:
    """Return ``{"items": [...]}``, or the one job named by ``key``.

    Raises ``LookupError`` when ``key`` is given and no job has it.
    """
    if key is None:
        return {"items": [shape_job(job) for job in jobs]}
    for job in jobs:
        if job.get("key") == key:
            return shape_job(job)
    raise LookupError("Background job not found")

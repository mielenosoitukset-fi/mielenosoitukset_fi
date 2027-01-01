import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi" / "background_jobs" / "status_view.py"
_SPEC = importlib.util.spec_from_file_location("background_job_status_view", _PATH)
status_view = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(status_view)

FIELDS = {
    "key",
    "name",
    "enabled",
    "allow_manual_trigger",
    "trigger",
    "trigger_args",
    "last_run_status",
    "last_run_started_at",
    "last_run_finished_at",
    "last_duration_seconds",
    "next_run_at",
}


def _job(**overrides):
    job = {
        "key": "demo_sche",
        "name": "Reminders",
        "description": "not for the answer",
        "enabled": True,
        "allow_manual_trigger": False,
        "allow_interval_override": True,
        "trigger": "interval",
        "trigger_args": {"minutes": 5},
        "last_run_status": "success",
        "last_run_started_at": datetime(2026, 1, 2, 3, 4, 5),
        "last_run_finished_at": datetime(2026, 1, 2, 3, 4, 7),
        "last_run_triggered_by": "not for the answer",
        "last_duration_seconds": 2.0,
        "last_message": "not for the answer",
        "trace": "not for the answer",
        "next_run_at": datetime(2026, 1, 2, 5, 9, 5, tzinfo=timezone(timedelta(hours=2))),
    }
    job.update(overrides)
    return job


def test_only_the_allowed_fields_are_returned():
    item = status_view.job_status([_job()])["items"][0]

    assert set(item) == FIELDS
    assert "not for the answer" not in json.dumps(item)
    assert item["key"] == "demo_sche"
    assert item["name"] == "Reminders"
    assert item["enabled"] is True
    assert item["allow_manual_trigger"] is False
    assert item["trigger"] == "interval"
    assert item["trigger_args"] == {"minutes": 5}
    assert item["last_run_status"] == "success"
    assert item["last_duration_seconds"] == 2.0


def test_times_are_iso_text_with_an_offset():
    item = status_view.job_status([_job()])["items"][0]

    assert item["last_run_started_at"] == "2026-01-02T03:04:05+00:00"
    assert item["last_run_finished_at"] == "2026-01-02T03:04:07+00:00"
    assert item["next_run_at"] == "2026-01-02T03:09:05+00:00"


def test_missing_values_are_null():
    item = status_view.job_status([{"key": "new_job"}])["items"][0]

    assert set(item) == FIELDS
    assert all(item[field] is None for field in FIELDS - {"key"})


def test_answer_can_be_written_as_json():
    job = _job(
        trigger_args={"start_date": datetime(2026, 1, 1), "timezone": timezone.utc, "days": (1, 2)},
        last_duration_seconds=float("nan"),
    )

    answer = status_view.job_status([job])

    json.dumps(answer, allow_nan=False)
    assert answer["items"][0]["trigger_args"] == {
        "start_date": "2026-01-01T00:00:00+00:00",
        "timezone": "UTC",
        "days": [1, 2],
    }
    assert answer["items"][0]["last_duration_seconds"] is None


def test_source_jobs_are_not_changed():
    job = _job()
    before = dict(job)

    status_view.job_status([job])

    assert job == before


def test_key_returns_that_one_job():
    jobs = [_job(), _job(key="hide_past")]

    answer = status_view.job_status(jobs, "hide_past")

    assert set(answer) == FIELDS
    assert answer["key"] == "hide_past"


def test_unknown_key_raises_lookup_error():
    for key in ("missing", "", 7):
        try:
            status_view.job_status([_job()], key)
        except LookupError:
            continue
        raise AssertionError(f"no LookupError for {key!r}")

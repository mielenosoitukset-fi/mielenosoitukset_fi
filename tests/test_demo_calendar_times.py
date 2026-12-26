"""The calendar file of a demonstration: its end time, its time zone and the
reminder e-mail attachment (REQ-2026-0835). All events here are made up."""
import io
from datetime import date, time
from types import SimpleNamespace

import pytest
from bson import ObjectId

from mielenosoitukset_fi.scripts import send_demo_reminders
from mielenosoitukset_fi.scripts.send_demo_reminders import generate_ical_event


def _lines(ical, *names):
    return [line for line in ical.split("\n") if line.split(":")[0] in names]


def _times(start_date, start_time, **end):
    ical = generate_ical_event("Marssi", start_date, start_time, "Helsinki", "Tori", **end)
    return _lines(ical, "DTSTART", "DTEND")


@pytest.mark.parametrize("end_date", [None, "", "2026-12-29"])
@pytest.mark.parametrize("start_time, end_time", [("17:00", "18:00"), ("17:00:00", "18:00:00")])
def test_same_day_event_ends_at_its_end_time(end_date, start_time, end_time):
    ical = generate_ical_event("Marssi", "2026-12-29", start_time, "Helsinki", "Tori",
                               end_date=end_date, end_time=end_time)
    assert _lines(ical, "DTSTART", "DTEND", "LOCATION") == [
        "DTSTART:20261229T150000Z", "DTEND:20261229T160000Z", "LOCATION:Tori, Helsinki"]


# "17:00" equals the start: a calendar event must end after it starts.
@pytest.mark.parametrize("end_time", [None, "", "16:00", "17:00", "illalla", "25:00"])
def test_same_day_event_without_usable_end_time_lasts_two_hours(end_time):
    assert _times("2026-12-29", "17:00", end_time=end_time) == [
        "DTSTART:20261229T150000Z", "DTEND:20261229T170000Z"]


@pytest.mark.parametrize("end_time, expected", [
    ("18:00", "20261231T160000Z"),
    # An earlier clock time than the start is fine on a later day.
    ("09:00", "20261231T070000Z"),
    # Without an end time: the start time on the last day plus two hours.
    (None, "20261231T170000Z"),
])
def test_multi_day_event_keeps_its_wall_clock_times(end_time, expected):
    assert _times("2026-12-29", "17:00", end_date="2026-12-31", end_time=end_time) == [
        "DTSTART:20261229T150000Z", f"DTEND:{expected}"]


def test_winter_time_is_utc_plus_two():
    assert _times("2027-01-15", "12:00", end_time="14:30") == [
        "DTSTART:20270115T100000Z", "DTEND:20270115T123000Z"]


def test_summer_time_is_utc_plus_three():
    assert _times("2027-07-15", "12:00", end_time="14:30") == [
        "DTSTART:20270715T090000Z", "DTEND:20270715T113000Z"]


def test_multi_day_event_over_the_summer_time_change():
    # Summer time starts on 28 March 2027: each end has its own offset.
    assert _times("2027-03-27", "12:00", end_date="2027-03-29", end_time="12:00") == [
        "DTSTART:20270327T100000Z", "DTEND:20270329T090000Z"]


@pytest.mark.parametrize("end_date, end_time, expected", [
    (None, "18:00:00", "20261229T160000Z"),
    ("2026-12-31", "18:00:00", "20261231T160000Z"),
])
def test_reminder_attachment_uses_end_date_and_end_time(monkeypatch, end_date, end_time, expected):
    written = io.StringIO()
    written.close = lambda: None  # keep the text readable after the with block
    calls = []
    monkeypatch.setattr(send_demo_reminders, "open", lambda *a, **k: written, raising=False)
    monkeypatch.setattr(send_demo_reminders, "public_demo_path", lambda doc, database: None)
    monkeypatch.setattr(send_demo_reminders, "scheduler",
                        SimpleNamespace(enterabs=lambda *a, argument=(): calls.append(argument)))
    demo = SimpleNamespace(_id=ObjectId(), title="Marssi", date="2026-12-29", start_time="17:00:00",
                           end_date=end_date, end_time=end_time, city="Helsinki", address="Tori",
                           description="")
    db = {"demo_reminders": SimpleNamespace(update_one=lambda *a, **k: None)}
    send_demo_reminders.schedule_reminder({"_id": ObjectId(), "user_email": "muistutus@example.test"},
                                          demo, date(2026, 12, 29), time(17, 0), "day_of", db)
    assert f"DTEND:{expected}" in written.getvalue().split("\n")
    assert calls[0][4]["ical_event"] == written.getvalue()
    assert calls[0][5][0]["mime_type"] == "text/calendar"


def test_download_of_a_same_day_event_uses_end_time(app, db, seeded_data):
    db.demonstrations.update_one({"_id": seeded_data["demo_id"]}, {"$set": {
        "date": "2026-12-29", "end_date": None, "start_time": "17:00", "end_time": "18:00", "approved": True}})
    body = app.test_client().get(f"/demonstration/{seeded_data['demo_id']}/ics").get_data(as_text=True)
    assert "DTSTART:20261229T150000Z" in body and "DTEND:20261229T160000Z" in body

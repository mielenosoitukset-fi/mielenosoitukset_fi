"""Event type codes, label fallbacks and public page metadata."""

from mielenosoitukset_fi.utils.admin_labels import event_type_label, task_status_label
from mielenosoitukset_fi.utils.public_pagination import public_page_metadata
from mielenosoitukset_fi.utils.validators import (
    event_type_convertor,
    return_exists,
    valid_event_type,
)

EVENT_TYPE_CODES = ("STAY_STILL", "MARCH", "ROAD_BLOCK", "OTHER")


def test_valid_event_type_accepts_only_known_codes():
    for code in EVENT_TYPE_CODES:
        assert valid_event_type(code) is True
    assert valid_event_type("march") is False
    assert valid_event_type("") is False


def test_event_type_convertor_maps_old_names_and_defaults_to_stay_still():
    assert event_type_convertor("marssi") == "MARCH"
    assert event_type_convertor("paikallaan") == "STAY_STILL"
    assert event_type_convertor("muut") == "OTHER"
    for code in EVENT_TYPE_CODES:
        assert event_type_convertor(code) == code
    for value in ("march", "Marssi", "unknown", ""):
        assert event_type_convertor(value) == "STAY_STILL"


def test_return_exists_fills_missing_values():
    assert return_exists("first", "second") == ("first", "second")
    assert return_exists("first", None) == ("first", "first")
    assert return_exists(None, "second") == ("second", "second")
    assert return_exists("first", "") == ("first", "first")
    assert return_exists(0, "second") == ("second", "second")
    assert return_exists(None, None) == (None, None)
    assert return_exists("", 0, default="fallback") == ("fallback", "fallback")


def test_event_type_label_in_any_case_with_readable_fallback():
    labels = {
        "STAY_STILL": "Paikallaan",
        "MARCH": "Marssi",
        "ROAD_BLOCK": "Tieblokki",
        "OTHER": "Muut",
    }
    for code, label in labels.items():
        assert event_type_label(code) == label
        assert event_type_label(code.lower()) == label
        assert event_type_label(code.title()) == label
    assert event_type_label("sit_in_protest") == "Sit in protest"
    assert event_type_label("") == "-"
    assert event_type_label(None) == "-"


def test_task_status_label_with_readable_fallback():
    assert task_status_label("waiting_approval") == "Odottaa"
    assert task_status_label("pending") == "Uusi"
    assert task_status_label("in_review") == "Käsittelyssä"
    assert task_status_label("on_hold") == "On hold"
    assert task_status_label("") == "-"
    assert task_status_label(None) == "-"


def test_public_page_metadata_describes_the_current_page():
    # First page.
    assert public_page_metadata(1, 20, 45, 20) == {
        "page": 1, "per_page": 20, "total": 45, "total_pages": 3,
        "result_start": 1, "result_end": 20,
    }
    # Later, partial page.
    assert public_page_metadata(3, 20, 45, 5) == {
        "page": 3, "per_page": 20, "total": 45, "total_pages": 3,
        "result_start": 41, "result_end": 45,
    }
    # No results.
    assert public_page_metadata(1, 20, 0, 0) == {
        "page": 1, "per_page": 20, "total": 0, "total_pages": 1,
        "result_start": 0, "result_end": 0,
    }
    # Total is an exact multiple of per_page.
    assert public_page_metadata(2, 20, 40, 20) == {
        "page": 2, "per_page": 20, "total": 40, "total_pages": 2,
        "result_start": 21, "result_end": 40,
    }

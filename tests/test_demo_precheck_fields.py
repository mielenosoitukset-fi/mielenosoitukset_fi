"""Basic field check of a submitted demonstration, without model or database."""

from datetime import datetime

from mielenosoitukset_fi.utils import demo_ai_precheck as mod

TODAY = "2026-06-15"


def _demo(**fields):
    return {
        "title": "Puistomarssi",
        "description": "Rauhallinen marssi lähipuistojen puolesta.",
        "city": "Helsinki",
        "address": "Esimerkkikatu 1",
        "date": "2026-07-01",
        **fields,
    }


def _problems(**fields):
    return mod.basic_info_problems(_demo(**fields), TODAY)


def test_complete_demo_has_no_problems():
    assert _problems() == []


def test_empty_demo_lists_missing_fields_in_order():
    assert mod.basic_info_problems({}, TODAY) == ["otsikko", "kuvaus", "kaupunki", "paikka", "päivämäärä"]


def test_title_needs_four_characters():
    assert _problems(title="abc") == ["otsikko"]
    assert _problems(title="abcd") == []


def test_description_needs_twenty_characters():
    assert _problems(description="a" * 19) == ["kuvaus"]
    assert _problems(description="a" * 20) == []


def test_html_tags_do_not_count_towards_length():
    assert _problems(title="<p><strong>abc</strong></p>") == ["otsikko"]
    assert _problems(description="<div><p><em>Lyhyt teksti</em></p></div>") == ["kuvaus"]


def test_route_is_accepted_in_place_of_address():
    assert _problems(address="", route="Esimerkkikatu 1 - Mallitori") == []


def test_missing_address_and_route_is_reported():
    assert _problems(address="") == ["paikka"]
    assert _problems(address="", route="") == ["paikka"]


def test_date_in_wrong_format_is_reported():
    assert _problems(date="1.7.2026") == ["päivämäärä"]
    assert _problems(date="2026-7-1") == ["päivämäärä"]
    assert _problems(date="2026-07-01T12:00") == ["päivämäärä"]


def test_nonexistent_future_date_is_reported():
    assert _problems(date="2026-13-01") == ["päivämäärä"]
    assert _problems(date="2027-02-29") == ["päivämäärä"]


def test_today_or_earlier_date_is_reported():
    assert _problems(date=TODAY) == ["päivämäärä on tänään tai mennyt"]
    assert _problems(date="2026-06-14") == ["päivämäärä on tänään tai mennyt"]
    assert _problems(date="2026-06-16") == []


def test_date_400_days_ahead_is_accepted():
    assert _problems(date="2027-07-20") == []


def test_date_401_days_ahead_is_too_far():
    assert _problems(date="2027-07-21") == ["päivämäärä on liian kaukana"]


def test_helsinki_today_in_winter_time():
    assert mod.helsinki_today(datetime(2026, 1, 1, 21, 59)) == "2026-01-01"
    assert mod.helsinki_today(datetime(2026, 1, 1, 22, 0)) == "2026-01-02"


def test_helsinki_today_in_summer_time():
    assert mod.helsinki_today(datetime(2026, 7, 1, 20, 59)) == "2026-07-01"
    assert mod.helsinki_today(datetime(2026, 7, 1, 21, 0)) == "2026-07-02"

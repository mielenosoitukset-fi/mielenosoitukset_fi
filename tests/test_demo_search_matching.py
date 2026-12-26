"""Direct tests for the demonstration search and conflict matching helpers."""

from mielenosoitukset_fi.utils.demo_localization import (
    demo_has_tag,
    demo_matches_conflict_candidate,
    demo_matches_search_query,
    demo_matches_title_query,
    demo_title_candidates,
    normalize_demo_language,
)


def _demo():
    return {
        "title": "Suuri ilmastomarssi keskustassa",
        "description": "Kokoonnumme puistossa",
        "date": "2026-08-15",
        "address": "Testikatu 1",
        "city": "Tampere",
        "tags": ["ympäristö", "joukkoliikenne"],
        "translations": {
            "sv": {
                "title": "Stor klimatmarsch i centrum",
                "description": "Vi samlas vid fontänen",
                "tags": ["miljö", "kollektivtrafik"],
            }
        },
    }


def _raises_type_error(function, *args):
    try:
        function(*args)
    except TypeError:
        return True
    return False


def test_normalize_demo_language_trims_lowercases_and_falls_back():
    assert normalize_demo_language("  SV ") == "sv"
    assert normalize_demo_language("", "en") == "en"
    assert normalize_demo_language(None, "  EN ") == "en"
    assert normalize_demo_language("", "") == "fi"
    assert normalize_demo_language(None, None) == "fi"


def test_search_query_ignores_case_and_outer_spaces():
    assert demo_matches_search_query(_demo(), "  ILMASTOMARSSI  ")
    assert demo_matches_search_query(_demo(), "YMPÄRISTÖ")


def test_search_query_finds_text_in_base_fields():
    demo = _demo()

    assert demo_matches_search_query(demo, "ilmastomarssi")
    assert demo_matches_search_query(demo, "puistossa")
    assert demo_matches_search_query(demo, "testikatu")
    assert demo_matches_search_query(demo, "tampere")
    assert demo_matches_search_query(demo, "joukkoliikenne")


def test_search_query_finds_text_in_translated_fields():
    demo = _demo()

    assert demo_matches_search_query(demo, "klimatmarsch")
    assert demo_matches_search_query(demo, "fontänen")
    assert demo_matches_search_query(demo, "kollektivtrafik")


def test_search_query_empty_matches_and_absent_text_does_not():
    demo = _demo()

    assert demo_matches_search_query(demo, "")
    assert demo_matches_search_query(demo, "   ")
    assert demo_matches_search_query(demo, None)
    assert not demo_matches_search_query(demo, "kirjastojen puolesta")


def test_has_tag_matches_whole_base_or_translated_tag():
    demo = _demo()

    assert demo_has_tag(demo, "  JoukkoLiikenne ")
    assert demo_has_tag(demo, "  KollektivTrafik ")


def test_has_tag_rejects_part_of_a_tag_and_matches_empty_query():
    demo = _demo()

    assert not demo_has_tag(demo, "liikenne")
    assert not demo_has_tag(demo, "kollektiv")
    assert demo_has_tag(demo, "")
    assert demo_has_tag(demo, "   ")
    assert demo_has_tag(demo, None)


def test_title_query_matches_part_of_titles_but_not_address():
    demo = _demo()

    assert demo_matches_title_query(demo, "ilmastomar")
    assert demo_matches_title_query(demo, "klimatmar")
    assert not demo_matches_title_query(demo, "Testikatu")


def test_title_candidates_list_base_first_and_skip_non_dict_translations():
    demo = _demo()
    demo["translations"] = {
        "en": "Not a translation dict",
        "sv": {"title": "Stor klimatmarsch i centrum"},
        "de": {"title": "Klimamarsch"},
    }

    assert demo_title_candidates(demo) == [
        "Suuri ilmastomarssi keskustassa",
        "Stor klimatmarsch i centrum",
        "Klimamarsch",
    ]


def test_conflict_candidate_rejects_empty_title_even_with_same_address():
    demo = _demo()

    assert not demo_matches_conflict_candidate(demo, "")
    assert not demo_matches_conflict_candidate(demo, "   ", "Testikatu 1")
    assert not demo_matches_conflict_candidate(demo, None, "Testikatu 1")


def test_conflict_candidate_matches_when_one_title_contains_the_other():
    demo = _demo()

    assert demo_matches_conflict_candidate(demo, "ilmastomarssi")
    assert demo_matches_conflict_candidate(
        demo, "Tampereen Suuri ilmastomarssi keskustassa tänään"
    )


def test_conflict_candidate_matches_two_shared_long_words():
    demo = _demo()

    assert demo_matches_conflict_candidate(demo, "Keskustassa alkaa ilmastomarssi")


def test_conflict_candidate_rejects_one_long_word_or_only_short_words():
    demo = _demo()

    assert not demo_matches_conflict_candidate(demo, "Ilmastomarssi alkaa torilta")

    demo = {"title": "Työ ja koti nyt"}

    assert not demo_matches_conflict_candidate(demo, "Koti ja työ")


def test_conflict_candidate_matches_address_when_title_differs():
    demo = _demo()

    assert demo_matches_conflict_candidate(
        demo, "Kirjastojen puolesta", "  TESTIKATU 1 "
    )


def test_conflict_candidate_rejects_unrelated_title_and_address():
    demo = _demo()

    assert not demo_matches_conflict_candidate(demo, "Kirjastojen puolesta")
    assert not demo_matches_conflict_candidate(
        demo, "Kirjastojen puolesta", "Esimerkkitie 5"
    )


def test_matching_helpers_raise_type_error_for_unsupported_input():
    for unsupported in (None, "ilmastomarssi", ["ilmastomarssi"]):
        assert _raises_type_error(
            demo_matches_search_query, unsupported, "ilmastomarssi"
        )
        assert _raises_type_error(demo_has_tag, unsupported, "ympäristö")
        assert _raises_type_error(demo_title_candidates, unsupported)

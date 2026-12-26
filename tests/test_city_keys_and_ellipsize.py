"""Direct tests for city keys and for cutting preview image text."""

from mielenosoitukset_fi.utils.cities import normalize_city_key, valid_city_key
from mielenosoitukset_fi.utils.preview_image import ellipsize
from mielenosoitukset_fi.utils.variables import CITY_LIST

ELLIPSIS = "\u2026"
NOT_BEFORE_ELLIPSIS = (" ", "\u00a0", ",", ".", "-", "\u2013")


class CharFont:
    """Stand-in font where every character is one unit wide."""

    def getlength(self, text):
        return len(text)


FONT = CharFont()


def test_normalize_city_key_returns_empty_for_missing_city():
    assert normalize_city_key(None) == ""
    assert normalize_city_key("") == ""


def test_normalize_city_key_builds_ascii_hyphenated_key():
    assert normalize_city_key(" Yl\u00f6j\u00e4rvi ") == "ylojarvi"
    assert normalize_city_key("Koski Tl") == "koski-tl"
    assert normalize_city_key("a_b") == "a-b"
    assert normalize_city_key("Ala-Testi") == "ala-testi"


def test_valid_city_key_accepts_keys_of_listed_cities():
    assert CITY_LIST
    for city in CITY_LIST:
        assert valid_city_key(normalize_city_key(city)) is True, city


def test_valid_city_key_rejects_missing_unknown_and_unnormalized_values():
    assert valid_city_key(None) is False
    assert valid_city_key("") is False
    assert valid_city_key("not-a-real-city") is False
    assert valid_city_key("Helsinki") is False
    assert valid_city_key(" helsinki ") is False


def test_ellipsize_keeps_text_that_fits():
    assert ellipsize("alpha beta", FONT, 20) == "alpha beta"
    assert ellipsize("alpha beta", FONT, 10) == "alpha beta"
    assert ellipsize("alpha, beta.", FONT, 12) == "alpha, beta."
    assert ellipsize("", FONT, 5) == ""


def test_ellipsize_cut_ends_in_ellipsis_within_maximum():
    for text in ("alpha beta gamma", "abcdefghijklmnop", "aa bbbbbbbbbbbb"):
        # From the width of the ellipsis alone up to one unit too narrow.
        for max_width in range(1, len(text)):
            result = ellipsize(text, FONT, max_width)
            assert result.endswith(ELLIPSIS), (text, max_width, result)
            assert FONT.getlength(result) <= max_width, (text, max_width, result)


def test_ellipsize_goes_back_to_last_word_boundary():
    assert ellipsize("alpha beta gamma", FONT, 12) == "alpha beta\u2026"
    # One letter of "gamma" would fit here, so the cut has to step back.
    assert ellipsize("alpha beta gamma", FONT, 13) == "alpha beta\u2026"


def test_ellipsize_keeps_a_word_that_ends_at_the_cut():
    assert ellipsize("alpha beta gamma", FONT, 11) == "alpha beta\u2026"


def test_ellipsize_cuts_inside_word_when_boundary_would_drop_too_much():
    assert ellipsize("aa bbbbbbbbbbbb", FONT, 10) == "aa bbbbbb\u2026"


def test_ellipsize_leaves_no_punctuation_or_space_before_ellipsis():
    for mark in NOT_BEFORE_ELLIPSIS:
        text = f"alpha{mark} betagamma delta"
        # Cuts just after "alpha", the mark and the space.
        for max_width in (7, 8):
            assert ellipsize(text, FONT, max_width) == "alpha\u2026", (mark, max_width)
        for max_width in range(2, len(text)):
            result = ellipsize(text, FONT, max_width)
            assert result[-2] not in NOT_BEFORE_ELLIPSIS, (mark, max_width, result)

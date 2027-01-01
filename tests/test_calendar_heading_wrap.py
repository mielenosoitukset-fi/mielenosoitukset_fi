"""The calendar h1 is one long Finnish word that must fit a phone (issue #1663)."""

from pathlib import Path


CALENDAR_CSS = Path(__file__).resolve().parents[1] / "frontend/src/app/calendar.css"


def _source():
    return CALENDAR_CSS.read_text(encoding="utf-8")


def test_narrow_screens_shrink_the_calendar_heading():
    assert (
        "@media (max-width: 420px) {\n"
        "  .month-calendar h1 { font-size: "
        "clamp(1.35rem, calc((100vw - 2rem) / 13), 1.8rem); }\n"
        "}"
    ) in _source()


def test_wide_screens_keep_the_calendar_heading_size():
    assert (
        ".month-calendar h1 { font-size: clamp(1.8rem, 3vw, 2.7rem);" in _source()
    )


def test_calendar_css_keeps_large_text_wrapping():
    source = _source()

    assert "overflow-wrap: normal" not in source
    assert "word-break: keep-all" not in source

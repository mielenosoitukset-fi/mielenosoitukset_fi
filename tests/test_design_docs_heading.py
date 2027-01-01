"""The design documents describe the plain public page heading as the standard.

Runs with pytest or with ``python3 tests/test_design_docs_heading.py``.
"""

import re
from pathlib import Path

DESIGN_SYSTEM = Path(__file__).resolve().parents[1] / "docs" / "design-system"
HERO = DESIGN_SYSTEM / "components" / "Hero.md"
README = DESIGN_SYSTEM / "README.md"


def _standard_sentences(text):
    """Sentences that say what the standard public introduction is."""
    sentences = re.split(r"(?<=[.!?])\s+|\n", text)
    return [s for s in sentences if "standard public" in s.lower()]


def test_hero_names_plain_heading_as_standard():
    sentences = _standard_sentences(HERO.read_text(encoding="utf-8"))
    assert any(".public-page-header" in s for s in sentences)
    for sentence in sentences:
        assert "blue" not in sentence.lower(), sentence
        assert "hero-start" not in sentence, sentence


def test_readme_names_plain_heading_as_standard():
    sentences = _standard_sentences(README.read_text(encoding="utf-8"))
    assert any(".public-page-header" in s for s in sentences)


if __name__ == "__main__":
    test_hero_names_plain_heading_as_standard()
    test_readme_names_plain_heading_as_standard()
    print("OK: 2 tests passed")

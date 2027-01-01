"""Source checks: the recurring demonstration admin pages are translatable."""

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi"
TEMPLATES = ROOT / "templates/admin_V2/recu_demonstrations"
MODULE = ROOT / "admin/admin_recu_demo_bp.py"

# Messages that were not in the English and Swedish catalogs before.
NEW_MESSAGES = (
    "Kuinka monen päivän, viikon, kuukauden tai vuoden välein tapahtuma toistuu (esim. joka 2. viikko)",
    "Valitse viikonpäivä",
    "Kuukauden tietty viikonpäivä",
    "Täytä tauon alku- ja loppupäivä.",
    "Anna tauon päivämäärät muodossa vvvv-kk-pp.",
    "Tauon loppupäivä ei voi olla ennen alkupäivää.",
    "Tauko voi kestää enintään 366 päivää.",
    "Taukopäiviä voi olla yhteensä enintään %(count)s.",
    "Käyttöoikeutesi eivät riitä esikatseluun.",
    "Täytä ensin kelvollinen alkupäivä.",
    "Tarkista, että kaikki toistuvuusasetukset ovat kelvollisia.",
)
# Already in the catalogs; some of their Swedish texts are still empty there.
CATALOGUED_MESSAGES = (
    "Toistuvuusasetukset", "Toistuvuustyyppi", "Ei toistu", "Päivittäin",
    "Viikoittain", "Kuukausittain", "Vuosittain", "Toistuvuusväli",
    "Ma", "Ti", "Ke", "To", "Pe", "La", "Su",
    "Kuukauden vaihtoehto", "Päivä kuukaudessa", "Päivä",
    "1.", "2.", "3.", "4.", "viimeinen",
    "Toistuvuuden loppupäivä", "Poista tagi", "Poista reittipiste",
)

LETTER = re.compile(r"[^\W\d_]")
JINJA = re.compile(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", re.S)


class _HardCodedText(HTMLParser):
    """Collect literal text and text attributes left after removing Jinja."""

    def __init__(self):
        super().__init__()
        self.found = []
        self.skip = None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip = tag
        for name, value in attrs:
            if name in ("placeholder", "aria-label", "title", "alt") and value:
                if LETTER.search(value):
                    self.found.append(value)

    def handle_endtag(self, tag):
        if tag == self.skip:
            self.skip = None

    def handle_data(self, data):
        if not self.skip and LETTER.search(data):
            self.found.append(data.strip())


def _hard_coded_html(source):
    parser = _HardCodedText()
    parser.feed(source)
    parser.close()
    return parser.found


def test_templates_have_no_hard_coded_text():
    paths = sorted(TEMPLATES.glob("*.html"))
    assert paths
    for path in paths:
        source = path.read_text(encoding="utf-8")
        assert not _hard_coded_html(JINJA.sub("", source)), path.name

        # Option labels are written as (value, label) pairs in Jinja loops.
        for loop in re.findall(r"\{% for value, label in \[(.*?)\] %\}", source, re.S):
            labels = re.findall(r"\(\s*'\w+'\s*,\s*([^\s)]+)", loop)
            assert labels
            assert all(label.startswith("_(") for label in labels), (path.name, labels)


def test_template_scripts_have_no_hard_coded_text():
    ui_string = re.compile(
        r"(?:setAttribute\(\s*['\"](?:aria-label|title|placeholder)['\"]\s*,"
        r"|alert\(|confirm\(|textContent\s*=)\s*(['\"`])(.*?)\1"
    )
    for path in sorted(TEMPLATES.glob("*.html")):
        source = JINJA.sub("", path.read_text(encoding="utf-8"))
        for _quote, text in ui_string.findall(source):
            assert not LETTER.search(re.sub(r"\$\{.*?\}", "", text)), (path.name, text)
        for markup in re.findall(r"innerHTML\s*=\s*`(.*?)`", source, re.S):
            assert not _hard_coded_html(markup), path.name


def _is_gettext_literal(node):
    return (
        isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "gettext"
        and isinstance(node.args[0], ast.Constant)
    )


def test_preview_and_break_period_messages_use_gettext():
    functions = {
        node.name: node
        for node in ast.parse(MODULE.read_text(encoding="utf-8")).body
        if isinstance(node, ast.FunctionDef)
    }
    raised = [
        node.exc.args[0]
        for node in ast.walk(functions["_collect_break_dates"])
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
    ]
    assert raised
    assert all(_is_gettext_literal(message) for message in raised)

    returned = [
        value
        for node in ast.walk(functions["preview_recurrence_dates"])
        if isinstance(node, ast.Dict)
        for key, value in zip(node.keys, node.values)
        if getattr(key, "value", None) == "message"
    ]
    assert returned
    for value in returned:
        # str(error) carries an already translated break period message.
        assert _is_gettext_literal(value) or ast.unparse(value) == "str(error)"


def test_messages_are_in_the_english_and_swedish_catalogs():
    sources = "".join(
        path.read_text(encoding="utf-8")
        for path in [MODULE, *sorted(TEMPLATES.glob("*.html"))]
    )
    for language in ("en", "sv"):
        catalog = (ROOT / f"translations/{language}/LC_MESSAGES/messages.po").read_text(
            encoding="utf-8"
        )
        for message in NEW_MESSAGES + CATALOGUED_MESSAGES:
            assert message in sources, message
            entries = re.findall(
                rf'^msgid "{re.escape(message)}"\nmsgstr "(.*)"$', catalog, re.M
            )
            assert len(entries) == 1, (language, message)
            # New texts may stay empty until a human translator writes them.
            text = entries[0]
            if language == "en" and message not in NEW_MESSAGES:
                assert text, (language, message)
            if text and (language == "en" or message in NEW_MESSAGES):
                # Translations are not escaped in templates, so keep quotes out.
                assert not set(text) & set("\"'<>&\\"), (language, message)
                assert re.findall(r"%\(\w+\)s", text) == re.findall(
                    r"%\(\w+\)s", message
                ), (language, message)

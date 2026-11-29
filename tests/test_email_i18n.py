"""Moderation emails keep Finnish source text and can be rendered in another language."""
import glob
import io
from datetime import datetime

from babel.messages.extract import extract
from babel.messages.pofile import read_po

from mielenosoitukset_fi.emailer.environment import environment_for_locale, make_email_environment
from mielenosoitukset_fi.emailer.render import render_email

ADMIN_TEMPLATES = sorted(glob.glob("mielenosoitukset_fi/templates/emails/admin_*.html"))
CONTEXT = {
    "running_num": 7, "type_label": "Muutosehdotus", "demo_title": "Marssi",
    "case_link": "https://example.test/case",
}


def test_finnish_is_the_default_and_matches_the_source_text():
    html, _text = render_email(make_email_environment(), None, "admin_case_notification.html", CONTEXT)
    assert "Avaa tapaus" in html
    assert "Uusi tapaus #7: Muutosehdotus" in html


def test_english_render_translates_text_and_keeps_values_escaped():
    context = dict(CONTEXT, demo_title="<b>Marssi</b>")
    html, _text = render_email(
        make_email_environment(), None, "admin_case_notification.html", context, locale="en"
    )
    assert "Avaa tapaus" not in html
    assert "Uusi tapaus" not in html
    assert "#7" in html and "Muutosehdotus" in html
    assert "&lt;b&gt;Marssi&lt;/b&gt;" in html and "<b>Marssi</b>" not in html


def test_unknown_locale_falls_back_to_finnish_and_shares_nothing_between_renders():
    env = make_email_environment()
    html, _text = render_email(env, None, "admin_case_notification.html", CONTEXT, locale="xx")
    assert "Avaa tapaus" in html
    render_email(env, None, "admin_case_notification.html", CONTEXT, locale="sv")
    html, _text = render_email(env, None, "admin_case_notification.html", CONTEXT)
    assert "Avaa tapaus" in html
    assert environment_for_locale(env, "fi") is env


def test_every_admin_email_message_has_english_and_swedish():
    message_ids = set()
    for path in ADMIN_TEMPLATES:
        with open(path, "rb") as handle:
            for _line, message, _comments, _context in extract(
                "jinja2", handle, options={"extensions": "jinja2.ext.i18n", "trimmed": "true"}
            ):
                message_ids.add(message if isinstance(message, str) else message[0])
    assert message_ids

    missing = []
    for locale in ("en", "sv"):
        path = f"mielenosoitukset_fi/translations/{locale}/LC_MESSAGES/messages.po"
        with open(path, "rb") as handle:
            catalog = read_po(handle)
        for message_id in sorted(message_ids):
            entry = catalog.get(message_id)
            if entry is None or not entry.string or entry.fuzzy:
                missing.append(f"{locale}: {message_id!r}")
    assert missing == []


def test_admin_email_templates_have_no_untranslated_finnish_text():
    import re

    finnish = re.compile(r"[äöÄÖ]")
    leftovers = []
    for path in ADMIN_TEMPLATES:
        source = open(path, encoding="utf-8").read()
        source = re.sub(r"{%\s*trans.*?endtrans\s*%}", "", source, flags=re.S)
        source = re.sub(r"_\(\s*\"[^\"]*\"\s*\)", "", source)
        source = re.sub(r"{#.*?#}", "", source, flags=re.S)
        for number, line in enumerate(source.splitlines(), 1):
            if finnish.search(line):
                leftovers.append(f"{path}:{number}: {line.strip()}")
    assert leftovers == []

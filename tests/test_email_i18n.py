"""Moderation emails keep Finnish source text and can be rendered in another language."""
import glob
import io
from datetime import datetime

from babel.messages.extract import extract
from babel.messages.pofile import read_po

from mielenosoitukset_fi.emailer.environment import environment_for_locale, make_email_environment
from mielenosoitukset_fi.emailer.render import render_email

ALL_TEMPLATES = sorted(glob.glob("mielenosoitukset_fi/templates/emails/**/*.html", recursive=True))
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


def test_every_email_message_has_english_and_swedish():
    message_ids = set()
    for path in ALL_TEMPLATES:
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


def test_email_templates_have_no_untranslated_finnish_text():
    import re

    finnish = re.compile(r"[äöÄÖ]")
    leftovers = []
    for path in ALL_TEMPLATES:
        source = open(path, encoding="utf-8").read()
        source = re.sub(r"{%\s*trans.*?endtrans\s*%}", "", source, flags=re.S)
        source = re.sub(r"_\(\s*\"[^\"]*\"\s*\)", "", source)
        source = re.sub(r"{#.*?#}", "", source, flags=re.S)
        for number, line in enumerate(source.splitlines(), 1):
            if finnish.search(line):
                leftovers.append(f"{path}:{number}: {line.strip()}")
    assert leftovers == []


class _Users:
    def __init__(self, documents):
        self.documents = documents

    def find_one(self, query, projection=None):
        return self.documents.get(query["email_canonical"])


class _Db(dict):
    """Users are real; every other collection (open-tracking pixels) is a stub."""

    def __missing__(self, name):
        from unittest.mock import MagicMock

        return MagicMock()


def _db(**accounts):
    return _Db(users=_Users(accounts))


def test_recipient_locale_uses_the_stored_language_of_a_single_recipient():
    from mielenosoitukset_fi.emailer.environment import recipient_locale

    db = _db(**{"a@example.test": {"language": "EN"}, "b@example.test": {"language": "sv"}})
    public = ["fi", "en"]
    assert recipient_locale(db, [" A@Example.test "], public) == "en"
    # published languages only: Swedish is not public here
    assert recipient_locale(db, ["b@example.test"], public) is None
    # several recipients share one rendering, so Finnish
    assert recipient_locale(db, ["a@example.test", "b@example.test"], ["fi", "en", "sv"]) is None
    # unknown account, Finnish, no database, broken database
    assert recipient_locale(db, ["nobody@example.test"], public) is None
    assert recipient_locale(_db(**{"c@example.test": {"language": "fi"}}), ["c@example.test"], public) is None
    assert recipient_locale(None, ["a@example.test"], public) is None

    class Broken:
        def __getitem__(self, name):
            raise RuntimeError("down")

    assert recipient_locale(Broken(), ["a@example.test"], public) is None


def test_subject_is_translated_when_the_catalog_has_it():
    from mielenosoitukset_fi.emailer.environment import translate_subject

    assert translate_subject("Uusi mielenosoitus odottaa hyväksyntää", None) == "Uusi mielenosoitus odottaa hyväksyntää"
    assert translate_subject("Uusi mielenosoitus odottaa hyväksyntää", "fi") == "Uusi mielenosoitus odottaa hyväksyntää"
    assert translate_subject("Uusi mielenosoitus odottaa hyväksyntää", "en") != "Uusi mielenosoitus odottaa hyväksyntää"
    assert translate_subject("Ei käännöstä tälle", "en") == "Ei käännöstä tälle"


def test_queue_email_renders_in_the_recipients_language():
    from types import SimpleNamespace

    from mielenosoitukset_fi.emailer.EmailSender import EmailSender

    inserted = []
    sender = object.__new__(EmailSender)
    sender._instance_id = "test"
    sender._env = make_email_environment()
    sender._db = _db(**{"a@example.test": {"language": "en"}})
    sender._config = SimpleNamespace(BABEL_PUBLIC_LOCALES=["fi", "en"])
    sender._queue_collection = SimpleNamespace(insert_one=lambda doc: inserted.append(doc))
    sender._logger = SimpleNamespace(error=lambda *a, **k: None, info=lambda *a, **k: None)

    for address, expected_open in (("a@example.test", False), ("other@example.test", True)):
        sender.queue_email(
            "admin_case_notification.html", "Uusi mielenosoitus odottaa hyväksyntää",
            [address], CONTEXT,
        )
        job = inserted[-1]
        assert ("Avaa tapaus" in job["html"]) is expected_open
        assert (job["subject"] == "Uusi mielenosoitus odottaa hyväksyntää") is expected_open


def test_email_subject_reads_as_finnish_and_translates_with_its_values():
    from mielenosoitukset_fi.emailer.environment import email_subject, translate_subject

    subject = email_subject("Uusi tapaus #%(running_num)s: %(type_label)s", running_num=7, type_label="Muutos")
    assert subject == "Uusi tapaus #7: Muutos" and isinstance(subject, str)
    assert type(translate_subject(subject, None)) is str
    assert translate_subject(subject, "fi") == "Uusi tapaus #7: Muutos"
    english = translate_subject(subject, "en")
    assert type(english) is str and "7" in english and "Muutos" in english and "Uusi tapaus" not in english
    assert email_subject("Vahvista rekisteröitymisesi") == "Vahvista rekisteröitymisesi"


def _literal_email_subjects():
    import ast
    from pathlib import Path

    found = {}
    for path in Path("mielenosoitukset_fi").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "email_subject"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                found.setdefault(node.args[0].value, f"{path}:{node.lineno}")
    return found


def test_every_marked_email_subject_has_english_and_swedish():
    subjects = _literal_email_subjects()
    assert subjects
    missing = []
    for locale in ("en", "sv"):
        with open(f"mielenosoitukset_fi/translations/{locale}/LC_MESSAGES/messages.po", "rb") as handle:
            catalog = read_po(handle)
        for message_id, where in subjects.items():
            entry = catalog.get(message_id)
            if entry is None or not entry.string or entry.fuzzy:
                missing.append(f"{locale}: {message_id!r} ({where})")
    assert missing == []


def test_email_queue_calls_pass_marked_or_dynamic_subjects_only():
    """A literal Finnish subject must go through ``email_subject`` so it can be translated."""
    import ast
    from pathlib import Path

    violations = []
    for path in Path("mielenosoitukset_fi").rglob("*.py"):
        if path.name == "logger.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("queue_email", "send_now")
            ):
                for keyword in node.keywords:
                    if keyword.arg == "subject" and isinstance(keyword.value, (ast.Constant, ast.JoinedStr)):
                        violations.append(f"{path}:{keyword.value.lineno}")
    assert violations == []


def test_extraction_script_reads_email_subjects():
    assert "-k email_subject:1" in open("scripts/extract_translations.sh", encoding="utf-8").read()


def test_message_catalogs_have_no_duplicate_msgids():
    """msgfmt rejects a catalog that holds one msgid twice; parallel PRs that
    both append the same text must be merged into one entry."""
    import collections
    import re

    for locale in ("fi", "en", "sv"):
        path = f"mielenosoitukset_fi/translations/{locale}/LC_MESSAGES/messages.po"
        with open(path, encoding="utf-8") as handle:
            entries = re.split(r"\n\n+", handle.read())
        seen = collections.Counter()
        for entry in entries:
            msgid = re.search(r'^msgid ((?:"[^\n]*"\n?)+?)^msgstr', entry, re.M)
            if not msgid or msgid.group(1) == '""\n':
                continue
            context = re.search(r"^msgctxt (.*)$", entry, re.M)
            seen[(context.group(1) if context else None, msgid.group(1))] += 1
        duplicates = [key[1].strip() for key, count in seen.items() if count > 1]
        assert duplicates == [], f"{locale}: {duplicates[:5]}"

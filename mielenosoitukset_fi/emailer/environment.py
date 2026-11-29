"""The Jinja environment every email template is rendered with.

Templates use Finnish source text, like the rest of the site. ``{% trans %}``
blocks and ``_()`` calls carry that text as the message id, and a language
other than Finnish is picked per render, because mail is rendered in workers
without a request. Finnish (and any language without a catalog) shows the
source text unchanged.
"""
from functools import lru_cache
from weakref import WeakKeyDictionary
from pathlib import Path

from babel.support import NullTranslations, Translations
from jinja2 import Environment, FileSystemLoader, select_autoescape

DEFAULT_LOCALE = "fi"
EMAIL_TEMPLATE_DIR = "mielenosoitukset_fi/templates/emails"
_TRANSLATIONS_DIR = Path(__file__).resolve().parent.parent / "translations"


def make_email_environment(loader=None, **options):
    """Return an environment with the i18n extension and Finnish source text."""
    options.setdefault(
        "autoescape",
        select_autoescape(enabled_extensions=("html", "htm", "xml"), default_for_string=True),
    )
    extensions = list(options.pop("extensions", ()))
    if "jinja2.ext.i18n" not in extensions:
        extensions.append("jinja2.ext.i18n")
    env = Environment(
        loader=loader or FileSystemLoader(EMAIL_TEMPLATE_DIR),
        extensions=extensions,
        **options,
    )
    env.install_gettext_translations(NullTranslations(), newstyle=True)
    return env


@lru_cache(maxsize=None)
def _translations(locale):
    found = Translations.load(str(_TRANSLATIONS_DIR), [locale])
    return found if isinstance(found, Translations) else NullTranslations()


_LOCALE_ENVIRONMENTS = WeakKeyDictionary()


def environment_for_locale(env, locale):
    """``env`` itself for Finnish; otherwise a separate environment in ``locale``.

    A separate environment, not an overlay: an overlay shares the template
    cache, so a template first loaded in one language would stay in it.
    """
    if not locale or locale == DEFAULT_LOCALE:
        return env
    by_locale = _LOCALE_ENVIRONMENTS.setdefault(env, {})
    if locale not in by_locale:
        translated = Environment(
            loader=env.loader,
            autoescape=env.autoescape,
            extensions=list(env.extensions),
            auto_reload=env.auto_reload,
        )
        translated.install_gettext_translations(_translations(locale), newstyle=True)
        by_locale[locale] = translated
    return by_locale[locale]


def recipient_locale(db, recipients, public_locales):
    """The stored language of a mail's only recipient, else ``None`` (Finnish).

    Only a language the site has published counts, so a catalog that is still
    being reviewed never reaches real people. A mail to several recipients is
    rendered once, so it stays Finnish.
    """
    if db is None or not recipients or len(recipients) != 1:
        return None
    address = str(recipients[0] or "").strip().casefold()
    if not address:
        return None
    try:
        account = db["users"].find_one({"email_canonical": address}, {"language": 1})
    except Exception:
        return None
    language = str((account or {}).get("language") or "").strip().lower()
    if language == DEFAULT_LOCALE or language not in (public_locales or ()):
        return None
    return language


class EmailSubject(str):
    """A subject that remembers its Finnish message id and values.

    It reads as the finished Finnish subject everywhere a plain string is
    used; ``translate_subject`` uses the id to find another language.
    """

    def __new__(cls, msgid, **values):
        subject = super().__new__(cls, msgid % values if values else msgid)
        subject.msgid = msgid
        subject.values = values
        return subject


def email_subject(msgid, **values):
    """Mark a literal Finnish subject for extraction: ``email_subject("Hei %(name)s", name=x)``."""
    return EmailSubject(msgid, **values)


def translate_subject(subject, locale):
    """The subject as a plain string in ``locale`` when the catalog has it.

    A plain string is looked up as it is; an ``email_subject`` is looked up by
    its message id and given its values afterwards.
    """
    if not subject:
        return subject
    if not isinstance(subject, EmailSubject):
        if not locale or locale == DEFAULT_LOCALE:
            return subject
        return _translations(locale).gettext(subject)
    if not locale or locale == DEFAULT_LOCALE:
        return str(subject)
    text = _translations(locale).gettext(subject.msgid)
    return str(text % subject.values if subject.values else text)

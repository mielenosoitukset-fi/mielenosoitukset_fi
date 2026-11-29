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

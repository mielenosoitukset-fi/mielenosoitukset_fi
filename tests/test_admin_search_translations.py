"""Admin demonstration searches find translated text (issue #582).

The functions under test are read from the blueprint source and run with
stand-ins, so no database or running application is needed.
"""

import ast
import importlib.util
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

_PACKAGE = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi"
_LOCALES = ["fi", "en", "sv"]


def _load_blueprint_function(name, **stand_ins):
    """Compile one blueprint function, without decorators, against stand-ins."""
    tree = ast.parse((_PACKAGE / "admin" / "admin_demo_bp.py").read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location(
        "_demo_localization_under_test", _PACKAGE / "utils" / "demo_localization.py"
    )
    localization = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(localization)

    namespace = {
        "re": re,
        "current_app": SimpleNamespace(config={"BABEL_SUPPORTED_LOCALES": _LOCALES}),
        **stand_ins,
    }
    body = []
    for node in tree.body:
        # Only names the blueprint really imports, so a missing import fails here.
        if isinstance(node, ast.ImportFrom) and node.module == "mielenosoitukset_fi.utils.demo_localization":
            for alias in node.names:
                namespace[alias.asname or alias.name] = getattr(localization, alias.name)
        elif isinstance(node, ast.Assign) and any(
            getattr(target, "id", None) == "TRANSLATION_EDITABLE_FIELDS" for target in node.targets
        ):
            body.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == name:
            node.decorator_list = []
            body.append(node)
    exec(compile(ast.Module(body=body, type_ignores=[]), "admin_demo_bp", "exec"), namespace)
    return namespace[name]


def _matches(document, clause):
    """Evaluate an ``$or`` of regex conditions the way MongoDB would."""

    def values(path):
        value = document
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        return value if isinstance(value, list) else [value]

    for condition in clause["$or"]:
        for path, rule in condition.items():
            assert rule["$options"] == "i"
            if any(
                isinstance(value, str) and re.search(rule["$regex"], value, re.IGNORECASE)
                for value in values(path)
            ):
                return True
    return False


def test_list_search_matches_translations_in_every_supported_locale():
    build = _load_blueprint_function("_demo_text_search_clause")
    for locale in _LOCALES:
        for field, value in (
            ("title", "Climate March"),
            ("description", "A march for the climate"),
            ("tags", ["Climate"]),
        ):
            demo = {"title": "Ilmastomarssi", "translations": {locale: {field: value}}}
            assert _matches(demo, build("cLiMaTe")), (locale, field)


def test_list_search_keeps_default_fields_and_escapes_the_query():
    build = _load_blueprint_function("_demo_text_search_clause")
    for field in ("title", "city", "address", "description"):
        assert _matches({field: "Senaatintori"}, build("senaatin")), field
    assert _matches({"tags": ["Rauha"]}, build("rauha"))

    clause = build("a.c (x)")
    assert all(
        rule["$regex"] == re.escape("a.c (x)")
        for condition in clause["$or"]
        for rule in condition.values()
    )
    assert _matches({"translations": {"en": {"title": "A.C (X)"}}}, clause)
    assert not _matches({"translations": {"en": {"title": "abc x"}}}, clause)
    # City and address are not translatable fields.
    assert not any(
        key.startswith("translations.") and key.endswith((".city", ".address"))
        for condition in clause["$or"]
        for key in condition
    )


class _Cursor(list):
    def sort(self, *args):
        return self


def _dashboard_titles(search, demos):
    """Run the translation dashboard and return the titles it would list."""
    dashboard = _load_blueprint_function(
        "demo_translation_dashboard",
        date=date,
        current_user=None,
        _can_translate_demos=lambda user: True,
        _can_review_demo_translations=lambda user: False,
        request=SimpleNamespace(args={"search": search}),
        parse_admin_pagination=lambda args: (1, 20),
        mongo=SimpleNamespace(
            demonstrations=SimpleNamespace(find=lambda *args: _Cursor(demos)),
            recu_demos=SimpleNamespace(find=lambda *args: []),
        ),
        _normalize_objectid=lambda value: value,
        _filter_redundant_recurring_children=lambda docs: docs,
        build_admin_pagination=lambda *args, **kwargs: {
            "slice_start": 0,
            "slice_end": kwargs["total_count"],
        },
        _translation_language_names=lambda: {},
        _ADMIN_TEMPLATE_FOLDER="",
        render_template=lambda template, **context: context,
    )
    return [demo.get("title") for demo in dashboard()["demos"]]


def test_translation_dashboard_search_matches_translated_titles():
    demos = [
        {"_id": 1, "title": "Ilmastomarssi", "translations": {"en": {"title": "Climate March"}}},
        {"_id": 2, "title": "Rauhan puolesta", "translations": {"sv": {"title": "För fred"}}},
        {"_id": 3, "title": None},
    ]
    assert _dashboard_titles("CLIMATE", demos) == ["Ilmastomarssi"]
    assert _dashboard_titles("FÖR", demos) == ["Rauhan puolesta"]
    assert _dashboard_titles("ilmasto", demos) == ["Ilmastomarssi"]
    assert _dashboard_titles("i.masto", demos) == []
    assert len(_dashboard_titles("", demos)) == 3


if __name__ == "__main__":
    for _name, _test in list(globals().items()):
        if _name.startswith("test_"):
            _test()
            print("passed", _name)

"""Source checks for translated texts on the moderation case routes and page."""

import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi"
CASE_ROUTES = PACKAGE / "admin" / "admin_case_bp.py"
CASE_PAGE = PACKAGE / "templates" / "admin_V2" / "cases" / "case.html"

JSON_MESSAGES = (
    "Tapausta ei löydy.",
    "Tapaus on jo suljettu.",
    "Tapaus suljettu onnistuneesti.",
    "Tapaus ei ole suljettu.",
    "Syytä ei annettu.",
    "Tapaus avattu uudelleen onnistuneesti.",
    "Mielenosoitusta ei löydy.",
    "Peruutuksen hyväksyntä epäonnistui.",
    "Eskalointi poistettiin.",
)


def _literal_texts(node):
    """Return texts written directly into a value, outside any function call."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.JoinedStr):
        return [ast.unparse(node)]
    if isinstance(node, ast.BoolOp):
        return [text for value in node.values for text in _literal_texts(value)]
    if isinstance(node, ast.IfExp):
        return _literal_texts(node.body) + _literal_texts(node.orelse)
    if isinstance(node, ast.BinOp):
        return _literal_texts(node.left) + _literal_texts(node.right)
    return []


def _response_dicts(tree):
    """Yield dicts passed to jsonify or returned from a function."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "jsonify":
            candidates = node.args
        elif isinstance(node, ast.Return) and node.value is not None:
            value = node.value
            candidates = value.elts if isinstance(value, ast.Tuple) else [value]
        else:
            continue
        yield from (item for item in candidates if isinstance(item, ast.Dict))


def _assert_catalogued(msgid):
    """One catalog entry per language; the texts are left for human translators."""
    for language in ("en", "sv"):
        path = PACKAGE / "translations" / language / "LC_MESSAGES" / "messages.po"
        blocks = path.read_text(encoding="utf-8").split("\n\n")
        count = sum(f'msgid "{msgid}"' in block.strip().split("\n") for block in blocks)
        assert count == 1, (language, msgid, count)


def test_case_route_responses_have_no_literal_texts():
    tree = ast.parse(CASE_ROUTES.read_text(encoding="utf-8"))
    literals = [
        (value.lineno, text)
        for response in _response_dicts(tree)
        for key, value in zip(response.keys, response.values)
        if isinstance(key, ast.Constant) and key.value in ("message", "error")
        for text in _literal_texts(value)
    ]
    assert not literals, literals


def test_case_json_messages_are_marked_and_catalogued():
    tree = ast.parse(CASE_ROUTES.read_text(encoding="utf-8"))
    marked = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "id", None) == "_"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    for msgid in JSON_MESSAGES:
        assert msgid in marked, msgid
        _assert_catalogued(msgid)


def test_case_page_link_badges_are_translated():
    page = CASE_PAGE.read_text(encoding="utf-8")
    for msgid in ("Mielenosoitus", "Organisaatio"):
        assert f"""admin-status-badge--info">{{{{ _('{msgid}') }}}}</span>""" in page, msgid
        _assert_catalogued(msgid)

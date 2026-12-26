"""Source checks for translated admin demonstration dialogs and messages."""

import ast
import re
from pathlib import Path

TEMPLATES = Path("mielenosoitukset_fi/templates/admin_V2/demonstrations")
BLUEPRINT = Path("mielenosoitukset_fi/admin/admin_demo_bp.py")

TEMPLATE_MESSAGES = {
    "dashboard.html": (
        "Jäädytyksen hallinta", "Ei toistuva mielenosoitus", "Sulje", "Ladataan tila…",
        "Tämä mielenosoitus ei ole toistuva.", "Virhe tilan hakemisessa:",
        "Mielenosoitus on jäädytetty.", "Mielenosoitus ei ole jäädytetty.",
        "Poista jäädytys", "Jäädytä", "Virhe:",
    ),
    "form.html": ("Poista tagi", "Poista reittipiste"),
}

# Messages this change marked or whose msgid it relies on.
MESSAGES = (
    "Jäädytyksen hallinta",
    "Ei toistuva mielenosoitus",
    "Sulje",
    "Ladataan tila…",
    "Tämä mielenosoitus ei ole toistuva.",
    "Virhe tilan hakemisessa:",
    "Mielenosoitus on jäädytetty.",
    "Mielenosoitus ei ole jäädytetty.",
    "Poista jäädytys",
    "Jäädytä",
    "Virhe:",
    "Poista tagi",
    "Poista reittipiste",
    "Mielenosoitusta ei löytynyt.",
    "Vain alikokoukset voidaan jäädyttää.",
    "Emokokousta ei löytynyt; jäädytys epäonnistui.",
    "Mielenosoitus on nyt jäädytetty.",
    "Vain alikokoukset voidaan tarkistaa.",
    "Emokokousta ei löytynyt.",
    "Vain alikokoukset voidaan jäädyttää tai vapauttaa.",
    "Emokokousta ei löytynyt; vapautus epäonnistui.",
    "Mielenosoitus on nyt vapautettu jäädytyksestä.",
    "Mielenosoituksen tunniste puuttuu.",
    "Mielenosoitus poistettu onnistuneesti.",
    "Ilmoittajaa ei löytynyt.",
    "JSON-sisältö puuttuu",
    "Kenttä 'address' tai 'city' puuttuu",
    "Koordinaatteja ei löytynyt",
    "Mielenosoitus hyväksyttiin!",
    "Mielenosoitus on jo hyväksytty",
    "Mielenosoitus hylättiin!",
    "Mielenosoitus on jo hylätty",
    "Virheellinen tunniste",
    "Mielenosoitus on jo merkitty perutuksi.",
    "Mielenosoitus merkitty perutuksi.",
)

# These msgids already had an empty Swedish msgstr, left for human translators.
SWEDISH_PENDING = {
    "Poista tagi", "Poista reittipiste", "Mielenosoituksen tunniste puuttuu.",
    "Mielenosoitus on jo merkitty perutuksi.",
}


def _untranslated_literals(node):
    """Return string literals in an expression that do not pass through ``_``."""
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_":
        return []
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.IfExp):
        return _untranslated_literals(node.body) + _untranslated_literals(node.orelse)
    return [
        value
        for child in ast.iter_child_nodes(node)
        if isinstance(child, ast.expr) and isinstance(node, (ast.BoolOp, ast.BinOp, ast.JoinedStr))
        for value in _untranslated_literals(child)
    ]


def _response_expressions():
    for node in ast.walk(ast.parse(BLUEPRINT.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "jsonify":
            for argument in node.args:
                if isinstance(argument, ast.Dict):
                    for key, value in zip(argument.keys, argument.values):
                        if getattr(key, "value", None) in ("message", "error"):
                            yield value
            for keyword in node.keywords:
                if keyword.arg in ("message", "error"):
                    yield keyword.value
        # Messages that reach jsonify through a variable.
        if isinstance(node, ast.Assign):
            if getattr(node.targets[0], "id", None) in ("error_message", "success_message"):
                yield node.value


def _catalog(language):
    path = Path(f"mielenosoitukset_fi/translations/{language}/LC_MESSAGES/messages.po")
    entries = {}
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        parts, key = {}, None
        for line in block.splitlines():
            match = re.match(r'(msgid|msgstr) "(.*)"$', line)
            if match:
                key = match[1]
                parts[key] = match[2]
            elif key and line.startswith('"'):
                parts[key] += line[1:-1]
        if "msgid" in parts:
            entries.setdefault(parts["msgid"], []).append(parts.get("msgstr", ""))
    return entries


def test_admin_demo_templates_mark_dialog_strings():
    for name, messages in TEMPLATE_MESSAGES.items():
        source = (TEMPLATES / name).read_text(encoding="utf-8")
        unmarked = re.sub(
            r"\{\{[^\n]*?\}\}|\{#.*?#\}|<!--.*?-->|//[^\n]*", "", source, flags=re.S
        )
        for message in messages:
            assert f"_('{message}')" in source, (name, message)
            assert message not in unmarked, (name, message)
        assert "'Remove tag'" not in source and '"Remove tag"' not in source
        assert "Remove route point" not in source


def test_admin_demo_json_messages_are_translated():
    literals = [
        value for node in _response_expressions() for value in _untranslated_literals(node)
    ]
    assert literals == []


def test_admin_demo_messages_have_english_and_swedish_texts():
    for language in ("en", "sv"):
        catalog = _catalog(language)
        for message in MESSAGES:
            entries = catalog.get(message, [])
            assert len(entries) == 1, (language, message, len(entries))
            if language == "en" or message not in SWEDISH_PENDING:
                assert entries[0], (language, message)

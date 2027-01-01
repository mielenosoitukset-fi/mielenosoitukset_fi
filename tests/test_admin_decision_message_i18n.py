"""Contract: admin decision, take-down and deletion messages can be translated.

Reads the source and the catalogs as text, so it needs neither the app nor a
database.
"""

import ast
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi"
SOURCE = ROOT / "admin" / "admin_demo_bp.py"

# Function or table name -> the messages that must be marked inside it.
MESSAGES = {
    "approve_demo": {
        "Mielenosoitusta ei löytynyt",
        "Mielenosoitus hyväksyttiin!",
        "Mielenosoitus on jo hyväksytty",
    },
    "reject_demo": {
        "Mielenosoitusta ei löytynyt",
        "Mielenosoitus hylättiin!",
        "Mielenosoitus on jo hylätty",
    },
    "delete_demo": {"Mielenosoitusta ei löytynyt."},
    "_TAKE_DOWN_ERRORS": {
        "Kirjoita syy. Se näytetään mielenosoituksen sivulla ja lähetetään ilmoittajalle.",
        "Vain julkaistun mielenosoituksen voi poistaa julkaisusta.",
        "Mielenosoituksella on jo avoin poistopyyntö.",
        "Toisen ylläpitäjän pitää vahvistaa poisto. Et voi vahvistaa omaa pyyntöäsi.",
        "Vahvistettavaa poistopyyntöä ei ole.",
        "Mielenosoitusta ei löytynyt",
    },
    "_take_down_action": {"Toimintoa ei voitu tehdä."},
}

# Names that the extraction command (scripts/extract_translations.sh) picks up.
MARKERS = {"_", "N_", "flash_message"}


def _nodes_by_name():
    nodes = {}
    for node in ast.parse(SOURCE.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef):
            nodes[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            nodes[node.targets[0].id] = node
    return nodes


def _catalog(language):
    path = ROOT / "translations" / language / "LC_MESSAGES" / "messages.po"
    entries = {}
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        fields, current, fuzzy = {}, None, False
        for line in block.splitlines():
            start = re.match(r'(msgid|msgstr) "(.*)"$', line)
            if start:
                current = start[1]
                fields[current] = start[2]
            elif current and line.startswith('"'):
                fields[current] += line[1:-1]
            elif line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
        if "msgid" in fields:
            entries.setdefault(fields["msgid"], []).append("" if fuzzy else fields.get("msgstr", ""))
    return entries


def test_admin_decision_messages_are_marked_for_extraction():
    nodes = _nodes_by_name()
    for name, messages in MESSAGES.items():
        marked, unmarked = set(), []
        marked_nodes = set()
        for node in ast.walk(nodes[name]):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in MARKERS
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                marked.add(node.args[0].value)
                marked_nodes.add(id(node.args[0]))
        for node in ast.walk(nodes[name]):
            if isinstance(node, ast.Constant) and node.value in messages and id(node) not in marked_nodes:
                unmarked.append(node.value)
        assert messages <= marked, (name, messages - marked)
        assert not unmarked, (name, unmarked)


def test_admin_decision_messages_are_not_duplicated_in_the_catalogs():
    # The English and Swedish texts are left for human translators, and some of
    # these msgids are added to the catalogs by the other admin translation work.
    messages = set().union(*MESSAGES.values())
    for language in ("en", "sv"):
        catalog = _catalog(language)
        for message in messages:
            assert len(catalog.get(message, [])) <= 1, (language, message)

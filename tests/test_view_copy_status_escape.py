"""The local copy status viewer embeds data as JSON inside a <script> element.

Markup characters in the data must be escaped so that no value can end the
element early. Stdlib only; loads the script by path.
"""

import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "view_copy_status.py"


def load_viewer():
    spec = importlib.util.spec_from_file_location("view_copy_status", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_json_escapes_markup_characters():
    viewer = load_viewer()
    value = {"text": "</script><b>&amp;"}
    out = viewer.script_json(value)
    assert "<" not in out and ">" not in out and "&" not in out
    assert json.loads(out) == value


def test_rendered_page_keeps_data_inside_its_script_element():
    viewer = load_viewer()
    data = {
        "rows": [{"status": "PENDING", "path": "a</script><b>.py", "kind": "k", "scope": "s", "evidence": "e.md"}],
        "changes": [],
        "updated": "now",
        "version": "1",
    }
    page = viewer.render(data)
    start = page.index('<script type="application/json" id="initial">') + len('<script type="application/json" id="initial">')
    end = page.index("</script>", start)
    embedded = page[start:end]
    assert "<" not in embedded
    assert json.loads(embedded) == data

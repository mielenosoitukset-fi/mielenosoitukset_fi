import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ship_policy", ROOT / "scripts" / "ship_policy.py")
ship = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ship)

POLICY = yaml.safe_load((ROOT / ".github" / "claude-ship" / "policy.yml").read_text(encoding="utf-8"))


def pr(files, author="botsarefuture", **kw):
    return {
        "author": author,
        "draft": False,
        "labels": [],
        "files": [{"filename": f, "additions": 5, "deletions": 1} for f in files],
        **kw,
    }


def test_docs_only_is_routine():
    r = ship.evaluate(POLICY, pr(["docs/decisions.md", "changelog.d/x.md"]))
    assert r["verdict"] == "routine"


def test_workflow_change_needs_human():
    r = ship.evaluate(POLICY, pr(["docs/a.md", ".github/workflows/x.yml"]))
    assert r["verdict"] == "human"
    assert any("sensitive" in x for x in r["reasons"])


def test_admin_and_auth_paths_are_sensitive():
    for path in ["mielenosoitukset_fi/admin/views.py", "mielenosoitukset_fi/utils/passkey_login.py"]:
        assert ship.evaluate(POLICY, pr([path]))["verdict"] == "human"


def test_code_outside_routine_scope_needs_human():
    r = ship.evaluate(POLICY, pr(["mielenosoitukset_fi/utils/dates.py"]))
    assert r["verdict"] == "human"


def test_unknown_author_needs_human():
    assert ship.evaluate(POLICY, pr(["docs/a.md"], author="stranger"))["verdict"] == "human"


def test_label_forces_human():
    assert ship.evaluate(POLICY, pr(["docs/a.md"], labels=["Security"]))["verdict"] == "human"


def test_size_limit():
    files = [f"docs/{i}.md" for i in range(30)]
    assert ship.evaluate(POLICY, pr(files))["verdict"] == "human"


def test_draft_skipped_and_empty_needs_human():
    assert ship.evaluate(POLICY, pr(["docs/a.md"], draft=True))["verdict"] == "skipped"
    assert ship.evaluate(POLICY, pr([]))["verdict"] == "human"


def test_render_has_marker_and_observe_note():
    text = ship.render(POLICY, ship.evaluate(POLICY, pr(["docs/a.md"])))
    assert ship.MARKER in text and "Observe-only" in text

"""Every code path that writes the demonstrations collection must purge the public caches.

Cloudflare edge-caches anonymous public pages tagged per demonstration. The tags are
purged by the Go API when Flask calls ``invalidate_public_demo``. A cancelled demo
must never stay shown as active, so any file that writes the collection must either
call ``invalidate_public_demo`` (COVERED) or be listed in ALLOWLIST with the reason it
cannot change a public page (or why the Go change watch is enough).
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "mielenosoitukset_fi"

WRITE_METHODS = {
    "update_one", "update_many", "replace_one", "delete_one", "delete_many",
    "find_one_and_update", "find_one_and_replace", "find_one_and_delete",
    "insert_one", "insert_many", "bulk_write",
}
SEED_NAMES = {
    "demonstrations", "demonstrations_collection", "demo_collection", "demos_collection",
    "DEMONSTRATIONS", "DEMONSTRATIONS_COLLECTION",
}


def _mentions_demonstrations(node, aliases):
    """True if the expression denotes the demonstrations collection."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr in SEED_NAMES:
            return True
        if isinstance(sub, ast.Constant) and sub.value == "demonstrations":
            return True
        if isinstance(sub, ast.Name) and sub.id in aliases:
            return True
    return False


def _aliases(tree):
    """Names assigned from an expression that mentions the collection (to a fixpoint)."""
    aliases = set(SEED_NAMES)
    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            if not _mentions_demonstrations(value, aliases):
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in aliases:
                    aliases.add(target.id)
                    changed = True
    return aliases


def _is_generic_collection(node):
    """db[name], getattr(db, name) or a plain `collection` parameter: the target is not named."""
    if isinstance(node, ast.Subscript):
        return not isinstance(node.slice, ast.Constant)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
        return not (len(node.args) > 1 and isinstance(node.args[1], ast.Constant))
    return isinstance(node, ast.Name) and node.id in {"collection", "coll", "col"}


def write_sites(source):
    """Line numbers of write calls on the demonstrations collection.

    Detects ``x.demonstrations``, ``x["demonstrations"]``, names assigned from either
    (to a fixpoint), and, in a file that names the collection as a string, writes on a
    collection chosen at run time (``db[name]``, ``getattr(db, name)``, a ``collection``
    parameter), which may be the demonstrations collection.
    """
    tree = ast.parse(source)
    aliases = _aliases(tree)
    names_collection = any(
        isinstance(node, ast.Constant) and node.value == "demonstrations" for node in ast.walk(tree)
    )
    return sorted(
        node.lineno for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr in WRITE_METHODS
        and (_mentions_demonstrations(node.func.value, aliases)
             or (names_collection and _is_generic_collection(node.func.value)))
    )


def scan():
    found = {}
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT.parent).as_posix()
        if "/tests/" in rel or "__pycache__" in rel:
            continue
        sites = write_sites(path.read_text(encoding="utf-8"))
        if sites:
            found[rel] = sites
    return found


# Files that write the collection and call invalidate_public_demo after the write.
# (Per site: a write that cannot change a public page, such as editor grants, may
# skip the call; the file still has to purge for the writes that can.)
COVERED = {
    "mielenosoitukset_fi/admin/admin_case_bp.py",
    "mielenosoitukset_fi/admin/admin_demo_bp.py",
    "mielenosoitukset_fi/admin/admin_recu_demo_bp.py",
    "mielenosoitukset_fi/basic_routes.py",
    "mielenosoitukset_fi/demonstrations/decisions.py",
    "mielenosoitukset_fi/demonstrations/rollback.py",
    "mielenosoitukset_fi/mcp_admin_bp.py",
    "mielenosoitukset_fi/scripts/repeat_v2.py",
    "mielenosoitukset_fi/utils/city_assignment.py",
    "mielenosoitukset_fi/utils/classes/Demonstration.py",
    "mielenosoitukset_fi/utils/demo_auto_translate.py",
    "mielenosoitukset_fi/utils/demo_cancellation.py",
    "mielenosoitukset_fi/utils/demo_takedown.py",
    "mielenosoitukset_fi/utils/go_submission_delivery.py",
    "mielenosoitukset_fi/utils/related_demos.py",
    "mielenosoitukset_fi/utils/screenshot.py",
}

_SCRIPT = "Runs outside the Flask app, so invalidate_public_demo is a no-op there. "
_BUMP = _SCRIPT + "Bumps updated_at on every changed document, which is the field the Go change watch and detail versions read. "
_MIGRATION = "One-off migration run at deploy or by hand, not a request path; the Go API restarts after a deploy and drops its caches. "

# Files that write the collection without a purge call, each with the reason.
ALLOWLIST = {
    "mielenosoitukset_fi/admin/user_erasure.py":
        "Only pulls erased user ids from the private editors list, which no public page shows.",
    "mielenosoitukset_fi/scripts/double_fixer.py":
        _SCRIPT + "Manual duplicate cleanup that deletes documents, which changes the collection count the Go change watch reads.",
    "mielenosoitukset_fi/scripts/far_future_demos.py":
        _SCRIPT + "Manual cleanup of far-future generated occurrences (deletes, so the count changes); never touches a cancelled-state field.",
    "mielenosoitukset_fi/scripts/escalate_city_assignments.py":
        _SCRIPT + "Writes only the private city_assignment.escalation_delivery receipt; mark_escalated and clear_city_assignment (the state changes) purge.",
    "mielenosoitukset_fi/scripts/process_submission_notifications.py":
        _SCRIPT + "Writes only admin_notification_last_sent_at, which no public page shows.",
    "mielenosoitukset_fi/scripts/in_past.py":
        _BUMP + "Sets the in_past flag.",
    "mielenosoitukset_fi/scripts/rem_dub.py":
        _BUMP + "Hides duplicates.",
    "mielenosoitukset_fi/scripts/update_demo_organizers.py":
        _BUMP + "Rewrites the organizers list.",
    "mielenosoitukset_fi/scripts/preview_image_creator.py":
        _BUMP + "Sets the preview image.",
    "mielenosoitukset_fi/scripts/migrate_demo_slug_and_number.py":
        _BUMP + "Backfills slug and running number.",
    "mielenosoitukset_fi/scripts/touch_cancelled_demos.py":
        _SCRIPT + "Its only write is bumping updated_at on demonstrations whose cancellation state is newer than it; that is the whole job.",
    "mielenosoitukset_fi/scripts/migrate_set_last_modified.py":
        _MIGRATION + "Sets last_modified only, which is not rendered publicly.",
    "mielenosoitukset_fi/scripts/migrate_field_names.py":
        _MIGRATION + "Renames legacy CamelCase fields.",
    "mielenosoitukset_fi/utils/classes/migrate.py":
        _MIGRATION + "Backfills recurring child fields.",
    "mielenosoitukset_fi/utils/migrations/001.py": _MIGRATION,
    "mielenosoitukset_fi/utils/migrations/002.py": _MIGRATION,
    "mielenosoitukset_fi/utils/migrations/migration_003_city_keys.py":
        _MIGRATION + "Backfills city_key, used for permission scoping.",
}


def test_every_demonstration_write_is_covered_or_allowlisted():
    found = scan()
    unknown = sorted(set(found) - COVERED - set(ALLOWLIST))
    assert not unknown, (
        "These files write the demonstrations collection but neither call invalidate_public_demo "
        "(add it after the write and list the file in COVERED) nor have an ALLOWLIST reason: "
        + ", ".join(f"{path} (lines {found[path]})" for path in unknown)
    )


def test_covered_files_really_call_invalidate_public_demo():
    for rel in sorted(COVERED):
        source = (ROOT.parent / rel).read_text(encoding="utf-8")
        assert "invalidate_public_demo(" in source, f"{rel} is listed as COVERED but never calls invalidate_public_demo"


def test_lists_are_not_stale():
    found = scan()
    assert not (COVERED & set(ALLOWLIST)), "a file is both COVERED and allowlisted"
    stale = sorted((COVERED | set(ALLOWLIST)) - set(found))
    assert not stale, f"no demonstrations write found any more in: {stale}"
    for rel, reason in ALLOWLIST.items():
        assert reason.strip(), f"{rel} needs a reason"
        source = (ROOT.parent / rel).read_text(encoding="utf-8")
        assert "invalidate_public_demo(" not in source, f"{rel} calls invalidate_public_demo: move it to COVERED"


def test_scanner_finds_the_variable_names_in_use():
    cases = {
        "db.demonstrations.update_one({}, {})": 1,
        "mongo.db.demonstrations.delete_one({})": 1,
        "db['demonstrations'].bulk_write([])": 1,
        "demos = db['demonstrations']\ndemos.update_many({}, {})": 2,
        "col = mongo.demonstrations\nalias = col\nalias.insert_one({})": 3,
        "DEMONSTRATIONS.replace_one({}, {})": 1,
        "db.demonstrations.find_one_and_delete({})": 1,
        "db.recu_demos.update_one({}, {})": 0,
        "db.demonstrations.find_one({})": 0,
        "x = 'demonstrations'\ndb[name].update_one({}, {})": 2,
    }
    for source, first_line in cases.items():
        sites = write_sites(source)
        assert bool(sites) == bool(first_line), source

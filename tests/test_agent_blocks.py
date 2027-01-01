"""The helper scripts in .blocks/ stay inside the repository and clean up after themselves."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BLOCKS = Path(__file__).resolve().parents[1] / ".blocks"


@pytest.fixture
def repo(tmp_path):
    """A throwaway repository holding copies of the blocks and their fixtures."""
    root = tmp_path / "repo"
    shutil.copytree(BLOCKS, root / ".blocks")
    return root


def run(repo, name, *args):
    done = subprocess.run(
        [sys.executable, str(repo / ".blocks" / f"{name}.py"), *args],
        cwd=repo, capture_output=True, text=True, timeout=30,
    )
    return done.returncode, json.loads(done.stdout)


def test_json_peek_reads_the_fixtures(repo):
    for name in ("sample.json", "events.jsonl"):
        code, answer = run(repo, "json-peek", "--path", f".blocks/fixtures/json-peek/{name}")
        assert code == 0, answer
        assert answer["keys"]


def test_replace_in_file_dry_run_and_write(repo):
    path = repo / ".blocks/fixtures/replace-in-file/settings.ini"
    before = path.read_bytes()
    args = ("--path", str(path), "--old", "debug = false", "--new", "debug = true")
    code, answer = run(repo, "replace-in-file", *args, "--dry-run")
    assert (code, answer["replaced"], path.read_bytes()) == (0, 0, before)
    code, answer = run(repo, "replace-in-file", *args)
    assert (code, answer["replaced"]) == (0, 1)
    assert b"debug = true" in path.read_bytes()


def test_line_ending_only_change_shows_in_the_diff(repo):
    path = repo / "a.txt"
    path.write_bytes(b"one\r\ntwo\r\n")
    code, answer = run(repo, "replace-in-file", "--path", "a.txt", "--old", "\r\n", "--new", "\n", "--count", "0")
    assert code == 0 and answer["diff_head"]
    assert path.read_bytes() == b"one\ntwo\n"


def test_symlink_inside_the_repository_edits_its_target(repo):
    (repo / "real.txt").write_text("old\n", encoding="utf-8")
    (repo / "link.txt").symlink_to("real.txt")
    code, answer = run(repo, "replace-in-file", "--path", "link.txt", "--old", "old", "--new", "new")
    assert code == 0, answer
    assert (repo / "link.txt").is_symlink()
    assert (repo / "real.txt").read_text(encoding="utf-8") == "new\n"


@pytest.mark.parametrize("name, extra", [
    ("json-peek", ()),
    ("replace-in-file", ("--old", "1", "--new", "2")),
])
def test_paths_outside_the_repository_are_refused(repo, name, extra):
    outside = repo.parent / "outside.json"
    outside.write_text('{"a": 1}', encoding="utf-8")
    (repo / "link.json").symlink_to(outside)
    for path in (str(outside), "../outside.json", "link.json"):
        code, answer = run(repo, name, "--path", path, *extra)
        assert code == 1 and "inside the repository" in answer["error"]
    assert outside.read_text(encoding="utf-8") == '{"a": 1}'


def test_json_peek_refuses_a_very_large_file(repo):
    with open(repo / "big.json", "wb") as handle:
        handle.truncate(20 * 1024 * 1024 + 1)
    code, answer = run(repo, "json-peek", "--path", "big.json")
    assert code == 1 and "larger than" in answer["error"]

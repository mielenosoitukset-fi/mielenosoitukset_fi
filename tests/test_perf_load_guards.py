"""Safety guards of the load-test kit in scripts/perf/load.

The kit drops collections, starts and stops process groups and writes result
files, so each guard that keeps it on this machine and out of the repository
is tested here: the MongoDB URI and database checks in seed.py, the
outside-the-repository check shared by stack.py and run.py, the start-time
check before stack.py stops a process group, and the owner-only state file.
"""

import importlib.util
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

_LOAD = Path(__file__).resolve().parent.parent / "scripts" / "perf" / "load"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _LOAD / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def kit():
    """Load seed, stack and run without leaving the kit's directory on sys.path,
    where its run.py would shadow the application's run module."""
    saved_path, saved_stack = list(sys.path), sys.modules.get("stack")
    try:
        stack = _load("stack", "stack.py")
        sys.modules["stack"] = stack  # run.py imports it by this name
        seed = _load("perf_load_seed", "seed.py")
        run = _load("perf_load_run", "run.py")
        yield seed, stack, run
    finally:
        sys.path[:] = saved_path
        if saved_stack is None:
            sys.modules.pop("stack", None)
        else:
            sys.modules["stack"] = saved_stack


@pytest.mark.parametrize("uri", [
    "mongodb://127.0.0.1:37117",
    "mongodb://127.0.0.1:37117/?directConnection=true",
    "mongodb://localhost:27017",
    "mongodb://[::1]:27017",
    "mongodb://127.0.0.1:1,localhost:2",
    "mongodb://%2Ftmp%2Fmongodb-27017.sock",
])
def test_seed_accepts_a_mongodb_on_this_machine(kit, uri):
    seed, _, _ = kit
    seed.check_local_uri(uri)


@pytest.mark.parametrize("uri", [
    # A local first host must not hide a remote one later in the seed list.
    "mongodb://127.0.0.1:27017,db.example.org:27017/?replicaSet=rs0",
    "mongodb://127.0.0.1:27017,db.example.org:27017",
    "mongodb://localhost,10.0.0.5",
    # A local member of a replica set can lead the driver to a remote primary.
    "mongodb://127.0.0.1:27017/?replicaSet=rs0",
    "mongodb://127.0.0.1:27017/?replicaset=rs0",
    "mongodb+srv://cluster.example.org/",
    "mongodb://db.example.org:27017",
    "mongodb://10.0.0.1",
    "mongodb://mielenosoitukset.fi",
    "http://127.0.0.1:27017",
    "",
])
def test_seed_refuses_any_mongodb_off_this_machine(kit, uri):
    seed, _, _ = kit
    with pytest.raises(SystemExit):
        seed.check_local_uri(uri)


@pytest.mark.parametrize("name,ok", [
    ("moso_load", True), ("moso_load_ab", True), ("moso_load_run_2", True),
    ("mielenosoitukset", False), ("mielenosoitukset_fi", False), ("admin", False),
    ("moso_loadx", False), ("moso_load_", False), ("", False),
])
def test_seed_writes_only_to_a_load_test_database(kit, name, ok):
    seed, _, _ = kit
    if ok:
        seed.check_load_db(name)
    else:
        with pytest.raises(SystemExit):
            seed.check_load_db(name)


def test_stack_and_results_stay_outside_the_repository(kit, tmp_path):
    _, stack, _ = kit
    for inside in (stack.REPO, stack.REPO / "results", stack.REPO / "scripts" / "perf" / "load" / "out"):
        with pytest.raises(SystemExit):
            stack.outside_repo(inside, "--out")
    assert stack.outside_repo(tmp_path / "out", "--out") == (tmp_path / "out").resolve()


def test_a_letter_case_variant_of_the_repository_is_refused(kit):
    _, stack, _ = kit
    variant = Path(str(stack.REPO).swapcase())
    if not variant.exists():
        pytest.skip("case-sensitive file system: a case variant is another path")
    with pytest.raises(SystemExit):
        stack.outside_repo(variant / "load-results" / "deep", "--out")


def test_another_work_tree_is_refused(kit, tmp_path):
    _, stack, _ = kit
    other = tmp_path / "other-checkout"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    for inside in (other, other / "results", other / "not" / "created" / "yet", other / ".git" / "x"):
        with pytest.raises(SystemExit) as raised:
            stack.outside_repo(inside, "--out")
        assert "inside a git repository or work tree" in str(raised.value)
    assert not (other / "not").exists()


def test_a_git_error_other_than_not_a_repository_refuses(kit, tmp_path, monkeypatch):
    _, stack, _ = kit

    def dubious(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 128, "", "fatal: detected dubious ownership in repository")

    monkeypatch.setattr(stack.subprocess, "run", dubious)
    with pytest.raises(SystemExit):
        stack.outside_repo(tmp_path / "out", "--out")


def test_results_are_ignored_by_git(kit):
    _, stack, _ = kit
    for name in ("busy.run.json", "busy.loadgen.json"):
        check = subprocess.run(["git", "-C", str(stack.REPO), "check-ignore", "-q", name])
        assert check.returncode == 0, name


def test_run_refuses_an_output_directory_inside_the_repository(kit, tmp_path, monkeypatch):
    _, stack, run = kit
    monkeypatch.setattr(sys, "argv", ["run.py", "--workdir", str(tmp_path), "--scenario", "quiet",
                                      "--out", str(stack.REPO / "load-results")])
    with pytest.raises(SystemExit) as raised:
        run.main()
    assert "inside the repository" in str(raised.value)
    assert not (stack.REPO / "load-results").exists()


def test_stack_refuses_a_workdir_inside_the_repository(kit, monkeypatch):
    _, stack, _ = kit
    target = stack.REPO / "load-stack"
    monkeypatch.setattr(sys, "argv", ["stack.py", "status", "--workdir", str(target)])
    with pytest.raises(SystemExit) as raised:
        stack.main()
    assert "inside the repository" in str(raised.value)
    assert not target.exists()


def test_stop_leaves_a_process_it_did_not_start(kit):
    _, stack, _ = kit
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        started = stack.process_start(proc.pid)
        assert started
        # A recorded start time from another process means the ID was reused.
        stack.stop_pid(proc.pid, "Thu Jan  1 00:00:00 1970", grace=1)
        stack.stop_pid(proc.pid, None, grace=1)
        assert proc.poll() is None
        stack.stop_pid(proc.pid, started, grace=5)
        deadline = time.time() + 5
        while proc.poll() is None and time.time() < deadline:
            time.sleep(0.05)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def test_state_file_is_owner_only(kit, tmp_path):
    _, stack, _ = kit
    stack.save_state(tmp_path, {"procs": {}, "args": {"control_token": "x" * 32}, "started": {}})
    mode = stat.S_IMODE(os.stat(stack.paths(tmp_path)["state"]).st_mode)
    assert mode == 0o600
    assert stack.load_state(tmp_path)["args"]["control_token"] == "x" * 32

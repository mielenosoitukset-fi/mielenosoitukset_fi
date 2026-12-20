"""The forced command's gate: accepted requests, stale refusal, rollback ancestry.

Runs against a throwaway origin and clone, never a host. The deploy snapshot it
would execute is a stub, so only the gate logic is exercised.
"""

import os
from pathlib import Path
import subprocess

import pytest

ENTRYPOINT = Path(__file__).resolve().parents[1] / "deploy" / "production_ssh_entrypoint.sh"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()


def make_repo(tmp_path):
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True)
    (clone / "deploy").mkdir()
    shas = []
    for name in ("one", "two"):
        (clone / "deploy" / "production_deploy.sh").write_text(f'echo "stub-deploy {name} $@"\n')
        git(clone, "add", ".")
        git(clone, "commit", "-q", "-m", name)
        shas.append(git(clone, "rev-parse", "HEAD"))
    git(clone, "push", "-q", "origin", "HEAD:main")
    git(clone, "checkout", "-q", "--detach", "HEAD")
    side = git(clone, "commit-tree", "-m", "side", f"{shas[0]}^{{tree}}")
    return clone, shas[0], shas[1], side


def run(clone, tmp_path, request):
    (tmp_path / "home").mkdir(exist_ok=True)
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path / "home"), "PRODUCTION_REPO_DIR": str(clone),
           "SSH_ORIGINAL_COMMAND": request, "TMPDIR": str(tmp_path)}
    return subprocess.run(["bash", str(ENTRYPOINT)], env=env, capture_output=True, text=True, timeout=30)


@pytest.mark.skipif(not os.access("/run", os.W_OK), reason="the entrypoint snapshots into /run")
def test_current_main_deploys(tmp_path):
    clone, _, new, _ = make_repo(tmp_path)
    result = run(clone, tmp_path, f"deploy {new}")
    assert result.returncode == 0, result.stderr
    assert f"stub-deploy two {new}" in result.stdout


def test_stale_deploy_exits_three_with_marker(tmp_path):
    clone, old, _, _ = make_repo(tmp_path)
    result = run(clone, tmp_path, f"deploy-routing {old}")
    assert result.returncode == 3
    assert f"Refusing a stale deployment: {old} is not the current origin/main." in result.stderr
    assert f"deploy_skipped=stale {old}" in result.stderr
    assert "stub-deploy" not in result.stdout


def test_bad_requests_are_rejected_with_two(tmp_path):
    clone, _, new, _ = make_repo(tmp_path)
    for request in ("", "shell", "deploy abc", f"deploy {new} extra", f"rollback {new[:39]}"):
        assert run(clone, tmp_path, request).returncode == 2, request


def test_rollback_must_name_a_commit_that_was_on_main(tmp_path):
    clone, _, _, side = make_repo(tmp_path)
    result = run(clone, tmp_path, f"rollback {side}")
    assert result.returncode == 1
    assert "never on origin/main" in result.stderr

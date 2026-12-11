from pathlib import Path
import subprocess
import sys

import yaml

from deploy.classify_deploy_result import classify, main

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "classify_deploy_result.py"

SHA = "9172021f" + "a" * 32
OTHER = "f30b6cde" + "b" * 32


def test_success_is_ok():
    assert classify(0, "Deployed\n", SHA) == "ok"


def test_host_refusal_for_this_sha_is_stale():
    out = f"Refusing a stale deployment: {SHA} is not the current origin/main.\n"
    assert classify(1, out, SHA) == "stale"


def test_deploy_script_refusal_after_lock_wait_is_stale():
    out = f"production_deploy.sh: requested {SHA}, but origin/main is {OTHER}; refusing a stale deployment\n"
    assert classify(1, out, SHA) == "stale"


def test_agreed_marker_needs_exit_three_and_this_sha():
    assert classify(3, f"deploy_skipped=stale {SHA}\n", SHA) == "stale"
    assert classify(1, f"deploy_skipped=stale {SHA}\n", SHA) == "failed"
    assert classify(3, f"deploy_skipped=stale {OTHER}\n", SHA) == "failed"
    assert classify(3, "something else exited 3\n", SHA) == "failed"


def test_refusal_for_another_sha_or_other_exit_code_is_a_real_failure():
    other = f"Refusing a stale deployment: {OTHER} is not the current origin/main.\n"
    assert classify(1, other, SHA) == "failed"
    mine = f"Refusing a stale deployment: {SHA} is not the current origin/main.\n"
    assert classify(2, mine, SHA) == "failed"
    assert classify(255, mine, SHA) == "failed"


def test_real_failures_and_embedded_text_are_failed():
    assert classify(1, "production_deploy.sh: no replacement worker served x\n", SHA) == "failed"
    embedded = f"log: Refusing a stale deployment: {SHA} is not the current origin/main.\n"
    assert classify(1, embedded, SHA) == "failed"
    assert classify(1, "", SHA) == "failed"
    assert classify(1, "Refusing", "not-a-sha") == "failed"


def test_main_reads_the_log_like_the_workflow_calls_it(tmp_path, capsys):
    log = tmp_path / "deploy.log"
    log.write_text(f"Refusing a stale deployment: {SHA} is not the current origin/main.\n")
    main(["--sha", SHA, "--exit-code", "1", "--log", str(log)])
    assert capsys.readouterr().out == "stale\n"
    main(["--sha", SHA, "--exit-code", "0", "--log", str(log)])
    assert capsys.readouterr().out == "ok\n"


def test_main_missing_or_empty_log_with_nonzero_exit_is_failed(tmp_path, capsys):
    main(["--sha", SHA, "--exit-code", "1", "--log", str(tmp_path / "absent.log")])
    assert capsys.readouterr().out == "failed\n"
    empty = tmp_path / "empty.log"
    empty.write_text("")
    main(["--sha", SHA, "--exit-code", "255", "--log", str(empty)])
    assert capsys.readouterr().out == "failed\n"


def test_cli_exits_zero_and_prints_one_word(tmp_path):
    log = tmp_path / "deploy.log"
    log.write_text(f"deploy_skipped=stale {SHA}\n")
    for code, want in (("3", "stale"), ("1", "failed"), ("0", "ok")):
        result = subprocess.run([sys.executable, str(SCRIPT), "--sha", SHA, "--exit-code", code,
                                 "--log", str(log)], capture_output=True, text=True)
        assert result.returncode == 0 and result.stdout == f"{want}\n", (code, result)
    bad = subprocess.run([sys.executable, str(SCRIPT), "--sha", SHA], capture_output=True, text=True)
    assert bad.returncode == 2


def test_workflow_skips_verify_and_rollback_for_a_stale_release():
    workflow = yaml.load(Path(".github/workflows/production-deploy.yml").read_text(), Loader=yaml.BaseLoader)
    steps = {step["name"]: step for step in workflow["jobs"]["deploy"]["steps"]}
    neutral = "steps.deploy_origin.outputs.skipped != 'stale'"
    for name in (
        "Verify public health endpoint",
        "Verify public API endpoint",
        "Roll back to the previous verified release",
    ):
        assert neutral in steps[name]["if"], name
    assert "failure()" in steps["Roll back to the previous verified release"]["if"]


# --- run the deploy step's real shell body, the way Actions runs it (bash -e) ---

import os

REPO = Path(__file__).resolve().parents[1]


def _step_body():
    workflow = yaml.load((REPO / ".github/workflows/production-deploy.yml").read_text(), Loader=yaml.BaseLoader)
    steps = {step["name"]: step for step in workflow["jobs"]["deploy"]["steps"]}
    step = steps["Deploy Flask, the React host and the Go API"]
    assert "shell" not in step  # Actions then uses `bash -e {0}`
    return step["run"]


def _run_step(tmp_path, ssh_exit, ssh_output, cwd=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "ssh").write_text(f"#!/bin/bash\ncat <<'OUT'\n{ssh_output}OUT\nexit {ssh_exit}\n")
    (bin_dir / "ssh").chmod(0o755)
    (bin_dir / "cloudflared").write_text("#!/bin/bash\nexit 0\n")
    (bin_dir / "cloudflared").chmod(0o755)
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    output = tmp_path / "github_output"
    output.write_text("")
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
        "RUNNER_TEMP": str(runner_temp),
        "GITHUB_SHA": SHA,
        "ACTIVATE_ROUTING": "false",
        "SSH_OPTIONS": "-o BatchMode=yes",
        "PRODUCTION_SSH_USER": "deploy-ci",
        "PRODUCTION_SSH_HOST": "ssh.example.test",
        "TUNNEL_SERVICE_TOKEN_ID": "x",
        "TUNNEL_SERVICE_TOKEN_SECRET": "x",
    }
    result = subprocess.run(["bash", "-e", "-c", _step_body()], cwd=cwd or REPO, env=env,
                            capture_output=True, text=True)
    return result, output.read_text()


def test_step_stale_refusal_is_a_neutral_skip_under_bash_e(tmp_path):
    line = f"Refusing a stale deployment: {SHA} is not the current origin/main.\n"
    result, out = _run_step(tmp_path, 1, line)
    assert result.returncode == 0, result
    assert "skipped=stale" in out and "verified_sha" not in out


def test_step_normal_deploy_writes_verified_sha_under_bash_e(tmp_path):
    result, out = _run_step(tmp_path, 0, "Deployed\n")
    assert result.returncode == 0, result
    assert f"verified_sha={SHA}" in out and "skipped" not in out


def test_step_other_failure_still_fails_with_the_ssh_status_under_bash_e(tmp_path):
    result, out = _run_step(tmp_path, 7, "production_deploy.sh: no replacement worker served x\n")
    assert result.returncode == 7, result
    assert out == ""


def test_step_refusal_for_another_sha_still_fails(tmp_path):
    line = f"Refusing a stale deployment: {OTHER} is not the current origin/main.\n"
    result, out = _run_step(tmp_path, 1, line)
    assert result.returncode == 1 and out == ""


def test_step_broken_classifier_after_successful_deploy_still_succeeds(tmp_path):
    fake = tmp_path / "cwd"
    (fake / "deploy").mkdir(parents=True)
    (fake / "deploy" / "classify_deploy_result.py").write_text("raise SystemExit('boom')\n")
    result, out = _run_step(tmp_path, 0, "Deployed\n", cwd=fake)
    assert result.returncode == 0, result
    assert f"verified_sha={SHA}" in out and "skipped" not in out


def test_step_missing_classifier_after_failed_deploy_still_fails(tmp_path):
    empty = tmp_path / "cwd"
    empty.mkdir()
    line = f"Refusing a stale deployment: {SHA} is not the current origin/main.\n"
    result, out = _run_step(tmp_path, 1, line, cwd=empty)
    assert result.returncode == 1 and out == ""

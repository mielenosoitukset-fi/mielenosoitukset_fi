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

from pathlib import Path

import yaml

from deploy.classify_deploy_result import classify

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

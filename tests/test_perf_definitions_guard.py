"""The VELOCITY definitions guard rejects loosened targets without a decision entry."""

import subprocess
from pathlib import Path

import pytest

from scripts.perf import definitions_guard as guard

ACCEPTANCE = """\
measurement:
  segments: [mobile, desktop]
  min_samples: {p50: 100, p95: 400}
site_wide:
  TTFB: {p75: 250, p95: 350}
  CLS: {p75: 0.05}
routes_file: route-budgets.yaml
resource_budgets:
  initial_js_compressed_kib: 100
status:
  site_wide:
    TTFB: NOT_YET_ACHIEVED
"""
ROUTES = """\
routes:
  - {route: "/", page_type: index, TTFB: 300, LCP: 1500, CLS: 0.05, ssr: false}
  - {route: "/cities", page_type: cities, TTFB: 350, LCP: 1200, CLS: 0.10, ssr: true}
"""
LOG = "# Mission decision log\n\n- **2026-12-11: First decision.** Reason.\n"


def run(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    velocity = tmp_path / guard.VELOCITY
    velocity.mkdir(parents=True)
    (tmp_path / guard.ACCEPTANCE).write_text(ACCEPTANCE)
    (tmp_path / guard.ROUTES).write_text(ROUTES)
    (tmp_path / guard.DECISION_LOG).write_text(LOG)
    (tmp_path / "scripts/perf").mkdir(parents=True)
    (tmp_path / "scripts/perf/budgets.config.json").write_text("{}\n")
    run("git", "init", "-q", cwd=tmp_path)
    run("git", "-c", "user.name=t", "-c", "user.email=t@example.test", "add", ".", cwd=tmp_path)
    run("git", "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "base", cwd=tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def edit(repo: Path, path: str, old: str, new: str) -> None:
    target = repo / path
    text = target.read_text()
    assert old in text
    target.write_text(text.replace(old, new))


def test_unchanged_and_tightened_pass(repo):
    assert guard.main(["--base", "HEAD"]) == 0
    edit(repo, guard.ACCEPTANCE, "p95: 350", "p95: 300")
    edit(repo, guard.ROUTES, "LCP: 1200", "LCP: 1000")
    edit(repo, guard.ROUTES, "CLS: 0.05, ssr: false", "CLS: 0.05, ssr: true")
    edit(repo, guard.ACCEPTANCE, "TTFB: NOT_YET_ACHIEVED", "TTFB: VERIFIED_ACHIEVED")
    assert guard.findings_for(guard.git("rev-parse", "HEAD").strip()) == []
    assert guard.main(["--base", "HEAD"]) == 0


def test_any_measurement_change_counts(repo):
    edit(repo, guard.ACCEPTANCE, "p95: 400", "p95: 500")
    assert guard.findings_for(guard.git("rev-parse", "HEAD").strip()) == ["acceptance.measurement: definition changed"]


@pytest.mark.parametrize(
    "path, old, new, expected",
    [
        (guard.ACCEPTANCE, "p95: 350", "p95: 351", "acceptance.site_wide.TTFB.p95: loosened 350 -> 351"),
        (guard.ACCEPTANCE, "CLS: {p75: 0.05}", "CLS: {}", "acceptance.site_wide.CLS.p75: removed"),
        (guard.ACCEPTANCE, "initial_js_compressed_kib: 100", "initial_js_compressed_kib: 150",
         "acceptance.resource_budgets.initial_js_compressed_kib: loosened 100 -> 150"),
        (guard.ACCEPTANCE, "p95: 400", "p95: 399", "acceptance.measurement.min_samples.p95: loosened 400 -> 399"),
        (guard.ACCEPTANCE, "[mobile, desktop]", "[mobile]", "acceptance.measurement.segments: changed"),
        (guard.ROUTES, "LCP: 1200", "LCP: 1500", "route /cities LCP: loosened 1200 -> 1500"),
        (guard.ROUTES, "CLS: 0.10, ssr: true", "CLS: 0.10, ssr: unknown", "route /cities ssr: changed True -> 'unknown'"),
        (guard.ROUTES, '  - {route: "/cities"', '  - {route: "/kaupungit"', "route /cities: removed or renamed"),
        ("scripts/perf/budgets.config.json", "{}", '{"a": 1}', "scripts/perf/budgets.config.json: protected harness file changed"),
    ],
)
def test_loosening_needs_a_new_decision_entry(repo, path, old, new, expected):
    edit(repo, path, old, new)
    findings = guard.findings_for(guard.git("rev-parse", "HEAD").strip())
    assert any(finding.startswith(expected) for finding in findings), findings
    assert guard.main(["--base", "HEAD"]) == 1
    # Editing an existing entry is not enough.
    edit(repo, guard.DECISION_LOG, "Reason.", "Reason, reworded.")
    assert guard.main(["--base", "HEAD"]) == 1
    with (repo / guard.DECISION_LOG).open("a") as handle:
        handle.write("- **2026-12-12: Loosen for a stated\n  reason.** Approved by the maintainer.\n")
    assert guard.main(["--base", "HEAD"]) == 0


def test_deleted_definitions_fail(repo):
    (repo / guard.ROUTES).unlink()
    assert guard.main(["--base", "HEAD"]) == 1

"""Tests for definitions_guard.py: python -m unittest scripts/perf/test_definitions_guard.py

Each test builds a small git repository with the real definition files, makes
one change and runs the guard against the base commit, as CI does.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
GUARD = HERE / "definitions_guard.py"
VELOCITY = "docs/performance/velocity"
ACCEPTANCE = f"{VELOCITY}/acceptance-criteria.yaml"
ROUTES = f"{VELOCITY}/route-budgets.yaml"
LOG = f"{VELOCITY}/decision-log.md"
ENTRY = "- **2030-01-01: A new decision.** Why it was taken.\n"


class GuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="guard-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        for path in (ACCEPTANCE, ROUTES, LOG):
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / path, target)
        self.write("scripts/perf/budgets.config.json", '{"a": 1}\n')
        self.write("scripts/perf/package.json", '{"dependencies": {}}\n')
        self.write("scripts/perf/README.md", "Harness notes.\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def edit(self, path: str, old: str, new: str) -> None:
        target = self.root / path
        text = target.read_text(encoding="utf-8")
        self.assertIn(old, text)
        target.write_text(text.replace(old, new, 1), encoding="utf-8")

    def add_entry(self) -> None:
        self.edit(LOG, "\n- **", f"\n{ENTRY}- **")

    def guard(self) -> tuple[int, str]:
        result = subprocess.run([sys.executable, str(GUARD), "--base", self.base], cwd=self.root,
                                capture_output=True, text=True, env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"})
        return result.returncode, result.stdout + result.stderr

    def assertFails(self, needle: str | None = None) -> None:
        code, output = self.guard()
        self.assertEqual(code, 1, output)
        if needle:
            self.assertIn(needle, output)

    def assertPasses(self) -> None:
        code, output = self.guard()
        self.assertEqual(code, 0, output)

    def test_unchanged_and_tightened_pass(self) -> None:
        self.assertPasses()
        self.edit(ACCEPTANCE, "p95: 350", "p95: 300")
        self.assertPasses()

    def test_a_loosened_target_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "p95: 350", "p95: 9000")
        self.add_entry()
        self.assertFails("loosened: acceptance.site_wide.TTFB.p95: loosened 350 -> 9000")

    def test_a_removed_route_or_route_target_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ROUTES, '  - {route: "/submit"', '  # - {route: "/submit"')
        self.add_entry()
        self.assertFails("route /submit: removed or renamed")

    def test_a_route_moved_away_from_ssr_fails(self) -> None:
        self.edit(ROUTES, "CLS: 0.10, ssr: true}", "CLS: 0.10, ssr: false}")
        self.add_entry()
        self.assertFails("ssr: changed True -> False")

    def test_lowering_min_samples_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "p95: 400", "p95: 40")
        self.add_entry()
        self.assertFails("min_samples.p95: loosened 400 -> 40")

    def test_a_definition_change_needs_a_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "windows: [24h, 7d, 28d]", "windows: [24h, 7d, 30d]")
        self.assertFails("acceptance.measurement: definition changed")
        self.add_entry()
        self.assertPasses()

    def test_a_protected_file_change_needs_a_decision_entry(self) -> None:
        self.edit("scripts/perf/budgets.config.json", '"a": 1', '"a": 2')
        self.assertFails("scripts/perf/budgets.config.json: protected harness file changed")
        self.add_entry()
        self.assertPasses()

    def test_renaming_or_moving_a_protected_file_counts(self) -> None:
        self.git("mv", "scripts/perf/budgets.config.json", "scripts/perf/budgets.cfg")
        self.assertFails("scripts/perf/budgets.config.json: protected harness file changed")
        self.git("mv", "scripts/perf/budgets.cfg", "docs/x.json")
        self.assertFails("scripts/perf/budgets.config.json: protected harness file changed")

    def test_new_plug_ins_dependencies_and_guard_tests_are_protected(self) -> None:
        for path in ("scripts/perf/checks/x.mjs", "scripts/perf/package.json", "scripts/perf/package-lock.json",
                     "scripts/perf/test_definitions_guard.py", "scripts/perf/test/a.test.mjs",
                     "scripts/perf/lib/new.mjs", ".github/workflows/perf.yml"):
            with self.subTest(path=path):
                self.write(path, "changed\n")
                self.assertFails(f"{path}: protected harness file changed")
                (self.root / path).unlink()
                self.git("checkout", "-q", "--", ".")

    def test_the_readme_is_free(self) -> None:
        self.edit("scripts/perf/README.md", "notes", "more notes")
        self.assertPasses()

    def test_rewording_or_replacing_an_entry_is_not_a_new_entry(self) -> None:
        self.edit("scripts/perf/budgets.config.json", '"a": 1', '"a": 2')
        text = (self.root / LOG).read_text(encoding="utf-8")
        first = text.index("- **")
        end = text.index("**", first + 4)
        # Same number of entries, one reworded: not accepted.
        self.write(LOG, text[:first + 4] + "2030-01-01: Reworded" + text[end:])
        self.assertFails("need a new dated entry")
        # One entry dropped and another added: still the same count, not accepted.
        self.write(LOG, text.replace(text[first:text.index("\n- **", first + 1) + 1], ENTRY, 1))
        self.assertFails("need a new dated entry")


if __name__ == "__main__":
    unittest.main()

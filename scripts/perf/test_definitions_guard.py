"""Tests for definitions_guard.py: python -m unittest scripts/perf/test_definitions_guard.py

Each test builds a small git repository with the real definition files, commits
one change and runs the guard on HEAD against the base commit, as CI does.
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
PROTOCOL = f"{VELOCITY}/benchmark-protocol.md"
HOME = '{route: "/", page_type: index, TTFB: 300, LCP: 1500, INP: 100, CLS: 0.05, ssr: false}'
CITIES = '{route: "/cities", page_type: cities, TTFB: 350, LCP: 1200, INP: 100, CLS: 0.10, ssr: true}'
ENTRY = "- **2030-01-01: A new decision.** Why it was taken.\n"
# Only the test's own settings: no global or system git config (signing, hooks).
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GIT_SETTINGS = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                "-c", f"core.hooksPath={os.devnull}")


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
        self.write("scripts/perf/fixtures/stack.mjs", "export const stack = 1;\n")
        self.write(PROTOCOL, "# Benchmark protocol\n")
        self.git("init", "-q")
        self.commit()
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *GIT_SETTINGS, *args], cwd=self.root, check=True, capture_output=True,
                              text=True, env=GIT_ENV).stdout

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")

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

    def reset(self) -> None:
        """Back to the base commit, with no stray files."""
        self.git("reset", "-q", "--hard", self.base)
        self.git("clean", "-qfdx")

    def guard(self, commit: bool = True) -> tuple[int, str]:
        """Commit the working tree (unless told not to), then run the guard on HEAD."""
        if commit:
            self.commit()
        result = subprocess.run([sys.executable, str(GUARD), "--base", self.base], cwd=self.root,
                                capture_output=True, text=True, env=GIT_ENV)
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

    def test_only_commits_count_never_the_working_tree(self) -> None:
        self.edit(ACCEPTANCE, "p95: 350", "p95: 9000")
        self.add_entry()
        self.assertFails("acceptance.site_wide.TTFB.p95: loosened 350 -> 9000")
        # A job step that puts the base's files back on disk changes nothing.
        self.git("checkout", "-q", self.base, "--", ".")
        code, output = self.guard(commit=False)
        self.assertEqual(code, 1, output)
        self.assertIn("acceptance.site_wide.TTFB.p95: loosened 350 -> 9000", output)
        # The same for a committed harness change hidden on disk.
        self.reset()
        self.edit("scripts/perf/budgets.config.json", '"a": 1', '"a": 2')
        self.commit()
        self.git("checkout", "-q", self.base, "--", ".")
        code, output = self.guard(commit=False)
        self.assertEqual(code, 1, output)
        self.assertIn("scripts/perf/budgets.config.json: protected harness file changed", output)
        # Nor does an uncommitted loosening on disk: it is not part of the change.
        self.reset()
        self.edit(ACCEPTANCE, "p95: 350", "p95: 9000")
        code, output = self.guard(commit=False)
        self.assertEqual(code, 0, output)

    def test_forms_yaml_1_1_and_1_2_read_differently_fail_even_with_a_decision_entry(self) -> None:
        budget = "initial_js_compressed_kib: 100"
        home = '{route: "/", page_type: index, TTFB: 300,'
        cases = {
            # PyYAML reads 100, the harness 144.
            "leading zero": (ACCEPTANCE, budget, "initial_js_compressed_kib: 0144", "'0144' reads differently"),
            # PyYAML reads numbers, the harness strings, which turn its checks off.
            "underscore": (ACCEPTANCE, budget, "initial_js_compressed_kib: 1_00", "'1_00' reads differently"),
            "sexagesimal": (ACCEPTANCE, "initial_total_transfer_kib: 300", "initial_total_transfer_kib: 5:00",
                            "'5:00' reads differently"),
            # No comparison with NaN can fail.
            "nan": (ROUTES, home, '{route: "/", page_type: index, TTFB: .nan,', "'.nan' reads differently"),
            "inf": (ACCEPTANCE, budget, "initial_js_compressed_kib: .inf", "'.inf' reads differently"),
            # A string for PyYAML, 100 for the harness.
            "exponent": (ACCEPTANCE, budget, "initial_js_compressed_kib: 1e2", "'1e2' reads differently"),
            # PyYAML merges the budget in; the harness sees a "<<" key and no budget.
            "merge key": (ACCEPTANCE, budget, "<<: {initial_js_compressed_kib: 100}", "a merge key (<<)"),
            "anchor": (ROUTES, home, '{route: "/", page_type: index, TTFB: &home 300,', "an anchor (&home)"),
            "alias": (ROUTES, "TTFB: 350", "TTFB: *home", "an alias (*home)"),
            "tag": (ACCEPTANCE, budget, "initial_js_compressed_kib: !!int 100", "a tag (tag:yaml.org,2002:int)"),
            # PyYAML reads True, the harness the string "yes", and its SSR check stops.
            "yes": (ROUTES, "CLS: 0.10, ssr: true}", "CLS: 0.10, ssr: yes}", "'yes' reads differently"),
            # PyYAML keeps the last key; the harness refuses the file.
            "duplicate key": (ACCEPTANCE, budget, f"initial_js_compressed_kib: 900\n  {budget}",
                              "duplicate key 'initial_js_compressed_kib'"),
            "directive": (ACCEPTANCE, "measurement:", "%YAML 1.1\n---\nmeasurement:", "a %YAML or %TAG directive"),
        }
        for name, (path, old, new, needle) in cases.items():
            with self.subTest(name):
                if name == "alias":
                    self.edit(ROUTES, home, '{route: "/", page_type: index, TTFB: &home 300,')
                self.edit(path, old, new)
                self.add_entry()
                self.assertFails(f"refused: {path} line ")
                self.assertFails(needle)
                self.reset()

    def test_pointing_routes_file_at_another_file_fails_even_with_a_decision_entry(self) -> None:
        text = (self.root / ROUTES).read_text(encoding="utf-8")
        loose = text.replace('{route: "/", page_type: index, TTFB: 300, LCP: 1500,',
                             '{route: "/", page_type: index, TTFB: 9000, LCP: 9000,')
        self.assertNotEqual(loose, text)
        self.write(f"{VELOCITY}/rb2.yaml", loose)
        self.edit(ACCEPTANCE, "routes_file: route-budgets.yaml", "routes_file: rb2.yaml")
        self.add_entry()
        self.assertFails("loosened: acceptance.routes_file: changed 'route-budgets.yaml' -> 'rb2.yaml'")

    def test_route_targets_are_compared_in_the_file_the_base_names(self) -> None:
        # A base that already names another file (as only the maintainer could approve).
        self.git("mv", ROUTES, f"{VELOCITY}/rb2.yaml")
        self.edit(ACCEPTANCE, "routes_file: route-budgets.yaml", "routes_file: rb2.yaml")
        self.commit()
        self.base = self.git("rev-parse", "HEAD").strip()
        self.edit(f"{VELOCITY}/rb2.yaml", '{route: "/", page_type: index, TTFB: 300,',
                  '{route: "/", page_type: index, TTFB: 9000,')
        self.add_entry()
        self.assertFails("loosened: route / TTFB: loosened 300 -> 9000")

    # Cases ported from the former tests/test_perf_definitions_guard.py.

    def test_a_loosened_resource_budget_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "initial_js_compressed_kib: 100", "initial_js_compressed_kib: 150")
        self.add_entry()
        self.assertFails("loosened: acceptance.resource_budgets.initial_js_compressed_kib: loosened 100 -> 150")

    def test_a_removed_site_wide_target_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "CLS: {p50: 0.01, p75: 0.05,", "CLS: {p50: 0.01,")
        self.add_entry()
        self.assertFails("loosened: acceptance.site_wide.CLS.p75: removed")

    def test_each_loosened_route_metric_fails_even_with_a_decision_entry(self) -> None:
        cities = '{route: "/cities", page_type: cities, TTFB: 350, LCP: 1200, INP: 100, CLS: 0.10,'
        for metric, old, new, change in (("TTFB", "TTFB: 350", "TTFB: 351", "350 -> 351"),
                                         ("LCP", "LCP: 1200", "LCP: 1500", "1200 -> 1500"),
                                         ("INP", "INP: 100", "INP: 101", "100 -> 101"),
                                         ("CLS", "CLS: 0.10", "CLS: 0.11", "0.1 -> 0.11")):
            with self.subTest(metric):
                self.edit(ROUTES, cities, cities.replace(old, new))
                self.add_entry()
                self.assertFails(f"loosened: route /cities {metric}: loosened {change}")
                self.reset()

    def test_a_removed_route_metric_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ROUTES, '{route: "/cities", page_type: cities, TTFB: 350, LCP: 1200, INP: 100,',
                  '{route: "/cities", page_type: cities, TTFB: 350, LCP: 1200,')
        self.add_entry()
        self.assertFails("loosened: route /cities INP: removed")

    def test_a_route_moved_to_ssr_unknown_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ROUTES, 'page_type: cities, TTFB: 350, LCP: 1200, INP: 100, CLS: 0.10, ssr: true}',
                  'page_type: cities, TTFB: 350, LCP: 1200, INP: 100, CLS: 0.10, ssr: unknown}')
        self.add_entry()
        self.assertFails("loosened: route /cities ssr: changed True -> 'unknown'")

    def test_a_renamed_route_fails_even_with_a_decision_entry(self) -> None:
        self.edit(ROUTES, '{route: "/cities"', '{route: "/kaupungit"')
        self.add_entry()
        self.assertFails("loosened: route /cities: removed or renamed")

    def test_any_measurement_change_needs_a_decision_entry(self) -> None:
        # Raising min_samples is stricter, and dropping a segment is not a number,
        # but both change the measurement definition.
        for old, new in (("p95: 400", "p95: 500"), ("segments: [mobile, desktop]", "segments: [mobile]")):
            with self.subTest(new):
                self.edit(ACCEPTANCE, old, new)
                self.assertFails("changed: acceptance.measurement: definition changed")
                self.add_entry()
                self.assertPasses()
                self.reset()

    def test_a_deleted_definition_file_fails_even_with_a_decision_entry(self) -> None:
        for path in (ACCEPTANCE, ROUTES):
            with self.subTest(path):
                (self.root / path).unlink()
                self.add_entry()
                self.assertFails(f"loosened: {path}: deleted")
                self.reset()

    def test_a_definition_file_that_does_not_parse_fails_even_with_a_decision_entry(self) -> None:
        for path, old, new in ((ACCEPTANCE, "routes_file: route-budgets.yaml", "routes_file: [route-budgets.yaml"),
                               (ROUTES, HOME, HOME.replace("}", ""))):
            with self.subTest(path):
                self.edit(path, old, new)
                self.add_entry()
                self.assertFails(f"loosened: {path}: does not parse")
                self.reset()

    def test_a_definition_file_of_the_wrong_shape_fails_even_with_a_decision_entry(self) -> None:
        for path, text, needle in ((ACCEPTANCE, "- a list\n", "not a mapping"),
                                   (ROUTES, "routes: [5]\n", "unexpected structure")):
            with self.subTest(needle):
                self.write(path, text)
                self.add_entry()
                self.assertFails(f"loosened: {path}: {needle}")
                self.reset()

    def test_a_number_changed_to_a_string_fails_even_with_a_decision_entry(self) -> None:
        # Both YAML versions read these as strings, so only the number comparison catches them.
        for path, old, new, needle in (
                (ACCEPTANCE, "p95: 350", 'p95: "350"', "acceptance.site_wide.TTFB.p95: changed 350 -> '350'"),
                (ROUTES, HOME, HOME.replace("TTFB: 300", "TTFB: fast"), "route / TTFB: changed 300 -> 'fast'")):
            with self.subTest(needle):
                self.edit(path, old, new)
                self.add_entry()
                self.assertFails(f"loosened: {needle}")
                self.reset()

    def test_status_changes_need_no_decision_entry(self) -> None:
        self.edit(ACCEPTANCE, "    TTFB: NOT_YET_ACHIEVED", "    TTFB: VERIFIED_ACHIEVED")
        self.edit(ACCEPTANCE, "    CLS: NOT_YET_ACHIEVED\n", "")
        self.assertPasses()

    def test_moving_a_route_to_ssr_needs_no_decision_entry(self) -> None:
        self.edit(ROUTES, HOME, HOME.replace("ssr: false", "ssr: true"))
        self.assertPasses()

    def test_the_protocol_and_fixtures_are_protected(self) -> None:
        for path in (PROTOCOL, "scripts/perf/fixtures/stack.mjs"):
            with self.subTest(path):
                self.write(path, "changed\n")
                self.assertFails(f"harness: {path}: protected harness file changed")
                self.add_entry()
                self.assertPasses()
                self.reset()

    def test_other_route_and_definition_changes_need_a_decision_entry(self) -> None:
        cases = (
            (ROUTES, CITIES, CITIES.replace("page_type: cities", "page_type: towns"),
             "route /cities page_type: changed 'cities' -> 'towns'"),
            (ROUTES, CITIES, CITIES.replace("ssr: true}", "ssr: true, owner: lane}"), "route /cities owner: added"),
            (ROUTES, CITIES, f"{CITIES}\n  - {CITIES.replace('/cities', '/new')}", "route /new: added"),
            (ROUTES, "routes:", "owner: lane\nroutes:", "route-budgets.owner: changed"),
            (ACCEPTANCE, "routes_file:", "owner: lane\nroutes_file:", "acceptance.owner: added"),
        )
        for path, old, new, needle in cases:
            with self.subTest(needle):
                self.edit(path, old, new)
                self.assertFails(f"changed: {needle}")
                self.add_entry()
                self.assertPasses()
                self.reset()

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
                self.reset()

    def test_every_file_under_the_harness_folder_is_protected(self) -> None:
        for path in ("scripts/perf/.npmrc", "scripts/perf/lib/x.cjs", "scripts/perf/x.ts", "scripts/perf/x.sh",
                     "scripts/perf/checks/notes.txt", "scripts/perf/fixtures/data.yaml", "scripts/perf/ä.sh",
                     "scripts/perf/checks/NOTES.md"):
            with self.subTest(path=path):
                self.write(path, "changed\n")
                self.assertFails(f"{path}: protected harness file changed")
                self.add_entry()
                self.assertPasses()
                self.reset()

    def test_a_mode_change_is_a_change(self) -> None:
        (self.root / "scripts/perf/budgets.config.json").chmod(0o755)
        self.assertFails("scripts/perf/budgets.config.json: protected harness file changed")

    def test_symlinks_are_refused_even_with_a_decision_entry(self) -> None:
        # A plug-in folder that points elsewhere: budgets.mjs would import whatever is there.
        with self.subTest("checks folder"):
            self.write("tools/pc/x.mjs", "export default () => ({results: []});\n")
            os.symlink("../../tools/pc", self.root / "scripts/perf/checks")
            self.add_entry()
            self.assertFails("refused: scripts/perf/checks: a symlink")
            self.reset()
        with self.subTest("route-budgets.yaml"):
            routes = self.root / ROUTES
            self.write(f"{VELOCITY}/rb3.yaml", routes.read_text(encoding="utf-8"))
            routes.unlink()
            os.symlink("rb3.yaml", routes)
            self.add_entry()
            self.assertFails(f"refused: {ROUTES}: a symlink")
            self.reset()
        with self.subTest("acceptance-criteria.yaml"):
            acceptance = self.root / ACCEPTANCE
            self.write(f"{VELOCITY}/ac.yaml", acceptance.read_text(encoding="utf-8"))
            acceptance.unlink()
            os.symlink("ac.yaml", acceptance)
            self.add_entry()
            self.assertFails(f"refused: {ACCEPTANCE}: a symlink")
            self.reset()
        with self.subTest("the whole harness folder"):
            shutil.copytree(self.root / "scripts/perf", self.root / "tools/perf")
            shutil.rmtree(self.root / "scripts/perf")
            os.symlink("../tools/perf", self.root / "scripts/perf")
            self.add_entry()
            self.assertFails("refused: scripts/perf: a symlink")
            self.reset()
        with self.subTest("a submodule"):
            # As in a checkout without submodules: a gitlink over an empty folder.
            (self.root / "scripts/perf/checks").mkdir()
            self.git("update-index", "--add", "--cacheinfo", f"160000,{self.base},scripts/perf/checks")
            self.add_entry()
            self.assertFails("refused: scripts/perf/checks: a submodule")
            self.reset()
        with self.subTest("a folder above the definitions"):
            shutil.copytree(self.root / VELOCITY, self.root / "docs/v2")
            shutil.rmtree(self.root / VELOCITY)
            os.symlink("../v2", self.root / VELOCITY)
            self.assertFails(f"refused: {VELOCITY}: a symlink")
            self.reset()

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

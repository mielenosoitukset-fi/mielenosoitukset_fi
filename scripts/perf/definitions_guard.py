#!/usr/bin/env python3
"""Fail a change that loosens VELOCITY targets or edits the measurement harness
without a new decision-log entry.

Compares two commits: HEAD against a base (default: HEAD^1, which is the base
branch for a pull request merge commit and the previous entry for a merge queue
group commit). Only committed content counts; the working tree and untracked
files are never read, so nothing a job writes to disk can change the verdict.
See scripts/perf/README.md.

Loosening (all current targets are "lower is better"):
- any target value raised in acceptance-criteria.yaml (site_wide, resource_budgets)
  or route-budgets.yaml (per-route TTFB/LCP/INP/CLS);
- a target, metric, route or whole file removed; a route renamed;
- min_samples lowered, or any other change to the measurement block;
- a route's ssr flag changed to anything except true, or its page_type changed.
The status subtree is ignored: lanes update it as work lands.

A loosened target always fails: only the maintainer can approve it
(acceptance-criteria.yaml header), by merging past this check herself. Agents
do not arm auto-merge on such pull requests.

Other changes fail unless docs/performance/velocity/decision-log.md gains a new
dated entry ("- **YYYY-MM-DD: ...") that is not in the base; rewording or
replacing an entry adds none. They are:
- a definition change that loosens nothing (a route's page_type, a
  non-numeric change to the measurement block, other keys);
- any change to a harness file in PROTECTED_FILES (added, edited, deleted or
  renamed), so the guard, its tests, its workflow, the harness and its
  dependencies cannot change unrecorded.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import subprocess
import sys

import yaml

VELOCITY = "docs/performance/velocity"
ACCEPTANCE = f"{VELOCITY}/acceptance-criteria.yaml"
ROUTES = f"{VELOCITY}/route-budgets.yaml"
DECISION_LOG = f"{VELOCITY}/decision-log.md"
# fnmatch's * also matches "/", so each pattern covers subfolders too: every
# script, config and dependency file of the harness, including plug-ins in
# scripts/perf/checks/ and the guard's own tests. Only the README is free.
PROTECTED_FILES = (
    ".github/workflows/perf.yml",
    f"{VELOCITY}/benchmark-protocol.md",
    "scripts/perf/*.py",
    "scripts/perf/*.mjs",
    "scripts/perf/*.js",
    "scripts/perf/*.json",
    "scripts/perf/fixtures/*",
)
# Keys where a higher value is stricter. Everything else is lower-is-better.
HIGHER_IS_STRICTER = {"min_samples"}
ROUTE_METRICS = ("TTFB", "LCP", "INP", "CLS")
ENTRY = re.compile(r"^- \*\*(\d{4}-\d{2}-\d{2}\b[\s\S]*?)\*\*", re.MULTILINE)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def at_commit(commit: str, path: str) -> str | None:
    """The file at path in commit, or None if the commit has no such file."""
    result = subprocess.run(["git", "show", f"{commit}:{path}"], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


LOOSENED, CHANGED, HARNESS = "loosened", "changed", "harness"
Finding = tuple[str, str]


def compare_numbers(path: str, old, new, findings: list[Finding], stricter_up: bool = False) -> None:
    """Recursively flag raised (or, for stricter_up keys, lowered) numbers, removals and
    any other change to a target, which could weaken it (a unit, a type)."""
    if isinstance(old, dict):
        if not isinstance(new, dict):
            findings.append((LOOSENED, f"{path}: changed from a mapping to {new!r}"))
            return
        for key, value in old.items():
            child = f"{path}.{key}"
            if key not in new:
                findings.append((LOOSENED, f"{child}: removed"))
                continue
            compare_numbers(child, value, new[key], findings, stricter_up or key in HIGHER_IS_STRICTER)
        return
    if isinstance(old, bool) or not isinstance(old, (int, float)):
        if old != new:
            findings.append((LOOSENED, f"{path}: changed {old!r} -> {new!r}"))
        return
    if isinstance(new, bool) or not isinstance(new, (int, float)):
        findings.append((LOOSENED, f"{path}: changed {old!r} -> {new!r}"))
    elif (new < old) if stricter_up else (new > old):
        findings.append((LOOSENED, f"{path}: loosened {old!r} -> {new!r}"))


def check_acceptance(old: dict, new: dict, findings: list[Finding]) -> None:
    for key, value in old.items():
        if key == "status":
            continue
        if key not in new:
            findings.append((LOOSENED, f"acceptance.{key}: removed"))
        elif key in ("site_wide", "resource_budgets"):
            compare_numbers(f"acceptance.{key}", value, new[key], findings)
        elif key == "measurement":
            # A removed key, lost structure or a weakened number (min_samples
            # lowered) loosens; any other change to the block is a definition change.
            found: list[Finding] = []
            compare_numbers("acceptance.measurement", value, new[key], found)
            loosening = [finding for finding in found if finding[1].endswith(": removed")
                         or ": loosened " in finding[1] or ": changed from a mapping" in finding[1]]
            findings.extend(loosening)
            if value != new[key] and (not found or len(loosening) < len(found)):
                findings.append((CHANGED, "acceptance.measurement: definition changed"))
        elif value != new[key]:
            findings.append((CHANGED, f"acceptance.{key}: changed {value!r} -> {new[key]!r}"))


def check_routes(old: dict, new: dict, findings: list[Finding]) -> None:
    for key, value in old.items():
        if key != "routes" and new.get(key) != value:
            findings.append((CHANGED, f"route-budgets.{key}: changed"))
    current = {route.get("route"): route for route in new.get("routes") or []}
    for route in old.get("routes") or []:
        name = route.get("route")
        head = current.get(name)
        if head is None:
            findings.append((LOOSENED, f"route {name}: removed or renamed"))
            continue
        for metric, value in route.items():
            label = f"route {name} {metric}"
            if metric not in head:
                findings.append((LOOSENED, f"{label}: removed"))
            elif metric in ROUTE_METRICS:
                compare_numbers(label, value, head[metric], findings)
            elif metric == "ssr":
                if head[metric] != value and head[metric] is not True:
                    findings.append((LOOSENED, f"{label}: changed {value!r} -> {head[metric]!r}"))
            elif head[metric] != value:
                findings.append((CHANGED, f"{label}: changed {value!r} -> {head[metric]!r}"))


def findings_for(base: str, head: str) -> list[Finding]:
    findings: list[Finding] = []
    for path, check in ((ACCEPTANCE, check_acceptance), (ROUTES, check_routes)):
        old, new = at_commit(base, path), at_commit(head, path)
        if old is None:
            continue
        if new is None:
            findings.append((LOOSENED, f"{path}: deleted"))
            continue
        try:
            check(yaml.safe_load(old) or {}, yaml.safe_load(new) or {}, findings)
        except yaml.YAMLError as error:
            findings.append((LOOSENED, f"{path}: does not parse ({error})"))
    # --no-renames: a renamed or moved file is listed under its old path too, so
    # moving a protected file out of the protected set still counts. -z: paths
    # come unquoted, so a non-ASCII name still matches its pattern.
    changed = [path for path in git("diff", "--no-renames", "--name-only", "-z", base, head, "--").split("\0") if path]
    for path in sorted(set(changed)):
        if any(fnmatch.fnmatch(path, pattern) for pattern in PROTECTED_FILES):
            findings.append((HARNESS, f"{path}: protected harness file changed"))
    return findings


def new_entries(base: str, head: str) -> list[str]:
    """Headlines of dated entries added since base. Rewording an entry adds none."""
    old = [" ".join(entry.split()) for entry in ENTRY.findall(at_commit(base, DECISION_LOG) or "")]
    new = [" ".join(entry.split()) for entry in ENTRY.findall(at_commit(head, DECISION_LOG) or "")]
    if len(new) <= len(old):
        return []
    return [entry for entry in new if entry not in set(old)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="HEAD^1", help="commit to compare HEAD against (default HEAD^1)")
    args = parser.parse_args(argv)
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}").strip()
    head = git("rev-parse", "--verify", "HEAD^{commit}").strip()
    findings = findings_for(base, head)
    if not findings:
        print(f"VELOCITY definitions unchanged or tightened against {base[:12]}.")
        return 0
    print(f"VELOCITY definitions or harness changed against {base[:12]}:")
    for kind, text in findings:
        print(f"  - {kind}: {text}")
    if any(kind == LOOSENED for kind, _ in findings):
        print(f"::error file={ACCEPTANCE}::A loosened VELOCITY target needs the maintainer's approval: this check "
              "stays red, and only the maintainer merges past it. Agents do not arm auto-merge on it.")
        return 1
    entries = new_entries(base, head)
    if entries:
        print("Accepted: decision-log.md adds")
        for entry in entries:
            print(f"  {entry[:200]}")
        return 0
    print(f"::error file={DECISION_LOG}::Changed VELOCITY definitions or harness files need a new dated "
          f"entry in {DECISION_LOG}.")
    return 1


if __name__ == "__main__":
    sys.exit(main())

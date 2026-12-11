#!/usr/bin/env python3
"""Fail a change that loosens VELOCITY targets or edits the measurement harness
without a new decision-log entry.

Compares the working tree with a base commit (default: HEAD^1, which is the base
branch for a pull request merge commit and the previous entry for a merge queue
group commit). See scripts/perf/README.md.

Loosening (all current targets are "lower is better"):
- any target value raised in acceptance-criteria.yaml (site_wide, resource_budgets)
  or route-budgets.yaml (per-route TTFB/LCP/INP/CLS);
- a target, metric, route or whole file removed; a route renamed;
- min_samples lowered, or any other change to the measurement block;
- a route's ssr flag changed to anything except true, or its page_type changed.
The status subtree is ignored: lanes update it as work lands.

Any change to a harness file in PROTECTED_FILES also counts, so the guard, its
workflow and the measurement definitions cannot be loosened in the same change.

A change is accepted when docs/performance/velocity/decision-log.md gains a new
dated entry ("- **YYYY-MM-DD: ...") that is not in the base. Loosening a target
still needs the maintainer's approval (acceptance-criteria.yaml header); agents
do not arm auto-merge on such pull requests.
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
PROTECTED_FILES = (
    ".github/workflows/perf.yml",
    f"{VELOCITY}/benchmark-protocol.md",
    "scripts/perf/definitions_guard.py",
    "scripts/perf/budgets.mjs",
    "scripts/perf/budgets.config.json",
    "scripts/perf/external-assets.json",
    "scripts/perf/bench.mjs",
    "scripts/perf/bench.config.json",
    "scripts/perf/lib/*",
    "scripts/perf/fixtures/*",
)
# Keys where a higher value is stricter. Everything else is lower-is-better.
HIGHER_IS_STRICTER = {"min_samples"}
ROUTE_METRICS = ("TTFB", "LCP", "INP", "CLS")
ENTRY = re.compile(r"^- \*\*(\d{4}-\d{2}-\d{2}\b[\s\S]*?)\*\*", re.MULTILINE)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def at_base(base: str, path: str) -> str | None:
    result = subprocess.run(["git", "show", f"{base}:{path}"], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else None


def in_tree(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def compare_numbers(path: str, old, new, findings: list[str], stricter_up: bool = False) -> None:
    """Recursively flag raised (or, for stricter_up keys, lowered) numbers and removals."""
    if isinstance(old, dict):
        if not isinstance(new, dict):
            findings.append(f"{path}: changed from a mapping to {new!r}")
            return
        for key, value in old.items():
            child = f"{path}.{key}"
            if key not in new:
                findings.append(f"{child}: removed")
                continue
            compare_numbers(child, value, new[key], findings, stricter_up or key in HIGHER_IS_STRICTER)
        return
    if isinstance(old, bool) or not isinstance(old, (int, float)):
        if old != new:
            findings.append(f"{path}: changed {old!r} -> {new!r}")
        return
    if isinstance(new, bool) or not isinstance(new, (int, float)):
        findings.append(f"{path}: changed {old!r} -> {new!r}")
    elif (new < old) if stricter_up else (new > old):
        findings.append(f"{path}: loosened {old!r} -> {new!r}")


def check_acceptance(old: dict, new: dict, findings: list[str]) -> None:
    for key, value in old.items():
        if key == "status":
            continue
        if key not in new:
            findings.append(f"acceptance.{key}: removed")
        elif key in ("site_wide", "resource_budgets"):
            compare_numbers(f"acceptance.{key}", value, new[key], findings)
        elif key == "measurement":
            loosened: list[str] = []
            compare_numbers("acceptance.measurement", value, new[key], loosened)
            findings.extend(loosened)
            if value != new[key] and not loosened:
                findings.append("acceptance.measurement: definition changed")
        elif value != new[key]:
            findings.append(f"acceptance.{key}: changed {value!r} -> {new[key]!r}")


def check_routes(old: dict, new: dict, findings: list[str]) -> None:
    for key, value in old.items():
        if key != "routes" and new.get(key) != value:
            findings.append(f"route-budgets.{key}: changed")
    current = {route.get("route"): route for route in new.get("routes") or []}
    for route in old.get("routes") or []:
        name = route.get("route")
        head = current.get(name)
        if head is None:
            findings.append(f"route {name}: removed or renamed")
            continue
        for metric, value in route.items():
            label = f"route {name} {metric}"
            if metric not in head:
                findings.append(f"{label}: removed")
            elif metric in ROUTE_METRICS:
                compare_numbers(label, value, head[metric], findings)
            elif metric == "ssr":
                if head[metric] != value and head[metric] is not True:
                    findings.append(f"{label}: changed {value!r} -> {head[metric]!r}")
            elif head[metric] != value:
                findings.append(f"{label}: changed {value!r} -> {head[metric]!r}")


def findings_for(base: str) -> list[str]:
    findings: list[str] = []
    for path, check in ((ACCEPTANCE, check_acceptance), (ROUTES, check_routes)):
        old, new = at_base(base, path), in_tree(path)
        if old is None:
            continue
        if new is None:
            findings.append(f"{path}: deleted")
            continue
        try:
            check(yaml.safe_load(old) or {}, yaml.safe_load(new) or {}, findings)
        except yaml.YAMLError as error:
            findings.append(f"{path}: does not parse ({error})")
    changed = [line for line in git("diff", "--name-only", base, "--").splitlines() if line]
    changed += [line for line in git("ls-files", "--others", "--exclude-standard").splitlines() if line]
    for path in sorted(set(changed)):
        if any(fnmatch.fnmatch(path, pattern) for pattern in PROTECTED_FILES):
            findings.append(f"{path}: protected harness file changed")
    return findings


def new_entries(base: str) -> list[str]:
    """Headlines of dated entries added since base. Rewording an entry adds none."""
    old = [" ".join(entry.split()) for entry in ENTRY.findall(at_base(base, DECISION_LOG) or "")]
    new = [" ".join(entry.split()) for entry in ENTRY.findall(in_tree(DECISION_LOG) or "")]
    if len(new) <= len(old):
        return []
    return [entry for entry in new if entry not in set(old)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="HEAD^1", help="commit to compare against (default HEAD^1)")
    args = parser.parse_args(argv)
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}").strip()
    findings = findings_for(base)
    if not findings:
        print(f"VELOCITY definitions unchanged or tightened against {base[:12]}.")
        return 0
    entries = new_entries(base)
    print(f"VELOCITY definitions or harness changed against {base[:12]}:")
    for finding in findings:
        print(f"  - {finding}")
    if entries:
        print("Accepted: decision-log.md adds")
        for entry in entries:
            print(f"  {entry[:200]}")
        if any(not finding.endswith("protected harness file changed") for finding in findings):
            print("Loosening a target also needs the maintainer's approval; do not arm auto-merge on it.")
        return 0
    print(f"::error file={DECISION_LOG}::Loosened VELOCITY definitions or changed harness files need a new dated "
          f"entry in {DECISION_LOG} (and maintainer approval for loosened targets).")
    return 1


if __name__ == "__main__":
    sys.exit(main())

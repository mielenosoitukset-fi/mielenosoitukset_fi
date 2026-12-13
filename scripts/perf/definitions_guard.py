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
- a route's ssr flag changed to anything except true;
- routes_file changed, which would swap every route target at once. Route
  targets are compared in the file the base names.
The status subtree is ignored: lanes update it as work lands.

A loosened target always fails: only the maintainer can approve it
(acceptance-criteria.yaml header), by merging past this check herself. Agents
do not arm auto-merge on such pull requests.

A definition file in a form this guard and the harness could read differently
also always fails ("refused"). The guard reads YAML 1.1 (PyYAML) and the
harness YAML 1.2 (the `yaml` package): 0144 is 100 or 144, 1_00 and 5:00 are
numbers or strings, yes is a boolean or a string, << merges a mapping or is a
key. So a plain scalar that either version reads as a non-string must be a
plain decimal (100, 0.05), true, false or a null, and anchors, aliases, tags,
directives and duplicate keys are refused. scripts/perf/lib/definitions.mjs
refuses the same forms.

Other changes fail unless docs/performance/velocity/decision-log.md gains a new
dated entry ("- **YYYY-MM-DD: ...") that is not in the base; rewording or
replacing an entry adds none. They are:
- a definition change that loosens nothing (a route's page_type, a
  non-numeric change to the measurement block, other keys, an added key or
  route; a new target number inside a target mapping or route is stricter
  and passes);
- any change to a protected harness file (added, edited, deleted, renamed or
  its mode changed): everything under scripts/perf/ except its README.md, the
  benchmark protocol and the workflow, so the guard, its tests, the harness,
  its plug-ins and its dependencies cannot change unrecorded.

A symlink or submodule at, under or above scripts/perf/ or a definition file
always fails ("refused"): it would redirect what the harness or the guard
reads past every comparison here.
"""

from __future__ import annotations

import argparse
import posixpath
import re
import subprocess
import sys

import yaml

VELOCITY = "docs/performance/velocity"
ACCEPTANCE = f"{VELOCITY}/acceptance-criteria.yaml"
DEFAULT_ROUTES_FILE = "route-budgets.yaml"
ROUTES = f"{VELOCITY}/{DEFAULT_ROUTES_FILE}"
DECISION_LOG = f"{VELOCITY}/decision-log.md"
PROTOCOL = f"{VELOCITY}/benchmark-protocol.md"
WORKFLOW = ".github/workflows/perf.yml"
# Every file under the harness folder is protected, whatever its name or type
# (scripts, plug-ins in checks/, tests, configs, dependency files, .npmrc),
# except the README.
HARNESS_DIR = "scripts/perf"
FREE_FILES = {f"{HARNESS_DIR}/README.md"}
PROTECTED_FILES = {WORKFLOW, PROTOCOL}
LINK_MODES = {"120000": "a symlink", "160000": "a submodule"}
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


LOOSENED, REFUSED, CHANGED, HARNESS = "loosened", "refused", "changed", "harness"
ALWAYS_FAIL = (LOOSENED, REFUSED)
Finding = tuple[str, str]

# The only plain forms allowed for a scalar that YAML 1.1 or 1.2 reads as a
# non-string; both read each of them alike.
DECIMAL = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?")
AGREED = {"true", "false", "", "~", "null", "Null", "NULL"}
# Plain scalars YAML 1.2's core schema reads as a non-string (null, bool, int, float).
YAML12_NON_STRING = re.compile(r"""
    ~ | null | Null | NULL | true | True | TRUE | false | False | FALSE
  | [-+]?[0-9]+ | 0o[0-7]+ | 0x[0-9a-fA-F]+
  | [-+]?(?:\.[0-9]+ | [0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?
  | [-+]?\.(?:inf|Inf|INF) | \.(?:nan|NaN|NAN)
""", re.VERBOSE)
STRING_TAG = "tag:yaml.org,2002:str"


def yaml_form_findings(path: str, text: str) -> list[Finding]:
    """Refuse every form that PyYAML (YAML 1.1) and the harness's YAML 1.2 parser
    could read differently. A parse error is reported by the caller."""
    findings: list[Finding] = []
    resolver = yaml.SafeLoader("")
    try:
        for event in yaml.parse(text, Loader=yaml.SafeLoader):
            where = f"{path} line {event.start_mark.line + 1}"
            if isinstance(event, yaml.DocumentStartEvent) and (event.version or event.tags):
                findings.append((REFUSED, f"{where}: a %YAML or %TAG directive"))
            elif isinstance(event, yaml.AliasEvent):
                findings.append((REFUSED, f"{where}: an alias (*{event.anchor})"))
            elif isinstance(event, (yaml.ScalarEvent, yaml.CollectionStartEvent)):
                if event.anchor is not None:
                    findings.append((REFUSED, f"{where}: an anchor (&{event.anchor})"))
                if event.tag is not None:
                    findings.append((REFUSED, f"{where}: a tag ({event.tag})"))
                if isinstance(event, yaml.ScalarEvent) and event.style is None:
                    value = event.value
                    if value == "<<":
                        findings.append((REFUSED, f"{where}: a merge key (<<)"))
                    elif ((resolver.resolve(yaml.ScalarNode, value, (True, False)) != STRING_TAG
                           or YAML12_NON_STRING.fullmatch(value))
                          and not (DECIMAL.fullmatch(value) or value in AGREED)):
                        findings.append((REFUSED, f"{where}: {value!r} reads differently in YAML 1.1 and 1.2; "
                                         "write a plain decimal, true or false, or quote a string"))
        duplicate_keys(path, yaml.compose(text, Loader=yaml.SafeLoader), findings)
    except yaml.YAMLError:
        pass
    return findings


def duplicate_keys(path: str, node, findings: list[Finding]) -> None:
    """PyYAML keeps the last of two equal keys; the harness's parser refuses them."""
    if isinstance(node, yaml.MappingNode):
        seen = set()
        for key, value in node.value:
            name = (key.tag, key.value) if isinstance(key, yaml.ScalarNode) else id(key)
            if name in seen:
                findings.append((REFUSED, f"{path} line {key.start_mark.line + 1}: duplicate key {key.value!r}"))
            seen.add(name)
            duplicate_keys(path, value, findings)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            duplicate_keys(path, item, findings)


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
    # The harness loads every route target from routes_file. Pointing it at
    # another file swaps all of them at once, past the route comparison.
    old_routes = old.get("routes_file", DEFAULT_ROUTES_FILE)
    new_routes = new.get("routes_file", DEFAULT_ROUTES_FILE)
    if new_routes != old_routes:
        findings.append((LOOSENED, f"acceptance.routes_file: changed {old_routes!r} -> {new_routes!r}"))
    for key, value in old.items():
        if key in ("status", "routes_file"):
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
    for key in sorted(new.keys() - old.keys() - {"status", "routes_file"}, key=str):
        findings.append((CHANGED, f"acceptance.{key}: added"))


def check_routes(old: dict, new: dict, findings: list[Finding]) -> None:
    for key in sorted((old.keys() | new.keys()) - {"routes"}, key=str):
        if new.get(key) != old.get(key):
            findings.append((CHANGED, f"route-budgets.{key}: changed"))
    current = {route.get("route"): route for route in new.get("routes") or []}
    known = {route.get("route") for route in old.get("routes") or []}
    for name in sorted(current.keys() - known, key=str):
        findings.append((CHANGED, f"route {name}: added"))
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
        # A new metric is a new target (stricter); any other new key changes the definition.
        for key in sorted(head.keys() - route.keys() - set(ROUTE_METRICS), key=str):
            findings.append((CHANGED, f"route {name} {key}: added"))


def routes_path(acceptance: str | None) -> str:
    """The route targets file an acceptance-criteria.yaml text names."""
    try:
        data = yaml.safe_load(acceptance or "")
    except yaml.YAMLError:
        data = None
    name = data.get("routes_file", DEFAULT_ROUTES_FILE) if isinstance(data, dict) else DEFAULT_ROUTES_FILE
    return posixpath.normpath(f"{VELOCITY}/{name}") if isinstance(name, str) and name else ROUTES


def protected(path: str) -> bool:
    return path in PROTECTED_FILES or (
        (path == HARNESS_DIR or path.startswith(f"{HARNESS_DIR}/")) and path not in FREE_FILES)


def link_findings(head: str, roots: tuple[str, ...]) -> list[Finding]:
    """Refuse a symlink or submodule at, under or above any of roots in head."""
    findings: list[Finding] = []
    for record in git("ls-tree", "-r", "-z", head).split("\0"):
        if not record:
            continue
        meta, path = record.split("\t", 1)
        kind = LINK_MODES.get(meta.split(" ", 1)[0])
        if kind and any(path == root or path.startswith(f"{root}/") or root.startswith(f"{path}/") for root in roots):
            findings.append((REFUSED, f"{path}: {kind}"))
    return findings


def findings_for(base: str, head: str) -> list[Finding]:
    findings: list[Finding] = []
    # Route targets are compared in the file the base's acceptance criteria name
    # (a change to routes_file is itself loosened, so both sides use this one).
    routes = routes_path(at_commit(base, ACCEPTANCE))
    for path, check in ((ACCEPTANCE, check_acceptance), (routes, check_routes)):
        old, new = at_commit(base, path), at_commit(head, path)
        if old is None:
            continue
        if new is None:
            findings.append((LOOSENED, f"{path}: deleted"))
            continue
        findings.extend(yaml_form_findings(path, new))
        try:
            old_data, new_data = yaml.safe_load(old) or {}, yaml.safe_load(new) or {}
        except yaml.YAMLError as error:
            findings.append((LOOSENED, f"{path}: does not parse ({error})"))
            continue
        if not isinstance(new_data, dict):
            findings.append((LOOSENED, f"{path}: not a mapping"))
            continue
        try:
            check(old_data, new_data, findings)
        except (AttributeError, KeyError, TypeError) as error:
            findings.append((LOOSENED, f"{path}: unexpected structure ({error!r})"))
    # --no-renames: a renamed or moved file is listed under its old path too, so
    # moving a protected file out of the protected set still counts. -z: paths
    # come unquoted, so a non-ASCII name is still recognised as protected.
    changed = [path for path in git("diff", "--no-renames", "--name-only", "-z", base, head, "--").split("\0") if path]
    for path in sorted(set(changed)):
        if protected(path):
            findings.append((HARNESS, f"{path}: protected harness file changed"))
    findings.extend(link_findings(head, (HARNESS_DIR, ACCEPTANCE, routes, DECISION_LOG, PROTOCOL, WORKFLOW)))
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
    if any(kind == REFUSED for kind, _ in findings):
        print(f"::error file={ACCEPTANCE}::A VELOCITY definition is in a form the guard refuses (see above): "
              "rewrite it as a plain decimal, true or false, without anchors, aliases, tags or merge keys.")
    if any(kind == LOOSENED for kind, _ in findings):
        print(f"::error file={ACCEPTANCE}::A loosened VELOCITY target needs the maintainer's approval: this check "
              "stays red, and only the maintainer merges past it. Agents do not arm auto-merge on it.")
    if any(kind in ALWAYS_FAIL for kind, _ in findings):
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

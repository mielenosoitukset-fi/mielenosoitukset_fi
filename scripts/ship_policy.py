"""Claude Ship policy check: classify a pull request as routine or human-review.

Input is a JSON file (see ``build_input`` in the workflow) with the pull request
author, draft flag, labels and changed files. The policy file is read from the
base branch. This script only classifies; it never approves or merges.

Usage: python scripts/ship_policy.py policy.yml pr.json > comment.md
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

MARKER = "<!-- claude-ship-policy -->"


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a ``**`` glob into a regex (``**`` crosses slashes, ``*`` does not)."""
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def matches(path: str, patterns: list[str]) -> bool:
    return any(_glob_to_regex(p).match(path) for p in patterns)


def evaluate(policy: dict, pr: dict) -> dict:
    """Return ``{"verdict": "routine"|"human"|"skipped", "reasons": [...]}``."""
    if pr.get("draft"):
        return {"verdict": "skipped", "reasons": ["draft pull request"]}

    reasons: list[str] = []
    files = pr.get("files") or []
    if not files:
        return {"verdict": "human", "reasons": ["no changed files listed"]}

    author = pr.get("author", "")
    if author not in (policy.get("trusted_authors") or []):
        reasons.append(f"author `{author}` is not a trusted author")

    labels = {str(x).lower() for x in pr.get("labels", [])}
    for label in policy.get("human_labels") or []:
        if label.lower() in labels:
            reasons.append(f"label `{label}` requires a human")

    limits = policy.get("limits") or {}
    if len(files) > int(limits.get("max_files", 25)):
        reasons.append(f"{len(files)} files changed (limit {limits.get('max_files', 25)})")
    lines = sum(int(f.get("additions", 0)) + int(f.get("deletions", 0)) for f in files)
    if lines > int(limits.get("max_changed_lines", 400)):
        reasons.append(f"{lines} lines changed (limit {limits.get('max_changed_lines', 400)})")

    sensitive = [f["filename"] for f in files if matches(f["filename"], policy.get("sensitive_paths") or [])]
    if sensitive:
        reasons.append("sensitive paths: " + ", ".join(f"`{p}`" for p in sensitive[:8]))

    outside = [
        f["filename"]
        for f in files
        if f["filename"] not in sensitive and not matches(f["filename"], policy.get("routine_paths") or [])
    ]
    if outside:
        reasons.append("outside routine scope: " + ", ".join(f"`{p}`" for p in outside[:8]))

    return {"verdict": "human" if reasons else "routine", "reasons": reasons, "lines": lines, "files": len(files)}


def render(policy: dict, result: dict) -> str:
    mode = policy.get("mode", "observe")
    verdict = result["verdict"]
    head = {
        "routine": "**Claude Ship policy: routine.** A human sign-off is not required by policy.",
        "human": "**Claude Ship policy: human sign-off needed.**",
        "skipped": "**Claude Ship policy: skipped.**",
    }[verdict]
    lines = [MARKER, head, ""]
    for reason in result["reasons"]:
        lines.append(f"- {reason}")
    lines.append("")
    lines.append(
        f"Mode: `{mode}`. "
        + ("Observe-only: this verdict changes nothing; merging stays with the merge queue after visual UI review and security checks."
           if mode == "observe"
           else "Verdict is advisory; merging stays with the merge queue.")
    )
    lines.append("")
    lines.append("_Policy: `.github/claude-ship/policy.yml` on the base branch._")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    policy = yaml.safe_load(Path(argv[1]).read_text(encoding="utf-8")) or {}
    pr = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    sys.stdout.write(render(policy, evaluate(policy, pr)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

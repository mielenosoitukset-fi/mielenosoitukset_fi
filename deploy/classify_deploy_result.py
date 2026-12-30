#!/usr/bin/env python3
"""Classify the output of the ``deploy`` / ``deploy-routing`` SSH call.

Prints ``ok``, ``stale`` or ``failed`` and always exits 0 (the caller decides).
``stale`` means the host refused the release before any effect because
``origin/main`` had moved on: nothing to roll back, nothing wrong. It needs the
exact refusal line for this very SHA, so one failure cannot pass for another:

* current host: exit 1 and one of the two historical refusal lines;
* agreed contract (see docs/production-deployment.md): exit 3 and the line
  ``deploy_skipped=stale <sha>``. Its producers are deploy/production_ssh_entrypoint.sh
  and deploy/production_deploy.sh (draft PR #1660), which print exactly that line
  only immediately before a pre-effect stale refusal. Keep this branch and those
  two producers in step.

Everything else non-zero is ``failed`` and still triggers the rollback.
"""

import argparse
import re
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")


def classify(exit_code, output, sha):
    if exit_code == 0:
        return "ok"
    if not SHA.match(sha):
        return "failed"
    lines = {line.rstrip("\r") for line in output.splitlines()}
    if exit_code == 3 and f"deploy_skipped=stale {sha}" in lines:
        return "stale"
    prefix = f"production_deploy.sh: requested {sha}, but origin/main is "
    suffix = "; refusing a stale deployment"
    if exit_code == 1 and (
        f"Refusing a stale deployment: {sha} is not the current origin/main." in lines
        or any(
            line.startswith(prefix) and line.endswith(suffix)
            and SHA.match(line[len(prefix):-len(suffix)])
            for line in lines
        )
    ):
        return "stale"
    return "failed"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--exit-code", type=int, required=True)
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.log.read_text(errors="replace") if args.log.exists() else ""
    print(classify(args.exit_code, output, args.sha))


if __name__ == "__main__":
    main()

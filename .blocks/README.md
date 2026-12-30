# Blocks

Small helper scripts for coding agents, run with the `caveman-blocks` command
(written against version 0.1.0-rc.5,
a pre-release). Source: <https://github.com/caveman-ai/blocks>, tag
`v0.1.0-rc.5`; its release page publishes archives per platform and a
`checksums.txt`. Installing from them has not been tried from this repository. `json-peek` and `replace-in-file` started
from the tool's registry, version 0.1.0 (see `blocks.lock`), and have local
changes. To check the `verified` stamps in the script headers, run
`caveman-blocks verify --all --check` from the repository root.

Each block keeps itself inside the repository, also when run with `python3`
directly. The "no path confinement" line in the generated
`.agents/skills/*/SKILL.md` files is the tool's general text and does not hold
for these two blocks. The `json-peek` sample holds real values (cut to 60
characters each), so do not run it on secret files.

Tests: `tests/test_agent_blocks.py`.

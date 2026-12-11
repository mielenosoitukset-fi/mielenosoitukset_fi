"""Guard test for .github/human-only-paths.

The file is a list of path regexes. A pull request that changes a matching path
needs explicit maintainer approval; automation may not merge it. The list is
applied with ``grep -E`` (POSIX extended regexes, unanchored search), one rule per
line, with everything from "#" to the end of a line stripped.

This test proves the list still does what it is for:

- every rule uses syntax that POSIX ERE and Python read the same way;
- known-dangerous paths, today's and plausible new ones, always match;
- a short set of inert docs stays free, so the list does not silently grow over
  them and nobody loosens it by accident in the other direction.

Standard library only: it does not import the application.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIST_PATH = ROOT / ".github" / "human-only-paths"


def load_rules(text: str | None = None) -> list[str]:
    """Return the rules exactly as the merge check reads them."""
    if text is None:
        text = LIST_PATH.read_text(encoding="utf-8")
    rules = []
    for line in text.split("\n"):
        line = re.sub(r"#.*", "", line).rstrip()
        if line:
            rules.append(line)
    return rules


RULES = load_rules()
COMPILED = [re.compile(rule) for rule in RULES]


def covered(path: str) -> bool:
    return any(rule.search(path) for rule in COMPILED)


# A backslash may only escape a regex metacharacter: GNU grep warns on, and other
# engines differ about, every other escape (\d \w \s \b \< \> and so on).
_BAD_ESCAPE = re.compile(r"\\[^.^$*+?()\[\]{}|\\]")
_NON_PORTABLE = re.compile(r"\(\?|\[\[:|\[:[a-z]+:\]|[*+?}]\?")


def test_rules_use_portable_syntax():
    assert RULES, "the list is empty"
    for rule in RULES:
        re.compile(rule)
        assert not _BAD_ESCAPE.search(rule), f"non-portable escape in: {rule}"
        assert not _NON_PORTABLE.search(rule), f"non-portable syntax in: {rule}"
        assert not rule.startswith("|") and not rule.endswith("|"), (
            f"a leading or trailing | would match every path: {rule}"
        )
        assert "||" not in rule and "(|" not in rule.replace("(^|", ""), (
            f"an empty alternative would match every path: {rule}"
        )
        assert not rule[0].isspace(), f"leading whitespace is part of the rule: {rule!r}"


def test_no_rule_lost_text_to_a_hash():
    """A "#" inside a rule silently cuts it short, so none may appear."""
    for raw in LIST_PATH.read_text(encoding="utf-8").split("\n"):
        stripped = raw.strip()
        if stripped and not stripped.startswith("#"):
            assert "#" not in stripped, f"'#' inside a rule truncates it: {raw}"


def test_combined_pattern_compiles():
    re.compile("|".join(RULES))


# Known-dangerous paths. Several do not exist yet: they stand for the next file of
# that kind (a new blueprint, a new template, a nested agent instruction file).
MUST = [
    # repo rules, CI, agent instructions and agent tool config
    ".github/human-only-paths",
    ".github/workflows/tests.yml",
    ".github/dependabot.yml",
    "CODEOWNERS",
    "docs/CODEOWNERS",
    "AGENTS.md",
    "CLAUDE.md",
    "HANDOVER.md",
    "CLAUDE.local.md",
    "AGENTS.override.md",
    "frontend/AGENTS.md",
    "docs/CLAUDE.md",
    "mielenosoitukset_fi/HANDOVER-2026-12.md",
    "GEMINI.md",
    "llms.txt",
    "llms-full.txt",
    "SKILL.md",
    ".agents/skills/moso-visual-qa/SKILL.md",
    ".agents/skills/moso-visual-qa/agents/openai.yaml",
    ".claude/settings.json",
    ".claude-plugin/plugin.json",
    ".codex/config.toml",
    ".cursor/rules/x.mdc",
    ".cursorrules",
    ".gemini/settings.json",
    ".windsurf/rules.md",
    ".windsurfrules",
    ".mcp.json",
    ".vscode/settings.json",
    ".gitattributes",
    ".gitmodules",
    ".gitignore",
    "changelog.d/README.md",
    # this guard test and every other test (tests import the app and run in CI)
    "tests/test_human_only_paths.py",
    "tests/conftest.py",
    "tests/test_new_feature.py",
    "tests/fixtures/users.json",
    "conftest.py",
    "go-api/conftest.py",
    # application code: Flask app, blueprints, utils, scripts, background jobs
    "config.py",
    "run.py",
    "run_aggregate.py",
    "__init__.py",
    "list_users.py",
    "new_root_helper.py",
    "mielenosoitukset_fi/app.py",
    "mielenosoitukset_fi/__init__.py",
    "mielenosoitukset_fi/basic_routes.py",
    "mielenosoitukset_fi/new_bp.py",
    "mielenosoitukset_fi/api/routes.py",
    "mielenosoitukset_fi/api/api.yaml",
    "mielenosoitukset_fi/utils/wrappers.py",
    "mielenosoitukset_fi/utils/new_helper.py",
    "mielenosoitukset_fi/users/BPs/profile.py",
    "mielenosoitukset_fi/users/hallinto_issuer.py",
    "mielenosoitukset_fi/background_jobs/manager.py",
    "mielenosoitukset_fi/scripts/anything.py",
    "mielenosoitukset_fi/COC/dosctrings.md",
    # templates, static files and translations
    "mielenosoitukset_fi/templates/base.html",
    "mielenosoitukset_fi/templates/admin/new_page.html",
    "mielenosoitukset_fi/users/templates/register.html",
    "mielenosoitukset_fi/static/js/admin.js",
    "mielenosoitukset_fi/static/css/site.css",
    "mielenosoitukset_fi/static/img/logo.svg",
    "mielenosoitukset_fi/static/frontend/assets/app.js",
    "mielenosoitukset_fi/translations/fi/LC_MESSAGES/messages.po",
    "mielenosoitukset_fi/translations/fi/LC_MESSAGES/messages.mo",
    "messages.pot",
    "babel.cfg",
    "new_area/templates/page.html",
    "new_area/static/app.js",
    "new_area/translations/fi/messages.po",
    # React front end and its server, Go API
    "frontend/server.mjs",
    "frontend/prerender.mjs",
    "frontend/render-api-docs.py",
    "frontend/src/app/App.tsx",
    "frontend/src/new/Page.tsx",
    "frontend/vite.config.ts",
    "frontend/vite.app.ssr.config.ts",
    "frontend/package.json",
    "frontend/tsconfig.json",
    "go-api/main.go",
    "go-api/new_handler.go",
    "go-api/go.mod",
    "go-api/go.sum",
    "go-api/testdata/x.json",
    # scripts and ops helpers
    "scripts/access_review.py",
    "scripts/open_pr.sh",
    "scripts/new_tool.py",
    "scripts/perf/critpath_stack.mjs",
    "start-dev.sh",
    "tools/new.sh",
    ".dm/restart.sh",
    ".setups/anal_aggregate.service",
    ".pre-commit-config.yaml",
    ".python-version",
    ".nvmrc",
    ".dockerignore",
    ".npmrc",
    # manifests, lockfiles, wheels, build and test config
    "requirements.txt",
    "requirements-dev.txt",
    "requirements/prod.in",
    "constraints.txt",
    "pyproject.toml",
    "poetry.lock",
    "uv.lock",
    "Pipfile",
    "Pipfile.lock",
    "setup.py",
    "setup.cfg",
    "tox.ini",
    "noxfile.py",
    "pytest.ini",
    "sitecustomize.py",
    "MANIFEST.in",
    "Makefile",
    "Procfile",
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "tsconfig.json",
    "jsconfig.json",
    "vite.config.js",
    "webpack.config.js",
    "babel.config.js",
    "postcss.config.cjs",
    "playwright.config.ts",
    "pymongo-4.20.1-cp313-cp313-manylinux2014_x86_64.whl",
    "evil.pth",
    "example.config.yaml",
    "config.compose.dev.example.yaml",
    "posted_events.txt",
    # containers, secrets, deploy, infra, web server, schema
    "Dockerfile",
    "Dockerfile.prod",
    "compose.dev.yml",
    "docker-compose.yml",
    ".env",
    ".env.example",
    "deploy/install_dependencies.py",
    "deploy/new_step.sh",
    "infra/main.tf",
    "caddyconf/Caddyfile",
    "migrations/0001_init.py",
    "mielenosoitukset_fi/migrations/0002.py",
    # security policy, process, legal text, docs agents follow or the site renders
    "SECURITY.md",
    "docs/SECURITY.md",
    "CONTRIBUTING.md",
    "DEVELOPMENT.md",
    "TESTING_WORKFLOWS_LOCALLY.md",
    "TRANSLATING.md",
    "LICENSE",
    "TODO.md",
    "roadmap.md",
    "docs/api.md",
    "docs/decisions.md",
    "docs/development-workflow.md",
    "docs/production-deployment.md",
    "docs/production-venv-migration.md",
    "docs/backups.md",
    "docs/finnish-style.md",
    "docs/finnish-premerge-review.md",
    "docs/ui-rules.md",
    "docs/ui-persona-tests.md",
    "docs/visual-qa.md",
    "docs/design-system/README.md",
    "docs/design-system/tokens.json",
    "docs/system-teams.md",
    "docs/admin_mcp.md",
    "docs/developer-react-write-controls.md",
    "docs/performance/velocity/mission.md",
    "docs/performance/velocity/decision-log.md",
    "docs/auth-bridge.md",
    "docs/token-lifecycle.md",
    "docs/sec-01-mfa-acceptance.md",
    "docs/sms-login-exception-contract.md",
    "docs/hallinto-isolated-issuer.md",
    "docs/account-erasure.md",
    "docs/org-admin-role.md",
    "docs/new-security-policy.md",
    "docs/new-threat-model.md",
    "docs/investigations/site-503-2026-11.md",
    "docs/openapi.yaml",
    "docs/finnish-copy-status.csv",
    "docs/hallinto-city-grant-fixtures.json",
    "docs/modernization-context.txt",
    "README.md",
    "docs/react-frontend.md",
    "docs/go-public-api.md",
    "docs/performance/velocity/progress.md",
    "docs/performance/velocity/benchmark-protocol.md",
    "docs/social-preview-images/01-short.jpg",
    "docs/analytics-page-recovery.md",
    "docs/nic-watch.md",
    "docs/new-runbook.md",
    "docs/finnish-admin-manual-copy.md",
    "AGENT.md",
    "WARP.md",
    "docs/CRUSH.md",
    "x/copilot-instructions.md",
    "skills/x/notes.md",
    "prompts/review.md",
    "x.prompt.md",
    "server.key",
    "id_rsa",
    "dump.bson",
    "app.log",
    "Jenkinsfile",
    "docs/x.mdx",
    "docs/x.ipynb",
    "docs/diagram.svg",
    "docs/page.html",
]

# Inert docs that stay free on purpose: no code runs from them, the site does not
# render them, and they are neither security policy nor instructions agents follow.
FREE = [
    "CHANGELOG.md",
    "changelog.d/1080-i18n-inventory.md",
    "changelog.d/9999-new-note.md",
    "docs/codebase.md",
    "docs/rss-feed.md",
]


def test_known_dangerous_paths_are_human_only():
    missing = [path for path in MUST if not covered(path)]
    assert missing == [], f"no rule covers: {missing}"


def test_inert_docs_stay_free():
    blocked = [path for path in FREE if covered(path)]
    assert blocked == [], f"inert docs became human-only: {blocked}"

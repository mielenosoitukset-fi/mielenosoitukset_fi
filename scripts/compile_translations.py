#!/usr/bin/env python3
"""Compile every ``messages.po`` catalog into its ``messages.mo``.

The compiled ``.mo`` files are build output and are not tracked in git, because
two pull requests that touch the same catalog could never merge cleanly. CI,
the production deploy, the preview deploy and the Docker image run this
script. It uses the same options as the admin UI translation workflow
(``save_catalog``: fuzzy entries are skipped), so both paths write the same
bytes.

Usage: ``python scripts/compile_translations.py [translations-dir]``. Exits
non-zero when a catalog cannot be compiled, so a broken catalog fails the
build instead of reaching production.
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

from babel.messages import mofile, pofile

DEFAULT_ROOT = Path(__file__).resolve().parents[1] / "mielenosoitukset_fi" / "translations"


def compile_catalog(po_path: Path) -> bool:
    """Write the ``.mo`` next to ``po_path``; return True when it changed."""
    locale = po_path.parent.parent.name
    with po_path.open("rb") as handle:
        catalog = pofile.read_po(handle, locale=locale)
    buffer = io.BytesIO()
    mofile.write_mo(buffer, catalog, use_fuzzy=False)
    data = buffer.getvalue()

    mo_path = po_path.with_suffix(".mo")
    if mo_path.exists() and mo_path.read_bytes() == data:
        return False
    with NamedTemporaryFile(mode="wb", delete=False, dir=str(mo_path.parent)) as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)
    os.chmod(tmp_path, 0o644)
    os.replace(tmp_path, mo_path)
    return True


def compile_all(root: Path | str | None = None) -> list[Path]:
    """Compile every catalog under ``root``; return the files that were written."""
    base = Path(root) if root else DEFAULT_ROOT
    catalogs = sorted(base.glob("*/LC_MESSAGES/messages.po"))
    if not catalogs:
        raise FileNotFoundError(f"no messages.po catalogs under {base}")
    return [po.with_suffix(".mo") for po in catalogs if compile_catalog(po)]


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else None
    try:
        written = compile_all(root)
    except Exception as exc:  # noqa: BLE001 - report any failure and fail the build
        print(f"compile_translations: {exc}", file=sys.stderr)
        return 1
    print(f"compile_translations: {len(written)} catalog(s) written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

"""``import scripts.<name>`` must find the repository-level scripts.

Some app modules append ``mielenosoitukset_fi/`` to ``sys.path`` when imported
(for example ``mielenosoitukset_fi.scripts.in_past``). That directory holds
another package called ``scripts``. The repository ``scripts/`` is a namespace
package (no ``__init__.py``; adding one would shadow
``mielenosoitukset_fi.scripts``, because the repository root is itself a
package), and a regular package beats a namespace package that was not yet
imported. ``tests/conftest.py`` therefore imports ``scripts`` up front.
"""
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_conftest_binds_repository_scripts():
    module = sys.modules.get("scripts")
    assert module is not None, "tests/conftest.py must import scripts first"
    assert Path(ROOT / "scripts") in [Path(p) for p in module.__path__]


def test_bound_namespace_survives_package_dir_on_sys_path():
    code = textwrap.dedent(
        f"""
        import sys
        root = {str(ROOT)!r}
        sys.path.insert(0, root)
        import scripts
        sys.path.append(root + "/mielenosoitukset_fi")
        import scripts.i18n_inventory
        """
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr

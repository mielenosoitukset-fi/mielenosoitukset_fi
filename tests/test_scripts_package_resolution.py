"""``import scripts.<name>`` must find the repository-level scripts.

Some app modules append ``mielenosoitukset_fi/`` to ``sys.path`` when imported
(for example ``mielenosoitukset_fi.scripts.in_past``). That directory holds
another package called ``scripts``, which must never shadow the repository one.
"""
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_root_scripts_not_shadowed_by_package_scripts():
    code = textwrap.dedent(
        f"""
        import sys
        root = {str(ROOT)!r}
        sys.path.insert(0, root)
        sys.path.append(root + "/mielenosoitukset_fi")
        import scripts.i18n_inventory
        from pathlib import Path
        assert Path(scripts.__file__).resolve().parent == Path(root) / "scripts"
        """
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr

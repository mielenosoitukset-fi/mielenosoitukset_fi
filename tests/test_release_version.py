"""The version follows the release file, and falls back to VERSION without it.

Loads ``_functions.py`` by itself, so it needs no project packages:
``python3 tests/test_release_version.py``
"""
import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "mielenosoitukset_fi" / "utils" / "_functions.py"

COMMIT = "0123456789abcdef0123456789abcdef01234567"
GOOD = {"date": "2026-03-05", "commit": COMMIT}
RELEASE = "2026-03-05 0123456"
FALLBACK = "v9.8.7"


class ReleaseVersionTest(unittest.TestCase):
    def setUp(self):
        # A copy of the module in a temporary folder reads that folder's data/,
        # never the files of this checkout.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        shutil.copy(SOURCE, folder / "_functions.py")
        (folder / "data").mkdir()
        (folder / "data" / "VERSION").write_text("9.8.7\n", encoding="utf-8")
        self.release_file = folder / "data" / "release-id.json"
        spec = importlib.util.spec_from_file_location("release_functions", folder / "_functions.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def write(self, content):
        if isinstance(content, bytes):
            self.release_file.write_bytes(content)
        else:
            self.release_file.write_text(content, encoding="utf-8")

    def assert_release_file_is_read(self):
        """Control: without this, a fallback check would pass even if the file were ignored."""
        self.write(json.dumps(GOOD))
        self.assertEqual(self.module.load_version(), RELEASE)

    def assert_falls_back(self, *contents):
        self.assert_release_file_is_read()
        for content in contents:
            with self.subTest(content=content[:80]):
                self.write(content)
                self.assertEqual(self.module.load_version(), FALLBACK)

    def test_present(self):
        self.assert_release_file_is_read()

    def test_present_with_shortest_commit_and_leap_day(self):
        self.write(json.dumps({"date": "2028-02-29", "commit": "ABCDEF0"}))
        self.assertEqual(self.module.load_version(), "2028-02-29 ABCDEF0")

    def test_missing(self):
        self.assert_release_file_is_read()
        self.release_file.unlink()
        self.assertEqual(self.module.load_version(), FALLBACK)

    def test_unreadable_directory_in_its_place(self):
        self.assert_release_file_is_read()
        self.release_file.unlink()
        self.release_file.mkdir()
        self.assertEqual(self.module.load_version(), FALLBACK)

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "permissions do not apply")
    def test_unreadable_without_permission(self):
        self.assert_release_file_is_read()
        self.release_file.chmod(0)
        self.assertEqual(self.module.load_version(), FALLBACK)

    def test_not_json(self):
        self.assert_falls_back(
            "",
            "<script>alert(1)</script>",
            json.dumps(GOOD)[:-1],
            b"\xff\xfe\x00",
            "[" * 1024,
            json.dumps(GOOD) + " " * 2000 + "x",
        )

    def test_other_types_or_shape(self):
        self.assert_falls_back(
            "null",
            "true",
            "12",
            json.dumps(COMMIT),
            json.dumps([GOOD]),
            json.dumps({}),
            json.dumps({"date": GOOD["date"]}),
            json.dumps({"commit": COMMIT}),
            json.dumps({**GOOD, "note": "<b>extra</b>"}),
            json.dumps({**GOOD, "date": 20260305}),
            json.dumps({**GOOD, "date": None}),
            json.dumps({**GOOD, "commit": 1234567}),
            json.dumps({**GOOD, "commit": [COMMIT]}),
        )

    def test_impossible_or_misformatted_date(self):
        days = (
            "2026-02-29", "2026-02-30", "2026-13-01", "2026-00-10", "0000-01-01",
            "20260305", "2026-3-5", "2026-W10-4", "2026-03-05T12:00:00",
            "2026-03-05\n", " 2026-03-05", "\u0662\u0660\u0662\u0666-03-05",
            "<b>today</b>",
        )
        self.assert_falls_back(*(json.dumps({**GOOD, "date": day}) for day in days))

    def test_commit_not_hexadecimal_or_wrong_length(self):
        commits = (
            "", "012345", COMMIT + "0", "012345g", "0123456<script>",
            "0123456\n", " 0123456", "0x0123456", "main-branch",
        )
        self.assert_falls_back(*(json.dumps({**GOOD, "commit": commit}) for commit in commits))

    def test_git_ignores_the_release_file(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("mielenosoitukset_fi/utils/data/release-id.json", lines)


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for scripts/release_pr_check.py, each on a throwaway git repository."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import release_pr_check as rpc

LOG = "# Changelog\n\n## v1.2.3rc2 (2026-01-02)\n\n- a fix\n"
BASE = {
    "VERSION": "1.2.3rc1\n",
    "CHANGELOG.md": "# Changelog\n\n## v1.2.3rc1 (2026-01-01)\n\n- first\n",
    "pyproject.toml": 'version = "1.2.3rc1"\ndeps = ["x"]\n',
    "ui/package.json": '{"version": "1.2.3-rc.1"}\n',
    "code.py": "pass\n",
}
RELEASE = {
    "VERSION": "1.2.3rc2\n",
    "CHANGELOG.md": LOG,
    "pyproject.toml": 'version = "1.2.3rc2"\ndeps = ["x"]\n',
    "ui/package.json": '{"version": "1.2.3-rc.2"}\n',
}
GLOBS = ["pyproject.toml", "**/package.json"]


class ReleasePrCheck(unittest.TestCase):
    def run_check(self, head, source="VERSION", changelog=True, base=BASE):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                rpc.git("init", "-q")
                rpc.git("config", "user.email", "test@example.invalid")
                rpc.git("config", "user.name", "Test")
                for files, message in ((base, "base"), (head, "head")):
                    for name, text in files.items():
                        Path(name).parent.mkdir(exist_ok=True)
                        Path(name).write_text(text, encoding="utf-8")
                    rpc.git("add", "-A")
                    rpc.git("commit", "-q", "--allow-empty", "-m", message)
                    if message == "base":
                        rpc.git("tag", "v1.2.3rc1")
                return rpc.check("HEAD^", "HEAD", source, changelog, GLOBS)
            finally:
                os.chdir(here)

    def assertFails(self, head, fragment):
        only, errors = self.run_check(head)
        self.assertFalse(only)
        self.assertIn(fragment, "\n".join(errors))

    def test_release_passes(self):
        self.assertEqual(self.run_check(RELEASE), (True, []))

    def test_prerelease_after_a_final(self):
        base = BASE | {"VERSION": "1.2.3\n"}
        head = {"VERSION": "1.2.4rc1\n"}
        head["CHANGELOG.md"] = LOG.replace("1.2.3rc2", "1.2.4rc1")
        self.assertEqual(self.run_check(head, base=base), (True, []))

    def test_unchanged_floor_on_the_old_version(self):
        floor = 'version = "1.2.3rc1"\nfloor = "x>=1.2.3rc1"\n'
        base = BASE | {"pyproject.toml": floor}
        head = RELEASE | {"pyproject.toml": floor.replace('"1.2.3rc1"', '"1.2.3rc2"')}
        self.assertEqual(self.run_check(head, base=base), (True, []))

    def test_ordinary_pr_is_not_checked(self):
        head = {"code.py": "print()\n", "CHANGELOG.md": "junk\n"}
        self.assertEqual(self.run_check(head), (False, []))

    def test_extra_change_runs_everything(self):
        for extra in (
            {"code.py": "print()\n"},
            {"new.py": "pass\n"},
            {"pyproject.toml": 'version = "1.2.3rc2"\ndeps = ["x>=2"]\n'},
        ):
            self.assertEqual(self.run_check(RELEASE | extra), (False, []), extra)

    def test_bad_version(self):
        self.assertFails(RELEASE | {"VERSION": "1.2.3-rc2\n"}, "not a version")

    def test_version_not_newer(self):
        for version in ("1.2.3rc0", "1.2.3.dev5", "1.2.2"):
            self.assertFails(RELEASE | {"VERSION": version}, "not newer")

    def test_order(self):
        versions = ["0.9.9", "1.0.0.dev2", "1.0.0a1", "1.0.0b1", "1.0.0rc2"]
        versions += ["1.0.0rc10", "1.0.0"]
        self.assertEqual(sorted(versions, key=rpc.order), versions)

    def test_bad_changelog(self):
        for text in (
            BASE["CHANGELOG.md"],
            LOG.replace("2026-01-02", "2026-13-02"),
            "## Unreleased\n\n" + LOG,
            LOG.replace("- a fix", ""),
        ):
            self.assertFails(RELEASE | {"CHANGELOG.md": text}, "CHANGELOG.md")

    def test_release_file_left_behind_or_wrong(self):
        left = {k: v for k, v in RELEASE.items() if k != "ui/package.json"}
        self.assertFails(left, "ui/package.json names")
        wrong = {"pyproject.toml": 'version = "9.0.0"\ndeps = ["x"]\n'}
        self.assertFails(RELEASE | wrong, "pyproject.toml names")

    def test_json_version_source_without_changelog(self):
        base = {"package.json": '{"version": "1.2.3rc1", "a": 1}\n'}
        head = {"package.json": base["package.json"].replace("rc1", "rc2")}
        got = self.run_check(head, "package.json", False, base)
        self.assertEqual(got, (True, []))


if __name__ == "__main__":
    unittest.main()

# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise the shared check and rewrite without running the tag cutter."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/publishing_refs.py"
CANARY = "PyDevices/.github/.github/workflows/reusable-notify-firmware-canary.yml"
SIBLING = "PyDevices/.github/.github/workflows/reusable-builder.yml"


class PublishingRefsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.workflows = root / ".github/workflows"
        self.workflows.mkdir(parents=True)
        self.script = root / "scripts" / SCRIPT.name
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPT, self.script)
        self.caller = self.workflows / "reusable-caller.yml"
        self.caller.write_text(f"on: workflow_call\njobs:\n  build:\n    uses: '{SIBLING}@publishing-v38'\n")
        self.tools = self.workflows / "reusable-builder.yml"

    def write_tools(self, scalar):
        self.tools.write_text(
            '"on":\n'
            '  workflow_call:\n'
            '    inputs:\n'
            '      "publishing-tools-ref":\n'
            f'        default: {scalar}\n'
            '        type: string\n'
        )

    def run_refs(self, *args):
        return subprocess.run(
            [sys.executable, str(self.script), *args],
            text=True, capture_output=True, timeout=5, check=False,
        )

    def test_mismatched_quoted_default_fails(self):
        self.write_tools('"refs/tags/publishing-v37" # tools version')
        result = self.run_refs()
        self.assertEqual(result.returncode, 1)
        self.assertIn("publishing-v37, publishing-v38", result.stderr)

    def test_bare_and_branch_refs_fail(self):
        for scalar in ('"publishing-v38"', "publishing-v38 # tools", "refs/heads/publishing-v38"):
            with self.subTest(scalar=scalar):
                self.write_tools(scalar)
                result = self.run_refs()
                self.assertEqual(result.returncode, 1)
                self.assertIn("Invalid publishing ref", result.stderr)

    def test_rewrite_preserves_comments_and_quotes(self):
        self.write_tools('"refs/tags/publishing-v37" # tools version')
        expected = self.tools.read_text().replace("v37", "v39")
        result = self.run_refs("--rewrite", "publishing-v39")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tools.read_text(), expected)
        self.assertIn(f"'{SIBLING}@publishing-v39'", self.caller.read_text())
        check = self.run_refs()
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("every publishing ref is publishing-v39", check.stdout)

    def test_canary_ref_requires_a_workflow_and_rewrites_with_siblings(self):
        self.write_tools("refs/tags/publishing-v38")
        with self.caller.open("a") as caller:
            caller.write(f"  notify:\n    uses: {CANARY}@publishing-v38\n")
        result = self.run_refs()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing sibling workflow 'reusable-notify-firmware-canary.yml'", result.stderr)

        (self.workflows / CANARY.rsplit("/", 1)[1]).write_text("on: workflow_call\n")
        result = self.run_refs("--rewrite", "publishing-v39")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{CANARY}@publishing-v39", self.caller.read_text())
        check = self.run_refs()
        self.assertEqual(check.returncode, 0, check.stderr)

    def test_rewrite_qualifies_legacy_default(self):
        self.write_tools("'publishing-v38'")
        result = self.run_refs("--rewrite", "publishing-v39")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("default: 'refs/tags/publishing-v39'", self.tools.read_text())

    def test_invalid_ref_leaves_workflows_intact(self):
        self.write_tools("refs/heads/publishing-v38")
        files = {path: path.read_bytes() for path in (self.tools, self.caller)}
        result = self.run_refs("--rewrite", "publishing-v39")
        self.assertEqual(result.returncode, 1)
        self.assertEqual({path: path.read_bytes() for path in files}, files)

    def test_rejects_local_paths_even_when_quoted(self):
        self.caller.write_text('jobs: {build: {uses: "./.github/workflows/reusable-builder.yml"}}\n')
        result = self.run_refs()
        self.assertEqual(result.returncode, 1)
        self.assertIn("local workflow path", result.stderr)

# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Run the shared release resolver and check which source reaches each builder."""

import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
COORDINATOR = WORKFLOWS / "reusable-publish-release-packages.yml"
BUILDERS = {
    "build-pure-python": ("reusable-build-pure-python-distribution.yml", 1),
    "build-native-and-wasm": ("reusable-build-native-and-wasm-wheels.yml", 3),
    "build-omnipython-multi": ("reusable-build-omnipython-distributions.yml", 1),
}


def resolve_release(tag: str) -> tuple[subprocess.CompletedProcess, dict[str, str]]:
    """Run the workflow's Bash step with the selected GitHub release tag."""
    text = COORDINATOR.read_text(encoding="utf-8")
    step = text.split("      - name: Resolve and validate the release tag\n", 1)[1]
    block = step.split("        run: |\n", 1)[1].split("\n\n  ", 1)[0]
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "github-output"
        output.touch()
        result = subprocess.run(
            ["bash", "-e", "-o", "pipefail", "-c", textwrap.dedent(block)],
            env={"PATH": "/usr/bin:/bin", "RELEASE_TAG": tag, "GITHUB_OUTPUT": str(output)},
            timeout=5,
            capture_output=True,
            text=True,
            check=False,
        )
        outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
    return result, outputs


def git(root: Path, *args: str) -> str:
    """Run a Git command only in the test repository."""
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, check=True, timeout=5
    ).stdout.strip()


class ReleaseSourceTests(unittest.TestCase):
    def test_qualified_tag_checks_out_release_when_a_branch_has_the_same_name(self):
        tag = "v1.2.3"
        result, outputs = resolve_release(tag)
        self.assertEqual(result.returncode, 0, result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            root.mkdir()
            git(root, "init", "-q", "-b", "main")
            git(root, "config", "user.name", "Test")
            git(root, "config", "user.email", "test@example.invalid")
            git(root, "commit", "--allow-empty", "-m", "Release source")
            release_commit = git(root, "rev-parse", "HEAD")
            git(root, "tag", "-a", tag, "-m", "Release tag")
            git(root, "commit", "--allow-empty", "-m", "Other source")
            git(root, "branch", tag)
            self.assertNotEqual(git(root, "rev-parse", f"refs/heads/{tag}"), release_commit)
            checkout = Path(tmp) / "checkout"
            checkout.mkdir()
            git(checkout, "init", "-q")
            ref = outputs["checkout-ref"]
            git(checkout, "fetch", "--no-tags", "--depth=1", root.as_uri(), f"+{ref}:{ref}")
            git(checkout, "checkout", "--detach", ref)
            self.assertEqual(git(checkout, "rev-parse", "HEAD"), release_commit)

            git(root, "tag", "-d", tag)
            with self.assertRaises(subprocess.CalledProcessError) as missing:
                git(checkout, "fetch", "--no-tags", "--depth=1", root.as_uri(), f"+{ref}:{ref}")
            self.assertIn(f"couldn't find remote ref {ref}", missing.exception.stderr)
        self.assertEqual(outputs["release-ref"], tag)
        self.assertEqual(outputs["version"], "1.2.3")
        self.assertEqual(outputs["prerelease"], "false")

    def test_prereleases_keep_their_exact_tag_and_version(self):
        for suffix in ("a1", "b2", "rc3", ".dev4"):
            with self.subTest(suffix=suffix):
                result, outputs = resolve_release(f"v1.2.3{suffix}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(outputs["checkout-ref"], f"refs/tags/v1.2.3{suffix}")
                self.assertEqual(outputs["release-ref"], f"v1.2.3{suffix}")
                self.assertEqual(outputs["version"], f"1.2.3{suffix}")
                self.assertEqual(outputs["prerelease"], "true")

    def test_invalid_release_refs_never_reach_the_builders(self):
        for ref in ("", "main", "V1.2.3", "refs/tags/v1.2.3", "v1.2"):
            with self.subTest(ref=ref):
                result, outputs = resolve_release(ref)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Release ref must be", result.stderr)
                self.assertEqual(outputs, {})

    def test_builders_receive_checkout_ref_and_publication_receives_bare_tag(self):
        text = COORDINATOR.read_text(encoding="utf-8")
        self.assertIn("RELEASE_TAG: ${{ github.event.release.tag_name || inputs.release-ref }}", text)
        self.assertIn("checkout-ref: ${{ steps.release.outputs.checkout-ref }}", text)
        for job, (workflow, checkouts) in BUILDERS.items():
            with self.subTest(job=job):
                job_body = text.split(f"\n  {job}:\n", 1)[1].split("\n\n  ", 1)[0]
                self.assertIn(f"/{workflow}@", job_body)
                self.assertIn("release-ref: ${{ needs.prepare-release.outputs.checkout-ref }}", job_body)
                # Direct callers can still choose their own branch or commit.
                builder_text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
                self.assertEqual(builder_text.count("ref: ${{ inputs.release-ref }}"), checkouts)
        self.assertIn('gh release upload "${{ needs.prepare-release.outputs.release-ref }}"', text)
        library_request = text.split("\n  request-mip-publication:\n", 1)[1]
        self.assertIn("release-ref: ${{ needs.prepare-release.outputs.release-ref }}", library_request)

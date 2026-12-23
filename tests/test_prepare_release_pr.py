# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Tests for .github/workflows/reusable-prepare-release-pr.yml.

The changelog logic lives inline in the workflow, because the reusable
workflow runs against the *caller's* checkout and has no copy of this
repository's scripts/. So these tests lift the exact heredoc out of the YAML
and run it, rather than a transcription of it that could drift.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PREPARE_WORKFLOW = REPO / ".github/workflows/reusable-prepare-release-pr.yml"

VERSION = "0.5.2"
DATE = "2026-09-22"
HEADING = f"## v{VERSION} ({DATE})"


def changelog_python() -> str:
    """The `python3 - <<'PY'` block from the Write VERSION and CHANGELOG step."""
    text = PREPARE_WORKFLOW.read_text(encoding="utf-8")
    start = text.index("- name: Write VERSION and CHANGELOG")
    block = text[start:]
    begin = block.index("python3 - <<'PY'\n") + len("python3 - <<'PY'\n")
    end = block.index("\n          PY\n", begin)
    return textwrap.dedent(block[begin:end])


def run_changelog_step(
    existing: str | None,
    *,
    bullets: str = "- Second commit\n- First commit\n",
) -> str:
    """Run the workflow's Python over a fixture changelog, return the result."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        script = root / "write_changelog.py"
        script.write_text(changelog_python(), encoding="utf-8")

        changelog = root / "CHANGELOG.md"
        if existing is not None:
            changelog.write_text(existing, encoding="utf-8")

        bullets_file = root / "bullets.md"
        bullets_file.write_text(bullets, encoding="utf-8")

        env = os.environ.copy()
        env.update(
            {
                "V": VERSION,
                "RELEASE_DATE": DATE,
                "CHANGELOG": str(changelog),
                "BULLETS": str(bullets_file),
            }
        )
        subprocess.run(
            [sys.executable, str(script)],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        return changelog.read_text(encoding="utf-8")


class WriteChangelogTests(unittest.TestCase):
    def test_no_changelog_yet_writes_one_section(self):
        self.assertEqual(
            run_changelog_step(None),
            f"{HEADING}\n\n- Second commit\n- First commit\n",
        )

    def test_unreleased_heading_becomes_the_version(self):
        """The bug in .github#40: the block must not be left stranded."""
        result = run_changelog_step(
            "## Unreleased\n"
            "\n"
            "- A note written between releases\n"
            "\n"
            "## v0.5.1 (2026-09-21)\n"
            "\n"
            "- Something released\n"
        )
        self.assertEqual(
            result,
            f"{HEADING}\n"
            "\n"
            "- A note written between releases\n"
            "\n"
            "- Second commit\n"
            "- First commit\n"
            "\n"
            "## v0.5.1 (2026-09-21)\n"
            "\n"
            "- Something released\n",
        )
        self.assertNotIn("## Unreleased", result)
        # The released history still starts below this release, not above it.
        self.assertLess(result.index(HEADING), result.index("## v0.5.1"))

    def test_unreleased_under_a_title_and_preamble(self):
        """audiocomponents' shape: a `# Changelog` title and prose first."""
        result = run_changelog_step(
            "# Changelog\n"
            "\n"
            "All notable changes are recorded here.\n"
            "\n"
            "## Unreleased\n"
            "\n"
            "### Added\n"
            "\n"
            "- A hand-written note\n"
            "\n"
            "## v0.1.1 (2026-08-01)\n"
        )
        self.assertEqual(
            result,
            "# Changelog\n"
            "\n"
            "All notable changes are recorded here.\n"
            "\n"
            f"{HEADING}\n"
            "\n"
            "### Added\n"
            "\n"
            "- A hand-written note\n"
            "\n"
            "- Second commit\n"
            "- First commit\n"
            "\n"
            "## v0.1.1 (2026-08-01)\n",
        )

    def test_no_unreleased_block_keeps_the_old_behaviour(self):
        result = run_changelog_step(
            "## v0.5.1 (2026-09-21)\n\n- Something released\n"
        )
        self.assertEqual(
            result,
            f"{HEADING}\n"
            "\n"
            "- Second commit\n"
            "- First commit\n"
            "\n"
            "## v0.5.1 (2026-09-21)\n"
            "\n"
            "- Something released\n",
        )

    def test_a_title_keeps_the_release_below_it(self):
        """Without an Unreleased block the section still goes under the title."""
        result = run_changelog_step("# Changelog\n\n## v0.1.0 (2026-01-01)\n")
        self.assertEqual(
            result,
            "# Changelog\n"
            "\n"
            f"{HEADING}\n"
            "\n"
            "- Second commit\n"
            "- First commit\n"
            "\n"
            "## v0.1.0 (2026-01-01)\n",
        )

    def test_empty_unreleased_block_takes_only_the_log(self):
        result = run_changelog_step("## Unreleased\n\n## v0.1.0 (2026-01-01)\n")
        self.assertEqual(
            result,
            f"{HEADING}\n"
            "\n"
            "- Second commit\n"
            "- First commit\n"
            "\n"
            "## v0.1.0 (2026-01-01)\n",
        )

    def test_no_commits_since_the_tag_keeps_the_written_notes(self):
        result = run_changelog_step(
            "## Unreleased\n\n- A note\n\n## v0.1.0 (2026-01-01)\n",
            bullets="",
        )
        self.assertEqual(
            result,
            f"{HEADING}\n"
            "\n"
            "- A note\n"
            "\n"
            "## v0.1.0 (2026-01-01)\n",
        )

    def test_an_unreleased_heading_below_a_release_is_left_alone(self):
        """Only the *first* level-2 heading is the block being released."""
        result = run_changelog_step(
            "## v0.5.1 (2026-09-21)\n\n- Released\n\n## Unreleased\n\n- Orphan\n"
        )
        self.assertTrue(result.startswith(f"{HEADING}\n"))
        self.assertIn("## Unreleased", result)


if __name__ == "__main__":
    unittest.main()


def workflow_step(name):
    text = PREPARE_WORKFLOW.read_text(encoding="utf-8")
    block = text[text.index(f"- name: {name}"):]
    begin = block.index("run: |\n") + len("run: |\n")
    end = block.find("\n\n      - name:", begin)
    return textwrap.dedent(block[begin:end if end != -1 else None])


class PrepareHooksTests(unittest.TestCase):
    def run_steps(self, write="true", changelog="true", command=""):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def git(*args):
                return subprocess.run(["git", "-C", str(root), *args], check=True,
                                      capture_output=True, text=True).stdout
            git("init", "-q", "-b", "main")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            (root / "tracked.txt").write_text("old\n", encoding="utf-8")
            git("add", "tracked.txt")
            git("commit", "-qm", "first")
            env = os.environ.copy()
            env.update({"V": VERSION, "CHANGELOG": "CHANGELOG.md",
                        "BULLETS": str(root / "bullets"),
                        "WRITE_VERSION_FILE": write, "UPDATE_CHANGELOG": changelog,
                        "PREPARE_COMMAND": command})
            prep = subprocess.run(["bash", "-e", "-c", workflow_step("Write VERSION and CHANGELOG")],
                                  cwd=root, env=env, capture_output=True, text=True, check=False)
            if prep.returncode:
                return prep, {}, ""
            # Stop before commit and network calls; exercise the real staging code.
            shell = workflow_step("Open the release PR").split('git commit -m')[0]
            stage = subprocess.run(["bash", "-e", "-c", shell], cwd=root, env=env,
                                   capture_output=True, text=True, check=False)
            files = {p.name: p.read_text(encoding="utf-8") for p in root.iterdir() if p.is_file()}
            return stage, files, git("diff", "--cached", "--name-only")

    def test_input_defaults_and_default_pr_body_are_preserved(self):
        text = PREPARE_WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('write-version-file:\n        description:', text)
        self.assertIn('update-changelog:\n        description:', text)
        self.assertIn('prepare-command:\n        description:', text)
        self.assertIn("Merging tags the version in VERSION and publishes it.", text)
        self.assertIn('Merging tags v%s and publishes it.', text)

    def test_defaults_write_and_stage_both_files(self):
        result, files, staged = self.run_steps()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(files["VERSION"], VERSION + "\n")
        self.assertIn("## v" + VERSION, files["CHANGELOG.md"])
        self.assertEqual(staged.splitlines(), ["CHANGELOG.md", "VERSION"])

    def test_command_runs_after_default_files_and_stages_tracked_changes(self):
        result, files, staged = self.run_steps(command='test -f VERSION && test -f CHANGELOG.md && printf "%s\\n" "$RELEASE_VERSION" > tracked.txt')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(files["tracked.txt"], VERSION + "\n")
        self.assertEqual(staged.splitlines(), ["CHANGELOG.md", "VERSION", "tracked.txt"])

    def test_command_alone_stages_tracked_changes(self):
        result, files, staged = self.run_steps("false", "false", 'printf "%s\\n" "$RELEASE_VERSION" > tracked.txt')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("VERSION", files)
        self.assertNotIn("CHANGELOG.md", files)
        self.assertEqual(files["tracked.txt"], VERSION + "\n")
        self.assertEqual(staged.splitlines(), ["tracked.txt"])

    def test_empty_diff_is_refused(self):
        result, _, _ = self.run_steps("false", "false", ":")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nothing", (result.stdout + result.stderr).lower())


class PreviousTagTests(unittest.TestCase):
    """The changelog range starts at the repo's own last vX.Y.Z tag."""

    def bullets(self, *, tags_after_release):
        step = workflow_step("Write VERSION and CHANGELOG")
        lines = step.splitlines()
        first = next(i for i, ln in enumerate(lines) if "LAST_TAG=" in ln)
        last = next(i for i, ln in enumerate(lines) if '> "$BULLETS"' in ln)
        # Exactly the workflow's own lines, from the tag lookup to the git log.
        lookup = "\n".join(lines[first : last + 1])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def git(*args):
                return subprocess.run(
                    ["git", "-C", str(root), *args],
                    check=True, capture_output=True, text=True,
                ).stdout

            git("init", "-q", "-b", "main")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")

            def commit(subject):
                git("commit", "-q", "--allow-empty", "-m", subject)

            commit("before the first release")
            commit("in v1.0.0")
            git("tag", "v1.0.0")
            commit("after v1.0.0, one")
            for tag in tags_after_release:
                commit(f"carrying {tag}")
                git("tag", tag)
            commit("after the package tag")
            bullets = root / "bullets"
            subprocess.run(
                ["bash", "-e", "-c", lookup],
                cwd=root, env={**os.environ, "BULLETS": str(bullets)},
                check=True, capture_output=True, text=True,
            )
            return bullets.read_text(encoding="utf-8").splitlines()

    def test_package_tag_is_not_the_previous_release(self):
        self.assertEqual(
            self.bullets(tags_after_release=["pkg-v0.1.0"]),
            [
                "- after the package tag",
                "- carrying pkg-v0.1.0",
                "- after v1.0.0, one",
            ],
        )

    def test_several_package_tags_are_all_skipped(self):
        got = self.bullets(tags_after_release=["pdwidgets-v0.0.27rc2", "iconkit-v1.2.3"])
        self.assertEqual(got[-1], "- after v1.0.0, one")
        self.assertEqual(len(got), 4)

    def test_own_version_tag_is_still_the_previous_release(self):
        self.assertEqual(
            self.bullets(tags_after_release=["v1.1.0"]),
            ["- after the package tag"],
        )

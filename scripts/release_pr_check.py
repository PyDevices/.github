#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Check a release pull request, and say whether it changes only the release.

A pull request that doesn't change the version is an ordinary one: the answer
is `release-only=false` and nothing is checked. One that does will be tagged
when it merges, so the version and the changelog must be right, whatever else
it changes. It is release-only when every changed file is the version source,
CHANGELOG.md or a release file, and each release file differs from the base
only on lines where the old version became the new one.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys

# The grammar reusable-prepare-release-pr.yml and the tag workflow accept.
GRAMMAR = re.compile(r"([0-9]+)\.([0-9]+)\.([0-9]+)(?:(a|b|rc|\.dev)([0-9]+))?")
STAGES = {".dev": 0, "a": 1, "b": 2, "rc": 3, None: 4}


def order(version: str) -> tuple[int, ...]:
    """A PEP 440 sort key for a version of the release grammar."""
    x, y, z, stage, n = GRAMMAR.fullmatch(version).groups()
    return int(x), int(y), int(z), STAGES[stage], int(n or 0)


def semver(version: str) -> str:
    """The spelling npm files use: 1.0.0rc2 is 1.0.0-rc.2."""
    return re.sub(r"(?<=\d)\.?(a|b|rc|dev)(?=\d)", r"-\1.", version)


def token(version: str) -> re.Pattern:
    return re.compile(rf"(?<![\w.+-]){re.escape(version)}(?![\w.+-])")


def swapped(line: str, spellings: list[tuple[str, str]]) -> str:
    for old, new in spellings:
        line = token(old).sub(new, line)
    return line


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, encoding="utf-8"
    ).stdout


def show(ref: str, path: str) -> str | None:
    """The file's text at ref, or None when it isn't there."""
    if not git("ls-tree", "--name-only", ref, "--", path):
        return None
    return git("show", f"{ref}:{path}")


def read_version(ref: str, source: str) -> str | None:
    text = show(ref, source)
    if text is None:
        return None
    if source.endswith(".json"):
        return json.loads(text)["version"]
    return "".join(text.split())


def matches(path: str, globs: list[str]) -> bool:
    return any(
        fnmatch.fnmatchcase(path, g) or fnmatch.fnmatchcase(path, g.removeprefix("**/"))
        for g in globs
    )


def changelog_errors(text: str | None, version: str) -> list[str]:
    lines = (text or "").splitlines()
    heads = [i for i, line in enumerate(lines) if line.startswith("## ")]
    want = f"## v{version} (YYYY-MM-DD)"
    if not heads:
        return [f"CHANGELOG.md has no '{want}' section"]
    found = lines[heads[0]].rstrip()
    date = re.fullmatch(rf"## v{re.escape(version)} \((\d{{4}}-\d\d-\d\d)\)", found)
    try:
        datetime.date.fromisoformat(date[1])
    except (TypeError, ValueError):
        return [f"CHANGELOG.md's first section is '{found}', not '{want}'"]
    end = heads[1] if len(heads) > 1 else len(lines)
    if not "".join(lines[heads[0] + 1 : end]).strip():
        return [f"CHANGELOG.md's section for v{version} is empty"]
    return []


def check(
    base: str, head: str, source: str, changelog: bool, globs: list[str]
) -> tuple[bool, list[str]]:
    """(release-only, errors) for the pull request base...head."""
    base = git("merge-base", base, head).strip()
    old = read_version(base, source)
    new = read_version(head, source)
    if old == new:
        return False, []
    if new is None or not GRAMMAR.fullmatch(new):
        return False, [f"{source} is '{new}', not a version X.Y.Z[{{a|b|rc}}N|.devN]"]

    errors = []
    tags = [t[1:] for t in git("tag", "--list", "v[0-9]*").split()]
    newest = max((t for t in tags if GRAMMAR.fullmatch(t)), key=order, default=None)
    if newest and order(new) <= order(newest):
        errors.append(f"{new} is not newer than the latest tag, v{newest}")
    if changelog:
        errors += changelog_errors(show(head, "CHANGELOG.md"), new)

    diff = git("diff", "--name-status", "--no-renames", "-z", base, head).split("\0")
    changed = dict(zip(diff[1::2], diff[0::2]))
    globs = [source, *globs]
    release_only = True
    for path in git("ls-tree", "-r", "--name-only", "-z", base).split("\0"):
        if not path or not matches(path, globs) or old is None:
            continue
        before, after = show(base, path), show(head, path)
        if after is None:
            continue
        # A final version has one spelling in both, so these aren't a dict.
        spellings = [(old, new), (semver(old), semver(new))]
        named = any(token(o).search(before) for o, _ in spellings)
        # Catches a release file left behind as well as one given another version.
        if named and not any(token(n).search(after) for _, n in spellings):
            errors.append(f"{path} names {old} on the base but not {new} here")
        # Line by line: a line may keep the old version, such as a floor.
        old_lines, new_lines = before.split("\n"), after.split("\n")
        if len(old_lines) != len(new_lines) or any(
            a not in (b, swapped(b, spellings)) for b, a in zip(old_lines, new_lines)
        ):
            release_only = False
    for path, status in changed.items():
        if changelog and path == "CHANGELOG.md":
            continue
        if status != "M" or not matches(path, globs):
            release_only = False
    return release_only and not errors, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--version-source", default="VERSION")
    parser.add_argument("--changelog", choices=["true", "false"], default="true")
    args = parser.parse_args()
    release_only, errors = check(
        args.base,
        args.head,
        args.version_source,
        args.changelog == "true",
        os.environ.get("RELEASE_FILES", "").split(),
    )
    for error in errors:
        print(f"::error::{error}")
    answer = f"release-only={str(release_only).lower()}"
    print(answer)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(answer + "\n")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

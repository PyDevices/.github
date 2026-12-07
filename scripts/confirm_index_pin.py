#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Wait until the library index records a release it was asked to publish.

A release asks PyDevices/lib to publish it with a ``publish-package-release``
dispatch. GitHub accepts the dispatch whether or not a run ever starts, so a
release could pass while the index went on serving the previous one. lib's
``record`` job writes each request into ``pins.json`` on main within seconds of
its run starting, so this polls that file and fails if the pin hasn't landed
before the timeout.

A profile is confirmed when its entry names the requested repository and ref,
or when a later request from the same repository has already moved it past
that ref: the pin is a later commit whose history holds the requested one. For
the ``boards`` profile that includes an ``omnipython`` release that cleared the
board pin after the requested commit merged.

Run it after the dispatch::

    python3 scripts/confirm_index_pin.py --repository PyDevices/apps \\
        --ref v0.2.1 --profiles applibs --timeout 300

It reads lib with ``GH_TOKEN`` and compares refs of the source repository with
``SOURCE_TOKEN``, falling back to ``GH_TOKEN``. Both repositories are usually
public, so it also works without either, within the anonymous rate limit.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

LIB = "PyDevices/lib"
API = "https://api.github.com"
BOARDS = "boards"
WORKFLOW = f"https://github.com/{LIB}/actions/workflows/publish.yml"


class Refused(Exception):
    """lib can never record this request, so waiting longer won't help."""


def check(pins: dict, profile: str, repository: str, ref: str, compare: Callable[[str, str], str | None]) -> str | None:
    """Say whether pins.json shows the request as published.

    Args:
        pins: The parsed ``pins.json``.
        profile: The publication profile the request named.
        repository: ``OWNER/REPOSITORY`` the release came from.
        ref: The tag, or the commit for ``boards``, the request named.
        compare: ``compare(later, ref)`` gives GitHub's compare status of
            ``later`` against ``ref`` in the source repository (``"ahead"``,
            ``"identical"``, ``"behind"`` or ``"diverged"``), or None when the
            two can't be compared.

    Returns:
        A line saying how it was confirmed, or None while it isn't yet.

    Raises:
        Refused: The profile doesn't exist or comes from another repository.
    """
    entry = pins.get(profile)
    if entry is None:
        raise Refused(f"{LIB} has no profile {profile!r} (it has {', '.join(pins)})")
    if entry["repository"] != repository:
        raise Refused(f"{LIB}'s profile {profile!r} comes from {entry['repository']}, not {repository}")
    pinned = entry["ref"]
    if pinned == ref:
        return f"{profile}: recorded {ref}"
    if profile == BOARDS:
        if pinned is None:
            # A release of the library repository clears the board pin: it
            # carries every board and driver merged before it.
            release = pins.get("omnipython", {})
            later = release.get("ref") if release.get("repository") == repository else None
            if later and compare(later, ref) in ("ahead", "identical"):
                return f"{profile}: released with omnipython {later}, which holds {ref[:12]}"
            return None
        if compare(pinned, ref) == "ahead":
            return f"{profile}: {pinned[:12]} is already pinned, a later merge that holds {ref[:12]}"
        return None
    # Two tags on one commit are two releases, so only a later commit counts.
    if pinned and compare(pinned, ref) == "ahead":
        return f"{profile}: {pinned} is already pinned, a later release than {ref}"
    return None


def wait(
    profiles: list[str],
    repository: str,
    ref: str,
    read_pins: Callable[[], dict],
    compare: Callable[[str, str], str | None],
    timeout: float,
    interval: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Poll pins.json until every profile is confirmed.

    Args:
        profiles: The profiles the request named.
        repository: ``OWNER/REPOSITORY`` the release came from.
        ref: The tag or commit the request named.
        read_pins: Returns the current ``pins.json`` on lib's main.
        compare: As for `check`.
        timeout: Seconds to wait before giving up.
        interval: Seconds between reads.
        clock: Monotonic time, replaced in tests.
        sleep: Waits, replaced in tests.

    Returns:
        A line for each profile saying how it was confirmed.

    Raises:
        Refused: A profile can never be recorded.
        TimeoutError: Some profile still wasn't recorded at the timeout. The
            message names each one and what lib pins instead.
    """
    deadline = clock() + timeout
    pending = list(profiles)
    confirmed: list[str] = []
    last: dict | None = None
    while True:
        try:
            last = read_pins()
        except (OSError, ValueError) as exc:
            print(f"couldn't read {LIB}'s pins.json, trying again: {exc}", file=sys.stderr)
        else:
            for profile in list(pending):
                line = check(last, profile, repository, ref, compare)
                if line:
                    print(line)
                    confirmed.append(line)
                    pending.remove(profile)
        if not pending:
            return confirmed
        if clock() >= deadline:
            if last is None:
                still = f"{', '.join(pending)} (pins.json was never read)"
            else:
                still = ", ".join(f"{p} (it pins {last[p]['ref']})" for p in pending)
            raise TimeoutError(
                f"after {timeout:.0f} s, {LIB}'s pins.json still doesn't record {repository} {ref} for {still}. "
                f"Its publish run may be queued or failed: {WORKFLOW}. "
                f"Running that workflow by hand with the same profile, repository and ref records it."
            )
        sleep(interval)


def _get(path: str, token: str | None, accept: str) -> bytes:
    request = urllib.request.Request(f"{API}/{path}", headers={"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def reader(token: str | None) -> Callable[[], dict]:
    """Read pins.json from lib's main through the contents API, which isn't cached like raw files."""

    def read() -> dict:
        return json.loads(_get(f"repos/{LIB}/contents/pins.json?ref=main", token, "application/vnd.github.raw+json"))

    return read


def comparer(repository: str, token: str | None) -> Callable[[str, str], str | None]:
    """Compare two commit-ishes of the source repository, remembering each answer."""
    seen: dict[tuple[str, str], str] = {}

    def compare(later: str, ref: str) -> str | None:
        key = (later, ref)
        if key not in seen:
            quote = urllib.parse.quote
            path = f"repos/{repository}/compare/{quote(ref, safe='')}...{quote(later, safe='')}"
            try:
                seen[key] = json.loads(_get(path, token, "application/vnd.github+json"))["status"]
            except (OSError, ValueError, KeyError) as exc:
                # An unknown ref, or a network error: asked again next read.
                print(f"couldn't compare {later} with {ref} in {repository}: {exc}", file=sys.stderr)
                return None
        return seen[key]

    return compare


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repository", required=True, help="OWNER/REPOSITORY the release came from")
    parser.add_argument("--ref", required=True, help="the tag, or the commit for boards, that was requested")
    parser.add_argument("--profiles", required=True, help="the profile, or a comma-separated list of them")
    parser.add_argument("--timeout", type=float, default=300, help="seconds to wait (default 300)")
    parser.add_argument("--interval", type=float, default=10, help="seconds between reads (default 10)")
    args = parser.parse_args(argv)
    profiles = [p.strip() for p in args.profiles.split(",") if p.strip()]
    if not profiles:
        parser.error(f"no profile in {args.profiles!r}")
    token = os.environ.get("GH_TOKEN") or None
    source_token = os.environ.get("SOURCE_TOKEN") or token
    try:
        wait(profiles, args.repository, args.ref, reader(token), comparer(args.repository, source_token), args.timeout, args.interval)
    except (Refused, TimeoutError) as exc:
        print(f"::error::{exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

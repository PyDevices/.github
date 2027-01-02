# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Verify a clean PyPI install and the corresponding GitHub release assets."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import quote

NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+|\.dev[0-9]+)?"
RELEASE_REF = re.compile(rf"v({VERSION})")
SDIST = re.compile(rf"[A-Za-z0-9_.-]+-{VERSION}\.tar\.gz")
SHA256 = re.compile(r"[0-9a-f]{64}")
PYPI_WAIT_SECONDS = 480
PIP_INSTALL_WAIT_SECONDS = 300
PYPI_FILES_WAIT_SECONDS = 300
REQUEST_TIMEOUT = 15


class VerificationError(Exception):
    """A release or its configuration failed verification."""


class Pending(VerificationError):
    """Publication or the API may recover on retry."""


def read_json(url, label, *, timeout=REQUEST_TIMEOUT, token=None, retry=False):
    """Read an API response with a total request timeout."""
    headers = ["--header", "@-"] if token else []
    try:
        result = subprocess.run(
            ["curl", "-q", "--silent", "--show-error", "--write-out", "\n%{http_code}",
             *headers, "--", url],
            input=f"Authorization: Bearer {token}\n" if token else "",
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except subprocess.TimeoutExpired:
        error = Pending if retry else VerificationError
        raise error(f"{label}: request timed out") from None
    body, _, status = result.stdout.rpartition("\n")
    if result.returncode:
        error = Pending if retry else VerificationError
        raise error(f"{label}: {result.stderr.strip() or 'request failed'}")
    if status != "200":
        error = Pending if retry and (status in ("404", "408", "429") or status.startswith("5")) else VerificationError
        detail = "missing (HTTP 404)" if status == "404" else f"HTTP {status}"
        raise error(f"{label}: {detail}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise VerificationError(f"{label}: invalid JSON response") from None


def wait_for_pypi(names, version):
    """Wait for all exact versions and collect the SHA-256 by filename."""
    deadline = time.monotonic() + PYPI_WAIT_SECONDS
    pending = {name: f"PyPI {name}=={version}: publication unconfirmed" for name in names}
    digests = {}
    while pending:
        for name in list(pending):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            label = f"PyPI {name}=={version}"
            try:
                info = read_json(f"https://pypi.org/pypi/{name}/{version}/json", label,
                                 timeout=min(remaining, REQUEST_TIMEOUT), retry=True)
                if not info["urls"]:
                    raise Pending(f"{label}: no files published")
            except Pending as error:
                pending[name] = str(error)
                continue
            for file in info["urls"]:
                filename = file["filename"]
                digest = file["digests"].get("sha256", "")
                if not isinstance(digest, str) or not SHA256.fullmatch(digest):
                    raise VerificationError(f"{label}: missing or invalid SHA-256 for {filename}")
                if digests.setdefault(filename, digest) != digest:
                    raise VerificationError(f"{label}: conflicting PyPI SHA-256 for {filename}")
            del pending[name]
            print(f"{label} is visible ({len(info['urls'])} files)")
        if pending:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise VerificationError("\n".join([*pending.values(), "PyPI propagation wait expired"]))
            print("\n".join(pending.values()))
            time.sleep(min(15, remaining))
    return digests


def verify_install(names, version, smoke_command):
    """Install the pinned distributions together and smoke test the installed code."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("PIP_", "PYTHON"))
           and key not in {"GH_TOKEN", "GITHUB_TOKEN", "BASH_ENV"}}
    env["PIP_CONFIG_FILE"] = os.devnull
    requirements = [f"{name}=={version}" for name in names]
    with tempfile.TemporaryDirectory(prefix="verify-release-") as scratch:
        venv = Path(scratch) / "venv"
        subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)],
                       check=True, timeout=60, cwd=scratch, env=env)
        python = str(venv / "bin/python")
        env["PATH"] = f"{venv / 'bin'}{os.pathsep}{env['PATH']}"
        env["VIRTUAL_ENV"] = str(venv)
        pip = [python, "-I", "-m", "pip", "--disable-pip-version-check", "--no-input"]
        print(f"Installing from PyPI: {', '.join(requirements)}")
        install = [*pip, "install", "--no-cache-dir", "--index-url", "https://pypi.org/simple", *requirements]
        # PyPI's simple index can lag behind the JSON API.
        deadline = time.monotonic() + PIP_INSTALL_WAIT_SECONDS
        delay = 5
        attempt = 1
        while True:
            print(f"PyPI install attempt {attempt}")
            try:
                subprocess.run(
                    install, check=True, timeout=min(180, deadline - time.monotonic()),
                    cwd=scratch, env=env,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                if deadline - time.monotonic() <= delay:
                    raise
                print(f"PyPI install failed ({error}). Retrying in {delay}s.")
                time.sleep(delay)
                delay = min(delay * 2, 60)
                attempt += 1
            else:
                break
        version_command = (
            "from importlib.metadata import version; import sys; "
            "print(*(version(name) for name in sys.argv[1:]), sep='\\n')"
        )
        installed = subprocess.check_output(
            [python, "-I", "-c", version_command, *names],
            timeout=15, cwd=scratch, env=env, text=True,
        ).splitlines()
        for name, actual in zip(names, installed, strict=True):
            if actual != version:
                raise VerificationError(f"Installed {name}=={actual}, expected {name}=={version}")
            print(f"Installed {name}=={actual}")
        if smoke_command.strip():
            print("Running the import smoke command")
            subprocess.run(["bash", "-e", "-o", "pipefail", "-c", smoke_command],
                           check=True, timeout=60, cwd=scratch, env=env)
            print("Import smoke command passed")


def verify_github(repo, tag, patterns, digests, refresh=None):
    """Check the published release and compare every attached distribution with PyPI.

    ``refresh`` re-reads PyPI's digests. While a GitHub distribution is absent
    from them, it is called again for up to PYPI_FILES_WAIT_SECONDS, since
    PyPI's JSON can list a release before every file of it.
    """
    api = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    token = os.environ.get("GH_TOKEN")
    releases = f"{api}/repos/{quote(repo, safe='/')}/releases"
    label = f"GitHub release {repo} {tag}"
    release = read_json(f"{releases}/tags/{tag}", label, token=token)
    if release["draft"]:
        raise VerificationError(f"{label}: still a draft")
    if release["tag_name"] != tag:
        raise VerificationError(f"{label}: API returned tag {release['tag_name']}")
    print(f"{label} is published")

    assets = {}
    for page in range(1, 101):
        batch = read_json(f"{releases}/{release['id']}/assets?per_page=100&page={page}",
                          f"{label} assets page {page}", token=token)
        assets.update((asset["name"], asset) for asset in batch)
        if len(batch) < 100:
            break
    else:
        raise VerificationError(f"{label}: too many asset pages")

    for pattern in patterns:
        if not any(fnmatchcase(name, pattern) and asset["state"] == "uploaded"
                   for name, asset in assets.items()):
            raise VerificationError(f"{label}: missing uploaded asset matching {pattern!r}")
        print(f"GitHub asset matches {pattern!r}")

    def absent():
        return [name for name in assets if name not in digests
                and (name.endswith(".whl") or SDIST.fullmatch(name))]

    if refresh is not None and absent():
        deadline = time.monotonic() + PYPI_FILES_WAIT_SECONDS
        delay = 5
        while absent() and deadline - time.monotonic() > delay:
            print(f"Not yet on PyPI: {', '.join(absent())}. Reading PyPI again in {delay}s.")
            time.sleep(delay)
            digests = refresh()
            delay = min(delay * 2, 60)

    for name, asset in assets.items():
        if name not in digests and not (name.endswith(".whl") or SDIST.fullmatch(name)):
            continue
        if asset["state"] != "uploaded":
            raise VerificationError(f"{label}: {name} is incomplete ({asset['state']})")
        if name not in digests:
            raise VerificationError(f"{label}: {name} is missing on PyPI")
        expected = f"sha256:{digests[name]}"
        actual = asset.get("digest")
        if not actual:
            raise VerificationError(f"{label}: missing GitHub SHA-256 for {name}")
        if actual != expected:
            raise VerificationError(f"{label}: SHA-256 differs for {name}; GitHub {actual}, PyPI {expected}")
        print(f"GitHub and PyPI SHA-256 match for {name}")


def main():
    """Run the checks in publication order and report the first failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True, help="GitHub owner/repository")
    parser.add_argument("--release-ref", required=True, help="Exact GitHub tag, including v")
    parser.add_argument("--distribution-names", required=True, help="Whitespace-separated PyPI names")
    parser.add_argument("--import-smoke-command", default="", help="Shell command to run in the clean venv")
    parser.add_argument("--expected-assets", default="", help="Newline-separated asset names or globs")
    args = parser.parse_args()
    tag = RELEASE_REF.fullmatch(args.release_ref)
    if tag is None:
        parser.error(f"release-ref must be a vX.Y.Z tag, optionally with aN, bN, rcN or .devN: {args.release_ref!r}")
    names = args.distribution_names.split()
    if not names:
        parser.error("distribution-names must contain at least one PyPI distribution name")
    for name in names:
        if not NAME.fullmatch(name):
            parser.error(f"invalid PyPI distribution name: {name!r}")
    patterns = [line.strip() for line in args.expected_assets.splitlines() if line.strip()]
    version = tag[1]
    try:
        digests = wait_for_pypi(names, version)
        verify_install(names, version, args.import_smoke_command)
        verify_github(args.repository, args.release_ref, patterns, digests,
                      refresh=lambda: wait_for_pypi(names, version))
    except (VerificationError, subprocess.SubprocessError, OSError, KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"Release verification failed: {error}") from None


if __name__ == "__main__":
    main()

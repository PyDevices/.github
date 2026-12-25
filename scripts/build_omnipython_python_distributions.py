#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build every dynamic OmniPython Python distribution from lib/ and utils/."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from omnipython_package_metadata import OMNIPYTHON_DESCRIPTIONS

DEBRIS = {"__pycache__", "README.md", "build", "dist"}
# No internal dependency table here: with lib/ shipped as one distribution the
# graph between its components is internal imports, not package requirements.
# The desktop distribution ships utils/ plus the desktop board config
# directory, both taken whole.
DESKTOP_DIR = "board_configs/desktop"


def publishable(path: Path) -> bool:
    return (
        not path.name.startswith(".")
        and path.name not in DEBRIS
        and path.suffix not in {".pyc", ".pyo"}
        and (path.is_dir() or path.suffix in {".py", ".pyi"})
    )


def components(directory: Path) -> list[Path]:
    return sorted((path for path in directory.iterdir() if publishable(path)), key=lambda path: path.name)


def copy_component(source: Path, destination: Path) -> None:
    if source.is_dir():
        # The top level is gated by publishable(), everything nested is gated
        # here.
        shutil.copytree(
            source,
            destination,
            ignore=shutil.ignore_patterns(".*", "__pycache__", "*.pyc", "*.pyo", "*.metadata.json"),
        )
    elif source.suffix == ".pyi":
        # A top-level module's stub. PEP 561 has no place for one next to a
        # single-file module, so it ships as a stub-only package, `<name>-stubs`.
        stubs = destination.parent / f"{source.stem}-stubs" / "__init__.pyi"
        stubs.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, stubs)
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def pypi_extras(root: Path) -> dict[str, list[str]]:
    """Optional dependencies declared in the source repository's mip-split.toml.

    A lib/ package can name a PyPI extra for a library only some hosts need,
    e.g. bledev's ``pypi-extras = { ble = ["bleak>=1.0"] }``, which becomes
    ``pip install "omnipython[ble]"``. Two packages naming the same extra
    must agree.
    """
    split_path = root / "mip-split.toml"
    if not split_path.exists():
        return {}
    with split_path.open("rb") as handle:
        declared = tomllib.load(handle)
    extras: dict[str, list[str]] = {}
    for package, section in declared.items():
        for extra, requirements in section.get("pypi-extras", {}).items():
            requirements = list(requirements)
            if extra in extras and extras[extra] != requirements:
                raise SystemExit(f"mip-split.toml: extra {extra!r} is declared twice, differently ([{package}])")
            extras[extra] = requirements
    return extras


def desktop_requirements(root: Path) -> list[str]:
    """What omnipython-desktop needs from PyPI: utils/requirements.txt in the
    source repository, one requirement a line (zeroconf, for mdns.py).
    Comments and blank lines are skipped; no file means none."""
    path = root / "utils" / "requirements.txt"
    if not path.exists():
        return []
    requirements = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            requirements.append(line)
    return requirements


def desktop_bundles(root: Path) -> list[Path]:
    """Packages that omnipython-desktop carries beyond utils/: the directories
    mip-split.toml marks ``pypi-desktop = true`` (midiports, for pip users who
    have no mip). Each is found at packages/<name>, or packages/usb/<name>."""
    split_path = root / "mip-split.toml"
    if not split_path.exists():
        return []
    with split_path.open("rb") as handle:
        declared = tomllib.load(handle)
    found = []
    for name, section in declared.items():
        if not section.get("pypi-desktop"):
            continue
        for candidate in (root / "packages" / name, root / "packages" / "usb" / name):
            if (candidate / "package.json").is_file():
                found.append(candidate)
                break
        else:
            raise SystemExit(f"mip-split.toml: [{name}] is pypi-desktop but packages/{name}/package.json is missing")
    return found


GITHUB_SELF = "github:PyDevices/omnipython/"
RETRY_DELAYS = (2, 4, 8)


def _download(url: str) -> bytes:
    attempts = len(RETRY_DELAYS) + 1
    for attempt, delay in enumerate(RETRY_DELAYS, start=1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if (
                isinstance(error, urllib.error.HTTPError)
                and error.code != 429
                and not 500 <= error.code < 600
            ):
                raise
            print(
                f"Retrying {url} in {delay}s (attempt {attempt + 1}/{attempts}): {error}",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(delay)
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def copy_bundle(package: Path, root: Path, destination: Path) -> None:
    """Lay out one package's files from its package.json, the list mip installs.

    A file of this repository is copied from the checkout. Any other file is
    fetched from its pinned URL (midiports pins Adafruit's adafruit_midi at a
    tag), so pip users get exactly what mip installs. The package's own type
    stubs and its ``py.typed`` marker go in too, for editors and type checkers.
    """
    urls = json.loads((package / "package.json").read_text(encoding="utf-8"))["urls"]
    for relative, source in urls:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.startswith(GITHUB_SELF):
            shutil.copy2(root / source[len(GITHUB_SELF) :], target)
        elif source.startswith("https://"):
            target.write_bytes(_download(source))
        else:
            raise SystemExit(f"{package.name}/package.json: cannot bundle {source!r}")
    # The stubs and the marker are for pip users, so package.json, the list mip
    # installs from, doesn't name them. They sit beside the code in the package's folder.
    for path in sorted(package.rglob("*")):
        if path.is_file() and (path.suffix == ".pyi" or path.name == "py.typed"):
            target = destination / path.relative_to(package)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)


def project_text(
    name: str,
    version: str,
    description: str,
    dependencies: list[str],
    source: Path,
    extras: dict[str, list[str]] | None = None,
) -> str:
    modules = sorted(path.stem for path in source.glob("*.py") if path.name != "__init__.py")
    module_line = f"py-modules = {modules!r}\n" if modules else ""
    dependency_lines = "\n".join(f'  "{dependency}",' for dependency in dependencies)
    extras_block = ""
    if extras:
        extras_block = "\n[project.optional-dependencies]\n" + "".join(
            f"{extra} = {requirements!r}\n".replace("'", '"') for extra, requirements in sorted(extras.items())
        )
    return f'''[build-system]
requires = ["setuptools>=69", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "{name}"
version = "{version}"
description = "{description}"
readme = "README.md"
requires-python = ">=3.10"
license = "MIT"
authors = [{{ name = "Brad Barnett" }}]
dependencies = [
{dependency_lines}
]
{extras_block}
[project.urls]
Homepage = "https://github.com/PyDevices/omnipython"
Repository = "https://github.com/PyDevices/omnipython"

[tool.setuptools]
package-dir = {{ "" = "src" }}
{module_line}
[tool.setuptools.packages.find]
where = ["src"]
'''


def write_project(
    stage: Path,
    name: str,
    version: str,
    description: str,
    dependencies: list[str],
    extras: dict[str, list[str]] | None = None,
) -> None:
    stage.mkdir(parents=True, exist_ok=True)
    (stage / "src").mkdir(exist_ok=True)
    (stage / "README.md").write_text(f"# {name}\n\n{description}.\n", encoding="utf-8")
    (stage / "pyproject.toml").write_text(
        project_text(name, version, description, dependencies, stage / "src", extras), encoding="utf-8"
    )


def stamp_version(src: Path, version: str) -> None:
    """End each module with the release's ``__version__``, as the library index does.

    adafruit_midi is a pinned copy of another project's package and keeps its own.
    """
    for module in src.rglob("*.py"):
        if module.relative_to(src).parts[0] != "adafruit_midi":
            with module.open("a", encoding="utf-8") as stream:
                stream.write(f"\n\n__version__ = {version!r}\n")


def build(root: Path, output: Path, version: str) -> None:
    work = output / "work"
    dist = output / "dist"
    if output.exists():
        shutil.rmtree(output)
    work.mkdir(parents=True)
    dist.mkdir()

    leaves = components(root / "lib")
    leaf_names = [path.stem if path.is_file() else path.name for path in leaves if path.suffix != ".pyi"]
    if len(leaf_names) != len(set(leaf_names)):
        raise SystemExit("lib/ contains colliding module and package names")

    # One distribution holding all of lib/, not one per component. On a desktop
    # nobody installs a single leaf, and the per-leaf shape produced eight
    # distributions pinned to each other with ==version, all of which had to be
    # republished in lockstep. MIP stays granular because flash is scarce there;
    # pip has no such constraint.
    stages: list[Path] = []
    meta = work / "omnipython"
    meta_src = meta / "src"
    for source in leaves:
        copy_component(source, meta_src / source.name)
    write_project(
        meta,
        "omnipython",
        version,
        OMNIPYTHON_DESCRIPTIONS["omnipython"],
        [],
        pypi_extras(root),
    )
    stages.append(meta)

    desktop = work / "omnipython-desktop"
    desktop_source = desktop / "src"
    for source in components(root / "utils"):
        copy_component(source, desktop_source / source.name)
    for source in components(root / DESKTOP_DIR):
        copy_component(source, desktop_source / source.name)
    for bundle in desktop_bundles(root):
        copy_bundle(bundle, root, desktop_source)
    write_project(
        desktop,
        "omnipython-desktop",
        version,
        OMNIPYTHON_DESCRIPTIONS["omnipython-desktop"],
        [f"omnipython=={version}", *desktop_requirements(root)],
    )
    stages.append(desktop)

    for stage in stages:
        stamp_version(stage / "src", version)
        subprocess.run(
            [sys.executable, "-m", "build", str(stage), "--outdir", str(dist)],
            check=True,
        )
    subprocess.run([sys.executable, "-m", "twine", "check", *map(str, sorted(dist.iterdir()))], check=True)
    print(f"Built {len(stages)} distributions covering {len(leaf_names)} lib components.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-repository", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    build(args.source_repository.resolve(), args.output.resolve(), args.version)


if __name__ == "__main__":
    main()

# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT
"""The omnipython distributions carry type stubs."""

from __future__ import annotations

import importlib
import io
import json
import runpy
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Self
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
build = importlib.import_module("build_omnipython_python_distributions")


def lay_out(root: Path) -> Path:
    lib = root / "lib"
    (lib / "pkg").mkdir(parents=True)
    for name in ("top.py", "top.pyi", "pkg/__init__.py", "pkg/__init__.pyi", "pkg/py.typed"):
        (lib / name).write_text("", encoding="utf-8")
    return lib


class StubsInTheWheel(unittest.TestCase):
    def test_a_top_level_stub_becomes_a_stubs_package(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            lib = lay_out(Path(scratch))
            names = [path.name for path in build.components(lib)]
            self.assertEqual(names, ["pkg", "top.py", "top.pyi"])
            out = Path(scratch) / "src"
            for source in build.components(lib):
                build.copy_component(source, out / source.name)
            shipped = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
            self.assertEqual(
                shipped,
                ["pkg/__init__.py", "pkg/__init__.pyi", "pkg/py.typed", "top-stubs/__init__.pyi", "top.py"],
            )

    def test_the_build_asks_for_a_setuptools_that_includes_stubs(self) -> None:
        text = build.project_text("x", "1.0.0", "d", [], Path("/nonexistent"))
        self.assertIn("setuptools>=69", text)


class VersionsInTheWheel(unittest.TestCase):
    def test_each_module_ends_with_the_release_version_but_a_pinned_copy(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            src = Path(scratch)
            for name in ("top.py", "pkg/__init__.py", "adafruit_midi/__init__.py"):
                (src / name).parent.mkdir(exist_ok=True)
                (src / name).write_text('__version__ = "0.0.1"\n', encoding="utf-8")
            build.stamp_version(src, "1.2.3")
            found = {}
            for path in src.rglob("*.py"):
                found[path.relative_to(src).as_posix()] = runpy.run_path(str(path))["__version__"]
            self.assertEqual(found, {"top.py": "1.2.3", "pkg/__init__.py": "1.2.3", "adafruit_midi/__init__.py": "0.0.1"})


class StubsInTheDesktopBundle(unittest.TestCase):
    def test_a_bundle_ships_its_stubs_and_marker_though_mip_does_not_list_them(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            package = root / "packages" / "ports"
            (package / "ports").mkdir(parents=True)
            for name in ("__init__.py", "__init__.pyi", "linux.py", "linux.pyi", "py.typed"):
                (package / "ports" / name).write_text("", encoding="utf-8")
            urls = [[f"ports/{name}", f"{build.GITHUB_SELF}packages/ports/ports/{name}"] for name in ("__init__.py", "linux.py")]
            (package / "package.json").write_text(json.dumps({"urls": urls}), encoding="utf-8")
            out = root / "out"
            build.copy_bundle(package, root, out)
            shipped = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
            self.assertEqual(
                shipped,
                ["ports/__init__.py", "ports/__init__.pyi", "ports/linux.py", "ports/linux.pyi", "ports/py.typed"],
            )


def _http_error(url: str, code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, reason, hdrs=None, fp=io.BytesIO(b""))


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return False


class BundleFetchRetry(unittest.TestCase):
    URL = "https://raw.githubusercontent.com/adafruit/Adafruit_CircuitPython_MIDI/1.5.2/adafruit_midi/__init__.py"

    def _setup_bundle(self, scratch: str) -> tuple[Path, Path, Path]:
        root = Path(scratch)
        package = root / "packages" / "midiports"
        package.mkdir(parents=True)
        urls = [["adafruit_midi/__init__.py", self.URL]]
        (package / "package.json").write_text(json.dumps({"urls": urls}), encoding="utf-8")
        return package, root, root / "out"

    def test_503_twice_then_succeeds(self) -> None:
        side_effect = [
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _http_error(self.URL, 503, "Backend.max_conn reached"),
            _FakeResponse(b"# midi ok\n"),
        ]
        with tempfile.TemporaryDirectory() as scratch:
            package, root, out = self._setup_bundle(scratch)
            with (
                mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
                mock.patch("time.sleep") as sleep_mock,
            ):
                build.copy_bundle(package, root, out)
            self.assertEqual((out / "adafruit_midi" / "__init__.py").read_bytes(), b"# midi ok\n")
        self.assertEqual(urlopen_mock.call_count, 3)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4])

    def test_429_and_transient_network_errors_retry(self) -> None:
        for error in (
            _http_error(self.URL, 429, "Too Many Requests"),
            urllib.error.URLError("temporary failure in name resolution"),
            TimeoutError("timed out"),
            ConnectionResetError("connection reset by peer"),
        ):
            with self.subTest(error=type(error).__name__):
                side_effect = [error, _FakeResponse(b"# recovered\n")]
                with tempfile.TemporaryDirectory() as scratch:
                    package, root, out = self._setup_bundle(scratch)
                    with (
                        mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
                        mock.patch("time.sleep") as sleep_mock,
                    ):
                        build.copy_bundle(package, root, out)
                    self.assertEqual((out / "adafruit_midi" / "__init__.py").read_bytes(), b"# recovered\n")
                self.assertEqual(urlopen_mock.call_count, 2)
                self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2])

    def test_persistent_503_raises_last_error_after_retries(self) -> None:
        side_effect = [
            _http_error(self.URL, 503, "attempt 1"),
            _http_error(self.URL, 503, "attempt 2"),
            _http_error(self.URL, 503, "attempt 3"),
            _http_error(self.URL, 503, "Backend.max_conn reached"),
        ]
        with tempfile.TemporaryDirectory() as scratch:
            package, root, out = self._setup_bundle(scratch)
            with (
                mock.patch("urllib.request.urlopen", side_effect=side_effect) as urlopen_mock,
                mock.patch("time.sleep") as sleep_mock,
                self.assertRaises(urllib.error.HTTPError) as ctx,
            ):
                build.copy_bundle(package, root, out)
        self.assertEqual(ctx.exception.code, 503)
        self.assertEqual(ctx.exception.reason, "Backend.max_conn reached")
        self.assertEqual(urlopen_mock.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2, 4, 8])

    def test_404_raises_on_first_call_with_no_retry(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            package, root, out = self._setup_bundle(scratch)
            with (
                mock.patch(
                    "urllib.request.urlopen",
                    side_effect=_http_error(self.URL, 404, "Not Found"),
                ) as urlopen_mock,
                mock.patch("time.sleep") as sleep_mock,
                self.assertRaises(urllib.error.HTTPError) as ctx,
            ):
                build.copy_bundle(package, root, out)
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(urlopen_mock.call_count, 1)
        sleep_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()

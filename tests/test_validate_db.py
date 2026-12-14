# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""validate_db() catches database entries that generate nothing anyone serves."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import generate_sites


def _db() -> dict:
    return json.loads((REPO / "data/repos_db.json").read_text(encoding="utf-8"))


class HeroCanvasTests(unittest.TestCase):
    def setUp(self) -> None:
        # The script finds its assets through the workspace layout; a checkout
        # anywhere else (a worktree) still has them beside these tests.
        saved = generate_sites.ASSETS_DIR
        generate_sites.ASSETS_DIR = str(REPO / "assets")
        self.addCleanup(setattr, generate_sites, "ASSETS_DIR", saved)

    def _problems(self, db: dict) -> list[str]:
        try:
            generate_sites.validate_db(db, only="__none__")
        except SystemExit as exc:
            return [line.strip() for line in str(exc).splitlines()]
        return []

    def test_database_has_no_hero_on_a_page_nobody_generates(self) -> None:
        unserved = [
            name for name, data in generate_sites.repos(_db()).items()
            if data.get("hero_canvas") and generate_sites.page_destination(data) == "none"
        ]
        self.assertEqual(unserved, [])

    def test_validator_rejects_a_hero_on_page_none(self) -> None:
        db = copy.deepcopy(_db())
        name = next(n for n, d in generate_sites.repos(db).items() if d.get("hero_canvas"))
        db[name]["page"] = "none"
        problems = self._problems(db)
        self.assertTrue(
            any(p.startswith(f"{name}: hero_canvas") and "page=none" in p for p in problems),
            problems,
        )

    def test_validator_wants_one_of_app_or_home(self) -> None:
        db = copy.deepcopy(_db())
        name = next(n for n, d in generate_sites.repos(db).items() if d.get("hero_canvas"))
        db[name]["hero_canvas"].pop("app", None)
        db[name]["hero_canvas"].pop("home", None)
        self.assertIn(f"{name}: hero_canvas names one of app or home", self._problems(db))
        db[name]["hero_canvas"].update(app="radar_scope", home="watch")
        self.assertIn(f"{name}: hero_canvas names one of app or home", self._problems(db))


class HomeHeroTests(unittest.TestCase):
    def test_a_home_hero_boots_the_launcher_with_its_apps(self) -> None:
        data = copy.deepcopy(_db()["PyDevices.github.io"])
        data["hero_canvas"] = {"home": "watch", "width": 240, "height": 240,
                               "shape": "round", "apps": ["clock", "info"]}
        html = generate_sites.build_above_the_fold_html("PyDevices.github.io", data)
        self.assertIn('data-hero-home="watch" data-hero-round="1" data-hero-apps="clock info"', html)
        self.assertNotIn("data-hero-app=", html)

    def _boot_hero(self, names):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is needed to run the hero script")
        portal = _db()["PyDevices.github.io"]["hero_canvas"]
        self.assertEqual(portal, _db()["apps"]["hero_canvas"])
        dataset = {"heroHome": portal["home"], "heroRound": "1", "heroApps": " ".join(portal["apps"])}
        result = subprocess.run([
            node, "-e", """
const { readFileSync } = require("node:fs");
const container = {
  dataset: JSON.parse(process.argv[2]),
  querySelector: () => null,
  classList: { add() {} }
};
global.window = { dispatchEvent() {} };
global.CustomEvent = class {};
global.document = {
  addEventListener() {},
  querySelectorAll: () => [container]
};
const loadStub = async () => ({
  async runPythonAsync(code) {
    if (code !== "applibs.app.serve()") process.stdout.write(code);
  }
});
eval(readFileSync(process.argv[1], "utf8")
  .replace("import(HOME_RUNTIME)", "Promise.resolve({ loadMicroPython: loadStub })"));
""", str(REPO / "assets/js/hero-runtime.js"), json.dumps(dataset),
        ], check=True, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.stderr, "")
        booted = []
        hidden = []
        display = SimpleNamespace(round=False)

        def touch_launcher(app, home):
            return SimpleNamespace(home=home, names=names, scan=lambda folder: None,
                                   hide=lambda name, reason: hidden.append(name), boot=booted.append)

        shell = SimpleNamespace(TouchLauncher=touch_launcher, TouchShell=lambda launcher: None,
                                quiet_app_timers=lambda app: None)
        app = SimpleNamespace(boardshell=shell)
        with patch.dict(sys.modules, {
            "os": SimpleNamespace(chdir=lambda path: None),
            "boarddev": SimpleNamespace(env_set=lambda key, value: None),
            "board_config": SimpleNamespace(display_drv=display),
            "applibs": SimpleNamespace(app=app),
            "applibs.app": app,
            "appdev": SimpleNamespace(lvgl=SimpleNamespace(start=object)),
        }):
            exec(result.stdout, {})  # noqa: S102 - boot code from the local hero script
        self.assertTrue(display.round)
        self.assertEqual(hidden, ["home"])
        return booted

    def test_watch_is_home_when_both_watch_and_clock_are_installed(self) -> None:
        self.assertEqual(self._boot_hero(("home", "watch", "clock", "info")), ["watch"])

    def test_clock_is_home_when_watch_has_been_replaced(self) -> None:
        self.assertEqual(self._boot_hero(("home", "clock", "info")), ["clock"])


if __name__ == "__main__":
    unittest.main()

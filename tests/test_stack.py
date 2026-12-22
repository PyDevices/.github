# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""The stack check fails on what it exists to catch."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("stack", REPO / "scripts/stack.py")
stack = importlib.util.module_from_spec(spec)
sys.modules["stack"] = stack
spec.loader.exec_module(stack)


def _data() -> dict:
    return {
        "groups": [{"id": "a", "title": "Do a thing, well", "want": "do a thing"}],
        "get": {"clone": "from source"},
        "scan": [{"repo": "one", "glob": "lib/*"}],
        "not_listed": {"one:lib/skip.py": "not for users"},
        "repos_not_listed": {"workspace": "private"},
        "entries": [{
            "name": "thing", "group": "a", "does": "Do it.", "repo": "one",
            "path": "lib/thing.py", "get": ["mip:thing", "clone"], "runs": "MP",
            "simpletest": "examples/thing_simpletest.py",
        }],
    }


class StackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.lib = self.root / "one/lib"
        self.lib.mkdir(parents=True)
        (self.lib / "thing.py").write_text("")
        (self.lib / "skip.py").write_text("")
        examples = self.root / "one/examples"
        examples.mkdir()
        (examples / "thing_simpletest.py").touch()
        (self.root / "omnipython/drivers").mkdir(parents=True)
        (self.root / "omnipython/examples").mkdir()
        (self.root / "omnipython/examples/thing_simpletest.py").touch()
        (self.root / "omnipython/board_configs/desktop").mkdir(parents=True)
        (self.root / "omnipython/drivers/drivers.toml").write_text('[gt911]\nversion = "1"\n')
        (self.root / "omnipython/mip-split.toml").write_text('[bledev]\ntop-level = true\n')

    def test_a_listed_tree_passes(self) -> None:
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}), [])

    def test_an_importable_row_needs_a_simpletest_or_an_allowlist_reason(self) -> None:
        data = _data()
        del data["entries"][0]["simpletest"]
        self.assertEqual(stack.check_tree(data, str(self.root), {}),
                         ["thing: no simpletest in data/stack.json or the allow-list"])
        self.assertEqual(stack.check_tree(data, str(self.root), {"thing": "Shares another test"}), [])

    def test_a_missing_simpletest_fails_even_for_an_allowlisted_row(self) -> None:
        data = _data()
        data["entries"][0]["simpletest"] = "examples/missing.py"
        self.assertEqual(stack.check_tree(data, str(self.root), {"thing": "Shares another test"}),
                         ["thing: simpletest one/examples/missing.py is gone",
                          "thing: has a simpletest, so drop it from the allow-list"])

    def test_an_allowlisted_row_that_has_a_simpletest_fails(self) -> None:
        self.assertEqual(stack.check_tree(_data(), str(self.root), {"thing": "Shares another test"}),
                         ["thing: has a simpletest, so drop it from the allow-list"])

    def test_an_allowlist_entry_with_no_row_fails(self) -> None:
        self.assertEqual(stack.check_tree(_data(), str(self.root), {"gone": "Shares another test"}),
                         ["gone: in the simpletest allow-list but has no row"])

    def test_a_simpletest_can_live_in_a_sibling_repo(self) -> None:
        data = _data()
        data["entries"][0]["simpletest"] = "omnipython:examples/thing_simpletest.py"
        self.assertEqual(stack.check_tree(data, str(self.root), {}), [])

    def test_a_simpletest_path_cannot_leave_its_repo(self) -> None:
        data = _data()
        data["entries"][0]["simpletest"] = "../omnipython/examples/thing_simpletest.py"
        self.assertEqual(stack.check_tree(data, str(self.root), {}),
                         ["thing: invalid simpletest path '../omnipython/examples/thing_simpletest.py'"])

    def test_a_new_module_without_a_row_fails(self) -> None:
        (self.lib / "new.py").write_text("")
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}),
                         ["one:lib/new.py has no row in data/stack.json"])

    def test_a_new_package_folder_without_a_row_fails(self) -> None:
        (self.lib / "newpkg").mkdir()
        (self.lib / "newpkg/__init__.py").write_text("")
        self.assertIn("one:lib/newpkg has no row in data/stack.json",
                      stack.check_tree(_data(), str(self.root), {}))

    def test_what_a_removed_package_leaves_behind_is_not_a_module(self) -> None:
        (self.lib / "gone/.ruff_cache").mkdir(parents=True)
        (self.lib / "gone/__pycache__").mkdir()
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}), [])

    def test_a_package_folder_holding_only_bytecode_a_level_down_is_not_a_module(self) -> None:
        (self.lib / "gone/gone/__pycache__").mkdir(parents=True)
        (self.lib / "gone/gone/__pycache__/x.cpython-314.pyc").write_text("")
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}), [])

    def test_a_row_whose_folder_holds_only_bytecode_is_gone(self) -> None:
        data = _data()
        data["entries"][0]["path"] = "lib/pkg"
        (self.lib / "pkg/pkg/__pycache__").mkdir(parents=True)
        (self.lib / "pkg/pkg/__pycache__/x.pyc").write_text("")
        (self.lib / "thing.py").unlink()
        self.assertIn("thing: one/lib/pkg is gone", stack.check_tree(data, str(self.root), {}))

    def test_a_type_stub_beside_its_module_is_that_module(self) -> None:
        (self.lib / "thing.pyi").write_text("")
        (self.lib / "skip.pyi").write_text("")
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}), [])

    def test_a_type_stub_with_no_module_fails(self) -> None:
        (self.lib / "stray.pyi").write_text("")
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}),
                         ["one:lib/stray.pyi has no row in data/stack.json"])

    def test_a_removed_module_fails(self) -> None:
        (self.lib / "thing.py").unlink()
        self.assertEqual(stack.check_tree(_data(), str(self.root), {}),
                         ["thing: one/lib/thing.py is gone"])

    def test_a_guide_fragment_stays_in_the_link_only(self) -> None:
        data = _data()
        entry = data["entries"][0]
        entry["guide"] = "guide.md#controls"
        (self.root / "one/guide.md").write_text("## Controls")
        self.assertEqual(stack.check_tree(data, str(self.root), {}), [])
        self.assertEqual(stack.entry_link(entry),
                         "https://github.com/PyDevices/one/blob/main/guide.md#controls")

    def test_a_dead_guide_fails(self) -> None:
        data = _data()
        data["entries"][0]["guide"] = "docs/thing.md"
        self.assertEqual(stack.check_tree(data, str(self.root), {}),
                         ["thing: guide one/docs/thing.md is gone"])

    def test_the_index_and_the_rows_must_agree(self) -> None:
        index = {"packages": [{"name": "gt911"}, {"name": "desktop"}, {"name": "stray"}]}
        self.assertEqual(stack.check_index(_data(), str(self.root), index), [
            "thing: mip package is not in the index",
            "stray: in the mip index with no row in data/stack.json",
        ])

    def test_a_circuitpython_board_config_is_named_cp_and_its_folder(self) -> None:
        folder = self.root / "omnipython/board_configs/cp/busdisplay/spi/funhouse"
        folder.mkdir(parents=True)
        (folder / "package.json").write_text("{}")
        index = {"packages": [{"name": "gt911"}, {"name": "desktop"}, {"name": "thing"}, {"name": "cp-funhouse"}]}
        self.assertEqual(stack.check_index(_data(), str(self.root), index), [])

    def test_a_package_folded_into_omnipython_may_linger_until_the_next_publish(self) -> None:
        data = _data()
        data["entries"] += [
            {"name": "usb_hid", "group": "a", "does": "Do it.", "repo": "omnipython",
             "path": "lib/usb_hid.py", "get": ["mip:omnipython"], "runs": "MP"},
            {"name": "bledev", "group": "a", "does": "Do it.", "repo": "omnipython",
             "path": "lib/bledev", "get": ["mip:omnipython"], "runs": "MP"},
        ]
        index = {"packages": [{"name": "thing"}, {"name": "omnipython"},
                              {"name": "usb-hid"}, {"name": "bledev"}]}
        self.assertEqual(stack.check_index(data, str(self.root), index), [
            "bledev: in the mip index with no row in data/stack.json",
        ])

    def test_a_new_public_repository_fails(self) -> None:
        repos = [{"name": "one", "isArchived": False}, {"name": "workspace", "isArchived": False},
                 {"name": "old", "isArchived": True}, {"name": "new", "isArchived": False}]
        self.assertEqual(stack.check_repos(_data(), repos),
                         ["new: public repository with no row in data/stack.json"])

    def test_the_page_links_headings_by_the_anchors_they_get(self) -> None:
        block = stack.build_block(_data())
        self.assertIn("(#do-a-thing-well)", block)
        self.assertIn("## Do a thing, well", block)
        self.assertIn("`mip thing`, from source", block)

    def test_text_outside_the_markers_survives(self) -> None:
        page = f"# Title\n\n{stack.START}\nold\n{stack.END}\n\nFooter\n"
        out = stack.page_with_block(page, "new")
        self.assertEqual(out, "# Title\n\nnew\n\nFooter\n")

    def test_stale_without_check_refuses_and_leaves_the_page_alone(self) -> None:
        page = self.root / "page.md"
        page.write_text(f"{stack.START}\nold\n{stack.END}\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            stack.main(["--stale", "--page", str(page)])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("--stale only compares the page with --check", err.getvalue())
        self.assertEqual(page.read_text(encoding="utf-8"), f"{stack.START}\nold\n{stack.END}\n")

    def test_stale_with_check_still_parses(self) -> None:
        args = stack.parse_args(["--check", "--stale"])
        self.assertTrue(args.check and args.stale)

    def test_the_real_data_is_well_formed(self) -> None:
        data = json.loads((REPO / "data/stack.json").read_text(encoding="utf-8"))
        ids = {g["id"] for g in data["groups"]}
        self.assertTrue(all(e["group"] in ids for e in data["entries"]))


if __name__ == "__main__":
    unittest.main()

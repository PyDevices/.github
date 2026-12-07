# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""A release's index request passes only once the library index pins it."""

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("confirm_index_pin", REPO / "scripts/confirm_index_pin.py")
confirm = importlib.util.module_from_spec(spec)
sys.modules["confirm_index_pin"] = confirm
spec.loader.exec_module(confirm)

APPS = "PyDevices/apps"
OMNIPYTHON = "PyDevices/omnipython"
MERGE = "a" * 40
LATER_MERGE = "b" * 40


def pins(**refs):
    """A pins.json shaped like the library index's, with some refs replaced."""
    data = {
        "omnipython": {"repository": OMNIPYTHON, "ref": "v0.9.0"},
        "boards": {"repository": OMNIPYTHON, "ref": None},
        "palettes": {"repository": OMNIPYTHON, "ref": "palettes-v0.1.0"},
        "applibs": {"repository": APPS, "ref": "v0.2.0"},
    }
    for profile, ref in refs.items():
        data[profile]["ref"] = ref
    return data


def history(*order):
    """A compare() for a straight line of commits, oldest first."""

    def compare(later, ref):
        if later not in order or ref not in order:
            return None
        a, b = order.index(later), order.index(ref)
        return "identical" if a == b else "ahead" if a > b else "behind"

    return compare


def never(later, ref):
    raise AssertionError(f"compared {later} with {ref}")


class CheckTest(unittest.TestCase):
    def test_recorded(self):
        line = confirm.check(pins(applibs="v0.2.1"), "applibs", APPS, "v0.2.1", never)
        self.assertEqual(line, "applibs: recorded v0.2.1")

    def test_still_the_old_release(self):
        compare = history("v0.2.0", "v0.2.1")
        self.assertIsNone(confirm.check(pins(), "applibs", APPS, "v0.2.1", compare))

    def test_a_later_release_moved_the_pin_past_it(self):
        compare = history("v0.2.0", "v0.2.1", "v0.2.2")
        line = confirm.check(pins(applibs="v0.2.2"), "applibs", APPS, "v0.2.1", compare)
        self.assertIn("later release", line)

    def test_another_tag_on_the_same_commit_does_not_count(self):
        def compare(later, ref):
            return "identical"

        self.assertIsNone(confirm.check(pins(applibs="v0.2.1rc1"), "applibs", APPS, "v0.2.1", compare))

    def test_unrelated_history_does_not_count(self):
        self.assertIsNone(confirm.check(pins(applibs="v0.3.0"), "applibs", APPS, "v0.2.1", history()))

    def test_unknown_profile_is_refused(self):
        with self.assertRaisesRegex(confirm.Refused, "no profile 'apps'"):
            confirm.check(pins(), "apps", APPS, "v0.2.1", never)

    def test_profile_from_another_repository_is_refused(self):
        with self.assertRaisesRegex(confirm.Refused, "comes from PyDevices/apps"):
            confirm.check(pins(), "applibs", "PyDevices/somewhere", "v0.2.1", never)

    def test_prefixed_tag(self):
        line = confirm.check(pins(palettes="palettes-v0.1.1"), "palettes", OMNIPYTHON, "palettes-v0.1.1", never)
        self.assertEqual(line, "palettes: recorded palettes-v0.1.1")


class BoardsTest(unittest.TestCase):
    def test_recorded(self):
        line = confirm.check(pins(boards=MERGE), "boards", OMNIPYTHON, MERGE, never)
        self.assertEqual(line, f"boards: recorded {MERGE}")

    def test_not_yet(self):
        compare = history("v0.9.0", MERGE)
        self.assertIsNone(confirm.check(pins(), "boards", OMNIPYTHON, MERGE, compare))

    def test_a_later_merge_moved_the_pin_past_it(self):
        compare = history(MERGE, LATER_MERGE)
        line = confirm.check(pins(boards=LATER_MERGE), "boards", OMNIPYTHON, MERGE, compare)
        self.assertIn("later merge", line)

    def test_an_earlier_merge_is_still_pinned(self):
        compare = history(MERGE, LATER_MERGE)
        self.assertIsNone(confirm.check(pins(boards=MERGE), "boards", OMNIPYTHON, LATER_MERGE, compare))

    def test_a_release_after_the_merge_cleared_the_pin(self):
        compare = history("v0.9.0", MERGE, "v0.9.1")
        line = confirm.check(pins(omnipython="v0.9.1"), "boards", OMNIPYTHON, MERGE, compare)
        self.assertIn("released with omnipython v0.9.1", line)

    def test_a_release_on_the_merge_itself_cleared_the_pin(self):
        def compare(later, ref):
            return "identical" if later == "v0.9.1" else None

        line = confirm.check(pins(omnipython="v0.9.1"), "boards", OMNIPYTHON, MERGE, compare)
        self.assertIn("released with omnipython v0.9.1", line)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class WaitTest(unittest.TestCase):
    def run_wait(self, reads, profiles=("applibs",), timeout=60, compare=None):
        clock = Clock()
        reads = iter(reads)

        def read_pins():
            value = next(reads)
            if isinstance(value, Exception):
                raise value
            return value

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = confirm.wait(
                list(profiles), APPS, "v0.2.1", read_pins, compare or history("v0.2.0", "v0.2.1"), timeout, 10, clock, clock.sleep
            )
        return result, clock.now, err.getvalue()

    def test_lands_on_the_third_read(self):
        result, elapsed, _ = self.run_wait([pins(), pins(), pins(applibs="v0.2.1")])
        self.assertEqual(result, ["applibs: recorded v0.2.1"])
        self.assertEqual(elapsed, 20)

    def test_a_failed_read_is_retried(self):
        result, _, err = self.run_wait([OSError("rate limited"), pins(applibs="v0.2.1")])
        self.assertEqual(result, ["applibs: recorded v0.2.1"])
        self.assertIn("rate limited", err)

    def test_times_out_naming_what_is_pinned(self):
        with self.assertRaises(TimeoutError) as caught:
            self.run_wait([pins()] * 10, timeout=30)
        message = str(caught.exception)
        self.assertIn("applibs (it pins v0.2.0)", message)
        self.assertIn("actions/workflows/publish.yml", message)

    def test_times_out_when_never_read(self):
        with self.assertRaisesRegex(TimeoutError, "never read"):
            self.run_wait([OSError("down")] * 10, timeout=30)

    def test_waits_for_every_profile(self):
        both = pins(applibs="v0.2.1")
        both["more"] = {"repository": APPS, "ref": "v0.2.0"}
        done = pins(applibs="v0.2.1")
        done["more"] = {"repository": APPS, "ref": "v0.2.1"}
        result, elapsed, _ = self.run_wait([both, done], profiles=("applibs", "more"))
        self.assertEqual(result, ["applibs: recorded v0.2.1", "more: recorded v0.2.1"])
        self.assertEqual(elapsed, 10)

    def test_a_refusal_stops_at_once(self):
        with self.assertRaises(confirm.Refused):
            self.run_wait([pins()], profiles=("nothing",))


class MainTest(unittest.TestCase):
    def test_no_profile(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            confirm.main(["--repository", APPS, "--ref", "v0.2.1", "--profiles", " , "])


if __name__ == "__main__":
    unittest.main()

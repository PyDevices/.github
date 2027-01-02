# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Exercise release checks without waiting for publication or contacting an API."""

import unittest
from unittest.mock import patch

from scripts import verify_release

DIGEST = "a" * 64
WHEEL = "example-1.2.3-py3-none-any.whl"


class VerifyReleaseTests(unittest.TestCase):
    def test_pypi_retries_only_the_distribution_still_propagating(self):
        def response(url, label, **kwargs):
            name = url.split("/")[-3]
            if name == "second" and read_json.call_count == 2:
                raise verify_release.Pending(f"{label}: missing (HTTP 404)")
            return {"urls": [{"filename": f"{name}-1.2.3.tar.gz", "digests": {"sha256": DIGEST}}]}

        with (
            patch.object(verify_release, "read_json", side_effect=response) as read_json,
            patch.object(verify_release.time, "sleep") as sleep,
        ):
            result = verify_release.wait_for_pypi(["first", "second"], "1.2.3")
        self.assertEqual(result, {"first-1.2.3.tar.gz": DIGEST, "second-1.2.3.tar.gz": DIGEST})
        self.assertEqual(read_json.call_count, 3)
        sleep.assert_called_once_with(15)

    def test_github_checks_a_wheel_on_the_second_page(self):
        release = {"draft": False, "tag_name": "v1.2.3", "id": 123}
        notes = [{"name": f"note-{i}.txt", "state": "uploaded"} for i in range(100)]
        wheel = {"name": WHEEL, "state": "uploaded", "digest": f"sha256:{DIGEST}"}
        with patch.object(verify_release, "read_json", side_effect=[release, notes, [wheel]]) as read_json:
            verify_release.verify_github("owner/repo", "v1.2.3", ["*.whl"], {WHEEL: DIGEST})
        self.assertTrue(read_json.call_args.args[0].endswith("&page=2"))

    def test_github_names_missing_and_mismatched_assets(self):
        release = {"draft": False, "tag_name": "v1.2.3", "id": 123}
        wheel = {"name": WHEEL, "state": "uploaded", "digest": f"sha256:{DIGEST}"}
        cases = [
            (["*.tar.gz"], {WHEEL: DIGEST}, r"missing uploaded asset matching '\*\.tar\.gz'"),
            ([], {}, r"example-1\.2\.3-py3-none-any\.whl is missing on PyPI"),
            ([], {WHEEL: "b" * 64}, r"SHA-256 differs for example-1\.2\.3-py3-none-any\.whl"),
        ]
        for patterns, digests, message in cases:
            with (
                self.subTest(message=message),
                patch.object(verify_release, "read_json", side_effect=[release, [wheel]]),
                self.assertRaisesRegex(verify_release.VerificationError, message),
            ):
                verify_release.verify_github("owner/repo", "v1.2.3", patterns, digests)

    def test_github_reads_pypi_again_while_a_wheel_is_absent(self):
        release = {"draft": False, "tag_name": "v1.2.3", "id": 123}
        wheel = {"name": WHEEL, "state": "uploaded", "digest": f"sha256:{DIGEST}"}
        answers = iter([{}, {WHEEL: DIGEST}])
        with (
            patch.object(verify_release, "read_json", side_effect=[release, [wheel]]),
            patch.object(verify_release.time, "sleep") as sleep,
        ):
            verify_release.verify_github("owner/repo", "v1.2.3", [], {},
                                         refresh=lambda: next(answers))
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10])

    def test_github_calls_a_wheel_missing_when_pypi_never_lists_it(self):
        release = {"draft": False, "tag_name": "v1.2.3", "id": 123}
        wheel = {"name": WHEEL, "state": "uploaded", "digest": f"sha256:{DIGEST}"}
        clock = iter(range(0, 10_000, 100))
        with (
            patch.object(verify_release, "read_json", side_effect=[release, [wheel]]),
            patch.object(verify_release.time, "sleep"),
            patch.object(verify_release.time, "monotonic", side_effect=lambda: next(clock)),
            self.assertRaisesRegex(verify_release.VerificationError, r"is missing on PyPI"),
        ):
            verify_release.verify_github("owner/repo", "v1.2.3", [], {}, refresh=dict)

"""Check wave resource accounting on GNU time fixtures."""

import json
from pathlib import Path
import tempfile
import unittest

from kb.wave_metrics import summarize


SUCCESS = "elapsed_s=1.5 cpu_user_s=2.0 cpu_sys_s=0.25 max_rss_kib=64 exit=0\n"
FAILURE = "Command exited with non-zero status 2\n" + SUCCESS.replace("exit=0", "exit=2")


class WaveMetricsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, name, content):
        path = self.root / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_sums_resources_and_takes_peak_across_files(self):
        first = self.write("first.time", SUCCESS)
        second = self.write("second.time", SUCCESS.replace("64", "96"))
        self.assertEqual(
            summarize(iter((first, second))),
            dict(files=2, measured=2, failed=0, elapsed_s=3.0, cpu_s=4.5,
                 max_rss_kib=96, missing=0, duplicates=0),
        )

    def test_one_file_can_record_multiple_attempts_including_failure(self):
        path = self.write("attempts.time", SUCCESS + "\n" + FAILURE + FAILURE)
        self.assertEqual(
            summarize([path]),
            dict(files=1, measured=3, failed=2, elapsed_s=4.5, cpu_s=6.75,
                 max_rss_kib=64, missing=0, duplicates=0),
        )

    def test_repeated_paths_symlinks_and_hard_links_contribute_once(self):
        path = self.write("attempt.time", SUCCESS)
        symlink = self.root / "symlink"
        symlink.symlink_to(path)
        hardlink = self.root / "hardlink"
        hardlink.hardlink_to(path)
        result = summarize([path, symlink, hardlink, path])
        self.assertEqual((result["files"], result["measured"], result["duplicates"]), (1, 1, 3))
        self.assertEqual(result["elapsed_s"], 1.5)

    def test_missing_measurements_leave_observed_totals_available(self):
        missing = self.root / "missing.time"
        path = self.write("observed.time", SUCCESS)
        result = summarize([missing, path, missing])
        self.assertEqual(
            result,
            dict(files=2, measured=1, failed=0, elapsed_s=1.5, cpu_s=2.25,
                 max_rss_kib=64, missing=1, duplicates=1),
        )
        self.assertNotIn(str(self.root), json.dumps(result, allow_nan=False))

    def test_empty_input_and_absent_file_have_unknown_resource_values(self):
        for inputs, missing in (([], 0), ([self.root / "absent"], 1)):
            with self.subTest(inputs=inputs):
                self.assertEqual(
                    summarize(inputs),
                    dict(files=missing, measured=0, failed=0, elapsed_s=None, cpu_s=None,
                         max_rss_kib=None, missing=missing, duplicates=0),
                )

    def test_zero_values_are_observed(self):
        path = self.write("zero.time", "elapsed_s=0 cpu_user_s=0 cpu_sys_s=0 max_rss_kib=0 exit=0\n")
        result = summarize([path])
        self.assertEqual((result["elapsed_s"], result["cpu_s"], result["max_rss_kib"]), (0, 0, 0))

    def test_refuses_unrecognized_incomplete_or_duplicate_fields(self):
        for content in (
            "",
            "not a timing sample",
            SUCCESS.replace("max_rss_kib=64 ", ""),
            SUCCESS.rstrip() + " exit=2",
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                summarize([self.write("bad.time", content)])

    def test_refuses_negative_nonfinite_or_overflowing_values(self):
        for content in (
            SUCCESS.replace("elapsed_s=1.5", "elapsed_s=-1"),
            SUCCESS.replace("cpu_user_s=2.0", "cpu_user_s=NaN"),
            SUCCESS.replace("cpu_sys_s=0.25", "cpu_sys_s=1e400"),
            SUCCESS.replace("max_rss_kib=64", "max_rss_kib=-64"),
            SUCCESS.replace("elapsed_s=1.5", "elapsed_s=1e308") * 2,
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                summarize([self.write("bad-value.time", content)])

    def test_refuses_inconsistent_exit_status_or_orphan_diagnostic(self):
        for content in (
            FAILURE.replace("exit=2", "exit=0"),
            SUCCESS.replace("exit=0", "exit=256"),
            "Command exited with non-zero status 2\n",
            FAILURE.replace("exit=2", "exit=-2"),
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                summarize([self.write("bad-status.time", content)])

    def test_refuses_a_directory(self):
        with self.assertRaisesRegex(ValueError, "regular timing file"):
            summarize([self.root])

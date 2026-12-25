"""Tests of the action inventory of kb/extract.py: the report of a source list before extraction."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import acquire  # noqa: E402
import extract  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def folder_state(folder):
    """Sorted (relative path, bytes, st_mtime_ns) of each file under folder."""
    return sorted((str(path.relative_to(folder)), path.read_bytes(), path.stat().st_mtime_ns)
                  for path in Path(folder).rglob("*") if path.is_file())


class InventoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        src = self.base / "src"
        src.mkdir()
        (src / "a.html").write_text("<html><body><p>Text</p></body></html>", encoding="utf-8")
        (src / "empty.md").write_bytes(b"")
        (src / "tool.java").write_text("class Tool {}\n", encoding="utf-8")
        (src / "same1.md").write_text("# Same\n\nBody.\n", encoding="utf-8")
        (src / "same2.md").write_text("# Same\n\nBody.\n", encoding="utf-8")
        (src / "orphan.txt").write_text("No entry names this file.\n", encoding="utf-8")
        (src / "nodb.sqlite3").write_bytes(b"not a database")
        (src / "scan.pdf").write_bytes((FIXTURES / "image_only.pdf").read_bytes())
        (self.base / "kb").mkdir()
        (self.base / "kb" / "checks.json").write_text("{}", encoding="utf-8")
        self.listing = self.base / "kb" / "sources.jsonl"
        acquire.write_source_list(self.listing, [
            dict(id="a", path="../src/a.html"), dict(id="empty", path="../src/empty.md"),
            dict(id="java", path="../src/tool.java"), dict(id="same1", path="../src/same1.md"),
            dict(id="same2", path="../src/same2.md"), dict(id="nodb", path="../src/nodb.sqlite3"),
            dict(id="scan", path="../src/scan.pdf"), dict(id="gone", path="../src/gone.md")])
        self.before = folder_state(self.base)
        self.report = extract.inventory(self.listing)

    def test_counts_and_classes(self):
        report = self.report
        self.assertEqual(report["entries"], 8)
        self.assertEqual(report["classes"]["docling"]["count"], 4)
        self.assertEqual(report["classes"]["unsupported"]["count"], 2)
        self.assertNotIn("structured", report["classes"])
        self.assertEqual(report["classes"]["docling"]["bytes"],
                         sum((self.base / "src" / name).stat().st_size
                             for name in ("a.html", "same1.md", "same2.md", "scan.pdf")))

    def test_unsupported_entries(self):
        reasons = {entry["id"]: entry["reason"] for entry in self.report["unsupported"]}
        self.assertEqual(set(reasons), {"java", "nodb"})
        self.assertEqual(reasons["nodb"], "no SQLite header")
        self.assertIn(".java", reasons["java"])

    def test_invalid_entries(self):
        reasons = {entry["id"]: entry["reason"] for entry in self.report["invalid"]}
        self.assertEqual(reasons, {"empty": "empty file", "gone": "file missing"})

    def test_invalid_mark_and_unreadable_entry_do_not_stop_the_report(self):
        entries = acquire.read_source_list(self.listing)
        entries.append(dict(id="marked", path="../src/marked.md", status=acquire.INVALID_SOURCE, reason="HTTP 404"))
        entries.append(dict(id="broken", path="../src/broken.pdf"))
        (self.base / "src" / "broken.pdf").write_bytes(b"not a pdf")
        acquire.write_source_list(self.listing, entries)
        report = extract.inventory(self.listing)
        reasons = {entry["id"]: entry["reason"] for entry in report["invalid"]}
        self.assertEqual(reasons["marked"], "HTTP 404")
        self.assertTrue(reasons["broken"].startswith("read failed:"))
        self.assertEqual(report["entries"], 10)
        self.assertEqual(report["classes"]["docling"]["count"], 4)

    def test_duplicates(self):
        self.assertEqual([entry["ids"] for entry in self.report["duplicates"]], [["same1", "same2"]])
        self.assertEqual(len(self.report["duplicates"][0]["sha256"]), 64)

    def test_pdf_pages(self):
        self.assertEqual(self.report["pdf_pages"], len(extract.pdf_page_sizes(self.base / "src" / "scan.pdf")))
        self.assertGreater(self.report["pdf_pages"], 0)

    def test_unnamed_files(self):
        self.assertEqual(self.report["unnamed_files"], {"count": 1, "paths": ["orphan.txt"]})

    def test_sources_option_sets_the_walked_folder(self):
        report = extract.inventory(self.listing, self.base / "kb")
        self.assertEqual(report["unnamed_files"], {"count": 1, "paths": ["checks.json"]})

    def test_invalid_sibling_keeps_scan_under_valid_root(self):
        entries = acquire.read_source_list(self.listing)
        entries.append(dict(id='bad', path='../other/missing', status=acquire.INVALID_SOURCE))
        acquire.write_source_list(self.listing, entries)
        report = extract.inventory(self.listing)
        self.assertEqual(report['unnamed_files']['paths'], ['orphan.txt'])
        self.assertEqual(report['scan']['roots'], [str(self.base / 'src')])

    def test_separate_roots_and_duplicate_path(self):
        entries = acquire.read_source_list(self.listing)
        entries += [dict(id='alias',path='../src/scan.pdf'), dict(id='second',path='checks.json')]
        acquire.write_source_list(self.listing, entries)
        (self.base / 'private.txt').write_text('outside')
        result = extract.inventory(self.listing)
        self.assertEqual(result['entries'],10)
        self.assertEqual(result['distinct_files'],7)
        self.assertEqual(result['pdf_pages'],self.report['pdf_pages'])
        self.assertEqual(result['unnamed_files']['paths'],[str(self.base / 'src/orphan.txt')])
        self.assertEqual(result['scan']['roots'],[str(self.base / 'kb'),str(self.base / 'src')])

    def test_missing_and_empty_inputs(self):
        empty = self.base / 'empty'
        empty.mkdir()
        for path, folder in [(self.base/'absent',empty), (self.listing,self.base/'absent')]:
            report = extract.inventory(path, folder)
            self.assertFalse(report['scan']['complete'])
            self.assertIn('absent', report['scan']['errors'][0]['path'])
            self.assertIsNone(report['unnamed_files']['count'])
        self.assertIsNone(extract.inventory(self.base/'absent')['entries'])
        self.assertEqual(extract.inventory(self.listing,empty)['unnamed_files']['count'],0)
        acquire.write_source_list(self.listing, [])
        self.assertFalse(extract.inventory(self.listing)['scan']['complete'])

    def test_unreadable_subtree_retains_readable_files(self):
        from unittest.mock import patch
        denied = self.base / 'src' / 'blocked'
        denied.mkdir()
        original = extract.os.scandir

        def scandir(path):
            if path == str(denied):
                raise PermissionError(13, 'denied', str(denied))
            return original(path)
        with patch.object(extract.os, 'scandir', scandir):
            result = extract.inventory(self.listing)
        self.assertFalse(result['scan']['complete'])
        self.assertEqual(result['scan']['errors'][0]['path'],str(denied))
        self.assertEqual(result['unnamed_files']['paths'],['orphan.txt'])

    def test_bad_path_types_allow_other_inputs(self):
        entries = acquire.read_source_list(self.listing)
        acquire.write_source_list(self.listing, entries + [dict(id="list",path=["file"]),
                                                         dict(id="nul",path="bad\x00file")])
        report = extract.inventory(self.listing)
        self.assertEqual([item["id"] for item in report["invalid"]][-2:],["list","nul"])
        self.assertEqual(report["classes"],self.report["classes"])

    def test_folder_is_unchanged(self):
        self.assertEqual(folder_state(self.base), self.before)
        self.assertFalse((self.base / "out").exists())

    def test_command_prints_one_json_object_and_needs_no_out(self):
        run = subprocess.run([sys.executable, "-B", str(ROOT / "kb" / "extract.py"), "inventory",
                              "--source-list", str(self.listing)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), self.report)
        self.assertEqual(folder_state(self.base), self.before)

    def test_other_action_still_needs_out(self):
        run = subprocess.run([sys.executable, "-B", str(ROOT / "kb" / "extract.py"), "extract",
                              "--source-list", str(self.listing)], capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("--out", run.stderr)


if __name__ == "__main__":
    unittest.main()

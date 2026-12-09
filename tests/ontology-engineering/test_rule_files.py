"""Checks file of the ontology KB: kb/ontology-engineering/checks.json over the generic file kb/checks.json."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "kb"))
import ontology  # noqa: E402

FOLDER = ROOT / "kb"


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.checks = json.loads((FOLDER / "checks.json").read_text())

    def test_options_read(self):
        path = FOLDER / "ontology-engineering" / "checks.json"
        self.assertEqual(ontology.passages.checks_option(path, json.loads(path.read_text()), "as_of"), "2026-12-09")

    def test_the_kb_file_overrides_the_generic_file(self):
        passages = ontology.passages
        kb_path = FOLDER / "ontology-engineering" / "checks.json"
        kb = json.loads(kb_path.read_text())
        self.assertEqual(sorted(self.checks), ["checks", "oops_catalogue", "oops_not_detectable", "support", "terms"])
        self.assertEqual(sorted(kb), ["as_of", "cq", "declaration", "upper"])
        self.assertEqual(passages.read_checks(kb_path), (kb_path.resolve(), {**self.checks, **kb}))
        self.assertEqual(passages.kb_checks(FOLDER / "ontology-engineering" / "ontology.sqlite3"), kb_path.resolve())
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "checks.json"
            other.write_text(json.dumps(dict(as_of="2026-01-01", terms=dict(min_count=7))))
            path, merged = passages.read_checks(other)
            self.assertEqual(path, other.resolve())
            self.assertEqual((merged["terms"], merged["support"], merged["as_of"]),
                             (dict(min_count=7), self.checks["support"], "2026-01-01"))
            self.assertEqual(merged["checks"], self.checks["checks"])
            passages.use_checks(other)
            try:
                values, record = passages.check_options(dict(as_of=None, min_count=None, min_words=None))
            finally:
                passages.use_checks(None)
            self.assertEqual(values, dict(as_of="2026-01-01", min_count=7, min_words=25))
            self.assertEqual((record["status"], record["checks_file"]), ("STANDARD", str(other.resolve())))
        self.assertEqual(passages.read_checks(), (passages.CHECKS_FILE, self.checks))
        self.assertIsNone(passages.checks_as_of())


if __name__ == "__main__":
    unittest.main()

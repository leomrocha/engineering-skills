"""Rule files of the ontology KB: kb/ontology-engineering/checks.json over the generic file kb/checks.json, and the
triage rules of kb/ontology-engineering/triage_rules.json with the generic rules of kb/triage_rules.json."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "kb"))
import ontology  # noqa: E402
import triage  # noqa: E402

FOLDER = ROOT / "kb"


def candidate(normalized, noise=None):
    return dict(document_id="D", normalized=normalized, language="en", method="statistical", occurrences=1,
                passage_id=None, noise=noise)


class TriageRulesTest(unittest.TestCase):
    """The rules of kb/ontology-engineering/triage_rules.json come before the generic rules of kb/triage_rules.json.
    The database file of the KB folder stays closed: triage.read_rule_set takes only its folder."""

    def setUp(self):
        self.kb_file = FOLDER / "ontology-engineering" / "triage_rules.json"
        self.rules = triage.read_rule_set(FOLDER / "ontology-engineering" / "ontology.sqlite3")

    def test_the_rule_files(self):
        self.assertEqual(self.rules["file"], str(self.kb_file.resolve()))
        self.assertEqual(self.rules["generic_file"], str((FOLDER / "triage_rules.json").resolve()))
        self.assertEqual([r["triage_rule_id"] for r in self.rules["rules"]],
                         ["tr-oe-url", "tr-oe-ident-2", "url", "ident", "prefix", "name"])

    def test_each_rule_acts_only_on_the_candidates_that_it_decides(self):
        rows = [candidate("example.org", noise="url"), candidate("rdf", noise="identifier_part"),
                candidate("prefix declaration"), candidate("creator name"), candidate("ontology")]
        decided = {row["normalized"]: (triage.first_rule(self.rules["rules"], row) or {}).get("triage_rule_id")
                   for row in rows}
        self.assertEqual(decided, {"example.org": "tr-oe-url", "rdf": "tr-oe-ident-2", "prefix declaration": "prefix",
                                   "creator name": "name", "ontology": None})
        self.assertEqual(triage.rule_strings(self.rules["rules"], rows),
                         {"tr-oe-url": {"example.org"}, "tr-oe-ident-2": {"rdf"}, "url": set(), "ident": set(),
                          "prefix": {"prefix declaration"}, "name": {"creator name"}})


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

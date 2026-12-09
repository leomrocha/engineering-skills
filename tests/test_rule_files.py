import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kb"))
import ontology  # noqa: E402
import skillcheck  # noqa: E402
import triage  # noqa: E402

FOLDER = ROOT / "kb" / "ontology-creation"


def candidate(normalized, noise=None, method="statistical", occurrences=1):
    return dict(document_id="D", normalized=normalized, language="en", method=method, occurrences=occurrences,
                passage_id=None, noise=noise)


class TriageRulesTest(unittest.TestCase):
    def setUp(self):
        self.rules = triage.read_rules(FOLDER / "triage_rules.json")["rules"]

    def decide(self, row):
        for rule in self.rules:
            if triage.matches(rule["test"], row):
                return rule["triage_rule_id"]
        return None

    def test_file_is_valid(self):
        self.assertEqual([r["triage_rule_id"] for r in self.rules], ["url", "ident", "prefix", "name"])

    def test_noise_rules(self):
        self.assertEqual(self.decide(candidate("example.org", noise="url")), "url")
        self.assertEqual(self.decide(candidate("rdf", noise="identifier_part")), "ident")
        self.assertIsNone(self.decide(candidate("ontology")))

    def test_word_rules(self):
        self.assertEqual(self.decide(candidate("prefix declaration")), "prefix")
        self.assertEqual(self.decide(candidate("editor note")), "name")
        self.assertIsNone(self.decide(candidate("class expression")))


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.checks = json.loads((FOLDER / "checks.json").read_text())

    def test_options_read(self):
        path = FOLDER / "checks.json"
        self.assertEqual(ontology.passages.checks_option(path, self.checks, "as_of"), "2026-12-09")

    def test_gate_checks_name_gate_sets(self):
        names = {c["id"] for c in self.checks["checks"]}
        for name in ontology.SOURCE_STRUCTURE:
            self.assertIn(f"source.structure.{name}", names)
        for name in ontology.DERIVED_STRUCTURE:
            self.assertIn(f"derived.structure.{name}", names)

    def test_oops_ids_in_catalogue(self):
        oops = [c for c in self.checks["checks"] if c["kind"] == "oops"]
        ids = [c["pitfall"] for c in oops]
        self.assertEqual(len(ids), len(set(ids)))
        for pid in ids + list(self.checks["oops_not_detectable"]):
            self.assertRegex(pid, r"^P(0[1-9]|[1-3][0-9]|4[01])$")
        self.assertFalse(set(ids) & set(self.checks["oops_not_detectable"]))
        self.assertEqual(len(ids) + len(self.checks["oops_not_detectable"]), 41)

    def test_oops_sql_runs(self):
        db = sqlite3.connect(":memory:")
        for name in ("schema.sql", "ontology.sql"):
            db.executescript((ROOT / "kb" / name).read_text())
        ontology.use_as_of(db, "2026-12-09")
        db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:A','class')")
        for check in self.checks["checks"]:
            if check["kind"] == "oops":
                db.execute(check["sql"]).fetchall()


class SkillcheckTest(unittest.TestCase):
    def test_findings(self):
        text = ("Run `kb/ontology.py gate --nothing`. Run `kb/ontology.py bogus`. Run `kb/nofile.py x`. "
                "Query the view `entity_label` and the table `meaning` and the table `kb_meaning`. "
                "Run `kb/ontology.py COMMAND`.")
        found = skillcheck.check_text(text)
        self.assertEqual(found, [("command", "kb/ontology.py bogus"), ("module", "kb/nofile.py"),
                                 ("option", "kb/ontology.py --nothing"), ("table", "meaning")])

    def test_no_finding(self):
        self.assertEqual(skillcheck.check_text("Run `kb/ontology.py gate` and read the view `entity_label`."), [])


if __name__ == "__main__":
    unittest.main()

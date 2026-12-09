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

FOLDER = ROOT / "kb"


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
        self.assertEqual(self.decide(candidate("creator name")), "name")
        self.assertIsNone(self.decide(candidate("editor note")))
        self.assertIsNone(self.decide(candidate("class expression")))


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

    def test_gate_checks_name_gate_sets(self):
        names = {c["id"] for c in self.checks["checks"]}
        for name in ontology.SOURCE_STRUCTURE:
            self.assertIn(f"source.structure.{name}", names)
        for name in ontology.DERIVED_STRUCTURE:
            self.assertIn(f"derived.structure.{name}", names)

    def test_no_path_to_local_work_folders(self):
        text = (FOLDER / "checks.json").read_text()
        for word in ("_local", "tmp/", '"db"'):
            self.assertNotIn(word, text)
        self.assertEqual(self.checks["oops_catalogue"], "kb/ontology-engineering/oops_catalogue.json")

    def test_class_without_superclass_is_open_work(self):
        entry = next(c for c in self.checks["checks"] if c["id"] == "source.structure.class_without_superclass")
        self.assertEqual(entry["kind"], "open_work")
        self.assertNotIn("class_without_superclass", ontology.SOURCE_STRUCTURE)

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

    def test_oops_sql_finds_matching_rows(self):
        db = sqlite3.connect(":memory:")
        for name in ("schema.sql", "ontology.sql"):
            db.executescript((ROOT / "kb" / name).read_text())
        ontology.use_as_of(db, "2026-12-09")
        db.execute("INSERT INTO source_document VALUES('D1','test','Sample')")
        db.execute("INSERT INTO document_edition VALUES('E1','D1','1','file','file:sample')")
        db.execute("INSERT INTO document_section VALUES('S1','E1','file')")
        db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('P1','S1','sample:1')")
        for entity, kind in (("ex:A", "class"), ("ex:B", "class"), ("ex:p", "object_property"),
                             ("ex:q", "object_property"), ("ex:s", "object_property"), ("ex:CamelCase", "class"),
                             ("ex:snake_case", "class"), ("http://other.example/with-hyphen", "class")):
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,?)", (entity, kind))
        facts = (("ex:A", "owl:equivalentClass", "ex:B"), ("ex:p", "owl:inverseOf", "ex:s"),
                 ("ex:s", "rdf:type", "owl:SymmetricProperty"), ("ex:A", "rdf:type", "ex:Untyped"),
                 ("ex:B", "rdf:type", "owl:Restriction"),
                 ("http://other.example/X", "owl:equivalentClass", "http://third.example/Y"))
        for n, (subject, predicate, obj) in enumerate(facts):
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES(?,?,?,?,'entity','asserted','P1')", (f"f{n}", subject, predicate, obj))
        checks = {c["pitfall"]: c["sql"] for c in self.checks["checks"] if c["kind"] == "oops"}

        def rows(pitfall):
            return db.execute(checks[pitfall]).fetchall()
        self.assertEqual(rows("P02"), [("ex:A", "ex:B")])
        self.assertEqual(sorted(r[0] for r in rows("P13")), ["ex:q"])
        self.assertEqual([r[1:] for r in rows("P26")], [("ex:p", "ex:s")])
        self.assertEqual([r[0] for r in rows("P34")], ["ex:Untyped"])
        self.assertEqual(rows("P22"), [("class", 3)])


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

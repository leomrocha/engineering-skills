import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "kb"))
sys.path.insert(0, str(ROOT / "tests"))
import ontology  # noqa: E402
import skillcheck  # noqa: E402
import triage  # noqa: E402
from test_ontology import AS_OF, new_db  # noqa: E402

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

    def test_a_candidate_without_a_count_meets_no_count_condition(self):
        for count, met in ((3, True), (4, False), (None, False)):
            self.assertIs(triage.matches(dict(max_occurrences=3), dict(candidate("ontology"), occurrences=count)), met)

    def test_word_rules(self):
        self.assertEqual(self.decide(candidate("prefix declaration")), "prefix")
        self.assertEqual(self.decide(candidate("creator name")), "name")
        self.assertIsNone(self.decide(candidate("editor note")))
        self.assertIsNone(self.decide(candidate("class expression")))


class RuleSetTest(unittest.TestCase):
    """Generic rules alone and generic rules with the rules of a knowledge base folder, with fixture rule files and a
    fixture database (triage.read_rule_set)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.generic = [dict(triage_rule_id="g-url", test=dict(noise=["url"]), decision="not_a_term", reason="URL part."),
                        dict(triage_rule_id="g-prefix", test=dict(prefix=["prefix "]), decision="not_a_term",
                             reason="Part of a prefix declaration.")]
        (self.folder / "generic.json").write_text(json.dumps(dict(rules=self.generic)))
        self.patch = triage.RULES_FILE
        triage.RULES_FILE = (self.folder / "generic.json").resolve()
        self.addCleanup(setattr, triage, "RULES_FILE", self.patch)
        self.db_path = self.folder / "kb.sqlite3"

    def candidates(self, db):
        document = db.execute("SELECT document_id FROM source_document ORDER BY 1").fetchone()[0]
        ontology.load(db, dict(candidates=[dict(document_id=document, term="www example", language="en",
                                                method="statistical", noise="url"),
                                           dict(document_id=document, term="prefix ex", language="en",
                                                method="statistical", noise=None),
                                           dict(document_id=document, term="pump", language="en",
                                                method="statistical", noise=None)]))

    def test_generic_rules_alone(self):
        rules = triage.read_rule_set(self.db_path)
        self.assertEqual((rules["file"], rules["sha256"]), (None, None))
        self.assertEqual(rules["generic_file"], str(triage.RULES_FILE))
        self.assertEqual(rules["rules"], self.generic)
        self.assertEqual(triage.first_rule(rules["rules"], candidate("example.org", noise="url"))["triage_rule_id"],
                         "g-url")
        self.assertEqual(triage.first_rule(rules["rules"], candidate("prefix ex"))["triage_rule_id"], "g-prefix")
        self.assertIsNone(triage.first_rule(rules["rules"], candidate("pump")))
        db = new_db()
        self.candidates(db)
        self.assertEqual(triage.rule_strings(rules["rules"], triage.candidates(db)),
                         {"g-url": {"www example"}, "g-prefix": {"prefix ex"}})
        self.assertEqual(triage.apply(db, rules["rules"]), dict(inserted={}, skipped=["g-url", "g-prefix"]))

    def test_rules_of_the_knowledge_base_come_before_the_generic_rules(self):
        kb_rule = dict(triage_rule_id="kb-url", test=dict(noise=["url"]), decision="not_a_term", reason="URL part.",
                       sample=dict(seed="s", size=1, terms=0, checked_on=AS_OF))
        (self.folder / "triage_rules.json").write_text(json.dumps(dict(rules=[kb_rule])))
        rules = triage.read_rule_set(self.db_path)
        self.assertEqual(rules["file"], str((self.folder / "triage_rules.json").resolve()))
        self.assertEqual([r["triage_rule_id"] for r in rules["rules"]], ["kb-url", "g-url", "g-prefix"])
        db = new_db()
        self.candidates(db)
        # Each rule acts only on the candidates that it decides: rule kb-url takes the URL candidate, the generic rule
        # g-url gets no string, and the generic rule g-prefix keeps its candidate.
        self.assertEqual(triage.rule_strings(rules["rules"], triage.candidates(db)),
                         {"kb-url": {"www example"}, "g-url": set(), "g-prefix": {"prefix ex"}})
        self.assertEqual(triage.unchecked(db, rules["rules"]), [["g-prefix", None, None, 1]])
        self.assertEqual(triage.sample(db, rules["rules"], "kb-url", 5, "s")["sample"], ["www example"])
        self.assertEqual(triage.apply(db, rules["rules"]), dict(inserted={"kb-url": 1}, skipped=["g-prefix"]))
        self.assertEqual(db.execute("SELECT normalized FROM tmp_build_form_decision").fetchall(), [("www example",)])
        # The command closure applies the same rules: the rule decision needs no review.
        report = ontology.closure(db, rules["rules"])
        self.assertEqual(report["decision_without_review"]["count"], 0)
        self.assertEqual(report["triage_rule_unchecked"]["items"], [["g-prefix", None, None, 1]])

    def test_a_first_rule_without_a_sample_writes_no_decision_for_a_later_sampled_rule(self):
        sampled = [dict(self.generic[0], sample=dict(seed="s", size=1, terms=0, checked_on=AS_OF)), self.generic[1]]
        (self.folder / "generic.json").write_text(json.dumps(dict(rules=sampled)))
        kb_rule = dict(triage_rule_id="kb-url", test=dict(noise=["url"]), decision="not_a_term", reason="URL part.")
        (self.folder / "triage_rules.json").write_text(json.dumps(dict(rules=[kb_rule])))
        rules = triage.read_rule_set(self.db_path)
        self.assertEqual([r["triage_rule_id"] for r in rules["rules"]], ["kb-url", "g-url", "g-prefix"])
        db = new_db()
        self.candidates(db)
        # Rule kb-url matches the URL candidate first and has no sample. Rule g-url has a valid sample and matches the
        # same candidate, but rule g-url decides no candidate. No rule writes a decision for the URL candidate.
        self.assertEqual(triage.unchecked(db, rules["rules"]), [["kb-url", None, None, 1], ["g-prefix", None, None, 1]])
        self.assertEqual(triage.apply(db, rules["rules"]), dict(inserted={}, skipped=["kb-url", "g-prefix"]))
        self.assertEqual(db.execute("SELECT count(*) FROM tmp_build_form_decision").fetchone(), (0,))

    def test_a_rule_id_occurs_once_in_the_two_files(self):
        same = dict(self.generic[0], test=dict(prefix=["http"]))
        (self.folder / "triage_rules.json").write_text(json.dumps(dict(rules=[same])))
        with self.assertRaisesRegex(ValueError, "g-url occurs twice"):
            triage.read_rule_set(self.db_path)

    def test_the_option_rules_gives_another_file_of_the_knowledge_base(self):
        other = self.folder / "other.json"
        other.write_text(json.dumps(dict(rules=[dict(triage_rule_id="kb-x", test=dict(prefix=["x "]),
                                                     decision="not_a_term", reason="x")])))
        rules = triage.read_rule_set(self.db_path, other)
        self.assertEqual(rules["file"], str(other.resolve()))
        self.assertEqual([r["triage_rule_id"] for r in rules["rules"]], ["kb-x", "g-url", "g-prefix"])
        # The generic rule file given as the file of the knowledge base gives the generic rules once.
        self.assertEqual(triage.read_rule_set(self.db_path, triage.RULES_FILE)["rules"], self.generic)

    def test_the_fixture_of_the_folder_gives_the_samples_of_the_generic_rules(self):
        fixture = dict(fixtures=[
            dict(triage_rule_id="g-url", checked_on=AS_OF, strings=[dict(normalized="www example", noise="url")],
                 terms=[dict(normalized="url")]),
            dict(triage_rule_id="g-prefix", checked_on=AS_OF, strings=[dict(normalized="prefix ex")],
                 terms=[dict(normalized="prefix declaration")])])
        (self.folder / triage.FIXTURE_NAME).write_text(json.dumps(fixture))
        rules = triage.read_rule_set(self.db_path)
        self.assertEqual(rules["fixture_file"], str((self.folder / triage.FIXTURE_NAME).resolve()))
        # Rule g-url decides its string and leaves the term url. Rule g-prefix decides the term prefix declaration.
        self.assertEqual({r["triage_rule_id"]: r["sample"] for r in rules["rules"]},
                         {"g-url": dict(seed=triage.FIXTURE_NAME, size=1, terms=0, checked_on=AS_OF),
                          "g-prefix": dict(seed=triage.FIXTURE_NAME, size=2, terms=1, checked_on=AS_OF)})
        db = new_db()
        self.candidates(db)
        # The sample of rule g-url is valid. The sample of rule g-prefix holds a term: the check lists the rule.
        self.assertEqual(triage.unchecked(db, rules["rules"]), [["g-prefix", 2, 1, 1]])
        self.assertEqual(ontology.closure(db, rules["rules"])["triage_rule_unchecked"]["items"],
                         [["g-prefix", 2, 1, 1]])
        (self.folder / triage.FIXTURE_NAME).write_text(json.dumps(dict(fixtures=[dict(triage_rule_id="g-url")])))
        with self.assertRaisesRegex(ValueError, "an entry needs the keys"):
            triage.read_rule_set(self.db_path)


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.checks = json.loads((FOLDER / "checks.json").read_text())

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

    def test_provenance_document_of_the_oops_catalogue_is_in_the_kb_folder(self):
        # The catalogue of the OOPS! (OntOlogy Pitfall Scanner) pitfalls and its provenance document live in the
        # folder of the knowledge base, not in the generic folder kb/.
        header = json.loads((ROOT / self.checks["oops_catalogue"]).read_text())["header"]
        self.assertEqual(header["provenance_document"], "kb/ontology-engineering/OOPS-PROVENANCE.md")
        self.assertIn(header["provenance_document"], header["description"])
        self.assertTrue((ROOT / header["provenance_document"]).is_file())
        self.assertFalse((FOLDER / "OOPS-PROVENANCE.md").exists())

    def test_a_gap_of_the_class_tree_is_open_work(self):
        for name in ("class_without_superclass", "class_outside_upper"):
            entry = next(c for c in self.checks["checks"] if c["id"] == f"source.structure.{name}")
            self.assertEqual(entry["kind"], "open_work")
            self.assertNotIn(name, ontology.SOURCE_STRUCTURE)
            self.assertIn(name, ontology.OPEN_WORK)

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
        found = {check["id"]: len(db.execute(check["sql"]).fetchall()) for check in self.checks["checks"] if check["kind"] == "oops"}
        # The class has no relation and no label. No other pitfall concerns it.
        self.assertEqual({ident: count for ident, count in found.items() if count}, {"oops.P04": 1, "oops.P08": 1})

    def test_a_gap_that_another_check_gives_is_information_and_no_pitfall_defect(self):
        db = sqlite3.connect(":memory:")
        for name in ("schema.sql", "ontology.sql"):
            db.executescript((ROOT / "kb" / name).read_text())
        ontology.use_as_of(db, "2026-12-09")
        db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('ex:p','object_property')")
        counts, lists = ontology.split_defects(ontology.gate_oops(db, self.checks))
        defects = {name for name, rows in lists.items() if rows and not name.startswith("review.")}
        self.assertEqual(defects, {"P08"})
        self.assertEqual({name for name, rows in lists.items() if rows} - defects, {"review.P04", "review.P11", "review.P13"})
        self.assertEqual(counts["status"], "FAIL")

    def test_oops_sql_finds_matching_rows(self):
        db = sqlite3.connect(":memory:")
        for name in ("schema.sql", "ontology.sql"):
            db.executescript((ROOT / "kb" / name).read_text())
        ontology.use_as_of(db, "2026-12-09")
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('D1','test','Sample')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                   "VALUES('E1','D1','1','file','file:sample')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('S1','E1','file')")
        db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('P1','S1','sample:1')")
        for entity, kind in (("ex:A", "class"), ("ex:B", "class"), ("ex:p", "object_property"),
                             ("ex:q", "object_property"), ("ex:s", "object_property"), ("ex:CamelCase", "class"),
                             ("ex:snake_case", "class"), ("http://other.example/with-hyphen", "class")):
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,?)", (entity, kind))
        facts = (("ex:A", "owl:equivalentClass", "ex:B"), ("ex:p", "owl:inverseOf", "ex:s"),
                 ("ex:s", "rdf:type", "owl:SymmetricProperty"), ("ex:A", "rdf:type", "ex:Untyped"),
                 ("ex:B", "rdf:type", "owl:Restriction"), ("ex:B", "rdf:type", "rdf:HTML"),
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

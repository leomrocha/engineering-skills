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
        # The build adds rules to the KB file: the order holds, the KB rules first, then the generic rules.
        kb_ids = [r["triage_rule_id"] for r in json.loads(self.kb_file.read_text())["rules"]]
        generic_ids = [r["triage_rule_id"] for r in json.loads((FOLDER / "triage_rules.json").read_text())["rules"]]
        self.assertEqual([r["triage_rule_id"] for r in self.rules["rules"]], kb_ids + generic_ids)
        self.assertEqual(kb_ids[:2], ["tr-oe-url", "tr-oe-ident-2"])
        self.assertEqual(generic_ids, ["url", "ident", "prefix", "name"])

    def test_each_rule_acts_only_on_the_candidates_that_it_decides(self):
        rows = [candidate("example.org", noise="url"), candidate("rdf", noise="identifier_part"),
                candidate("prefix ex"), candidate("creator name"), candidate("ontology")]
        decided = {row["normalized"]: (triage.first_rule(self.rules["rules"], row) or {}).get("triage_rule_id")
                   for row in rows}
        self.assertEqual(decided, {"example.org": "tr-oe-url", "rdf": "tr-oe-ident-2", "prefix ex": "prefix",
                                   "creator name": "name", "ontology": None})
        expected = {r["triage_rule_id"]: set() for r in self.rules["rules"]}
        expected.update({"tr-oe-url": {"example.org"}, "tr-oe-ident-2": {"rdf"}, "prefix": {"prefix ex"},
                         "name": {"creator name"}})
        self.assertEqual(triage.rule_strings(self.rules["rules"], rows), expected)

    def test_the_fixture_gives_a_sample_to_each_generic_rule(self):
        """kb/ontology-engineering/triage_fixture.json holds one entry for each generic rule. read_rule_set runs the
        generic rules on the fixture. The generic rule prefix decides terms of the fixture, for example the form
        prefix declaration of the KB: its sample holds terms. The other generic rules decide no term."""
        generic = triage.read_rules(triage.RULES_FILE)["rules"]
        fixture = triage.read_fixture(FOLDER / "ontology-engineering" / "ontology.sqlite3")
        self.assertEqual(self.rules["fixture_file"],
                         str((FOLDER / "ontology-engineering" / triage.FIXTURE_NAME).resolve()))
        self.assertEqual(self.rules["fixture_sha256"], fixture["sha256"])
        self.assertEqual(sorted(e["triage_rule_id"] for e in fixture["entries"]),
                         sorted(r["triage_rule_id"] for r in generic))
        samples = {r["triage_rule_id"]: r.get("sample") for r in self.rules["rules"]}
        self.assertEqual({k: samples[k] for k in ("url", "ident", "prefix", "name")},
                         triage.fixture_samples(generic, fixture["entries"]))
        for rule_id in ("url", "ident", "prefix", "name"):
            with self.subTest(rule=rule_id):
                self.assertEqual(samples[rule_id]["seed"], triage.FIXTURE_NAME)
                self.assertGreater(samples[rule_id]["size"], 0)
        self.assertEqual([samples[k]["terms"] for k in ("url", "ident", "name")], [0, 0, 0])
        self.assertGreater(samples["prefix"]["terms"], 0)
        term = dict(triage.FIXTURE_DEFAULTS, normalized="prefix declaration")
        self.assertEqual(triage.first_rule(generic, term)["triage_rule_id"], "prefix")
        # The sample of rule name covers each string of its fixture entry.
        self.assertEqual(samples["name"]["size"],
                         len(next(e for e in fixture["entries"] if e["triage_rule_id"] == "name")["strings"]))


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

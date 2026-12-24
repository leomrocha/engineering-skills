"""Synthetic controls for the read-only identity preflight."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from rdflib import Graph, RDF, URIRef

from test_ontology import AS_OF, new_db, facts

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "kb-identity" / "preflight.py"
sys.path.insert(0, str(TOOL.parent))
from preflight import fact_identity, identifiers, rdf_term, record_id  # noqa: E402
from reference_review import graph_evidence, rule_evidence  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402


class IdentityTests(unittest.TestCase):
    def test_prefix_alias_does_not_change_public_iri(self):
        prefixes = {"ex": "https://example.test/"}
        self.assertEqual(rdf_term("ex:item", prefixes, None),
                         rdf_term("https://example.test/item", {}, None))
        self.assertEqual(rdf_term("ex:item", {}, None), ("local-term", "ex:item"))

    def test_pinned_source_graph_is_part_of_structural_node_identity(self):
        oid = "expr-" + "f" * 24
        self.assertNotEqual(rdf_term(oid, {}, ("publisher", "first")),
                            rdf_term(oid, {}, ("publisher", "second")))
        self.assertEqual(rdf_term(oid, {}, None), ("source-graph-node", None, oid))

    def test_scope_type_and_version_are_distinct(self):
        shape = ("same",)
        one, first_raw = identifiers("engineering", "written-form", shape, b"first")
        self.assertNotEqual(one, identifiers("controlled-language", "written-form", shape, b"first")[0])
        self.assertNotEqual(one, identifiers("engineering", "sense", shape, b"first")[0])
        two, later_raw = identifiers("engineering", "written-form", shape, b"second")
        self.assertEqual(one, two)
        self.assertNotEqual(record_id(one, first_raw), record_id(two, later_raw))

    def test_independent_assertion_provenance_and_inference_differ(self):
        triple = ("urn:test:s", "urn:test:p", "urn:test:o", "entity", None, None)
        first = fact_identity((*triple, "asserted", "source-a", None, None, None), {}, None)
        other_source = fact_identity((*triple, "asserted", "source-b", None, None, None), {}, None)
        proof = fact_identity((*triple, "derived", None, "run-a", None, None), {}, None)
        self.assertEqual(first[0], other_source[0])
        self.assertNotEqual(first, other_source)
        self.assertNotEqual(first, proof)
        literal = ("urn:test:s", "urn:test:p", "urn:test:o", "literal", "xsd:string", None)
        self.assertNotEqual(first[0], fact_identity((*literal, "asserted", "source-a", None, None, None), {}, None)[0])

    def test_graph_review_keeps_both_contexts_and_a_derived_occurrence(self):
        expr = "expr-" + "b" * 24
        columns = ("subject", "predicate", "object", "object_kind", "origin", "passage_id")
        records = [
            (b"", (expr, "urn:test:p", "urn:test:o", "entity", "asserted", "a")),
            (b"", (expr, "urn:test:p", "urn:test:o", "entity", "asserted", "b")),
            (b"", (expr, "urn:test:p", "urn:test:o", "entity", "derived", None)),
        ]
        context, missing = graph_evidence(records, columns, {"a": ("doc-a", "edition-a"), "b": ("doc-b", "edition-b")})
        self.assertEqual(context[expr], {("doc-a", "edition-a"), ("doc-b", "edition-b")})
        self.assertEqual(missing[expr], 1)

    def test_rule_review_does_not_treat_literals_as_structured_entity_edges(self):
        known = {"local-ref", "local-value"}
        rule = {"body_pattern": json.dumps({"head": ["local-ref", "urn:test:p", "local-value", "literal"],
                                           "body": []})}
        self.assertEqual(rule_evidence(rule, known), ("structured-pattern", {"local-ref"}))
        self.assertEqual(rule_evidence({"body_sql": "SELECT 'local-value'"}, known), ("fixed-sql", {"local-value"}))

    def test_reification_fixture_exports_occurrences_without_asserting_base_triple(self):
        triple = ("urn:test:subject", "urn:test:property", "urn:test:object")
        described = tuple(URIRef(part) for part in triple)
        nodes = [URIRef("urn:test:occurrence-a"), URIRef("urn:test:occurrence-b")]
        rows_to_load = []
        for node, section in zip(nodes, ("S3", "S4")):
            rows_to_load.extend(dict(record, passage_id=f"psg:TEST-OD101-{section}")
                                for record in facts((str(node), "rdf:type", "rdf:Statement"),
                                                    (str(node), "rdf:subject", triple[0]),
                                                    (str(node), "rdf:predicate", triple[1]),
                                                    (str(node), "rdf:object", triple[2])))
        with closing(new_db()) as db:
            ontology.load(db, {"facts": rows_to_load})
            reasoning.reason(db, AS_OF)
            graph = Graph().parse(data=ontology.export_turtle(db, include_derived=True), format="turtle")
            self.assertNotIn(described, graph)
            for node, section in zip(nodes, ("S3", "S4")):
                self.assertIn((node, RDF.type, RDF.Statement), graph)
                self.assertIn((node, RDF.subject, described[0]), graph)
                self.assertEqual(db.execute("SELECT DISTINCT passage_id FROM kb_fact WHERE subject=?",
                                            (str(node),)).fetchall(), [(f"psg:TEST-OD101-{section}",)])
            ontology.load(db, {"facts": facts(triple)})
            self.assertEqual(db.execute("SELECT passage_id FROM fact_source_passage WHERE fact_id=?",
                                        (reasoning.fact_id(*triple),)).fetchall(), [("psg:TEST-OD101-S3",)])

    def test_second_passage_is_a_further_support_of_one_assertion(self):
        first = facts(("urn:test:s", "urn:test:p", "urn:test:o"))[0]
        second = dict(first, passage_id="psg:TEST-OD101-S4")
        with closing(new_db()) as db:
            ontology.load(db, {"facts": [first]})
            fid = db.execute("SELECT fact_id FROM kb_fact WHERE subject=?", ("urn:test:s",)).fetchone()[0]
            # A statement relation has statement endpoints. It changes no fact-source projection.
            db.execute("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) "
                       "VALUES('TEST-OD101-S3','related_primary','TEST-OD101-S4','fixture')")
            db.commit()
            ontology.load(db, {"facts": [second]})
            self.assertEqual([s["passage_id"] for s in reasoning.fact_supports(db, fid)],
                             [first["passage_id"], second["passage_id"]])
            self.assertEqual(db.execute("SELECT passage_id FROM fact_source_passage WHERE fact_id=?",
                                        (fid,)).fetchall(), [(first["passage_id"],)])
            self.assertEqual(db.execute("SELECT origin,run_id FROM kb_fact WHERE fact_id=?", (fid,)).fetchall(),
                             [("asserted", None)])


class PreflightCliTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.archive = self.root / "fixture.zip"
        self.inventory = self.root / "inventory.json"
        opening = b'["form-1","bolt","en","bolt",null,null]\n'
        table = {"table": "kb_lexical_form", "member": "logical/rows/fixture.jsonl", "rows": 1,
                 "sha256": hashlib.sha256(opening).hexdigest(), "primary_key": ["form_id"],
                 "columns": [[name] for name in ("form_id", "written_form", "language", "normalized",
                                                 "_created_at", "_last_updated_at")]}
        self.group = {"target": "engineering", "tables": [table], "file_sha256": "fixture", "rows": 1}
        with ZipFile(self.archive, "w") as archive:
            archive.writestr("logical/databases/D001/tables.json",
                             json.dumps({"tables": [table], "logical_rows": 1}))
            archive.writestr(table["member"], opening)
        self.digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.inventory.write_text(json.dumps({"baseline": {"head": "fixture"}, "counts": {"row_occurrences": 1},
                                              "input_groups": {"D001": self.group, **dict.fromkeys(
                                                  ("D101", "D102", "D150", "D182", "D191"), {})}}))

    def run_preflight(self, outfile, digest=None):
        return subprocess.run([sys.executable, "-B", str(TOOL), str(self.archive), str(self.inventory),
                               "--archive-sha256", digest or self.digest, "--output", str(outfile)],
                              capture_output=True, text=True, check=False)

    def test_cli_determinism_and_exclusive_output(self):
        a, b = self.root / "first.json", self.root / "second.json"
        for dst in (a, b):
            result = self.run_preflight(dst)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        meta = json.loads(a.read_text())
        self.assertEqual(meta["row_dispositions"], {"reviewable": 1})
        self.assertFalse(meta["canonical_write_ready"])
        self.assertFalse(meta["redirect"])
        self.assertNotEqual(self.run_preflight(a).returncode, 0)
        self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_bad_digest_fails_without_output(self):
        result = self.run_preflight(self.root / "unexpected.json", "0" * 64)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pinned input", result.stderr)
        self.assertFalse((self.root / "unexpected.json").exists())

    def test_cli_entry_binds_legacy_key_and_record_version(self):
        dest = self.root / "entry.json"
        result = subprocess.run([sys.executable, "-B", str(TOOL), str(self.archive), str(self.inventory),
                                 "--archive-sha256", self.digest, "--entry", "D001", "kb_lexical_form", "1",
                                 "--output", str(dest)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = json.loads(dest.read_text())
        self.assertEqual(entry["ordinal"], 1)
        self.assertEqual(entry["owner"], "engineering")
        self.assertNotEqual(entry["record_version"], entry["typed_identity"])
        self.assertFalse(entry["canonical_write_ready"])

    def test_missing_group_fails_without_output(self):
        report = json.loads(self.inventory.read_text())
        del report["input_groups"]["D001"]
        self.inventory.write_text(json.dumps(report))
        result = self.run_preflight(self.root / "unexpected.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("groups differ", result.stderr)
        self.assertFalse((self.root / "unexpected.json").exists())


if __name__ == "__main__":
    unittest.main()

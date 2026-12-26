"""Read real disposable catalogues using the DreamOn investigation scope."""
from contextlib import closing
import os
import sqlite3
import unittest
from unittest.mock import patch

from harness import knowledge_retrieval
import mcp_catalog
import test_consult as rules
import test_phase1_retrieval as fixtures


class Investigation(unittest.TestCase):
    setUp = fixtures.Phase1Retrieval.setUp
    database = fixtures.Phase1Retrieval.database
    catalog = fixtures.Phase1Retrieval.catalog

    def investigate(self, **query):
        inputs = dict(revision="finding-1", scope=dict(knowledge=query))
        with patch.object(mcp_catalog, "launch_paths", return_value=(self.config, None)):
            return knowledge_retrieval.investigate(self.store, inputs, seconds=3)

    def test_discovery_continuation_and_case_sensitive_unit(self):
        old = self.database("rated", count=10, body="fixture connector nominal 5 mohm")
        other = self.database("alternate", body="fixture connector nominal 5 Mohm")
        self.catalog(dict(rated=old, alternate=other))
        first = self.investigate(sources=["rated", "alternate"], term="fixture connector 5 mohm")
        found = first["catalogue"]["discovery"]
        self.assertEqual(found["status"], "candidates require applicability review")
        self.assertEqual(len(found["matches"]), 8)
        self.assertEqual(found["matches"][0]["kb"], "rated")
        continued = self.investigate(sources=["rated", "alternate"], term="fixture connector 5 mohm",
                                     continuation=dict(snapshot=found["page"]["snapshot"], offset=found["page"]["next_offset"]))
        rest = continued["catalogue"]["discovery"]["matches"]
        other_rating = next(row for row in rest if row["kb"] == "alternate")
        warning = other_rating["match_explanation"]["warnings"][0]
        self.assertIn("milliohm", warning)
        self.assertIn("megaohm", warning)
        self.assertEqual(first["catalogue"]["source_revisions"], continued["catalogue"]["source_revisions"])

    def test_exact_record_rejects_stale_revision(self):
        source = self.database("rated", body="Connector resistance 5 mohm.")
        self.catalog(dict(rated=source))
        first = self.investigate(sources=["rated"], term="connector")
        ref = first["catalogue"]["discovery"]["matches"][0]["expand"]
        read = self.investigate(sources=["rated"], exact=[ref])["catalogue"]
        self.assertEqual(read["exact"][0]["reply"]["result"]["statement_text"], "Connector resistance 5 mohm.")
        self.assertIsNone(read["discovery"])
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("UPDATE source_statement SET statement_text='changed rating'")
        stale = self.investigate(sources=["rated"], exact=[ref])["catalogue"]["exact"][0]
        self.assertEqual(stale, {"operation": "statement_source", "status": "stale source revision"})

    def test_rule_uses_input_and_existing_proof_reader(self):
        path = self.project / "case.sqlite3"
        with closing(rules.base(reasoned=False)) as source, closing(sqlite3.connect(path)) as fixture:
            source.backup(fixture)
        self.catalog(dict(case=path))
        arguments = dict(kb="case", triple=["my:outage", "ex:needs", "ex:Review"],
                         observations=[rules.OUTAGE, rules.VISIBLE], as_of=rules.AS_OF)
        read = self.investigate(sources=["case"], rule=dict(tool="answer_goal", arguments=arguments))
        proof = read["catalogue"]["rule"]["reply"]["result"]
        self.assertEqual(proof["status"], "holds")
        self.assertIn("kb:review", str(proof["why"]))
        self.assertIn("o2", str(proof))
        arguments["observations"] = [rules.OUTAGE]
        missing = self.investigate(sources=["case"], rule=dict(tool="answer_goal", arguments=arguments))
        gap = missing["catalogue"]["rule"]["reply"]["result"]
        self.assertNotEqual(gap["status"], "holds")
        self.assertTrue(gap["why_not"])

    def test_missing_classifier_and_alias_preserve_local_result(self):
        self.catalog(dict(rated=self.database("rated", body="heater power 5 mW")))
        model_settings = dict(knowledge_retrieval.local_models.settings(), classifier=True)
        with patch.object(knowledge_retrieval.local_models, "settings", return_value=model_settings), patch.object(
                knowledge_retrieval.local_models, "classify", return_value=None):
            read = self.investigate(sources=["rated", "absent"], term="heater", recall="heater")
        self.assertEqual(read["classifier"]["status"], "unavailable")
        self.assertEqual(read["catalogue"]["sources"], [dict(kb="absent", status="source absent")])
        self.assertEqual(read["catalogue"]["discovery"]["matches"][0]["kb"], "rated")
        self.assertIn("status", read["recall"])

    def test_restricted_request_and_wrong_binding(self):
        self.catalog(dict(rated=self.database("rated")))
        refused = self.investigate(sources=["rated"], recall="fixture", exact=[dict(private=True, claim="hidden")])
        self.assertEqual(refused, {"status": "request content restricted"})
        with patch.dict(os.environ, ENGINEERING_SKILLS_BINDING=str(self.root / "other/.engineering-skills/binding.json")):
            wrong = self.investigate(sources=["rated"], term="fixture")
        self.assertEqual(wrong["catalogue"]["status"], "another project owns the current binding")

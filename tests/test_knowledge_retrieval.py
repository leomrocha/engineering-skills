"""Read real disposable catalogues using the DreamOn investigation scope."""
from contextlib import closing
import os
import sqlite3
import unittest
from unittest.mock import patch

from harness import knowledge_retrieval
import mcp_catalog
import test_consult as rules
import test_functional_retrieval as fixtures


class Investigation(unittest.TestCase):
    setUp = fixtures.RequiredEvidenceRetrievalTests.setUp
    database = fixtures.RequiredEvidenceRetrievalTests.database
    catalog = fixtures.RequiredEvidenceRetrievalTests.catalog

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

    def test_versioned_exact_lookup_reuses_a_current_pin_once(self):
        self.catalog(dict(rated=self.database("rated", body="Connector resistance 5 mohm.")))
        first = self.investigate(sources=["rated"], term="connector", operation_version="1")["catalogue"]
        pointer = first["discovery"]["matches"][0]["expand"]
        self.assertEqual(pointer["arguments"]["operation_version"], "1")
        reply = self.investigate(sources=["rated"], exact=[pointer, pointer])["catalogue"]
        self.assertEqual(reply["exact"][0]["reply"], reply["exact"][1]["reply"])
        self.assertEqual([row["backend"] for row in reply["reads"]], ["direct-local", "reused-exact"])

    def test_typed_rule_review_can_find_mandatory_rule_after_first_page(self):
        with closing(rules.base(reasoned=False)) as source, closing(sqlite3.connect(self.project / "case.sqlite3")) as target:
            source.backup(target)
        path = self.project / "case.sqlite3"
        self.catalog(dict(case=path))
        with closing(sqlite3.connect(path)) as db, db:
            db.executemany("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) "
                           "VALUES(?,1,'case',?,?,?)",
                           [("early", "An outage is observed.", "Review the outage.", rules.P),
                            ("late", "A cabinet has a bent door.", "Inspect the hinge.", rules.P)])
            pins = db.execute("SELECT rule_id,version FROM kb_inference_rule WHERE kind='case' ORDER BY rule_id").fetchall()
        found = self.investigate(sources=["case"], rule_review=dict(
            kb="case", task="Review the observed outage", scope={"discipline": "software"}, page_size=1,
            declared=[dict(id=ident, revision=revision, scope={"discipline": "software"}, mandatory=True)
                      for ident, revision in pins]))["catalogue"]["duty_review"]
        self.assertGreater(len(found["pages"]), 1)
        self.assertEqual(found["status"], "complete")
        self.assertTrue(all(row["status"] == "candidate" for row in found["mandatory"]))
        self.assertTrue(all(row.get("version") for row in found["rules"]))

    def test_scoped_rule_frontier_joins_200_groups_and_never_completes_after_a_missing_page(self):
        path = self.project / "case.sqlite3"
        with closing(rules.base(reasoned=False)) as source, closing(sqlite3.connect(path)) as db:
            source.backup(db)
        self.catalog(dict(case=path))
        with closing(sqlite3.connect(path)) as db, db:
            db.executemany("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) "
                           "VALUES(?,1,'case',?,?,?)",
                           [(f"fixture-{n:03d}", f"Observed reading {n} mW.", f"Review range {n}.", rules.P)
                            for n in range(201)])
        scope = {"discipline": "software"}
        review = dict(kb="case", task="Review the observed reading", scope=scope, page_size=200, page_budget=1,
                      declared=[dict(id=f"fixture-{n:03d}", revision=1, scope=scope, mandatory=True)
                                for n in range(201)],
                      judgments=[dict(condition=f"Observed reading {n} mW.", value=True, scope=scope, evidence="fixture log")
                                 for n in range(201)])
        first = self.investigate(sources=["case"], rule_review=review)["catalogue"]["duty_review"]
        self.assertEqual((first["status"], first["cause"], first["groups_examined"]), ("incomplete", "page-budget", 200))
        self.assertFalse(first["mandatory_complete"])
        self.assertEqual(first["continuation"]["reader"], "direct-local")
        full = self.investigate(sources=["case"], rule_review=dict(review, continuation=first["continuation"]))["catalogue"]["duty_review"]
        self.assertEqual(full["status"], "complete")
        self.assertTrue(full["mandatory_complete"])
        self.assertEqual({row["status"] for row in full["mandatory"]}, {"applies"})
        self.assertEqual(len(full["mandatory"]), 201)
        self.assertGreaterEqual(full["groups_examined"], 201)
        self.assertEqual({row["offset"] for row in full["pages"]}, {0, 200})
        self.assertTrue(all(row["source"]["revision"] for row in full["mandatory"]))

        altered = dict(first["continuation"], handle="0" * 48)
        rejected = self.investigate(sources=["case"], rule_review=dict(review, continuation=altered))["catalogue"]["duty_review"]
        self.assertEqual(rejected["cause"], "continuation-unavailable")
        self.assertFalse(rejected["mandatory_complete"])
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE kb_inference_rule SET action='Changed' WHERE rule_id='fixture-000'")
        stale = self.investigate(sources=["case"], rule_review=dict(review, continuation=first["continuation"]))["catalogue"]["duty_review"]
        self.assertEqual(stale["cause"], "continuation-unavailable")

    def test_rule_coverage_rejects_a_claimed_last_page_with_omitted_rows(self):
        def malformed(_name, args):
            return dict(result=dict(page=dict(offset=args.get("offset", 0), total=201, snapshot="pin", has_more=False),
                                    entries=[dict(rules=[dict(rule_id="known", version=1, condition="exact")])]))

        found = knowledge_retrieval.review_rules(malformed, dict(kb="case", task="observed", scope={}), lambda: 1)
        self.assertEqual((found["status"], found["cause"]), ("incomplete", "invalid-continuation"))
        self.assertFalse(found["mandatory_complete"])
        self.assertTrue(found["next_step"])

    def test_resumed_rule_review_stays_with_actual_fallback_when_primary_recovers(self):
        from harness.knowledge_transport import ScopedReader, TransportUnavailable

        calls = []
        def direct(operation, args):
            calls.append(("direct", args.get("offset", 0)))
            offset = args.get("offset", 0)
            return dict(result=dict(page=dict(offset=offset, total=2, snapshot="proof-test",
                                               has_more=offset == 0, next_offset=1 if offset == 0 else None),
                                    entries=[dict(rules=[dict(rule_id=f"r-{offset}", version=1, condition="exact")])]))

        def unavailable(_name, _args):
            raise TransportUnavailable("primary not loaded")

        def recovered(_name, _args):
            calls.append(("unexpected primary", None))
            raise AssertionError("a saved direct-local rule continuation must stay with the direct reader")

        scope = dict(kb="fixture", task="check the retained conditions", scope={}, page_budget=1)
        first = knowledge_retrieval.review_rules(ScopedReader(self.store, direct, unavailable), scope, lambda: 1,
                                                frontier=(self.store, "source-pin"))
        self.assertEqual(first["continuation"]["reader"], "direct-local")
        next_scope = dict(scope, continuation=first["continuation"])
        final = knowledge_retrieval.review_rules(ScopedReader(self.store, direct, recovered), next_scope, lambda: 1,
                                                frontier=(self.store, "source-pin"))
        self.assertEqual(final["status"], "complete")
        self.assertEqual([row["rule_id"] for row in final["rules"]], ["r-0", "r-1"])
        self.assertEqual(calls, [("direct", 0), ("direct", 1)])

    def test_partial_rule_page_retains_earned_candidates(self):
        from harness.knowledge_retrieval import review_rules

        pages = iter((1, 0))
        def page(name, args):
            self.assertEqual(name, "find_rules")
            return dict(result=dict(page=dict(offset=0, total=2, snapshot="pin", has_more=True, next_offset=1),
                                    entries=[dict(rules=[dict(rule_id="known", version=1, condition="exact")])]))

        found = review_rules(page, dict(kb="case", task="observed", scope={"purpose": "test"},
                                       declared=[dict(id="later", revision=1, scope={}, mandatory=True)]),
                             lambda: next(pages, 0))
        self.assertEqual(found["status"], "incomplete")
        self.assertEqual(found["rules"][0]["rule_id"], "known")
        self.assertEqual(found["mandatory"][0]["status"], "unexamined")
        self.assertEqual(found["continuation"], dict(offset=1, snapshot="pin"))

    def test_transport_fallback_checks_revision_and_refuses_foreign_cursor(self):
        from harness.knowledge_transport import ScopedReader, TransportUnavailable

        faults = []
        def primary(operation, args):
            if operation == "list_kbs":
                return dict(aliases=[dict(kb="engineering", revision="same")]), 100
            raise TransportUnavailable("reader interrupted")

        def direct(operation, args):
            faults.append(operation)
            return (dict(aliases=[dict(kb="engineering", revision="different")]) if operation == "list_kbs"
                    else dict(matches=[]))

        with self.assertRaisesRegex(TransportUnavailable, "revision"):
            adapter = ScopedReader(self.store, direct, primary)
            adapter("list_kbs", {"aliases": ["engineering"]})
            adapter("search_kbs", {"sources": ["engineering"]})
        self.assertEqual(faults, ["list_kbs"])
        with self.assertRaisesRegex(TransportUnavailable, "continuation reader"):
            adapter("search_kbs", {"sources": ["engineering"], "offset": 1, "snapshot": "pin"})
        self.assertEqual(faults, ["list_kbs"])

    def test_no_model_start_or_knowledge_call_for_unneeded_read(self):
        from harness import local_models

        with patch.object(local_models, "settings", return_value={"classifier": True}), patch.object(
            local_models, "exchange", side_effect=FileNotFoundError), patch.object(local_models, "start") as start:
            self.assertIsNone(local_models.classify_loaded("Check requirements"))
            start.assert_not_called()
        with patch.object(knowledge_retrieval, "_catalog") as reader:
            value = self.investigate(sources=["rated"], needed=False, reason="Existing checked evidence applies")
        self.assertEqual(value["status"], "not requested")
        reader.assert_not_called()
        value = self.investigate(sources=["rated"], needed=False, reason="?token=fixture-value")
        self.assertEqual(value, {"status": "not requested", "reason": "?token=fixture-value"})

    def test_primary_search_cannot_join_a_different_source_revision(self):
        from contextlib import contextmanager

        self.catalog(dict(rated=self.database("rated", body="Connector resistance 5 mohm.")))

        @contextmanager
        def wrong_reader(store, remaining):
            def primary(operation, args):
                self.assertEqual(operation, "search_kbs")
                return dict(sources=[dict(kb="rated", revision="different")], matches=[]), 400
            yield primary, None

        with patch.object(knowledge_retrieval, "project_mcp", wrong_reader):
            catalogue = self.investigate(sources=["rated"], term="connector")["catalogue"]
        self.assertEqual(catalogue["discovery"],
                         {"status": "incomplete", "reason": "reader source revision differs from local scope"})

    def test_claim_scope_keeps_two_clauses_and_one_original_source(self):
        common = dict(edition="A", subject="flange", scope="engineering", assertion="required",
                      proof="source-v1", origin="document-original")
        first = dict(common, locator="§1", conditions={"temperature": "20 degC"})
        second = dict(common, locator="§2", conditions={"temperature": "40 degC"})
        # The mirror carries the exact original locator and proof pin.
        receipt = knowledge_retrieval.reported_claims([first, second, dict(first, mirror="copy")])
        self.assertEqual(len(receipt["claims"]), 2)
        self.assertEqual(receipt["origins"], ["document-original"])
        self.assertEqual(receipt["proof_status"], "requires current independent evidence")

    def test_restricted_request_and_wrong_binding(self):
        self.catalog(dict(rated=self.database("rated")))
        refused = self.investigate(sources=["rated"], recall="fixture", exact=[dict(private=True, claim="hidden")])
        self.assertEqual(refused, {"status": "request content restricted"})
        with patch.dict(os.environ, ENGINEERING_SKILLS_BINDING=str(self.root / "other/.engineering-skills/binding.json")):
            wrong = self.investigate(sources=["rated"], term="fixture")
        self.assertEqual(wrong["catalogue"]["status"], "another project owns the current binding")

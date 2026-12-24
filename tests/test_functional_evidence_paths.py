"""Verify the investigation caller against scoped local catalogue responses."""

from contextlib import contextmanager
import unittest
from unittest.mock import patch

from harness import operations
import mcp_catalog
import test_investigation_coverage as fixtures


class FunctionalEvidence(unittest.TestCase):
    setUp = fixtures.Investigation.setUp

    def investigate(self, case, variant, exact=False):
        mode, feature, duty, quantity, unit, field = case
        terms = dict(scope=feature, quantity=quantity, unit=unit, conditions="rated")
        request = dict(request_id=feature, conditions=dict(function=duty, interface=feature))
        group = dict(id="reading", question_id="reading", affects=duty, scope=feature)
        context, _ = operations.prepare_functional_context(request, dict(investigation=dict(
            decision_type=mode, required_groups=[group])), {}, {})
        spec = dict(kb="spec", kind="statement", term=feature, related_terms=[duty, duty],
                    matching=terms, claim_field="value")
        if exact:
            spec["record_id"] = "primary"
        calls = []

        @contextmanager
        def catalogue(*args, **kwargs):
            def call(_, tool, args):
                if tool == "list_kbs":
                    return dict(aliases=[dict(kb="spec", revision="R", availability="available")])
                if tool == "search_kbs":
                    term, kind = args["term"], args["kind"]
                    calls.append((kind, term))
                    hits = []
                    if variant == "unindexed":
                        if kind == "passage" and term == duty:
                            hits = ["manual"]
                    elif term == duty and variant == "interrupted":
                        raise OSError("source disconnected")
                    else:
                        hits = ["second" if term == duty else "primary"]
                    return dict(outcome="complete", page=dict(offset=0, snapshot="S", has_more=False),
                                sources=[dict(kb="spec", revision="R", outcome="complete")],
                                matches=[dict(id=key, revision=1, kind=kind, kb="spec",
                                              source_revision="R") for key in hits])
                if tool == "passage_source":
                    return dict(source_revision="R", result=dict(
                        terms, passage_id=args["id"], text="Inspect " + feature,
                        edition_id="A", locator="Page 5"))
                self.assertEqual(tool, "statement_source")
                value = 13 if args["id"] == "second" and variant == "contradiction" else 12
                return dict(source_revision="R", result=dict(
                    terms, statement_id=args["id"], edition_id="A", locator=args["id"],
                    statement_text="Recorded limit", value=value))
            yield call, {}

        with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
            record = operations.evidence(
                dict(term=feature, source="fixture", aliases=["spec"], evidence_requirements=dict(reading=spec)),
                {}, store=self.store, functional_context=context)
        operations.record_functional_question_coverage(context, record)
        return context, record["required_evidence"][0], calls

    def test_related_claims_can_change_an_earlier_result(self):
        for case in fixtures.CASES:
            for variant, status in (("matching", "PASS"), ("contradiction", "CONFLICT"),
                                    ("interrupted", "UNKNOWN")):
                with self.subTest(case=case, variant=variant):
                    context, row, calls = self.investigate(case, variant)
                    self.assertEqual(calls, [("statement", case[1]), ("statement", case[2])])
                    self.assertEqual(row["status"], status)
                    self.assertEqual(context["question_coverage"][0]["status"], status)
                    self.assertEqual(row["provisions"][0]["claim"], 12)
                    if status == "UNKNOWN":
                        lookup = context["scoped_gaps"][0]["next_lookup"]
                        self.assertEqual(lookup["arguments"]["term"], case[2])
                    else:
                        self.assertEqual(len(row["provisions"]), 2)

    def test_exact_record_retains_its_short_path(self):
        for case in fixtures.CASES:
            _, row, calls = self.investigate(case, "contradiction", exact=True)
            self.assertEqual(calls, [("statement", "primary")])
            self.assertEqual(row["status"], "PASS")

    def test_unindexed_original_never_satisfies_a_quantity(self):
        for case in fixtures.CASES:
            context, row, calls = self.investigate(case, "unindexed")
            self.assertIn(("passage", case[2]), calls)
            self.assertEqual(row["status"], "UNKNOWN")
            self.assertFalse(row["provisions"])
            self.assertEqual(context["scoped_gaps"][0]["method_leads"][0]["id"], "manual")

    def test_continuation_blocks_only_its_own_question(self):
        for case in fixtures.CASES:
            context = dict(question_coverage=[dict(question_id=k, evidence_requirement=k)
                                              for k in ("free", "partial")])
            rows = [dict(id=k, status="PASS", provisions=[dict(pin=case[1])]) for k in ("free", "partial")]
            rows[1]["next_lookup"] = dict(tool="search_kbs", arguments=dict(term=case[2]))
            operations.record_functional_question_coverage(context, dict(required_evidence=rows))
            self.assertEqual([q["status"] for q in context["question_coverage"]], ["PASS", "UNKNOWN"])
            self.assertEqual(context["scoped_gaps"][0]["next_lookup"], rows[1]["next_lookup"])

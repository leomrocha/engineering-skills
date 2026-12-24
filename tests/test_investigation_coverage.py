"""Exercise the operation caller, separate report readback and controlled catalogue responses."""

import base64
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness import operations, procedure, registry, reporting
from harness.state import Store, digest
import mcp_catalog


CASES = (
    ("reconstruction", "valve", "limit pressure", "pressure", "kPa", "transition"),
    ("failure", "queue", "meet deadline", "latency", "ms", "retention"),
    ("design", "support", "carry load", "load", "N", "intended_state"),
)


class Investigation(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        root = Path(tree.name).resolve()
        project = root / "project"
        project.mkdir()
        (project / ".engineering-skills").mkdir()
        environment = patch.dict(os.environ, XDG_STATE_HOME=str(root / "state"))
        environment.start()
        self.addCleanup(environment.stop)
        self.store = Store(project)

    def prepare(self, case, *, missing=False, retry=False):
        mode, feature, duty, quantity, unit, condition = case
        terms = dict(quantity=quantity, unit=unit, conditions="rated")
        conditions = dict(function=duty, interface=feature, occurrence="1", **{condition: "rated"})
        groups, requirements, claims = [], {}, []
        request = dict(request_id=feature, conditions=conditions,
                       input=dict(functional_duties=[dict(function=duty, interface=feature, occurrence="2")]),
                       questions=[dict(id="read", evidence_requirement="reading", question="Which limit applies?")])
        for key, question, occurrence in (("reading", "read", "1"), ("other", "verify-" + condition, "2")):
            if key == "other" and missing:
                continue
            groups.append(dict(id=key, question_id=question, scope=feature, affects=duty,
                               occurrence=occurrence, permitted_uses=["compare"]))
            requirements[key] = dict(kb="spec", kind="statement", record_id="provision", claim_field="value",
                                     matching=dict(terms, scope=feature))
            claims.append(dict(evidence_requirement=key, field="value", use="numeric",
                               permitted_use="compare", **terms))
        contract = dict(operation="study", role="independent-technical-reviewer", entry="review.py",
                        owner="fixture", source="fixture", term=feature, aliases=["spec"],
                        conditions=conditions, checks=["result"], cases=[], evidence_requirements=requirements,
                        investigation=dict(id="assessment", question_id="check", required_groups=groups,
                                           decision_type=mode, claims=claims))
        snapshot = dict(files={"review.py": base64.b64encode(b"print(1)").decode()},
                        contract=contract, host=registry.host())
        revision = digest(snapshot)
        with self.store.transaction() as state:
            state["stages"][revision] = snapshot
            state["active"]["study"] = revision

        calls = []

        @contextmanager
        def catalogue(*args, **kwargs):
            def call(_, tool, args):
                calls.append(tool)
                if tool == "list_kbs":
                    if retry and len(calls) == 1:
                        return dict(aliases=[])
                    return dict(aliases=[dict(kb="spec", revision="R", availability="available")])
                if tool == "search_kbs":
                    hit = dict(kb="spec", kind="statement", id="provision", revision=1, source_revision="R")
                    return dict(outcome="complete", page=dict(offset=0, snapshot="S", has_more=False),
                                sources=[dict(kb="spec", revision="R", outcome="complete")], matches=[hit])
                self.assertEqual(tool, "statement_source")
                return dict(kb="spec", source_revision="R", result=dict(
                    terms, statement_id="provision", edition_id="A", locator="Section 2", scope=feature,
                    statement_text="Recorded limit", value=12, indexed_paraphrase="Index summary"))
            yield call, {}

        with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
            job = operations.prepare(self.store, "study", request)
            if job["status"] == "PENDING":
                again = operations.prepare(self.store, "study", request)
                self.assertEqual(again["functional_context"], job["functional_context"])
        self.assertEqual(calls.count("list_kbs"), 2 if retry else 1)
        self.assertEqual(calls.count("statement_source"), 1)
        return job

    def test_scoped_question_reaches_evidence_and_saved_report(self):
        for case in CASES:
            with self.subTest(case=case):
                job = self.prepare(case, retry=True)
                self.assertEqual(job["status"], "PENDING", job.get("gap"))
                first, second = job["functional_context"]["question_coverage"]
                self.assertEqual([first["origin"], second["origin"]], ["prepared", "derived"])
                self.assertEqual([first["basis"]["occurrence"], second["basis"]["occurrence"]], ["1", "2"])
                self.assertNotEqual(first["identity"], second["identity"])
                self.assertEqual(job["evidence"]["inventory_recovery"]["restored"], ["spec"])
                provision = job["evidence"]["required_evidence"][0]["provisions"][0]
                self.assertEqual(provision["content_field"], "indexed_paraphrase")
                self.assertEqual(provision["original_fields"], dict(statement_text="Recorded limit"))
                report = reporting.report(dict(request_id=case[1], sections=[]), store=self.store)
                self.assertEqual([r["id"] for r in report["question_results"]], ["read", "verify-" + case[-1]])
                self.assertTrue(all(r["status"] == "ANSWERED" for r in report["question_results"]))

    def test_uncovered_occurrence_cannot_borrow_the_first_occurrence(self):
        for case in CASES:
            with self.subTest(case=case):
                job = self.prepare(case, missing=True)
                self.assertEqual(job["status"], "BLOCKED")
                context = job["functional_context"]
                self.assertEqual([q["status"] for q in context["question_coverage"]], ["PASS", "NOT_RUN", "NOT_RUN"])
                self.assertIn(case[2], context["scoped_gaps"][0]["gap"])
                self.assertEqual(context["scoped_gaps"][1]["question_id"], "verify-" + case[-1])
                report = reporting.report(dict(request_id=case[1], sections=[]), store=self.store)
                self.assertEqual([r["id"] for r in report["question_results"]],
                                 [q["id"] for q in context["questions"]] + ["verify-" + case[-1]])

    def test_zero_condition_unmapped_duties_and_revision_identity(self):
        for mode, feature, duty, _, _, field in CASES:
            with self.subTest(case=mode):
                request = dict(request_id=feature, conditions=dict(function=duty, interface=feature, **{field: 0}),
                               input=dict(functional_duties=[dict(function="recover", interface=feature)]))
                active = dict(investigation=dict(decision_type=mode))
                context, _ = operations.prepare_functional_context(request, active, {}, {})
                self.assertEqual(len({q["id"] for q in context["questions"]}), 2)
                self.assertEqual(context["follow_up"][0]["id"], "verify-" + field)
                changed, _ = operations.prepare_functional_context(dict(request, request_id="other"), active, {}, {})
                self.assertNotEqual(changed["question_coverage"][0]["identity"],
                                    context["question_coverage"][0]["identity"])

    def test_literal_miss_recovers_method_without_approving_a_dimension(self):
        for _, feature, duty, _, _, _ in CASES:
            with self.subTest(case=feature):
                calls = []
                request = dict(conditions=dict(function=duty, interface=feature))
                group = dict(id="method", affects=duty, scope=feature, question_id="resolve")
                context, _ = operations.prepare_functional_context(request, dict(investigation=dict(
                    decision_type="reconstruction", required_groups=[group])), {}, {})
                spec = dict(kb="spec", kind="statement", term=feature, related_terms=[duty],
                            matching=dict(scope=feature))

                @contextmanager
                def catalogue(*args, **kwargs):
                    def call(_, tool, args):
                        calls.append(tool)
                        if tool == "list_kbs":
                            return dict(aliases=[dict(kb="spec", revision="R", availability="available")])
                        if tool == "discovery_record":
                            return dict(source_revision="R", result=dict(
                                source_id="book", edition_id="A", records=[
                                    dict(discovery_id="lead", content="Index", locator="Page 5")]))
                        if tool == "passage_source":
                            return dict(source_revision="R", result=dict(
                                passage_id=args["id"], text="Inspect " + feature, scope=feature,
                                edition_id="A", locator="Page 5"))
                        self.assertEqual(tool, "search_kbs")
                        kind = args["kind"]
                        hits = []
                        if args["term"] == duty and kind != "statement":
                            for item in (["lead"] if kind == "discovery" else ["passage", "reprint"]):
                                hits.append(dict(kb="spec", kind=kind, id=item, revision=1, source_revision="R",
                                                 expand=dict(arguments=dict(source_id="book", page=5))))
                        return dict(outcome="complete", page=dict(offset=0, snapshot="S", has_more=False),
                                    sources=[dict(kb="spec", revision="R", outcome="complete")], matches=hits)
                    yield call, {}

                with patch.object(mcp_catalog, "coordinator", side_effect=catalogue):
                    record = operations.evidence(
                        dict(term=feature, source="fixture", aliases=["spec"], evidence_requirements=dict(method=spec)),
                        {}, store=self.store, functional_context=context)
                row, = record["required_evidence"]
                self.assertEqual(row["status"], "UNKNOWN")
                self.assertEqual(row["permitted_use"], "method_only")
                self.assertEqual(len(row["leads"]), 1)
                self.assertEqual(row["leads"][0]["content"], "Inspect " + feature)
                self.assertEqual(len(row["source_ancestry"]), 2)
                self.assertEqual(calls.count("list_kbs"), 1)
                self.assertFalse(row["provisions"])
                operations.record_functional_question_coverage(context, record)
                self.assertEqual(context["scoped_gaps"][0]["question_id"], "resolve")


class InvestigationPaging(unittest.TestCase):
    def retrieve(self, last, error=None):
        calls = []
        def call(_, tool, args):
            if tool == "statement_source":
                return dict(source_revision="R", result=dict(statement_id=args["id"], locator=args["id"],
                            edition_id="D", statement_text="Original evidence", value=int(args["id"])))
            offset = args.get("offset", 0)
            calls.append(offset)
            if offset:
                self.assertEqual(args["snapshot"], "A")
            if offset == last and error == "interrupted":
                raise OSError("read interrupted")
            page = dict(offset=offset, snapshot="A", has_more=offset < last, next_offset=offset+10)
            if offset == last and error == "stale":
                page["snapshot"] = "B"
            if offset == last and error == "duplicate":
                page.update(has_more=True, next_offset=offset)
            ids = [str(offset)] if offset == last or (offset == 0 and error) else []
            if error == "repeated_hits":
                ids = ["0"]
            return dict(outcome="complete", page=page, sources=[dict(kb="spec", revision="R", outcome="complete")],
                        matches=[dict(id=key, revision=1, kind="statement", kb="spec", source_revision="R")
                                 for key in ids])
        row = operations.recall_required_item(call, "study",
            dict(term="strength", kind="statement", kb="spec", discovery_leads=True, claim_field="value"),
            dict(spec=dict(availability="available", revision="R")))
        self.assertEqual(calls, list(range(0, last+1, 10)))
        return row

    def test_inspect_later_pages_before_concluding(self):
        for last in (10, 200, 210, 410):
            with self.subTest(offset=last):
                row = self.retrieve(last)
                self.assertEqual(row["status"], "PASS")
                self.assertEqual(row["provisions"][0]["claim"], last)

    def test_failed_continuation_keeps_first_read_without_accepting_it(self):
        for error in ("interrupted", "stale", "duplicate", "repeated_hits"):
            with self.subTest(error=error):
                row = self.retrieve(10, error)
                self.assertEqual(row["status"], "UNKNOWN")
                self.assertEqual(row["provisions"][0]["claim"], 0)
                self.assertTrue(row["next_lookup"])

    def test_later_page_can_disprove_an_earlier_claim(self):
        row = self.retrieve(210, "conflict")
        self.assertEqual(row["status"], "CONFLICT")
        self.assertEqual([p["claim"] for p in row["provisions"]], [0, 210])

    def test_inventory_recovery_never_promotes_unlisted_or_denied_aliases(self):
        for response in ([], [dict(kb="other", availability="available", revision="R")],
                         [dict(kb="spec", availability="denied", revision="R")], None):
            with self.subTest(response=response):
                calls = []
                def call(_, tool, args):
                    calls.append((tool, args["aliases"]))
                    return dict(aliases=response)
                result = dict(lookup=dict(sources=["spec"]), evidence_policy=dict(required=[], supporting=[]))
                operations.recall_required(call, dict(evidence_requirements=dict(
                    study=dict(kb="spec", kind="statement", term="check"))), [], result)
                self.assertEqual(calls, [("list_kbs", ["spec"])])
                self.assertEqual(result["inventory_recovery"]["restored"], [])
                self.assertEqual(result["required_evidence"][0]["lookup_status"], "alias_unavailable")


class ProjectProcedures(unittest.TestCase):
    def test_project_labels_match_unicode_without_changing_symbols_or_decimals(self):
        for title, query in (("École", "E\u0301COLE"), ("Straße", "STRASSE"), ("柱脚の組立", "柱脚")):
            with self.subTest(label=title), tempfile.TemporaryDirectory() as root:
                project = Path(root)
                (project / "steps.md").write_text(
                    f"# {title} Procédures\n1. Inspect {title}.\n## Sources\n1. Compare {title}.\n")
                retrieval = dict(subject=query, scope=query, project_indexes=["steps.md"],
                                 procedure_headings=["PROCÉDURES"], reference_headings=["Sources"])
                docs, gaps = procedure.project_documents(project, retrieval)
                self.assertFalse(gaps)
                self.assertEqual([row["locator"] for row in docs[0]["passages"]], ["L2"])
                (project / "scripts").mkdir()
                (project / "scripts/task.py").write_text(f"def {title}(): pass")
                helpers, errors = procedure.local_helpers(project, query)
                self.assertFalse(errors)
                self.assertEqual(len(helpers), 1)
        for actual, query in (("1.5", "1-5"), ("MΩ", "mΩ"), ("Mohm", "mohm"), ("mV", "MV")):
            self.assertFalse(operations.has_phrase(actual, query))

    def test_cyclic_index_and_repeated_links_do_not_hide_late_steps(self):
        with tempfile.TemporaryDirectory() as root:
            project = Path(root)
            for index in range(101):
                (project / f"{index}.md").write_text(f"# Pump\n[Pump]({index+1}.md)\n[Pump](0.md)\n")
            (project / "101.md").write_text("# Pump workflow\n1. Inspect seal.\n")
            docs, gaps = procedure.project_documents(
                project, dict(subject="pump", scope="seal", project_indexes=["0.md"]))
            self.assertFalse(gaps)
            self.assertEqual(len(docs), 102)
            self.assertEqual(docs[-1]["passages"][0]["locator"], "L2")

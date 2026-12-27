"""Check caller-owned report publication and independent completion."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from harness import comparison, reporting


def mixed_case():
    contact = dict(subject="Roof contact A", function="limit clearance", scope="roof model",
                   scope_role="target", identity="contact-A/R2", conditions="nominal model",
                   evidence_status="complete")
    return dict(request_id="roof-R2", original_request="Check both roof contacts.",
                delivery=[
                    dict(contact, id="O-3", verdict="FAIL", action="resolve the correction method",
                         requirement="Maximum clearance is 0.6 mm.", deviation="Observed 0.8 mm.",
                         consequence="The contact exceeds the clearance limit.",
                         check="Measure clearance after correction.",
                         missing_facts=[dict(fact="available adjustment travel", decision="correction method",
                                             impact="Cannot select a feasible adjustment.")],
                         recovery="Inspect the adjacent bearing face.",
                         evidence=[dict(source="inspection-R2", locator="View 4, contact A",
                                        claim="Clearance is 0.8 mm.")]),
                    dict(contact, id="O-4", subject="Roof contact B", identity="contact-B/R2",
                         verdict="PASS", action="retain contact B", check="Verify the measured clearance.",
                         requirement="Maximum clearance is 0.6 mm.",
                         evidence=[dict(source="inspection-R2", locator="View 4, contact B",
                                        claim="Clearance is 0.5 mm against a 0.6 mm maximum.")])])


class ReportComparison(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.current = Path(folder.name) / "README.md"

    def ordinary(self, path, revision):
        path.write_text("R2. Retain B. A exceeds the limit.")
        return revision

    def compare(self, **options):
        return comparison.compare_reports(assessed_case(), self.current, self.ordinary, revision="R2", **options)

    def test_direct_writers_are_two_request_scoped_attempts(self):
        from harness import capture, incidents, workflow_usage
        from harness.state import Store

        root = self.current.parent.resolve()
        with patch.dict("os.environ", {"XDG_STATE_HOME": str(root / "state")}), patch(
                "harness.state.project_root", return_value=root):
            store = Store()
            capture.turn_on(store)
            receipt = self.compare()
            usage = workflow_usage.report(store, store.snapshot(), request_id="roof-R2")
            self.assertEqual(usage["operations"]["attempts"], 2)
            self.assertEqual(usage["operations"]["transitions"], 4)
            self.assertEqual(usage["operations"]["statuses"], {"STARTED": 2, "RETURNED": 2})
            rows, errors = incidents.events(store)
            self.assertFalse(errors)
            for name in ("current", "pipeline"):
                branch = receipt[name]
                pair = [r for r in rows if r.get("attempt_id") == branch["attempt_id"]]
                self.assertEqual([r["event_id"] for r in pair], branch["event_ids"])
                self.assertEqual(pair[-1]["operation"], "report." + name)
                self.assertEqual(pair[-1]["output_digest"], branch["sha256"])
                self.assertNotIn("clearance", json.dumps(pair))
            self.assertEqual(workflow_usage.report(store, store.snapshot(), request_id="other")["operations"]["attempts"], 0)
            named = Store(root, session="review")
            with patch.object(capture, "start_collect"):
                refused = self.compare(store=named)
            self.assertIn("error", refused["current"])
            self.assertNotEqual(refused["current"]["attempt_id"], receipt["current"]["attempt_id"])
            retry = workflow_usage.report(named, named.snapshot(), request_id="roof-R2")
            self.assertEqual(retry["operations"]["attempts"], 2)
            self.assertGreaterEqual(retry["operations"]["statuses"]["FAILED"], 1)
            self.assertEqual(workflow_usage.report(store, store.snapshot())["operations"]["attempts"], 2)
            capture.turn_off(store)
            self.assertNotIn("attempt_id", self.compare()["current"])

    def test_compare_from_saved_records_and_detect_edits(self):
        ready = Event()
        render = reporting.report

        def delayed(request, **options):
            self.assertEqual(request, json.loads(self.current.with_name("result.json").read_bytes()))
            self.assertTrue(ready.wait(5))
            return render(request, **options)

        with patch.object(reporting, "report", delayed):
            result = self.compare(on_ready=lambda name, receipt: ready.set() if name == "current" else None)
        for key in ("current", "pipeline"):
            self.assertNotIn("error", result[key])
            self.assertTrue(comparison.verify_document(result[key]))
        self.assertLess(result["current"]["finish_s"], result["pipeline"]["finish_s"])
        pipeline = self.current.with_suffix(".pipeline.md")
        for value in ("0.8 mm", "0.6 mm", "available adjustment travel", "Measure clearance",
                      "retain contact B", "R2", "View 4, contact A"):
            self.assertIn(value, pipeline.read_text())
        self.assertNotIn("FAIL", pipeline.read_text())
        self.assertIn("The contact exceeds the clearance limit.", pipeline.read_text())
        self.assertEqual(json.loads(pipeline.with_name("result.json").read_bytes())["delivery"][0]["verdict"], "FAIL")
        pipeline.write_text("PASS")
        self.assertFalse(comparison.verify_document(result["pipeline"]))
        self.assertIn("error", self.compare()["pipeline"])
        self.assertEqual(pipeline.read_text(), "PASS")

    def test_delayed_writer_receives_filtered_fields_and_reuses_one_revision(self):
        started, released = Event(), Event()
        request = assessed_case()
        request["visibility"] = [dict(field="identity", action="hide", when=dict(field="verdict", equals="FAIL"))]
        request["delivery"][0]["identity"] = "PRIVATE-MARKER"
        seen = []

        def writer(payload):
            seen.append(payload)
            started.set()
            if not released.wait(5):
                raise TimeoutError()
            return {row["id"]: row["consequence"] for row in payload["sections"]}

        def ordinary(path, revision):
            self.assertTrue(started.wait(5))
            return self.ordinary(path, revision)

        receipt = comparison.compare_reports(
            request, self.current, ordinary, revision="R2", writer=writer,
            on_ready=lambda name, item: released.set() if name == "current" else None)
        self.assertTrue(comparison.verify_document(receipt["current"]))
        result = receipt["pipeline"]
        self.assertEqual(result["writing"]["mode"], "drafted")
        self.assertEqual(len(seen), 1)
        self.assertNotIn("PRIVATE-MARKER", json.dumps(seen))
        self.assertNotIn("PRIVATE-MARKER", Path(result["path"]).read_text())
        self.assertIn("PRIVATE-MARKER", Path(result["source"]).read_text())
        again = reporting.report(request, cache=result["writing"]["cache"], writer=writer)
        self.assertEqual((again["writing"]["calls"], again["writing"]["reused"]), (0, 1))
        request["requested_fields"] = ["identity"]
        request["visibility"].append(dict(field="investigation_details", action="hide"))
        override = reporting.report(request)["markdown"]
        self.assertIn("PRIVATE-MARKER", override)
        self.assertNotIn("Typed claim", override)
        self.assertIn("different scopes", override)

    def test_save_failure_keeps_ordinary_report(self):
        self.current.with_name("result.json").write_text("prior edit")
        result = self.compare()
        self.assertIn("error", result["pipeline"])
        self.assertTrue(comparison.verify_document(result["current"]))
        self.assertFalse(self.current.with_suffix(".pipeline.md").exists())

    def test_wrong_ordinary_revision_does_not_block_pipeline(self):
        result = comparison.compare_reports(mixed_case(), self.current, lambda *_: "R1", revision="R2")
        self.assertIn("revision differs", result["current"]["error"])
        self.assertTrue(comparison.verify_document(result["pipeline"]))


def assessed_case():
    """Run the two inspection measurements through the registered claim handoff."""
    from harness import operations
    from harness.state import digest

    request = mixed_case()
    records = request.pop("delivery")
    questions, groups, claims, receipts, specs = [], [], [], [], {}
    for item, name, value in zip(records, ("A", "B"), (0.8, 0.5)):
        source = item.pop("evidence")[0]
        item["evidence_groups"] = [name]
        item["scope"] = f"contact {name}"
        basis = dict(quantity="clearance", unit="mm", conditions=item["conditions"])
        specs[name] = dict(claim_field="value", matching=dict(scope=item["scope"], **basis))
        claims.append(dict(evidence_requirement=name, field="value", **basis))
        groups.append(dict(id=name, question_id=f"Q-{name}", scope=item["scope"],
                           affects=item["function"], permitted_uses=["clearance check"]))
        questions.append(dict(id=f"Q-{name}", question=f"What is the clearance at contact {name}?",
                              evidence_requirement=name))
        pin = dict(kb="inspection", kind="passage", id=source["source"], revision=2,
                   edition_id="R2", locator=source["locator"])
        receipts.append(dict(id=name, status="PASS", provisions=[
            dict(pin=pin, claim=value, unit="mm", content_sha256=digest(value))]))
    contract = dict(evidence_requirements=specs, assessments=dict(characteristics=records),
                    investigation=dict(id="roof", question_id="Q-roof", required_groups=groups, claims=claims))
    result = dict(required_evidence=receipts)
    context, _ = operations.prepare_functional_context(
        dict(conditions=dict(function="limit clearance", interface="contact A"), questions=questions),
        contract, {}, None)
    if context["questions"] != questions[:1]:
        raise AssertionError("incorrect duty selection")
    operations.investigation_result(contract, result, "R2")
    return dict(request, view="result", questions=questions, required_evidence=receipts,
                investigation=result["investigation"], delivery=result["delivery"], procedure_revision="R2")


class ReportWorkflows(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def publish(self, task, findings, ordinary=None, destination="note.md", **kwargs):
        path = self.root / task["request_id"] / destination
        path.parent.mkdir(exist_ok=True)
        def write(path, rev, data):
            path.write_text("Operator handoff for " + data["original_request"])
            return rev
        return comparison.investigate_and_compare(
            task, path, lambda request: dict(request, **findings, work_revision="R7"),
            ordinary or write, revision="R7", **kwargs)

    def jobs(self):
        yield ("build", "Check parsing", "answer", dict(question="Did parsing pass?",
               answers=["Build 73 reads a tab."], locator="reader test 9"), None, "Build 73")
        yield ("pressure", "Measure supply pressure", "measurement",
               dict(object="Feed pressure", quantity=5, unit="bar", relationship="measures",
                    source=dict(kind="project", id="gauge", revision="R7", locator="port 4")),
               "result", "5 bar")
        yield ("issue", "Track the field issue", "progress", dict(receipt_id="42",
               stage="switch test", stage_state="DONE"), "progress", "switch test")

    def test_section_and_typed_reports_need_no_occurrences(self):
        for ident, purpose, kind, data, view, expected in self.jobs():
            with self.subTest(case=ident):
                task = dict(request_id=ident, original_request=purpose)
                work = dict(sections=[dict(kind=kind, data=data)])
                if view:
                    work["view"] = view
                result = self.publish(task, work)
                self.assertTrue(result["comparable"], result)
                self.assertEqual(result["incomplete_checks"], [])
                self.assertEqual(result["pipeline"]["writing"].get("calls", 0), 0)
                body = Path(result["pipeline"]["path"]).read_text()
                self.assertIn(expected, body)
                self.assertNotIn("result.json", body)
                self.assertNotIn("Corrective proposal", body)
                self.assertNotIn("![", body)

    def test_selected_section_orders_change_the_delivered_files_without_changing_evidence(self):
        sections = [dict(id=key, kind="answer", data=dict(question=question, answers=[answer], locator=locator))
                    for key, question, answer, locator in [
                        ("result", "Did the restart work?", "Restart succeeded.", "log 1"),
                        ("time", "How long did it take?", "Duration 7 s.", "clock 3"),
                        ("next", "What comes next?", "Repeat under load.", "procedure 4")]]
        for reader, order, basis in (("engineer", ["time", "result", "next"], "request"),
                                     ("operator", ["next", "result", "time"], "project"),
                                     ("reviewer", ["result", "time", "next"], "trial")):
            scope = dict(project="line", reader=reader, medium="markdown", purpose="Restart review")
            use = dict(scope, delegated=True)
            selected = dict(id=reader, section_order=order)
            decisions = []
            if basis == "request":
                use.update(instruction="show measurements first", section_order=order)
            if basis == "project":
                decisions = [dict(selected, scope=scope, status="adopted", rationale="shift handoff")]
            calls = []
            def lookup(query):
                calls.append(query)
                return dict(examples=[dict(selected, source="guide", revision="R2", locator="2.1",
                    permitted=True, current=True, benefit="shows outcome first", limitations="requires a test",
                    requires="restart result", cost="one table")], status="complete", preferred=reader,
                    rationale="review the observed outcome before the next test")
            task = dict(request_id=reader, original_request="Review the restart.", report_use=use)
            def ordinary(path, rev, findings):
                rows = {r["id"]:r["data"]["answers"][0] for r in findings["sections"]}
                path.write_text("\n".join(rows[key] for key in findings["report_choice"]["section_order"]))
                return dict(scope=scope, revision=rev)
            result = self.publish(task, dict(sections=sections), ordinary, decisions=decisions, lookup=lookup)
            self.assertTrue(result["comparable"], result)
            self.assertEqual(result["report_choice"]["basis"], basis)
            self.assertEqual(calls, [scope] if basis == "trial" else [])
            for branch in ("current", "pipeline"):
                body = Path(result[branch]["path"]).read_text()
                positions = {row["id"]:body.index(row["data"]["answers"][0]) for row in sections}
                self.assertEqual(sorted(positions, key=positions.get), order)
            self.assertEqual(json.loads(Path(result["pipeline"]["source"]).read_text())["sections"], sections)
        for i, invalid in enumerate([["time"], ["next", "next", "time"], ["time", "next", "unknown"]]):
            task = dict(request_id=f"bad-{i}", original_request="Review the restart.",
                        report_use=dict(scope, instruction="ordered form", section_order=invalid))
            result = self.publish(task, dict(sections=sections))
            self.assertIn("error", result["pipeline"])
            self.assertTrue(comparison.verify_document(result["current"]))

    def test_performed_work_and_both_delivered_files_have_independent_checks(self):
        for ident, purpose, kind, data, view, expected in self.jobs():
            work = dict(sections=[dict(kind=kind, data=data)], check_results=[
                dict(id=ident, target=kind, revision="R7", status="PASS", evidence="trace", evidence_revision="B")])
            if view:
                work["view"] = view
            criterion = dict(id=ident, criterion=purpose, target=kind, required_literals=[expected], evidence_revision="B")
            for variant in ["complete", "ordinary omission", "both omit", "stale", "wrong criterion", "review unavailable"]:
                task = dict(request_id=ident+variant, original_request=purpose, expected_checks=[dict(criterion)])
                if variant == "both omit":
                    task["expected_checks"][0]["required_literals"] = ["additional required result"]
                if variant == "stale":
                    task["expected_checks"][0]["evidence_revision"] = "C"
                if variant == "wrong criterion":
                    work["check_results"][0]["criterion"] = "different test"
                else:
                    work["check_results"][0]["criterion"] = purpose
                def ordinary(path, rev, findings):
                    path.write_text(purpose if variant == "ordinary omission" else expected)
                    return rev
                def review(path, rev, scope):
                    if variant == "review unavailable":
                        raise OSError()
                    return []
                result = self.publish(task, work, ordinary, review_document=review)
                self.assertEqual(result["comparable"], variant == "complete", result)
                self.assertEqual(bool(result["incomplete_checks"]), variant in ("stale", "wrong criterion"))
                for branch in ("current", "pipeline"):
                    self.assertEqual(bool(result[branch]["publication_gaps"]), variant in (
                        "both omit", "review unavailable") or variant == "ordinary omission" and branch == "current")
            for protected in ("unit", "evidence", "conflict", "consequence", "missing_facts"):
                with self.assertRaisesRegex(ValueError, "disclosure policy"):
                    self.publish(dict(task, withhold_fields=[protected]), work)

    def test_registered_overview_in_actual_markdown_and_stale_or_missing_illustrations(self):
        from harness.state import digest
        for scene in ("board", "housing", "connection"):
            name = scene + ".png"
            raw = scene.encode()  # check byte identity only, not the contents of a real image
            for variant in ("ok", "missing", "stale", "link only", "foreign", "omitted", "comment", "code", "escaped"):
                ident = scene + variant
                folder = self.root / ident
                folder.mkdir()
                if variant != "missing":
                    (folder / name).write_bytes(b"old" if variant == "stale" else raw)
                criterion = dict(id=scene, target=scene, criterion="Locate the assembly",
                                 required_images={("../"+name if variant == "foreign" else name):digest(raw)})
                use = dict(project="shop", reader="crew", purpose="Inspect " + scene, medium="markdown",
                           instruction="show location", overview_image=name, overview_caption=scene)
                task = dict(request_id=ident, original_request=use["purpose"], expected_checks=[criterion], report_use=use)
                work = dict(delivery=mixed_case()["delivery"], survey=dict(images={name:digest(raw)}), check_results=[
                    dict(id=scene, target=scene, criterion="Locate the assembly", revision="R7", evidence="figure", status="PASS")])
                def ordinary(path, revision, findings):
                    image = f"![{scene}]({name})"
                    path.write_text({"omitted":"text only", "link only":image[1:], "comment":f"<!--{image}-->",
                                     "code":f"```md\n{image}\n```", "escaped":"\\" + image}.get(variant, image))
                    return revision
                result = self.publish(task, work, ordinary)
                self.assertEqual(result["comparable"], variant == "ok", result)
                body = Path(result["pipeline"]["path"]).read_text()
                self.assertLess(body.index(f"![{scene}]({name})"), body.index("### "))
                self.assertEqual(body.count(f"]({name})"), 1)
                self.assertEqual(bool(result["pipeline"]["publication_gaps"]), variant in ("missing","stale","foreign"))

    def test_independent_coverage_precedes_both_deliveries(self):
        for ident, purpose, kind, data, view, _ in self.jobs():
            expected = dict(id=ident, target=kind, criterion=purpose)
            check = dict(id=ident, target=kind, criterion=purpose, revision="R7", evidence="trace", status="PASS")
            for variant, observed in (
                ("supported", [check]), ("absent", []), ("no-evidence", [dict(check, evidence="")]),
                ("wrong-revision", [dict(check, revision="R6")]), ("not-run", [dict(check, status="NOT_RUN")]),
                ("wrong-target", [dict(check, target="other")]), ("duplicate", [check, check]),
                ("defect", [dict(check, status="FAIL")])):
                with self.subTest(case=ident, variant=variant):
                    calls = []
                    task = dict(request_id=ident+variant, original_request=purpose, expected_checks=[expected])
                    work = dict(sections=[dict(kind=kind, data=data)], check_results=observed)
                    if view:
                        work["view"] = view
                    result = self.publish(task, work, on_ready=lambda name, rec: calls.append(rec))
                    gap = variant not in ("supported", "defect")
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(result["comparable"], not gap, result)
                    self.assertEqual(bool(result["incomplete_checks"]), gap)
                    for item in calls:
                        self.assertTrue(comparison.verify_document(item))
                        self.assertEqual(bool(item["coverage_gaps"]), gap)
                    if gap:
                        self.assertIn(result["incomplete_checks"][0]["missing"],
                                      Path(result["pipeline"]["path"]).read_text())

    def test_conversion_and_publication_errors_do_not_block_the_project(self):
        for ident, work in (("bad-record", dict(delivery=[{}])), ("missing", {}),
                            ("bad-claim", dict(assessments={"characteristics": [{}]})),
                            ("unserializable", dict(delivery=[set()])),
                            ("malformed", dict(delivery=42))):
            with self.subTest(case=ident):
                result = self.publish(dict(request_id=ident, original_request="Check handoff."), work)
                self.assertTrue(comparison.verify_document(result["current"]))
                self.assertTrue("error" in result["pipeline"] or result["pipeline"]["status"] == "BLOCKED")
                self.assertFalse(result["comparable"])
        fixed = self.publish(dict(request_id="form", original_request="Return the form."), {},
                             lambda p, rev, data: (p.write_bytes(b"X,42") and rev), "submission.csv")
        self.assertEqual(Path(fixed["current"]["path"]).read_bytes(), b"X,42")
        self.assertIn("Markdown only", fixed["pipeline"]["error"])

    def test_ordinary_failure_preserves_automatic_and_notification_recovery(self):
        def broken(*args):
            raise OSError("private detail")
        for (ident, purpose, kind, data, view, _), writer in zip(self.jobs(), [
                broken, lambda *args: "R6", lambda *args: "R7"]):
            work = dict(sections=[dict(kind=kind, data=data)])
            if view:
                work["view"] = view
            result = self.publish(dict(request_id=ident, original_request=purpose), work,
                                  writer, on_ready=broken)
            self.assertIn("error", result["current"])
            self.assertTrue(comparison.verify_document(result["pipeline"]))
            self.assertEqual(result["pipeline"]["notification_error"], "OSError")
            self.assertFalse(result["comparable"])

    def test_disclosure_applies_to_both_snapshots_and_diagnostics(self):
        for ident, purpose, kind, data, view, _ in self.jobs():
            seen = []
            task = dict(request_id=ident, original_request=purpose,
                        withhold_fields=["review_notes", "attachments", "internal"])
            work = dict(sections=[dict(kind=kind, data=data, internal="SECRET")],
                        survey=dict(attachments=["SECRET"]), review_notes="SECRET")
            if view:
                work["view"] = view
            def private(path, revision, findings):
                seen.append(findings)
                raise OSError("SECRET")
            receipt = self.publish(task, work, private)
            self.assertEqual(len(seen), 1)
            for value in (json.dumps(seen), json.dumps(receipt), Path(receipt["pipeline"]["source"]).read_text(),
                          Path(receipt["pipeline"]["path"]).read_text()):
                self.assertNotIn("SECRET", value)

    def test_same_revision_edit_or_interruption_invalidates_comparison(self):
        for ident, purpose, kind, data, view, _ in self.jobs():
            task = dict(request_id=ident, original_request=purpose)
            work = dict(sections=[dict(kind=kind, data=data)])
            if view:
                work["view"] = view
            def edit(name, receipt):
                if name == "pipeline":
                    Path(receipt["source" if ident == "pressure" else "path"]).write_text("owner edit")
            result = self.publish(task, work, on_ready=edit)
            self.assertFalse(result["comparable"])
            again = self.publish(task, work)
            self.assertIn("error", again["current"])
            self.assertIn("error", again["pipeline"])
            self.assertEqual(Path(result["pipeline"]["source" if ident == "pressure" else "path"]).read_text(), "owner edit")


class ProjectChoices(unittest.TestCase):
    def test_reuse_exact_scope_and_preserve_distinct_project_conventions(self):
        for project, reader, purpose, layout in (("site", "crew", "issue", "field log"),
                 ("site", "operator", "handover", "record index"), ("lab", "operator", "handover", "test sheet")):
            scope = dict(project=project, reader=reader, purpose=purpose, medium="markdown", source_revision="A")
            decision = dict(id=layout, scope=scope, status="adopted", rationale="requested record order")
            for invalid in [dict(current=False),dict(permitted=False),dict(sources=[dict(current=False)]),
                            dict(sources=[dict(permitted=False)]),dict(status="superseded")]:
                rejected = comparison.select_report_choice(scope, [dict(decision, **invalid)])
                self.assertNotIn("choice", rejected)
                self.assertNotIn(layout, json.dumps(rejected))
            selected = comparison.select_report_choice(scope, [decision], lambda _: self.fail("repeated lookup"))
            self.assertEqual(selected["choice"], layout)
            exact = comparison.select_report_choice(dict(scope, instruction="ordered submission"), [decision])
            self.assertEqual(exact["choice"], "ordered submission")
            self.assertEqual(comparison.select_report_choice(scope, [decision, dict(decision, id="other")])["basis"],
                             "conflict")
            for change in (dict(project="new"), dict(reader="external"), dict(purpose="budget"),
                           dict(medium="pdf"), dict(source_revision="B"), dict(rights_revision="B")):
                self.assertNotIn("choice", comparison.select_report_choice(dict(scope, **change), [decision]))

    def test_source_pins_rights_and_delegation_limit_reuse(self):
        scope = dict(project="lab", reader="operator", purpose="read uncertainty", medium="markdown")
        idea = dict(id="estimate", benefit="shows precision", requires="paired readings", limitations="no verdict",
                    cost="one column", permitted=True, current=True, revision="1", locator="clause 4", source="manual")
        def select(item, status="complete", delegated=True):
            return comparison.select_report_choice(dict(scope, delegated=delegated), [],
                lambda _: dict(examples=[item], status=status, preferred="estimate", rationale="supports this use"))
        self.assertEqual(select(idea)["basis"], "trial")
        for bad in (None, {}, dict(idea, scope=dict(scope, reader="unrelated"))):
            selected = comparison.select_report_choice(dict(scope, delegated=True), lookup=lambda _:dict(
                status="complete",examples=[bad,idea],preferred="estimate",rationale="paired"))
            self.assertEqual(selected["basis"], "trial")
            self.assertEqual(len(selected["rejected"]), 1)
        for changed in (dict(permitted=False), dict(current=False), dict(locator=""), dict(revision=None),
                        dict(cost=""), dict(benefit="")):
            result = select(dict(idea, **changed))
            self.assertEqual(result["ideas"], [])
            self.assertNotIn("choice", result)
        self.assertNotIn("choice", select(idea, "partial"))
        self.assertNotIn("choice", select(idea, delegated=False))
        self.assertEqual(comparison.select_report_choice(scope, [], lambda _: {} )["discovery"], "lookup failed")


class IndependentObligations(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def publish(self, case, variant, obligation, observed, **extra):
        directory = self.root / case / variant
        directory.mkdir(parents=True)
        request = dict(request_id=case, original_request="Review " + case,
                       expected_checks=[obligation], investigation_input="prepared")
        def investigate(task):
            task["expected_checks"].clear()
            return dict(task, work_revision="R7", check_results=observed, sections=[
                dict(kind="answer", data=dict(question="Which record?", answers=[case], locator="sheet 4"))],
                **extra)
        def ordinary(path, rev, data):
            self.assertEqual(data["expected_checks"], [obligation])
            path.write_text("The inspection covers " + case)
            return rev
        return comparison.investigate_and_compare(request, directory/"report.md", investigate, ordinary,
                                                  revision="R7")

    def test_scoped_results_and_legacy_proof(self):
        from harness.state import digest
        for case, condition, observation, unit, verdict in (
                ("upgrade", "installed revision", 3, "records", "FAIL"),
                ("supply", "at rest", 5, "V", "PASS"),
                ("shaft", "under load", 0.02, "mm", "PASS")):
            evidence = [dict(locator=case, value=observation)]
            criterion = dict(id=case, target=case, criterion="measure " + case, occurrence="second",
                             observation=observation, conditions=condition, unit=unit,
                             reference=dict(profile=case), evidence_digest=digest(evidence), source_revision="A")
            row = dict(criterion, revision="R7", status=verdict, execution="ran", evidence=evidence,
                       evidence_status="complete")
            for variant, observed in (
                    ("original", [row]), ("omitted", []), ("duplicate", [row, row]),
                    ("missing criterion", [{k:v for k,v in row.items() if k != "criterion"}]),
                    ("other station", [dict(row, occurrence="first")]),
                    ("new source", [dict(row, source_revision="B")]),
                    ("wrong reference", [dict(row, reference=dict(profile="another"))]),
                    ("other conditions", [dict(row, conditions="outside test")]),
                    ("changed evidence", [dict(row, evidence=["unrelated"])]),
                    ("unknown", [dict(row, status="UNKNOWN")]), ("skipped", [dict(row, execution="skipped")]),
                    ("failed operation", [dict(row, execution="failed")]),
                    ("unit case", [dict(row, unit=unit.swapcase())]),
                    ("partial", [dict(row, evidence_status="partial")]),
                    ("legacy", [{k:v for k,v in row.items() if k != "execution"}])):
                with self.subTest(case=case, variant=variant):
                    result = self.publish(case, variant, criterion, observed)
                    self.assertEqual(result["coverage_complete"], variant == "original", result)
                    self.assertEqual(result["comparable"], variant in ("original", "legacy"), result)
                    self.assertEqual(result["expected_checks_sha256"], digest([criterion]))
                    self.assertEqual(result["investigation_input"], "prepared")
                    self.assertIsNone(result["intervention_coverage"])
                    self.assertIsNone(result["questions"])
                    for name in ("pipeline", "current"):
                        self.assertTrue(comparison.verify_document(result[name]))

    def test_shared_omission_false_success_and_independent_success(self):
        for case in ("network", "mount", "switch"):
            criteria = [dict(id="defect", target=case, criterion="verify retention", finding_id="O-3"),
                        dict(id="independent", target="control", criterion="check operation", finding_id="O-4")]
            results = [dict(item, revision="R7", evidence="trace", status=verdict)
                       for item, verdict in zip(criteria, ("FAIL", "PASS"))]
            for variant in ("supported", "omitted", "invented pass", "missing remedy", "missing finding"):
                findings = mixed_case()
                findings["delivery"][1]["check"] = "Read the independent trace."
                duty = dict(criteria[0], recommendation_required=variant == "missing remedy")
                rows = [dict(item) for item in results]
                if variant in ("omitted", "missing finding"):
                    findings["delivery"].pop(0)
                if variant == "omitted":
                    rows.pop(0)
                if variant == "invented pass":
                    rows[0]["status"] = "PASS"
                findings.update(check_results=rows)
                gaps, outcomes = comparison._check_scope([duty, criteria[1]], findings, "R7")
                self.assertEqual(bool(gaps), variant != "supported")
                self.assertFalse(outcomes[1]["discrepancies"])
                self.assertTrue(all(g["id"] == "defect" for g in gaps))

    def test_question_receipts_distinguish_zero_absent_and_repeated_local_ids(self):
        for case in ("flow", "delivery", "cycle"):
            criterion = dict(id=case, target=case, criterion="check " + case)
            probe = {duty:dict(reconstruction=[], design=[dict(id="duty")])
                     for duty in (case, "independent")}
            result = self.publish(case, "probes", criterion, [], functional_investigation=probe)
            self.assertEqual(result["questions"], 2)
            self.assertEqual(len(result["question_groups"]), 4)
            self.assertEqual({g["duty"] for g in result["question_groups"]}, {case, "independent"})
            empty = self.publish(case, "zero", criterion, [], functional_context=dict(questions=[]))
            self.assertEqual(empty["questions"], 0)
            scoped = dict(questions=[dict(id="duty")], question_coverage=[
                dict(question_id="duty", identity=case, status="NOT_RUN")])
            active = self.publish(case, "live", criterion, [], functional_context=scoped)
            self.assertEqual(active["question_groups"][0]["questions"],
                             [dict(id="duty", identity=case, status="NOT_RUN")])

    def test_reader_label_recovery_keeps_identity_pins_exact(self):
        for name, query in (("Engineer", "engineer"), ("Équipe", "e\u0301quipe"), ("Straße", "STRASSE")):
            use = dict(reader=name, purpose="inspect", project="A", medium="markdown", source_revision="X")
            choice = dict(scope=use, status="adopted", rationale="project procedure", id=name)
            self.assertEqual(comparison.select_report_choice(dict(use, reader=query), [choice])["choice"], name)
            for change in (dict(project="a"), dict(source_revision="x"), dict(purpose="another")):
                self.assertNotIn("choice", comparison.select_report_choice(dict(use, reader=query, **change), [choice]))

    def test_scoped_procedure_survives_callback_omission_in_both_branches(self):
        for case, duty, feature in (("adapter", "migrate data", "reader"),
                                    ("relay", "conduct current", "terminals"),
                                    ("slider", "retain position", "bearing")):
            groups = [dict(id=key, question_id="Q", scope=feature, affects=duty)
                      for key in ("first", "second")]
            procedure = dict(investigation=dict(required_groups=groups, decision_type="reconstruction"))
            for variant in ("both", "lost", "failed", "unpinned", "duplicate", "other duty"):
                request = dict(request_id=case, original_request="Audit " + feature,
                               conditions=dict(function=duty, interface=feature))
                if variant == "other duty":
                    request["input"] = dict(functional_duties=[dict(function="other", interface=feature)])
                def investigate(task):
                    self.assertGreaterEqual(len(task["functional_context"]["questions"]), 2)
                    task["functional_context"].clear()
                    evidence = [dict(id=key, status="PASS", provisions=[dict(pin=dict(id=key, revision=2))])
                                for key in ("first", "second")]
                    if variant == "lost":
                        evidence.pop()
                    if variant == "failed":
                        evidence[1].update(status="UNKNOWN", reason="No measurement")
                    if variant == "unpinned":
                        evidence[1]["provisions"].clear()
                    if variant == "duplicate":
                        evidence.append(evidence[1])
                    return dict(task, work_revision="R7", required_evidence=evidence, sections=[
                        dict(kind="answer", data=dict(question="Which interface?", answers=[feature],
                                                       locator="sheet 4"))])
                def ordinary(path, rev, data):
                    path.write_text(feature)
                    return rev
                directory = self.root / case / variant
                directory.mkdir(parents=True)
                result = comparison.investigate_and_compare(request, directory/"report.md", investigate,
                                                            ordinary, revision="R7", procedure=procedure)
                self.assertEqual(result["comparable"], variant == "both", result)
                questions = result["question_groups"][0]["questions"]
                self.assertEqual(questions[0]["status"], "PASS")
                self.assertNotEqual(questions[0]["identity"], questions[1]["identity"])
                self.assertEqual(len(result["current"]["coverage_gaps"]), int(variant != "both"))
                self.assertEqual(result["current"]["coverage_gaps"], result["pipeline"]["coverage_gaps"])

    def test_verify_an_archived_attempt_only_within_its_own_run(self):
        from harness.state import digest
        archive = self.root / "archive"
        archive.mkdir()
        for name in ("report.md", "report.pipeline.md", "result.json"):
            path = self.root / name
            path.write_bytes(b"corrected")
            receipt = dict(path=str(path), sha256=digest(b"original"))
            saved = archive / name
            self.assertFalse(comparison.verify_document(receipt, directory=archive))
            saved.write_bytes(b"original")
            self.assertTrue(comparison.verify_document(receipt, directory=archive))
            self.assertFalse(comparison.verify_document(receipt))
            saved.write_bytes(b"corrected")
            self.assertFalse(comparison.verify_document(receipt, directory=archive))
            saved.unlink()
            saved.symlink_to(path)
            self.assertFalse(comparison.verify_document(dict(receipt, sha256=digest(b"corrected")),
                                                        directory=archive))


class IndependentScope(unittest.TestCase):
    def test_project_duties_and_reader_gaps(self):
        for case, proof in (("upgrade", "rollback log"), ("shaft", "contact trace"), ("alarm", "trip record")):
            duty = dict(id=case, target=case, criterion="Verify function", evidence_requirement=proof,
                        source_revision="spec7")
            request = dict(request_id=case, original_request="Review " + case)
            baseline = dict(request_id=case, work_revision="R7", source_revision="procedure7",
                            expected_checks=[duty])
            for variant in ("complete", "absent", "blank", "inconclusive"):
                with self.subTest(case=case, variant=variant), TemporaryDirectory() as root:
                    def investigate(task):
                        self.assertEqual(task.pop("expected_checks"), [duty])
                        task.pop("original_request")
                        row = dict(duty, revision="R7", execution="ran", evidence_status="complete",
                                   verdict="PASS", evidence=[proof])
                        if variant == "blank":
                            row.update(evidence=" ")
                        if variant == "inconclusive":
                            row.update(evidence=[], verdict="UNKNOWN")
                        return dict(task, work_revision="R7", check_results=[] if variant == "absent" else [row],
                                    sections=[dict(kind="answer", data=dict(question="Which record?",
                                                                           answers=[case], locator="sheet 4"))])

                    def write(path, rev, data):
                        self.assertEqual(data["expected_checks"], [duty])
                        path.write_text(case)
                        return rev

                    receipt = comparison.investigate_and_compare(
                        request, Path(root)/"report.md", investigate, write, revision="R7", scope_baseline=baseline)
                    self.assertEqual(receipt["coverage_complete"], variant == "complete")
                    self.assertEqual(receipt["scope_source_revision"], "procedure7")
                    body = Path(receipt["pipeline"]["path"]).read_text()
                    self.assertEqual(body.count("Verify function"), int(variant != "complete"))
                    if variant == "inconclusive":
                        self.assertIn(proof, body)
                        self.assertEqual(len(receipt["incomplete_checks"]), 2)

    def test_scope_identity(self):
        duty = dict(id="one", target="pump", criterion="Check flow")
        request = dict(request_id="job", expected_checks=[duty])
        baseline = dict(request_id="job", work_revision="A", source_revision="s", expected_checks=[duty])
        for change in (dict(request_id="other"), dict(work_revision="B"), dict(expected_checks=[]),
                       dict(expected_checks=[duty, duty]), dict(expected_checks=[dict(duty, target="fan")])):
            with self.assertRaises(ValueError):
                comparison._scope_inputs(request, dict(baseline, **change), "A")
        self.assertEqual(comparison._scope_inputs(request, baseline, "A"), [duty])
        gaps = [dict(id=i, criterion="Check flow", missing="no record") for i in ("one", "two")]
        self.assertEqual(comparison._reader_gaps(gaps, []).count("Check flow"), 2)

    def test_only_unique_linked_findings_supply_missing_proof(self):
        for fact in ("load", "voltage", "installed version"):
            gaps = [dict(id="a", criterion="Verify duty", missing="no record")]
            expected = [dict(id="a", finding_id="b")]
            row = dict(id="b", verdict="UNKNOWN", missing_facts=[dict(fact=fact)],
                       action="Measure again", check="Compare with requirement")
            for rows in ([row], [row, row], [dict(row, id="c")], [dict(row, verdict="PASS")]):
                body = comparison._reader_gaps(gaps, expected, rows)
                for value in (fact, row["action"], row["check"]):
                    self.assertEqual(value in body, rows == [row])

    def test_scoped_evidence_is_local(self):
        for heading, fact in (("Pressure", "25 kPa"), ("Upgrade", "release B"), ("Support", "0.5 mm")):
            with TemporaryDirectory() as root:
                path = Path(root) / "report.md"
                duty = dict(id="a", required_sections=[dict(heading=heading, literals=[fact])])
                for content in [fact, "### Detail\n" + fact, "**" + fact + "**"]:
                    path.write_text("## " + heading + "\n" + content)
                    self.assertFalse(comparison._publication_checks(path, [duty]))
                for content in ["## Other\n" + fact, "<!-- " + fact + " -->", "~~~\n" + fact + "\n~~~",
                                "[link](" + fact + ")", "## " + heading + "\n" + fact]:
                    path.write_text("## " + heading + "\n" + content)
                    self.assertTrue(comparison._publication_checks(path, [duty]))

    def test_independent_subject_and_evidence_survive_both_writers(self):
        for subject in ("Cooling line", "Batch upload", "Cutoff switch"):
            criterion = dict(id="one", target=subject, subject=subject, criterion="Inspect",
                             finding_evidence_digest=comparison.digest([subject]))
            check = dict(criterion, revision="r", verdict="PASS", evidence=[subject])
            good = dict(id="one", subject=subject, verdict="PASS", evidence=[subject])
            for rows in ([good], [], [dict(good, subject="other")], [dict(good, evidence=["other"])],
                         [good,good]):
                issues, _ = comparison._check_scope([criterion], dict(check_results=[check],delivery=rows), "r")
                self.assertEqual(bool(issues), rows != [good])

    def test_both_writers_cannot_omit_local_evidence(self):
        for name in ("line", "upload", "switch"):
            with TemporaryDirectory() as folder:
                path = Path(folder)/"readme.md"
                expected = [dict(id=name, required_sections=[dict(heading=name, literals=["critical value"])])]
                def ordinary(filename, revision):
                    filename.write_text("## Overview\ncritical value")
                    return revision
                result = comparison.compare_reports(mixed_case(), path, ordinary,
                                                    revision="R2", publication_checks=expected)
                self.assertFalse(result["comparable"])
                self.assertEqual(result["shared_publication_gaps"],
                                 [dict(id=name, missing="unique required heading", heading=name)])
                for branch in ("current","pipeline"):
                    self.assertTrue(comparison.verify_document(result[branch]))

    def test_shared_omission_geometry_and_delivery_identity_have_independent_witnesses(self):
        from copy import deepcopy
        profile = {"height_mm": 18, "datum": "bearing"}
        duty = dict(id="support", target="foot A", finding_id="support", criterion="Check bearing",
                    region="visible", scope_source="drawing 7", permitted_operations=["inspect"],
                    evidence_digest=comparison.digest(profile), finding_evidence_digest=comparison.digest(profile))
        baseline = dict(request_id="job", work_revision="R", source_revision="drawing 7", expected_checks=[duty])
        expected = comparison._scope_inputs(dict(request_id="job", expected_checks=[]), baseline, "R")
        check = dict(duty, verdict="PASS", revision="R", evidence=profile)
        del check["evidence_digest"]
        finding = dict(duty, identity="foot A", evidence=profile, verdict="PASS")
        for change in ("none", "alias", "renamed", "missing", "geometry", "omitted"):
            with self.subTest(change=change):
                row, result = deepcopy(finding), deepcopy(check)
                criteria = deepcopy(expected)
                if change in ("alias", "renamed"):
                    row["identity"] = "support A"
                    row["identity_aliases"] = ["support A"]
                    if change == "alias":
                        criteria[0]["identity_aliases"] = ["support A"]
                if change == "missing":
                    del row["identity"]
                if change == "geometry":
                    row["evidence"]["height_mm"] = result["evidence"]["height_mm"] = 22
                findings = dict(delivery=[row], check_results=[result]) if change != "omitted" else {}
                gaps, _ = comparison._check_scope(criteria, findings, "R")
                self.assertEqual(bool(gaps), change not in ("none", "alias"))
                if change in ("renamed", "missing"):
                    self.assertIn("identity", gaps[0]["missing"])
                    _, isolated = comparison._reconcile_inventory(criteria, findings)
                    self.assertEqual(len(isolated), 1)
                    self.assertFalse(findings["delivery"])

    def test_reverse_scope_keeps_independent_work(self):
        for name in ("seal", "accounting import", "oscillator"):
            item = dict(id=name, region="visible", permitted_operations=["inspect"])
            other = dict(id="control")
            duties = [item, dict(item, id="second", finding_id=name), other]
            for change in ({}, {"region":"hidden"}, {"permitted_operations":["inspect","advise"]},
                           {"id":"outside"}, {"id":None}):
                row = dict(item, **change)
                findings = dict(delivery=[row, other], check_results=[item, other])
                issues, isolated = comparison._reconcile_inventory(duties, findings)
                self.assertEqual(findings["delivery"], [other] if change else [item,other])
                self.assertEqual(bool(issues), bool(change))
                if change:
                    self.assertEqual(isolated[0]["digest"], comparison.digest(row))
                findings["check_results"].append(dict(id="new"))
                _, isolated = comparison._reconcile_inventory(duties, findings)
                self.assertEqual(isolated[0]["field"], "check_results")
                self.assertEqual(findings["check_results"], [item,other])

    def test_duplicates_and_empty_proof_do_not_hide_independent_results(self):
        for name in ("reservoir", "gain", "handover"):
            for key in ("delivery","check_results"):
                first = dict(id=name)
                other = dict(id="other")
                findings = {key:[first, other, dict(first)]}
                issues, held = comparison._reconcile_inventory([first, other], findings)
                self.assertEqual(len(held),2)
                self.assertEqual(findings[key],[other])
            duty = dict(id=name, target=name, criterion="Verify")
            for proof in ([" "], [{}], [{"record":[None]}], [{"value":0}]):
                row = dict(duty, verdict="PASS", revision="R", evidence=proof)
                gaps, _ = comparison._check_scope([duty],dict(check_results=[row]),"R")
                self.assertEqual(bool(gaps),proof != [{"value":0}])

    def test_pipeline_diagnostic_cannot_replace_the_finding(self):
        for name in ("Intake fan", "Route filter", "Duty cycle"):
            with TemporaryDirectory() as folder:
                path = Path(folder)/"readme.md"
                case = mixed_case()
                case["coverage_gaps"] = [dict(id="omitted", criterion=name, missing="missing finding")]
                duty = dict(id="omitted", required_literals=[name])
                def ordinary(filename, revision):
                    filename.write_text("Other subjects")
                    return revision
                result = comparison.compare_reports(case, path, ordinary, revision="R2", publication_checks=[duty])
                self.assertIn(name, Path(result["pipeline"]["path"]).read_text())
                self.assertEqual(result["shared_publication_gaps"][0]["value"], name)

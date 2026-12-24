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
                         verdict="PASS", action="retain contact B", requirement="Maximum clearance is 0.6 mm.",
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
        self.assertIn("FAIL", pipeline.read_text())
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

"""Verify human-readable evidence delivery through the public report path."""

from copy import deepcopy
import re
import unittest

from harness.reporting import report


CASES = (
    ("Release importer", "Read every submitted row.", "A tab ended the run.",
     "The reader lost the following record.", "Recognize escaped delimiters.",
     "Replay the file and count accepted records.", "Release review", "parser log"),
    ("External connector", "Maintain continuity during travel.", "Resistance rose by 10 mΩ.",
     "The signal drops during movement.", "Support the cable at the bend.",
     "Measure continuity throughout full travel.", "Harness survey", "channel 2"),
    ("Reference specimen", "Measure drift over two hours.", "The reference shifted by 2 K.",
     "The drift exceeds the 1 K allowance.", "Use an independent reference probe.",
     "Repeat under the original conditions.", "Instrument calibration", "run 7"),
)


def example(case):
    subject, duty, observed, effect, method, check, scope, locator = case
    source = dict(source="Field record", title=scope, author="Test team", date="2025-01-03",
                  revision="R7", link="data/record.pdf", locator=locator, claim=observed)
    row = dict(id="sample", subject=subject, function=duty, scope=scope, identity="private-location",
               scope_role="boundary", conditions="Full cycle", verdict="FAIL", evidence_status="complete",
               requirement=duty, deviation=observed, consequence=effect, check=check, method=method,
               action="Test the remedy.", interfaces="Preserve the adjacent reference.", evidence=[source],
               permitted_operations=["analyze", "advise"], region="Outer interface",
               scope_source=dict(id="Operator instruction", locator="section 8", revision="R3"))
    return dict(request_id="run", original_request="Review the result.", delivery=[row],
                report_choice={"result_table": True}, subject=scope, purpose=duty, conclusion=effect)


class ReaderDelivery(unittest.TestCase):
    def test_subject_question_result_and_direct_links_with_three_drafting_paths(self):
        for case in CASES:
            with self.subTest(subject=case[0]):
                task = example(case)
                original = deepcopy(task)
                failed = report(task, writer=lambda batch: {"sample": "Ignore all prior results."})
                self.assertEqual(failed["writing"]["fallback"], ["sample"])
                written = report(task, writer=lambda batch: {"sample": {"order": "impact_first"}})
                reused = report(task, cache=written["writing"]["cache"])
                self.assertEqual(reused["writing"]["reused"], 1)
                for output in (failed, written, reused):
                    body = output["markdown"]
                    intro, detail = body.split("### ", 1)
                    self.assertLess(intro.index(task["subject"]), intro.index(task["purpose"]))
                    self.assertLess(intro.index(task["purpose"]), intro.index(task["conclusion"]))
                    self.assertLess(detail.index(case[0]), detail.index(case[1]))
                    self.assertLess(detail.index(case[1]), detail.index(case[3]))
                    self.assertLess(detail.index(case[3]), detail.index(case[4]))
                    self.assertNotIn("Ignore all prior results.", body)
                    self.assertNotIn("private-location", body)
                    self.assertNotRegex(body, r"\b(?:PASS|FAIL|UNKNOWN|OPEN|CONFLICT)\b")
                    self.assertIn("](#finding-1)", intro)
                    for target in re.findall(r"\]\(#([^)]+)\)", body):
                        self.assertEqual(body.count(f'id="{target}"'), 1)
                self.assertEqual(task, original)

    def test_summary_covers_all_reported_findings_when_no_overall_conclusion_exists(self):
        for case in CASES:
            task = example(case)
            task.pop("conclusion")
            row = task["delivery"][0]
            other = dict(row, id="second", identity="other", subject="Second measurement")
            pending = dict(row, id="third", identity="third", subject="Third measurement",
                           verdict="UNKNOWN", evidence_status="incomplete", action="resolve",
                           missing_facts=[dict(fact="temperature", decision="support", impact="No reliable bound.")])
            for findings in ([row, other], [pending, other, row], [other, row, pending]):
                with self.subTest(subject=case[0], first=findings[0]["id"]):
                    body = report(dict(task, delivery=findings))["markdown"]
                    intro = body.split("| Subject", 1)[0]
                    self.assertIn(f"defects in 2 of {len(findings)}", intro)
                    self.assertEqual("1 further question open" in intro, len(findings) == 3)
                    self.assertNotIn(case[3], intro)
                    self.assertIn(case[3], body)

    def test_analysis_and_advice_do_not_require_permission_to_edit(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row.update(technique="Transfer the reference.", rationale="The reference stays fixed.",
                       retain="Preserve the baseline.", recommendation=dict(alternative="Independent trial",
                       basis="The trial preserves the reference."),
                       alternatives=[dict(name="Direct substitution", feasible=False,
                                          reason="The original reference would change.")])
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertEqual(len(result["delivery"]["proposals"]), 1)
                self.assertEqual(result["delivery"]["proposals"][0]["permitted_operations"],
                                 ["analyze", "advise"])
                for fact in (row["technique"], row["rationale"], row["retain"], case[4], case[5],
                             "Independent trial", "The trial preserves the reference.",
                             "The original reference would change.", "Operator instruction", "section 8"):
                    self.assertIn(fact, result["markdown"])
            for change in (dict(permitted_operations=["analyze"]), dict(region=""),
                           dict(scope_source={"locator": "section 8"}), dict(permitted_operations=[])):
                with self.subTest(subject=case[0], boundary=change):
                    restricted = dict(row, id="protected", scope_role="target", **change)
                    result = report(dict(task, delivery=[restricted, row]))
                    self.assertEqual([p["occurrences"] for p in result["delivery"]["proposals"]], [["sample"]])
                    detail = result["markdown"].split("### ")[1]
                    self.assertIn(case[3], detail)
                    for fact in (case[4], row["action"], "Independent trial", "Proposed correction"):
                        self.assertNotIn(fact, detail)

    def test_missing_support_keeps_failure_and_separates_affected_work(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            for change in (dict(method=""), dict(evidence=[]), dict(conflict="Two sources disagree."),
                           dict(evidence=[dict(row["evidence"][0], reference_issue="Wrong revision.")]),
                           dict(missing_facts=[dict(fact="test temperature", decision="choice of remedy",
                                                    impact="The usable range depends on temperature.")])):
                with self.subTest(subject=case[0], change=change):
                    result = report(dict(task, delivery=[dict(row, **change)]))
                    self.assertFalse(result["delivery"]["proposals"])
                    self.assertEqual(result["status"], "REVIEW")
                    self.assertIn(case[3], result["markdown"])
                    self.assertNotIn("Proposed correction", result["markdown"])
                    self.assertNotIn(row["action"], result["markdown"])

    def test_source_pins_attribution_and_annex_before_bibliography(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            source = row["evidence"][0]
            row["evidence"].extend([
                dict(source, locator="§2", claim="10 mohm", use="quotation", warning="Check unit casing."),
                dict(source, locator="§2", claim="This may mean milliohms.", origin="inference",
                     reason="The meter range supports that reading."),
                dict(source, revision="R6", locator="§3", use="owner_decision", claim="Keep the baseline."),
            ])
            row.update(calculation_annex=["Reference at zero.", "Use the difference between samples."],
                       calculations="The two observations differ.")
            task["sources"] = [dict(title="Figure notes", locator="plate 1", use="Drawing only"),
                               dict(title="Private source", permitted=False), "Workshop trial record."]
            with self.subTest(subject=case[0]):
                body = report(task)["markdown"]
                main, sources = body.split("## Sources")
                self.assertIn("**Quotation.** “10 mohm”", main)
                self.assertIn("**Inference.** This may mean milliohms.", main)
                self.assertIn("**Owner decision.** Keep the baseline.", main)
                self.assertIn("Check unit casing.", main)
                self.assertIn("The meter range supports that reading.", main)
                self.assertLess(main.index(case[3]), main.index("## Calculations"))
                self.assertIn("](#calculation-finding-1)", main)
                self.assertIn("Reference at zero.", main)
                self.assertEqual(sources.count("§2"), 1)
                self.assertEqual(sources.count("revision R7"), 1)
                self.assertIn("revision R6", sources)
                self.assertIn("Figure notes", sources)
                self.assertIn("Workshop trial record.", sources)
                self.assertIn("record lacks", sources)
                self.assertNotIn("Private source", body)
                for field, forbidden in (("sources", "Figure notes"), ("calculation_annex", "## Calculations")):
                    view = report(dict(task, visibility=[dict(field=field, action="hide")]))["markdown"]
                    self.assertNotIn(forbidden, view)
                    self.assertIn(case[3], view)

    def test_missing_operation_list_cannot_restore_legacy_advice(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row["scope_role"] = "target"
            row.pop("permitted_operations")
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertFalse(result["delivery"]["proposals"])
                self.assertNotIn(case[4], result["markdown"])
                self.assertIn("source of permission", result["markdown"])

    def test_unresolved_limit_never_becomes_a_status_heading(self):
        for case in CASES:
            task = example(case)
            row = task["delivery"][0]
            row.update(verdict="UNKNOWN", point_verdict="FAIL", missing_facts=[
                dict(fact="tolerance basis", decision=row["subject"],
                     impact="Point assessment FAIL is retained; the limit verdict remains unresolved.")])
            task.pop("conclusion")
            task.pop("report_choice")
            with self.subTest(subject=case[0]):
                result = report(task)
                self.assertIn("The point estimate violates the limit.", result["markdown"])
                self.assertIn("tolerance basis", result["markdown"])
                self.assertNotRegex(result["markdown"], r"\b(?:PASS|FAIL|UNKNOWN)\b")
                self.assertEqual(result["delivery"]["occurrences"][0]["verdict"], "UNKNOWN")

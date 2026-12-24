"""Exercise project-specific presentation choices on generic observations."""

import unittest
from copy import deepcopy

from harness.reporting import report
from test_reporting_reader import CASES, example


class ProjectChoices(unittest.TestCase):
    def task(self, case):
        task = example(case)
        row = task["delivery"][0]
        row.update(terms=[dict(original="圧力", transliteration="atsuryoku", translation="pressure",
                               source="Test dictionary 7")],
                   correction_steps=[dict(operation="Isolate the sample", reason="Preserve the control.",
                                          check="Check the reference."),
                                     dict(operation="Repeat the trial", reason="Test repeatability.")],
                   calculation_annex="Compare both trials.")
        source = row["evidence"][0]
        source["use"] = "source"
        row["evidence"].append(dict(source, use="method_only", claim="Compare to a reference."))
        task["report_choice"]["markdown_only"] = True
        return task

    def test_selected_presentation(self):
        for case in CASES:
            task = self.task(case)
            saved = deepcopy(task)
            for writer in (None, lambda _: {"sample": {"order": "impact_first"}}, lambda _: {}):
                with self.subTest(case=case[0], writer=writer):
                    response = report(task, writer=writer)
                    body = response["markdown"]
                    self.assertNotIn("<a ", body)
                    for item in ("圧力 · atsuryoku · pressure", "Test dictionary 7", "](#sources)",
                                 "](#calculations)", "1. **Isolate the sample**", "2. **Repeat the trial**",
                                 "Preserve the control.", "Check the reference.", "Test repeatability.",
                                 "Claim from " + case[6], "Method precedent from " + case[6]):
                        self.assertIn(item, body)
                    self.assertLess(body.index(case[0]), body.index("1. **Isolate"))
                    self.assertEqual(task, saved)

    def test_invalid_details_preserve_other_findings_and_originals(self):
        for case in CASES:
            for field, value in (("terms", [dict(original="word")]), ("correction_steps", ["wrong"]),
                                 ("correction_steps", [dict(operation="Change", reason=" ")]),
                                 ("terms", {})):
                task = self.task(case)
                row = task["delivery"][0]
                task["delivery"].append(dict(row, subject="Independent finding", id="second"))
                row[field] = value
                result = report(task)
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["gaps"][0]["kind"], field)
                self.assertEqual(result["delivery"]["occurrences"][0][field], value)
                self.assertIn("Independent finding", result["markdown"])
                self.assertIn("Isolate the sample", result["markdown"])

    def test_unresolved_checks_do_not_publish_repair_steps(self):
        for case in CASES:
            for change in (dict(permitted_operations=["analyze"]), dict(evidence=[]),
                           dict(conflict="The observations disagree."), dict(verdict="UNKNOWN")):
                task = self.task(case)
                task["delivery"][0].update(change)
                body = report(task)["markdown"]
                self.assertNotIn("Isolate the sample", body)
                self.assertIn(case[0], body.split("### ", 1)[0])
                self.assertIn("Test dictionary 7", body)

    def test_missing_impact_does_not_remove_unresolved_finding(self):
        for case in CASES:
            task = self.task(case)
            row = task["delivery"][0]
            row.update(verdict="UNKNOWN", consequence="", deviation="", missing_facts=[
                dict(fact="limits", decision="choice of method", impact="No verified limit.")])
            body = report(task)["markdown"]
            self.assertIn("No verified limit.", body.split("### ", 1)[0])

    def test_share_only_identical_procedures(self):
        for case in CASES:
            task = self.task(case)
            task['report_choice']['shared_method'] = True
            first = task['delivery'][0]
            other = dict(deepcopy(first), id="other", subject="Other subject", identity="other location")
            task["delivery"].append(other)
            for key, value in [(None,None), ("conditions","second trial"), ("check","Repeat."),
                               ("region","Another region"), ("requirement","Different criterion.")]:
                task["delivery"][1] = dict(other, **({key:value} if key else {}))
                body = report(task)["markdown"]
                self.assertEqual("Method for all listed observations" in body, key is None)
                self.assertIn("Other subject",body)
                self.assertIn(first["subject"],body)

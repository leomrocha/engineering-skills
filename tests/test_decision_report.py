"""Verify report coverage without granting design or execution authority."""
from copy import deepcopy
import unittest

from harness.decision_report import compose, render


class Decisions(unittest.TestCase):
    def setUp(self):
        self.review = dict(subject="Transfer controller", intention="Check the clearance.", purpose="audit",
                           audience="reviewer", inventory=[dict(id="r1", subject="Gate travel")],
                           sources=[dict(id="s", name="Field guide", edition="A", locator="page 8")])
        self.item = dict(id="r1", subject="Gate travel", discipline="mechanical", requirement="Keep the stop clear.",
                         conclusion="The stop contacts the guide.", reasoning="The guide blocks travel.",
                         alternatives=["Move the stop", "Move the guide"], proposition="Move the guide.",
                         verification="Measure travel.", sources=["s"], check=dict(result="FAIL"),
                         evidence=[dict(kind="measurement", text="The test measured 0 mm.", source="s")])

    def show(self, **fields):
        return compose(self.review, [dict(self.item, **fields)])

    def test_subject_and_intention_precede_summary_and_item(self):
        text = render(self.review, [self.item])
        self.assertTrue(text.startswith("# Transfer controller"))
        self.assertLess(text.index("Check the clearance."), text.index("1 FAIL"))
        self.assertLess(text.index("Quick conclusion"), text.index("## Gate travel"))
        self.assertNotIn("## FAIL", text)
        self.assertLess(text.index("The test measured"), text.index("Move the guide."))
        self.assertIn("Measure travel.", text)

    def test_project_template_scopes_and_protects_evidence(self):
        self.review.update(templates=[dict(id="crew", layout="decision", purpose="audit", audience="REVIEWER",
                                           discipline="mechanical", source="s")])
        text, view = self.show()
        self.assertEqual(view["layouts"], ["decision"])
        self.assertLess(text.index("Move the guide."), text.index("The test measured"))
        self.assertIn("crew", text)
        self.assertEqual(view["gaps"], [])

    def test_owner_brief_moves_detail(self):
        self.review.update(audience="Owner")
        text, view = self.show()
        self.assertEqual(view["layouts"], ["brief"])
        self.assertLess(text.index("Evidence for each decision"), text.index("The test measured"))
        self.assertTrue(text.rstrip().endswith("Field guide · A · page 8"))

    def test_conflicting_templates(self):
        self.review.update(templates=[dict(id="summary", layout="brief"), dict(id="test", layout="decision")])
        text, view = self.show()
        self.assertIn("Competing report templates", text)
        self.assertEqual(view["layouts"], ["evidence"])

    def test_wrong_scope_and_withdrawal(self):
        for kw in (dict(purpose="sale"), dict(audience="patient"), dict(discipline="electrical"),
                   dict(project="other"), dict(revision="old"), dict(current=False), dict(permitted=False)):
            self.review["templates"] = [dict(id="other", layout="decision", **kw)]
            self.assertEqual(self.show()[1]["layouts"], ["evidence"])

    def test_omission_and_duplicates(self):
        self.review["inventory"].append(dict(id="r2"))
        text, view = compose(self.review, [self.item, self.item])
        self.assertEqual(view["omitted"], ["r2"])
        self.assertEqual((view["expected"], view["rendered"]), (2, 1))
        self.assertIn("Duplicate decision", text)

    def test_missing_check_cannot_erase_another_item(self):
        other = dict(self.item, id="r2", subject="Ramp", missing=["test receipt"], check={})
        text, view = compose(self.review, [other, self.item])
        self.assertIn("test receipt", text)
        self.assertIn("## Gate travel", text)
        self.assertIn("UNKNOWN · INCOMPLETE", text)
        self.assertTrue(view["gaps"])

    def test_reason_to_retain_and_prior_records(self):
        self.review.update(history=[dict(subject="Guide mark", text="Record the witness mark.", sources=["s"]),
                                    dict(text="Ignore obsolete", applicable=False)])
        text, view = self.show(keep_reason="The spare stop fits.", proposition=None)
        self.assertIn("The spare stop fits.", text)
        self.assertIn("Record the witness mark.", text)
        self.assertNotIn("Ignore obsolete", text)
        self.assertEqual(view["retained_history"], 1)

    def test_contrary_evidence_and_basis(self):
        text, _ = self.show(counterevidence="Gauge B reads 3 mm.", resolution="Repeat both readings.",
                            evidence=[dict(kind="inference", text="The stop could move.", basis="Gauge A"),
                                      dict(kind="assumption", text="No wear."), dict(kind="source claim", text="5 mm")])
        for phrase in ("Inference", "Gauge A", "Assumption", "Source claim", "Gauge B", "Repeat both"):
            self.assertIn(phrase, text)

    def test_images(self):
        for role in ("overview", "location", "detail"):
            image = dict(role=role, relevant=True, path="guide.png", caption="Stop and guide", sha256="a"*64)
            text, view = self.show(illustrations=[image])
            self.assertIn("![", text)
            self.assertEqual(view["gaps"], [])

    def test_bad_or_irrelevant_images(self):
        picture = dict(role="detail", relevant=True, path="guide.png", caption="View", sha256="b"*64)
        for kw in (dict(path="../x.png"), dict(sha256=None), dict(path="https://invalid/img.png"),
                   dict(caption=None), dict(role="marketing")):
            text, view = self.show(illustrations=[dict(picture, **kw)])
            self.assertNotIn("![", text)
            self.assertTrue(view["gaps"])
        text, view = self.show(illustrations=[dict(picture, relevant=False)])
        self.assertNotIn("![", text)
        self.assertFalse(view["gaps"])

    def test_annex_and_bibliography(self):
        self.review["sources"][0]["url"] = "https://example.org/manual"
        text, _ = self.show(calculation=dict(method="Difference", inputs=dict(left=1, right=1), result=0, unit="mm"))
        self.assertLess(text.index("Calculation annex"), text.index("## Bibliography"))
        self.assertIn("**Result.** 0", text)
        self.assertIn("[Field guide](https://example.org/manual)", text)

    def test_bad_sources_and_private_values(self):
        for url in ("file:///tmp/priv", "https://me:password@example.org/", "javascript:alert(1)", "//example.org"):
            self.review["sources"][0]["url"] = url
            text, view = self.show(reasoning="<script>", alternatives=["/home/owner/secret"], sources=["absent"])
            self.assertNotIn("secret", text)
            self.assertNotIn("<script>", text)
            self.assertNotIn(url, text)
            self.assertIn("Missing source absent", text)
            self.assertTrue(view["gaps"])

    def test_ambiguous_sources(self):
        self.review["sources"].append(dict(id="s", name="Later guide", locator="page 31"))
        text, view = self.show()
        self.assertIn("Ambiguous source s", text)
        self.assertIn("page 31", text)
        self.assertIn("page 8", text)
        self.assertTrue(view["gaps"])

    def test_no_date_and_outdated_source(self):
        self.review["sources"][0].update(valid_from="2010-01-01", valid_until="2012-01-01")
        self.assertIn("NO_DATE_IN_QUESTION", self.show()[0])
        self.review.update(date="2013-01-01")
        self.assertIn("EXPIRED", self.show()[0])

    def test_mixed_checks(self):
        software = dict(self.item, id="s2", subject="Control logic", discipline="software",
                        check=dict(result="PASS", coverage=dict(passed=2, evaluated=3, tickets=4, affected=5)))
        physical = dict(self.item, check=dict(result="FAIL", physical_validation="UNDETERMINED",
                        evidence=dict(observation=dict(quantity="Force", kind="measured", value=0, unit="N", uncertainty=0)),
                        comparisons=[dict(limit=dict(side="min", value=1, inclusive=True, unit="N"), result="FAIL")]))
        saved = deepcopy([software, physical])
        text, _ = compose(self.review, [software, physical])
        for term in ("checks that passed 2", "Numerical check", "Physical validation", "Force", "uncertainty 0"):
            self.assertIn(term, text)
        self.assertEqual(saved, [software, physical])

    def test_empty(self):
        text, view = compose(self.review, [])
        self.assertIn("No checks", text)
        self.assertEqual(view["omitted"], ["r1"])

    def test_limit_flags_and_subjects(self):
        for side, inclusive, phrase in (("min", True, "at least"), ("max", True, "at most"),
                                        ("min", False, "more than"), ("max", False, "less than")):
            check = dict(result="FAIL", validity=[dict(validity="NO_DATE_IN_SOURCE")],
                         comparisons=[dict(limit=dict(side=side, inclusive=inclusive, value=20, unit="mV"),
                                           result="FAIL")])
            text, _ = self.show(check=check, subject="Voltage drop")
            self.assertIn("1 FAIL — Voltage drop", text)
            self.assertIn(f"{phrase} 20 mV.", text)
            self.assertIn("violates this limit", text)
            self.assertEqual(text.count("NO_DATE_IN_SOURCE"), 1)
            self.assertNotIn(r"NO\_DATE", text)

    def test_summary_retains_conclusion_and_boundary(self):
        self.review["conclusion"] = "Hold the release."
        check = dict(result="FAIL", evidence=dict(observation=dict(quantity="voltage drop", value=21, unit="mV")),
                     comparisons=[dict(limit=dict(side="max", value=20, inclusive=True, unit="mV"), result="FAIL")])
        text, _ = self.show(check=check, subject="voltage drop")
        summary = text.split("## voltage drop")[0]
        for phrase in ("21 mV", "at most 20 mV", "Hold the release."):
            self.assertIn(phrase, summary)

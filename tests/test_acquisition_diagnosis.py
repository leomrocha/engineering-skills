"""Wave 7 diagnosis through real local gap groups and recovery replies."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest

from kb.acquisition_diagnosis import diagnose

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kb"))
import gaps  # noqa: E402
import search_recovery  # noqa: E402


def request(**changes):
    checks = dict(inventory="pass", access="pass", configuration="pass", integration="pass",
                  selection="pass", content="missing")
    evidence = dict(checked=["project", "kb", "procedures", "sources"], checks=checks)
    return dict(dict(project="demo", discipline="mechanical", kb="manual", revision=2, target="bearing data",
                     requirement="R-1", question="Which edition gives the force?", sources=["manual-A"],
                     conditions={"unit": "N"}, evidence=evidence), **changes)


def recovery(cause="insufficient-evidence", records=None, **changes):
    rows = records or []
    return search_recovery.recovery_page(dict(records=rows, causes=[dict(kb="manual", cause=cause)],
                                              steps=[], page=dict(total=len(rows), offset=0, limit=1)), None) | changes


class Diagnosis(unittest.TestCase):
    def test_missing_content_preserves_scope_and_no_permission(self):
        item = request()
        original = deepcopy(item)
        reply = diagnose(item)
        self.assertEqual(item, original)
        self.assertTrue(reply["eligible"])
        self.assertEqual(reply["causes"], ["content_gap"])
        proposal = reply["proposal"]
        self.assertEqual(proposal["target"], dict(kb="manual", change="bearing data"))
        self.assertEqual(proposal["authority"], "NONE")
        self.assertEqual(proposal["candidate_sources"], ["manual-A"])
        self.assertEqual(proposal["conditions"], {"unit": "N"})
        self.assertIsNone(proposal["estimated_effort"])
        self.assertEqual(len(proposal["options"]), 3)

    def test_missing_software_method_instead_of_data(self):
        item = request(discipline="software", question="Which migration handles the earlier schema?")
        item["evidence"]["checks"].update(content="pass", method="missing", execution="not_applicable")
        item["evidence"].update(estimated_effort={"seconds": 0}, expected_benefit="Avoid a write in the old schema")
        reply = diagnose(item)
        self.assertEqual(reply["causes"], ["method_gap"])
        self.assertEqual(reply["proposal"]["estimated_effort"], {"seconds": 0})
        self.assertEqual(reply["proposal"]["expected_benefit"], "Avoid a write in the old schema")

    def test_existing_answer_needs_no_search(self):
        item = request()
        item["evidence"]["checks"]["content"] = dict(result="PASS", evidence="S1 page 3")
        reply = diagnose(item)
        self.assertEqual(reply["status"], "PASS")
        self.assertEqual(reply["check_evidence"], {"content": "S1 page 3"})
        self.assertFalse(reply["eligible"])
        self.assertIsNone(reply["proposal"])

    def test_empty_reply_never_proves_a_gap(self):
        item = request()
        item["evidence"]["recovery"] = recovery()
        del item["evidence"]["checks"]["content"]
        self.assertFalse(diagnose(item)["eligible"])
        item["evidence"]["checks"]["content"] = "missing"
        self.assertTrue(diagnose(item)["eligible"])

    def test_each_local_fault_prevents_research_until_recovery(self):
        for step in ("inventory", "access", "configuration", "integration", "selection", "retrieval",
                     "rule", "units", "inputs", "calculations", "scripts", "libraries", "execution", "interpretation"):
            with self.subTest(step=step):
                item = request()
                checks = item["evidence"]["checks"]
                checks[step] = "fail"
                reply = diagnose(item)
                self.assertIn(step, reply["owners"])
                self.assertFalse(reply["eligible"])
                self.assertIsNone(reply["proposal"])
                self.assertEqual(reply["reported_gaps"], ["content_gap"])
                checks[step] = "pass"
                self.assertTrue(diagnose(item)["eligible"])

    def test_missing_local_sources_and_unverified_coverage(self):
        for key in ("project", "kb", "procedures", "sources"):
            with self.subTest(key=key):
                item = request()
                item["evidence"]["checked"].remove(key)
                reply = diagnose(item)
                self.assertFalse(reply["eligible"])
                self.assertIn("evidence." + key, reply["missing"])

    def test_unknown_preconditions_or_inapplicable_inventory(self):
        for state in ("unknown", "not_applicable", True, None, {"result": "pass"}):
            with self.subTest(state=state):
                item = request()
                item["evidence"]["checks"]["inventory"] = state
                reply = diagnose(item)
                self.assertFalse(reply["eligible"])
                self.assertEqual(reply["information"], "INCOMPLETE")

    def test_wrong_revision_and_conflict_preserve_both_facts(self):
        item = request()
        item["evidence"].update(revision=1, conflicts=["edition A", "edition B"])
        reply = diagnose(item)
        self.assertEqual(reply["status"], "CONFLICT")
        self.assertEqual(reply["conflicts"], ["edition A", "edition B"])
        self.assertIn("stale_evidence", reply["causes"])
        self.assertIsNone(reply["proposal"])

    def test_partial_inputs_keep_other_diagnoses(self):
        item = request()
        item["evidence"].update(applicable=["scripts", "rule"])
        item["evidence"]["checks"].update(units="fail", libraries="missing")
        reply = diagnose(item)
        self.assertIn("checks.rule", reply["missing"])
        self.assertIn("checks.scripts", reply["missing"])
        self.assertIn("units", reply["causes"])
        self.assertIn("libraries", reply["causes"])

    def test_abbreviated_recovery_cannot_prove_absence(self):
        for broken in search_recovery.short_forms(recovery()):
            with self.subTest(reply=broken):
                item = request()
                item["evidence"]["recovery"] = broken
                self.assertFalse(diagnose(item)["eligible"])

    def test_limited_recovery_preserves_continuation_and_relevance(self):
        item = request()
        item["evidence"]["recovery"] = recovery("ranking-miss", [
            dict(kb="manual", id="A", step="written forms", kind="statement", limit="not an exact match"),
            dict(kb="manual", id="B", step="original passages", kind="passage")])
        # The producer supplies one page of records and the total before paging.
        reply = item["evidence"]["recovery"]
        reply["records"] = reply["records"][:1]
        item["evidence"]["recovery"] = search_recovery.recovery_page(reply, None)
        diagnosis = diagnose(item)
        self.assertEqual(diagnosis["local_recovery"]["next_offset"], 1)
        self.assertEqual(diagnosis["local_recovery"]["candidates"][0]["id"], "A")
        self.assertIn("ranking", diagnosis["causes"])
        self.assertFalse(diagnosis["eligible"])

    def test_recovery_producer_reports_an_unavailable_catalogue(self):
        item = request()
        item["evidence"]["recovery"] = search_recovery.recover(
            {}, {}, {"term": "bearing"}, [dict(kb="manual", outcome="unavailable")], [],
            lambda *_: self.fail("unexpected search"), lambda *_: self.fail("unexpected read"), seconds=0)
        reply = diagnose(item)
        self.assertIn("access", reply["causes"])
        self.assertIsNone(reply["proposal"])

    def test_incomplete_index_wrong_filter_unreadable_source_and_timeout(self):
        for cause, expected in (("indexing-incomplete", "inventory"), ("unsupported-argument", "selection"),
                                ("original-absent", "unavailable_source"), ("extraction-failed", "extraction")):
            with self.subTest(cause=cause):
                item = request()
                item["evidence"]["recovery"] = recovery(cause, steps=[dict(kb="manual", reason="timeout")])
                reply = diagnose(item)
                self.assertIn(expected, reply["causes"])
                self.assertIn("recovery.interrupted", reply["missing"])
                self.assertFalse(reply["eligible"])

    def test_inventory_producer_unreadable_database_and_limited_groups(self):
        with tempfile.TemporaryDirectory() as root:
            entry = dict(name="manual", db="missing.sqlite3", loop_dir="loop")
            item = request()
            item["evidence"]["gaps"] = gaps.gaps(root, entry)
            reply = diagnose(item)
            self.assertIn("unavailable_source", reply["causes"])
            self.assertIsNone(reply["proposal"])
            item["evidence"]["gaps"] = gaps.gaps(root, entry, limit=0)
            reply = diagnose(item)
            self.assertIn("inventory.remaining_groups", reply["missing"])
            self.assertIsNone(reply["proposal"])
            self.assertFalse((Path(root) / "missing.sqlite3").exists())

    def test_unrelated_defect_never_stops_a_different_requirement(self):
        item = request()
        item["evidence"]["gaps"] = [dict(kb="manual", not_listed=0, groups=[
            dict(kind="faulty_rule", items=["R-2"]), dict(kind="source_gap", items=["R-1"])])]
        reply = diagnose(item)
        self.assertTrue(reply["eligible"])
        self.assertEqual([g["kind"] for g in reply["groups"]], ["source_gap"])
        item["evidence"]["dependencies"] = ["R-2"]
        self.assertIn("rule", diagnose(item)["causes"])

    def test_date_boundaries_and_no_date(self):
        item = request()
        item["evidence"]["validity"] = [dict(valid_from="2020-01-01", valid_until="2021-01-01")]
        for date, expected in ((None, "NO_DATE_IN_QUESTION"), ("2019-12-31", "NOT_YET_VALID"),
                               ("2020-01-01", "VALID"), ("2021-01-01", "EXPIRED")):
            with self.subTest(date=date):
                item["date"] = date
                reply = diagnose(item)
                self.assertEqual(reply["validity"][0]["validity"], expected)
                self.assertEqual(reply["eligible"], expected == "VALID")

    def test_incomplete_or_wrong_scope(self):
        for changes in (dict(gaps=[]), dict(recovery={}), dict(checked=None), dict(checks=[]),
                        dict(recovery=recovery(causes=[dict(kb="other", cause="insufficient-evidence")]))):
            with self.subTest(changes=changes):
                item = request()
                item["evidence"].update(changes)
                self.assertIsNone(diagnose(item)["proposal"])

    def test_scoped_rejection_reopens_only_a_reviewed_gap(self):
        for kind, step, cause in (("fact", "linked concepts", "ranking-miss"),
                                  ("statement", "written forms", "ranking-miss"),
                                  ("passage", "original passages", "insufficient-evidence")):
            with self.subTest(step=step):
                item = request()
                recovered = dict(kb="manual", id="ref", kind=kind, step=step)
                item["evidence"]["recovery"] = recovery(cause, [recovered])
                first = diagnose(item)
                self.assertFalse(first["eligible"])
                decision = dict(id="ref", reason="wrong scope", evidence="S1", result="irrelevant")
                review = dict(id=first["local_recovery"]["review_id"], decisions=[decision])
                item["evidence"]["review"] = review
                self.assertTrue(diagnose(item)["eligible"])
                for changed in (dict(reason=""), dict(result="relevant"), dict(id="different"), dict(evidence="")):
                    review["decisions"] = [decision | changed]
                    self.assertFalse(diagnose(item)["eligible"])
                review["decisions"] = [decision]
                item["revision"] += 1
                self.assertFalse(diagnose(item)["eligible"])

    def test_applicable_check_cannot_skip_its_own_requirement(self):
        item = request()
        item["evidence"].update(applicable=["units"])
        item["evidence"]["checks"].update(units="not_applicable")
        self.assertIn("checks.units", diagnose(item)["missing"])

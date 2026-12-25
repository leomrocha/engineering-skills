"""Verify current evidence before a shared goal can credit a check or target."""

import unittest
from unittest.mock import patch

from harness import operations
import test_goal_interleavings as fixtures


class GoalReceiptEligibility(unittest.TestCase):
    def test_receipt_state_changes_between_worker_and_goal_evaluation(self):
        harness = fixtures.GoalInterleavings()
        for entry in harness.entries:
            for field, value in (("engineering_verdict", "FAIL"), ("provisional_dependencies", ["waiting"]),
                                 ("output_digest", "0" * 64)):
                with self.subTest(entry=entry, failure=field), harness.project_case() as case:
                    ref, request = case.request_ref("shared")
                    independent, other = case.request_ref("other", value=7)
                    case.goal("A", [ref])
                    case.goal("B", [ref])
                    case.goal("C", [independent], expected=2)  # Fixture conversion always returns 2.
                    invoke = operations.run

                    def change_receipt(*args, **kwargs):
                        result = invoke(*args, **kwargs)
                        with case.store.transaction() as state:
                            state["jobs"]["shared"][field] = value
                        return result

                    with patch.object(operations, "run", side_effect=change_receipt):
                        result = harness.call(case, entry, ref, request)
                    self.assertEqual(result["goal_ids"], ["A", "B"])
                    for summary in result["shared_goal_summaries"]:
                        self.assertEqual(summary["status"], "ACTIVE")
                        self.assertEqual(summary["checks"][0]["status"], "PENDING")
                        self.assertTrue(summary["checks"][0]["reason"])
                        self.assertEqual(summary["targets"][0]["status"], "PENDING")
                        self.assertEqual(summary["remaining"], ["check-shared", "target-shared"])
                    free = harness.call(case, entry, independent, other)
                    self.assertEqual(free["goal_summary"]["status"], "complete")

    def test_shared_effect_pass_does_not_override_a_target_pin(self):
        harness = fixtures.GoalInterleavings()
        for entry in harness.entries:
            with self.subTest(entry=entry), harness.project_case() as case:
                ref, request = case.request_ref("shared")
                case.goal("A", [ref])
                case.goal("B", [ref], targets=[dict(id="pin", request_id="shared", output_digest="b"*64)])
                case.goal("C", [ref], targets=[dict(id="path", request_id="shared", artifact_path="absent.txt")])
                result = harness.call(case, entry, ref, request)
                a, b, c = result["shared_goal_summaries"]
                self.assertEqual(a["targets"][0]["status"], "PASS")
                self.assertEqual(a["remaining"], [])
                self.assertEqual(b["remaining"], ["pin"])
                self.assertEqual(c["remaining"], ["path"])
                for summary in (a, b, c):
                    self.assertEqual(summary["status"], "ACTIVE")
                    self.assertEqual(summary["checks"][0]["status"], "PASS")
                    self.assertFalse(summary["downstream_started"])

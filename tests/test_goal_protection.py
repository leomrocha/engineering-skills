"""Synthetic unit tests for cross-request active-goal write protection."""

import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

from harness.goal_protection import same_entry, write_conflicts


class GoalProtectionTests(unittest.TestCase):
    def setUp(self):
        self.store = SimpleNamespace(key="project-key", actor="actor", session="session")
        self.job = dict(request_id="write-B", operation="measure", status="PENDING",
                        request={"output_path": "config/result.json"},
                        stage_ref={"write": {"path": "config/result.json"}})
        self.goal = dict(goal_id="goal-A", status="ACTIVE", project="project-key",
                         actor="actor", session="session", request_refs=[{"request_id": "read-A"}],
                         targets=[], decision_choices=[])

    def state(self, *goals):
        return {"decision_goals": {goal["goal_id"]: goal for goal in goals}}

    def test_preserve_artifact_blocks_unknown_write_digest(self):
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        rows = write_conflicts(self.store, self.state(goal), self.job)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["goal_id"], "goal-A")
        self.assertEqual(rows[0]["target"], "config/result.json")
        self.assertIn("no known output digest", rows[0]["reason"])

    def test_preserve_artifact_blocks_different_known_digest(self):
        self.job["stage_ref"]["write"]["output_digest"] = "b" * 64
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        rows = write_conflicts(self.store, self.state(goal), self.job)
        self.assertEqual(len(rows), 1)
        self.assertIn("different known output digest", rows[0]["reason"])

    def test_preserve_artifact_allows_same_known_digest(self):
        self.job["stage_ref"]["write"]["output_digest"] = "a" * 64
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_authorization_event_digest_allows_same_known_digest(self):
        self.job["stage_ref"] = {"authorization_event_id": "authorize-B"}
        state = self.state(dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}]))
        state["decision_events"] = {"authorize-B": {"record": {
            "write": {"path": "config/result.json", "output_digest": "a" * 64}}}}
        self.assertEqual(write_conflicts(self.store, state, self.job), [])

    def test_exact_target_digest_blocks_different_digest(self):
        self.job["stage_ref"]["write"]["output_digest"] = "b" * 64
        goal = dict(self.goal, targets=[{"id": "config", "artifact_path": "config/result.json",
                                         "output_digest": "a" * 64}])
        rows = write_conflicts(self.store, self.state(goal), self.job)
        self.assertEqual(rows[0]["goal_id"], "goal-A")
        self.assertIn("exact output digest", rows[0]["reason"])

    def test_different_exact_target_digest_blocks_unknown_digest(self):
        goal = dict(self.goal, targets=[{"id": "config", "artifact_path": "config/result.json",
                                         "output_digest": "a" * 64}])
        self.assertEqual(len(write_conflicts(self.store, self.state(goal), self.job)), 1)

    def test_exact_target_digest_allows_same_digest(self):
        self.job["stage_ref"]["write"]["output_digest"] = "a" * 64
        goal = dict(self.goal, targets=[{"id": "config", "artifact_path": "config/result.json",
                                         "output_digest": "a" * 64}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_target_name_without_digest_does_not_conflict(self):
        goal = dict(self.goal, targets=[{"id": "config", "artifact_path": "config/result.json"}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_expected_observation_does_not_protect_artifact(self):
        goal = dict(self.goal, completion_checks=[{"id": "check", "expected": 2}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_independent_target_does_not_conflict(self):
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/other.json", "sha256": "a" * 64}}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_compatible_read_only_work_does_not_conflict(self):
        job = dict(request_id="read-B", operation="inspect", status="PENDING",
                   request={"input": {"path": "config/result.json"}})
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        self.assertEqual(write_conflicts(self.store, self.state(goal), job), [])

    def test_completed_or_other_scope_goals_do_not_conflict(self):
        goals = [dict(self.goal, goal_id="completed", status="COMPLETED", decision_choices=[
                    {"preserve_artifact": {"path": "config/result.json", "sha256": "a" * 64}}]),
                 dict(self.goal, goal_id="other-session", session="other", decision_choices=[
                    {"preserve_artifact": {"path": "config/result.json", "sha256": "a" * 64}}]),
                 dict(self.goal, goal_id="other-actor", actor="other", decision_choices=[
                    {"preserve_artifact": {"path": "config/result.json", "sha256": "a" * 64}}]),
                 dict(self.goal, goal_id="other-project", project="other", decision_choices=[
                    {"preserve_artifact": {"path": "config/result.json", "sha256": "a" * 64}}])]
        self.assertEqual(write_conflicts(self.store, self.state(*goals), self.job), [])

    def test_current_goal_is_excluded_and_same_request_is_not_cross_request(self):
        current = dict(self.goal, goal_id="current", decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        same_request = dict(self.goal, goal_id="same-request", request_refs=[{"request_id": "write-B"}],
                            decision_choices=[{"preserve_artifact": {
                                "path": "config/result.json", "sha256": "a" * 64}}])
        self.assertEqual(write_conflicts(self.store, self.state(current, same_request), self.job,
                                         goal_id="current"), [])

    def test_recovery_write_is_checked_again(self):
        self.job["status"] = "PENDING"
        self.job["request"]["output_path"] = "config/result.json"
        self.job["recovery_reference"] = {"action": "resume"}
        goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
            "path": "config/result.json", "sha256": "a" * 64}}])
        self.assertEqual(len(write_conflicts(self.store, self.state(goal), self.job)), 1)

    def test_unsafe_or_non_project_path_does_not_match(self):
        for path in ("../config/result.json", "/tmp/result.json", "config\\result.json"):
            goal = dict(self.goal, decision_choices=[{"preserve_artifact": {
                "path": path, "sha256": "a" * 64}}])
            self.assertEqual(write_conflicts(self.store, self.state(goal), self.job), [])

    def test_same_entry_compares_files_and_absent_names(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "a.json").write_text("1")
            (root / "b.json").write_text("1")
            (root / "link").symlink_to(root / "a.json")
            for first, second, same in (("a.json", "a.json", True), ("a.json", "b.json", False), ("a.json", "link", True),
                                        ("x/../a.json", "a.json", True), ("a.json", "absent.json", False),
                                        ("Absent.json", "absent.json", True), ("caf\u00e9", "cafe\u0301", True), ("c", "d", False)):
                with self.subTest(first=first, second=second):
                    self.assertEqual(same_entry(root / first, root / second), same)
            # The file system decides for a present file with another letter case.
            other = root / "A.json"
            self.assertEqual(same_entry(root / "a.json", other), other.exists() and os.path.samefile(other, root / "a.json"))

    def test_effect_target_is_a_write_without_a_known_digest(self):
        goal = dict(self.goal, targets=[{"id": "config", "artifact_path": "config/result.json", "output_digest": "a" * 64}])
        for target, count in (({"output_target": "config/result.json"}, 1), ({"output_target": "config/other.json"}, 0),
                              ({"document_id": "editor", "revision": 1}, 0)):
            with self.subTest(target=target):
                rows = write_conflicts(self.store, self.state(goal), self.job, effect=dict(effect_id="e1", target=target))
                self.assertEqual(len(rows), count)


if __name__ == "__main__":
    unittest.main()

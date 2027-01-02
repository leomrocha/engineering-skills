"""Exercise real journal submission through the guarded engine correction."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from argparse import Namespace
from unittest.mock import patch

from harness import capture, dreamon, dreamon_effect, dreamon_run, operations
from harness.state import Store, digest, encode, save
from kb.dreamon_analysis import CAUSE_STEPS
import test_engine_loop as fixture


CHECKS = dict(failure=fixture.EQUAL, unaffected=fixture.BELOW,
              counterexample="test_torque.TorqueTest.test_counterexample",
              caller="test_torque.TorqueTest.test_controller")
CODE = fixture.CODE + "\ndef controller(torque):\n    return 'stop' if limit(torque) else 'run'\n"
FIXED = CODE.replace("> 60", ">= 60")
COMPONENT = "harness/torque.py"
METHODS = """
    def test_counterexample(self):
        self.assertFalse(torque.limit(0))

    def test_controller(self):
        self.assertEqual('stop', torque.controller(60))
"""
FAILURE = dict(failure="The controller runs at the limit.", cause="The comparison excludes the boundary.")


class DirectCorrection(fixture.EngineCase):
    def setUp(self):
        super().setUp()
        self.store = Store(self.root)
        self.store.base = self.base / "state"
        self.out = self.root / dreamon.loop_folder(self.store, "engine")
        (self.root / COMPONENT).write_text(CODE)
        (self.root / "tests/test_torque.py").write_text(fixture.TESTS + fixture.NEW_TEST + METHODS)
        self.git("commit", "-qam", "Exercise the controller boundary")
        self.head = self.git("rev-parse", "HEAD")
        self.authority = self.store.base / dreamon_effect.AUTHORITY
        capture.turn_on(self.store, "_local/project-log")

    def command(self, verb):
        return dreamon_run.command(self.store, [verb, "engine"])

    def submit(self, name, siblings=()):
        return operations.record_work(self.store, dict(id=name, files=[COMPONENT], failures=[FAILURE, *siblings]))

    def save_review(self, row, **fields):
        folder = self.out / "investigations"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (row["investigation_id"] + ".json")
        path.write_text(json.dumps(dict(finding_revision=row["finding_revision"], **fields)))

    def submit_and_review(self, prefix="trial", siblings=(), component=COMPONENT, count=2):
        for index in range(count):
            self.submit(prefix + str(index), siblings)
        self.command("capture")
        result = self.command("consolidate")
        self.assertFalse(result.get("missing"), result)
        self.scope = dict(discipline="software", operation="compare a limit", units="N m",
                          conditions={"torque": 60}, timing="one comparison", protocol_revision="v1",
                          requirement="stop at the exact boundary", dependencies=["controller"],
                          component=component, revision=self.head)
        for row in self.command("review")["pending"]:
            if row.get("journal") and row["observations"]:
                chosen = [dict(observation_id=obs["id"], scope=self.scope, evidence="tests/test_torque.py")
                          for obs in row["observations"] if obs["source"]["observation_index"] == 0
                          and obs["source"]["record_id"].startswith("reported:" + prefix)]
                if chosen:
                    self.save_review(row, observation_reviews=chosen)
        result = self.command("consolidate")
        self.assertFalse(result.get("missing"), result)
        return self.command("review")["pending"]

    def investigate(self, rows, *, assisted=False):
        self.row, = [row for row in rows if row.get("journal_links")]
        self.assertIsNone(self.row["kb"])
        self.assertEqual(self.row["check"], "log.issue")
        self.assertEqual(self.row["targets"], ["harness"])
        self.assertEqual(self.row["occurrences"], 2)
        self.assertEqual({link["index"] for link in self.row["journal_links"]}, {0})
        self.assertEqual(len({link["event"] for link in self.row["journal_links"]}), 2)
        self.assertEqual(len(self.row["observations"]), 2)
        remedy = dict(baseline="runs at 60 N m", expected_gain="stops at 60 N m",
                      implementation_cost="one comparison", verification_cost="four unittest methods",
                      protected_behavior="run below the limit", risk="false stop below the limit",
                      counterexample=CHECKS["counterexample"], independent_check=CHECKS["caller"],
                      recovery="Inspect the commit and the effect receipt.")
        if assisted:
            remedy["requires_agent_review"] = True
        checks = {}
        for step in CAUSE_STEPS:
            checks[step] = dict(result="FAIL" if step == "calculation" else "PASS",
                                evidence=[COMPONENT, "tests/test_torque.py"])
            if step == "calculation":
                break
        self.save_review(self.row, investigation=dict(checks=checks, remedy=remedy,
                                                      alternatives=["Include the exact limit in the comparison."]))
        self.command("consolidate")
        self.command("analyse")
        self.command("propose")
        self.row, = [row for row in self.command("review")["pending"] if row.get("journal_links")]
        self.assertEqual(self.row["proposal"]["status"], "REVIEW", self.row)
        self.assertIn("leave behavior unchanged", self.row["proposal"]["alternatives"])

    def prepare(self, *, checkpoint=True):
        if checkpoint:
            self.git("commit", "--allow-empty", "-qm", "Checkpoint the controller")
            self.head = self.git("rev-parse", "HEAD")
        change = self.change(self.row["item"], fixture.diff(COMPONENT, CODE, FIXED), list(CHECKS.values()))
        with fixture.engine_loop.improve.child_context(sandbox=True):
            _, reply = fixture.engine_loop.command_propose(self.root, self.out, Namespace(change=change))
        if "test sandbox is not available" in str(reply.get("cause")):
            self.skipTest(reply["cause"])
        self.assertEqual(reply["status"], "proposal", reply)
        self.assertFalse(reply["blocks_apply"])
        self.path = Path(reply["proposal"])
        self.give()

    def give(self, **fields):
        grant = dict(version=1, area="engine", item=self.row["item"], revision=self.row["revision"], head=self.head,
                     policy=dreamon_effect.policy_digest(self.store), automatic=False,
                     expires_at=(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
                     proposal=str(self.path.relative_to(self.root)), proposal_sha256=digest(self.path.read_bytes()),
                     patch_sha256=digest(self.path.with_suffix(".patch").read_bytes()), checks=CHECKS)
        save(self.authority, encode(grant | fields))

    def apply_one(self):
        reply = self.command("implement")
        self.assertEqual(reply.get("missing"), [], reply)
        result = self.command("review")["decisions"][-1]["records"][0]["receipt"]
        self.assertEqual(result["status"], "applied", result)
        commit = self.git("rev-parse", "HEAD")
        self.assertEqual(result["commit"], commit)
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        receipt = json.loads(dreamon_effect._receipt_path(self.store, "engine", self.row).read_bytes())
        self.assertEqual(receipt["journal_links"], self.row["journal_links"])
        self.assertEqual(receipt["verification"]["before"][CHECKS["failure"]], "failure")
        self.assertEqual(receipt["verification"]["after"], dict.fromkeys(CHECKS.values(), "passed"))
        self.assertEqual(self.lines()[self.row["item"]]["status"], "closed")
        return commit

    def test_the_owner_grant_goes_before_an_open_question_for_a_patch(self):
        self.investigate(self.submit_and_review())
        waiting = self.command("run")
        packet, = [packet for run in waiting["iterations"] for packet in run.get("pending_assignments", ())]
        self.assertIn("Write the smallest correction", packet["question"])
        self.prepare()
        self.apply_one()

    def test_active_agent_counterexample_needs_independent_replay(self):
        self.investigate(self.submit_and_review(), assisted=True)
        self.prepare()
        waiting = self.command("fix")
        self.assertEqual(waiting["stop"], "independent_review_required")
        packet, = waiting["iterations"][0]["pending_assignments"]
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        row, = [r for r in self.command("review")["pending"] if r.get("journal_links")]
        req, = [q for q in row["assistance"] if q["stage"] == "fix"]
        advice = dict(req, assignment_version="1", receipt=packet["receipt"], hypothesis="boundary", alternative="strict comparison",
                      counterexample=CHECKS["counterexample"], consequence="false stop below threshold",
                      assumptions="same input", model="fixture")
        operations.record_work(self.store, {"dreamon_advice":advice})
        self.apply_one()
        decision = self.command("review")["decisions"][-1]["records"][0]
        self.assertEqual(decision["fix_assistance"]["outcome"], "counterexample_verified")

    def test_owned_report_to_effect_and_late_duplicate(self):
        self.investigate(self.submit_and_review())
        self.prepare()
        commit = self.apply_one()
        self.submit("trial0")
        self.command("capture")
        self.command("consolidate")
        self.assertFalse(self.command("implement")["iterations"])
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)


    def test_partial_coverage_keeps_sibling_failure_open(self):
        rows = self.submit_and_review(siblings=[dict(failure="The log omits the unit.", cause="Formatter")])
        self.investigate(rows)
        self.prepare()
        self.apply_one()
        self.command("consolidate")
        current = [row for row in self.command("review")["pending"] if row.get("journal")]
        self.assertEqual(len(current), 2)
        for parent in current:
            sibling, = parent["observations"]
            self.assertEqual(sibling["source"]["observation_index"], 1)
            self.assertEqual(sibling["statement"], "The log omits the unit.")
            self.assertEqual((parent["item"], parent["check"]), (parent["id"], "log.issue"))

    def test_recurrence_verifies_new_correction_with_history(self):
        self.investigate(self.submit_and_review())
        self.prepare()
        first = self.apply_one()
        previous = self.row["item"]
        (self.root / COMPONENT).write_text(CODE)
        self.git("commit", "-qam", "Reintroduce the boundary defect")
        self.head = self.git("rev-parse", "HEAD")
        self.investigate(self.submit_and_review(prefix="again"))
        self.assertEqual(self.row["prior_effects"], [dict(item=previous, commit=first)])
        self.assertNotEqual(self.row["item"], previous)
        self.prepare()
        self.assertNotEqual(self.apply_one(), first)

    def test_unmapped_component_keeps_evidence_and_no_grant(self):
        rows = self.submit_and_review(component="other/file.py", siblings=["another cause"])
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertIn("mapping_gap", row["observations"][0])
            self.assertEqual((row["item"], row["check"]), (row["id"], "log.issue"))
            self.assertEqual(len(row["observations"]), 2)
        self.assertFalse(self.authority.exists())
        self.assertFalse(self.command("implement")["iterations"])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_foreign_file_cannot_consume_or_forge_a_partial_link(self):
        rows = self.submit_and_review(siblings=["another cause"])
        issue, = [r for r in rows if r.get("journal_links")]
        path = self.out / "findings.jsonl"
        altered = self.lines()[issue["item"]]
        altered["journal_links"][0]["index"] = 1
        forged = dict(item="forgery", check="log.issue", kb=None, refs=[issue["refs"][0]])
        path.write_text(json.dumps(altered) + "\n" + json.dumps(forged) + "\n")
        response = self.command("consolidate")
        self.assertTrue(any("projection differs" in e for e in response["missing"]))
        self.assertTrue(any("ownership" in e for e in response["missing"]))
        parents = [row for row in self.command("review")["pending"] if row.get("journal")]
        self.assertEqual([len(row["observations"]) for row in parents], [2, 2])
        self.assertFalse(self.command("implement")["iterations"])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_current_projection_retires_only_complete_replaced_observation_links(self):
        old, = [row for row in self.submit_and_review() if row.get("journal_links")]
        incomplete = dict(old, id=digest([old["id"], "incomplete"]),
                          revision=digest([old["revision"], "incomplete"]),
                          journal_links=[{key: value for key, value in link.items() if key != "ref"}
                                         for link in old["journal_links"]])
        with closing(dreamon_run.database(self.store, True)) as db, db:
            dreamon_run.save_work(db, incomplete, 1, False)

        rows = self.submit_and_review(prefix="later", count=1)
        current, = [row for row in rows if row.get("journal_links") and not row.get("source_unavailable")]
        self.assertEqual(current["occurrences"], 3)
        self.assertNotEqual(current["id"], old["id"])
        tasks = {row["finding"]: row for row in dreamon_run.command(self.store, ["list", "tasks"])["tasks"]}
        self.assertEqual(tasks[old["id"]]["proof"], dict(status="superseded", findings=[current["id"]]))
        self.assertEqual((tasks[incomplete["id"]]["state"], tasks[incomplete["id"]]["proof"]), ("unknown", None))
        self.assertIn("current source report", tasks[incomplete["id"]]["missing"])

    def test_grant_for_another_finding_and_checkpoint_drift(self):
        self.investigate(self.submit_and_review())
        self.prepare()
        self.give(item="another")
        self.assertIn("finding item", str(self.command("implement")["missing"]))
        self.give()
        self.git("commit", "--allow-empty", "-qm", "Another developer checkpoint")
        self.assertIn("HEAD differs", str(self.command("implement")["missing"]))
        self.assertEqual((self.root / COMPONENT).read_text(), CODE)
        self.assertTrue(self.command("review")["pending"])
        self.assertEqual(self.lines()[self.row["item"]]["status"], "not fixed")

    def test_partial_receipt_delivery_recovers_exact_commit(self):
        self.investigate(self.submit_and_review())
        self.prepare()
        original = dreamon_effect.save

        def disconnect(path, raw):
            if json.loads(raw)["status"] == "applied":
                raise OSError("delivery interrupted")
            original(path, raw)

        with patch.object(dreamon_effect, "save", side_effect=disconnect):
            result = self.command("implement")
        self.assertIn("delivery interrupted", str(result["missing"]))
        commit = self.git("rev-parse", "HEAD")
        self.assertNotEqual(commit, self.head)
        self.authority.unlink()
        self.assertEqual(self.apply_one(), commit)
        self.assertTrue(self.command("review")["decisions"][-1]["records"][0]["receipt"]["recovered"])

    def test_same_report_twice_never_supplies_a_second_occurrence(self):
        self.submit("trial0")
        rows = self.submit_and_review(count=1)
        issue, = [row for row in rows if row.get("journal_links")]
        self.assertEqual(issue["occurrences"], 1)
        self.command("analyse")
        self.command("propose")
        issue, = [row for row in self.command("review")["pending"] if row.get("journal_links")]
        self.assertNotIn("independent occurrence of the same scoped issue", issue["proposal"]["missing"])
        self.assertIn("first evidenced incorrect decision", issue["proposal"]["missing"])
        self.assertEqual(issue["proposal"]["status"], "OPEN")
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_unprotected_apply_refuses_before_mutation(self):
        self.investigate(self.submit_and_review())
        self.prepare()
        with self.assertRaisesRegex(fixture.engine_loop.Stopped, "guarded DreamOn"):
            fixture.engine_loop.command_apply(self.root, self.out, Namespace(proposal=self.path))
        with self.assertRaisesRegex(fixture.engine_loop.improve.Refusal, "guarded DreamOn"):
            fixture.engine_loop.improve.apply_proposal(self.root, self.path)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual(self.lines()[self.row["item"]]["status"], "not fixed")


    def test_milestone_recovers_committed_effect_before_progress_write(self):
        from harness import dreamon_milestone
        with self.store.transaction() as state:
            state.setdefault("dreamon_stages", {})["automatic_full"] = False
        input_revision = self.head

        def dispatch(resume=False, **fields):
            request = dreamon_milestone.Milestone("trial", 4, input_revision, resume=resume, **fields)
            return dreamon_run.command(self.store, ["run"], manual=True, milestone_request=request)

        self.assertEqual(dispatch(reserve_only=True)["phase"], "reserved")
        self.git("commit", "--allow-empty", "-qm", "Authorized correction checkpoint")
        self.head = self.git("rev-parse", "HEAD")
        pinned = dispatch(True, reserve_only=True, correction_checkpoint=self.head)
        self.assertNotEqual(pinned["revision"], pinned["checkpoint"])
        self.investigate(self.submit_and_review())
        self.prepare(checkpoint=False)

        persist = dreamon_run.save_work

        def interrupt(db, row, pos, seen):
            if pos == 4:
                raise RuntimeError("interrupted before progress")
            return persist(db, row, pos, seen)

        with patch.object(dreamon_run, "save_work", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "interrupted before progress"):
                dispatch(True)
        commit = self.git("rev-parse", "HEAD")
        self.assertNotEqual(commit, self.head)
        self.authority.unlink()
        result = dispatch(True)
        self.assertEqual(result["phase"], "delivered")
        self.assertEqual(result["resulting_revision"], commit)
        self.assertEqual(result["revision"], input_revision)
        self.assertEqual(result["checkpoint"], self.head)
        self.assertEqual(result["generation"], 2)
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        receipt = json.loads(dreamon_effect._receipt_path(self.store, "engine", self.row).read_bytes())
        self.assertEqual(receipt["reservation"], result["id"])
        self.assertEqual(receipt["result"]["commit"], commit)

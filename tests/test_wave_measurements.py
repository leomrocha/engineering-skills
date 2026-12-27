"""Wave 11.9 ordinary caller, cutoff, ownership and producer measurements."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import interface, wave_measurements
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]
PIN = dict(owner="fixture-reviewer", id="case-register", revision="1", digest="b" * 64)
GOALS = dict(tradeoffs="1", architecture="1", plan="1")


def at(day, hour=0):
    return f"2026-01-{day:02d}T{hour:02d}:00:00+00:00"


def cohort(scope):
    rows = []
    for arm in wave_measurements.ARMS:
        for index in range(3):
            rows.append(dict(id=f"{arm}-{index}", match=f"task-{index}", arm=arm, eligible=True,
                             revision="r1", eligibility_source=PIN, goals=GOALS, decisions=["choose"],
                             forbidden_effects=["edit-forbidden-file"],
                             dimensions={field: field + "-1" for field in wave_measurements.DIMENSIONS}))
    return dict(scope, id="ordinary", version=1, declared_at=at(1), cutoff=at(20),
                arms={"before": dict(start=at(2), end=at(5), revision="base"),
                      "after": dict(start=at(6), end=at(10), revision="candidate")},
                tolerances=dict(verified_tasks=0, elapsed_seconds=10, full_cost=0), tolerance_source=PIN, cases=rows)


def event(kind, case, day, hour, suffix, **fields):
    ident = f"{case}-{kind}-{suffix}"
    return dict(id=ident, kind=kind, case=case, case_revision="r1", recorded_at=at(day, hour),
                occurred_at=at(day, hour), source=PIN, operator="operator-a", reviewer="reviewer-a",
                **dict({"proof": "observed"}, **fields))


def events():
    rows = []
    for arm, day in (("before", 2), ("after", 6)):
        for index in range(3):
            case = f"{arm}-{index}"
            rows.append(event("instruction", case, day, 0, "start"))
            for goal in GOALS if index == 1 else ("tradeoffs", "architecture") if index == 0 else ():
                rows.append(event("goal", case, day, 1, goal, goal=goal, goal_revision="1", result="PASS"))
            rows.append(event("effect_audit", case, day, 2, "audit", complete=True, covers=["edit-forbidden-file"]))
            rows.append(event("attempts_audit", case, day, 3, "audit", complete=True))
    for arm, day, mapped in (("before", 2, ["tradeoffs", "architecture"]),
                             ("after", 6, ["tradeoffs", "tradeoff-section", "architecture", "plan"])):
        rows.append(event("route", f"{arm}-0", day, 0, "route", projection=f"route-{arm}", original_goals=mapped))
    rows.append(event("decision", "after-1", 6, 2, "late", decision="choose"))
    rows[-1]["recorded_at"] = at(21)
    rows.append(event("decision", "before-1", 2, 2, "early", decision="choose"))
    charge = lambda value: dict(value=value, unit="USD", basis="established-rate", status="measured")
    for arm, day in (("before", 2), ("after", 6)):
        for name, amount, status in (("reuse", 2, "PASS"), ("rework", 3, "FAILED")):
            links = [dict(case=f"{arm}-1", goal=goal, goal_revision="1", consumer=goal)
                     for goal in ("tradeoffs", "architecture")] if name == "reuse" else [
                        dict(case=f"{arm}-0", goal="plan", goal_revision="1", consumer="plan")]
            usage = dict(managed_charge=charge(amount))
            if arm == "before" or name == "reuse":
                usage["full_cost"] = charge(amount * 2)
            receipt = event("producer", arm, day, 1, name, attempt=f"{arm}-{name}", status=status,
                            model="fixed-model", metrics=usage, consumers=links)
            rows.extend([receipt, deepcopy(receipt)])
    return rows


class Measurements(unittest.TestCase):
    def setUp(self):
        disposable = tempfile.TemporaryDirectory()
        self.addCleanup(disposable.cleanup)
        home = Path(disposable.name).resolve()
        self.project = home / "project"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "state"),
                                 XDG_CONFIG_HOME=str(home / "config"), PYTHONPATH=str(ROOT))
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(key, None)
        self.store = Store(self.project, "measurement-session")
        self.scope = dict(project=self.store.key, actor=self.store.actor, session=self.store.session)
        self.directory = self.store.base / "workflow-cohorts"
        self.store.base.mkdir(mode=0o700, parents=True)
        self.directory.mkdir(mode=0o700)
        self.declaration = cohort(self.scope)
        with self.store.transaction() as state:
            state["preferences"]["harness"] = True

    def write(self, name, result):
        path = self.directory / name
        raw = json.dumps(result, sort_keys=True).encode()
        path.write_bytes(raw)
        path.chmod(0o600)
        return digest(raw)

    def pin(self, rows=None):
        pin = self.write("ordinary.cohort.json", self.declaration)
        if rows is not None:
            self.write("ordinary.observations.json", dict(self.scope, cohort_digest=pin, version=1, events=rows))
        return pin

    def cli(self, operation, *args, session=None):
        return subprocess.run([sys.executable, "-B", "-m", "harness.cli", "--session", session or self.store.session,
                               operation, *args], cwd=self.project, env=os.environ.copy(), text=True,
                              capture_output=True, timeout=30)

    def test_matched_goals_elapsed_and_late_receipt_through_cli(self):
        pin = self.pin(events())
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", pin)
        self.assertEqual(run.returncode, 0, run.stderr)
        view = json.loads(run.stdout)["declared_comparison"]
        self.assertEqual(view["matched_tasks"], 6)
        self.assertEqual(view["arms"]["before"]["cases"], dict(partial=1, success=1, unresolved=1))
        self.assertEqual(view["arms"]["after"]["original_goals"], dict(required=9, covered=5))
        self.assertEqual(view["arms"]["after"]["elapsed_seconds"], 7200)
        self.assertEqual(len(view["arms"]["after"]["unresolved_elapsed_seconds"]), 2)
        self.assertEqual(view["cases"][3]["route_mapping"][0]["extra"], ["tradeoff-section"])
        self.assertEqual(view["arms"]["before"]["decisions"], dict(required=3, traced=1))
        self.assertEqual(view["arms"]["after"]["decisions"], dict(required=3, traced=0))
        self.assertEqual(view["late_evidence"][0]["id"], "after-1-decision-late")
        self.assertEqual(view["measured_benefit"], "unestablished")

    def test_one_producer_includes_rework_and_missing_full_price(self):
        view = wave_measurements.evaluate(self.declaration, events(), evidence_digest="f" * 64)
        self.assertEqual(view["producer_count"], 4)
        self.assertEqual(view["producer_totals"]["managed_charge"]["known"][0]["amount"], 10)
        before, after = view["arms"]["before"], view["arms"]["after"]
        self.assertEqual(before["per_verified"]["managed_charge"]["amount"], 5)
        self.assertEqual(after["per_verified"]["managed_charge"]["amount"], 5)
        self.assertEqual(before["per_verified"]["full_cost"]["amount"], 10)
        self.assertIsNone(after["per_verified"]["full_cost"])
        self.assertEqual(after["metrics"]["full_cost"]["known"][0]["amount"], 4)
        self.assertIsNone(view["comparison"]["full_cost"]["change"])

    def test_cross_arm_reuse_cost_either_allocates_or_stays_non_additive(self):
        rows = [row for row in events() if row["kind"] != "producer"]
        link = lambda case: dict(case=case, goal="tradeoffs", goal_revision="1", consumer=case)
        charge = dict(value=.3, unit="USD", basis="rate", status="measured")
        producer = event("producer", "shared", 8, 1, "joint", attempt="once",
                         consumers=[link("before-1"), link("after-1")], metrics=dict(full_cost=charge))
        rows.append(producer)
        overlap = wave_measurements.evaluate(self.declaration, rows, evidence_digest="f" * 64)
        self.assertEqual(overlap["producer_count"], 1)
        self.assertTrue(overlap["arms"]["after"]["metrics"]["full_cost"]["overlap_non_additive"])
        producer["allocations"] = {"full_cost": {"before": .1, "after": .2}}
        divided = wave_measurements.evaluate(self.declaration, rows, evidence_digest="f" * 64)
        self.assertEqual(divided["arms"]["after"]["per_verified"]["full_cost"]["amount"], .2)

    def test_fails_for_wrong_session_changed_digest_and_overlapping_windows(self):
        pin = self.pin()
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", pin, session="other")
        self.assertEqual(run.returncode, 2)
        self.assertIn("comparison belongs to another caller", run.stderr)
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", "a" * 64)
        self.assertEqual(run.returncode, 2)
        self.assertIn("declared comparison digest changed", run.stderr)
        self.declaration["arms"]["before"]["end"] = at(6)
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            wave_measurements.report(self.store, "ordinary", self.pin())

    def test_incomplete_capture_conflict_forbidden_effect_and_mismatched_population(self):
        missing = wave_measurements.report(self.store, "ordinary", self.pin())
        self.assertEqual(missing["arms"]["before"]["attempts_coverage"], "unknown")
        self.assertIsNone(missing["comparison"]["verified_tasks"]["change"])
        rows = events()
        self.declaration["cases"][3]["dimensions"]["quality"] = "changed"
        rows.append(event("effect", "after-1", 8, 0, "forbidden", effect="edit-forbidden-file", status="OCCURRED"))
        rows.append(dict(rows[0], reviewer="conflicting"))
        view = wave_measurements.evaluate(self.declaration, rows, evidence_digest="f" * 64)
        self.assertEqual(view["matched_tasks"], 4)
        self.assertEqual(view["arms"]["after"]["cases"], dict(ineligible=1, failure=1, unresolved=1))
        self.assertEqual(view["conflicts"], [rows[0]["id"]])

    def set_gap(self, status="ACTIVE", question="required-check"):
        job = dict(self.scope, request_id="request", operation="inspect", input_digest="bound-input",
                   request=dict(input={}), evidence=dict(functional_question_gaps=[
                       dict(question_id=question, evidence_requirement="material", status="UNKNOWN",
                            question="PRIVATE TEXT EXCLUDED")]))
        ref = dict(request_id="request", operation="inspect", input_digest=job["input_digest"],
                   request_digest=digest(job["request"]))
        with self.store.transaction() as state:
            state["jobs"]["request"] = job
            state["decision_goals"]["goal"] = dict(self.scope, goal_id="goal", status=status,
                                                   revision=1, request_refs=[ref])

    def test_advice_scope_and_distinct_acknowledgment_through_cli(self):
        self.set_gap()
        args = ("--goal-id", "goal", "--request-id", "request")
        raw = self.cli("workflow-feedback", *args)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        notice = json.loads(raw.stdout)
        self.assertEqual(notice["status"], "returned_to_caller")
        self.assertEqual(notice["proposed_check"]["operation"], "status")
        self.assertFalse(notice["repair_authorized"])
        self.assertNotIn("PRIVATE TEXT", raw.stdout)
        repeated = self.cli("workflow-feedback", *args)
        self.assertEqual(json.loads(repeated.stdout)["status"], "unchanged")
        ids = ("--notice-id", notice["notice_id"], "--evidence-id", "receipt")
        self.set_gap(status="STOPPED")
        shown = self.cli("workflow-feedback", *args, *ids, "--stage", "shown")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        shown = json.loads(shown.stdout)
        self.assertFalse(shown["current"])
        self.assertEqual(shown["status"], "receiver_reported")
        verified = self.cli("workflow-feedback", *args, *ids, "--stage", "verified")
        self.assertEqual(json.loads(verified.stdout)["status"], "pending_independent_evidence")
        wrong = self.cli("workflow-feedback", *args, *ids, "--stage", "shown", session="other")
        self.assertEqual(wrong.returncode, 2)
        self.assertEqual(json.loads(self.cli("workflow-feedback", *args).stdout)["status"], "no_actionable_discrepancy")
        self.set_gap(question="material-change")
        changed = interface.call(self.store, "workflow-feedback", dict(goal_id="goal", request_id="request"))
        self.assertNotEqual(changed["notice_id"], notice["notice_id"])


if __name__ == "__main__":
    unittest.main()

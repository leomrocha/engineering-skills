"""Decision coverage compares the journal and the declared requirements independently of capture."""
import json
from types import SimpleNamespace
import unittest

from harness import reported_work, workflow_usage
from harness.state import digest
import test_capture


class Coverage(unittest.TestCase):
    def test_revision_keys_require_the_owned_record(self):
        store = SimpleNamespace(session="s", actor="a", key="p")
        ident = "reported:case"
        entry = dict(project="p", actor="a", session="s", revisions=[
            dict(revision=n, given={}, recorded_at=0) for n in range(1, 4)])
        def keys(row, name=ident):
            return workflow_usage._revision_keys(store, {"reported_work": {ident: row}}, name)
        for n in range(1, 4):
            self.assertEqual(keys(entry)[digest(["p", "s", ident, n])], n)
        for key in ("actor", "project", "session", "revisions"):
            self.assertEqual(keys(dict(entry, **{key: "different"})), {})
        for name in (None, "case", "reported:missing"):
            self.assertEqual(keys(entry, name), {})

    def finding(self, requirement, observation):
        given = dict(duties={"check": dict(requires="measurement", **requirement)}, observations={"check": observation})
        return next(reported_work.duty_checks(given))["finding"]

    def test_exact_observations_and_required_inputs(self):
        for requirement, observation, finding in [
                ({"expected": 0}, {"actual": 0}, "evidence reported"),
                ({"expected": False}, {"actual": False}, "evidence reported"),
                ({"revision": "A", "unit": "mm"}, {"unit": "mm", "revision": "A"}, "evidence reported"),
                ({"expected": 0}, {"actual": False}, "result differs"),
                ({"expected": 2}, {}, "missing observation"),
                ({"unit": "Mohm"}, {"unit": "mohm"}, "unit differs"),
                ({"revision": "B"}, {"revision": "A"}, "revision differs"),
                ({}, {"status": "excluded"}, "review applicability"),
                ({}, {"status": "wait"}, "awaiting condition"),
                ({}, {"status": "refused"}, "review applicability"),
                ({}, {"evidence": " "}, "missing evidence")]:
            with self.subTest(finding=finding):
                self.assertEqual(self.finding(requirement, {"status": "observed", "evidence": "S1", **observation}), finding)

    def test_one_symptom_with_different_evidence(self):
        for facts, expected in [
                ({"available": False}, "resource unavailable"),
                ({"inventory_match": False}, "inventory coverage unresolved"),
                ({"inventory_match": False, "coverage": "complete"}, "inventory coverage unresolved"),
                ({"inventory_match": False, "coverage": "complete", "inventory_revision": "3"}, "absent from stated inventory"),
                ({"inventory_match": True, "retrieved": False}, "retrieval missed existing resource"),
                ({"retrieved": True, "used": False}, "resource not used"),
                ({"executed": True, "delivered": False}, "missing handoff"),
                ({"used": False}, "review discrepancy"),
                ({"available": 0}, "review discrepancy")]:
            with self.subTest(facts=facts):
                self.assertEqual(self.finding({}, dict(status="no answer", evidence="trace", **facts)), expected)

    def test_incomplete_or_unmatched_records_keep_their_neighbors(self):
        given = dict(duties={"a": {}, "b": {"requires": "input"}, "c": {"requires": "result"}},
                     observations={"c": dict(status="observed", evidence="e"), "d": "bad"})
        self.assertEqual([x["finding"] for x in reported_work.duty_checks(given)],
                         ["invalid duty", "missing observation", "evidence reported", "unmatched observation"])

    def test_observed_value_does_not_hide_a_reported_break(self):
        for facts, expected in [
                ({"available": False}, "resource unavailable"),
                ({"retrieved": True, "used": False}, "resource not used"),
                ({"executed": True, "delivered": False}, "missing handoff"),
                ({"executed": False}, "review discrepancy"),
                ({"executed": False, "status": "wait"}, "awaiting condition")]:
            row = {"status": "observed", "evidence": "receipt", "actual": 2, **facts}
            self.assertEqual(self.finding({"expected": 2}, row), expected)

    def test_damaged_journal_keeps_independent_duties(self):
        owner = dict(session="s", actor="a", project="p")
        store = SimpleNamespace(session="s", actor="a", key="p")
        for damage in ({"completion_checks": 1}, {"targets": 3}, {"request_refs": 1},
                       {"targets": [{"request_id": "missing"}]}, {"targets": [{"id": "bad", "request_id": 1}]}):
            goals = dict(bad=dict(owner, status="ACTIVE", **damage),
                         good=dict(owner, status="ACTIVE", targets=[dict(id="independent")]))
            result = workflow_usage.decision_coverage(store, {"decision_goals": goals})
            self.assertEqual(result["unreadable"], 1)
            self.assertEqual([gap["request_id"] for gap in result["gaps"]], ["independent"])

    def test_job_status_independent_of_completion_or_capture(self):
        owner = dict(session="s", actor="a", project="p")
        store = SimpleNamespace(session="s", actor="a", key="p")
        for field in ("completion_checks", "targets"):
            goal = dict(owner, goal_id="g", revision=2, status="COMPLETED")
            goal[field] = [dict(id=str(n)) for n in range(6)]
            jobs = {str(n): dict(owner, status=status) for n, status in
                    enumerate(("VERIFIED", "VERIFIED", "VERIFIED", "FAILED", "VERIFIED"))}
            for ident, job in jobs.items():
                job.update(operation="compute", input_digest="input", request=dict(request_id=ident),
                           result={ident: 1}, checks=[ident])
            goal["request_refs"] = [dict(request_id=k, operation="compute", input_digest="input",
                                         request_digest=digest(job["request"])) for k, job in jobs.items()]
            jobs["4"]["actor"] = "other"
            state = dict(decision_goals={"g": goal}, jobs=jobs)
            check = lambda **scope: workflow_usage.decision_coverage(store, state, **scope)
            result = check()
            self.assertEqual((result["declared"], result["matching_job"]), (6, 3))
            self.assertEqual([g["status"] for g in result["gaps"]], ["no verified job", "no task evidence", "no task evidence"])
            self.assertEqual(check(goal_id="other")["declared"], 0)
            self.assertEqual(check(requests={"3"})["declared"], 1)
            jobs["3"]["status"] = "VERIFIED"
            self.assertEqual(check(requests={"3"})["gaps"], [])
            goal["request_refs"][0]["input_digest"] = "stale"
            goal["request_refs"].pop(1)
            goal[field][2].update(expected=12, output_digest="absent")
            self.assertEqual(check()["matching_job"], 1)
            state["reported_work"] = []
            self.assertEqual(check()["unreadable"], 1)
            self.assertEqual(check(goal_id="g", requests={"unrelated"})["declared"], 0)


class JournalCapture(unittest.TestCase):
    setUp = test_capture.CaptureTests.setUp
    launcher = test_capture.CaptureTests.launcher
    script = test_capture.CaptureTests.script
    rows = test_capture.CaptureTests.rows

    def send(self, **fields):
        return self.launcher("record", text=json.dumps(dict(id="probe", **fields)))

    def test_real_caller_retries_corrections_and_recovers(self):
        self.launcher("capture", "on")
        record = dict(object="private valve", discipline="mechanical", protocol="fit", protocol_revision="2",
                      duties={"private request": dict(requires="dimension", unit="mm")}, failures=["private text"])
        first = self.send(**record)
        self.assertEqual(first["unknown_fields"], [])
        self.assertNotIn("private request", json.dumps(first["missing"]))
        self.assertEqual(self.send(**record)["state"], "UNCHANGED")
        self.assertEqual(self.launcher("capture", "collect")["collected"], 1)
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        usage = self.launcher("workflow-usage")
        self.assertEqual(usage["reported_revisions"], 1)
        self.assertEqual(usage["decision_coverage"]["reported"][0]["checks"][0]["finding"], "missing observation")
        self.assertNotIn("private", json.dumps(self.rows()) + json.dumps(usage["decision_coverage"]))
        self.send(failures=["private text", {}, " "], observations={"private request": dict(status="observed", evidence="inspection", unit="mm")})
        self.assertEqual(self.launcher("capture", "collect")["collected"], 0)
        self.assertEqual(self.launcher("workflow-usage")["decision_coverage"]["reported"][0]["checks"][0]["finding"],
                         "evidence reported")
        self.send(failures=["another failure"])
        self.assertEqual(self.launcher("capture", "collect")["collected"], 1)
        self.assertEqual(len([r for r in self.rows() if r["kind"] == "work.reported"]), 3)
        scoped = self.launcher("workflow-usage", "--request-id", "reported:probe")
        self.assertEqual(scoped["reported_revisions"], 3)
        self.assertEqual([link["revision"] for link in scoped["reported_links"]], [1, 2, 3])
        self.assertNotIn("private", json.dumps(scoped["reported_links"]))

    def test_capture_is_optional(self):
        for mode in ("absent", "off", "missing destination"):
            if mode == "off":
                self.launcher("capture", "off")
            if mode == "missing destination":
                self.launcher("capture", "on")
                self.events_file.rename(self.root / "saved")
            self.assertEqual(self.send(result=mode, failures=["one"])["status"], "REPORTED")
            self.assertFalse(self.events_file.exists())

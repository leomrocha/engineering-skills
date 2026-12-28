"""One changed input: affected and unaffected stages, retained results, protected files and requested values."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "kb")]
from harness import operations, planning, registry  # noqa: E402
from harness.state import Store, digest  # noqa: E402

# Each result holds a random mark. An equal mark in two results proves that the program ran one time.
PROGRAM = ("import json, os, sys\ngiven = json.load(open(sys.argv[1]))\n"
           "print(json.dumps(dict(value=given.get('x', 1) * {factor}, mark=os.urandom(8).hex())))\n")
# Invented routes of three subjects: first -> second -> last, and side -> last.
BEAM = ("beam-load", "beam-strength", "beam-finish", "beam-report")
CIRCUIT = ("cable-current", "cable-drop", "cable-colour", "cable-report")
TABLE = ("table-read", "table-join", "table-names", "table-report")


def stage(ident, output, *needs, **more):
    return dict(id=ident, method="Calculate " + ident, output=output, protocol="Invented protocol", approval_rule="None",
                failure_action="Return the missing observation", stop_condition="Stop at this output",
                prerequisites=list(needs), required_observations=[], reviewer_roles=[]) | more


class Project(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        home = Path(workspace.name).resolve()
        self.project = home / "p"
        (self.project / ".engineering-skills").mkdir(parents=True)
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "private"),
                                 XDG_CONFIG_HOME=str(home / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store, self.revision, self.events = Store(self.project), 1, 0

    def write(self, name, value):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        path.chmod(0o600)
        return digest(path.read_bytes())

    def command(self, *args, data=None, code=0, script="eng_sk"):
        done = subprocess.run([sys.executable, "-B", str(ROOT / f"scripts/{script}.py"), *args],
                              capture_output=True, text=True, cwd=self.project, input=json.dumps(data))
        self.assertEqual(done.returncode, code, done.stderr[-800:] + done.stdout[:800])
        return json.loads(done.stdout or done.stderr)

    def govern(self, versions, mode="local", names=(), **policy):
        self.policy = dict(stage_control=dict(
            project="fixture", operator_uid=os.getuid(), journal=str(self.store.base), versions_path="versions.json",
            governed_operations=dict.fromkeys(names, mode), reviewer_records={}), **policy)
        self.write(".engineering-skills/policy.json", self.policy)
        self.write("versions.json", versions)

    def procedure(self, name, factor=2, calculation=True, **more):
        entry = name.replace("-", "_") + ".py"
        self.write(entry, PROGRAM.format(factor=factor))
        contract = dict(operation=name, role="mechanical-engineer", entry=entry, term=name, source="Invented note", owner="author",
                        aliases=[], conditions={}, checks=["value"], cases=[dict(input=dict(x=1), expected=dict(value=factor))])
        if calculation:
            contract["calculation"] = dict(access="read-only", deterministic=True, inputs=["x"], assumptions={},
                                           formula=f"value = {factor} x", result_reference="value")
        receipt = registry.stage(self.store, contract | more)
        registry.activate(self.store, name, receipt["revision"], self.store.snapshot()["active"].get(name), "reviewer")

    def choose(self, stages, *, evidence=(), revision="R1", **more):
        request = dict(version=1, project="fixture", request_id="case-1", revision=revision, purpose="check the part",
                       decision="release the part", intended_result=stages[-1]["output"], stop_condition="At the decision",
                       evidence=list(evidence), routes=[dict(
                           id="main", revision=self.revision, kind="procedure", scope="part", outcome=stages[-1]["output"],
                           rationale="Invented", first_useful_output=stages[0]["output"], stop_condition="At the decision",
                           stages=stages, targets=[stages[-1]["id"]])]) | more
        self.write("case.json", request)
        self.artifact, proposal = revision, planning.plan(request)
        self.assertTrue(proposal["alternatives"], proposal["unavailable"])
        self.event(stages[-1]["id"], "choose", case="case.json", plan_digest=proposal["digest"],
                   route_digest=proposal["alternatives"][0]["digest"])

    def ref(self, ident):
        return dict(project="fixture", route_id="main", route_revision=self.revision, artifact_revision=self.artifact, stage_id=ident)

    def event(self, ident, disposition, **more):
        self.events += 1
        record = dict(self.ref(ident), scope="part", disposition=disposition, event_id=f"event-{self.events}") | more
        operations.decide(self.store, record)
        return record["event_id"]

    def permit(self, name, ident, given, **more):
        event = self.event(name, "authorize", operation=name, request_id=ident, input_digest=digest(given),
                           **(dict(effects=[]) | more))
        return dict(request_id=ident, input=given, stage_ref=dict(self.ref(name), authorization_event_id=event))

    def execute(self, name, number, x=3, **more):
        return self.command("execute", name, data=self.permit(name, f"{name}-{number}", dict(x=x)) | more)

    def view(self, ident):
        task = self.command("status", ident, "--detail", "task")
        coverage = task["impact_coverage"]
        stages = [row["stage"] for row in (*task["impact"], *task["unaffected"])]
        self.assertEqual(len(stages), len(set(stages)))
        self.assertEqual(set(stages), set(self.names))
        return {row["stage"]: row for row in task["impact"]}, {row["stage"]: row for row in task["unaffected"]}, coverage

    def stages(self, version="A", **more):
        first, second, side, last = self.names
        return [stage(first, "First", operation=first, input_versions={"first": version}),
                stage(second, "Second", first, operation=second), stage(side, "Side", operation=side, input_versions={"side": "A"}),
                stage(last, "Last", second, side, operation=last)]

    def ready(self, names=BEAM, *, calculation=True, run=True):
        self.names = names
        self.govern(dict(first="A", side="A"), names=names)
        for name in names:
            self.procedure(name, calculation=calculation)
        self.choose(self.stages())
        self.first = {name: self.execute(name, 1) for name in names} if run else {}
        for name, job in self.first.items():
            self.assertEqual(job["status"], "VERIFIED", job.get("gap"))

    def revise(self, stages, **more):
        self.revision += 1
        self.choose(stages, **more)


class ChangedInput(Project):
    def test_three_subjects_name_the_affected_and_the_retained_stages(self):
        for number, names in enumerate((BEAM, CIRCUIT, TABLE)):
            if number:
                self.setUp()
            with self.subTest(names=names):
                self.ready(names)
                first, second, side, last = names
                affected, unaffected, coverage = self.view(last + "-1")
                self.assertEqual((affected, coverage["information"], coverage["missing"], coverage["rerun"]), ({}, "COMPLETE", [], []))
                self.write("versions.json", dict(first="B", side="A"))
                affected, unaffected, coverage = self.view(last + "-1")
                self.assertEqual(list(affected), [first, second, last])
                self.assertEqual({row["next"] for row in affected.values()}, {"run"})
                self.assertEqual(affected[last]["causes"][0]["observed_revision"], "B")
                self.assertEqual(affected[first]["result"]["request_id"], first + "-1")
                row = unaffected[side]
                self.assertEqual((row["reuse"], row["compared"]), ("retained", ["input.side", "method", "policy"]))
                self.assertEqual(row["result"]["result_digest"], self.first[side]["output_digest"])
                self.assertEqual((coverage["rerun"], coverage["retained"]), ([first, second, last], [side]))
                self.revise(self.stages("B"))
                affected, unaffected, coverage = self.view(last + "-1")
                self.assertEqual((list(affected), list(unaffected)), ([first, second, last], [side]))
                self.assertEqual(coverage["route"], dict(route_id="main", route_revision=1, current_route_revision=2))
                self.assertIn(["input.first"], [cause.get("parts") for cause in affected[first]["causes"]])
                jobs = {name: self.execute(name, 2, x=3 if name == side else 5) for name in names}
                record = jobs[side]["calculation_record"]
                self.assertEqual((record["invocation_count"], record["reused_from"]["request_id"], record["reused_from"]["route_revision"]),
                                 (0, side + "-1", 1))
                self.assertEqual(jobs[side]["result"], self.first[side]["result"])
                self.assertEqual([jobs[name]["calculation_record"]["invocation_count"] for name in (first, second, last)], [1, 1, 1])
                self.assertEqual({jobs[name]["result"]["value"] for name in (first, second, last)}, {10})

    def test_a_change_taken_back_restores_the_first_view(self):
        self.ready()
        before = self.view("beam-report-1")
        changes = {
            "input version": lambda: self.write("versions.json", dict(first="B", side="A")),
            "missing version": lambda: self.write("versions.json", dict(side="A")),
            "case": lambda: self.write("case.json", json.loads((self.project / "case.json").read_text()) | dict(decision="Other")),
            "policy": lambda: self.write(".engineering-skills/policy.json", self.policy | dict(deny_llm=True)),
        }
        files = {name: (self.project / name).read_text() for name in ("versions.json", "case.json", ".engineering-skills/policy.json")}
        for name, change in changes.items():
            with self.subTest(name):
                change()
                affected, unaffected, coverage = self.view("beam-report-1")
                if name == "case":
                    self.assertEqual({row["next"] for row in affected.values()}, {"choose"})
                    self.assertEqual(affected["beam-load"]["causes"][0]["case_fields"], ["decision"])
                    self.assertEqual((affected["beam-load"]["status"], len(affected), coverage["rerun"]), ("UNKNOWN", 4, []))
                elif name == "missing version":
                    self.assertEqual((coverage["information"], coverage["missing"]), ("INCOMPLETE", [dict(
                        stage="beam-load", name="input.first", reason="current input revision record unavailable")]))
                elif name == "policy":
                    self.assertEqual({affected[key]["causes"][0]["reason"] for key in affected}, {"project policy changed"})
                    self.assertEqual(len(affected), 4)
                self.assertNotEqual(affected, {})
                for file, text in files.items():
                    self.write(file, text)
                self.assertEqual(self.view("beam-report-1"), before)

    def test_method_and_withdrawn_permission(self):
        self.ready()
        earlier = self.store.snapshot()["active"]["beam-strength"]
        self.procedure("beam-strength", factor=3)
        affected, unaffected, coverage = self.view("beam-report-1")
        self.assertEqual((list(affected), coverage["rerun"]), (["beam-strength", "beam-report"], ["beam-strength", "beam-report"]))
        cause = affected["beam-report"]["causes"][0]
        self.assertEqual((cause["reason"], cause["method_revision"]), ("active method revision changed", earlier))
        self.assertEqual(cause["observed_method"], self.store.snapshot()["active"]["beam-strength"])
        event = self.first["beam-finish"]["stage_ref"]["authorization_event_id"]
        self.event("beam-finish", "withdraw", authorization_event_id=event)
        affected, unaffected, _ = self.view("beam-report-1")
        self.assertEqual(list(unaffected), ["beam-load"])
        self.assertEqual(affected["beam-finish"]["causes"][0]["reason"], "authorization withdrawn, stopped or replaced")
        self.revise(self.stages())
        self.assertNotIn("reused_from", self.execute("beam-finish", 2)["calculation_record"])

    def test_file_evidence_affects_the_stages_that_pin_it(self):
        self.names = ("beam-load", "beam-finish")
        self.govern({}, names=self.names)
        for name in self.names:
            self.procedure(name)
        pin = self.write("load.txt", "5 kN")
        evidence = [dict(id="loads", revision=1, applicable=True, path="load.txt", sha256=pin)]
        self.choose([stage("beam-finish", "Finish", operation="beam-finish"),
                     stage("beam-load", "Load", "beam-finish", operation="beam-load", required_observations=["loads"])], evidence=evidence)
        for name in reversed(self.names):
            self.assertEqual(self.execute(name, 1)["status"], "VERIFIED")
        _, unaffected, coverage = self.view("beam-load-1")
        self.assertEqual(unaffected["beam-load"]["compared"], ["evidence.loads", "method", "policy"])
        self.assertEqual([row["name"] for row in coverage["missing"]], ["dependencies"])
        self.assertEqual(coverage["missing"][0]["stage"], "beam-finish")
        self.write("load.txt", "6 kN")
        affected, unaffected, coverage = self.view("beam-load-1")
        self.assertEqual((list(affected), list(unaffected)), (["beam-load"], ["beam-finish"]))
        (self.project / "load.txt").unlink()
        affected, _, coverage = self.view("beam-load-1")
        self.assertEqual(affected["beam-load"]["status"], "UNKNOWN")
        self.assertIn(("beam-load", "evidence.loads"), [(row["stage"], row["name"]) for row in coverage["missing"]])

    def test_changed_condition_affects_the_methods_that_name_it(self):
        self.names = BEAM[:3]
        self.govern({}, names=self.names)
        self.procedure("beam-load", conditions={"temperature": 20})
        self.procedure("beam-strength")
        self.procedure("beam-finish")
        route = [stage("beam-load", "Load", operation="beam-load"), stage("beam-strength", "Strength", operation="beam-strength"),
                 stage("beam-finish", "Finish", "beam-load", "beam-strength")]
        self.choose(route, conditions={"temperature": 20})
        ident = self.execute("beam-strength", 1)["request_id"]
        self.revise(route, conditions={"temperature": 80})
        affected, unaffected, _ = self.view(ident)
        self.assertEqual((list(affected), list(unaffected)), (["beam-load", "beam-finish"], ["beam-strength"]))
        self.assertEqual(affected["beam-load"]["causes"][0]["parts"], ["conditions.temperature"])
        self.assertEqual((affected["beam-finish"]["status"], affected["beam-finish"]["next"]), ("UNKNOWN", "review"))

    def test_a_stage_absent_from_the_route_is_no_stage_to_run(self):
        self.ready()
        first, second, side, last = self.names
        kept = [row for row in self.stages() if row["id"] != side]
        self.revise([*kept[:2], dict(kept[2], prerequisites=[second])])
        affected, unaffected, coverage = self.view(last + "-1")
        self.assertEqual((list(affected), list(unaffected)), ([side, last], [first, second]))
        row = affected[side]
        self.assertEqual((row["next"], row["causes"][0]["reason"], row["result"]["request_id"]),
                         ("none", "stage absent from the current route revision", side + "-1"))
        self.assertEqual((affected[last]["next"], coverage["rerun"], coverage["retained"]), ("run", [last], [first, second]))
        reply = self.command("decide", code=2, data=dict(self.ref(side), scope="part", disposition="authorize", event_id="absent",
                                                         operation=side, request_id="absent", input_digest="a" * 64, effects=[]))
        self.assertIn("stage is outside the chosen route", reply["reason"])
        self.revise(self.stages())
        affected, unaffected, coverage = self.view(last + "-1")
        self.assertEqual((affected, coverage["rerun"], coverage["retained"]), ({}, [], list(self.names)))

    def test_a_request_of_the_new_revision_names_each_stage_to_run_and_to_keep(self):
        for number, names in enumerate((BEAM, CIRCUIT, TABLE)):
            if number:
                self.setUp()
            with self.subTest(names=names):
                self.ready(names)
                first, second, side, last = names
                self.write("versions.json", dict(first="B", side="A"))
                self.revise(self.stages("B"))
                self.execute(first, 2, x=5)
                affected, unaffected, coverage = self.view(first + "-2")
                self.assertEqual((affected, coverage["rerun"], coverage["retained"]), ({}, [second, last], [first, side]))
                self.assertEqual({name: row["reuse"] for name, row in unaffected.items()},
                                 {first: "retained", second: "no_result", side: "retained", last: "no_result"})
                self.assertEqual(unaffected[side]["result"], dict(request_id=side + "-1", engineering_verdict=None,
                                                                  result_digest=self.first[side]["output_digest"]))
                self.assertEqual(unaffected[side]["compared"], ["input.side", "method", "policy", "route"])
                self.assertEqual(self.execute(side, 2)["calculation_record"]["reused_from"]["request_id"], side + "-1")
                for name in (second, last):
                    self.assertNotIn("reused_from", self.execute(name, 2, x=5)["calculation_record"])
                affected, unaffected, coverage = self.view(first + "-2")
                self.assertEqual((affected, coverage["rerun"], coverage["retained"]), ({}, [], [first, second, side, last]))

    def test_the_view_and_the_launcher_agree_on_a_stage_without_a_result(self):
        self.ready()
        first, second, side, last = self.names
        self.revise(self.stages())
        self.execute(side, 2)
        self.assertEqual(self.view(side + "-2")[2]["retained"], list(self.names))
        self.write("versions.json", dict(first="B", side="A"))
        self.revise(self.stages("B"))
        self.execute(side, 3)
        self.assertEqual(self.view(side + "-3")[2]["rerun"], [first, second, last])
        # The third earlier revision has equal stages again, and the newest one has none.
        self.write("versions.json", dict(first="A", side="A"))
        self.revise(self.stages())
        self.execute(side, 4)
        coverage = self.view(side + "-4")[2]
        self.assertEqual((coverage["rerun"], coverage["retained"]), ([], list(self.names)))
        for name in (first, second, last):
            self.assertIn("reused_from", self.execute(name, 4)["calculation_record"])
        self.procedure(first, factor=3)
        self.revise(self.stages())
        self.execute(side, 5)
        self.assertEqual(self.view(side + "-5")[2]["rerun"], [first, second, last])
        self.assertNotIn("reused_from", self.execute(first, 5)["calculation_record"])
        self.write(".engineering-skills/policy.json", dict(self.policy, deny_llm=True))
        self.revise(self.stages())
        self.execute(side, 6)
        self.assertEqual(self.view(side + "-6")[2]["rerun"], [first, second, last])

    def test_a_stage_with_an_open_request_is_no_stage_to_run(self):
        self.names = ("cut", "beam-load")
        self.govern({}, names=self.names)
        self.policy["stage_control"]["governed_operations"]["cut"] = "cad"
        self.write(".engineering-skills/policy.json", self.policy)
        self.procedure("beam-load")
        self.choose([stage("beam-load", "Load", operation="beam-load"), stage("cut", "Cut", "beam-load", operation="cut")])
        self.execute("beam-load", 1)
        self.assertEqual(self.view("beam-load-1")[2]["rerun"], ["cut"])
        effect = dict(effect_id="e1", target=dict(document_id="editor", revision=1), payload_digest="b" * 64)
        given = self.permit("cut", "cad-1", dict(x=1), effects=[effect])
        self.command("prepare", "cut", data=given)
        for status in ("PENDING", "HANDED_OFF"):
            if status == "HANDED_OFF":
                self.command("stage-check", data=dict(effect, operation="cut", request_id="cad-1", stage_ref=given["stage_ref"]))
            with self.subTest(status):
                _, unaffected, coverage = self.view("beam-load-1")
                self.assertEqual((unaffected["cut"]["reuse"], coverage["rerun"], coverage["information"]), ("no_result", [], "INCOMPLETE"))
                self.assertIn(dict(stage="cut", name="result", reason=f"the request cad-1 has no final result, its status is {status}"),
                              coverage["missing"])

    def test_request_without_a_route_has_no_new_field(self):
        self.procedure("beam-load")
        self.command("execute", "beam-load", data=dict(request_id="r1", input=dict(x=1)))
        task = self.command("status", "r1", "--detail", "task")
        self.assertEqual(task["impact"], [])
        self.assertFalse({"unaffected", "impact_coverage"} & task.keys())


class RetainedResult(Project):
    def reuse(self, job):
        return job["calculation_record"].get("reused_from", {}).get("request_id")

    def test_a_new_authorization_is_needed(self):
        self.ready(run=False)
        self.execute("beam-finish", 1)
        earlier = self.ref("beam-finish")
        self.revise(self.stages("A")[:1] + [dict(self.stages()[1], output="Checked strength")] + self.stages()[2:])
        event = self.store.snapshot()["jobs"]["beam-finish-1"]["stage_ref"]["authorization_event_id"]
        job = self.command("execute", "beam-finish", code=2, data=dict(
            request_id="beam-finish-9", input=dict(x=3), stage_ref=dict(earlier, authorization_event_id=event)))
        self.assertIn("route superseded", job.get("reason") or job["gap"])
        self.assertEqual(self.reuse(self.execute("beam-finish", 2)), "beam-finish-1")

    def test_a_result_of_another_identity_is_no_source(self):
        self.ready(run=False)
        first = self.execute("beam-finish", 1)
        self.execute("beam-load", 1)
        for field in ("session", "actor", "project"):
            with self.subTest(field):
                with self.store.transaction() as state:
                    job = state["jobs"]["beam-finish-1"]
                    kept, job[field] = job[field], "f" * 64
                self.revise(self.stages())
                self.execute("beam-load", field)
                self.assertIn("beam-finish", self.view("beam-load-" + field)[2]["rerun"])
                job = self.execute("beam-finish", field)
                self.assertEqual((job["status"], self.reuse(job)), ("VERIFIED", None))
                self.assertNotEqual(job["result"]["mark"], first["result"]["mark"])
                with self.store.transaction() as state:
                    state["jobs"]["beam-finish-1"][field] = kept
                    del state["jobs"]["beam-finish-" + field]
        self.revise(self.stages())
        self.assertEqual(self.reuse(self.execute("beam-finish", 2)), "beam-finish-1")

    def test_a_result_with_a_withdrawn_authorization_is_no_source(self):
        self.ready(run=False)
        for number, name in enumerate(("beam-load", "beam-finish")):
            job = self.execute(name, 1)
            if number:
                self.event(name, "withdraw", authorization_event_id=job["stage_ref"]["authorization_event_id"])
        with self.store.transaction() as state:
            self.assertIsNone(operations.carry_refusal(self.store, state, state["jobs"]["beam-load-1"]))
            self.assertEqual(operations.carry_refusal(self.store, state, state["jobs"]["beam-finish-1"]),
                             "authorization withdrawn, stopped or replaced")

    def test_a_difference_runs_the_program(self):
        self.ready(run=False)
        first = self.execute("beam-finish", 1)
        changed = self.stages()
        changed[2]["input_versions"] = {"side": "B"}
        cases = {
            "input": lambda: (self.revise(self.stages()), self.execute("beam-finish", "input", x=4))[1],
            "protocol": lambda: (self.revise([*self.stages()[:2], dict(self.stages()[2], protocol="Other"), self.stages()[3]]),
                                 self.execute("beam-finish", "protocol"))[1],
            "version": lambda: (self.write("versions.json", dict(first="A", side="B")), self.revise(changed),
                                self.execute("beam-finish", "version"))[2],
            "method": lambda: (self.write("versions.json", dict(first="A", side="A")), self.procedure("beam-finish", factor=4),
                               self.revise(self.stages()), self.execute("beam-finish", "method"))[3],
        }
        for name, case in cases.items():
            with self.subTest(name):
                job = case()
                self.assertEqual((job["status"], self.reuse(job)), ("VERIFIED", None))
                self.assertNotEqual(job["result"]["mark"], first["result"]["mark"])

    def test_two_results_that_differ_run_the_program(self):
        self.ready(run=False)
        self.execute("beam-finish", 1)
        self.execute("beam-finish", "again")
        _, unaffected, _ = self.view("beam-finish-1")
        self.assertEqual(unaffected["beam-finish"]["reuse"], "runs_again")
        self.revise(self.stages())
        self.assertIsNone(self.reuse(self.execute("beam-finish", 2)))

    def test_the_result_of_a_changed_prerequisite_is_no_source(self):
        self.ready(run=False)
        self.execute("beam-load", 1)
        self.execute("beam-strength", 1)
        self.revise(self.stages())
        self.execute("beam-load", 2, x=9)
        self.assertIsNone(self.reuse(self.execute("beam-strength", 2)))
        self.revise(self.stages())
        self.assertEqual(self.reuse(self.execute("beam-load", 3)), "beam-load-1")
        self.assertEqual(self.reuse(self.execute("beam-strength", 3)), "beam-strength-1")

    def test_a_procedure_without_calculation_runs_again(self):
        self.ready(calculation=False)
        self.revise(self.stages("A")[:3] + [dict(self.stages()[3], protocol="Other")])
        affected, unaffected, coverage = self.view("beam-report-1")
        self.assertEqual({row["reuse"] for row in unaffected.values()}, {"runs_again"})
        self.assertEqual((coverage["retained"], coverage["rerun"]), ([], list(BEAM)))
        self.assertNotEqual(self.execute("beam-load", 2)["result"], self.first["beam-load"]["result"])

    def test_values_equal_those_of_a_project_that_runs_each_stage(self):
        self.ready()
        self.write("versions.json", dict(first="B", side="A"))
        self.revise(self.stages("B"))
        values = {name: self.execute(name, 2, x=5 if name != "beam-finish" else 3)["result"]["value"] for name in BEAM}
        self.setUp()
        self.names = BEAM
        self.govern(dict(first="B", side="A"), names=BEAM)
        for name in BEAM:
            self.procedure(name)
        self.choose(self.stages("B"))
        self.assertEqual(values, {name: self.execute(name, 1, x=5 if name != "beam-finish" else 3)["result"]["value"] for name in BEAM})

    def test_an_earlier_state_stays_readable(self):
        self.ready(run=False)
        self.execute("beam-finish", 1)
        with self.store.transaction() as state:
            for record in state["decision_routes"].values():
                del record["case_fields"]
            del state["jobs"]["beam-finish-1"]["policy_revision"]
        _, unaffected, coverage = self.view("beam-finish-1")
        self.assertIn(dict(stage="beam-finish", name="policy", reason="the stored result names no revision of its policy"),
                      coverage["missing"])
        self.revise(self.stages())
        _, unaffected, coverage = self.view("beam-finish-1")
        self.assertEqual(len(unaffected), 4)
        self.assertIn("conditions", {row["name"] for row in coverage["missing"]})
        self.write("case.json", dict(json.loads((self.project / "case.json").read_text()), decision="Other"))
        with self.store.transaction() as state:
            for record in state["decision_routes"].values():
                record.pop("case_fields", None)
        self.assertIsNone(self.view("beam-finish-1")[0]["beam-finish"]["causes"][0]["case_fields"])


class ProtectedFile(Project):
    def setUp(self):
        super().setUp()
        self.kept = self.write("out/plate.json", '{"value":1}')
        with self.store.transaction() as state:
            state.setdefault("decision_goals", {})["keeper"] = dict(
                goal_id="keeper", status="ACTIVE", project=self.store.key, actor=self.store.actor, session=self.store.session,
                request_refs=[dict(request_id="other")], decision_choices=[], exceptions=[], completion_checks=[], permitted_operations=[],
                targets=[dict(id="t", request_id="other", artifact_path="out/plate.json", output_digest=self.kept)])

    def cad(self, *targets):
        self.names = ("cut",)
        self.govern({}, mode="cad", names=["cut"])
        self.choose([stage("cut", "Cut", operation="cut")])
        self.effects = [dict(effect_id=f"e{number}", target=dict(source_digest="a" * 64, output_target=name), payload_digest="b" * 64)
                        for number, name in enumerate(targets)]
        self.given = self.permit("cut", "cad-1", dict(x=1), effects=self.effects)
        self.assertEqual(self.command("prepare", "cut", data=self.given)["status"], "PENDING")

    def handoff(self, effect, code):
        return self.command("stage-check", code=code, data=dict(
            effect, operation="cut", request_id="cad-1", stage_ref=self.given["stage_ref"]))

    def test_local_write_to_another_spelling(self):
        self.procedure("beam-load")
        (self.project / "OUT").mkdir(exist_ok=True)
        for number, name in enumerate(("out/plate.json", "out/Plate.json", "OUT/plate.json")):
            with self.subTest(name):
                present = (self.project / name).exists()
                self.command("execute", "beam-load", code=2 if present else 0, data=dict(
                    request_id=f"w{number}", input=dict(x=1), output_path=name, **(dict(previous_digest=self.kept) if present else {})))
                self.assertEqual(digest((self.project / "out/plate.json").read_bytes()), self.kept)
        job = self.command("execute", "beam-load", data=dict(request_id="w9", input=dict(x=1), output_path="out/other.json"))
        self.assertEqual(job["status"], "VERIFIED")

    def test_effect_of_another_program(self):
        (self.project / "alias").symlink_to(self.project / "out")
        self.cad("out/plate.json", "out/other.json", "alias/plate.json", str(self.project / "out/plate.json"), "x/../out/plate.json")
        for effect in (self.effects[0], *self.effects[2:]):
            with self.subTest(effect["target"]["output_target"]):
                reason = self.handoff(effect, 2)["reason"]
                self.assertIn("goal-protected artifact write blocked: keeper protects out/plate.json", reason)
        self.assertEqual(self.handoff(self.effects[1], 0)["status"], "AUTHORIZED")
        with self.store.transaction() as state:
            state["decision_goals"]["keeper"]["status"] = "COMPLETED"
        self.assertEqual(self.handoff(self.effects[0], 0)["status"], "AUTHORIZED")


class RequestedValue(Project):
    def test_equal_different_and_incomparable_values(self):
        force = lambda value, unit: dict(value=value, unit=unit)  # noqa: E731
        cases = [
            (20, 20.0, "VERIFIED"), (force(5, "kN"), force(5000, "N"), "VERIFIED"), (force(5, "bolt"), force(5.0, "bolt"), "VERIFIED"),
            ([0, 0, 10], [0.0, 0.0, 10.0], "VERIFIED"), (dict(a=force(1, "m")), dict(a=force(1000, "mm")), "VERIFIED"),
            (False, False, "VERIFIED"), (False, 0, "NO_EFFECT"), (True, 1, "NO_EFFECT"), (-3, 3, "NO_EFFECT"), ("20", 20, "NO_EFFECT"),
            (force(5, "kN"), force(6, "kN"), "NO_EFFECT"), (force(5, "kN"), force(5, "mm"), "NO_EFFECT"), ([1, 2], [1], "NO_EFFECT"),
            ([1, force(5, "kN")], [2, 5], "NO_EFFECT"),
            (force(5, "kN"), 5000, "UNKNOWN"), (force(5, "kN"), force(5000, None), "UNKNOWN"), (5, force(5, "kN"), "UNKNOWN"),
            (force(5, "kN"), force(5, "bolt"), "UNKNOWN")]
        for expected, actual, status in cases:
            with self.subTest(expected=expected, actual=actual):
                found = operations.check_effect(
                    dict(target="b", artifact_revision="R1", checks={"load": expected}),
                    dict(target="b", artifact_revision="R1", values={"load": actual}, evidence="readback"))
                self.assertEqual(found["status"], status)
                if status == "UNKNOWN":
                    self.assertRegex(found["reason"], "has no unit|no conversion is known")
                passed, _, _, issue = operations.evaluate_goal_condition(
                    dict(id="load", expected=expected), dict(result={"load": actual}, checks=["load"]))
                self.assertEqual((passed, bool(issue)), (status == "VERIFIED", status != "VERIFIED"))

    def test_effect_without_a_requested_value(self):
        self.names = ("cut",)
        self.govern({}, mode="cad", names=["cut"])
        self.choose([stage("cut", "Cut", operation="cut")])
        plain, checked = (dict(effect_id=name, target=dict(document_id=name, revision=1), payload_digest="b" * 64) for name in ("e1", "e2"))
        expected = dict(target="bracket", artifact_revision="R1", checks={"gap": 20, "load": dict(value=5, unit="kN")})
        given = self.permit("cut", "cad-1", dict(x=1), effects=[plain, dict(checked, expected_effect=expected)])
        self.command("prepare", "cut", data=given)
        for effect, values in ((plain, None), (checked, {"gap": 20.0, "load": dict(value=5000, unit="N")})):
            handoff = self.command("stage-check", data=dict(effect, operation="cut", request_id="cad-1", stage_ref=given["stage_ref"]))
            seen = dict(target="bracket", artifact_revision="R1", values=values, evidence="readback 1")
            receipt = dict(effect, request_id="cad-1", handoff_id=handoff["handoff_id"], software_status="PASS", result_digest=digest(seen),
                           **(dict(observed_effect=seen) if values else {}))
            reply = self.command("stage-result", data=receipt)
            self.assertEqual(reply["effects_without_value_check"], ["e1"])
            self.assertEqual(self.command("stage-result", data=receipt), reply)
        self.assertEqual(reply["effect_check"]["status"], "VERIFIED")
        job = self.command("status", "cad-1")
        self.assertEqual((job["status"], job["effects_without_value_check"]), ("VERIFIED", ["e1"]))
        self.assertEqual(operations.compact_job(job)["effects_without_value_check"], ["e1"])


class UnreadConditions(Project):
    def request(self, **more):
        procedure = stage("a", "report", purpose="mount", scope="plate", source_refs=["s"], title="A")
        return dict(version=1, project="x", request_id="r", revision="1", purpose="mount", decision="method", intended_result="report",
                    stop_condition="done", procedures=[procedure, dict(procedure, id="b", method="B")],
                    evidence=[dict(id="s", revision=1, applicable=True)]) | more

    def test_each_type_in_each_place(self):
        base, empty = self.request(), planning.plan(self.request())
        route = dict(id="r1", kind="procedure", scope="plate", outcome="report", rationale="x", first_useful_output="report",
                     stop_condition="done", stages=[stage("z", "report")], targets=["z"])
        for value in ("dry", ["dry"], 20, None, {}):
            places = {
                "request": self.request(conditions=value),
                "procedures.a": self.request(procedures=[dict(base["procedures"][0], conditions=value), base["procedures"][1]]),
                "routes.r1": self.request(procedures=[], routes=[dict(route, conditions=value)]),
                "evidence.s.procedure": self.request(procedures=[], evidence=[dict(
                    base["evidence"][0], procedure=dict(base["procedures"][0], conditions=value))]),
            }
            for source, request in places.items():
                with self.subTest(source=source, value=value):
                    result = self.command("plan", data=request)
                    self.assertTrue(result["alternatives"], result["unavailable"])
                    unread = [] if value in (None, {}) else [dict(field="conditions", source=source, value=value,
                                                                  reason="no object with named conditions")]
                    self.assertEqual(result["functional_context"].get("unread", []), unread)
        self.assertEqual(planning.plan(self.request(conditions={}))["alternatives"], empty["alternatives"])


class StepDifferences(Project):
    def test_each_step_names_what_differs(self):
        for name in ("area", "load", "sum"):
            self.write(f"{name}.py", PROGRAM.format(factor=2))
        number = [dict(name="value", type="number")]
        steps = [dict(id=name, action=name, entry=f"{name}.py", inputs=[key], outputs=number, **more)
                 for name, key, more in (("area", "a", {}), ("load", "b", {}), ("sum", "c", dict(needs=["area", "load"])))]
        contract = dict(operation="plate-sum", role="mechanical-engineer", entry="sum.py", dependencies=["area.py", "load.py"], term="plate",
                        source="Invented note", owner="author", aliases=[], conditions={}, checks=["value"],
                        cases=[dict(input=dict(a=1, b=1, c=1), expected=dict(value=2))], definition=dict(
                            goal="Give the sum", inputs=[dict(name=key, type="number") for key in "abc"], outputs=number, steps=steps))

        def activate(spec):
            receipt = registry.stage(self.store, spec)
            registry.activate(self.store, "plate-sum", receipt["revision"], self.store.snapshot()["active"].get("plate-sum"), "reviewer")

        def inspect(ident, **given):
            self.command("prepare", "plate-sum", data=dict(request_id=ident, input=dict(a=1, b=1, c=1) | given))
            rows = self.command("inspect", ident, script="eng_sk_procedure")["steps"]
            self.assertTrue(all(("differs" in row) == (row["state"] == "to_run") for row in rows))
            return {row["id"]: row["differs"] for row in rows if "differs" in row}

        activate(contract)
        self.assertEqual(inspect("s0"), dict(area=[], load=[], sum=["needs.area", "needs.load"]))
        self.assertEqual(self.command("execute", "plate-sum", data=dict(request_id="s1", input=dict(a=1, b=1, c=1)))["status"], "VERIFIED")
        self.assertEqual(inspect("s2", a=2), dict(area=["input.a"], sum=["needs.area"]))
        self.assertEqual(inspect("s3", b=2), dict(load=["input.b"], sum=["needs.load"]))
        self.assertEqual(inspect("s4", c=2), dict(sum=["input.c"]))
        self.write("load.py", PROGRAM.format(factor=3))
        activate(contract)
        self.assertEqual(inspect("s5"), dict(load=["procedure"], sum=["needs.load"]))


if __name__ == "__main__":
    unittest.main()

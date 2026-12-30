"""Run a procedure in steps, reuse each stored step result, name the failed step and find the usable part of a plan."""

import copy
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import checks, operations, planning, policy, procedure, registry  # noqa: E402
from harness.state import Store, digest  # noqa: E402

# Each result holds a random mark. An equal mark in two requests proves that the step ran one time.
SCRIPT = """import json, os, sys
given = json.load(open(sys.argv[1]))
used = given.get("steps", {{}})
mark = os.urandom(8).hex()
{body}
"""


def amount(value, unit):
    return dict(value=value, unit=unit)


def step(ident, action, entry, inputs, needs, *outputs):
    return dict(id=ident, action=action, entry=entry, inputs=inputs, needs=needs,
                outputs=[dict(name=name, type="number") for name in outputs])


# Invented procedures of three subjects: a plate, a table import and a supply cable.
PLATE = dict(
    operation="plate-load", role="mechanical-engineer", goal="Give the permitted load of a plate with a hole",
    input=dict(width=amount(100, "mm"), thickness=amount(10, "mm"), stress=amount(200, "MPa"), hole=amount(20, "mm")),
    steps=[step("area", "Compute the gross section area.", "area.py", ["width", "thickness"], [], "area"),
           step("load", "Compute the gross load.", "load.py", ["stress"], ["area"], "load"),
           step("net", "Reduce the load for the hole.", "net.py", ["width", "hole"], ["load"], "net")],
    files={"area.py": 'print(json.dumps(dict(area=given["width"]["value"] * given["thickness"]["value"], mark=mark)))',
           "load.py": 'print(json.dumps(dict(load=used["area"]["area"] * given["stress"]["value"], mark=mark)))',
           "net.py": 'if given["hole"]["value"] >= given["width"]["value"]:\n'
                     '    raise SystemExit("the hole is larger than the plate")\n'
                     'print(json.dumps(dict(net=used["load"]["load"] * (1 - given["hole"]["value"] / given["width"]["value"]),'
                     ' mark=mark)))'},
    result=dict(net=160000.0), change=dict(hole=amount(50, "mm")), changed=100000.0)
IMPORT = dict(
    operation="import-time", role="software-engineer", goal="Give the time of a table import",
    input=dict(table=dict(rows=5000), batch=500, delay=amount(20, "ms")),
    steps=[step("batches", "Count the batches.", "batches.py", ["table.rows", "batch"], [], "count"),
           step("total", "Add the delay of each batch.", "total.py", ["delay"], ["batches"], "total")],
    files={"batches.py": 'print(json.dumps(dict(count=-(-given["table"]["rows"] // given["batch"]), mark=mark)))',
           "total.py": 'print(json.dumps(dict(total=used["batches"]["count"] * given["delay"]["value"], mark=mark)))'},
    result=dict(total=200), change=dict(delay=amount(1, "s")), changed=10000)
CABLE = dict(
    operation="cable-loss", role="electrical-engineer", goal="Give the lost power of a supply cable",
    input=dict(length=amount(10, "m"), current=amount(2, "A")),
    steps=[step("ohms", "Compute the resistance of the conductor.", "ohms.py", ["length"], [], "ohm"),
           step("loss", "Compute the lost power.", "loss.py", ["current"], ["ohms"], "loss")],
    files={"ohms.py": 'print(json.dumps(dict(ohm=given["length"]["value"] * 0.5, mark=mark)))',
           "loss.py": 'print(json.dumps(dict(loss=used["ohms"]["ohm"] * given["current"]["value"] ** 2, mark=mark)))'},
    result=dict(loss=20.0), change=dict(current=amount(4000, "mA")), changed=80.0)


def contract(known, **changes):
    def kind(name, value):
        if isinstance(value, dict) and "unit" not in value:
            return [row for key, item in value.items() for row in kind(f"{name}.{key}", item)]
        return [dict(name=name, type="number", **({"unit": value["unit"]} if isinstance(value, dict) else {}))]

    *others, entry = (row["entry"] for row in known["steps"])
    spec = dict(
        operation=known["operation"], role=known["role"], entry=entry, dependencies=others, owner="author",
        term=known["operation"].replace("-", " "), source="Invented note", conditions={"object": "sample 1"},
        checks=list(known["result"]), cases=[dict(input=known["input"], expected=known["result"])],
        definition=dict(goal=known["goal"], effects=[], steps=copy.deepcopy(known["steps"]),
                        inputs=[row for name, value in known["input"].items() for row in kind(name, value)],
                        outputs=[dict(name=name, type="number") for name in known["result"]]))
    return spec | changes


class Partial(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        home = Path(workspace.name).resolve()
        self.project = home / "model"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "private"),
                                 XDG_CONFIG_HOME=str(home / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)

    def write(self, **files):
        for name, body in files.items():
            (self.project / (name + ".py")).write_text(SCRIPT.format(body=body))

    def ready(self, known=PLATE, **changes):
        self.write(**{name.removesuffix(".py"): body for name, body in known["files"].items()})
        return self.activate(contract(known, **changes))

    def activate(self, spec):
        revision = registry.stage(self.store, spec)["revision"]
        registry.activate(self.store, spec["operation"], revision, self.store.snapshot()["active"].get(spec["operation"]),
                          "reviewer")
        return revision

    def cli(self, *args, data=None, code=0, script="eng_sk"):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / (script + ".py")), *args],
                              capture_output=True, text=True, cwd=self.project, input=json.dumps(data))
        self.assertEqual(done.returncode, code, done.stderr[-800:] + done.stdout[:800])
        return json.loads(done.stderr if code == 2 else done.stdout)

    def execute(self, ident, known=PLATE, *, code=0, store=None, fields=(), **changes):
        """Run one request in a fresh process, or in this process with a store."""
        request = dict(request_id=ident, conditions={"object": "sample 1"}, input=dict(known["input"], **changes), **dict(fields))
        if store is None:
            return self.cli("execute", known["operation"], data=request, code=code)
        prepared = operations.prepare(store, known["operation"], request)
        return operations.run(store, ident) if prepared["status"] == "PENDING" else prepared

    def states(self, job):
        return [row["state"] for row in job["steps"]]

    def marks(self, job):
        return {row["id"]: row["result"]["mark"] for row in job["steps"] if "result" in row}

    def test_changed_input_reuses_the_other_steps_in_three_subjects(self):
        for known in (PLATE, IMPORT, CABLE):
            with self.subTest(known["operation"]):
                self.ready(known)
                first = self.execute("first-" + known["operation"], known)
                self.assertEqual(set(self.states(first)), {"verified"})
                second = self.execute("second-" + known["operation"], known, **known["change"])
                self.assertEqual(self.states(second), ["reused"] * (len(known["steps"]) - 1) + ["verified"])
                self.assertEqual(second["result"][next(iter(known["result"]))], known["changed"])
                *kept, last = known["steps"]
                for row in kept:
                    self.assertEqual(self.marks(first)[row["id"]], self.marks(second)[row["id"]])
                self.assertNotEqual(self.marks(first)[last["id"]], self.marks(second)[last["id"]])
                self.assertEqual({row["request_id"] for row in second["steps"][:-1]}, {first["request_id"]})
                self.assertEqual(second["steps"][-1]["request_id"], second["request_id"])

    def test_refused_step_with_its_condition_evidence_and_recovery(self):
        self.ready()
        failed = self.execute("r1", hole=amount(120, "mm"), code=1)
        self.assertEqual((failed["status"], self.states(failed)), ("FAILED", ["verified", "verified", "failed"]))
        found = failed["failed_step"]
        self.assertEqual((found["id"], found["cause"], found["condition"], found["completed"], found["not_started"]),
                         ("net", "refused", "the hole is larger than the plate", ["area", "load"], []))
        self.assertTrue(failed["gap"].startswith("step net: procedure failed: the hole"), failed["gap"])
        self.assertEqual(found["evidence"]["inputs"], dict(width=amount(100, "mm"), hole=amount(120, "mm")))
        load = failed["steps"][1]
        self.assertEqual(found["evidence"]["needs"], [dict(id="load", request_id="r1", result_digest=load["result_digest"])])
        self.assertIn("inputs width, hole", found["recovery"])
        self.assertIn("equal: area, load.", found["recovery"])
        self.assertEqual(self.cli("status", "r1", code=1)["failed_step"], found)
        repaired = self.execute("r2")
        self.assertEqual(self.states(repaired), ["reused", "reused", "verified"])
        self.assertEqual({key: self.marks(repaired)[key] for key in ("area", "load")}, self.marks(failed))
        self.assertNotIn("failed_step", repaired)

    def test_output_that_does_not_fit_and_a_correction_of_its_file(self):
        self.ready()
        bodies = {"no value": 'print(json.dumps(dict(load=None)))', "expected a finite number": 'print(json.dumps(dict(load="x")))',
                  "no JSON object": 'print("text")', "expected an object": 'print("[1]")'}
        good = PLATE["files"]["load.py"]
        for number, (words, body) in enumerate(bodies.items()):
            with self.subTest(words):
                # The case of the contract passes, and the input of the request gives the wrong output.
                self.write(load=f'if given["stress"]["value"] == 7:\n    {body}\nelse:\n    {good}')
                self.activate(contract(PLATE, source=f"Invented note {number}"))
                failed = self.execute(f"bad-{number}", store=self.store, stress=amount(7, "MPa"))
                found = failed["failed_step"]
                self.assertEqual((failed["status"], found["id"], found["cause"], found["not_started"]),
                                 ("FAILED", "load", "output", ["net"]))
                self.assertIn(words, found["condition"])
        self.assertEqual(failed["steps"][2]["state"], "not_started")
        self.write(load=good)
        self.activate(contract(PLATE, source="Invented correction"))
        repaired = self.execute("good", stress=amount(7, "MPa"))
        self.assertEqual(self.states(repaired), ["reused", "verified", "verified"])
        self.assertEqual(self.marks(repaired)["area"], self.marks(failed)["area"])

    def test_step_over_its_time_limit_resumes_with_the_stored_steps(self):
        # The entry sleeps while the current is 3 A, so the case of the contract passes the limit check.
        known = dict(CABLE, files=dict(CABLE["files"], **{
            "loss.py": 'import time\nif given["current"]["value"] == 3:\n    time.sleep(30)\n' + CABLE["files"]["loss.py"]}))
        self.ready(known, timeout_s=8)
        failed = self.execute("slow", known, current=amount(3, "A"), code=1)
        found = failed["failed_step"]
        self.assertEqual((found["id"], found["cause"], found["completed"]), ("loss", "not_run", ["ohms"]))
        self.assertIn("limit of 8 s", found["condition"])
        self.assertIn("eng_sk resume slow", found["recovery"])
        self.assertFalse(failed["stable_failure"])
        resumed = self.cli("resume", "slow", code=1)
        self.assertEqual(self.marks(resumed), self.marks(failed))
        self.assertEqual(self.states(resumed), ["verified", "failed"])

    def test_interrupted_process_and_cancellation_between_two_steps(self):
        self.ready()
        run_entry, calls = registry.run_entry, []

        def stop_at(action):
            def run(snapshot, entry, *args):
                calls.append(entry)
                if entry == "load.py":
                    action()
                return run_entry(snapshot, entry, *args)
            return run

        class Ended(BaseException):
            pass

        def end():
            raise Ended

        with patch.object(registry, "run_entry", stop_at(end)), self.assertRaises(Ended):
            self.execute("r1", store=self.store)
        shown = self.cli("status", "r1", code=1)
        self.assertEqual((shown["status"], self.states(shown)), ("CLAIMED", ["verified", "not_started", "not_started"]))
        self.assertEqual(self.cli("recover", "r1")["status"], "INTERRUPTED")
        resumed = self.cli("resume", "r1")
        self.assertEqual((resumed["status"], self.marks(resumed)["area"]), ("VERIFIED", self.marks(shown)["area"]))

        calls.clear()
        with patch.object(registry, "run_entry", stop_at(lambda: operations.job_action(self.store, "cancel", "r2"))):
            stopped = self.execute("r2", store=self.store, stress=amount(9, "MPa"))
        self.assertEqual((stopped["status"], calls), ("CANCELLED", ["load.py"]))
        self.assertNotIn("stable_failure", stopped)

    def test_each_fact_that_stops_a_reuse(self):
        self.ready()
        first = self.execute("r1", store=self.store)

        def area(ident, **options):
            return next(row for row in self.execute(ident, store=self.store, **options)["steps"] if row["id"] == "area")

        again = area("equal", stress=amount(201, "MPa"))
        self.assertEqual((again["state"], again["result"]), ("reused", first["steps"][0]["result"]))
        self.assertEqual(area("unit", width=amount(10, "cm"), stress=amount(202, "MPa"))["state"], "reused")
        self.assertEqual(area("input", width=amount(101, "mm"))["state"], "verified")

        def changed(ident, change):
            with self.store.transaction() as state:
                kept = copy.deepcopy(dict(state["jobs"]["r1"]))
                change(state, state["jobs"]["r1"])
            row = area(ident, stress=amount(203 + len(ident), "MPa"))
            with self.store.transaction() as state:
                state["jobs"][ident]["steps"] = []
                state["jobs"]["r1"] = kept
            return row["state"]

        self.assertEqual(changed("same", lambda state, job: None), "reused")
        self.assertEqual(changed("session", lambda state, job: job.update(session="another")), "verified")
        self.assertEqual(changed("actor-x", lambda state, job: job.update(actor="another")), "verified")
        self.assertEqual(changed("projects", lambda state, job: job.update(project="another")), "verified")
        self.assertEqual(changed("verdict-x", lambda state, job: job.update(engineering_verdict="FAIL")), "verified")
        self.assertEqual(changed("digest-dif", lambda state, job: job["steps"][0]["result"].update(area=1)), "verified")
        self.assertEqual(changed("state-other", lambda state, job: job["steps"][0].update(state="reused")), "verified")

    def test_recheck_and_two_different_results_of_one_key(self):
        self.ready()
        first = self.execute("r1", store=self.store)
        second = self.execute("r2", store=self.store,
                              fields=dict(recheck=dict(reason="a second reading", previous_request_id="r1")))
        self.assertEqual(self.states(second), ["verified"] * 3)
        self.assertFalse(set(self.marks(first).values()) & set(self.marks(second).values()))
        third = self.execute("r3", store=self.store, hole=amount(30, "mm"))
        self.assertEqual(self.states(third), ["verified"] * 3)

    def test_changed_files_and_quarantined_revision(self):
        self.ready(definition=contract(PLATE)["definition"])
        first = self.execute("r1", store=self.store)
        self.write(net=PLATE["files"]["net.py"] + "\n# correction")
        revision = self.activate(contract(PLATE))
        second = self.execute("r2", store=self.store)
        self.assertEqual(self.states(second), ["reused", "reused", "verified"])
        self.write(area=PLATE["files"]["area.py"] + "\n# correction")
        third_revision = self.activate(contract(PLATE))
        third = self.execute("r3", store=self.store)
        self.assertEqual(self.states(third), ["verified"] * 3)
        self.assertNotEqual(self.marks(first)["area"], self.marks(third)["area"])
        registry.activate(self.store, "plate-load", revision, third_revision, "reviewer", rollback=True)
        # The rollback puts the third revision in quarantine. Its step results stay in the journal without a reuse.
        self.assertEqual(self.states(self.execute("r4", store=self.store, hole=amount(33, "mm"))), ["reused", "reused", "verified"])
        self.write(net=PLATE["files"]["net.py"])
        self.activate(contract(PLATE))
        self.assertEqual(self.states(self.execute("r5", store=self.store, hole=amount(34, "mm"))), ["verified"] * 3)

    def test_disabled_harness_stops_a_reuse(self):
        self.ready()
        self.execute("r1", store=self.store)
        with patch.object(operations, "check", side_effect=ValueError("harness off")), self.assertRaisesRegex(ValueError, "harness"):
            self.execute("r2", store=self.store, hole=amount(30, "mm"))
        self.assertNotIn("r2", self.store.snapshot()["jobs"])

    def test_step_reads_only_what_it_declares(self):
        spec = contract(PLATE)
        spec["definition"]["steps"][2]["inputs"] = ["hole"]
        self.write(**{name.removesuffix(".py"): body for name, body in PLATE["files"].items()})
        with self.assertRaisesRegex(ValueError, "(?s)step net: .*KeyError: 'width'"):
            registry.stage(self.store, spec)
        self.write(net="import area\n" + PLATE["files"]["net.py"])
        with self.assertRaisesRegex(ValueError, "No module named 'area'"):
            registry.stage(self.store, contract(PLATE))
        self.assertEqual(self.store.snapshot()["stages"], {})

    def test_refused_forms_of_a_step(self):
        self.write(**{name.removesuffix(".py"): body for name, body in PLATE["files"].items()})

        def spec(change):
            found = contract(PLATE)
            change(found, found["definition"], found["definition"]["steps"])
            return found

        for words, change in (
            ("definition.steps[1].entry: missing field", lambda spec, stated, steps: steps[1].pop("entry")),
            ("definition.steps[0].needs: this field needs the field entry",
             lambda spec, stated, steps: [row.pop("entry") for row in steps] and [row.pop("inputs") for row in steps]),
            ("definition.steps[0].entry: expected the entry", lambda spec, stated, steps: steps[0].update(entry="other.py")),
            ("definition.steps[2].entry: the last step", lambda spec, stated, steps: steps[2].update(entry="area.py")),
            ("definition.steps[0].inputs[0]: depth is no name", lambda spec, stated, steps: steps[0].update(inputs=["depth"])),
            ("definition.steps[0].needs[0]: load is no earlier step", lambda spec, stated, steps: steps[0].update(needs=["load"])),
            ("definition.steps[0].needs[0]: area is no earlier step", lambda spec, stated, steps: steps[0].update(needs=["area"])),
            ("definition.steps[0].inputs: repeated value", lambda spec, stated, steps: steps[0].update(inputs=["width"] * 2)),
            ("definition.steps[0].outputs[0].type", lambda spec, stated, steps: steps[0]["outputs"][0].update(type="other")),
            ("definition.inputs[4].name: the name steps",
             lambda spec, stated, steps: stated["inputs"].append(dict(name="steps.a", type="number", required=False))),
            ("definition.steps[0]: unknown field", lambda spec, stated, steps: steps[0].update(other=1)),
        ):
            with self.subTest(words), self.assertRaises(ValueError) as caught:
                registry.stage(self.store, spec(change))
            self.assertIn(words, str(caught.exception))
        with self.assertRaisesRegex(ValueError, "CAD reader accepts no step"):
            registry.definition(dict(contract(PLATE), cad_reader={}))
        reply = self.cli("stage", data=spec(lambda spec, stated, steps: steps[0].update(needs=["load"])), code=2)
        self.assertIn("needs[0]", reply["reason"])
        self.assertEqual(self.store.snapshot()["stages"], {})
        with checks.collected_warnings() as warnings:
            self.activate(spec(lambda spec, stated, steps: stated["inputs"].append(
                dict(name="safety", type="number", required=False))))
        self.assertIn("definition.inputs[4].name: no step reads this input", warnings[0])
        # A request that gives this value gets its name in a warning.
        unread = "input safety: no step reads this value, so the result does not use it"
        for ident, given in (("n1", {}), ("n2", dict(safety=2))):
            with self.subTest(ident), checks.collected_warnings() as warnings:
                self.assertEqual(self.execute(ident, store=self.store, **given)["status"], "VERIFIED")
                self.assertEqual(any(unread in text for text in warnings), bool(given))

    def test_wrong_output_is_no_refusal_of_a_counterexample(self):
        self.write(**{name.removesuffix(".py"): body for name, body in PLATE["files"].items()})
        bad = dict(input=dict(PLATE["input"], hole=amount(120, "mm")), reason="the hole is larger")
        spec = contract(PLATE)
        spec["definition"]["counterexamples"] = [bad]
        self.assertEqual(registry.stage(self.store, spec)["counterexamples"][0]["outcome"], "refused")
        self.write(net='print(json.dumps(dict(net=None if given["hole"]["value"] > 100 else 160000.0)))')
        with self.assertRaisesRegex(ValueError, "without a valid result"):
            registry.stage(self.store, spec)

    def test_contract_without_bound_steps_stays_equal(self):
        spec = contract(CABLE)
        for row in spec["definition"]["steps"]:
            for name in ("entry", "inputs", "needs", "outputs"):
                del row[name]
        spec["dependencies"] = []
        self.write(loss='print(json.dumps(dict(loss=0.5 * given["length"]["value"] * given["current"]["value"] ** 2)))')
        self.activate(spec)
        job = self.execute("r1", CABLE)
        self.assertEqual(job["result"], dict(loss=20.0))
        self.assertFalse({"steps", "failed_step"} & job.keys())
        self.assertNotIn("steps", self.cli("inspect", "r1", script="eng_sk_procedure"))
        found = self.cli("find", "resistance of the conductor", script="eng_sk_procedure")["partial"]
        self.assertEqual([(row["step"], row["bound"], row["results"]) for row in found], [("ohms", False, [])])

    def test_inspect_before_and_after_a_run(self):
        self.ready()
        self.execute("r1", store=self.store)
        for ident, change, states in (("p1", dict(hole=amount(30, "mm")), ["reusable", "reusable", "to_run"]),
                                      ("p2", dict(width=amount(90, "mm")), ["to_run"] * 3),
                                      ("p3", dict(hole=amount(3, "s")), ["reusable", "reusable", "to_run"])):
            with self.subTest(ident):
                operations.prepare(self.store, "plate-load", dict(request_id=ident, conditions={"object": "sample 1"},
                                                                  input=dict(PLATE["input"], **change)))
                before = self.store.snapshot()
                shown = self.cli("inspect", ident, script="eng_sk_procedure")
                self.assertEqual(self.states(shown), states)
                self.assertEqual(self.store.snapshot(), before)
        self.execute("p1", hole=amount(30, "mm"))
        self.assertEqual(self.states(self.cli("inspect", "p1", script="eng_sk_procedure")), ["reused", "reused", "verified"])
        self.assertNotIn("result", operations.compact_job(self.store.snapshot()["jobs"]["p1"])["steps"][0])

    def test_changed_authority_keeps_only_steps_checked_before_the_change(self):
        self.ready()
        run_entry, reader = registry.run_entry, self.project / ".engineering-skills" / "component-policy.json"
        reader.parent.mkdir()

        def harness(value):
            with self.store.transaction() as state:
                policy.change(self.store, state, "harness", value)

        def component(value):
            reader.write_text(json.dumps(dict(components=dict(skills={"engineering-router": value}))))

        def revision(value):
            with self.store.transaction() as state:
                state["active"]["plate-load"] = {True: self.active, False: "another"}[value]

        self.active = self.store.snapshot()["active"]["plate-load"]
        for number, (words, change) in enumerate({
                "harness off": lambda value: harness("on" if value else "off"), "required skill is disabled": component,
                "active method revision changed": revision}.items()):
            for index, entry in enumerate(("area.py", "load.py", "net.py")):
                states = ["verified"] * (index + 1) + ["not_started"] * (2 - index)
                with self.subTest(words, entry=entry):
                    calls, ident = [], f"r{number}-{entry}"
                    given = dict(width=amount(200 + 10 * number + index, "mm"))

                    def run(snapshot, name, *args):
                        calls.append(name)
                        output = run_entry(snapshot, name, *args)
                        if name == entry:
                            change(False)
                        return output

                    with patch.object(registry, "run_entry", run):
                        stopped = self.execute(ident, store=self.store, **given)
                    change(True)
                    self.assertEqual((stopped["status"], calls[-1], self.states(stopped)), ("QUARANTINED", entry, states))
                    self.assertIn(words, stopped["gap"])
                    self.assertNotIn("result", stopped)
                    with self.assertRaisesRegex(ValueError, "QUARANTINED"):
                        operations.run(self.store, ident, resume=True)
                    if entry == "net.py":
                        # Cancellation must neither erase prior checks nor release the last result.
                        self.assertEqual(operations.job_action(self.store, "cancel", ident)["status"], "CANCELLED")
                    kept = ["area", "load"][:index]
                    found = procedure.find(self.store, "gross section area", limit=None)["partial"]
                    self.assertCountEqual([row["step"] for row in found for item in row["results"]
                                           if item["request_id"] == ident], kept)
                    with patch.object(registry, "run_entry", wraps=run_entry) as worker:
                        again = self.execute(ident + "-new", store=self.store, **given)
                    self.assertEqual(again["status"], "VERIFIED")
                    self.assertEqual(self.states(again), ["reused"] * index + ["verified"] * (3 - index))
                    self.assertEqual([call.args[1] for call in worker.call_args_list],
                                     [step["entry"] for step in PLATE["steps"][index:]])
                    self.assertEqual({name for name, mark in self.marks(again).items()
                                      if self.marks(stopped).get(name) == mark}, set(kept))
                    self.assertEqual([row["request_id"] for row in again["steps"][:index]], [ident] * index)

    def stop_after_worker(self, known, ident, entry):
        original = registry.run_entry

        def run(snapshot, name, *args):
            result = original(snapshot, name, *args)
            if name == entry:
                with self.store.transaction() as state:
                    policy.change(self.store, state, "harness", "off")
            return result

        with patch.object(registry, "run_entry", run):
            stopped = self.execute(ident, known, store=self.store)
        self.assertEqual(stopped["status"], "QUARANTINED")
        with self.store.transaction() as state:
            policy.change(self.store, state, "harness", "on")
        return stopped

    def test_new_request_checks_each_input_after_quarantine_in_three_subjects(self):
        for known, changes in ((PLATE, dict(width=amount(105, "mm"))),
                               (IMPORT, dict(table=dict(rows=7000))),
                               (CABLE, dict(length=amount(11, "m")))):
            with self.subTest(known["operation"]):
                self.ready(known)
                ident = known["operation"]
                *prior, last = known["steps"]
                stopped = self.stop_after_worker(known, ident, last["entry"])
                self.assertEqual(set(stopped["step_authorizations"]), {step["id"] for step in prior})
                changed = self.execute(ident + "-inputs", known, store=self.store, **changes)
                self.assertEqual(self.states(changed), ["verified"] * len(known["steps"]))
                request = dict(request_id=ident + "-retry", conditions={"object": "sample 1"},
                               input=dict(known["input"], **known["change"]))
                operations.prepare(self.store, ident, request)
                preview = procedure.inspect(self.store, request["request_id"])
                self.assertEqual(self.states(preview), ["reusable"] * len(prior) + ["to_run"])
                retry = operations.run(self.store, request["request_id"])
                self.assertEqual(self.states(retry), ["reused"] * len(prior) + ["verified"])
                self.assertEqual(retry["result"][next(iter(known["result"]))], known["changed"])
                self.assertEqual([row["request_id"] for row in retry["steps"][:-1]], [ident] * len(prior))

    def test_missing_or_changed_step_evidence_never_releases_an_unchecked_result(self):
        self.ready()
        self.stop_after_worker(PLATE, "stopped", "net.py")
        original = self.store.snapshot()
        for case, change, expected in (
                ("intact", lambda job: None, ["area", "load"]),
                ("legacy", lambda job: job.pop("step_authorizations"), []),
                ("missing first", lambda job: job["step_authorizations"].pop("area"), []),
                ("missing second", lambda job: job["step_authorizations"].pop("load"), ["area"]),
                ("wrong step", lambda job: job["step_authorizations"].update(net=job["step_authorizations"]["area"]),
                 ["area", "load"]),
                ("other claim", lambda job: job.update(claim="other"), []),
                ("other policy", lambda job: job.update(policy_revision="other"), []),
                ("changed input", lambda job: job["request"]["input"].update(width=amount(1, "mm")), []),
                ("changed result", lambda job: job["steps"][0]["result"].update(area=1), []),
                ("changed key", lambda job: job["steps"][1].update(key="other"), ["area"]),
                ("rejected", lambda job: job.update(engineering_verdict="FAIL"), [])):
            with self.subTest(case):
                state = copy.deepcopy(original)
                job = state["jobs"]["stopped"]
                change(job)
                stored = operations.stored_steps(operations.step_jobs(self.store, state))
                self.assertEqual([row["id"] for row in job["steps"] if stored(row["key"])], expected)
        with self.store.transaction() as state:
            state["jobs"]["stopped"].pop("step_authorizations")
        self.assertEqual(self.states(self.execute("retry", store=self.store)), ["verified"] * 3)

    def test_a_missing_check_does_not_remove_an_independent_step(self):
        known = copy.deepcopy(PLATE)
        known["steps"][1].update(needs=[], inputs=["width", "stress", "thickness"])
        known["files"]["load.py"] = PLATE["files"]["load.py"].replace(
            'used["area"]["area"]', 'given["width"]["value"] * given["thickness"]["value"]')
        self.ready(known)
        self.stop_after_worker(known, "stopped", "net.py")
        with self.store.transaction() as state:
            state["jobs"]["stopped"]["step_authorizations"].pop("area")
        retry = self.execute("retry", known, store=self.store)
        self.assertEqual(self.states(retry), ["verified", "reused", "verified"])
        self.assertEqual(retry["steps"][1]["request_id"], "stopped")

    def test_permission_change_on_resume_preserves_the_previous_checked_step(self):
        self.ready()
        original = registry.run_entry

        class Ended(BaseException):
            pass

        def interrupt(snapshot, name, *args):
            if name == "load.py":
                raise Ended
            return original(snapshot, name, *args)

        def stop(snapshot, name, *args):
            result = original(snapshot, name, *args)
            with self.store.transaction() as state:
                policy.change(self.store, state, "harness", "off")
            return result

        with patch.object(registry, "run_entry", interrupt), self.assertRaises(Ended):
            self.execute("first", store=self.store)
        recovered = operations.job_action(self.store, "recover", "first")
        with patch.object(registry, "run_entry", stop):
            stopped = operations.run(self.store, "first", resume=True)
        self.assertEqual(stopped["status"], "QUARANTINED")
        self.assertEqual(set(stopped["step_authorizations"]), {"area"})
        with self.store.transaction() as state:
            policy.change(self.store, state, "harness", "on")
        retry = self.execute("second", store=self.store)
        self.assertEqual(self.states(retry), ["reused", "verified", "verified"])
        self.assertEqual(self.marks(retry)["area"], self.marks(recovered)["area"])

    def test_goal_that_stops_a_request_between_two_steps(self):
        self.ready()
        guard = operations.require_goal_request_guard
        run_entry, ended = registry.run_entry, []

        def blocked(*args, **options):
            if ended:
                raise ValueError("goal execution blocked: g1")
            return guard(*args, **options)

        def run(snapshot, entry, *args):
            output = run_entry(snapshot, entry, *args)
            ended.append(entry)
            return output

        with patch.object(operations, "require_goal_request_guard", blocked), patch.object(registry, "run_entry", run):
            stopped = self.execute("r1", store=self.store)
        self.assertEqual((stopped["status"], ended), ("INTERRUPTED", ["area.py"]))
        self.assertIn("goal execution blocked", stopped["gap"])
        resumed = self.cli("resume", "r1")
        self.assertEqual((resumed["status"], self.marks(resumed)["area"]), ("VERIFIED", self.marks(stopped)["area"]))

    def test_failed_journal_write_keeps_the_steps_for_a_resume(self):
        self.ready()
        first = self.execute("r1", store=self.store)
        with self.store.transaction() as state:
            state["jobs"]["r1"].update(status="QUARANTINED", quarantine_cause="journal_write")
        second = self.execute("r2", store=self.store, hole=amount(30, "mm"))
        self.assertEqual(self.marks(second)["load"], self.marks(first)["load"])

    def test_request_value_that_no_step_reads(self):
        self.ready()
        self.execute("r1", store=self.store)
        for ident, extra, path in (("e1", dict(safety=2), "safety"), ("e2", dict(steps=dict(load=dict(load=1))), "steps"),
                                   ("e3", {"width.value": 3}, "width.value")):
            with self.subTest(path):
                refused = self.execute(ident, code=1, **extra)
                self.assertEqual(refused["status"], "BLOCKED")
                self.assertIn(f"input {path}: no step reads this value", refused["gap"])
                self.assertNotIn("result", refused)
        self.ready(IMPORT)
        refused = self.execute("e4", IMPORT, store=self.store, table=dict(rows=5000, header=2))
        self.assertIn("input table.header: no step reads this value", refused["gap"])
        # A quantity keeps its own fields, and the launcher reads a required value and the versions itself.
        self.ready(CABLE, require_input=dict(sample="s1"), cases=[dict(input=dict(CABLE["input"], sample="s1"), expected=CABLE["result"])])
        given = dict(sample="s1", input_versions=dict(drawing="B"), length=dict(amount(10, "m"), source="tape"))
        self.assertEqual(self.execute("e5", CABLE, store=self.store, **given)["status"], "VERIFIED")
        spec = contract(PLATE, cases=[dict(input=dict(PLATE["input"], safety=2), expected=PLATE["result"])])
        self.assertIn("cases[0]: input safety: no step reads this value", self.cli("stage", data=spec, code=2)["reason"])

    def test_inspect_of_a_request_that_the_launcher_refuses(self):
        self.ready()
        self.execute("r1", store=self.store)
        request = dict(request_id="p1", conditions={"object": "sample 1"}, input=dict(PLATE["input"], hole=amount(30, "mm")))
        operations.prepare(self.store, "plate-load", request)
        rules = self.project / ".engineering-skills" / "component-policy.json"
        rules.parent.mkdir()
        rules.write_text(json.dumps(dict(components=dict(skills={"engineering-router": False}))))
        shown = procedure.inspect(self.store, "p1")["steps"]
        self.assertEqual([(row["state"], "result" in row) for row in shown], [("withheld", False)] * 3)
        self.assertIn("required skill is disabled: engineering-router", shown[0]["reason"])
        rules.unlink()
        self.assertEqual(self.states(procedure.inspect(self.store, "p1")), ["reusable", "reusable", "to_run"])
        self.write(net=PLATE["files"]["net.py"] + "\n# correction")
        self.activate(contract(PLATE))
        shown = procedure.inspect(self.store, "p1")["steps"]
        self.assertEqual({(row["state"], row["reason"]) for row in shown}, {("withheld", "active method revision changed")})

    def test_recovery_command_of_an_unusual_request_id(self):
        step = PLATE["steps"][0]
        for ident in ("rig 7; echo x", "r1", "it's"):
            with self.subTest(ident):
                found = registry.failed_step(step, TimeoutError("limit"), {}, [dict(id="area")], 0, ident)
                command = found["recovery"].removeprefix("Run: ")
                self.assertEqual(shlex.split(command), ["eng_sk", "resume", ident])

    def test_pages_of_the_stored_step_results(self):
        self.ready()
        for number in range(3):
            self.execute(f"r{number}", store=self.store, width=amount(100 + number, "mm"))
        find = lambda *args: self.cli("find", *args, script="eng_sk_procedure")
        # The words agree with two steps: `area` with three results and `load` with three results.
        complete = find("gross section area", "--limit", "all")
        rows = [(row["step"], item["request_id"]) for row in complete["partial"] for item in row["results"]]
        self.assertEqual((rows[:3], complete["partial_next"]), ([("area", "r2"), ("area", "r1"), ("area", "r0")], None))
        self.assertEqual(complete["partial_total"], dict(steps=len(complete["partial"]), results=len(rows)))
        for limit in (1, 2, 4, len(rows)):
            with self.subTest(limit):
                page, found = find("gross section area", "--limit", str(limit)), []
                while True:
                    items = [(row["step"], item["request_id"]) for row in page["partial"] for item in row["results"]]
                    self.assertLessEqual(len(items), limit)
                    self.assertEqual({row["results_total"] for row in page["partial"]}, {3})
                    self.assertEqual(page["partial_total"], complete["partial_total"])
                    found += items
                    if page["partial_next"] is None:
                        break
                    page = find(*shlex.split(page["partial_next"])[2:])
                self.assertEqual(found, rows)
        following = shlex.split(find("gross section area", "--limit", "1")["partial_next"])[2:]
        self.execute("r3", store=self.store, width=amount(110, "mm"))
        self.assertIn("stored results changed", self.cli("find", *following, script="eng_sk_procedure", code=2)["reason"])

    def test_find_a_step_and_its_stored_results(self):
        self.ready()
        first = self.execute("r1", store=self.store)
        second = self.execute("r2", store=self.store, width=amount(90, "mm"))
        reply = self.cli("find", "-", data=dict(goal="gross section area", conditions={"object": "sample 1"}, input={}),
                         script="eng_sk_procedure")
        row = next(row for row in reply["partial"] if row["step"] == "area")
        self.assertEqual((row["procedure"]["id"], row["bound"], row["problem"]), ("plate-load", True, None))
        self.assertEqual([item["request_id"] for item in row["results"]], ["r2", "r1"])
        self.assertEqual(row["results"][0]["inputs"], dict(width=amount(90, "mm"), thickness=amount(10, "mm")))
        self.assertEqual(row["results"][1]["result"], first["steps"][0]["result"])
        self.assertEqual(row["results"][0]["result_digest"], digest(second["steps"][0]["result"]))
        paged = self.cli("find", "-", "--limit", "1", data=dict(goal="gross section area", conditions={"object": "sample 1"},
                                                                input={}), script="eng_sk_procedure")
        self.assertEqual((paged["complete"], len(paged["partial"])), (False, 1))
        self.assertEqual(self.cli("find", "granite violin", script="eng_sk_procedure")["partial"], [])
        with patch.object(procedure, "resolve", return_value=dict(procedure.resolve(self.store, self.store.snapshot()), locations=[])):
            refused = next(row for row in procedure.find(self.store, "gross section area")["partial"] if row["step"] == "area")
        self.assertEqual(refused["results"], [])
        self.assertIn("local operation disallowed", refused["problem"])

    def test_usable_part_of_an_incomplete_plan(self):
        common = dict(protocol="p", approval_rule="a", failure_action="f", stop_condition="s", scope="s", source_refs=["e"])
        case = dict(version=1, project="p", request_id="q", revision="A", purpose="repair", decision="d", intended_result="report",
                    stop_condition="s", evidence=[dict(id="e", revision=1, applicable=True), dict(id="old", revision=1, applicable=False)])
        measure = dict(common, id="measure", method="gauge", output="readings")
        assess = dict(common, id="assess", method="rule", output="verdict", prerequisites=["measure"])
        write = dict(common, id="write", method="form", output="report", prerequisites=["assess"])

        def partial(*procedures, **changes):
            return planning.plan(dict(case, procedures=list(procedures), **changes)).get("partial", "ABSENT")

        row = dict(id="write", outcome="report", usable=["measure"], waiting=["write"])
        self.assertEqual(self.cli("plan", data=dict(case, procedures=[measure, dict(write, prerequisites=["measure", "assess"])]))["partial"],
                         [dict(row, open=[dict(id="assess", reason="missing stage assess")])])
        self.assertEqual(partial(measure, dict(assess, source_refs=["old"]), write),
                         [dict(row, open=[dict(id="assess", reason="missing or inapplicable evidence: old")])])
        self.assertEqual(partial(measure, dict(assess, purpose="audit", applicable=False), write)[0]["open"],
                         [dict(id="assess", reason="Procedure purpose differs: audit. procedure assess is inapplicable")])
        self.assertEqual(partial(measure, {key: value for key, value in assess.items() if key != "protocol"}, write)[0]["open"],
                         [dict(id="assess", reason="missing field protocol")])
        self.assertEqual(partial(measure, assess, dict(write, scope="other")), "ABSENT")
        self.assertEqual(partial(measure, assess, write), "ABSENT")
        self.assertEqual(partial(write), "ABSENT")
        self.assertEqual(partial(dict(measure, prerequisites=["write"]), assess, write), "ABSENT")
        self.assertEqual(partial(measure), "ABSENT")
        stage = lambda row: {key: value for key, value in row.items() if key not in ("scope", "source_refs")}
        route = dict(id="own", kind="procedure", scope="s", outcome="report", rationale="r", first_useful_output="readings",
                     stop_condition="s", targets=["write"], stages=[stage(measure), dict(stage(write), prerequisites=["measure", "assess"])])
        self.assertEqual(partial(routes=[route]), [dict(row, id="own", open=[dict(id="assess", reason="missing stage assess")])])
        self.assertEqual(partial(routes=[dict(route, source_refs=["old"])]), "ABSENT")


if __name__ == "__main__":
    unittest.main()

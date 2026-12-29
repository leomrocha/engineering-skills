"""Typed definitions, the procedure catalogue and interface revisions through the operator commands."""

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
from harness import capabilities, checks, operations, procedure, registry  # noqa: E402
from harness.state import Store, digest, encode  # noqa: E402

# Three invented procedures: a mechanical gap, a software import and an electrical measurement.
SHIM = """import json, sys
gap = json.load(open(sys.argv[1]))["gap"]
gap = gap["value"] if isinstance(gap, dict) else gap
if gap < 0:
    raise SystemExit("a gap is not negative")
print(json.dumps({"shim": gap / 2 if gap else None}))
"""
ROWS = """import json, sys
data = json.load(open(sys.argv[1]))
rows = [r for r in data["table"]["rows"] if data.get("keep_empty") or r]
print(json.dumps({"count": len(rows), "header": data["table"]["header"], "rows": rows}))
"""
DROP = """import json, sys
data = json.load(open(sys.argv[1]))
print(json.dumps({"drop": {"value": data["wire"]["current"]["value"] * data["wire"]["resistance"],
                           "unit": data.get("reply", "mV")}}))
"""


def amount(value, unit):
    return dict(value=value, unit=unit)


def contract(name, **changes):
    known = {
        "shim": dict(
            role="mechanical-engineer", conditions={"joint": "flange"}, checks=["shim"],
            cases=[dict(input=dict(gap=amount(4, "mm")), expected=dict(shim=2.0))],
            definition=dict(
                goal="Give the shim thickness for a gap", inputs=[dict(name="gap", type="number", unit="mm")],
                outputs=[dict(name="shim", type="number", unit="mm")], effects=[],
                interface=dict(revision=1, supports=[1]))),
        "rows": dict(
            role="software-engineer", conditions={"format": "table"}, checks=["count"],
            cases=[dict(input=dict(table=dict(header="id", rows=["a", ""])), expected=dict(count=1))],
            definition=dict(
                goal="Count the rows of a table",
                inputs=[dict(name="table", type="object"), dict(name="table.header", type="text"),
                        dict(name="table.rows", type="list"), dict(name="keep_empty", type="boolean", required=False)],
                outputs=[dict(name="count", type="number"), dict(name="rows", type="list")])),
        "drop": dict(
            role="electrical-engineer", conditions={}, checks=["drop"],
            cases=[dict(input=dict(wire=dict(current=amount(2, "mA"), resistance=3)),
                        expected={"drop.value": 6})],
            definition=dict(
                goal="Give the voltage drop of a wire",
                inputs=[dict(name="wire.current", type="number", unit="mA"),
                        dict(name="wire.resistance", type="number")],
                outputs=[dict(name="drop", type="number", unit="mV")])),
    }[name]
    return dict(known, operation=name, entry=name + ".py", dependencies=[], term=name,
                source=f"Invented note for {name}", owner="author") | changes


class Catalogue(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        home = Path(workspace.name).resolve()
        self.project = home / "model"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "private"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)
        for name, source in dict(shim=SHIM, rows=ROWS, drop=DROP).items():
            (self.project / (name + ".py")).write_text(source)
        self.requests = 0

    def cli(self, *args, data=None, code=0, script="eng_sk"):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / (script + ".py")), *args],
                              capture_output=True, text=True, cwd=self.project, input=json.dumps(data))
        self.assertEqual(done.returncode, code, done.stderr[-800:] + done.stdout[:500])
        return json.loads(done.stderr if code == 2 else done.stdout)

    def catalogue(self, *args, **options):
        return self.cli("catalogue", *args, script="eng_sk_procedure", **options)

    def show(self, *args, **options):
        return self.cli("show", *args, script="eng_sk_procedure", **options)

    def stage(self, spec):
        return registry.stage(self.store, spec)

    def activate(self, operation, revision, previous=None, **options):
        return registry.activate(self.store, operation, revision, previous, "reviewer", **options)

    def ready(self, operation, **changes):
        spec = contract(operation, **changes)
        revision = self.stage(spec)["revision"]
        self.activate(operation, revision, self.store.snapshot()["active"].get(operation))
        return revision

    def execute(self, operation, data, code=0):
        self.requests += 1
        request = dict(request_id=f"r{self.requests}", input=data, conditions=contract(operation)["conditions"])
        return self.cli("execute", operation, data=request, code=code)

    def test_a_complete_definition_comes_back(self):
        stated = dict(
            contract("shim")["definition"], subject="flange joint", method="half of the gap",
            prerequisites=["clean faces"], selection=["use for two equal shims"],
            steps=[dict(id="measure", action="Measure the gap"), dict(id="divide", action="Divide by two")],
            references=[dict(id="NOTE-4", revision=2, locator="page 3")],
            counterexamples=[
                dict(input=dict(gap=amount(-1, "mm")), reason="a gap is not negative"),
                dict(input=dict(gap=amount(1, "s")), reason="a time is no gap"),
                dict(input=dict(gap=amount(0, "mm")), reason="no gap needs no shim", expected=dict(shim=None))])
        spec = contract("shim", definition=stated, limits="gaps below 10 mm")
        receipt = self.cli("stage", data=spec)
        self.assertEqual(receipt["absent"], [])
        self.assertEqual([row["outcome"] for row in receipt["counterexamples"]], ["refused", "refused", "as expected"])
        self.assertIn("a gap is not negative", receipt["counterexamples"][0]["message"])
        self.assertIn("no conversion from s to mm", receipt["counterexamples"][1]["message"])
        self.assertEqual(receipt["counterexamples"][0]["input_digest"], digest(dict(gap=amount(-1, "mm"))))
        shown = self.show("shim")
        for name in registry.DEFINITION:
            self.assertEqual(shown[name], stated[name], name)
            self.assertEqual(shown["stated_in"][name], "definition")
        self.assertEqual((shown["owner"], shown["conditions"], shown["checks"], shown["limits"]),
                         ("author", {"joint": "flange"}, ["shim"], "gaps below 10 mm"))
        self.assertEqual(shown["binding"]["files"], {"shim.py": digest(SHIM.encode())})
        self.assertEqual((shown["revision"], shown["digest"]), (receipt["revision"],) * 2)
        self.assertEqual({key: shown["availability"][key] for key in ("stored", "active", "executable", "applicable")},
                         dict(stored=True, active=False, executable=True, applicable="not assessed"))
        self.assertIn("inactive", shown["availability"]["reason"])
        other = self.stage(dict(spec, definition=dict(stated, goal="Another goal")))
        self.assertNotEqual(other["revision"], receipt["revision"])

    def test_an_invalid_definition_stores_nothing_and_names_the_field(self):
        row = dict(name="gap", type="number")
        example = dict(input={}, reason="r")
        cases = (
            (5, "definition: "), (dict(colour="red"), "colour"), (dict(goal=5), "goal"), (dict(goal=" "), "goal"),
            (dict(subject="two\ud800words"), "subject"), (dict(method=None), "method"), (dict(effects="none"), "effects"),
            (dict(prerequisites=[""]), "prerequisites[0]"), (dict(selection=[1]), "selection[0]"),
            (dict(steps=[dict(id="a", action="x"), dict(id="a", action="y")]), "steps[1].id"),
            (dict(steps=[dict(id="a")]), "steps[0].action"),
            (dict(inputs=[dict(row, type="nonsense")]), "inputs[0].type"),
            (dict(inputs=[row, row]), "inputs[1].name: repeated value gap"), (dict(inputs=[dict(row, name="a..b")]), "inputs[0].name"),
            (dict(inputs=[dict(row, type="text", unit="mm")]), "inputs[0].unit"),
            (dict(inputs=[dict(row, required="yes")]), "inputs[0].required"),
            (dict(outputs=[dict(row, required=True)]), "outputs[0]"), (dict(outputs={}), "outputs"),
            (dict(references=[dict(revision=1)]), "references[0].id"),
            (dict(references=[dict(id="N", revision=True)]), "references[0].revision"),
            (dict(counterexamples=[dict(example, input=[])]), "counterexamples[0].input"),
            (dict(counterexamples=[dict(input={})]), "counterexamples[0].reason"),
            (dict(counterexamples=[dict(example, expected={})]), "counterexamples[0].expected"),
            (dict(interface="old"), "interface"), (dict(interface=dict(revision=0)), "interface.revision"),
            (dict(interface=dict(revision=2, supports=[1])), "interface.supports"),
            (dict(interface=dict(supports=[1])), "interface.revision"),
        )
        for stated, named in cases:
            with self.subTest(named=named, stated=stated):
                with self.assertRaises(ValueError) as caught:
                    self.stage(contract("shim", definition=stated))
                self.assertIn(named, str(caught.exception))
                # The launcher keeps the same text.
                self.assertEqual(operations.safe_failure(caught.exception)["reason"], str(caught.exception))
        self.assertEqual(self.store.snapshot()["stages"], {})
        reply = self.cli("stage", data=contract("shim", definition=dict(inputs=[dict(row, type="nonsense")])), code=2)
        self.assertIn("definition.inputs[0].type", reply["reason"])

    def test_text_of_each_script_and_no_control_character(self):
        for text in ("Donner l\u2019\u00e9paisseur\u202f: 10\u00a0mm", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",
                     "\u0915\u094d\u200d\u0937", "\u7de0\u4ed8\u3000\u30c8\u30eb\u30af"):
            with self.subTest(text=text):
                registry.line(text, "x")
        for text in ("a\nb", "a\rb", "a\tb", "a\x00b", "a\x85b", "a\u2028b", "a\u2029b"):
            with self.subTest(text=text), checks.collected_warnings() as warnings:
                registry.line(text, "x")
                self.assertIn("x: expected text on one line without control characters", warnings[0])
        for text in ("a\ud800b", "", " ", "\u00a0", "\u200d"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "^x: expected text"):
                registry.line(text, "x")
        goal = "Donner l\u2019\u00e9paisseur\u202f: 10\u00a0mm"
        self.cli("stage", data=contract("shim", definition=dict(goal=goal)))
        self.assertEqual(self.show("shim")["goal"], goal)

    def test_a_long_or_broken_unit_stays_short_and_on_one_line(self):
        self.ready("shim")
        gap = self.execute("shim", dict(gap=amount(5, "K" * 3000)), code=1)["gap"]
        self.assertIn("K" * 60 + "... (3000 characters) to mm", gap)
        self.assertLess(len(gap), 200)
        self.assertIn("no conversion from two\\nlines to mm",
                      self.execute("shim", dict(gap=amount(5, "two\nlines")), code=1)["gap"])
        self.assertEqual(registry.quoted("K" * 60), "K" * 60)
        self.assertEqual(registry.quoted(["\u00b5m"]), '["\u00b5m"]')
        with self.assertRaisesRegex(registry.Mismatch, r"unit a\\nb and"):
            registry.check_output(dict(checks=[], definition=dict(outputs=[dict(name="a", type="number", unit="mm")])),
                                  dict(a=amount(1, "a\nb")))

    def test_a_counterexample_needs_a_refusal_of_the_procedure(self):
        stated = contract("shim")["definition"]
        row = dict(input=dict(gap=amount(-1, "mm")), reason="below zero")
        good = SHIM.replace('raise SystemExit("a gap is not negative")', "%s")
        for body in ("print('oops'); sys.exit(0)", "sys.exit(0)", "print([1]); sys.exit(0)"):
            for expected in ({}, dict(expected=dict(shim=0))):
                with self.subTest(body=body, expected=expected):
                    (self.project / "shim.py").write_text(good % body)
                    with self.assertRaisesRegex(ValueError, "without a valid result: below zero"):
                        self.stage(contract("shim", definition=dict(stated, counterexamples=[dict(row, **expected)])))
        (self.project / "shim.py").write_text(SHIM)
        wrong = dict(row, input=dict(gap=amount(1, "Mm2")))
        with self.assertRaisesRegex(ValueError, "unknown unit: below zero"):
            self.stage(contract("shim", definition=dict(stated, counterexamples=[wrong])))
        self.assertEqual(self.store.snapshot()["stages"], {})
        self.stage(contract("shim", definition=dict(stated, counterexamples=[row])))

    def test_a_counterexample_that_fails_stores_nothing(self):
        stated = contract("shim")["definition"]
        for row, message in (
            (dict(input=dict(gap=amount(8, "mm")), reason="too wide"), "accepts an input.*too wide"),
            (dict(input=dict(gap=amount(-8, "mm")), reason="below zero", expected=dict(shim=0)), "refuses an input"),
            (dict(input=dict(gap=amount(8, "mm")), reason="limit", expected=dict(shim=5)), "differs"),
            (dict(input=dict(gap=amount(8, "mm")), reason="limit", expected={"other.path": 5}), "differs"),
        ):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, message):
                self.stage(contract("shim", definition=dict(stated, counterexamples=[row])))
        self.assertEqual(self.store.snapshot()["stages"], {})

    def test_a_run_converts_or_refuses_each_quantity(self):
        self.ready("shim")
        job = self.execute("shim", dict(gap=amount(1, "inch"), note="kept"))
        self.assertEqual((job["status"], job["result"]), ("VERIFIED", {"shim": 12.7}))
        self.assertEqual(job["request"]["input"]["gap"], amount(1, "inch"))
        for value, reason in ((amount(5, "s"), "no conversion from s to mm"), (5, "no unit"),
                              ([amount(5, "mm"), amount(1, "inch")], "two readings differ")):
            with self.subTest(value=value):
                job = self.execute("shim", dict(gap=value), code=1)
                self.assertEqual(job["status"], "BLOCKED")  # the preparation refuses it, and no run starts
                self.assertNotIn("result", job)
                self.assertRegex(job["gap"], "input gap: .*" + reason)
        self.assertEqual(self.execute("shim", dict(gap=amount(6, "mm")))["result"], {"shim": 3.0})

    def test_run_of_other_types_and_of_a_wrong_output(self):
        self.ready("rows")
        table = dict(header="id", rows=["a", "", "b"])
        self.assertEqual(self.execute("rows", dict(table=table))["result"]["count"], 2)
        self.assertEqual(self.execute("rows", dict(table=table, keep_empty=True))["result"]["count"], 3)
        self.assertIn("table.header", self.execute("rows", dict(table=dict(rows=[])), code=1)["gap"])
        self.ready("drop")
        wire = dict(current=amount(0.002, "A"), resistance=3)
        self.assertEqual(self.execute("drop", dict(wire=wire))["result"]["drop"], amount(6, "mV"))
        job = self.execute("drop", dict(wire=wire, reply="V"), code=1)
        self.assertNotIn("result", job)
        self.assertRegex(job["gap"], "output drop: the value has the unit V")

    def test_typed_input_boundaries(self):
        def checked(value, **row):
            return registry.check_input(dict(definition=dict(inputs=[dict(dict(name="a.b", type="number"), **row)])),
                                        dict(a=dict(b=value)))["a"]["b"]

        for value, row, result in (
            (0, {}, 0), ([3, 3], {}, 3), (dict(value=5), {}, 5), (False, dict(type="boolean"), False),
            ([], dict(type="list"), []), ({}, dict(type="object"), {}),
            (amount(2, "steps/h"), dict(unit="steps/h"), amount(2, "steps/h")),
            (dict(amount(1, "inch"), frame="local"), dict(unit="mm"), dict(amount(25.4, "mm"), frame="local")),
            ([amount(1, "inch"), amount(25.4, "mm")], dict(unit="mm"), amount(25.4, "mm")),
            (amount(20, "degC"), dict(unit="K"), amount(293.15, "K")),
        ):
            with self.subTest(value=value, row=row):
                self.assertEqual(encode(checked(value, **row)), encode(result))
        for value, row, missing in (
            (None, {}, True), ([], {}, True), (dict(unit="mm"), dict(unit="mm"), True), (5, dict(unit="mm"), True),
            ("5", {}, False), (True, {}, False), (float("inf"), {}, False), (10**400, {}, False),
            (amount(5, "mm"), {}, False), (dict(value=5, frame="local"), {}, False), ([1, 2], {}, False),
            (" ", dict(type="text"), False), (1, dict(type="boolean"), False), ({}, dict(type="list"), False),
            (amount(1e308, "km"), dict(unit="mm"), False), (amount(1, "steps/min"), dict(unit="steps/h"), False),
        ):
            with self.subTest(value=value, row=row):
                with self.assertRaisesRegex(registry.Mismatch, "input a.b: ") as caught:
                    checked(value, **row)
                self.assertEqual(caught.exception.missing, missing)
        original = dict(a=dict(b=amount(1, "inch")))
        registry.check_input(dict(definition=dict(inputs=[dict(name="a.b", type="number", unit="mm")])), original)
        self.assertEqual(original, dict(a=dict(b=amount(1, "inch"))))
        optional = dict(definition=dict(inputs=[dict(name="a.b", type="number", required=False)]))
        self.assertEqual(registry.check_input(optional, dict(a=5)), dict(a=5))
        with self.assertRaises(registry.Mismatch):
            registry.check_input(optional, dict(a=dict(b=None)))

    def test_typed_output_boundaries(self):
        def problem(value, **row):
            stated = dict(checks=[], definition=dict(outputs=[dict(dict(name="a", type="number"), **row)]))
            try:
                registry.check_output(stated, dict(a=value))
            except registry.Mismatch as error:
                return str(error)
            return None

        for value, row in ((0, {}), (2, dict(unit="mm")), (amount(2, "mm"), dict(unit="mm")),
                           (False, dict(type="boolean")), ([], dict(type="list")), ("x", dict(type="text"))):
            with self.subTest(value=value):
                self.assertIsNone(problem(value, **row))
        for value, row in ((None, {}), ("2", {}), (True, {}), (amount(2, "mm"), {}), (amount(2, "inch"), dict(unit="mm")),
                           (dict(value=2), dict(unit="mm")), ([2], {}), ({}, dict(type="list"))):
            with self.subTest(value=value):
                self.assertRegex(problem(value, **row), "^output a: ")

    def test_a_case_of_another_dimension_names_its_input_at_stage(self):
        spec = contract("shim", cases=[dict(input=dict(gap=amount(4, "s")), expected=dict(shim=2.0))])
        self.assertIn("input gap", self.cli("stage", data=spec, code=2)["reason"])
        # A reply names an input with a slash. It withholds a name in the form of an address, and the position then names the input.
        for name, named in (("gap/width", "input gap/width: no value"), ("gap@width", "definition.inputs[0]")):
            with self.subTest(name=name):
                row = dict(name=name, type="number", unit="mm")
                reply = self.cli("stage", data=contract("shim", definition=dict(inputs=[row])), code=2)
                self.assertIn(named, reply["reason"])

    def test_resolution_of_the_active_procedure(self):
        self.ready("shim")

        def status(data):
            found = capabilities.resolve(self.store, "shim", input_data=data, conditions={"joint": "flange"})
            return found["selected"]["status"] if found["selected"] else found["withheld"][-1]["status"]

        self.assertEqual(status(dict(gap=amount(1, "inch"))), "PASS")
        self.assertEqual(status(None), "PASS")
        self.assertEqual([status(data) for data in ({}, dict(gap=5))], ["UNKNOWN", "UNKNOWN"])
        self.assertEqual([status(data) for data in (dict(gap=amount(5, "s")), dict(gap=amount("x", "mm")))],
                         ["BLOCKED", "BLOCKED"])

    def test_procedure_without_a_definition_keeps_its_behaviour(self):
        plain = contract("shim")
        del plain["definition"]
        receipt = self.stage(plain)
        self.assertEqual(receipt.keys(), {"revision", "cases", "files", "host"})
        snapshot = self.store.snapshot()["stages"][receipt["revision"]]
        self.assertEqual(snapshot.keys(), {"files", "contract", "host"})
        self.assertEqual(snapshot["contract"], plain)
        self.assertEqual(self.activate("shim", receipt["revision"]).keys(),
                         {"operation", "revision", "previous", "reviewer", "rollback", "host"})
        self.assertEqual(self.execute("shim", dict(gap=5))["result"], {"shim": 2.5})
        shown = self.show("shim")
        for name in ("goal", "effects", "inputs", "interface", "counterexamples"):
            self.assertIsNone(shown[name])
            self.assertIn(name, shown["absent"])
        self.assertEqual(shown["references"], [dict(id="Invented note for shim")])
        self.assertEqual(shown["stated_in"]["references"], "contract")
        self.assertIn("references[0].locator", shown["absent"])

    def test_absent_paths_differ_from_empty_lists(self):
        self.ready("drop")
        shown = self.show("drop")
        self.assertIn("inputs.wire.resistance.unit", shown["absent"])
        self.assertNotIn("inputs.wire.current.unit", shown["absent"])
        self.assertIn("effects", shown["absent"])
        self.ready("shim")
        shown = self.show("shim")
        self.assertEqual(shown["effects"], [])
        self.assertNotIn("effects", shown["absent"])
        self.ready("shim", definition=dict(interface=dict(revision=4)))
        self.assertIn("interface.supports", self.show("shim")["absent"])

    def test_catalogue_pages_and_changed_cursor(self):
        empty = self.catalogue("shim")
        self.assertEqual((empty["status"], empty["total"], empty["procedures"], empty["next"]), ("COMPLETE", 0, [], None))
        first = self.ready("shim")
        second = self.stage(contract("shim", limits="other"))["revision"]
        whole = self.catalogue()
        self.assertEqual((whole["status"], whole["next"]), ("COMPLETE", None))
        self.assertEqual(whole["total"], len(whole["procedures"]))
        self.assertEqual(whole["total"], 2 + len(capabilities.load()))
        self.assertEqual({row["revision"]: row["availability"]["active"] for row in whole["procedures"]
                          if row["kind"] == "procedure"}, {first: True, second: False})
        rows = []
        self.assertEqual(self.catalogue("--session", "s", "--limit", "1")["next"].split()[:4],
                         ["eng_sk_procedure", "--session", "s", "catalogue"])
        command = "eng_sk_procedure catalogue --limit 5"
        while command:
            page = self.cli(*shlex.split(command)[1:], script="eng_sk_procedure")
            self.assertEqual(page["total"], whole["total"])
            rows += page["procedures"]
            earlier, command = command, page["next"]
        self.assertEqual(rows, whole["procedures"])
        self.stage(contract("shim", limits="third"))
        self.assertIn("catalogue changed", self.cli(*shlex.split(earlier)[1:], script="eng_sk_procedure", code=2)["reason"])
        for wrong in (("--limit", "0"), ("--limit", "-3"), ("--after", "x"), ("--after", whole["revision"] + ":99")):
            with self.subTest(wrong=wrong):
                self.catalogue(*wrong, code=2)
        self.assertEqual(self.catalogue("shi")["total"], 0)

    def test_show_names_the_possible_choices(self):
        revisions = [self.stage(contract("shim", limits=str(index)))["revision"] for index in range(2)]
        reason = self.show("shim", code=2)["reason"]
        self.assertTrue(all(revision in reason for revision in revisions))
        self.assertEqual(self.show("shim", "--revision", revisions[1])["limits"], "1")
        self.assertIn(revisions[0], self.show("shim", "--revision", "abc", code=2)["reason"])
        self.assertIn("unknown", self.show("nothing", code=2)["reason"])
        capability = self.show("installed-inventory")
        self.assertEqual((capability["kind"], capability["goal"]), ("capability", "List installed engineering skills"))
        self.assertEqual(capability["binding"]["access"], "read-only")
        self.assertIn("effects", capability["absent"])
        # An operation with the ID of a capability needs the kind.
        self.stage(contract("shim", operation="status"))
        self.assertIn("--kind", self.show("status", code=2)["reason"])
        self.assertEqual(self.show("status", "--kind", "procedure")["owner"], "author")
        self.assertEqual(self.show("status", "--kind", "capability")["revision"], 1)

    def test_one_defective_revision_does_not_hide_the_others(self):
        good = self.ready("shim")
        names = ("changed", "host", "quarantined", "legacy", "broken")
        revisions = {name: self.stage(contract("shim", limits=name))["revision"] for name in names}
        with self.store.transaction() as state:
            stages = state["stages"]
            stages[revisions["changed"]]["contract"]["owner"] = "other"
            state["quarantine"].append(revisions["quarantined"])
            for name, change in (("host", dict(host=dict(schema=0))), ("broken", dict(contract=5)),
                                 ("legacy", dict(contract=contract("shim", definition=dict(goal=5, subject="joint"))))):
                snapshot = dict(stages.pop(revisions[name]), **change)
                revisions[name] = digest(snapshot)
                stages[revisions[name]] = snapshot
        rows = {row["revision"]: row for row in self.catalogue()["procedures"]}
        self.assertTrue(rows[good]["availability"]["executable"])
        for name, reason in (("changed", "changed procedure manifest"), ("host", "host changed"),
                             ("quarantined", "quarantined"), ("legacy", "definition.goal"), ("broken", "unreadable")):
            with self.subTest(name=name):
                state = rows[revisions[name]]["availability"]
                self.assertFalse(state["executable"])
                self.assertIn(reason, state["reason"])
        legacy = self.show("shim", "--revision", revisions["legacy"])
        self.assertEqual((legacy["goal"], legacy["subject"]), (None, "joint"))
        self.cli("control", "/eng_sk_harness off")
        self.assertIn("harness off", self.show("shim")["availability"]["reason"])

    def test_activation_compares_interfaces(self):
        base = contract("shim")["definition"]
        first = self.ready("shim")
        gap, shim = base["inputs"][0], base["outputs"][0]
        extra = dict(name="count", type="number")
        for name, change in (
            ("output shim", dict(outputs=[])), ("output shim", dict(outputs=[dict(shim, unit="m")])),
            ("input gap", dict(inputs=[dict(gap, unit="s")])), ("input gap", dict(inputs=[dict(name="gap", type="object")])),
            ("input count", dict(inputs=[gap, extra])),
        ):
            with self.subTest(change=change):
                broken = registry.interface_break(base, dict(base, **change))
                self.assertIn(name, broken[0])
        self.assertIsNone(registry.interface_break(base, dict(base, inputs=[dict(gap, unit="inch"),
                                                                            dict(extra, required=False)])))
        self.assertIsNone(registry.interface_break(base, dict(base, inputs=[])))
        self.assertIsNotNone(registry.interface_break(dict(inputs=[dict(gap, required=False)]), dict(inputs=[gap])))
        (self.project / "shim.py").write_text(SHIM.replace('"shim"', '"thickness"'))
        changed = dict(checks=["thickness"], cases=[dict(input=dict(gap=amount(4, "mm")), expected=dict(thickness=2.0))])
        renamed = dict(base, outputs=[dict(shim, name="thickness")])
        silent = self.stage(contract("shim", **changed, definition=renamed))["revision"]
        reply = self.cli("activate", "shim", silent, "--previous", first, "--reviewer", "reviewer", code=2)
        self.assertIn("output shim", reply["reason"])
        self.assertEqual(self.store.snapshot()["active"]["shim"], first)
        second = self.stage(contract("shim", **changed, definition=dict(
            renamed, interface=dict(revision=2, supports=[2]))))["revision"]
        receipt = self.cli("activate", "shim", second, "--previous", first, "--reviewer", "reviewer")
        self.assertEqual(receipt["interface"], dict(previous=1, current=2, supports=[2], dropped=[1]))
        self.assertEqual(self.store.snapshot()["history"][-1]["interface"], receipt["interface"])
        back = self.cli("rollback", "shim", first, "--previous", second, "--reviewer", "reviewer")
        self.assertEqual(back["interface"], dict(previous=2, current=1, supports=[1], dropped=[2]))
        plain = contract("shim", **changed)
        del plain["definition"]
        receipt = self.activate("shim", self.stage(plain)["revision"], first)
        self.assertEqual(receipt["interface"], dict(previous=1, current=None, supports=None, dropped=None))

    def interface(self, revision, supports, unit="mm", **changes):
        """Stage a shim procedure with this interface and output unit."""
        base = contract("shim")["definition"]
        stated = dict(base, outputs=[dict(name="shim", type="number", unit=unit)],
                      interface=dict(revision=revision, supports=supports))
        return self.stage(contract("shim", definition=dict(stated, **changes)))["revision"]

    def test_activation_compares_each_supported_interface(self):
        active = self.interface(2, [1, 2])
        self.activate("shim", active)
        wrong = self.interface(3, [1, 3], unit="m")
        reply = self.cli("activate", "shim", wrong, "--previous", active, "--reviewer", "reviewer", code=2)
        self.assertIn("output shim", reply["reason"])
        self.assertIn("interface revision 1", reply["reason"])
        required = [dict(name="gap", type="number", unit="mm"), dict(name="note", type="text")]
        with self.assertRaisesRegex(ValueError, "input note"):
            registry.interface_change(contract("shim", definition=dict(inputs=required[:1], interface=dict(
                                          revision=2, supports=[1, 2]))),
                                      contract("shim", definition=dict(inputs=required, interface=dict(
                                          revision=3, supports=[1, 3]))))
        self.assertEqual(self.store.snapshot()["active"]["shim"], active)
        receipt = self.activate("shim", self.interface(3, [3], unit="m"), active)
        self.assertEqual(receipt["interface"], dict(previous=2, current=3, supports=[3], dropped=[1, 2]))

    def test_an_earlier_definition_decides_what_an_interface_holds(self):
        def spec(revision, supports, *outputs):
            return contract("shim", definition=dict(outputs=list(outputs), interface=dict(
                revision=revision, supports=supports)))

        shim, count = dict(name="shim", type="number", unit="mm"), dict(name="count", type="number")
        first, second = spec(1, [1], shim), spec(2, [1, 2], shim, count)
        text = dict(count, type="text")
        # Interface 1 never held `count`.
        registry.interface_change(second, spec(3, [1, 3], shim, text), earlier=[second, first])
        with self.assertRaisesRegex(ValueError, "output shim: missing.*interface revision 1"):
            registry.interface_change(second, spec(3, [1, 3], count), earlier=[second, first])
        # Without a definition of interface 1, a missing output is unknown and another type is refused.
        registry.interface_change(second, spec(3, [1, 3], shim), earlier=[second])
        with self.assertRaisesRegex(ValueError, "output count: another type"):
            registry.interface_change(second, spec(3, [1, 3], shim, text), earlier=[second])

    def test_a_revision_without_an_interface_keeps_the_comparison(self):
        first = self.interface(2, [2])
        self.activate("shim", first)
        plain = contract("shim")
        del plain["definition"]
        plain = self.stage(plain)["revision"]
        self.activate("shim", plain, first)
        wrong = self.interface(2, [2], unit="m")
        with self.assertRaisesRegex(ValueError, "output shim.*interface revision 2"):
            self.activate("shim", wrong, plain)
        same = self.interface(2, [2], goal="Another goal")
        self.assertEqual(self.activate("shim", same, plain)["interface"],
                         dict(previous=None, current=2, supports=[2], dropped=None))

    def test_a_rolled_back_interface_does_not_count(self):
        first = self.ready("shim")
        second = self.interface(2, [2])
        self.activate("shim", second, first)
        self.activate("shim", first, second, rollback=True)
        third = self.interface(2, [2], unit="m")
        self.assertEqual(self.activate("shim", third, first)["interface"]["current"], 2)

    def test_a_long_interface_message_passes_the_launcher(self):
        stated = dict(outputs=[dict(name="a@b", type="number", unit="mm")], interface=dict(revision=100, supports=[100]))
        with self.assertRaises(ValueError) as caught:
            registry.interface_change(contract("shim", definition=stated), contract("shim", definition=dict(
                stated, outputs=[dict(name="a@b", type="text")])))
        self.assertIn("definition.outputs[0] of the earlier revision", str(caught.exception))
        self.assertEqual(operations.safe_failure(caught.exception)["reason"], str(caught.exception))

    def test_a_compiled_record_states_its_fields(self):
        source = dict(
            id="Q", rev=1, kind="equation", scope="time", goal="duration of a step",
            citation=dict(statement_id="x", edition_id="e", locator="sec. 1"),
            checks=[dict(field="steps", type="number", op="ge", value=1, unit="steps/h"),
                    dict(field="period", type="number", op="ge", value=1, unit="min")],
            calculation=dict(op="reciprocal", inputs=[dict(field="steps", unit="steps/h")], factor=60, unit="min",
                             output="period"))

        def evidence(contract, data, **_):
            if "resource" not in contract:
                return dict(search=dict(sources=[], outcome="complete"))
            from resource_model import evaluate

            return dict(applicable=True, resource=source, evaluation=evaluate(source, data), criteria={"scope": "time"})

        request = dict(request_id="a", conditions={}, input=dict(scope="time", facts=dict(steps=amount(6, "steps/h"))))
        spec = dict(resource=dict(id="Q", rev=1, kb="engineering", snapshot="example", scope="time"), owner="compiler",
                    role="simulation-expert", conditions={}, decision="No script", expected={"calculation.value": 10.0})
        with patch.object(operations, "evidence", side_effect=evidence):
            operations.prepare(self.store, "duration", request)
            with self.assertRaisesRegex(ValueError, "definition.goal"):
                procedure.stage(self.store, "a", dict(spec, definition=dict(goal="other")))
            receipt = procedure.stage(self.store, "a", dict(spec, definition=dict(effects=[])))
        shown = self.show("duration")
        self.assertEqual(shown["revision"], receipt["revision"])
        self.assertEqual((shown["goal"], shown["stated_in"]["goal"]), ("duration of a step", "record"))
        self.assertEqual(shown["inputs"], [
            dict(name="scope", type="text", required=True),
            dict(name="facts.steps", type="number", unit="steps/h", required=True)])
        self.assertIn(dict(name="calculation.value", type="number", unit="min"), shown["outputs"])
        self.assertEqual(shown["references"], [dict(id="x", revision="e", locator="sec. 1")])
        self.assertEqual((shown["effects"], shown["stated_in"]["effects"]), ([], "definition"))


if __name__ == "__main__":
    unittest.main()

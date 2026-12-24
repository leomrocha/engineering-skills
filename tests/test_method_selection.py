"""Find a stored procedure by its goal, judge its conditions, record the choice and notice a changed catalogue."""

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
from harness import capabilities, planning, procedure, registry  # noqa: E402
from harness.state import Store  # noqa: E402

SCRIPT = """import json, sys
given = json.load(open(sys.argv[1]))["{0}"]["value"]
print(json.dumps({{"{1}": given * {2}}}))
"""
CLEAN = "The faces are clean."
SPACER = "find the spacer thickness that closes a measured opening"


def amount(value, unit):
    return dict(value=value, unit=unit)


# Three invented procedures: a mechanical gap, a software import and an electrical measurement.
KNOWN = dict(
    shim=("shim-sizing", "mechanical-engineer", "Give the spacer thickness that closes a measured opening",
          ("gap", "mm"), ("shim", "mm"), 0.5, {"joint": "flange"}),
    retry=("backoff-total", "software-engineer", "Give the longest delay of a repeated table import",
           ("wait", "ms"), ("total", "ms"), 3, {"service": "import"}),
    cable=("cable-drop", "electrical-engineer", "Give the voltage loss along a supply cable",
           ("current", "mA"), ("drop", "mV"), 5, {}),
)


def contract(name, *, operation=None, definition=(), **changes):
    known, role, goal, (source, unit), (output, output_unit), factor, conditions = KNOWN[name]
    operation = operation or known
    spec = dict(
        operation=operation, role=role, entry=name + ".py", dependencies=[], term=operation.replace("-", " "),
        source=f"Invented note for {operation}", owner="author", conditions=conditions, checks=[output],
        cases=[dict(input={source: amount(4, unit)}, expected={output: 4 * factor})],
        definition=dict(goal=goal, effects=[], inputs=[dict(name=source, type="number", unit=unit)],
                        outputs=[dict(name=output, type="number", unit=output_unit)]) | dict(definition))
    return spec | changes


class Selection(unittest.TestCase):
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
        for name, (_, _, _, (source, _), (output, _), factor, _) in KNOWN.items():
            (self.project / (name + ".py")).write_text(SCRIPT.format(source, output, factor))

    def cli(self, *args, data=None, code=0, script="eng_sk_procedure"):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / (script + ".py")), *args],
                              capture_output=True, text=True, cwd=self.project, input=json.dumps(data))
        self.assertEqual(done.returncode, code, done.stderr[-800:] + done.stdout[:500])
        return json.loads(done.stderr if code == 2 else done.stdout)

    def follow(self, command, **options):
        program, *words = shlex.split(command)
        self.assertEqual(program, "eng_sk_procedure")
        return self.cli(*words, **options)

    def ready(self, name, **changes):
        spec = contract(name, **changes)
        revision = registry.stage(self.store, spec)["revision"]
        previous = self.store.snapshot()["active"].get(spec["operation"])
        return revision, registry.activate(self.store, spec["operation"], revision, previous, "reviewer")

    def find(self, goal, **given):
        return procedure.find(self.store, goal, **given)

    def row(self, reply, ident, revision=None):
        return next(row for row in reply["candidates"] if row["id"] == ident and revision in (None, row["revision"]))

    def state(self, reply, ident):
        return self.row(reply, ident)["applicability"]["state"]

    def refuses(self, words, call, *args, **options):
        with self.assertRaises(ValueError) as caught:
            call(*args, **options)
        self.assertIn(words, str(caught.exception))

    def test_goal_choice_and_run_in_three_subjects(self):
        for name in KNOWN:
            self.ready(name)
        for goal, ident, conditions, data, expected in (
            (SPACER, "shim-sizing", {"joint": "flange"}, dict(gap=amount(3, "mm")), dict(shim=1.5)),
            ("what is the longest delay when a table import is repeated", "backoff-total", {"service": "import"},
             dict(wait=amount(2, "s")), dict(total=6000)),
            ("voltage loss of a supply cable", "cable-drop", {}, dict(current=amount(4, "mA")), dict(drop=20)),
        ):
            with self.subTest(goal):
                reply = self.cli("find", "-", data=dict(goal=goal, conditions=conditions, input=data))
                self.assertEqual((reply["status"], [row["id"] for row in reply["usable"]]), ("FOUND", [ident]))
                self.assertEqual(self.state(reply, ident), "applies")
                self.assertEqual(reply["total"], len(reply["candidates"]))
                self.assertTrue(reply["complete"])
                chosen = self.cli("choose", reply["search"], ident, "--reason", "it gives the requested quantity")
                self.assertEqual((chosen["id"], chosen["usable"], chosen["problem"], chosen["runs"]), (ident, True, None, []))
                run = self.cli("execute", ident, data=dict(request_id="r-" + ident, conditions=conditions, input=data),
                               script="eng_sk")
                self.assertEqual(run["result"], expected)
                selection = self.cli("searches", reply["search"])["searches"][0]["selection"]
                self.assertEqual([(row["request_id"], row["status"]) for row in selection["runs"]], [("r-" + ident, "VERIFIED")])

    def test_open_condition_names_the_question_and_an_answer_decides(self):
        self.ready("shim", definition=dict(prerequisites=[CLEAN]))
        given = dict(goal=SPACER, conditions={"joint": "flange"}, input=dict(gap=amount(3, "mm")))
        reply = self.cli("find", "-", data=given)
        self.assertEqual((self.state(reply, "shim-sizing"), reply["usable"]), ("open", []))
        self.assertEqual([(row["condition"], row["candidates"]) for row in reply["questions"]], [(CLEAN, 1)])
        self.assertTrue(reply["questions"][0]["question"])
        self.assertIn(CLEAN, self.cli("choose", reply["search"], "shim-sizing", "--reason", "it fits", code=2)["reason"])
        for answer, state in ((dict(answer=True, evidence="inspection note 7"), "applies"),
                              (dict(answer=False, evidence="inspection note 8"), "excluded"),
                              (dict(answer="unknown", question="Did the inspector see rust?"), "open")):
            with self.subTest(state):
                found = self.cli("find", "-", data=dict(given, answers=[dict(answer, condition=CLEAN)]))
                self.assertEqual(self.state(found, "shim-sizing"), state)
                self.assertNotEqual(found["search"], reply["search"])
        self.assertEqual(found["questions"][0]["question"], "Did the inspector see rust?")

    def test_different_condition_input_and_extra_condition(self):
        self.ready("shim")
        self.ready("cable")
        reply = self.find(SPACER, conditions={"joint": "weld"})
        self.assertEqual(self.row(reply, "shim-sizing")["applicability"]["differs"],
                         [dict(condition="joint = flange", evidence="the request gives joint = weld")])
        self.assertEqual(self.state(self.find(SPACER, conditions={"joint": "flange"}), "shim-sizing"), "applies")
        self.assertEqual(self.state(self.find(SPACER), "shim-sizing"), "open")
        reply = self.find(SPACER, conditions={"joint": "flange", "medium": "steam"})
        self.assertEqual([row["condition"] for row in self.row(reply, "shim-sizing")["applicability"]["unknown"]],
                         ["shim-sizing holds for medium = steam"])
        # A procedure without conditions is generic.
        self.assertEqual(self.state(self.find("voltage loss of a supply cable", conditions={"site": "north"}), "cable-drop"),
                         "applies")
        reply = self.find(SPACER, conditions={"joint": "flange"}, data=dict(gap=amount(3, "s")))
        self.assertIn("no conversion from s to mm", self.row(reply, "shim-sizing")["applicability"]["differs"][0]["evidence"])
        reply = self.find(SPACER, conditions={"joint": "flange"})
        self.assertEqual((self.state(reply, "shim-sizing"), self.row(reply, "shim-sizing")["missing_inputs"]), ("applies", ["gap"]))

    def test_required_input_value(self):
        case = dict(input=dict(gap=amount(4, "mm"), scope="flange"), expected=dict(shim=2.0))
        self.ready("shim", conditions={}, require_input={"scope": "flange"}, cases=[case])
        for data, state in (({}, "open"), (dict(scope="flange"), "applies"), (dict(scope="weld"), "excluded")):
            with self.subTest(state):
                self.assertEqual(self.state(self.find(SPACER, data=data), "shim-sizing"), state)

    def test_two_conditions_with_the_same_text(self):
        case = dict(input=dict(current=amount(4, "mA"), scope="a"), expected=dict(drop=20))
        self.ready("cable", conditions={"input scope": "a"}, require_input={"scope": "a"}, cases=[case])
        goal, same = "voltage loss of a supply cable", {"input scope": "a"}
        for conditions, data, state in ((same, dict(scope="a"), "applies"), ({"input scope": "b"}, dict(scope="a"), "excluded"),
                                        (same, dict(scope="b"), "excluded"), ({"input scope": "b"}, {}, "excluded"),
                                        ({}, dict(scope="b"), "excluded"), (same, {}, "open"), ({}, dict(scope="a"), "open")):
            with self.subTest(conditions=conditions, data=data):
                reply = self.find(goal, conditions=conditions, data=data)
                self.assertEqual((self.state(reply, "cable-drop"), len(reply["usable"])), (state, int(state == "applies")))
                if state != "applies":
                    self.refuses("input scope = a", procedure.choose, self.store, reply["search"], "cable-drop", reason="it fits")

    def test_damaged_operation_of_one_revision_stays_in_its_own_record(self):
        revision, _ = self.ready("cable")
        self.ready("shim")
        search = self.find(SPACER)["search"]
        for number, value in enumerate((7, None, ["cable-drop"], {"name": "cable-drop"})):
            with self.subTest(value):
                with self.store.transaction() as state:
                    stored = state["stages"][revision]
                    state["stages"][f"damaged-{number}"] = dict(stored, contract=dict(stored["contract"], operation=value))
                rows = [row for row in self.cli("catalogue")["procedures"] if row["revision"] == f"damaged-{number}"]
                self.assertIn("changed procedure manifest", rows[0]["availability"]["reason"])
                self.assertFalse(rows[0]["availability"]["executable"])
                reply = self.cli("find", SPACER)
                damaged = next(row for row in reply["candidates"] if row["revision"] == f"damaged-{number}")
                self.assertFalse(damaged["availability"]["available"])
                self.assertEqual(reply["candidates"][0]["id"], "shim-sizing")
                self.assertEqual(self.cli("searches", search)["total"], 1)

    def test_text_and_number_with_the_same_spelling_stay_apart(self):
        self.assertNotEqual(procedure.equality("step", "3"), procedure.equality("step", 3))
        self.ready("cable", conditions={"offset": -1})
        self.ready("cable", operation="cable-loss", conditions={"offset": 1})
        reply = self.find("voltage loss of a supply cable", answers=[dict(condition="offset = -1", answer=True, evidence="plan")])
        self.assertEqual((self.state(reply, "cable-drop"), self.state(reply, "cable-loss")), ("applies", "open"))

    def test_refused_component_and_absent_permission(self):
        self.ready("retry")
        goal, given = "longest delay of a repeated table import", dict(conditions={"service": "import"})
        self.cli("control", "/eng_sk_skills disable software-engineering", script="eng_sk")
        reply = self.find(goal, **given)
        row = self.row(reply, "backoff-total")
        self.assertEqual((row["applicability"]["state"], row["availability"]["available"], row["authority"]),
                         ("applies", True, dict(state="REFUSED", reason="required skill is disabled: software-engineering")))
        self.assertEqual(reply["usable"], [])
        self.refuses("software-engineering", procedure.choose, self.store, reply["search"], "backoff-total", reason="it fits")
        self.cli("control", "/eng_sk_skills enable software-engineering", script="eng_sk")
        self.assertEqual([row["id"] for row in self.find(goal, **given)["usable"]], ["backoff-total"])
        folder = self.project / ".engineering-skills"
        folder.mkdir()
        (folder / "policy.json").write_text(json.dumps(dict(locations=["host"])))
        row = self.row(self.find(goal, **given), "backoff-total")
        self.assertEqual((row["authority"]["state"], row["availability"]["available"]), ("REFUSED", True))

    def test_position_depends_on_words_only(self):
        self.ready("shim", definition=dict(prerequisites=[CLEAN]))
        self.ready("shim", operation="spacer-table", definition=dict(goal="Read the spacer thickness of an opening"))
        self.ready("retry")
        order = lambda reply: [(row["position"], row["id"], row["revision"]) for row in reply["candidates"]]
        first = order(self.find(SPACER))
        for given in (dict(conditions={"joint": "weld"}), dict(conditions={"joint": "flange"}, data=dict(gap=amount(1, "s"))),
                      dict(answers=[dict(condition=CLEAN, answer=False, evidence="rust")])):
            self.assertEqual(order(self.find(SPACER, **given)), first)
        self.cli("control", "/eng_sk_skills disable engineering-writing", script="eng_sk")
        registry.activate(self.store, "shim-sizing", None, first[0][2], "reviewer", rollback=True, to_inactive=True)
        reply = self.find(SPACER)
        self.assertEqual(order(reply), first)
        self.assertEqual((self.row(reply, "shim-sizing")["availability"]["available"], reply["usable"]), (False, []))

    def test_every_candidate_stays_in_the_list(self):
        self.ready("shim")
        inactive = registry.stage(self.store, contract("shim", owner="second author"))["revision"]
        reply = self.find("grind a camshaft")
        self.assertEqual((reply["status"], reply["matched"]), ("NO_MATCH", 0))
        self.assertEqual(reply["total"], 2 + len(capabilities.load()))
        self.assertFalse(self.row(reply, "shim-sizing", inactive)["availability"]["active"])
        self.assertEqual(sum(reply["states"].values()), reply["total"])
        given = self.find("grind a camshaft", conditions={"joint": "flange"})
        self.assertEqual(self.state(given, "shim-sizing"), "not_judged")
        # The owner states why the goal fits. Without a revision the active one is taken.
        chosen = procedure.choose(self.store, given["search"], "shim-sizing", reason="the camshaft needs this spacer")
        self.assertNotEqual(chosen["revision"], inactive)
        self.assertTrue(chosen["usable"])
        self.assertTrue(procedure.searches(self.store, given["search"])["searches"][0]["selection"]["usable"])

    def test_exact_reference_stands_first(self):
        revision, _ = self.ready("cable")
        self.ready("shim")
        for goal in ("cable-drop", f"cable-drop@{revision}", revision):
            with self.subTest(goal):
                row = self.find(goal)["candidates"][0]
                self.assertEqual((row["id"], row["position"], row["match"]["reason"]), ("cable-drop", 1, "exact reference"))

    def test_pages_hold_each_candidate_once_and_refuse_a_changed_catalogue(self):
        self.ready("shim")
        reply = whole = self.find(SPACER)
        self.assertIsNone(whole["next"])
        reply, seen = self.cli("find", SPACER, "--limit", "5"), []
        self.assertFalse(reply["complete"])
        while True:
            seen += reply["candidates"]
            self.assertEqual((reply["total"], reply["states"]), (whole["total"], whole["states"]))
            if not reply["next"]:
                break
            last, reply = reply["next"], self.follow(reply["next"])
            self.assertFalse(reply["complete"])
        self.assertEqual(seen, whole["candidates"])
        self.assertTrue(self.cli("find", SPACER, "--limit", "all")["complete"])
        self.ready("cable")
        self.assertIn("catalogue changed", self.follow(last, code=2)["reason"])
        self.assertEqual(procedure.searches(self.store)["searches"][0]["catalogue_revision"], whole["catalogue_revision"])

    def test_earlier_miss_is_named_after_a_change(self):
        miss = self.cli("find", SPACER)
        self.assertEqual(miss["status"], "NO_MATCH")
        unrelated = self.cli("stage", data=contract("cable"), script="eng_sk")
        self.assertNotIn("affected_searches", unrelated)
        self.assertEqual(procedure.searches(self.store)["searches"][0]["status"], "CURRENT")
        stored = self.cli("stage", data=contract("shim"), script="eng_sk")
        self.assertEqual([row["revision"] for row in stored["affected_searches"][0]["added"]], [stored["revision"]])
        receipt = self.cli("activate", "shim-sizing", stored["revision"], "--reviewer", "reviewer", script="eng_sk")
        row, = receipt["affected_searches"]
        self.assertEqual((row["search"], row["goal"]), (miss["search"], SPACER))
        self.assertNotIn("affected_searches", self.store.snapshot()["history"][-1])
        again = self.follow(row["repeat"])
        self.assertEqual((again["search"], again["status"]), (miss["search"], "FOUND"))
        row, = procedure.searches(self.store)["searches"]
        self.assertEqual((row["status"], row["matched"], [old["matched"] for old in row["history"]]), ("CURRENT", 1, [0]))
        self.assertEqual(self.find(SPACER)["search"], miss["search"])
        self.assertEqual(len(procedure.searches(self.store)["searches"][0]["history"]), 1)

    def test_goal_that_starts_with_a_restriction_or_a_stop_word(self):
        goals = ("Avoid cavitation at a pump inlet", "Stop a leak at a flange", "Do not exceed the current of a cable",
                 "Never start two pumps at the same time", "Without a crane, lift a motor",
                 "Do not remove the bolts, give the spacer thickness that closes a measured opening",
                 "Stop a leak at a flange and continue")
        searches = {goal: self.find(goal)["search"] for goal in goals}
        self.assertEqual(self.find(goals[0])["status"], "NO_MATCH")
        for number, goal in enumerate(goals):
            with self.subTest(goal):
                spec = contract("cable", operation=f"procedure-{number}", definition=dict(goal=goal))
                staged = self.cli("stage", data=spec, script="eng_sk")
                self.assertIn(searches[goal], [row["search"] for row in staged["affected_searches"]])
                receipt = self.cli("activate", spec["operation"], staged["revision"], "--reviewer", "reviewer", script="eng_sk")
                row = next(row for row in receipt["affected_searches"] if row["search"] == searches[goal])
                again = self.follow(row["repeat"])
                self.assertEqual((again["status"], again["candidates"][0]["id"]), ("FOUND", spec["operation"]))
                self.assertIn(spec["operation"], [row["id"] for row in again["usable"]])

    def test_restriction_beside_another_clause_names_no_subject(self):
        self.ready("shim")
        self.ready("cable")
        for goal in ("Do not touch the supply cable. Give the spacer thickness", "Give the spacer thickness, do not touch the supply cable",
                     "Give the spacer thickness without changing the supply cable"):
            with self.subTest(goal):
                reply = self.find(goal)
                self.assertIsNotNone(self.row(reply, "shim-sizing")["match"])
                self.assertIsNone(self.row(reply, "cable-drop")["match"])
        self.assertEqual(self.find("Stop")["status"], "NO_MATCH")

    def test_choice_stays_beside_a_new_candidate_and_after_a_rollback(self):
        first, _ = self.ready("shim")
        search = self.find(SPACER, conditions={"joint": "flange"})["search"]
        procedure.choose(self.store, search, "shim-sizing", reason="two equal shims")
        other, _ = self.ready("shim", operation="spacer-table")
        view = lambda: procedure.searches(self.store, search)["searches"][0]
        selection = view()["selection"]
        self.assertEqual((selection["revision"], [row["id"] for row in selection["alternatives"]]), (first, ["spacer-table"]))
        second, receipt = self.ready("shim", owner="second author")
        change = next(row for row in receipt["affected_searches"][0]["changed"] if row["reference"]["revision"] == first)
        self.assertEqual((change["before"]["available"], change["after"]["available"]), (True, False))
        selection = view()["selection"]
        self.assertEqual((selection["revision"], selection["usable"]), (first, False))
        self.assertIn("inactive", selection["problem"])
        registry.activate(self.store, "shim-sizing", first, second, "reviewer", rollback=True)
        self.assertTrue(view()["selection"]["usable"])
        chosen = procedure.choose(self.store, search, "spacer-table", reason="the table is newer")
        self.assertEqual((chosen["revision"], [row["revision"] for row in chosen["alternatives"]]), (other, [first]))
        self.assertEqual(view()["history"][-1]["selection"]["revision"], first)

    def test_refused_requests_store_nothing(self):
        self.ready("shim")
        known = dict(condition="joint = flange", answer=True, evidence="plan")
        for data, words in (
            (dict(goal=" "), "goal"), (dict(conditions={}), "goal"), ([], "JSON object"),
            (dict(goal=SPACER, limit=3), "unknown field limit"), (dict(goal=SPACER, input=[]), "input"),
            (dict(goal=SPACER, answers=[dict(known, condition="the wall is dry")]), "no candidate has the condition"),
            (dict(goal=SPACER, answers=[dict(condition="joint = flange", answer=True)]), "evidence"),
            (dict(goal=SPACER, conditions={"joint": "weld"}, answers=[known]), "differs from the value of the request"),
        ):
            with self.subTest(words):
                self.assertIn(words, self.cli("find", "-", data=data, code=2)["reason"])
        self.refuses("unknown search", procedure.find, self.store, search="0" * 16)
        self.assertIn("--limit", self.cli("find", SPACER, "--limit", "0", code=2)["reason"])
        self.assertNotIn("procedure_searches", self.store.snapshot())
        search = self.find(SPACER, conditions={"joint": "flange"})["search"]
        self.refuses("unknown procedure or capability", procedure.choose, self.store, search, "absent", reason="x")
        self.refuses("unknown revision", procedure.choose, self.store, search, "shim-sizing", revision="1", reason="x")

    def test_harness_off_and_second_session(self):
        reply = self.cli("--session", "one", "find", SPACER)
        self.assertEqual(reply["scope"]["session"], "one")
        self.assertEqual(procedure.searches(Store(self.project, "two"))["total"], 0)
        self.refuses("unknown search", procedure.searches, Store(self.project, "two"), reply["search"])
        row, = self.cli("--session", "one", "searches")["searches"]
        self.assertEqual(self.follow(row["repeat"])["search"], reply["search"])
        self.cli("control", "/eng_sk_harness off", script="eng_sk")
        self.assertEqual(self.cli("find", SPACER, code=2)["reason"], "harness off")

    def test_goal_in_another_script(self):
        self.ready("shim", definition=dict(goal="Donner l'épaisseur de la cale pour une ouverture mesurée"))
        self.ready("cable", definition=dict(goal="電圧降下を計算する"))
        self.assertEqual(self.find("epaisseur d'une cale")["candidates"][0]["id"], "shim-sizing")
        self.assertEqual(self.find("電圧降下")["candidates"][0]["id"], "cable-drop")
        self.assertEqual(self.find("厚さ")["status"], "NO_MATCH")

    def test_answer_of_a_removed_condition_does_not_stop_a_repeat(self):
        self.ready("shim")
        search = self.find(SPACER, answers=[dict(condition="joint = flange", answer=True, evidence="plan")])["search"]
        with self.store.transaction() as state:
            state["stages"].clear()
            state["active"].clear()
        row, = procedure.searches(self.store)["searches"]
        self.assertEqual((row["status"], len(row["removed"])), ("CHANGED", 1))
        self.assertEqual(self.find(None, search=search)["matched"], 0)

    def test_failed_read_of_the_searches_keeps_the_activation(self):
        revision = registry.stage(self.store, contract("shim"))["revision"]
        with patch.object(procedure, "affected", side_effect=KeyError("broken record")):
            receipt = registry.activate(self.store, "shim-sizing", revision, None, "reviewer")
        self.assertEqual(receipt["affected_searches"]["status"], "UNKNOWN")
        self.assertEqual(self.store.snapshot()["active"], {"shim-sizing": revision})

    def test_inspection_names_the_stored_procedures(self):
        self.ready("shim")
        self.cli("execute", "spacer-thickness", code=1, script="eng_sk",
                 data=dict(request_id="r1", conditions={"joint": "flange"}, input=dict(gap=amount(3, "mm"))))
        view = self.cli("inspect", "r1")
        self.assertEqual([(row["id"], row["applicability"]["state"]) for row in view["procedures"]], [("shim-sizing", "applies")])
        self.assertEqual(view["next"], "review the stored procedures")
        self.assertNotIn("procedure_searches", self.store.snapshot())

    def test_select_keeps_each_alternative(self):
        rows = [dict(kind="existing-function", id=name, status=status, reason=name)
                for name, status in (("a", "UNKNOWN"), ("b", "PASS"), ("c", "PASS"))]
        rows += [dict(kind="composition", id="d", status="BLOCKED", reason="d"), dict(kind="other", id="e", status="PASS", reason="e")]
        found = capabilities.select(rows)
        self.assertEqual((found["selected"]["id"], [row["id"] for row in found["withheld"]]), ("b", ["a"]))
        self.assertEqual([(row["id"], row["status"]) for row in found["alternatives"]], [("c", "PASS"), ("d", "BLOCKED"), ("e", "PASS")])
        self.assertEqual(capabilities.select([])["alternatives"], [])

    def test_resolve_separates_unknown_and_false(self):
        case = dict(input=dict(gap=amount(4, "mm"), scope="flange"), expected=dict(shim=2.0))
        self.ready("shim", require_input={"scope": "flange"}, cases=[case])
        self.ready("retry", limits="Tables below 1 GB.")
        self.ready("cable")

        def outcome(operation, conditions, data):
            found = capabilities.resolve(self.store, operation, conditions=conditions, input_data=data)
            row = found["selected"] or found["withheld"][-1]
            return row["status"], row["reason"]

        gap, flange = dict(gap=amount(3, "mm")), {"joint": "flange"}
        self.assertEqual(outcome("shim-sizing", flange, gap), ("UNKNOWN", "missing input scope"))
        self.assertEqual(outcome("shim-sizing", flange, dict(gap, scope="weld")), ("BLOCKED", "inapplicable input scope"))
        self.assertEqual(outcome("shim-sizing", flange, dict(gap, scope="flange"))[0], "PASS")
        self.assertEqual(outcome("backoff-total", {"service": "import"}, dict(wait=amount(2, "ms"))),
                         ("UNKNOWN", "open condition: Tables below 1 GB."))
        self.assertEqual(outcome("cable-drop", {}, dict(current=amount(2, "mA")))[0], "PASS")

    def test_plan_names_a_procedure_of_another_purpose(self):
        case = dict(version=1, project="p", request_id="q", revision="A", purpose="repair", decision="d",
                    intended_result="spacer", stop_condition="s", evidence=[dict(id="e", revision=1, applicable=True)],
                    procedures=[dict(id="other", purpose="audit", source_refs=["e"], scope="s", output="spacer")])
        self.assertEqual(planning.plan(case)["unavailable"], [dict(id="other", prerequisite="Procedure purpose differs: audit")])


if __name__ == "__main__":
    unittest.main()

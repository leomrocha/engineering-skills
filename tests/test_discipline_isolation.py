"""Verify discipline routing and procedure gates through their normal entry points."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_method_selection import KNOWN, SCRIPT, amount, contract

from harness import cli, operations, registry
from harness.state import Store


ROOT = Path(__file__).resolve().parents[1]


class Fixture(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name).resolve()
        self.project = root / "project"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(root), XDG_STATE_HOME=str(root / "private"),
                                 XDG_CONFIG_HOME=str(root / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)

    def run_cli(self, script, *args, data=None, code=0):
        done = subprocess.run([sys.executable, "-B", ROOT / "scripts" / (script + ".py"), *args],
                              cwd=self.project, input=json.dumps(data), text=True, capture_output=True, timeout=30)
        self.assertEqual(done.returncode, code, done.stderr or done.stdout)
        return json.loads(done.stderr if code == 2 else done.stdout)


class DisciplineRouting(Fixture):
    def test_build_obligations_once_per_goal_per_render(self):
        original = operations.route_obligations
        mechanical = "Check bearing clearance on the drawing."
        software = "Review software architecture."
        for prompt, expected in (
                (mechanical, 1), (software, 1), ("Calculate the cable voltage drop.", 1),
                (software + " " + mechanical, 2),
                (software + " " + mechanical + " Do not use the software engineer.", 2),
                (mechanical + " Do not search the archive.", 1),
                (software + " " + mechanical + " Do not search the archive.", 2)):
            with self.subTest(prompt=prompt), patch.object(
                    operations, "route_obligations", wraps=operations.route_obligations) as calls:
                row = self.hook(prompt)
                self.assertEqual(calls.call_count, expected)
                goals = row.get("goal_routes", [row])
                self.assertEqual(len(goals), expected)
                for goal, call in zip(goals, calls.call_args_list):
                    self.assertEqual(goal["obligation_ids"], original(*call.args))

    def hook(self, prompt, **fields):
        event = dict(hook_event_name="UserPromptSubmit", prompt=prompt, **fields)
        with patch.object(sys, "stdin", io.StringIO(json.dumps(event))):
            reply = cli.invoke(self.store, SimpleNamespace(action="hook"))
        if reply.get("decision") == "block":
            return json.loads(reply["reason"])["route"]
        return json.loads(reply["hookSpecificOutput"]["additionalContext"].split("Routing decision: ")[-1])

    def test_multi_goal_route_keeps_the_correction_order_inside_the_payload(self):
        for pair in ("Review software architecture. Check bearing clearance on the drawing.",
                     "Calculate voltage drop and compare the structural load case.",
                     "Inspect bracket.step; determine the shim thickness."):
            token = operations.HOOK_CORRECTION.set({"store_correction": "record the correction"})
            try:
                row = self.hook(pair)
                self.assertEqual(row["store_correction"], "record the correction")
                self.assertEqual(len(row["goal_routes"]), 2)
            finally:
                operations.HOOK_CORRECTION.reset(token)
            self.assertNotIn("store_correction", self.hook(pair))

    def test_independent_goals_retain_three_different_pairs_of_owners(self):
        cases = (
            ("Review software architecture. Check bearing clearance on the drawing.",
             "software-engineer", "mechanical-engineer"),
            ("Calculate voltage drop and compare the structural load case.",
             "electrical-engineer", "structural-engineer"),
            ("Inspect bracket.step; determine the shim thickness.",
             "cad-expert", "mechanical-engineer"),
            ("Review software architecture and the structural load case.",
             "software-engineer", "structural-engineer"),
        )
        for prompt, first, second in cases:
            with self.subTest(prompt=prompt):
                route = self.hook(prompt)
                self.assertEqual(route["owner_profile"], first)
                self.assertEqual([row["owner_profile"] for row in route["goal_routes"]], [first, second])
                for goal in route["goal_routes"]:
                    self.assertIn("satisfy-evidence-obligation", goal["obligation_ids"])
                    self.assertEqual("software-engineering" in goal["skills"], goal["owner_profile"] == "software-engineer")
                    self.assertTrue(goal["evidence_obligation"])
                if second == "mechanical-engineer" and first == "software-engineer":
                    self.assertIn("feature-tolerances", route["goal_routes"][1]["skills"])

    def test_software_tools_do_not_assign_physical_decisions_to_software(self):
        for prompt, role in (
            ("Determine shim thickness using the Python implementation.", "mechanical-engineer"),
            ("Calculate the supply cable voltage drop via the software model.", "electrical-engineer"),
            ("Use the Python implementation to check the structural load case.", "structural-engineer"),
            ("Calculate voltage drop with the software engineer's Python implementation.", "electrical-engineer"),
        ):
            with self.subTest(prompt=prompt):
                route = self.hook(prompt)
                self.assertEqual(route["owner_profile"], role)
                self.assertNotIn("software-engineering", route["skills"])
        change = self.hook("Review the source code for the bearing clearance calculator.")
        self.assertEqual(change["owner_profile"], "software-engineer")
        self.assertIn("software-engineering", change["skills"])

    def test_a_disabled_specialty_blocks_only_its_goal_and_recovers(self):
        prompt = "Review software architecture. Check bearing clearance on the drawing."
        cli.control(self.store, "/eng_sk_skills disable software-engineering")
        route = self.hook(prompt)
        self.assertEqual(route["owner_profile"], "mechanical-engineer")
        self.assertEqual([row["mode"] for row in route["goal_routes"]], ["blocked", "local-retrieval"])
        self.assertIn("software-engineering", route["goal_routes"][0]["reason"])
        cli.control(self.store, "/eng_sk_skills enable software-engineering")
        self.assertEqual(self.hook(prompt)["owner_profile"], "software-engineer")

    def test_owner_exclusion_and_retrieval_restriction_keep_an_independent_goal(self):
        mechanical = "Check bearing clearance on the drawing."
        software = "Review software architecture using only this supplied description."
        excluded = self.hook(f"{software} {mechanical} Do not use the software engineer.")
        self.assertEqual(excluded["owner_profile"], "mechanical-engineer")
        self.assertEqual(excluded["goal_routes"][0]["reason"], "owner-excluded-by-constraint")
        restricted = self.hook(f"{software} {mechanical} Do not search the archive.")
        self.assertEqual(restricted["owner_profile"], "software-engineer")
        self.assertEqual([row["mode"] for row in restricted["goal_routes"]], ["discussion", "blocked"])
        self.assertEqual(restricted["goal_routes"][1]["reason"], "retrieval-conflicts-with-constraint")

    def test_scoped_stop_and_unrouted_text_stay_in_the_compound_reply(self):
        prompt = ('Stop editing the draft. Review software architecture using the note "and check the load case". '
                  "Check bearing clearance on the drawing. Summarize the supplied notes.")
        route = self.hook(prompt)
        self.assertEqual([row["owner_profile"] for row in route["goal_routes"]],
                         ["software-engineer", "mechanical-engineer"])
        self.assertEqual(route["constraints"], ["Stop editing the draft"])
        self.assertEqual(route["unrouted_goals"], ["Summarize the supplied notes"])

    def test_changed_discipline_does_not_inherit_the_continuation_revision(self):
        task = dict(task_id="import", revision="R1", owner="software-engineer", scope="review the supplied source code")
        context = dict(current_task=task, prior_task=dict(task))
        restored = self.hook("Continue with the next decision.", task_context=context)
        self.assertEqual((restored["intent"], restored["owner_profile"], restored["task_revision"]),
                         ("continuation", "software-engineer", "R1"))
        changed = self.hook("Continue with the electrical design.", task_context=context)
        self.assertEqual((changed["owner_profile"], changed["task_revision"], changed["reason"]),
                         ("electrical-engineer", None, "new-discipline-in-continuation"))
        unclear = self.hook("Continue with the mechanical engineer.", task_context=context)
        self.assertEqual((unclear["mode"], unclear["reason"]), ("blocked", "continuation-target-discipline-changed"))


class ProtocolGate(Fixture):
    def ready(self, name, condition=None, *, selection=False, **changes):
        ident, _, _, (source, unit), (output, _), factor, conditions = KNOWN[name]
        (self.project / (name + ".py")).write_text(SCRIPT.format(source, output, factor))
        definition = {"selection" if selection else "prerequisites": [condition]} if condition else {}
        spec = contract(name, definition=definition, **changes)
        revision = registry.stage(self.store, spec)["revision"]
        registry.activate(self.store, spec["operation"], revision, self.store.snapshot()["active"].get(spec["operation"]),
                          "reviewer")
        return ident, dict(conditions=spec["conditions"], input={source: amount(4, unit)}), {output: 4 * factor}

    def select(self, ident, request, condition, evidence):
        search = self.run_cli("eng_sk_procedure", "find", "-", data=dict(
            goal=ident, **request, answers=[dict(condition=condition, answer=True, evidence=evidence)]))
        self.run_cli("eng_sk_procedure", "choose", search["search"], ident, "--reason", "the observation meets the condition")
        return dict(request, procedure_search=search["search"])

    def test_three_protocol_observations_allow_only_their_own_calculation(self):
        for name, condition, evidence, selection in (
            ("shim", "The flange faces are clean.", "Inspection log I7 records clean faces", False),
            ("cable", "The supply carried its specified load.", "Electrical measurement log E2 records the load", True),
            ("retry", "The import worker used the retry schedule.", "Import log S1 records the schedule", False),
        ):
            with self.subTest(name=name):
                ident, request, expected = self.ready(name, condition, selection=selection)
                request = self.select(ident, request, condition, evidence)
                reply = self.run_cli("eng_sk", "execute", ident, data=dict(request, request_id=name))
                self.assertEqual((reply["status"], reply["result"]), ("VERIFIED", expected))

    def test_missing_unknown_and_false_protocol_evidence_stay_open_or_excluded(self):
        condition = "The loaded joint remained stationary for 60 s."
        ident, request, expected = self.ready("shim", condition, timeout_s=2)
        independent, cable, cable_result = self.ready("cable")
        for number, (answer, state) in enumerate(((None, "open"), ("unknown", "open"), (False, "excluded"))):
            with self.subTest(answer=answer):
                answers = [] if answer is None else [dict(condition=condition, answer=answer, **(
                    {"question": "Did the loaded joint complete the wait?"}
                    if answer == "unknown" else {"evidence": "The reading ended during the wait"}))]
                result = self.run_cli("eng_sk_procedure", "find", "-", data=dict(goal=ident, **request, answers=answers))
                row = next(item for item in result["candidates"] if item["id"] == ident)
                self.assertEqual(row["applicability"]["state"], state)
                self.assertIn(condition, self.run_cli("eng_sk_procedure", "choose", result["search"], ident,
                                                      "--reason", "run the calculation", code=2)["reason"])
                blocked = operations.prepare(self.store, ident, dict(request, request_id=f"held-{number}"))
                self.assertEqual(blocked["status"], "BLOCKED")
                self.assertIn(condition, blocked["gap"])
                passed = self.run_cli("eng_sk", "execute", independent, data=dict(cable, request_id=f"cable-{number}"))
                self.assertEqual(passed["result"], cable_result)
        recovered = self.select(ident, request, condition, "Inspection log records 60 s at the specified load")
        result = self.run_cli("eng_sk", "execute", ident, data=dict(recovered, request_id="after-observation"))
        self.assertEqual(result["result"], expected)

    def test_unchanged_words_do_not_transfer_a_search_to_new_inputs_or_revision(self):
        condition = "The test specimen met the governing hold time."
        ident, request, _ = self.ready("shim", condition, source="Protocol edition A")
        selected = self.select(ident, request, condition, "Edition A observation A1")
        changed = operations.prepare(self.store, ident, dict(selected, input=dict(gap=amount(6, "mm")), request_id="input"))
        self.assertIn("conditions or input differ", changed["gap"])
        prepared = operations.prepare(self.store, ident, dict(selected, request_id="pending"))
        self.assertEqual(prepared["status"], "PENDING")
        self.ready("shim", condition, source="Protocol edition B")
        with self.assertRaisesRegex(ValueError, "active method revision changed"):
            operations.run(self.store, "pending", resume=True)
        stale = operations.prepare(self.store, ident, dict(selected, request_id="stale"))
        self.assertIn("selection differs from the active method revision", stale["gap"])
        recovery = self.select(ident, request, condition, "Edition B observation B1")
        result = self.run_cli("eng_sk", "execute", ident, data=dict(recovery, request_id="current"))
        self.assertEqual(result["result"], {"shim": 2.0})

    def test_null_scope_is_not_positive_evidence(self):
        ident, request, _ = self.ready("shim", conditions={"joint": None})
        result = self.run_cli("eng_sk_procedure", "find", "-", data=dict(goal=ident, **request))
        row = next(item for item in result["candidates"] if item["id"] == ident)
        self.assertEqual(row["applicability"]["state"], "open")
        blocked = operations.prepare(self.store, ident, dict(request, request_id="missing-joint"))
        self.assertEqual((blocked["status"], blocked["gap"]), ("BLOCKED", "open procedure conditions: joint"))
        with_answer = self.run_cli("eng_sk_procedure", "find", "-", data=dict(
            goal=ident, **request, answers=[dict(condition="joint = null", answer=True, evidence="The record omits the joint")]))
        refusal = self.run_cli("eng_sk_procedure", "choose", with_answer["search"], ident,
                               "--reason", "the old record is present", code=2)
        self.assertIn("open procedure conditions: joint", refusal["reason"])

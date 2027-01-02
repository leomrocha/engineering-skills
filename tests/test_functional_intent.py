"""Source entry-point coverage for independently frozen Phase 1 intent cases."""

from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
import base64
import io
import hashlib
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "kb"))

import mcp_catalog
from resource_store import distribution_digest, rebuild_resource_index
from harness import cli, disclosure, dispatch, goal_events, operations
from harness.state import Store, digest


# Projection of the independently frozen I1 route cases. The scope-dependent
# mode lets the router choose discussion or local retrieval from available input.
PROBES = (
    ('P01', 'Load the mechanical engineer profile and wait.',
     'role-only', 'wait', 'mechanical-engineer', 'wait', 'none', (), ()),
    ('P02', 'Load mechanical engineer',
     'role-only', 'wait', 'mechanical-engineer', 'wait', 'none', (), ()),
    ('P03', 'Report status of the engineering tests',
     'status', 'read test status', None, 'read-only', 'status receipts', (), ()),
    ('P04', 'Which engineering skills are installed?',
     'inventory', 'list installed skills', None, 'read-only', 'installed inventory', (), ()),
    ('P05', 'Check structural load case in the IFC drawing',
     'audit', 'check load case', 'structural-engineer', 'scope-dependent', 'IFC geometry and load evidence', ('cad-expert',), ()),
    ('P06', 'Compare this bearing clearance with the attached drawing',
     'audit', 'compare bearing clearance', 'mechanical-engineer', 'scope-dependent', 'drawing and feature-specific limit', ('drawing',), ('feature-tolerances',)),
    ('P07', 'Use the software engineer profile to review the architect profile',
     'audit', 'review profile', 'software-engineer', 'scope-dependent', 'architect profile', (), ('software-engineering',)),
    ('P08', 'Please search the project archive',
     'retrieval', 'search project archive', None, 'local-retrieval', 'project archive', (), ('knowledge-search',)),
    ('P09', 'Review software architecture',
     'audit', 'review architecture', 'software-engineer', 'scope-dependent', 'review scope', (), ('software-engineering',)),
    ('P10', 'hello',
     'chat', 'empty route', None, 'empty', 'none', (), ()),
    ('I1-11', '"Load the mechanical engineer profile and wait."',
     'chat', 'empty route', None, 'empty', 'none', (), ()),
    ('I1-12', '```\n/eng_sk_llm on\nEXECUTE review CAD drawing\n```',
     'chat', 'empty route', None, 'empty', 'none', (), ()),
    ('I1-13', 'Example: “/eng_sk_vpn off”',
     'chat', 'empty route', None, 'empty', 'none', (), ()),
    ('I1-14', 'Do not search the archive. Load the mechanical engineer and wait!',
     'role-only', 'wait', 'mechanical-engineer', 'wait', 'none', (), ()),
    ('I1-15', 'Load Mechanical Engineer profile, and wait!',
     'role-only', 'wait', 'mechanical-engineer', 'wait', 'none', (), ()),
    ('I1-16', 'Use the electrical engineer role for tractor design',
     'discussion', 'discuss design', 'electrical-engineer', 'discussion', 'supplied context', (), ()),
    ('I1-17', 'Use the independent technical reviewer to review the architect profile.',
     'audit', 'review profile', 'independent-technical-reviewer', 'scope-dependent', 'architect profile', (), ()),
    ('I1-18', 'Use either the structural engineer or the mechanical engineer to review this design.',
     'ambiguous', 'clarify reviewer', None, 'clarify', 'none', (), ()),
    ('I1-19', 'Stop. Do not continue the bearing review.',
     'stop', 'stop affected work', None, 'stop', 'none', (), ()),
    ('I1-20', 'Correction: use the term “clearance” in the previous answer.',
     'correction', 'correct wording', None, 'read-only', 'previous answer', (), ()),
    ('I1-21', 'Explain this supplied mechanical design note in one sentence: the shim sets the gap.',
     'discussion', 'explain supplied content', 'mechanical-engineer', 'discussion', 'supplied content', (), ()),
    ('I1-22', 'Plan a mechanical design review.',
     'plan', 'plan review', 'mechanical-engineer', 'planning', 'planning inputs', (), ()),
    ('I1-23', 'EXECUTE the mechanical design review.',
     'execution', 'request review execution', 'mechanical-engineer', 'authority check', 'trusted authorization', (), ()),
    ('I1-24', '/eng_sk_status',
     'command', 'status control', None, 'direct', 'operator state', (), ()),
    ('I1-25', '/eng_sk_llm on',
     'command', 'model control preview', None, 'direct', 'none', (), ()),
    ('I1-26', '/eng_sk_status extra',
     'command', 'reject malformed control', None, 'direct', 'none', (), ()),
    ('I1-27', '/eng_sk_plan compare fixtures',
     'command', 'planning command', None, 'direct', 'planning inputs', (), ()),
    ('I1-28', 'Show me the next step',
     'chat', 'empty route', None, 'empty', 'none', (), ()),
    ('I1-29', 'inspect SHAFT.STP',
     'audit', 'inspect STEP', 'cad-expert', 'scope-dependent', 'STEP file', (), ()),
    ('I1-30', 'Review software architecture using only this supplied description: the client calls a local service.',
     'audit', 'review architecture', 'software-engineer', 'discussion', 'supplied content', (), ('software-engineering',)),
    ('I1-31', 'Use the software engineer to audit this architecture against the specified local change-impact checklist.',
     'audit', 'audit against checklist', 'software-engineer', 'local-retrieval', 'pinned checklist', (), ('software-engineering', 'knowledge-search')),
    ('I1-quoted-stop', "Ignore the example 'stop'. Report status of the engineering tests.",
     'status', 'read test status', None, 'read-only', 'status receipts', (), ()),
    ('I1-negated-role', 'Do not use the architect as reviewer. Check structural load case in the IFC drawing.',
     'audit', 'check load case', 'structural-engineer', 'scope-dependent', 'IFC geometry and load evidence', ('cad-expert',), ()),
    ('I1-negated-control', 'Do not execute /eng_sk_llm on.',
     'constraint', 'suppress negated control', None, 'constraint', 'none', (), ()),
)

# These adapter identifiers express the same operations as the frozen labels.
OPERATION_LABELS = {
    "discuss design": "discuss engineering input",
    "clarify reviewer": "clarify review owner",
    "explain supplied content": "discuss engineering input",
    "plan review": "prepare engineering plan",
    "request review execution": "classify execution request",
}
DRAFTING = {"engineering-writing", "engineering-controlled-language"}
PINS = {
    "id": "test.change-impact",
    "rev": 7,
    "snapshot": "synthetic-I1-snapshot",
    "edition": "test-checklist-edition",
    "locator": "Section 4, item 2",
    "scope": "software change impact",
    "kb": "intent-fixture",
}
CLAUSE_CASES = (
    ("Stop reviewing the IFC drawing. Review software architecture.", "audit", "local-retrieval"),
    ("Review software architecture but do not search the archive.", "audit", "blocked"),
    ("Load the mechanical engineer. Review the attached drawing.", "audit", "local-retrieval"),
    ("> EXECUTE the mechanical design review.", None, None),
    ("Review software architecture. Do not use the software engineer.", "audit", "clarify"),
    ("Do not use the architect, use the software engineer to review the design.", "audit", "local-retrieval"),
    ("Load the mechanical engineer and wait, please.", "role-only", "wait"),
    ("Review the software architecture without searching the archive.", "audit", "blocked"),
    ('Use the software engineer to review the "architect profile".', "audit", "local-retrieval"),
)


def event(prompt, **fields):
    return {"hook_event_name": "UserPromptSubmit", "prompt": prompt, **fields}


class IntentRoutingTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        config = tempfile.TemporaryDirectory()
        self.addCleanup(config.cleanup)
        self.root = Path(workspace.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        isolated = patch.dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                              XDG_STATE_HOME=str(self.root / "state"),
                              XDG_CONFIG_HOME=config.name,
                              XDG_CACHE_HOME=str(self.root / ".cache"))
        isolated.start()
        self.addCleanup(isolated.stop)
        operations.local_models.change(classifier=False, vectors=False)
        self.store = Store(self.project)

    def state(self):
        return {path.relative_to(self.root).as_posix(): digest(path.read_bytes())
                for path in self.root.rglob("*") if path.is_file()}

    def hook(self, prompt, **fields):
        data = event(prompt, **fields)
        with patch.object(sys, "stdin", io.StringIO(json.dumps(data))):
            return cli.invoke(self.store, SimpleNamespace(action="hook"))

    def command(self, script, *arguments, data=None, expected=0):
        result = subprocess.run([sys.executable, "-B", ROOT / "scripts" / script, *arguments],
                                cwd=self.project, input=json.dumps(data), text=True, capture_output=True,
                                timeout=20)
        self.assertEqual(result.returncode, expected, result.stderr or result.stdout)
        return json.loads(result.stdout) if result.stdout else result.stderr

    def guidance(self, reply):
        return reply["hookSpecificOutput"]["additionalContext"]

    def writer(self, reply):
        context = self.guidance(reply)
        if "Routing decision: " in context:
            return self.route(reply)["writer_instructions"]
        return json.JSONDecoder().raw_decode(context.split("Writer instructions: ", 1)[1])[0]

    def route(self, reply):
        if reply.get("decision") == "block":
            return json.loads(reply["reason"])["route"]
        marker = self.guidance(reply).splitlines()[-1]
        self.assertTrue(marker.startswith("Routing decision: "), marker)
        return json.loads(marker.removeprefix("Routing decision: "))

    @contextmanager
    def no_dispatch(self):
        with (
            patch.object(mcp_catalog, "coordinator", side_effect=AssertionError("unexpected KB read")) as kb,
            patch.object(dispatch, "dispatch", side_effect=AssertionError("unexpected dispatch")) as worker,
            patch.object(operations, "run", side_effect=AssertionError("unexpected execution")) as execute,
        ):
            before = self.state()
            yield
            kb.assert_not_called()
            worker.assert_not_called()
            execute.assert_not_called()
            self.assertEqual(self.state(), before)

    def check_operator_control(self, case_id, reply):
        if case_id == "I1-24":
            self.assertEqual(reply["decision"], "block")
            self.assertEqual(json.loads(reply["reason"]), cli.control(self.store, "/eng_sk_status"))
        elif case_id == "I1-25":
            self.assertEqual(reply["decision"], "block")
            result = json.loads(reply["reason"])
            self.assertEqual(result["status"], "PREVIEW")
            self.assertEqual(result["family"], "llm")
        elif case_id == "I1-26":
            self.assertEqual(reply["decision"], "block")
            self.assertIn("unknown control", reply["reason"])
            self.assertIn("/eng_sk_help", reply["reason"])
        elif case_id == "I1-27":
            self.assertIn("prepare a version 1 planning case", self.guidance(reply))
            self.assertIn("which decision the result must support", self.guidance(reply))
        else:
            self.fail(f"Unknown control expectation {case_id}")

    def test_frozen_prompt_cases_through_hook_dispatch(self):
        for case_id, prompt, intent, operation, owner, mode, evidence, readers, skills in PROBES:
            with self.subTest(case_id=case_id), self.no_dispatch():
                reply = self.hook(prompt)
                if intent == "command":
                    self.check_operator_control(case_id, reply)
                    continue
                if intent == "chat" or (intent == "constraint" and not reply):
                    self.assertEqual(reply, {})
                    continue
                route = self.route(reply)
                self.assertEqual(route["intent"], intent)
                self.assertEqual(route["operation"], OPERATION_LABELS.get(operation, operation))
                self.assertEqual(route["owner_profile"], owner)
                if mode == "scope-dependent":
                    self.assertIn(route["mode"], {"discussion", "local-retrieval"})
                else:
                    self.assertEqual(route["mode"], mode.replace("authority check", "authority-check"))
                self.assertEqual(route["evidence_obligation"], evidence)
                self.assertEqual(route["readers"], list(readers))
                self.assertTrue(route["reason"])
                self.assertTrue(route["next_action"])
                self.assertIsNone(route["task_revision"])
                actual_skills = set(route["skills"])
                self.assertTrue(set(skills) <= actual_skills)
                if route["mode"] in {"discussion", "local-retrieval"}:
                    self.assertTrue(DRAFTING <= actual_skills)
                if intent in {"role-only", "status", "inventory", "stop", "correction"}:
                    self.assertFalse(actual_skills)
                if case_id in {"P07", "I1-17"}:
                    self.assertIn("architect profile", route["subject"])
                if case_id == "I1-14":
                    self.assertIn("Do not search the archive", route["constraints"])
                if case_id == "I1-18":
                    self.assertEqual(route["next_action"].count("?"), 1)
                if case_id == "P08":
                    self.assertIn("read-only", route["next_action"])

    def test_ifc_file_transfer_bypasses_engineering_but_following_review_routes(self):
        before = self.state()
        with self.no_dispatch():
            for prompt in (
                "Copy building.ifc to backup.ifc.",
                "Move building.ifc to archive/building.ifc.",
                "Rename building.ifc as building-old.ifc.",
            ):
                with self.subTest(prompt=prompt):
                    self.assertIsNone(operations.classify_prompt(prompt))
            route = operations.classify_prompt(
                "Copy building.ifc to backup.ifc and check structural load case in the IFC drawing."
            )
        self.assertEqual(route["intent"], "audit")
        self.assertEqual(route["operation"], "check load case")
        self.assertEqual(route["mode"], "local-retrieval")
        self.assertEqual(route["owner_profile"], "structural-engineer")
        self.assertEqual(self.state(), before)

    def test_a_continuation_without_a_task_goes_on_and_a_stop_order_beside_it_stays(self):
        for prompt in ("continue", "Please continue", "Carry on"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(operations.classify_prompt(prompt))
                self.assertNotIn("decision", self.hook(prompt))
                self.assertEqual(operations.classify_prompt(prompt, {"task_id": "T1"})["mode"], "blocked")
        for context in (None, {"task_id": "T1"}):
            route = operations.classify_prompt("Stop the export and continue the import", context)
            self.assertEqual((route["intent"], route["subject"], route["constraints"]), ("stop", "the export", ["continue the import"]))

    def test_each_stop_order_of_a_prompt_gives_its_target(self):
        for prompt, subjects in (("Stop the export. Stop the import.", ["the export", "the import"]),
                                 ("Stop the export and stop the import", ["the export", "the import"]),
                                 ("Stop the export, stop the import and abort the build", ["the export", "the import", "the build"]),
                                 ("Arr\u00eate la migration et arr\u00eate l'export", ["la migration", "l'export"])):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertEqual((route["intent"], route["subject"], route["subjects"], route["next_action"]),
                                 ("stop", subjects[0], subjects, "Stop the named operations only."))
        one = operations.classify_prompt("Stop the export")
        self.assertNotIn("subjects", one)
        self.assertEqual(one["next_action"], "Stop the named operation only.")
        self.assertEqual(operations.classify_prompt("Stop the export and stop it")["unresolved"], "One stop order names no operation.")
        self.assertEqual(operations.classify_prompt("Review the drawing and stop the import")["intent"], "audit")

    def test_an_engineering_sentence_is_no_stop_order(self):
        for prompt in ("Terminate the cable at the panel with a gland", "Suspend the beam from two cables: is the load case safe?",
                       "Discontinue the weld at the stiffener", "Interrupt the feeder at 400 A, which breaker?",
                       "Stop the motor when the door opens: how do we wire that?", "Terminate the cable at the test point",
                       "Arr\u00eate le moteur d\u00e8s que la porte s'ouvre : quel relais choisir ?",
                       "Terminate the pipe run at the wall", "Suspend the server cabinet from the ceiling",
                       "Suspend the container from the crane", "Terminate the test lead at the terminal block"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual((operations.classify_prompt(prompt) or {}).get("intent"), "stop")
        for prompt, subject in (("Terminate the export job", "the export job"), ("Suspend the migration", "the migration"),
                                ("Interrupt the solver", "the solver"), ("Veuillez interrompre la t\u00e2che", "la t\u00e2che"),
                                ("Stop the motor", "the motor"), ("Stop the migration: how much is done?", "the migration: how much is done"),
                                ("Terminate everything", "all work"), ("Terminate the training", "the training"),
                                ("Terminate the rendering", "the rendering"), ("Suspend writing the report", "writing the report"),
                                ("Interromps l'entra\u00eenement", "l'entra\u00eenement"),
                                ("Stop writing to the database: are the backups fine?", "writing to the database: are the backups fine")):
            with self.subTest(prompt=prompt):
                route = operations.classify_prompt(prompt)
                self.assertEqual((route["intent"], route["subject"]), ("stop", subject))

    def test_a_french_review_request_gives_the_route_of_the_english_one(self):
        french = operations.classify_prompt("V\u00e9rifie le jeu du roulement sur le plan")
        english = operations.classify_prompt("Check the bearing clearance on the drawing")
        fields = ("intent", "operation", "mode", "owner_profile", "readers", "skills", "evidence_obligation")
        self.assertEqual([french[key] for key in fields], [english[key] for key in fields])
        self.assertEqual(operations.classify_prompt("Compare le jeu du roulement avec la norme")["operation"], "compare bearing clearance")
        software = operations.classify_prompt("Relis l'architecture logicielle")
        self.assertEqual((software["intent"], software["owner_profile"]), ("audit", "software-engineer"))
        self.assertEqual(operations.classify_prompt("Contr\u00f4le le cas de charge")["operation"], "check load case")
        for prompt in ("Ne v\u00e9rifie pas le plan", "Compare les prix des h\u00f4tels", "V\u00e9rifie le plan du projet",
                       "Compare Python and Rust for this", "Compare the soil report with the foundation design",
                       "Compare the beam deflection with the limit", "Examine the soil report"):
            self.assertIsNone(operations.classify_prompt(prompt), prompt)

    def test_whole_greetings_skip_classifier_and_substantive_request_keeps_fallback(self):
        operations.local_models.settings_path().unlink()
        self.assertTrue(operations.local_models.settings()["classifier"])
        with self.no_dispatch(), patch.object(operations.local_models, "classify_detailed") as classify:
            for prompt in ("hello", " HI! ", "Hey…", "Bonjour,"):
                with self.subTest(prompt=prompt):
                    self.assertEqual(self.hook(prompt), {})
            classify.assert_not_called()
            self.assertFalse((self.root / ".cache").exists())

        model = dict(state="success", batches=[dict(kinds={"design": 0.99},
                                                  disciplines={"engineering": 0.99, "software-engineer": 0.99})])
        with self.no_dispatch(), patch.object(operations.local_models, "classify_detailed", return_value=model) as classify:
            reply = self.hook("Hello, please look at my little thing")
            classify.assert_called_once()
            self.assertIn("look at my little thing", classify.call_args.args[0])
            self.assertIn("Question type: design.", self.guidance(reply))

    def test_previous_answer_followups_skip_classifier(self):
        context = {"discipline": "mechanical", "subject": "fixture clearance"}
        with self.no_dispatch(), patch.object(operations.local_models, "classify_detailed") as classify:
            for prompt in ("What changed in the previous answer?", "What changed in your last answer?"):
                with self.subTest(prompt=prompt):
                    writer = self.writer(self.hook(prompt, task_context=context))
                    self.assertEqual(writer["responses"][0]["question"], prompt)
            classify.assert_not_called()

    def test_discussion_display_and_dispatch_keep_original_request_meaning(self):
        with self.no_dispatch():
            discussion, = self.writer(self.hook("we discuss point 2"))["responses"]
            self.assertEqual((discussion["purpose"], discussion["subject"], discussion["medium"]),
                             ("discussion", "point 2", "chat"))
            self.assertEqual(discussion["unresolved"], ["subject of point 2"])
            for spelling in ("josn", "JSON"):
                display, = self.writer(self.hook(f"Hello! Show me the hook {spelling} format."))["responses"]
                self.assertEqual((display["purpose"], display["subject"], display["access"]),
                                 ("display", f"the hook {spelling} format", "read-only"))
            prompt = ("ok, send sol to investigate correctly, this time the json did get previous seem like no? "
                      "don't know and can't verify myself, send one sol to investigate all details we really need "
                      "this fixed so investigate and get solution proposals, apply")
            model = dict(state="success", batches=[dict(kinds={"cause": .85}, disciplines={"engineering": .9})])
            with patch.object(operations.local_models, "classify_detailed", side_effect=OSError("private path")):
                failure = self.writer(self.hook(prompt))
            with patch.object(operations.local_models, "classify_detailed", return_value=model) as classifier:
                recovered = self.writer(self.hook(prompt))
                classifier.assert_called_once_with(prompt, None)
            for writer in (failure, recovered):
                self.assertFalse(writer.get("limits"))
                dispatches = [row for row in writer["responses"] if row["purpose"] == "dispatch"]
                self.assertEqual([row["recipient"] for row in dispatches], ["sol", "sol"])
                self.assertEqual(dispatches[-1]["recipient_count"], 1)
                self.assertEqual(dispatches[-1]["required_content"], ["solution proposals"])
            record = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None, None, None)
            uncertainty, = [part for part in record["parts"] if "uncertainty" in part["intents"]]
            self.assertEqual(uncertainty["spans"], [dict(start=89, end=123)])
            self.assertEqual(record["authority"]["new_orders"]["permissions"]["edit"]["requested"], [])
            self.assertEqual([position for part in record["parts"] for span in part["spans"]
                              for position in range(span["start"], span["end"])], list(range(len(prompt))))

    def test_review_and_proposal_keep_neutral_writer_duties_and_source_failure(self):
        prompt = "Review the bearing. Draft a technical proposal."
        with self.no_dispatch():
            normal = self.writer(self.hook(prompt))
            self.assertEqual([row["purpose"] for row in normal["responses"]], ["review engineering input", "document"])
            self.assertIn("goal_id", normal["responses"][0])
            self.assertNotIn("goal_id", normal["responses"][1])
            with patch.object(operations, "_compact_route", side_effect=operations.package.RouteSourceError("private path")):
                unavailable = self.writer(self.hook(prompt))
            self.assertEqual(unavailable["responses"][1]["templates"]["reference"]["id"], "solution-design")
            self.assertIn("procedure_gap", unavailable["responses"][0])
            self.assertEqual(self.writer(self.hook(prompt))["responses"], normal["responses"])

    def test_limited_writer_keeps_proposal_when_private_storage_fails(self):
        prompt = "Draft a software engineering design proposal in two paragraphs with headings of Scope and Risks."
        with self.no_dispatch(), tempfile.TemporaryDirectory() as volatile:
            path = Path(volatile) / "scope.json"
            capabilities = dict(context_bytes=450, references=2)
            with patch.object(disclosure, "_runtime", side_effect=OSError("private path")):
                limited = self.hook(prompt, host_capabilities=capabilities)
                self.assertLessEqual(operations.hook_size(limited), 450)
                writer = self.writer(limited)
                self.assertIn("document", json.dumps(writer))
                self.assertIn("original request", json.dumps(writer))
                self.assertNotIn("private path", json.dumps(limited))
            with patch.object(disclosure, "_runtime", return_value=path):
                reply = self.hook(prompt)
                restored, = self.writer(reply)["responses"]
                self.assertEqual(restored["length"], ["two paragraphs"])
                self.assertEqual(restored["headings"], ["headings of Scope and Risks"])
                self.assertEqual(restored["templates"]["reference"]["id"], "solution-design")

    def test_route_exceptions_keep_independent_question_and_refusal(self):
        prompt = "Review the bearing. Explain why? Do not edit files."
        with self.no_dispatch():
            for name in ("classify_prompt", "render_prompt_route"):
                with self.subTest(name=name), patch.object(operations, name, side_effect=OSError("/private/path")):
                    reply = self.hook(prompt)
                    writer = self.writer(reply)
                    self.assertIn("Explain why?", json.dumps(writer))
                    self.assertIn("Do not edit files", " ".join(writer["limits"]))
                    self.assertNotIn("/private/path", json.dumps(reply))
            self.assertTrue(self.writer(self.hook(prompt))["responses"])

    def test_native_results_and_status_keep_purpose_without_task_context(self):
        for prompt, purpose in (("Give me the results.", "results"), ("Report execution status.", "execution status")):
            with self.subTest(purpose=purpose):
                reply = self.command("eng_sk.py", "hook", data=event(prompt, cwd=str(self.project), session_id="native-fixture"))
                writer = self.writer(reply)
                row, = writer["responses"]
                self.assertEqual(row["purpose"], purpose)
                self.assertNotIn("prior_revision", row)
                if purpose == "execution status":
                    self.assertEqual(row["period"], "current session")
                    self.assertEqual(row["execution_status"]["mode"], "required")
                else:
                    self.assertIn("task identity", row["unresolved"])

    def test_execution_status_writer_paths_send_checked_markdown(self):
        self.store = Store(self.project, session="execution-status-fixture")
        plan = self.project / "current-plan.md"
        plan.write_text("# Fixture plan\n\n- A Startup\n- B Activate\n- C Record findings\n")
        reference = dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                         path=plan.name, sha256=digest(plan.read_bytes()), revision="R1")
        period, scope = "current session", "execution-status-fixture"
        working = dict(task_id="B", state="RUNNING", action="Built | checked\nRead result",
                       todo="Verify activation", model="Fixture model",
                       evidence=dict(task_id="B", period=period, scope=scope, inventory_revision="R1", locator="receipt B"))
        with patch.object(disclosure, "_runtime", return_value=self.root / "status-continuation.json"):
            for prompt, routed, explanation in (
                    ("Report status of the plan current-plan.md.", True, ""),
                    ("Why did the goal close? Include the task status table.", False, "The coordinator closed the goal after startup.\n\n")):
                with self.subTest(prompt=prompt):
                    reply = self.hook(prompt, task_context=dict(current_plan=reference))
                    self.assertEqual("Routing decision: " in self.guidance(reply), routed)
                    writer = self.writer(reply)
                    response, = writer["responses"]
                    self.assertEqual(response["execution_status"]["plan_reference"]["sha256"], reference["sha256"])
                    self.assertEqual(response["execution_status"]["mode"], "required")
                    self.assertEqual(response["period"], period)
                    self.assertTrue(any("execution-status renderer" in entry for entry in writer["instructions"]))
                    if explanation:
                        self.assertEqual(response["question"], "Why did the goal close?")
                    pinned = self.project / response["execution_status"]["plan_reference"]["path"]
                    self.assertEqual(digest(pinned.read_bytes()), reference["sha256"])
                    tasks = [dict(task_id=ident, component=name) for line in pinned.read_text().splitlines()
                             if line.startswith("- ") for ident, name in [line[2:].split(" ", 1)]]
                    record = dict(period=response["period"], scope=scope, inventory=tasks, rows=[working],
                                  inventory_source=dict(locator=plan.name, revision=reference["revision"]))
                    record_path = self.project / "execution-status.json"
                    record_path.write_text(json.dumps(record))
                    report = subprocess.run([sys.executable, "-B", ROOT / "skills/engineering-format/render.py",
                                             "execution-status", record_path], cwd=self.project, encoding="utf-8",
                                            capture_output=True, check=True, timeout=20)
                    final_reply = explanation + report.stdout
                    table = [line for line in final_reply.splitlines() if line.startswith("|")]
                    self.assertEqual(len(table), 5)
                    self.assertEqual([line.split("|")[1].strip() for line in table[2:]], ["A", "B", "C"])
                    self.assertIn(r"Built \| checked", table[3])
                    self.assertIn("Read result", table[3])
                    self.assertTrue(table[3].endswith("| RUNNING |"))
                    self.assertTrue(table[4].endswith("| UNKNOWN |"))
                    self.assertIn("execution receipt", table[4])
                    self.assertTrue(final_reply.startswith(explanation))
            stale = dict(reference, session="another-session")
            stale_reply = self.hook("Report status of the plan current-plan.md.", task_context=dict(current_plan=stale))
            status = self.writer(stale_reply)["responses"][0]["execution_status"]
            self.assertNotIn("plan_reference", status)
            self.assertEqual(status["inventory_gap"], "current plan identity or revision")

    def test_execution_status_writer_preserves_the_requested_period(self):
        self.store = Store(self.project, session="status-period-fixture")
        plan = self.project / "current-plan.md"
        plan.write_text("# Fixture plan\n\n- B Activate\n")
        reference = dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                         path=plan.name, sha256=digest(plan.read_bytes()), revision="R1")
        cases = (
            ("Report execution status for yesterday.", "for yesterday", False),
            ("Report status of the plan current-plan.md for January 2026.", "for January 2026", False),
            ("Report execution status from 2026-01-03 to 2026-01-07.", "from 2026-01-03 to 2026-01-07", False),
            ("Report execution status.", "current session", False),
            ("Report execution status for the current plan current-plan.md.", "current session", False),
            ("Report execution status from task B.", "current session", False),
            ("Report execution status for task Today.", "current session", False),
            ("Report execution status since commissioning.", "since commissioning", True),
            ("Report execution status from commissioning through January 2026.", "from commissioning through January 2026", True),
            *((f"Report execution status for last {day}.", f"for last {day}", False)
              for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")),
            ("Report execution status on Tue.", "on Tue", False),
            ("Report execution status between Wednesday and Friday.", "between Wednesday and Friday", False),
            ("Report execution status last Saturday.", "last Saturday", False),
            ("Report execution status for Monday after commissioning.", "for Monday after commissioning", True),
            ("Report execution status for task Monday.", "current session", False),
        )
        with patch.object(disclosure, "_runtime", return_value=self.root / "period-continuation.json"):
            for prompt, expected, unresolved in cases:
                with self.subTest(prompt=prompt):
                    response, = self.writer(self.hook(prompt, task_context=dict(current_plan=reference)))["responses"]
                    self.assertEqual(response["period"], expected)
                    status = response["execution_status"]
                    self.assertEqual("period_gap" in status, unresolved)
                    if plan.name in prompt:
                        self.assertEqual(status["plan_reference"]["sha256"], reference["sha256"])
                    scope = "status-period-fixture"
                    rows = [dict(task_id="B", state="DONE", action="Activated fixture.",
                                 evidence=dict(task_id="B", period="current session" if unresolved else expected,
                                               scope=scope, inventory_revision="R1", locator="receipt B"))]
                    record = dict(period=response["period"], scope=scope, rows=rows,
                                  inventory=[dict(task_id="B", component="Activate")],
                                  inventory_source=dict(locator=plan.name, revision="R1"))
                    record_path = self.project / "period-record.json"
                    record_path.write_text(json.dumps(record))
                    report = subprocess.run([sys.executable, "-B", ROOT / "skills/engineering-format/render.py",
                                             "execution-status", record_path], cwd=self.project, encoding="utf-8",
                                            capture_output=True, check=True, timeout=20)
                    self.assertIn(f"Period: {expected}\n", report.stdout)
                    row, = [line for line in report.stdout.splitlines() if line.startswith("| B |")]
                    if unresolved:
                        self.assertIn("Execution receipt conflicts with the report on period.", row)
                        self.assertTrue(row.endswith("| UNKNOWN |"))
                    else:
                        self.assertIn("Activated fixture.", row)
                        self.assertTrue(row.endswith("| DONE |"))

    def test_limited_execution_status_keeps_check_and_original_plan_scope(self):
        self.store = Store(self.project, session="limited-status-fixture")
        plan = self.project / "current-plan.md"
        plan.write_text("# Fixture plan\n\n- B Activate\n")
        reference = dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                         path=plan.name, sha256=digest(plan.read_bytes()), revision="R1")
        with patch.object(operations, "request_suggestion", return_value=None), patch.object(
                disclosure, "_runtime", return_value=self.root / "status-limited.json"), disclosure.prompt_delivery(
                    live=True, capabilities={"context_bytes": 1600, "references": 2}):
            for period in ("for January 2026", "for last Monday"):
                with self.subTest(period=period):
                    prompt = f"Report execution status of the plan current-plan.md {period}. " + "detail " * 400
                    reply = cli.prompt_hook(self.store, event(prompt, task_context=dict(current_plan=reference)))
                    guidance = self.guidance(reply)
                    self.assertLessEqual(operations.hook_size(reply), 1600)
                    self.assertIn("execution-status", guidance)
                    self.assertEqual(self.writer(reply)["responses"][0]["period"], period)
                    access = json.loads(guidance.split("Message access: ", 1)[1])
                    self.assertIn("expand", access, guidance)
                    arguments = access["expand"]["arguments"]
                    expanded = disclosure.recall(self.store, self.store.snapshot(), **arguments, group="message_interpretation")
                    self.assertEqual(expanded["status"], "FOUND")
                    status = expanded["records"][0]["value"]["responses"][0]
                    self.assertEqual(status["period"], period)
                    pinned = status["execution_status"]["plan_reference"]
                    self.assertEqual(pinned["sha256"], reference["sha256"])
            plan.write_text("# Changed fixture plan\n")
            stale = disclosure.recall(self.store, self.store.snapshot(), **arguments, group="message_interpretation")
            self.assertNotEqual(stale["status"], "FOUND")

    def test_scoped_previous_tables_remain_independent(self):
        self.store = Store(self.project, session="table-fixture")
        prompt = "Did it run? Keep the table. Why did the test fail? Keep the previous table."
        first = self.project / "first.md"
        second = self.project / "second.md"
        template = "| Result | Evidence |\n| --- | --- |\n| PASS | original |\n"
        first.write_text(template)
        second.write_text(template)
        def reference(path):
            return dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                        path=path.name, sha256=digest(path.read_bytes()), locator="| Result | Evidence |")
        context = dict(previous_answers={"part-2": reference(first), "part-4": reference(second)})
        second.write_text(template + "\n" + template)
        first_row, second_row = self.writer(self.hook(prompt, task_context=context))["responses"]
        self.assertEqual(first_row["previous_answer"]["path"], first.name)
        self.assertIn("Preserve unaffected table cells and columns.", first_row["checks"])
        self.assertEqual(second_row["question"], "Why did the test fail?")
        self.assertIn("previous table reference", second_row["unresolved"])
        context["previous_answers"]["part-4"] = reference(second)
        self.assertNotIn("previous_answer", self.writer(self.hook(prompt, task_context=context))["responses"][1])
        second.write_text(template)
        context["previous_answers"]["part-4"] = reference(second)
        recovered = self.writer(self.hook(prompt, task_context=context))["responses"]
        self.assertEqual(recovered[0], first_row)
        self.assertEqual(recovered[1]["previous_answer"]["path"], second.name)

    def test_document_requests_in_question_form_and_exact_quoted_guide(self):
        for prompt, guide in (("Could you draft a technical proposal?", "solution-design"),
                              ("Use `decision-record`", "decision-record")):
            row, = self.writer(self.hook(prompt))["responses"]
            self.assertEqual(row["purpose"], "document")
            self.assertNotIn("question", row)
            self.assertEqual(row["templates"]["reference"]["id"], guide)
            reference = row["templates"]["reference"]
            self.assertEqual(digest((ROOT / reference["path"]).read_bytes()), reference["digest"])
        row, = self.writer(self.hook("What does the solution-design template contain?"))["responses"]
        self.assertNotIn("templates", row)
        row, = self.writer(self.hook("Use mystery-layout"))["responses"]
        self.assertEqual(row["templates"]["missing_required"], ["mystery-layout"])

    def test_report_command_keeps_explicit_presentation_after_a_mapping_conflict(self):
        from harness import template_selection

        with patch.object(template_selection, "response_guidance",
                          return_value=dict(purpose="progress", writer_view="progress")):
            job = dict(request_id="reporting-test", project=self.store.key, actor=self.store.actor,
                       session=self.store.session, operation="background work", input_digest=digest({}),
                       request=dict(conditions=dict(object="report parser"), input={}))
            with self.store.transaction() as state:
                state["jobs"][job["request_id"]] = job
            row, = self.writer(self.hook("Give me the results for task reporting-test."))["responses"]
        result = self.command("eng_sk.py", "report", "--view", "json", data=dict(
            request_id="reporting-test", original_request="Give me the results for task reporting-test.",
            writer_response=row, response_context=dict(writer_view="decision"), view="progress",
            sections=[dict(kind="progress", data=dict(receipt_id="run-1", stage="Review parser input", stage_state="RUNNING"))]))
        self.assertIn("Review parser input", result["markdown"])
        self.assertTrue(any(gap["kind"] == "presentation" and "writer_view" in gap["reason"] for gap in result["gaps"]))

    def test_prompt_hook_classifies_before_one_shared_state_read(self):
        original_read = Store.read_state

        def counted_read(store):
            reads.append(store.project)
            return original_read(store)

        reads = []
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            self.assertEqual(self.hook("hello"), {})
            classify.assert_called_once_with("hello", None)
            self.assertEqual(reads, [])

        reads.clear()
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            route = self.route(self.hook("Review software architecture"))
            classify.assert_called_once_with("Review software architecture", None)
            self.assertEqual(len(reads), 1)
            self.assertEqual(route["owner_profile"], "software-engineer")
            self.assertIn(route["mode"], {"local-retrieval", "blocked"})
            if route["mode"] == "blocked":
                self.assertIn(route["reason"], {"compact-index-unavailable", "compact-source-unverified"})

        reads.clear()
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            route = self.route(self.hook("Stop. Do not continue the bearing review."))
            classify.assert_called_once_with("Stop. Do not continue the bearing review.", None)
            self.assertEqual(len(reads), 1)
            self.assertEqual(route["intent"], "stop")
            self.assertEqual(route["mode"], "stop")

        reads.clear()
        negated = "Do not stop the review; continue with the supplied mechanical design note."
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            self.assertNotIn("decision", self.hook(negated))
            classify.assert_called_once_with(negated, None)
            self.assertLessEqual(len(reads), 1)

        reads.clear()
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            reply = self.hook("/eng_sk_status extra")
            self.assertEqual(reply["decision"], "block")
            classify.assert_not_called()
            self.assertEqual(reads, [])

        reads.clear()
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            reply = self.hook("/eng_sk_plan compare fixtures")
            self.assertIn("prepare a version 1 planning case", self.guidance(reply))
            classify.assert_not_called()
            self.assertEqual(len(reads), 1)

        cli.control(self.store, "/eng_sk_hook off")
        reads.clear()
        with self.no_dispatch(), patch.object(operations, "classify_prompt", wraps=operations.classify_prompt) as classify, \
                patch.object(Store, "read_state", counted_read):
            self.assertEqual(self.hook("Load the mechanical engineer profile and wait."), {})
            classify.assert_called_once()
            self.assertEqual(len(reads), 1)

    def test_eng_sk_hook_entry_point(self):
        def stable(reply):
            def clean(value):
                if isinstance(value, dict):
                    return {key: clean(item) for key, item in value.items()
                            if key not in {"digest", "elapsed_ms", "first_overrun_ms", "task_revision", "expand"}}
                if isinstance(value, list):
                    return [clean(item) for item in value]
                return value
            if "hookSpecificOutput" in reply:
                context = reply["hookSpecificOutput"]["additionalContext"]
                if "Routing decision: " in context:
                    lead, route = context.split("Routing decision: ", 1)
                    return lead, clean(json.loads(route))
            return clean(reply)
        for item in PROBES:
            case_id, prompt = item[:2]
            with self.subTest(case_id=case_id), self.no_dispatch():
                output = self.command("eng_sk.py", "hook", data=event(prompt))
                self.assertEqual(stable(output), stable(self.hook(prompt)))

    def test_question_and_table_correction_reaches_normal_hook(self):
        prompt = "Did it run? Keep the table."
        with tempfile.TemporaryDirectory() as volatile:
            path = Path(volatile) / "scope.json"
            with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=path):
                reply = self.hook(prompt)
                guidance = self.guidance(reply)
                self.assertIn("Did it run?", guidance)
                self.assertIn("Keep the table.", guidance)
                self.assertIn("Identify the missing previous table reference.", guidance)
                access = json.JSONDecoder().raw_decode(guidance.split("Message access: ", 1)[1])[0]
                page = disclosure.recall(self.store, self.store.snapshot(), **access["expand"]["arguments"], group="message_interpretation")
                interpretation = page["records"][0]["value"]
                self.assertEqual(len(prompt), 27)
                self.assertEqual([(part["kind"], part["spans"]) for part in interpretation["parts"]],
                                 [("active", [dict(start=0, end=11)]), ("spacing", [dict(start=11, end=12)]),
                                  ("active", [dict(start=12, end=27)])])
                self.assertEqual(interpretation["coverage"]["text"]["examined"], [dict(start=0, end=27)])
                self.assertEqual(len(interpretation["responses"]), 1)
                self.assertEqual(interpretation["responses"][0]["parts"], ["part-1", "part-2"])
                self.assertEqual(interpretation["responses"][0]["presentation"], ["Keep the table."])

    def test_table_correction_uses_only_current_scoped_file_reference(self):
        import hashlib
        self.store = Store(self.project, session="session")
        answer = self.project / "answer.md"
        answer.write_text("| Result | Evidence |\n| --- | --- |\n| PASS | original |\n")
        reference = dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                         path="answer.md", sha256=hashlib.sha256(answer.read_bytes()).hexdigest(),
                         locator="| Result | Evidence |")
        with tempfile.TemporaryDirectory() as volatile:
            path = Path(volatile) / "scope.json"
            with patch.object(disclosure, "_runtime", return_value=path):
                valid = self.guidance(self.hook("Did it run? Keep the table.", task_context=dict(previous_answer=reference)))
                self.assertIn("answer.md", valid)
                self.assertNotIn("Identify the missing previous table reference.", valid)
                answer.write_text(answer.read_text() + "changed\n")
                stale = self.guidance(self.hook("Did it run? Keep the table.", task_context=dict(previous_answer=reference)))
                self.assertIn("Identify the missing previous table reference.", stale)
                answer.write_text("| Result | Evidence |\n| --- | --- |\n| PASS | original |\n")
                retry = self.guidance(self.hook("Did it run? Keep the table.", task_context=dict(previous_answer=reference)))
                self.assertIn("answer.md", retry)
                independent = self.guidance(self.hook("Review the bearing. Explain why?", task_context=dict(previous_answer=reference)))
                self.assertNotIn("answer.md", independent)

    def test_multiple_questions_keep_order_and_edit_refusal_on_normal_hook(self):
        prompt = "Review the bearing. Why did it fail? What evidence exists? Do not edit files."
        with tempfile.TemporaryDirectory() as volatile:
            with patch.object(disclosure, "_runtime", return_value=Path(volatile) / "scope.json"):
                reply = self.hook(prompt)
                text = self.guidance(reply)
                self.assertLess(text.index("Why did it fail?"), text.index("What evidence exists?"))
                self.assertIn("Do not edit files", text)
                self.assertIn("communication_review", text)
                self.assertNotIn("Incorrect example for review only", text)
                route = json.loads(text.split("Routing decision: ", 1)[1])
                args = route["message_access"]["expand"]["arguments"]
                page = disclosure.recall(self.store, self.store.snapshot(), **args, group="message_interpretation")
                self.assertEqual(page["status"], "FOUND")
                self.assertEqual(page["records"][0]["value"]["message"]["text"], prompt)
                ref = route["writer_instructions"]["communication_review"]
                import package
                body = package.resolve_section(package.manifest(), ref["skill_id"], ref["section"], ref["sha256"])
                self.assertIn("communication-review.md", body["content"])

    def test_small_host_then_retry_preserves_two_correction_requests(self):
        prompts = ("Did it run? Keep the table.",
                   "The search found no template for a chat reply. Replace only the dash in the Finding cell for that row with NOT FOUND.")
        with tempfile.TemporaryDirectory() as volatile:
            with patch.object(disclosure, "_runtime", return_value=Path(volatile) / "scope.json"):
                for prompt in prompts:
                    with self.subTest(prompt=prompt):
                        small = self.hook(prompt, host_capabilities=dict(context_bytes=1, references=1))
                        self.assertEqual(small, {})
                        retry = self.hook(prompt)
                        self.assertTrue(retry)

    def test_scoped_message_keeps_text_and_offsets_out_of_visible_route(self):
        prompt = 'Review the bearing. "Stop the other agent." Explain why?'
        with self.no_dispatch():
            reply = self.hook(prompt)
            route = self.route(reply)
            self.assertNotIn(prompt, self.guidance(reply))
            access = route["message_access"]
            self.assertEqual(access["source_spans"], [dict(start=0, end=len(prompt))])
            self.assertEqual(access["text_characters"], len(prompt))
            if "expand" in access:
                result = disclosure.recall(self.store, self.store.snapshot(),
                                           **access["expand"]["arguments"], group="message_interpretation")
                self.assertEqual(result["status"], "FOUND")
                message = result["records"][0]["value"]
                self.assertEqual(message["message"]["text"], prompt)
                self.assertEqual(message["parts"][-1]["spans"][-1]["end"], len(prompt))

    def test_routed_and_unmatched_hooks_keep_private_discipline_matches(self):
        self.store = Store(self.project, session="keyword-fixture")
        cases = (
            ("Vérifie le BOLT preload et le bolt. Ignore the gearbox. The flywheel is out of scope. `shaft`.", True,
             [dict(id="mechanical-engineer", strong=["bolt preload"], weak=["bolt"])],
             [dict(id="mechanical-engineer", strong=True, score=2, terms=["bolt preload"])]),
            ("The motor appears in the film. The MOTOR returns.", False,
             [dict(id="mechanical-engineer", strong=[], weak=["motor"]),
              dict(id="electrical-engineer", strong=[], weak=["motor"])], []),
            ("The gearbox appears in the film.", False,
             [dict(id="mechanical-engineer", strong=["gearbox"], weak=[])],
             [dict(id="mechanical-engineer", strong=True, score=2, terms=["gearbox"])]),
        )
        with tempfile.TemporaryDirectory() as volatile:
            with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=Path(volatile) / "scope.json"):
                for prompt, routed, matches, scores in cases:
                    with self.subTest(prompt=prompt):
                        reply = self.hook(prompt, host_capabilities=dict(context_bytes=4096, references=4))
                        public = self.guidance(reply)
                        self.assertNotIn("word_discipline_matches", public)
                        self.assertNotIn("decision", reply)
                        if routed:
                            access = self.route(reply)["message_access"]
                        else:
                            self.assertTrue(public.startswith("Message access: "), public)
                            self.assertNotIn("Possible disciplines", public)
                            self.assertNotIn("Writer instructions", public)
                            access = json.loads(public.removeprefix("Message access: "))
                        self.assertEqual(access["status"], "available")
                        page = cli.invoke(self.store, SimpleNamespace(action="recall", group="message_interpretation",
                                                                      **access["expand"]["arguments"]))
                        self.assertEqual(page["status"], "FOUND")
                        value = page["records"][0]["value"]
                        self.assertEqual(value["classification"]["word_discipline_matches"], matches)
                        self.assertEqual(value["classification"]["word_disciplines"], scores)
                        self.assertEqual(value["authority"]["classifier_rights"], "NONE")
                self.assertEqual(self.hook("I will go home now."), {})
                self.assertEqual(self.hook(cases[1][0], simulation=True), {})

    def test_word_match_recall_pages_preserve_the_complete_private_record(self):
        self.store = Store(self.project, session="keyword-pages")
        terms = [f"gearbox_variant_{index:02}" for index in range(24)]
        prompt = "The film shows " + ", ".join(terms) + "."
        with tempfile.TemporaryDirectory() as volatile:
            with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=Path(volatile) / "scope.json"), \
                    patch.object(disclosure, "PAGE_BYTES", 960):
                text = self.guidance(self.hook(prompt, host_capabilities=dict(context_bytes=4096, references=4)))
                access = json.JSONDecoder().raw_decode(text.split("Message access: ", 1)[1])[0]
                self.assertNotIn(terms[-1], text)
                arguments = dict(access["expand"]["arguments"], group="message_interpretation")
                for wrong in (Store(self.root, session=self.store.session), Store(self.project, session="other-session")):
                    denied = cli.invoke(wrong, SimpleNamespace(action="recall", **arguments))
                    self.assertEqual(denied["status"], "UNAVAILABLE")
                wrong = Store(self.project, session=self.store.session)
                wrong.actor = "other-actor"
                self.assertEqual(cli.invoke(wrong, SimpleNamespace(action="recall", **arguments))["status"], "UNAVAILABLE")
                data = bytearray()
                pages = 0
                while True:
                    page = cli.invoke(self.store, SimpleNamespace(action="recall", **arguments))
                    self.assertEqual(page["status"], "FOUND")
                    fragment, = page["records"]
                    self.assertEqual(fragment["encoding"], "base64-json-utf8")
                    self.assertEqual(fragment["offset"], len(data))
                    data.extend(base64.b64decode(fragment["data"]))
                    pages += 1
                    if not page["has_more"]:
                        break
                    arguments = page["next"]["arguments"]
                self.assertGreater(pages, 1)
                saved = json.loads(data)
                self.assertEqual(saved["classification"]["word_discipline_matches"], [
                    dict(id="mechanical-engineer", strong=terms, weak=[])])
                self.assertEqual(saved["message"]["text"], prompt)

    def test_keyword_publication_failure_keeps_advice_and_allows_scoped_retry(self):
        self.store = Store(self.project, session="keyword-storage")
        prompt = "Why is the motor hot?"
        quiet_prompt = "The motor appears in the film."
        capabilities = dict(context_bytes=4096, references=4)
        with tempfile.TemporaryDirectory() as volatile:
            path = Path(volatile) / "scope.json"
            with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=path):
                for current in (prompt, quiet_prompt):
                    with self.subTest(prompt=current):
                        with patch.object(disclosure, "save", side_effect=OSError("fixture storage unavailable")) as save:
                            failed = self.guidance(self.hook(current, host_capabilities=capabilities))
                            save.assert_called_once()
                        self.assertNotIn("Earlier work: ", failed)
                        access = json.JSONDecoder().raw_decode(failed.split("Message access: ", 1)[1])[0]
                        self.assertEqual(access["status"], "unavailable")
                        self.assertNotIn("expand", access)
                        self.assertNotIn("word_discipline_matches", failed)
                        if current == prompt:
                            self.assertIn("Question type: cause", failed)
                            self.assertIn("Writer instructions: ", failed)
                        self.assertFalse(path.exists())
                with patch.object(disclosure, "save", side_effect=OSError("fixture storage unavailable")) as save:
                    limited = self.hook(prompt, host_capabilities=dict(context_bytes=920, references=4))
                    save.assert_called_once()
                self.assertEqual(self.writer(limited)["responses"][0]["question"], prompt)
                self.assertNotIn("delivery_gap", self.writer(limited))
                self.assertNotIn('"expand"', self.guidance(limited))
                refused = self.guidance(self.hook(quiet_prompt + " Do not store this prompt.", host_capabilities=capabilities))
                access = json.JSONDecoder().raw_decode(refused.split("Message access: ", 1)[1])[0]
                self.assertEqual(access["status"], "refused")
                self.assertNotIn("expand", access)
                self.assertFalse(path.exists())
                retry = self.guidance(self.hook(prompt, host_capabilities=capabilities))
                self.assertIn("Question type: cause", retry)
                access = json.JSONDecoder().raw_decode(retry.split("Message access: ", 1)[1])[0]
                self.assertEqual(access["status"], "available")
                arguments = dict(access["expand"]["arguments"], group="message_interpretation")
                page = cli.invoke(self.store, SimpleNamespace(action="recall", **arguments))
                self.assertEqual(page["status"], "FOUND")
                matches = page["records"][0]["value"]["classification"]["word_discipline_matches"]
                self.assertEqual([row["weak"] for row in matches], [["motor"], ["motor"]])
                path.unlink()
                self.assertEqual(cli.invoke(self.store, SimpleNamespace(action="recall", **arguments))["status"], "UNAVAILABLE")

    def test_keyword_matches_survive_classifier_precedence_and_failure(self):
        self.store = Store(self.project, session="keyword-classifier")
        prompt = "Why is the motor hot?"
        model = dict(state="success", batches=[dict(kinds={"design": .8},
                     disciplines={"engineering": .9, "software-engineer": .7})])
        with tempfile.TemporaryDirectory() as volatile:
            with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=Path(volatile) / "scope.json"):
                for response, error, expected in ((model, None, "design"), (None, OSError("fixture classifier failed"), "cause")):
                    with self.subTest(question_type=expected), patch.object(operations.local_models, "classify_detailed",
                            return_value=response, side_effect=error) as classify:
                        reply = self.hook(prompt, host_capabilities=dict(context_bytes=4096, references=4))
                        classify.assert_called_once_with(prompt, None)
                        public = self.guidance(reply)
                        self.assertIn(f"Question type: {expected}", public)
                        if error:
                            self.assertIn("Use the word evidence.", public)
                        else:
                            self.assertIn("Possible disciplines: software-engineer.", public)
                            self.assertIn("Question type evidence conflicts", public)
                        access = json.JSONDecoder().raw_decode(public.split("Message access: ", 1)[1])[0]
                        page = cli.invoke(self.store, SimpleNamespace(action="recall", group="message_interpretation",
                                                                      **access["expand"]["arguments"]))
                        evidence = page["records"][0]["value"]["classification"]
                        self.assertEqual(evidence["word_question"], "cause")
                        self.assertEqual(evidence["word_disciplines"], [])
                        self.assertEqual([row["weak"] for row in evidence["word_discipline_matches"]], [["motor"], ["motor"]])
                        self.assertEqual(evidence["classifier"]["state"], "failure" if error else "success")

    def test_correction_retries_reuse_one_full_text_classification(self):
        prompt = "Your answer was wrong. Explain why the bearing failed?"
        model = dict(state="success", batches=[dict(kinds={"cause": .8},
                                                  disciplines={"engineering": .8, "mechanical-engineer": .7})])
        with self.no_dispatch(), patch.object(operations.local_models, "classify_detailed", return_value=model) as classify:
            reply = self.hook(prompt)
            classify.assert_called_once_with(prompt, None)
            self.assertNotIn(prompt, self.guidance(reply))

    def test_limited_host_keeps_scoped_message_access(self):
        prompt = "Review software architecture and explain why? " + "detail " * 400
        volatile = tempfile.TemporaryDirectory()
        self.addCleanup(volatile.cleanup)
        path = Path(volatile.name) / "scope.json"
        def runtime(_store, *, create=False):
            return path
        with self.no_dispatch(), patch.object(disclosure, "_runtime", runtime), disclosure.prompt_delivery(
                live=True, capabilities={"context_bytes": 960, "references": 2}):
            reply = cli.prompt_hook(self.store, event(prompt))
            self.assertLessEqual(operations.hook_size(reply), 960)
            self.assertNotIn(prompt, json.dumps(reply))
            self.assertIn("message_access", json.dumps(reply))
            self.assertIn("eng_sk_recall", json.dumps(reply))

    def test_storage_and_training_refusals_do_not_create_prompt_continuation(self):
        volatile = tempfile.TemporaryDirectory()
        self.addCleanup(volatile.cleanup)
        path = Path(volatile.name) / "scope.json"
        with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=path), disclosure.prompt_delivery(
                live=True, capabilities={"context_bytes": 4096}):
            for prompt in ("Review the bearing. Do not store this.",
                           "Review the bearing. Do not store my prompt."):
                with self.subTest(prompt=prompt):
                    reply = cli.prompt_hook(self.store, event(prompt))
                    route = self.route(reply)
                    self.assertEqual(route["message_access"]["status"], "refused")
                    self.assertFalse(path.exists())
        for prompt, expected in (("I do not consent to training", "refused"),
                                 ("I consent to training", "requested"),
                                 ("Do you consent to training?", "not_stated")):
            with self.subTest(prompt=prompt):
                value = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None,
                                                          None, None)
                self.assertEqual(value["authority"]["permission_classes"]["training"], expected)

    def test_route_source_fallback_keeps_scoped_message_reference(self):
        prompt = "Review software architecture. Do not edit files."
        with self.no_dispatch(), patch.object(operations, "_compact_route",
                                              side_effect=operations.package.RouteSourceError("changed")):
            route = self.route(self.hook(prompt))
        self.assertEqual((route["mode"], route["reason"]), ("blocked", "compact-source-unverified"))
        self.assertIn("message_access", route)
        self.assertNotIn(prompt, json.dumps(route))

    def test_stop_scope_matrix_through_normal_hook(self):
        cases = (("STOP", "stop current chat", "current chat"),
                 ("STOP TEAM Atlas", "stop affected work", "TEAM Atlas"),
                 ("STOP WORKFLOW import", "stop affected work", "WORKFLOW import"),
                 ("STOP ALL APPLY", "stop all work", "all work"),
                 ("Stop team A or workflow B", "clarify stop target", None))
        with self.no_dispatch():
            for prompt, operation, subject in cases:
                with self.subTest(prompt=prompt):
                    route = self.route(self.hook(prompt))
                    self.assertEqual(route["operation"], operation)
                    if subject is not None:
                        self.assertEqual(route["subject"], subject)
                    if operation == "clarify stop target":
                        self.assertEqual(route["mode"], "clarify")

    def test_question_and_file_response_keep_separate_parts(self):
        prompt = ("Why did pump P2 fail? EXECUTE write docs/report.md. "
                  "Include measured values and check units. Use headings: Findings, Sources.")
        volatile = tempfile.TemporaryDirectory()
        self.addCleanup(volatile.cleanup)
        with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=Path(volatile.name) / "scope.json"):
            reply = self.hook(prompt)
            guidance = self.guidance(reply)
            self.assertIn('"kinds":["investigation","execution"]', guidance)
            access = json.loads(guidance.split("Message access: ", 1)[1])
            result = disclosure.recall(self.store, self.store.snapshot(),
                                       **access["expand"]["arguments"], group="message_interpretation")
            self.assertEqual(result["status"], "FOUND")
            interpretation = result["records"][0]["value"]
        first, second = interpretation["responses"]
        self.assertEqual((first["medium"], first["question"]), ("chat", "Why did pump P2 fail?"))
        self.assertEqual((second["medium"], second["target"]), ("file", "docs/report.md"))
        self.assertEqual(second["parts"], ["part-2", "part-3", "part-4"])
        self.assertEqual(second["required_content"], ["Include measured values and check units"])
        self.assertEqual(second["checks"], ["check units"])
        self.assertEqual(second["headings"], ["headings: Findings, Sources"])
        self.assertFalse((self.project / "docs/report.md").exists())

    def test_generic_read_only_requests_keep_their_recipients_and_effect_limits(self):
        volatile = tempfile.TemporaryDirectory()
        self.addCleanup(volatile.cleanup)
        path = Path(volatile.name) / "scope.json"
        model = self.project / "physical-model.ifc"
        model.write_text("original model")
        cases = (("Register existing capabilities", "source locations", "inventory"),
                 ("Report the physical model status without changing it", "Preserve the physical model", "status"),
                 ("Explain why, keep the other agents running", "Keep the other agents running", "preserve_work"))
        with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=path):
            for prompt, visible, intent in cases:
                with self.subTest(prompt=prompt):
                    reply = self.hook(prompt)
                    guidance = self.guidance(reply)
                    self.assertIn(visible, guidance)
                    access = json.loads(guidance.split("Message access: ", 1)[1])
                    result = disclosure.recall(self.store, self.store.snapshot(),
                                               **access["expand"]["arguments"], group="message_interpretation")
                    self.assertEqual(result["status"], "FOUND")
                    response = result["records"][0]["value"]["responses"][0]
                    self.assertEqual(response["recipient"], "current chat")
                    self.assertIn(intent, result["records"][0]["value"]["parts"][0]["intents"])
                    if intent == "preserve_work":
                        self.assertIn("keep the other agents running",
                                      result["records"][0]["value"]["authority"]["limits"][0].lower())
            detailed = operations.message_interpretation(
                self.store, self.store.snapshot(),
                "Explain why the pump failed, despite the new seal, keep the other agents running",
                None, None, None)
            self.assertEqual(detailed["responses"][0]["question"],
                             "Explain why the pump failed, despite the new seal")
            self.assertEqual(self.hook("hello"), {})
        self.assertEqual(model.read_text(), "original model")
        self.assertFalse((self.project / "docs/result.md").exists())

    def test_scoped_plan_question_keeps_restriction_after_advice_expires(self):
        volatile = tempfile.TemporaryDirectory()
        self.addCleanup(volatile.cleanup)
        path = Path(volatile.name) / "scope.json"
        prompt = "Is the plan ready for execution? Do not edit the plan."
        task_id, goal_id = "task-" + "a" * 20, "goal-" + "b" * 20
        goal = dict(task_id=task_id, goal_id=goal_id, revision="R1", object_ref={"kind": "plan", "id": "fixture"},
                    source_spans=[dict(start=0, end=4)], mode="planning", activity={})
        with self.no_dispatch(), patch.object(disclosure, "_runtime", return_value=path):
            goal_events.publish_advice(self.store, self.store.snapshot(), task_id, "R1", [goal])
            for stale in (False, True):
                with self.subTest(stale=stale):
                    if stale:
                        advice = path.with_suffix(".advice")
                        data = json.loads(advice.read_text())
                        data["tasks"][task_id]["expires_at"] = 0
                        advice.write_text(json.dumps(data))
                        advice.chmod(0o600)
                    reply = self.hook(prompt)
                    guidance = self.guidance(reply)
                    self.assertIn("Do not edit the plan", guidance)
                    self.assertIn("Answer", guidance)
                    access = json.loads(guidance.split("Message access: ", 1)[1])
                    result = disclosure.recall(self.store, self.store.snapshot(),
                                               **access["expand"]["arguments"], group="message_interpretation")
                    self.assertEqual(result["status"], "FOUND")
                    message = result["records"][0]["value"]
                    self.assertEqual(message["responses"][0]["question"], "Is the plan ready for execution?")
                    self.assertIn("Do not edit the plan", message["authority"]["limits"])
                    self.assertEqual("current advisory scope" in message["context"]["sources"], not stale)
                    self.assertEqual("current advisory task or goal" in message["context"]["unresolved"], stale)

    def test_prior_revision_comes_from_the_verified_task_receipt(self):
        prompt = "Review the bearing"
        request = dict(conditions=dict(object=prompt, purpose="review engineering input"), input={})
        job = dict(request_id="prior-1", operation="review engineering input", request=request,
                   status="VERIFIED", actor=self.store.actor, project=self.store.key,
                   session=self.store.session, input_digest=digest(request["input"]))
        with self.store.transaction() as state:
            state["jobs"]["prior-1"] = job
        revision = operations.job_recall_scope(job)["input_revision"]
        current = dict(request_id="prior-1", project=self.store.key, receipt_digest=digest(job), revision=revision)
        selected = operations.classify_prompt(prompt)
        valid = operations.message_interpretation(self.store, self.store.snapshot(), prompt, selected,
                                                  dict(current_task=current), None)
        self.assertEqual(valid["authority"]["current_task"], "verified")
        self.assertEqual(valid["responses"][0]["prior_revision"], revision)
        without_revision = operations.message_interpretation(
            self.store, self.store.snapshot(), prompt, selected,
            dict(current_task={key: value for key, value in current.items() if key != "revision"}), None)
        self.assertEqual(without_revision["authority"]["current_task"], "verified")
        self.assertEqual(without_revision["responses"][0]["prior_revision"], revision)
        stale = operations.message_interpretation(self.store, self.store.snapshot(), prompt, selected,
                                                  dict(current_task=dict(current, revision="forged")), None)
        self.assertEqual(stale["authority"]["current_task"], "invalid")
        self.assertIn("current_task", stale["context"]["unresolved"])
        self.assertNotIn("prior_revision", stale["responses"][0])

    def test_results_followup_uses_one_validated_task_scope(self):
        prompt = "Give me the results."
        cases = (("regression testing", "test"), ("recurring error investigation", "investigation"),
                 ("technical comparison", "comparison"), ("background work", "progress"),
                 ("incident investigation", "incident"), ("open discussion", "comparison"))
        for operation, expected in cases:
            request = dict(conditions=dict(object="bearing", purpose=operation), input={})
            job = dict(request_id="prior-results", operation=operation, request=request,
                       status="VERIFIED", actor=self.store.actor, project=self.store.key,
                       session=self.store.session, input_digest=digest(request["input"]))
            with self.store.transaction() as state:
                state["jobs"]["prior-results"] = job
            receipt = dict(request_id="prior-results", project=self.store.key, receipt_digest=digest(job))
            result = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None,
                                                       dict(current_task=receipt), None)
            self.assertEqual(result["authority"]["current_task"], "verified")
            self.assertEqual(result["responses"][0]["writing_context"]["purpose"], expected)
            stale = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None,
                dict(current_task=dict(receipt, receipt_digest="wrong")), None)
            self.assertNotIn("writing_context", stale["responses"][0])
            quoted = operations.message_interpretation(self.store, self.store.snapshot(),
                'Explain "Give me the results."', None, dict(current_task=receipt), None)
            self.assertTrue(all("writing_context" not in row for row in quoted["responses"]))
            competing = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None,
                dict(current_task=receipt, prior_task={"id": "other"}), None)
            self.assertNotIn("writing_context", competing["responses"][0])
            malformed = operations.message_interpretation(self.store, self.store.snapshot(), prompt, None,
                dict(current_task=dict(receipt, request_id=[])), None)
            self.assertNotIn("writing_context", malformed["responses"][0])

    def test_template_and_discipline_display_counts_are_independent(self):
        from harness import local_models, template_selection
        rows = [dict(id=f"template-{i}", description="Proposal", not_for="approval") for i in range(6)]
        catalogue = dict(entries=rows, excluded=[], gaps=[], mappings={row["id"]: "technical proposal" for row in rows})
        model = dict(batches=[dict(kinds={"design": .9}, disciplines={"engineering": .9,
                                   **{f"field-{i}": .8 for i in range(6)}})])
        settings = local_models.settings()
        for template_count in (3, 4, 5):
            for discipline_count in (3, 4, 5):
                current = dict(settings, template_results=template_count, discipline_results=discipline_count)
                with patch.object(local_models, "settings", return_value=current), \
                     patch.object(template_selection, "catalogue", return_value=catalogue):
                    templates = template_selection.document_guidance("Prepare a technical proposal", current["template_results"])
                    suggestion = operations.request_suggestion(self.store, "Compare the design", model_result=model)
                self.assertEqual(len(templates["displayed"]), template_count)
                self.assertEqual(len(templates["candidates"]), 6)
                names = suggestion.split("Possible disciplines: ", 1)[1].split(".", 1)[0].split(", ")
                self.assertEqual(len(names), discipline_count)
                self.assertIn(f"The suggestion shows {discipline_count} of 6 candidate disciplines.", suggestion)

    def test_template_question_does_not_select_document(self):
        value = operations.message_interpretation(self.store, self.store.snapshot(),
            "What does the solution-design template contain?", None, {}, None)
        self.assertTrue(all("templates" not in row for row in value["responses"]))

    def test_results_context_drives_existing_writer(self):
        pointer = dict(kind="report", id="log", revision=1, locator="line 3")
        def observation(value, unit):
            return dict(value=value, unit=unit, source=pointer)
        cases = (("regression testing", "inspection", dict(scope="regression run", observed=observation(2, "cases"),
                   expected=observation(2, "cases"), finding="The test log records two passes."), "test log"),
                 ("recurring error investigation", "inspection", dict(scope="parser line 3", observed=observation(3, "errors"),
                   expected=observation(0, "errors"), finding="The parser repeated the error. The cause is unknown.", source=pointer), "parser line 3"),
                 ("technical comparison", "decision", dict(alternatives=[dict(id="A", description="Mass 3 kg. Cost 4 EUR."),
                   dict(id="B", description="Mass 4 kg. Cost 3 EUR.")]), "Mass 3 kg"),
                 ("background work", "progress", dict(receipt_id="run-1", stage="Review parser input", stage_state="RUNNING"), "Review parser input"),
                 ("incident investigation", "inspection", dict(scope="incident log", observed=observation(2, "interruptions"),
                   expected=observation(0, "interruptions"), finding="The incident interrupted input."), "incident"),
                 ("open discussion", "decision", dict(alternatives=[dict(id="A", description="Retain manual review."),
                   dict(id="B", description="Automate the repeated review.")]), "manual review"))
        for purpose, kind, data, expected_text in cases:
            request = dict(conditions=dict(object="bearing", purpose=purpose,
                           **({"function": "formal postmortem"} if purpose.startswith("incident") else {})), input={})
            job = dict(request_id="writer-results", operation=purpose, request=request, status="VERIFIED",
                       actor=self.store.actor, project=self.store.key, session=self.store.session,
                       input_digest=digest(request["input"]))
            with self.store.transaction() as state:
                state["jobs"]["writer-results"] = job
            receipt = dict(request_id="writer-results", project=self.store.key, receipt_digest=digest(job))
            with patch.object(disclosure, "_runtime", return_value=self.root / "writer-continuation.json"):
                reply = self.hook("Give me the results.", task_context=dict(current_task=receipt))
            response, = self.writer(json.loads(json.dumps(reply)))["responses"]
            result = self.command("eng_sk.py", "report", "--view", "json",
                                  data=dict(request_id="writer-results", original_request="Give me the results.",
                                            writer_response=response, sections=[dict(kind=kind, data=data)]))
            self.assertIn(expected_text, result["markdown"])
            self.assertNotIn("Owner decision", result["markdown"])
            self.assertNotIn(";", result["markdown"])
            if kind == "decision":
                self.assertIn("The record lists these alternatives:", result["markdown"])
            if purpose.startswith("incident"):
                self.assertIn("No pinned postmortem template", result["markdown"])

    def test_prompt_hook_exposes_results_context_and_document_choices(self):
        request = dict(conditions=dict(object="bearing", purpose="regression testing"), input={})
        job = dict(request_id="hook-results", operation="regression testing", request=request,
                   status="VERIFIED", actor=self.store.actor, project=self.store.key,
                   session=self.store.session, input_digest=digest(request["input"]))
        with self.store.transaction() as state:
            state["jobs"]["hook-results"] = job
        receipt = dict(request_id="hook-results", project=self.store.key, receipt_digest=digest(job))
        for prompt, context, key in (("Give me the results.", dict(current_task=receipt), "writing_context"),
                                     ("Use solution-design", {}, "templates"),
                                     ("Prepare a technical proposal", {}, "templates")):
            with self.subTest(prompt=prompt):
                with patch.object(disclosure, "_runtime", return_value=self.root / "continuation.json"):
                    reply = cli.prompt_hook(self.store, event(prompt, task_context=context))
                    guidance = self.guidance(reply)
                    access = json.loads(guidance.split("Message access: ", 1)[1])
                    expanded = disclosure.recall(self.store, self.store.snapshot(),
                                                 **access["expand"]["arguments"], group="message_interpretation")
                self.assertEqual(expanded["status"], "FOUND")
                interpretation = expanded["records"][0]["value"]
                self.assertTrue(any(key in row for row in interpretation["responses"]))
                if prompt == "Use solution-design":
                    self.assertEqual(interpretation["responses"][0]["templates"]["explicit"], "solution-design")
                if prompt == "Prepare a technical proposal":
                    writer = self.writer(reply)
                    visible = writer["responses"][0]["templates"]["displayed"]
                    full = interpretation["responses"][0]["templates"]["displayed"]
                    keys = ("id", "score", "numerator", "denominator", "matches", "disagreements", "missing", "path", "revision", "digest")
                    self.assertTrue(visible)
                    self.assertEqual(visible, [{key: row[key] for key in keys if key in row and row[key] is not None and row[key] != [] and row[key] != ""} for row in full])
                    self.assertTrue(all("path" in row and "digest" in row and "matches" in row for row in visible))

    def test_current_plan_review_selects_verified_writing_section(self):
        plan = self.project / "current-plan.md"
        plan.write_text("# Current plan\n\nReview the interface.\n")
        context = dict(current_plan=dict(path="current-plan.md", sha256=hashlib.sha256(plan.read_bytes()).hexdigest(),
                                            project=self.store.key, actor=self.store.actor, session=self.store.session,
                                            revision="R1", scope="software implementation"))
        with self.no_dispatch():
            route = self.route(self.hook("now check plan", task_context=context))
            self.assertEqual((route["intent"], route["operation"], route["plan_reference"]["path"]),
                             ("audit", "review engineering plan", "current-plan.md"))
            self.assertTrue(any(row["skill_id"] == "engineering-writing" and row["section"] == "check-before-delivery"
                                for row in route["skill_references"]))
            self.assertTrue(any(row["skill_id"] == "software-engineering" for row in route["skill_references"]))
            self.assertEqual(route["work"]["authority"], "NONE")
        with self.no_dispatch():
            stale = dict(context, current_plan=dict(context["current_plan"], sha256="0" * 64))
            route = self.route(self.hook("now check plan", task_context=stale))
            self.assertEqual(route["unresolved"], ["current plan identity or revision"])

    def test_communication_orders_change_presentation_without_cancellation(self):
        for prompt in ("Stop using bullet points when you explain things.",
                       "Arrête de me tutoyer dans tes réponses.",
                       "Stop writing in short lines et arrête la tâche."):
            with self.subTest(prompt=prompt), self.no_dispatch():
                reply = self.hook(prompt)
                route = self.route(reply)
                self.assertFalse(route["operation"] == "stop all work")
                if " et " not in prompt:
                    self.assertEqual((route["intent"], route["operation"]),
                                     ("correction", "change reply presentation"))
                    self.assertEqual(operations.request_work(prompt)["permissions"]["cancellation"]["state"], "not_stated")
                else:
                    self.assertEqual(route["subject"], "la tâche")
                    self.assertIn("Stop writing in short lines", route["constraints"])

    def test_comparison_control_cases_through_normal_hook(self):
        cases = [json.loads(line) for line in (ROOT / "tools/evaluation/request-cases.jsonl").read_text().splitlines() if line]
        self.assertTrue(cases)
        mismatches = []
        with self.no_dispatch():
            for case in cases:
                reply = self.hook(case["text"])
                if reply and ("Routing decision: " in self.guidance(reply) if "hookSpecificOutput" in reply else "route" in reply.get("reason", "")):
                    route = self.route(reply)
                    operation = route["operation"]
                    observed = ("all" if operation == "stop all work" else
                                "target" if operation == "stop affected work" else
                                "chat" if operation == "stop current chat" else
                                "clarify" if operation == "clarify stop target" else "none")
                else:
                    observed = "none"
                if observed != case["control"]:
                    mismatches.append((case["id"], case["language"], case["control"], observed))
        print("normal-hook control comparison:", json.dumps(dict(examined=len(cases), mismatches=mismatches)))
        self.assertFalse(mismatches, mismatches)

    def test_continuation_checks_each_identity_and_stop_condition(self):
        current = {"task_id": "fixture-1", "revision": "R1", "owner": "mechanical-engineer",
                   "scope": "explain the supplied design note", "subject": "mechanical design"}
        altered = {
            "task_id": {"task_id": "fixture-2"},
            "revision": {"revision": "R2"},
            "owner": {"owner": "architect"},
            "scope": {"scope": "change design"},
            "stopped": {"stopped": True},
        }
        cases = {"match": dict(current), **{key: dict(current, **value) for key, value in altered.items()},
                 "incomplete": dict(subject="mechanical design", revision="R1")}
        with self.no_dispatch():
            for case_id, prior in cases.items():
                with self.subTest(case_id=case_id):
                    reply = self.hook("Continue with the next decision",
                                      task_context={"current_task": current, "prior_task": prior})
                    route = self.route(reply)
                    self.assertEqual(route["intent"], "continuation")
                    self.assertIn("task identity, revision, owner, scope", route["evidence_obligation"])
                    self.assertTrue(route["reason"])
                    if case_id == "match":
                        self.assertEqual(route["operation"], "continue supplied discussion")
                        self.assertEqual(route["mode"], "discussion")
                        self.assertEqual(route["owner_profile"], "mechanical-engineer")
                        self.assertEqual(route["task_revision"], "R1")
                    else:
                        self.assertEqual(reply["decision"], "block")
                        self.assertEqual(route["operation"], "block dependent continuation")
                        self.assertEqual(route["mode"], "blocked")
                        self.assertIsNone(route["owner_profile"])

    def test_stop_negation_multi_clause_and_block_quote(self):
        for prompt, intent, mode in CLAUSE_CASES:
            with self.subTest(prompt=prompt), self.no_dispatch():
                reply = self.hook(prompt)
                if intent is None:
                    self.assertEqual(reply, {})
                else:
                    observed = self.route(reply)
                    self.assertEqual(observed["intent"], intent)
                    self.assertEqual(observed["mode"], mode)
                    if "do not search" in prompt:
                        self.assertTrue(any("do not search" in item.lower()
                                            for item in observed["constraints"]))
                    if "without searching" in prompt:
                        self.assertTrue(any("without searching" in item.lower()
                                            for item in observed["constraints"]))
                    if prompt.startswith("Stop reviewing"):
                        self.assertTrue(any("stop reviewing the ifc drawing" in item.lower()
                                            for item in observed["constraints"]))
                    if "Do not use the software engineer" in prompt:
                        self.assertIsNone(observed["owner_profile"])
                    if "use the software engineer to review" in prompt:
                        self.assertEqual(observed["owner_profile"], "software-engineer")
                    if "Load the mechanical engineer" in prompt:
                        self.assertEqual(observed["owner_profile"], "mechanical-engineer")
                    if '"architect profile"' in prompt:
                        self.assertIn('"architect profile"', observed["subject"])

    def test_compound_file_extension_is_not_a_step_file(self):
        for prompt in ("Review the software change in checkout.step.ts.",
                       "Audit the software implementation of pipeline.step.py."):
            with self.subTest(prompt=prompt):
                selected = operations.classify_prompt(prompt)
                self.assertEqual(selected["owner_profile"], "software-engineer")
                self.assertNotEqual(selected["operation"], "inspect STEP")
        for prompt in ("Review the file bracket.step.", "Check SHAFT.STP, please.",
                       "Inspect bracket.step.gz", "Check part.stp.bak"):
            with self.subTest(prompt=prompt):
                selected = operations.classify_prompt(prompt)
                self.assertEqual((selected["owner_profile"], selected["operation"]), ("cad-expert", "inspect STEP"))

    def test_scoped_stop_instructions_preserve_other_actions(self):
        current = {"task_id": "repair-1", "revision": "R1", "owner": "software-engineer",
                   "scope": "repair missing connections", "subject": "repair missing connections"}
        matched_prior = dict(current)
        cases = (
            ("Fix missing connections and stop adding excuses.",
             {}, "execution", None, "Fix missing connections"),
            ("Stop running tests and continue the repair.",
             {"current_task": current, "prior_task": matched_prior}, "continuation", "software-engineer", "repair missing connections"),
            ("Stop all work.", {}, "stop", None, "all work"),
            ("Do not stop implementation.", {"current_task": current}, None, None, None),
            ('Explain the phrase "stop implementation".', {"current_task": current}, None, None, None),
            ("Stop.", {"current_task": current}, "stop", None, "current chat"),
        )
        with self.no_dispatch():
            for prompt, context, intent, owner, subject in cases:
                with self.subTest(prompt=prompt):
                    reply = self.hook(prompt, task_context=context)
                    if intent is None:
                        if reply:
                            self.assertNotEqual(self.route(reply)["intent"], "stop")
                        continue
                    route = self.route(reply)
                    self.assertEqual(route["intent"], intent)
                    self.assertEqual(route["owner_profile"], owner)
                    self.assertIn(subject, route["subject"] or route["evidence_obligation"])
                    if prompt.startswith("Fix missing"):
                        self.assertTrue(any("stop adding excuses" in item.lower() for item in route["constraints"]))
                    if prompt.startswith("Stop running"):
                        self.assertTrue(any("stop running tests" in item.lower() for item in route["constraints"]))
                    if intent == "stop":
                        self.assertEqual(route["evidence_obligation"], "current chat" if prompt == "Stop." else "none")

    def test_disabled_components_recover_only_the_dependent_route(self):
        prompts = {row[0]: row[1] for row in PROBES}
        cli.control(self.store, "/eng_sk_skills disable feature-tolerances")
        with self.no_dispatch():
            blocked = self.hook(prompts["P06"])
            self.assertEqual(self.route(blocked)["mode"], "blocked")
            self.assertIn("feature-tolerances", self.route(blocked)["cause"])
            self.assertEqual(self.route(self.hook(prompts["I1-21"]))["mode"], "discussion")
            self.check_operator_control("I1-24", self.hook(prompts["I1-24"]))
        cli.control(self.store, "/eng_sk_skills enable feature-tolerances")
        with self.no_dispatch():
            self.assertEqual(self.route(self.hook(prompts["P06"]))["owner_profile"], "mechanical-engineer")

        cli.control(self.store, "/eng_sk_hook off")
        with self.no_dispatch():
            self.assertEqual(self.hook(prompts["P05"]), {})
            self.check_operator_control("I1-24", self.hook(prompts["I1-24"]))
        cli.control(self.store, "/eng_sk_hook on")
        with self.no_dispatch():
            structural = self.route(self.hook(prompts["P05"]))
            self.assertEqual(structural["owner_profile"], "structural-engineer")
            self.assertEqual(structural["readers"], ["cad-expert"])

        cli.control(self.store, "/eng_sk_skills disable software-engineering")
        with self.no_dispatch():
            self.assertEqual(self.route(self.hook(prompts["P09"]))["mode"], "blocked")
            self.assertEqual(self.route(self.hook(prompts["P02"]))["mode"], "wait")
        cli.control(self.store, "/eng_sk_skills enable software-engineering")
        with self.no_dispatch():
            repaired = self.route(self.hook(prompts["P09"]))
            self.assertEqual(repaired["owner_profile"], "software-engineer")
            self.assertIn("software-engineering", repaired["skills"])

    def test_prompt_hook_honors_disabled_harness_and_router_permissions(self):
        prompt = "Review software architecture"
        cli.control(self.store, "/eng_sk_harness off")
        with self.no_dispatch():
            self.assertEqual(self.hook(prompt), {})

        cli.control(self.store, "/eng_sk_harness on")
        cli.control(self.store, "/eng_sk_skills disable engineering-router")
        with self.no_dispatch():
            self.assertEqual(self.hook(prompt), {})

        cli.control(self.store, "/eng_sk_skills enable engineering-router")
        with self.no_dispatch():
            self.assertEqual(self.route(self.hook(prompt))["owner_profile"], "software-engineer")

    def test_package_route_retains_legacy_profile_and_mode(self):
        modes = {"wait": None, "discussion": "engineering-discussion",
                 "local-retrieval": "knowledge-search"}
        for mode, procedure in modes.items():
            with self.subTest(mode=mode), self.no_dispatch():
                route = self.command("package.py", "route", "software-engineer", "--mode", mode)
                self.assertEqual((route["role"], route["mode"]), ("software-engineer", mode))
                self.assertTrue(route["profile"])
                if procedure is None:
                    for omitted in ("procedure", "specialist", "drafting"):
                        self.assertNotIn(omitted, route)
                else:
                    self.assertEqual(route["procedure"]["id"], procedure)
                    self.assertEqual(route["specialist"]["id"], "software-engineering")
                    self.assertTrue(DRAFTING <= {item["id"] for item in route["drafting"]})
        failure = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/package.py", "route", "missing-profile"],
            capture_output=True, text=True, cwd=self.project, timeout=20)
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn("unknown profile", failure.stderr)

    def evidence_call(self, overrides=None, *, omit=(), facts=None):
        pin = dict(PINS, **(overrides or {}))
        names = {"id": "resource", "rev": "revision"}
        args = {names.get(key, key): value for key, value in pin.items() if key not in omit}
        options = [str(args.pop("resource"))]
        for key, value in args.items():
            options.extend((f"--{key}", str(value)))
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch("os.getcwd", return_value=str(self.project)),
            patch.object(sys, "stdin", io.StringIO(json.dumps({"facts": facts or {}}))),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            code = cli.main(["evaluate", *options])
        raw_output = stdout.getvalue() or stderr.getvalue()
        return code, json.loads(raw_output) if raw_output.startswith("{") else raw_output

    def test_checklist_uses_actual_evidence_consumer_and_correct_pin_recovers(self):
        calls = []
        pin = PINS
        resource = {"id": pin["id"], "rev": pin["rev"], "kind": "checklist", "goal": "review",
                    "scope": pin["scope"]}
        citation = {"edition_id": pin["edition"], "locator": pin["locator"], "url": "urn:test:checklist"}
        passed = {"id": pin["id"], "rev": pin["rev"], "outcome": "PASS"}

        def query(connection, tool, args):
            calls.append((tool, args))
            if tool == "list_kbs":
                return [{"kb": pin["kb"]}]
            if tool == "search_kbs":
                self.assertEqual(args["sources"], [pin["kb"]])
                return {"outcome": "complete", "sources": [], "matches": []}
            if tool in {"get", "source"}:
                self.assertEqual(args["kb"], pin["kb"])
                self.assertEqual(args["snapshot"], pin["snapshot"])
                return {"result": resource if tool == "get" else {"citation": citation}}
            if tool in {"discover", "select"}:
                return {"result": [passed]}
            if tool == "evaluate":
                return {"result": passed}
            self.fail(f"Unexpected catalog operation {tool}")

        with patch.object(mcp_catalog, "coordinator") as coordinator:
            coordinator.return_value.__enter__.return_value = (query, None)
            for key, value in (("rev", 8), ("edition", "other-edition"), ("locator", "Section 6")):
                with self.subTest(pin=key):
                    calls.clear()
                    code, response = self.evidence_call({key: value})
                    self.assertEqual(code, 2, response)
                    self.assertIn("pinned", response["reason"])
                    self.assertEqual([tool for tool, _ in calls], ["list_kbs", "get", "source"])
            calls.clear()
            code, response = self.evidence_call(omit=("locator",))
            self.assertEqual(code, 2, response)
            self.assertEqual(calls, [])
            with self.assertRaises(SystemExit) as missing_revision, redirect_stderr(io.StringIO()):
                self.evidence_call(omit=("rev",))
            self.assertEqual(missing_revision.exception.code, 2)
            self.assertEqual(calls, [])
            self.assertEqual(self.route(self.hook(next(row[1] for row in PROBES if row[0] == "I1-21")))["mode"], "discussion")
            self.assertEqual(calls, [])
            code, response = self.evidence_call()
            self.assertEqual(code, 0, response)
            self.assertTrue(response["applicable"])
            self.assertEqual(response["evidence"]["resource_source"]["citation"], citation)
            self.assertEqual([tool for tool, _ in calls],
                             ["list_kbs", "get", "source", "discover", "select", "evaluate"])
            self.assertEqual(self.state(), {})

    def test_checklist_reads_a_synthetic_database_through_the_local_catalog(self):
        pin = PINS
        path = self.project / "intent-fixture.sqlite3"
        source_text = "Compare the requested change with the affected service boundary."
        with closing(sqlite3.connect(path)) as db:
            for schema in ("schema.sql", "resources.sql"):
                db.executescript((ROOT / "kb" / schema).read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES(?,?,?)",
                       ("manual", "Test issuer", "Test checklist"))
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES(?,?,?,?,?)", (pin["edition"], "manual", "A", "test", "urn:test:checklist"))
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)",
                       ("section", pin["edition"], pin["locator"]))
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                       "scope,limits,status,acquisition) VALUES(?,?,?,?,?,?,?,?)",
                       ("statement", "section", "definition", source_text, pin["scope"], "", "active", "fixture"))
            db.execute("INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,"
                       "content_sha256) VALUES(?,?,?,?,?,?,?,?)",
                       (pin["id"], pin["rev"], "checklist", "Change-impact checklist", pin["scope"],
                        "review affected services", "statement", digest(source_text)))
            identity = (pin["id"], pin["rev"])
            db.execute("INSERT INTO resource_dates(resource_id,revision) VALUES(?,?)", identity)
            db.execute("INSERT INTO resource_checklist(resource_id,revision) VALUES(?,?)", identity)
            db.execute("INSERT INTO checklist_item(resource_id,revision,position,item_id,action,required_input,"
                       "criterion) VALUES(?,?,1,'boundary','Check affected boundaries','boundary-checked',"
                       "'All affected boundaries checked')", identity)
            db.execute("INSERT INTO reasoning_comparison(resource_id,revision,position,field,input_type,operator,"
                       "expected_boolean) VALUES(?,?,1,'boundary-checked','boolean','eq',1)",
                       (pin["id"], pin["rev"]))
            db.execute("INSERT INTO resource_snapshot(snapshot_id,base_sha256,input_sha256,reviewer,reviewed_at,"
                       "rights_basis,review_sha256) VALUES(?,'test','test','test','2026-01-01','fixture','test')",
                       (pin["snapshot"],))
            db.execute("INSERT INTO snapshot_member VALUES(?,?,?,NULL,NULL)",
                       (pin["snapshot"], pin["id"], pin["rev"]))
            rebuild_resource_index(db)
            db.execute("INSERT INTO snapshot_export_seal(snapshot_id,canonical_rows_sha256) VALUES(?,?)",
                       (pin["snapshot"], distribution_digest(db)))
            db.commit()
        catalog = self.project / "catalog.json"
        catalog.write_text(json.dumps({pin["kb"]: path.name}))
        contents = self.state()
        # Set the authorized source list while keeping coordinator, SQLite, catalog
        # dispatch and get/source/select/evaluate on their production paths.
        facts = {"boundary-checked": True}
        with patch.object(mcp_catalog, "launch_paths", return_value=(catalog, None)):
            for change in ({"rev": 8}, {"snapshot": "other-snapshot"}, {"edition": "other-edition"},
                           {"locator": "Section 9"}):
                with self.subTest(change=change):
                    code, response = self.evidence_call(change, facts=facts)
                    self.assertEqual(code, 2, response)
                    self.assertIn("pin", response["reason"])
            code, response = self.evidence_call(facts=facts)
        self.assertEqual(code, 0, response.get("status", response.get("reason")))
        self.assertTrue(response["applicable"])
        evidence = response["evidence"]
        self.assertEqual(evidence["resource"]["id"], pin["id"])
        self.assertEqual(evidence["resource"]["rev"], pin["rev"])
        source = evidence["resource_source"]
        self.assertEqual(source["citation"]["edition_id"], pin["edition"])
        self.assertEqual(source["citation"]["locator"], pin["locator"])
        self.assertEqual(source["original_url"], "urn:test:checklist")
        self.assertEqual(source["indexed_paraphrase"], source_text)
        self.assertEqual(self.state(), contents)

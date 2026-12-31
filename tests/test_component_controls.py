"""Verify component scope, effect gates, reactivation and prompt authority."""

from contextlib import contextmanager, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import action_mcp, components, interface, operations, policy
from harness.cli import control, prompt_hook
from harness.state import Store
from phase1_wave_fixture import load_wave

sys.path.insert(0, str(ROOT / "kb"))
from mcp_catalog import serve_catalog


class ComponentControls(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        state_home = self.root / "state"
        home = self.root / "home"
        home.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        patcher = patch.dict(os.environ, XDG_STATE_HOME=str(state_home), HOME=str(home))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.store = Store(self.project)

    def test_status_names_the_file_of_a_rule_and_no_unregistered_hook_as_active(self):
        (self.project / "AGENTS.md").write_text("VPN is required for research.\n")
        (self.root / "AGENTS.md").write_text("VPN is required for research.\n")
        status = control(self.store, "/eng_sk_status")
        rows = [(row["source"], row["path"]) for row in status["restrictions"] if row["rule"] == "require_vpn"]
        self.assertEqual(sorted(rows), sorted([("project or ancestor instructions", "AGENTS.md"),
                                               ("project or ancestor instructions", str(self.root / "AGENTS.md"))]))
        self.assertEqual(status["handlers"]["prompt_hook"], "UNKNOWN (configured: routing)")
        for registration, shown in (("attached", "routing"), ("detached", "not registered")):
            with patch("installers.native.component_controls.observed_hook", return_value=registration):
                self.assertEqual(control(self.store, "/eng_sk_status")["handlers"]["prompt_hook"], shown)

    def test_hook_modes_project_session_overrides_noops_and_stale_preview(self):
        session = Store(self.project, session="fixture")
        other = self.root / "other"
        other.mkdir()
        other_store = Store(other)
        command = "/eng_sk_hook off"
        revision = components.preview_revision(self.store, self.store.snapshot())
        self.assertTrue(control(session, command)["changed"])
        self.assertFalse(control(session, command)["changed"])
        self.assertEqual(control(session, "/eng_sk_hook status")["entries"][0]["mode"], "controls-only")
        self.assertTrue(control(self.store, "/eng_sk_hook status")["entries"][0]["effective"])
        self.assertTrue(control(other_store, "/eng_sk_hook status")["entries"][0]["effective"])
        with self.assertRaisesRegex(ValueError, "command preview expired"):
            control(self.store, command, preview_revision=revision)
        self.assertEqual(control(self.store, command)["affected_sessions"], ["fixture"])
        self.assertFalse(control(session, "/eng_sk_hook status")["entries"][0]["effective"])
        self.assertTrue(control(self.store, "/eng_sk_hook on")["entries"][0]["effective"])
        self.assertTrue(control(session, "/eng_sk_hook status")["entries"][0]["effective"])

    def test_component_changes_preserve_vpn_confirmation_and_model_policy_revision(self):
        control(self.store, "/eng_sk_vpn on")
        with self.store.transaction() as state:
            policy.confirm(self.store, state, "fixture")
            revision = policy.resolve(self.store, state)["revision"]
            state["attempts"]["pending"] = dict(status="CLAIMED", session=None, policy_revision=revision)
        control(self.store, "/eng_sk_hook off")
        state = self.store.snapshot()
        self.assertEqual(policy.resolve(self.store, state)["revision"], revision)
        self.assertEqual(state["attempts"]["pending"]["status"], "CLAIMED")
        self.assertEqual(policy.vpn_state(policy.resolve(self.store, state), "other"), "on, confirmed")
        control_root = self.project / ".engineering-skills"
        control_root.mkdir()
        rules = control_root / "component-policy.json"
        rules.write_text('{"components":{"hook":{"prompt-router":true}}}', encoding="utf-8")
        status = control(self.store, "/eng_sk_hook status")["entries"][0]
        self.assertFalse(status["requested"])
        self.assertTrue(status["effective"])
        self.assertEqual(status["restriction"], "project component policy")
        self.assertEqual(policy.resolve(self.store, state)["revision"], revision)
        (control_root / "policy.json").write_text('{"deny_llm":true}', encoding="utf-8")
        changed = policy.resolve(self.store, state)
        self.assertNotEqual(changed["revision"], revision)
        self.assertEqual(policy.vpn_state(changed, "fixture"), "on, confirmed")

    def test_injected_and_synthetic_mutation_have_same_public_preview(self):
        samples = ("/eng_sk_llm off", "ENGINEERING HARNESS OFF", "/eng_sk_refresh",
                   "LLM ENABLE MODEL Fixture", "/eng_sk_mcp disable engineering-knowledge")
        for line in samples:
            with self.subTest(line=line):
                event = dict(hook_event_name="UserPromptSubmit", prompt=line)
                response = prompt_hook(self.store, event)
                attachment = prompt_hook(self.store, dict(event, attachments=[{"text": line}], origin="operator"))
                self.assertEqual(response, attachment)
                self.assertEqual(json.loads(response["reason"])["status"], "PREVIEW")
                self.assertNotIn("Fixture", response["reason"])
        self.assertFalse(self.store.base.exists())

    def test_hook_controls_only_harness_off_and_skill_gate(self):
        plan = dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_plan compare fixtures")
        self.assertIn("hookSpecificOutput", prompt_hook(self.store, plan))
        control(self.store, "/eng_sk_hook off")
        self.assertIn("controls-only", prompt_hook(self.store, plan)["reason"])
        self.assertEqual(prompt_hook(self.store, dict(plan, prompt="review CAD drawing")), {})
        self.assertEqual(json.loads(prompt_hook(self.store, dict(plan, prompt="/eng_sk_hook on"))["reason"])["status"],
                         "PREVIEW")
        control(self.store, "/eng_sk_hook on")
        control(self.store, "/eng_sk_harness off")
        self.assertIn("harness off", prompt_hook(self.store, plan)["reason"])
        self.assertEqual(prompt_hook(self.store, dict(plan, prompt="review CAD drawing")), {})
        with self.assertRaisesRegex(ValueError, "harness off"):
            operations.route("architect", "wait", store=self.store)
        control(self.store, "/eng_sk_harness on")
        control(self.store, "/eng_sk_skills disable engineering-controlled-language")
        with self.assertRaisesRegex(ValueError, "disabled: engineering-controlled-language"):
            operations.route("architect", "discussion", store=self.store)
        self.assertEqual(operations.route("architect", "wait", store=self.store)["route"]["mode"], "wait")
        control(self.store, "/eng_sk_skills enable engineering-controlled-language")
        self.assertEqual(operations.route("architect", "discussion", store=self.store)["route"]["mode"], "discussion")
        self.assertEqual(control(self.store, "/eng_sk_skills disable knowledge-curation")["status"], "HOST_ONLY")
        with self.assertRaisesRegex(ValueError, "unknown skills component"):
            control(self.store, "/eng_sk_skills disable missing-skill")

    def test_software_routes_obey_component_access(self):
        role, skill = "software-engineer", "software-engineering"
        event = dict(hook_event_name="UserPromptSubmit",prompt="Review software architecture")
        for enabled in (True,False,True):
            control(self.store,"/eng_sk_skills " + ("enable " if enabled else "disable ") + skill)
            wait = operations.route(role,"wait",store=self.store)
            self.assertNotIn(skill,wait["skill_digests"])
            self.assertNotIn("load [Software engineering]",wait["route"]["profile"])
            for mode in ("discussion","local-retrieval"):
                if enabled:
                    result = operations.route(role,mode,store=self.store)
                    specialist = result["route"]["specialist"]
                    self.assertEqual(specialist["id"],skill)
                    self.assertEqual(result["skill_digests"][skill],operations.digest(specialist["content"]))
                else:
                    with patch.object(operations.package,"resolve",wraps=operations.package.resolve) as resolver:
                        with self.assertRaisesRegex(ValueError,"software-engineer.*disabled: software-engineering"):
                            operations.route(role,mode,store=self.store)
                        self.assertNotIn(skill,[call.args[1] for call in resolver.call_args_list])
            reply = prompt_hook(self.store,event)
            if enabled:
                self.assertIn(skill,reply["hookSpecificOutput"]["additionalContext"])
            else:
                self.assertNotIn("decision",reply)
                context = reply["hookSpecificOutput"]["additionalContext"]
                self.assertIn("disabled: software-engineering",context)
                self.assertNotIn("load [Software engineering]",context)
            other = operations.route("mechanical-engineer","discussion",store=self.store)
            self.assertNotIn(skill,other["skill_digests"])

    def test_invalid_cad_registry_does_not_block_engineering_controls(self):
        lock = self.project / "skills-lock.json"
        for content in ("{", '{"skills": []}', '{"skills": {"cad-test": []}}'):
            with self.subTest(content=content):
                lock.write_text(content, encoding="utf-8")
                handlers = control(self.store, "/eng_sk_status")["handlers"]
                self.assertEqual(handlers["skill_registry"], "BLOCKED")
                issue, = handlers["skill_registry_errors"]
                self.assertEqual(issue["source"], "project")
                self.assertEqual(issue["id"], "cad-test" if "cad-test" in content else None)
                listed = control(self.store, "/eng_sk_skills list")
                self.assertEqual(listed["registry_errors"], [issue])
                self.assertIn("engineering-router", {entry["id"] for entry in listed["entries"]})
                affected = control(self.store, "/eng_sk_skills status cad-test")
                self.assertEqual(affected["status"], "BLOCKED")
                self.assertEqual(affected["registry_errors"], [issue])
                disabled = control(self.store, "/eng_sk_skills disable engineering-router")
                self.assertFalse(disabled["entries"][0]["effective"])
                status = control(self.store, "/eng_sk_skills status engineering-router")
                self.assertFalse(status["entries"][0]["effective"])
                control(self.store, "/eng_sk_skills enable engineering-router")
        lock.write_text('{"skills": {}}', encoding="utf-8")
        self.assertEqual(control(self.store, "/eng_sk_status")["handlers"]["skill_registry"], "AVAILABLE")

    def test_llm_stop_reaches_sent_attempt_after_off(self):
        control(self.store, "/eng_sk_llm on")
        with self.store.transaction() as state:
            state["attempts"].update(sent=dict(status="SENT", session=None), waiting=dict(status="CLAIMED", session=None))
        control(self.store, "/eng_sk_llm off")
        self.assertEqual(self.store.snapshot()["attempts"]["waiting"]["status"], "HELD")
        self.assertFalse(self.store.snapshot()["attempts"]["sent"].get("cancel_requested", False))
        control(self.store, "/eng_sk_llm stop")
        self.assertTrue(self.store.snapshot()["attempts"]["sent"]["cancel_requested"])
        generation = self.store.snapshot()["generation"]
        control(self.store, "/eng_sk_llm stop")
        self.assertEqual(self.store.snapshot()["generation"], generation)

    def test_llm_stop_keeps_the_model_permission_and_names_the_command_that_sets_it(self):
        for state, word in (("on", "on. The command /eng_sk_llm off"), ("off", "off.")):
            control(self.store, f"/eng_sk_llm {state}")
            reply = control(self.store, "/eng_sk_llm stop")
            self.assertEqual(reply["policy"]["llm"], state == "on")
            self.assertIn(f"The model permission stays {word}", reply["detail"])
        control(self.store, "/eng_sk_llm on")
        self.assertNotIn("detail", control(self.store, "/eng_sk_llm status"))

    def test_llm_any_removes_the_location_preference_and_a_project_policy_stays(self):
        control(self.store, "/eng_sk_llm host")
        self.assertEqual(control(self.store, "/eng_sk_llm status")["policy"]["location"], "host")
        reply = control(self.store, "/eng_sk_llm any")["policy"]
        self.assertEqual((reply["location"], sorted(reply["locations"])), ("any", ["external", "host", "lan", "local"]))
        path = self.project / ".engineering-skills" / "policy.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text('{"locations": ["local", "host"]}', encoding="utf-8")
        reply = control(self.store, "ENGINEERING LLM ANY")["policy"]
        self.assertEqual((reply["location"], sorted(reply["locations"])), ("any", ["host", "local"]))

    def test_knowledge_connection_opens_on_permitted_call_closes_and_reopens(self):
        opens = []
        closes = []
        disabled = "/eng_sk_mcp disable engineering-knowledge"
        enabled = "/eng_sk_mcp enable engineering-knowledge"
        control(self.store, disabled)

        @contextmanager
        def catalogue(*args, **kwargs):
            opens.append(kwargs["project"])
            try:
                yield lambda *_: {"query": "fixture"}, None
            finally:
                closes.append(True)

        def messages():
            yield self.message("initialize", 1, protocolVersion="2025-06-18")
            yield self.message("notifications/initialized")
            yield self.message("ping", 2)
            yield self.message("tools/list", 3)
            yield self.message("tools/call", 4, name="list_kbs")
            self.assertEqual(opens, [])
            control(self.store, enabled)
            yield self.message("tools/list", 5)
            self.assertEqual(opens, [])
            yield self.message("tools/call", 6, name="list_kbs")
            self.assertEqual(opens, [self.project])
            control(self.store, disabled)
            yield self.message("tools/call", 7, name="list_kbs")
            self.assertEqual(closes, [True])
            control(self.store, enabled)
            yield self.message("tools/call", 8, name="list_kbs")
            self.assertEqual(opens, [self.project, self.project])

        output = StringIO()
        with patch("harness.state.Store", return_value=self.store), patch("mcp_catalog.coordinator", catalogue):
            with patch("sys.stdin", messages()), redirect_stdout(output):
                serve_catalog(None, None)
        replies = self.replies(output)
        self.assertEqual(replies[2]["result"], {})
        self.assertEqual(replies[3]["result"]["tools"], [])
        self.assertTrue(replies[4]["result"]["isError"])
        self.assertTrue(replies[7]["result"]["isError"])
        self.assertFalse(replies[8]["result"]["isError"])
        self.assertEqual(closes, [True, True])

    def test_action_connection_gates_cached_calls_without_disabling_knowledge(self):
        def messages():
            yield self.message("initialize", 1)
            yield self.message("notifications/initialized")
            yield self.message("tools/list", 2)
            control(self.store, "/eng_sk_mcp disable engineering-actions")
            yield self.message("ping", 3)
            yield self.message("tools/list", 4)
            yield self.message("tools/call", 5, name="eng_sk_execute", arguments={"request_id": "job"})
            self.assertTrue(components.effective(self.store, self.store.snapshot(), "mcp", components.KNOWLEDGE))
            control(self.store, "/eng_sk_mcp enable engineering-actions")
            yield self.message("tools/list", 6)
            yield self.message("tools/call", 7, name="eng_sk_execute", arguments={"request_id": "job"})

        output = StringIO()
        with patch("sys.stdin", messages()), redirect_stdout(output):
            with patch.object(operations, "continue_goal", return_value={"status": "VERIFIED"}) as run:
                action_mcp.serve(self.store)
                run.assert_called_once_with(self.store, "job", resume=False, via_mcp=True)
        replies = self.replies(output)
        self.assertEqual([tool["name"] for tool in replies[2]["result"]["tools"]], list(interface.tools()))
        self.assertEqual(replies[3]["result"], {})
        self.assertEqual(replies[4]["result"]["tools"], [])
        self.assertIn("disabled", replies[5]["error"]["message"])
        self.assertEqual([tool["name"] for tool in replies[6]["result"]["tools"]], list(interface.tools()))
        self.assertEqual(replies[7]["result"]["structuredContent"], {"status": "VERIFIED"})

    def test_action_connection_answers_after_a_line_with_too_many_levels(self):
        output = StringIO()
        lines = ["[" * 100000 + "]" * 100000 + "\n", "{broken\n", self.message("ping", 3)]
        with patch("sys.stdin", iter(lines)), redirect_stdout(output):
            action_mcp.serve(self.store)
        nested, broken, ping = map(json.loads, output.getvalue().splitlines())
        self.assertEqual((nested["id"], nested["error"]["code"], nested["error"]["message"]),
                         (None, -32602, "The request nests too many levels."))
        self.assertEqual((broken["id"], broken["error"]["code"]), (None, -32602))
        self.assertEqual((ping["id"], ping["result"]), (3, {}))

    def test_project_identity_is_shared_across_bound_subdirectory_launchers(self):
        from test_mcp_catalog import wave_environment

        wave = load_wave()
        if wave:
            project = wave["project"]
            interpreter = wave["interpreter"]
            env = wave_environment(wave, self.root)
            child = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="identity-", dir=project)))
        else:
            project, interpreter, env = self.project, sys.executable, None
            binder = ROOT / "installers/multiclient/adapter/bind_runtime.py"
            subprocess.run([interpreter, "-B", binder, "--project", project, "--runtime", ROOT],
                           cwd=project, check=True, capture_output=True)
            child = project / "subdirectory"
            child.mkdir()
        helper = project / ".engineering-skills/run.py"

        if wave:
            from functools import partial
            from test_harness import temporary_launcher_policy

            def installed_control(value, run=subprocess.run):
                reply = run([interpreter, "-B", helper, "scripts/eng_sk.py", "control",
                             f"/eng_sk_harness {value}"], cwd=project, env=env, check=True,
                            capture_output=True, text=True)
                return json.loads(reply.stdout)["policy"]["harness"]

            prior = installed_control("status")
            self.addCleanup(lambda: self.assertEqual(installed_control("status"), prior))
            apply = self.enterContext(temporary_launcher_policy(env, self.root))
            set_harness = partial(installed_control, run=partial(apply, subprocess.run))
        else:
            def set_harness(value):
                control(self.store, f"/eng_sk_harness {value}")

        set_harness("off")
        prefixes = [
            [ROOT / "scripts/eng_sk.py", "route"],
            [ROOT / "scripts/package.py", "route"],
            [ROOT / "installers/native/launch.py", "route"],
            [helper, "scripts/eng_sk.py", "route"],
        ]
        for prefix in prefixes:
            with self.subTest(prefix=prefix):
                reply = subprocess.run([interpreter, "-B", *prefix, "architect"], cwd=child,
                                       env=env, capture_output=True, text=True)
                self.assertEqual(reply.returncode, 2)
                self.assertIn("harness off", reply.stderr)
        set_harness("on")
        for prefix in prefixes:
            reply = subprocess.check_output([interpreter, "-B", *prefix, "architect"], cwd=child, env=env, text=True)
            data = json.loads(reply)
            self.assertEqual(data.get("route", data)["mode"], "wait")

    def test_two_unbound_knowledge_clients_sharing_data_keep_project_preferences(self):
        other = self.root / "other"
        other.mkdir()
        control(self.store, "/eng_sk_mcp disable engineering-knowledge")
        events = "\n".join((
            self.message("initialize", 1, protocolVersion="2025-06-18"),
            self.message("notifications/initialized"),
            self.message("tools/list", 2),
        )) + "\n"
        for project, expected in ((self.project, False), (other, True)):
            output = subprocess.check_output(
                [sys.executable, "-B", ROOT / "kb/resources.py", "mcp", "--data-root", ROOT],
                cwd=project, input=events, text=True,
            )
            tools = json.loads(output.splitlines()[1])["result"]["tools"]
            self.assertEqual(bool(tools), expected)

    def test_internal_evidence_uses_skill_permissions_independently_of_knowledge_mcp(self):
        control(self.store, "/eng_sk_mcp disable engineering-knowledge")
        contract = dict(term="fixture method", source="fixture")
        with patch("mcp_catalog.coordinator") as coordinator:
            reader = object()
            coordinator.return_value.__enter__.return_value = (reader, None)
            with patch.object(operations, "catalogue_evidence") as evidence:
                operations.evidence(contract, {}, store=self.store)
                evidence.assert_called_once()
                self.assertIs(evidence.call_args.args[0], reader)
            coordinator.assert_called_once()
            coordinator.reset_mock()
            control(self.store, "/eng_sk_skills disable knowledge-search")
            with self.assertRaisesRegex(ValueError, "disabled: knowledge-search"):
                operations.evidence(contract, {}, store=self.store)
            coordinator.assert_not_called()

    def test_explicit_knowledge_session_controls_only_its_connection(self):
        session = Store(self.project, session="isolated")
        control(session, "/eng_sk_mcp disable engineering-knowledge")
        events = "\n".join((
            self.message("initialize", 1, protocolVersion="2025-06-18"),
            self.message("notifications/initialized"),
            self.message("tools/list", 2),
        )) + "\n"
        for args, expected in (([], True), (["--session", "isolated"], False)):
            output = subprocess.check_output(
                [sys.executable, "-B", ROOT / "kb/resources.py", "mcp", *args],
                cwd=self.project, input=events, text=True,
            )
            tools = json.loads(output.splitlines()[1])["result"]["tools"]
            self.assertEqual(bool(tools), expected)

    @staticmethod
    def message(method, ident=None, **params):
        request = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            request["id"] = ident
        return json.dumps(request)

    @staticmethod
    def replies(output):
        return {row["id"]: row for row in map(json.loads, output.getvalue().splitlines())}

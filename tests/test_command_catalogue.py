"""Verify command metadata, parsing, launcher argument translation, and journal behavior."""

import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import commands, interface, policy
from harness.cli import command_parser, control, handoff_receipt, main, menu, prompt_hook
from harness.state import Store
from installers.native import activate_local


class CommandCatalogue(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.store = Store(self.root)
        self.store.base = self.root / "state"

    def test_delegate_contract_registers_one_terminal_mode_and_keeps_version_one(self):
        delegate = interface.find("delegate")
        modes = {field["name"]: field for field in delegate["inputs"] if field.get("exclusive") == "delegate-mode"}
        self.assertEqual({name: row["option"] for name, row in modes.items()},
                         {"build_return": "--build-return", "check": "--check"})
        self.assertEqual(delegate["worker_return"]["versions"], [1])
        self.assertEqual(set(delegate["worker_return"]["fields"]), {"assignment_digest", "read", "obligations", "written", "retained"})
        self.assertIn("query and distinct local document, helper or procedure sources", delegate["inputs"][0]["note"])
        args = command_parser().parse_args(["delegate", "--build-return"])
        self.assertTrue(args.build_return)
        self.assertFalse(args.check)

    def test_every_example_round_trips_through_the_terminal_wrapper(self):
        alias = "import json,sys; print(json.dumps(sys.argv[1:]))"
        with patch.object(activate_local, "launcher", return_value=[sys.executable, "-c", alias]):
            (wrapper, body, mode), = activate_local.changes(self.root, None, None, None)
        wrapper.parent.mkdir(parents=True)
        wrapper.write_bytes(body)
        wrapper.chmod(mode)
        self.assertEqual(len(commands.FAMILIES), 20)
        for family in commands.FAMILIES:
            for example in commands.examples(family):
                with self.subTest(example=example["line"]):
                    parsed = commands.parse(example["line"])
                    self.assertEqual((parsed.family, parsed.action, parsed.argument),
                                     (family, example["action"], example["argument"]))
                    args = json.loads(subprocess.check_output(
                        [wrapper, "--session", "demo", *example["terminal"][1:]],
                        cwd=self.root, text=True,
                    ))
                    self.assertEqual(args[:2], ["--session", "demo"])
                    if parsed.handler == "dreamon":
                        self.assertEqual(args[2:], example["terminal"][1:])
                    elif family == "plan":
                        self.assertEqual(args[2:], ["plan", example["argument"]])
                    else:
                        self.assertEqual(args[2], "control")
                        self.assertEqual(commands.parse(args[3]), parsed)

    def test_dreamon_project_controls_dispatch_and_keep_legacy_handler(self):
        for line, args in (
            ("/eng_sk_dreamon", []),
            ("/eng_sk_dreamon run", ["run"]),
            ("/eng_sk_dreamon on analyse engine", ["on", "analyse", "engine"]),
            ("/eng_sk_dreamon review", ["review"]),
            ("/eng_sk_dreamon report", ["report"]),
            ("/eng_sk_dreamon fix project", ["fix", "project"]),
        ):
            with self.subTest(line=line), patch("harness.dreamon_run.command", create=True) as launch:
                control(self.store, line)
                launch.assert_called_once_with(self.store, args, manual=False, deliver=None)
        with patch("harness.dreamon.control", return_value={"legacy": True}) as legacy:
            self.assertEqual(control(self.store, "/eng_sk_dreamon area run engine"), {"legacy": True})
            legacy.assert_called_once_with(self.store, "run", "engine", None)

    def test_dreamon_prompt_hook_refuses_repeat_and_previews_writes(self):
        event = dict(hook_event_name="UserPromptSubmit")
        with patch("harness.dreamon_run.command", create=True) as launch:
            for prompt in ("/eng_sk_dreamon on", "/eng_sk_dreamon implement", "/eng_sk_dreamon on automatic-full"):
                with self.subTest(prompt=prompt):
                    result = prompt_hook(self.store, dict(event, prompt=prompt))
                    self.assertEqual(json.loads(result["reason"])["status"], "PREVIEW")
            for prompt in ("/eng_sk_dreamon run --iterations 3", "/eng_sk_dreamon run --until-idle", "/eng_sk_dreamon review"):
                with self.subTest(prompt=prompt):
                    result = prompt_hook(self.store, dict(event, prompt=prompt))
                    self.assertEqual(json.loads(result["reason"])["status"], "BLOCKED")
            for prompt in ("/eng_sk_dreamon invalid", "/eng_sk_dreamon capture\n/eng_sk_dreamon on"):
                with self.subTest(prompt=prompt):
                    result = prompt_hook(self.store, dict(event, prompt=prompt))
                    self.assertEqual(result["decision"], "block")
                    self.assertIn("/eng_sk_help dreamon", result["reason"])
            launch.assert_not_called()

    def test_dreamon_cli_manual_loop_requires_current_direct_terminal_confirmation(self):
        fixtures = (
            (["/eng_sk_dreamon", "run", "--iterations", "2"], True, True, True),
            (["--session", "demo", "/eng_sk_dreamon", "run", "--until-idle"], True, True, True),
            (["/eng_sk_dreamon", "run", "--until-idle"], True, False, False),
            (["/eng_sk_dreamon", "run", "--until-idle"], False, True, False),
            (["control", "/eng_sk_dreamon run --until-idle"], True, True, False),
            (["/eng_sk_dreamon", "run"], True, True, False),
        )
        for argv, process, tty, expected in fixtures:
            with self.subTest(argv=argv, process=process, tty=tty), \
                    patch("harness.cli.Store", return_value=self.store), \
                    patch("sys.argv", ["eng_sk", *argv]), \
                    patch("sys.stdin.isatty", return_value=tty), \
                    patch("sys.stderr.isatty", return_value=tty), \
                    patch("harness.cli.confirm_dreamon", return_value=True) as confirm, \
                    patch("harness.dreamon_run.command", create=True, return_value={"status": "IDLE"}) as launch, \
                    patch("builtins.print"):
                self.assertEqual(main(None if process else argv), 0)
                self.assertIs(launch.call_args.kwargs["manual"], expected)
                self.assertEqual(confirm.call_count, int(expected))
                self.assertEqual(launch.call_args.kwargs["deliver"] is not None, expected)

    def test_dreamon_menu_confirms_writes_and_grants_repeat_only_to_a_loop(self):
        lines = ["/eng_sk_dreamon run --iterations 3", "/eng_sk_dreamon status", "/eng_sk_dreamon on",
                 "/eng_sk_dreamon run --until-idle", "exit"]
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch("builtins.input", side_effect=lines), patch("builtins.print"), \
                patch("harness.cli.confirm_dreamon", side_effect=[False, True, True]) as confirm, \
                patch("harness.dreamon_run.command", return_value={"status": "OK"}) as launch:
            self.assertEqual(menu(self.store), 0)
        self.assertEqual(confirm.call_count, 3)
        self.assertEqual([(call.args[1], call.kwargs["manual"]) for call in launch.call_args_list],
                         [(["status"], False), (["on"], False), (["run", "--helpers", "0", "--until-idle"], True)])

    def test_dreamon_cli_rejects_declined_confirmation(self):
        with patch("harness.cli.Store", return_value=self.store), \
                patch("sys.argv", ["eng_sk", "/eng_sk_dreamon", "run", "--iterations", "2"]), \
                patch("sys.stdin.isatty", return_value=True), patch("sys.stderr.isatty", return_value=True), \
                patch("harness.cli.confirm_dreamon", return_value=False), \
                patch("harness.dreamon_run.command", create=True) as launch, patch("builtins.print"):
            self.assertEqual(main(), 1)
            launch.assert_not_called()

    def test_only_prefixed_slash_names_and_distinct_stage_area_export_routes(self):
        slash = set()
        for family in commands.FAMILIES:
            for example in commands.examples(family):
                line = example["line"]
                if line.startswith("/"):
                    self.assertTrue(line.startswith("/eng_sk_"))
                    self.assertNotIn(line.casefold(), slash)
                    slash.add(line.casefold())
        self.assertIsNone(commands.recognized_family("/dreamon"))
        self.assertIsNone(commands.recognized_family("/dreamon run"))
        for verb in ("status", "review", "stats", "report"):
            self.assertEqual(commands.parse("/eng_sk_dreamon " + verb).effect, "read")
        export = commands.parse("/eng_sk_dreamon export stats")
        self.assertEqual((export.dreamon_args, export.action, export.effect), (None, "stats", "write"))

    def test_ambiguous_or_malformed_arguments_never_reach_a_handler(self):
        event = dict(hook_event_name="UserPromptSubmit")
        with patch("harness.dreamon_run.command") as stage, patch("harness.dreamon.control") as legacy:
            for suffix in ("on engine", "run memory", "off project", "run --area", "area run",
                           "run --area project engine", "run --iterations 0", "run --iterations 3 --until-idle",
                           "fix --until-idle", "capture --area --area", "export", "review report", "report on"):
                line = "/eng_sk_dreamon " + suffix
                with self.subTest(line=line):
                    with self.assertRaises(ValueError):
                        control(self.store, line)
                    result = prompt_hook(self.store, dict(event, prompt=line))
                    self.assertEqual(result["decision"], "block")
                    self.assertIn("/eng_sk_help dreamon", result["reason"])
            for line in ("/dreamon run", "/other fix", "/dreamon stats"):
                result = prompt_hook(self.store, dict(event, prompt=line))
                self.assertNotEqual(result.get("decision"), "block")
            stage.assert_not_called()
            legacy.assert_not_called()

    def test_scope_and_stage_dispatch_for_each_area(self):
        for area in commands.AREAS:
            for verb in ("on", "off", "run", "analyse", "implement", "fix", "status"):
                with self.subTest(verb=verb, area=area):
                    result = commands.parse(f"/eng_sk_dreamon {verb} --area {area}")
                    self.assertEqual(result.dreamon_args, (verb, area))
            for verb in ("on", "off", "run", "auto on", "auto off"):
                result = commands.parse(f"/eng_sk_dreamon area {verb} {area}")
                self.assertIsNone(result.dreamon_args)
                self.assertEqual(result.argument, area)

    def test_menu_accepts_terminal_spelling_and_keeps_area_preview_unambiguous(self):
        lines = ["eng_sk /eng_sk_dreamon on --area engine", "no", "eng_sk /eng_sk_dreamon run engine",
                 "eng_sk /eng_sk_dreamon off --area knowledge", "apply 01234567",
                 "eng_sk /eng_sk_dreamon area on memory", "no", "exit"]
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch("builtins.input", side_effect=lines), patch("builtins.print") as output, \
                patch("harness.cli.secrets.token_hex", return_value="01234567"), \
                patch("harness.dreamon_run.command", return_value={"status": "OK"}) as stage, \
                patch("harness.dreamon.control") as legacy:
            self.assertEqual(menu(self.store), 0)
            stage.assert_called_once_with(self.store, ["off", "knowledge"], manual=False, deliver=None)
            legacy.assert_not_called()
        printed = [str(args[0]) for args, _ in output.call_args_list if args]
        self.assertIn("DreamOn command: /eng_sk_dreamon on --area engine", printed)
        self.assertIn("DreamOn command: /eng_sk_dreamon off --area knowledge", printed)
        self.assertTrue(any("Ambiguous area command" in line for line in printed))

    def test_duplicate_invalid_prefix_and_unknown_handler_fail_validation(self):
        good = json.loads(commands.PATH.read_bytes())
        path = self.root / "catalogue.json"
        path.write_text(json.dumps({**good, "families": [*good["families"], good["families"][0]]}),
                        encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            commands.load(path)
        for key, value, message in (
            ("slash", "/eng_help", "invalid engineering slash name"),
            ("handler", "missing", "missing command handler"),
        ):
            with self.subTest(key=key):
                path.write_text(json.dumps({**good, "families": [
                    {**good["families"][0], key: value}, *good["families"][1:],
                ]}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    commands.load(path)
        case_conflict = good["families"][0]["routes"][0].copy()
        case_conflict["suffix"] = "ON"
        good["families"][0]["routes"].append(case_conflict)
        path.write_text(json.dumps(good), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "case-ambiguous"):
            commands.load(path)

    def test_help_and_status_preserve_absent_and_legacy_journals(self):
        self.assertEqual(len(control(self.store, "/eng_sk_help")["families"]), 20)
        control(self.store, "/eng_sk_status")
        self.assertFalse(self.store.base.exists())
        self.store.base.mkdir(mode=0o700)
        journal = self.store.base / "state.json"
        state = self.store.empty()
        state["services"]["NodeA"] = dict(enabled=False, endpoint="https://private.example", available=True)
        state["active"]["cad-projection"] = "fixture-r1"
        journal.write_text(json.dumps(state, indent=4) + "\n", encoding="utf-8")
        journal.chmod(0o600)
        before = journal.read_bytes()
        control(self.store, "/eng_sk_help")
        status = control(self.store, "/eng_sk_status")
        self.assertEqual(status["active_readers"], {"cad-projection": "fixture-r1"})
        self.assertEqual(status["disabled"]["services"], ["NodeA"])
        self.assertEqual(status["service_observations"]["NodeA"]["observed"], "UNKNOWN")
        self.assertNotIn("private.example", json.dumps(status))
        self.assertEqual(journal.read_bytes(), before)
        self.assertFalse((journal.parent / "state.lock").exists())

    def test_status_returns_only_boolean_declarations_or_unknown(self):
        observations = {
            "TrueNode": (True, True),
            "FalseNode": (False, False),
            "UnknownNode": (None, "UNKNOWN"),
            "MalformedNode": ({"endpoint": "private-observation"}, "UNKNOWN"),
            "TextNode": ("private-text", "UNKNOWN"),
            "NumericNode": (1, "UNKNOWN"),
        }
        with self.store.transaction() as state:
            for node, (available, _) in observations.items():
                state["services"][node] = {
                    "enabled": True, "available": available,
                    "endpoint": "private-endpoint", "credential_ref": "private-credential",
                }
            state["services"]["AbsentNode"] = {"enabled": False}
        status = control(self.store, "/eng_sk_status")
        for node, (_, expected) in observations.items():
            with self.subTest(node=node):
                actual = status["service_observations"][node]
                self.assertEqual(actual, {
                    "declared_available": expected, "enabled": True, "observed": "UNKNOWN",
                })
                if type(expected) is bool:
                    self.assertIs(actual["declared_available"], expected)
        self.assertEqual(status["service_observations"]["AbsentNode"], {
            "declared_available": "UNKNOWN", "enabled": False, "observed": "UNKNOWN",
        })
        self.assertEqual(status["effective"]["locations"], ["external", "host", "lan", "local"])
        self.assertNotIn("private-", json.dumps(status))

    def test_menu_terminal_equivalents_preserve_only_applicable_session(self):
        session = "demo $(literal)"
        store = Store(self.root, session=session)
        store.base = self.store.base
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("builtins.input", return_value="exit"), patch("builtins.print") as output:
                self.assertEqual(menu(store), 0)
        printed = [args[0] for args, _ in output.call_args_list]
        for name, family in commands.FAMILIES.items():
            rendered = commands.terminal_examples(name, session=session)
            self.assertIn("  " + "  ".join(rendered), printed)
            scope = ["--session", session] if "session" in family["scopes"] else []
            expected = [
                ["eng_sk", *([] if example["host"] else scope), *example["terminal"][1:]]
                for example in commands.examples(name)
            ]
            self.assertEqual([shlex.split(line) for line in rendered], expected)

    def test_result_metadata_matches_command_handlers(self):
        with self.store.transaction() as state:
            state["providers"]["provider"] = dict(id="provider", protocol="json-http", enabled=False)
            state["services"]["service"] = dict(
                id="service", provider="provider", endpoint="https://example.test",
                location="external", trust="test", enabled=False,
            )
            state["models"]["deployment"] = dict(id="deployment", service="service", enabled=False)

        case = {
            "version": 1, "project": "test", "request_id": "test-plan",
            "revision": "1", "purpose": "test", "decision": "fixture",
            "intended_result": "test the output", "stop_condition": "output exists",
        }
        (self.root / "CASE.json").write_text(json.dumps(case), encoding="utf-8")
        registry_ids = {"providers": "provider", "services": "service", "models": "deployment"}
        for name, family in commands.FAMILIES.items():
            with self.subTest(name=name):
                slash = family["slash"]
                if name in registry_ids:
                    self.assertTrue(family["result_id_map"])
                    result = control(self.store, f"{slash} list")
                    self.assertEqual(set(result), {registry_ids[name]})
                    self.assertEqual(set(control(self.store, f"{slash} add")),
                                     set(family["record_form_fields"]))
                elif name == "routing":
                    self.assertTrue(family["result_id_map"])
                    self.assertEqual(set(control(self.store, slash)), {"deployment"})
                else:
                    line = {
                        "harness": f"{slash} status", "llm": f"{slash} status",
                        "vpn": f"{slash} status", "classifier": f"{slash} status",
                        "vectors": f"{slash} status", "plan": f"{slash} CASE.json",
                        "skills": f"{slash} list", "mcp": f"{slash} list", "hook": f"{slash} status",
                        "dreamon": f"{slash} status", "memory": f"{slash} stats", "knowledge": f"{slash} stats",
                    }.get(name, slash)
                    self.assertEqual(set(control(self.store, line)), set(family["result_fields"]))

    def test_registry_families_change_and_remove_an_entry_and_state_their_effect(self):
        for name in ("providers", "services", "models"):
            with self.subTest(name=name):
                routes = {row["action"]: row for row in commands.FAMILIES[name]["routes"]}
                self.assertEqual(set(routes), {"list", "add", "enable", "disable", "update", "remove"})
                self.assertTrue(commands.parse(f"/eng_sk_{name} update Example.ID").accepts_record)
                self.assertFalse(commands.parse(f"/eng_sk_{name} remove Example.ID").accepts_record)
        skills = Path(__file__).resolve().parents[1] / "skills"
        self.assertIn("A model call with an unknown result disables its deployment",
                      (skills / "eng_sk_models/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("The command contacts no service.", (skills / "eng_sk_refresh/SKILL.md").read_text(encoding="utf-8"))

    def test_the_receipt_of_a_removed_entry_says_removed(self):
        control(self.store, "/eng_sk_providers add", dict(id="p", protocol="json-http"))
        for action, expected in (("enable", (True, True)), ("disable", (False, False)), ("remove", ("remove", "removed"))):
            line = f"/eng_sk_providers {action} p"
            receipt = handoff_receipt(commands.parse(line), "project", control(self.store, line))
            self.assertEqual((receipt["requested"], receipt["effective"]), expected)

    def test_absent_library_without_a_lock_file_changes_no_setting(self):
        from harness import local_models

        for family, library in (("classifier", "spacy"), ("vectors", "torch")):
            with self.subTest(family=family), \
                    patch.dict("os.environ", XDG_CONFIG_HOME=str(self.root), XDG_CACHE_HOME=str(self.root)), \
                    patch.object(local_models, "ROOT", self.root), \
                    patch("importlib.util.find_spec", return_value=None):
                before = local_models.settings()
                with self.assertRaisesRegex(ValueError, library + ".* absent"):
                    control(self.store, f"/eng_sk_{family} on")
                self.assertEqual(local_models.settings(), before)
                self.assertFalse(local_models.settings_path().exists())
        text = commands.FAMILIES["classifier"]["routes"][0]["summary"]
        self.assertIn("Without this file, the command names the library and changes no setting.", text)

    def test_menu_previews_and_only_applies_after_explicit_confirmation(self):
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("builtins.input", side_effect=["/eng_sk_harness off", "apply", "exit"]), patch("builtins.print"):
                self.assertEqual(menu(self.store), 0)
            self.assertFalse(self.store.base.exists())
            with patch("harness.cli.secrets.token_hex", return_value="1357abcd"):
                with patch("builtins.input", side_effect=["/eng_sk_harness off\napply 1357abcd", "exit"]), patch("builtins.print"):
                    self.assertEqual(menu(self.store), 0)
                self.assertFalse(self.store.base.exists())
                with patch("builtins.input", side_effect=["/eng_sk_harness off", "apply 1357abcd", "exit"]), patch("builtins.print"):
                    self.assertEqual(menu(self.store), 0)
        self.assertFalse(control(self.store, "/eng_sk_harness status")["policy"]["harness"])

    def test_the_menu_shows_the_areas_and_changes_one_after_the_confirmation(self):
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch("harness.cli.secrets.token_hex", return_value="1357abcd"), patch("builtins.print") as output, \
                patch("builtins.input", side_effect=["/eng_sk_dreamon area on engine", "no", "/eng_sk_dreamon area on engine", "apply 1357abcd", "exit"]):
            self.assertEqual(menu(self.store), 0)
        printed = [str(args[0]) for args, _ in output.call_args_list if args]
        self.assertTrue(any("agent assistance" in line and "fix=on" in line for line in printed))
        self.assertEqual([line.split(", agent assistance")[0] for line in printed if line.startswith("/eng_sk_dreamon")],
                         [f"/eng_sk_dreamon  stage settings off, legacy areas {value}" for value in ("off", "off", "engine")])
        self.assertIn(("dreamon area on", "RECORDED", True, True), [(row["action"], row["outcome"], row["requested"], row["effective"]) for row in
                                                              (json.loads(line) for line in printed if line.startswith('{"action"'))])

    def test_menu_rejects_shell_syntax_and_noninteractive_runs_exit(self):
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True):
            with patch("builtins.input", side_effect=["/eng_sk_models enable Example;ID", "exit"]), patch("builtins.print") as output:
                self.assertEqual(menu(self.store), 0)
                output.assert_any_call("paste a command without shell syntax")
        with patch("sys.stdin.isatty", return_value=False), patch("builtins.input") as prompt, patch("builtins.print") as output:
            self.assertEqual(menu(self.store), 0)
            self.assertEqual(output.call_count, 20)
            prompt.assert_not_called()
        self.assertFalse(self.store.base.exists())

    def test_aliases_preserve_argument_case_and_require_whole_lines(self):
        self.assertEqual(policy.parse_control("engineering mcp Disable Open.AI", origin="operator"),
                         ("mcp", "disable", "Open.AI"))
        for line in (
            '"ENGINEERING HELP"', "text ENGINEERING HELP", "ENGINEERING HELP\n",
            "ENGINEERING HOOK OFF NOW", "ENGINEERING MCP ENABLE A B",
            "/eng_sk_skills status -wrong", "/eng_sk_plan",
        ):
            with self.subTest(line=line), self.assertRaises(ValueError):
                commands.parse(line)

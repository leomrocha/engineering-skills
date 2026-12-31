import json
import os
import shutil
import shlex
from pathlib import Path
import subprocess
import sys
import time
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness import cli, commands, components
from harness.session_start import EVENT, HELPER, ROUTER, SOURCES, pins
from harness import state as state_module
from harness.state import Store
from installers.native import activate_local, build, component_controls
from phase1_wave_fixture import WAVE_ENV, absolute_path, load_wave, verify_digest

SESSION = "019a5e89-ec87-7b11-9afd-2d955a17be03"



def call(bound, source="startup", **overrides):
    _, cwd, _, pin = bound
    event = dict(hook_event_name=EVENT, session_id=SESSION, source=source, cwd=str(cwd))
    event.update(overrides)
    return subprocess.run(
        [sys.executable, "-I", "-B", str(ROOT / activate_local.SESSION_ADAPTER), "project", *pin],
        cwd=cwd, input=json.dumps(event), text=True, capture_output=True, check=True, timeout=5,
    )


class SessionStartTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp_path = Path(temp.name).resolve()
        self.tmp_path = tmp_path
        home = tmp_path / "home"
        home.mkdir()
        env = patch.dict(os.environ, HOME=str(home), CODEX_HOME=str(home / ".codex"),
                         XDG_STATE_HOME=str(home / "state"), ENGINEERING_SKILLS_RUNTIME="/ignored",
                         ENGINEERING_SKILLS_BINDING="/ignored")
        env.start()
        self.addCleanup(env.stop)
        if WAVE_ENV in os.environ:
            self.enterContext(patch.dict(os.environ, ENGINEERING_SKILLS_STATE="_local/state"))
            self.enterContext(patch.object(state_module, "STATE_FOLDER", "_local/state"))
        project = tmp_path / "space project"
        private = project / ".engineering-skills"
        nested = project / "nested path"
        nested.mkdir(parents=True)
        identity = pins(ROOT)
        runtime = private / "runtime" / (identity[0] + "-000000000000")
        for item in (ROUTER, HELPER, Path("engineering-package.json")):
            target = runtime / item
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / item).read_bytes())
        # If the startup handler imports project code the tests must fail.
        (nested / "harness.py").write_text("raise RuntimeError('project import')")
        (private / "run.py").write_bytes((ROOT / HELPER).read_bytes())
        (private / "binding.json").write_text(json.dumps({
            "scope": "project", "code_binding_version": 1, "package_version": identity[0],
            "runtime_helper_sha256": identity[2], "runtime_path": runtime.relative_to(project).as_posix(),
        }))
        (project / ".codex").mkdir()
        owner = activate_local.session_ownership(project, ROOT, identity)
        receipt = project / activate_local.SESSION_OWNER
        receipt.write_text(json.dumps(owner))
        receipt.chmod(0o600)
        config = project / ".codex/hooks.json"
        config.write_text(json.dumps({"hooks": {EVENT: [{"hooks": [owner["handler"]]}]}}))
        self.bound = project, nested, runtime, identity


    def test_project_only_activation_keeps_existing_hooks_and_shared_launcher_mode(self):
        project, _, _, _ = self.bound
        target = project / ".codex/hooks.json"
        before = activate_local.current(target)
        binary = Path.home() / ".local/bin/eng_sk"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(activate_local.launcher_change(Path.home())[1])
        binary.chmod(0o600)
        launcher_before = activate_local.current(binary)
        stage = project / "hook-stage"
        approval = activate_local.preview(stage, project=project, session_project=project,
                                          project_only=True)["approval"]
        activate_local.install(stage, approval)
        self.assertEqual(set(json.loads(target.read_text())["hooks"]), {"SessionStart", "UserPromptSubmit", *activate_local.LIFECYCLE_EVENTS["codex"]})
        self.assertTrue(call(self.bound).stdout)
        activate_local.install(stage, approval, rollback=True)
        self.assertEqual(activate_local.current(target), before)
        self.assertEqual(activate_local.current(binary), launcher_before)
        self.assertFalse((Path.home() / ".local/state/engineering-skills-activation").exists())

    def test_project_only_startup_keeps_unrelated_hook_and_rechecks_binding(self):
        project, _, _, _ = self.bound
        (project / activate_local.SESSION_OWNER).unlink()
        target = project / ".codex/hooks.json"
        target.write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "echo independent"}]}]}}))
        original = activate_local.current(target)
        stage = project / "hook-stage"
        approval = activate_local.preview(stage, session_project=project, project_only=True)["approval"]
        binding = project / ".engineering-skills/binding.json"
        prior = binding.read_text()
        binding.write_text(prior + " ")
        with self.assertRaisesRegex(ValueError, "startup input changed"):
            activate_local.install(stage, approval)
        self.assertEqual(activate_local.current(target), original)
        binding.write_text(prior)
        activate_local.install(stage, approval)
        self.assertEqual(set(json.loads(target.read_text())["hooks"]), {"SessionStart", "PreToolUse"})
        self.assertTrue(call(self.bound).stdout)
        activate_local.install(stage, approval, rollback=True)
        self.assertEqual(activate_local.current(target), original)
        self.assertFalse((Path.home() / ".local").exists())

    def test_recover_matching_session_work_without_authority(self):
        from harness import session_start

        store = Store(self.bound[0], SESSION)
        with store.transaction() as state:
            for n in range(120):
                ident = f"proposal-{n}"
                state["jobs"][ident] = dict(request_id=ident, operation="audit", status="INTERRUPTED",
                    actor=store.actor, project=store.key, session=SESSION, revision="method-A", completed=n,
                    request=dict(conditions=dict(object="pump"), input={"value": 1}, conversation="never disclose"))
            state["jobs"]["other"] = dict(state["jobs"][ident], request_id="other", session="another",
                                           request=dict(conditions=dict(object="unrelated secret")))
        long_id = "long-task-" + "x" * 320
        with store.transaction() as state:
            state["jobs"][long_id] = dict(state["jobs"]["proposal-119"], request_id=long_id, completed=120)
        for event in ("startup", "resume", "compact"):
            result = call(self.bound, event)
            context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn(f"eng_sk --session {SESSION} status {long_id}", context)
            summary, _ = json.JSONDecoder().raw_decode(context.split(session_start.RECORDED, 1)[1])
            self.assertEqual(summary["unfinished"][0]["task"], long_id)
            self.assertIn("unfinished_omitted", context)
            self.assertIn(session_start.NO_PERMISSION, context)
            self.assertNotIn("never disclose", context)
            self.assertNotIn("unrelated secret", context)
        clean = {key: value for key, value in os.environ.items()
                 if key not in {"ENGINEERING_SKILLS_RUNTIME", "ENGINEERING_SKILLS_BINDING"}}
        def invoke(command, *extra):
            done = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), *shlex.split(command)[1:], *extra],
                cwd=store.project, env=clean, text=True, capture_output=True,
            )
            self.assertIn(done.returncode, (0, 1), done.stderr)
            return json.loads(done.stdout)

        task = invoke(summary["unfinished"][0]["open_task"])
        self.assertEqual(task["status"], "INTERRUPTED")
        self.assertIn(long_id, json.dumps(task))
        self.assertEqual(invoke(summary["next"], "--limit", "all")["context"]["unfinished"]["total"], 121)
        cli.control(store, "/eng_sk_hook session off")
        self.assertFalse(call(self.bound, "resume").stdout)

    def test_recover_direct_reports_and_only_pointers_to_another_session(self):
        from harness import operations, session_start

        project = self.bound[0]
        operations.record_work(Store(project), dict(id="external", object="confidential sheet", result="unshared"))
        for source in ("startup", "resume", "compact"):
            context = json.loads(call(self.bound, source).stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("other_sessions_next", context)
            self.assertIn("eng_sk recall", context)
            self.assertNotIn("confidential sheet", context)
            self.assertNotIn("unshared", context)
        store = Store(project, SESSION)
        operations.record_work(store, dict(id="mine", object="sensor", result="See /private/trace.log"))
        self.assertFalse(store.snapshot()["jobs"])
        context = json.loads(call(self.bound, "resume").stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("reported:mine", context)
        self.assertIn("REPORTED", context)
        self.assertNotIn("/private/trace.log", context)
        self.assertIn(session_start.NO_PERMISSION, context)

    def test_damaged_router_starts_no_collector(self):
        from harness import capture, session_start

        project, nested, runtime, pins_ = self.bound
        with Store(project, SESSION).transaction() as state:
            state["dreamon_stages"] = dict(enabled=True)
        raw = json.dumps(dict(hook_event_name=EVENT, session_id=SESSION, source="resume", cwd=str(nested))).encode()
        with patch.object(capture, "start_collect") as start:
            prior = Path.cwd()
            self.addCleanup(os.chdir, prior)
            os.chdir(nested)
            (runtime / ROUTER).write_text("wrong")
            with self.assertRaises(ValueError):
                session_start.context(ROOT, raw, "project", *pins_)
            start.assert_not_called()
            (runtime / ROUTER).write_bytes((ROOT / ROUTER).read_bytes())
            self.assertTrue(session_start.context(ROOT, raw, "project", *pins_))
            start.assert_called_once()

    def test_full_router_for_every_valid_source(self):
        for event in [*sorted(SOURCES), "compact"]:
            with self.subTest(event=event):
                self.verify_source(self.bound, event)

    def verify_source(self, bound, event):
        start = time.monotonic()
        proc = call(bound, event)
        assert time.monotonic() - start < 5
        output = json.loads(proc.stdout)["hookSpecificOutput"]
        assert output["hookEventName"] == EVENT
        prefix, _, body = output["additionalContext"].partition("\n")
        assert prefix == f"[Engineering Router {bound[3][0]} sha256={bound[3][1]}]"
        assert body.encode() == (ROOT / ROUTER).read_bytes()
        assert not proc.stderr
        assert not (Path.home() / "state").exists()


    def test_bad_event_leaves_stdout_empty(self):
        for changed in ({"hook_event_name": "UserPromptSubmit"}, {"session_id": "../bad"},
                        {"source": "other"}, {"source": ["startup"]}, {"cwd": "."}, {"cwd": "/"}):
            with self.subTest(changed=changed):
                self.verify_bad_event(self.bound, changed)

    def verify_bad_event(self, bound, changed):
        proc = call(bound, **changed)
        assert proc.stdout == ""
        assert proc.stderr == "ENGINEERING_SESSION_START_UNAVAILABLE\n"


    def test_fail_closed_and_recover(self):
        for failure in ("version", "router", "helper", "binding", "symlink", "duplicate",
                        "state", "duplicate-state"):
            with self.subTest(failure=failure):
                self.verify_failure(self.bound, failure)

    def verify_failure(self, bound, failure):
        project, nested, runtime, _ = bound
        config_path = project / ".codex/hooks.json"
        if failure == "version":
            target = runtime / "engineering-package.json"
            value = json.loads(target.read_bytes())
            value["version"] = "0.0.0"
            data = json.dumps(value).encode()
        elif failure == "router":
            target, data = runtime / ROUTER, b"tampered"
        elif failure == "helper":
            target, data = project / ".engineering-skills/run.py", b"tampered"
        elif failure == "binding":
            target, data = project / ".engineering-skills/binding.json", b'{"scope": "project", "scope": "project"}'
        elif failure == "symlink":
            target, data = runtime / ROUTER, None
        elif failure == "duplicate":
            target = config_path
            value = json.loads(target.read_bytes())
            value["hooks"][EVENT] *= 2
            data = json.dumps(value).encode()
        else:
            store = Store(project, SESSION)
            with store.transaction() as state:
                state["preferences"]["harness"] = False
            target = store.base / "state.json"
            data = (b"broken" if failure == "state" else target.read_bytes().replace(
                b'"harness":false', b'"harness":false,"harness":true'))
        prior = target.read_bytes()
        if data is None:
            target.unlink()
            target.symlink_to(ROOT / ROUTER)
        else:
            target.write_bytes(data)
        assert call(bound).stdout == ""
        if data is None:
            target.unlink()
        if failure in ("state", "duplicate-state"):
            target.unlink()
        else:
            target.write_bytes(prior)
        assert call(bound).stdout


    def test_preference_and_policy_are_independent(self):
        bound = self.bound
        project = bound[0]
        store = Store(project)
        for command in ("/eng_sk_hook off", "/eng_sk_hook session off"):
            cli.control(store, command)
            assert bool(call(bound).stdout) == (command == "/eng_sk_hook off")
        assert cli.control(store, "/eng_sk_hook status")["entries"][0]["id"] == components.HOOK
        status = cli.control(store, "/eng_sk_hook session status")["entries"][0]
        assert status["effective_permission"] is False
        assert status["configured_owner"] == "project"
        assert status["registration"] == "attached"
        assert status["host_trust"] == "UNKNOWN"
        assert status["expected_router_sha256"] == bound[3][1]
        cli.control(store, "/eng_sk_hook session on")
        assert call(bound).stdout
        private = project / ".engineering-skills"
        (private / "component-policy.json").write_text('{"components":{"skills":{"engineering-router":false}}}')
        assert call(bound).stdout == ""
        (private / "component-policy.json").unlink()
        (private / "policy.json").write_text('{"locations":["host"]}')
        assert call(bound).stdout == ""
        (private / "policy.json").unlink()
        cli.control(store, "/eng_sk_harness off")
        assert call(bound).stdout == ""


    def test_project_session_detach_attach_preserves_prompt_bytes(self):
        bound = self.bound
        project = bound[0]
        store = Store(project)
        target = project / ".codex/hooks.json"
        spec = json.loads(target.read_bytes())
        spec["hooks"]["UserPromptSubmit"] = [{"hooks": [{"type": "command", "command": "echo independent"}]}]
        original = json.dumps(spec, indent=4).encode()
        target.write_bytes(original)
        target.chmod(0o640)
        detach = commands.parse("/eng_sk_hook session detach")
        preview = component_controls.preview(store, detach)
        assert preview["before"][0] != preview["after"][0]
        component_controls.apply(store, detach, preview["approval"])
        after = target.read_bytes()
        assert json.loads(after)["hooks"]["UserPromptSubmit"] == spec["hooks"]["UserPromptSubmit"]
        assert call(bound).stdout == ""
        attach = commands.parse("/eng_sk_hook session attach")
        component_controls.apply(store, attach, component_controls.preview(store, attach)["approval"])
        assert target.read_bytes() == original
        assert target.stat().st_mode & 0o777 == 0o640
        assert call(bound).stdout


    def test_plugin_options_and_project_runtime_pin(self):
        bound = self.bound
        tmp_path = self.tmp_path
        wave = load_wave(required=("native_artifacts",))
        plugin = wave["native_artifacts"]["codex"]["path"] if wave else tmp_path / "marketplace"
        if not wave:
            build.build(plugin, "codex", prompt_hook=True, session_hook=True)
        installed = plugin / "plugins/engineering-skills"
        hooks = json.loads((installed / "hooks/hooks.json").read_bytes())["hooks"]
        assert list(hooks) == [EVENT, "UserPromptSubmit", *activate_local.LIFECYCLE_EVENTS["codex"]]
        assert '"${PLUGIN_ROOT:?}/installers/native/codex_session_start.py"' in hooks[EVENT][0]["hooks"][0]["command"]
        assert (installed / ROUTER).read_bytes() == (ROOT / ROUTER).read_bytes()
        project, _, runtime, pin = bound
        assert component_controls.observed_session_hook(Store(project))["expected_router_sha256"] == pin[1]
        # The source release changes before the selected project runtime changes.
        assert not call((project, bound[1], runtime, ("0.0.0", *pin[1:]))).stdout

    def test_project_activation_rolls_back_original_prompt_and_unrelated_hooks(self):
        project, _, _, _ = self.bound
        target = project / ".codex/hooks.json"
        owner_path = project / activate_local.SESSION_OWNER
        owner_path.unlink()
        prompt = activate_local.hook_ownership(project, shlex.join(activate_local.launcher()))
        prompt_path = project / activate_local.HOOK_OWNER
        prompt_bytes = json.dumps(prompt).encode()
        prompt_path.write_bytes(prompt_bytes)
        prompt_path.chmod(0o600)
        prior = json.dumps({"hooks": {
            "UserPromptSubmit": [{"hooks": [prompt["handler"]]}],
            "PreToolUse": [{"hooks": [{"type": "command", "command": "echo independent"}]}],
            "SessionStart": [{"hooks": [{"type": "command", "command": "echo other"}]}],
        }}, ensure_ascii=False, indent=4).encode()
        target.write_bytes(prior)
        target.chmod(0o640)
        stage = self.tmp_path / "session stage"
        preview = activate_local.preview(stage, session_project=project)
        activate_local.install(stage, preview["approval"])
        after = json.loads(target.read_bytes())
        self.assertEqual(after["hooks"]["UserPromptSubmit"], json.loads(prior)["hooks"]["UserPromptSubmit"])
        self.assertEqual(after["hooks"]["PreToolUse"], json.loads(prior)["hooks"]["PreToolUse"])
        self.assertEqual(len(after["hooks"][EVENT]), 2)
        self.assertEqual(prompt_path.read_bytes(), prompt_bytes)
        self.assertTrue(call(self.bound).stdout)
        activate_local.install(stage, preview["approval"], rollback=True)
        self.assertEqual(target.read_bytes(), prior)
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)
        self.assertEqual(prompt_path.read_bytes(), prompt_bytes)
        self.assertFalse(owner_path.exists())

    def test_plugin_injects_without_binding_and_refuses_duplicate_project_owner(self):
        wave = load_wave(required=("native_artifacts",))
        destination = wave["native_artifacts"]["codex"]["path"] if wave else self.tmp_path / "plugin marketplace"
        if not wave:
            build.build(destination, "codex", session_hook=True)
        profile = Path.home() / ".codex"
        install = profile / "plugins/cache/engineering-local/engineering-skills" / self.bound[3][0]
        shutil.copytree(destination / "plugins/engineering-skills", install)
        (profile / "config.toml").write_text('[plugins."engineering-skills@engineering-local"]\nenabled = true\n')
        project = self.tmp_path / "unbound project"
        cwd = project / "nested path"
        cwd.mkdir(parents=True)
        (project / ".codex").mkdir()
        spec = json.loads((install / "hooks/hooks.json").read_bytes())
        command = spec["hooks"][EVENT][0]["hooks"][0]["command"]
        event = json.dumps(dict(hook_event_name=EVENT, session_id=SESSION, source="startup", cwd=str(cwd)))

        def run():
            return subprocess.run(["/bin/sh", "-c", command], cwd=cwd,
                                  env=dict(os.environ, PLUGIN_ROOT=str(install)), text=True,
                                  input=event, capture_output=True, check=True, timeout=5)

        result = json.loads(run().stdout)
        self.assertIn((ROOT / ROUTER).read_text(), result["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(component_controls.observed_session_hook(Store(project))["configured_owner"], "plugin")
        profile_conf = profile / "config.toml"
        prior = profile_conf.read_text()
        profile_conf.write_text(prior + "[[skills.config]]\n"
                                + "path = " + json.dumps(str(install / ROUTER)) + "\nenabled = false\n")
        self.assertEqual(run().stdout, "")
        self.assertIs(component_controls.observed_session_hook(Store(project))["effective_permission"], False)
        profile_conf.write_text(prior)
        (project / ".codex/hooks.json").write_text(json.dumps(spec))
        self.assertEqual(run().stdout, "")

    def test_multiple_old_plugin_versions_and_nested_scope(self):
        project, nested, runtime, _ = self.bound
        profile = Path.home() / ".codex"
        cache = profile / "plugins/cache/engineering-local/engineering-skills"
        for version in ("0.5.29", "0.5.30"):
            manifest = cache / version / ".codex-plugin/plugin.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps(dict(name="engineering-skills", version=version)))
        config = profile / "config.toml"
        config.write_text('[plugins."engineering-skills@engineering-local"]\nenabled = true\n')
        self.assertTrue(call(self.bound).stdout)
        original = config.read_text()
        plugin_router = cache / "0.5.30" / ROUTER
        config.write_text(original + "[[skills.config]]\n"
                          + "path = " + json.dumps(str(plugin_router)) + "\nenabled = false\n")
        self.assertEqual(call(self.bound).stdout, "")
        config.write_text(original)
        nested_config = nested / ".codex/config.toml"
        nested_config.parent.mkdir()
        nested_config.write_text("[[skills.config]]\n"
                                 + "path = " + json.dumps(str(runtime / ROUTER)) + "\nenabled = false\n")
        self.assertEqual(call(self.bound).stdout, "")
        nested_config.unlink()
        (nested_config.parent / "hooks.json").write_bytes((project / ".codex/hooks.json").read_bytes())
        self.assertEqual(call(self.bound).stdout, "")
        (nested_config.parent / "hooks.json").unlink()
        nested_config.write_text("[[hooks.SessionStart]]\n  [[hooks.SessionStart.hooks]]\n"
                                 '  type = "command"\n  command = "codex_session_start.py another owner"\n')
        self.assertEqual(call(self.bound).stdout, "")
        nested_config.unlink()
        self.assertTrue(call(self.bound).stdout)

    def test_preview_identifies_selected_hook(self):
        store = Store(self.bound[0])
        event = dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_hook session off")
        preview = json.loads(cli.prompt_hook(store, event)["reason"])
        self.assertEqual(preview["component"], components.SESSION_HOOK)
        command = commands.parse(event["prompt"])
        result = cli.control(store, event["prompt"])
        self.assertEqual(cli.handoff_receipt(command, "project", result)["action"], "hook session off")
        self.assertIn(components.SESSION_HOOK, cli.control(store, "/eng_sk_status")["disabled"]["hook"])
        event["prompt"] = "/eng_sk_hook off"
        self.assertEqual(json.loads(cli.prompt_hook(store, event)["reason"])["component"], components.HOOK)

    def test_activation_receipt_failure_restores_stage_targets_and_previous_interpreter_verifies(self):
        project = self.bound[0]
        receipt = project / activate_local.SESSION_OWNER
        target = project / ".codex/hooks.json"
        previous = json.loads(receipt.read_bytes())
        argv = shlex.split(previous["handler"]["command"])
        interpreter = self.tmp_path / "python3.2"
        interpreter.write_text("fixture, never executed")
        argv[0] = str(interpreter)
        previous["handler"]["command"] = shlex.join(argv)
        self.assertEqual(activate_local.verify_session_ownership(project, previous), (ROOT, self.bound[3]))
        target.unlink()
        receipt.unlink()
        stage = self.tmp_path / "interrupted stage"
        preview = activate_local.preview(stage, session_project=project)
        save = activate_local.save

        def stop_after_receipt(path, data):
            save(path, data)
            if path.name == "apply.json":
                raise OSError("receipt interruption")

        with patch.object(activate_local, "save", side_effect=stop_after_receipt):
            with self.assertRaisesRegex(OSError, "receipt interruption"):
                activate_local.install(stage, preview["approval"])
        self.assertFalse(target.exists())
        self.assertFalse(receipt.exists())
        self.assertFalse((stage / "apply.json").exists())
        activate_local.install(stage, preview["approval"])
        self.assertTrue(call(self.bound).stdout)

    def exercise_registration_order(self, base, project, prompt_first, *, synthetic=False):
        state = Store(project)
        hook_path = project / ".codex/hooks.json"
        binding = project / ".engineering-skills/binding.json"
        stage_root = project if synthetic else base
        startup_stage = stage_root / "startup activation"
        prompt_stage = stage_root / "prompt activation"
        prompt_command = commands.parse("/eng_sk_hook detach")
        if prompt_first:
            prompt = activate_local.preview(prompt_stage, project=project, project_only=synthetic)["approval"]
            activate_local.install(prompt_stage, prompt)
            original_prompt_hooks = hook_path.read_bytes()
            detached = component_controls.preview(state, prompt_command)["approval"]
            component_controls.apply(state, prompt_command, detached)
        startup = activate_local.preview(startup_stage, session_project=project, project_only=synthetic)["approval"]
        activate_local.install(startup_stage, startup)
        if prompt_first:
            attach = commands.parse("/eng_sk_hook attach")
            self.assertEqual(component_controls.observed_hook(state), "detached")
            reattached = component_controls.preview(state, attach)["approval"]
            component_controls.apply(state, attach, reattached)
        else:
            prompt = activate_local.preview(prompt_stage, project=project, project_only=synthetic)["approval"]
            activate_local.install(prompt_stage, prompt)
        after = json.loads(hook_path.read_bytes())
        self.assertEqual(set(after["hooks"]), {"SessionStart", "UserPromptSubmit", *activate_local.LIFECYCLE_EVENTS["codex"]})
        runtime = project / json.loads(binding.read_bytes())["runtime_path"]
        activate_local.verify_hook_ownership(project, json.loads((project / activate_local.HOOK_OWNER).read_bytes()))
        activate_local.verify_session_ownership(project, json.loads((project / activate_local.SESSION_OWNER).read_bytes()))
        self.assertEqual(component_controls.observed_hook(state), "attached")
        for source in sorted(SOURCES) if synthetic else ("startup",):
            self.assertTrue(call((project, project, runtime, self.bound[3]), source).stdout)
        if prompt_first:
            component_controls.rollback(state, reattached)
        else:
            activate_local.install(prompt_stage, prompt, rollback=True)
        activate_local.install(startup_stage, startup, rollback=True)
        if prompt_first:
            component_controls.rollback(state, detached)
            self.assertEqual(hook_path.read_bytes(), original_prompt_hooks)
            activate_local.install(prompt_stage, prompt, rollback=True)
        self.assertFalse(hook_path.exists())

    def test_upgrade_and_activation_rollback_in_both_registration_orders(self):
        wave = load_wave(required=("native_artifacts", "upgrade_stage", "upgrade_receipt", "session_activation"))
        if wave:
            self.verify_wave_activation(wave)
            for prompt_first in (True, False):
                with self.subTest(prompt_first=prompt_first):
                    template = self.bound[0] / ".engineering-skills"
                    base = self.tmp_path / f"synthetic-order-{prompt_first}"
                    project = base / "sandbox project"
                    shutil.copytree(template, project / ".engineering-skills",
                                    ignore=shutil.ignore_patterns(Path(activate_local.SESSION_OWNER).name))
                    self.exercise_registration_order(base, project, prompt_first, synthetic=True)
            return

        from installers.multiclient.adapter.bind_runtime import bind

        source = self.tmp_path / "baseline source"
        old_runtime = self.bound[2]
        shutil.copytree(old_runtime, source)
        manifest_path = source / "engineering-package.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest.update(version="0.5.30", files=[str(HELPER), str(ROUTER), "engineering-package.json"])
        manifest_path.write_text(json.dumps(manifest))
        package = ROOT / "installers/multiclient/adapter/project_upgrade.py"
        command_names = set(json.loads((ROOT / "engineering-package.json").read_bytes())["command_skills"])

        def upgrade(project, action, *options):
            result = subprocess.run([sys.executable, "-B", str(package), action, *map(str, options)],
                                    cwd=project, check=True, capture_output=True, text=True, timeout=300)
            return json.loads(result.stdout)

        for prompt_first in (True, False):
            with self.subTest(prompt_first=prompt_first):
                base = self.tmp_path / f"order-{prompt_first}"
                project = base / "sandbox project"
                project.mkdir(parents=True)
                bind(project, source)
                binding = project / ".engineering-skills/binding.json"
                before = binding.read_bytes()
                instructions = project / "AGENTS.md"
                instructions.write_bytes(b"# Owner instructions\n")
                update = base / "upgrade path"
                outcome = upgrade(project, "stage", "--stage-dir", update, "--project", project,
                                  "--runtime", ROOT, "--command-skills")
                approval = outcome["plan_id"]
                upgrade(project, "apply", "--stage-dir", update, "--approval", approval)
                self.assertEqual(set(json.loads(binding.read_bytes())["selected_skills"]), command_names)
                self.exercise_registration_order(base, project, prompt_first)
                upgrade(project, "rollback", "--stage-dir", update, "--approval", approval)
                self.assertEqual(binding.read_bytes(), before)
                self.assertEqual(instructions.read_bytes(), b"# Owner instructions\n")

    def verify_wave_activation(self, wave):
        project = wave["project"]
        activation = wave["session_activation"]
        stage = absolute_path(activation["stage"], "session_activation.stage")
        self.assertNotEqual(stage, project)
        self.assertTrue(stage.is_relative_to(project))
        self.assertEqual(stage.resolve(), stage)
        phase = activation["phase"]
        self.assertIn(phase, ("active", "restored"))
        approval = activation["approval"]
        plan = json.loads((stage / "plan.json").read_bytes())
        self.assertEqual(state_module.digest(plan), approval)
        self.assertEqual(plan["project_only"], str(project))
        self.assertEqual(plan["session_project"], str(project))
        self.assertEqual(plan["home"], str(wave["home"]))
        applied = json.loads((stage / "apply.json").read_bytes())
        self.assertEqual((applied["action"], applied["approval"]), ("apply", approval))
        if phase == "restored":
            rolled_back = json.loads((stage / "rollback.json").read_bytes())
            self.assertEqual((rolled_back["action"], rolled_back["approval"]), ("rollback", approval))
        allowed = {project / ".codex/hooks.json", project / activate_local.HOOK_OWNER,
                   project / activate_local.SESSION_OWNER}
        self.assertTrue(plan["files"])
        for item in plan["files"]:
            target = Path(item["path"])
            self.assertIn(target, allowed)
            self.assertEqual(activate_local.current(target), item["after" if phase == "active" else "before"])
        for target, pin in plan["unchanged"].items():
            path = Path(target)
            self.assertIn(path, allowed)
            self.assertEqual(activate_local.current(path), pin)

        binding_path = project / ".engineering-skills/binding.json"
        verify_digest(binding_path, activation["binding_sha256"], "candidate binding")
        verify_digest(project / "AGENTS.md", activation["owner_instructions_sha256"], "owner instructions")
        binding = json.loads(binding_path.read_bytes())
        package = json.loads((wave["candidate_runtime"] / "engineering-package.json").read_bytes())
        self.assertEqual(binding["package_version"], package["version"])
        self.assertLessEqual(set(package.get("command_skills", {})), set(binding["selected_skills"]))
        self.assertLessEqual(set(activation["prior_selected_skills"]), set(binding["selected_skills"]))
        if phase == "restored":
            return
        self.assertFalse((stage / "rollback.json").exists())
        root = wave["native_artifacts"]["codex"]["path"] / "plugins/engineering-skills"
        generated = json.loads((root / "hooks/hooks.json").read_bytes())["hooks"]
        spec = json.loads((project / ".codex/hooks.json").read_bytes())
        startup = json.loads((project / activate_local.SESSION_OWNER).read_bytes())
        prompt = json.loads((project / activate_local.HOOK_OWNER).read_bytes())
        _, identity = activate_local.verify_session_ownership(project, startup)
        self.assertEqual(identity[0], package["version"])
        self.assertEqual(identity, pins(wave["candidate_runtime"]))
        activate_local.verify_hook_ownership(project, prompt)
        self.assertEqual(len(component_controls.handler_positions(spec, startup["handler"], EVENT)), 1)
        for event in activate_local.hook_events(prompt):
            self.assertIn(event, generated)
            self.assertEqual(len(component_controls.handler_positions(spec, prompt["handler"], event)), 1)

        env = dict(os.environ, HOME=str(wave["home"]), CODEX_HOME=str(wave["home"] / ".codex"),
                   XDG_STATE_HOME=str(wave["state_root"]))
        for name in ("PYTHONPATH", "ENGINEERING_SKILLS_RUNTIME", "ENGINEERING_SKILLS_BINDING"):
            env.pop(name, None)
        env.pop("ENGINEERING_SKILLS_STATE", None)
        command = shlex.split(startup["handler"]["command"])
        self.assertEqual(Path(command[0]), wave["interpreter"].resolve())
        expected = (wave["candidate_runtime"] / ROUTER).read_text(encoding="utf-8")
        for source in sorted(SOURCES):
            payload = dict(hook_event_name=EVENT, session_id=SESSION, source=source, cwd=str(project))
            result = subprocess.run(command, cwd=project, env=env, input=json.dumps(payload),
                                    capture_output=True, text=True, check=True, timeout=5)
            context = json.loads(result.stdout)["hookSpecificOutput"]
            self.assertEqual(context["hookEventName"], EVENT)
            self.assertIn(expected, context["additionalContext"])
        stale = [*command[:5], "0.0.0", *command[6:]]
        result = subprocess.run(stale, cwd=project, env=env, input=json.dumps(payload),
                                capture_output=True, text=True, check=True, timeout=5)
        self.assertEqual(result.stdout, "")
        prompt_command = shlex.split(prompt["handler"]["command"])
        result = subprocess.run(prompt_command[3:], cwd=project, env=env, text=True, capture_output=True,
                                input=json.dumps(dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_status")),
                                check=True, timeout=5)
        self.assertEqual(json.loads(result.stdout)["decision"], "block")

"""Qualification of the user launcher and optional skill and hook adoption."""

import json
import os
import shlex
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from installers.native import activate_local as local


class LocalActivation(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.project = self.root / "project with space"
        self.project.mkdir()
        self.environment = patch.dict(
            os.environ, HOME=str(self.home), CODEX_HOME=str(self.home / ".codex"),
            XDG_STATE_HOME=str(self.home / "state")
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.stage = self.root / "preview"
        self.binary = self.home / ".local/bin/eng_sk"
        self.hook = self.project / ".codex/hooks.json"

    def cli(self, *args):
        process = subprocess.run(
            [
                sys.executable,
                "-B",
                local.ROOT / "installers/native/activate_local.py",
                "--stage",
                self.stage,
                *args,
            ],
            text=True,
            capture_output=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    def test_project_prompt_without_shared_launcher(self):
        self.stage = self.project / "review"
        receipt = self.cli("preview", "--project-only", "--hook-project", self.project)
        plan = json.loads((self.stage / "plan.json").read_text())
        self.assertEqual({row["path"] for row in plan["files"]},
                         {str(self.hook), str(self.project / local.HOOK_OWNER)})
        options = ("--approval", receipt["approval"])
        self.assertEqual(self.cli("apply", *options)["changed"], 2)
        self.assertEqual(self.cli("apply", *options)["changed"], 0)
        self.assertEqual(self.cli("rollback", *options)["changed"], 2)
        self.assertFalse(self.hook.exists())
        self.assertFalse((self.project / local.HOOK_OWNER).exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_project_prompt_ignores_foreign_launcher_and_recovers_receipt_error(self):
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text("# other project\n")
        self.binary.chmod(0o644)
        before = local.current(self.binary)
        stage = self.project / "review"
        preview = local.preview(stage, project=self.project, project_only=True)
        save = local.save

        def fail_receipt(path, data):
            save(path, data)
            if path.name == "apply.json":
                raise OSError("receipt failure")

        with patch.object(local, "save", fail_receipt), self.assertRaisesRegex(OSError, "receipt failure"):
            local.install(stage, preview["approval"])
        self.assertFalse(self.hook.exists())
        self.assertFalse((stage / "apply.json").exists())
        self.assertEqual(local.install(stage, preview["approval"])["changed"], 2)
        self.assertEqual(local.current(self.binary), before)
        self.assertFalse((self.home / ".local/state").exists())

    def test_project_only_refuses_scope_expansion_and_preserves_launcher(self):
        other = self.root / "other"
        other.mkdir()
        for case, options in [
            ("two projects", dict(project=self.project, session_project=other)),
            ("skill adoption", dict(project=self.project, source=self.home)),
            ("no project", {}),
        ]:
            with self.subTest(case=case), self.assertRaises(ValueError):
                local.preview(self.project / case, **options, project_only=True)
            self.assertFalse((self.project / case).exists())
        with self.assertRaisesRegex(ValueError, "direct stage"):
            local.preview(self.stage, project=self.project, project_only=True)
        stage = self.project / "review"
        local.preview(stage, project=self.project, project_only=True)
        plan_path = stage / "plan.json"
        plan = json.loads(plan_path.read_text())
        plan["files"][0]["path"] = str(self.binary)
        plan_path.write_text(json.dumps(plan))
        with self.assertRaisesRegex(ValueError, "shared target"):
            local.install(stage, local.digest(plan))
        self.assertFalse(self.hook.exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_prompt_refuses_owner_changes_between_preview_and_apply(self):
        stage = self.project / "review"
        approval = local.preview(stage, project=self.project, project_only=True)["approval"]
        profile = self.home / ".codex"
        profile.mkdir()
        config = profile / "config.toml"
        config.write_text('[plugins."engineering-skills@fixture"]\nenabled = true\n')
        with self.assertRaisesRegex(ValueError, "unresolved Codex plugin version"):
            local.install(stage, approval)
        config.write_text("# independent setting\n")
        with self.assertRaisesRegex(ValueError, "prompt inputs changed"):
            local.install(stage, approval)
        config.unlink()
        competing = profile / "hooks.json"
        competing.write_text(json.dumps({"hooks": {"UserPromptSubmit": [{"hooks": [
            {"type": "command", "command": "python launch.py harness hook"}]}]}}))
        with self.assertRaisesRegex(ValueError, "another Codex UserPromptSubmit hook"):
            local.install(stage, approval)
        self.assertFalse(self.hook.exists())
        competing.unlink()
        self.assertEqual(local.install(stage, approval)["changed"], 2)

    def test_noop_preview_checks_owner_mode_and_leaves_existing_hooks(self):
        stage = self.project / "review"
        approval = local.preview(stage, project=self.project, project_only=True)["approval"]
        local.install(stage, approval)
        before = local.current(self.hook)
        next_stage = self.project / "repeat"
        preview = local.preview(next_stage, project=self.project, project_only=True)
        self.assertEqual(preview["files"], 0)
        (self.project / local.HOOK_OWNER).chmod(0o640)
        with self.assertRaisesRegex(ValueError, "project input changed"):
            local.install(next_stage, preview["approval"])
        self.assertEqual(local.current(self.hook), before)
        self.assertFalse(self.binary.exists())

    def test_project_automation_changes_reject_activation_but_new_history_does_not(self):
        from harness.state import Store

        store = Store(self.project)
        stage = self.project / "review"
        approval = local.preview(stage, project=self.project, project_only=True)["approval"]
        for key, value in (("dreamon", {"engine": {"on": True, "auto": True}}),
                           ("dreamon_stages", {"automatic_full": True}),
                           ("dreamon_stages", {"areas": {"engine": {"propose": True}}})):
            with self.subTest(key=key, value=value):
                with store.transaction() as state:
                    state[key] = value
                with self.assertRaisesRegex(ValueError, "DreamOn settings changed"):
                    local.install(stage, approval)
                self.assertFalse(self.hook.exists())
                with store.transaction() as state:
                    del state[key]
        self.assertEqual(local.install(stage, approval)["changed"], 2)

    def test_project_launcher_upgrade_requires_original_activation_and_bound_replacement(self):
        from harness.session_start import HELPER, ROUTER, pins

        root = local.ROOT
        project = self.project
        program = Path("installers/native/launch.py")
        for path in (program, HELPER, ROUTER, local.SESSION_ADAPTER, Path("engineering-package.json"),
                     Path("scripts/eng_sk.py"), Path("installers/native/activate_local.py"),
                     Path("installers/native/component_controls.py"), Path("contracts/engineering-commands.json")):
            (project / path).parent.mkdir(parents=True, exist_ok=True)
            (project / path).write_bytes((root / path).read_bytes())
        python = project / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.touch()
        self.enterContext(patch.object(local, "ROOT", project))
        old = project / "original"
        config = dict(project=project, project_only=True)
        approval = local.preview(old, **config)["approval"]
        local.install(old, approval)
        owner = project / local.HOOK_OWNER
        before, callbacks = owner.read_bytes(), self.hook.read_bytes()
        launcher = project / program
        launcher.write_bytes(launcher.read_bytes() + b"\n# upgrade\n")
        version, _, helper = pins(project)
        binding = project / ".engineering-skills/binding.json"
        runtime = binding.parent / "runtime" / (version + "-000000000000")
        for path in (program, HELPER, ROUTER, Path("engineering-package.json")):
            (runtime / path).parent.mkdir(parents=True, exist_ok=True)
            (runtime / path).write_bytes((project / path).read_bytes())
        binding.with_name("run.py").write_bytes((project / HELPER).read_bytes())
        binding.write_text(json.dumps(dict(scope="project", code_binding_version=1, package_version=version,
                                           runtime_helper_sha256=helper, runtime_path=str(runtime.relative_to(project)),
                                           code_sha256={str(program): local.digest(launcher.read_bytes())})))
        with self.assertRaisesRegex(ValueError, "ownership differs"):
            local.verify_hook_ownership(project, json.loads(before))
        with self.assertRaisesRegex(ValueError, "ownership differs"):
            local.preview(project / "ordinary", **config)
        with self.assertRaisesRegex(ValueError, "does not match approval"):
            local.preview(project / "unproven", previous_activation=(old, "0" * 64), **config)
        config["previous_activation"] = (old, approval)
        for key, value in (("launcher_sha256", "0" * 64), ("owner", "unrelated")):
            owner.write_text(json.dumps(dict(json.loads(before), **{key: value})))
            with self.assertRaisesRegex(ValueError, "live hook receipt differs"):
                local.preview(project / key, **config)
        owner.write_bytes(before)
        self.hook.write_bytes(callbacks.replace(b"harness hook", b"harness hook changed"))
        with self.assertRaisesRegex(ValueError, "recover the managed"):
            local.preview(project / "wrong-command", **config)
        self.hook.write_bytes(callbacks)
        launcher.write_bytes(b"untrusted")
        with self.assertRaisesRegex(ValueError, "replacement launcher differs"):
            local.preview(project / "untrusted", **config)
        launcher.write_bytes((runtime / program).read_bytes())
        stage = project / "upgrade"
        upgrade = local.preview(stage, **config)
        self.assertEqual(upgrade["files"], 1)
        self.assertEqual(owner.read_bytes(), before)
        (runtime / program).write_bytes(b"drift")
        with self.assertRaisesRegex(ValueError, "replacement launcher differs"):
            local.install(stage, upgrade["approval"])
        (runtime / program).write_bytes(launcher.read_bytes())
        (old / "apply.json").chmod(0o644)
        with self.assertRaisesRegex(ValueError, "non-private"):
            local.install(stage, upgrade["approval"])
        (old / "apply.json").chmod(0o600)
        self.hook.write_bytes(callbacks + b" ")
        with self.assertRaisesRegex(ValueError, "project input changed"):
            local.install(stage, upgrade["approval"])
        self.hook.write_bytes(callbacks)
        self.assertEqual(local.install(stage, upgrade["approval"])["changed"], 1)
        local.verify_hook_ownership(project, json.loads(owner.read_bytes()))
        self.assertEqual(local.preview(project / "again", project=project, project_only=True)["files"], 0)
        local.install(stage, upgrade["approval"], rollback=True)
        self.assertEqual(owner.read_bytes(), before)
        self.assertEqual(self.hook.read_bytes(), callbacks)
        self.assertFalse(self.binary.exists())

    def test_project_only_refuses_duplicate_native_prompt(self):
        stage = self.project / "review"
        approval = local.preview(stage, project=self.project, project_only=True)["approval"]
        local.install(stage, approval)
        hooks = json.loads(self.hook.read_text())
        hooks["hooks"]["UserPromptSubmit"].append({"hooks": [
            {"type": "command", "command": "python alternate/launch.py harness hook"}]})
        self.hook.write_text(json.dumps(hooks))
        before = local.current(self.hook)
        with self.assertRaisesRegex(ValueError, "duplicate native UserPromptSubmit owners"):
            local.preview(self.project / "again", project=self.project, project_only=True)
        self.assertEqual(local.current(self.hook), before)
        self.assertFalse(self.binary.exists())

    def test_project_startup_requires_a_binding(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            local.preview(self.project / "review", session_project=self.project, project_only=True)
        self.assertFalse(self.hook.exists())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_shared_wrapper_does_not_authorize_repetition_or_invalid_arguments(self):
        preview = local.preview(self.stage)
        local.install(self.stage, preview["approval"])
        for args in (["run", "--until-idle"], ["run", "--iterations", "0"],
                     ["status", "not-an-area"], ["run", "engine extra"]):
            with self.subTest(args=args):
                result = subprocess.run([self.binary, "/eng_sk_dreamon", *args], cwd=self.project,
                                        capture_output=True, stdin=subprocess.DEVNULL)
                self.assertEqual(result.returncode, 2, result)
        status = json.loads(subprocess.check_output([self.binary, "/eng_sk_dreamon", "status"],
                                                     cwd=self.project))
        self.assertEqual(status["saved"], {})
        self.assertFalse(any(self.project.iterdir()))

    def test_upgrade_latest_wrapper_preserves_dreamon_arguments(self):
        echo = [sys.executable, "-c", "import json,sys; print(json.dumps(sys.argv[1:]))"]
        with patch.object(local, "launcher", return_value=echo):
            binary, script, mode = local.launcher_change(self.home)
            prior = script.replace(b"    /eng_sk_dreamon) ;;\n", b"")
            self.assertNotEqual(prior, script)
            binary.parent.mkdir(parents=True)
            binary.write_bytes(prior)
            binary.chmod(mode)
            approval = local.preview(self.stage)["approval"]
            local.install(self.stage, approval)
            for args in (["status"], ["area", "stats"], ["report", "argument with spaces"],
                         ["run", "--iterations", "2"], ["run", "--until-idle"]):
                with self.subTest(args=args):
                    argv = ["--session", "sample", "/eng_sk_dreamon", *args]
                    self.assertEqual(json.loads(subprocess.check_output([binary, *argv])), argv)
            local.install(self.stage, approval, rollback=True)
            self.assertEqual(binary.read_bytes(), prior)

    def test_operator(self):
        preview = self.cli("preview", "--hook-project", self.project)
        self.assertFalse(self.binary.exists())
        self.assertFalse(self.hook.exists())
        self.assertFalse((self.project / local.HOOK_OWNER).exists())
        self.assertEqual(
            self.cli("apply", "--approval", preview["approval"])["changed"], 3
        )
        self.assertEqual(
            self.cli("apply", "--approval", preview["approval"])["changed"], 0
        )
        cmd = [self.binary, "/eng_sk_llm", "status"]
        data = json.loads(subprocess.check_output(cmd, cwd=self.project))
        self.assertFalse(data["policy"]["llm"])
        hook = json.loads(self.hook.read_text())["hooks"]["UserPromptSubmit"][0][
            "hooks"
        ][0]["command"]
        event = json.dumps(
            dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_llm status")
        )
        result = json.loads(
            subprocess.check_output(
                ["/bin/sh", "-c", hook], input=event.encode(), cwd=self.home
            )
        )
        self.assertEqual(result["decision"], "block")
        self.assertFalse(json.loads(result["reason"])["policy"]["llm"])
        self.assertEqual(
            self.cli("rollback", "--approval", preview["approval"])["changed"], 3
        )
        self.assertFalse(self.binary.exists())
        self.assertFalse(self.hook.exists())
        self.assertFalse((self.project / local.HOOK_OWNER).exists())

    def test_wrapper_preserves_session_and_recognizes_prior_managed_launcher(self):
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(local.MARK + (
            'case "${1-}" in\n'
            '    /eng_sk_plan) shift; set -- plan "$@" ;;\n'
            '    /eng_sk_*) set -- control "$*" ;;\n'
            'esac\n'
            "exec " + shlex.join(local.launcher()) + ' "$@"\n'
        ).encode())
        self.binary.chmod(0o700)
        preview = self.cli("preview")
        self.cli("apply", "--approval", preview["approval"])
        slash = subprocess.check_output(
            [self.binary, "--session", "demo", "/eng_sk_harness", "status"], cwd=self.project
        )
        direct = subprocess.check_output(
            [self.binary, "--session", "demo", "control", "/eng_sk_harness status"], cwd=self.project
        )
        self.assertEqual(json.loads(slash), json.loads(direct))
        self.assertEqual(json.loads(slash)["policy"]["session"], "demo")
        request = subprocess.run(
            [self.binary, "--session", "/eng_sk_harness", "status"], cwd=self.project, capture_output=True
        )
        self.assertEqual(request.returncode, 2)
        self.assertIn(b"supply a session ID", request.stderr)

    def test_plan_wrapper_replaces_exact_legacy_wrapper(self):
        from harness.planning import plan
        from test_planning import pump

        self.binary.parent.mkdir(parents=True)
        command = shlex.join(local.launcher())
        old = (
            local.MARK
            + (
                'case "${1-}" in /eng_sk_*) set -- control "$*" ;; esac\nexec '
                + command
                + ' "$@"\n'
            ).encode()
        )
        self.binary.write_bytes(old)
        self.binary.chmod(0o700)
        preview = self.cli("preview")
        self.assertEqual(
            self.cli("apply", "--approval", preview["approval"])["changed"], 1
        )
        request = pump()
        case_file = self.project / "pump case.json"
        case_file.write_text(json.dumps(request))
        for args, content in (
            (["plan"], json.dumps(request).encode()),
            (["/eng_sk_plan"], json.dumps(request).encode()),
            (["/eng_sk_plan", case_file.name], None),
            (["--session", "demo", "/eng_sk_plan", case_file.name], None),
        ):
            actual = subprocess.check_output(
                [self.binary, *args], input=content, cwd=self.project
            )
            self.assertEqual(json.loads(actual), plan(request))
        self.assertEqual(
            self.cli("rollback", "--approval", preview["approval"])["changed"], 1
        )
        self.assertEqual(self.binary.read_bytes(), old)
        self.binary.write_bytes(old + b"# owner edit\n")
        with self.assertRaisesRegex(ValueError, "unmanaged eng_sk executable"):
            local.preview(self.root / "unmanaged")

    def test_preserve_edits(self):
        receipt = local.preview(self.stage, project=self.project)
        self.hook.parent.mkdir()
        self.hook.write_text("owner hook")
        with self.assertRaises(ValueError):
            local.install(self.stage, receipt["approval"])
        self.assertFalse(self.binary.exists())
        self.assertEqual(self.hook.read_text(), "owner hook")
        with self.assertRaises(ValueError):
            local.preview(self.root / "another", project=self.project)

    def test_interruption(self):
        receipt = local.preview(self.stage, project=self.project)
        with self.assertRaises(ValueError):
            local.install(self.stage, "unapproved")
        real = local.replace

        def fail(path, *args):
            if path == self.hook:
                raise RuntimeError("interrupted")
            real(path, *args)

        with patch.object(local, "replace", fail), self.assertRaises(RuntimeError):
            local.install(self.stage, receipt["approval"])
        self.assertTrue(self.binary.is_file())
        self.assertEqual(local.install(self.stage, receipt["approval"])["changed"], 2)
        self.binary.write_text("other")
        with self.assertRaises(ValueError):
            local.install(self.stage, receipt["approval"], True)
        self.assertTrue(self.hook.is_file())

    def test_local_upgrade(self):
        source = self.root / "source/skills"
        live = self.home / ".agents/skills/fixture"
        for base, data in [(source / "fixture", b"new"), (live, b"old")]:
            base.mkdir(parents=True)
            (base / "SKILL.md").write_bytes(data)
            (base / local.MANIFEST).write_text(
                json.dumps(
                    dict(
                        skill="fixture",
                        files={"SKILL.md": dict(sha256=local.digest(data))},
                    )
                )
            )
        lock = self.home / ".agents/.skill-lock.json"
        registry = dict(
            skills=dict(
                fixture=dict(
                    sourceType="local",
                    source=str(source.parent),
                    installMode="copy",
                    skillFolderHash=local.skill_hash(local.package(live)),
                )
            )
        )
        lock.write_text(json.dumps(registry))
        metadata = lock.read_bytes()
        (live / "unrelated").write_text("unchanged")
        preview = local.preview(self.stage, source=source)
        self.assertEqual(local.install(self.stage, preview["approval"])["changed"], 4)
        self.assertEqual((live / "SKILL.md").read_bytes(), b"new")
        self.assertEqual(local.preview(self.root / "repeat", source=source)["files"], 0)
        local.install(self.stage, preview["approval"], True)
        self.assertEqual(lock.read_bytes(), metadata)
        self.assertEqual((live / "SKILL.md").read_bytes(), b"old")
        self.assertEqual((live / "unrelated").read_text(), "unchanged")
        (live / "SKILL.md").write_text("local")
        with self.assertRaises(ValueError):
            local.preview(self.root / "other", source=source)

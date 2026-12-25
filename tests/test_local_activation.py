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
            os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state")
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

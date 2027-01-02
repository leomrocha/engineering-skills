"""Install one commit in a separate project with its own state folder, and return to the version before."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "installers/multiclient/adapter")]
import bind_runtime  # noqa: E402
import project_upgrade  # noqa: E402
from installers.native import build, install_commit as program  # noqa: E402


class VersionTest(unittest.TestCase):
    def test_a_version_names_its_commit_and_keeps_its_order(self):
        self.assertEqual(bind_runtime.version_key("0.6.027-a8deb791"), (0, 6, 27))
        self.assertEqual(build.version_key("0.6.027-a8deb791"), build.version_key("0.6.027"))
        self.assertGreater(build.version_key("0.6.028-a8deb791"), build.version_key("0.6.027-ffffffff"))
        for wrong in ("0.6", "0.6.027-", "0.6.027-xyz", "0.6.027-a8deb791/..", None):
            with self.subTest(wrong), self.assertRaises(ValueError):
                bind_runtime.version_key(wrong)

    def test_each_reader_accepts_a_version_with_a_commit(self):
        from harness import session_start

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            build.json_file(root / ".claude-plugin/plugin.json", dict(name="engineering-skills", version="0.6.027-a8deb791"))
            self.assertEqual(build.plugin_version(root, ".claude-plugin"), "0.6.027-a8deb791")
            build.json_file(root / "engineering-package.json", dict(version="0.6.027-a8deb791"))
            self.assertEqual(project_upgrade.package_version(root), ("0.6.027-a8deb791", (0, 6, 27)))
        self.assertTrue(session_start.VERSION.fullmatch("0.6.027-a8deb791"))


class InstallTest(unittest.TestCase):
    """The checkout is a small Git repository with the real installer programs and a program that names its text."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.checkout, self.project = self.root / "checkout", self.root / "plant"
        self.project.mkdir()
        self.enterContext(mock.patch.dict(os.environ, HOME=str(self.root), XDG_STATE_HOME=str(self.root / "state"),
                                          CLAUDE_CONFIG_DIR=str(self.root / "profile")))
        names = ["harness/__init__.py", "harness/checks.py", "harness/state.py", "installers/native/install_commit.py",
                 *(path.relative_to(ROOT).as_posix() for path in (ROOT / "installers/multiclient/adapter").glob("*.*"))]
        for name in names:
            (self.checkout / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.checkout / name)
        (self.checkout / "scripts").mkdir()
        self.names = [*names, "scripts/eng_sk.py", "scripts/package.py", "engineering-package.json"]
        (self.checkout / "scripts/package.py").write_text("def verify_route_sections(manifest, root):\n    return None\n")
        self.git("init", "-q")
        self.first = self.release("0.6.026", "first")
        bind_runtime.bind(self.project, self.checkout)

    def git(self, *words):
        return subprocess.run(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", *words],
                              cwd=self.checkout, check=True, capture_output=True, text=True).stdout.strip()

    def release(self, version, text, code=0):
        build.json_file(self.checkout / "engineering-package.json", dict(version=version, files=self.names, components=[]))
        (self.checkout / "scripts/eng_sk.py").write_text(
            f"import json, sys\nprint(json.dumps(dict(status='OK', state={text!r})))\nsys.exit({code})\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", text)
        return self.git("rev-parse", "HEAD")

    def install(self, commit):
        return program.install(self.project, commit, checkout=self.checkout)

    def test_the_commit_reaches_the_project_and_the_return_gives_the_version_before(self):
        second = self.release("0.6.027", "second")
        third = self.release("0.6.027", "third")
        (self.checkout / "scripts/eng_sk.py").write_text("raise SystemExit('the working tree is no source')\n")
        old = program.active(self.project)
        receipt = self.install(second)
        self.assertEqual((receipt["before"]["version"], receipt["after"]["version"], receipt["after"]["dreamon"]),
                         ("0.6.026", f"0.6.027-{second[:8]}", "second"))
        self.assertEqual(receipt["after"]["commit"], second[:8])
        folder = Path(receipt["receipt"]).parent
        self.assertTrue(folder.is_relative_to(self.root / "state/engineering-skills/installations"))
        self.assertFalse(folder.is_relative_to(self.project))
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        plan = json.loads((folder / "stage/plan.json").read_text())
        self.assertEqual((plan["project"], plan["plan_id"]), (str(self.project), receipt["plan"]))
        self.assertTrue((folder / "stage/before/.engineering-skills/binding.json").is_file())
        self.assertTrue((self.project / old["runtime"]).is_dir(), "a running program can use the earlier runtime")
        # Another commit of the same release is no downgrade.
        self.assertEqual(self.install(third)["after"]["dreamon"], "third")
        with self.assertRaisesRegex(ValueError, "already uses"):
            self.install(third)
        self.assertEqual(program.go_back(self.project)["after"]["dreamon"], "second")
        self.assertEqual(program.go_back(self.project)["after"]["version"], "0.6.026")
        self.assertEqual(self.install(third)["after"]["dreamon"], "third")

    def test_an_invalid_stage_location_uses_external_default_state_and_preserves_each_project(self):
        second = self.release("0.6.027", "second")
        other = self.root / "other"
        other.mkdir()
        bind_runtime.bind(other, self.checkout)

        with mock.patch.dict(os.environ, XDG_STATE_HOME=str(self.project / "state")):
            receipt = self.install(second)
        self.assertTrue(Path(receipt["receipt"]).is_relative_to(self.root / ".local/state"))
        self.assertFalse((self.project / "state").exists())
        other_commit = self.release("0.6.027", "other project commit")
        other_receipt = program.install(other, other_commit, checkout=self.checkout, plugin=False)
        self.assertNotEqual(Path(receipt["receipt"]).parents[1], Path(other_receipt["receipt"]).parents[1])
        self.assertEqual(program.go_back(self.project)["after"]["dreamon"], "first")
        self.assertEqual(program.check(other, other_receipt["version"])["dreamon"], "other project commit")

    def test_installation_refuses_when_both_state_locations_are_inside_the_project(self):
        second = self.release("0.6.027", "second")
        with mock.patch.dict(os.environ, HOME=str(self.project), XDG_STATE_HOME=str(self.project / "state")):
            with self.assertRaisesRegex(ValueError, "outside the project"):
                self.install(second)
        self.assertFalse((self.project / "state").exists())
        self.assertFalse((self.project / ".local").exists())
        self.assertEqual(program.check(self.project, "0.6.026")["dreamon"], "first")

    def test_return_reads_a_receipt_from_earlier_external_project_state(self):
        second = self.release("0.6.027", "second")
        receipt = self.install(second)
        legacy = self.root / "old-state"
        with mock.patch("harness.state.STATE_FOLDER", str(legacy)):
            legacy.mkdir(mode=0o700)
            (legacy / "installations").mkdir(mode=0o700)
            folder = Path(receipt["receipt"]).parent
            folder.rename(legacy / "installations" / folder.name)
            self.assertEqual(program.go_back(self.project)["after"]["dreamon"], "first")

    def test_a_package_that_fails_its_check_leaves_the_earlier_version(self):
        broken = self.release("0.6.027", "broken", code=3)
        with self.assertRaisesRegex(ValueError, "run.py"):
            self.install(broken)
        self.assertEqual(program.active(self.project)["version"], "0.6.026")
        self.assertEqual(program.check(self.project, "0.6.026")["dreamon"], "first")

    def test_a_stage_cleanup_failure_leaves_the_installation_and_return_available(self):
        second = self.release("0.6.027", "second")
        rmtree = shutil.rmtree

        def refuse_after(path, *args, **kwargs):
            if Path(path).name == "after":
                raise PermissionError("fixture prevents removal of the after snapshot")
            return rmtree(path, *args, **kwargs)

        with mock.patch.object(shutil, "rmtree", side_effect=refuse_after):
            receipt = self.install(second)
        self.assertEqual(receipt["status"], "INSTALLED")
        self.assertTrue(Path(receipt["stage_cleanup"]["path"]).is_dir())
        self.assertEqual(program.check(self.project, receipt["version"])["dreamon"], "second")
        self.assertEqual(program.go_back(self.project)["after"]["dreamon"], "first")

    def test_a_stopped_installation_leaves_the_earlier_version(self):
        second = self.release("0.6.027", "second")
        code = ("import functools, os, pathlib, signal, sys, time; root, checkout, commit = sys.argv[1:]; sys.path.insert(0, root)\n"
                "from installers.native import install_commit as program\n"
                "program.check = lambda *_: (os.kill(os.getpid(), signal.SIGTERM), time.sleep(5))\n"
                "program.install = functools.partial(program.install, checkout=pathlib.Path(checkout))\n"
                "sys.argv = ['install_commit', commit, '--no-plugin']\n"
                "program.main()\n")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT), str(self.checkout), second], cwd=self.project,
                              capture_output=True, text=True)
        self.assertEqual(program.active(self.project)["version"], "0.6.026", done.stderr)
        self.assertEqual(done.returncode, 128 + 15)
        plan, = (self.root / "state/engineering-skills/installations").glob("*/*/stage/plan.json")
        self.assertTrue((plan.parent / "before/.engineering-skills/binding.json").is_file())
        self.assertEqual(self.install(second)["after"]["dreamon"], "second")
        self.assertEqual(len(list(plan.parents[2].glob("*/stage/plan.json"))), 2)

    def test_a_stop_during_the_runtime_step_blocks_no_program(self):
        second = self.release("0.6.027", "second")
        journal = self.project / ".engineering-skills" / "update-journal.json"
        code = ("import functools, os, pathlib, sys; root, checkout, commit = sys.argv[1:]; sys.path.insert(0, root)\n"
                "from installers.native import install_commit as program\n"
                "program.install = functools.partial(program.install, checkout=pathlib.Path(checkout))\n"
                "sys.argv = ['install_commit', commit, '--no-plugin']\n"
                "program.main()\n")
        # The signal arrives while the update writes the files of the project.
        watch = ("import os, pathlib, signal, sys\n"
                 "while not pathlib.Path(sys.argv[1]).exists(): pass\n"
                 "os.kill(int(sys.argv[2]), signal.SIGTERM)\n")
        with subprocess.Popen([sys.executable, "-B", "-c", code, str(ROOT), str(self.checkout), second], cwd=self.project,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as work:
            with subprocess.Popen([sys.executable, "-B", "-c", watch, str(journal), str(work.pid)]) as watcher:
                _, errors = work.communicate(timeout=120)
                watcher.kill()
        self.assertEqual(work.returncode, 128 + 15, errors)
        self.assertFalse(journal.exists())
        self.assertEqual(program.check(self.project, "0.6.026")["dreamon"], "first")
        self.assertEqual(self.install(second)["after"]["dreamon"], "second")


if __name__ == "__main__":
    unittest.main()

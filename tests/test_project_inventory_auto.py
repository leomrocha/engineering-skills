"""Automatic refresh uses an owner-gated prompt event and recoverable publication."""

import fcntl
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from harness import cli, operations, policy, project_graph as graph, project_inventory as inventory
from harness.state import Store, encode, private, save

ROOT = Path(__file__).resolve().parents[1]


class AutomaticInventoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(home / "state"))
        self.addCleanup(env.stop)
        env.start()
        self.project = home / "project"
        self.project.mkdir()
        self.source = self.project / "item.py"
        self.source.write_text("value = 1\n")
        secret = self.project / "secret.txt"
        secret.write_text("source excluded by its owner")
        for args in (["init", "--quiet"], ["add", "."]):
            subprocess.run(["git", *args], cwd=self.project, check=True, capture_output=True)
        self.store = Store(self.project, session="auto")
        private(self.store.base)
        self.config = self.store.base / "project-graph-policy.json"
        self.state_file = self.store.base / "project-graph" / "automatic-refresh.json"
        self.enable()

    def enable(self, automatic=True):
        scope = dict(version=1, include=["."], exclude=["secret.txt"])
        if automatic:
            scope["auto_refresh"] = dict(reconcile_seconds=3_600, budget_seconds=8)
        save(self.config, encode(scope))

    def event(self, prompt="Hello", *, wait=True, **data):
        event = dict(hook_event_name="UserPromptSubmit", prompt=prompt, **data)
        reply = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"),
                                "--session", "auto", "hook"], cwd=self.project, input=json.dumps(event), text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30)
        if wait:
            self.wait_for_worker()
        return json.loads(reply.stdout)

    def wait_for_worker(self):
        lock = self.state_file.with_name("automatic-refresh.lock")
        if not lock.exists():
            return
        deadline = time.monotonic() + 12
        with lock.open("rb") as stream:
            while time.monotonic() < deadline:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    time.sleep(.02)
                else:
                    return
        self.fail("automatic inventory worker did not release its lease")

    def marker(self):
        return json.loads(self.state_file.read_bytes())

    def overdue(self):
        state = self.marker()
        state["checked_at"] = 0
        save(self.state_file, encode(state))

    def generation(self):
        return graph.selection(self.store)["generation"]

    def test_owner_opt_in_hook_is_initial_trigger_and_repeated_noop(self):
        reply = self.event(changed_paths=["secret.txt", "/outside/path"])
        self.assertEqual(self.generation(), 1)
        self.assertEqual(self.marker()["status"], "PUBLISHED")
        unchanged = self.state_file.read_bytes()
        first = graph.selection(self.store)
        self.assertEqual(self.event(), reply)
        self.assertEqual(graph.selection(self.store), first)
        self.assertEqual(self.state_file.read_bytes(), unchanged)
        self.assertNotIn("secret", json.dumps(inventory.read(self.store)))

    def test_observed_tracked_change_refreshes_on_the_next_prompt(self):
        self.event()
        self.source.write_text("value = 100\n")
        self.event()
        self.assertEqual(self.generation(), 2)
        self.assertEqual(self.marker()["trigger"], "source-stamp-change")
        self.assertEqual(self.marker()["status"], "PUBLISHED")
        self.assertEqual(inventory.read(self.store, mode="source", path="item.py")["total_bytes"], 12)

    def test_scheduled_byte_scan_recovers_a_missed_same_stamp_event(self):
        self.event()
        before = self.source.stat()
        self.source.write_text("value = 2\n")
        os.utime(self.source, ns=(before.st_atime_ns, before.st_mtime_ns))
        first = graph.selection(self.store)
        self.event()
        self.assertEqual(graph.selection(self.store), first)
        self.overdue()
        self.event()
        self.assertEqual(self.generation(), 2)
        self.assertEqual(self.marker()["trigger"], "scheduled-reconciliation")
        self.assertEqual(self.marker()["status"], "PUBLISHED")
        self.overdue()
        self.event()
        self.assertEqual(self.generation(), 2)
        self.assertEqual(self.marker()["status"], "UNCHANGED")

    def test_disabled_owner_scope_and_prompt_control_admit_no_refresh(self):
        self.enable(False)
        reply = self.event()
        self.assertFalse(self.state_file.exists())
        self.assertEqual(self.generation(), 0)
        self.enable()
        preview = self.event("/eng_sk_harness off")
        self.assertEqual(json.loads(preview["reason"])["status"], "PREVIEW")
        self.assertFalse(self.state_file.exists())
        cli.control(self.store, "/eng_sk_harness off")
        self.event()
        self.assertFalse(self.state_file.exists())
        self.assertEqual(self.generation(), 0)
        self.assertFalse(policy.resolve(self.store, self.store.snapshot())["harness"])
        self.assertIsInstance(reply, dict)

    def test_replay_inspection_and_simulation_admit_no_refresh(self):
        for flag in ("replay", "inspection", "simulation"):
            with self.subTest(flag=flag):
                self.event(**{flag: True})
                self.assertFalse(self.state_file.exists())
                self.assertEqual(self.generation(), 0)
        self.event()
        self.assertEqual(self.generation(), 1)

    def test_mixed_ordinary_prompt_with_a_stop_admits_no_refresh(self):
        operations.record_goal(self.store, dict(goal_id="first", project=self.store.key, route_revision="R1",
                                               artifact_revision="A1", completion_criterion="source check complete",
                                               owner_instruction_ref="explicit user request", targets=[],
                                               completion_checks=[], permitted_operations=["inventory"], request_refs=[],
                                               exceptions=[], preference="to_goal"))
        reply = self.event("Compare software designs and stop goal first.")
        self.assertIn("hookSpecificOutput", reply)
        self.assertEqual(self.store.snapshot()["decision_goals"]["first"]["status"], "STOPPED")
        self.assertFalse(self.state_file.exists())
        self.assertEqual(self.generation(), 0)
        self.event()
        self.assertEqual(self.generation(), 1)

    def test_interrupt_before_selection_resumes_pending_id_with_no_early_update(self):
        self.assertEqual(inventory._run_automatic_refresh(self.store), "PUBLISHED")
        selected = graph.selection(self.store)
        self.source.write_text("value = 900\n")
        with patch.object(inventory, "_sync", side_effect=OSError("interrupted staging")):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        pending_id = self.marker()["pending"]["id"]
        self.assertEqual(graph.selection(self.store), selected)
        self.assertEqual(inventory._run_automatic_refresh(self.store), "PUBLISHED")
        current = graph.selection(self.store)
        self.assertIn(pending_id, current["updates"])
        self.assertEqual(current["generation"], 2)

    def test_lost_ack_recovers_publication_without_repeating_the_writer(self):
        real_save = inventory.save

        def interrupt(path, data):
            if path == self.state_file and json.loads(data).get("status") == "PUBLISHED":
                raise OSError("lost completion receipt")
            return real_save(path, data)

        with patch.object(inventory, "save", side_effect=interrupt):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        pending_id = self.marker()["pending"]["id"]
        self.assertIn(pending_id, graph.selection(self.store)["updates"])
        with patch.object(inventory, "refresh", side_effect=AssertionError("writer repeated")):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "RECOVERED")
        self.assertEqual(self.marker()["status"], "RECOVERED")
        self.assertEqual(self.generation(), 1)

    def test_revocation_during_staging_blocks_late_publication(self):
        self.assertEqual(inventory._run_automatic_refresh(self.store), "PUBLISHED")
        self.source.write_text("value = 400\n")
        previous = graph.selection(self.store)
        synchronize = inventory._sync

        def stop(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            with self.store.transaction() as state:
                state["preferences"]["harness"] = False
            return result

        with patch.object(inventory, "_sync", side_effect=stop):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        self.assertEqual(graph.selection(self.store), previous)
        self.assertIn("pending", self.marker())
        self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")

    def test_automatic_check_does_not_wait_for_another_active_prompt(self):
        directory = graph.root(self.store, create=True)
        fd = os.open(directory / "automatic-refresh.lock", os.O_RDWR | os.O_CREAT, 0o600)
        with os.fdopen(fd, "rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.assertEqual(inventory._run_automatic_refresh(self.store), "BUSY")
            self.assertFalse(self.state_file.exists())
            self.assertEqual(self.generation(), 0)
        self.assertEqual(inventory._run_automatic_refresh(self.store), "PUBLISHED")

    def test_prompt_returns_while_detached_worker_is_blocked_and_launch_is_deduplicated(self):
        folder = self.project.parent / "bin"
        folder.mkdir()
        marker = folder / "started"
        release = folder / "release"
        binary = folder / "git"
        git = shutil.which("git")
        binary.write_text(f"""#!{sys.executable}
import os
from pathlib import Path
import sys
import time
if 'ls-files' in sys.argv and not Path({str(marker)!r}).exists():
    Path({str(marker)!r}).write_text('started')
    while not Path({str(release)!r}).exists():
        time.sleep(.02)
os.execv({git!r}, [{git!r}, *sys.argv[1:]])
""")
        binary.chmod(0o700)
        with patch.dict(os.environ, PATH=str(folder) + os.pathsep + os.environ["PATH"]):
            try:
                self.event(wait=False)
                deadline = time.monotonic() + 3
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(marker.exists())
                self.assertEqual(self.generation(), 0)
                self.assertEqual(inventory.refresh_from_prompt_hook(self.store), "BUSY")
                self.assertFalse(self.state_file.exists())
            finally:
                release.touch()
                self.wait_for_worker()
        self.assertEqual(self.generation(), 1)

    def test_source_checkout_refuses_to_launch_for_a_distinct_bound_runtime(self):
        folder = self.project / ".engineering-skills"
        runtime = folder / "runtime" / "fixture"
        runtime.mkdir(parents=True)
        binding = folder / "binding.json"
        binding.write_bytes(encode(dict(runtime_path=".engineering-skills/runtime/fixture",
                                        code_binding_version=1, scope="project", code_sha256={})))
        with patch.object(inventory.subprocess, "Popen", side_effect=AssertionError("unexpected worker")):
            self.assertEqual(inventory.refresh_from_prompt_hook(self.store), "DEFERRED")
        self.assertFalse(self.state_file.exists())

    def test_deadline_before_publication_preserves_selected_snapshot(self):
        self.event()
        previous = graph.selection(self.store)
        self.source.write_text("value = 987654\n")
        probe = inventory._source_probe
        attempts = 0

        def expire(*args):
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise TimeoutError("automatic graph refresh deadline elapsed")
            return probe(*args)

        with patch.object(inventory, "_source_probe", side_effect=expire):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        self.assertEqual(attempts, 2)
        self.assertIn("pending", self.marker())
        self.assertEqual(graph.selection(self.store), previous)

    def test_staged_bytes_recheck_catches_late_change_with_identical_prompt_stamp(self):
        self.event()
        previous = graph.selection(self.store)
        self.source.write_text("value = 12\n")
        synchronize = inventory._sync

        def change_during_sync(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            stamp = self.source.stat()
            self.source.write_text("value = 34\n")
            os.utime(self.source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            return result

        with patch.object(inventory, "_sync", side_effect=change_during_sync):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        pending_id = self.marker()["pending"]["id"]
        self.assertEqual(graph.selection(self.store), previous)
        self.event()
        after = graph.selection(self.store)
        self.assertEqual(after["generation"], 2)
        self.assertIn(pending_id, after["updates"])
        latest = inventory.read(self.store, mode="source", path="item.py")
        self.assertEqual(latest["record"]["source_sha256"], inventory.digest(self.source.read_bytes()))

    def test_tracked_source_changes_during_staging_do_not_select_stale_bytes(self):
        self.event()
        previous = graph.selection(self.store)
        self.source.write_text("value = 12\n")
        synchronize = inventory._sync

        def newer(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            self.source.write_text("value = 45678\n")
            return result

        with patch.object(inventory, "_sync", side_effect=newer):
            self.assertEqual(inventory._run_automatic_refresh(self.store), "DEFERRED")
        failed_id = self.marker()["pending"]["id"]
        self.assertEqual(graph.selection(self.store), previous)
        self.assertEqual(inventory._run_automatic_refresh(self.store), "PUBLISHED")
        self.assertNotIn(failed_id, graph.selection(self.store)["updates"])
        self.assertEqual(inventory.read(self.store, mode="source", path="item.py")["total_bytes"], 14)

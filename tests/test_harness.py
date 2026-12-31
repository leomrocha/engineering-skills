"""Offline operator controls, provider conformance, authorization and activation tests."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr
import functools
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import disclosure, dispatch, operations, policy, providers, registry, worker
from harness.cli import control, prompt_hook
from harness.state import Store, digest
from phase1_wave_fixture import load_wave


@contextmanager
def temporary_launcher_policy(env, scratch):
    """Restore the disposable launcher state after the control commands."""
    root = Path(env["ENGINEERING_SKILLS_STATE"])
    if root.parent != scratch or root.resolve() != root:
        raise ValueError(f"expected a private launcher state directory: {root}")
    path = root / "state.json"

    def snapshot():
        if path.resolve() != path:
            raise ValueError(f"indirect launcher state path: {path}")
        return (path.read_bytes(), path.stat().st_mode & 0o777) if path.exists() else None

    original = expected = snapshot()

    def apply(command, *args, **kwargs):
        nonlocal expected
        if snapshot() != expected:
            raise ValueError("launcher state changed outside the test control")
        try:
            return command(*args, **kwargs)
        finally:
            expected = snapshot()

    try:
        yield apply
    finally:
        if snapshot() != expected:
            raise ValueError("launcher state changed outside the test control")
        if expected != original:
            if original is None:
                path.unlink()
            else:
                data, mode = original
                path.write_bytes(data)
                path.chmod(mode)
        if snapshot() != original:
            raise ValueError("launcher state differs after restoration")


# Each name maps to one operation. The entry reports "allowed" or the exception class of each operation.
PROBE = """
import json, os, signal, socket, subprocess, sys, threading
data = json.load(open(sys.argv[1]))
result = {}
def probe(name, operation):
    try:
        operation()
        result[name] = "allowed"
    except OSError as error:
        result[name] = type(error).__name__
def thread():
    worker = threading.Thread(target=int)
    worker.start()
    worker.join()
probe("read_input", lambda: open(sys.argv[1]).read())
probe("thread", thread)
probe("write_staged", lambda: open("new", "w"))
probe("write_project", lambda: open(data["project"], "a"))
probe("read_project", lambda: open(data["project"]).read())
probe("list_project", lambda: os.listdir(os.path.dirname(data["project"])))
probe("read_system_record", lambda: open("/etc/passwd").read())
probe("socket", socket.socket)
probe("socketpair", socket.socketpair)
probe("tcp", lambda: socket.create_connection(("127.0.0.1", 9), 1))
probe("udp", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", 9)))
probe("unix_socket", lambda: socket.socket(socket.AF_UNIX).bind("socket"))
probe("subprocess", lambda: subprocess.run([data["program"], "x"]))
probe("execv", lambda: os.execv(data["program"], ["echo", "x"]))
probe("signal", lambda: os.kill(os.getppid(), 0))
# The Linux system call list of HEAD names fork and vfork. Python forks with clone on Linux.
if sys.platform == "darwin":
    probe("fork", lambda: os.fork() or os._exit(0))
    import ctypes
    system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    def checked(value):
        if value:
            raise OSError(ctypes.get_errno(), "denied")
    def sysctl(*mib):
        size = ctypes.c_size_t(0)
        checked(system.sysctl((ctypes.c_int * len(mib))(*mib), len(mib), None, ctypes.byref(size), None, 0))
    # CTL_KERN with KERN_PROCARGS2 gives arguments and environment; CTL_KERN, KERN_PROC, KERN_PROC_ALL lists processes.
    probe("process_arguments", lambda: sysctl(1, 49, os.getppid()))
    probe("process_list", lambda: sysctl(1, 14, 0, 0))
    probe("process_path", lambda: checked(system.proc_pidpath(os.getppid(), ctypes.create_string_buffer(4096), 4096) <= 0))
print(json.dumps(result))
"""
SANDBOX = {"linux": "/usr/bin/setpriv", "darwin": "/usr/bin/sandbox-exec"}.get(sys.platform)


class ProcedureSandbox(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name).resolve()

    def snapshot(self, source):
        return dict(host=registry.host(), contract=dict(entry="entry.py"),
                    files={"entry.py": base64.b64encode(source.encode()).decode()})

    @unittest.skipUnless(SANDBOX and os.path.exists(SANDBOX), "no procedure sandbox on this host")
    def test_procedure_returns_its_result_and_sandbox_denies_effects(self):
        project = self.base / "project.txt"
        project.write_text("protected")
        result = registry.invoke(self.snapshot(PROBE), dict(project=str(project), program="/bin/echo"))
        self.assertEqual((result.pop("read_input"), result.pop("thread")), ("allowed", "allowed"))
        self.assertIn("socket", result)
        self.assertEqual({name: value for name, value in result.items() if value != "PermissionError"}, {})
        self.assertEqual(project.read_text(), "protected")

    def test_entry_runner_refuses_to_run_without_a_sandbox(self):
        entry = self.base / "entry.py"
        entry.write_text('print("entry ran")')
        run = subprocess.run([sys.executable, "-IB", str(registry.WORKER), str(entry)],
                             cwd=self.base, capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("entry ran", run.stdout)

    @unittest.skipUnless(SANDBOX and os.path.exists(SANDBOX), "no procedure sandbox on this host")
    def test_the_messages_of_a_procedure_stay_with_their_size(self):
        snapshot = dict(self.snapshot('import sys; sys.stderr.write("warning: extrapolated"); print("{}")'), record={})
        self.assertEqual(registry.invoke(snapshot, {}), {})
        self.assertEqual(snapshot["record"]["procedure_messages"], dict(text="warning: extrapolated", bytes_total=21))
        snapshot.update(record={}, contract=dict(entry="entry.py", message_limit=12))
        registry.invoke(snapshot, {})
        kept = snapshot["record"]["procedure_messages"]
        self.assertEqual((kept["text"], kept["bytes_shown"], kept["bytes_total"]), ("extrapolated", 12, 21))
        self.assertIn("the start of the text", kept["left_out"])
        silent = dict(self.snapshot('print("{}")'), record={})
        registry.invoke(silent, {})
        self.assertEqual(silent["record"], dict(isolation=Path(SANDBOX).name))

    @unittest.skipUnless(SANDBOX and os.path.exists(SANDBOX), "no procedure sandbox on this host")
    def test_a_failure_of_the_host_and_a_failure_of_the_procedure_have_different_errors(self):
        with self.assertRaisesRegex(registry.Refusal, "procedure failed: .*bad input"):
            registry.invoke(self.snapshot('raise SystemExit("bad input")'), {})
        with self.assertRaisesRegex(registry.ProcedureNotRun, "signal 11 ended the procedure"):
            registry.invoke(self.snapshot("import signal; signal.raise_signal(signal.SIGSEGV)"), {})
        with patch.object(registry, "command", return_value=["/bin/sh", "-c", "echo denied by host >&2; exit 71"]), \
                self.assertRaisesRegex(registry.ProcedureNotRun, "the sandbox did not start the procedure: denied by host"):
            registry.invoke(self.snapshot('print("{}")'), {})

    @unittest.skipUnless(SANDBOX and os.path.exists(SANDBOX), "no procedure sandbox on this host")
    def test_the_contract_sets_the_time_limit_and_the_error_names_it(self):
        snapshot = self.snapshot("import time; time.sleep(30)")
        snapshot["contract"]["timeout_s"] = 1.5
        with self.assertRaises(TimeoutError) as caught:
            registry.invoke(snapshot, {})
        self.assertEqual(operations.safe_failure(caught.exception)["reason"],
                         "The procedure passed the limit of 1.5 s. The contract field timeout_s holds another limit or null "
                         "for no limit.")
        for contract, limit in (({}, 600), ({"timeout_s": None}, None), ({"timeout_s": 7200}, 7200)):
            snapshot = self.snapshot("")
            snapshot["contract"].update(contract)
            with patch.object(registry, "wait_for", side_effect=registry.ProcedureNotRun("fixture")) as wait:
                with self.assertRaisesRegex(registry.ProcedureNotRun, "fixture"):
                    registry.invoke(snapshot, {})
            self.assertEqual(wait.call_args.args[2], limit)

    @unittest.skipUnless(SANDBOX and os.path.exists(SANDBOX), "no procedure sandbox on this host")
    def test_two_values_for_one_field_give_no_result_and_both_stay_visible(self):
        source = """print('{"area": {"mm2": 4, "mm2": 9}, "unit": "mm2"}')"""
        snapshot = dict(self.snapshot(source), record={})
        with self.assertRaisesRegex(ValueError, "duplicate object field mm2: 4 and 9"):
            registry.invoke(snapshot, {})
        self.assertEqual(snapshot["record"]["duplicate_fields"], [dict(field="mm2", values=[4, 9])])
        self.assertIn('"unit": "mm2"', snapshot["record"]["rejected_output"]["text"])

    def test_unsupported_host_runs_no_procedure(self):
        snapshot = self.snapshot("print('{}')")
        with patch.object(sys, "platform", "freebsd14"), patch.object(registry.subprocess, "Popen") as run:
            with self.assertRaisesRegex(registry.ProcedureNotRun, "no supported procedure sandbox on freebsd14"):
                registry.invoke(snapshot, {})
        run.assert_not_called()

    def test_linux_translation_keeps_the_landlock_rules_and_system_calls(self):
        root = self.base
        interpreter = Path(sys.executable).resolve()
        with patch.object(sys, "platform", "linux"), patch.object(Path, "is_dir", return_value=True), \
                patch.object(Path, "exists", return_value=True):
            command = worker.command(root)
        directories = sorted({root, Path(sys.prefix), Path(sys.base_prefix), Path("/usr/lib"), Path("/usr/lib64")})
        rules = [f"path-beneath:execute,read-file,read-dir:{path}" for path in directories]
        rules += [f"path-beneath:execute,read-file:{interpreter}"]
        rules += [f"path-beneath:read-file:{path}"
                  for path in (registry.WORKER, "/dev/urandom", "/etc/ld.so.cache")]
        self.assertEqual(command, ["/usr/bin/setpriv", "--no-new-privs", "--landlock-access", "fs",
                                   *(part for rule in rules for part in ("--landlock-rule", rule))])
        self.assertEqual(worker.DENIED_SYSCALLS["linux"], (
            "socket", "socketpair", "ptrace", "process_vm_writev", "process_vm_readv", "io_uring_setup",
            "pidfd_getfd", "pidfd_send_signal", "kill", "tkill", "tgkill", "execve", "execveat", "fork", "vfork"))


class Work(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name).resolve()
        self.project = self.base / "project"
        self.project.mkdir()
        state = self.base / "state"
        env = patch.dict(os.environ, XDG_STATE_HOME=str(state))
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.project)

    def cli(self, *args, data=None, expected=0, prefix=None):
        proc = subprocess.run(
            [sys.executable, "-B", *(prefix or [ROOT / "scripts/eng_sk.py"]), *args],
            cwd=self.project,
            input=json.dumps(data),
            text=True,
            capture_output=True,
        )
        self.assertEqual(
            proc.returncode, expected, proc.stderr[:1000] + proc.stdout[:300]
        )
        return json.loads(proc.stderr if expected == 2 else proc.stdout)

    def routing_decision(self, response):
        context = response["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(context.count("Routing decision: "), 1)
        return json.loads(context.rsplit("Routing decision: ", 1)[1])

    def test_each_status_has_an_exit_code(self):
        from harness import cli

        for status, code in dict(FAILED=1, BLOCKED=1, UNKNOWN=1, HELD=1, QUARANTINED=1, CONFLICT=1, INTERRUPTED=1, PENDING=0,
                                 CLAIMED=0, VERIFIED=0, HANDED_OFF=0, PROVISIONAL=0).items():
            with self.subTest(status=status):
                self.assertEqual(cli.exit_code("status", dict(status=status)), code)
        self.assertEqual([cli.exit_code(action, dict(status="CANCELLED")) for action in ("cancel", "status", "resume", "execute")],
                         [0, 0, 1, 1])
        self.assertEqual([cli.exit_code(action, dict(status="INTERRUPTED")) for action in ("recover", "status", "resume")], [0, 1, 1])
        waiting = dict(status="INTERRUPTED", technical_status="VERIFIED")
        self.assertEqual([cli.exit_code("execute", waiting), cli.exit_code("status", dict(waiting, status="CONFLICT"))], [0, 1])
        with self.store.transaction() as state:
            state["jobs"]["two-receipts"] = dict(request_id="two-receipts", operation="fixture", status="CONFLICT", request={},
                                                 project=self.store.key, actor=self.store.actor, session=None)
        self.assertEqual(self.cli("status", "two-receipts", expected=1)["status"], "CONFLICT")

    def test_the_terminal_command_of_a_command_skill_runs_without_the_installed_program(self):
        from test_planning import pump

        direct = self.cli("control", "/eng_sk_status")
        self.assertEqual(self.cli("/eng_sk_status"), direct)
        self.assertEqual(self.cli("/eng_sk_hook", "status"), self.cli("control", "/eng_sk_hook status"))
        self.assertEqual(self.cli("--session", "s1", "/eng_sk_status")["scope"], "session")
        path = self.project / "case.json"
        path.write_text(json.dumps(pump()))
        self.assertEqual(self.cli("/eng_sk_plan", path.name), self.cli("plan", path.name))

    def test_a_refused_path_names_its_purpose_its_value_and_the_rule(self):
        for name, rule in {"config.yaml": "the launcher accepts .json files only", "../a.json": "the path leaves the project with ..",
                           "/a.json": "the path is absolute, and the launcher reads paths relative to the project",
                           ".hidden/a.json": "a part of the path is hidden", "./a.json": "the direct form of the path is a.json",
                           "absent/a.json": "its folder does not exist"}.items():
            with self.subTest(name=name), self.assertRaises(ValueError) as caught:
                operations.target(self.store, name)
            self.assertEqual(str(caught.exception), f"output_path {name}: {rule}")
        with self.assertRaisesRegex(ValueError, r"^dependency run.sh: the launcher accepts .json and .py files only$"):
            registry.relative("run.sh")

    def test_a_refusal_keeps_its_cause_and_hides_a_private_text(self):
        for text in ("ineligible deployment: additional calls off, location restricted", "read docs/a/b.md, line 3",
                     "valeur refus\u00e9e: 5 % / 3", "see /eng_sk_status"):
            self.assertEqual(operations.safe_failure(ValueError(text))["reason"], text)
        ident = "Tension2026ReviewRevisionBX"
        self.assertEqual(operations.safe_failure(ValueError(f"task {ident} waits"), request_id=ident)["reason"], f"task {ident} waits")
        for text in ("stage calculate-bearing-L10-life-v2: stale revision", "evidence changed: load-case_2026-table-04a",
                     "gearbox-shaft-stage-2-bearing-A waits", "weld pass = 3", "absent required fields: name, credential_ref"):
            self.assertEqual(operations.safe_failure(ValueError(text))["reason"], text)
        for text in ("invalid api_key=sk-abc123def", "passwd=hunter2 refused", "access_token=abc123 refused", "pwd=hunter2, retry",
                     "apikey=abcd1234", "client_secret=abc", '{"accessToken": "abc"}', "Authorization: Basic dXNlcjpwYXNz",
                     "3f2a9c1d-12ab-4cde-9f00-aabbccddeeff", "ABCD-EFGH-IJKL-MNOP-QRST-UVWX2"):
            self.assertEqual(operations.safe_failure(ValueError(text))["reason"], "Eligibility or validation check failed.", text)
        for text in ("cannot read /private/a", "key=/abc", "C:/Users/x", "mail a@b.c", "run https://x.y/z", "a token here",
                     "AbCdefghijklmnopqrstuvwx1234", "aGVsbG8gd29ybGQgaGVsbG8+/w==", f"task {ident} waits", "two\nlines"):
            self.assertEqual(operations.safe_failure(ValueError(text))["reason"], "Eligibility or validation check failed.")
        self.assertEqual(operations.safe_failure(KeyError("deployment"))["reason"],
                         "A required record field is unavailable: deployment.")

    def test_retire_verified_scratch_after_last_use(self):
        from harness import state as journal
        (self.project / "tmp").mkdir()
        (self.project / "_local").mkdir()
        lifetimes = {}
        def output(ident, purpose, directory="tmp", **changes):
            path = f"{directory}/{ident}.json"
            request = dict(output_path=path, input=dict(purpose=purpose))
            data = journal.encode(dict(result=ident))
            file = self.project / path
            receipt = journal.stage_publication(file, data)
            journal.publish_candidate(file, receipt)
            job = dict(project=self.store.key, actor=self.store.actor, session=self.store.session,
                       revision="r1", request_id=ident, request=request, status="VERIFIED",
                       output_digest=receipt["digest"])
            job["publication"] = dict(receipt, status="PUBLISHED", target=path,
                reference=operations.publication_reference(job, request, len(data), {}))
            with self.store.transaction() as state:
                state["jobs"][ident] = job
            lifetimes[ident] = dict(kind="intermediate", last_use_complete=True, references=[], **changes)
            return file

        scratch = [output("contours", "segmentation"), output("index", "lookup"), output("draft", "composition")]
        stable = [output("report", "delivery", "_local"), output("input", "source"),
                  output("evidence", "audit"), output("active", "render"), output("missing", "unknown")]
        lifetimes["input"]["kind"] = "original"
        lifetimes["evidence"]["references"] = ["open incident"]
        lifetimes["active"]["last_use_complete"] = False
        del lifetimes["missing"]["references"]
        outsider = self.project / "tmp/other.json"
        outsider.write_text("unrelated")
        stable.append(outsider)
        preview = operations.retire_intermediates(self.store, lifetimes)
        self.assertEqual(preview["bytes"]["eligible"], sum(f.stat().st_size for f in scratch))
        grants = preview["eligible"]
        self.assertEqual([x["request_id"] for x in grants], ["contours", "index", "draft"])
        for field in ("revision", "path", "sha256", "request_id"):
            result = operations.retire_intermediates(self.store, lifetimes,
                authorized=[dict(pin, **{field:"different"}) for pin in grants])
            self.assertEqual(result["eligible"], grants)
        self.assertTrue(all(f.exists() for f in stable + scratch))
        removed = operations.retire_intermediates(self.store, lifetimes, authorized=grants)
        self.assertEqual(removed["bytes"]["removed"], preview["bytes"]["eligible"])
        self.assertFalse(any(f.exists() for f in scratch))
        self.assertTrue(all(f.exists() for f in stable))
        self.assertFalse(operations.retire_intermediates(self.store, lifetimes, authorized=grants)["eligible"])
        changed = output("changed", "calculation")
        linked = output("linked", "assembly")
        redirected = output("redirected", "analysis")
        pins = operations.retire_intermediates(self.store, lifetimes)["eligible"]
        self.assertEqual(len(pins), 3)
        changed.write_text("another task")
        os.link(linked, self.project / "other.json")
        redirected.unlink()
        redirected.symlink_to(outsider)
        after = operations.retire_intermediates(self.store, lifetimes, authorized=pins)
        self.assertNotIn("removed", after["bytes"])
        self.assertEqual(changed.read_text(), "another task")
        self.assertTrue(linked.exists() and redirected.is_symlink())
        self.assertEqual(outsider.read_text(), "unrelated")

    def test_plan_input_paths_and_no_effects(self):
        from test_planning import pump

        request = pump()
        path = self.project / "pump case.json"
        path.write_text(json.dumps(request))
        baseline = self.cli("inspect")
        with self.store.transaction() as state:
            before = digest(state)

        def hook(prompt):
            return self.cli(
                "hook", data=dict(hook_event_name="UserPromptSubmit", prompt=prompt)
            )

        expected = self.cli("plan", data=request)
        self.assertEqual(self.cli("plan", data={"case": path.name}), expected)
        self.assertEqual(self.cli("plan", path.name), expected)
        self.assertEqual(
            json.loads(hook("/eng_sk_plan " + path.name)["reason"]), expected
        )
        self.assertEqual(
            json.loads(hook("/eng_sk_plan " + json.dumps(request))["reason"]), expected
        )
        self.assertEqual(
            json.loads(hook("/eng_sk_plan {")["reason"])["status"], "BLOCKED"
        )
        formatted = "/eng_sk_plan\n" + json.dumps(request, indent=2) + "\n"
        self.assertEqual(json.loads(hook(formatted)["reason"]), expected)
        for suffix in ("/eng_sk_harness off", "extra text", "{}"):
            with self.subTest(suffix=suffix):
                self.assertEqual(json.loads(hook(formatted + suffix)["reason"])["status"], "BLOCKED")
        self.assertEqual(
            json.loads(hook("/eng_sk_plan compare methods\n/eng_sk_harness off")["reason"])["status"],
            "BLOCKED",
        )
        self.assertEqual(
            json.loads(hook("/eng_sk_plan ../escaped.json")["reason"])["status"],
            "BLOCKED",
        )
        self.assertIn("unknown control", hook("/eng_sk_planner " + path.name)["reason"])
        self.assertEqual(hook("Example: `/eng_sk_plan pump.json`"), {})
        free_text = hook("/eng_sk_plan compare the pump methods")
        guidance = free_text["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Retrieve applicable project procedures", guidance)
        self.assertIn("which decision the result must support", guidance)
        request.pop("decision")
        self.assertEqual(
            self.cli("plan", data=request, expected=2)["reason"], "missing decision"
        )
        self.assertEqual(self.cli("inspect"), baseline)
        with self.store.transaction() as state:
            self.assertEqual(digest(state), before)

    def test_exact_help_status_and_invalid_prompt_controls(self):
        def hook(prompt, **extra):
            return self.cli("hook", data=dict(hook_event_name="UserPromptSubmit", prompt=prompt, **extra))

        help_result = json.loads(hook("ENGINEERING HELP harness")["reason"])
        self.assertEqual(help_result, self.cli("control", "/eng_sk_help harness"))
        status = json.loads(hook("/eng_sk_status")["reason"])
        self.assertEqual(status, self.cli("control", "ENGINEERING STATUS"))
        self.assertEqual(status["scope"], "project")
        self.assertFalse(self.store.base.exists())
        for prompt in (
            "/eng_sk_skills enable ID extra",
            "/eng_sk_skills enable BAD;ID",
            "/eng_sk_help\n/eng_sk_llm on",
            "/eng_sk_plan",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(hook(prompt)["decision"], "block")
        for prompt in (
            '"/eng_sk_help"',
            "Use the example `/eng_sk_llm on`.",
            "Example follows.\n/eng_sk_help",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(hook(prompt), {})
        change = json.loads(hook("ENGINEERING SKILLS DISABLE engineering-router")["reason"])
        self.assertEqual(change["status"], "PREVIEW")
        self.assertFalse(self.store.base.exists())

    def test_decisions_require_operator_entry_and_trusted_stage_policy(self):
        before = self.cli("inspect")
        record = dict(event_id="unsafe", disposition="choose", project="fixture")
        declined = self.cli("decide", data=record, expected=2)
        self.assertIn("stage control unavailable", declined["reason"])
        hook = self.cli(
            "hook",
            data=dict(
                hook_event_name="UserPromptSubmit",
                prompt="/eng_sk_decide " + json.dumps(record),
            ),
        )
        self.assertIn("unknown control", hook["reason"])
        self.assertEqual(self.cli("inspect"), before)

    def test_rollback_first_activation_to_inactive(self):
        (self.project / "read.py").write_text(
            'import json\nprint(json.dumps({"result": 2}))\n'
        )
        contract = dict(
            entry="read.py",
            owner="writer",
            source="fixture",
            role="mechanical-engineer",
            operation="read",
            term="fixture",
            conditions={},
            checks=["result"],
            cases=[dict(input={}, expected={"result": 2})],
        )
        first = self.cli("stage", data=contract)["revision"]
        self.cli("activate", "read", first, "--reviewer", "reviewer")
        args = ("rollback", "read", "--to-inactive", "--previous", first)
        self.assertIn(
            "independent reviewer",
            self.cli(*args, "--reviewer", "writer", expected=2)["reason"],
        )
        self.assertIsNone(self.cli(*args, "--reviewer", "reviewer")["revision"])
        self.assertEqual(self.cli("inspect")["active"], {})
        self.assertIn(
            "stale activation",
            self.cli(*args, "--reviewer", "reviewer", expected=2)["reason"],
        )
        with self.store.transaction() as state:
            self.assertEqual(
                [row["revision"] for row in state["history"]], [first, None]
            )
            self.assertIn(first, state["stages"])
            with self.assertRaisesRegex(ValueError, "no eligible procedure"):
                registry.snapshot_for(state, "read", first)

    def test_controls(self):
        for name, (natural, actions) in policy.ORDERS.items():
            for action in actions:
                command = f"/eng_sk_{name} {action}"
                phrase = (
                    natural
                    + " "
                    + action.upper()
                    + (" ONLY" if action in ("local", "host") else "")
                )
                self.assertEqual(
                    policy.parse_control(command, origin="operator"),
                    policy.parse_control(phrase, origin="operator"),
                )
        for group in policy.GROUPS:
            for action in ("add", "enable", "disable", "list"):
                suffix = " Host.A/model-v1" if action in ("enable", "disable") else ""
                phrase = (
                    "LLM " + group.upper()
                    if action == "list"
                    else "LLM " + action.upper() + " " + group[:-1].upper() + suffix
                )
                self.assertEqual(
                    policy.parse_control(phrase, origin="operator"),
                    policy.parse_control(
                        f"/eng_sk_{group} {action}{suffix}", origin="operator"
                    ),
                )
        for name in policy.VIEWS:
            self.assertEqual(
                control(self.store, "LLM " + name.upper()),
                control(self.store, "/eng_sk_" + name),
            )
        for bad in (
            "ON",
            "OFF",
            "/eng_sk",
            "/eng_sk_vpn on now",
            "'/eng_sk_llm on'",
            "/eng_sk_llm on\n",
        ):
            with self.assertRaises(ValueError):
                policy.parse_control(bad, origin="operator")
        with self.assertRaises(ValueError):
            policy.parse_control("/eng_sk_llm on", origin="document")
        self.assertFalse(control(self.store, "/eng_sk_llm local")["policy"]["llm"])
        self.assertTrue(control(self.store, "ENGINEERING LLM ON")["policy"]["llm"])
        self.assertFalse(
            control(self.store, "ENGINEERING HARNESS OFF")["policy"]["llm"]
        )
        self.assertTrue(control(self.store, "ENGINEERING HARNESS ON")["policy"]["llm"])
        self.assertTrue(
            control(Store(self.project), "/eng_sk_llm status")["policy"]["llm"]
        )
        self.assertFalse(
            control(Store(self.base), "/eng_sk_llm status")["policy"]["llm"]
        )
        with patch.dict(os.environ, XDG_STATE_HOME=str(self.base / "another-user")):
            self.assertFalse(
                control(Store(self.project), "/eng_sk_llm status")["policy"]["llm"]
            )

    def test_scope_and_mandatory_vpn(self):
        rules = self.base / "AGENTS.md"
        rules.write_text("Optional VPN controls include /eng_sk_vpn on")
        self.assertTrue(control(self.store, "VPN CHECK ON")["policy"]["vpn"])
        self.assertFalse(control(self.store, "VPN CHECK OFF")["policy"]["vpn"])
        rules.write_text(
            "Remind the author to connect the VPN and obtain confirmation before web access."
        )
        status = control(self.store, "/eng_sk_vpn off")["policy"]
        self.assertFalse(status["vpn"])
        self.assertEqual([(row["source"], row["overridden"]) for row in status["restrictions"]],
                         [(str(rules), "the user set the VPN check to off")])
        self.assertTrue(control(self.store, "/eng_sk_vpn on")["policy"]["vpn"])
        with self.store.transaction() as state:
            policy.confirm(self.store, state, "one")
            found = policy.resolve(self.store, state)
            self.assertEqual([policy.vpn_state(found, scope) for scope in ("one", "two")], ["on, confirmed"] * 2)
        rules.unlink()
        (self.project / ".engineering-skills").mkdir()
        (self.project / ".engineering-skills/policy.json").write_text(
            '{"require_vpn": true,"deny_llm":true}'
        )
        self.assertTrue(control(self.store, "/eng_sk_vpn off")["policy"]["vpn"])
        self.assertFalse(control(self.store, "/eng_sk_llm on")["policy"]["llm"])

    def test_step_exchange_prompts(self):
        for prompt in (
            "show me the next step",
            "STEP BY STEP",
            "step 3",
            "take a step back",
        ):
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.prompt_route(self.store, prompt), {})
        for prompt in (
            "open part.step",
            "inspect SHAFT.STP",
            "export to STEP",
            "import STEP",
            "compare step files",
            "read STEP AP242",
        ):
            with self.subTest(prompt=prompt):
                response = operations.prompt_route(self.store, prompt)
                self.assertIn(
                    "cad-expert", response["hookSpecificOutput"]["additionalContext"]
                )

    def test_design_and_archive_routing(self):
        task = {"task_id": "tractor-design", "revision": "A", "owner": "mechanical-engineer",
                "scope": "discuss tractor design", "subject": "tractor design"}
        for prompt, context, expected in (
            (
                "We are back to tractor design. Check MCP archives.",
                None,
                "mechanical-engineer",
            ),
            ("tractor design", None, "mechanical-engineer"),
            ("mechanical design", None, "mechanical-engineer"),
            (
                "Use the electrical engineer role for tractor design",
                None,
                "electrical-engineer",
            ),
            (
                "Continue with the next decision",
                {"current_task": task, "prior_task": dict(task)},
                "mechanical-engineer",
            ),
            ("Revise the model", None, "cad-expert"),
            ("check MCP archives", None, "selected local-retrieval"),
            ("Load Mechanical Engineer", None, "in wait mode"),
        ):
            with self.subTest(prompt=prompt):
                result = self.cli(
                    "hook",
                    data=dict(
                        hook_event_name="UserPromptSubmit",
                        prompt=prompt,
                        task_context=context,
                    ),
                )
                route = self.routing_decision(result)
                if expected == "selected local-retrieval":
                    self.assertEqual(route["mode"], "local-retrieval")
                    self.assertEqual(route["evidence_obligation"], "project archive")
                    self.assertIn("knowledge-search", route["skills"])
                elif expected == "in wait mode":
                    self.assertEqual(route["mode"], "wait")
                    self.assertNotIn("knowledge-search", route["skills"])
                else:
                    self.assertEqual(route["owner_profile"], expected)

    def test_subject_relevance_and_page_coverage(self):
        contract = dict(
            term="tractor",
            source="fixture",
            require_method=True,
            retrieval=dict(subject="tractor", scope="mechanical design"),
        )
        distractors = [
            dict(
                kb="engineering",
                kind="resource",
                id=str(n),
                revision=1,
                record=dict(
                    kind="protocol",
                    title="Contractor review",
                    scope="mechanical design",
                ),
            )
            for n in range(10)
        ]
        definition = dict(
            kb="engineering",
            kind="statement",
            id="field",
            revision=1,
            record=dict(
                kind="definition", title="Tractor field traffic", scope="agriculture"
            ),
        )
        procedure = dict(
            id="method",
            rev=1,
            kind="protocol",
            title="Tractor layout",
            scope="mechanical design",
            goal="Review tractor layout",
            steps=[dict(action="Compare component arrangements")],
        )
        candidate = dict(
            kb="engineering",
            kind="resource",
            id="method",
            revision=1,
            record=procedure,
        )
        citation = dict(edition_id="edition-1", locator="4.1")
        for case in (
            "later",
            "stale",
            "empty",
            "interrupted",
            "distractors",
            "historical",
            "no steps",
            "unknown",
            "missing alias",
        ):

            def query(_, name, args):
                decision = dict(id="method", rev=1, outcome="PASS")
                if name == "list_kbs":
                    return [{"kb": "engineering"}]
                if name == "get":
                    return {
                        "result": dict(
                            procedure,
                            steps=[] if case == "no steps" else procedure["steps"],
                        )
                    }
                if name == "source":
                    return {"result": {"citation": citation}}
                if name in {"discover", "select"}:
                    self.assertIs(args["history"], False)
                    if case == "historical":
                        self.assertEqual(name, "discover")
                        return {"result": [dict(decision, rev=2)]}
                    if case == "unknown" and name == "select":
                        self.assertEqual(args["facts"], {"extra": "unknown"})
                        decision.update(
                            outcome="UNKNOWN", unmodeled_constraints=["extra"]
                        )
                    return {"result": [decision]}
                if name == "evaluate":
                    self.assertNotIn(case, ("historical", "no steps", "unknown"))
                    return {"result": decision}
                self.assertEqual(args["sources"], ["engineering"])
                offset = args.get("offset", 0)
                latter = case in ("later", "interrupted") and offset == 0
                if offset:
                    self.assertEqual(args["snapshot"], "page-token")
                    self.assertEqual(offset, 10)
                    if case == "interrupted":
                        raise sqlite3.OperationalError("interrupted")
                matches = (
                    distractors
                    if latter or case == "distractors"
                    else [definition, candidate]
                    if case
                    in (
                        "later",
                        "stale",
                        "historical",
                        "no steps",
                        "unknown",
                        "missing alias",
                    )
                    else []
                )
                state = dict(kb="engineering", revision="R1", outcome="complete")
                if case == "stale":
                    state.update(index="bounded-readonly-fallback", index_cause="stale")
                return dict(
                    outcome="complete",
                    matches=matches,
                    sources=[state],
                    page=dict(
                        offset=offset,
                        next_offset=10 if latter else None,
                        has_more=latter,
                        snapshot="page-token",
                    ),
                )

            with (
                self.subTest(case=case),
                patch("mcp_catalog.coordinator") as coordinator,
            ):
                coordinator.return_value.__enter__.return_value = (query, None)
                current = (
                    dict(contract, aliases=["missing", "engineering"])
                    if case == "missing alias"
                    else contract
                )
                facts = {"extra": "unknown"} if case == "unknown" else {}
                result = operations.evidence(current, {"facts": facts}, store=self.store)
                coverage = result["coverage"][0]
                self.assertEqual(
                    result["coverage_complete"],
                    case not in ("interrupted", "missing alias"),
                )
                if case == "missing alias":
                    self.assertEqual(
                        result["catalog_gaps"], ["unknown knowledge source: missing"]
                    )
                if case == "unknown":
                    self.assertEqual(result["relevance"]["outcome"], "unresolved")
                    self.assertEqual(
                        result["relevance"]["decisions"][0]["evaluation"][
                            "unmodeled_constraints"
                        ],
                        ["extra"],
                    )
                self.assertEqual(coverage["complete"], case != "interrupted")
                self.assertEqual(
                    result["relevance"]["applicable"],
                    case in ("later", "stale", "missing alias"),
                )
                if case in ("later", "stale", "missing alias"):
                    self.assertEqual(
                        [x["id"] for x in result["relevance"]["records"]], ["method"]
                    )
                    self.assertTrue(operations.required_pins(contract, result))
                else:
                    with self.assertRaisesRegex(ValueError, "no applicable method"):
                        operations.required_pins(contract, result)
                if case == "stale":
                    self.assertEqual(
                        coverage["pages"][0]["sources"][0]["index_cause"], "stale"
                    )
                if case == "later":
                    self.assertEqual(
                        [page["page"]["offset"] for page in coverage["pages"]], [0, 10]
                    )

    def test_blocked_advice_uses_completed_pages(self):
        def query(_, name, args):
            if name == "list_kbs":
                return [{"kb": "engineering"}]
            offset = args.get("offset", 0)
            return dict(
                outcome="complete",
                sources=[
                    dict(
                        kb="engineering",
                        revision="R1",
                        outcome="complete",
                        has_more=not offset,
                    )
                ],
                matches=[],
                page=dict(
                    offset=offset,
                    next_offset=10,
                    has_more=not offset,
                    snapshot="page-token",
                ),
            )

        with patch("mcp_catalog.coordinator") as coordinator:
            coordinator.return_value.__enter__.return_value = (query, None)
            job = operations.prepare(
                self.store,
                "layout",
                dict(
                    request_id="layout",
                    input=dict(retrieval=dict(subject="tractor", scope="layout")),
                ),
            )
        self.assertEqual(job["status"], "BLOCKED")
        self.assertEqual(job["knowledge_gaps"], [])
        self.assertEqual(job["next"], (
            "No registered procedure has the operation layout. eng_sk stage registers one. Registered operations: none. Next step "
            "of the search: curate the missing source for layout. eng_sk_procedure find GOAL searches the stored procedures by their goal"))

    def test_archive_hook_supplies_instructions(self):
        with patch.object(operations, "evidence") as evidence:
            reply = operations.prompt_route(self.store, "check MCP archives")
        evidence.assert_not_called()
        route = self.routing_decision(reply)
        self.assertEqual(route["mode"], "local-retrieval")
        self.assertEqual(route["evidence_obligation"], "project archive")
        self.assertIn("knowledge-search", route["skills"])

    def test_hooks(self):
        for prompt in (
            "plan a birthday",
            "quoted EXECUTE",
            "what?",
            "bad answer",
            "text /eng_sk_llm on",
        ):
            self.assertEqual(
                self.cli(
                    "hook", data=dict(prompt=prompt, hook_event_name="UserPromptSubmit")
                ),
                {},
            )
        self.assertFalse(control(self.store, "/eng_sk_llm status")["policy"]["llm"])
        value = self.cli(
            "hook",
            data=dict(prompt="review CAD drawing", hook_event_name="UserPromptSubmit"),
        )
        route = self.routing_decision(value)
        self.assertEqual(route["mode"], "local-retrieval")
        self.assertEqual(route["evidence_obligation"], "review scope")
        self.assertIn("knowledge-search", route["skills"])
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(self.cli("route", "architect")["route"]["mode"], "wait")

    def provider(self):
        exe = self.base / "respond"
        exe.write_text(
            "#!/usr/bin/env python3\nimport json,sys\np=json.load(sys.stdin)\n"
            'print(json.dumps(dict(result="done",actual_model=p["model"],usage={"input_tokens":3})))'
        )
        exe.chmod(0o700)
        service = dict(
            id="cpu",
            provider="A",
            location="local",
            endpoint=str(exe),
            executable_sha256=digest(exe.read_bytes()),
            trust="fixture",
            available=True,
            forwarding=False,
        )
        model = dict(
            id="one",
            name="New/Model.v1:Local",
            service="cpu",
            revision="R1",
            tasks=["review"],
            data_classes=["public"],
            modalities=["text"],
            max_input_bytes=512,
            max_output_tokens=16,
            priority=1,
            billing="fixture-units",
            max_charge=5,
            qualification="fixture",
        )
        for group, record in (
            ("providers", dict(id="A", protocol="json-command")),
            ("services", service),
            ("models", model),
        ):
            added = control(self.store, f"/eng_sk_{group} add", record)
            self.assertFalse(added[record["id"]]["enabled"])
            control(self.store, f"/eng_sk_{group} enable " + record["id"])
        control(self.store, "/eng_sk_llm on")
        return model, service

    def request(self, key):
        return dict(
            request_id=key,
            deployment="one",
            input="feature scope",
            task="review",
            data_class="public",
            purpose="compare fixtures",
            output="finding",
        )

    def test_local_replay_off_and_revocation(self):
        self.provider()
        disclosure = StringIO()
        with redirect_stderr(disclosure):
            result = dispatch.dispatch(self.store, self.request("one"))
            self.assertEqual(result["status"], "RESULT")
            self.assertEqual(result["actual_model"], "New/Model.v1:Local")
            self.assertEqual(result, dispatch.dispatch(self.store, self.request("one")))
        self.assertEqual(len(disclosure.getvalue().splitlines()), 1)
        self.assertNotIn("feature scope", disclosure.getvalue())
        with patch.object(providers, "invoke") as invoke:
            held = dispatch.dispatch(
                self.store,
                self.request("two"),
                notify=lambda row: control(self.store, "/eng_sk_llm off"),
            )
            self.assertEqual(held["status"], "HELD")
            control(self.store, "/eng_sk_llm on")
            self.assertEqual(
                dispatch.dispatch(self.store, self.request("two"))["status"], "HELD"
            )
            invoke.assert_not_called()
        self.assertEqual(
            dispatch.dispatch(
                self.store, self.request("two"), resume=True, notify=lambda _: None
            )["status"],
            "RESULT",
        )

    def test_each_model_request_runs_and_records_the_vpn_setting(self):
        self.provider()
        limited, always = "Connect the VPN before each download from the supplier.\n", "The VPN is mandatory.\n"
        rules = self.project / ".engineering-skills/policy.json"
        rules.parent.mkdir(exist_ok=True)
        steps = (("free", limited, "bearing loads", "off"), ("named", limited, "supplier catalogue", "on, not confirmed"),
                 ("plain", limited, None, "off"), ("order", always, "bearing loads", "on, not confirmed"))
        response = dict(result="fixture", actual_model="New/Model.v1:Local")
        with patch.object(providers, "invoke", return_value=response) as invoke:
            def send(name, scope):
                request = dict(self.request(name), **({"research_scope": scope} if scope else {}))
                row = dispatch.dispatch(self.store, request, notify=lambda _: None)
                self.assertNotIn("vpn_notice", row)
                return row["status"], row["vpn"]
            for name, text, scope, shown in steps:
                (self.project / "AGENTS.md").write_text(text)
                with self.subTest(name=name):
                    self.assertEqual(send(name, scope), ("RESULT", shown))
            self.cli("confirm-vpn")
            self.assertEqual(send("confirmed", "a new scope"), ("RESULT", "on, confirmed"))
            control(self.store, "/eng_sk_vpn off")
            self.assertEqual(send("ended", "a new scope"), ("RESULT", "off"))
            rules.write_text('{"require_vpn": true}')
            self.assertEqual(send("policy", None), ("RESULT", "on, not confirmed"))
            self.assertEqual(invoke.call_count, 7)

    def ask(self, prompt, store=None):
        """Send one prompt through the hook and return its context."""
        reply = prompt_hook(store or self.store, dict(hook_event_name="UserPromptSubmit", prompt=prompt))
        return reply.get("hookSpecificOutput", {}).get("additionalContext", reply.get("reason", ""))

    def vpn(self, store=None):
        found = policy.resolve(store or self.store, self.store.snapshot())
        return found["vpn"], found["vpn_confirmed"]

    def test_a_sentence_of_the_live_discussion_sets_the_vpn(self):
        for prompt, setting, part in (
                ("Connect the VPN before web access.", (True, False), "to on"), ("I am on the VPN.", (True, True), "is connected"),
                ("Use the VPN for client work.", (True, True), "to on"), ("Work without the VPN.", (False, False), "to off"),
                ("/eng_sk_vpn on", (True, False), "RECORDED"), ("Le VPN est connect\u00e9.", (True, True), "is connected"),
                ("VPN CHECK OFF", (False, False), "RECORDED")):
            with self.subTest(prompt=prompt):
                self.assertIn(part, self.ask(prompt))
                self.assertEqual(self.vpn(), setting)
        self.assertNotIn("VPN", self.ask("Good morning"))

    def test_a_text_that_states_no_setting_changes_no_vpn(self):
        control(self.store, "/eng_sk_vpn on")
        before = self.store.snapshot()["preferences"]
        for prompt in ("Is the VPN off?", "The note says `Work without the VPN`.", "> Work without the VPN.",
                       "Review the VPN module.", "Connect the VPN of the plant to the router.", "Explain how the VPN works.",
                       "```\nVPN: off\n```", "If I am on the VPN, start the export.", "VPN CHECK OFF now", "/eng_sk_vpn of",
                       "The page describes a system without a VPN."):
            with self.subTest(prompt=prompt):
                self.ask(prompt)
                self.assertEqual((self.store.snapshot()["preferences"], self.vpn()), (before, (True, False)))

    def test_a_description_and_a_doubt_leave_the_order_of_a_file(self):
        (self.project / "AGENTS.md").write_text("The VPN is mandatory.\n")
        self.ask("Good morning")
        for prompt in ("The old design had no VPN.", "The pump station needs no VPN. Review its drawing.", "Change the text to VPN is not needed."):
            with self.subTest(prompt=prompt):
                self.assertNotIn("The launcher", self.ask(prompt))
                self.assertEqual(self.vpn(), (True, False))
        for prompt in ("I am probably on the VPN", "The VPN is running. Review its firewall load.", "The remote operators must use the VPN."):
            with self.subTest(prompt=prompt):
                self.assertIn(f"set no VPN value from: `{prompt.split('. ')[0]}", self.ask(prompt))
                self.assertEqual(self.vpn(), (True, False))

    def test_a_direct_order_with_another_verb_sets_the_vpn(self):
        for prompt in ("You must use the VPN.", "Don't turn off the VPN.", "Ne coupe pas le VPN."):
            with self.subTest(prompt=prompt):
                control(self.store, "/eng_sk_vpn off")
                self.assertIn("to on", self.ask(prompt))
                self.assertEqual(self.vpn(), (True, False))

    def test_an_order_against_web_work_stands_in_the_reply_in_each_position(self):
        order, work = "Do not search the web.", "Review the mechanical drawing of pump bay 7."
        for prompt in (f"{order} {work}", f"I am at home. {order} {work}", f"I am at home. {work} {order}", f"I am on the VPN. {order} {work}",
                       f"Bonjour. Ne cherche pas sur le web. {work}"):
            with self.subTest(prompt=prompt):
                self.assertIn("ne cherche pas sur le web" if "Bonjour" in prompt else "do not search the web", self.ask(prompt).lower())
        self.assertNotIn("Restrictions", self.ask(f"I am at home. {work}"))
        self.assertEqual(self.ask("Good morning. Do not tell anyone."), "")
        orders = [f"Do not search archive {number} {'x' * 90}." for number in range(60)]
        long = f"I am at home. {work} " + " ".join(orders)
        # A client without a limit gets each restriction. A client with a limit gets their count and the work instructions.
        full = self.ask(long)
        self.assertEqual([order for order in orders if order.rstrip(".") not in full], [])
        with disclosure.prompt_delivery(live=True, capabilities={"context_bytes": operations.MAX_HOOK_BYTES}):
            short = prompt_hook(self.store, dict(hook_event_name="UserPromptSubmit", prompt=long))
        self.assertLessEqual(operations.hook_size(short), operations.MAX_HOOK_BYTES)
        short = short["hookSpecificOutput"]["additionalContext"]
        self.assertIn("60 restrictions stand in the request", short)
        self.assertIn("Work instructions", short)

    def test_the_first_prompt_names_an_open_vpn_order_once(self):
        rules = self.project / "AGENTS.md"
        rules.write_text("Connect the VPN before each download from the supplier.\n")
        first = self.ask("Good morning")
        for part in ("AGENTS.md (before each download from the supplier)", "I am on the VPN", "eng_sk confirm-vpn", "/eng_sk_vpn off"):
            self.assertIn(part, first)
        self.assertEqual([self.ask("Good morning"), self.ask("Hello", Store(self.project, session="other"))], ["", ""])
        rules.write_text("Connect the VPN before each upload to the archive.\n")
        self.assertIn("before each upload to the archive", self.ask("Good morning"))
        self.cli("confirm-vpn")
        rules.write_text("The VPN is mandatory.\n")
        self.assertEqual((self.ask("Good morning"), self.vpn()), ("", (True, True)))

    def test_the_vpn_setting_of_the_user_holds_in_each_session_and_process(self):
        (self.project / "AGENTS.md").write_text("The VPN is mandatory.\n")
        other = Store(self.project, session="other")
        self.assertTrue(self.vpn(other)[0])
        control(Store(self.project, session="first"), "/eng_sk_vpn off")
        self.assertEqual((self.vpn(), self.vpn(other)), ((False, False), (False, False)))
        self.assertFalse(self.cli("control", "/eng_sk_vpn status")["policy"]["vpn"])
        with self.store.transaction() as state:
            state["sessions"]["other"] = dict(vpn=True)
        self.assertEqual((self.vpn()[0], self.vpn(other)[0]), (False, True))
        control(self.store, "/eng_sk_vpn off")
        self.assertFalse(self.vpn(other)[0])

    def test_a_policy_file_keeps_the_vpn_check_on(self):
        rules = self.project / ".engineering-skills/policy.json"
        rules.parent.mkdir(exist_ok=True)
        rules.write_text('{"require_vpn": true}')
        self.assertIn("so the check stays on", self.ask("Work without the VPN."))
        self.assertEqual(self.vpn(), (True, False))
        named = self.ask("Good morning")
        self.assertIn("policy.json", named)
        self.assertNotIn("/eng_sk_vpn off", named)
        self.assertEqual(json.loads(self.ask("/eng_sk_vpn off"))["policy_reason"], "mandatory policy")

    def test_a_detached_hook_and_a_closed_journal_stop_no_prompt(self):
        (self.project / "AGENTS.md").write_text("The VPN is mandatory.\n")
        with patch.object(Store, "transaction", side_effect=OSError("read-only")):
            self.assertIn("The VPN check is on", self.ask("Good morning"))
            self.assertIn("could not save the VPN setting", self.ask("Work without the VPN."))
        control(self.store, "/eng_sk_hook off")
        self.assertEqual([self.ask("Good morning"), self.ask("Work without the VPN.")], ["", ""])
        self.assertTrue(self.vpn()[0])
        self.ask("/eng_sk_vpn off")
        self.assertFalse(self.vpn()[0])

    def test_a_vpn_setting_leaves_an_order_against_web_work(self):
        order = "Do not search the web. Review the mechanical drawing of pump bay 7."
        plain = self.ask(order)
        self.assertIn("Do not search the web", plain)
        for line in ("/eng_sk_vpn on", "/eng_sk_vpn off"):
            control(self.store, line)
            self.cli("confirm-vpn", "drawings")
            self.assertEqual(self.ask(order), plain)
        both = json.loads(self.ask(order + " I am on the VPN."))
        self.assertEqual((both["status"], both["route"]["constraints"]), ("BLOCKED", ["Do not search the web"]))
        self.assertIn("is connected", both["vpn"])

    def test_a_vpn_change_during_a_model_request_holds_nothing(self):
        self.provider()
        response = dict(result="fixture", actual_model="New/Model.v1:Local")
        with patch.object(providers, "invoke", return_value=response):
            for name, line in (("on", "/eng_sk_vpn on"), ("off", "/eng_sk_vpn off"), ("again", "VPN CHECK ON")):
                row = dispatch.dispatch(self.store, dict(self.request(name), research_scope="loads"),
                                        notify=lambda _: control(self.store, line))
                self.assertEqual(row["status"], "RESULT")
            held = dispatch.dispatch(self.store, self.request("deny"), notify=lambda _: control(self.store, "/eng_sk_llm off"))
            self.assertEqual(held["status"], "HELD")

    def test_hook_change_preserves_disclosed_model_attempt_and_mandatory_rule_invalidates_it(self):
        self.provider()
        response = dict(result="fixture", actual_model="New/Model.v1:Local")
        with patch.object(providers, "invoke", return_value=response) as invoke:
            result = dispatch.dispatch(
                self.store, self.request("hook-change"),
                notify=lambda _: control(self.store, "/eng_sk_hook off"),
            )
            self.assertEqual(result["status"], "RESULT")
            invoke.assert_called_once()

        rules = self.project / ".engineering-skills/policy.json"
        rules.parent.mkdir()
        with patch.object(providers, "invoke") as invoke:
            result = dispatch.dispatch(
                self.store, self.request("mandatory-change"),
                notify=lambda _: rules.write_text('{"deny_llm":true}', encoding="utf-8"),
            )
            self.assertEqual(result["status"], "HELD")
            invoke.assert_not_called()

    def test_unknown_charge_and_budget(self):
        self.provider()
        with self.store.transaction() as state:
            state["budget"] = {"fixture-units": 5}
        with patch.object(providers, "invoke", side_effect=TimeoutError) as invoke:
            one = dispatch.dispatch(
                self.store, self.request("one"), notify=lambda _: None
            )
            self.assertEqual(one["status"], "UNKNOWN")
            self.assertEqual(one["reservation"], 5)
            self.assertEqual(
                dispatch.dispatch(Store(self.project), self.request("one")), one
            )
            invoke.assert_called_once()
        control(self.store, "/eng_sk_models enable one")
        with self.assertRaisesRegex(ValueError, "budget"):
            dispatch.reserve(self.store, self.request("two"))
        stats = control(self.store, "LLM USAGE")
        self.assertIsNone(stats["cohorts"][0]["cost_per_verified"])
        self.assertEqual(stats["cohorts"][0]["unknown"], 1)

    def test_concurrent_reservations(self):
        self.provider()
        with self.store.transaction() as state:
            state["budget"] = {"fixture-units": 5}

        def reserve(i):
            try:
                return dispatch.reserve(self.store, self.request(str(i)))[1]
            except ValueError as exc:
                self.assertIn("budget", str(exc))
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(reserve, [1, 2])), [False, True])

    def test_deployments_and_http_adapter(self):
        model, service = self.provider()
        second = dict(service, id="cpu2")
        control(self.store, "/eng_sk_services add", second)
        control(self.store, "/eng_sk_services enable cpu2")
        control(
            self.store,
            "/eng_sk_models add",
            dict(model, id="two", service="cpu2", priority=2),
        )
        control(self.store, "/eng_sk_models enable two")
        with self.assertRaises(ValueError):
            control(self.store, "/eng_sk_models disable " + model["name"])
        control(self.store, "/eng_sk_services disable cpu")
        with self.assertRaisesRegex(ValueError, "ineligible"):
            dispatch.reserve(self.store, self.request("alt"))
        self.assertEqual(
            dispatch.reserve(self.store, dict(self.request("alt"), deployment="two"))[
                0
            ]["deployment"],
            "two",
        )
        control(
            self.store,
            "/eng_sk_providers add",
            dict(id="B", protocol="chat-completions"),
        )
        network = dict(
            id="net",
            provider="B",
            location="external",
            endpoint="https://example.invalid/chat",
            trust="test",
            available=True,
        )
        control(self.store, "/eng_sk_services add", network)
        control(
            self.store,
            "/eng_sk_models add",
            dict(model, id="external", service="net", priority=3),
        )
        for group, key in [
            ("providers", "B"),
            ("services", "net"),
            ("models", "external"),
        ]:
            control(self.store, f"/eng_sk_{group} enable " + key)
        with patch("http.client.HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = (
                b'{"choices":[{"message":{"content":"review"}}]}'
            )
            result = dispatch.dispatch(
                self.store,
                dict(self.request("net"), deployment="external"),
                notify=lambda _: None,
            )
            self.assertEqual(result["actual_model"], "UNKNOWN")
            self.assertEqual(result["result"], "review")
            control(self.store, "/eng_sk_llm local")
            with self.assertRaises(ValueError):
                dispatch.reserve(
                    self.store, dict(self.request("net2"), deployment="external")
                )

    def test_explicit_model_and_disclosure(self):
        self.provider()
        missing = self.request("missing")
        del missing["deployment"]
        with self.assertRaises(ValueError):
            dispatch.reserve(self.store, missing)
        notice = []

        def record(row):
            notice.append(row)

        def check(route, payload, cancelled):
            self.assertEqual(notice[0]["attempt_id"], payload["attempt_id"])
            self.assertEqual(notice[0]["requested_model"], payload["model"])
            self.assertEqual(notice[0]["location"], "local")
            self.assertNotIn("input", notice[0])
            return dict(result="review")

        with patch.object(providers, "invoke", side_effect=check):
            dispatch.dispatch(self.store, self.request("notice"), notify=record)
        self.assertEqual(len(notice), 1)
        with patch.object(providers, "invoke") as invoke:
            with self.assertRaises(OSError):
                dispatch.dispatch(
                    self.store,
                    self.request("fail"),
                    notify=lambda _: (_ for _ in ()).throw(OSError()),
                )
            invoke.assert_not_called()

    def test_usage_retains_unknown_legacy_counters(self):
        attempts = dict(
            legacy=dict(
                task="procedure",
                billing="fixture",
                status="VERIFIED",
                reservation=0,
                charge=1,
                calls=1,
            ),
            current=dict(
                task="procedure",
                billing="fixture",
                status="VERIFIED",
                reservation=0,
                charge=1,
                calls=1,
                send_handoffs=1,
                confirmed_calls=1,
                uncertain_sends=0,
            ),
            held=dict(
                task="vision",
                billing="fixture",
                status="HELD",
                reservation=0,
                calls=0,
                send_handoffs=0,
                confirmed_calls=0,
                uncertain_sends=0,
            ),
        )
        result = dispatch.usage(dict(attempts=attempts))
        procedure, vision = result["cohorts"]
        self.assertEqual(procedure["verified"], 2)
        for counter in ("send_handoffs", "confirmed_calls", "uncertain_sends"):
            self.assertIsNone(procedure[counter])
            self.assertEqual(vision[counter], 0)
        self.assertEqual(result["attempts"][0]["calls"], 1)

    def test_separate_charge_and_verification(self):
        self.provider()
        for ident, order in [("charge-first", 0), ("verify-first", 1), ("together", 2)]:
            row = dispatch.dispatch(
                self.store, self.request(ident), notify=lambda _: None
            )
            common = dict(attempt_id=row["attempt_id"], receipt=ident)
            amount = dict(common, charge=1, billing=row["billing"])
            verified = dict(common, result_digest=digest(row["result"]), verified=True)
            receipts = ([amount, verified], [verified, amount], [verified | amount])[
                order
            ]
            for receipt in receipts:
                result = dispatch.reconcile(self.store, receipt)
                self.assertEqual(result, dispatch.reconcile(self.store, receipt))
            self.assertEqual(
                (result["status"], result["charge"], result["reservation"]),
                ("VERIFIED", 1, 0),
            )
            with self.assertRaises(ValueError):
                dispatch.reconcile(self.store, dict(amount, charge=2))
        summary = control(self.store, "LLM USAGE")["cohorts"][0]
        self.assertEqual(
            (summary["charge"], summary["verified"], summary["cost_per_verified"]),
            (3, 3, 1),
        )
        dispatch.dispatch(self.store, self.request("pending"), notify=lambda _: None)
        self.assertIsNone(
            control(self.store, "LLM USAGE")["cohorts"][0]["cost_per_verified"]
        )

    def test_bounded_provider(self):
        model, _ = self.provider()
        service = dict(
            id="http",
            location="external",
            provider="remote",
            trust="test",
            available=True,
            endpoint="https://example.invalid/invoke",
        )
        for group, record in (
            ("providers", dict(id="remote", protocol="json-http")),
            ("services", service),
            ("models", dict(model, id="web", service="http")),
        ):
            control(self.store, f"/eng_sk_{group} add", record)
            control(self.store, f"/eng_sk_{group} enable " + record["id"])
        self.assertEqual(providers.response_limit({"task": "cad"}), 8 * 1024 * 1024)
        self.assertEqual(providers.response_limit({"task": "vision"}), 64 * 1024 * 1024)
        with (
            patch.object(providers, "response_limit", return_value=20),
            patch("http.client.HTTPSConnection") as conn,
        ):
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"result":"private oversized body"}'
            for key in ("web", "one"):
                result = dispatch.dispatch(
                    self.store,
                    dict(self.request(key), deployment=key),
                    notify=lambda _: None,
                )
                self.assertEqual(result["status"], "UNKNOWN")
                self.assertNotIn("result", result)
            response.read.assert_called_once_with(21)
            self.assertNotIn(
                "private oversized body", (self.store.base / "state.json").read_text()
            )

    def test_pinned_multimodal_request(self):
        model, _ = self.provider()
        net = dict(
            id="net",
            endpoint="https://example.invalid/chat",
            trust="test",
            location="external",
            available=True,
            provider="B",
        )
        for group, record in (
            ("providers", dict(id="B", protocol="chat-completions")),
            ("services", net),
            (
                "models",
                dict(
                    model,
                    id="img",
                    service="net",
                    tasks=["vision"],
                    modalities=["image"],
                ),
            ),
        ):
            control(self.store, f"/eng_sk_{group} add", record)
            control(self.store, f"/eng_sk_{group} enable " + record["id"])
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:fixture"}}
                ],
            }
        ]
        prompt = dict(
            self.request("fixture"),
            deployment="img",
            expected_endpoint=net["endpoint"],
            expected_model=model["name"],
            task="vision",
            modality="image",
            input={"messages": messages, "max_tokens": 9999},
        )
        with patch("http.client.HTTPSConnection") as conn:
            for field in ("expected_model", "expected_endpoint"):
                with self.assertRaises(ValueError):
                    dispatch.dispatch(self.store, dict(prompt, **{field: "wrong"}))
            conn.assert_not_called()
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"[]"}}]}'
            result = dispatch.dispatch(self.store, prompt, notify=lambda _: None)
            self.assertEqual(result["actual_model"], "UNKNOWN")
            self.assertEqual(result["result"]["choices"][0]["message"]["content"], "[]")
            body = json.loads(conn.return_value.request.call_args.args[2])
            self.assertEqual(body["messages"], messages)
            self.assertEqual(body["max_tokens"], model["max_output_tokens"])

    def contract(self, multiplier):
        script = self.project / "measure.py"
        script.write_text(
            "import json,sys\nrecord=json.load(open(sys.argv[1]))\n"
            f"print(json.dumps(dict(result=record['length']*{multiplier})))\n"
        )
        return dict(
            operation="measure",
            role="mechanical-engineer",
            owner="operator",
            entry="measure.py",
            checks=["result"],
            term="length",
            source="fixture A",
            conditions={"unit": "mm"},
            cases=[dict(input={"length": 2}, expected={"result": 2 * multiplier})],
        )

    def test_stage_checks_component_dependencies_before_running_cases(self):
        measure = self.contract(1)
        fit = dict(measure, operation="cad-fit")
        with patch.object(registry, "invoke", wraps=registry.invoke) as invoke:
            for key, contract in (
                ("engineering-router", measure),
                ("knowledge-search", measure),
                ("feature-tolerances", fit),
            ):
                with self.subTest(key=key):
                    control(self.store, f"/eng_sk_skills disable {key}")
                    with self.assertRaisesRegex(ValueError, f"disabled: {key}"):
                        registry.stage(self.store, contract)
                    invoke.assert_not_called()
                    self.assertFalse(self.store.snapshot()["stages"])
                    control(self.store, f"/eng_sk_skills enable {key}")
            self.assertEqual(len(registry.stage(self.store, measure)["cases"]), 1)
            invoke.assert_called_once()

    def test_identical_declared_calculation_reuses_result_before_worker_invocation(self):
        contract = self.contract(2)
        contract["calculation"] = dict(
            access="read-only", deterministic=True, inputs=["length"],
            assumptions={"unit": "mm"}, formula="result = length * 2",
            result_reference="result",
        )
        revision = registry.stage(self.store, contract)["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        with patch.object(registry, "invoke", wraps=registry.invoke) as invoke:
            first = operations.prepare(self.store, "measure", dict(
                request_id="calc-occurrence-1", input={"length": 3, "object": "beam",
                    "purpose": "bending", "input_revision": "R1"},
                conditions={"unit": "mm"}))
            result1 = operations.run(self.store, first["request_id"])
            self.assertEqual(result1["calculation_record"]["invocation_count"], 1)
            second = operations.prepare(self.store, "measure", dict(
                request_id="calc-occurrence-2", input={"length": 3, "object": "beam",
                    "purpose": "bending", "input_revision": "R1"},
                conditions={"unit": "mm"}))
            result2 = operations.run(self.store, second["request_id"])
            self.assertEqual(result2["calculation_record"]["invocation_count"], 0)
            self.assertEqual(result2["calculation_record"]["formula"], "result = length * 2")
            self.assertEqual(result2["calculation_record"]["reused_from"]["request_id"],
                             first["request_id"])
            self.assertEqual(invoke.call_count, 1)
            changed_input = operations.prepare(self.store, "measure", dict(
                request_id="calc-changed-input", input={"length": 4, "object": "beam",
                    "purpose": "bending", "input_revision": "R1"},
                conditions={"unit": "mm"}))
            result3 = operations.run(self.store, changed_input["request_id"])
            self.assertEqual(result3["calculation_record"]["invocation_count"], 1)
            self.assertEqual(invoke.call_count, 2)

            revised = self.contract(3)
            revised["calculation"] = dict(
                access="read-only", deterministic=True, inputs=["length"],
                assumptions={"unit": "mm"}, formula="result = length * 3",
                result_reference="result",
            )
            new_revision = registry.stage(self.store, revised)["revision"]
            registry.activate(self.store, "measure", new_revision, revision, "reviewer")
            changed_function = operations.prepare(self.store, "measure", dict(
                request_id="calc-changed-function", input={"length": 3, "object": "beam",
                    "purpose": "bending", "input_revision": "R1"},
                conditions={"unit": "mm"}))
            result4 = operations.run(self.store, changed_function["request_id"])
            self.assertEqual(result4["calculation_record"]["invocation_count"], 1)
            self.assertEqual(invoke.call_count, 4)

    def test_calculation_receipts_keep_the_values_that_the_procedure_supplies(self):
        contract = self.contract(2)
        supplied = dict(result=6, original_quantity=dict(value=3, unit="mm"),
                        intermediate_values=dict(half=3.0), uncertainty=dict(value=0.1, unit="mm"),
                        limits=dict(upper=7, unit="mm"))
        (self.project / "measure.py").write_text(f"import json\nprint(json.dumps({supplied!r}))\n")
        contract["cases"] = [dict(input={"length": 3}, expected={"result": 6})]
        contract["calculation"] = dict(
            access="read-only", deterministic=True, inputs=["length"],
            assumptions={"unit": "mm"}, formula="result = length * 2", result_reference="result",
        )
        revision = registry.stage(self.store, contract)["revision"]
        registry.activate(self.store, "measure", revision, None, "reviewer")
        for ident in ("first", "second"):
            operations.prepare(self.store, "measure", dict(
                request_id=ident, input={"length": 3, "object": "beam", "purpose": "bending",
                                         "input_revision": "R1"}, conditions={"unit": "mm"}))
            operations.run(self.store, ident)
        for ident, invocations in (("first", 1), ("second", 0)):
            receipt = operations.job_action(self.store, "status", ident)
            self.assertEqual(receipt["result"], supplied)
            self.assertEqual(receipt["request"]["input"]["length"], 3)
            self.assertEqual(receipt["calculation_record"]["invocation_count"], invocations)

    @patch.object(operations, "evidence", return_value={"search": {"matches": []}})
    def test_revisions_and_recovery(self, lookup):
        first = registry.stage(self.store, self.contract(1))["revision"]
        registry.activate(self.store, "measure", first, None, "other")
        other = Store(self.project)
        request = dict(input={"length": 3}, request_id="old", conditions={"unit": "mm"})
        job = operations.prepare(other, "measure", request)
        self.assertEqual(job["status"], "PENDING")
        second = registry.stage(self.store, self.contract(2))["revision"]
        registry.activate(self.store, "measure", second, first, "other")
        with self.assertRaises(ValueError):
            registry.activate(self.store, "measure", first, None, "other")
        control(other, "/eng_sk_llm off")
        with self.assertRaisesRegex(ValueError, "active method revision changed"):
            operations.run(other, "old")
        for i, client in enumerate((self.store, other)):
            key = str(i)
            operations.prepare(client, "measure", dict(request, request_id=key))
            self.assertEqual(operations.run(client, key)["result"]["result"], 6)
        with self.assertRaisesRegex(ValueError, "activation predecessor"):
            registry.activate(
                self.store,
                "measure",
                None,
                second,
                "other",
                rollback=True,
                to_inactive=True,
            )
        registry.activate(self.store, "measure", first, second, "other", rollback=True)
        mismatch = operations.prepare(
            other, "measure", dict(request, request_id="bad", conditions={"unit": "cm"})
        )
        self.assertEqual(mismatch["status"], "BLOCKED")
        self.assertEqual(
            operations.prepare(other, "missing", request | {"request_id": "none"})[
                "status"
            ],
            "BLOCKED",
        )
        self.assertTrue(lookup.called)
        self.assertEqual(self.cli("inspect")["active"]["measure"], first)
        with self.assertRaises(ValueError):
            operations.prepare(
                other, "measure", dict(request, request_id="forged", result="ok")
            )
        operations.prepare(
            other,
            "measure",
            dict(request, request_id="test", output_path="result.json"),
        )
        self.assertEqual(operations.run(other, "test")["status"], "VERIFIED")
        self.assertEqual(
            json.loads((self.project / "result.json").read_text()), {"result": 3}
        )
        published = self.store.snapshot()["jobs"]["test"]["publication"]["reference"]
        self.assertEqual(published["retention"], "unknown")
        self.assertEqual(published["size_bytes"], len(b'{"result":3}'))
        self.assertEqual(published["revision"], self.store.snapshot()["jobs"]["test"]["revision"])
        metadata_job = self.store.snapshot()["jobs"]["test"]
        for path, retention in (("_local/reference.json", "durable"),
                                ("tmp/reference.json", "temporary")):
            reference = operations.publication_reference(
                metadata_job, {"output_path": path, "input": {"purpose": "inspection"}},
                17, {"dependency_pins": [{"id": "fixture", "revision": "R1"}]})
            self.assertEqual(reference["retention"], retention)
            self.assertEqual(reference["purpose"], "inspection")
            self.assertEqual(reference["dependencies"], [{"id": "fixture", "revision": "R1"}])
        operations.prepare(other, "measure", dict(request, request_id="stale"))
        control(self.store, "/eng_sk_harness off")
        with self.assertRaises(ValueError):
            operations.run(other, "stale")

    def test_pinned_applicability(self):
        pin = dict(id="demo", rev=1, kb="engineering", snapshot="one")
        contract = dict(term="fixture", source="fixture", resource=pin)
        candidate = dict(
            id="demo", rev=1, kind="protocol", scope="review", goal="observe"
        )
        selected = [dict(candidate, outcome="PASS")]
        evaluations = []

        def query(_, op, args):
            if op == "list_kbs":
                return [{"kb": "engineering"}]
            if op == "search_kbs":
                return {}
            if op in ("discover", "select"):
                self.assertNotIn("term", args)
                self.assertEqual(args["goal"], candidate["goal"])
                return {"result": selected if args["scope"] == "review" else []}
            if op == "get":
                return {"result": candidate}
            self.assertEqual(op, "evaluate")
            evaluations.append(args)
            return {
                "result": dict(
                    candidate,
                    outcome="PASS" if args["scope"] == "review" else "NOT_APPLICABLE",
                )
            }

        with patch("mcp_catalog.coordinator") as coordinator:
            coordinator.return_value.__enter__.return_value = (query, None)
            self.assertTrue(operations.evidence(contract, {}, store=self.store)["applicable"])
            self.assertFalse(
                operations.evidence(contract, {"scope": "unrelated"}, store=self.store)["applicable"]
            )
            selected[0].update(outcome="UNKNOWN", missing_facts=["width"])
            unknown = operations.evidence(contract, {}, store=self.store)
            self.assertFalse(unknown["applicable"])
            self.assertEqual(unknown["evaluation"]["missing_facts"], ["width"])
            selected[0]["rev"] = 2
            self.assertFalse(operations.evidence(contract, {}, store=self.store)["applicable"])
            self.assertEqual(len(evaluations), 1)

    def test_required_search_recheck_and_gap(self):
        contract = dict(self.contract(1), require_search=True)
        rev = registry.stage(self.store, contract)["revision"]
        registry.activate(self.store, "measure", rev, None, "reviewer")

        def record(outcome="complete", rev="A"):
            return dict(
                lookup=dict(sources=["local"]),
                search=dict(
                    outcome=outcome,
                    sources=[dict(kb="local", revision=rev, outcome=outcome)],
                    matches=[dict(id="m")],
                ),
            )

        def prepare(key):
            return operations.prepare(
                self.store,
                "measure",
                dict(
                    input={"length": 2},
                    request_id=key,
                    output_path=key + ".json",
                    conditions={"unit": "mm"},
                ),
            )

        for key, sequence in [
            ("gap", [record(), record("incomplete")]),
            ("stale", [record(), record(rev="B")]),
            ("publish", [record(), record(), record("incomplete")]),
        ]:
            with patch.object(operations, "evidence", side_effect=sequence):
                self.assertEqual(prepare(key)["status"], "PENDING")
                expected = "QUARANTINED" if key == "publish" else "FAILED"
                self.assertEqual(operations.run(self.store, key)["status"], expected)
                self.assertFalse((self.project / (key + ".json")).exists())
        with patch.object(operations, "evidence", return_value=record()):
            for key in ["attempt1", "attempt2"]:
                gap = operations.prepare(
                    self.store,
                    "mechanical-projection",
                    dict(
                        input={"length": 2}, request_id=key, conditions={"unit": "mm"}
                    ),
                )
            self.assertEqual(gap["repetitions"], 2)
            self.assertIn("contract", gap["next"])
            self.assertEqual(gap["contract_gaps"]["input_fields"], ["length"])
            self.assertEqual(prepare("ok")["status"], "PENDING")
            self.assertEqual(operations.run(self.store, "ok")["status"], "VERIFIED")

    def test_reject_writes_and_network(self):
        for operation in ("open('touch','w')", "import socket; socket.socket()"):
            spec = self.contract(1)
            (self.project / "measure.py").write_text(operation + "\n")
            with self.assertRaisesRegex(ValueError, "procedure failed"):
                registry.stage(self.store, spec)

    def test_installed_operator(self):
        from test_mcp_catalog import wave_environment

        wave = load_wave(required=("native_artifacts",))
        if wave:
            plugin = wave["native_artifacts"]["codex"]["path"]
            project = wave["project"]
            env = wave_environment(wave, self.base)
            interpreter = wave["interpreter"]
        else:
            plugin = self.base / "marketplace"
            self.cli(
                "codex", str(plugin), "--prompt-hook", "--actions",
                prefix=[ROOT / "installers/native/build.py"],
            )
            project, env, interpreter = self.project, None, sys.executable
        hooks = json.loads(
            (plugin / "plugins/engineering-skills/hooks/hooks.json").read_text()
        )
        command = hooks["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"]
        launcher = [project / ".engineering-skills/run.py", "scripts/eng_sk.py"]

        def installed(*args):
            output = subprocess.run([interpreter, "-B", *launcher, *args], cwd=project, env=env,
                                    check=True, text=True, capture_output=True)
            return json.loads(output.stdout)

        run = subprocess.run
        if wave:
            prior = installed("control", "/eng_sk_vpn status")["policy"]["vpn"]
            self.addCleanup(lambda: self.assertEqual(
                installed("control", "/eng_sk_vpn status")["policy"]["vpn"], prior))
            apply = self.enterContext(temporary_launcher_policy(env, self.base))
            run = functools.partial(apply, subprocess.run)
        event = dict(hook_event_name="UserPromptSubmit", prompt="/eng_sk_vpn on")
        reply = run(["/bin/sh", "-c", command], cwd=project, env=env, input=json.dumps(event),
                    text=True, capture_output=True, check=True)
        hook = json.loads(reply.stdout)
        self.assertEqual(hook["decision"], "block")
        shown = json.loads(hook["reason"])
        self.assertEqual((shown["outcome"], shown["effective"]), ("RECORDED", True))
        if wave:
            self.assertTrue(installed("control", "/eng_sk_vpn status")["policy"]["vpn"])
        else:
            self.assertTrue(control(self.store, "/eng_sk_vpn status")["policy"]["vpn"])
            runtime = ROOT / "installers/multiclient/adapter/bind_runtime.py"
            self.cli("--project", str(project), "--runtime", str(ROOT), prefix=[runtime])

        status = installed("control", "/eng_sk_llm status")
        self.assertFalse(status["policy"]["llm"])
        self.assertEqual(
            installed("route", "architect")["route"]["mode"], "wait"
        )


class ModelCalls(unittest.TestCase):
    """Calls to a local test server and to local programs. No call leaves the computer."""

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        (self.base / "project").mkdir()
        change = patch.dict(os.environ, XDG_STATE_HOME=str(self.base / "state"))
        change.start()
        self.addCleanup(change.stop)
        self.store = Store(self.base / "project")
        self.answer = dict(status=200, before=0, piece=None, pause=0, length=True, value=self.reply("stop"))
        self.calls = []
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                test.calls.append(dict(self.headers))
                answer = test.answer
                body = json.dumps(answer["value"]).encode()
                time.sleep(answer["before"])
                try:
                    self.send_response(answer["status"])
                    if answer["length"]:
                        self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    size = answer["piece"] or len(body)
                    for start in range(0, len(body), size):
                        self.wfile.write(body[start:start + size])
                        self.wfile.flush()
                        time.sleep(answer["pause"])
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.endpoint = f"http://127.0.0.1:{server.server_port}/chat"

    def reply(self, *reason):
        choice = dict(message=dict(content="Case 1: PASS. Case 2: FA"), **(dict(finish_reason=reason[0]) if reason else {}))
        return dict(id="r1", model="m", choices=[choice], usage=dict(prompt_tokens=5, completion_tokens=16))

    def model(self, **fields):
        return dict(dict(id="d", service="s", name="m", revision="1", tasks=["review"], data_classes=["public"],
                         modalities=["text"], max_input_bytes=1000, max_output_tokens=16, qualification="q", billing="u"), **fields)

    def service(self, **fields):
        return dict(dict(id="s", provider="p", endpoint=self.endpoint, location="local", forwarding=False,
                         trust="owner", available=True, timeout=30), **fields)

    def register(self, protocol="chat-completions", program=None, **fields):
        if program is not None:
            path = self.base / "program"
            path.write_text(program)
            path.chmod(0o700)
            fields.update(endpoint=str(path), executable_sha256=digest(path.read_bytes()))
        for group, record in (("providers", dict(id="p", protocol=protocol)), ("services", self.service(**fields)),
                              ("models", self.model())):
            control(self.store, f"/eng_sk_{group} add", record)
            control(self.store, f"/eng_sk_{group} enable {record['id']}")
        control(self.store, "/eng_sk_llm on")

    def request(self, key):
        return dict(request_id=key, deployment="d", input="text", task="review", data_class="public",
                    purpose="p", output="o")

    def call(self, key="a", notify=lambda _: None):
        return dispatch.dispatch(self.store, self.request(key), notify=notify)

    def goal(self, key, ident, *, stale=False):
        job = dispatch.requested_job(self.store.snapshot(), self.request(key))
        ref = dict(request_id=key, operation=job["operation"], path="request.json", input_digest=job["input_digest"],
                   request_digest=digest("earlier request" if stale else job["request"]))
        return operations.record_goal(self.store, dict(goal_id=ident, project=self.store.key, route_revision="R1",
                                      artifact_revision="A1", completion_criterion="reviewed scope",
                                      owner_instruction_ref="owner instruction", targets=[], completion_checks=[],
                                      permitted_operations=["review"], request_refs=[ref], exceptions=[], preference="to_goal"))

    def stop_goal(self, ident):
        operations.record_conflict_decision(self.store, dict(event_id="stop-" + ident, action="goal_stop", goal_id=ident))

    def stop_after(self, seconds):
        timer = threading.Timer(seconds, control, (self.store, "/eng_sk_llm stop"))
        timer.start()
        self.addCleanup(timer.join)

    def enabled(self):
        return self.store.snapshot()["models"]["d"]["enabled"]

    def test_a_level_of_the_owner_holds_a_model_request(self):
        self.register()
        for level, reason in (("stop", "the owner stopped this item"), ("ask", "the owner reserved this item for a decision"),
                              ("draft", "the level draft starts no effect outside the launcher")):
            with self.subTest(level=level):
                for preference in (level, "to_goal"):
                    operations.record_conflict_decision(self.store, dict(
                        event_id=f"{level}-{preference}", action="preference", preference=preference, scope=dict(request_id=level)))
                    self.calls.clear()
                    reply = self.call(level)
                    state = self.store.snapshot()
                    if preference == level:
                        self.assertEqual((reply["status"], reply["level"], reply["gap"]), ("BLOCKED", level, "the request waits: " + reason))
                        self.assertEqual((self.calls, [row for row in state["attempts"].values() if row["request_id"] == level]), ([], []))
                        record, = [row for row in state["decision_records"].values() if row["request_id"] == level]
                        self.assertEqual((record["level"], record["reason"]), (level, reason))
                self.assertEqual((reply["status"], len(self.calls)), ("RESULT", 1))

    def test_a_level_that_changes_after_the_disclosure_sends_nothing(self):
        self.register()
        reply = self.call("late", notify=lambda row: operations.record_conflict_decision(self.store, dict(
            event_id="late", action="preference", preference="stop", scope=dict(request_id="late"))))
        self.assertEqual((reply["status"], reply["level"], self.calls), ("BLOCKED", "stop", []))
        self.assertEqual([row["status"] for row in self.store.snapshot()["attempts"].values()], ["HELD"])

    def test_model_claim_with_stale_only_reference_has_no_send(self):
        self.register()
        self.goal("model", "stale", stale=True)
        with patch.object(providers, "invoke") as invoke:
            self.assertEqual(self.call("model")["status"], "BLOCKED")
        invoke.assert_not_called()
        self.assertEqual(self.store.snapshot()["attempts"], {})
        self.assertEqual(self.calls, [])

    def test_new_model_consumer_does_not_inherit_presend_claim(self):
        self.register()
        self.goal("model", "original")

        def disclose(_):
            self.stop_goal("original")
            self.goal("model", "new")

        with patch.object(providers, "invoke") as invoke:
            result = self.call("model", notify=disclose)
            self.assertEqual(result["status"], "BLOCKED")
            self.assertIn("from its claim", result["gap"])
            invoke.assert_not_called()
        pending, = self.store.snapshot()["attempts"].values()
        self.assertEqual((pending["status"], pending["send_handoffs"], pending["reservation"]), ("HELD", 0, 0))
        self.assertEqual(pending["claim_goal_revisions"], {"original": 1})

    def test_provider_return_keeps_original_goal_and_charge_on_late_result(self):
        self.register()
        self.goal("model", "original")
        self.goal("model", "stale", stale=True)

        def answer(_, __, cancelled):
            self.stop_goal("original")
            self.goal("model", "new")
            self.assertTrue(cancelled())
            return dict(result="late", actual_model="m", charge=3, billing="u", provider_request_id="test-receipt")

        with patch.object(providers, "invoke", side_effect=answer) as invoke:
            result = self.call("model")
            self.assertEqual(self.call("model"), result)
            invoke.assert_called_once()
        self.assertEqual((result["status"], result["charge"], result["confirmed_calls"]), ("QUARANTINED", 3, 1))
        self.assertNotIn("result", result)
        prior, = self.store.snapshot()["quarantine"]
        self.assertEqual((prior["result"], prior["goal_revisions"]), ("late", {"original": 1}))
        self.assertEqual(self.calls, [])

    def test_provider_return_reaches_a_sibling_eligible_at_claim(self):
        self.register()
        self.goal("model", "first")
        self.goal("model", "second")
        self.goal("model", "stale", stale=True)

        def answer(_, __, cancelled):
            self.stop_goal("first")
            self.assertFalse(cancelled())
            return dict(result="available", actual_model="m")

        with patch.object(providers, "invoke", side_effect=answer) as invoke:
            result = self.call("model")
            invoke.assert_called_once()
        self.assertEqual((result["status"], result["result"]), ("RESULT", "available"))
        self.assertEqual(result["claim_goal_revisions"], {"first": 1, "second": 1})
        self.assertEqual(self.store.snapshot()["quarantine"], [])
        self.assertEqual(self.calls, [])

    def test_attempt_states_the_end_of_the_answer(self):
        self.register()
        for number, (value, reason, complete, notice) in enumerate((
            (self.reply("stop"), "stop", True, None),
            (self.reply("length"), "length", False, "max_output_tokens of the deployment d is 16"),
            (self.reply("content_filter"), "content_filter", False, "A content filter of the provider ended the answer"),
            (self.reply("tool_calls"), "tool_calls", None, "does not say that the answer is complete"),
            (self.reply("end_turn"), "end_turn", None, "does not say that the answer is complete"),
            (self.reply(None), None, None, "gives no reason for the end of the answer"),
            (self.reply(), None, None, "gives no reason for the end of the answer"),
        )):
            with self.subTest(reason=reason):
                self.answer["value"] = value
                row = self.call(str(number))
                self.assertEqual((row["status"], row["result"]), ("RESULT", "Case 1: PASS. Case 2: FA"))
                self.assertEqual((row["finish_reason"], row["complete"]), (reason, complete))
                self.assertIn(notice or "", row.get("notice", ""))
                self.assertEqual("notice" in row, notice is not None)
        cohort, = dispatch.usage(self.store.snapshot())["cohorts"]
        self.assertEqual((cohort["attempts"], cohort["incomplete_answers"]), (7, 2))

    def test_json_adapter_reports_the_end_only_when_the_reply_states_it(self):
        self.register("json-http")
        self.answer["value"] = dict(result="part")
        self.assertFalse({"finish_reason", "complete", "notice"} & self.call("a").keys())
        self.answer["value"] = dict(result="part", finish_reason="length")
        row = self.call("b")
        self.assertEqual((row["result"], row["complete"]), ("part", False))

    def test_failed_call_names_the_disabled_deployment(self):
        self.register()
        self.answer["status"] = 503
        row = self.call()
        self.assertEqual((row["status"], row["error"], row["reason"], row["deployment_disabled"]),
                         ("UNKNOWN", "ValueError", "provider status 503", True))
        self.assertIn("eng_sk /eng_sk_models enable d", row["notice"])
        self.assertFalse(self.enabled())
        self.assertEqual(dispatch.usage(self.store.snapshot())["attempts"][0]["notice"], row["notice"])
        self.answer["status"] = 200
        with self.assertRaisesRegex(ValueError, "models disabled"):
            self.call("b")
        control(self.store, "/eng_sk_models enable d")
        self.assertEqual(self.call("b")["status"], "RESULT")

    def test_time_limit_covers_the_complete_reply(self):
        self.register(timeout=1)
        for number, fields in enumerate((dict(piece=1, pause=0.25), dict(piece=1, pause=0.25, length=False),
                                         dict(before=4))):
            with self.subTest(fields=fields):
                self.answer.update(dict(before=0, piece=None, pause=0, length=True), **fields)
                start = time.monotonic()
                row = self.call(str(number))
                self.assertLess(time.monotonic() - start, 3)
                self.assertEqual((row["status"], row["error"], row["deployment_disabled"]), ("UNKNOWN", "TimeoutError", True))
                self.assertNotIn("cancelled", row)
                control(self.store, "/eng_sk_models enable d")

    def test_stop_order_ends_the_call_and_keeps_the_deployment(self):
        self.register()
        for number, fields in enumerate((dict(before=8), dict(piece=1, pause=0.25), dict(piece=1, pause=0.25, length=False))):
            with self.subTest(fields=fields):
                self.answer.update(dict(before=0, piece=None, pause=0, length=True), **fields)
                self.stop_after(0.5)
                start = time.monotonic()
                row = self.call(str(number))
                self.assertLess(time.monotonic() - start, 4)
                self.assertEqual((row["status"], row["cancelled"], self.enabled()), ("UNKNOWN", True, True))
                self.assertNotIn("deployment_disabled", row)
                self.assertIn("The deployment d stays enabled", row["notice"])

    def test_stop_order_before_the_request_sends_nothing(self):
        self.register()
        route = providers.eligibility(self.store.snapshot(), policy.resolve(self.store, self.store.snapshot()), "d")
        payload = dict(task="review", input="text", attempt_id="a", model="m", revision="1", max_output_tokens=16)
        with self.assertRaises(TimeoutError):
            providers.invoke(route, payload, lambda: True)
        self.assertEqual(self.calls, [])
        self.assertEqual(providers.invoke(route, payload, lambda: False)["result"], "Case 1: PASS. Case 2: FA")
        with self.assertRaisesRegex(ValueError, "unreadable order"):
            self.answer["before"] = 2
            orders = iter([False])
            providers.invoke(route, payload, lambda: next(orders, None) is None and self.fail_order())

    def fail_order(self):
        raise ValueError("unreadable order")

    def test_child_processes_of_a_command_end_with_the_call(self):
        mark = self.base / "mark"
        child = f"(/bin/sleep 2; echo late > {mark}) &\n"
        self.register("json-command", "#!/bin/sh\n" + child + "/bin/sleep 30\n", timeout=1)
        for order in (False, True):
            with self.subTest(stop_order=order):
                if order:
                    control(self.store, "/eng_sk_services update s", dict(timeout=20))
                    control(self.store, "/eng_sk_services enable s")
                    control(self.store, "/eng_sk_models enable d")
                    self.stop_after(0.5)
                self.assertEqual(self.call(str(order))["status"], "UNKNOWN")
                time.sleep(2.5)
                self.assertFalse(mark.exists())

    def test_command_that_ends_normally_keeps_its_result(self):
        self.register("json-command", "#!/bin/sh\necho '{\"result\": \"done\"}'\n")
        row = self.call()
        self.assertEqual((row["status"], row["result"]), ("RESULT", "done"))
        self.assertFalse({"finish_reason", "complete", "notice", "reason"} & row.keys())

    def test_other_command_protocol_keeps_its_record(self):
        self.register("codex", "#!/bin/sh\n", location="host")
        with patch.object(providers, "invoke", return_value=dict(result="done")):
            row = self.call("a")
        self.assertEqual(row["status"], "RESULT")
        new = {"finish_reason", "complete", "notice", "reason", "cancelled", "deployment_disabled"}
        self.assertFalse(new & row.keys())

        def stopped(*_):
            control(self.store, "/eng_sk_llm stop")
            raise TimeoutError("provider cancellation or timeout")

        for key, effect in (("b", ValueError("provider command failed")), ("c", stopped)):
            with self.subTest(key=key), patch.object(providers, "invoke", side_effect=effect):
                row = self.call(key)
                self.assertEqual((row["status"], row["calls"], self.enabled()), ("UNKNOWN", None, False))
                self.assertFalse(new & row.keys())
                control(self.store, "/eng_sk_models enable d")

    def test_credential_field_names_its_missing_effect(self):
        self.register(credential_ref="keychain:lab")
        self.assertNotIn("credential_ref", control(self.store, "/eng_sk_services add")["form"])
        for row in (control(self.store, "/eng_sk_services list")["s"], control(self.store, "/eng_sk_routing")["d"]):
            self.assertIn("credential_ref has no effect", row["notice"])
        self.assertNotIn("notice", self.store.snapshot()["services"]["s"])
        self.assertEqual(control(self.store, "/eng_sk_routing")["d"]["exclusions"], [])
        self.call()
        self.assertNotIn("lab", json.dumps(self.calls))
        control(self.store, "/eng_sk_services update s", dict(credential_ref=None))
        self.assertNotIn("notice", control(self.store, "/eng_sk_services list")["s"])
        self.assertNotIn("notice", control(self.store, "/eng_sk_routing")["d"])

    def test_form_names_each_required_field(self):
        records = dict(providers=dict(id="p", protocol="json-http"), services=self.service(), models=self.model())
        for group, record in records.items():
            form = control(self.store, f"/eng_sk_{group} add")
            self.assertEqual(list(form["types"]), form["required"])
            for field in form["required"]:
                with self.subTest(group=group, field=field):
                    with self.assertRaisesRegex(ValueError, f"absent required fields: {field}$"):
                        control(self.store, f"/eng_sk_{group} add", {k: v for k, v in record.items() if k != field})
                    with self.assertRaises(ValueError):
                        control(self.store, f"/eng_sk_{group} add", dict(record, **{field: ""}))
            if group == "models":
                self.assertEqual(len(form["required"]), 11)
                with self.assertRaises(ValueError) as caught:
                    control(self.store, "/eng_sk_models add", {})
                shown = operations.safe_failure(caught.exception)["reason"]
                self.assertTrue(all(field in shown for field in form["required"]), shown)
            control(self.store, f"/eng_sk_{group} add", record)
        control(self.store, "/eng_sk_providers add", dict(id="program", protocol="json-command"))
        self.assertIn("executable_sha256", control(self.store, "/eng_sk_services add")["conditional"])
        with self.assertRaisesRegex(ValueError, "absent required fields: executable_sha256"):
            control(self.store, "/eng_sk_services add", self.service(id="x", provider="program"))
        with self.assertRaisesRegex(ValueError, "unknown provider"):
            control(self.store, "/eng_sk_services add", self.service(id="x", provider="none"))

    def test_registration_changes_and_goes_away(self):
        self.register()
        changed = control(self.store, "/eng_sk_models update d", dict(max_output_tokens=32, priority=2))["d"]
        self.assertEqual((changed["max_output_tokens"], changed["priority"], changed["enabled"], changed["name"]),
                         (32, 2, False, "m"))
        self.assertNotIn("priority", control(self.store, "/eng_sk_models update d", dict(priority=None))["d"])
        before = self.store.snapshot()["models"]
        for record, reason in ((dict(name=None), "absent required fields: name|supply|text|expected"), (dict(id="e"), "does not change"),
                               (dict(enabled=True), "starts disabled"), (dict(tasks=[]), "supply tasks"),
                               (dict(other=1), "unknown catalogue field"), (dict(service="none"), "unknown service")):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, reason):
                control(self.store, "/eng_sk_models update d", record)
        self.assertEqual(self.store.snapshot()["models"], before)
        self.assertEqual(control(self.store, "/eng_sk_models update d"), control(self.store, "/eng_sk_models add"))
        for action in ("update none", "remove none", "enable none", "disable none"):
            with self.subTest(action=action), self.assertRaises(ValueError):
                control(self.store, "/eng_sk_services " + action, dict(trust="x") if action.startswith("update") else None)
        self.assertEqual(control(self.store, "/eng_sk_services remove s"), dict(removed="s", dependents=["d"]))
        self.assertEqual(control(self.store, "/eng_sk_routing")["d"]["exclusions"], ["service missing"])
        with self.assertRaisesRegex(ValueError, "service missing"):
            self.call()
        control(self.store, "/eng_sk_services add", self.service())
        self.assertEqual(control(self.store, "/eng_sk_providers remove p"), dict(removed="p", dependents=["s"]))
        self.assertEqual(control(self.store, "/eng_sk_routing")["d"]["exclusions"], ["provider missing"])
        self.assertEqual(control(self.store, "/eng_sk_refresh")["changed"], ["d"])
        self.assertEqual(control(self.store, "/eng_sk_models remove d"), dict(removed="d", dependents=[]))
        self.assertEqual(control(self.store, "/eng_sk_models list"), {})

    def test_deployment_that_goes_away_during_its_call_keeps_the_attempt(self):
        self.register()

        def gone(*_):
            control(self.store, "/eng_sk_models remove d")
            raise ValueError("provider status 500")

        with patch.object(providers, "invoke", side_effect=gone):
            row = self.call()
        self.assertEqual((row["status"], row["reason"]), ("UNKNOWN", "provider status 500"))
        self.assertNotIn("deployment_disabled", row)


if __name__ == "__main__":
    unittest.main()

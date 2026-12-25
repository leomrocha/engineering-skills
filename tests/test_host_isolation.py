"""End a procedure with its launcher, stop it after a cancellation and name each denial of the sandbox.

Each command runs in a fresh process in a disposable project with invented data. A test stops only processes that it started.
"""
import base64
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from harness import operations, registry  # noqa: E402

PROGRAM = {"linux": "/usr/bin/setpriv", "darwin": "/usr/bin/sandbox-exec"}.get(sys.platform)
PRESENT = unittest.skipUnless(PROGRAM and os.access(PROGRAM, os.X_OK), f"no procedure sandbox on {sys.platform}: {PROGRAM} is absent")
# The input `act` selects the effect. The case of the stage uses the act `none`.
PROCEDURE = '''import json, os, socket, subprocess, sys, tempfile, time
data = json.load(open(sys.argv[1]))
act, target = data["act"], data.get("target", "")
if act == "write": open(target, "w").write("x")
if act == "read": open(target).read()
if act == "scratch": tempfile.TemporaryFile()
if act == "network": socket.create_connection(("127.0.0.1", int(target)), 2)
if act == "program": subprocess.run(["/bin/echo", "x"])
if act == "copy": os.fork()
if act == "signal": os.kill(int(target), 9)
if act == "own": raise PermissionError("the load case needs the approval of the reviewer")
if act == "refuse": raise ValueError("a negative load has no result")
if act == "text": raise ValueError(target)
if act == "name": socket.create_connection(("invented.invalid", 80), 2)
if act == "database":
    import sqlite3
    sqlite3.connect(target).execute("create table a(b)")
if act == "caught":
    try: open(target, "w").write("x")
    except OSError: pass
if act == "sleep": time.sleep(data["seconds"])
if act == "print":
    sys.stdout.write(" " * data["bytes"])
if act == "talk":
    for _ in range(data["mb"]): sys.stderr.write("m" * 1048576)
    sys.stderr.write("last words")
print('{"value": 1}', end="")
'''
RESULT_SIZE = len('{"value": 1}')


def spec(name, act="none", **fields):
    return dict(dict(operation=name, role="software-engineer", entry="act.py", dependencies=[], term=name, source="Invented note",
                     owner="author", conditions={}, checks=["value"], cases=[dict(input=dict(act=act), expected=dict(value=1))]),
                **fields)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def until(check, limit=30):
    end = time.monotonic() + limit
    while not (found := check()) and time.monotonic() < end:
        time.sleep(0.05)
    return found


class Runs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.project, self.scratch = self.base / "project", self.base / "scratch"
        self.project.mkdir()
        self.scratch.mkdir()
        self.outside = self.base / "outside.txt"
        self.outside.write_text("invented")
        (self.project / "act.py").write_text(PROCEDURE)
        self.env = dict(HOME=str(self.base), PATH="/usr/bin:/bin", TMPDIR=str(self.scratch), XDG_STATE_HOME=str(self.base / "state"),
                        XDG_CONFIG_HOME=str(self.base / "config"), XDG_CACHE_HOME=str(self.base / "cache"))

    def start(self, *args, data=None, prefix=()):
        process = subprocess.Popen([*prefix, sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), *args], cwd=self.project,
                                   env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        process.stdin.write(json.dumps(data))
        process.stdin.close()
        process.stdin = None
        return process

    def call(self, *args, **options):
        out, err = self.start(*args, **options).communicate(timeout=100)
        return json.loads(out or err)

    def install(self, name="act", **fields):
        staged = self.call("stage", data=spec(name, **fields))
        self.assertIn("revision", staged, staged)
        self.call("activate", name, staged["revision"], "--reviewer", "reviewer")

    def request(self, ident, **given):
        return dict(request_id=ident, conditions={}, input=given)

    def execute(self, ident, name="act", prefix=(), **given):
        return self.call("execute", name, data=self.request(ident, **given), prefix=prefix)

    def procedures(self):
        """The process ID of each procedure of this disposable project."""
        rows = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
        return [int(row.split()[0]) for row in rows if str(self.scratch) in row and "worker.py" in row]

    def running(self, ident, seconds=600):
        """Start a run whose procedure sleeps, and return (launcher, process ID of the procedure)."""
        known = self.procedures()
        launcher = self.start("execute", "act", data=self.request(ident, act="sleep", seconds=seconds))
        new = until(lambda: [pid for pid in self.procedures() if pid not in known])
        self.assertEqual(len(new), 1, launcher.poll())
        return launcher, new[0]

    def bystander(self):
        """A process of this test in its own session. No run may end it."""
        process = subprocess.Popen(["/bin/sleep", "300"], start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def folders(self):
        return sorted(path.name for path in self.scratch.iterdir())


@PRESENT
class Denials(Runs):
    def test_a_denial_names_the_resource_the_rule_and_the_action_in_the_reply_and_the_status(self):
        self.install()
        for ident, act, target, resource in (("r1", "write", "result.json", "result.json"), ("r2", "read", str(self.outside), str(self.outside)),
                                             ("r3", "program", "", "another program")):
            with self.subTest(act=act):
                for reply in (self.execute(ident, act=act, target=target), self.call("status", ident)):
                    self.assertEqual((reply["status"], reply["isolation"]), ("FAILED", Path(PROGRAM).name))
                    if act != "program" or sys.platform == "darwin":
                        self.assertEqual(reply["denied"]["resource"], resource)
                    self.assertTrue(reply["gap"].startswith("procedure failed: the sandbox denied "), reply["gap"])
                    self.assertIn("Rule: a procedure ", reply["gap"])
                    self.assertEqual(len(reply["gap"].splitlines()), 1)
                    self.assertIn("Traceback", reply["procedure_messages"]["text"])
        self.assertEqual(self.outside.read_text(), "invented")
        self.assertEqual(sorted(path.name for path in self.project.glob("*.json")), [])
        self.assertEqual(self.folders(), [])

    def test_an_error_of_the_procedure_keeps_its_own_text(self):
        self.install()
        for act, text in (("own", "PermissionError: the load case needs the approval"), ("refuse", "a negative load has no result")):
            reply = self.execute("r-" + act, act=act)
            self.assertIn(text, reply["gap"])
            self.assertNotIn("denied", reply)
        caught = self.execute("r-caught", act="caught", target=str(self.outside))
        self.assertEqual((caught["status"], caught["isolation"]), ("VERIFIED", Path(PROGRAM).name))
        self.assertEqual(self.outside.read_text(), "invented")

    def test_the_stage_names_the_case_and_the_rule_and_hides_the_path(self):
        case = lambda **given: [dict(input=given, expected=dict(value=1))]
        for given, text in ((dict(act="read", target=str(self.outside)), "the sandbox denied access to a file outside the files"),
                            (dict(act="write", target="out.json"), "the sandbox denied a write to out.json"),
                            (dict(act="refuse"), "ValueError: a negative load has no result")):
            reply = self.call("stage", data=spec("act", cases=case(**given)))
            self.assertEqual(reply["status"], "BLOCKED")
            self.assertTrue(reply["reason"].startswith("cases[0]: procedure failed: " + text), reply["reason"])
            self.assertNotIn(str(self.base), json.dumps(reply))

    def test_a_denial_is_no_refusal_of_a_counterexample(self):
        stated = lambda **given: dict(goal="Give one", counterexamples=[dict(input=given, reason="a negative load has no result")])
        reply = self.call("stage", data=spec("act", definition=stated(act="write", target=str(self.outside))))
        self.assertEqual(reply["status"], "BLOCKED")
        self.assertIn("definition.counterexamples[0]: the sandbox stopped the procedure, and the procedure did not refuse the input",
                      reply["reason"])
        accepted = self.call("stage", data=spec("act", definition=stated(act="refuse")))
        self.assertEqual(accepted["counterexamples"][0]["outcome"], "refused")

    def test_a_denial_without_a_denial_number_is_named_and_is_no_refusal_of_a_counterexample(self):
        self.install()
        for act, target, access, resource in (("name", "", "network", "the network"),
                                              ("database", "values.sqlite", "open", "a database file of SQLite")):
            with self.subTest(act=act):
                reply = self.execute("r-" + act, act=act, target=target)
                self.assertEqual((reply["denied"]["access"], reply["denied"]["resource"]), (access, resource))
                self.assertTrue(reply["gap"].startswith(f"procedure failed: the sandbox denied access to {resource}. Rule: "), reply["gap"])
                stated = dict(goal="Give one", counterexamples=[dict(input=dict(act=act, target=target), reason="no result")])
                staged = self.call("stage", data=spec("act", definition=stated))
                self.assertEqual(staged["status"], "BLOCKED")
                self.assertIn("the sandbox stopped the procedure, and the procedure did not refuse the input", staged["reason"])

    def test_an_error_text_with_a_windows_path_stays_the_text_of_the_procedure(self):
        self.install()
        given = dict(act="text", target="no table: [Errno 13] Permission denied: 'C:\\Users\\load.csv'")
        reply = self.execute("r-text", **given)
        self.assertEqual((reply["status"], reply["stable_failure"]), ("FAILED", True))
        self.assertIn("ValueError: " + given["target"], reply["gap"])
        self.assertNotIn("denied", reply)
        stated = dict(goal="Give one", counterexamples=[dict(input=given, reason="no table")])
        self.assertEqual(self.call("stage", data=spec("act", definition=stated))["counterexamples"][0]["outcome"], "refused")
        failed = self.call("stage", data=spec("act", cases=[dict(input=given, expected=dict(value=1))]))
        self.assertEqual(failed["status"], "BLOCKED")
        self.assertTrue(failed["reason"].startswith("cases[0]: "), failed["reason"])

    def test_a_denied_step_keeps_the_completed_steps_and_names_the_rule(self):
        (self.project / "first.py").write_text('print(\'{"half": 2}\')')
        (self.project / "act.py").write_text('import sys\nopen("half.json", "w")')
        step = lambda ident, entry, needs, name: dict(id=ident, action=f"Give the {name}.", entry=entry, inputs=["load"], needs=needs,
                                                      outputs=[dict(name=name, type="number")])
        contract = spec("act", dependencies=["first.py"], definition=dict(
            goal="Give the value", inputs=[dict(name="load", type="number")], outputs=[dict(name="value", type="number")],
            steps=[step("first", "first.py", [], "half"), step("last", "act.py", ["first"], "value")]))
        contract["cases"][0]["input"] = dict(load=1)
        snapshot = dict(host=registry.host(), contract=contract, record={}, project="p", request_id="r",
                        files={name: base64.b64encode((self.project / name).read_bytes()).decode() for name in ("first.py", "act.py")})
        with self.assertRaises(registry.Denied) as caught:
            registry.invoke(snapshot, dict(load=1))
        self.assertTrue(str(caught.exception).startswith("step last: procedure failed: the sandbox denied a write to half.json"))
        found = snapshot["record"]["failed_step"]
        self.assertEqual((found["cause"], found["completed"]), ("refused", ["first"]))
        self.assertIn("Rule: a procedure writes no file", found["condition"])
        self.assertEqual(snapshot["record"]["denied"]["resource"], "half.json")
        reply = self.call("stage", data=contract)
        self.assertIn("cases[0]: step last: procedure failed: the sandbox denied a write to half.json", reply["reason"])


@PRESENT
class EndOfTheLauncher(Runs):
    def test_the_end_of_the_launcher_ends_its_procedure_only(self):
        self.install()
        for number in (signal.SIGINT, signal.SIGHUP):  # A shell in the background gives its children an ignored signal.
            self.addCleanup(signal.signal, number, signal.signal(number, signal.default_int_handler))
        other, kept = self.running("kept")
        bystander = self.bystander()
        for number in (signal.SIGTERM, signal.SIGKILL, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number.name):
                ident = "r-" + number.name
                launcher, procedure = self.running(ident)
                self.assertEqual(len(self.folders()), 2)
                launcher.send_signal(number)
                launcher.wait(30)
                self.assertTrue(until(lambda: not alive(procedure), 10))
                self.assertTrue(until(lambda: len(self.folders()) == 1, 10), self.folders())
                self.assertEqual(self.call("status", ident)["claim_state"], "ENDED")
                self.assertEqual(self.call("recover", ident)["status"], "INTERRUPTED")
                self.assertEqual((alive(kept), bystander.poll(), other.poll()), (True, None, None))
        other.kill()
        self.assertTrue(until(lambda: not alive(kept), 10))

    def test_a_resume_after_the_end_of_the_launcher_gives_one_result(self):
        self.install()
        launcher, procedure = self.running("again", seconds=4)
        launcher.kill()
        launcher.wait(30)
        self.assertTrue(until(lambda: not alive(procedure), 10))
        self.call("recover", "again")
        resumed = self.call("resume", "again")
        self.assertEqual((resumed["status"], resumed["isolation"]), ("VERIFIED", Path(PROGRAM).name))
        self.assertEqual((self.procedures(), self.folders()), ([], []))

    def test_the_end_of_the_action_service_ends_its_procedure(self):
        self.install()
        self.call("prepare", "act", data=self.request("served", act="sleep", seconds=600))
        service = subprocess.Popen([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "mcp"], cwd=self.project, env=self.env,
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(service.wait)
        self.addCleanup(service.kill)
        self.addCleanup(service.stdin.close)
        for message in (dict(jsonrpc="2.0", id=1, method="initialize"), dict(jsonrpc="2.0", method="notifications/initialized"),
                        dict(jsonrpc="2.0", id=2, method="tools/call",
                             params=dict(name="eng_sk_execute", arguments=dict(request_id="served")))):
            service.stdin.write(json.dumps(message) + "\n")
        service.stdin.flush()
        found = until(self.procedures)
        self.assertEqual(len(found), 1, service.poll())
        service.kill()
        self.assertTrue(until(lambda: not alive(found[0]) and not self.folders(), 10))


@PRESENT
class EndByTheOperator(Runs):
    def test_a_cancellation_and_a_forced_recovery_end_the_running_procedure(self):
        self.install()
        other, kept = self.running("kept")
        for command, status in ((("cancel", "c1"), "CANCELLED"), (("recover", "c2", "--force"), "INTERRUPTED")):
            with self.subTest(command=command):
                launcher, procedure = self.running(command[1])
                self.assertEqual(self.call(*command)["status"], status)
                self.assertTrue(until(lambda: not alive(procedure), 10))
                reply = json.loads(launcher.communicate(timeout=30)[0])
                self.assertEqual((reply["status"], reply.get("stable_failure")), (status, None))
                self.assertEqual(self.call("status", command[1])["status"], status)
                self.assertEqual((alive(kept), other.poll(), len(self.folders())), (True, None, 1))
        other.kill()

    def test_an_absent_isolation_starts_nothing_and_the_same_request_runs_later(self):
        if sys.platform == "darwin":
            prefix = (PROGRAM, "-p", "(version 1)(allow default)")
            cause = "sandbox_apply: Operation not permitted"
        else:
            # Let the launcher and its guard run, but deny execution of the inner setpriv.
            from harness.worker import SYSTEM_LIBRARIES
            prefix = [PROGRAM, "--no-new-privs", "--landlock-access", "fs:execute"]
            for program in (sys.executable, "/bin/sh", "/bin/rm", "/usr/bin/env", *SYSTEM_LIBRARIES["linux"]):
                if not Path(program).exists():
                    continue
                prefix.extend(["--landlock-rule", f"path-beneath:execute:{Path(program).resolve()}"])
            cause = "the program of the sandbox failed"
        self.install()
        nested = self.execute("nested", prefix=prefix, act="none")
        self.assertEqual((nested["status"], nested["stable_failure"]), ("FAILED", False))
        for text in ("No line of the procedure ran", cause, "eng_sk resume nested"):
            self.assertIn(text, nested["gap"])
        self.assertNotIn("isolation", nested)
        self.assertEqual(self.call("resume", "nested")["status"], "VERIFIED")


@PRESENT
class Limits(Runs):
    def test_the_output_limit_has_an_exact_boundary_and_null_removes_it(self):
        for name, extra, limit, status in (("below", 87, 100, "VERIFIED"), ("equal", 88, 100, "VERIFIED"), ("above", 89, 100, "FAILED"),
                                           ("open", 3_000_000, None, "VERIFIED")):
            with self.subTest(name=name):
                self.install(name, output_limit=limit)
                reply = self.execute("r-" + name, name, act="print", bytes=extra)
                self.assertEqual(reply["status"], status, reply.get("gap"))
                if status == "FAILED":
                    self.assertIn(f"wrote {89 + RESULT_SIZE} bytes to its standard output and passed the limit of 100 bytes", reply["gap"])
                    self.assertIn("output_limit holds another limit or null", reply["gap"])
        for wrong in (-1, 1.5, "many", True):
            self.assertIn("output_limit is a number of bytes or null", self.call("stage", data=spec("act", output_limit=wrong))["reason"])

    def test_large_messages_keep_their_end_and_the_memory_of_the_launcher_is_bounded(self):
        self.install()
        code = ("import json, resource, runpy, sys\nsys.argv[:] = sys.argv[1:]\ntry: runpy.run_path(sys.argv[0], run_name='__main__')\n"
                "except SystemExit: pass\nprint(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, file=sys.stderr)")

        def largest(ident, mb):
            process = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT / "scripts/eng_sk.py"), "execute", "act"], text=True,
                                     cwd=self.project, env=self.env, input=json.dumps(self.request(ident, act="talk", mb=mb)),
                                     capture_output=True, timeout=100)
            return json.loads(process.stdout), int(process.stderr.split()[-1]) // (1048576 if sys.platform == "darwin" else 1024)

        (_, small), (reply, large) = largest("small", 0), largest("large", 300)
        kept = reply["procedure_messages"]
        self.assertEqual((reply["status"], kept["bytes_total"], kept["bytes_shown"]), ("VERIFIED", 300 * 1048576 + 10, 655360))
        self.assertTrue(kept["text"].endswith("last words"))
        self.assertLess(large - small, 60, (small, large))

    def test_a_refused_write_names_the_file_its_state_and_the_action(self):
        self.install()
        target = self.project / "out.json"
        target.write_text('{"other": 1}')
        reply = self.call("execute", "act", data=dict(self.request("r1", act="none"), output_path="out.json"))
        present = operations.digest(target.read_bytes())
        self.assertEqual(reply["status"], "BLOCKED")
        for text in ("stale output approval: output_path out.json exists", "changed no file", f"previous_digest {present}"):
            self.assertIn(text, reply["gap"])
        self.assertEqual(operations.safe_failure(ValueError(reply["gap"]))["reason"], reply["gap"])
        self.assertEqual(target.read_text(), '{"other": 1}')
        written = self.call("execute", "act", data=dict(self.request("r2", act="none"), output_path="out.json", previous_digest=present))
        self.assertEqual((written["status"], json.loads(target.read_text())), ("VERIFIED", dict(value=1)))
        self.call("prepare", "act", data=dict(self.request("r3", act="none", target="x"), output_path="new.json"))
        (self.project / "new.json").write_text("{}")
        late = self.call("resume", "r3")
        self.assertIn("stale output approval: output_path new.json exists", late["reason"])
        self.assertEqual((self.project / "new.json").read_text(), "{}")


@PRESENT
class OneProcess(unittest.TestCase):
    def snapshot(self, source, **contract):
        return dict(host=registry.host(), contract=dict(contract, entry="entry.py"), record={},
                    files={"entry.py": base64.b64encode(source.encode()).decode()})

    def test_each_kind_of_denial_has_its_access_its_resource_and_its_rule(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        outside = Path(folder.name).resolve() / "it's outside.txt"
        outside.write_text("invented")
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = str(server.getsockname()[1])
            for act, target, access, resource, text in (
                    ("write", "result.json", "write", "result.json", "a procedure writes no file"),
                    ("write", sys.prefix + "/invented.json", "write", sys.prefix + "/invented.json", "output_path"),
                    ("scratch", "", "write", "a temporary file", "a procedure writes no file"),
                    ("write", str(outside), "open", str(outside), "it writes no file"),
                    ("read", str(outside), "open", str(outside), "add a .json or .py file of the project to dependencies"),
                    ("network", port, "network", "the network", "a procedure has no network"),
                    ("program", "", "program", None, "a procedure starts no other process"),
                    ("copy", "", "program", "another program", "a procedure starts no other process"),
                    ("signal", str(os.getpid()), "unknown", None, "do not name the resource")):
                if act == "copy" and sys.platform != "darwin":
                    continue  # Linux denies the start of a program and permits a copy with the system call clone.
                with self.subTest(act=act, target=target):
                    snapshot = self.snapshot(PROCEDURE)
                    with self.assertRaises(registry.Denied) as caught:
                        registry.invoke(snapshot, dict(act=act, target=target))
                    found, message = caught.exception.denied, str(caught.exception)
                    self.assertEqual((found, found["access"]), (snapshot["record"]["denied"], access), message)
                    if resource:
                        self.assertEqual(found["resource"], resource)
                        self.assertIn(resource, message)
                    self.assertIn(text, message)
                    self.assertEqual(found["enforced_by"], f"operating system ({Path(PROGRAM).name})")
                    self.assertNotIn(folder.name, caught.exception.general)
        self.assertEqual(outside.read_text(), "invented")

    def denied(self, source):
        """Run one source text and return (access, resource) of the denial, or None."""
        snapshot = self.snapshot(source)
        with self.assertRaises(registry.Refusal):
            registry.invoke(snapshot, {})
        found = snapshot["record"].get("denied")
        return found and (found["access"], found["resource"])

    def test_the_called_function_and_no_other_word_names_the_rule(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        files = [str(Path(folder.name).resolve() / name) for name in ("fork.csv", "socket.csv", "\u6e2c\u5b9a execv(.csv")]
        for path in files:
            Path(path).write_text("invented")
        fork, plain, wide = files
        for source, expected in (
                (f"open({fork!r}).read()", ("open", fork)),
                (f"fork = open({plain!r}).read()", ("open", plain)),
                (f"\u6e2c = 1; fork = open({wide!r})", ("open", wide)),
                (f"def fork(text): return text\nfork(open({plain!r}))", ("open", plain)),
                (f"fork = open(\n    {plain!r},\n    'r')", ("open", plain)),
                ("open('fork.json', 'w')", ("write", "fork.json")),
                (f"import os\nsocket = {os.getpid()}\nos.kill(socket, 9)", ("unknown", None)),
                ("import os\nos.execv('/bin/echo', ['echo'])", ("program", "another program")),
                ("import os\nos.execvp('echo', ['echo'])", ("program", "another program")),
                ("import os\nos.posix_spawn(\n    '/bin/echo', ['echo'], {})", ("program", "/bin/echo"))):
            with self.subTest(source=source):
                if "posix_spawn" in source and sys.platform != "darwin":
                    continue  # posix_spawn of Linux can use the system call clone.
                self.assertEqual(self.denied(source), expected)

    def test_a_failed_name_lookup_and_a_database_file_are_denials(self):
        with tempfile.TemporaryDirectory() as folder:
            outside = str(Path(folder).resolve() / "values.sqlite")
            for source, expected in (
                    ("import socket; socket.gethostbyname('invented.invalid')", ("network", "the network")),
                    ("import urllib.request as u; u.urlopen('http://invented.invalid/')", ("network", "the network")),
                    ("import http.client as h; h.HTTPConnection('invented.invalid').request('GET', '/')", ("network", "the network")),
                    (f"import sqlite3; sqlite3.connect({outside!r})", ("open", "a database file of SQLite")),
                    (f"import sqlite3; sqlite3.connect(':memory:').execute(\"attach '{outside}' as x\")", ("open", outside)),
                    ("import sqlite3; sqlite3.connect(':memory:').execute('select * from a')", None)):
                with self.subTest(source=source):
                    self.assertEqual(self.denied(source), expected)

    def test_a_denial_that_the_procedure_states_as_the_cause_is_a_denial(self):
        start = "try: open('half.json', 'w')\nexcept OSError as error: "
        half = ("write", "half.json")
        for source, expected in (
                (start + "raise ValueError('the table is absent') from error", half),
                (start + "raise ValueError(f'no table: {error}')", half),
                (start + "raise ValueError('a negative load has no result')", None),
                (start + "raise ValueError('a negative load has no result') from None", None),
                (start + "\n    import sys, traceback; traceback.print_exc(); sys.exit('a negative load has no result')", None),
                ("try: int('x')\nexcept ValueError as error: raise ValueError('no number') from error", None),
                ("import os\ntry: os.execv('/bin/echo', ['echo'])\nexcept OSError as error: raise ValueError(f'no program: {error}')",
                 ("program", "another program")),
                ("import sqlite3\ntry: sqlite3.connect('a.sqlite')\nexcept sqlite3.Error as error: raise ValueError('no table') from error",
                 ("open", "a database file of SQLite"))):
            with self.subTest(source=source):
                self.assertEqual(self.denied(source), expected)

    def test_a_quoted_text_that_no_system_call_accepts_is_no_denial(self):
        for path in ("'C:\\Users\\load.csv'", "'C:\\load.csv'", "'a\\x00b'", "'\\ud800'", "b'\\u00e9\u00e9'"):
            for text in (f"ValueError: [Errno 13] Permission denied: {path}", f"PermissionError: [Errno 1] Operation not permitted: {path}"):
                with self.subTest(text=text), warnings.catch_warnings(record=True) as shown:
                    warnings.simplefilter("always")
                    self.assertIsNone(registry.denial(text, Path("/invented"), "sandbox-exec"))
                    self.assertEqual(shown, [])

    def test_a_text_that_is_no_denial_gives_none(self):
        for text in ("", "PermissionError: the reviewer has to approve", "ValueError: [Errno 2] No such file or directory: 'a'",
                     "PermissionError: [Errno 1] Operation not permitted: 'a'\nValueError: the load is negative"):
            self.assertIsNone(registry.denial(text, Path("/"), "sandbox-exec"), text)
        wrapped = registry.denial("OSError: no table: [Errno 13] Permission denied: b'table.json'", Path("/invented"), "setpriv")
        self.assertEqual((wrapped.denied["resource"], wrapped.denied["access"]), ("table.json", "write"))

    def test_a_guard_that_cannot_start_starts_no_procedure(self):
        start, calls = subprocess.Popen, []

        def popen(args, **options):
            calls.append(args)
            if "guard" in args:
                raise PermissionError(1, "Operation not permitted")
            return start(args, **options)

        with patch.object(registry.subprocess, "Popen", popen), self.assertRaisesRegex(
                registry.ProcedureNotRun, "the guard of the run did not start: Operation not permitted"):
            registry.invoke(self.snapshot("print('{}')"), {})
        self.assertEqual(len(calls), 1)

    def test_an_absent_program_is_named(self):
        for program in ("/usr/bin/absent-sandbox", "/etc/hosts"):
            with patch.object(registry, "command", return_value=[program]), self.assertRaisesRegex(
                    registry.ProcedureNotRun, f"program {Path(program).name} is absent or not executable. No line of the procedure ran") as caught:
                registry.invoke(self.snapshot("print('{}')"), {})
            self.assertEqual(operations.safe_failure(caught.exception)["reason"], str(caught.exception))

    def test_the_stop_function_ends_a_run_and_its_error_passes(self):
        asked = []
        snapshot = dict(self.snapshot("import time; time.sleep(60)"), stopped=lambda: asked.append(1) or len(asked) > 1)
        began = time.monotonic()
        with self.assertRaises(registry.RunStopped):
            registry.invoke(snapshot, {})
        self.assertEqual(len(asked), 2)
        self.assertLess(time.monotonic() - began, 20)

    def test_the_environment_of_a_procedure_holds_two_names(self):
        found = registry.invoke(self.snapshot("import json, os; print(json.dumps(dict(os.environ)))"), {})
        self.assertLessEqual(set(found) - {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"}, {"OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"})


class Authority(unittest.TestCase):
    def setUp(self):
        import test_goal_execution as fixtures
        self.goals = fixtures.GoalExecutionTests()
        self.goals.setUp()
        self.addCleanup(self.goals.doCleanups)
        self.tools, self.store, self.project = self.goals.tools, self.goals.store, self.goals.project

    def test_the_level_to_goal_gives_no_write_authorization(self):
        ref = self.tools.fixture.authorize("local", "measure", "unbound")
        revisions = (ref["route_revision"], ref["artifact_revision"])
        prepared = self.tools.governed("unbound", ref, "unbound.json")
        self.assertEqual(prepared["status"], "PENDING")
        request = prepared["request"]
        (self.project / "request.json").write_text(json.dumps(dict(request, operation="measure")))
        self.goals.goal("A", [dict(request_id="unbound", path="request.json", operation="measure",
                                   input_digest=operations.digest(request["input"]), request_digest=operations.digest(request))], revisions=revisions)
        with patch.object(registry, "invoke") as worker:
            reply = self.tools.run_job("unbound")
            worker.assert_not_called()
        self.assertEqual((reply["status"], reply["level"]), ("PENDING", "to_goal"))
        self.assertEqual({row["reason"] for row in reply["goal_summary"]["blockers"]},
                         {"governed write requires an explicit authorization for the output path"})
        self.assertFalse((self.project / "unbound.json").exists())

    @PRESENT
    def test_a_cancellation_of_a_governed_run_ends_the_procedure_and_the_request(self):
        self.tools.prepare_write("governed", "governed.json")
        invoke = registry.invoke

        def slow(snapshot, data):
            files = {name: base64.b64encode(b"import time; time.sleep(60)").decode() for name in snapshot["files"]}
            return invoke(dict(snapshot, files=files), data)

        timer = threading.Timer(1, operations.job_action, (self.store, "cancel", "governed"))
        timer.start()
        self.addCleanup(timer.join)
        began = time.monotonic()
        with patch.object(registry, "invoke", slow):
            reply = self.tools.run_job("governed")
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual(reply["status"], "CANCELLED")
        self.assertIn("changed no project file", reply["gap"])
        self.assertFalse((self.project / "governed.json").exists())
        self.assertEqual(self.store.snapshot()["jobs"]["governed"]["status"], "CANCELLED")


if __name__ == "__main__":
    unittest.main()

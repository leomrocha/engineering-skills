"""Engineering tasks through the Pi host: the view on invented session files, and the installed Pi with a synthetic model server."""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / path) for path in ("tests/fixtures", "benchmarks", "installers/multiclient/adapter")]

import pi_host  # noqa: E402
import pi_view  # noqa: E402
import procedure_catalogue as fixture  # noqa: E402
from pi_host import say  # noqa: E402
from harness import interface  # noqa: E402
from harness.state import Store, encode, private, save  # noqa: E402

# Procedure, script, value, result, prompt.
WORK = ((fixture.SHIM, fixture.HALF, 6, {"shim": 3.0}, "Review the shim-thickness calculation. Do not edit files."),
        (fixture.RETRY, fixture.DELAY, 200, {"total": 600}, "Review the retry-time calculation of the import. Do not edit files."),
        (fixture.CABLE, fixture.DROP, 4, {"drop": 20}, "Review the cable-drop calculation. Do not edit files."))
SECRET = "Invented private prompt on the Bay 04 footing"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def custom(event, **data):
    return dict(type="custom", customType="engineering-skills", data=dict(event=event, **data))


def queued(text, state="idle"):
    return custom("queued", digest=sha(text), characters=len(text), state=state)


def message(role, text="", **more):
    return dict(type="message", message=dict(role=role, content=[dict(type="text", text=text)], **more))


def answer(text="", *calls, stop="stop", tokens=(10, 5), **more):
    row = message("assistant", text, provider="p", model="m", stopReason=stop, usage=dict(
        input=tokens[0], output=tokens[1], cacheRead=0, cacheWrite=0, totalTokens=sum(tokens), cost=dict(total=0.001 if any(tokens) else 0)), **more)
    row["message"]["content"] += [dict(type="toolCall", id=ident, name=name, arguments=given) for ident, name, given in calls]
    return row


def reply(ident, text="{}", error=False, **details):
    return message("toolResult", text, toolCallId=ident, isError=error, details=details)


def usage(kind="subagent", provider="p", model="m", values=None):
    values = values or dict(input=7, output=4, cacheRead=3, cacheWrite=0, totalTokens=14,
                            cost=dict(input=0.0007, output=0.0004, cacheRead=0.0003, cacheWrite=0, total=0.002))
    return dict(type="usage", kind=kind, provider=provider, model=model, usage=values)


class ViewTests(unittest.TestCase):
    """Static and simulated part. No Pi process runs."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.place = Path(folder.name).resolve()
        self.project = self.place / "project"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(self.place), XDG_STATE_HOME=str(self.place / "state"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)

    def write(self, *rows, cwd=None, tail=""):
        path = self.place / "session.jsonl"
        header = dict(type="session", version=3, id="s1", timestamp="2026-01-01T00:00:00Z", cwd=str(cwd or self.project))
        path.write_text("".join(json.dumps(row) + "\n" for row in (header, *rows)) + tail)
        return path

    def view(self, *rows, with_text=False, **more):
        return pi_view.view(self.write(*rows, **more), with_text)

    def job(self, ident, status, *, session=None):
        with Store(self.project).transaction() as state:
            state["jobs"][ident] = dict(request_id=ident, status=status, session=session, operation="invented", request={})

    def test_a_complete_prompt_gives_each_part(self):
        self.job("r1", "VERIFIED")
        context = dict(event="instructions", digest="d", characters=9, obligation_ids=["check"], skill_references=[])
        found = self.view(
            queued(SECRET), message("user", SECRET),
            dict(type="custom_message", customType="engineering-skills", content="private context", details=context),
            custom("request", provider="p", model="m", endpoint="loopback"), answer("Because", ("c1", "eng_sk_status", dict(request_id="r1")), stop="toolUse"),
            reply("c1", request_id="r1", status="VERIFIED"), custom("request", provider="p", model="m", endpoint="loopback"),
            answer("done"), custom("run_completed", stopReason="stop"), custom("agent_settled", aborted=False), custom("session_settled"))
        run = found["runs"][0]
        self.assertEqual((run["queued"], run["completed"], run["settled"], run["settled_aborted"], run["stop"], run["error"]),
                         (True, True, True, False, "stop", None))
        self.assertEqual(run["prompt"], dict(digest=sha(SECRET), characters=len(SECRET)))
        self.assertEqual(run["instructions"], [dict(digest="d", characters=9, obligation_ids=["check"], skill_references=[])])
        self.assertEqual(run["models"], [dict(provider="p", model="m", endpoint="loopback", requests=2)])
        self.assertEqual(run["calls"], [dict(tool="eng_sk_status", request_id="r1", purpose=interface.find("status")["summary"],
                                             reason=dict(digest=sha("Because"), characters=7), result="returned", status="VERIFIED")])
        self.assertEqual(run["engineering"], [dict(request_id="r1", status="VERIFIED", verified=True)])
        self.assertEqual(run["cost"], dict(input=20, output=10, cache_read=0, cache_write=0, total=30, charge=0.002))
        self.assertEqual((found["session"], found["gaps"]), (dict(id="s1", settled=True), []))
        self.assertEqual(set(interface.find("pi.view")["reply"]["fields"]), found.keys())

    def test_the_view_counts_external_subagent_usage(self):
        found = self.view(message("user", "a"), answer("done"), usage())
        run = found["runs"][0]
        self.assertEqual(run["models"], [dict(provider="p", model="m", endpoint=None, requests=2)])
        self.assertEqual(run["cost"], dict(input=17, output=9, cache_read=3, cache_write=0, total=29, charge=0.003))

    def test_replayed_host_receipt_keeps_one_prompt_and_completion(self):
        received = custom("queued", digest=sha("a"), characters=1, state="idle", receipt="session-note:1")
        completed = custom("session_settled", receipt="session-note:2")
        found = self.view(received, received, message("user", "a"), answer("done"), completed, completed)
        self.assertEqual(len(found["runs"]), 1)
        self.assertEqual(found["runs"][0]["completed"], True)
        self.assertTrue(found["session"]["settled"])
        self.assertEqual(found["gaps"], [])
        conflict = custom("queued", digest=sha("b"), characters=1, state="idle", receipt="session-note:1")
        found = self.view(received, conflict, message("user", "a"), answer("done"))
        self.assertIn("two different host entries claim the same receipt", found["gaps"])

    def test_current_host_journal_uses_only_the_exact_session(self):
        self.job("own", "VERIFIED", session="s1")
        self.job("foreign", "VERIFIED", session="s2")
        self.job("project", "VERIFIED")
        calls = [(key, "eng_sk_status", {"request_id": key}) for key in ("own", "foreign", "project")]
        entries = [message("user", "a"), answer("", *calls, stop="toolUse"), answer("done")]
        host = custom("session_started", journal_scope="session", journal_session="s1", receipt="host:1")
        rows = self.view(host, *entries)["runs"][0]["engineering"]
        self.assertEqual([row["verified"] for row in rows], [True, False, False])
        conflict = custom("session_started", journal_scope="project", receipt="host:1")
        rows = self.view(host, conflict, *entries)["runs"][0]["engineering"]
        self.assertFalse(any(row["verified"] for row in rows))

    def test_fork_does_not_assign_a_child_receipt_to_inherited_work(self):
        self.job("shared", "VERIFIED", session="s1")
        parent = custom("session_started", journal_scope="session", journal_session="s0")
        child = custom("session_started", journal_scope="session", journal_session="s1")
        def run(ident):
            return [message("user", "check"), answer("", (ident, "eng_sk_status", {"request_id": "shared"}),
                                                    stop="toolUse"), answer("done")]
        found = self.view(parent, *run("old"), child, custom("context_unavailable"), *run("new"))
        self.assertEqual([run["engineering"][0]["verified"] for run in found["runs"]], [False, True])
        self.assertIn("the host could not deliver project context for a prompt", found["gaps"])

    def test_no_state_comes_from_another_one(self):
        self.job("r1", "PENDING")
        rows = [queued("a"), message("user", "a"), answer("", ("c1", "eng_sk_status", dict(request_id="r1")), stop="toolUse"),
                reply("c1", request_id="r1", status="VERIFIED"), answer("The request is VERIFIED.")]
        found = self.view(*rows, custom("run_completed", stopReason="stop"))
        self.assertEqual((found["runs"][0]["completed"], found["session"]["settled"]), (True, False))
        self.assertEqual(found["runs"][0]["engineering"], [dict(request_id="r1", status="PENDING", verified=False)])
        self.assertFalse(self.view(*rows, custom("session_ended", idle=True, waiting=True))["session"]["settled"])
        self.assertTrue(self.view(*rows, custom("session_settled"))["session"]["settled"])
        found = self.view(*rows, custom("session_settled"), queued("b"))
        self.assertFalse(found["session"]["settled"])
        self.assertEqual([(run["queued"], run["completed"], run["cost"]) for run in found["runs"]][1], (True, False, None))

    def test_a_cut_answer_and_an_open_call(self):
        found = self.view(queued("a"), message("user", "a"), answer("", ("c1", "bash", dict(command="cat /etc/invented"))), answer(
            "half", stop="error", tokens=(0, 0), errorMessage="Stream ended at /private/place"), custom("session_settled"))
        run = found["runs"][0]
        self.assertEqual((run["completed"], run["stop"], run["calls"][0]["result"], run["calls"][0]["purpose"]), (False, "error", "interrupted", None))
        self.assertEqual(run["error"].keys(), {"digest", "characters"})
        self.assertEqual(run["cost"]["total"], 15)
        self.assertIn("1 of 2 answers", found["gaps"][0])
        self.assertNotIn("invented", json.dumps(found))
        only = self.view(message("user", "a"), answer(stop="aborted", tokens=(0, 0)))
        self.assertIsNone(only["runs"][0]["cost"])

    def test_a_refused_call_and_a_call_without_a_reply_of_the_service(self):
        found = self.view(message("user", "a"), answer("", ("c1", "eng_sk_resume", dict(request_id="x")), ("c2", "eng_sk_execute", dict(request_id="y"))),
                          reply("c1", error=True, outcome="refused", status="BLOCKED"), reply("c2", error=True, outcome="interrupted", status=None))
        self.assertEqual([(call["result"], call["status"]) for call in found["runs"][0]["calls"]], [("refused", "BLOCKED"), ("interrupted", None)])
        self.assertEqual([row["status"] for row in found["runs"][0]["engineering"]], ["UNKNOWN", "UNKNOWN"])

    def test_waiting_prompts_join_their_own_messages(self):
        found = self.view(queued("a"), message("user", "a"), queued("b", "busy"), queued("c", "busy"), answer("1"), message("user", "b"),
                          custom("instructions", prompt=sha("b"), digest="late", characters=4, obligation_ids=[], skill_references=[]),
                          answer("2"), custom("session_ended", idle=True, waiting=True))
        self.assertEqual([(run["queued"], run["completed"], len(run["instructions"])) for run in found["runs"]],
                         [(True, True, 0), (True, True, 1), (True, False, 0)])
        expanded = self.view(queued("/skill:x"), message("user", "the long text of the skill"), answer("1"))
        self.assertEqual(len(expanded["runs"]), 1)

    def test_equal_waiting_prompts_get_one_context_each(self):
        context = custom("instructions", prompt=sha("a"), digest="late", characters=4, obligation_ids=[], skill_references=[])
        found = self.view(queued("first"), message("user", "first"), queued("a", "busy"), queued("a", "busy"), answer("1"), message("user", "a"),
                          context, answer("2"), message("user", "a"), context, answer("3"))
        self.assertEqual([len(run["instructions"]) for run in found["runs"]], [0, 1, 1])

    def test_the_gaps_name_each_summary_of_pi(self):
        rows = (message("user", "a"), answer("done"), custom("session_settled"))
        summary = dict(type="compaction", summary="Private summary", firstKeptEntryId="x", tokensBefore=9)
        for more, expected in (
                ((custom("compaction"), summary), ["compaction 1 time."]), ((summary, summary), ["compaction 2 times."]),
                ((custom("compaction"),), ["compaction 1 time."]), ((custom("compaction"), dict(summary, fromHook=True)), []),
                ((dict(type="branch_summary", summary="Private summary", fromId="x"),), ["branch summary 1 time."]),
                ((dict(type="branch_summary", summary="Private summary", fromId="x", fromHook=True),), [])):
            with self.subTest(expected):
                found = self.view(*rows, *more)
                self.assertEqual(len(found["gaps"]), len(expected), found["gaps"])
                for text, gap in zip(expected, found["gaps"]):
                    self.assertIn(text, gap)
                self.assertNotIn("Private summary", json.dumps(found))

    def test_a_name_that_only_the_model_wrote_stays_private(self):
        self.job("r1", "VERIFIED")
        rows = (custom("request", provider="p", model="m", endpoint="loopback", tools=["bash", "eng_sk_status"]), message("user", "a"), answer(
            "", ("c1", "eng_sk_status", dict(request_id=SECRET)), ("c2", SECRET, dict(request_id=SECRET)), ("c3", "bash", dict(request_id=SECRET)),
            ("c4", "eng_sk_status", dict(request_id="r1"))))
        found = self.view(*rows)
        self.assertNotIn(SECRET, json.dumps(found))
        private = dict(digest=sha(SECRET), characters=len(SECRET))
        self.assertEqual([(call["tool"], call["request_id"]) for call in found["runs"][-1]["calls"]],
                         [("eng_sk_status", private), (private, None), ("bash", None), ("eng_sk_status", "r1")])
        self.assertEqual([row["request_id"] for row in found["runs"][-1]["engineering"]], [private, "r1"])
        self.assertLess({"tool", "request_id"}, set(found["withheld"]["fields"]))
        found = self.view(*rows, with_text=True)
        self.assertEqual((found["runs"][-1]["engineering"][0]["request_id"]["text"], found["withheld"]["fields"]), (SECRET, []))
        found = self.view(message("user", "a"), answer("", ("c1", "eng_sk_status", dict(request_id="r1"))))
        self.assertEqual(found["withheld"]["fields"], ["prompt", "reason", "error"])

    def test_one_view_reads_the_journal_one_time(self):
        idents = [f"r{number}" for number in range(300)]
        for ident in idents[:3]:
            self.job(ident, "VERIFIED")
        rows = [message("user", "a"), *(answer("", ("c", "eng_sk_status", dict(request_id=ident))) for ident in idents)]
        with patch.object(Store, "read_state", autospec=True, side_effect=Store.read_state) as read:
            found = self.view(*rows)
        self.assertEqual(read.call_count, 1)
        self.assertEqual([row["verified"] for row in found["runs"][0]["engineering"]], [True] * 3 + [False] * 297)

    def test_an_earlier_file_and_a_killed_process(self):
        found = self.view(message("user", "a"), answer("done"), tail='{"type":"message","mess')
        self.assertIsNone(found["session"]["settled"])
        self.assertEqual(found["runs"][0]["models"], [dict(provider="p", model="m", endpoint=None, requests=1)])
        self.assertEqual(len(found["gaps"]), 2)
        self.assertIn("line 4", found["gaps"][0])
        for row in ({}, dict(type="message"), dict(type="message", message=5), message("toolResult", toolCallId=[]) | dict(message=dict(role="user", content=5)),
                    dict(type="custom", customType="engineering-skills", data=None), dict(type="later_kind")):
            with self.subTest(row):
                self.assertEqual(self.view(row, message("user", "a"), answer("done"))["runs"][-1]["completed"], True)

    def test_the_default_withholds_each_private_text(self):
        rows = (queued(SECRET), message("user", SECRET), answer("Private reason", ("c1", "bash", dict(command="secret-command")), stop="toolUse"),
                reply("c1", "secret-output"), answer("Private answer"))
        shown = json.dumps(self.view(*rows))
        for text in (SECRET, "Private reason", "Private answer", "secret-command", "secret-output", str(self.place)):
            self.assertNotIn(text, shown)
        found = self.view(*rows, with_text=True)
        self.assertEqual((found["runs"][0]["prompt"]["text"], found["runs"][0]["calls"][0]["reason"]["text"]), (SECRET, "Private reason"))
        self.assertEqual(found["withheld"]["fields"], [])
        self.assertNotIn("secret-output", json.dumps(found))

    def test_a_record_of_another_project_gives_no_verified_outcome(self):
        self.job("r1", "VERIFIED")
        other = self.place / "other"
        other.mkdir()
        rows = (message("user", "a"), answer("", ("c1", "eng_sk_status", dict(request_id="r1"))))
        for cwd in (other, self.place / "absent"):
            row = self.view(*rows, cwd=cwd)["runs"][0]["engineering"][0]
            self.assertEqual((row["status"], row["verified"]), ("UNKNOWN", False))
            self.assertIn("another project folder", row["reason"])
        self.assertTrue(self.view(*rows)["runs"][0]["engineering"][0]["verified"])

    def test_an_unreadable_journal_ends_no_view(self):
        self.job("r1", "VERIFIED")
        next((self.place / "state").rglob("state.json")).write_text("{")
        found = self.view(message("user", "a"), answer("", ("c1", "eng_sk_status", dict(request_id="r1"))))
        row = found["runs"][0]["engineering"][0]
        self.assertEqual((row["status"], row["verified"], found["runs"][0]["completed"]), ("UNKNOWN", False, True))
        self.assertTrue(row["reason"])

    def command(self, *words):
        out, error = io.TextIOWrapper(io.BytesIO(), encoding="utf-8"), io.StringIO()
        with patch("sys.argv", ["pi_view", *map(str, words)]), patch("sys.stdout", out), patch("sys.stderr", error):
            code = pi_view.main()
        out.seek(0)
        return code, json.loads(out.read() or error.getvalue())

    def test_the_command_writes_nothing_and_refuses_another_file(self):
        path = self.write(message("user", "a \ud800"), answer("done"))
        before = {item: item.stat().st_mtime_ns for item in self.place.rglob("*")}
        self.assertEqual(self.command(path)[0], 0)
        self.assertEqual({item: item.stat().st_mtime_ns for item in self.place.rglob("*")}, before)
        other = self.place / "other.jsonl"
        for data, expected in ((None, "not readable"), (b"", "no session file"), (b'{"type":"thread","id":"a"}\n', "no session file"),
                               (b"\xff\x00", "no session file"), (b"[1]\n", "no session file")):
            with self.subTest(data):
                if data is not None:
                    other.write_bytes(data)
                code, found = self.command(other)
                self.assertEqual((code, found["status"]), (2, "BLOCKED"))
                self.assertIn(expected, found["reason"])


class LauncherTests(unittest.TestCase):
    """Simulated part. The launcher of the package runs without Pi."""

    def test_the_launcher_runs_the_approved_runtime_only(self):
        host = pi_host.Host(type("NoModel", (), dict(port=9)))
        self.addCleanup(host.close)

        def launch(*words):
            done = subprocess.run([sys.executable, "-B", str(ROOT / "installers/native/launch.py"), *words, "harness", "/eng_sk_status"],
                                  cwd=host.project, env=host.env, capture_output=True, text=True, timeout=100)
            ran = mark.exists()
            mark.unlink(missing_ok=True)
            return done.returncode, ran, done.stderr

        mark = host.place / "project-code-ran"
        code, ran, error = launch("--binding", "0" * 64)
        self.assertEqual((code, ran), (2, False))
        self.assertIn("approved project binding is absent", error)
        self.assertEqual(launch("--binding", "none")[:2], (0, False))
        host.bind()
        approved = sha((host.project / ".engineering-skills/binding.json").read_text())
        self.assertEqual([launch(*words)[:2] for words in ((), ("--binding", approved), ("--binding", "none"))], [(0, True), (0, True), (0, False)])
        code, ran, error = launch("--binding", "0" * 64)
        self.assertEqual((code, ran), (2, False))
        self.assertIn("changed after its approval", error)


@unittest.skipIf(pi_host.ABSENT, f"the installed Pi host is absent: {pi_host.ABSENT}")
class PiTests(unittest.TestCase):
    """Real host observations. The model answers are synthetic."""

    def setUp(self):
        self.model = pi_host.Model()
        self.addCleanup(self.model.close)
        self.host = pi_host.Host(self.model)
        self.addCleanup(self.host.close)

    def journal(self):
        return next((self.host.place / "state").rglob("state.json")).read_bytes()

    def run_view(self):
        code, found = self.host.view()
        self.assertEqual(code, 0)
        return found

    def host_receipts(self, *events):
        rows = [json.loads(line) for line in self.host.files()[-1].read_text().splitlines()]
        return [row["data"] for row in rows if row.get("type") == "custom"
                and row.get("customType") == "engineering-skills" and row.get("data", {}).get("event") in events]


class TaskTests(PiTests):
    def test_a_permitted_calculation_in_three_disciplines(self):
        for spec, script, value, result, prompt in WORK:
            with self.subTest(spec["operation"]):
                self.host.install(spec, script)
                session = self.host.rpc()
                self.addCleanup(session.close)
                self.assertEqual(self.host.prepare(spec, spec["operation"], value, session=session.session_id())[0], 0)
                first = len(self.model.seen)
                self.model.answers = [say("I run the prepared request.", ("eng_sk_execute", dict(request_id=spec["operation"]))), say("The result is there.")]
                session.send(type="prompt", message=prompt)
                session.wait("agent_end")
                session.close()
                call, = pi_host.results(session.events)
                self.assertFalse(call["error"], call)
                self.assertEqual(json.loads(call["text"])["result"], result)
                context = "\n".join(text for _, text in pi_host.texts(self.model.seen[first]))
                self.assertIn("leave-named-object-unchanged", context)
                run = self.run_view()["runs"][0]
                self.assertEqual((run["completed"], run["engineering"][0]["verified"], run["cost"]["input"]), (True, True, 22))
                self.assertIn("leave-named-object-unchanged", run["instructions"][0]["obligation_ids"])
                self.assertEqual(run["models"], [dict(provider="synthetic", model="synthetic-a", endpoint="loopback", requests=2)])
                # The session file holds the reply one time.
                self.assertEqual(self.host.files()[-1].read_text().count(json.dumps(call["text"])), 1)
                tool, = self.host_receipts("tool_completed")
                self.assertEqual((tool["toolName"], tool["parentToolCallId"], tool["isError"]), ("eng_sk_execute", None, False))
                self.assertIsInstance(tool["toolCallId"], str)
                self.assertIsInstance(tool["durationMs"], int if pi_host.declares("durationMs") else type(None))
                # An earlier version of Pi has no event agent_settled (COMPATIBILITY.md).
                settles = pi_host.declares("agent_settled")
                self.assertEqual([row["aborted"] for row in self.host_receipts("agent_settled")], [False] if settles else [])
                self.assertEqual((run["settled"], run["settled_aborted"]), (True, False) if settles else (None, None))

    def test_an_inspection_changes_no_journal(self):
        self.host.install(*WORK[0][:2])
        before = self.journal()
        self.model.answers = [say("I look.", ("eng_sk_inspect", {}), ("eng_sk_recall", dict(text="shim thickness", source=["procedures"])),
                                  ("eng_sk_procedure_find", dict(goal="give the shim thickness"))), say("ok")]
        done = self.host.pi("Which procedures does this project have?")
        replies = {row["tool"]: json.loads(row["text"]) for row in done["calls"]}
        self.assertEqual(list(replies["eng_sk_inspect"]["active"]), ["shim-thickness"])
        self.assertIn("shim-thickness", json.dumps(replies["eng_sk_recall"]["references"]))
        self.assertIn("shim-thickness", [row["id"] for row in replies["eng_sk_procedure_find"]["usable"]])
        self.assertEqual(self.journal(), before)
        sent = pi_host.tools(self.model.seen[0])
        self.assertEqual([name for name in sent if name.startswith("eng_sk_")],
                         [entry["name"] for entry in interface.tool_list()])

    def test_a_task_of_a_killed_process_ends_through_pi(self):
        self.host.install(*WORK[0][:2])
        session = self.host.rpc()
        self.addCleanup(session.close)
        ident = session.session_id()
        self.assertEqual(self.host.prepare(WORK[0][0], "r1", 6, session=ident)[0], 0)
        self.host.end_claim("r1")
        self.model.answers = [say("", ("eng_sk_resume", dict(request_id="r1"))), say("The process ended.")]
        session.send(type="prompt", message="continue")
        session.wait("agent_end")
        self.assertTrue(pi_host.results(session.events)[0]["error"])
        run = self.run_view()["runs"][0]
        self.assertEqual((run["completed"], run["calls"][0]["result"], run["engineering"][0]["verified"]), (True, "refused", False))
        self.assertEqual(self.host.launcher("--session", ident, "recover", "r1")[1]["status"], "INTERRUPTED")
        self.model.answers = [say("", ("eng_sk_resume", dict(request_id="r1"))), say("done")]
        session.send(type="prompt", message="continue")
        session.wait("agent_end", 2)
        session.close()
        self.assertEqual(json.loads(pi_host.results(session.events)[-1]["text"])["result"], {"shim": 3.0})
        self.assertTrue(self.run_view()["runs"][-1]["engineering"][0]["verified"])

    def test_refused_calls(self):
        self.host.install(*WORK[0][:2])
        self.model.answers = [say("", ("eng_sk_execute", dict(request_id="nobody")), ("eng_sk_status", dict(wrong=1)),
                                  ("eng_sk_recall", dict(source=["elsewhere"], text="a")), ("eng_sk_stage", {})), say("ok")]
        before = self.journal()
        done = self.host.pi("--tools", "eng_sk_execute,eng_sk_status,eng_sk_recall", "run it")
        self.assertEqual([row["error"] for row in done["calls"]], [True] * 4)
        self.assertIn("prepared job unavailable", next(row["text"] for row in done["calls"] if row["tool"] == "eng_sk_execute"))
        self.assertEqual(self.journal(), before)
        self.assertEqual(pi_host.tools(self.model.seen[0]), ["eng_sk_execute", "eng_sk_status", "eng_sk_recall"])
        receipts = self.host_receipts("tool_completed")
        self.assertEqual({row["toolName"] for row in receipts}, {"eng_sk_execute", "eng_sk_status", "eng_sk_recall", "eng_sk_stage"})
        self.assertTrue(all(row["isError"] for row in receipts))

    def test_the_command_hook_warns_stops_and_asks(self):
        # The package stands in the disposable project, so the rules of the command hook apply there.
        for name in (pi_host.EXTENSION, *(f"harness/{name}" for name in ("command_hook.py", "command_check.py", "command_rules.json"))):
            (self.host.project / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, self.host.project / name)
        self.host.source = self.host.project

        def push(ident):
            return say("", ("bash", dict(command=f"git push; echo ran-{ident}")))

        self.model.answers = [say("", ("bash", dict(command="git stash; echo ran-0"))), push(1), say("ok")]
        warned, stopped = self.host.pi("go")["calls"]
        self.assertIn("ran-0", warned["text"])
        self.assertIn("WARNING of the command hook, rule `discard`", warned["text"])
        self.assertTrue(stopped["error"])
        self.assertIn("Name this command in your report", stopped["text"])
        for confirm in (True, False):
            with self.subTest(confirm):
                self.model.answers = [push(1), push(2), say("ok")]
                session = self.host.rpc(confirm=confirm)
                session.send(type="prompt", message="go")
                session.wait("agent_end")
                session.close()
                first, second = pi_host.results(session.events)
                self.assertIn("run it once more", first["text"])
                self.assertEqual((first["error"], len(session.asked)), (True, 1))
                self.assertIn("ran-2" if confirm else "The owner refused this command", second["text"])
                self.assertEqual("ran-2" in second["text"], confirm)

    def test_the_context_depends_on_the_prompt(self):
        done = self.host.pi("hello")
        self.assertEqual([row for row in pi_host.texts(self.model.seen[0]) if row[0] == "user"], [("user", "hello")])
        self.assertEqual((done["code"], self.run_view()["runs"][0]["instructions"]), (0, []))
        seen = len(self.model.seen)
        done = self.host.pi("/eng_sk_llm off", "hello again")
        self.assertIn("PREVIEW", done["error"])
        self.assertEqual(len(self.model.seen), seen + 1)
        self.assertNotIn("PREVIEW", json.dumps(self.model.seen[-1]))
        found = self.run_view()
        self.assertEqual((len(found["runs"]), len(found["controls"])), (1, 1))

    def test_a_skill_of_the_project_reaches_the_model(self):
        folder = self.host.project / ".agents/skills/invented-skill"
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: invented-skill\ndescription: Invented skill.\n---\nText.\n")
        # Only the disposable project gets one-run trust on hosts that offer it.
        help_text = subprocess.run([pi_host.PI, "--offline", "--help"], cwd=self.host.project, env=self.host.env,
                                   capture_output=True, text=True, check=True, timeout=30).stdout
        trust = ["--approve"] if "--approve" in help_text else []
        if trust:
            self.host.pi("--no-approve", "hello")
        self.host.pi(*trust, "hello")
        self.host.pi(*trust, "--no-extensions", "--no-skills", "hello")
        expected = [False, True, False] if trust else [True, False]
        self.assertEqual(["invented-skill" in json.dumps(request) for request in self.model.seen], expected)
        self.assertIn("eng_sk_inspect", pi_host.tools(self.model.seen[-1]))

    def test_the_view_names_the_model_of_each_request(self):
        for name in ("synthetic-a", "synthetic-b"):
            self.host.pi("hello", model=name)
            self.assertEqual(self.model.seen[-1]["model"], name)
            self.assertEqual([row["model"] for row in self.run_view()["runs"][0]["models"]], [name])


class TrustTests(PiTests):
    def eng_sk(self, request):
        return [name for name in pi_host.tools(request) if name.startswith("eng_sk_")]

    def test_a_runtime_of_the_project_needs_an_approval_for_each_run(self):
        mark = self.host.bind()
        for words in (["hello"], ["--engineering-trust=false", "hello"]):
            with self.subTest(words):
                done = self.host.pi(*words)
                self.assertIn("--engineering-trust", done["error"])
                self.assertEqual((done["code"], self.eng_sk(self.model.seen[-1]), mark.exists()), (0, [], False))
        for words in (["hello", "--engineering-trust"], ["--engineering-trust=true", "hello"]):
            with self.subTest(words):
                self.host.pi(*words)
                self.assertEqual((self.eng_sk(self.model.seen[-1]), mark.exists()),
                                 ([entry["name"] for entry in interface.tool_list()], True))
                mark.unlink()
        self.host.pi("hello")
        self.assertEqual((self.eng_sk(self.model.seen[-1]), mark.exists()), ([], False))

    def test_a_binding_that_names_the_package_gives_no_approval(self):
        mark = self.host.bind(os.path.relpath(ROOT, self.host.project))
        self.host.pi("hello")
        folder = self.host.project / "below"
        folder.mkdir()
        self.host.project = folder
        self.host.pi("hello")
        self.assertEqual(([self.eng_sk(request) for request in self.model.seen], mark.exists()), ([[], []], False))

    def test_the_extension_of_the_bound_runtime_needs_no_question(self):
        mark = self.host.bind()
        runtime = self.host.project / ".engineering-skills/runtime/invented"
        for name in (pi_host.EXTENSION, "installers/native/launch.py"):
            (runtime / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, runtime / name)
        shutil.copytree(ROOT / "harness", runtime / "harness", ignore=shutil.ignore_patterns("__pycache__", "benchmark"))
        self.host.source = runtime
        ordinary = {
            "eng_sk_inspect", "eng_sk_execute", "eng_sk_status", "eng_sk_recall", "eng_sk_workspace",
            "eng_sk_cancel", "eng_sk_resume", "eng_sk_summary", "eng_sk_procedure_find",
        }
        governed = {
            "eng_sk_project_inventory", "eng_sk_project_impact", "eng_sk_project_graph_trace",
            "eng_sk_project_hook_evidence", "eng_sk_project_roadmap",
        }
        operator_only = {"eng_sk_project_inventory_refresh", "eng_sk_project_roadmap_refresh"}
        for graph_grant in (False, True):
            with self.subTest(graph_grant=graph_grant):
                mark.unlink(missing_ok=True)
                if graph_grant:
                    with patch.dict(os.environ, self.host.env):
                        state = Store(self.host.project)
                        private(state.base)
                        save(state.base / "project-graph-policy.json", encode(dict(version=1, include=["."], exclude=[])))
                session = self.host.rpc(confirm=False)
                try:
                    session.send(type="prompt", message="hello")
                    session.wait("agent_end")
                finally:
                    session.close()
                tools = set(self.eng_sk(self.model.seen[-1]))
                self.assertEqual(session.asked, [])
                self.assertTrue(mark.exists())
                self.assertTrue(operator_only.isdisjoint(tools), tools)
                expected = ordinary | (governed if graph_grant else set())
                self.assertEqual(tools, expected)

    def test_the_question_of_a_session_with_a_user(self):
        mark = self.host.bind()
        for confirm in (False, True):
            with self.subTest(confirm):
                session = self.host.rpc(confirm=confirm)
                session.send(type="prompt", message="hello")
                session.wait("agent_end")
                session.close()
                self.assertEqual((len(session.asked), bool(self.eng_sk(self.model.seen[-1])), mark.exists()), (1, confirm, confirm))

    def writes(self, files):
        return say("", *(("write", dict(path=name, content=text)) for name, text in files.items()))

    def test_a_binding_that_the_model_writes_runs_no_code(self):
        mark, files = self.host.binding()
        for words in ((), ("--engineering-trust",)):
            with self.subTest(words):
                shutil.rmtree(self.host.project / ".engineering-skills", ignore_errors=True)
                self.model.answers = [self.writes(files), say("ok"), say("", ("eng_sk_inspect", {})), say("ok")]
                done = self.host.pi("write it", WORK[0][4], *words)
                self.assertEqual([row["error"] for row in done["calls"]], [False] * 4, done["calls"])
                self.assertFalse(mark.exists())
                self.assertIn("--engineering-trust", done["error"])
                # The package of the start still gives its context and its tools.
                self.assertIn("leave-named-object-unchanged", json.dumps(self.model.seen[-1]))

    def test_a_runtime_that_changes_after_its_approval_does_not_run(self):
        other, files = self.host.binding(mark="other-code-ran")
        module = ".engineering-skills/runtime/invented/harness/later.py"
        for name, change in (("runner", files), ("file of the runtime", {module: "changed = True\n"}),
                             ("other package text", {".engineering-skills/runtime/invented/engineering-package.json": '{"version": "1" }'})):
            with self.subTest(name):
                mark = self.host.bind()
                self.model.answers = [self.writes(change), say("", ("eng_sk_inspect", {})), say("ok"), say("ok")]
                done = self.host.pi("write it", "hello", "--engineering-trust")
                self.assertEqual(done["calls"][-1]["error"], True)
                self.assertIn("changed after its approval", done["calls"][-1]["text"])
                self.assertIn("did not get this call", done["calls"][-1]["text"])
                self.assertEqual(self.run_view()["runs"][0]["calls"][-1]["result"], "refused")
                self.assertIn("context unavailable", done["error"])
                # The service and no prompt hook after the change ran: the start, and the hook of the first prompt.
                self.assertEqual((mark.read_text().count("run"), other.exists()), (2, False))
                mark.unlink()

    def test_an_approval_holds_for_the_same_code_in_a_new_session(self):
        mark, module = self.host.bind(), self.host.project / ".engineering-skills/runtime/invented/later.py"
        session = self.host.rpc(confirm=False, extra=("--engineering-trust",))
        self.addCleanup(session.close)
        seen = []
        for number in range(1, 4):
            session.send(type="prompt", message="hello")
            session.wait("agent_end", number)
            seen.append((len(self.eng_sk(self.model.seen[-1])), len(session.asked)))
            if number == 2:
                module.write_text("changed = True\n")
            session.send(type="new_session")
            session.wait("response", number, command="new_session")
        self.assertEqual(seen, [(9, 0), (9, 0), (0, 1)])
        # Two sessions ran the code: one service and one prompt hook each.
        self.assertEqual(mark.read_text().count("run"), 4)

    def test_an_absent_service_leaves_the_session(self):
        self.host.env["ENGINEERING_SKILLS_PYTHON"] = str(self.host.place / "nothing")
        done = self.host.pi("hello")
        self.assertEqual((done["code"], self.eng_sk(self.model.seen[-1])), (0, []))
        self.assertIn("tools of Engineering Skills are absent", done["error"])
        self.assertIn("context unavailable", done["error"])
        self.host.env["ENGINEERING_SKILLS_PYTHON"] = sys.executable
        self.host.launcher("control", "/eng_sk_mcp disable engineering-actions")
        done = self.host.pi("Review the shim calculation. Do not edit files.")
        self.assertEqual(self.eng_sk(self.model.seen[-1]), [])
        self.assertIn("disabled", done["error"])
        self.assertIn("leave-named-object-unchanged", json.dumps(self.model.seen[-1]))


class StateTests(PiTests):
    def test_a_cut_answer_completes_no_run(self):
        self.host.install(*WORK[0][:2])
        session = self.host.rpc()
        self.addCleanup(session.close)
        self.assertEqual(self.host.prepare(WORK[0][0], "r1", 6, session=session.session_id())[0], 0)
        self.model.answers = [say("", ("eng_sk_execute", dict(request_id="r1"))), say("half an ans", cut=True)]
        session.send(type="prompt", message="run it")
        session.wait("agent_end")
        session.close()
        found = self.run_view()
        run = found["runs"][0]
        self.assertEqual((session.process.returncode, run["completed"], run["stop"], found["session"]["settled"], run["engineering"][0]["verified"]),
                         (0, False, "error", True, True))
        self.model.answers = [say(status=400)]
        self.host.pi("again")
        self.assertEqual((self.run_view()["runs"][0]["completed"], self.run_view()["runs"][0]["cost"]), (False, None))

    def test_a_waiting_prompt_gets_its_own_context(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.model.answers = [say("first", gate=gate), say("second")]
        session = self.host.rpc()
        session.send(type="prompt", message="hello")
        session.wait("agent_start")
        session.send(type="prompt", message=WORK[0][4], streamingBehavior="followUp")
        session.wait("queue_update")
        gate.set()
        session.wait("agent_end")
        session.close()
        self.assertEqual(len(self.model.seen), 2)
        self.assertNotIn("Work instructions", json.dumps(self.model.seen[0]))
        rows = pi_host.texts(self.model.seen[1])
        self.assertEqual(rows[-2][1], WORK[0][4])
        self.assertIn("leave-named-object-unchanged", rows[-1][1])
        entries = [json.loads(line) for line in self.host.files()[-1].read_text().splitlines()]
        receipts = {entry["data"]["event"]: entry["data"] for entry in entries
                    if entry.get("type") == "custom" and entry.get("customType") == "engineering-skills"
                    and entry["data"]["event"] in {"hook_context_received", "hook_context_selected"}}
        self.assertEqual(set(receipts), {"hook_context_received", "hook_context_selected"})
        received, selected = receipts["hook_context_received"], receipts["hook_context_selected"]
        self.assertEqual(received["digest"], selected["digest"])
        self.assertEqual(received["utf8Bytes"], selected["utf8Bytes"])
        self.assertNotIn("content", received)
        found = self.run_view()
        self.assertEqual([(run["completed"], len(run["instructions"])) for run in found["runs"]], [(True, 0), (True, 1)])
        self.assertTrue(found["session"]["settled"])

    def test_equal_prompts_get_one_context_each(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        prompt = WORK[0][4]
        self.model.answers = [say("first", gate=gate)]
        session = self.host.rpc()
        self.addCleanup(session.close)
        session.send(type="prompt", message=prompt)
        session.wait("agent_start")
        for number in (1, 2):
            session.send(type="prompt", message=prompt, streamingBehavior="followUp")
            session.wait("queue_update", number)
        gate.set()
        session.wait("agent_end")
        session.send(type="prompt", message=prompt)
        session.wait("agent_end", 2)
        session.close()
        rows = [text for role, text in pi_host.texts(self.model.seen[-1]) if role == "user"]
        self.assertEqual([text == prompt for text in rows], [True, False] * 4)
        self.assertEqual([len(run["instructions"]) for run in self.run_view()["runs"]], [1] * 4)

    def test_the_view_names_the_requests_of_a_compaction(self):
        self.model.answers = [*[say("word " * 3000)] * 2, say("word " * 30000)]
        session = self.host.rpc()
        self.addCleanup(session.close)
        for number in range(1, 4):
            session.send(type="prompt", message="hello " + "text " * 2000)
            session.wait("agent_end", number)
        before = len(self.model.seen)
        session.send(type="compact")
        session.wait("compaction_end")
        session.close()
        self.assertGreater(len(self.model.seen), before)
        found = self.run_view()
        self.assertEqual(sum(row["requests"] for run in found["runs"] for row in run["models"]), before)
        self.assertEqual(len(found["gaps"]), 1)
        self.assertIn("compaction 1 time.", found["gaps"][0])

    def test_a_waiting_prompt_that_never_ran(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        self.model.answers = [say("one"), say("two", gate=gate)]
        session = self.host.rpc()
        session.send(type="prompt", message="first")
        session.wait("agent_end")
        session.send(type="prompt", message="second")
        session.wait("agent_start", 2)
        session.send(type="prompt", message="third", streamingBehavior="followUp")
        session.wait("queue_update")
        session.close()
        found = self.run_view()
        self.assertEqual([(run["queued"], run["completed"]) for run in found["runs"]], [(True, True), (True, False), (True, False)])
        self.assertFalse(found["session"]["settled"])

    def test_a_stopped_call_reaches_the_journal(self):
        spec, script = WORK[0][:2]
        self.host.install(spec, script + "import time\ntime.sleep(4)\n")
        session = self.host.rpc()
        self.addCleanup(session.close)
        ident = session.session_id()
        self.assertEqual(self.host.prepare(spec, "r1", 6, session=ident)[0], 0)
        self.model.answers = [say("", ("eng_sk_execute", dict(request_id="r1")))]
        session.send(type="prompt", message="run it")
        session.wait("tool_execution_start")
        deadline = time.monotonic() + 30
        while json.loads(self.journal())["jobs"]["r1"]["status"] == "PENDING":
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        session.send(type="abort")
        session.wait("agent_end")
        session.close()
        run = self.run_view()["runs"][0]
        # Pi can record an abort as an error. Verify its cause and preserve the host's actual stop reason.
        messages = [json.loads(line).get("message", {}) for line in self.host.files()[-1].read_text().splitlines()]
        last = next(message for message in reversed(messages) if message.get("role") == "assistant")
        if last["stopReason"] == "error":
            self.assertEqual(last["errorMessage"], "This operation was aborted")
        else:
            self.assertEqual(last["stopReason"], "aborted")
        self.assertEqual((run["completed"], run["stop"], run["calls"][0]["result"], run["engineering"][0]["verified"]),
                         (False, last["stopReason"], "interrupted", False))
        end = time.monotonic() + 60
        while self.host.launcher("--session", ident, "status", "r1")[1]["status"] != "VERIFIED":
            self.assertLess(time.monotonic(), end)
            time.sleep(0.3)
        self.assertTrue(self.run_view()["runs"][0]["engineering"][0]["verified"])
        self.assertEqual(len(self.model.seen), 1)

    def test_a_service_that_ends_during_a_call_leaves_the_effect_unknown(self):
        self.host.install(*WORK[0][:2])
        # The first service ends at its first tool call. The next one is the real one.
        broken = self.host.place / "broken.py"
        broken.write_text(f"""import os, sys
mark = {str(self.host.place / 'ended')!r}
if sys.argv[-1] not in ("actions", "mcp") or os.path.exists(mark):
    os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
import subprocess
child = subprocess.Popen([{sys.executable!r}, *sys.argv[1:]], stdin=subprocess.PIPE, text=True)
for line in sys.stdin:
    if "tools/call" in line:
        open(mark, "w").close()
        child.stdin.close()
        child.wait()
        sys.exit(3)
    child.stdin.write(line)
    child.stdin.flush()
""")
        program = self.host.place / "python-that-ends"
        program.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{broken}" "$@"\n')
        program.chmod(0o700)
        self.host.env["ENGINEERING_SKILLS_PYTHON"] = str(program)
        self.model.answers = [say("", ("eng_sk_execute", dict(request_id="r1"))), say("", ("eng_sk_status", dict(request_id="r1"))), say("ok")]
        session = self.host.rpc()
        self.addCleanup(session.close)
        self.assertEqual(self.host.prepare(WORK[0][0], "r1", 6, session=session.session_id())[0], 0)
        session.send(type="prompt", message="run it")
        session.wait("agent_end")
        session.close()
        first, second = pi_host.results(session.events)
        self.assertEqual([first["error"], second["error"]], [True, False])
        self.assertIn("effect of this call is unknown", first["text"])
        self.assertEqual(json.loads(second["text"])["status"], "PENDING")
        run = self.run_view()["runs"][0]
        self.assertEqual([call["result"] for call in run["calls"]], ["interrupted", "returned"])
        self.assertEqual(run["engineering"], [dict(request_id="r1", status="PENDING", verified=False)])


del PiTests
if __name__ == "__main__":
    unittest.main()

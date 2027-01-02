"""One contract of each operation governs the terminal, the action service and a library call."""

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import action_mcp, capabilities, cli, commands, interface, operations, procedure
from harness.state import Store

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = """
import json, sys
sys.path.insert(0, sys.argv[1])
from harness import interface
from harness.state import Store
print(json.dumps(interface.call(Store(), *json.load(sys.stdin))))
"""
# Operation, role, input, unit, result, unit of the result, factor, goal.
WORK = (
    ("queue-delay", "software-engineer", "retries", "ms", "delay", "ms", 3, "Give the delay of a message queue after its retries"),
    ("washer-stack", "mechanical-engineer", "clearance", "mm", "stack", "mm", 2, "Give the washer stack for a measured clearance"),
    ("fuse-heat", "electrical-engineer", "current", "mA", "heat", "mV", 5, "Give the heat value of a fuse from its current"),
)


def read(value):
    """Return a value in the form that a reader of the JSON text gets."""
    return json.loads(json.dumps(value))


class Host(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        place = Path(folder.name).resolve()
        self.project = place / "project"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / "state"),
                                 XDG_CONFIG_HOME=str(place / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        self.store = Store(self.project)
        self.journal = self.store.base / "state.json"
        evidence = patch.object(operations, "evidence", return_value={})
        evidence.start()
        self.addCleanup(evidence.stop)

    def call(self, name, **given):
        return interface.call(self.store, name, given)

    def refused(self, name, *, store=None, **given):
        with self.assertRaises(ValueError) as caught:
            interface.call(store or self.store, name, given)
        return str(caught.exception)

    def install(self, work):
        operation, role, source, unit, result, result_unit, factor, goal = work
        script = self.project / f"{operation}.py"
        script.write_text(f'import json, sys\nvalue = json.load(open(sys.argv[1]))["{source}"]\n'
                          f'print(json.dumps({{"{result}": {factor} * value["value"]}}))\n')
        staged = self.call("stage", data=dict(
            operation=operation, role=role, entry=script.name, dependencies=[], term=operation, source=f"Invented note for {operation}",
            owner="author", conditions={}, checks=[result],
            cases=[dict(input={source: dict(value=2, unit=unit)}, expected={result: 2 * factor})],
            definition=dict(goal=goal, effects=[], inputs=[dict(name=source, type="number", unit=unit)],
                            outputs=[dict(name=result, type="number", unit=result_unit)], interface=dict(revision=1, supports=[1]))))
        self.call("activate", operation=operation, revision=staged["revision"], reviewer="reviewer")
        return staged["revision"]

    def request(self, work, ident, value=4):
        return dict(request_id=ident, conditions={}, input={work[2]: dict(value=value, unit=work[3])})

    def end_claim(self, ident):
        with self.store.transaction() as state:
            state["jobs"][ident].update(status="CLAIMED", claim="invented", runner_process=dict(pid=999999))

    def terminal(self, *words, data=None):
        out, error = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(json.dumps(data))), patch("sys.stdout", out), patch("sys.stderr", error):
            code = cli.main(list(words))
        return code, json.loads(out.getvalue() or error.getvalue().splitlines()[-1])

    def procedure(self, *words, data=None):
        """Run eng_sk_procedure in this process."""
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        import eng_sk_procedure

        out, error = io.StringIO(), io.StringIO()
        with (patch("sys.argv", ["eng_sk_procedure", *words]), patch("sys.stdin", io.StringIO(json.dumps(data))),
              patch("sys.stdout", out), patch("sys.stderr", error)):
            code = eng_sk_procedure.main()
        return code, json.loads(out.getvalue() or error.getvalue())

    def service(self, *calls, method="tools/call"):
        lines = [dict(id=0, method="initialize"), dict(method="notifications/initialized")]
        lines += [dict(id=number, method=method, params=dict(name=name, arguments=given)) for number, (name, given) in enumerate(calls, 1)]
        out = io.StringIO()
        with patch("sys.stdin", io.StringIO("".join(json.dumps(dict(line, jsonrpc="2.0")) + "\n" for line in lines))), patch("sys.stdout", out):
            action_mcp.serve(self.store)
        return [json.loads(line) for line in out.getvalue().splitlines()][1:]

    def message(self, name, given):
        return self.service((name, given))[0]["error"]["message"]


class SameOperationTests(Host):
    def test_delegate_builder_modes_and_malformed_worker_claims(self):
        prepare = dict(request="Audit the fixture.", task="Audit the fixture.", outputs=["report.md"])
        code, ready = self.terminal("delegate", data=prepare)
        self.assertEqual(code, 0)
        assignment = ready["assignment"]
        data = dict(assignment=assignment)
        code, built = self.terminal("delegate", "--build-return", data=data)
        self.assertEqual((code, built["status"]), (0, "BUILT"))
        self.assertEqual(built, self.call("delegate", build_return=True, data=data))
        self.assertTrue(all(row["code"] == "missing_decision" for row in built["diagnostics"]))
        self.assertEqual(self.refused("delegate", check=True, build_return=True, data=data),
                         "Select either --build-return or --check for delegate.")
        with self.assertRaises(SystemExit) as conflict, patch("sys.stderr", io.StringIO()) as errors:
            cli.main(["delegate", "--build-return", "--check"])
        self.assertEqual(conflict.exception.code, 2)
        self.assertIn("not allowed with argument", errors.getvalue())
        obligation = assignment["work"]["obligations"][0]["id"]
        for patch_data, field in (
            (dict(read=[]), "result.read"),
            (dict(return_version="1"), "unknown or unadvertised return version"),
            (dict(trusted_assignment_digest=assignment["digest"]), "delegate --build-return"),
            *((dict(obligations=[dict(id=obligation, state="used", evidence=evidence)]), "result.obligations.evidence")
              for evidence in ("report.md", False, None, {}, 0)),
        ):
            with self.subTest(patch_data=patch_data):
                code, malformed = self.terminal("delegate", "--build-return", data=dict(data, **patch_data))
                self.assertEqual((code, malformed["status"]), (2, "BLOCKED"))
                self.assertIn(field, malformed["reason"])

    def test_three_disciplines_give_one_object_on_three_interfaces(self):
        for work in WORK:
            with self.subTest(work[0]):
                self.install(work)
                data = self.request(work, work[0])
                code, ran = self.terminal("execute", work[0], data=data)
                self.assertEqual((code, ran["result"]), (0, {work[4]: 4 * work[6]}))
                code, terminal = self.terminal("status", work[0])
                service = self.service(("eng_sk_status", dict(request_id=work[0])))[0]["result"]
                library = self.call("status", request_id=work[0])
                self.assertEqual(terminal, service["structuredContent"])
                self.assertEqual(terminal, read(library))
                self.assertEqual((code, service["isError"], interface.failed("status", library)), (0, False, False))
                code, compact = self.terminal("summary", work[0])
                self.assertEqual(compact, self.service(("eng_sk_summary", dict(request_id=work[0])))[0]["result"]["structuredContent"])
                self.assertEqual((code, compact), (0, read(self.call("summary", request_id=work[0]))))
                again = self.call("execute", operation=work[0], data=data)
                self.assertEqual((again["output_digest"], again["claim"]), (terminal["output_digest"], terminal["claim"]))

    def test_fresh_processes_give_one_object(self):
        work = WORK[1]
        self.install(work)
        self.call("prepare", operation=work[0], data=self.request(work, "fresh"))

        def start(*words, text=""):
            return subprocess.run([sys.executable, "-B", *words], cwd=self.project, input=text, capture_output=True, text=True, timeout=60)

        ran = json.loads(start("-c", LIBRARY, str(ROOT), text=json.dumps(["execute", dict(request_id="fresh")])).stdout)
        self.assertEqual(ran["status"], "VERIFIED")
        terminal = json.loads(start(str(ROOT / "scripts/eng_sk.py"), "status", "fresh").stdout)
        library = json.loads(start("-c", LIBRARY, str(ROOT), text=json.dumps(["status", dict(request_id="fresh")])).stdout)
        self.assertEqual(terminal, library)

    def test_a_goal_without_a_name_leads_to_the_exact_call(self):
        for work in WORK:
            self.install(work)
        for work in WORK:
            with self.subTest(work[0]):
                rows = self.call("recall", text=work[7], source=["procedures"])["references"]
                self.assertIn(work[0], [row["reference"]["id"] for row in rows])
                row = next(row for row in rows if row["reference"]["id"] == work[0])
                self.assertEqual((row["source"], row["procedure_source"]), ("procedures", f"Invented note for {work[0]}"))
                found = self.call("procedure.find", goal=work[7])
                self.assertIn(work[0], [row["id"] for row in found["usable"]])
                exact = self.call("execute", operation=work[0], data=self.request(work, "goal-" + work[0]))
                self.assertEqual(exact["status"], "VERIFIED")

    def test_a_registered_entry_point_runs_from_a_program(self):
        code, terminal = self.terminal("execute", "status", data=dict(request_id="view", input={}))
        library = self.call("execute", operation="status", data=dict(request_id="view", input={}))
        self.assertEqual((code, terminal), (0, read(library)))
        self.assertIn("restrictions", library)

    def test_a_task_detail_is_equal_at_the_service(self):
        self.install(WORK[0])
        self.call("execute", operation=WORK[0][0], data=self.request(WORK[0], "detail"))
        for detail in ("task", "decisions", "record"):
            with self.subTest(detail):
                service = self.service(("eng_sk_status", dict(request_id="detail", detail=detail)))[0]["result"]["structuredContent"]
                self.assertEqual(service, self.terminal("status", "detail", "--detail", detail)[1])
        self.assertEqual(self.message("eng_sk_status", dict(request_id="detail", since="1:x")), "use --detail task")

    def test_the_compact_reply_of_a_run_is_the_summary(self):
        self.install(WORK[2])
        compact = self.call("execute", operation=WORK[2][0], data=self.request(WORK[2], "short"), response_mode="compact")
        self.assertEqual(compact["local_reference"]["request_id"], "short")
        self.assertEqual(compact.keys(), self.call("summary", request_id="short").keys())


class ProcedureCommandTests(Host):
    def test_the_success_signal_is_equal_at_the_terminal_and_in_the_library(self):
        for work in WORK[:2]:
            self.install(work)
        name = WORK[0][0]
        self.call("execute", operation=name, data=self.request(WORK[0], "good"))
        self.assertEqual(self.call("execute", operation="unknown-op", data=dict(request_id="blocked", input={}))["status"], "BLOCKED")
        self.call("prepare", operation=name, data=self.request(WORK[0], "ended"))
        self.end_claim("ended")
        search = self.call("procedure.find", goal=WORK[0][7])["search"]
        for action, given, words in (
            ("inspect", dict(request_id="good"), ["good"]),
            ("inspect", dict(request_id="blocked"), ["blocked"]),
            ("inspect", dict(request_id="ended"), ["ended"]),
            ("catalogue", dict(limit=1), ["--limit", "1"]),
            ("show", dict(id=name), [name]),
            ("find", dict(goal="zebra"), ["zebra"]),
            ("find", dict(search=search), ["--search", search]),
            ("searches", {}, []),
            ("choose", dict(search=search, id=name, reason="fits"), [search, name, "--reason", "fits"]),
        ):
            with self.subTest(action, given=given):
                reply = self.call("procedure." + action, **given)
                code, terminal = self.procedure(action, *words)
                self.assertEqual((code, interface.failed("procedure." + action, reply)), (0, False))
                self.assertEqual(terminal.get("status"), reply.get("status"))
        self.assertEqual(self.procedure("inspect", "blocked")[1]["status"], "BLOCKED")
        code, reply = self.procedure("inspect", "nobody")
        self.assertEqual((code, reply["reason"]), (2, self.refused("procedure.inspect", request_id="nobody")))

    def test_each_count_accepts_all_and_a_number(self):
        for work in WORK:
            self.install(work)
        given = {"procedure.catalogue": ({}, [], "procedures"), "procedure.find": (dict(goal="delay"), ["delay"], "candidates")}
        counts = {name for name, row in interface.known().items() if name.startswith("procedure.")
                  and any(item.get("type") == "count" for item in row["inputs"])}
        self.assertEqual(counts, given.keys())
        for name, (inputs, words, rows) in given.items():
            for limit in ("all", 2):
                with self.subTest(name, limit=limit):
                    reply = self.call(name, limit=limit, **inputs)
                    self.assertEqual(len(reply[rows]), reply["total"] if limit == "all" else 2)
                    code, terminal = self.procedure(name.partition(".")[2], *words, "--limit", str(limit))
                    self.assertEqual((code, terminal[rows], terminal["next"]), (0, read(reply[rows]), reply["next"]))
            for limit in (0, -1, "x", 1.5, True):
                self.assertEqual(self.refused(name, limit=limit, **inputs), "limit must be a positive number or all")
        self.assertEqual(self.procedure("catalogue", "--limit", "0")[0], 2)
        with self.assertRaises(SystemExit), patch("sys.stderr", io.StringIO()):
            self.procedure("catalogue", "--limit", "x")

    def test_a_search_names_its_two_forms(self):
        self.install(WORK[0])
        search = self.call("procedure.find", goal="delay")["search"]
        expected = "give a goal or --search"
        self.assertEqual(interface.contract("procedure.find")["operations"][0]["one_of"], [["goal"], ["search"]])
        for given, words, data in (({}, [], None), (dict(goal="a", search=search), ["a", "--search", search], None),
                                   (dict(input={}), ["-"], dict(input={}))):
            with self.subTest(given):
                self.assertEqual(self.refused("procedure.find", **given), expected)
                code, reply = self.procedure("find", *words, data=data)
                self.assertEqual((code, reply["reason"]), (2, expected))
        self.assertEqual(self.refused("procedure.find", goal=" "), "goal: expected text")
        self.assertEqual(self.call("procedure.find", search=search)["search"], search)

    def test_the_recall_withholds_a_private_text_of_the_author_only(self):
        revision = self.install(WORK[0])

        def stated(**texts):
            with self.store.transaction() as state:
                state["stages"][revision]["contract"].update(texts)
            rows = self.call("recall", text=WORK[0][0], source=["procedures"], limit="all")["references"]
            return next(row for row in rows if row["reference"]["id"] == WORK[0][0])

        for source in ("/Users/somebody/private/note.md", "/opt/plant/note.md", "C:\\Users\\x\\note.txt", "password: hunter2", "../other/note.md"):
            with self.subTest(source):
                row = stated(source=source)
                self.assertNotIn("procedure_source", row)
                self.assertNotIn(source, json.dumps(row, ensure_ascii=False))
                self.assertEqual((row["withheld"]["fields"], row["owner"], row["entry"]), (["procedure_source"], "author", "queue-delay.py"))
                self.assertIn(f"show {WORK[0][0]} --revision {revision}", row["withheld"]["read"])
        for source in ("Handbook, chapter 5", "docs/note.md", "https://example.org/a/note", "手順書 5", "Ratio 3/4"):
            with self.subTest(source):
                row = stated(source=source)
                self.assertEqual(row["procedure_source"], source)
                self.assertNotIn("withheld", row)
        for source in (None, ""):
            row = stated(source=source)
            self.assertFalse({"procedure_source", "withheld"} & row.keys())
        self.assertEqual(stated(source="Handbook", owner="password: hunter2")["withheld"]["fields"], ["owner"])
        row = stated(owner="author", entry="token_count.py")
        self.assertEqual((row["entry"], row["procedure_source"]), ("token_count.py", "Handbook"))
        self.assertNotIn("withheld", row)


class SearchToolTests(Host):
    def tool(self, name, **given):
        reply = self.service((name, given))[0]
        return reply["result"]["structuredContent"] if "result" in reply else reply["error"]["message"]

    def test_the_tools_find_the_work_of_three_disciplines_without_a_write(self):
        for work in WORK:
            self.install(work)
            self.call("execute", operation=work[0], data=self.request(work, work[0]))
        before = self.journal.read_bytes()
        for work in WORK:
            with self.subTest(work[0]):
                found = self.tool("eng_sk_recall", text=work[7], source=["tasks", "procedures"])
                shown = self.terminal("recall", work[7], "--source", "tasks", "--source", "procedures")[1]
                # No task matches. Each interface names its own call that lists every task, and the rest is equal.
                self.assertEqual([row["searched"].pop("every_task") for row in (found, shown)],
                                 ["eng_sk_recall without a text", "eng_sk recall"])
                self.assertEqual(found, shown)
                self.assertIn(work[0], json.dumps(found["references"]))
                found = self.tool("eng_sk_procedure_find", goal=work[7])
                self.assertEqual((found["status"], found["search"], found["selection"]), ("FOUND", None, None))
                self.assertIn(work[0], [row["id"] for row in found["usable"]])
        self.assertEqual(self.journal.read_bytes(), before)
        stored = self.procedure("find", WORK[0][7])[1]
        self.assertNotEqual(self.journal.read_bytes(), before)
        same = self.tool("eng_sk_procedure_find", goal=WORK[0][7])
        self.assertEqual({**same, "candidates": 0}, {**stored, "candidates": 0})
        self.assertEqual(self.tool("eng_sk_procedure_find", search=stored["search"])["search"], stored["search"])
        # A stored search gives the terminal its command and the tool its next call.
        self.assertTrue(self.procedure("find", "--search", stored["search"], "--limit", "1")[1]["next"].startswith("eng_sk_procedure find "))
        for given in (dict(goal=WORK[0][7]), dict(search=stored["search"])):
            self.pages("eng_sk_procedure_find", dict(given, limit=1), "candidates", stored["candidates"])

    def pages(self, tool, given, field, expected):
        """Follow `next` to the last page and compare the rows. Return the inputs of the last page."""
        rows = []
        while True:
            page = self.tool(tool, **given)
            rows += page[field]
            if page["next"] is None:
                break
            name, _, more = page["next"].partition(" with the same inputs and ")
            self.assertEqual(name, tool)
            given.update(json.loads(more))
        self.assertEqual(rows, expected)
        self.assertIn("after", given)
        return given

    def test_the_pages_of_a_recall(self):
        for number in range(5):
            (self.project / f"note-{number}.md").write_text(f"# Shim note {number}\nThe shim thickness {number} holds.\n")
        words = dict(text="shim thickness", source=["documents"])
        whole = self.tool("eng_sk_recall", **words)
        self.assertGreater(whole["total"], 2)
        given = self.pages("eng_sk_recall", dict(words, limit=2), "references", whole["references"])
        self.assertTrue(self.terminal("recall", words["text"], "--source", "documents", "--limit", "2")[1]["next"].startswith("eng_sk recall "))
        (self.project / "note-9.md").write_text("# Shim note 9\nThe shim thickness 9 holds.\n")
        late = self.tool("eng_sk_recall", **given)
        self.assertEqual((late["status"], late["next"]), ("UNKNOWN", "eng_sk_recall without the cursor"))
        long = self.tool("eng_sk_recall", text="shim thickness " * 1000, source=["documents"], limit=2)
        self.assertNotIn("next_input", long)

    def test_the_pages_of_a_search_without_a_record(self):
        for work in WORK:
            self.install(work)
        whole = self.tool("eng_sk_procedure_find", goal="delay of a queue")
        given = self.pages("eng_sk_procedure_find", dict(goal="delay of a queue", limit=2), "candidates", whole["candidates"])
        self.install(("late-one", *WORK[0][1:]))
        self.assertIn("eng_sk_procedure_find without the cursor", self.tool("eng_sk_procedure_find", **given))

    def test_the_refusals_of_the_search_tools(self):
        self.install(WORK[0])
        for tool, given, expected in (
            ("eng_sk_recall", dict(text=" "), "supply the text of the request"), ("eng_sk_recall", dict(text="a", source=["x"]), "unknown source"),
            ("eng_sk_recall", dict(text="a", limit=0), "limit must be a positive number or all"),
            ("eng_sk_procedure_find", {}, "give a goal or --search"), ("eng_sk_procedure_find", dict(search="absent"), "unknown search absent"),
            ("eng_sk_procedure_find", dict(goal="a", after="x"), "expected the cursor")):
            with self.subTest(given):
                self.assertIn(expected, self.tool(tool, **given))
        self.call("control", command="/eng_sk_harness off")
        self.assertEqual([self.tool("eng_sk_recall", text="a"), self.tool("eng_sk_procedure_find", goal="a")], ["harness off"] * 2)


class RefusalTests(Host):
    def test_an_ended_claim_gives_one_failure_signal(self):
        self.install(WORK[0])
        self.call("prepare", operation=WORK[0][0], data=self.request(WORK[0], "ended"))
        self.end_claim("ended")
        for name, tool in (("status", "eng_sk_status"), ("summary", "eng_sk_summary"), ("resume", "eng_sk_resume")):
            with self.subTest(name):
                self.assertEqual(self.terminal(name, "ended")[0], 1)
                self.assertTrue(self.service((tool, dict(request_id="ended")))[0]["result"]["isError"])
                self.assertTrue(interface.failed(name, self.call(name, request_id="ended")))

    def test_an_operation_without_a_tool_gives_its_reason(self):
        for name, row in interface.known().items():
            stated = row["interfaces"]["action_service"]
            if "absent" in stated:
                with self.subTest(name):
                    message = self.message("eng_sk_" + name, {})
                    self.assertIn(stated["absent"], message)
                    self.assertIn(row["interfaces"]["terminal"]["command"], message)
        self.assertIn("eng_sk stage-check", self.message("eng_sk_stage_check", {}))
        for name in ("eng_sk_nonsense", "recall", None, ["eng_sk_status"]):
            self.assertEqual(self.message(name, {}), "unknown operation")

    def test_a_wrong_input_names_the_input(self):
        for given, expected in (({}, "missing input request_id"), (dict(request_id=None), "missing input request_id"),
                                (dict(request_id=5), "request_id: expected text"), (dict(request_id=["a"]), "request_id: expected text"),
                                (dict(request_id="a", colour="red"), "unexpected input 'colour'"), ([], "expected an object")):
            with self.subTest(given):
                self.assertIn(expected, self.message("eng_sk_status", given))
        self.assertIn("unknown response mode", self.message("eng_sk_execute", dict(request_id="a", response_mode="brief")))
        self.assertIn("operator prepares the request", self.message("eng_sk_execute", dict(request_id="a", operation="b")))
        message = self.message("eng_sk_status", dict(zzz=1, detail="x"))
        for part in ("missing input request_id", "'zzz'", "unknown detail"):
            self.assertIn(part, message)

    def test_a_text_that_a_refusal_cannot_show_hides_no_other_name(self):
        message = self.message("eng_sk_status", {"/etc/passwd": 1, "token": 2, "x" * 500: 3})
        self.assertIn("missing input request_id", message)
        self.assertNotIn("passwd", message)
        self.assertLess(len(message), 300)

    def test_the_library_gives_the_reason_of_the_terminal(self):
        self.install(WORK[0])
        name = WORK[0][0]
        for words, call, data in (
            (("status", "nobody"), ("status", dict(request_id="nobody")), None),
            (("execute", name), ("execute", dict(operation=name)), dict(input={})),
            (("prepare", name), ("prepare", dict(operation=name)), dict(request_id="a", input={}, more=1)),
            (("reconcile",), ("reconcile", {}), dict(receipt="r")),
            (("stage-check",), ("stage-check", {}), dict(request_id="a")),
        ):
            with self.subTest(words):
                code, reply = self.terminal(*words, data=data)
                given = dict(call[1], **({} if data is None else {"data": data}))
                self.assertEqual((code, reply["reason"]), (2, self.refused(call[0], **given)))

    def test_another_session_gets_no_record(self):
        self.install(WORK[1])
        self.call("prepare", operation=WORK[1][0], data=self.request(WORK[1], "mine"))
        other = Store(self.project, session="other")
        for name in ("status", "summary", "resume", "cancel", "recover", "execute"):
            self.assertEqual(self.refused(name, store=other, request_id="mine"), "different session")

    def test_the_harness_off_refuses_each_operation_that_states_it(self):
        revision = self.install(WORK[0])
        name = WORK[0][0]
        search = self.call("procedure.find", goal=WORK[0][7])["search"]
        self.call("prepare", operation=name, data=self.request(WORK[0], "wait"))
        self.call("execute", operation="unknown-op", data=dict(request_id="blocked", input={}))
        reader = patch.object(procedure, "cad_package", return_value=({"shaft": {}}, None, "a", "b"))
        reader.start()
        self.addCleanup(reader.stop)
        given = {
            "workflow-usage": {}, "workflow-feedback": dict(goal_id="goal", request_id="wait"),
            "stage": dict(data={}), "report": dict(data=dict(sections=[])), "plan": dict(data={}),
            "evaluate": dict(resource="a", revision=1, snapshot="b", scope="c", data=dict(facts={})), "route": dict(role="mechanical-engineer"),
            "dispatch": dict(data=dict(request_id="m", task="t", input={})), "activate": dict(operation=name, revision=revision, reviewer="r"),
            "rollback": dict(operation=name, previous=revision, reviewer="r", to_inactive=True),
            "prepare": dict(operation=name, data=self.request(WORK[0], "new")), "execute": dict(request_id="wait"), "recall": dict(text="queue"),
            "record": dict(data={}), "delegate": dict(data=dict(request="Audit the queue.", task="Read it.")),
            "procedure.inspect": dict(request_id="wait"), "procedure.find": dict(goal="queue"), "procedure.searches": {},
            "procedure.choose": dict(search=search, id=name, reason="r"), "procedure.stage": dict(request_id="blocked", data={}),
            "resume": dict(request_id="wait"), "stage-cad": dict(operation="cad-shaft", manifest="package.json"),
        }
        self.assertEqual(self.call("control", command="/eng_sk_harness off")["policy"]["harness"], False)
        stating = {key for key, row in interface.known().items() if any(item["reason"] == "harness off" for item in row["refusals"])}
        needing = {key for key, row in interface.known().items() if "The harness must be on" in row["authorization"]}
        self.assertEqual((stating, needing), (given.keys(), given.keys()))
        for key, value in given.items():
            with self.subTest(key):
                self.assertIn("harness off", self.refused(key, **value))
        for key, value in (("contract", {}), ("inspect", {}), ("status", dict(request_id="wait")), ("procedure.catalogue", {})):
            self.assertFalse(interface.failed(key, self.call(key, **value)))

    def test_a_disabled_service_runs_nothing(self):
        self.call("control", command="/eng_sk_mcp disable engineering-actions")
        self.assertEqual(self.message("eng_sk_inspect", {}), "engineering-actions MCP is disabled")
        self.assertEqual(self.service(("", {}), method="tools/list")[0]["result"]["tools"], [])

    def test_a_program_records_no_owner_decision(self):
        record = dict(action="goal", event_id="e1")
        with patch.object(operations, "record_conflict_decision") as apply:
            for side in interface.SIDES[::2]:
                with self.assertRaisesRegex(ValueError, "interactive terminal"):
                    interface.call(self.store, "decide", dict(data=record), side=side)
        apply.assert_not_called()

    def test_an_operation_outside_the_library_gives_its_reason(self):
        for name in ("menu", "hook", "mcp", "benchmark", "kb-stats", "pi.view"):
            self.assertIn(interface.known()[name]["interfaces"]["library"]["absent"], self.refused(name))
        self.assertIn("eng_sk contract", self.refused("nonsense"))

    def test_execute_needs_one_complete_form(self):
        for given in ({}, dict(operation="a"), dict(data={}), dict(operation="a", request_id="b"),
                      dict(operation="a", data={}, request_id="b")):
            self.assertIn("give operation and data, or request_id", self.refused("execute", **given))
        self.assertIn("give case, or data", self.refused("plan"))
        self.assertIn("give only one of since, reference",
                      self.refused("status", request_id="a", since="1", reference=["a", "b", "c", "d"], detail="task"))
        self.assertEqual(self.refused("recall", text="a", limit=0), "limit must be a positive number or all")
        self.assertIn("reference: expected 4 texts", self.refused("status", request_id="a", reference=["a"]))


class ContractTests(Host):
    def test_the_command_reads_no_project_and_creates_no_file(self):
        code, reply = self.terminal("contract")
        self.assertEqual((code, reply["status"], reply["version"], reply["total"]), (0, "FOUND", 1, len(reply["operations"])))
        self.assertEqual(reply, interface.contract())
        self.assertFalse(self.store.base.exists())
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertNotIn("journal", self.terminal("contract", "contract")[1]["operations"][0]["reads"])

    def test_ordinary_receipt_names_the_loaded_contract_for_legacy_and_current_hosts(self):
        expected = self.terminal("contract", "recall")[1]["runtime"]
        self.assertEqual(expected["project_binding"], "unbound")
        self.assertTrue(expected["contract_current"])
        for version in ("2024-11-05", "2025-03-26", "2025-06-18"):
            request = dict(jsonrpc="2.0", id=0, method="initialize", params=dict(protocolVersion=version))
            out = io.StringIO()
            with patch("sys.stdin", io.StringIO(json.dumps(request) + "\n")), patch("sys.stdout", out):
                action_mcp.serve(self.store)
            result = json.loads(out.getvalue())["result"]
            self.assertEqual(result["protocolVersion"], version)
            self.assertEqual(result["capabilities"]["experimental"]["engineering_skills"], expected)
            self.assertNotIn(str(self.project), json.dumps(result))
        self.assertFalse(self.journal.exists())

    def test_bound_terminal_contract_names_its_schema_pin_without_opening_a_journal(self):
        runtime = self.project / ".engineering-skills" / "runtime" / "bound"
        runtime.mkdir(parents=True)
        (runtime / "engineering-package.json").write_bytes((ROOT / "engineering-package.json").read_bytes())
        observed = interface.runtime_contract()
        binding = runtime.parents[1] / "binding.json"
        helper = binding.with_name("run.py")
        helper.write_text("# Dummy helper for the read-only receipt fixture\n")
        binding.write_text(json.dumps(dict(scope="project", code_binding_version=1,
                                          runtime_helper_sha256=interface.digest(helper.read_bytes()),
                                          runtime_path=runtime.relative_to(self.project).as_posix(),
                                          package_version=observed["package_version"],
                                          code_sha256={"contracts/engineering-commands.json": observed["contract_digest"]})))
        with (patch.object(interface, "ROOT", runtime),
              patch.dict(os.environ, ENGINEERING_SKILLS_BINDING=str(binding), ENGINEERING_SKILLS_RUNTIME=str(runtime)),
              patch.object(cli, "Store", side_effect=AssertionError("contract must not open the store"))):
            code, reply = self.terminal("contract", "recall")
        self.assertEqual((code, reply["runtime"]["project_binding"]), (0, "contract_pinned"))
        self.assertFalse(self.journal.exists())

    def test_default_and_explicit_inventory_versions_share_the_same_contract(self):
        version = interface.tool_schema("project-inventory")["properties"]["operation_version"]
        self.assertEqual((version["default"], version["enum"]), ("1", ["1"]))
        given = dict(mode="coherence", command="plan")
        implicit = interface.inputs("project-inventory", given, "terminal")
        explicit = interface.inputs("project-inventory", dict(given, operation_version="1"), "action_service")
        self.assertEqual(implicit, explicit)
        self.assertEqual(implicit["operation_version"], "1")
        self.assertIn("unknown operation version", self.refused("project-inventory", operation_version="2"))

    def test_contract_drift_holds_effects_and_keeps_independent_reads(self):
        loaded = interface._catalogue_source()
        current = self.project / "commands.json"
        current.write_bytes(loaded + b"\n")
        with patch.object(commands, "PATH", current):
            observed = interface.runtime_contract(self.store)
            self.assertFalse(observed["contract_current"])
            self.assertEqual(observed["project_binding"], "unbound")
            with patch.object(interface, "call", wraps=interface.call) as call:
                dispatched, answer = self.service(("eng_sk_execute", dict(request_id="already-prepared")),
                                                  ("eng_sk_inspect", {}))
                self.assertIn("loaded action contract differs", dispatched["error"]["message"])
                self.assertEqual(call.call_args_list[0].args[1], "inspect")
                self.assertEqual(call.call_count, 1)
                self.assertIn("result", answer)

    def test_malformed_initialize_does_not_authorize_an_effect(self):
        requests = [dict(id=1, method="initialize", params=[]), dict(method="notifications/initialized"),
                    dict(id=2, method="tools/call", params=dict(name="eng_sk_execute", arguments=dict(request_id="held")))]
        lines = [json.dumps(dict(jsonrpc="2.0", **item)) + "\n" for item in requests]
        out = io.StringIO()
        with patch("sys.stdin", iter(lines)), patch("sys.stdout", out), patch.object(interface, "call") as call:
            action_mcp.serve(self.store)
            call.assert_not_called()
        initial, effect = [json.loads(row)["error"]["message"] for row in out.getvalue().splitlines()]
        self.assertIn("parameters must be an object", initial)
        self.assertEqual(effect, "initialize first")
        self.assertFalse(self.journal.exists())

    def test_unavailable_initial_binding_holds_effects_and_keeps_independent_reads(self):
        binding = self.project / ".engineering-skills" / "binding.json"
        binding.parent.mkdir()
        for raw in ('{}', '{broken}'):
            with self.subTest(raw):
                binding.write_text(raw)
                with patch.object(interface, "call", wraps=interface.call) as call:
                    effect, independent = self.service(("eng_sk_execute", dict(request_id="held")), ("eng_sk_inspect", {}))
                    self.assertEqual([item.args[1] for item in call.call_args_list], ["inspect"])
                self.assertIn("initial project action binding unavailable", effect["error"]["message"])
                self.assertIn("result", independent)
                self.assertFalse(self.journal.exists())

    def test_existing_service_cannot_write_after_an_unbound_project_selects_runtime(self):
        def requests():
            yield json.dumps(dict(jsonrpc="2.0", id=1, method="initialize")) + "\n"
            yield json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")) + "\n"
            bound = self.project / ".engineering-skills" / "runtime" / "new"
            bound.mkdir(parents=True)
            (bound / "engineering-package.json").write_bytes((ROOT / "engineering-package.json").read_bytes())
            version = interface.runtime_contract()
            (bound.parents[1] / "binding.json").write_text(json.dumps(dict(
                runtime_path=bound.relative_to(self.project).as_posix(), package_version=version["package_version"],
                code_sha256={"contracts/engineering-commands.json": version["contract_digest"]})))
            for ident, name, args in ((2, "eng_sk_execute", dict(request_id="held")), (3, "eng_sk_inspect", {})):
                yield json.dumps(dict(jsonrpc="2.0", id=ident, method="tools/call",
                                      params=dict(name=name, arguments=args))) + "\n"

        out = io.StringIO()
        with (patch("sys.stdin", requests()), patch("sys.stdout", out),
              patch.object(interface, "call", wraps=interface.call) as call):
            action_mcp.serve(self.store)
            self.assertEqual([item.args[1] for item in call.call_args_list], ["inspect"])
        initial, effect, independent = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(initial["result"]["capabilities"]["experimental"]["engineering_skills"]["project_binding"], "unbound")
        self.assertIn("project action binding changed", effect["error"]["message"])
        self.assertIn("result", independent)
        self.assertFalse(self.journal.exists())

    def test_existing_service_cannot_write_after_the_bound_runtime_changes(self):
        binding = self.project / ".engineering-skills" / "binding.json"
        original, later = (binding.parent / "runtime" / name for name in ("current", "replacement"))
        for folder in (original, later):
            folder.mkdir(parents=True)
            (folder / "engineering-package.json").write_bytes((ROOT / "engineering-package.json").read_bytes())
        sha = interface.runtime_contract()["contract_digest"]
        version = interface.runtime_contract()["package_version"]
        def select(folder):
            binding.write_text(json.dumps(dict(runtime_path=folder.relative_to(self.project).as_posix(),
                                               package_version=version,
                                               code_sha256={"contracts/engineering-commands.json": sha})))

        def requests():
            yield json.dumps(dict(jsonrpc="2.0", id=1, method="initialize")) + "\n"
            yield json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")) + "\n"
            select(later)
            yield json.dumps(dict(jsonrpc="2.0", id=2, method="initialize")) + "\n"
            for ident, name, args in ((3, "eng_sk_execute", dict(request_id="held")), (4, "eng_sk_inspect", {})):
                yield json.dumps(dict(jsonrpc="2.0", id=ident, method="tools/call",
                                      params=dict(name=name, arguments=args))) + "\n"

        select(original)
        out = io.StringIO()
        with (patch.object(interface, "ROOT", original), patch("sys.stdin", requests()), patch("sys.stdout", out),
              patch.object(interface, "call", wraps=interface.call) as call):
            action_mcp.serve(self.store)
            self.assertEqual([item.args[1] for item in call.call_args_list], ["inspect"])
        initial, replaced, effect, independent = map(json.loads, out.getvalue().splitlines())
        identity = lambda row: row["result"]["capabilities"]["experimental"]["engineering_skills"]
        self.assertEqual(identity(initial)["project_binding"], "contract_pinned")
        self.assertEqual(identity(replaced)["project_binding"], "different_runtime")
        self.assertIn("project action binding changed", effect["error"]["message"])
        self.assertIn("result", independent)
        self.assertFalse(self.journal.exists())

    def test_each_row_states_each_interface(self):
        for row in interface.contract()["operations"]:
            with self.subTest(row["name"]):
                self.assertEqual(set(row["interfaces"]), set(interface.SIDES))
                self.assertIn(row["effect"], ("read", "write", "run"))
                self.assertEqual({key for key in interface.FIELDS if key not in row}, set(row["absent"]))
                for side in row["interfaces"].values():
                    self.assertTrue(side["inputs"] is not None if side["offered"] else side["reason"])
                    reasons = [side.get("reason"), *(item["reason"] for item in side.get("without", ()))]
                    for reason in filter(None, reasons):
                        self.assertEqual(operations.safe_failure(ValueError(reason))["reason"], reason)
                    known = {item["name"] for item in row["inputs"]}
                    if side["offered"]:
                        self.assertEqual(known - set(side["inputs"]), {item["name"] for item in side.get("without", ())} & known)

    def test_an_unknown_name_gives_the_nearest_names(self):
        for name, near in (("statu", "status"), ("procedure.fnd", "procedure.find"), ("excute", "execute")):
            code, reply = self.terminal("contract", name)
            self.assertEqual((code, reply["status"]), (2, "BLOCKED"))
            self.assertIn(near, reply["reason"])
        self.assertIn("eng_sk contract", self.terminal("contract", "/etc/q9")[1]["reason"])

    def test_the_tools_keep_their_form(self):
        tools = self.service(("", {}), method="tools/list")[0]["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["eng_sk_" + name for name in (
            "inspect", "execute", "status", "recall", "workspace", "cancel", "resume", "summary", "procedure_find")])
        ident, mode = {"type": "string"}, {"type": "string", "enum": ["compact", "full"]}
        schema = lambda *required, **properties: dict(type="object", properties=properties, required=list(required), additionalProperties=False)
        forms = {tool["name"].removeprefix("eng_sk_"): tool for tool in tools}
        self.assertEqual(forms["inspect"]["inputSchema"], schema())
        for name in ("execute", "resume"):
            self.assertEqual(forms[name]["inputSchema"], schema("request_id", request_id=ident, response_mode=mode))
        for name in ("cancel", "summary"):
            self.assertEqual(forms[name]["inputSchema"], schema("request_id", request_id=ident))
        self.assertEqual(list(forms["status"]["inputSchema"]["properties"]), ["request_id", "detail", "since", "reference"])
        self.assertEqual([name for name, tool in forms.items() if tool["annotations"]["readOnlyHint"]], ["inspect", "status", "recall", "workspace", "summary", "procedure_find"])

    def test_each_row_can_give_a_tool(self):
        for name in interface.known():
            with self.subTest(name):
                rows = {key: dict(row, interfaces=dict(row["interfaces"], action_service={})) for key, row in interface.known().items()}
                with patch.object(interface, "known", return_value=rows):
                    self.assertEqual(interface.tool_schema(name)["type"], "object")
        fields = interface.tool_schema("recall")["properties"]
        self.assertEqual(fields["limit"], {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "string", "enum": ["all"]}]})
        self.assertEqual((fields["source"]["type"], "enum" in fields["source"]), ("array", False))
        self.assertEqual(fields["source"]["items"]["enum"], [*operations.RECALL_SOURCES, "all"])
        self.assertEqual(interface.tool_schema("procedure.find")["properties"]["answers"], {})
        fields["limit"]["anyOf"].clear()
        self.assertTrue(interface.tool_schema("recall")["properties"]["limit"]["anyOf"])

    def test_the_rows_agree_with_the_other_parsers(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(ROOT / "scripts"))
        sys.path.insert(0, str(ROOT / "installers/multiclient/adapter"))
        self.addCleanup(sys.path.remove, str(ROOT / "installers/multiclient/adapter"))
        import eng_sk_procedure
        import pi_view

        def stop(parser):
            raise StopIteration(parser)

        with patch.object(argparse.ArgumentParser, "parse_args", stop), self.assertRaises(StopIteration) as caught:
            eng_sk_procedure.main()

        def commands_of(parser):
            return next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction)).choices

        parsers = {"procedure." + name: parser for name, parser in commands_of(caught.exception.value).items()}
        parsers["pi.view"] = pi_view.command_parser()
        rows = interface.known()
        self.assertEqual({name for name in rows if "." in name}, parsers.keys())
        self.assertEqual({name for name in rows if "." not in name}, commands_of(cli.command_parser()).keys())
        for name, parser in parsers.items():
            with self.subTest(name):
                present = {action.dest: (action.option_strings, action.choices and list(action.choices), action.required)
                           for action in parser._actions if action.dest not in ("help", "session")}
                needed = interface.required(rows[name], "terminal")
                stated = {item["name"]: ([item["option"]] if "option" in item else [], item.get("choices"), item["name"] in needed)
                          for item in rows[name]["inputs"] if not item.get("stdin")}
                self.assertEqual(stated, present)

    def test_the_numbers_and_choices_agree_with_the_code(self):
        fields = {item["name"]: item for item in interface.find("recall")["inputs"]}
        self.assertEqual(fields["source"]["choices"], [*operations.RECALL_SOURCES, "all"])
        self.assertIn(f"{operations.PASSAGE_PAGE} for the documents, {operations.PASSAGE_PAGE} for the helpers and {operations.RECALL_PAGE} for",
                      fields["limit"]["help"])
        self.assertEqual({item["name"]: item for item in interface.find("procedure.find")["inputs"]}["limit"]["default"], procedure.PAGE)

    def test_each_registered_entry_point_has_a_row(self):
        for entry in capabilities.ENTRY_POINTS:
            program, name, *_ = entry.split()
            if program == "eng_sk" and name != "control":
                found = interface.contract(name)["operations"][0]["capabilities"]
                self.assertIn(entry, [row["entry_point"] for row in found])
        changed = {name: dict(row, effect="write") if name == "plan" else row for name, row in interface.known().items()}
        with patch.object(interface, "known", return_value=changed), self.assertRaisesRegex(ValueError, "contract of eng_sk plan"):
            capabilities.load()

    def test_the_reply_fields_of_each_read_operation_are_present(self):
        self.install(WORK[0])
        name = WORK[0][0]
        self.call("execute", operation=name, data=self.request(WORK[0], "read"))
        report = dict(request_id="answer", original_request="Report the delay", sections=[
            dict(kind="answer", data=dict(question="Delay", locator="note", answers=["2 ms"]))])
        given = {
            "workflow-usage": {}, "inspect": {}, "report": dict(data=report), "route": dict(role="software-engineer"), "status": dict(request_id="read"),
            "recall": dict(text="queue delay"), "delegate": dict(data=dict(request="Audit the queue.", task="Read it.")),
            "summary": dict(request_id="read"), "contract": {}, "procedure.inspect": dict(request_id="read"), "procedure.catalogue": {},
            "procedure.show": dict(id=name), "procedure.searches": {},
        }
        reading = {key for key, row in interface.known().items()
                   if row["effect"] == "read" and not row.get("requires_project_graph")}
        self.assertEqual(reading - given.keys(), {"plan", "evaluate", "pi.view", "workspace"})
        for key, value in given.items():
            with self.subTest(key):
                before = self.journal.read_bytes()
                reply = self.call(key, **value)
                self.assertLessEqual(set(interface.find(key).get("reply", {}).get("fields", ())), reply.keys())
                self.assertEqual(self.journal.read_bytes(), before)
        service = self.service(("eng_sk_inspect", {}))[0]["result"]["structuredContent"]
        self.assertEqual(list(service), interface.find("inspect")["interfaces"]["action_service"]["reply"]["fields"])

    def test_an_optional_null_is_an_absent_input(self):
        self.install(WORK[1])
        self.call("prepare", operation=WORK[1][0], data=self.request(WORK[1], "null"))
        reply = self.service(("eng_sk_execute", dict(request_id="null", response_mode=None)), ("eng_sk_inspect", None))
        self.assertEqual(reply[0]["result"]["structuredContent"]["status"], "VERIFIED")
        self.assertFalse(reply[1]["result"]["isError"])

    def rows(self, *rows):
        path = self.project / "rows.json"
        path.write_text(json.dumps(dict(version=1, operations=list(rows))))
        return interface.load(path)

    def test_a_row_with_absent_fields_stops_nothing(self):
        found = self.rows(dict(name="bare"), dict(name="status", interfaces=dict(library={})))
        with patch.object(interface, "known", return_value=found):
            bare = interface.statement(found["bare"], {})
            self.assertEqual(bare["absent"], list(interface.FIELDS))
            self.assertEqual([side["offered"] for side in bare["interfaces"].values()], [False, False, False])
            self.assertTrue(interface.statement(found["status"], {})["interfaces"]["library"]["offered"])
        self.assertEqual(interface.load(self.project / "rows.json").keys(), {"bare", "status"})

    def test_a_defect_of_the_rows_names_the_row(self):
        for rows, expected in (((dict(name="a"), dict(name="a")), "operation a: the name occurs"),
                               ((dict(name="a", interfaces=dict(phone={})),), "operation a: unknown interface phone"),
                               ((dict(name="a", inputs=[dict(name="b", found_by=["c"])]),), "operation a, input b: found_by names the unknown operation c"),
                               ((dict(name="a"), {}), "operation row 2")):
            with self.assertRaisesRegex(ValueError, expected):
                self.rows(*rows)

    def test_an_earlier_reader_and_an_earlier_catalogue_work(self):
        path = self.project / "earlier.json"
        catalogue = json.loads(commands.PATH.read_text())
        self.assertEqual(commands.load(commands.PATH), {row["id"]: row for row in catalogue["families"]})
        del catalogue["operations"]
        path.write_text(json.dumps(catalogue))
        self.assertEqual(interface.load(path), {})


if __name__ == "__main__":
    unittest.main()

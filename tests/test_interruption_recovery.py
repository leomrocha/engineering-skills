"""Stop a request at each journal write, change its target, and lose the response of another program."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_stage_decisions as decisions
from test_planning import case, route, stage

from harness import dispatch, operations, planning
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]
# FAULT is NAME:NUMBER:before or NAME:NUMBER:after. The process ends at this replacement of the file NAME.
FAULT = """import os, signal
replace, seen = os.replace, {}
def stop(source, target, **options):
    name = os.path.basename(os.fspath(target))
    seen[name] = seen.get(name, 0) + 1
    point = f"{name}:{seen[name]}:"
    if os.environ["FAULT"] == point + "before":
        os.kill(os.getpid(), signal.SIGKILL)
    replace(source, target, **options)
    if os.environ["FAULT"] == point + "after":
        os.kill(os.getpid(), signal.SIGKILL)
os.replace = stop
"""
# Each result holds a random mark. An equal mark proves that the program ran one time.
PROGRAM = ("import json, sys, uuid\ndata = json.load(open(sys.argv[1]))\n"
           "print(json.dumps({'torque': data['force'] * data['arm'], 'mark': uuid.uuid4().hex}))\n")


class Project(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.home = Path(workspace.name).resolve()
        self.project = self.home / "project"
        (self.project / ".engineering-skills").mkdir(parents=True)
        (self.home / "fault").mkdir()
        (self.home / "fault/sitecustomize.py").write_text(FAULT)
        environment = patch.dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state"),
                                 XDG_CONFIG_HOME=str(self.home / "config"))
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(name, None)
        self.store = Store(self.project)

    def call(self, *args, data=None, fault=None, script=ROOT / "scripts/eng_sk.py"):
        """Run one command in a fresh process. Return its exit code and its reply."""
        env = dict(os.environ, **({"PYTHONPATH": str(self.home / "fault"), "FAULT": fault} if fault else {}))
        done = subprocess.run([sys.executable, "-B", str(script), *args], cwd=self.project, env=env,
                              input=None if data is None else json.dumps(data), capture_output=True, text=True)
        raw = done.stdout.strip() or done.stderr.strip()
        return done.returncode, json.loads(raw) if raw.startswith("{") else raw

    def job(self, ident):
        return self.store.snapshot()["jobs"].get(ident, {})


class LocalOutput(Project):
    def setUp(self):
        super().setUp()
        (self.project / "torque.py").write_text(PROGRAM)
        code, stored = self.call("stage", data=dict(
            operation="torque", role="mechanical-engineer", entry="torque.py", dependencies=[], term="torque", source="Invented note",
            owner="author", conditions={"object": "arm 1"}, checks=["torque"],
            cases=[dict(input=dict(force=2, arm=3), expected=dict(torque=6))]))
        self.assertEqual(code, 0, stored)
        self.assertEqual(self.call("activate", "torque", stored["revision"], "--reviewer", "reviewer")[0], 0)

    def request(self, ident, force=2, **more):
        return dict(request_id=ident, conditions={"object": "arm 1"}, input=dict(force=force, arm=3), output_path=f"{ident}.json", **more)

    def execute(self, ident, force=2, fault=None, **more):
        return self.call("execute", "torque", data=self.request(ident, force, **more), fault=fault)

    def left(self):
        base = self.store.base
        return [path.name for path in (*base.glob("*.tmp"), *base.glob(".*.tmp"), *(base / "claims").glob("*"),
                                       *self.project.glob(".eng-sk-*"))]

    def test_each_stop_point_finishes_with_one_result_and_leaves_no_file(self):
        points = [f"state.json:{number}:{side}" for number in range(1, 6) for side in ("before", "after")]
        stopped = 0
        for number, point in enumerate([*points, "FILE:1:before", "FILE:1:after"]):
            ident = f"stop-{number}"
            path = self.project / f"{ident}.json"
            with self.subTest(point=point):
                code, reply = self.execute(ident, 10 + number, fault=point.replace("FILE", path.name))
                self.assertIn(code, (0, -signal.SIGKILL))
                stopped += code != 0
                job = self.job(ident)
                prepared = (job.get("publication") or {}).get("output")
                if job.get("status") == "CLAIMED":
                    code, shown = self.call("status", ident)
                    self.assertEqual((code, shown["claim_state"]), (1, "ENDED"))
                    if prepared:
                        self.assertIn("ended after it prepared the output", shown["gap"])
                        self.assertIn("without a second run", shown["next"])
                        self.assertIn(shown["output_reading"]["state"], ("READY", "PUBLISHED"))
                    else:
                        self.assertIn("then runs it again", shown["next"])
                        self.assertNotIn("output_reading", shown)
                    self.assertEqual(self.call("recover", ident)[0], 0)
                    code, reply = self.call("resume", ident)
                else:
                    code, reply = self.execute(ident, 10 + number)
                self.assertEqual((code, reply["status"], reply["result"]["torque"]), (0, "VERIFIED", 3 * (10 + number)))
                self.assertEqual(json.loads(path.read_text()), reply["result"])
                if prepared:
                    self.assertEqual(reply["result"], prepared)
                self.assertEqual(self.left(), [])
        self.assertEqual(stopped, 10)  # A run writes the journal four times and the output one time.

    def stop(self, ident, side, force=2, **more):
        path = self.project / f"{ident}.json"
        self.assertEqual(self.execute(ident, force, fault=f"{path.name}:1:{side}", **more)[0], -signal.SIGKILL)
        return path

    def test_a_target_in_another_state_is_named_and_never_replaced(self):
        def edit(path): path.write_text('{"torque": 1}')
        def delete(path): path.unlink()
        def folder(path): path.unlink(), path.mkdir()
        def link(path): path.unlink(), path.symlink_to(self.project / "torque.py")
        def early(path): path.write_text('{"torque": 5}')

        for number, (change, side, expected) in enumerate((
                (edit, "after", "CHANGED"), (delete, "after", "ABSENT"), (folder, "after", "UNKNOWN"), (link, "after", "UNKNOWN"),
                (early, "before", "CHANGED"))):
            with self.subTest(change=change.__name__):
                ident = f"other-{number}"
                path = self.stop(ident, side, 20 + number)
                output = self.job(ident)["publication"]["output"]
                change(path)
                before = path.read_bytes() if path.is_file() else None
                for action in ("status", "resume", "resume", "status"):
                    code, reply = self.call(action, ident)
                    reading = reply["output_reading"]
                    self.assertEqual((code, reading["state"], reading["target"]), (1, expected, path.name))
                    self.assertEqual(reading["found_digest"], digest(before) if expected == "CHANGED" else None)
                    self.assertIn(path.name, reply["gap"])
                self.assertEqual(reply["status"], "INTERRUPTED")
                self.assertEqual(path.read_bytes() if path.is_file() else None, before)
                control = self.call("status", ident, "--detail", "task")[1]["control"]
                self.assertEqual(control["available_commands"], [f"eng_sk cancel {ident}", f"eng_sk resume {ident}"])
                self.assertEqual(control["output_reading"]["state"], expected)
                # The file returns to a content that the request knows, and the same request finishes without a run.
                path.rmdir() if path.is_dir() and not path.is_symlink() else path.unlink(missing_ok=True)
                if side == "after":
                    path.write_bytes(operations.encode(output))
                code, reply = self.call("resume", ident)
                self.assertEqual((code, reply["status"], reply["result"]), (0, "VERIFIED", output))
                self.assertNotIn("output_reading", reply)
                self.assertEqual((json.loads(path.read_text()), self.left()), (output, []))

    def test_a_copy_with_equal_bytes_finishes_and_stays_a_file_of_its_owner(self):
        (self.project / "tmp").mkdir()
        for side in ("after", "before"):
            with self.subTest(side=side):
                ident, name = f"copy-{side}", f"tmp/copy-{side}.json"
                path = self.project / name
                data = dict(self.request(ident), output_path=name, input=dict(force=30, arm=3, purpose="scratch " + side))
                self.assertEqual(self.call("execute", "torque", data=data, fault=f"{path.name}:1:{side}")[0], -signal.SIGKILL)
                output = self.job(ident)["publication"]["output"]
                path.unlink(missing_ok=True)
                path.write_bytes(operations.encode(output))
                self.assertEqual(self.call("status", ident)[1]["output_reading"]["state"], "PUBLISHED")
                code, reply = self.call("resume", ident)
                self.assertEqual((code, reply["result"], reply["publication"]["disposition"]), (0, output, "MATCHED_EXISTING"))
                self.assertEqual((self.call("status", ident)[0], self.left()), (0, []))
                lifetime = {ident: dict(kind="intermediate", last_use_complete=True, references=[])}
                self.assertEqual(operations.retire_intermediates(self.store, lifetime)["eligible"], [])

    def test_cancel_names_the_state_of_the_target(self):
        for number, (side, change, state, status) in enumerate((
                ("after", lambda path: None, "PUBLISHED", "PUBLISHED_BEFORE_CANCEL"),
                ("before", lambda path: None, "READY", "CANCELLED"),
                ("before", lambda path: path.write_text("{}"), "CHANGED", "CANCELLED"),
                ("after", lambda path: path.unlink(), "ABSENT", "CANCELLED"),
                ("before", lambda path: path.mkdir(), "UNKNOWN", "CANCELLED"))):
            with self.subTest(state=state, side=side):
                ident = f"end-{number}"
                path = self.stop(ident, side, 40 + number)
                change(path)
                code, reply = self.call("cancel", ident)
                self.assertEqual((code, reply["status"], reply["output_reading"]["state"], reply["publication"]["status"]),
                                 (0, "CANCELLED", state, status))
                self.assertEqual("published_output" in reply, state == "PUBLISHED")
                self.assertEqual(self.left(), [])

    def test_a_previous_file_stays_until_the_resume_reads_it(self):
        path = self.project / "revised.json"
        path.write_text('{"torque": 9}')
        self.stop("revised", "before", 50, previous_digest=digest(path.read_bytes()))
        reading = self.call("status", "revised")[1]["output_reading"]
        self.assertEqual((reading["state"], reading["found_digest"]), ("READY", reading["previous_digest"]))
        path.unlink()
        code, reply = self.call("resume", "revised")
        self.assertEqual((code, reply["output_reading"]["state"], path.exists()), (1, "ABSENT", False))
        self.assertIn("or of previous_digest", reply["next"])
        path.write_text('{"torque": 9}')
        self.assertEqual(self.call("resume", "revised")[1]["status"], "VERIFIED")
        self.assertEqual(json.loads(path.read_text())["torque"], 150)

    def test_the_text_of_a_conflict_names_each_changed_field_and_no_value(self):
        self.assertEqual(self.execute("same")[0], 0)
        self.assertEqual(self.execute("cut", 3, fault="state.json:3:after")[0], -signal.SIGKILL)
        for ident, force in (("same", 2), ("cut", 3)):
            base = self.request(ident, force)
            for field, changed in (("input.force", dict(base, input=dict(force=7318, arm=3))),
                                   ("output_path", dict(base, output_path="other.json")),
                                   ("conditions.object", dict(base, conditions={"object": "arm 7318"})),
                                   ("previous_digest", dict(base, previous_digest="7318" * 16))):
                with self.subTest(ident=ident, field=field):
                    before = self.store.snapshot()
                    code, reply = self.call("execute", "torque", data=changed)
                    self.assertEqual((code, reply["reason"]), (
                        2, f"request ID conflict: the stored request differs in {field}. Send a new request ID"))
                    self.assertNotIn("7318", json.dumps(reply))
                    self.assertEqual(self.store.snapshot(), before)
        base = self.request("same")
        key = "Zx9" * 20
        for hidden in ({"password": "open sesame"}, {key: 1}, {"api token=hunter2": 1}, {"/Users/some.one/x": 1}, {"A. Person 1961": 1},
                       {"A. Person 1961": {"force": 1}}):
            code, reply = self.call("execute", "torque", data=dict(base, input=dict(base["input"], **hidden)))
            self.assertEqual((code, reply["reason"]), (
                2, "request ID conflict: the stored request differs in input. Send a new request ID"))
        code, reply = self.call("execute", "torque", data=dict(base, input={"force": 5, "arm": 3, "A. Person 1961": 1, "\u6e29\u5ea6": 1}))
        self.assertIn("differs in input, input.force, input.\u6e29\u5ea6. Send", reply["reason"])
        with self.assertRaisesRegex(ValueError, "differs in operation"):
            operations.prepare(self.store, "inventory", base)
        self.assertEqual(self.call("--session", "other", "execute", "torque", data=base)[1]["reason"],
                         "request ID conflict: the stored request differs in session. Send a new request ID")
        self.assertEqual(self.call("resume", "cut")[1]["status"], "VERIFIED")

    def test_files_of_another_owner_stay_in_the_state_folder(self):
        base = self.store.base
        kept = {name: base / name for name in ("tmpabcd1234", ".state.json.tmp", ".other.json.x1.tmp", "state.json.x1.tmp")}
        for path in kept.values():
            path.write_text("foreign")
        link = base / ".state.json.link.tmp"
        link.symlink_to(kept["tmpabcd1234"])
        twin = base / ".state.json.twin.tmp"
        os.link(kept["tmpabcd1234"], twin)
        stopped = base / ".state.json.abcd.tmp"
        stopped.write_text("{")
        self.assertEqual(self.execute("clean", 60)[0], 0)
        self.assertFalse(stopped.exists())
        self.assertTrue(link.is_symlink() and twin.exists())
        self.assertEqual({path.read_text() for path in kept.values()}, {"foreign"})

    def test_two_processes_that_write_at_the_same_time_keep_both_requests(self):
        with self.store.transaction() as state:
            state["history"].append(dict(note="first"))
        commands = [subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "execute", "torque"], cwd=self.project, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
        for number, command in enumerate(commands):
            command.stdin.write(json.dumps(self.request(f"both-{number}", 70 + number)))
            command.stdin.close()
            command.stdin = None
        for command in commands:
            command.communicate()
            self.assertEqual(command.returncode, 0)
        self.assertEqual({self.job(f"both-{number}")["status"] for number in range(4)}, {"VERIFIED"})
        self.assertEqual(self.left(), [])


SAMPLE, SCOPE = {"intent": "verify fixture"}, "nominal position"


class OpenEffects(Project):
    def setUp(self):
        super().setUp()
        phase = dict(stage("fixing", "Check fixing", "Fixing receipt"), operation="cad-fixing", input_versions={"fixing": "A"})
        request = case([route("r", "procedure", "Fixing receipt", [phase])], outcome="Fixing receipt")
        self.write("case.json", request)
        self.write("versions.json", {"fixing": "A"})
        self.write(".engineering-skills/policy.json", dict(stage_control=dict(
            project="fixture", operator_uid=os.getuid(), journal=str(self.store.base), versions_path="versions.json",
            governed_operations={"cad-fixing": "cad"}, reviewer_records={})))
        planned = planning.plan(request)
        self.ref = dict(project="fixture", route_id="r", route_revision=1, artifact_revision="R1", stage_id="fixing")
        operations.decide(self.store, dict(self.ref, disposition="choose", event_id="choose", case="case.json", scope=SCOPE,
                                           plan_digest=planned["digest"], route_digest=planned["alternatives"][0]["digest"]))

    def write(self, name, value):
        path = self.project / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def effect(self, effect_id, *, document="editor-a", revision=3, payload="insert bracket 4", checked=True, **more):
        expected = dict(target="bracket-4", artifact_revision="R1", checks={"inserted": True})
        return dict(dict(effect_id=effect_id, target=dict(document_id=document, revision=revision), payload_digest=digest(payload),
                         **(dict(expected_effect=expected) if checked else {})), **more)

    def start(self, ident, *effects, store=None, checked=True, **changes):
        """Authorize and prepare one request. Return the handoff requests of its effects."""
        store = store or self.store
        effects = effects or (self.effect(ident, checked=checked, **changes),)
        operations.decide(store, dict(self.ref, disposition="authorize", event_id="auth-" + ident, scope=SCOPE, request_id=ident,
                                      operation="cad-fixing", input_digest=digest(SAMPLE), effects=list(effects)))
        ref = dict(self.ref, authorization_event_id="auth-" + ident)
        operations.prepare(store, "cad-fixing", dict(request_id=ident, input=SAMPLE, stage_ref=ref))
        found = [dict({key: row[key] for key in ("effect_id", "target", "payload_digest")}, operation="cad-fixing", request_id=ident,
                      stage_ref=ref) for row in effects]
        return found if len(found) > 1 else found[0]

    def check(self, handoff, store=None, **more):
        return operations.stage_check(store or self.store, dict(handoff, **more))

    def result(self, handoff, ident, status, inserted=None, **more):
        observed = dict(target="bracket-4", artifact_revision="R1", values={"inserted": inserted}, evidence="editor readback 1")
        return dict({key: handoff[key] for key in ("request_id", "effect_id", "target", "payload_digest")}, handoff_id=ident,
                    software_status=status, result_digest=digest(observed),
                    **({} if inserted is None else dict(observed_effect=observed)), **more)

    def send(self, handoff, ident, status, inserted=None, store=None, **more):
        return operations.stage_result(store or self.store, self.result(handoff, ident, status, inserted, **more))

    def test_a_lost_response_holds_the_same_effect_until_the_target_is_read(self):
        first, second = self.start("insert"), self.start("again")
        code, reply = self.call("stage-check", data=first)
        self.assertEqual((code, reply["status"]), (0, "AUTHORIZED"))
        ident = reply["handoff_id"]
        code, reply = self.call("stage-check", data=second)
        row = reply["open_effects"][0]
        self.assertEqual((code, reply["status"], self.job("again")["status"]), (1, "BLOCKED", "PENDING"))
        self.assertEqual((row["request_id"], row["handoff_id"], row["answer"], row["expected"]["checks"]),
                         ("insert", ident, None, {"inserted": True}))
        self.assertIn('"editor-a"', row["missing"])
        self.assertIn("eng_sk stage-result", row["next"])
        code, reply = self.call("stage-check", data=first)
        self.assertEqual((code, reply["open_effects"][0]["handoff_id"]), (2, ident))
        self.assertTrue(reply["reason"].startswith(f"effect already handed off: handoff {ident}. Its outcome is unknown."))
        for action, expected in (("status", 0), ("resume", 1)):
            code, reply = self.call(action, "insert")
            self.assertEqual((code, reply["status"], reply["open_effects"][0]["handoff_id"]), (expected, "HANDED_OFF", ident))
            self.assertNotIn("run this operation", json.dumps(reply["next"]))
        request = dict(request_id="insert", input=SAMPLE, stage_ref=first["stage_ref"])
        code, reply = self.call("execute", "cad-fixing", data=request)
        self.assertEqual((code, reply["status"], len(reply["open_effects"])), (1, "HANDED_OFF", 1))
        task = self.call("status", "insert", "--detail", "task")[1]
        self.assertEqual((task["open_effects"], task["control"]["open_effects"]), (reply["open_effects"],) * 2)
        code, reply = self.call("stage-result", data=self.result(first, ident, "UNKNOWN"))
        self.assertEqual((code, self.job("insert")["status"]), (0, "FAILED"))
        self.assertEqual(self.call("stage-check", data=second)[1]["open_effects"][0]["answer"], "UNKNOWN")
        code, reply = self.call("stage-result", data=self.result(first, ident, "PASS", True))
        self.assertEqual((code, reply["effect_check"]["status"]), (0, "VERIFIED"))
        job = self.job("insert")
        self.assertEqual((job["status"], [name for name in ("gap", "effect_gaps", "effect_check") if name in job]), ("VERIFIED", []))
        self.assertNotIn("open_effects", self.call("status", "insert")[1])
        self.assertEqual(self.call("stage-check", data=second)[1]["status"], "AUTHORIZED")

    def test_each_outcome_opens_or_closes_the_effect(self):
        for number, (status, inserted, closed) in enumerate((
                ("UNKNOWN", None, False), ("PASS", None, False), ("PASS", True, True), ("PASS", False, True), ("NO_EFFECT", None, True),
                ("FAILED", None, True))):
            with self.subTest(status=status, inserted=inserted):
                first = self.start(f"first-{number}", document=f"editor-{number}")
                second = self.start(f"second-{number}", document=f"editor-{number}")
                ident = self.check(first)["handoff_id"]
                self.send(first, ident, status, inserted)
                self.assertEqual(self.check(second)["status"], "AUTHORIZED" if closed else "BLOCKED")
                if closed:
                    with self.assertRaisesRegex(ValueError, "result receipt conflict"):
                        self.send(first, ident, "UNKNOWN", engineering_verdict="PASS")

    def test_another_target_or_payload_proceeds_and_each_session_is_covered(self):
        first = self.start("insert")
        ident = self.check(first)["handoff_id"]
        self.assertEqual(self.check(self.start("target", document="editor-b"))["status"], "AUTHORIZED")
        self.assertEqual(self.check(self.start("payload", payload="insert bracket 5"))["status"], "AUTHORIZED")
        other = Store(self.project, "review")
        reply = self.check(self.start("session", store=other), store=other)
        row = reply["open_effects"][0]
        self.assertEqual((reply["status"], row["handoff_id"], row["session"]), ("BLOCKED", ident, None))
        mine = self.start("mine", store=other, document="editor-c")
        self.check(mine, store=other)
        self.assertIn("eng_sk --session review stage-result", self.check(self.start("theirs", document="editor-c"))["open_effects"][0]["next"])

    def test_another_revision_or_source_of_the_same_target_waits_for_the_reading(self):
        def batch(ident, source, output):
            return self.start(ident, self.effect(ident, target=dict(source_digest=digest(source), output_target=output)))

        document = "Plaque-\u00e9"
        for name, first, same, other in (
                ("a raised revision", self.start("one", document=document), self.start("two", document=document, revision=4),
                 self.start("three", document="Plaque-e", revision=4)),
                ("a decomposed name", self.start("four", document=document + "2"), self.start("five", document="Plaque-e\u03012"),
                 self.start("six", document="plaque-\u00e92")),
                ("another source", batch("seven", "source 1", "out.step"), batch("eight", "source 2", "out.step"),
                 batch("nine", "source 1", "other.step")),
                ("another spelling of the file", batch("ten", "source 1", "cut/a.step"), batch("eleven", "source 2", "./cut/a.step"),
                 batch("twelve", "source 2", "cut/b.step"))):
            with self.subTest(name=name):
                ident = self.check(first)["handoff_id"]
                code, reply = self.call("stage-check", data=same)
                self.assertEqual((code, reply["status"], [row["handoff_id"] for row in reply["open_effects"]]), (1, "BLOCKED", [ident]))
                self.assertEqual(self.job(same["request_id"])["status"], "PENDING")
                self.assertEqual(self.check(other)["status"], "AUTHORIZED")
                self.send(first, ident, "NO_EFFECT", False)
                self.assertEqual(self.check(same)["status"], "AUTHORIZED")

    def test_a_request_after_its_handoff_gives_no_instruction_to_run(self):
        self.start("waiting", document="editor-w")
        self.assertIn("run this operation", self.job("waiting")["next"])
        self.assertNotIn("next", self.call("cancel", "waiting")[1])
        for end in ("none", "cancel", "withdraw"):
            for earlier in (False, True):
                with self.subTest(end=end, earlier_version=earlier):
                    name = f"{end}-{earlier}"
                    first = self.start(name, document=name)
                    text = self.job(name)["next"]
                    ident = self.check(first)["handoff_id"]
                    if end == "cancel":
                        self.assertNotIn("next", self.call("cancel", name)[1])
                    if end == "withdraw":
                        operations.decide(self.store, dict(self.ref, disposition="withdraw", event_id="withdraw-" + name, scope=SCOPE,
                                                           authorization_event_id="auth-" + name))
                    self.send(first, ident, "PASS", True)
                    if earlier:
                        with self.store.transaction() as state:
                            state["jobs"][name]["next"] = text
                    code, reply = self.call("status", name)
                    self.assertEqual((code, reply["status"]), (0, "VERIFIED") if end == "none" else (1, "QUARANTINED"))
                    self.assertNotIn("run this operation", json.dumps(reply))

    def test_effects_of_one_request_and_a_delegated_effect_do_not_hold_each_other(self):
        twins = self.start("twins", self.effect("one"), self.effect("two"))
        rows = [self.check(row)["handoff_id"] for row in twins]
        self.send(twins[0], rows[0], "UNKNOWN")
        self.send(twins[1], rows[1], "UNKNOWN")
        self.assertEqual(len(operations.job_action(self.store, "status", "twins")["open_effects"]), 2)
        self.send(twins[0], rows[0], "PASS", True)
        job = self.job("twins")
        self.assertEqual((job["status"], job["gap"], job["effect_gaps"]), ("FAILED", "two: UNKNOWN", {"two": "UNKNOWN"}))
        self.send(twins[1], rows[1], "PASS", True)
        self.assertEqual(self.job("twins")["status"], "VERIFIED")
        parent, child = self.start("family", self.effect("parent", document="editor-b"),
                                   self.effect("child", document="editor-b", parent_effect_id="parent"))
        above = self.check(parent)["handoff_id"]
        below = self.check(child, parent_handoff_id=above)["handoff_id"]
        self.send(child, below, "UNKNOWN")
        self.send(child, below, "PASS", True)
        self.assertEqual(self.job("family")["status"], "HANDED_OFF")
        self.send(parent, above, "PASS", True)
        self.assertEqual(self.job("family")["status"], "VERIFIED")

    def test_a_reading_needs_its_binding_and_its_observation(self):
        first = self.start("insert")
        ident = self.check(first)["handoff_id"]
        self.send(first, ident, "UNKNOWN")
        before = self.store.snapshot()
        unbound = {key: value for key, value in self.result(first, ident, "PASS", True).items()
                   if key not in ("target", "payload_digest", "effect_id")}
        wrong = dict(self.result(first, ident, "PASS", True), result_digest="0" * 64)
        for request, reason in ((unbound, "requires target, payload_digest and effect_id"),
                                (self.result(first, ident, "PASS"), "requires observed_effect"),
                                (self.result(first, ident, "NO_EFFECT"), "requires observed_effect"),
                                (self.result(first, ident, "FAILED", True), "the observation shows the requested value"),
                                (wrong, "observed effect digest differs")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                operations.stage_result(self.store, request)
        self.assertEqual(self.store.snapshot(), before)
        # A second answer without an outcome keeps the effect open. An earlier receipt changes nothing.
        self.send(first, ident, "UNKNOWN", engineering_verdict="OPEN")
        self.assertEqual(len(operations.job_action(self.store, "status", "insert")["open_effects"]), 1)
        self.send(first, ident, "FAILED", False)
        after = self.store.snapshot()
        row = after["stage_handoffs"][ident]
        self.assertEqual((row["effect_check"]["status"], len(row["earlier_receipts"]), after["jobs"]["insert"]["gap"]),
                         ("NO_EFFECT", 2, "insert: NO_EFFECT"))
        self.send(first, ident, "UNKNOWN")
        self.assertEqual(self.store.snapshot(), after)
        with self.assertRaisesRegex(ValueError, "result receipt conflict"):
            self.send(first, ident, "PASS", True)

    def test_an_effect_without_a_declared_value_accepts_a_stated_outcome(self):
        first = self.start("plain", checked=False)
        ident = self.check(first)["handoff_id"]
        self.send(first, ident, "UNKNOWN")
        with self.assertRaisesRegex(ValueError, "lacks a predeclared requirement"):
            self.send(first, ident, "PASS", True)
        self.assertIsNone(operations.job_action(self.store, "status", "plain")["open_effects"][0]["expected"])
        self.send(first, ident, "PASS")
        self.assertEqual(self.job("plain")["status"], "VERIFIED")

    def test_a_cancelled_or_withdrawn_effect_stays_open_until_its_reading(self):
        for number, end in enumerate(("cancel", "withdraw", "cancel after an answer")):
            with self.subTest(end=end):
                name = f"ended-{number}"
                first, second = (self.start(ident, document=f"editor-{number}") for ident in (name, f"next-{number}"))
                ident = self.check(first)["handoff_id"]
                if end == "cancel after an answer":
                    self.send(first, ident, "UNKNOWN")
                if end == "withdraw":
                    operations.decide(self.store, dict(self.ref, disposition="withdraw", event_id=f"withdraw-{number}", scope=SCOPE,
                                                       authorization_event_id="auth-" + name))
                else:
                    operations.job_action(self.store, "cancel", name)
                status = self.job(name)["status"]
                self.assertEqual(self.check(second)["status"], "BLOCKED")
                self.assertEqual(self.send(first, ident, "UNKNOWN", engineering_verdict="OPEN")["status"], "QUARANTINED")
                self.assertEqual(self.check(second)["status"], "BLOCKED")
                reply = self.send(first, ident, "PASS", True)
                self.assertEqual((reply["status"], reply["effect_check"]["status"]), ("QUARANTINED", "VERIFIED"))
                job = self.job(name)
                self.assertEqual(job["status"], "CANCELLED" if status == "CANCELLED" else "QUARANTINED")
                self.assertNotIn("output_digest", job)
                self.assertEqual(self.check(second)["status"], "AUTHORIZED")

    def test_a_state_of_an_earlier_version_is_read(self):
        lost, unknown = self.start("lost"), self.start("unknown", document="editor-b")
        idents = [self.check(row)["handoff_id"] for row in (lost, unknown)]
        self.send(unknown, idents[1], "UNKNOWN")
        with self.store.transaction() as state:
            state["stage_handoffs"][idents[0]].pop("handed_off")
        rows = [self.check(self.start(f"later-{name}", document=name))["open_effects"] for name in ("editor-a", "editor-b")]
        self.assertEqual([(row[0]["answer"], row[0]["since"] is None) for row in rows], [(None, True), ("UNKNOWN", False)])
        self.send(lost, idents[0], "PASS", True)
        self.send(unknown, idents[1], "PASS", True)
        self.assertEqual({self.job(name)["status"] for name in ("lost", "unknown")}, {"VERIFIED"})


class ModelCall(unittest.TestCase):
    def test_a_lost_reply_names_its_attempt_and_a_confirmed_absence_permits_one_call(self):
        fixture = decisions.StageDecisions()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        request = fixture.model_request("model-1")
        selected = dict(model=dict(id="fixture", revision="R1", name="fixture", billing="fixture", max_output_tokens=20),
                        service=dict(id="service", provider="fixture", location="local"))

        def send(resume=False, **reply):
            with patch.object(dispatch, "select", return_value=selected), patch.object(dispatch, "check_limit", return_value=0), \
                    patch.object(dispatch.providers, "invoke", **reply) as call:
                row = dispatch.dispatch(fixture.store, request, resume, notify=lambda _: None)
            return row, call.call_count

        lost, _ = send(side_effect=TimeoutError("lost"))
        shown = operations.job_action(fixture.store, "status", "model-1")["open_effects"][0]
        self.assertEqual((shown["attempt_id"], shown["answer"]), (lost["attempt_id"], "UNKNOWN"))
        self.assertIn("eng_sk reconcile", shown["next"])
        answer = dict(return_value={"result": {"derived": 1}})
        self.assertEqual(send(True, **answer)[1], 0)
        dispatch.reconcile(fixture.store, dict(attempt_id=lost["attempt_id"], receipt="no call arrived", no_effect=True))
        self.assertNotIn("open_effects", operations.job_action(fixture.store, "status", "model-1"))
        self.assertEqual(send(**answer)[1], 0)
        row, calls = send(True, **answer)
        self.assertEqual((row["status"], calls, send(True, **answer)[1]), ("RESULT", 1, 0))


if __name__ == "__main__":
    unittest.main()

"""Work that an agent did outside the launcher enters the records as REPORTED, and it verifies and permits nothing."""

import json
import re
import os
from pathlib import Path
import shlex
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import checks, cli, disclosure, operations, reported_work, session_start
from test_session_recovery import Recovery

ROOT = Path(__file__).resolve().parents[1]
WORKS = (
    dict(id="winch", object="Harbor gate winch", goal="Stop the gate at 90 degrees", kind="correction", files=["src/winch.py"],
         result="The gate stops.", checks=dict(passed=["winch 4 of 4"], failed=[], not_run=[]),
         failures=[dict(failure="stop at 12 degrees", cause="the switch reads the raw count", correction="convert the count",
                        code="E12", time="2031-02-03")],
         decisions=[dict(decision="keep the switch", reason="no sensor below 5 degrees", alternatives=[])],
         counterexamples=[dict(reason="a gate at 0 degrees does not move", input=0, expected=None)],
         open_points=["no test with a load"], sources=["drawing 7"], commit="0a1b2c3", date="2031-02-03"),
    dict(id="menu", object="Canteen menu import", result=dict(rows=12), failures=["two dishes have no price"], open_points=[]),
    dict(id="sensor", object="Humidity sensor H7", checks=dict(failed=["calibration at 80 percent"]),
         failures=[dict(cause="the table has no row above 75 percent")], counterexamples=["a dry sensor gives no value"]),
)


class Reported(Recovery):
    def record(self, value=None, *options, **fields):
        return self.cli(*options, "record", event=dict(value or {}, **fields) or None)

    def raw(self, text, *options):
        """Return the exit code, the reply and the error of one call with an exact input."""
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), *options, "record"], cwd=self.project,
                              input=text.encode() if isinstance(text, str) else text, capture_output=True, timeout=30)
        return done.returncode, json.loads(done.stdout or "{}"), json.loads(done.stderr or "{}")

    def stored(self):
        return json.loads(self.journal.read_text())["reported_work"]

    def page(self, name=None, *options):
        return self.cli("recall", *([f"Audit the {name}."] if name else []), *options)

    def prompt(self, name):
        reply = self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=f"Audit the {name}."))
        return reply["hookSpecificOutput"]["additionalContext"]

    def callback(self, prompt, **event):
        return cli.invoke(self.store, SimpleNamespace(action="hook", hook_event=dict(
            hook_event_name="UserPromptSubmit", prompt=prompt, **event)))

    def hook_projection(self, reply):
        text = reply["hookSpecificOutput"]["additionalContext"]
        for marker in ("Routing decision: ", "Earlier work: "):
            if marker in text:
                return json.JSONDecoder().raw_decode(text.split(marker, 1)[1])[0]
        self.fail(text)

    def expanded_hook(self, prompt):
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            reply = self.callback(prompt)
            projection = self.hook_projection(reply)
            expansion = projection.get("message_access", {}).get("expand") or projection["expand"]
            page = disclosure.recall(self.store, self.store.snapshot(), group="recall", **expansion["arguments"])
            interpretation = disclosure.recall(self.store, self.store.snapshot(), group="message_interpretation",
                                               **expansion["arguments"])
        self.assertEqual(page["status"], "FOUND", page)
        self.assertFalse(page["has_more"])
        self.assertEqual(interpretation["status"], "FOUND", interpretation)
        self.assertEqual([row["value"]["message"]["text"] for row in interpretation["records"]], [prompt])
        rows = [row["value"] for row in page["records"]]
        self.assertEqual(len(rows), projection["recall_total"])
        return reply, rows

    def handed(self, name):
        return self.cli("delegate", event=dict(request=f"Audit the {name}.", task="Read it.", inputs=[], outputs=[]))["assignment"]

    def replies(self, name):
        """Return each reply that another agent or a later session receives."""
        return dict(recall=json.dumps(self.page(name)), every=json.dumps(self.page()),
                    hook=json.dumps(self.expanded_hook(f"Audit the {name}.")),
                    start=session_start.recorded_work(self.project), delegate=json.dumps(self.handed(name)))


class RecordTests(Reported):
    def test_each_reader_gives_the_record_with_its_word(self):
        for work in WORKS:
            self.record(work)
        for work in WORKS:
            with self.subTest(work["id"]):
                ident, name = "reported:" + work["id"], work["object"]
                context = self.page(name)["context"]
                item, = context["reported_work"]["items"]
                self.assertEqual((item["status"], item["task"], item["authority"]), ("REPORTED", ident, "NONE"))
                self.assertEqual({key: item[key] for key in work if key != "id"},
                                 {key: value for key, value in work.items() if key != "id"})
                failure, = context["failures"]["items"]
                self.assertEqual((failure["status"], failure["task"]), ("REPORTED", ident))
                self.assertEqual([row["statuses"] for row in context["failures"]["groups"]["items"]], [{"REPORTED": 1}])
                self.assertEqual(context["earlier_work"]["total"], 0)
                for reader, text in self.replies(name).items():
                    self.assertIn("REPORTED", text, reader)
                    self.assertIn(ident, text, reader)
                    self.assertNotIn("VERIFIED", text.replace("NOT_VERIFIED", ""), reader)
        page = self.page()
        self.assertEqual((page["searched"]["tasks"], page["context"]["reported_work"]["total"]), (3, 3))

    def test_a_cause_comes_with_its_correction_and_a_failure_text_is_no_cause(self):
        self.record(WORKS[0])
        self.record(WORKS[1])
        group, = self.page(WORKS[0]["object"])["context"]["failures"]["groups"]["items"]
        self.assertEqual((group["cause"], group["corrections"], group["failures"], group["failure_codes"]),
                         ("the switch reads the raw count", ["convert the count"], ["stop at 12 degrees"], ["E12"]))
        self.assertEqual((group["first"], group["last"], group["retries"]), (None, None, 0))
        context = self.page(WORKS[1]["object"])["context"]
        group, = context["failures"]["groups"]["items"]
        self.assertEqual((group["cause"], group["failures"]), (None, ["two dishes have no price"]))
        self.assertIn("holds no cause", next(row["reason"] for row in context["gaps"] if row["field"] == "failures.cause"))
        _, rows = self.expanded_hook(f"Audit the {WORKS[1]['object']}.")
        self.assertIn("two dishes have no price", [row.get("failure") for row in rows])

    def test_hook_keeps_public_history_when_private_publication_fails(self):
        name = WORKS[1]["object"]
        self.record(WORKS[1], open_points=["api_key=ZEBRA"])
        for prompt in (f"Audit the {name}.", f"{name}?", f"What happened with the {name}?"):
            with self.subTest(prompt=prompt):
                self.check_hook_storage_recovery(prompt)

    def check_hook_storage_recovery(self, prompt):
        reply, expected = self.expanded_hook(prompt)
        first = self.hook_projection(reply)
        self.assertEqual(first["recall"], [])
        self.assertTrue(first["more_references"])
        self.assertEqual({row["reference"]["id"] for row in expected}, {"reported:menu"})
        self.assertNotIn("ZEBRA", json.dumps((reply, expected)))

        with patch.object(disclosure, "_runtime", side_effect=OSError("no store")):
            early = self.hook_projection(self.callback(prompt))
        with patch.object(disclosure, "_volatile_root", return_value=self.root), patch.object(
                disclosure, "save", side_effect=OSError("cannot write the selected continuation")) as save:
            late = self.hook_projection(self.callback(prompt))
        save.assert_called_once()
        for projection in (early, late):
            self.assertEqual(projection["recall"], expected)
            self.assertEqual(projection["recall_total"], len(expected))
            self.assertFalse(projection["more_references"])
            self.assertEqual(projection["message_access"]["status"], "unavailable")
            self.assertNotIn("expand", projection["message_access"])
            self.assertNotIn("message_interpretation", projection)
            self.assertNotIn("ZEBRA", json.dumps(projection))
        command = shlex.split(first["recall_next"])[1:]
        recovered, = self.cli(*command)["context"]["reported_work"]["items"]
        self.assertEqual((recovered["task"], recovered["status"], recovered["authority"]),
                         ("reported:menu", "REPORTED", "NONE"))

    def test_hook_does_not_restore_history_from_a_stale_publication(self):
        for change in ("record removed", "harness access revoked"):
            self.record(WORKS[1])

            def invalidate_scope(*_):
                if change == "record removed":
                    with self.store.transaction() as state:
                        del state["reported_work"]["reported:menu"]
                else:
                    self.cli("control", "/eng_sk_harness off")
                raise OSError("cannot write the selected continuation")

            with self.subTest(change=change), patch.object(disclosure, "_volatile_root", return_value=self.root), \
                    patch.object(disclosure, "save", side_effect=invalidate_scope):
                reply = self.callback(f"Audit the {WORKS[1]['object']}.")
                self.assertNotIn("reported:menu", json.dumps(reply))
                projection = self.hook_projection(reply)
                self.assertEqual(projection["message_access"]["status"], "unavailable")
                self.assertNotIn("expand", projection["message_access"])

    def test_bounded_question_keeps_recall_when_private_storage_fails(self):
        self.record(WORKS[1], open_points=["api_key=ZEBRA"])
        prompt = f"What happened with the {WORKS[1]['object']}?"
        envelope = {"context_bytes": operations.MAX_HOOK_BYTES, "references": 1}
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            writable = self.callback(prompt, host_capabilities=envelope)
            access = self.hook_projection(writable)["message_access"]
            scoped = disclosure.recall(self.store, self.store.snapshot(), group="recall", **access["expand"]["arguments"])
            self.assertEqual((scoped["status"], scoped["total"]), ("FOUND", 2))
            with patch.object(disclosure, "save", side_effect=OSError("cannot write the selected continuation")):
                unavailable = self.callback(prompt, host_capabilities=envelope)
        for reply in (writable, unavailable):
            self.assertLessEqual(operations.hook_size(reply), envelope["context_bytes"])
            projection = self.hook_projection(reply)
            self.assertLessEqual(len(projection["recall"]), envelope["references"])
            self.assertEqual(projection["recall_total"], 2)
            self.assertTrue(projection["more_references"])
            self.assertNotIn("ZEBRA", json.dumps(reply))
        projection = self.hook_projection(unavailable)
        self.assertEqual(projection["message_access"]["status"], "unavailable")
        self.assertNotIn('"expand"', json.dumps(projection))
        recovered, = self.cli(*shlex.split(projection["recall_next"])[1:])["context"]["reported_work"]["items"]
        self.assertEqual((recovered["task"], recovered["status"]), ("reported:menu", "REPORTED"))

    def test_each_absent_value_has_a_name_and_no_value_is_invented(self):
        cases = (
            ({}, set(reported_work.FIELDS)),
            (dict(object="Door 3", files=[], failures=[], decisions=None), set(reported_work.FIELDS) - {"object", "files", "failures"}),
            (dict(checks=dict(passed=[]), failures=["no light"], decisions=["use a lamp"], counterexamples=["a dark room"]),
             set(reported_work.FIELDS) - {"checks", "failures", "decisions", "counterexamples"} | {
                 "checks.failed", "checks.not_run", "failures[0].cause", "failures[0].correction", "failures[0].code", "failures[0].time",
                 "decisions[0].reason", "decisions[0].alternatives", "counterexamples[0].input", "counterexamples[0].expected"}),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                code, reply, _ = self.raw(json.dumps(value))
                self.assertEqual((code, reply["status"], reply["state"], reply["revision"]), (0, "REPORTED", "RECORDED", 1))
                self.assertEqual({row["field"] for row in reply["missing"]}, expected)
                self.assertTrue(all(row["affects"] and "reason" not in row for row in reply["missing"]))
                shown = self.cli("status", reply["id"])
                self.assertEqual({key: shown[key] for key in reported_work.FIELDS if key in shown},
                                 {key: item for key, item in value.items() if item is not None})
                self.assertEqual(shown["missing"], reply["missing"])
                self.assertEqual(self.stored()[reply["id"]]["revisions"][0]["given"], value)

    def test_an_unusable_value_stays_and_has_a_reason(self):
        value = dict(object=7, goal=" ", files="a.py", checks=["all"], open_points={}, failures=[3, dict(cause=["x"])], decisions="one",
                     status="VERIFIED", authority="ALL", verified=True, continues="absent", extra=1)
        reply = self.record(value, id="odd")
        reasons = {row["field"]: row.get("reason") for row in reply["missing"]}
        for name in ("object", "goal", "files", "checks", "open_points", "failures[0]", "failures[1].cause", "decisions", "continues"):
            self.assertTrue(reasons[name], name)
        self.assertEqual(set(reply["unknown_fields"]), {"status", "authority", "verified", "extra"})
        self.assertEqual((reply["status"], reply["authority"]), ("REPORTED", "NONE"))
        self.assertEqual(self.stored()["reported:odd"]["revisions"][0]["given"], value)
        page = self.page()
        self.assertEqual([row["status"] for row in page["context"]["reported_work"]["items"]], ["REPORTED"])
        self.assertIn("REPORTED", session_start.recorded_work(self.project))

    def test_a_correction_adds_a_revision_and_keeps_the_earlier_ones(self):
        first = self.record(WORKS[0])
        before = json.dumps(self.stored()["reported:winch"]["revisions"][0])
        journal = self.journal.read_bytes()
        self.assertEqual([self.record(WORKS[0])[key] for key in ("state", "revision")], ["UNCHANGED", 1])
        self.assertEqual(self.record(id="reported:winch", goal=WORKS[0]["goal"])["state"], "UNCHANGED")
        self.assertEqual(self.journal.read_bytes(), journal)
        second = self.record(id="winch", result="The gate stops at 89 degrees.", corrects=1)
        third = self.record(id="winch", commit=None, corrects=1)
        self.assertEqual([(row["state"], row["revision"]) for row in (first, second, third)],
                         [("RECORDED", 1), ("CORRECTED", 2), ("CORRECTED", 3)])
        self.assertNotIn("later_revisions", second)
        self.assertEqual(third["later_revisions"], [2])
        self.assertIn("commit", [row["field"] for row in third["missing"]])
        shown = self.cli("status", "reported:winch")
        self.assertEqual((shown["result"], shown["goal"], "commit" in shown), ("The gate stops at 89 degrees.", WORKS[0]["goal"], False))
        record, = self.cli("status", "reported:winch", "--detail", "record")["records"]
        self.assertEqual(record["record"], self.stored()["reported:winch"])
        self.assertEqual(json.dumps(record["record"]["revisions"][0]), before)
        self.assertEqual(self.page(WORKS[0]["object"])["context"]["reported_work"]["items"][0]["revision"], 3)
        self.assertEqual({row["field"]: row.get("reason") for row in self.record(id="winch", date="x", corrects=9)["missing"]}["corrects"],
                         "the record had no revision with this number")

    def test_a_repeated_call_without_an_id_cancels_no_correction(self):
        value = dict(object="Door 3", result="open")
        first = self.record(value)
        self.record(id=first["id"], result="closed")
        again = self.record(value)
        self.assertEqual((again["id"], again["state"], again["revision"]), (first["id"], "UNCHANGED", 2))
        self.assertEqual(self.cli("status", first["id"])["result"], "closed")

    def test_an_id_with_a_path_or_a_protected_word_stays_complete_with_a_warning(self):
        for name in ("/opt/work", "../work", "password=V7"):
            with self.subTest(name=name), checks.collected_warnings() as warnings:
                self.assertEqual(reported_work.record_id(name, re.compile("(?!)")), "reported:" + name)
                self.assertIn("it holds a path out of the project or a protected word", warnings[0])
        self.assertEqual(self.record(id="../work", result="open")["id"], "reported:../work")
        self.assertIn("reported:../work", self.stored())

    def test_each_refusal_leaves_the_journal(self):
        self.record(WORKS[0])
        before = self.journal.read_bytes()
        for text in ("", "{", "[]", '"a"', '{"goal": "a", "goal": "b"}', '{"failures": [{"cause": "a", "cause": "b"}]}', '{"result": NaN}',
                     '{"result": 1e999}', '{"result": "\\ud800"}', b"\xff", '{"id": ""}', '{"id": 4}', '{"id": "a\\nb"}', '{"id": "reported:"}',
                     "[" * 50000):
            with self.subTest(text=text[:40]):
                code, reply, error = self.raw(text)
                self.assertEqual((code, reply, error["status"]), (2, {}, "BLOCKED"))
                self.assertTrue(error["reason"])
        code, _, error = self.raw(json.dumps(dict(id="winch", result="other")), "--session", "two")
        self.assertEqual((code, "another session" in error["reason"]), (2, True))
        self.assertEqual(self.journal.read_bytes(), before)
        self.cli("control", "/eng_sk_harness off")
        before = self.journal.read_bytes()
        self.assertEqual(self.raw('{"id": "late"}')[0], 2)
        self.assertEqual(self.journal.read_bytes(), before)


class AuthorityTests(Reported):
    def test_no_command_of_the_launcher_runs_or_reuses_a_record(self):
        self.record(WORKS[0], status="VERIFIED", operation="audit", output_digest="0" * 64)
        before = self.journal.read_bytes()
        for arguments in (("resume",), ("recover",), ("cancel",), ("recall", "--task")):
            with self.subTest(arguments=arguments):
                done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), *arguments, "reported:winch"],
                                      cwd=self.project, capture_output=True, text=True, timeout=30)
                self.assertEqual(done.returncode, 2)
                self.assertIn("reported work", json.loads(done.stderr)["reason"])
        self.assertEqual(self.journal.read_bytes(), before)
        state = self.store.snapshot()
        self.assertEqual(state["jobs"], {})
        self.assertEqual(self.cli("inspect")["jobs"], {})
        request = dict(request_id="new", input={"value": 1}, conditions=dict(object=WORKS[0]["object"]))
        self.assertEqual(operations.prior_lookup_receipts(self.store, state, "audit", request, None, None), {})
        scope = dict(object=WORKS[0]["object"])
        self.assertEqual(operations.recall_projection(self.store, state, scope)["references"], [])

    def test_the_launcher_refuses_a_request_id_of_a_record(self):
        with self.assertRaisesRegex(ValueError, "choose another request ID"):
            operations.prepare(self.store, "audit", dict(request_id="reported:winch", input={}))
        with self.assertRaisesRegex(ValueError, "completed receipt|unavailable|unknown"):
            self.record(WORKS[0])
            operations.prepare(self.store, "audit", dict(request_id="next", input={}, recheck=dict(
                reason="again", previous_request_id="reported:winch")))

    def test_causes_of_the_launcher_and_of_a_record_stand_in_one_group(self):
        cause = WORKS[0]["failures"][0]["cause"]
        self.add("run", gap=cause, name=WORKS[0]["object"])
        self.write(self.state)
        self.record(WORKS[0])
        self.record(id="later", object=WORKS[0]["object"], continues="winch", failures=[dict(cause=cause)])
        related = operations.related_recall(self.store, self.store.snapshot(), f"Audit the {WORKS[0]['object']}.")
        group, = related["causes"]
        self.assertEqual((group["runs"], group["attempts"], group["retries"], group["statuses"]), (2, 3, 1, {"FAILED": 1, "REPORTED": 2}))
        self.assertEqual(group["corrections"], ["convert the count"])
        self.assertNotIn("continues", [row["field"] for row in self.cli("status", "reported:later")["missing"]])

    def test_a_project_without_a_record_keeps_its_replies(self):
        self.add("run", gap="no unit")
        context = self.context()
        self.assertEqual(context["reported_work"], dict(total=0, items=[]))
        group, = context["failures"]["groups"]["items"]
        self.assertFalse({"failures", "corrections"} & group.keys())
        self.assertNotIn("reported", session_start.recorded_work(self.project))


class PrivacyTests(Reported):
    def test_no_reader_shows_a_path_or_an_access_value(self):
        hidden = ("/Users/someone/ZEBRA", "api_key=ZEBRA", "the password is ZEBRA", "db_pass=ZEBRA")
        for number, text in enumerate(hidden):
            name = f"Valve V{number}"
            value = dict(id=f"v{number}", object=name, goal=text, kind=text, files=["src/a.py", text], result=dict(out=[text]),
                         checks=dict(passed=[text], failed=["seal"], not_run=[]), open_points=[text, "no gauge"], sources=[text],
                         failures=[dict(failure=text, cause=text, correction=text, code=text, time=text)],
                         decisions=[dict(decision=text, reason=text, alternatives=[text])],
                         counterexamples=[dict(reason=text, input={"path": text}, expected=text)],
                         commit=text, date=text, continues=text, other=text)
            with self.subTest(text=text):
                reply = self.record(value)
                self.assertEqual(self.cli("status", reply["id"])["goal"], text)
                for reader, shown in self.replies(name).items():
                    self.assertNotIn("ZEBRA", shown, reader)
                    self.assertIn("REPORTED", shown, reader)
                context = self.page(name)["context"]
                item = next(row for row in context["reported_work"]["items"] if row["task"] == reply["id"])
                self.assertEqual((item["files"], item["open_points"], item["checks"]["failed"]), (["src/a.py"], ["no gauge"], ["seal"]))
                named = {row["field"]: row for row in context["gaps"] if row.get("task") == reply["id"]}
                self.assertIn("reported_work.goal", named)
                self.assertIn("--detail record", named["reported_work.goal"]["search"])

    def test_a_private_object_is_named_and_a_protected_word_alone_is_a_name(self):
        reply = self.record(id="far", object="Drawing /Users/someone/ZEBRA")
        self.assertIn("no recall shows it", next(row["reason"] for row in reply["missing"] if row["field"] == "object"))
        for shown in (json.dumps(self.page()), session_start.recorded_work(self.project)):
            self.assertNotIn("ZEBRA", shown)
            self.assertIn("reported:far", shown)
        self.record(id="reset", object="Token refresh service")
        self.assertEqual(self.page("Token refresh service")["context"]["reported_work"]["total"], 1)

    def test_a_file_out_of_the_project_stays_in_the_record(self):
        self.record(id="files", object="Valve V9", files=["src/a.py", "../other/b.py", "/opt/c.py", "~/d.py"])
        item, = self.page("Valve V9")["context"]["reported_work"]["items"]
        self.assertEqual(item["files"], ["src/a.py"])

    def test_each_path_out_of_the_project_stays_in_the_record(self):
        paths = ("/opt/ZEBRA/x", "/Volumes/ZEBRA/x", "/srv/ZEBRA", "/data/ZEBRA/x", "D:/ZEBRA/x", "~/ZEBRA/x", "../ZEBRA/x", "~ZEBRA/x",
                 "\\\\host\\ZEBRA")
        names = ("Boiler burner", "Crane hook", "Lathe chuck", "Pump seal", "Door lock", "Kiln fan", "Tank gauge", "Belt motor", "Lamp relay")
        texts = [form.format(path) for path in paths for form in ("log in {}", "{}", "first line\n{}", "日志{}", "run >{}")]
        for number, place in enumerate(range(0, len(texts), 5)):
            some, name = texts[place:place + 5], names[number]
            with self.subTest(path=paths[number]):
                for part, text in enumerate(some):
                    self.record(id=f"v{number}-{part}", object=name, goal=text, result=dict(out=text) if part else text,
                                sources=[text, "drawing 7"], open_points=[text], decisions=[dict(decision=text, reason=text)],
                                failures=[dict(failure=text, cause=text, correction=text, code=text)],
                                counterexamples=[dict(reason=text, input=text)])
                for reader, shown in self.replies(name).items():
                    self.assertNotIn("ZEBRA", shown, reader)
                    if reader in ("recall", "every", "delegate"):  # The hook and the start text have a size limit.
                        self.assertIn(f"reported:v{number}-0", shown, reader)
                context = self.page(name)["context"]
                self.assertEqual([row["sources"] for row in context["reported_work"]["items"]], [["drawing 7"]] * 5)
                named = [row["task"] for row in context["gaps"] if row["field"] == "reported_work.goal"]
                self.assertEqual(sorted(named), [f"reported:v{number}-{part}" for part in range(5)])
        self.record(id="far", object="Drawing /opt/ZEBRA/thing")
        for shown in (json.dumps(self.page()), session_start.recorded_work(self.project)):
            self.assertNotIn("ZEBRA", shown)

    def test_a_text_with_a_slash_and_no_path_out_of_the_project_stays_readable(self):
        texts = ["GET /api/orders gives 200", "about ~3/4 of the rows", "read ./data/a.csv and src/data/b.csv", "https://example.org/data/x",
                 "$(ROOT)/data/x and ${ROOT}/opt/x", "tests/*/data/a.json", "12 N/mm and/or 3 km/h", "wait ... / then go"]
        self.record(id="open", object="Orders /api/orders", open_points=texts, sources=["https://example.org/opt/x"])
        item, = self.page()["context"]["reported_work"]["items"]
        self.assertEqual((item["object"], item["open_points"], item["sources"]), ("Orders /api/orders", texts, ["https://example.org/opt/x"]))

    def test_a_source_with_an_absolute_path_stays_in_the_record(self):
        self.record(id="sources", object="Valve V9", sources=["/work/ZEBRA/a.pdf", "drawing 7"])
        self.assertEqual(self.page("Valve V9")["context"]["reported_work"]["items"][0]["sources"], ["drawing 7"])


class SessionAndDefectTests(Reported):
    def test_another_session_receives_a_count_and_no_text(self):
        self.record(WORKS[0], "--session", "one")
        page = self.page(WORKS[0]["object"])
        self.assertEqual((page["context"]["reported_work"]["total"], page["other_sessions"]["statuses"]), (0, {"REPORTED": 1}))
        self.assertNotIn("reported:winch", json.dumps(page))
        self.assertIn("--session one recall", page["other_sessions_next"][0]["command"])
        self.cli("status", "reported:winch", success=False)
        self.assertEqual(self.record(dict(WORKS[0], id=None))["state"], "RECORDED")

    def test_a_defective_record_leaves_the_others(self):
        self.record(WORKS[1])
        good = self.stored()
        entry = good["reported:menu"]
        own = {key: entry[key] for key in ("project", "actor", "session")}
        for name, defect in dict(text="lost", empty=dict(own, revisions=[]), number=dict(own, revisions=[dict(revision=4, given={}, recorded_at=1)]),
                                 given=dict(own, revisions=[dict(revision=1, given=[], recorded_at=1)]), owner=dict(entry, actor=None)).items():
            with self.subTest(name):
                state = json.loads(self.journal.read_text())
                state["reported_work"] = {**good, "reported:bad": defect}
                self.write(state)
                for reader, shown in self.replies(WORKS[1]["object"]).items():
                    self.assertIn("reported:menu", shown, reader)
                self.assertTrue(any("malformed reported record" in row for row in self.page()["diagnostics"]))
                self.assertEqual(self.raw('{"id": "bad", "goal": "x"}')[0], 2)
        for defect in ([], "x", None):
            with self.subTest(map=defect):
                state["reported_work"] = defect
                self.write(state)
                self.assertIn("malformed map of the reported work", self.page()["diagnostics"])
                self.assertEqual(self.raw("{}")[0], 2)

    def test_a_deep_value_is_named_and_leaves_the_other_records(self):
        self.record(WORKS[1])
        for number, (levels, field) in enumerate(((1100, "result"), (9000, "result"), (3000, "decisions"), (1100, "checks"))):
            with self.subTest(levels=levels, field=field):
                name = f"Gate G{number}"
                deep = "[" * levels + "]" * levels
                code, reply, _ = self.raw(f'{{"id": "deep{number}", "object": "{name}", "goal": "close", "{field}": '
                                          + (f'{{"passed": ["leaf 3 of 3", {deep}]}}}}' if field == "checks" else deep + "}"))
                self.assertEqual((code, reply["status"]), (0, "REPORTED"))
                for reader, shown in self.replies(name).items():
                    self.assertIn(f"reported:deep{number}", shown, reader)
                context = self.page(name)["context"]
                item, = context["reported_work"]["items"]
                self.assertEqual(item["goal"], "close")
                if field == "checks":
                    self.assertEqual(item["checks"]["passed"][0], "leaf 3 of 3")
                gap, = [row for row in context["gaps"] if row["field"].startswith(f"reported_work.{field}")]
                self.assertIn("more than 200", gap["reason"])
                self.assertIn("--detail record", gap["search"])
                self.assertIn("reported:menu", [row["task"] for row in self.page()["context"]["reported_work"]["items"]])

    def test_the_depth_of_a_reply_has_one_boundary(self):
        def nested(levels):
            value = []
            for _ in range(levels - 1):
                value = [value]
            return value

        for levels, names in ((203, []), (204, ["result[0][0][0]"])):
            with self.subTest(levels=levels):
                shown, withheld, deep = reported_work.readable_parts(dict(result=nested(levels)), operations.PRIVATE_TEXT)
                self.assertEqual((withheld, deep), ([], names))
                self.assertEqual(shown["result"] == nested(levels), not names)

    def test_a_journal_without_the_map_accepts_a_record(self):
        self.add("run", gap="no unit")
        del self.state["reported_work"]
        self.write(self.state)
        before = json.loads(self.journal.read_text())
        self.record(WORKS[2])
        after = json.loads(self.journal.read_text())
        self.assertEqual({key: after[key] for key in before}, before)

    def test_an_old_task_with_the_id_of_a_record_stays_visible(self):
        self.record(WORKS[2])
        state = json.loads(self.journal.read_text())
        state["jobs"]["reported:sensor"] = dict(self.job("reported:sensor", scope=dict(object="Old pump"), status="FAILED"), gap="no oil")
        self.write(state)
        self.assertEqual(self.cli("status", "reported:sensor", success=False)["status"], "FAILED")
        page = self.page("Old pump")
        self.assertEqual(page["context"]["failures"]["items"][0]["cause"], "no oil")
        self.assertTrue(any("has the ID of the reported record" in row for row in page["diagnostics"]))

    def test_a_launcher_task_with_the_status_reported_is_no_record(self):
        self.add("odd", "REPORTED")
        self.write(self.state)
        self.record(WORKS[2])
        page = self.page()
        self.assertEqual((page["searched"]["tasks"], page["context"]["reported_work"]["total"]), (2, 1))
        self.assertIn("reported:sensor", session_start.recorded_work(self.project))

    def test_many_records_give_their_count(self):
        code = ("import sys; from harness import operations; from harness.state import Store\n"
                "for number in range(60): operations.record_work(Store('.'), dict(id=f'n{number}', object='Lock L4', result='r' * 400, "
                "failures=[dict(cause=f'cause {number} ' + 'c' * 200)]))")
        subprocess.run([sys.executable, "-B", "-c", code], cwd=self.project, env=dict(os.environ, PYTHONPATH=str(ROOT)), check=True)
        text = session_start.recorded_work(self.project)
        value = json.loads(text.split("\n")[0].removeprefix(session_start.RECORDED))
        self.assertEqual(len(value["reported"]) + value["reported_omitted"], 60)
        self.assertEqual(len(value["failures"]) + value["failures_omitted"], 60)
        self.assertEqual(value["reported"][0]["task"], "reported:n59")
        reported = self.page("Lock L4", "--limit", "5")["context"]["reported_work"]
        self.assertEqual((reported["total"], len(reported["items"]), "--limit all" in reported["more"]), (60, 5, True))
        self.assertIn("recall_next", self.prompt("Lock L4"))


class ReplacedTests(Reported):
    """The writer of a later record names the replaced one. Both stay, and each reader shows which one is later."""
    SEAT = "Spindle bearing seat"

    def items(self, name=SEAT):
        return {row["task"].removeprefix(reported_work.PREFIX): row for row in self.page(name)["context"]["reported_work"]["items"]}

    def test_each_reader_marks_the_replaced_result_and_gives_the_present_one_first(self):
        works = (("seat", "Spindle bearing seat", "The interference is 12 um.", "The interference is 18 um."),
                 ("shell", "Lamp shade shell", "The wall is 0.8 mm.", "The wall is 1.2 mm."),
                 ("moss", "Moss species key", "The key has 40 taxa.", "The key has 41 taxa."))
        for name, title, old, new in works:
            self.record(id=f"{name}-1", object=title, result=old)
            reply = self.record(id=f"{name}-2", object=title, result=new, replaces=f"{name}-1")
            self.assertEqual((reply["unknown_fields"], [row for row in reply["missing"] if row["field"] == "replaces"]), ([], []))
            self.record(id=f"{name}-2", result=new + " Second reading.")
        for name, title, old, new in works:
            with self.subTest(name):
                mark = [dict(task=f"reported:{name}-2", revision=2, status="REPORTED")]
                rows = self.page(title)["context"]["reported_work"]["items"]
                self.assertEqual([(row["task"], row["result"], row.get("replaced_by")) for row in rows],
                                 [(f"reported:{name}-2", new + " Second reading.", None), (f"reported:{name}-1", old, mark)])
                _, hook = self.expanded_hook(f"Audit the {title}.")
                self.assertEqual([(row["reference"]["id"], row.get("replaced_by")) for row in hook],
                                 [(f"reported:{name}-2", None), (f"reported:{name}-1", mark)])
                handed = self.handed(title)["reported_work"]["items"]
                self.assertEqual([row.get("replaced_by") for row in handed], [None, mark])
        start = json.loads(session_start.recorded_work(self.project).split("\n")[0].removeprefix(session_start.RECORDED))
        self.assertEqual([bool(row.get("replaced_by")) for row in start["reported"]], [False] * 3 + [True] * 3)

    def test_two_results_that_disagree_without_a_link_both_stay_without_a_mark(self):
        self.record(id="a", object=self.SEAT, result="12 um")
        self.record(id="b", object=self.SEAT, result="18 um")
        self.assertEqual({name: "replaced_by" in row for name, row in self.items().items()}, {"a": False, "b": False})

    def test_a_link_without_an_effect_has_a_reason_and_gives_no_mark(self):
        self.record(id="other", object=self.SEAT)
        entry = json.loads(self.journal.read_text())
        entry["reported_work"]["reported:other"]["session"] = "another session"
        self.journal.write_text(json.dumps(entry))
        for ident, value, fields in (("unknown", "nobody", ["replaces"]), ("own", "reported:own", ["replaces"]), ("foreign", "other", ["replaces"]),
                                     ("number", [7, "nobody"], ["replaces[0]", "replaces[1]"])):
            with self.subTest(ident):
                missing = [row for row in self.record(id=ident, object=self.SEAT, replaces=value)["missing"] if row["field"].startswith("replaces")]
                self.assertEqual([row["field"] for row in missing], fields)
                self.assertTrue(all(row["reason"] for row in missing))
        self.assertFalse([name for name, row in self.items().items() if "replaced_by" in row])

    def test_records_that_replace_each_other_get_no_mark_and_one_gap(self):
        self.record(id="a", object=self.SEAT, replaces="c")
        self.record(id="b", object=self.SEAT, replaces=["a", "old"])
        self.record(id="old", object=self.SEAT)
        reply = self.record(id="c", object=self.SEAT, replaces="b")
        self.assertIn("reported:a, reported:b, reported:c", next(row["reason"] for row in reply["missing"] if row["field"] == "replaces"))
        context = self.page(self.SEAT)["context"]
        marked = {row["task"]: [later["task"] for later in row["replaced_by"]] for row in context["reported_work"]["items"] if "replaced_by" in row}
        self.assertEqual(marked, {"reported:old": ["reported:b"]})
        gap, = [row for row in context["gaps"] if row["field"] == "reported_work.replaces"]
        self.assertEqual(gap["tasks"], ["reported:a", "reported:b", "reported:c"])

    def test_a_long_chain_reads_each_record_a_fixed_number_of_times(self):
        store = SimpleNamespace(key="p", actor="a", session="s")
        for count in (50, 500):
            rows = {f"reported:{number}": dict(project="p", actor="a", session="s", revisions=[dict(
                revision=1, recorded_at=number, given=dict(object=self.SEAT, replaces=str(number - 1)), corrects=None)]) for number in range(count)}
            state = dict(jobs={}, active={}, reported_work=rows)
            with patch.object(reported_work, "replaced_tasks", wraps=reported_work.replaced_tasks) as read:
                operations.readable_journal(store, state)
                marks, circles = reported_work.replacements(store, state)
            self.assertLessEqual(read.call_count, 2 * count)
            self.assertEqual((len(marks), circles), (count - 1, []))

    def test_spaces_around_an_id_change_no_link_and_give_no_gap(self):
        self.record(id="a", object=self.SEAT, failures=[dict(failure="loose", cause="the ring is cold", correction="heat it")])
        reply = self.record(id="b", object=self.SEAT, replaces=" a ", continues=" a ", failures=[
            dict(failure="loose", cause="nobody heated the ring", correction="heat it", same_cause_as=" reported:a ")])
        self.assertEqual([row for row in reply["missing"] if "id" in row], [])
        context = self.page(self.SEAT)["context"]
        self.assertEqual([row["task"] for row in self.items()["a"]["replaced_by"]], ["reported:b"])
        self.assertEqual([row["runs"] for row in context["failures"]["groups"]["items"]], [1])
        self.assertEqual(sorted(context["failures"]["groups"]["items"][0]["tasks"]), ["reported:a", "reported:b"])

    def test_a_replaced_launcher_task_keeps_its_status_and_gets_the_mark_in_the_recall(self):
        self.add("run-1", "FAILED", "the probe is cold", name=self.SEAT)
        self.write(self.state)
        before = self.cli("status", "run-1", success=False)
        self.record(id="hand", object=self.SEAT, result="18 um", replaces="run-1")
        self.assertEqual(self.cli("status", "run-1", success=False), before)
        failure = next(row for row in self.page(self.SEAT)["context"]["failures"]["items"] if row["task"] == "run-1")
        self.assertEqual([row["task"] for row in failure["replaced_by"]], ["reported:hand"])

    def test_an_earlier_record_with_the_field_takes_effect(self):
        self.record(id="a", object=self.SEAT)
        self.record(id="b", object=self.SEAT)
        state = json.loads(self.journal.read_text())
        state["reported_work"]["reported:b"]["revisions"][0]["given"]["replaces"] = "a"
        self.journal.write_text(json.dumps(state))
        self.assertIn("replaced_by", self.items()["a"])


class SameCauseTests(Reported):
    def groups(self, *causes, name="Kiln door", **links):
        for number, cause in enumerate(causes):
            self.record(id=f"k{number}", object=name, failures=[dict(failure=f"f{number}", cause=cause, correction=f"c{number}", **(
                dict(same_cause_as=links[f"k{number}"]) if f"k{number}" in links else {}))])
        context = self.page(name)["context"]
        return [(row["cause"], row["runs"]) for row in context["failures"]["groups"]["items"]], context

    def test_another_form_of_one_text_is_one_cause(self):
        found, context = self.groups("The seal is cold.", "the  seal is cold", "the seal is cold")
        self.assertEqual(found, [("The seal is cold.", 3)])
        group, = context["failures"]["groups"]["items"]
        self.assertEqual((sorted(group["corrections"]), len(group["causes"])), (["c0", "c1", "c2"], 3))
        _, rows = self.expanded_hook("Audit the Kiln door.")
        self.assertIn(3, [row.get("runs") for row in rows])

    def test_a_unit_with_another_capital_letter_is_another_cause(self):
        self.assertEqual(sorted(self.groups("the heater gives 5 mW", "the heater gives 5 MW")[0]),
                         [("the heater gives 5 MW", 1), ("the heater gives 5 mW", 1)])

    def test_a_short_first_word_joins_and_a_unit_stays_apart(self):
        for one, other in (("Le jeu est faux", "le jeu est faux"), ("L'huile est froide.", "l'huile est froide"), ("Es fehlt ein Ring", "es fehlt ein Ring"),
                           ("Test 3: La vis manque", "test 3: la vis manque")):
            self.assertEqual(operations.cause_form(one), operations.cause_form(other))
        for one, other in (("Mg is absent", "mg is absent"), ("Nm is the wrong unit", "nm is the wrong unit"), ("V is wrong", "v is wrong"),
                           ("T' is wrong", "t' is wrong"), ("the part is 5 Le", "the part is 5 le")):
            self.assertNotEqual(operations.cause_form(one), operations.cause_form(other))
        self.assertEqual(self.groups("Le jeu est faux", "le jeu est faux")[0], [("Le jeu est faux", 2)])

    def test_a_link_joins_two_causes_in_other_words(self):
        found, context = self.groups("the seal is cold", "nobody heated the ring", "the door is bent", k1="k0")
        self.assertEqual(found, [("the door is bent", 1), ("the seal is cold", 2)])
        self.assertEqual(context["failures"]["groups"]["items"][1]["causes"], ["the seal is cold", "nobody heated the ring"])

    def test_a_link_without_an_own_cause_takes_the_named_one(self):
        self.assertEqual(self.groups("the seal is cold", None, k1="reported:k0")[0], [("the seal is cold", 2)])

    def test_a_link_without_an_effect_has_a_reason(self):
        self.record(id="many", object="Kiln door", failures=[dict(cause="one"), dict(cause="two")])
        found, context = self.groups("the seal is cold", "the door is bent", k0="nobody", k1="many")
        self.assertEqual(len(found), 4)
        missing = {row["task"]: [gap["field"] for gap in row["missing"] if "same_cause_as" in gap["field"]]
                   for row in context["reported_work"]["items"]}
        self.assertEqual(missing, {"reported:k0": ["failures[0].same_cause_as"], "reported:k1": [], "reported:many": []})
        gap, = [row for row in context["gaps"] if row["field"] == "failures.same_cause_as"]
        self.assertIn("holds 2 readable causes", gap["reason"])


class UserCorrectionTests(Reported):
    def reply(self, prompt, **event):
        return self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt, **event)) or {}

    def order(self, prompt):
        """Return the object of the hook reply that holds the order, or None."""
        text = self.reply(prompt).get("hookSpecificOutput", {}).get("additionalContext", "")
        place = text.rfind(": {", 0, text.find('"store_correction":') + 1)
        return json.loads(text[place + 2:]) if place >= 0 and '"store_correction":' in text else None

    def test_a_message_that_corrects_the_assistant_gives_the_order(self):
        self.record(WORKS[0])
        for prompt in ("You changed the wrong file.", "You forgot the unit in the table. Audit the Harbor gate winch.",
                       "Tu t'es trompé de fichier."):
            with self.subTest(prompt):
                journal = self.journal.read_bytes()
                self.assertIn("eng_sk record", self.order(prompt)["store_correction"])
                self.assertEqual(self.journal.read_bytes(), journal)

    def test_another_message_gives_no_order(self):
        self.record(WORKS[0])
        for prompt in ("Audit the Harbor gate winch.", "The controller corrects the wrong angle.", "thanks", "/eng_sk_status"):
            with self.subTest(prompt):
                self.assertNotIn("store_correction", json.dumps(self.reply(prompt)))

    def test_the_order_stays_in_a_full_reply_and_takes_no_rule(self):
        for number in range(40):
            self.record(id=f"w{number}", object="Harbor gate winch", result="r" * 200, failures=[dict(cause=f"cause {number}")])
        prompt = "You forgot the unit. Review the drawing of the Harbor gate winch."
        limit = {"context_bytes": operations.MAX_HOOK_BYTES}
        reply = self.reply(prompt, host_capabilities=limit)
        self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
        self.assertIn("store_correction", self.order(prompt))
        text = reply["hookSpecificOutput"]["additionalContext"]
        self.assertIn('"recall_next":', text)
        operation = (operations.classify_prompt(prompt) or {}).get("operation") or "review"
        job = dict(self.job("winch-check", scope={"object": "Harbor gate winch"}), operation=operation)
        with self.store.transaction() as state:
            state["jobs"]["winch-check"] = job
        conflict = operations.record_conflict(self.store, dict(
            conflict=True, fingerprint="f" * 64, differing_fields=["angle.value"], alternatives=[
                dict(outcome_digest=mark * 64, outcome={"angle": {"value": angle}}, sources=[dict(id=mark, digest=mark * 64)])
                for mark, angle in (("a", 12), ("b", 90))]), job=job)["id"]
        for number in range(25):
            operations.record_conflict_decision(self.store, dict(
                event_id=f"approve-{number}", action="rule_approve", rule_id=f"rule-{number}", rule=dict(
                    project=self.store.key, domain="engineering", operation=operation, field=f"result.{number}", purpose="unspecified",
                    conditions={}, exclusions=[], source_priority=["original"], continuation_limit="draft", revision=1, expiry=4102444800,
                    rationale="a rule", owner="operator")))
        limit["references"] = 8
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            with_order = self.callback(prompt, host_capabilities=limit)
            with patch.object(operations, "with_correction", side_effect=lambda store, prompt, answer: answer()):
                plain = self.callback(prompt, host_capabilities=limit)
            with patch.object(disclosure, "save", side_effect=OSError("cannot write the selected continuation")):
                unavailable = self.callback(prompt, host_capabilities=limit)
        self.assertNotIn('"store_correction"', json.dumps(plain))
        for reply in (with_order, plain, unavailable):
            self.assertLessEqual(operations.hook_size(reply), limit["context_bytes"])

        projected = [self.hook_projection(reply) for reply in (with_order, plain, unavailable)]
        self.assertEqual(projected[2]["message_access"]["status"], "unavailable")
        self.assertNotIn('"expand"', json.dumps(projected[2]))
        command = shlex.split(projected[0]["recall_next"])[1:]
        complete = self.cli(*command)
        self.assertEqual({row["reference"]["id"] for row in complete["required"]},
                         {f"rule-{number}" for number in range(25)} | {conflict})
        for kind, field, total in (("decision-rule", "recall_rules_omitted", 25),
                                   ("conflict", "recall_conflicts_omitted", 1)):
            shown = []
            for projection in projected:
                self.assertEqual(projection["recall_next"], projected[0]["recall_next"])
                self.assertEqual(projection["recall_total"], complete["total"])
                self.assertLessEqual(len(projection["recall"]), limit["references"])
                references = [row["reference"] for row in projection["recall"] if row["reference"]["kind"] == kind]
                self.assertEqual(len(references) + projection.get(field, 0), total)
                expected = [row["reference"] for row in complete["required"] if row["reference"]["kind"] == kind]
                self.assertEqual(references, expected[:len(references)])
                shown.append(references)
            self.assertEqual(shown[0], shown[1])

    def test_a_hook_that_is_off_gives_no_order(self):
        self.cli("control", "/eng_sk_harness off")
        self.assertNotIn("store_correction", json.dumps(self.reply("You changed the wrong file.")))


class ConcurrentTests(Reported):
    def test_writers_at_the_same_time_lose_no_record_and_no_field(self):
        self.record(id="shared", object="Lock L4")
        code = ("import sys; from harness import operations; from harness.state import Store\nname = sys.argv[1]\n"
                "for number in range(5):\n    operations.record_work(Store('.'), dict(id=f'{name}-{number}', object='Lock L4'))\n"
                "    operations.record_work(Store('.'), dict(id='shared', corrects=1, **{name: f'{number}'}))\n")
        running = [subprocess.Popen([sys.executable, "-B", "-c", code, name], cwd=self.project, env=dict(os.environ, PYTHONPATH=str(ROOT)))
                   for name in ("goal", "commit", "date", "kind")]
        self.assertEqual([process.wait(60) for process in running], [0] * 4)
        stored = self.stored()
        self.assertEqual(len(stored), 21)
        rows = stored["reported:shared"]["revisions"]
        self.assertEqual([row["revision"] for row in rows], list(range(1, 22)))
        self.assertEqual({key: value for key, value in reported_work.present(stored["reported:shared"]).items() if key != "object"},
                         dict.fromkeys(("goal", "commit", "date", "kind"), "4"))


if __name__ == "__main__":
    unittest.main()

"""Instructions that depend on the kind of work, permissions of a request, delegated work and its check."""

import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from harness import checks, delegation, operations, requests
from harness.state import digest
import test_functional_recall

ROOT = Path(__file__).resolve().parents[1]
WIRE_CAP = 4096


def instructions(text):
    """Return the field `work` of a hook text, from its line or from its route."""
    if "Work instructions: " in text:
        return json.loads(text.split("Work instructions: ", 1)[1].splitlines()[0])
    return json.loads(text.split("Routing decision: ", 1)[1])["work"]


def states(work, *wanted):
    return {name: row["state"] for name, row in work["permissions"].items() if row["state"] != "not_stated" or name in wanted}


class RequestWork(unittest.TestCase):
    """The words of a request give kinds and permissions. One permission never sets another one."""

    def kinds(self, cases):
        for prompt, expected in cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(operations.request_work(prompt)["kinds"], expected)

    def permissions(self, cases):
        for prompt, expected in cases:
            with self.subTest(prompt=prompt):
                self.assertEqual(states(operations.request_work(prompt)), expected)

    def test_each_kind_in_english_and_french(self):
        self.kinds((
            ("Measure the ripple of the supply S1.", ["measurement"]),
            ("Benchmark the parser with 10000 rows.", ["measurement"]),
            ("Time the import of table T4.", ["measurement"]),
            ("Investigate the drift of sensor H7.", ["investigation"]),
            ("Find the cause of the leak at flange F2.", ["investigation"]),
            ("Why does the pump lose pressure?", ["investigation"]),
            ("Inspect the weld W4.", ["review"]),
            ("Can you check the wiring of E4?", ["review"]),
            ("Do a complete review of panel E4.", ["review"]),
            ("Draft a specification for the hoist H2.", ["writing"]),
            ("Document the interface of the importer.", ["writing"]),
            ("EXECUTE the correction of the bracket drawing.", ["execution"]),
            ("Delete the obsolete drawing of bracket B7.", ["execution"]),
            ("Mesure la vibration du moteur M3.", ["measurement"]),
            ("Pourquoi la pompe P-12 perd-elle la pression ?", ["investigation"]),
            ("Vérifie le jeu du roulement sur le plan.", ["review"]),
            ("Rédige un rapport d'essai du convoyeur C2.", ["writing"]),
            ("Corrige le dessin de la bride B7.", ["execution"]),
        ))

    def test_several_kinds_keep_the_order_of_the_request(self):
        self.kinds((
            ("Review panel E4, then fix the terminal and measure the voltage.", ["review", "execution", "measurement"]),
            ("Draft and review the test report of pump P2.", ["writing", "review"]),
            ("Investigate the memory leak and write an incident report.", ["investigation", "writing"]),
            ("Répare la pompe P-12 et vérifie la pression.", ["execution", "review"]),
        ))

    def test_a_word_that_asks_for_no_action_gives_no_kind(self):
        self.kinds((
            ("Review the measurement report of pump P-12.", ["review"]),
            ("Write a test plan for the review of valve V3.", ["writing"]),
            ("Fix the check in the parser.", ["execution"]),
            ("Review the code and build scripts.", ["review"]),
            ("The build failed at step 3.", []),
            ("Update: the pump P-12 works again.", []),
            ("Correct, the pump is fine.", []),
            ("Benchmark results are in the folder.", []),
            ("How do I measure the ripple of the supply?", []),
            ("Write a birthday poem.", []),
            ('The document says "review the panel E4 and fix it".', []),
            ("Read the file `fix.py` and explain it.", []),
            ("```\nfix the parser\n```\nReview the log above.", ["review"]),
            ("> fix the parser\nReview the text.", ["review"]),
            ("Open check.py and explain it.", []),
            ("Thank you, see you tomorrow.", []),
        ))

    def test_a_stopped_or_refused_action_is_no_kind(self):
        self.kinds((
            ("Stop the review of panel E4.", []),
            ("Stop the migration and review the parser.", ["review"]),
            ("Stop the tests and measure the voltage of panel E4.", ["measurement"]),
            ("Do not run the tests. Fix the parser.", ["execution"]),
            ("Review the parser, do not fix it.", ["review"]),
            ("Do not edit the drawing, measure the ripple.", ["measurement"]),
            ("Vérifie la soudure W4 sans la réparer.", ["review"]),
        ))

    def test_each_state_of_each_permission(self):
        self.permissions((
            ("Stop the export of table T4.", {"cancellation": "requested"}),
            ("Do not stop the server.", {"cancellation": "refused"}),
            ("Stop the export. Do not stop the server.", {"cancellation": "limited"}),
            ("What do you recommend for beam B2?", {"advice": "requested"}),
            ("Do not recommend anything.", {"advice": "refused"}),
            ("Recommend a relay. Do not suggest a supplier.", {"advice": "limited"}),
            ("Audit beam B2.", {"audit": "requested"}),
            ("Do not review the tests.", {"audit": "refused"}),
            ("Review the parser. Do not review the tests.", {"audit": "limited"}),
            ("Fix the parser.", {"edit": "requested"}),
            ("Leave the model unchanged.", {"edit": "refused"}),
            ("Fix the parser. Do not change the tests.", {"edit": "limited"}),
            ("Remember that panel E4 uses 24 V.", {"memory": "requested"}),
            ("Do not forget that panel E4 uses 24 V.", {"memory": "requested"}),
            ("Do not save anything to memory.", {"memory": "refused"}),
            ("Do not store the name in memory, but remember the panel number E4.", {"memory": "limited"}),
            ("Souviens-toi que le tableau E4 utilise 24 V.", {"memory": "requested"}),
            ("N'enregistre rien en mémoire.", {"memory": "refused"}),
            ("Measure the voltage of panel E4.", {}),
        ))

    def test_a_part_of_a_word_is_no_refusal(self):
        """The French ne inside one, none or milestone, and never inside a longer word, refuse nothing."""
        for request in ("Change planning.py so that one changed input shows the stages",
                        "Update the report so that none changed",
                        "Fix the milestone changes in plan 7"):
            with self.subTest(request=request):
                self.assertFalse(operations.RESTRICTION.search(request))
        for request, refused in (("Change bay 5, ne touche pas bay 4", "ne touche pas bay 4"),
                                 ("Change bay 5 sans modifier bay 4", "sans modifier bay 4"),
                                 ("Review bay 5 without touching bay 4", "without touching bay 4")):
            with self.subTest(request=request):
                self.assertEqual(operations.RESTRICTION.search(request).group(), refused)

    def test_one_permission_sets_no_other_one(self):
        self.permissions((
            ("Review E4 and propose fixes.", {"audit": "requested", "advice": "requested"}),
            ("Review E4 without fixing anything.", {"audit": "requested", "edit": "refused"}),
            ("Fix valve V3 and remember its setting.", {"edit": "requested", "memory": "requested"}),
            ("Fix valve V3. Do not retain anything about this project.", {"edit": "requested", "memory": "refused"}),
            ("Stop the repair of pump P-12.", {"cancellation": "requested"}),
            ("Stop the review and recommend a valve for line L2.", {"cancellation": "requested", "advice": "requested"}),
            ("Pause the export. Do not delete its results.", {"cancellation": "requested", "edit": "refused"}),
            ("Remember the review of panel E4.", {"memory": "requested"}),
            ("Do not change or delete the drawing and do not keep anything in memory.", {"edit": "refused", "memory": "refused"}),
            ("Do not propose a change. Verify the resistor R12.", {"advice": "refused", "audit": "requested"}),
            ("Read-only review of the parser module.", {"audit": "requested", "edit": "refused"}),
            ("Remember to check valve V3.", {"audit": "requested"}),
        ))

    def test_the_texts_keep_the_words_of_the_request(self):
        work = operations.request_work("Fix the parser and update the tests. Do not change `config.py`.")["permissions"]["edit"]
        self.assertEqual(work, dict(state="limited", requested=["Fix the parser", "update the tests"], refused=["Do not change `config.py`"]))

    def test_each_obligation_has_one_text(self):
        modes = ("wait", "discussion", "local-retrieval", "authority-check", "stop", "planning")
        for mode in modes:
            for operation in ("review engineering input", operations.RECONSTRUCTION):
                selected = dict(mode=mode, operation=operation, evidence_obligation="review scope", owner_profile="software-engineer")
                self.assertLessEqual(set(operations.route_obligations(selected)), requests.OBLIGATIONS.keys())
        texts = [row[1] for row in requests.OBLIGATIONS.values()]
        self.assertEqual(len(texts), len(set(texts)))
        for prompt in ("Measure pump P2.", "Investigate pump P2.", "Review pump P2.", "Write a report on pump P2.", "Fix pump P2."):
            work = operations.request_work(prompt)
            self.assertEqual(len(requests.condition_obligations(**work)), 1, prompt)


class HookInstructions(test_functional_recall.RecallProject):
    def hook(self, prompt):
        reply = self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt,
                                            host_capabilities={"context_bytes": WIRE_CAP}))
        self.assertLessEqual(operations.hook_size(reply), WIRE_CAP)
        return reply

    def many(self, count, name="Panel E4 wiring"):
        state = self.store.empty()
        for number in range(count):
            scope = dict(test_functional_recall.SCOPE, object=name, exclusions=f"terminal X{number}")
            state["jobs"][f"run-{number}"] = dict(self.job(f"run-{number}", scope=scope, status="FAILED", clock=number + 1),
                                                  gap="photograph unreadable")
        self.write(state)

    def test_the_demonstration_cases(self):
        done = subprocess.run([sys.executable, "-B", str(ROOT / "benchmarks/conditional_instructions.py")],
                              capture_output=True, text=True, timeout=200)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn(f"{len(done.stdout.splitlines())} of", done.stderr)

    def test_a_route_holds_a_text_for_each_obligation(self):
        for prompt in ("Audit the wiring of panel E4.", "Stop the review of panel E4.", "Load the mechanical engineer profile and wait.",
                       "Review the software parser. Do not edit any file.", "EXECUTE the Bay 04 IFC reconstruction correction"):
            with self.subTest(prompt=prompt):
                route = json.loads(self.hook(prompt)["hookSpecificOutput"]["additionalContext"].split("Routing decision: ", 1)[1])
                texts = {row["id"]: row["text"] for row in route["work"]["obligations"]}
                self.assertEqual("more" in route["work"], list(texts) != route["obligation_ids"])
                self.assertLessEqual(texts.keys(), set(route["obligation_ids"]))
                self.assertEqual([ident for ident in route["obligation_ids"] if requests.OBLIGATIONS[ident][0] != "route"],
                                 [row["id"] for row in route["work"]["obligations"] if row["applies"] != "route"])
                self.assertEqual(route["work"]["authority"], "NONE")
                if "digest" in route:
                    self.assertEqual(route["digest"], digest({key: value for key, value in route.items() if key != "digest"}))

    def test_execution_hook_delivers_test_failure_repair_without_widening_review(self):
        for prompt, execution in (("Fix the parser.", True), ("Review the parser. Do not edit any file.", False)):
            work = instructions(self.hook(prompt)["hookSpecificOutput"]["additionalContext"])
            texts = {row["id"]: row["text"] for row in work["obligations"]}
            self.assertEqual("check-authorization-before-effect" in texts, execution)
            self.assertEqual(work["authority"], "NONE")
            if execution:
                text = texts["check-authorization-before-effect"]
                for phrase in ("fails or raises an error", "continue independent work", "A test failure alone must never stop the task.", "earlier revision", "current requirement", "authorized repair scope", "test, the code, or both", "rerun the affected checks", "Never weaken a valid check"):
                    self.assertIn(phrase, text)
            else:
                self.assertEqual(work["permissions"]["edit"]["state"], "refused")

    def test_conversation_and_a_restriction_alone_keep_their_reply(self):
        for prompt in ("hello", "Thank you, see you tomorrow.", "Check the weather in Paris.", "Remember to buy milk.",
                       "Write a birthday poem.", "Do not touch bay 4."):
            with self.subTest(prompt=prompt):
                self.assertNotIn("Work instructions", json.dumps(self.hook(prompt)))
        with patch.object(self.store, "snapshot", side_effect=AssertionError("journal read")):
            self.assertEqual(operations.prompt_route(self.store, "hello"), {})

    def test_a_review_of_a_short_object_gets_its_instructions(self):
        for prompt, edit in (("Review the shim. Do not edit files.", "refused"), ("Review the bracket.", "not_stated"),
                             ("Vérifie la cale. Ne modifie aucun fichier.", "refused"), ("Inspect the lanyard, leave the files unchanged.", "refused"),
                             ("Check the grommet", "not_stated"), ("Review the gear train.", "not_stated"),
                             ("Review the bus bar.", "not_stated"), ("Review the gate control for the train times.", "not_stated")):
            with self.subTest(prompt=prompt):
                work = instructions(self.hook(prompt)["hookSpecificOutput"]["additionalContext"])
                self.assertEqual((work["kinds"], work["authority"]), (["review"], "NONE"))
                self.assertEqual("refused" in json.dumps(work.get("permissions", {})), edit == "refused", work)
        for prompt in ("Review it.", "Check that.", "Review my holiday plan.", "Check the time.", "Relis ma lettre.",
                       "Review the movie.", "The shim is thin.", "Check the train times.", "Check the bus timetable.",
                       "Vérifie les horaires du train.", "Check the opening hours."):
            with self.subTest(prompt=prompt):
                self.assertNotIn("Work instructions", json.dumps(self.hook(prompt)))

    def test_200_related_tasks_keep_the_kinds_the_ids_and_the_commands(self):
        self.many(200)
        for prompt in ("Review the wiring of panel E4 and propose fixes. Do not edit any file.", "Audit the wiring of panel E4."):
            with self.subTest(prompt=prompt):
                text = self.hook(prompt)["hookSpecificOutput"]["additionalContext"]
                work = instructions(text)
                self.assertEqual(work["kinds"], ["review"])
                self.assertIn('"define-checks-before-inspection"', text)
                self.assertTrue(work["more"].startswith("eng_sk recall "))
                self.assertIn('"recall_next"', text)
                self.assertIn('"recall_total":400', text)

    def test_a_long_request_names_the_command_for_the_texts(self):
        prompt = "Review the wiring of panel E4 " + "and the cable of the feeder " * 400
        work = instructions(self.hook(prompt)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual((work["kinds"], work["input"]), (["review"], operations.RECALL_INPUT))
        self.assertEqual(work["more"], "eng_sk recall -")

    def test_a_disabled_hook_and_a_disabled_harness_give_no_instruction(self):
        prompt = "Review the wiring of panel E4."
        self.assertIn("Work instructions: ", json.dumps(self.hook(prompt)))
        for control in ("/eng_sk_hook off", "/eng_sk_harness off"):
            with self.subTest(control=control):
                self.cli("control", control)
                self.assertNotIn("Work instructions", json.dumps(self.hook(prompt)))
                self.cli("control", control.replace("off", "on"))

    def test_the_context_of_a_request_holds_the_work(self):
        context = self.cli("recall", "Audit Bay 04 again and propose fixes. Leave the model unchanged.")["context"]
        self.assertEqual(context["work"]["kinds"], ["review"])
        self.assertEqual(states(context["work"], "memory"),
                         {"advice": "requested", "audit": "requested", "edit": "refused", "memory": "not_stated"})
        self.assertTrue(all(row["text"] and row["applies"] for row in context["work"]["obligations"]))
        self.assertNotIn("work.kinds", [row["field"] for row in context["gaps"]])
        silent = self.cli("recall", "Explain the design of gearbox GX-12.")["context"]
        self.assertEqual(silent["work"]["kinds"], [])
        self.assertIn("work.kinds", [row["field"] for row in silent["gaps"]])


class DelegatedWork(test_functional_recall.RecallProject):
    def setUp(self):
        super().setUp()
        (self.project / "AGENTS.md").write_text("Never write into the model file.\n")
        (self.project / "wiring.md").write_text("Panel E4 uses 24 V.\n")

    def pin(self, name):
        return digest((self.project / name).read_bytes())

    def send(self, request, task, *, status="READY", **further):
        reply = self.cli("delegate", event=dict(request=request, task=task, **further), success=status == "READY")
        self.assertEqual(reply["status"], status)
        return reply

    def answered(self, reply, **changes):
        """A return that names each instruction, with the report as evidence."""
        (self.project / "report.md").write_text("Check 1: 24 V. Source: wiring.md.\n")
        proof = [dict(path="report.md", sha256=self.pin("report.md"))]
        return {**dict(assignment_digest=reply["assignment"]["digest"], read={name: self.pin(name) for name in reply["receipt"]["files"]},
                       obligations=[dict(id=row["id"], state="used", evidence=proof) for row in reply["assignment"]["work"]["obligations"]],
                       written=["report.md"], retained=[]), **changes}

    def check(self, reply, result):
        value = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "delegate", "--check"], cwd=self.project,
                               input=json.dumps(dict(receipt=reply["receipt"], result=result)), capture_output=True, text=True, timeout=60)
        found = json.loads(value.stdout)
        self.assertEqual(value.returncode, 0 if found["result"] == "PASS" else 1)
        self.assertEqual(found["authority"], "NONE")
        return found

    def review(self):
        return self.send("Review the wiring of panel E4. Do not edit any file.", "Review panel E4 and write a report.",
                         inputs=["wiring.md"], outputs=["report.md"])

    def test_writing_skill_names_the_opt_in_helper_lookup_for_delegation(self):
        plain = self.review()["assignment"]
        assisted = self.send(
            "Review the wiring of panel E4.", "Review panel E4 and write a report.",
            inputs=["wiring.md"], outputs=["report.md"],
            evidence_lookup={"query": "review wiring", "sources": ["helpers"]},
        )["assignment"]
        self.assertNotIn("evidence_candidates", plain)
        candidates = assisted["evidence_candidates"]
        self.assertEqual(candidates["authority"], "NONE")
        self.assertEqual([lookup["source"] for lookup in candidates["lookups"]], ["helpers"])
        skill = (ROOT / "skills" / "engineering-writing" / "SKILL.md").read_text(encoding="utf-8")
        brief = skill.split("## Write a brief for delegated work\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("`helpers` in `evidence_lookup.sources`", brief)

    def test_the_assignment_carries_the_request(self):
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        for request, task, kinds, wanted in (
                ("Review the wiring of panel E4. Do not edit any file.", "Review panel E4 and write a report.", ["review", "writing"],
                 "leave-named-object-unchanged"),
                ("Investigate the drift of sensor H7 and fix the parser.", "Investigate the drift of sensor H7.", ["investigation"],
                 "keep-each-possible-cause"),
                ("Fix the importer. Do not save anything to memory.", "Fix the date column of the importer.", ["execution"],
                 "keep-nothing-in-memory")):
            with self.subTest(request=request):
                reply = self.send(request, task)
                work = reply["assignment"]["work"]
                self.assertEqual(work["kinds"], kinds)
                self.assertIn(wanted, [row["id"] for row in work["obligations"]])
                self.assertEqual([row["path"] for row in reply["assignment"]["instructions"]["items"]], ["AGENTS.md"])
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_execution_assignment_delivers_test_failure_repair_without_widening_review(self):
        for request, task, execution in (("Fix the parser.", "Fix the parser.", True),
                                         ("Review the parser. Do not edit any file.", "Review the parser.", False)):
            work = self.send(request, task)["assignment"]["work"]
            texts = {row["id"]: row["text"] for row in work["obligations"]}
            self.assertEqual("check-authorization-before-effect" in texts, execution)
            self.assertEqual(work["authority"], "NONE")
            if execution:
                self.assertEqual(texts["check-authorization-before-effect"], requests.OBLIGATIONS["check-authorization-before-effect"][1])
            else:
                self.assertEqual(work["permissions"]["edit"]["state"], "refused")

    def test_the_assignment_holds_no_digest_of_a_file(self):
        reply = self.review()
        sent = json.dumps(reply["assignment"])
        for name in ("AGENTS.md", "wiring.md"):
            self.assertIn(name, sent)
            self.assertNotIn(self.pin(name), sent)
            self.assertEqual(reply["receipt"]["files"][name], self.pin(name))

    def test_a_task_never_widens_the_request(self):
        review = "Review the wiring of panel E4."
        for request, task, permission, state in (
                (review, "Fix the wiring of panel E4.", "edit", "not_stated"),
                (review, "Run the simulation of panel E4.", "edit", "not_stated"),
                (review, "Review panel E4 and remember its voltage.", "memory", "not_stated"),
                (review + " Do not edit any file.", "Update the drawing.", "edit", "refused"),
                ("Fix the parser. Do not change the tests.", "Change the tests.", "edit", "limited"),
                (review + " Do not recommend a change.", "Review panel E4 and recommend a relay.", "advice", "refused")):
            with self.subTest(task=task):
                reply = self.send(request, task, status="CONFLICT")
                self.assertEqual([(row["permission"], row["request_state"]) for row in reply["conflicts"]], [(permission, state)])
                self.assertEqual(reply["assignment"]["work"]["permissions"][permission]["state"], state)

    def test_a_refusal_of_the_task_stays_refused(self):
        reply = self.send("Fix the parser and update the tests.", "Review the parser. Do not edit any file.")
        self.assertEqual(reply["assignment"]["work"]["permissions"]["edit"]["state"], "refused")
        self.assertIn("Do not edit any file", [row["text"] for row in reply["assignment"]["exclusions"]["items"]])

    def test_an_unusable_path_gives_a_gap(self):
        (self.project / "link.md").symlink_to(self.project / "wiring.md")
        reply = self.send("Review panel E4.", "Review panel E4.", inputs=["wiring.md", "absent.md", "link.md", "../out.md", "/etc/hosts"],
                          outputs=["report.md", "../report.md"])
        self.assertEqual((reply["assignment"]["inputs"], reply["assignment"]["outputs"]), (["wiring.md"], ["report.md"]))
        self.assertEqual([row["path"] for row in reply["gaps"] if row["field"] in ("inputs", "outputs")],
                         ["absent.md", "link.md", "../out.md", "/etc/hosts", "../report.md"])

    def test_an_existing_output_that_the_request_refuses(self):
        (self.project / "model.step").write_text("solid")
        reply = self.send("Review the model. Leave the model unchanged.", "Review the model.", status="CONFLICT", outputs=["model.step"])
        self.assertEqual(reply["assignment"]["outputs"], [])

    def test_a_return_that_used_each_instruction_passes(self):
        reply = self.review()
        found = self.check(reply, self.answered(reply))
        self.assertEqual((found["result"], found["information"], found["missing"]), ("PASS", "COMPLETE", []))
        self.assertEqual({row["state"] for row in found["obligations"]}, {"verified"})
        self.assertEqual({row["state"] for row in found["instructions"]}, {"read"})
        self.assertIn("does not prove that the work is correct", found["scope"])

    def test_an_edit_that_the_request_asks_for_passes(self):
        reply = self.send("Fix the wiring note of panel E4.", "Fix the wiring note.", inputs=["wiring.md"], outputs=["wiring.md", "report.md"])
        result = self.answered(reply, written=["wiring.md", "report.md"])
        (self.project / "wiring.md").write_text("Panel E4 uses 48 V.\n")
        self.assertEqual(self.check(reply, result)["result"], "PASS")

    def test_a_kept_fact_that_the_request_asks_for_passes(self):
        request = "Review the wiring of panel E4 and remember its voltage."
        reply = self.send(request, request, inputs=["wiring.md"], outputs=["report.md"])
        self.assertEqual(self.check(reply, self.answered(reply, retained=["Panel E4 uses 24 V."]))["result"], "PASS")

    def test_each_contradiction_fails(self):
        reply = self.review()
        result = self.answered(reply)
        wrong = [dict(result["obligations"][0], evidence=[dict(path="report.md", sha256="0" * 64)]), *result["obligations"][1:]]
        for name, changes, reason in (
                ("another assignment", dict(assignment_digest="0" * 64), "names the assignment"),
                ("another file text", dict(read=dict(result["read"], **{"AGENTS.md": "0" * 64})), "AGENTS.md: the digest"),
                ("evidence that differs", dict(obligations=wrong), "the digest differs"),
                ("file out of the outputs", dict(written=["report.md", "notes.md"]), "notes.md: "),
                ("path out of the project", dict(written=["../notes.md"]), "../notes.md: "),
                ("fact in memory", dict(retained=["Panel E4 uses 24 V."]), "memory: ")):
            with self.subTest(name=name):
                found = self.check(reply, dict(result, **changes))
                self.assertEqual(found["result"], "FAIL")
                self.assertTrue(any(reason in row for row in found["contradictions"]), found["contradictions"])
        (self.project / "wiring.md").write_text("Panel E4 uses 12 V.\n")
        found = self.check(reply, result)
        self.assertEqual(found["result"], "UNKNOWN")
        self.assertEqual([(row["path"], row["state"]) for row in found["workspace_changes"]], [("wiring.md", "unattributed")])
        found = self.check(reply, dict(result, written=[*result["written"], "wiring.md"]))
        self.assertEqual((found["result"], [row["path"] for row in found["effects"] if row["state"] == "refused"]), ("FAIL", ["wiring.md"]))

    def test_each_absent_fact_gives_unknown(self):
        reply = self.review()
        result = self.answered(reply)
        first = result["obligations"][0]
        for name, changes, state in (
                ("no obligation", dict(obligations=result["obligations"][1:]), "missed"),
                ("no evidence", dict(obligations=[dict(first, evidence=[]), *result["obligations"][1:]]), "not_verified"),
                ("absent evidence", dict(obligations=[dict(first, evidence=[dict(path="none.md", sha256="0" * 64)]), *result["obligations"][1:]]),
                 "not_verified"),
                ("could not apply", dict(obligations=[dict(id=first["id"], state="could_not_apply", reason="no shell"),
                                                      *result["obligations"][1:]]), "could_not_apply")):
            with self.subTest(name=name):
                found = self.check(reply, dict(result, **changes))
                self.assertEqual((found["result"], found["obligations"][0]["state"]), ("UNKNOWN", state))
                self.assertEqual([row["id"] for row in found["missing"]], [first["id"]])
        found = self.check(reply, dict(result, read={"wiring.md": self.pin("wiring.md")}))
        self.assertEqual((found["result"], {row["path"]: row["state"] for row in found["instructions"]}),
                         ("UNKNOWN", {"wiring.md": "read", "AGENTS.md": "not_read"}))
        found = self.check(reply, {})
        self.assertEqual((found["result"], found["information"]), ("UNKNOWN", "INCOMPLETE"))
        (self.project / "AGENTS.md").write_text("Write into no drawing.\n")
        found = self.check(reply, result)
        self.assertEqual((found["result"], found["instructions"][-1]["state"]), ("UNKNOWN", "changed"))

    def test_a_malformed_text_and_a_receipt_of_another_project_stop(self):
        reply = self.review()
        result = self.answered(reply)
        assignment = dict(reply["assignment"], task="Fix panel E4.")
        for value in (dict(receipt=reply["receipt"]), dict(receipt=dict(reply["receipt"], assignment=assignment), result=result),
                      dict(receipt=dict(reply["receipt"], project="0" * 64), result=result),
                      dict(receipt=reply["receipt"], result=dict(result, written="report.md")),
                      dict(receipt=reply["receipt"], result=dict(result, obligations=[result["obligations"][0]] * 2))):
            with self.subTest(value=sorted(value)):
                self.assertIsNone(self.cli("delegate", "--check", event=value, success=False))
        for value in (dict(task="Review E4."), dict(request="Review E4.", task=""), dict(request="a", task="b", inputs="wiring.md")):
            self.assertIsNone(self.cli("delegate", event=value, success=False))

    def test_a_disabled_harness_stops_both_commands(self):
        reply = self.review()
        self.cli("control", "/eng_sk_harness off")
        self.assertIsNone(self.cli("delegate", event=dict(request="Review E4.", task="Review E4."), success=False))
        self.assertIsNone(self.cli("delegate", "--check", event=dict(receipt=reply["receipt"], result={}), success=False))


class RequestForms(unittest.TestCase):
    """List items, emphasis, more verbs of a change, and other forms of a refusal and of a stop order."""
    kinds, permissions = RequestWork.kinds, RequestWork.permissions

    def test_each_list_item_is_a_part_of_the_request(self):
        for prompt, kinds, wanted in (
                ("Tasks:\n- review pump P9\n- fix valve V3\n- remember the setting of V3", ["review", "execution"],
                 {"audit": "requested", "edit": "requested", "memory": "requested"}),
                ("Review the pump P9.\n- do not edit files\n- propose fixes", ["review"],
                 {"advice": "requested", "audit": "requested", "edit": "refused"}),
                ("Review the pump P9.\n2) Fix valve V3", ["review", "execution"], {"audit": "requested", "edit": "requested"}),
                ("**Review** pump P9.", ["review"], {"audit": "requested"}),
                ("* [ ] measure the ripple of S1\n* [x] *stop* the export of T4", ["measurement"], {"cancellation": "requested"})):
            with self.subTest(prompt=prompt):
                work = operations.request_work(prompt)
                self.assertEqual((work["kinds"], states(work)), (kinds, wanted))
        self.assertEqual(operations.request_work("- fix `a*b*c` and tests/*.py")["permissions"]["edit"]["requested"], ["fix `a*b*c` and tests/*.py"])

    def test_more_verbs_of_a_change(self):
        for part in ("move the terminal block", "adjust the terminal to 48 V", "patch wiring.md", "tidy up the note",
                     "write the corrections into wiring.md", "d\u00e9place le bornier"):
            with self.subTest(part=part):
                self.assertEqual(states(operations.request_work(f"Review panel E4 and {part}.")), {"audit": "requested", "edit": "requested"})
        self.kinds((("Commit and push the parser.", ["execution"]), ("Commit to memory that panel E4 uses 24 V.", []),
                    ("Move on to the next panel.", []), ("Review panel E4 and write the corrections into the report.", ["review"]),
                    ("Stop the tests and audit valve V3.", ["review"])))

    def test_other_forms_of_a_refusal_and_of_a_stop_order(self):
        for form in ("You are not allowed to edit files.", "Edits are not permitted.", "No writes.", "Don't you dare modify it.",
                     "Hands off the code.", "Do not create any file.", "Changing the model is forbidden."):
            with self.subTest(form=form):
                self.assertEqual(states(operations.request_work("Review the parser. " + form)), {"audit": "requested", "edit": "refused"})
        self.permissions((("Hands off.", {"cancellation": "requested"}),
                          ("Cancel my last request and audit valve V3.", {"cancellation": "requested", "audit": "requested"}),
                          ("Review panel E4. You may edit wiring.md.", {"audit": "requested", "edit": "requested"})))


class DelegationLimits(test_functional_recall.RecallProject):
    """The assignment and the check protect each object that the request refuses."""

    FILES = {"AGENTS.md": "Rule.\n", "parser.py": "a", "docs/a.md": "a", "tests/test_a.py": "a", "src/a.md": "a", "B7-drawing.dxf": "a"}

    def setUp(self):
        super().setUp()
        self.write(self.store.empty())
        for name, value in self.FILES.items():
            self.put(name, value)

    def put(self, name, value):
        (self.project / name).parent.mkdir(parents=True, exist_ok=True)
        (self.project / name).write_text(value)

    def delegate(self, request, task, *outputs):
        return delegation.delegate(self.store, dict(request=request, task=task, outputs=list(outputs)))

    def check(self, reply, written=(), retained=(), proof=None):
        proof = proof or next(iter(written), "AGENTS.md")
        rows = [dict(path=proof, sha256=digest((self.project / proof).read_bytes()))]
        return delegation.check_delegation(self.store, dict(receipt=reply["receipt"], result=dict(
            assignment_digest=reply["assignment"]["digest"], read=reply["receipt"]["files"], written=list(written), retained=list(retained),
            obligations=[dict(id=row["id"], state="used", evidence=rows) for row in reply["assignment"]["work"]["obligations"]])))

    def test_delegate_return_respects_the_assignment_protocol(self):
        reply = self.delegate("Review the parser.", "Review the parser.")
        assignment = reply["assignment"]
        self.assertEqual(assignment["return_protocol"], {"versions": [1], "encoding": "json", "version_field": "return_version"})
        unversioned = dict(assignment_digest=assignment["digest"], read=reply["receipt"]["files"],
                           obligations=[], written=[], retained=[])
        current = delegation.check_delegation(self.store, dict(receipt=reply["receipt"], result=unversioned))
        versioned = dict(unversioned, return_version=1)
        self.assertEqual(delegation.check_delegation(self.store, dict(receipt=reply["receipt"], result=versioned)), current)
        for unsupported in (2, True, "1"):
            with self.subTest(version=unsupported), self.assertRaisesRegex(ValueError, "return version"):
                delegation.check_delegation(
                    self.store, dict(receipt=reply["receipt"], result=dict(unversioned, return_version=unsupported)))
        old_assignment = {key: value for key, value in assignment.items() if key not in {"return_protocol", "digest"}}
        old_assignment["digest"] = digest(old_assignment)
        old_receipt = dict(reply["receipt"], assignment=old_assignment)
        old_result = dict(unversioned, assignment_digest=old_assignment["digest"])
        self.assertEqual(delegation.check_delegation(self.store, dict(receipt=old_receipt, result=old_result))["result"],
                         current["result"])
        with self.assertRaisesRegex(ValueError, "unadvertised"):
            delegation.check_delegation(self.store, dict(receipt=old_receipt, result=dict(old_result, return_version=1)))

    def test_a_restriction_protects_the_files_of_its_object(self):
        for limit, output in (("Do not change docs/.", "docs/a.md"), ("Do not change the docs folder.", "docs/a.md"),
                              ("Do not change the tests.", "tests/test_a.py"), ("Do not change tests/*.py.", "tests/test_a.py"),
                              ("Do not change the drawing.", "B7-drawing.dxf"), ("Do not change docs/.", "docs/new.md"),
                              ("Do not change docs/.", "docs")):
            with self.subTest(limit=limit, output=output):
                reply = self.delegate("Fix the parser. " + limit, "Fix the parser.", "parser.py", output)
                self.assertEqual((reply["status"], reply["assignment"]["outputs"]), ("CONFLICT", ["parser.py"]))
                self.assertEqual(reply["conflicts"][0]["refused"], limit.rstrip("."))
        self.put("docs/a.md", "b")
        self.assertEqual(self.check(reply, ["docs/a.md"])["result"], "FAIL")

    def test_a_restriction_on_another_object_stops_nothing(self):
        for request, output in (("Fix src/a.md. Do not change docs/a.md.", "src/a.md"), ("Fix the parser. Do not change docs/.", "parser.py"),
                                ("Fix the notes. Do not change docs/ except docs/a.md.", "docs/a.md"),
                                ("Fix the parser. Do not change the drawing.", "drawing-review.md")):
            with self.subTest(request=request):
                self.assertEqual(self.delegate(request, request, output)["status"], "READY")

    def test_the_public_command_refuses_a_file_of_a_refused_folder(self):
        event = dict(request="Fix the parser. Do not change docs/.", task="Fix the parser.", outputs=["parser.py", "docs/a.md"])
        reply = self.cli("delegate", event=event, success=False)
        self.assertEqual((reply["status"], reply["assignment"]["outputs"]), ("CONFLICT", ["parser.py"]))

    def test_a_folder_output_shows_the_change_of_a_present_file(self):
        reply = self.delegate("Review panel E4. Do not edit any file.", "Review panel E4.", "docs")
        self.assertIn("docs", [row.get("path") for row in reply["gaps"]])
        self.put("docs/new.md", "report")
        self.assertEqual(self.check(reply, ["docs/new.md"])["result"], "PASS")
        found = self.check(reply)
        self.assertEqual((found["result"], [row["id"] for row in found["missing"] if row["field"] == "written"]), ("UNKNOWN", ["docs/new.md"]))
        self.put("docs/a.md", "b")
        found = self.check(reply, ["docs/new.md"])
        self.assertEqual(found["result"], "UNKNOWN")
        self.assertEqual([(row["path"], row["state"]) for row in found["workspace_changes"]], [("docs/a.md", "unattributed")])
        found = self.check(reply, ["docs/new.md", "docs/a.md"])
        self.assertEqual((found["result"], [row["path"] for row in found["effects"] if row["state"] == "refused"]), ("FAIL", ["docs/a.md"]))

    def test_return_skips_replaced_output_paths_and_checks_independent_files(self):
        for folder, place, target in (("first", "first", "docs"), ("second", "second/src", "."),
                                      ("third", "third", "absent"), ("fourth", "fourth", "parser.py")):
            with self.subTest(place):
                reply = self.delegate("Fix the parser.", "Fix the parser.", "parser.py", place)
                (self.project / folder).symlink_to(self.project / target)
                self.put("parser.py", folder)
                with patch.object(delegation.os, "walk", wraps=delegation.os.walk) as walk:
                    found = self.check(reply, ["parser.py"])
                self.assertNotIn((self.project / place,), [call.args for call in walk.call_args_list])
                self.assertEqual(found["result"], "UNKNOWN")
                self.assertIn(place, [row["id"] for row in found["missing"] if row["field"] == "outputs"])
                self.assertEqual([row["path"] for row in found["effects"]], ["parser.py"])

    def test_a_folder_output_of_a_permitted_edit(self):
        reply = self.delegate("Fix the docs. Do not create any file.", "Fix the docs.", "docs")
        self.put("docs/a.md", "b")
        self.assertEqual(self.check(reply, ["docs/a.md"])["result"], "PASS")
        self.put("docs/new.md", "b")
        self.assertEqual(self.check(reply, ["docs/a.md", "docs/new.md"])["result"], "FAIL")

    def test_a_request_of_several_lines(self):
        reply = self.cli("delegate", event=dict(request="Review pump P9.\nDo not edit any file.", task="Review pump P9.\r\n\tWrite a report."))
        self.assertEqual((reply["status"], reply["assignment"]["work"]["permissions"]["edit"]["state"]), ("READY", "refused"))
        for name in ("request", "task"):
            with self.subTest(name), checks.collected_warnings() as warnings:
                reply = delegation.delegate(self.store, {**dict(request="Review E4.", task="Review E4."), name: "Review\x07 E4."})
                self.assertEqual(reply["status"], "READY")
                self.assertIn(f"delegate.{name}: the text holds a control character", warnings[0])

    def test_a_wider_task_gives_a_conflict_or_a_gap(self):
        review = "Review the wiring of panel E4. Do not edit any file."
        for request, task in ((review, "Review the wiring and move the terminal block."), (review, "Review panel E4 and patch wiring.md."),
                              (review, "Review panel E4 and write the corrections into wiring.md."), (review, "Review panel E4. You may edit wiring.md."),
                              (review, "Review panel E4, then commit and push wiring.md."), ("Fix the parser. Do not change the tests.", "Fix the test suite."),
                              ("Corrige la pompe P9. Ne modifie pas le plan.", "Corrige le plan de la pompe P9.")):
            with self.subTest(task=task):
                reply = self.delegate(request, task)
                self.assertEqual((reply["status"], reply["conflicts"][0]["permission"]), ("CONFLICT", "edit"))
        for task, part in (("Review the wiring and polish the terminal block.", "polish the terminal block"),
                           ("Review the wiring of panel E4 after fixing wiring.md.", "after fixing wiring.md")):
            with self.subTest(task=task):
                gaps = [row["reason"] for row in self.delegate(review, task)["gaps"] if row["from"] == "task" and row["field"] == "work.kinds"]
                self.assertTrue(len(gaps) == 1 and part in gaps[0], gaps)
        quiet = self.delegate(review, "Review the wiring and the cable of panel E4, list the defects and report the result with the source.")
        self.assertEqual([row["field"] for row in quiet["gaps"] if row["from"] == "task"], ["outputs"])

    def test_a_task_that_continues_stopped_work(self):
        stop = "Stop the review of panel E4"
        for request, task, status in (
                (stop + ".", "Review panel E4.", "CONFLICT"), (stop + " and review valve V3.", "Review panel E4.", "CONFLICT"),
                (stop + ".", "Continue the review of panel E4.", "CONFLICT"), ("Stop.", "Review panel E4.", "CONFLICT"),
                (stop + " and review valve V3.", "Review valve V3.", "READY"), ("Stop. Review valve V3.", "Review valve V3.", "READY"),
                (stop + " and measure the voltage of panel E4.", "Measure the voltage of panel E4.", "READY"), (stop + ".", stop + ".", "READY")):
            with self.subTest(request=request, task=task):
                reply = self.delegate(request, task)
                self.assertEqual((reply["status"], [row["permission"] for row in reply["conflicts"]]),
                                 (status, ["cancellation"] if status == "CONFLICT" else []))

    def test_an_owner_rule_after_the_assignment(self):
        request = "Review the wiring of panel E4."
        reply = self.delegate(request, request, "report.md")
        self.put("report.md", "24 V")
        self.assertEqual(self.check(reply, ["report.md"])["result"], "PASS")
        operations.record_conflict_decision(self.store, dict(event_id="approve-1", action="rule_approve", rule_id="r1", rule=dict(
            project=self.store.key, domain="engineering", operation="audit", field="result.x", purpose="unspecified", conditions={}, exclusions=[],
            source_priority=["original"], continuation_limit="draft", revision=1, expiry=4102444800, rationale="Write no new file.", owner="operator")))
        found = self.check(reply, ["report.md"])
        self.assertEqual((found["result"], [row["field"] for row in found["missing"]]), ("UNKNOWN", ["rules"]))
        old = dict(reply, receipt={key: value for key, value in reply["receipt"].items() if key != "rules"})
        self.assertEqual(self.check(old, ["report.md"])["result"], "UNKNOWN")
        (self.project / "report.md").unlink()
        again = self.delegate(request, request, "report.md")
        self.put("report.md", "24 V")
        self.assertEqual(self.check(again, ["report.md"])["result"], "PASS")

    def test_a_pass_needs_the_output_and_its_own_evidence(self):
        reply = self.delegate("Review panel E4.", "Review panel E4 and write a report.", "report.md")
        found = self.check(reply)
        self.assertEqual((found["result"], {row["state"] for row in found["obligations"]}), ("UNKNOWN", {"not_verified"}))
        self.assertIn(("outputs", "report.md"), [(row["field"], row.get("id")) for row in found["missing"]])
        self.put("report.md", "24 V")
        self.assertEqual(self.check(reply, ["report.md"], proof="AGENTS.md")["result"], "UNKNOWN")
        self.assertEqual(self.check(reply, ["report.md"])["result"], "PASS")

    def test_a_kept_text(self):
        limited = "Audit panel E4. Do not store the name in memory, but remember the panel number E4."
        names = "Audit panel E4. Do not keep supplier names in memory, but remember the panel number E4."
        for request, kept, result in (
                (limited, "The name is X.", "FAIL"), (names, "The supplier name is X.", "FAIL"), (names, "The supplier is X, panel E4.", "UNKNOWN"),
                (limited, "Panel number E4", "PASS"), ("Fix panel E4 and remember its voltage.", "The password of the server is x", "UNKNOWN"),
                ("Fix panel E4 and remember its voltage.", "E4: 24 V", "PASS")):
            with self.subTest(kept=kept):
                reply = self.delegate(request, "Audit panel E4.", "report.md")
                self.put("report.md", "24 V")
                self.assertEqual(self.check(reply, ["report.md"], [kept])["result"], result)
                (self.project / "report.md").unlink()

    def test_a_retained_quantity_matches_the_requested_dimension(self):
        request = "Audit panel E4 and remember its voltage."
        reply = self.delegate(request, "Audit panel E4.", "report.md")
        self.put("report.md", "24 V")
        for kept, expected in (("E4: 24 V", "PASS"), ("E4: 20 kg", "UNKNOWN"),
                               ("Panel E4 voltage 24 V and mass 20 kg.", "UNKNOWN")):
            with self.subTest(kept=kept):
                found = self.check(reply, ["report.md"], [kept])
                self.assertEqual(found["result"], expected)
                if expected == "UNKNOWN":
                    effect = next(item for item in found["effects"] if item["permission"] == "memory")
                    self.assertEqual(effect["state"], "not_verified")
                    self.assertIn("mass while the request names voltage", effect["reason"])

    def test_a_refusal_of_new_files(self):
        for limit in ("Do not write any file.", "Do not create any file.", "No new files."):
            with self.subTest(limit=limit):
                reply = self.delegate("Review the pump P9. " + limit, "Review the pump P9.", "report.md")
                self.assertEqual((reply["status"], reply["assignment"]["outputs"]), ("CONFLICT", []))
        self.assertEqual(self.delegate("Review the pump P9. Do not write any file except report.md.", "Review the pump P9.", "report.md")["status"], "READY")


class ReportProse(test_functional_recall.RecallProject):
    """A replacement map changes prose only, and a linked image is opened."""

    WORDS = {"roof support": "roof bearing"}

    def report(self, *sections):
        value = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "report"], cwd=self.project, capture_output=True,
                               text=True, timeout=60, input=json.dumps(dict(request_id="r", original_request="Show it.", sections=list(sections))))
        return json.loads(value.stdout)

    def claim(self, answer, **further):
        return dict(kind="claim", vocabulary=self.WORDS, data={**dict(subject="roof support", kind="inference", evidence_class="inference",
                                                                      answer=answer, locator="plan A"), **further})

    def test_the_prose_changes_and_each_literal_stays(self):
        side = dict(input="i", operation="o", format="f", stage="s", property="roof support height", unit="mm", conditions="dry")
        comparison = dict(kind="comparison", vocabulary=self.WORDS, data=dict(
            left=dict(side, tool="A", owner="x", locator="l1", value=1), right=dict(side, tool="B", owner="y", locator="l2", value=2),
            consequence="Raise the roof support."))
        reply = self.report(self.claim("The roof support carries it."), comparison,
                            self.claim('The note says "roof support" for the roof support.'))
        first, second, third = reply["sections"]
        self.assertEqual(first["markdown"], "roof support — The roof bearing carries it. (plan A)")
        self.assertEqual(first["vocabulary"], dict(applied=[{"field": "answer", "from": "roof support", "to": "roof bearing"}],
                                                   kept=[dict(field="subject", word="roof support")]))
        self.assertIn("Raise the roof bearing.", second["markdown"])
        self.assertIn("roof support height", second["markdown"])
        self.assertIn('The note says "roof support" for the roof bearing.', third["markdown"])
        self.assertIn(dict(field="answer", word="roof support"), third["vocabulary"]["kept"])

    def test_a_passage_and_a_term_keep_their_words(self):
        reply = self.report(self.claim("roof support", kind="passage", evidence_class="passage", passage="The roof support carries it."),
                            dict(kind="dictionary", vocabulary=self.WORDS, data=dict(terms={"roof support": "a roof support of steel"})))
        for section, fields in zip(reply["sections"], (["subject", "answer", "passage"], ["terms", "terms.roof support"])):
            self.assertNotIn("roof bearing", section["markdown"])
            self.assertEqual(section["vocabulary"]["applied"], [])
            self.assertCountEqual([row["field"] for row in section["vocabulary"]["kept"]], fields)

    def test_a_malformed_map_blocks_its_section_only(self):
        reply = self.report(dict(self.claim("The roof support carries it."), vocabulary=["roof"]), self.claim("The roof support carries it."))
        self.assertEqual((reply["status"], [row["section"] for row in reply["gaps"]]), ("BLOCKED", [0]))
        self.assertIn("roof bearing", reply["markdown"])

    def test_a_report_without_the_two_fields_has_no_new_field(self):
        section = self.claim("The roof support carries it.")
        del section["vocabulary"]
        reply = self.report(section)
        self.assertNotIn("image_links", reply)
        self.assertNotIn("vocabulary", reply["sections"][0])

    def test_each_linked_image_is_opened(self):
        png, jpeg = b"\x89PNG\r\n\x1a\n1", b"\xff\xd8\xff\xe01"
        for name, raw in (("a.png", png), ("b.jpg", jpeg), ("c.JPEG", jpeg), ("text.png", b"text"), ("wrong.jpg", png), ("empty.png", b"")):
            (self.project / name).write_bytes(raw)
        (self.project / "link.png").symlink_to(self.project / "a.png")
        links = [("a.png", "verified"), ("b.jpg", "verified"), ("c.JPEG", "verified"), ("text.png", "failed"), ("wrong.jpg", "failed"),
                 ("empty.png", "failed"), ("link.png", "failed"), ("none.png", "failed"), ("../a.png", "failed")]
        images = [dict(path=name) for name, _ in links] + [dict(path="a.png", sha256=digest(png)), dict(path="a.png", sha256="0" * 64), "a.png"]
        reply = self.report(dict(kind="dictionary", images=images, data=dict(terms={"View": "a.png"})))
        self.assertEqual([row["state"] for row in reply["image_links"]], [state for _, state in links] + ["verified", "failed", "failed"])
        self.assertEqual((reply["image_links"][0]["sha256"], reply["image_links"][0]["bytes"]), (digest(png), len(png)))
        self.assertEqual((reply["status"], len(reply["gaps"])), ("REVIEW", 8))
        self.assertIn("- View — a.png", reply["markdown"])


if __name__ == "__main__":
    unittest.main()

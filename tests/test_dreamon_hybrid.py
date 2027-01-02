"""Check owner-local evidence, assistance, feedback and goal boundaries."""
import json
import os
from unittest.mock import patch
from harness import capture, dreamon_assistance as helpdesk, dreamon_evidence as evidence
from harness import dreamon_run, dreamon_usage, operations, incidents, reported_work
from harness.state import Store, digest
from kb.dreamon_analysis import analyse, _supported_cause
from test_dreamon import Project


class Hybrid(Project):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        self.row = dict(area="project", revision="R1", id="finding", evidence=["log:1"])
        self.scope = dict(requirement="return count", component="counter", revision="R1", conditions="local")

    def test_precedence_and_no_stage_launch(self):
        for method in helpdesk.METHODS:
            for master in ("on", "ask", "off"):
                for choice in ("off", "ask", "on"):
                    state = {"dreamon": {"agent_assistance": {"master": master, "areas": {
                        "engine": {method: choice}}}}}
                    found = helpdesk.settings(state, "engine")[method]
                    self.assertEqual(found["mode"], min((master, choice), key=("off", "ask", "on").index))
        self.assertEqual(helpdesk.settings({}, "project")["fix"]["mode"], "on")
        self.assertFalse(dreamon_run.automatic_full(self.store.snapshot()))

    def test_review_boundaries(self):
        for method in helpdesk.METHODS:
            for allowed in ([], ["host"], ["external", "lan"]):
                with patch.object(helpdesk.policy, "resolve", return_value=dict(harness=True, locations=allowed)):
                    self.assertEqual(helpdesk.request(self.store, self.row, method, "why")["outcome"], "policy_off")
        for value in (True, 1, "required"):
            remedy = dict(independent_agent_required=value)
            _, reason = helpdesk.fix_review(self.store, dict(self.row, proposal=dict(remedy=remedy)))
            self.assertEqual(reason, "agent evidence required")

    def test_independent_fix_requires_matching_observed_host_and_counterexample(self):
        remedy = dict(independent_agent_required=True, counterexample="test_example.Rule.test_limit")
        row = dict(self.row, proposal={"remedy": remedy})
        request, reason = helpdesk.fix_review(self.store, row)
        self.assertEqual(reason, "agent evidence required")
        answer = dict(counterexample=remedy["counterexample"])
        with self.store.transaction() as state:
            state.setdefault("dreamon_advice", {})[request["assignment"]] = answer
        for field, value in (("host_execution", digest("observed host receipt")), ("host_worker", "reviewer")):
            with self.subTest(field=field):
                refused, reason = helpdesk.fix_review(self.store, row)
                self.assertEqual(refused["outcome"], "advice_requires_check")
                self.assertEqual(reason, "independent host receipt and correction author required")
                with self.assertRaisesRegex(ValueError, "review or assistance settings changed"):
                    helpdesk.guard_fix(self.store, row, refused, {"checks": {"counterexample": remedy["counterexample"]}})
                with self.store.transaction() as state:
                    state["dreamon_advice"][request["assignment"]][field] = value
        refused, reason = helpdesk.fix_review(self.store, row)
        self.assertEqual(refused["outcome"], "advice_requires_check")
        self.assertEqual(reason, "independent host receipt and correction author required")
        remedy["author"] = "reviewer"
        self.assertEqual(helpdesk.fix_review(self.store, row)[1], "the correction author cannot verify the same correction")
        remedy["author"] = "author"
        aid, reason = helpdesk.fix_review(self.store, row)
        self.assertIsNone(reason)
        self.assertEqual(aid["outcome"], "check_at_replay")
        helpdesk.guard_fix(self.store, row, aid, {"checks": {"counterexample": remedy["counterexample"]}})
        with self.assertRaisesRegex(ValueError, "differs from the granted replay"):
            helpdesk.guard_fix(self.store, row, aid, {"checks": {}})
        with self.store.transaction() as state:
            state["dreamon_advice"][request["assignment"]]["host_worker"] = "author"
        with self.assertRaisesRegex(ValueError, "review or assistance settings changed"):
            helpdesk.guard_fix(self.store, row, aid, {"checks": {"counterexample": remedy["counterexample"]}})

    def test_reopened_applicable_check_changes_disposition_and_wake_fingerprint(self):
        observation = dict(id="observation:" + digest("new proof"), scope=self.scope,
                           evidence=["log:1"], prior_remedy=dict(claim="fix", scope=self.scope))
        row = dict(self.row, observations=[observation])
        old = helpdesk.investigate(self.store, row)
        self.assertEqual(old["proposal"]["disposition"], "evidence_required")
        item = dict(discipline="software", subject="counter", conditions="local", requirement="return count",
                    software=dict(revision="R1", tickets=[dict(id="count", test="count", expected=8)]))
        def count():
            return 8

        evidence.observe_check(self.store, observation["id"], self.scope, item, "count", "run", count)
        updated = helpdesk.investigate(self.store, row)
        self.assertEqual(updated["proposal"]["disposition"], "verified_remedy")
        self.assertNotEqual(updated["proposal"]["wake_on"], old["proposal"]["wake_on"])
        self.assertEqual(updated["proposal"]["cause_checks"][0]["result"], "PASS")
        self.assertEqual(updated["proposal"]["authority"], "NONE")

    def test_valid_exception_keeps_justified_no_action_without_host_request(self):
        row = dict(self.row, valid_exception=True, investigation={"reasoning": "A checked exception applies."})
        result = helpdesk.investigate(self.store, row)
        self.assertEqual(result["proposal"]["disposition"], "justified_no_action")
        self.assertEqual(result["proposal"]["action"], "NO_ACTION")
        self.assertEqual([item["outcome"] for item in result["assistance"]],
                         ["code_sufficient", "code_sufficient"])

    def test_command_controls(self):
        for stage in helpdesk.METHODS:
            self.eng("/eng_sk_dreamon", "on", "assist-" + stage)
            status = self.eng("/eng_sk_dreamon", "status")
            self.assertEqual(status["assistance"]["project"][stage]["mode"], "on")
            self.assertFalse(status["automatic_full"])
            self.eng("/eng_sk_dreamon", "off", "assist-" + stage, "project")
            self.assertEqual(self.eng("/eng_sk_dreamon", "status")["assistance"]["project"][stage]["mode"], "off")

    def test_advisory_returns_require_scope_and_current_permission(self):
        for stage in helpdesk.METHODS:
            helpdesk.configure(self.store, None, "agents", "on")
            req = helpdesk.request(self.store, self.row, stage, "explain")
            answer = dict(req, hypothesis="gap", alternative="wire", counterexample="other result",
                          consequence="no proof", assumptions="none", model="fixture")
            self.assertEqual(helpdesk.contribution(self.store, self.row, req, answer)["authority"], "NONE")
            for changes in (dict(revision="R2"), dict(references=[]), dict(model=""), dict(assignment="other")):
                with self.assertRaises(ValueError):
                    helpdesk.contribution(self.store, self.row, req, dict(answer, **changes))
            for mode in ("ask", "off"):
                helpdesk.configure(self.store, None, "agents", mode)
                with self.assertRaises(ValueError):
                    helpdesk.contribution(self.store, self.row, req, answer)
            self.assertEqual(helpdesk.request(self.store, self.row, stage, None)["outcome"], "code_sufficient")

    def test_three_caller_receipts_and_tampering(self):
        for value in (8, "eight", [8]):
            def count():
                return value
            item = dict(discipline="software", subject="counter", conditions="local",
                        requirement="return count", software=dict(revision="R1",
                            tickets=[dict(id="count", test="count", expected=value)]))
            ident = "observation:" + digest(value)
            key = evidence.observe_check(self.store, ident, self.scope, item, "count", "run", count)
            obs = dict(id=ident, scope=self.scope, prior_remedy=dict(claim="fix", scope=self.scope))
            state = self.store.snapshot()
            obs["verification_receipts"] = list(evidence.resolve_checks(self.store, state, obs))
            row, = analyse([dict(self.row, observations=[obs])])
            self.assertEqual(row["observation_dispositions"][0]["disposition"], "VERIFIED_REMEDY")
            for field in ("actual", "ticket", "revision", "receipt", "run"):
                state = self.store.snapshot()
                state["dreamon_checks"][key]["execution"][field] = "forged"
                self.assertFalse(list(evidence.resolve_checks(self.store, state, obs)))
            with self.assertRaises(ValueError):
                evidence.observe_check(self.store, ident, self.scope, item, "count", "run", count)

    def test_dependency_branches(self):
        for key in ("delivery", "inventory", "independent cause"):
            checks = {key: dict(result="FAIL", evidence=["ref"]), "irrelevant": dict(result="UNKNOWN")}
            for path, expected in (([], key), ([key], None), (["unknown"], None), (["irrelevant"], None)):
                cause, _ = _supported_cause(dict(checks=checks, dependencies={key:path}))
                self.assertEqual(cause, expected)

    def test_no_stale_turn(self):
        path = self.root / "events"
        for boundary in (dict(type="user"), dict(type="response_item", payload=dict(role="user")),
                         dict(type="event_msg", payload=dict(type="task_started")),
                         dict(type="assistant", message=dict(content=[]))):
            path.write_text(json.dumps(dict(type="assistant", message=dict(content="earlier"))) +
                            "\n" + json.dumps(boundary))
            self.assertIsNone(capture.last_reply(path))

    def test_feedback_once_per_changed_duty(self):
        for field in ("unit", "quantity", "revision", "subject"):
            record = dict(id=field, duties={"a":dict(requires="fit", **{field:"first"})},
                          observations={"a":dict(status="observed", evidence="ref", **{field:"second"})})
            result = operations.record_work(self.store, record)
            self.assertEqual(len(result["notices"]), 1)
            self.assertNotIn("notices", operations.record_work(self.store, dict(record, goal="extra")))
            record["observations"]["a"][field] = "first"
            self.assertNotIn("notices", operations.record_work(self.store, record))

    def test_revision_and_decision_distinctions(self):
        from kb.dreamon_report import _distinct
        original = dict(id="item", kind="failure", revision="R1", selection={"risk":[]})
        for extra in ("choice", "follow_up", "comparison"):
            enriched = dict(original, selection={"risk":[], extra:"REVIEW"})
            rows, _, conflicts = _distinct([original, enriched], reconcile=True)
            self.assertFalse(conflicts)
            self.assertEqual(len(rows), 1)
            rows, _, conflicts = _distinct([original, dict(enriched, revision="R2")], reconcile=True)
            self.assertEqual(len(rows), 2)
            self.assertFalse(conflicts)
            _, _, conflicts = _distinct([original, dict(enriched, selection={"risk":[extra]})], reconcile=True)
            self.assertTrue(conflicts)

    def test_follow_up_is_not_goal_start(self):
        for original in ("absent", None, "other"):
            goal = dict(revision=1, owner_instruction_ref=original, status="FAILED", completed=9)
            event = dict(kind="submission", event_id="later", goal_id="a", goal_revision=1, received_at=8)
            row, = dreamon_usage._goal_rows({"a":(goal, set())}, [event], [], [])
            self.assertNotIn("elapsed_seconds", row)
            self.assertEqual(row["observed_interval_seconds"], 1)

    def test_recall_revision_receipts(self):
        for revision in (1, 2, 80):
            value = dict(context=dict(reported_work=dict(items=[dict(task="prior", revision=revision)])))
            self.assertEqual(incidents._recall_revisions(value), [digest(["prior", revision])])

    def test_question_confirmation_and_return(self):
        capture.turn_on(self.store)
        helpdesk.configure(self.store, None, "assist-investigate", "ask")
        folder = self.root / "_local/improvement-loop/project"
        folder.mkdir(parents=True)
        (folder / "findings.jsonl").write_text(json.dumps({"item":"count", "check":"inventory"}) + "\n")
        def call(action):
            return dreamon_run.command(self.store, [action, "project"])
        call("run")
        row, = call("review")["pending"]
        pending = row["assistance"][0]
        self.assertEqual(pending["outcome"], "owner_confirmation")
        for approve, result in ((False, "CANCELLED"), (True, "RECORDED")):
            self.assertEqual(helpdesk.confirm(self.store, pending["confirmation"], lambda _: approve)["status"], result)
        offered = call("propose")
        packet, = offered["iterations"][0]["pending_assignments"]
        row, = call("review")["pending"]
        req = row["assistance"][0]
        answer = dict(req, assignment_version=packet["assignment_version"], receipt=packet["receipt"],
                      hypothesis="gap", alternative="wire", counterexample="other result",
                      consequence="no proof", assumptions="none", model="fixture")
        with self.assertRaises(ValueError):
            helpdesk.receive(self.store, dict(answer, private=True))
        self.assertEqual(operations.record_work(self.store, {"dreamon_advice":answer})["authority"], "NONE")
        call("propose")
        row, = call("review")["pending"]
        self.assertEqual(row["assistance"][0]["outcome"], "advice_requires_check")
        self.assertEqual(call("run")["status"], "IDLE")

    def test_ordinary_entry(self):
        self.eng("/eng_sk_dreamon", "on")
        self.eng("/eng_sk_dreamon", "on", "assist-investigate")
        self.eng("record", record=dict(id="task", failures=[dict(failure="first", cause="data"),
                                                            dict(failure="second", cause="method")]))
        self.eng("/eng_sk_dreamon", "capture")
        result = self.eng("/eng_sk_dreamon", "run")
        self.assertEqual(len(result["iterations"]), 1)
        row, = self.eng("/eng_sk_dreamon", "review")["pending"]
        self.assertEqual(len(row["investigation"]["questions"]), 2)
        self.assertEqual(row["assistance"][0]["outcome"], "awaiting_agent")
        self.assertEqual(row["proposal"]["disposition"], "evidence_required")
        self.assertEqual(self.eng("/eng_sk_dreamon", "run")["status"], "IDLE")

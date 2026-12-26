"""Exercise local acquisition and simulated bounded agent searches."""
import os
from unittest.mock import patch, Mock

from harness import acquisition as a, acquisition_policy as rules, dreamon_run
from harness.state import Store, private, save, digest, encode

try:
    from .test_dreamon import Project
    from .test_acquisition_store import sample
except ImportError:
    from test_dreamon import Project
    from test_acquisition_store import sample


class Knowledge(Project):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        request, self.item = sample()
        for k in ("project", "key", "reviewed"):
            request.pop(k)
        request.update(evidence=dict(checked=["project", "kb", "procedures", "sources"],
                                     checks=dict.fromkeys(("inventory", "access", "configuration",
                                                           "integration", "selection"), "pass")))
        request["evidence"]["checks"]["content"] = "missing"
        self.data = request
        self.key = rules.key(dict(request, project=self.store.key))
        self.config = dict(project=self.store.key, sources=["publisher"], mode="manual",
                           external=True, network=True, effects=dict.fromkeys(rules.EFFECTS, "auto"),
                           limits=dict(seconds=30, tokens=300, cost=2, calls=2))
        self.reply = dict(candidates=[self.item], complete=True, tokens=100, cost=0.1)
        self.adapter = Mock(return_value=self.reply)

    def set_config(self, **changes):
        self.config.update(changes)
        save(private(self.store.base) / a.SETTINGS, encode(self.config))

    def call(self, action="search", **extra):
        return a.run(self.store, action, dict(self.data, **extra), adapter=self.adapter)

    def test_terminal_request(self):
        result = self.eng("/eng_sk_knowledge", "investigate", "--record", record=self.data)
        self.assertEqual(result["key"], self.key)
        self.assertIsNotNone(result["diagnosis"]["proposal"])
        self.assertFalse((self.store.base / a.DB).exists())

    def test_offline_review_and_verify(self):
        self.set_config(network=False, reviewed={self.key: [digest(self.item)]})
        value = self.call("improve", candidates=[self.item])
        self.assertEqual(value["stage"]["writes"]["stage"], 1)
        self.assertEqual(value["integration"]["result"], "PASS")
        self.assertEqual(self.call("verify")["verification"]["result"], "PASS")
        self.assertFalse(any(self.call("integrate")["integration"]["writes"].values()))
        self.adapter.assert_not_called()

    def test_ask_once_and_refusal(self):
        self.set_config(mode="ask")
        self.assertIsNotNone(self.call("investigate")["diagnosis"]["proposal"])
        self.assertIsNone(self.call("investigate")["diagnosis"]["proposal"])
        self.set_config(refusals={self.key: ["search"]})
        self.assertIsNone(self.call()["diagnosis"]["proposal"])
        self.adapter.assert_not_called()

    def test_approved(self):
        self.set_config(mode="ask", approvals={self.key: ["search"]})
        self.assertEqual(self.call()["status"], "complete")
        self.assertEqual(self.call()["status"], "reuse")
        self.adapter.assert_called_once()

    def test_input_cannot_grant(self):
        self.set_config(mode="ask")
        self.call(approvals={self.key: ["search"]})
        self.assertEqual(self.call(key="other")["status"], "incomplete")
        self.adapter.assert_not_called()

    def test_queue_without_foreground_dispatch(self):
        self.set_config(mode="dreamon")
        self.assertEqual(a.needed(self.store, self.data, adapter=self.adapter)["status"], "queued")
        self.adapter.assert_not_called()
        self.assertEqual(list(a.findings(self.store))[0]["acquisition_key"], self.key)
        self.assertEqual(a.process(self.store, self.key, adapter=self.adapter)["status"], "complete")
        self.assertEqual(list(a.findings(self.store)), [])
        self.assertEqual(a.process(self.store, self.key, adapter=self.adapter)["status"], "stale")
        self.adapter.assert_called_once()

    def test_real_dreamon_stage(self):
        self.set_config(mode="dreamon", provided={self.key: [self.item]}, reviewed={self.key: [digest(self.item)]})
        self.call("investigate")
        run = dreamon_run.command(self.store, ["run", "knowledge"])
        self.assertTrue(run["iterations"], run)
        self.assertEqual(list(a.findings(self.store)), [])
        self.assertEqual(self.call("verify")["verification"]["result"], "UNKNOWN")

    def test_on_demand(self):
        self.set_config(mode="on-demand")
        self.assertEqual(a.needed(self.store, self.data, adapter=self.adapter)["status"], "complete")
        self.adapter.assert_called_once()

    def test_explicit_off(self):
        self.set_config(mode="off", denied=["diagnose"])
        for action in ("investigate", "search", "improve"):
            self.assertIsNone(self.call(action)["diagnosis"]["proposal"])
        self.assertFalse((self.store.base / a.DB).exists())
        self.adapter.assert_not_called()

    def test_manual_ignores_automatic(self):
        self.set_config()
        a.needed(self.store, self.data, adapter=self.adapter)
        self.adapter.assert_not_called()

    def test_pages(self):
        self.set_config()
        self.adapter.side_effect = [dict(self.reply, complete=False, next="two"), self.reply]
        self.assertEqual(self.call()["continuation"], "two")
        self.assertEqual(self.call()["usage"]["calls"], 2)
        self.assertEqual(len(self.call()["candidates"]), 1)
        self.assertEqual(self.adapter.call_count, 2)

    def test_budget_stops_next_page(self):
        self.set_config(limits={**self.config["limits"],"calls": 1})
        self.adapter.return_value = dict(self.reply, complete=False, next="two")
        self.call()
        self.assertIn("calls", self.call()["denials"]["search"])
        self.adapter.assert_called_once()

    def test_incomplete_reply(self):
        self.set_config()
        self.adapter.return_value = dict(self.reply, complete=False)
        self.assertEqual(self.call()["status"], "uncertain")
        self.assertEqual(self.call()["status"], "reconcile")
        self.adapter.assert_called_once()

    def test_timeout_and_independent_stats(self):
        self.set_config()
        self.adapter.side_effect = TimeoutError
        self.assertEqual(self.call()["status"], "uncertain")
        self.assertIsNone(self.call()["usage"]["cost"])
        self.assertEqual(self.call("stats")["counts"]["attempts"], 1)
        self.adapter.assert_called_once()

    def test_changed_permission(self):
        self.set_config()
        self.call()
        self.set_config(sources=[])
        self.assertNotIn("candidates", self.call())
        self.assertNotIn("verification", self.call("verify"))
        self.adapter.assert_called_once()

    def test_concurrent_join(self):
        self.set_config()
        def issue(*args):
            self.join = self.call()
            return self.reply
        self.adapter.side_effect = issue
        self.assertEqual(self.call()["status"], "complete")
        self.assertIn(self.join["status"], ("reconcile", "joined"))
        self.adapter.assert_called_once()

    def test_wrong_setup(self):
        self.set_config()
        for field in ("inventory", "access", "configuration", "selection"):
            evidence = self.data["evidence"]
            result = self.call(evidence=dict(evidence, checks={**evidence["checks"], field: "fail"}))
            self.assertIn(field, result["diagnosis"]["causes"])
        self.adapter.assert_not_called()

    def test_damaged_policy(self):
        self.set_config(project="other")
        self.assertEqual(self.call()["status"], "incomplete")
        self.adapter.assert_not_called()

    def test_supplied_scope(self):
        self.set_config()
        self.assertEqual(self.call("improve", candidates=[dict(self.item, source="other")])["status"], "source_scope_error")
        self.adapter.assert_not_called()

    def test_existing_solution_avoids_search(self):
        self.set_config(reviewed={self.key: [digest(self.item)]})
        self.call("improve", candidates=[self.item])
        self.assertEqual(self.call()["status"], "local_reuse")
        self.adapter.assert_not_called()

    def test_real_caller_explicit_agent(self):
        from harness import cli
        self.set_config()
        with a.worker(self.adapter):
            answer = cli.control(self.store, "/eng_sk_knowledge search", self.data)
        self.assertEqual(answer["usage"]["calls"], 1)
        self.assertEqual(a.run(self.store, "search", dict(self.data, revision=2))["status"], "missing_adapter")

    def test_over_budget_stays_unverified(self):
        self.set_config()
        self.adapter.return_value = dict(self.reply, tokens=999)
        self.assertEqual(self.call("improve")["status"], "budget_exceeded")
        self.assertFalse(self.call("verify")["verification"]["retrieved"])
        self.assertEqual(self.call()["status"], "reconcile")
        self.adapter.assert_called_once()

    def test_missing_limits(self):
        self.set_config(limits={})
        self.assertIn("budget", self.call()["denials"]["search"])
        self.adapter.assert_not_called()

    def test_exact_method_revision(self):
        key = digest([self.data["requirement"], {}, 1])
        self.set_config(mode="on-demand", method_needs={key: self.data})
        with a.worker(self.adapter):
            self.assertIsNone(a.method_gap(self.store, self.data["requirement"], {}, 2))
            self.assertEqual(a.method_gap(self.store, self.data["requirement"], {}, 1)["status"], "complete")
        self.adapter.assert_called_once()

    def test_supplied_does_not_prompt(self):
        self.set_config(mode="ask", provided={self.key: [self.item]})
        reply = self.call("improve")
        self.assertIsNone(reply["diagnosis"]["proposal"])
        self.assertEqual(reply["stage"]["writes"]["stage"], 1)
        self.adapter.assert_not_called()

    def test_changed_date(self):
        self.set_config(mode="ask", approvals={self.key:["search"]})
        self.call(conditions={"date":"2030-01-02"})
        self.call(date="2030-01-02", conditions={"date":"2030-01-01"})
        self.adapter.assert_not_called()

    def test_no_write_to_another_project(self):
        self.set_config()
        self.assertEqual(self.call("improve", project="other")["status"], "incomplete")
        self.assertFalse((self.store.base / a.DB).exists())

    def test_foreground_commands_queue_in_dreamon_mode(self):
        from harness import cli

        self.set_config(mode="dreamon")
        with a.worker(self.adapter):
            for action in ("investigate", "search", "improve"):
                with self.subTest(action=action):
                    result = cli.control(self.store, "/eng_sk_knowledge " + action, self.data)
                    self.assertEqual(result["status"], "queued")
                    self.assertEqual(result["key"], self.key)
        self.assertEqual([row["acquisition_key"] for row in a.findings(self.store)], [self.key])
        self.adapter.assert_not_called()

    def test_resume_queued_need_after_missing_worker_and_partial_page(self):
        self.set_config(mode="dreamon")
        a.needed(self.store, self.data)
        missing = a.process(self.store, self.key)
        self.assertTrue(missing["pending"])
        self.assertEqual(missing["status"], "missing_adapter")
        denied = a.process(self.store, self.key, adapter=self.adapter, budget=dict(calls=0))
        self.assertTrue(denied["pending"])
        self.adapter.assert_not_called()
        self.adapter.side_effect = [dict(self.reply, complete=False, next="two"), self.reply]
        first = a.process(self.store, self.key, adapter=self.adapter)
        self.assertTrue(first["pending"])
        self.assertEqual(first["dispatch"]["calls"], 1)
        self.assertEqual(first["continuation"], "two")
        self.assertEqual([row["acquisition_key"] for row in a.findings(self.store)], [self.key])
        second = a.process(self.store, self.key, adapter=self.adapter)
        self.assertFalse(second["pending"])
        self.assertEqual(second["usage"]["calls"], 2)
        self.assertNotEqual(second["dispatch"]["id"], first["dispatch"]["id"])
        self.assertEqual([call.args[1] for call in self.adapter.call_args_list], ["", "two"])

    def test_revocation_retains_usage_without_reply_and_resumes_cursor(self):
        self.set_config(limits={**self.config["limits"], "calls": 3})
        self.adapter.return_value = dict(self.reply, complete=False, next="two")
        self.assertEqual(self.call()["continuation"], "two")

        def revoked(*_):
            self.set_config(sources=[])
            return dict(self.reply, candidates=[dict(self.item, original="unretained candidate marker")])

        self.adapter.side_effect = revoked
        answer = self.call()
        self.assertEqual(answer["status"], "revoked")
        self.assertEqual(answer["dispatch"]["calls"], 1)
        self.assertEqual(answer["dispatch"]["tokens"], 100)
        self.assertNotIn("candidates", answer)
        self.assertNotIn("diagnosis", answer)
        self.assertNotIn(b"unretained candidate marker", (self.store.base / a.DB).read_bytes())
        self.assertEqual(self.call("stats")["counts"]["attempts"], 0)
        self.set_config(sources=["publisher"])
        self.adapter.side_effect = None
        self.adapter.return_value = self.reply
        resumed = self.call()
        self.assertEqual(resumed["status"], "complete")
        self.assertEqual(resumed["usage"]["calls"], 3)
        self.assertEqual([call.args[1] for call in self.adapter.call_args_list], ["", "two", "two"])

    def test_search_permission_changes_after_dispatch(self):
        for field in ("network", "external", "refusals"):
            with self.subTest(field=field):
                self.set_config(network=True, external=True, refusals={})
                data = dict(self.data, revision=field)
                key = rules.key(dict(data, project=self.store.key))

                def revoked(*_):
                    value = {key: ["search"]} if field == "refusals" else False
                    self.set_config(**{field: value})
                    return self.reply

                answer = a.run(self.store, "search", data, adapter=revoked)
                self.assertEqual(answer["status"], "revoked")
                self.assertNotIn("candidates", answer)
                with a.database(self.store) as db:
                    self.assertEqual(a._saved(db, key), [])
                    self.assertEqual(a._dispatches(db, key)[0]["tokens"], 100)

    def test_nested_restricted_candidate_does_not_persist(self):
        self.set_config()
        self.adapter.return_value = dict(self.reply, candidates=[dict(self.item, opposing=[
            dict(source="publisher", private=True, claim="unretained objection marker")])])
        answer = self.call("improve")
        self.assertEqual(answer["status"], "uncertain")
        self.assertNotIn("stage", answer)
        self.assertNotIn(b"unretained objection marker", (self.store.base / a.DB).read_bytes())
        self.assertNotIn("unretained objection marker", str(self.call("report")))

    def test_procedure_lookup_reads_reviewed_source_for_original_question(self):
        from harness import procedure

        goal = self.data["requirement"]
        independent_answer = "5 mW"
        _, revision = procedure.candidate_base(self.store, self.store.snapshot())
        data = dict(self.data, revision=revision)
        ident = digest([goal, {}, revision])
        key = rules.key(dict(data, project=self.store.key))
        self.set_config(method_needs={ident: data}, reviewed={key: [digest(self.item)]}, network=False)
        self.assertNotIn("local_retrieval", procedure.find(self.store, goal, record=False)["knowledge"]["status"])
        a.run(self.store, "improve", dict(data, candidates=[self.item]))
        answer = procedure.find(self.store, goal, record=False)
        self.assertEqual(answer["knowledge"]["status"], "local_retrieval")
        evidence = answer["knowledge"]["verification"]["evidence"]
        self.assertEqual(evidence[digest(self.item)]["claim"], independent_answer)
        self.assertEqual(evidence[digest(self.item)]["edition"], "first")
        self.assertFalse(answer["usable"])
        self.assertNotIn("knowledge", procedure.find(self.store, goal, conditions={"load": 1}, record=False))
        self.set_config(sources=[])
        self.assertEqual(procedure.find(self.store, goal, record=False)["knowledge"], {"status": "source_scope_error"})

    def test_project_network_location_and_vpn_gate_dispatch(self):
        self.set_config()
        with self.store.transaction() as state:
            state["preferences"]["location"] = "local"
        bounded = self.call()
        self.assertIn("location", bounded["denials"]["search"])
        with self.store.transaction() as state:
            state["preferences"].update(location="any", vpn=True)
        unconfirmed = self.call()
        self.assertIn("VPN", unconfirmed["denials"]["search"])
        self.adapter.assert_not_called()
        self.assertEqual(self.call("stats")["counts"]["attempts"], 0)

    def dreamon_cli(self, *args, manual=False, adapter=None):
        from contextlib import redirect_stderr, redirect_stdout
        import io
        import json
        import sys
        from harness import cli

        output, error = io.StringIO(), io.StringIO()
        with (patch.object(cli, "Store", return_value=self.store), redirect_stdout(output), redirect_stderr(error),
              patch.object(sys, "argv", ["eng_sk", "/eng_sk_dreamon", *args]), a.worker(adapter),
              patch.object(sys.stdin, "isatty", return_value=manual),
              patch.object(error, "isatty", return_value=manual),
              patch.object(cli, "confirm_dreamon", return_value=manual),
              patch.object(cli, "deliver_dreamon_iteration")):
            cli.main()
        self.assertTrue(output.getvalue(), error.getvalue())
        return json.loads(output.getvalue())

    def set_run_limits(self, **limits):
        save(private(self.store.base) / "dreamon-limits.json", encode(limits))

    def test_dreamon_cli_resumes_same_pending_page_with_configured_budget(self):
        self.set_config(mode="dreamon")
        a.needed(self.store, self.data)
        first = self.dreamon_cli("run", "--area", "knowledge", adapter=self.adapter)
        self.assertEqual((first["status"], first["stop"]), ("PARTIAL", "knowledge_pending"))
        self.adapter.assert_not_called()
        self.set_run_limits(seconds=10, model_calls=1, tokens=120, cost=0.2)
        self.assertEqual(self.dreamon_cli("run", "--area", "knowledge")["stop"], "knowledge_pending")

        self.adapter.side_effect = [dict(self.reply, complete=False, next="second"), self.reply]
        partial = self.dreamon_cli("run", "--area", "knowledge", adapter=self.adapter)
        self.assertEqual(partial["stop"], "knowledge_pending")
        self.dreamon_cli("run", "--area", "knowledge", adapter=self.adapter)
        self.assertEqual([call.args[1] for call in self.adapter.call_args_list], ["", "second"])
        self.assertEqual(list(a.findings(self.store)), [])
        with a.database(self.store) as db:
            self.assertEqual([receipt["calls"] for receipt in a._dispatches(db, self.key)], [1, 1])

    def test_manual_dreamon_cli_shares_each_budget_across_two_distinct_needs(self):
        for limit, value in (("model_calls", 1), ("tokens", 100), ("cost", 0.1)):
            with self.subTest(limit=limit):
                root = self.root / limit
                root.mkdir()
                self.store = Store(root)
                self.adapter.reset_mock()
                self.set_config(project=self.store.key, mode="dreamon")
                caps = dict(seconds=10, model_calls=3, tokens=300, cost=2)
                self.set_run_limits(**dict(caps, **{limit: value}))
                for revision in (1, 2):
                    a.needed(self.store, dict(self.data, revision=revision))
                answer = self.dreamon_cli("run", "--iterations", "2", "--area", "knowledge",
                                          manual=True, adapter=self.adapter)
                self.assertEqual(len(answer["iterations"]), 2)
                self.assertEqual(answer["stop"], "knowledge_pending")
                self.adapter.assert_called_once()
                self.assertEqual(len(list(a.findings(self.store))), 1)

    def test_unknown_charge_in_one_manual_iteration_blocks_further_dispatch(self):
        self.set_config(mode="dreamon")
        self.set_run_limits(seconds=10, model_calls=3, tokens=300, cost=2)
        self.adapter.return_value = dict(self.reply, cost=None)
        for revision in (1, 2):
            a.needed(self.store, dict(self.data, revision=revision))
        answer = self.dreamon_cli("run", "--iterations", "2", "--area", "knowledge", manual=True, adapter=self.adapter)
        self.assertEqual(len(answer["iterations"]), 2)
        self.assertEqual(answer["stop"], "knowledge_pending")
        self.adapter.assert_called_once()
        self.assertEqual(len(list(a.findings(self.store))), 2)


    def test_dreamon_cli_withholds_reply_after_runner_budget_revocation(self):
        self.set_config(mode="dreamon")
        self.set_run_limits(seconds=10, model_calls=1, tokens=120, cost=0.2)
        a.needed(self.store, self.data)

        def downgraded(*_):
            self.set_run_limits(seconds=10, model_calls=0, tokens=0, cost=0)
            return dict(self.reply, candidates=[dict(self.item, original="withdrawn runner marker")])

        report = self.dreamon_cli("run", "--area", "knowledge", adapter=downgraded)
        self.assertEqual(report["stop"], "knowledge_pending")
        with a.database(self.store) as db:
            self.assertEqual(a._saved(db, self.key), [])
            usage = a._dispatches(db, self.key)
        self.assertEqual(usage[0]["status"], "revoked")
        self.assertEqual(usage[0]["tokens"], 100)
        self.assertNotIn(b"withdrawn runner marker", (self.store.base / a.DB).read_bytes())

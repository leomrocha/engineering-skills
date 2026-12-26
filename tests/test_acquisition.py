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

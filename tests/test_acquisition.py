"""Exercise local acquisition and simulated bounded agent searches."""
import os
from unittest.mock import patch, Mock

from harness import acquisition as a, acquisition_policy as rules, dreamon_run
from harness.state import Store, private, save, digest, encode

try:
    from .test_dreamon import Project
    from .test_acquisition_store import sample
    from .test_resources import Resources
except ImportError:
    from test_dreamon import Project
    from test_acquisition_store import sample
    from test_resources import Resources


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


class ReviewedMethodPublication(Project):
    """Use a disposable public resource database and private owner policy."""

    set_config = Knowledge.set_config
    call = Knowledge.call

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        request, self.item = sample()
        self.data = {k: v for k, v in request.items() if k not in ("project", "key", "reviewed")}
        self.config = dict(project=self.store.key, sources=["publisher"], mode="manual",
                           effects=dict.fromkeys(rules.EFFECTS, "auto"))
        self.adapter = Mock(side_effect=AssertionError("unexpected external acquisition"))
        from harness import procedure
        import sqlite3
        from contextlib import closing
        from resource_store import canonical

        method_scope = "benchtop equipment rating"
        premise = f"For {method_scope}, compare the nameplate to the required rating."
        original = premise + " This method excludes field deployment."
        limits = "field deployment excluded"
        self.source = "SYNTHETIC-FIELDS"
        synthetic = self.source

        class ReviewedSources(Resources):
            def cli(self, tool, db, *args, **options):
                if tool == "knowledge" and args[:2] == ("build", "--seed"):
                    import json
                    from pathlib import Path

                    seedfile = Path(args[2])
                    seed = json.loads(seedfile.read_text())
                    row = next(item for item in seed["evidence"] if item["id"] == synthetic)
                    row.update(claim=original, scope=method_scope, limits=limits)
                    seedfile.write_text(json.dumps(seed))
                return super().cli(tool, db, *args, **options)

        resources_fixture = ReviewedSources()
        self.addCleanup(resources_fixture.doCleanups)
        resources_fixture.setUp()
        self.path = self.root / "kb" / "engineering" / "engineering.sqlite3"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(resources_fixture.common.read_bytes())
        self.path.parent.parent.joinpath("mcp-catalog.json").write_text(
            '{"engineering":"kb/engineering/engineering.sqlite3"}')
        launcher = patch("mcp_catalog.launch_paths", return_value=(None, self.root))
        launcher.start()
        self.addCleanup(launcher.stop)
        with closing(sqlite3.connect(self.path)) as db:
            edition, locator, stored, scope, stored_limits = db.execute(
                "SELECT edition_id,locator,statement_text,scope,limits FROM citation_path WHERE statement_id=?",
                (self.source,)).fetchone()
        self.assertEqual((stored, scope, stored_limits), (original, method_scope, limits))
        _, revision = procedure.candidate_base(self.store, self.store.snapshot())
        self.data.update(kb="engineering", target="engineering", revision=revision, expected_claim=original,
                         conditions={"scope": method_scope, "deployment": "bench"})
        self.application = dict(premise=premise, conditions={"scope": method_scope}, exclusions=[{"deployment": "field"}])
        self.item.update(edition=edition, locator=locator, original=original, claim=original,
                         source_scope=method_scope, source_limits=limits, method_applicability=self.application)
        self.key = rules.key(dict(self.data, project=self.store.key))
        resource = dict(id="OwnerReviewedMethod", rev=1, kind="protocol", title="Owner reviewed method",
                        scope=method_scope, goal=self.data["requirement"], source=self.source,
                        steps=[dict(id="S1", action="Compare rated capacity", input="nameplate", criterion="capacity stated",
                                    condition="during benchtop rating")],
                        checklist=[dict(id="C1", step="S1", action="Read nameplate", input="equipment", criterion="label readable")],
                        details=dict(method_applicability=encode(self.application).decode()))
        import hashlib
        review = dict(parent="v1", author="fixture-author", reviewer="fixture-reviewer", scope="COMMON",
                      reviewed_at="2026-12-03T00:00:00+00:00", content_checked=True, rights_checked=True,
                      dependencies_checked=True, rights_basis="Disposable source and reviewed fixture",
                      input_sha256=hashlib.sha256(canonical(resource) + b"\n").hexdigest(),
                      base_sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.binding_id = digest([self.data["requirement"], self.data["conditions"], revision])
        self.spec = dict(path=self.path.relative_to(self.root).as_posix(), writer="engineering-in-place",
                         binding_digest=digest(self.data), candidate=digest(self.item), resource=resource,
                         source_revision=digest([edition, locator, original, method_scope, limits]), review=review)
        self.set_config(network=False, reviewed={self.key: [digest(self.item)]}, promote={self.key: "authority"},
                        method_needs={self.binding_id: self.data}, method_publications={self.key: self.spec})

    def find(self, store=None, **options):
        from harness import procedure

        return procedure.find(store or self.store, self.data["requirement"], conditions=self.data["conditions"], **options)

    def rebind_conditions(self, conditions):
        self.data["conditions"] = conditions
        self.key = rules.key(dict(self.data, project=self.store.key))
        self.binding_id = digest([self.data["requirement"], conditions, self.data["revision"]])
        self.spec["binding_digest"] = digest(self.data)
        self.set_config(reviewed={self.key: [digest(self.item)]}, promote={self.key: "authority"},
                        method_needs={self.binding_id: self.data}, method_publications={self.key: self.spec})

    def test_unrelated_resource_scope_remains_private_and_cannot_reselect(self):
        from resource_store import canonical
        import hashlib
        import resources

        self.spec["resource"]["scope"] = "hydroelectric spillway inspection"
        self.spec["review"]["input_sha256"] = hashlib.sha256(canonical(self.spec["resource"]) + b"\n").hexdigest()
        self.set_config()
        before = self.path.read_bytes()
        with patch.object(resources, "publish_method", side_effect=AssertionError("unrelated scope called writer")):
            result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["integration"]["result"], "PASS")
        self.assertEqual(result["publication"]["status"], "blocked")
        self.assertIn("scope", result["publication"]["reason"])
        self.assertEqual(self.path.read_bytes(), before)
        checked = self.find(record=False)
        self.assertEqual(checked["method_status"], "NO_MATCH")
        self.assertEqual(checked["knowledge"]["status"], "local_retrieval")
        self.assertNotIn("selected_method", checked)

    def test_exact_source_scope_cannot_be_substituted_by_a_requested_scope(self):
        import resources

        self.item["source_scope"] = "hydroelectric spillway inspection"
        self.spec["candidate"] = digest(self.item)
        self.spec["source_revision"] = digest([self.item[field] for field in
            ("edition", "locator", "original", "source_scope", "source_limits")])
        self.set_config(reviewed={self.key: [digest(self.item)]})
        before = self.path.read_bytes()
        with patch.object(resources, "publish_method", side_effect=AssertionError("mismatched source entered writer")):
            response = self.call("improve", candidates=[self.item])
        self.assertEqual(response["integration"]["result"], "PASS")
        self.assertIn("source premise or scope differs", response["publication"]["reason"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("selected_method", self.find(record=False))

    def test_original_exclusion_requires_known_facts_and_denies_an_excluded_request(self):
        import resources

        scope = self.application["conditions"]["scope"]
        before = self.path.read_bytes()
        for conditions, reason in (({"scope": scope}, "exclusion is unresolved"),
                                   ({"scope": scope, "deployment": "field"}, "exclusion applies"),
                                   ({"scope": "spillway inspection", "deployment": "bench"}, "does not apply")):
            with self.subTest(conditions=conditions):
                self.rebind_conditions(conditions)
                with patch.object(resources, "publish_method", side_effect=AssertionError("inapplicable method called writer")):
                    response = self.call("improve", candidates=[self.item])
                self.assertEqual(response["integration"]["result"], "PASS")
                self.assertEqual(response["publication"]["status"], "blocked")
                self.assertIn(reason, response["publication"]["reason"])
                self.assertEqual(self.path.read_bytes(), before)
                self.assertNotIn("selected_method", self.find(record=False))

    def test_changed_source_scope_and_missing_exact_index_withhold_publication_selection(self):
        from contextlib import closing
        import sqlite3

        published = self.call("improve", candidates=[self.item])["publication"]
        self.assertEqual(published["status"], "published")
        before = self.path.read_bytes()
        with a.database(self.store, True) as db, db:
            db.execute("DELETE FROM acquisition_steps WHERE candidate=? AND effect='index'", (digest(self.item),))
        self.assertNotIn("selected_method", self.find(record=False))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.call("integrate")["publication"]["status"], "published")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE source_statement SET limits=? WHERE statement_id=?", ("changed scope limits", self.source))
        self.assertNotIn("selected_method", self.find(record=False))
        self.assertEqual(self.call("verify")["verification"]["result"], "PASS")

    def test_index_withdrawal_between_integration_and_owner_check_denies_write(self):
        import resources

        write = resources.publish_method
        before = self.path.read_bytes()

        def withdraw(*arguments):
            with a.database(self.store, True) as db, db:
                db.execute("DELETE FROM acquisition_steps WHERE candidate=? AND effect='index'", (digest(self.item),))
            return write(*arguments)

        with patch.object(resources, "publish_method", side_effect=withdraw) as writer:
            response = self.call("improve", candidates=[self.item])
        writer.assert_called_once()
        self.assertEqual(response["integration"]["result"], "PASS")
        self.assertEqual(response["publication"]["status"], "blocked")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("selected_method", self.find(record=False))

    def test_ordinary_action_mcp_reads_exact_owner_method_without_journal_write(self):
        from contextlib import redirect_stdout
        import io
        import json
        import sys
        from harness import action_mcp, interface

        publication = self.call("improve", candidates=[self.item])["publication"]
        request = dict(goal=self.data["requirement"], conditions=self.data["conditions"])
        events = [dict(jsonrpc="2.0", id=1, method="initialize"),
                  dict(jsonrpc="2.0", method="notifications/initialized"),
                  dict(jsonrpc="2.0", id=2, method="tools/call",
                       params=dict(name="eng_sk_procedure_find", arguments=request))]
        state = self.store.snapshot()
        output = io.StringIO()
        with patch.object(sys, "stdin", io.StringIO("\n".join(map(json.dumps, events)))), redirect_stdout(output):
            action_mcp.serve(self.store)
        response = json.loads(output.getvalue().splitlines()[-1])["result"]["structuredContent"]
        self.assertEqual(response["selected_method"]["reference"], publication["reselection"]["reference"])
        self.assertEqual(self.store.snapshot(), state)
        ordinary = interface.call(self.store, "procedure.find", request, side="terminal")
        self.assertEqual(ordinary["selected_method"], response["selected_method"])
        self.assertIn(ordinary["search"], self.store.snapshot()["procedure_searches"])

    def test_owner_publication_and_original_reselection(self):
        from harness import procedure
        import resources
        from unittest.mock import patch

        old = self.find(record=False)
        self.assertNotIn("selected_method", old)
        with patch.object(a, "needed", side_effect=AssertionError("recursive acquisition")):
            result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["integration"]["result"], "PASS")
        self.assertEqual(result["integration"]["writes"]["authority"], 0)
        self.assertEqual(result["integration"]["writes"]["procedure"], 0)
        self.assertEqual(result["publication"]["status"], "published", result)
        selection = result["publication"]["reselection"]
        self.assertEqual(selection["status"], "selected", selection)
        self.assertEqual(selection["reference"]["id"], "OwnerReviewedMethod")
        own = result["publication"]["receipt"]["method"]
        self.assertEqual(own["applicability"], self.application)
        self.assertEqual([row["id"] for row in own["steps"]], ["S1"])
        self.assertEqual([row["id"] for row in own["checklist"]], ["C1"])
        selected = self.find(record=False)
        row = next(candidate for candidate in selected["candidates"] if candidate["kind"] == "resource-method")
        self.assertEqual(row["conditions"], self.application["conditions"])
        self.assertEqual(row["method"], own)
        self.assertEqual(result["publication"]["decision"]["status"], "unobserved")
        first = self.path.read_bytes()
        with patch.object(resources, "publish_method", side_effect=AssertionError("duplicate write")):
            repeated = self.call("integrate")
        self.assertEqual(repeated["publication"]["receipt"], result["publication"]["receipt"])
        self.assertEqual(first, self.path.read_bytes())
        self.assertNotIn("publication", self.call("verify"))

    def test_explicit_integrate_recovers_committed_owner_receipt(self):
        import resources
        from unittest.mock import patch

        self.set_config(reviewed={})
        self.assertEqual(self.call("improve", candidates=[self.item])["stage"]["writes"]["stage"], 1)
        self.set_config(reviewed={self.key: [digest(self.item)]})
        write = resources.publish_method
        def lost(*args):
            write(*args)
            raise OSError("lost writer acknowledgment")
        with patch.object(resources, "publish_method", side_effect=lost) as writer:
            integrated = self.call("integrate")
        self.assertEqual(writer.call_count, 1)
        self.assertEqual(integrated["publication"]["status"], "published", integrated)
        self.assertEqual(integrated["publication"]["reselection"]["status"], "selected")

    def test_incompatible_target_retains_private_readback_and_bytes(self):
        from harness import procedure
        import resources
        from unittest.mock import patch

        self.spec["writer"] = "reviewed-resource"
        self.set_config()
        before = self.path.read_bytes()
        with patch.object(resources, "publish_method", side_effect=AssertionError("incompatible writer invoked")):
            result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["publication"]["status"], "blocked")
        self.assertEqual(before, self.path.read_bytes())
        exact = self.find(record=False)
        self.assertEqual(exact["status"], "NO_MATCH")
        self.assertEqual(exact["knowledge"]["status"], "local_retrieval")

    def test_writer_refuses_mismatched_review_without_change(self):
        self.spec["review"]["base_sha256"] = "0" * 64
        self.set_config()
        before = self.path.read_bytes()
        result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["publication"]["status"], "blocked")
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(self.call("verify")["verification"]["result"], "PASS")

    def test_binding_withdrawal_after_publication_withholds_reselection(self):
        from harness import procedure
        import resources
        from unittest.mock import patch

        self.set_config(mode="on-demand")
        write = resources.publish_method
        def withdraw(*args):
            receipt = write(*args)
            self.set_config(method_needs={})
            return receipt
        with patch.object(resources, "publish_method", side_effect=withdraw), patch.object(
                a, "needed", side_effect=AssertionError("recursive acquisition")):
            outcome = self.call("improve", candidates=[self.item])
            result = self.find(record=False)
        self.assertEqual(outcome["publication"]["status"], "withheld")
        self.assertNotIn("receipt", outcome["publication"])
        self.assertNotIn("selected_method", result)
        self.assertEqual(self.call("verify")["verification"]["result"], "PASS")

    def test_owner_write_can_succeed_without_candidate_visibility(self):
        from harness import procedure
        from unittest.mock import patch

        original = procedure.find
        with patch.object(procedure, "find", side_effect=lambda *args, **kwargs: dict(
                original(*args, **kwargs), selected_method=None)):
            outcome = self.call("improve", candidates=[self.item])
        self.assertEqual(outcome["publication"]["status"], "published")
        self.assertEqual(outcome["publication"]["reselection"]["status"], "blocked")

    def test_exact_gap_waits_for_last_page_even_with_unrelated_matches(self):
        from harness import procedure
        from unittest.mock import patch

        def unrelated(goal):
            def match(row, names):
                if row["kind"] == "capability":
                    return dict(rank=1, reason="unrelated lexical term", terms=["equipment"])
                return None
            return match

        with patch.object(procedure, "goal_matcher", unrelated), patch.object(
                a, "needed", side_effect=AssertionError("recursive acquisition")):
            first = self.find(limit=1, record=False)
            last = self.find(limit=1,
                                  after=f"{first['catalogue_revision']}:{first['total'] - 1}", record=False)
        self.assertTrue(first["candidates"][0]["match"])
        self.assertNotIn("knowledge", first)
        self.assertEqual(last["coverage"]["assessed"], first["total"])
        self.assertEqual(last["method_status"], "NO_MATCH")
        self.assertEqual(last["knowledge"]["status"], "no_accessible_index")

    def test_changed_procedure_catalogue_blocks_writer(self):
        from harness import procedure
        import resources
        from unittest.mock import patch

        before = self.path.read_bytes()
        candidate_base = procedure.candidate_base
        with patch.object(procedure, "candidate_base", side_effect=lambda *args: (candidate_base(*args)[0], "changed")), patch.object(
                resources, "publish_method", side_effect=AssertionError("changed scope called writer")):
            result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["publication"]["status"], "blocked")
        self.assertEqual(result["integration"]["result"], "PASS")
        self.assertEqual(before, self.path.read_bytes())

    def test_separately_owned_resource_database_uses_compatible_writer(self):
        from unittest.mock import patch

        destination = self.root / "kb" / "fixture.sqlite3"
        self.path.rename(destination)
        project_catalog = self.root / "fixture-catalog.json"
        project_catalog.write_text('{"fixture":"kb/fixture.sqlite3"}')
        self.data.update(kb="fixture", target="fixture")
        self.key = rules.key(dict(self.data, project=self.store.key))
        self.spec.update(path=destination.relative_to(self.root).as_posix(), writer="reviewed-resource",
                         binding_digest=digest(self.data))
        self.set_config(reviewed={self.key: [digest(self.item)]}, promote={self.key: "authority"},
                        method_publications={self.key: self.spec}, method_needs={self.binding_id: self.data})
        with patch("mcp_catalog.launch_paths", return_value=(project_catalog, self.root)):
            result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["publication"]["status"], "published", result)
        self.assertEqual(result["publication"]["reselection"]["status"], "selected")

    def test_two_subscribers_share_publication_and_revocation_withholds_only_one(self):
        from harness import procedure
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        import sqlite3

        allowed = Store(self.root, session="allowed")
        denied = Store(self.root, session="denied")
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda store: a.run(store, "improve", dict(self.data, candidates=[self.item])),
                                    (allowed, denied)))
        self.assertEqual([reply["publication"]["status"] for reply in replies], ["published", "published"], replies)
        with closing(sqlite3.connect(self.path)) as db:
            total = db.execute("SELECT count(*) FROM resource_snapshot WHERE snapshot_id LIKE 'method-%'").fetchone()[0]
        self.assertEqual(total, 1)
        with a.database(self.store) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM method_delivery").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM dispatches").fetchone()[0], 0)
        with denied.transaction() as state:
            state["sessions"].setdefault("denied", {})["location"] = "external"
        self.assertIn("selected_method", self.find(allowed, record=False))
        self.assertNotIn("selected_method", self.find(denied, record=False))

    def test_interrupted_private_delivery_reconciles_using_owner_receipt(self):
        from harness import method_publication
        import resources

        with patch.object(method_publication, "record_delivery", side_effect=OSError("interrupted before private receipt")):
            first = self.call("improve", candidates=[self.item])
        self.assertEqual(first["publication"]["status"], "published")
        self.assertEqual(first["publication"]["delivery"]["status"], "reconcile")
        before = self.path.read_bytes()
        with patch.object(resources, "publish_method", side_effect=AssertionError("publication already committed")):
            retried = self.call("improve")
        self.assertEqual(retried["publication"]["delivery"]["status"], "recorded")
        self.assertEqual(retried["publication"]["receipt"], first["publication"]["receipt"])
        self.assertEqual(before, self.path.read_bytes())

    def test_owner_source_withdrawal_removes_selection_without_rewriting_receipt(self):
        from harness import procedure
        from contextlib import closing
        import sqlite3

        result = self.call("improve", candidates=[self.item])
        self.assertEqual(result["publication"]["status"], "published")
        stored = self.find(record=True)
        self.assertEqual(procedure.searches(self.store, stored["search"])["searches"][0]["status"], "CURRENT")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE source_statement SET status='withdrawn' WHERE statement_id=?", (self.source,))
        checked = self.find(record=False)
        self.assertNotIn("selected_method", checked)
        self.assertEqual(checked["knowledge"]["status"], "local_retrieval")
        self.assertEqual(procedure.searches(self.store, stored["search"])["searches"][0]["status"], "CHANGED")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM resource_snapshot WHERE snapshot_id=?",
                                           (result["publication"]["receipt"]["snapshot"],)).fetchone())

    def test_revocation_before_delivery_keeps_the_other_subscribers_read(self):
        from harness import method_publication
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        import sqlite3

        allowed = Store(self.root, session="allowed")
        denied = Store(self.root, session="denied")
        record = method_publication.record_delivery
        revocations = []

        def revoke(store, *args):
            if store.session == "denied":
                revocations.append(store.session)
                with store.transaction() as state:
                    state["sessions"].setdefault("denied", {})["location"] = "external"
            return record(store, *args)

        with patch.object(method_publication, "record_delivery", side_effect=revoke), ThreadPoolExecutor(max_workers=2) as pool:
            visible, withheld = pool.map(lambda store: a.run(store, "improve", dict(self.data, candidates=[self.item])),
                                         (allowed, denied))
        self.assertEqual(visible["publication"]["delivery"]["status"], "recorded")
        self.assertEqual(revocations, ["denied"])
        self.assertEqual(withheld["status"], "revoked")
        self.assertNotIn("publication", withheld)
        self.assertNotIn("integration", withheld)
        with a.database(self.store) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM method_delivery").fetchone()[0], 1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM resource_snapshot WHERE snapshot_id LIKE 'method-%'").fetchone()[0], 1)

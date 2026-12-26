"""Exercise controlled rounds through the project command and real SQLite store."""
from contextlib import closing
from dataclasses import replace
import json
import os
from unittest import mock

try:
    from .test_dreamon import Project
except ImportError:
    from test_dreamon import Project

from harness import capture, dreamon, dreamon_milestone as m, dreamon_run as runner


class Rounds(Project):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.repository()
        self.s = runner.Store(self.root)
        self.request = m.Milestone("development", 4, self.git("rev-parse", "HEAD"))
        capture.turn_on(self.s)
        self.settings(automatic_full=False, enabled=True)

    def settings(self, **kw):
        with self.s.transaction() as state:
            state.setdefault(runner.KEY, {}).update(kw)

    def launch(self, request=None, **kw):
        return runner.command(self.s, ["run"], manual=True, milestone_request=request or self.request, **kw)

    def row(self):
        with closing(runner.database(self.s, False)) as db:
            return m.read(db, self.request.key(self.s))

    def supply(self, name="gap"):
        self.write("_local/improvement-loop/project/findings.jsonl", json.dumps(dict(item=name, check="fit"))+"\n")

    def test_idle_without_iteration_and_next_wave(self):
        receipt = self.launch()
        self.assertEqual(receipt["result"]["stop"], "idle")
        self.assertIsNone(receipt["runner"])
        self.assertEqual(receipt, self.launch())
        self.assertNotEqual(receipt["id"], self.launch(replace(self.request, wave=5))["id"])

    def test_report_failure_after_commit_reuses_outcome(self):
        self.supply()
        with mock.patch("kb.dreamon_report.render", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.launch()
        old = self.row()
        self.assertEqual(old["phase"], "outcome")
        self.git("commit", "--allow-empty", "-m", "later change")
        with mock.patch.object(runner, "execute", side_effect=AssertionError):
            receipt = self.launch()
            self.assertEqual(receipt["runner"], old["runner"])
            self.assertEqual(receipt["phase"], "delivered")
            self.assertEqual(self.launch(), receipt)
        with self.assertRaises(ValueError):
            self.launch(replace(self.request, revision=self.git("rev-parse", "HEAD")))

    def test_failure_after_claim_transfers_writer(self):
        with mock.patch.object(runner, "read_inputs", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        old = self.row()
        with self.assertRaises(ValueError):
            self.launch()
        new = self.launch(replace(self.request, resume=True))
        self.assertEqual(old["started"], new["started"])
        self.assertEqual(old["generation"]+1, new["generation"])
        with closing(runner.database(self.s, True)) as db:
            with self.assertRaises(ValueError):
                m.advance(db, old, phase="complete")

    def test_unrelated_interruption_never_supplies_runner(self):
        self.supply()
        with mock.patch("kb.dreamon_analysis.analyse", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                runner.command(self.s, ["run"])
        with closing(runner.database(self.s, False)) as db:
            prior = runner.history(db)[-1]
        self.assertNotEqual(self.launch()["runner"], prior["id"])

    def test_same_runner_after_interruption(self):
        self.supply()
        with mock.patch("kb.dreamon_analysis.propose", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        old = self.row()
        new = self.launch(replace(self.request, resume=True))
        self.assertEqual(new["runner"], old["runner"])
        self.assertEqual(len(new["result"]["iterations"]), 1)
        self.assertEqual(new["result"]["stop"], "decision_required")

    def test_lock_policy_and_wrong_revision(self):
        with dreamon.only_run(self.s, "project"), self.assertRaises(ValueError):
            self.launch()
        self.settings(automatic_full=True)
        with self.assertRaises(ValueError):
            self.launch()
        self.settings(automatic_full=False)
        with self.assertRaises(ValueError):
            self.launch(replace(self.request, revision="a"*40))
        self.assertEqual(self.row()["phase"], "reserved")
        self.assertEqual(capture.status(self.s)["capture"], "on")

    def test_completion_requires_verified_handoff(self):
        result = self.launch()
        report = self.write("tmp/report.md", "wrong")
        evidence = self.write("tmp/result.json", result)
        with self.assertRaises(ValueError):
            m.complete(self.s, result, report, evidence)
        report.write_text(result["id"])
        self.assertEqual(m.complete(self.s, result, report, evidence)["phase"], "complete")
        with self.assertRaises(ValueError):
            m.complete(self.s, result, report, evidence)
        self.assertEqual(self.launch()["phase"], "complete")

    def test_reject_automatic_and_loop(self):
        for args, flags in ((["run"], dict(automatic=True)), (["run", "--until-idle"], dict(manual=True)),
                            (["run", "project"], dict(manual=True)), (["run"], {})):
            with self.assertRaises(ValueError):
                runner.command(self.s, args, milestone_request=self.request, **flags)
        self.assertEqual(self.launch()["phase"], "delivered")

    def test_legacy_and_delayed_trigger(self):
        self.supply()
        self.settings(automatic_full=None, propose=True, implement=True)
        self.assertEqual(runner.command(self.s, ["run"], automatic=True)["stop"], "automatic_full_off")
        with mock.patch.object(runner, "command", wraps=runner.command) as call:
            result = capture.run(self.s, "collect", compact=True)
            self.assertEqual(call.call_args.args[1], ["background"])
        self.assertEqual(result["dreamon"]["iterations"][0]["stages"], ["capture","consolidate","analyse"])
        self.assertFalse(capture.run(self.s, "collect", compact=True)["dreamon"]["iterations"])
        with self.assertRaisesRegex(ValueError, "explicit prohibition"):
            self.launch()
        self.settings(automatic_full=False)
        self.assertEqual(self.launch()["phase"], "delivered")

    def test_mixed_area_override_and_budget(self):
        self.supply()
        self.settings(areas={"project": {"analyse":False, "automatic_full": True}})
        result = capture.run(self.s, "collect", compact=True)
        self.assertEqual(result["dreamon"]["iterations"][0]["stages"], ["capture","consolidate"])
        path = self.s.base / "dreamon-limits.json"
        path.write_text('{"seconds":0}')
        path.chmod(0o600)
        self.assertEqual(capture.run(self.s, "collect", compact=True)["dreamon"]["stop"], "budget_seconds")
        self.assertEqual(self.launch()["result"]["stop"], "budget_seconds")

    def test_capture_disabled_and_manual_background_refused(self):
        capture.run(self.s, "off")
        with self.assertRaises(ValueError):
            runner.command(self.s, ["background"])
        self.assertEqual(runner.command(self.s, ["background"], automatic=True)["stop"], "off")
        self.assertFalse(runner.command(self.s, ["status"])["automatic_full"])

    def test_optional_capture_config_before_activation(self):
        for name in ("bare", "existing", "area"):
            root = self.home / name
            root.mkdir()
            store = runner.Store(root)
            if name == "existing":
                with store.transaction() as state:
                    state[runner.KEY] = {"automatic_full": False}
            args = ["on", "engine"] if name == "area" else ["on"]
            self.assertTrue(runner.command(store, args)["effective"]["engine"]["capture"])
            self.assertFalse(runner.command(store, ["status"])["automatic_full"])

    def test_delayed_trigger_cannot_inherit_old_permission(self):
        self.settings(automatic_full=True)
        self.supply()
        original = runner.limits

        def revoke(store):
            self.settings(automatic_full=False)
            return original(store)

        with mock.patch.object(runner, "limits", side_effect=revoke), mock.patch.object(
                runner, "execute", side_effect=AssertionError):
            self.assertEqual(runner.command(self.s, ["run"], automatic=True)["stop"], "automatic_full_off")
        self.assertTrue(self.launch()["runner"])

    def test_retry_delivery_does_not_repeat_input_or_skip_handoff(self):
        self.supply()
        with self.assertRaises(OSError):
            self.launch(deliver=mock.Mock(side_effect=OSError("delivery")))
        old = self.row()
        self.supply("next input")
        with mock.patch.object(runner, "read_inputs", side_effect=AssertionError):
            self.assertEqual(self.launch()["runner"], old["runner"])
        self.assertNotEqual(self.launch(replace(self.request, wave=5))["runner"], old["runner"])

    def test_changed_revision_during_interruption(self):
        self.supply()
        with mock.patch("kb.dreamon_analysis.analyse", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        self.git("commit", "--allow-empty", "-m", "unrelated")
        with self.assertRaisesRegex(ValueError, "revision changed"):
            self.launch(replace(self.request, resume=True))
        self.assertEqual(self.row()["phase"], "started")
        self.assertEqual(capture.status(self.s)["capture"], "on")

    def test_consumed_observation_retains_parent_without_new_trigger(self):
        self.supply()
        with closing(runner.database(self.s, True)) as db:
            row = dict(id="1:3", area="project", revision="first", observations=[{"id": "a"}])
            runner.save_work(db, row, 1, False)
            done = dict(row, revision="second", observations=[], eligible=False, journal_consumed=True)
            with mock.patch.object(runner, "evidence", return_value={("project", "1:3"): done}):
                _, fresh = runner.read_inputs(db, self.s, ["project"], True, [])
            self.assertEqual(fresh, [])
            self.assertFalse(runner.pending(db, ["project"]))
            self.assertEqual(db.execute("SELECT id,position FROM work").fetchall(), [("1:3", 4)])
        self.assertTrue(self.launch()["runner"])

    def test_area_hints_keep_journal_corrections_guarded(self):
        folder = self.root / "_local/improvement-loop/project"
        for index, data in enumerate((dict(journal_links=[{"id": "obs"}]),
                                     dict(finding_keys=[dict(item="journal-"+"a"*64)]),
                                     dict(finding_keys=[dict(item="ordinary"),dict(item="journal-"+"b"*64)]),
                                     dict(finding_keys=[dict(item="ordinary")]), {}, dict(item="journal-test"))):
            self.write(f"_local/improvement-loop/project/iteration-1/proposals/P-{index}.json", data)
        proposals = list(dreamon.file_proposals(self.s, "project", folder, []))
        self.assertEqual(len(proposals), 6)
        for row in proposals[:3]:
            self.assertEqual(row["next"], "/eng_sk_dreamon review project")
        for row in proposals[3:]:
            self.assertIn("apply", row["next"])
        for entry in (dict(item="journal-"+"c"*64), dict(item="one", journal_links=[1]),
                      dict(item="journal-"+"0"*64)):
            with mock.patch.object(dreamon, "call", return_value=dict(total=1, findings=[entry],
                    without_target_total=0, damaged=[])), mock.patch.object(dreamon, "last_iteration",
                    return_value=dict(iteration=1)), mock.patch.object(dreamon, "project_targets", return_value=folder):
                result = dreamon.run_issues("project")(self.s, folder, None)
                self.assertEqual(result["next"], ["/eng_sk_dreamon review project"])

    def test_select_only_relevant_prior_receipts(self):
        with closing(runner.database(self.s, True)) as db:
            def select(claim=None, auto=False, **budget):
                return runner.prior_receipt(db, "run", ["engine"], claim, auto, budget)
            self.assertIsNone(select())
            interrupted = dict(id="resume", action="run", area="engine", stop="interrupted")
            for row in (interrupted, dict(interrupted, id="other", area="project"),
                        dict(interrupted, id="stage", action="analyse"),
                        dict(interrupted, id="controlled", reservation="other-wave"),
                        dict(interrupted, id="last", stop="complete")):
                runner.checkpoint(db, row)
            with mock.patch.object(runner, "_runs", side_effect=AssertionError):
                self.assertIsNone(select(dict(runner=None)))
                self.assertIsNone(select(auto=True))
            self.assertEqual(select(), interrupted)
            self.assertEqual(select(dict(runner="controlled"))["id"], "controlled")
            self.assertEqual(select(auto=True, interval_seconds=60)["id"], "last")
            self.assertIsNone(select(dict(runner="missing")))
            runner.checkpoint(db, dict(interrupted, stop="complete"))
            self.assertIsNone(select())

    def test_damaged_prior_receipt_does_not_replace_milestone(self):
        with closing(runner.database(self.s, True)) as db:
            db.execute("INSERT INTO runs VALUES(?,?)", ("bad", "damaged"))
            db.commit()
            for claim, auto, budget in ((None, False, {}), (None, True, {"interval_seconds":1}),
                                        ({"runner":"bad"}, False, {})):
                with self.assertRaises(ValueError):
                    runner.prior_receipt(db, "run", ["engine"], claim, auto, budget)
            self.assertIsNone(runner.prior_receipt(db, "run", ["engine"], {"runner":None}, False, {}))
            runner.checkpoint(db, dict(id="fresh",action="run",area="engine",stop="interrupted"))
            self.assertEqual(runner.prior_receipt(db, "run", ["engine"], None, False, {})["id"], "fresh")

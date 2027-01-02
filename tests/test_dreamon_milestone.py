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

    def test_milestone_host_runs_after_unlock_and_recovers_same_runner(self):
        from types import SimpleNamespace
        self.supply()

        def launch(packet):
            self.assertIsNone(dreamon.running(self.s))
            self.assertEqual(self.row()["runner"], packet["iteration"])
            return dict(status="executed", worker="reviewer-1",
                        answer=dict(outcome="partial", text="The finding lacks the observed result."))

        host = SimpleNamespace(launch=mock.Mock(side_effect=launch))
        first = self.launch(host=host)
        self.assertEqual(first["phase"], "started")
        self.assertEqual(first["host_progress"][0]["status"], "returned")
        resumed = self.launch(replace(self.request, resume=True), host=host)
        self.assertEqual(resumed["runner"], first["runner"])
        self.assertEqual(resumed["phase"], "delivered")
        host.launch.assert_called_once()

    def test_milestone_uncertain_launch_reconnects_without_duplicate_dispatch(self):
        from types import SimpleNamespace
        self.supply()
        host = SimpleNamespace(launch=mock.Mock(side_effect=OSError("lost response")),
                               lookup=mock.Mock(return_value=dict(status="executed", worker="helper-2",
                                   answer=dict(outcome="partial", text="The finding needs a reproducer."))))
        first = self.launch(host=host)
        self.assertEqual(first["host_progress"][0]["status"], "reconnect_required")
        assignment = first["pending_assignments"][0]["assignment"]
        recovery = replace(self.request, resume=True)
        again = self.launch(recovery, host=host)
        self.assertEqual(again["host_progress"][0]["status"], "returned")
        final = self.launch(recovery, host=host)
        self.assertEqual((final["runner"], final["phase"]), (first["runner"], "delivered"))
        host.launch.assert_called_once()
        host.lookup.assert_called_once_with(assignment)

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
        self.assertEqual(new["result"]["stop"], "evidence_required")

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
            self.assertEqual(call.call_args.args[1], ["after_event"])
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
            runner.command(self.s, ["after_event"])
        self.assertEqual(runner.command(self.s, ["after_event"], automatic=True)["stop"], "off")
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

            def evidence(*args, source_states, **kwargs):
                source_states["project"] = dict(complete=True, retired={}, ended=set())
                return {("project", "1:3"): done}

            with mock.patch.object(runner, "evidence", side_effect=evidence):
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
            interrupted = dict(id="resume", action="run", area="engine", stop="interrupted", stages=[])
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
        self.supply("independent finding")
        with closing(runner.database(self.s, True)) as db:
            db.execute("INSERT INTO runs VALUES(?,?)", ("bad", "damaged"))
            db.commit()
            damaged = {}
            self.assertIsNone(runner.prior_receipt(db, "run", ["engine"], None, False, {}, damaged=damaged))
            self.assertEqual(set(damaged), {"bad"})
            for claim, auto, budget in ((None, True, {"interval_seconds": 1}), ({"runner": "bad"}, False, {})):
                with self.assertRaises(ValueError):
                    runner.prior_receipt(db, "run", ["engine"], claim, auto, budget)
            self.assertIsNone(runner.prior_receipt(db, "run", ["engine"], None, True, {}))
            self.assertIsNone(runner.prior_receipt(db, "run", ["engine"], {"runner": None}, False, {}))
            runner.checkpoint(db, dict(id="fresh", action="run", area="engine", stop="interrupted", stages=[]))
            self.assertEqual(runner.prior_receipt(db, "run", ["engine"], None, False, {})["id"], "fresh")
        result = self.launch()
        self.assertNotIn(result["runner"], {"bad", "fresh"})
        self.assertIn(result["phase"], {"outcome", "delivered"})
        with closing(runner.database(self.s, False)) as db:
            self.assertEqual(db.execute("SELECT body FROM runs WHERE id='bad'").fetchone(), ("damaged",))
            run = next(runner._runs(db, ident=result["runner"]))
            self.assertEqual(runner.pinned_work(db, run, inactive=True)["item"], "independent finding")

    def test_newer_revision_remains_eligible_after_original_resume(self):
        self.supply()
        with mock.patch("kb.dreamon_analysis.propose", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        original = self.row()
        with closing(runner.database(self.s, False)) as db:
            prior = m.interrupted_input(db, original)
        self.write("_local/improvement-loop/project/findings.jsonl",
                   json.dumps(dict(item="gap", check="fit", occurrences=5)) + "\n")
        runner.command(self.s, ["consolidate", "project"])
        self.assertNotEqual(runner.command(self.s, ["review", "project"])["pending"][0]["revision"],
                            prior["revision"])
        resumed = self.launch(replace(self.request, resume=True))
        self.assertEqual(resumed["runner"], original["runner"])
        self.assertEqual(resumed["result"]["iterations"][0]["revision"], prior["revision"])
        later = self.launch(replace(self.request, wave=5))
        self.assertNotEqual(later["result"]["iterations"][0]["revision"], prior["revision"])

    def test_other_invocation_cannot_advance_reserved_revision(self):
        self.supply()
        with mock.patch("kb.dreamon_analysis.propose", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.launch()
        reserved = self.row()
        with mock.patch("kb.dreamon_analysis.propose", side_effect=AssertionError):
            runner.command(self.s, ["propose", "project"])
            self.launch(replace(self.request, wave=5))
        with closing(runner.database(self.s, False)) as db:
            self.assertEqual(m.interrupted_input(db, reserved)["position"], 2)
        resumed = self.launch(replace(self.request, resume=True))
        self.assertEqual(resumed["runner"], reserved["runner"])

    def test_delayed_area_permission_checks_before_opening_database(self):
        self.supply()
        self.settings(areas={"engine": {"enabled": False}, "knowledge": {"enabled": False},
                             "memory": {"enabled": False}})
        original = runner.run_budget

        def revoke(store, automatic):
            self.settings(areas={area: {"enabled": False} for area in runner.AREAS})
            return original(store, automatic)

        with mock.patch.object(runner, "run_budget", side_effect=revoke), mock.patch.object(
                runner, "database", side_effect=AssertionError):
            result = runner.command(self.s, ["after_event"], automatic=True)
        self.assertEqual(result["stop"], "off")
        self.assertTrue(self.launch()["runner"])

    def test_selected_delivery_and_cumulative_corruption_coverage(self):
        self.supply()
        with closing(runner.database(self.s, True)) as db, db:
            corrupt = db.execute("INSERT INTO runs VALUES(?,?)", ("bad", "damaged")).lastrowid
        receiving = mock.Mock()
        receipt = self.launch(deliver=receiving)
        self.assertEqual(receipt["phase"], "delivered")
        delivering = receiving.call_args.args[0]
        self.assertEqual(delivering["delivery_id"], receipt["delivery"]["id"])
        self.assertTrue((self.root / delivering["paths"]["iteration"]).is_file())
        cumulative = runner.command(self.s, ["report"])
        self.assertEqual(cumulative["stats"]["summary"]["unreadable_runs"], [corrupt])
        self.assertIn("History coverage is incomplete", cumulative["markdown"])

    def test_uncertain_delivery_uses_matching_acknowledgement_without_resend(self):
        self.supply()

        class Receiver:
            recipient_id = "fixture-receiver"

            def __init__(self):
                self.ids = []

            def __call__(self, report):
                self.ids.append(report["delivery_id"])
                raise OSError("receiver accepted and caller lost response")

            def acknowledged(self, delivery_id):
                return delivery_id in self.ids

        receiver = Receiver()
        with self.assertRaises(OSError):
            self.launch(deliver=receiver)
        pending = self.launch()
        self.assertEqual(pending["phase"], "outcome")
        self.assertEqual(pending["delivery"]["state"], "unknown")
        complete = self.launch(deliver=receiver)
        self.assertEqual(complete["phase"], "delivered")
        self.assertEqual(receiver.ids, [complete["delivery"]["id"]])

    def test_pin_distinct_checkpoint_under_existing_reservation(self):
        self.supply()
        reserve = replace(self.request, reserve_only=True)
        before = self.launch(reserve)
        self.assertEqual(before["phase"], "reserved")
        self.git("commit", "--allow-empty", "-m", "correction checkpoint")
        checkpoint = self.git("rev-parse", "HEAD")
        pinned = self.launch(replace(reserve, resume=True, correction_checkpoint=checkpoint))
        self.assertEqual(pinned["revision"], before["revision"])
        self.assertEqual(pinned["checkpoint"], checkpoint)
        self.assertNotEqual(pinned["revision"], pinned["checkpoint"])
        result = self.launch(replace(self.request, resume=True))
        self.assertEqual(result["id"], before["id"])
        self.assertEqual(result["resulting_revision"], checkpoint)

    def test_compaction_rechecks_area_before_publishing_cursor(self):
        runner.incidents.emit(self.s, "operation", operation="fit", status="FAILED")
        capture.collect(self.s, dispatch=False)
        log = dreamon.log_folder(self.s)
        book = capture.logbook()
        with book.directory(log) as fd:
            prior = book.load(fd).pointer("compaction")
        result_file = book.result_file

        def revoke(*args, **kwargs):
            self.settings(areas={"project": {"enabled": False}})
            return result_file(*args, **kwargs)

        with mock.patch.object(book, "result_file", side_effect=revoke):
            runner.command(self.s, ["after_event"], automatic=True)
        with book.directory(log) as fd:
            self.assertEqual(book.load(fd).pointer("compaction"), prior)
        self.assertFalse(runner.command(self.s, ["review", "project"])["pending"])
        self.settings(areas={"project": {"enabled": True}})
        runner.command(self.s, ["after_event"], automatic=True)
        with book.directory(log) as fd:
            self.assertNotEqual(book.load(fd).pointer("compaction"), prior)

    def test_known_absent_delivery_can_retry_the_same_receipt(self):
        self.supply()

        class Receiver:
            recipient_id = "fixture-receiver"

            def __init__(self):
                self.ids = []

            def __call__(self, report):
                self.ids.append(report["delivery_id"])
                if len(self.ids) == 1:
                    raise OSError("receiver confirms no first delivery")

            def acknowledged(self, delivery_id):
                return False if self.ids == [delivery_id] else None

        receiver = Receiver()
        with self.assertRaises(OSError):
            self.launch(deliver=receiver)
        sent = self.launch(deliver=receiver)
        self.assertEqual(sent["phase"], "delivered")
        self.assertEqual(receiver.ids, [sent["delivery"]["id"]] * 2)

    def test_delivery_callback_uses_projected_report_evidence(self):
        from kb.dreamon_analysis import analyse

        self.supply()
        receiver = mock.Mock()

        def hidden(rows):
            results = analyse(rows)
            results[0]["evidence"].append(dict(private=True, ref="restricted-child-reference"))
            return results

        with mock.patch("kb.dreamon_analysis.analyse", side_effect=hidden):
            saved = self.launch(deliver=receiver)
        sent = receiver.call_args.args[0]
        self.assertIn("restricted-child-reference", json.dumps(saved["result"]["iterations"]))
        self.assertNotIn("restricted-child-reference", json.dumps(sent))
        self.assertTrue(sent["iterations"])

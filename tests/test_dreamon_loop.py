"""Run DreamOn over a complete queue by hand and with events, in a separate project with its own state folder."""
from contextlib import closing
import json
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest import mock

try:
    from .test_dreamon import PACKAGE, Project
except ImportError:
    from test_dreamon import PACKAGE, Project

from harness import capture, dreamon, dreamon_assistance as assistance, dreamon_run as runner, operations
from harness.state import Store


class LoopTest(Project):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        self.path = self.root / dreamon.PROJECT_LOOPS / "project" / "findings.jsonl"
        self.path.parent.mkdir(parents=True)
        capture.turn_on(self.store)

    def supply(self, *names, **extra):
        with self.path.open("a") as stream:
            for name in names:
                print(json.dumps(dict(item=name, check="fit", **extra)), file=stream)

    def call(self, *args, store=None, **options):
        return runner.command(store or self.store, args, **options)

    def rows(self):
        return {row["item"]: row for row in self.call("review")["pending"]}

    def full(self, value=True):
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {})["automatic_full"] = value

    def limit(self, **values):
        path = self.store.base / "dreamon-limits.json"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(json.dumps(values))
        path.chmod(0o600)

    def event(self):
        return capture.run(self.store, "collect", compact=True)["dreamon"]

    def answer(self, packet, store=None, **fields):
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return operations.record_work(store or self.store, {"dreamon_advice": dict(
            binding, outcome="answer", text="Typed items", fields=fields)})

    def count_proposals(self):
        """Count the proposal calls for each finding while the original program works."""
        seen = []
        original = assistance.investigate

        def observed(store, row, **options):
            seen.append(row["item"])
            return original(store, row, **options)

        patch = mock.patch.object(assistance, "investigate", side_effect=observed)
        patch.start()
        self.addCleanup(patch.stop)
        return seen


class ManualRun(LoopTest):
    def test_damaged_queue_body_keeps_independent_finding_and_original_bytes(self):
        self.call("off", "agents")
        self.supply("first", "independent")
        self.call("consolidate")
        ident = self.rows()["first"]["id"]
        with closing(runner.database(self.store, True)) as db, db:
            db.execute("UPDATE work SET body=? WHERE id=?", ("{truncated", ident))
        reply = self.call("run")
        self.assertEqual(reply["examined"], 2)
        self.assertTrue(self.rows()["independent"]["proposal"]["draft"])
        with closing(runner.database(self.store, False)) as db:
            retained, = db.execute("SELECT body FROM damaged_work WHERE id=?", (ident,)).fetchone()
        self.assertEqual(retained, "{truncated")

    def test_exact_stage_selection_does_not_change_the_other_finding(self):
        self.call("off", "agents")
        self.supply("first", "independent")
        self.call("consolidate")
        selected = self.rows()["first"]
        row = dict(finding=selected["id"], revision=selected["revision"])
        stale = self.call("analyse", "--finding", row["finding"], "--revision", "obsolete", "project")
        self.assertEqual(stale["stop"], "selected_finding_unavailable")
        analysed = self.call("analyse", "--finding", row["finding"], "--revision", row["revision"], "project")
        self.assertEqual(analysed["iterations"][0]["stages"], ["analyse"])
        self.assertEqual({name: item["position"] for name, item in self.rows().items()}, {"first": 2, "independent": 1})

    def test_failed_callback_preserves_attempts_and_recovers_the_local_report(self):
        self.call("off", "agents")
        self.supply("first", "independent")
        calls = []

        def deliver(report):
            calls.append(report)
            if len(calls) == 1:
                raise OSError("receiver acknowledgement unavailable")

        reply = self.call("run", deliver=deliver)
        report = self.call("report", reply["batch_id"])
        self.assertEqual(reply["examined"], 2)
        self.assertEqual(report["coverage"]["observed_finding_revisions"], 2)
        self.assertEqual(report["batch"]["report_recovery"][0]["delivery"]["state"], "unknown")
        iteration = calls[0]["id"]
        markdown = self.root / calls[0]["paths"]["iteration"]
        markdown.unlink()
        rebuilt = self.call("recover-report", iteration)
        self.assertTrue(markdown.is_file())
        self.assertEqual(rebuilt["delivery"]["id"], calls[0]["delivery_id"])
        self.assertEqual(len(calls), 2)

    def test_a_blocked_finding_never_stops_the_next_one(self):
        self.call("off", "agents")
        self.supply("blocked", risk="safety")
        self.supply("exception", valid_exception=True, evidence=["log"], investigation=dict(reasoning="The limit holds."))
        reply = self.call("run")
        self.assertEqual((reply["examined"], reply["total"], reply["ended_by"]), (2, 2, "no_distinct_work"))
        self.assertEqual(reply["stops"], {"evidence_required": 1, "justified_no_action": 1})
        blocked, = self.rows().values()
        self.assertEqual(blocked["item"], "blocked")
        self.assertEqual(blocked["proposal"]["information"], "INCOMPLETE")
        self.assertIn("counterexample", blocked["proposal"]["missing"])
        self.assertTrue(blocked["investigation"]["local_search"]["searches"])
        self.assertEqual(reply["incomplete"], 1)
        again = self.call("run")
        self.assertEqual((again["status"], again["examined"], again["total"]), ("IDLE", 0, 0))

    def test_a_failed_search_leaves_only_its_finding_for_the_next_run(self):
        self.supply("first", "broken", "last")
        original = assistance.investigate

        def fail(store, row, **options):
            if row["item"] == "broken":
                raise OSError("the evidence file is unreadable")
            return original(store, row, **options)

        with mock.patch.object(assistance, "investigate", side_effect=fail):
            reply = self.call("run")
        self.assertEqual(reply["stops"], {"assistance_pending": 2, "decision_required": 1})
        self.assertIn("the evidence file is unreadable", reply["missing"])
        self.assertEqual({name: row["position"] for name, row in self.rows().items()}, dict(first=3, broken=2, last=3))
        seen = self.count_proposals()
        self.assertEqual(self.call("run")["examined"], 1)
        self.assertEqual(seen, ["broken"])

    def test_a_failed_helper_leaves_the_other_helpers_at_work(self):
        self.supply("first", "second", "third")

        def launch(packet):
            if packet["finding_id"] == self.rows()["second"]["id"]:
                raise OSError("response lost")
            return dict(status="executed", worker="helper", answer=dict(outcome="partial", text="No source"))

        reply = self.call("run", host=SimpleNamespace(launch=launch))
        self.assertEqual(sorted(row["status"] for row in reply["host_progress"]),
                         ["reconnect_required", "returned", "returned"])
        self.assertEqual((reply["examined"], reply["helpers_started"]), (3, 3))

    def test_an_interrupted_run_repeats_no_completed_finding(self):
        self.supply(*(f"finding {n}" for n in range(6)))
        for detailed in (100, 1):
            with self.subTest(detailed=detailed), mock.patch.object(runner, "REPORTED_FINDINGS", detailed):
                self.path.write_text("")
                self.supply(*(f"finding {detailed}-{n}" for n in range(6)))
                original, seen = assistance.investigate, []

                def interrupt(store, row, **options):
                    if len(seen) == 3:
                        raise KeyboardInterrupt
                    seen.append(row["item"])
                    return original(store, row, **options)

                with mock.patch.object(assistance, "investigate", side_effect=interrupt):
                    with self.assertRaises(KeyboardInterrupt):
                        self.call("run")
                status = self.call("status")
                self.assertIsNone(status["last_run"]["finished_at"])
                self.assertIn("stopped before its end. It examined 3 of 6 findings", status["text"])
                first = self.call("report", status["last_run"]["id"])["attempts"]
                later = self.count_proposals()
                reply = self.call("run")
                self.assertEqual(reply["examined"], 3)
                self.assertEqual(len(later), 3)
                self.assertFalse(set(later) & set(seen))
                resumed = self.call("report", reply["batch_id"])["attempts"]
                self.assertEqual(len(first), 3)
                self.assertEqual(len({entry["finding_id"] for entry in first + resumed}), 6)
                self.assertEqual(self.call("run")["examined"], 0)

    def test_a_pending_assignment_returns_later_and_serves_its_group(self):
        (self.root / "limit.py").write_text("LIMIT = 60\n")
        self.supply("a", "b", "c", cause="The limit has no unit", component="limit.py")
        self.supply("other", cause="The report has no date", component="limit.py")
        reply = self.call("run")
        self.assertEqual(reply["stops"], {"assistance_pending": 2})
        self.assertEqual(reply["helpers_started"], 2)
        packets = [packet for run in reply["iterations"] for packet in run.get("pending_assignments", ())]
        owner = {row["id"]: name for name, row in self.rows().items()}
        packet = next(packet for packet in packets if owner[packet["finding_id"]] != "other")
        waiting = self.call("run")
        self.assertEqual((waiting["examined"], waiting["helpers_started"], waiting["helpers_open"]), (0, 0, 2))
        self.supply("independent")
        self.assertEqual(self.call("run")["examined"], 1)
        typed = self.answer(packet, protected_behavior=dict(value="The limit is 60", source="limit.py:1", quote="LIMIT = 60"))
        self.assertEqual([row["field"] for row in typed["fields"]["accepted"]], ["protected_behavior"])
        after = self.call("run")
        self.assertEqual(after["examined"], 1)
        rows = self.rows()
        bug, = (row for name, row in rows.items() if name in "abc")
        self.assertNotIn("protected_behavior", bug["proposal"]["missing"])
        self.assertEqual(len(bug["occurrence_ids"]), 2)
        self.assertIn("protected_behavior", rows["other"]["proposal"]["missing"])
        # The group asks once more for the items that are still missing.
        self.assertEqual(after["helpers_started"], 1)
        self.assertEqual(self.call("run")["examined"], 0)

    def test_iterations_and_helpers_bound_one_run(self):
        self.supply(*(f"finding {n}" for n in range(5)))
        reply = self.call("run", "--helpers", "1", "--iterations", "3", manual=True)
        self.assertEqual((reply["examined"], reply["total"], reply["ended_by"]), (3, 5, "iteration_limit"))
        self.assertEqual((reply["helpers_started"], reply["helpers_waiting"]), (1, 2))
        self.assertEqual(reply["stops"], {"assistance_pending": 1, "helper_waiting": 2})
        actions = {row["reason"]: row["count"] for row in reply["continuation"]}
        self.assertEqual(actions, {"assistance_pending": 1, "helper_waiting": 2, "unexamined": 2})
        with self.assertRaisesRegex(ValueError, "current manual user"):
            self.call("run", "--iterations", "2")
        later = self.call("run", "--helpers", "3")
        self.assertEqual((later["examined"], later["helpers_started"], later["helpers_waiting"]), (2, 2, 2))      # One helper of the first run still works.
        self.assertEqual(self.call("run", "--helpers", "0")["helpers_started"], 0)
        last = self.call("run")
        self.assertEqual((last["helpers_started"], last["helpers_waiting"], last["helpers_open"]), (2, 0, 5))
        for wrong in (["--helpers"], ["--helpers", "-1"], ["--helpers", "two"]):
            with self.assertRaises(ValueError):
                self.call("run", *wrong)

    def test_a_long_run_reports_all_finding_attempts_after_the_queue_changes(self):
        for n in range(101):
            self.supply(f"finding {n}", cause=f"Cause {n}")
        reply = self.call("run", "--helpers", "0")
        self.assertEqual(reply["examined"], 101)
        report = self.call("report", reply["batch_id"])
        attempts = report["attempts"]
        self.assertEqual([row["sequence"] for row in attempts], list(range(1, 102)))
        self.assertEqual({row["finding_id"] for row in attempts}, {row["id"] for row in self.rows().values()})
        self.assertEqual({row["outcome"] for row in attempts}, {"helper_waiting"})
        self.assertNotIn("iteration", attempts[100])
        self.assertEqual(report["coverage"]["eligible_findings"], 101)
        self.assertEqual(report["coverage"]["retained_attempts"], 101)
        self.assertEqual(attempts[100]["draft_operation"], attempts[0]["draft_operation"])
        self.assertIn("source_evidence", attempts[100])
        self.assertEqual({row["outcome"] for row in report["helper_decisions"] if row["source"] == "finding"},
                         {"explicit_zero"})
        self.call("run", "--helpers", "1")
        self.assertEqual(self.call("report", reply["batch_id"])["attempts"], attempts)

    def test_batch_report_distinguishes_delivery_refusal_and_client_return(self):
        self.supply("first", risk="safety")
        self.supply("refused")
        self.supply("third")
        original = assistance.delivery

        def deliver(store, row, request, **options):
            if row["item"] == "refused" and (refuse := options.get("refuse")):
                refuse("evidence_restricted")
                return None
            return original(store, row, request, **options)

        with mock.patch.object(assistance, "delivery", side_effect=deliver):
            first = self.call("run", "--helpers", "3")
        decisions = self.call("report", first["batch_id"])["helper_decisions"]
        refused = next(row for row in decisions if row["outcome"] == "delivery_refused")
        self.assertGreater(refused["available"], 0)
        self.assertEqual(refused["delivery"], "evidence_restricted")
        packet = next(packet for run in first["iterations"] for packet in run.get("pending_assignments", ()))
        returned = self.answer(packet)
        self.assertEqual(self.answer(packet)["receipt"], returned["receipt"])
        report = self.call("report", first["batch_id"])
        decision = next(row for row in report["helper_decisions"] if row.get("packet_receipt") == returned["receipt"])
        self.assertEqual(decision["answer"]["outcome"], "answer")
        self.assertEqual(decision["host_events"], [])
        self.assertNotIn("Typed items", report["markdown"])

    def test_a_host_reserves_one_place_per_packet_and_the_batch_reports_the_launch(self):
        self.repository()
        self.supply(*(f"independent {n}" for n in range(8)))
        host = SimpleNamespace(launch=lambda packet: dict(status="dispatched", worker=packet["assignment"]))
        self.assertEqual(self.call("run", host=host)["helpers_started"], 8)
        self.supply("pump limit", component="pump/limit.py", cause="The pump exceeds its design limit.")
        self.supply("missing units", component="pump/limit.py", cause="The output does not state the sampling units.")
        self.supply("independent next")
        second = self.call("run", host=host)
        self.assertEqual(second["helpers_started"], 2)
        self.assertEqual(second["stops"]["helper_waiting"], 1)
        decisions = self.call("report", second["batch_id"])["helper_decisions"]
        waits = [row for row in decisions if row["source"] == "finding" and row["outcome"] == "capacity_full"]
        self.assertEqual([(row["caller_mode"], row["occupied"], row["available"]) for row in waits], [("host", 10, 0)])
        offers = [row for row in decisions if row["batch_id"] == second["batch_id"] and row["outcome"] == "offered"]
        self.assertEqual(len(offers), 2)
        self.assertTrue(all("dispatched" in row["host_events"] and "answer" not in row for row in offers))

    def test_another_session_uses_an_answer_and_asks_again_after_the_hold_time(self):
        (self.root / "limit.py").write_text("LIMIT = 60\n")
        self.supply("a", component="limit.py")
        packet, = self.call("run")["iterations"][0]["pending_assignments"]
        other = Store(self.root, session="second")
        held = self.call("run", store=other)
        self.assertEqual((held["helpers_started"], held["helpers_open"]), (0, 1))
        with mock.patch.object(runner, "HOLD_SECONDS", -1):
            reissued = self.call("run", store=other)
        second, = reissued["pending_assignments"]
        self.assertNotEqual(second["assignment"], packet["assignment"])
        typed = self.answer(second, store=other,
                            protected_behavior=dict(value="The limit is 60", source="limit.py:1", quote="LIMIT = 60"))
        self.assertEqual(len(typed["fields"]["accepted"]), 1, typed)
        self.assertEqual(self.call("run")["examined"], 1)
        self.assertNotIn("protected_behavior", self.rows()["a"]["proposal"]["missing"])

    def test_a_run_that_finds_its_open_assignment_again_has_an_end(self):
        self.supply("a")
        self.call("run", "--helpers", "0")
        chosen, = [row["id"] for row in self.rows().values()]
        first = self.call("run", "--finding", chosen)
        again = self.call("run", "--finding", chosen)
        self.assertEqual([packet["assignment"] for packet in again["pending_assignments"]],
                         [packet["assignment"] for run in first["iterations"] for packet in run["pending_assignments"]])
        with closing(runner.database(self.store, False)) as db:
            last = runner.last_pass(db, "run")
        self.assertTrue(last["finished_at"])
        self.assertEqual(last["ended_by"], "assistance_pending")

    def test_the_lost_holder_of_an_assignment_gives_it_to_the_next_finding(self):
        self.supply("a", "b", cause="One cause")
        self.call("run", "--helpers", "0")
        holder = next(name for name, row in self.rows().items() if runner._request_of(row, "awaiting_agent"))
        left, = {"a", "b"} - {holder}
        self.path.write_text("")
        self.supply(left, cause="One cause")
        # The line number of the remaining finding can change its evidence, so its revision can be new.
        reply = self.call("run")
        self.assertEqual((reply["examined"], reply["helpers_started"]), (1, 1))


class AutomaticRun(LoopTest):
    def code(self):
        return {name: data for name, data in self.files().items() if name.startswith("plant/") and "_local" not in name
                and "tmp/architecture-results" not in name}

    def test_off_takes_one_new_finding_and_leaves_each_older_one(self):
        self.supply("old 1", "old 2")
        self.call("consolidate")
        self.call("on")
        before, code = self.rows(), self.code()
        self.supply("new 1", "new 2")
        with mock.patch.object(assistance, "investigate", side_effect=AssertionError), mock.patch.object(
                assistance, "dispatch_host", side_effect=AssertionError):
            reply = self.event()
        self.assertEqual(reply["iterations"][0]["stages"], ["capture", "consolidate", "analyse"])
        after = self.rows()
        self.assertEqual({name: after[name] for name in before}, before)
        self.assertEqual(sorted(after[name]["position"] for name in ("new 1", "new 2")), [1, 2])
        self.assertFalse(any("proposal" in row for row in after.values()))
        self.assertFalse(self.event()["iterations"])
        self.assertEqual(self.code(), code)
        self.assertEqual(self.call("status")["assignments"], dict(waiting=0, open=0, answered=0, off=0))

    def test_full_mode_takes_older_findings_and_continues_after_its_time_limit(self):
        self.supply("old 1", "old 2", "old 3")
        self.supply("exception", valid_exception=True, evidence=["log"], investigation=dict(reasoning="The limit holds."))
        self.call("consolidate")
        self.call("on")
        self.full()
        self.limit(automatic_seconds=30)
        code, spent, original = self.code(), [], runner.elapsed

        def clock(store, start):
            return dict(original(store, start), seconds=31 if len(spent) >= 2 else 0)

        proposals = assistance.investigate

        def work(store, row, **options):
            spent.append(row["item"])
            return proposals(store, row, **options)

        with mock.patch.object(assistance, "investigate", side_effect=work), mock.patch.object(
                runner, "elapsed", side_effect=clock), mock.patch.object(
                assistance, "dispatch_host", side_effect=AssertionError):
            first = self.event()
        self.assertEqual((first["ended_by"], first["examined"], first["total"]), ("budget_seconds", 2, 4))
        self.assertEqual(first["helpers_started"], 0)
        seen = self.count_proposals()
        second = self.event()
        self.assertEqual((second["ended_by"], second["examined"]), ("no_distinct_work", 2))
        self.assertFalse(set(seen) & set(spent))
        self.assertEqual({**first["stops"], **second["stops"]}.keys(), {"helper_waiting", "justified_no_action"})
        self.assertEqual({row["proposal"]["information"] for row in self.rows().values()}, {"INCOMPLETE"})
        self.assertEqual(self.event()["examined"], 0)
        self.assertEqual(self.code(), code)
        # The next interactive session receives the saved assignments with its own identity.
        session = Store(self.root, session="interactive")
        reply = self.call("run", store=session)
        self.assertEqual((reply["examined"], reply["helpers_started"], reply["helpers_waiting"]), (0, 3, 0))
        packet = self.call("review", "--assignment", reply["pending_assignments"][0]["assignment"], store=session)
        self.assertTrue(packet["packet"]["missing_items"])

    def test_the_default_time_limit_and_the_request_limits(self):
        self.assertEqual(runner.run_budget(self.store, True, full=True)["seconds"], runner.AUTOMATIC_SECONDS)
        self.store.base.mkdir(parents=True, exist_ok=True)
        self.limit(automatic_seconds=600, seconds=90, model_calls=5)
        budget = runner.run_budget(self.store, True, full=True)
        self.assertEqual((budget["seconds"], budget["model_calls"]), (90, 0))
        self.assertNotIn("findings", budget)
        self.assertEqual(runner.run_budget(self.store, True)["findings"], 1)

    def test_a_stopped_automatic_run_keeps_no_hold_on_its_finding(self):
        self.supply("a", "b")
        self.call("on")
        self.full()
        with mock.patch.object(assistance, "investigate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run", automatic=True)
        self.assertEqual(self.call("run")["examined"], 2)

    def test_two_events_at_one_time_give_one_worker(self):
        self.supply(*(f"finding {n}" for n in range(12)))
        self.call("on")
        self.full()
        words = [sys.executable, "-B", str(PACKAGE / "scripts/eng_sk.py"), "capture", "collect", "--compact"]
        workers = [subprocess.Popen(words, cwd=self.root, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True) for _ in range(2)]
        replies = []
        for worker in workers:
            out, err = worker.communicate(timeout=120)
            self.assertEqual(worker.returncode, 0, err)
            replies.append(json.loads(out)["dreamon"])
        self.assertEqual(sum(reply.get("examined", 0) for reply in replies), 12)
        self.assertEqual({row["position"] for row in self.rows().values()}, {3})
        with dreamon.only_run(self.store, "project"):
            busy = self.event()
        self.assertEqual((busy["status"], busy["reason"]), ("SKIPPED", "another run holds the project lock"))

    def test_only_a_confirmed_owner_changes_full_mode(self):
        with self.assertRaisesRegex(ValueError, "Only the owner"):
            self.call("on", "automatic-full")
        self.assertEqual(self.call("on", "automatic-full", confirm=lambda _: False), dict(status="CANCELLED"))
        self.assertFalse(self.call("status")["automatic_full"])
        with self.assertRaises(ValueError):
            self.call("on", "automatic-full", "project", confirm=lambda _: True)
        asked = []
        reply = self.call("on", "automatic-full", confirm=lambda request: asked.append(request) or True)
        self.assertIn("starts no helper", asked[0]["permits"])
        self.assertIn("/eng_sk_dreamon on", reply["continuation"])
        self.call("on")
        status = self.call("status")
        self.assertTrue(status["automatic_full"] and status["effective"]["project"]["propose"])
        self.assertFalse(status["effective"]["project"]["implement"])
        self.call("off", "propose")
        self.assertFalse(self.call("status")["effective"]["project"]["propose"])
        self.call("off", "automatic-full", confirm=lambda _: True)
        self.assertIs(self.store.snapshot()[runner.KEY]["automatic_full"], False)


class StatusText(LoopTest):
    def text(self):
        return self.call("status")["text"]

    def test_each_state_names_its_reason_and_the_next_action(self):
        empty = self.text()
        self.assertIn("automatic full mode is off", empty)
        self.assertIn("/eng_sk_dreamon run", empty)
        self.assertIn("No DreamOn run is on record", empty)
        self.assertIn("The queue holds no finding", empty)
        self.supply("a", "b", "c")
        self.call("consolidate")
        self.assertIn("3 findings: 3 wait for the analysis", self.text())
        self.call("run", "--helpers", "1")
        status = self.call("status")
        self.assertIn("The last DreamOn run ended at", status["text"])
        self.assertIn("because no eligible finding was left. It examined 3 of 3 findings", status["text"])
        self.assertIn("3 of them are INCOMPLETE", status["text"])
        self.assertIn("2 helper assignments without an offer, 1 offered without an answer", status["text"])
        self.assertEqual((status["incomplete"], status["stage_counts"], status["stages_total"]), (3, {"review": 3}, 3))
        self.assertEqual(status["next_action"], "Type `/eng_sk_dreamon run` to continue.")
        self.call("run")
        self.assertIn("eng_sk record", self.call("status")["next_action"])
        self.full()
        self.assertIn("no event starts a DreamOn tool", self.text())
        self.call("on")
        self.assertIn("DreamOn waits for the next event", self.text())
        with dreamon.only_run(self.store, "project"):
            running = self.call("status")
        self.assertEqual(running["state"], "running")
        self.assertIn("DreamOn runs now in the area project", running["text"])

    def test_the_status_names_each_tool_that_worked(self):
        self.supply("a", "b")
        self.call("on")
        with closing(runner.database(self.store, True)) as db, db:      # A record of an earlier version stays readable.
            old = runner.new_pass("0" * 32, True, "background", ["project"])
            old.pop("tools")
            runner.save_pass(db, dict(old, finished_at=1.0, ended_by="background_complete"))
        runner.after_event(self.store, None)
        self.call("run", "--helpers", "0")
        status = self.call("status")
        self.assertEqual({name: used["uses"] for name, used in status["tools"].items()},
                         {"DreamOn run": 1, "DreamOn compact": 1, "DreamOn consolidate": 1, "DreamOn analyse": 1})
        for used in status["tools"].values():
            self.assertLessEqual(used["started_at"], used["finished_at"])
        self.assertEqual((status["tools"]["DreamOn consolidate"]["inputs"], status["tools"]["DreamOn analyse"]["outputs"]), (2, 1))
        self.assertEqual(status["last_automatic"]["action"], "after_event")
        self.assertIn("DreamOn analyse", status["last_run"]["tools"])
        self.assertIn("DreamOn consolidate 1 time, the last at", status["text"])
        self.assertNotRegex(json.dumps(status), "background|utomatic run")

    def test_a_busy_database_still_names_the_present_run(self):
        self.supply("a")
        self.call("consolidate")
        with dreamon.only_run(self.store, "project"), closing(runner.database(self.store, True)) as db:
            db.execute("BEGIN EXCLUSIVE")
            with mock.patch.object(runner, "BUSY_SECONDS", 0.05):
                status = self.call("status")
            self.assertEqual(status["status"], "PARTIAL")
            self.assertIn("DreamOn runs now", status["text"])

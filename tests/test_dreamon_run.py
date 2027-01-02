"""Launch the same commands as the operator in disposable projects."""
from contextlib import closing
import gzip
import json
import os
from unittest import mock

try:
    from .test_dreamon import LOGBOOK, Project
except ImportError:
    from test_dreamon import LOGBOOK, Project

from harness import capture, dreamon, dreamon_run as runner
from harness.state import Store


class StageTest(Project):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        self.path = self.root / "_local/improvement-loop/project/findings.jsonl"
        self.path.parent.mkdir(parents=True)
        capture.turn_on(self.store)

    def cli(self, *args):
        return self.eng("/eng_sk_dreamon", *args)

    def call(self, *args, **opts):
        return runner.command(self.store, args, **opts)

    def supply(self, *names, **extra):
        with self.path.open("a") as stream:
            for name in names:
                print(json.dumps(dict(item=name, check="fit", **extra)), file=stream)

    def test_ordinary_investigation_delivery_requires_current_exact_receipt(self):
        self.cli("on", "assist-investigate")
        self.supply("gap", evidence=["fixture evidence"])
        self.cli("run")
        review = self.cli("review")
        packet, = review["pending_assignments"]
        pending, = review["pending"]
        self.assertEqual(packet["revision"], pending["revision"])
        self.assertEqual(packet["finding_id"], pending["id"])
        self.assertTrue(packet["gap_revision"])
        answer = dict(assignment=packet["assignment"], revision=packet["revision"], assignment_version="1",
                      references=[row["locator_digest"] for row in packet["evidence_references"]],
                      hypothesis="Scope gap", alternative="Read the original", counterexample="A second receipt",
                      consequence="No remedy proof", assumptions="One exact scope", model="fixture")
        withheld = self.eng("record", record={"dreamon_advice": answer}, code=2)
        self.assertIn("assignment receipt", json.dumps(withheld))
        answer["receipt"] = packet["receipt"]
        returned = self.eng("record", record={"dreamon_advice": answer})
        self.assertEqual((returned["authority"], returned["receipt"]), ("NONE", packet["receipt"]))
        self.assertTrue(returned["applicable_now"])
        self.assertEqual(self.cli("review")["pending_assignments"], [])
        self.cli("run")
        kept = next(row for row in self.cli("review")["pending"] if row["id"] == pending["id"])
        self.assertEqual(kept["assistance_receipts"][0]["receiver_event"], "read_by_investigation")
        self.assertEqual(kept["assistance_receipts"][0]["independent_outcome"], "UNKNOWN")
        from harness import wave_events
        rows, errors = wave_events.replay(self.root)
        self.assertFalse(errors)
        helpers = [row["event"] for row in rows if row["event"]["kind"] == "dreamon-helper"]
        used = [row["event"] for row in rows if row["event"]["kind"] == "dreamon-helper-use"]
        self.assertEqual([row["attempt_id"] for row in helpers], [packet["assignment"]])
        self.assertEqual([row["source"]["related_attempt"] for row in used], [packet["assignment"]])
        self.assertTrue(all(row["attempt_id"] is None for row in used))
        self.path.write_text(json.dumps(dict(item="gap", check="later evidence")) + "\n")
        retry = self.eng("record", record={"dreamon_advice": answer})
        self.assertEqual(retry["receipt"], packet["receipt"])
        self.assertTrue(retry["original_return"])
        self.assertFalse(retry["applicable_now"])

    def host_packet(self, outcome, **extra):
        self.supply("gap", evidence=["fixture evidence"])
        run, = self.call("run")["iterations"]
        packet, = run["pending_assignments"]
        answer = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        return run, packet, dict(answer, outcome=outcome, text="Scoped return", **extra)

    def test_worker_reopens_one_current_assignment_by_id(self):
        run, packet, answer = self.host_packet("partial")
        ident = packet["assignment"]
        before = self.call("report", run["id"])
        selected = self.cli("review", "--assignment", ident)
        self.assertEqual(selected["context"], {"item": "gap", "check": "fit"})
        self.assertEqual(selected["packet"]["receipt"], packet["receipt"])
        self.assertEqual(selected["packet"]["authority"], "NONE")
        self.assertNotIn("pending", selected)
        self.assertEqual(self.call("report", run["id"]), before)
        for bad in (str(self.path), "0" * 64):
            self.eng("/eng_sk_dreamon", "review", "--assignment", bad, code=2)
        with self.assertRaises(ValueError):
            runner.command(Store(self.root, session="other"), ["review", "--assignment", ident])
        reply = selected["return_fields"]
        reply.update(outcome="partial", text="Scoped return")
        self.assertEqual(reply, answer)
        self.eng("record", record={"dreamon_advice": reply})
        with self.assertRaises(ValueError):
            self.call("review", "--assignment", ident)
        continued, = self.call("run")["iterations"]
        self.assertEqual(continued["id"], run["id"])

    def test_manual_host_return_reopens_same_iteration(self):
        from harness import operations

        run, _, answer = self.host_packet("missing_source")
        for _ in range(2):
            self.assertEqual(operations.record_work(self.store, {"dreamon_advice": answer})["receipt"],
                             answer["receipt"])
        continued, = self.call("run")["iterations"]
        self.assertEqual(continued["id"], run["id"])
        pending, = self.call("review")["pending"]
        self.assertEqual(pending["assistance"][0]["outcome"], "partial_return")
        self.assertEqual(pending["investigation"]["return_checks"][answer["assignment"]]["result"], "UNKNOWN")

    def test_manual_host_discovered_source_reopens_bytes(self):
        from harness import operations
        from harness.state import digest

        (self.root / "source.txt").write_text("Local journal source")
        _, _, answer = self.host_packet("discovered_source", source="source.txt")
        operations.record_work(self.store, {"dreamon_advice": answer})
        self.call("run")
        pending, = self.call("review")["pending"]
        check = pending["investigation"]["return_checks"][answer["assignment"]]
        self.assertEqual(check["source_digest"], digest(b"Local journal source"))

    def test_manual_host_tracks_distinct_dispatch_phases(self):
        from harness import operations

        run, packet, answer = self.host_packet("partial")
        identity = {key: packet[key] for key in ("assignment", "receipt")}
        for phase in ("dispatching", "dispatched", "executed"):
            if phase == "dispatched":
                with self.assertRaisesRegex(ValueError, "invalid DreamOn host observation"):
                    operations.record_work(self.store, {"dreamon_advice": dict(identity, event=phase, worker="task", private=True)})
            event = dict(identity, event=phase, worker="observed host worker, pass" + "word=test123" if phase != "dispatching" else None)
            reply = operations.record_work(self.store, {"dreamon_advice": event})
            self.assertEqual((reply["event"], [row["field"] for row in reply.get("warnings", ())]),
                             (phase, [] if phase == "dispatching" else ["worker"]))
        with closing(runner.database(self.store, False)) as database:
            stored, = runner._runs(database, ident=run["id"])
        self.assertEqual(set(stored["pending_assignments"][0]["host_events"]),
                         {"dispatching", "dispatched", "executed"})
        operations.record_work(self.store, {"dreamon_advice": answer})
        self.assertTrue(self.store.snapshot()["dreamon_advice"][packet["assignment"]]["host_execution"])
        self.call("run")
        result = self.call("report", run["id"])["stats"]["summary"]
        self.assertEqual(result["observed_host_executions"], 1)
        self.assertEqual(result["work"]["improvement"]["metrics"]["calls"]["observed"], 0)


    def test_manual_host_finding_selection_keeps_queue_and_pending_packet(self):
        self.supply("first", "selected", "last")
        self.call("consolidate")
        rows = self.call("review")["pending"]
        ident = next(row["id"] for row in rows if row["item"] == "selected")
        run, = self.call("run", "--finding", ident)["iterations"]
        packet, = run["pending_assignments"]
        self.assertEqual(packet["finding_id"], ident)
        again = self.call("run", "--finding", ident)
        self.assertEqual(again["iteration"], run["id"])
        self.assertEqual(again["pending_assignments"], [packet])
        pending = self.call("review")["pending"]
        self.assertEqual({row["item"]: row["position"] for row in pending},
                         {"first": 1, "selected": 3, "last": 1})

    def test_cli_passes_helper_only_to_requested_manual_stage(self):
        import io
        from types import SimpleNamespace
        from harness import cli

        self.supply("gap", evidence=["fixture evidence"])
        def launch(packet):
            self.assertIsNone(dreamon.running(self.store))
            self.assertTrue(packet["question"])
            return dict(status="executed", worker="reviewer-1",
                        answer=dict(outcome="partial", text="The finding lacks the observed result."))

        host = SimpleNamespace(launch=mock.Mock(side_effect=launch))
        def invoke(action):
            with mock.patch.object(cli, "Store", return_value=self.store), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(cli.main(["/eng_sk_dreamon", action], dreamon_host=host), 0)
                return json.loads(out.getvalue())

        invoke("status")
        host.launch.assert_not_called()
        result = invoke("run")
        progress, = result["host_progress"]
        self.assertEqual(progress["status"], "returned")
        self.assertEqual(progress["iteration"], result["iterations"][0]["id"])
        invoke("status")
        host.launch.assert_called_once()

    def test_callable_host_launches_outside_lock_and_returns_for_same_iteration(self):
        from types import SimpleNamespace

        self.supply("gap")

        def launch(packet):
            self.assertIsNone(dreamon.running(self.store))
            return dict(status="executed", worker="helper-a", answer=dict(outcome="partial", text="Partial result"))

        host = SimpleNamespace(launch=mock.Mock(side_effect=launch))
        response = self.call("run", host=host)
        run, = response["iterations"]
        progress, = response["host_progress"]
        self.assertEqual((progress["status"], progress["iteration"]), ("returned", run["id"]))
        continued, = self.call("run")["iterations"]
        self.assertEqual(continued["id"], run["id"])
        host.launch.assert_called_once()

    def host_command(self, host, *args, record=None):
        import socket
        import subprocess
        import sys
        from pathlib import Path
        from installers.multiclient.adapter.bind_runtime import bind

        if not hasattr(self, "bound_helper"):
            binding = bind(self.root, Path(__file__).resolve().parents[1])
            self.bound_helper = self.root / binding["helper"]
        helper = self.bound_helper
        parent, child = socket.socketpair()
        with parent, child:
            parent.settimeout(30)
            env = dict(self.env, ENGINEERING_SKILLS_DREAMON_FD=str(child.fileno()))
            with subprocess.Popen([sys.executable, "-B", str(helper), "scripts/eng_sk.py", *args],
                                  cwd=self.root, env=env, pass_fds=(child.fileno(),),
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                child.close()
                if record is not None:
                    proc.stdin.write(json.dumps(record).encode())
                proc.stdin.close()
                proc.stdin = None
                with parent.makefile("rb") as stream:
                    for line in stream:
                        request = json.loads(line)
                        self.assertEqual(request["version"], 1)
                        self.assertEqual(request["project"], self.store.key)
                        try:
                            result = host(request)
                        except OSError:
                            parent.shutdown(socket.SHUT_WR)
                            break
                        reply = dict(version=1, assignment=request["assignment"],
                                     method=request["method"], result=result)
                        parent.sendall((json.dumps(reply) + "\n").encode())
                stdout, stderr = proc.communicate(timeout=30)
                self.assertEqual(proc.returncode, 0, stderr)
                return json.loads(stdout)

    def test_installed_stop_cancels_the_recorded_worker(self):
        self.supply("gap")
        requests = []
        def host(request):
            requests.append(request)
            if request["method"] == "launch":
                return dict(status="dispatched", worker="worker-1")
            return True

        self.host_command(host, "/eng_sk_dreamon", "status")
        self.assertEqual(requests, [])
        result = self.host_command(host, "/eng_sk_dreamon", "run")
        self.assertEqual([r["method"] for r in requests], ["launch"])
        run, = result["iterations"]
        reply = self.host_command(host, "record", record=dict(dreamon_advice=dict(
            event="stop_iteration", iteration=run["id"])))
        self.assertEqual(reply["host_cancel_workers"], [])
        self.assertEqual([r["method"] for r in requests], ["launch", "cancel"])
        self.assertEqual(requests[1]["worker"], "worker-1")
        self.assertEqual(requests[1]["assignment"], requests[0]["assignment"])

    def test_plain_run_reconnects_worker_and_reopens_source_without_selection(self):
        import subprocess
        import sys
        from harness.state import digest

        source = self.root / "measurement.json"
        source.write_text(json.dumps(dict(limit=10, measured=12, unit="mm")))
        self.supply("clearance", evidence=[source.name])
        finished = {}
        worker = """
import json, os, sys
from pathlib import Path
packet = json.load(sys.stdin)
assert packet["authority"] == "NONE" and packet["question"]
ref = next(r for r in packet["evidence_references"] if r["locator"] == "measurement.json")
data = json.loads(Path(ref["locator"]).read_bytes())
delta = data["measured"] - data["limit"]
answer = dict(outcome="discovered_source", source=ref["locator"], references=[ref["locator_digest"]],
              text=f"Clearance difference {delta} {data['unit']}")
print(json.dumps(dict(status="executed", worker=f"helper-{os.getpid()}", answer=answer)))
"""
        def launch(packet):
            self.assertIsNone(dreamon.running(self.store))
            result = subprocess.run([sys.executable, "-B", "-c", worker], cwd=self.root, text=True,
                                    input=json.dumps(packet), capture_output=True, check=True, timeout=10)
            finished[packet["assignment"]] = json.loads(result.stdout)
            raise OSError("lost delivery after worker exit")

        requests = []
        def host(request):
            requests.append((request["method"], request["assignment"]))
            if request["method"] == "launch":
                launch(request["packet"])
            return finished[request["assignment"]]

        def invoke():
            return self.host_command(host, "/eng_sk_dreamon", "run")

        first = invoke()
        self.assertEqual(first["host_progress"][0]["status"], "reconnect_required")
        iteration, = first["iterations"]
        assignment, = finished
        retry = invoke()
        self.assertEqual(retry["stop"], "assistance_pending")
        self.assertEqual(retry["host_progress"][0]["status"], "returned")
        continued, = invoke()["iterations"]
        self.assertEqual(continued["id"], iteration["id"])
        pending, = self.call("review")["pending"]
        investigation = pending["investigation"]
        self.assertEqual(investigation["advice"][assignment]["text"], "Clearance difference 2 mm")
        self.assertEqual(investigation["return_checks"][assignment]["source_digest"], digest(source.read_bytes()))
        self.assertEqual(requests, [("launch", assignment), ("lookup", assignment)])

    def test_unavailable_lookup_does_not_starve_a_completed_sibling(self):
        from types import SimpleNamespace
        self.supply("first", "second")
        host = SimpleNamespace(launch=mock.Mock(side_effect=OSError("response lost")))
        runs = self.call("run", host=host)["iterations"]
        first, second = [run["pending_assignments"][0]["assignment"] for run in runs]
        def lookup(ident):
            if ident == first:
                return None
            self.assertEqual(ident, second)
            return dict(status="executed", worker="helper-b",
                        answer=dict(outcome="partial", text="Second source lacks a check result."))

        host.lookup = mock.Mock(side_effect=lookup)
        waiting = self.call("run", host=host)
        self.assertEqual(host.lookup.call_args_list, [mock.call(first), mock.call(second)])
        self.assertEqual([row["status"] for row in waiting["host_progress"]], ["reconnect_required", "returned"])
        self.assertEqual(waiting["helpers_started"], 0)
        after = self.call("run", host=host)
        resumed, = after["iterations"]
        self.assertEqual(resumed["id"], runs[1]["id"])
        self.assertEqual([packet["assignment"] for packet in after["pending_assignments"]], [first])
        self.assertEqual(host.launch.call_count, 2)

    def test_callable_host_reconnects_uncertain_launch_without_relaunch(self):
        from types import SimpleNamespace

        self.supply("gap")
        reader = SimpleNamespace(lookup=mock.Mock())
        fresh = self.call("run", host=reader)
        self.assertEqual(fresh["host_progress"][0]["status"], "host_unavailable")
        reader.lookup.assert_not_called()
        host = SimpleNamespace(launch=mock.Mock(side_effect=OSError("response lost")))
        run, = fresh["iterations"]
        packet, = run["pending_assignments"]
        response = self.call("run", host=host)
        self.assertEqual(response["host_progress"][0]["status"], "reconnect_required")
        retry = self.call("run", "--finding", packet["finding_id"], host=host)
        self.assertEqual(retry["host_progress"][0]["status"], "reconnect_required")
        reader.lookup = mock.Mock(return_value=dict(status="executed", worker="helper-a",
                                                 answer=dict(outcome="missing_source", text="Source remains missing")))
        retry = self.call("run", "--finding", packet["finding_id"], host=reader)
        self.assertEqual(retry["host_progress"][0]["status"], "returned")
        reader.lookup.assert_called_once_with(packet["assignment"])
        host.launch.assert_called_once()

    def test_callable_host_runs_isolated_proposal_without_implementation(self):
        from types import SimpleNamespace

        self.supply("gap")
        self.call("consolidate")
        self.call("analyse")
        host = SimpleNamespace(launch=lambda _: dict(status="executed", worker="helper-a",
                               answer=dict(outcome="partial", text="Partial result")))
        response = self.call("propose", host=host)
        run, = response["iterations"]
        self.assertEqual(run["stages"], ["propose"])
        self.assertEqual(response["host_progress"][0]["status"], "returned")
        amended, = self.call("propose")["iterations"]
        self.assertEqual(amended["id"], run["id"])
        self.assertNotIn("implement", amended["stages"])

    def test_callable_host_serves_isolated_fix_review_without_applying_effect(self):
        from types import SimpleNamespace
        from harness import dreamon_assistance as assistance

        self.supply("gap")
        self.call("consolidate")
        self.call("analyse")
        self.call("off", "assist-investigate")
        self.call("propose")

        def fix_review(store, row):
            return assistance.request(store, row, "fix", "Review the protected failure"), "independent check needed"

        host = SimpleNamespace(launch=lambda _: dict(status="dispatched", worker="helper-a"))
        with mock.patch.object(runner, "_repair", return_value=True), mock.patch.object(assistance, "fix_review", fix_review):
            result = self.call("implement", host=host)
        iteration, = result["iterations"]
        packet, = iteration["pending_assignments"]
        self.assertEqual(packet["stage"], "fix")
        self.assertEqual(iteration["stages"], [])
        self.assertEqual(result["host_progress"][0]["status"], "dispatched")

    def test_callable_host_invalid_return_preserves_independent_queued_work(self):
        from types import SimpleNamespace

        self.supply("gap")
        host = SimpleNamespace(launch=lambda _: dict(status="executed", worker="helper-a",
                               answer=dict(outcome="partial", text="Other result", revision="foreign")))
        result = self.call("run", host=host)
        self.assertEqual(result["host_progress"][0]["status"], "host_observation_unavailable")
        self.assertEqual(result["iterations"][0]["stop"], "assistance_pending")
        self.assertEqual(self.store.snapshot().get("dreamon_advice", {}), {})
        self.supply("independent")
        run, = self.call("run")["iterations"]
        self.assertNotEqual(run["id"], result["iterations"][0]["id"])

    def test_callable_host_stop_during_launch_cancels_the_late_worker(self):
        from types import SimpleNamespace
        from harness import dreamon_assistance as assistance

        self.supply("gap")

        def launch(packet):
            stopped = assistance.receive(self.store, dict(event="stop_iteration", iteration=packet["iteration"]))
            self.assertEqual(stopped["host_reconnect_assignments"], [packet["assignment"]])
            return dict(status="dispatched", worker="helper-a")

        host = SimpleNamespace(launch=launch, cancel=mock.Mock(return_value=True))
        result = self.call("run", host=host)
        progress, = result["host_progress"]
        self.assertEqual(progress["status"], "cancelled")
        host.cancel.assert_called_once_with(progress["assignment"], "helper-a")

    def test_callable_host_stop_reconnects_when_dispatch_handle_was_lost(self):
        from types import SimpleNamespace
        from harness import dreamon_assistance as assistance

        self.supply("gap")
        host = SimpleNamespace(launch=mock.Mock(side_effect=OSError("unconfirmed")),
                               lookup=mock.Mock(return_value=dict(status="dispatched", worker="helper-a")),
                               cancel=mock.Mock(return_value=True))
        run, = self.call("run", host=host)["iterations"]
        packet, = run["pending_assignments"]
        reply = assistance.receive(self.store, dict(event="stop_iteration", iteration=run["id"]), host=host)
        self.assertEqual(reply["host_cancel_workers"], [])
        self.assertEqual(reply["host_reconnect_assignments"], [])
        host.lookup.assert_called_once_with(packet["assignment"])
        host.cancel.assert_called_once_with(packet["assignment"], "helper-a")

    def test_helper_records_continue_while_run_holds_project_lock(self):
        from harness import operations

        run, packet, _ = self.host_packet("partial")
        event = dict(assignment=packet["assignment"], receipt=packet["receipt"], event="dispatching")
        acknowledgment = dict(event="received_result", iteration=run["id"], delivery_id=run["delivery_id"],
                              delivery_digest=run["delivery_digest"])
        with runner.dreamon.only_run(self.store, "project", run="a" * 32):
            self.assertEqual(operations.record_work(self.store, {"dreamon_advice": event})["event"], "dispatching")
            self.assertFalse(operations.record_work(self.store, {"dreamon_advice": acknowledgment})["original_acknowledgment"])
        self.assertTrue(operations.record_work(self.store, {"dreamon_advice": acknowledgment})["original_acknowledgment"])
        with self.assertRaisesRegex(ValueError, "digest differs"):
            operations.record_work(self.store, {"dreamon_advice": dict(acknowledgment, delivery_digest="wrong")})

    def test_manual_host_lost_acknowledgment_reopens_exact_receipt(self):
        from harness import operations

        run, _, _ = self.host_packet("partial")
        receipt = self.call("report", run["id"])["deliveries"][run["delivery_id"]]
        self.assertFalse(receipt["acknowledged"])
        answer = dict(event="received_result", iteration=run["id"], delivery_id=run["delivery_id"],
                      delivery_digest=run["delivery_digest"])
        with self.assertRaisesRegex(ValueError, "digest differs"):
            operations.record_work(self.store, {"dreamon_advice": dict(answer, delivery_digest="wrong")})
        for duplicate in (False, True):
            reply = operations.record_work(self.store, {"dreamon_advice": answer})
            self.assertEqual(reply["original_acknowledgment"], duplicate)
        self.assertTrue(self.call("report", run["id"])["deliveries"][run["delivery_id"]]["acknowledged"])

    def test_manual_host_stop_prevents_launch_and_recovers_no_effect(self):
        from harness import operations

        run, packet, _ = self.host_packet("partial")
        stop = {"event": "stop_iteration", "iteration": run["id"]}
        operations.record_work(self.store, {"dreamon_advice": stop})
        event = dict(assignment=packet["assignment"], receipt=packet["receipt"], event="dispatching")
        with self.assertRaisesRegex(ValueError, "stopped"):
            operations.record_work(self.store, {"dreamon_advice": event})
        stop["event"] = "recover_stop"
        recovered = operations.record_work(self.store, {"dreamon_advice": stop})
        self.assertEqual(recovered["effect"], "no_effect_receipt")
        self.supply("independent")
        next_run, = self.call("run")["iterations"]
        self.assertNotEqual(run["id"], next_run["id"])

    def test_memory_decision_requires_confirmation_and_preserves_a_prior_decision(self):
        from harness import cli, commands, reported_work

        candidate = dict(id="fixture-memory", tasks=["fixture evidence"], kind="rule", count=2,
                         decided=None, scope={"object": "counter"})
        with mock.patch.object(runner.workflow_usage, "proposals", return_value={"proposals": [candidate]}):
            self.call("off", "agents", "memory")
            run, = self.call("run", "memory")["iterations"]
            words = ("memory-decision", run["id"], "accept")
            self.assertEqual(self.call(*words, confirm=lambda _: False)["status"], "CANCELLED")
            with self.assertRaisesRegex(ValueError, "confirmation"):
                self.call(*words)
            parsed = commands.parse("/eng_sk_dreamon " + " ".join(words))
            self.assertEqual(parsed.action, "memory-decision")
            with mock.patch.object(cli.sys.stdin, "isatty", return_value=True), mock.patch.object(
                cli.sys.stderr, "isatty", return_value=True
            ), mock.patch.object(cli, "confirm_dreamon", return_value=True) as confirm:
                written = cli.dreamon_command(self.store, parsed)
            confirm.assert_called_once()
            self.assertEqual(written["revision"], 1)
            repeated = self.call(*words)
            self.assertTrue(repeated["recovered"])
            with self.assertRaisesRegex(ValueError, "different decision"):
                self.call("memory-decision", run["id"], "reject", confirm=lambda _: True)
            entries = reported_work.entries(self.store.snapshot())
            self.assertEqual(list(entries), [written["id"]])
            self.assertEqual(len(entries[written["id"]]["revisions"]), 1)

    def test_manual_host_missing_return_preserves_independent_candidate(self):
        from harness import operations

        run, packet, _ = self.host_packet("partial")
        event = dict(assignment=packet["assignment"], receipt=packet["receipt"], event="unavailable")
        operations.record_work(self.store, {"dreamon_advice": event})
        self.supply("independent")
        independent, = self.call("run")["iterations"]
        self.assertNotEqual(run["id"], independent["id"])
        self.assertEqual(self.call("review")["pending"][0]["item"], "gap")

    def test_manual_host_rejects_stale_return_and_preserves_changed_item(self):
        from harness import operations

        _, _, answer = self.host_packet("partial")
        self.path.write_text(json.dumps(dict(item="gap", check="fit", evidence=["changed"])) + "\n")
        with self.assertRaisesRegex(ValueError, "stale finding"):
            operations.record_work(self.store, {"dreamon_advice": answer})
        current, = self.call("run")["iterations"]
        self.assertNotEqual(current["pending_assignments"][0]["revision"], answer["revision"])

    def test_manual_host_policy_denies_launch_after_disable(self):
        from harness import operations

        _, packet, _ = self.host_packet("partial")
        self.call("off", "assist-investigate", "project")
        event = dict(assignment=packet["assignment"], receipt=packet["receipt"], event="dispatching")
        with self.assertRaisesRegex(ValueError, "permission changed"):
            operations.record_work(self.store, {"dreamon_advice": event})
        self.assertEqual(self.call("review")["pending_assignments"], [])
        with self.assertRaisesRegex(ValueError, "permission changed"):
            self.call("review", "--assignment", packet["assignment"])

    def test_journal_retrieval_keeps_distinct_gaps_and_original_scope(self):
        from harness import operations, reported_work

        foreign = Store(self.root, session="other session")
        operations.record_work(foreign, dict(id="other", failures=[dict(failure="foreign content")]))
        operations.record_work(self.store, dict(id="owned", failures=[dict(failure="owned content")]))
        foreign_event = reported_work.event_key(foreign, "reported:other", 1)
        owned_event = reported_work.event_key(self.store, "reported:owned", 1)
        for case in ("distinct", "duplicate", "without scope", "partial", "failed", "denied", "budget"):
            with self.subTest(case=case):
                refs = ["1:10", "1:11"] if case != "duplicate" else ["1:10", "1:10", "1:11"]
                scope = {} if case == "without scope" else {"knowledge": {"recall": "existing query"}}
                finding = dict(id=case, kind="failure", scope=scope, refs=refs, evidence=refs,
                               unresolved_journal_refs=refs,
                               unresolved_journal_events={"1:10": foreign_event, "1:11": owned_event})
                observed = []

                def retrieve(store, item, *, seconds, stop=None, journal_recalls=None):
                    recall = (item.get("scope") or {}).get("knowledge", {}).get("recall", "")
                    observed.append(recall)
                    if "1:10" in recall:
                        if case == "failed":
                            raise OSError("reader interrupted")
                        if case == "denied":
                            return {"status": "local knowledge access denied"}
                        if case == "partial":
                            return {"status": "checked", "recall": {"status": "incomplete", "next": "cursor"}}
                    return {"status": "checked"}

                with mock.patch.object(runner, "groups", return_value=[finding]), mock.patch(
                    "harness.knowledge_retrieval.investigate", side_effect=retrieve
                ):
                    if case == "budget":
                        original = runner.run_budget
                        with mock.patch.object(runner, "run_budget", side_effect=lambda *args: original(*args) | {"seconds": 1}), mock.patch.object(
                            runner, "elapsed", side_effect=lambda *args: {
                                "seconds": 1 if observed else 0
                            }
                        ):
                            self.call("run", "--finding", case)
                    else:
                        self.call("run", "--finding", case)
                    row = next(row for row in self.call("review")["pending"] if row["id"] == case)
                investigation = row["investigation"]
                self.assertEqual(investigation["local_retrieval"], {"status": "checked"})
                results = investigation.get("journal_retrieval", [])
                self.assertEqual([entry["log_ref"] for entry in results], ["1:10", "1:11"])
                self.assertEqual(observed[0], scope.get("knowledge", {}).get("recall", ""))
                self.assertEqual(len(observed), 1 if case == "budget" else 3)
                self.assertEqual(results[0]["journal"], {"status": "journal revision belongs to another session"})
                self.assertEqual(results[1]["journal"], {"status": "owned journal revision located",
                                                        "record": "reported:owned", "revision": 1})
                for entry in results:
                    self.assertEqual(entry["continuation"]["finding"], case)
                    self.assertEqual(entry["continuation"]["recall"], entry["question"])
                expected = {"failed": "local lookup failed", "denied": "local knowledge access denied",
                            "budget": "time budget exhausted"}.get(case, "checked")
                self.assertEqual(results[0]["result"]["status"], expected)
                if case == "partial":
                    self.assertEqual(results[0]["result"]["recall"]["next"], "cursor")

    def test_one_run_shares_completed_journal_searches_and_retries_failed_searches(self):
        from harness import operations

        refs = ["1:10", "1:11"]
        findings = [dict(id=name, item=name, kind="failure", refs=refs, evidence=refs,
                         unresolved_journal_refs=refs, scope={"knowledge": {"recall": name}})
                    for name in ("first", "second", "third")]
        searches = []

        def page(store, state, text, **kwargs):
            searches.append(text)
            if "1:11" in text and sum("1:11" in search for search in searches) == 1:
                raise OSError("reader interrupted")
            return dict(status="EMPTY", references=[], required=[], next=None)

        with mock.patch.object(runner, "groups", return_value=findings), mock.patch.object(
            operations, "recall_page", side_effect=page
        ):
            self.call("run", "--helpers", "5")
            rows = {row["id"]: row for row in self.call("review")["pending"]}

        self.assertEqual(sum("1:10" in search for search in searches), 1)
        self.assertEqual(sum("1:11" in search for search in searches), 2)
        for finding in findings:
            row = rows[finding["id"]]
            result = row["investigation"]
            self.assertIn(finding["id"], searches)
            entries = result["journal_retrieval"]
            self.assertEqual([entry["log_ref"] for entry in entries], refs)
            for entry in entries:
                self.assertEqual(entry["continuation"]["finding"], row["id"])
                self.assertEqual(entry["result"]["finding_revision"], row["revision"])
        statuses = [row["investigation"]["journal_retrieval"][1]["result"]["recall"]["status"]
                    for row in rows.values()]
        self.assertCountEqual(statuses, ["recall unavailable", "EMPTY", "EMPTY"])

    def test_missing_journal_revision_without_disposition_builds_question(self):
        with mock.patch.object(runner, "groups", return_value=[
            dict(id="1:10", kind="failure", refs=["1:10"], evidence=["1:10"],
                 unresolved_journal_refs=["1:10"])
        ]):
            run, = self.call("run")["iterations"]
            row, = self.call("review")["pending"]
            self.assertFalse(row["observation_dispositions"])
            self.assertIn("owned journal revision for log reference 1:10",
                          run["pending_assignments"][0]["question"])
            self.assertIn("local_retrieval", row["investigation"])

    def test_invalid_paid_limits_leave_local_stages_available(self):
        private_file = self.store.base / "dreamon-limits.json"
        private_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_file.write_text('{"cost":"missing"}')
        private_file.chmod(0o600)
        run, _, _ = self.host_packet("partial")
        self.assertIn("propose", run["stages"])
        self.assertEqual(self.call("status")["resources"]["model_calls"], 0)

    def test_select_one_protected_finding_without_trusting_imported_controls(self):
        for risk in ("safety", "privacy", "authority"):
            self.supply(risk, risk=risk)
        self.supply("frequent", occurrences=900, interrupted_effect=True, effect_state="UNCERTAIN",
                    ranking={"serious": True}, follow_up={"decision": "KEEP_OBSERVING"})
        for left in (3, 2, 1):
            result = self.call("run", "--iterations", "1", manual=True)
            run, = result["iterations"]
            self.assertTrue(run["readiness_stop"])
            self.assertEqual((result["examined"], result["total"], result["ended_by"]), (1, left + 1, "iteration_limit"))
            row = self.call("review")["pending"]
            self.assertEqual(sum(r["item"] == "frequent" and r["position"] == 1 for r in row), 1)
        self.assertNotIn("follow_up", next(r for r in row if r["item"] == "frequent"))

    def test_missing_local_evidence_prevents_reuse(self):
        for name, review in zip(("null", "empty", "no link"), (None, {}, {"later": [{}]})):
            self.supply(name, effect_review=review, follow_up={"decision": "KEEP_OBSERVING"})
        for _ in range(3):
            self.call("run")
        pending = self.call("review")["pending"]
        self.assertEqual(len(pending), 3)
        for row in pending:
            self.assertTrue(row["follow_up"]["reuse_invalidated"])
            self.assertEqual(row["proposal"]["action"], "NO_ACTION")

    def test_implementation_requires_current_action_and_valid_review(self):
        proposal = dict(status="REVIEW", action="REPAIR", implementation_candidate=True)
        self.assertTrue(runner._repair(dict(proposal=proposal)))
        for action in ("REUSE", "CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "NO_ACTION", None):
            self.assertFalse(runner._repair(dict(proposal=dict(proposal, action=action))))
        self.assertFalse(runner._repair(dict(proposal=proposal, follow_up={"reuse_invalidated": True})))

    def test_project_controls_and_overrides(self):
        for area in ("engine", "memory", "knowledge"):
            self.cli("off", "analyse", area)
        enabled = self.cli("on")["effective"]
        self.assertEqual(enabled["project"], dict(enabled=True, capture=True, consolidate=True,
                                                  analyse=True, propose=False, implement=False))
        self.assertFalse(any(enabled[a]["analyse"] for a in enabled if a != "project"))
        self.cli("on", "propose", "project")
        self.cli("off")
        self.assertTrue(self.cli("on")["effective"]["project"]["propose"])
        self.assertFalse(self.cli("status")["effective"]["project"]["implement"])
        self.assertEqual(self.cli("review")["pending"], [])

    def test_required_flags_and_independent_logging(self):
        for name in ("capture", "consolidate", "project"):
            self.call("on")
            self.call("off", *([name, "project"] if name != "project" else [name]))
            self.assertFalse(self.call("status")["effective"]["project"]["enabled"])
            self.assertTrue(self.call("status")["effective"]["memory"]["enabled"])
            self.call("on", "project")
        self.call("off")
        self.assertEqual(capture.status(self.store)["capture"], "on")

    def test_isolated_stage_commands(self):
        self.supply("first")
        for stage in runner.STAGES:
            response = self.cli(stage)
            if stage == "capture":
                self.assertEqual([s["stage"] for s in response["stages"]], [stage])
                self.assertFalse(response["iterations"])
            elif stage == "implement":
                self.assertEqual(response["stop"], "assistance_pending")
                self.assertEqual(response["iterations"], [])
                self.assertEqual(response["stages"], [])
            else:
                self.assertEqual(response["iterations"][0]["stages"], [stage], response)
        self.assertEqual(self.cli("fix")["stop"], "assistance_pending")
        self.assertFalse(self.cli("status")["saved"])
        self.assertEqual(self.cli("review")["pending"][0]["proposal"]["status"], "OPEN")
        for command in ("review", "stats", "report", "status"):
            before = self.files()
            self.cli(command)
            self.assertEqual(before, self.files())

    def test_missing_and_stale_predecessors(self):
        for stage in ("analyse", "propose", "implement", "fix"):
            result = self.call(stage)
            self.assertTrue(result["missing"])
            self.assertFalse(result["iterations"])
        self.supply("one")
        self.call("consolidate")
        self.path.write_text("")
        for stage in ("analyse", "propose", "implement"):
            self.assertIn("stale", str(self.call(stage)["missing"]))
        self.supply("one")
        self.assertTrue(self.call("analyse")["iterations"])

    def test_bad_rows_do_not_hide_independent_work(self):
        for bad in (b"{", b"[]", b"\xff", b'{"item":null}'):
            with self.path.open("ab") as stream:
                stream.write(bad + b"\n")
        self.supply("survivor")
        result = self.call("consolidate")
        self.assertEqual(len(result["missing"]), 4)
        self.assertEqual(self.call("analyse")["remaining"], 1)

    def test_malformed_run_receipt_preserves_its_finding_and_continues_other_work(self):
        self.supply("shared")
        self.call("consolidate")
        with closing(runner.database(self.store, True)) as db, db:
            row, = runner.pending(db, ["project"])
            pin = dict(id="bad-run")
            runner.pin_work(db, pin, row, row["position"], None)
            db.execute("INSERT INTO runs VALUES(?,?)", ("bad-run", "{"))
        self.supply("independent")
        result = self.call("run")
        self.assertEqual(result["status"], "PARTIAL")
        self.assertTrue(any("iteration bad-run: unreadable run receipt" in text for text in result["missing"]))
        self.assertTrue(any("analyse" in run["stages"] for run in result["iterations"]))
        with closing(runner.database(self.store, True)) as db:
            self.assertEqual(db.execute("SELECT body FROM runs WHERE id='bad-run'").fetchone(), ("{",))
            self.assertEqual(db.execute("SELECT id,position,active FROM run_work WHERE runner='bad-run'").fetchone(),
                             (row["id"], row["position"], 1))
        repair = dict(id="bad-run", area="project", action="run", item=row["id"], revision=row["revision"],
                      stop="interrupted", stages=[])
        with closing(runner.database(self.store, True)) as db, db:
            db.execute("UPDATE runs SET body=? WHERE id='bad-run'", (json.dumps(repair),))
        retry = self.call("run")
        self.assertTrue(any(run["id"] == "bad-run" for run in retry["iterations"]))

    def test_an_unowned_damaged_run_blocks_implementation_and_keeps_analysis_available(self):
        self.supply("correction", "analysis")
        self.call("consolidate")
        with closing(runner.database(self.store, True)) as db, db:
            correction = next(row for row in runner.pending(db, ["project"]) if row["item"] == "correction")
            correction["proposal"] = dict(status="REVIEW", action="REPAIR", implementation_candidate=True)
            runner.save_work(db, correction, 3, True)
            db.execute("INSERT INTO runs VALUES(?,?)", ("unknown-effect", "{"))
        stopped = self.call("implement")
        self.assertIn("unresolved_run_ownership", stopped["missing"])
        self.assertTrue(any("iteration unknown-effect" in text for text in stopped["missing"]))
        self.assertFalse(any("implement" in run["stages"] for run in stopped["iterations"]))
        self.assertTrue(any("analyse" in run["stages"] for run in self.call("analyse")["iterations"]))

    def test_group_discovery_and_check_ends_continue_across_a_log_gap(self):
        book, folder = capture.logbook(), dreamon.log_folder(self.store)
        with book.directory(folder) as fd:
            log = book.load(fd)
            counter = book.tokenizer(log.state["reader"])
            for index in range(3):
                log.append(dict(kind="failure", text=f"Failure {index}", author="tester",
                                case=f"check:{index}", outcome="not fixed"), counter)
                if index == 2:
                    log.append(dict(kind="correction", text="Fixed the check.", author="tester",
                                    case="check:other", outcome="fixed"), counter)
                else:
                    log.new_segment()
        path = folder / book.seg(2)
        original = path.read_bytes()
        path.write_bytes(original.replace(b"Failure", b"Missing"))
        self.assertEqual(book.compact(folder)["read"], 3)
        errors = []
        groups = runner.groups(self.store, self.store.snapshot(), errors)
        self.assertEqual({row["id"] for row in groups}, {"1:1", "3:1"})
        self.assertTrue(all(row["log_coverage_incomplete"] for row in groups))
        self.assertTrue(any(path.name in error for error in errors))
        diagnostics = []
        self.assertEqual(set(capture.check_ends(self.store, diagnostics=diagnostics)), {"check:other"})
        self.assertEqual((diagnostics[0]["first"], diagnostics[0]["last"]), ("2:1", "2:1"))
        from harness import dreamon_evidence

        search = dreamon_evidence.local_search(self.store)
        self.assertEqual(search.check({}, "log:3:1", "Failure 2")["result"], "PASS")
        self.assertEqual(search.check({}, "log:2:1", "Failure 1")["coverage"]["first"], "2:1")
        path.write_bytes(original)
        self.assertEqual(search.check({}, "log:2:1", "Failure 1")["result"], "PASS")
        self.assertEqual(book.compact(folder)["read"], 1)
        errors.clear()
        groups = runner.groups(self.store, self.store.snapshot(), errors)
        self.assertEqual({row["id"] for row in groups}, {"1:1", "2:1", "3:1"})
        self.assertFalse(errors)

    def test_bare_explicit_and_area_runs_examine_each_new_finding(self):
        for args, names in (([], ("joint", "hinge")), (["run"], ("sensor",)), (["run", "--area", "project"], ("pin", "seal"))):
            self.supply(*names)
            result = self.cli(*args)
            self.assertEqual((len(result["iterations"]), result["examined"]), (len(names), len(names)))
            self.assertEqual(result["iterations"][0]["stages"], list(runner.STAGES[1:4]))
            self.assertTrue(result["iterations"][0]["readiness_stop"])
            self.assertTrue(result["remaining"])
        self.assertEqual(len(self.cli("report", "analyse")["stats"]["iterations"]), 5)

    def test_real_log_and_compaction(self):
        for i in range(3):
            self.add(f"missed case {i}", case=f"test{i}")
        self.assertTrue(self.cli("consolidate")["iterations"])
        self.assertEqual(self.cli("consolidate")["iterations"], [])
        self.assertTrue(self.cli("analyse")["iterations"])
        self.assertTrue(self.cli("review")["pending"][0]["evidence"])

    def test_automatic_capture_worker_and_fresh_trigger(self):
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {})["automatic_full"] = True
        self.cli("on")
        self.supply("one", "two", "three")
        first = self.eng("capture", "collect", "--compact")["dreamon"]
        self.assertEqual(first["iterations"][0]["stages"], ["capture", "consolidate", "analyse", "propose"])
        self.assertEqual((first["examined"], first["total"], first["helpers_started"]), (3, 3, 0))
        self.assertFalse(self.eng("capture", "collect", "--compact")["dreamon"]["iterations"])
        self.supply("self", origin="dreamon")
        self.assertFalse(self.call("run", automatic=True)["iterations"])
        self.supply("late")
        self.assertEqual(len(self.call("run", automatic=True)["iterations"]), 1)
        self.assertEqual(len(self.call("report")["stats"]["iterations"]), 2)

    def test_legacy_auto_does_not_authorize_analysis(self):
        dreamon.change(self.store, "on", "project")
        dreamon.change(self.store, "auto_on", "project")
        self.supply("one")
        self.assertNotIn("dreamon", capture.run(self.store, "collect", compact=True))
        self.assertEqual(self.call("review")["pending"], [])

    def test_no_loop_by_default_or_invalid_count(self):
        for invalid in ("0", "-1", "2.5", "1e2", "yes", " 1", "²"):
            with self.assertRaises(ValueError):
                self.call("run", "--iterations", invalid, manual=True)
        for args in (["--until-idle", "--iterations", "2"], ["--until-idle", "2"], ["--iterations"]):
            with self.assertRaises(ValueError):
                self.call("run", *args, manual=True)
        for options in ({}, {"automatic": True}, {"manual": True, "automatic": True}, {"manual": 1}):
            with self.assertRaises(ValueError):
                self.call("run", "--until-idle", **options)
        self.assertEqual(self.call("review")["pending"], [])

    def test_manual_loops_report_before_next(self):
        for args, n in ((["--iterations", "1"], 1), (["--iterations", "10"], 3), (["--until-idle"], 3)):
            seen = []
            self.supply(*(str(args)+str(i) for i in range(3)))
            def deliver(result):
                self.assertEqual(self.call("report")["stats"]["iteration"]["id"], result["id"])
                seen.append(result["id"])
            result = self.call("run", *args, manual=True, deliver=deliver)
            self.assertEqual(len(seen), n, result)
            self.assertEqual(len(set(seen)), n)
            self.assertEqual(self.call("status")["saved"], {})
            if n == 1:
                self.call("run", "--until-idle", manual=True)

    def test_user_stop_and_report_failure(self):
        self.supply("first", "second")
        self.assertEqual(self.call("run", stop=lambda: True)["stop"], "user_stop")
        self.assertEqual(self.call("review")["pending"], [])
        def broken(result):
            raise OSError("no space")
        self.assertEqual(self.call("run", "--until-idle", manual=True, deliver=broken)["stop"], "report_failed")
        self.assertEqual(len(self.call("report")["stats"]["iterations"]), 1)
        self.assertEqual(self.call("status")["last_stop"], "report_failed")

    def test_exhausted_and_invalid_limits(self):
        self.supply("one")
        self.call("on")
        path = self.store.base / "dreamon-limits.json"
        for key in ("seconds", "cpu_seconds", "storage_bytes", "peak_kib", "findings", "depth"):
            path.write_text(json.dumps({key: 0}))
            path.chmod(0o600)
            self.assertEqual(self.call("run")["stop"], "budget_" + key)
            self.assertEqual(self.call("review")["pending"], [])
        for invalid in ({"depth": -1}, {"iterations": 3}, {"seconds": True}, {"findings": 1.5}):
            path.write_text(json.dumps(invalid))
            with self.assertRaises(ValueError):
                self.call("run")
        path.write_text("{}")
        self.assertTrue(self.call("run")["iterations"])

    def test_interruption_resumes_one(self):
        self.supply("one", "two")
        with mock.patch("kb.dreamon_analysis.propose", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run")
        with closing(runner.database(self.store, False)) as db:
            prior = runner.history(db)[-1]
        self.assertEqual(prior["stop"], "interrupted")
        result = self.cli("run")
        self.assertEqual(result["iterations"][0]["id"], prior["id"])
        self.assertEqual([r["stages"].count("analyse") for r in result["iterations"]], [1, 1])
        self.assertEqual(self.cli("run")["iterations"], [])

    def test_manual_loop_counts_resumed_iteration_in_limit(self):
        self.supply("first", "second", "third")
        with mock.patch("kb.dreamon_analysis.propose", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run")
        prior = self.call("report")["stats"]["iteration"]["id"]
        result = self.call("run", "--iterations", "2", manual=True)
        self.assertEqual(len(result["iterations"]), 2)
        self.assertEqual(result["iterations"][0]["id"], prior)
        self.assertEqual(len(self.call("run")["iterations"]), 1)

    def test_concurrent_launch_does_not_duplicate(self):
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {})["automatic_full"] = True
        self.supply("one")
        self.call("on")
        with dreamon.only_run(self.store, "project"):
            with self.assertRaises(ValueError):
                self.call("run", automatic=True)
        self.assertEqual(len(self.call("run", automatic=True)["iterations"]), 1)
        self.assertFalse(self.call("run", automatic=True)["iterations"])


    def test_evidence_from_existing_workflow_checks(self):
        for kind, fields in [
                ("operation", dict(status="VERIFIED", expected=2, actual=3)),
                ("goal", dict(status="complete", remaining_count=1)),
                ("question", dict(answer_available=True))]:
            self.assertTrue(runner.incidents.emit(self.store, kind, **fields))
        self.assertTrue(runner.incidents.emit(self.store, "operation", status="VERIFIED", origin="dreamon"))
        result = self.call("consolidate")
        self.assertEqual(result["remaining"], 3)
        findings = self.call("review")["pending"]
        self.assertEqual({r["finding"] for r in findings},
                         {"unsupported completion", "premature completion", "unnecessary question"})
        self.assertFalse(self.call("consolidate")["iterations"])

    def test_later_results_reopen_only_the_affected_scope(self):
        self.supply("stable")
        self.supply("changed", scope={"discipline": "mechanical", "protocol_revision": 1})
        self.call("run", "--until-idle", manual=True)
        for new_revision in (2, 3, 4):
            self.path.write_text("")
            self.supply("stable")
            self.supply("changed", scope={"discipline": "mechanical", "protocol_revision": new_revision})
            self.assertEqual(len(self.call("run", "--until-idle", manual=True)["iterations"]), 1)
            self.assertFalse(self.call("run")["iterations"])
        self.assertEqual(self.call("stats")["stats"]["summary"]["iterations"], 5)

    def test_alias_stage_and_scope_failures(self):
        self.supply("a")
        for stage in ("consolidate", "analyse", "propose"):
            prior = self.call(stage)
        proposal_run, = prior["iterations"]
        for verb in ("implement", "fix", "implement"):
            result = self.call(verb)
            self.assertEqual(result["stop"], "assistance_pending")
            self.assertEqual(result["iterations"], [])
            self.assertEqual(result["stages"], [])
            self.assertEqual(result["continuation"]["iteration"], proposal_run["id"])
        for args in (["on", "loop"], ["off", "any"], ["run", "--until-idle", "engine", "memory"],
                     ["status", "none"], ["capture", "twice"], ["loop"], ["report", "../"]):
            with self.assertRaises(ValueError):
                self.call(*args)

    def test_trigger_does_not_spend_disabled_stages(self):
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {})["automatic_full"] = True
        self.call("on")
        self.call("off", "analyse")
        self.supply("a")
        self.assertEqual(self.call("run", automatic=True)["iterations"][0]["stages"], ["consolidate"])
        self.call("on", "analyse")
        self.call("on", "propose")
        self.supply("b")
        self.assertEqual(self.call("run", automatic=True)["iterations"][0]["stages"],
                         ["consolidate", "analyse", "propose"])
        self.call("on", "implement")
        self.supply("c")
        self.assertEqual(self.call("run", automatic=True)["stop"], "helper_waiting")
        self.call("off")
        self.assertEqual(self.call("run", automatic=True)["stop"], "off")

    def test_launch_rechecks_scope_and_budget_in_loop(self):
        self.supply("a", "b", "c")
        self.call("on")
        path = self.store.base / "dreamon-limits.json"
        path.write_text('{"findings": 2}')
        path.chmod(0o600)
        result = self.call("run", "--until-idle", manual=True)
        self.assertEqual(len(result["iterations"]), 2)
        self.assertEqual(result["stop"], "budget_findings")
        self.assertEqual(len(self.call("run")["iterations"]), 1)
        self.assertEqual(self.call("run")["iterations"], [])

    def test_record_conflicts_keep_independent_work(self):
        for name in ("software", "mechanical", "electrical"):
            self.supply(name, priority=1)
            self.supply(name, priority=2)
        self.supply("independent")
        response = self.call("run")
        self.assertEqual(len(response["missing"]), 4)
        self.assertEqual([r["item"] for r in self.call("review")["pending"]], ["independent"])

    def test_proposal_companion_rejects_stale_unknown_or_invalid_sources(self):
        self.supply("owned")
        self.call("consolidate")
        row, = self.call("review")["pending"]
        path = self.path.parent / "investigations" / (row["id"] + ".json")
        path.parent.mkdir()
        for bad in (None, {"finding_revision": "stale"}, {"finding_revision": row["finding_revision"], "grant": True}):
            path.write_text(json.dumps(bad))
            self.assertFalse(self.call("analyse")["iterations"])
        path.write_text(json.dumps({"finding_revision": row["finding_revision"], "scope": {"units": "V"}}))
        self.assertTrue(self.call("run")["iterations"])

    def test_manual_single_verb_stays_off(self):
        self.call("off")
        self.supply("joint")
        for action in runner.STAGES:
            self.call(action)
            self.assertFalse(self.call("status")["saved"]["enabled"])
        self.assertEqual(self.call("review")["pending"][0]["position"], 3)


    def test_explicit_capture_choice_survives_scope_change(self):
        capture.turn_off(self.store)
        self.call("on", "engine")
        self.assertTrue(self.call("status")["effective"]["engine"]["capture"])
        self.assertFalse(self.call("status")["effective"]["project"]["enabled"])
        capture.run(self.store, "on")
        self.call("off")
        self.assertEqual(capture.status(self.store)["capture"], "on")
        self.call("on", "knowledge")
        self.assertFalse(self.call("status")["effective"]["engine"]["enabled"])
        capture.run(self.store, "off")
        self.assertFalse(self.call("status")["saved"]["enabled"])

    def test_boundaries_between_capture_and_compaction(self):
        for operation, status in (("analysis", "FAILED"), ("measure", "BLOCKED"), ("source", "FAILED")):
            runner.incidents.emit(self.store, "operation", operation=operation, status=status)
            with mock.patch.object(capture.logbook(), "compact", side_effect=AssertionError), mock.patch.object(
                    capture.logbook(), "dispatch", side_effect=AssertionError):
                result = self.call("capture")
                self.assertEqual(result["iterations"][0]["stages"], ["capture"])
                observation = self.call("report")["stats"]["iteration"]["stages"][0]
                self.assertEqual((observation["inputs"], observation["outputs"]), (1, 1))
                self.assertGreater(observation["bytes_read"], 0)
                self.assertTrue(observation["evidence"])
                self.assertFalse(self.call("capture")["iterations"])
        self.assertEqual(self.call("consolidate")["remaining"], 3)
        self.assertEqual(self.call("review")["pending"][0]["position"], 1)

    def test_owned_duties_and_independent_wait(self):
        from harness import operations
        requirements = {key: dict(requires=key, revision=2, unit="s", expected=10)
                        for key in ("delay", "deadline", "witness", "unseen", "stale")}
        operations.record_work(self.store, dict(id="timer", duties=requirements, observations={
            "delay": dict(status="observed", revision=2, actual=9, unit="s", evidence="trace"),
            "deadline": dict(status="observed", revision=2, actual=10, unit="ms", evidence="trace"),
            "witness": dict(status="wait", revision=2, evidence="independent"),
            "stale": dict(status="observed", revision=1, evidence="receipt")}))
        self.call("consolidate")
        rows = self.call("review")["pending"]
        self.assertEqual({r["finding"] for r in rows}, {"result differs", "revision differs",
                                                         "unit differs", "missing observation"})
        self.assertTrue(all(r["journal"] == [dict(request="reported:timer", revision=1)] for r in rows))

    def test_automatic_frequency_and_disabled_area(self):
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {})["automatic_full"] = True
        self.call("on", "project")
        self.supply("first")
        self.call("run", automatic=True)
        self.supply("next")
        limits = self.store.base / "dreamon-limits.json"
        limits.write_text('{"interval_seconds": 600}')
        limits.chmod(0o600)
        self.assertEqual(self.call("run", automatic=True)["stop"], "budget_interval_seconds")
        self.assertEqual(self.call("run", "engine", automatic=True)["stop"], "off")
        self.assertEqual(len(self.call("run")["iterations"]), 1)

    def test_queue_and_checkpoints_share_a_transaction(self):
        self.supply("one")
        with mock.patch.object(runner, "checkpoint", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.call("run")
        self.assertEqual(self.call("review")["pending"], [])
        self.assertEqual(len(self.call("run")["iterations"]), 1)

    def test_ordinary_stages_replay_once_and_report_adds_no_stage_attempt(self):
        from harness import wave_events
        self.supply("observed")
        self.call("run")

        def stage_events():
            rows, errors = wave_events.replay(self.root)
            self.assertFalse(errors)
            return [row["event"] for row in rows if row["event"]["kind"] == "dreamon-stage"]

        stages = stage_events()
        self.assertTrue(stages)
        self.assertTrue(all(row["metrics"]["elapsed_seconds"]["unit"] == "s" for row in stages))
        with closing(runner.database(self.store, False)) as db:
            run = runner.history(db)[-1]
        runner._capture_wave(self.store, run, set())
        self.call("report")
        self.assertEqual(stages, stage_events())

    def test_completed_wave_recovery_obeys_owner_scope_and_keeps_run_read_only(self):
        from harness import wave_events
        self.supply("observed")
        with mock.patch.object(wave_events, "_write", side_effect=OSError("fixture disk unavailable")):
            result = self.call("run")
        ident = result["iterations"][0]["id"]
        with closing(runner.database(self.store, False)) as db:
            prior = next(runner._runs(db, ident=ident))
        self.assertTrue(prior["stages"])
        alien = Store(self.root, session="other")
        with self.assertRaisesRegex(ValueError, "owner and session"):
            runner.recover_wave(alien, ident)
        capture.turn_off(self.store)
        with self.assertRaisesRegex(ValueError, "capture is disabled"):
            runner.recover_wave(self.store, ident)
        capture.turn_on(self.store)
        with mock.patch.object(wave_events, "_write", side_effect=OSError("fixture disk unavailable")):
            self.assertEqual(runner.recover_wave(self.store, ident)["status"], "PARTIAL")
        self.assertEqual(runner.recover_wave(self.store, ident)["status"], "RECORDED")
        rows, _ = wave_events.replay(self.root)
        self.assertEqual(len([row for row in rows if row["event"]["kind"] == "dreamon-stage"]), len(prior["stages"]))
        import subprocess
        import sys
        from pathlib import Path
        program = Path(runner.__file__).resolve().parents[1] / "kb/loop_statistics.py"
        recovered = subprocess.run([sys.executable, "-B", str(program), "--root", str(self.root),
                                    "recover-wave", "--iteration", ident], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(recovered.stdout)["status"], "RECORDED")
        self.assertEqual(wave_events.replay(self.root)[0], rows)
        with closing(runner.database(self.store, False)) as db:
            self.assertEqual(next(runner._runs(db, ident=ident)), prior)

    def test_conflicting_historical_identity_cannot_enable_or_suppress_stage_recovery(self):
        from harness import wave_events
        ident = "b" * 32
        owner = runner.digest([self.store.key, self.store.actor, self.store.session])
        stage = dict(id="old-stage", stage="analyse", status="COMPLETE", started_at=100, finished_at=200)
        run = dict(id=ident, area="project", receiver=owner, stages=[stage])
        with closing(runner.database(self.store, True)) as db:
            runner.checkpoint(db, run)
        base = dict(request_id=ident, attempt_id=stage["id"], producer="dreamon-analyse",
                    started_at=100, ended_at=200, scope="historic fixture")
        for field, value in (("thread", "other"), ("consumer", "wrong-owner"),
                             ("producer", "dreamon-implement"), ("started_at", 99), ("ended_at", 201)):
            receipt = wave_events.capture(self.root, "pilot-observation", event_id="wrong-" + field,
                                          **dict(base, **{field: value}))
            self.assertEqual(receipt["status"], "RECORDED")
        with self.assertRaisesRegex(ValueError, "No enabled"):
            runner.recover_wave(self.store, ident)
        with closing(runner.database(self.store, True)) as db:
            runner.checkpoint(db, dict(run, wave_capture_enabled=True))
        restored, = runner.recover_wave(self.store, ident)["receipts"]
        self.assertEqual(restored["event_id"], "dreamon-stage-old-stage")

    def test_recovery_reuses_a_historical_stage_receipt_and_respects_original_capture(self):
        from harness import wave_events
        ident = "a" * 32
        owner = runner.digest([self.store.key, self.store.actor, self.store.session])
        stage = dict(id="existing-stage", stage="analyse", status="COMPLETE", started_at=100, finished_at=200)
        later = dict(stage, id="missing-stage")
        run = dict(id=ident, area="project", receiver=owner, stages=[stage, later])
        with closing(runner.database(self.store, True)) as db:
            runner.checkpoint(db, run)
        with self.assertRaisesRegex(ValueError, "No enabled"):
            runner.recover_wave(self.store, ident)
        wave_events.capture(self.root, "cli", event_id="unrelated-boundary", request_id=ident,
                            producer="unrelated", outcome="RETURNED")
        with self.assertRaisesRegex(ValueError, "No enabled"):
            runner.recover_wave(self.store, ident)
        observed = wave_events.capture(self.root, "retained-observation", event_id="historic-event",
                                       request_id=ident, attempt_id=stage["id"], producer="analyse",
                                       started_at=100, ended_at=200, scope="historic fixture")
        self.assertEqual(observed["status"], "RECORDED")
        with closing(runner.database(self.store, True)) as db:
            runner.checkpoint(db, dict(run, wave_capture_enabled=False))
        with self.assertRaisesRegex(ValueError, "No enabled"):
            runner.recover_wave(self.store, ident)
        self.assertEqual(len(wave_events.replay(self.root)[0]), 2)
        with closing(runner.database(self.store, True)) as db:
            runner.checkpoint(db, run)
        self.assertEqual(runner.recover_wave(self.store, ident)["status"], "RECORDED")
        self.assertEqual(sorted(row["event"]["attempt_id"] for row in wave_events.replay(self.root)[0]
                                if row["event"]["attempt_id"] is not None),
                         ["existing-stage", "missing-stage"])

    def test_wave_stage_capture_falls_back_without_holding_engineering(self):
        from harness import wave_events
        primary = self.root / wave_events.PRIMARY
        primary.write_text("unavailable primary")
        self.supply("independent")
        result = self.call("run")
        self.assertTrue(result["iterations"])
        rows, _ = wave_events.replay(self.root)
        stages = [row for row in rows if row["event"]["kind"] == "dreamon-stage"]
        self.assertTrue(stages)
        self.assertTrue(all(row["path"].startswith(str(wave_events.FALLBACK)) for row in stages))
        self.assertTrue(all(row["event"]["capture_errors"] for row in stages))
        self.assertEqual(primary.read_text(), "unavailable primary")

    def test_helper_and_effect_observations_have_separate_identities(self):
        from harness import wave_events
        assignment = dict(assignment="worker-attempt", receipt="helper-receipt", dispatch_state="executed")
        record = dict(id="finding", receipt=dict(status="applied", commit="fixture-commit", cause="private prose"),
                      assistance_receipts=[dict(assignment="worker-attempt", receipt="helper-receipt",
                                                receiver_event="read_by_investigation", independent_outcome="UNKNOWN")])
        run = dict(id="fixture-run", area="project", continued_assignments=[assignment],
                   stages=[dict(id="effect-attempt", stage="implement", status="COMPLETE", records=[record])])
        runner._capture_wave(self.store, run, set())
        runner._capture_wave(self.store, run, set())
        rows, errors = wave_events.replay(self.root)
        self.assertFalse(errors)
        observations = {row["event"]["kind"]: row["event"] for row in rows}
        self.assertEqual(len(rows), len(observations))
        self.assertEqual(observations["dreamon-helper"]["outcome"], "executed and returned")
        self.assertEqual(observations["dreamon-helper-use"]["actual_use"], "read_by_investigation")
        self.assertEqual(observations["dreamon-helper-use"]["independent_check"], "UNKNOWN")
        self.assertEqual(observations["dreamon-effect"]["effect"], dict(status="applied", commit="fixture-commit"))
        self.assertNotIn("private prose", json.dumps(rows))

    def test_analysis_digest_covers_primary_and_ordinary_records(self):
        self.supply("one")
        with mock.patch("harness.dreamon_usage.observations", return_value=[dict(id="ordinary:one")]):
            self.call("run")
        with closing(runner.database(self.store, False)) as db:
            analysis, = [stage for stage in runner.history(db)[-1]["stages"] if stage["stage"] == "analyse"]
        self.assertEqual(analysis["record_schema"], 2)
        self.assertEqual((analysis["primary_outputs"], analysis["ordinary_outputs"], analysis["outputs"]), (1, 1, 2))
        self.assertEqual(analysis["output_revision"], runner.digest(analysis["records"]))
        self.assertEqual(analysis["primary_output_revision"], runner.digest(analysis["records"][:1]))
        self.assertEqual(analysis["bytes_written"], len(runner.encode(analysis["records"])))

    def test_capture_gaps_never_claim_zero_observations(self):
        for fault in (ValueError("damaged"), OSError("no space"), FileNotFoundError("missing log")):
            with mock.patch.object(capture, "collect", side_effect=fault):
                result = self.call("capture")
            self.assertEqual(result["status"], "PARTIAL")
            self.assertIsNone(result["stages"][0]["inputs"])
            self.assertIsNone(result["stages"][0]["bytes_written"])
            self.assertFalse(self.call("review")["pending"])

    def test_capture_input_is_independent_of_entries_and_retries(self):
        for name in ("work", "task", "measure"):
            runner.incidents.emit(self.store, "operation", event_id=name, operation=name, status="VERIFIED")
        result = self.call("capture")
        self.assertEqual(result["stages"][0]["inputs"], 3)
        self.assertEqual(result["stages"][0]["outputs"], 0)
        self.assertEqual(self.call("capture")["stages"][0]["inputs"], 0)

    def test_early_placeholder_measurements_remain_unavailable(self):
        from kb.dreamon_report import render
        early = dict(stage="capture", capture={"collected": 1}, inputs=0, outputs=1, bytes_read=2)
        summary = render(self.root, [dict(id="prior", stages=[early])])["stats"]["iteration"]["stages"][0]
        self.assertNotIn("inputs", summary)
        self.assertNotIn("bytes_read", summary)
        self.assertEqual(summary["outputs"], 1)
        self.assertEqual(early["inputs"], 0)


    def test_selected_receipts_avoid_unrelated_decoding(self):
        self.supply("first", "second", "third")
        ids = [row["id"] for row in self.call("run")["iterations"]]
        with closing(runner.database(self.store, False)) as db:
            bodies = {v for table in ("work", "runs") for v, in db.execute("SELECT body FROM " + table)}
        decode = json.loads
        for args, count in [(("status",), 1), (("stats",), 3), (("review",), 6),
                            *[(("report", ident), 1) for ident in ids]]:
            with self.subTest(args=args), mock.patch.object(json, "loads", wraps=decode) as read:
                result = self.call(*args)
                self.assertEqual(sum(call.args[0] in bodies for call in read.call_args_list), count)
                if args[0] == "report":
                    self.assertEqual(result["stats"]["iteration"]["id"], args[1])
                if args[0] == "status":
                    self.assertEqual([x["next"] for x in result["stages"]], ["review"] * 3)
        for selector in ("missing", "x' OR 1=1", ids[0]):
            with self.assertRaisesRegex(ValueError, "unknown DreamOn iteration"):
                self.call("report", selector, "engine")
        self.assertEqual(self.call("report", "analyse")["markdown"],
                         self.call("report", "analyse")["cumulative_markdown"])

    def test_open_proposals_never_start_an_effect(self):
        self.supply("fit", "timing", "current")
        with mock.patch("harness.dreamon_effect.implement", side_effect=AssertionError):
            result = self.call("run")
            self.assertEqual(len(result["iterations"]), 3)
            for run in result["iterations"]:
                self.assertTrue(run["readiness_stop"])
                self.assertNotIn("implement", run["stages"])
            self.assertEqual(self.call("run")["status"], "IDLE")
            self.assertEqual(self.call("review")["decisions"], [])

    def test_workflow_investigation_paths_and_revisions(self):
        for kind, fields in [("operation", dict(status="VERIFIED", expected=1, actual=3)),
                             ("goal", dict(status="complete", remaining_count=1)),
                             ("question", dict(answer_available=True))]:
            runner.incidents.emit(self.store, kind, **fields)
        self.call("consolidate")
        records = self.call("review")["pending"]
        self.assertEqual(len(records), 3)
        folder = self.path.parent / "investigations"
        folder.mkdir()
        for row in records:
            name = row["investigation_id"]
            self.assertRegex(name, "^[a-f0-9]{64}$")
            path = folder / (name + ".json")
            for bad in ({"finding_revision": "old"}, {"finding_revision": row["finding_revision"], "grant": {}},
                        {"finding_revision": row["finding_revision"], "observation_reviews": []}):
                path.write_text(json.dumps(bad))
                result = self.call("consolidate")
                self.assertTrue(result["missing"])
                self.assertEqual(len(self.call("review")["pending"]), 3)
            path.write_text(json.dumps(dict(finding_revision=row["finding_revision"], scope=dict(units="mm"))))
            result = self.call("consolidate")
            self.assertEqual(result["missing"], [])
            self.assertEqual(self.call("report")["stats"]["iteration"]["stages"][0]["outputs"], 1)
            self.assertFalse(self.call("consolidate")["iterations"])
        self.assertEqual([r["scope"]["units"] for r in self.call("review")["pending"]], ["mm"] * 3)

    def test_no_imported_journal_observations(self):
        for name in ("fit", "time", "current"):
            self.supply(name, observations=[dict(statement="untrusted")], observation_dispositions=["forged"],
                        investigation_id="../external")
        self.call("consolidate")
        rows = self.call("review")["pending"]
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertFalse({"observations", "observation_dispositions", "investigation_id"} & row.keys())

    def test_journal_review_pins_scope_and_retains_unresolved_observations(self):
        from harness import operations
        operations.record_work(self.store, dict(id="circuit", failures=[
            dict(failure="private fault", cause="private cause", correction="private remedy", code="trace"),
            dict(failure="unresolved fault", cause="private cause", code="other")]))
        self.call("capture")
        result = self.call("run")
        self.assertTrue(result["iterations"][0]["readiness_stop"])
        row, = self.call("review")["pending"]
        self.assertEqual(row["journal"][0]["capture_count"], 2)
        self.assertEqual(len(row["observations"]), 2)
        path = self.path.parent / "investigations" / (row["investigation_id"] + ".json")
        path.parent.mkdir()
        scope = dict(component="lead", requirement="limit", revision="R1", conditions="operating", units="mV")
        proof = dict(scope=scope, evidence="measurements#1", result="PASS")
        review = dict(observation_id=row["observations"][0]["id"], scope=scope, remedy_scope=scope,
                      verification_receipts=[proof], evidence="drawing#1")
        companion = dict(finding_revision=row["finding_revision"], observation_reviews=[review])
        for bad in (dict(companion, finding_revision="old"), dict(companion, grant="yes"),
                    dict(companion, observation_reviews=[dict(review, observation_id="wrong")])):
            path.write_text(json.dumps(bad))
            self.assertTrue(self.call("consolidate")["missing"])
            blocked, = self.call("review")["pending"]
            if bad.get("observation_reviews") == companion["observation_reviews"]:
                self.assertFalse(blocked["eligible"])
            else:
                self.assertTrue(blocked.get("eligible", True))
                self.assertEqual(blocked["observation_review_gaps"][0]["observation_id"], "wrong")
            self.assertEqual(blocked["observations"], row["observations"])
        for units, outcome in (("mV", "CLAIMED_REMEDY"), ("V", "CLAIMED_REMEDY"),
                               ("mV", "CLAIMED_REMEDY")):
            proof["scope"] = dict(scope, units=units)
            path.write_text(json.dumps(companion))
            reply = self.call("run")
            self.assertNotIn("implement", reply["iterations"][0]["stages"])
            pending, = self.call("review")["pending"]
            self.assertEqual([o["disposition"] for o in pending["observation_dispositions"]],
                             [outcome, "NO_REMEDY"])
            self.assertEqual(pending["proposal"]["authority"], "NONE")
            self.assertFalse(self.call("run")["iterations"])
            public = json.dumps(self.call("report"))
            for private in ("private fault", "private cause", "private remedy", "drawing#1"):
                self.assertNotIn(private, public)


class ArchiveTest(Project):
    """The end of a manual DreamOn run archives the project log."""
    call = StageTest.call

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(self.root)
        capture.turn_on(self.store)
        self.book, self.log = capture.logbook(), self.root / capture.LOG
        self.refs = []

    def segment(self, count=3, close=True):
        with self.book.directory(self.log) as fd:
            log = self.book.load(fd)
            for _ in range(count):
                entry = dict(kind="finding", author="tester", component="pump/limit.py", outcome="not fixed",
                             text=f"Measured value {len(self.refs)} of the pump. " + "Detail. " * 40)
                self.refs.append(log.append(entry, self.book.tokenizer(log.state["reader"]))["ref"])
            if close:
                log.new_segment()

    def bytes_of(self, ref):
        number, line = map(int, ref.split(":"))
        with self.book.directory(self.log) as fd:
            return self.book.load(fd).segment(number).splitlines(keepends=True)[line - 1]

    def names(self):
        return {path.name for path in self.log.iterdir()}

    def filled(self):
        """Four closed segments that compact has passed in five results, one closed segment after them and an active one."""
        for _ in range(4):
            self.segment()
            self.book.compact(self.log)
        self.segment()
        self.segment(1, close=False)
        return {ref: self.bytes_of(ref) for ref in self.refs}

    def test_consolidation_records_adoption_and_archive_keeps_both_lineages(self):
        self.segment(1)
        self.segment(1, close=False)
        with self.book.directory(self.log) as fd:
            self.book.load(fd).compress(1)
        old = self.bytes_of("1:1")
        conflicting = old.replace(b"Measured value 0", b"Measured value 2")
        (self.log / self.book.seg(1)).write_bytes(conflicting)

        errors, tools = [], {}
        area = runner.owner_area_of(self.store)
        runner.evidence(self.store, [area], {}, True, errors, tools=tools)
        self.assertEqual(errors, [])
        adoption = tools["DreamOn compact"]["log_recovery"]["adoption"]
        self.assertEqual(adoption["blocked"], [])
        receipt, = adoption["adopted"]
        self.assertEqual(receipt["target"], self.book.seg(3))
        found = runner.archive(self.store)
        self.assertEqual((found["errors"], found["compressed"], found["removed"]), ([], 2, 2))
        self.assertEqual(self.bytes_of("1:1"), old)
        self.assertEqual(self.bytes_of("3:1"), conflicting)

    def test_the_archive_keeps_each_reference_and_the_segment_that_compact_has_not_passed(self):
        before, files = self.filled(), self.names()
        size = sum(path.stat().st_size for path in self.log.iterdir())
        groups = json.loads(self.run_program(LOGBOOK, "_local/project-log", "groups", "--limit", "all").stdout)["groups"]
        found = runner.archive(self.store)
        self.assertEqual((found["errors"], found["compressed"]), ([], 4))
        self.assertEqual({ref: self.bytes_of(ref) for ref in self.refs}, before)
        after = self.names()
        self.assertEqual({name for name in after if name.startswith("segment-") and name.endswith(".jsonl")},
                         {self.book.seg(5), self.book.seg(6)})
        joined = {name for name in files if name.startswith("compaction-L")} - after
        self.assertEqual((len(joined), found["removed"]), (4, 8))
        self.assertLess(sum(path.stat().st_size for path in self.log.iterdir()), size)
        self.assertEqual(json.loads(self.run_program(LOGBOOK, "_local/project-log", "groups", "--limit", "all").stdout)["groups"], groups)
        again = runner.archive(self.store)
        self.assertEqual((again["errors"], again["compressed"], again["removed"]), ([], 0, 0))

    def test_a_manual_run_archives_the_log_and_records_the_result(self):
        before = self.filled()
        found = self.call("run")["archive"]
        self.assertEqual((found["errors"], found["compressed"]), ([], 5))       # The run compacts segment 5 first.
        self.assertEqual({ref: self.bytes_of(ref) for ref in self.refs}, before)
        with closing(runner.database(self.store, False)) as db:
            self.assertEqual(runner.last_pass(db, "run")["archive"], found)

    def test_the_archive_packs_the_wave_events_also_without_a_project_log(self):
        from harness import wave_events
        place = wave_events.capture(self.root, "provider", event_id="old", producer="pump")["path"]
        os.utime(self.root / place, (0, 0))
        before = wave_events.replay(self.root)
        with mock.patch.object(dreamon, "open_log", side_effect=ValueError("no log")):
            found = runner.archive(self.store)
        self.assertEqual((found["wave_events"]["files"], len(found["errors"])), (1, 2))
        self.assertFalse((self.root / place).exists())
        self.assertEqual(wave_events.replay(self.root), before)

    def test_no_other_command_archives(self):
        self.filled()
        files = self.names()
        with mock.patch.object(runner, "archive", side_effect=AssertionError("only a manual run archives")):
            for words in (["capture"], ["consolidate"], ["analyse"], ["status"], ["review"]):
                self.call(*words)
        self.assertLessEqual(files, self.names())

    def test_a_changed_archive_keeps_its_original_and_an_error_stops_no_run(self):
        before = self.filled()
        with self.book.directory(self.log) as fd:
            self.book.compress_closed(self.book.load(fd))
        packed = self.log / (self.book.seg(2) + ".gz")
        packed.write_bytes(gzip.compress(b"other"))
        found = self.call("run")["archive"]
        self.assertTrue((self.log / self.book.seg(2)).is_file())
        self.assertFalse((self.log / self.book.seg(1)).exists())
        self.assertEqual(found["kept"].get("archive changed"), 1)
        with self.book.directory(self.log) as fd:
            self.assertEqual(self.book.load(fd).committed(2)[0], before["2:1"])
        (self.log / "foreign.txt").write_text("x")
        reply = self.call("run")
        self.assertIn(reply["status"], ("COMPLETE", "IDLE", "PARTIAL"))
        self.assertTrue(any("foreign.txt" in text for text in reply["archive"]["errors"]), reply["archive"])

    def test_the_cleanup_works_with_a_low_limit_of_open_files(self):
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        self.addCleanup(resource.setrlimit, resource.RLIMIT_NOFILE, (soft, hard))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard))
        with runner.open_file_limit(300):
            self.assertEqual(resource.getrlimit(resource.RLIMIT_NOFILE)[0], 300)
        self.assertEqual(resource.getrlimit(resource.RLIMIT_NOFILE)[0], 64)


try:
    from .test_dreamon_loop import LoopTest as _WaitLoop
except ImportError:
    from test_dreamon_loop import LoopTest as _WaitLoop


class RepairTargetWaitTest(_WaitLoop):
    def run_with_recorded_fixes(self, count, *args):
        original = runner.new_pass

        def recorded(*values):
            summary = original(*values)
            summary["fixes"] = [dict(finding=f"fixture-{i}", commit="a" * 40) for i in range(count)]
            return summary

        with mock.patch.object(runner, "new_pass", side_effect=recorded), \
                mock.patch.dict(os.environ, {runner.RUN_ID: "a" * 32}):
            return self.call("run", "--fixes", "1", *args)

    def test_target_ends_after_independent_work_and_keeps_requests_for_retry(self):
        self.supply("first", "independent")
        with mock.patch.object(runner.time, "sleep", side_effect=AssertionError("unexpected helper wait")), \
                mock.patch.object(runner, "archive_after_run", return_value={"fixture": True}) as archive:
            reply = self.run_with_recorded_fixes(1)
        self.assertEqual((reply["ended_by"], reply["status"], reply["examined"]), ("fix_limit", "PARTIAL", 2))
        archive.assert_called_once()
        packets = [packet for run in reply["iterations"] for packet in run["pending_assignments"]]
        self.assertEqual(len(packets), 2)
        self.assertEqual(set(self.call("status")["helper_assignments"]), {p["assignment"] for p in packets})
        self.answer(packets[0])
        retry = self.call("run", "--fixes", "0")
        self.assertGreaterEqual(retry["examined"], 1)
        self.assertIn(packets[1]["assignment"], self.call("status")["helper_assignments"])

    def test_target_reads_an_available_answer_before_ending(self):
        self.supply("answered", "unanswered")
        first = self.call("run")
        packets = [packet for run in first["iterations"] for packet in run["pending_assignments"]]
        self.answer(packets[0])
        with mock.patch.object(runner.time, "sleep", side_effect=AssertionError("unexpected helper wait")):
            reply = self.run_with_recorded_fixes(1)
        self.assertGreaterEqual(reply["examined"], 1)
        self.assertNotIn(packets[0]["assignment"], self.call("status")["helper_assignments"])
        self.assertIn(packets[1]["assignment"], self.call("status")["helper_assignments"])

    def test_below_target_keeps_the_helper_wait(self):
        self.supply("first")
        self.limit(helper_seconds=0.01)
        reply = self.run_with_recorded_fixes(0)
        self.assertEqual((reply["ended_by"], reply["status"]), ("helpers_silent", "PARTIAL"))
        self.assertEqual(len(self.call("status")["helper_assignments"]), 1)

    def test_selected_target_does_not_wait_and_keeps_selection(self):
        self.supply("first", "independent")
        self.call("consolidate")
        row = self.rows()["first"]
        with mock.patch.object(runner.time, "sleep", side_effect=AssertionError("unexpected helper wait")), \
                mock.patch.object(runner, "execute", wraps=runner.execute) as execute:
            reply = self.run_with_recorded_fixes(1, "--finding", row["id"])
        execute.assert_called_once()
        self.assertEqual(reply["selection"]["finding"], row["id"])
        self.assertEqual(reply["status"], "PARTIAL")
        self.assertTrue(self.call("status")["helper_assignments"])

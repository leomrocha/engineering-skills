"""One controlled manual Wave 11 reservation and its independent delivery receipt."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
from unittest.mock import patch

from harness import capture, cli, dreamon_milestone as milestone, dreamon_run as runner, wave_closure
from harness.state import digest, encode, private, save
from test_dreamon import Project


class ControlledClosure(Project):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.repository()
        self.store = runner.Store(self.root, session="wave11-fixture-receiver")
        capture.turn_on(self.store)
        with self.store.transaction() as state:
            state.setdefault(runner.KEY, {}).update(enabled=True, automatic_full=False)
        self.runtime = digest("bound-runtime")
        runtime = patch.object(wave_closure, "runtime_pin", return_value=self.runtime)
        runtime.start()
        self.addCleanup(runtime.stop)
        folder = private(self.store.base / wave_closure.STATE)
        self.auth = folder / "authorization.json"
        value = dict(version=1, sequence=wave_closure.SEQUENCE, wave=11, project=self.store.key, actor=self.store.actor,
                     receiver=self.store.session, revision=self.git("rev-parse","HEAD"), runtime_sha256=self.runtime,
                     approval="fixture-owner-approved")
        save(self.auth, encode(value))
        self.bound = wave_closure.authorization(self.store)
        self.request = milestone.Milestone(wave_closure.SEQUENCE, 11, value["revision"], closure=self.bound)

    def cli(self, phase, *args):
        seen = io.StringIO()
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            with redirect_stdout(seen):
                code = cli.main(["--session", self.store.session, "/eng_sk_dreamon", "run", "--wave-11", phase, *args])
        finally:
            os.chdir(cwd)
        return code, json.loads(seen.getvalue())

    def row(self):
        with closing(runner.database(self.store, False)) as db:
            return milestone.read(db, self.request.key(self.store))

    def test_ordinary_cli_reserves_dispatches_acknowledges_and_completes(self):
        self.write("_local/improvement-loop/project/findings.jsonl", json.dumps(dict(item="observed-gap", check="fit"))+"\n")
        code, reserved = self.cli("reserve")
        self.assertEqual((code, reserved["phase"]), (0, "reserved"))
        code, dispatched = self.cli("dispatch")
        delivery = dispatched["delivery"]
        self.assertEqual((code, dispatched["phase"], delivery["state"]), (0, "dispatched", "dispatched"))
        self.assertEqual(digest(wave_closure.inbox(self.store, delivery["id"]).read_bytes()), delivery["sha256"])
        self.assertEqual(len(dispatched["result"]["iterations"]), 1)
        code, _ = self.cli("complete", "--report", "tmp/x", "--evidence", "tmp/y")
        self.assertEqual(code, 1)
        self.assertEqual(self.cli("acknowledge", "--delivery", delivery["id"], "--sha256", digest("different"))[0], 1)
        with patch.object(wave_closure.Receiver, "__call__", side_effect=AssertionError("already dispatched")):
            again = self.cli("recover")[1]
        self.assertEqual(again["delivery"], delivery)
        code, ack = self.cli("acknowledge", "--delivery", delivery["id"], "--sha256", delivery["sha256"])
        self.assertEqual((code, ack["phase"]), (0, "acknowledged"))
        report = self.write("tmp/report.md", f"Reservation {ack['id']}: incorrect content.")
        proof = self.write("tmp/receipt.json", ack)
        self.assertEqual(self.cli("complete", "--report", str(report), "--evidence", str(proof))[0], 1)
        report.write_text(f"Reservation {ack['id']}: verified fixture receipt.\n\n" + ack["result"]["report"])
        code, complete = self.cli("complete", "--report", str(report), "--evidence", str(proof))
        self.assertEqual((code, complete["phase"]), (0, "complete"))
        with patch.object(runner, "execute", side_effect=AssertionError("closure must not rerun")):
            self.assertEqual(self.cli("recover")[1]["runner"], complete["runner"])

    def test_disposable_receiver_reads_the_exact_pending_investigation_in_its_inbox(self):
        from harness import dreamon_assistance

        dreamon_assistance.configure(self.store, None, "assist-investigate", "on")
        self.write("/".join(("_local", "improvement-loop", "project", "findings.jsonl")),
                   json.dumps(dict(item="investigation-gap", check="scope", evidence=["fixture evidence"])) + "\n")
        self.assertEqual(self.cli("reserve")[0], 0)
        code, result = self.cli("dispatch")
        self.assertEqual((code, result["phase"]), (0, "dispatched"))
        delivery = result["delivery"]
        raw = wave_closure.inbox(self.store, delivery["id"]).read_bytes()
        self.assertEqual(digest(raw), delivery["sha256"])
        packet, = json.loads(raw)["pending_assignments"]
        self.assertEqual(delivery["pending_assignments"], [packet])
        self.assertEqual(packet["receiver"], digest([self.store.key, self.store.actor, self.store.session]))
        self.assertEqual((packet["assignment_version"], packet["authority"]), ("1", "NONE"))
        self.assertTrue(packet["question"])
        self.assertTrue(packet["receipt"])
        answer = dict(assignment=packet["assignment"], revision=packet["revision"],
                      references=[row["locator_digest"] for row in packet["evidence_references"]],
                      hypothesis="Scope gap", alternative="Read the original", counterexample="A second receipt",
                      consequence="No remedy proof", assumptions="One exact scope", model="fixture")
        missing = self.eng("--session", self.store.session, "record", record={"dreamon_advice": answer}, code=2)
        self.assertIn("assignment receipt", json.dumps(missing))
        answer.update(assignment_version="1", receipt=packet["receipt"])
        accepted = self.eng("--session", self.store.session, "record", record={"dreamon_advice": answer})
        self.assertEqual(accepted["receipt"], packet["receipt"])
        self.assertEqual(self.cli("acknowledge", "--delivery", delivery["id"], "--sha256", delivery["sha256"])[0], 0)
        with patch.object(wave_closure.Receiver, "__call__", side_effect=AssertionError("already received")):
            self.assertEqual(self.cli("recover")[1]["delivery"]["pending_assignments"], [packet])

    def test_missing_receiver_stays_saved_and_later_recovers_same_id(self):
        self.cli("reserve")
        saved = runner.command(self.store, ["run"], manual=True, milestone_request=self.request)
        self.assertEqual((saved["phase"], saved["delivery"]["state"]), ("saved", "saved"))
        with self.assertRaisesRegex(ValueError, "was not dispatched"):
            wave_closure.acknowledge(self.store, saved["delivery"]["id"], saved["delivery"]["sha256"], self.bound)
        with patch.object(runner, "execute", side_effect=AssertionError("saved result must not rerun")):
            recovered = self.cli("recover")[1]
        self.assertEqual((recovered["delivery"]["id"], recovered["phase"]), (saved["delivery"]["id"], "dispatched"))

    def test_written_inbox_then_lost_dispatch_receipt_keeps_original_runner(self):
        self.cli("reserve")
        real = wave_closure.Receiver(self.store, self.bound)
        class Lost:
            recipient_id = real.recipient_id
            def __call__(self, value):
                real(value)
                raise OSError("receiver acknowledgment lost before selection")
        with self.assertRaisesRegex(OSError, "acknowledgment lost"):
            runner.command(self.store, ["run"], manual=True, milestone_request=self.request, deliver=Lost())
        saved = self.row()
        self.assertEqual(saved["phase"], "saved")
        with patch.object(runner, "execute", side_effect=AssertionError("delivery retry must not run work")):
            found = self.cli("recover")[1]
        self.assertEqual(found["runner"], saved["runner"])
        self.assertEqual(found["delivery"]["id"], saved["delivery"]["id"])
        self.assertEqual(found["phase"], "dispatched")

    def test_revision_and_receiver_or_grant_changes_refuse_dependent_effects(self):
        self.cli("reserve")
        code, _ = self.cli("acknowledge", "--delivery", "wrong", "--sha256", digest("wrong"))
        self.assertEqual(code, 1)
        other = runner.Store(self.root, session="other")
        with self.assertRaisesRegex(ValueError, "verified receiver"):
            wave_closure.authorization(other)
        self.auth.unlink()
        with patch.object(runner, "execute", side_effect=AssertionError("revoked grant cannot run")):
            self.assertEqual(self.cli("dispatch")[1]["status"], "BLOCKED")
        self.assertEqual(self.row()["phase"], "reserved")

    def test_competing_reservations_cannot_create_a_second_wave_row(self):
        other = replace(self.request, sequence="another-sequence", reserve_only=True)
        with self.assertRaisesRegex(ValueError, "canonical closure"):
            runner.command(self.store, ["run"], manual=True, milestone_request=other)
        reserve = replace(self.request, reserve_only=True)
        def attempt(_):
            try:
                return runner.command(self.store, ["run"], manual=True, milestone_request=reserve)["id"]
            except (OSError, ValueError):
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(attempt, range(2)))
        self.assertEqual({value for value in outcomes if value}, {self.request.key(self.store)})
        with closing(runner.database(self.store, False)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM milestones").fetchone()[0], 1)
        unscoped = milestone.Milestone("another", 11, self.request.revision)
        with self.assertRaisesRegex(ValueError, "canonical authorized closure"):
            runner.command(self.store, ["run"], manual=True, milestone_request=unscoped)

    def test_active_automatic_settings_and_unreserved_dispatch_are_blocked(self):
        self.assertEqual(self.cli("dispatch")[1]["status"], "BLOCKED")
        with self.store.transaction() as state:
            state[runner.KEY]["automatic_full"] = True
        self.assertEqual(self.cli("reserve")[1]["status"], "BLOCKED")
        with self.store.transaction() as state:
            state[runner.KEY].update(automatic_full=False, implement=True)
        self.assertEqual(self.cli("reserve")[1]["status"], "BLOCKED")
        with self.store.transaction() as state:
            state[runner.KEY]["implement"] = False
        self.assertEqual(self.cli("reserve")[1]["phase"], "reserved")

    def test_queued_worker_cannot_cross_the_loaded_runtime_boundary(self):
        state = self.store.snapshot()
        current = runner.policy.resolve(self.store, state)
        with patch.object(runner, "_worker_runtime_pin", return_value="previous"):
            ticket = runner.worker_ticket(self.store, state, current)
        with patch.object(runner, "_worker_runtime_pin", return_value="current"):
            self.assertEqual(runner.worker_access(self.store, "after_event", ticket, ["project"], state, current),
                             ("worker_superseded", []))
        with patch.object(runner, "_worker_runtime_pin", return_value=None):
            self.assertEqual(runner.worker_access(self.store, "after_event", ticket, ["project"], state, current),
                             ("worker_runtime_unavailable", []))

    def test_stale_writer_cannot_finish_after_interrupted_dispatch(self):
        self.cli("reserve")
        with patch.object(runner, "read_inputs", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                runner.command(self.store, ["run"], manual=True, milestone_request=self.request)
        old = self.row()
        self.assertEqual(old["phase"], "started")
        new = self.cli("recover")[1]
        self.assertEqual(new["generation"], old["generation"] + 1)
        with closing(runner.database(self.store, True)) as db, db:
            with self.assertRaisesRegex(ValueError, "stale milestone writer"):
                milestone.advance(db, old, phase="complete")

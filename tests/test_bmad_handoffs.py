"""Plan-, worker-, and chat-bound returns using ordinary delegation."""

from base64 import b64encode
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import cli, delegation, planning
from harness.state import Store, digest
from test_engineering_review import review
from test_planning import pump

ROOT = Path(__file__).resolve().parents[1]


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(base / "state"))
        env.start()
        self.addCleanup(env.stop)
        self.project = base / "project"
        self.project.mkdir()
        (self.project / "plan.md").write_text("Check conveyor bearing clearance.", encoding="utf-8")
        self.store = Store(self.project, session="coordinator-session")
        self.plan = dict(path="plan.md", sha256=digest((self.project / "plan.md").read_bytes()), revision="R1")
        self.worker = dict(id="conveyor-check", revision=2, worker="reviewer-a", role="mechanical-reviewer",
                           activity="audit", scope="conveyor-clearance", plan=self.plan,
                           format="chat", budget=dict(seconds=180, calls=0))

    def assignment(self, **fields):
        given = dict(request="Audit the conveyor. Do not edit any file. Do not remember any fact.",
                     task="Audit the conveyor and explain the check.")
        given.update(fields)
        return delegation.delegate(self.store, given)

    def cli(self, request, *, check=False):
        command = [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "--session",
                   self.store.session, "delegate", *(["--check"] if check else [])]
        return subprocess.run(command, cwd=self.project, input=json.dumps(request), text=True, capture_output=True)

    def packet(self, issued, answer="Le jeu est de 2 mm. Vérification du plan.", **delivery):
        raw = answer.encode()
        assignment = issued["assignment"]
        spans = [dict(id=row["id"], state="used", evidence=[
            {"chat": dict(start=0, end=len(raw), sha256=digest(raw))},
        ]) for row in assignment["work"]["obligations"]]
        seen = dict(assignment_id=self.worker["id"], revision=self.worker["revision"], worker=self.worker["worker"],
                    scope=self.worker["scope"], transport_receipt="host-delivery-1",
                    body=b64encode(raw).decode(), sha256=digest(raw))
        seen.update(delivery)
        return dict(receipt=issued["receipt"], result=dict(assignment_digest=assignment["digest"], return_version=1,
                    read=issued["receipt"]["files"], obligations=spans, written=[], retained=[]), delivery=seen)

    def requirements(self, *, duties=None, reviewer=None):
        return dict(case="conveyor", discipline="mechanical", artifact_revision="R1", input_digest=digest("fixture load"),
                    sources={"a": dict(path="plan.md", sha256=self.plan["sha256"])},
                    duties=duties or [], reviewer=reviewer)

    def decision(self, action, event, **fields):
        request = dict(action=action, event_id=event, **fields)
        with patch.object(sys, "stdin", io.StringIO(json.dumps(request))), patch.object(cli, "confirm_owner") as owner:
            reply = cli.invoke(self.store, SimpleNamespace(action="decide"))
        owner.assert_called_once_with(request)
        return reply

    def worker_check(self, ready, *, phase="start", **fields):
        receipt = ready["receipt"]
        checks = dict(receipt=receipt, phase=phase, worker=receipt["assignment"]["handoff"]["worker"],
                      read={name: digest((self.project / name).read_bytes()) for name in receipt["files"]})
        checks.update(fields)
        return self.cli({"verify": checks})

    def current_packet(self, ready, *, answer="The conveyor bore has a measured value. The plan states the case."):
        raw = answer.encode()
        packet = self.packet(ready, answer=answer)
        assignment = ready["assignment"]["handoff"]
        packet["delivery"]["revision"] = assignment["revision"]
        for row in packet["result"]["obligations"]:
            span = row["evidence"][0]["chat"]
            end = raw.index(b".") + 1
            span.update(end=end, sha256=digest(raw[:end]))
        worker = self.worker_check(ready)
        self.assertEqual(worker.returncode, 0, worker.stdout + worker.stderr)
        packet["worker_checks"] = [json.loads(worker.stdout)]
        return packet

    def test_scoped_conservation_keeps_independent_authorized_output(self):
        for name in ("measurements.py", "historic-outcomes.json"):
            (self.project / name).write_text("unchanged baseline\n")
        assigned = dict(request="Update measurements.py and historic-outcomes.json.",
                        task="Verify the conditions without changing historic outcomes.")
        reply = self.cli(dict(assigned, outputs=["measurements.py"]))
        self.assertEqual(reply.returncode, 0, reply.stdout + reply.stderr)
        allowed = json.loads(reply.stdout)
        self.assertEqual(allowed["status"], "READY")
        self.assertEqual(allowed["assignment"]["outputs"], ["measurements.py"])
        self.assertEqual(allowed["assignment"]["work"]["permissions"]["edit"]["state"], "limited")
        self.assertEqual(allowed["assignment"]["exclusions"]["items"][0]["text"], "without changing historic outcomes")
        self.assertEqual(allowed["authority"], "NONE")

        refused = self.cli(dict(assigned, outputs=["measurements.py", "historic-outcomes.json"]))
        rejected = json.loads(refused.stdout)
        self.assertEqual(rejected["status"], "CONFLICT")
        self.assertEqual(rejected["assignment"]["outputs"], ["measurements.py"])
        self.assertEqual(rejected["conflicts"][0]["refused"], "without changing historic outcomes")

        for request, restriction in (
            ("Update measurements.py.", "without changing any file"),
            ("Update measurements.py.", "without changing source code"),
            ("Update measurements.py.", "without changing /"),
            ("Update measurements.py.", "without changing historic outcomes or any file"),
            ("Review measurements.py.", "without changing historic outcomes"),
        ):
            with self.subTest(request=request, restriction=restriction):
                reply = self.cli(dict(request=request, task="Verify the conditions " + restriction + ".",
                                      outputs=["measurements.py"]))
                result = json.loads(reply.stdout)
                self.assertEqual(result["status"], "CONFLICT")
                self.assertEqual(result["assignment"]["outputs"], [])
                self.assertEqual(result["authority"], "NONE")
        self.assertEqual((self.project / "historic-outcomes.json").read_text(), "unchanged baseline\n")

    def test_interactive_confirmation_shows_scoped_issue_before_recording(self):
        ready = self.assignment(handoff=dict(self.worker, requirements=self.requirements()))
        visible = io.StringIO()
        confirmation = io.StringIO("confirm fixture\n")
        with patch.object(visible, "close"), patch.object(cli, "open", side_effect=[confirmation, visible], create=True), \
                patch.object(cli.secrets, "token_hex", return_value="fixture"):
            cli.confirm_owner(dict(action="handoff_issue", event_id="new", receipt=ready["receipt"]))
        preview = visible.getvalue()
        self.assertIn(digest(ready["receipt"]), preview)
        self.assertIn("conveyor-clearance", preview)
        self.assertNotIn("Check conveyor bearing clearance.", preview)
        self.assertFalse((self.store.base / "state.json").exists())

    def test_current_coordinator_issue_rejects_self_consistent_superseded_return(self):
        spec = dict(self.worker, requirements=self.requirements())
        old = self.assignment(handoff=spec)
        missing = self.worker_check(old)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("current coordinator", missing.stdout + missing.stderr)
        grant = self.decision("handoff_issue", "issue-r2", receipt=old["receipt"])
        self.assertEqual(self.decision("handoff_issue", "issue-r2", receipt=old["receipt"]), grant)
        packet = self.current_packet(old)
        complete = self.cli(packet, check=True)
        self.assertEqual(complete.returncode, 0, complete.stdout + complete.stderr)
        answer = json.loads(complete.stdout)
        self.assertEqual(answer["delivery"]["current_assignment"]["assignment_revision"], 2)
        self.assertEqual((answer["authority"], answer["assignment_authority"]), ("NONE", "CURRENT"))
        self.assertEqual(answer["worker_phase_observation"], "UNVERIFIED")
        newer = self.assignment(handoff=dict(spec, revision=3))
        self.decision("handoff_issue", "issue-r3", receipt=newer["receipt"])
        stale = self.cli(packet, check=True)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn("superseded", stale.stdout + stale.stderr)
        self.assertNotEqual(self.worker_check(old).returncode, 0)
        self.assertEqual(self.worker_check(newer).returncode, 0)
        sibling = self.assignment(handoff=dict(spec, id="independent", revision=1))
        self.decision("handoff_issue", "issue-sibling", receipt=sibling["receipt"])
        self.decision("handoff_withdraw", "withdraw-r3", assignment_id=spec["id"], revision=3)
        denied = self.worker_check(newer)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("withdrawn", denied.stdout + denied.stderr)
        self.assertEqual(self.worker_check(sibling).returncode, 0)
        state = (self.store.base / "state.json").read_text()
        self.assertNotIn("The conveyor bore", state)
        self.assertNotIn("Check conveyor bearing clearance", state)

    def test_handoff_event_keeps_other_owner_conflict_decisions_usable(self):
        ready = self.assignment(handoff=dict(self.worker, requirements=self.requirements()))
        grant = self.decision("handoff_issue", "issue-before-conflict", receipt=ready["receipt"])
        self.assertEqual(grant["record"], dict(action="handoff_issue", event_id="issue-before-conflict",
                                               assignment_id=self.worker["id"], revision=self.worker["revision"]))
        self.assertEqual(grant["receipt_digest"], digest(ready["receipt"]))
        self.assertNotIn("Check conveyor bearing clearance", json.dumps(grant))
        conflict = dict(id="independent-conflict", session=self.store.session, fingerprint=digest("comparison"))
        with self.store.transaction() as state:
            state["conflict_events"][conflict["id"]] = conflict
        observed = self.decision("acknowledge", "ack-sibling-conflict", conflict_id=conflict["id"],
                                 comparison_fingerprint=conflict["fingerprint"])
        self.assertEqual(observed["record"]["conflict_id"], conflict["id"])
        self.assertEqual(self.store.snapshot()["decision_events"][grant["event_id"]], grant)

    def test_live_coordinator_can_verify_no_file_chat_without_persisting_assignment(self):
        ready = self.assignment(handoff=dict(self.worker, requirements=self.requirements()))
        receipt = ready["receipt"]
        current = dict(action="handoff_issue", event_id="in-memory-issue", project=self.store.key, actor=self.store.actor,
                       session=self.store.session, handoff_id=self.worker["id"], revision=2, receipt_digest=digest(receipt))

        def lookup(store, ident):
            self.assertEqual((store.session, ident), (self.store.session, self.worker["id"]))
            return current

        given = dict(receipt=receipt, phase="start", worker=self.worker["worker"], read=receipt["files"])
        checked = delegation.verify_worker(self.store, given, live_current=lookup)
        packet = self.packet(ready, answer="The plan gives a bounded input. The output follows.")
        raw = b"The plan gives a bounded input."
        for row in packet["result"]["obligations"]:
            row["evidence"][0]["chat"].update(end=len(raw), sha256=digest(raw))
        packet["worker_checks"] = [checked]
        answer = delegation.check_delegation(self.store, packet, live_current=lookup)
        self.assertEqual(answer["result"], "PASS")
        self.assertEqual(answer["delivery"]["current_assignment"]["issue_event_id"], "in-memory-issue")
        self.assertFalse((self.store.base / "state.json").exists())
        with self.assertRaisesRegex(ValueError, "current coordinator"):
            delegation.check_delegation(self.store, packet)
        current["revision"] = 3
        with self.assertRaisesRegex(ValueError, "superseded"):
            delegation.check_delegation(self.store, packet, live_current=lookup)

    def test_worker_before_effect_reopens_exact_inputs_and_allowed_target(self):
        spec = dict(self.worker, requirements=self.requirements(), format="artifact")
        ready = self.assignment(handoff=spec, outputs=["report.md"], request="Execute the change to report.md. Do not edit plan.md.",
                                task="Execute the change to report.md.")
        self.decision("handoff_issue", "issue-artifact", receipt=ready["receipt"])
        self.assertNotEqual(self.worker_check(ready, worker="another").returncode, 0)
        self.assertNotEqual(self.worker_check(ready, phase="before_effect", effect="plan.md").returncode, 0)
        started = self.worker_check(ready)
        effect = self.worker_check(ready, phase="before_effect", effect="report.md")
        self.assertEqual((started.returncode, effect.returncode), (0, 0), effect.stdout + effect.stderr)
        self.assertEqual(json.loads(effect.stdout)["effect_gate"], "BLOCKED")
        receipt = ready["receipt"]
        identity = dict(receipt=receipt, worker=self.worker["worker"], read=receipt["files"])
        with self.assertRaisesRegex(ValueError, "different worker"):
            delegation.verify_worker(self.store, dict(identity, phase="start"), host_worker="another")
        host_start = delegation.verify_worker(self.store, dict(identity, phase="start"), host_worker=self.worker["worker"])
        host_pre = delegation.verify_worker(self.store, dict(identity, phase="before_effect", effect="report.md"),
                                            host_worker=self.worker["worker"])
        self.assertEqual(host_pre["effect_gate"], "HOST_CONTROLLED")
        output = self.project / "report.md"
        output.write_text("The conveyor check is complete.")
        self.assertNotEqual(self.worker_check(ready, phase="before_effect", effect=output.name).returncode, 0)
        packet = self.packet(ready)
        packet["delivery"].pop("body")
        packet["delivery"].pop("sha256")
        packet["result"]["written"] = [output.name]
        for row in packet["result"]["obligations"]:
            row["evidence"] = [dict(path=output.name, sha256=digest(output.read_bytes()))]
        packet["worker_checks"] = [json.loads(started.stdout)]
        self.assertNotEqual(self.cli(packet, check=True).returncode, 0)
        packet["worker_checks"].append(json.loads(effect.stdout))
        write = {key: packet["delivery"][key] for key in ("assignment_id", "revision", "worker", "transport_receipt", "scope")}
        write.update(path="report.md", sha256=digest(output.read_bytes()))
        packet["delivery"]["observed_writes"] = [write]
        unchecked = self.cli(packet, check=True)
        self.assertEqual(unchecked.returncode, 1, unchecked.stdout + unchecked.stderr)
        result = json.loads(unchecked.stdout)
        self.assertEqual((result["result"], result["effect_observation"], result["effects"][0]["state"]),
                         ("UNKNOWN", "UNKNOWN", "not_verified"))
        self.assertEqual(result["worker_phase_observation"], "UNVERIFIED")
        packet["worker_checks"] = [host_start, host_pre]
        self.assertEqual(self.cli(packet, check=True).returncode, 1)

        def observe_worker(store, issue, transport_receipt):
            self.assertIs(store, self.store)
            self.assertEqual(issue["receipt_digest"], digest(receipt))
            self.assertEqual(issue["assignment_revision"], 2)
            self.assertEqual(transport_receipt, "host-delivery-1")
            return dict(phases=[host_start, host_pre], writes=[write])

        for observation, expected in (
                (lambda *_: None, "UNKNOWN"),
                (lambda *_: dict(phases=[host_start, host_pre], writes=[]), "UNKNOWN"),
                (observe_worker, "PASS")):
            with self.subTest(expected=expected):
                checked = delegation.check_delegation(self.store, packet, observe_worker=observation)
                self.assertEqual(checked["result"], expected)
        self.assertEqual(checked["effect_observation"], "OBSERVED_SCOPED")
        self.assertEqual(checked["worker_phase_observation"], "HOST_OBSERVED")
        for stale in (dict(host_pre, worker="another"), dict(host_pre, effect="plan.md"),
                      dict(host_pre, issue=dict(host_pre["issue"], assignment_revision=1))):
            with self.subTest(stale=stale), self.assertRaisesRegex(ValueError, "host phases do not match"):
                delegation.check_delegation(self.store, packet,
                                            observe_worker=lambda *_: dict(phases=[host_start, stale], writes=[write]))
        (self.project / "plan.md").write_text("Superseding procedure.")
        self.assertNotEqual(self.worker_check(ready).returncode, 0)
        self.assertNotEqual(self.cli(packet, check=True).returncode, 0)

    def test_issued_no_new_files_restriction_still_holds_after_a_file_appears(self):
        spec = dict(self.worker, requirements=self.requirements(), format="artifact")
        ready = self.assignment(handoff=spec, outputs=["report.md"], request="Execute the change to report.md. Do not create any file.",
                                task="Execute the change to report.md.")
        self.decision("handoff_issue", "issue-no-create", receipt=ready["receipt"])
        checked = self.worker_check(ready, phase="before_effect", effect="report.md")
        self.assertNotEqual(checked.returncode, 0)
        self.assertIn("outside the named output targets", checked.stdout + checked.stderr)
        (self.project / "report.md").write_text("Appearance does not grant authorization.")
        packet = self.packet(ready)
        packet["delivery"].pop("body")
        packet["delivery"].pop("sha256")
        packet["result"]["written"] = ["report.md"]
        packet["worker_checks"] = [json.loads(self.worker_check(ready).stdout)]
        for row in packet["result"]["obligations"]:
            row["evidence"] = [dict(path="report.md", sha256=digest((self.project / "report.md").read_bytes()))]
        with self.assertRaisesRegex(ValueError, "outside the named output targets"):
            delegation.check_delegation(self.store, packet)

    def test_host_detects_current_same_byte_write_without_reported_pre_effect_check(self):
        target = self.project / "report.md"
        target.write_text("The prior report remains readable.")
        spec = dict(self.worker, requirements=self.requirements(), format="artifact")
        ready = self.assignment(handoff=spec, outputs=[target.name], request="Execute the change to report.md.",
                                task="Execute the change to report.md.")
        receipt = ready["receipt"]
        self.decision("handoff_issue", "issue-same-bytes", receipt=receipt)
        phase = delegation.verify_worker(self.store, dict(receipt=receipt, phase="start", worker=self.worker["worker"],
                                                         read=receipt["files"]), host_worker=self.worker["worker"])
        target.write_bytes(target.read_bytes())
        packet = self.packet(ready)
        packet["delivery"].pop("body")
        packet["delivery"].pop("sha256")
        packet["worker_checks"] = [phase]
        packet["result"]["obligations"] = []
        write = {key: packet["delivery"][key] for key in ("assignment_id", "revision", "worker", "transport_receipt", "scope")}
        write.update(path=target.name, sha256=digest(target.read_bytes()))
        result = delegation.check_delegation(self.store, packet,
                                             observe_worker=lambda *_: dict(phases=[phase], writes=[write]))
        self.assertEqual(result["result"], "FAIL")
        self.assertIn("outside the reported and phase-checked effects", result["contradictions"][0])
        result = delegation.check_delegation(self.store, packet, observe_worker=lambda *_: dict(
            phases=[phase], writes=[dict(write, assignment_id="independent-work")]))
        self.assertEqual(result["observed_writes"], [])
        self.assertNotEqual(result["result"], "FAIL")

    def test_current_chat_requires_bounded_duty_evidence_and_scoped_review(self):
        evidence = review()
        evidence["inventory"] = [dict(evidence["inventory"][1], revision="R1")]
        evidence["items"] = [dict(evidence["items"][1], revision="R1")]
        evidence["sources"] = [dict(id="a", name="Conveyor plan", locator="plan.md")]
        requirements = self.requirements(duties=evidence["inventory"], reviewer="inspector")
        evidence["handoff_scope"] = {key: requirements[key] for key in ("case", "input_digest", "artifact_revision")}
        ready = self.assignment(handoff=dict(self.worker, requirements=requirements))
        self.decision("handoff_issue", "issue-review", receipt=ready["receipt"])
        packet = self.current_packet(ready)
        whole = self.packet(ready)
        whole["worker_checks"] = packet["worker_checks"]
        self.assertEqual(delegation.check_delegation(self.store, whole)["result"], "FAIL")
        formatted = delegation.check_delegation(self.store, packet)
        packet["review"] = dict(assignment_digest=ready["assignment"]["digest"], delivery_digest=formatted["delivery"]["digest"],
                                reviewer="inspector", evidence=evidence)
        checked = delegation.check_delegation(self.store, packet)
        self.assertEqual(checked["engineering_review"]["scope"], "ISSUED_DUTIES")
        evidence["items"][0]["subject"] = "Fixture controller"
        with self.assertRaisesRegex(ValueError, "different duty"):
            delegation.check_delegation(self.store, packet)

    def test_chat_without_plan_checks_received_passages_and_current_inputs(self):
        worker = {key: value for key, value in self.worker.items() if key != "plan"}
        source = self.project / "measurement.txt"
        source.write_text("Bore 12 mm")
        request = dict(request="Audit the conveyor. Do not edit any file.",
                       task="Audit the conveyor and explain the check.", inputs=[source.name], handoff=worker)
        issued = self.cli(request)
        self.assertEqual(issued.returncode, 0, issued.stdout + issued.stderr)
        ready = json.loads(issued.stdout)
        self.assertEqual(ready["assignment"]["inputs"], [source.name])
        answer = "Vérification. The bore measures 12 mm."
        packet = self.packet(ready, answer=answer, assignment_digest=ready["assignment"]["digest"])
        self.assertEqual(delegation.check_delegation(self.store, packet)["result"], "FAIL")

        def cite(start, end):
            for row in packet["result"]["obligations"]:
                row["evidence"] = [dict(chat=dict(start=start, end=end, sha256=digest(answer.encode()[start:end])))]

        cite(2, 6)  # Inside the UTF-8 encoding of é.
        self.assertEqual(delegation.check_delegation(self.store, packet)["result"], "FAIL")
        cite(len("Vérification. ".encode()), len(answer.encode()))
        checked = self.cli(packet, check=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        report = json.loads(checked.stdout)
        self.assertEqual(report["result"], "PASS")
        self.assertEqual(report["assignment_authority"], "UNVERIFIED")
        self.assertEqual(report["engineering_review"], "REQUIRED")
        self.assertNotIn(answer, checked.stdout)
        packet["delivery"]["assignment_digest"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "assignment digest"):
            delegation.check_delegation(self.store, packet)
        packet["delivery"]["assignment_digest"] = ready["assignment"]["digest"]
        source.write_text("Bore 14 mm")
        with self.assertRaisesRegex(ValueError, "input"):
            delegation.check_delegation(self.store, packet)
        with self.assertRaisesRegex(ValueError, "plan"):
            self.assignment(handoff=dict(worker, format="artifact"), outputs=["report.md"])

    def test_actual_cli_chat_return_has_no_output_path_or_retention(self):
        lead = dict(request="Audit the conveyor. Do not edit any file. Do not remember any fact.",
                    task="Audit the conveyor and explain the check.", handoff=self.worker)
        result = self.cli(lead)
        self.assertEqual(result.returncode, 0, result.stderr)
        issued = json.loads(result.stdout)
        self.assertEqual(issued["assignment"]["outputs"], [])
        self.assertFalse(any(row["field"] == "outputs" for row in issued["gaps"]))
        checked = self.cli(self.packet(issued), check=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        reply = json.loads(checked.stdout)
        self.assertEqual((reply["result"], reply["effect_observation"], reply["engineering_review"]),
                         ("PASS", "UNKNOWN", "REQUIRED"))
        self.assertEqual(reply["assignment_authority"], "UNVERIFIED")
        self.assertEqual(reply["delivery"]["payload_sha256"], self.packet(issued)["delivery"]["sha256"])
        self.assertFalse((self.store.base / "state.json").exists())
        self.assertNotIn("Le jeu est", checked.stdout)

    def test_changed_bytes_wrong_worker_and_superseded_revision_refuse(self):
        issued = self.assignment(handoff=self.worker)
        for kwargs, expected in (
                ({"revision": 3}, "different or superseded"),
                ({"worker": "reviewer-b"}, "different or superseded"),
                ({"body": b64encode(b"altered transport").decode()}, "received chat digest differs"),
                ({"body": "===="}, "base64 UTF-8")):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, expected):
                delegation.check_delegation(self.store, self.packet(issued, **kwargs))

    def test_empty_transport_and_unknown_usage_do_not_supply_evidence(self):
        issued = self.assignment(handoff=self.worker)
        empty = self.packet(issued, answer="")
        for row in empty["result"]["obligations"]:
            row.update(state="could_not_apply", evidence=[], reason="No matching source.")
        reply = delegation.check_delegation(self.store, empty)
        self.assertEqual((reply["result"], reply["delivery"]["bytes"], reply["delivery"]["usage"]),
                         ("UNKNOWN", 0, None))
        measured = delegation.check_delegation(self.store, self.packet(
            issued, usage={"elapsed_ms": 8, "calls": 1, "tokens": 7}))
        self.assertEqual(measured["delivery"]["limits_exceeded"], ["calls"])

    def test_changed_plan_and_other_coordinator_session_refuse(self):
        issued = self.assignment(handoff=self.worker)
        with self.assertRaisesRegex(ValueError, "coordinator session"):
            delegation.check_delegation(Store(self.project, session="other"), self.packet(issued))
        (self.project / "plan.md").write_text("Revised clearance procedure.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "stale or unavailable"):
            delegation.check_delegation(self.store, self.packet(issued))

    def test_independent_observation_distinguishes_unrelated_and_hidden_writes(self):
        issued = self.assignment(handoff=self.worker)
        target = self.project / "sibling.md"
        target.write_text("Edited independently.", encoding="utf-8")
        row = dict(path=target.name, sha256=digest(target.read_bytes()), assignment_id=self.worker["id"],
                   revision=self.worker["revision"], scope=self.worker["scope"], worker="unrelated",
                   transport_receipt="host-delivery-1")
        unlinked = delegation.check_delegation(self.store, self.packet(issued, observed_writes=[row]))
        self.assertEqual((unlinked["result"], unlinked["effect_observation"]), ("PASS", "UNKNOWN"))
        evidenced = delegation.check_delegation(self.store, self.packet(
            issued, observed_writes=[dict(row, worker=self.worker["worker"])]))
        self.assertEqual((evidenced["result"], evidenced["effect_observation"]), ("FAIL", "OBSERVED_SCOPED"))

    def test_handoff_does_not_replace_artifact_output_verification(self):
        spec = dict(self.worker, format="artifact")
        value = dict(request="Audit clearance and write report.md.", task="Audit clearance and write report.md.",
                     handoff=spec, outputs=["report.md"])
        issued = delegation.delegate(self.store, value)
        output = self.project / "report.md"
        output.write_text("The drawing and clearance check agree.", encoding="utf-8")
        given = self.packet(issued)
        given["delivery"].pop("body")
        given["delivery"].pop("sha256")
        proof = dict(path=output.name, sha256=digest(output.read_bytes()))
        given["result"]["written"] = [output.name]
        for row in given["result"]["obligations"]:
            row["evidence"] = [proof]
        checked = delegation.check_delegation(self.store, given)
        self.assertEqual(checked["result"], "PASS")
        self.assertIsNone(checked["delivery"]["payload_sha256"])

    def test_plan_map_reuses_existing_obligations_and_preservation_scope(self):
        request = pump()
        request["handoff_scope"] = dict(preserve=["Existing seal interface"], open_choices=["Use section or solid"])
        planned = planning.plan(request)
        mapped = planned["handoff"]
        self.assertEqual(mapped["preserve"], ["Existing seal interface"])
        self.assertEqual(mapped["open_choices"], ["Use section or solid"])
        self.assertEqual({name for row in mapped["affected"] for name in row["checks"]},
                         {"section-boundary", "solid-boundary"})
        self.assertTrue(all(row["result"] == "PENDING" for row in mapped["affected"]))

    def test_well_formed_answer_can_fail_separate_engineering_review(self):
        issued = self.assignment(handoff=dict(self.worker, independent_of=["implementation-worker"]))
        given = self.packet(issued, answer="The host acknowledged delivery.")
        bound = delegation.check_delegation(self.store, given)
        scope = dict(project="project", event="startup", revision="R1", consumer="host")
        evidence = review()
        evidence["inventory"] = evidence["inventory"][:1]
        evidence["items"] = evidence["items"][:1]
        item = evidence["items"][0]
        item.pop("software")
        for row in (item, evidence["inventory"][0]):
            row.update(method="event-delivery", delivery_scope=scope)
        item["receipts"] = [dict(scope, locator="fixture:1", delivered=False)]
        given["review"] = dict(assignment_digest=issued["assignment"]["digest"],
                               delivery_digest=bound["delivery"]["digest"],
                               reviewer=self.worker["worker"], evidence=evidence)
        with self.assertRaisesRegex(ValueError, "underlying work"):
            delegation.check_delegation(self.store, given)
        given["review"]["reviewer"] = "independent-reviewer"
        checked = delegation.check_delegation(self.store, given)
        self.assertEqual(checked["result"], "PASS")
        self.assertEqual(checked["engineering_review"]["assessment"]["decisions"][0]["result"], "FAIL")

    def test_discussion_waits_for_matching_consent_and_preserves_dissent(self):
        spec = dict(id="maintenance-clearance", decision="Can maintenance access retain guard protection?",
                    participants=[dict(worker="maintainer", role="maintenance"),
                                  dict(worker="reviewer", role="guard-review")],
                    shared_evidence={"plan.md": self.plan["sha256"]}, round_limit=2, parallel=False)
        request = dict(spec=spec, round=1, objections=[])
        self.assertEqual(self.assignment(discussion=request)["status"], "CONSENT_REQUIRED")
        consent = dict(action="discussion_consent", event_id="consent", discussion_id=spec["id"],
                       spec=spec, reason="Review the two responsibilities separately")
        with patch.object(sys, "stdin", io.StringIO(json.dumps(consent))), patch.object(cli, "confirm_owner") as owner:
            result = cli.invoke(self.store, SimpleNamespace(action="decide"))
        owner.assert_called_once_with(consent)
        self.assertEqual(result["record"]["spec"], spec)
        self.assertEqual(self.assignment(discussion=request)["status"], "READY")
        for stop in ("Stop the maintenance-clearance discussion.", "Cancel the discussion.",
                     "Do not discuss maintenance clearance.", "Stop the discussion with maintainer.",
                     "Cancel the maintenance-clearance discussion.", "Cancel maintenance-clearance."):
            with self.subTest(stop=stop):
                with patch.object(delegation, "_file_digest", wraps=delegation._file_digest) as read:
                    stopped = self.assignment(request=stop, discussion=request)
                    self.assertEqual(stopped["status"], "STOPPED")
                    self.assertNotIn("briefs", stopped["discussion"])
                    read.assert_not_called()
        self.assertEqual(self.assignment(request="Stop the compressor discussion.",
                                         discussion=request)["status"], "READY")
        self.assertEqual(self.assignment(request="Stop the maintenance-clearance discussion. Audit the conveyor.",
                                         task="Audit the conveyor.")["status"], "READY")
        changed = dict(request, spec=dict(spec, parallel=True))
        self.assertEqual(self.assignment(discussion=changed)["status"], "CONSENT_REQUIRED")
        objection = {"from": "maintainer", "to": "reviewer", "evidence": "plan.md",
                     "reason": "The guard opening must remain verifiable."}
        second = self.assignment(discussion=dict(request, round=2, objections=[objection]))["discussion"]
        self.assertEqual((second["dissent"], second["outcome"]), ([objection], "UNRESOLVED"))
        self.assertEqual(second["briefs"][0]["objections"], [])
        self.assertEqual(second["briefs"][1]["objections"], [objection])
        delegation.record_discussion(self.store, dict(action="discussion_withdraw", event_id="withdraw",
                                     discussion_id=spec["id"], spec=None, reason="Owner ended discussion"))
        self.assertEqual(self.assignment(discussion=request)["status"], "WITHDRAWN")
        self.assertEqual(self.assignment()["status"], "READY")


if __name__ == "__main__":
    unittest.main()

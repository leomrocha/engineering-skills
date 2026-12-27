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

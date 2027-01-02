"""Private correction grants and the actual guarded proposal apply paths."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
import runpy
import shutil
import unittest
from unittest.mock import patch

from harness import commit_service, dreamon, dreamon_assistance, dreamon_effect, dreamon_run
from harness.dreamon_evidence import observe_check
from harness.state import Store, digest, encode, save
import test_engine_loop as engine_fixture


METHODS = """
    def test_counterexample(self):
        self.assertFalse(torque.limit(0))

    def test_caller(self):
        self.assertTrue(torque.limit(61))
"""
CHECKS = dict(
    failure=engine_fixture.EQUAL,
    unaffected=engine_fixture.BELOW,
    counterexample="test_torque.TorqueTest.test_counterexample",
    caller="test_torque.TorqueTest.test_caller",
)
LOGBOOK_COMPONENT = "harness/fixture_logbook.py"
LOGBOOK_CODE = """def storable(event):
    allowed = {"event_id", "outcome"}
    return {name: value for name, value in event.items() if name in allowed}, []


def append(event):
    stored, wrong = storable(event)
    return {"event_id": stored["event_id"], "fields": wrong}, stored
"""
LOGBOOK_FIXED = LOGBOOK_CODE.replace(
    '    return {"event_id": stored["event_id"], "fields": wrong}, stored',
    '''    if stored["outcome"] not in ("fixed", "not fixed"):
        wrong.append("unsupported outcome")
    return {"event_id": stored["event_id"], "fields": wrong}, stored''')
LOGBOOK_PATCH = engine_fixture.diff(LOGBOOK_COMPONENT, LOGBOOK_CODE, LOGBOOK_FIXED)
LOGBOOK_TESTS = """import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
from fixture_logbook import append


class LogbookTest(unittest.TestCase):
    def test_unknown_diagnostic(self):
        receipt, _ = append({"event_id": "original-event", "outcome": "unknown"})
        self.assertEqual(receipt["fields"], ["unsupported outcome"])

    def test_known_outcome(self):
        receipt, _ = append({"event_id": "original-event", "outcome": "fixed"})
        self.assertEqual(receipt["fields"], [])

    def test_original_event(self):
        event = {"event_id": "original-event", "outcome": "unknown"}
        _, stored = append(event)
        self.assertEqual(stored, event)

    def test_event_id(self):
        receipt, _ = append({"event_id": "original-event", "outcome": "unknown"})
        self.assertEqual(receipt["event_id"], "original-event")
"""
LOGBOOK_CHECKS = {role: "test_fixture_logbook.LogbookTest." + method for role, method in (
    ("failure", "test_unknown_diagnostic"), ("unaffected", "test_known_outcome"),
    ("counterexample", "test_original_event"), ("caller", "test_event_id"))}


class Grants(engine_fixture.EngineCase):
    def setUp(self):
        super().setUp()
        self.store = Store(self.root)
        self.store.base = self.base / "state"
        self.area = "engine"
        self.out = self.root / dreamon.loop_folder(self.store, self.area)
        self.update_baseline("tests/test_torque.py", engine_fixture.TESTS + engine_fixture.NEW_TEST + METHODS)
        self.repeated()
        self.findings()
        self.improve = engine_fixture.engine_loop.improve
        self.row = self.current_row("torque-limit")
        self.proposal = self.write_proposal("harness/torque.py", engine_fixture.CODE_PATCH)
        self.authority = self.store.base / dreamon_effect.AUTHORITY

    def current_row(self, item):
        errors = []
        rows = dreamon_run.evidence(self.store, [self.area], self.store.snapshot(), False, errors)
        self.assertFalse(errors, errors)
        return next(row for row in rows.values() if row.get("item") == item)

    def update_baseline(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git("add", "--", name)
        self.git("commit", "-qm", "Fixture inputs")
        self.head = self.git("rev-parse", "HEAD")

    def write_proposal(self, name, text):
        keys = [{field: self.row[field] for field in ("item", "check", "kb")} | {"cause": "builder"}]
        change = dict(finding=keys, tests=list(CHECKS.values()), reason="Include the boundary",
                      cause="The comparison excludes the stated boundary.", evidence=[name])
        return self.improve.write_proposal(
            self.out / "iteration-1/proposals", 1, 1, change, [name], text, {}, self.root, None, keys,
            replay=dict(patch_sha256=digest(text.encode())),
        )

    def give(self, **fields):
        self.store.base.mkdir(mode=0o700, exist_ok=True)
        grant = dict(
            version=1, area=self.area, item=self.row["item"], revision=self.row["revision"], head=self.head,
            policy=dreamon_effect.policy_digest(self.store),
            expires_at=(datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
            automatic=False, proposal=str(self.proposal.relative_to(self.root)),
            proposal_sha256=digest(self.proposal.read_bytes()),
            patch_sha256=digest(self.proposal.with_suffix(".patch").read_bytes()),
            checks=CHECKS,
        ) | fields
        save(self.authority, encode(grant))
        return grant

    def effect(self, **options):
        with dreamon.only_run(self.store, self.area) as held:
            return dreamon_effect.implement(self.store, self.row, held, **options)

    def verify_sandbox(self, result):
        if "test sandbox is not available" in (result.get("cause") or ""):
            self.unchanged()
            self.skipTest(result["cause"])

    def scoped_draft(self):
        dreamon_run.command(self.store, ["off", "agents", self.area])
        result = dreamon_run.command(self.store, ["run", self.area])
        run, = result["iterations"]
        candidate = dreamon_run.command(self.store, [
            "prepare", run["id"], str(self.proposal.with_suffix(".patch").relative_to(self.root)),
            "failure=" + CHECKS["failure"], "unaffected=" + CHECKS["unaffected"]
        ])
        return run, candidate["proposal"]

    def test_scoped_draft_reports_unignored_output_without_writing(self):
        before = set(self.proposal.parent.iterdir())
        ignore = self.root / ".gitignore"
        ignore.write_text(ignore.read_text().replace("tmp/\n", ""))
        with self.assertRaisesRegex(ValueError, "Git does not ignore"):
            self.scoped_draft()
        self.assertEqual(set(self.proposal.parent.iterdir()), before)
        self.assertFalse(self.authority.exists())

    def test_scoped_grant_cancellation_preserves_independent_legacy_authority(self):
        legacy = self.give()
        run, draft = self.scoped_draft()
        reply = dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: False)
        self.assertEqual(reply["status"], "CANCELLED")
        self.assertEqual(json.loads(self.authority.read_bytes()), legacy)
        self.assertFalse(dreamon_effect._scoped_authority(self.store, run["id"]).exists())
        self.unchanged()

    def project_finding(self):
        self.area = "project"
        folder = self.root / dreamon.loop_folder(self.store, self.area)
        folder.mkdir(parents=True, exist_ok=True)
        finding = dict(item="torque-limit", check="limit", evidence=["harness/torque.py"])
        (folder / "findings.jsonl").write_text(json.dumps(finding) + "\n")

    def worker_patch(self):
        from types import SimpleNamespace
        self.project_finding()

        def launch(packet):
            patch = self.root / "tmp" / (packet["assignment"] + ".patch")
            patch.write_text(engine_fixture.CODE_PATCH)
            answer = dict(outcome="discovered_source", source="harness/torque.py", text="Include the boundary",
                          counterexample="Values below the limit must still fail",
                          correction=dict(patch_sha256=digest(patch.read_bytes()), checkpoint=self.head,
                                          checks=dict(failure=CHECKS["failure"], counterexample=CHECKS["unaffected"])))
            return dict(status="executed", worker="engineer", answer=answer)

        started = dreamon_run.command(self.store, ["run", "--fixes", "0", self.area], host=SimpleNamespace(launch=launch))
        self.assertEqual(started["host_progress"][0]["status"], "returned")
        return started["iterations"][0]

    def comparison_fixture(self, mode, patch_text=LOGBOOK_PATCH, checks=LOGBOOK_CHECKS, *, disjoint=False):
        self.project_finding()
        folder = self.root / dreamon.loop_folder(self.store, self.area)
        findings = folder / "findings.jsonl"
        component = LOGBOOK_COMPONENT
        self.update_baseline(component, LOGBOOK_CODE)
        self.update_baseline("tests/test_fixture_logbook.py", LOGBOOK_TESTS)
        checkpoint = self.head
        earlier = mode == "earlier"
        if earlier:
            if disjoint:
                self.update_baseline("harness/independent.py", "independent = True\n")
            else:
                self.update_baseline(component, LOGBOOK_FIXED)
        paths = ["_local/interpretation-input.json", "_local/interpretation-output.json"]
        refs = [name + ":1" for name in paths]
        observed = mode in ("compatible", "conflict")
        event = dict(event_id="original-event", outcome="unknown")
        scope = dict(component=component, conditions=dict(input=event), revision=checkpoint,
                     requirement="Append reports unsupported outcomes and preserves the original event.")
        investigation = dict(cause_comparison_sources=refs) if mode in ("missing", "source", "earlier") else {}
        findings.write_bytes(encode(dict(item="unknown-outcome", check="logbook-diagnostic", risk="safety", scope=scope,
                                      evidence=[component, *investigation.get("cause_comparison_sources", ())],
                                      investigation=investigation)) + b"\n")
        row = self.current_row("unknown-outcome")
        if mode == "companion":
            directory = folder / "investigations"
            directory.mkdir()
            (directory / (row["id"] + ".json")).write_bytes(encode(dict(
                finding_revision=row["finding_revision"], investigation=dict(cause_comparison_sources=refs))))
            row = self.current_row("unknown-outcome")
            self.assertEqual(row["evidence"], [component])
        code = (self.root / component).read_bytes()
        target = dict(finding=row["id"], revision=row["finding_revision"], scope=scope)
        patch_sha256 = digest(patch_text.encode())
        if observed:
            append = runpy.run_path(str(self.root / component))["append"]
            known = dict(event, outcome="fixed")
            failure = self.register_comparison_check(row, "failure", ["unsupported outcome"],
                                                     lambda: append(event)[0]["fields"])
            if "unaffected" in checks:
                self.register_comparison_check(row, "unaffected", [], lambda: append(known)[0]["fields"])
            if "counterexample" in checks:
                self.register_comparison_check(row, "counterexample", event, lambda: append(event)[1])
            if "caller" in checks:
                self.register_comparison_check(row, "caller", event["event_id"], lambda: append(event)[0]["event_id"])
            other = failure if mode == "compatible" else self.register_comparison_check(
                row, "failure", ["Outcome is rejected"], lambda: append(event)[0]["fields"], run="alternate")
        claims, records = [], []
        for index, (line, quote, explanation) in enumerate((
                (2, 'allowed = {"event_id", "outcome"}', "The admission rule keeps the outcome key."),
                (7, "stored, wrong = storable(event)", "The receipt only receives diagnostics from storable."))):
            condition = dict(conditions=scope["conditions"]) if index else {}
            value = dict(step=("selection" if index == 0 and mode == "compatible" else "interpretation"),
                         text=explanation)
            source = f"{component}:{line}"
            claim = dict(value=value, source=source, quote=quote, conditions=condition)
            claim.update(field="first_cause", target=dict(finding=row["id"], revision=row["revision"]))
            if observed:
                claim["comparison_check"] = (failure, other)[index]
            else:
                claim_id = digest({**{key: claim[key] for key in ("value", "source", "quote", "conditions")},
                                   "source_digest": digest(code)})
                case = dict(operation="append", input=event, required_output=["unsupported outcome"], observed_result=[],
                            protected_behavior=dict(stored=event), effect=dict(fields=["unsupported outcome"]))
                identity = dict(commit=self.head, checkpoint=checkpoint) if earlier else dict(patch_sha256=patch_sha256)
                record = dict(target=target, cases={claim_id: case}, **identity)
                evidence_path = self.root / paths[index]
                evidence_path.parent.mkdir(exist_ok=True)
                records.append((evidence_path, encode(record)))
                if mode in ("source", "companion"):
                    evidence_path.write_bytes(encode(record) + b"\n")
                elif earlier:
                    evidence_path.write_bytes(encode(dict(record, checkpoint=self.head)) + b"\n")
            claims.append(claim)
        started = dreamon_run.command(self.store, ["run", self.area])
        first, = started["iterations"]
        packet, = first["pending_assignments"]
        ident = packet["assignment"]
        patch_path = self.root / "tmp" / (ident + ".patch")
        if earlier:
            effect = dict(already_corrected=dict(commit=self.head, test=LOGBOOK_CHECKS["failure"],
                                                 source=component + ":7", quote="stored, wrong = storable(event)"))
        else:
            patch_path.write_text(patch_text)
            effect = dict(correction=dict(patch_sha256=patch_sha256, checkpoint=self.head, checks=checks))
        answer = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        dreamon_assistance.receive(self.store, dict(
            answer, outcome="answer", source=component, text="Report an unsupported outcome in the append receipt.",
            counterexample="A recognised outcome must retain its empty diagnostic list.",
            claim_version=1, role=packet["role"], claims=claims, **effect))
        return row, ident, patch_path, records, findings

    def register_comparison_check(self, row, role, expected, operation, *, run="baseline"):
        scope = row["scope"]
        operation.__name__ = LOGBOOK_CHECKS[role]
        ticket = dict(id=role, test=operation.__name__, expected=expected)
        item = dict(discipline="software", subject=scope["component"], requirement=scope["requirement"],
                    conditions=scope["conditions"], software=dict(revision=scope["revision"], tickets=[ticket]))
        return observe_check(self.store, row["id"], scope, item, role, run, operation)

    def comparison_selection(self, findings):
        with findings.open("ab") as stream:
            stream.write(encode(dict(item="independent", check="reports", valid_exception=True, evidence=["report"],
                                     investigation=dict(reasoning="The report contains its required fields."))) + b"\n")
        dreamon_run.command(self.store, ["consolidate", self.area])
        tasks = [task for task in dreamon_run.command(self.store, ["list", "tasks"])["tasks"]
                 if task["area"] == self.area]
        self.assertEqual(len(tasks), 2)
        return [arg for task in tasks for arg in ("--task", "id:" + task["id"])]

    def test_comparison_uses_current_case_sources_before_guarded_trial(self):
        row, ident, path, records, findings = self.comparison_fixture("compatible")
        self.assertEqual(records, [])
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", "--fixes", "1", self.area])
        self.assertEqual(result["stops"].get("justified_no_action"), 1, result)
        trial.assert_called_once()
        self.assertEqual(trial.call_args.args[2], [LOGBOOK_COMPONENT])
        self.assertCountEqual(trial.call_args.args[3], LOGBOOK_CHECKS.values())
        receipt = self.store.snapshot()["dreamon_advice"][ident]
        self.assertEqual(len(receipt["claim_checks"]), 2)
        self.assertTrue(all(entry["check"]["result"] == "PASS" for entry in receipt["claim_checks"]))
        if "test sandbox is not available" in json.dumps(result):
            self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
            self.assertTrue(path.is_file())
            self.assertEqual(result["stops"].get("proof_retry"), 1, result)
            return
        fix, = result["fixes"]
        self.assertEqual((fix["finding"], fix["tests"]), (row["id"], LOGBOOK_CHECKS))
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        again = dreamon_run.command(self.store, ["run", "--resume", result["batch_id"]])
        self.assertEqual(again["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), fix["commit"])

    def test_comparison_defers_only_its_patch_and_reopens_the_same_patch(self):
        row, ident, path, records, findings = self.comparison_fixture("missing")
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            deferred = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "1", "--fixes", "1", self.area])
            trial.assert_not_called()
            self.assertEqual(deferred["stops"], dict(comparison_evidence_required=1, justified_no_action=1), deferred)
            waiting, = deferred["deferred"]
            comparison = waiting["comparison"]
            self.assertEqual(waiting["finding"], row["id"])
            self.assertEqual(comparison["assignment"], ident)
            self.assertEqual(comparison["patch_sha256"], digest(path.read_bytes()))
            self.assertEqual(comparison["dependency"]["result"], "UNKNOWN")
            saved, = dreamon_run.command(self.store, ["review", self.area])["pending"]
            self.assertNotIn(ident, saved.get("corrections") or {})
            self.assertTrue(any(run.get("pending_assignments") for run in deferred["iterations"]))
            retry = ["run", "--resume", deferred["batch_id"], "--helpers", "1", "--fixes", "1"]
            idle = dreamon_run.command(self.store, retry)
            self.assertEqual(idle["examined"], 0, idle)
            trial.assert_not_called()
            for file, record in records:
                file.write_bytes(record + b"\n")
            recovered = dreamon_run.command(self.store, retry)
            trial.assert_called_once()
        if recovered["fixes"]:
            self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
            self.assertEqual(recovered["fixes"][0]["finding"], row["id"])
        else:
            self.assertIn("test sandbox is not available", " ".join(recovered["missing"]))
            self.assertEqual(digest(path.read_bytes()), comparison["patch_sha256"])
            self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_comparison_uses_only_the_named_scoped_check_roles(self):
        checks = {role: LOGBOOK_CHECKS[role] for role in ("failure", "counterexample")}
        _, _, _, _, findings = self.comparison_fixture("compatible", checks=checks)
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        trial.assert_called_once()
        self.assertCountEqual(trial.call_args.args[3], checks.values())
        self.assertEqual(result["stops"].get("justified_no_action"), 1)
        if "test sandbox is not available" not in json.dumps(result):
            fix, = result["fixes"]
            self.assertEqual(fix["tests"], checks)

    def test_comparison_conflict_prevents_only_the_affected_trial(self):
        _, _, _, _, findings = self.comparison_fixture("conflict")
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", "--fixes", "1", self.area])
        trial.assert_not_called()
        self.assertIn("The first-cause evidence requires incompatible results or effects", json.dumps(result))
        self.assertEqual(result["stops"].get("justified_no_action"), 1, result)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_comparison_loses_a_changed_source_before_trial(self):
        row, _, _, records, findings = self.comparison_fixture("source")
        selectors = self.comparison_selection(findings)
        evidence, _ = records[0]
        evidence.write_text("The former comparison source no longer holds the case.\n")
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
            trial.assert_not_called()
        deferred, = result["deferred"]
        self.assertEqual((deferred["finding"], deferred["reason"]), (row["id"], "comparison_evidence_required"))
        self.assertEqual(result["stops"].get("justified_no_action"), 1, result)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_comparison_rejects_a_changed_patch_before_trial(self):
        _, _, path, _, findings = self.comparison_fixture("compatible")
        selectors = self.comparison_selection(findings)
        path.write_text(engine_fixture.TEST_PATCH)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
            trial.assert_not_called()
        self.assertEqual(result["fixes"], [])
        self.assertIn("the assignment patch changed", result["missing"])
        self.assertEqual(result["stops"].get("justified_no_action"), 1)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_comparison_rechecks_a_source_before_the_git_effect(self):
        row, ident, patch_path, records, findings = self.comparison_fixture("source")
        selectors = self.comparison_selection(findings)
        original_trial = self.improve.correct_in_place
        evidence, original = records[0]
        changed = []

        def trial(*args, before_effect, **kwargs):
            def recheck(proof):
                evidence.write_text("The former comparison source changed after replay.\n")
                changed.append(True)
                before_effect(proof)
            return original_trial(*args, before_effect=recheck, **kwargs)

        with patch.object(self.improve, "correct_in_place", side_effect=trial):
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        self.assertEqual(result["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual((self.root / LOGBOOK_COMPONENT).read_text(), LOGBOOK_CODE)
        self.assertEqual(result["stops"].get("justified_no_action"), 1)
        if "test sandbox is not available" not in json.dumps(result):
            self.assertEqual(changed, [True])
            self.assertIn("The returned effect needs a current first-cause comparison", result["missing"])
            deferred, = result["deferred"]
            self.assertEqual((deferred["finding"], deferred["comparison"]["assignment"]), (row["id"], ident))
            self.assertEqual(deferred["comparison"]["patch_sha256"], digest(patch_path.read_bytes()))
            evidence.write_bytes(original + b"\n")
            resumed = dreamon_run.command(self.store, ["run", "--resume", result["batch_id"], "--helpers", "0"])
            fix, = resumed["fixes"]
            self.assertEqual((fix["finding"], self.git("rev-parse", "HEAD^")), (row["id"], self.head))
            self.assertEqual(dreamon_run.command(self.store, ["run", "--resume", result["batch_id"]])["fixes"], [])

    def test_comparison_can_defer_after_permit_without_starting_trial(self):
        row, ident, patch_path, records, findings = self.comparison_fixture("source")
        selectors = self.comparison_selection(findings)
        implement = dreamon_effect.implement
        evidence, original = records[0]

        def lose_comparison(*args, **kwargs):
            evidence.unlink()
            return implement(*args, **kwargs)

        with patch.object(dreamon_effect, "implement", side_effect=lose_comparison), \
                patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        trial.assert_not_called()
        deferred, = result["deferred"]
        self.assertEqual(deferred["finding"], row["id"])
        self.assertEqual(deferred["comparison"]["assignment"], ident)
        self.assertEqual(deferred["comparison"]["patch_sha256"], digest(patch_path.read_bytes()))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        evidence.write_bytes(original + b"\n")
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            resumed = dreamon_run.command(self.store, ["run", "--resume", result["batch_id"], "--helpers", "0"])
        trial.assert_called_once()
        if "test sandbox is not available" not in json.dumps(resumed):
            fix, = resumed["fixes"]
            self.assertEqual(fix["finding"], row["id"])

    def test_comparison_uses_private_case_evidence_named_only_in_current_companion(self):
        _, _, _, records, findings = self.comparison_fixture("companion")
        self.assertTrue(all(path.is_file() for path, _ in records))
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        trial.assert_called_once()
        self.assertEqual(result["stops"].get("justified_no_action"), 1)

    def test_comparison_reopens_own_log_evidence_on_complete_proposal(self):
        self.project_finding()
        folder = self.root / dreamon.loop_folder(self.store, self.area)
        findings = folder / "findings.jsonl"
        ref = self.add("Admission keeps the outcome key.", kind="failure", case="unknown-outcome",
                       first_failing_step="Append gives no diagnostic for an unknown outcome.", outcome="not fixed")
        investigation = dict(checks=dict(selection=dict(result="FAIL", evidence=["harness/torque.py:2"])),
                             dependencies=dict(selection=[]),
                             remedy=dict(protected_behavior="Preserve the original event.", counterexample="Known outcome.",
                                         independent_check="Append check.", recovery="Restore the earlier revision."))
        findings.write_bytes(encode(dict(item="complete", check="examples", evidence=["harness/torque.py"],
                                        refs=[ref], scope=dict(component="harness/torque.py"),
                                        investigation=investigation)) + b"\n")
        for action in ("consolidate", "analyse", "propose"):
            dreamon_run.command(self.store, [action, self.area])
        row, = dreamon_run.command(self.store, ["review", self.area])["pending"]
        self.assertEqual(row["proposal"]["missing"], [])
        self.assertEqual([claim["source"] for claim in row["investigation"]["field_candidates"]["first_cause"]],
                         ["log:" + ref])
        self.assertNotIn("local_search", row["investigation"])

    def test_comparison_keeps_the_protected_original_event_check(self):
        broken = LOGBOOK_FIXED.replace(
            '    return {"event_id": stored["event_id"], "fields": wrong}, stored',
            '    stored.pop("outcome")\n    return {"event_id": stored["event_id"], "fields": wrong}, stored')
        candidate = engine_fixture.diff(LOGBOOK_COMPONENT, LOGBOOK_CODE, broken)
        _, _, _, _, findings = self.comparison_fixture("compatible", candidate)
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "correct_in_place", wraps=self.improve.correct_in_place) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        trial.assert_called_once()
        self.assertEqual(result["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        self.assertEqual((self.root / LOGBOOK_COMPONENT).read_text(), LOGBOOK_CODE)
        if "test sandbox is not available" not in json.dumps(result):
            self.assertIn("test_original_event", " ".join(result["missing"]))

    def test_comparison_of_recorded_symptom_and_precise_claim_checks_earlier_commit(self):
        self.project_finding()
        self.update_baseline(LOGBOOK_COMPONENT, LOGBOOK_CODE)
        self.update_baseline("tests/test_fixture_logbook.py", LOGBOOK_TESTS)
        ref = self.add("Append returns an empty diagnostic for an unknown outcome.", kind="failure",
                       case="unknown-outcome", component=LOGBOOK_COMPONENT, outcome="not fixed",
                       first_failing_step="Append receives an unknown outcome and returns no field diagnostic.")
        findings = self.root / dreamon.loop_folder(self.store, self.area) / "findings.jsonl"
        findings.write_bytes(encode(dict(item="unknown-outcome", check="logbook-diagnostic",
                                        evidence=[LOGBOOK_COMPONENT, ref], refs=[ref],
                                        scope=dict(component=LOGBOOK_COMPONENT))) + b"\n")
        self.update_baseline(LOGBOOK_COMPONENT, LOGBOOK_FIXED)
        corrected = self.head
        run, = dreamon_run.command(self.store, ["run", self.area])["iterations"]
        packet, = run["pending_assignments"]
        binding = {key: packet[key] for key in ("assignment_version", "assignment", "revision", "receipt")}
        quotation = dict(source=LOGBOOK_COMPONENT + ":7", quote="stored, wrong = storable(event)")
        dreamon_assistance.receive(self.store, dict(
            binding, outcome="answer", source=LOGBOOK_COMPONENT, text="The current append adds the diagnostic.",
            fields=dict(first_cause=dict(quotation, value=dict(
                step="selection", text="Append previously relied on the storable diagnostics for every outcome."))),
            already_corrected=dict(quotation, commit=corrected, test=LOGBOOK_CHECKS["failure"])))
        with patch.object(self.improve, "run_tests", wraps=self.improve.run_tests) as trial:
            result = dreamon_run.command(self.store, ["run", "--helpers", "0", self.area])
        self.assertEqual(result["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), corrected)
        self.assertGreaterEqual(trial.call_count, 1)
        if "test sandbox is not available" not in json.dumps(result):
            proof, = result["already_corrected"]
            self.assertEqual((proof["commit"], proof["test"]), (corrected, LOGBOOK_CHECKS["failure"]))

    def test_comparison_requires_exact_commit_and_parent_for_an_earlier_correction(self):
        row, ident, patch_path, records, findings = self.comparison_fixture("earlier")
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "run_tests", wraps=self.improve.run_tests) as trial:
            blocked = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
            trial.assert_not_called()
            deferred, = blocked["deferred"]
            self.assertEqual(deferred["finding"], row["id"])
            self.assertEqual(deferred["comparison"]["assignment"], ident)
            self.assertEqual(deferred["comparison"]["commit"], self.head)
            self.assertFalse(patch_path.exists())
            for path, contents in records:
                path.write_bytes(contents + b"\n")
            restored = dreamon_run.command(self.store, ["run", "--resume", blocked["batch_id"], "--helpers", "0"])
        self.assertGreaterEqual(trial.call_count, 1)
        self.assertEqual(restored["fixes"], [])
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
        if "test sandbox is not available" not in json.dumps(restored):
            proof, = restored["already_corrected"]
            self.assertEqual((proof["commit"], proof["test"]), (self.head, LOGBOOK_CHECKS["failure"]))

    def test_comparison_wait_does_not_hold_a_disjoint_earlier_commit(self):
        _, _, _, _, findings = self.comparison_fixture("earlier", disjoint=True)
        selectors = self.comparison_selection(findings)
        with patch.object(self.improve, "run_tests", wraps=self.improve.run_tests) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        trial.assert_not_called()
        self.assertIn("the named commit changes no file that the finding names", result["missing"])
        self.assertNotIn("comparison_evidence_required", result["stops"])
        self.assertEqual(result["stops"].get("justified_no_action"), 1)

    def test_comparison_loss_after_earlier_replay_preserves_both_test_results(self):
        row, ident, _, records, findings = self.comparison_fixture("earlier")
        for path, contents in records:
            path.write_bytes(contents + b"\n")
        selectors = self.comparison_selection(findings)
        source, contents = records[0]
        run_tests = self.improve.run_tests
        replayed = []

        def lose_comparison(tree, ids, output, *args, **kwargs):
            proof = run_tests(tree, ids, output, *args, **kwargs)
            replayed.append(proof)
            if len(replayed) == 2:
                source.unlink()
            return proof

        with patch.object(self.improve, "run_tests", side_effect=lose_comparison) as trial:
            result = dreamon_run.command(self.store, ["run", *selectors, "--helpers", "0", self.area])
        if "test sandbox is not available" in json.dumps(result):
            self.skipTest("test sandbox is not available")
        self.assertEqual(trial.call_count, 2)
        self.assertFalse(result.get("already_corrected"))
        deferred, = result["deferred"]
        self.assertEqual(deferred["finding"], row["id"])
        self.assertEqual(deferred["comparison"]["assignment"], ident)
        self.assertEqual(deferred["comparison"]["proof"]["completed"], dict(before="failure", after="passed"))
        self.assertEqual(result["stops"].get("justified_no_action"), 1)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

        source.write_bytes(contents + b"\n")
        with patch.object(self.improve, "run_tests", wraps=run_tests) as trial:
            resumed = dreamon_run.command(self.store, ["run", "--resume", result["batch_id"], "--helpers", "0"])
        trial.assert_not_called()
        proof, = resumed["already_corrected"]
        self.assertEqual((proof["commit"], proof["test"]), (self.head, LOGBOOK_CHECKS["failure"]))
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)

    def test_changed_worker_patch_cannot_create_a_draft(self):
        started = self.worker_patch()
        ident = started["pending_assignments"][0]["assignment"]
        (self.root / "tmp" / (ident + ".patch")).write_text(engine_fixture.TEST_PATCH)
        resumed, = dreamon_run.command(self.store, ["run", "--fixes", "0", self.area])["iterations"]
        self.assertEqual(resumed["correction"]["status"], "REFUSED")
        self.assertIn("patch changed", resumed["correction"]["reason"])
        folder = self.root / dreamon.loop_folder(self.store, self.area)
        self.assertFalse(list(folder.rglob("P-*.json")))
        self.unchanged()

    def test_worker_patch_reaches_manual_draft_without_a_grant(self):
        started = self.worker_patch()
        resumed, = dreamon_run.command(self.store, ["run", "--fixes", "0", self.area])["iterations"]
        self.assertEqual(resumed["id"], started["id"])
        draft = resumed["correction"]
        self.assertEqual(draft["status"], "DRAFT")
        self.assertEqual(draft["authority"], "NONE")
        self.assertEqual(draft["files"], ["harness/torque.py"])
        self.assertEqual((self.root / draft["proposal"]).with_suffix(".patch").read_text(), engine_fixture.CODE_PATCH)
        self.assertFalse(dreamon_effect._scoped_authority(self.store, resumed["id"]).exists())
        self.unchanged()

    def test_project_draft_preserves_absent_knowledge_base(self):
        self.project_finding()
        run, draft = self.scoped_draft()
        reply = dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: False)
        self.assertEqual(reply["status"], "CANCELLED")
        path = self.root / draft
        candidate = json.loads(path.read_bytes())
        candidate["finding_keys"][0]["kb"] = "another"
        path.write_text(json.dumps(candidate))
        with self.assertRaisesRegex(ValueError, "finding key differs"):
            dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: self.fail("wrong scope"))

    def test_scoped_grant_checks_stale_policy_before_effect(self):
        run, draft = self.scoped_draft()
        confirmed = dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: True)
        self.assertEqual(confirmed["iteration"], run["id"])
        dreamon_run.command(self.store, ["on", "assist-fix", self.area])
        result = dreamon_run.command(self.store, ["run", self.area])
        self.assertIn("policy differs", json.dumps(result))
        self.assertFalse(result["iterations"][0]["readiness_stop"])
        self.unchanged()

    def test_scoped_grant_reuses_same_runner_and_applies_one_proven_change(self):
        run, draft = self.scoped_draft()
        reply = dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: True)
        self.assertEqual(reply["iteration"], run["id"])
        with patch.object(self, "fail", wraps=self.fail) as fail:
            duplicate = dreamon_run.command(self.store, ["authorize", draft], confirm=lambda _: fail("asked twice"))
        self.assertTrue(duplicate["original_grant"])
        result = dreamon_run.command(self.store, ["run", self.area])
        reports = json.dumps(result)
        if "test sandbox is not available" in reports:
            self.unchanged()
            self.skipTest("test sandbox is not available")
        self.assertEqual(result["iterations"][0]["id"], run["id"])
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)
        self.assertEqual(self.git("show", "HEAD:harness/torque.py"), engine_fixture.FIXED.rstrip())

    def test_receipt_probe_preserves_missing_and_unreadable_inputs(self):
        folder = self.store.base / "dreamon-effects"
        for row in (self.row, {}, dict(self.row, area="memory")):
            self.assertFalse(dreamon_effect.interrupted(self.store, row))
        self.assertFalse(folder.exists())
        self.store.base.mkdir(mode=0o700, exist_ok=True)
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        for marker in (None, [], {"status": "other"}):
            with self.subTest(marker=marker):
                save(path, encode(marker))
                self.assertTrue(dreamon_effect.interrupted(self.store, self.row))
                self.assertFalse(dreamon_effect.interrupted(self.store, dict(self.row, item="independent")))
                self.assertIn("invalid DreamOn effect receipt", self.effect()["cause"])
                self.assertEqual(marker, json.loads(path.read_bytes()))
        self.unchanged()

    def test_refuse_substitution_after_clean_interruption(self):
        grant = self.give()
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        save(path, encode(dict(status="applying", head=self.head, grant=grant, verification={})))
        for replacement in (dict(proposal="another.json"), dict(checks=CHECKS | {"caller": "test_x.X.test_y"}),
                            dict(patch_sha256="0" * 64)):
            with self.subTest(replacement=replacement):
                self.give(**replacement)
                self.assertIn("changes the interrupted correction", self.effect()["cause"])
                self.assertEqual(grant, json.loads(path.read_bytes())["grant"])
        self.unchanged()
        self.give()
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual(result["status"], "applied", result)
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.head)

    def test_caller_requires_a_distinct_test_method(self):
        for caller in ("tests." + CHECKS["failure"], "test_torque.TorqueTest", "tests.test_torque.TorqueTest"):
            with self.subTest(caller=caller):
                self.give(checks=CHECKS | {"caller": caller})
                self.assertIn("unittest methods", self.effect()["cause"])
        self.unchanged()

    def test_completed_receipt_requires_scope_checks_and_commit(self):
        self.give()
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual(result["status"], "applied", result)
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        original = json.loads(path.read_bytes())
        self.authority.unlink()
        for change in (dict(project="different"), dict(scope={"discipline": "electrical"}),
                       dict(verification=None), dict(verification=original["verification"] | {"after": {}}),
                       dict(result=result | {"commit": self.head}), dict(reservation="different"),
                       dict(identity="different")):
            with self.subTest(change=list(change)):
                save(path, encode(original | change))
                self.assertEqual("refused", self.effect()["status"])
                self.assertEqual(result["commit"], self.git("rev-parse", "HEAD"))
        save(path, encode(original))
        self.assertEqual(result, self.effect())
        self.git("commit", "--allow-empty", "-qm", "Independent work")
        self.assertEqual(result, self.effect())
        self.assertEqual(result["commit"], self.git("rev-parse", "HEAD^"))

    def test_wrong_direct_child_with_expected_subject_and_files_refuses(self):
        self.give()
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual(result["status"], "applied", result)
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        private = json.loads(path.read_bytes())
        message = self.git("show", "-s", "--format=%B", result["commit"])
        self.git("checkout", "--detach", self.head)
        self.update_baseline("harness/torque.py", engine_fixture.FIXED + "# different content\n")
        self.git("commit", "--amend", "-qm", message)
        wrong = self.git("rev-parse", "HEAD")
        save(path, encode(private | {"result": result | {"commit": wrong}}))
        self.assertIn("tree differs", self.effect()["cause"])
        self.assertEqual(self.git("rev-parse", "HEAD"), wrong)
        save(path, encode(private))
        self.assertIn("current history", self.effect()["cause"])

    def test_valid_local_grant_cannot_promote_a_transfer_or_research(self):
        from kb.dreamon_analysis import propose
        self.give_runner_grant()
        path = self.out / "investigations" / (self.row["id"] + ".json")
        original = json.loads(path.read_bytes())
        for fields in ({"source_scope": original["scope"], "evidence": ["source"]},
                       {"source_scope": original["scope"] | {"discipline": "thermal"}, "evidence": ["source"]},
                       {"source_scope": original["scope"]}, {}):
            with self.subTest(fields=fields):
                path.write_bytes(encode(original | dict(transfer=fields)))
                self.row = propose([self.current_row("torque-limit")])[0]
                self.give()
                self.assertIn("scoped investigation", self.effect()["cause"])
        for action in ("CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "NO_ACTION"):
            original["investigation"]["remedy"]["action"] = action
            path.write_bytes(encode(original))
            self.row = self.current_row("torque-limit")
            self.give()
            self.assertIn("scoped investigation", self.effect()["cause"])
            self.row = propose([self.row])[0]
            self.assertIn("scoped investigation", self.effect()["cause"])
        self.unchanged()

    def test_missing_expired_and_automatic_grants_refuse_independently(self):
        self.assertIn("is absent", self.effect()["cause"])
        self.give(expires_at="2000-01-01T00:00:00Z")
        self.assertIn("expired", self.effect()["cause"])
        self.give()
        self.assertIn("does not authorize automatic", self.effect(automatic=True)["cause"])
        self.give(automatic=True)
        self.assertIn("settings disable automatic", self.effect(automatic=True)["cause"])
        self.unchanged()

    def test_grant_rejects_stale_head_policy_and_revision(self):
        for fields, reason in [
            (dict(head="unavailable"), "HEAD differs"),
            (dict(policy="unavailable"), "policy differs"),
            (dict(revision="earlier"), "finding item and revision"),
        ]:
            with self.subTest(fields=fields):
                self.give(**fields)
                self.assertIn(reason, self.effect()["cause"])
        self.unchanged()

    def test_grant_rejects_changed_patch_and_proposal_and_unpinned_checks(self):
        for fields, reason in [
            (dict(proposal_sha256="0" * 64), "proposal content differs"),
            (dict(patch_sha256="0" * 64), "patch content differs"),
            (dict(checks=CHECKS | {"caller": CHECKS["failure"]}), "require distinct"),
        ]:
            with self.subTest(fields=fields):
                self.give(**fields)
                self.assertIn(reason, self.effect()["cause"])
        self.unchanged()

    def test_untrusted_file_and_lock(self):
        self.give()
        self.authority.chmod(0o644)
        self.assertIn("owner-private", self.effect()["cause"])
        real_authority = self.authority.with_suffix(".real")
        self.authority.rename(real_authority)
        self.authority.symlink_to(real_authority)
        self.assertEqual("refused", self.effect()["status"])
        self.assertIn("project lock", dreamon_effect.implement(self.store, self.row, None)["cause"])
        self.unchanged()

    def test_engine_applies_in_sandbox_reconciles_retry_and_keeps_unrelated_files(self):
        self.give()
        (self.root / "unrelated.txt").write_text("pending\n")
        result = self.effect()
        if "test sandbox is not available" in (result.get("cause") or ""):
            self.assertEqual(self.head, self.git("rev-parse", "HEAD"))
            self.skipTest(result["cause"])
        self.assertEqual("applied", result["status"], result)
        self.assertEqual(result["commit"], self.git("rev-parse", "HEAD"))
        self.assertEqual(engine_fixture.FIXED, (self.root / "harness/torque.py").read_text())
        self.assertEqual("?? unrelated.txt", self.git("status", "--porcelain"))
        self.authority.unlink()
        self.assertEqual(result, self.effect())
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["message"], self.git("show", "-s", "--format=%B", result["commit"]))
        save(path, encode(dict(saved, message=saved["message"] + "\n\nChecked-by: alternate")))
        refused = self.effect()
        self.assertEqual(refused["status"], "refused")
        self.assertIn("interrupted effect message was not issued", refused["cause"])
        self.assertEqual(result["commit"], self.git("rev-parse", "HEAD"))

    def marked_proposal(self, code, notes=None):
        """A correction of the code and, with notes, of the text of a person in a second file."""
        block = "# <!-- BEGIN HUMAN-ONLY -->\n# Text of a person\n# <!-- END HUMAN-ONLY -->\n"
        texts = {"harness/torque.py": code + block, "notes.md": "Notes\n" + block}
        for name, text in texts.items():
            self.update_baseline(name, text)
        change = [("harness/torque.py", texts["harness/torque.py"].replace("torque > 60", "torque >= 60"))]
        change += [("notes.md", texts["notes.md"].replace("person", "machine"))] if notes else []
        patch_text = "".join(engine_fixture.diff(name, texts[name], text) for name, text in change)
        keys = [{field: self.row[field] for field in ("item", "check", "kb")} | {"cause": "builder"}]
        shutil.rmtree(self.out / "iteration-1/proposals")
        self.proposal = self.improve.write_proposal(
            self.out / "iteration-1/proposals", 1, 1, dict(finding=keys, tests=list(CHECKS.values()), reason="Include the boundary",
                                                           cause="The comparison excludes the stated boundary.", evidence=["harness/torque.py"]),
            [name for name, _ in change], patch_text, {}, self.root, None, keys, replay=dict(patch_sha256=digest(patch_text.encode())))

    def test_the_line_about_the_parts_of_a_file_leaves_a_correction_applied(self):
        self.marked_proposal(engine_fixture.CODE)
        self.give()
        with patch.dict("os.environ"):      # DreamOn from a terminal of a person.
            for name in commit_service.AGENT_SIGNS:
                os.environ.pop(name, None)
            result = self.effect()
            self.assertFalse(commit_service.by_agent())
        self.verify_sandbox(result)
        self.assertEqual(result["status"], "applied", result)
        message = self.git("show", "-s", "--format=%B", result["commit"])
        self.assertTrue(message.endswith("\n\nharness/torque.py MODIFIED: SHARED, by an agent"), message)
        self.assertEqual(self.effect(), result)
        path = dreamon_effect._receipt_path(self.store, self.area, self.row)
        saved = json.loads(path.read_bytes())
        self.assertNotIn("MODIFIED", saved["message"])
        # An interrupted correction finds its commit again and ends no finished effect.
        save(path, encode({key: value for key, value in saved.items() if key not in ("result", "applied_at")} | {"status": "applying"}))
        self.assertIsNone(dreamon_effect._end_without_effect(self.store, path))
        self.assertTrue(path.is_file())
        self.assertEqual(self.effect()["commit"], result["commit"])
        save(path, encode(saved | {"message": saved["message"] + "\nAnother text"}))
        self.assertIn("message was not issued", self.effect()["cause"])

    def test_a_correction_keeps_its_commit_without_the_file_of_a_person(self):
        self.marked_proposal(engine_fixture.CODE, notes=True)
        self.give()
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual(result["status"], "applied", result)
        self.assertIn("left out of the commit", next(row["reason"] for row in result["warnings"] if row["file"] == "notes.md"))
        self.assertEqual(self.git("show", "--format=", "--name-only", result["commit"]), "harness/torque.py")
        self.assertIn("notes.md LEFT OUT: HUMAN, by an agent", self.git("show", "-s", "--format=%B", result["commit"]))
        self.assertIn("machine", (self.root / "notes.md").read_text())
        self.assertEqual(self.effect(), result)

    def test_exhausted_budget_refuses_before_sandbox_replay(self):
        self.give()
        with patch.object(self.improve, "trial_in_place") as trial:
            for options, resource in [
                ({"remaining_seconds": 0.0}, "seconds"),
                ({"resource_check": lambda: "peak_kib"}, "peak_kib"),
                ({"resource_check": lambda: "user_stop"}, "user_stop"),
            ]:
                with self.subTest(resource=resource):
                    result = self.effect(**options)
                    self.assertEqual(("refused", resource), (result["status"], result["resource"]))
            trial.assert_not_called()
        self.unchanged()

    def test_resource_exhausted_during_replay_blocks_commit(self):
        self.give()
        resource = None
        trial = self.improve.trial_in_place

        def measure_after_replay(*args, **options):
            nonlocal resource
            proof = trial(*args, **options)
            resource = "cpu_seconds"
            return proof

        with patch.object(self.improve, "trial_in_place", side_effect=measure_after_replay):
            result = self.effect(resource_check=lambda: resource)
        self.verify_sandbox(result)
        self.assertEqual(("refused", "cpu_seconds"), (result["status"], result["resource"]))
        self.unchanged()

    def test_two_sandbox_runs_share_the_remaining_elapsed_budget(self):
        self.give()
        sandbox = self.improve.loop_sandbox
        with patch.object(sandbox, "run", wraps=sandbox.run) as run:
            result = self.effect(remaining_seconds=30.0)
        self.verify_sandbox(result)
        self.assertEqual("applied", result["status"], result)
        first, second = [call.kwargs["timeout"] for call in run.call_args_list]
        self.assertTrue(0 < second < first <= 30.0, (first, second))

    def test_existing_trial_limit_caps_a_larger_remaining_budget(self):
        self.give()
        sandbox = self.improve.loop_sandbox
        with self.improve.child_context(limits={"trial": 10.0}), patch.object(sandbox, "run", wraps=sandbox.run) as run:
            result = self.effect(remaining_seconds=30.0)
        self.verify_sandbox(result)
        self.assertEqual("applied", result["status"], result)
        self.assertEqual([10.0, 10.0], [call.kwargs["timeout"] for call in run.call_args_list])

    def test_grant_revocation_after_sandbox_replay_prevents_effect(self):
        self.give()
        trial = self.improve.trial_in_place

        def revoke_after_replay(*args, **options):
            result = trial(*args, **options)
            self.authority.unlink()
            return result

        with patch.object(self.improve, "trial_in_place", side_effect=revoke_after_replay):
            result = self.effect()
        self.verify_sandbox(result)
        self.assertIn("is absent", result["cause"])
        self.unchanged()

    def test_changed_finding_during_replay_prevents_effect(self):
        self.give()
        trial = self.improve.trial_in_place
        findings = self.out / "findings.jsonl"

        def change_during_replay(*args, **options):
            result = trial(*args, **options)
            changed = self.lines()
            changed[self.row["item"]]["occurrences"] += 1
            findings.write_text("".join(json.dumps(value) + "\n" for value in changed.values()))
            return result

        with patch.object(self.improve, "trial_in_place", side_effect=change_during_replay):
            result = self.effect()
        self.verify_sandbox(result)
        self.assertIn("finding revision differs", result["cause"])
        self.unchanged()

    def test_clean_interruption_retries_the_existing_proposal(self):
        grant = self.give()
        receipt = dreamon_effect._receipt_path(self.store, self.area, self.row)
        save(receipt, encode(dict(status="applying", head=self.head, grant=grant, verification={})))
        self.proposal.with_suffix(".apply.json").write_text(json.dumps(dict(status="applying")))
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual("applied", result["status"], result)
        self.assertEqual(self.head, self.git("rev-parse", "HEAD^"))

    def test_recovered_commit_after_stopped_receipt_write(self):
        self.give()
        save_receipt = dreamon_effect.save

        def stop_after_commit(path, content):
            if json.loads(content).get("status") == "applied":
                raise OSError("fixture stopped after the commit")
            return save_receipt(path, content)

        with patch.object(dreamon_effect, "save", side_effect=stop_after_commit):
            result = self.effect()
        self.verify_sandbox(result)
        commit = self.git("rev-parse", "HEAD")
        self.assertNotEqual(self.head, commit)
        self.authority.unlink()
        def forbid_check():
            self.fail("receipt reconciliation requested a new effect budget")

        recovered = self.effect(resource_check=forbid_check, remaining_seconds=0.0)
        self.assertEqual(("applied", commit, True),
                         (recovered["status"], recovered["commit"], recovered["recovered"]), recovered)
        self.assertEqual(self.head, self.git("rev-parse", "HEAD^"))

    def give_runner_grant(self):
        folder = self.out / "investigations"
        folder.mkdir(parents=True, exist_ok=True)
        scope = dict(
            discipline="software", operation="compare a limit", units="N m",
            conditions={"torque": 60}, timing="one comparison", protocol_revision="fixture-1",
            requirement="accept the exact boundary", dependencies={"torque": self.head},
        )
        remedy = dict(
            baseline="The caller rejects 60 N m.",
            expected_gain="The caller accepts 60 N m.",
            implementation_cost="One comparison change.",
            verification_cost="Four unittest methods.",
            protected_behavior="Values below 60 N m stay rejected.",
            counterexample=CHECKS["counterexample"], independent_check=CHECKS["caller"],
            recovery="Check the original proposal receipt and commit.",
        )
        supplement = dict(
            finding_revision=self.row["finding_revision"], scope=scope,
            investigation=dict(
                checks={"knowledge": dict(result="FAIL", evidence=["harness/torque.py"])},
                remedy=remedy, alternatives=["Change the comparison in the existing caller."],
            ),
        )
        (folder / (self.row["id"] + ".json")).write_text(json.dumps(supplement) + "\n")
        self.row = self.current_row("torque-limit")
        self.give()

    def effect_record(self, result):
        identifiers = {run["id"] for run in result["iterations"]}
        with closing(dreamon_run.database(self.store, False)) as database:
            return next(
                row["receipt"] for run in dreamon_run.history(database)
                if run["id"] in identifiers for stage in reversed(run["stages"])
                if stage["stage"] == "implement" for row in stage["records"]
            )

    def test_runner_does_not_apply_without_completed_investigation(self):
        self.give()
        result = dreamon_run.command(self.store, ["run", "engine"])
        self.assertEqual(1, len(result["iterations"]), result)
        self.unchanged()
        self.assertNotIn("implement", result["iterations"][0]["stages"])
        with closing(dreamon_run.database(self.store, False)) as database:
            last = dreamon_run.history(database)[-1]
        self.assertTrue(last["readiness_stop"])
        self.assertIn("evidence_required", last["missing"])

    def test_runner_applies_a_reviewable_proposal(self):
        self.give_runner_grant()
        result = dreamon_run.command(self.store, ["run", "engine"])
        self.assertEqual(1, len(result["iterations"]), result)
        receipt = self.effect_record(result)
        self.verify_sandbox(receipt)
        self.assertEqual(("applied", self.git("rev-parse", "HEAD")), (receipt["status"], receipt["commit"]))
        self.assertEqual(self.head, self.git("rev-parse", "HEAD^"))

    def test_runner_recovers_an_interrupted_effect_with_closed_finding(self):
        self.give_runner_grant()
        save_receipt = dreamon_effect.save

        def stop_after_commit(path, content):
            if json.loads(content).get("status") == "applied":
                raise RuntimeError("fixture interrupted after the correction commit")
            return save_receipt(path, content)

        with patch.object(dreamon_effect, "save", side_effect=stop_after_commit):
            try:
                result = dreamon_run.command(self.store, ["run", "engine"])
            except RuntimeError as error:
                self.assertIn("interrupted", str(error))
            else:
                self.verify_sandbox(self.effect_record(result))
                self.fail("runner did not reach the simulated interruption")
        commit = self.git("rev-parse", "HEAD")
        self.assertNotEqual(self.head, commit)
        self.authority.unlink()
        result = dreamon_run.command(self.store, ["run", "engine"])
        self.assertEqual(1, len(result["iterations"]), result)
        receipt = self.effect_record(result)
        self.assertEqual(("applied", commit, True), (receipt["status"], receipt["commit"], receipt["recovered"]))
        self.assertEqual(commit, self.git("rev-parse", "HEAD"))

    def test_knowledge_uses_guarded_knowledge_apply(self):
        self.area = "knowledge"
        self.out = self.root / dreamon.loop_folder(self.store, self.area)
        self.update_baseline("kb/demo/torque.py", engine_fixture.CODE)
        source = (self.root / "tests/test_torque.py").read_text().replace("/ 'harness'", "/ 'kb' / 'demo'")
        self.update_baseline("tests/test_torque.py", source)
        self.out.mkdir(parents=True)
        finding = dict(item="boundary", check="content", kb="kb/demo", status="open", cause="builder")
        (self.out / "findings.jsonl").write_text(json.dumps(finding) + "\n")
        self.row = self.current_row("boundary")
        patch_text = engine_fixture.diff("kb/demo/torque.py", engine_fixture.CODE, engine_fixture.FIXED)
        self.proposal = self.write_proposal("kb/demo/torque.py", patch_text)
        self.give()
        result = self.effect()
        self.verify_sandbox(result)
        self.assertEqual("applied", result["status"], result)
        self.assertEqual(engine_fixture.FIXED, (self.root / "kb/demo/torque.py").read_text())


if __name__ == "__main__":
    unittest.main()

"""Source qualification for project-scoped recall over synthetic receipts."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import cli, operations, registry
from harness.planning import plan
from harness.state import Store, digest, reference_identity, store_reference
import test_phase1_retrieval as retrieval
from test_planning import case, route, stage


ROOT = Path(__file__).resolve().parents[1]
SECRET = "SYNTHETIC_PROTECTED_CONVERSATION"
SCOPE = dict(object="fixture", purpose="audit", stage="review", input_revision="A")


class RecallTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        state_environment = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"),
                                       HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"))
        state_environment.start()
        self.addCleanup(state_environment.stop)
        self.store = Store(self.project)
        self.journal = self.store.base / "state.json"

    def cli(self, *args, event=None, success=True):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), *args],
            cwd=self.project, input=json.dumps(event) if event else None,
            capture_output=True, text=True, timeout=15, check=False,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def write(self, state):
        self.store.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.journal.write_text(json.dumps(state), encoding="utf-8")
        self.journal.chmod(0o600)

    def job(self, ident, *, scope=None, status="VERIFIED", clock=10, session=None):
        path = self.project / (ident + ".json")
        path.write_text('{"value":1}', encoding="utf-8")
        request = dict(conditions=SCOPE if scope is None else scope, input={"value": 1},
                       output_path=path.name, conversation=SECRET)
        return dict(request_id=ident, operation="audit", request=request, status=status,
                    actor=self.store.actor, project=self.store.key, session=session, revision="method-A",
                    output_digest=digest(path.read_bytes()), input_digest=digest(request["input"]),
                    completed=clock, reasoning=SECRET)

    def seeded(self):
        state = self.store.empty()
        state["active"]["audit"] = "method-A"
        state["jobs"]["original"] = self.job("original")
        state["jobs"]["independent"] = self.job("independent")
        return state

    def task(self, ident="original", *options, success=True):
        return self.cli("status", ident, "--detail", "task", *options, success=success)

    @staticmethod
    def rows(task, kind):
        return {row["reference"]["id"]: row for row in task["references"] if row["reference"]["kind"] == kind}

    def test_task_control_reports_recorded_recovery_without_retry(self):
        blocked = self.job("blocked", status="BLOCKED")
        blocked["gap"] = "required source receipt unavailable"
        control = operations.task_control(self.store, self.store.empty(), blocked)
        self.assertEqual(control["action"], "identify the recorded missing observation or responsible decision")
        self.assertEqual(control["reason"], blocked["gap"])
        self.assertNotIn("command", control)

        failed = self.job("failed", status="FAILED")
        failed.update(stable_failure=True, gap="source revision changed",
                      recovery_reference=dict(id="failed", action="resume"))
        control = operations.task_control(self.store, self.store.empty(), failed)
        self.assertEqual(control["action"],
                         "change the recorded prerequisite, then prepare an explicitly authorized recheck")
        self.assertEqual(control["reason"], failed["gap"])
        self.assertNotIn("command", control)

        lookup = self.job("lookup", status="BLOCKED")
        lookup["evidence"] = {"required_evidence": [dict(
            id="drawing-revision", status="INCOMPLETE", reason="next catalogue page required",
            next_lookup=dict(tool="search_kbs", arguments=dict(query="private query", offset=100)),
        )]}
        control = operations.task_control(self.store, self.store.empty(), lookup)
        self.assertEqual(control["action"],
                         "continue the recorded incomplete evidence lookup through preparation")
        self.assertEqual(control["affected_input"], "drawing-revision")
        self.assertNotIn("private query", json.dumps(control))
        self.assertEqual(control["recovery_reference"], dict(
            request_id="lookup", field="evidence.required_evidence.next_lookup",
            evidence_id="drawing-revision"))

        diagnostic = operations.safe_failure(
            ValueError("cannot read /private/project/specs/limit.json"),
            operation="prepare", source="stdin")
        self.assertNotIn("/private/project", diagnostic["reason"])
        self.assertNotIn("SECRET", json.dumps(diagnostic))
        self.assertEqual(diagnostic["input_locator"], dict(operation="prepare", source="stdin"))
        self.assertEqual(operations.safe_failure(
            ValueError("execution authorization unavailable or withdrawn")) ["reason"],
            "execution authorization unavailable or withdrawn")

        rows = [
            (dict(id="claim", status="CONFLICT", provisions=[dict(pin=dict(kb="fixture", id="a", revision=1)),
                                                                  dict(pin=dict(kb="fixture", id="b", revision=2))]),
             "resolve the decision using both contradictory applicable claims"),
            (dict(id="claim", status="ABSENT"),
             "identify an applicable source or provision for the missing requirement"),
            (dict(id="claim", status="FAIL"),
             "correct or replace the incompatible provision before rechecking"),
            (dict(id="claim", status="UNKNOWN", attempts=[dict(sources=[dict(kb="fixture", availability="denied")])]),
             "identify the permission required for the affected source"),
            (dict(id="claim", status="UNKNOWN", attempts=[dict(sources=[dict(kb="fixture", availability="absent")])]),
             "identify the permitted source reference for the affected requirement"),
            (dict(id="claim", status="UNKNOWN", attempts=[dict(failure=dict(failure_code="source-revision-changed"))]),
             "recheck the affected source revision and restart only its invalid search"),
        ]
        for row, expected_action in rows:
            with self.subTest(status=row["status"], row=row):
                blocked = self.job("classified", status="BLOCKED")
                blocked["evidence"] = {"required_evidence": [row]}
                self.assertEqual(operations.recorded_task_control(blocked)["action"], expected_action)

        verified = self.job("verified", status="VERIFIED")
        observations = {}
        with patch.object(operations, "stage_next", return_value={"status": "READY"}) as stage_next:
            self.assertEqual(operations.task_control(self.store, {}, verified,
                                                     observations=observations), {"status": "READY"})
        self.assertIs(stage_next.call_args.kwargs["observations"], observations)

        pending = self.job("pending", status="PENDING")
        pending["stage_ref"] = dict(stage_id="review", authorization_event_id="auth-1")
        observations = {}
        with patch.object(operations, "resolve", return_value={}), \
                patch.object(operations, "stage_eligibility") as eligibility:
            operations.task_control(self.store, {}, pending, observations=observations)
        self.assertIs(eligibility.call_args.kwargs["observations"], observations)
        self.assertIs(eligibility.call_args.kwargs["current_job"], pending)

        active = self.job("claimed", status="CLAIMED")
        control = operations.recorded_task_control(active)
        self.assertIn("eng_sk cancel claimed", control["available_commands"])
        self.assertNotIn("command", control)

        compact = operations.compact_job(failed)
        self.assertEqual(compact["control"], operations.recorded_task_control(failed))

        independent = self.job("independent-issues", status="BLOCKED")
        independent["evidence"] = {"required_evidence": [
            dict(id="denied", status="UNKNOWN", attempts=[
                dict(failure=dict(failure_code="alias-access-denied"),
                     sources=[dict(kb="private-alias", availability="denied")])],
                     next_lookup=dict(tool="list_kbs", arguments=dict(query="private"))),
            dict(id="missing", status="ABSENT"),
            dict(id="conflict", status="CONFLICT", provisions=[
                dict(pin=dict(kb="fixture", id="left", revision=1)),
                dict(pin=dict(kb="fixture", id="right", revision=2)),
            ]),
        ]}
        control = operations.recorded_task_control(independent)
        self.assertEqual(control["action"], "identify the permission required for the affected source")
        self.assertEqual(control["affected_inputs"], ["denied", "missing", "conflict"])
        self.assertEqual(control["issues"][2]["claim_references"], [
            dict(kb="fixture", id="left", revision=1), dict(kb="fixture", id="right", revision=2),
        ])

        missing_registration = self.job("missing-registration", status="BLOCKED")
        missing_registration.update(gap="register or extend a reviewed helper before creating another",
                                    contract_gaps=dict(operation="audit", required=["source and applicability"]))
        control = operations.recorded_task_control(missing_registration)
        self.assertEqual(control["affected_input"], "audit")
        self.assertEqual(control["recovery_reference"]["field"], "contract_gaps")

        late_error = self.job("late-error", status="FAILED")
        late_error["gap"] = "cannot read /private/project/specs/limit.json"
        late_error["result"] = {"result": {"missing_evidence": [late_error["gap"]]}}
        compact = operations.compact_job(late_error)
        self.assertNotIn("/private/project", json.dumps(compact["missing_evidence"]))
        self.assertNotIn("/private/project", json.dumps(compact["control"]))

        supplied_control = dict(action="continue the existing request", reason="recorded only")
        reply = operations.prepare_recall_reply(
            dict(late_error, control=supplied_control), dict(references=[], diagnostics=[]))
        self.assertEqual(reply["control"], supplied_control)

    def test_check_reuses_policy_and_passes_job_to_stage_authority(self):
        policy = {"harness": True}
        request = {"input": {"value": 1}}
        job = dict(
            policy_revision="policy-r1", runner="local", operation="audit",
            request_id="prepared", input_digest=digest(request["input"]), request=request,
            revision="method-A", route="local-route",
        )
        snapshot = {"host": "host-A", "contract": {"role": "audit", "cad_reader": False}}
        observations = {}
        state = {"active": {"audit": "method-A"}}
        with patch.object(operations, "check_identity"), \
                patch.object(operations, "resolve", return_value=policy) as resolve, \
                patch.object(operations, "operation_policy", return_value="policy-r1"), \
                patch.object(operations, "stage_eligibility") as eligibility, \
                patch.object(operations, "output_authority"), \
                patch.object(registry, "snapshot_for", return_value=("method-A", snapshot)), \
                patch.object(registry, "host", return_value="host-A"), \
                patch.object(operations, "route", return_value="local-route"), \
                patch.object(operations.components, "require_reader"):
            self.assertIs(operations.check(self.store, state, job, observations=observations), snapshot)
        resolve.assert_called_once_with(self.store, state)
        self.assertIs(eligibility.call_args.kwargs["observations"], observations)
        self.assertIs(eligibility.call_args.kwargs["current_job"], job)

    def test_empty_snapshot_and_hook_are_read_only(self):
        self.assertFalse(self.store.base.exists())
        self.assertEqual(self.store.snapshot()["jobs"], {})
        self.assertEqual(operations.recall_projection(self.store, self.store.snapshot(), SCOPE)["references"], [])
        self.cli("status", "missing", "--detail", "task", success=False)
        self.assertFalse(self.store.base.exists())

    def test_legacy_status_session_and_compact_privacy(self):
        state = self.seeded()
        state["jobs"]["private"] = self.job("private", session="other-session")
        legacy = self.job("legacy")
        del legacy["output_digest"]
        state["jobs"]["legacy"] = legacy
        self.write(state)
        before = self.journal.read_bytes()
        self.assertEqual(self.cli("status", "original"), state["jobs"]["original"])
        self.cli("status", "private", success=False)
        self.cli("status", "private", "--detail", "task", success=False)
        task = self.task()
        self.assertEqual(task["scope"], SCOPE)
        rows = self.rows(task, "case-memory")
        self.assertEqual(set(rows), {"original", "independent", "legacy"})
        self.assertEqual(rows["legacy"]["eligibility"], "UNKNOWN")
        self.assertEqual(rows["original"]["eligibility"], "ELIGIBLE")
        self.assertEqual(rows["original"]["authority"], "NONE")
        self.assertNotIn(SECRET, json.dumps(task))
        self.assertEqual(self.journal.read_bytes(), before)
        self.assertFalse((self.store.base / "state.lock").exists())

    def test_repaired_request_keeps_its_failed_attempt(self):
        state = self.seeded()
        repaired = self.job("repaired")
        operations.keep_failed_attempt(dict_job := dict(repaired, status="FAILED", gap=SECRET), "oserror")
        repaired["failed_attempts"] = dict_job["failed_attempts"]
        state["jobs"]["repaired"] = repaired
        self.write(state)
        task = self.task()
        failures = self.rows(task, "failure")
        self.assertEqual(set(failures), {"repaired"})
        self.assertEqual((failures["repaired"]["failed_status"], failures["repaired"]["status"],
                          failures["repaired"]["failure_code"]), ("FAILED", "VERIFIED", "oserror"))
        self.assertIn("repaired", self.rows(task, "case-memory"))
        self.assertNotIn(SECRET, json.dumps(task))

    def test_task_recall_lists_the_applicable_project_decision_rules(self):
        self.write(self.seeded())

        def approve(ident, session=None, **changes):
            rule = dict(project=self.store.key, domain="engineering", operation="audit", field="result." + ident,
                        purpose="audit", conditions={"object": "fixture"}, exclusions=[], source_priority=["original"],
                        continuation_limit="draft", revision=1, expiry=4102444800, rationale=SECRET, owner="operator")
            rule.update(changes)
            operations.record_conflict_decision(
                Store(self.project, session), dict(event_id="approve-" + ident, action="rule_approve",
                                                   rule_id=ident, rule=rule))
            return rule

        rule = approve("current")
        approve("shared", session="other-session")
        approve("expired", expiry=1)
        approve("other-condition", conditions={"object": "other"})
        approve("excluded", exclusions=[{"stage": "review"}])
        approve("other-operation", operation="measure")
        withdrawn = approve("withdrawn")
        operations.record_conflict_decision(self.store, dict(
            event_id="withdraw", action="rule_withdraw", rule_id="withdrawn", rule=withdrawn, target_rule_revision=1))
        approve("left", field="result.pair")
        approve("right", field="result.pair")
        with self.store.transaction() as state:
            state["decision_rules"]["other-actor"] = [
                dict(state["decision_rules"]["current"][0], actor="other-actor", event_id="other-actor")]
            state["decision_rules"]["other-actor"][0]["rule"] = dict(rule, field="result.other-actor")

        task = self.task()
        rows = self.rows(task, "decision-rule")
        # A project rule governs each session of the project. It stays out for another actor.
        self.assertEqual(set(rows), {"current", "shared", "left", "right"})
        row = rows["current"]
        self.assertEqual(row["reference"]["revision"], 1)
        self.assertEqual(row["reference"]["digest"], digest(self.store.snapshot()["decision_rules"]["current"][0]))
        self.assertEqual(row["expiry"], rule["expiry"])
        self.assertEqual(row["rule_scope"], {key: rule[key] for key in (
            "domain", "operation", "field", "purpose", "conditions", "exclusions")})
        self.assertEqual((row["eligibility"], row["authority"]), ("ELIGIBLE", "NONE"))
        self.assertEqual({rows[key]["eligibility"] for key in ("left", "right")}, {"UNKNOWN"})
        self.assertNotIn(SECRET, json.dumps(task))
        self.cli("status", "original", "--detail", "task", "--session", "other-session", success=False)
        reference = row["reference"]
        found = self.task("original", "--reference", "decision-rule", "current", "1", reference["digest"])
        self.assertEqual(found["status"], "FOUND")

    def test_functional_context_scopes_recall_without_changing_legacy_scope(self):
        legacy = operations.recall_scope({"object": "fixture"}, purpose="audit")
        self.assertEqual(set(legacy), {"object", "purpose", "stage", "input_revision"})
        state = self.seeded()
        state.setdefault("decision_routes", {})
        for ident, function, interface in (("base", "support", "base-seat"),
                                           ("roof", "carry", "top-seat")):
            job = self.job(ident, scope=dict(SCOPE))
            job["request"]["conditions"].update(function=function, interface=interface,
                                                 occurrence="line-A")
            job["request"]["input"]["function"] = function
            state["jobs"][ident] = job
        query = self.job("selected", scope=dict(SCOPE))
        query["request"]["conditions"].update(function="support", interface="base-seat",
                                                occurrence="line-A")
        projected = operations.recall_projection(
            self.store, state, operations.job_recall_scope(query), current_request=query["request"])
        memories = {row["reference"]["id"]: row for row in projected["references"]
                    if row["reference"]["kind"] == "case-memory"}
        self.assertEqual(set(memories), {"base"})
        self.assertEqual(memories["base"]["scope"]["purpose"], "audit")
        self.assertEqual(memories["base"]["scope"]["function"], "support")

    def test_scope_and_artifact_independent_recovery(self):
        state = self.seeded()
        for key in SCOPE:
            other_scope = dict(SCOPE, **{key: "different"})
            state["jobs"][key] = self.job(key, scope=other_scope)
        other = self.root / "other-project"
        other.mkdir()
        foreign = Store(other)
        state["jobs"]["foreign"] = dict(self.job("foreign"), project=foreign.key)
        self.write(state)
        before = self.journal.read_bytes()
        original_path = self.project / "original.json"
        original_bytes = original_path.read_bytes()
        for replacement, expected in ((None, "UNKNOWN"), (b"different", "STALE"),
                                      (original_bytes, "ELIGIBLE")):
            if replacement is None:
                original_path.unlink()
            else:
                original_path.write_bytes(replacement)
            rows = self.rows(self.task(), "case-memory")
            self.assertEqual(set(rows), {"original", "independent"})
            self.assertEqual(rows["original"]["eligibility"], expected)
            self.assertEqual(rows["independent"]["eligibility"], "ELIGIBLE")
        self.assertEqual(self.journal.read_bytes(), before)

    def test_delta_expansion_and_optional_namespace(self):
        state = self.seeded()
        self.write(state)
        first = self.task()
        cursor = first["receipt_revision"]
        self.assertEqual(self.task("original", "--since", cursor)["change_status"], "NO_CHANGES")
        state["jobs"]["failed"] = self.job("failed", status="FAILED", clock=20)
        state["jobs"]["unrelated"] = self.job("unrelated", scope=dict(SCOPE, stage="other"), clock=30)
        state["phase1"] = {"version": 999}
        self.write(state)
        before = self.journal.read_bytes()
        changed = self.task("original", "--since", cursor)
        self.assertEqual(changed["change_status"], "CHANGED")
        self.assertEqual(set(self.rows(changed, "failure")), {"failed"})
        self.assertNotIn("unrelated", json.dumps(changed))
        self.assertTrue(changed["diagnostics"])
        self.assertEqual(self.task("original", "--since", "forged")["change_status"], "UNKNOWN")
        row = self.rows(first, "case-memory")["independent"]
        reference = row["reference"]
        args = ["--reference", reference["kind"], reference["id"], str(reference["revision"]), reference["digest"]]
        self.assertEqual(self.task("original", *args)["record"], row)
        self.assertEqual(self.task("original", *args[:-1], "0" * 64, success=False)["status"], "UNKNOWN")
        self.assertNotIn(SECRET, json.dumps(changed))
        self.assertEqual(self.journal.read_bytes(), before)

    def test_hook_revalidates_current_local_receipt_and_keeps_context(self):
        prompt = "Review the mechanical design of the fixture."
        selected = operations.classify_prompt(prompt)
        scope = dict(SCOPE, object=selected["subject"], purpose=selected["operation"])
        state = self.store.empty()
        state["active"]["audit"] = "method-A"
        original = self.job("original", scope=scope)
        state["jobs"]["original"] = original
        self.write(state)
        before = self.journal.read_bytes()
        event = dict(hook_event_name="UserPromptSubmit", prompt=prompt)
        with patch.object(self.store, "snapshot", wraps=self.store.snapshot) as snapshot:
            cli.prompt_hook(self.store, event)
        self.assertEqual(snapshot.call_count, 1)
        current = dict(request_id="original", project=self.store.key, receipt_digest=digest(original))

        def hook(selector):
            event = dict(hook_event_name="UserPromptSubmit", prompt=prompt,
                         task_context={"current_task": selector})
            reply = self.cli("hook", event=event)
            self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
            self.assertNotIn(SECRET, json.dumps(reply))
            guidance = reply["hookSpecificOutput"]["additionalContext"]
            return json.loads(guidance.rsplit("Routing decision: ", 1)[1])

        for selector, expected in ((None, "UNKNOWN"), (current, "ELIGIBLE"),
                                   (dict(current, project="forged"), "UNKNOWN"),
                                   (dict(current, receipt_digest="forged"), "UNKNOWN")):
            with self.subTest(selector=selector):
                route = hook(selector)
                self.assertEqual(route["owner_profile"], selected["owner_profile"])
                self.assertTrue(route["skill_references"])
                refs = [row for row in route["recall"] if row["reference"]["kind"] == "case-memory"]
                self.assertEqual(len(refs), 1)
                self.assertEqual(refs[0]["eligibility"], expected)
        self.assertEqual(self.journal.read_bytes(), before)
        self.assertFalse((self.store.base / "state.lock").exists())

    def test_standalone_choice_is_recalled_and_stop_marks_it_stale(self):
        prompt = "Review the mechanical design of the fixture."
        selected = operations.classify_prompt(prompt)
        scope = selected["subject"]
        definition = case([route("review", "procedure", "Clearance finding",
                                 [stage("review", "Check provision", "Clearance finding")], scope=scope)])
        definition["purpose"] = selected["operation"]
        (self.project / "case.json").write_text(json.dumps(definition), encoding="utf-8")
        config = self.project / ".engineering-skills"
        config.mkdir()
        (config / "policy.json").write_text(json.dumps(dict(stage_control=dict(
            project="fixture", operator_uid=os.getuid(), journal=str(self.store.base),
            governed_operations={}, versions_path="versions.json", reviewer_records={},
        ))), encoding="utf-8")
        (self.project / "versions.json").write_text("{}", encoding="utf-8")
        for path in (config / "policy.json", self.project / "case.json", self.project / "versions.json"):
            path.chmod(0o600)
        planned = plan(definition)
        identity = dict(project="fixture", route_id="review", route_revision=1,
                        artifact_revision="R1", stage_id="review", scope=scope)
        choice = dict(identity, disposition="choose", event_id="choice-1", case="case.json",
                      plan_digest=planned["digest"], route_digest=planned["alternatives"][0]["digest"])
        self.cli("decide", event=choice)

        def recalled_decision():
            reply = self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=prompt))
            guidance = reply["hookSpecificOutput"]["additionalContext"]
            routing = json.loads(guidance.rsplit("Routing decision: ", 1)[1])
            decisions = [row for row in routing["recall"] if row["reference"]["kind"] == "decision"]
            self.assertTrue(decisions)
            return decisions[0]

        before = self.journal.read_bytes()
        self.assertEqual(recalled_decision()["eligibility"], "UNKNOWN")
        self.assertEqual(self.journal.read_bytes(), before)
        self.cli("decide", event=dict(identity, disposition="stop", event_id="stop-1"))
        self.assertEqual(recalled_decision()["eligibility"], "STALE")

    def test_prepare_reads_current_recall_without_status(self):
        scope = dict(SCOPE, purpose="status")
        contract = dict(operation="status", role="mechanical-engineer", term="fixture", conditions=scope)
        snapshot = dict(contract=contract, host=registry.host())
        revision = digest(snapshot)
        state = self.store.empty()
        state["active"]["status"] = revision
        state["stages"][revision] = snapshot
        for ident in ("original", "independent"):
            state["jobs"][ident] = dict(self.job(ident, scope=scope), operation="status", revision=revision)
        self.write(state)
        (self.project / "original.json").write_text("changed", encoding="utf-8")
        request = dict(request_id="new", conditions=scope, input={"value": 1})
        prepared = self.cli("prepare", "status", event=request)
        self.assertEqual(prepared["status"], "PENDING")
        rows = self.rows(prepared["recall"], "case-memory")
        self.assertEqual({key: row["eligibility"] for key, row in rows.items()},
                         {"original": "STALE", "independent": "ELIGIBLE"})
        self.assertNotIn(SECRET, json.dumps(prepared))
        snapshot_after = self.store.snapshot()
        self.assertEqual({key: snapshot_after["jobs"][key] for key in state["jobs"]}, state["jobs"])
        self.assertEqual(snapshot_after["jobs"]["new"]["status"], "PENDING")
        self.assertTrue((self.store.base / "state.lock").is_file())

    def test_changed_pointer_withholds_affected_result(self):
        state = self.seeded()
        self.write(state)
        original = state["jobs"]["original"]
        ref = reference_identity("case-memory", "original", original["revision"], original)
        with self.store.transaction() as journal:
            store_reference(self.store, journal, ref, original, SCOPE, "fixture-pointer")
            journal["jobs"]["original"]["reasoning"] = "different original"
        task = self.task()
        rows = self.rows(task, "case-memory")
        self.assertNotEqual(rows["original"]["eligibility"], "ELIGIBLE")
        self.assertEqual(rows["independent"]["eligibility"], "ELIGIBLE")

    def test_legacy_task_with_unknown_object_does_not_merge_other_objects(self):
        state = self.seeded()
        state["jobs"]["legacy"] = self.job("legacy", scope={key: value for key, value in SCOPE.items() if key != "object"})
        self.write(state)
        rows = self.rows(self.task("legacy"), "case-memory")
        self.assertNotIn("original", rows)
        self.assertNotIn("independent", rows)
        self.assertEqual(rows["legacy"]["eligibility"], "UNKNOWN")

    def test_private_log_permissions_and_read_only_projection(self):
        state = self.seeded()
        no_object = {key: value for key, value in SCOPE.items() if key != "object"}
        state["jobs"]["legacy"] = self.job("legacy", scope=no_object)
        self.write(state)
        log_dir = self.project / ".engineering-skills"
        log_dir.mkdir()
        authorized = log_dir / "approved.json"
        restricted = log_dir / "restricted.json"
        for path, mode in ((authorized, 0o600), (restricted, 0o644)):
            record = dict(id=path.stem, revision=1, time=10, failure_code="fixture-gap", reasoning=SECRET)
            path.write_text(json.dumps(record), encoding="utf-8")
            path.chmod(mode)
            with self.store.transaction() as journal:
                ref = reference_identity("private-log", path.stem, 1, record)
                store_reference(self.store, journal, ref, record, SCOPE, str(path.relative_to(self.project)))
        watched = (self.journal, authorized, restricted, self.project / "original.json")
        before = {path: path.read_bytes() for path in watched}
        task = self.task()
        rows = self.rows(task, "private-log")
        self.assertEqual(set(rows), {"approved"})
        self.assertEqual(rows["approved"]["failure_code"], "fixture-gap")
        self.assertTrue(task["diagnostics"])
        self.assertNotIn(SECRET, json.dumps(task))

        legacy = self.task("legacy")
        self.assertEqual(self.rows(legacy, "private-log"), {})
        self.assertEqual(legacy["diagnostics"], [])
        self.assertNotIn("fixture-gap", json.dumps(legacy))
        ref = rows["approved"]["reference"]
        expansion = ("--reference", ref["kind"], ref["id"], str(ref["revision"]), ref["digest"])
        self.assertEqual(self.task("legacy", *expansion, success=False)["status"], "UNKNOWN")
        self.assertEqual(self.task("original", *expansion)["record"], rows["approved"])

        restricted.chmod(0o600)
        recovered = self.task()
        self.assertEqual(set(self.rows(recovered, "private-log")), {"approved", "restricted"})
        self.assertEqual(recovered["diagnostics"], [])
        self.assertEqual(self.rows(self.task("legacy"), "private-log"), {})
        self.assertEqual({path: path.read_bytes() for path in watched}, before)

    def test_same_timestamp_bounds_and_order(self):
        state = self.seeded()
        state["jobs"]["undated"] = self.job("undated", clock=None)
        self.write(state)
        snapshot = self.store.snapshot()
        bounds = dict(date_from=10.0, date_to=10.0, revision_from="method-A", revision_to="method-A")
        first = operations.recall_projection(self.store, snapshot, SCOPE, bounds=bounds)
        snapshot["jobs"] = dict(reversed(list(snapshot["jobs"].items())))
        second = operations.recall_projection(self.store, snapshot, SCOPE, bounds=bounds)
        self.assertEqual(first, second)
        self.assertEqual(list(self.rows(first, "case-memory")), ["independent", "original"])
        unbounded = operations.recall_projection(self.store, snapshot, SCOPE)
        self.assertIsNone(self.rows(unbounded, "case-memory")["undated"]["recorded_at"])

    def test_i4_rechecks_exact_competing_priors_and_retains_independent(self):
        fixture = retrieval.Phase1Retrieval()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        path = fixture.evidence_fixture()
        specs = dict(comparison=fixture.item(exact_aliases=["conflict alias"], claim_field="statement_text"),
                     independent=fixture.item(record_id="exact"))
        priors = []
        for obligation, identifier in (("comparison", "conflict-a"), ("comparison", "conflict-b"),
                                       ("independent", "exact")):
            initial, _ = fixture.measured_evidence(
                "recall-fixture", {obligation: fixture.item(record_id=identifier, claim_field="statement_text")},
            )
            self.assertEqual(initial["evidence_status"], "PASS")
            recorded = list(operations.prior_evidence({"evidence": initial}))
            self.assertEqual(len(recorded), 1)
            priors.append(recorded[0])
        before = fixture.state()
        active = [dict(row, eligibility="ELIGIBLE") for row in priors]
        duplicate = dict(priors[-1], content_sha256="0" * 64)
        active.extend((dict(priors[-1], eligibility="ELIGIBLE"),
                       dict(duplicate, eligibility="ELIGIBLE")))
        result, calls = fixture.measured_evidence("recall-fixture", specs, extras={"prior_evidence": active})
        self.assertEqual(result["evidence_status"], "CONFLICT")
        rows = {row["id"]: row for row in result["required_evidence"]}
        self.assertEqual(rows["independent"]["status"], "PASS")
        self.assertEqual({row["pin"]["id"] for row in rows["comparison"]["provisions"]},
                         {"conflict-a", "conflict-b"})
        self.assertEqual([tool for tool, _, _ in calls].count("statement_source"), 3)
        self.assertEqual(len(rows["independent"]["provisions"]), 1)
        self.assertEqual(rows["independent"]["attempts"][0]["method"], "verified-prior-exact")
        self.assertNotIn("search_kbs", [tool for tool, _, _ in calls])
        self.assertEqual(fixture.state(), before)
        wrong = [dict(row, pin=dict(row["pin"], locator="forged")) for row in active]
        recovered, calls = fixture.measured_evidence("recall-fixture", specs, extras={"prior_evidence": wrong})
        self.assertEqual(recovered["evidence_status"], "CONFLICT")
        self.assertIn("search_kbs", [tool for tool, _, _ in calls])
        self.assertEqual(fixture.state(), before)
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE source_statement SET statement_text='changed provision' WHERE statement_id='exact'")
            db.commit()
        changed, calls = fixture.measured_evidence("recall-fixture", specs, extras={"prior_evidence": active})
        independent = next(row for row in changed["required_evidence"] if row["id"] == "independent")
        self.assertNotEqual(independent["attempts"][0]["method"], "verified-prior-exact")

    def test_atomic_optional_reference_retry_and_conflict(self):
        state = self.seeded()
        self.write(state)
        original = state["jobs"]["original"]
        ref = reference_identity("case-memory", "original", original["revision"], original)
        before = self.journal.read_bytes()
        with patch("harness.state.save", side_effect=OSError("synthetic interrupt")):
            with self.assertRaisesRegex(OSError, "synthetic interrupt"):
                with self.store.transaction() as journal:
                    store_reference(self.store, journal, ref, original, SCOPE, "fixture-pointer")
        self.assertEqual(self.journal.read_bytes(), before)
        for _ in range(2):
            with self.store.transaction() as journal:
                store_reference(self.store, journal, ref, original, SCOPE, "fixture-pointer")
        after = self.journal.read_bytes()
        changed = dict(original, completed=25)
        conflicting = reference_identity("case-memory", "original", original["revision"], changed)
        with self.assertRaisesRegex(ValueError, "identity conflict"):
            with self.store.transaction() as journal:
                store_reference(self.store, journal, conflicting, changed, SCOPE, "fixture-pointer")
        self.assertEqual(self.journal.read_bytes(), after)
        persisted = self.store.snapshot()
        self.assertEqual(persisted["version"], 1)
        self.assertEqual(persisted["jobs"], state["jobs"])
        self.assertEqual(len(persisted["phase1"]["references"]), 1)
        self.assertEqual(self.rows(self.task(), "case-memory")["original"]["provenance"],
                         ["jobs", "phase1.references"])


if __name__ == "__main__":
    unittest.main()

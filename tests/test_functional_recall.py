"""Source qualification for project-scoped recall over synthetic receipts."""

import contextlib
from contextlib import closing
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, disclosure, operations, registry
from harness.planning import plan
from harness.state import PassageMatch, RelatedObjects, Store, digest, object_match, reference_identity, store_reference
import test_functional_retrieval as retrieval
from test_planning import case, route, stage


ROOT = Path(__file__).resolve().parents[1]
SECRET = "SYNTHETIC_PROTECTED_CONVERSATION"
SCOPE = dict(object="fixture", purpose="audit", stage="review", input_revision="A")


class RecallProject(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        state_environment = patch.dict(os.environ, XDG_STATE_HOME=str(self.root / "state"),
                                       HOME=str(self.root), CODEX_HOME=str(self.root / ".codex"),
                                       XDG_CACHE_HOME=str(self.root / "cache"))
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

    def hook_without_continuation(self, event):
        with patch.object(disclosure, "_runtime", side_effect=OSError):
            return cli.invoke(self.store, SimpleNamespace(action="hook", hook_event=event))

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


class ShortRequestTests(RecallProject):
    def test_exact_unit_precedes_newer_case_alternative(self):
        for asked, other, full, wrong in (
            ("coil 5 mohm", "coil 5 Mohm", "milliohm", "megaohm"),
            ("bus 7 MW", "bus 7 mW", "megawatt", "milliwatt"),
            ("Fuse 5mA", "Fuse 5MA", "milliampere", "megaampere"),
            ("抵抗 mΩ", "抵抗 MΩ", "milliohm", "megaohm"),
        ):
            with self.subTest(asked=asked):
                state = self.store.snapshot()
                for clock, name in enumerate((asked, other), 1):
                    ident = f"sample-{clock}"
                    state["jobs"][ident] = self.job(ident, scope={"object": name}, clock=clock)
                related = operations.related_recall(self.store, state, asked)
                exact, alternative = [row for row in related["references"] if row["reference"]["kind"] == "case-memory"]
                self.assertEqual(exact["scope"]["object"], asked)
                self.assertIn(full, exact["match"]["reason"])
                for word in (full, wrong, "Possible unit interpretation"):
                    self.assertIn(word, alternative["match"]["reason"])
                for command in related["commands"][:-1]:
                    self.assertIn(asked, command)

    def test_aliases_retain_original_names_and_units(self):
        for name, alias in (("5 mohm", "5 mΩ"), ("7 MΩ", "7 Mohm"), ("45 μA", "45 uA")):
            with self.subTest(name=name):
                self.assertEqual(object_match(name, alias)["rank"], 0)
                self.assertIn("Unit interpretation", object_match(name, alias)["reason"])
        self.assertIsNone(object_match("5 mΩ", "7 mohm"))
        self.assertIsNone(object_match("7 Mohm", "7 mV"))
        self.assertGreaterEqual(object_match("5 mA", "6 mA")["rank"], 2)

    def test_unit_case_alone_cannot_activate_a_rule(self):
        from harness.policy import rule_applicability
        for request, stored in (("mohm", "Mohm"), ("1 Pa", "1 pA"), ("8 MB", "8 Mb"), ("6 pa", "6 Pa")):
            with self.subTest(request=request):
                given = dict(project="project", domain="circuit", operation="audit", purpose="review")
                rule = dict(given, conditions=dict(object=stored), exclusions=[])
                matches = RelatedObjects([request])
                self.assertGreaterEqual(matches[stored]["rank"], 2)
                self.assertTrue(rule_applicability(rule, given, {}, objects=matches, now=0))
                self.assertEqual(rule_applicability(rule, given, {}, objects=RelatedObjects([stored]), now=0), [])

    def test_project_pins_precede_recency_without_losing_changed_records(self):
        for change in ("input", "method", "artifact", "unavailable", "revision", "purpose", "stage"):
            with self.subTest(change=change):
                state = dict(self.store.snapshot(), **self.seeded())
                recent = state["jobs"]["independent"]
                recent["completed"] = 20
                if change == "input":
                    recent["request"]["input"] = {"value": 2}
                elif change == "method":
                    recent["revision"] = "B"
                elif change == "artifact":
                    recent["output_digest"] = digest(b"other")
                elif change == "unavailable":
                    recent["request"]["output_path"] = "absent"
                else:
                    recent["request"]["conditions"] = dict(SCOPE, **{"input_revision" if change == "revision" else change: "other"})
                related = operations.related_recall(self.store, state, "fixture", task="original")
                first, second = [row for row in related["references"] if row["reference"]["kind"] == "case-memory"]
                self.assertEqual((first["reference"]["id"], first["eligibility"]), ("original", "ELIGIBLE"))
                self.assertNotEqual(second["eligibility"], "ELIGIBLE")
                self.assertEqual(second["authority"], "NONE")

    def test_empty_or_unrelated_requests_disclose_no_history(self):
        state = dict(self.store.snapshot(), **self.seeded())
        for request in ("", "valve DP-76", "トルク", "réservoir"):
            with self.subTest(request=request):
                self.assertFalse(operations.related_recall(self.store, state, request)["references"])


class RecallTests(RecallProject):
    def test_scoped_goals_share_exact_artifact_reads_without_merging_goal_revisions(self):
        state = self.store.snapshot()
        state["active"]["audit"] = "method-A"
        state["jobs"]["valve"] = self.job("valve", scope=dict(SCOPE, object="Inlet valve"))
        state["jobs"]["anchor"] = self.job("anchor", scope=dict(SCOPE, object="Wall anchor A-12"))
        requests = (("Read inlet valve", "g1"), ("Review the inlet valve again", "g2"), ("Check wall anchor A-12", "g3"))
        routes = [(text, dict(mode="discussion", operation="audit", subject=text), {}) for text, _ in requests]
        goals = [dict(goal_id=ident, revision=digest(ident)) for _, ident in requests]
        with patch.object(operations, "project_file", wraps=operations.project_file) as read:
            evidence, gaps = operations.scoped_goal_evidence(self.store, state, goals, routes, None)
            observed = {row["reference"]["id"]: row for row in evidence
                        if row["reference"]["kind"] == "case-memory"}
        self.assertEqual(gaps, {})
        self.assertEqual({name: set(row["goals"]) for name, row in observed.items()}, {"valve": {"g1", "g2"}, "anchor": {"g3"}})
        self.assertEqual(observed["valve"]["goals"]["g2"]["revision"], digest("g2"))
        self.assertEqual(observed["valve"]["memory"], "episodic")
        self.assertEqual(sorted(call.args[1] for call in read.call_args_list), ["anchor.json", "valve.json"])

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
        snapshot = {"host": "host-A", "contract": {"role": "audit", "cad_reader": False, "conditions": {}}}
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
        self.assertEqual(self.cli("status", "original"),
                         dict(state["jobs"]["original"], level="through_stage", level_set_by=dict(by="default")))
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
            reply = self.hook_without_continuation(event)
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
                self.assertEqual(route["message_access"]["status"], "unavailable")
                refs = [row for row in route["recall"] if row["reference"]["kind"] == "case-memory"]
                self.assertEqual(len(refs), 1)
                self.assertEqual(refs[0]["eligibility"], expected)
        bounded = dict(event, task_context={"current_task": current},
                       host_capabilities={"context_bytes": operations.MAX_HOOK_BYTES})
        expected_sections = hook(current)["skill_references"]
        with patch.object(disclosure, "_volatile_root", return_value=self.root):
            reply = cli.invoke(self.store, SimpleNamespace(action="hook", hook_event=bounded))
            self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
            route = json.loads(reply["hookSpecificOutput"]["additionalContext"].rsplit("Routing decision: ", 1)[1])
            args = route["message_access"]["expand"]["arguments"]
            sections = disclosure.recall(self.store, self.store.snapshot(), **args, group="skill_references")
            self.assertEqual(sections["status"], "FOUND")
            self.assertEqual([row["value"] for row in sections["records"]], expected_sections)
            earlier = disclosure.recall(self.store, self.store.snapshot(), **args, group="recall")
            self.assertEqual(earlier["status"], "FOUND")
            memory, = [row["value"] for row in earlier["records"] if row["value"]["reference"]["kind"] == "case-memory"]
            self.assertEqual(memory["eligibility"], "ELIGIBLE")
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
        fixture = retrieval.RequiredEvidenceRetrievalTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        path = fixture.evidence_fixture()
        specs = dict(comparison=fixture.item(exact_aliases=["conflict alias"], claim_field="statement_text"),
                     independent=fixture.item(record_id="exact", claim_field="statement_text"))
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
        self.assertIn("search_kbs", [tool for tool, _, _ in calls])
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


class RelatedWorkTests(RecallProject):
    """Find earlier work by the object of a request through the hook and `eng_sk recall`."""

    TARIFF, ANCHOR, VALVE = "Tariff spreadsheet import", "Wall anchor A-12", "Inlet valve leakage"

    def open(self, *objects, **changes):
        state = self.store.empty()
        for number, name in enumerate(objects):
            job = self.job(f"task-{number}", scope={"object": name}, status="FAILED", clock=10 + number)
            job["gap"] = "limit has no source"
            state["jobs"][job["request_id"]] = dict(job, **changes)
        self.write(state)
        return state

    def ask(self, prompt, *, full=False, **event):
        native = dict(hook_event_name="UserPromptSubmit", prompt=prompt, **event)
        if full:
            reply = self.hook_without_continuation(native)
        else:
            native.setdefault("host_capabilities", {"context_bytes": operations.MAX_HOOK_BYTES})
            reply = self.cli("hook", event=native)
            self.assertLessEqual(operations.hook_size(reply), native["host_capabilities"]["context_bytes"])
        self.assertNotIn(SECRET, json.dumps(reply))
        text = reply.get("hookSpecificOutput", {}).get("additionalContext", "")
        for lead in ("Earlier work: ", "Routing decision: "):
            if lead in text:
                return json.JSONDecoder().raw_decode(text.split(lead, 1)[1])[0]
        return {}

    def found(self, prompt):
        return {row.get("task", row["reference"]["id"]) for row in self.ask(prompt, full=True).get("recall", ())}

    def pages(self, command):
        rows = []
        while command:
            page = self.cli(*shlex.split(command)[1:])
            self.assertEqual(page["offset"], len(rows))
            rows += page["references"]
            command = page["next"]
        self.assertEqual(len(rows), page["total"])
        self.assertEqual(len({digest(row["reference"]) for row in rows}), len(rows))
        return rows

    def test_each_subject_is_found_in_other_words(self):
        self.open(self.TARIFF, self.ANCHOR, self.VALVE)
        before = self.journal.read_bytes()
        for expected, prompts in {
            "task-0": ("Tariff spreadsheet import", "Explain the software for the tarif spreadsheet import.",
                       "Why did importing the TARIFF spreadsheet fail? Do not touch the inlet valve leakage."),
            "task-1": ("Review the drawing of wall anchor a12.", "Is the anchor A12 safe again?",
                       "Plan the structural repair of WALL ANCHOR A-12."),
            "task-2": ("Check the mechanical clearance of the inlet valve, leakage is back.",
                       "Fix the inlet valve leakage.", "Look at the leaking inlet valves."),
        }.items():
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    self.assertEqual(self.found(prompt), {expected})
        self.assertEqual(self.journal.read_bytes(), before)
        self.assertFalse((self.store.base / "state.lock").exists())

    def test_the_reply_names_the_task_the_match_and_the_open_issue(self):
        self.open(self.TARIFF, self.ANCHOR)
        page = self.cli("recall", "tariff spreadsheet import")
        self.assertEqual((page["status"], page["total"], page["next"]), ("FOUND", 2, None))
        self.assertEqual(page["objects"], [dict(object=self.TARIFF, match="same object", tasks=1)])
        self.assertEqual(page["searched"], dict(tasks=2, without_object=0))
        for row in page["references"]:
            self.assertEqual((row["task"], row["scope"]["object"], row["authority"], row["eligibility"]),
                             ("task-0", self.TARIFF, "NONE", "UNKNOWN"))
            self.assertEqual(row["unresolved"]["reason"], "limit has no source")
            self.assertEqual(row["reference"]["digest"], digest(self.store.snapshot()["jobs"]["task-0"]))
        self.assertNotIn(SECRET, json.dumps(page))

    def test_an_object_in_the_request_input_is_found(self):
        state = self.open(self.VALVE)
        state["jobs"]["task-0"]["request"].update(conditions={}, input={"object": self.VALVE})
        self.write(state)
        self.assertEqual(self.found("Audit the inlet valve leakage."), {"task-0"})

    def test_other_requests_recall_nothing(self):
        self.open(self.TARIFF, self.ANCHOR, self.VALVE)
        for prompt in ("Good morning, how are you?", "Review the mechanical design of the gearbox.",
                       "Review the drawing of wall anchor A-13.",
                       'Explain the software message "Tariff spreadsheet import".',
                       "Explain the software design. Do not change the wall anchor A-12."):
            with self.subTest(prompt=prompt):
                self.assertNotIn("recall", self.ask(prompt))
        for prompt in ("Stop the inlet valve leakage analysis.", "Load the CAD expert and wait."):
            with self.subTest(prompt=prompt):
                self.assertNotIn("inlet", json.dumps(self.ask(prompt).get("recall", [])).casefold())

    def test_records_of_another_owner_stay_hidden(self):
        for changes in (dict(actor="other"), dict(project="other"), dict(session="other")):
            with self.subTest(changes=changes):
                self.open(self.ANCHOR, **changes)
                self.assertNotIn("recall", self.ask("Review the drawing of wall anchor A-12."))
                page = self.cli("recall", "wall anchor A-12")
                self.assertEqual((page["status"], page["total"], page["searched"]["tasks"]), ("EMPTY", 0, 0))
                self.assertNotIn(self.ANCHOR, json.dumps(page))
                self.cli("recall", "wall anchor A-12", "--task", "task-0", success=False)

    def test_the_work_of_another_session_gives_a_count_and_no_identity(self):
        self.open(self.ANCHOR, session="other", status="VERIFIED", completed=77.0)
        summary = dict(count=1, newest_at=77.0, statuses={"VERIFIED": 1})
        page = self.cli("recall", "wall anchor A-12")
        self.assertEqual((page["total"], page["other_sessions"]), (0, summary))
        self.assertEqual(self.ask("Review the drawing of wall anchor A-12.")["other_sessions"], summary)
        prepared = operations.prepare(self.store, "audit", dict(request_id="mine", input={}, conditions={"object": self.ANCHOR}))
        self.assertEqual(prepared["other_sessions"], summary)
        for reply in (page, prepared):
            self.assertNotIn("task-0", json.dumps(reply))
        self.assertNotIn("other_sessions", self.cli("recall", "pump P-7"))
        self.open(self.ANCHOR, session="other", actor="other")
        self.assertNotIn("other_sessions", self.cli("recall", "wall anchor A-12"))

    def test_controls_stop_recall_and_recovery_restores_it(self):
        self.open(self.TARIFF)
        prompt = "Look at the tariff spreadsheet import again."
        cli.control(self.store, "/eng_sk_hook off")
        self.assertEqual(self.ask(prompt), {})
        cli.control(self.store, "/eng_sk_hook on")
        self.assertEqual(self.ask(prompt)["recall_total"], 2)
        cli.control(self.store, "/eng_sk_harness off")
        self.assertEqual(self.ask(prompt), {})
        self.cli("recall", "tariff spreadsheet import", success=False)
        cli.control(self.store, "/eng_sk_harness on")
        self.assertEqual(self.ask(prompt)["recall_total"], 2)

    def test_only_the_verified_current_scope_can_be_eligible(self):
        prompt = "Review the mechanical design of the inlet valve."
        selected = operations.classify_prompt(prompt)
        state = self.store.empty()
        state["active"]["audit"] = "method-A"
        scope = dict(SCOPE, object=selected["subject"], purpose=selected["operation"])
        state["jobs"]["current"] = self.job("current", scope=scope)
        state["jobs"]["earlier"] = self.job("earlier", scope=dict(SCOPE, object="Inlet valve"))
        self.write(state)
        current = dict(request_id="current", project=self.store.key, receipt_digest=digest(state["jobs"]["current"]))

        def rows(**event):
            return {row["reference"]["id"]: row for row in self.ask(prompt, full=True, **event)["recall"]
                    if row["reference"]["kind"] == "case-memory"}

        self.assertEqual({key: row["eligibility"] for key, row in rows().items()},
                         {"current": "UNKNOWN", "earlier": "UNKNOWN"})
        verified = rows(task_context={"current_task": current})
        self.assertEqual({key: row["eligibility"] for key, row in verified.items()},
                         {"current": "ELIGIBLE", "earlier": "UNKNOWN"})
        self.assertIn("related task", verified["earlier"]["reason"])
        (self.project / "earlier.json").write_text('{"value":2}', encoding="utf-8")
        changed = rows(task_context={"current_task": current})
        self.assertEqual({key: row["eligibility"] for key, row in changed.items()},
                         {"current": "ELIGIBLE", "earlier": "STALE"})

    def test_malformed_records_keep_independent_work(self):
        state = self.open(self.TARIFF, self.VALVE)
        state["phase1"] = {"version": 2, "references": {}}
        state["jobs"]["task-1"]["request"] = None
        self.write(state)
        page = self.cli("recall", "tariff spreadsheet import")
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["diagnostics"],
                         ["malformed task record of task task-1", "unsupported or malformed phase1 references"])
        self.assertEqual(page["searched"], dict(tasks=2, without_object=1))
        self.assertTrue(self.ask("Tariff spreadsheet import")["recall_diagnostics"])
        self.journal.write_text("{", encoding="utf-8")
        self.assertEqual(self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt="Thank you.")), {})
        question = "What does this fixture require?"
        reply = self.cli("hook", event=dict(hook_event_name="UserPromptSubmit", prompt=question))
        guidance = reply["hookSpecificOutput"]["additionalContext"]
        self.assertIn(question, guidance)
        self.assertIn("delivery_gap", guidance)
        self.assertNotIn(SECRET, guidance)
        self.write(state)
        self.assertEqual(self.found("Tariff spreadsheet import"), {"task-0"})

    def test_every_reference_is_reached(self):
        self.open(self.VALVE, *[self.ANCHOR] * 230)
        for prompt in ("Review the drawing of wall anchor A-12.", "Wall anchor A-12 again, please.",
                       "Wall anchor A-12 again. " + "Read each earlier note about it. " * 400):
            with self.subTest(prompt=prompt[:40]):
                reply = self.ask(prompt)
                self.assertEqual(reply["recall_total"], 460)
                self.assertLess(len(reply["recall"]), 460)
                rows = self.pages(reply["recall_next"])
                self.assertEqual(len(rows), 460)
                self.assertEqual([row["reference"] for row in reply["recall"]],
                                 [row["reference"] for row in rows[:len(reply["recall"])]])
                self.assertEqual(rows[0]["reference"]["id"], "task-230")
        # An older record stays reachable behind more than 200 newer records.
        self.assertEqual(self.found("Inlet valve leakage"), {"task-0"})

    def test_recall_blocks_no_long_request_that_has_a_route(self):
        self.open(*[self.ANCHOR] * 30)
        state = self.store.snapshot()
        for length in range(1400, 2400, 25):
            prompt = "Review the drawing of wall anchor A-12 with note " + "x" * length
            with disclosure.prompt_delivery(live=True, capabilities={"context_bytes": operations.MAX_HOOK_BYTES}):
                reply = operations.prompt_route(self.store, prompt, state=state)
                other = operations.prompt_route(self.store, prompt.replace("anchor A-12", "bracket"), state=state)
            self.assertLessEqual(operations.hook_size(reply), operations.MAX_HOOK_BYTES)
            self.assertEqual("decision" in reply, "decision" in other, length)
            if "decision" not in reply:
                self.assertIn('"recall_total":60', reply["hookSpecificOutput"]["additionalContext"])

    def test_a_cursor_of_a_changed_record_set_gives_no_reference(self):
        state = self.open(*[self.ANCHOR] * 30)
        first = self.cli("recall", "wall anchor A-12", "--limit", "20")
        following = shlex.split(first["next"])[1:]
        self.assertEqual(self.cli(*following), self.cli(*following))
        state["jobs"]["task-3"]["gap"] = "limit found"
        self.write(state)
        stale = self.cli(*following, success=False)
        self.assertEqual((stale["status"], stale["references"]), ("UNKNOWN", []))
        self.assertIn("start the search again", stale["reason"])
        self.assertEqual(len(self.pages(stale["next"])), 60)
        for cursor in ("", ":", "x:20", following[-1].split(":")[0] + ":0"):
            self.assertEqual(self.cli("recall", "wall anchor A-12", "--after", cursor, success=False)["references"], [])

    def test_owner_rules_come_first_and_are_counted(self):
        prompt = "Review the drawing of wall anchor A-12."
        operation = operations.classify_prompt(prompt)["operation"]
        self.open(*[self.ANCHOR] * 40)

        def approve(ident):
            operations.record_conflict_decision(self.store, dict(
                event_id="approve-" + ident, action="rule_approve", rule_id=ident, rule=dict(
                    project=self.store.key, domain="engineering", operation=operation, field="result." + ident,
                    purpose="unspecified", conditions={}, exclusions=[], source_priority=["original"],
                    continuation_limit="draft", revision=1, expiry=4102444800, rationale=SECRET, owner="operator")))

        approve("rule-0")
        reply = self.ask(prompt, full=True)
        self.assertEqual(reply["recall"][0]["reference"]["kind"], "decision-rule")
        self.assertNotIn("recall_rules_omitted", reply)
        self.assertEqual(reply["recall_total"], 81)
        for number in range(1, 15):
            approve(f"rule-{number}")
        reply = self.ask(prompt)
        shown = [row["reference"]["kind"] for row in reply.get("recall", ())]
        self.assertTrue(all(kind == "decision-rule" for kind in shown))
        self.assertEqual(reply.get("recall_rules_omitted", 0), 15 - len(shown))
        rows = self.pages(reply["recall_next"])
        self.assertEqual(len(rows), reply["recall_total"])
        self.assertEqual({row["reference"]["kind"] for row in rows[:15]}, {"decision-rule"})

    def test_two_objects_with_one_name_are_both_given(self):
        self.open("Cooling loop L1", "Cooling loop L2")
        page = self.cli("recall", "check the cooling loop")
        self.assertEqual({row["object"] for row in page["objects"]}, {"Cooling loop L1", "Cooling loop L2"})
        self.assertEqual(self.found("Look at cooling loop L2 again."), {"task-1"})

    def test_an_empty_project_stays_empty(self):
        page = self.cli("recall", "wall anchor A-12")
        self.assertEqual((page["status"], page["total"], page["references"], page["next"]), ("EMPTY", 0, [], None))
        self.assertEqual(self.ask("Wall anchor A-12 again."), {})
        self.assertFalse(self.store.base.exists())

    def test_the_text_can_come_from_standard_input(self):
        self.open(*[self.ANCHOR] * 15)
        done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/eng_sk.py"), "recall", "-", "--limit", "20"],
                              cwd=self.project, input="Look at this:\nwall anchor 'A-12'\nwall anchor A-12\n",
                              capture_output=True, text=True, timeout=15, check=True)
        page = json.loads(done.stdout)
        self.assertEqual((page["total"], len(page["references"])), (30, 20))
        rest = self.cli(*shlex.split(page["next"])[1:])
        self.assertEqual((rest["status"], len(rest["references"]), rest["next"]), ("FOUND", 10, None))

    def test_each_number_of_a_list_or_a_range_is_found(self):
        self.open("Fan 1", "Fan 2", "Fan 3", "Fan 9", "Relay K-3", "Relay K-4", "Relay K-5", "Batch 6", "Batch 7", "Batch 8")
        for expected, prompts in {
            (0, 1, 2): ("Review the mechanical design of fans 1, 2 and 3.", "Review the mechanical design of fans 1 to 3.",
                        "Review the mechanical design of fans 01-03.", "Are fans 1/2/3 safe?", "Look at fans 1, 2; 3.",
                        "Check the fans between 1 and 3.", "Compare from fan 1 to fan 3."),
            (4, 5, 6): ("Review the electrical design of relays K-3, 4 and 5.", "Why do relays K-3 to K-5 fail?"),
            (7, 8, 9): ("Why did the import of batches 6, 7, 8 fail?", "Batches 6,7,8 again."),
            (1,): ("Review the mechanical design of fan 2.",),
        }.items():
            for prompt in prompts:
                with self.subTest(prompt=prompt):
                    declared = self.ask(prompt)
                    desired = {f"task-{number}" for number in expected}
                    shown = {row.get("task", row["reference"]["id"]) for row in declared["recall"]}
                    self.assertLessEqual(shown, desired)
                    if shown != desired:
                        self.assertTrue(declared["more_references"])
                        complete = self.pages(declared["recall_next"])
                        self.assertEqual({row.get("task", row["reference"]["id"]) for row in complete}, desired)
                    inline = self.ask(prompt, host_capabilities={"context_bytes": 8192})
                    self.assertEqual({row.get("task", row["reference"]["id"]) for row in inline["recall"]}, desired)
                    page = self.cli("recall", prompt)
                    self.assertEqual(page["total"], 2 * len(expected))
        self.open("Fan 2")
        self.assertEqual(self.cli("recall", "Review the mechanical design of fans 1, 2 and 3.")["total"], 2)

    def test_a_damaged_member_keeps_its_numbered_object_name(self):
        self.open("Bay 04", "Bay 05", "Valve 05")
        described = self.cli("recall", "Review bays 4, the damaged 5.")
        self.assertEqual({row["object"] for row in described["objects"]}, {"Bay 04", "Bay 05"})
        self.assertIn("number 5 read from a list", object_match("Bay 05", "bays 4, the damaged 5")["reason"])
        explicit = self.cli("recall", "Review bay 4, the damaged valve 5.")
        self.assertEqual({row["object"] for row in explicit["objects"]}, {"Bay 04", "Valve 05"})

    def test_the_short_command_keeps_a_range(self):
        self.open(*["Fan 1", "Fan 2", "Fan 3"] * 20)
        for prompt in ("Review the mechanical design of fans 1 to 3.", "Explain why the fans 1 - 3 are loud."):
            with self.subTest(prompt=prompt):
                reply = self.ask(prompt)
                self.assertEqual(reply["recall_total"], 120)
                self.assertEqual(len(self.pages(reply["recall_next"])), 120)

    def test_a_restriction_inside_a_sentence_is_named_and_comes_last(self):
        self.open("Fan 1", "Fan 2")
        restricted = "the request names the object only in a restriction"
        for prompt in ("Review the drawing of fan 1, do not touch fan 2.", "Review the drawing of fan 1 without touching fan 2.",
                       "Review the drawing of fan 1, leave fan 2 unchanged."):
            with self.subTest(prompt=prompt):
                page = self.cli("recall", prompt)
                self.assertEqual([(row["object"], row["match"]) for row in page["objects"]],
                                 [("Fan 1", "the request names the object"), ("Fan 2", restricted)])
                self.assertEqual([row["task"] for row in page["references"]], ["task-0"] * 2 + ["task-1"] * 2)
                self.assertEqual({row["authority"] for row in page["references"]}, {"NONE"})
                self.assertEqual([row["match"] for row in self.ask(prompt, full=True)["recall"]][-1], restricted)
        for prompt in ("Review the drawing of fan 1. Do not touch fan 2.", "Do not touch fan 2, repair fan 1."):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.found(prompt), {"task-0"})
        page = self.cli("recall", "Review fan 2 without changing fan 2.")
        self.assertEqual(page["objects"][0]["match"], "the request names the object")

    def test_recall_finds_the_object_of_a_required_review_before_work_starts(self):
        self.open("Bay 04", "Bay 05")
        reminder = "Do not forget to review Bay 04."
        prerequisite = "Do not start before you review Bay 04."
        for request in (reminder, prerequisite):
            with self.subTest(request=request):
                reply = self.cli("recall", request)
                self.assertEqual([row["object"] for row in reply["objects"]], ["Bay 04"])
                self.assertEqual({row["authority"] for row in reply["references"]}, {"NONE"})
        self.assertEqual(operations.active_clauses(prerequisite)[:2], ([], [prerequisite[:-1]]))
        self.assertEqual(self.cli("recall", "Do not start before you replace Bay 04.")["status"], "EMPTY")

    def test_a_quotation_is_the_subject_when_no_other_word_names_one(self):
        self.open("Fan 1", "Fan 2")
        for prompt in ('Review the drawing of "Fan 1".', "Review the drawing of `Fan 1`.", '"fan 1"'):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.found(prompt), {"task-0"})
        for prompt in ('Explain the label "Fan 1".', 'Stop "Fan 1".', 'Do not touch "Fan 1".',
                       'Review the drawing of fan 2 for the text "Fan 1".'):
            with self.subTest(prompt=prompt):
                self.assertNotIn("task-0", self.found(prompt))

    def test_a_command_for_standard_input_says_what_to_supply(self):
        self.open(*["Pump\nskid"] * 30, *["Fan 1"] * 30)
        related = operations.related_recall(self.store, self.store.snapshot(), "Fan 1")
        prompt = "Fan 1 again, please."
        reply = self.ask(prompt)
        self.assertNotIn("recall_input", reply)
        with patch.object(operations.RelatedObjects, "short_text", return_value=""), disclosure.prompt_delivery(live=True):
            reply = operations.prompt_route(self.store, "Fan 1 again.\nIt is loud.")
        payload = json.loads(reply["hookSpecificOutput"]["additionalContext"].split("Earlier work: ", 1)[1])
        self.assertEqual((payload["recall_next"], payload["recall_input"]), ("eng_sk recall -", operations.RECALL_INPUT))
        self.assertEqual(payload["recall_total"], len(related["references"]))
        long = operations.recall_page(self.store, self.store.snapshot(), "Fan 1 " + "again " * 1000)
        self.assertEqual(long["next_input"], operations.RECALL_INPUT)
        self.assertNotIn("next_input", operations.recall_page(self.store, self.store.snapshot(), "Fan 1"))

    def test_object_match(self):
        for recorded, request in (
            ("Crémaillère du portail", "vérifie la CREMAILLERE du portail"), ("第3ポンプ", "第3ポンプを確認してください"),
            ("ガス配管", "ガス配管の漏れ"), ("Probe 1.5", "probe 1.5 again"), ("P-101", "check P101"),
            ("Bay 04", "compare bay 07 with bay 4"), ("Bay 07", "bays 04 and 07"), ("Tower A", "crane of tower A"),
            ("Probe 1.5", "probe 1,5"), ("Probe 1,5", "probe 1.5"), ("Batch 1000", "batch 1,000"),
            ("水泵3号", "请检查3号水泵"), ("3号水泵", "检查水泵3号"), ("水泵2号", "检查水泵1号、2号和3号"),
            ("Bays 4-6", "bay 5"), ("Panel LP-4B", "panels LP-3A, 4B"), ("Bay 06", "bays 4 as well as 6"),
            ("Flange gasket", "replace the flagne gasket"), ("Pump skid revision 3", "pump skid revision 4"),
        ):
            with self.subTest(recorded=recorded, request=request):
                self.assertTrue(object_match(recorded, request)["reason"])
        for recorded, request in (
            ("Probe 1.5", "probe 1-5"), ("Probe 1.05", "probe 1,5"), ("水泵5号", "请检查3号水泵"), ("5号水泵", "检查水泵3号"),
            ("Bay 07", "bays 4 to 6"), ("Bay 05", "bays 4 and 6"), ("Bay 12", "bay 4 2026-12-24"), ("第3ポンプ", "第7ポンプを確認してください"), ("ガス", "カス"), ("Bay 04", "bay 07"),
            ("P-101", "P-102"), ("Valve V-3A", "valve V-3B"), ("Hall 2 IFC reconstruction", "Bay 4 IFC reconstruction"),
            ("Review the mechanical design of the pump", "Review the mechanical design of the gearbox"),
            ("", "pump"), ("pump", ""), (None, "pump"),
        ):
            with self.subTest(recorded=recorded, request=request):
                self.assertIsNone(object_match(recorded, request))
        self.assertIn("similar spelling only: flange", object_match("Flange gasket", "flagne gasket")["reason"])
        self.assertIn("the request gives 4 to 6 and the record gives 5", object_match("Bay 05", "bays 4 to 6")["reason"])
        self.assertIn("number 5 read from a list", object_match("Bay 05", "bays 4, 5")["reason"])
        self.assertIn("building 2", object_match("Building 2 bay 4", "building 3 bay 4")["reason"])



class NamedTaskTests(RecallProject):
    """The exact name of an operation or of a request finds its task, also without an object."""

    def journal_of(self, **operations_of):
        state = self.store.empty()
        for number, (ident, operation) in enumerate(operations_of.items()):
            ident = ident.replace("_", "-")
            state["active"][operation] = "method-A"
            state["jobs"][ident] = dict(self.job(ident, scope={}, clock=10 + number), operation=operation)
        self.write(state)
        return state

    def found(self, text, *options):
        page = self.cli("recall", text, *options)
        return page, {row["reference"]["id"]: row["match"]["reason"] for row in page["references"]}

    def test_the_operation_name_finds_its_tasks_in_a_text_and_alone(self):
        self.journal_of(run_7="shaft-balance", run_8="shaft-balance", run_9="shaft-balance-2")
        for text in ("shaft-balance", "Shaft-Balance", "Continue the shaft-balance work.", "Why did `shaft-balance` stop?"):
            with self.subTest(text=text):
                page, rows = self.found(text)
                self.assertEqual((page["status"], rows), ("FOUND", dict.fromkeys(("run-7", "run-8"), "the request names the operation shaft-balance")))
                self.assertEqual({(row["eligibility"], row["authority"]) for row in page["references"]}, {("UNKNOWN", "NONE")})
                context = page["context"]
                self.assertEqual((context["subject"]["state"], context["subject"]["tasks"]), ("named", ["run-7", "run-8"]))
                self.assertEqual({row["task"] for row in context["unconfirmed_work"]["items"]}, {"run-7", "run-8"})
                self.assertNotIn("compared", page["searched"])

    def test_a_request_id_finds_its_task(self):
        self.journal_of(run_7="shaft-balance", run_70="shaft-balance", mill_test="grind")
        self.assertEqual(self.found("run-7")[1], {"run-7": "the request names the request ID"})
        self.assertEqual(self.found("Give the result of MILL-TEST")[1], {"mill-test": "the request names the request ID"})
        self.assertEqual(self.found("run-7.2")[1], {})

    def test_a_failed_and_an_open_task_stand_in_their_lists(self):
        state = self.journal_of(run_7="shaft-balance", run_8="shaft-balance")
        state["jobs"]["run-7"].update(status="FAILED", gap="the scale has no zero")
        state["jobs"]["run-8"].update(status="PENDING")
        self.write(state)
        context = self.found("Continue shaft-balance")[0]["context"]
        self.assertEqual([(row["task"], row["cause"]) for row in context["failures"]["items"]], [("run-7", "the scale has no zero")])
        self.assertEqual([row["task"] for row in context["unfinished"]["items"]], ["run-8"])

    def test_a_name_in_a_restriction_is_no_subject(self):
        self.journal_of(run_7="shaft-balance", run_8="rotor-check")
        page, rows = self.found("Continue rotor-check. Do not touch shaft-balance.")
        self.assertEqual(rows, {"run-8": "the request names the operation rotor-check",
                                "run-7": "the request names the operation shaft-balance only in a restriction"})
        self.assertEqual(page["context"]["subject"]["tasks"], ["run-8"])

    def test_a_name_of_one_plain_word_matches_as_the_whole_text_only(self):
        self.journal_of(run_7="audit", **{"12": "weigh"})
        for text in ("Audit the pump.", "Report the audit of the 12 pumps", "run"):
            self.assertEqual(self.found(text)[1], {}, text)
        self.assertEqual(self.found("audit.")[1], {"run-7": "the request names the operation audit"})
        self.assertEqual(self.found("12")[1], {"12": "the request names the request ID"})

    def test_an_empty_reply_names_what_it_compared(self):
        self.journal_of(run_7="shaft-balance")
        page = self.found("propeller-balance")[0]
        self.assertEqual((page["status"], page["searched"]), ("EMPTY", dict(
            tasks=1, without_object=1, compared=["object", "operation", "request ID"], every_task="eng_sk recall")))
        self.assertEqual({row["reference"]["id"] for row in self.cli("recall")["references"]}, {"run-7"})
        found = operations.recall_page(self.store, self.store.snapshot(), "propeller-balance", tool="eng_sk_recall")
        self.assertEqual(found["searched"]["every_task"], "eng_sk_recall without a text")

    def test_an_object_match_keeps_its_reason(self):
        state = self.journal_of(run_7="shaft-balance")
        state["jobs"]["run-7"]["request"]["conditions"] = dict(SCOPE, object="Rotor R4")
        self.write(state)
        self.assertEqual(self.found("Continue shaft-balance of rotor R4")[1], {"run-7": "the request names the object"})
        self.assertEqual(self.found("Continue shaft-balance")[1], {"run-7": "the request names the operation shaft-balance"})

    def test_the_hook_gives_the_named_task(self):
        self.journal_of(run_7="shaft-balance")
        prompt = "Continue the shaft-balance work."
        reason = "the request names the operation shaft-balance"
        event = dict(hook_event_name="UserPromptSubmit", prompt=prompt)
        inline = self.cli("hook", event=dict(event, host_capabilities={"context_bytes": 8192, "references": 8}))
        self.assertIn(reason, inline["hookSpecificOutput"]["additionalContext"])

        progressive = self.cli("hook", event=event)
        guidance = progressive["hookSpecificOutput"]["additionalContext"]
        payload = json.JSONDecoder().raw_decode(guidance.split("Earlier work: ", 1)[1])[0]
        if payload["recall"]:
            self.assertEqual({row["reference"]["id"]: row["match"] for row in payload["recall"]}, {"run-7": reason})
        else:
            self.assertTrue(payload["more_references"])
            command = shlex.split(payload["recall_next"])
            self.assertEqual(command, ["eng_sk", "recall", prompt])
            page = self.cli(*command[1:])
            self.assertEqual(page["status"], "FOUND")
            self.assertEqual(
                {item["reference"]["id"]: item["match"]["reason"] for item in page["references"]},
                {"run-7": reason},
            )

    def test_another_user_and_another_session(self):
        state = self.journal_of(run_7="shaft-balance", run_8="shaft-balance")
        state["jobs"]["run-7"]["session"] = "night"
        state["jobs"]["run-8"]["actor"] = "0"
        self.write(state)
        page, rows = self.found("shaft-balance")
        self.assertEqual((rows, page["other_sessions"]["count"]), ({}, 1))
        self.assertEqual(page["other_sessions_next"][0]["session"], "night")
        self.assertNotIn("run-7", json.dumps(page))
        self.assertNotIn("run-8", json.dumps(page))


class IncompleteNameTests(RecallProject):
    """A general word of a recorded name does not make the other word a complete name."""

    open = RelatedWorkTests.open

    def test_a_request_on_another_part_names_no_record_with_one_common_word(self):
        for number, (name, prompt, word, absent, other) in enumerate((
                ("task recall", "su-02-recall-replies", "recall", "task", "su 2"),
                ("Pump model", "Check the pump in bay 4", "pump", "model", "bay 4"),
                ("Invoice report", "Print the invoice of customer K-17", "invoice", "report", "k 17"))):
            with self.subTest(name=name):
                self.open(name)
                page = self.cli("recall", prompt)
                reason = f"the request names {word} and does not give {absent}; the request names {other}, and the record does not"
                self.assertEqual([row["match"] for row in page["references"]], [dict(reason=reason, terms=[word])] * 2)
                self.assertEqual([row["match"] for row in page["objects"]], [reason])
                subject = page["context"]["subject"]
                self.assertEqual(subject["state"], "not_recorded")

    def test_a_complete_name_and_a_request_without_another_number_name_the_object(self):
        for name, prompt in (("task recall", "su-02: correct the task recall"), ("task recall", "Correct the recall"),
                             ("Pump model", "Check the pump model in bay 4"), ("Pump P-3 model", "Check pump P-3 in bay 4"),
                             ("dosing pump model", "Check the dosing pump in bay 4")):
            with self.subTest(name=name, prompt=prompt):
                self.assertEqual(RelatedObjects([prompt], [prompt])[name]["reason"].split(";")[0], "the request names the object")

    def test_a_decision_rule_on_an_incomplete_name_stays_required_and_names_the_object(self):
        SourceRecallTests.approve(self, "named", conditions={"object": "Pump model"})
        [row] = self.cli("recall", "Check the pump in bay 4")["required"]
        self.assertEqual((row["reference"]["id"], row["eligibility"]), ("named", "UNKNOWN"))
        self.assertIn("object (the request names pump and does not give model", json.dumps(row))


class DescribedFunctionTests(RecallProject):
    """The description of a function is a search text. An order stays an order in each search."""

    DESCRIPTIONS = (
        ("stop a process group after its launcher ended and remove its temporary folder", ""),
        ("write a zip archive with fixed dates without overwriting an existing file and a checksum receipt", ""),
        ("pause a queue until its reader returns", ""),
        ("stop a worker that is idle for 5 seconds", ""),
        ("the function that copies a table without deleting an old row", ""),
        ("arrête un processus après la fin de son parent", ""),
        ("stop a timer after its end and fix the pump", "fix the pump"),
        ("Stop a process group after its launcher ended. Do not touch bay 4.", "Do not touch bay 4"),
        ("write a table without deleting a row, never edit the drawing", "never edit the drawing"),
    )
    ORDERS = (
        "Stop the pump test.", "stop every agent", "Stop a run now", "please stop a process", "stop a process, please", "stop", "stop everything",
        "stop it", "Stop writing to a file", "stop a timer and the pump test", "arrête le processus", "cancel my last request", "hands off the code",
        "do not overwrite an existing file", "Never delete a file", "copy a file, never overwriting an existing file",
        "Fix the reader without deleting any file", "Repair a parser without changing any file", "update harness/state.py without editing a test",
        "write a table without changing a single row", "write a table without changing the schema", "write the table without deleting a row",
        "export rows without renaming a column and leave the drawing unchanged", "export rows without deleting a row or the header",
        "leave the drawing unchanged", "without deleting a file",
        "Stop any further work", "Stop any agent that is running", "stop each worker that is idle for 5 seconds", "Halt any deployment to production",
        "Pause any upload until I say so", "Stop an agent that you started", "Stop a running export", "Stop an upload to the archive",
        "Stop a process that writes to the database", "stop a timer and fix the pump", "Arr\u00eate chaque export du serveur",
        "Build a parser without changing any file", "Add a helper without touching any other file", "Copy a table without deleting any old row",
        "Make a cache without changing a public interface", "Write a reader without deleting an old test", "save a table without editing a file",
        "\u00c9cris un outil sans modifier un fichier")

    def test_a_description_gives_its_hits_and_no_order(self):
        path = self.project / "tools.py"
        path.write_text("def end_group(pid):\n    '''Stop a process group after its launcher ended.'''\n\n\n"
                        "def pack(path):\n    '''Write a zip archive with fixed dates, and never overwrite.'''\n")
        for text, line in zip([row[0] for row in self.DESCRIPTIONS[:2]], (1, 5)):
            with self.subTest(text=text):
                page = self.cli("recall", text, "--source", "helpers")
                self.assertEqual(page["references"][0]["reference"]["id"], f"tools.py#L{line}")
                work = page["context"]["work"]
                self.assertEqual((work["kinds"], {row["state"] for row in work["permissions"].values()}), ([], {"not_stated"}))
                self.assertFalse({row["id"] for row in work["obligations"]} & {"stop-named-work-only", "leave-named-object-unchanged"})
                self.assertIn("the text describes a function; the description is no order", [row["reason"] for row in page["context"]["gaps"]])
                self.assertNotIn('"origin": "request"', json.dumps(page["context"]["exclusions"]))
                self.assertEqual(page["context"]["goal"]["text"], text)

    def test_the_parts_that_describe_and_the_parts_that_order(self):
        for text, order in self.DESCRIPTIONS:
            with self.subTest(text=text):
                self.assertEqual(operations.described_function(text, ("helpers",))["order"], order)
                self.assertEqual(operations.described_function(text, ("documents", "helpers"))["order"], order)
                for names in (("tasks",), ("documents",), ("tasks", "helpers")):
                    self.assertIsNone(operations.described_function(text, names))
        for text in self.ORDERS:
            with self.subTest(text=text):
                self.assertIsNone((operations.described_function(text, ("helpers",)) or {}).get("order"))

    def test_an_order_keeps_its_obligation_in_a_search_of_the_functions(self):
        (self.project / "tools.py").write_text("def run_pump_test():\n    '''Run the pump test and stop it.'''\n")
        for text, name, state, obligation in (
                ("Stop the pump test.", "cancellation", "requested", "stop-named-work-only"),
                ("stop every agent", "cancellation", "requested", "stop-named-work-only"),
                ("Fix the pump test without deleting any file", "edit", "refused", "leave-named-object-unchanged"),
                ("Stop any further pump test", "cancellation", "requested", "stop-named-work-only"),
                ("Pause any pump test until I say so", "cancellation", "requested", "stop-named-work-only"),
                ("Build a pump test without changing any file", "edit", "refused", "leave-named-object-unchanged"),
                ("Do not change the pump test", "edit", "refused", "leave-named-object-unchanged"),
                ("Stop a timer after its end. Do not change the pump test", "edit", "refused", "leave-named-object-unchanged")):
            with self.subTest(text=text):
                replies = [self.cli("recall", text, *options)["context"]["work"] for options in (("--source", "helpers"), ())]
                for work in replies[:2 - text.startswith("Stop a timer")]:
                    self.assertIn(work["permissions"][name]["state"], (state, "limited"))
                    self.assertIn(obligation, [row["id"] for row in work["obligations"]])
        page = self.cli("recall", "Stop the pump test.", "--source", "helpers")
        self.assertEqual([row["reference"]["id"] for row in page["references"]], ["tools.py#L1"])

    def test_reading_stop_orders_from_text_requests_no_cancellation(self):
        requests = (
            ("Read orders about the VPN and stop orders from a sentence and find functions in minified JavaScript", "not_stated"),
            ("Read orders about the VPN and stop the pump test", "requested"),
            ("Read orders about the VPN and stop orders now", "requested"),
        )
        for text, state in requests:
            with self.subTest(text=text):
                page = self.cli("recall", text, "--source", "tasks", "--source", "helpers")
                work = page["context"]["work"]
                self.assertEqual(work["permissions"]["cancellation"]["state"], state)
                has_stop = "stop-named-work-only" in {row["id"] for row in work["obligations"]}
                self.assertEqual(has_stop, state == "requested")


class SourceRecallTests(RecallProject):
    """Search every source of a project, and give the owner rules and the conflicts in each reply."""

    PUMP, RELAY, LEDGER = "Dosing pump DP-3", "Relay cabinet K-11", "Invoice ledger import"
    open, ask, pages = RelatedWorkTests.open, RelatedWorkTests.ask, RelatedWorkTests.pages

    def approve(self, ident, **changes):
        rule = dict(project=self.store.key, domain="engineering", operation="audit", field="result." + ident,
                    purpose="unspecified", conditions={}, exclusions=[], source_priority=["original"],
                    continuation_limit="draft", revision=1, expiry=4102444800, rationale=SECRET, owner="operator")
        rule.update(changes)
        operations.record_conflict_decision(self.store, dict(
            event_id="approve-" + ident, action="rule_approve", rule_id=ident, rule=rule))

    def conflict(self, state, ident, fingerprint="f"):
        event = operations.record_conflict(self.store, dict(
            conflict=True, fingerprint=fingerprint * 64, differing_fields=["flow.value"], alternatives=[
                dict(outcome_digest=mark * 64, outcome={"flow": {"value": value}}, sources=[dict(id=mark, digest=mark * 64)])
                for mark, value in (("a", 3), ("b", 5))]), job=state["jobs"][ident])
        return event["id"]

    def put(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def source(self, page, name):
        return next(row for row in page["sources"] if row["source"] == name)

    def test_prepare_gives_each_rule_and_conflict_and_the_command_for_the_rest(self):
        state = self.open(*[self.PUMP] * 120)
        self.approve("newest")
        ident = self.conflict(state, "task-4")
        for number in range(2):
            self.approve(f"other-{number}", operation="measure")
        reply = self.cli("prepare", "audit", success=False, event=dict(
            request_id="now", input={"value": 1}, conditions={"object": self.PUMP}))
        recall = reply["recall"]
        kinds = [row["reference"]["kind"] for row in recall["references"]]
        self.assertEqual((kinds[:2], len(kinds)), (["decision-rule", "conflict"], 200))
        self.assertEqual(recall["references"][1]["reference"]["id"], ident)
        self.assertEqual(recall["references"][2]["task"] if "task" in recall["references"][2]
                         else recall["references"][2]["reference"]["id"], "task-119")
        self.assertEqual((recall["reference_count"], recall["more_references"]), (242, True))
        self.assertEqual(recall["next"], "eng_sk status now --detail task")
        everything = {digest(row["reference"]) for row in self.cli(
            *shlex.split(recall["next"])[1:], success=False)["references"]}
        self.assertLessEqual({digest(row["reference"]) for row in recall["references"]}, everything)
        self.assertGreaterEqual(len(everything), 242)
        rows = [dict(reference=dict(kind=kind, id=str(number)), recorded_at=number) for number in range(250)
                for kind in ("conflict", "failure", "decision-rule")]
        reply = operations.prepare_recall_reply(dict(request_id="many"), dict(references=rows, diagnostics=[]))["recall"]
        self.assertEqual([row["reference"]["kind"] for row in reply["references"]],
                         ["decision-rule"] * 250 + ["conflict"] * 250)
        self.assertEqual((reply["reference_count"], reply["more_references"]), (750, True))
        self.write(self.open(self.PUMP))
        recall = self.cli("prepare", "audit", success=False, event=dict(
            request_id="few", input={"value": 1}, conditions={"object": self.PUMP}))["recall"]
        self.assertNotIn("next", recall)

    def test_a_rule_applies_or_is_undetermined_or_stays_out(self):
        self.open(self.PUMP)
        self.approve("plain")
        self.approve("same-object", conditions={"object": self.PUMP})
        self.approve("purpose", purpose="commissioning")
        self.approve("phase", conditions={"phase": "wet"})
        self.approve("unless", exclusions=[{"phase": "dry"}])
        self.approve("other-object", conditions={"object": self.RELAY})
        self.approve("other-operation", operation="measure")
        self.approve("excluded-object", exclusions=[{"object": self.PUMP}])
        self.approve("expired", expiry=1)
        self.approve("no-object", conditions={"object": ["a", "list"]})

        def rules(*options):
            return {row["reference"]["id"]: (row["eligibility"], row["reason"]) for row in
                    self.cli("recall", "Audit the dosing pump DP3.", *options)["required"]}

        found = rules("--operation", "audit")
        self.assertEqual({key: value[0] for key, value in found.items()}, {
            "plain": "UNKNOWN", "same-object": "UNKNOWN", "purpose": "UNKNOWN", "phase": "UNKNOWN", "unless": "UNKNOWN"})
        for name, fields in (("plain", "domain"), ("purpose", "domain, purpose"), ("phase", "domain, phase"),
                             ("unless", "domain, phase")):
            self.assertTrue(found[name][1].endswith("does not give: " + fields), found[name])
        found = rules()
        self.assertEqual(set(found), {"plain", "same-object", "purpose", "phase", "unless", "other-operation"})
        self.assertEqual({value[0] for value in found.values()}, {"UNKNOWN"})
        self.assertIn("operation", found["plain"][1])
        self.assertEqual(set(rules("--operation", "weigh")), set())
        self.approve("second", field="result.plain")
        self.assertEqual({rules("--operation", "audit")[key][0] for key in ("plain", "second")}, {"UNKNOWN"})

    def test_a_conflict_reaches_the_command_and_the_hook(self):
        state = self.open(self.PUMP, self.RELAY, *[self.PUMP] * 40)
        ident = self.conflict(state, "task-0")
        other = self.conflict(state, "task-1")
        page = self.cli("recall", "Is the dosing pump DP-3 safe?", "--limit", "20")
        row, = page["required"]
        self.assertEqual((row["reference"]["kind"], row["reference"]["id"], row["task"]), ("conflict", ident, "task-0"))
        self.assertEqual(row["differing_fields"], ["flow.value"])
        self.assertEqual([item["differences"] for item in row["alternatives"]], [{"flow.value": 3}, {"flow.value": 5}])
        self.assertIsNone(row["decision"])
        self.assertEqual(self.cli(*shlex.split(row["open"])[1:], success=False)["request_id"], "task-0")
        self.assertNotIn(other, json.dumps(page))
        again = self.cli(*shlex.split(page["next"])[1:])
        self.assertEqual(again["required"], page["required"])
        self.assertEqual(sum(row["reference"]["kind"] == "conflict" for row in self.pages(
            "eng_sk recall 'Is the dosing pump DP-3 safe?'")), 1)
        operations.record_conflict_decision(self.store, dict(event_id="owner-1", action="select", conflict_id=ident,
                                                             selection="a" * 64, comparison_fingerprint="f" * 64))
        self.assertEqual(self.cli("recall", "dosing pump DP-3")["required"][0]["decision"]["action"], "select")
        self.assertEqual(self.cli(*shlex.split(page["next"])[1:], success=False)["status"], "UNKNOWN")
        reply = self.ask("Is the dosing pump DP-3 safe?")
        self.assertEqual(reply["recall"][0]["reference"]["id"], ident)
        self.assertEqual(reply["recall_total"], self.cli(*shlex.split(reply["recall_next"])[1:])["total"])
        with self.store.transaction() as changed:
            changed["conflict_events"][ident]["session"] = "other"
            changed["conflict_events"]["broken"] = "text"
        page = self.cli("recall", "dosing pump DP-3")
        self.assertEqual((page["required"], page["diagnostics"]), ([], ["malformed conflict record"]))
        self.assertEqual(self.source(page, "tasks")["outcome"], "incomplete")

    def test_the_hook_counts_the_conflicts_that_do_not_fit(self):
        state = self.open(*[self.PUMP] * 30)
        self.approve("one")
        for number in range(30):
            self.conflict(state, f"task-{number}")
        reply = self.ask("Is the dosing pump DP-3 safe?")
        shown = [row["reference"]["kind"] for row in reply["recall"]]
        self.assertEqual(shown, ["decision-rule"] + ["conflict"] * (len(shown) - 1))
        self.assertEqual(reply.get("recall_conflicts_omitted", 0), 30 - shown.count("conflict"))
        self.assertEqual(reply.get("recall_rules_omitted", 0), 1 - shown.count("decision-rule"))
        self.assertEqual(len(self.pages(reply["recall_next"])), reply["recall_total"])

    def test_conversation_without_a_named_object_gets_no_rule(self):
        self.open(self.PUMP)
        self.approve("plain")
        self.assertEqual(self.ask("Lunch at the harbour was great."), {})
        self.approve("named", conditions={"object": self.RELAY})
        self.assertIn("named", [row["reference"]["id"] for row in self.ask("Relay cabinet K-11 hums.")["recall"]])

    def test_each_source_finds_the_object(self):
        self.put("docs/pump.md", "# Dosing pump DP-3\r\n\r\nSet the dosing pump DP3 to 40 %.\r\nThe pump DP-4 is new.\r\n")
        self.put("scripts/relay_cabinet_k11.py", "LIMITS = {'relay cabinet K-11': 4}\ndef load(): pass\n")
        self.put("scripts/other.py", "def weigh(): pass\n")
        self.put(".engineering-skills/writing.json", '{"profile": "engineering-english"}')
        state = self.store.empty()
        contract = dict(operation="ledger-import", term="invoice ledger", conditions={"object": self.LEDGER}, role="clerk")
        state["stages"]["r1"] = dict(contract=contract)
        state["stages"]["g1"] = dict(contract=dict(operation="op-7", term="t", role="clerk", conditions={}, definition=dict(
            goal="Reconcile the freight invoices of a quarter", subject="freight invoices")))
        state["stages"]["g2"] = dict(contract=dict(operation="op-8", term="t", role="clerk", conditions={}, definition="text"))
        self.write(state)

        def rows(text, *names):
            page = self.cli("recall", text, *[part for name in names for part in ("--source", name)])
            for row in page["references"]:
                self.assertEqual((row["eligibility"], row["authority"]), ("UNKNOWN", "NONE"))
                self.assertEqual(set(row["reference"]), {"kind", "id", "revision", "digest"})
            return page

        page = rows("Why is the dosing pump DP-3 loud?", "documents")
        self.assertEqual([(row["reference"]["id"], row["locator"]) for row in page["references"][:2]],
                         [("docs/pump.md#L1", "L1"), ("docs/pump.md#L3", "L3")])
        self.assertEqual(page["references"][1]["finding"], "Set the dosing pump DP3 to 40 %.")
        self.assertNotIn("DP-4", json.dumps(page["references"]))
        self.assertEqual(page["references"][0]["reference"]["digest"], digest((self.project / "docs/pump.md").read_bytes()))
        page = rows("Relay cabinet K-11 hums.", "helpers")
        self.assertEqual([(row["reference"]["id"], row["labels"]) for row in page["references"]],
                         [("scripts/relay_cabinet_k11.py", ["relay_cabinet_k11", "relay cabinet K-11"])])
        page = rows("Repeat the invoice ledger import.", "procedures")
        row = next(row for row in page["references"] if row["reference"]["id"] == "ledger-import")
        self.assertEqual((row["reference"]["revision"], row["active"], row["available"]), ("r1", False, False))
        found = rows("Reconcile the freight invoices.", "procedures")["references"]
        self.assertIn("g1", [row["reference"]["revision"] for row in found])
        self.assertNotIn("g2", [row["reference"]["revision"] for row in found])
        row = rows("Render an engineering report from typed records.", "procedures")["references"][0]
        self.assertIn(row["available"], (True, False))
        self.assertTrue(row["availability_reason"] and row["entry_point"])
        page = rows("Relay cabinet K-11 hums.", "preferences")
        self.assertEqual([(row["reference"]["id"], row["value"]) for row in page["references"]],
                         [("writing-profile:project", "engineering-english")])
        page = rows("Relay cabinet K-11 hums.", "helpers", "documents", "preferences", "helpers")
        self.assertEqual([row["source"] for row in page["references"]], ["helpers", "preferences"])
        self.assertEqual([row["outcome"] for row in page["sources"]],
                         ["not_searched", "complete_no_match", "complete_with_results", "not_searched",
                          "complete_with_results", "not_searched"])
        self.assertEqual(page["total"], 2)

    def test_a_script_with_combining_signs_finds_its_names(self):
        # Request, line with the object, line with another number, line with another object.
        cases = dict(
            hindi=("पंप ७", "“पंप ७” बंद है", "पंप ८ बंद है", "वाल्व ७ बंद है"),
            hindi_word=("पंप", "पंप बंद है", None, "वाल्व बंद है"),
            hindi_digit=("पंप 7", "पंप ०७ बंद है", "पंप ७७ बंद है", "वाल्व ७ बंद है"),
            tamil=("பம்பு 6", "பம்பு 6 நின்றது", "பம்பு 5 நின்றது", "வால்வு 6 நின்றது"),
            bengali=("পাম্প ৩", "পাম্প ৩ বন্ধ", "পাম্প ৪ বন্ধ", "ভালভ ৩ বন্ধ"),
            telugu=("జనరేటర్ 2", "జనరేటర్ 2 ఆగింది", "జనరేటర్ 4 ఆగింది", "వాల్వ్ 2 ఆగింది"),
            pointed_hebrew=("מַשְׁאֵבָה 3", "מַשְׁאֵבָה 3 עצרה", "מַשְׁאֵבָה 4 עצרה", "שַׁסְתּוֹם 3 עצר"),
        )
        for name, (request, *lines) in cases.items():
            with self.subTest(script=name):
                self.put("notes.md", "".join((line or "") + "\n" for line in lines))
                self.put("scripts/labels.py", f"LABELS = {{{lines[0]!r}: 1}}\n")
                page = self.cli("recall", request, "--source", "documents", "--source", "helpers")
                self.assertEqual([row["reference"]["id"] for row in page["references"]], ["notes.md#L1", "scripts/labels.py"])
                self.put("notes.md", f"{lines[2]}\n")
                self.put("scripts/labels.py", f"LABELS = {{{lines[2]!r}: 1}}\n")
                page = self.cli("recall", request, "--source", "documents", "--source", "helpers")
                self.assertEqual((page["status"], page["total"]), ("EMPTY", 0))
        state = self.store.empty()
        state["stages"]["r1"] = dict(contract=dict(operation="पंप_जाँच", term="पंप ७ की जाँच", conditions={}))
        self.write(state)
        page = self.cli("recall", "पंप ७", "--source", "procedures")
        self.assertEqual([row["reference"]["id"] for row in page["references"]], ["पंप_जाँच"])

    def test_the_filter_of_a_passage_keeps_each_match_of_the_full_comparison(self):
        class Full(PassageMatch):
            def candidate(self, passage):
                return True

        names = ("पंप", "பம்பு", "পাম্প", "జనరేటర్", "מַשְׁאֵבָה", "مِضَخَّة", "ปั๊มน้ำ", "ポンプの停止", "水泵", "펌프", "насос", "kühl", "pumps")
        for name in names:
            for request in (name, name + " 3", name + "-3"):
                fast, full = PassageMatch([request]), Full([request])
                for other in names:
                    for line in (f"{other} 3", f"“{other}”", f"x·{other}—3", f"{other}\u200d", f"{other}_3 {name}", f"7 {other}"):
                        self.assertEqual(fast(line), full(line), (request, line))

    def test_the_reply_names_each_source_that_it_did_not_search(self):
        self.put("notes.md", "relay cabinet K-11\n")
        page = self.cli("recall", "Relay cabinet K-11 hums.")
        self.assertEqual((page["status"], page["total"]), ("EMPTY", 0))
        self.assertEqual([row["source"] for row in page["sources"]], list(operations.RECALL_SOURCES))
        for row in page["sources"][1:]:
            self.assertEqual((row["outcome"], row["total"]), ("not_searched", None))
        self.assertEqual(self.cli(*shlex.split(page["sources"][1]["search"])[1:])["total"], 1)
        self.cli("recall", "Relay cabinet K-11 hums.", "--source", "letters", success=False)
        cli.control(self.store, "/eng_sk_harness off")
        self.cli("recall", "Relay cabinet K-11 hums.", "--source", "documents", success=False)

    def test_an_error_in_one_source_keeps_the_other_sources(self):
        self.put("docs/good.md", "Relay cabinet K-11 has 4 slots.\n")
        self.put("docs/bad.md", b"\xff\xfe relay cabinet K-11")
        self.put("scripts/bad.py", "def (")
        outside = self.root / "outside.md"
        outside.write_text("Relay cabinet K-11 outside.\n", encoding="utf-8")
        (self.project / "docs/link.md").symlink_to(outside)
        (self.project / "docs/loop.md").symlink_to(self.project / "docs/loop.md")
        self.put(".engineering-skills/writing.json", '{"profile": "unknown"}')
        page = self.cli("recall", "Relay cabinet K-11", *("--source documents --source helpers --source preferences".split()))
        self.assertEqual([row["reference"]["id"] for row in page["references"]], ["docs/good.md#L1"])
        documents = self.source(page, "documents")
        self.assertEqual(documents["outcome"], "incomplete")
        for name in ("docs/bad.md", "docs/link.md (link leaves the project)", "docs/loop.md"):
            self.assertIn(name, documents["reason"])
        self.assertIn("scripts/bad.py", self.source(page, "helpers")["reason"])
        self.assertIn("writing-profile:project", self.source(page, "preferences")["reason"])
        page = self.cli("recall", "Relay cabinet K-11", "--source", "helpers")
        self.assertEqual((page["status"], page["references"]), ("INCOMPLETE", []))
        with patch.object(operations, "find_helpers", side_effect=OSError("disk")):
            page = operations.recall_page(self.store, self.store.snapshot(), "Relay cabinet K-11",
                                          sources=["helpers", "documents"])
        self.assertEqual((self.source(page, "helpers")["outcome"], page["total"]), ("incomplete", 1))

    def test_pages_over_documents_end_and_a_changed_file_ends_the_cursor(self):
        for number in range(3):
            self.put(f"docs/n{number}.md", "Dosing pump DP-3 again.\n" * 15)
        self.put(".hidden/secret.md", "Dosing pump DP-3\n")
        command = "eng_sk recall 'dosing pump DP-3' --source tasks --source documents --limit 20"
        self.open(self.PUMP)
        rows = self.pages(command)
        self.assertEqual(len(rows), 47)
        self.assertEqual({row["source"] for row in rows[:2]}, {"tasks"})
        first = self.cli(*shlex.split(command)[1:])
        self.assertEqual(first["next"].count("--source"), 2)
        self.put("docs/n1.md", "Dosing pump DP-3 again.\n" * 14)
        stale = self.cli(*shlex.split(first["next"])[1:], success=False)
        self.assertEqual((stale["status"], stale["references"]), ("UNKNOWN", []))
        self.assertEqual(len(self.pages(stale["next"])), 46)
        other = first["next"].replace(" --source documents", "")
        self.assertEqual(self.cli(*shlex.split(other)[1:], success=False)["status"], "UNKNOWN")

    def test_a_checkout_gives_its_files_and_an_ignored_project_gives_all(self):
        def git(folder, *arguments):
            subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True)

        git(self.project, "init", "-q")
        self.put(".gitignore", "build/\n")
        for name in ("build/a.md", "docs/a.md", "docs/B.MD", ".engineering-skills/runtime/a.md", "sub/a.md"):
            self.put(name, "Dosing pump DP-3\n")
        git(self.project / "sub", "init", "-q")

        def found():
            page = self.cli("recall", "dosing pump DP-3", "--source", "documents")
            return sorted(row["reference"]["id"].partition("#")[0] for row in page["references"])

        self.assertEqual(found(), ["docs/B.MD", "docs/a.md", "sub/a.md"])
        self.put("docs/a.md", "")
        self.assertEqual(found(), ["docs/B.MD", "sub/a.md"])
        shutil.rmtree(self.project / ".git")
        git(self.root, "init", "-q")
        (self.root / ".gitignore").write_text("project/\n", encoding="utf-8")
        self.assertEqual(found(), ["build/a.md", "docs/B.MD", "sub/a.md"])

    def test_a_preference_of_another_object_or_request_stays_out(self):
        state = self.open(self.PUMP, self.RELAY)
        for number, scope in enumerate((dict(object_id=self.PUMP), dict(object_id=self.RELAY), dict(field="flow"),
                                        dict(request_id="task-0"), dict(request_id="task-1"))):
            state["decision_preferences"][digest(scope)] = dict(
                scope=scope, preference="ask", actor=self.store.actor, session=None, revision=number)
        self.write(state)
        page = self.cli("recall", "dosing pump DP-3", "--source", "preferences")
        self.assertEqual({row["reference"]["revision"] for row in page["references"]}, {0, 2, 3})
        page = self.cli("recall", "dosing pump DP-3", "--source", "preferences", "--task", "task-1")
        self.assertEqual({row["reference"]["revision"] for row in page["references"]}, {0, 2, 3, 4})

    def test_the_caller_sets_the_number_of_references(self):
        self.put("docs/log.md", "Dosing pump DP-3 again.\n" * 450)

        def page(*options, **expected):
            return self.cli("recall", "dosing pump DP-3", "--source", "documents", *options, **expected)

        for options, count, limit in (((), 40, None), (("--limit", "200"), 200, "200"), (("--limit", "3"), 3, "3"), (("--limit", "449"), 449, "449"),
                                      (("--limit", "450"), 450, None), (("--limit", "all"), 450, None)):
            with self.subTest(options=options):
                reply = page(*options)
                self.assertEqual((reply["total"], len(reply["references"])), (450, count))
                if count == 450:
                    self.assertIsNone(reply["next"])
                    continue
                words = shlex.split(reply["next"])
                self.assertEqual(words[words.index("--limit") + 1] if "--limit" in words else None, limit)
                self.assertEqual(self.cli(*words[1:])["offset"], count)
        for limit in ("0", "-2", "1.5", "every", ""):
            with self.subTest(limit=limit):
                reply = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"), "recall", "pump", "--limit=" + limit],
                                       cwd=self.project, capture_output=True, text=True, timeout=15, check=False)
                self.assertNotEqual(reply.returncode, 0)
                self.assertIn("limit must be a positive number or all", reply.stdout + reply.stderr)

    def test_required_rows_reach_a_search_of_another_source(self):
        self.approve("plain")
        page = self.cli("recall", "dosing pump DP-3", "--source", "documents")
        self.assertEqual((page["status"], page["total"], len(page["required"])), ("EMPTY", 0, 1))

    def knowledge(self, aliases, count):
        """Point the knowledge search to invented databases."""
        folder = self.root / "collections"
        folder.mkdir()
        (self.root / "empty").mkdir()
        for alias in aliases:
            with closing(sqlite3.connect(folder / (alias + ".sqlite3"))) as db:
                for name in ("schema.sql", "ontology.sql", "discovery.sql"):
                    db.executescript((ROOT / "kb" / name).read_text(encoding="utf-8"))
                for number in range(count):
                    pin = digest([alias, number])
                    db.execute("INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,"
                               "discovery_status,text_status,ocr_status,updated_at) VALUES(?,'e',?,'pdf','Invented','ready',"
                               "'extracted_text','not_applicable','t')", (f"s{number}", pin))
                    db.execute("INSERT INTO discovery_record(discovery_id,source_id,edition_id,source_sha256,source_kind,"
                               "locator,page_number,language,content,discovery_status,text_status,ocr_status,created_at) "
                               "VALUES(?,?,'e',?,'pdf','page 1',1,'en',?,'ready','extracted_text','not_applicable','t')",
                               (f"d{number}", f"s{number}", pin, f"dosing pump DP-3 note {number}"))
                db.commit()
        (folder / "catalog.json").write_text(json.dumps({**{alias: alias + ".sqlite3" for alias in aliases},
                                                         "gone": "gone.sqlite3"}), encoding="utf-8")
        import mcp_catalog

        change = patch.object(mcp_catalog, "launch_paths", return_value=(folder / "catalog.json", self.root / "empty"))
        change.start()
        self.addCleanup(change.stop)
        return folder

    def test_knowledge_pages_continue_after_the_local_rows(self):
        folder = self.knowledge(("first", "second"), 23)
        self.put("notes.md", "Dosing pump DP-3\n" * 7)

        def page(after=None, limit=20):
            return operations.recall_page(self.store, self.store.snapshot(), "Review the dosing pump DP-3.",
                                          sources=["documents", "knowledge"], after=after, limit=limit)

        reply, rows, cursors = page(), [], []
        self.assertEqual(reply["total"], 7 + 46)
        while True:
            self.assertEqual(reply["offset"], len(rows))
            rows += reply["references"]
            if not reply["next"]:
                break
            cursors.append(shlex.split(reply["next"])[-1])
            reply = page(cursors[-1])
        self.assertEqual(len({row["reference"]["id"] for row in rows}), 53)
        for limit in (operations.RECALL_PAGE, "all"):
            whole = page(limit=limit)
            self.assertEqual((whole["references"], whole["next"]), (rows, None))
        self.assertEqual([row["source"] for row in rows[:8]], ["documents"] * 7 + ["knowledge"])
        found = rows[-1]
        self.assertRegex(found["reference"]["id"], r"^(first|second)/discovery/d\d+$")
        self.assertEqual(found["expand"]["tool"], "discovery_record")
        state = self.source(reply, "knowledge")
        self.assertEqual(state["outcome"], "incomplete")
        self.assertIn("gone (", state["reason"])
        with closing(sqlite3.connect(folder / "first.sqlite3")) as db:
            db.execute("DELETE FROM discovery_record WHERE discovery_id='d3'")
            db.commit()
        self.assertEqual(page(cursors[0])["status"], "UNKNOWN")
        cli.control(self.store, "/eng_sk_mcp disable engineering-knowledge")
        state = self.source(page(), "knowledge")
        self.assertEqual((state["outcome"], state["total"]), ("unavailable", 0))

    def test_a_recall_names_the_database_that_it_does_not_read(self):
        self.knowledge(("first",), 1)

        def state():
            reply = operations.recall_page(self.store, self.store.snapshot(), "dosing pump DP-3", sources=["knowledge"])
            return self.source(reply, "knowledge")

        self.assertNotIn("databases", state())
        self.put(".engineering-skills/storage.json", json.dumps(dict(main="postgresql", read=["postgresql"], profile="desk")))
        self.assertEqual([(row["database"], row["outcome"]) for row in state()["databases"]], [("postgresql", "unavailable")])
        self.put(".engineering-skills/storage.json", json.dumps(dict(main="postgresql", read=["sqlite", "postgresql"], profile="desk")))
        found = state()
        self.assertEqual([(row["database"], row["outcome"]) for row in found["databases"]],
                         [("sqlite", found["outcome"]), ("postgresql", "not read")])
        self.assertIn("SQLite only", found["databases"][1]["reason"])

    def test_a_knowledge_search_without_a_match_names_its_causes(self):
        folder = self.knowledge(("first",), 3)

        def recall(text, sources=("knowledge",), **more):
            return operations.recall_page(self.store, self.store.snapshot(), text, sources=list(sources), **more)

        found = recall("dosing pump DP-3")
        self.assertEqual((found["total"], "recovery" in found), (3, False))
        self.assertNotIn("recovery", recall("planet carrier", ("documents",)))
        with closing(sqlite3.connect(folder / "first.sqlite3")) as db:
            db.execute("UPDATE discovery_source SET text_status='no_native_text',ocr_status='pending' WHERE source_id='s1'")
            db.execute("DELETE FROM discovery_record WHERE source_id='s1'")
            db.commit()
        for limit in (operations.RECALL_PAGE, "all"):
            reply = recall("planet carrier", limit=limit)
            causes = {(row["kb"], row["cause"]) for row in reply["recovery"]["causes"]}
            self.assertLessEqual({("first", "extraction-failed"), ("gone", "catalogue-unavailable")}, causes)
            self.assertEqual((reply["total"], reply["references"], reply["recovery"]["page"]["total"]), (0, [], 0))
            self.assertNotIn("earlier_work", reply["recovery"])
        (folder / "catalog.json").write_text(json.dumps({"gone": "gone.sqlite3"}), encoding="utf-8")
        reply = recall("planet carrier")
        self.assertEqual({row["cause"] for row in reply["recovery"]["causes"]}, {"catalogue-unavailable"})
        self.assertIn("gone", {row["kb"] for row in reply["recovery"]["causes"]})
        self.assertEqual(self.source(reply, "knowledge")["outcome"], "unavailable")

    def test_the_rest_of_a_long_recovery_has_a_command_and_a_call(self):
        from mcp_catalog import coordinator
        from resources import query

        folder, count = self.knowledge(("first",), 1), 7
        with closing(sqlite3.connect(folder / "first.sqlite3")) as db:
            for number in range(count):
                db.execute("INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,discovery_status,"
                           "text_status,ocr_status,updated_at) VALUES(?,'e',?,'pdf','Scan','ready','no_native_text','pending','t')",
                           (f"scan{number}", digest(number)))
            db.commit()

        def documents(recovery):
            return [row["source_id"] for cause in recovery["causes"] if cause["kb"] == "first" for row in cause.get("documents", ())]

        def recall(limit, text="planet carrier"):
            return operations.recall_page(self.store, self.store.snapshot(), text, sources=["knowledge"], limit=limit)

        first = recall(3)["recovery"]
        self.assertEqual(documents(first), ["scan0", "scan1", "scan2"])
        words = shlex.split(first["rest"]["command"])
        self.assertEqual((words[words.index("--limit") + 1], words[words.index("--source") + 1]), ("all", "knowledge"))
        with contextlib.chdir(self.project), contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main(words[1:])
        whole = json.loads(output.getvalue())["recovery"]
        self.assertEqual(documents(whole), [f"scan{number}" for number in range(count)])
        self.assertNotIn("rest", whole)
        self.assertNotIn("rest", recall(count)["recovery"])
        seen, part = documents(first), first["rest"]
        with coordinator(None, query, project=self.store.project, session_id=self.store.session) as (call, _):
            while part:
                found = call(None, part["tool"], part["arguments"])["recovery"]
                seen += documents(found)
                offsets = [row["next_offset"] for row in found["causes"] if row.get("next_offset")]
                part = offsets and dict(part, arguments=dict(part["arguments"], recovery_offset=offsets[0]))
        self.assertEqual(seen, documents(whole))

    def test_a_provision_of_a_long_page_and_of_twelve_sources_is_complete(self):
        names = [f"base{number:02}" for number in range(12)]
        folder = self.knowledge(names, 1)
        text = "dosing pump DP-3 " + "x" * 25_000 + " end"
        with closing(sqlite3.connect(folder / "base11.sqlite3")) as db:
            db.execute("UPDATE discovery_record SET content=?", (text,))
            db.commit()
        spec = dict(kb="base11", kind="discovery", record_id="d0", term="dosing pump DP-3")
        found = operations.evidence(dict(aliases=names, term="dosing pump DP-3", source="S", evidence_requirements=dict(note=spec)), {}, store=self.store)
        self.assertEqual(len(found["aliases"]), 12)
        self.assertEqual(found["catalog_gaps"], [])
        provision, = found["required_evidence"][0]["provisions"]
        self.assertEqual(provision["content_sha256"], digest(text))

    def test_failed_inventory_continuation_retains_provision_and_recovers(self):
        names = [f"base{number:02}" for number in range(81)]
        self.knowledge(names, 1)
        contract = dict(aliases=names, term="DP-3", source="fixture",
                        evidence_requirements={
                            "first": dict(kb=names[0], kind="discovery", record_id="d0", term="DP-3"),
                            "last": dict(kb=names[-1], kind="discovery", record_id="d0", term="DP-3"),
                        })
        catalogue_evidence = operations.catalogue_evidence
        inventory_calls = []

        def fail_second_page(call, *args, **kwargs):
            def bound_call(context, tool, parameters):
                if tool == "list_kbs":
                    inventory_calls.append(parameters)
                    if parameters.get("offset") == 80:
                        raise ValueError("fixture continuation failure")
                return call(context, tool, parameters)

            return catalogue_evidence(bound_call, *args, **kwargs)

        with patch.object(operations, "catalogue_evidence", side_effect=fail_second_page):
            partial = operations.evidence(contract, {}, store=self.store)
        self.assertEqual([row["kb"] for row in partial["aliases"]], names[:80])
        first, last = partial["required_evidence"]
        self.assertEqual(first["status"], "PASS")
        self.assertEqual((last["status"], last["lookup_status"]), ("UNKNOWN", "alias_unprobed"))
        coverage = partial["inventory_coverage"]
        self.assertEqual(coverage["diagnostic"], "inventory continuation failed: ValueError")
        self.assertEqual(last["next_lookup"], coverage["next_lookup"])
        self.assertEqual(last["restart_lookup"], coverage["restart_lookup"])
        self.assertEqual(inventory_calls, [
            dict(detail="references", aliases=names, reply_bytes=0),
            last["next_lookup"]["arguments"],
        ])
        self.assertNotIn("inventory_recovery", partial)
        recovered = operations.evidence(contract, {}, store=self.store)
        self.assertEqual([row["kb"] for row in recovered["aliases"]], names)
        self.assertEqual([row["status"] for row in recovered["required_evidence"]], ["PASS", "PASS"])
        self.assertEqual(recovered["required_evidence"][0]["provisions"], first["provisions"])
        self.assertEqual(recovered["catalog_gaps"], [])

    def test_an_unavailable_source_gives_the_cause_of_the_server(self):
        self.knowledge(("first",), 1)
        spec = dict(kb="gone", kind="discovery", record_id="d0", term="DP-3")
        found = operations.evidence(dict(aliases=["first", "gone"], term="DP-3", source="S", evidence_requirements=dict(note=spec)), {}, store=self.store)
        self.assertRegex(found["required_evidence"][0]["reason"], "^source unavailable or unpinned: gone: .+; .+")
        required = operations.evidence(dict(aliases=["gone"], term="DP-3", source="S", require_search=True), {}, store=self.store)
        self.assertRegex(" ".join(required["catalog_gaps"]), "^gone: .+; .+")
        optional = operations.evidence(dict(aliases=["gone"], term="DP-3", source="S"), {}, store=self.store, procedure_revision="r1")
        self.assertRegex(optional["catalog_gaps"][0], r"^knowledge source gone: [a-z_]+ \(.+; .+\)\. The result uses no record of it\.")

    def test_a_knowledge_match_of_a_corrected_word_names_the_corrected_text(self):
        import search_index

        folder = self.knowledge(("first", "second"), 1)

        def store(alias, *texts):
            with closing(sqlite3.connect(folder / (alias + ".sqlite3"))) as db:
                db.executescript("""
                    INSERT OR IGNORE INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
                    INSERT OR IGNORE INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','doc','v1','fixture','urn:g');
                    INSERT OR IGNORE INTO document_section(section_id,edition_id,locator) VALUES('sec','e','all');
                """)
                db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_text,statement_kind,scope,limits,status,"
                               "acquisition) VALUES(?,'sec',?,'definition','','','active','fixture')",
                               [(f"{alias}-{number}", text) for number, text in enumerate(texts)])
                db.commit()
            search_index.build_index(folder / (alias + ".sqlite3"))

        def recall(text):
            return operations.recall_page(self.store, self.store.snapshot(), text, sources=["knowledge"])

        store("first", "The reported value of the account.", "The value has a unit.")
        store("second", "The harbor crane.")
        reply = recall("valve")
        reasons = [row["match"]["reason"] for row in reply["references"]]
        self.assertEqual(reply["total"], 2)
        self.assertTrue(all('a match of the corrected text "value" and not of the typed text' in reason for reason in reasons), reasons)
        self.assertIn("corrected word", reply["recovery"]["text"])
        self.assertNotIn("corrected", json.dumps(recall("value")["references"]))

    def test_a_knowledge_record_that_cannot_be_read_keeps_its_place(self):
        self.knowledge(("first",), 30)
        self.put("notes.md", "Dosing pump DP-3\n" * 13)
        import discovery

        whole = discovery.describe_discoveries
        with patch.object(discovery, "describe_discoveries", lambda *arguments: [
                row for row in whole(*arguments) if row["discovery_id"] not in {"d2", "d15"}]):
            rows, after = [], None
            while True:
                reply = operations.recall_page(self.store, self.store.snapshot(), "dosing pump DP-3",
                                               sources=["documents", "knowledge"], after=after, limit=20)
                self.assertEqual(reply["offset"], len(rows))
                rows += reply["references"]
                if not reply["next"]:
                    break
                after = shlex.split(reply["next"])[-1]
        self.assertEqual((len(rows), len({row["reference"]["id"] for row in rows})), (43, 43))
        self.assertEqual({row["reference"]["id"] for row in rows if row["reference"]["digest"] is None},
                         {"first/discovery/d2", "first/discovery/d15"})


if __name__ == "__main__":
    unittest.main()

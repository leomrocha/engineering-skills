"""Checks for captured observations recovered from exact private journal revisions."""

from contextlib import closing
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from harness import capture, dreamon, dreamon_evidence, dreamon_run, operations, reported_work
from harness.state import Store, digest
from tests import test_engine_loop as fixture


class JournalEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.store = SimpleNamespace(key="project-key", actor="actor", session="session")
        self.state = {"reported_work": {}}

    def journal(self, name, *revisions, **changes):
        ident = "reported:" + name
        self.state["reported_work"][ident] = dict(
            project=self.store.key, actor=self.store.actor, session=self.store.session,
            revisions=[dict(revision=n, recorded_at=n, given=given) for n, given in enumerate(revisions, 1)],
        ) | changes
        return ident

    def link(self, ident, revision=1, ref="1:3", **kwargs):
        return dict(request=ident, revision=revision, log_ref=ref,
                    event_id=reported_work.event_key(self.store, ident, revision), **kwargs)

    def finding(self, *links, **fields):
        refs = [link["log_ref"] for link in links]
        return dict(id=refs[0] if refs else "unrelated", journal=list(links), refs=refs,
                    evidence=refs + [link["event_id"] for link in links], **fields)

    def recover(self, *links, **fields):
        return dreamon_evidence.enrich(self.store, self.finding(*links, **fields), self.state)

    def test_four_causes_one_parent_and_no_inferred_target_commit_or_time(self):
        failures = [dict(failure="failure " + str(i), cause="cause " + str(i), correction="correction " + str(i))
                    for i in range(4)]
        ident = self.journal("environment", dict(failures=failures, files=["first.py", "second.py"]))
        link = self.link(ident, capture_count=4)
        result = self.recover(link)
        self.assertEqual(result["id"], "1:3")
        self.assertEqual(result["observation_gaps"], [])
        self.assertEqual([row["reported_cause"] for row in result["observations"]], [item["cause"] for item in failures])
        self.assertEqual(len({row["id"] for row in result["observations"]}), 4)
        for index, item in enumerate(result["observations"]):
            self.assertEqual(item["source"], dict(project=self.store.key, record_id=ident, revision=1,
                                                  observation_index=index, log_ref="1:3"))
            self.assertEqual(item["evidence"], ["1:3", link["event_id"]])
            self.assertEqual(item["prior_remedy"]["claim"], failures[index]["correction"])
            self.assertEqual(item["correction_status"], "reported")
            self.assertEqual(item["verification_receipts"], [])
            self.assertIsNone(item["scope"]["component"])
            for field in ("target", "commit", "time"):
                self.assertIsNone(item[field])
        self.assertEqual(result, self.recover(link))

    def test_single_file_attribution_and_claim_only(self):
        ident = self.journal("capture", dict(failures=[{"failure": "missing optional configuration",
                                                        "correction": "guard the reader"}],
                                            files=["harness/dreamon_run.py"], checks={"passed": ["a test"]}))
        row, = self.recover(self.link(ident, ref="1:10"))["observations"]
        self.assertEqual(row["scope"]["component"], "harness/dreamon_run.py")
        self.assertEqual(row["correction_status"], "reported")
        self.assertEqual(row["verification_receipts"], [])
        self.assertEqual(row["authority"], "NONE")
        self.assertIsNone(row["target"])

    def test_unrelated_row_and_missing_cause_independent(self):
        unrelated = self.finding(text="independent record")
        self.assertIs(dreamon_evidence.enrich(self.store, unrelated, self.state), unrelated)
        ident = self.journal("partial", dict(files=["../other/project.py"], failures=["no saved output"]))
        row, = self.recover(self.link(ident))["observations"]
        self.assertEqual(row["statement"], "no saved output")
        for field in ("reported_cause", "prior_remedy"):
            self.assertIsNone(row[field])
        self.assertIsNone(row["scope"]["component"])
        self.assertEqual(row["correction_status"], "missing")

    def test_capture_counts_only_new_failures_and_retains_source_index(self):
        ident = self.journal("new", dict(failures=["one"]),
                             dict(failures=[dict(failure="one", correction="documented"), "two"]))
        first, = self.recover(self.link(ident))["observations"]
        second, = self.recover(self.link(ident, 2, capture_count=1))["observations"]
        self.assertEqual(first["source"]["revision"], 1)
        self.assertIsNone(first["prior_remedy"])
        self.assertEqual(second["source"]["revision"], 2)
        self.assertEqual(second["source"]["observation_index"], 1)
        self.assertNotEqual(first["id"], second["id"])

    def test_duplicate_reference_keeps_one_observation_with_stable_identity(self):
        ident = self.journal("repeat", dict(failures=["one"]))
        alias = self.link(ident, ref="1:4")
        original, = self.recover(self.link(ident), alias)["observations"]
        repeated, = self.recover(alias)["observations"]
        self.assertEqual(original["id"], repeated["id"])
        self.assertEqual(original["source"]["log_ref"], "1:3")

    def test_missing_stale_foreign_and_count_mismatch_preserve_independent_observation(self):
        foreign = self.journal("foreign", dict(failures=["secret"]), session="other session")
        own = self.journal("owned", dict(failures=["own failure"]))
        result = self.recover(
            self.link("reported:missing", ref="1:1"), self.link(own, 2, ref="1:2"),
            self.link(foreign, ref="1:3"), self.link(own, ref="1:4", capture_count=4),
            self.link(own, ref="1:5"), unresolved_journal_refs=["1:6"],
        )
        self.assertEqual([gap["log_ref"] for gap in result["observation_gaps"]], ["1:1", "1:2", "1:3", "1:4", "1:6"])
        self.assertEqual([row["statement"] for row in result["observations"]], ["own failure"])
        self.assertEqual(result["id"], "1:1")

    def test_wrong_event_id_preserves_unresolved_row(self):
        ident = self.journal("forged", dict(failures=["unavailable"]))
        link = self.link(ident) | {"event_id": "different-event"}
        result = self.recover(link)
        self.assertEqual(result["observations"], [])
        self.assertEqual(result["observation_gaps"], [{"log_ref": "1:3", "reason": "journal link has no matching capture event"}])

    def test_ambiguous_prior_occurrence_does_not_hide_unambiguous_failure(self):
        ident = self.journal("ambiguous", dict(failures=["one"]),
                             dict(failures=["one", {"failure": "one", "correction": "claimed correction"}, "two"]))
        result = self.recover(self.link(ident, 2, capture_count=2))
        self.assertEqual(result["observation_gaps"][0]["count"], 1)
        row, = result["observations"]
        self.assertEqual(row["source"]["observation_index"], 2)

    def test_pinned_review_supplies_observation_scope_and_receipts(self):
        ident = self.journal("review", dict(failures=[{"failure": "omission", "correction": "retain log"}]))
        source = self.recover(self.link(ident))
        observation, = source["observations"]
        scope = dict(component="harness/dreamon_run.py", requirement="optional config", revision="123",
                     conditions={"configuration_present": False}, discipline="software engineering",
                     units="count", operation="read configuration", timing="before log access", protocol_revision="1")
        receipt = dict(scope=scope, evidence="tmp/check.json#2", result="PASS")
        updated = dreamon_evidence.apply_reviews(source, [
            dict(observation_id=observation["id"], scope=scope, remedy_scope=scope, evidence="tmp/review.json",
                 verification_receipts=[receipt, receipt]),
        ])
        result, = updated["observations"]
        self.assertEqual(result["scope"], scope)
        self.assertEqual(result["prior_remedy"]["scope"], scope)
        self.assertEqual(result["verification_receipts"], [dict(receipt, evidence=[receipt["evidence"]])])
        self.assertEqual(result["scope_conflicts"], [])
        self.assertEqual(result["authority"], "NONE")
        self.assertEqual(result["source"], observation["source"])
        self.assertEqual(observation["verification_receipts"], [])

    def test_review_preserves_different_scope_and_conflicting_receipts(self):
        ident = self.journal("review", dict(files=["harness/dreamon_run.py"], failures=["omission"]))
        source = self.recover(self.link(ident))
        observation, = source["observations"]
        scope = dict(component="harness/workflow_usage.py")
        receipt = dict(scope=scope, evidence="tmp/check.json#2", result="PASS")
        updated = dreamon_evidence.apply_reviews(source, [
            dict(observation_id=observation["id"], scope=scope, evidence="tmp/review.json",
                 verification_receipts=[receipt, dict(receipt, result="FAIL")]),
        ])
        result, = updated["observations"]
        self.assertEqual(result["scope"]["component"], "harness/dreamon_run.py")
        self.assertEqual(result["scope_conflicts"][0]["review"], "harness/workflow_usage.py")
        self.assertEqual([row["result"] for row in result["verification_receipts"]], ["PASS", "FAIL"])

    def test_review_rejects_bad_links_and_unauthorized_fields(self):
        ident = self.journal("review", dict(failures=["omission"]))
        source = self.recover(self.link(ident))
        observation, = source["observations"]
        good = dict(observation_id=observation["id"], evidence="tmp/review.json")
        for review in (
            [dict(good, observation_id="different-observation")],
            [good, good],
            [dict(good, evidence="../other/review.json")],
            [dict(good, authority="APPLY")],
            [dict(good, remedy_scope={})],
            [dict(good, scope={"different_scope": "wrong"})],
            [dict(good, scope={"constraints": 17})],
            [dict(good, scope={"conditions": {"reading": {"private": True, "value": "fixture secret"}}})],
            [dict(good, verification_receipts=[{"result": "VERIFIED"}])],
        ):
            with self.subTest(review=review), self.assertRaises(ValueError):
                dreamon_evidence.apply_reviews(source, review)
        self.assertEqual(source["observations"][0]["verification_receipts"], [])

    def test_import_keeps_available_observations_when_nested_scope_is_restricted(self):
        scope = {"component": "fixture", "conditions": {"setup": {"permitted": False, "text": "hidden setup"}}}
        ident = self.journal("restricted", dict(failures=[{"failure": "omission", "scope": scope},
                                                        {"failure": "independent failure"}]))
        first, second = self.recover(self.link(ident))["observations"]
        self.assertIsNone(first["scope"]["conditions"])
        self.assertIn("scope_gap", first)
        self.assertEqual(second["statement"], "independent failure")
        self.assertNotIn("hidden setup", str(first))

    def test_review_isolates_the_invalid_observation_and_keeps_known_scope(self):
        ident = self.journal("partial", dict(failures=[
            {"failure": "omission", "scope": {"component": "caller", "constraints": {"edition": "R1"}}},
            {"failure": "independent failure"}]))
        source = self.recover(self.link(ident, capture_count=2))
        first, second = source["observations"]
        self.assertEqual(first["scope"]["component"], "caller")
        self.assertEqual(first["scope"]["constraints"], {"edition": "R1"})
        self.assertNotIn("unknown_scope_constraints", first)
        revised = dreamon_evidence.apply_reviews(source, [
            dict(observation_id=first["id"], evidence="../hidden.txt"),
            dict(observation_id=second["id"], evidence="review.json", scope={"component": "independent"}),
        ], strict=False)
        self.assertEqual(revised["observations"][1]["scope"]["component"], "independent")
        self.assertEqual(revised["observation_review_gaps"][0]["observation_id"], first["id"])
        with patch("harness.policy.resolve", return_value={"harness": True, "locations": ["local"]}):
            alternate, = dreamon_evidence.unlinked_observations(self.store, self.state, {second["id"]})
        self.assertIsNone(alternate["source"]["log_ref"])
        self.assertEqual(alternate["id"], first["id"])

    def test_owner_proof_matches_final_scope_and_isolates_malformed_registration(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(root / "state")}):
                store = Store(root)
                self.store = store
                ident = self.journal("scoped", dict(failures=[{"failure": "wrong count", "correction": "measure again"}]))
                source = self.recover(self.link(ident))
                observation, = source["observations"]
                scope = dict(requirement="count one object", component="fixture", revision="R1",
                             conditions={"fixture": "assembled"}, constraints={"installation": {"disposable": False}})
                item = dict(discipline="software", subject=scope["component"], requirement=scope["requirement"],
                            conditions=scope["conditions"], constraints=scope["constraints"],
                            software=dict(revision=scope["revision"],
                                tickets=[dict(id="count", test="count", expected=1)]))

                def count():
                    return 1

                different = dict(item, constraints={"installation": {"disposable": True}})
                with self.assertRaisesRegex(ValueError, "wrong check scope"):
                    dreamon_evidence.observe_check(store, observation["id"], scope, different, "count", "wrong", count)
                key = dreamon_evidence.observe_check(store, observation["id"], scope, item, "count", "first", count)
                state = store.snapshot()
                proof = state["dreamon_checks"][key]
                malformed = {k: v for k, v in proof.items() if k != "execution"} | {"scope": []}
                state["dreamon_checks"][digest(malformed)] = malformed | {"execution": proof["execution"]}
                unresolved = dreamon_evidence.finalize_checks(store, state, source)
                receipt, = unresolved["observations"][0]["verification_receipts"]
                self.assertEqual(receipt["properties"]["applicability"], "UNKNOWN")
                dreamon_evidence.apply_reviews(source, [
                    dict(observation_id=observation["id"], scope=scope, remedy_scope=scope, evidence="fixture.json")
                ])
                final = dreamon_evidence.finalize_checks(store, state, source)
                receipt, = final["observations"][0]["verification_receipts"]
                self.assertEqual(receipt["properties"]["applicability"], "MATCH")
                self.assertEqual(receipt["result"], "PASS")
                self.assertEqual(dreamon_evidence.finalize_checks(store, state, final), final)

                def count():
                    raise RuntimeError("unavailable")

                dreamon_evidence.observe_check(store, observation["id"], scope, item, "count", "second", count)
                final = dreamon_evidence.finalize_checks(store, store.snapshot(), source)
                self.assertCountEqual([r["result"] for r in final["observations"][0]["verification_receipts"]],
                                      ["PASS", "FAIL"])

    def test_capture_compaction_and_sqlite_replay_add_one_parent_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "project"
            root.mkdir()
            with patch.dict(os.environ, {"XDG_STATE_HOME": str(Path(directory) / "state")}):
                store = Store(root)
                capture.turn_on(store)
                reported_work.record(
                    store, dict(id="replay", failures=["first failure", "second failure"]),
                    private_text=re.compile(r"a^"), allowed=lambda state: None, command=str,
                )
                self.assertEqual(capture.collect(store, dispatch=False)["collected"], 1)
                self.assertEqual(capture.collect(store, dispatch=False)["collected"], 0)
                errors = []
                with closing(dreamon_run.database(store, write=True)) as db:
                    first, new = dreamon_run.read_inputs(db, store, ("project",), True, errors)
                    self.assertEqual(errors, [])
                    self.assertEqual(len(first), 1)
                    self.assertEqual(len(new), 1)
                    self.assertEqual(len(new[0]["observations"]), 2)
                    db.commit()
                    repeated, new = dreamon_run.read_inputs(db, store, ("project",), True, errors)
                    self.assertEqual(errors, [])
                    self.assertEqual(repeated, first)
                    self.assertEqual(new, [])
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM work").fetchone()[0], 1)
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)


class JournalConstraintProjectionTests(fixture.EngineCase):
    def test_available_observations_map_while_restricted_scope_stays_open(self):
        store = Store(self.root)
        store.base = self.base / "state"
        capture.turn_on(store, "_local/project-log")
        scope = dict(component="harness/torque.py", requirement="Compare the limit", revision=self.head,
                     conditions={"torque": 60})
        restriction = "No disposable installation or installer changes"
        structured = {"edition": "R1", "operation": {"offline": True}}
        partial = {**scope, "conditions": None, "constraints": restriction}
        denied = {**structured, "withheld": {"permitted": False, "text": "hidden constraint"}}
        conflicting = {**scope, "edition": "R2", "constraints": structured}
        operations.record_work(store, dict(id="constraints", failures=[
            dict(failure=f"failure {index}", cause="comparison", scope=value)
            for index, value in enumerate((dict(scope, constraints=restriction),
                                           dict(scope, constraints=structured),
                                           dict(scope, constraints=denied), partial, conflicting))]))
        dreamon_run.command(store, ["capture", "engine"])

        def consolidate():
            reply = dreamon_run.command(store, ["consolidate", "engine"])
            self.assertFalse(reply.get("missing"), reply)
            return dreamon_run.command(store, ["review", "engine"])["pending"]

        rows = consolidate()
        effects = {row["journal_links"][0]["index"]: row for row in rows if row.get("journal_links")}
        self.assertEqual(set(effects), {0, 1})
        self.assertEqual(effects[0]["scope"]["constraints"], restriction)
        self.assertEqual(effects[1]["scope"]["constraints"], structured)
        parent, = [row for row in rows if row.get("journal") and row["observations"]]
        restricted, incomplete, conflict = parent["observations"]
        self.assertEqual([row["target"] for row in parent["observations"]], ["harness"] * 3)
        self.assertEqual(restricted["scope"]["constraints"], structured)
        self.assertEqual(restricted["unknown_scope_constraints"], ["constraints"])
        self.assertNotIn("hidden constraint", repr(rows))
        self.assertEqual(incomplete["mapping_gap"], "missing conditions")
        self.assertEqual(conflict["scope_conflicts"][0]["field"], "edition")

        path = self.root / dreamon.loop_folder(store, "engine") / "investigations" / (parent["investigation_id"] + ".json")
        path.parent.mkdir()
        path.write_text(json.dumps(dict(finding_revision=parent["finding_revision"], observation_reviews=[
            dict(observation_id=incomplete["id"], scope={"conditions": scope["conditions"]}, evidence="tests/test_torque.py")
        ])))
        rows = consolidate()
        self.assertEqual({row["journal_links"][0]["index"] for row in rows if row.get("journal_links")}, {0, 1, 3})
        parent, = [row for row in rows if row.get("journal") and row["observations"]]
        self.assertEqual([row["id"] for row in parent["observations"]], [restricted["id"], conflict["id"]])

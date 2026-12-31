"""Qualify candidate proposals against synthetic committed logbook entries."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from engineering.test_logbook import CONFIG, PKG, SCRIPT, citation_database, log


class Phase1Improvement(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name)
        self.root = self.base / "log"
        self.reader = self.base / "reader.json"
        self.reader.write_text(json.dumps(CONFIG))
        self.snapshot = citation_database(self.base / "fixture.sqlite3", "Fixture page 1")
        self.expectations = PKG / "tmp/phase-1/I8/expected.json"
        self.expectation_pin = log.digest(self.expectations.read_bytes()) if self.expectations.is_file() else None
        self.registry_pin = log.digest((PKG / "contracts/capabilities.json").read_bytes())
        self.cli("init", "--reader", self.reader, "--reserve", 0,
                 "--kb", self.snapshot, "--kb-sha256", log.digest(self.snapshot.read_bytes()))

    def cli(self, *args, data=None):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPT, self.root, *map(str, args)],
            input=json.dumps(data), text=True, capture_output=True, timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def append(self, kind, **fields):
        return self.cli("append", data=dict(kind=kind, author="Fixture", text="Synthetic input",
                                            conditions={"condition": "nominal"}, **fields))["ref"]

    def candidate(self, ref):
        state_path = self.root / "state.json"
        state = json.loads(state_path.read_bytes())
        before = {path.relative_to(self.base): log.digest(path.read_bytes())
                  for path in self.base.rglob("*") if path.is_file()}
        with (patch.object(sys, "argv", [str(SCRIPT), str(self.root), "candidate", ref]),
              patch.object(log, "directory", wraps=log.directory) as lock,
              patch.object(log, "dispatch", side_effect=AssertionError("candidate dispatched")) as dispatch):
            entry = log.main()
            lock.assert_called_once_with(self.root, shared=True)
            dispatch.assert_not_called()
        after = {path.relative_to(self.base): log.digest(path.read_bytes())
                 for path in self.base.rglob("*") if path.is_file()}
        self.assertEqual(after, before)
        current_state = json.loads(state_path.read_bytes())
        self.assertEqual(current_state, state)
        self.assertEqual(current_state["jobs"], state["jobs"])
        if self.expectation_pin is not None:
            self.assertEqual(log.digest(self.expectations.read_bytes()), self.expectation_pin)
        self.assertTrue({"state", "entry", "batch", "results", "absent"} <= entry.keys())
        self.assertEqual(entry["original_sha256"], log.digest(log.encode(entry["entry"])))
        self.assertEqual(entry["proposal"]["authority"], "NONE")
        return entry

    def comparison(self, basis, *, proof="verified", **fields):
        reviewed = dict(basis, status="PASS", registry_sha256=self.registry_pin, **fields)
        outcome = "Fixture comparison passed"
        ref = self.append("test", candidate="skill", replay_tests=["fixture_test"],
                          outcome=outcome, refs={"i8": reviewed})
        pin = self.candidate(ref)["original_sha256"]
        test_ref = f"fixture-test:{ref}"
        if proof != "bare":
            artifact = log.encode(dict(case_ref=ref, case_sha256=pin, observed=outcome, comparison=reviewed))
            evidence_path = self.base / f"{self.root.name}-case-{ref.replace(':', '-')}.json"
            if proof == "different artifact":
                artifact = log.encode(dict(unrelated_case=ref))
            evidence_path.write_bytes(artifact)
            sha256 = log.digest(artifact)
            with log.directory(self.root) as fd:
                # Set up a completed synthetic handoff. The normal result writer checks and records its evidence.
                store = log.load(fd)
                batch = str(len(store.state["jobs"]) + 1)
                handoff = log.encode(dict(skill_candidates=[{"ref": ref}], knowledge_candidates=[]))
                store.put(f"handoff-{batch}.json", handoff)
                store.state["jobs"][batch] = dict(state="success", handoff=log.digest(handoff),
                                                  segments=[int(ref.split(":")[0])])
                store.save()
            result = self.cli("result", batch, data=dict(
                owner="Fixture", handoff=log.digest(handoff), outcome=outcome, test_ref=test_ref,
                status="closed", dispositions={ref: "accepted"},
                evidence=[dict(path=str(evidence_path), sha256="0" * 64 if proof == "mismatched" else sha256)],
            ))
            expected = "not verified" if proof == "mismatched" else "verified"
            self.assertEqual(result["evidence_check"]["files"][0]["state"], expected)
        return {"ref": ref, "sha256": pin, "test_ref": test_ref}

    def failure(self, basis, comparison, *, sources=True, **details):
        pins = dict(sources=["ST1"], versions=["E1"]) if sources else {}
        return self.append("failure", first_failing_step="Verify fixture pin", expected_behavior="Read fixture pin",
                           outcome="Skipped fixture pin", **pins,
                           refs={"i8": dict(basis, comparison=comparison, previous_revision="R1", **details)})

    def test_candidate_classification_and_independent_control(self):
        basis = dict(purpose="search", inputs={"catalog-query": "fixture"}, output="catalog-results",
                     conditions={"condition": "nominal"})
        applicable = dict(capability="catalog-search", method_revision="M1")
        comparison = self.comparison(basis, capability_revision=1, constraints={"access": "read-only"},
                                     evidence={"source-scope": "fixture"}, **applicable)
        control = self.candidate(comparison["ref"])
        self.assertEqual(control["proposal"]["status"], "REJECTED")
        for reason, action in (
            ("missing-invocation", "verified-procedure"), ("misrouted-invocation", "verified-procedure"),
            ("routing", "routing-repair"), ("prerequisite", "prerequisite-repair"),
            ("parameter", "parameter-repair"), ("missing-fact", "knowledge-lookup"),
        ):
            with self.subTest(reason=reason):
                ref = self.failure(basis, comparison, failure_kind=reason, **applicable)
                found = self.candidate(ref)
                proposal = found["proposal"]
                self.assertEqual((proposal["status"], proposal["action"]),
                                 ("BLOCKED" if reason == "missing-fact" else "DRAFT", action))
                self.assertEqual(proposal["original"], {"ref": ref, "sha256": found["original_sha256"]})
                self.assertEqual(proposal["previous_revision"], "R1")
                if reason != "missing-fact":
                    self.assertEqual(proposal["test_receipt"]["ref"], comparison["ref"])
                    self.assertEqual(proposal["test_receipt"]["test_ref"], comparison["test_ref"])
                self.assertEqual(proposal["comparison_basis"], basis)
                self.assertEqual((proposal["expected"], proposal["observed"]), ("Read fixture pin", "Skipped fixture pin"))
        counter_basis = dict(basis, purpose="fixture-unregistered", output="fixture-output")
        counter = self.comparison(counter_basis, applicable=False, coverage="COMPLETE")
        code = dict(function="fixture_output", path="fixture.py", entry_point="fixture_output",
                    inputs=["fixture"], outputs=["fixture-output"], tests=["fixture_test"],
                    invalidation_keys=["input-pin"])
        ref = self.failure(counter_basis, counter, failure_kind="unavailable-capability", code=code)
        proposal = self.candidate(ref)["proposal"]
        self.assertEqual((proposal["status"], proposal["action"], proposal["code"]), ("DRAFT", "code-candidate", code))
        self.assertEqual(proposal["comparison"], counter)
        self.assertEqual(self.candidate(comparison["ref"]), control)

    def test_stale_and_missing_pin_preserve_control_and_recover_original(self):
        basis = dict(purpose="search", inputs={"catalog-query": "fixture"}, output="catalog-results",
                     conditions={"condition": "nominal"})
        applicable = dict(capability="catalog-search", method_revision="M1")
        comparison = self.comparison(basis, capability_revision=1, constraints={"access": "read-only"},
                                     evidence={"source-scope": "fixture"}, **applicable)
        ref = self.failure(basis, comparison, failure_kind="routing", **applicable)
        missing = self.failure(basis, comparison, sources=False, failure_kind="routing", **applicable)
        original = self.candidate(ref)
        control = self.candidate(comparison["ref"])
        unrelated = self.candidate(missing)
        malformed = self.failure(basis, {"ref": "invalid"}, failure_kind="routing", **applicable)
        rejected_pin = self.candidate(malformed)["proposal"]
        self.assertEqual(rejected_pin["status"], "BLOCKED")
        self.assertEqual(rejected_pin["locator"], malformed + "#refs.i8.comparison")
        self.assertEqual(original["proposal"]["action"], "routing-repair")
        self.assertEqual((unrelated["proposal"]["status"], unrelated["proposal"]["action"]),
                         ("BLOCKED", "knowledge-lookup"))
        other_root = self.base / "independent-log"
        other_snapshot = citation_database(self.base / "independent.sqlite3", "Independent fixture")
        with patch.object(self, "root", other_root):
            self.cli("init", "--reader", self.reader, "--reserve", 0,
                     "--kb", other_snapshot, "--kb-sha256", log.digest(other_snapshot.read_bytes()))
            other_pin = self.comparison(basis, capability_revision=1, constraints={"access": "read-only"},
                                        evidence={"source-scope": "independent"}, **applicable)
            other_ref = self.failure(basis, other_pin, failure_kind="routing", **applicable)
            independent = self.candidate(other_ref)
            self.assertEqual(independent["proposal"]["status"], "DRAFT")
        pinned = self.snapshot.read_bytes()
        for contents in (None, pinned + b"stale fixture bytes"):
            with self.subTest(snapshot=contents is not None):
                if contents is None:
                    self.snapshot.unlink()
                else:
                    self.snapshot.write_bytes(contents)
                blocked = self.candidate(ref)
                self.assertEqual(blocked["proposal"]["status"], "BLOCKED")
                self.assertEqual(blocked["proposal"]["id"], original["proposal"]["id"])
                self.assertEqual(self.candidate(comparison["ref"]), control)
                self.assertEqual(self.candidate(missing), unrelated)
                with patch.object(self, "root", other_root):
                    self.assertEqual(self.candidate(other_ref), independent)
                self.snapshot.write_bytes(pinned)
                self.assertEqual(self.candidate(ref), original)

    def test_unsupported_claims_cannot_propose_code(self):
        code = dict(function="fixture_output", path="fixture.py", entry_point="fixture_output",
                    inputs=["fixture"], outputs=["fixture-output"], tests=["fixture_test"],
                    invalidation_keys=["input-pin"])
        base = dict(purpose="compatibility", inputs={"resource-reference": "fixture", "observations": "facts"},
                    output="compatibility-result", conditions={"condition": "nominal"})
        for case, basis, proof, prerequisites in (
            ("bare", base, "bare", {}),
            ("bad evidence", base, "mismatched", {}),
            ("different verified artifact", base, "different artifact", {}),
            ("missing input", dict(base, inputs={"resource-reference": "fixture"}), "verified",
             {"catalog-search": "PASS"}),
            ("missing prerequisite", base, "verified", {}),
        ):
            with self.subTest(case=case):
                comparison = self.comparison(
                    basis, proof=proof, method_revision="M1", constraints={"access": "read-only"},
                    evidence={"resource-pin": "fixture"}, prerequisites=prerequisites,
                )
                ref = self.failure(basis, comparison, failure_kind="unavailable-capability",
                                   method_revision="M1", code=code)
                proposal = self.candidate(ref)["proposal"]
                self.assertEqual(proposal["status"], "BLOCKED")
                self.assertNotIn("action", proposal)
                self.assertNotIn("code", proposal)

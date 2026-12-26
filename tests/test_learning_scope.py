import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from harness import incidents, workflow_usage
from test_reported_work import Reported


SUBJECTS = (
    dict(object="Import loader", discipline="software", protocol="import-retry", protocol_revision="1"),
    dict(object="Shim fit", discipline="mechanical", protocol="fit-inspection", protocol_revision="4"),
    dict(object="Feeder voltage", discipline="electrical", protocol="loaded-voltage", protocol_revision="2"),
)
CAUSE = "The required observation is absent"
STEPS = ["Record the observation", "Review the evidence"]


class LearningProposals(Reported):
    def evidence(self, name, scope, *, failures=None, steps=None):
        self.record(id=name, failures=failures if failures is not None else [dict(cause=CAUSE)],
                    steps=steps if steps is not None else STEPS, **scope)

    def proposals(self):
        before = self.journal.read_bytes()
        answer = self.cli("workflow-usage")
        self.assertEqual(self.journal.read_bytes(), before)
        return answer["proposals"]

    def test_repeated_causes_and_steps_keep_three_independent_scopes(self):
        for index, scope in enumerate(SUBJECTS):
            for suffix in ("a", "b"):
                self.evidence(f"{index}-{suffix}", scope)
        groups = self.proposals()
        self.assertEqual(len(groups), 6)
        for index, scope in enumerate(SUBJECTS):
            with self.subTest(discipline=scope["discipline"]):
                matched = [row for row in groups if row["scope"]["discipline"] == scope["discipline"]]
                self.assertEqual({row["kind"] for row in matched}, {"rule", "procedure"})
                for row in matched:
                    self.assertEqual({key: row["scope"][key] for key in scope}, scope)
                    self.assertEqual(row["tasks"], [f"reported:{index}-a", f"reported:{index}-b"])
                    self.assertEqual((row["count"], row["review_only"], row["authority"]), (2, False, "NONE"))

    def test_same_text_does_not_join_conflicting_pins_or_objects(self):
        base = SUBJECTS[1]
        self.evidence("base", base)
        for key, value in (("object", "Other shim"), ("discipline", "software"),
                           ("protocol", "shop-inspection"), ("protocol_revision", "5")):
            self.evidence(key, dict(base, **{key: value}))
        self.assertEqual(self.proposals(), [])
        self.evidence("match", base)
        self.assertEqual({tuple(row["tasks"]) for row in self.proposals()}, {("reported:base", "reported:match")})

    def test_missing_pins_allow_review_without_an_applicability_claim(self):
        self.evidence("legacy-a", {"object": "Tile"})
        self.evidence("legacy-b", {"object": "Bracket"})
        self.evidence("scoped", SUBJECTS[1])
        groups = self.proposals()
        self.assertEqual({row["kind"] for row in groups}, {"rule", "procedure"})
        for row in groups:
            self.assertTrue(row["review_only"])
            self.assertIsNone(row["scope"]["object"])
            self.assertEqual(row["scope"]["observed_objects"], ["Tile", "Bracket"])
            self.assertTrue(row["text"].startswith("Review only."))
            self.assertEqual(row["tasks"], ["reported:legacy-a", "reported:legacy-b"])

    def test_links_do_not_import_causes_across_objects_or_protocols(self):
        scope = SUBJECTS[1]
        self.evidence("first", scope, steps=[])
        for name, changes in (("object", {"object": "Other fit"}),
                              ("protocol", {"protocol": "another-inspection"})):
            self.evidence(name, dict(scope, **changes), steps=[],
                          failures=[dict(cause="Temperature changed", same_cause_as="first")])
        self.assertEqual(self.proposals(), [])
        self.evidence("second", scope, steps=[],
                      failures=[dict(cause="Repeat observation omitted", same_cause_as="first")])
        rule, = self.proposals()
        self.assertEqual(rule["tasks"], ["reported:first", "reported:second"])
        self.assertIn("Repeat observation omitted", rule["text"])
        self.assertNotIn("Temperature changed", rule["text"])

    def test_malformed_and_protected_pins_do_not_mix_with_missing_pins(self):
        self.evidence("good-a", {"object": "Shim"})
        self.evidence("good-b", {"object": "Shim"})
        self.evidence("malformed", {"object": "Shim", "protocol": ["scope"]})
        self.evidence("protected", {"object": "Shim", "protocol": "/Users/someone/protocol"})
        groups = self.proposals()
        self.assertEqual(len(groups), 2)
        self.assertEqual({tuple(row["tasks"]) for row in groups}, {("reported:good-a", "reported:good-b")})
        self.assertNotIn("someone", json.dumps(groups))


class LearningIncidents(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        project = Path(scratch.name)
        (project / ".engineering-skills").mkdir(mode=0o700)
        (project / "_local").mkdir(mode=0o700)
        config = project / ".engineering-skills" / "capture.json"
        config.write_text(json.dumps({"enabled": True, "path": "_local/incidents.md"}), encoding="utf-8")
        config.chmod(0o600)
        log = project / "_local" / "incidents.md"
        log.touch(mode=0o600)
        self.store = SimpleNamespace(project=project, key="project", session="session", actor="actor")
        self.jobs = {}

    def failure(self, ident, scope=None, *, request=None, **fields):
        request = request or ident
        if scope is not None:
            self.jobs[request] = dict(project="project", actor="actor", session="session",
                                      revision="method-1", input_digest="input-1",
                                      request=dict(conditions=scope))
        return incidents.emit(self.store, "operation", **dict(
            dict(event_id=ident, request_id=request, operation="observe", stage_id="capture",
                 input_digest="input-1", failure_code="no_observation", status="BLOCKED"), **fields))

    def groups(self):
        return workflow_usage.report(self.store, {"jobs": self.jobs})["repeated_causes"]

    def test_three_independent_groups_keep_event_ids(self):
        for index, scope in enumerate(SUBJECTS):
            self.failure(f"{index}-a", scope)
            self.failure(f"{index}-b", scope)
        groups = {row["scope"]["discipline"]: row for row in self.groups()}
        self.assertEqual(set(groups), {scope["discipline"] for scope in SUBJECTS})
        for index, scope in enumerate(SUBJECTS):
            row = groups[scope["discipline"]]
            self.assertEqual(row["event_ids"], [f"{index}-a", f"{index}-b"])
            self.assertEqual(row["scope"]["object"], scope["object"])
            self.assertEqual(row["scope"]["protocol_revision"], scope["protocol_revision"])
            self.assertFalse(row["review_only"])

    def test_different_scope_and_work_revisions_stay_independent(self):
        base = SUBJECTS[1]
        self.failure("base", base, work_revision="w1")
        for key, value in (("discipline", "software"), ("object", "Other shim"),
                           ("protocol", "shop-inspection"), ("protocol_revision", "5")):
            self.failure(key, dict(base, **{key: value}), work_revision="w1")
        self.failure("work-revision", base, work_revision="w2")
        self.failure("different-input", base, work_revision="w1", input_digest="input-2")
        self.assertEqual(self.groups(), [])
        self.failure("match", base, work_revision="w1")
        group, = self.groups()
        self.assertEqual(group["event_ids"], ["base", "match"])

    def test_missing_scope_falls_back_to_one_request_and_keeps_retry_link(self):
        self.failure("old-a", request="r1")
        self.failure("old-b", request="r2")
        self.assertEqual(self.groups(), [])
        self.failure("retry-a", request="r1", retry_of="old-a")
        group, = self.groups()
        self.assertTrue(group["review_only"])
        self.assertEqual(group["event_ids"], ["old-a", "retry-a"])
        self.assertEqual(group["retry_links"][1]["retry_of"], "old-a")

    def test_event_pins_keep_a_historical_protocol_separate_from_a_current_revision(self):
        scope = SUBJECTS[2]
        self.failure("current", scope)
        for suffix in ("a", "b"):
            self.failure(f"historic-{suffix}", scope, **dict(scope, protocol_revision="1",
                                                            procedure_revision="method-previous"))
        row, = self.groups()
        self.assertEqual(row["event_ids"], ["historic-a", "historic-b"])
        self.assertEqual(row["scope"]["protocol_revision"], "1")
        self.assertEqual(row["procedure_revision"], "method-previous")

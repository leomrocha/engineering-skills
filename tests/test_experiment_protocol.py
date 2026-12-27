"""Owner protocol admission and investigation behavior through ordinary planning."""

import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import cli, decisions, operations
from harness.state import Store, digest

ROOT = Path(__file__).resolve().parents[1]


def pin(ident):
    return dict(id=ident, revision="fixture-r1", digest=digest(ident))


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        env = patch.dict(os.environ, XDG_STATE_HOME=str(home / "state"))
        self.addCleanup(env.stop)
        env.start()
        self.project = home / "project"
        self.project.mkdir()
        self.store = Store(self.project, session="experiment-fixture")
        self.sequence = 0

    def decide(self, suffix, **fields):
        self.sequence += 1
        event = dict(action="experiment_" + suffix, event_id=f"{suffix}-{self.sequence}", **fields)
        with patch.object(sys, "stdin", io.StringIO(json.dumps(event))), patch.object(cli, "confirm_owner") as owner:
            result = cli.invoke(self.store, SimpleNamespace(action="decide"))
        owner.assert_called_once_with(event)
        return result["experiment"]

    def protocol(self, ident, discipline="mechanical", revision=1, threshold=20):
        subject = "queue tail delay" if discipline == "software" else "conveyor roller speed"
        return dict(id=ident, revision=revision, question_id=ident, test_id="probe", discipline=discipline, purpose="confirmatory",
                    hypothesis=f"{subject} remains in the specified range", comparison="same fixture, fixed input",
                    baseline=pin("baseline-" + ident), specimen="identified fixture", run=f"run-{ident}-{revision}",
                    variables=[subject], method=pin("instrument-procedure"), controls=["fixed specimen and load"],
                    quantity=subject, unit="ms" if discipline == "software" else "mm/s",
                    conditions={"feed": "constant"}, instrument=pin("calibrated-instrument"),
                    uncertainty_method="stated symmetric fixture interval", sample_rationale="one bounded observation",
                    minimum_observations=1,
                    criterion=dict(side="max", value=threshold, inclusive=True, source=pin("criterion-" + ident)),
                    protective_limits=[dict(side="max", value=30, inclusive=True, source=pin("protective-" + ident))],
                    stop_criteria=["protective limit crossed"], predictions={"jam": "FAIL", "slip": "PASS"})

    def start(self, spec, previous=None):
        fields = {"protocol": spec}
        if previous:
            fields["previous_digest"] = previous["digest"]
        result = self.decide("draft", **fields)
        ref = result["protocol"]
        self.assertEqual(self.decide("authorize", protocol=ref)["phase"], "AUTHORIZED")
        exposure = self.decide("expose", protocol=ref)["exposure"]
        return ref, exposure

    def observe(self, spec, ref, exposure, reading, *, uncertainty=0.1, **fields):
        payload = dict(exposure_id=exposure["id"], observed_at=exposure["time"],
                       source=pin(f"measurement-{self.sequence}"), value=reading, uncertainty=uncertainty,
                       kind="measured", **{key: spec[key] for key in ("specimen", "run", "conditions", "method",
                                                                     "instrument", "quantity", "unit")})
        payload.update(fields)
        return self.decide("observe", protocol=ref, observation=payload)

    def question(self, spec, ref, **fields):
        value = dict(id=spec["question_id"], question_type="cause",
                     options=[dict(id=name, statement=name) for name in spec["predictions"]],
                     tests=[dict(id="probe", predictions=spec["predictions"], protocol=ref)])
        value.update(fields)
        return {"question": value}

    def plan(self, value):
        completed = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "eng_sk.py"),
                                    "--session", self.store.session, "plan"], cwd=self.project,
                                   input=json.dumps(value), text=True, capture_output=True, check=True, timeout=30)
        return json.loads(completed.stdout)

    def test_queue_and_conveyor_differ_on_same_order_of_magnitude_around_limit(self):
        for ident, discipline, reading, desired, excluded in (
            ("queue", "software", 19.8, "PASS", "jam"),
            ("roller-below", "mechanical", 19.8, "PASS", "jam"),
            ("roller-above", "mechanical", 20.2, "FAIL", "slip"),
        ):
            with self.subTest(discipline=discipline, reading=reading):
                spec = self.protocol(ident, discipline)
                if discipline == "mechanical":
                    spec["criterion"]["source"] = pin("common-roller-limit")
                ref, exposure = self.start(spec)
                self.assertEqual(self.observe(spec, ref, exposure, reading)["reading"]["status"], "ADMITTED")
                review = self.decide("review", protocol=ref)["review"]
                self.assertEqual((review["result"], review["flags"]["information"]), (desired, "COMPLETE"))
                answer = self.plan(self.question(spec, ref))
                self.assertEqual(answer["weighing"]["excluded"], [dict(option_id=excluded, excluded_by=["probe"])])
                self.assertIsNone(answer["next_test"]["test_id"])

    def test_uncertainty_crossing_is_inconclusive_and_does_not_exclude(self):
        spec = self.protocol("uncertain")
        ref, exposure = self.start(spec)
        self.observe(spec, ref, exposure, 20.0, uncertainty=0.4)
        self.assertEqual(self.decide("review", protocol=ref)["review"]["result"], "INCONCLUSIVE")
        value = self.plan(self.question(spec, ref))
        self.assertFalse(value["weighing"]["excluded"])
        self.assertIn("probe", value["next_test"]["closed_tests"])

    def test_same_test_id_after_amendment_keeps_original_verdict_and_requires_new_reading(self):
        original = self.protocol("amend")
        first, exposure = self.start(original)
        self.observe(original, first, exposure, 19.8)
        prior = self.decide("review", protocol=first)["review"]
        amended = self.protocol("amend", revision=2, threshold=18)
        second, current = self.start(amended, first)
        mismatch = self.observe(original, second, current, 19.8)
        self.assertEqual(mismatch["reading"]["status"], "EXCLUDED")
        self.observe(amended, second, current, 19.8)
        self.assertEqual(self.decide("review", protocol=second)["review"]["result"], "FAIL")
        retained = self.plan({"experiment": first})
        self.assertEqual(retained["review"], prior)
        self.assertFalse(retained["latest"])
        self.assertEqual(self.plan(self.question(amended, second))["weighing"]["excluded"][0]["option_id"], "slip")

    def test_protective_stop_retains_prior_and_late_readings_without_opening_next_exposure(self):
        stopped = self.protocol("stop")
        other = self.protocol("independent", "software")
        sref, seat = self.start(stopped)
        oref, oat = self.start(other)
        self.observe(stopped, sref, seat, 19)
        finding = self.observe(stopped, sref, seat, 31)
        self.assertEqual((finding["phase"], finding["reading"]["status"]), ("STOPPED", "PROTECTIVE"))
        with self.assertRaisesRegex(ValueError, "requires a new authorized"):
            self.decide("expose", protocol=sref)
        late = self.observe(stopped, sref, seat, 18)
        self.assertIn("after stop", late["reading"]["reason"])
        review = self.decide("review", protocol=sref)["review"]
        self.assertEqual((review["result"], review["flags"]["information"]), ("UNKNOWN", "INCOMPLETE"))
        self.assertEqual(len(review["evidence"]), 1)
        self.assertEqual(len(self.plan({"experiment": sref})["observations"]), 3)
        self.assertFalse(self.plan(self.question(stopped, sref))["weighing"]["excluded"])
        self.observe(other, oref, oat, 19)
        self.assertEqual(self.decide("review", protocol=oref)["review"]["result"], "PASS")

    def test_revised_same_source_reading_stops_before_cause_exclusion(self):
        spec = self.protocol("revised-protective")
        ref, exposure = self.start(spec)
        source = pin("roller-reading")
        revised = dict(source, revision="fixture-r2", digest=digest("revised roller reading"))
        self.observe(spec, ref, exposure, 19, source=source)
        result = self.observe(spec, ref, exposure, 31, source=revised)
        self.assertEqual(result["phase"], "STOPPED")
        self.assertEqual(result["stop"]["protection"], "FAIL")
        self.assertEqual(result["reading"]["flags"]["result"], "FAIL")
        with self.assertRaisesRegex(ValueError, "requires a new authorized"):
            self.decide("expose", protocol=ref)
        review = self.decide("review", protocol=ref)["review"]
        self.assertEqual((review["result"], review["evidence"]), ("UNKNOWN", [source]))
        protocol = self.plan({"experiment": ref})
        self.assertEqual([row["observation"]["source"] for row in protocol["observations"]], [source, revised])
        decision = self.plan(self.question(spec, ref))
        self.assertEqual(decision["weighing"]["excluded"], [])
        self.assertIn("probe", decision["next_test"]["closed_tests"])

    def test_revised_same_source_conflicting_reading_stays_visible(self):
        spec = self.protocol("revised-conflict")
        ref, exposure = self.start(spec)
        source = pin("roller-reading")
        revised = dict(source, revision="fixture-r2", digest=digest("revised reading above criterion"))
        self.observe(spec, ref, exposure, 19, source=source)
        result = self.observe(spec, ref, exposure, 21, source=revised)
        self.assertEqual((result["phase"], result["reading"]["finding"]), ("EXPOSED", "FAIL"))
        review = self.decide("review", protocol=ref)["review"]
        self.assertEqual((review["result"], review["evidence"]), ("CONFLICT", [source, revised]))
        decision = self.plan(self.question(spec, ref))["weighing"]
        self.assertEqual(decision["excluded"], [])
        self.assertEqual(decision["contradictions"], [dict(test_id="probe", values=["PASS", "FAIL"])])

    def test_conflicting_digests_cannot_validate_the_same_measurement_revision(self):
        spec = self.protocol("conflicting-pin")
        ref, exposure = self.start(spec)
        pin_a = pin("same-measurement")
        pin_b = dict(pin_a, digest=digest("other reported bytes"))
        original = self.observe(spec, ref, exposure, 19, source=pin_a)
        self.assertEqual(original["reading"]["source_binding"], "OWNER_SUPPLIED")
        wrong_run = self.observe(spec, ref, exposure, 31, source=pin_b, run="different run")
        self.assertEqual((wrong_run["phase"], wrong_run["reading"]["status"]), ("EXPOSED", "EXCLUDED"))
        updated = self.observe(spec, ref, exposure, 31, source=pin_b)
        self.assertEqual((updated["phase"], updated["stop"]["protection"]), ("STOPPED", "UNKNOWN"))
        reading = updated["reading"]
        self.assertEqual((reading["source_binding"], reading["conflicting_source"]), ("CONFLICT", pin_a))
        self.assertEqual(reading["observation"]["source"], pin_b)
        self.assertNotIn("criterion_finding", reading)
        self.assertEqual(self.decide("review", protocol=ref)["review"]["evidence"], [pin_a])
        self.assertEqual(self.plan(self.question(spec, ref))["weighing"]["excluded"], [])

    def test_retransmission_and_source_revision_do_not_supply_independent_samples(self):
        spec = dict(self.protocol("source-reuse"), minimum_observations=2)
        ref, exposure = self.start(spec)
        source = pin("one-original-reading")
        revised = dict(source, revision="fixture-r2", digest=digest("same reading, revised source"))
        self.observe(spec, ref, exposure, 19, source=source)
        repeated = self.observe(spec, ref, exposure, 19, source=source)
        self.assertEqual(repeated["reading"]["status"], "EXCLUDED")
        self.assertIn("exact measurement", repeated["reading"]["reason"])
        self.assertEqual(self.observe(spec, ref, exposure, 19, source=revised)["reading"]["status"], "ADMITTED")
        review = self.decide("review", protocol=ref)["review"]
        self.assertEqual((review["result"], review["evidence"]), ("UNKNOWN", [source, revised]))

    def test_instrument_range_keeps_unverified_protection_separate_from_confirmed_breach(self):
        for value, uncertainty, expected in ((31, 0.1, "FAIL"), (50, 0.1, "UNKNOWN"),
                                             (40, 0.1, "UNKNOWN"), (30, 0.1, "INCONCLUSIVE")):
            with self.subTest(value=value):
                spec = dict(self.protocol(f"instrument-{value}"), instrument_range=[
                    dict(side="max", value=40, inclusive=True, source=pin("calibrated-range"))])
                ref, exposure = self.start(spec)
                prior = self.observe(spec, ref, exposure, 19)
                self.assertEqual(prior["reading"]["instrument_range"], ["PASS"])
                flagged = self.observe(spec, ref, exposure, value, uncertainty=uncertainty)
                reading = flagged["reading"]
                self.assertEqual((flagged["phase"], flagged["stop"]["protection"]), ("STOPPED", expected))
                self.assertEqual((reading["status"], reading["flags"]["result"]), ("PROTECTIVE", expected))
                self.assertEqual(reading["observation"]["value"], value)
                if expected == "UNKNOWN":
                    self.assertNotIn("criterion_finding", reading)
                self.assertEqual(self.decide("review", protocol=ref)["review"]["result"], "UNKNOWN")
                self.assertEqual(self.plan(self.question(spec, ref))["weighing"]["excluded"], [])

    def test_replayed_exposure_receipt_cannot_reopen_after_stop(self):
        spec = self.protocol("replay")
        ref, exposure = self.start(spec)
        self.decide("stop", protocol=ref, reason="owner protective stop")
        replay = operations.record_conflict_decision(self.store, dict(action="experiment_expose",
                                                     event_id=exposure["id"], protocol=ref))
        self.assertTrue(replay["replay"])
        self.assertFalse(replay["new_exposure"])
        self.assertEqual(replay["current_phase"], "STOPPED")
        amended = self.protocol("replay", revision=2, threshold=19)
        with self.assertRaisesRegex(ValueError, "predecessor pin"):
            self.decide("draft", protocol=amended, previous_digest=ref["digest"])
        self.decide("review", protocol=ref)
        fresh, _ = self.start(amended, ref)
        self.assertEqual(fresh["revision"], 2)

    def test_conflicting_measurements_and_missing_instrument_do_not_eliminate(self):
        spec = self.protocol("conflict")
        ref, exposure = self.start(spec)
        self.assertEqual(self.observe(spec, ref, exposure, 19, instrument=None)["reading"]["status"], "EXCLUDED")
        self.observe(spec, ref, exposure, 19)
        self.observe(spec, ref, exposure, 21)
        self.assertEqual(self.decide("review", protocol=ref)["review"]["result"], "CONFLICT")
        result = self.plan(self.question(spec, ref))["weighing"]
        self.assertFalse(result["excluded"])
        self.assertEqual(result["contradictions"], [dict(test_id="probe", values=["PASS", "FAIL"])])

    def test_unpinned_or_premature_observation_and_indistinguishable_hypotheses(self):
        spec = self.protocol("premature")
        draft = self.decide("draft", protocol=spec)["protocol"]
        early = self.decide("observe", protocol=draft, observation=dict(exposure_id="none", observed_at=1))
        self.assertEqual(early["reading"]["status"], "EXCLUDED")
        question = self.question(spec, draft, observations=[dict(test_id="probe", origin="measurement", result="PASS",
                                                                 evidence_id="unproven")])
        result = self.plan(question)["weighing"]
        self.assertFalse(result["excluded"])
        self.assertTrue(result["observation_gaps"])
        question["question"]["tests"][0]["predictions"] = {"jam": "PASS", "slip": "PASS"}
        self.assertIsNone(self.plan(question)["next_test"]["test_id"])

    def test_feasibility_and_changed_test_identity_never_exclude_a_cause(self):
        spec = dict(self.protocol("explore"), purpose="feasibility")
        ref, exposure = self.start(spec)
        self.observe(spec, ref, exposure, 19.8)
        self.assertEqual(self.decide("review", protocol=ref)["review"]["result"], "UNKNOWN")
        self.assertFalse(self.plan(self.question(spec, ref))["weighing"]["excluded"])
        good = self.protocol("firm")
        pin_ref, current = self.start(good)
        self.observe(good, pin_ref, current, 19.8)
        self.assertEqual(self.decide("review", protocol=pin_ref)["review"]["result"], "PASS")
        changed = self.question(good, pin_ref)
        changed["question"]["tests"][0]["id"] = "different-probe"
        self.assertFalse(self.plan(changed)["weighing"]["excluded"])

    def test_protocol_missing_guardrail_or_conflicting_protective_range_is_not_admitted(self):
        spec = self.protocol("invalid")
        for limits in ([], [dict(side="min", value=40, inclusive=True, source=pin("min")),
                            dict(side="max", value=30, inclusive=True, source=pin("max"))]):
            with self.subTest(limits=limits), self.assertRaisesRegex(ValueError, "protective limits"):
                self.decide("draft", protocol=dict(spec, protective_limits=limits))
        self.assertFalse(self.store.snapshot().get("experiment_protocols"))

    def test_bound_protocol_cannot_be_read_in_another_session(self):
        spec = self.protocol("private-protocol")
        ref, _ = self.start(spec)
        other = Store(self.project, session="other")
        with self.assertRaisesRegex(ValueError, "unavailable in this session"):
            cli.plan_request(other, {"experiment": ref})

    def test_neutral_questions_for_four_disciplines_keep_exposure_and_contrary_evidence(self):
        for discipline, term in (("software", "requests"), ("mechanical", "drive"),
                                  ("electrical", "current"), ("civil", "load")):
            with self.subTest(discipline=discipline):
                spec = dict(discipline=discipline, subject="fixture", baseline=pin("prior"),
                            conditions={"service": "specified"}, duties=["mechanism", "reason", "location", "interaction"],
                            reason_kind="history", constraints=["preserve guard"], criteria=["independent source"],
                            contrary=[pin("contrary")], preferred_solution="secret proposed change",
                            reviewer=dict(id="same-worker", previously_exposed=True))
                result = self.plan({"investigation": spec})
                self.assertIn(term, result["packet"]["questions"][0]["question"])
                self.assertIn("recorded decision", result["packet"]["questions"][1]["question"])
                self.assertTrue(result["reviewer"]["previously_exposed"])
                self.assertEqual(result["independent_review"], "UNESTABLISHED")
                self.assertEqual(result["packet"]["contrary"], [pin("contrary")])
                self.assertNotIn("secret proposed change", json.dumps(result))

    def test_a_research_gap_is_scope_local_and_a_no_lead_stop_needs_its_scope_pin(self):
        conditions = {"load": "known"}
        paths = ["permitted", "unused"]
        decision = "choose a follow-up check"
        quality = ["actual scope"]
        path = self.project / "report.txt"
        path.write_text("a load path exists", encoding="utf-8")
        provenance = dict(document_id="located-report", edition="1", locator="whole source",
                          date="2026-01-04", path=path.name, pin=dict(pin("report"), digest=digest(path.read_bytes())))
        scope = dict(discipline="civil", subject="fixture", baseline=pin("load-baseline"),
                     conditions=conditions, duties=["mechanism", "location"],
                     reviewer=dict(id="same", previously_exposed=False))
        rows = [dict(id="read-mechanism", duty="mechanism", origin_id="permitted", side="for",
                     claim="a load path exists", assertion="load-path", applicability=conditions,
                     quality_checked=quality, source=provenance),
                dict(id="bad-location", duty="location", origin_id="outside", side="for",
                     claim="out of scope", assertion="location", applicability=conditions,
                     quality_checked=quality, source=provenance)]
        scope["research"] = dict(decision=decision, permitted_origins=paths, quality_criteria=quality,
                                 max_reads=4, required_independent_origins=1, returns=rows,
                                 stop_observation=dict(kind="no_new_leads",
                                                       scope_digest=digest([decision, paths, conditions]),
                                                       source=pin("checked-sources")))
        result = self.plan({"investigation": scope})
        self.assertEqual([row["status"] for row in result["packet"]["questions"]], ["SUPPORTED", "OPEN"])
        self.assertEqual(result["research"]["stop_condition"], "open")
        self.assertIn("reported_stop_observation", result["research"])
        self.assertNotIn("out of scope", json.dumps(result))
        scope["research"]["stop_observation"]["scope_digest"] = digest("another scope")
        with self.assertRaisesRegex(ValueError, "different evidence scope"):
            cli.plan_request(self.store, {"investigation": scope})

    def test_research_copies_share_an_origin_and_opposition_remains_visible(self):
        conditions = {"load": "known"}
        def found(name, origin, doc, side):
            path = self.project / f"{name}.txt"
            path.write_text(name, encoding="utf-8")
            return dict(id=name, duty="mechanism", origin_id=origin, side=side, claim=name, assertion="load-path",
                        applicability=conditions, quality_checked=["method and conditions"],
                        source=dict(document_id=doc, edition="1", locator="whole source", path=path.name,
                                    date="2026-01-04", pin=dict(pin(name), digest=digest(path.read_bytes()))))
        spec = dict(discipline="electrical", subject="mock assembly", baseline=pin("assembly"),
                    conditions=conditions, duties=["mechanism"], reviewer=dict(id="reviewer", previously_exposed=False),
                    research=dict(decision="review the evidence", permitted_origins=["main", "mirror", "independent"],
                                  quality_criteria=["method and conditions"], max_reads=3, required_independent_origins=2,
                                  returns=[found("source", "main", "original", "for"),
                                           found("copy", "mirror", "original", "for")]))
        result = self.plan({"investigation": spec})
        self.assertEqual(result["packet"]["questions"][0]["independent_origins"], 1)
        self.assertEqual(result["research"]["open_questions"], ["mechanism"])
        spec["research"]["returns"].append(found("opposition", "independent", "second", "against"))
        opposed = self.plan({"investigation": spec})
        self.assertEqual(opposed["flags"]["result"], "CONFLICT")
        self.assertEqual(opposed["research"]["stop_condition"], "budget_exhausted")
        self.assertEqual([row["id"] for row in opposed["research"]["claims"]], ["source", "copy", "opposition"])

    def test_investigation_reads_exact_sources_and_keeps_unverified_claims_open(self):
        conditions = {"load": "known"}
        raw = b"Recorded support.\nExpected condition."
        path = self.project / "report.txt"
        path.write_bytes(raw)

        def citation(ident, duty, source, claim):
            return dict(id=ident, duty=duty, origin_id="permitted", claim=claim, assertion=ident, side="for",
                        source=source, applicability=conditions, quality_checked=["scope"])

        source = dict(document_id="report", edition="1", date="2026-01-04", path=path.name,
                      locator=dict(start_byte=0, end_byte=17), pin=dict(pin("report"), digest=digest(raw)))
        valid = citation("exact", "mechanism", source, "Recorded support.")
        invalid = (
            citation("locator", "location", dict(source, locator="unverified"), "Recorded support."),
            citation("outside", "location", dict(source, path="../report.txt"), "Recorded support."),
            citation("offset", "location", dict(source, locator=dict(start_byte=False, end_byte=17)), "Recorded support."),
            citation("forged", "location", source, "Invented support."),
            citation("stale", "location", dict(source, pin=pin("report")), "Recorded support."),
            citation("absent", "location", dict(source, path="missing.txt"), "Recorded support."),
        )
        for claim in invalid:
            with self.subTest(claim=claim["id"]):
                specification = dict(
                    discipline="civil", subject="fixture", baseline=pin("fixture"), conditions=conditions,
                    duties=["mechanism", "location"], reviewer=dict(id="reviewer", previously_exposed=False),
                    research=dict(decision="review the evidence", permitted_origins=["permitted"], quality_criteria=["scope"],
                                  max_reads=2, required_independent_origins=1, returns=[valid, claim]),
                )
                prepared = self.plan({"investigation": specification})
                self.assertEqual([row["status"] for row in prepared["packet"]["questions"]], ["SUPPORTED", "OPEN"])
                self.assertEqual([row["id"] for row in prepared["research"]["claims"]], ["exact"])
                self.assertEqual([row["id"] for row in prepared["research"]["reported_claims"]], [claim["id"]])
                self.assertEqual(prepared["research"]["method_verification"], "UNESTABLISHED")

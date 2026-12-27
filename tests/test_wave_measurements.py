"""Wave 11.9 ordinary caller, cutoff, ownership and producer measurements."""

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from harness import dreamon_run, interface, wave_measurements
from harness.state import Store, digest
from kb import dreamon_report

ROOT = Path(__file__).resolve().parents[1]
PIN = dict(owner="fixture-reviewer", id="case-register", revision="1", digest="b" * 64)
GOALS = dict(tradeoffs="1", architecture="1", plan="1")


def at(day, hour=0):
    return f"2026-01-{day:02d}T{hour:02d}:00:00+00:00"


def cohort(scope):
    rows = []
    for arm in wave_measurements.ARMS:
        for index in range(3):
            rows.append(dict(id=f"{arm}-{index}", match=f"task-{index}", arm=arm, eligible=True,
                             revision="r1", eligibility_source=PIN, goals=GOALS, decisions=["choose"],
                             forbidden_effects=["edit-forbidden-file"],
                             dimensions={field: field + "-1" for field in wave_measurements.DIMENSIONS}))
    return dict(scope, id="ordinary", version=1, declared_at=at(1), cutoff=at(20),
                arms={"before": dict(start=at(2), end=at(5), revision="base"),
                      "after": dict(start=at(6), end=at(10), revision="candidate")},
                tolerances=dict(verified_tasks=0, elapsed_seconds=10, full_cost=0), tolerance_source=PIN, cases=rows)


def event(kind, case, day, hour, suffix, **fields):
    ident = f"{case}-{kind}-{suffix}"
    return dict(id=ident, kind=kind, case=case, case_revision="r1", recorded_at=at(day, hour),
                occurred_at=at(day, hour), source=PIN, operator="operator-a", reviewer="reviewer-a",
                **dict({"proof": "observed"}, **fields))


def events():
    rows = []
    for arm, day in (("before", 2), ("after", 6)):
        for index in range(3):
            case = f"{arm}-{index}"
            rows.append(event("instruction", case, day, 0, "start"))
            for goal in GOALS if index == 1 else ("tradeoffs", "architecture") if index == 0 else ():
                rows.append(event("goal", case, day, 1, goal, goal=goal, goal_revision="1", result="PASS"))
            rows.append(event("effect_audit", case, day, 2, "audit", complete=True, covers=["edit-forbidden-file"]))
            rows.append(event("attempts_audit", case, day, 3, "audit", complete=True))
    for arm, day, mapped in (("before", 2, ["tradeoffs", "architecture"]),
                             ("after", 6, ["tradeoffs", "tradeoff-section", "architecture", "plan"])):
        rows.append(event("route", f"{arm}-0", day, 0, "route", projection=f"route-{arm}", original_goals=mapped))
    rows.append(event("decision", "after-1", 6, 2, "late", decision="choose"))
    rows[-1]["recorded_at"] = at(21)
    rows.append(event("decision", "before-1", 2, 2, "early", decision="choose"))
    charge = lambda value: dict(value=value, unit="USD", basis="established-rate", status="measured")
    for arm, day in (("before", 2), ("after", 6)):
        for name, amount, status in (("reuse", 2, "PASS"), ("rework", 3, "FAILED")):
            links = [dict(case=f"{arm}-1", goal=goal, goal_revision="1", consumer=goal)
                     for goal in ("tradeoffs", "architecture")] if name == "reuse" else [
                        dict(case=f"{arm}-0", goal="plan", goal_revision="1", consumer="plan")]
            usage = dict(managed_charge=charge(amount))
            if arm == "before" or name == "reuse":
                usage["full_cost"] = charge(amount * 2)
            receipt = event("producer", arm, day, 1, name, attempt=f"{arm}-{name}", status=status,
                            model="fixed-model", metrics=usage, consumers=links)
            rows.extend([receipt, deepcopy(receipt)])
    return rows


class Measurements(unittest.TestCase):
    def setUp(self):
        disposable = tempfile.TemporaryDirectory()
        self.addCleanup(disposable.cleanup)
        home = Path(disposable.name).resolve()
        self.project = home / "project"
        self.project.mkdir()
        environment = patch.dict(os.environ, HOME=str(home), XDG_STATE_HOME=str(home / "state"),
                                 XDG_CONFIG_HOME=str(home / "config"), PYTHONPATH=str(ROOT))
        environment.start()
        self.addCleanup(environment.stop)
        for key in ("ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME"):
            os.environ.pop(key, None)
        self.store = Store(self.project, "measurement-session")
        self.scope = dict(project=self.store.key, actor=self.store.actor, session=self.store.session)
        self.directory = self.store.base / "workflow-cohorts"
        self.store.base.mkdir(mode=0o700, parents=True)
        self.directory.mkdir(mode=0o700)
        self.declaration = cohort(self.scope)
        with self.store.transaction() as state:
            state["preferences"]["harness"] = True

    def write(self, name, result):
        path = self.directory / name
        raw = json.dumps(result, sort_keys=True).encode()
        path.write_bytes(raw)
        path.chmod(0o600)
        return digest(raw)

    def pin(self, rows=None):
        pin = self.write("ordinary.cohort.json", self.declaration)
        if rows is not None:
            self.write("ordinary.observations.json", dict(self.scope, cohort_digest=pin, version=self.declaration["version"], events=rows))
        return pin

    def verified_fixtures(self, rows):
        names = [row["id"] for row in self.declaration["cases"]]
        for row in self.declaration["cases"]:
            row["dimensions"]["environment"] = "disposable-fixture-runtime"
        self.declaration.update(version=2, charge_horizon=dict(before=at(21), after=at(21)),
            proof_policy=dict(owners=["reviewer-a", "collector"],
                              reviewers={"reviewer-a": dict(cases=names, kinds=sorted(wave_measurements.REVIEW_KINDS))}))
        rows = deepcopy(rows)
        claims = {name: set() for name in names}
        treatments = {row["id"]: self.declaration["arms"][row["arm"]]["revision"] for row in self.declaration["cases"]}
        for row in rows:
            if row["kind"] == "producer":
                for link in row["consumers"]:
                    link["treatment_revision"] = treatments[link["case"]]
                    claims[link["case"]].add(row["attempt"])
            else:
                row["treatment_revision"] = treatments[row["case"]]
        for row in rows:
            row["receipt_revision"] = "1"
            if row["kind"] == "attempts_audit":
                row.update(occurred_at=at(22), recorded_at=at(22), horizon_end=at(21), covers=sorted(claims[row["case"]]))
            elif row["kind"] == "effect_audit":
                row.update(coverage_start=row["occurred_at"][:11] + "00:00:00+00:00", coverage_end=row["occurred_at"])
            elif row["kind"] == "decision":
                row.update(reason="Retain checks at the original design conditions.",
                           decision_evidence=[f'{row["case"]}-goal-tradeoffs'])
            row["proof_available_at"] = row["occurred_at"]
        return rows

    def prove(self, rows):
        folder = self.directory / "ordinary.proofs" / "collector"
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        folder.parent.chmod(0o700)
        def declare(ident, value):
            payload = dict(self.scope, owner="collector", id=ident, revision="1", version=1, declaration=value)
            path = folder / (ident + ".1.declaration.json")
            raw = json.dumps(payload, sort_keys=True).encode()
            path.write_bytes(raw)
            path.chmod(0o600)
            return dict(owner="collector", id=ident, revision="1", digest=digest(raw))
        self.declaration["tolerance_source"] = declare("tolerances", dict(kind="tolerances", tolerances=self.declaration["tolerances"]))
        for case in self.declaration["cases"]:
            body = {key: value for key, value in case.items() if key != "eligibility_source"}
            case["eligibility_source"] = declare(case["id"], dict(kind="eligibility", case=body))
        cohort_pin = self.pin()
        proved = []
        for raw in rows:
            data = {field: value for field, value in raw.items() if field != "source"}
            owner = raw.get("archive_owner") or ("reviewer-a" if raw["kind"] in wave_measurements.REVIEW_KINDS else "collector")
            ident = "pin-" + digest(data)[:24]
            rev = raw["receipt_revision"]
            store = self.directory / "ordinary.proofs" / owner
            store.mkdir(parents=True, mode=0o700, exist_ok=True)
            (self.directory / "ordinary.proofs").chmod(0o700)
            artifact = b"Checked disposable fixture result bytes\n"
            evidence = store / (ident + ".artifact")
            evidence.write_bytes(artifact)
            evidence.chmod(0o600)
            body = {**self.scope, "version": 1, "cohort_digest": cohort_pin, "owner": owner, "id": ident,
                    "revision": rev, "observation": data, "artifact": dict(name=ident, digest=digest(artifact))}
            proof = store / (ident + "." + rev + ".json")
            content = json.dumps(body, sort_keys=True).encode()
            proof.write_bytes(content)
            proof.chmod(0o600)
            proved.append(dict(data, source=dict(owner=owner, id=ident, revision=rev, digest=digest(content))))
        return proved

    def verified(self, rows):
        records = self.prove(self.verified_fixtures(rows))
        return wave_measurements.report(self.store, "ordinary", self.pin(records))

    def cli(self, operation, *args, session=None):
        return subprocess.run([sys.executable, "-B", "-m", "harness.cli", "--session", session or self.store.session,
                               operation, *args], cwd=self.project, env=os.environ.copy(), text=True,
                              capture_output=True, timeout=30)

    def test_matched_goals_elapsed_and_late_receipt_through_cli(self):
        pin = self.pin(self.prove(self.verified_fixtures(events())))
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", pin)
        self.assertEqual(run.returncode, 0, run.stderr)
        view = json.loads(run.stdout)["declared_comparison"]
        self.assertEqual(view["matched_tasks"], 6)
        self.assertEqual(view["arms"]["before"]["cases"], dict(partial=1, success=1, unresolved=1))
        self.assertEqual(view["arms"]["after"]["original_goals"], dict(required=9, covered=5))
        self.assertEqual(view["arms"]["after"]["elapsed_seconds"], 7200)
        self.assertEqual(len(view["arms"]["after"]["unresolved_elapsed_seconds"]), 2)
        self.assertEqual(view["cases"][3]["route_mapping"][0]["extra"], ["tradeoff-section"])
        self.assertEqual(view["arms"]["before"]["decisions"], dict(required=3, traced=1))
        self.assertEqual(view["arms"]["after"]["decisions"], dict(required=3, traced=0))
        self.assertIn("after-1-decision-late", {item["id"] for item in view["late_evidence"]})
        self.assertEqual(view["measured_benefit"], "unestablished")

    def test_one_producer_includes_rework_and_missing_full_price(self):
        view = self.verified(events())
        self.assertEqual(view["producer_count"], 4)
        self.assertEqual(view["producer_totals"]["managed_charge"]["known"][0]["amount"], 10)
        before, after = view["arms"]["before"], view["arms"]["after"]
        self.assertEqual(before["per_verified"]["managed_charge"]["amount"], 5)
        self.assertEqual(after["per_verified"]["managed_charge"]["amount"], 5)
        self.assertEqual(before["per_verified"]["full_cost"]["amount"], 10)
        self.assertIsNone(after["per_verified"]["full_cost"])
        self.assertEqual(after["metrics"]["full_cost"]["known"][0]["amount"], 4)
        self.assertIsNone(view["comparison"]["full_cost"]["change"])

    def test_cross_arm_reuse_cost_either_allocates_or_stays_non_additive(self):
        rows = [row for row in events() if row["kind"] != "producer"]
        link = lambda case: dict(case=case, goal="tradeoffs", goal_revision="1", consumer=case)
        charge = dict(value=.3, unit="USD", basis="rate", status="measured")
        producer = event("producer", "shared", 8, 1, "joint", attempt="once",
                         consumers=[link("before-1"), link("after-1")], metrics=dict(full_cost=charge,
                             peak_memory_bytes=dict(value=100, unit="bytes", basis="process-peak", status="measured")))
        rows.append(producer)
        overlap = self.verified(rows)
        self.assertEqual(overlap["producer_count"], 1)
        self.assertTrue(overlap["arms"]["after"]["metrics"]["full_cost"]["overlap_non_additive"])
        producer["allocations"] = {"full_cost": {"before": .1, "after": .2}}
        divided = self.verified(rows)
        self.assertEqual(divided["arms"]["after"]["per_verified"]["full_cost"]["amount"], .2)
        self.assertEqual(divided["producer_totals"]["peak_memory_bytes"]["known"][0]["amount"], 100)
        for arm in ("before", "after"):
            peak = divided["arms"][arm]["metrics"]["peak_memory_bytes"]
            self.assertEqual(peak["known"][0]["amount"], 100)
            self.assertTrue(peak["overlap_non_additive"])

    def test_fails_for_wrong_session_changed_digest_and_overlapping_windows(self):
        pin = self.pin()
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", pin, session="other")
        self.assertEqual(run.returncode, 2)
        self.assertIn("comparison belongs to another caller", run.stderr)
        run = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", "a" * 64)
        self.assertEqual(run.returncode, 2)
        self.assertIn("declared comparison digest changed", run.stderr)
        self.declaration["arms"]["before"]["end"] = at(6)
        with self.assertRaisesRegex(ValueError, "must not overlap"):
            wave_measurements.report(self.store, "ordinary", self.pin())

    def test_incomplete_capture_conflict_forbidden_effect_and_mismatched_population(self):
        missing = wave_measurements.report(self.store, "ordinary", self.pin())
        self.assertEqual(missing["arms"]["before"]["attempts_coverage"], "unknown")
        self.assertIsNone(missing["comparison"]["verified_tasks"]["change"])
        rows = events()
        self.declaration["cases"][3]["dimensions"]["quality"] = "changed"
        rows.append(event("effect", "after-1", 8, 0, "forbidden", effect="edit-forbidden-file", status="OCCURRED"))
        rows.append(dict(rows[0], reviewer="conflicting"))
        view = self.verified(rows)
        self.assertEqual(view["matched_tasks"], 4)
        self.assertEqual(view["arms"]["after"]["cases"], dict(ineligible=1, failure=1, unresolved=1))
        self.assertEqual(view["conflicts"], [rows[0]["id"]])

    def test_cutoff_proof_receipt_and_treatment_are_checked_independently(self):
        rows = self.verified_fixtures(events())
        for key in ("before-1-goal-plan", "after-1-goal-plan"):
            original = next(row for row in rows if row["id"] == key)
            rows.extend([dict(original, recorded_at=at(21)),
                         dict(original, recorded_at=at(21), result="FAIL"),
                         dict(original, recorded_at=at(21), receipt_revision="2", result="FAIL"),
                         dict(original, recorded_at=at(21), id=key + "-distinct", result="FAIL")])
        delivered = next(row for row in rows if row["id"] == "after-1-goal-plan")
        delivered.update(consumer_received_at=at(19), consumer_receipt="actual-check-receipt")
        proved = self.prove(rows)
        receipt = self.pin(proved)
        baseline = wave_measurements.report(self.store, "ordinary", receipt)
        self.assertEqual([baseline["arms"][arm]["verified"] for arm in ("before", "after")], [1, 1])
        self.assertEqual(baseline["conflicts"], [])
        early_with_census = [row for row in proved if not ("-goal-plan" in row["id"] and row["recorded_at"] > at(20))]
        cutoff_reference = wave_measurements.report(self.store, "ordinary", self.pin(early_with_census))
        self.assertNotEqual(cutoff_reference["evidence_digest"], baseline["evidence_digest"])
        self.assertEqual(cutoff_reference["cutoff_evidence_digest"], baseline["cutoff_evidence_digest"])
        self.assertEqual(cutoff_reference["charge_evidence_digest"], baseline["charge_evidence_digest"])
        for field in ("verified_tasks", "elapsed_seconds"):
            self.assertEqual(cutoff_reference["comparison"][field], baseline["comparison"][field])
        for arm in ("before", "after"):
            names = {row["classification"] for row in baseline["late_evidence"] if row["id"].startswith(arm + "-1-goal-plan")}
            self.assertEqual(names, {"duplicate", "conflict", "new-revision", "new-event"})
        expected = baseline["evidence_index"]["after-1-goal-plan"]
        self.assertEqual((expected["occurred_at"], expected["proof_available_at"], expected["recorded_at"],
                          expected["consumer_received_at"]), (at(6, 1), at(6, 1), at(6, 1), at(19)))
        bad_pin = deepcopy(proved)
        target = next(row for row in bad_pin if row["id"] == "after-1-goal-architecture")
        target["source"]["digest"] = "7" * 64
        read = wave_measurements.report(self.store, "ordinary", self.pin(bad_pin))
        self.assertEqual((read["arms"]["before"]["verified"], read["arms"]["after"]["verified"]), (1, 0))
        wrong_reviewer = deepcopy(rows)
        target = next(row for row in wrong_reviewer if row["id"] == "after-1-goal-architecture")
        target["reviewer"] = "unassigned-reviewer"
        read = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(wrong_reviewer)))
        self.assertEqual(read["arms"]["after"]["verified"], 0)
        wrong_treatment = deepcopy(rows)
        start = next(row for row in wrong_treatment if row["id"] == "after-1-instruction-start")
        start["treatment_revision"] = "base"
        read = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(wrong_treatment)))
        self.assertEqual((read["arms"]["before"]["verified"], read["arms"]["after"]["verified"]), (1, 0))
        late_proof = deepcopy(rows)
        goal = next(row for row in late_proof if row["id"] == "after-1-goal-architecture")
        goal["proof_available_at"] = at(21)
        read = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(late_proof)))
        self.assertEqual((read["arms"]["before"]["verified"], read["arms"]["after"]["verified"]), (1, 0))

    def test_original_goal_mapping_and_charge_census_keep_omissions_visible(self):
        rows = self.verified_fixtures(events())
        route = next(row for row in rows if row["id"] == "after-0-route-route")
        tradeoff = next(row for row in rows if row["id"] == "after-0-goal-tradeoffs")
        architecture = next(row for row in rows if row["id"] == "after-0-goal-architecture")
        tradeoff.update(projection=route["projection"], projected_goals=["alternative-a", "alternative-b", "combined"])
        architecture.update(projection=route["projection"], projected_goals=["combined"])
        route["mapping"] = [dict(projected_goal=branch, original_goals=["tradeoffs"], relation="split",
                                 evidence=[tradeoff["id"]]) for branch in ("alternative-a", "alternative-b")]
        route["mapping"].append(dict(projected_goal="combined", original_goals=["tradeoffs", "architecture"],
                                     relation="combined", evidence=[tradeoff["id"], architecture["id"]]))
        records = self.prove(rows)
        valid = wave_measurements.report(self.store, "ordinary", self.pin(records))
        mapped = valid["cases"][3]["route_mapping"][0]
        self.assertEqual([row["status"] for row in mapped["mapping"]], ["PASS"] * 3)
        self.assertEqual(mapped["missed"], ["plan"])
        self.assertEqual(valid["arms"]["after"]["original_goals"], dict(required=9, covered=5))
        coupled = next(row for row in rows if row["id"] == "after-0-route-route")
        coupled["mapping"][1]["evidence"] = []
        coupled["mapping"][2]["evidence"] = [tradeoff["id"]]
        partial = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(rows)))
        self.assertEqual([row["status"] for row in partial["cases"][3]["route_mapping"][0]["mapping"]], ["UNKNOWN"] * 3)
        missing = [row for row in records if row.get("attempt") != "after-rework"]
        changed = wave_measurements.report(self.store, "ordinary", self.pin(missing))
        after = changed["arms"]["after"]
        self.assertEqual(after["metrics"]["managed_charge"]["known"][0]["amount"], 2)
        self.assertEqual(after["metrics"]["full_cost"]["known"][0]["amount"], 4)
        self.assertEqual(after["attempts_coverage"], "unknown")
        self.assertIsNone(after["per_verified"]["managed_charge"])
        self.assertEqual(changed["arms"]["before"]["per_verified"]["managed_charge"]["amount"], 5)
        attempt = next(row for row in rows if row.get("attempt") == "after-reuse")
        late = dict(attempt, id="known-late-charge", attempt="after-omitted-late", occurred_at=at(19),
                    proof_available_at=at(22), recorded_at=at(22))
        charged = wave_measurements.report(self.store, "ordinary", self.pin(self.prove([*rows, late])))
        self.assertEqual(charged["arms"]["after"]["metrics"]["managed_charge"]["known"][0]["amount"], 7)
        self.assertEqual(charged["arms"]["after"]["attempts_coverage"], "unknown")
        self.assertEqual(charged["arms"]["after"]["verified"], 1)

    def test_malformed_late_receipts_leave_fixed_cutoff_evidence_unchanged(self):
        rows = self.prove(self.verified_fixtures(events()))
        baseline = wave_measurements.report(self.store, "ordinary", self.pin(rows))
        goal = next(row for row in rows if row["id"] == "after-1-goal-plan")
        malformed = dict(goal, recorded_at=at(21), proof_available_at=at(1), result="FAIL")
        producer = next(row for row in rows if row.get("attempt") == "after-reuse")
        late_charge = dict(producer, id="malformed-charge", recorded_at=at(20), proof_available_at=at(21),
                           metrics={"managed_charge": {}}, consumers=[])
        ledger = [*rows, malformed, malformed, late_charge]
        observed = wave_measurements.report(self.store, "ordinary", self.pin(ledger))

        self.assertEqual(observed["cutoff_evidence_digest"], baseline["cutoff_evidence_digest"])
        self.assertNotEqual(observed["evidence_digest"], baseline["evidence_digest"])
        self.assertEqual(observed["cases"], baseline["cases"])
        self.assertEqual(observed["comparison"]["verified_tasks"], baseline["comparison"]["verified_tasks"])
        self.assertEqual(observed["producer_attempts"], baseline["producer_attempts"])
        self.assertEqual(observed["arms"]["before"], baseline["arms"]["before"])
        self.assertIsNone(observed["arms"]["after"]["per_verified"]["managed_charge"])
        invalid = observed["malformed_late_receipts"]
        self.assertEqual([(row["id"], row["classification"], row["evidence_digest"]) for row in invalid],
                         [(malformed["id"], "invalid", digest(malformed)), (late_charge["id"], "invalid", digest(late_charge))])
        raw = json.loads((self.directory / "ordinary.observations.json").read_bytes())
        self.assertEqual(raw["events"], ledger)
        early = dict(malformed, recorded_at=at(20))
        with self.assertRaisesRegex(ValueError, "proof predates"):
            wave_measurements.report(self.store, "ordinary", self.pin([*rows, early]))
        with self.assertRaisesRegex(ValueError, "ISO timestamp"):
            wave_measurements.report(self.store, "ordinary", self.pin([*rows, dict(malformed, recorded_at=None)]))

    def test_mixed_consumer_scope_preserves_known_producer_amount_without_unsafe_rate(self):
        rows = self.verified_fixtures(events())
        baseline = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(rows)))
        self.assertEqual(baseline["arms"]["after"]["per_verified"]["managed_charge"]["amount"], 5)
        for link_patch in ({"treatment_revision": "obsolete"}, {"goal_revision": "older-goal"},
                           {"case": "unmatched-identity"}):
            with self.subTest(link=link_patch):
                mixed = deepcopy(rows)
                for attempt in (row for row in mixed if row.get("attempt") == "after-reuse"):
                    attempt["consumers"][1].update(link_patch)
                observed = wave_measurements.report(self.store, "ordinary", self.pin(self.prove(mixed)))

                shared = next(row for row in observed["producer_attempts"] if row["attempt"] == "after-reuse")
                self.assertEqual([link["goal"] for link in shared["consumers"]], ["tradeoffs"])
                self.assertTrue(shared["attribution_incomplete"])
                self.assertEqual(shared["metrics"]["managed_charge"]["value"], 2)
                self.assertEqual(observed["producer_totals"]["managed_charge"], baseline["producer_totals"]["managed_charge"])
                self.assertEqual(observed["arms"]["before"], baseline["arms"]["before"])
                after = observed["arms"]["after"]
                self.assertEqual(after["metrics"]["managed_charge"]["known"][0]["amount"], 3)
                self.assertEqual(after["metrics"]["managed_charge"]["omitted"], 1)
                self.assertEqual(after["attempts_coverage"], "unknown")
                self.assertIsNone(after["per_verified"]["managed_charge"])
                self.assertEqual(after["verified"], 1)

    def test_archived_v1_claims_remain_readable_without_verified_credit(self):
        path = self.directory / "ordinary.observations.json"
        pin = self.pin(events())
        original = path.read_bytes()
        reply = self.cli("workflow-usage", "--cohort", "ordinary", "--cohort-digest", pin)
        self.assertEqual(reply.returncode, 0, reply.stderr)
        result = json.loads(reply.stdout)["declared_comparison"]
        self.assertEqual(result["proof_schema"], "legacy-reported")
        self.assertEqual(result["matched_tasks"], 6)
        self.assertEqual(result["arms"]["after"]["verified"], 0)
        self.assertIsNone(result["arms"]["after"]["per_verified"]["managed_charge"])
        self.assertEqual(path.read_bytes(), original)

    def test_observer_clock_types_and_concurrent_stage_union(self):
        row = dict(id="scope", revision="r1")
        with (patch.object(dreamon_run.time, "time", return_value=7),
              patch.object(dreamon_run, "peak", return_value=6),
              patch.object(dreamon_run, "elapsed", return_value=dict(seconds=4, cpu_seconds=2, storage_bytes=8))):
            first = dreamon_run.observe("analyse", [row], {}, 4, self.store, [], [row])
        self.assertEqual(first["stage_monotonic_seconds"], 4)
        self.assertEqual(first["process_or_child_peak_kib"], 6)
        self.assertEqual(first["encoded_input_bytes"], len(json.dumps([row], sort_keys=True, separators=(",", ":")).encode()))
        second = dict(first, started_at=6, finished_at=9, seconds=4, cpu_seconds=3, peak_kib=9)
        report = wave_measurements.stage_measurements([first, second], runner=dict(started_at=3, finished_at=10),
            terminal_dispatch_ms=650, reservation=dict(started_at=2, finished_at=20))
        self.assertEqual((report["stage_monotonic_sum_seconds"], report["stage_unix_union_seconds"],
                          report["stage_cpu_sum_seconds"], report["runner_unix_seconds"],
                          report["reservation_runner_to_completion_seconds"], report["terminal_dispatch_milliseconds"]),
                         (8, 5, 5, 7, 18, 650))
        self.assertEqual(report["process_or_child_peak_kib"], 9)
        self.assertIsNone(report["host_peak_memory_bytes"])
        self.assertIsNone(report["disk_read_bytes"])
        self.assertIsNone(wave_measurements.stage_measurements([dict(first, clock="unknown")])["stage_unix_union_seconds"])
        captured = dict(first, stage="capture", counter_source="event_cursor", bytes_read=445, bytes_written=50)
        combined = wave_measurements.stage_measurements([first, captured])
        self.assertEqual(combined["encoded_input_bytes"], first["encoded_input_bytes"])
        self.assertEqual(combined["event_log_bytes_examined"], 445)
        projected = dreamon_report.render(self.project, [dict(id="run", action="run", stages=[first],
            measurement_boundaries=dict(report, excluded_sensitive_field="private"))], persist=False)["stats"]["iteration"]
        self.assertEqual(projected["measurement_boundaries"], report)
        self.assertEqual(projected["stages"][0]["encoded_input_bytes"], first["encoded_input_bytes"])
        self.assertFalse((self.project / "tmp").exists())

    def set_gap(self, status="ACTIVE", question="required-check"):
        job = dict(self.scope, request_id="request", operation="inspect", input_digest="bound-input",
                   request=dict(input={}), evidence=dict(functional_question_gaps=[
                       dict(question_id=question, evidence_requirement="material", status="UNKNOWN",
                            question="PRIVATE TEXT EXCLUDED")]))
        ref = dict(request_id="request", operation="inspect", input_digest=job["input_digest"],
                   request_digest=digest(job["request"]))
        with self.store.transaction() as state:
            state["jobs"]["request"] = job
            state["decision_goals"]["goal"] = dict(self.scope, goal_id="goal", status=status,
                                                   revision=1, request_refs=[ref])

    def test_advice_scope_and_distinct_acknowledgment_through_cli(self):
        self.set_gap()
        args = ("--goal-id", "goal", "--request-id", "request")
        raw = self.cli("workflow-feedback", *args)
        self.assertEqual(raw.returncode, 0, raw.stderr)
        notice = json.loads(raw.stdout)
        self.assertEqual(notice["status"], "returned_to_caller")
        self.assertEqual(notice["proposed_check"]["operation"], "status")
        self.assertFalse(notice["repair_authorized"])
        self.assertNotIn("PRIVATE TEXT", raw.stdout)
        repeated = self.cli("workflow-feedback", *args)
        self.assertEqual(json.loads(repeated.stdout)["status"], "unchanged")
        ids = ("--notice-id", notice["notice_id"], "--evidence-id", "receipt")
        self.set_gap(status="STOPPED")
        shown = self.cli("workflow-feedback", *args, *ids, "--stage", "shown")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        shown = json.loads(shown.stdout)
        self.assertFalse(shown["current"])
        self.assertEqual(shown["status"], "receiver_reported")
        verified = self.cli("workflow-feedback", *args, *ids, "--stage", "verified")
        self.assertEqual(json.loads(verified.stdout)["status"], "pending_independent_evidence")
        wrong = self.cli("workflow-feedback", *args, *ids, "--stage", "shown", session="other")
        self.assertEqual(wrong.returncode, 2)
        self.assertEqual(json.loads(self.cli("workflow-feedback", *args).stdout)["status"], "no_actionable_discrepancy")
        self.set_gap(question="material-change")
        changed = interface.call(self.store, "workflow-feedback", dict(goal_id="goal", request_id="request"))
        self.assertNotEqual(changed["notice_id"], notice["notice_id"])

    def test_feedback_replays_original_receipt_and_reports_current_job_and_gap_separately(self):
        self.set_gap()
        args = ("--goal-id", "goal", "--request-id", "request")
        offered = json.loads(self.cli("workflow-feedback", *args).stdout)
        ids = ("--notice-id", offered["notice_id"], "--evidence-id", "receipt", "--stage", "used")
        first = json.loads(self.cli("workflow-feedback", *args, *ids).stdout)
        self.assertTrue(first["current"] and first["applicable_now"])
        with self.store.transaction() as state:
            state["jobs"]["request"]["revision"] = 2
        later = json.loads(self.cli("workflow-feedback", *args, *ids).stdout)
        self.assertEqual(later["id"], first["id"])
        self.assertEqual(later["recorded_at"], first["recorded_at"])
        self.assertTrue(later["current"])
        self.assertFalse(later["applicable_now"])
        revised = json.loads(self.cli("workflow-feedback", *args).stdout)
        self.assertNotEqual(revised["notice_id"], offered["notice_id"])
        self.assertEqual(revised["source"]["job_revision"], 2)
        with self.store.transaction() as state:
            state["jobs"]["request"]["evidence"]["functional_question_gaps"][0]["question_id"] = "later-gap"
        changed = json.loads(self.cli("workflow-feedback", *args).stdout)
        self.assertEqual(changed["source"]["question_id"], "later-gap")
        self.assertNotEqual(changed["source"]["gap_revision"], revised["source"]["gap_revision"])



if __name__ == "__main__":
    unittest.main()

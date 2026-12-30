import copy
import json
from pathlib import Path
import tempfile
import unittest

from kb.dreamon_report import REPORTS, render


def run(identifier, *stages, stop="complete"):
    return dict(id=identifier, area="engine", revision="abc123", stop=stop, stages=list(stages))


def stage(name="capture", **fields):
    return {"stage": name, "status": "complete", **fields}


class DreamOnReportTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_selection_deduplicates_stages_and_filters_private_reasons(self):
        for choice in ("REPAIR", "CONTROLLED_RESEARCH", "PROCEDURE_PROPOSAL", "REUSE", "NO_ACTION"):
            row = dict(ranking=dict(risk=["safety", "private"], comparison="TRADE_OFF"),
                       proposal=dict(action=choice, action_reason="private"),
                       follow_up=dict(decision="REVIEW", later_exposures=3, recurrences=1, reasons=["private"]))
            result = render(self.root, [run("x", *(stage(s, records=[row]) for s in ("analyse", "propose")))])
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(result["markdown"].count("Recurrences — 1."), 1)
            self.assertIn("safety, trade off", result["markdown"])
            self.assertIn(choice.lower().replace("_", " "), result["markdown"])

    def test_malformed_selection_withholds_untrusted_values(self):
        for count in (True, -1, 4, None):
            row = dict(ranking={"comparison": ["secret"]}, proposal={"action": "secret"},
                       follow_up=dict(decision="REVIEW", later_exposures=3, recurrences=count))
            result = render(self.root, [run("x", stage("analyse", records=[row]))])
            self.assertNotIn("secret", json.dumps(result))
            self.assertNotIn("Recurrences —", result["markdown"])

    def test_direct_success_and_offline_render(self):
        data = [run("first", stage(seconds=2, cpu_seconds=1, peak_kib=400, inputs=3, outputs=2))]
        original = copy.deepcopy(data)
        result = render(self.root, data)
        metrics = result["stats"]["summary"]["work"]["improvement"]["metrics"]
        self.assertEqual(metrics["inputs"], dict(observed=3, measured=1, expected=1, complete=True))
        self.assertEqual(metrics["peak_kib"]["observed"], 400)
        self.assertIn("abc123", result["markdown"])
        self.assertEqual(data, original)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_legacy_readiness_replay_preserves_the_partial_stage(self):
        journal = dict(id="journal:first", kind="journal_revision", occurrences=4, evidence=["first"])
        finding = dict(id="finding", kind="failure", evidence=["first"])
        historical = run("historical", stage("consolidate", outputs=0),
                         stage("analyse", records=[finding, journal]), stage("propose", records=[finding]),
                         stage("implement", status="PARTIAL", outputs=0, failed=1,
                               records=[], missing=["proposal requires evidence or a decision"]),
                         stop="decision_required")
        historical["remaining"] = 2
        before = copy.deepcopy(historical)
        rendered = render(self.root, [historical], persist=True)
        summary = rendered["stats"]["iteration_summary"]
        counts = dict(source_observations=4, stage_attempts=4, readiness_stops=1, readiness_only_stages=1,
                      partial_stages=1, execution_errors=0, failures=0, verified_effects=0)
        self.assertEqual({key: summary[key] for key in counts}, counts)
        self.assertEqual(rendered["stats"]["summary"], summary)
        stored = json.loads((self.root / rendered["paths"]["iteration_json"]).read_text())
        self.assertEqual(stored["summary"], summary)
        text = rendered["markdown"]
        self.assertIn("The check stopped before any patch attempt.", text)
        self.assertIn("Consolidation found no new input revisions.", text)
        self.assertIn("The queue retained 2 pending items.", text)
        self.assertIn("Diagnostics | 1", text)
        self.assertEqual(historical, before)

    def test_refused_implementation_supersedes_proposal_readiness(self):
        refused = dict(id="finding", receipt=dict(status="refused", cause="private-verification"))
        attempt = stage("implement", status="PARTIAL", records=[refused])
        item = dict(run("retry", stage("propose"), attempt, stop="decision_required"), readiness_stop=True)
        result = render(self.root, [item])
        self.assertEqual(result["stats"]["summary"]["readiness_stops"], 0)
        self.assertNotIn("readiness_reason", result["stats"]["iteration"])
        self.assertIn("refused", result["markdown"])
        self.assertNotIn("private-verification", json.dumps(result))

    def test_readiness_without_attempt_keeps_distinct_effects_and_errors(self):
        applied = dict(id="finding", receipt=dict(status="applied", commit="commit-one"))
        recovery = dict(id="finding", receipt=dict(status="applied", commit="commit-one", recovered=True))
        good = run("good", stage("implement", records=[applied]), stage("implement", records=[recovery]))
        readiness = dict(run("gated", stop="decision_required"), readiness_stop=True, remaining=1)
        error = run("error", stage("analyse", status="PARTIAL", execution_error=True),
                    stage("capture", status="INTERRUPTED"))
        result = render(self.root, [good, error, readiness])
        overall = result["stats"]["summary"]
        latest = result["stats"]["iteration_summary"]
        self.assertEqual((overall["readiness_stops"], overall["execution_errors"], overall["failures"]), (1, 1, 1))
        self.assertEqual((overall["verified_effects"], overall["effect_receipts"]), (1, 2))
        self.assertEqual((latest["stage_attempts"], latest["readiness_stops"]), (0, 1))
        self.assertIn("Stage attempts — 0.", result["markdown"])
        self.assertEqual(result["stats"]["iteration"]["readiness_reason"],
                         "The proposal needs evidence or a decision before DreamOn can attempt a patch.")
        self.assertIn("Stage attempts — 4.", result["cumulative_markdown"])

    def test_scope_handoff_preserves_missing_constraints_without_exposing_values(self):
        for field in ("units", "discipline", "protocol_revision", "remedy scope.tolerance",
                      "remedy scope.dependencies", "remedy scope.stage"):
            item = dict(observation_index=0, disposition="CLAIMED_REMEDY", next_fact=field)
            record = dict(id="finding", observation_dispositions=[item])
            result = render(self.root, [run("review", stage("analyse", records=[record]))])
            self.assertIn(field, result["markdown"])
            for unsafe in ("private-value", "remedy scope.private-value", "units private-value"):
                item["next_fact"] = unsafe
                result = render(self.root, [run("review", stage("analyse", records=[record]))])
                self.assertNotIn(unsafe, json.dumps(result))

    def test_observation_review_retains_public_scope_and_redacts_private_text(self):
        rows = [dict(observation_index=0, disposition="VERIFIED_REMEDY", component="private-component",
                     reason="private-reason", has_observation_evidence=True, next_fact=None),
                dict(observation_index=1, disposition="CLAIMED_REMEDY", next_fact="applicable passing verification"),
                dict(observation_index=2, disposition="UNRESOLVED", next_fact="private-next-fact")]
        evidence = dict(id="finding", revision="rev-1", kind="failure", observation_dispositions=rows)
        refused = dict(id="other", receipt=dict(status="refused", cause="private-refusal"))
        stages = (stage("analyse", records=[evidence, evidence]),
                  stage("propose", records=[evidence]), stage("implement", records=[refused]))
        result = render(self.root, [run("review", *stages)])
        self.assertEqual(result["stats"]["summary"]["source_observations"], 3)
        self.assertIn("An applicable check supports the reported remedy.", result["markdown"])
        self.assertIn("applicable passing verification", result["markdown"])
        self.assertIn("See saved observation", result["markdown"])
        self.assertIn("See the saved implementation receipt", result["markdown"])
        self.assertNotIn("private-", json.dumps(result))

    def test_observation_identity_distinguishes_matching_indexes_in_two_revisions(self):
        first = "observation:" + "1" * 64
        second = "observation:" + "2" * 64
        record = dict(id="finding", observation_dispositions=[
            dict(observation_index=0, observation_id=first, disposition="UNRESOLVED", next_fact={}),
            dict(observation_index=0, observation_id=second, disposition="CONFLICT",
                 next_fact="resolve conflicting scope"),
            dict(observation_index=1, observation_id="private-id", disposition="UNRESOLVED"),
        ])
        result = render(self.root, [run("review", stage("propose", records=[record]))])
        self.assertEqual(result["stats"]["summary"]["source_observations"], 3)
        self.assertIn(first, result["markdown"])
        self.assertIn(second, result["markdown"])
        self.assertIn("resolve conflicting scope", result["markdown"])
        self.assertNotIn("private-id", json.dumps(result))

    def test_partial_and_budget_stages_count_no_exception_without_error_evidence(self):
        observation = dict(id="record", readiness_stop=True, execution_error=True)
        result = render(self.root, [run("budget", stage("analyse", status="PARTIAL", records=[observation]),
                                        stage("implement", status="TIMEOUT"), stop="budget_seconds")])
        self.assertEqual(result["stats"]["summary"]["execution_errors"], 0)
        self.assertEqual(result["stats"]["summary"]["readiness_stops"], 0)
        public_record = result["stats"]["iteration"]["stages"][0]["records"][0]
        self.assertNotIn("readiness_stop", public_record)
        self.assertNotIn("execution_error", public_record)

    def test_legacy_partial_without_exact_precondition_keeps_uncertainty(self):
        stages = (
            stage("analyse", records=[dict(id="finding", kind="failure")]),
            stage("implement", status="PARTIAL", outputs=0, failed=1, records=[],
                  missing=["proposal requires evidence or a decision", "independent failure"]),
            stage("implement", records=[dict(receipt=dict(status="applied"))]),
        )
        result = render(self.root, [run("incomplete", *stages, stop="decision_required")])
        summary = result["stats"]["summary"]
        self.assertIsNone(summary["source_observations"])
        self.assertEqual(summary["source_observation_coverage"]["expected"], 1)
        self.assertEqual(summary["readiness_stops"], 0)
        self.assertEqual(summary["unconfirmed_effect_receipts"], 1)
        self.assertNotIn("stopped before any patch attempt", result["markdown"])

    def test_duplicate_and_conflicting_journal_counts_keep_other_sources(self):
        row = dict(id="journal:dup", kind="journal_revision", occurrences=4, evidence=["one"])
        bad = dict(id="journal:bad", kind="journal_revision", occurrences=1, evidence=["two"])
        sources = [row, row, bad, dict(bad, occurrences=3)]
        result = render(self.root, [run("first", stage("analyse", records=sources)),
                                    run("second", stage("analyse", records=[row]))])
        coverage = result["stats"]["summary"]["source_observation_coverage"]
        self.assertEqual(coverage, dict(observed=4, measured=1, expected=2, complete=False))

    def test_shared_references_and_overlapping_attempts(self):
        shared = {"id": "event-1", "kind": "event", "evidence": [{"ref": "journal/1"}]}
        a = stage("capture", id="s1", seconds=8, peak_kib=200, started_at=1, finished_at=9,
                  clock="host", records=[shared])
        b = stage("consolidate", id="s2", seconds=5, peak_kib=150, started_at=6, finished_at=11,
                  clock="host", records=[shared], evidence=["journal/1"])
        summary = render(self.root, [run("first", a, b), run("second", a)])["stats"]["summary"]
        self.assertEqual(summary["duplicated_stages"], 1)
        self.assertEqual(summary["duplicated_records"], 1)
        self.assertEqual(summary["evidence"], ["journal/1"])
        resources = summary["work"]["improvement"]
        self.assertEqual(resources["metrics"]["seconds"]["observed"], 13)
        self.assertEqual(resources["wall_seconds"], {"host": 10})
        self.assertEqual(resources["metrics"]["peak_kib"]["observed"], 200)

    def test_repair_separates_ordinary_work_and_rebuilds_local_reports(self):
        event = {"id": "try-1", "kind": "measurement", "work": "ordinary", "seconds": 9,
                 "input_tokens": 10, "charge": 0.1, "currency": "USD", "rate_version": "v1",
                 "charge_basis": "client_estimate", "prompt": "private text"}
        goal = {"id": "outcome-1", "kind": "goal_outcome", "goal_id": "goal-1",
                "eligible": True, "verified": True, "requested_at": 1, "verified_at": 15, "clock": "host"}
        first = run("first", stage("analyse", seconds=1, records=[event]))
        second = run("second", stage("implement", seconds=4, records=[goal]))
        root_index = self.root / REPORTS.parent / "README.md"
        root_index.parent.mkdir(parents=True)
        root_index.write_text("# Existing index\n")
        result = render(self.root, [first, second], persist=True)
        summary = result["stats"]["summary"]
        self.assertEqual(summary["work"]["ordinary"]["metrics"]["seconds"]["observed"], 9)
        self.assertEqual(summary["work"]["improvement"]["metrics"]["seconds"]["observed"], 5)
        self.assertEqual(summary["time_to_verified_success"], {"goal-1": 14})
        self.assertEqual(summary["verified_goal_rate"], 1)
        index = (self.root / result["paths"]["index"]).read_text()
        self.assertIn("iterations/first.md", index)
        self.assertIn("iterations/second.json", index)
        persisted = (self.root / result["paths"]["cumulative_json"]).read_text()
        self.assertEqual(json.loads(persisted), result["stats"])
        self.assertNotIn("private text", persisted)
        self.assertTrue(root_index.read_text().startswith("# Existing index\n"))
        before = (self.root / result["paths"]["index"]).stat().st_mtime_ns
        render(self.root, [first, second], persist=True)
        self.assertEqual((self.root / result["paths"]["index"]).stat().st_mtime_ns, before)

    def test_truncated_ledger_keeps_independent_stage_and_recovers(self):
        observations = [run("damaged", None, stage(status="failed", inputs="2", records={"oops": True})),
                        run("good", stage(inputs=5, outputs=0))]
        summary = render(self.root, observations)["stats"]["summary"]
        self.assertEqual(summary["malformed_stages"], 1)
        self.assertEqual(summary["malformed_records"], 1)
        self.assertEqual(summary["failures"], 1)
        self.assertEqual(summary["work"]["improvement"]["metrics"]["inputs"],
                         dict(observed=5, measured=1, expected=2, complete=False))
        recovered = render(self.root, [run("damaged", stage(inputs=2)), observations[1]])
        self.assertEqual(recovered["stats"]["summary"]["malformed_stages"], 0)

    def test_conflicting_record_and_iteration_ids_are_excluded_from_totals(self):
        a = {"id": "event", "kind": "event", "evidence": ["journal/a"]}
        b = {"id": "event", "kind": "event", "evidence": ["journal/b"]}
        collision = [run("same", stage(seconds=7)), run("same", stage(seconds=8))]
        good = run("good", stage(seconds=1, records=[a, b]))
        result = render(self.root, [*collision, good], persist=True)
        summary = result["stats"]["summary"]
        self.assertEqual(summary["conflicting_iterations"], ["same"])
        self.assertEqual(summary["conflicting_records"], ["event"])
        self.assertEqual(summary["records"], 0)
        self.assertEqual(summary["work"]["improvement"]["metrics"]["seconds"]["observed"], 1)
        self.assertTrue((self.root / REPORTS / "iterations/good.md").is_file())
        self.assertFalse((self.root / REPORTS / "iterations/same.md").exists())
        self.assertEqual(len(result["stats"]["iterations"]), 3)

    def test_partial_charge_and_token_ledgers_retain_expense_for_failed_attempts(self):
        charges = dict(charge=1.5, currency="USD", charge_basis="billed", rate_version="v1")
        a = stage(status="failed", seconds=2, input_tokens=3, output_tokens=0, **charges)
        b = stage(seconds=4, charge=3, currency="EUR", rate_version="v2", charge_basis="billed")
        c = stage(seconds=1, charge=100, currency="USD")
        result = render(self.root, [run("first", a, b, c, stop="failed")])
        summary = result["stats"]["summary"]
        improvement = summary["work"]["improvement"]
        self.assertEqual(improvement["charges"]["measured"], 2)
        self.assertEqual(improvement["charges"]["expected"], 3)
        self.assertEqual([(group["currency"], group["observed"]) for group in improvement["charges"]["groups"]],
                         [("EUR", 3), ("USD", 1.5)])
        self.assertEqual(improvement["metrics"]["output_tokens"],
                         dict(observed=0, measured=1, expected=3, complete=False))
        self.assertIsNone(improvement["metrics"]["cached_tokens"]["observed"])
        self.assertIsNone(summary["cost_per_verified_goal"])

    def test_failed_output_path_preserves_existing_destination_and_can_retry(self):
        outside = self.root / "other"
        outside.mkdir()
        control = outside / "README.md"
        control.write_text("untouched")
        base = self.root / REPORTS
        base.parent.mkdir(parents=True)
        base.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            render(self.root, [run("safe", stage())], persist=True)
        self.assertEqual(control.read_text(), "untouched")
        base.unlink()
        self.assertTrue(render(self.root, [run("safe", stage())], persist=True)["paths"]["iteration"])

    def test_empty_input_invalid_clock_and_identifier(self):
        empty = render(self.root, [])["stats"]["summary"]
        self.assertEqual(empty["iterations"], 0)
        self.assertIsNone(empty["work"]["improvement"]["metrics"]["seconds"]["observed"])
        invalid = stage(seconds=float("nan"), peak_kib=True, started_at=5, finished_at=4, clock="host")
        result = render(self.root, [run("latest", invalid)])
        metrics = result["stats"]["summary"]["work"]["improvement"]
        self.assertEqual(metrics["wall_seconds"], {})
        self.assertIsNone(metrics["metrics"]["seconds"]["observed"])
        self.assertIsNone(metrics["metrics"]["peak_kib"]["observed"])
        with self.assertRaises(ValueError):
            render(self.root, [run("nested/unsafe", stage())], persist=True)
        self.assertEqual(list(self.root.iterdir()), [])


    def test_pending_goal_and_dispatch_enrich_cumulative_metrics_without_double_charge(self):
        goal = dict(id="goal:one", kind="goal_outcome", goal_id="g@1", eligible=True, evidence=["goal-start"])
        attempt = dict(id="dispatch:one", kind="measurement", work="ordinary", calls=0,
                       charge=None, unit="provider-credits", rate_version="rate4", charge_basis="billed",
                       status="CLAIMED", dispatch_settled=False)
        complete = dict(goal, verified=True, requested_at=2, verified_at=15, clock="unix",
                        managed_attribution_complete=True, attribution_attempts=[attempt["id"]], evidence=["goal-end"])
        settled = dict(attempt, charge=7, calls=1, status="VERIFIED", dispatch_settled=True, input_tokens=99)
        for ledger in ([goal, attempt], [attempt, goal]):
            first = run("pending", stage(records=ledger))
            second = run("settled", stage(records=[complete, settled]))
            for sequence in ([first, second], [second, first]):
                summary = render(self.root, sequence)["stats"]["summary"]
                self.assertEqual(summary["conflicting_records"], [])
                self.assertEqual(summary["time_to_verified_success"], {"g@1": 13})
                self.assertEqual(summary["managed_dispatch_cost_per_verified_goal"][0]["cost_per_verified_goal"], 7)
                totals = summary["work"]["ordinary"]["metrics"]
                self.assertEqual((totals["calls"]["observed"], totals["input_tokens"]["observed"]), (1, 99))
                self.assertEqual(set(summary["evidence"]), {"goal-start", "goal-end"})

    def test_conflicting_settled_attempts_and_goal_outcomes_stay_excluded(self):
        attempt = dict(id="dispatch:one", kind="measurement", work="ordinary", dispatch_settled=True,
                       status="VERIFIED", charge=3, unit="provider-credits", rate_version="rate4", charge_basis="billed")
        goal = dict(id="goal:one", kind="goal_outcome", goal_id="g@1", eligible=True, verified=True)
        other = dict(id="dispatch:two", kind="measurement", work="ordinary", charge=5,
                     unit="provider-credits", rate_version="rate4", charge_basis="billed")
        history = [run("first", stage(records=[attempt, goal])),
                   run("second", stage(records=[dict(attempt, charge=99), dict(goal, verified=False), other]))]
        summary = render(self.root, history)["stats"]["summary"]
        self.assertEqual(summary["conflicting_records"], ["dispatch:one", "goal:one"])
        self.assertEqual(summary["work"]["ordinary"]["charges"]["groups"][0]["observed"], 5)
        self.assertIsNone(summary["verified_goal_rate"])

    def test_ordinary_effect_comparisons_project_only_aggregate_quality(self):
        effect = dict(baseline=dict(exposures=3, verified_successes=2, known_success_results=3),
                      later=dict(exposures=4, recurrences=1, known_recurrence_results=4),
                      recurrence_rate=0.25, baseline_ids=["private-baseline-id"], later_ids=["private-later-id"],
                      excluded=[dict(id="private-exposure-id", reason="private failure reason")],
                      next_cause="private cause", missing=["later recurrence results", "private gap"],
                      comparisons=dict(success_rate=dict(baseline=2 / 3, later=0.75),
                                       seconds_per_exposure=dict(baseline=12, later=10),
                                       cost_per_exposure=dict(baseline=5, later=7, currency="EUR"),
                                       private_metric=dict(baseline=5, later=7)))
        finding = dict(id="f-1", revision="r-2", ordinary_effect=effect)
        data = render(self.root, [run("first", stage(records=[finding])), run("second", stage(records=[finding]))])
        aggregate, = data["stats"]["summary"]["ordinary_effects"]
        self.assertEqual(aggregate["baseline"]["exposures"], 3)
        self.assertEqual(aggregate["later"]["known_recurrence_results"], 4)
        self.assertEqual(aggregate["recurrence_rate"], 0.25)
        self.assertEqual(aggregate["excluded_count"], 1)
        self.assertEqual(aggregate["comparisons"]["cost_per_exposure"]["currency"], "EUR")
        self.assertEqual(aggregate["missing"], ["later recurrence results"])
        self.assertIn("| Seconds per exposure | 12 | 10 | s |", data["cumulative_markdown"])
        self.assertNotIn("private", json.dumps(data))

    def test_invalid_comparisons_and_conflicting_effects_stay_unavailable(self):
        effect = dict(later=dict(exposures=1), recurrence_rate=2,
                      comparisons=dict(success_rate=dict(baseline=1, later=-1),
                                       cost_per_exposure=dict(baseline=5, later=7, currency="private-units")))
        finding = dict(id="f-1", revision="r-2", ordinary_effect=effect)
        first = run("first", stage(records=[finding]))
        projected, = render(self.root, [first])["stats"]["summary"]["ordinary_effects"]
        self.assertIsNone(projected["recurrence_rate"])
        self.assertEqual(projected["comparisons"], {})
        changed = dict(finding, ordinary_effect=dict(effect, later=dict(exposures=2)))
        result = render(self.root, [first, run("second", stage(records=[changed]))])
        self.assertEqual(result["stats"]["summary"]["ordinary_effects"], [])
        self.assertEqual(result["stats"]["summary"]["conflicting_ordinary_effects"], ["f-1@r-2"])

    def test_shared_attempt_and_failed_charge(self):
        def read(goals, attempts):
            return render(self.root, [run("x", stage(records=goals+attempts))])["stats"]["summary"]
        attempt = dict(id="dispatch:a", kind="measurement", work="ordinary", charge=6, unit="USD",
                       rate_version="rate4", charge_basis="billed", dispatch_settled=True)
        other = dict(attempt, id="dispatch:b", charge=2, status="FAILED")
        first = dict(id="goal:a", kind="goal_outcome", goal_id="a", eligible=True, verified=True, traceable=False,
                     first_pass=False, retries=1, managed_attribution_complete=True, attribution_attempts=["dispatch:a"])
        second = dict(first, id="goal:b",goal_id="b", first_pass=True, retries=0, traceable=True)
        failed = dict(second, verified=False, first_pass=False, attribution_attempts=["dispatch:b"])
        for goals, attempts, expected in (([first,second],[attempt],3), ([first,failed],[attempt,other],8),
                                          ([first],[attempt,attempt],6), ([first],[dict(attempt,charge=0)],0)):
            result = read(goals, attempts)
            cost, = result["managed_dispatch_cost_per_verified_goal"]
            self.assertEqual(cost["cost_per_verified_goal"], expected)
            self.assertEqual(result["verified_after_repair"], 1)
        result = read([first,failed],[attempt,other])
        self.assertEqual(result["traceable_goals"],1)
        self.assertEqual(result["traceable_verified_goals"],0)
        for goals, attempts in (([first],[attempt,other]), ([first,failed],[attempt]),
                                ([first],[dict(attempt,dispatch_settled=False)]),
                                ([first],[dict(attempt,charge=None)]),
                                ([first,failed],[attempt,dict(other,unit="EUR")]),
                                ([first,failed,dict(failed,verified=True)],[attempt,other])):
            self.assertEqual(read(goals, attempts)["managed_dispatch_cost_per_verified_goal"], [])

    def test_independent_correctness_and_retries(self):
        from kb.wave_metrics import reliability
        def row(name, success=True, **extra):
            return dict(dict(case_id="pump",occasion_id=name,required_k=2,independent=True,
                             evidence=[name],check_receipt=name,first_pass=success,verified_success=success),**extra)
        a,b = row("a"),row("b")
        for rows, fraction, failed, repairs in (([a,b],1,0,0),([a,row("b",first_pass=False)],1,0,1),
                ([a,row("b",False)],0,1,0),([row("a",False),row("b",False)],0,2,0),([a,a,b],1,0,0)):
            outcome = reliability(rows)
            self.assertEqual((outcome["all_correct_fraction"],outcome["failed"],outcome["after_repair"]),
                             (fraction,failed,repairs))
            self.assertEqual(outcome["occasions"],2)
        for rows in ([a], [a,a], [a,row("b", independent=False)], [a,row("b",required_k=3)],
                     [a,row("b",evidence=[])],[a,b,row("b",False)], [a,dict(a,occasion_id="b")],
                     [a,row("b",False,first_pass=True)],[a,b,row("c",case_id="shaft")],[]):
            self.assertIsNone(reliability(rows)["all_correct_fraction"])
        counts=reliability([a,b])
        effect=dict(baseline=dict(reliability=counts),later=dict(reliability=counts))
        data=render(self.root,[run("one",stage(records=[dict(id="r",ordinary_effect=effect)]))])
        self.assertIn("Groups correct every time 1/1",data["markdown"])

    def test_historical_and_current_comparison_views(self):
        from kb import goal_comparison as g
        def view(values):
            effect=dict(baseline=dict(exposures=3),later=dict(exposures=4),comparisons=values)
            data=render(self.root,[run("one",stage(records=[dict(id="r",ordinary_effect=effect)]))])
            return data["markdown"],data["stats"]["summary"]["ordinary_effects"][0]["comparisons"]
        for key in g.AXES:
            axes={key:True}
            for previous in (dict(axes=axes), dict(axes=axes,assessment_version=1),
                             dict(axes=axes,assessment_version=2,assessment={"axes":{}})):
                text,values=view(previous)
                self.assertIn("historical_axes",values)
                self.assertNotIn("axes",values)
                self.assertNotIn("— Yes",text)
            proof=dict(version=2,axes=axes,reasons=[g.REASONS[8],"private-gap"],
                       metrics={"cost":dict(before=4,after=1,change=-3,unit="USD",relation="LOWER",compliance="PASS")},
                       success_constraints=["cost","private-data"])
            text,values=view(dict(assessment_version=2,assessment=proof,axes=axes))
            self.assertTrue(values["axes"][key])
            self.assertIn("| cost | 4 | 1 | -3 | USD | LOWER | PASS |",text)
            self.assertNotIn("private",text)
            self.assertIn(g.REASONS[8],text)

    def test_goal_reader_to_qualified_comparison(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from harness import workflow_usage
        from kb.goal_comparison import assess
        try:
            from .test_goal_comparison import policy, sample
            from .test_dreamon_usage import attempt, event, goal
        except ImportError:
            from test_goal_comparison import policy, sample
            from test_dreamon_usage import attempt, event, goal

        def snapshot(prefix, cost, end, fault=None):
            store=SimpleNamespace(key="project",session="session",actor="actor",project=Path("."))
            state=dict(decision_goals={"g":goal(status="COMPLETED",completed=end)}, attempts={})
            scope=dict(goal_id="g",goal_revision=1)
            rows=[event(prefix+"start","submission",received_at=1,**scope),
                  event(prefix+"end","goal",status="complete",remaining_count=0,**scope)]
            for name, status, charge in (("x","FAILED",1),("y","VERIFIED",cost)):
                rows.append(event(prefix+name,"operation",attempt_id=name,status=status,
                                  input_digest="input",output_digest="value",elapsed_s=1,**scope))
                state["attempts"][name]=dict(attempt(status=status,charge=charge,uncertain_sends=0,
                                                      retries=0),billing="EUR")
            if fault=="proof":
                rows[1].pop("check_digest")
            if fault=="missing":
                del state["attempts"]["x"]["charge"]
            if fault=="orphan":
                rows.pop(2)
            with patch.object(workflow_usage.incidents,"events",return_value=(rows,[])):
                measure=workflow_usage.report(store,state)["goal_accounting"]["comparison"]
            # The fixture supplies independent scope and repeatability evidence, never measured costs.
            context=sample(prefix)
            return measure | {key:context[key] for key in ("context","uncertainty","independent_trials",
                "consistent_correct","trial_ids","repeatability_source","quality_pass","duties_pass")}

        before=snapshot("old",5,9)
        self.assertEqual(before["cost_per_success"],6)
        for cost,end,key in ((5,7,"faster_at_equal_cost_and_success"),(3,9,"cheaper_at_equal_success"),
                             (3,7,"joint_reduction")):
            after=snapshot("new",cost,end)
            verdict=assess(before,after,policy())
            self.assertTrue(verdict["axes"][key],verdict["reasons"])
            effect=dict(baseline=dict(exposures=1),later=dict(exposures=1),comparisons=dict(
                assessment_version=2,assessment=verdict,axes=verdict["axes"]))
            report=render(self.root,[run("one",stage(records=[dict(id="r",ordinary_effect=effect)]))])
            self.assertIn(key.replace("_"," ").capitalize()+" — Yes",report["markdown"])
        for fault in ("proof","missing","orphan"):
            result=assess(before,snapshot("new",1,5,fault),policy())
            self.assertNotIn(True,result["axes"].values(),fault)

    def test_partial_capture_does_not_elevate_success(self):
        for gaps in (1,2,-1,None,True):
            goal=dict(id="goal:one",kind="goal_outcome",eligible=True,goal_id="a",verified=True,
                      capture_diagnostics=gaps)
            summary=render(self.root,[run("one",stage(records=[goal]))])["stats"]["summary"]
            self.assertFalse(summary["outcome_coverage_complete"])
            self.assertIsNone(summary["verified_goal_rate"])
            self.assertEqual(summary["observed_verified_goals"],1)

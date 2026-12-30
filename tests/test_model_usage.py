import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness import workflow_usage


class ModelUsage(unittest.TestCase):
    def attempt(self, **fields):
        return dict(dict(
            request_id="request", session="session", task="review", status="VERIFIED",
            actual_model="Lab/Review:A", actual_model_version="2026-02",
            revision="deployment-1", billing="fixture-units", rate_version="rate-1",
            reservation=0, charge=12, retries=0, elapsed_s=2.5,
            usage=dict(input_tokens=120, output_tokens=20, total_tokens=140),
        ), **fields)

    def usage(self, *attempts, **scope):
        store = SimpleNamespace(key="project", actor="actor", session="session", project=Path("."))
        state = {"attempts": dict(enumerate(attempts))}
        with patch("harness.incidents.events", return_value=([], [])):
            return workflow_usage.report(store, state, **scope)["dispatch_usage"]

    def test_verified_cost_includes_paid_failures_and_sums_usage(self):
        accepted = self.attempt()
        failed = self.attempt(status="FAILED", charge=6, retries=1, elapsed_s=1.5,
                              usage=dict(prompt_tokens=40, completion_tokens=5, total_tokens=45))
        accepted_again = self.attempt(task="drawing")
        usage = self.usage(accepted, failed, accepted_again)
        row, = usage["by_model"]
        self.assertEqual(len(usage["cohorts"]), 2)
        self.assertEqual((row["attempts"], row["verified"], row["charge"], row["cost_per_verified"]), (3, 2, 30, 15))
        self.assertEqual((row["retries"], row["elapsed_s"]), (1, 6.5))
        self.assertEqual(row["actual_tokens"], dict(input_tokens=280, output_tokens=45, total_tokens=325))
        self.assertEqual(row["coverage"], dict.fromkeys(row["coverage"], 3))

    def test_model_version_deployment_billing_and_rates_are_independent(self):
        base = self.attempt()
        variants = dict(actual_model="Lab/Review:B", actual_model_version="2026-03", revision="deployment-2",
                        billing="other-units", rate_version="rate-2")
        alternatives = tuple(self.attempt(**{field: value}) for field, value in variants.items())
        rows = self.usage(base, *alternatives)["by_model"]
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows, self.usage(*reversed((base, *alternatives)))["by_model"])
        for field, value in variants.items():
            field = "deployment_revision" if field == "revision" else field
            row, = [item for item in rows if item[field] == value]
            self.assertEqual((row["attempts"], row["cost_per_verified"]), (1, 12))

    def test_request_and_session_filter_retain_observed_zeros(self):
        zero = self.attempt(charge=0, elapsed_s=0, usage=dict(input_tokens=0, output_tokens=0, total_tokens=0))
        usage = self.usage(zero, self.attempt(session="other"), self.attempt(request_id="other"), request_id="request")
        row, = usage["by_model"]
        self.assertEqual((row["attempts"], row["charge"], row["cost_per_verified"], row["elapsed_s"], row["retries"]),
                         (1, 0, 0, 0, 0))
        self.assertEqual(row["actual_tokens"], dict(input_tokens=0, output_tokens=0, total_tokens=0))
        self.assertEqual(usage["actual_tokens"], row["actual_tokens"])

    def test_missing_cost_tokens_retries_and_elapsed_keep_independent_coverage(self):
        incomplete = self.attempt(status="FAILED", charge=None, retries=None, elapsed_s=None,
                                  usage=dict(prompt_tokens=10))
        valid = self.attempt(actual_model="Lab/Independent", charge=4)
        rows = self.usage(self.attempt(), incomplete, valid)["by_model"]
        row, = [item for item in rows if item["actual_model"] == "Lab/Review:A"]
        self.assertEqual((row["charge"], row["cost_per_verified"], row["retries"], row["elapsed_s"]), ("UNKNOWN",) * 4)
        self.assertEqual(row["observed"]["charge"], 12)
        self.assertEqual(row["actual_tokens"], dict(input_tokens=130, output_tokens="UNKNOWN", total_tokens="UNKNOWN"))
        self.assertEqual(row["coverage"], dict(charge=1, input_tokens=2, output_tokens=1, total_tokens=1,
                                               retries=1, elapsed_s=1))
        self.assertEqual(rows[0]["cost_per_verified"], 4)
        recovered, = self.usage(self.attempt(), dict(incomplete, charge=3, retries=1, elapsed_s=0.5,
                                                    usage=dict(input_tokens=10, output_tokens=1)))["by_model"]
        self.assertEqual((recovered["cost_per_verified"], recovered["retries"], recovered["elapsed_s"]), (15, 1, 3))
        self.assertEqual(recovered["actual_tokens"]["total_tokens"], "UNKNOWN")

    def test_partial_token_accounting_across_models_and_conflicting_aliases(self):
        partial = self.attempt(actual_model="B", usage=dict(prompt_tokens=0, output_tokens=True))
        conflict = self.attempt(usage=dict(input_tokens=2, prompt_tokens=4, completion_tokens=1))
        usage = self.usage(self.attempt(), partial, conflict, self.attempt(usage=None))
        self.assertEqual(usage["actual_tokens"], "UNKNOWN")
        self.assertEqual(usage["token_coverage"], "incomplete")
        summary = usage["token_subtotals"]
        self.assertEqual(summary["input_tokens"], dict(observed=122, measured=3, eligible=4,
                                                       missing=1, invalid=0, conflicting=1))
        self.assertEqual(summary["output_tokens"], dict(observed=21, measured=2, eligible=4,
                                                        missing=1, invalid=1, conflicting=0))
        self.assertEqual(summary["total_tokens"]["observed"], 140)
        self.assertEqual(summary["total_tokens"]["measured"], 1)
        self.assertEqual(self.usage(partial)["token_subtotals"]["input_tokens"]["observed"], 0)
        self.assertEqual(self.usage(partial)["token_subtotals"]["output_tokens"]["observed"], "UNKNOWN")
        row, = self.usage(conflict)["by_model"]
        self.assertEqual(row["actual_tokens"]["input_tokens"], 2)
        self.assertEqual(row["actual_tokens"]["output_tokens"], 1)
        self.assertEqual(self.usage(conflict)["token_coverage"], "complete")

    def test_pending_charge_and_zero_verified_have_unknown_ratio(self):
        with_pending, = self.usage(self.attempt(), self.attempt(status="RESULT", charge=2))["by_model"]
        self.assertEqual((with_pending["pending"], with_pending["charge"], with_pending["cost_per_verified"]),
                         (1, 14, "UNKNOWN"))
        failed_only, = self.usage(self.attempt(status="FAILED"))["by_model"]
        self.assertEqual((failed_only["verified"], failed_only["charge"], failed_only["cost_per_verified"]),
                         (0, 12, "UNKNOWN"))
        self.assertEqual(self.usage()["by_model"], [])

    def test_identity_gaps_do_not_copy_requested_model_or_private_values(self):
        private = self.attempt(actual_model="bearer fixture-private", rate_version="/home/fixture-private",
                               requested_model="requested-only", revision="api_key=fixture-private")
        unknown = self.attempt(actual_model=None, actual_model_version=None, requested_model="Lab/Review:A")
        output = self.usage(private, unknown)
        self.assertEqual(len(output["by_model"]), 2)
        for row in output["by_model"]:
            self.assertEqual((row["actual_model"], row["cost_per_verified"]), ("UNKNOWN", "UNKNOWN"))
        self.assertNotIn("fixture-private", json.dumps(output))
        self.assertNotIn("requested-only", json.dumps(output))
        legacy_model, = self.usage(self.attempt(actual_model_version=None))["by_model"]
        self.assertEqual(legacy_model["actual_model_version"], "UNKNOWN")
        self.assertEqual(legacy_model["deployment_revision"], "deployment-1")

    def test_invalid_non_numeric_evidence_stays_unknown(self):
        malformed = self.attempt(charge=True, elapsed_s=float("nan"), retries=-1,
                                 usage=dict(prompt_tokens=False, completion_tokens=-1, total_tokens="5"))
        usage = self.usage(malformed)
        row, = usage["by_model"]
        self.assertEqual(row["coverage"], dict.fromkeys(row["coverage"], 0))
        self.assertEqual(row["observed"], {})
        self.assertEqual(usage["cohorts"][0]["unknown"], 1)
        json.dumps(usage, allow_nan=False)

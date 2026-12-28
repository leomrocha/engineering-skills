"""Exercise the acquisition ledger in isolated SQLite stores without a network."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from harness import acquisition_policy, acquisition_store
from harness.state import digest


def sample(question="What power?", answer="5 mW", source="publisher", **settings):
    request = dict(project="trial", discipline="electrical", kb="trial-kb", target="fixture",
                   requirement="equipment rating", question=question, revision=1,
                   conditions={}, sources=[source], expected_claim=answer, **settings)
    request["key"] = acquisition_policy.key(request)
    item = dict(requirement=request["requirement"], question=question, claim=answer,
                original=f"The source states {answer}.", source=source, edition="first",
                locator="§ 1", rights="private project use")
    request["reviewed"] = [digest(item)]
    return request, item


def ledger():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    return db


def allow(effect):
    return True


def refuse_call(effect):
    raise AssertionError(f"unexpected permission request for {effect}")


class Store(unittest.TestCase):
    def setUp(self):
        self.db = ledger()
        self.addCleanup(self.db.close)
        self.req, self.item = sample()

    def call(self, action, items=None, permit=allow):
        return acquisition_store.run(self.db, self.req, items if items is not None else [self.item], action, permit)

    def test_isolated_stages_ingestion_and_read_only_verification(self):
        for question, answer in (("Resistance?", "5 mohm"), ("電圧", "230 V"), ("API contract?", "UTF-8")):
            with self.subTest(question=question):
                self.req, self.item = sample(question, answer)
                stage = self.call("stage")
                self.assertEqual((stage["ids"], stage["writes"]["stage"]), (self.req["reviewed"], 1))
                self.assertEqual(self.call("verify", [], refuse_call)["result"], "UNKNOWN")
                integrated = self.call("integrate")
                self.assertEqual(integrated["result"], "PASS")
                self.assertEqual((integrated["writes"]["ingest"], integrated["writes"]["index"]), (1, 1))
                before = self.db.total_changes
                checked = self.call("verify", [], refuse_call)
                self.assertEqual((checked["result"], checked["retrieved"]), ("PASS", self.req["reviewed"]))
                self.assertEqual(self.db.total_changes, before)

    def test_approval_and_budget_matrix_for_each_write(self):
        for effect in ("stage", "ingest", "index", "authority", "procedure"):
            for cause in ("refused", "missing permission", "stale approval", "resource limit"):
                with self.subTest(effect=effect, cause=cause):
                    self.req, self.item = sample(f"{effect} {cause}?", promote=effect if effect in ("authority", "procedure") else None)
                    settings = dict(project=self.req["project"], mode="manual", effects=dict.fromkeys(
                        acquisition_policy.EFFECTS, "auto"), sources=self.req["sources"], limits={"seconds": 1})
                    if cause == "refused":
                        settings["refusals"] = {self.req["key"]: [effect]}
                    elif cause == "missing permission":
                        settings["effects"].pop(effect)
                    elif cause == "stale approval":
                        settings["effects"][effect] = "ask"
                        settings["approvals"] = {acquisition_policy.key(dict(self.req, revision=2)): [effect]}
                    calls = []
                    def permit(name):
                        calls.append(name)
                        budget = int(name == effect and cause == "resource limit")
                        return acquisition_policy.check(settings, self.req, name, "manual", {"seconds": budget})["allowed"]
                    staged = self.call("stage", permit=permit)
                    action = staged if effect == "stage" else self.call("integrate", permit=permit)
                    self.assertIn(effect, calls)
                    self.assertEqual(action["writes"][effect], 0)
                    self.assertTrue(any(g.get("denied") == effect for g in action["gaps"]))
                    self.assertEqual(self.call("verify", [], refuse_call)["result"],
                                     "PASS" if effect in ("authority", "procedure") else "UNKNOWN")
                    self.call("stage")
                    retry = self.call("integrate")
                    self.assertEqual(retry["result"], "PASS")
                    self.assertEqual(sum(self.call("integrate", permit=refuse_call)["writes"].values()), 0)

    def test_each_promotion_has_its_own_scope(self):
        for effect in ("authority", "procedure"):
            other = "procedure" if effect == "authority" else "authority"
            for name in ("syntax", "calculation", "method"):
                with self.subTest(effect=effect, name=name):
                    self.req, self.item = sample(name + effect, promote=effect)
                    self.call("stage")
                    integrated = self.call("integrate")
                    self.assertEqual((integrated["writes"][effect], integrated["writes"][other]), (1, 0))

    def test_malformed_and_irrelevant_candidates_do_not_hide_valid_passage(self):
        items = [dict(self.item, **change) for change in (
            dict(claim="5 MW"), dict(claim="5 m"), dict(original="25 mW"), dict(edition=""),
            dict(locator=None), dict(question="other"), dict(requirement="other"), dict(rights="denied"),
            dict(valid_from="bad date"), dict(opposing="text"), dict(derivation=42))]
        self.req["reviewed"].extend(map(digest, items))
        staged = self.call("stage", [*items, self.item])
        self.assertEqual(staged["writes"]["stage"], len(items)+1)
        self.assertEqual(len(staged["gaps"]), len(items))
        integrated = self.call("integrate", [])
        self.assertEqual((integrated["result"], integrated["information"]), ("PASS", "INCOMPLETE"))
        self.assertEqual(integrated["retrieved"], [digest(self.item)])

    def test_changed_review_source_and_omitted_stage(self):
        self.assertEqual(self.call("integrate", permit=refuse_call)["result"], "UNKNOWN")
        self.call("stage")
        changed = dict(self.item, locator="§ 8")
        self.call("stage", [changed])
        self.assertEqual(self.call("integrate", [changed], refuse_call)["result"], "UNKNOWN")
        self.assertEqual(self.call("stage", [dict(self.item, source="other")], refuse_call)["writes"]["stage"], 0)
        self.assertEqual(self.call("integrate")["result"], "PASS")

    def test_conflicting_editions_and_opposing_evidence(self):
        self.req["promote"] = "authority"
        opposing = dict(self.item, opposing=["other edition § 2"], edition="second", claim="7 MW", original="7 MW")
        self.req["reviewed"].append(digest(opposing))
        self.call("stage", [self.item, opposing])
        result = self.call("integrate", [])
        self.assertEqual((result["result"], result["writes"]["authority"]), ("CONFLICT", 0))
        self.assertEqual(len(result["retrieved"]), 2)

    def test_competing_edition_does_not_replace_an_old_one_without_proof(self):
        self.call("stage")
        self.call("integrate")
        second = dict(self.item, edition="second", supersedes=digest(self.item), original="7 MW", claim="7 MW")
        self.call("stage", [second])
        self.req["reviewed"].append(digest(second))
        result = self.call("integrate", [second])
        self.assertEqual(result["invalidated"], [])
        self.assertEqual(result["retrieved"], [digest(self.item)])
        second.update(original="Replaces first. 7 MW", supersession_evidence="Replaces first.")
        self.req["reviewed"].append(digest(second))
        self.call("stage", [second])
        result = self.call("integrate", [second])
        self.assertEqual((result["result"], result["invalidated"]), ("FAIL", [digest(self.item)]))
        self.assertEqual(result["retrieved"], [digest(second)])
        self.assertEqual(self.call("verify", [])["invalidated"], [digest(self.item)])

    def test_validity_uses_question_date_and_first_expired_day(self):
        for day, expected in (("2020-01-01", "PASS"), ("2021-01-01", "UNKNOWN"), ("2019-01-01", "UNKNOWN"),
                              ("bad", "UNKNOWN"), (None, "PASS")):
            with self.subTest(day=day):
                self.req, self.item = sample(date=day)
                self.item.update(valid_from="2020-01-01", valid_until="2021-01-01")
                self.req["reviewed"] = [digest(self.item)]
                self.call("stage")
                self.assertEqual(self.call("integrate")["result"], expected)

    def test_changed_inputs_cannot_reuse_old_answers(self):
        self.call("stage")
        self.call("integrate")
        for field in ("project", "question", "requirement", "target", "kb", "discipline", "revision", "key", "expected_claim"):
            with self.subTest(field=field):
                changed = dict(self.req, **{field: "different"})
                self.assertEqual(acquisition_store.run(self.db, changed, [], "verify", refuse_call)["result"], "UNKNOWN")
        self.assertEqual(self.call("verify", [])["result"], "PASS")

    def test_exact_replay_after_database_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trial.sqlite3"
            first = sqlite3.connect(path)
            acquisition_store.run(first, self.req, [self.item, self.item], "stage", allow)
            def interrupted(effect):
                if effect == "index":
                    raise InterruptedError
                return True
            with self.assertRaises(InterruptedError):
                acquisition_store.run(first, self.req, [self.item], "integrate", interrupted)
            first.close()
            second = sqlite3.connect(path)
            self.addCleanup(second.close)
            calls = []
            result = acquisition_store.run(second, self.req, [], "integrate", lambda op: calls.append(op) or True)
            self.assertEqual((calls, result["result"]), (["index"], "PASS"))
            self.assertEqual(second.execute("SELECT COUNT(*) FROM acquisition_steps").fetchone()[0], 3)

    def test_damaged_record_does_not_overwrite_evidence(self):
        self.call("stage")
        self.call("integrate")
        self.db.execute("UPDATE acquisition_steps SET body='invalid' WHERE effect='index'")
        self.assertEqual(self.call("verify", [])["result"], "UNKNOWN")
        retry = self.call("integrate", permit=refuse_call)
        self.assertEqual(sum(retry["writes"].values()), 0)
        self.assertTrue(retry["gaps"])

    def test_no_write_when_verifying_an_empty_database(self):
        self.assertEqual(self.call("verify", [], refuse_call)["result"], "UNKNOWN")
        self.assertEqual(self.db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0], 0)

    def test_mismatched_expectation_retains_values(self):
        self.req["expected_claim"] = "5 MW"
        self.call("stage")
        self.assertEqual(self.call("integrate")["result"], "FAIL")

    def test_no_question_or_reference_cannot_succeed(self):
        self.req.pop("expected_claim")
        self.call("stage")
        self.assertEqual(self.call("integrate")["result"], "UNKNOWN")
        self.req.pop("question")
        with self.assertRaises(ValueError):
            self.call("stage", permit=refuse_call)

    def test_existing_answer_cannot_verify_a_replacement_without_exact_review(self):
        self.call("stage")
        self.call("integrate")
        replacement = dict(self.item, edition="second")
        self.call("stage", [replacement])
        self.assertEqual(self.call("integrate", [replacement], refuse_call)["result"], "UNKNOWN")
        self.assertEqual(self.call("verify", [], refuse_call)["result"], "PASS")

    def test_source_and_derivation_stay_distinct(self):
        self.item.update(derivation="Comparison with the previous edition")
        self.req["reviewed"] = [digest(self.item)]
        self.call("stage")
        self.call("integrate")
        evidence = self.call("verify", [], refuse_call)["evidence"][digest(self.item)]
        self.assertEqual(evidence["derivation"], self.item["derivation"])
        self.assertEqual(evidence["claim"], self.item["claim"])
        self.assertNotIn("original", evidence)

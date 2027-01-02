"""Exercise the DreamOn list route against a temporary project."""
from contextlib import closing
import json
from types import SimpleNamespace
from unittest import mock

try:
    from .test_dreamon_loop import LoopTest
except ImportError:
    from test_dreamon_loop import LoopTest

from harness import cli, commands, dreamon_effect, dreamon_listing, dreamon_run, operations
from harness.state import Store


class ListingTest(LoopTest):
    def test_session_reported_checks_keep_revision_scope_and_no_authority(self):
        self.supply("pass", "fail", "stale", "independent", "conflict")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, False)) as db:
            rows = {json.loads(raw)["item"]: (area, ident, revision) for area, ident, revision, raw in
                    db.execute("SELECT area,id,revision,body FROM work")}
        observations = []
        for name, result in (("pass", "PASS"), ("fail", "FAIL"), ("stale", "PASS")):
            area, ident, revision = rows[name]
            observations.append(dict(kind="dreamon_current_check", area=area, finding=ident,
                finding_revision="old" if name == "stale" else revision, test="case.test_bug", result=result,
                source="fixture.log", checkout_revision="a" * 40 if name == "pass" else None,
                scope="working tree", observed_date=None))
        area, ident, revision = rows["conflict"]
        observations.extend(dict(kind="dreamon_current_check", area=area, finding=ident,
                                 finding_revision=revision, test="case.test_bug", result=result,
                                 source="fixture.log", checkout_revision=None, scope="working tree", observed_date=None)
                            for result in ("PASS", "FAIL"))
        operations.record_work(self.store, dict(id="fixture-checks", object="fixture checks",
            protocol="dreamon-current-checks-v1", observations=observations))
        other = Store(self.store.project, session="other-session")
        operations.record_work(other, dict(id="other-checks", object="other checks",
            protocol="dreamon-current-checks-v1", observations=[dict(observations[0], result="FAIL")]))
        with mock.patch("harness.dreamon.git", return_value=SimpleNamespace(returncode=0, stdout="b" * 40)):
            result = {row["finding"]: row for row in self.call("list", "tasks")["tasks"]}
        passed, failed, stale, independent = (result[rows[name][1]] for name in ("pass", "fail", "stale", "independent"))
        self.assertEqual(passed["proof_applicability"], "reported_pass")
        self.assertEqual(failed["proof_applicability"], "reported_fail")
        self.assertEqual(stale["proof_applicability"], "not_revalidated")
        self.assertFalse(stale["current_checks"][0]["revision_match"])
        self.assertEqual(independent["current_checks"], [])
        self.assertEqual(result[rows["conflict"][1]]["proof_applicability"], "reported_conflict")
        self.assertEqual(passed["current_checks"][0]["source_status"], "REPORTED")
        self.assertFalse(passed["current_checks"][0]["checkout_match"])
        self.assertEqual(passed["current_checks"][0]["authority"], "NONE")
        self.assertEqual(len(passed["current_checks"]), 1)

    def test_routes_share_membership_and_leave_database_unchanged(self):
        self.supply("one", "two", cause="The report loses its unit", component="reader.py")
        self.supply("three", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, False)) as db:
            before = list(db.iterdump())
        groups = self.call("list", "groups")
        tasks = self.call("list", "tasks")
        self.assertEqual(len(cli.control(self.store, '/eng_sk_dreamon list tasks')["tasks"]), 3)
        self.assertEqual(len(groups["groups"]), 1)
        self.assertEqual(len(tasks["tasks"]), 3)
        group = groups["groups"][0]
        for selector in (group["id"], group["object_hash"], group["object_hash"][:8], group["name"]):
            selected = self.call("list", "tasks", "--group", selector)
            self.assertEqual(selected["selector"]["outcome"], "matched")
            self.assertEqual({row["finding"] for row in selected["tasks"]},
                             {row["finding"] for row in group["members"]})
        self.assertEqual(commands.parse('/eng_sk_dreamon list tasks --group "project"').dreamon_args,
                         ("list", "tasks", "--group", "project"))
        with closing(dreamon_run.database(self.store, False)) as db:
            self.assertEqual(before, list(db.iterdump()))

    def test_ambiguity_and_partial_catalogue_preserve_exact_ids(self):
        rows = [dict(id="task_1", name="A Name", object_hash="a" * 64),
                dict(id="task_2", name="a  name", object_hash="a" * 63 + "b")]
        result = dreamon_listing.resolve(rows, "Ａ NAME")
        self.assertEqual(result["outcome"], "ambiguous")
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(dreamon_listing.resolve(rows, "hash:a")["outcome"], "ambiguous")
        gaps = [dict(fields=["name", "hash"], reason="missing")]
        self.assertEqual(dreamon_listing.resolve(rows, "A Name", gaps=gaps)["outcome"], "ambiguous")
        self.assertEqual(dreamon_listing.resolve(rows, "id:task_1", gaps=gaps)["outcome"], "matched")
        self.assertEqual(dreamon_listing.resolve(rows, "task_1", gaps=gaps)["outcome"], "incomplete")
        self.assertEqual(dreamon_listing.resolve(rows, "hash:aaaa", gaps=gaps)["outcome"], "ambiguous")
        self.assertEqual(dreamon_listing.resolve(rows, "name:other", gaps=gaps)["outcome"], "incomplete")

    def test_unreadable_task_does_not_remove_other_task(self):
        self.supply("one", "two", cause="The report loses its unit", component="reader.py")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            ident = db.execute("SELECT id FROM work ORDER BY id LIMIT 1").fetchone()[0]
            db.execute("UPDATE work SET body=? WHERE id=?", ("{", ident))
        result = self.call("list", "tasks")
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(len(result["tasks"]), 2)
        self.assertEqual(sum(row["state"] == "unknown" for row in result["tasks"]), 1)
        self.assertEqual(sum(row["state"] != "unknown" for row in result["tasks"]), 1)

    def test_group_name_collision_returns_all_candidates_without_tasks(self):
        self.supply("one", "two", cause="The report loses its unit", component="reader.py")
        self.supply("three", "four", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            db.execute("UPDATE group_identity_evidence SET name=?", ("Shared name",))
        reply = self.call("list", "tasks", "--group", "shared NAME")
        self.assertEqual(reply["selector"]["outcome"], "ambiguous")
        self.assertEqual(len(reply["selector"]["candidates"]), 2)
        self.assertEqual(reply["tasks"], [])

    def test_old_schema_does_not_disappear_or_migrate_on_read(self):
        self.supply("one")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            db.execute("DROP TABLE task_identities")
        result = self.call("list", "tasks")
        self.assertEqual(result["catalogue"], "missing_metadata")
        self.assertEqual(len(result["tasks"]), 1)
        self.assertIsNone(result["tasks"][0]["id"])
        with closing(dreamon_run.database(self.store, False)) as db:
            self.assertFalse(dreamon_listing._table(db, "task_identities"))

    def test_revision_and_historical_attempts_remain_distinct(self):
        self.supply("one")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            area, ident, revision, raw = db.execute("SELECT area,id,revision,body FROM work").fetchone()
            body = json.loads(raw)
            body["closure"] = dict(commit="earlier", test="case.test_bug", before="failure", after="passed")
            db.execute("UPDATE work SET position=4,body=? WHERE area=? AND id=?", (json.dumps(body), area, ident))
            for sequence, rev in enumerate(("earlier-revision", revision), 1):
                attempt = dict(sequence=sequence, area=area, finding_id=ident, revision=rev, outcome="correction_refused")
                db.execute("INSERT INTO pass_findings VALUES(?,?,?)", ("batch", sequence, json.dumps(attempt)))
        task, = self.call("list", "tasks")["tasks"]
        self.assertEqual(task["revision"], revision)
        self.assertEqual(task["proof_revision"], revision)
        self.assertEqual(task["result"], "earlier_correction")
        self.assertEqual(task["proof_applicability"], "not_revalidated")
        self.assertEqual([attempt["revision"] for attempt in task["attempts"]], ["earlier-revision", revision])

    def test_reported_effect_and_closed_duplicate_do_not_create_proof(self):
        self.supply("one")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            area, ident, revision, raw = db.execute("SELECT area,id,revision,body FROM work").fetchone()
            body = json.loads(raw)
            body.update(receipt=dict(status="applied", commit="recorded"), occurrence_of="representative")
            db.execute("UPDATE work SET position=4,body=? WHERE area=? AND id=?", (json.dumps(body), area, ident))
            db.execute("INSERT INTO run_work VALUES(?,?,?,?,?,?,?,?,?)",
                       ("runner", None, 1, area, ident, revision, 4, json.dumps(body), 0))
            stage = dict(id="stage", stage="implement", status="COMPLETE", records=[body])
            run = dict(id="runner", area=area, item=ident, revision=revision, stages=[stage])
            db.execute("INSERT INTO runs VALUES(?,?)", ("runner", json.dumps(run)))
        task, = self.call("list", "tasks")["tasks"]
        self.assertEqual(task["occurrence_of"], "representative")
        self.assertEqual(task["reported_effects"][0]["commit"], "recorded")
        self.assertEqual(task["reported_effects"][0]["evidence"], "reported")
        self.assertEqual(task["result"], "receipt_unverified")
        self.assertIsNone(task["proof_revision"])
        self.assertIn("matching private applied receipt", task["missing"])

    def test_listing_has_no_fixed_row_limit(self):
        self.supply(*(f"finding-{number}" for number in range(125)))
        self.call("consolidate")
        self.assertEqual(len(self.call("list", "tasks")["tasks"]), 125)

    def test_private_receipt_matches_current_revision_and_saved_ownership(self):
        self.supply("one", "other")
        self.call("consolidate")
        with closing(dreamon_run.database(self.store, True)) as db, db:
            area, ident, revision, raw = db.execute("SELECT area,id,revision,body FROM work ORDER BY id LIMIT 1").fetchone()
            row = json.loads(raw)
            row["receipt"] = dict(status="applied", commit="recorded-commit")
            db.execute("UPDATE work SET position=4,body=? WHERE area=? AND id=?", (json.dumps(row), area, ident))
            db.execute("INSERT INTO run_work VALUES(?,?,?,?,?,?,?,?,?)",
                       ("runner", None, 1, area, ident, revision, 4, json.dumps(row), 0))
        test = "test_issue.Case.test_bug"
        grant = dict(version=2, area=area, item=row["item"], revision=revision, head="checkpoint", policy="policy",
                     automatic=False, proposal="proposal", proposal_sha256="p", patch_sha256="h",
                     checks=dict(failure=test), runner="runner", finding_id=ident, files=[])
        receipt = dict(status="applied", result=dict(status="applied", commit="recorded-commit"), grant=grant,
                       project=self.store.key, head="checkpoint", runner="runner", reservation=None,
                       identity=dreamon_effect._receipt_identity(row), scope=row.get("scope"),
                       journal_links=row.get("journal_links"), finding_revision=row.get("finding_revision"),
                       cause_key=row.get("cause_key"), isolation="bwrap",
                       verification=dict(before={test: "failure"}, after={test: "passed"}))
        saved = dict(id="runner", area=area, item=ident, revision=revision,
                     stages=[dict(id="stage", stage="implement", records=[dict(row, receipt=receipt)])])
        with closing(dreamon_run.database(self.store, True)) as db, db:
            db.execute("INSERT INTO runs VALUES(?,?)", ("runner", json.dumps(saved)))
        task = next(item for item in self.call("list", "tasks")["tasks"] if item["finding"] == ident)
        self.assertEqual(task["proof"]["status"], "matched")
        self.assertEqual(task["proof"]["locator"], "runs:runner")
        saved["stages"][0]["records"][0]["receipt"]["verification"]["after"][test] = "failure"
        with closing(dreamon_run.database(self.store, True)) as db, db:
            db.execute("UPDATE runs SET body=? WHERE id=?", (json.dumps(saved), "runner"))
        task = next(item for item in self.call("list", "tasks")["tasks"] if item["finding"] == ident)
        self.assertEqual(task["proof"]["status"], "mismatch")
        receipt["verification"]["after"][test] = "passed"
        folder = self.store.base / "dreamon-effects"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / dreamon_effect._receipt_name(area, row)
        path.write_text(json.dumps(receipt))
        path.chmod(0o600)
        tasks = self.call("list", "tasks")["tasks"]
        task = next(item for item in tasks if item["finding"] == ident)
        self.assertEqual(task["result"], "applied_repair")
        self.assertEqual(task["proof"]["status"], "matched")
        self.assertEqual(task["proof_revision"], revision)
        self.assertEqual(task["proof_applicability"], "not_revalidated")
        receipt["grant"]["revision"] = "different-revision"
        path.write_text(json.dumps(receipt))
        tasks = self.call("list", "tasks")["tasks"]
        task = next(item for item in tasks if item["finding"] == ident)
        self.assertEqual(task["result"], "receipt_unverified")
        self.assertEqual(task["proof"]["status"], "mismatch")
        self.assertIsNone(task["proof_revision"])
        self.assertTrue(any(item["finding"] != ident and item["state"] == "pending" for item in tasks))
        receipt["grant"]["revision"] = revision
        path.write_text(json.dumps(receipt))
        task = next(item for item in self.call("list", "tasks")["tasks"] if item["finding"] == ident)
        self.assertEqual(task["proof"]["status"], "matched")

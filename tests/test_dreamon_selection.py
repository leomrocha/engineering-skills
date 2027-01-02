"""Verify exact DreamOn scope through the command and its saved pass."""
from contextlib import closing
import json
import shlex
from unittest import mock

try:
    from .test_dreamon_loop import LoopTest
except ImportError:
    from test_dreamon_loop import LoopTest

from harness import cli, dreamon_effect, dreamon_run
from harness.state import Store


class DreamOnSelectionTest(LoopTest):
    def run_selected(self, *args):
        return cli.control(self.store, shlex.join(("/eng_sk_dreamon", "run", "--fixes", "0", *args)))

    def fixture(self):
        self.supply("first", "duplicate", cause="The report loses its unit", component="reader.py")
        self.supply("other", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        return self.call("list", "groups")["groups"][0], self.call("list", "tasks")["tasks"]

    def attempts(self, batch):
        with closing(dreamon_run.database(self.store, False)) as db:
            return [json.loads(body) for body, in db.execute(
                "SELECT body FROM pass_findings WHERE batch=? ORDER BY sequence", (batch,))]

    def test_select_group_or_task_with_each_exact_form(self):
        group, tasks = self.fixture()
        other = next(task for task in tasks if task["name"] == "The report loses its date")
        for flag, row in (("--group", group), ("--task", other)):
            for token in (row["name"], row["id"], row["object_hash"], row["object_hash"][:12]):
                with self.subTest(flag=flag, token=token):
                    result = self.run_selected(flag, token)
                    self.assertEqual(result["selection"]["selectors"][0]["outcome"], "matched")
                    expected = group["representative"] if flag == "--group" else other["finding"]
                    self.assertEqual({pin["representative"] for pin in result["selection"]["members"]}, {expected})
                    self.assertTrue(all(attempt["finding_id"] == expected
                                        for attempt in self.attempts(result["batch_id"])))

    def test_unknown_selection_runs_no_stage_and_leaves_prior_trials_and_archive(self):
        self.fixture()
        with mock.patch.object(dreamon_effect, "take_back_open") as recovery, \
                mock.patch.object(dreamon_run, "archive_after_run") as archive, \
                mock.patch.object(dreamon_run, "read_inputs") as read:
            result = self.run_selected("--task", "absent")
        self.assertEqual((result["iterations"], result["helpers_started"], result["remaining"]), ([], 0, 0))
        recovery.assert_not_called()
        archive.assert_not_called()
        read.assert_not_called()

    def test_ambiguous_and_unknown_tokens_leave_an_independent_task_eligible(self):
        group, tasks = self.fixture()
        selected = next(task for task in tasks if task["finding"] not in {m["finding"] for m in group["members"]})
        result = self.run_selected("--task", group["name"], "--task", "absent", "--task", selected["id"])
        outcomes = result["selection"]["selectors"]
        self.assertEqual([item["outcome"] for item in outcomes], ["ambiguous", "not_found", "matched"])
        self.assertEqual(len(outcomes[0]["candidates"]), 2)
        self.assertEqual([attempt["finding_id"] for attempt in self.attempts(result["batch_id"])], [selected["finding"]])

    def test_resume_uses_the_original_group_revision_and_member_keys(self):
        group, _ = self.fixture()
        first = self.run_selected("--group", group["id"])
        self.supply("new", cause="The report loses its unit", component="reader.py")
        self.call("consolidate")
        grown = self.call("list", "groups")["groups"][0]
        self.assertNotEqual(grown["revision"], group["revision"])
        self.assertEqual(len(grown["members"]), 3)
        resumed = self.run_selected("--resume", first["batch_id"])
        self.assertEqual(resumed["selection"], first["selection"])
        self.assertEqual(len(resumed["selected_tasks"]), 2)
        store = Store(self.root, session="other-session")
        with self.assertRaisesRegex(ValueError, "unavailable to this project and receiver"):
            dreamon_run.command(store, ("run", "--resume", first["batch_id"]))

    def test_resume_leaves_a_changed_revision_pending_and_checks_the_other_pin(self):
        group, tasks = self.fixture()
        changed = next(task for task in tasks if task["finding"] == group["representative"])
        unchanged = next(task for task in tasks if task["name"] == "The report loses its date")
        first = self.run_selected("--task", "id:" + changed["id"], "--task", "id:" + unchanged["id"])
        lines = [json.loads(line) for line in self.path.read_text().splitlines()]
        by_item = {row["item"]: index for index, row in enumerate(lines)}
        with closing(dreamon_run.database(self.store, False)) as db:
            item, = db.execute("SELECT json_extract(body,'$.item') FROM work WHERE id=?", (changed["finding"],)).fetchone()
        lines[by_item[item]]["text"] = "Source revision has changed"
        self.path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        resumed = self.run_selected("--resume", first["batch_id"])
        checks = {row["finding"]: row for row in resumed["selected_tasks"]}
        self.assertEqual(checks[changed["finding"]]["outcome"], "changed_revision")
        self.assertIn(checks[unchanged["finding"]]["outcome"], ("pending", "closed"))
        self.assertTrue(all(row["finding_id"] != changed["finding"] for row in self.attempts(resumed["batch_id"])))

    def test_scoped_status_keeps_only_the_selected_pass_helper_packets(self):
        self.supply("first", cause="The report loses its unit", component="reader.py")
        self.supply("other", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        first = self.call("run", "--task", "The report loses its unit")
        second = self.call("run", "--task", "The report loses its date")
        def ids(result):
            return {p["assignment"] for row in result["iterations"] for p in row.get("pending_assignments", ())}
        self.assertEqual((len(ids(first)), len(ids(second))), (1, 1))
        scoped = self.call("status", "--pass", first["batch_id"])
        self.assertEqual(set(scoped["helper_assignments"]), ids(first))
        self.assertFalse(set(scoped["helper_assignments"]) & ids(second))

    def test_unrelated_trial_keeps_its_patch_and_selected_work_continues(self):
        group, tasks = self.fixture()
        selected = next(task for task in tasks if task["finding"] not in {m["finding"] for m in group["members"]})
        folder = self.path.parent / "iteration-1" / "proposals"
        folder.mkdir(parents=True)
        record = folder / "P-1.open"
        record.write_text(json.dumps(dict(files=["reader.py"], patch_sha256="a" * 64, head="b" * 40)))
        (folder / "P-1.json").write_text(json.dumps(dict(dreamon_runner="unknown-owner")))
        _, improve, _ = dreamon_effect._modules()
        with mock.patch.object(improve, "take_back_record") as recover:
            result = self.run_selected("--task", selected["id"])
        recover.assert_not_called()
        self.assertTrue(record.is_file())
        self.assertEqual(list(result["open_patch"]["deferred"].values()), [["reader.py"]])
        self.assertEqual([row["finding_id"] for row in self.attempts(result["batch_id"])], [selected["finding"]])

    def test_selected_failure_keeps_an_independent_selected_finding_available(self):
        from kb import dreamon_analysis

        self.supply("first", cause="The report loses its unit", component="reader.py")
        self.supply("other", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        tasks = {task["name"]: task["finding"] for task in self.call("list", "tasks")["tasks"]}
        original = dreamon_analysis.analyse

        def analyse(rows):
            if rows[0]["id"] == tasks["The report loses its unit"]:
                raise ValueError("fixture failure in selected analysis")
            return original(rows)

        with mock.patch.object(dreamon_analysis, "analyse", side_effect=analyse):
            result = self.run_selected("--task", "The report loses its unit", "--task", "The report loses its date")
        attempts = {attempt["finding_id"]: attempt for attempt in self.attempts(result["batch_id"])}
        self.assertIn("analyse", attempts[tasks["The report loses its date"]]["stages"])
        self.assertNotEqual(attempts[tasks["The report loses its date"]]["outcome"], "failed")
        self.assertNotIn(tasks["The report loses its unit"], {fix["finding"] for fix in result["fixes"]})

    def test_resume_reuses_matching_saved_repair_without_repeating_the_effect(self):
        self.supply("first", cause="The report loses its unit", component="reader.py")
        self.call("consolidate")
        first = self.call("run", "--task", "The report loses its unit")
        run, = first["iterations"]
        with closing(dreamon_run.database(self.store, True)) as db, db:
            row = json.loads(db.execute("SELECT body FROM work").fetchone()[0])
            row["receipt"] = dict(status="applied", commit="saved-commit")
            db.execute("UPDATE work SET position=4,body=?", (json.dumps(row),))
            db.execute("UPDATE run_work SET active=0,position=4 WHERE runner=?", (run["id"],))
        test = "test_reader.ReaderTest.test_unit"
        grant = dict(version=2, area=row["area"], item=row["item"], revision=row["revision"], head="checkpoint",
                     policy="policy", automatic=False, proposal="proposal", proposal_sha256="p", patch_sha256="h",
                     checks=dict(failure=test), runner=run["id"], finding_id=row["id"], files=["reader.py"])
        receipt = dict(status="applied", result=dict(status="applied", commit="saved-commit"), grant=grant,
                       project=self.store.key, head="checkpoint", runner=run["id"], reservation=None,
                       identity=dreamon_effect._receipt_identity(row), scope=row.get("scope"),
                       journal_links=row.get("journal_links"), finding_revision=row.get("finding_revision"),
                       cause_key=row.get("cause_key"), isolation="bwrap",
                       verification=dict(before={test: "failure"}, after={test: "passed"}))
        folder = self.store.base / "dreamon-effects"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / dreamon_effect._receipt_name(row["area"], row)
        path.write_text(json.dumps(receipt))
        path.chmod(0o600)
        with mock.patch.object(dreamon_effect, "implement") as effect:
            resumed = self.run_selected("--resume", first["batch_id"])
        effect.assert_not_called()
        member, = resumed["selected_tasks"]
        self.assertEqual(member["saved_result"]["result"], "applied_repair")
        self.assertEqual(member["saved_result"]["proof"]["commit"], "saved-commit")

    def test_verified_scope_recovers_only_its_open_trial(self):
        self.supply("first", cause="The report loses its unit", component="reader.py")
        self.call("consolidate")
        first = self.call("run", "--task", "The report loses its unit")
        run, = first["iterations"]
        folder = self.path.parent / "iteration-1" / "proposals"
        folder.mkdir(parents=True)
        record = folder / "P-1.open"
        proposal = record.with_suffix(".json")
        proposal.write_text(json.dumps(dict(dreamon_runner=run["id"])))
        other = folder / "P-2.open"
        other.with_suffix(".json").write_text(json.dumps(dict(dreamon_runner="unknown-owner")))
        checkpoint = "c" * 40
        patch_hash = "b" * 64
        for path, file in ((record, "reader.py"), (other, "date.py")):
            path.write_text(json.dumps(dict(files=[file], patch_sha256=patch_hash, head=checkpoint)))
        with closing(dreamon_run.database(self.store, True)) as db, db:
            prior = next(dreamon_run._runs(db, ident=run["id"]))
            pin = dreamon_run.pinned_work(db, prior)
            locator = proposal.relative_to(self.root).as_posix()
            prior.update(stop="interrupted", correction=dict(proposal=locator))
            dreamon_run.checkpoint(db, prior)
        grant = dict(version=2, area=pin["area"], item=pin["item"], revision=pin["revision"], head=checkpoint,
                     policy="policy", automatic=False, proposal=locator, proposal_sha256="p", patch_sha256=patch_hash,
                     checks={}, runner=run["id"], finding_id=pin["id"], files=["reader.py"])
        path = dreamon_effect._scoped_authority(self.store, run["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(grant))
        path.chmod(0o600)
        _, improve, _ = dreamon_effect._modules()
        with mock.patch.object(dreamon_effect, "_proposal", return_value=(None, None, None, None, ["reader.py"])), \
                mock.patch.object(improve, "take_back_record", return_value=(["reader.py"], {})) as recover:
            resumed = self.run_selected("--resume", first["batch_id"])
        recover.assert_called_once_with(self.root, record)
        self.assertEqual(resumed["open_patch"]["files"], ["reader.py"])
        self.assertEqual(list(resumed["open_patch"]["deferred"].values()), [["date.py"]])

"""Verify DreamOn identities through consolidation and through the shared SQLite writer."""
from contextlib import closing
import json
import sqlite3
from unittest import mock

try:
    from .test_dreamon_loop import LoopTest
except ImportError:
    from test_dreamon_loop import LoopTest

from harness import dreamon_identity as identity, dreamon_run as runner
from harness.state import digest, encode


class DreamOnIdentityTest(LoopTest):
    def tasks(self):
        with closing(runner.database(self.store, False)) as db:
            return {item: (number, object_hash, name, revision) for item, number, object_hash, name, revision
                    in db.execute("""SELECT json_extract(w.body,'$.item'),t.number,t.object_hash,t.name,w.revision
                                     FROM task_identities t JOIN work w ON (t.area,t.finding)=(w.area,w.id)""")}

    def groups(self):
        with closing(runner.database(self.store, False)) as db:
            return db.execute(
                """SELECT g.number,g.object_hash,g.representative,g.current,e.membership_revision,f.body
                   FROM group_identities g JOIN finding_groups f USING(area,representative,revision)
                   JOIN group_identity_evidence e USING(area,representative,revision)
                   ORDER BY g.number""").fetchall()

    def test_consolidation_keeps_identity_after_membership_and_representative_change(self):
        self.supply("first", "second", cause="The report loses its unit", component="reader.py")
        self.supply("other", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        first, = self.groups()
        tasks = self.tasks()
        self.assertRegex(first[1], r"^[a-f0-9]{64}$")
        self.assertEqual(len({task[1] for task in tasks.values()}), 3)

        self.supply("third", cause="The report loses its unit", component="reader.py")
        self.call("consolidate")
        grown, = self.groups()
        self.assertEqual(grown[:3], first[:3])
        self.assertNotEqual(grown[4], first[4])
        self.assertEqual(len(json.loads(grown[5])["members"]), 3)
        with closing(runner.database(self.store, True)) as db, db:
            db.execute("UPDATE work SET position=3 WHERE json_extract(body,'$.item')='second'")
        self.call("consolidate")
        promoted, = self.groups()
        self.assertEqual(promoted[:2], first[:2])
        self.assertNotEqual(promoted[2], first[2])
        self.assertNotEqual(promoted[4], grown[4])
        with closing(runner.database(self.store, False)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM finding_groups").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM group_identity_evidence WHERE number=?",
                                        (first[0],)).fetchone()[0], 3)

        lines = [json.loads(line) for line in self.path.read_text().splitlines()]
        lines[2]["cause"] = "The report loses its time zone. The stored values still have their date."
        self.path.write_text("".join(json.dumps(line) + "\n" for line in lines))
        self.call("consolidate")
        revised = self.tasks()["other"]
        self.assertEqual(revised[:2], tasks["other"][:2])
        self.assertEqual(revised[2], "The report loses its time zone.")
        self.assertNotEqual(revised[3], tasks["other"][3])

    def test_partial_source_preserves_group_history_and_records_independent_group(self):
        self.supply("first", "second", "third", cause="The report loses its unit", component="reader.py")
        self.supply("fourth", "fifth", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        first, second = self.groups()
        lines = self.path.read_text().splitlines(keepends=True)
        self.path.write_text("".join(lines[:2]) + "invalid json\n")
        with self.path.open("a") as source:
            source.writelines(lines[3:])
        self.supply("sixth", cause="The report loses its date", component="date.py")
        self.supply("seventh", "eighth", cause="The report omits its signature", component="signature.py")
        independent = self.path.read_text().splitlines(keepends=True)[3:]
        self.assertTrue(self.call("consolidate")["missing"])
        original, grown, third = self.groups()
        self.assertEqual(original, (*first[:3], None, *first[4:]))
        self.assertEqual(grown[:3], second[:3])
        self.assertNotEqual(grown[4], second[4])
        self.assertNotIn(third[0], (first[0], second[0]))
        with closing(runner.database(self.store, False)) as db:
            gap, = db.execute("SELECT representative FROM group_identity_evidence WHERE number IS NULL").fetchone()
            self.assertEqual(gap, first[2])
        self.path.write_text("".join(lines[:3] + independent))
        self.call("consolidate")
        self.assertEqual(self.groups(), [first, grown, third])

    def test_missing_representative_retains_history_and_recovers_the_group(self):
        self.supply("first", "second", cause="The report loses its unit", component="reader.py")
        self.supply("third", "fourth", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        group, independent = self.groups()
        lines = self.path.read_text().splitlines(keepends=True)
        original_tasks = self.tasks()
        first = self.rows()["first"]["id"]

        self.path.write_text("".join(lines[1:]))
        self.supply("fifth", cause="The report loses its date", component="date.py")
        self.call("consolidate")
        unknown, grown = self.groups()
        self.assertEqual(unknown, (*group[:3], None, *group[4:]))
        self.assertEqual(grown[:3], independent[:3])
        self.assertEqual(len(json.loads(grown[5])["members"]), 3)
        task = next(row for row in self.call("list", "tasks")["tasks"] if row["finding"] == first)
        self.assertEqual((task["state"], task["result"], task["proof"]), ("unknown", "unknown", None))
        self.assertIn("current source report", task["missing"])
        current = self.rows()["second"]
        self.assertNotIn("occurrence_of", current)
        repaired = self.call("run", "--group", f"id:group_{group[0]}")
        self.assertEqual(repaired["selection"]["selectors"][0]["outcome"], "incomplete")
        self.assertFalse(repaired["iterations"])

        self.path.write_text(lines[0] + self.path.read_text())
        self.call("consolidate")
        recovered, _ = self.groups()
        self.assertEqual(recovered[:2], group[:2])
        self.assertEqual((recovered[3], len(json.loads(recovered[5])["members"])), (1, 2))
        self.assertEqual(self.tasks()["first"], original_tasks["first"])

        original = json.loads(lines[0])
        self.path.write_text(self.path.read_text().replace(lines[0], json.dumps(dict(original, status="obsolete")) + "\n"))
        self.call("consolidate")
        retired, _ = self.groups()
        self.assertEqual(retired[3], 0)
        task = next(row for row in self.call("list", "tasks")["tasks"] if row["finding"] == first)
        self.assertEqual((task["state"], task["result"], task["proof"]["status"]), ("closed", "source_retirement", "obsolete"))

    def test_existing_partitions_supply_group_ids_before_and_after_a_merge(self):
        self.supply("first", "second", cause="The sensor rejects an accumulated load", component="reader.py")
        self.supply("third", "fourth", cause="The switch retains the previous position", component="reader.py")
        self.call("consolidate")
        first, second = self.groups()
        original = self.path.read_text()
        changed = original.replace("The switch retains the previous position", "The sensor rejects an accumulated load")
        self.path.write_text(changed)
        self.call("consolidate")
        prior_one, prior_two, merged = self.groups()
        self.assertEqual((prior_one[:3], prior_two[:3]), (first[:3], second[:3]))
        self.assertEqual((prior_one[3], prior_two[3], merged[3]), (0, 0, 1))
        self.assertEqual(len(json.loads(merged[5])["members"]), 4)

        self.path.write_text(original)
        self.call("consolidate")
        restored_one, restored_two, historical_merge = self.groups()
        # A scheduler can choose a different representative, so compare the exact
        # record and the ID that belongs to it only when the old record reappears.
        self.assertEqual((restored_one[:3], restored_two[:3]), (first[:3], second[:3]))
        self.assertEqual((restored_one[3], restored_two[3], historical_merge[3]), (1, 1, 0))

    def legacy_database(self):
        path = self.store.project / runner.DATABASE
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE work(area TEXT, id TEXT, revision TEXT, position INTEGER, body TEXT, trigger_seen INTEGER,
                                  PRIMARY KEY(area,id));
                CREATE TABLE finding_groups(area TEXT, representative TEXT, revision TEXT, body TEXT,
                                            PRIMARY KEY(area,representative,revision));
                CREATE TABLE runs(id TEXT PRIMARY KEY, body TEXT);
                CREATE TABLE run_work(runner TEXT PRIMARY KEY, reservation TEXT, generation INTEGER, area TEXT, id TEXT,
                                      revision TEXT, position INTEGER, body TEXT, active INTEGER);
            """)
            for ident, position in (("primary", 3), ("closed", 4), ("damaged", 1)):
                row = dict(area="project", id=ident, item=ident, revision="v1", cause="The record loses its time",
                           proposal=dict(disposition="unfamiliar outcome"))
                db.execute("INSERT INTO work VALUES(?,?,?,?,?,?)",
                           ("project", ident, "v1", position, encode(row) if ident != "damaged" else "invalid", 1))
            group = dict(representative="primary", members=[dict(finding=ident, revision="v1")
                         for ident in ("primary", "closed")], reason="common reported cause and component")
            db.execute("INSERT INTO finding_groups VALUES(?,?,?,?)", ("project", "primary", digest(group), encode(group)))
            db.execute("INSERT INTO finding_groups VALUES(?,?,?,?)", ("project", "damaged", "v2", "invalid"))
            db.execute("INSERT INTO runs VALUES(?,?)", ("saved", '{"id":"saved","stop":"assistance_pending"}'))
            db.execute("INSERT INTO run_work VALUES(?,?,?,?,?,?,?,?,?)",
                       ("saved", "claim", 1, "project", "primary", "v1", 3, "{}", 1))
        return path

    def test_shared_writer_backfills_without_rewriting_legacy_evidence(self):
        path = self.legacy_database()
        with closing(sqlite3.connect(path)) as db:
            before = {table: db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
                      for table in ("work", "finding_groups", "runs", "run_work")}
        with closing(runner.database(self.store, False)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='task_identities'").fetchone())
        with closing(runner.database(self.store, True)) as db:
            for table, rows in before.items():
                self.assertEqual(db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall(), rows)
            tasks = db.execute("SELECT * FROM task_identities ORDER BY number").fetchall()
            self.assertEqual(len(tasks), 3)
            self.assertIsNone(db.execute("SELECT name FROM task_identities WHERE finding='damaged'").fetchone()[0])
            self.assertIsNone(db.execute("SELECT membership_revision FROM group_identity_evidence "
                                         "WHERE representative='damaged'").fetchone()[0])
        groups = self.groups()
        with closing(runner.database(self.store, True)) as db:
            self.assertEqual(db.execute("SELECT * FROM task_identities ORDER BY number").fetchall(), tasks)
        self.assertEqual(self.groups(), groups)

        # A project path change preserves the SQLite namespace and its stored identities.
        moved = self.root / "moved" / runner.DATABASE
        moved.parent.mkdir(parents=True)
        path.rename(moved)
        relocated = mock.Mock(project=self.root / "moved")
        with closing(runner.database(relocated, True)) as db:
            self.assertEqual(db.execute("SELECT * FROM task_identities ORDER BY number").fetchall(), tasks)
            self.assertEqual(db.execute("SELECT object_hash FROM group_identities ORDER BY number").fetchall(),
                             [(group[1],) for group in groups])

    def test_interrupted_migration_exposes_legacy_schema_and_retries(self):
        self.legacy_database()

        with mock.patch.object(identity, "_store_group_evidence", side_effect=RuntimeError("fixture interruption")):
            with self.assertRaisesRegex(RuntimeError, "fixture interruption"):
                runner.database(self.store, True)
        with closing(runner.database(self.store, False)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master "
                                         "WHERE name='dreamon_identity_namespace'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM work").fetchone()[0], 3)
        with closing(runner.database(self.store, True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM task_identities").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM group_identities").fetchone()[0], 2)

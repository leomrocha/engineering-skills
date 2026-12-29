"""The work state of a project in the file state.json and in a work database of PostgreSQL."""
import contextlib
from contextlib import closing
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
from work_fixture import DRIVER, WorkCase  # noqa: E402
from harness import workspace  # noqa: E402
from harness.checks import collected_warnings  # noqa: E402
from harness.state import Store, encode, local_only, state_database  # noqa: E402

# The jobs of a new project are empty, so these records are invented. Each names one property of a record that a form can lose.
RECORDS = {
    "jobs": {"b": dict(status="READY", input=dict(size=1e16, small=1.0, text="a\u0000b é")), "a": dict(status="ENDED")},
    "decision_events": {"decision-1": dict(record=dict(action="select_option", reasons=["the test measured 12 mm"]), sequence=1)},
}


def fill(store):
    with store.transaction() as state:
        for kind, rows in RECORDS.items():
            state[kind].update(rows)
        state["history"].append(dict(event="one"))
        state["preferences"]["harness"] = "on"
    with store.transaction() as state:
        state["jobs"]["b"]["status"] = "ENDED"
        state["jobs"].pop("a")
        state["history"] += [dict(event="two"), dict(event="three")]
        state["calculation_inputs"] = {1: ["a number as a key"]}
    with store.transaction() as state:
        state["history"].pop(0)


class FileForm(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = fixture.Project(Path(folder.name).resolve() / "one")
        change = patch.dict(os.environ, {name: value for name, value in self.project.environment().items() if name.startswith("XDG_")})
        change.start()
        self.addCleanup(change.stop)
        self.store = Store(self.project.root)

    def choose(self, **changes):
        workspace.settings_file(self.project.root).write_text(json.dumps(dict(dict(version=1, workspace="team", profile="absent"), **changes)))

    def test_a_project_without_the_settings_and_a_board_project_keep_the_file(self):
        with self.assertRaises(FileNotFoundError):
            self.store.mark()
        fill(self.store)
        content, mark = (self.store.base / "state.json").read_bytes(), self.store.mark()
        self.assertEqual(content, encode({key: value for key, value in self.store.snapshot().items() if key in json.loads(content)}))
        self.assertEqual((self.store.history()["kept"], self.store.history()["rows"]), (False, []))
        self.choose()
        self.assertIsNone(self.store.work())
        self.assertEqual((self.store.read_state(), self.store.mark()), (json.loads(content), mark))
        program = "import sys; from harness.state import Store; Store().read_state(); print('psycopg' in sys.modules, 'harness.workspace' in sys.modules)"
        workspace.settings_file(self.project.root).unlink()
        done = subprocess.run([sys.executable, "-B", "-c", program], cwd=self.project.root, env=self.project.environment(PYTHONPATH=str(fixture.ROOT)),
                              text=True, capture_output=True)
        self.assertEqual((done.stdout.split(), done.stderr), (["False", "False"], ""))

    def test_a_variable_gives_the_path_of_the_settings(self):
        store, root = self.store, self.project.root
        default = root / ".engineering-skills/workspace.json"
        self.assertEqual(workspace.settings_file(root), default)
        self.choose()
        outside = Path(self.project.home) / "team.json"
        value = json.loads(default.read_text())
        for given, path, name in (("conf/team.json", root / "conf/team.json", "conf/team.json"), (str(outside), outside, str(outside))):
            with self.subTest(given), patch.dict(os.environ, ENGINEERING_SKILLS_WORKSPACE_FILE=given):
                self.assertEqual((workspace.settings_file(root), workspace.settings_name(root)), (path, name))
                self.assertIsNone(workspace.settings(root))
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps(dict(value, workspace="other")))
                self.assertEqual(workspace.settings(root)["workspace"], "other")
                path.write_text("{")
                with self.assertRaisesRegex(ValueError, "team.json holds invalid JSON"):
                    store.read_state()
        with patch.dict(os.environ, ENGINEERING_SKILLS_WORKSPACE_FILE=""):
            self.assertEqual(workspace.settings_file(root), default)

    def test_a_variable_that_names_no_file_gives_a_notice_and_loses_no_change(self):
        fill(self.store)
        (self.store.base / workspace.BOARD).write_text("{}")
        with patch.dict(os.environ, ENGINEERING_SKILLS_WORKSPACE_FILE="absent/none.json"):
            with contextlib.redirect_stderr(io.StringIO()) as notice:
                with local_only():
                    self.store.read_state()
                self.assertEqual(notice.getvalue(), "")
                with self.store.transaction() as state:
                    state["jobs"]["late"] = dict(status="NEW")
                self.store.read_state()
        self.assertEqual(notice.getvalue().count("ENGINEERING_SKILLS_WORKSPACE_FILE names no file: absent/none.json"), 1)
        self.assertEqual(self.store.read_state()["jobs"]["late"], dict(status="NEW"))
        self.assertFalse((self.store.base / workspace.BOARD).exists())

    def test_the_settings_name_a_wrong_field(self):
        for changes, words in ((dict(shares=[]), "unknown fields: shares"), (dict(share=["reports"]), "share can hold"), (dict(work_state="sqlite"), "local or postgresql"),
                               (dict(profile=" "), "profile must be"), (dict(version=True), "version 1")):
            self.choose(**changes)
            with self.subTest(changes), self.assertRaisesRegex(ValueError, words):
                self.store.read_state()

    def test_a_state_file_of_sqlite_is_private(self):
        with state_database(self.store.base, "notes.sqlite3") as db:
            self.assertIsNone(db)
        with state_database(self.store.base, "notes.sqlite3", write=True) as db, db:
            db.execute("CREATE TABLE note(text)")
        with state_database(self.store.base, "notes.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM note").fetchone(), (0,))
        (self.store.base / "notes.sqlite3").chmod(0o644)
        with collected_warnings() as notice, state_database(self.store.base, "notes.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM note").fetchone(), (0,))
        self.assertIn("notes.sqlite3 had the rights 0644. It has 0600 now", "".join(notice))
        self.assertEqual((self.store.base / "notes.sqlite3").stat().st_mode & 0o777, 0o600)
        self.store.base.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "notes.sqlite3 has the rights 0600, its folder has 0755"), \
                state_database(self.store.base, "notes.sqlite3"):
            pass
        self.store.base.chmod(0o700)
        (self.store.base / "link.sqlite3").symlink_to(self.store.base / "notes.sqlite3")
        with self.assertRaises((OSError, ValueError)), state_database(self.store.base, "link.sqlite3", write=True):
            pass

    def test_a_missing_profile_stops_no_command_and_loses_no_change(self):
        self.choose(work_state="postgresql")
        with patch("sys.stderr"):
            fill(self.store)
            state = self.store.read_state()
        self.assertEqual((state["jobs"], [row["event"] for row in state["history"]]), ({"b": dict(RECORDS["jobs"]["b"], status="ENDED")}, ["two", "three"]))
        self.assertIn("absent", self.store.work().describe()["reason"])


class ServerForm(WorkCase):
    def test_both_forms_give_the_same_state(self):
        on_file, on_server = self.project(start=False), self.project()
        store = self.store(on_file)
        fill(store)
        expected = store.snapshot()
        store = self.store(on_server)
        fill(store)
        self.assertEqual(encode(store.snapshot()), encode(expected))
        self.assertEqual(self.local(store), {})
        (store.base / workspace.CACHE).unlink()
        self.assertEqual(encode(Store(on_server.root).snapshot()), encode(expected))
        self.assertNotIn("jobs", json.loads((store.base / "state.json").read_bytes()))
        self.assertNotIn("preferences", {kind for kind, in self.sql("SELECT DISTINCT kind FROM record WHERE workspace=%s", self.space)})
        found = store.history("jobs", limit=2)
        self.assertEqual((found["total"], [(row["action"], row["id"]) for row in found["rows"]].count(("removed", "a"))), (4, 1))
        before = store.mark()
        self.assertEqual(before, store.mark())
        with store.transaction() as state:
            state["jobs"]["b"]["status"] = "READY"
        self.assertNotEqual(before, store.mark())

    def test_a_private_record_never_leaves_the_file(self):
        store = self.store(self.project())
        with store.transaction() as state:
            state["reported_work"].update(open=dict(object="pump"), closed=dict(object="pump", files=[str(Path.home() / "notes.txt")]))
        with store.transaction() as state:
            state["jobs"]["a"] = dict(status="READY")
        rows = self.sql("SELECT id, body::text FROM record WHERE workspace=%s", self.space)
        self.assertEqual(sorted(row[0] for row in rows), ["a", "open"])
        self.assertEqual(list(self.local(store)["reported_work"]), ["closed"])
        self.assertEqual(sorted(store.read_state()["reported_work"]), ["closed", "open"])
        with store.transaction() as state:      # a record that gets private text leaves the server
            state["reported_work"]["open"]["goal"] = "mail to person" + "@example.org"
        self.assertEqual([row[0] for row in self.sql("SELECT id FROM record WHERE workspace=%s", self.space)], ["a"])
        self.assertEqual(store.work().describe()["local_records"], dict(private=2, conflict=0, not_sent=0))

    def test_a_private_id_never_leaves_the_file(self):
        store, mail = self.store(self.project()), "person" + "@example.org"
        with store.transaction() as state:
            state["reported_work"][f"task of {mail}"] = dict(object="pump")
            state["decision_preferences"][str(Path.home() / "notes")] = dict(value="x")
            state["jobs"]["a"] = dict(status="READY")
        local = json.loads((store.base / "state.json").read_bytes())
        local["reported_work"] = {f"other task of {mail}": dict(object="valve"), "open": dict(object="valve")}      # a program without the server form
        store.write_file(local)
        with store.transaction() as state:
            state["jobs"]["a"]["status"] = "ENDED"
        everything = json.dumps([self.sql(f"SELECT t::text FROM {table} t WHERE workspace=%s", self.space) for table in ("record", "event")])
        self.assertNotIn(mail, everything)
        self.assertNotIn(str(Path.home()), everything)
        self.assertEqual(self.sql("SELECT id FROM record WHERE workspace=%s ORDER BY id", self.space), [("a",), ("open",)])
        self.assertEqual(sorted(store.read_state()["reported_work"]), ["open", f"other task of {mail}", f"task of {mail}"])
        self.assertEqual(store.work().describe()["local_records"], dict(private=3, conflict=0, not_sent=0))

    def test_a_hook_asks_no_server_and_the_next_command_sends_its_change(self):
        host, _, port = fixture.ADDRESS.rpartition(":")
        relay = fixture.Relay((host, int(port)))
        self.addCleanup(relay.close)
        store = self.store(self.project(port=relay.port))
        fill(store)
        accepted, hook = relay.accepted, Store(store.project)
        with local_only():
            with hook.transaction() as state:
                state["jobs"]["b"]["stopped"] = True
            self.assertEqual(hook.read_state()["jobs"]["b"]["stopped"], True)
        self.assertEqual(relay.accepted, accepted)
        self.assertEqual(list(self.local(store)["jobs"]), ["b"])
        with store.transaction():
            pass
        self.assertEqual((self.local(store), store.read_state()["jobs"]["b"]["stopped"]), ({}, True))

    def test_a_hook_writes_while_a_command_holds_the_server(self):
        store = self.store(self.project())
        fill(store)
        hook = Store(store.project)
        with store.transaction() as state:
            with local_only(), hook.transaction() as other:
                other["jobs"]["hook"] = dict(status="READY")
                other["sessions"]["hook"] = {}
            state["jobs"]["command"] = dict(status="READY")
        state = store.read_state()
        self.assertEqual((sorted(state["jobs"]), list(state["sessions"]), self.local(store)), (["b", "command", "hook"], ["hook"], {}))
        with self.assertRaisesRegex(ValueError, "jobs/b"), store.transaction() as state:
            with local_only(), hook.transaction() as other:
                other["jobs"]["b"]["status"] = "STOPPED"
            state["jobs"]["b"]["status"] = "RUNNING"
        self.assertEqual(store.read_state()["jobs"]["b"]["status"], "STOPPED")

    def test_a_lost_server_keeps_the_reads_and_the_changes(self):
        host, _, port = fixture.ADDRESS.rpartition(":")
        relay = fixture.Relay((host, int(port)))
        project = self.project(port=relay.port)
        store = self.store(project)
        fill(store)
        expected = store.snapshot()
        relay.close()
        with patch("sys.stderr"):
            self.assertEqual(encode(store.snapshot()), encode(expected))
            with store.transaction() as state:
                state["jobs"]["later"] = dict(status="READY")
            found = store.work().describe()
        self.assertEqual((found["server"], found["local_records"]["not_sent"], sorted(store.read_state()["jobs"])), (False, 1, ["b", "later"]))
        project.profiles(first=self.settings["first"])
        with store.transaction():
            pass
        self.assertEqual((self.local(store), sorted(store.read_state()["jobs"]), store.work().describe()["server"]), ({}, ["b", "later"], True))

    def test_a_conflict_keeps_both_records_until_a_person_settles_it(self):
        for keep, status in (("local", "HERE"), ("server", "THERE")):
            with self.subTest(keep):
                project = self.project()
                store = self.store(project)
                fill(store)
                with local_only(), store.transaction() as state:
                    state["jobs"]["b"]["status"] = "HERE"
                with store.work().server.session() as session:      # a second computer with the same user and the same path
                    session.run("UPDATE record SET body=%s, digest='other' WHERE workspace=%s AND origin=%s AND kind='jobs'",
                                [json.dumps(dict(status="THERE")), self.space, store.key])
                with store.transaction():
                    pass
                self.assertEqual((store.work().describe()["conflicts"], store.read_state()["jobs"]["b"]["status"]), (["jobs/b"], "HERE"))
                shown = self.command("harness/workspace.py", "settle", "jobs/b", "--keep", keep, "--save", project=project)
                self.assertEqual((shown["local"]["status"], shown["server"]["status"]), ("HERE", "THERE"))
                self.assertEqual((store.read_state()["jobs"]["b"]["status"], self.local(store)), (status, {}))

    def test_the_commands_make_no_second_table_and_move_no_state(self):
        self.assertEqual(self.command("harness/workspace.py", "install", "--profile", "desk", "--save")["status"], "present")
        refused = self.command("harness/workspace.py", "create", "--profile", "desk", "--workspace", "other", "--save", code=2)
        self.assertIn("owns the tables", refused["error"])
        project = self.project(start=False)
        store = self.store(project)
        fill(store)
        content = (store.base / "state.json").read_bytes()
        words = ("start", "--profile", "first", "--workspace", self.space, "--save")
        refused = self.command("harness/workspace.py", *words, "--work-state", "postgresql", project=project, code=2)
        self.assertIn("jobs 1", refused["error"])
        self.assertFalse(workspace.settings_file(project.root).exists())
        self.command("harness/workspace.py", *words, project=project)
        self.assertEqual(((store.base / "state.json").read_bytes(), store.work()), (content, None))
        project = self.project("second", start=False)
        refused = self.command("harness/workspace.py", "start", "--profile", "second", "--workspace", self.space, project=project, code=2)
        self.assertIn("no right in the workspace", refused["error"])

    def test_the_events_stay_and_the_state_of_a_member_is_its_own(self):
        store = self.store(self.project())
        fill(store)
        import psycopg
        for text in ("UPDATE event SET kind='x'", "DELETE FROM event", "TRUNCATE event CASCADE"):
            with self.subTest(text), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.sql(text)
        with store.work().server.session() as session:
            with self.assertRaisesRegex(Exception, "no right"):
                session.run("DELETE FROM event")
        self.sql("INSERT INTO member(workspace, member, permission) VALUES (%s, %s, 'read')", self.space, self.settings["second"]["user"])
        self.store(self.project("second", start=False))
        with closing(workspace.member_session("second", self.space)) as session:
            self.assertEqual(session.run("SELECT 1 FROM record"), [])

    def test_the_command_line_uses_the_server_form(self):
        project = self.project()
        done = subprocess.run([sys.executable, "-B", str(fixture.ROOT / "scripts/eng_sk.py"), "record"], cwd=project.root, env=project.environment(**DRIVER), text=True,
                              capture_output=True, input=json.dumps(dict(object="feed pump", goal="measure the ranking", result="12 of 14 answers")))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.sql("SELECT kind, member FROM record WHERE workspace=%s", self.space), [("reported_work", self.settings["first"]["user"])])
        found = project.recall("feed pump", **DRIVER)
        self.assertEqual((found["searched"]["tasks"], found["total"]), (1, 1), found)


if __name__ == "__main__":
    unittest.main()

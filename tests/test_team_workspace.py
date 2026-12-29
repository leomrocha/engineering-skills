"""The board of a team workspace: rights, send, read, held texts, the copy for a hook and the end of a membership.

Each task, decision and message of these tests is invented: the work state of a new project holds none.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402
from work_fixture import DRIVER, WorkCase  # noqa: E402
from harness import interface, workspace  # noqa: E402
from harness.session_start import recorded_work  # noqa: E402
from harness.state import Store, local_only  # noqa: E402

SHARE = tuple(part for name in workspace.TYPES for part in ("--share", name))
TASK = dict(object="feed pump", goal="measure the seal", status="open", artifact=dict(name="drawing", revision="C"), open_checks=["leak test"])
MAIL = "person" + "@example.org"


class Knowledge(fixture.Server):
    prefix = "pg_s08_kb"


class Board(WorkCase):
    def setUp(self):
        super().setUp()
        self.give("second", "read", "contribute")

    def give(self, member, *permissions, **options):
        words = [part for name, value in options.items() for part in (f"--{name}", value)]
        for permission in permissions:
            self.command("harness/workspace.py", "member", self.settings[member]["user"], "--profile", "first", "--workspace", self.space,
                         "--permission", permission, *words, "--save")

    def desk(self, member):
        """The Store of a project that shares each type."""
        return self.store(self.project(member, *SHARE))

    def refused(self, words, run, *args, **options):
        with self.assertRaisesRegex(Exception, words):
            run(*args, **options)

    def test_a_second_member_continues_a_task_from_the_board(self):
        first = self.desk("first")
        planned = workspace.send(first, "task", dict(TASK, id="seal"))
        self.assertEqual((planned["status"], workspace.board(first)["total"]), ("planned", 0))
        sent = workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        self.assertEqual((sent["status"], sent["missing"], sent["removed"]), ("saved", [], []))
        self.assertEqual(workspace.send(first, "task", dict(TASK, id="seal"), save=True)["status"], "present")
        self.refused("belongs to another record", workspace.send, first, "task", dict(TASK, id="seal", status="closed"), sent["operation"], save=True)
        second = self.desk("second")
        row, = workspace.board(second)["rows"]
        self.assertEqual((row["workspace"], row["sender"], row["origin"], row["body"]), (self.space, self.settings["first"]["user"], first.key, TASK))
        workspace.send(second, "task", dict(row["body"], id="seal", status="tested", open_checks=[]), save=True)
        row, = workspace.shared(second, "pump seal")["rows"]
        self.assertEqual((row["version"], row["sender"], row["body"]["status"]), (2, self.settings["second"]["user"], "tested"))
        self.assertEqual(self.sql("SELECT count(*) FROM record WHERE workspace=%s", self.space), [(2,)])
        self.assertEqual(workspace.shared(second, "gearbox")["total"], 0)

    def test_a_source_as_a_text_names_its_knowledge_record(self):
        for text, wanted in (("software-engineering/passage/psg:a#/texts/4", ("software-engineering", "psg:a#/texts/4")), ("seals/st-1", ("seals", "st-1")),
                             ("engineering/R-SW-LOG", ("engineering", "R-SW-LOG")), ("report 7", None), ("docs/workspace.md", None), ("harness/state.py, line 4", None)):
            with self.subTest(text):
                wanted = [] if wanted is None else [dict(zip(("collection", "record"), wanted))]
                self.assertEqual((workspace.knowledge_sources(dict(sources=[text])), workspace.knowledge_sources(dict(sources=text))), (wanted, wanted))
        self.assertEqual(workspace.sources_of(dict(sources=None)), [])

    def test_a_text_finds_the_records_of_its_object(self):
        first = self.desk("first")
        workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        for ident, text in (("five", "500 parts"), ("half", "50% of the parts are at O'Neil"), ("long", "BIG" + "é" * 300_000)):
            workspace.send(first, "message", dict(id=ident, text=text), save=True)
        for text, wanted in (("feed pump", ["seal"]), ("continue the seal task of the feed pump", ["seal"]), ("measure the pump seals", ["seal"]), ("C2", []),
                             ("_", []), ("50%", ["half"]), ("O'Neil", ["half"]), ("BIG", ["long"]), ("goal", []), ("gearbox", []), ("C", ["seal"])):
            with self.subTest(text):
                found = workspace.shared(first, text)
                self.assertEqual(([row["id"] for row in found["rows"]], found["searched"]), (wanted, 4))
                self.assertTrue(all(row["match"] for row in found["rows"]))
        self.assertEqual(workspace.shared(first, " ")["total"], 4)

    def test_each_right_opens_its_own_record_types(self):
        second = self.desk("second")
        decision = dict(decision="use seal B", reasons=["seal A leaks"], alternatives=["seal A"], previous=None, sources=[])
        handoff = dict(task="seal", receivers=[self.settings["first"]["user"]], artifact=dict(name="drawing", revision="C"), open_checks=[])
        for kind, value, right in (("decision", decision, "publish"), ("handoff", handoff, "assign")):
            with self.subTest(kind):
                self.refused("no right", workspace.send, second, kind, value, save=True)
                self.give("second", right)
                self.assertEqual(workspace.send(second, kind, value, save=True)["status"], "saved")
        words = "--profile", "first", "--workspace", self.space, "--permission", "read"
        self.assertIn("has no role nobody", self.command("harness/workspace.py", "member", "nobody", *words)["notice"])
        self.assertNotIn("notice", self.command("harness/workspace.py", "member", self.settings["third"]["user"], *words))
        refused = self.command("harness/workspace.py", "member", "other", "--profile", "second", "--workspace", self.space, "--permission", "read", "--save", code=2,
                               project=self.main)
        self.assertEqual(refused["cause"], "permission")
        self.store(self.project("third", start=False))
        with workspace.closing(workspace.member_session("third", self.space)) as session:     # a login of this database without a right
            for table in ("record", "message", "event", "member", "workspace", "attachment", "cursor"):
                place = "id" if table == "workspace" else "workspace"
                self.assertEqual(session.run(f"SELECT * FROM {table} WHERE {place}=%s", [self.space]), [], table)

    def test_a_member_forges_no_sender_and_changes_no_board_record(self):
        first, second = self.desk("first"), None
        workspace.send(first, "message", dict(text="the seal is here", receivers=["all"]), save=True)
        workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        second = self.desk("second")
        me = self.settings["first"]["user"]
        for text, values in (("INSERT INTO message(workspace, id, sender, origin, body, digest, operation) VALUES (%s, 'x', %s, 'o', '{}', 'd', 'p')", [self.space, me]),
                             ("INSERT INTO event(workspace, member, action, kind, id) VALUES (%s, %s, 'added', 'message', 'x')", [self.space, me]),
                             ("UPDATE message SET body='{}' WHERE workspace=%s", [self.space]), ("DELETE FROM message WHERE workspace=%s", [self.space]),
                             ("DELETE FROM event WHERE workspace=%s", [self.space]), ("UPDATE member SET member=session_user WHERE workspace=%s", [self.space])):
            with self.subTest(text), workspace.closing(workspace.member_session("second", self.space)) as session:
                self.refused("no right", session.run, text, values)
        with workspace.closing(workspace.member_session("second", self.space)) as session:
            session.run("DELETE FROM record WHERE workspace=%s", [self.space])
            session.run("UPDATE record SET digest='x' WHERE workspace=%s", [self.space])
        self.assertEqual({row["kind"]: row["body"].get("text", row["body"].get("object")) for row in workspace.board(second)["rows"]},
                         dict(message="the seal is here", task="feed pump"))

    def test_a_member_without_the_right_read_sends_and_repeats(self):
        first = self.desk("first")
        value = dict(id="d", decision="seal A", reasons=["a test"])
        workspace.send(first, "decision", value, save=True)
        self.give("third", "publish")
        third = self.desk("third")          # start accepts a member with the right publish only
        own = dict(value, decision="seal B")
        replies = [workspace.send(third, "decision", own, operation, save=True) for operation in ("one", "one")]
        replies.append(workspace.send(third, "decision", dict(own, decision="seal C"), "two", save=True))
        self.assertEqual([(row["status"], row["version"]) for row in replies], [("saved", 2), ("present", 2), ("saved", 3)])
        self.assertIn("no right read", workspace.board(third)["reason"])
        with workspace.closing(workspace.member_session("third", self.space)) as session:
            self.assertEqual([row["version"] for row in session.run("SELECT version FROM record ORDER BY version")], [2, 3])
            self.assertEqual(session.one("SELECT last_version(%s, 'task', 'd')", [self.space]), 0)
        self.command("harness/workspace.py", "member", self.settings["third"]["user"], "--profile", "first", "--workspace", self.space, "--permission", "publish",
                     "--end", "--save")
        with workspace.closing(workspace.member_session("third", self.space)) as session:
            self.assertEqual((session.run("SELECT version FROM record"), session.one("SELECT last_version(%s, 'decision', 'd')", [self.space])), ([], 0))

    def test_the_end_of_contribute_ends_the_attachments_too(self):
        second = self.desk("second")
        (second.project / "table.csv").write_text("a,b\n1,2\n")
        workspace.send(second, "message", dict(id="m", text="a table"), attachments=[second.project / "table.csv"], save=True)
        text = "INSERT INTO attachment(workspace, message, name, digest, content) VALUES (%s, 'm', %s, 'd', 'late')"
        with workspace.closing(workspace.member_session("second", self.space)) as session:
            session.run(text, [self.space, "more.txt"])
        self.command("harness/workspace.py", "member", self.settings["second"]["user"], "--profile", "first", "--workspace", self.space, "--permission", "contribute",
                     "--end", "--save")
        with workspace.closing(workspace.member_session("second", self.space)) as session:
            self.refused("no right", session.run, text, [self.space, "late.txt"])
        self.assertEqual(sorted(name for name, in self.sql("SELECT name FROM attachment WHERE workspace=%s", self.space)), ["more.txt", "table.csv"])

    def test_the_default_shares_nothing_and_private_text_leaves_no_computer(self):
        store = self.store(self.project("first", "--work-state", "local"))
        self.refused("shares no message", workspace.send, store, "message", dict(text="hello"), save=True)
        first = self.desk("first")
        key = "AKIA" + "AB12" * 4
        sent = workspace.send(first, "message", dict(text=f"line one\nask {MAIL}\nsee \\\\server\\plans\\a and /mnt/plans/a\n/var/log/pump.log\n{key}\nline six",
                                                     receivers=["all"]), save=True)
        mark = "[private text removed]"
        self.assertEqual(sent["body"]["text"].split("\n"), ["line one", mark, mark, mark, mark, "line six"])
        self.assertEqual({row["field"] for row in sent["removed"]}, {"text"})
        (first.project / "notes.txt").write_text(f"ask {MAIL}")
        self.refused("holds private text: an email address", workspace.send, first, "message", dict(text="notes"), attachments=[first.project / "notes.txt"], save=True)
        (first.project / f"plan of {MAIL}.txt").write_text("seal")
        self.refused("an email address", workspace.send, first, "message", dict(text="notes"), attachments=[first.project / f"plan of {MAIL}.txt"], save=True)
        made = self.command("harness/workspace.py", "create", "--profile", "first", "--workspace", self.space + "-b", "--title", f"team of {MAIL}", "--save")
        self.assertEqual((made["title"], made["removed"]), (mark, [dict(field="title", rule="an email address")]))
        (first.project / "table.csv").write_text("a,b\n1,2\n")
        workspace.send(first, "message", dict(text="a table"), attachments=[first.project / "table.csv"], save=True)
        self.assertEqual(self.sql("SELECT name, convert_from(content, 'UTF8') FROM attachment WHERE workspace=%s", self.space), [("table.csv", "a,b\n1,2\n")])
        everything = json.dumps([self.sql(f"SELECT t::text FROM {table} t") for table in ("workspace", "record", "message", "event", "attachment", "member", "cursor")])
        for private in (MAIL, key, "/mnt/plans", "pump.log"):
            self.assertNotIn(private, everything)

    def test_an_own_decision_keeps_its_reasons_and_its_earlier_decision(self):
        first = self.desk("first")
        row = dict(id="decision-2", choice="seal B", reason="seal A leaks", alternatives=[dict(id="seal A", reason="a leak")], previous="decision-1",
                   sources=[dict(collection="seals", record="st-1")], action="choose")
        with first.transaction() as state:
            state["decision_records"]["decision-2"] = row
        done = self.command("harness/workspace.py", "send", "decision", "--record", "decision-2", "--save", project=self.at(first))
        self.assertEqual((done["body"]["reasons"], done["body"]["alternatives"], done["body"]["previous"], done["missing"]),
                         (["seal A leaks"], row["alternatives"], "decision-1", ["sources[0].revision"]))

    def at(self, store):
        """The fixture project of a Store."""
        project = object.__new__(fixture.Project)
        project.root, project.home = store.project, store.project.parent
        return project

    def test_a_hook_reads_the_copy_and_the_end_of_the_membership_removes_it(self):
        first = self.desk("first")
        workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        end = datetime.now(timezone.utc) + timedelta(days=1)
        self.command("harness/workspace.py", "member", self.settings["second"]["user"], "--profile", "first", "--workspace", self.space, "--permission", "read",
                     "--end", "--until", end.isoformat(), "--save")
        second = self.desk("second")
        found = workspace.board(second)
        self.assertEqual((found["origin"], found["total"]), ("server", 1))
        with local_only(), patch.object(workspace, "member_session", side_effect=AssertionError("a hook asks the server")):
            found = workspace.board(second)
            self.assertEqual((found["origin"], found["total"], found["age"].split()[1]), ("copy", 1, "seconds"))
            self.assertIn(f"Workspace {self.space}: 1 shared records", recorded_work(second.project))
            value = json.loads((second.base / workspace.BOARD).read_bytes())
            (second.base / workspace.BOARD).write_text(json.dumps(dict(value, read_ends="2020-01-01T00:00:00+00:00")))
            self.assertEqual((workspace.board(second)["total"], (second.base / workspace.BOARD).exists()), (0, False))
        workspace.board(second)
        self.assertTrue((second.base / workspace.BOARD).exists())
        self.command("harness/workspace.py", "member", self.settings["second"]["user"], "--profile", "first", "--workspace", self.space, "--permission", "read",
                     "--end", "--save")
        self.assertIn("no right read", workspace.board(second)["reason"])
        self.assertFalse((second.base / workspace.BOARD).exists())

    def test_a_lost_server_gives_the_copy_with_its_reason(self):
        host, _, port = fixture.ADDRESS.rpartition(":")
        relay = fixture.Relay((host, int(port)))
        project = self.project("first", *SHARE, port=relay.port)
        store = self.store(project)
        workspace.send(store, "message", dict(text="hello"), save=True)
        workspace.board(store)
        relay.close()
        found = workspace.board(store)
        self.assertEqual((found["origin"], found["total"]), ("copy", 1))
        self.assertIn("profile first", found["reason"])
        event = json.dumps(dict(hook_event_name="UserPromptSubmit", prompt="continue the seal", session_id="s", cwd=str(project.root)))
        done = subprocess.run([sys.executable, "-B", str(fixture.ROOT / "scripts/eng_sk.py"), "hook"], cwd=project.root, input=event, text=True, capture_output=True,
                              env=project.environment())
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_end_of_the_access_to_the_database_removes_the_copy(self):
        first = self.desk("first")
        workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        second = self.desk("second")
        self.assertEqual(workspace.board(second)["total"], 1)
        names = f'ON DATABASE "{self.mark}_work"', f'"{self.settings["second"]["user"]}"'
        self.owner.execute(f"REVOKE CONNECT {names[0]} FROM {names[1]}")
        self.addCleanup(self.owner.execute, f"GRANT CONNECT {names[0]} TO {names[1]}")
        found = workspace.board(second)
        self.assertEqual((found["origin"], found["rows"], (second.base / workspace.BOARD).exists()), ("none", [], False))
        self.assertIn("no access", found["reason"])

    def test_a_damaged_copy_and_a_wrong_profile_end_no_recall(self):
        project = self.project("first", *SHARE)
        store = self.store(project)
        with store.transaction() as state:
            state["reported_work"]["own"] = dict(object="feed pump", goal="measure the seal")
        workspace.send(store, "task", dict(TASK, id="seal"), save=True)
        workspace.board(store)
        whole = (store.base / workspace.BOARD).read_text()
        project.profiles(first=dict(self.settings["first"], port=1))
        for text in ("", "{", "[]", "{}", "null", '{"workspace": 1}', json.dumps(dict(json.loads(whole), rows=[1])), json.dumps(dict(json.loads(whole), read_ends=7))):
            with self.subTest(text[:20]):
                (store.base / workspace.BOARD).write_text(text)
                with local_only():
                    self.assertIn("damaged", workspace.board(store)["reason"])
                self.assertFalse((store.base / workspace.BOARD).exists())
                (store.base / workspace.BOARD).write_text(text)
                self.assertEqual(workspace.recalled(store)["rows"], [])
        (store.base / workspace.BOARD).write_text(whole)
        self.assertEqual((workspace.recalled(store)["origin"], workspace.recalled(store)["total"]), ("copy", 1))
        project.profiles(first=self.settings["first"], desk=self.settings["desk"])
        path = workspace.settings_file(project.root)
        path.write_text(json.dumps(dict(json.loads(path.read_text()), profile="desk", work_state="local")))
        found = project.recall("feed pump", **DRIVER)
        self.assertEqual(found["workspace"]["rows"], [])
        self.assertIn("owns the tables", found["workspace"]["reason"])
        self.assertIn("owns the tables", self.command("harness/workspace.py", "board", project=project, code=2)["error"])

    def test_the_recall_and_the_list_of_news(self):
        first = self.desk("first")
        workspace.send(first, "task", dict(TASK, id="seal"), save=True)
        second = self.project("second", *SHARE)
        found = second.recall("feed pump", **DRIVER)["workspace"]
        self.assertEqual((found["origin"], found["total"], found["rows"][0]["id"], found["authority"]), ("server", 1, "seal", "NONE"))
        store = self.store(second)
        for side in ("library", "action_service"):
            self.assertEqual(interface.call(store, "workspace", dict(text="seal"), side=side)["total"], 1)
        news = lambda: [row["id"] for row in self.command("harness/workspace.py", "news", "--save", project=second)["rows"] if row["kind"] == "task"]
        self.assertEqual((news(), news()), (["seal"], []))

    def news(self, store):
        done = self.command("harness/workspace.py", "news", "--save", project=self.at(store))
        return [row["id"] for row in done["rows"] if row["kind"] == "message"], done["complete"]

    def test_the_news_ignore_other_databases_and_miss_no_open_change(self):
        second, first = self.desk("second"), self.desk("first")
        with fixture.connect() as other:        # a transaction in another database of the server, as a load of a collection makes it
            other.autocommit = False
            other.execute("SELECT pg_current_xact_id()")
            workspace.send(first, "message", dict(id="one", text="one"), save=True)
            self.assertEqual(self.news(second), (["one"], True))
            other.rollback()
        with workspace.closing(workspace.member_session("first", self.space)) as session:       # a program that does not take the lock itself
            session.run("BEGIN")
            session.run("INSERT INTO message(workspace, id, origin, body, digest, operation) VALUES (%s, 'two', 'o', '{}', 'd', 'two')", [self.space])
            with ThreadPoolExecutor(1) as thread:
                found = thread.submit(self.news, second)
                query = "SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid=l.database WHERE d.datname=%s AND l.locktype='advisory' AND NOT l.granted"
                while not found.done() and self.owner.execute(query, [f"{self.mark}_work"]).fetchone()[0] == 0:
                    pass
                self.assertFalse(found.done(), "the reader does not wait for the open change")
                session.run("COMMIT")
                self.assertEqual(found.result(), (["two"], True))

    def test_a_text_goes_to_the_readers_of_its_sources_only(self):
        server = Knowledge()
        self.addCleanup(server.close)
        file = fixture.knowledge_base(self.folder / "seals.sqlite3", "software", fixture.SOFTWARE)
        server.load(file, "seals", "seals")
        roles = {name: server.role(name) for name in ("reader", "guest")}
        server.allow(roles["reader"], "seals")
        source = dict(collection="seals", record=f"st-{fixture.SOFTWARE[0][0]}", revision="r1")
        first = self.desk("first")
        workspace.send(first, "decision", dict(id="derived", decision="use seal B", reasons=["the source"], sources=[source]), save=True)
        opened = workspace.send(first, "decision", dict(id="open", decision="use seal C", reasons=["a test"], sources=["report 7"]), save=True)
        self.assertEqual([name for name in opened["missing"] if "sources" in name], ["sources[0].collection", "sources[0].record", "sources[0].revision"])
        named = workspace.send(first, "decision", dict(id="text", decision="use seal B too", sources=[f"seals/statement/{source['record']}"]), save=True)
        self.assertEqual([name for name in named["missing"] if "sources" in name], ["sources[0].revision"])
        for role, shown, held in (("reader", ["derived", "open", "text"], []), ("guest", ["open"], ["derived", "text"]),
                                  ("lost", ["open"], ["derived", "text"]), ("offline", ["open"], ["derived", "text"])):
            with self.subTest(role):
                project = self.project("second", *SHARE)
                profiles = json.loads((project.home / "config/engineering-skills/postgresql.json").read_bytes())["profiles"]
                kb = server.profile(project.home, roles.get(role, roles["reader"]), **(dict(port=1) if role in ("lost", "offline") else {}))
                project.profiles(**profiles, kb=kb)
                route = dict(route="postgresql")
                if role == "offline":
                    copy = project.root / "seals.sqlite3"
                    copy.write_bytes(file.read_bytes())
                    fixture.offline_receipt(copy, "seals")
                    route = dict(route="postgresql-or-offline-copy", offline_copy="seals.sqlite3")
                project.storage(collections={"notes": dict(route, profile="kb", collection="seals")})
                store = self.store(project)
                found = workspace.board(store)
                self.assertEqual((sorted(row["id"] for row in found["rows"]), sorted(row["id"] for row in found["held"])), (shown, held), found)
                self.assertEqual("use seal B" in (store.base / workspace.BOARD).read_text(), role == "reader")
                if held:
                    self.assertIn("seals/", found["held"][0]["reason"])


if __name__ == "__main__":
    unittest.main()

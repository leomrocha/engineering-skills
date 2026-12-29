"""A work database with the tables of harness/workspace.sql, its roles and disposable projects, for the tests of the work state.

tests/postgres_fixture.py names the variables of the server. The class makes one database and its roles through the commands setup and
install, and removes them.
"""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

sys.path.insert(0, str(fixture.ROOT))
from harness import workspace  # noqa: E402
from harness.state import Store  # noqa: E402

DRIVER = dict(PYTHONPATH=os.environ.get("PYTHONPATH", ""))
REASON = fixture.server_reason()
MEMBERS = ("first", "second", "third")


@unittest.skipIf(REASON, REASON)
class WorkCase(unittest.TestCase):
    maxDiff = 4000

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name).resolve()
        cls.mark, cls.word = "pg_s08_" + secrets.token_hex(4), secrets.token_hex(12)
        cls.owner = fixture.connect()
        cls.addClassCleanup(cls.remove)
        cls.main = fixture.Project(cls.folder / "main")
        host, _, port = fixture.ADDRESS.rpartition(":")
        cls.place = dict(host=host, port=int(port), sslmode="disable", connect_seconds=fixture.SECONDS, statement_seconds=fixture.SECONDS,
                         test_most_seconds=0.001, test_first_seconds=0.001)
        cls.settings = dict(admin=dict(cls.place, database="postgres", user="postgres", password=dict(file=str(Path(fixture.SECRET).absolute()))),
                            **{name: cls.profile(name) for name in ("desk", *MEMBERS)})
        cls.main.profiles(**cls.settings)
        cls.command("kb/server_admin.py", "setup", "--profile", "admin", "--kind", "work", "--writer", "desk",
                    *(part for name in MEMBERS for part in ("--reader", name)), "--save")
        cls.command("harness/workspace.py", "install", "--profile", "desk", "--save")

    @classmethod
    def remove(cls):
        for name, in cls.owner.execute("SELECT datname FROM pg_database WHERE starts_with(datname, %s)", [cls.mark]).fetchall():
            cls.owner.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        for name, in cls.owner.execute("SELECT rolname FROM pg_roles WHERE starts_with(rolname, %s)", ["es_" + cls.mark]).fetchall():
            cls.owner.execute(f'DROP ROLE "{name}"')
        cls.owner.close()

    @classmethod
    def profile(cls, role):
        secret = cls.folder / f"{role}.password"
        secret.write_text(cls.word + "\n")
        secret.chmod(0o600)
        return dict(cls.place, database=f"{cls.mark}_work", user=f"es_{cls.mark}_{role}", password=dict(file=str(secret)))

    @classmethod
    def command(cls, script, *args, code=0, project=None):
        """The reply of a command, or the object of stderr for the exit code 2."""
        done = (project or cls.main).run(script, *args, **DRIVER)
        if done.returncode != code:
            raise AssertionError((args, done.returncode, done.stdout[-1500:], done.stderr[-1500:]))
        return json.loads(done.stderr if code == 2 else done.stdout)

    def setUp(self):
        self.space = "team-" + secrets.token_hex(3)
        self.command("harness/workspace.py", "create", "--profile", "first", "--workspace", self.space, "--save")

    def project(self, member="first", *more, port=None, start=True):
        """A disposable project of one member on its own computer."""
        project = fixture.Project(self.folder / secrets.token_hex(4))
        project.profiles(**{member: dict(self.settings[member], **({"port": port} if port else {}))})
        if start:
            self.command("harness/workspace.py", "start", "--profile", member, "--workspace", self.space, *(more or ("--work-state", "postgresql")),
                         "--save", project=project)
        return project

    def store(self, project):
        """The Store of a project in this process. The patch of the user folders stays until the end of the test."""
        change = patch.dict(os.environ, {name: value for name, value in project.environment().items() if name.startswith("XDG_")})
        change.start()
        self.addCleanup(change.stop)
        workspace.DOWN.clear()
        workspace.NAMED.clear()
        store = Store(project.root)
        self.addCleanup(lambda: [session.close() for _, session in store.work().server.free] if store.work() else None)
        return store

    def sql(self, text, *values):
        with fixture.connect(f"{self.mark}_work") as db:
            cursor = db.execute("SET search_path TO engineering_skills")
            cursor = db.execute(text, values or None)
            return cursor.fetchall() if cursor.description else None

    def local(self, store):
        return json.loads((store.base / "state.json").read_bytes()).get(workspace.WAITING, {})

"""Keep the work state of a project in a work database of PostgreSQL.

.engineering-skills/workspace.json selects this form. Without the file, the class Store of harness/state.py uses state.json only, and no
program loads a driver. docs/workspace.md gives the procedure, the commands and the recovery.

Commands (one JSON object on stdout; --save writes, and without it a command shows the plan):
  install  make the tables in a work database that kb/server_admin.py setup --kind work made
  create   make a workspace. Its first member has each right
  start    select the workspace, the profile and the form of the work state for the project of the current folder
  show     the settings of this project, the form of its work state, and the records that wait in the local file
  settle   end a conflict between the local file and the server: --keep local or --keep server
"""
import argparse
from contextlib import closing, contextmanager, nullcontext, suppress
import json
import os
from pathlib import Path
import stat
import sys
import time

if __name__ == "__main__":      # a direct start of this file: the package harness/ stands beside it
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from harness.state import Store, STAGE_JOURNAL, asks_server, digest, encode, project_root, private, remove_stopped_writes, require, save, unique_object  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "kb") not in sys.path:
    sys.path.append(str(ROOT / "kb"))

FORMS = ("local", "postgresql")
SETTINGS = {"version", "workspace", "profile", "work_state", "share"}
TYPES = ("task", "decision", "handoff", "message")      # the record types of a board
LAYOUT = "engineering-skills work state, version 1"
CACHE = "work-cache.json"
WAITING = "work_waiting"        # the key of state.json with the records that the server does not hold
LISTS = ("history", "events", "quarantine")
# The records of the work go to the server. Each other key of the state stays in state.json: settings, permissions, notices of a
# hook and the DreamOn keys. A new key stays local until this list names it.
KINDS = tuple(sorted({*STAGE_JOURNAL, *LISTS, "jobs", "stages", "attempts", "active", "phase1", "calculation_inputs", "experiment_protocols",
                      "procedure_searches", "workflow_feedback"}))


# The settings of a project

def settings_file(project):
    return Path(project) / ".engineering-skills/workspace.json"


def settings(project):
    """The settings of workspace.json, or None without the file."""
    path = settings_file(project)
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    require(stat.S_ISREG(info.st_mode), "workspace.json must be a regular file")
    try:
        value = json.loads(path.read_bytes(), object_pairs_hook=unique_object)
    except ValueError:
        raise ValueError("workspace.json holds invalid JSON") from None
    return checked_settings(value)


def checked_settings(value):
    require(type(value) is dict and value.get("version") == 1 and type(value["version"]) is int, "workspace.json must hold an object with the version 1")
    unknown = sorted(value.keys() - SETTINGS)
    require(not unknown, "workspace.json has unknown fields: " + ", ".join(unknown))
    for name in ("workspace", "profile"):
        require(isinstance(value.get(name), str) and value[name].strip(), f"workspace.json: {name} must be a nonempty text")
    require(value.get("work_state", "local") in FORMS, "workspace.json: work_state must be local or postgresql")
    share = value.get("share", [])
    require(type(share) is list and all(name in TYPES for name in share), "workspace.json: share can hold " + ", ".join(TYPES))
    return dict(value, work_state=value.get("work_state", "local"), share=share)


# The connection

DOWN = {}       # {place of a profile: (time of the next test, its fault)}. A silent server costs one wait and not one for each read

NAMED = set()   # the faults that this process already named


def fault_type():
    from collection_store import StoreFault
    return StoreFault


def server_profile(name):
    import collection_store
    return collection_store.server_profile(name, collection_store.read_profiles())


def place_of(profile, workspace):
    return digest([*(profile[key] for key in ("host", "port", "database", "schema", "user")), workspace])


def open_session(profile, owner):
    """One connection for the work database. owner: the text that names the lock of its transactions."""
    from postgres_writer import WriteSession
    from collection_store import StoreFault

    class WorkSession(WriteSession):
        def fault(self, error):
            state, name = getattr(error, "sqlstate", None) or "", self.profile["name"]
            if state == "42501":
                return StoreFault("permission", f"the identity of profile {name} has no right for this record or this change of the workspace")
            if state in ("42P01", "42703", "3F000", "42883"):
                return StoreFault("schema", f"the database of profile {name} holds no tables of the work state: its owner runs harness/workspace.py install")
            if state == "23503":
                return StoreFault("absent", "the workspace does not exist in this database")
            return super().fault(error)

    session = WorkSession(dict(profile), owner)
    try:
        from postgres_writer import quoted, form
        session.run(form("SET search_path TO {}, pg_temp", quoted(profile["schema"])))
    except BaseException:
        session.close()
        raise
    return session


class Server:
    """The connections of one project to one workspace. A connection that worked serves the next call too."""

    def __init__(self, profile, workspace, origin):
        self.name, self.workspace, self.origin, self.free, self.place = profile, workspace, origin, [], None

    @contextmanager
    def session(self):
        fault_class = fault_type()
        profile = server_profile(self.name)
        self.place = place = place_of(profile, self.workspace)
        until, fault = DOWN.get(place, (0, None))
        if fault is not None and time.monotonic() < until:
            raise fault
        kept, session = None, None
        try:
            while self.free and session is None:
                kept = self.free.pop()
                if kept[0] != place or kept[1].db.closed or kept[1].broken is not None:
                    kept[1].close()
                else:
                    session = kept[1]
                    try:
                        session.run("SELECT 1")
                    except fault_class:         # the server ended the line between two calls
                        session.close()
                        session = None
            if session is None:
                session = open_session(profile, f"work {self.workspace} {self.origin}")
        except fault_class as fault:
            if fault.cause == "outage":
                DOWN[place] = time.monotonic() + profile["test_most_seconds"], fault
            raise
        DOWN.pop(place, None)
        try:
            yield session
        except BaseException:
            session.close()
            raise
        if session.broken is None and not session.db.closed and session.db.info.transaction_status.name == "IDLE":
            self.free.append((place, session))
        else:
            session.close()


# The work state

def private_rules(project, value):
    """The rules that find private text in a record. Such a record stays in the local file."""
    from harness.library import own_places, private_findings
    return sorted({row["rule"] for row in private_findings("record", encode(value), own_places(project))})


def rows_of(state):
    """{kind: {id: record}} of the work records of a state. The ID of an entry of a list is its place."""
    found = {}
    for kind in KINDS:
        value = state.get(kind)
        if value:
            require(type(value) is (list if kind in LISTS else dict), f"the state holds an invalid {kind}")
            found[kind] = {f"{place:09}": row for place, row in enumerate(value)} if type(value) is list else value
    return found


def parts_of(state):
    """{(key, entry): JSON text} of a state, for the comparison of two states. (key,) stands for the key itself."""
    state = json.loads(encode(state))       # JSON turns each key into a text
    parts = {(kind, ident): encode(value) for kind, values in rows_of(state).items() for ident, value in values.items()}
    for key, value in state.items():
        if key not in KINDS and key != WAITING:
            parts[(key,)] = b"{}" if type(value) is dict else encode(value)
            parts.update({(key, name): encode(row) for name, row in value.items()} if type(value) is dict else {})
    return parts


def file_state(parts, waiting):
    """The content of state.json: the settings of the parts, and the entries that the server does not hold."""
    state = {}
    for (key, *entry), value in sorted(parts.items()):
        if key in KINDS:
            continue
        if entry:
            state[key][entry[0]] = json.loads(value)
        else:
            state[key] = json.loads(value)
    waiting = {kind: entries for kind, entries in waiting.items() if entries}
    return dict(state, **({WAITING: waiting} if waiting else {}))


def held_digest(rows, kind, ident):
    value = rows.get(kind, {}).get(ident)
    return None if value is None else digest(value)


class WorkState:
    """The work records of one project on the server, and state.json for the settings and for each record that the server does not hold.

    The key work_waiting of state.json holds {kind: {id: entry}}. base: the digest of the server record that the entry replaces, or
    None. private: the rules of private text, and such an entry never leaves the file. conflict: the server holds another change, so the
    entry stays and the reader gets it. removed: the record does not exist any more.
    """

    def __init__(self, store, setting):
        self.store, self.setting, self.cause, self.read_at = store, setting, None, None
        self.server = Server(setting["profile"], setting["workspace"], store.key)

    @classmethod
    def of(cls, store):
        setting = settings(store.project)
        return cls(store, setting) if setting is not None and setting["work_state"] == "postgresql" else None

    # The copy of the server records. A hook reads it, and each call without a server.

    def cache(self):
        try:
            found = json.loads((self.store.base / CACHE).read_bytes())
        except (OSError, ValueError):
            return None
        same = type(found) is dict and [found.get(key) for key in ("version", "workspace", "profile")] == [1, self.setting["workspace"], self.setting["profile"]]
        return found if same and type(found.get("rows")) is dict else None

    def keep(self, rows, revision):
        try:
            private(self.store.base)
            save(self.store.base / CACHE, encode(dict(version=1, workspace=self.setting["workspace"], profile=self.setting["profile"],
                                                      place=self.server.place, revision=revision, read_at=time.time(), rows=rows)))
        except OSError as error:        # the server holds the records, so a full disk ends no call
            print(f"work state: the local copy has no new state ({type(error).__name__})", file=sys.stderr, flush=True)

    def offline(self, fault=None):
        """The rows of the copy, with the reason why the server gives none."""
        found = self.cache()
        self.cause = "a hook asks no server" if fault is None else str(fault)
        self.read_at = found["read_at"] if found else None
        if fault is not None and str(fault) not in NAMED:
            NAMED.add(str(fault))
            print(f"work state: {fault}. This command reads " + (f"the copy of {age(self.read_at)} ago" if found else "no copy, because none exists")
                  + " and keeps each change in state.json", file=sys.stderr, flush=True)
        return found["rows"] if found else {}

    MINE = "workspace=%s AND member=session_user AND origin=%s AND NOT board"

    def revision(self, session):
        return session.one(f"SELECT coalesce(max(number), 0) FROM event WHERE {self.MINE}", [self.setting["workspace"], self.store.key])

    def rows(self, session):
        """The rows of the server. The copy gives them when no event came after it."""
        found, revision = self.cache(), self.revision(session)
        self.cause, self.read_at = None, time.time()
        if found and found["revision"] == revision and found.get("place") == self.server.place:
            os.utime(self.store.base / CACHE)
            return found["rows"], revision
        rows = {}
        for row in session.run(f"SELECT kind, id, body::text AS body FROM record WHERE {self.MINE}", [self.setting["workspace"], self.store.key]):
            rows.setdefault(row["kind"], {})[row["id"]] = json.loads(row["body"])
        self.keep(rows, revision)
        return rows, revision

    # Reads

    def waiting(self, local):
        """The entries of the local file. A record that an earlier program wrote into state.json is an entry without a base."""
        found = {kind: dict(entries) for kind, entries in local.get(WAITING, {}).items()}
        for kind, values in rows_of(local).items():
            for ident, value in values.items():
                found.setdefault(kind, {}).setdefault(ident, dict(base=None, body=value))
        return found

    def merged(self, local, rows, waiting):
        state = dict(self.store.empty(), **{key: value for key, value in local.items() if key != WAITING and key not in KINDS})
        for kind in KINDS:
            found = dict(rows.get(kind, {}))
            for ident, entry in waiting.get(kind, {}).items():
                found.pop(ident, None)
                if "body" in entry:
                    found[ident] = entry["body"]
            if found:
                ordered = {ident: found[ident] for ident in sorted(found)}
                state[kind] = list(ordered.values()) if kind in LISTS else ordered
        return json.loads(encode(state))        # the caller changes its own copy

    def read(self):
        local = self.store.read_file()
        if not asks_server():
            rows = self.offline()
        else:
            try:
                with self.server.session() as session:
                    rows, _ = self.rows(session)
            except fault_type() as fault:
                rows = self.offline(fault)
        return self.merged(local, rows, self.waiting(local))

    def mark(self):
        def stamp(path):
            try:
                info = os.stat(path)
                return info.st_ino, info.st_mtime_ns
            except FileNotFoundError:
                return None

        local = stamp(self.store.base / "state.json")
        if asks_server():
            try:
                with self.server.session() as session:
                    return local, self.revision(session)
            except fault_type():
                pass
        return local, stamp(self.store.base / CACHE)

    def history(self, kind=None, ident=None, limit=1000):
        """The changes of the records of this project, the newest first. limit None gives each one."""
        where, values = self.MINE + "".join(f" AND {name}=%s" for name, value in (("kind", kind), ("id", ident)) if value is not None), [
            self.setting["workspace"], self.store.key, *(value for value in (kind, ident) if value is not None)]
        with self.server.session() as session:
            total = session.one(f"SELECT count(*) FROM event WHERE {where}", values)
            rows = session.run(f"SELECT number, at, action, kind, id, digest FROM event WHERE {where} ORDER BY number DESC LIMIT %s", [*values, limit])
        return dict(kept=True, rows=[dict(row, at=row["at"].isoformat()) for row in rows], total=total)

    # Writes

    @contextmanager
    def transaction(self):
        """Give the state to the caller. Then store each change in the local file, send it, and remove the sent entries.

        The local file takes the change first, so a stop between two of these steps loses nothing: the next transaction sends it.
        work.lock covers a transaction that asks the server. state.lock covers the operations on the file only, so a hook never waits
        for the server behind another command."""
        store, online = self.store, asks_server()
        with store.lock("work.lock" if online else "state.lock"), self.source() as (session, rows):
            if online:
                store.remove_ended_claims()
            local = store.read_file()
            state = self.merged(local, rows, self.waiting(local))
            for key in STAGE_JOURNAL:
                state.setdefault(key, {})
            before = parts_of(state)
            yield state
            after = parts_of(state)
            changed = {place: after.get(place) for place in before.keys() | after.keys() if before.get(place) != after.get(place)}
            if changed:
                with store.lock() if online else nullcontext():
                    self.store_changes(rows, before, changed)
            if session is not None:
                self.send(session, rows)

    @contextmanager
    def source(self):
        """(connection with an open transaction and the lock of this project, rows of the server), or (None, rows of the copy)."""
        if not asks_server():
            yield None, self.offline()
            return
        entered, lost, fault_class = False, None, fault_type()
        try:
            with self.server.session() as session:
                session.begin()
                try:
                    rows, _ = self.rows(session)
                    entered = True
                    yield session, rows
                finally:
                    if session.broken is None and session.db.info.transaction_status.name != "IDLE":
                        with suppress(fault_class):
                            session.rollback()
        except fault_class as fault:
            if entered:
                raise
            lost = fault
        if lost is not None:
            yield None, self.offline(lost)

    def store_changes(self, rows, before, changed):
        """Write the changes into state.json. The caller holds state.lock."""
        remove_stopped_writes(self.store.base / "state.json")
        local = self.store.read_file()
        waiting = self.waiting(local)
        now = parts_of(self.merged(local, rows, waiting))
        other = sorted("/".join(place) for place in changed if now.get(place) != before.get(place))
        require(not other, "a hook changed the same record during this command: run the command again: " + ", ".join(other))
        for place, value in changed.items():
            if place[0] in KINDS:
                self.wait(waiting, rows, *place, value)
            elif value is None:
                now.pop(place, None)
            else:
                now[place] = value
        self.store.write_file(file_state(now, waiting))

    def wait(self, waiting, rows, kind, ident, body):
        """Add one changed record to the entries. base stays the digest of the server record that the first entry replaced."""
        earlier = waiting.get(kind, {}).get(ident)
        entry = dict(base=earlier["base"] if earlier else held_digest(rows, kind, ident),
                     **(dict(removed=True) if body is None else dict(body=json.loads(body))))
        if body is not None and (rules := private_rules(self.store.project, entry["body"])):
            entry["private"] = rules
        waiting.setdefault(kind, {})[ident] = entry

    def send(self, session, rows):
        """Write the entries in the open transaction. A fault leaves them in the local file, and the next transaction sends them."""
        waiting, sent, kept = self.waiting(self.store.read_file()), [], []
        if not waiting:
            return
        mine, fault_class = [self.setting["workspace"], self.store.key], fault_type()
        try:
            for kind, ident, entry in [(kind, ident, entry) for kind, entries in waiting.items() for ident, entry in entries.items()]:
                held = held_digest(rows, kind, ident)
                wanted = None if "private" in entry or "body" not in entry else digest(entry["body"])
                if held != wanted and held != entry["base"]:
                    kept.append((kind, ident, entry))
                    continue
                if held != wanted and wanted is None:
                    session.run(f"DELETE FROM record WHERE {self.MINE} AND kind=%s AND id=%s", [*mine, kind, ident])
                elif held != wanted and held is None:
                    session.run("INSERT INTO record(workspace, origin, kind, id, body, digest) VALUES (%s, %s, %s, %s, %s, %s)",
                                [*mine, kind, ident, encode(entry["body"]).decode(), wanted])
                elif held != wanted:
                    session.run(f"UPDATE record SET body=%s, digest=%s, changed_at=now() WHERE {self.MINE} AND kind=%s AND id=%s",
                                [encode(entry["body"]).decode(), wanted, *mine, kind, ident])
                sent.append((kind, ident, entry, wanted))
            revision = self.revision(session)
            session.run("COMMIT")
        except fault_class as fault:
            self.offline(fault)
            return
        with self.store.lock():
            local = self.store.read_file()
            waiting = self.waiting(local)
            for kind, ident, entry in kept:
                if waiting.get(kind, {}).get(ident) == entry:
                    waiting[kind][ident] = dict(entry, conflict=True)
            for kind, ident, entry, wanted in sent:
                rows.setdefault(kind, {}).pop(ident, None)
                if wanted is not None:
                    rows[kind][ident] = entry["body"]
                now = waiting.get(kind, {}).get(ident)
                if now == entry and "private" not in entry:
                    del waiting[kind][ident]
                elif now is not None:       # a private record, or a later change of a hook
                    waiting[kind][ident] = dict({key: value for key, value in now.items() if key != "conflict"}, base=wanted)
            present = file_state(parts_of(local), waiting)
            if digest(present) != digest(local):
                self.store.write_file(present)
        if sent:
            self.keep(rows, revision)

    def describe(self):
        """The form of the work state, the time of its records, and the entries of the local file."""
        self.read()
        waiting, count = self.waiting(self.store.read_file()), {"private": 0, "conflict": 0, "not_sent": 0}
        for entries in waiting.values():
            for entry in entries.values():
                count["private" if "private" in entry else "conflict" if entry.get("conflict") else "not_sent"] += 1
        return dict(form="postgresql", workspace=self.setting["workspace"], profile=self.setting["profile"], server=self.cause is None, reason=self.cause,
                    read_at=self.read_at, local_records=count,
                    conflicts=[f"{kind}/{ident}" for kind, entries in waiting.items() for ident, entry in entries.items() if entry.get("conflict")])


def age(moment):
    """The time since a moment, in the largest unit that gives a whole number above zero."""
    seconds = max(0, time.time() - moment)
    for size, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= size:
            return f"{seconds / size:.0f} {name}"
    return f"{seconds:.0f} seconds"


# The commands

def administer(profile):
    """A connection for a statement of one command."""
    from server_admin import session_for
    return session_for(server_profile(profile))


def install(args):
    from postgres_writer import form, quoted
    from server_admin import require_kind
    with administer(args.profile) as session:
        schema = session.profile["schema"]
        require(require_kind(session, "work"), "the database holds no kind: run kb/server_admin.py setup --kind work first")
        found = session.one("SELECT obj_description(to_regclass(%s), 'pg_class')", [f'"{schema}".workspace'])
        present = session.one("SELECT to_regclass(%s) IS NOT NULL", [f'"{schema}".workspace'])
        require(not present or found == LAYOUT, f"the schema {schema} holds a table workspace of another program or of another version")
        if args.save and not present:
            with session.transaction():
                session.run(form((ROOT / "harness/workspace.sql").read_text(encoding="utf-8"), quoted(schema)))
        return dict(status="present" if present else "saved" if args.save else "planned", profile=args.profile, schema=schema, layout=LAYOUT)


def member_session(profile, workspace):
    """A connection of a member. The owner of the tables and a superuser pass each row rule, so they are no member."""
    session = open_session(server_profile(profile), f"workspace {workspace}")
    try:
        if session.one("SELECT r.rolsuper OR pg_has_role(session_user, c.relowner, 'MEMBER') FROM pg_roles r, pg_class c "
                       "WHERE r.rolname=session_user AND c.oid=to_regclass('workspace')"):
            raise ValueError(f"the role of profile {profile} owns the tables, and the server applies no row rule to it: use the profile of a reader of setup")
        return session
    except BaseException:
        session.close()
        raise


def create(args):
    with closing(member_session(args.profile, args.workspace)) as session:
        present = session.run("SELECT id FROM workspace WHERE id=%s", [args.workspace])
        if args.save and not present:
            session.run("INSERT INTO workspace(id, title) VALUES (%s, %s)", [args.workspace, args.title])
        return dict(status="present" if present else "saved" if args.save else "planned", workspace=args.workspace, permissions=rights(session, args.workspace))


def rights(session, workspace):
    """{permission: its end or None} of the role of this connection now."""
    return {row["permission"]: row["ends"] and row["ends"].isoformat() for row in session.run(
        "SELECT permission, CASE WHEN bool_or(ends_at IS NULL) THEN NULL ELSE max(ends_at) END AS ends FROM member WHERE workspace=%s "
        "AND member=session_user AND starts_at <= now() AND (ends_at IS NULL OR ends_at > now()) GROUP BY permission ORDER BY permission", [workspace])}


def start(args, store):
    from project_catalog import write_project_file
    wanted = checked_settings(dict(version=1, workspace=args.workspace, profile=args.profile, work_state=args.work_state, share=args.share or []))
    with closing(member_session(args.profile, args.workspace)) as session:
        found = rights(session, args.workspace)
    require("read" in found, f"this role has no right read in the workspace {args.workspace}: its administrator gives it")
    before = settings(store.project)
    moved = (before or {}).get("work_state", "local") != wanted["work_state"]
    if wanted["work_state"] == "postgresql":
        require("contribute" in found, f"the work state needs the right contribute in the workspace {args.workspace}")
        held = {kind: len(rows) for kind, rows in rows_of(store.read_file()).items()}
        if moved and held:
            raise ValueError("state.json of this project holds work records, and no command moves them: "
                          + ", ".join(f"{kind} {count}" for kind, count in held.items()) + ". Use --work-state local, or start a new project")
    if args.save:
        write_project_file(settings_file(store.project), lambda: (None, wanted))
    return dict(status="saved" if args.save else "planned", file=".engineering-skills/workspace.json", settings=wanted, before=before, permissions=found)


def show(args, store):
    work, setting = store.work(), settings(store.project)
    return dict(settings=setting, work_state=dict(form="local", file=str(store.base / "state.json")) if work is None else work.describe())


def settle(args, store):
    """End a conflict: keep the record of the local file or the record of the server."""
    work = store.work()
    require(work is not None, "the work state of this project stands in the local file: it has no conflict")
    kind, _, ident = args.record.partition("/")
    with store.lock("work.lock"), work.source() as (session, rows), store.lock():
        require(session is not None, f"the server gives no record: {work.cause}")
        local = store.read_file()
        waiting = work.waiting(local)
        entry = waiting.get(kind, {}).get(ident)
        require(entry and entry.get("conflict"), f"{args.record} is no record with a conflict. The command show names each one")
        reply = dict(record=args.record, keep=args.keep, local=entry.get("body"), server=rows.get(kind, {}).get(ident), status="planned")
        if args.save:
            if args.keep == "server":
                del waiting[kind][ident]
            else:
                waiting[kind][ident] = dict({key: value for key, value in entry.items() if key != "conflict"}, base=held_digest(rows, kind, ident))
            store.write_file(file_state(parts_of(local), waiting))
            reply["status"] = "saved"
    if args.save:
        with store.transaction():
            pass
    return reply


def parser():
    main = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    names = main.add_subparsers(dest="action", required=True)

    def command(name, run, *options, project=False, save=True):
        part = names.add_parser(name)
        part.set_defaults(run=run, project=project)
        for option, more in options:
            part.add_argument(option, **more)
        if save:
            part.add_argument("--save", action="store_true")

    needed = dict(required=True)
    command("install", install, ("--profile", needed))
    command("create", create, ("--profile", needed), ("--workspace", needed), ("--title", {}))
    command("start", start, ("--profile", needed), ("--workspace", needed), ("--work-state", dict(choices=FORMS, default="local")),
            ("--share", dict(action="append", choices=TYPES)), project=True)
    command("show", show, project=True, save=False)
    command("settle", settle, ("record", {}), ("--keep", dict(choices=("local", "server"), required=True)), project=True)
    return main


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        reply = args.run(args, Store(project_root())) if args.project else args.run(args)
    except (OSError, ValueError, KeyError, fault_type()) as error:
        print(json.dumps(dict(error=str(error), cause=getattr(error, "cause", None)), ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(reply, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Persist display identity beside the DreamOn findings and their group receipts."""
from collections import Counter, defaultdict
import json
import uuid

from .dreamon_evidence import group_key
from .dreamon_levels import finding_name
from .state import digest, encode, unique_object


_SCHEMA = (
    """CREATE TABLE dreamon_identity_namespace(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), namespace TEXT NOT NULL)""",
    """CREATE TABLE task_identities(
        number INTEGER PRIMARY KEY, area TEXT NOT NULL, finding TEXT NOT NULL,
        object_hash TEXT NOT NULL UNIQUE, name TEXT, name_revision TEXT,
        UNIQUE(area,finding))""",
    """CREATE TABLE group_identities(
        number INTEGER PRIMARY KEY, area TEXT NOT NULL, object_hash TEXT NOT NULL UNIQUE,
        representative TEXT NOT NULL, revision TEXT NOT NULL, current INTEGER)""",
    "CREATE INDEX group_identities_area ON group_identities(area)",
    """CREATE TABLE group_identity_evidence(
        area TEXT NOT NULL, representative TEXT NOT NULL, revision TEXT NOT NULL,
        number INTEGER REFERENCES group_identities(number), name TEXT, membership_revision TEXT,
        cause_keys TEXT NOT NULL, PRIMARY KEY(area,representative,revision))""",
)


def _namespace(db):
    return db.execute("SELECT namespace FROM dreamon_identity_namespace WHERE singleton=1").fetchone()[0]


def _decoded(body, kind):
    try:
        value = json.loads(body, object_pairs_hook=unique_object)
    except (TypeError, ValueError, RecursionError):
        return kind()
    return value if isinstance(value, kind) else kind()


def save_task(db, area, finding, revision, row):
    """Keep the original finding key and update only the name when its evidence changes."""
    name = finding_name(row)
    db.execute("""INSERT INTO task_identities(area,finding,object_hash,name,name_revision) VALUES(?,?,?,?,?)
                  ON CONFLICT(area,finding) DO UPDATE SET name=excluded.name,name_revision=excluded.name_revision
                  WHERE name IS NOT excluded.name OR name_revision IS NOT excluded.name_revision""",
               (area, finding, digest([_namespace(db), "task", area, finding]), name, revision))


def _members(group, representative):
    members = group.get("members")
    if group.get("representative") != representative or not isinstance(members, list) or not all(
            isinstance(member, dict) and isinstance(member.get("finding"), str)
            and isinstance(member.get("revision"), str) for member in members):
        return ()
    pins = tuple(sorted((member["finding"], member["revision"]) for member in members))
    keys = {ident for ident, _ in pins}
    return pins if len(keys) == len(pins) and representative in keys else ()


def _new_group(db, area, representative, revision, current):
    return db.execute(
        "INSERT INTO group_identities(area,object_hash,representative,revision,current) VALUES(?,?,?,?,?)",
        (area, digest([_namespace(db), "group", area, representative, revision]),
         representative, revision, current)).lastrowid


def _store_group_evidence(db, area, key, pins, rows, number, causes):
    representative, revision = key
    sources = {ident: rows[ident] for ident, rev in pins if ident in rows and rows[ident].get("revision") == rev}
    name = finding_name(sources.get(representative, {}))
    membership_revision = digest([area, representative, pins]) if pins else None
    db.execute("""INSERT INTO group_identity_evidence VALUES(?,?,?,?,?,?,?)
                  ON CONFLICT(area,representative,revision) DO UPDATE SET
                    number=coalesce(group_identity_evidence.number,excluded.number),
                    name=coalesce(group_identity_evidence.name,excluded.name),
                    membership_revision=coalesce(group_identity_evidence.membership_revision,excluded.membership_revision),
                    cause_keys=CASE WHEN excluded.cause_keys='[]' THEN group_identity_evidence.cause_keys
                                    ELSE excluded.cause_keys END
                  WHERE (group_identity_evidence.number IS NULL AND excluded.number IS NOT NULL)
                     OR (group_identity_evidence.name IS NULL AND excluded.name IS NOT NULL)
                     OR (group_identity_evidence.membership_revision IS NULL AND excluded.membership_revision IS NOT NULL)
                     OR (excluded.cause_keys<>'[]' AND group_identity_evidence.cause_keys<>excluded.cause_keys)""",
               (area, representative, revision, number, name, membership_revision, encode(sorted(causes)).decode()))


def _recorded_causes(pins, rows):
    causes = set()
    for ident, revision in pins:
        row = rows.get(ident, {})
        if row.get("revision") == revision:
            try:
                causes.add(group_key(row))
            except (TypeError, ValueError, RecursionError):
                # The receipt still proves its member pins when old cause data cannot supply a key.
                continue
    return causes


def migrate(db):
    """Backfill metadata atomically at the existing database write entry point."""
    def installed():
        return db.execute("SELECT 1 FROM sqlite_master WHERE name='dreamon_identity_namespace'").fetchone()

    if installed():
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if installed():
            return
        for statement in _SCHEMA:
            db.execute(statement)
        db.execute("INSERT INTO dreamon_identity_namespace VALUES(1,?)", (uuid.uuid4().hex,))
        rows = defaultdict(dict)
        for area, ident, revision, body in db.execute("SELECT area,id,revision,body FROM work ORDER BY rowid"):
            if not isinstance(area, str) or not isinstance(ident, str):
                continue
            row = _decoded(body, dict)
            if row.get("id") != ident or row.get("revision") != revision:
                row = {}
            save_task(db, area, ident, revision, row)
            if row:
                rows[area][ident] = row
        for area, ident in db.execute(
                """SELECT DISTINCT d.area,d.id FROM damaged_work d
                   WHERE NOT EXISTS (SELECT 1 FROM task_identities t WHERE (t.area,t.finding)=(d.area,d.id))
                   ORDER BY d.area,d.id"""):
            if isinstance(area, str) and isinstance(ident, str):
                save_task(db, area, ident, None, {})

        # A legacy receipt has no consolidation generation. Reuse an identity only when
        # its saved representative or its complete member set identifies one earlier group.
        by_representative, by_members = defaultdict(set), defaultdict(set)
        for area, representative, revision, body in db.execute(
                "SELECT area,representative,revision,body FROM finding_groups ORDER BY rowid"):
            if any(not isinstance(value, str) for value in (area, representative, revision)):
                continue
            pins = _members(_decoded(body, dict), representative)
            membership = frozenset(ident for ident, _ in pins)
            candidates = (by_representative[area, representative] | by_members[area, membership]) if pins else set()
            number = next(iter(candidates)) if len(candidates) == 1 else _new_group(
                db, area, representative, revision, None)
            _store_group_evidence(db, area, (representative, revision), pins, rows[area], number,
                                  _recorded_causes(pins, rows[area]))
            db.execute("UPDATE group_identities SET representative=?,revision=? WHERE number=?",
                       (representative, revision, number))
            if pins:
                by_representative[area, representative].add(number)
                by_members[area, membership].add(number)


def save_groups(db, area, groups, rows, cause_keys, *, complete, unavailable=frozenset()):
    """Annotate the scheduler's partition using the previous saved membership evidence."""
    by_member, by_cause, previous = defaultdict(set), defaultdict(set), {}
    for number, body, causes in db.execute(
            """SELECT g.number,f.body,e.cause_keys FROM group_identities g
               JOIN finding_groups f USING(area,representative,revision)
               JOIN group_identity_evidence e USING(area,representative,revision)
               WHERE g.area=? AND g.current IS NOT 0""", (area,)):
        group = _decoded(body, dict)
        members = {ident for ident, _ in _members(group, group.get("representative"))}
        previous[number] = members
        for ident in members:
            by_member[ident].add(number)
        for cause in _decoded(causes, list):
            if isinstance(cause, str):
                by_cause[cause].add(number)

    snapshots = {}
    links = Counter()
    unresolved = {number for number, members in previous.items() if members & unavailable}
    for key, membership in groups.items():
        pins = _members(membership, key[0])
        candidates = set()
        causes = {cause_keys[ident] for ident, _ in pins}
        for ident, _ in pins:
            candidates.update(by_member[ident], by_cause[cause_keys[ident]])
        links.update(candidates)
        snapshots[key] = pins, causes, candidates

    observed = set()
    for (representative, revision), (pins, causes, candidates) in snapshots.items():
        known = db.execute("""SELECT number FROM group_identity_evidence
                              WHERE (area,representative,revision)=(?,?,?)""",
                           (area, representative, revision)).fetchone()
        number = known[0] if known else None
        candidate = next(iter(candidates)) if len(candidates) == 1 else None
        continuity = candidate is not None and links[candidate] == 1 and (complete and candidate not in unresolved or (
            bool(previous[candidate]) and previous[candidate] <= {ident for ident, _ in pins}))
        can_update = (complete and not candidates & unresolved or not candidates or
                      continuity and number in (None, candidate))
        if number is None and can_update:
            number = candidate if continuity else _new_group(db, area, representative, revision, True)
        _store_group_evidence(db, area, (representative, revision), pins, rows, number, causes)
        if number is not None and can_update:
            observed.add(number)
            db.execute("""UPDATE group_identities SET representative=?,revision=?,current=1 WHERE number=?
                          AND (representative<>? OR revision<>? OR current IS NOT 1)""",
                       (representative, revision, number, representative, revision))
    db.executemany("UPDATE group_identities SET current=NULL WHERE number=? AND current IS NOT NULL",
                   ((number,) for number in unresolved - observed))
    if complete:
        db.executemany("UPDATE group_identities SET current=0 WHERE number=?",
                       ((number,) for number in previous.keys() - observed - unresolved))

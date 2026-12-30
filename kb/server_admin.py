"""Prepare a database on the PostgreSQL server of a profile.

Command (one JSON object on stdout; each profile stands in the user file engineering-skills/postgresql.json):
  setup    show the SQL for the roles, the database, its extensions and its rights. With --save run it. The reply names each
           absent object only, so a repeated call continues an interrupted one

A database holds one kind of data: knowledge (collections) or work (operational data). The table kb_database in the schema of the
profile states the kind and the version. The reply of setup names the roles and the
database, because it is the SQL to read. No other reply names a host, a user or role, a database or a password.
kb/RESOURCES.md, item "Prepare the server", gives the procedure.
"""
import argparse
from contextlib import closing, contextmanager
import json
import sys

import collection_store as store
from collection_store import StoreFault

KINDS = ('knowledge', 'work')
VERSION = 1
MARK = 'kb_database'
EXTENSIONS = dict(knowledge=('fuzzystrmatch', 'vector'), work=())        # optional: a server without one of them works too
TABLE = """CREATE TABLE {0}.kb_database(one boolean PRIMARY KEY DEFAULT true CHECK (one), kind text NOT NULL CHECK (kind IN ('knowledge', 'work')),
  version integer NOT NULL, backup_at timestamptz)"""


def session_for(profile, **changes):
    """A connection that can write. A refused statement names the right that an administrator needs."""
    from postgres_store import WriteSession

    class AdminSession(WriteSession):
        def fault(self, error):
            if getattr(error, 'sqlstate', None) == '42501':
                return StoreFault('permission', f"the identity of profile {self.profile['name']} has no right for a statement of this command. setup needs a role that "
                                                'can create roles and databases')
            if getattr(error, 'sqlstate', None) == '55P03':
                return StoreFault('server', f"another setup holds the server for more than {self.lock_seconds:g} s; lock_seconds of profile {self.profile['name']} sets this time")
            return super().fault(error)

    return closing(AdminSession({**profile, **changes}, None))


@contextmanager
def complete_rights(session):
    """A GRANT or REVOKE that changes nothing is a fault. The server gives a warning only when the role cannot give or remove the right."""
    unchanged = []
    note = lambda notice: unchanged.append(notice.sqlstate) if notice.sqlstate in ('01006', '01007') else None
    session.run('SET client_min_messages=warning')
    session.db.add_notice_handler(note)
    try:
        yield
    finally:
        session.db.remove_notice_handler(note)
    if unchanged:
        raise StoreFault('permission', f"the identity of profile {session.profile['name']} cannot give or remove this right: the owner of the database or of the tables can")


def database_row(session):
    """dict(kind, version, backup_at) of the database, or None when it holds no table of this package.

    A database of an earlier program holds collections and states nothing: its version is None. kind is None without the right to read it."""
    from postgres_store import form, quoted
    schema = session.profile['schema']
    held = {row['name']: row['readable'] for row in session.run(
        "SELECT c.relname::text AS name, has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT') AS readable FROM pg_class c "
        'JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname IN (%s,%s)', [schema, MARK, 'kb_collection'])}
    if MARK in held:
        rows = session.run(form('SELECT kind,version,backup_at FROM {}.kb_database', quoted(schema))) if held[MARK] else []
        return rows[0] if rows else dict(kind=None, version=None, backup_at=None)
    return dict(kind='knowledge', version=None, backup_at=None) if 'kb_collection' in held else None


def require_kind(session, kind, known=True):
    """The row of the database. Another kind, or the version of a later program, gives a StoreFault. known False: an unreadable kind gives none."""
    row, name = database_row(session), session.profile['name']
    if row and row['kind'] is None:
        if not known:
            return row
        raise StoreFault('permission', f'the identity of profile {name} has no right to read the kind of the database')
    if row and row['kind'] != kind:
        raise StoreFault('schema', f"the database of profile {name} holds {row['kind']} data, and this command writes {kind} data: use a profile with another database")
    if row and (row['version'] or 0) > VERSION:
        raise StoreFault('schema', f"the database of profile {name} has the version {row['version']}, and this program knows {VERSION}: use the later program")
    return row


def mark_statements(schema, kind):
    from postgres_store import form, quoted
    from psycopg import sql
    return [form(TABLE, quoted(schema)), form('INSERT INTO {}.kb_database(kind, version) VALUES ({}, {})', quoted(schema), sql.Literal(kind), sql.Literal(VERSION))]


def shared_place(profiles):
    """The names of the server, the database and the schema that all profiles of one setup give."""
    place = {tuple(profile[name] for name in ('host', 'port', 'database', 'schema')) for profile in profiles}
    if len(place) != 1:
        raise StoreFault('profile', 'the profiles of --writer and --reader must name one host, port, database and schema')
    return place.pop()


def setup(args):
    from postgres_store import milliseconds
    if not args.save:
        return wanted_statements(args)
    admin = store.server_profile(args.profile, store.read_profiles())
    with session_for(admin) as session, session.unlimited():        # one setup at a time looks and creates: a role belongs to the complete server
        session.run(f"SET lock_timeout={milliseconds(admin['lock_seconds'])}")
        session.run("SELECT pg_advisory_lock(hashtextextended('engineering-skills setup', 0))")
        return wanted_statements(args)


def wanted_statements(args):
    """The statements that the server needs, in their order. With --save each one runs."""
    from postgres_store import form, quoted
    from psycopg import sql
    profiles = store.read_profiles()
    admin, writer = (store.server_profile(name, profiles) for name in (args.profile, args.writer))
    readers = [store.server_profile(name, profiles) for name in args.reader]
    host, port, database, schema = shared_place([writer, *readers])
    if (admin['host'], admin['port']) != (host, port):
        raise StoreFault('profile', 'the profile of --profile must name the host and the port of the other profiles')
    if admin['user'] in {profile['user'] for profile in (writer, *readers)}:
        raise StoreFault('profile', 'the administrator is another role than the writer and the readers')
    steps, there, row = [], {**admin, 'database': database}, None

    def step(profile, session, statement, further=None, **more):
        """Show a statement, and run it with --save. further: the end of the statement that holds a secret, so the reply leaves it out."""
        steps.append(dict(profile=profile['name'], database=profile['database'], sql=statement.as_string(None), **more))
        if args.save:
            with complete_rights(session):
                session.run(statement if further is None else statement + further)

    with session_for(admin) as session, session.unlimited():
        roles = {row['name'] for row in session.run('SELECT rolname::text AS name FROM pg_roles')}
        exists = bool(session.one('SELECT 1 FROM pg_database WHERE datname=%s', [database]))
        if exists:
            with session_for(there) as other:
                row = database_row(other)
                if row is None or row['kind'] is not None or writer['user'] not in roles:
                    require_kind(other, args.kind)
            if row and row['kind'] is None:         # an administrator without the rights of a superuser: the owner of the tables reads the kind
                with session_for(writer) as other:
                    row = require_kind(other, args.kind)
        for profile in (writer, *readers):
            if profile['user'] in roles:
                continue
            roles.add(profile['user'])
            text = form('CREATE ROLE {} LOGIN', quoted(profile['user']))
            secret = store.profile_password(profile)
            if secret is None:
                step(admin, session, text)
                continue
            coded = session.db.pgconn.encrypt_password(secret.encode(), profile['user'].encode(), b'scram-sha-256').decode()
            step(admin, session, text, form(' PASSWORD {}', sql.Literal(coded)), password_of_profile=profile['name'])
        if not exists:
            step(admin, session, form('CREATE DATABASE {}', quoted(database)))
        given = {(row['role'], row['privilege']) for row in session.run(
            "SELECT CASE a.grantee WHEN 0 THEN '' ELSE r.rolname::text END AS role, a.privilege_type AS privilege FROM pg_database d, "
            "aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a LEFT JOIN pg_roles r ON r.oid=a.grantee WHERE d.datname=%s", [database])}
        if ('', 'CONNECT') in given or not exists:
            step(admin, session, form('REVOKE CONNECT ON DATABASE {} FROM PUBLIC', quoted(database)))
        for profile, rights in ((writer, ('CONNECT', 'CREATE')), *((profile, ('CONNECT',)) for profile in readers)):
            absent = [right for right in rights if (profile['user'], right) not in given]
            if absent:
                step(admin, session, form('GRANT {} ON DATABASE {} TO {}', sql.SQL(', ').join(map(sql.SQL, absent)), quoted(database), quoted(profile['user'])))
        # A server lets a superuser alone install an extension without the mark trusted.
        offered = {row['name']: row['permitted'] for row in session.run(
            "SELECT e.name::text, v.trusted OR NOT v.superuser OR current_setting('is_superuser')='on' AS permitted FROM pg_available_extensions e "
            'JOIN pg_available_extension_versions v ON v.name=e.name AND v.version=e.default_version WHERE e.name=ANY(%s)', [list(EXTENSIONS[args.kind])])}
        available, installed = {name for name, permitted in offered.items() if permitted}, set()
    if exists or args.save:
        with session_for(there) as session:
            installed = {row['name'] for row in session.run('SELECT extname::text AS name FROM pg_extension')}
            for name in sorted(available - installed):
                step(there, session, form('CREATE EXTENSION {}', quoted(name)))
            present = bool(session.one('SELECT 1 FROM pg_namespace WHERE nspname=%s', [schema]))
            granted = {row['name'] for row in session.run(
                "SELECT r.rolname::text AS name FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, pg_roles r WHERE n.nspname=%s AND c.relname=%s "
                "AND r.rolname=ANY(%s) AND has_schema_privilege(r.oid, n.oid, 'USAGE') AND has_table_privilege(r.oid, c.oid, 'SELECT')",
                [schema, MARK, [profile['user'] for profile in readers]])}
    else:
        for name in sorted(available):
            step(there, None, form('CREATE EXTENSION {}', quoted(name)))
        present, granted = False, set()
    # The owner of the tables makes them, so the administrator needs no right of a superuser here.
    own = [] if present else [form('CREATE SCHEMA {}', quoted(schema))]
    own += mark_statements(schema, args.kind) if row is None or row['version'] is None else []
    for profile in readers:
        if profile['user'] not in granted:
            own += [form('GRANT USAGE ON SCHEMA {} TO {}', quoted(schema), quoted(profile['user'])),
                    form('GRANT SELECT ON {}.kb_database TO {}', quoted(schema), quoted(profile['user']))]
    if own and args.save:
        with session_for(writer) as session:
            session.run('BEGIN')
            for statement in own:
                step(writer, session, statement)
            session.run('COMMIT')
    else:
        for statement in own:
            step(writer, None, statement)
    return dict(status='complete' if args.save or not steps else 'planned', kind=args.kind, saved=args.save, statements=steps,
                extensions_not_available=sorted(set(EXTENSIONS[args.kind]) - offered.keys()), extensions_without_right=sorted(offered.keys() - available - installed))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    one = parser.add_subparsers(dest='action', required=True).add_parser('setup', help='make the roles, the database, its extensions and its rights')
    one.add_argument('--profile', required=True, metavar='NAME', help='profile of the administrator, with a present database of the server')
    one.add_argument('--kind', required=True, choices=KINDS, help='the one kind of data of the database')
    one.add_argument('--writer', required=True, metavar='NAME', help='profile of the role that owns the tables; it names the database and the schema')
    one.add_argument('--reader', action='append', default=[], metavar='NAME', help='profile of a role that can connect; repeatable')
    one.add_argument('--save', action='store_true', help='write; without it the command shows the plan only')
    try:
        print(json.dumps(setup(parser.parse_args(argv)), ensure_ascii=False, indent=2, default=str))
        return 0
    except StoreFault as fault:
        print(json.dumps(dict(error=str(fault), cause=fault.cause, **fault.more), ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

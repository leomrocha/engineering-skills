"""Administer the PostgreSQL server of a profile: set up a database, report its state, and make and restore a backup.

Commands (one JSON object on stdout; each profile stands in the user file engineering-skills/postgresql.json):
  setup    show the SQL for the roles, the database, its extensions and its rights. With --save run it. The reply names each
           absent object only, so a repeated call continues an interrupted one
  backup   write the schemas of the database into one archive file of pg_dump
  restore  read such an archive into a database without a collection. Without --save show the content of the archive only

A database holds one kind of data: knowledge (collections) or work (operational data). The table kb_database in the schema of the
profile states the kind and the version, and kb/resources.py storage check reports both. The reply of setup names the roles and the
database, because it is the SQL to read. No other reply names a host, a user or role, a database or a password.
kb/RESOURCES.md, item "Prepare the server", gives the procedure.
"""
import argparse
from contextlib import closing, contextmanager, suppress
import json
import os
from pathlib import Path
import re
import subprocess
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
    from postgres_writer import WriteSession

    class AdminSession(WriteSession):
        def fault(self, error):
            if getattr(error, 'sqlstate', None) == '42501':
                return StoreFault('permission', f"the identity of profile {self.profile['name']} has no right for a statement of this command. setup needs a role that "
                                                'can create roles and databases, and backup and restore need the owner of the tables')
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


# The kind and the version of a database

def database_row(session):
    """dict(kind, version, backup_at) of the database, or None when it holds no table of this package.

    A database of an earlier program holds collections and states nothing: its version is None. kind is None without the right to read it."""
    from postgres_writer import form, quoted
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
    from postgres_writer import form, quoted
    from psycopg import sql
    return [form(TABLE, quoted(schema)), form('INSERT INTO {}.kb_database(kind, version) VALUES ({}, {})', quoted(schema), sql.Literal(kind), sql.Literal(VERSION))]


def mark(session, kind):
    """State the kind in a database that does not state it, when the role can create tables in the schema. The caller holds a transaction or a lock."""
    row = require_kind(session, kind, known=False)
    if (row is None or row['version'] is None and row['kind']) and session.one("SELECT has_schema_privilege(%s, 'CREATE')", [session.profile['schema']]):
        for statement in mark_statements(session.profile['schema'], kind):
            session.run(statement)


# The rights on a collection

WRITE = ('SELECT', 'INSERT', 'UPDATE', 'DELETE')
TABLES = "SELECT c.relname::text AS name, c.oid::bigint AS number FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r'"
# The roles that have a right on each of the given tables: this is a right on the collection. A role with a right on some tables gets no right on a new one.
HELD = """
SELECT CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS role, a.privilege_type AS privilege
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace, aclexplode(c.relacl) a
WHERE n.nspname=%s AND c.relname=ANY(%s) AND a.grantee<>c.relowner AND a.privilege_type=ANY(%s) GROUP BY 1, 2 HAVING count(DISTINCT c.oid)=%s ORDER BY 1, 2"""


def collection_rights(session, records):
    """(tables of the schema, rights of the collection) before a change of its tables. records: the names of its record tables."""
    names = sorted(records)
    return {row['number'] for row in session.run(TABLES, [session.schema])}, session.run(HELD, [session.schema, names, list(WRITE), len(names)])


def carry_rights(session, before, private):
    """Give the tables that a change made the rights of the collection. private: the tables that a reader does not read. True: the change made a table."""
    from postgres_writer import form, quoted
    from psycopg import sql
    present, rights = before
    writers = {row['role'] for row in rights if row['privilege'] == 'UPDATE'}
    made = [table['name'] for table in session.run(TABLES, [session.schema]) if table['number'] not in present]
    for name in made:
        for row in rights:
            if name not in private or row['role'] in writers:
                session.run(form('GRANT {} ON {}.{} TO {}', sql.SQL(row['privilege']), quoted(session.schema), quoted(name), sql.SQL(row['role'])))
    return bool(made)


def absent_parts(session, wanted):
    """The tables and columns of a layer that the server does not hold. wanted: {table: names of its columns}."""
    held = {(row['name'], row['field']) for row in session.run(
        'SELECT c.relname::text AS name, a.attname::text AS field FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid '
        'WHERE n.nspname=%s AND c.relname=ANY(%s) AND a.attnum>0 AND NOT a.attisdropped', [session.schema, sorted(wanted)])}
    return sorted(f'{table}.{column}' for table, columns in wanted.items() for column in columns if (table, column) not in held)


def give_write(session, role):
    """The right to change the records of the collection of the session, beside the right to read. The owner alone changes its tables."""
    from postgres_writer import form, quoted
    from psycopg import sql
    lists = quoted(session.profile['schema'])
    protect_list(session)
    session.run(form('GRANT {} ON ALL TABLES IN SCHEMA {} TO {}', sql.SQL(', '.join(WRITE)), quoted(session.schema), quoted(role)))
    session.run(form('GRANT UPDATE (revision) ON {}.kb_collection TO {}', lists, quoted(role)))
    session.run(form('GRANT SELECT ON {}.kb_copy TO {}', lists, quoted(role)))


# A writer changes the revision of its collections only. Each other right on the list stays as GRANT gives it.
LIST_RULES = """
CREATE POLICY kb_visible ON {0}.kb_collection FOR SELECT USING (true);
CREATE POLICY kb_insert ON {0}.kb_collection FOR INSERT WITH CHECK (true);
CREATE POLICY kb_delete ON {0}.kb_collection FOR DELETE USING (true);
ALTER TABLE {0}.kb_collection ENABLE ROW LEVEL SECURITY;"""
LIST_WRITER = """
CREATE POLICY kb_update ON {0}.kb_collection FOR UPDATE USING (EXISTS (SELECT 1 FROM pg_catalog.pg_namespace n LEFT JOIN pg_catalog.pg_class c
  ON c.relnamespace = n.oid AND c.relname = 'kb_state' WHERE n.nspname = kb_collection.schema_name
  AND (pg_has_role(n.nspowner, 'USAGE') OR has_table_privilege(c.oid, 'UPDATE'))));"""


def protect_list(session):
    """Write the row rules of kb_collection when they are absent. A list with row rules of its administrator gets the rule for writers only."""
    from postgres_writer import form, quoted
    schema = session.profile['schema']
    held, = session.run("SELECT c.relrowsecurity AS ruled, EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid=c.oid AND p.polname='kb_update') AS writer FROM pg_class c "
                        "JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname='kb_collection'", [schema])
    for absent, text in ((not held['writer'], LIST_WRITER), (not held['ruled'], LIST_RULES)):
        if absent:
            session.run(form(text, quoted(schema)))


def take_rights(session, role, schemas):
    """Remove each right of a role on the copies of a collection. True when the role still reads one: through PUBLIC or another role."""
    from postgres_writer import form, quoted
    from psycopg import sql
    lists = quoted(session.profile['schema'])
    for name in schemas:
        session.run(form('REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}', quoted(name), quoted(role)))
        session.run(form('REVOKE ALL ON SCHEMA {} FROM {}', quoted(name), quoted(role)))

    def holds(table, privilege, chosen=None):
        """True when the role has a right on a table of a listed collection, or of the chosen schemas."""
        return session.one(form(
            'SELECT EXISTS (SELECT 1 FROM (SELECT schema_name FROM {0}.kb_copy UNION SELECT schema_name FROM {0}.kb_collection) k JOIN pg_namespace n ON n.nspname=k.schema_name '
            "JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=%s WHERE (%s::text[] IS NULL OR k.schema_name=ANY(%s::text[])) AND has_schema_privilege(%s, n.oid, 'USAGE') "
            'AND has_table_privilege(%s, c.oid, %s))', lists), [table, chosen, chosen, role, role, privilege])

    # The lists serve each collection: a right on them ends with the last collection that needs it.
    for right, name, table, needed in (('UPDATE', 'kb_collection', 'kb_state', 'UPDATE'), ('ALL', 'kb_copy', 'kb_refused', 'SELECT'), ('ALL', 'kb_collection', 'source_statement', 'SELECT')):
        if not holds(table, needed):
            session.run(form('REVOKE {} ON {}.{} FROM {}', sql.SQL(right), lists, quoted(name), quoted(role)))
    return holds('source_statement', 'SELECT', schemas)


# Setup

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
    from postgres_writer import form, quoted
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


# The report of storage check

FACTS = """
SELECT current_setting('server_version') AS server_version, pg_database_size(current_database()) AS size_bytes,
  current_setting('max_connections')::integer AS most, d.datconnlimit AS database_most, r.rolconnlimit AS role_most,
  (SELECT sum(numbackends)::integer FROM pg_stat_database) AS server_open, (SELECT numbackends FROM pg_stat_database WHERE datid=d.oid) AS database_open,
  r.rolsuper AS superuser, r.rolcreaterole AS create_role, r.rolcreatedb AS create_database,
  has_database_privilege(d.oid, 'CREATE') AS create_schema, has_database_privilege(d.oid, 'TEMP') AS temporary_tables,
  EXISTS (SELECT 1 FROM aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE a.grantee=0 AND a.privilege_type='CONNECT') AS public_connect
FROM pg_database d, pg_roles r WHERE d.datname=current_database() AND r.rolname=current_user"""
CONNECTED = """SELECT rolname::text AS name FROM pg_roles WHERE rolcanlogin AND NOT rolsuper AND has_database_privilege(oid, current_database(), 'CONNECT')"""
# One row for each login role that can read a collection. A superuser reads each table, so the list leaves it out.
READERS = """
SELECT n.nspname::text AS schema_name, r.rolname::text AS name, pg_has_role(r.oid, n.nspowner, 'USAGE') OR
  coalesce(has_table_privilege(r.oid, s.oid, 'UPDATE') AND has_table_privilege(r.oid, c.oid, 'INSERT'), false) AS writes
FROM pg_namespace n JOIN pg_class c ON c.relnamespace=n.oid AND c.relname='source_statement'
LEFT JOIN pg_class s ON s.relnamespace=n.oid AND s.relname='kb_state', pg_roles r
WHERE n.nspname=ANY(%s) AND r.rolcanlogin AND NOT r.rolsuper AND has_schema_privilege(r.oid, n.oid, 'USAGE') AND has_table_privilege(r.oid, c.oid, 'SELECT')"""
SIZES = """SELECT n.nspname::text AS schema_name, sum(pg_total_relation_size(c.oid))::bigint AS size_bytes FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname=ANY(%s) AND c.relkind IN ('r', 'm') GROUP BY 1"""


def server_report(name, profiles):
    """The state of the database of one profile. A fault gives its cause, and no text names a role: profiles stand for their roles."""
    try:
        import postgres_store
        profile = store.server_profile(name, profiles)
        with closing(postgres_store.Session(dict(profile))) as session:
            return dict(profile=name, cause=None, **server_state(session, profiles))
    except StoreFault as fault:
        return dict(profile=name, cause=fault.cause, reason=str(fault))


def server_state(session, profiles):
    from postgres_store import collection_rows
    from postgres_writer import form, quoted
    facts, row, schema = session.run(FACTS)[0], database_row(session), session.profile['schema']
    place = lambda profile: [profile[field] for field in ('host', 'port', 'database')]
    named = {name: profile['user'] for name, profile in profiles.items() if isinstance(profile, dict) and place(profile) == place(session.profile)}
    profiles_of = lambda roles: dict(profiles=sorted(name for name, role in named.items() if role in roles), others=len(set(roles) - set(named.values())))
    one = lambda query, values=None: next(iter((session.run(query, values) or [{}])[0].values()), None)
    readable = lambda place, table: bool(one(
        "SELECT has_schema_privilege(n.oid, 'USAGE') AND has_table_privilege(c.oid, 'SELECT') FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        'WHERE n.nspname=%s AND c.relname=%s', [place, table]))
    collections = []
    if readable(schema, 'kb_collection'):
        listed = collection_rows(session)
        schemas = [item['schema_name'] for item in listed]
        rights, sizes = session.run(READERS, [schemas]), {item['schema_name']: item['size_bytes'] for item in session.run(SIZES, [schemas])}
        for item in listed:
            place_of = item['schema_name']
            layer = one(form("SELECT content FROM {}.kb_origin WHERE kind='pragma' AND name='user_version'", quoted(place_of))) if readable(place_of, 'kb_origin') else None
            collections.append(dict(collection=item['collection_id'], revision=item['revision'], layer_version=None if layer is None else int(layer), size_bytes=sizes.get(place_of),
                                    readers=profiles_of([right['name'] for right in rights if right['schema_name'] == place_of]),
                                    writers=profiles_of([right['name'] for right in rights if right['schema_name'] == place_of and right['writes']])))
    installed = {item['name']: item for item in session.run('SELECT name::text, default_version AS available, installed_version AS installed FROM pg_available_extensions '
                                                            'WHERE name=ANY(%s)', [sorted({name for names in EXTENSIONS.values() for name in names})])}
    limits = [value for value in (facts['most'], facts['database_most'], facts['role_most']) if value >= 0]
    return dict(server_version=facts['server_version'], database=dict(kind=row and row['kind'], version=row and row['version'], program_version=VERSION, size_bytes=facts['size_bytes'],
                                                                      last_backup=row and row['backup_at'] and row['backup_at'].isoformat()),
                extensions={name: dict(installed=installed[name]['installed'], available=installed[name]['available']) if name in installed else dict(installed=None, available=None)
                            for name in EXTENSIONS['knowledge']},
                connections=dict(database_open=facts['database_open'], server_open=facts['server_open'], limit=min(limits)),
                rights={name: facts[name] for name in ('superuser', 'create_role', 'create_database', 'create_schema', 'temporary_tables')},
                roles=dict(public_connect=facts['public_connect'], **profiles_of([item['name'] for item in session.run(CONNECTED)])), collections=collections)


# Backup and restore

def program(profile, name):
    return list(profile.get('programs', {}).get(name, [name]))


def run_program(profile, name, *arguments, **streams):
    """Run pg_dump or pg_restore. The variables of libpq give the connection, so no argument holds the password."""
    certificate, password = profile.get('sslrootcert'), store.profile_password(profile)
    if certificate not in (None, 'system'):
        certificate = str(store.profiles_file().parent / Path(certificate).expanduser())
    values = dict(PGHOST=profile['host'], PGPORT=str(profile['port']), PGDATABASE=profile['database'], PGUSER=profile['user'], PGPASSWORD=password, PGSSLMODE=profile['sslmode'],
                  PGSSLROOTCERT=certificate, PGGSSENCMODE='disable', PGAPPNAME='engineering-skills')
    environment = {key: value for key, value in os.environ.items() if not key.startswith('PG')}
    environment.update({key: value for key, value in values.items() if value is not None})
    try:
        done = subprocess.run([*program(profile, name), *arguments], env=environment, stderr=subprocess.PIPE, **{'stdin': subprocess.DEVNULL, 'stdout': subprocess.PIPE, **streams})
    except OSError:
        raise StoreFault('profile', f"this computer starts no program {name}: name it in the field programs of profile {profile['name']}") from None
    if done.returncode:
        error = done.stderr.decode(errors='replace')
        fault = StoreFault('permission' if 'permission denied' in error else 'server', f'{name} ended with exit code {done.returncode}')
        fault.more['detail'] = [re.sub(r'"[^"]*"', '"..."', line) for line in error.splitlines() if line.strip()]
        absent = sorted(set(re.findall(r'role "([^"]+)" does not exist', error)))
        if absent:
            fault.more['absent_roles'] = absent         # the owner of the archive needs these names: setup makes the roles
        raise fault
    return done.stdout


def fitting_program(session, name):
    """The version of the program. An earlier major version than the one of the server gives a StoreFault."""
    found = re.search(rb'\) (\d+)(\S*)', run_program(session.profile, name, '--version'))
    server = session.one('SHOW server_version')
    if found is None or int(found[1]) < int(re.match(r'\d+', server)[0]):
        raise StoreFault('profile', f"{name} has the version {(found[1] + found[2]).decode() if found else 'unknown'}, and the server {server}: name a program of the server version "
                                    f"in the field programs of profile {session.profile['name']}")
    return (found[1] + found[2]).decode()


def without_records(session, collections):
    """The collections of the list whose schema the database does not hold."""
    held = {row['name'] for row in session.run('SELECT nspname::text AS name FROM pg_namespace WHERE nspname=ANY(%s)', [[item['schema_name'] for item in collections]])}
    return [item['collection_id'] for item in collections if item['schema_name'] not in held]


def archived(profile, archive, table):
    """The rows of one list of the schema of the profile in an archive, without a connection."""
    with archive.open('rb') as source:
        text = run_program(profile, 'pg_restore', '--data-only', '--schema=' + profile['schema'], '--table=' + table, '--file=-', stdin=source).decode()
    found = re.search(r'^COPY .*?\((.*?)\) FROM stdin;\n(.*?)^\\\.$', text, re.M | re.S)
    return [dict(zip(found[1].split(', '), line.split('\t'))) for line in found[2].splitlines()] if found else []


def backup(args):
    from postgres_store import collection_rows
    from postgres_writer import form, quoted
    profile, target = store.server_profile(args.profile, store.read_profiles()), args.to.absolute()
    if target.exists() or not target.parent.is_dir():
        raise StoreFault('absent' if not target.parent.is_dir() else 'writer', f"{target.name}: {'the folder is absent' if not target.parent.is_dir() else 'the file exists, and no backup replaces it'}")
    part = target.with_name(target.name + '.part')
    with session_for(profile) as session, session.unlimited():
        version, row = fitting_program(session, 'pg_dump'), database_row(session)
        if row is None:
            raise StoreFault('absent', f'the database of profile {args.profile} holds no table of this package')
        require_kind(session, row['kind'])
        if row['version'] is None:
            session.run('BEGIN')
            mark(session, row['kind'])
            session.run('COMMIT')
        # One snapshot gives the archive and the revisions of this reply.
        session.run('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        session.run('SET LOCAL idle_in_transaction_session_timeout=0')
        schema, made = profile['schema'], session.one('SELECT now()')
        tables = {name['name'] for name in session.run("SELECT relname::text AS name FROM pg_class WHERE relnamespace=(SELECT oid FROM pg_namespace WHERE nspname=%s)", [schema])}
        collections = collection_rows(session) if 'kb_collection' in tables else []
        # kb_copy names the copies of this program, and kb_collection also a collection that another program loaded.
        schemas = {schema, *(item['schema_name'] for item in collections)}
        schemas |= {item['name'] for item in session.run(form('SELECT schema_name AS name FROM {}.kb_copy', quoted(schema)))} if 'kb_copy' in tables else set()
        absent = without_records(session, collections)
        limit = [f"--lock-wait-timeout={int(profile['lock_seconds'] * 1000)}"] if profile['lock_seconds'] else []
        try:
            handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise StoreFault('writer', f'{part.name} exists: another backup writes it now, or an interrupted backup left it. Remove it when no backup runs') from None
        try:
            with os.fdopen(handle, 'wb') as output:
                run_program(profile, 'pg_dump', '--format=custom', '--no-password', '--snapshot=' + session.one('SELECT pg_export_snapshot()'), *limit,
                            *('--schema="' + name.replace('"', '""') + '"' for name in sorted(schemas)), stdout=output)
                os.fsync(output.fileno())
            if [item['kind'] for item in archived(profile, part, MARK)] != [row['kind']]:
                raise StoreFault('server', 'pg_restore does not find the kind of the database in the new archive')
            os.link(part, target)       # refuses a file that another program made during the backup
        except FileExistsError:
            raise StoreFault('writer', f'{target.name}: another program made the file during the backup') from None
        finally:
            part.unlink(missing_ok=True)
        session.run('COMMIT')
        session.run(form('UPDATE {}.kb_database SET backup_at=%s', quoted(schema)), [made])
    return dict(status='complete', kind=row['kind'], file=str(target), bytes=target.stat().st_size, made_at=made.isoformat(), program_version=version,
                collections=[dict(collection=item['collection_id'], revision=item['revision']) for item in collections], without_records=absent)


def restore(args):
    from postgres_store import collection_rows
    from postgres_writer import form, quoted
    profile, source = store.server_profile(args.profile, store.read_profiles()), args.source.absolute()
    if not source.is_file():
        raise StoreFault('absent', f'{source.name}: no regular file')
    with session_for(profile) as session, session.unlimited():
        version, schema = fitting_program(session, 'pg_restore'), profile['schema']
        held = archived(profile, source, MARK)
        if not held:
            raise StoreFault('absent', f'{source.name} holds no database of this package in the schema of profile {args.profile}')
        kind, layout = held[0]['kind'], int(held[0]['version'])
        if layout > VERSION:
            raise StoreFault('schema', f'{source.name} has the version {layout}, and this program knows {VERSION}: use the later program')
        row = require_kind(session, kind)
        if session.run('SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind=%s AND c.relname<>%s', [schema, 'r', MARK]):
            raise StoreFault('writer', f'the database of profile {args.profile} holds tables already: restore takes a new database of the command setup')
        wanted = {item['collection_id']: item['revision'] for item in archived(profile, source, 'kb_collection')}
        reply = dict(status='planned', kind=kind, version=layout, saved=args.save, program_version=version, collections=[
            dict(collection=name, revision=revision) for name, revision in sorted(wanted.items())])
        if not args.save:
            return reply
        # The archive holds this schema with its kind. DROP SCHEMA refuses a schema with another object.
        session.run('BEGIN')
        session.run(form('DROP TABLE IF EXISTS {}.kb_database', quoted(schema)))
        session.run(form('DROP SCHEMA IF EXISTS {}', quoted(schema)))
        session.run('COMMIT')
        try:
            with source.open('rb') as archive:
                run_program(profile, 'pg_restore', '--single-transaction', '--exit-on-error', '--no-owner', '--no-password',
                            "--dbname=dbname='" + re.sub(r"(['\\])", r'\\\1', profile['database']) + "'", stdin=archive)
        except BaseException:
            if row is not None:
                with suppress(StoreFault):
                    session.run('BEGIN')
                    session.run(form('CREATE SCHEMA {}', quoted(schema)))
                    for statement in mark_statements(schema, kind):
                        session.run(statement)
                    session.run('COMMIT')
            raise
        session.run('ANALYZE')
        listed = collection_rows(session) if wanted else []
        found = {item['collection_id']: item['revision'] for item in listed}
        if found != wanted or require_kind(session, kind)['version'] != layout:
            raise StoreFault('server', 'the restored database differs from the lists of the archive')
        return dict(reply, status='complete', without_records=without_records(session, listed))


def command_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='action', required=True)
    save = dict(action='store_true', help='write; without it the command shows the plan only')
    one = commands.add_parser('setup', help='make the roles, the database, its extensions and its rights')
    one.add_argument('--profile', required=True, metavar='NAME', help='profile of the administrator, with a present database of the server')
    one.add_argument('--kind', required=True, choices=KINDS, help='the one kind of data of the database')
    one.add_argument('--writer', required=True, metavar='NAME', help='profile of the role that owns the tables; it names the database and the schema')
    one.add_argument('--reader', action='append', default=[], metavar='NAME', help='profile of a role that can connect; repeatable')
    one.add_argument('--save', **save)
    one = commands.add_parser('backup', help='write the database into an archive of pg_dump')
    one.add_argument('--profile', required=True, metavar='NAME', help='profile of the owner of the tables')
    one.add_argument('--to', required=True, type=Path, metavar='FILE', help='new file')
    one = commands.add_parser('restore', help='read an archive into a database without a collection')
    one.add_argument('--profile', required=True, metavar='NAME', help='profile of the owner of the tables in the new database')
    one.add_argument('--from', dest='source', required=True, type=Path, metavar='FILE')
    one.add_argument('--save', **save)
    return parser


def main(argv=None):
    from collection_load import answer
    return answer(lambda args: (dict(setup=setup, backup=backup, restore=restore)[args.action](args), 0), command_parser().parse_args(argv))


if __name__ == '__main__':
    sys.exit(main())

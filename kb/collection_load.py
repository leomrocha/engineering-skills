"""Load a SQLite knowledge base into PostgreSQL, change the writer of the collection, and write into the present writer.

Commands (one JSON object on stdout; --kb ALIAS names the collection):
  stage            copy one consistent state of the file in batches. A repeated call continues, and writes changed batches only
  compare          compare each record and a set of searches of the file and of the server
  switch           --to postgresql: make the server the writer. --to sqlite --file FILE: make an exported file the writer
  export --to FILE write the complete present state of the server into one SQLite file, in one transaction on this file
  refresh          bring the offline copy of the project to the present state, in one transaction on this file: the rows that changed on
                   the server since the revision of this file (kb_change).
                   The earlier content answers until the new content is verified
  settle           read the receipts of the writes without an answer, and close the ones with a known result
  create           make an empty collection of the present layer on the server
  rights           give and remove the rights of roles: read, offline copy, write
  load FILE        load ontology records, one savepoint for each record (as kb/ontology.py load --per-record)
  withdraw FILE    as kb/ontology.py withdraw
  correct-literal FILE   as kb/ontology.py correct-literal
  sources          as kb/load_sources.py: the domain, the sources and the passages of a folder OUT of kb/extract.py
  vectors          take the stored vectors of a file of kb/vector_index.py. No model runs
  status           writer, generation, revision, staged copy and refused records

stage, switch, create, rights, refresh and vectors show the plan and write nothing without --save. Exit 0: complete. Exit 1: complete, with
refused, waiting or different records, or with an open write (settle). Exit 2: a fault, with {"error", "cause"} on stderr, and
with "operation_id" and "state" (open or not_started) when a write command got no answer. No text names a host, a user or
role, a database or a password: readers names profiles of the user file. kb/RESOURCES.md, section "Choose the storage of a
project", describes the tables and the files.
"""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import uuid

import collection_store as store
import one_database
import server_admin
from collection_store import StoreFault, file_sha256
from resource_store import end_stopped_write
import storage_state

SIDE_FILES = ('kb.json', 'checks.json', 'sources.jsonl')
BATCH_ROWS = 20_000
PRIVATE = {'private_record', 'private_reference'}


class Target:
    """The collection of one command: its alias, file, route and server profile."""

    def __init__(self, args):
        from mcp_catalog import catalog_metadata, launch_paths
        from resources import current_project
        if not store.ALIAS.fullmatch(args.kb):
            raise ValueError('invalid KB alias: ' + args.kb)
        self.kb, self.project = args.kb, current_project()
        self.storage = store.Storage(self.project, report=True)
        config, data_root = launch_paths(args.config, args.data_root)
        paths = catalog_metadata(config, data_root, project=self.project, compact=True, storage=self.storage)[1]
        self.route = self.storage.routes.get(self.kb) or store.Route(self.kb, source='no catalogue')
        if self.route.fault is not None and not args.profile:
            raise self.route.fault
        self.catalogue_file, self.profile_name = paths.get(self.kb), args.profile or self.route.profile
        self.collection = args.collection or self.route.collection

    def profile(self):
        if self.profile_name is None:
            raise StoreFault('profile', f'no setting names a server for {self.kb}: give --profile NAME')
        return store.server_profile(self.profile_name, self.storage.profiles)

    def lock_seconds(self):
        """The key lock_seconds of the profile, or None without a valid profile."""
        try:
            return self.profile()['lock_seconds']
        except StoreFault:
            return None

    def file(self, given=None):
        path = Path(given) if given else self.catalogue_file
        if path is None:
            raise StoreFault('absent', f'the catalogue holds no file for {self.kb}: give --from FILE')
        path = path.absolute()
        if not path.is_file() or path.is_symlink():
            raise StoreFault('absent', f'{path.name}: no regular file')
        if store.is_sample(path, self.storage.samples):
            raise StoreFault('sample', f'{path.name} is a sample file: only a complete file gives a collection')
        return path.resolve()


# The state on the server

@contextmanager
def session_of(target):
    """The session of a command. Its end records a denial of the identity, and the end of a denial, as a read of the knowledge server does."""
    from postgres_writer import WriteSession
    profile, fault = target.profile(), None
    try:
        session = WriteSession(profile, target.collection)
    except StoreFault as refused:
        storage_state.ProfileState(profile).denied(target.collection, refused.cause)
        raise
    try:
        server_admin.require_kind(session, 'knowledge', known=False)
        yield session
    except StoreFault as error:
        fault = error
        raise
    finally:
        session.close()
        if fault is None or fault.cause != 'outage':
            note_access(target, profile, fault is not None and fault.cause == 'permission')


def note_access(target, profile, refused):
    """Record the present answer to a reader after a refused statement, and after a command of an identity with a recorded denial.

    The opening of a reader decides: an identity without the right to write or to keep a copy can still read."""
    state = storage_state.ProfileState(profile)
    if not refused and not state.denial(target.collection):
        return
    try:
        server = store.connect_collection(profile, target.collection)
    except StoreFault as fault:
        state.denied(target.collection, 'permission' if refused and fault.cause == 'outage' else fault.cause)
        return
    server.close()
    state.answered(target.collection, server.identity, server.revision, ends=False, denied=server.denied)


def qualified(session, name):
    from postgres_writer import form, quoted
    return form('{}.{}', quoted(session.profile['schema']), quoted(name))


def present(session, name, schema=None):
    return bool(session.one('SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname=%s',
                            [schema or session.profile['schema'], name]))


def prepare(session):
    """Create the schema of the profile and its two lists when they are absent. One process at a time looks and creates."""
    from postgres_writer import form, quoted
    schema = session.profile['schema']
    session.run('SELECT pg_advisory_lock(hashtextextended(%s, 0))', [f'prepare {schema}'])
    if not session.one('SELECT 1 FROM pg_namespace WHERE nspname=%s', [schema]):
        session.run(form('CREATE SCHEMA {}', quoted(schema)))
    for name, columns in (('kb_collection', 'collection_id text PRIMARY KEY, schema_name text NOT NULL, revision text NOT NULL, title text'),
                          ('kb_copy', 'schema_name text PRIMARY KEY, collection_id text NOT NULL, state text NOT NULL')):
        if not present(session, name):
            session.run(form('CREATE TABLE {} (' + columns + ')', qualified(session, name)))
    server_admin.mark(session, 'knowledge')
    session.run('SELECT pg_advisory_unlock(hashtextextended(%s, 0))', [f'prepare {schema}'])


def copies(session):
    """The copies of the collection on the server: schema, state, writer, generation and revision. The newest one stands last."""
    from postgres_writer import form, quoted
    if not present(session, 'kb_copy'):
        rows = []
    else:
        rows = session.run(form('SELECT schema_name,state FROM {} WHERE collection_id=%s', qualified(session, 'kb_copy')), [session.collection])
    for row in rows:
        row.update((session.run(form('SELECT writer,generation,revision FROM {}.kb_state', quoted(row['schema_name']))) or [{}])[0])
    return sorted(rows, key=lambda row: int(row['schema_name'].rpartition('_')[2]))


def active_copy(session):
    """The active copy, or None. A collection of another program has no state of a writer: a write to it is refused."""
    from postgres_writer import form
    row = next((row for row in copies(session) if row['state'] == 'active'), None)
    if row is None and present(session, 'kb_collection') and session.run(
            form('SELECT 1 FROM {} WHERE collection_id=%s', qualified(session, 'kb_collection')), [session.collection]):
        raise StoreFault('schema', f'another program wrote the collection {session.collection}: it has no table kb_state, so no command of this package writes it')
    return row


def staged_copy(session):
    return next((row for row in copies(session) if row['state'] == 'staged'), None)


def new_schema(session, state):
    """An empty schema for a copy of the collection, inside the transaction of the caller."""
    from postgres_search import schema_text
    from postgres_writer import FUNCTIONS, STATE_TABLES, form, quoted, short
    from psycopg import sql
    base = 'kb_' + short(session.collection)
    rows = session.run("SELECT nspname::text AS name FROM pg_namespace WHERE left(nspname, 16)=%s", [base + '_'])
    schema = f"{base}_{max([int(row['name'][16:]) for row in rows if row['name'][16:].isdigit()], default=0) + 1}"
    session.run(form('CREATE SCHEMA {}', quoted(schema)))
    session.run(form(STATE_TABLES, quoted(schema)))
    session.run(form(FUNCTIONS, quoted(schema)))
    session.run(form(schema_text(), quoted(schema), sql.Literal(schema)))
    session.run(form('INSERT INTO {} VALUES(%s,%s,%s)', qualified(session, 'kb_copy')), [schema, session.collection, state])
    session.enter(schema)
    return schema


def last_generation(session):
    return max((row.get('generation') or 0 for row in copies(session)), default=0)


def refused_count(session):
    return session.one('SELECT count(*) FROM kb_refused')


# Stage

@contextmanager
def open_source(path, lock_seconds=None):
    """One read transaction of a file. The connection cannot write. lock_seconds: see lock_wait of kb/collection_store.py."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=store.lock_wait(lock_seconds), isolation_level=None)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        names = {row[0] for row in db.execute('SELECT name FROM sqlite_schema')}
        if PRIVATE & names:
            raise StoreFault('permission', f'{Path(path).name} holds private records: no command copies them to a server')
        yield db


def read_layout(db):
    from postgres_writer import OWN_TABLES
    import sqlite_forms
    tables, left = sqlite_forms.layout(db)
    tables.pop('kb_shared_base', None)          # the original shared records of a local variant (kb/publication.py) stay in its file
    left += sqlite_forms.resolve(tables)
    taken = sorted(set(tables) & set(OWN_TABLES))
    if taken:
        raise StoreFault('schema', 'the file has tables with the names of the tables of a server collection: ' + ', '.join(taken))
    return tables, left


def broken_references(run, tables):
    """{TABLE.COLUMN: count} of the records whose reference names an absent record. run executes SQL that both stores read."""
    from sqlite_forms import lite
    found = {}
    for name, table in tables.items():
        for columns, parent, targets in table['references']:
            given = ' AND '.join(f'c.{lite(column)} IS NOT NULL' for column in columns)
            equal = ' AND '.join(f'p.{lite(target)}=c.{lite(column)}' for column, target in zip(columns, targets))
            count = run(f'SELECT count(*) FROM {lite(name)} c WHERE {given} AND NOT EXISTS (SELECT 1 FROM {lite(parent)} p WHERE {equal})')
            if count:
                found[f"{name}.{','.join(columns)}"] = found.get(f"{name}.{','.join(columns)}", 0) + count
    return found


def origin_rows(db, path, tables):
    """The rows (kind, name, content, position, table) of kb_origin: what an export needs beside the records.

    uncopied is the kind of a table that the server does not hold: SQLite writes it itself, or it has no form."""
    def kind_of(kind, name, sql):
        if re.match(r'(?i)CREATE\s+VIRTUAL', sql) or name in tables and tables[name]['copied_index']:
            return 'virtual'
        return 'uncopied' if kind == 'table' and name not in tables else kind

    rows = [(kind_of(kind, name, sql), name, sql, place, owner) for place, (kind, name, owner, sql) in
            enumerate(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema WHERE sql IS NOT NULL ORDER BY rowid"), 1)
            if name not in shadow_tables(db)]
    rows.append(('pragma', 'user_version', str(db.execute('PRAGMA user_version').fetchone()[0]), 0, None))
    rows.append(('file', 'original', hashlib.sha256(str(path).encode()).hexdigest(), 0, None))
    for name in SIDE_FILES:
        side = path.with_name(name)
        if side.is_file():
            rows.append(('file', name, side.read_text(encoding='utf-8'), 0, None))
    return rows


def shadow_tables(db):
    return {row[1] for row in db.execute('PRAGMA main.table_list') if row[2] == 'shadow'}


def write_origin(session, rows):
    session.run('DELETE FROM kb_origin')
    session.send('INSERT INTO kb_origin(kind,name,content,position,table_name) VALUES(%s,%s,%s,%s,%s)', rows, many=True)


def same_layout(session, rows):
    """True when the staged copy has the tables of the file."""
    text = lambda found: sorted((kind, name, content) for kind, name, content in found if kind in ('table', 'uncopied', 'virtual', 'index'))
    return text((row['kind'], row['name'], row['content']) for row in session.run('SELECT kind,name,content FROM kb_origin')) == text(
        row[:3] for row in rows)


def attachments(db, tables, path, media_root=None):
    """The files that records name: {table or list: {named, present, absent, not_tested}} and the records without a file.

    A path of a media reference is tested below media_root only, without a step out of it. A path of sources.jsonl belongs to
    the folder of the list. The call moves no file, and it names the record and not the path."""
    from media_access import open_scoped_media
    counts, without = {}, []

    def note(place, ident, test):
        row = counts.setdefault(place, dict(named=0, present=0, absent=0, not_tested=0))
        row['named'] += 1
        try:
            state, reason = test()
        except (OSError, ValueError) as error:
            state, reason = 'absent', 'no readable file below the media root' if isinstance(error, OSError) else str(error)
        row[state] += 1
        if state == 'absent':
            without.append(dict(place=place, record_id=ident, reason=reason))

    def media(name):
        if media_root is None:
            return 'not_tested', None
        handle, _ = open_scoped_media(media_root, name)
        os.close(handle)
        return 'present', None

    columns = {column['name'] for column in tables['media_reference']['columns']} if 'media_reference' in tables else set()
    if {'media_reference_id', 'local_path', 'metadata_json'} <= columns:
        from postgres_writer import read_rows
        for ident, name in read_rows(db, "SELECT media_reference_id,coalesce(local_path,CASE WHEN json_valid(metadata_json) THEN "
                                         "json_extract(metadata_json,'$.image_file') END) FROM media_reference ORDER BY 1"):
            if name is not None:
                note('media_reference', ident, lambda: media(name))
    listing = path.with_name('sources.jsonl')
    if listing.is_file():
        for number, line in enumerate(listing.read_text(encoding='utf-8').splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                ident, name = str(entry.get('id') or f'line {number}'), entry.get('path')
            except (ValueError, AttributeError):
                note('sources.jsonl', f'line {number}', lambda: ('absent', 'the line is no JSON object'))
                continue
            if name:
                note('sources.jsonl', ident, lambda: ('present', None) if (path.parent / str(name)).is_file() else (
                    'absent', 'no file at the path of the entry'))
    return dict(counts=counts, without_file=without)


def error_lines(path, refusals):
    """Append the refused records in the form of kb/ontology.py load --per-record."""
    from ontology import append_lines
    from row_write import utc_now
    append_lines(path, [dict(time=utc_now(), source_id=None, file=None, table=row['table_name'], record_id=row['record_key'], field=row['column_name'],
                             error=f"{row['cause']}: {row['reason']}", record=json.loads(row['record']), waiting=False, status='refused') for row in refusals])


def planned_stage(target, db, tables, left, files):
    from postgres_writer import TableSource, checked_rows
    counts = {}
    for name, table in tables.items():
        rows, after, refused, total = TableSource(db, table), None, 0, 0
        while found := rows.between(after, limit=BATCH_ROWS):
            refused, total, after = refused + len(checked_rows(table, found)[1]), total + len(found), rows.key(found[-1])
        counts[name] = dict(rows=total, loaded=0, refused=refused)
    return dict(kb=target.kb, collection=target.collection, status='planned', saved=False, tables=counts, batches=dict(written=0, unchanged=0),
                refused=sum(row['refused'] for row in counts.values()),
                broken_references=broken_references(lambda sql: db.execute(sql).fetchone()[0], tables), not_copied=left, attachments=files)


def stage(target, path, *, batch_rows=BATCH_ROWS, error_log=None, media_root=None, save=False):
    import postgres_writer as writer
    with open_source(path, target.lock_seconds()) as db:
        tables, left = read_layout(db)
        origin, files = origin_rows(db, path, tables), attachments(db, tables, path, media_root)
        if not save:
            return planned_stage(target, db, tables, left, files)
        with session_of(target) as session:
            if not session.one('SELECT pg_try_advisory_lock(hashtextextended(%s, 0))', [f"stage {session.profile['schema']} {target.collection}"]):
                raise StoreFault('server', 'another stage of this collection runs now')
            prepare(session)
            if active_copy(session) is not None:
                raise StoreFault('writer', 'the server is the writer of the collection, so no file gives its records: export writes them into a file')
            old = staged_copy(session)
            if old is not None:
                session.enter(old['schema_name'])
            # The layout is the one of the file, or the stage begins again with new tables.
            if old is None or not same_layout(session, origin) or not writer.same_types(session, tables):
                with session.transaction():
                    if old is not None:
                        session.run(writer.form('DROP SCHEMA {} CASCADE', writer.quoted(old['schema_name'])))
                        session.run(writer.form('DELETE FROM {} WHERE schema_name=%s', qualified(session, 'kb_copy')), [old['schema_name']])
                    new_schema(session, 'staged')
                    session.run("INSERT INTO kb_state VALUES(%s,'sqlite',0,'')", [target.collection])
                    for table in tables.values():
                        writer.create_table(session, table)
                    writer.apply_rules(session, tables)
                    write_origin(session, origin)
            left += writer.absent_checks(session, tables)
            session.generation = 'stage-0'
            counts, batches = writer.copy_batches(db, session, tables, batch_rows, None if error_log is None else lambda rows: error_lines(error_log, rows))
            with session.unlimited():
                if session.one('SELECT revision FROM kb_state') != '0.0':
                    finish_stage(session, tables, origin)
                broken = broken_references(session.one, tables)
            refused = refused_count(session)
    return dict(kb=target.kb, collection=target.collection, status='complete', saved=True, tables=counts, batches=batches, refused=refused,
                broken_references=broken, not_copied=left + missing_indexes(tables, origin), attachments=files,
                **({'refused_records': 'the table kb_refused of the server holds each refused record; --error-log FILE writes them into a file'} if refused else {}))


def missing_indexes(tables, origin):
    from postgres_writer import plain_index
    return [dict(name=name, kind='index', reason='the server has no form for this index; no reply depends on it') for kind, name, sql, _, _ in origin
            if kind == 'index' and plain_index('kb', tables, sql) is None]


def finish_stage(session, tables, origin):
    """Write the search texts, the words of the rules and the plain indexes of a staged copy, and mark it complete."""
    import postgres_writer as writer
    from postgres_pages import fill_pages
    from postgres_rules import fill_rules, rule_texts
    from postgres_search import fill_texts
    from sqlite_forms import server_name
    db = writer.ServerConnection(session)
    with session.transaction():
        write_origin(session, origin)
        fill_texts(session, writer.search_texts(db.execute))
        fill_rules(session, rule_texts(db.execute))
        fill_pages(session, tables)
        held = {row['name'] for row in session.run('SELECT indexname::text AS name FROM pg_indexes WHERE schemaname=%s', [session.schema])}
        for kind, name, sql, _, _ in origin:
            index = writer.plain_index(session.schema, tables, sql) if kind == 'index' and server_name(name) not in held else None
            if index is not None:
                session.run(index)
                held.add(server_name(name))
        session.run("UPDATE kb_state SET revision='0.0'")
    session.run('ANALYZE')


# Compare

def compare(target, path, session, copy, both=False):
    """Compare each record of a file with one copy on the server, then its search texts and a set of searches.

    counts holds file_only, server_only, both and different: the records by their key. both: the route parallel, where each store
    holds records of its own. Only a record with two contents is a difference then, and the searches of the two stores can differ."""
    import postgres_writer as writer
    differences, counts = [], {}
    session.enter(copy['schema_name'])
    with open_source(path, session.profile['lock_seconds']) as db, session.unlimited():
        tables, _ = read_layout(db)
        server = writer.ServerConnection(session)
        held = {row['name'] for row in session.run("SELECT name FROM kb_origin WHERE kind IN ('table','virtual')")}
        for name in sorted(held - set(tables) - {row['name'] for row in read_layout(db)[1]}):
            if both:
                counts[name] = dict(server_only=session.one(writer.form('SELECT count(*) FROM {}.{}', writer.quoted(session.schema), writer.quoted(name))))
            else:
                differences.append(f'{name}: the file has no table with this name')
        refused = {}
        for row in session.run('SELECT table_name,record_key FROM kb_refused'):
            refused.setdefault(row['table_name'], set()).add(row['record_key'])
        for name, table in tables.items():
            source = writer.TableSource(db, table)
            if both:
                counts[name] = compare_records(session, source, differences) if name in held else dict(file_only=source.count())
                continue
            if name not in held:
                differences.append(f'{name}: the server has no table with this name')
                continue
            before = len(differences)
            counts[name] = compare_table(session, source, refused.get(name, set()), differences)
            counts[name].update(compare_records(session, source) if len(differences) > before or counts[name]['refused'] else dict(
                file_only=0, server_only=0, both=counts[name]['file'], different=0))
        texts = compare_texts(session, server, writer.search_texts, differences)
    searches = dict(compared=0, different=0) if both else compare_searches(target, path, copy, differences, {name for name, count in counts.items() if count['refused']})
    searches['compared'] += texts
    return dict(kb=target.kb, collection=target.collection, status='different' if differences else 'equal',
                counts={side: sum(count.get(side, 0) for count in counts.values()) for side in ('file_only', 'server_only', 'both', 'different')}, tables=counts,
                differences=differences, searches=searches)


def compare_records(session, rows, differences=None):
    """The counts file_only, server_only, both and different of the records of one table, by their key and without the values that each
    store writes itself (parallel_store.OWN_COLUMNS and the rowid). The program reads each row of the server and looks for it in the file."""
    import postgres_writer as writer
    import sqlite_forms
    from parallel_store import EMPTIED, OWN_COLUMNS, key_of
    table, name = rows.table, rows.table['name']
    key, names = key_of(table), [column['name'] for column in table['columns']]
    places = [names.index(column) for column in key]
    emptied, empty = EMPTIED.get(name, (None, None))
    lite = lambda columns, text=',': text.join(map(sqlite_forms.lite, columns))
    find = f"SELECT {lite(names)} FROM {sqlite_forms.lite(name)} WHERE {' AND '.join(f'{sqlite_forms.lite(column)} IS ?' for column in key)} LIMIT 1"
    count, example = dict(file_only=0, server_only=0, both=0, different=0), None
    with session.transaction(), session.db.cursor(name='records', row_factory=writer.driver().rows.tuple_row) as cursor:
        cursor.itersize = writer.PAGE
        cursor.execute(writer.form('SELECT {} FROM {}.{}', writer.column_list(names), writer.quoted(session.schema), writer.quoted(name)))
        while found := cursor.fetchmany(writer.PAGE):
            for row in found:
                values = [row[place] for place in places]
                other = rows.db.execute(find, values).fetchone()
                same = other is not None and all(one == two or column in OWN_COLUMNS or column == emptied and one == empty for column, one, two in zip(names, row, other))
                count['server_only' if other is None else 'both' if same else 'different'] += 1
                example = example or other is not None and not same and writer.row_text(values) or None
    count['file_only'] = rows.count() - count['both'] - count['different']
    if example and differences is not None:
        differences.append(f"{name}: {count['different']} times the two records differ, for example {example}")
    return count


def compare_table(session, rows, refused, differences):
    import postgres_writer as writer
    table, name = rows.table, rows.table['name']
    names = writer.stored_names(table)
    places = [names.index(column) for column in (table['key'] or rows.keys)]
    key = lambda row: writer.row_text([row[place] for place in places])
    count, after, ended = dict(file=0, server=0, refused=0), None, False
    while not ended:
        found = rows.between(after, limit=writer.PAGE)
        ended = len(found) < writer.PAGE
        last = None if ended else rows.key(found[-1])
        where, values = writer.range_where(table, after, last)
        query = writer.form('SELECT {} FROM {}.{}', writer.column_list(names), writer.quoted(session.schema), writer.quoted(name)) + where
        stored = session.send(query + writer.form(' ORDER BY {}', writer.column_list(rows.keys)), values, rows=writer.driver().rows.tuple_row).fetchall()
        after = last
        count['file'] += len(found)
        count['server'] += len(stored)
        if found == stored:
            continue
        server = {key(row): row for row in stored}
        file = {key(row): row for row in found}
        left_out = {ident for ident in file if ident in refused and ident not in server}
        count['refused'] += len(left_out)
        for text, idents in (('the server has no record', file.keys() - server.keys() - left_out), ('the file has no record', server.keys() - file.keys()),
                             ('the two records differ', {ident for ident in file.keys() & server.keys() if file[ident] != server[ident]})):
            if idents:
                differences.append(f'{name}: {len(idents)} times {text}, for example {min(idents)}')
    return count


def compare_texts(session, server, search_texts, differences):
    """Compare kb_search_text with the texts of the records of the server. Return the count of the compared kinds."""
    from postgres_search import PAGE, SEARCHED, SECOND_TABLES, TEXT_COLUMNS, Text
    kinds = 0
    for kind, (table, key) in SEARCHED.items():
        if not {table, SECOND_TABLES.get(kind, table)} <= server.tables.keys():
            continue
        kinds += 1
        for page in server.key_pages(table, key, PAGE):
            wanted = {row._replace(origin=tuple(row.origin or ())) for row in search_texts(server.execute, {kind: page})}
            stored = [Text(**dict(row, origin=tuple(row['origin'] or ()))) for row in session.run(
                f"SELECT {','.join(TEXT_COLUMNS)} FROM kb_search_text WHERE kind=%s AND id=ANY(%s)", [kind, page])]
            if len(stored) != len(wanted) or set(stored) != wanted:
                wrong = min(row[1] for row in wanted.symmetric_difference(stored) or stored)
                differences.append(f'kb_search_text: the texts of the records of the kind {kind} differ, for example {wrong}')
                break
    import postgres_pages
    for sign, kind, table in (('>', 'discovery', 'discovery_record'), ('<', 'resource', 'resource_revision')):
        if set(postgres_pages.RESOURCES if kind == 'resource' else (table,)) <= server.tables.keys():
            held, wanted = (session.one(query) for query in (f'SELECT count(*) FROM kb_page WHERE record {sign} 0', f'SELECT count(*) FROM {table}'))
            if held != wanted:
                differences.append(f'kb_page: {held} records of the kind {kind} have words, and {table} holds {wanted}')
    return kinds


def compare_searches(target, path, copy, differences, refused):
    """The searches of the list tools on both stores, with words of the records of the file."""
    import mcp_catalog
    from postgres_store import Collection
    from postgres_writer import tools_of
    # The lists that lose a record with a refused one: its own list, and the list of the records of a refused source.
    shorter = {tool for name in refused for tool in tools_of(name).split()}
    compared = different = unread = 0
    with closing(store.open_collection(path)) as file, closing(Collection(target.profile(), target.collection, staged=copy['schema_name'])) as server:
        file.text_factory = lambda raw: raw.decode(errors='replace')     # a text that is no UTF-8 stands in a refused record
        for tool in server.tools:
            if tool not in mcp_catalog.SEARCH:
                continue
            sql, key, fields = mcp_catalog.SEARCH[tool]
            ident, terms = key.rpartition('.')[2], ['']
            for order in ('', ' DESC'):
                for row in file.execute(f'{sql} ORDER BY {key}{order} LIMIT 2'):
                    words = [max(str(row[field.rpartition('.')[2]] or '').split() or [''], key=len) for field in fields]
                    terms += [word for word in words if word and '\0' not in word]
            for term in dict.fromkeys(terms):
                args = dict(term=term, limit=200, offset=0) if term else dict(limit=200, offset=0)
                try:
                    one = [row[ident] for row in mcp_catalog.records(file, tool, args)]
                except sqlite3.OperationalError:
                    if not refused:
                        raise
                    unread += 1         # the search of the file stops at a text that is no UTF-8
                    continue
                other = [row[ident] for row in server.listed(tool, args)]
                compared += 1
                if one != other and not (tool in shorter and rest_of_list(
                        lambda offset: [row[ident] for row in mcp_catalog.records(file, tool, dict(args, limit=STEP, offset=offset))], other)):
                    different += 1
                    differences.append(f'{tool}: the search for {term!r} gives {len(one)} records of the file and {len(other)} records of the server')
    return dict(compared=compared, different=different, **({'stopped_on_the_file': unread} if unread else {}))


STEP = 2_000


def rest_of_list(page, wanted):
    """True when the list of the file without some records gives the IDs of wanted in the same order. page(offset): STEP IDs of
    the file. A refused record stands in the file only, so a page of the server also holds records of a later page of the file."""
    place = offset = 0
    while place < len(wanted):
        found = page(offset)
        for ident in found:
            place += place < len(wanted) and ident == wanted[place]
        if len(found) < STEP:
            break
        offset += STEP
    return place == len(wanted)


# Files of a change of the writer

def replace_json(path, content):
    part = path.with_name(f'.{path.name}.{os.getpid()}.part')
    with part.open('w', encoding='utf-8') as file:
        file.write(json.dumps(content, ensure_ascii=False, indent=1, sort_keys=True) + '\n')
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, path)


def write_marker(path, collection, writer, generation, state, **more):
    replace_json(store.writer_file(path), dict(format=store.WRITER, version=1, collection=collection, writer=writer, generation=generation, state=state, **more))


def receipt_of(collection, revision, refreshed_at, coverage='complete', **more):
    return dict(format=store.RECEIPT, version=1, collection=collection, revision=revision, refreshed_at=refreshed_at, coverage=coverage, **more)


def write_receipt(path, collection, revision):
    """Write the receipt of the file at path."""
    replace_json(store.receipt_file(path), receipt_of(collection, revision, storage_state.now().isoformat(timespec='seconds'), bytes=path.stat().st_size,
                                                      sha256=file_sha256(path)))


def read_receipt(path):
    try:
        found = json.loads(store.receipt_file(path).read_text(encoding='utf-8'))
        return found if isinstance(found, dict) and found.get('format') == store.RECEIPT else None
    except (OSError, ValueError):
        return None


@contextmanager
def held_file(path, marked=False, lock_seconds=None):
    """Hold the lock of kb/ingest_loop.py and the write lock of SQLite. An open write of another process ends first, or the
    call ends after lock_seconds."""
    handle = os.open(str(path) + '.source-batch.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if marked:      # the file has no write right during an open change
            yield
            return
        with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=store.lock_wait(lock_seconds), isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                yield
            finally:
                db.execute('ROLLBACK')
    finally:
        os.close(handle)


def take_back(path, marker):
    """Give the file its earlier mode and marker: the server did not become the writer."""
    os.chmod(path, marker.get('file_mode', 0o644))
    earlier = marker.get('earlier_generation')
    if earlier:
        write_marker(path, marker['collection'], 'sqlite', earlier, 'done')
    else:
        store.writer_file(path).unlink(missing_ok=True)


# Change of the writer

OFFLINE_TABLES = ('kb_origin', 'kb_refused', 'kb_change')       # with kb_copy, the further tables that an export reads


def grant(session, roles, offline=()):
    """Give roles the right to read the records. offline: roles that can also keep an offline copy."""
    from postgres_writer import PRIVATE_TABLES, form, quoted
    for number, role in enumerate(offline, 1):
        if not session.one('SELECT 1 FROM pg_roles WHERE rolname=%s', [role]):
            raise StoreFault('permission', f'the server has no role with the name of --grant-offline number {number}')
    roles = [*roles, *(role for role in offline if role not in roles)]
    schema, names = session.schema, session.run('SELECT c.relname::text AS name FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
                                                "WHERE n.nspname=%s AND c.relkind='r'", [session.schema])
    with server_admin.complete_rights(session):
        for number, role in enumerate(roles, 1):
            if not session.one('SELECT 1 FROM pg_roles WHERE rolname=%s', [role]):
                raise StoreFault('permission', f'the server has no role with the name of --grant number {number}')
            for other in (session.profile['schema'], schema):
                session.run(form('GRANT USAGE ON SCHEMA {} TO {}', quoted(other), quoted(role)))
            for name in ('kb_collection', *([server_admin.MARK] if present(session, server_admin.MARK) else [])):
                session.run(form('GRANT SELECT ON {} TO {}', qualified(session, name), quoted(role)))
            for row in names:
                if row['name'] not in PRIVATE_TABLES:
                    session.run(form('GRANT SELECT ON {}.{} TO {}', quoted(schema), quoted(row['name']), quoted(role)))
            if role in offline:
                session.run(form('GRANT SELECT ON {} TO {}', qualified(session, 'kb_copy'), quoted(role)))
                for name in OFFLINE_TABLES:
                    session.run(form('GRANT SELECT ON {}.{} TO {}', quoted(schema), quoted(name), quoted(role)))


def rights(target, args):
    """Give and remove the rights of roles on a collection, in one transaction. The removal comes first, so one call can change a right."""
    with session_of(target) as session:
        row = active_copy(session)
        if row is None:
            raise StoreFault('absent', f'the server holds no active collection {target.collection}')
        session.enter(row['schema_name'])
        still = 0
        if args.save:
            with session.transaction(), server_admin.complete_rights(session):
                for number, role in enumerate(args.revoke, 1):
                    found = session.run("SELECT pg_has_role(r.oid, n.nspowner, 'USAGE') AS owns FROM pg_roles r, pg_namespace n WHERE r.rolname=%s AND n.nspname=%s", [role, session.schema])
                    if not found or found[0]['owns']:
                        raise StoreFault('permission', f'the role of --revoke number {number} ' + ('owns the tables of the collection' if found else 'is absent on the server'))
                    still += bool(server_admin.take_rights(session, role, [copy['schema_name'] for copy in copies(session)]))
                grant(session, [*args.grant, *(role for role in args.grant_write if role not in args.grant)], args.grant_offline)
                for role in args.grant_write:
                    server_admin.give_write(session, role)
        return dict(kb=target.kb, collection=target.collection, status='complete' if args.save else 'planned', saved=args.save,
                    granted=len({*args.grant, *args.grant_offline, *args.grant_write}), revoked=len(args.revoke), still_reading=still, **readers(session, target.storage.profiles))


def readers(session, profiles):
    """The login roles that can read the collection, without the roles that read each table and without the identity of this profile.

    readers holds the profiles of the user file with such a role, and other_readers counts the further roles: no text names a role."""
    roles = {row['name'] for row in session.run(
        "SELECT rolname::text AS name FROM pg_roles WHERE rolcanlogin AND NOT rolsuper AND rolname<>session_user AND has_schema_privilege(oid, %s, 'USAGE') "
        "AND has_table_privilege(oid, (quote_ident(%s) || '.kb_search_text')::regclass, 'SELECT')", [session.schema, session.schema])}
    place = lambda profile: [profile[name] for name in ('host', 'port', 'database')]
    named = {name: profile['user'] for name, profile in (profiles if isinstance(profiles, dict) else {}).items()
             if isinstance(profile, dict) and profile['user'] in roles and place(profile) == place(session.profile)}
    return dict(readers=sorted(named), other_readers=len(roles - set(named.values())))


def activate(session, tables, generation, roles, offline=()):
    """Make a staged copy the active collection, in the transaction of the caller."""
    import postgres_writer as writer
    for table in tables.values():
        for statement in (*writer.reference_forms(session.schema, table), writer.note_form(session.schema, table)):
            session.run(statement)
        if table['rowid']:
            number = writer.next_rowid(session, table)
            if number is not None:
                session.run(writer.form(f'ALTER TABLE {{}}.{{}} ALTER COLUMN rowid RESTART WITH {number}', writer.quoted(session.schema),
                                        writer.quoted(table['name'])))
    session.run("UPDATE kb_state SET writer='postgresql', generation=%s, revision=%s", [generation, f'{generation}.0'])
    session.run(writer.form("UPDATE {} SET state='active' WHERE schema_name=%s", qualified(session, 'kb_copy')), [session.schema])
    session.run(writer.form('INSERT INTO {} VALUES(%s,%s,%s,NULL)', qualified(session, 'kb_collection')), [session.collection, session.schema, f'{generation}.0'])
    grant(session, roles, offline)


def save_route(target, entry):
    """Write the entry of the collection. The permitted age of the present entry stays."""
    present = target.storage.settings.get('collections', {}).get(target.kb)
    kept = {name: value for name, value in (present or {}).items() if name == 'permitted_age_hours'}
    store.change_settings(target.project, target.kb, {**kept, **entry}, save=True)


def server_entry(target, path, route, reader):
    entry = dict(route=route, profile=reader or target.profile_name, collection=target.collection)
    return dict(entry, offline_copy=str(target.route.offline_copy or path)) if route == 'postgresql-or-offline-copy' else entry


def finish_switch(target, path, row, marker, route, reader):
    """The files of a change that the server holds already. route None: the setting stays."""
    if marker is None or marker['state'] != 'done' or marker['generation'] != row['generation']:
        write_marker(path, target.collection, 'postgresql', row['generation'], 'done', file_mode=(marker or {}).get('file_mode', stat.S_IMODE(path.stat().st_mode)))
        os.chmod(path, stat.S_IMODE(path.stat().st_mode) & ~0o222)
    receipt = read_receipt(path)
    if receipt is None or receipt.get('collection') != target.collection or receipt.get('revision', '').partition('.')[0] != str(row['generation']):
        write_receipt(path, target.collection, f"{row['generation']}.0")
    if route is not None:
        save_route(target, server_entry(target, path, route, reader))


def switched(target, session, row, path, saved=True, **more):
    return dict(kb=target.kb, collection=target.collection, status='switched' if saved else 'planned', writer='postgresql', generation=row['generation'],
                revision=row['revision'], fallback=str(path) if path else None, refused=refused_count(session), **readers(session, target.storage.profiles), saved=saved, **more)


def switch_to_server(target, args):
    route = args.route or 'postgresql'
    path = target.file(args.source) if args.source or target.catalogue_file else None
    if args.reader_profile and args.reader_profile not in target.storage.profiles:
        raise StoreFault('profile', f'the user file postgresql.json holds no profile {args.reader_profile}')
    with session_of(target) as session:
        marker = store.read_writer(path) if path else None
        row = active_copy(session)
        if row is not None:
            session.enter(row['schema_name'])
            if args.save:
                original = path is not None and session.one("SELECT content FROM kb_origin WHERE kind='file' AND name='original'") == hashlib.sha256(
                    str(path).encode()).hexdigest()
                with session.transaction():
                    grant(session, args.grant, args.grant_offline)
                # A repeated command that only gives rights leaves the route and the offline copy of the project.
                changes = target.route.local or target.route.fault is not None or args.route or args.reader_profile
                if original:
                    finish_switch(target, path, row, marker, route if changes else None, args.reader_profile)
                elif changes:
                    save_route(target, server_entry(target, path, route, args.reader_profile))
                path = path if original else None
            return switched(target, session, row, path, args.save)
        path = target.file(args.source)
        if not args.save:
            store.require_marker(path) if marker is None or marker['state'] == 'done' else None
            copy = staged_copy(session)
            return dict(kb=target.kb, collection=target.collection, status='planned', writer='sqlite', generation=last_generation(session) + 1,
                        revision=None, fallback=str(path), refused=None if copy is None else staged_refusals(session, copy), readers=[], saved=False,
                        staged='absent' if copy is None else 'complete' if copy['revision'] else 'partial')
        if marker is not None and marker['state'] == 'switching':
            take_back(path, marker)
            marker = store.read_writer(path)
        store.require_marker(path)
    with held_file(path, lock_seconds=target.lock_seconds()):
        store.require_marker(path)
        result = stage(target, path, save=True, error_log=args.error_log)
        lost = [row['name'] for row in result['not_copied'] if row['kind'] == 'table']
        if lost:
            raise StoreFault('schema', 'the server holds no copy of these tables of the file, so the writer stays the file: ' + ', '.join(lost))
        with session_of(target) as session:
            copy = staged_copy(session)
            found = compare(target, path, session, copy)
            if found['differences']:
                raise StoreFault('server', 'the file and the server differ, so the writer stays the file: ' + '; '.join(found['differences']))
            generation = 1 + max(last_generation(session), marker['generation'] if marker else 0)
            mode = stat.S_IMODE(path.stat().st_mode)
            write_marker(path, target.collection, 'postgresql', generation, 'switching', file_mode=mode, earlier_generation=marker['generation'] if marker else 0)
            done = False
            try:
                os.chmod(path, mode & ~0o222)
                session.enter(copy['schema_name'])
                with open_source(path, session.profile['lock_seconds']) as db:
                    tables = read_layout(db)[0]
                session.generation = 'stage-0'
                with session.unlimited(), session.transaction():
                    activate(session, tables, generation, args.grant, args.grant_offline)
                done = True
            except BaseException:
                # A lost line during COMMIT leaves the result open: the marker stays, and the next call reads the server.
                if session.broken is None and not done:
                    take_back(path, store.read_writer(path))
                raise
            row = active_copy(session)
            finish_switch(target, path, row, store.read_writer(path), route, args.reader_profile)
            return switched(target, session, row, path, compared=found['searches'])


def staged_refusals(session, copy):
    session.enter(copy['schema_name'])
    return refused_count(session)


def switch_to_file(target, args):
    if not args.file:
        raise ValueError('switch --to sqlite needs --file FILE, a file that export wrote')
    path = target.file(args.file)
    receipt, marker = read_receipt(path), store.read_writer(path)
    entry = dict(route='sqlite', file=str(path), collection=target.collection, **({'profile': target.profile_name} if target.profile_name else {}))
    if receipt is None or receipt.get('collection') != target.collection or marker is not None and 'file_mode' in marker:
        raise StoreFault('receipt', f'{path.name} is no export of this collection: kb/collection_load.py export --to FILE writes one')
    with session_of(target) as session:
        row, generation = active_copy(session), None
        if row is None:
            # The earlier call changed the server and did not write the files.
            old = next((row for row in reversed(copies(session)) if row['state'] == 'retired'), None)
            if old is None or old['revision'] != receipt['revision']:
                raise StoreFault('writer', 'the server is not the writer of this collection')
            generation = old['generation']
        elif receipt['revision'] != row['revision'] or receipt.get('bytes') != path.stat().st_size or receipt.get('sha256') != file_sha256(path):
            raise StoreFault('receipt', (f"the file holds the revision {receipt['revision']} and the server {row['revision']}, or the file changed after the "
                                         'export: write a new file with kb/collection_load.py export --to FILE'))
        from publication import inactive_in_file
        waiting = inactive_in_file(target, path, server_identity(session))
        if not args.save:
            return dict(kb=target.kb, collection=target.collection, status='planned', writer='postgresql', generation=(row or old)['generation'],
                        revision=receipt['revision'], fallback=None, refused=staged_refusals(session, row or old), readers=[], saved=False, **waiting)
        if generation is None:
            from postgres_writer import form
            found = compare(target, path, session, row)
            if found['differences']:
                raise StoreFault('server', 'the file and the server differ, so the writer stays the server: ' + '; '.join(found['differences']))
            generation, session.generation = row['generation'] + 1, row['generation']
            with session.transaction():
                state = session.run('SELECT generation,revision FROM kb_state FOR UPDATE')[0]
                if (state['generation'], state['revision']) != (row['generation'], row['revision']):
                    raise StoreFault('writer', 'the server took a change after the export, and the writer stays the server: write a new file with export')
                session.run("UPDATE kb_state SET writer='sqlite', generation=%s", [generation])
                session.run(form('DELETE FROM {} WHERE collection_id=%s', qualified(session, 'kb_collection')), [target.collection])
                session.run(form("UPDATE {} SET state='retired' WHERE schema_name=%s", qualified(session, 'kb_copy')), [session.schema])
        else:
            session.enter(old['schema_name'])
        write_marker(path, target.collection, 'sqlite', generation, 'done')
        save_route(target, entry)
        return dict(kb=target.kb, collection=target.collection, status='switched', writer='sqlite', generation=generation, revision=receipt['revision'],
                    fallback=session.schema, refused=refused_count(session), readers=[], saved=True, **waiting)


# Export

def export(target, to, *, offline=False):
    """Bring one file to the present state of the server, compare it and give it its receipt. No second database file exists at any moment.

    One transaction of the server gives the records and the comparison, so a write of another command does not stop the export.
    One transaction of SQLite writes the changed rows into the file at its place: an error, a full disk or a stopped process
    leaves the earlier content. The receipt names the earlier and the new content before the commit, so it describes the file
    after a stop at each point."""
    path = Path(to).absolute()
    with session_of(target) as session:
        row = present_copy(session, offline)
        require_one_copy(target, path)
        original = session.one("SELECT content FROM kb_origin WHERE kind='file' AND name='original'")
        require_export(target, path, original)
        path.parent.mkdir(parents=True, exist_ok=True)
        path = path.parent.resolve() / path.name
        held_place = held_folder(path)
        try:
            remove_parts(path)
            end_stopped_write(path)
            previous = require_export(target, path, original)
            counts, restored, revision, kept, fetched = write_state(target, session, path, previous, row['generation'])
        finally:
            os.close(held_place)
        from publication import inactive_in_file
        waiting, left = inactive_in_file(target, path, server_identity(session)), []
        for row in session.run("SELECT name,content FROM kb_origin WHERE kind='file' AND name<>'original' ORDER BY name"):
            side = path.with_name(row['name'])
            if not os.path.lexists(side):
                side.write_text(row['content'], encoding='utf-8')
            elif not side.is_file() or side.read_bytes() != row['content'].encode():
                left.append(row['name'])
    return dict(kb=target.kb, collection=target.collection, status='complete', file=str(path), revision=revision, tables=counts, restored_refused=restored, fetched_rows=fetched,
                kept_files=left, **waiting, **({'kept_files_reason': 'the folder held these files with another content before the export, and the commands on the '
                                                          'exported file read them: name a folder of its own when they belong to another knowledge base'} if left else {}),
                **({'changed_file': str(kept), 'changed_file_reason': 'the content of the earlier file differed from its receipt. This record holds each row '
                                                                      'that differs between the earlier content and the new one. No second database file exists'}
                   if kept else {}))


def require_one_copy(target, path):
    """Stop before the first byte of a second file when the project keeps an exported offline copy of this collection at another
    place. The original file of a switch, which has file_mode in its marker, is no target of an export."""
    copy = target.route.offline_copy
    if copy is None or not copy.is_file() or path == copy.absolute() or store.same_file(path, [copy]):
        return
    receipt, marker = read_receipt(copy), store.read_writer(copy)
    if receipt is not None and receipt.get('collection') == target.collection and marker is not None and 'file_mode' not in marker:
        raise StoreFault('receipt', (f'the command writes no second database file of a knowledge base. The existing file is {copy}. This call writes into it: '
                                     f'kb/collection_load.py refresh --kb {target.kb} --save. For another place, first move the file with its receipt '
                                     f'{store.receipt_file(copy).name}, then name the new place with refresh --to FILE'))


CACHE_KIB = 1 << 20     # changed pages up to 1 GiB stay in memory until the commit, and readers read the earlier content meanwhile


def write_state(target, session, path, previous, generation):
    """Write the state of the server into the file at path in one transaction. previous: the receipt of this file, or None for a free
    place. Return ({table: rows}, count of the returned refused records, revision, record of the local changes or None)."""
    refreshed_at = storage_state.now().isoformat(timespec='seconds')
    # A stopped export to a free place leaves a file without content and a receipt with the coverage none.
    new = previous is None or previous.get('coverage') == 'none' and not path.stat().st_size
    held, record, written = None if new else fitting(path, previous), None, False
    receipt = store.receipt_file(path)
    header = None if new else open(path, 'rb')      # open until the end: POSIX ends the SQLite locks of a process with the close of a handle
    try:
        found = header and os.pread(header.fileno(), 100, 0)
        session.run('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
        with session.unlimited():
            revision, state, refused = session.one('SELECT revision FROM kb_state'), state_mark(session), refused_count(session)
        # The published rules, which a project activates before they answer.
        rules = session.run("SELECT record_key,closed FROM kb_publication_member WHERE kind='rule' AND action='addition' ORDER BY member") if present(
            session, 'kb_publication_member', session.schema) else []
        candidates = dict(candidates=[[row['record_key'], row['closed']] for row in rules]) if rules else {}
        if new:
            replace_json(receipt, receipt_of(target.collection, revision, refreshed_at, 'none'))
        elif held is None:
            record = keep_changed(path, previous, revision)
        with closing(sqlite3.connect(path.as_uri() + '?mode=rwc', uri=True, timeout=store.lock_wait(target.lock_seconds()), isolation_level=None)) as db:
            try:
                db.execute(f'PRAGMA cache_size=-{CACHE_KIB}')
                if not new and db.execute('PRAGMA journal_mode=DELETE').fetchone()[0] != 'delete':
                    raise StoreFault('receipt', f'{path.name} has a write-ahead log that another program uses. The file stays as it is')
                db.execute('BEGIN IMMEDIATE')
                before = found      # the log of a file in WAL mode went into the file before the transaction
                found = header and os.pread(header.fileno(), 100, 0)
                if before and before[18:19] == b'\1' and before != found:
                    raise StoreFault('receipt', f'another program changed {path.name} during the command. The file keeps this change: repeat the command')
                with session.unlimited():
                    taken = write_changes(session, db, held)
                    counts, restored = (taken['counts'], 0) if taken else write_file(session, db, trusted=held is not None, record=record)
            except (sqlite3.Error, UnicodeDecodeError) as error:
                if record is None:
                    raise
                raise StoreFault('receipt', f'{path.name} differs from its receipt, and the program cannot replace its rows ({error}). The file stays in its '
                                            'place without a change: move it to another folder, then repeat the command') from error
            check_file(session, db, taken is not None)
            session.run('COMMIT')
            ident = secrets.randbits(31)
            db.execute(f'PRAGMA application_id={ident}')
            facts = receipt_of(target.collection, revision, refreshed_at, state_mark=state, **file_facts(db, counts, refused), **candidates)
            size = size_of(db)
            counter = int.from_bytes(found[24:28] if found else b'', 'big') + 1 & 0xFFFFFFFF
            mark = store.write_mark(bytes(24) + counter.to_bytes(4, 'big') + bytes(40) + ident.to_bytes(4, 'big'))
            earlier = {} if held is None else dict(earlier={name: value for name, value in held.items() if name not in (
                'format', 'version', 'collection', 'coverage', 'earlier')})
            if record is not None:
                record.finish()
            replace_json(receipt, dict(facts, bytes=size, write_mark=mark, **earlier))
            write_marker(path, target.collection, 'postgresql', generation, 'done')
            db.execute('COMMIT')
            written = True
        with open(path, 'rb') as file:
            digest, size = hashlib.file_digest(file, 'sha256').hexdigest(), os.fstat(file.fileno()).st_size
            if store.write_mark(os.pread(file.fileno(), 100, 0)) != mark:
                raise StoreFault('receipt', (f'another program changed {path.name} directly after the command wrote it. The file keeps this change: '
                                             'repeat the command'))
        replace_json(receipt, dict(facts, bytes=size, sha256=digest))
    except BaseException:
        if not written:         # the receipt still names the earlier content
            if record is not None:
                record.drop()
            if new:
                for file in (path, Path(f'{path}-journal'), receipt, store.writer_file(path)):
                    file.unlink(missing_ok=True)
        raise
    finally:
        if header is not None:
            header.close()
    return counts, restored, revision, record and record.path, taken and taken['rows']


def size_of(db):
    """The bytes of a file after the commit of its open transaction. FTS5 holds its last words in memory, and a savepoint writes them."""
    db.execute('SAVEPOINT size')
    db.execute('RELEASE size')
    return db.execute('PRAGMA page_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]


def held_folder(path):
    """A lock on the folder of a copy: one command at a time writes a file and its receipt there. os.close ends it."""
    handle = os.open(path.parent, os.O_RDONLY)
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


def present_copy(session, offline=False):
    """Enter the active collection for an export, when the identity can read each table and each row of it."""
    try:
        row = active_copy(session)
    except StoreFault as fault:
        raise StoreFault('permission', offline_right(session)) from None if fault.cause == 'permission' else fault
    if row is None:
        raise StoreFault('writer', 'the server is not the writer of this collection, so it gives no present state')
    # The names of the catalogue need no right on the tables.
    tables = session.run("SELECT c.relname::text AS name, has_schema_privilege(n.oid,'USAGE') AND has_table_privilege(c.oid,'SELECT') AS readable, "
                         "row_security_active(c.oid) AS limited FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                         "WHERE n.nspname=%s AND c.relkind IN ('r','p') ORDER BY 1", [row['schema_name']])
    from postgres_writer import OWN_TABLES, PRIVATE_TABLES
    # kb_change is no condition: without it, write_changes gives the work to the complete copy.
    needed = [table for table in tables if table['name'] in ('kb_state', 'kb_origin', 'kb_refused') or table['name'] not in (*OWN_TABLES, *PRIVATE_TABLES)]
    if not all(table['readable'] for table in needed):
        raise StoreFault('permission', offline_right(session))
    limited = [table['name'] for table in needed if table['limited']]
    if limited:
        raise StoreFault('permission', ('the server decides on each row of these tables, so their data stays online and no file gets a copy: ' + ', '.join(limited)))
    session.enter(row['schema_name'])
    return row


def offline_right(session):
    return (f"the identity of profile {session.profile['name']} has no right to keep an offline copy: the owner of the collection gives it with "
            'kb/collection_load.py switch --to postgresql --grant-offline ROLE --save')


def require_export(target, path, original):
    """The receipt of the earlier export at path, or None for a free place. Another file is no target."""
    if not (path.is_symlink() or path.exists() or store.writer_file(path).exists()):
        return None
    receipt, marker = read_receipt(path), store.read_writer(path)
    if (hashlib.sha256(str(path.resolve()).encode()).hexdigest() == original or path.is_symlink() or path.exists() and not path.is_file()
            or receipt is None or receipt.get('collection') != target.collection
            or marker is not None and ('file_mode' in marker or marker['writer'] == 'sqlite')):
        raise StoreFault('receipt', f'{path.name} exists and is no export of this collection: name another file')
    return receipt if path.exists() else None


def keep_changed(path, receipt, revision):
    """The open record of the rows that differ between a file whose content differs from its receipt and the new content of the
    revision, so that no local change is lost."""
    digest = file_sha256(path)
    return one_database.ChangeRecord(path.with_name(f'{path.name}.changed-{digest[:12]}.jsonl'), dict(
        format='kb-changed-copy', version=1, file=path.name, receipt_sha256=receipt.get('sha256'), found_sha256=digest, new_revision=revision,
        recorded_at=storage_state.now().isoformat(timespec='seconds')))


def fitting(path, receipt):
    """The part of a receipt that describes the present file, or None."""
    if receipt is None:
        return None
    return next((part for part in (receipt, receipt.get('earlier')) if isinstance(part, dict) and store.describes(part, path)), None)


def state_mark(session):
    """A text that changes with each change of the records or of the tables, also after a return of the server to an earlier state."""
    return session.one("SELECT (SELECT xmin::text FROM kb_state) || ' ' || (SELECT md5(string_agg(xmin::text,' ' ORDER BY kind COLLATE \"C\",name COLLATE \"C\")) "
                       'FROM kb_origin)')


def file_facts(db, counts, refused):
    """What an exported file holds and gives: the keys scope, operations and contents of its receipt."""
    from mcp_catalog import capabilities
    from postgres_store import KINDS, SOURCE_KINDS
    db.row_factory = sqlite3.Row
    try:
        (layers, tools), other = capabilities(db, file_checked=True), None
    except (ValueError, sqlite3.Error) as error:        # a collection of other tables: the knowledge server gives no tool for it
        layers, tools, other = [], [], str(error)
    finally:
        db.row_factory = None
    rules = db.execute('SELECT count(*) FROM kb_inference_rule').fetchone()[0] if 'kb_inference_rule' in counts else 0
    words = bool(db.execute("SELECT 1 FROM sqlite_schema WHERE name IN ('statement_fts','resource_fts')").fetchone())
    supported = [*tools, *(['fact_record'] if 'facts' in tools else []), 'search_kbs', *([] if 'impact' in tools else ['impact'])] if tools else []
    server = [*(tool for tool, _, _ in KINDS.values()), *SOURCE_KINDS, 'fact_record'] if 'ontology' in layers else ['statements', 'statement_source']
    return dict(scope=dict(records='all', tables=counts, refused_records=refused),
                operations=dict(supported=supported, absent=[*store.WRITE_OPERATIONS, *(tool for tool in server if tool not in supported)],
                                **({'reason': other} if other else {})),
                contents=dict(word_index=words, vectors=False, rules=rules, derived_facts='of the last run on a file', attachments='paths only'))


# Refresh of the offline copy

def refresh(target, to=None, *, save=False):
    """Bring the offline copy of the project to the present state of the server. Each fault leaves the earlier copy in its place."""
    route, configured = target.route, target.route.offline_copy
    if to is None and configured is None:
        raise StoreFault('absent', f'the setting of {target.kb} names no offline copy: give --to FILE')
    path = Path(to or configured).absolute()
    path = path.parent.resolve() / path.name
    end_stopped_write(path)
    with session_of(target) as session:
        row, moment = present_copy(session, True), storage_state.now().isoformat(timespec='seconds')
        require_one_copy(target, path)
        original = session.one("SELECT content FROM kb_origin WHERE kind='file' AND name='original'")
        try:
            previous = require_export(target, path, original)
        except StoreFault as fault:
            if to is not None:
                raise
            raise StoreFault('receipt', f'{fault}. The original file of a switch stays as it is: give --to FILE') from None
        with session_state(session):
            revision, mark, identity = session.one('SELECT revision FROM kb_state'), state_mark(session), server_identity(session)
        require_known(target, session.profile, identity, revision, previous)
    held = fitting(path, previous)
    changes_route = route.route == 'postgresql-or-offline-copy' and route.fault is None and (configured is None or not store.same_file(path, [configured]) and
                                                                                              path != Path(configured).absolute())
    reply = dict(kb=target.kb, collection=target.collection, status='planned', saved=save, file=str(path), revision=revision, refreshed_at=None,
                 previous={name: held[name] for name in ('revision', 'refreshed_at')} if held else None, settings_changed=False)
    if not save:
        return dict(reply, tables=None, scope=None, operations=None)
    same = held and held.get('revision') == revision and held.get('state_mark') == mark and 'sha256' in held
    if same:
        # The server has just stated the revision of this file. The file stays, and its receipt gets the time.
        handle = held_folder(path)
        try:
            same = read_receipt(path) == previous       # another command can have replaced the file
            if same:
                receipt = {name: value for name, value in {**previous, **held}.items() if name != 'earlier'}
                replace_json(store.receipt_file(path), dict(receipt, refreshed_at=moment))
        finally:
            os.close(handle)
    if same:
        reply['status'] = 'unchanged'
    else:
        found = export(target, path, offline=True)
        reply.update({name: found[name] for name in ('kept_files', 'kept_files_reason', 'changed_file', 'changed_file_reason', 'fetched_rows') if name in found}, status='complete')
    receipt = read_receipt(path)
    scope = receipt.get('scope') or {}
    reply.update(revision=receipt['revision'], refreshed_at=receipt['refreshed_at'], scope=scope, operations=receipt.get('operations'), tables=scope.get('tables'),
                 **ready_for_an_outage(path))
    if changes_route:
        entry = target.storage.settings.get('collections', {}).get(target.kb)
        entry = dict(entry) if entry else dict(route=route.route, profile=route.profile, collection=route.collection)
        save_route(target, dict(entry, offline_copy=str(path)))
        reply['settings_changed'] = True
    elif route.route != 'postgresql-or-offline-copy':
        reply['note'] = f'the route {route.route} reads no offline copy. The route postgresql-or-offline-copy with offline_copy reads this file during an outage'
    return reply


@contextmanager
def session_state(session):
    """One read-only transaction with one state of the server."""
    session.run('BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY')
    yield
    session.run('COMMIT')


def server_identity(session):
    from postgres_store import IDENTITY, identity_digest
    from postgres_writer import form
    return identity_digest(session.one(form('SELECT ' + IDENTITY)))


def require_known(target, profile, identity, revision, previous):
    """Stop a refresh from another server, and from a server with an earlier state than the known one: the copy can be the only later state."""
    state = storage_state.ProfileState(profile)
    known = state.collection(target.collection)
    difference = state.difference(target.collection, identity, revision)
    if difference is None and not known.get('revision') and previous and storage_state.earlier(revision, previous.get('revision')):
        difference = 'revision', f"its revision {revision} is earlier than the revision {previous['revision']} of the offline copy"
    if difference:
        raise StoreFault(difference[0], (f'the server answers, but {difference[1]}. The offline copy stays as it is. The command kb/resources.py storage accept --kb {target.kb} --save takes '
                                         'the present server'))
    state.answered(target.collection, identity, revision, ends=False)
    state.test_now()


def ready_for_an_outage(path):
    """Read and index the file now, so that the first call of an outage waits for neither. A failure refuses nothing and is named."""
    from mcp_catalog import store_file_check
    from search_index import build_index
    store.file_digest(path)
    try:
        store_file_check(path)
        build_index(path)
    except (OSError, ValueError, sqlite3.Error) as error:
        return dict(word_index='absent', word_index_reason=str(error))
    return dict(word_index='ready')


def remove_parts(path):
    """Remove the unfinished receipts and records of an ended export to this path, and the unfinished file of an earlier program."""
    for file in path.parent.glob('.*.part*') if path.parent.is_dir() else ():
        found = re.fullmatch(rf'\.{{1,2}}{re.escape(path.name)}(?:\.writer\.json|\.copy\.json|\.changed-[0-9a-f]{{12}}\.jsonl)?\.(\d+)\.part(?:-journal|\.copy\.json(?:\.\d+\.part)?)?', file.name)
        if found and not running(int(found[1])):
            file.unlink(missing_ok=True)


def running(process):
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return False
    except (OSError, OverflowError):
        pass
    return True


def write_changes(session, db, held):
    """Bring the file, which holds the revision of its receipt, to the present revision with the rows that kb_change names since then.

    Return dict(counts={table: rows}, rows=count of the fetched rows), or None when only a complete copy can give the present state: the
    file has another content or comes from another generation, the tables, the refused records or the rights differ, or a count differs
    after the change. The server finds the changed keys and reads their rows."""
    import postgres_writer as writer
    import sqlite_forms
    from psycopg import sql
    if held is None or 'refused_records' not in (held.get('scope') or {}) or not session.one("SELECT has_table_privilege(t,'SELECT') AND NOT row_security_active(t) FROM to_regclass('kb_change') t"):
        return None
    generation, _, number = str(held.get('revision')).partition('.')
    present, _, last = session.one('SELECT revision FROM kb_state').partition('.')
    if generation != present or not number.isdecimal() or not last.isdecimal() or int(number) > int(last) or refused_count(session) or held['scope']['refused_records']:
        return None
    origin = {row['name']: (row['kind'], row['content']) for row in session.run("SELECT kind,name,content FROM kb_origin WHERE kind IN "
                                                                               "('table','virtual','index','view','trigger')")}
    shadow = shadow_tables(db)
    own = {name: text for name, text in db.execute('SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL') if name not in shadow and not name.startswith('sqlite_')}
    version = session.run("SELECT content FROM kb_origin WHERE name='user_version'")
    if own != {name: text for name, (_, text) in origin.items()} or db.execute('PRAGMA user_version').fetchone()[0] != int(version[0]['content'] if version else 0):
        return None
    since = ("FROM kb_change WHERE split_part(revision,'.',1)=%s AND split_part(revision,'.',2)::bigint > %s", [generation, int(number)])
    tables, found = read_layout(db)[0], {}
    for row in session.run('SELECT DISTINCT table_name ' + since[0], since[1]):
        table = tables.get(row['table_name'])
        if table is None:
            return None
        schema, name, keys = writer.quoted(session.schema), writer.quoted(table['name']), writer.note_columns(table)
        same = sql.SQL(' AND ').join(writer.form('t.{0} IS NOT DISTINCT FROM k.{0}', writer.quoted(key)) for key in keys)
        columns = sql.SQL(',').join(writer.form('{}.{}', sql.SQL(side), writer.quoted(column))
                                    for side, names in (('k', keys), ('t', writer.stored_names(table))) for column in names)
        found[table['name']] = keys, session.send(writer.form(
            'SELECT t IS NULL,{} FROM (SELECT DISTINCT record_key ' + since[0] + ' AND table_name=%s) c CROSS JOIN LATERAL jsonb_populate_record(NULL::{}.{}, c.record_key) k '
            'LEFT JOIN {}.{} t ON {}', columns, schema, name, schema, name, same), [*since[1], table['name']], rows=writer.driver().rows.tuple_row).fetchall()
    triggers = [name for name, (kind, _) in origin.items() if kind == 'trigger']
    for name in triggers:       # a trigger of the file would write rows of its own
        db.execute(f'DROP TRIGGER {one_database.quoted(name)}')
    for name, (keys, rows) in found.items():
        lite = [key if key == 'rowid' and tables[name]['rowid'] else sqlite_forms.lite(key) for key in keys]
        db.executemany(f"DELETE FROM {sqlite_forms.lite(name)} WHERE {' AND '.join(f'{key} IS ?' for key in lite)}", [row[1:1 + len(keys)] for row in rows])
    for name, (keys, rows) in found.items():
        names = writer.stored_names(tables[name])
        lite = [column if column == 'rowid' and tables[name]['rowid'] else sqlite_forms.lite(column) for column in names]
        db.executemany(f"INSERT INTO {sqlite_forms.lite(name)}({','.join(lite)}) VALUES({','.join('?' * len(lite))})", [row[1 + len(keys):] for row in rows if not row[0]])
    for name in triggers:
        db.execute(origin[name][1])
    counts = {name: db.execute(f'SELECT count(*) FROM {one_database.quoted(name)}').fetchone()[0] for name in tables}
    if any(session.one(writer.form('SELECT count(*) FROM {}.{}', writer.quoted(session.schema), writer.quoted(name))) != count for name, count in counts.items()):
        return None         # the complete copy corrects the file in this transaction
    if found:
        rebuild(db, {name: text for name, (kind, text) in origin.items() if kind == 'virtual' and name not in tables})
    return dict(counts=counts, rows=sum(len(rows) for _, rows in found.values()))


def write_file(session, db, *, trusted=False, record=None):
    """Bring the open transaction of db to the tables, the rows and the other objects of kb_origin, and write the rows only that differ.

    trusted: the receipt describes the file, so its word indexes belong to its rows. record: the ChangeRecord that takes each
    difference. Return ({table: rows}, count of the returned refused records)."""
    origin = [(row['kind'], row['name'], row['content']) for row in session.run('SELECT kind,name,content FROM kb_origin ORDER BY position')
              if row['kind'] in ('table', 'virtual', 'index', 'view', 'trigger')]
    wanted = {name: sql for _, name, sql in origin}

    def own():
        shadow = shadow_tables(db)
        return {name: (kind, sql) for kind, name, sql in db.execute('SELECT type,name,sql FROM sqlite_schema WHERE sql IS NOT NULL').fetchall()
                if name not in shadow and not name.startswith('sqlite_')}
    kinds = {name: 'table' if kind == 'virtual' else kind for kind, name, _ in origin}
    db.text_factory = one_database.text_of
    present, changed = own(), not trusted
    if record is not None:
        for name in sorted(present.keys() | wanted.keys()):
            (kind, one), other = present.get(name, (kinds.get(name), None)), wanted.get(name)
            if one != other:
                record.add('sqlite_schema', dict(type=kind, name=name), one and dict(sql=one), other and dict(sql=other))
    # A trigger would write rows of its own. A dropped table takes its indexes along.
    order = {'trigger': 0, 'view': 1, 'index': 2, 'table': 3}
    for name, (kind, sql) in sorted(present.items(), key=lambda item: order[item[1][0]]):
        if kind == 'trigger' or sql != wanted.get(name):
            if kind == 'table' and record is not None and one_database.holds_rows(name, sql):
                for row in one_database.rows_with_names(db, name):
                    record.add(name, row, row, None)
            db.execute(f'DROP {kind} IF EXISTS {one_database.quoted(name)}')
    present = own()
    for kind, name, sql in origin:
        if kind in ('table', 'virtual') and name not in present:
            db.execute(sql)
            changed = True
    counts, restored = {}, 0
    tables = read_layout(db)[0]
    db.execute('PRAGMA temp.cache_size=-65536')
    for name, table in tables.items():
        more, count = write_rows(session, db, table, name not in present, record)
        restored += count
        changed = changed or more
        counts[name] = db.execute(f'SELECT count(*) FROM {one_database.quoted(name)}').fetchone()[0]
    present = own()
    for kind, name, sql in origin:
        if kind in ('index', 'view', 'trigger') and name not in present:
            db.execute(sql)
    version = session.run("SELECT content FROM kb_origin WHERE name='user_version'")
    db.execute(f"PRAGMA user_version={int(version[0]['content'] if version else 0)}")
    db.text_factory = str
    if changed:
        rebuild(db, {name: sql for kind, name, sql in origin if kind == 'virtual' and name not in tables})
    return counts, restored


def write_rows(session, db, table, new, record):
    """Bring one table to the rows of the server and to its refused records. Return (True after a change, count of the refused records).

    The first pass notes the key of each equal row in a temporary table and then deletes each other row, so the second pass
    inserts the absent rows without a conflict of a unique column. new: the table has no row, and one pass is enough."""
    import postgres_writer as writer
    import sqlite_forms
    name, names, keys = table['name'], writer.stored_names(table), writer.order_columns(table)
    lite = lambda column: column if column == 'rowid' and table['rowid'] else sqlite_forms.lite(column)
    columns, places = ','.join(map(lite, names)), [names.index(key) for key in keys]
    where = ' AND '.join(f'{lite(key)}=?' for key in keys)
    select = f'SELECT {columns} FROM {sqlite_forms.lite(name)}'
    ident = lambda row: writer.row_text([row[place] for place in places])
    label = [names.index(column['name']) for column in table['columns'] if column['key']] or places
    named = lambda row: ({names[place]: row[place] for place in label}, {key: value for key, value in zip(names, row) if key != 'rowid' or label == places})
    noted = {}          # {key of a record: [key, earlier row, new row]}

    def note(row, side):
        if record is not None:
            key, values = named(row)
            noted.setdefault(writer.row_text(list(key.values())), [key, None, None])[side] = values

    def pages():
        with session.db.cursor(name='export', row_factory=writer.driver().rows.tuple_row) as cursor:
            cursor.itersize = writer.PAGE
            cursor.execute(writer.form('SELECT {} FROM {}.{} ORDER BY {}', writer.column_list(names), writer.quoted(session.schema), writer.quoted(name),
                                       writer.column_list(keys)))
            while found := cursor.fetchmany(writer.PAGE):
                yield found

    db.execute('CREATE TEMP TABLE IF NOT EXISTS equal_row(key TEXT PRIMARY KEY) WITHOUT ROWID')
    db.execute('DELETE FROM temp.equal_row')
    total = equal = 0
    if not new:
        for found in pages():
            total += len(found)
            same = [(ident(row),) for row in found if db.execute(f'{select} WHERE {where}', [row[place] for place in places]).fetchone() == row]
            equal += len(same)
            db.executemany('INSERT INTO temp.equal_row VALUES(?)', same)
    kept = lambda row: db.execute('SELECT 1 FROM temp.equal_row WHERE key=?', (ident(row),)).fetchone()
    gone = [] if new else [[row[place] for place in places] for row in db.execute(select) if not kept(row)]
    if record is not None:
        for key in gone:
            note(db.execute(f'{select} WHERE {where}', key).fetchone(), 1)
    db.executemany(f'DELETE FROM {sqlite_forms.lite(name)} WHERE {where}', gone)
    if new or equal < total:
        insert = f"INSERT INTO {sqlite_forms.lite(name)}({columns}) VALUES({','.join('?' * len(names))})"
        for found in pages():
            rows = found if new else [row for row in found if not kept(row)]
            db.executemany(insert, rows)
            total += len(rows) if new else 0
            for row in rows if record is not None else ():
                note(row, 2)
    restored = 0
    for row in session.run('SELECT record FROM kb_refused WHERE table_name=%s ORDER BY record_key', [name]):
        restored += return_record(db, name, table, names, json.loads(row['record']))
    if record is not None:
        for key, before, after in noted.values():
            if after is None:       # a refused record can stand in the file again
                found = db.execute(f"{select} WHERE {' AND '.join(f'{lite(column)} IS ?' for column in key)}", list(key.values())).fetchone()
                after = found and named(found)[1]
            if before != after:
                record.add(name, key, before, after)
    return bool(gone) or (total if new else equal < total) or restored > 0, restored


def stored_value(value):
    """The value of a refused record from its JSON form (postgres_writer.plain)."""
    if isinstance(value, dict):
        return bytes.fromhex(value['bytes']) if 'bytes' in value else bytes.fromhex(value['text_bytes'])
    return value


def return_record(db, name, table, names, record):
    """Write one refused record as the file held it. The record of the server stays when it has the key. Return the count of written records."""
    import sqlite_forms
    marks = ','.join('CAST(? AS TEXT)' if isinstance(record.get(column), dict) and 'text_bytes' in record[column] else '?' for column in names)
    values = [stored_value(record.get(column)) for column in names]
    columns = ','.join(column if place == 0 and table['rowid'] else sqlite_forms.lite(column) for place, column in enumerate(names))
    if table['rowid'] and db.execute(f'SELECT 1 FROM {sqlite_forms.lite(name)} WHERE rowid=?', values[:1]).fetchone():
        values[0] = db.execute(f'SELECT max(rowid)+1 FROM {sqlite_forms.lite(name)}').fetchone()[0]
    db.execute('PRAGMA ignore_check_constraints=ON')
    try:
        return db.execute(f'INSERT OR IGNORE INTO {sqlite_forms.lite(name)}({columns}) VALUES({marks})', values).rowcount
    finally:
        db.execute('PRAGMA ignore_check_constraints=OFF')


def rebuild(db, indexes):
    """Compute the word indexes of the file again from its records."""
    from relational import rebuild_index
    from resource_store import rebuild_resource_index
    for name, sql in indexes.items():
        if re.search(r"(?i)\bcontent\s*=\s*['\"]?\w", sql):
            db.execute(f'INSERT INTO "{name}"("{name}") VALUES(\'rebuild\')')
        elif name == 'statement_fts':
            rebuild_index(db)
        elif name == 'resource_fts':
            rebuild_resource_index(db)


def check_file(session, db, counted=False):
    """Compare the written content of an open transaction with the server: integrity, then each record.
    counted: write_changes wrote the changed records and compared the count of each table."""
    import postgres_writer as writer
    differences = []
    with session.unlimited():
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok' and not refused_count(session):
            raise StoreFault('server', 'the written content fails the integrity check of SQLite, so the file keeps its earlier content')
        if counted:
            return
        extra = {row['table_name'] for row in session.run('SELECT DISTINCT table_name FROM kb_refused')}
        for name, table in read_layout(db)[0].items():
            found = []
            compare_table(session, writer.TableSource(db, table), set(), found)
            differences += [text for text in found if not (name in extra and 'the server has no record' in text)]
    if differences:
        raise StoreFault('server', 'the server changed during the export, or the file differs. The file keeps its earlier content: ' + '; '.join(differences))


# The operation of a write command

class Settled(StoreFault):
    """The server holds the receipt of this operation already, so the command writes nothing. row: the last receipt."""

    def __init__(self, rows, reply=None):
        super().__init__('operation', 'the server holds the receipt of this operation')
        self.rows, self.reply = rows, reply        # reply: the reply of kb/parallel_store.py for both stores


class Operation:
    """One write command on the server: its ID, its local record until the answer, and its receipt in kb_operation."""

    def __init__(self, target, args):
        self.target, self.command, self.asked = target, args.action, args.operation_id
        if self.asked is not None and (not self.asked.strip() or len(self.asked) > 200 or not self.asked.isprintable()):
            raise ValueError('--operation-id takes a printable text of 1 to 200 characters')
        self.input = None
        self.args = args
        self.replayed, self.kept = None, False      # kb/parallel_store.py: the entry that runs again on the file; the local record that stays open for the file
        self.ident, self.record, self.begun, self.last, self.db, self.base, self.identity, self.parts = self.asked, None, False, None, None, None, None, False

    def look_for_open(self):
        """Take the ID of the open write with the same command, collection and input. A write without a server profile has none."""
        if self.target.profile_name is None:
            return
        self.input = input_digest(self.args)
        rows = [row for row in storage_state.open_writes(self.target.project, self.target.collection) if not row.get('unreadable')]
        self.record = next((row for row in rows if (row['operation_id'] == self.asked if self.asked else
                                                    (row.get('command'), row.get('input_sha256')) == (self.command, self.input))), None)
        self.ident = self.asked or (self.record['operation_id'] if self.record else uuid.uuid4().hex)
        if self.record:
            self.require_same(self.record.get('command'), self.record.get('input_sha256'))

    def fault(self, cause, text):
        fault = StoreFault(cause, text)
        fault.more = dict(operation_id=self.ident, **({'state': 'open'} if self.record else {}))
        return fault

    def require_same(self, command, digest):
        if (command, digest) != (self.command, self.input):
            raise self.fault('operation', f'the operation ID {self.ident} belongs to another write (command {command}) with another input: the command wrote nothing')

    def prepare(self, db):
        """Compare an open write with the present server, and stop when its receipt exists."""
        self.session, session = db.session, db.session
        self.identity = server_identity(session)
        record = self.record
        if record:
            if record.get('identity') and self.identity and record['identity'] != self.identity:
                raise self.fault('identity', (f'the write {self.ident} is open on another server: this command wrote nothing. Read its receipt there with settle, or '
                                              'give a new --operation-id for a write on the present server'))
        if present(session, 'kb_operation', session.schema):
            if record or self.asked:
                with session.transaction():         # an earlier transaction of this operation ends before the lock is free
                    self.require_new()
        else:
            from postgres_writer import OPERATION_TABLE, form, quoted
            with session.transaction():
                session.run(form(OPERATION_TABLE, quoted(session.schema)))
        if record and record.get('generation') != session.generation:
            rows = operation_rows(session, self.ident)
            if any(row['ended'] for row in rows):
                raise Settled(rows)
            raise self.fault('writer', (f"the write {self.ident} is open for the generation {record.get('generation')} of the writer, and the present one is "
                                        f'{session.generation}: this command wrote nothing. Read its receipt with settle, or give a new --operation-id'))

    @contextmanager
    def of(self, db, parts=False):
        """The transactions of the block belong to the operation. parts: several transactions, and a last one ends the operation."""
        if not getattr(db, 'server', False):
            yield
            return
        self.db, self.parts = db, parts
        db.operation = self
        yield
        if parts:
            db.start()
            self.receipt(self.session.one('SELECT revision FROM kb_state'), ended=True)
            db.commit()
            self.last = self.last or self.session.one('SELECT revision FROM kb_state')
        db.operation = None

    # Called by postgres_writer.ServerConnection

    def begin(self):
        """Store the local record before the first transaction."""
        if self.begun:
            return
        self.base = self.session.one('SELECT revision FROM kb_state')
        started = (self.record or {}).get('started_at') or storage_state.text_of(storage_state.now())
        self.stored = storage_state.begin_write(self.target.project, dict(
            operation_id=self.ident, command=self.command, kb=self.target.kb, collection=self.target.collection, identity=self.identity,
            generation=self.session.generation, input_sha256=self.input, base_revision=(self.record or {}).get('base_revision') or self.base, started_at=started))
        self.begun = True

    def require_new(self):
        rows = self.session.run('SELECT command,input_sha256,base_revision,revision,ended FROM kb_operation WHERE operation_id=%s ORDER BY committed_at', [self.ident])
        for row in rows[:1]:
            self.require_same(row['command'], row['input_sha256'])
        if any(row['ended'] for row in rows):
            raise Settled(rows)
        if self.last is None:       # with the lock of the collection, this is the revision before the change
            self.base = self.session.one('SELECT revision FROM kb_state')

    def receipt(self, revision, ended=None):
        self.session.run('INSERT INTO kb_operation(operation_id,command,input_sha256,base_revision,revision,ended) VALUES(%s,%s,%s,%s,%s,%s) '
                         'ON CONFLICT (operation_id,revision) DO UPDATE SET ended=EXCLUDED.ended', [
                             self.ident, self.command, self.input, self.base, revision, (not self.parts) if ended is None else ended])

    def committed(self, revision):
        self.last = revision

    # The end

    def settled(self, reply):
        """The end of a command whose write kb/parallel_store.py finds in both stores or in the journal."""
        return Settled([], reply)

    def end(self):
        if not self.kept:
            storage_state.end_write(self.target.project, self.ident)


WRITES = {}


def input_digest(args):
    """The SHA-256 of what a write command reads. The span files and the error lines of a folder belong to the command itself."""
    if args.action == 'publish':
        return storage_state.digest([args.action, file_sha256(args.file), args.audience, args.grant, args.release])
    if args.action != 'sources':
        return storage_state.digest([args.action, file_sha256(args.file), getattr(args, 'update', False), getattr(args, 'source_id', None)])
    files = [[path.relative_to(args.out).as_posix(), file_sha256(path)] for path in sorted(args.out.rglob('*')) if path.is_file()
             and path.relative_to(args.out).parts[0] not in ('spans', 'errors.jsonl', 'errors.md')]
    return storage_state.digest([args.action, file_sha256(args.source_list), args.domain, args.domain_label, files])


def written(target, args):
    """Run one write command. After a lost line, the receipt on the server decides on the reply."""
    operation = Operation(target, args)
    try:
        reply = WRITES[args.action](target, args, operation)
    except Settled as found:
        reply = found.reply or settled_reply(target, operation, found.rows)
    except StoreFault as fault:
        if fault.cause == 'operation' or fault.more:
            raise
        if fault.cause != 'outage':
            operation.end() if operation.begun else None
            raise
        reply = after_loss(target, operation, fault)
    except Exception:
        operation.end() if operation.begun else None        # the command answered with a fault, and the server took nothing back later
        raise
    if operation.begun or reply.get('settled') == 'committed':
        operation.end()
        if target.profile_name:
            storage_state.ProfileState(target.profile()).test_now()     # the next call reads this change
    return reply


def after_loss(target, operation, fault):
    """The reply from the receipt after a lost line, or the fault with the operation ID and its state."""
    ident = operation.ident
    if operation.last is not None and not operation.parts:         # the server answered the transaction, and a later statement lost the line
        return settled_reply(target, operation, [dict(revision=operation.last)], count=False)
    if operation.begun:
        found = None
        try:
            target.storage = target.storage.for_call()
            found = receipts(target, [ident], lock_seconds=target.profile()['connect_seconds'] or None)[ident]
        except StoreFault:
            pass
        if found and found['state'] == 'committed':
            return settled_reply(target, operation, found['rows'], changes=found['changes'])
    started = operation.begun or operation.record is not None
    text = (f'{fault}. The result of the write {ident} is open. Repeat the command, or run settle --kb {target.kb}: the receipt on the server decides, and '
            'no write happens twice' if started else f'{fault}. The command wrote nothing, and it keeps no input')
    if operation.begun and not operation.stored:
        text += '. The state folder of the user refused the local record: name the ID with --operation-id'
    raised = StoreFault('outage', text)
    raised.more = dict(operation_id=ident, state='open' if started else 'not_started')
    raise raised from None


def settled_reply(target, operation, rows, *, changes=None, count=True):
    """The reply of a write that a receipt answers."""
    revisions = [row['revision'] for row in rows]
    if changes is None and count:
        changes = receipts(target, [operation.ident])[operation.ident]['changes']
    return dict(kb=target.kb, copy='postgresql', operation_id=operation.ident, settled='committed', revision=revisions[-1], changes=changes)


def operation_rows(session, ident):
    """The receipts of an operation in each schema of the collection: a change of the writer leaves them in the earlier one."""
    from postgres_writer import form, quoted
    found = []
    for copy in copies(session):
        if present(session, 'kb_operation', copy['schema_name']):
            found += [dict(row, schema=copy['schema_name']) for row in session.run(form(
                'SELECT command,input_sha256,revision,ended FROM {}.kb_operation WHERE operation_id=%s ORDER BY committed_at,revision', quoted(copy['schema_name'])), [ident])]
    return found


def receipts(target, idents, *, lock_seconds=None):
    """{operation ID: state, rows and changes} from one server. The call writes no record.

    The lock of the collection is free when each earlier transaction ended, so an absent receipt then is a final answer."""
    from postgres_writer import form, quoted
    result = {}
    with session_of(target) as session:
        identity = server_identity(session)
        rows = {ident: operation_rows(session, ident) for ident in idents}
        final = all(any(row['ended'] for row in found) for found in rows.values())
        reason = None
        if not final:
            session.lock_seconds = session.lock_seconds if lock_seconds is None else lock_seconds
            try:
                with session.transaction():
                    rows = {ident: operation_rows(session, ident) for ident in idents}
                final = True
            except StoreFault as fault:
                if fault.cause == 'outage' or session.broken is not None:
                    raise
                reason = f'{fault}, so a transaction of the write can still run'
        for ident, found in rows.items():
            ended, changes = any(row['ended'] for row in found), {}
            for row in found:
                for change in session.run(form('SELECT table_name,upper(operation) AS operation,count(*) AS total FROM {}.kb_change WHERE revision=%s GROUP BY 1,2 '
                                               'ORDER BY 1,2', quoted(row['schema'])), [row['revision']]):
                    kinds = changes.setdefault(change['table_name'], {})
                    kinds[change['operation']] = kinds.get(change['operation'], 0) + change['total']
            result[ident] = dict(state='committed' if ended else 'open' if not final else 'partial' if found else 'not_committed', rows=found, changes=changes,
                                 identity=identity, **({'reason': reason} if reason and not ended else {}))
    return result


def settle(target, ident=None):
    """Read the receipt of each open write of this project and collection, and remove the local record of a known result."""
    import parallel_store
    both = parallel_store.settle(target, ident)
    records = {row['operation_id']: row for row in storage_state.open_writes(target.project, target.collection) if not parallel_store.is_entry(row)}
    chosen = list(records) if ident is None else [] if both else [ident]
    # An unreadable record has the name of its file. Only the ID of the user names its write.
    if ident is not None and ident not in records:
        held = records.get(storage_state.write_file(target.project, ident).stem, {})
        records = {ident: held} if held.get('unreadable') else {}
    found, cause = {}, None
    asked = [name for name in chosen if ident is not None or not records[name].get('unreadable')]
    if asked:
        try:
            found = receipts(target, asked)
        except StoreFault as fault:
            if ident is not None and ident not in records:
                raise
            cause = dict(cause=fault.cause, reason=str(fault))
    operations = both
    for name in chosen:
        record, result = records.get(name, {}), found.get(name)
        row = dict(operation_id=name, command=record.get('command'), state='open', revisions=[], changes={}, started_at=record.get('started_at'))
        if name not in asked:
            row['reason'] = 'the local record of this write is unreadable, and it stays: --operation-id with the ID of the write reads its receipt'
        elif result is None:
            row['reason'] = cause['reason']
        elif record.get('identity') and result['identity'] and record['identity'] != result['identity']:
            row['reason'] = 'the write belongs to another server than the one that answers now'
        else:
            row.update(state=result['state'], revisions=[item['revision'] for item in result['rows']], changes=result['changes'],
                       command=row['command'] or next((item['command'] for item in result['rows']), None), **({'reason': result['reason']} if 'reason' in result else {}))
            if row['state'] == 'not_committed' and record.get('unreadable'):
                row.update(state='open', reason=('this server holds no receipt of the write in this collection, and the unreadable local record does not name its '
                                                 'server and collection: repeat the command with this --operation-id'))
            if row['state'] in ('committed', 'not_committed') and name in records:
                storage_state.end_write(target.project, name)
        operations.append(row)
    return dict(kb=target.kb, collection=target.collection, operations=operations, open=sum(row['state'] in ('open', 'partial') for row in operations),
                **(cause or {}))


# Direct writes

@contextmanager
def server_writer(target, generation=None, update=False):
    """(ServerConnection, folder with the side files) of the active collection, or None when a file is the writer."""
    if target.profile_name is None:
        yield None
        return
    from postgres_writer import ServerConnection
    with session_of(target) as session:
        row = active_copy(session)
        if row is None:
            if not target.route.local:
                raise StoreFault('writer', (f'storage.json gives the route {target.route.route}, and the server holds no active collection '
                                            f'{target.collection}. The commands switch and create make one'))
            yield None
            return
        require_generation(generation, row['generation'])
        session.enter(row['schema_name'])
        session.generation = row['generation']
        with tempfile.TemporaryDirectory() as folder:
            for side in session.run("SELECT name,content FROM kb_origin WHERE kind='file' AND name<>'original'"):
                (Path(folder) / side['name']).write_text(side['content'], encoding='utf-8')
            yield ServerConnection(session, folder, 'update' if update else 'load'), Path(folder) / 'collection'


def require_generation(wanted, found):
    if wanted is not None and wanted != found:
        raise StoreFault('writer', f'the writer has the generation {found}, and the command asks for {wanted}: the command wrote nothing')


@contextmanager
def writer_of(target, args, operation, update=False):
    """(connection, path for the side files, reply parts) of the present writer: the server or the complete file."""
    import ontology
    import passages
    if target.route.route == 'parallel':
        import parallel_store
        with parallel_store.writer(target, args, operation, update) as found:
            yield found
        return
    operation.look_for_open()
    with server_writer(target, args.generation, update) as found:
        if found is not None:
            db, place = found
            passages.use_checks(passages.kb_checks(place))
            ontology.use_as_of(db, ontology.stated_as_of())
            reply = dict(copy='postgresql', generation=db.session.generation, operation_id=operation.ident)
            operation.prepare(db)
            if operation.record:        # the rules of the loader judge each record against the present state
                reply['base_revision'] = operation.record.get('base_revision')
            yield db, place, reply
            reply['revision'] = db.session.one('SELECT revision FROM kb_state')
            note = ontology.reasoning.run_note(db)
            if note:
                reply.update(note, derived_facts='the server computes no rules: the derived facts are those of the last run on a file')
            return
    path = target.file()
    store.require_writer(path)
    marker = store.read_writer(path)
    generation = marker['generation'] if marker else 0
    require_generation(args.generation, generation)
    passages.use_checks(passages.kb_checks(path))
    with closing(ontology.open_db(path, 'update' if update else 'load')) as db:
        ontology.use_as_of(db, ontology.stated_as_of())
        ontology.public_only(db)
        reply = dict(copy='complete_file', generation=generation, revision=None)
        if operation.asked:
            reply['operation_note'] = 'a file keeps no receipt of an operation, so --operation-id had no effect'
        yield db, path, reply
        reply.update(ontology.reasoning.run_note(db))
    ontology.keep_file_check(path)


def read_object(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError(f'{Path(path).name}: not a JSON object')
    return data


def load(target, args, operation):
    import ontology
    data = read_object(args.file)
    with writer_of(target, args, operation, args.update) as (db, _, reply):
        with db:
            ontology.settle_present(db)
        loader = ontology.RecordLoader(db)
        with operation.of(db):
            found = loader.load(data, args.error_log, args.source_id, args.file)
    lines = [] if args.error_log else [{name: line[name] for name in ('table', 'record_id', 'field', 'error', 'status')} for line in found['refused'] + found['waiting']]
    return dict(kb=target.kb, **reply, loaded=found['loaded'], stored=found['stored'], refused=len(found['refused']), waiting=len(found['waiting']),
                error_log=None if args.error_log is None else str(args.error_log), **({'errors': lines} if lines else {}),
                **{name: found[name] for name in ('closed_statements', 'skipped_dates') if name in found})


def withdraw(target, args, operation):
    import ontology
    data = read_object(args.file)
    with writer_of(target, args, operation) as (db, _, reply):
        if reply['copy'] == 'postgresql':
            ontology.create(db)         # the present form of the layer first: the change of the command is then one transaction
        with operation.of(db):
            if getattr(db, 'both', None):
                import parallel_store
                found = parallel_store.withdraw(db, data)
            else:
                found = ontology.withdraw(db, data)
    return dict(kb=target.kb, **reply, **found)


def correct_literal(target, args, operation):
    import ontology
    data = read_object(args.file)
    with writer_of(target, args, operation) as (db, _, reply), operation.of(db):
        found = ontology.correct_asserted_literal(db, data)
    return dict(found, kb=target.kb, **reply)


def sources(target, args, operation):
    import load_sources
    with writer_of(target, args, operation) as (db, place, reply):
        import ontology
        ontology.create(db)
        # The spans of an earlier run stay: step load compares the digest of each file with them.
        steps = ['seed', 'load'] if (args.out / load_sources.MAP_INDEX).is_file() else ['spans', 'seed', 'load']
        with operation.of(db, parts=True):
            found = load_sources.run(args.out, args.source_list, place, steps, domain=args.domain, domain_label=args.domain_label,
                                     connect=lambda: Kept(db))
        found.pop('database')
    return dict(found, kb=target.kb, **reply)


WRITES.update({'load': load, 'withdraw': withdraw, 'correct-literal': correct_literal, 'sources': sources})


class Kept:
    """A connection that load_sources.run closes and that the caller still needs."""

    def __init__(self, db):
        object.__setattr__(self, 'db', db)

    def close(self):
        pass

    def __getattr__(self, name):
        return getattr(self.db, name)

    def __setattr__(self, name, value):
        setattr(self.db, name, value)

    def __enter__(self):
        return self.db.__enter__()

    def __exit__(self, *error):
        return self.db.__exit__(*error)


# An empty collection, vectors and the state

def empty_layer(target, session, generation):
    """The empty tables of the present layer as the active collection, in the transaction of the caller."""
    import ontology
    import postgres_writer as writer
    import sqlite_forms
    texts = [text for name in ('schema.sql', 'ontology.sql') for text in sqlite_forms.script((writer.ROOT / name).read_text())]
    tables = {table['name']: table for text in texts if re.match(r'(?i)CREATE\s+TABLE', text) for table in [sqlite_forms.parse_table(text)]}
    kinds = [(re.match(r'(?i)CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX|VIEW)\s+(\w+)(?:\s+ON\s+(\w+))?', text), text) for text in texts]
    origin = [(found[1].lower(), found[2], text, place, found[3] or found[2]) for place, (found, text) in enumerate(kinds, 1) if found]
    new_schema(session, 'active')
    session.run('INSERT INTO kb_state VALUES(%s,%s,%s,%s)', [target.collection, 'postgresql', generation, f'{generation}.0'])
    writer.install(session, tables, tables, [row[2] for row in origin if row[0] == 'index'])
    write_origin(session, [*origin, ('pragma', 'user_version', str(ontology.SCHEMA_VERSION), 0, None)])
    session.run(writer.form('INSERT INTO {} VALUES(%s,%s,%s,NULL)', qualified(session, 'kb_collection')),
                [target.collection, session.schema, f'{generation}.0'])


def make_empty(target, session, generation, roles):
    """An empty active collection with the present layer."""
    import ontology
    import postgres_writer as writer
    prepare(session)
    with session.transaction():
        if active_copy(session) is not None:
            raise StoreFault('writer', f'another command made the collection {target.collection} during this call')
        empty_layer(target, session, generation)
        grant(session, roles)
    session.generation = generation
    db = writer.ServerConnection(session)
    ontology.use_as_of(db, None)
    ontology.create(db, {})


def select_both(target, args):
    """Give the collection the route parallel. An absent server collection starts empty: the command copies no record.

    The file keeps its write permission and gets no marker, because it stays a store that takes writes."""
    path = target.file(args.source)
    store.require_marker(path)
    with open_source(path, target.lock_seconds()), session_of(target) as session:      # a private file gives a fault here
        row = active_copy(session) if present(session, 'kb_collection') else None
        generation = row['generation'] if row else last_generation(session) + 1
        if args.save:
            if row is None:
                make_empty(target, session, generation, args.grant)
            elif args.grant:
                session.enter(row['schema_name'])
                with session.transaction():
                    grant(session, args.grant)
            entry = dict(route='parallel', profile=args.reader_profile or target.profile_name, collection=target.collection)
            save_route(target, {**entry, **({'file': str(path)} if args.source or target.route.file else {})})
        return dict(kb=target.kb, collection=target.collection, status='selected' if args.save else 'planned', route='parallel', file=str(path), generation=generation,
                    server='present' if row else 'created empty' if args.save else 'absent: --save creates it empty', copied=0, refused=0, saved=args.save)


def create(target, args):
    with session_of(target) as session:
        row = active_copy(session) if present(session, 'kb_collection') else None
        if row is not None:
            raise StoreFault('writer', f"the server holds the collection {target.collection} already (generation {row['generation']})")
        if target.catalogue_file is not None and target.catalogue_file.is_file() and target.route.local and not store.is_sample(
                target.catalogue_file, target.storage.samples):
            raise StoreFault('writer', f'{target.kb} has a file with its records: stage and switch bring them to the server')
        generation = last_generation(session) + 1
        if not args.save:
            return dict(kb=target.kb, collection=target.collection, status='planned', writer=None, generation=generation, revision=None, saved=False)
        make_empty(target, session, generation, args.grant)
        save_route(target, server_entry(target, None, 'postgresql', None))
        return dict(kb=target.kb, collection=target.collection, status='created', writer='postgresql', generation=generation,
                    revision=session.one('SELECT revision FROM kb_state'), **readers(session, target.storage.profiles), saved=True)


def vectors(target, args):
    """Take the vectors of an index file for the texts of the records of the server. A text without a vector is counted by kind.

    The command also gives the collection of an earlier program its present word index."""
    import struct
    import postgres_writer as writer
    import vector_index
    if not args.index.is_file():
        raise StoreFault('absent', f'{args.index.name}: no regular file')
    with closing(sqlite3.connect(args.index.resolve().as_uri() + '?mode=ro', uri=True)) as index, session_of(target) as session:
        copy = active_copy(session) or staged_copy(session)
        if copy is None:
            raise StoreFault('absent', f'the server holds no copy of the collection {target.collection}')
        session.enter(copy['schema_name'])
        session.generation = copy['generation'] if copy['writer'] == 'postgresql' else f"stage-{copy['generation']}"
        try:
            state = dict(index.execute('SELECT key,value FROM vector_state'))
            models = index.execute('SELECT model,size,count(*) FROM embedding GROUP BY model,size ORDER BY model,size').fetchall()
        except sqlite3.DatabaseError:
            raise StoreFault('schema', f'{args.index.name} is no vector index of kb/vector_index.py') from None
        if state.get('version') != vector_index.VERSION:
            raise StoreFault('schema', f'{args.index.name} has another version than this program reads')
        known = {row[0] for row in index.execute('SELECT DISTINCT digest FROM embedding')}
        facts, db = state.get('facts', 'all'), writer.ServerConnection(session)
        limits = {json.loads(state[key]).get('part_characters') for key in state if key.startswith('definition_text:')} - {None}
        parts, absent, reused = [], {}, 0
        for kind, ident, revision, title, body in vector_index.record_texts(db, vector_index.KINDS, facts):
            texts = (text for one in (body if isinstance(body, tuple) else (body,)) for text in vector_index.text_parts(title, one, *sorted(limits)[:1]))
            for part, text in enumerate(texts):
                value = hashlib.sha256(text.encode()).digest()[:16]
                parts.append((kind, ident, 0 if kind == 'media' else revision, part, value, facts))        # the revision of a media record is a digest
                if value in known:
                    reused += 1
                else:
                    absent[kind] = absent.get(kind, 0) + 1
        wanted = {row[4] for row in parts}
        if args.save:
            with session.unlimited(), session.transaction():
                # A collection whose layer takes no direct write gets its present word index here.
                held = server_admin.collection_rights(session, [name for name in db.tables if name not in writer.OWN_TABLES])
                if writer.present_form(session, db.execute, db.tables):
                    server_admin.carry_rights(session, held, writer.PRIVATE_TABLES)
                session.run('DELETE FROM kb_text_part')
                session.lines(writer.quoted('kb_text_part'), ('kind', 'id', 'revision', 'part', 'digest', 'facts'), parts)
                for model, size, _ in models:
                    definition = state.get(f'definition:{model}', '')
                    held = {bytes(row['digest']) for row in session.run('SELECT digest FROM kb_text_vector WHERE model=%s AND definition=%s AND size=%s',
                                                                        [model, definition, size])}

                    def rows():
                        for value, raw in index.execute('SELECT digest,value FROM embedding WHERE model=? AND size=? ORDER BY digest', (model, size)):
                            if value in wanted and value not in held:
                                yield model, definition, size, value, list(struct.unpack(f'<{size}e', raw))
                    session.lines(writer.quoted('kb_text_vector'), ('model', 'definition', 'size', 'digest', 'value'), rows())
    return dict(kb=target.kb, collection=target.collection, status='complete' if args.save else 'planned', saved=args.save, reused=reused, absent=absent,
                models=[dict(model=model, definition=state.get(f'definition:{model}'), size=size, vectors=count) for model, size, count in models])


def status(target, args):
    path = None
    try:
        path = target.file()
    except StoreFault:
        pass
    marker = store.read_writer(path) if path else None
    receipt = read_receipt(path) if path else None
    # During an open change only the server knows the writer.
    opened = marker is not None and marker['state'] == 'switching'
    result = dict(kb=target.kb, collection=target.collection, writer=None if opened else marker['writer'] if marker else 'sqlite' if path else None,
                  generation=marker.get('earlier_generation', 0) if opened else marker['generation'] if marker else 0, revision=None, staged=None, refused=0, changed_file=None, schemas=[],
                  file=str(path) if path else None, change_of_writer=marker['state'] if marker else None)
    if receipt is not None and receipt.get('collection') == target.collection and marker is not None and marker['writer'] == 'postgresql':
        result['changed_file'] = receipt.get('bytes') != path.stat().st_size or 'sha256' in receipt and receipt['sha256'] != file_sha256(path)
    if target.profile_name is None:
        return result
    with session_of(target) as session:
        rows = copies(session)
        result['schemas'] = [{name: row.get(name) for name in ('schema_name', 'state', 'writer', 'generation', 'revision')} for row in rows]
        active, staged = active_copy(session), next((row for row in rows if row['state'] == 'staged'), None)
        if active is not None:
            result.update(writer='postgresql', generation=active['generation'], revision=active['revision'])
        elif opened:
            result['writer'] = 'sqlite'
        if staged is not None:
            result['staged'] = 'complete' if staged['revision'] else 'partial'
        chosen = active or staged
        if chosen is not None:
            session.enter(chosen['schema_name'])
            result['refused'] = refused_count(session)
            if result['refused']:
                result['refused_records'] = session.run('SELECT table_name,record_key,column_name,cause,reason,tools FROM kb_refused ORDER BY 1,2')
        if active is not None:
            result.update(readers(session, target.storage.profiles))
    return result


# The command

def natural(text):
    value = int(text)
    if value < 0:
        raise ValueError(text)
    return value


def command_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--kb', required=True, metavar='ALIAS')
    common.add_argument('--profile', help='name of a profile in the user file engineering-skills/postgresql.json; default: the profile of the route')
    common.add_argument('--collection', help='ID of the collection on the server; default: the ID of the route, else the alias')
    common.add_argument('--config', type=Path, help='JSON object mapping KB aliases to database files, as for kb/resources.py mcp')
    common.add_argument('--data-root', type=Path, help='checkout with the canonical kb/ databases')
    commands = parser.add_subparsers(dest='action', required=True)

    def command(name, text, *options):
        one = commands.add_parser(name, help=text, parents=[common])
        for option in options:
            one.add_argument(*option[0], **option[1])
        return one

    source = ['--from'], dict(dest='source', type=Path, metavar='FILE', help='file of the collection; default: the file of the catalogue')
    operation = ['--operation-id'], dict(metavar='ID', help='name of this write; the same ID repeats a write without an answer. Default: the ID of the open write '
                                         'with the same input, else a new one')
    save = ['--save'], dict(action='store_true', help='write; without it the command shows the plan only')
    log = ['--error-log'], dict(type=Path, metavar='FILE', help='append one JSON line for each refused record')
    roles = ['--grant'], dict(action='append', default=[], metavar='ROLE', help='role that gets the right to read the records; repeatable')
    generation = ['--generation'], dict(type=natural, metavar='N', help='write only when the writer has this generation')
    command('stage', 'copy the file in batches', source, (['--batch-rows'], dict(type=natural, default=BATCH_ROWS, metavar='N', help=(
        f'rows of one batch; default {BATCH_ROWS}, and 0 gives one batch for each table'))), log,
            (['--media-root'], dict(type=Path, metavar='DIR', help='folder of the paths of the media references; without it the reply counts these paths and tests none')), save)
    command('compare', 'compare the file and the server', source)
    command('switch', 'change the writer', (['--to'], dict(required=True, choices=('postgresql', 'sqlite', 'parallel'), help='parallel: the file and the server take each write; no record is copied')), source,
            (['--file'], dict(type=Path, help='exported file that becomes the writer; for --to sqlite')),
            (['--route'], dict(choices=('postgresql', 'postgresql-or-offline-copy'), help='route of storage.json; default postgresql')),
            (['--reader-profile'], dict(metavar='NAME', help='profile that storage.json gets; default --profile')), roles,
            (['--grant-offline'], dict(action='append', default=[], metavar='ROLE', help='role that gets the rights of --grant and can keep an offline copy; repeatable')),
            log, save)
    command('export', 'write the present state of the server into a file', (['--to'], dict(required=True, type=Path, metavar='FILE')))
    command('refresh', 'bring the offline copy to the present state', (['--to'], dict(type=Path, metavar='FILE', help=(
        'file of the copy, and the new offline_copy of storage.json; default: the present offline copy when an export wrote it'))), save)
    command('settle', 'read the receipts of the writes without an answer', (['--operation-id'], dict(metavar='ID', help='one write, also without a local record')))
    command('create', 'make an empty collection on the server', roles, save)
    command('rights', 'give and remove the rights of roles on the collection', roles,
            (['--grant-offline'], dict(action='append', default=[], metavar='ROLE', help='role that gets the rights of --grant and can keep an offline copy; repeatable')),
            (['--grant-write'], dict(action='append', default=[], metavar='ROLE', help='role that gets the rights of --grant and can change records; repeatable')),
            (['--revoke'], dict(action='append', default=[], metavar='ROLE', help='role that loses each right on the collection, before the new rights; repeatable')), save)
    command('load', 'load ontology records', (['file'], dict(type=Path)), log, (['--source-id'], {}),
            (['--update'], dict(action='store_true', help='change stored records, as kb/ontology.py load --update')), generation, operation)
    command('withdraw', 'remove curated records with a reason', (['file'], dict(type=Path)), generation, operation)
    command('correct-literal', 'correct one literal', (['file'], dict(type=Path)), generation, operation)
    command('sources', 'load sources and passages', (['--out'], dict(type=Path, required=True, metavar='DIR')),
            (['--source-list'], dict(type=Path, required=True, metavar='FILE')), (['--domain'], {}), (['--domain-label'], {}), generation, operation)
    command('vectors', 'take stored vectors', (['--index'], dict(type=Path, required=True, metavar='FILE')), save)
    command('status', 'show the writer and the copies')
    return parser


def run(args):
    """(reply, exit code) of one command."""
    target = Target(args)
    if args.action == 'stage':
        reply = stage(target, target.file(args.source), batch_rows=args.batch_rows, error_log=args.error_log, media_root=args.media_root, save=args.save)
        return reply, int(bool(reply['refused']))
    if args.action == 'compare':
        path = target.file(args.source)
        with session_of(target) as session:
            copy = active_copy(session) or staged_copy(session)
            if copy is None:
                raise StoreFault('absent', f'the server holds no copy of the collection {target.collection}')
            if not copy['revision']:
                raise StoreFault('server', 'the staged copy is partial: run stage --save again')
            reply = compare(target, path, session, copy, both=target.route.route == 'parallel')
        return reply, int(reply['status'] == 'different')
    if args.action == 'switch':
        reply = {'postgresql': switch_to_server, 'sqlite': switch_to_file, 'parallel': select_both}[args.to](target, args)
        return reply, int(bool(reply['refused']) and args.to == 'postgresql')
    if args.action == 'export':
        return export(target, args.to), 0
    if args.action == 'refresh':
        return refresh(target, args.to, save=args.save), 0
    if args.action == 'settle':
        reply = settle(target, args.operation_id)
        return reply, int(bool(reply['open']))
    if args.action in WRITES:
        reply = written(target, args)
    else:
        reply = {'create': create, 'vectors': vectors, 'status': status, 'rights': rights}[args.action](target, args)
    if reply.get('settled'):
        return reply, 0
    refused = args.action == 'load' and (reply['refused'] or reply['waiting']) or args.action == 'sources' and reply.get('refused')
    return reply, int(bool(refused))


def main(argv=None):
    return answer(run, command_parser().parse_args(argv))


def answer(run, args):
    """Print the reply or the fault of a command, and return its exit code."""
    try:
        reply, code = run(args)
    except StoreFault as fault:
        print(json.dumps(dict(error=str(fault), cause=fault.cause, **fault.more), ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(json.dumps(dict(error=f'{error.args[0]} is missing' if isinstance(error, KeyError) else str(error), cause=None), ensure_ascii=False), file=sys.stderr)
        return 2
    except Exception as error:
        if type(error).__module__.partition('.')[0] != 'psycopg':
            raise
        from postgres_store import statement_fault      # its text names no host, user or value
        fault = statement_fault(args.profile or 'of the collection', error)
        print(json.dumps(dict(error=str(fault), cause=fault.cause)), file=sys.stderr)
        return 2
    print(json.dumps(reply, ensure_ascii=False, indent=2, default=str))
    return code


if __name__ == '__main__':
    sys.exit(main())

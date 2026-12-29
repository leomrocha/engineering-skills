"""Load, change of the writer and way back between a SQLite file and a PostgreSQL test server, with invented records.

tests/postgres_fixture.py names the variables of the server. Each test makes one database and its own roles, and removes them.
Each command runs in a fresh process of a disposable project.
"""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import postgres_fixture as fixture  # noqa: E402

import ontology  # noqa: E402

KB = 'software-engineering'
DRIVER = dict(PYTHONPATH=os.environ.get('PYTHONPATH', ''))
REASON = fixture.server_reason()
RECORDS = dict(
    domains=[dict(domain_id='d', label='Reliability')],
    entities=[dict(entity_id='ex:Retry', kind='class'), dict(entity_id='ex:Delay', kind='class'), dict(entity_id='ex:Pool', kind='class')],
    meanings=[dict(meaning_id='m-retry', entity_id='ex:Retry', domain_id='d', definition='A repeated request.', authority='domain_passage',
                   passage_id='psg-retry', definition_kind='textual')],
    forms=[dict(meaning_id='m-retry', written_form='second attempt', language='en', form_type='canonical', passage_id='psg-retry'),
           dict(meaning_id='m-retry', written_form='nouvel essai', language='fr', form_type='synonym', passage_id='psg-retry')],
    facts=[dict(triple=['ex:Retry', 'rdfs:subClassOf', 'ex:Delay'], object_kind='entity', passage_id='psg-retry'),
           dict(triple=['ex:Retry', 'rdfs:comment', 'valeur é ' + 'x' * 9000], object_kind='literal', language='fr', passage_id='psg-pool'),
           dict(triple=['ex:Pool', 'ex:limit', '20'], object_kind='literal', passage_id='psg-pool', annotations=dict(unit='connections'))])
LATER = dict(
    entities=[dict(entity_id='ex:Jitter', kind='class')],
    forms=[dict(meaning_id='m-retry', written_form='attempt two', language='en', form_type='synonym', passage_id='psg-retry')],
    facts=[dict(triple=['ex:Jitter', 'rdfs:subClassOf', 'ex:Delay'], object_kind='entity', passage_id='psg-retry'),
           dict(triple=['ex:Pool', 'ex:limit', '30'], object_kind='literal', passage_id='psg-b'),
           dict(triple=['ex:Lost', 'ex:states', 'x'], object_kind='literal', passage_id='absent')])


def base(path, name='software', rows=fixture.SOFTWARE):
    """A knowledge base with meanings, forms, facts of an entity, a subject with a further label and an alias."""
    fixture.knowledge_base(path, name, rows)
    if rows is fixture.SOFTWARE:
        with closing(ontology.open_db(path, 'load')) as db:
            ontology.load(db, RECORDS)
            db.execute("INSERT INTO subject(subject_id,name) VALUES('sub','Reliability')")
            db.execute("INSERT INTO subject_alias(subject_id,label,language) VALUES('sub','Fiabilité','fr')")
            db.execute("INSERT INTO statement_subject(statement_id,subject_id) VALUES('st-retry','sub')")
            db.commit()
    return path


def records(path):
    """{table: rows without the times of the rows} of a file."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
        db.text_factory, found = bytes, {}
        for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE '%_fts%' AND name NOT LIKE 'sqlite_%'").fetchall():
            name = name.decode()
            columns = [f'"{row[1].decode()}"' for row in db.execute(f'PRAGMA table_info("{name}")') if row[1] not in (b'_created_at', b'_last_updated_at', b'imported_at', b'created_at', b'updated_at')]
            rows = db.execute(f"SELECT {','.join(columns)} FROM \"{name}\"").fetchall()
            if rows:
                found[name] = sorted(map(repr, rows))
        return found


@unittest.skipIf(REASON, REASON)
class LoadCase(unittest.TestCase):
    maxDiff = 4000
    prefix = 'pg_04'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        fixture.Server.prefix, before = self.prefix, fixture.Server.prefix
        try:
            self.server = fixture.Server()
            self.addCleanup(self.server.close)
            self.writer, self.reader = self.server.writer(), self.server.role('reader')
        finally:
            fixture.Server.prefix = before
        self.project = self.new_project('one')
        self.file = self.project.complete

    def new_project(self, name, **changes):
        project = fixture.Project(self.folder / name)
        project.collection = KB if name == 'one' else name
        base(project.complete)
        self.team(project, **changes)
        return project

    def team(self, project=None, **changes):
        project = project or self.project
        project.profiles(team=self.server.profile(project.home, self.writer, **changes), readers=self.server.profile(project.home, self.reader))

    def command(self, *args, code=0, project=None):
        """The reply of one command, or the object of stderr for the exit code 2."""
        project = project or self.project
        place = args.index('--') if '--' in args else 1
        more = (() if '--profile' in args else ('--profile', 'team')) + (() if '--collection' in args else ('--collection', project.collection))
        done = project.run('kb/collection_load.py', *args[:place], '--kb', getattr(project, 'alias', KB), *more, *project.places(),
                           *args[place:], **DRIVER)
        self.assertEqual(done.returncode, code, (args, done.stdout[-1500:], done.stderr[-1500:]))
        return json.loads(done.stderr if code == 2 else done.stdout)

    def give(self, data, name='records.json'):
        path = self.folder / name
        path.write_text(json.dumps(data))
        return str(path)

    def switch(self, *args, code=0):
        return self.command('switch', '--to', 'postgresql', '--save', *args, code=code)

    def exported(self, name='export.sqlite3', project=None):
        path = self.folder / 'out' / name
        self.command('export', '--to', str(path), project=project)
        return path

    def sql(self, text, *values):
        """Rows of the server as its administrator."""
        cursor = self.server.db.execute(text, values or None)
        return cursor.fetchall() if cursor.description else None

    def schema(self):
        return self.sql('SELECT schema_name FROM engineering_skills.kb_copy ORDER BY 1')[-1][0]

    def change(self, *statements):
        with closing(sqlite3.connect(self.file)) as db, db:
            for text in statements:
                db.execute(text)

    def texts(self, path):
        """The texts of the word index of a file, by record: kb/search_index.py is the reference."""
        import search_index
        with closing(sqlite3.connect(path)) as db:
            return {(row[0], row[1]): row for row in search_index._documents(db)}


class Stage(LoadCase):
    def test_a_call_without_save_writes_nothing(self):
        before = sorted(self.folder.rglob('*'))
        reply = self.command('stage')
        self.assertEqual((reply['status'], reply['saved'], reply['refused']), ('planned', False, 0))
        self.assertEqual(reply['tables']['source_statement']['rows'], 6)
        self.assertEqual(self.command('switch', '--to', 'postgresql')['status'], 'planned')
        self.assertEqual(self.sql("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'kb\\_%'"), [(0,)])
        self.assertEqual(sorted(self.folder.rglob('*')), before)

    def test_three_subjects_give_equal_records_and_searches(self):
        notes = [(f'n{number}', f'Note {number} on a weld of {number} mm.', f'{number} mm') for number in range(40)]
        for name, rows in (('software', fixture.SOFTWARE), ('electrical', fixture.ELECTRICAL), ('notes', notes)):
            with self.subTest(name):
                path = base(self.folder / f'{name}.sqlite3', name, rows)
                staged = self.command('stage', '--from', str(path), '--collection', name, '--save')
                self.assertEqual((staged['status'], staged['tables']['kb_fact']['loaded'] >= len(rows)), ('complete', True))
                reply = self.command('compare', '--from', str(path), '--collection', name)
                self.assertEqual((reply['status'], reply['differences'], reply['searches']['different']), ('equal', [], 0))
                self.assertGreater(reply['searches']['compared'], 10)

    def test_a_repeated_stage_writes_the_changed_batches_only(self):
        self.command('stage', '--batch-rows', '2', '--save')
        self.assertEqual(self.command('stage', '--batch-rows', '2', '--save')['batches']['written'], 0)
        self.change("UPDATE source_statement SET scope='changed' WHERE statement_id='st-pool'", "DELETE FROM term_alias",
                    "DELETE FROM kb_fact WHERE fact_id='fact-b'",
                    "INSERT INTO source_statement SELECT 'st-aa',section_id,statement_kind,'One more.',scope,limits,status,acquisition,NULL,NULL,NULL "
                    "FROM source_statement WHERE statement_id='st-b'")
        reply = self.command('stage', '--batch-rows', '2', '--save')
        self.assertTrue(0 < reply['batches']['written'] < reply['batches']['unchanged'], reply['batches'])
        self.assertEqual(self.command('compare')['status'], 'equal')

    def test_a_record_that_moves_to_another_batch_loads(self):
        self.command('stage', '--batch-rows', '2', '--save')
        self.change("UPDATE kb_namespace SET prefix='zz' WHERE prefix=(SELECT min(prefix) FROM kb_namespace)")
        self.assertEqual(self.command('stage', '--batch-rows', '2', '--save')['refused'], 0)
        self.assertEqual(self.command('compare')['status'], 'equal')

    def test_a_lost_line_leaves_a_partial_copy_that_the_next_call_completes(self):
        for mark in (b'"kb_fact"', b'COPY "kb_search_text"', b'src_source_passage'):
            with self.subTest(mark):
                name = hashlib.sha256(mark).hexdigest()[:6]
                relay = fixture.SilentRelay((self.server.host, self.server.port), mark)
                self.addCleanup(relay.close)
                self.team(port=relay.port, connect_seconds=fixture.SILENCE, statement_seconds=fixture.SILENCE)
                fault = self.command('stage', '--collection', name, '--batch-rows', '2', '--save', code=2)
                self.assertEqual(fault['cause'], 'outage')
                relay.close()
                self.team()
                self.assertNotEqual(self.command('status', '--collection', name)['staged'], 'complete')
                self.command('compare', '--collection', name, code=2)
                self.assertEqual(self.command('stage', '--collection', name, '--batch-rows', '2', '--save')['status'], 'complete')
                self.assertEqual(self.command('compare', '--collection', name)['status'], 'equal')

    def test_a_refused_record_is_named_and_stops_no_good_record(self):
        self.change("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                    "SELECT 'st-nul',section_id,statement_kind,'a'||char(0)||'b',scope,limits,status,acquisition FROM source_statement LIMIT 1",
                    "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                    "SELECT 'st-bytes',section_id,statement_kind,CAST(x'ff41' AS TEXT),scope,limits,status,acquisition FROM source_statement LIMIT 1",
                    "UPDATE src_source_passage SET ordinal='first' WHERE passage_id='psg-b'",
                    "PRAGMA ignore_check_constraints=ON", "UPDATE kb_fact SET object_kind='wrong' WHERE fact_id='fact-a1'",
                    "INSERT INTO source_document(document_id,issuer,title) VALUES(NULL,'i','no key')",
                    "INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('lost','en','no-statement','sec-b')")
        log = self.folder / 'errors.jsonl'
        reply = self.command('stage', '--error-log', str(log), '--save', code=1)
        found = {(row['table_name'], row['cause']) for row in self.command('status')['refused_records']}
        self.assertEqual(found, {('source_statement', 'nul'), ('source_statement', 'encoding'), ('src_source_passage', 'type'), ('kb_fact', 'check')})
        self.assertEqual(len(log.read_text().splitlines()), reply['refused'], 4)
        self.assertEqual({json.loads(line)['status'] for line in log.read_text().splitlines()}, {'refused'})
        self.assertEqual((reply['tables']['source_statement'], reply['broken_references']['term_alias.statement_id']),
                         (dict(rows=8, loaded=6, refused=2), 1))
        self.assertEqual(reply['tables']['source_document'], dict(rows=2, loaded=2, refused=0))
        self.assertEqual(self.command('compare')['differences'], [])
        # The change of the writer goes on, and the way back returns the refused records.
        switched = self.switch(code=1)
        self.assertEqual((switched['status'], switched['refused']), ('switched', 4))
        path = self.exported()
        self.assertEqual(records(path), records(self.file))

    def test_a_sample_a_private_file_and_an_absent_file_are_refused(self):
        self.file.with_name('mini-ontology.sqlite3').write_bytes(self.file.read_bytes())
        self.assertEqual(self.command('stage', '--from', str(self.file.with_name('mini-ontology.sqlite3')), '--save', code=2)['cause'], 'sample')
        self.assertEqual(self.command('stage', '--from', str(self.folder / 'none.sqlite3'), '--save', code=2)['cause'], 'absent')
        self.change('CREATE TABLE private_record(record_id TEXT PRIMARY KEY)')
        self.assertEqual(self.command('stage', '--save', code=2)['cause'], 'permission')
        self.assertEqual(self.sql("SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'kb\\_%'"), [(0,)])

    def test_a_table_of_another_program_loads_and_returns(self):
        self.change('CREATE TABLE "Own Table"("key one" INTEGER PRIMARY KEY, "select" REAL, raw BLOB, note TEXT DEFAULT \'none\')',
                    "INSERT INTO \"Own Table\" VALUES(5,1.5,x'00ff','a'),(9,-0.25,NULL,NULL)",
                    'CREATE INDEX "own index" ON "Own Table"("select")', 'CREATE TABLE plain(a TEXT, b INTEGER)',
                    "INSERT INTO plain(rowid,a,b) VALUES(3,'x',1),(8,'x',1)", 'CREATE TABLE word(a TEXT PRIMARY KEY) WITHOUT ROWID')
        self.assertEqual(self.switch()['status'], 'switched')
        self.assertEqual(records(self.exported()), records(self.file))


    def test_a_refused_record_in_a_long_list_does_not_stop_the_switch(self):
        """The list tools give 200 records in the comparison: a refused one moves a later record into the page of the server."""
        for count, places in ((201, (3,)), (2500, (0, 150, 2499))):
            with self.subTest(count):
                project = self.new_project(f'n{count}')
                with closing(sqlite3.connect(project.complete)) as db, db:
                    db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) VALUES(?,?,'states',?,'literal',"
                                   "'asserted','psg-pool')", ((f'a{n:05}', f'part {n}', f'v{n}' + '\0' * (n in places)) for n in range(count)))
                reply = self.command('switch', '--to', 'postgresql', '--save', project=project, code=1)
                self.assertEqual((reply['status'], reply['refused'], reply['compared']['different']), ('switched', len(places), 0))

    def test_a_missing_record_of_the_server_stays_a_difference(self):
        import collection_load
        file = [f'r{n}' for n in range(5000)]
        page = lambda offset: file[offset:offset + collection_load.STEP]
        self.assertTrue(collection_load.rest_of_list(page, [name for name in file if name != 'r3'][:200]))
        for wrong in (['r2', 'r1'], ['r1', 'other'], file + ['r1']):
            self.assertFalse(collection_load.rest_of_list(page, wrong))
        # A refused record of a table that no list reads explains no shorter list.
        self.change('CREATE TABLE own(a TEXT)', "INSERT INTO own VALUES('a'||char(0))")
        self.command('stage', '--save', code=1)
        schema = self.schema()
        self.sql("SET engineering_skills.generation='stage-0'")
        self.sql(f"DELETE FROM {schema}.kb_fact WHERE fact_id='fact-b'")
        self.assertIn('facts: the search', ' '.join(self.command('compare', code=1)['differences']))

    def test_tables_that_the_server_cannot_hold_stop_no_other_table(self):
        long = 'c' * 70
        self.change('CREATE TABLE gen(a INTEGER, b INTEGER GENERATED ALWAYS AS (a+1))', f'CREATE TABLE cut({long}1 TEXT, {long}2 TEXT)',
                    f'CREATE TABLE {long}1(a TEXT)', f'CREATE TABLE {long}2(a TEXT)', 'CREATE TABLE own(ctid TEXT)')
        reply = self.command('stage', '--save')
        self.assertEqual({row['name'] for row in reply['not_copied'] if row['kind'] == 'table'}, {'gen', 'cut', f'{long}2', 'own'})
        self.assertEqual(self.command('stage', '--save')['batches']['written'], 0)
        self.assertEqual(self.command('compare')['status'], 'equal')
        fault = self.switch(code=2)
        self.assertEqual((fault['cause'], 'gen' in fault['error']), ('schema', True))

    def test_values_and_names_of_other_programs_load_and_return(self):
        long = 'long_' * 15
        self.change('CREATE TABLE "my % tab"("a%s" TEXT PRIMARY KEY, "100%" REAL)', "INSERT INTO \"my % tab\" VALUES('x%',1.5),('y',NULL)",
                    'CREATE TABLE price(id INTEGER PRIMARY KEY AUTOINCREMENT, price DECIMAL(10,2) CHECK(price>0), day DATE CHECK(day>0), big NUMERIC UNIQUE, whole NUMERIC)',
                    "INSERT INTO price VALUES(1,12.5,'2026-01-01',9007199254740993,1),(2,13,NULL,2,2)",
                    'CREATE TABLE last(id INTEGER PRIMARY KEY, v TEXT)', "INSERT INTO last VALUES(-5,'m'),(7,'z'),(9223372036854775807,'max')",
                    f'CREATE TABLE names({long} TEXT)', f'CREATE INDEX {long}index ON names({long})', 'ANALYZE')
        self.assertEqual(self.command('stage', '--save')['refused'], 0)
        self.change("INSERT INTO names VALUES('more')")
        reply = self.command('stage', '--save')
        self.assertIn(('price', 'check'), {(row['name'], row['kind']) for row in reply['not_copied']})
        # A fraction in a column of whole numbers begins the copy again with another type.
        self.change('UPDATE price SET whole=0.25 WHERE id=1')
        self.assertEqual(self.command('stage', '--save')['refused'], 0)
        self.assertEqual(self.command('compare')['differences'], [])
        self.assertEqual(self.switch()['status'], 'switched')
        self.sql("SET engineering_skills.generation='1'")
        self.sql("SET engineering_skills.revision='1.9'")
        self.assertEqual(self.sql(f"INSERT INTO {self.schema()}.last(id,v) VALUES(8,'next') RETURNING rowid"), [(8,)])
        self.sql(f'DELETE FROM {self.schema()}.last WHERE id=8')
        path = self.exported()
        self.assertEqual(records(path), records(self.file))

    def test_a_whole_number_that_a_fraction_type_cannot_hold_is_refused(self):
        self.change('CREATE TABLE price(v NUMERIC)', 'INSERT INTO price VALUES(9007199254740993),(0.5)')
        self.assertEqual(self.command('stage', '--save', code=1)['refused'], 1)
        self.assertEqual(self.switch(code=1)['status'], 'switched')
        self.assertEqual(records(self.exported()), records(self.file))

    def test_the_files_that_records_name_are_counted_and_the_absent_ones_named(self):
        import media_reference
        root = self.folder / 'media'
        (root / 'a').mkdir(parents=True)
        (root / 'a/one.png').write_bytes(b'x')
        with closing(ontology.open_db(self.file, 'load')) as db, db:
            for name in ('a/one.png', 'a/none.png', None):
                media_reference.add_reference(db, dict(provider='other', record_id=str(name), revision='1', canonical_uri='https://example.org/x', media_type='image',
                                                       mime_type='image/png', title='t', observed_at='2026-01-01T00:00:00Z', passage_id='psg-b',
                                                       **({'local_path': name} if name else {})), root)
            db.execute("INSERT INTO media_reference SELECT 'out',provider,'out',revision,canonical_uri,media_uri,source_page_uri,media_type,mime_type,title,language,"
                       "duration_ms,creator,license_name,license_uri,attribution,observed_at,source_statement_id,passage_id,'../'||local_path,locator_json,"
                       "metadata_json,NULL,NULL FROM media_reference WHERE local_path='a/one.png'")
        self.file.with_name('here.pdf').write_text('x')
        self.file.with_name('sources.jsonl').write_text('{"id":"S1","path":"here.pdf"}\n{"id":"S2","path":"gone.pdf"}\n{"id":"S3"}\n')
        reply = self.command('stage')['attachments']
        self.assertEqual(reply['counts'], {'media_reference': dict(named=3, present=0, absent=0, not_tested=3),
                                           'sources.jsonl': dict(named=2, present=1, absent=1, not_tested=0)})
        reply = self.command('stage', '--media-root', str(root), '--save')['attachments']
        self.assertEqual(reply['counts']['media_reference'], dict(named=3, present=1, absent=2, not_tested=0))
        self.assertEqual({row['record_id'] for row in reply['without_file'] if row['place'] == 'sources.jsonl'}, {'S2'})
        self.assertIn('out', {row['record_id'] for row in reply['without_file']})
        self.assertNotIn(str(self.folder), json.dumps(reply))


class Search(LoadCase):
    def test_each_kind_of_direct_write_keeps_the_search_texts(self):
        """The server after a load, against the texts of kb/search_index.py for the file with the same change."""
        self.switch()
        self.command('load', self.give(LATER), code=1)
        self.command('withdraw', self.give(dict(reason='wrong form', forms=[dict(meaning_id='m-retry', written_form='nouvel essai', language='fr')])))
        path = self.exported()
        self.assertEqual(self.command('compare', '--from', str(path))['status'], 'equal')
        stored = {}
        for kind, ident, text in self.sql(f'SELECT kind,id,text FROM {self.schema()}.kb_search_text'):
            stored.setdefault((kind, ident), []).append(text)
        import search_index
        for ident, row in self.texts(path).items():
            words = {word for value in row[2:] if isinstance(value, str) for word in search_index._normalize(value).split()}
            held = {word for text in stored.get(ident, ()) for word in text.split()}
            self.assertLessEqual(held, words | held)
            if ident[0] in ('statement', 'fact', 'passage'):
                self.assertTrue(held, ident)
        fact = self.sql(f"SELECT fact_id FROM {self.schema()}.kb_fact WHERE subject='ex:Retry' AND object='ex:Delay'")[0][0]
        self.assertIn('attempt two', stored['fact', fact])
        self.assertNotIn('nouvel essai', stored['fact', fact])

    def test_a_changed_subject_name_changes_the_texts_of_its_statements(self):
        self.switch()
        import postgres_writer
        session = self.session()
        with closing(postgres_writer.ServerConnection(session)) as db:
            db.execute("UPDATE subject SET name='Dependability' WHERE subject_id='sub'")
            db.execute("DELETE FROM subject_alias")
            db.commit()
        found = {row[0] for row in self.sql(f"SELECT text FROM {self.schema()}.kb_search_text WHERE id='st-retry' AND field='subject'")}
        self.assertEqual(found, {'dependability'})

    def session(self, generation=1):
        import postgres_writer
        profile = dict(self.server.profile(self.folder, self.writer))
        path = self.folder / 'config/engineering-skills'
        path.mkdir(parents=True, exist_ok=True)
        (path / 'postgresql.json').write_text(json.dumps(dict(version=1, profiles=dict(team=profile))))
        import collection_store
        before = os.environ.get('XDG_CONFIG_HOME')
        os.environ['XDG_CONFIG_HOME'] = str(self.folder / 'config')
        self.addCleanup(lambda: os.environ.pop('XDG_CONFIG_HOME') if before is None else os.environ.__setitem__('XDG_CONFIG_HOME', before))
        return postgres_writer.WriteSession(collection_store.server_profile('team', collection_store.read_profiles()), KB, self.schema(), generation)

    def test_the_reader_gives_equal_replies_for_the_file_and_the_server(self):
        calls = [(tool, dict(kb=KB, **args)) for tool in ('statements', 'passages', 'facts') for args in ({}, dict(limit=2, offset=1), dict(term='retry'),
                                                                                                         dict(term='FIABILITÉ'), dict(term='absent'))]
        calls += [('fact_record', dict(kb=KB, id='fact-a1')), ('statement_source', dict(kb=KB, id='st-pool')), ('passage_source', dict(kb=KB, id='psg-b'))]
        with self.project.session(**DRIVER) as call:
            file = [call(name, **args)['result'] for name, args in calls]
        self.switch('--grant', self.reader, '--reader-profile', 'readers')
        with self.project.session(**DRIVER) as call:
            replies = [call(name, **args) for name, args in calls]
        for (name, args), one, reply in zip(calls, file, replies):
            with self.subTest(name=name, args=args):
                self.assertEqual(reply['copy']['name'], 'postgresql')
                self.assertNotIn('absent_fields', reply)
                self.assertEqual(one, reply['result'])


class Writer(LoadCase):
    def test_the_file_takes_no_write_after_the_switch(self):
        mode = self.file.stat().st_mode & 0o777
        self.assertEqual(self.switch()['generation'], 1)
        done = self.project.run('kb/ontology.py', '--db', str(self.file), 'load', self.give(LATER), '--per-record', '--error-log', str(self.folder / 'log.jsonl'))
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn('PostgreSQL is the writer', done.stderr)
        with closing(sqlite3.connect(self.file)) as db, self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
            db.execute('DELETE FROM kb_fact')
        self.assertEqual(self.file.stat().st_mode & 0o777, mode & ~0o222)
        self.assertEqual(self.command('status')['changed_file'], False)
        self.assertEqual(self.switch()['generation'], 1)

    def test_the_profile_sets_the_wait_for_another_writer(self):
        self.switch()
        self.team(lock_seconds=1)
        with closing(fixture.connect(self.server.database)) as other:
            other.autocommit = False
            other.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [f'engineering_skills {self.project.collection}'])
            fault = self.command('load', self.give(LATER, 'waiting.json'), code=2)
            self.assertEqual(fault['cause'], 'server')
            self.assertIn('another writer holds the collection for more than 1 s', json.dumps(fault))
            self.assertEqual(self.command('status')['writer'], 'postgresql')        # a read waits for no writer
            other.rollback()
        self.team(lock_seconds=0)
        self.assertEqual(self.command('load', self.give(LATER, 'waiting.json'), code=1)['loaded']['facts'], 2)       # LATER holds one wrong record

    @staticmethod
    def held(path):
        """True when another process holds the lock file."""
        with path.open('a') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def test_a_switch_between_the_check_and_the_lock_of_a_file_command_stops_its_write(self):
        seed = self.folder / 'seed.json'
        seed.write_text(json.dumps(dict(evidence=[], rules=[])))
        switch = [sys.executable, '-B', str(fixture.ROOT / 'kb/collection_load.py'), 'switch', '--kb', KB, '--profile', 'team', '--collection',
                  self.project.collection, *self.project.places(), '--to', 'postgresql', '--save']
        before = self.file.read_bytes()
        for command in (('kb/knowledge.py', '--db', str(self.file), 'build', '--seed', str(seed)), ('kb/catalog.py', '--db', str(self.file), 'reindex')):
            with self.subTest(script=command[0]):
                running = self.project.between(switch, *command, **DRIVER)
                out, error = running.communicate(timeout=fixture.LIMIT)
                self.assertNotEqual(running.returncode, 0, out)
                self.assertIn('PostgreSQL is the writer', error)
                self.assertEqual(self.file.read_bytes(), before)
                state = self.command('status')
                self.assertEqual((state['writer'], state['changed_file']), ('postgresql', False))
                # The next command starts from the state of before the switch.
                Path(str(self.file) + '.writer.json').unlink()
                self.file.chmod(0o644)
                self.project.settings.unlink(missing_ok=True)

    def test_an_open_write_to_the_file_ends_before_the_switch(self):
        with closing(sqlite3.connect(self.file, isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE source_statement SET scope='late' WHERE statement_id='st-b'")
            self.team(lock_seconds=0.2)
            self.switch(code=2)
            self.assertFalse(Path(str(self.file) + '.writer.json').exists())
            self.team(lock_seconds=0)
            running = subprocess.Popen(
                [sys.executable, '-B', str(fixture.ROOT / 'kb/collection_load.py'), 'switch', '--kb', KB, '--profile', 'team', *self.project.places(), '--to',
                 'postgresql', '--save'], cwd=self.project.root, env=self.project.environment(**DRIVER), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            while running.poll() is None and not self.held(Path(str(self.file) + '.source-batch.lock')):
                time.sleep(0.01)
            # The process has its lock file, and its next step needs the write lock that this test holds.
            self.assertIsNone(running.poll())
            self.assertFalse(Path(str(self.file) + '.writer.json').exists())
            db.execute('COMMIT')
        out, error = running.communicate(timeout=fixture.LIMIT)
        self.assertEqual(json.loads(out)['status'], 'switched', error)
        self.assertEqual(self.sql(f"SELECT scope FROM {self.schema()}.source_statement WHERE statement_id='st-b'"), [('late',)])

    def test_a_writer_of_an_earlier_generation_is_refused_in_the_loader_and_in_plain_sql(self):
        import psycopg
        self.switch()
        schema = self.schema()
        with psycopg.connect(host=self.server.host, port=self.server.port, dbname=self.server.database, user=self.writer, password=self.server.word,
                             sslmode='disable', autocommit=True) as db:
            for text in (f"DELETE FROM {schema}.kb_fact", f"UPDATE {schema}.source_statement SET scope='x'", f'TRUNCATE {schema}.term_alias'):
                with self.assertRaises(psycopg.Error) as caught:
                    db.execute(text)
                self.assertEqual(caught.exception.sqlstate, 'ES001')
        self.assertEqual(self.command('load', self.give(LATER), '--generation', '7', code=2)['cause'], 'writer')
        self.assertEqual(self.command('status')['revision'], '1.0')

    def test_a_loader_that_waits_during_the_way_back_writes_nothing(self):
        import postgres_writer
        from collection_store import StoreFault
        self.switch()
        session = Search.session(self)
        with closing(postgres_writer.ServerConnection(session)) as late:
            late.execute('SELECT count(*) FROM kb_fact')
            path = self.exported()
            self.command('switch', '--to', 'sqlite', '--file', str(path), '--save')
            before = self.sql(f'SELECT count(*) FROM {self.schema()}.kb_fact')
            with self.assertRaises(StoreFault) as caught:
                ontology.RecordLoader(late).load(LATER)
            self.assertEqual(caught.exception.cause, 'writer')
        self.assertEqual(self.sql(f'SELECT count(*) FROM {self.schema()}.kb_fact'), before)

    def test_an_interrupted_switch_goes_on_or_returns_the_file(self):
        import collection_load
        marker = Path(str(self.file) + '.writer.json')
        # The command ended before the server changed.
        collection_load.write_marker(self.file, KB, 'postgresql', 1, 'switching', file_mode=0o644, earlier_generation=0)
        self.file.chmod(0o444)
        done = self.project.run('kb/ontology.py', '--db', str(self.file), 'load', self.give(LATER), '--per-record', '--error-log', str(self.folder / 'log.jsonl'))
        self.assertEqual((done.returncode, 'did not end' in done.stderr), (2, True))
        self.assertEqual(self.switch()['status'], 'switched')
        # The command ended after the change of the server and before the files.
        state = json.loads(marker.read_text())
        self.assertEqual(state['state'], 'done')
        marker.write_text(json.dumps(dict(state, state='switching')))
        Path(str(self.file) + '.copy.json').unlink()
        self.project.settings.unlink()
        self.assertEqual(self.switch()['generation'], 1)
        self.assertEqual(json.loads(marker.read_text())['state'], 'done')
        self.assertEqual(json.loads(self.project.settings.read_text())['collections'][KB]['route'], 'postgresql')

    def test_the_status_of_a_switch_that_ended_before_the_server_changed(self):
        import collection_load
        self.command('stage', '--save')
        collection_load.write_marker(self.file, KB, 'postgresql', 1, 'switching', file_mode=0o644, earlier_generation=0)
        reply = self.command('status')
        self.assertEqual((reply['writer'], reply['generation'], reply['change_of_writer']), ('sqlite', 0, 'switching'))
        self.switch()
        collection_load.write_marker(self.file, KB, 'postgresql', 1, 'switching', file_mode=0o644, earlier_generation=0)
        reply = self.command('status')
        self.assertEqual((reply['writer'], reply['generation']), ('postgresql', 1))

    def test_the_file_answers_as_offline_copy_during_an_outage(self):
        self.switch('--route', 'postgresql-or-offline-copy')
        relay = fixture.Relay((self.server.host, self.server.port))
        self.addCleanup(relay.close)
        self.team(port=relay.port)
        self.assertEqual(self.project.call('facts', dict(kb=KB), **DRIVER)['copy']['name'], 'postgresql')
        relay.close()
        reply = self.project.call('facts', dict(kb=KB), **DRIVER)
        self.assertEqual((reply['copy']['name'], reply['copy']['revision']), ('offline_copy', '1.0'))
        self.assertEqual(self.command('load', self.give(LATER), code=2)['cause'], 'outage')

    def test_a_file_with_a_write_ahead_log(self):
        self.change('PRAGMA journal_mode=WAL')
        self.assertEqual(self.switch()['status'], 'switched')
        self.assertEqual(self.command('compare')['status'], 'equal')
        self.assertEqual(records(self.exported()), records(self.file))

    def test_a_refused_switch_gives_the_file_its_mode_back(self):
        mode = self.file.stat().st_mode & 0o777
        fault = self.switch('--grant', 'es_no_such_role', code=2)
        self.assertEqual(fault['cause'], 'permission')
        self.assertFalse(Path(str(self.file) + '.writer.json').exists())
        self.assertEqual(self.file.stat().st_mode & 0o777, mode)
        self.change("UPDATE source_statement SET scope='again'")
        self.assertEqual(self.switch()['status'], 'switched')

    def test_an_unreadable_marker_refuses_a_write(self):
        Path(str(self.file) + '.writer.json').write_text('{}')
        done = self.project.run('kb/ontology.py', '--db', str(self.file), 'load', self.give(LATER), '--per-record', '--error-log', str(self.folder / 'log.jsonl'))
        self.assertEqual((done.returncode, 'unreadable' in done.stderr), (2, True))

    def test_a_reader_gets_only_the_rights_of_the_grant(self):
        import psycopg
        self.assertEqual(self.switch()['readers'], [])
        schema = self.schema()
        reply = self.switch('--grant', self.reader)
        self.assertEqual((reply['readers'], reply['other_readers']), (['readers'], 0))
        other = self.server.role('other')
        reply = self.switch('--grant', other)
        self.assertEqual((reply['readers'], reply['other_readers']), (['readers'], 1))
        for text in (json.dumps(reply), json.dumps(self.command('status')), json.dumps(self.switch('--grant', 'es_no_such_role', code=2))):
            for name in (self.reader, other, self.writer, 'es_no_such_role'):
                self.assertNotIn(name, text)
        with psycopg.connect(host=self.server.host, port=self.server.port, dbname=self.server.database, user=self.reader, password=self.server.word,
                             sslmode='disable', autocommit=True) as db:
            self.assertEqual(db.execute(f'SELECT count(*) FROM {schema}.source_statement').fetchone(), (6,))
            for text in (f'SELECT * FROM {schema}.kb_refused', f'SELECT * FROM {schema}.kb_origin', f'SELECT * FROM {schema}.kb_change',
                         f'DELETE FROM {schema}.kb_fact', f"SET engineering_skills.generation='1'; DELETE FROM {schema}.kb_fact"):
                with self.subTest(text), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    db.execute(text)
        self.assertEqual(self.command('load', self.give(LATER), '--profile', 'readers', code=2)['cause'], 'permission')

    def test_no_text_names_the_server(self):
        self.team(password=None)
        fault = json.dumps(self.command('stage', '--save', code=2))
        for text in (self.server.word, self.server.database, self.writer, self.server.host):
            self.assertNotIn(text, fault)


class TwoFiles(LoadCase):
    """The earlier SQLite file and the offline copy of one collection. PostgreSQL is the one writer, and storage.json names the
    one file that the catalogue readers use without the server."""

    def setUp(self):
        super().setUp()
        self.switch('--route', 'postgresql-or-offline-copy')
        self.before = self.file.read_bytes()
        self.copy = self.folder / 'copies/software.sqlite3'
        self.command('refresh', '--to', str(self.copy), '--save')
        self.command('load', self.give(LATER), code=1)          # LATER holds one wrong record
        self.command('refresh', '--save')

    def write(self, path):
        return self.project.run('kb/ontology.py', '--db', str(path), 'load', self.give(dict(entities=[dict(entity_id='ex:Late', kind='class')]), 'direct.json'))

    def line(self, path):
        done = self.project.run('kb/ontology.py', '--db', str(path), 'counts')
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stderr.splitlines()[0]) if done.stderr else None

    def test_neither_file_takes_a_write_and_each_reader_names_the_server(self):
        content = self.copy.read_bytes()
        self.assertEqual(self.file.read_bytes(), self.before)
        for path, role in ((self.file, 'earlier file'), (self.copy, 'offline copy')):
            with self.subTest(role):
                done = self.write(path)
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn('PostgreSQL is the writer', done.stderr)
                row = self.line(path)
                self.assertEqual((row['role'], row['not_read'], row['collection'], row['command']),
                                 (role, 'postgresql', KB, f'kb/collection_load.py refresh --kb {KB} --save'))
        # The markers stay on the computer of the switch. The setting alone decides for another clone.
        for path in (self.file, self.copy):
            Path(str(path) + '.writer.json').unlink()
            self.assertEqual(self.write(path).returncode, 2)
        self.assertEqual((self.file.read_bytes(), self.copy.read_bytes()), (self.before, content))

    def test_the_catalogue_reads_the_server_and_without_it_the_offline_copy(self):
        relay = fixture.Relay((self.server.host, self.server.port))
        self.addCleanup(relay.close)
        self.team(port=relay.port)
        with self.project.session(**DRIVER) as call:
            reply = call('facts', kb=KB, term='jitter')
        self.assertEqual((reply['copy']['name'], reply['copy']['revision']), ('postgresql', '1.1'))
        relay.close()
        with self.project.session(**DRIVER) as call:
            other = call('facts', kb=KB, term='jitter')
        self.assertEqual((other['copy']['name'], other['copy']['revision']), ('offline_copy', '1.1'))
        self.assertIn('ex:Jitter', json.dumps(other['result']))         # the earlier file does not hold this fact
        self.assertNotIn('ex:Jitter', json.dumps(sorted(map(str, records(self.file)['kb_fact']))))

    def test_after_the_way_back_the_copy_is_the_one_writer(self):
        self.command('switch', '--to', 'sqlite', '--file', str(self.copy), '--save')
        self.assertIsNone(self.line(self.copy))
        self.assertEqual(self.write(self.copy).returncode, 0)
        for state in ('with its marker', 'in another clone'):
            with self.subTest(state):
                done = self.write(self.file)
                self.assertEqual(done.returncode, 2)
                self.assertIn(str(self.copy), done.stderr)
                self.assertEqual(self.line(self.file)['not_read'], str(self.copy))
            Path(str(self.file) + '.writer.json').unlink(missing_ok=True)
        self.assertEqual(self.file.read_bytes(), self.before)


class WayBack(LoadCase):
    def test_the_exported_file_holds_each_change_and_becomes_the_writer(self):
        self.switch()
        self.assertEqual(self.command('load', self.give(LATER), code=1)['revision'], '1.1')
        self.command('withdraw', self.give(dict(reason='wrong form', forms=[dict(meaning_id='m-retry', written_form='attempt two', language='en')])))
        path = self.exported()
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE subject='ex:Jitter' AND object='ex:Delay'").fetchone(), (1,))
            self.assertEqual(db.execute('SELECT count(*) FROM hist_record_withdrawal').fetchone(), (2,))
            stored = lambda source: {row[0]: row[1] for row in source.execute('SELECT name,sql FROM sqlite_schema WHERE sql IS NOT NULL')}
            with closing(sqlite3.connect(self.file)) as old:
                self.assertEqual(stored(db), stored(old))
        # The export is a copy until the switch.
        self.assertIn('PostgreSQL is the writer', self.project.run('kb/ontology.py', '--db', str(path), 'load', self.give(LATER), '--per-record', '--error-log', str(self.folder / 'log.jsonl')).stderr)
        reply = self.command('switch', '--to', 'sqlite', '--file', str(path), '--save')
        self.assertEqual((reply['writer'], reply['generation']), ('sqlite', 2))
        self.assertEqual(self.command('load', self.give(LATER), code=1)['copy'], 'complete_file')
        self.assertEqual(self.command('status')['file'], str(path))
        self.assertEqual(self.project.run('kb/ontology.py', '--db', str(self.file), 'load', self.give(LATER)).returncode, 2)
        with self.project.session(**DRIVER) as call:
            self.assertIn('ex:Jitter', json.dumps(call('facts', kb=KB, term='jitter')))
        # The collection returns to the server with a higher generation.
        self.assertEqual(self.switch()['generation'], 3)

    def test_a_change_after_the_export_stops_the_way_back(self):
        self.switch()
        path = self.exported()
        self.command('load', self.give(LATER), code=1)
        self.assertEqual(self.command('switch', '--to', 'sqlite', '--file', str(path), '--save', code=2)['cause'], 'receipt')
        self.assertEqual(self.command('status')['writer'], 'postgresql')
        self.command('switch', '--to', 'sqlite', '--file', str(self.exported()), '--save')
        self.assertEqual(self.command('status')['writer'], 'sqlite')

    def test_an_interrupted_way_back_goes_on(self):
        self.switch()
        path = self.exported()
        marker = Path(str(path) + '.writer.json')
        before, settings = marker.read_text(), self.project.settings.read_text()
        self.command('switch', '--to', 'sqlite', '--file', str(path), '--save')
        marker.write_text(before)
        self.project.settings.write_text(settings)
        self.assertEqual(self.command('load', self.give(LATER), code=2)['cause'], 'writer')
        reply = self.command('switch', '--to', 'sqlite', '--file', str(path), '--save')
        self.assertEqual((reply['writer'], reply['generation']), ('sqlite', 2))
        self.assertEqual(self.command('load', self.give(LATER), code=1)['copy'], 'complete_file')

    def test_an_export_that_ended_between_its_files_runs_again(self):
        self.switch()
        code = ('import sys,os; sys.path.insert(0, sys.argv[1]); import collection_load as c; real=os.replace\n'
                'def replace(a, b):\n    real(a, b)\n    if str(b).endswith(sys.argv[2]): os._exit(9)\n'
                'c.os.replace=replace; c.main(sys.argv[3:])')
        for step in ('.copy.json', '.writer.json'):
            for earlier in (False, True):
                with self.subTest(step, earlier=earlier):
                    path = self.folder / 'out' / f'e{step[1:5]}{earlier}.sqlite3'
                    if earlier:
                        self.command('export', '--to', str(path))
                    done = subprocess.run([sys.executable, '-B', '-c', code, str(fixture.ROOT / 'kb'), step, 'export', '--kb', KB, '--profile', 'team',
                                           *self.project.places(), '--to', str(path)], cwd=self.project.root, env=self.project.environment(**DRIVER))
                    # The program writes the marker inside the transaction, and the file holds no content before the commit.
                    self.assertEqual((done.returncode, path.exists()), (9, earlier or step == '.writer.json'))
                    other = path.with_name(f'.{path.name}.{os.getpid()}.part')
                    other.write_text('an export that runs')
                    self.assertEqual(self.command('export', '--to', str(path))['status'], 'complete')
                    self.assertEqual([file for file in path.parent.glob('.*') if path.name in file.name], [other])
                    self.assertEqual(records(path), records(self.file))
        self.assertEqual(self.command('switch', '--to', 'sqlite', '--file', str(path), '--save')['writer'], 'sqlite')

    def test_an_export_names_the_files_that_it_keeps(self):
        self.file.with_name('kb.json').write_text('{"domain":"one"}')
        self.file.with_name('checks.json').write_text('{}')
        self.switch()
        out = self.folder / 'out'
        out.mkdir()
        (out / 'kb.json').write_text('{"domain":"another"}')
        reply = self.command('export', '--to', str(out / 'e.sqlite3'))
        self.assertEqual((reply['kept_files'], 'folder of its own' in reply['kept_files_reason']), (['kb.json'], True))
        self.assertEqual([(out / name).read_text() for name in ('kb.json', 'checks.json')], ['{"domain":"another"}', '{}'])
        self.assertEqual(self.command('export', '--to', str(self.folder / 'new/e.sqlite3'))['kept_files'], [])

    def test_an_export_replaces_no_other_file(self):
        self.switch()
        other = self.folder / 'other.sqlite3'
        other.write_text('mine')
        for path in (other, self.file):
            self.assertEqual(self.command('export', '--to', str(path), code=2)['cause'], 'receipt')
        self.assertEqual(other.read_text(), 'mine')
        self.assertEqual(self.command('switch', '--to', 'sqlite', '--file', str(self.file), '--save', code=2)['cause'], 'receipt')


class DirectWrites(LoadCase):
    """The same commands on a file and on the server give equal records."""

    def setUp(self):
        super().setUp()
        self.other = self.new_project('two')
        self.switch()

    def same(self):
        self.assertEqual(records(self.exported(f'e{len(list(self.folder.rglob("e*.sqlite3")))}.sqlite3')), records(self.other.complete))

    def both(self, *args, code=0):
        server, file = self.command(*args, code=code), self.command(*args, code=code, project=self.other)
        self.assertEqual((server.pop('copy'), file.pop('copy')), ('postgresql', 'complete_file'))
        plain = lambda reply: {key: value for key, value in reply.items() if key not in ('generation', 'revision', 'derived_facts', 'operation_id')}
        self.assertEqual(plain(server), plain(file))
        return server

    def test_load(self):
        reply = self.both('load', self.give(LATER), code=1)
        self.assertEqual((reply['loaded']['facts'], reply['refused'], reply['revision']), (2, 1, '1.1'))
        self.same()
        self.assertEqual(self.both('load', self.give(LATER), code=1)['revision'], '1.1')

    def test_rules_contradictions_ends_and_updates(self):
        rule = dict(rule_id='kb:r1', version=1, kind='kb', condition='c', action='a', passage_id='psg-retry', head=['?x', 'ex:p', '?y'],
                    body=[['?x', 'ex:q', '?z'], ['?z', 'ex:q', '?y']])
        self.both('load', self.give(dict(rules=[rule], facts=[
            dict(triple=['ex:Pool', 'ex:limit', '25'], object_kind='literal', passage_id='psg-retry', valid_from='2020-01-01', valid_until='2021-01-01')])))
        self.both('load', self.give(dict(rules=[dict(rule, rule_id='kb:r2', body=[['x']])])), code=1)
        self.both('load', '--update', self.give(dict(meanings=[dict(RECORDS['meanings'][0], definition='A request that a client sends again.')])))
        self.same()
        self.assertEqual({row[0] for row in self.sql(f"SELECT object FROM {self.schema()}.kb_fact WHERE predicate='ex:limit'")}, {'20', '25'})

    def test_a_text_that_the_server_cannot_hold_is_one_refused_record(self):
        reply = self.command('load', self.give(dict(facts=[dict(triple=['ex:Pool', 'ex:note', 'a\0b'], object_kind='literal', passage_id='psg-b'),
                                                           dict(triple=['ex:Pool', 'ex:note', 'good'], object_kind='literal', passage_id='psg-b')])), code=1)
        self.assertEqual((reply['loaded'], reply['refused']), ({'facts': 1}, 1))
        self.assertIn('NUL', reply['errors'][0]['error'])

    def test_withdraw_and_correct_literal(self):
        self.both('withdraw', self.give(dict(reason='wrong form', forms=[dict(meaning_id='m-retry', written_form='nouvel essai', language='fr')])))
        self.same()
        fact = self.sql(f"SELECT fact_id FROM {self.schema()}.kb_fact WHERE object='20'")[0][0]
        self.both('correct-literal', self.give(dict(fact_id=fact, passage_id='psg-pool', before='20', after='21', reason='misread digit', source_evidence='page 2')))
        self.same()
        self.assertEqual(self.command('correct-literal', self.give(dict(fact_id=fact)), code=2)['cause'], None)

    def test_a_layer_without_a_present_column_gets_it_and_an_earlier_form_is_named(self):
        path = base(self.folder / 'earlier.sqlite3')
        with closing(sqlite3.connect(path)) as db, db:
            for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='view'").fetchall():
                db.execute(f'DROP VIEW {name}')
            db.execute('ALTER TABLE kb_meaning DROP COLUMN definitions')
            db.execute('DROP TABLE src_passage_link')
        self.command('switch', '--to', 'postgresql', '--from', str(path), '--collection', 'earlier', '--save')
        self.assertEqual(self.command('load', self.give(LATER), '--collection', 'earlier', code=1)['loaded']['facts'], 2)
        self.command('export', '--to', str(self.folder / 'out/earlier.sqlite3'), '--collection', 'earlier')
        with closing(ontology.open_db(self.folder / 'out/earlier.sqlite3', 'read')) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_meaning WHERE definitions LIKE '%repeated%'").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_schema WHERE name IN ('src_passage_link','entity_definition')").fetchone(), (2,))
        path = base(self.folder / 'old.sqlite3')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("ALTER TABLE kb_meaning ADD COLUMN definition_status TEXT")
        self.command('switch', '--to', 'postgresql', '--from', str(path), '--collection', 'old', '--save')
        fault = self.command('withdraw', self.give(dict(reason='r')), '--collection', 'old', code=2)
        self.assertEqual((fault['cause'], 'definition_status' in fault['error']), ('schema', True))

    def test_a_table_of_an_earlier_version_takes_the_present_values(self):
        path = base(self.folder / 'earlier.sqlite3')
        forms = dict(source_statement=[('statement_kind TEXT CHECK', 'statement_kind TEXT NOT NULL CHECK')], tmp_build_term_candidate=[
            ('method TEXT CHECK', 'method TEXT NOT NULL CHECK'), ('occurrences INTEGER', 'occurrences INTEGER NOT NULL DEFAULT 1')], kb_entity=[
            ('kind TEXT CHECK', 'kind TEXT NOT NULL CHECK'), (ontology.NEW_ENTITY_KIND_CHECK, ontology.OLD_ENTITY_KIND_CHECK)], kb_meaning=[
            ('definition_kind TEXT CHECK', "definition_kind TEXT NOT NULL DEFAULT 'textual' CHECK")])
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('PRAGMA writable_schema=ON')
            for table, changes in forms.items():
                text = db.execute('SELECT sql FROM sqlite_schema WHERE name=?', (table,)).fetchone()[0]
                for present, before in changes:
                    self.assertEqual(text.count(present), 1, (table, present))
                    text = text.replace(present, before)
                db.execute('UPDATE sqlite_schema SET sql=? WHERE name=?', (text, table))
        plain = self.folder / 'plain/earlier.sqlite3'
        plain.parent.mkdir()
        plain.write_bytes(path.read_bytes())
        self.command('switch', '--to', 'postgresql', '--from', str(path), '--collection', 'earlier', '--save')
        data = dict(entities=[dict(entity_id='ex:states', kind='rdf_property'), dict(entity_id='ex:Open', kind=None)],
                    meanings=[dict(RECORDS['meanings'][0], meaning_id='m-open', entity_id='ex:Open', definition='Not closed.', definition_kind=None)],
                    candidates=[dict(document_id='doc-software', term='second try', language='en')])
        self.assertEqual(self.command('load', self.give(data), '--collection', 'earlier')['loaded'], dict(entities=2, meanings=1, candidates=1))
        self.assertEqual(self.command('withdraw', self.give(dict(reason='r', candidates=[dict(term='second try')])), '--collection', 'earlier')['removed'],
                         dict(tmp_build_term_candidate=1))
        out = self.folder / 'out/earlier.sqlite3'
        self.command('export', '--to', str(out), '--collection', 'earlier')
        with closing(ontology.open_db(plain, 'load')) as db:
            ontology.load(db, data)
            ontology.withdraw(db, dict(reason='r', candidates=[dict(term='second try')]))
        self.assertEqual(records(out), records(plain))

    def out_folder(self):
        out = self.folder / 'extracted'
        (out / 'docling').mkdir(parents=True)
        (out / 'spans/maps').mkdir(parents=True)
        text = '{"fixture":"a stored extraction"}'
        (out / 'docling/S-1.json').write_text(text)
        digest = hashlib.sha256(text.encode()).hexdigest()
        (out / 'manifest.json').write_text(json.dumps(dict(files=[dict(id='S-1', file='s.html', docling='docling/S-1.json', docling_sha256=digest)])))
        (out / 'spans/S-1.json.spans.json').write_text(json.dumps(dict(text_sha256=digest, spans=[
            dict(ordinal=0, passage_id='psg:S-1:0001', locator='#/texts/0 p.6', span_sha256=hashlib.sha256(b'a seat').hexdigest())])))
        (out / 'spans/maps/_index.json').write_text('{}')
        (self.folder / 's.html').write_text('<p>a seat</p>')
        import acquire
        acquire.write_source_list(self.folder / 'sources.jsonl', [dict(id='S-1', path='s.html', publisher='Issuer', edition='1', url='https://example.org/s')])
        return ['--out', str(out), '--source-list', str(self.folder / 'sources.jsonl')]

    def test_sources_of_a_stored_extraction(self):
        args = ['sources', *self.out_folder(), '--domain', 'd', '--domain-label', 'Reliability']
        reply = self.both(*args)
        self.assertEqual(self.sql(f"SELECT locator FROM {self.schema()}.src_source_passage WHERE passage_id='psg:S-1:0001'"), [('#/texts/0 p.6',)], reply)
        self.same()
        revision = self.command('status')['revision']
        self.assertEqual(self.both(*args)['revision'], revision)

    def test_a_connection_that_opened_before_another_added_a_table(self):
        """Both connections read the tables before the first one adds them, as two loops that start at one time."""
        import discovery
        import postgres_writer
        script = discovery.SCHEMA.read_text(encoding='utf-8')
        with closing(postgres_writer.ServerConnection(Search.session(self))) as one, closing(postgres_writer.ServerConnection(Search.session(self))) as two:
            for db in (one, two):
                with db:
                    db.update_layer(script)
                db.execute("INSERT INTO kb_namespace(prefix,iri) VALUES(?,?)", (f'p{id(db)}', f'urn:{id(db)}'))
                db.commit()
                self.assertIn('discovery_record', db.names)
        self.assertEqual(self.sql(f"SELECT count(*) FROM {self.schema()}.kb_origin WHERE name='discovery_record'"), [(1,)])

    def test_two_first_loops_at_one_time(self):
        import test_ingest_loop as inputs
        running = []
        for number in range(2):
            work, name = self.folder / f'work{number}', f'L{number}'
            for part in ('pages', 'records'):
                (work / part).mkdir(parents=True)
            listing = work / 'sources.jsonl'
            listing.write_text(json.dumps(dict(id=name, path='s.pdf', title='Title', publisher='Issuer', edition='1', url='https://example.org/',
                                               language='en', sha256=inputs.SHA)) + '\n')
            (work / f'pages/{name}.jsonl').write_text(json.dumps(inputs.page(name)) + '\n')
            data = inputs.records(name, entity=f'ex:Gear{number}', label=f'gear {number}', facts=[(f'ex:Gear{number}', 'rdfs:subClassOf', 'ex:Retry')])
            for row in data['meanings']:
                row['domain_id'] = 'd'
            (work / f'records/{name}.records.json').write_text(json.dumps(data))
            (work / f'records/{name}.done').touch()
            running.append(subprocess.Popen(
                [sys.executable, '-B', str(fixture.ROOT / 'kb/ingest_loop.py'), '--kb', KB, *self.project.places(), '--work', str(work), '--source-list',
                 str(listing), '--error-log', str(work / 'errors.jsonl'), '--once'], cwd=self.project.root, env=self.project.environment(**DRIVER), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        for process in running:
            _, error = process.communicate(timeout=fixture.LIMIT)
            self.assertEqual(process.returncode, 0, error)
        self.assertEqual(self.sql(f"SELECT count(*) FROM {self.schema()}.kb_fact WHERE subject IN ('ex:Gear0','ex:Gear1') AND object='ex:Retry'"), [(2,)])
        self.assertEqual(self.command('compare', '--from', str(self.exported()))['status'], 'equal')

    def test_the_loop_of_the_source_batches(self):
        import test_ingest_loop as inputs
        for number, project in enumerate((self.project, self.other)):
            work = project.home / 'work'
            for name in ('pages', 'records'):
                (work / name).mkdir(parents=True)
            listing = self.folder / 'loop.jsonl'
            listing.write_text(''.join(json.dumps(dict(id=f'S{i}', path=f's{i}.pdf', title=f'Title {i}', publisher='Issuer', edition='1',
                                                       url='https://example.org/', language='en', sha256=inputs.SHA)) + '\n' for i in range(3)))
            for i in range(3):
                (work / f'pages/S{i}.jsonl').write_text(json.dumps(inputs.page(f'S{i}')) + '\n' + json.dumps(inputs.page(f'S{i}', 2)) + '\n')
                data = inputs.records(f'S{i}', entity=f'ex:Gear{i}', label=f'gear {i}', facts=[(f'ex:Gear{i}', 'rdfs:subClassOf', 'ex:Retry')])
                for row in data['meanings']:
                    row['domain_id'] = 'd'
                (work / f'records/S{i}.records.json').write_text(json.dumps(data))
                (work / f'records/S{i}.done').touch()
            run = lambda *more: project.run('kb/ingest_loop.py', '--kb', KB, '--profile', 'team', '--collection', project.collection, *project.places(), '--work', str(work), '--source-list',
                                            str(listing), '--error-log', str(work / 'errors.jsonl'), '--once', *more, **DRIVER)
            done = run()
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertFalse((work / 'errors.jsonl').exists(), (work / 'errors.jsonl').read_text() if (work / 'errors.jsonl').exists() else '')
            reply = json.loads(done.stdout.splitlines()[-1])
            self.assertEqual((reply['sources'], reply.get('copy')), (3, None if number else 'postgresql'))
            loads = lambda: (work / 'logs/pipeline.jsonl').read_text().count('"stage": "load-')
            before = loads()
            self.assertEqual((run().returncode, loads()), (0, before))
        self.same()
        path = self.exported('loop.sqlite3')
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM discovery_fts WHERE discovery_fts MATCH 'teeth'").fetchone(), (6,))


class WriteRight(DirectWrites):
    """The same commands with a role that has the right to write and does not own the tables. PostgreSQL refuses COPY for this role."""
    # These tests make tables, and the owner alone makes them.
    test_a_layer_without_a_present_column_gets_it_and_an_earlier_form_is_named = test_a_table_of_an_earlier_version_takes_the_present_values = test_a_connection_that_opened_before_another_added_a_table = test_two_first_loops_at_one_time = None

    def setUp(self):
        super().setUp()
        self.command('rights', '--grant-write', self.reader, '--save')
        self.project.profiles(team=self.server.profile(self.project.home, self.reader))

    def test_the_loop_of_the_source_batches(self):
        """The owner makes the tables of the pages first, and the role gets its rights on them."""
        import discovery
        import postgres_writer
        with closing(postgres_writer.ServerConnection(Search.session(self))) as db, db:
            db.update_layer(discovery.SCHEMA.read_text(encoding='utf-8'))
        super().test_the_loop_of_the_source_batches()


class NewCollection(LoadCase):
    def test_records_and_sources_load_without_a_file(self):
        project = fixture.Project(self.folder / 'three')
        project.alias, project.collection = 'new-notes', 'fresh'
        self.team(project)
        self.assertEqual(self.command('create', project=project)['status'], 'planned')
        self.assertFalse(project.settings.exists())
        self.assertEqual(self.command('create', '--save', project=project)['writer'], 'postgresql')
        reply = self.command('sources', *DirectWrites.out_folder(self), '--domain', 'd', '--domain-label', 'Reliability', project=project)
        self.assertEqual(reply['copy'], 'postgresql')
        data = dict(entities=RECORDS['entities'], facts=[dict(triple=['ex:Retry', 'rdfs:subClassOf', 'ex:Delay'], object_kind='entity', passage_id='psg:S-1:0001')])
        self.assertEqual(self.command('load', self.give(data), project=project)['refused'], 0)
        self.assertEqual(len(project.call('facts', dict(kb='new-notes'), **DRIVER)['result']), 1)
        self.assertEqual([path for path in project.home.rglob('*.sqlite3')], [])
        self.assertEqual(self.command('create', '--save', project=project, code=2)['cause'], 'writer')
        path = self.exported('fresh.sqlite3', project)
        with closing(ontology.open_db(path, 'read')) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact').fetchone(), (1,))

    def test_first_commands_of_two_collections_at_one_time(self):
        projects = []
        for number in range(3):
            project = fixture.Project(self.folder / f'p{number}')
            self.team(project)
            projects.append(subprocess.Popen(
                [sys.executable, '-B', str(fixture.ROOT / 'kb/collection_load.py'), 'create', '--kb', f'fresh{number // 2}', '--profile', 'team', *project.places(),
                 '--save'], cwd=project.root, env=project.environment(**DRIVER), text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        codes = []
        for process in projects:
            _, error = process.communicate(timeout=fixture.LIMIT)
            codes.append(process.returncode)
            if process.returncode:
                self.assertEqual(json.loads(error)['cause'], 'writer')
        self.assertEqual(sorted(codes), [0, 0, 2])

    def test_a_knowledge_base_with_a_file_gets_no_empty_collection(self):
        self.assertEqual(self.command('create', '--save', code=2)['cause'], 'writer')

    def test_a_collection_of_another_program_takes_no_write(self):
        self.server.load(self.file, 'foreign', 'other_form')
        self.server.allow(self.writer, 'other_form')
        for args in (('load', self.give(LATER)), ('stage', '--save'), ('create', '--save')):
            self.assertEqual(self.command(*args, '--collection', 'foreign', code=2)['cause'], 'schema')


class Vectors(LoadCase):
    def index(self, skip=()):
        """A stand-in vector index: a value for each text of the file, apart from the kinds in skip. No model runs."""
        import vector_index
        path = self.folder / f'vectors{len(skip)}.sqlite3'
        with closing(sqlite3.connect(self.file)) as source, closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE vector_state(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID')
            db.execute('CREATE TABLE embedding(model TEXT, size INTEGER, digest BLOB, dtype TEXT, value BLOB)')
            db.executemany('INSERT INTO vector_state VALUES(?,?)', [('version', vector_index.VERSION), ('facts', 'all'), ('definition:one', 'aa'),
                                                                    ('definition:two', 'bb')])
            digests = {hashlib.sha256(text.encode()).digest()[:16] for kind, _, _, title, body in vector_index.record_texts(source, vector_index.KINDS)
                       if kind not in skip for one in (body if isinstance(body, tuple) else (body,)) for text in vector_index.text_parts(title, one)}
            for model, size in (('one', 4), ('two', 2)):
                db.executemany('INSERT INTO embedding VALUES(?,?,?,?,?)', [(model, size, value, 'float16', struct.pack(f'<{size}e', *[0.5] * size))
                                                                           for value in sorted(digests)])
        return path, len(digests)

    def test_stored_vectors_load_and_absent_texts_are_counted(self):
        self.command('stage', '--save')
        path, _ = self.index(skip=('statement',))
        plan = self.command('vectors', '--index', str(path))
        self.assertEqual((plan['status'], plan['absent'].keys()), ('planned', {'statement'}))
        schema = self.schema()
        self.assertEqual(self.sql(f'SELECT count(*) FROM {schema}.kb_text_vector'), [(0,)])
        self.assertEqual(self.command('vectors', '--index', str(path), '--save')['reused'], plan['reused'])
        path, count = self.index()
        reply = self.command('vectors', '--index', str(path), '--save')
        self.assertEqual(reply['absent'], {})
        self.assertEqual(sorted(self.sql(f'SELECT model,size,count(*) FROM {schema}.kb_text_vector GROUP BY 1,2')), [('one', 4, count), ('two', 2, count)])
        self.assertEqual(self.sql(f'SELECT DISTINCT value FROM {schema}.kb_text_vector WHERE size=2'), [([0.5, 0.5],)])

    def test_a_changed_record_loses_its_link_to_a_vector(self):
        path, _ = self.index()
        self.switch()
        self.command('vectors', '--index', str(path), '--save')
        schema = self.schema()
        before = self.sql(f"SELECT count(*) FROM {schema}.kb_text_part WHERE kind='fact'")[0][0]
        self.command('load', self.give(LATER), code=1)
        self.assertLessEqual(self.sql(f"SELECT count(*) FROM {schema}.kb_text_part WHERE kind='fact'")[0][0], before)
        self.assertEqual(self.command('vectors', '--index', str(path), '--save')['absent'], {'fact': 2})

    def test_another_file_is_refused(self):
        self.command('stage', '--save')
        self.assertEqual(self.command('vectors', '--index', str(self.file), '--save', code=2)['cause'], 'schema')


class FileSize(unittest.TestCase):
    def test_the_size_of_a_receipt_counts_the_last_words_of_a_full_text_index(self):
        import collection_load
        real = fixture.ROOT / 'kb/engineering/engineering.sqlite3'
        with tempfile.TemporaryDirectory() as folder, closing(sqlite3.connect(Path(folder, 'words.sqlite3'), isolation_level=None)) as db:
            db.execute('CREATE VIRTUAL TABLE words USING fts5(text)')
            with closing(sqlite3.connect(real.as_uri() + '?mode=ro', uri=True)) as source:
                rows = source.execute('SELECT statement_text FROM source_statement').fetchall()
            db.execute('BEGIN IMMEDIATE')
            db.executemany('INSERT INTO words VALUES(?)', rows)
            before = db.execute('PRAGMA page_count').fetchone()[0] * db.execute('PRAGMA page_size').fetchone()[0]
            size = collection_load.size_of(db)
            db.execute('COMMIT')
            self.assertEqual(size, Path(folder, 'words.sqlite3').stat().st_size)
            self.assertGreater(size, before)        # the case: SQLite did not write these words before the savepoint


if __name__ == '__main__':
    unittest.main()

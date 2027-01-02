"""Exercise the stdio catalog against shipped snapshots and operator-created KBs."""
from concurrent.futures import Future
from contextlib import ExitStack, closing, contextmanager, redirect_stderr
import gc
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import unicodedata
import tempfile
import unittest
from unittest.mock import patch
from wave_fixture import absolute_path, load_wave

KB = Path(__file__).resolve().parents[1] / 'kb'
sys.path[:0] = [str(KB), str(Path(__file__).resolve().parent)]
from mcp_catalog import (CATALOG_TOOLS, catalog_dispatch, has_subject_forms, open_catalog, read_annotation_extensions,
                         read_config, records)
import mcp_catalog
import resource_mcp


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


@contextmanager
def client(*args, runtime=KB, launcher=None, cwd=None, interpreter=sys.executable, env=None):
    command = [launcher, "kb/resources.py"] if launcher else [runtime/"resources.py"]
    with subprocess.Popen([interpreter, '-B', *command, *args],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=cwd, env=env) as process:
        ident = 0

        def send(method, params=None, notify=False):
            nonlocal ident
            request = dict(jsonrpc='2.0', method=method, params=params or {})
            if not notify:
                ident += 1
                request['id'] = ident
            print(json.dumps(request), file=process.stdin, flush=True)
            if not notify:
                reply = json.loads(process.stdout.readline())
                if reply['id'] != ident:
                    raise AssertionError('mismatched response ID')
                return reply['result']

        try:
            result = send('initialize', dict(protocolVersion='2025-06-18', capabilities={},
                                            clientInfo=dict(name='catalog-test', version='1')))
            assert result['protocolVersion'] == '2025-06-18'
            send('notifications/initialized', notify=True)
            yield send
        finally:
            process.stdin.close()
            if process.wait(timeout=10):
                raise AssertionError('stdio server failed')


def wave_environment(wave, scratch):
    env = dict(os.environ, HOME=str(wave["home"]), XDG_STATE_HOME=str(wave["state_root"]),
               ENGINEERING_SKILLS_STATE=str(scratch / "fixture-state"),
               XDG_CACHE_HOME=str(scratch / "cache"), XDG_CONFIG_HOME=str(scratch / "config"))
    for key in ("PYTHONPATH", "ENGINEERING_SKILLS_BINDING", "ENGINEERING_SKILLS_RUNTIME",
                "ENGINEERING_SKILLS_WORKSPACE_FILE"):
        env.pop(key, None)
    return env


@contextmanager
def temporary_project_data(project):
    path = project / ".engineering-skills/data.json"
    if path.resolve() != path:
        raise ValueError(f"indirect wave project data path: {path}")
    original = path.read_bytes() if path.exists() else None
    mode = path.stat().st_mode & 0o777 if original is not None else 0o600
    expected = original

    def configure(data):
        nonlocal expected
        if path.resolve() != path:
            raise ValueError(f"indirect wave project data path: {path}")
        current = path.read_bytes() if path.exists() else None
        if current != expected:
            raise ValueError(f"wave project data changed outside fixture: {path}")
        payload = None if data is None else json.dumps(data).encode()
        if payload is None:
            if current is not None:
                path.unlink()
        elif current is None:
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as stream:
                stream.write(payload)
        else:
            path.write_bytes(payload)
        expected = payload

    try:
        yield configure
    finally:
        if path.resolve() != path:
            raise ValueError(f"indirect wave project data path: {path}")
        current = path.read_bytes() if path.exists() else None
        if current != expected:
            raise ValueError(f"wave project data changed before restoration: {path}")
        if current != original:
            if original is None:
                path.unlink()
            elif current is None:
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as stream:
                    os.fchmod(stream.fileno(), mode)
                    stream.write(original)
            else:
                path.write_bytes(original)


class Catalog(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.config = self.root/'catalog.json'

    def call(self, send, name, **args):
        reply = send('tools/call', dict(name=name, arguments=args))
        self.assertFalse(reply['isError'], reply['content'])
        result = reply['structuredContent']['result']
        self.assertEqual(result, json.loads(reply['content'][0]['text']))
        if name == 'list_kbs':
            return result
        self.assertEqual(result['kb'], args['kb'])
        return result['result']

    def test_search_tool_advertises_page_continuation(self):
        description, keys, _ = CATALOG_TOOLS['search_kbs']
        self.assertIn('page.next_offset', description)
        self.assertIn('page.snapshot', description)
        self.assertTrue({'offset', 'snapshot', 'mode'} <= set(keys.split()))

    def test_impact_tool_lists_dependents_through_the_catalog_dispatch(self):
        from resource_mcp import tools_list, validate_arguments
        schema = next(tool for tool in tools_list(CATALOG_TOOLS) if tool['name'] == 'impact')
        exact_record_tools = {"fact_record", "private_record_exact"}
        self.assertTrue(exact_record_tools <= CATALOG_TOOLS.keys())
        self.assertEqual(len(CATALOG_TOOLS.keys() - exact_record_tools), 21)
        self.assertEqual(schema['inputSchema']['properties']['relations']['type'], 'array')
        self.assertEqual(schema['inputSchema']['properties']['depth']['type'], 'integer')
        self.assertEqual(schema['inputSchema']['required'], ['kb', 'kind', 'id'])
        self.assertTrue(schema['annotations']['readOnlyHint'])
        validate_arguments('impact', dict(kb='k', kind='statement', id='A', relations=['uses'], depth=1), CATALOG_TOOLS)
        with self.assertRaisesRegex(ValueError, 'invalid type for depth'):
            validate_arguments('impact', dict(kb='k', kind='statement', id='A', depth='1'), CATALOG_TOOLS)
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
            db.executemany(
                "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                "acquisition) VALUES(?,'S','definition','Fixture','fixture','','active','fixture')",
                [('A',), ('B',), ('C',)])
            db.executemany("INSERT INTO statement_relationship VALUES(?,'uses',?,'fixture',NULL,NULL)",
                           [('B', 'A'), ('C', 'B')])
            db.commit()
            db.execute('PRAGMA query_only=ON')
            dispatch = catalog_dispatch({'k': {'kb': 'k', 'tools': ['statements', 'statement_source']}}, None)
            reply = dispatch({'k': db}, 'impact', dict(kb='k', kind='statement', id='A', relations=['uses'], depth=1))
            self.assertEqual(reply['kb'], 'k')
            result = reply['result']
            self.assertEqual([(row['id'], row['depth']) for row in result['dependents']], [('B', 1)])
            self.assertEqual((result['outcome'], result['reasons'], result['relations']),
                             ('incomplete', ['depth limit'], ['uses']))
            full = dispatch({'k': db}, 'impact', dict(kb='k', kind='statement', id='A', relations=['uses']))['result']
            self.assertEqual([row['id'] for row in full['dependents']], ['B', 'C'])
            self.assertEqual(full['outcome'], 'complete')
            with self.assertRaisesRegex(ValueError, 'private-impact'):
                dispatch({'k': db}, 'impact', dict(kb='k', kind='private', id='A'))
            self.assertFalse(db.in_transaction)

    def test_impact_cli_and_stdio_match_on_catalog(self):
        paths = {alias: KB.parent / path for alias, path in json.loads((KB/'mcp-catalog.json').read_text()).items()}
        if not all(path.is_file() for path in paths.values()):
            self.skipTest('the three catalog inputs are unavailable')
        before = {alias:digest(path) for alias,path in paths.items()}
        with client('mcp') as send:
            inventory = {item['kb']:item for item in self.call(send,'list_kbs')}
            for alias,path in paths.items():
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
                    fact, passage = db.execute("SELECT fact_id,passage_id FROM kb_fact WHERE origin='asserted' "
                                               "AND passage_id IS NOT NULL ORDER BY fact_id LIMIT 1").fetchone()
                for kind, ident in [('fact',fact), ('passage',passage)]:
                    payload = dict(kb=alias,kind=kind,id=ident,depth=1,relations=['asserted-passage'])
                    reply = self.call(send, 'impact', **payload)
                    cmd = subprocess.run([sys.executable,'-B',KB/'resources.py','--db',path,'impact'],
                                         input=json.dumps(payload), text=True, capture_output=True, check=True)
                    self.assertEqual(json.loads(cmd.stdout), reply)
                    self.assertIn(kind, inventory[alias]['impact_kinds'])
                self.assertIn('impact', inventory[alias]['tools'])
                self.assertTrue(self.call(send,'facts',kb=alias,term=fact,limit=1))
            self.assertEqual(self.call(send,'impact',kb='engineering',kind='resource',
                                       id='R-SEH-CHANGE-IMPACT',rev=1)['root']['revision'],1)
        self.assertEqual(before, {alias:digest(path) for alias,path in paths.items()})

    def test_impact_validation_and_discovery_actions(self):
        from catalog_search import search_kbs
        from search_index import build_index
        path = self.root/'fixture.sqlite3'
        self.config.write_text(json.dumps({'sample':str(path)}))
        with closing(statement_source(path,[('id-a','sample')])) as db, client('mcp','--config',self.config) as send:
            catalog = {'sample':dict(kb='sample', tools=['statements','statement_source']),
                       'missing':dict(kb='missing', tools=[], error='unavailable')}
            dispatch = catalog_dispatch(catalog,None,providers={'other':dict(edition='1')})
            aliases = {i['kb']:i for i in dispatch({'sample':db},'list_kbs',{})}
            for alias in ('missing','other'):
                self.assertNotIn('impact', aliases[alias]['tools'])
                with self.assertRaises(ValueError):
                    dispatch({'sample':db},'impact',dict(kb=alias, kind='statement', id='id-a'))
            for field,value in [('relation',['uses']),('rev',3),('limit',-1),('depth','1')]:
                payload = dict(kind='statement',id='id-a',**{field:value})
                cmd = subprocess.run([sys.executable,'-B',KB/'resources.py','--db',path,'impact'],
                                     input=json.dumps(payload), text=True, capture_output=True)
                self.assertNotEqual(cmd.returncode,0)
                self.assertIn(field,cmd.stderr)
                reply = send('tools/call', dict(name='impact',arguments=dict(payload,kb='sample')))
                self.assertTrue(reply['isError'])
                self.assertIn(field,reply['content'][0]['text'])
            for built in (False,True):
                if built:
                    build_index(path)
                result = search_kbs({'sample':db},catalog,dict(kinds=['discovery'],term='sample',page_size=2,
                                                              sources=['sample']),dispatch,records)
                action = result['sources'][0]['action']
                self.assertIn('discovery',action)
                self.assertNotIn('Build',action)

    def test_impact_command_reads_one_file_read_only(self):
        path = self.root/'impact.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document VALUES('D','Fixture','Impact fixture',NULL,NULL)")
            db.execute("INSERT INTO document_edition VALUES('E','D','1','fixture','urn:impact',NULL,NULL)")
            db.execute("INSERT INTO document_section VALUES('S','E','1',NULL,NULL)")
            db.executemany(
                "INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                "acquisition) VALUES(?,'S','definition','Fixture','fixture','','active','fixture')", [('A',), ('B',)])
            db.execute("INSERT INTO statement_relationship VALUES('B','depends_on','A','fixture',NULL,NULL)")
            db.commit()
        before = digest(path)
        done = subprocess.run([sys.executable, '-B', KB/'resources.py', '--db', path, 'impact'],
                              input=json.dumps(dict(kind='statement', id='A', relations=['depends_on'])),
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result['root']['kb'], 'impact')
        self.assertEqual([row['id'] for row in result['dependents']], ['B'])
        self.assertEqual(result['outcome'], 'complete')
        self.assertEqual(digest(path), before)
        self.assertEqual(sorted(item.name for item in self.root.iterdir()), ['impact.sqlite3'])

    def test_fact_search_without_form_tables_keeps_matching_fact_fields(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'ontology.sql').read_text())
            db.execute('DROP TABLE kb_meaning_form')
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                       "VALUES('f','sample-subject','p','o','asserted','source')")
            self.assertEqual([row['fact_id'] for row in records(db,'facts',{'term':'sample-subject'})], ['f'])
            self.assertEqual(records(db,'facts',{'term':'sample subject'}), [])
            db.execute("CREATE VIEW kb_meaning_form AS SELECT 'm' AS meaning_id, 'label' AS form_id")
            self.assertFalse(has_subject_forms(db))
            self.assertEqual([row['fact_id'] for row in records(db,'facts',{'term':'sample-subject'})], ['f'])

    def test_fact_search_returns_object_forms_language_and_source_evidence(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test publisher','Joinery guide')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed','doc','3','test','https://example.test/guide')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','§5.2')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) "
                       "VALUES('p-form','sec',1,'PDF page 12','Traditional frame method')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','joinery')")
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('method:01','concept')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                       "VALUES('m-01','method:01','d','traditional frame method','domain_passage','p-form')")
            db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) "
                       "VALUES('f-ja','足固め・二方差し','ja','足固め・二方差し')")
            db.execute("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) "
                       "VALUES('f-ja-alias','足固め','ja','足固め')")
            db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) "
                       "VALUES('m-01','f-ja','canonical','p-form')")
            db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) "
                       "VALUES('m-01','f-ja-alias','variant','p-form')")
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-01','assembly:01','uses-method','method:01','entity','asserted','p-form')")
            rows=records(db,'facts',{'term':'足固め・二方差し'})
            self.assertEqual([row['fact_id'] for row in rows],['fact-01'])
            form=rows[0]['object_entity']['canonical_forms'][0]
            self.assertEqual((form['written_form'],form['language'],form['form_type']),
                             ('足固め・二方差し','ja','canonical'))
            self.assertEqual(form['evidence']['passage_id'],'p-form')
            self.assertEqual(form['evidence']['locator'],'PDF page 12')
            self.assertEqual(form['evidence']['revision'],'3')
            alias=rows[0]['object_entity']['aliases'][0]
            self.assertEqual((alias['written_form'],alias['language'],alias['form_type']),('足固め','ja','variant'))
            self.assertEqual(alias['evidence']['passage_id'],'p-form')
            self.assertEqual(records(db,'facts',{'term':'足固め'})[0]['fact_id'],'fact-01')

    @contextmanager
    def list_fixture(self, facts=1203):
        """A knowledge base in memory with facts, meanings, derived facts and marked meanings, and the dispatch of its list tools."""
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB / 'schema.sql').read_text())
            db.executescript((KB / 'ontology.sql').read_text())
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','D')")
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test publisher','Notes')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('ed','doc','1','test','https://example.test/notes')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','1')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) VALUES('p','sec',1,'1','x')")
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) "
                           "VALUES(?,?,'hasNote',?,'literal','en','asserted','p')",
                           [(f'fact-{n:05}', 'pump', f'note {n}') for n in range(facts)] + [('zz-key', 'pump', 'the last'), ('aa', 'zz-key', 'says')])
            for ident, form in (('m-lower', 'seal'), ('m-upper', 'SEAL'), ('m-other', 'm-lower')):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'concept')", ('e:' + ident,))
                db.execute("INSERT INTO kb_lexical_form(form_id,written_form,normalized,language) VALUES(?,?,?,'en')", ('f-' + ident, form, form.casefold()))
                db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,definitions,definition_kind,authority,passage_id) "
                           "VALUES(?,?,'d','x','[]','textual','domain_passage','p')", (ident, 'e:' + ident))
                db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,'canonical')", (ident, 'f-' + ident))
            dispatch = catalog_dispatch({'fixture': {'tools': ['facts', 'meanings']}}, None)
            yield db, lambda tool, **args: dispatch({'fixture': db}, tool, dict(kb='fixture', **args))

    @contextmanager
    def changing_files(self, changes):
        """The dispatch of a project with the files bench and other. The file other changes after each of the first opens (changes)."""
        from postgres_fixture import ELECTRICAL, SOFTWARE, Project, knowledge_base
        with tempfile.TemporaryDirectory() as folder:
            project = Project(folder)
            knowledge_base(project.root / 'bench.sqlite3', 'electrical', ELECTRICAL)
            other = knowledge_base(project.root / 'other.sqlite3', 'software', SOFTWARE)
            project.catalog.write_text(json.dumps(dict(bench='bench.sqlite3', other='other.sqlite3')))
            opened, opens = mcp_catalog.open_until, []

            def write():
                state = other.stat()
                os.utime(other, ns=(state.st_atime_ns, state.st_mtime_ns + 1_000_000_000))

            def change(*args, **kwargs):
                result = opened(*args, **kwargs)
                opens.append(kwargs['selected'])
                if len(opens) <= changes:
                    write()
                return result
            with patch.dict(os.environ, project.environment(), clear=True), patch.object(mcp_catalog, 'open_until', change), \
                    mcp_catalog.coordinator(project.catalog, None, project.data, project=project.root) as (dispatch, _):
                yield project, write, opens, lambda **args: dispatch(None, 'list_kbs', dict(detail='references', aliases=['bench', 'other'], **args))

    def test_a_file_that_changes_one_time_keeps_the_complete_list(self):
        with self.changing_files(1) as (_, _, opens, call):
            reply = call()
            self.assertEqual([(row['kb'], row['availability']) for row in reply['aliases']], [('bench', 'available'), ('other', 'available')])
            self.assertEqual((reply['changed_during_call'], opens), (['other'], [{'bench', 'other'}, {'other'}]))
            again = call()
            self.assertEqual([row['revision'] for row in again['aliases']], [row['revision'] for row in reply['aliases']])
            self.assertNotIn('changed_during_call', again)

    def test_a_file_that_changes_at_each_probe_keeps_its_row_without_old_values(self):
        with self.changing_files(9) as (_, _, opens, call):
            reply = call()
            rows = {row['kb']: row for row in reply['aliases']}
            self.assertEqual((rows['bench']['availability'], bool(rows['bench']['revision'])), ('available', True))
            self.assertEqual([rows['other'][name] for name in ('availability', 'revision', 'kinds', 'tools')], ['changed', None, [], []])
            self.assertIn('changed during each of two probes', rows['other']['reason'])
            self.assertEqual((reply['changed_during_call'], reply['coverage']['requested'], len(opens)), (['other'], 2, 2))

    def test_a_later_page_names_a_file_that_changed_and_refuses_a_changed_catalog(self):
        with self.changing_files(0) as (project, write, _, call):
            first = call(limit=1)
            following = dict(limit=1, offset=1, snapshot=first['page']['snapshot'])
            self.assertNotIn('changed_after_an_earlier_page', call(**following))
            state = (project.root / 'bench.sqlite3').stat()
            os.utime(project.root / 'bench.sqlite3', ns=(state.st_atime_ns, state.st_mtime_ns + 1_000_000_000))
            for _ in range(2):
                later = call(**following)
                self.assertEqual(([row['kb'] for row in later['aliases']], later['changed_after_an_earlier_page']), (['other'], ['bench']))
            project.catalog.write_text(json.dumps(dict(bench='bench.sqlite3', other='bench.sqlite3')))
            with self.assertRaisesRegex(ValueError, 'inventory snapshot mismatch'):
                call(**following)

    def test_a_list_of_facts_has_a_default_page_and_the_call_for_the_rest(self):
        with self.list_fixture() as (_, call):
            reply = call('facts')
            self.assertEqual((reply['page']['limit'], reply['page']['total']), (1000, 1205))
            found, following = [], reply
            while True:
                rows = following['result']
                self.assertGreater(len(rows), 0)
                found += [row['fact_id'] for row in rows]
                page = following['page']
                if not page['has_more']:
                    self.assertNotIn('next_call', page)
                    break
                self.assertEqual(page['next_offset'], len(found))
                args = {key: value for key, value in page['next_call']['arguments'].items() if key != 'kb'}
                following = call(page['next_call']['tool'], **args)
            self.assertEqual(found, [row['fact_id'] for row in call('facts', limit=0)['result']])
            self.assertEqual(len(call('facts', limit=1200)['result']), 1200)
            self.assertNotIn('incomplete', reply)

    def test_default_fact_reply_pages_fit_the_wire_and_keep_eligible_facts(self):
        from catalog_search import SEARCH_WIRE_LIMIT

        with self.list_fixture(8) as (db, call):
            db.execute("UPDATE kb_fact SET object = ? || fact_id WHERE fact_id LIKE 'fact-%'", ('long ' + 'x' * 24_000,))
            db.execute("UPDATE kb_fact SET object = ? WHERE fact_id = 'fact-00005'", ('long ' + 'y' * SEARCH_WIRE_LIMIT,))
            expected = call('facts', term='long', limit=0)['result']
            found, reply = [], call('facts', term='long')
            while True:
                rows, page = reply['result'], reply['page']
                self.assertEqual(page['total'], len(expected))
                self.assertGreater(len(rows), 0)
                if page['offset'] == 5:
                    self.assertEqual(reply['oversized_fact']['id'], 'fact-00005')
                    self.assertEqual(rows, expected[5:6])
                else:
                    self.assertLessEqual(resource_mcp.result_bytes(reply), SEARCH_WIRE_LIMIT)
                found.extend(rows)
                if not page['has_more']:
                    break
                self.assertEqual(page['next_offset'], len(found))
                args = {key: value for key, value in page['next_call']['arguments'].items() if key != 'kb'}
                reply = call(page['next_call']['tool'], **args)
            self.assertEqual(found, expected)

    def test_timed_fact_pages_report_the_number_of_delivered_rows(self):
        from catalog_search import SEARCH_WIRE_LIMIT

        with self.list_fixture(40) as (db, call):
            db.execute("UPDATE kb_fact SET object = ? || fact_id WHERE fact_id LIKE 'fact-%'", ('long ' + 'x' * 24_000,))
            db.execute("UPDATE kb_fact SET object = ? WHERE fact_id = 'fact-00006'", ('long ' + 'y' * SEARCH_WIRE_LIMIT,))
            expected = call('facts', term='long', limit=0)['result']

            def timed_read(clock, rows, read):
                clock.ended = len(rows) > mcp_catalog.LIST_STEP
                return read(rows[:mcp_catalog.LIST_STEP])

            with patch.object(mcp_catalog.ListTime, 'detailed', timed_read):
                first = call('facts', term='long', time_limit=10)
                self.assertEqual((len(first['result']), first['page']['next_offset'], first['page']['total']), (3, 3, 40))
                self.assertIn('The query reached the 10 s time limit. This page contains 3 of 40 rows.', first['incomplete'])
                self.assertLessEqual(resource_mcp.result_bytes(first), SEARCH_WIRE_LIMIT)
                first_call = first['page']['next_call']
                self.assertEqual(first_call['arguments'], dict(kb='fixture', term='long', time_limit=10, offset=3))

                second = call(first_call['tool'], term='long', time_limit=10, offset=3)
                self.assertEqual((len(second['result']), second['page']['next_offset'], second['page']['total']), (3, 6, None))
                self.assertIn('This page contains 3 rows. The total row count remains unknown.', second['incomplete'])
                second_call = second['page']['next_call']
                self.assertEqual(second_call['arguments'], dict(kb='fixture', term='long', time_limit=10, offset=6))

                oversized = call(second_call['tool'], term='long', time_limit=10, offset=6)
                self.assertEqual(oversized['oversized_fact']['id'], 'fact-00006')
                self.assertEqual(oversized['result'], expected[6:7])
                self.assertIn('This page contains 1 row. The total row count remains unknown.', oversized['incomplete'])

                explicit = call('facts', term='long', limit=12, time_limit=7)
                self.assertEqual(explicit['result'], expected[:10])
                self.assertIn('The query reached the 7 s time limit. This page contains 10 rows.', explicit['incomplete'])
                self.assertEqual(explicit['page']['next_call']['arguments'],
                                 dict(kb='fixture', term='long', limit=12, time_limit=7, offset=10))

            rows, reply = first['result'] + second['result'] + oversized['result'], oversized
            while reply['page']['has_more']:
                following = reply['page']['next_call']
                args = {key: value for key, value in following['arguments'].items() if key != 'kb'}
                self.assertEqual((args['offset'], args['time_limit']), (len(rows), 10))
                reply = call(following['tool'], **args)
                self.assertGreater(len(reply['result']), 0)
                self.assertNotIn('incomplete', reply)
                rows.extend(reply['result'])
            self.assertEqual(rows, expected)

    def test_a_complete_identity_comes_first_and_keeps_the_other_rows(self):
        with self.list_fixture(3) as (_, call):
            for limit in ({}, {'limit': 1}):
                rows = [row['fact_id'] for offset in range(2) for row in call('facts', term='zz-key', offset=offset, **limit)['result'][:1]]
                self.assertEqual(rows, ['zz-key', 'aa'])
            self.assertEqual([row['fact_id'] for row in call('facts', term='zz')['result']], ['aa', 'zz-key'])
            self.assertEqual(sorted(row['meaning_id'] for row in call('meanings', term='m-lower')['result']), ['m-lower', 'm-other'])
            self.assertEqual([row['meaning_id'] for row in call('meanings', term='Seal')['result']], ['m-lower', 'm-upper'])

    def test_a_list_at_its_time_limit_reports_the_rows_the_reason_and_the_call(self):
        with self.list_fixture(40) as (_, call):
            complete = [row['fact_id'] for row in call('facts', term='note')['result']]
            reply = call('facts', term='note', time_limit=1e-9)
            self.assertIn('The query reached the 1e-09 s time limit.', reply['incomplete'])
            self.assertTrue(reply['page']['has_more'])
            found = [row['fact_id'] for row in reply['result']]
            while reply['page']['has_more']:
                arguments = {key: value for key, value in reply['page']['next_call']['arguments'].items() if key != 'kb'}
                reply = call('facts', **arguments)
                found += [row['fact_id'] for row in reply['result']]
                self.assertLessEqual(len(found), len(complete))
            self.assertEqual(found, complete)
            self.assertEqual(len(call('facts', term='note', time_limit=0)['result']), len(complete))
            for wrong in (-1, True, float('inf'), 'x'):
                with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                    call('facts', time_limit=wrong)

    def test_a_scan_that_takes_all_the_time_gives_the_row_of_the_key(self):
        def interrupted(clock, db, sql, params):
            clock.ended = True
            return []
        with self.list_fixture(3) as (_, call), patch.object(mcp_catalog.ListTime, 'fetch', interrupted):
            for tool, term, key, found in (('facts', 'zz-key', 'fact_id', ['zz-key']), ('facts', 'note', 'fact_id', []), ('meanings', 'm-lower', 'meaning_id', ['m-lower']),
                                           ('meanings', 'seal', 'meaning_id', ['m-lower']), ('meanings', 'Seal', 'meaning_id', [])):
                with self.subTest(tool=tool, term=term):
                    reply = call(tool, term=term)
                    self.assertEqual([row[key] for row in reply['result']], found)
                    self.assertEqual(reply['page']['next_call']['arguments'], dict(kb='fixture', term=term, offset=0, time_limit=0))
                    self.assertIsNone(reply['page']['total'])
                    self.assertIn('can exist', reply['incomplete'])
                    self.assertNotIn('recovery', reply)

    def test_fact_search_returns_public_annotations_and_preserves_citations(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test publisher','Drawing')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed','doc','1','test','https://example.test/drawing')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','Sheet 1')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary) "
                       "VALUES('p-annotated','sec',1,'Central profile','Dimension callout')")
            annotations={
                'printed_values':['.30','.70'],
                'unit_status':'unknown; the source drawing states no unit for these callouts',
                'span_language':'ja',
                'punctuation_review':[{'location':'Upper-right plan','readable_digits':'30',
                                       'unresolved':'Small point overlaps the printed line.',
                                       'reviewer_email':'private@example.test'}],
                'source_id':'SRC-01','view':'上部胴付平面','printed_scale':'縮尺 拾分之壹',
                'mapping_justification':'manual source review','confidence':0.9,'mapping_date':'2026-12-16',
                'project_code':'P-7',
                'author_id':'orcid:private','private_note':'do not expose','unrecognized_field':'secret',
            }
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,datatype,language,origin,"
                       "passage_id,annotations) VALUES('fact-public','joint:01','dimension','.30 .70','literal',"
                       "'xsd:string',NULL,'asserted','p-annotated',?)",(json.dumps(annotations,ensure_ascii=False),))
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-empty','joint:01','label','joint','literal','asserted','p-annotated')")
            catalog={'fixture':{'tools':['facts','passage_source'], '_annotation_extensions': {
                'project_code': {'type':'string','visible':True}}},
                     'other':{'tools':['facts','passage_source']}}
            dispatch=catalog_dispatch(catalog,None)
            databases={'fixture':db,'other':db}
            self.assertNotIn('_annotation_extensions', dispatch(databases,'list_kbs',{} )[0])
            rows=dispatch(databases,'facts',{'kb':'fixture','term':'fact-public'})['result']
            self.assertEqual(len(rows),1)
            hit=rows[0]
            self.assertEqual(hit['annotations'],{
                'confidence':0.9,'mapping_date':'2026-12-16','mapping_justification':'manual source review',
                'printed_scale':'縮尺 拾分之壹','printed_values':['.30','.70'],
                'punctuation_review':[{'location':'Upper-right plan','readable_digits':'30',
                                       'unresolved':'Small point overlaps the printed line.'}],
                'source_id':'SRC-01','span_language':'ja',
                'unit_status':'unknown; the source drawing states no unit for these callouts',
                'view':'上部胴付平面','project_code':'P-7',
            })
            self.assertEqual((hit['object'],hit['datatype'],hit['passage_id']),('.30 .70','xsd:string','p-annotated'))
            self.assertNotIn('author_id',hit['annotations'])
            self.assertNotIn('private_note',hit['annotations'])
            self.assertNotIn('unrecognized_field',hit['annotations'])
            other,=dispatch(databases,'facts',{'kb':'other','term':'fact-public'})['result']
            self.assertNotIn('project_code',other['annotations'])
            self.assertEqual(hit['annotations']['project_code'],'P-7')
            source=dispatch(databases,'passage_source',{'kb':'fixture','id':'p-annotated'})['result']
            self.assertEqual((source['passage_id'],source['locator'],source['summary']),
                             ('p-annotated','Central profile','Dimension callout'))
            unannotated,=dispatch(databases,'facts',{'kb':'fixture','term':'fact-empty'})['result']
            self.assertNotIn('annotations',unannotated)
            self.assertEqual(unannotated['passage_id'],'p-annotated')

    def test_fact_search_keeps_legacy_schema_without_annotations_column(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.create_function('as_of_date',0,lambda:'2026-12-16',deterministic=True)
            # A layer without the column stores no view that names it.
            for view in [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='view'")]:
                db.execute(f'DROP VIEW {view}')
            db.execute('ALTER TABLE kb_fact DROP COLUMN annotations')
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) "
                       "VALUES('fact-legacy','legacy:subject','label','legacy','literal','asserted','source')")
            hit,=records(db,'facts',{'term':'fact-legacy'})
            self.assertEqual((hit['fact_id'],hit['object']),('fact-legacy','legacy'))
            self.assertNotIn('annotations',hit)

    def test_a_row_shows_the_rules_that_it_breaks_and_the_other_rows_stay_equal(self):
        errors=[{'column':'summary','rule':'row absent','value':None,'reason':'fact f1 names this passage'}]
        lists=(('statements','statement_source','source_statement','statement_id','S1'),
               ('passages','passage_source','src_source_passage','passage_id','P1'),
               ('facts',None,'kb_fact','fact_id','f1'))
        bare=lambda row:{key:value for key,value in row.items() if key not in ('information','incomplete','incomplete_count')}
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.executescript((KB/'ontology.sql').read_text())
            db.create_function('as_of_date',0,lambda:'2026-12-16',deterministic=True)
            db.executescript("""
                INSERT INTO source_statement(statement_id,section_id,statement_text,scope,limits,status,acquisition)
                VALUES('S1','SEC','one','','','active','fixture'),('S2','SEC','two','','','active','fixture');
                INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator) VALUES('P1','SEC',1,'p. 1'),('P2','SEC',2,'p. 2');
                INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id)
                VALUES('f1','a:x','a:is','one','literal','asserted','P1'),('f2','a:y','a:is','two','literal','asserted','P2');""")
            before={name:records(db,name,{}) for name,*_ in lists}
            for name,source,table,key,ident in lists:
                db.execute(f'ALTER TABLE {table} ADD COLUMN check_errors TEXT')
                self.assertEqual([bare(row) for row in records(db,name,{})],before[name])
                db.execute(f'UPDATE {table} SET check_errors=? WHERE {key}=?',(json.dumps(errors),ident))
                first,second=records(db,name,{})
                self.assertEqual(first.pop('check_errors'),errors)
                if name=='facts':       # a fact also names each error of the records that it uses
                    self.assertEqual((first['information'],[(m['record_table'],m['record_id'],m['missing']) for m in first['incomplete']]),
                                     ('INCOMPLETE',[('kb_fact','f1','summary'),('src_source_passage','P1','summary')]))
                self.assertEqual([bare(first),second],before[name])
                self.assertEqual(records(db,name,{'term':ident})[0]['check_errors'],errors)
                if source:
                    self.assertEqual(records(db,source,{'id':ident})['check_errors'],errors)
            damaged=dict(column='annotations',rule='json_valid',value='{"unit":"mm","producer_note":"internal"',reason='damaged JSON')
            db.execute("UPDATE kb_fact SET check_errors=? WHERE fact_id='f1'",(json.dumps([damaged]),))
            del damaged['value']
            self.assertEqual(records(db,'facts',{})[0]['check_errors'],[{**damaged,'value_withheld':True}])
            db.execute("UPDATE kb_fact SET check_errors='no list' WHERE fact_id='f1'")
            self.assertEqual(records(db,'facts',{})[0]['check_errors'],'no list')

    def test_statement_search_accepts_exact_alias_without_a_type_axiom(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.executescript((KB/'schema.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','W3C','RDF')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('e','d','1','test','urn:rdf')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','line 51')")
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                       "scope,limits,status,acquisition) VALUES('q','s','definition','A statement subject',"
                       "'RDF vocabulary','publisher wording','active','fixture')")
            db.execute("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES('rdf:subject','zxx','q','s')")
            hit, = records(db,'statements',{'term':'RDF:SUBJECT'},alias='ontology-engineering')
            self.assertEqual((hit['statement_kind'],hit['locator']), ('definition','line 51'))
            self.assertEqual(records(db,'statements',{'term':'rdf:sub'},alias='ontology-engineering'), [])
            self.assertNotIn('ontology_meaning', hit)
            db.executescript((KB/'ontology.sql').read_text())
            db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES('rdf:subject','rdf_property')")
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','RDF')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,locator) VALUES('p','s','line 51')")
            db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) "
                       "VALUES('q','rdf:subject','d','A statement subject','domain_passage','p')")
            hit, = records(db,'statements',{'term':'rdf:subject'})
            self.assertNotIn('ontology_meaning', hit)  # Matching ID and wording alone do not entail a link.
            db.execute("UPDATE src_source_passage SET statement_id='q' WHERE passage_id='p'")
            hit, = records(db,'statements',{'term':'rdf:subject'})
            self.assertEqual([(meaning['entity_id'], meaning['kind']) for meaning in hit['ontology_meanings']],
                             [('rdf:subject', 'rdf_property')])
            self.assertEqual(records(db,'statement_source',{'id':'q'})['ontology_meanings'], hit['ontology_meanings'])
            db.execute("UPDATE kb_meaning SET definition='Different scoped wording' WHERE meaning_id='q'")
            self.assertNotIn('ontology_meaning', records(db,'statement_source',{'id':'q'}))


    def test_shipped_snapshots(self):
        wave = load_wave()
        canonical = absolute_path(wave.get('canonical_data_root', str(KB.parent)), 'canonical_data_root') if wave else KB.parent
        files = {k: canonical/v for k, v in json.loads((KB/'mcp-catalog.json').read_text()).items()}
        if any(not path.is_file() for path in files.values()):
            if wave:
                self.fail('wave requires the official databases in place')
            self.skipTest('requires the three official databases')
        before = {p: digest(p) for p in files.values()}
        self.addCleanup(lambda: self.assertEqual(before, {p: digest(p) for p in files.values()}))
        project = wave['project'] if wave else self.root
        interpreter = wave['interpreter'] if wave else sys.executable
        env = wave_environment(wave, self.root) if wave else None
        if not wave:
            binder = KB.parent/'installers/multiclient/adapter/bind_runtime.py'
            subprocess.run([interpreter, '-B', binder, '--project', project, '--runtime', KB.parent],
                           check=True, capture_output=True)
        helper = project/'.engineering-skills/run.py'
        configure = self.enterContext(temporary_project_data(project))
        configure(None)
        database_paths = set(project.rglob('*.sqlite3'))
        if wave:
            self.assertTrue(database_paths.isdisjoint(files.values()))
            self.addCleanup(lambda: self.assertEqual(set(project.rglob('*.sqlite3')), database_paths))
        else:
            self.assertFalse(database_paths)
        with client('mcp', launcher=helper, cwd=project, interpreter=interpreter, env=env) as send:
            for row in self.call(send, 'list_kbs'):
                self.assertIn('no designated', row['error'])
        data = self.root/'data'
        (data/'.git').mkdir(parents=True)
        wrong = data/'kb/engineering/engineering.sqlite3'
        wrong.parent.mkdir(parents=True)
        with closing(sqlite3.connect(wrong)) as db:
            db.executescript((KB/'schema.sql').read_text())
        configure(dict(data_root=str(data)))
        with client('mcp', launcher=helper, cwd=project, interpreter=interpreter, env=env) as send:
            rows = {row['kb']: row for row in self.call(send, 'list_kbs')}
            self.assertIn('expected ontology', rows['engineering']['error'])
            self.assertIn('missing file', rows['controlled-language']['error'])
        self.config.write_text(json.dumps(dict(project=str(wrong))))
        configure(dict(data_root=str(canonical), catalog=str(self.config)))
        deny = subprocess.run([interpreter, '-B', helper, 'kb/resources.py', '--db',
                               files['engineering'], 'mcp'], cwd=project, env=env, capture_output=True, text=True)
        self.assertNotEqual(deny.returncode, 0)
        self.assertIn('bound MCP', deny.stderr)
        private_digest = digest(wrong)
        with client('mcp', launcher=helper, cwd=project, interpreter=interpreter, env=env) as send:
            tools = send('tools/list')['tools']
            self.assertTrue(all(t['annotations']['readOnlyHint'] for t in tools))
            listed = {r['kb']: r for r in self.call(send, 'list_kbs')}
            self.assertEqual(set(listed), {'project', *files})
            self.assertEqual(self.call(send, 'statements', kb='project'), [])
            retired = send('tools/call', dict(name='discover',arguments={'kb':'engineering-resources'}))
            self.assertTrue(retired['isError'])
            self.assertIn('unknown KB alias',retired['content'][0]['text'])

            self.assertEqual(digest(wrong), private_digest)
            for alias, path in files.items():
                with self.subTest(alias=alias), closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
                    self.assertNotIn('error', listed[alias])
                    if alias == 'engineering':
                        hit, = self.call(send, 'discover', kb=alias, term='R-FHWA-METHOD', method='exact', history=False)
                        pins = dict(kb=alias, id=hit['id'], rev=hit['rev'])
                        resource = self.call(send, 'get', **pins)
                        source = self.call(send, 'source', **pins)
                        self.assertEqual(source['citation'], resource['citation'])
                        self.assertEqual(source['citation']['locator'], hit['locator'])
                        statement = self.call(send, 'statement_source', kb=alias, id=resource['source'])
                        self.assertEqual(source['indexed_paraphrase'], statement['statement_text'])
                        self.call(send, 'evaluate', **pins)
                        self.call(send, 'select', kb=alias, kind=resource['kind'], scope=resource['scope'], goal=resource['goal'])
                    fact_id, passage_id, locator, edition, revision, url = db.execute("""
                        SELECT f.fact_id,p.passage_id,p.locator,s.edition_id,e.revision,e.url FROM kb_fact f
                        JOIN src_source_passage p USING(passage_id) JOIN document_section s USING(section_id)
                        JOIN document_edition e USING(edition_id) WHERE f.origin='asserted' LIMIT 1""").fetchone()
                    hits = self.call(send, 'facts', kb=alias, term=fact_id)
                    fact = next(row for row in hits if row['fact_id'] == fact_id)
                    self.assertEqual(fact['passage_id'], passage_id)
                    source = self.call(send, 'passage_source', kb=alias, id=passage_id)
                    self.assertEqual((source['locator'], source['edition_id'], source['revision'], source['url']), (locator, edition, revision, url))
                    self.assertIn(source, self.call(send, 'passages', kb=alias, term=passage_id))
        self.assertEqual(before, {p: digest(p) for p in files.values()})

    def test_local_settings_and_isolation(self):
        # A separate runtime owns this .env. The source checkout stays intact.
        runtime = self.root/'runtime'/'kb'
        runtime.mkdir(parents=True)
        shutil.copy(KB/'mcp-catalog.json', runtime)
        canonical = json.loads((KB/'mcp-catalog.json').read_text())
        for script in KB.glob('*.py'):
            shutil.copy(script, runtime)
        for relative in (
            'harness/__init__.py', 'harness/checks.py', 'harness/commands.py', 'harness/components.py', 'harness/incidents.py',
            'harness/local_models.py', 'harness/vector_models.py', 'harness/policy.py', 'harness/state.py', 'contracts/engineering-commands.json',
        ):
            target = runtime.parent / relative
            target.parent.mkdir(exist_ok=True)
            shutil.copy(KB.parent / relative, target)
        (runtime.parent/'.env').write_text('MCP_CATALOG=../catalog.json\n')
        entries = {}
        for alias in ('local-statements', 'local-ontology'):
            path = self.root/(alias+'.db')
            entries[alias] = path.name
            with closing(sqlite3.connect(path)) as db:
                db.executescript((KB/'schema.sql').read_text())
                db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','issuer',?)", (alias,))
                db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','1','test','urn:test')")
                db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','page 1')")
                db.execute("""INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition)
                              VALUES('shared','s','definition','sample','local','test','active','fixture')""")
                if alias == 'local-ontology':
                    db.executescript((KB/'ontology.sql').read_text())
                    db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator) VALUES('p','s','shared','line 2')")
                    db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('f','s','p','o','asserted','p')")
                db.commit()
        (self.root/'link.db').symlink_to(self.root/entries['local-ontology'])
        (self.root/'bad.db').write_bytes(b'not sqlite')
        with closing(sqlite3.connect(self.root/'other.db')) as db:
            db.execute('CREATE TABLE unrelated(x)')
        entries.update(link='link.db', directory='.', missing='absent', corrupt='bad.db', unrelated='other.db')
        self.config.write_text(json.dumps(entries))
        before = {p: digest(p) for p in self.root.glob('*.db')}
        with client('mcp', runtime=runtime, cwd=runtime.parent) as send:
            self.assertIn('list_kbs', [t['name'] for t in send('tools/list')['tools']])
            info = {row['kb']: row for row in self.call(send, 'list_kbs')}
            self.assertEqual(set(info), set(entries) | set(canonical))
            for alias in ('missing', 'corrupt', 'unrelated', 'link', 'directory'):
                self.assertTrue(info[alias]['error'])
            for name, args in [('facts', {'kb':'local-statements'}), ('statements', {'kb':'engineering'}),
                               ('statements', {'kb':'link'}), ('facts', {'kb':str(self.root/'local-ontology.db')}),
                               ('facts', {'kb':'local-ontology','sql':'DELETE FROM kb_fact'}),
                               ('facts', {'kb':'local-ontology','path':'other.db'}),
                               ('facts', {'kb':'local-ontology','limit':-1}),
                               ('passage_source', {'kb':'local-ontology','id':'unknown'})]:
                self.assertTrue(send('tools/call', dict(name=name, arguments=args))['isError'])
            for alias in ('local-statements', 'local-ontology'):
                hits = self.call(send, 'statements', kb=alias, term='sample')
                source = self.call(send, 'statement_source', kb=alias, id='shared')
                self.assertEqual(hits, [source])
                self.assertEqual(source['title'], alias)
            fact, = self.call(send, 'facts', kb='local-ontology', term='f')
            source = self.call(send, 'passage_source', kb='local-ontology', id=fact['passage_id'])
            self.assertEqual(source['locator'], 'line 2')
        override = self.root/'explicit.json'
        override.write_text(json.dumps({'chosen': 'local-statements.db'}))
        with client('mcp', '--config', override, runtime=runtime, cwd=runtime.parent) as send:
            names = {row['kb'] for row in self.call(send, 'list_kbs')}
            self.assertEqual(names, set(canonical) | {'chosen'})
        with ExitStack() as stack:
            _, connections = open_catalog(self.config, stack)
            db = connections['local-ontology']
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 1)
            db.execute('PRAGMA query_only=OFF')
            with self.assertRaisesRegex(sqlite3.OperationalError, 'readonly'):
                db.execute('DELETE FROM kb_fact')
        self.assertEqual(before, {p: digest(p) for p in self.root.glob('*.db')})
        self.assertFalse((self.root/'absent').exists())

    def test_invalid_config(self):
        for data, error in [('{"kb":"first","kb":"second"}', 'duplicate'), ('{"../x":"x"}', 'alias')]:
            self.config.write_text(data)
            with client('mcp', '--config', self.config) as send:
                self.assertIn('list_kbs', [item['name'] for item in send('tools/list')['tools']])
                reply = send('tools/call', dict(name='list_kbs', arguments={}))
                self.assertTrue(reply['isError'])
                self.assertIn(error, reply['content'][0]['text'])

    def test_an_entry_with_a_name_of_the_package_stays_out_with_a_warning(self):
        self.config.write_text('{"engineering":"other.db","own":"other.db"}')
        with client('mcp', '--config', self.config) as send:
            reply = send('tools/call', dict(name='list_kbs', arguments={}))
        self.assertFalse(reply['isError'], reply)
        self.assertIn('own', [row['kb'] for row in reply['structuredContent']['result']])
        warning, = {text.split(': ', 1)[1] for text in reply['structuredContent']['warnings']}
        self.assertIn("the package owns the names ['engineering']", warning)

    def test_alias_annotation_extension_requires_type_and_visibility(self):
        self.config.write_text(json.dumps({'one': {'path':'one.sqlite3', 'annotation_extensions': {
            'project_code': {'type':'string', 'visible':True},
            'review_count': {'type':'number', 'visible':False},
        }}}))
        self.assertEqual(read_config(self.config), {'one':'one.sqlite3'})
        self.assertEqual(read_annotation_extensions(self.config), {'one':{
            'project_code': {'type':'string', 'visible':True},
            'review_count': {'type':'number', 'visible':False},
        }})
        self.config.write_text(json.dumps({'one': {'path':'one.sqlite3', 'annotation_extensions': {
            'project_code': {'type':'string'},
        }}}))
        with self.assertRaisesRegex(ValueError, 'explicit visibility'):
            read_config(self.config)
    def test_legacy_entry(self):
        path = KB/'engineering'/'engineering.sqlite3'
        if not path.is_file():
            self.skipTest('requires the legacy source checkout snapshot')
        before = digest(path)
        with client('--db', path, 'mcp') as send:
            names = {t['name'] for t in send('tools/list')['tools']}
            self.assertEqual(names, {'source','discover','get','select','evaluate'})
            reply = send('tools/call', dict(name='source', arguments=dict(id='R-FHWA-METHOD')))
            self.assertTrue(reply['structuredContent']['result']['citation']['locator'])
        self.assertEqual(before, digest(path))


TOOL_REQUIRED = {
    'list_kbs': [], 'search_kbs': [], 'search_autocomplete': ['term'], 'discover': ['kb'],
    'select': ['kb', 'kind', 'goal', 'scope'], 'get': ['kb', 'id'], 'evaluate': ['kb', 'id'], 'source': ['kb', 'id'],
    'statements': ['kb'], 'passages': ['kb'], 'facts': ['kb'], 'meanings': ['kb', 'term'], 'private_records': ['kb'],
    'fact_record': ['kb', 'id'], 'private_record_exact': ['kb', 'id', 'revision'],
    'media_record': ['kb', 'id'], 'discovery_record': ['kb', 'source_id'], 'statement_source': ['kb', 'id'],
    'passage_source': ['kb', 'id'], 'impact': ['kb', 'kind', 'id'],
    'answer_goal': ['kb', 'triple'], 'consult_case': ['kb', 'observations'],
    'find_rules': ['kb', 'task'],
}


class ListSteps(unittest.TestCase):
    """The lists of a file read the records of the request, and not each written form."""

    def setUp(self):
        import search_index
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name).resolve() / 'forms.sqlite3'
        self.count = 400
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript((KB / 'schema.sql').read_text())
            db.executescript((KB / 'ontology.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Publisher','Guide')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('ed','doc','3','test','https://example.test/guide')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','5.2')")
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                           "VALUES(?,'sec','definition',?,'test','','active','fixture')", [(f's-{n}', f'text {n}') for n in range(20)])
            db.executemany("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,summary,statement_id) VALUES(?,'sec',?,?,'text',?)",
                           [(f'p-{n}', n + 1, f'page {n}', f's-{n}') for n in range(20)])
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES('d','joinery')")
            for n in range(self.count):
                db.execute("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'concept')", (f'e-{n:04}',))
                db.execute("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES(?,?,'d',?,'domain_passage',?)",
                           (f'm-{n:04}', f'e-{n:04}', f'text {n}', f'p-{n % 20}'))
                db.execute('INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,?,?)', (f'f-{n:04}', f'Joint {n}', 'en', f'joint {n}'))
                db.execute("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type,passage_id) VALUES(?,?,'canonical',?)", (f'm-{n:04}', f'f-{n:04}', f'p-{n % 20}'))
                db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id) VALUES(?,?,'uses',?,'entity','asserted',?)",
                           (f'x-{n:04}', f'e-{n:04}', f'e-{(n + 1) % self.count:04}', f'p-{n % 20}'))
        env = patch.dict(os.environ, XDG_CACHE_HOME=str(self.path.parent / 'cache'))
        env.start()
        self.addCleanup(env.stop)
        self.build = lambda: search_index.build_index(self.path)

    def read(self, name, **args):
        """The records of a call, its SQL statements and the count of its steps."""
        statements, steps = [], [0]
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.set_trace_callback(statements.append)
            db.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1)
            rows = mcp_catalog.meanings(db, args) if name == 'meanings' else records(db, name, args)
        return rows, statements, steps[0]

    def test_a_term_reads_its_meanings_and_gives_the_answer_of_the_complete_read(self):
        asked = [dict(term='joint 7'), dict(term='JOINT  7'), dict(term='m-0007'), dict(term='joint'), dict(term='7'), dict(term='-'),
                 dict(term='joint 7', language='en'), dict(term='joint 7', language='fr')]
        complete = [self.read('meanings', **args) for args in asked]
        self.assertEqual([len(rows) for rows, *_ in complete][:3], [1, len(complete[1][0]), 1])
        self.assertEqual(complete[0][0][0]['source_title'], 'Guide')
        self.build()
        for args, (rows, _, steps) in zip(asked, complete):
            with self.subTest(args=args):
                found = self.read('meanings', **args)
                self.assertEqual(found[0], rows)
        self.assertLess(self.read('meanings', term='joint 7')[2], complete[0][2] / 2)

    def test_a_term_gives_its_meanings_in_each_form_of_unicode(self):
        written = ['\u30c7\u30fc\u30bf\u99c6\u52d5\u30c6\u30b9\u30c8', '\uc810\uac80', 'Data \uc6cc\ud06c', '\u30d1\u30a4\u30d7', '\u30d0\u30a4\u30d7', '\ufee1caf\u00e9', '\u0e40\u0e1e\u0e25\u0e32',
                   '\u8f74\u627f \u8ba1\u7b97']
        kinds = ('NFC', 'NFD', 'NFKC', 'NFKD')
        stored = sorted({unicodedata.normalize(kind, text) for text in written for kind in kinds})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES(?,?,'und',?)",
                           [(f'u-{n}', text, text) for n, text in enumerate(stored)])
            db.executemany("INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES(?,?,'canonical')",
                           [(f'm-{n + 1:04}', f'u-{n}') for n in range(len(stored))])
        asked = {*stored, *map(mcp_catalog._normalize, stored)}
        found = lambda term: [row['meaning_id'] for row in self.read('meanings', term=term, limit=100)[0]]
        complete = {term: found(term) for term in asked}
        self.build()
        for term in sorted(asked):
            with self.subTest(term=ascii(term)):
                self.assertGreater(len(complete[term]), 0)
                self.assertEqual(found(term), complete[term])
                self.assertLess(self.read('meanings', term=term)[2], self.read('meanings', term='-')[2] / 2)

    def test_the_subject_and_the_object_of_a_fact_share_one_read_of_the_written_forms(self):
        rows, statements, _ = self.read('facts', term='joint 77')
        self.assertEqual([row['fact_id'] for row in rows], ['x-0076', 'x-0077'])
        self.assertEqual(sum(text.count('normalized(written_form)') for text in statements), 1)

    def test_the_pages_of_the_facts_of_a_term_read_the_written_forms_one_time(self):
        whole = self.read('facts', term='joint')[0]
        self.assertEqual(len(whole), self.count)
        found, reads = [], 0
        for offset in range(0, self.count, 50):
            rows, statements, steps = self.read('facts', term='joint', limit=50, offset=offset)
            found += rows
            reads += sum(text.count('normalized(written_form)') for text in statements)
        self.assertEqual((found, reads), (whole, 0))        # the complete list read them
        from file_cache import _VALUES
        _VALUES.clear()
        self.assertEqual(self.read('facts', term='joint', limit=50, offset=150)[0], whole[150:200])

    def test_a_page_of_the_media_reads_its_own_rows(self):
        from catalog_ranking import browse
        from catalog_search import search_media
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript((KB / 'media_reference.sql').read_text())
            db.executemany("INSERT INTO media_reference(media_reference_id,media_type,title,provider,canonical_uri,record_id,revision,mime_type,observed_at,passage_id) "
                           "VALUES(?,'image',?,'P','https://example.test/i',?,'1','image/png','2026-01-01','p-1')", [(f'i-{n}', f'Title {n % 7}', f'r-{n}') for n in range(900)])
        def page(call):
            steps = [0]
            with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1)
                return call(db), steps[0]
        lists = (lambda db, offset: browse(db, 'f', {'media'}, dict(kind='media', offset=offset))['rows'],
                 lambda db, offset: search_media(db, limit=30, offset=offset), lambda db, offset: search_media(db, 'title', limit=30, offset=offset))
        for number, call in enumerate(lists):
            with self.subTest(number=number):
                pages = [page(lambda db: call(db, offset)) for offset in range(0, 900, 30)]
                ids = [row.get('id') or row['media_reference_id'] for rows, _ in pages for row in rows]
                self.assertEqual(ids, sorted((f'i-{n}' for n in range(900)), key=lambda ident: (int(ident[2:]) % 7, 'r' + ident[1:])))
                self.assertLess(max(steps for _, steps in pages[2:]), pages[0][1] / 3)

    def test_a_page_of_definitions_reads_the_meanings_one_time(self):
        rows, statements, _ = self.read('statements')
        self.assertEqual(len(rows), 20)
        self.assertEqual([[meaning['meaning_id'] for meaning in row['ontology_meanings']] for row in rows],
                         [['m-' + row['statement_id'][2:].zfill(4)] for row in rows])
        self.assertEqual(rows[3]['ontology_meanings'][0]['forms'][0]['form_type'], 'canonical')
        self.assertEqual(sum('m.definition' in text for text in statements), 1)


def statement_source(path, statements):
    with closing(sqlite3.connect(path)) as db:
        db.executescript((KB/'schema.sql').read_text())
        db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Fixture document')")
        db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                   "VALUES('edition','doc','1','fixture','urn:fixture')")
        db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition','1')")
        db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,"
                       "status,acquisition) VALUES(?,'section','definition',?,'fixture','','active','fixture')",
                       statements)
        db.commit()
    reader = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    reader.row_factory = sqlite3.Row
    reader.execute('PRAGMA query_only=ON')
    return reader


class Exchange:
    """One server process of a package folder, which a test can change while the process runs."""

    def __init__(self, test, folder, *command):
        self.number = 0
        environment = dict(os.environ, HOME=str(folder), XDG_CACHE_HOME=str(folder / 'cache'), XDG_CONFIG_HOME=str(folder / 'settings'))
        self.errors = open(folder / 'stderr', 'w+')
        test.addCleanup(self.errors.close)
        self.process = subprocess.Popen([sys.executable, '-B', *command], cwd=folder / 'project', text=True,
                                        env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors)
        test.addCleanup(self.close)
        self.ask('initialize', protocolVersion='2025-06-18', capabilities={}, clientInfo=dict(name='package-test', version='1'))
        self.line(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized', params={})))

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            self.process.wait(timeout=30)
        self.process.stdout.close()

    def line(self, text):
        print(text, file=self.process.stdin, flush=True)

    def reply(self):
        line = self.process.stdout.readline()
        if not line:
            self.errors.seek(0)
            raise AssertionError('the server closed the connection: ' + self.errors.read()[-800:])
        return json.loads(line)

    def ask(self, method, **params):
        self.number += 1
        self.line(json.dumps(dict(jsonrpc='2.0', id=self.number, method=method, params=params)))
        return self.reply()

    def call(self, name, **args):
        result = self.ask('tools/call', name=name, arguments=args)['result']
        return result['isError'], result['content'][0]['text']


class ClientLoading(unittest.TestCase):
    """The fields that tell a client when to use the server and which tools to load at the start."""

    def replies(self, schemas, enabled=None):
        messages = [dict(id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                    dict(method='notifications/initialized'), dict(id=2, method='tools/list')]
        lines = [json.dumps(dict(message, jsonrpc='2.0')) + '\n' for message in messages]
        out = io.StringIO()
        resource_mcp.serve(None, None, io.StringIO(''.join(lines)), out, schemas, enabled=enabled)
        return [json.loads(line)['result'] for line in out.getvalue().splitlines()]

    def test_initialize_gives_short_instructions_for_each_server(self):
        for schemas, first in ((CATALOG_TOOLS, 'search_kbs'), (resource_mcp.SCHEMAS, 'discover')):
            text = self.replies(schemas)[0]['instructions']
            self.assertLessEqual(len(text), 1200)
            for part in ('engineering decisions', first, 'get', 'gives no permission', 'stays missing', 'disable'):
                self.assertIn(part, text)
            # Each tool that the text names is a tool of this server.
            self.assertLessEqual(set(re.findall(r'\b[a-z]+_[a-z_]+\b', text)), set(schemas))

    def test_three_tools_load_at_the_start_and_the_others_have_no_field(self):
        for schemas, expected in ((CATALOG_TOOLS, {'search_kbs', 'find_rules', 'get'}), (resource_mcp.SCHEMAS, {'get'})):
            tools = self.replies(schemas)[1]['tools']
            marked = {tool['name']: tool['_meta'] for tool in tools if '_meta' in tool}
            self.assertEqual(marked, {name: {'anthropic/alwaysLoad': True} for name in expected})

    def test_a_disabled_server_gives_instructions_and_no_tool(self):
        initialize, listing = self.replies(CATALOG_TOOLS, enabled=lambda: False)
        self.assertIn('disable', initialize['instructions'])
        self.assertEqual(listing['tools'], [])

    def test_the_native_launcher_answers_both_inventory_and_search(self):
        # A copy of the package without databases, so the test opens no file of the checkout.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        (root / 'project').mkdir()
        for pattern in (*resource_mcp.PackageFiles.PATTERNS, 'installers/native/launch.py'):
            for path in KB.parent.glob(pattern):
                target = root / 'package' / path.relative_to(KB.parent)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(path, target)
        server = Exchange(self, root, root / 'package/installers/native/launch.py', 'mcp')
        for name, arguments in (('list_kbs', dict(detail='references')),
                                ('search_kbs', dict(term='regression test selection after a change', page_size=8,
                                                    detail='references'))):
            failed, text = server.call(name, **arguments)
            self.assertFalse(failed, text)
            self.assertTrue(json.loads(text)['aliases'])


class ChangedPackage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.package = self.root / 'package'
        (self.root / 'project').mkdir()
        source = KB.parent
        for pattern in resource_mcp.PackageFiles.PATTERNS:
            for path in source.glob(pattern):
                target = self.package / path.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(path, target)

    def absent(self):
        (self.package).rename(self.root / 'moved')

    def test_a_changed_module_changes_no_running_server(self):
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        # A file of a later version meets the modules in memory: a name is absent, and a module does not compile.
        (self.package / 'kb/settings.py').write_text('later = True\n')
        for name in ('kb/catalog_search.py', 'harness/local_models.py', 'kb/consult.py'):
            (self.package / name).write_text('def broken(:\n')
        for _ in range(2):
            failed, text = server.call('list_kbs', detail='references')
            self.assertFalse(failed, text)
        self.assertTrue(json.loads(text)['aliases'])

    def test_an_absent_package_gives_its_reason_and_the_next_call_answers_again(self):
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        self.absent()
        failed, text = server.call('list_kbs', detail='references')
        self.assertTrue(failed)
        self.assertIn('package files of this server changed after its start: contracts/', text)
        self.assertIn('Start the server again', text)
        self.assertIn('the package file kb/mcp-catalog.json is absent. ', text)
        self.assertNotIn(str(self.root), text)
        (self.root / 'moved').rename(self.package)
        self.assertFalse(server.call('list_kbs', detail='references')[0])

    def test_a_changed_data_file_is_named(self):
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        (self.package / 'kb/mcp-catalog.json').write_text('{"engineering": ')
        failed, text = server.call('list_kbs')
        self.assertTrue(failed)
        self.assertIn('the package file kb/mcp-catalog.json holds invalid JSON at line 1, column 17. '
                      '1 package files of this server changed after its start: kb/mcp-catalog.json.', text)

    def test_the_owner_capture_logs_each_call_once_and_changes_no_reply(self):
        store = self.root / 'store.sqlite3'
        statement_source(store, [('S-1', 'A secret valve closes.')]).close()
        config = self.root / 'catalog.json'
        config.write_text(json.dumps({'store': str(store)}))
        project = self.root / 'project'
        calls = [('search_kbs', dict(term='secret valve')), ('statement_source', dict(kb='store', id='absent')), ('list_kbs', {})]

        def replies():
            server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp', '--config', config)
            found = [server.ask('tools/call', name=name, arguments=args)['result'] for name, args in calls]
            server.close()
            return [(row['isError'], re.sub(r'"[a-z_]*(?:elapsed|time)[a-z_]*": *[0-9.e-]+', '', row['content'][0]['text'])) for row in found]

        off = replies()
        self.assertEqual([path.name for path in project.iterdir()], [])
        events = project / '_local/events.md'
        for folder in ('_local', '.engineering-skills'):
            (project / folder).mkdir(mode=0o700)
        events.touch(mode=0o600)
        setting = project / '.engineering-skills/capture.json'
        setting.write_text('{"enabled":true,"path":"_local/events.md"}')
        setting.chmod(0o600)
        self.assertEqual(replies(), off)
        raw = events.read_text()
        rows = [json.loads(line[len('ENGSK-INCIDENT v1 '):-len(' END')]) for line in raw.splitlines() if line]
        failures = [row for row in rows if row['kind'] == 'failure.observation']
        self.assertEqual(len(failures), int(off[1][0]))
        if failures:
            self.assertEqual(failures[0]['operation'], 'statement_source')
        rows = [row for row in rows if row['kind'] == 'use']
        self.assertEqual([(row['kind'], row['family'], row['name']) for row in rows],
                         [('use', 'search', 'search_kbs'), ('use', 'record', 'statement_source')])
        self.assertEqual((rows[1]['input_refs'], rows[1]['outcome']), (['absent'], 'refused' if off[1][0] else 'no match'))
        self.assertNotIn('secret', raw)
        events.chmod(0o400)
        self.assertEqual(replies(), off)
        self.assertEqual(events.read_text(), raw)

    def test_a_package_file_that_is_absent_or_damaged_from_the_start_is_named(self):
        for name, content, tail in (('kb/mcp-catalog.json', None, 'is absent'),
                                    ('kb/mcp-catalog.json', b'{broken', 'holds invalid JSON at line 1, column 2'),
                                    ('kb/mcp-catalog.json', b'\xff{}', 'holds no UTF-8 text')):
            file = self.package / name
            before = file.read_bytes()
            file.write_bytes(content) if content else file.unlink()
            server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
            for detail in ('full', 'references'):
                with self.subTest(name=name, content=content, detail=detail):
                    self.assertEqual(server.call('list_kbs', detail=detail), (True, f'the package file {name} {tail}. Install the package again, and start the server again.'))
            file.write_bytes(before)

    def test_a_catalogue_file_of_the_caller_is_named_without_its_folder(self):
        config = self.root / 'my-catalog.json'
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp', '--config', str(config))
        failed, text = server.call('list_kbs')
        self.assertTrue(failed)
        self.assertRegex(text, r'^the catalogue file my-catalog.json is absent\. The option --config .* key catalog of .* MCP_CATALOG of \.env\.local names it$')
        for content, reason in (('{"a": ', ' holds invalid JSON at line 1, column 7'), ('[]', ': MCP config requires an object of KB aliases and files'),
                                ('{"a": "x", "a": "y"}', ': duplicate JSON field: a')):
            config.write_text(content)
            with self.subTest(content=content):
                self.assertEqual(server.call('list_kbs'), (True, 'the catalogue file my-catalog.json' + reason))

    def test_a_damaged_project_file_is_named(self):
        folder = self.root / 'project/.engineering-skills'
        folder.mkdir()
        (folder / 'data.json').write_text('{"inputs": ]')
        self.assertEqual(Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp').call('list_kbs'), (True, 'project data.json holds invalid JSON at line 1, column 12'))

    def test_a_module_that_does_not_load_refuses_only_its_calls(self):
        (self.package / 'kb/catalog_search.py').write_text('def broken(:\n')
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        failed, text = server.call('search_kbs', term='bearing', sources=['engineering'], detail='references')
        self.assertTrue(failed)
        self.assertIn('The server could not answer search_kbs (SyntaxError: ', text)
        self.assertNotIn('changed after its start', text)
        self.assertNotIn(str(self.root), text)
        self.assertTrue(server.ask('tools/list')['result']['tools'])

    def test_a_deep_request_gets_an_error_and_the_next_request_an_answer(self):
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        server.line('{"jsonrpc":"2.0","id":9,"method":"tools/call","params":' + '[' * 60000 + ']' * 60000 + '}')
        reply = server.reply()
        self.assertEqual((reply['id'], reply['error']['code']), (None, -32700))
        self.assertIn('nested', reply['error']['message'])
        self.assertEqual(server.ask('ping')['result'], {})

    def test_a_refusal_keeps_its_text_after_a_package_change(self):
        files = resource_mcp.PackageFiles(self.package)
        unchanged = {ValueError('unknown KB alias'): 'unknown KB alias', sqlite3.OperationalError('database is locked'): 'database is locked',
                     FileNotFoundError(2, 'No such file', '/data/other.json'): 'the file other.json is absent',
                     PermissionError(13, 'Permission denied', '/data/other.json'): 'the file other.json gives no content: Permission denied'}
        for error, text in unchanged.items():
            with self.subTest(error=error):
                self.assertEqual(files.reason(error, 'facts'), text)
        files.project = Path('/data').resolve()
        self.assertEqual(files.reason(FileNotFoundError(2, 'No such file', '/data/x/other.json'), 'facts'), 'the project file x/other.json is absent')
        files.project = None
        for error in (KeyError('triple'), TypeError("'<' not supported between instances of 'int' and 'str'")):
            with self.subTest(error=error), redirect_stderr(io.StringIO()) as log:
                text = files.reason(error, 'facts')
                self.assertRegex(text, '^The server could not answer facts: an unexpected value in the arguments or in the stored records ended the call')
                self.assertNotIn(str(error), text)
                self.assertIn(type(error).__name__, log.getvalue())
        (self.package / 'kb/settings.py').write_text('later = True\n')
        for error, text in unchanged.items():
            with self.subTest(error=error, changed=True):
                self.assertEqual(files.reason(error, 'facts'), text)
        with redirect_stderr(io.StringIO()) as log:
            text = files.reason(ImportError(f'cannot import name x from settings ({self.package}/kb/settings.py)'), 'facts')
        self.assertIn('(ImportError: cannot import name x from settings (kb/settings.py)). 1 package files', text)
        self.assertIn('ImportError', log.getvalue())

    def test_a_further_error_of_a_call_and_of_a_later_answer_gets_a_reply(self):
        def query(db, name, args):
            if args['id'] == 'now':
                raise AttributeError('no such part')
            late = Future()
            late.set_exception(RuntimeError('provider ended'))
            return late
        messages = [dict(id=1, method='initialize', params=dict(protocolVersion='2025-06-18')), dict(method='notifications/initialized'),
                    *(dict(id=number, method='tools/call', params=dict(name='get', arguments=dict(id=ident)))
                      for number, ident in enumerate(('now', 'late'), 2)), dict(id=['bad'], method='ping'), dict(id=4, method='ping')]
        out = io.StringIO()
        with redirect_stderr(io.StringIO()):
            resource_mcp.serve(None, query, io.StringIO(''.join(json.dumps(dict(jsonrpc='2.0', **row)) + '\n' for row in messages)), out)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual([row['id'] for row in replies], [1, 2, 3, None, 4])
        self.assertEqual([row['result']['content'][0]['text'] for row in replies[1:3]], [
            'The server could not answer get (AttributeError: no such part).', 'The server could not answer get (RuntimeError: provider ended).'])

    def test_a_text_without_a_utf_8_form_gets_a_reply_and_the_connection_stays_open(self):
        server = Exchange(self, self.root, self.package / 'kb/resources.py', 'mcp')
        half = '\ud83d'         # the first half of a surrogate pair
        for args in (dict(term=half, detail='references'), dict(term='a', sources=[half], detail='references'),
                     dict(term=half), dict(term='a', sources=[half])):
            with self.subTest(args=ascii(args)):
                failed, text = server.call('search_kbs', **args)
                self.assertFalse(failed, ascii(text))
                self.assertEqual(json.loads(text)['outcome'], 'incomplete')
        failed, text = server.call('list_kbs', **{half: 1})
        self.assertTrue(failed)
        self.assertIn('unknown argument: ' + half, text)
        self.assertEqual(server.ask('ping')['result'], {})

    def test_a_line_or_an_id_without_a_utf_8_form_gets_a_reply(self):
        lines = (b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"a":"\xff"}}\n'
                 b'{"jsonrpc":"2.0","id":"\\ud83d","method":"initialize","params":{"protocolVersion":"2025-06-18"}}\n'
                 b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        out = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
        resource_mcp.serve(None, None, io.TextIOWrapper(io.BytesIO(lines), encoding='utf-8'), out)
        replies = [json.loads(line) for line in out.buffer.getvalue().splitlines()]
        self.assertEqual([row['id'] for row in replies], [None, '\ud83d', 2])
        self.assertEqual(replies[0]['error']['code'], -32700)
        self.assertEqual(replies[2]['result'], {})

    def test_the_measured_size_of_a_reply_is_the_written_size(self):
        for text in ('plain', 'é 仕事', 'é \ud83d'):
            with self.subTest(text=ascii(text)):
                result = resource_mcp.tool_result(dict(term=text))
                self.assertEqual(resource_mcp.result_bytes(dict(term=text)), len(resource_mcp.wire_text(result).encode('utf-8')))
                self.assertEqual(json.loads(resource_mcp.wire_text(result)), result)

    def test_the_server_starts_the_collector_of_python_less_often(self):
        before = gc.get_threshold()
        self.addCleanup(gc.set_threshold, *before)
        self.addCleanup(gc.unfreeze)
        with patch.object(mcp_catalog, 'serve_knowledge') as serve:
            mcp_catalog.serve_catalog(None, None)
        serve.assert_called_once()
        self.assertTrue(gc.isenabled())
        self.assertEqual(gc.get_threshold(), mcp_catalog.COLLECTOR_THRESHOLDS)
        self.assertGreater(gc.get_freeze_count(), 0)

    def test_the_server_loads_the_modules_of_its_calls_before_the_first_request(self):
        path = self.root / 'store.sqlite3'
        with closing(sqlite3.connect(path)) as db:
            for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
                db.executescript((KB / name).read_text(encoding='utf-8'))
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','Fixture','Rules for tanks')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('e','d','1','fixture','urn:e')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','1')")
            db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES('t','s','requirement','Each outlet valve closes.','','','active','fixture')")
            db.execute("INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator,summary) VALUES('p','s','t','1','An outlet valve.')")
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('f','x:tank','x:hasPart','x:valve','asserted','p')")
            db.execute("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) VALUES('r',1,'case','A valve leaks.','Close it.','p')")
            db.commit()
        config = self.root / 'catalog.json'
        config.write_text(json.dumps({'store': path.name}))
        fact = ['x:tank', 'x:hasPart', 'x:valve']
        calls = [('list_kbs', {}), ('list_kbs', dict(detail='references')), *(('search_kbs', dict(term=term, sources=['store'], **extra)) for term in (
            'valve', 'absent words') for extra in ({}, dict(detail='references'))), ('search_autocomplete', dict(term='val', sources=['store'])),
            *((name, dict(kb='store', term='valve')) for name in ('statements', 'passages', 'facts')),
            ('meanings', dict(kb='store', term='valve')), ('statement_source', dict(kb='store', id='t')), ('passage_source', dict(kb='store', id='p')),
            ('fact_record', dict(kb='store', id='f')), ('impact', dict(kb='store', kind='fact', id='f')),
            ('discovery_record', dict(kb='store', source_id='d')), ('find_rules', dict(kb='store', task='A valve leaks.')),
            ('answer_goal', dict(kb='store', triple=fact)),
            ('consult_case', dict(kb='store', observations=[
                dict(id='o', triple=fact, origin='log', evidence_id='log-1'),
                dict(id='n', triple=['x:tank', 'x:pressure', '4'], kind='literal', datatype='http://www.w3.org/2001/XMLSchema#decimal',
                     origin='log', evidence_id='log-2')]))]
        program = """
import importlib, json, sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path[:0] = [str(root / 'kb'), str(root)]
from resources import query
import mcp_catalog
own = lambda: {name for name, module in list(sys.modules.items()) if str(getattr(module, '__file__', None) or '').startswith((str(root / 'kb'), str(root / 'harness')))}
from harness import components, policy
from harness.state import Store
for name in mcp_catalog.CALL_MODULES:
    importlib.import_module(name)
before, answered = own(), []
with mcp_catalog.coordinator(Path(sys.argv[2]), query, project=Path(sys.argv[3])) as (call, _):
    for name, args in json.loads(sys.argv[4]):
        try:
            call(None, name, args)
            answered.append(name)
        except (ValueError, KeyError) as error:
            print(name, error, file=sys.stderr)
print(json.dumps([sorted(own() - before), answered]))
"""
        result = subprocess.run([sys.executable, '-B', '-c', program, KB.parent, config, self.root / 'project', json.dumps(calls)],
                                capture_output=True, text=True, env=dict(os.environ, XDG_CACHE_HOME=str(self.root / 'cache'), XDG_CONFIG_HOME=str(self.root / 'settings')))
        self.assertEqual(result.returncode, 0, result.stderr)
        loaded, answered = json.loads(result.stdout)
        self.assertEqual(answered, [name for name, _ in calls], result.stderr)
        self.assertEqual(loaded, [], 'a call loads these modules: add them to mcp_catalog.CALL_MODULES')


class ToolTexts(unittest.TestCase):
    def test_tool_list_keeps_names_and_required_lists_and_describes_each_argument(self):
        from resource_mcp import tools_list
        tools = tools_list(CATALOG_TOOLS)
        self.assertEqual({tool['name']: tool['inputSchema']['required'] for tool in tools}, TOOL_REQUIRED)
        for tool in tools:
            with self.subTest(tool=tool['name']):
                self.assertTrue(tool['description'])
                for key, prop in tool['inputSchema']['properties'].items():
                    self.assertIn('Example:', prop.get('description', ''), key)

    def test_unknown_argument_error_names_the_accepted_arguments(self):
        import io
        from resource_mcp import serve, validate_arguments
        with self.assertRaises(ValueError) as caught:
            validate_arguments('meanings', {'kb': 'engineering', 'form': 'ontology'}, CATALOG_TOOLS)
        text = str(caught.exception)
        self.assertIn('unknown argument: form', text)
        self.assertIn('missing argument: term', text)
        self.assertIn('accepted arguments: kb, term, language, as_of, limit, offset', text)
        self.assertIn('required arguments: kb, term', text)
        requests = [dict(jsonrpc='2.0', id=1, method='initialize', params=dict(protocolVersion='2025-06-18')),
                    dict(jsonrpc='2.0', method='notifications/initialized'),
                    dict(jsonrpc='2.0', id=2, method='tools/call',
                         params=dict(name='meanings', arguments={'kb': 'engineering', 'form': 'ontology'}))]
        output = io.StringIO()
        serve(None, lambda *_: self.fail('query must not run'),
              io.StringIO(''.join(json.dumps(r) + '\n' for r in requests)), output, CATALOG_TOOLS)
        reply = json.loads(output.getvalue().splitlines()[-1])['result']
        self.assertTrue(reply['isError'])
        self.assertIn('accepted arguments: kb, term', reply['content'][0]['text'])
        from resources import checked_args
        with self.assertRaisesRegex(ValueError, 'unknown query input: form; accepted arguments: id, rev, snapshot'):
            checked_args({'form': 'x'}, 'id rev snapshot')

    def test_unknown_alias_error_names_the_available_aliases(self):
        catalog = {'engineering': {'kb': 'engineering', 'tools': ['statements']},
                   'broken': {'kb': 'broken', 'error': 'missing file or not a regular file', 'tools': []}}
        dispatch = catalog_dispatch(catalog, lambda *_: self.fail('query must not run'))
        with self.assertRaises(ValueError) as caught:
            dispatch({}, 'statements', {'kb': 'engineering-resources'})
        self.assertEqual(str(caught.exception),
                         'unknown KB alias: engineering-resources; available aliases: engineering')

    def test_search_reply_names_the_action_for_a_missing_search_index_file(self):
        import os
        from unittest.mock import patch
        from catalog_search import search_kbs
        from search_index import build_index, _cache_path
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, XDG_CACHE_HOME=str(Path(folder)/'cache')):
            root = Path(folder)
            with ExitStack() as stack:
                missing = stack.enter_context(closing(statement_source(root/'missing.sqlite3', [('M-1', 'bearing seal')])))
                indexed = stack.enter_context(closing(statement_source(root/'indexed.sqlite3', [('I-1', 'bearing cage')])))
                build_index(root/'indexed.sqlite3')
                self.assertFalse(_cache_path(root/'missing.sqlite3').exists())
                files = sorted(path.relative_to(root) for path in root.rglob('*'))
                tools = ['statements', 'statement_source']
                catalog = {'missing': {'kb': 'missing', 'tools': tools}, 'indexed': {'kb': 'indexed', 'tools': tools}}
                databases = {'missing': missing, 'indexed': indexed}
                dispatch = catalog_dispatch(catalog, lambda *_: {'result': []})
                result = search_kbs(databases, catalog, {'term': 'bearing', 'page_size': 10}, dispatch, records)
                states = {state['kb']: state for state in result['sources']}
                self.assertEqual(states['missing']['index_cause'], 'missing')
                self.assertIn('kb/search_index.py build --db "$KB_PATH"', states['missing']['action'])
                self.assertIn('alias missing', states['missing']['action'])
                self.assertEqual(states['indexed']['index'], 'ready')
                self.assertNotIn('action', states['indexed'])
                self.assertEqual(list(result)[:4], ['requested', 'selected', 'sources', 'matches'])
                self.assertIn(('indexed', 'I-1'), {(row['kb'], row['id']) for row in result['matches']})
                self.assertEqual(files, sorted(path.relative_to(root) for path in root.rglob('*')))
                Path(str(_cache_path(root/'indexed.sqlite3')) + '-wal').touch()
                filtered = search_kbs(databases, catalog, {'term': '', 'page_size': 10,
                                                           'annotation_filters': {'unresolved': True}}, dispatch, records)
                states = {state['kb']: state for state in filtered['sources']}
                self.assertEqual(states['missing']['index'], 'missing')
                self.assertEqual(states['indexed']['index'], 'unavailable')
                for alias in ('missing', 'indexed'):
                    self.assertEqual(states[alias]['outcome'], 'incomplete')
                    self.assertIn('kb/search_index.py build --db "$KB_PATH"', states[alias]['action'])
                    self.assertIn('alias ' + alias, states[alias]['action'])

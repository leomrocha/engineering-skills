"""Tests of the code import of the table sources and the database sources (kb/table_import.py) and of the build steps
maps, import and link of kb/build.py. Each test writes its synthetic files at test time in a temporary folder."""
import contextlib
from contextlib import closing
from datetime import date
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
import subprocess
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import extract  # noqa: E402
import ontology  # noqa: E402
import table_import  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_extract_tables import CLAML, TABS, biff_workbook  # noqa: E402

CSV = 'code;label;definition;parent;unit\nA;pump;A machine that moves a fluid.;;kW\nB;Valve;A part that stops a flow.;A;\n'
SSSOM = ('subject_id\tsubject_label\tpredicate_id\tobject_id\tobject_label\tmapping_justification\tconfidence\n'
         'q:A\tpump\tskos:exactMatch\tx:9\tPumpe\tsemapv:ManualMappingCuration\t0.9\n'
         'q:B\tvalve\tskos:closeMatch\t\t\tsemapv:ManualMappingCuration\t0.5\n')


def kb_keys():
    keys = json.loads((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
    keys.pop('extractions', None)
    return json.dumps(keys)


def make_database(path):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('CREATE TABLE term(code TEXT PRIMARY KEY, name TEXT, broader TEXT)')
        connection.executemany('INSERT INTO term VALUES (?,?,?)', [('T1', 'tank', None), ('T2', 'Pipe', 'T1')])


def csv_map(digest, label='label', status='proposed'):
    return {'@context': table_import.CONTEXT, 'url': 'q.csv', 'dc:created': '2026-12-14',
            'dc:modified': '2026-12-14', 'dc:creator': 'agent', 'kb:status': status, 'kb:source_sha256': digest,
            'tables': [{'url': 'q.csv', 'tableSchema': {'kb:kind': 'class', 'columns': [
                {'titles': 'code', 'kb:field': 'code'},
                {'titles': label, 'kb:field': 'label', 'lang': 'en'},
                {'titles': 'definition', 'kb:field': 'definition', 'lang': 'en'},
                {'titles': 'parent', 'kb:field': 'parent', 'propertyUrl': 'rdfs:subClassOf'},
                {'titles': 'unit', 'kb:field': 'fact', 'propertyUrl': 'kb:unit'}]}}]}


def database_map(digest):
    return {'@context': table_import.CONTEXT, 'url': 's.sqlite3', 'dc:created': '2026-12-14',
            'dc:modified': '2026-12-14', 'dc:creator': 'agent', 'kb:status': 'proposed', 'kb:source_sha256': digest,
            'tables': [{'url': 'term', 'tableSchema': {'aboutUrl': 'http://s.example/{code}', 'kb:kind': 'concept', 'columns': [
                {'titles': 'code', 'kb:field': 'code'},
                {'titles': 'name', 'kb:field': 'label'},
                {'titles': 'broader', 'kb:field': 'parent', 'propertyUrl': 'skos:broader'}]}}]}


def write_language_results(out):
    """Write the result file of build step language-check for the sources q and s without a language: a result that is
    not sure. With mode log, the step finishes and the texts of q and s without a tag get the tag und."""
    Path(out).mkdir(parents=True, exist_ok=True)
    result = dict(language=None, sure=False, by='agent', reason='the sample holds codes and short labels only')
    (Path(out) / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {'q': result, 's': result}}))


class TableImportBuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        self.src = self.tmp / 'src'
        self.src.mkdir()
        (self.src / 'q.csv').write_text(CSV, encoding='utf-8')
        make_database(self.src / 's.sqlite3')
        (self.src / 'c.xml').write_text(CLAML.replace('Quarx chapter', 'Pump'), encoding='utf-8')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id='q', path='src/q.csv'), dict(id='s', path='src/s.sqlite3'),
                                                 dict(id='c', path='src/c.xml', language='xx')])
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text(kb_keys())
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}))
        self.out = self.tmp / 'out'
        write_language_results(self.out)

    def build(self, **options):
        options.setdefault('language_check', 'log')
        return build.build(self.db, self.listing, self.out, 3, **options)

    def write_map(self, source_id, data):
        path = table_import.map_path(self.tmp, source_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding='utf-8')

    def write_maps(self, **options):
        self.write_map('q', csv_map(acquire.sha256_file(self.src / 'q.csv'), **options))
        self.write_map('s', database_map(acquire.sha256_file(self.src / 's.sqlite3')))

    def write_marker(self, step):
        open_work = [{'check': qualified, 'item': build.item_key(qualified.split('.', 1)[1], row),
                      'reason': 'no source passage states the missing part'}
                     for qualified, rows in build.check_lists(self.db, step, self.out)['lists'].items()
                     for row in rows]
        (self.out / 'agent-done').mkdir(exist_ok=True)
        (self.out / 'agent-done' / f'{step}.json').write_text(json.dumps({'step': step, 'open_work': open_work}))

    def rows(self, sql, *parameters):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return db.execute(sql, parameters).fetchall()

    def test_build_stops_at_maps_with_the_columns_and_sample_rows_of_each_source_with_publisher_columns(self):
        state = self.build()
        self.assertEqual(state['next']['step'], 'maps')
        self.assertEqual(state['finished'][-1], 'language-check')
        maps = {entry['id']: entry for entry in state['next']['inputs']['maps']}
        self.assertEqual(sorted(maps), ['q', 's'])
        self.assertEqual(maps['q']['status'], 'missing')
        self.assertEqual(maps['q']['map'], str(self.tmp / 'maps' / 'q.csvw.json'))
        [table] = maps['q']['tables']
        self.assertEqual((table['table'], table['columns'], table['rows']),
                         ('q.csv', ['code', 'label', 'definition', 'parent', 'unit'], 2))
        self.assertEqual(table['sample'][0]['locator'], 'q.csv {"row":1}')
        self.assertEqual(maps['s']['tables'][0]['columns'], ['code', 'name', 'broader'])
        self.assertEqual(state['next']['inputs']['prompt'], build.MAPS_PROMPT)
        self.assertTrue((ROOT / build.MAPS_PROMPT).is_file())

    def test_build_imports_the_csv_the_database_and_the_claml_file_and_the_agent_steps_skip_them(self):
        self.build()
        self.write_maps()
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['records']['maps'], {'q': 'proposed', 's': 'proposed'})
        record = state['records']['import']
        self.assertEqual(sorted(record['files']), ['c', 'q', 's'])
        self.assertEqual(record['rows'], {'q': {'rows': 2, 'failed': 0}, 's': {'rows': 2, 'failed': 0},
                                          'c': {'rows': 5, 'failed': 0}})
        self.assertEqual(table_import.read_errors(self.out), [])
        entities = dict(self.rows('SELECT entity_id,iri FROM kb_entity'))
        self.assertIn('q:A', entities)
        self.assertEqual(entities['http://s.example/T2'], 'http://s.example/T2')
        self.assertIn('c:Q10', entities)
        self.assertIn('c:modifier:M1:0', entities)
        forms = set(self.rows('SELECT m.entity_id,f.written_form,f.language,mf.form_type FROM kb_meaning m '
                              'JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form f USING(form_id)'))
        self.assertIn(('q:A', 'pump', 'en', 'canonical'), forms)
        self.assertIn(('http://s.example/T1', 'tank', 'und', 'canonical'), forms)
        self.assertIn(('c:Q10', 'Blent2 fever', 'xx', 'canonical'), forms)
        definitions = dict(self.rows('SELECT entity_id,definitions FROM kb_meaning'))
        self.assertEqual(json.loads(definitions['q:A']),
                         [{'@value': 'A machine that moves a fluid.', '@language': 'en'}])
        facts = set(self.rows('SELECT subject,predicate,object,object_kind FROM kb_fact'))
        self.assertIn(('q:B', 'rdfs:subClassOf', 'q:A', 'entity'), facts)
        self.assertIn(('q:A', 'kb:unit', 'kW', 'literal'), facts)
        self.assertIn(('http://s.example/T2', 'skos:broader', 'http://s.example/T1', 'entity'), facts)
        self.assertIn(('c:Q10', 'rdfs:subClassOf', 'c:Q1', 'entity'), facts)
        self.assertIn(('c:Q10', 'kb:claml_modifiedby', 'c:modifier:M1', 'entity'), facts)
        self.assertIn(('c:Q10', 'kb:claml_rubric_note', 'First part. Second part.', 'literal'), facts)
        passages = dict(self.rows("SELECT locator,section_id FROM src_source_passage"))
        self.assertEqual(passages['q.csv {"row":1}'], 'sec:q')
        cited = self.rows("SELECT p.locator FROM kb_fact f JOIN src_source_passage p USING(passage_id) "
                          "WHERE f.subject='q:B' AND f.predicate='rdfs:subClassOf'")
        self.assertEqual(cited, [('q.csv {"row":2}',)])
        # The agent steps before step link skip the structured sources: no text, no row of the checks.
        documents = {d['id']: d for d in state['next']['inputs']['documents']}
        self.assertEqual({key: (d['text'], d['format'], d['map'], d['reason']) for key, d in documents.items()},
                         {key: (None, None, None, build.IMPORT_REASON) for key in ('q', 's', 'c')})
        structured = {'doc:q', 'doc:s', 'doc:c', 'q:A', 'q:B', 'c:Q10'}
        for step in build.SKIPS_STRUCTURED:
            for rows in build.check_lists(self.db, step, self.out)['lists'].values():
                self.assertFalse({str(row[0]) for row in rows} & structured, step)
        unfiltered = build.check_lists(self.db, 'terms')['lists']['coverage.document_without_term_run']
        self.assertEqual(sorted(row[0] for row in unfiltered), ['doc:c', 'doc:q', 'doc:s'])

    def test_link_step_follows_facts_with_the_imported_sources_and_the_link_candidates(self):
        self.build()
        self.write_maps()
        self.build()
        for step in ('terms', 'meanings', 'facts'):
            self.write_marker(step)
            state = self.build()
        self.assertEqual(state['next']['step'], 'link')
        self.assertEqual(state['finished'][-1], 'facts')
        inputs = state['next']['inputs']
        self.assertEqual(inputs['prompt'], build.LINK_PROMPT)
        self.assertTrue((ROOT / build.LINK_PROMPT).is_file())
        self.assertEqual(sorted((entry['id'], entry['section'], entry['schema']) for entry in inputs['imported']),
                         [('c', 'sec:c', 'claml'), ('q', 'sec:q', 'map'), ('s', 'sec:s', 'map')])
        candidates = json.loads(Path(inputs['candidates']['file']).read_text())['candidates']
        self.assertEqual(inputs['candidates']['count'], len(candidates))
        pairs = {(c['entity_id'], c['other_entity_id']) for c in candidates}
        self.assertIn(('q:A', 'c:Q1'), pairs)
        self.assertIn(('c:Q1', 'q:A'), pairs)
        self.write_marker('link')
        state = self.build()
        self.assertEqual(state['next']['step'], 'checks')
        self.assertEqual(state['finished'][-1], 'link')

    def test_map_with_a_wrong_column_name_sends_the_rows_to_the_error_document(self):
        self.build()
        self.write_maps(label='lable')
        state = self.build()
        record = state['records']['import']
        self.assertEqual(record['rows']['q'], {'rows': 2, 'failed': 2})
        errors = [line for line in table_import.read_errors(self.out) if line['source'] == 'q']
        self.assertEqual([line['record'] for line in errors], ['q.csv {"row":1}', 'q.csv {"row":2}'])
        self.assertEqual({line['step'] for line in errors}, {'import'})
        self.assertIn('the table holds no column lable of the map', errors[0]['reason'])
        self.assertTrue(all(line['time'] for line in errors))
        self.assertEqual(self.rows("SELECT entity_id FROM kb_entity WHERE entity_id LIKE 'q:%'"), [])
        self.assertIn(('http://s.example/T1',), self.rows('SELECT entity_id FROM kb_entity'))

    def test_row_without_a_code_goes_to_the_error_document_and_the_other_rows_go_into_the_database(self):
        (self.src / 'q.csv').write_text(CSV + ';nameless;;;\n', encoding='utf-8')
        self.build()
        self.write_maps()
        record = self.build()['records']['import']
        self.assertEqual(record['rows']['q'], {'rows': 3, 'failed': 1})
        [error] = table_import.read_errors(self.out)
        self.assertEqual((error['source'], error['record'], error['reason']),
                         ('q', 'q.csv {"row":3}', f'no value of the code column code. {table_import.ROW_EFFECT}'))
        self.assertEqual(len(self.rows("SELECT entity_id FROM kb_entity WHERE entity_id LIKE 'q:%'")), 2)

    def test_wait_for_reviewed_maps_stops_on_a_proposed_map_until_the_user_reviews_it(self):
        self.write_maps()
        state = self.build(wait_for_reviewed_maps=True)
        self.assertEqual(state['next']['step'], 'maps')
        self.assertTrue(state['wait_for_reviewed_maps'])
        self.assertEqual({entry['id']: entry['status'] for entry in state['next']['inputs']['maps']},
                         {'q': 'proposed', 's': 'proposed'})
        state = self.build()
        self.assertEqual(state['next']['step'], 'maps')
        self.write_maps(status='reviewed')
        self.write_map('s', dict(database_map(acquire.sha256_file(self.src / 's.sqlite3')), **{'kb:status': 'reviewed'}))
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['records']['maps'], {'q': 'reviewed', 's': 'reviewed'})

    def test_stale_invalid_and_rejected_maps_wait_for_a_new_map(self):
        self.write_map('q', csv_map('0' * 64))
        self.write_map('s', dict(database_map(acquire.sha256_file(self.src / 's.sqlite3')), **{'kb:status': 'maybe'}))
        state = self.build()
        statuses = {entry['id']: entry['status'] for entry in state['next']['inputs']['maps']}
        self.assertEqual(statuses['q'], 'stale')
        self.assertTrue(statuses['s'].startswith('invalid: kb:status'), statuses['s'])
        self.write_maps(status='rejected')
        state = self.build()
        self.assertEqual({entry['id']: entry['status'] for entry in state['next']['inputs']['maps']},
                         {'q': 'rejected'})

    def test_changed_map_imports_the_source_again_and_an_equal_map_keeps_it(self):
        self.build()
        self.write_maps()
        self.build()
        state = build.build(self.db, self.listing, self.out, 3, rerun='import')
        self.assertEqual(state['records']['import']['files'], ['q', 's', 'c'])
        state = build.build(self.db, self.listing, self.out, 3, rerun='maps')
        self.assertEqual(state['records']['import']['files'], [])
        self.assertEqual(sorted(state['records']['import']['kept']), ['c', 'q', 's'])
        data = csv_map(acquire.sha256_file(self.src / 'q.csv'))
        data['tables'][0]['tableSchema']['columns'][4] = {'titles': 'unit', 'kb:field': 'ignore'}
        self.write_map('q', data)
        state = build.build(self.db, self.listing, self.out, 3, rerun='maps')
        self.assertEqual(state['records']['import']['files'], ['q'])
        self.assertTrue(state['imported']['q'].startswith(acquire.sha256_file(self.src / 'q.csv')))
        self.assertTrue(state['imported']['q'].endswith(' map ' + table_import.map_digest(self.tmp, 'q')))
        # The new map ignores the column unit: the import closes the fact of the earlier import.
        self.assertEqual(self.rows("SELECT valid_until FROM kb_fact WHERE subject='q:A' AND predicate='kb:unit'"),
                         [(date.today().isoformat(),)])
        # The new map ignores the definitions and gives the labels the tag fr: one current meaning per entity.
        columns = data['tables'][0]['tableSchema']['columns']
        columns[1] = {'titles': 'label', 'kb:field': 'label', 'lang': 'fr'}
        columns[2] = {'titles': 'definition', 'kb:field': 'ignore'}
        self.write_map('q', data)
        state = build.build(self.db, self.listing, self.out, 3, rerun='maps')
        self.assertEqual(state['records']['import']['files'], ['q'])
        current = self.rows("SELECT entity_id,definition FROM kb_meaning WHERE valid_until IS NULL "
                            "AND entity_id LIKE 'q:%' ORDER BY 1")
        self.assertEqual(current, [('q:A', ''), ('q:B', '')])
        forms = self.rows("SELECT m.entity_id,f.written_form,f.language FROM kb_meaning m JOIN kb_meaning_form mf "
                          "USING(meaning_id) JOIN kb_lexical_form f USING(form_id) WHERE m.valid_until IS NULL "
                          "AND m.entity_id LIKE 'q:%' ORDER BY 1")
        self.assertEqual(forms, [('q:A', 'pump', 'fr'), ('q:B', 'Valve', 'fr')])
        # The parent fact stays current: the new import gives it again.
        self.assertEqual(self.rows("SELECT valid_until FROM kb_fact WHERE subject='q:B' AND "
                                   "predicate='rdfs:subClassOf'"), [(None,)])

    def test_a_new_import_without_a_date_stores_no_end_date_and_names_the_open_records(self):
        self.build()
        self.write_maps()
        self.build()
        dates = ("SELECT count(*) FROM (SELECT valid_until FROM kb_fact UNION ALL SELECT valid_until FROM kb_meaning "
                 "UNION ALL SELECT valid_until FROM kb_fact_passage_x) WHERE valid_until IS NOT NULL").replace(
                     'kb_fact_passage_x', ontology.SUPPORT_TABLE)
        for content in ('{"declaration": []}', None):
            with self.subTest(content=content):
                (self.tmp / 'checks.json').unlink(missing_ok=True)
                if content:
                    (self.tmp / 'checks.json').write_text(content)
                data = csv_map(acquire.sha256_file(self.src / 'q.csv'))
                columns = data['tables'][0]['tableSchema']['columns']
                columns[2] = {'titles': 'definition', 'kb:field': 'ignore'}
                columns[4] = {'titles': 'unit', 'kb:field': 'ignore'}
                data['dc:modified'] = '2026-01-02' if content else '2026-01-03'
                self.write_map('q', data)
                before = self.rows("SELECT m.entity_id,f.written_form FROM kb_meaning m JOIN kb_meaning_form USING(meaning_id) "
                                   "JOIN kb_lexical_form f USING(form_id) WHERE m.entity_id LIKE 'q:%'")
                result = build.build(self.db, self.listing, self.out, 3, rerun='maps')
                [fact] = [f for f, in self.rows("SELECT fact_id FROM kb_fact WHERE subject='q:A' AND predicate='kb:unit'")]
                [line] = [line for line in table_import.read_errors(self.out) if 'No date was given' in line['reason']]
                self.assertEqual(line['source'], 'q')
                self.assertIn('No end date was stored, and these records stay open', line['reason'])
                self.assertIn(fact, line['reason'])
                self.assertEqual(self.rows(dates), [(0,)])
                self.assertEqual(result['records']['import']['files'], ['q'])
                # An open meaning keeps its forms.
                after = self.rows("SELECT m.entity_id,f.written_form FROM kb_meaning m JOIN kb_meaning_form USING(meaning_id) "
                                  "JOIN kb_lexical_form f USING(form_id) WHERE m.entity_id LIKE 'q:%'")
                self.assertLessEqual(set(before), set(after))

    def test_new_import_of_a_held_meaning_withdraws_the_forms_that_it_gives_no_more(self):
        self.build()
        self.write_maps()
        self.build()
        data = csv_map(acquire.sha256_file(self.src / 'q.csv'))
        data['tables'][0]['tableSchema']['columns'][1] = {'titles': 'label', 'kb:field': 'label', 'lang': 'fr'}
        self.write_map('q', data)
        build.build(self.db, self.listing, self.out, 3, rerun='maps')
        forms = self.rows("SELECT f.written_form,f.language,mf.form_type FROM kb_meaning m JOIN kb_meaning_form mf "
                          "USING(meaning_id) JOIN kb_lexical_form f USING(form_id) WHERE m.valid_until IS NULL "
                          "AND m.entity_id='q:A'")
        self.assertEqual(forms, [('pump', 'fr', 'canonical')])
        self.assertEqual(self.rows("SELECT count(*) FROM kb_meaning WHERE entity_id='q:A'"), [(1,)])

    def test_new_import_replaces_the_error_lines_of_the_earlier_import(self):
        self.build()
        self.write_maps(label='lable')
        self.build()
        build.build(self.db, self.listing, self.out, 3, rerun='import')
        errors = [line for line in table_import.read_errors(self.out) if line['source'] == 'q']
        self.assertEqual([line['record'] for line in errors], ['q.csv {"row":1}', 'q.csv {"row":2}'])

    def test_import_in_pages_of_one_record_gives_the_records_of_one_page(self):
        self.build()
        self.write_maps()
        self.build()
        other, out = self.tmp / 'paged/kb.sqlite3', self.tmp / 'paged-out'
        maps = [table_import.map_path(self.tmp, name) for name in 'qs']
        for path in [self.tmp / 'kb.json', self.tmp / 'checks.json', *maps]:
            target = other.parent / path.relative_to(self.tmp)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
        write_language_results(out)
        with mock.patch.object(table_import, 'BATCH_ROWS', 1):
            build.build(other, self.listing, out, 3, language_check='log')
        queries = ('SELECT entity_id,iri,kind FROM kb_entity',
                   'SELECT meaning_id,entity_id,definition,definitions,examples,passage_id,valid_until FROM kb_meaning',
                   'SELECT meaning_id,form_id,form_type,passage_id FROM kb_meaning_form',
                   'SELECT fact_id,passage_id,annotations,valid_until FROM kb_fact',
                   'SELECT passage_id,section_id,locator FROM src_source_passage')
        for sql in queries:
            with closing(ontology.open_db(other, 'read')) as db:
                paged = sorted(db.execute(sql).fetchall(), key=repr)
            self.assertEqual(paged, sorted(self.rows(sql), key=repr), sql)

    def test_option_off_value_sets_the_automated_default_again(self):
        self.write_maps()
        state = self.build(wait_for_reviewed_maps=True)
        self.assertEqual(state['next']['step'], 'maps')
        state = self.build(wait_for_reviewed_maps=False)
        self.assertFalse(state['wait_for_reviewed_maps'])
        self.assertEqual(state['next']['step'], 'terms')
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--help'], capture_output=True,
                                text=True, cwd=ROOT)
        self.assertIn('--no-wait-for-reviewed-maps', result.stdout)

    def test_knowledge_base_of_engineering_skills_as_a_source_gets_no_map_no_import_and_no_merge(self):
        base = self.src / 'other.sqlite3'
        ontology.open_db(base, 'init').close()
        before = acquire.sha256_file(base)
        acquire.write_source_list(self.listing, acquire.read_source_list(self.listing)
                                  + [dict(id='k', path='src/other.sqlite3')])
        state = self.build()
        self.assertNotIn('k', {entry['id'] for entry in state['next']['inputs']['maps']})
        self.write_maps()
        state = self.build()
        record = state['records']['import']
        self.assertEqual(record['knowledge_bases'], ['k'])
        self.assertNotIn('k', record['files'] + record['kept'])
        self.assertNotIn('k', state['imported'])
        self.assertEqual(acquire.sha256_file(base), before)
        self.assertEqual(self.rows("SELECT count(*) FROM src_source_passage WHERE section_id='sec:k'"), [(0,)])
        # kb/extract.py writes no row file of a knowledge base source.
        entry = {item['id']: item for item in extract.read_manifest(self.out)['files']}['k']
        self.assertEqual((entry['class'], entry.get('knowledge_base'), entry.get('rows')), ('structured', True, None))
        self.assertFalse((self.out / 'rows' / 'k.jsonl').exists())
        # The keep rule keeps the entry without a row file.
        self.assertIn('k', extract.main(self.listing, self.out)['kept'])


def write_map_file(kb_folder, item, tables, status='proposed'):
    path = table_import.map_path(kb_folder, item['id'])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'@context': table_import.CONTEXT, 'url': item['file'], 'dc:created': '2026-12-14',
                                'dc:modified': '2026-12-14', 'dc:creator': 'agent', 'kb:status': status,
                                'kb:source_sha256': item['source_sha256'], 'tables': tables}), encoding='utf-8')


def code_label_table(url):
    return {'url': url, 'tableSchema': {'columns': [{'titles': 'code', 'kb:field': 'code'},
                                                    {'titles': 'label', 'kb:field': 'label', 'lang': 'en'}]}}


class FixedSchemaTest(unittest.TestCase):
    """The fixed schemas of .tabs and SSSOM rows, through import_source on a row file of kb/extract.py."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.db = self.tmp / 'kb.sqlite3'
        ontology.open_db(self.db, 'init').close()
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES ('general','general')")

    def run_import(self, name, text, language=None, map_tables=None, status='proposed'):
        src = self.tmp / name
        if isinstance(text, bytes):
            src.write_bytes(text)
        elif text is not None:
            src.write_text(text, encoding='utf-8')
        listing = self.tmp / 'sources.jsonl'
        entry = dict(id='t', path=name, **({'language': language} if language else {}))
        acquire.write_source_list(listing, [entry])
        out = self.tmp / 'out'
        item = extract.main(listing, out)['files'][0]
        schema = table_import.source_schema(out, item, src)
        if map_tables is not None:
            write_map_file(self.tmp, item, map_tables, status)
        self.out, self.item, self.entry = out, item, entry
        self.section()
        result = table_import.import_source(self.db, out, item, entry, self.tmp, 'general', schema)
        return (schema, result) + self.records()

    def section(self):
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute("INSERT OR IGNORE INTO source_document(document_id,issuer,title) VALUES ('doc:t','x','t')")
            db.execute("INSERT OR IGNORE INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES ('ed:t','doc:t','1','dataset','u')")
            db.execute("INSERT OR IGNORE INTO document_section(section_id,edition_id,locator) VALUES ('sec:t','ed:t','whole document')")

    def records(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            facts = set(db.execute('SELECT subject,predicate,object,annotations FROM kb_fact'))
            forms = set(db.execute('SELECT m.entity_id,f.written_form,f.language,mf.form_type FROM kb_meaning m '
                                   'JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form f USING(form_id)'))
        return facts, forms

    def test_tabs_codes_block(self):
        schema, result, facts, forms = self.run_import('q.tabs', TABS)
        self.assertEqual((schema, result['rows'], result['failed']), ('tabs', 4, 0))
        self.assertIn(('t:K1', 'Kappa one', 'und', 'canonical'), forms)
        self.assertIn(('t:K1', 'kb:tabs_oid', '1.2.3.1', None), facts)
        # The source states no kind: the import names the entities, and a kind that another source gave stays.
        self.assertEqual(result['gaps'], 1)
        with closing(ontology.open_db(self.db, 'update')) as db:
            [(finding,)] = db.execute('SELECT finding_json FROM src_review_gap').fetchall()
            ontology.load(db, dict(entities=[dict(entity_id='t:K1', kind='individual')]))
        self.assertIn('this source gives no kind for', finding)
        self.assertIn('a .tabs source states no kind.', finding)
        self.run_import('q.tabs', TABS)
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute("SELECT kind FROM kb_entity WHERE entity_id='t:K1'").fetchone(), ('individual',))

    def test_sssom_rows_give_one_fact_per_mapping_with_the_other_slots_as_annotations(self):
        schema, result, facts, forms = self.run_import('m.tsv', SSSOM)
        self.assertEqual((schema, result['rows'], result['failed']), ('sssom', 2, 1))
        [(subject, predicate, obj, annotations)] = [f for f in facts if f[1] == 'skos:exactMatch']
        self.assertEqual((subject, obj), ('q:A', 'x:9'))
        self.assertEqual(json.loads(annotations), {'confidence': 0.9,
                                                   'mapping_justification': 'semapv:ManualMappingCuration'})
        self.assertIn(('x:9', 'Pumpe', 'und', 'canonical'), forms)
        error, kind = table_import.read_errors(self.tmp / 'out')
        self.assertEqual(error['reason'], f'no value of the column object_id. {table_import.ROW_EFFECT}')
        self.assertIn('this source gives no kind for 2 entities, for example q:A: the source states no subject_type',
                      kind['reason'])

    def test_an_sssom_type_that_is_empty_or_unknown_gives_no_kind(self):
        rows = ('subject_id\tsubject_type\tpredicate_id\tobject_id\tobject_type\tmapping_justification\n'
                'q:A\towl class\tskos:exactMatch\tx:9\t\tsemapv:ManualMappingCuration\n'
                'q:B\tother type\tskos:exactMatch\tx:8\towl class\tsemapv:ManualMappingCuration\n')
        self.run_import('m.tsv', rows)
        with closing(ontology.open_db(self.db, 'read')) as db:
            kinds = dict(db.execute("SELECT entity_id,kind FROM kb_entity WHERE entity_id IN ('q:A','q:B','x:8','x:9')"))
        self.assertEqual(kinds, {'q:A': 'class', 'x:8': 'class', 'q:B': None, 'x:9': None})
        [kind] = table_import.read_errors(self.tmp / 'out')
        self.assertIn('this source gives no kind for 2 entities', kind['reason'])

    def test_sssom_label_of_an_entity_with_a_stored_definition_goes_to_the_stored_meaning(self):
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='q:A', kind='class')], meanings=[dict(
                meaning_id='mean:qa', entity_id='q:A', domain_id='general', definition='A machine.',
                definitions=[{'@value': 'A machine.', '@language': 'en'}], authority='general_reference',
                reference_title='x', reference_uri='https://example.org/x',
                reference_edition='1', reference_locator='p. 1')]))
        _, _, _, forms = self.run_import('m.tsv', SSSOM)
        with closing(ontology.open_db(self.db, 'read')) as db:
            meanings = db.execute("SELECT meaning_id FROM kb_meaning WHERE entity_id='q:A' AND valid_until IS NULL")
            self.assertEqual(meanings.fetchall(), [('mean:qa',)])
        self.assertIn(('q:A', 'pump', 'und', 'canonical'), forms)

    def test_second_import_of_one_source_keeps_one_error_line_per_failed_row(self):
        self.run_import('m.tsv', SSSOM)
        table_import.import_source(self.db, self.out, self.item, self.entry, self.tmp, 'general', 'sssom')
        self.assertEqual(sum('object_id' in line['reason'] for line in table_import.read_errors(self.out)), 1)
        self.assertEqual(len(table_import.read_errors(self.out)), 2)

    def test_map_fields_example_annotation_datatype_value_url_and_parent_from_about_url(self):
        text = ('code;name;sample;state;size;other;up\n'
                'A;pump;A pump of a car.;active;3;B;\nB;valve;;draft;;;A\n')
        columns = [{'titles': 'code', 'name': 'code', 'kb:field': 'code'},
                   {'titles': 'name', 'kb:field': 'label', 'lang': 'en'},
                   {'titles': 'sample', 'kb:field': 'example', 'lang': 'en'},
                   {'titles': 'state', 'kb:field': 'annotation', 'propertyUrl': 'kb:state'},
                   {'titles': 'size', 'kb:field': 'fact', 'propertyUrl': 'kb:size', 'datatype': 'integer'},
                   {'titles': 'other', 'name': 'other', 'kb:field': 'fact', 'propertyUrl': 'skos:related',
                    'valueUrl': 'z:{other}'},
                   {'titles': 'up', 'name': 'up', 'kb:field': 'parent', 'propertyUrl': 'rdfs:subClassOf'}]
        schema, result, facts, forms = self.run_import(
            'p.csv', text, map_tables=[{'url': 'p.csv', 'tableSchema': {'aboutUrl': 'z:{code}', 'columns': columns}}])
        self.assertEqual((schema, result['failed']), ('map', 0))
        facts = {(s, p, o): a for s, p, o, a in facts}
        self.assertEqual(json.loads(facts[('z:A', 'kb:size', '3')]), {'kb:state': 'active'})
        self.assertIn(('z:A', 'skos:related', 'z:B'), facts)
        self.assertIn(('z:B', 'rdfs:subClassOf', 'z:A'), facts)
        with closing(ontology.open_db(self.db, 'read')) as db:
            self.assertEqual(db.execute("SELECT datatype FROM kb_fact WHERE predicate='kb:size'").fetchall(),
                             [('xsd:integer',)])
            examples = db.execute("SELECT examples FROM kb_meaning WHERE entity_id='z:A'").fetchone()[0]
        self.assertEqual(json.loads(examples), [{'@value': 'A pump of a car.', '@language': 'en'}])
        self.assertIn(('z:A', 'pump', 'en', 'canonical'), forms)

    def import_map(self, text, columns, **schema):
        """The result of the import of the table t.csv with the map columns {title: field or column entry}."""
        entries = [dict({'titles': title}, **({'kb:field': c} if isinstance(c, str) else c))
                   for title, c in columns.items()]
        for entry in entries:
            entry.setdefault('name', entry['titles'])
        return self.run_import('t.csv', text, map_tables=[
            {'url': 't.csv', 'tableSchema': dict({'columns': entries, 'kb:kind': 'class'}, **schema)}])[1]

    def rows(self, sql):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return db.execute(sql).fetchall()

    def reasons(self):
        return [line['reason'] for line in table_import.read_errors(self.out)]

    BASE = {'code': 'code', 'label': 'label', 'definition': {'kb:field': 'definition', 'lang': 'en'}}

    def test_two_definitions_of_one_code_stay_with_their_rows_and_the_error_document_names_both(self):
        text = 'code,label,definition\nA,v,Rated at 10 bar.\nA,v,Rated at 16 bar.\nA,v,Rated at 10 bar.\n'
        sql = ('SELECT m.definition,p.locator FROM kb_meaning m JOIN src_source_passage p USING(passage_id) '
               'WHERE m.valid_until IS NULL ORDER BY 1')
        for _ in range(2):
            result = self.import_map(text, self.BASE)
            self.assertEqual((result['failed'], result['meanings'], result['disagreements']), (0, 2, 1))
            self.assertEqual(self.rows(sql), [('Rated at 10 bar.', 't.csv {"row":1}'),
                                              ('Rated at 16 bar.', 't.csv {"row":2}')])
            [reason] = self.reasons()
            for part in ('"Rated at 10 bar." from t.csv {"row":1}', '"Rated at 16 bar." from t.csv {"row":2}'):
                self.assertIn(part, reason)
        self.assertEqual(self.rows('SELECT count(*) FROM kb_meaning'), [(2,)])
        self.assertEqual(self.rows("SELECT count(*) FROM kb_meaning_form"), [(2,)])

    def test_definitions_of_two_languages_or_equal_definitions_give_one_meaning(self):
        columns = dict(self.BASE, texte={'kb:field': 'definition', 'lang': 'fr'})
        for number, text in enumerate(('code,label,definition,texte\nA,v,Ten bar.,Dix bar.\n',
                                       'code,label,definition,texte\nA,v,Ten bar.,\nA,v,,Dix bar.\n',
                                       'code,label,definition,texte\nA,v,Ten bar.,Dix bar.\nA,v,Ten bar.,\n')):
            with self.subTest(number=number):
                result = self.import_map(text, columns)
                self.assertEqual((result['meanings'], result['disagreements'], self.reasons()), (1, 0, []))
                [(definitions,)] = self.rows('SELECT definitions FROM kb_meaning WHERE valid_until IS NULL')
                self.assertEqual({d['@language']: d['@value'] for d in json.loads(definitions)},
                                 {'en': 'Ten bar.', 'fr': 'Dix bar.'})

    def test_a_disagreement_keeps_the_two_languages_of_each_row_together(self):
        columns = dict(self.BASE, texte={'kb:field': 'definition', 'lang': 'fr'})
        self.import_map('code,label,definition,texte\nA,v,Ten.,\nA,v,Sixteen.,Seize.\n', columns)
        stored = [{d['@language']: d['@value'] for d in json.loads(value)}
                  for value, in self.rows('SELECT definitions FROM kb_meaning ORDER BY definition')]
        self.assertEqual(stored, [{'en': 'Sixteen.', 'fr': 'Seize.'}, {'en': 'Ten.'}])

    def test_an_empty_template_cell_leaves_out_one_value_and_the_text_names_the_absent_column(self):
        columns = dict(self.BASE, country='ignore', supplier={'kb:field': 'fact', 'propertyUrl': 'kb:supplier',
                       'valueUrl': 's:{country}-{supplier}'}, max={'kb:field': 'fact', 'propertyUrl': 'kb:max'})
        head = 'code,label,definition,country,supplier,max\n'
        result = self.import_map(head + 'B,relief valve,opens,,acme,12\n', columns)
        self.assertEqual((result['failed'], result['failed_values'], result['entities']), (0, 1, 1))
        self.assertEqual(self.rows('SELECT subject,predicate,object FROM kb_fact'), [('t:B', 'kb:max', '12')])
        self.assertEqual(self.rows('SELECT definition FROM kb_meaning'), [('opens',)])
        [reason] = self.reasons()
        for part in ('column supplier', 'no value of the column country', 'The value "acme" of the column gives no fact'):
            self.assertIn(part, reason)
        gap = 'SELECT gap_id,locator,resolution IS NULL FROM src_review_gap'
        self.assertEqual(self.rows(gap), [('value_without_record', 't.csv {"row":1}', 1)])
        # The source gives the country: the fact enters, and the gap gets a resolution.
        result = self.import_map(head + 'B,relief valve,opens,fr,acme,12\n', columns)
        self.assertEqual((result['failed_values'], self.reasons()), (0, []))
        self.assertIn(('t:B', 'kb:supplier', 's:fr-acme'), self.rows('SELECT subject,predicate,object FROM kb_fact'))
        self.assertEqual(self.rows(gap), [('value_without_record', 't.csv {"row":1}', 0)])

    def test_a_row_without_a_code_gives_a_passage_with_its_text_and_a_gap_until_the_source_gives_the_code(self):
        head = 'code,label,definition\nA,v,d\n'
        passages = 'SELECT locator,summary FROM src_source_passage ORDER BY locator'
        gaps = 'SELECT gap_id,locator,resolution IS NULL,finding_json FROM src_review_gap ORDER BY ordinal'
        for _ in range(2):
            result = self.import_map(head + ',relief valve,opens at 12 bar\n', self.BASE)
            self.assertEqual((result['rows'], result['failed'], result['gaps']), (2, 1, 1))
            self.assertEqual(self.rows(passages), [('t.csv {"row":1}', None), (
                't.csv {"row":2}', 'label: relief valve; definition: opens at 12 bar')])
            [(gap, locator, open_gap, finding)] = self.rows(gaps)
            self.assertEqual((gap, locator, open_gap), ('row_without_record', 't.csv {"row":2}', 1))
            self.assertEqual([json.loads(finding)['reason']], self.reasons())
            self.assertIn('no value of the code column code', self.reasons()[0])
            self.assertIn('no entity, label, definition or fact', self.reasons()[0])
        self.import_map(head + 'R,relief valve,opens at 14 bar\n', self.BASE)
        self.assertEqual(self.rows(passages)[1:], [('t.csv {"row":2}', 'code: R; label: relief valve; definition: '
                                                    'opens at 14 bar')])
        self.assertEqual([row[:3] for row in self.rows(gaps)], [('row_without_record', 't.csv {"row":2}', 0)])
        self.assertIn(('t:R',), self.rows('SELECT entity_id FROM kb_entity'))
        # The code goes away again: the row of the new edition gives an open gap.
        self.import_map(head + ',relief valve,opens at 12 bar\n', self.BASE)
        self.assertEqual([row[2] for row in self.rows(gaps)], [1])

    def test_a_value_of_a_column_without_a_rule_gives_one_line_with_its_count(self):
        text = 'code,label\nA,pump\nB,valve,max 12 bar\nC,tank,max 14 bar\n'
        result = self.import_map(text, {'code': 'code', 'label': 'label'})
        self.assertEqual((result['failed'], result['entities']), (0, 3))
        [reason] = self.reasons()
        self.assertRegex(reason, r'columns without a rule in the map: column 3 \(2 values, first row t.csv \{"row":2\}\)')
        self.assertIn('in no record', reason)
        self.assertEqual(self.rows('SELECT gap_id,locator FROM src_review_gap'), [('columns_without_rule', 'table t.csv')])
        self.import_map(text, {'code': 'code', 'label': 'label', 'column 3': 'ignore'})
        self.assertEqual(self.reasons(), [])
        self.assertEqual(self.rows('SELECT resolution IS NULL FROM src_review_gap'), [(0,)])

    def test_an_annotation_column_with_a_public_name_gives_the_public_key(self):
        import annotation_schema
        columns = {'code': 'code', 'max': {'kb:field': 'fact', 'propertyUrl': 'kb:max'},
                   'unit': {'kb:field': 'annotation', 'propertyUrl': 'kb:unit'},
                   'colour': {'kb:field': 'annotation', 'propertyUrl': 'kb:colour'}}
        self.import_map('code,max,unit,colour\nA,2,mm,\n', columns)
        [(stored,)] = self.rows('SELECT annotations FROM kb_fact')
        self.assertEqual(annotation_schema.public_annotations(stored)['unit'], 'mm')
        self.assertEqual(self.reasons(), [])
        # A row without a unit gives a value without a unit. A private key stays in the record and has one line.
        self.import_map('code,max,unit,colour\nA,2,,red\n', columns)
        [(stored,)] = self.rows('SELECT annotations FROM kb_fact')
        self.assertEqual(json.loads(stored), {'kb:colour': 'red'})
        self.assertTrue(any('does not show: kb:colour (1 values' in reason for reason in self.reasons()), self.reasons())

    def test_a_record_of_an_earlier_import_shows_its_unit(self):
        import annotation_schema
        shown = annotation_schema.public_annotations
        self.assertEqual(shown('{"kb:unit": "mm"}'), {'unit': 'mm', 'schema_version': 1})
        self.assertEqual(shown({'unit': 'mm', 'kb:unit': 'in'})['unit'], 'mm')
        self.assertIsNone(shown({'kb:colour': 'red'}))
        self.assertEqual(annotation_schema.validate_annotation_fields({'kb:unit': 5}), ['unit'])

    def test_a_repeated_unit_title_gives_no_fact_the_unit_of_another_column(self):
        columns = {'code': 'code', 'min': {'kb:field': 'fact', 'propertyUrl': 'kb:min'},
                   'unit': {'kb:field': 'annotation', 'propertyUrl': 'kb:unit'},
                   'max': {'kb:field': 'fact', 'propertyUrl': 'kb:max'}}
        self.import_map('code,min,unit,max,unit\nA,1,mm,2,in\n', columns)
        self.assertEqual(self.rows('SELECT predicate,object,annotations FROM kb_fact ORDER BY 1'),
                         [('kb:max', '2', None), ('kb:min', '1', None)])
        text = '\n'.join(self.reasons())
        self.assertIn('annotation columns whose title the table repeats: unit (1 values', text)
        self.assertIn('unit (column 5)', text)
        # One unit column: each fact of the row keeps the unit.
        self.import_map('code,min,unit,max\nA,1,mm,2\n', columns)
        self.assertEqual({row[0] for row in self.rows('SELECT annotations FROM kb_fact')}, {'{"unit":"mm"}'})

    def test_a_title_with_a_comma_keeps_its_rows(self):
        columns = {'code': 'code', 'Length, mm': {'kb:field': 'fact', 'propertyUrl': 'kb:length'}}
        result = self.import_map('code,"Length, mm"\nA,2\nB,\n', columns)
        self.assertEqual(result['failed'], 0)
        self.assertEqual(self.rows('SELECT subject,object FROM kb_fact'), [('t:A', '2')])
        self.assertEqual(self.reasons(), [])

    def test_two_annotation_columns_with_one_public_key_keep_both_values(self):
        columns = {'code': 'code', 'max': {'kb:field': 'fact', 'propertyUrl': 'kb:max'}, 'unit': 'annotation',
                   'other': {'kb:field': 'annotation', 'propertyUrl': 'kb:unit'}}
        self.import_map('code,max,unit,other\nA,2,mm,in\n', columns)
        [(stored,)] = self.rows('SELECT annotations FROM kb_fact')
        self.assertEqual(json.loads(stored), {'unit': 'mm', 'kb:unit': 'in'})

    def test_a_parent_column_without_a_relation_states_no_subclass(self):
        result = self.import_map('code,up\nA,\nB,A\n', {'code': 'code', 'up': 'parent'})
        self.assertEqual(result['failed'], 0)
        self.assertEqual(self.rows('SELECT subject,predicate,object FROM kb_fact'), [('t:B', 'kb:parent', 't:A')])
        [reason] = self.reasons()
        self.assertIn('parent columns without propertyUrl in the map: up (1 values', reason)
        self.assertIn('The relation is unknown', reason)

    def test_a_map_without_a_kind_names_the_entities_and_a_stored_kind_stays(self):
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='t:A', kind='individual')]))
        columns = {'code': 'code', 'label': 'label'}
        self.import_map('code,label\nA,pump\nB,valve\n', columns, **{'kb:kind': None})
        self.assertEqual(dict(self.rows('SELECT entity_id,kind FROM kb_entity')), {'t:A': 'individual', 't:B': None})
        [reason] = self.reasons()
        self.assertIn('this source gives no kind for 1 entities, for example t:B: the map states no kb:kind for t.csv',
                      reason)
        self.assertIn('The column kb_entity.kind is empty for 1 of them', reason)
        self.assertEqual(self.rows('SELECT gap_id FROM src_review_gap'), [('entity_without_kind',)])
        self.import_map('code,label\nA,pump\nB,valve\n', columns)
        self.assertEqual(dict(self.rows('SELECT entity_id,kind FROM kb_entity')), {'t:A': 'individual', 't:B': 'class'})
        self.assertEqual(self.reasons(), [])
        self.assertEqual(self.rows('SELECT resolution IS NULL FROM src_review_gap'), [(0,)])

    def test_a_class_of_an_earlier_import_without_a_kind_is_named_as_unknown(self):
        with closing(ontology.open_db(self.db, 'load')) as db:
            ontology.load(db, dict(entities=[dict(entity_id='t:B', kind='class')]))
        self.import_map('code,label\nA,pump\nB,valve\n', {'code': 'code', 'label': 'label'}, **{'kb:kind': None})
        self.assertEqual(dict(self.rows('SELECT entity_id,kind FROM kb_entity')), {'t:A': None, 't:B': 'class'})
        [reason] = self.reasons()
        self.assertIn('this source gives no kind for 2 entities', reason)
        self.assertIn('kb_entity.kind is empty for 1 of them. It holds class for 1 of them from an earlier load', reason)

    def test_xlsx_xls_and_parquet_sources_through_their_map(self):
        import openpyxl
        import pyarrow
        import pyarrow.parquet
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = 'Feuil A'
        sheet.append(['code', 'label'])
        sheet.append(['X1', 'drum'])
        book.save(self.tmp / 'w.xlsx')
        (self.tmp / 'w.xls').write_bytes(biff_workbook([('Feuil A', [(0, 0, 'code'), (0, 1, 'label'),
                                                                     (1, 0, 'X2'), (1, 1, 'gear')])]))
        pyarrow.parquet.write_table(pyarrow.table({'code': ['X3'], 'label': ['shaft']}), self.tmp / 'w.parquet')
        for name, table, code, label in (('w.xlsx', 'Feuil A', 'X1', 'drum'), ('w.xls', 'Feuil A', 'X2', 'gear'),
                                         ('w.parquet', 'w.parquet', 'X3', 'shaft')):
            with self.subTest(name=name):
                schema, result, _, forms = self.run_import(name, None, map_tables=[code_label_table(table)])
                self.assertEqual((schema, result['rows'], result['failed']), ('map', 1, 0))
                self.assertIn((f't:{code}', label, 'en', 'canonical'), forms)

    def test_generic_json_source_imports_only_with_a_reviewed_map(self):
        out = self.tmp / 'out'
        (out / 'rows').mkdir(parents=True)
        (out / 'rows' / 'j.jsonl').write_text(json.dumps({'table': 'items', 'locator': 'items {"row":1}',
                                                          'columns': [['code', 'J1'], ['label', 'bolt']]}) + '\n')
        item = {'id': 'j', 'file': 'j.json', 'class': 'structured', 'rows': 'rows/j.jsonl', 'source_sha256': 'f' * 64,
                'table': [{'table': 'items', 'rows': 1, 'read': 1, 'header': ['columns: code, label']}]}
        self.assertEqual(table_import.source_schema(out, item, None), 'map')
        self.assertTrue(table_import.map_blocks(item, 'proposed', False))
        self.assertFalse(table_import.map_blocks(item, 'reviewed', False))
        self.assertFalse(table_import.map_blocks(dict(item, file='j.csv'), 'proposed', False))
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES ('doc:j','x','j')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES ('ed:j','doc:j','1','dataset','u')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES ('sec:j','ed:j','whole document')")
        write_map_file(self.tmp, item, [code_label_table('items')])
        with self.assertRaisesRegex(ValueError, 'status proposed; the import needs the status reviewed'):
            table_import.import_source(self.db, out, item, {'id': 'j'}, self.tmp, 'general', 'map')
        write_map_file(self.tmp, item, [code_label_table('items')], 'reviewed')
        result = table_import.import_source(self.db, out, item, {'id': 'j'}, self.tmp, 'general', 'map')
        self.assertEqual((result['rows'], result['failed'], result['entities']), (1, 0, 1))
        self.assertIn(('j:J1', 'bolt', 'en', 'canonical'), self.records()[1])

    def test_json_file_of_kb_extract_imports_only_through_a_reviewed_map(self):
        text = json.dumps({'version': 1, 'items': [{'code': 'J1', 'label': 'bolt'}, {'code': 'J2', 'label': 'nut'}]})
        with self.assertRaisesRegex(ValueError, 'status proposed; the import needs the status reviewed'):
            self.run_import('j.json', text, map_tables=[code_label_table('items')])
        self.assertEqual(table_import.source_schema(self.out, self.item, self.tmp / 'j.json'), 'map')
        self.assertEqual(self.item['table'][0]['header'], ['columns: code, label'])
        self.assertTrue(table_import.map_blocks(self.item, 'proposed', False))
        schema, result, _, forms = self.run_import('j.json', text, map_tables=[code_label_table('items')],
                                                   status='reviewed')
        self.assertEqual((schema, result['rows'], result['failed']), ('map', 2, 0))
        self.assertIn(('t:J1', 'bolt', 'en', 'canonical'), forms)
        self.assertIn(('t:J2', 'nut', 'en', 'canonical'), forms)


if __name__ == '__main__':
    unittest.main()

"""Tests of the error document of a build (kb/error_document.py) and of its use in kb/extract.py and kb/build.py:
the lines of a JSON file that does not parse, of a table source without a map and of an RDF parse error, the build
that reaches step gate, the report OUT/errors.md and the agent step recovery. Each test writes its synthetic files at
test time in a temporary folder."""
import contextlib
from datetime import date
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import error_document  # noqa: E402
import extract  # noqa: E402

TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
          '@prefix ex: <http://c.example/> .\n<http://c.example/onto> a owl:Ontology .\n'
          'ex:Pump a owl:Class ; rdfs:label "pump"@en .\n')
CSV = 'code;label\nA;pump\nB;valve\n'


def kb_keys():
    keys = json.loads((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
    keys.pop('extractions', None)
    return json.dumps(keys)


class ErrorDocumentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / 'out'

    def test_append_clear_read_and_failed_files(self):
        self.assertEqual(error_document.read(self.out), [])
        self.assertEqual(error_document.append(self.out, 'extract', 'a', [(None, 'read failed: x')]), 1)
        self.assertEqual(error_document.append(self.out, 'import', 'b', [('t {"row":1}', 'no code'), (None, 'map')]),
                         2)
        self.assertEqual(error_document.append(self.out, 'import', 'c', []), 0)
        lines = error_document.read(self.out)
        self.assertEqual([(line['step'], line['source'], line['record']) for line in lines],
                         [('extract', 'a', None), ('import', 'b', 't {"row":1}'), ('import', 'b', None)])
        self.assertTrue(all(line['time'] for line in lines))
        self.assertEqual(error_document.failed_files(self.out, ('extract',)), {'a': 'step extract: read failed: x'})
        self.assertEqual(sorted(error_document.failed_files(self.out, ('extract', 'import'))), ['a', 'b'])
        self.assertEqual(error_document.clear(self.out, 'import', 'b'), 2)
        self.assertEqual(error_document.append(self.out, 'extract', 'd', [(None, 'empty file')]), 1)
        self.assertEqual(error_document.clear(self.out, 'extract'), 2)
        self.assertEqual(error_document.read(self.out), [])

    def test_report_gives_the_counts_and_each_line_under_its_step_and_source(self):
        report = error_document.write_report(self.out.parent)
        self.assertEqual((report['lines'], report['sources']), (0, 0))
        self.assertIn('The build found no processing error.',
                      (self.out.parent / error_document.REPORT_FILE).read_text())
        error_document.append(self.out, 'extract', 'a', [(None, 'read failed:\nExpecting value')])
        error_document.append(self.out, 'import', 'b', [('t {"row":1}', 'no value of the code column code')])
        report = error_document.write_report(self.out)
        self.assertEqual(report, dict(file=str(self.out / 'errors.md'), lines=2, sources=2))
        text = (self.out / 'errors.md').read_text()
        self.assertIn('- Step `extract`, source `a`: 1\n', text)
        self.assertIn('### Step `extract`, source `a`\n\n- Whole file: read failed: Expecting value (', text)
        self.assertIn('### Step `import`, source `b`\n\n- Record `t {"row":1}`: no value of the code column code (',
                      text)
        self.assertIn('`--recovery`', text)

    def test_table_import_keeps_the_names_of_the_error_functions(self):
        import table_import
        self.assertIs(table_import.append_errors, error_document.append)
        self.assertIs(table_import.clear_errors, error_document.clear)
        self.assertIs(table_import.read_errors, error_document.read)
        self.assertEqual(table_import.ERRORS_FILE, 'errors.jsonl')


class ExtractErrorTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        (self.tmp / 'src').mkdir()
        self.out = self.tmp / 'out'

    def extract(self, files):
        for name, text in files.items():
            (self.tmp / 'src' / name).write_text(text, encoding='utf-8')
        listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(listing, [dict(id=Path(name).stem, path=f'src/{name}') for name in files])
        return extract.main(listing, self.out)

    def lines(self, source=None):
        return [line for line in error_document.read(self.out) if source in (None, line['source'])]

    def test_json_that_does_not_parse_gives_one_line_of_the_whole_file(self):
        self.extract({'j.json': '{"resourceType": "CodeSystem", '})
        [line] = self.lines()
        self.assertEqual((line['step'], line['source'], line['record']), ('extract', 'j', None))
        self.assertTrue(line['reason'].startswith('read failed: '), line['reason'])

    def test_rdf_parse_error_unsupported_file_and_metadata_error_give_one_line_each(self):
        manifest = self.extract({'r.ttl': 'this is no RDF <<<', 'x.java': 'class X {}', 'c.ttl': TURTLE})
        self.assertEqual({entry['id']: entry['class'] for entry in manifest['files']},
                         {'r': 'structured', 'x': 'unsupported', 'c': 'structured'})
        [rdf] = self.lines('r')
        self.assertEqual((rdf['step'], rdf['record']), ('extract', None))
        self.assertTrue(rdf['reason'].startswith('RDF parse failed: turtle: '), rdf['reason'])
        [java] = self.lines('x')
        self.assertEqual((java['record'], java['reason']), (None, 'class unsupported: no reader of the suffix .java'))
        self.assertEqual(self.lines('c'), [])
        self.assertEqual(extract.entry_errors(dict(id='p', file='p.pdf', **{'class': 'docling'},
                                                   metadata_error='no title')),
                         [('metadata', 'metadata read failed: no title')])
        self.assertEqual(extract.entry_errors(dict(id='d', file='d.sqlite3', **{'class': 'structured'},
                                                   database_gaps={'truncated_tables': [dict(table='t', rows=5,
                                                                                            read=3)],
                                                                  'tables_without_row_key': ['u']})),
                         [('table t', 'table truncated: 3 of 5 rows read'),
                          ('table u', 'table without a row key: no row read')])

    def test_table_without_a_row_key_gives_one_line(self):
        path = self.tmp / 'src' / 'd.sqlite3'
        with sqlite3.connect(path) as connection:
            connection.execute('CREATE TABLE t (rowid TEXT, _rowid_ TEXT, oid TEXT, label TEXT)')
            connection.execute("INSERT INTO t VALUES ('1', '2', '3', 'pump')")
        connection.close()
        listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(listing, [dict(id='d', path='src/d.sqlite3')])
        manifest = extract.main(listing, self.out)
        [entry] = manifest['files']
        gaps = entry['database_gaps']
        self.assertEqual(gaps['tables_without_row_key'], ['t'])
        self.assertEqual([table['table'] for table in gaps['truncated_tables']], ['t'])
        self.assertEqual([(line['record'], line['reason']) for line in self.lines('d')],
                         [('table t', 'table without a row key: no row read')])

    def test_second_run_gives_the_lines_of_kept_entries_again(self):
        self.extract({'r.ttl': 'this is no RDF <<<', 'x.java': 'class X {}', 'c.ttl': TURTLE})
        manifest = extract.main(self.tmp / 'sources.jsonl', self.out)
        self.assertLessEqual({'r', 'x'}, set(manifest['kept']))
        self.assertEqual(sorted((line['source'], line['record']) for line in self.lines()),
                         [('r', None), ('x', None)])

    def test_new_run_replaces_the_lines_of_step_extract_and_keeps_other_steps(self):
        self.extract({'j.json': '{', 'c.ttl': TURTLE})
        error_document.append(self.out, 'import', 'q', [(None, 'map missing')])
        listing = self.tmp / 'sources.jsonl'
        extract.main(listing, self.out)
        self.assertEqual([(line['step'], line['source']) for line in self.lines()], [('import', 'q'), ('extract', 'j')])


class BuildErrorTest(unittest.TestCase):
    """A build with a JSON file that does not parse, a table source without a map, an RDF parse error and a good
    Turtle file reaches step gate."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        src = self.tmp / 'src'
        src.mkdir()
        (src / 'j.json').write_text('{"concept": [', encoding='utf-8')
        (src / 'q.csv').write_text(CSV, encoding='utf-8')
        (src / 'r.ttl').write_text('this is no RDF <<<', encoding='utf-8')
        (src / 'c.ttl').write_text(TURTLE, encoding='utf-8')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id=name, path=f'src/{name}.{suffix}', language='en')
                                                 for name, suffix in (('j', 'json'), ('q', 'csv'), ('r', 'ttl'),
                                                                      ('c', 'ttl'))])
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text(kb_keys())
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}))
        self.out = self.tmp / 'out'

    def build(self, **options):
        return build.build(self.db, self.listing, self.out, 1, language_check='log', **options)

    def write_marker(self, step, data=None):
        (self.out / 'agent-done').mkdir(parents=True, exist_ok=True)
        (self.out / 'agent-done' / f'{step}.json').write_text(json.dumps(data or {'step': step, 'open_work': []}))

    def lines(self, source):
        return [line for line in error_document.read(self.out) if line['source'] == source]

    def run_to_the_gate(self):
        state = self.build()
        self.assertEqual(state['next']['step'], 'maps')
        self.assertEqual([entry['id'] for entry in state['next']['inputs']['maps']], ['q'])
        self.assertEqual(state['next']['marker'], str(self.out / 'agent-done' / 'maps.json'))
        self.write_marker('maps', {'step': 'maps', 'open_work': [{'id': 'q', 'reason': 'the columns hold no term'}]})
        state = self.build()
        for _ in range(len(build.AGENT_STEPS)):
            if state['status'] == 'complete':
                break
            self.write_marker(state['next']['step'])
            state = self.build()
        return state

    def test_each_error_gives_one_line_and_the_build_reaches_the_gate(self):
        state = self.run_to_the_gate()
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['finished'][-1], 'gate')
        [json_line] = self.lines('j')
        self.assertEqual((json_line['step'], json_line['record']), ('extract', None))
        self.assertTrue(json_line['reason'].startswith('read failed: '), json_line['reason'])
        [map_line] = self.lines('q')
        self.assertEqual((map_line['step'], map_line['record']), ('import', None))
        self.assertIn('status missing', map_line['reason'])
        self.assertIn('maps agent: the columns hold no term', map_line['reason'])
        [rdf_line] = self.lines('r')
        self.assertEqual((rdf_line['step'], rdf_line['record']), ('extract', None))
        self.assertTrue(rdf_line['reason'].startswith('RDF parse failed: '), rdf_line['reason'])
        self.assertEqual(self.lines('c'), [])
        self.assertEqual(state['records']['maps'], {'q': 'missing'})
        record = state['records']['import']
        self.assertEqual(record['files'], ['c'])
        self.assertEqual(sorted(record['not_imported']), ['q', 'r'])
        self.assertEqual(sorted(state['records']['verify-extraction']['failed_files']), ['ed:r'])
        self.assertEqual(state['errors'], dict(file=str(self.out / 'errors.md'), lines=3, sources=3))
        report = (self.out / 'errors.md').read_text()
        for source in ('j', 'q', 'r'):
            self.assertIn(f', source `{source}`: 1\n', report)
        self.assertNotIn('recovery', state['finished'])
        self.assertFalse(state.get('recovery'))

    def test_recovery_runs_only_on_a_request_of_the_user(self):
        self.run_to_the_gate()
        state = self.build(recovery=True)
        self.assertEqual(state['status'], 'waiting')
        self.assertTrue(state['recovery'])
        waiting = state['next']
        self.assertEqual(waiting['step'], 'recovery')
        self.assertEqual(waiting['marker'], str(self.out / 'agent-done' / 'recovery.json'))
        inputs = waiting['inputs']
        self.assertEqual((inputs['errors'], inputs['report'], inputs['lines']),
                         (str(self.out / 'errors.jsonl'), str(self.out / 'errors.md'), 3))
        self.assertEqual(inputs['prompt'], build.RECOVERY_PROMPT)
        self.assertTrue((ROOT / build.RECOVERY_PROMPT).is_file())
        # A run without the option keeps the request until the step finishes.
        self.assertEqual(self.build()['next']['step'], 'recovery')
        self.write_marker('recovery', {'step': 'recovery', 'recovered': [
            {'step': 'import', 'source': 'q', 'record': None, 'action': 'wrote maps/q.csvw.json'}],
            'open_work': [{'step': 'extract', 'source': 'j', 'record': None, 'reason': 'a bracket is missing'},
                          {'step': 'extract', 'source': 'r', 'record': None, 'reason': 'no RDF syntax'}],
            'rerun': 'maps'})
        state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertFalse(state['recovery'])
        self.assertEqual(state['records']['recovery'],
                         dict(lines=3, marker=str(self.out / 'agent-done' / 'recovery.json'), recovered=1,
                              open_work=2, rerun='maps'))
        # A new request moves the marker file aside and runs the step again.
        state = self.build(recovery=True)
        self.assertEqual(state['next']['step'], 'recovery')
        self.assertTrue((self.out / 'agent-done' / 'recovery.before-rerun-1.json').is_file())

    def test_recovery_without_a_line_finishes_with_no_stop(self):
        for name in ('j', 'q', 'r'):
            (self.tmp / 'src' / f'{name}.{dict(j="json", q="csv", r="ttl")[name]}').unlink()
        acquire.write_source_list(self.listing, [dict(id='c', path='src/c.ttl', language='en')])
        self.build()
        for step in ('terms', 'meanings', 'facts', 'link', 'checks'):
            self.write_marker(step)
            state = self.build(recovery=step == 'checks')
        self.assertEqual(state['status'], 'complete')
        self.assertEqual(state['records']['recovery'], {'lines': 0})
        self.assertEqual(state['errors']['lines'], 0)

    def test_failed_rdf_import_gives_one_line_and_the_step_continues(self):
        run_program = build.run_program

        def fail_on_c(script, *arguments):
            if script == 'rdfimport.py' and 'sec:c' in map(str, arguments):
                raise ValueError('rdfimport.py write failed: c.ttl:5: bad triple')
            return run_program(script, *arguments)

        self.write_marker('maps', {'step': 'maps', 'open_work': [{'id': 'q', 'reason': 'the columns hold no term'}]})
        with mock.patch.object(build, 'run_program', side_effect=fail_on_c):
            state = self.build()
        record = state['records']['import']
        self.assertEqual(record['files'], [])
        self.assertIn('bad triple', record['not_imported']['c'])
        self.assertNotIn('c', state['imported'])
        [line] = self.lines('c')
        self.assertEqual((line['step'], line['record']), ('import', None))
        # A new import of the source removes its earlier line.
        state = build.build(self.db, self.listing, self.out, 1, rerun='import')
        self.assertEqual(state['records']['import']['files'], ['c'])
        self.assertEqual(self.lines('c'), [])

    def test_recovery_marker_without_its_lists_or_with_an_unknown_step_stops_the_build(self):
        self.run_to_the_gate()
        self.build(recovery=True)
        for data, text in (({'step': 'recovery'}, 'the lists recovered and open_work'),
                           ({'step': 'recovery', 'recovered': [], 'open_work': None}, 'the lists recovered'),
                           ({'step': 'recovery', 'recovered': [], 'open_work': [], 'rerun': 'verify'},
                            "rerun 'verify' is no step")):
            self.write_marker('recovery', data)
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, text):
                self.build()
        self.write_marker('recovery', {'step': 'recovery', 'recovered': [], 'open_work': [], 'rerun': None})
        state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertIsNone(state['records']['recovery']['rerun'])

    def test_unsupported_file_goes_to_the_failed_files_of_step_verify_extraction(self):
        (self.tmp / 'src' / 'x.java').write_text('class X {}', encoding='utf-8')
        entries = acquire.read_source_list(self.listing)
        acquire.write_source_list(self.listing, entries + [dict(id='x', path='src/x.java', language='en')])
        state = self.build()
        self.assertEqual(state['next']['step'], 'maps')
        record = state['records']['verify-extraction']
        self.assertIn('ed:x', record['failed_files'])
        self.assertTrue(record['failed_files']['ed:x'].startswith('step extract: class unsupported: '))
        self.assertNotIn('ed:x', [entry['edition_id'] for entry in record['without_text']])

    def test_maps_marker_without_the_shape_stops_the_build(self):
        self.write_marker('maps', {'step': 'maps', 'open_work': [{'id': 'q'}]})
        with self.assertRaisesRegex(ValueError, 'open_work'):
            self.build()

    def test_pdf_gaps_give_one_line_each(self):
        self.out.mkdir()
        error_document.append(self.out, 'pdf-assemble', 'old', [('page 9', 'failed page: []')])
        count = build.log_pdf_gaps(self.out, {'p': {'failed_pages': [{'page': 3, 'defects': ['no text']}],
                                                    'not_found': [{'page': 4, 'text': 'x'}],
                                                    'unresolved_overlaps': [{'before': 'w1', 'after': 'w2',
                                                                             'pages': [5, 6]}]},
                                              'k': None})
        self.assertEqual(count, 3)
        self.assertEqual([(line['source'], line['record']) for line in error_document.read(self.out)],
                         [('p', 'page 3'), ('p', 'page 4'), ('p', 'pages 5-6')])

    def test_step_pdf_assemble_logs_the_gaps_of_assembled_and_kept_pdfs(self):
        self.out.mkdir()
        error_document.append(self.out, 'pdf-assemble', 'old', [('page 9', 'failed page: []')])
        entries = {'p': {'id': 'p'}, 'k': {'id': 'k', 'pdf_gaps': {'failed_pages': [{'page': 2, 'defects': []}]}}}
        gaps = {'failed_pages': [], 'not_found': [{'page': 4, 'text': 'x'}], 'unresolved_overlaps': []}
        with mock.patch.object(build, 'pdf_work', return_value=({'p'}, entries)), \
                mock.patch.object(build.extract, 'assemble', return_value=gaps) as assemble:
            result = build.run_step('pdf-assemble', self.db, self.listing, self.out, None)
        assemble.assert_called_once_with(self.out, 'p', self.listing, None)
        self.assertEqual(result, {'p': gaps, 'k': entries['k']['pdf_gaps']})
        self.assertEqual(sorted((line['source'], line['record']) for line in error_document.read(self.out)),
                         [('k', 'page 2'), ('p', 'page 4')])


class SkillTextTest(unittest.TestCase):
    def test_skill_and_prompts_name_the_error_document_and_the_recovery_step(self):
        skill = (ROOT / 'skills' / 'knowledge-curation' / 'SKILL.md').read_text(encoding='utf-8')
        for text in ('[--recovery]', '`OUT/errors.jsonl`', '`OUT/errors.md`', '`OUT/agent-done/maps.json`',
                     '`skills/knowledge-curation/agents/recovery.md`'):
            self.assertIn(text, skill)
        recovery = (ROOT / build.RECOVERY_PROMPT).read_text(encoding='utf-8')
        for text in ('one by one', '`recovered`', '`open_work`', '`rerun`', 'Open no database except'):
            self.assertIn(text, recovery)
        maps = (ROOT / build.MAPS_PROMPT).read_text(encoding='utf-8')
        self.assertIn('`{"id": ID, "reason": TEXT}`', maps)
        package = json.loads((ROOT / 'engineering-package.json').read_text(encoding='utf-8'))['files']
        for path in ('kb/error_document.py', build.RECOVERY_PROMPT):
            self.assertIn(path, package)


if __name__ == '__main__':
    unittest.main()

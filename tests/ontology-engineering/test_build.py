"""Tests of kb/build.py on a temporary folder with one HTML, one Markdown and one Turtle file, and with one PDF."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402

sys.path.insert(0, str(ROOT / 'tests'))
from test_extract import make_pdf  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures'
TURTLE = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
          '@prefix ex: <http://c.example/> .\n<http://c.example/onto> a owl:Ontology .\n'
          'ex:Pump a owl:Class ; rdfs:label "pump" ; rdfs:comment "A machine that moves a fluid." .\nex:Valve a owl:Class ; rdfs:subClassOf ex:Pump .\n')


def make_sources(base):
    src = Path(base) / 'src'
    src.mkdir()
    (src / 'a.html').write_bytes((FIXTURES / 'extract_fixture.html').read_bytes())
    (src / 'b.md').write_text('# Head\n\nBody text.\n\n## Part\n\nMore text.\n', encoding='utf-8')
    (src / 'c.ttl').write_text(TURTLE, encoding='utf-8')
    listing = Path(base) / 'sources.jsonl'
    acquire.write_source_list(listing, [dict(id='a', path='src/a.html'), dict(id='b', path='src/b.md'),
                                        dict(id='c', path='src/c.ttl')])
    return listing


class BuildTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.listing = make_sources(self.tmp)
        self.db = self.tmp / 'kb.sqlite3'
        (self.tmp / 'kb.json').write_text((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
        self.out = self.tmp / 'out'

    def build(self):
        return build.build(self.db, self.listing, self.out, 3)

    def test_stops_at_the_first_agent_step(self):
        state = self.build()
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery',
                                             'pdf-assemble', 'spans', 'load', 'rdfimport'])
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['next']['inputs']['max_ocr_agents'], 3)
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['next']['step'], 'terms')
        self.assertEqual(state['records']['plan'], {'sequences': {}})
        self.assertEqual(state['short_pdf_pages'], 4)
        self.assertEqual(state['records']['rdfimport'], {'files': ['c']})
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertGreater(db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0], 0)
            self.assertGreater(db.execute('SELECT count(*) FROM kb_fact').fetchone()[0], 0)

    def test_second_run_repeats_no_finished_step(self):
        self.build()
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        (self.out / 'agent-done').mkdir()
        (self.out / 'agent-done' / 'terms.json').write_text('{}')
        with mock.patch.object(build, 'run_step', side_effect=AssertionError('a finished step ran')):
            state = self.build()
        self.assertEqual(state['next']['step'], 'meanings')
        self.assertEqual(state['finished'][-1], 'terms')
        for step in ('meanings', 'facts', 'checks'):
            (self.out / 'agent-done' / f'{step}.json').write_text('{}')
        state = self.build()
        self.assertEqual(state['status'], 'complete')
        self.assertNotIn('next', state)

    def test_each_agent_stop_holds_the_prompt_file_of_its_step(self):
        self.build()
        (self.out / 'agent-done').mkdir()
        for step in ('terms', 'meanings', 'facts', 'checks'):
            state = self.build()
            self.assertEqual(state['next']['step'], step)
            self.assertEqual(state['next']['inputs']['prompt'], f'skills/knowledge-curation/agents/{step}.md')
            (self.out / 'agent-done' / f'{step}.json').write_text('{}')
        self.assertEqual(self.build()['status'], 'complete')

    def pdf_sources(self):
        """A source list with one PDF of two pages."""
        make_pdf(self.tmp / 'src' / 'p.pdf', [(612, 792, 'Page one'), (612, 792, 'Page two')])
        listing = self.tmp / 'pdf-sources.jsonl'
        acquire.write_source_list(listing, [dict(id='p', path='src/p.pdf')])
        return listing

    def test_build_stops_at_pdf_with_the_windows_and_continues_after_valid_outputs(self):
        listing = self.pdf_sources()
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['finished'], ['init', 'extract', 'plan', 'seed'])
        self.assertEqual(state['next']['step'], 'pdf')
        inputs = state['next']['inputs']
        self.assertEqual((inputs['max_ocr_agents'], inputs['prompt']), (3, 'skills/knowledge-curation/agents/pdf.md'))
        [window] = inputs['windows']
        self.assertEqual((window['source_id'], window['start_page'], window['end_page'], window['start']),
                         ('p', 1, 2, None))
        self.assertNotIn('pdf', window)
        self.assertEqual(Path(window['window_file']).name, '000001-000002_p.pdf')
        self.assertTrue(Path(window['window_file']).is_file())
        state = build.build(self.db, listing, self.out, 3)
        self.assertEqual(state['next']['inputs']['windows'], [window])
        texts = [{'label': 'section_header', 'text': 'Scope', 'orig': 'Scope', 'level': 1, 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 5]}]},
                 {'label': 'text', 'text': 'Page one.', 'orig': 'Page one.', 'prov': [
                     {'page_no': 1, 'bbox': {'l': 72, 't': 100, 'r': 300, 'b': 112, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]},
                 {'label': 'text', 'text': 'Page two.', 'orig': 'Page two.', 'prov': [
                     {'page_no': 2, 'bbox': {'l': 72, 't': 72, 'r': 300, 'b': 84, 'coord_origin': 'TOPLEFT'},
                      'charspan': [0, 9]}]}]
        Path(window['output']).write_text(json.dumps({
            'producer': 'model-x', 'source_id': 'p', 'sequence': 1, 'start_page': 1, 'end_page': 2, 'start': None,
            'end': {'page': 2, 'text': 'Page two.'}, 'sequence_end': True, 'texts': texts, 'tables': [], 'pictures': [],
            'empty_pages': [], 'not_found': []}))
        state = build.build(self.db, listing, self.out, 3)
        self.assertFalse(Path(window['window_file']).exists())
        self.assertEqual(state['next']['step'], 'terms')
        self.assertTrue({'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans', 'load'} <= set(state['finished']))
        self.assertEqual(state['records']['pdf-assemble'],
                         {'p': {'failed_pages': [], 'not_found': [], 'unresolved_overlaps': []}})
        manifest = json.loads((self.out / 'manifest.json').read_text())
        entry = next(e for e in manifest['files'] if e['id'] == 'p')
        self.assertEqual(entry['docling_sha256'], acquire.sha256_file(self.out / 'docling' / 'p.json'))
        spans = json.loads((self.out / 'spans' / 'p.json.spans.json').read_text())
        self.assertTrue(any(s['locator'].endswith('p.1') for s in spans['spans']))

    def test_second_run_with_another_db_stops(self):
        self.build()
        with self.assertRaisesRegex(ValueError, 'db'):
            build.build(self.tmp / 'other.sqlite3', self.listing, self.out, 3)
        with self.assertRaisesRegex(ValueError, 'max_ocr_agents'):
            build.build(self.db, self.listing, self.out, 2)
        with self.assertRaisesRegex(ValueError, 'short_pdf_pages'):
            build.build(self.db, self.listing, self.out, 3, short_pdf_pages=2)
        self.assertFalse((self.tmp / 'other.sqlite3').exists())

    def test_domain_option_reaches_seed_and_rdfimport(self):
        build.build(self.db, self.listing, self.out, 3, 'process-engineering', 'Process engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('process-engineering', 'Process engineering')])
            self.assertEqual({d for d, in db.execute('SELECT DISTINCT domain_id FROM kb_meaning')},
                             {'process-engineering'})

    def test_domain_label_comes_from_kb_json_of_the_db_folder(self):
        state = self.build()
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology engineering'))
        stored = json.loads((self.out / 'build-state.json').read_text())
        self.assertEqual(stored['domain_label'], 'Ontology engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology engineering')])

    def test_explicit_domain_label_wins_over_kb_json(self):
        state = build.build(self.db, self.listing, self.out, 3, domain_label='Ontology work')
        self.assertEqual((state['domain'], state['domain_label']), ('ontology-engineering', 'Ontology work'))
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('ontology-engineering', 'Ontology work')])

    def test_command_without_db_fails(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--source-list',
                                 str(self.listing), '--out', str(self.out), '--max-ocr-agents', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--db', result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()

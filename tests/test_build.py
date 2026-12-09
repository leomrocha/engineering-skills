"""Tests of kb/build.py on a temporary folder with one HTML, one Markdown and one Turtle file."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402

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
        self.out = self.tmp / 'out'

    def build(self):
        return build.build(self.db, self.listing, self.out, 3)

    def test_stops_at_the_first_agent_step(self):
        state = self.build()
        self.assertEqual(state['finished'], ['init', 'extract', 'ocr-list', 'seed', 'merge', 'spans', 'load',
                                             'rdfimport'])
        self.assertEqual(state['status'], 'waiting')
        self.assertEqual(state['next']['step'], 'terms')
        self.assertEqual(state['next']['inputs']['max_ocr_agents'], 3)
        self.assertEqual(json.loads((self.out / 'build-state.json').read_text())['next']['step'], 'terms')
        self.assertEqual(state['records']['ocr-list'], {'images': 0})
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

    def test_images_without_result_stop_before_merge(self):
        self.build()
        state = json.loads((self.out / 'build-state.json').read_text())
        for step in ('merge', 'spans', 'load', 'rdfimport'):
            state['finished'].remove(step)
        (self.out / 'build-state.json').write_text(json.dumps(state))
        image = {'id': 'x-p0001', 'source_id': 'x', 'kind': 'page', 'page': 1, 'bbox': [0, 0, 1, 1],
                 'image': 'ocr/images/x/x-p0001.png', 'docling': 'docling/a.json', 'width_px': 1,
                 'height_px': 1, 'dpi': 1}
        (self.out / 'ocr' / 'images.json').write_text(json.dumps({'count': 1, 'images': [image]}))
        state = self.build()
        self.assertEqual(state['next']['step'], 'ocr')
        self.assertEqual(state['next']['inputs']['ocr_agents'], 1)
        self.assertEqual(state['next']['inputs']['image_count'], 1)
        self.assertNotIn('merge', state['finished'])

    def reopen_before_merge(self, images):
        """Mark merge and the later code steps unfinished and write an image list with the given images."""
        state = json.loads((self.out / 'build-state.json').read_text())
        for step in ('merge', 'spans', 'load', 'rdfimport'):
            state['finished'].remove(step)
        (self.out / 'build-state.json').write_text(json.dumps(state))
        (self.out / 'ocr' / 'images.json').write_text(json.dumps({'count': len(images), 'images': images}))

    def image(self, name):
        return {'id': name, 'source_id': 'a', 'kind': 'page', 'page': 1, 'bbox': [0, 0, 100, 100],
                'image': f'ocr/images/a/{name}.png', 'docling': 'docling/a.json', 'width_px': 200,
                'height_px': 200, 'dpi': 150}

    def write_result(self, name, data):
        path = self.out / 'ocr' / 'images' / 'a' / f'{name}.ocr.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def test_build_with_one_image_result_runs_merge_spans_and_load(self):
        self.build()
        self.reopen_before_merge([self.image('a-p0001')])
        self.write_result('a-p0001', {'producer': 'model-x', 'items': [
            {'text': 'Scanned heading', 'label': 'section_header', 'bbox': [0, 0, 100, 20]},
            {'text': 'Scanned body text of the page.', 'label': 'text', 'bbox': [0, 30, 200, 80]}]})
        state = self.build()
        self.assertEqual(state['next']['step'], 'terms')
        self.assertTrue({'merge', 'spans', 'load'} <= set(state['finished']))
        manifest = json.loads((self.out / 'manifest.json').read_text())
        entry = next(e for e in manifest['files'] if e['id'] == 'a')
        self.assertEqual(entry['docling_sha256'], acquire.sha256_file(self.out / 'docling' / 'a.json'))
        self.assertIn('ocr__image', (self.out / 'docling' / 'a.json').read_text())
        spans = json.loads((self.out / 'spans' / 'a.json.spans.json').read_text())
        self.assertTrue(any(s['locator'].endswith('p.1') for s in spans['spans']))

    def test_result_file_with_another_producer_key_stops_at_ocr(self):
        self.build()
        self.reopen_before_merge([self.image('a-p0001')])
        self.write_result('a-p0001', {'producer_model_id': 'model-x', 'items': [{'text': 'Text'}]})
        state = self.build()
        self.assertEqual(state['next']['step'], 'ocr')
        self.assertIn('producer', state['next']['inputs']['result_problems']['a-p0001'])
        self.assertNotIn('merge', state['finished'])

    def test_ocr_stop_keeps_the_groups_of_the_coordinator_and_splits_only_waiting_images(self):
        self.build()
        names = ['a-p0001', 'a-p0002', 'a-p0003', 'a-p0004']
        self.reopen_before_merge([self.image(n) for n in names])
        build.run_program('extract.py', 'split', '--out', self.out, '--ocr-agents', 2)
        state = self.build()
        self.assertEqual((state['next']['inputs']['ocr_agents'], state['next']['inputs']['groups']), (2, [2, 2]))
        self.write_result('a-p0001', {'producer': 'model-x', 'items': [{'text': 'Text'}]})
        state = self.build()
        self.assertEqual(state['next']['inputs']['groups'], [1, 1, 1])
        waiting = sorted(i['id'] for g in build.extract.read_groups(self.out) for i in g)
        self.assertEqual(waiting, names[1:])

    def test_second_run_with_another_db_stops(self):
        self.build()
        with self.assertRaisesRegex(ValueError, 'db'):
            build.build(self.tmp / 'other.sqlite3', self.listing, self.out, 3)
        with self.assertRaisesRegex(ValueError, 'max_ocr_agents'):
            build.build(self.db, self.listing, self.out, 2)
        self.assertFalse((self.tmp / 'other.sqlite3').exists())

    def test_domain_option_reaches_seed_and_rdfimport(self):
        build.build(self.db, self.listing, self.out, 3, 'process-engineering', 'Process engineering')
        import sqlite3
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT domain_id,label FROM kb_domain').fetchall(),
                             [('process-engineering', 'Process engineering')])
            self.assertEqual({d for d, in db.execute('SELECT DISTINCT domain_id FROM kb_meaning')},
                             {'process-engineering'})

    def test_command_without_db_fails(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--source-list',
                                 str(self.listing), '--out', str(self.out), '--max-ocr-agents', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--db', result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()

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
          'ex:Pump a owl:Class ; rdfs:label "pump" .\nex:Valve a owl:Class ; rdfs:subClassOf ex:Pump .\n')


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

    def test_command_without_db_fails(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'build.py'), '--source-list',
                                 str(self.listing), '--out', str(self.out), '--max-ocr-agents', '2'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--db', result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()

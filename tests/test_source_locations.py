"""Offline one-source batch tests for original locators and reviewed import."""
import contextlib
import io
import json
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import acquire
import build
import load_sources
import ontology


class MemoryConnection(ontology.OntologyConnection):
    def close(self):
        pass


class OriginalLocations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.batch = self.root / 'batch'
        offline = patch.object(socket.socket, 'connect', side_effect=AssertionError('unexpected network'))
        offline.start()
        self.addCleanup(offline.stop)

    def cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(build.main(list(map(str, args))), 0)
        return json.loads(buf.getvalue())

    def prepare(self, name, content):
        path = self.root / name
        path.write_text(content, encoding='utf-8')
        register = self.root / 'sources.jsonl'
        acquire.write_source_list(register, [dict(id='paper', path=name, title='Fixture', edition='one')])
        self.register = register
        reply = self.cli('prepare-batch', '--source-list', register, '--source-id', 'paper', '--out', self.batch,
                         '--kb-revision', 'fixture')
        self.assertEqual(reply['status'], 'prepared')
        self.assertGreater(reply['span_count'], 0)
        self.locations = self.batch / reply['source_locations']['path']
        data = json.loads(self.locations.read_text())
        self.source_hash = data['source_sha256']
        self.assertEqual(self.source_hash, acquire.sha256_file(path))
        self.assertEqual(reply['source_locations']['gaps'], len(data['gaps']))
        self.records = self.batch / 'records.json'
        self.spans = self.batch / 'out/spans/paper.json.spans.json'
        return data['items']

    def select(self, *items):
        self.records.write_text(json.dumps({'source_projection': dict(source_sha256=self.source_hash,
                                                                      location_keys=[i['key'] for i in items])}))

    def test_html_import_into_existing_edition(self):
        items = self.prepare('paper.html', '<html><body><nav><h1 id="nav">UI</h1></nav>'
                             '<section id="s"><h2>Scope</h2><p>Study.</p>'
                             '<math id="m" alttext="x+y"><mi>x</mi></math>'
                             '<figure id="f"><img id="p" src="fig.png"><figcaption>Plot</figcaption></figure>'
                             '</section></body></html>')
        section = next(i for i in items if i.get('anchor') == 's')
        formula = next(i for i in items if i['kind'] == 'equation')
        figure = next(i for i in items if i['kind'] == 'figure')
        self.assertEqual((formula['locator'], formula['text']), ('#m', 'x+y'))
        self.assertEqual((figure['asset'], figure['asset_id']), ('fig.png', 'p'))
        self.assertEqual(figure['asset_status'], 'asset unavailable')
        self.assertEqual(section['locator'], '#s')
        self.assertIn('docling_passage_id', section)
        self.select(next(i for i in items if i.get('anchor') == 'nav'))
        with self.assertRaisesRegex(ValueError, 'unresolved'):
            load_sources.inspect_batch(self.batch)
        self.select(section, section)
        with self.assertRaisesRegex(ValueError, 'distinct'):
            load_sources.inspect_batch(self.batch)
        self.select(section, formula, figure)
        media = dict(provider='other', record_id='p', revision='one', canonical_uri='https://example.org/paper#f',
                     media_type='image', mime_type='image/png', title='Plot', observed_at='2026-01-01T00:00:00Z',
                     passage_id=figure['passage_id'], locator={'asset': figure['asset']})
        (self.batch / 'media.jsonl').write_text(json.dumps(media) + '\n')
        self.assertEqual(self.cli('mark-batch-ready', '--batch', self.batch)['status'], 'ready')
        db = sqlite3.connect(':memory:', factory=MemoryConnection)
        self.addCleanup(sqlite3.Connection.close, db)
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript((ROOT / 'kb/schema.sql').read_text())
        ontology.create(db, sources={})
        db.write_mode = 'load'
        ontology.use_as_of(db, '2026-01-01')
        with db:
            load_sources.load(db, self.batch / 'out', acquire.read_source_list(self.register))
        def snapshot():
            return dict(db.execute('SELECT passage_id,locator FROM src_source_passage'))
        earlier = snapshot()
        self.assertIn(section['docling_passage_id'], earlier)
        with patch.object(ontology, 'open_db', return_value=db):
            for _ in range(2):
                db.write_mode = 'load'
                state = self.cli('import-batch', '--batch', self.batch, '--kb-revision', 'fixture',
                                 '--db', self.root / 'memory.sqlite3')
                self.assertEqual(state['status'], 'complete')
                self.assertEqual(snapshot(), earlier | {i['passage_id']: 'html ' + i['locator']
                                                        for i in (section, formula, figure)})
                self.assertEqual(db.execute('SELECT passage_id FROM media_reference').fetchone()[0],
                                 figure['passage_id'])
                self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())

    def test_markdown_table_cells_figures_and_review_integrity(self):
        (self.root / 'a.svg').write_text('<svg/>')
        items = self.prepare('paper.md', '# Test\n\n![One](a.svg)\n\n|A|B|\n|---|---|\n|C|D|\n\n'
                             '![Two](missing.png)\n\n~~~\n![Skip](fake.png)\n~~~\n')
        figures = [i for i in items if i['kind'] == 'figure']
        self.assertEqual([i['asset_status'] for i in figures], ['available', 'asset unavailable'])
        cells = [i for i in items if i['kind'] == 'cell']
        self.assertEqual(len(cells), 4)
        self.assertEqual((cells[-1]['node'], cells[-1]['locator']), ('#/tables/0', 'line 7, column 2'))
        self.assertEqual(json.loads(self.spans.read_text())['spans'][0]['original_locator'], 'lines 1-13')
        self.select(cells[0], cells[-1])
        before = self.records.read_bytes()
        media = self.batch / 'media.jsonl'
        media.write_text('{}\n')
        with self.assertRaisesRegex(ValueError, 'media reference'):
            load_sources.mark_batch_ready(self.batch)
        self.assertEqual(self.records.read_bytes(), before)
        media.write_text('')
        self.select(cells[-1])
        records = json.loads(self.records.read_text())
        records['passages'] = [{'passage_id': cells[0]['passage_id']}]
        self.records.write_text(json.dumps(records))
        with self.assertRaisesRegex(ValueError, 'current reviewed selection'):
            load_sources.inspect_batch(self.batch)
        self.select(cells[-1])
        self.assertEqual(self.cli('mark-batch-ready', '--batch', self.batch)['status'], 'ready')
        self.assertEqual([p['passage_id'] for p in json.loads(self.records.read_text())['passages']],
                         [cells[-1]['passage_id']])
        self.locations.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'changed'):
            load_sources.inspect_batch(self.batch)

    def test_interface_content_and_inline_bytes_need_review(self):
        import source_locations
        path = self.root / 'article.html'
        path.write_text('<section id="topic"><h2>Topic</h2><p>Text.</p><nav>Next<math>x</math></nav></section>'
                        '<h2 id="clean">Body</h2><p>Independent.</p>')
        data = source_locations.inventory(path, 'paper', acquire.sha256_file(path), {})
        self.assertEqual(data['items'][0]['unresolved'], 'site interface')
        self.assertNotIn('unresolved', data['items'][1])
        self.assertEqual(data['items'][2]['unresolved'], 'site interface')
        path = self.root / 'paper.md'
        path.write_text('# Plot\n\n![Plot](data:image/png;base64,QUJDRA==)\n')
        data = source_locations.inventory(path, 'paper', acquire.sha256_file(path), {})
        self.assertNotIn('QUJDRA==', json.dumps(data))
        self.assertTrue(data['gaps'])

    def test_tex_source(self):
        items = self.prepare('paper.tex', '\\section{Scope}\nTheory \\cite{author}.\n\\[a+b=c\\]\n'
                             '\\includegraphics{figure.png}\n')
        self.assertTrue({'equation', 'citation', 'figure'} <= {item['kind'] for item in items})
        self.select(next(i for i in items if i['kind'] == 'equation'))
        self.assertEqual(self.cli('mark-batch-ready', '--batch', self.batch)['status'], 'ready')

    def test_bibliography(self):
        items = self.prepare('refs.bbl', '\\begin{thebibliography}{1}\n\\bibitem{author} Author. Title.\n'
                             '\\end{thebibliography}\n')
        ref = next(i for i in items if i['kind'] == 'bibliography')
        self.select(ref)
        self.assertEqual(self.cli('mark-batch-ready', '--batch', self.batch)['status'], 'ready')

    def test_unreadable_tex_reports_gap_without_empty_passage(self):
        source = self.root / 'unknown.tex'
        source.write_bytes(b'\\section{\xff}')
        listing = self.root / 'sources.jsonl'
        acquire.write_source_list(listing, [dict(id='paper', path=source.name)])
        state = self.cli('prepare-batch', '--source-list', listing, '--source-id', 'paper', '--out', self.batch,
                         '--kb-revision', 'fixture')
        self.assertEqual(state['extraction_status'], 'unavailable')
        self.assertEqual(state['span_count'], 0)
        self.assertIn('encoding', state['extraction_errors'][0]['reason'])
        self.assertTrue(json.loads((self.batch / 'review.json').read_text())['evidence_gaps'])

"""Tests of kb/load_sources.py on a source folder in a temporary folder."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import extract  # noqa: E402
import load_sources  # noqa: E402
import passages  # noqa: E402

HTML = ('<html><head><title>First</title><meta name="publisher" content="Org A">'
        '<meta name="version" content="v1"><link rel="canonical" href="https://a.example/"></head><body>'
        'front line<h1 id="title">Title</h1><p>body one</p><h2>Part</h2><p>body two</p>'
        '<h2>Part</h2><p>body three</p></body></html>')
MARKDOWN = '---\ntitle: Second\npublisher: Org B\nedition: 2\nurl: https://b.example/\n---\n# Head\ntext\n'
TURTLE = ('@prefix ex: <http://ex.example/> .\nPREFIX dup: <http://dup.example/>\n'
          '@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix dcterms: <http://purl.org/dc/terms/> .\n'
          '@prefix : <http://empty.example/> .\n'
          '<http://c.example/onto> a owl:Ontology ; dcterms:title "Onto C" ; dcterms:publisher "Org C" .\n')


class LoadSources(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        base = Path(self.dir.name)
        self.sources, self.out, self.db = base / 'sources', base / 'out', base / 'kb.sqlite3'
        self.list = base / 'sources.jsonl'
        (base / 'kb.json').write_text((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
        self.sources.mkdir()
        (self.sources / 'a.html').write_text(HTML)
        (self.sources / 'b.md').write_text(MARKDOWN)
        (self.sources / 'c.ttl').write_text(TURTLE)
        self.write_list(['a', 'b', 'c'])

    def write_list(self, ids):
        files = dict(a='a.html', b='b.md', c='c.ttl', h='h.htm', R='REGISTER.md')
        acquire.write_source_list(self.list, [dict(id=i, path=f'sources/{files[i]}') for i in ids])
        extract.main(self.list, self.out)

    def tearDown(self):
        self.dir.cleanup()

    def run_all(self, steps=('spans', 'seed', 'load'), mode='init', **kw):
        return load_sources.run(self.out, self.list, self.db, list(steps), mode, **kw)

    def test_spans_read_the_manifest_one_time(self):
        for ids in (['a'], ['a', 'b'], ['a', 'b', 'c']):
            self.write_list(ids)
            with mock.patch.object(load_sources, 'read_manifest', wraps=load_sources.read_manifest) as read:
                index = load_sources.write_spans(self.out)
            self.assertEqual(read.call_count, 1)
            self.assertEqual(set(index), set(ids) & {'a', 'b'})

    def test_spans_html(self):
        load_sources.write_spans(self.out)
        record = json.loads((self.out / 'spans' / 'a.json.spans.json').read_text())
        spans = record['spans']
        self.assertEqual(len(spans), 3)
        for span in spans:
            self.assertRegex(span['locator'], r'^#/texts/\d+$')
            self.assertEqual(span['key'], span['anchor'])
        self.assertEqual([s['level'] for s in spans], [1, 2, 2])
        self.assertNotIn('body one', json.dumps(record))
        mapping = json.loads((self.out / 'spans' / 'maps' / 'a.json').read_text())
        self.assertEqual(mapping[spans[2]['key']], 'psg:a:0003')
        self.assertEqual(sorted(p.name for p in (self.out / 'spans').glob('*.spans.json')),
                         ['a.json.spans.json', 'b.json.spans.json'])
        index = json.loads((self.out / 'spans' / 'maps' / '_index.json').read_text())
        self.assertEqual(index['a'], dict(root='out', file='docling/a.json', format='docling', heading=None,
                                          text='a.json', text_sha256=record['text_sha256'], span_count=3))
        self.assertFalse((self.out / 'spans' / '_index.json').exists())

    def test_locator_holds_item_reference_and_page(self):
        text, spans = passages.spans(self.out / 'docling' / 'a.json', 'docling')
        self.assertEqual(spans[0]['locator'], spans[0]['anchor'])
        data = json.loads((self.out / 'docling' / 'a.json').read_text())
        for item in data['texts']:
            item['prov'] = [dict(page_no=4, bbox=dict(l=0, t=0, r=1, b=1, coord_origin='TOPLEFT'), charspan=[0, 1])]
        paged = self.out / 'paged.json'
        paged.write_text(json.dumps(data))
        _, spans = passages.spans(paged, 'docling')
        self.assertTrue(all(s['locator'].endswith(' p.4') for s in spans))
        self.assertEqual(spans[0]['page'], 4)
        self.assertEqual(spans[0]['key'], spans[0]['anchor'])

    def test_stale_docling_file_stops(self):
        path = self.out / 'docling' / 'a.json'
        data = json.loads(path.read_text())
        data['name'] = 'changed'
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            load_sources.write_spans(self.out)

    def test_full_run_metadata_domain_namespaces(self):
        result = self.run_all()
        rows = result['rows']
        self.assertEqual(rows['source_document'], 3)
        self.assertEqual(rows['document_edition'], 3)
        self.assertEqual(rows['document_section'], 2)
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute('SELECT domain_id,label,parent_domain_id,subject_id FROM kb_domain').fetchall(),
                         [('ontology-engineering', 'Ontology engineering', None, None)])
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:a'").fetchone(),
                         ('Org A', 'First'))
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:b'").fetchone(),
                         ('Org B', 'Second'))
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:c'").fetchone(),
                         ('Org C', 'Onto C'))
        self.assertEqual(db.execute("SELECT revision,url FROM document_edition WHERE edition_id='ed:a'").fetchone(),
                         ('v1', 'https://a.example/'))
        namespaces = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
        self.assertEqual(namespaces['ex'], 'http://ex.example/')
        self.assertEqual(namespaces['dup'], 'http://dup.example/')
        self.assertNotIn('', namespaces)
        self.assertEqual(db.execute('SELECT count(*) FROM src_source_passage WHERE span_sha256 IS NULL').fetchone()[0], 0)

    def test_other_domain(self):
        self.run_all(domain='building-physics', domain_label='Building physics')
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute('SELECT domain_id,label,parent_domain_id,subject_id FROM kb_domain').fetchall(),
                         [('building-physics', 'Building physics', None, None)])

    def test_rerun_adds_nothing(self):
        first = self.run_all()['rows']
        self.assertEqual(self.run_all(('seed', 'load'), mode='load')['rows'], first)

    def test_reads_no_file_outside_sources_and_out(self):
        for name in ('load_sources.py', 'extract.py', 'acquire.py'):
            source = (ROOT / 'kb' / name).read_text()
            if name == 'extract.py':
                # The folder _local of kb/extract.py is only the default folder $PWD/_local/sources/NAME of the
                # Docling extractions (DEFAULT_EXTRACTIONS, kb_extractions): the code writes there and reads no file.
                self.assertEqual(source.count('"_local"'), 1)
                self.assertIn('DEFAULT_EXTRACTIONS = ("_local", "sources")', source)
            for text in ('_local' if name != 'extract.py' else None, 'tmp/', 'REGISTER', 'DEFAULT_ONCE',
                         'DEFAULT_SOURCES', 'DEFAULT_DB', 'DEFAULT_ARCHIVE', 'sources.json'):
                if text is not None:
                    self.assertNotIn(text, source, f'{name} holds {text}')

    def documents(self):
        with sqlite3.connect(self.db) as db:
            return [r[0] for r in db.execute('SELECT document_id FROM source_document ORDER BY 1')]

    def test_each_entry_of_the_list_gives_a_source_document(self):
        (self.sources / 'REGISTER.md').write_text('# Register\n| S001 | x |\n')
        self.write_list(['a', 'b', 'c', 'R'])
        self.assertEqual(self.run_all()['rows']['source_document'], 4)
        self.assertEqual(self.documents(), ['doc:R', 'doc:a', 'doc:b', 'doc:c'])

    def test_an_entry_out_of_the_list_gives_no_source_document(self):
        self.write_list(['a', 'b'])
        self.assertEqual(self.run_all()['rows']['source_document'], 2)
        self.assertEqual(self.documents(), ['doc:a', 'doc:b'])

    def test_entry_values_win_over_the_file_values(self):
        acquire.write_source_list(self.list, [dict(id='a', path='sources/a.html', title='Listed title')])
        extract.main(self.list, self.out)
        self.run_all()
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:a'").fetchone(),
                             ('Org A', 'Listed title'))

    def test_htm_source_keeps_its_heading_spans(self):
        (self.sources / 'h.htm').write_text(HTML)
        self.write_list(['a', 'b', 'c', 'h'])
        load_sources.write_spans(self.out)
        spans = json.loads((self.out / 'spans' / 'h.json.spans.json').read_text())['spans']
        self.assertEqual([s['level'] for s in spans], [1, 2, 2])

    def change_title(self):
        (self.sources / 'a.html').write_text(HTML.replace('<title>First</title>', '<title>Changed</title>'))
        acquire.write_source_list(self.list, [dict(id='a', path='sources/a.html', title='Changed'),
                                              dict(id='b', path='sources/b.md'), dict(id='c', path='sources/c.ttl')])
        extract.main(self.list, self.out)

    def title(self):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT title FROM source_document WHERE document_id='doc:a'").fetchone()[0]

    def test_mode_load_keeps_a_changed_row_and_reports_it(self):
        first = self.run_all()
        self.assertEqual(first['skipped'], {})
        self.change_title()
        result = self.run_all(mode='load')
        self.assertEqual(result['rows'], first['rows'])
        self.assertEqual(result['skipped']['source_document'], 3)
        self.assertEqual(result['skipped']['src_source_passage'], first['rows']['src_source_passage'])
        self.assertEqual(self.title(), 'First')

    def test_mode_update_changes_the_row(self):
        first = self.run_all()
        self.change_title()
        result = self.run_all(mode='update')
        self.assertEqual(result['rows'], first['rows'])
        self.assertEqual(self.title(), 'Changed')

    def domains(self):
        with sqlite3.connect(self.db) as db:
            return [r[0] for r in db.execute('SELECT domain_id FROM kb_domain ORDER BY 1')]

    def test_a_second_domain_needs_add_domain(self):
        self.run_all()
        with self.assertRaisesRegex(ValueError, 'add-domain'):
            self.run_all(('seed', 'load'), mode='load', domain='other')
        self.assertEqual(self.domains(), ['ontology-engineering'])
        self.run_all(('seed', 'load'), mode='load', domain='other', add_domain=True)
        self.assertEqual(self.domains(), ['ontology-engineering', 'other'])

    def test_an_error_in_load_leaves_no_row_of_seed(self):
        load_sources.write_spans(self.out)
        (self.out / 'spans' / 'a.json.spans.json').write_text(json.dumps(dict(text_sha256='stale', spans=[])))
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.run_all(('seed', 'load'))
        self.assertEqual(self.domains(), [])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_namespace WHERE prefix=?', ('ex',)).fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_init_and_seed_write_one_domain_row(self):
        self.run_all(('seed',))
        self.assertEqual(self.domains(), ['ontology-engineering'])

    def test_a_passage_id_with_another_span_stops_the_load(self):
        self.run_all()
        record_path = self.out / 'spans' / 'a.json.spans.json'
        record = json.loads(record_path.read_text())
        record['spans'][1]['span_sha256'] = '0' * 64
        record_path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, 'another text'):
            self.run_all(('load',), mode='load')
        with self.assertRaisesRegex(ValueError, 'another text'):
            self.run_all(('load',), mode='update')

    def test_fails_without_db(self):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'load_sources.py'),
                               '--source-list', str(self.list), '--out', str(self.out)],
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('--db', done.stderr)


if __name__ == '__main__':
    unittest.main()

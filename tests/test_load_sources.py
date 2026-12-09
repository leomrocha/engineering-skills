"""Tests of kb/load_sources.py on a source folder in a temporary folder."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import extract  # noqa: E402
import load_sources  # noqa: E402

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
        self.sources.mkdir()
        (self.sources / 'a.html').write_text(HTML)
        (self.sources / 'b.md').write_text(MARKDOWN)
        (self.sources / 'c.ttl').write_text(TURTLE)
        extract.main(self.sources, self.out)

    def tearDown(self):
        self.dir.cleanup()

    def run_all(self, steps=('spans', 'seed', 'load'), mode='init', **kw):
        return load_sources.run(self.out, self.sources, self.db, list(steps), mode, **kw)

    def test_spans_html(self):
        load_sources.write_spans(self.out)
        record = json.loads((self.out / 'spans' / 'a.html.txt.spans.json').read_text())
        spans = record['spans']
        self.assertEqual([s['locator'] for s in spans], ['(front matter)', 'Title', 'Part', 'Part'])
        self.assertEqual([s['key'] for s in spans], ['(front matter)', 'title', 'Part', 'Part #2'])
        self.assertEqual([s['level'] for s in spans], [0, 1, 2, 2])
        self.assertNotIn('body one', json.dumps(record))
        mapping = json.loads((self.out / 'spans' / 'maps' / 'a.html.txt.map.json').read_text())
        self.assertEqual(mapping['Part #2'], 'psg:a.html:0004')
        self.assertEqual(sorted(p.name for p in (self.out / 'spans').glob('*.spans.json')),
                         ['a.html.txt.spans.json', 'b.md.txt.spans.json'])

    def test_stale_text_stops(self):
        path = self.out / 'txt' / 'a.html.txt'
        path.write_text(path.read_text() + 'more\n')
        with self.assertRaises(ValueError):
            load_sources.write_spans(self.out)

    def test_full_run_metadata_domain_namespaces(self):
        result = self.run_all()
        rows = result['rows']
        self.assertEqual(rows['source_document'], 3)
        self.assertEqual(rows['document_edition'], 3)
        self.assertEqual(rows['document_section'], 2)
        self.assertEqual(rows['kb_domain'], 2)
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("SELECT * FROM kb_domain WHERE domain_id<>'general'").fetchall(),
                         [('ontology-engineering', 'Ontology engineering', None, None)])
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:a.html'").fetchone(),
                         ('Org A', 'First'))
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:b.md'").fetchone(),
                         ('Org B', 'Second'))
        self.assertEqual(db.execute("SELECT issuer,title FROM source_document WHERE document_id='doc:c.ttl'").fetchone(),
                         ('Org C', 'Onto C'))
        self.assertEqual(db.execute("SELECT revision,url FROM document_edition WHERE edition_id='ed:a.html'").fetchone(),
                         ('v1', 'https://a.example/'))
        namespaces = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
        self.assertEqual(namespaces['ex'], 'http://ex.example/')
        self.assertEqual(namespaces['dup'], 'http://dup.example/')
        self.assertNotIn('', namespaces)
        self.assertEqual(db.execute('SELECT count(*) FROM src_source_passage WHERE span_sha256 IS NULL').fetchone()[0], 0)

    def test_other_domain(self):
        self.run_all(domain='building-physics', domain_label='Building physics')
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("SELECT * FROM kb_domain WHERE domain_id<>'general'").fetchall(),
                         [('building-physics', 'Building physics', None, None)])

    def test_rerun_adds_nothing(self):
        first = self.run_all()['rows']
        self.assertEqual(self.run_all(('seed', 'load'), mode='load')['rows'], first)

    def test_reads_no_file_outside_sources_and_out(self):
        for name in ('load_sources.py', 'extract.py'):
            source = (ROOT / 'kb' / name).read_text()
            for text in ('_local', 'tmp/', 'REGISTER', 'DEFAULT_ONCE', 'DEFAULT_SOURCES', 'DEFAULT_DB',
                         'DEFAULT_ARCHIVE', 'sources.json'):
                self.assertNotIn(text, source, f'{name} holds {text}')

    def documents(self):
        with sqlite3.connect(self.db) as db:
            return [r[0] for r in db.execute('SELECT document_id FROM source_document ORDER BY 1')]

    def test_an_excluded_file_gives_no_source_document(self):
        (self.sources / 'REGISTER.md').write_text('# Register\n| S001 | x |\n')
        extract.main(self.sources, self.out, exclude=['REGISTER.md'])
        self.assertEqual(self.run_all()['rows']['source_document'], 3)
        self.assertEqual(self.documents(), ['doc:a.html', 'doc:b.md', 'doc:c.ttl'])

    def test_each_file_of_the_manifest_gives_a_source_document(self):
        (self.sources / 'REGISTER.md').write_text('# Register\n| S001 | x |\n')
        extract.main(self.sources, self.out)
        self.run_all()
        self.assertEqual(self.documents(), ['doc:REGISTER.md', 'doc:a.html', 'doc:b.md', 'doc:c.ttl'])

    def test_htm_source_keeps_its_heading_spans(self):
        (self.sources / 'h.htm').write_text(HTML)
        extract.main(self.sources, self.out)
        load_sources.write_spans(self.out)
        spans = json.loads((self.out / 'spans' / 'h.htm.txt.spans.json').read_text())['spans']
        self.assertEqual([s['locator'] for s in spans], ['(front matter)', 'Title', 'Part', 'Part'])
        self.assertEqual([s['level'] for s in spans], [0, 1, 2, 2])

    def change_title(self):
        (self.sources / 'a.html').write_text(HTML.replace('<title>First</title>', '<title>Changed</title>'))
        extract.main(self.sources, self.out)

    def title(self):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT title FROM source_document WHERE document_id='doc:a.html'").fetchone()[0]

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
        self.assertEqual(self.domains(), ['general', 'ontology-engineering'])
        self.run_all(('seed', 'load'), mode='load', domain='other', add_domain=True)
        self.assertEqual(self.domains(), ['general', 'ontology-engineering', 'other'])

    def test_an_error_in_load_leaves_no_row_of_seed(self):
        load_sources.write_spans(self.out)
        (self.out / 'spans' / 'a.html.txt.spans.json').write_text(json.dumps(dict(text_sha256='stale', spans=[])))
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.run_all(('seed', 'load'))
        self.assertEqual(self.domains(), ['general'])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_namespace WHERE prefix=?', ('ex',)).fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_fails_without_db(self):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'load_sources.py'),
                               '--sources', str(self.sources), '--out', str(self.out)],
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('--db', done.stderr)


if __name__ == '__main__':
    unittest.main()

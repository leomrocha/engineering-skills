"""Tests of kb/load_sources.py on a small source tree in a temporary folder."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import load_sources  # noqa: E402

HTML_TEXT = ('Front line\n#[h1 id=title] Title\nbody one\n#[h2] Part\nbody two\n\n#[h2] Part\nbody three\n')
PDF_TEXT = ('=== page 1 (text) ===\nCover\n1   Intro text\nline a\n=== page 2 (text) ===\n2   Next part\nline b\n')
REGISTER = '''# Register

| ID | File | Title | Publisher | Edition or version | URL | Licence | Format | SHA-256 |
|---|---|---|---|---|---|---|---|---|
| S001 | `OC-S001.html` | First | Org A | v1 | https://a.example/ | open | HTML | `aa` |
| S002 | `OC-S002.pdf` | Second | Org B | v2 | https://b.example/ | open | PDF | `bb` |
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class LoadSources(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        base = Path(self.dir.name)
        self.once, self.sources, self.archive = base / 'once', base / 'sources', base / 'archive'
        (self.once / 'txt').mkdir(parents=True)
        self.sources.mkdir()
        (self.once / 'txt' / 'OC-S001.html.txt').write_text(HTML_TEXT)
        (self.once / 'txt' / 'OC-S002.pdf.txt').write_text(PDF_TEXT)
        (self.once / 'txt' / 'OC-S002-extra.md.txt').write_text('# Head\ntext\n')
        files = {'S001': [dict(file='OC-S001.html', role='original', text_output='tmp/once/txt/OC-S001.html.txt')],
                 'S002': [dict(file='OC-S002.pdf', role='original', text_output='tmp/once/txt/OC-S002.pdf.txt'),
                          dict(file='OC-S002-extra.md', role='publisher file', text_output='tmp/once/txt/OC-S002-extra.md.txt'),
                          dict(file='OC-S002-data.ttl', role='publisher file', text_output=None)]}
        sources = []
        for sid, title, publisher in (('S001', 'First', 'Org A'), ('S002', 'Second', 'Org B')):
            entries = files[sid]
            for e in entries:
                out = e['text_output']
                e['text_sha256'] = digest(self.once.parent / out.replace('tmp/once/', 'once/')) if out else None
            sources.append(dict(id=sid, title=title, publisher=publisher, edition='v', url='https://x.example/' + sid,
                                files=entries))
        (self.once / 'sources.json').write_text(json.dumps(dict(sources=sources)))
        (self.once / 'INDEX.md').write_text('# Index\n\n- `tmp/once/txt/` | texts | x\n- `tmp/once/img/` | images | y\n\n## Other\n\n- `tmp/once/z` | z\n')
        (self.sources / 'REGISTER.md').write_text(REGISTER)
        (self.sources / 'OC-S001-a.ttl').write_text('@prefix ex: <http://ex.example/> .\nPREFIX dup: <http://dup.example/>\n'
                                                     '@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n@prefix : <http://empty.example/> .\n')
        (self.sources / 'OC-S002-b.owl').write_text('<rdf:RDF xmlns:ex2="http://ex2.example/" xmlns:other="http://dup.example/" '
                                                     'xmlns:ex="http://clash.example/" xmlns="http://d.example/"></rdf:RDF>')
        (self.sources / 'OC-S002-d.owl').write_text('<!DOCTYPE rdf:RDF [<!ENTITY base "http://ent.example/">]>\n'
                                                     '<rdf:RDF xmlns:ent="&base;ns#" xmlns:bad="&missing;#"></rdf:RDF>')
        (self.sources / 'OC-S002-c.jsp').write_text('@prefix no: <http://no.example/> .')
        self.db = Path(self.dir.name) / 'kb' / 'engineering.sqlite3'
        self.db.parent.mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def run_all(self, steps=('spans', 'database', 'seed', 'load')):
        return load_sources.run(self.once, self.sources, self.db, self.archive, list(steps))

    def test_spans_html(self):
        load_sources.write_spans(self.once)
        record = json.loads((self.once / 'spans' / 'OC-S001.html.txt.spans.json').read_text())
        spans = record['spans']
        self.assertEqual([s['locator'] for s in spans], ['(front matter)', 'Title', 'Part', 'Part'])
        self.assertEqual([s['key'] for s in spans], ['(front matter)', 'title', 'Part', 'Part #2'])
        self.assertEqual([s['level'] for s in spans], [0, 1, 2, 2])
        self.assertEqual(spans[3]['file_first_line'], 7)
        self.assertEqual(record['line_raw'], [1, 2, 3, 4, 5, 7, 8])
        self.assertEqual(record['line_span'], [0, 1, 1, 2, 2, 3, 3])
        self.assertEqual(spans[1]['span_sha256'], hashlib.sha256('#[h1 id=title] Title\nbody one\n'.encode()).hexdigest())
        self.assertNotIn('body one', json.dumps(record))
        mapping = json.loads((self.once / 'spans' / 'maps' / 'OC-S001.html.txt.map.json').read_text())
        self.assertEqual(mapping['Part #2'], 'psg:S001:0004')

    def test_spans_pdf_and_index(self):
        index = load_sources.write_spans(self.once)
        self.assertEqual(index['OC-S002.pdf.txt']['span_count'], 3)
        record = json.loads((self.once / 'spans' / 'OC-S002.pdf.txt.spans.json').read_text())
        self.assertEqual([s['page'] for s in record['spans']], [1, 1, 2])
        self.assertEqual(record['spans'][2]['locator'], '2 Next part')
        mapping = json.loads((self.once / 'spans' / 'maps' / 'OC-S002-extra.md.txt.map.json').read_text())
        self.assertEqual(list(mapping.values()), ['psg:S002:extra.md:0001'])
        text = (self.once / 'INDEX.md').read_text()
        lines = text.split('\n')
        self.assertEqual(lines[lines.index(load_sources.INDEX_LINE) - 1], '- `tmp/once/img/` | images | y')
        load_sources.write_spans(self.once)
        self.assertEqual((self.once / 'INDEX.md').read_text().count(load_sources.INDEX_LINE), 1)

    def test_stale_text_stops(self):
        (self.once / 'txt' / 'OC-S001.html.txt').write_text(HTML_TEXT + 'more\n')
        with self.assertRaises(ValueError):
            load_sources.write_spans(self.once)

    def test_full_run(self):
        self.db.write_text('old')
        result = self.run_all()
        self.assertEqual((self.archive / 'engineering.sqlite3').read_text(), 'old')
        rows = result['rows']
        self.assertEqual(rows['source_document'], 2)
        self.assertEqual(rows['document_edition'], 2)
        self.assertEqual(rows['document_section'], 3)
        self.assertEqual(rows['src_source_passage'], 4 + 3 + 1)
        self.assertEqual(rows['kb_domain'], 1 + 1 + 2)
        db = sqlite3.connect(self.db)
        namespaces = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
        self.assertEqual(namespaces['ex'], 'http://ex.example/')
        self.assertEqual(namespaces['dup'], 'http://dup.example/')
        self.assertEqual(namespaces['ex2'], 'http://ex2.example/')
        self.assertEqual(namespaces['ent'], 'http://ent.example/ns#')
        for name in ('other', 'no', '', 'bad'):
            self.assertNotIn(name, namespaces)
        reasons = {s['prefix']: s['reason'] for s in result['seed']['namespaces_skipped']}
        self.assertEqual(sorted(reasons), ['ex', 'other'])
        self.assertEqual(db.execute("SELECT parent_domain_id,label FROM kb_domain WHERE domain_id='S002'").fetchone(),
                         ('ontology-engineering', 'Second'))
        self.assertEqual(db.execute('SELECT count(*) FROM src_source_passage WHERE span_sha256 IS NULL').fetchone()[0], 0)
        self.assertEqual(db.execute('SELECT count(*) FROM passage_citation').fetchone()[0], 8)
        for table in ('kb_entity', 'kb_meaning', 'kb_fact', 'src_entity_occurrence'):
            self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_rerun_adds_nothing(self):
        first = self.run_all()['rows']
        self.assertEqual(self.run_all(('seed', 'load'))['rows'], first)

    def test_side_file_without_database(self):
        Path(str(self.db) + '-wal').write_text('wal')
        self.assertIsNone(self.run_all(('database',))['archived'])
        self.assertEqual((self.archive / 'engineering.sqlite3-wal').read_text(), 'wal')

    def test_side_file_follows_dated_name(self):
        self.archive.mkdir()
        (self.archive / 'engineering.sqlite3').write_text('older')
        self.db.write_text('old')
        Path(str(self.db) + '-wal').write_text('wal')
        moved = Path(self.run_all(('database',))['archived'])
        self.assertNotEqual(moved.name, 'engineering.sqlite3')
        self.assertEqual(Path(str(moved) + '-wal').read_text(), 'wal')
        self.assertFalse(Path(str(self.db) + '-wal').exists())

    def test_default_database_is_checks_db(self):
        checks = json.loads((ROOT / 'kb' / 'ontology-creation' / 'checks.json').read_text())
        self.assertEqual(load_sources.DEFAULT_DB, ROOT / checks['db'])

    def test_no_archive_without_file(self):
        self.assertIsNone(self.run_all()['archived'])
        self.assertFalse(self.archive.exists())


if __name__ == '__main__':
    unittest.main()

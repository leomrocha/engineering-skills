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
import error_document  # noqa: E402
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

    def drop_metadata(self):
        """The file and the source list state no title, publisher, edition and address of the source a."""
        text = (self.sources / 'a.html').read_text()
        (self.sources / 'a.html').write_text(text[:text.index('<head>')] + text[text.index('</head>') + 7:])
        self.write_list(['a', 'b', 'c'])

    def document_a(self):
        return self.rows("SELECT d.issuer,d.title,e.revision,e.publication_type,e.url FROM source_document d JOIN "
                         "document_edition e USING(document_id) WHERE d.document_id='doc:a'")

    def test_a_value_that_the_input_does_not_state_replaces_no_stored_value(self):
        self.run_all()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE document_edition SET publication_type='standard' WHERE edition_id='ed:a'")
        before = self.document_a()
        self.assertEqual(before, [('Org A', 'First', 'v1', 'standard', 'https://a.example/')])
        self.drop_metadata()
        for mode in ('update', 'load'):
            with self.subTest(mode=mode):
                result = self.run_all(mode=mode)
                self.assertEqual(self.document_a(), before)
                self.assertEqual(result['not_stated'], dict(title=['a'], publisher=['a'], edition=['a', 'c']))
                self.assertEqual(result['kept'], dict(title={'a': 'First'}, publisher={'a': 'Org A'}, edition={'a': 'v1'},
                                                      url={'a': 'https://a.example/'}))
                self.assertIn('The input states no title for 1 sources, and the database keeps the stored value: a (First).',
                              result['missing'])
                self.assertIn('No input states the edition of 1 sources, and the column holds unknown: c.', result['missing'])

    def test_update_writes_a_stated_value_beside_an_absent_one(self):
        self.run_all()
        self.drop_metadata()
        entries = acquire.read_source_list(self.list)
        acquire.write_source_list(self.list, [dict(e, title='Stated') if e['id'] == 'a' else e for e in entries])
        result = self.run_all(mode='update')
        self.assertEqual(self.document_a()[0][:2], ('Org A', 'Stated'))
        self.assertEqual((result['not_stated'], sorted(result['kept'])),
                         (dict(publisher=['a'], edition=['a', 'c']), ['edition', 'publisher', 'url']))

    def test_update_keeps_a_title_that_equals_the_source_id_and_names_its_unknown_origin(self):
        self.drop_metadata()
        entries = acquire.read_source_list(self.list)
        acquire.write_source_list(self.list, [dict(e, title='a') if e['id'] == 'a' else e for e in entries])
        self.run_all()
        self.assertEqual(self.title(), 'a')
        acquire.write_source_list(self.list, entries)
        result = self.run_all(mode='update')
        self.assertEqual(self.title(), 'a')
        self.assertEqual(result['kept'], dict(title={'a': 'a'}))
        self.assertIn('The stored title of 1 sources equals the source ID: a.', result['missing'])
        self.assertIn('The database does not record if a source stated this title.', result['missing'])
        self.assertNotIn('No input states the title', result['missing'])

    def test_update_without_a_domain_label_keeps_the_stored_label(self):
        self.run_all(domain='building-physics', domain_label='Building physics')
        self.run_all(('seed',), mode='update', domain='building-physics')
        self.assertEqual(self.rows('SELECT label FROM kb_domain'), [('Building physics',)])
        self.run_all(('seed',), mode='update', domain='building-physics', domain_label='Physics of buildings')
        self.assertEqual(self.rows('SELECT label FROM kb_domain'), [('Physics of buildings',)])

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
        with mock.patch.object(load_sources, 'source_texts', side_effect=ValueError('fixture stop')):
            with self.assertRaisesRegex(ValueError, 'fixture stop'):
                self.run_all(('seed', 'load'))
        self.assertEqual(self.domains(), [])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM kb_namespace WHERE prefix=?', ('ex',)).fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT count(*) FROM source_document').fetchone()[0], 0)

    def test_init_and_seed_write_one_domain_row(self):
        self.run_all(('seed',))
        self.assertEqual(self.domains(), ['ontology-engineering'])

    def rows(self, sql):
        with sqlite3.connect(self.db) as db:
            return db.execute(sql).fetchall()

    def errors(self):
        return [(e['source'], e['record'], e['reason']) for e in error_document.read(self.out) if e['step'] == 'load']

    def edit(self, old, new, ids=('a', 'b', 'c')):
        """Change the file of source a, and extract and cut the sources again."""
        path = self.sources / 'a.html'
        path.write_text(path.read_text().replace(old, new))
        self.write_list(ids)
        load_sources.write_spans(self.out)

    A_ROWS = ("SELECT p.passage_id,p.span_sha256,e.revision FROM src_source_passage p JOIN document_section USING"
              "(section_id) JOIN document_edition e USING(edition_id) WHERE edition_id='ed:a' ORDER BY 1")

    def test_a_changed_source_stays_out_and_the_other_sources_load(self):
        self.write_list(['a', 'b'])
        self.run_all()
        before = self.rows(self.A_ROWS)
        self.edit('body one', 'body changed')
        for mode in ('load', 'update'):
            result = self.run_all(('load',), mode=mode)
            [refused] = result['refused']
            self.assertEqual(refused['source'], 'a')
            for part in ('passage psg:a:0001', 'to another text', 'wrote no row of this source', 'a new source ID'):
                self.assertIn(part, refused['reason'])
            self.assertEqual(self.errors(), [('a', None, refused['reason'])])
            self.assertEqual(self.documents(), ['doc:a', 'doc:b', 'doc:c'])
            self.assertEqual(self.rows(self.A_ROWS), before)
        self.edit('body changed', 'body one')
        self.assertNotIn('refused', self.run_all(('load',), mode='load'))
        self.assertEqual(self.errors(), [])

    def test_a_stale_span_map_leaves_out_one_source(self):
        load_sources.write_spans(self.out)
        (self.out / 'spans' / 'a.json.spans.json').write_text(json.dumps(dict(text_sha256='stale', spans=[])))
        (self.out / 'spans' / 'b.json.spans.json').unlink()
        result = self.run_all(('seed', 'load'))
        self.assertEqual([row['source'] for row in result['refused']], ['a', 'b'])
        self.assertIn('stale', result['refused'][0]['reason'])
        self.assertIn('FileNotFoundError', result['refused'][1]['reason'])
        self.assertEqual(self.documents(), ['doc:c'])

    def test_passages_of_another_file_do_not_enter_under_the_stored_edition(self):
        self.run_all()
        before = self.rows(self.A_ROWS)
        digest = acquire.sha256_file(self.sources / 'a.html')
        self.assertEqual(self.rows('SELECT edition_id,source_sha256 FROM src_edition_evidence ORDER BY 1')[0],
                         ('ed:a', digest))
        for edition in ('v1', 'v2'):
            # The new section is the last one: each stored passage keeps its text.
            self.edit('</body>', '<h2>New</h2><p>relief at 16 bar</p></body>')
            self.edit('content="v1"', f'content="{edition}"')
            result = self.run_all(('load',), mode='load')
            [refused] = result['refused']
            new = acquire.sha256_file(self.sources / 'a.html')
            for part in (f'edition ed:a with revision v1 and file SHA-256 {digest}',
                         f'revision {edition}, file SHA-256 {new}', 'of the source are absent from the database, for example psg:a:',
                         'an edition of its own'):
                self.assertIn(part, refused['reason'])
            self.assertEqual(self.rows(self.A_ROWS), before)
            self.assertEqual(self.errors(), [('a', None, refused['reason'])])

    def test_another_file_with_fewer_passages_stays_out_in_each_mode(self):
        self.edit('</body>', '<h2>Last</h2><p>relief at 16 bar</p></body>')
        self.run_all()
        before = self.rows(self.A_ROWS)
        self.edit('<h2>Last</h2><p>relief at 16 bar</p>', '')
        self.edit('content="v1"', 'content="v2"')
        for mode in ('load', 'update'):
            [refused] = self.run_all(('load',), mode=mode)['refused']
            self.assertIn('revision v2, file SHA-256', refused['reason'])
            self.assertIn('1 passages of the database are absent from the source', refused['reason'])
            self.assertEqual(self.rows(self.A_ROWS), before)
            self.assertEqual(self.errors(), [('a', None, refused['reason'])])

    def test_another_file_with_equal_passages_gives_a_note_and_another_revision_stays_out(self):
        self.run_all()
        self.edit('</html>', '</html><!-- new bytes -->')
        [note] = self.run_all(('load',), mode='update')['notes']
        self.assertIn('are equal to the passages of edition ed:a', note['note'])
        self.assertIn(acquire.sha256_file(self.sources / 'a.html'), note['note'])
        self.edit('content="v1"', 'content="v2"')
        [refused] = self.run_all(('load',), mode='update')['refused']
        self.assertIn('the passages are equal', refused['reason'])
        self.assertEqual({row[2] for row in self.rows(self.A_ROWS)}, {'v1'})

    def test_another_text_of_the_same_file_names_the_reader(self):
        self.run_all()
        path = self.out / 'spans' / 'a.json.spans.json'
        record = json.loads(path.read_text())
        record['spans'][0]['span_sha256'] = 'f' * 64
        path.write_text(json.dumps(record))
        [refused] = self.run_all(('load',), mode='load')['refused']
        self.assertIn('The file is the same file', refused['reason'])
        self.assertNotIn('of another file', refused['reason'])
        # Without a stored digest, the equality of the files is unknown.
        with sqlite3.connect(self.db) as db:
            db.execute('DELETE FROM src_edition_evidence')
        [refused] = self.run_all(('load',), mode='load')['refused']
        self.assertIn('It is unknown if the stored text comes from this file', refused['reason'])

    def test_another_edition_label_of_one_file_keeps_the_source(self):
        self.run_all()
        acquire.write_source_list(self.list, [dict(id='a', path='sources/a.html', edition='First edition')])
        extract.main(self.list, self.out)
        self.assertNotIn('refused', self.run_all(('spans', 'load'), mode='load'))

    def without_digest(self):
        """A database of an earlier version: passages of the source and no file digest."""
        self.run_all()
        with sqlite3.connect(self.db) as db:
            db.execute('DELETE FROM src_edition_evidence')

    def test_new_passages_of_an_edition_without_a_stored_digest_load_and_the_text_names_the_unknown(self):
        self.without_digest()
        self.edit('</body>', '<h2>New</h2><p>relief at 16 bar</p></body>')
        result = self.run_all(('load',), mode='load')
        [note] = result['notes']
        self.assertNotIn('refused', result)
        self.assertIn('held 3 passages of this edition and no file SHA-256', note['note'])
        self.assertIn('It is unknown', note['note'])
        self.assertEqual(self.errors(), [('a', 'ed:a', note['note'])])
        self.assertEqual(len(self.rows(self.A_ROWS)), 4)
        [(stored,)] = self.rows("SELECT acquisition_json FROM src_edition_evidence WHERE edition_id='ed:a'")
        self.assertEqual(json.loads(stored)['earlier_passages'], note['note'])
        # The next load finds the digest and no unknown.
        self.assertNotIn('notes', self.run_all(('load',), mode='load'))
        self.assertEqual(self.errors(), [])

    def test_another_stated_edition_without_a_stored_digest_stays_out(self):
        self.without_digest()
        self.edit('</body>', '<h2>New</h2><p>relief at 16 bar</p></body>')
        self.edit('content="v1"', 'content="v2"')
        [refused] = self.run_all(('load',), mode='load')['refused']
        self.assertIn('revision v1 and file SHA-256 not recorded', refused['reason'])
        self.assertEqual(len(self.rows(self.A_ROWS)), 3)

    def test_equal_passages_of_an_edition_without_a_stored_digest_get_the_digest(self):
        self.without_digest()
        result = self.run_all(('load',), mode='load')
        self.assertFalse({'notes', 'refused'} & result.keys())
        self.assertEqual([row[0] for row in self.rows('SELECT edition_id FROM src_edition_evidence ORDER BY 1')],
                         ['ed:a', 'ed:b'])

    def test_a_source_without_a_title_gets_no_title_and_the_reply_names_it(self):
        (self.sources / 'a.html').write_text('<html><body><h1>Part</h1><p>text</p></body></html>')
        self.write_list(['a', 'b'])
        result = self.run_all()
        self.assertEqual(result['not_stated'], dict(title=['a'], publisher=['a'], edition=['a']))
        self.assertEqual(self.rows("SELECT issuer,title FROM source_document WHERE document_id='doc:a'"),
                         [('unknown', 'unknown')])

    def test_fails_without_db(self):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'load_sources.py'),
                               '--source-list', str(self.list), '--out', str(self.out)],
                              capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('--db', done.stderr)


if __name__ == '__main__':
    unittest.main()

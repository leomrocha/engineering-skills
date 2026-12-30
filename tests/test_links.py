"""kb/links.py and the items and links of kb/ingest_loop.py, with invented pages."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import links  # noqa: E402
import merge_kbs  # noqa: E402
import ontology  # noqa: E402
import test_ingest_loop as loops  # noqa: E402

pid = loops.pid


def pages(*texts, source='S0'):
    return [dict(page_number=n, text=text, passage_id=pid(source, n)) for n, text in enumerate(texts, 1)]


def extracted(*texts, documents=None):
    lines = pages(*texts)
    items = links.items_of_pages(lines, 'ed:S0')
    return items, links.resolve(links.references(lines), items, documents or {})


def short(rows):
    return [(row['exact'], row['status'], row['reason']) for row in rows]


class Items(unittest.TestCase):
    def numbers(self, *texts):
        return [(item['kind'], item['number'], item['title']) for item in extracted(*texts)[0]]

    def test_captions(self):
        for line, item in {'Figure 3. A gear wheel': ('figure', '3', 'A gear wheel'),
                           '   Table A-1:   Loads of the shaft': ('table', 'A-1', 'Loads of the shaft'),
                           'Fig. 4.15 – Valve in section': ('figure', '4.15', 'Valve in section'),
                           'FIGURE 2': ('figure', '2', ''), 'Appendix Table A3 | Test loads': ('table', 'A3', 'Test loads'),
                           'left column text      Figure 7: Oil flow': ('figure', '7', 'Oil flow')}.items():
            with self.subTest(line):
                self.assertEqual(self.numbers('Some words come first.\n\n' + line), [item])

    def test_lines_that_are_no_captions(self):
        for text in ('The wheel is shown in\nFigure 3. The wheel turns.', 'Figure 22 shows the wheel.',
                     'Table 3 – continued from previous page', 'Figure 2nd', 'Figure 12 ........ 45'):
            with self.subTest(text):
                self.assertEqual(self.numbers(text), [])

    def test_headings_with_their_parents(self):
        items = extracted('1 Introduction\nWords.\n\n1.1 Scope of the pump\nWords.\n\n2 Oil pumps\n', '2.1.4 oilPressure value\nWords.')[0]
        self.assertEqual([(i['number'], i['level']) for i in items], [('1', 1), ('1.1', 2), ('2', 1), ('2.1.4', 3)])
        self.assertEqual([i['parent_item_id'] for i in items], [None, items[0]['item_id'], None, None])

    def test_lines_that_are_no_headings(self):
        for text in ('Steps:\n1. Open the valve\n2. Close the valve\n3. Read the value', '3.2 GHz processors run the test',
                     '4 We thank the readers of the draft', '5 Main Street', 'The limit is in\n3.1 The next words follow it',
                     '7 Pumps of the plant that the team of the\nother building installed'):
            with self.subTest(text):
                self.assertEqual(self.numbers(text), [])

    def test_contents_page_and_running_head(self):
        contents = 'Contents\n' + '\n'.join(f'{n} Chapter of the pump {"." * 12} {n * 9}' for n in range(1, 9))
        listed = '1 Pumps 3\n2 Valves 7\n3 Wheels 9\nwords'
        self.assertEqual(self.numbers(contents, listed), [])
        self.assertEqual(self.numbers(*['4.2 Oil flow\nwords'] * 3), [('section', '4.2', 'Oil flow')])


class Mentions(unittest.TestCase):
    def test_one_target(self):
        items, rows = extracted('1 Pumps\nFigure 3 and Table 2 show the pump of Section 1.\n\nFigure 3: Pump\n', 'Table 2. Loads\n\nsee Fig. 3a\n\n2 Valves\nWords')
        self.assertEqual(short(rows), [(e, 'resolved', None) for e in ('Figure 3', 'Table 2', 'Section 1', 'Fig. 3a')])
        by_id = {item['item_id']: item for item in items}
        self.assertEqual([by_id[row['target_item_id']]['kind'] for row in rows], ['figure', 'table', 'section', 'figure'])
        row = rows[0]
        self.assertEqual((row['start_offset'], row['end_offset'], row['prefix'], row['suffix'][:12]), (8, 16, '1 Pumps\n', ' and Table 2'))
        self.assertEqual(row['text_sha256'], items[0]['text_sha256'])

    def test_mention_without_one_target(self):
        _, rows = extracted('Figure 9 shows it. Section 4 names it.\n\nTables 5–7 list the loads.', '4 Pumps\nWords\n\n4.1 Oil\nWords', '\n4 Valves\nWords\n\n4.1 Air\nWords')
        self.assertEqual(short(rows), [('Figure 9', 'open', 'no_item'), ('Section 4', 'ambiguous', 'several_items'), ('Tables 5–7', 'open', 'no_item')])
        self.assertEqual([c['page'] for c in json.loads(rows[1]['candidates_json'])], [2, 3])
        self.assertEqual(rows[2]['target_key'], 'table:5')

    def test_words_in_lower_case_and_plurals_of_other_languages(self):
        own = 'Figure 3: Pump\n\nTable A.1: Loads\n\nTable 4: Tests\n\n'
        for text, key in {'as shown in figure 3 below': 'figure:3', 'see figs. 3 and 4': 'figure:3', 'la figure 3 montre': 'figure:3',
                          'in table A.1 of the appendix': 'table:A.1', 'les Tableaux 4 et 5': 'table:4', 'siehe Tabellen 4 und 5': 'table:4',
                          'Figs. 3–5 show it': 'figure:3', 'the figure\n3 shows': 'figure:3'}.items():
            with self.subTest(text):
                row, = extracted(own + text)[1]
                self.assertEqual((row['target_key'], row['status']), (key, 'resolved'))
        for text in ('the trillion-row table T4', 'the file table1', 'a table\n\n4 Words', 'a timetable 4', 'the figures show 3 pumps'):
            with self.subTest(text):
                self.assertEqual(extracted(own + text)[1], [])

    def test_heading_that_no_other_heading_confirms(self):
        self.assertEqual(short(extracted('4 Pumps of the plant\nWords. See Section 4.')[1]), [('Section 4', 'ambiguous', 'heading_not_confirmed')])
        for more in ('4.1 Oil pumps\nWords', '5 Valves\nWords'):
            with self.subTest(more):
                rows = extracted('3 Wheels\nWords', '4 Pumps of the plant\nWords. See Section 4.', more)[1]
                self.assertEqual(short(rows), [('Section 4', 'resolved', None)])

    def test_lines_that_look_like_a_heading(self):
        for line in ('4 Clementi, Muzio. The Art of Playing', '4 The report states the next points:', '4 TD + TG + TA FL'):
            with self.subTest(line):
                self.assertEqual(extracted('words\n' + line + '\nWords')[0], [])
        self.assertEqual(extracted('words', '2 Pumps of the plant\nWords')[0], [])        # the page number and the running title

    def test_repeated_caption_names_one_item(self):
        _, rows = extracted('Table 1: Loads', 'Table 1: Loads (continued)', 'see Table 1')
        self.assertEqual(short(rows), [('Table 1', 'resolved', None)])

    def test_mention_of_another_document(self):
        own = '4 Pumps of the plant\nWords\n\nTable 4: Loads\n\n6.2 Tests of the pump\n\n'
        for text in ('see Table 4 of EN 15595:2018 now', 'see Section 4 of [9]', 'see [Smith 2012, Section 4] now', '(DO-254), Section 6.2 states',
                     'see the Manual (1995, §6.2) now', 'as Section 4 of Annex IX states', 'the rule of § 4(a) applies', 'Id. at Section 4 now',
                     'IEC 61131-3 3rd Ed. section 6.2 states', 'see the Ada RM, section 6.2 now', 'under Section 4 of the National Audit Act 1983'):
            with self.subTest(text):
                row, = [r for r in extracted(own + text)[1] if r['link_kind'] != 'standard']
                self.assertEqual((row['status'], row['reason']), ('open', 'other_document'))
        self.assertEqual(extracted(own + 'the critical section 4 times')[1], [])

    def test_same_input_gives_the_same_rows(self):
        texts = ['1 Pumps\nwords of Figure 1\n\nFigure 1: Pump', 'ISO 26262-6:2018 and Section 1']
        self.assertEqual(extracted(*texts), extracted(*texts))
        rows = extracted(*texts)[1]
        self.assertEqual(rows, sorted(rows, key=lambda r: (r['passage_id'], r['start_offset'], r['link_kind'], r['target_key'])))


class Standards(unittest.TestCase):
    documents = links.document_keys([('a', 'IEC 62304:2006+AMD1:2015 Medical device software'), ('b', 'ISO/IEC 23008-2 High efficiency coding'),
                                     ('c', 'ECSS-E-ST-40C Rev.1 Space engineering'), ('d', 'ECSS-E-ST-40C Software Training'),
                                     ('e', 'IEC 61499 101 (documentation)'), ('f', 'On the application of ISO 26262'), ('g', 'RTCA DO-178C Software')])

    def test_documents_that_are_standards(self):
        self.assertEqual(sorted(self.documents), ['a', 'b', 'c', 'g'])

    def test_keys(self):
        for text, key in {'ISO/IEC 23008-2': 'iso/iec|23008|2||', 'IEEE Std 1012-2016': 'ieee|1012||2016|', 'IEC 61970-600-1:2021': 'iec|61970|600-1|2021|',
                          'EN ISO 13485:2016, 7.3.2': 'en/iso|13485||2016|7.3.2', 'MIL-STD-882E': 'mil-std|882E|||', 'ED-12C': 'ed|12C|||',
                          'DO178B': 'do|178B|||', 'ISO 26262-6:2018, clause 7': 'iso|26262|6|2018|7'}.items():
            with self.subTest(text):
                row, = extracted(f'The text names {text} here.')[1]
                self.assertEqual(row['target_key'], 'standard:' + key)

    def test_text_that_names_no_standard(self):
        for text in ('the IEEE 28th conference', 'ISO 2009', 'rev2-EN-202504', 'IEEE1722TpBus', 'IEC 61970-3XX', 'DO 100 times', 'IEEE 13 pages'):
            with self.subTest(text):
                self.assertEqual(extracted(text)[1], [])

    def test_targets(self):
        for text, expected in {'IEC 62304': ('a', None), 'IEC 62304:2006': ('a', None), 'IEC 62304:2015': (None, 'other_edition'),
                               'ISO 23008-2': ('b', None), 'ISO 23008-2:2017': ('b', 'edition_not_checked'), 'ISO 23008': (None, 'no_document'),
                               'EN 62304': (None, 'no_document'), 'ECSS-E-ST-40': ('c', None), 'DO-178B': (None, 'other_edition'),
                               'DO-178': ('g', None), 'ISO 26262': (None, 'no_document')}.items():
            with self.subTest(text):
                row, = extracted(f'The text names {text} here.', documents=self.documents)[1]
                self.assertEqual((row['target_document_id'], row['reason']), expected)


class LoadLinks(loops.LoopCase):
    texts = ('1 Pumps\nFigure 2 and Table 1 show the pump of Section 1 and of ISO/IEC 25010.\n\nFigure 2: Pump\n',
             'Table 1: Loads\n\nsee Table 9\n\n1.1 Oil\nWords')

    def write(self, source='S0', texts=texts, page_file=True, **more):
        if page_file:
            self.pages(source, *(loops.page(source, n, text) for n, text in enumerate(texts, 1)))
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/links.py'), 'extract', '--pages', str(self.work / 'pages'),
                               '--out', str(self.work), '--source-list', str(self.list), source], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def change(self, folder, source, edit):
        path = next((self.work / folder).glob(f'{source}.*'))
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        rows = edit(rows) or rows
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def links(self, columns='exact,status,reason'):
        return self.rows(f'SELECT {columns} FROM src_passage_link ORDER BY passage_id,start_offset')

    def test_items_and_links_of_one_source(self):
        self.write()
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.assertEqual(self.rows('SELECT kind,number FROM src_document_item ORDER BY page_number,kind'), [('figure', '2'), ('section', '1'), ('section', '1.1'), ('table', '1')])
        self.assertEqual(self.links(), [('Figure 2', 'resolved', None), ('Table 1', 'resolved', None), ('Section 1', 'resolved', None),
                                        ('ISO/IEC 25010', 'open', 'no_document'), ('Table 9', 'open', 'no_item')])
        for exact, start, end, text in self.rows('SELECT exact,start_offset,end_offset,content FROM src_passage_link JOIN src_source_passage '
                                                 'USING(passage_id) JOIN discovery_record ON page_number=ordinal'):
            self.assertEqual(text[start:end], exact)
        log = (self.work / 'logs/pipeline.jsonl').read_text()
        loop, _ = self.run_loop()
        self.assertEqual((self.work / 'logs/pipeline.jsonl').read_text(), log)
        from resource_store import public_only
        public_only(loop.db)

    def test_new_document_and_new_item_give_the_target(self):
        """`complete` after the load of one missing item and one missing document."""
        self.write(texts=(' '.join(f'word Table 9 and ISO/IEC 25010 {n},' for n in range(5)), 'words'))
        self.run_loop()
        self.assertEqual({row[1] for row in self.links()}, {'open'})
        with self.list.open('a') as file:
            file.write(json.dumps(dict(id='STD', path='x.pdf', title='ISO/IEC 25010:2011 Quality models', publisher='Issuer', edition='1',
                                       language='en', sha256=loops.SHA)) + '\n')
        self.pages('STD')
        row = links.items_of_pages(pages('Table 9: Loads', source='S0'), 'ed:S0')[0]
        self.change('items', 'S0', lambda rows: rows + [dict(row, passage_id=pid('S0', 2), text_sha256=hashlib.sha256(b'words').hexdigest())])
        self.run_loop()
        self.assertEqual(self.rows('SELECT link_kind,status,count(*) FROM src_passage_link GROUP BY 1,2'), [('standard', 'resolved', 5), ('table', 'resolved', 5)])
        self.assertFalse((self.work / 'links.pending').exists())

    def test_changed_page_moves_its_rows_to_the_history(self):
        self.write(texts=('', 'see Figure 2'))
        self.run_loop()
        self.pages('S0', loops.page('S0', 1, 'Figure 2: Pump of the plant', read_by='ocr', text_changed=True), loops.page('S0', 2, 'see Figure 2'))
        self.write(page_file=False)
        self.run_loop()
        self.assertEqual(self.links(), [('Figure 2', 'resolved', None)])
        better = 'Figure 3: Pump of the plant and its valve'
        self.pages('S0', loops.page('S0', 1, better, read_by='agent', text_changed=True), loops.page('S0', 2, 'see Figure 2'))
        self.run_loop()
        self.assertEqual(self.links(), [('Figure 2', 'open', 'no_item')])
        self.assertEqual(self.rows('SELECT table_name,reason FROM hist_record_withdrawal'), [('src_document_item', 'The text of the passage changed.')])
        self.assertIn('another text', self.error_lines()[-1]['error'])
        self.assertEqual(self.error_lines()[-1]['record']['number'], '2')
        self.write(page_file=False)
        self.run_loop()
        self.assertEqual(self.rows('SELECT number FROM src_document_item'), [('3',)])

    def test_row_that_a_later_run_leaves_out(self):
        self.write()
        self.run_loop()
        self.change('links', 'S0', lambda rows: rows[:-1])
        self.change('items', 'S0', lambda rows: [r for r in rows if r.get('kind') != 'section'])
        self.run_loop()
        self.assertEqual(self.links()[2:], [('Section 1', 'open', 'no_item'), ('ISO/IEC 25010', 'open', 'no_document')])
        self.assertEqual(sorted(self.rows('SELECT table_name FROM hist_record_withdrawal')), [('src_document_item',)] * 2 + [('src_passage_link',)])

    def test_more_rows_than_one_batch_and_a_run_without_its_state(self):
        self.write(texts=(' '.join(f'word Table 9 {n},' for n in range(2300)), 'words'))
        self.run_loop()
        self.assertEqual(self.rows('SELECT status,count(*) FROM src_passage_link GROUP BY 1'), [('open', 2300)])
        row = links.items_of_pages(pages('Table 9: Loads', source='S0'), 'ed:S0')[0]
        self.change('items', 'S0', lambda rows: rows + [dict(row, passage_id=pid('S0', 2), text_sha256=hashlib.sha256(b'words').hexdigest())])
        self.run_loop()
        self.assertEqual(self.rows('SELECT status,count(*) FROM src_passage_link GROUP BY 1'), [('resolved', 2300)])
        before = self.rows('SELECT link_id,target_item_id FROM src_passage_link ORDER BY 1')
        (self.work / 'loaded/S0.json').unlink()        # a stop after the load and before the state file
        self.run_loop()
        self.assertEqual(self.rows('SELECT link_id,target_item_id FROM src_passage_link ORDER BY 1'), before)
        self.assertEqual((self.error_lines(), self.rows('SELECT count(*) FROM hist_record_withdrawal')), ([], [(0,)]))

    def test_damaged_file_and_unknown_source_leave_the_other_sources(self):
        self.write()
        self.write('S2')
        (self.work / 'pages/S1.jsonl').write_text('{broken\n')
        (self.work / 'links/S2.links.jsonl').unlink()
        command = [sys.executable, '-B', str(ROOT / 'kb/links.py'), 'extract', '--pages', str(self.work / 'pages'), '--out', str(self.work)]
        for ids, wrong, sources in (([], 'S1', 2), (['S2', 'NONE'], 'NONE', 1), (['NONE'], 'NONE', 0)):
            with self.subTest(ids=ids):
                done = subprocess.run([*command, *ids], capture_output=True, text=True)
                self.assertEqual(done.returncode, 1)
                self.assertEqual([json.loads(line)['source_id'] for line in done.stderr.splitlines()], [wrong])
                self.assertEqual((json.loads(done.stdout).get('sources', 0), json.loads(done.stdout)['errors']), (sources, 1))
        self.assertTrue((self.work / 'links/S2.links.jsonl').exists())

    def test_wrong_rows_leave_the_other_rows(self):
        self.write()

        def wrong(rows):
            good = rows[1]
            rows += [dict(good, link_id='a', passage_id='psg:none', start_offset=1), dict(good, link_id='b', status='other', start_offset=2),
                     dict(good, link_id='c', text_sha256='0' * 64, start_offset=3), dict(good, link_id='d', colour='red', start_offset=4),
                     dict(good, link_id='e', target_item_id='item-absent', start_offset=5)]
        self.change('links', 'S0', wrong)
        with (self.work / 'links' / 'S0.links.jsonl').open('a') as file:
            file.write('{broken' + 'x' * 900 + '\n')
        self.run_loop()
        self.assertIn('{broken' + 'x' * 900, [x['record'] for x in self.error_lines()])
        self.assertEqual(self.loaded('S0')['links']['refused'], 3)
        self.assertEqual({(x['record_id'], x['status']) for x in self.error_lines()},
                         {('a', 'refused'), ('b', 'incomplete'), ('c', 'refused'), ('d', 'refused'), (None, 'refused')})
        self.assertEqual(self.rows('SELECT count(*) FROM src_passage_link'), [(7,)])
        self.assertEqual(self.rows("SELECT status,reason FROM src_passage_link WHERE link_id='e'"), [('resolved', None)])

    def test_parent_that_does_not_load(self):
        self.write(texts=('1 Pumps\nWords\n\n1.1 Oil pumps\nwords',))
        self.change('items', 'S0', lambda rows: [r for r in rows if r.get('number') != '1'])
        self.run_loop()
        self.assertEqual(self.rows('SELECT number,parent_item_id FROM src_document_item'), [('1.1', None)])
        self.assertEqual([(x['status'], x['field']) for x in self.error_lines()], [('field_removed', 'parent_item_id')])

    def test_files_wait_for_the_pages_and_a_held_source_waits(self):
        self.write()
        page_file = self.work / 'pages' / 'S0.jsonl'
        text = page_file.read_text()
        page_file.unlink()
        self.run_loop()
        self.assertEqual(self.links(), [])
        page_file.write_text(text)
        self.write('S1')
        hold = self.dir / 'hold.json'
        hold.write_text('["S1"]')
        import ingest_loop
        with closing(ingest_loop.Loop(self.db_path, self.work, [self.list], self.errors, hold=hold).db):
            pass
        loop = ingest_loop.Loop(self.db_path, self.work, [self.list], self.errors, hold=hold)
        self.addCleanup(loop.db.close)
        loop.run(once=True)
        self.assertEqual(self.rows('SELECT DISTINCT edition_id FROM src_document_item'), [('ed:S0',)])
        hold.write_text('[]')
        loop.run(once=True)
        self.assertEqual(self.rows('SELECT count(DISTINCT edition_id) FROM src_document_item'), [(2,)])

    def test_docling_items_stand_before_the_items_of_the_page_text(self):
        self.write(texts=('see Figure 2 now', 'Figure 2: Pump\nwords'))
        head, row = [json.loads(line) for line in (self.work / 'items/S0.items.jsonl').read_text().splitlines()]
        rows = [dict(row, item_id=name, origin='docling', method='docling_items:caption', number=number) for name, number in (('new', '2'), ('late', '7'))]
        path = self.work / 'items/S0.docling.items.jsonl'
        for rows in (rows, rows[:1]):
            path.write_text(''.join(json.dumps(line) + '\n' for line in [dict(head, method='docling_items'), *rows]))
            self.run_loop()
            self.assertEqual(self.rows('SELECT count(*) FROM src_document_item'), [(1 + len(rows),)])
        self.assertEqual(self.rows('SELECT count(*) FROM hist_record_withdrawal'), [(1,)])
        self.assertEqual((self.links(), self.error_lines()), ([('Figure 2', 'resolved', None)], []))

    def test_equal_files_give_equal_databases(self):
        import ingest_loop
        self.write()
        self.write('S1')
        digests = []
        for name in ('first', 'second'):
            work = self.dir / name
            work.mkdir()
            database = work / 'kb.sqlite3'
            ontology.open_db(database, 'init').close()
            for folder in ('pages', 'items', 'links'):
                (work / folder).symlink_to(self.work / folder)
            loop = ingest_loop.Loop(database, work, [self.list], self.errors)
            loop.run(once=True)
            digests.append(ontology.rows_digest(loop.db))
            loop.db.close()
        self.assertEqual(*digests)

    def test_layer_of_an_earlier_version_gets_the_tables(self):
        with closing(ontology.open_db(self.db_path, 'load')) as db:
            before = ontology.rows_digest(db)
            db.execute('DROP TABLE src_passage_link')
            db.execute('DROP TABLE src_document_item')
            db.commit()
            self.assertEqual(ontology.rows_digest(db), before)
        self.write()
        self.run_loop()
        self.assertEqual(len(self.links()), 5)
        self.assertEqual(len(self.rows("SELECT 1 FROM sqlite_schema WHERE type='index' AND name GLOB 'src_*_*' AND tbl_name IN "
                                       "('src_document_item','src_passage_link')")), 6)

    def test_merge_of_two_knowledge_bases_keeps_the_links(self):
        self.write()
        self.run_loop()
        other = self.dir / 'other' / 'kb.sqlite3'
        other.parent.mkdir()
        ontology.open_db(other, 'init').close()
        result = subprocess.run([sys.executable, '-B', merge_kbs.__file__, '--into', str(other), '--from', str(self.db_path)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['foreign_key_problems'], [])
        sql = 'SELECT link_id,target_item_id,status FROM src_passage_link ORDER BY 1'
        with closing(sqlite3.connect(other)) as db:
            self.assertEqual(db.execute(sql).fetchall(), self.rows(sql))

    def test_commands_open_and_complete_write_no_database(self):
        self.write()
        self.run_loop()
        before = self.db_path.read_bytes()
        out = [subprocess.run([sys.executable, '-B', str(ROOT / 'kb/links.py'), name, '--db', str(self.db_path)], capture_output=True, text=True)
               for name in ('open', 'complete')]
        self.assertEqual([run.returncode for run in out], [0, 0], out)
        self.assertEqual(json.loads(out[0].stdout), [dict(link_kind='standard', status='open', reason='no_document', count=1),
                                                     dict(link_kind='table', status='open', reason='no_item', count=1)])
        self.assertEqual((out[1].stdout, self.db_path.read_bytes()), ('', before))


if __name__ == '__main__':
    unittest.main()

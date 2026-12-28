"""A refresh of the search index reads the changed records only and gives the content of a complete build. Every row is invented."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import search_index
from search_index import build_index

OLD = '2026-01-01T00:00:00.123456Z'
NEW = '2026-02-01T00:00:00.654321Z'


def create(path, facts=180):
    """Records of each kind, with an alias, a subject, a written form, a resource, a figure and a quantity."""
    with closing(sqlite3.connect(path)) as db, db:
        for name in ('schema', 'ontology', 'resources', 'media_reference'):
            db.executescript((ROOT / 'kb' / f'{name}.sql').read_text(encoding='utf-8'))
        db.execute('PRAGMA foreign_keys=OFF')
        db.executescript("""
          INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Fixture','Guide');
          INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES('ed','doc','1','fixture','');
          INSERT INTO document_section(section_id,edition_id,locator) VALUES('sec','ed','all');
          INSERT INTO kb_domain(domain_id,label) VALUES('dom','Domain');
          INSERT INTO subject(subject_id,name) VALUES('sub','Bridges'),('sub2','Pipes');
          INSERT INTO kb_entity(entity_id,kind) VALUES('part','class'),('other','class');
          INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id) VALUES
            ('m-part','part','dom','A part.','domain_passage','p-1'),('m-other','other','dom','Another part.','domain_passage','p-1');
          INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES
            ('l-part','spindle shaft','en','spindle shaft'),('l-other','Spindel','de','spindel');
          INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES('m-part','l-part','canonical'),('m-other','l-other','canonical');
          INSERT INTO resource_revision(resource_id,revision,kind,title,scope,goal,statement_id,content_sha256) VALUES
            ('r',1,'procedure','Check a bearing','all','Find wear','s-1','x'),('r',2,'procedure','Check each bearing','all','Find wear','s-1','y');
          INSERT INTO media_reference(media_reference_id,provider,record_id,canonical_uri,media_type,mime_type,title,language,observed_at,passage_id)
            VALUES('fig','p','1','urn:fig','image','image/png','A drawing','en','2026-01-01','p-1');
          INSERT INTO media_segment(segment_id,media_reference_id,segment_type,language,text) VALUES('seg','fig','caption','en','Bearing with seal');
        """)
        db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                       "VALUES(?,'sec','definition',?,'all','','active','x')", [(f's-{n}', f'Statement about bearing {n}') for n in range(5)])
        db.executemany("INSERT INTO src_source_passage(passage_id,section_id,statement_id,ordinal,locator,summary) VALUES(?,'sec',?,?,?,?)",
                       [(f'p-{n}', f's-{n}', n, f'page {n}', f'Passage about seals {n}') for n in range(5)])
        db.executemany("INSERT INTO term_alias(label,language,statement_id,source_section_id) VALUES(?,?,?,'sec')",
                       [('palier', 'fr', 's-1'), ('Lager', 'de', 's-1'), ('joint', 'fr', 's-2')])
        db.executemany('INSERT INTO statement_subject(statement_id,subject_id) VALUES(?,?)', [('s-1', 'sub'), ('s-2', 'sub2')])
        db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id,annotations) "
                       "VALUES(?,?,'hasNote',?,'literal','en','asserted','p-1',?)",
                       [(f'f-{n:03}', ('part', 'other', 'plain')[min(n // 20, 2)], f'steel bearing number{n}' + ' steel' * (n % 5),
                         '{"quantities":[{"name":"width","value":3,"unit":"mm"}]}' if n % 10 == 0 else None) for n in range(facts)])
        stamp(db, OLD)


def stamp(db, moment):
    for table, _ in search_index.SOURCE_ROWS:
        db.execute(f'UPDATE {table} SET _created_at=?,_last_updated_at=?', (moment, moment))


def content(path):
    """The content of each table of an index without its row numbers."""
    with closing(sqlite3.connect(path)) as db:
        compact = db.execute("SELECT value FROM search_state WHERE key='version'").fetchone()[0] == search_index.FORMATS['compact']
        runs = 'search_parts' if compact else 'search_tri'
        key = '(SELECT kind||char(31)||ident||char(31)||ifnull(revision,\'\') FROM search_meta m WHERE m.rowid=x.rowid)'
        fields = 'identifier,title,body,alias,subject'
        result = {name: sorted(map(repr, db.execute(sql))) for name, sql in dict(
            meta='SELECT kind,ident,revision,language,subject,media_type,annotations FROM search_meta',
            words=f'SELECT {key},{fields} FROM search_fts x', parts='SELECT term FROM search_parts' if compact else f'SELECT {key},{fields} FROM search_tri x',
            quantities=f'SELECT {key},name,value_numeric,range_lower,range_upper,unit,status FROM search_quantity x',
            facets=f'SELECT {key},key,value FROM search_annotation_facet x', aliases='SELECT * FROM search_alias',
            terms='SELECT * FROM search_term', times='SELECT * FROM search_source_row', forms='SELECT * FROM search_form_meanings',
            entities='SELECT * FROM search_entity_meanings',
            state="SELECT key,CASE WHEN key IN ('source','names') THEN substr(value,instr(value,':')) ELSE value END FROM search_state").items()}
        db.execute("INSERT INTO search_fts(search_fts) VALUES('integrity-check')")
        db.execute(f"INSERT INTO {runs}({runs}{',rank' if compact else ''}) VALUES('integrity-check'{',1' if compact else ''})")
        db.execute(f"CREATE VIRTUAL TABLE temp.parts USING fts5vocab(main,{runs},'row')")
        result['trigrams'] = sorted(map(repr, db.execute('SELECT * FROM temp.parts')))
        return result


class Refresh(unittest.TestCase):
    FORMAT = 'full'

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        change = patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / 'cache'))
        change.start()
        self.addCleanup(change.stop)
        self.path, self.index = self.root / 'source.sqlite3', self.root / 'index.sqlite3'
        create(self.path)
        build_index(self.path, self.index, self.FORMAT)

    def write(self, *statements):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('PRAGMA foreign_keys=OFF')
            for statement in statements:
                db.execute(*((statement,) if isinstance(statement, str) else statement))

    def refresh(self, most=None, read='changed records'):
        """Refresh the index, compare it with a complete build, and return the result."""
        result = build_index(self.path, self.index, self.FORMAT)
        complete = self.root / 'complete.sqlite3'
        complete.unlink(missing_ok=True)
        expected = build_index(self.path, complete, self.FORMAT)
        self.assertEqual((result['status'], result['read'], expected['read']), ('ready', read, 'every document'))
        found, wanted = content(self.index), content(complete)
        for name in wanted:
            self.assertEqual(found[name], wanted[name], name)
        if most is not None:
            self.assertLessEqual(result['documents_read'], most)
        return result

    def test_one_changed_row_reads_one_document(self):
        self.write(('UPDATE kb_fact SET object=?,_last_updated_at=? WHERE fact_id=?', ('brass gasket', NEW, 'f-007')))
        reads, real = [], search_index._documents
        with patch.object(search_index, '_documents', lambda *args, **more: (reads.append(row[1]) or row for row in real(*args, **more))):
            result = build_index(self.path, self.index)
        self.assertEqual((reads, result['documents_read'], result['changed_documents']), (['f-007'], 1, 1))
        self.assertEqual(build_index(self.path, self.index)['status'], 'current')

    def test_each_kind_of_change_gives_the_content_of_a_complete_build(self):
        at = "_last_updated_at='TIME'"
        changes = {
            'insert': ("INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,origin,passage_id,_last_updated_at) "
                       "VALUES('f-new','part','hasNote','bronze bush','literal','asserted','p-1','TIME')",),
            'change': (f"UPDATE source_statement SET statement_text='Statement about a worn roller',{at} WHERE statement_id='s-1'",),
            'annotation': (f"UPDATE kb_fact SET annotations=NULL,{at} WHERE fact_id='f-010'",),
            'removal': ("DELETE FROM kb_fact WHERE fact_id='f-008'", "DELETE FROM source_statement WHERE statement_id='s-4'"),
            'removed alias': ("DELETE FROM term_alias WHERE label='Lager'",),
            'names with another border': (f"UPDATE term_alias SET label=CASE label WHEN 'palier' THEN 'palier a' ELSE 'b' END,{at} WHERE statement_id='s-1'",),
            'the same text with another border': (f"UPDATE term_alias SET label=CASE label WHEN 'palier a' THEN 'palier' ELSE 'a b' END,{at} WHERE statement_id='s-1'",),
            'renamed subject': (f"UPDATE subject SET name='Viaducts',{at} WHERE subject_id='sub'",),
            'removed subject link': ("DELETE FROM statement_subject WHERE statement_id='s-2'",),
            'written form': (f"UPDATE kb_lexical_form SET written_form='main spindle',normalized='main spindle',{at} WHERE form_id='l-part'",),
            'moved meaning': (f"UPDATE kb_meaning SET entity_id='part',{at} WHERE meaning_id='m-other'",),
            'removed written form': ("DELETE FROM kb_meaning_form WHERE form_id='l-other'",),
            'earlier row time': ("UPDATE kb_fact SET object='copper plate',_last_updated_at='2025-06-01T00:00:00.000000Z' WHERE fact_id='f-011'",),
            'no row time': ("UPDATE kb_fact SET object='zinc plate',_last_updated_at=NULL WHERE fact_id='f-012'",),
            'removed revision': ("DELETE FROM resource_revision WHERE revision=1",),
            'removed segment': ("DELETE FROM media_segment",),
            'resource without its statement': ("DELETE FROM source_statement WHERE statement_id='s-1'",),
        }
        for number, (name, statements) in enumerate(changes.items()):
            with self.subTest(name):
                self.write(*(text.replace('TIME', f'2026-02-01T00:00:{number:02}.654321Z') for text in statements))
                result = self.refresh()
                self.assertGreater(result['changed_documents'], 0)
                self.assertLess(result['documents_read'], 45)

    def test_a_change_without_a_written_form_keeps_the_names(self):
        self.write(f"UPDATE kb_fact SET object='brass gasket',_last_updated_at='{NEW}' WHERE fact_id='f-007'")
        with patch('discovery.form_rows', side_effect=AssertionError('the refresh read the written forms')):
            build_index(self.path, self.index)
        self.write(f"UPDATE kb_lexical_form SET written_form='axle',_last_updated_at='{NEW}' WHERE form_id='l-part'")
        self.refresh()

    def test_an_interrupted_refresh_keeps_the_earlier_index_and_the_next_one_completes(self):
        before = content(self.index)
        self.write(*(f"UPDATE kb_fact SET object='brass {n}',_last_updated_at='{NEW}' WHERE fact_id='f-{n:03}'" for n in range(9)))
        real = search_index._documents

        def broken(*args, **more):
            for number, row in enumerate(real(*args, **more)):
                if number == 4:
                    raise KeyboardInterrupt
                yield row
        with patch.object(search_index, '_documents', broken), self.assertRaises(KeyboardInterrupt):
            build_index(self.path, self.index)
        self.assertEqual(content(self.index), before)
        # A process that ends in the middle leaves a journal. The next program restores the earlier state from it.
        program = ("import os,sys;sys.path.insert(0,sys.argv[1])\nimport search_index as s\nreal=s.ChangedWords.store\n"
                   "def end(self,*rest):\n real(self,*rest);self.index.execute('PRAGMA cache_spill=1');self.index.execute('PRAGMA cache_size=1')\n"
                   " self.index.execute(\"INSERT INTO search_state VALUES('large',hex(zeroblob(900000)))\");os._exit(9)\n"
                   "s.ChangedWords.store=end\ns.build_index(sys.argv[2],sys.argv[3])")
        ended = subprocess.run([sys.executable, '-B', '-c', program, str(ROOT / 'kb'), str(self.path), str(self.index)], timeout=60)
        self.assertEqual(ended.returncode, 9)
        self.assertEqual(content(self.index), before)
        self.refresh(most=9)

    def test_a_file_that_replaced_the_source_gives_its_changed_records(self):
        """A program such as git writes a file with another inode. The row times still prove the unchanged rows."""
        other = self.root / 'other.sqlite3'
        create(other)
        with closing(sqlite3.connect(other)) as db, db:
            db.execute(f"UPDATE kb_fact SET object='brass gasket',_last_updated_at='{NEW}' WHERE fact_id='f-007'")
        os.replace(other, self.path)
        self.refresh(most=1)
        # A time without a part of a second can name two writes, so such a row of another file is read again.
        create(other)
        with closing(sqlite3.connect(other)) as db, db:
            stamp(db, '2026-01-01T00:00:00Z')
        os.replace(other, self.path)
        self.refresh(read='every document')
        create(other)
        with closing(sqlite3.connect(other)) as db, db:
            stamp(db, '2026-01-01T00:00:00Z')
            db.execute("UPDATE kb_fact SET object='tin lid' WHERE fact_id='f-009'")
        os.replace(other, self.path)
        self.refresh(read='every document')

    def test_the_cases_without_a_proof_read_every_document(self):
        change = f"UPDATE kb_fact SET object=object||' lid',_last_updated_at='{NEW}' WHERE fact_id='f-007'"
        for statement in ("DELETE FROM search_state WHERE key='source_rows'", "UPDATE search_state SET value='5' WHERE key='version'"):
            with self.subTest(statement):
                with closing(sqlite3.connect(self.index)) as index, index:
                    index.execute(statement)
                self.write(change)
                self.refresh(read='every document')
        self.write(f"UPDATE kb_fact SET object=object||' cap',_last_updated_at='{NEW}'")
        self.refresh(read='every document')        # more than half of the documents
        self.write('DROP TABLE statement_subject')
        self.refresh(read='every document')
        self.write('DROP TABLE subject_alias', 'CREATE TABLE subject_alias(subject_id TEXT,label TEXT,language TEXT)',
                   "INSERT INTO subject_alias VALUES('sub','Spans','en')")
        self.refresh(read='every document')

    def test_the_matches_keep_their_order_after_a_refresh(self):
        self.write(*(f"UPDATE kb_fact SET object='steel lid {n}',_last_updated_at='{NEW}' WHERE fact_id='f-{n:03}'" for n in range(0, 40, 7)))
        with closing(sqlite3.connect(self.path)) as source:
            build_index(self.path, None, self.FORMAT)
            build_index(self.path, self.index)
            complete = [[row[2:] for row in search_index.match_keys(source, 'x', dict(term=term, mode=mode))[0].rows]
                        for term, mode in (('steel', 'auto'), ('teel', 'substring'), ('steel bearing', 'question'), ('steel*', 'wildcard'))]
            with patch.object(search_index, '_cache_path', lambda _: self.index):
                refreshed = [[row[2:] for row in search_index.match_keys(source, 'x', dict(term=term, mode=mode))[0].rows]
                             for term, mode in (('steel', 'auto'), ('teel', 'substring'), ('steel bearing', 'question'), ('steel*', 'wildcard'))]
        self.assertEqual(refreshed, complete)
        self.assertGreater(len(complete[0]), 50)

    def test_the_argument_every_document_finds_a_row_without_a_new_row_time(self):
        self.write("UPDATE kb_fact SET object='brass gasket' WHERE fact_id='f-007'")
        result = build_index(self.path, self.index)
        self.assertEqual((result['read'], result['documents_read']), ('changed records', 0))
        self.assertIn('--every-document', result['not_compared'])
        self.assertIn('--every-document', build_index(self.path, self.index)['not_compared'])
        command = [sys.executable, '-B', str(ROOT / 'kb' / 'search_index.py'), 'build', '--db', str(self.path), '--index', str(self.index)]
        shown = subprocess.run([*command, '--every-document'], capture_output=True, text=True, timeout=60, check=True).stdout
        self.assertIn("'read': 'every document'", shown)
        self.assertIn("'changed_documents': 1", shown)
        self.assertNotIn('not_compared', shown)
        complete = self.root / 'complete.sqlite3'
        build_index(self.path, complete, self.FORMAT)
        self.assertEqual(content(self.index), content(complete))

    def test_the_index_keeps_no_work_table(self):
        with closing(sqlite3.connect(self.index)) as index, index:
            index.execute('CREATE TABLE search_refresh_seen(doc_key TEXT PRIMARY KEY)')       # an index of an earlier build
        self.write(f"UPDATE kb_fact SET object='lid',_last_updated_at='{NEW}' WHERE fact_id='f-007'")
        self.refresh(most=1)
        with closing(sqlite3.connect(self.index)) as index:
            self.assertEqual(index.execute("SELECT name FROM sqlite_schema WHERE name GLOB '*seen*' OR name GLOB '*changed*'").fetchall(), [])


class CompactRefresh(Refresh):
    """The same changes on an index in the compact format."""
    FORMAT = 'compact'


if __name__ == '__main__':
    unittest.main()

"""kb/duplicate_content.py on invented stores: one known second copy of each kind, and near copies that must not count."""
from contextlib import closing, redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb'), str(ROOT / 'tests')) if entry not in sys.path]

import duplicate_content
import kb_stats_readers as readers
from test_kb_stats import empty_store, execute

SHA = {name: hashlib.sha256(name.encode()).hexdigest() for name in 'abc'}
RDF_TYPE = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#type'


def item(value, language):
    return {'@value': value, '@language': language}


def store_with_copies(path):
    """One second copy of each kind. Each comment names the near copy beside it."""
    empty_store(path)
    fact = 'INSERT INTO kb_fact(fact_id,subject,predicate,object,object_kind,language,origin,passage_id) VALUES(?,?,?,?,?,?,?,?)'
    facts = [
        ('f-label', 'ex:Pump', 'rdfs:label', 'Pump', 'literal', 'en'),
        ('f-label-fr', 'ex:Pump', 'rdfs:label', 'Pump', 'literal', 'fr'),           # another language
        ('f-label-other', 'ex:Valve', 'rdfs:label', 'Pump', 'literal', 'en'),       # another entity
        ('f-text', 'ex:Pump', 'kb:usedAs', 'Pump', 'literal', 'en'),                # no label predicate
        ('f-definition', 'ex:Pump', 'skos:definition', 'Moves a liquid.', 'literal', 'en'),
        ('f-definition-other', 'ex:Pump', 'skos:definition', 'Moves a liquid', 'literal', 'en'),    # another text
        ('f-type', 'ex:Pump', RDF_TYPE, 'owl:Class', 'entity', None),
        ('f-type-more', 'ex:joins', 'rdf:type', 'owl:TransitiveProperty', 'entity', None),          # states more than the kind
    ]
    execute(
        path,
        "INSERT INTO source_document(document_id,issuer,title) VALUES('d','Office','Pump guide')",
        "INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES"
        "('e1','d','1','guide',''),('e2','d','2','guide','')",
        "INSERT INTO document_section(section_id,edition_id,locator) VALUES('s1','e1','1'),('s1#more','e1','2'),('s2','e2','1')",
        "INSERT INTO kb_domain(domain_id,label) VALUES('dom','Domain')",
        "INSERT INTO kb_namespace(prefix,iri) VALUES('rdf','http://www.w3.org/1999/02/22-rdf-syntax-ns#')",
        "INSERT INTO kb_entity(entity_id,kind) VALUES('ex:Pump','class'),('ex:Valve','class'),('ex:joins','object_property')",
        # p2 repeats the place of p1. p3 and p4 are two texts of one place. p5 has the locator of p1 in another edition.
        *[("INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,span_sha256) VALUES(?,?,?,?,?)", row) for row in (
            ('p1', 's1', 0, 'pumps.owl:7', None), ('p2', 's1#more', 0, 'pumps.owl:7', None),
            ('p3', 's1#more', 1, 'page 4', SHA['a']), ('p4', 's1#more', 2, 'page 4', SHA['b']),
            ('p5', 's2', 0, 'pumps.owl:7', None), ('p6', 's1', 1, 'pumps.ttl:9', SHA['c']))],
        *[("INSERT INTO kb_meaning(meaning_id,entity_id,domain_id,definition,authority,passage_id,definitions,examples) "
           "VALUES(?,?,'dom',?,'domain_passage','p1',?,?)", (meaning, entity, text, json.dumps(items), json.dumps(examples)))
          for meaning, entity, text, items, examples in (
              ('m-pump', 'ex:Pump', 'Moves a liquid.', [item('Moves a liquid.', 'en')], []),
              ('m-valve', 'ex:Valve', '', [], []),
              ('m-joins', 'ex:joins', '', [], [item('A pipe joins two pumps.', 'en')]))],       # an example is content
        "INSERT INTO kb_lexical_form(form_id,written_form,language,normalized) VALUES('l1','Pump','en','pump'),('l2','Valve','en','valve')",
        "INSERT INTO kb_meaning_form(meaning_id,form_id,form_type) VALUES('m-pump','l1','canonical'),('m-valve','l2','canonical')",
        *[(fact, (*row, 'asserted', 'p1')) for row in facts],
        "INSERT INTO src_fact_passage(fact_id,passage_id) VALUES('f-type','p6'),('f-label','p2')",        # p2 has the file of p1
        "INSERT INTO acquisition_receipt(edition_id,url,sha256,bytes,content_type,retrieved) VALUES"
        f"('e1','','{SHA['a']}',1,'text/html','2026-01-01'),('e2','','{SHA['a']}',1,'text/html','2026-01-01')",
        ("INSERT INTO src_edition_evidence(edition_id,source_sha256,registration_sha256,language,rights_json,acquisition_json) "
         "VALUES('e1',?,?,'en','{}','{}')", (SHA['b'], SHA['c'])),
        # The replaced table holds one row of the present table and one row of its own.
        'CREATE TABLE entity(entity_id TEXT PRIMARY KEY,kind TEXT)',
        "INSERT INTO entity VALUES('ex:Pump','class'),('ex:Old','class')",
    )
    return path


COPIES = {'label_facts': ['f-label'], 'definition_facts': ['f-definition'], 'definition_columns': ['m-pump'], 'type_facts': ['f-type'],
          'passages_of_one_place': ['p1'], 'texts_of_one_place': ['p3'], 'section_texts': ['s1', 's1#more'],
          'meanings_without_content': ['m-valve'], 'files_of_one_edition': ['e1'], 'digests_of_one_edition': ['e1'],
          'facts_of_two_files': ['f-type'], 'earlier_tables': [['entity', 'ex:Pump']]}


class DuplicateContent(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = store_with_copies(Path(work.name).resolve() / 'pumps.sqlite3')

    def parts(self, result):
        return {part['id']: part for kind in result['kinds'] for part in kind['parts']}

    def test_each_kind_counts_its_copy_and_no_near_copy(self):
        parts = self.parts(duplicate_content.report(self.path))
        self.assertEqual({name: [row['record'] for row in part['examples']] for name, part in parts.items()}, COPIES)
        self.assertEqual({name: part['count'] for name, part in parts.items()},
                         {**dict.fromkeys(COPIES, 1), 'section_texts': 3})
        self.assertEqual({row['id'] for row in duplicate_content.report(self.path)['kinds']}, set(duplicate_content.KINDS))
        self.assertEqual(parts['label_facts']['examples'][0]['also'], ['m-pump'])
        self.assertEqual(parts['passages_of_one_place']['examples'][0]['also'], ['p2'])
        self.assertEqual(parts['facts_of_two_files']['examples'][0]['also'], ['pumps.owl', 'pumps.ttl'])
        self.assertEqual((parts['label_facts']['text_bytes'], parts['definition_columns']['text_bytes']), (4, 15))
        self.assertEqual((parts['section_texts']['text_bytes'], parts['meanings_without_content']['text_bytes']), (2 + 2 * 7, None))
        table = parts['earlier_tables']['tables'][0]
        self.assertEqual((table['table'], table['rows'], table['repeated_rows'], table['own_rows']), ('entity', 2, 1, 1))

    def test_rows_and_bytes_of_each_table_and_index(self):
        found = {item['name']: item for item in duplicate_content.report(self.path)['tables']}
        with closing(sqlite3.connect(self.path)) as db:
            for name in ('kb_fact', 'src_source_passage', 'kb_meaning', 'entity'):
                self.assertEqual(found[name]['rows'], db.execute(f'SELECT count(*) FROM {name}').fetchone()[0], name)
            self.assertEqual(found['kb_fact_object']['rows'], 8)
            stored = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type IN ('table','index') AND rootpage>0")}
            pages, size = (db.execute(f'PRAGMA {name}').fetchone()[0] for name in ('page_count', 'page_size'))
        self.assertLessEqual(stored, found.keys())
        self.assertEqual(sum(item['bytes'] for item in found.values()), pages * size)

    def test_the_rows_of_a_table_with_inner_pages(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE large(key TEXT PRIMARY KEY,value TEXT)')
            db.execute('CREATE TABLE keyed(key TEXT PRIMARY KEY,value TEXT) WITHOUT ROWID')
            for name in ('large', 'keyed'):
                db.executemany(f'INSERT INTO {name} VALUES(?,?)', [(f'{number:05}', 'x' * 90) for number in range(5000)])
        found = {item['name']: item for item in duplicate_content.report(self.path)['tables']}
        self.assertEqual([found[name]['rows'] for name in ('large', 'keyed', 'sqlite_autoindex_large_1')], [5000] * 3)

    def test_the_shared_counts_equal_the_counts_of_kb_stats(self):
        execute(self.path, *["INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,"
                             f"acquisition) VALUES('t{number}','s1','definition','One text','','','active','x')" for number in range(3)],
                "INSERT INTO source_document(document_id,issuer,title) VALUES('d2','office','PUMP guide ')",
                f"INSERT INTO src_source_passage(passage_id,section_id,ordinal,locator,span_sha256) VALUES('p7','s2',1,'page 9','{SHA['a']}')")
        shared = {row['id']: row for row in duplicate_content.report(self.path)['shared']}
        with closing(readers.Reader(self.path, as_of=None)) as reader:
            for metric in readers.METRICS:
                if metric.id in readers.DUPLICATES:
                    self.assertEqual(shared[metric.id]['count'], readers.read_metric(reader, metric, 'exact', False)['value'])
        self.assertEqual({name: row['count'] for name, row in shared.items()},
                         dict(duplicate_passages=1, duplicate_statements=2, duplicate_documents=1))
        self.assertEqual(shared['duplicate_passages']['examples'], [dict(record='p3', also=['p7'])])

    def test_the_count_of_examples_has_a_default_and_all(self):
        execute(self.path, *[("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES(?,?,'rdf:type','owl:Class',"
                              "'asserted','p1')", (f'g{number:03}', f'x:{number}')) for number in range(150)],
                *[("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", (f'x:{number}',)) for number in range(150)])
        for examples, count in ((duplicate_content.EXAMPLES, 100), (None, 151), (3, 3), (0, 0)):
            part = self.parts(duplicate_content.report(self.path, examples))['type_facts']
            self.assertEqual((len(part['examples']), part['examples_total'], part['count']), (count, 151, 151))
        self.assertIn('3 of 151 examples. `--examples all` gives each one.',
                      duplicate_content.text(duplicate_content.report(self.path, 3)))

    def test_a_store_without_the_tables_of_a_kind_gives_the_other_kinds(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('DROP TABLE kb_lexical_form')
        parts = self.parts(duplicate_content.report(self.path))
        self.assertEqual((parts['label_facts']['count'], parts['label_facts']['reason']), (None, 'no_relation'))
        self.assertEqual(parts['type_facts']['count'], 1)

    def test_the_command_reads_one_file_and_changes_nothing(self):
        before = self.path.read_bytes(), sorted(path.name for path in self.path.parent.iterdir())
        output = io.StringIO()
        with redirect_stdout(output):
            code = duplicate_content.main([str(self.path), '--json', '--examples', 'all'])
        result = json.loads(output.getvalue())
        self.assertEqual((code, result['format'], result['unchanged']), (0, 'duplicate-content', True))
        self.assertEqual((self.path.read_bytes(), sorted(path.name for path in self.path.parent.iterdir())), before)
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(duplicate_content.main([str(self.path)]), 0)
        self.assertIn('`f-label`, also `m-pump`', output.getvalue())
        for arguments in ([], ['a', 'b'], [str(self.path), '--examples', 'some']):
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                duplicate_content.main(arguments)
        with redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(duplicate_content.main([str(self.path.with_name('absent.sqlite3'))]), 3)
        self.assertIn('absent', errors.getvalue())


if __name__ == '__main__':
    unittest.main()

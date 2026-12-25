"""add and remove-added of kb/rdfimport.py on invented data."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
import collection_store
import ontology
import rdfimport
import row_write

HEAD = ('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:owl="http://www.w3.org/2002/07/owl#" '
        'xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#" xmlns:skos="http://www.w3.org/2004/02/skos/core#" '
        'xmlns:x="http://example.org/x#">')
BODY = '''
<owl:Class rdf:about="http://example.org/x#a">
  <rdfs:label xml:lang="en">Widget failure</rdfs:label>
  <skos:altLabel xml:lang="en">Gadget fault</skos:altLabel>
  <skos:altLabel xml:lang="en"> Widget failure </skos:altLabel>
  <skos:altLabel xml:lang="fr">panne de bidule</skos:altLabel>
  <skos:altLabel xml:lang="en">WF</skos:altLabel>
  <x:partOf rdf:resource="http://example.org/x#b"/>
  <x:term><rdf:Description><x:text xml:lang="en">gizmo stop</x:text></rdf:Description></x:term>
</owl:Class>
<owl:Class rdf:about="http://example.org/x#b"><skos:altLabel xml:lang="en">assembly</skos:altLabel></owl:Class>
<rdf:Description rdf:about="http://example.org/x#m1" xmlns:s="https://w3id.org/sssom/">
  <s:subject_id rdf:resource="http://example.org/x#a"/><s:object_id rdf:resource="http://example.org/y#1"/>
  <s:predicate_id rdf:resource="http://www.w3.org/2004/02/skos/core#broadMatch"/><x:method>manual</x:method>
</rdf:Description>
<rdf:Description rdf:about="http://example.org/x#absent"><skos:altLabel>lost</skos:altLabel></rdf:Description>
</rdf:RDF>'''


class AddTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        self.db, self.file = str(root / 'k.sqlite3'), root / 'x.rdf'
        self.file.write_text(HEAD + BODY)
        db = ontology.open_db(self.db, 'init')
        ontology.create(db)
        with db:
            row_write.write(db, 'source_document', ('doc:x', 'publisher', 'x'))
            row_write.write(db, 'document_edition', ('ed:x', 'doc:x', '1', 'standard', 'x'))
            row_write.write(db, 'document_section', ('sec:x', 'ed:x', 'whole document'))
            row_write.write(db, 'kb_domain', ('d', 'd', None, None))
        db.close()
        rdfimport.write(self.db, self.file, 'sec:x', 'd')

    def rows(self, sql):
        db = sqlite3.connect(self.db)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def state(self):
        return [self.rows(f'SELECT count(*) FROM {t}')[0][0] for t in (
            'kb_lexical_form', 'kb_meaning_form', 'kb_meaning', 'kb_fact', 'src_source_passage', 'document_section')]

    def names(self):
        return sorted(self.rows('SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf JOIN '
                                'kb_lexical_form f USING(form_id)'))

    def test_names_once_and_removal(self):
        before = self.state()
        first = rdfimport.add(self.db, self.file, 'sec:x', 'r1', 'd')
        self.assertEqual(first['counts']['names_held'], 1)
        self.assertEqual(first['counts']['names_of_absent_subjects'], 1)
        self.assertEqual(self.names(), [('Gadget fault', 'en', 'synonym'), ('WF', 'en', 'abbreviation'),
                                        ('Widget failure', 'en', 'canonical'), ('assembly', 'en', 'synonym'),
                                        ('panne de bidule', 'fr', 'synonym')])
        after = self.state()
        for run in ('r1', 'r2'):
            self.assertEqual(rdfimport.add(self.db, self.file, 'sec:x', run, 'd')['records'], {})
        self.assertEqual(self.state(), after)
        rdfimport.remove_added(self.db, 'r1')
        self.assertEqual(self.state(), before)
        self.assertEqual(self.rows('PRAGMA foreign_key_check'), [])

    def test_a_file_with_another_writer_gets_no_record_and_a_named_cause(self):
        rdfimport.add(self.db, self.file, 'sec:x', 'r1', 'd')
        collection_store.writer_file(self.db).write_text(json.dumps(dict(
            format=collection_store.WRITER, version=1, collection='widgets', writer='postgresql', generation=1, state='done')))
        before = Path(self.db).read_bytes()
        for name, call in (('write', lambda: rdfimport.write(self.db, self.file, 'sec:x', 'd')),
                           ('add', lambda: rdfimport.add(self.db, self.file, 'sec:x', 'r2', 'd')),
                           ('remove-added', lambda: rdfimport.remove_added(self.db, 'r1'))):
            with self.subTest(name), self.assertRaisesRegex(collection_store.StoreFault, 'PostgreSQL is the writer of the collection widgets'):
                call()
        self.assertTrue(Path(self.db).read_bytes() == before, 'the file changed')

    def test_facts_path_and_dry_run(self):
        before = self.state()
        predicates = [rdfimport.parse_predicate('http://example.org/x#partOf=fact'),
                      rdfimport.parse_predicate('<http://example.org/x#term>/<http://example.org/x#text>=synonym')]
        dry = rdfimport.add(self.db, self.file, 'sec:x', 'r', 'd', predicates, dry_run=True)
        self.assertEqual(dry['records'], {'forms': 1, 'facts': 1})
        self.assertEqual(self.state(), before)
        rdfimport.add(self.db, self.file, 'sec:x', 'r', 'd', predicates)
        self.assertIn(('gizmo stop', 'en', 'synonym'), self.names())
        rdfimport.remove_added(self.db, 'r')
        self.assertEqual(self.state(), before)

    def test_mapping_keeps_its_predicate(self):
        before = self.state()
        result = rdfimport.add(self.db, self.file, 'sec:x', 'm', 'd', mappings=True)
        self.assertEqual(result['counts']['mapping_ends_without_entity'], 1)
        self.assertEqual(self.rows("SELECT predicate,object,annotations FROM kb_fact WHERE predicate='skos:broadMatch'"),
                         [('skos:broadMatch', 'http://example.org/y#1', '{"method":"manual"}')])
        self.assertEqual(rdfimport.add(self.db, self.file, 'sec:x', 'm', 'd', mappings=True)['records'], {})
        rdfimport.remove_added(self.db, 'm')
        self.assertEqual(self.state(), before)

    def test_a_fact_of_another_edition_gets_a_further_support(self):
        db = ontology.open_db(self.db, 'load')
        with db:
            row_write.write(db, 'document_edition', ('ed:z', 'doc:x', '2', 'standard', 'z'))
            row_write.write(db, 'document_section', ('sec:z', 'ed:z', 'whole document'))
        db.close()
        rdfimport.add(self.db, self.file, 'sec:x', 'm', 'd', mappings=True)
        second = rdfimport.add(self.db, self.file, 'sec:z', 'n', 'd', mappings=True)
        self.assertEqual(second['records'], {'facts': 1})
        supports = "SELECT count(*) FROM src_fact_passage JOIN kb_fact USING(fact_id) WHERE predicate='skos:broadMatch'"
        self.assertEqual(self.rows(supports), [(2,)])
        self.assertEqual(rdfimport.add(self.db, self.file, 'sec:z', 'n', 'd', mappings=True)['records'], {})
        fact = self.rows("SELECT fact_id FROM kb_fact WHERE predicate='skos:broadMatch'")[0][0]
        self.assertEqual(rdfimport.remove_added(self.db, 'm')['kept'], [fact])      # the first source of the fact goes
        self.assertEqual(self.rows(supports), [(1,)])
        self.assertEqual(self.rows("SELECT section_id,annotations FROM kb_fact JOIN src_source_passage USING(passage_id) "
                                   "WHERE predicate='skos:broadMatch'"), [('sec:z#add:n', '{"method":"manual"}')])
        self.assertEqual(self.rows('PRAGMA foreign_key_check'), [])
        rdfimport.add(self.db, self.file, 'sec:x', 'm', 'd', mappings=True)
        self.assertEqual(rdfimport.remove_added(self.db, 'm')['kept'], [fact])      # a further source of the fact goes
        self.assertEqual(rdfimport.remove_added(self.db, 'n')['kept'], [])
        self.assertEqual(self.rows("SELECT 1 FROM kb_fact WHERE predicate='skos:broadMatch'"), [])

    def test_records_that_disagree_stay_beside_the_present_ones(self):
        rdfimport.add(self.db, self.file, 'sec:x', 'm', 'd', mappings=True)
        other = self.file.with_name('y.rdf')
        other.write_text(HEAD + BODY.replace('core#broadMatch', 'core#exactMatch').replace('altLabel', 'prefLabel', 2))
        reply = rdfimport.add(self.db, other, 'sec:x', 'p', 'd')
        a = 'http://example.org/x#a'
        self.assertEqual(reply['beside'], [dict(entity=a, language='en', present='Widget failure', added='Gadget fault')])
        self.assertIn(('Gadget fault', 'en', 'synonym'), self.names())
        reply = rdfimport.add(self.db, other, 'sec:x', 'q', 'd', mappings=True)
        self.assertEqual(reply['beside'], [dict(subject=a, object='http://example.org/y#1', present=['skos:broadMatch'],
                                                added='skos:exactMatch')])
        self.assertEqual(self.rows("SELECT predicate FROM kb_fact WHERE predicate GLOB 'skos:*Match' ORDER BY 1"),
                         [('skos:broadMatch',), ('skos:exactMatch',)])


if __name__ == '__main__':
    unittest.main()

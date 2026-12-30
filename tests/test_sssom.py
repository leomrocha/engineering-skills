"""Tests of the SSSOM import: the SSSOM/TSV reader (metadata block and rows) and the SSSOM/RDF reader of kb/sssom.py,
the facts and annotations of kb/table_import.py mapping_record and the schema sssom of kb/build.py step import.
The fixture files of tests/fixtures/sssom are example files of the SSSOM project (tests/fixtures/sssom/README.md)."""
import contextlib
from contextlib import closing
from datetime import date
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import acquire  # noqa: E402
import build  # noqa: E402
import extract  # noqa: E402
import ontology  # noqa: E402
import sssom  # noqa: E402
import table_import  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'sssom'
FOODIE = 'SSSOM-C002_examples--embedded--foodie-inc-2022-05-01.sssom.tsv'
SCOPE = 'SSSOM-C009_examples--schema--cardinality-scope-predicate+object_source.sssom.tsv'
EXTENSIONS = 'SSSOM-C022_examples--schema--extension-slots.sssom.tsv'
LITERALS = 'SSSOM-C025_examples--schema--literals.sssom.tsv'
NO_TERM = 'SSSOM-C028_examples--schema--no_term_found.sssom.tsv'
PIPES = 'SSSOM-C029_examples--schema--pipe-escaping.sssom.tsv'
RECORD_IDS = 'SSSOM-C031_examples--schema--record-ids.sssom.tsv'
PRE_STANDARD = 'SSSOM-C081_tests--data--pre-standard-rdf.ttl'
RECORD_NODE = 'SSSOM-C090_tests--data--record-id-as-node.ttl'
STANDARD = 'SSSOM-C097_tests--data--standard-rdf.ttl'
SCHEMA_TTL = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
              '@prefix sssom: <https://w3id.org/sssom/> .\n'
              'sssom:MappingSet a owl:Class .\n')
TSV_HEAD = ('# curie_map:\n#   A: https://example.org/a/\n#   B: https://example.org/b/\n'
            '# mapping_set_id: https://example.org/sets/t\n')
MIXED_TTL = ('@prefix owl: <http://www.w3.org/2002/07/owl#> .\n'
             '@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'
             '@prefix skos: <http://www.w3.org/2004/02/skos/core#> .\n'
             '@prefix sssom: <https://w3id.org/sssom/> .\n'
             '@prefix A: <https://example.org/a/> .\n'
             '@prefix B: <https://example.org/b/> .\n'
             'A:1 a owl:Class ; rdfs:label "one" .\n'
             '<https://example.org/sets/m> a sssom:MappingSet ;\n'
             '  sssom:mappings [ a owl:Axiom ; owl:annotatedSource A:1 ; owl:annotatedProperty skos:exactMatch ;\n'
             '    owl:annotatedTarget B:1 ;\n'
             '    sssom:mapping_justification <https://w3id.org/semapv/vocab/LexicalMatching> ] .\n')


class SssomImportTest(unittest.TestCase):
    """One fixture file through kb/extract.py and kb/table_import.py into a new knowledge base."""

    def errors(self):
        """The error lines without the line of the entities without a kind."""
        return [line for line in table_import.read_errors(self.out) if line['record'] != 'kb_entity.kind']

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.db = self.tmp / 'kb.sqlite3'
        ontology.open_db(self.db, 'init').close()
        with closing(ontology.open_db(self.db, 'load')) as db, db:
            db.execute("INSERT INTO kb_domain(domain_id,label) VALUES ('general','general')")
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES ('doc:t','x','t')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES ('ed:t','doc:t','1','dataset','u')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES ('sec:t','ed:t','whole document')")
        self.out = self.tmp / 'out'

    def extract(self, name, text=None):
        if text is None:
            shutil.copy(FIXTURES / name, self.tmp / name)
        else:
            (self.tmp / name).write_text(text, encoding='utf-8')
        listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(listing, [dict(id='t', path=name)])
        return extract.main(listing, self.out)['files'][0]

    def run_import(self, name, text=None):
        item = self.extract(name, text)
        if extract.rdf_entry(item):
            self.assertTrue(sssom.is_mapping_set_file(self.tmp / name))
            result = table_import.import_sssom_rdf(self.db, self.out, item, {}, self.tmp / name, 'general')
        else:
            self.assertEqual(table_import.source_schema(self.out, item, self.tmp / name), 'sssom')
            result = table_import.import_source(self.db, self.out, item, {}, self.tmp, 'general', 'sssom')
        return result

    def facts(self):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return {(s, p, o, kind): json.loads(a) if a else None for s, p, o, kind, a in db.execute(
                'SELECT subject,predicate,object,object_kind,annotations FROM kb_fact')}

    def rows(self, sql, *parameters):
        with closing(ontology.open_db(self.db, 'read')) as db:
            return db.execute(sql, parameters).fetchall()

    def test_metadata_block_goes_to_the_header_and_gives_no_row(self):
        item = self.extract(FOODIE)
        [table] = item['table']
        self.assertEqual((table['rows'], table['read']), (5, 5))
        self.assertIn('columns: subject_id, subject_label, predicate_id, object_id, object_label, '
                      'mapping_justification, author_id, object_source_version, mapping_date, confidence, comment',
                      table['header'])
        metadata = sssom.table_metadata(item)[FOODIE]
        self.assertEqual(metadata['curie_map']['KF_FOOD'], 'https://kewl-foodie.inc/food/')
        self.assertEqual(metadata['mapping_set_id'], 'https://w3id.org/sssom/tutorial/example1.sssom.tsv')
        [first] = [row for row in extract.read_row_file(self.out / item['rows'])][:1]
        self.assertEqual(first['locator'], FOODIE + ' {"row":1}')
        self.assertEqual(dict(first['columns'])['subject_id'], 'KF_FOOD:F001')

    def test_tsv_mapping_gives_one_fact_with_the_other_slots_as_annotations(self):
        result = self.run_import(FOODIE)
        self.assertEqual((result['rows'], result['failed']), (5, 0))
        annotations = self.facts()[('KF_FOOD:F001', 'skos:exactMatch', 'FOODON:00002473', 'entity')]
        self.assertEqual(annotations['mapping_justification'], 'semapv:ManualMappingCuration')
        self.assertEqual(annotations['confidence'], 0.95)
        self.assertEqual(annotations['author_id'], ['orcid:0000-0002-7356-1779'])
        self.assertEqual(annotations['mapping_date'], '2022-05-02')
        self.assertEqual(annotations['mapping_set_id'], 'https://w3id.org/sssom/tutorial/example1.sssom.tsv')
        # Propagation: the set gives subject_source and object_source, and no row holds a value in these slots.
        self.assertEqual((annotations['subject_source'], annotations['object_source']),
                         ('KF_FOOD:DB', 'wikidata:Q55118395'))
        self.assertNotIn('subject_label', annotations)
        self.assertEqual(self.rows("SELECT iri FROM kb_entity WHERE entity_id='KF_FOOD:F001'"),
                         [('https://kewl-foodie.inc/food/F001',)])
        forms = self.rows("SELECT m.entity_id,f.written_form,f.language FROM kb_meaning m JOIN kb_meaning_form mf "
                          "USING(meaning_id) JOIN kb_lexical_form f USING(form_id) WHERE m.entity_id IN "
                          "('KF_FOOD:F001','FOODON:00002473')")
        self.assertEqual(sorted(forms), [('FOODON:00002473', 'apple (whole)', 'und'), ('KF_FOOD:F001', 'apple', 'und')])

    def test_propagated_multi_valued_slot_of_the_set(self):
        self.run_import(SCOPE)
        for annotations in self.facts().values():
            self.assertEqual(annotations['cardinality_scope'], ['object_source', 'predicate_id'])

    def test_extension_slots_stay_in_the_annotations(self):
        self.run_import(EXTENSIONS)
        annotations = self.facts()[('ORGENT:0001', 'skos:closeMatch', 'COMENT:0011', 'entity')]
        self.assertEqual((annotations['ext_bar'], annotations['ext_baz'], annotations['ext_undeclared_baz']),
                         ('111', 'ORGENT:BAZ_0001', 'BAZ A'))

    def test_multi_valued_cell_splits_at_each_pipe_without_a_backslash(self):
        self.run_import(PIPES)
        facts = self.facts()
        self.assertEqual(facts[('ORGENT:0001', 'skos:closeMatch', 'COMENT:0011', 'entity')]['author_label'],
                         ['Alice|Bob', 'Charlie'])
        self.assertEqual(facts[('ORGENT:0002', 'skos:closeMatch', 'COMENT:0011', 'entity')]['author_label'],
                         ['Alice\\Bob', 'Charlie\\', 'David\\|Eve\\'])

    def test_literal_mapping_gives_a_literal_fact_on_the_entity_of_the_other_side(self):
        result = self.run_import(LITERALS)
        self.assertEqual((result['rows'], result['failed']), (4, 0))
        facts = self.facts()
        annotations = facts[('COMENT:0011', table_import.SSSOM_RECORD, 'alice', 'literal')]
        self.assertEqual((annotations['predicate_id'], annotations['subject_label'], annotations['subject_type']),
                         ('skos:closeMatch', 'alice', 'rdfs literal'))
        self.assertFalse([key for key in facts if key[1] == 'skos:closeMatch'])

    def test_no_term_found_gives_no_direct_triple_and_no_entity(self):
        self.run_import(NO_TERM)
        facts = self.facts()
        self.assertIn(('HP:0009124', 'skos:exactMatch', 'MP:0000003', 'entity'), facts)
        annotations = facts[('HP:0000411', table_import.SSSOM_RECORD, sssom.NO_TERM_FOUND, 'literal')]
        self.assertEqual((annotations['predicate_id'], annotations['object_id']),
                         ('skos:exactMatch', sssom.NO_TERM_FOUND))
        self.assertEqual(annotations['mapping_provider'], 'https://w3id.org/sssom/core_team')
        self.assertNotIn(('HP:0000411', 'skos:exactMatch', sssom.NO_TERM_FOUND, 'entity'), facts)
        self.assertEqual(self.rows('SELECT entity_id FROM kb_entity WHERE entity_id=?', sssom.NO_TERM_FOUND), [])
        self.assertEqual(self.rows("SELECT language FROM kb_fact WHERE object=?", sssom.NO_TERM_FOUND), [(None,)])

    def test_two_records_of_one_triple_keep_the_annotations_of_each_record(self):
        result = self.run_import(RECORD_IDS)
        self.assertEqual((result['rows'], result['failed']), (3, 0))
        annotations = self.facts()[('HP:0008551', 'skos:exactMatch', 'MP:0000018', 'entity')]
        self.assertEqual([(item['record_id'], item['mapping_justification'])
                          for item in annotations[table_import.RECORDS]],
                         [('RI:0000002', 'semapv:LexicalMatching'), ('RI:0000003', 'semapv:ManualMappingCuration')])
        self.assertEqual(self.errors(), [])

    def test_two_negated_mappings_of_one_pair_keep_both_records(self):
        text = (TSV_HEAD + 'subject_id\tpredicate_id\tpredicate_modifier\tobject_id\tmapping_justification\n'
                'A:1\tskos:exactMatch\tNot\tB:1\tsemapv:ManualMappingCuration\n'
                'A:1\tskos:broadMatch\tNot\tB:1\tsemapv:ManualMappingCuration\n')
        result = self.run_import('n.sssom.tsv', text)
        self.assertEqual((result['rows'], result['failed']), (2, 0))
        facts = self.facts()
        self.assertEqual(list(facts), [('A:1', table_import.SSSOM_RECORD, 'B:1', 'entity')])
        records = facts[('A:1', table_import.SSSOM_RECORD, 'B:1', 'entity')][table_import.RECORDS]
        self.assertEqual(sorted(item['predicate_id'] for item in records), ['skos:broadMatch', 'skos:exactMatch'])
        self.assertEqual({item['predicate_modifier'] for item in records}, {'Not'})

    def test_literal_object_gives_a_literal_fact_on_the_subject(self):
        text = (TSV_HEAD + 'subject_id\tpredicate_id\tobject_label\tobject_type\tmapping_justification\n'
                'A:1\tskos:exactMatch\tone\trdfs literal\tsemapv:ManualMappingCuration\n')
        result = self.run_import('o.sssom.tsv', text)
        self.assertEqual((result['rows'], result['failed']), (1, 0))
        annotations = self.facts()[('A:1', table_import.SSSOM_RECORD, 'one', 'literal')]
        self.assertEqual((annotations['predicate_id'], annotations['object_label']), ('skos:exactMatch', 'one'))

    def test_records_without_an_entity_or_a_slot_fail(self):
        text = (TSV_HEAD + 'subject_id\tsubject_label\tsubject_type\tpredicate_id\tobject_id\tobject_label\t'
                'object_type\n'
                '\tx\trdfs literal\tskos:exactMatch\t\ty\trdfs literal\n'
                'A:1\t\t\t\tB:1\t\t\n'
                '\tz\t\tskos:exactMatch\tB:2\t\t\n'
                'A:3\t\t\tskos:exactMatch\tB:3\t\t\n')
        result = self.run_import('e.sssom.tsv', text)
        self.assertEqual((result['rows'], result['failed']), (4, 3))
        reasons = {error['record'].split(' ')[-1]: error['reason'].removesuffix('. ' + table_import.ROW_EFFECT)
                   for error in self.errors()}
        self.assertEqual(reasons, {
            '{"row":1}': 'a mapping with a literal or sssom:NoTermFound on each side: no entity for the fact',
            '{"row":2}': 'no value of the column predicate_id',
            '{"row":3}': 'no value of the column subject_id'})
        self.assertEqual(list(self.facts()), [('A:3', 'skos:exactMatch', 'B:3', 'entity')])

    def test_new_import_with_other_annotations_changes_the_stored_fact(self):
        name = 'c.sssom.tsv'
        row = 'subject_id\tpredicate_id\tobject_id\tconfidence\nA:1\tskos:exactMatch\tB:1\t{}\n'
        self.run_import(name, TSV_HEAD + row.format('0.7'))
        self.assertEqual(self.facts()[('A:1', 'skos:exactMatch', 'B:1', 'entity')]['confidence'], 0.7)
        result = self.run_import(name, TSV_HEAD + row.format('0.95'))
        self.assertEqual(result['changed_annotations'], 1)
        self.assertEqual(self.facts()[('A:1', 'skos:exactMatch', 'B:1', 'entity')]['confidence'], 0.95)
        [error] = self.errors()
        self.assertEqual(error['record'], name + ' {"row":1}')
        self.assertIn('fact A:1 skos:exactMatch B:1: the new import gives other annotations', error['reason'])
        self.assertIn('"confidence":0.7', error['reason'])
        result = self.run_import(name, TSV_HEAD + row.format('0.95'))
        self.assertEqual(result['changed_annotations'], 0)
        self.assertEqual(self.errors(), [])

    def test_rdf_triples_outside_the_mapping_set_give_one_line_of_the_error_document(self):
        result = self.run_import('mixed.ttl', MIXED_TTL)
        self.assertEqual((result['rows'], result['failed'], result['skipped_triples']), (1, 0, 2))
        self.assertEqual(list(self.facts()), [('A:1', 'skos:exactMatch', 'B:1', 'entity')])
        [error] = self.errors()
        self.assertEqual(error['record'], 'mixed.ttl')
        self.assertTrue(error['reason'].startswith('2 triples outside the SSSOM mapping set nodes'))

    def test_hash_lines_without_a_yaml_mapping_stay_csv_records(self):
        (self.tmp / 'h.csv').write_text('#a,b\n1,2\n', encoding='utf-8')
        self.assertEqual(extract.metadata_block(self.tmp / 'h.csv'), (0, None))
        item = self.extract('h.csv', '#a,b\n1,2\n')
        [table] = item['table']
        self.assertEqual(table['rows'], 1)
        self.assertIn('columns: #a, b', table['header'])
        self.assertFalse([line for line in table['header'] if line.startswith(extract.METADATA_HEADER)])

    def test_missing_pyyaml_gives_a_note(self):
        with mock.patch.object(extract, '_yaml_available', return_value=False), \
                mock.patch.dict(sys.modules, {'yaml': None}):
            item = self.extract(FOODIE)
        self.assertIn(extract.YAML_MISSING_NOTE, item['notes'])

    def test_rdf_negated_mapping_gives_no_direct_triple(self):
        result = self.run_import(STANDARD)
        self.assertEqual((result['rows'], result['failed'], result['skipped_triples']), (1, 0, 0))
        facts = self.facts()
        self.assertEqual(list(facts), [('ORGENT:0001', table_import.SSSOM_RECORD, 'COMENT:0011', 'entity')])
        self.assertEqual(list(facts.values())[0], {
            'confidence': 0.7, 'mapping_cardinality': '1:1', 'mapping_date': '2025-10-27',
            'mapping_justification': 'semapv:ManualMappingCuration',
            'mapping_set_id': 'https://example.org/sets/standard-rdf', 'predicate_id': 'skos:closeMatch',
            'predicate_modifier': 'Not', 'subject_type': 'owl class'})
        self.assertEqual(self.rows("SELECT locator FROM src_source_passage WHERE section_id='sec:t'"),
                         [(STANDARD + ' {"mapping":1}',)])
        forms = self.rows("SELECT m.entity_id,f.written_form FROM kb_meaning m JOIN kb_meaning_form mf "
                          "USING(meaning_id) JOIN kb_lexical_form f USING(form_id)")
        self.assertEqual(sorted(forms), [('COMENT:0011', 'alpha'), ('ORGENT:0001', 'alice')])

    def test_rdf_record_id_node_gives_a_direct_triple(self):
        self.run_import(RECORD_NODE)
        self.assertEqual(self.facts(), {('ORGENT:0001', 'skos:closeMatch', 'COMENT:0011', 'entity'): {
            'mapping_justification': 'semapv:ManualMappingCuration', 'record_id': 'mymaps:0001',
            'mapping_set_id': 'https://example.org/sets/standard-rdf'}})


class SssomRdfFormsTest(unittest.TestCase):
    def test_pre_standard_rdf_gives_the_slots_of_the_standard_rdf(self):
        [(standard_set, standard)] = sssom.rdf_mappings(FIXTURES / STANDARD)
        [(pre_set, pre)] = sssom.rdf_mappings(FIXTURES / PRE_STANDARD)
        self.assertEqual(standard_set.slots(standard), pre_set.slots(pre))

    def test_an_rdf_file_without_a_mapping_set_node_is_no_mapping_set_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'schema.ttl'
            path.write_text(SCHEMA_TTL, encoding='utf-8')
            self.assertFalse(sssom.is_mapping_set_file(path))
            with self.assertRaises(ValueError):
                sssom.rdf_mappings(path)
        self.assertTrue(sssom.is_mapping_set_file(FIXTURES / RECORD_NODE))

    def test_split_values(self):
        self.assertEqual(sssom.split_values('a|b||c'), ['a', 'b', 'c'])
        self.assertEqual(sssom.split_values('a\\|b'), ['a|b'])


class SssomBuildTest(unittest.TestCase):
    """kb/build.py step import with an SSSOM/TSV file and an SSSOM/RDF file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # The build takes the default folder of the Docling extractions $PWD/_local/sources/NAME: the working
        # directory self.tmp keeps it in the temporary folder.
        self.enterContext(contextlib.chdir(self.tmp))
        (self.tmp / 'src').mkdir()
        shutil.copy(FIXTURES / NO_TERM, self.tmp / 'src' / 'm.tsv')
        shutil.copy(FIXTURES / STANDARD, self.tmp / 'src' / 'r.ttl')
        self.listing = self.tmp / 'sources.jsonl'
        acquire.write_source_list(self.listing, [dict(id='m', path='src/m.tsv'), dict(id='r', path='src/r.ttl')])
        self.db = self.tmp / 'kb.sqlite3'
        keys = json.loads((ROOT / 'kb' / 'ontology-engineering' / 'kb.json').read_text())
        keys.pop('extractions', None)
        (self.tmp / 'kb.json').write_text(json.dumps(keys))
        (self.tmp / 'checks.json').write_text(json.dumps({'as_of': date.today().isoformat()}))
        self.out = self.tmp / 'out'
        self.out.mkdir()
        result = dict(language=None, sure=False, by='agent', reason='the sample holds codes and short labels only')
        (self.out / build.LANGUAGE_RESULT).write_text(json.dumps({'sources': {'m': result, 'r': result}}))

    def test_step_import_reads_the_tsv_rows_and_the_rdf_mapping_set_with_the_schema_sssom(self):
        state = build.build(self.db, self.listing, self.out, 3, language_check='log')
        self.assertEqual({item['id']: schema for item, _, _, schema in build.import_entries(self.out, self.listing)},
                         {'m': 'sssom', 'r': 'sssom'})
        record = state['records']['import']
        self.assertEqual(sorted(record['files']), ['m', 'r'])
        self.assertEqual(record['rows'], {'m': {'rows': 2, 'failed': 0}, 'r': {'rows': 1, 'failed': 0}})
        with closing(ontology.open_db(self.db, 'read')) as db:
            facts = set(db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='asserted' AND "
                                   "passage_id IN (SELECT passage_id FROM src_source_passage WHERE section_id IN "
                                   "('sec:m','sec:r'))"))
        self.assertEqual(facts, {('HP:0009124', 'skos:exactMatch', 'MP:0000003'),
                                 ('HP:0000411', table_import.SSSOM_RECORD, sssom.NO_TERM_FOUND),
                                 ('ORGENT:0001', table_import.SSSOM_RECORD, 'COMENT:0011')})


if __name__ == '__main__':
    unittest.main()

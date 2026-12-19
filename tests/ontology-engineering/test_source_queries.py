"""Probe section membership, support obligations and unknowns with independent examples."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_competency_queries as cq  # noqa: E402


FACT = 'current_fact(subject,predicate,object,passage_id)'
CITATION = 'passage_citation(passage_id,title)'
LABEL = 'entity_label(entity_id,label,form_type,language)'


def labels(**names):
    return [(key, value, 'canonical', 'en') for key, value in names.items()]


class SourceQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.queries = cq.read_blocks()
        cls.db = cq.ontology.open_db(cq.DB, 'read')
        cls.addClassCleanup(cls.db.close)
        cls.db.execute('PRAGMA query_only=ON')

    def check(self, key, tables, expected):
        """Shadow only the views this query reads. Keep every input local to one statement."""
        sql = self.queries['CQ-OC-' + key]['sql']
        bindings, ctes = [], []
        for header, records in tables.items():
            values = []
            for row in records:
                values.append('(' + ','.join('?' for _ in row) + ')')
                bindings.extend(row)
            ctes.append(header + ' AS (VALUES ' + ','.join(values) + ')')
        statement = 'WITH ' + ', '.join(ctes) + (', ' + sql[5:] if sql.startswith('WITH ') else ' ' + sql)
        actual = [row[0] for row in self.db.execute(statement, bindings)]
        self.assertEqual(actual, expected, key)

    def test_compare_representations_only_within_the_same_method_and_group(self):
        group = 'oc:methodGroupRepresentation'
        uses = 'oc:methodUsesRepresentation'
        tables = {
            CITATION: [('m', 'METHONTOLOGY: sample'), ('x', 'Another method')],
            LABEL: labels(c='Concept branch', v='Verb branch', other='Other branch'),
            FACT: [('glossary', 'oc:methodTermKind', 'concepts', 'm'),
                   ('glossary', 'oc:methodTermKind', 'verbs', 'm'),
                   ('c', group, 'one', 'm'), ('v', group, 'two', 'm'), ('other', group, 'three', 'm'),
                   ('c', uses, 'C', 'm'), ('v', uses, 'V', 'm'), ('other', uses, 'C', 'm'),
                   ('other', uses, 'V', 'm'), ('v', uses, 'C', 'x'), ('c', uses, 'V', 'x'),
                   ('c', uses, 'both', 'm'), ('v', uses, 'both', 'm')],
        }
        self.check('05b', tables, ['C'])
        self.check('05c', tables, ['V'])
        self.check('05d', tables, ['both'])
        tables[FACT].pop()
        self.check('05d', tables, [])
        tables[LABEL].append(('c', 'Verb branch', 'canonical', 'en'))
        self.check('05d', tables, [])

    def test_kind_uses_a_whole_word_synonym_in_the_same_english_meaning(self):
        label = 'entity_label(entity_id,label,form_type,language,meaning_id)'
        tables = {
            CITATION: [('m', 'Ontology Development 101: sample')],
            FACT: [('region', 'oc:methodRequiredKind', 'kind', 'm')],
            label: [('region', 'Bourgogne region', 'canonical', 'en', 'place'),
                    ('kind', 'guide individual', 'canonical', 'en', 'type'),
                    ('kind', 'divid', 'synonym', 'en', 'type'),
                    ('kind', 'guide', 'synonym', 'en', 'book'),
                    ('kind', 'guide', 'synonym', 'fr', 'type')],
        }
        self.check('19c', tables, ['guide individual'])
        tables[label].append(('kind', 'individual', 'synonym', 'en', 'type'))
        self.check('19c', tables, ['individual'])

    def test_require_mandatory_support_for_syntax(self):
        for key in ('98', '103'):
            with self.subTest(question=key):
                tables = {
                    FACT: [('optional', 'rdf:type', 'syntax', 'doc'),
                           ('required', 'rdf:type', 'syntax', 'doc'),
                           ('tools', 'may', 'optional', 'doc')],
                    CITATION: [('doc', 'OWL 2 Document Overview')],
                    LABEL: labels(syntax='concrete syntax', tools='all OWL 2 tools', must='must support',
                                  optional='Other', required='Example'),
                }
                self.check(key, tables, [])
                tables[FACT].append(('tools', 'must', 'required', 'doc'))
                self.check(key, tables, ['Example'])

    def test_distinguish_unknown_consequent_from_explicit_assertions(self):
        tables = {
            CITATION: [('doc', 'SWRL: sample')],
            LABEL: labels(term='empty consequent', predicate='treats', value='false'),
            FACT: [('term', 'other', 'value', 'doc')],
        }
        self.check('108', tables, [])
        tables[FACT] = [('term', 'predicate', 'value', 'doc')]
        self.check('108', tables, ['yes'])
        tables[FACT] = [('n', 'owl:sourceIndividual', 'term', 'doc'),
                        ('n', 'owl:targetIndividual', 'value', 'doc'),
                        ('n', 'owl:assertionProperty', 'predicate', 'doc')]
        self.check('108', tables, ['no'])

    def test_rule_subclass_needs_a_heading_in_the_requested_document(self):
        self.check('84', {
            FACT: [('sh:OneRule', 'rdfs:subClassOf', 'sh:Rule', 'src'),
                   ('sh:OtherRule', 'rdfs:subClassOf', 'sh:Rule', 'src')],
            'passage_citation(title,summary)': [
                ('SHACL Advanced Features', 'Section "8.9 One Rules" of SHACL Advanced Features'),
                ('Other', 'Section "8.1 Other Rules" of Other')],
        }, ['One rules'])

    def test_comment_cannot_establish_closed_shape_membership(self):
        self.check('38d', {
            FACT: [('sh:other', 'rdfs:comment', 'closed', 'src'),
                   ('sh:other', 'rdfs:domain', 'sh:Shape', 'src'),
                   ('sh:example', 'rdfs:domain', 'sh:Shape', 'src')],
            'passage_citation(passage_id,title,summary)': [('src', 'SHACL', 'Section "4.8.1 sh:example" of SHACL')],
            'current_entity(entity_id,iri,kind)': [('sh:example', 'good', 'datatype_property'),
                                                   ('sh:other', 'bad', 'object_property')],
        }, ['good'])

    def test_collection_includes_members_and_excludes_other_classes(self):
        self.check('120', {
            FACT: [('a', 'rdfs:seeAlso', 'rdf:Container', 'doc'),
                   ('rdf:New', 'rdf:type', 'rdf:Container', 'doc'),
                   ('rdf:Other', 'rdf:type', 'rdf:OtherClass', 'doc')],
            CITATION: [('doc', 'RDF 1.1 Semantics')],
            LABEL: labels(a='rdf collection'),
        }, ['rdf:Container', 'rdf:New'])


if __name__ == '__main__':
    unittest.main()

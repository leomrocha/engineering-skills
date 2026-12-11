"""Lexicon checks of kind sql (group lexicon of kb/checks.json), function gate_sql, the gate check source.lexicon,
command sql-checks and the exception of lexical nodes in the view fact_unknown_term. The fixtures follow the
OntoLex-Lemon model: lexicons (lime), lexical entries, forms and senses (ontolex), translations (vartrans)."""
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
from test_ontology import P3, new_db  # noqa: E402
from test_ontology_iteration4 import GateFixture  # noqa: E402

CHECKS = json.loads((ROOT / 'kb' / 'checks.json').read_text(encoding='utf-8'))
SQL_CHECKS = [c for c in CHECKS['checks'] if c.get('kind') == 'sql']
LEXICON_SETS = [c['set'] for c in SQL_CHECKS if c.get('group') == 'lexicon']
ENTRY_KEYS = {'id', 'section', 'kind', 'group', 'set', 'title', 'tables', 'sql', 'pass_when'}


def fact(s, p, o, **more):
    return dict(triple=[s, p, o], object_kind=more.pop('object_kind', 'entity'), passage_id=P3, **more)


def entry(lexicon, key, written, tag, entity, kind='ontolex:LexicalEntry'):
    e, f, s = f'ex:{key}', f'ex:{key}-form', f'ex:{key}-sense'
    return [fact(lexicon, 'lime:entry', e), fact(e, 'rdf:type', kind), fact(e, 'ontolex:canonicalForm', f),
            fact(f, 'rdf:type', 'ontolex:Form'), fact(f, 'ontolex:writtenRep', written, object_kind='literal', language=tag),
            fact(e, 'ontolex:sense', s), fact(s, 'rdf:type', 'ontolex:LexicalSense'), fact(s, 'ontolex:reference', entity)]


def lexicon(lexicon_id, tag):
    return [fact(lexicon_id, 'rdf:type', 'lime:Lexicon'),
            fact(lexicon_id, 'lime:language', tag, object_kind='literal', datatype='xsd:language')]


VOCABULARY = [('ontolex:LexicalEntry', 'class'), ('ontolex:Form', 'class'), ('ontolex:LexicalSense', 'class'),
              ('ontolex:canonicalForm', 'object_property'), ('ontolex:writtenRep', 'datatype_property'),
              ('ontolex:sense', 'object_property'), ('ontolex:reference', 'object_property'), ('lime:Lexicon', 'class'),
              ('lime:entry', 'object_property'), ('lime:language', 'datatype_property'),
              ('vartrans:translation', 'object_property')]
GOOD = dict(
    namespaces={'ex': 'https://example.org/lexicon#', 'ontolex': 'http://www.w3.org/ns/lemon/ontolex#',
                'lime': 'http://www.w3.org/ns/lemon/lime#', 'vartrans': 'http://www.w3.org/ns/lemon/vartrans#'},
    entities=[dict(entity_id='ex:Inspection', kind='class'), dict(entity_id='ex:LexiconA', kind='individual'),
              dict(entity_id='ex:LexiconB', kind='individual')]
    + [dict(entity_id=i, kind=k, iri=None) for i, k in VOCABULARY],
    meanings=[dict(meaning_id='mI', entity_id='ex:Inspection', domain_id='general', authority='domain_passage',
                   definition='An inspection under test.', passage_id=P3)],
    forms=[dict(meaning_id='mI', written_form='inspection', language='en', form_type='canonical'),
           dict(meaning_id='mI', written_form='contrôle', language='fr', form_type='canonical')],
    facts=lexicon('ex:LexiconA', 'en') + lexicon('ex:LexiconB', 'fr')
    + entry('ex:LexiconA', 'a-inspection', 'inspection', 'en', 'ex:Inspection')
    + entry('ex:LexiconB', 'b-controle', 'contrôle', 'fr', 'ex:Inspection')
    + [fact('ex:a-inspection-sense', 'vartrans:translation', 'ex:b-controle-sense')])


def defect_fixture():
    bad = copy.deepcopy(GOOD)
    del bad['namespaces']['vartrans']
    bad['entities'].append(dict(entity_id='ex:Audit', kind='class'))
    bad['facts'] = [f for f in bad['facts'] if not (f['triple'][1] == 'lime:language' and f['triple'][0] == 'ex:LexiconB')]
    bad['facts'] += [
        fact('ex:LexiconB', 'lime:entry', 'ex:a-inspection'),                       # entry_in_two_lexicons
        fact('ex:LexiconC', 'rdf:type', 'lime:Lexicon'),                           # lexicon_language (0 literals)
        fact('ex:LexiconA', 'lime:entry', 'ex:a-bare'), fact('ex:a-bare', 'rdf:type', 'ontolex:Word'),  # no form, no sense
        fact('ex:a-bare2', 'rdf:type', 'ontolex:LexicalEntry'), fact('ex:a-bare2', 'ontolex:canonicalForm', 'ex:a-bare2-form'),
        fact('ex:a-bare2-form', 'rdf:type', 'ontolex:Form'),                        # form_without_language
        fact('ex:a-bare2-form', 'ontolex:writtenRep', 'audit', object_kind='literal'),
        fact('ex:orphan-sense', 'rdf:type', 'ontolex:LexicalSense'),                # sense_entry 0, sense_reference 0
        fact('ex:a-inspection-sense', 'ontolex:reference', 'ex:Audit'),             # sense_reference 2
        fact('ex:b-controle', 'ontolex:sense', 'ex:a-inspection-sense'),            # sense_entry 2
        fact('ex:a-inspection', 'vartrans:translation', 'ex:b-controle-sense'),     # translation_not_between_senses
        fact('ex:t1', 'rdf:type', 'vartrans:Translation'), fact('ex:t1', 'vartrans:source', 'ex:a-inspection-sense'),
    ]
    bad['facts'] += entry('ex:LexiconA', 'a-verification', 'vérification', 'fr', 'ex:Audit')  # entry_language_differs
    bad['facts'] += entry('ex:LexiconA', 'a-audit', 'audit', 'en', 'ex:Audit')                 # form_not_attached
    bad['facts'] += [fact('ex:a-audit-sense', 'vartrans:translation', 'ex:b-controle-sense'),  # translation_between_entities
                     fact('ex:a-audit-sense', 'vartrans:translation', 'ex:a-verification-sense')]
    bad['facts'] += entry('ex:LexiconA', 'a-check', 'check', 'en-GB', 'ex:Audit')
    bad['facts'] += [fact('ex:a-audit-sense', 'vartrans:translation', 'ex:a-check-sense')]     # translation_within_one_language
    return bad


def loaded(data):
    db = new_db()
    ontology.load(db, data)
    db.commit()
    return db


def first_cells(result, name):
    return sorted({row[0] for row in result[name]['items']})


def fact_ids(db, *triples):
    return sorted(db.execute('SELECT fact_id FROM kb_fact WHERE subject=? AND predicate=? AND object=?', t).fetchone()[0]
                  for t in triples)


class SqlCheckEntryTests(unittest.TestCase):
    """The entries of kind sql of kb/checks.json."""

    def test_each_entry_has_the_keys_a_unique_id_and_a_query_with_no_row_on_a_new_layer(self):
        self.assertEqual(len(LEXICON_SETS), 13)
        ids = [c['id'] for c in SQL_CHECKS]
        self.assertEqual(len(ids), len(set(ids)))
        db = new_db()
        for check in SQL_CHECKS:
            with self.subTest(check=check['id']):
                self.assertEqual(set(check), ENTRY_KEYS)
                self.assertEqual(check['id'], f"source.{check['group']}.{check['set']}")
                self.assertEqual(check['section'], 'source')
                self.assertEqual(db.execute(check['sql']).fetchall(), [])

    def test_no_query_holds_a_language_tag(self):
        for check in SQL_CHECKS:
            with self.subTest(check=check['id']):
                self.assertIsNone(re.search(r"'(en|fr|es|de|it|pt)'", check['sql']))

    def test_gate_sql_stops_for_a_group_without_a_check(self):
        with self.assertRaises(ValueError):
            ontology.gate_sql(new_db(), CHECKS, 'no-such-group')


class LexiconFixtureTests(unittest.TestCase):
    """gate_sql on the fixture without defect and on the fixture with defects."""

    def test_fixture_without_defect_gives_no_row(self):
        db = loaded(GOOD)
        result = ontology.gate_sql(db, CHECKS, 'lexicon')
        self.assertEqual({name: result[name]['count'] for name in LEXICON_SETS}, dict.fromkeys(LEXICON_SETS, 0))
        self.assertEqual(result['status'], 'COMPLETE')
        self.assertEqual(result['lexicon_namespace']['check'], 'source.lexicon.lexicon_namespace')
        nodes = {f'ex:{key}{suffix}' for key in ('a-inspection', 'b-controle') for suffix in ('', '-form', '-sense')}
        terms = {row[-1] for row in ontology.closure(db)['fact_unknown_term']['items']}
        self.assertEqual(terms & nodes, set())

    def test_fixture_with_defects_gives_the_expected_rows(self):
        db = loaded(defect_fixture())
        result = ontology.gate_sql(db, CHECKS, 'lexicon')
        expected = dict(
            lexicon_namespace=['vartrans'],
            lexicon_language=['ex:LexiconB', 'ex:LexiconC'],
            entry_in_two_lexicons=['ex:a-inspection'],
            entry_canonical_form=['ex:a-bare'],
            form_without_language=['ex:a-bare2-form'],
            entry_language_differs=['ex:a-verification'],
            entry_without_sense=['ex:a-bare', 'ex:a-bare2'],
            sense_entry=['ex:a-inspection-sense', 'ex:orphan-sense'],
            sense_reference=['ex:a-inspection-sense', 'ex:orphan-sense'],
            form_not_attached=['ex:a-audit-form', 'ex:a-check-form', 'ex:a-inspection-form', 'ex:a-verification-form',
                               'ex:b-controle-form'],
            translation_not_between_senses=sorted(
                ['ex:t1'] + fact_ids(db, ('ex:a-inspection', 'vartrans:translation', 'ex:b-controle-sense'))),
            translation_between_entities=fact_ids(
                db, ('ex:a-inspection-sense', 'vartrans:translation', 'ex:b-controle-sense'),
                ('ex:a-audit-sense', 'vartrans:translation', 'ex:b-controle-sense')),
            translation_within_one_language=fact_ids(
                db, ('ex:a-inspection-sense', 'vartrans:translation', 'ex:b-controle-sense'),
                ('ex:a-audit-sense', 'vartrans:translation', 'ex:a-check-sense')))
        self.assertEqual(sorted(expected), sorted(LEXICON_SETS))
        for name in LEXICON_SETS:
            with self.subTest(set=name):
                self.assertEqual(first_cells(result, name), expected[name])
        self.assertEqual(result['status'], 'INCOMPLETE')

    def test_translation_between_entities_needs_two_references(self):
        db = loaded(GOOD)
        self.assertEqual(ontology.gate_sql(db, CHECKS, 'lexicon')['translation_between_entities']['count'], 0)
        ontology.load(db, dict(entities=[dict(entity_id='ex:Audit', kind='class')],
                               facts=[fact('ex:b-controle-sense', 'ontolex:reference', 'ex:Audit')]))
        db.commit()
        self.assertEqual(ontology.gate_sql(db, CHECKS, 'lexicon')['translation_between_entities']['count'], 1)

    def test_region_subtag_fits_the_language_of_the_lexicon(self):
        data = copy.deepcopy(GOOD)
        for item in data['facts']:
            if item['triple'][:2] == ['ex:a-inspection-form', 'ontolex:writtenRep']:
                item['language'] = 'en-GB'
        db = loaded(data)
        self.assertEqual(ontology.gate_sql(db, CHECKS, 'lexicon')['entry_language_differs']['count'], 0)


class FactUnknownTermTests(unittest.TestCase):
    """The view fact_unknown_term excepts a fact subject with an asserted lexical type."""

    def test_view_excepts_a_typed_lexical_node_only(self):
        db = new_db()
        ontology.load(db, dict(
            namespaces=GOOD['namespaces'], entities=[dict(entity_id='ex:Inspection', kind='class')],
            facts=[fact('ex:sense1', 'rdf:type', 'ontolex:LexicalSense'),
                   fact('ex:sense1', 'ontolex:reference', 'ex:Inspection'),
                   fact('ex:untyped', 'ontolex:reference', 'ex:Inspection'),
                   fact('ex:word1', 'rdf:type', 'ontolex:Word')]))
        db.commit()
        terms = {row[0] for row in db.execute('SELECT term FROM fact_unknown_term')}
        self.assertNotIn('ex:sense1', terms)
        self.assertNotIn('ex:word1', terms)
        self.assertIn('ex:untyped', terms)
        self.assertIn('ontolex:Word', terms)
        self.assertIn('ontolex:reference', terms)


class LexiconGateTests(GateFixture, unittest.TestCase):
    """gate writes the check source.lexicon; command sql-checks runs one group."""

    def test_gate_writes_the_check_source_lexicon(self):
        out = ontology.gate(self.db, self.out, self.inputs)
        self.assertEqual(out['source']['lexicon']['status'], 'COMPLETE')
        written = json.loads((self.out / 'defects' / 'source.lexicon.json').read_text())
        self.assertEqual(written['check'], 'source.lexicon')
        self.assertEqual(sorted(written['lists']), sorted(LEXICON_SETS))

    def test_group_with_the_name_of_another_check_gives_the_status_error(self):
        entry = dict(SQL_CHECKS[0], id='source.closure.x', group='closure', set='x')
        self.write_checks(checks=[entry])
        out = ontology.gate(self.db, self.out, self.inputs)
        self.assertEqual(out['source']['closure']['status'], 'ERROR')
        self.assertIn('closure', out['source']['closure']['error'])

    def sql_checks(self, group, defects):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / 'ontology.py'), '--db', str(self.db),
                               '--checks', str(self.folder / 'checks.json'), 'sql-checks', group,
                               '--defects', str(defects)], capture_output=True, text=True, cwd=self.folder)

    def test_command_sql_checks_writes_the_defect_lists(self):
        defects = self.folder / 'lexicon.json'
        run = self.sql_checks('lexicon', defects)
        self.assertEqual(run.returncode, 0, run.stderr)
        output = json.loads(run.stdout)
        self.assertEqual(output['status'], 'COMPLETE')
        self.assertEqual(output['defects_file'], str(defects))
        self.assertEqual(output['options']['status'], 'STANDARD')
        for name in LEXICON_SETS:
            self.assertEqual(output[name]['count'], 0)
        written = json.loads(defects.read_text())
        self.assertEqual(sorted(written['lists']), sorted(LEXICON_SETS))

    def test_command_sql_checks_stops_for_an_unknown_group(self):
        run = self.sql_checks('no-such-group', self.folder / 'none.json')
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('no-such-group', run.stderr)
        self.assertFalse((self.folder / 'none.json').exists())


if __name__ == '__main__':
    unittest.main()

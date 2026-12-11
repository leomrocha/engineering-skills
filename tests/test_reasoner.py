"""OWL 2 RL reasoner of the build on fixture facts: one test for each kind of rule, and the marks of the derived facts
that depend on an incomplete record.

Fixture: tests/fixtures/reasoner_cases.json. Each test database is a new file of kb/ontology.py open_db (mode init)
in a temporary folder, with a checks.json that holds the key as_of. The tests run the build steps load-owl2rl and
reason of kb/build.py (run_step) on that file."""
from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import build  # noqa: E402
import ontology  # noqa: E402
import reasoning  # noqa: E402

FIXTURE = json.loads((ROOT / 'tests' / 'fixtures' / 'reasoner_cases.json').read_text(encoding='utf-8'))
AS_OF = FIXTURE['as_of']
PASSAGE = FIXTURE['passage_id']


def facts(triples):
    """Fact records of ontology.load for triples with an entity object, each with the fixture passage."""
    return [dict(triple=list(t[:3]), object_kind='entity', passage_id=PASSAGE) for t in triples]


def new_kb(folder):
    """A new database file in folder, with checks.json (key as_of) and the build step load-owl2rl. Result: the path."""
    folder = Path(folder)
    (folder / 'checks.json').write_text(json.dumps({'as_of': AS_OF}), encoding='utf-8')
    db = folder / 'kb.sqlite3'
    build.run_step('init', db, None, folder, None)
    build.run_step('load-owl2rl', db, None, folder, None)
    return db


def load(db, records):
    with closing(ontology.open_db(db, 'load')) as connection:
        ontology.load(connection, records)


def trace(connection, subject, predicate, obj):
    """The rule of the trace of the derived fact (subject, predicate, obj), or None. The object of kb:violates is a
    literal; each other object is an entity."""
    kind = 'literal' if predicate == reasoning.VIOLATION else 'entity'
    row = connection.execute(
        "SELECT t.rule_id FROM kb_fact f JOIN kb_fact_trace t USING(fact_id) WHERE f.subject=? AND f.predicate=? "
        "AND f.object=? AND f.object_kind=? AND f.origin='derived'", (subject, predicate, obj, kind)).fetchone()
    return row and row[0]


class RuleKindTests(unittest.TestCase):
    """One database with the asserted facts of each case and one run of the build step reason."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.db = new_kb(folder.name)
        load(cls.db, {'facts': facts([t for case in FIXTURE['cases'].values() for t in case['asserted']])})
        cls.summary = build.run_step('reason', cls.db, None, folder.name, None)
        cls.connection = ontology.open_db(cls.db, 'read')
        cls.addClassCleanup(cls.connection.close)

    def check_case(self, name):
        for subject, predicate, obj, rule in FIXTURE['cases'][name]['derived']:
            with self.subTest(fact=(subject, predicate, obj)):
                self.assertEqual(trace(self.connection, subject, predicate, obj), rule)

    def test_subclass_chain(self):
        self.check_case('subclass_chain')

    def test_subproperty_chain(self):
        self.check_case('subproperty_chain')

    def test_domain_and_range_types(self):
        self.check_case('domain_and_range')

    def test_inverse_property(self):
        self.check_case('inverse')

    def test_transitive_property(self):
        self.check_case('transitive')

    def test_symmetric_property(self):
        self.check_case('symmetric')

    def test_equivalent_classes(self):
        self.check_case('equivalent_classes')

    def test_inconsistency_detection(self):
        self.check_case('inconsistency')
        self.assertEqual(self.summary['inconsistencies'], len(FIXTURE['cases']['inconsistency']['derived']))
        self.assertEqual(self.summary['as_of'], AS_OF)
        self.assertEqual(self.connection.execute('SELECT as_of,inconsistencies FROM kb_reasoning_run').fetchall(),
                         [(AS_OF, self.summary['inconsistencies'])])


class DerivedFactMarkTests(unittest.TestCase):
    """View derived_fact_mark of kb/ontology.sql: a derived fact that depends on a meaning with the definition ""."""

    def build_kb(self, with_term):
        """A database with the fixture records of marks, and the term obo:IAO_0000123 when with_term is true."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = new_kb(folder.name)
        spec = FIXTURE['marks']
        entities = spec['entities'] + ([spec['term']] if with_term else [])
        meanings = [dict(meaning, domain_id='general', authority='domain_passage', passage_id=PASSAGE)
                    for meaning in spec['meanings']]
        load(db, {'domains': [{'domain_id': 'general', 'label': 'General'}], 'entities': entities,
                  'meanings': meanings, 'facts': facts(spec['asserted'])})
        build.run_step('reason', db, None, folder.name, None)
        connection = ontology.open_db(db, 'read')
        self.addCleanup(connection.close)
        ontology.use_as_of(connection, AS_OF)
        return connection

    def marks(self, connection, triple):
        """The rows (entity_id, meaning_id, definition_mark, case_id) of derived_fact_mark for the fact triple."""
        return sorted(set(connection.execute(
            'SELECT m.entity_id,m.meaning_id,m.definition_mark,m.case_id FROM derived_fact_mark m JOIN kb_fact f '
            'USING(fact_id) WHERE f.subject=? AND f.predicate=? AND f.object=?', triple).fetchall()))

    def test_derived_fact_of_an_incomplete_record_holds_the_mark_of_the_term(self):
        connection = self.build_kb(with_term=True)
        self.assertEqual(self.marks(connection, FIXTURE['marks']['marked']),
                         [('sc2:Pump', 'mng:sc2-pump', 'obo:IAO_0000123', None)])

    def test_derived_fact_of_an_incomplete_record_without_term_holds_the_case_of_the_gap(self):
        connection = self.build_kb(with_term=False)
        self.assertEqual(self.marks(connection, FIXTURE['marks']['marked']),
                         [('sc2:Pump', 'mng:sc2-pump', None, 'definition_missing')])

    def test_derived_fact_without_an_incomplete_record_has_no_mark(self):
        connection = self.build_kb(with_term=True)
        self.assertIsNotNone(trace(connection, *FIXTURE['marks']['unmarked']))
        self.assertEqual(self.marks(connection, FIXTURE['marks']['unmarked']), [])


if __name__ == '__main__':
    unittest.main()

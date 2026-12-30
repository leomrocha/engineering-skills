"""The state of the stored conclusions, the lists of OWL and the cardinalities that no rule reads. Every record is invented."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import gaps
import merge_kbs
import ontology
import rdfimport
import reasoning
import update_kbs
from test_consult import P, rule
from test_ontology import AS_OF, L, facts, new_db
from test_question_dates_and_conditions import at, base, number

S = 'psg:TEST-OD101-S3'
TYPE, V = 'rdf:type', reasoning.VIOLATION


def derived(db, *triple):
    return db.execute('SELECT 1 FROM current_fact WHERE subject=? AND predicate=? AND object=?', triple).fetchone() is not None


def ended(row):
    return dict(row, valid_until='2020-01-01')


class Lists(unittest.TestCase):
    """The three stored forms: rdf:first and rdf:rest, rdf:_n, and the members as direct values."""
    A, B = 'ex:A', 'ex:B'

    def forms(self, subject, predicate, *members):
        nodes = [f'ex:n{i}' for i in range(len(members))] + ['rdf:nil']
        first = [t for i, member in enumerate(members) for t in L(nodes[i], member, nodes[i + 1])]
        return dict(first=[(subject, predicate, nodes[0]), *first],
                    numbered=[(subject, predicate, 'ex:n0'), *(('ex:n0', f'rdf:_{i}', m) for i, m in enumerate(members, 1))],
                    direct=[(subject, predicate, m) for m in members])

    def run_facts(self, records):
        db = new_db()
        ontology.load(db, dict(facts=records))
        db.commit()
        return db, reasoning.reason(db, AS_OF)

    def test_an_intersection_needs_every_member_in_each_form(self):
        for form, triples in self.forms('ex:C', 'owl:intersectionOf', self.A, self.B).items():
            with self.subTest(form=form):
                db, _ = self.run_facts(facts(*triples, ('ex:x', TYPE, self.A), ('ex:x', TYPE, self.B), ('ex:y', TYPE, self.A)))
                self.assertEqual((derived(db, 'ex:x', TYPE, 'ex:C'), derived(db, 'ex:y', TYPE, 'ex:C')), (True, False))

    def test_a_list_with_an_ended_member_gives_no_conclusion_and_is_named(self):
        for form, triples in self.forms('ex:C', 'owl:intersectionOf', self.A, self.B).items():
            with self.subTest(form=form):
                rows = facts(*triples)
                last = next(i for i, r in enumerate(rows) if r['triple'][2] == self.B)
                rows[last] = ended(rows[last])
                db, summary = self.run_facts(rows + facts(('ex:x', TYPE, self.A)))
                self.assertFalse(derived(db, 'ex:x', TYPE, 'ex:C'))
                self.assertEqual([r['subject'] for r in summary['open_lists']], ['ex:C'])
                self.assertEqual(ontology.structure(db)['open_list']['count'], 1)

    def test_a_chain_needs_an_order(self):
        links = [('ex:a', 'ex:p', 'ex:b'), ('ex:b', 'ex:q', 'ex:c')]
        for form, triples in self.forms('ex:r', 'owl:propertyChainAxiom', 'ex:p', 'ex:q').items():
            with self.subTest(form=form):
                db, summary = self.run_facts(facts(*triples, *links))
                self.assertEqual(derived(db, 'ex:a', 'ex:r', 'ex:c'), form != 'direct')
                self.assertEqual(['no order' in r['reason'] for r in summary['open_lists']], [True] if form == 'direct' else [])

    def test_a_list_of_1002_members_is_read_to_its_end(self):
        members = [f'ex:M{i:04}' for i in range(1002)]
        triples = self.forms('ex:C', 'owl:intersectionOf', *members)['first']
        types = [('ex:all', TYPE, m) for m in members] + [('ex:most', TYPE, m) for m in members[:1001]]
        db, _ = self.run_facts(facts(*triples, *types))
        self.assertEqual((derived(db, 'ex:all', TYPE, 'ex:C'), derived(db, 'ex:most', TYPE, 'ex:C')), (True, False))

    def test_a_cyclic_list_ends_and_is_named(self):
        db, summary = self.run_facts(facts(('ex:C', 'owl:intersectionOf', 'ex:n0'), *L('ex:n0', self.A, 'ex:n1'), *L('ex:n1', self.B, 'ex:n0'),
                                           ('ex:x', TYPE, self.A), ('ex:x', TYPE, self.B)))
        self.assertFalse(derived(db, 'ex:x', TYPE, 'ex:C'))
        self.assertEqual(len(summary['open_lists']), 1)

    TURTLE = """@prefix ex: <http://e.org/> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Pump a owl:Class ; owl:equivalentClass [ a owl:Class ; owl:intersectionOf ( ex:Machine ex:Mover ) ] .
ex:Machine a owl:Class . ex:Mover a owl:Class .
ex:partOf a owl:ObjectProperty ; owl:propertyChainAxiom ( ex:on ex:in ) .
ex:on a owl:ObjectProperty . ex:in a owl:ObjectProperty .
ex:maker a owl:ObjectProperty, owl:FunctionalProperty .
ex:p1 a owl:NamedIndividual, ex:Machine, ex:Mover .
[] a owl:AllDifferent ; owl:distinctMembers ( ex:M1 ex:M2 ) .
[] a owl:Restriction ; owl:onProperty ex:mass ; owl:someValuesFrom <http://www.w3.org/2001/XMLSchema#decimal> .
"""

    def test_the_lists_of_an_imported_file_reach_the_rules(self):
        with tempfile.TemporaryDirectory() as folder:
            source, path = Path(folder) / 'pump.ttl', Path(folder) / 'kb.sqlite3'
            source.write_text(self.TURTLE)
            with closing(sqlite3.connect(path)) as target:
                new_db().backup(target)
            with closing(sqlite3.connect(path)) as db:
                section, = db.execute('SELECT section_id FROM document_section LIMIT 1').fetchone()
            rdfimport.write(path, source, section)
            with closing(ontology.open_db(path, 'load')) as db:
                ontology.use_as_of(db, AS_OF)
                e = 'http://e.org/'
                ontology.load(db, dict(facts=facts((e + 'p1', e + 'on', e + 'b'), (e + 'b', e + 'in', e + 'c'), (e + 'p1', e + 'maker', e + 'M1'), (e + 'p1', e + 'maker', e + 'M2'))))
                db.commit()
                summary = reasoning.reason(db, AS_OF)
                self.assertTrue(derived(db, e + 'p1', TYPE, e + 'Pump'))
                self.assertTrue(derived(db, e + 'p1', e + 'partOf', e + 'c'))
                self.assertEqual([c['status'] for c in summary['value_conflicts']], ['conflict'])
                # The file states a restriction on ex:mass and not that its values are entities.
                self.assertEqual(db.execute('SELECT kind FROM kb_entity WHERE entity_id=?', (e + 'mass',)).fetchone(), ('rdf_property',))


class ConditionsOfNumbers(unittest.TestCase):
    def test_equal_numbers_meet_an_equality_and_a_text_does_not(self):
        five = rule('five', [['?p', 'ex:size', '?s', 'literal']], ['?p', 'ex:state', 'ex:Five'], filters=[['?s', '=', 5]])
        other = rule('other', [['?p', 'ex:size', '?s', 'literal']], ['?p', 'ex:state', 'ex:Other'], filters=[['?s', '<>', 5]])
        for value, datatype, state in (('5', 'xsd:decimal', 'ex:Five'), ('5.0', 'xsd:decimal', 'ex:Five'), ('5.00', 'xsd:decimal', 'ex:Five'),
                                       ('5.01', 'xsd:decimal', 'ex:Other')):
            db = base([five, other], [(('ex:p', 'ex:size', value), dict(object_kind='literal', datatype=datatype))])
            reasoning.reason(db, AS_OF)
            self.assertEqual(db.execute("SELECT object FROM kb_fact WHERE predicate='ex:state'").fetchall(), [(state,)], value)

    def test_equal_conditions_in_two_spellings_leave_the_conflict(self):
        one = (('ex:limit', TYPE, 'owl:FunctionalProperty'), {})
        for first, second, count in ((20, 20.0, 1), (20, 60, 0), ('20 degC', '293.15 K', 1), (20, True, 0)):
            db = base([], [one, (('ex:p', 'ex:limit', '1'), number(1, **at(first))), (('ex:p', 'ex:limit', '2'), number(2, **at(second)))])
            summary = reasoning.reason(db, AS_OF)
            self.assertEqual((len(summary['value_conflicts']), len(summary['condition_differences'])), (count, 1 - count), (first, second))


class Cardinalities(unittest.TestCase):
    def check(self, predicate, value, datatype, count):
        records = [(('ex:R', 'owl:onProperty', 'ex:part'), {}), (('ex:p', TYPE, 'ex:R'), {}),
                   (('ex:R', predicate, value), dict(object_kind='literal', datatype=datatype)),
                   *((('ex:p', 'ex:part', f'part {i}'), dict(object_kind='literal')) for i in range(count))]
        db = base([], records)
        summary = reasoning.reason(db, AS_OF)
        rows = ontology.structure(db)['unchecked_restriction']['items']
        self.assertEqual(len(rows), len(summary['unchecked_restrictions']))
        return len(summary['value_conflicts']) + db.execute('SELECT count(*) FROM kb_fact WHERE predicate=? AND object LIKE ?', (V, 'owl2rl:cls-max%')).fetchone()[0], \
            [r['reason'] for r in summary['unchecked_restrictions']]

    def test_each_cardinality_is_read_or_named(self):
        for predicate, value, datatype, count, found in (
                ('owl:maxCardinality', '1', 'xsd:nonNegativeInteger', 2, True), ('owl:maxCardinality', '1', 'xsd:integer', 2, True),
                ('owl:maxCardinality', '01', 'xsd:nonNegativeInteger', 2, True), ('owl:maxCardinality', '1', 'xsd:decimal', 2, True),
                # The rule for the value 0 requires xsd:nonNegativeInteger. The run names the restriction in each other datatype.
                ('owl:maxCardinality', '0', 'xsd:nonNegativeInteger', 1, True),
                ('owl:maxCardinality', '0', 'xsd:integer', 1, 'no active rule reads this value'), ('owl:maxCardinality', '1', 'xsd:integer', 1, None),
                ('owl:maxCardinality', '2', 'xsd:nonNegativeInteger', 3, 'value above 1'), ('owl:maxCardinality', '1', 'xsd:string', 2, 'datatype that no rule reads'),
                ('owl:cardinality', '1', 'xsd:nonNegativeInteger', 2, 'minimum or exact cardinality')):
            with self.subTest(predicate=predicate, value=value, datatype=datatype):
                violations, reasons = self.check(predicate, value, datatype, count)
                self.assertEqual((violations > 0, reasons), (found is True, [found] if isinstance(found, str) else []))


class RunState(unittest.TestCase):
    PERMIT = rule('permit', [['?p', TYPE, 'ex:Crane']], ['?p', 'ex:may', 'ex:Lift'], [[['?p', 'ex:has', 'ex:Defect']]])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.path = Path(folder.name), Path(folder.name) / 'kb.sqlite3'
        with closing(sqlite3.connect(self.path)) as target:
            base([self.PERMIT], [(('ex:c1', TYPE, 'ex:Crane'), {})]).backup(target)

    def cli(self, *args, data=None):
        if data is not None:
            (self.folder / 'load.json').write_text(json.dumps(data))
            args = (*args, self.folder / 'load.json')
        done = subprocess.run([sys.executable, '-B', ROOT / 'kb/ontology.py', '--db', self.path, *map(str, args)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout), json.loads(done.stderr) if done.stderr.strip() else {}

    def stale(self):
        return [g for g in gaps.gaps(self.folder, dict(name='x', db='kb.sqlite3', kb='.', loop_dir='none'))['groups'] if g['kind'] == 'stale_reasoning']

    def state(self):
        with closing(ontology.open_db(self.path, 'read')) as db:
            return reasoning.explain(db, reasoning.fact_id('ex:c1', 'ex:may', 'ex:Lift'))['derivation']['freshness']

    def test_an_exception_after_the_run_makes_the_conclusion_stale(self):
        self.cli('reason', '--as-of', AS_OF)
        self.assertEqual((self.state(), self.stale()), ('current', []))
        defect = facts(('ex:c1', 'ex:has', 'ex:Defect'))
        reply, _ = self.cli('load', data=dict(facts=defect))
        self.assertEqual((reply['reasoning']['state'], reply['reasoning']['run_as_of']), ('stale', AS_OF))
        self.assertEqual(self.state(), 'stale')
        self.assertIn(reasoning.fact_id('ex:c1', 'ex:has', 'ex:Defect'), json.dumps(self.stale()))
        self.cli('reason', '--as-of', AS_OF)
        self.assertEqual(self.stale(), [])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE predicate='ex:may'").fetchone(), (0,))

    def test_a_withdrawn_ended_statement_makes_a_run_without_a_date_stale(self):
        ended_type = facts(('ex:c1', TYPE, 'ex:Crane'))[0] | dict(valid_from='2010-01-01', valid_until='2015-01-01')
        db = base([self.PERMIT], [((*ended_type['triple'],), {k: ended_type[k] for k in ('valid_from', 'valid_until')})])
        reasoning.reason(db, None)
        db.commit()
        goal = reasoning.fact_id('ex:c1', 'ex:may', 'ex:Lift')
        self.assertEqual((reasoning.changed_since_run(db)['state'], reasoning.ProofReader(db).derivation(goal)['freshness']), ('current', 'current'))
        premise = reasoning.fact_id('ex:c1', TYPE, 'ex:Crane')
        with db:
            ontology.end_support(db, premise, P, '2026-12-20')
        change, trace = reasoning.changed_since_run(db), reasoning.ProofReader(db).derivation(goal)
        self.assertEqual((change['state'], change['reasons']), ('stale', ['the assertions differ from the assertions of the run']))
        self.assertEqual((trace['as_of'], trace['freshness'], trace['mismatches']),
                         (None, 'stale', [dict(reason='premise withdrawn', premise_fact_id=premise)]))
        self.assertEqual(reasoning.reason(db, None)['derived'], 0)

    def test_a_run_of_an_earlier_evaluation_names_the_two_versions(self):
        db = base([self.PERMIT], [(('ex:c1', TYPE, 'ex:Crane'), {})])
        reasoning.reason(db, AS_OF)
        with db:
            db.execute('UPDATE kb_reasoning_run SET rule_digest=?', (reasoning.rule_digest(db, reasoning.active_rules(db, AS_OF), 3),))
        change = reasoning.changed_since_run(db)
        self.assertEqual(change['state'], 'stale')
        self.assertIn(f'used version 3 of the evaluation of the rules. The present version is {reasoning.EVALUATION}', change['reasons'][0])

    def test_a_merge_with_an_exception_names_the_stale_conclusions(self):
        self.cli('reason', '--as-of', AS_OF)
        other = self.folder / 'other.sqlite3'
        with closing(sqlite3.connect(other)) as target:
            base([], [(('ex:c1', 'ex:has', 'ex:Defect'), {})]).backup(target)
        for name in ('same', 'merge', 'update'):
            with self.subTest(name):
                into = self.folder / f'{name}-into.sqlite3'
                into.write_bytes(self.path.read_bytes())
                if name == 'update':
                    reply = update_kbs.update(into, other, '2000-01-01T00:00:00Z')
                else:
                    reply = merge_kbs.merge(into, other if name == 'merge' else self.copy_of())
                self.assertEqual(reply.get('reasoning', {}).get('state'), None if name == 'same' else 'stale')
                if name != 'same':
                    self.assertEqual(reply['reasoning']['run_as_of'], AS_OF)

    def copy_of(self):
        """A second file with the same records, made by the same loads."""
        path = self.folder / 'same.sqlite3'
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(path)) as target:
            source.backup(target)
        return path

    def test_a_run_of_an_earlier_version_has_no_known_state(self):
        self.cli('reason', '--as-of', AS_OF)
        with closing(sqlite3.connect(self.path)) as db, db:
            ontology.use_as_of(db, AS_OF)
            db.execute('ALTER TABLE kb_reasoning_run DROP COLUMN fact_digest')
        self.assertEqual(self.state(), 'unknown')
        self.cli('counts')
        self.cli('reason', '--as-of', AS_OF)
        self.assertEqual(self.state(), 'current')

    def test_a_query_names_the_conclusions_that_its_date_leaves_out(self):
        self.cli('reason', '--as-of', '2026-01-01')
        sql = "SELECT subject FROM current_fact WHERE predicate='ex:may'"
        rows, note = self.cli('--as-of', '2026-02-01', 'query', sql)
        self.assertEqual((rows, note['derived_facts']['run_as_of'], note['derived_facts']['as_of']), ([], '2026-01-01', '2026-02-01'))
        self.assertGreater(note['derived_facts']['count'], 0)
        rows, note = self.cli('--as-of', '2026-01-01', 'query', sql)
        self.assertEqual((rows, note), ([['ex:c1']], {}))
        with closing(sqlite3.connect(self.path)) as db, db:
            for table in ('kb_fact_premise', 'kb_fact_trace'):
                db.execute(f'DELETE FROM {table}')
            db.execute("DELETE FROM kb_fact WHERE origin='derived'")
            db.execute('DELETE FROM kb_reasoning_run')
        _, note = self.cli('--as-of', '2026-01-01', 'query', sql)
        self.assertIn('no reasoning run', note['derived_facts']['reason'])

    def test_a_question_without_a_date_reads_each_row_and_names_the_dated_ones(self):
        self.cli('load', data=dict(facts=[ended(facts(('ex:c0', TYPE, 'ex:Crane'))[0])]))
        rows, note = self.cli('query', "SELECT subject FROM current_fact WHERE predicate='rdf:type' AND object='ex:Crane' ORDER BY 1")
        self.assertEqual((rows, note['as_of'], note['dated']), ([['ex:c0'], ['ex:c1']], None, {'kb_fact': 1}))
        self.assertIn('No date was given', note['note'])
        rows, note = self.cli('missing-premises', 'ex:c0', 'ex:may', 'ex:Lift')
        self.assertEqual((rows[0]['missing'], [r['valid_until'] for r in note['dated']]), ([], ['2020-01-01']))
        rows, note = self.cli('--as-of', AS_OF, 'missing-premises', 'ex:c0', 'ex:may', 'ex:Lift')
        self.assertEqual((rows[0]['missing'], note), ([['ex:c0', TYPE, 'ex:Crane']], {}))

    def test_a_load_names_absent_values_and_unreadable_dates(self):
        with closing(sqlite3.connect(self.path)) as db:
            document, = db.execute('SELECT document_id FROM source_document LIMIT 1').fetchone()
        texts = ('2026-9-1', '01/09/2026', 'next year', '2026-13-01', '2026-02-30')
        rows = [dict(facts((f'ex:d{i}', TYPE, 'ex:Crane'))[0], valid_until=text) for i, text in enumerate(texts)]
        reply, _ = self.cli('load', data=dict(facts=rows, candidates=[dict(document_id=document, term='boom'), dict(document_id=document, term='jib', method='manual', count=3)]))
        self.assertEqual([r['text'] for r in reply['invalid_dates']], list(texts))
        self.assertEqual([(r['term'], r['absent']) for r in reply['absent_values']], [('boom', ['method', 'count'])])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT normalized,method,occurrences FROM tmp_build_term_candidate ORDER BY 1').fetchall(),
                             [('boom', None, None), ('jib', 'manual', 3)])
            self.assertEqual(db.execute('SELECT count(*) FROM kb_fact WHERE valid_until IS NOT NULL').fetchone(), (5,))
        self.assertEqual([g['count'] for g in gaps.gaps(self.folder, dict(name='x', db='kb.sqlite3', kb='.', loop_dir='none'))['groups'] if g['kind'] == 'invalid_date'], [5])


if __name__ == '__main__':
    unittest.main()

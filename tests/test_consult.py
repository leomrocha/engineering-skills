"""Apply invented rules to the observations of one task. Every database is new and holds invented rows."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import ontology
import reasoning
from test_ontology import AS_OF, facts, new_db

P = 'psg:TEST-OD101-S4'


def rule(name, body, head, negated=(), **fields):
    predicates = {triple[1] for group in negated for triple in group}
    return dict(dict(rule_id='kb:' + name, version=1, kind='kb', stratum=1 if negated else 0, condition=name + ' condition',
                     action=name + ' action', passage_id=P, body=body, head=head, negated=list(negated),
                     exceptions=[dict(negated_predicate=p, description='exception') for p in sorted(predicates)]), **fields)


RULES = [
    rule('mitigate', [['?i', 'rdf:type', 'ex:Incident']], ['?i', 'ex:needs', 'ex:Mitigation']),
    rule('second-team', [['?i', 'rdf:type', 'ex:Incident'], ['?i', 'ex:visibleTo', 'ex:Customer']], ['?i', 'ex:needs', 'ex:Commander']),
    rule('review', [['?i', 'ex:needs', 'ex:Commander']], ['?i', 'ex:needs', 'ex:Review']),
    rule('plan', [['?i', 'rdf:type', 'ex:Incident']], ['?i', 'kb:violates', 'kb:plan', 'literal'], [[['?i', 'ex:hasPlan', '?p']]]),
    rule('idle', [['?s', 'rdf:type', 'ex:Service']], ['?s', 'ex:state', 'ex:Idle'], [[['?r', 'ex:uses', '?s']]]),
    rule('mitigation-part', [['?i', 'ex:needs', '?m'], ['?m', 'ex:partOf', 'ex:Recovery']], ['?i', 'ex:needs', 'ex:Recovery']),
]


def base(reasoned=True):
    db = new_db()
    ontology.load(db, dict(
        entities=[dict(entity_id=e, kind='class') for e in ('ex:Incident', 'ex:Mitigation', 'ex:Service', 'ex:Customer')], rules=RULES,
        facts=facts(('ex:Outage', 'rdfs:subClassOf', 'ex:Incident'), ('ex:Queue', 'rdf:type', 'ex:Service'),
                    ('ex:part', 'rdf:type', 'owl:FunctionalProperty'))))
    if reasoned:
        reasoning.reason(db, AS_OF)
    db.commit()
    return db


def seen(ident, *triple, **fields):
    return dict(dict(id=ident, triple=list(triple), origin='log', evidence_id='log-1'), **fields)


OUTAGE = seen('o1', 'my:outage', 'rdf:type', 'ex:Outage')
VISIBLE = seen('o2', 'my:outage', 'ex:visibleTo', 'ex:Customer')


def triples(rows):
    return {tuple(row['triple']) for row in rows}


class ConsultTests(unittest.TestCase):
    def test_conclusion_names_its_rules_observations_and_source(self):
        result = consult.consult(base(), [OUTAGE, VISIBLE], AS_OF)
        self.assertFalse(result['stored_conclusions_used'])
        row = next(r for r in result['conclusions'] if r['triple'] == ['my:outage', 'ex:needs', 'ex:Review'])
        self.assertEqual((row['rule_id'], row['passage_id'], row['observations'], row['assumptions']), ('kb:review', P, ['o1', 'o2'], []))
        self.assertEqual(row['chain'][-1], 'kb:review')
        self.assertIn('kb:second-team', row['chain'])
        self.assertEqual(result['final_decision'], 'owner')

    def test_an_observation_that_no_rule_reads_is_named(self):
        color = seen('o3', 'my:outage', 'ex:color', 'red', object_kind='literal')
        other = seen('o4', 'my:outage', 'ex:visibleTo', 'ex:Operator')
        result = consult.consult(base(), [OUTAGE, VISIBLE, color, other], AS_OF)
        rows = {row['id']: row for row in result['unread_observations']}
        self.assertEqual(set(rows), {'o3', 'o4'})
        self.assertEqual((rows['o3']['triple'], rows['o3']['rules']), (['my:outage', 'ex:color', 'red'], []))
        self.assertEqual(rows['o3']['reason'], 'no active rule pattern reads the predicate ex:color')
        self.assertEqual(rows['o4']['rules'], ['kb:second-team'])
        self.assertIn('the entity ex:Operator', rows['o4']['reason'])

    def test_an_observation_that_a_rule_reads_has_no_unread_row(self):
        # ex:Outage reaches a rule through the class hierarchy, and ex:hasPlan stands in a negated part only.
        for observations in ([OUTAGE], [OUTAGE, VISIBLE], [OUTAGE, seen('o5', 'my:outage', 'ex:hasPlan', 'my:plan')],
                             [seen('o6', 'my:pump', 'ex:uses', 'my:queue')]):
            self.assertEqual(consult.consult(base(), observations, AS_OF)['unread_observations'], [], observations)

    def test_stored_conclusions_without_the_case_stay_out(self):
        result = consult.consult(base(), [OUTAGE], AS_OF)
        self.assertFalse([t for t in triples(result['conclusions'] + result['checks']) if t[0] == 'ex:Queue'])

    def test_assumption_marks_every_conclusion_that_needs_it(self):
        guess = seen('o2', *VISIBLE['triple'], origin='assumption', evidence_id=None)
        rows = {tuple(r['triple']): r['assumptions'] for r in consult.consult(base(), [OUTAGE, guess], AS_OF)['conclusions']}
        self.assertEqual(rows['my:outage', 'ex:needs', 'ex:Review'], ['o2'])
        self.assertEqual(rows['my:outage', 'ex:needs', 'ex:Mitigation'], [])

    def test_absent_record_gives_a_check_and_a_record_closes_it(self):
        result = consult.consult(base(), [OUTAGE], AS_OF)
        self.assertNotIn('kb:violates', {t[1] for t in triples(result['conclusions'])})
        self.assertEqual([(r['rule_id'], r['unless']) for r in result['checks']], [('kb:plan', [[['my:outage', 'ex:hasPlan', '?p']]])])
        closed = consult.consult(base(), [OUTAGE, seen('o3', 'my:outage', 'ex:hasPlan', 'my:plan')], AS_OF)
        self.assertEqual(closed['checks'], [])

    def test_question_names_the_missing_fact_of_the_task_only(self):
        result = consult.consult(base(), [OUTAGE], AS_OF)
        self.assertEqual([(q['rule_id'], q['missing'], q['would_conclude']) for q in result['questions']],
                         [('kb:second-team', [['my:outage', 'ex:visibleTo', 'ex:Customer']], ['my:outage', 'ex:needs', 'ex:Commander'])])

    def test_observation_withdraws_a_stored_conclusion(self):
        result = consult.consult(base(), [seen('o1', 'my:report', 'ex:uses', 'ex:Queue')], AS_OF)
        self.assertEqual(triples(result['withdrawn']), {('ex:Queue', 'ex:state', 'ex:Idle')})

    def test_conclusion_of_another_date_is_withdrawn(self):
        db = new_db()
        ontology.load(db, dict(rules=json.loads(json.dumps(RULES[:1] + [rule('again', [['?i', 'ex:burns', 'ex:Oil']], ['?i', 'ex:needs', 'ex:Foam'])])), facts=[
            dict(triple=['ex:fire', 'rdf:type', 'ex:Incident'], object_kind='entity', passage_id=P, valid_until='2026-09-01'),
            dict(triple=['ex:fire', 'ex:burns', 'ex:Oil'], object_kind='entity', passage_id=P, valid_until='2026-09-01'),
            # The run on 2026-06-01 concludes this ended assertion again.
            dict(triple=['ex:fire', 'ex:needs', 'ex:Foam'], object_kind='entity', passage_id=P, valid_until='2026-01-01')]))
        self.assertEqual(consult.consult(db, [OUTAGE], AS_OF)['stored_as_of'], None)
        db.commit()
        reasoning.reason(db, '2026-06-01')
        for day, gone in (('2026-06-01', set()), ('2026-08-31', set()),
                          ('2026-09-01', {('ex:fire', 'ex:needs', 'ex:Mitigation'), ('ex:fire', 'ex:needs', 'ex:Foam')})):
            with self.subTest(day=day):
                result = consult.consult(db, [OUTAGE], day)
                self.assertEqual((result['as_of'], result['stored_as_of']), (day, '2026-06-01'))
                self.assertEqual({t for t in triples(result['withdrawn']) if t[1] == 'ex:needs'}, gone)

    def dated(self, records, rules, observations, today, day='2026-06-01'):
        db = new_db()
        ontology.load(db, json.loads(json.dumps(dict(rules=rules, facts=[
            dict(dict(triple=list(triple), object_kind='entity', passage_id=P), **fields) for triple, fields in records]))))
        db.commit()
        reasoning.reason(db, '2026-06-01')
        return consult.consult(db, observations, day, today)

    def test_a_premise_that_ended_since_is_named_with_its_conclusions(self):
        permit = rule('permit', [['?x', 'ex:hasPermit', '?p'], ['?p', 'ex:covers', 'ex:Lift']], ['?x', 'ex:mayDo', 'ex:Lift'])
        start = rule('start', [['?x', 'ex:mayDo', 'ex:Lift']], ['?x', 'ex:state', 'ex:Ready'], valid_until='2026-10-01')
        stored = rule('stored', [['?p', 'ex:signedBy', 'ex:Chief']], ['?p', 'ex:covers', 'ex:Lift'])
        crane = [seen('o1', 'my:crane', 'ex:hasPermit', 'ex:perm')]
        ended = dict(valid_until='2026-09-01')
        may, ready = ['my:crane', 'ex:mayDo', 'ex:Lift'], ['my:crane', 'ex:state', 'ex:Ready']
        # The second record reaches the conclusions through a stored conclusion.
        for premise, rules in ((('ex:perm', 'ex:covers', 'ex:Lift'), [permit, start]), (('ex:perm', 'ex:signedBy', 'ex:Chief'), [permit, start, stored])):
            for today, names in (('2026-08-31', []), ('2026-09-01', [(list(premise), [may, ready])]),
                                 ('2026-10-01', [(list(premise), [may, ready]), ('kb:start', [ready])])):
                with self.subTest(premise=premise, today=today):
                    result = self.dated([(premise, ended)], rules, crane, today)
                    self.assertEqual([r['triple'] for r in result['conclusions'] if r['rule_id'].startswith('kb:')], [may, ready])
                    self.assertEqual([(r.get('triple') or r['rule_id'], r['used_by']) for r in result['ended']], names)
                    self.assertTrue(all(r['passage_id'] == P and r['valid_until'] <= today for r in result['ended']))
        # At the current date the premise is absent, so no conclusion uses it.
        result = self.dated([(premise, ended)], rules, crane, '2026-12-24', '2026-12-24')
        self.assertEqual((result['conclusions'], result['ended']), ([], []))
        # An observation of the task supports the fact itself.
        result = self.dated([(('ex:perm', 'ex:covers', 'ex:Lift'), ended)], [permit], crane + [seen('o2', 'ex:perm', 'ex:covers', 'ex:Lift')], '2026-12-24')
        self.assertEqual(([r['triple'] for r in result['conclusions']], result['ended']), ([may], []))

    def test_an_ended_value_of_a_contradiction_and_an_ended_fact_of_a_question_are_named(self):
        one = (('ex:part', 'rdf:type', 'owl:FunctionalProperty'), {})
        old = (('my:shaft', 'ex:part', '7'), dict(object_kind='literal', datatype='xsd:integer', valid_until='2026-09-01'))
        result = self.dated([one, old], [], [seen('o1', 'my:shaft', 'ex:part', '9', kind='literal', datatype='xsd:integer')], '2026-12-24')
        self.assertEqual((len(result['contradictions']), [(r['triple'], r['used_by']) for r in result['ended']]), (1, [(list(old[0]), [])]))
        lift = rule('lift', [['?x', 'ex:hasPermit', '?p'], ['?p', 'ex:covers', 'ex:Lift'], ['?x', 'ex:has', 'ex:Rope']], ['?x', 'ex:mayDo', 'ex:Lift'],
                    valid_until='2026-10-01')
        cover = (('ex:perm', 'ex:covers', 'ex:Lift'), dict(valid_until='2026-09-01'))
        result = self.dated([cover], [lift], [seen('o1', 'my:crane', 'ex:hasPermit', 'ex:perm')], '2026-12-24')
        self.assertEqual(([q['missing'] for q in result['questions']], [r.get('triple') or r['rule_id'] for r in result['ended']]),
                         ([[['my:crane', 'ex:has', 'ex:Rope']]], [list(cover[0]), 'kb:lift']))

    def test_two_values_stay_a_contradiction(self):
        rows = [seen('o1', 'my:shaft', 'ex:part', '7', kind='literal', datatype='xsd:integer'),
                seen('o2', 'my:shaft', 'ex:part', '9', kind='literal', datatype='xsd:integer', evidence_id='log-2')]
        conflict, = consult.consult(base(), rows, AS_OF)['contradictions']
        self.assertEqual((conflict['status'], {v['value']: v['observations'] for v in conflict['values']}),
                         ('conflict', {'7': ['o1'], '9': ['o2']}))

    def test_start_from_stored_conclusions_equals_a_full_run(self):
        cases = [[OUTAGE], [OUTAGE, VISIBLE], [seen('o1', 'my:report', 'ex:uses', 'ex:Queue')],
                 [seen('o1', 'ex:Queue', 'rdf:type', 'ex:Outage'), seen('o2', 'my:s', 'rdf:type', 'ex:Service')],
                 [OUTAGE, seen('o2', 'my:outage', 'ex:hasPlan', 'my:plan'), seen('o3', 'my:report', 'ex:uses', 'my:s'),
                  seen('o4', 'my:s', 'rdf:type', 'ex:Service')]]
        for rows in cases:
            with self.subTest(rows=[row['triple'] for row in rows]):
                stored, full = consult.consult(base(), rows, AS_OF), consult.consult(base(reasoned=False), rows, AS_OF)
                self.assertEqual((stored['stored_conclusions_used'], full['stored_conclusions_used']), (False, False))
                for key in ('conclusions', 'checks'):
                    self.assertEqual(triples(stored[key]), triples(full[key]))
                self.assertEqual(stored['questions'], full['questions'])
                # Independent result: the same observations as asserted facts and the normal reasoner.
                db = base(reasoned=False)
                ontology.load(db, dict(facts=facts(*[tuple(row['triple']) for row in rows])))
                reasoning.reason(db, AS_OF)
                every = {tuple(row) for row in db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived'")}
                self.assertLessEqual(triples(stored['conclusions'] + stored['checks']), every)

    def test_faulty_observation_is_refused(self):
        for change, text in ((dict(evidence_id=None), 'evidence_id'), (dict(triple=['a', 'b']), 'triple'),
                             (dict(triple=['?x', 'b', 'c']), 'variable'), (dict(kind='number'), 'kind')):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                consult.consult(base(), [dict(OUTAGE, **change)], AS_OF)
        with self.assertRaisesRegex(ValueError, 'unique'):
            consult.consult(base(), [OUTAGE, OUTAGE], AS_OF)

    def test_command_leaves_the_file_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            path, case = Path(folder).resolve() / 'base.sqlite3', Path(folder).resolve() / 'case.json'
            with sqlite3.connect(path) as target:
                base().backup(target)
            target.close()
            case.write_text(json.dumps(dict(observations=[OUTAGE])))
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            done = subprocess.run([sys.executable, '-B', ROOT / 'kb/consult.py', path, case, '--as-of', AS_OF],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(('my:outage', 'ex:needs', 'ex:Mitigation'), triples(json.loads(done.stdout)['conclusions']))
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)


class ManyObservationsTests(unittest.TestCase):
    def test_each_of_many_observations_gives_its_conclusion_and_its_question(self):
        db = base()
        for size in (199, 200, 201, 1000):
            with self.subTest(size=size):
                pumps = {f'my:pump{number}' for number in range(size)}
                result = consult.consult(db, [seen('o-' + pump, pump, 'rdf:type', 'ex:Outage') for pump in sorted(pumps)], AS_OF)
                needs = [row for row in result['conclusions'] if row['triple'][1:] == ['ex:needs', 'ex:Mitigation']]
                self.assertEqual(({row['triple'][0] for row in needs}, len(needs)), (pumps, size))
                self.assertTrue(all(row['observations'] == ['o-' + row['triple'][0]] for row in needs))
                self.assertEqual({row['missing'][0][0] for row in result['questions']}, pumps)
                self.assertEqual({row['triple'][0] for row in result['checks']}, pumps)
                self.assertEqual((len(result['questions']), result['questions_total'], len(result['checks'])), (size,) * 3)

    def test_a_contradiction_at_the_end_of_201_observations_is_found(self):
        rows = [seen(f'o{number}', f'my:pump{number}', 'rdf:type', 'ex:Outage') for number in range(199)]
        rows += [seen(ident, 'my:shaft', 'ex:part', value, kind='literal', datatype='xsd:integer', evidence_id='log-' + value)
                 for ident, value in (('o199', '7'), ('o200', '9'))]
        conflict, = consult.consult(base(), rows, AS_OF)['contradictions']
        self.assertEqual((conflict['subject'], {v['value']: v['observations'] for v in conflict['values']}),
                         ('my:shaft', {'7': ['o199'], '9': ['o200']}))


if __name__ == '__main__':
    unittest.main()

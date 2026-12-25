"""What a question on a knowledge base names: dates, conditions, disputed claims, open parts and unread values. Every record is invented."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import consult
import explain
import ontology
import reasoning
from test_consult import P, rule, seen
from test_ontology import AS_OF, L, facts, new_db

ONE = ('ex:limit', 'rdf:type', 'owl:FunctionalProperty')


def base(rules=(), records=(), entities=()):
    """A knowledge base with rules and (triple, fields) records."""
    db = new_db()
    ontology.load(db, json.loads(json.dumps(dict(
        entities=[dict(entity_id=e, kind='class') for e in entities], rules=list(rules),
        facts=[dict(dict(triple=list(t[:3]), object_kind='entity', passage_id=P), **f) for t, f in records]))))
    db.commit()
    return db


def number(value, **fields):
    return dict(dict(object_kind='literal', datatype='xsd:decimal'), **fields)


def at(kelvin):
    return dict(annotations=dict(applicability=dict(temperature=kelvin)))


ACCEPT = rule('accept', [['?p', 'ex:strength', '?s', 'literal']], ['?p', 'ex:verdict', 'ex:Accept'], filters=[['?s', '>=', 240]])
REJECT = rule('reject', [['?p', 'ex:strength', '?s', 'literal']], ['?p', 'ex:verdict', 'ex:Reject'], filters=[['?s', '<', 240]])


class DatesOfAQuestion(unittest.TestCase):
    LIMIT = rule('over', [['?p', 'ex:made', 'ex:Steel'], ['?p', 'ex:limit', '?l', 'literal']], ['?p', 'ex:state', 'ex:Limited'])

    def test_a_question_without_a_date_uses_ended_facts_and_names_their_dates(self):
        db = base([self.LIMIT], [(('ex:beam', 'ex:limit', '5'), number(5, valid_until='2020-12-31')), (('ex:beam', 'ex:limit', '7'), number(7, valid_from='2021-01-01'))])
        steel = [seen('o1', 'ex:beam', 'ex:made', 'ex:Steel')]
        result = consult.consult(db, steel)
        self.assertEqual(([r['triple'] for r in result['conclusions']], result['as_of'], result['ended']), ([['ex:beam', 'ex:state', 'ex:Limited']], None, []))
        self.assertEqual({(r['triple'][2], r['valid_from'], r['valid_until'], r['validity'], r['passage_id']) for r in result['dated']},
                         {('5', None, '2020-12-31', 'NO_DATE_IN_QUESTION', P), ('7', '2021-01-01', None, 'NO_DATE_IN_QUESTION', P)})
        self.assertIn('names no date', result['note'])
        self.assertIn('2020-12-31', result['note'])
        # With a date, the other version has no part, and no note says that the date is absent.
        result = consult.consult(db, steel, '2020-06-01')
        self.assertEqual(([r['triple'][2] for r in result['dated']], result['dated'][0]['validity'], result['note']), (['5'], 'VALID', None))
        result = consult.consult(db, steel, '2020-12-31')
        self.assertEqual(result['conclusions'], [])

    def test_a_fact_without_a_date_gets_none(self):
        db = base([self.LIMIT], [(('ex:beam', 'ex:limit', '5'), number(5))])
        result = consult.consult(db, [seen('o1', 'ex:beam', 'ex:made', 'ex:Steel')])
        self.assertEqual((result['dated'], result['note'], len(result['conclusions'])), ([], 'The question names no date.', 1))

    def test_premises_whose_dates_do_not_meet_give_no_conclusion_and_are_named(self):
        both = rule('both', [['?p', 'ex:a', 'ex:X'], ['?p', 'ex:b', 'ex:Y']], ['?p', 'ex:c', 'ex:Z'])
        db = base([both], [(('ex:p', 'ex:a', 'ex:X'), dict(valid_until='2010-01-01')), (('ex:p', 'ex:b', 'ex:Y'), dict(valid_from='2020-01-01'))])
        summary = reasoning.reason(db, None)
        self.assertEqual((summary['as_of'], summary['derived'] if isinstance(summary['derived'], int) else None, summary['periods_apart_total']), (None, 0, 1))
        self.assertEqual([d['periods'] for d in summary['periods_apart'][0]['dates']], [[[None, '2010-01-01']], [['2020-01-01', None]]])
        with consult.Case(db, None, proofs=True) as case:
            result = explain.answer(case, ['ex:p', 'ex:c', 'ex:Z'])
        self.assertEqual((result['status'], result['as_of'], len(result['periods_apart'])), ('does_not_hold', None, 1))
        self.assertIn('dates of their facts do not meet', explain.as_text(result))

    def test_a_conclusion_takes_the_common_part_of_the_dates_and_the_views_read_it(self):
        both = rule('both', [['?p', 'ex:a', 'ex:X'], ['?p', 'ex:b', 'ex:Y']], ['?p', 'ex:c', 'ex:Z'])
        db = base([both], [(('ex:p', 'ex:a', 'ex:X'), dict(valid_until='2022-01-01')), (('ex:p', 'ex:b', 'ex:Y'), dict(valid_from='2020-01-01'))])
        reasoning.reason(db, None)
        self.assertEqual(db.execute("SELECT valid_from,valid_until FROM kb_fact WHERE predicate='ex:c'").fetchall(), [('2020-01-01', '2022-01-01')])
        self.assertEqual(db.execute('SELECT as_of FROM kb_reasoning_run').fetchall(), [('',)])
        for day, count in ((None, 1), ('2021-01-01', 1), ('2019-01-01', 0), ('2022-01-01', 0)):
            ontology.use_as_of(db, day)
            self.assertEqual(db.execute("SELECT count(*) FROM current_fact WHERE predicate='ex:c'").fetchone()[0], count, day)

    GUARD = rule('guard', [['?v', 'rdf:type', 'ex:Vessel']], ['?v', 'ex:needs', 'ex:Guard'], [[['?v', 'ex:exempt', 'ex:Yes']]])
    VESSEL, EXEMPT = ('ex:v1', 'rdf:type', 'ex:Vessel'), ('ex:v1', 'ex:exempt', 'ex:Yes')
    TEN = dict(valid_from='2010-01-01', valid_until='2015-01-01')

    def test_an_ended_exception_takes_its_days_from_a_question_without_a_date(self):
        db, known = (base([self.GUARD], [(self.VESSEL, {}), (self.EXEMPT, self.TEN)]) for _ in range(2))
        outside, held = [[None, '2010-01-01'], ['2015-01-01', None]], 'ex:v1 ex:needs ex:Guard holds before 2010-01-01 and from 2015-01-01'
        result = consult.consult(base([self.GUARD], [(self.EXEMPT, self.TEN)]), [seen('o1', *self.VESSEL)])
        self.assertEqual([r['triple'] for r in result['conclusions']], [['ex:v1', 'ex:needs', 'ex:Guard']])
        limited, = result['limited_by_exceptions']
        self.assertEqual((limited['periods'], [(r['triple'], r['periods']) for r in limited['exceptions']]),
                         (outside, [(list(self.EXEMPT), [['2010-01-01', '2015-01-01']])]))
        self.assertEqual([r['triple'] for r in result['dated']], [list(self.EXEMPT)])
        self.assertIn(held, result['note'])
        with consult.Case(known, None, proofs=True) as case:
            answer = explain.answer(case, ['ex:v1', 'ex:needs', 'ex:Guard'])
        self.assertEqual((answer['status'], len(answer['limited_by_exceptions'])), ('holds', 1))
        self.assertIn(held, explain.as_text(answer))
        summary = reasoning.reason(db, None)
        self.assertEqual((summary['derived'], summary['limited_by_exceptions'][0]['periods']), (1, outside))
        self.assertIn(held, summary['note'])
        # The same knowledge without the exemption holds on every day, and no text names an exception.
        result = consult.consult(base([self.GUARD]), [seen('o1', *self.VESSEL)])
        self.assertEqual((len(result['conclusions']), result['limited_by_exceptions'], result['note']), (1, [], 'The question names no date.'))

    def test_an_exception_on_every_day_of_the_proof_gives_no_conclusion(self):
        for vessel, exempt, apart in (({}, {}, 0), (dict(valid_from='2011-01-01', valid_until='2014-01-01'), self.TEN, 1)):
            with self.subTest(exempt=exempt):
                summary = reasoning.reason(base([self.GUARD], [(self.VESSEL, vessel), (self.EXEMPT, exempt)]), None)
                self.assertEqual((summary['derived'], summary['periods_apart_total'], summary['limited_by_exceptions']), (0, apart, []))
                if apart:
                    self.assertEqual([r['triple'] for r in summary['periods_apart'][0]['exceptions']], [list(self.EXEMPT)])
                    self.assertIn('an exception covers each of their days', summary['note'])

    def test_a_vessel_after_the_exemption_needs_the_guard_on_each_of_its_days(self):
        db = base([self.GUARD], [(self.VESSEL, dict(valid_from='2020-01-01')), (self.EXEMPT, self.TEN)])
        self.assertEqual(reasoning.reason(db, None)['derived'], 1)
        self.assertEqual(db.execute("SELECT valid_from,valid_until FROM kb_fact WHERE predicate='ex:needs'").fetchall(), [('2020-01-01', None)])

    def test_a_date_that_is_no_calendar_date_decides_nothing_and_is_named(self):
        for text in ('2026-9-1', '01/09/2026', 'next year', '2026-13-01', '2026-02-30'):
            with self.subTest(text=text):
                db = base([self.LIMIT], [(('ex:beam', 'ex:limit', '5'), number(5, valid_until=text))])
                result = consult.consult(db, [seen('o1', 'ex:beam', 'ex:made', 'ex:Steel')], '2026-12-07')
                self.assertEqual([(r['field'], r['text']) for r in result['invalid_dates']], [('valid_until', text)])
                self.assertEqual(len(result['conclusions']), 1)
                self.assertIn(('invalid_date', 1), [(k, v['count']) for k, v in ontology.structure(db).items() if k == 'invalid_date'])
                self.assertEqual([r['text'] for r in ontology.unreadable_dates(dict(facts=[dict(triple=['a', 'b', 'c'], valid_until=text)]))], [text])


class DisputesAndConditions(unittest.TestCase):
    def test_a_disputed_stored_claim_below_a_conclusion_is_named(self):
        hot = rule('hot', [['?p', 'ex:limit', '?l', 'literal']], ['?p', 'ex:grade', 'ex:High'], filters=[['?l', '>=', 240]])
        ok = rule('ok', [['?p', 'ex:grade', 'ex:High'], ['?p', 'ex:has', 'ex:Test']], ['?p', 'ex:verdict', 'ex:Accept'])
        records = [(ONE, {}), (('ex:part', 'ex:limit', '200'), number(200)), (('ex:part', 'ex:limit', '250'), number(250)),
                   (('ex:other', 'ex:limit', '1'), number(1)), (('ex:other', 'ex:limit', '2'), number(2))]
        db = base([hot, ok], records)
        result = consult.consult(db, [seen('o1', 'ex:part', 'ex:has', 'ex:Test')], AS_OF)
        row, = [r for r in result['conclusions'] if r['rule_id'] == 'kb:ok']
        self.assertEqual(row['disputed'], [reasoning.fact_id('ex:part', 'ex:limit', '250', 'literal', 'xsd:decimal')])
        conflict, = result['contradictions']  # the conflict on ex:other has no part in the result
        self.assertEqual(sorted((v['value'], v['passage_id']) for v in conflict['values']), [('200', P), ('250', P)])

    def test_two_conditions_give_two_conclusions_with_their_conditions(self):
        stored = [(('ex:part', 'ex:strength', '250'), number(250, **at('20 degC'))), (('ex:part', 'ex:strength', '200'), number(200, **at('60 degC')))]
        observed = [seen(f'o{v}', 'ex:part', 'ex:strength', v, kind='literal', datatype='xsd:decimal', applicability=dict(temperature=t))
                    for v, t in (('250', '20 degC'), ('200', '60 degC'))]
        inspected = [dict(r, body=[*r['body'], ['?p', 'ex:inspected', 'ex:Today']]) for r in (ACCEPT, REJECT)]
        for result in (consult.consult(base(inspected, [(('ex:strength', 'rdf:type', 'owl:FunctionalProperty'), {}), *stored]),
                                       [seen('o1', 'ex:part', 'ex:inspected', 'ex:Today')], AS_OF),
                       consult.consult(base([ACCEPT, REJECT]), observed, AS_OF)):
            shown = {r['triple'][2]: r['conditions'] for r in result['conclusions']}
            self.assertEqual(shown, {'ex:Accept': {'temperature': ['20 degC']}, 'ex:Reject': {'temperature': ['60 degC']}})
            row, = [r for r in result['condition_differences'] if r['property'] == 'ex:verdict']
            self.assertEqual((row['state'], {v['value'] for v in row['values']}), ('DIFFERENT', {'ex:Accept', 'ex:Reject'}))
            self.assertEqual(result['contradictions'], [])
        with consult.Case(base([ACCEPT, REJECT], stored), AS_OF, proofs=True) as case:
            text = explain.as_text(explain.answer(case, ['ex:part', 'ex:verdict', 'ex:Accept']))
        self.assertIn('temperature 20 degC', text)

    def test_each_statement_of_a_value_has_its_conditions(self):
        one = ('ex:strength', 'rdf:type', 'owl:FunctionalProperty')
        for temperatures, conflicts in ((('20 degC', '30 degC'), 0), (('20 degC', '60 degC'), 1), (('20 degC', None), 1)):
            with self.subTest(temperatures=temperatures):
                db = base([], [(one, {})])
                for value, temperature, passage in ((5, temperatures[0], P), (5, temperatures[1], 'psg:TEST-OD101-S3'), (7, '60 degC', P)):
                    ontology.load(db, dict(facts=[dict(dict(triple=['ex:part', 'ex:strength', str(value)], passage_id=passage), **number(value),
                                                       **(at(temperature) if temperature else {}))]))
                summary = reasoning.reason(db, AS_OF)
                self.assertEqual((len(summary['value_conflicts']), len(summary['condition_differences'])), (conflicts, 1 - conflicts))
                if not conflicts:
                    self.assertEqual({v['value']: {k: sorted(x) if isinstance(x, list) else x for k, x in v['conditions'].items()}
                                      for v in summary['condition_differences'][0]['values']},
                                     {'5': {'temperature': ['20 degC', '30 degC']}, '7': {'temperature': '60 degC'}})

    def test_one_conclusion_from_two_conditions_is_mixed(self):
        pair = rule('pair', [['?p', 'ex:strength', '?s', 'literal'], ['?p', 'ex:mass', '?m', 'literal']], ['?p', 'ex:state', 'ex:Known'])
        rows = [seen('o1', 'ex:p', 'ex:strength', '250', kind='literal', datatype='xsd:decimal', applicability=dict(temperature='20 degC')),
                seen('o2', 'ex:p', 'ex:mass', '3', kind='literal', datatype='xsd:decimal', applicability=dict(temperature='60 degC'))]
        row, = consult.consult(base([pair]), rows, AS_OF)['conclusions']
        self.assertEqual((row['conditions_state'], sorted(row['conditions']['temperature'])), ('MIXED', ['20 degC', '60 degC']))
        # Two observations of one value for two conditions, and one of them without a condition.
        twice = [dict(rows[0], id='o3', applicability=dict(temperature='60 degC')), dict(rows[1], applicability={})]
        row, = consult.consult(base([pair]), [rows[0], *twice], AS_OF)['conclusions']
        self.assertEqual((row['conditions_state'], row['conditions']), ('MIXED', {'temperature': ['20 degC', '60 degC']}))
        rows[1]['applicability'] = dict(temperature='20 degC')
        row, = consult.consult(base([pair]), rows, AS_OF)['conclusions']
        self.assertNotIn('conditions_state', row)
        with self.assertRaisesRegex(ValueError, 'applicability'):
            consult.consult(base([pair]), [dict(rows[0], applicability='20 degC')], AS_OF)

    def test_an_absent_condition_is_no_equal_condition(self):
        rows = [seen('o1', 'ex:part', 'ex:strength', '250', kind='literal', datatype='xsd:decimal', applicability=dict(temperature='20 degC')),
                seen('o2', 'ex:part', 'ex:strength', '200', kind='literal', datatype='xsd:decimal')]
        differences = [r for r in consult.consult(base([ACCEPT, REJECT]), rows, AS_OF)['condition_differences'] if r['property'] == 'ex:verdict']
        self.assertEqual([r['state'] for r in differences], ['UNKNOWN'])


class OpenPartsAndValues(unittest.TestCase):
    TESTED = rule('tested', [['?v', 'rdf:type', 'ex:Vessel'], ['?v', 'ex:has', 'ex:Test']], ['?v', 'ex:state', 'ex:Tested'])

    def test_each_open_part_gives_its_question(self):
        db = base([self.TESTED])
        one, two = [seen(f'v{i}', f'my:v{i}', 'rdf:type', 'ex:Vessel') for i in (1, 2)]
        done = seen('t1', 'my:v1', 'ex:has', 'ex:Test')
        for rows, asked in (([one, done, two], ['my:v2']), ([one, two], ['my:v1', 'my:v2']), ([one, done], [])):
            questions = consult.consult(db, rows, AS_OF)['questions']
            self.assertEqual([q['missing'] for q in questions], [[[name, 'ex:has', 'ex:Test']] for name in asked])
        many = [seen(f'v{i}', f'my:v{i:03}', 'rdf:type', 'ex:Vessel') for i in range(150)]
        result = consult.consult(db, many, AS_OF)
        self.assertEqual((len(result['questions']), result['questions_total']), (150, 150))

    def test_a_value_that_a_rule_cannot_read_as_a_number_is_named(self):
        hot = rule('hot', [['?p', 'ex:temperature', '?t', 'literal']], ['?p', 'ex:state', 'ex:Hot'], filters=[['?t', '>', 100]])
        db = base([hot])
        def ask(value, **fields):
            result = consult.consult(db, [seen('o1', 'my:p', 'ex:temperature', value, kind='literal', **fields)], AS_OF)
            return len(result['conclusions']), result['unread_values']
        for datatype in ('xsd:decimal', 'http://www.w3.org/2001/XMLSchema#decimal'):
            self.assertEqual(ask('120', datatype=datatype), (1, []))
        for value, fields in (('120', {}), ('120', dict(datatype='xsd:string')), ('hot', dict(datatype='xsd:decimal')), ('120 degC', {})):
            count, (row,) = ask(value, **fields)
            self.assertEqual((count, row['id'], row['value'], row['rules']), (0, 'o1', value, ['kb:hot']))
            self.assertTrue(row['reason'])
        result = consult.consult(db, [seen('o1', 'my:p', 'ex:colour', 'red', kind='literal')], AS_OF)
        self.assertEqual(result['unread_values'], [])

    def test_an_ended_newer_version_of_a_rule_is_named(self):
        db = base([self.TESTED])
        ontology.load(db, json.loads(json.dumps(dict(rules=[dict(self.TESTED, version=2, valid_until='2026-01-01')]))))
        db.commit()
        rows = [seen('a', 'my:v', 'rdf:type', 'ex:Vessel'), seen('b', 'my:v', 'ex:has', 'ex:Test')]
        result = consult.consult(db, rows, AS_OF)
        row, = result['conclusions']
        self.assertEqual((row['version'], bool(row['newer_version_ended']), result['earlier_versions'][0]['rule_id']), (1, True, 'kb:tested'))
        db.commit()
        self.assertEqual([r['rule_id'] for r in reasoning.reason(db, AS_OF)['earlier_versions']], ['kb:tested'])
        self.assertEqual(consult.consult(db, rows, '2025-12-31')['earlier_versions'], [])


if __name__ == '__main__':
    unittest.main()

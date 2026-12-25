"""Checks of one resource record without a database: exact limits, units, repeated readings, open manual work."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT)]
import resource_model
from harness import flags


def q(value, unit):
    return dict(value=value, unit=unit)


def resource(**fields):
    return dict(dict(id='R', rev=1, goal='review', scope='shaft', citation={}), **fields)


def evaluate(record, **facts):
    return resource_model.evaluate(record, dict(scope='shaft', facts=facts))


def limit(op='le', value=10.05, **fields):
    return resource(checks=[dict(dict(field='size', type='number', op=op, value=value, unit='mm'), **fields)])


def deviation(unit='mm'):
    return resource(checks=[dict(field='size', type='number', op='abs_diff_le', value='nominal', limit_field='tolerance', unit=unit)])


def product(unit='°C', op='product', checks=(), **fields):
    return resource(checks=list(checks), calculation=dict(op=op, factor=1, unit='mm', output='change', **fields,
                                                          inputs=[dict(field='temp', unit=unit)]))


class ExactLimits(unittest.TestCase):
    def test_a_value_at_its_limit_passes(self):
        for size, nominal, tolerance in ((1.1, 1.0, 0.1), (10.3, 10, 0.3), (25.05, 25, 0.05), (9.7, 10, 0.3)):
            with self.subTest(size=size):
                found = evaluate(deviation(), size=q(size, 'mm'), nominal=q(nominal, 'mm'), tolerance=q(tolerance, 'mm'))
                self.assertEqual(found['outcome'], 'PASS')
        found = evaluate(deviation(), size=q(10.31, 'mm'), nominal=q(10, 'mm'), tolerance=q(0.3, 'mm'))
        self.assertEqual(found['outcome'], 'FAIL')

    def test_a_sum_at_its_limit_passes(self):
        record = resource(checks=[dict(field='total', type='number', op='le', value=0.3, unit='mm')], calculation=dict(
            op='sum', unit='mm', output='total', inputs=[dict(field='a', unit='mm'), dict(field='b', unit='mm')]))
        found = evaluate(record, a=q(0.1, 'mm'), b=q(0.2, 'mm'))
        self.assertEqual((found['outcome'], found['calculation']['value']), ('PASS', 0.3))
        self.assertEqual(evaluate(record, a=q(0.1, 'mm'))['outcome'], 'UNKNOWN')

    def test_a_result_that_no_float_holds_is_unknown(self):
        record = product(unit='mm')
        record['calculation']['factor'] = 1e300
        found = evaluate(record, temp=q(1e300, 'mm'))
        self.assertEqual((found['outcome'], found['calculation']['value']), ('UNKNOWN', None))


class Units(unittest.TestCase):
    def test_a_product_reads_a_temperature_difference(self):
        for value in (q(10, '°C'), q(10, 'K'), q(10, 'delta K'), q(18, 'degF'), q(18, 'delta degF')):
            with self.subTest(value):
                found = evaluate(product(), temp=value)
                self.assertEqual((found['outcome'], found['calculation']['value']), ('PASS', 10))
        self.assertEqual(evaluate(product(), temp=q(10, 'K'))['conversions'],
                         [dict(field='temp', supplied='10 K', read_as='the temperature difference 10 °C')])

    def test_an_input_in_kelvin_is_an_absolute_temperature(self):
        self.assertEqual(evaluate(product('K'), temp=q(25, 'degC'))['calculation']['value'], 298.15)
        found = evaluate(product('K'), temp=q(10, 'delta K'))
        self.assertEqual(found['outcome'], 'UNKNOWN')
        self.assertIn('temperature difference', found['unusable_facts'][0]['reason'])

    def test_a_sum_does_not_state_which_temperature_it_reads(self):
        found = evaluate(product(op='sum'), temp=q(278.15, 'K'))
        self.assertEqual(found['outcome'], 'UNKNOWN')
        self.assertIn('does not state', found['text'])
        self.assertEqual(evaluate(product(op='sum'), temp=q(20, 'degC'))['calculation']['value'], 20)

    def test_a_check_and_the_calculation_read_one_difference(self):
        record = product(checks=[dict(field='temp', type='number', op='le', value=50, unit='°C')])
        for value, outcome, result in ((q(100, 'K'), 'FAIL', None), (q(40, 'K'), 'PASS', 40), (q(100, 'delta K'), 'FAIL', None)):
            with self.subTest(value):
                found = evaluate(record, temp=value)
                self.assertEqual((found['outcome'], found['calculation']['value']), (outcome, result))

    def test_a_tolerance_is_a_difference_and_a_limit_is_a_point(self):
        for tolerance in (q(2, 'K'), q(2, 'delta K')):
            found = evaluate(deviation('°C'), size=q(20, '°C'), nominal=q(21, '°C'), tolerance=tolerance)
            self.assertEqual(found['outcome'], 'PASS')
        found = evaluate(limit(value=25, unit='°C'), size=q(300, 'K'))
        self.assertEqual(found['outcome'], 'FAIL')
        self.assertEqual(found['conversions'][0]['read_as'], 'the temperature 26.85 °C')

    def test_a_supplied_value_with_another_unit_is_not_missing(self):
        for value, reason in ((q(2, 's'), 's is a time, and mm is a length'), (q(2, 'widget'), 'the unit table does not hold widget'),
                              (2, 'the value has no unit, and the check reads mm'), (q('2', 'mm'), 'the check reads a number')):
            with self.subTest(value):
                found = evaluate(limit(), size=value)
                self.assertEqual((found['outcome'], found['missing_facts'], found['information']), ('UNKNOWN', [], 'INCOMPLETE'))
                self.assertEqual(found['unusable_facts'][0]['reason'], reason)
                self.assertIn(reason, found['text'])
        found = evaluate(limit())
        self.assertEqual((found['missing_facts'], found['unusable_facts'], found['text']), (['size'], [], 'size is missing.'))


class Readings(unittest.TestCase):
    def test_each_reading_shows_its_outcome(self):
        found = evaluate(limit(), size=[q(10.0, 'mm'), q(10.01, 'mm')])
        check = found['comparisons'][0]
        self.assertEqual(found['outcome'], 'CONFLICT')
        self.assertEqual([(row['values'], row['outcome']) for row in check['readings']],
                         [({'size': 10.0}, 'PASS'), ({'size': 10.01}, 'PASS')])
        self.assertEqual(check['spread'], {'size': dict(lowest=10.0, highest=10.01)})
        self.assertIn('size 10.01 mm gives PASS', check['reasons'][0])

    def test_a_reading_outside_the_limit_stays_visible(self):
        check = evaluate(limit(), size=[q(10.0, 'mm'), q(10.1, 'mm')])['comparisons'][0]
        self.assertEqual((check['outcome'], [row['outcome'] for row in check['readings']]), ('CONFLICT', ['PASS', 'FAIL']))

    def test_equal_readings_are_one_reading(self):
        found = evaluate(limit(), size=[q(10, 'mm'), q(1.0, 'cm')])
        self.assertEqual(found['outcome'], 'PASS')
        self.assertNotIn('readings', found['comparisons'][0])

    def test_two_grades_stay_a_conflict(self):
        record = resource(checks=[dict(field='grade', type='text', op='eq', value='B')])
        check = evaluate(record, grade=['B', 'C'])['comparisons'][0]
        self.assertEqual((check['outcome'], [row['outcome'] for row in check['readings']]), ('CONFLICT', ['PASS', 'FAIL']))
        self.assertNotIn('spread', check)


class Unread(unittest.TestCase):
    """Each result without a value names its cause."""
    def test_a_reading_without_a_value_beside_another_is_named(self):
        found = evaluate(limit(), size=[q(9, 'mm'), q(None, 'mm')])
        self.assertEqual((found['outcome'], found['information'], found['text']),
                         ('UNKNOWN', 'INCOMPLETE', 'One reading of size states no value.'))
        self.assertEqual(evaluate(limit(), size=[q(9, 'mm')])['text'], '')

    def test_a_negative_tolerance_is_named(self):
        facts = dict(size=q(1, 'mm'), nominal=q(1, 'mm'))
        found = evaluate(deviation(), **facts, tolerance=q(-1, 'mm'))
        self.assertEqual((found['outcome'], found['information']), ('UNKNOWN', 'INCOMPLETE'))
        self.assertEqual(found['text'], 'tolerance = -1 mm is not usable: a tolerance is not below 0.')

    def test_a_calculation_without_a_value_names_the_reason(self):
        for record, value, reason in ((product(unit='mm', op='reciprocal'), 0, 'the input is not above 0'),
                                      (product(unit='mm'), 10 ** 400, 'the result is too large for a number of the reply')):
            with self.subTest(reason=reason):
                found = evaluate(record, temp=q(value, 'mm'))
                self.assertEqual((found['outcome'], found['information'], found['calculation']['value']), ('UNKNOWN', 'INCOMPLETE', None))
                self.assertIn(reason, found['text'])

    def test_a_whole_number_above_each_float_is_compared(self):
        self.assertEqual(evaluate(limit(), size=q(10 ** 400, 'mm'))['outcome'], 'FAIL')


class OpenItems(unittest.TestCase):
    def test_a_supplied_fact_that_no_check_reads_is_named(self):
        for size, outcome in ((10, 'PASS'), (11, 'FAIL')):
            found = evaluate(limit(), size=q(size, 'mm'), crack_found=True)
            self.assertEqual((found['outcome'], found['unmodeled_constraints'], found['information']),
                             (outcome, ['crack_found'], 'INCOMPLETE'))
            self.assertEqual(found['text'], 'No check reads the supplied fact crack_found.')
        self.assertEqual(evaluate(limit(), size=q(10, 'mm'), crack_found=True)['next_action'], found['text'])

    def test_a_rule_premise_and_a_calculation_input_are_read(self):
        proof = dict(result='PASS', primitive_observations={'approved': [True]})
        record = product()
        found = resource_model.evaluate(record, dict(scope='shaft', facts=dict(temp=q(1, '°C'), approved=True)), proof)
        self.assertEqual((found['outcome'], found['unmodeled_constraints'], found['information']), ('PASS', [], 'COMPLETE'))
        self.assertEqual((found['text'], found['next_action']), ('', 'continue'))

    def test_open_manual_work_stands_beside_the_result(self):
        steps = [dict(id='S1', action='Inspect the weld'), dict(id='S2', action='Measure', fields=['size'])]
        record = dict(limit(), steps=steps, checklist=[dict(id='I1', action='Sign')])
        for size, outcome in ((10, 'PASS'), (11, 'FAIL')):
            found = evaluate(record, size=q(size, 'mm'))
            self.assertEqual((found['outcome'], found['open_steps'], found['open_checklist']),
                             (outcome, [dict(id='S1', action='Inspect the weld')], ['I1']))
            self.assertEqual(found['text'], 'Step S1 is manual and has no recorded result. Checklist item I1 has no recorded result.')
        self.assertEqual(evaluate(record, size=q(10, 'mm'))['next_action'], found['text'])
        self.assertEqual(found['next_action'], 'correct discrepancy')

    def test_the_missing_items_fit_the_three_flags(self):
        found = evaluate(limit(), size=q(10, 'mm'), crack_found=True)
        shown = flags.flags(found['outcome'], found['missing'])
        self.assertEqual((shown['result'], shown['information']), ('PASS', found['information']))
        self.assertIn('crack_found', flags.sentence(shown))
        self.assertIn(evaluate(limit(), size=q(10, 'mm'))['information'], flags.INFORMATION)


if __name__ == '__main__':
    unittest.main()

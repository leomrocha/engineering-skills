"""Exact unit conversion. The expected values are definitions, or a person can check them by hand."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import resource_model
import units


class Units(unittest.TestCase):
    def test_known_values(self):
        for value, unit, target, expected in (
                (1, 'inch', 'mm', '25.4'), (1, 'ft', 'm', '0.3048'), (212, 'degF', 'degC', '100'), (32, '°F', 'K', '273.15'),
                (-40, 'degF', 'degC', '-40'), (0, 'K', 'degC', '-273.15'), (1, 'h', 's', '3600'), (1, 'd', 'h', '24'),
                (1, 'bar', 'kPa', '100'), (1, 'KiB', 'B', '1024'), (1, 'MB', 'kB', '1000'), (8, 'Mbit/s', 'MB/s', '1'),
                (1, 'kWh', 'MJ', '3.6'), (50, '%', '1', '0.5'), (1, 'µm', 'nm', '1000'), (1, 'μm', 'um', '1'), (1, 'lb', 'g', '453.59237')):
            with self.subTest(value=value, unit=unit, target=target):
                self.assertEqual(units.convert(value, unit, target), Fraction(expected))

    def test_a_limit_is_exact_in_both_directions(self):
        for left, sign, right, expected in (
                ('212 degF', '<=', '100 degC', True), ('212 degF', '<', '100 degC', False), ('100 degF', '>', '80 degC', False),
                ('212.0000000000000000001 degF', '>', '100 degC', True), ('0.1 inch', '=', '2.54 mm', True), ('1e3 mm', '=', '1 m', True),
                ('90 min', '>=', '1.5 h', True), ('1 MiB', '>', '1 MB', True), ('12', '<', '12.5', True), ('5 mW', '<', '5 MW', True)):
            with self.subTest(left=left, sign=sign, right=right):
                self.assertIs(units.compare(left, sign, right), expected)

    def test_no_comparison_without_a_common_dimension(self):
        for left, right in (('5 m', '5 s'), ('5', '5 m'), ('5 m', '5'), ('5 widgets', '5 m'), ('hot', '5 m'), ('3rd', '2'), ('', '1'), ('nan', '1'), ('inf m', '1 m')):
            with self.subTest(left=left, right=right):
                self.assertIsNone(units.compare(left, '<', right))
        self.assertIs(units.compare('5 widgets', '<', '6 widgets'), True)
        self.assertIsNone(units.convert(5, 'widgets', 'm'))

    def test_each_unit_has_a_source_and_each_dimension_one_base_unit(self):
        for name, (dimension, factor, offset) in units.UNITS.items():
            with self.subTest(name):
                self.assertIn(units.SOURCE_OF[name], units.SOURCES)
                self.assertTrue(factor > 0)
                self.assertTrue(any(d == dimension and f == 1 and o == 0 for d, f, o in units.UNITS.values()))
                self.assertEqual(units.convert(units.convert(7, name, name), name, name), 7)

    def test_a_boolean_is_no_number(self):
        self.assertIsNone(units.exact(True))
        self.assertEqual(units.exact(0.1), Fraction(1, 10))

    def test_a_procedure_reads_an_input_in_another_unit(self):
        read = lambda *rows: resource_model.observed('gap', 'number', 'mm', {'gap': list(rows)})
        self.assertEqual(read(dict(value=0.1, unit='inch')), ('PASS', 2.54, []))
        self.assertEqual(read(dict(value=2, unit='cm'), dict(value=20, unit='mm'))[:2], ('PASS', 20))
        self.assertEqual(read(dict(value=2, unit='cm'), dict(value=21, unit='mm'))[0], 'CONFLICT')
        for row in (dict(value=2, unit='s'), dict(value=2), dict(value='2', unit='cm'), dict(value=True, unit='cm'), dict(value=2, unit='widget')):
            with self.subTest(row):
                self.assertEqual(read(row)[0], 'UNKNOWN')

    def test_a_temperature_difference_is_no_temperature(self):
        self.assertEqual(units.convert(10, 'delta degC', 'delta degF'), 18)
        self.assertEqual(units.convert(10, 'degC', 'degF'), 50)
        self.assertIsNone(units.compare('10 delta degC', '<', '50 degF'))
        self.assertIsNone(units.convert(10, 'delta degC', 'K'))

    def test_the_reason_of_no_comparison_is_named(self):
        self.assertIsNone(units.problem('1 inch', '25 mm'))
        self.assertIn("'hot' is no quantity", units.problem('hot', '5 m'))
        self.assertIn("'length'", units.problem('5 s', '5 m'))
        self.assertIn("'none'", units.problem('5', '5 m'))

    def test_two_values_that_differ_by_rounding_stay_different(self):
        self.assertIs(units.compare('1 inch', '=', '25 mm'), False)

    def test_a_large_number_gives_no_error(self):
        self.assertIsNone(units.plain(Fraction(10**400 + 1, 3)))


if __name__ == '__main__':
    unittest.main()

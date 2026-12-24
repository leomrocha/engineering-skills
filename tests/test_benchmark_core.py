"""Tests of the result model, the runner, the instruments, the statistics, comparison, resume and verification."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.benchmark import context, model, suite  # noqa: E402


def example_case(**fields):
    base = dict(id='c1', title='t', purpose='p', task='t', input={}, expected=1, scoring='s', reason='r',
                source=dict(title='s', license='l', revision='1'))
    return model.Case(**{**base, **fields})


class Contract(unittest.TestCase):
    def test_records_survive_a_round_trip(self):
        case = example_case()
        self.assertEqual(model.Case.from_json(case.to_json()), case)
        self.assertEqual(model.Case.from_json(case.to_json()).digest(), case.digest())
        self.assertNotEqual(example_case(expected=2).digest(), case.digest())
        row = model.Observation('time.run', 0.5)
        self.assertEqual(model.Observation.from_json(row.to_json()), row)

    def test_missing_values_need_null_and_a_reason(self):
        for fields in (dict(value=0, state='unavailable', reason='r'), dict(value=None, state='unavailable'),
                       dict(value=None), dict(value=float('nan')), dict(value=1, state='estimated'),
                       dict(value=1, state='guessed')):
            with self.subTest(fields), self.assertRaises(ValueError):
                model.Observation('time.run', **fields)
        self.assertEqual(model.Observation('time.run', 0).value, 0)
        self.assertIsNone(model.Observation('time.run', None, 'inapplicable', 'no task').value)

    def test_records_refuse_unknown_fields_and_choices(self):
        with self.assertRaisesRegex(ValueError, 'unknown fields'):
            model.Case.from_json(dict(example_case().to_json(), extra=1))
        with self.assertRaisesRegex(ValueError, 'missing fields'):
            model.Case.from_json(dict(id='c1'))
        with self.assertRaisesRegex(ValueError, 'whole-system'):
            model.Comparison('x', 'q', 'a', 'b', ['time.run'], ['tool', 'data'])
        with self.assertRaisesRegex(ValueError, 'counted'):
            model.Coverage('s', planned=2, successful=1)

    def test_discovery_loads_the_example_and_reports_a_faulty_module(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'faulty.py').write_text('raise RuntimeError("broken")')
            suites, problems = suite.discover([folder])
        self.assertIn('example', suites)
        self.assertIn('broken', problems['faulty'])

    def test_example_suite_runs_and_scores(self):
        item = suite.discover()[0]['example']
        case = item.cases('quick')[0]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            ctx = context.Context(folder, folder, folder / 'e', seed=1)
            item.prepare(ctx, case)
            for variant, read in zip(item.variants, (1000, 1)):
                output = item.run(ctx, case, variant, item.setup(ctx, case, variant))
                self.assertTrue(item.score(ctx, case, variant, output).passed)
                self.assertEqual(ctx.observations[-1].value, read)
            wrong = item.score(ctx, case, item.variants[0], dict(mass_g=1))
            self.assertEqual((wrong.passed, wrong.failures[0].observed), (False, dict(mass_g=1)))

    def test_nested_operations_name_their_parent(self):
        ctx = context.Context('.', '.', '.', seed=1)
        with ctx.time('outer'):
            with ctx.time('inner'):
                pass
        inner, outer = ctx.observations
        self.assertEqual((inner.operation, inner.parent, outer.operation, outer.parent),
                         ('inner#1', 'outer#1', 'outer#1', ''))
        self.assertGreaterEqual(outer.value, inner.value)

    def test_metric_dictionary_loads_and_has_unique_identifiers(self):
        rows = suite.load_metrics(suite.METRICS / 'core.json')
        self.assertEqual(len({row.id for row in rows}), len(rows))


if __name__ == '__main__':
    unittest.main()

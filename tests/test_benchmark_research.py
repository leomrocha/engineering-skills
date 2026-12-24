"""Checks of the benchmark source register, metric cross-reference and reference answers."""
import json
import unittest
from fractions import Fraction
from itertools import combinations
from math import log2
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'benchmarks/cases/external'
RESEARCH = ROOT / 'docs/benchmarks/research'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def reference(name):
    return load(CASES / name / 'reference.json')


def ranking(run):
    """Score descending, then docno reverse order."""
    return [r['docno'] for r in sorted(sorted(run, key=lambda r: r['docno'], reverse=True), key=lambda r: -r['score'])]


def ranked(order, qrels, depth=None):
    relevant = {d for d, level in qrels.items() if level > 0}
    if not relevant:
        return dict.fromkeys(('recall_at_1', 'recall_at_5', 'recip_rank', 'AP', 'ndcg'))
    order = order[:depth]
    hits = [i for i, d in enumerate(order, 1) if d in relevant]
    ideal = sorted((qrels[d] for d in relevant), reverse=True)
    return {'recall_at_1': len([i for i in hits if i <= 1]) / len(relevant),
            'recall_at_5': len([i for i in hits if i <= 5]) / len(relevant),
            'P_at_5': len([i for i in hits if i <= 5]) / 5, 'P_at_10': len([i for i in hits if i <= 10]) / 10,
            'recip_rank': 1 / hits[0] if hits else 0.0,
            'AP': sum(n / i for n, i in enumerate(hits, 1)) / len(relevant),
            'ndcg': sum(qrels[order[i - 1]] / log2(i + 1) for i in hits) / sum(g / log2(i + 1) for i, g in enumerate(ideal, 1))}


class RankedRetrieval(unittest.TestCase):
    data = reference('ranked_retrieval')

    def test_every_case_matches_a_second_evaluator(self):
        for case in self.data['cases']:
            with self.subTest(case['case_id']):
                order = ranking(case['run'])
                self.assertEqual(order, case['expected_order'])
                got = ranked(order, case['qrels'])
                for name, value in case['expected'].items():
                    if value is None:
                        self.assertIsNone(got[name])
                    else:
                        self.assertAlmostEqual(got[name], value, delta=1e-9, msg=name)

    def test_aggregates(self):
        cases = {c['case_id']: c for c in self.data['cases']}
        chosen = [cases[i] for i in self.data['aggregate']['over']]
        for name, key in (('MRR', 'recip_rank'), ('MAP', 'AP'), ('ndcg', 'ndcg')):
            self.assertAlmostEqual(sum(c['expected'][key] for c in chosen) / len(chosen), self.data['aggregate']['expected'][name])

    def test_input_order_tie_break_gives_another_value(self):
        case = self.data['cases'][0]
        self.assertNotAlmostEqual(ranked([r['docno'] for r in case['run']], case['qrels'])['AP'], case['expected']['AP'])

    def test_a_cut_at_200_loses_the_only_relevant_document(self):
        case = next(c for c in self.data['cases'] if c['case_id'] == 'relevant-after-position-200')
        self.assertEqual(ranked(ranking(case['run']), case['qrels'], 200)['AP'], 0)
        self.assertGreater(case['expected']['AP'], 0)


class ToolCalls(unittest.TestCase):
    @staticmethod
    def fits(spec, call):
        accepted, args = spec['accepted'], call['arguments']
        return (spec['name'] == call['name'] and set(args) <= set(accepted)
                and all(k in args or v['absent_allowed'] for k, v in accepted.items())
                and all(any(type(x) is type(args[k]) and x == args[k] for x in accepted[k]['values']) for k in args))

    def matched(self, expected, actual):
        best = 0
        for i, call in enumerate(actual):
            for j, spec in enumerate(expected):
                if self.fits(spec, call):
                    rest = expected[:j] + expected[j + 1:]
                    best = max(best, 1 + self.matched(rest, actual[i + 1:]))
        return best

    def test_every_case(self):
        for case in reference('tool_call_matching')['cases']:
            with self.subTest(case['case_id']):
                expected, actual, want = case['expected_calls'], case['actual_calls'], case['expected']
                n = self.matched(expected, actual)
                self.assertEqual(n, want['matched'])
                self.assertEqual(n == len(expected) == len(actual), want['exact_match'])
                self.assertEqual(n / len(actual) if actual else None, want['precision'])
                self.assertEqual(n / len(expected) if expected else None, want['recall'])


class RepeatedSuccess(unittest.TestCase):
    def test_counts_of_all_subsets(self):
        for task in reference('repeated_success')['tasks']:
            trials = [True] * task['c'] + [False] * (task['n'] - task['c'])
            for k, want in task['expected'].items():
                with self.subTest(task=task['task_id'], k=k):
                    subsets = list(combinations(trials, int(k)))
                    self.assertAlmostEqual(float(Fraction(sum(map(any, subsets)), len(subsets))), want['pass_at_k'])
                    self.assertAlmostEqual(float(Fraction(sum(map(all, subsets)), len(subsets))), want['pass_hat_k'])

    def test_sequences_and_boundaries(self):
        data = reference('repeated_success')
        for case in data['sequences']:
            self.assertEqual(case['trials'][0], case['first_attempt_success'])
            self.assertEqual(any(case['trials']), case['success_after_retries'])
            self.assertEqual(len(case['trials']), case['attempts_charged'])
        above = data['boundaries'][0]
        self.assertGreater(above['k'], above['n'])
        self.assertIsNone(above['expected'])


class EngineeringNumbers(unittest.TestCase):
    data = reference('engineering_numeric')

    def test_truss_satisfies_equilibrium_with_the_published_forces(self):
        case = self.data['cases'][0]
        nodes, load = case['inputs']['nodes'], case['inputs']['load_node_4_kip']
        for axis in (0, 1):
            total = 0.0
            for e in case['inputs']['elements']:
                delta = [nodes['4'][i] - nodes[str(e['from_node'])][i] for i in (0, 1)]
                total += case['expected_published'][f"axial_kip_{e['id']}"] * delta[axis] / (delta[0] ** 2 + delta[1] ** 2) ** .5
            self.assertAlmostEqual(total, load[axis], delta=2e-3)
        for key, value in case['expected_published'].items():
            self.assertAlmostEqual(case['expected_computed'][key], value, delta=5e-6 * abs(value))

    def test_closed_forms(self):
        got = {c['case_id']: c['expected'] for c in self.data['cases'][1:]}
        self.assertEqual(got, {'axial-bar': 0.5, 'cantilever-tip': 5 / 3, 'simply-supported-uniform': 0.5208333333333334})


class Timing(unittest.TestCase):
    def test_statistics_match_the_standard_library(self):
        import statistics
        data = reference('timing_statistics')
        for case in data['cases']:
            values, want = case['values'], case['expected']
            if not values:
                self.assertIsNone(want)
                continue
            self.assertAlmostEqual(want['mean'], statistics.fmean(values))
            self.assertAlmostEqual(want['median'], statistics.median(values))
            if len(values) > 1:
                self.assertAlmostEqual(want['stdev'], statistics.stdev(values))
                q = statistics.quantiles(values, n=4, method='inclusive')
                self.assertEqual([want['q1'], want['q3']], [q[0], q[2]])
            else:
                self.assertIsNone(want['stdev'])
        self.assertEqual(data['cases'][1]['expected']['outliers'], [100.0])
        half, zero = data['comparisons']
        self.assertEqual(half['expected']['speedup'], 2.0)
        self.assertEqual(half['expected']['reduction_percent'], 50.0)
        # means 12 and 6, variances 2.5 and 0.5, pooled 1.5, standard error sqrt(1.5 * 2 / 5)
        self.assertAlmostEqual(half['expected']['t'], 6 / (1.5 * 0.4) ** 0.5)
        self.assertIsNone(zero['expected']['speedup'])


class TaskResolution(unittest.TestCase):
    def test_rule(self):
        data = reference('task_resolution')
        need = data['fail_to_pass'] + data['pass_to_pass']
        got = [c['patch_applied'] and all(c['status'].get(t) == 'passed' for t in need) for c in data['cases']]
        self.assertEqual(got, [c['expected_resolved'] for c in data['cases']])
        self.assertEqual(sum(got), data['aggregate']['resolved'])

    def test_offline_agent_task_patches(self):
        task = next(f for f in load(CASES / 'offline_comparisons.json')['families'] if f['family'] == 'agent tasks')['task']

        def resolved(source):
            space = {}
            exec(compile(source, 'case', 'exec'), space)
            fix, keep = task['fail_to_pass'][0], task['pass_to_pass'][0]
            try:
                space[task['function']](*keep['args'])
                return False
            except ValueError:
                return space[task['function']](*fix['args']) == fix['returns']
        self.assertTrue(resolved(task['reference_source']))
        self.assertFalse(resolved(task['defect_source']))
        self.assertFalse(resolved(task['regressing_source']))


class Register(unittest.TestCase):
    sources = {s['id']: s for s in load(RESEARCH / 'sources.json')['sources']}
    rows = load(RESEARCH / 'metric-crosswalk.json')['rows']

    def test_every_row_has_all_fields_and_a_known_source(self):
        fields = ('original_name question unit formula numerator denominator population scorer_revision conditions local_metric '
                  'reproducibility_limits evidence_link decision reason original_definition').split()
        self.assertEqual(len({r['id'] for r in self.rows}), len(self.rows))
        for row in self.rows:
            with self.subTest(row['id']):
                self.assertFalse([f for f in fields if f not in row])
                self.assertIn(row['source_id'], self.sources)
                self.assertIn(row['decision'], {'adopt', 'adapt', 'reject'})
                self.assertTrue(row['reason'] and row['evidence_link'])

    def test_a_source_that_nobody_read_supports_no_claim(self):
        for source in self.sources.values():
            if source['verification_status'] == 'not_accessed':
                self.assertEqual((source['claims_supported'], source['access_date']), ([], None), source['id'])
                self.assertTrue(source['missing_reason'])
        for row in self.rows:
            if row['verification_status'] == 'verified_local':
                self.assertTrue(self.sources[row['source_id']]['verification_status'].startswith('read_'), row['id'])

    def test_case_sources_exist_and_bibliography_links_every_url(self):
        for path in CASES.glob('*/reference.json'):
            self.assertLessEqual(set(load(path)['source_ids']), set(self.sources), path)
        page = (ROOT / 'docs/benchmarks/bibliography.md').read_text(encoding='utf-8')
        for source in self.sources.values():
            if source['stable_url']:
                self.assertIn(source['stable_url'], page)

    def test_tracked_case_files_stay_below_two_megabytes(self):
        self.assertLess(sum(p.stat().st_size for p in CASES.rglob('*') if p.is_file()), 2_000_000)


if __name__ == '__main__':
    unittest.main()

"""Checks of the benchmark source register, metric cross-reference and reference answers."""
import json
import re
import unittest
from fractions import Fraction
from itertools import combinations
from math import comb, hypot, log2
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


class PublishedRetrieval(unittest.TestCase):
    data = load(CASES / 'ranked_retrieval/trec_eval_published.json')

    def values(self, name, order):
        """Measures of one published run with the tie order of the caller."""
        run, per_query = self.data['runs'][name], {}
        for query in self.data['qrels'] if run['complete'] else run['run']:
            rows = run['run'].get(query, [])
            qrels = self.data['qrels'][query]
            relevant = {d for d, level in qrels.items() if level > 0}
            docs = order(rows)
            hits = [i for i, d in enumerate(docs, 1) if d in relevant]
            ideal = sorted((qrels[d] for d in relevant), reverse=True)

            def dcg(gains, k):
                return sum(g / log2(i + 1) for i, g in enumerate(gains[:k], 1))
            gains = [max(qrels.get(d, 0), 0) for d in docs]
            got = {'num_ret': len(docs), 'num_rel': len(relevant), 'num_rel_ret': len(hits),
                   'map': sum(n / i for n, i in enumerate(hits, 1)) / len(relevant), 'recip_rank': 1 / hits[0] if hits else 0,
                   'ndcg': dcg(gains, len(gains)) / dcg(ideal, len(ideal))}
            for k in (5, 10, 20, 100, 1000):
                found = sum(i <= k for i in hits)
                got.update({f'P_{k}': found / k, f'recall_{k}': found / len(relevant), f'ndcg_cut_{k}': dcg(gains, k) / dcg(ideal, k)})
            per_query[query] = got
        per_query['all'] = {m: sum(q[m] for q in per_query.values()) / len(per_query) for m in got if not m.startswith('num')}
        return run['expected'], per_query

    def differences(self, name, order):
        want, got = self.values(name, order)
        pairs = [(q, m, v, got[q][m]) for q, row in want.items() for m, v in row.items()]
        return len(pairs), [p for p in pairs if (p[2] != str(p[3]) if p[1].startswith('num') else p[2] != f'{p[3]:.4f}')]

    @staticmethod
    def tie(reverse):
        return lambda rows: [d for d, _ in sorted(sorted(rows, reverse=reverse), key=lambda r: -r[1])]

    def test_every_published_value(self):
        counts = [self.differences(name, self.tie(True)) for name in self.data['runs']]
        self.assertEqual([c[1] for c in counts], [[], []])
        self.assertEqual(sum(c[0] for c in counts), 162)

    def test_ascending_ties_miss_published_values(self):
        self.assertTrue(self.differences('shorter-run', self.tie(False))[1])

    def test_both_published_runs_hold_tied_scores(self):
        for run in self.data['runs'].values():
            self.assertTrue(any(len({s for _, s in rows}) < len(rows) for rows in run['run'].values()))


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


    @staticmethod
    def source_verdict(case):
        """The call rule of the Berkeley evaluator for the features of the listed cases."""
        def plain(v):
            return re.sub(r"[ ,./\-_*^]", '', v).lower().replace("'", '"') if isinstance(v, str) else v

        def valid(spec, call):
            args = dict(call['arguments'])
            if case.get('parameter_type') == 'float':
                args = {k: float(v) if type(v) is int else v for k, v in args.items()}
            return (spec['name'] == call['name'] and set(args) == set(spec['accepted'])
                    and all(plain(args[k]) in map(plain, v['values']) for k, v in spec['accepted'].items()))
        expected, free = case['expected_calls'], list(case['actual_calls'])
        if len(expected) != len(free):
            return False
        for spec in expected:
            first = next((c for c in free if valid(spec, c)), None)
            if first is None:
                return False
            free.remove(first)
        return True

    def test_rule_differences_of_the_source(self):
        cases = reference('tool_call_matching')['source_rule_differences']
        self.assertEqual(len(cases), 3)
        for case in cases:
            with self.subTest(case['case_id']):
                n = self.matched(case['expected_calls'], case['actual_calls'])
                self.assertEqual(n == len(case['expected_calls']) == len(case['actual_calls']), case['local_exact_match'])
                self.assertEqual(self.source_verdict(case), case['bfcl_valid'])
                self.assertNotEqual(case['local_exact_match'], case['bfcl_valid'])


class RepeatedSuccess(unittest.TestCase):
    def test_published_table_of_tau_bench(self):
        data, unequal = load(CASES / 'repeated_success/tau_bench_published.json'), []
        for row in data['sets']:
            self.assertEqual(len(row['successes_per_task']), row['tasks'])
            for k, printed in row['published_pass_hat_k'].items():
                n = row['trials_per_task']
                value = float(sum(Fraction(comb(c, int(k)), comb(n, int(k))) for c in row['successes_per_task']) / row['tasks'])
                self.assertAlmostEqual(value, row['computed_pass_hat_k'][k])
                if abs(value - printed) > 0.0006:
                    unequal.append((row['file'], int(k)))
        known = data['known_difference']
        self.assertEqual(unequal, [(known['file'], known['k'])])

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

    def case(self, name):
        return next(c for c in self.data['cases'] if c['case_id'] == name)

    def test_closed_forms(self):
        got = {c['case_id']: c['expected'] for c in self.data['cases'] if c['kind'] == 'closed_form_derivation'}
        self.assertEqual(got, {'axial-bar': 0.5, 'cantilever-tip': 5 / 3, 'simply-supported-uniform': 0.5208333333333334,
                               'aisc-dg25-cantilever': 10 * 196 ** 3 / (3 * 29500 * 2150)})

    def test_three_bar_truss_satisfies_equilibrium_and_compatibility(self):
        case = self.case('popov-three-bar-truss')
        nodes, want, total = case['inputs']['nodes'], case['expected_published'], [0.0, 0.0]
        for e in case['inputs']['elements']:
            delta = [a - b for a, b in zip(nodes['4'], nodes[str(e['from_node'])])]
            length = hypot(*delta)
            force = want[f"axial_kip_{e['id']}"]
            total = [t + force * d / length for t, d in zip(total, delta)]
            stretch = (want['ux_in'] * delta[0] + want['uy_in'] * delta[1]) / length
            self.assertAlmostEqual(force, case['inputs']['E_ksi'] * e['area_in2'] * stretch / length, delta=1e-9)
        for got, load_ in zip(total, case['inputs']['load_node_4_kip']):
            self.assertAlmostEqual(got, load_, delta=1e-9)

    def test_published_eigenvalues_are_roots(self):
        case = self.case('three-springs-eigenvalues')
        k, m = case['inputs']['K'], case['inputs']['M_diagonal']

        def determinant(x):
            a, b, c = (k[i][i] - x * m[i] for i in range(3))
            return a * b * c - a * k[1][2] ** 2 - c * k[0][1] ** 2
        self.assertEqual(len(case['expected']), 3)
        for x in case['expected']:
            self.assertLess(determinant(x * (1 - 1e-12)) * determinant(x * (1 + 1e-12)), 0)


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


class PublishedTiming(unittest.TestCase):
    data = load(CASES / 'timing_statistics/pyperf_published.json')

    def test_every_published_comparison(self):
        import statistics as st
        base = self.data['values'][self.data['baseline']]
        for version, rows in self.data['expected'].items():
            ratios = []
            for name, want in rows.items():
                a, b = base[name], self.data['values'][version][name]
                self.assertEqual((len(a), len(b)), (60, 60))
                ratio = st.mean(b) / st.mean(a)
                ratios.append(ratio)
                t = (st.mean(a) - st.mean(b)) / ((st.variance(a) + st.variance(b)) / 2 * 2 / 60) ** .5
                got = [f'{f(v) * 1e6:.2f}' for v in (a, b) for f in (st.mean, st.stdev)] + [self.words(ratio), abs(t) >= 1.984]
                self.assertEqual(got, list(want.values()), (version, name))
            self.assertEqual(self.words(st.geometric_mean(ratios)), self.data['expected_geometric_mean'][version])

    @staticmethod
    def words(ratio):
        return f'{1 / ratio:.2f}x faster' if ratio < 1 else f'{ratio:.2f}x slower'


class TaskResolution(unittest.TestCase):
    data = reference('task_resolution')

    def verdicts(self, kept):
        fix, keep = self.data['fail_to_pass'], self.data['pass_to_pass']
        return {c['case_id']: c['patch_applied'] and all(c['status'].get(t) in ('passed', 'xfail') for t in fix)
                and all(c['status'].get(t) in kept for t in keep) for c in self.data['cases']}

    def test_rule_of_the_code(self):
        got = self.verdicts(('passed', 'xfail', 'skipped'))
        self.assertEqual(got, {c['case_id']: c['expected_resolved'] for c in self.data['cases']})
        total = self.data['aggregate']
        self.assertEqual((len(got), sum(got.values())), (total['tasks'], total['resolved']))
        self.assertAlmostEqual(total['percent_resolved'], 100 * total['resolved'] / total['tasks'])
        self.assertAlmostEqual(total['percent_apply'], 100 * sum(c['patch_applied'] for c in self.data['cases']) / total['tasks'])

    def test_the_paper_rule_differs_for_a_skipped_preserved_test(self):
        code, paper = self.verdicts(('passed', 'xfail', 'skipped')), self.verdicts(('passed', 'xfail'))
        self.assertEqual([i for i in code if code[i] != paper[i]], ['test-skipped'])
        case = next(c for c in self.data['cases'] if c['case_id'] == 'test-skipped')
        self.assertIs(case['expected_resolved_by_paper_rule'], paper['test-skipped'])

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
            self.assertIn(row['verification_status'], {'verified_local', 'verified_source', 'not_verified'})
            if row['verification_status'] != 'not_verified':
                self.assertTrue(self.sources[row['source_id']]['verification_status'].startswith('read_'), row['id'])

    def test_a_source_read_at_its_address_names_version_license_and_section(self):
        for source in self.sources.values():
            if source['verification_status'] == 'read_original':
                for field in ('access_date', 'release_or_commit', 'exact_section', 'license', 'claims_supported', 'url_check'):
                    self.assertTrue(source[field], (source['id'], field))

    def test_code_links_name_a_commit(self):
        links = [s['scorer_permalink'] for s in self.sources.values()] + [r['evidence_link'] for r in self.rows]
        for link in links:
            if link and link.startswith('https://github.com/'):
                self.assertRegex(link, r'/(blob|tree)/[0-9a-f]{40}/')
        for row in self.rows:
            if '/blob/' in row['evidence_link']:
                self.assertIn(row['scorer_revision'], row['evidence_link'], row['id'])

    def test_every_comparison_has_a_known_class(self):
        data = load(CASES / 'offline_comparisons.json')
        classes = set(data['class_values'])
        for row in data['published_reproductions']:
            self.assertIn(row['comparison_class'], classes)
            self.assertEqual(load(CASES / row['data'])['comparison_class'], row['comparison_class'])
        for row in self.rows:
            self.assertIn(row['comparison_class'], classes | {None}, row['id'])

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

"""Tests of the knowledge suites: the scorers, the independent evaluator, the readers and the state after stopped work."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from harness.benchmark import context, model, suite  # noqa: E402
from harness.benchmark.suites import _knowledge as kb  # noqa: E402
from harness.benchmark.suites import construction, evidence, external, limits, reasoning, scale, search  # noqa: E402

SUITES = [module.SUITES[0] for module in (evidence, search, reasoning, construction, scale, limits, external)]


class Attempts(unittest.TestCase):
    """Run one case in this process with own folders."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        changed = mock.patch.dict(os.environ, {name: str(self.dir / name) for name in ('XDG_CACHE_HOME', 'XDG_CONFIG_HOME', 'XDG_STATE_HOME')})
        changed.start()
        self.addCleanup(changed.stop)

    def attempt(self, item, ident, variant, profile='standard'):
        """Return (score, output, observations, case, context)."""
        case = next(row for row in suite.cases_of(item, profile) if row.id == ident)
        choice = next(row for row in item.variants_of(case) if row.id == variant)
        absent = item.prerequisites(case, choice)
        if absent:
            self.skipTest('; '.join(absent))
        shared, folder = self.dir / f'shared-{ident}', self.dir / f'{ident}-{variant}'
        if not shared.exists():
            shared.mkdir()
            item.prepare(context.Context(shared, shared, self.dir / 'evidence', seed=1, phase='prepare'), case)
        folder.mkdir()
        hidden = model.Case.from_json(dict(case.to_json(), expected=None))       # the runner hides the answer
        ctx = context.Context(folder, shared, self.dir / 'evidence', seed=1)
        output = json.loads(json.dumps(item.run(ctx, hidden, choice, item.setup(ctx, hidden, choice))))
        return self.score(item, case, choice, output), output, {row.metric: row.value for row in ctx.observations}, case, choice

    def score(self, item, case, choice, output):
        folder = self.dir / 'score'
        folder.mkdir(exist_ok=True)
        return item.score(context.Context(folder, folder, folder, seed=1, phase='score'), case, choice, output)


class Contract(unittest.TestCase):
    def test_each_profile_gives_valid_cases_and_variants(self):
        for item in SUITES:
            sizes = []
            for profile in model.PROFILES:
                cases = suite.cases_of(item, profile)
                sizes.append(len(cases))
                self.assertEqual(len({case.id for case in cases}), len(cases), item.id)
                for case in cases:
                    self.assertTrue(list(item.variants_of(case)), f'{item.id} {case.id}')
            self.assertTrue(0 < sizes[0] < sizes[1] <= sizes[2], f'{item.id}: {sizes}')

    def test_each_comparison_names_known_variants_and_metrics(self):
        core = {row['id'] for row in json.loads((ROOT / 'harness/benchmark/metrics/core.json').read_text())}
        for item in SUITES:
            names, metrics = {row.id for row in item.variants}, core | {row.id for row in item.metrics}
            for row in item.comparisons:
                self.assertTrue({row.baseline, row.candidate} <= names, f'{item.id} {row.id}')
                self.assertTrue(set(row.metrics) <= metrics, f'{item.id} {row.id}')

    def test_development_and_held_out_queries_are_different(self):
        for group in json.loads((ROOT / 'benchmarks/cases/search/corpus.json').read_text())['groups']:
            both = [{row['text'].lower() for row in group[split]} for split in ('development', 'held_out')]
            self.assertFalse(both[0] & both[1], group['id'])


class Search(Attempts):
    def test_scores_separate_missing_unrelated_and_ranked_records(self):
        def row(order, stop='end'):
            return [dict(query_id='q', order=order, stop=stop, first_s=0.1, complete_s=0.1, pages=1)]
        self.assertTrue(search.score_rankings(dict(q={'a': 2, 'b': 1}), row(['b', 'a'])).passed)
        self.assertEqual(search.score_rankings(dict(q={'a': 2}), row([])).failures[0].kind, 'false-absence')
        self.assertEqual(search.score_rankings(dict(q={'a': 2}), row([], 'open')).failures[0].kind, 'missing-evidence')
        self.assertEqual(search.score_rankings(dict(q={}), row(['x'])).failures[0].kind, 'unsupported-claim')
        self.assertTrue(search.score_rankings(dict(q={}), row([])).passed)
        late = [f'x{number}' for number in range(10)] + ['a']
        self.assertFalse(search.score_rankings(dict(q={'a': 2}), row(late)).passed)
        self.assertTrue(search.score_rankings(dict(q={'a': 2}), row(late[1:])).passed)

    def test_words_find_a_record_that_the_exact_text_misses(self):
        for variant, correct in (('words', True), ('exact', False)):
            self.assertEqual(self.attempt(search.SUITES[0], 'words-development-1000', variant)[0].passed, correct)


class Reasoning(Attempts):
    def test_evaluator_applies_dates_exceptions_and_numbers(self):
        day = '2026-12-07'
        rule = dict(rule_id='r', body=[['?x', 'a', '?v']], head=['?x', 'is', 'b'], filters=[['?v', '>', 80]])
        self.assertIn(('t', 'is', 'b'), reasoning.evaluate([['t', 'a', '100']], [rule], day))
        self.assertNotIn(('t', 'is', 'b'), reasoning.evaluate([['t', 'a', '80']], [rule], day))
        self.assertNotIn(('t', 'is', 'b'), reasoning.evaluate([['t', 'a', '9']], [rule], day))
        self.assertFalse(reasoning.evaluate([['t', 'a', 'x', dict(valid_until=day)]], [], day))
        self.assertTrue(reasoning.evaluate([['t', 'a', 'x', dict(valid_from=day)]], [], day))
        self.assertNotIn(('t', 'is', 'b'), reasoning.evaluate([['t', 'a', '100']], [dict(rule, valid_until=day)], day))
        self.assertNotIn(('t', 'is', 'b'), reasoning.evaluate([['t', 'a', '100'], ['t', 'no', 'y']], [dict(rule, negated=[[['?x', 'no', 'y']]])], day))

    def test_claims_need_one_basis_and_convert_units(self):
        def claim(ident, value, unit='mm', conditions='20 C', **more):
            return dict(id=ident, value=value, unit=unit, quantity='q', applicability=dict(scope='s', conditions=conditions), **more)
        self.assertEqual(reasoning.claim_conflicts([claim('a', 25.4), claim('b', 1, 'in')]), [])
        self.assertEqual(reasoning.claim_conflicts([claim('b', 5), claim('a', 5, 'um')]), [['a', 'b']])
        self.assertEqual(reasoning.claim_conflicts([claim('a', 1), claim('b', 2, conditions='90 C')]), [])
        self.assertEqual(reasoning.claim_conflicts([claim('a', 1, uncertainty=0.5), claim('b', 2, uncertainty=0.5)]), [])
        self.assertEqual(reasoning.claim_conflicts([claim('a', 1, uncertainty=0.5), claim('b', 2.01, uncertainty=0.5)]), [['a', 'b']])

    def test_product_result_passes_and_a_changed_result_fails(self):
        item = reasoning.SUITES[0]
        score, output, _, case, choice = self.attempt(item, 'exception', 'product')
        self.assertTrue(score.passed, score.failures)
        lost = dict(output, facts=[])
        extra = dict(output, facts=output['facts'] + [['x:p2', 'x:needs', 'x:ShaftSeal']])
        proof = dict(output, proofs=[dict(row, premises=[['x:p9', 'rdf:type', 'x:Pump']]) for row in output['proofs']])
        conflict = dict(output, conflicts=[['x:a', 'x:b', '1', '2']])
        for changed in (lost, extra, proof, conflict):
            self.assertFalse(self.score(item, case, choice, changed).passed)

    def test_random_programs_agree_with_the_evaluator(self):
        for number in range(3):
            self.assertTrue(self.attempt(reasoning.SUITES[0], f'random-{number:02d}', 'product')[0].passed)


class Limits(Attempts):
    def test_score_separates_a_silent_end_from_a_visible_stop(self):
        item = limits.SUITES[0]
        case = next(row for row in suite.cases_of(item, 'quick'))
        output = dict(examined=30, pages=1, stop='end', reason='', values=['42'], first_valid_position=20)

        def score(**changes):
            return self.score(item, case, item.variants[1], dict(output, **changes))
        self.assertEqual(score().outcome, 'correct')
        self.assertEqual([row.kind for row in score(examined=20, values=[]).failures], ['silent-truncation'])
        self.assertEqual(score(examined=20).failures[0].kind, 'silent-truncation')       # the remainder is hidden
        stopped = score(examined=20, values=[], stop='refused', reason='offset')
        self.assertEqual((stopped.outcome, stopped.failures[0].kind), ('abstained', 'limit'))
        self.assertEqual(score(examined=20, stop='open', reason='limit').outcome, 'correct')
        self.assertEqual(score(values=['42', '7']).failures[0].kind, 'wrong-result')

    def test_page_reader_follows_each_page_and_names_the_stop(self):
        rows = list(range(7))

        def call(args, size=3, last=None):
            after = args.get('offset', 0) + size
            more = after < len(rows)
            return dict(matches=rows[args.get('offset', 0):after], page=dict(has_more=more, next_offset=after if more and after != last else None))
        self.assertEqual(kb.read_pages(call, {})['rows'], rows)
        self.assertEqual(kb.read_pages(call, {})['stop'], 'end')
        self.assertEqual(kb.read_pages(lambda args: call(args, last=6), {})['stop'], 'open')

        def refuses(args):
            if args.get('offset'):
                raise ValueError('offset')
            return call(args)
        self.assertEqual(kb.read_pages(refuses, {})['stop'], 'refused')
        self.assertEqual(kb.read_pages(lambda args: dict(matches=[], page=dict(has_more=False), outcome='incomplete'), {})['stop'], 'open')

    def test_record_after_the_page_limits_is_found_by_the_complete_reader(self):
        for variant in ('reference', 'index-pages'):
            score, output, *_ = self.attempt(limits.SUITES[0], 'position-201', variant)
            self.assertTrue(score.passed)
            self.assertEqual((output['examined'], output['first_valid_position']), (251, 201))

    def test_decisive_dependent_takes_the_requested_position(self):
        def digest(*row):
            return model.digest(json.dumps(row).encode())
        for position in (1, 5, 10):
            rows = limits.decisive_fact(digest, 10, position)
            order = sorted(rows, key=lambda row: digest(*row))
            self.assertEqual((len(rows), order[position - 1][1]), (10, 'x:excludes'))

    def test_inventory_distinguishes_page_defaults_from_hard_limits(self):
        rows = limits.declared_limits()
        defaults = {(r['file'], r['name'], r['value']) for r in rows if r['kind'] == 'default'}
        self.assertIn(('kb/search_index.py', 'page_size', 20), defaults)
        self.assertIn(('kb/catalog_search.py', 'limit', 80), defaults)
        self.assertIn(('kb/discovery.py', 'limit', 10), defaults)
        self.assertFalse(any(row['file'] == 'kb/search_index.py' and row['name'] == 'MAX_PAGE' for row in rows))

    def test_inventory_names_the_reply_limit_of_the_search(self):
        rows = limits.declared_limits()
        self.assertTrue(any(row['file'] == 'kb/catalog_search.py' and row['name'] == 'SEARCH_WIRE_LIMIT' for row in rows))
        self.assertFalse(any(row['file'].startswith('harness/benchmark/') for row in rows))


class Evidence(Attempts):
    def test_distance_order_and_cells(self):
        self.assertEqual([evidence.distance(*pair) for pair in (('', ''), ('abc', 'abc'), ('abc', 'axc'), ('abc', ''), ('kitten', 'sitting'))], [0, 0, 1, 3, 3])
        text = 'Grade    Yield    Hardness\nA12      235      120\nB40               90'
        self.assertEqual(evidence.table_rows(text, ['Grade', 'Yield', 'Hardness']), [['Grade', 'Yield', 'Hardness'], ['A12', '235', '120'], ['B40', '', '90']])
        self.assertEqual(evidence.table_rows('no table', ['Grade']), [])

    def test_changed_text_page_and_quote_fail(self):
        item = evidence.SUITES[0]
        score, output, _, case, choice = self.attempt(item, 'single-column', 'layout')
        self.assertTrue(score.passed, score.failures)
        for changed in (dict(output, pages=[output['pages'][0]]), dict(output, pages=output['pages'][::-1]), dict(output, quotes=[[1], [3], [], []]),
                        dict(output, quotes=[[2], [3], [2], []])):
            self.assertFalse(self.score(item, case, choice, changed).passed)

    def test_pipeline_repairs_columns_and_names_unread_sources(self):
        item = evidence.SUITES[0]
        self.assertFalse(self.attempt(item, 'two-columns', 'layout')[0].passed)
        self.assertTrue(self.attempt(item, 'two-columns', 'pipeline')[0].passed)
        score, output, _, case, choice = self.attempt(item, 'missing-source', 'pipeline')
        self.assertTrue(score.passed, score.failures)
        hidden = self.score(item, case, choice, dict(output, unread=['absent', 'damaged']))
        self.assertEqual([row.value for row in hidden.observations if row.metric == 'evidence.hidden_sources'], [1])


class Construction(Attempts):
    def test_builds_store_equal_content_in_each_mode(self):
        rows = [self.attempt(construction.SUITES[0], 'build-50', variant) for variant in ('batch', 'per-record', 'shuffled')]
        self.assertTrue(all(row[0].passed for row in rows))
        self.assertEqual(rows[0][1]['rows'], rows[2][1]['rows'])
        score = self.score(construction.SUITES[0], rows[0][3], rows[0][4], dict(rows[0][1], rows=rows[0][1]['rows'][1:]))
        self.assertFalse(score.passed)

    def test_refused_record_leaves_no_partial_content(self):
        item = construction.SUITES[0]
        _, output, _, case, choice = self.attempt(item, 'wrong-record', 'batch')
        self.assertEqual(output['rows'], [])
        self.assertNotEqual(output['exit_code'], 0)
        partial = self.score(item, case, choice, dict(output, rows=[['entity', 'x:C00000', 'class']]))
        self.assertIn('content after a refusal', partial.failures[0].summary)
        self.assertTrue(self.attempt(item, 'wrong-record', 'per-record')[0].passed)

    def test_stopped_build_completes_in_the_next_load(self):
        self.assertTrue(self.attempt(construction.SUITES[0], 'interrupted-build', 'batch')[0].passed)

    def test_seeded_fault_is_found_and_a_clean_build_gives_none(self):
        self.assertTrue(self.attempt(construction.SUITES[0], 'fault-class-without-parent', 'batch')[0].passed)
        self.assertEqual(self.attempt(construction.SUITES[0], 'clean', 'batch')[1]['defects'], {})


class Scale(Attempts):
    def test_scan_and_index_give_the_known_records(self):
        for variant in ('scan', 'index'):
            score, output, seen, *_ = self.attempt(scale.SUITES[0], 'records-1000', variant)
            self.assertTrue(score.passed, score.failures)
            self.assertLessEqual(seen['scale.latency_p50'], seen['scale.latency_p99'])
        self.assertEqual([len(scale.expected(count, 'w50')) for count in (50, 51, 1047, 1048)], [0, 1, 1, 2])

    def test_stopped_index_build_gives_no_wrong_answer(self):
        score, output, *_ = self.attempt(scale.SUITES[0], 'stopped-index-build', 'index')
        self.assertTrue(score.passed, score.failures)
        self.assertNotEqual(output['exit_code'], 0)

    def test_readers_beside_a_writer_see_complete_transactions(self):
        score, output, _, case, choice = self.attempt(scale.SUITES[0], 'writer-beside-readers', 'scan')
        self.assertTrue(score.passed, score.failures)
        for changes in (dict(errors=1), dict(wrong=1), dict(integrity='damaged'), dict(stored_as_written=False)):
            self.assertFalse(self.score(scale.SUITES[0], case, choice, dict(output, **changes)).passed)


class External(Attempts):
    def test_scorers_reproduce_the_reference_and_the_published_values(self):
        for name, (check, *_) in external.CHECKS.items():
            wrong = [row for row, equal in check() if not equal and row not in external.KNOWN]
            self.assertEqual(wrong, [], name)

    def test_a_wrong_scorer_gives_no_result(self):
        item = external.SUITES[0]
        score, output, _, case, choice = self.attempt(item, 'retrieval', 'substring')
        self.assertNotEqual(score.outcome, 'unscored')
        with mock.patch.dict(external.GATE, retrieval=lambda: [('one', False)]):
            blocked = self.score(item, case, choice, output)
        self.assertEqual((blocked.passed, blocked.outcome, blocked.observations), (False, 'unscored', []))

    def test_resolution_rule_separates_the_patches(self):
        values = {name: self.attempt(external.SUITES[0], 'agent-task', name)[0] for name in ('empty-patch', 'regressing-patch', 'reference-patch')}
        self.assertTrue(all(score.passed for score in values.values()))
        self.assertEqual([next(row.value for row in score.observations if row.metric == 'external.resolved') for score in values.values()], [0, 0, 1])

    def test_repeated_success_boundaries(self):
        self.assertIsNone(external.repeated(3, 3, 4))
        self.assertEqual(external.repeated(3, 3, 3), dict(pass_at_k=1.0, pass_hat_k=1.0))
        self.assertEqual(external.repeated(3, 0, 1), dict(pass_at_k=0.0, pass_hat_k=0.0))
        self.assertIsNone(external.describe([]))
        self.assertIsNone(external.compare_times([0.0, 0.0], [1.0, 1.0])['speedup'])


if __name__ == '__main__':
    unittest.main()

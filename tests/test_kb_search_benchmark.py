"""Check the offline SQLite search benchmark without creating large fixtures."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from benchmarks import kb_search


class KbSearchBenchmarkTests(unittest.TestCase):
    def test_judged_queries_cover_requested_categories(self):
        self.assertEqual({case['name'] for case in kb_search.CASES},
                         {'id', 'phrase', 'typo', 'alias', 'multiword', 'negative'})

    def test_percentiles_and_judged_precision_recall(self):
        self.assertEqual(kb_search.percentile([1, 2, 3, 4, 5], .5), 3)
        self.assertEqual(kb_search.percentile([1, 2, 3, 4, 5], .95), 5)
        self.assertEqual(kb_search.score(['a', 'b'], ['a', 'c']),
                         {'precision_at_r': .5, 'precision_at_10': .1, 'precision_at_10_max': .2,
                          'false_positive_count_at_10': 1, 'recall': .5, 'hits_at_10': 1, 'relevant_count': 2})
        self.assertIsNone(kb_search.score([], [])['recall'])

    def test_a_perfect_result_has_the_precision_1_and_a_case_without_judged_records_has_none(self):
        perfect = kb_search.score(['a', 'x', 'y'], ['a'])
        self.assertEqual((perfect['precision_at_r'], perfect['precision_at_10'], perfect['precision_at_10_max']),
                         (1, .1, .1))
        self.assertEqual(kb_search.score(['x', 'a'], ['a'])['precision_at_r'], 0)
        negative = kb_search.score(['x', 'y'], [])
        self.assertIsNone(negative['precision_at_r'])
        self.assertEqual(negative['false_positive_count_at_10'], 2)

    def test_a_censored_sample_marks_each_value_that_it_determines(self):
        samples = [(10, False), (5000, True), (20, False)]
        self.assertEqual(kb_search.time_statistic(samples), (20, False))
        self.assertEqual(kb_search.time_statistic(samples, .95), (5000, True))
        self.assertEqual(kb_search.time_statistic([(10, False), (30, True)]), (20, True))
        self.assertEqual(kb_search.time_statistic([]), (None, False))

    def run_main(self, folder, *arguments):
        out, err = io.StringIO(), io.StringIO()
        file = Path(folder) / 'result.json'
        with redirect_stdout(out), redirect_stderr(err):
            code = kb_search.main(['--synthetic-db', str(Path(folder) / 'fixture.sqlite3'), '--out', str(file),
                                   '--repeats', '1', *arguments])
        return code, json.loads(file.read_text()), err.getvalue()

    def test_a_reused_fixture_with_another_row_count_is_measured_and_marked(self):
        with tempfile.TemporaryDirectory() as folder:
            code, result, errors = self.run_main(folder, '--synthetic-rows', '50')
            self.assertEqual((code, result['synthetic']['row_count_match'], errors), (0, True, ''))
            code, result, errors = self.run_main(folder, '--synthetic-rows', '100')
        self.assertEqual(code, 4)
        corpus = result['synthetic']
        self.assertEqual((corpus['requested_rows'], corpus['rows'], corpus['row_count_match']), (100, 50, False))
        self.assertTrue(corpus['modes']['fts5']['queries'])
        self.assertIn('holds 50 rows, and the request names 100 rows', errors)

    def test_a_query_at_the_time_limit_stays_in_the_percentiles(self):
        real = kb_search.timed_query

        def slow(db, sql, params, timeout_s, deadline=None):
            if 'AX17' in str(params):
                raise sqlite3.OperationalError('interrupted')
            return real(db, sql, params, timeout_s, deadline)
        with tempfile.TemporaryDirectory() as folder, patch.object(kb_search, 'timed_query', side_effect=slow), \
                patch.object(kb_search, 'CASES', kb_search.CASES[:2]):
            result = kb_search.run_synthetic(Path(folder) / 'f.sqlite3', 20, 2, 3, 'fts5')['modes']['fts5']
        self.assertEqual((result['total_p95_ms'], result['total_p95_ms_lower_bound']), (3000, True))
        self.assertEqual(result['censored_count'], 2)
        self.assertEqual(result['queries'][0]['total_ms'], 3000)
        self.assertFalse(result['queries'][1]['total_ms_lower_bound'])

    def test_an_error_that_is_no_time_limit_adds_no_time(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
                kb_search, 'timed_query', side_effect=sqlite3.OperationalError('no such table')):
            result = kb_search.run_synthetic(Path(folder) / 'f.sqlite3', 20, 1, 3, 'fts5')['modes']['fts5']
        self.assertIsNone(result['total_p95_ms'])
        self.assertEqual(result['censored_count'], 0)
        self.assertEqual(result['queries'][0]['timed_out_or_failed'], ['no such table'])

    def test_the_result_states_the_vocabulary_that_a_typo_query_read(self):
        with tempfile.TemporaryDirectory() as folder:
            _, cut, errors = self.run_main(folder, '--synthetic-rows', '50', '--vocabulary-limit', '5')
            _, full, silence = self.run_main(folder, '--synthetic-rows', '50', '--vocabulary-limit', '0')
        words = cut['synthetic']['vocabulary']
        self.assertEqual(words['read'], 5)
        self.assertIn(f"read 5 of {words['total']} words", errors)
        self.assertEqual(full['synthetic']['vocabulary']['read'], words['total'])
        self.assertEqual(silence, '')
        self.assertGreaterEqual(kb_search.VOCABULARY_LIMIT, 200_000)

    def test_drawn_cases_cover_the_complete_table_and_repeat_with_the_seed(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE source_statement(statement_id TEXT, statement_text TEXT)')
            self.assertEqual(kb_search.existing_cases(db, 1), ([], {'seed': 1, 'statements': 0}))
            db.executemany('INSERT INTO source_statement VALUES(?,?)',
                           [(f'S-{i:03d}', f'Statement number{i} about bearings') for i in range(100)])
            cases, info = kb_search.existing_cases(db, 1)
            self.assertEqual((cases, info), kb_search.existing_cases(db, 1))
            self.assertEqual(info['statements'], 100)
            drawn = {case['relevant'][0] for seed in range(20) for case in kb_search.existing_cases(db, seed)[0]
                     if case['relevant']}
        self.assertGreater(max(drawn), 'S-090')
        self.assertLess(min(drawn), 'S-010')

    def test_sqlite_query_deadline_interrupts_work(self):
        with closing(sqlite3.connect(':memory:')) as db:
            with self.assertRaises(sqlite3.OperationalError):
                kb_search.timed_query(
                    db,
                    'WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT sum(x) FROM c',
                    (),
                    .001,
                )
            db.set_progress_handler(None, 0)

    def test_synthetic_build_search_and_index_metrics(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = Path(folder) / 'fixture.sqlite3'
            build_s = kb_search.create_synthetic(db_path, 200)
            self.assertGreaterEqual(build_s, 0)
            db = sqlite3.connect(db_path)
            db.execute('PRAGMA query_only=ON')
            for case, expected in zip(kb_search.CASES, ['R-ID-AX17', 'R-PHRASE-01', 'R-TYPO-01',
                                                          'R-ALIAS-01', 'R-MULTI-01', None]):
                sql, params = kb_search.synthetic_sql(db, case)
                rows, _, _ = kb_search.timed_query(db, sql, params, 2)
                if expected:
                    self.assertIn(expected, rows, case['name'])
                else:
                    self.assertEqual(rows, [], case['name'])
            self.assertEqual(db.execute('SELECT count(*) FROM records').fetchone()[0], 200)
            db.close()
            self.assertGreater(db_path.stat().st_size, 0)
            with closing(sqlite3.connect(db_path)) as index_db:
                self.assertGreater(kb_search.sqlite_index_bytes(index_db, 'search_fts'), 0)

    def test_timeout_and_runtime_bounds_are_enforced_by_arguments(self):
        with self.assertRaises(SystemExit):
            kb_search.main(['--synthetic-rows', '0'])
        with self.assertRaises(SystemExit):
            kb_search.main(['--timeout-seconds', '61'])


if __name__ == '__main__':
    unittest.main()

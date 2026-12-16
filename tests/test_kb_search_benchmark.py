"""Check the offline SQLite search benchmark without creating large fixtures."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from benchmarks import kb_search


class KbSearchBenchmarkTests(unittest.TestCase):
    def test_judged_queries_cover_requested_categories(self):
        self.assertEqual({case['name'] for case in kb_search.CASES},
                         {'id', 'phrase', 'typo', 'alias', 'multiword', 'negative'})

    def test_percentiles_and_judged_precision_recall(self):
        self.assertEqual(kb_search.percentile([1, 2, 3, 4, 5], .5), 3)
        self.assertEqual(kb_search.percentile([1, 2, 3, 4, 5], .95), 5)
        self.assertEqual(kb_search.score(['a', 'b'], ['a', 'c']),
                         {'precision_at_10': .1, 'recall': .5, 'hits_at_10': 1, 'relevant_count': 2})
        self.assertIsNone(kb_search.score([], [])['recall'])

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

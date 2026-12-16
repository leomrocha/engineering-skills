"""Exercise the production search benchmark without creating a large fixture."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'kb'))
from benchmarks import kb_search_production as benchmark


class ProductionSearchBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.sqlite3'
        self.cache = self.root / 'cache'
        self.env = patch.dict(os.environ, XDG_CACHE_HOME=str(self.cache))
        self.env.start()
        benchmark.create_synthetic(self.source, 80)

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_fixture_uses_production_schema_and_readonly_api(self):
        with closing(benchmark.readonly(self.source)) as db:
            self.assertEqual(db.execute('PRAGMA query_only').fetchone()[0], 1)
            self.assertEqual(db.execute('SELECT count(*) FROM source_statement').fetchone()[0], 80)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("INSERT INTO source_statement(statement_id,section_id) VALUES('blocked','SEC-BENCH')")
            result = benchmark.api_search(db, {
                'term': 'S-BENCH-ID-AX17', 'mode': 'exact', 'page_size': 10,
            })
        self.assertIn('S-BENCH-ID-AX17', [row['id'] for row in result['matches']])

    def test_bounded_fallback_and_indexed_results_cover_judged_categories(self):
        from search_index import build_index

        with closing(benchmark.readonly(self.source)) as db:
            fallback = benchmark.fallback_baseline(db, benchmark.SYNTHETIC_CASES)
            self.assertEqual({row['name'] for row in fallback},
                             {case['name'] for case in benchmark.SYNTHETIC_CASES})
            self.assertEqual(fallback[0]['index'], 'bounded-readonly-fallback')
            build_index(self.source)
            indexed = benchmark.query_samples(db, benchmark.SYNTHETIC_CASES, 1)
            by_name = {row['name']: row for row in indexed['queries']}
            for case in benchmark.SYNTHETIC_CASES:
                if case['relevant']:
                    self.assertGreater(by_name[case['name']]['quality']['hits_at_10'], 0, case['name'])
                else:
                    self.assertEqual(by_name[case['name']]['quality']['hits_at_10'], 0)
            self.assertEqual(by_name['alias']['source_index'], 'ready')

    def test_pagination_percentile_and_index_freshness(self):
        from search_index import _cache_path, build_index

        with closing(benchmark.readonly(self.source)) as db:
            build_index(self.source)
            pages = benchmark.page_check(db)
            self.assertEqual(pages['overlap_count'], 0)
            self.assertEqual(pages['first_next_offset'], 10)
            self.assertEqual(benchmark.percentile([1, 2, 3, 4, 5], .95), 5)
        with closing(sqlite3.connect(self.source)) as writer:
            writer.execute("UPDATE source_statement SET statement_text='freshness marker' WHERE statement_id='S-BENCH-UPDATE-01'")
            writer.commit()
        with closing(benchmark.readonly(self.source)) as db:
            stale = benchmark.api_search(db, {'term': 'freshness marker', 'mode': 'auto', 'page_size': 10})
            self.assertEqual(stale['sources'][0]['index'], 'bounded-readonly-fallback')
            self.assertIn('S-BENCH-UPDATE-01', [row['id'] for row in stale['matches']])
            refreshed = build_index(self.source)
            self.assertGreater(refreshed['changed_documents'], 0)
            current = benchmark.api_search(db, {'term': 'freshness marker', 'mode': 'auto', 'page_size': 10})
            self.assertIn('S-BENCH-UPDATE-01', [row['id'] for row in current['matches']])
            self.assertEqual(current['sources'][0]['index'], 'ready')
        self.assertTrue(_cache_path(self.source).is_file())

    def test_runtime_arguments_have_bounds(self):
        with self.assertRaises(SystemExit):
            benchmark.main(['--rows', '1'])
        with self.assertRaises(SystemExit):
            benchmark.main(['--max-runtime-seconds', '29'])


if __name__ == '__main__':
    unittest.main()

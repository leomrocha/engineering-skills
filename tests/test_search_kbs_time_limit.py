"""Check that search_kbs with no source list returns a reply within its time limit and a source list has no limit."""
from contextlib import ExitStack, closing
from pathlib import Path
import sqlite3
import sys
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import catalog_search
import search_index
from catalog_search import search_kbs
from mcp_catalog import catalog_dispatch, open_catalog, records
from resources import query

FINITE = 'WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<200000) SELECT count(*) FROM c'


def found(alias, outcome='complete', **state):
    """The rows and the state of a scan that found one statement."""
    row = dict(kind='statement', id='s-1', revision=None, score=1., matches=['bounded-scan'], fields={})
    return [row], dict(kb=alias, index='bounded-readonly-fallback', outcome=outcome, count=1, has_more=False, **state)


class SearchTimeLimitTests(unittest.TestCase):
    def scan(self, fallback):
        for patcher in (mock.patch.object(search_index, 'bounded_fallback', fallback),
                        mock.patch.object(catalog_search, 'exact_first', lambda *_: None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def dispatch(dbs, name, args):
        return {'result': dict(statement_id='s-1', statement_text='match')}

    def test_slow_source_gives_its_state_and_the_other_source_answers(self):
        with closing(sqlite3.connect(':memory:')) as slow, closing(sqlite3.connect(':memory:')) as fast:
            catalog = {'slow': {'tools': ['statements']}, 'fast': {'tools': ['statements']}}

            def fallback(db, alias, args, deadline, cap=None):
                if alias == 'slow':
                    time.sleep(max(0, deadline - time.monotonic()))
                    return found(alias, 'incomplete', reason='search deadline reached')
                return found(alias)

            self.scan(fallback)
            with mock.patch.object(catalog_search, 'SOURCE_SECONDS', 1):
                start = time.monotonic()
                result = search_kbs({'slow': slow, 'fast': fast}, catalog, {'term': 'match'}, self.dispatch, records)
                elapsed = time.monotonic() - start
            self.assertLess(elapsed, 10)
            self.assertEqual(result['requested'], [])
            self.assertEqual(result['selected'], ['slow', 'fast'])
            states = {state['kb']: state for state in result['sources']}
            self.assertEqual((states['slow']['outcome'], states['slow']['fallback_reason']),
                             ('incomplete', 'search deadline reached'))
            self.assertEqual(states['fast']['outcome'], 'complete_with_results')
            self.assertEqual({(m['kb'], m['id']) for m in result['matches']}, {('fast', 's-1'), ('slow', 's-1')})
            self.assertEqual(result['outcome'], 'incomplete')
            # search_kbs removes its progress handler: a later query on the same connection runs to the end.
            self.assertEqual(slow.execute(FINITE).fetchone()[0], 200000)

    def test_slow_source_leaves_time_for_the_links_of_a_page(self):
        with closing(sqlite3.connect(':memory:')) as slow, closing(sqlite3.connect(':memory:')) as fast:
            for db in (slow, fast):
                db.row_factory = sqlite3.Row
            def fallback(db, alias, args, deadline, cap=None):
                if alias == 'slow':
                    while time.monotonic() < deadline:
                        time.sleep(.01)
                    return [], dict(kb=alias, index='bounded-readonly-fallback', outcome='incomplete', count=0, has_more=False)
                return [], dict(kb=alias, index='bounded-readonly-fallback', outcome='complete', count=0, has_more=False)

            catalog = {'slow': {'tools': ['statements']}, 'fast': {'tools': ['statements']}}
            with mock.patch.object(catalog_search, 'SOURCE_SECONDS', .5), \
                    mock.patch.object(search_index, 'bounded_fallback', fallback), \
                    mock.patch.object(search_index, 'search', lambda *_: ([], dict(index='missing'))):
                start = time.monotonic()
                result = catalog_search.search_bounded({'slow': slow, 'fast': fast}, catalog, dict(term='match', page_size=5),
                                                       lambda *_: dict(result=[]), records, None, None)
                self.assertLess(time.monotonic() - start, 5)
            self.assertEqual({state['kb']: state['outcome'] for state in result['sources']},
                             {'slow': 'incomplete', 'fast': 'complete_no_match'})
            self.assertEqual(result['links'], [])

    def test_slow_link_search_gives_an_incomplete_link(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE VIEW statement_relationship AS WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL '
                       "SELECT x+1 FROM c) SELECT 'p' AS predicate, 'o' AS object_id, 's-1' AS subject_id "
                       'FROM c WHERE x = 0')
            catalog = {'one': {'tools': ['statements']}}
            self.scan(lambda db, alias, *_: found(alias))
            with mock.patch.object(catalog_search, 'LINK_SECONDS', 1):
                start = time.monotonic()
                result = search_kbs({'one': db}, catalog, {'term': 'match'}, self.dispatch, records)
                elapsed = time.monotonic() - start
        self.assertLess(elapsed, 10)
        self.assertEqual(result['sources'][0]['outcome'], 'complete_with_results')
        self.assertEqual([link['outcome'] for link in result['links']], ['incomplete'], result)
        self.assertEqual(result['outcome'], 'incomplete')

    def test_source_list_has_no_time_limit(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('CREATE TABLE statement_relationship (subject_id, predicate, object_id)')
            catalog = {'one': {'tools': ['statements']}}

            def fallback(db, alias, args, deadline, cap=None):
                time.sleep(.5)
                return found(alias) if time.monotonic() < deadline else found(alias, 'incomplete', reason='search deadline reached')

            self.scan(fallback)
            with mock.patch.object(catalog_search, 'SEARCH_SECONDS', .1):
                result = search_kbs({'one': db}, catalog, {'term': 'match', 'sources': ['one']}, self.dispatch, records)
                limited = search_kbs({'one': db}, catalog, {'term': 'match'}, self.dispatch, records)
        self.assertEqual(limited['sources'][0]['outcome'], 'incomplete')
        self.assertEqual(result['requested'], ['one'])
        self.assertEqual(result['sources'][0]['outcome'], 'complete_with_results')
        self.assertEqual([m['id'] for m in result['matches']], ['s-1'])
        self.assertEqual(result['outcome'], 'complete')

    def test_error_after_the_deadline_keeps_its_text(self):
        with closing(sqlite3.connect(':memory:')) as db:
            catalog = {'one': {'tools': ['statements']}}

            def fallback(*_):
                time.sleep(.3)
                raise ValueError('source error')

            self.scan(fallback)
            with mock.patch.object(catalog_search, 'SEARCH_SECONDS', .1):
                result = search_kbs({'one': db}, catalog, {'term': 'match'}, self.dispatch, records)
        self.assertEqual(result['sources'][0]['reason'], 'source error')

    def test_package_knowledge_bases_answer_with_no_source_list(self):
        # A run on the package knowledge bases with no source list took more than 600 s before the time limit.
        with ExitStack() as stack, mock.patch.object(catalog_search, 'SEARCH_SECONDS', 12), \
                mock.patch.object(catalog_search, 'LINK_SECONDS', 2):
            catalog, databases = open_catalog(None, stack, ROOT)
            dispatch = catalog_dispatch(catalog, query)
            start = time.monotonic()
            result = dispatch(databases, 'search_kbs', {'term': 'ontology'})
            elapsed = time.monotonic() - start
        self.assertLess(elapsed, 60)
        self.assertEqual(result['selected'], list(catalog))
        self.assertEqual([state['kb'] for state in result['sources']], list(catalog))
        states = {state['kb']: state for state in result['sources']}
        self.assertEqual(states['engineering']['outcome'], 'complete_with_results')
        self.assertTrue(result['matches'])


if __name__ == '__main__':
    unittest.main()

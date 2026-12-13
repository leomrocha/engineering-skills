"""Test outgoing requests and local MCP dispatch with controlled responses."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from urllib.parse import parse_qs, urlsplit

from provider_live import SharedQuota, authorize, query, retry_after
from resource_mcp import serve


class ProviderLive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.time = 10.0
        self.waits = []
        self.policy = dict(calls=2, window_seconds=4, attempts_per_page=2,
                           backoff_seconds=1, timeout_seconds=30,
                           user_agent='Fixture/1 (https://example.org/contact)')

    def quota(self):
        def wait(delay):
            self.waits.append(delay)
            self.time += delay
        return SharedQuota(self.policy, self.directory, now=lambda: self.time, sleep=wait)

    def test_explicit_public_phrase(self):
        self.assertEqual(authorize({'term': 'private path'}), ('local', None))
        with self.assertRaises(ValueError):
            authorize({'sources': ['wikipedia'], 'access': 'live', 'term': 'gear'})
        with self.assertRaises(ValueError):
            authorize({'sources': ['wikipedia'], 'access': 'live', 'public_query': 'key /path'})
        self.assertEqual(authorize({'sources': ['wikipedia'], 'access': 'external', 'public_query': 'guard plate'}),
                         ('external', 'guard plate'))

    def test_explicit_dbpedia_resource_scopes_but_preserves_text_match(self):
        args = dict(sources=['dbpedia'], access='live', public_query='Euler spiral')
        for bad in ['https://example.org/page', 'Euler_spiral> }', 'Euler/spiral']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                authorize(dict(args, dbpedia_resource=bad))
        with self.assertRaises(ValueError):
            authorize(dict(args, access='external', dbpedia_resource='Euler_spiral'))
        self.assertEqual(authorize(dict(args, dbpedia_resource='Euler_spiral')), ('live', 'Euler spiral'))
        queries = []

        def send(request, timeout):
            queries.append(parse_qs(urlsplit(request.full_url).query)['query'][0])
            return 200, {}, {'results': {'bindings': []}}

        scoped, _ = query('dbpedia', 'Euler spiral', self.quota(), send, resource='Euler_spiral')
        unscoped, _ = query('dbpedia', 'Euler spiral', self.quota(), send)
        self.assertEqual(scoped['resource'], 'http://dbpedia.org/resource/Euler_spiral')
        self.assertNotIn('resource', unscoped)
        self.assertIn('VALUES ?entity { <http://dbpedia.org/resource/Euler_spiral> }', queries[0])
        self.assertNotIn('VALUES', queries[1])
        self.assertTrue(all('CONTAINS(LCASE(STR(?label)),LCASE("Euler spiral"))' in q for q in queries))

    def test_continuation_retry_and_default_quota(self):
        cursor = {'continue': '-||', 'sroffset': 1}
        replies = iter([
            (200, {}, {'query': {'search': [{'pageid': 1}]}, 'batchcomplete': True, 'continue': cursor}),
            (200, {'Retry-After': '2'}, {'error': {'code': 'maxlag'}}),
            (200, {}, {'query': {'search': [{'pageid': 2}]}}),
        ])
        observed = []

        def send(request, timeout):
            parsed = urlsplit(request.full_url)
            observed.append(parse_qs(parsed.query))
            self.assertEqual(parsed.hostname, 'en.wikipedia.org')
            self.assertEqual(request.get_header('User-agent'), self.policy['user_agent'])
            if len(observed) == 1:
                self.time += 1.1
            return next(replies)

        state, rows = query('wikipedia', 'guard plate', self.quota(), send)
        self.assertEqual([row['pageid'] for row in rows], [1, 2])
        self.assertEqual(state['outcome'], 'complete_with_results')
        self.assertEqual(state['outbound_attempts'], 3)
        self.assertEqual([round(wait, 6) for wait in self.waits], [5.0, 2.0])
        self.assertNotIn('sroffset', observed[0])
        self.assertEqual(observed[1]['sroffset'], ['1'])
        self.assertEqual(observed[2], observed[1])
        self.assertTrue(all(args['srsearch'] == ['guard plate'] for args in observed))

        def dbpedia(request, timeout):
            self.assertEqual(urlsplit(request.full_url).hostname, 'dbpedia.org')
            return 200, {'X-SQL-State': 'S1TAT'}, {'results': {'bindings': [{'entity': {'value': 'urn:a'}}]}}

        state, rows = query('dbpedia', 'guard plate', self.quota(), dbpedia)
        self.assertEqual(state['outcome'], 'incomplete')
        self.assertEqual(len(rows), 1)
        self.assertEqual([round(wait, 6) for wait in self.waits], [5.0, 2.0, 2.0])

    def test_dbpedia_http_206_preserves_rows_without_claiming_completion(self):
        rows = [{'entity': {'value': 'urn:a'}}]
        for headers in ({'X-SQL-State': 'S1TAT'}, {}):
            with self.subTest(headers=headers):
                def send(request, timeout):
                    return 206, headers, {'results': {'bindings': rows}}

                result, returned = query('dbpedia', 'Euler spiral', self.quota(), send)
                self.assertEqual(result['outcome'], 'incomplete')
                self.assertEqual(result['reason'], 'DBpedia reported a partial result')
                self.assertEqual(result['attempts'][0]['status'], 206)
                self.assertEqual(result['outbound_attempts'], 1)
                self.assertEqual(returned, rows)

    def test_dbpedia_http_206_without_readable_body_stays_incomplete(self):
        def send(request, timeout):
            return 206, {'X-SQL-State': 'S1TAT'}, None

        result, returned = query('dbpedia', 'Euler spiral', self.quota(), send)
        self.assertEqual(result['outcome'], 'incomplete')
        self.assertEqual(result['reason'], 'DBpedia reported a partial result without a readable body')
        self.assertEqual(returned, [])

    def test_repeated_cursor_preserves_received_records(self):
        def loop(request, timeout):
            return 200, {}, {'continue': {'sroffset': 1}, 'query': {'search': [{'pageid': 1}]}}
        result, rows = query('wikipedia', 'guard plate', self.quota(), loop)
        self.assertEqual(result['reason'], 'repeated Wikipedia continuation')
        self.assertEqual(len(rows), 2)
        self.assertEqual(result['outbound_attempts'], 2)
        self.assertEqual(retry_after('Thu, 01 Jan 1970 00:00:20 GMT', 10), 10)

    def test_server_sends_local_response_while_live_future_waits(self):
        schemas = {'local': ('Local', '', ''), 'live': ('Live', '', '')}
        release = Event()
        observed = []

        class Output(io.StringIO):
            def write(self, text):
                if text.startswith('{'):
                    message = json.loads(text)
                    observed.append(message)
                    if message['id'] == 3:
                        release.set()
                return super().write(text)

        def rpc(ident, method, **params):
            result = dict(jsonrpc='2.0', method=method, params=params)
            if ident is not None:
                result['id'] = ident
            return json.dumps(result)

        calls = io.StringIO('\n'.join((
            rpc(1, 'initialize', protocolVersion='2025-06-18'),
            rpc(None, 'notifications/initialized'), rpc(2, 'tools/call', name='live'),
            rpc(3, 'tools/call', name='local'),
        )))
        with ThreadPoolExecutor(max_workers=1) as pool:
            def live():
                self.assertTrue(release.wait(timeout=2))
                return {'rows': [7]}

            def dispatch(_, name, args):
                return pool.submit(live) if name == 'live' else {'rows': [3]}

            serve(None, dispatch, calls, Output(), schemas)
        self.assertEqual([m['id'] for m in observed], [1, 3, 2])
        self.assertEqual(observed[-1]['result']['structuredContent']['result']['rows'], [7])

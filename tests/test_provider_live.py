"""Test outgoing requests and local MCP dispatch with controlled responses."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
from provider_live import SharedQuota, authorize, query, read_policy, retry_after
from resource_mcp import serve


class ProviderLive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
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
        self.assertEqual([round(wait, 6) for wait in self.waits], [8.9, 10.0])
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
        self.assertEqual([round(wait, 6) for wait in self.waits], [8.9, 10.0, 10.0])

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

    def test_dbpedia_http_500_anytime_retains_valid_bindings_without_retry(self):
        rows = [{'label': {'type': 'literal', 'value': 'Euler spiral'}}]
        body = json.dumps({'head': {'vars': ['label']}, 'results': {'bindings': rows}}).encode()
        opener = self.enterContext(patch('provider_live.build_opener')).return_value
        opener.open.side_effect = iter(
            HTTPError('https://dbpedia.org/sparql', 500, 'Partial Results',
                      {'x-sql-state': 'S1TAT', 'Accept-Ranges': 'none'}, io.BytesIO(body))
            for _ in range(2)
        )

        result, returned = query('dbpedia', 'Euler spiral', self.quota())

        self.assertEqual(result['outcome'], 'incomplete')
        self.assertEqual(result['reason'], 'DBpedia reported a partial result')
        self.assertEqual(result['outbound_attempts'], 1)
        self.assertEqual(returned, rows)
        self.assertEqual(opener.open.call_count, 1)
        self.assertIsNone(opener.open.call_args.args[0].get_header('Range'))

    def test_dbpedia_http_500_errors_keep_normal_retry(self):
        valid = b'{"head":{"vars":[]},"results":{"bindings":[]}}'
        cases = (
            ({'Content-Type': 'text/plain'}, b'ordinary server error'),
            ({'Content-Type': 'application/json'}, valid),
            ({'X-SQL-State': 'S1TAT'}, b'not JSON'),
            ({'X-SQL-State': 'S1TAT'}, b'{"results":{"bindings":"invalid"}}'),
        )
        opener = self.enterContext(patch('provider_live.build_opener')).return_value
        for headers, body in cases:
            with self.subTest(headers=headers, body=body):
                opener.open.reset_mock()
                opener.open.side_effect = iter(
                    HTTPError('https://dbpedia.org/sparql', 500, 'Error', headers, io.BytesIO(body))
                    for _ in range(2)
                )
                result, returned = query('dbpedia', 'Euler spiral', self.quota())

                self.assertEqual(result['outcome'], 'incomplete')
                self.assertEqual(result['reason'], 'temporary failure and retry allowance exhausted')
                self.assertEqual(result['outbound_attempts'], 2)
                self.assertEqual(returned, [])
                self.assertEqual(opener.open.call_count, 2)

    def test_dbpedia_http_500_body_read_failure_preserves_error_retry(self):
        class BrokenBody(io.BytesIO):
            def read(self, *args):
                raise OSError('connection closed while reading the error body')

        opener = self.enterContext(patch('provider_live.build_opener')).return_value
        opener.open.side_effect = iter(
            HTTPError('https://dbpedia.org/sparql', 500, 'Error',
                      {'X-SQL-State': 'S1TAT'}, BrokenBody())
            for _ in range(2)
        )

        result, returned = query('dbpedia', 'Euler spiral', self.quota())

        self.assertEqual(result['reason'], 'temporary failure and retry allowance exhausted')
        self.assertEqual([entry['status'] for entry in result['attempts']], [500, 500])
        self.assertEqual(returned, [])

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

    def test_default_policy_and_stricter_account_limit(self):
        config = self.directory/'engineering-skills'
        config.mkdir()
        policy = config/'provider-policy.json'
        with patch.dict(os.environ, XDG_CONFIG_HOME=str(self.directory)):
            with self.assertRaisesRegex(ValueError, 'policy is unavailable'):
                read_policy()
            policy.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'public contact'):
                read_policy()
            policy.write_text(json.dumps({'user_agent': self.policy['user_agent']}))
            defaults, directory = read_policy()
            self.assertEqual(directory, config)
            self.assertEqual((defaults['calls'], defaults['window_seconds'], defaults['attempts_per_page']), (1,10,2))
            policy.write_text(json.dumps({'user_agent': self.policy['user_agent'], 'calls': 1, 'window_seconds': 25, 'timeout_seconds': 30}))
            stricter, _ = read_policy()
        self.policy = stricter
        quota = self.quota()
        def send(request, timeout):
            return 200, {}, None
        quota.attempt('dbpedia', None, send)
        quota.attempt('wikipedia', None, send)
        self.assertEqual(self.waits, [25])

    def test_provider_waits_take_precedence_and_retry_cap_holds(self):
        self.policy['attempts_per_page'] = 7
        outcomes = iter([
            (200, {}, {'continue': {'sroffset': 1}, 'query': {'search': [{'pageid': 1}]}}),
            (200, {'Retry-After': '23'}, {'error': {'code': 'maxlag'}}),
            (429, {}, None),
        ])

        def send(request, timeout):
            if not self.waits:
                self.time += 8
            return next(outcomes)

        state, rows = query('wikipedia', 'guard plate', self.quota(), send)
        self.assertEqual(self.waits, [5, 23])
        self.assertEqual(state['outbound_attempts'], 3)
        self.assertEqual(state['outcome'], 'incomplete')
        self.assertEqual(rows, [{'pageid': 1}])

    def test_independent_mcp_processes_share_budget_and_leave_local_queries_available(self):
        config = self.directory/'engineering-skills'
        config.mkdir()
        (config/'provider-policy.json').write_text(json.dumps({'user_agent': self.policy['user_agent']}))
        clock = self.directory/'clock'
        clock.write_text('100')
        release = self.directory/'release'
        root = Path(__file__).resolve().parents[1]
        code = """
from pathlib import Path
import json, os, runpy, sys, time
root = Path.cwd()
sys.path.insert(0, str(root/'kb'))
from provider_live import SharedQuota, query
import mcp_catalog
test = Path(os.environ['ENGINEERING_PROVIDER_TEST'])
clock = test/'clock'
def now():
    return float(clock.read_text())
def sleep(seconds):
    clock.write_text(str(now()+seconds))
def route(provider, phrase, quota, **scope):
    controlled = SharedQuota(quota.policy, quota.directory, now=now, sleep=sleep)
    def send(request, timeout):
        (test/provider).write_text(str(now()))
        if provider == 'dbpedia':
            deadline = time.monotonic() + 300
            while not (test/'release').exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError('test did not release first provider')
                time.sleep(.01)
            return 200, {}, {'results': {'bindings': [{'label': {'value': str(i)}} for i in range(125)]}}
        return 200, {}, {'query': {'search': [{'pageid': 1}]}}
    return query(provider, phrase, controlled, send, **scope)
mcp_catalog.query_live=route
sys.argv=['kb/resources.py','mcp']
runpy.run_path('kb/resources.py',run_name='__main__')
"""
        env = dict(os.environ, XDG_CONFIG_HOME=str(self.directory), ENGINEERING_PROVIDER_TEST=str(self.directory))
        clients = []

        def client():
            process = subprocess.Popen([sys.executable, '-B', '-c', code], cwd=root, env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            clients.append(process)
            pending = Queue()

            def receive():
                for message in process.stdout:
                    pending.put(json.loads(message))

            Thread(target=receive, daemon=True).start()

            def send(method, ident=None, **params):
                message = {'jsonrpc': '2.0', 'method': method, 'params': params}
                if ident is not None:
                    message['id'] = ident
                print(json.dumps(message), file=process.stdin, flush=True)

            send('initialize',1,protocolVersion='2025-06-18')
            self.assertEqual(pending.get(timeout=100)['id'],1)
            send('notifications/initialized')
            return send, pending

        try:
            left, left_replies = client()
            right, right_replies = client()
            left('tools/call',2,name='search_kbs',arguments={
                'sources':['dbpedia'], 'access':'live', 'public_query':'Euler spiral'})
            deadline = time.monotonic()+90
            while not (self.directory/'dbpedia').exists() and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertTrue((self.directory/'dbpedia').exists())
            right('tools/call',2,name='search_kbs',arguments={
                'sources':['wikipedia'], 'access':'live', 'public_query':'Euler spiral'})
            right('tools/call',3,name='search_kbs',arguments={
                'sources':['engineering'], 'term':'R-JRC-B2-PRESSURE'})
            local = right_replies.get(timeout=90)
            self.assertEqual(local['id'], 3)
            self.assertEqual(local['result']['structuredContent']['result']['matches'][0]['id'], 'R-JRC-B2-PRESSURE')
            self.assertFalse((self.directory/'wikipedia').exists())
            release.touch()
            for inbox, size in ((left_replies,125),(right_replies,1)):
                response = inbox.get(timeout=90)
                self.assertEqual(response['id'],2)
                result = response['result']['structuredContent']['result']
                self.assertEqual(result['outcome'], 'complete')
                self.assertEqual(len(result['matches']),size)
            ledger = json.loads((config/'provider-attempts.json').read_text())
            self.assertEqual(ledger['events'], [[100.0,'dbpedia'],[110.0,'wikipedia']])
        finally:
            release.touch()
            for process in clients:
                process.stdin.close()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()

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
                self.assertTrue(release.wait(timeout=60))
                return {'rows': [7]}

            def dispatch(_, name, args):
                return pool.submit(live) if name == 'live' else {'rows': [3]}

            serve(None, dispatch, calls, Output(), schemas)
        self.assertEqual([m['id'] for m in observed], [1, 3, 2])
        self.assertEqual(observed[-1]['result']['structuredContent']['result']['rows'], [7])

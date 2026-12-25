"""The pages, the headers and the dropped calls of the local server, read without a browser."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
from threading import Event
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kb'))
try:
    import httpx

    from local_ui import application
except ImportError as exc:
    raise unittest.SkipTest(f'Optional UI dependency missing: {exc}')


class LocalServer(unittest.IsolatedAsyncioTestCase):
    async def get(self, path):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(application(8765)), base_url='http://127.0.0.1:8765') as client:
            return await client.get(path)

    async def test_only_a_media_file_may_stand_in_a_frame_of_the_page(self):
        for path, value in (('/media', "'self'"), ('/', "'none'"), ('/app.js', "'none'")):
            policy = (await self.get(path)).headers['content-security-policy']
            self.assertIn(f"frame-ancestors {value};", policy, path)
            self.assertIn("default-src 'self'; object-src 'none';", policy)

    async def test_the_page_offers_each_search_mode_and_calls_none_unavailable(self):
        page, script = (await self.get('/')).text, (await self.get('/app.js')).text
        modes = re.search(r'<select id="search-mode".*?</select>', page)[0]
        self.assertEqual(re.findall(r'value="(\w+)"', modes),
                         ['auto', 'exact', 'phrase', 'prefix', 'substring', 'wildcard', 'typo', 'semantic', 'hybrid'])
        self.assertNotIn('disabled', modes)
        for text in (page, script):
            self.assertNotRegex(text, '(?i)(semantic|hybrid)[^.<]*unavailable')
            self.assertNotIn('no fixed local encoder', text)

    async def test_a_further_page_sends_the_snapshot_of_the_first_page(self):
        script = (await self.get('/app.js')).text
        self.assertIn('snapshot', re.search(r'function searchPage\(.*?\n}', script, re.S)[0])
        self.assertIn('The knowledge base changed after the first page. The results below come from the earlier state.', re.search(r'async function search\(.*?\n}', script, re.S)[0])
        self.assertNotRegex(script, r'delete args\.(page_size|offset)')

    async def test_a_dropped_search_without_a_page_size_frees_the_worker(self):
        app, started, stopped = application(8765), Event(), Event()

        def dispatch(databases, name, args, observe):
            cancel = args.get('_cancel_event')
            started.set()
            if cancel is not None and cancel.wait(10):
                stopped.set()
            return dict(outcome='incomplete', matches=[], links=[])

        body = json.dumps(dict(name='search_kbs', arguments=dict(term='pump'))).encode()
        messages = [dict(type='http.request', body=body, more_body=False)]

        async def receive():
            if messages:
                return messages.pop()
            while not started.is_set():
                await asyncio.sleep(.01)
            return dict(type='http.disconnect')

        async def send(message):
            pass

        with ThreadPoolExecutor(max_workers=1) as pool:
            app.app.state.run = lambda function: asyncio.get_running_loop().run_in_executor(pool, function)
            app.app.state.dispatch = dispatch
            scope = dict(type='http', asgi=dict(version='3.0'), http_version='1.1', method='POST', scheme='http', path='/api/call',
                         raw_path=b'/api/call', query_string=b'', root_path='', client=('127.0.0.1', 1), server=('127.0.0.1', 8765),
                         headers=[(b'host', b'127.0.0.1:8765'), (b'content-type', b'application/json'),
                                  (b'content-length', str(len(body)).encode())])
            try:
                await asyncio.wait_for(app(scope, receive, send), 5)
            except asyncio.TimeoutError:
                pass
            self.assertTrue(started.is_set())
            self.assertTrue(await asyncio.to_thread(stopped.wait, 3))


if __name__ == '__main__':
    unittest.main()

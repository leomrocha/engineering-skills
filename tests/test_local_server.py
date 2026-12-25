"""The pages and the headers of the local server, read without a browser."""
from pathlib import Path
import re
import sys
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
        self.assertIn('The knowledge base changed. Restart the search.', re.search(r'async function search\(.*?\n}', script, re.S)[0])
        self.assertNotRegex(script, r'delete args\.(page_size|offset)')


if __name__ == '__main__':
    unittest.main()

"""Exercise the real launcher, Chromium and SDK clients against the tracked databases."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import shutil
import os
import socket
import sys
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
try:
    import httpx
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamable_http_client
    from playwright.async_api import async_playwright, expect
    import uvicorn
except ImportError as exc:
    raise unittest.SkipTest(f'Optional UI test dependency missing: {exc}')

import catalog_search
import search_index
from local_ui import application, Journal

NASA = dict(term='R-SEH-VERIFY-READY', sources=['engineering'], access='local')
B2 = dict(kb='engineering', id='R-JRC-B2-PRESSURE', rev=1)
FACT = 'fact-45eb95e104fec10b97e15359'


@asynccontextmanager
async def launch(gate=None, ordinary=False):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    if ordinary:
        port = 8765
    url = f'http://127.0.0.1:{port}'
    if gate:
        server = uvicorn.Server(uvicorn.Config(application(port), host='127.0.0.1',
                                                port=port, log_level='warning', access_log=False))
        task = asyncio.create_task(server.serve())
    else:
        command = [sys.executable, '-B', 'kb/local_ui.py']
        if ordinary:
            command = ['uv','run','--no-project','--offline','--no-cache',shutil.which('python'),*command[1:]]
        else:
            command.extend(['--port', str(port)])
        process = await asyncio.create_subprocess_exec(*command, cwd=ROOT, start_new_session=True)
    try:
        async with httpx.AsyncClient(base_url=url, trust_env=False, timeout=30) as client:
            for _ in range(200):
                try:
                    if (await client.get('/api/activity')).status_code == 200:
                        break
                except httpx.ConnectError:
                    await asyncio.sleep(.1)
            else:
                raise AssertionError('Loopback server did not start')
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(executable_path=os.getenv('CHROMIUM') or shutil.which('chromium'))
                page = await browser.new_page(viewport={'width':1440,'height':900})
                page.set_default_timeout(10000)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                await page.goto(url)
                await page.locator('#catalog').get_by_text('Engineering',exact=True).wait_for()
                async with streamable_http_client(url+'/mcp', http_client=client) as (r,w,_), ClientSession(r,w) as session:
                    info = await session.initialize()
                    print('HTTP protocol',info.protocolVersion,flush=True)
                    yield client, page, session
                await browser.close()
                if errors:
                    raise AssertionError(errors)
    finally:
        if gate:
            gate.set()
            server.should_exit = True
            await task
        elif process.returncode is None:
            import signal
            os.killpg(process.pid, signal.SIGTERM)
            await process.wait()


async def tool(session, name, args):
    reply = await session.call_tool(name,args)
    if reply.isError:
        raise AssertionError(reply.content[0].text)
    return reply.structuredContent['result']


class Interface(unittest.IsolatedAsyncioTestCase):
    async def test_entry_points(self):
        params = StdioServerParameters(command=sys.executable,args=['-B','installers/native/launch.py','mcp'],cwd=ROOT)
        async with stdio_client(params) as (r,w), ClientSession(r,w) as stdio:
            self.assertEqual((await stdio.initialize()).protocolVersion,'2025-06-18')
            local = await tool(stdio,'search_kbs',NASA)
        async with launch() as (client,page,mcp):
            self.assertEqual((await client.post('/mcp', headers={'Origin':'https://example.org'})).status_code,403)
            self.assertEqual((await client.get('/api/activity',headers={'Host':'example.org'})).status_code,403)
            self.assertEqual((await client.get('/api/replies/absent')).status_code,404)
            self.assertTrue(all(t.annotations.readOnlyHint for t in (await mcp.list_tools()).tools))
            self.assertTrue((await mcp.call_tool('get',{'kb':'engineering'})).isError)
            catalogs = await tool(mcp,'list_kbs',{})
            self.assertTrue({'engineering','controlled-language','ontology-engineering'} <= {c['kb'] for c in catalogs})
            all_local = await tool(mcp,'search_kbs',dict(term=B2['id']))
            self.assertEqual(all_local['selected'],[c['kb'] for c in catalogs])
            http = await tool(mcp,'search_kbs',NASA)
            self.assertEqual(local,http)
            self.assertEqual(http['outcome'],'complete')
            self.assertEqual([e['relation'] for e in http['links']].count('source-statement'),3)
            self.assertEqual([e['relation'] for e in http['links'] if e['relation']!='source-statement'],['depends_on','uses'])
            filtered_args={'term':'','page_size':5,'sources':['engineering'],
                           'annotation_filters':{'verification_status':'verified'}}
            filtered_mcp=await mcp.call_tool('search_kbs',filtered_args)
            self.assertFalse(filtered_mcp.isError,filtered_mcp.content)
            self.assertIn('page',filtered_mcp.structuredContent['result'])
            filtered_http=(await client.post('/api/call',json={'name':'search_kbs','arguments':filtered_args})).json()
            self.assertFalse(filtered_http['reply']['isError'],filtered_http)
            self.assertIn('page',filtered_http['reply']['structuredContent']['result'])
            invalid_args={**filtered_args,'annotation_filters':{'private_note':'hidden'}}
            invalid_mcp=await mcp.call_tool('search_kbs',invalid_args)
            self.assertTrue(invalid_mcp.isError)
            invalid_http=(await client.post('/api/call',json={'name':'search_kbs','arguments':invalid_args})).json()
            self.assertTrue(invalid_http['reply']['isError'])
            await page.locator('#source').select_option('engineering')
            await page.locator('#term').fill(NASA['term'])
            async with page.expect_response('**/api/call') as event:
                await page.locator('#search .primary').click()
            received = await (await event.value).json()
            self.assertEqual(received['reply']['structuredContent']['result'],http)
            await expect(page.locator('#relationships')).to_contain_text('Depth 2')
            await page.get_by_label('Increase depth').click()
            await expect(page.locator('#relationships')).to_contain_text('Depth 3')
            before_expand=await page.locator('#graph .node').count()
            async with page.expect_response('**/api/call') as neighbor_response:
                await page.locator('#graph .node').filter(has_text='Trace an allocated').click()
            neighbor_payload=await (await neighbor_response.value).json()
            neighbor_result=neighbor_payload['reply']['structuredContent']['result']
            self.assertIn('neighbors',neighbor_result)
            self.assertIn('links',neighbor_result)
            self.assertGreaterEqual(await page.locator('#graph .node').count(),before_expand)
            await expect(page.locator('#reader h2')).to_contain_text('Trace an allocated')
            await expect(page.locator('#relationships')).to_contain_text('Origin · Review readiness')
            await page.get_by_text('← Back').click()
            await expect(page.locator('#reader h2')).to_contain_text('Review readiness')
            print('NASA parity, depth 2–3, in-place expansion and Back passed',flush=True)
            resource = (await tool(mcp,'get',B2))['result']
            source = (await tool(mcp,'source',B2))['result']
            self.assertEqual(source['citation'], resource['citation'])
            facts = {c['field']:dict(value=c['value'],unit=c['unit']) for c in resource['checks'] if 'value' in c}
            for supplied,status in ((facts,'PASS'),({},'UNKNOWN')):
                evaluation = (await tool(mcp,'evaluate',dict(B2,scope=resource['scope'],facts=supplied)))['result']
                self.assertEqual(evaluation['outcome'],status)
                if supplied:
                    self.assertEqual(evaluation['calculation']['value'],1.05)
                    self.assertEqual(evaluation['calculation']['unit'],'MPa')
            statement = await tool(mcp,'statement_source',dict(kb='engineering',id=resource['source']))
            self.assertEqual(statement['result']['statement_text'],source['indexed_paraphrase'])
            await page.get_by_text('Examples',exact=True).click()
            await page.locator('#examples button').filter(has_text='footing').click()
            reader = page.locator('#reader')
            for text in ['1.05 MPa','4.2 MN','2 m by 2 m','§5.5.1','European Commission']:
                await expect(reader).to_contain_text(text)
            self.assertNotIn(B2['id'],await reader.inner_text())
            await expect(reader.locator('details')).not_to_have_attribute('open','')
            self.assertTrue((await reader.locator('a').get_attribute('href')).endswith('#page=152'))
            await reader.locator('summary').click()
            self.assertIn(resource['details']['source_representation_sha256'],await reader.inner_text())
            await page.get_by_text('Examples',exact=True).click()
            await page.locator('#examples button').filter(has_text='How to write').click()
            await expect(reader).to_contain_text('in view of the fact that')
            passage = (await tool(mcp,'passage_source',dict(kb='controlled-language',id='psg:CL-1-EC-CLEAR-EN:0017')))['result']
            self.assertIn(passage['summary'],await reader.inner_text())
            await page.get_by_text('Examples',exact=True).click()
            await page.locator('#examples button').filter(has_text='Transfer of Custody').click()
            await expect(page.locator('#relationships')).to_contain_text('Depth 2')
            await expect(page.locator('#graph .node')).to_have_count(5)
            start = await page.locator('#graph .node').nth(1).bounding_box()
            await page.get_by_label('Increase depth').click()
            await expect(page.locator('#graph .node')).to_have_count(5)
            self.assertEqual(start,await page.locator('#graph .node').nth(1).bounding_box())
            await page.locator('#graph .node').nth(2).click()
            await expect(reader.locator('h2')).to_contain_text('Activity is a subclass of CRM Entity')
            await page.get_by_text('← Back').click()
            async with page.expect_response('**/api/call') as response:
                await page.get_by_text('Read stored rule and proof').click()
            trace = (await (await response.value).json())['reply']['structuredContent']['result']
            self.assertEqual(trace['fact_id'],FACT)
            self.assertEqual(trace['steps'][0]['rule']['id'],'owl2rl:scm-sco')
            self.assertEqual(trace['steps'][0]['rule']['version'],1)
            self.assertTrue(all(c.get('url') and c.get('locator') for c in trace['citations']))
            data = await tool(mcp,'search_kbs',dict(NASA,term=FACT))
            for step in trace['steps']:
                self.assertEqual(step['premises'],[e['target'][2] for e in data['links']
                    if e['source'][2]==step['fact_id'] and e['relation'].startswith('proof-premise-')])
            await expect(reader).to_contain_text('Subclass transitivity')
            print('B2, passage and proof checks passed',flush=True)
            # A named nonexistent catalog yields a genuine partial reply alongside valid hits.
            await page.locator('#search summary').click()
            await page.locator('#sources').fill('engineering,missing-fixture')
            await page.locator('#term').fill(B2['id'])
            await page.locator('#search .primary').click()
            await expect(page.locator('#context')).to_contain_text('Incomplete reply')
            await expect(page.locator('#context')).to_contain_text('Match count unknown')
            await expect(reader).to_contain_text('1.05 MPa')
            # Simulate a missing exact target in the browser only. No fixture enters the log.
            async def unresolved(route):
                payload = route.request.post_data_json
                if payload['name'] != 'search_kbs':
                    return await route.continue_()
                partial = json.loads(json.dumps(http))
                partial['outcome'] = 'incomplete'
                partial['links'] = partial['links'][:2]
                partial['links'][1].update(outcome='unavailable',reason='Fixture target missing')
                partial['linked'] = partial['linked'][:1]
                await route.fulfill(json=dict(id='fixture',reply=dict(structuredContent=dict(result=partial))))

            await page.route('**/api/call',unresolved)
            await page.locator('#term').fill('Fixture target missing')
            await page.locator('#search .primary').click()
            await page.get_by_text('Read exact target').click()
            await expect(reader).to_contain_text('Later exact read')
            await expect(reader).to_contain_text('Plan verification for a shall requirement')
            await expect(page.locator('#context')).to_contain_text('Incomplete reply')
            await page.locator('#search summary').click()
            await page.set_viewport_size({'width':390,'height':844})
            self.assertTrue(await page.evaluate('document.body.scrollWidth <= innerWidth'))

    async def test_only_a_media_file_may_stand_in_a_frame_of_the_page(self):
        app = application(8765)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url='http://127.0.0.1:8765') as client:
            for path, value in (('/media', "'self'"), ('/', "'none'"), ('/app.js', "'none'")):
                policy = (await client.get(path)).headers['content-security-policy']
                self.assertIn(f"frame-ancestors {value};", policy, path)
                self.assertIn("default-src 'self'; object-src 'none';", policy)

    async def test_cancelled_browser_search_stops_its_query_and_keeps_other_calls(self):
        started=threading.Event()
        real=search_index.search

        def wait_for_cancel(source,alias,args,deadline=None):
            if args.get('term')=='cancel-me':
                started.set()
                cancel_event=args.get('_cancel_event')
                if cancel_event is None or not cancel_event.wait(10):
                    raise TimeoutError('Browser search did not signal cancellation')
            return real(source,alias,args,deadline)

        with patch.object(search_index,'search',wait_for_cancel):
            async with launch(threading.Event()) as (client,page,mcp):
                await page.locator('#source').select_option('engineering')
                await page.locator('#term').fill('cancel-me')
                await page.locator('#search .primary').click()
                self.assertTrue(await asyncio.to_thread(started.wait,5))
                await page.locator('#term').fill(NASA['term'])
                await page.locator('#search .primary').click()
                await expect(page.locator('#reader')).to_contain_text('Review readiness')
                catalogs=await tool(mcp,'list_kbs',{})
                self.assertIn('engineering',{row['kb'] for row in catalogs})
                for _ in range(100):
                    rows=(await client.get('/api/activity')).json()
                    cancelled=next((row for row in rows if row['args'].get('term')=='cancel-me'),None)
                    if cancelled and cancelled['outcome']!='running':
                        break
                    await asyncio.sleep(.05)
                self.assertIsNotNone(cancelled,rows)
                self.assertEqual(cancelled['outcome'],'incomplete')
                self.assertNotIn('_cancel_event',cancelled['args'])
                self.assertEqual(cancelled['events'][-1]['label'],'Reply ready')
                self.assertEqual(cancelled['events'][-1]['outcome'],'incomplete')

    async def test_active_and_retained(self):
        release = threading.Event()
        real = catalog_search.resolve

        def pause(*args, **kwargs):
            if not release.wait(15):
                raise TimeoutError('Browser did not observe active query')
            return real(*args,**kwargs)

        with patch.object(catalog_search,'resolve',pause):
            async with launch(release) as (client,page,mcp):
                await page.locator('#purple').click()
                pending = asyncio.create_task(tool(mcp,'search_kbs',NASA))
                panel = page.locator('#inspector')
                graph = panel.locator('.call-graph')
                source = graph.locator('[data-kind=source]')
                tool_node = graph.locator('[data-kind=tool]')
                marked = panel.locator('.event.call-event')
                active_edges = ['MCP client → Search knowledge bases', 'Search knowledge bases → Engineering']
                final_edges = active_edges + ['Search knowledge bases → Follow stored links']

                async def check_edges(expected):
                    edges = graph.locator('.call-edge')
                    await expect(edges).to_have_count(len(expected))
                    self.assertEqual(await edges.evaluate_all("items => items.map(e => e.ariaLabel)"), expected)
                    for edge in await edges.all():
                        await expect(edge).to_be_visible()

                try:
                    await expect(source).to_contain_text('Catalog search')
                    await expect(tool_node).to_contain_text('Running')
                    await expect(source).to_contain_text('Running')
                    await check_edges(active_edges)
                    await source.click()
                    await expect(marked).to_have_count(1)
                    await expect(marked).to_contain_text('Catalog search')
                    await expect(marked).to_have_attribute('open','')
                    await page.locator('#pause').click()
                    await expect(page.locator('#observer')).to_contain_text('Display paused')
                    if os.getenv('UI_EVIDENCE'):
                        await panel.evaluate('p=>p.scrollTop=0')
                        await page.screenshot(path=os.path.join(os.environ['UI_EVIDENCE'],'08-live.png'))
                    self.assertFalse(pending.done())
                    log = (await client.get('/api/activity')).json()
                    active = log[0]
                    self.assertEqual((active['origin'],active['outcome']),('MCP','running'))
                finally:
                    release.set()
                result = await pending
                await expect(tool_node).to_contain_text('Running')
                await page.locator('#pause').click()
                await expect(panel).to_contain_text('Reply ready')
                finished = (await client.get('/api/activity')).json()[0]
                self.assertEqual(finished['id'],active['id'])
                self.assertEqual(finished['events'][-1]['links'],len(result['links']))
                self.assertEqual(finished['outcome'],result['outcome'])
                self.assertEqual(finished['events'][-1]['matches'],len(result['matches']))
                await check_edges(final_edges)
                await expect(tool_node).to_contain_text('Complete')
                await expect(source).to_contain_text('Complete with results')
                await expect(source).to_have_attribute('aria-pressed','true')
                await expect(marked).to_have_count(2)
                await expect(marked.nth(1)).to_contain_text('Catalog outcome')
                await expect(marked.nth(1)).to_have_attribute('open','')
                await expect(graph.locator('[data-kind=expansion]')).to_contain_text('Start observed')
                self.assertEqual([e['label'] for e in finished['events']], [
                    'Request received','Dispatch query','Catalog search','Catalog outcome',
                    'Follow stored links','Reply ready'])
                await page.route('**/api/activity',lambda route:route.abort())
                await expect(page.locator('#observer')).to_contain_text('current state unknown')
                await page.unroute('**/api/activity')
                await expect(page.locator('#observer')).to_contain_text('Connected')
                await expect(source).to_have_attribute('aria-pressed','true')
                await page.get_by_text('History',exact=True).click()
                await check_edges(final_edges)
                await graph.locator('[data-kind=client]').click()
                await expect(marked).to_contain_text('Request received')
                await tool_node.click()
                await expect(marked).to_have_count(2)
                await expect(marked.first).to_contain_text('Dispatch query')
                await expect(marked.last).to_contain_text('Reply ready')
                await graph.locator('[data-kind=expansion]').click()
                await expect(marked).to_contain_text('Follow stored links')
                await expect(marked).to_have_attribute('open','')
                await marked.locator('summary').last.click()
                await expect(marked.locator('pre')).to_contain_text('"origins": 1')
                await source.click()
                await expect(marked).to_have_count(2)
                await expect(panel.locator('.event')).to_have_count(len(finished['events']))
                async with page.expect_response('**/api/replies/*') as event:
                    await page.get_by_text('Open original reply').click()
                self.assertEqual((await (await event.value).json())['structuredContent']['result'],result)
                await page.get_by_text('Explore original records').click()
                await expect(page.locator('#reader')).to_contain_text('Review readiness')
                await page.get_by_text('Return to request').click()
                self.assertTrue(await panel.locator('.event').first.evaluate('el => el.open'))
                self.assertEqual(len(log),len((await client.get('/api/activity')).json()))
                await expect(source).to_have_attribute('aria-pressed','true')
                self.assertEqual((await client.get('/api/activity')).json()[0],finished)
                print('Live graph 2 edges, completed and History graphs 3 edges. '
                      'Client, tool, source and expansion selected matching events without replay.',flush=True)

    def test_eviction(self):
        journal = Journal()
        active = journal.begin('Browser','get',{},None)
        for i in range(52):
            key = journal.begin('Browser','get',{},None)
            journal.finish(key,{},dict(i=i),'complete',100)
        self.assertEqual(len(journal.snapshot()),51)
        self.assertIn(active,journal.entries)
        key = journal.begin('Browser','get',{},None)
        journal.finish(key,{},dict(),'complete',33*1024*1024)
        self.assertFalse(journal.entries[key]['retained'])

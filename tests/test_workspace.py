"""End-to-end checks using bundled catalogs, the browser and the MCP SDK."""
import math
import threading
from unittest.mock import patch
import os
from pathlib import Path
import unittest
from test_local_ui import (B2, FACT, NASA, ClientSession, expect, httpx, launch,
                           streamable_http_client, tool, catalog_search)


async def capture(page, name):
    if os.getenv('UI_EVIDENCE'):
        await page.screenshot(path=Path(os.environ['UI_EVIDENCE'])/(name+'.png'),full_page=True)


async def search(page, text):
    await page.locator('#term').fill(text)
    async with page.expect_response('**/api/call') as result:
        await page.locator('#search .primary').click()
    response = await result.value
    if not response.ok:
        return None
    reply = (await response.json())['reply']
    return reply.get('structuredContent',{}).get('result')


async def original(page):
    await page.get_by_text('Open original reply',exact=True).click()
    await page.get_by_text('Explore original records',exact=True).click()


class Workspaces(unittest.IsolatedAsyncioTestCase):
    async def test_home(self):
        async with launch(ordinary=bool(os.getenv('UI_DEFAULT_PORT'))) as (_,p,mcp):
            await capture(p,'01-home')
            self.assertEqual(await p.locator('#term').input_value(),'')
            cards = p.locator('#catalog .catalog-card')
            self.assertEqual(await cards.count(),3)
            reader = p.locator('#reader')
            rows = p.locator('.browse-list .row')
            for name in ['Controlled language','Ontology engineering','Engineering']:
                await cards.get_by_text(name,exact=True).click()
                await expect(p.locator('#browse h2')).to_have_text(name)
                await rows.first.click()
                await expect(reader.locator('h2')).to_be_visible()
                self.assertTrue(await reader.locator('.cite').count())
                print('No term',name, (await reader.locator('h2').inner_text())[:75],flush=True)
                await p.get_by_text('Return to browse').click()
                if name!='Engineering':
                    await p.locator('#routes').get_by_text('Home').click()
            await p.get_by_text('Next page').click()
            await expect(p.locator('#browse')).to_contain_text('31–60')
            await rows.nth(22).scroll_into_view_if_needed()
            top=await p.locator('.browse-list').evaluate('n=>n.scrollTop')
            await rows.nth(22).click()
            await p.get_by_text('Return to browse').click()
            self.assertEqual(top,await p.locator('.browse-list').evaluate('n=>n.scrollTop'))
            await p.get_by_text('Previous page').click()
            await expect(p.locator('#browse')).to_contain_text('1–30')
            await capture(p,'02-browse')
            await rows.nth(1).click()
            await expect(reader.locator('h2')).to_contain_text('A calculus supports')
            nodes=p.locator('#graph .node')
            await nodes.nth(1).hover()
            await expect(reader).to_contain_text('Preview')
            await p.locator('.brand').hover()
            await expect(reader.locator('h2')).to_contain_text('A calculus supports')
            await p.locator('#graph .edge-label').first.click()
            await expect(p.locator('.edge-info')).to_contain_text('Stored relationship')
            await nodes.nth(2).click()
            await p.get_by_text('Expand branch').click()
            self.assertGreaterEqual(await nodes.count(),4)
            await p.get_by_text('Zoom out').click()
            await p.get_by_label('Pan →').click()
            svg=p.locator('#graph svg')
            camera=await svg.get_attribute('data-camera')
            await p.get_by_text('Open as origin').click()
            await p.get_by_text('← Back').click()
            self.assertEqual(camera,await svg.get_attribute('data-camera'))
            await p.get_by_text('Center viewport').click()
            await p.locator('.brand').hover()
            await capture(p,'03-green-graph')
            await p.locator('.pair .edge-action').filter(has_text='→').first.click()
            await expect(p.locator('.edge-info button.row')).to_have_count(2)
            await nodes.nth(3).click()
            await expect(reader.locator('h2')).to_be_visible()
            self.assertEqual(await p.locator('#term').input_value(),'')
            for i,text in enumerate(['1.05 MPa','Review readiness','Transfer of Custody','in view of the fact that']):
                await p.reload()
                await p.locator('#examples button').nth(i).click()
                await expect(reader).to_contain_text(text)
                await expect(reader.locator('details[open]')).to_have_count(0)
                if i==0:
                    self.assertTrue((await reader.locator('a').first.get_attribute('href')).endswith('#page=152'))
                    await reader.locator('.source-link').first.click()
                    await expect(reader).to_contain_text('1.05 MPa')
                    await p.get_by_text('← Back').click()
                if i==1:
                    await p.get_by_label('Increase depth').click()
                    await p.get_by_label('Increase depth').click()
                    await p.get_by_text('Center viewport').click()
                if i==2:
                    await p.get_by_text('Read stored rule and proof').click()
                    await expect(reader).to_contain_text('Subclass transitivity')
                await capture(p,'04-example-'+str(i))
            print('Four fresh Home examples passed',flush=True)

    async def test_ranking(self):
        async with launch() as (_,p,mcp):
            for term in ['foot','foot press']:
                result=await search(p,term)
                self.assertEqual(result,await tool(mcp,'search_kbs',dict(term=term,access='local')))
                self.assertEqual(result,await search(p,term))
                self.assertEqual(len(result['selected']),3)
                matches=result['matches']
                self.assertIn(B2['id'],[r['id'] for r in matches])
                scores=[row['bm25'] for row in matches]
                self.assertEqual(scores,sorted(scores,reverse=True))
                self.assertGreater(scores[0],0)
                await expect(p.locator('#results')).to_contain_text('BM25')
                await capture(p,'05-'+term.replace(' ','-'))
                print(term,len(matches),'stable ordered matches, B2 rank',
                      1+[r['id'] for r in matches].index(B2['id']),flush=True)
            await search(p,'nonexistent-test-zz3935')
            await expect(p.locator('#results')).to_contain_text('No matches in this reply')
            await p.locator('#search summary').click()
            await p.locator('#sources').fill('engineering,missing-fixture')
            await search(p,'foot press')
            await expect(p.locator('#context')).to_contain_text('Incomplete reply')
            await expect(p.locator('#context')).to_contain_text('Match count unknown')
            await expect(p.locator('#results')).to_contain_text('footing')
            await capture(p,'06-mixed')
            await p.get_by_text('Inspect request').click()
            await expect(p.locator('#inspector')).to_contain_text('Catalog unavailable')
            await original(p)
            await expect(p.locator('#context')).to_contain_text('Original request')
            await p.get_by_text('Restore search').click()
            await p.locator('#sources').fill('missing-fixture')
            await search(p,'foot')
            await expect(p.locator('#results')).to_contain_text('This reply returned no records')
            await p.route('**/api/call',lambda route:route.fulfill(status=503,body='Fixture · service unavailable'))
            await search(p,'error-fixture')
            await expect(p.locator('#notice')).to_contain_text('Fixture · service unavailable')

    def test_formula(self):
        from catalog_ranking import rank
        rows=[dict(kb='example',kind='statement',id=str(i),record={'statement_text':text})
              for i,text in enumerate(['footing load factor','foot footing','unrelated'])]
        rank(rows,'foot')
        self.assertEqual([r['id'] for r in rows],['1','0','2'])
        self.assertAlmostEqual(rows[0]['bm25'], math.log(1+1.5/2.5)*4.4/(2+1.2*(.25+.75*3/3)))

    async def test_context_trail(self):
        async with launch() as (client,p,mcp):
            await search(p,'foot press')
            await expect(p.locator('#reader')).to_contain_text('1.05 MPa')
            green=await p.locator('header').evaluate('el=>getComputedStyle(el).backgroundColor')
            await p.locator('#purple').click()
            self.assertNotEqual(green,await p.locator('header').evaluate('el=>getComputedStyle(el).backgroundColor'))
            await expect(p.locator('#search')).to_be_hidden()
            await expect(p.locator('#requests .row')).to_have_count(0)
            result=await tool(mcp,'search_kbs',NASA)
            async with httpx.AsyncClient(trust_env=False) as other:
                async with streamable_http_client(p.url+'mcp',http_client=other) as (r,w,_), ClientSession(r,w) as session:
                    await session.initialize()
                    await tool(session,'search_kbs',dict(NASA,term=FACT))
            await expect(p.locator('#requests .row')).to_have_count(2)
            log=(await client.get('/api/activity')).json()
            proof,nasa=[r for r in log if r['origin']=='MCP']
            self.assertEqual(nasa['rpc_id'],proof['rpc_id'])
            self.assertTrue(nasa['session'] and proof['session'])
            self.assertNotEqual(nasa['session'],proof['session'])
            await p.locator('#routes').get_by_text('History').click()
            await p.locator('#start').fill('2020-01-01T00:00')
            await p.locator('#end').fill('2020-01-02T00:00')
            await expect(p.locator('#inspector')).to_contain_text('No matching event')
            await p.locator('#end').fill(nasa['events'][-1]['utc'][:16]+':59')
            await p.locator('#find').fill(nasa['session'])
            await expect(p.locator('#requests .row')).to_have_count(1)
            await p.locator('.timing summary').click()
            await p.locator('.timing .row').nth(3).click()
            await expect(p.locator('.event').nth(3)).to_contain_text('First seen here')
            await p.locator('.timing summary').click()
            await p.locator('#inspector').evaluate('p=>p.scrollTop=0')
            await capture(p,'09-history')
            await original(p)
            await expect(p.locator('#context')).to_contain_text('Catalog outcome')
            await expect(p.locator('#context')).to_contain_text(nasa['session'])
            await p.get_by_label('Increase depth').click()
            await p.get_by_text('Center viewport').click()
            await p.locator('#graph .node').filter(has_text='Trace an allocated').click()
            await p.locator('.brand').hover()
            await expect(p.locator('#reader')).to_contain_text('Trace an allocated')
            await capture(p,'10-purple-record')
            await p.locator('#green').click()
            await expect(p.locator('#term')).to_have_value('foot press')
            await expect(p.locator('#reader')).to_contain_text('1.05 MPa')
            await p.locator('#purple').click()
            await expect(p.locator('#reader')).to_contain_text('Trace an allocated')
            await p.get_by_text('Return to request').click()
            await expect(p.locator('#find')).to_have_value(nasa['session'])
            await expect(p.locator('#start')).to_have_value('2020-01-01T00:00')
            await expect(p.locator('.event').nth(3)).to_have_attribute('open','')
            self.assertEqual(log,(await client.get('/api/activity')).json())
            self.assertEqual((await client.get('/api/replies/'+nasa['id'])).json()['structuredContent']['result'],result)
            await p.locator('#clear').click()
            await p.locator('#find').fill(proof['session'])
            await original(p)
            await p.get_by_label('Increase depth').click()
            await p.locator('#reader .row').nth(1).click()
            await expect(p.locator('#reader h2')).to_contain_text('Activity')
            await p.locator('#reader .row').first.click()
            await expect(p.locator('#reader .cite').first).to_be_visible()
            await p.get_by_text('← Back').click()
            await p.get_by_text('← Back').click()
            await p.get_by_text('Show all links').click()
            await p.get_by_text('Center viewport').click()
            await p.get_by_text('Enlarge graph').click()
            await capture(p,'11-purple-evidence')
            await p.get_by_text('Restore panels').click()
            passages=p.locator('#results .row').filter(has_text='CIDOC Conceptual Reference Model')
            self.assertGreaterEqual(await passages.count(),2)
            locations=[]
            for i in (0,1):
                await passages.nth(i).click()
                loc=await p.locator('#reader .cite small').last.inner_text()
                self.assertIn(loc,await passages.nth(i).inner_text())
                locations.append(loc)
                await p.locator('.pair .edge-action').filter(has_text='←').first.click()
                await expect(p.locator('.edge-info')).to_contain_text('Stored relationship')
                await p.get_by_text('← Back').click()
            self.assertNotEqual(*locations)
            print('Same-title CIDOC passages',locations,flush=True)
            self.assertEqual(log,(await client.get('/api/activity')).json())
            await p.get_by_text('Read stored rule and proof').click()
            await expect(p.locator('#reader .trace')).to_contain_text('Subclass transitivity')
            after=(await client.get('/api/activity')).json()
            self.assertEqual((after[0]['origin'],after[0]['tool']),('Browser','proof'))
            self.assertEqual(log,after[1:])
            await p.get_by_text('Return to request').click()
            await p.locator('#find').fill('')
            await tool(mcp,'search_kbs',dict(term='foot press',sources=['engineering','missing-fixture']))
            await expect(p.locator('#requests .row')).to_have_count(3)
            await p.locator('#requests .row').first.click()
            await original(p)
            await expect(p.locator('#context')).to_contain_text('Incomplete reply')
            await expect(p.locator('#reader')).to_contain_text('1.05 MPa')
            await capture(p,'12-purple-mixed')
            print('Session isolation, UTC range, event, original, no replay, proof and mixed sources passed',flush=True)

    async def test_unavailable(self):
        async with launch() as (client,p,mcp):
            async def fixture(route):
                args=route.request.post_data_json
                if args['name']=='browse':
                    if args['arguments']['kb']=='engineering':
                        return await route.fulfill(json=dict(reply=dict(structuredContent=dict(result=dict(
                            counts={},rows=[],kind=None)))))
                    return await route.fulfill(status=503,body='Fixture · catalog offline')
                if args['name']=='open_record' and args['arguments']['id']==B2['id']:
                    return await route.fulfill(status=404,body='Fixture · record unavailable')
                return await route.continue_()
            await p.route('**/api/call',fixture)
            await p.locator('#catalog .catalog-card').first.click()
            await expect(p.locator('#browse')).to_contain_text('no browsable records')
            await p.get_by_text('All knowledge bases').click()
            await p.locator('#browse .catalog-card').nth(1).click()
            await expect(p.locator('#notice')).to_contain_text('Fixture · catalog offline')
            await p.locator('#routes').get_by_text('Home').click()
            await p.locator('#examples button').first.click()
            await expect(p.locator('#examples')).to_contain_text('Fixture · record unavailable')
            await p.locator('#examples button').nth(1).click()
            await expect(p.locator('#reader')).to_contain_text('Review readiness')
            await tool(mcp,'search_kbs',NASA)
            log=(await client.get('/api/activity')).json()
            log[0]['retained']=False
            await p.route('**/api/activity',lambda route:route.fulfill(json=log))
            await p.locator('#purple').click()
            await expect(p.locator('#inspector')).to_contain_text('Original reply unavailable')
            await expect(p.get_by_text('Open original reply')).to_have_count(0)

    async def test_display_fixtures(self):
        # Only the browser receives these fixtures. The server records no invented calls.
        async with launch() as (client,p,mcp):
            log=(await client.get('/api/activity')).json()
            root=['fixture','fact','conclusion',None]
            children=[['fixture','resource','doc-'+str(i),i] for i in range(1,9)]
            link=lambda i:dict(source=root,target=children[i],relation='proof-premise-'+str(i),
                               outcome='unavailable' if i==1 else 'resolved',reason='Fixture gap' if i==1 else '')
            data=dict(matches=[dict(kb='fixture',kind='fact',id='conclusion',
                                     record=dict(title='Fixture conclusion',origin='derived'))],
                      linked=[dict(kb='fixture',kind='resource',id=key[2],revision=key[3],
                                   record=dict(title='Fixture publication',goal='Revision text '+str(key[3])))
                              for key in children if key[3]!=2],links=[link(i) for i in range(len(children))],
                      outcome='incomplete',sources=[dict(kb='fixture',outcome='complete_with_results',match_count=1),
                      dict(kb='timeout-fixture',outcome='timeout',reason='Fixture timeout')])
            async def display(route):
                name=route.request.post_data_json['name']
                if name=='proof':
                    reply=dict(derivations=[dict(steps=[dict(fact_id='c',triple=['X','rdf:type',value],
                                  object_kind='entity',origin='derived',premises=['absent'])]) for value in ['A','B']])
                else:
                    reply=data
                await route.fulfill(json=dict(id='fixture',reply=dict(structuredContent=dict(result=reply))))
            await p.route('**/api/call',display)
            await search(p,'Fixture · eight neighbors')
            await expect(p.locator('#graph .node')).to_have_count(9)
            await expect(p.locator('#context')).to_contain_text('Fixture timeout')
            await expect(p.locator('#reader')).to_contain_text('Premise unavailable')
            await expect(p.locator('#reader')).to_contain_text('Premise 3')
            await p.locator('#graph .missing').click()
            await expect(p.locator('.edge-info')).to_contain_text('Fixture gap')
            await p.get_by_text('Read stored rule and proof').click()
            for i in [1,2]:
                await p.get_by_text('Derivation '+str(i)).click()
            await expect(p.locator('.trace li')).to_have_count(2)
            await capture(p,'13-labeled-fixture')
            for rev in (1,3):
                await p.locator('#results .row').filter(has_text='Revision '+str(rev)).click()
                await expect(p.locator('#reader')).to_contain_text('Revision text '+str(rev))
                await expect(p.locator('#relationships')).to_contain_text('No outgoing links')
            self.assertEqual(log,(await client.get('/api/activity')).json())

    async def test_stateless(self):
        async with launch() as (client,p,mcp):
            response=await client.post('/mcp',headers={'Accept':'application/json, text/event-stream',
                'MCP-Protocol-Version':'2025-06-18'},json=dict(jsonrpc='2.0',id=27,method='tools/call',
                params=dict(name='search_kbs',arguments=NASA)))
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()['result']['structuredContent']['result'],await tool(mcp,'search_kbs',NASA))
            rows=(await client.get('/api/activity')).json()
            self.assertIsNone(next(r for r in rows if r['rpc_id']==27)['session'])

    async def test_my_activity(self):
        gate=threading.Event()
        original_resolve=catalog_search.resolve
        def slow(*args,**kwargs):
            if not gate.wait(25):
                raise TimeoutError('Browser did not see its own query')
            return original_resolve(*args,**kwargs)
        with patch.object(catalog_search,'resolve',slow):
            async with launch(gate) as (client,p,mcp):
                await p.locator('#source').select_option('engineering')
                await p.locator('#term').fill(NASA['term'])
                await p.locator('#search .primary').click()
                await p.locator('#routes').get_by_text('My activity').click()
                source=p.locator('.call-node[data-kind=source]')
                try:
                    await expect(source).to_contain_text('Running')
                    await source.click()
                    await expect(p.locator('.event.call-event')).to_contain_text('Catalog search')
                    await capture(p,'07-my-activity')
                finally:
                    gate.set()
                await expect(source).to_contain_text('Complete with results')
                await expect(p.locator('.event.call-event')).to_have_count(2)
                await p.locator('#routes').get_by_text('My history').click()
                await p.locator('#find').fill('Catalog outcome')
                await expect(p.locator('#requests .row')).to_have_count(1)
                await original(p)
                await expect(p.locator('#reader')).to_contain_text('Review readiness')
                await p.locator('#purple').click()
                await expect(p.locator('#requests .row')).to_have_count(0)
                await p.locator('#green').click()
                await expect(p.locator('#reader')).to_contain_text('Review readiness')
                print('Green live request, selected operation, own history, purple isolation passed',flush=True)

    async def test_resource_infix(self):
        async with launch() as (_,p,mcp):
            for text in ('ooting','ootin'):
                reply=await search(p,text)
                self.assertEqual(reply,await tool(mcp,'search_kbs',dict(term=text,access='local')))
                rows=reply['matches']
                b2=next(row for row in rows if row['id']==B2['id'])
                self.assertIn('footing',b2['record']['title'].casefold())
                self.assertEqual(b2['kind'],'resource')
                await expect(p.locator('#results')).to_contain_text('footing')
                scores=[row['bm25'] for row in rows]
                self.assertEqual(scores,sorted(scores,reverse=True))
                print(text,len(rows),'direct matches, including',b2['record']['title'],flush=True)
            await capture(p,'14-infix')

    def test_short_infix(self):
        # This in-memory control contains only three invented statements.
        from contextlib import closing
        import sqlite3
        from mcp_catalog import catalog_dispatch, records
        from resources import query
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((Path(__file__).resolve().parents[1]/'kb/schema.sql').read_text())
            db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('d','Fixture','Fixture')")
            db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
                       "VALUES('e','d','1','fixture','urn:fixture')")
            db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('s','e','§1')")
            db.executemany("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,"
                           "scope,limits,status,acquisition) VALUES(?,'s','definition',?,'fixture','','active','fixture')",
                           [('a','footing'),('b','book'),('c','ground')])
            db.execute('PRAGMA query_only=ON')
            args=dict(term='oo')
            legacy=records(db,'statements',args)
            self.assertEqual([row['statement_text'] for row in legacy],['footing','book'])
            dispatcher=catalog_dispatch({'fixture':{'tools':['statements','statement_source']}},query)
            result=dispatcher({'fixture':db},'search_kbs',args)
            self.assertEqual([r['record'] for r in result['matches']],legacy)
            self.assertEqual(result['outcome'],'complete')
            print('oo control preserved both legacy statement matches and excluded ground',flush=True)

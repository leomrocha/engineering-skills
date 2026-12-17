"""Exercise graph controls in Chromium against a disposable real catalog."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from threading import Thread
from time import sleep
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
UI=ROOT/'kb'/'ui'
sys.path.insert(0,str(ROOT/'kb'))
from mcp_catalog import coordinator
from resources import query as resource_query
from media_reference import add_reference
from project_catalog import source_name


def fixture(project):
    db_path=project/'kb'/'fixture.sqlite3';db_path.parent.mkdir()
    db=sqlite3.connect(db_path);db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON')
    db.executescript((ROOT/'kb/schema.sql').read_text());db.executescript((ROOT/'kb/ontology.sql').read_text())
    db.executescript((ROOT/'kb/media_reference.sql').read_text())
    db.executescript("""
      INSERT INTO source_document VALUES('DOC','Fixture','Graph controls fixture',NULL,NULL);
      INSERT INTO document_edition VALUES('ED','DOC','1','fixture','https://example.invalid/source',NULL,NULL);
      INSERT INTO document_section VALUES('SEC','ED','Page 1',NULL,NULL);
      INSERT INTO subject VALUES('SUBJECT-ALPHA','Alpha subject',NULL,NULL,NULL);
      INSERT INTO subject VALUES('SUBJECT-BETA','Beta subject',NULL,NULL,NULL);
      INSERT INTO source_statement VALUES
        ('S-MEDIA','SEC','definition','Bridge drawing statement','fixture','','active','fixture',NULL,NULL,NULL),
        ('S-B','SEC','definition','Branch B statement','fixture','','active','fixture',NULL,NULL,NULL),
        ('S-C','SEC','definition','Branch C statement','fixture','','active','fixture',NULL,NULL,NULL),
        ('S-D','SEC','definition','Depth D statement','fixture','','active','fixture',NULL,NULL,NULL),
        ('S-E','SEC','definition','Depth E statement','fixture','','active','fixture',NULL,NULL,NULL),
        ('S-OTHER','SEC','definition','Other subject statement','fixture','','active','fixture',NULL,NULL,NULL);
      INSERT INTO statement_subject VALUES('S-MEDIA','SUBJECT-ALPHA',NULL,NULL),('S-OTHER','SUBJECT-BETA',NULL,NULL);
      INSERT INTO src_source_passage VALUES('P-MEDIA','SEC','S-MEDIA',1,'PDF p. 1','Bridge drawing source page',NULL,NULL,NULL);
      INSERT INTO statement_relationship VALUES
        ('S-MEDIA','supports','S-B','fixture',NULL,NULL),('S-MEDIA','cites','S-C','fixture',NULL,NULL),
        ('S-B','supports','S-D','fixture',NULL,NULL),('S-D','supports','S-E','fixture',NULL,NULL);
    """)
    add_reference(db,{'provider':'other','record_id':'drawing-1','revision':'1',
      'canonical_uri':'https://example.invalid/media/drawing-1','source_page_uri':'https://example.invalid/source',
      'media_type':'document','mime_type':'application/pdf','title':'Bridge drawing collection item',
      'language':'en','observed_at':'2026-12-17T00:00:00Z','source_statement_id':'S-MEDIA','passage_id':'P-MEDIA',
      'metadata':{'fixture':True}},None)
    db.commit();db.close()


def node_runner():
    return r"""
const debug=+process.argv[1],port=+process.argv[2];const wait=ms=>new Promise(r=>setTimeout(r,ms));
const json=async u=>{const r=await fetch(u);return r.json()};const targets=await json(`http://127.0.0.1:${debug}/json`);
const ws=new WebSocket(targets.find(x=>x.type==='page').webSocketDebuggerUrl),pending=new Map(),requests=[];let seq=0;
await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no});ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method==='Network.requestWillBeSent')requests.push(m.params.request.url);if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);m.error?p.no(m.error):p.ok(m.result)}};
const send=(method,params={})=>new Promise((ok,no)=>{const id=++seq;pending.set(id,{ok,no});ws.send(JSON.stringify({id,method,params}))});
const ev=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
await send('Page.enable');await send('Runtime.enable');await send('Network.enable');await send('Page.navigate',{url:`http://127.0.0.1:${port}/`});
for(let i=0;i<200;i++){if(await ev("!!document.querySelector('#catalog .catalog-card')"))break;await wait(30)}
const alias=await ev("document.querySelector('#source option:last-child').value");
await ev("document.querySelector('#routes').querySelector('[data-route= browse]')?.click() || document.querySelector('#green').click()");
await ev(`[...document.querySelectorAll('#catalog .catalog-card')].find(c=>c.textContent.toLowerCase().includes(${JSON.stringify(alias.toLowerCase())}))?.click()`);
for(let i=0;i<200;i++){if(await ev("!!document.querySelector('.browse-list .row')"))break;await wait(30)}
const rows=await ev("({text:document.querySelector('#browse').textContent,cards:document.querySelectorAll('#catalog .catalog-card').length})");
if(!(await ev("!!document.querySelector('.browse-list .row')")))throw Error(JSON.stringify(rows));
await ev("[...document.querySelectorAll('#browse button')].find(b=>/^Media · 1/.test(b.textContent))?.click()");
for(let i=0;i<100;i++){if(await ev("document.querySelector('#browse h2')?.textContent&&document.querySelector('.browse-list .row')?.textContent.includes('Bridge drawing collection item')"))break;await wait(30)}
await ev("document.querySelector('.browse-list .row').click()");
for(let i=0;i<300;i++){if(await ev("!!document.querySelector('#graph .node')"))break;await wait(30)}
const initial=await ev("({nodes:document.querySelectorAll('#graph .node').length,depth:document.querySelector('#relationships').textContent.includes('Depth 2'),media:document.querySelector('#reader').textContent.includes('Bridge drawing collection item'),sourceLink:[...document.querySelectorAll('#reader a')].some(a=>a.href==='https://example.invalid/media/drawing-1')})");
const providerLinks=await ev("import('/app.js').then(({recordExternalUrl:f})=>({wiki:f({kind:'provider_record',kb:'wikipedia',source_url:'https://en.wikipedia.org/w/api.php',record:{pageid:123,revision_id:456}}),localWiki:f({kind:'provider_record',kb:'wikipedia',edition:'unidentified wiki edition',record:{page_id:'123',revision_id:'456'}}),dbpedia:f({kind:'provider_record',kb:'dbpedia',record:{subject:'<http://dbpedia.org/resource/Beam>'}}),wikidata:f({kind:'fact',record:{iri:'https://www.wikidata.org/entity/Q42'}}),unsafe:f({kind:'resource',record:{canonical_uri:'https://evil.example/record'}}),unsafeDbpedia:f({kind:'resource',record:{canonical_uri:'https://evil.dbpedia.org/resource/Beam'}})}))");
const depth2=await ev("document.querySelectorAll('#graph .node').length");
await ev("document.querySelector('[aria-label=\"Increase depth\"]')?.click()");await wait(80);
const depth3=await ev("document.querySelectorAll('#graph .node').length");
await ev("document.querySelector('[aria-label=\"Decrease depth\"]')?.click()");await wait(80);
await ev("[...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Collapse branch')?.click()");await wait(80);
const collapsed=await ev("document.querySelectorAll('#graph .node').length");
await ev("[...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Expand branch')?.click()");await wait(80);
const expanded=await ev("document.querySelectorAll('#graph .node').length");
await ev("document.querySelector('.graph-filters summary').click()");
const filters=await ev("[...document.querySelectorAll('.graph-filters input')].map(x=>x.value)");
const edgesBefore=await ev("document.querySelectorAll('#graph .graph-edge').length");
await ev("(()=>{const x=[...document.querySelectorAll('.graph-filters fieldset')].find(f=>f.querySelector('legend').textContent.includes('Relationships')).querySelector('input[value=supports]');x.click()})()");await wait(80);
const filtered=await ev("document.querySelectorAll('#graph .graph-edge').length");
await ev("(()=>{const box=document.querySelector('.graph-filters');const f=[...document.querySelectorAll('.graph-filters fieldset')].find(f=>f.querySelector('legend')?.textContent.includes('Node types'));const x=f?.querySelector('input[value=passage]');if(!x)throw Error('node filter absent: '+box?.outerHTML.slice(0,2000));x.click()})()");await wait(80);
const kindFiltered=await ev("[...document.querySelectorAll('#graph .node')].map(n=>n.textContent).join(' ')");
await ev("document.querySelector('.graph-filters summary').click()");
const origin=await ev("({buttons:[...document.querySelectorAll('#relationships button')].map(b=>b.textContent),controls:[...document.querySelectorAll('#relationships select')].map(s=>s.getAttribute('aria-label'))})");
await ev("(()=>{const s=document.querySelector('[aria-label=\"Random origin source\"]');s.value='';document.querySelector('[aria-label=\"Random origin subject ID\"]').value='';document.querySelector('#relationships button')})()");
await ev("document.querySelector('#relationships button') && [...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Random origin')?.click()");
await wait(100);
await ev("(()=>{const s=document.querySelector('[aria-label=\"Random origin source\"]');s.value=arguments[0];document.querySelector('[aria-label=\"Random origin subject ID\"]').value='SUBJECT-ALPHA';[...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Random origin')?.click()})()".replace('arguments[0]',JSON.stringify(alias)));
await wait(100);
const random=await ev("({root:document.querySelector('#relationships .origin')?.textContent||'',nodes:document.querySelectorAll('#graph .node').length})");
await ev("(()=>{const s=document.querySelector('[aria-label=\"Random origin source\"]');s.value=arguments[0];document.querySelector('[aria-label=\"Random origin node type\"]').value='statement';document.querySelector('[aria-label=\"Random origin subject ID\"]').value='SUBJECT-ALPHA';[...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Random origin')?.click()})()".replace('arguments[0]',JSON.stringify(alias)));await wait(100);
await ev("[...document.querySelectorAll('#relationships button')].find(b=>b.textContent==='Zoom in')?.click()");const camera1=await ev("document.querySelector('#graph svg')?.dataset.camera||''");
await ev("(()=>{const n=[...document.querySelectorAll('#graph .node[role=button]')].find(x=>!x.classList.contains('origin'));n?.focus();n?.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))})()");await wait(100);
const selected=await ev("document.querySelector('#reader h2')?.textContent||''");
await ev("document.querySelector('#graph .node[role=button]')?.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))");await wait(80);
const back=await ev("[...document.querySelectorAll('#context button')].some(b=>b.textContent==='← Back'&&!b.disabled)");
if(back)await ev("[...document.querySelectorAll('#context button')].find(b=>b.textContent==='← Back'&&!b.disabled)?.click()");await wait(80);
const cameraRestored=await ev("document.querySelector('#graph svg')?.dataset.camera||''");
const moreVisible=await ev("[...document.querySelectorAll('#reader button')].some(b=>b.textContent==='Load more incoming and outgoing neighbors')");
if(!moreVisible)throw Error('bounded graph response did not expose a continuation action');
await ev("[...document.querySelectorAll('#reader button')].find(b=>b.textContent==='Load more incoming and outgoing neighbors')?.click()");
for(let i=0;i<100;i++){if(!(await ev("[...document.querySelectorAll('#reader button')].some(b=>b.textContent==='Load more incoming and outgoing neighbors')")))break;await wait(30)}
const moreRemoved=!(await ev("[...document.querySelectorAll('#reader button')].some(b=>b.textContent==='Load more incoming and outgoing neighbors')"));
const externalRequests=requests.filter(u=>/^https?:/.test(u)&&!u.startsWith('http://127.0.0.1:'));
if(!initial.media||!initial.sourceLink||depth3<=depth2||collapsed>=expanded||expanded<=collapsed||edgesBefore<=filtered||kindFiltered.includes('PDF p. 1')||!origin.controls.includes('Random origin source')||!origin.controls.includes('Random origin node type')||!random.root||!selected||!camera1||!back||cameraRestored!==camera1||!moreVisible||!moreRemoved||providerLinks.wiki!=='https://en.wikipedia.org/w/index.php?curid=123&oldid=456'||providerLinks.localWiki!==null||providerLinks.dbpedia!=='https://dbpedia.org/resource/Beam'||providerLinks.wikidata!=='https://www.wikidata.org/entity/Q42'||providerLinks.unsafe!==null||providerLinks.unsafeDbpedia!==null||externalRequests.length)throw Error(JSON.stringify({initial,depth2,depth3,collapsed,expanded,edgesBefore,filtered,filters,kindFiltered,origin,random,selected,providerLinks,camera1,cameraRestored,back,moreVisible,moreRemoved,externalRequests}));
console.log(JSON.stringify({alias,initial,depth2,depth3,collapsed,expanded,edgesBefore,filtered,filters,kindFiltered,random,providerLinks,selected,camera:camera1,cameraRestored,back,moreVisible,moreRemoved,externalRequests}));ws.close();
"""


class Harness:
    def __init__(self):self.calls=[];self.server=None;self.thread=None;self.ready=None;self.failure=[];self.graph_page_test=True
    def serve(self):
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def send(self,value,ctype):
                raw=value if isinstance(value,bytes) else json.dumps(value).encode()
                self.send_response(200);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            def do_GET(self):
                path=urlsplit(self.path).path
                if path=='/api/activity':return self.send([], 'application/json')
                file=(UI/'index.html') if path=='/' else (UI/path.lstrip('/')).resolve()
                if UI not in file.parents or not file.is_file():return self.send_error(404)
                return self.send(file.read_bytes(),'text/html' if file.suffix=='.html' else 'text/javascript' if file.suffix=='.js' else 'text/css')
            def do_POST(self):
                request=json.loads(self.rfile.read(int(self.headers['Content-Length'])));name=request['name'];args=request.get('arguments',{});owner.calls.append((name,args))
                try:
                    result=owner.dispatch(None,name,args)
                    if name=='graph_neighbors' and args.get('kind')=='media' and owner.graph_page_test:
                        offset=args.get('offset',0)
                        result['page']=dict(offset=offset,limit=120,next_offset=120 if offset==0 else None,
                                            has_more=offset==0)
                        result['outcome']='incomplete' if offset==0 else 'complete'
                        if offset==0:result['reason']='fixture continuation page'
                        else:result.pop('reason',None)
                    self.send({'id':'fixture','reply':{'structuredContent':{'result':result}}},'application/json')
                except Exception as exc:self.send({'id':'fixture','reply':{'isError':True,'content':[{'type':'text','text':str(exc)}]}},'application/json')
        self.server=HTTPServer(('127.0.0.1',0),Handler)
        self.ready=__import__('threading').Event()
        def run():
            try:
                with coordinator(None,resource_query) as (dispatch,_):
                    owner.dispatch=dispatch;owner.ready.set();owner.server.serve_forever()
            except BaseException as exc:
                owner.failure.append(exc);owner.ready.set()
        self.thread=Thread(target=run,daemon=True);self.thread.start()
        if not self.ready.wait(20):raise TimeoutError('Catalog coordinator did not start')
        if self.failure:raise self.failure[0]
        return self.server,self.server.server_address[1]


def main():
    chromium=os.getenv('CHROMIUM') or str(Path.home()/'.cache/ms-playwright/chromium_headless_shell-1223/chrome-headless-shell-linux64/chrome-headless-shell')
    node=shutil.which('node')
    if not Path(chromium).is_file() or not node:raise SystemExit('Existing cached Chromium and Node.js are required; this benchmark installs nothing.')
    with tempfile.TemporaryDirectory(prefix='graph-ui-controls-') as tmp:
        root=Path(tmp);project=root/'project';(project/'.engineering-skills').mkdir(parents=True)
        fixture(project);(project/'.engineering-skills'/'data.json').write_text(json.dumps({'inputs':['kb/fixture.sqlite3']}))
        alias=source_name(project,project/'kb'/'fixture.sqlite3')
        binding=project/'.engineering-skills'/'binding.json';binding.write_text('{}')
        previous=os.environ.get('ENGINEERING_SKILLS_BINDING');os.environ['ENGINEERING_SKILLS_BINDING']=str(binding)
        try:
            harness=Harness();server,port=harness.serve()
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));debug=sock.getsockname()[1]
            profile=root/'profile';browser=subprocess.Popen([chromium,'--headless=new','--no-sandbox','--disable-dev-shm-usage','--remote-allow-origins=*',f'--remote-debugging-port={debug}',f'--user-data-dir={profile}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            try:
                for _ in range(200):
                    try:
                        with urlopen(f'http://127.0.0.1:{debug}/json/version',timeout=1):break
                    except Exception:sleep(.05)
                run=subprocess.run([node,'-e',node_runner(),str(debug),str(port)],text=True,capture_output=True,timeout=60)
                if run.returncode:raise RuntimeError(run.stderr.strip() or run.stdout.strip())
                random_args=[args for name,args in harness.calls if name=='random_graph_start']
                if {} not in random_args or {'sources':[alias],'subject':'SUBJECT-ALPHA'} not in random_args or \
                   {'sources':[alias],'kinds':['statement'],'subject':'SUBJECT-ALPHA'} not in random_args:
                    raise AssertionError('Random origin dispatch did not preserve all-local and source/subject arguments: '+repr(random_args))
                if not any(name=='browse' and args.get('kind')=='media' for name,args in harness.calls):
                    raise AssertionError('Media collection browse did not dispatch to the coordinator')
                if not any(name=='open_record' and args.get('kind')=='media' for name,args in harness.calls):
                    raise AssertionError('Media collection navigation did not open a media record')
                if not any(name=='graph_neighbors' and args.get('offset')==120 for name,args in harness.calls):
                    raise AssertionError('Graph continuation control did not request offset 120')
                print(run.stdout.strip());print('coordinator_calls',json.dumps([{'name':n,'args':a} for n,a in harness.calls if n in ('random_graph_start','graph_neighbors','browse','open_record')]))
            finally:browser.terminate();browser.wait(timeout=10);server.shutdown();harness.thread.join(timeout=10)
        finally:
            if previous is None:os.environ.pop('ENGINEERING_SKILLS_BINDING',None)
            else:os.environ['ENGINEERING_SKILLS_BINDING']=previous


if __name__=='__main__':main()

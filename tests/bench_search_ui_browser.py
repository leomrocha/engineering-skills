"""Exercise search controls and result navigation in Chromium against an offline mock API."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
from threading import Thread
from time import sleep
from urllib.parse import parse_qs,urlsplit
from urllib.request import urlopen
import zlib

ROOT=Path(__file__).resolve().parents[1]
UI=ROOT/'kb'/'ui'


def png_fixture():
    def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    raw=b'\x00'+bytes([40,145,205,255])*8
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',8,1,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')


def pdf_fixture():
    content=b'BT /F1 14 Tf 40 100 Td (Search preview page) Tj ET'
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
      b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
      b'<< /Length '+str(len(content)).encode()+b' >>\nstream\n'+content+b'\nendstream',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out=bytearray(b'%PDF-1.4\n');offsets=[0]
    for i,obj in enumerate(objects,1):offsets.append(len(out));out.extend(f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n')
    xref=len(out);out.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]:out.extend(f'{off:010d} 00000 n \n'.encode())
    out.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(out)


def row(kind,ident,title,record,**extra):
    return {'kb':'fixture','kind':kind,'id':ident,'revision':None,'record':record,**extra}


class Handler(BaseHTTPRequestHandler):
    calls=[];aborted=[];external=[];image=b'';pdf=b''
    def log_message(self,*_):pass
    def send_json(self,value,status=200):
        raw=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)));self.end_headers()
        try:self.wfile.write(raw)
        except (BrokenPipeError,ConnectionResetError):
            if self.command=='POST':raise
            return
    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=='/api/activity':return self.send_json([])
        if url.path=='/calls':return self.send_json(self.calls)
        if url.path=='/aborted':return self.send_json(self.aborted)
        if url.path=='/media':
            ident=parse_qs(url.query).get('id',[''])[0]
            raw,mime=(self.image,'image/png') if ident=='m-image' else (self.pdf,'application/pdf')
            self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(raw)))
            self.end_headers();self.wfile.write(raw);return
        path=UI/'index.html' if url.path=='/' else (UI/url.path.lstrip('/')).resolve()
        if UI not in path.parents or not path.is_file():return self.send_error(404)
        raw=path.read_bytes();self.send_response(200);self.send_header('Content-Type','text/html' if path.suffix=='.html' else
          'text/javascript' if path.suffix=='.js' else 'text/css');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])));name=request['name'];args=request.get('arguments',{})
        self.calls.append({'name':name,'args':args})
        if name=='list_kbs':data=[{'kb':'fixture','layers':['statements','media','discovery'],
            'tools':['statements','media_record','discovery_record']}]
        elif name=='search_autocomplete':
            sleep(.04);data={'suggestions':[{'term':'bridge scan','documents':4},{'term':'bridge design','documents':2}],'sources':[{'kb':'fixture','outcome':'complete'}]}
        elif name=='search_kbs':
            if args.get('term')=='slow':sleep(.35)
            if args.get('term')=='error':return self.send_json({'error':'fixture search failure'},503)
            if args.get('snapshot') and args.get('term')=='changed':
                return self.send_json({'id':'fixture-call','reply':{'isError':True,'content':[{'type':'text',
                  'text':'search snapshot mismatch or unavailable, restart at offset 0 without snapshot'}]}})
            if args.get('annotation_filters'):
                fact={'fact_id':'fact-ui-01','title':'Beam width','subject':'beam:17','predicate':'has:width','object':'30',
                  'object_kind':'literal','origin':'asserted','passage_id':'passage:ui-01',
                  'annotations':{'schema_version':1,'quantities':[{'name':'width','value':30,'unit':'mm','status':'measured'}],
                    'verification_status':'verified','source':{'source_id':'src-ui-01','page':12},
                    'figure_role':'dimensioned_view'}}
                matches=[row('fact','fact-ui-01','Beam width',fact,rank_score=.016,
                  match_explanation={'mode':'auto','matched_fields':['annotations'],'method':'indexed annotation filter','source_rank':1})]
            elif args.get('kinds')==['discovery']:
                discovery={'discovery_id':'disc:ui-01','source_id':'src-ui-01','edition_id':'ed:ui-01',
                  'source_sha256':'a'*64,'kind':'discovery','source_kind':'pdf','locator':'PDF physical page 12',
                  'page_number':12,'row_locator':None,'language':'ja','title':'Matsushiro guide',
                  'discovery_status':'ready','text_status':'native_text_candidate','ocr_status':'pending',
                  'excerpt':'床下の礎石や束石には安山岩を使用する。',
                  'matches':['title','metadata_text','content'],'relevance':.72}
                matches=[row('discovery','disc:ui-01','Matsushiro guide',discovery,
                  rank_score=.016,match_explanation={'mode':'substring','matched_fields':['content'],
                  'method':'same-file discovery FTS5','source_rank':1})]
            elif args.get('offset',0)>=2:
                matches=[row('media','m-pdf','Drawing PDF',{'title':'Drawing PDF','summary':'Bridge drawing preview',
                  'mime_type':'application/pdf','media_type':'document','local_path':'drawing.pdf','locator':{'page_number':1}})]
            else:
                matches=[row('statement','S-1','Bridge scan statement',{'statement_text':'A bridge scan identifies the support bearing.',
                    'title':'Bridge scan statement'},bm25=1.5,rank_score=.016,
                    match_explanation={'mode':args.get('mode'),'matched_fields':['statement_text'],'method':'fixture lexical rank','source_rank':1}),
                  row('media','m-image','Bridge scan image',{'title':'Bridge scan image','summary':'Bridge elevation image',
                    'mime_type':'image/png','media_type':'image','local_path':'bridge.png'})]
            data={'requested':['fixture'],'selected':['fixture'],'sources':[{'kb':'fixture','outcome':'complete_with_results',
                'match_count':len(matches),'index':'ready','lexical':{'index':'ready'},'semantic':{'index':'ready'}}],
                'matches':matches,'linked':[],'links':[],'outcome':'complete',
                'page':{'snapshot':'snapshot-1','total':3,'offset':args.get('offset',0),'page_size':args.get('page_size',2),
                  'has_more':args.get('kinds')!=['discovery'] and args.get('offset',0)<2,
                  'next_offset':2 if args.get('kinds')!=['discovery'] and args.get('offset',0)<2 else None}}
        elif name=='discovery_record':
            evidence={'discovery_id':'disc:ui-01','source_id':'src-ui-01','edition_id':'ed:ui-01',
              'source_sha256':'a'*64,'kind':'discovery','source_kind':'pdf','locator':'PDF physical page 12',
              'page_number':12,'row_locator':None,'language':'ja','language_status':'reviewed',
              'language_declared':'fr','language_reviewed':'ja','language_candidate':'de','title':'Matsushiro guide',
              'discovery_status':'ready','text_status':'native_text_candidate','ocr_status':'pending',
              'content':'床下の礎石や束石には安山岩を使用する。',
              'evidence':{'method':'fixture page text','page_inventory_status':'native_text_candidate'}}
            data={'kb':'fixture','result':{'source_id':'src-ui-01','edition_id':'ed:ui-01',
              'source_sha256':'a'*64,'source_kind':'pdf','discovery_status':'ready',
              'text_status':'native_text_candidate','ocr_status':'pending',
              'metadata':{'title':'Matsushiro guide','url':'urn:fixture:source'},
              'records':[evidence],'status':'ready','has_more':False}}
        elif name=='graph_neighbors':
            root=row(args['kind'],args['id'],'Selected result',{'title':'Selected result'})
            data={'root':root,'neighbors':[],'links':[],'outcome':'complete'}
        elif name=='open_record':
            opened=row(args['kind'],args['id'],'Opened record',{'title':'Opened record'})
            data={'requested':['fixture'],'selected':['fixture'],'sources':[],'matches':[opened],'linked':[],'links':[],'outcome':'complete'}
        else:return self.send_error(400)
        try:self.send_json({'id':'fixture-call','reply':{'structuredContent':{'result':data}}})
        except (BrokenPipeError,ConnectionResetError):self.aborted.append({'name':name,'term':args.get('term')})


NODE_RUNNER=r"""
const debug=process.argv[1],port=process.argv[2],wait=ms=>new Promise(r=>setTimeout(r,ms));
async function json(url){let error;for(let i=0;i<80;i++){try{return await(await fetch(url)).json()}catch(e){error=e;await wait(50)}}throw error}
const pages=await json(`http://127.0.0.1:${debug}/json`),page=pages.find(x=>x.type==='page'),ws=new WebSocket(page.webSocketDebuggerUrl),pending=new Map();let seq=0,external=[];
await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no});ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method==='Network.requestWillBeSent'&&/^https?:/.test(m.params.request.url)&&!m.params.request.url.startsWith(`http://127.0.0.1:${port}/`))external.push(m.params.request.url);
 if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result)}};
const send=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}))});
const ev=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value};
await send('Page.enable');await send('Runtime.enable');await send('Network.enable');await send('Page.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});await send('Page.navigate',{url:`http://127.0.0.1:${port}/`});
for(let i=0;i<200;i++){if(await ev("!!document.querySelector('#source option[value=fixture]')"))break;await wait(25)}
await ev("(()=>{const t=document.querySelector('#term');t.value='br';t.dispatchEvent(new Event('input',{bubbles:true}));setTimeout(()=>{t.value='bridge sc';t.dispatchEvent(new Event('input',{bubbles:true}))},30)})()");
for(let i=0;i<100;i++){if(await ev("document.querySelectorAll('#suggestions [role=option]').length===2"))break;await wait(30)}
const autocomplete=await ev("({count:document.querySelectorAll('#suggestions [role=option]').length,expanded:document.querySelector('#term').getAttribute('aria-expanded'),label:document.querySelector('#suggestions [role=option]').textContent.trim(),modes:[...document.querySelector('#search-mode').options].map(x=>({value:x.value,disabled:x.disabled})),availability:document.querySelector('#semantic-availability').textContent,providerOptions:document.querySelectorAll('#access option').length})");
await ev("(()=>{const t=document.querySelector('#term');t.focus();t.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}));t.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));document.querySelector('#source').value='fixture';document.querySelector('#search-mode').value='auto';document.querySelector('#kind').value='media';document.querySelector('#subject').value='Bridge';document.querySelector('#language').value='en';document.querySelector('#media-type').value='image';document.querySelector('#page-size').value='10';document.querySelector('#search').requestSubmit()})()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#context h2')?.textContent==='bridge scan'"))break;await wait(30)}
for(let i=0;i<100;i++){if(await ev("document.querySelector('.result-image')?.naturalWidth===8"))break;await wait(30)}
const first=await ev("({heading:document.querySelector('#context h2')?.textContent,highlight:document.querySelector('#results mark')?.textContent,source:document.querySelector('#source').value,preview:document.querySelector('.result-image')?.naturalWidth,explanation:document.querySelector('#results').textContent.includes('fixture lexical rank'),hybridScore:document.querySelector('#results').textContent.includes('Hybrid score'),semanticState:document.querySelector('#context').textContent.includes('Semantic index'),graphButton:[...document.querySelectorAll('#results button')].some(b=>b.textContent==='Open graph'),recent:document.querySelectorAll('#query-history button').length})");
const calls=await json(`http://127.0.0.1:${port}/calls`),autocompleteCalls=calls.filter(x=>x.name==='search_autocomplete').length,searchCall=calls.findLast(x=>x.name==='search_kbs');
await ev("[...document.querySelectorAll('#results button')].find(b=>b.textContent==='Next results').click()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#results .result-document')!==null"))break;await wait(30)}
const nextCall=(await json(`http://127.0.0.1:${port}/calls`)).findLast(x=>x.name==='search_kbs').args,pageText=await ev("document.querySelector('#results .search-pagination').textContent");
const next=await ev("({pdf:!!document.querySelector('#results .result-document'),title:document.querySelector('#results .search-result-open strong')?.textContent,offset:Number(document.querySelector('#results .search-pagination')?.textContent.match(/Results (\\d+)/)?.[1])})");
await ev("document.querySelector('#results .search-pagination button').click()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#context h2')?.textContent==='bridge scan'"))break;await wait(25)}
const restored=await ev("document.querySelector('#results .search-back-history')?.textContent.includes('bridge scan')||false");
await ev("document.querySelector('#results .search-result .graph-launch')?.click()");
for(let i=0;i<120;i++){if((await json(`http://127.0.0.1:${port}/calls`)).some(x=>x.name==='graph_neighbors'))break;await wait(25)}
const graphCalls=(await json(`http://127.0.0.1:${port}/calls`)).filter(x=>x.name==='graph_neighbors').length;
const vectorModes=[];for(const mode of ['semantic','hybrid']){
 await ev(`(()=>{document.querySelector('#term').value='${mode} topic';document.querySelector('#search-mode').value='${mode}';document.querySelector('#search').requestSubmit()})()`);
 for(let i=0;i<200;i++){if(await ev(`document.querySelector('#context h2')?.textContent==='${mode} topic'`))break;await wait(25)}
 vectorModes.push((await json(`http://127.0.0.1:${port}/calls`)).findLast(x=>x.name==='search_kbs').args.mode)}
await ev("(()=>{document.querySelector('#search-mode').value='auto';document.querySelector('#term').value='changed';document.querySelector('#search').requestSubmit()})()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#context h2')?.textContent==='changed'"))break;await wait(25)}
await ev("[...document.querySelectorAll('#results button')].find(b=>b.textContent==='Next results').click()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#notice button')?.textContent==='Restart search'"))break;await wait(25)}
const changed=await ev("({notice:document.querySelector('#notice').textContent,oldResults:document.querySelectorAll('#results .search-result').length})");
await ev("document.querySelector('#notice button').click()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#notice').textContent===''"))break;await wait(25)}
const restarted=(await json(`http://127.0.0.1:${port}/calls`)).findLast(x=>x.name==='search_kbs').args;
await ev("(()=>{document.querySelector('#search-mode').value='auto';document.querySelector('#term').value='slow';document.querySelector('#search').requestSubmit();setTimeout(()=>{document.querySelector('#term').value='fast';document.querySelector('#search').requestSubmit()},20)})()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#context h2')?.textContent==='fast'"))break;await wait(25)}
await wait(450);const stale=await ev("document.querySelector('#context h2')?.textContent");
await ev("(()=>{document.querySelector('#term').value='error';document.querySelector('#search').requestSubmit()})()");
for(let i=0;i<100;i++){if(await ev("document.querySelector('#notice button')?.textContent==='Retry search'"))break;await wait(25)}
const recovery=await ev("({retry:document.querySelector('#notice button')?.textContent,oldResults:document.querySelectorAll('#results .search-result').length})"),aborted=await json(`http://127.0.0.1:${port}/aborted`);
await ev("(()=>{document.querySelector('#kind').value='discovery';document.querySelector('#search-mode').value='substring';document.querySelector('#term').value='礎石';document.querySelector('#search').requestSubmit()})()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#results .search-result-open strong')?.textContent==='Matsushiro guide'"))break;await wait(25)}
const discoverySearch=await ev("({card:document.querySelector('#results').textContent.includes('PDF physical page 12'),label:document.querySelector('#kind option[value=discovery]').textContent==='Source discovery'})");
await ev("document.querySelector('#results .search-result-open').click()");
await ev("[...document.querySelectorAll('#reader button')].find(b=>b.textContent==='Read source evidence').click()");
for(let i=0;i<200;i++){if((await json(`http://127.0.0.1:${port}/calls`)).some(x=>x.name==='discovery_record'))break;await wait(25)}
for(let i=0;i<100;i++){if(await ev("document.querySelector('#reader').textContent.includes('fixture page text')"))break;await wait(25)}
const discoveryCall=(await json(`http://127.0.0.1:${port}/calls`)).findLast(x=>x.name==='discovery_record');
const discoveryRead=await ev("({page:document.querySelector('#reader').textContent.includes('PDF physical page 12'),text:document.querySelector('#reader').textContent.includes('床下の礎石や束石には安山岩を使用する。'),language:document.querySelector('#reader').textContent.includes('language statusreviewed'),candidate:document.querySelector('#reader').textContent.includes('language candidatede'),inventory:document.querySelector('#reader').textContent.includes('page inventory statusnative_text_candidate')})");
await ev("(()=>{document.querySelector('#kind').value='';document.querySelector('#term').value='';document.querySelector('#search-mode').value='auto';document.querySelector('#source').value='';document.querySelector('#sources').value='';document.querySelector('#subject').value='';document.querySelector('#language').value='';document.querySelector('#media-type').value='';document.querySelector('#annotation-name').value='width';document.querySelector('#annotation-unit').value='mm';document.querySelector('#annotation-min').value='25';document.querySelector('#annotation-max').value='40';document.querySelector('#verification-status').value='verified';document.querySelector('#search').requestSubmit()})()");
for(let i=0;i<200;i++){if(await ev("document.querySelector('#results .search-result-open strong')?.textContent==='beam:17 width 30'"))break;await wait(25)}
const annotationSearch=await ev("({card:document.querySelector('#results .search-result-open strong')?.textContent,reader:document.querySelector('#reader').textContent.includes('Quantities and dimensions')&&document.querySelector('#reader').textContent.includes('30')&&document.querySelector('#reader').textContent.includes('dimensioned_view')})");
const annotationCall=(await json(`http://127.0.0.1:${port}/calls`)).findLast(x=>x.name==='search_kbs'&&x.args.annotation_filters);
await send('Page.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await wait(100);
const mobile=await ev("({viewport:innerWidth,document:document.documentElement.scrollWidth,search:document.querySelector('#search').getBoundingClientRect().width,controls:[...document.querySelectorAll('#search input,#search select,#search button')].every(x=>x.getBoundingClientRect().width>0)})");
console.log(JSON.stringify({autocomplete,autocompleteCalls,first,searchCall,next,restored,graphCalls,vectorModes,changed,restarted,nextCall,pageText,stale,recovery,aborted,discoverySearch,discoveryCall,discoveryRead,annotationSearch,annotationCall,mobile,external_requests:external.length}));ws.close();
"""


def main():
    executable=os.getenv('CHROMIUM') or shutil.which('chromium') or '/snap/bin/chromium';node=shutil.which('node')
    if not Path(executable).exists() or not node:raise SystemExit('Chromium and Node.js are required; this harness installs no packages.')
    Handler.calls=[];Handler.aborted=[];Handler.external=[];Handler.image=png_fixture();Handler.pdf=pdf_fixture()
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);port=server.server_address[1];Thread(target=server.serve_forever,daemon=True).start()
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));debug_port=sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='search-ui-browser-') as profile:
        browser=subprocess.Popen([executable,'--headless=new','--no-sandbox','--disable-dev-shm-usage','--remote-allow-origins=*',
          f'--remote-debugging-port={debug_port}',f'--user-data-dir={profile}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                try:
                    with urlopen(f'http://127.0.0.1:{debug_port}/json/version',timeout=1):break
                except Exception:sleep(.05)
            output=subprocess.run([node,'-e',NODE_RUNNER,str(debug_port),str(port)],text=True,capture_output=True,timeout=90,check=False)
            if output.returncode:raise RuntimeError(output.stderr.strip() or output.stdout.strip() or 'Chromium CDP harness failed')
            result=json.loads(output.stdout.strip().splitlines()[-1])
            assert result['autocomplete']['count']==2 and result['autocomplete']['expanded']=='true',result
            assert result['autocompleteCalls']==1 and {'exact','phrase','prefix','substring','wildcard','typo'}.issubset({x['value'] for x in result['autocomplete']['modes']}) and result['autocomplete']['providerOptions']==3,result
            assert not any(x['disabled'] for x in result['autocomplete']['modes']) and 'names the reason' in result['autocomplete']['availability'],result
            args=result['searchCall']['args']
            assert args['mode']=='auto' and args['page_size']==10 and args['kinds']==['media'] and args['subject']=='Bridge' and args['language']=='en' and args['media_types']==['image'] and args['sources']==['fixture'],args
            assert result['first']['highlight'].casefold()=='bridge' and result['first']['preview']==8 and result['first']['explanation'] and not result['first']['hybridScore'] and result['first']['semanticState'] and result['first']['graphButton'] and result['first']['recent']>0,result
            assert result['next']['pdf'] and result['next']['title']=='Drawing PDF',result
            assert result['nextCall']['snapshot']=='snapshot-1' and result['nextCall']['offset']==2 and ' of 3' in result['pageText'],result
            assert 'The knowledge base changed after the first page.' in result['changed']['notice'] and result['changed']['oldResults']>0,result
            assert result['restarted']['term']=='changed' and result['restarted']['offset']==0 and 'snapshot' not in result['restarted'],result
            assert result['graphCalls']>0 and result['vectorModes']==['semantic','hybrid'] and result['stale']=='fast',result
            assert {'name':'search_kbs','term':'slow'} in result['aborted'],result
            assert result['recovery']['retry']=='Retry search' and result['recovery']['oldResults']>0,result
            assert result['discoverySearch']=={'card':True,'label':True},result
            assert result['discoveryCall']['args']=={'kb':'fixture','source_id':'src-ui-01','limit':1000,
              'edition_id':'ed:ui-01','page':12},result
            assert result['discoveryRead']=={'page':True,'text':True,'language':True,'candidate':True,'inventory':True},result
            assert result['annotationSearch']['card']=='beam:17 width 30' and result['annotationSearch']['reader'],result
            assert result['annotationCall']['args']['term']=='' and result['annotationCall']['args']['annotation_filters']=={'quantity_name':'width','unit':'mm','minimum':25,'maximum':40,'verification_status':'verified'},result
            assert result['mobile']['document']<=result['mobile']['viewport'] and result['mobile']['controls'],result
            assert result['external_requests']==0,result
            print(json.dumps(result))
        finally:browser.terminate();browser.wait(timeout=10);server.shutdown()


if __name__=='__main__':main()

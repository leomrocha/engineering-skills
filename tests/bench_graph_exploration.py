"""Measure sparse SVG and dense Canvas graph rendering with a local mock API."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import tempfile
from threading import Thread
from time import perf_counter, sleep
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'kb' / 'ui'


def record(ident):
    return {'kb':'fixture','kind':'statement','id':ident,'revision':None,
            'record':{'statement_text':'Synthetic graph node '+ident,'title':'Synthetic graph node '+ident}}


def result(term):
    count=20 if term.startswith('sparse') else 500
    rows=[record(f'S-{i:04d}') for i in range(count)]
    edges=[]
    for i in range(1,count):
        source=0 if count>100 else i-1
        edges.append({'source':['fixture','statement',rows[source]['id'],None],
                      'target':['fixture','statement',rows[i]['id'],None],
                      'relation':'depends_on','outcome':'resolved'})
    return {'requested':['fixture'],'selected':['fixture'],'sources':[{'kb':'fixture','outcome':'complete_with_results'}],
            'matches':[rows[0]],'linked':rows[1:],'links':edges,'outcome':'complete'}


class Handler(BaseHTTPRequestHandler):
    calls=[]
    def log_message(self, *_):
        pass
    def do_GET(self):
        if self.path=='/api/activity':
            return self.send_json([])
        if self.path.startswith('/calls'):
            if 'clear=1' in self.path:self.calls.clear()
            return self.send_json(self.calls)
        if self.path=='/': path=UI/'index.html'
        else:
            path=(UI/self.path.lstrip('/')).resolve()
            if UI not in path.parents or not path.is_file():
                self.send_error(404);return
        data=path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type','text/html' if path.suffix=='.html' else
                         'text/javascript' if path.suffix=='.js' else 'text/css')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers();self.wfile.write(data)
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        name,args=request['name'],request.get('arguments',{})
        self.calls.append(name)
        if name=='list_kbs': data=[{'kb':'fixture','layers':['statements'],'tools':['statements']}]
        elif name=='search_kbs': data=result(args.get('term','sparse'))
        elif name=='graph_neighbors':
            root=record(args['id']);neighbor=record('S-LAZY')
            data={'root':root,'neighbors':[neighbor],
                  'links':[{'source':['fixture','statement',root['id'],None],
                            'target':['fixture','statement',neighbor['id'],None],
                            'relation':'depends_on','outcome':'resolved'}],'outcome':'complete'}
        elif name=='random_graph_start': data={'outcome':'complete_with_results','selected':record('S-RANDOM')}
        elif name=='open_record':
            row=record(args['id']);data={'requested':['fixture'],'selected':['fixture'],
              'sources':[{'kb':'fixture','outcome':'complete_with_results'}],
              'matches':[row],'linked':[],'links':[],'outcome':'complete'}
        else: return self.send_error(400)
        self.send_json({'id':'mock','reply':{'structuredContent':{'result':data}}})
    def send_json(self,value):
        raw=json.dumps(value).encode();self.send_response(200)
        self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)))
        self.end_headers();self.wfile.write(raw)


NODE_RUNNER=r"""
const debugPort=process.argv[1], appPort=process.argv[2], pageUrl=process.argv[3];
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function json(url){const response=await fetch(url),body=await response.text();
 try{return JSON.parse(body)}catch{throw Error(`Invalid JSON from ${url}: HTTP ${response.status}; body=${body.slice(0,200)}`)}}
const targets=await json(`http://127.0.0.1:${debugPort}/json`);
const target=targets.find(x=>x.type==='page');
const ws=new WebSocket(target.webSocketDebuggerUrl), pending=new Map();let sequence=0;
await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
ws.onmessage=event=>{const message=JSON.parse(event.data);if(message.id&&pending.has(message.id)){
 const p=pending.get(message.id);pending.delete(message.id);message.error?p.reject(message.error):p.resolve(message.result);}};
function send(method,params={}){const id=++sequence;return new Promise((resolve,reject)=>{
 pending.set(id,{resolve,reject});ws.send(JSON.stringify({id,method,params}));});}
const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
 if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value;};
await send('Page.enable');await send('Runtime.enable');await send('Page.navigate',{url:pageUrl});
for(let i=0;i<200;i++){if(await evaluate("!!document.querySelector('#source option[value=fixture]')"))break;await wait(50);}
async function sample(term){
 await fetch(`http://127.0.0.1:${appPort}/calls?clear=1`);
 const start=await evaluate(`(()=>{performance.mark('graph-start');document.querySelector('#term').value=${JSON.stringify(term)};document.querySelector('#search').requestSubmit();return performance.now()})()`);
 let state;
 for(let i=0;i<400;i++){state=await evaluate(`(()=>{const h=document.querySelector('#context h2'),g=document.querySelector('#graph');
 return h&&h.textContent===${JSON.stringify(term)}&&g?{backend:g.querySelector('canvas')?'canvas':'svg',nodes:g.querySelectorAll('.node').length}:null})()`);
 if(state)break;await wait(25);}
 if(!state)throw Error('graph did not render for '+term);
 state.ms=await evaluate('performance.now()')-start;
 if(state.backend==='canvas')await evaluate("(()=>{const c=document.querySelector('#graph canvas'),r=c.getBoundingClientRect(),v=JSON.parse(c.dataset.camera);c.dispatchEvent(new MouseEvent('click',{bubbles:true,clientX:r.left+(330+v.x)*r.width/660,clientY:r.top+(220+v.y)*r.height/470}))})()");
 else await evaluate("document.querySelector('#graph .node').dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 let neighborCalls=0;for(let i=0;i<100;i++){const calls=await json(`http://127.0.0.1:${appPort}/calls`);
 neighborCalls=calls.filter(n=>n==='graph_neighbors').length;if(neighborCalls)break;await wait(25);}
 if(!neighborCalls)throw Error('node click did not call graph_neighbors for '+term);
 state.lazy_neighbor_call=true;
 return state;
}
const samples={sparse:[],dense:[]};
for(let i=0;i<4;i++){samples.sparse.push(await sample('sparse-'+i));samples.dense.push(await sample('dense-'+i));}
const summary={};for(const [kind,values] of Object.entries(samples)){
 const ms=values.map(v=>v.ms).sort((a,b)=>a-b);summary[kind]={renderer:values.at(-1).backend,nodes:kind==='sparse'?20:500,
 median_ms:ms[Math.floor(ms.length/2)],p95_ms:ms.at(-1),lazy_neighbor_call:values.every(v=>v.lazy_neighbor_call)};}
console.log(JSON.stringify(summary));ws.close();
"""


def main():
    executable=os.getenv('CHROMIUM') or shutil.which('chromium') or '/snap/bin/chromium'
    node=shutil.which('node')
    if not Path(executable).exists() or not node: raise SystemExit('Chromium and Node.js are required; neither tool installs packages.')
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);port=server.server_address[1]
    Thread(target=server.serve_forever,daemon=True).start()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));debug_port=sock.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix='graph-ui-benchmark-') as profile:
        browser=subprocess.Popen([executable,'--headless=new','--no-sandbox','--disable-dev-shm-usage',
          '--remote-allow-origins=*',f'--remote-debugging-port={debug_port}',f'--user-data-dir={profile}','about:blank'],
          stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                try:
                    with urlopen(f'http://127.0.0.1:{debug_port}/json/version',timeout=1) as response:
                        break
                except Exception: sleep(.05)
            output=subprocess.run([node,'-e',NODE_RUNNER,str(debug_port),str(port),f'http://127.0.0.1:{port}/'],
                                  text=True,capture_output=True,timeout=90,check=False)
            if output.returncode:
                raise RuntimeError(output.stderr.strip() or output.stdout.strip() or 'Node CDP harness failed')
            print(output.stdout.strip())
        finally:
            browser.terminate();browser.wait(timeout=10);server.shutdown()


if __name__=='__main__': main()

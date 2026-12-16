"""Exercise the local media inspector in Chromium with offline PNG, WAV, WebM and PDF fixtures."""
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
import wave
import zlib

ROOT=Path(__file__).resolve().parents[1]
UI=ROOT/'kb'/'ui'
sys_path=str(ROOT/'kb')
import sys
sys.path.insert(0,sys_path)
from media_access import open_scoped_media
from media_reference import safe_relative_path


def png_fixture():
    def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
    raw=b''.join(b'\x00'+bytes([30,130,210,255])*8 for _ in range(4))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',8,4,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')


def pdf_fixture():
    content1=b'BT /F1 14 Tf 40 100 Td (Drawing page one) Tj ET'
    content2=b'BT /F1 14 Tf 40 100 Td (Drawing page two) Tj ET'
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>',
      b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 7 0 R >> >> /Contents 4 0 R >>',
      b'<< /Length '+str(len(content1)).encode()+b' >>\nstream\n'+content1+b'\nendstream',
      b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >>',
      b'<< /Length '+str(len(content2)).encode()+b' >>\nstream\n'+content2+b'\nendstream',
      b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out=bytearray(b'%PDF-1.4\n');offsets=[0]
    for i,obj in enumerate(objects,1):offsets.append(len(out));out.extend(f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n')
    xref=len(out);out.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]:out.extend(f'{off:010d} 00000 n \n'.encode())
    out.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(out)


def wav_fixture(path):
    with wave.open(str(path),'wb') as sound:
        sound.setnchannels(1);sound.setsampwidth(2);sound.setframerate(8000)
        sound.writeframes(b''.join(struct.pack('<h',int(12000*((i%80)/80-.5))) for i in range(8000)))


def media_records(media_dir):
    common={'provider':'commons','revision':'987654','canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ADemo&oldid=987654',
      'source_page_uri':'https://commons.wikimedia.org/wiki/File:Demo','creator':'Fixture author','license_name':'CC BY-SA 4.0',
      'license_uri':'https://creativecommons.org/licenses/by-sa/4.0/','attribution':'Fixture author, Commons','observed_at':'2026-12-16T10:00:00Z',
      'source_statement_id':'S-DEMO','passage_id':'P-DEMO'}
    records={
      'image':{**common,'media_reference_id':'m-image','record_id':'File:Demo.png','canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ADemo.png&oldid=987654',
        'media_uri':'https://upload.wikimedia.org/wikipedia/commons/demo.png','media_type':'image','mime_type':'image/png','title':'Bridge scan',
        'local_path':'image.png','language':'en','duration_ms':None,'locator':{'page_number':2},'metadata':{'page_id':'10'},
        'segments':[{'segment_id':'figure-1','segment_type':'figure','language':'en','start_ms':None,'end_ms':None,'page_number':2,
          'region':{'x':1,'y':1,'width':4,'height':2,'frame_width':8,'frame_height':4},'text':'Bridge elevation','source_locator':'PDF p. 2','attribution':'Fixture author'}]},
      'audio':{**common,'media_reference_id':'m-audio','record_id':'File:Demo.wav','canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ADemo.wav&oldid=987654',
        'media_uri':None,'media_type':'audio','mime_type':'audio/wav','title':'Field recording','local_path':'audio.wav','language':'en','duration_ms':1000,
        'locator':{},'metadata':{},'segments':[{'segment_id':'chapter-a','segment_type':'chapter','language':'en','start_ms':250,'end_ms':400,
          'page_number':None,'region':None,'text':'Valve opens','source_locator':'00:00:00.250','attribution':None},
          {'segment_id':'transcript-a','segment_type':'transcript','language':'en','start_ms':500,'end_ms':800,'page_number':None,'region':None,
           'text':'Water begins to flow','source_locator':'00:00:00.500','attribution':'Fixture author'}]},
      'video':{**common,'media_reference_id':'m-video','record_id':'File:Demo.webm','canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ADemo.webm&oldid=987654',
        'media_uri':None,'media_type':'video','mime_type':'video/webm','title':'Test clip','local_path':'video.webm','language':'en','duration_ms':1000,
        'locator':{},'metadata':{},'segments':[{'segment_id':'chapter-v','segment_type':'chapter','language':'en','start_ms':200,'end_ms':500,
          'page_number':None,'region':None,'text':'Clip starts','source_locator':'00:00:00.200','attribution':None}]},
      'pdf':{**common,'media_reference_id':'m-pdf','record_id':'File:Drawing.pdf','canonical_uri':'https://commons.wikimedia.org/w/index.php?title=File%3ADrawing.pdf&oldid=987654',
        'media_uri':None,'media_type':'document','mime_type':'application/pdf','title':'Drawing PDF','local_path':'drawing.pdf','language':'en','duration_ms':None,
        'locator':{'page_number':2},'metadata':{},'segments':[{'segment_id':'page-1','segment_type':'figure','language':'en','start_ms':None,'end_ms':None,
          'page_number':1,'region':{'x':10,'y':20,'width':80,'height':40,'frame_width':300,'frame_height':200},'text':'Plan view','source_locator':'PDF p. 1','attribution':None},
          {'segment_id':'page-2','segment_type':'figure','language':'en','start_ms':None,'end_ms':None,'page_number':2,
           'region':{'x':20,'y':30,'width':60,'height':50,'frame_width':300,'frame_height':200},'text':'Elevation view','source_locator':'PDF p. 2','attribution':None}]}}
    for kind,row in records.items():row['record_id']=row['record_id']
    return records


class Handler(BaseHTTPRequestHandler):
    data={};root=None
    def log_message(self,*_):pass
    def send_json(self,value):
        raw=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Type','application/json');
        self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=='/api/activity':return self.send_json([])
        if url.path=='/media':
            args=parse_qs(url.query);kind=args.get('id',[''])[0].removeprefix('m-');record=self.data.get(kind)
            if not record or not record.get('local_path'):return self.send_error(404)
            try:relative=safe_relative_path(record['local_path'],self.root);fd,size=open_scoped_media(self.root,relative)
            except (OSError,ValueError):return self.send_error(404)
            try:
                raw=os.read(fd,size);mime=record['mime_type'].split(';',1)[0]
                self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(size));
                self.send_header('Accept-Ranges','bytes');self.end_headers();self.wfile.write(raw)
            finally:os.close(fd)
            return
        path=UI/'index.html' if url.path=='/' else (UI/url.path.lstrip('/')).resolve()
        if UI not in path.parents or not path.is_file():return self.send_error(404)
        raw=path.read_bytes();self.send_response(200);self.send_header('Content-Type','text/html' if path.suffix=='.html' else
           'text/javascript' if path.suffix=='.js' else 'text/css');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_POST(self):
        request=json.loads(self.rfile.read(int(self.headers['Content-Length'])));name=request['name'];args=request.get('arguments',{})
        if name=='list_kbs':data=[{'kb':'fixture','layers':['media'],'tools':['media_record']}]
        elif name=='search_kbs':
            matches=[]
            for record in self.data.values():
                if args.get('media_types') and record['media_type'] not in args['media_types']:continue
                if args.get('term','').casefold() not in (record['title']+' '+record['record_id']).casefold():continue
                matches.append({'kb':'fixture','kind':'media','id':record['media_reference_id'],'revision':None,'record':{k:v for k,v in record.items() if k!='segments'}})
            data={'matches':matches,'linked':[],'links':[],'sources':[{'kb':'fixture','outcome':'complete_with_results','match_count':len(matches)}],
                  'requested':['fixture'],'selected':['fixture'],'outcome':'complete'}
        elif name=='graph_neighbors':
            kind=args['id'].removeprefix('m-');root=self.data[kind]
            data={'root':{'kb':'fixture','kind':'media','id':root['media_reference_id'],'revision':None,'record':root},'neighbors':[],'links':[],'outcome':'complete'}
        elif name=='media_record':
            kind=args['id'].removeprefix('m-');data={'kb':'fixture','result':self.data[kind]}
        else:return self.send_error(400)
        self.send_json({'id':'fixture-call','reply':{'structuredContent':{'result':data}}})


NODE_RUNNER=r"""
const debug=process.argv[1],port=process.argv[2];const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function json(url){return await (await fetch(url)).json()}
const pages=await json(`http://127.0.0.1:${debug}/json`),page=pages.find(x=>x.type==='page'),ws=new WebSocket(page.webSocketDebuggerUrl),pending=new Map();let id=0,requests=[];
await new Promise((ok,no)=>{ws.onopen=ok;ws.onerror=no});ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.method==='Network.requestWillBeSent')requests.push(m.params.request.url);
 if(m.id&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);m.error?p.reject(m.error):p.resolve(m.result)}};
const send=(method,params={})=>new Promise((resolve,reject)=>{const n=++id;pending.set(n,{resolve,reject});ws.send(JSON.stringify({id:n,method,params}))});
const evaljs=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value};
await send('Page.enable');await send('Runtime.enable');await send('Network.enable');await send('Page.navigate',{url:`http://127.0.0.1:${port}/`});
for(let i=0;i<200;i++){if(await evaljs("!!document.querySelector('#source option[value=fixture]')"))break;await wait(50)}
async function open(term,type,title=term){await evaljs(`(()=>{document.querySelector('#term').value=${JSON.stringify(term)};document.querySelector('#media-type').value=${JSON.stringify(type)};document.querySelector('#search').requestSubmit()})()`);
 for(let i=0;i<200;i++){if(await evaljs(`document.querySelector('#reader h2')?.textContent===${JSON.stringify(title)}`))break;await wait(50)}
 await evaljs("document.querySelector('#graph .node')?.dispatchEvent(new MouseEvent('click',{bubbles:true}))");
 for(let i=0;i<200;i++){if(await evaljs("document.querySelector('#relationships')?.textContent.includes('Depth 2')"))break;await wait(50)}
}
await open('Bridge scan','image');await evaljs("new Promise(ok=>{const i=document.querySelector('.media-image');if(i?.complete&&i.naturalWidth)ok(true);else if(i)i.onload=()=>ok(true);else ok(false)})");
const image=await evaljs("({width:document.querySelector('.media-image')?.naturalWidth,figure:document.querySelector('#reader')?.textContent.includes('Bridge elevation'),license:document.querySelector('#reader')?.textContent.includes('CC BY-SA 4.0')})");
await open('Field recording','audio');await evaljs("new Promise(ok=>{const a=document.querySelector('audio');if(a?.readyState>=2)ok(true);else if(a)a.oncanplay=()=>ok(true);else ok(false)})");
const audio=await evaljs("(()=>{const a=document.querySelector('audio'),b=[...document.querySelectorAll('.media-segment')].find(x=>x.textContent.includes('Valve opens'));b?.click();return new Promise(ok=>setTimeout(()=>ok({duration:a?.duration,time:a?.currentTime,transcript:document.querySelector('#reader')?.textContent.includes('Water begins to flow')}),100))})()");
await open('Demo','video','Test clip');const filtered=await evaljs("document.querySelectorAll('#results .row').length");
if(filtered!==1)throw Error('media type filter returned '+filtered+' rows for one video fixture');
await evaljs("document.querySelector('#graph .node')?.dispatchEvent(new MouseEvent('click',{bubbles:true}))");
await evaljs("new Promise(ok=>{const a=document.querySelector('video');if(a?.readyState>=2)ok(true);else if(a)a.oncanplay=()=>ok(true);else ok(false)})");
const video=await evaljs("(()=>{const a=document.querySelector('video'),b=[...document.querySelectorAll('.media-segment')].find(x=>x.textContent.includes('Clip starts'));b?.click();return new Promise(ok=>setTimeout(()=>ok({duration:a?.duration,time:a?.currentTime}),100))})()");
await open('Drawing PDF','document');const pdf=await evaljs("({src:document.querySelector('.media-pdf')?.getAttribute('src'),page2:[...document.querySelectorAll('.media-pages button')].some(b=>b.textContent.includes('PDF page 2'))})");
const external=requests.filter(u=>!u.startsWith('http://127.0.0.1:')&&!u.startsWith('data:'));
if(!image.width||!image.figure||!image.license||!(audio.duration>=.9)||!(audio.time>=.2)||!audio.transcript||!(video.duration>=.5)||!(video.time>=.1)||filtered!==1||!pdf.src?.endsWith('#page=2')||!pdf.page2||!requests.some(u=>u.includes('/media?kb=fixture&id=m-pdf'))||external.length)
 throw Error(JSON.stringify({image,audio,video,pdf,external}));
console.log(JSON.stringify({image,audio,video,pdf,external_requests:external.length,media_requests:requests.filter(u=>u.includes('/media?')).length}));ws.close();
"""


def browser_executable():
    configured=os.getenv('CHROMIUM')
    if configured:return configured
    candidates=sorted(Path.home().glob('.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell'))
    if candidates:return str(candidates[-1])
    for name in ('chromium','chromium-browser','google-chrome','chrome-headless-shell'):
        found=shutil.which(name)
        if found:return found
    return None


def main():
    chromium=browser_executable()
    node=shutil.which('node');ffmpeg=shutil.which('ffmpeg')
    if not chromium or not Path(chromium).exists() or not node or not ffmpeg:raise SystemExit('Existing Chromium, Node.js and ffmpeg runtimes are required; this script installs nothing.')
    with tempfile.TemporaryDirectory(prefix='media-ui-fixture-') as tmp:
        root=Path(tmp);media=root/'media';media.mkdir()
        (media/'image.png').write_bytes(png_fixture());(media/'drawing.pdf').write_bytes(pdf_fixture());wav_fixture(media/'audio.wav')
        subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=red:s=64x64:d=1:r=5',
          '-an','-c:v','libvpx-vp9','-deadline','realtime','-cpu-used','8','-y',str(media/'video.webm')],check=True)
        Handler.root=media;Handler.data=media_records(media)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);port=server.server_address[1];Thread(target=server.serve_forever,daemon=True).start()
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));debug=sock.getsockname()[1]
        profile=root/'profile'
        browser=subprocess.Popen([chromium,'--headless=new','--no-sandbox','--disable-dev-shm-usage','--remote-allow-origins=*',
          f'--remote-debugging-port={debug}',f'--user-data-dir={profile}','about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                try:
                    with urlopen(f'http://127.0.0.1:{debug}/json/version',timeout=1):break
                except Exception:sleep(.05)
            run=subprocess.run([node,'-e',NODE_RUNNER,str(debug),str(port)],text=True,capture_output=True,timeout=90,check=False)
            if run.returncode:raise RuntimeError(run.stderr.strip() or run.stdout.strip())
            print(run.stdout.strip())
        finally:
            browser.terminate();browser.wait(timeout=10);server.shutdown()


if __name__=='__main__':main()

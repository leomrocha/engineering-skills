import json, re, sqlite3, subprocess, sys
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import REPO, SOURCE_DIR, WORK_DIR, MAP_DIR, index_entry
REPO=str(REPO); SRC=str(SOURCE_DIR); S=str(WORK_DIR); M=str(MAP_DIR)
_os.makedirs(M, exist_ok=True)
DB=sys.argv[1]
reg=open(SRC+'/REGISTER.md').read()
rows=re.findall(r'^\| (S\d{3}) \| `([^`]+)`', reg, re.M)
con=sqlite3.connect(DB)
def cut(path, fmt=None, heading=None):
    cmd=['python3','-B',REPO+'/kb/passages.py','cut',path]
    if fmt: cmd+=['--format',fmt]
    if heading: cmd+=['--heading',heading]
    out=subprocess.run(cmd,capture_output=True,text=True)
    if out.returncode: return None
    d=json.loads(out.stdout); return d['spans'] if isinstance(d,dict) else d
PDF_OPTS=[]
txts={'S024':'ontology101','S025':'methontology-1997','S026':'gruninger-fox-1995','S030':'bfo2-reference'}
heads=[None,r'^(\d+(\.\d+)*)\.?\s+[A-Z]',r'^[A-Z][A-Z ]{3,}$',r'^(\d+(\.\d+)*)\s',r'^(Step \d|\d+(\.\d+)*\.?\s+[A-Z])']
result={}
for sid,f in rows:
    ps=con.execute("select passage_id,locator,ordinal,span_sha256 from source_passage where passage_id like ?",(f'psg:{sid}:%',)).fetchall()
    bysha={}
    for p in ps:
        if p[3]: bysha.setdefault(p[3],[]).append(p)
    cands=[]
    if sid in txts:
        for suf in ['.txt','.layout.txt','.ocr.txt']:
            pth=f'{S}/txt/{txts[sid]}{suf}'
            import os
            if not os.path.exists(pth): continue
            for h in heads: cands.append((pth,'text',h))
    else:
        cands.append((SRC+'/'+f,None,None))
    best=None
    for pth,fmt,h in cands:
        spans=cut(pth,fmt,h)
        if not spans: continue
        hit=sum(1 for s in spans if s['span_sha256'] in bysha)
        if best is None or hit>best[0]: best=(hit,pth,fmt,h,spans)
    if not best: print(sid,'no cut'); continue
    hit,pth,fmt,h,spans=best
    m={}
    used=set()
    for s in spans:
        c=[p for p in bysha.get(s['span_sha256'],[]) if p[0] not in used]
        if not c:
            c=[p for p in ps if p[1]==s['locator'] and p[0] not in used]
        if c:
            c.sort(key=lambda p: abs((p[2] or 0)-s['ordinal']))
            m[s['key']]=c[0][0]; used.add(c[0][0])
    json.dump(m,open(f'{M}/{sid}.json','w'),indent=0)
    result[sid]={**index_entry(pth),'format':fmt,'heading':h,'spans':len(spans),'sha_hits':hit,'mapped':len(m),'passages':len(ps),'with_sha':len([p for p in ps if p[3]])}
    print(sid,result[sid])
json.dump(result,open(f'{M}/_index.json','w'),indent=1)

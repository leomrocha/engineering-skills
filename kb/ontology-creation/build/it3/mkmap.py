import json, sqlite3, subprocess, sys
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import OUT, KB as _KB
DB=_os.environ.get('DB') or str(OUT/'ontology-creation.sqlite3')
KB=str(_KB/'passages.py')
sid, path, fmt = sys.argv[1], sys.argv[2], sys.argv[3]
extra = sys.argv[4:]
cmd=['python3','-B',KB,'cut',path]+(['--format',fmt] if fmt else [])+extra
spans=json.loads(subprocess.check_output(cmd))
if isinstance(spans,dict): spans=spans.get('spans',spans)
con=sqlite3.connect(DB)
rows=con.execute("select passage_id,ordinal,locator,span_sha256 from source_passage where passage_id like ?",(f'psg:{sid}:%',)).fetchall()
bydig={}; 
for r in rows:
    if r[3]: bydig.setdefault(r[3],[]).append(r[0])
byol={(r[1],r[2]):r[0] for r in rows}
byloc={}
for r in rows: byloc.setdefault(r[2],[]).append(r[0])
m={}; used=set(); how={'digest':0,'ordloc':0,'loc':0}
for s in spans:
    pid=None
    c=[p for p in bydig.get(s['span_sha256'],[]) if p not in used]
    if c: pid=c[0]; how['digest']+=1
    elif (s['ordinal'],s['locator']) in byol: pid=byol[(s['ordinal'],s['locator'])]; how['ordloc']+=1
    elif s.get('anchor') and f"psg:{sid}:{s['anchor']}" in {r[0] for r in rows} and f"psg:{sid}:{s['anchor']}" not in used: pid=f"psg:{sid}:{s['anchor']}"; how['loc']+=1
    if not pid and fmt=='text':
        import re as _re
        mm=_re.match(r'\s*(\d+(?:\.\d+)*)\.?\s', s['locator'])
        ids={r[0] for r in rows}
        if mm and f"psg:{sid}:{mm.group(1)}" in ids and f"psg:{sid}:{mm.group(1)}" not in used: pid=f"psg:{sid}:{mm.group(1)}"; how['loc']+=1
    if pid: m[s['key']]=pid; used.add(pid)
print(json.dumps(m,indent=0,ensure_ascii=False))
sys.stderr.write(f"{sid}: spans={len(spans)} db_passages={len(rows)} mapped={len(m)} {how} db_digests={len(bydig)}\n")

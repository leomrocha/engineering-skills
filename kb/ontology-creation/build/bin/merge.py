import json, sqlite3
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import WORK_DIR, OUT
S=str(WORK_DIR)
R=str(OUT)
rec=json.load(open(R+'/records.json'))
fix=json.load(open(S+'/work/fix_it3.json')); new=json.load(open(S+'/work/rec_it3.json'))
wd=json.load(open(S+'/work/withdraw_it3.json'))['forms']+json.load(open(S+'/work/withdraw2_it3.json'))['forms']
summ={p['passage_id']:p for p in json.load(open(S+'/work/extra_summaries.json'))['passages']}
# passages: set summaries
for p in rec['passages']:
    if p['passage_id'] in summ:
        s=summ.pop(p['passage_id'])
        for k,v in s.items():
            if p.get(k) is None: p[k]=v
rec['passages']+=list(summ.values())
gone={(w['meaning_id'],w['written_form'],w['language'],w.get('form_type')) for w in wd}
rec['forms']=[f for f in rec['forms'] if (f['meaning_id'],f['written_form'],f['language'],f['form_type']) not in gone]
# rules: replace same key
rk={(r['rule_id'],r['version']):i for i,r in enumerate(rec['rules'])}
for r in fix['rules']:
    k=(r['rule_id'],r['version'])
    if k in rk: rec['rules'][rk[k]]=r
    else: rec['rules'].append(r)
for src in (fix,new):
    for k in ('entities','meanings','forms','facts','decisions','exclusions'):
        if k in src: rec.setdefault(k,[]).extend(src[k])
seen=set(); 
for k in ('forms',):
    out=[]
    for f in rec[k]:
        key=json.dumps(f,sort_keys=True)
        if key not in seen: seen.add(key); out.append(f)
    rec[k]=out
json.dump({k:rec[k] for k in sorted(rec)},open(S+'/out/records.json','w'),indent=1,ensure_ascii=False,sort_keys=True)
db=sqlite3.connect(S+'/work/build.sqlite3')
occ=[dict(passage_id=p,written_form=w,language=l,start_offset=s,end_offset=e,method=m,meaning_id=mi) for p,w,l,s,e,m,mi in db.execute(
 'SELECT o.passage_id,f.written_form,f.language,o.start_offset,o.end_offset,o.method,o.meaning_id FROM entity_occurrence o JOIN lexical_form f USING(form_id) ORDER BY o.passage_id,o.start_offset,f.written_form')]
json.dump({'occurrences':occ},open(S+'/out/occurrences.json','w'),indent=1,ensure_ascii=False,sort_keys=True)
print({k:len(v) for k,v in rec.items() if isinstance(v,list)}, len(occ))

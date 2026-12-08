import json, re, sqlite3, sys, collections
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import KB, WORK_DIR, MAP_DIR, index_path
sys.path.insert(0,str(KB))
import passages
S=str(WORK_DIR); M=str(MAP_DIR)
DB=sys.argv[1]
con=sqlite3.connect(DB)
idx=json.load(open(M+'/_index.json'))
docs={}  # sid -> document_id via passage section
for sid in idx:
    r=con.execute("""select distinct e.document_id from source_passage p join document_section s on s.section_id=p.section_id
       join document_edition e on e.edition_id=s.edition_id where p.passage_id like ? limit 1""",(f'psg:{sid}:%',)).fetchone()
    docs[sid]=r[0] if r else None
doc2sid={v:k for k,v in docs.items()}
# candidates from DB
cand=collections.defaultdict(lambda: dict(rows=[],noise=set(),count=0,docs=set()))
for d,n,lang,meth,occ,pid,noi in con.execute("select document_id,normalized,language,method,occurrences,passage_id,noise from term_candidate"):
    c=cand[n]; c['rows'].append((d,meth,occ,pid,noi)); c['noise'].add(noi); c['count']+=occ; c['docs'].add(d)
# texts for capitalisation
texts={}
for sid,i in idx.items():
    t,_=passages.spans(index_path(i),i['format'],i['heading']); texts[sid]=t
agg={a['term']:a for a in json.load(open(S+'/work/agg.json'))}
def capratio(term, sids):
    pat=re.compile(r'(?<![A-Za-z0-9])'+r'\s+'.join(re.escape(w) for w in term.split())+r'(?![A-Za-z0-9])', re.I)
    tot=cap=0
    for sid in sids:
        for m in pat.finditer(texts.get(sid,'')):
            tot+=1; ws=m.group().split()
            if all(w[0].isupper() for w in ws): cap+=1
            if tot>200: break
    return (cap/tot if tot else 0), tot
json.dump({'docs':docs}, open(S+'/work/docs.json','w'))
out={}
for n,c in cand.items():
    sids=[doc2sid.get(d) for d in c['docs'] if doc2sid.get(d)]
    cr,tot=capratio(n,sids)
    a=agg.get(n,{})
    out[n]=dict(count=c['count'],docs=len(c['docs']),sids=sids,noise=sorted(map(str,c['noise'])),methods=sorted({r[1] for r in c['rows']}),cap=round(cr,2),hits=tot,spans=a.get('spans',0),passage=next((r[3] for r in c['rows'] if r[3]),None))
json.dump(out,open(S+'/work/cand.json','w'))
print(len(out))

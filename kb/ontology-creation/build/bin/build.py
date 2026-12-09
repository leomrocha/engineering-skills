import json, re, sqlite3, sys, collections, hashlib
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import KB, WORK_DIR, MAP_DIR, index_path, connect
sys.path.insert(0,str(KB)); sys.path.insert(0,_os.path.dirname(_os.path.abspath(__file__)))
import passages
from spec import NEW, SYN, OUT_OF_SCOPE, SWAP, EXTRA_FACTS
S=str(WORK_DIR); M=str(MAP_DIR)
DB=sys.argv[1]
con=connect(DB)
idx=json.load(open(M+'/_index.json'))
C=json.load(open(S+'/work/cand.json'))
inh=json.load(open(S+'/work/inhead.json'))
FD=json.load(open(S+'/work/forms.json')); FORMS=FD['forms']
SPEC_LINK={f'S{n:03d}':f'oc:spec-S{n:03d}' for n in range(1,24)}
DESC={'S029':'oc:BfoOntology','S030':'oc:BfoGuide','S031':'oc:IaoOntology','S039':'oc:JenaInference','S024':'oc:Ontology101Method','S028':'oc:OboFoundryPrinciples'}
spancache={}
def spans_of(sid):
    if sid not in spancache:
        i=idx[sid]; t,sp=passages.spans(index_path(i),i['format'],i['heading']); spancache[sid]=(t,sp,json.load(open(f'{M}/{sid}.json')))
    return spancache[sid]
def pick_passage(sid, forms):
    t,sp,mp=spans_of(sid)
    best=None
    for s in sp:
        pid=mp.get(s['key'])
        if not pid: continue
        body=t[s['start']:s['end']]
        words=len(body.split())-len(s['locator'].split())
        if words<25: continue
        n=sum(len(re.findall(r'(?<![A-Za-z0-9])'+r'\s+'.join(map(re.escape,f.split()))+r'(?![A-Za-z0-9])',body,re.I)) for f in forms)
        if not n: continue
        inloc=any(f.lower() in s['locator'].lower() for f in forms)
        key=(inloc, n)
        if best is None or key>best[0]: best=(key,pid)
    return best[1] if best else None
OVR={'oc:ConcreteSyntax':'psg:S002:1.9','oc:TransitiveClosure':'psg:S013:8.6.6','oc:LexicalLabel':'psg:S013:5.1','oc:SkosXl':'psg:S013:L4945','oc:VocabularyEncodingScheme':'psg:S023:VocabularyEncodingScheme','oc:SyntaxEncodingScheme':'psg:S023:DCMI-Metadata-Terms','oc:RuleReasoner':'psg:S039:RULEconfiguration','oc:TextualDefinition':'psg:S028:P6','oc:GraphPattern':'psg:S018:5','oc:ActiveGraph':'psg:S018:13.3','oc:CorrespondenceTheorem':'psg:S011:7.2','oc:QueryForm':'psg:S018:16'}
rec=dict(entities=[],meanings=[],forms=[],facts=[],decisions=[],exclusions=[])
newforms={}
missing=[]
for eid,dom,sid,typ,canon,extra,dfn,rel in NEW:
    fs=[canon]+[f for f,_ in extra]
    fs2=fs+[f+'s' for f in fs]+[f[:-1]+'ies' for f in fs if f.endswith('y')]
    pid=OVR.get(eid) or pick_passage(sid,fs2)
    if not pid:
        for alt in sorted(set(sum([(C.get(f) or C.get(f+'s') or {}).get('sids',[]) for f in fs],[]))):
            pid=pick_passage(alt,fs2)
            if pid: print('alt source',eid,alt,file=sys.stderr); break
    if not pid: missing.append(eid); continue
    mid='mng:'+eid.replace(':','.',1)
    psid=pid.split(':')[1]
    rec['entities'].append(dict(entity_id=eid,kind='individual'))
    rec['meanings'].append(dict(meaning_id=mid,entity_id=eid,domain_id=dom,definition=dfn,authority='domain_passage',passage_id=pid))
    rec['forms'].append(dict(meaning_id=mid,written_form=canon,language='en',form_type='canonical',passage_id=pid))
    newforms[canon]=mid
    for f,ft in extra:
        rec['forms'].append(dict(meaning_id=mid,written_form=f,language='en',form_type=ft,passage_id=pid)); newforms[f]=mid
    for tr in [(eid,'rdf:type',typ),(eid,'rdf:type','owl:NamedIndividual')]+([(eid,'oc:definedBy',SPEC_LINK[psid])] if psid in SPEC_LINK else [(eid,'oc:describedIn',DESC[psid])])+([(eid,)+rel] if rel else []):
        rec['facts'].append(dict(triple=list(tr),object_kind='entity',passage_id=pid))
# meanings of existing entities
def meaning_of(eid):
    r=con.execute("select meaning_id, passage_id from current_meaning where entity_id=? order by meaning_id limit 1",(eid,)).fetchone()
    return r
for f,eid,ft in SYN:
    r=meaning_of(eid)
    if not r: missing.append(eid); continue
    pid=r[1]
    rec['forms'].append(dict(meaning_id=r[0],written_form=f,language='en',form_type=ft,passage_id=pid)); newforms[f]=r[0]
LSR=[m for m in rec['meanings'] if m['entity_id']=='oc:vartrans-LexicoSemanticRelation'][0]
for sub in ('oc:vartrans-LexicalRelation','oc:vartrans-SenseRelation'):
    rec['facts'].append(dict(triple=[sub,'oc:specializes','oc:vartrans-LexicoSemanticRelation'],object_kind='entity',passage_id=LSR['passage_id']))
rec['forms'].append(dict(meaning_id=LSR['meaning_id'],written_form='vartrans:LexicoSemanticRelation',language='zxx',form_type='variant',passage_id=LSR['passage_id']))
QF=[m for m in rec['meanings'] if m['entity_id']=='oc:QueryForm'][0]
wd=[]
for eid,plural,singular in SWAP:
    r=meaning_of(eid)
    rec['forms'].append(dict(meaning_id=r[0],written_form=singular,language='en',form_type='canonical',passage_id=r[1]))
    t='synonym' if eid=='oc:ShaclProcessor' else 'inflection'
    rec['forms'].append(dict(meaning_id=r[0],written_form=plural,language='en',form_type=t,passage_id=r[1]))
    wd.append(dict(meaning_id=r[0],written_form=plural,language='en',form_type='canonical'))
    newforms[singular]=r[0]
for tr in EXTRA_FACTS:
    kind='literal' if tr[1]=='oc:prefixedName' else 'entity'
    pid=QF['passage_id'] if tr[2]=='oc:QueryForm' else (LSR['passage_id'] if tr[0]=='oc:vartrans-LexicoSemanticRelation' else meaning_of(tr[0])[1])
    rec['facts'].append(dict(triple=list(tr),object_kind=kind,passage_id=pid))
json.dump(dict(reason='Iteration 3: a plural or generic canonical form is replaced by the singular term; the old string stays as an inflection or synonym.',forms=wd),open(S+'/work/withdraw2_it3.json','w'),indent=0)
print('missing',missing,file=sys.stderr)
# classification
exec(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),'classify_rules.py')).read())
json.dump(rec,open(S+'/work/rec_it3.json','w'),indent=0,ensure_ascii=False)
print({k:len(v) for k,v in rec.items()})

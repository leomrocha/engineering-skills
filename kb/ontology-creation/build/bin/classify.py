import json, re, sys, collections
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import WORK_DIR
S=str(WORK_DIR)
C=json.load(open(S+'/work/cand.json'))
KEEP=set(json.load(open(S+'/work/keep.json'))) if len(sys.argv)<2 or True else set()
try: MANUAL=json.load(open(S+'/work/manual.json'))
except FileNotFoundError: MANUAL={}
R={
 'url':'URL part.',
 'ident':'Part of an identifier: a prefixed name, a URL or a path.',
 'prefix':'Part of a prefix declaration of an example query or document; the KB records namespaces in the table namespace.',
 'meta':'Label of document metadata, of a media type registration field or of a section heading.',
 'phrase':'Phrase of the source text: a word sequence with no fixed meaning.',
 'name':'Name of a person, an organization, a document or a product; the KB cites sources through its source register.',
 'example':'Fragment of an example of the source; no term of the KB subject.',
 'syntax':'Token of a grammar production or a functional-syntax example; the KB records the construct, not the token.',
}
META=set('recommendation recommendations edition editions working group draft drafts editor editors editorial w3c january february march april may june july august september october november december errata erratum changelog log changes change status acknowledgements acknowledgments acknowledgement normative non-normative informative version versions latest previous published publication note notes bug fixes fix comments copyright member submission submitted candidate proposed obsoletes obsoleted supersedes superseded index main toc contents abstract appendix references reference url uri doc document documents document\'s last call history dated'.split())
DISC=set('example examples following shows show shown illustrates illustrate illustrated consider considered section sections table tables figure figures see below above here thus therefore hence e.g i.e et al etc please note notes namely refer refers referred described describes describe discussion discussed defined define defines definitions definition introduced introduction introduce presented presents summary summarizes summarize summarized listed lists list called gives give given provides provide provided uses used use using means mean whose whether how why way ways case cases order respectively instead additional additionally further furthermore particular particularly usually typically often always never simply just like e.g.'.split())
FUNC=set('the this that these those is are was were be been being can could may might must should shall will would do does did has have had it its they them their we our you your he she his her not no nor so such than then there here which who whom what when where while if also more most only same some any all both each every either neither other another many much few several very'.split())
INNER=set('of and in to for with by on or as at from into via about against between over under'.split())
GRAMMAR=re.compile(r'(axiomannotations|expression|propertyexpression|objectpropertyexpression|datapropertyexpression|ope|dpe|ce|iri\b)')
FD=json.load(open(S+'/work/forms.json')); FORMS=FD['forms']
TITLEW=[set(re.findall(r'[a-z][a-z0-9-]*',t.lower())) for t in FD['titles']]
def sing(w):
    if w.endswith('ies') and len(w)>4: return [w[:-3]+'y']
    if w.endswith('sses'): return [w[:-2]]
    if w.endswith('es') and len(w)>3: return [w[:-2],w[:-1]]
    if w.endswith('s') and not w.endswith('ss') and len(w)>3: return [w[:-1]]
    return []
def base(n):
    ws=n.split(); out=[]
    for b in sing(ws[-1]): out.append(' '.join(ws[:-1]+[b]))
    if len(ws)>1:
        for b in sing(ws[0]): out.append(' '.join([b]+ws[1:]))
    vs=[n]+out
    more=[]
    for v in vs:
        if '-' in v: more+= [v.replace('-',''), v.replace('-',' ')]
        if ' ' in v: more+= [v.replace(' ','-'), v.replace(' ','')]
    return [(x,'inflection') for x in out]+[(x,'variant') for x in more if x!=n]
INFL={}
for n in C:
    for b,t in base(n):
        if b in FORMS and b!=n: INFL[n]=(b,t); break
SYN=set('ope dpe ce dr dt lt ap axiomannotations objectpropertyexpression datapropertyexpression classexpression namedindividual objectproperty dataproperty annotationproperty subclassof equivalentclasses disjointclasses objectintersectionof objectunionof objectsomevaluesfrom objectallvaluesfrom datasomevaluesfrom dataallvaluesfrom declaration annotationassertion classassertion objectpropertyassertion datapropertyassertion iri foo bar baz'.split())
def cls(n,c):
    if n in KEEP: return ('keep',None)
    if n in MANUAL: return tuple(MANUAL[n])
    if n in INFL: return ('form', INFL[n])
    if c['noise'] and 'None' not in c['noise']:
        return ('not_a_term', R['url'] if 'url' in c['noise'] else R['ident'])
    ws=n.split()
    if ws[0]=='prefix' or ws[-1]=='prefix': return ('not_a_term',R['prefix'])
    if any(w in META for w in ws): return ('not_a_term',R['meta'])
    if ws[0]=='person' or ws[0] in ('creator','contributor','author'): return ('not_a_term',R['name'])
    if any(w in SYN for w in ws): return ('not_a_term',R['syntax'])
    if len(ws)>=2 and any(set(ws)<=tw for tw in TITLEW) and not n in FORMS: return ('not_a_term','Words of the title of a source document; the KB cites sources through its source register.')
    if any(w in DISC for w in ws) or any(w in FUNC for w in ws): return ('not_a_term',R['phrase'])
    if c['cap']>=0.9 and c['hits']>=2 and len(ws)>=2: return ('review_name',None)
    return (None,None)
res={}
for n,c in C.items(): res[n]=cls(n,c)
# fragment rule over the not-yet-decided
undec=[n for n,(d,_) in res.items() if d is None]
allc=set(C)
longer=collections.defaultdict(list)
for n in C:
    ws=n.split()
    for i in range(len(ws)):
        for j in range(i+1,len(ws)+1):
            if j-i<len(ws): longer[' '.join(ws[i:j])].append(n)
for n in undec:
    ls=[l for l in longer.get(n,[]) if C[l]['count']*1.25>=C[n]['count'] and res[l][0]!='not_a_term' or (l in KEEP and C[l]['count']*1.25>=C[n]['count'])]
    if ls:
        l=max(ls,key=lambda x:(C[x]['count'],-len(x)))
        res[n]=('not_a_term',f'Fragment of the longer candidate "{l}".')
json.dump(res,open(S+'/work/res.json','w'))
cnt=collections.Counter((d, r if d=='not_a_term' and not r.startswith('Fragment') else (d if d!='not_a_term' else 'Fragment')) if d!='form' else ('form',r[1]) for d,r in res.values())
for k,v in cnt.most_common(): print(v,k)
q=[n for n,(d,_) in res.items() if d in (None,'review_name')]
q.sort(key=lambda n:(-C[n]['spans'],-C[n]['count']))
open(S+'/work/queue.txt','w').write('\n'.join(f"{C[n]['spans']}\t{C[n]['count']}\t{C[n]['docs']}\t{res[n][0]}\t{C[n]['cap']}\t{n}\t{','.join(C[n]['sids'])}" for n in q))
print(len(q), sum(1 for n in q if C[n]['spans']>=5 or C[n]['count']>=10))

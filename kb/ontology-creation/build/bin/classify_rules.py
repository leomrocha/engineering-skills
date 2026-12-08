R={
 'url':'URL part.',
 'ident':'Part of an identifier: a prefixed name, a URL or a path.',
 'prefix':'Part of a prefix declaration of an example; the KB records namespaces in the table namespace.',
 'meta':'Label of document metadata, of a media type registration field or of a section heading.',
 'phrase':'Phrase of the source text: a word sequence with no fixed meaning.',
 'heading':'Words of a section heading of the source; the KB records the subject of the section, not the heading words.',
 'name':'Name of a person, an organization, a document or a product; the KB cites sources through its source register.',
 'syntax':'Token of a grammar production or of a functional-syntax example; the KB records the construct, not the token.',
 'title':'Words of the title of a source document; the KB cites sources through its source register.',
 'tail':'Statistical word sequence below the review threshold (fewer than 5 spans and fewer than 10 occurrences, in no section heading) and without definition markup in the source; no term of the KB subject was found in it.',
}
EXCL_RE=re.compile(r'\b(bio\w*|medic\w*|clinic\w*|patient\w*|disease\w*|genes?|genom\w*|protein\w*|cells?|cellular|anatom\w*|organism\w*|drug\w*|health\w*|hospital\w*|blood|body|bodies|surg\w*|diagnos\w*|symptom\w*|tissue\w*|organs?|pubmed|pharma\w*|nurs\w*|therap\w*|cancer|tumou?r\w*|heart|lungs?|kidneys?|liver|brain|neuro\w*|immun\w*|vaccin\w*|infect\w*|virus\w*|bacteri\w*|molecul\w*|enzyme\w*|dna|rna|mouse|mice|human|humans|investigation\w*|assay\w*|specimen\w*|epidem\w*|pathol\w*|phenotyp\w*|physician\w*|doctors?|illness\w*|injur\w*|pregnan\w*|born|birth|age|height|weight|lab-technician\w*|ncbi'
 r'|wines?|winery|wineries|grapes?|vineyard\w*|griffin|peter|meg|megan|stewie|lois|painter|peintre|goblin|crime|cities|city|bus|zip|social security|budget\S*|journal article|scientific journal|courts?|john|johns|mary|alice|bob|cats?|dogs?|pizza\w*|cars?|father|mother|parents?|wife|husband|married|marriage|spouse|sister|brother|son|daughter|employees?|salary|salaries|professor\w*|students?|teachers?|sugar|flavor|dessert|family guy|youngchild|beat process|heartbeat)\b')
PERSON_TOK=set('alan ruttenberg barry smith bill baumgartner lawrence hunter melanie courtot boris motik bijan parsia bjoern peters ian horrocks jie zheng mathias brochhausen werner ceusters patel-schneider dan brickley ivan herman jeremy carroll markus lanthaler berners-lee pierre grenon maureen donnelly thomas bittner michel dumontier andy seaborne david wood graham klyne sandro hawke uli sattler chris mungall larry hunter achille varzi cornelius rosse ingvar johansson jennifer fostel albert goldfain antony galton fabian neuhaus janna hastings ludger jansen riichiro mizoguchi roberto casati kevin mulligan stefan schulz justin whorton gregg kellogg richard cyganiak michael schneider jonathan rees antoine zimmermann carsten lutz diego calvanese bernardo cuenca grau markus kr ruben taelman tim mejino poveda-villal'.split())
def sing(w):
    if w.endswith('ies') and len(w)>4: return [w[:-3]+'y']
    if w.endswith('sses'): return [w[:-2]]
    if w.endswith('es') and len(w)>3: return [w[:-2],w[:-1]]
    if w.endswith('s') and not w.endswith('ss') and len(w)>3: return [w[:-1]]
    return []
def bases(n):
    ws=n.split(); out=[]
    for b in sing(ws[-1]): out.append((' '.join(ws[:-1]+[b]),'inflection'))
    if len(ws)>1:
        for b in sing(ws[0]): out.append((' '.join([b]+ws[1:]),'inflection'))
    more=[]
    for v,_ in [(n,None)]+out:
        if '-' in v: more+=[v.replace('-',''),v.replace('-',' ')]
        if ' ' in v: more+=[v.replace(' ','-'),v.replace(' ','')]
    return out+[(x,'variant') for x in more if x!=n]
ALLF=dict(FORMS)
for f,mid in newforms.items(): ALLF.setdefault(f.lower(),[]).append([mid,None,'new',None])
META=set("recommendation recommendations edition editions editor editors editorial w3c january february march april june july august september october november december errata erratum changelog log changes status acknowledgements acknowledgments normative non-normative informative version versions latest previous published publication note notes bug fixes copyright member submission submitted candidate proposed obsoletes supersedes index toc contents appendix references url doc document documents history dated".split())
DISC=set("example examples following shows show shown illustrates illustrate illustrated consider considered section sections table tables figure figures see below above here thus therefore hence e.g i.e et al etc please namely refer refers referred described describes describe discussion discussed defined define defines definitions introduced introduction introduce presented presents summary summarizes summarize summarized listed lists list called gives give given provides provide provided uses used use using means mean whose whether how why way ways case cases order respectively instead additional additionally further furthermore particular particularly usually typically often always never simply just like".split())
FUNC=set("the this that these those is are was were be been being can could may might must should shall will would do does did has have had it its they them their we our you your he she his her not no nor so such than then there here which who whom what when where while if also more most only same some any all both each every either neither other another many much few several very".split())
SYN_T=set('ope dpe ce dr dt lt ap axiomannotations objectpropertyexpression datapropertyexpression classexpression namedindividual objectproperty dataproperty annotationproperty subclassof equivalentclasses disjointclasses objectintersectionof objectunionof objectsomevaluesfrom objectallvaluesfrom datasomevaluesfrom dataallvaluesfrom declaration annotationassertion classassertion objectpropertyassertion datapropertyassertion iri foo bar baz'.split())
TITLEW=[set(re.findall(r'[a-z][a-z0-9-]*',t.lower())) for t in FD['titles']]
stats=collections.Counter()
dec={}
for n,c in C.items():
    if n in ALLF: stats['known form']+=1; continue
    if EXCL_RE.search(n):
        rec['exclusions'].append(dict(term_sha256=hashlib.sha256(n.encode()).hexdigest(),decision='out_of_scope',
            reason='Example of another subject, or citation of a publication of another field; the KB keeps the digest only.'))
        stats['exclusion']+=1; continue
    if n in OUT_OF_SCOPE: dec[n]=('out_of_scope',OUT_OF_SCOPE[n]); continue
    if c['noise'] and 'None' not in c['noise']:
        dec[n]=('not_a_term',R['url'] if 'url' in c['noise'] else R['ident']); continue
    hit=None
    for b,t in bases(n):
        if b in ALLF: hit=(b,t); break
    if hit:
        mids={m[0] for m in ALLF[hit[0]]}
        for mid in sorted(mids):
            mp=con.execute('select passage_id from meaning where meaning_id=?',(mid,)).fetchone()
            mp=mp[0] if mp else next((m['passage_id'] for m in rec['meanings'] if m['meaning_id']==mid),None)
            rec['forms'].append(dict(meaning_id=mid,written_form=n,language='en',form_type=hit[1],passage_id=mp))
        stats['form '+hit[1]]+=1; continue
    ws=n.split()
    if ws[0]=='prefix' or ws[-1]=='prefix': dec[n]=('not_a_term',R['prefix'])
    elif any(w in META for w in ws): dec[n]=('not_a_term',R['meta'])
    elif ws[0] in ('person','creator','contributor','editor') or (len(ws)>=2 and sum(w in PERSON_TOK for w in ws)>=1 and c['cap']>=0.8): dec[n]=('not_a_term',R['name'])
    elif any(w in SYN_T for w in ws) or re.search(r'\b[a-z]{1,3}\d\b',n): dec[n]=('not_a_term',R['syntax'])
    elif len(ws)>=2 and any(set(ws)<=tw for tw in TITLEW): dec[n]=('not_a_term',R['title'])
    elif any(w in DISC for w in ws) or any(w in FUNC for w in ws): dec[n]=('not_a_term',R['phrase'])
    elif c['cap']>=0.9 and c['hits']>=2 and len(ws)>=2: dec[n]=('not_a_term',R['name'])
# fragment rule
longer=collections.defaultdict(list)
for n in C:
    ws=n.split()
    for i in range(len(ws)):
        for j in range(i+1,len(ws)+1):
            if j-i<len(ws): longer[' '.join(ws[i:j])].append(n)
for n,c in C.items():
    if n in dec or n in ALLF or EXCL_RE.search(n) or any(f['written_form']==n for f in []): continue
    if n in {f['written_form'] for f in rec['forms']}: continue
    ls=[l for l in longer.get(n,[]) if C[l]['count']*1.25>=c['count'] and not EXCL_RE.search(l)]
    if ls:
        l=max(ls,key=lambda x:(C[x]['count'],-len(x)))
        dec[n]=('not_a_term',f'Fragment of the longer word sequence "{l}".')
formset={f['written_form'] for f in rec['forms']}
for n,c in C.items():
    if n in dec or n in ALLF or n in formset or EXCL_RE.search(n): continue
    tierA=c['spans']>=5 or c['count']>=10 or inh.get(n)
    if tierA: dec[n]=('not_a_term',R['heading'] if inh.get(n) else R['phrase'])
    else: dec[n]=('not_a_term',R['tail'])
for n,(d,r) in dec.items():
    rec['decisions'].append(dict(written_form=n,language='en',decision=d,reason=r))
    stats[(d,r[:40])]+=1
for k,v in stats.most_common(): print(v,k,file=sys.stderr)

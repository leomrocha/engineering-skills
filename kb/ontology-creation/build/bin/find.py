import json,subprocess,concurrent.futures as cf,sys
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from paths import KB, WORK_DIR, MAP_DIR, AS_OF, index_path
S=str(WORK_DIR); M=str(MAP_DIR)
idx=json.load(open(M+'/_index.json'))
DOM=dict(S001='rdf',S002='rdf',S003='rdf',S004='rdf',S005='rdf',S006='owl',S007='owl',S008='owl',S009='owl',S010='owl',S011='owl',S012='owl',S013='skos',S014='skos',S015='ontolex',S016='shacl',S017='shacl',S018='sparql',S019='sparql',S020='rules',S021='prov',S022='dcat',S023='dcmi',S024='ont101',S025='oe-methodology',S026='gruninger-fox',S027='lot',S028='obo',S029='bfo',S030='bfo',S031='iao',S032='oe-tooling',S033='oe-tooling',S034='oe-tooling',S035='oops',S036='oe-tooling',S037='oe-tooling',S038='oe-tooling',S039='oe-tooling')
rec=json.load(open(S+'/work/rec_it3.json'))
newf={f['written_form'].lower() for f in rec['forms']}|{'motivating scenario requirement','parameter declaration','applicable to','kind of feature','states item'}
def run(sid):
    i=idx[sid]; cmd=['python3','-B',str(KB/'passages.py'),'find',index_path(i),'--db',S+'/work/build.sqlite3','--map',f'{M}/{sid}.json','--domain',DOM[sid],'--as-of',AS_OF]
    if i['format']: cmd+=['--format',i['format']]
    if i['heading']: cmd+=['--heading',i['heading']]
    r=subprocess.run(cmd,capture_output=True,text=True)
    if r.returncode: return sid,[],r.stderr[-300:]
    return sid,[o for o in json.loads(r.stdout)['occurrences'] if o['written_form'].lower() in newf],''
allocc=[]
with cf.ThreadPoolExecutor(8) as ex:
    for sid,occ,err in ex.map(run,sorted(idx)):
        if err: print(sid,err,file=sys.stderr)
        allocc+=occ
json.dump(dict(occurrences=allocc),open(S+'/work/occ_it3.json','w'))
print('occurrences',len(allocc),'unresolved',sum(1 for o in allocc if not o.get('meaning_id')),file=sys.stderr)

"""Verify preserved interchange rows, official edition links and published-case checks."""
from collections import Counter
from pathlib import Path
import argparse, hashlib, json, sqlite3, subprocess, sys
p=argparse.ArgumentParser()
for key in ('package','prior','new','inputs','output'):p.add_argument(key,type=Path)
a=p.parse_args()
def run(db,script,command,request=None):
    q=subprocess.run([sys.executable,'-B',a.package/'kb'/script,'--db',db,command],input=None if request is None else json.dumps(request).encode(),capture_output=True,check=True)
    return q.stdout
def digest(b):return hashlib.sha256(b).hexdigest()
old=set(run(a.prior,'catalog.py','jsonl').splitlines());current=run(a.new,'catalog.py','jsonl')
assert old<=set(current.splitlines())
rs=[json.loads(x) for x in (a.inputs/'resources.jsonl').read_text().splitlines()]
counts=Counter();represented=set()
messages=[{'jsonrpc':'2.0','id':0,'method':'initialize','params':{'protocolVersion':'2025-06-18'}},
          {'jsonrpc':'2.0','method':'notifications/initialized'}]
for i,r in enumerate(rs,1):
    messages.append({'jsonrpc':'2.0','id':i,'method':'tools/call','params':{'name':'source','arguments':{'id':r['id'],'rev':r['rev']}}})
mcp=subprocess.run([sys.executable,'-B',a.package/'kb/resources.py','--db',a.new,'mcp'],
                   input=''.join(json.dumps(m)+'\n' for m in messages).encode(),capture_output=True,check=True)
responses={m['id']:m['result'] for m in map(json.loads,mcp.stdout.splitlines())}
assert len(responses)==len(rs)+1
for i,r in enumerate(rs,1):
    q={'id':r['id'],'rev':r['rev']}
    source=responses[i]['structuredContent']['result']
    if i==1:assert source==json.loads(run(a.new,'resources.py','source',q))
    citation=source['citation']
    expected={'NASA':('https://ntrs.nasa.gov/','https://standards.nasa.gov/','https://discovery.larc.nasa.gov/'),'ESA':('https://archives.esac.esa.int/','https://www.esa.int/'), 'National Institute of Building Sciences (WBDG)':'https://legacy.wbdg.org/', 'EnergyPlus':'https://energyplus.net/', 'ECSS':'https://ecss.nl/', 'FAA':'https://www.faa.gov/', 'FHWA':('https://ops.fhwa.dot.gov/','https://rosap.ntl.bts.gov/'), 'IAEA':'https://www-pub.iaea.org/', 'OSHA':'https://www.osha.gov/', 'U.S. Department of Energy':'https://www.energy.gov/', 'NSPE':'https://www.nspe.org/', 'IETF':'https://www.rfc-editor.org/', 'Wikipedia contributors':'https://en.wikipedia.org/', 'DBpedia':'https://dbpedia.org/'}[citation['issuer']]
    assert source['original_url'].startswith(expected),(q,source['original_url'])
    assert citation['edition_id'] and citation['locator'] and source['indexed_paraphrase'].strip()
    represented.add((citation['edition_id'],citation['locator']))
    counts[citation['issuer']]+=1
with sqlite3.connect(a.new.resolve().as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute('pragma integrity_check').fetchone()==('ok',)
    assert not list(db.execute('pragma foreign_key_check'))
result={'sha256':digest(a.new.read_bytes()),'bytes':a.new.stat().st_size,'canonical_jsonl_sha256':digest(current),'prior_rows_preserved':len(old),'cumulative_rows':len(current.splitlines()),'checked_resource_pins':counts,'distinct_edition_locators':len(represented)}
with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')

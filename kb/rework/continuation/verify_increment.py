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
for r in rs:
    q={'id':r['id'],'rev':r['rev']}
    source=json.loads(run(a.new,'resources.py','source',q))
    citation=source['citation']
    expected={'NASA':'https://ntrs.nasa.gov/','ESA':'https://archives.esac.esa.int/'}[citation['issuer']]
    assert source['original_url'].startswith(expected),(q,source['original_url'])
    assert citation['edition_id'] and citation['locator'] and source['indexed_paraphrase'].strip()
    represented.add((citation['edition_id'],citation['locator']))
    counts[citation['issuer']]+=1
with sqlite3.connect(a.new.resolve().as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute('pragma integrity_check').fetchone()==('ok',)
    assert not list(db.execute('pragma foreign_key_check'))
result={'sha256':digest(a.new.read_bytes()),'bytes':a.new.stat().st_size,'canonical_jsonl_sha256':digest(current),'prior_rows_preserved':len(old),'cumulative_rows':len(current.splitlines()),'checked_resource_pins':counts,'distinct_edition_locators':len(represented)}
with a.output.open('x') as f:json.dump(result,f,indent=2);f.write('\n')

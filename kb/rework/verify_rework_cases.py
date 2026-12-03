"""Run representative engineering decisions and verify every first-migration resource pin.

Usage: python -B verify_rework_cases.py PACKAGE_ROOT COMMON.sqlite3 CASES.jsonl LEDGER.jsonl
"""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import Counter

def read(path):return [json.loads(s) for s in path.read_bytes().splitlines() if s.strip()]
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('root','db','cases','ledger'):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    cli=[sys.executable,'-B',str(args.root.resolve()/'kb/resources.py'),'--db',str(args.db.resolve())]
    def call(op,q):
        p=subprocess.run([*cli,op],input=json.dumps(q).encode(),capture_output=True)
        if p.returncode:raise ValueError(p.stderr.decode())
        return json.loads(p.stdout)
    ledger=read(args.ledger)
    cases=read(args.cases)
    def verify_pin(r):
        q={'id':r['new_resource'],'rev':r['resource_rev']}
        res=call('get',q)
        assert res['source']==r['old_statement_id'] and res['citation']['locator']==r['locator'],q
        assert res['citation']['edition_id']==r['edition_id'] and res['scope']==r['resource_scope'],q
        s=call('discover',dict(term=r['new_resource'],method='exact',edition=r['edition_id'],snapshot='rework-15'))
        assert any(x['id']==q['id'] and x['rev']==q['rev'] for x in s),q
        return q['id']
    def decide(c):
        q=dict(id=c['resource_id'],rev=c['rev'],scope=c['scope'],facts=c['facts'])
        res=call('evaluate',q)
        assert res['outcome']==c['expected'] and not res['provider_execution'],(c['id'],res)
        assert res['source']['locator'] and res['source']['edition_id'] and res['rev']==c['rev']
        if 'expected_calculation' in c:
            for key,v in c['expected_calculation'].items():assert res['calculation'][key]==v, c['id']
        assert call('evaluate',q)==res, c['id']
        return c['id'],res['outcome']
    with ThreadPoolExecutor(max_workers=6) as executors:
        pinned=list(executors.map(verify_pin,ledger))
        checked=dict(executors.map(decide,cases))
    assert len(set(pinned))==len(ledger) and len(checked)==len(cases)
    print(json.dumps(dict(verified_citations=len(pinned),exact_discoveries=len(pinned),repeatable_decisions=len(checked),
               outcomes=dict(Counter(checked.values())),cases=checked),indent=2))
if __name__=='__main__':main()

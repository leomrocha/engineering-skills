"""Read a bounded Appendix C.4 review from stdin and report every pinned question."""
import argparse
import contextlib
import json
from pathlib import Path
import sqlite3
import sys
import os

ROOT=Path(os.environ.get('ENGINEERING_SKILLS_RUNTIME', Path(__file__).resolve().parents[2])).resolve()
sys.path.insert(0,str(ROOT/'kb'))
from resources import query
from resource_store import dbopen,parse_json,verify_common
import settings

def review(db,request):
    if not isinstance(request,dict) or set(request)!={'snapshot','items'} or not isinstance(request['items'],dict):
        raise ValueError('supply snapshot and an items object')
    snapshot=request['snapshot']
    if not isinstance(snapshot,str) or not snapshot.strip():
        raise ValueError('explicit snapshot pin required')
    parent=query(db,'get',dict(id='R-SEH-NTRS-C4-ORDERED',rev=1,snapshot=snapshot))
    reported=request['items']
    if set(reported)-{r['id'] for r in parent['checklist']}:
        raise ValueError('unknown C.4 item ID')
    links={(r['target'],r['rev']) for r in parent['links'] if r['relation']=='uses'}
    rows=[]
    for pos,item in enumerate(parent['checklist'],1):
        key=item['id']
        # The reviewed checklist input identifies the exact child ID and revision.
        matches=[(rid,rev) for rid,rev in links if f'{rid} revision {rev}.' in item['input']]
        if len(matches)!=1:raise ValueError('unresolved checklist link: '+key)
        rid,rev=matches[0]
        pin=dict(id=rid,rev=rev,snapshot=snapshot)
        child=query(db,'get',pin)
        entry=reported.get(key,{})
        if not isinstance(entry,dict):raise ValueError('expected observation object: '+key)
        facts={}
        scope=child['scope']
        evidence=reason=None
        if 'reason' in entry:
            reason=entry['reason']
            if set(entry)!={'reason'} or not isinstance(reason,str) or not reason.strip():raise ValueError('provide only a nonempty skip reason: '+key)
            scope='outside selected project review'
        elif entry:
            facts,evidence=entry.get('facts'),entry.get('evidence')
            if set(entry)!={'facts','evidence'} or not isinstance(facts,dict) or not isinstance(evidence,str) or not evidence.strip():
                raise ValueError('supply facts and evidence reference for '+key)
        result=query(db,'evaluate',dict(pin,scope=scope,facts=facts))
        rows.append(dict(position=pos,item=key,question=child['title'],pin=pin,section=child['citation']['locator'],
                         outcome=result['outcome'],missing=result['missing_facts'],facts=facts,evidence=evidence,skip_reason=reason))
    return dict(snapshot=snapshot,checklist=parent['id'],edition=parent['citation']['revision'],source=parent['details'],items=rows)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,default=settings.path('DATABASE','kb/engineering/engineering.sqlite3'))
    a=p.parse_args()
    try:
        with contextlib.closing(dbopen(a.db)) as db:
            verify_common(db)
            print(json.dumps(review(db,parse_json(sys.stdin.read())),sort_keys=True,ensure_ascii=False))
    except (ValueError,TypeError,sqlite3.Error,KeyError) as exc:sys.exit(str(exc))

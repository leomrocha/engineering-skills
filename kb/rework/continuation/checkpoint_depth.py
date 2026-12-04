"""Report source-edition coverage for original relational cohorts, including both 08 releases."""
import json
import sqlite3
import sys
from pathlib import Path

def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]

def build(root, database):
    original = records(root/'section-ledger.jsonl')
    tested = set()
    for path in (root/'depth').glob('*/cases.jsonl'):
        tested.update((r['resource_id'], r.get('rev',1)) for r in records(path))
    tested.update((r['resource_id'], r.get('rev',1)) for r in records(root/'cases.jsonl'))
    evidence = {}
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as conn:
        for eid, rid, rev in conn.execute('SELECT DISTINCT c.edition_id,r.resource_id,r.revision FROM resource_revision r JOIN citation_path c ON c.statement_id=r.statement_id WHERE EXISTS (SELECT 1 FROM reasoning_comparison q WHERE q.resource_id=r.resource_id AND q.revision=r.revision) OR EXISTS (SELECT 1 FROM resource_calculation q WHERE q.resource_id=r.resource_id AND q.revision=r.revision)'):
            if (rid,rev) in tested:
                evidence.setdefault(eid,set()).add((rid,rev))
    report=[]
    for index in range(1,16):
        cp=f'{index:02d}'
        group=[r for r in original if r['checkpoint'].split('-')[0]==cp]
        by_edition={r['edition_id']:r for r in group}
        editions=[]
        for eid,r in sorted(by_edition.items()):
            checks=sorted(evidence.get(eid,()))
            gap=None
            if r['issuer']=='ISO/IEC/IEEE':
                gap='Public edition and scope available. Paid clause text unavailable.'
            if r['issuer']=='DBpedia':
                gap='Pinned Turtle timed out. Earlier English label and primary-topic relationship retained.'
            if r['issuer']=='UK Government Project Delivery':
                gap='Pinned PDF inaccessible. Official HTML §§7.8 and 8.3 cross-checked.'
            state='partial' if checks else 'reference_only'
            editions.append(dict(edition_id=eid,title=r['source_title'],edition=r['edition'],status=state,tested_resource_pins=checks,access_gap=gap))
        report.append(dict(checkpoint=cp,original_statement_count=len(group),original_with_dedicated_case=sum(bool(r['dedicated_cases']) for r in group),original_without_dedicated_case=sum(not r['dedicated_cases'] for r in group),source_editions=len(editions),fully_encoded=0,partially_encoded=sum(e['status']=='partial' for e in editions),reference_only=sum(e['status']=='reference_only' for e in editions),source_access_blocked=sum(bool(e['access_gap']) for e in editions),editions=editions))
    return report

if __name__=='__main__':
    root=Path(sys.argv[1]); rows=build(root,Path(sys.argv[2]))
    here=root/'continuation'
    (here/'checkpoint-depth.json').write_text(json.dumps(rows,indent=2)+'\n')
    text=['# Coverage by original checkpoint','','A source edition counts as fully encoded only after an end-to-end audit of all in-scope sections. None has that receipt. Partial counts require an encoded comparison or calculation with a matching case. Reference-only means no such test was identified for that edition. The access-gap column overlaps these categories and counts editions with known publication-content or representation restrictions. Missing historical cache bytes alone do not establish a publisher access restriction.','','Original passage counts use the original section ledger. A dedicated case is a recorded original passage test. A later test elsewhere in the edition does not change that count. Checkpoint 08 includes both preserved editions of its checkpoint. Checkpoint 04 has a recovered predecessor artifact and no separately verified relational issuance or new original passages.','','| CP | Source editions | Full | Partial | Reference only | Access gap | Original passages with case | Original passages without case |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        keys=('checkpoint','source_editions','fully_encoded','partially_encoded','reference_only','source_access_blocked','original_with_dedicated_case','original_without_dedicated_case')
        text.append('| '+' | '.join(str(r[k]) for k in keys)+' |')
    (here/'checkpoint-depth.md').write_text('\n'.join(text)+'\n')

"""Trace source lineage for a reviewed group without inferring authority from count."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from resource_store import dbopen,get,verify_common
import settings

def compare(db,pins):
    records=[]
    for pin in pins:
        row=get(db,pin['id'],pin['rev'],pin.get('snapshot'))
        c=row['citation']
        records.append(dict(id=row['id'],record_revision=row['rev'],scope=row['scope'],document=c['document_id'],
                            source_edition=c['edition_id'],issuer=c['issuer'],locator=c['locator'],source_url=c.get('section_access_url',c['url'])))
    docs=sorted({r['document'] for r in records})
    return dict(records=records,distinct_source_documents=len(docs),document_ids=docs,
                independent_origin_count=1 if len(docs)==1 else None,
                interpretation='One document can have several editions or representations. Establish shared lineage or independent origins before interpreting agreement across separate documents.')
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default=settings.path('DATABASE','kb/engineering/engineering.sqlite3'),type=Path)
    args=parser.parse_args()
    with dbopen(args.db) as conn:
        verify_common(conn)
        pins=json.load(sys.stdin)
        if not isinstance(pins,list) or not pins:parser.error('expected a nonempty array of resource pins')
        print(json.dumps(compare(conn,pins),sort_keys=True))

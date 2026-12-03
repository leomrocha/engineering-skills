"""Rebuild section-to-resource coverage and edition registers from a common snapshot."""
import argparse
import json
from pathlib import Path
import sqlite3

def dump(rows,path):
    path.write_text(''.join(json.dumps(dict(r),sort_keys=True,ensure_ascii=False)+'\n' for r in rows))

def report(database,directory):
    directory.mkdir(exist_ok=True,parents=True)
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.row_factory=sqlite3.Row
        dump(db.execute("""SELECT d.issuer,d.title,d.document_id,e.edition_id,e.revision,e.publication_type,
            e.url,a.sha256 AS original_byte_receipt,a.retrieved AS receipt_date,
            count(DISTINCT sec.section_id) AS indexed_sections,count(DISTINCT s.statement_id) AS statements
            FROM source_document d JOIN document_edition e USING(document_id)
            LEFT JOIN acquisition_receipt a USING(edition_id) LEFT JOIN document_section sec USING(edition_id)
            LEFT JOIN source_statement s USING(section_id) GROUP BY e.edition_id ORDER BY d.issuer,d.title,e.revision"""),
            directory/'publication-register.jsonl')
        dump(db.execute("""SELECT d.issuer,d.title,e.revision AS source_revision,e.url,sec.locator,
            sec.section_id,s.statement_id,s.statement_kind,s.limits,r.resource_id,r.revision AS record_revision,
            r.kind,r.goal FROM document_section sec JOIN document_edition e USING(edition_id)
            JOIN source_document d USING(document_id) JOIN source_statement s USING(section_id)
            LEFT JOIN resource_revision r USING(statement_id) ORDER BY d.issuer,d.title,e.revision,
            sec.locator,s.statement_id,r.resource_id,r.revision"""),directory/'section-mapping.jsonl')
        tables=['source_document','document_edition','document_section','source_statement','rule_version',
                'resource_revision','resource_snapshot','resource_link','protocol_step','resource_checklist',
                'checklist_item','reasoning_comparison','resource_calculation']
        stats={name:db.execute('select count(*) from '+name).fetchone()[0] for name in tables}
        stats['resources_by_kind']=dict(db.execute('select kind,count(*) from resource_revision group by kind'))
        (directory/'counts.json').write_text(json.dumps(stats,sort_keys=True,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('database',type=Path)
    p.add_argument('directory',type=Path)
    a=p.parse_args()
    report(a.database,a.directory)

"""Produce an edition-level register and exact per-table counts from a sealed snapshot."""
import hashlib,json,sqlite3,sys
from pathlib import Path
from urllib.parse import quote
db=Path(sys.argv[1]).resolve()
target=Path(__file__).resolve().parent
root=target.parent
sha=hashlib.sha256(db.read_bytes()).hexdigest()
fixture_pins=set()
for f in [root/'cases.jsonl',*(root/'depth').glob('*/cases.jsonl')]:
    for text in f.read_text().splitlines():
        r=json.loads(text)
        if 'resource_id' in r:fixture_pins.add((r['resource_id'],r.get('rev',1)))
def esc(value):return str(value).replace('|','\\|').replace('\n',' ')
with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True) as c:
    c.row_factory=sqlite3.Row
    counts={}
    for t in c.execute('pragma table_list'):
        if t['schema']=='main' and t['type']!='view' and t['name']!='sqlite_schema':
            name=t['name']
            escaped=name.replace('"','""')
            counts[name]=dict(kind=t['type'],rows=c.execute('SELECT count(*) FROM "'+escaped+'"').fetchone()[0])
    (target/'table-counts-0523.json').write_text(json.dumps(dict(sqlite_sha256=sha,tables=counts),indent=2,sort_keys=True)+'\n')
    docs=c.execute('select d.document_id, e.edition_id,d.issuer,d.title,e.revision,e.publication_type,e.url from source_document d join document_edition e using(document_id) order by d.issuer,d.title,e.revision').fetchall()
    assert len(docs)==counts['document_edition']['rows']
    lines=['# Complete source register — Engineering Skills 0.5.23','',f"All {counts['source_document']['rows']} source documents and {len(docs)} pinned editions in SQLite snapshot `{sha}` appear below.",'','A statement is an indexed source claim. The last column counts distinct resource revisions with a comparison, calculation or linked executable rule and a recorded fixture. The count describes the packaged cases; it does not certify a source, project, building or product.','','See [source-use conditions](../../../SOURCE-REGISTER.md), the [edition receipt register](../coverage/publication-register.jsonl), [statement and section locators](../coverage/section-mapping.jsonl), [access gaps by original checkpoint](checkpoint-depth.md) and [counts for every stored table](table-counts-0523.json). Raw publication bodies and third-party images are excluded. Publication dates and archive access dates are recorded independently where known.','','| Publisher | Publication | Edition | Source type | Edition ID | Sections | Statements | Tested executable resource revisions |','|---|---|---|---|---|---:|---:|---:|']
    for row in docs:
        eid=row['edition_id']
        n,s=c.execute('select count(distinct sec.section_id),count(distinct st.statement_id) from document_section sec left join source_statement st using(section_id) where sec.edition_id=?',(eid,)).fetchone()
        pins={tuple(r) for r in c.execute("""select distinct r.resource_id,r.revision from resource_revision r join source_statement st using(statement_id) join document_section sec using(section_id) where sec.edition_id=? and (exists(select 1 from reasoning_comparison x where x.resource_id=r.resource_id and x.revision=r.revision) or exists(select 1 from resource_calculation x where x.resource_id=r.resource_id and x.revision=r.revision) or exists(select 1 from resource_rule x where x.resource_id=r.resource_id and x.revision=r.revision))""",(eid,))}
        url=row['url'].replace('(','%28').replace(')','%29').replace(' ','%20')
        lines.append('| '+' | '.join([esc(row['issuer']),f"[{esc(row['title'])}]({url})",esc(row['revision']),esc(row['publication_type']),eid,str(n),str(s),str(len(pins&fixture_pins))])+' |')
    (target/'complete-source-register-0523.md').write_text('\n'.join(lines)+'\n')
    print(sha,len(docs),len(counts))

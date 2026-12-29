"""Relational repository for reviewed, versioned common resources."""
from contextlib import closing, suppress
from datetime import datetime, date
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

from file_cache import list_total
from resource_model import KINDS, OUTCOMES, valid
from settings import count_limit
from row_write import HISTORY_TABLE, add_time_columns, content_columns, write
sys.path.append(str(Path(__file__).resolve().parents[1]))

ROOT=Path(__file__).resolve().parent
TABLES=('resource_revision','resource_dates','publication_dates','protocol_step','resource_checklist',
        'checklist_item','reasoning_comparison','protocol_branch','resource_detail','resource_link',
        'resource_rule','resource_calculation','calculation_input','step_comparison','resource_snapshot','snapshot_member','snapshot_export_seal','source_representation')
META=('stage','prerequisites','exceptions','stop','output','acceptance')
DATE_FIELDS=('created_at','encoded_at','revised_at','reviewed_at','verified_at','applicable_from','applicable_until')
STRUCT=set('steps checks checklist branches links details dates rule calculation'.split())
RELATIONS=set('verifies depends_on uses produces applies_to contradicts supersedes related_to agrees_with differs_in_scope shares_lineage'.split())
ID_PATTERN=re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:-]{0,180}$')


def require(ok,message):
    if not ok:
        raise ValueError(message)


def parse_json(raw):
    def fields(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:raise ValueError('duplicate JSON field: '+k)
            obj[k]=v
        return obj
    def invalid(value):
        raise ValueError('non-finite JSON value: '+value)
    return json.loads(raw,object_pairs_hook=fields,parse_constant=invalid)


def read_json(path,label):
    """parse_json for the text of a file. Each error of the content names the file by its label."""
    try:
        return parse_json(path.read_text(encoding='utf-8'))
    except UnicodeDecodeError:
        cause=' holds no UTF-8 text'
    except json.JSONDecodeError as error:
        cause=f' holds invalid JSON at line {error.lineno}, column {error.colno}'
    except ValueError as error:
        cause=f': {error}'
    raise ValueError(label+cause)


CANONICAL=json.JSONEncoder(sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))


def canonical(value):
    return CANONICAL.encode(value).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


BASE_TABLES=('source_document','document_edition','document_section','source_statement','acquisition_receipt',
             'statement_relationship','term_alias','rule_version','rule_premise','subject','subject_alias',
             'statement_subject','edition_timing','edition_successor','statement_discipline')
MEDIA_TABLES=('media_reference','media_segment')
DISCOVERY_TABLES=('discovery_source','discovery_record','discovery_fts')
DISCOVERY_COLUMNS={
    'discovery_source':('source_id','edition_id','source_sha256','source_kind','title','metadata_json',
                        'discovery_status','text_status','ocr_status','evidence_json','updated_at'),
    'discovery_record':('discovery_id','source_id','edition_id','source_sha256','kind','source_kind','locator',
                        'page_number','row_locator','language','language_candidate','language_reviewed',
                        'language_declared','language_status','title','source_title','metadata_text','content',
                        'ngram_text','discovery_status','text_status','ocr_status','evidence_json','created_at'),
    'discovery_fts':('title','metadata_text','content','ngram_text','source_id','edition_id'),
}
DISCOVERY_FTS_SHADOWS={f'discovery_fts_{suffix}' for suffix in ('data','idx','docsize','config')}
DISCOVERY_TRIGGERS={'discovery_record_ai','discovery_record_ad','discovery_record_au'}


# Ontology layer (ontology.sql). The resource seal does not cover it.
ONTOLOGY_TABLES=('kb_namespace','src_source_passage','kb_domain','kb_entity','kb_meaning','kb_lexical_form','kb_meaning_form',
                 'src_entity_occurrence','kb_reasoning_run','kb_fact','kb_inference_rule','kb_rule_exception','kb_fact_trace',
                 'kb_fact_premise','src_edition_watch','tmp_build_form_decision','tmp_build_term_candidate',
                 'hist_record_withdrawal','src_extraction_record','tmp_build_decision_review','kb_vocabulary_gap')
ONTOLOGY_TABLES += ('src_occurrence_review', 'src_edition_evidence', 'src_review_gap')
ONTOLOGY_TABLES += ('src_document_item', 'src_passage_link')
ONTOLOGY_TABLES += ('src_fact_passage',)
# The original records of a local variant of a shared collection (kb/publication.py refresh).
SHARED_BASE_TABLES=('kb_shared_base',)
# Tables of an earlier ontology layer. `init` of kb/ontology.py drops them, so public_only accepts them.
# Tables that older databases hold: the removed triage tables, the removed digest table and the ontology tables before the
# kb_, src_, tmp_build_ and hist_ prefixes.
REMOVED_ONTOLOGY_TABLES=('triage_rule','triage_assignment','kb_ontology_release','namespace','source_passage','domain','entity','meaning','lexical_form',
                         'meaning_form','entity_occurrence','reasoning_run','fact','inference_rule','rule_exception','fact_trace',
                         'fact_premise','edition_watch','ontology_release','term_candidate','form_decision','decision_review',
                         'record_withdrawal','extraction_record')


MERGE_RECEIPT = """CREATE TABLE kb_merge_receipt(
    version TEXT PRIMARY KEY,source_sha256 TEXT NOT NULL,base_sha256 TEXT NOT NULL,plan_sha256 TEXT NOT NULL,checks_sha256 TEXT,
    original_distribution_sha256 TEXT NOT NULL,current_distribution_sha256 TEXT NOT NULL,
    content_sha256 TEXT)"""


def merge_receipt_contract(db):
    row = db.execute("SELECT sql FROM sqlite_schema WHERE name='kb_merge_receipt' AND type='table'").fetchone()
    if row is None or row[0] is not None:
        return row is not None and row[0] == MERGE_RECEIPT
    # A server collection gives no text of a table, so its columns decide.
    columns = [part.split()[0] for part in MERGE_RECEIPT.partition('(')[2].split(',')]
    return [column[1] for column in db.execute('PRAGMA table_info(kb_merge_receipt)')] == columns


def public_only(db):
    from ingestion import EXTRACTION_TABLES, RESOURCE_TABLES, validate_layout

    names={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    derived={name+suffix for name in ('resource_fts','statement_fts','discovery_fts') for suffix in
             ('','_data','_idx','_content','_docsize','_config')}
    # SQLite keeps its own tables (sqlite_sequence, sqlite_stat1): no program can create a name with this prefix.
    names={name for name in names if not name.startswith('sqlite_')}
    require('source_statement' in names and not names-set(BASE_TABLES+TABLES+ONTOLOGY_TABLES+REMOVED_ONTOLOGY_TABLES+EXTRACTION_TABLES+RESOURCE_TABLES+MEDIA_TABLES+DISCOVERY_TABLES+SHARED_BASE_TABLES)-derived-{HISTORY_TABLE}
            -({'kb_merge_receipt'} if merge_receipt_contract(db) else set()),
            'expected a common knowledge database')
    validate_layout(db, names)
    validate_discovery_layout(db, names)


def validate_discovery_layout(db, names):
    """Accept only the documented public discovery tables, columns, FTS5 index and its own triggers."""
    present={name for name in DISCOVERY_TABLES if name in names}
    if not present:
        return
    # A server collection gives no text of a table, and kb/postgres_pages.py gives it the index and the triggers. A role without the right on one
    # of its tables keeps the others.
    server=db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='source_statement'").fetchone()[0] is None
    require(server or present==set(DISCOVERY_TABLES),'incomplete discovery search schema')
    sql=None if server else db.execute("SELECT sql FROM sqlite_schema WHERE type='table' AND name='discovery_fts'").fetchone()
    for table,expected in DISCOVERY_COLUMNS.items():
        if server and (table=='discovery_fts' or table not in present): continue
        actual=tuple(row[1] for row in db.execute(f'PRAGMA table_info({table})'))
        require(actual==expected,'unexpected discovery table columns: '+table)
    if server: return
    expected_fts=("CREATE VIRTUAL TABLE discovery_fts USING fts5( title, metadata_text, content, ngram_text, "
                  "source_id UNINDEXED, edition_id UNINDEXED, content='discovery_record', "
                  "content_rowid='rowid', tokenize='unicode61 remove_diacritics 2' )")
    normalized_fts=' '.join(sql[0].split())
    require(normalized_fts==expected_fts,
            'unexpected discovery FTS5 definition')
    actual_shadows={name for name in names if name.startswith('discovery_fts_')}
    require(actual_shadows<=DISCOVERY_FTS_SHADOWS,'unexpected discovery FTS shadow table')
    triggers={row[0]:row[1] for row in db.execute(
        "SELECT name,tbl_name FROM sqlite_schema WHERE type='trigger' AND name LIKE 'discovery_%'")}
    require(triggers=={name:'discovery_record' for name in DISCOVERY_TRIGGERS},
            'unexpected discovery synchronization triggers')


def has_representations(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='source_representation'").fetchone() is not None


def distribution_digest(db):
    state=hashlib.sha256()
    for table in BASE_TABLES+TABLES:
        if table=='snapshot_export_seal':continue
        if table=='source_representation' and not has_representations(db):continue
        cols=sorted((r for r in db.execute('PRAGMA table_info('+table+')') if r[5]),key=lambda r:r[5])
        order=','.join(r[1] for r in cols)
        # The digest covers the content columns: the row time columns stay out.
        state.update(canonical(table)+b'\n')
        for row in db.execute('SELECT '+','.join(content_columns(db,table))+' FROM '+table+' ORDER BY '+order):
            state.update(canonical(list(row))+b'\n')
    return state.hexdigest()


def verify_common(db,*,sealed=False):
    """Check the tables, the reviewed content and the references. sealed: this version of the file already passed this check,
    so the call checks the tables only."""
    public_only(db)
    if not sealed and db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_revision'").fetchone():
        current = distribution_digest(db)
        old = db.execute('SELECT 1 FROM snapshot_export_seal JOIN resource_snapshot USING(snapshot_id) '
                         'WHERE canonical_rows_sha256=?',(current,)).fetchone()
        merged = (merge_receipt_contract(db) and db.execute(
            'SELECT 1 FROM kb_merge_receipt r JOIN snapshot_export_seal s '
            'ON s.canonical_rows_sha256=r.original_distribution_sha256 JOIN resource_snapshot USING(snapshot_id) '
            "WHERE version='engineering-consolidation-1' AND current_distribution_sha256=?", (current,)).fetchone())
        require(old or merged, 'content or dependencies differ from reviewed common snapshot or verified merge')
        require(not db.execute('PRAGMA foreign_key_check').fetchone(),'broken common dependency')


def end_stopped_write(path):
    """Give a file the content of before a stopped write. The rollback journal FILE-journal of a stopped process closes the
    file for each connection with mode=ro, and one connection with the right to write applies it. The write of a running
    process holds its lock, so SQLite leaves its journal alone. A refusal stays for the caller: its read names it."""
    if not Path(f'{path}-journal').exists():
        return
    with suppress(sqlite3.Error),closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=1)) as db:
        db.execute('SELECT 1 FROM sqlite_schema LIMIT 1').fetchone()


def dbopen(path,mode='ro'):
    end_stopped_write(path)
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode='+mode,uri=True)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    if mode=='ro':
        db.execute('PRAGMA query_only=ON')
    return db


def ordered(db,table,id_,rev,columns,order):
    return [dict(r) for r in db.execute(f'SELECT {columns} FROM {table} WHERE resource_id=? AND revision=? ORDER BY {order}',(id_,rev))]


def required_text(value,key):
    require(isinstance(value,str) and bool(value.strip()),'expected nonempty '+key)
    return value


def safe_id(value):
    require(isinstance(value,str) and ID_PATTERN.fullmatch(value),'invalid stable ID')
    return value


def put(db,table,*row):
    write(db,table,row)


def add_resource(db,r,review):
    required={'id','rev','kind','title','scope','goal','source'}
    require(isinstance(r,dict) and required<=r.keys()<=required|set(META)|STRUCT,'unknown or missing resource fields')
    id_=safe_id(r['id'])
    rev=r['rev']
    require(type(rev) is int and rev>0 and r['kind'] in KINDS,'invalid revision or kind')
    for k in ('title','scope','goal','source'):
        required_text(r[k],k)
    h=digest(canonical(r))
    prior=db.execute('SELECT content_sha256 FROM resource_revision WHERE resource_id=? AND revision=?',(id_,rev)).fetchone()
    if prior:
        require(prior[0]==h,'immutable resource revision '+id_)
        return
    last=db.execute('SELECT MAX(revision) FROM resource_revision WHERE resource_id=?',(id_,)).fetchone()[0]
    require(rev==(last or 0)+1,'resource revisions must be consecutive: '+id_)
    citation=db.execute('SELECT publication_type FROM citation_path WHERE statement_id=?',(r['source'],)).fetchone()
    require(citation,'unknown statement '+r['source'])
    if citation[0] in ('enrichment','public-scope-only'):
        require(r['kind'] in ('reference','concept','definition') and not any(r.get(k) for k in ('calculation','branches','checks','rule','steps','checklist'))
                and all(l.get('relation')=='related_to' for l in r.get('links',[])),
                'reference cannot support an executable or normative resource')
    put(db,'resource_revision',id_,rev,r['kind'],r['title'],r['scope'],r['goal'],r['source'],*(r.get(k) for k in META),h)
    dates=r.get('dates',{}).copy()
    require(dates.keys()<=set(DATE_FIELDS),'unknown date field')
    for key,value in dates.items():
        if value is not None:
            (date if key.startswith('applicable') else datetime).fromisoformat(value)
    for key in ('created_at','encoded_at','revised_at','verified_at'):
        if key in review:
            datetime.fromisoformat(review[key])
            dates.setdefault(key,review[key])
    dates.setdefault('reviewed_at',review['reviewed_at'])
    require(not dates.get('applicable_from') or not dates.get('applicable_until') or dates['applicable_from']<=dates['applicable_until'],'invalid applicability interval')
    put(db,'resource_dates',id_,rev,*(dates.get(k) for k in DATE_FIELDS))
    for table,items in [('protocol_step',r.get('steps',[])),('checklist_item',r.get('checklist',[]))]:
        if table=='checklist_item' and (items or r['kind']=='checklist'):
            put(db,'resource_checklist',id_,rev)
        for i,s in enumerate(items,1):
            require(set(s)<=set('id action input criterion condition'.split())|({'step'} if table=='checklist_item' else {'fields'}),'unknown item field')
            item=[id_,rev,i,safe_id(s['id']),*(required_text(s[k],k) for k in ('action','input','criterion')),s.get('condition')]
            if table=='checklist_item':
                item.append(s.get('step'))
            put(db,table,*item)
            for field in s.get('fields',[]):
                positions=[j for j,c in enumerate(r.get('checks',[]),1) if c['field']==field]
                require(positions,'step linked to unknown field '+field)
                for pos in positions:
                    put(db,'step_comparison',id_,rev,s['id'],pos)
    for i,c in enumerate(r.get('checks',[]),1):
        require(set(c)<=set('field type op value unit limit_field'.split()),'unknown comparison field')
        kind,op=c['type'],c['op']
        v=c.get('value')
        require(kind in ('text','number','boolean') and op in ('eq','le','ge','present','eq_field','abs_diff_le','yyyymmdd'),'unsupported comparison')
        if op in ('eq_field','abs_diff_le'):
            safe_id(v)
        elif op not in ('present','yyyymmdd'):
            require(valid(v,kind),'wrong comparison constant')
        if op=='yyyymmdd':require(kind=='text' and v is None,'yyyymmdd requires text without a comparison constant')
        if op in ('le','ge','abs_diff_le'):
            require(kind=='number','numeric operator needs a numeric field')
        if op=='abs_diff_le':
            safe_id(c['limit_field'])
        put(db,'reasoning_comparison',id_,rev,i,safe_id(c['field']),kind,op,
            v if isinstance(v,str) else None,v if type(v) in (float,int) else None,
            int(v) if type(v) is bool else None,c.get('unit'),c.get('limit_field'))
    for outcome,action in r.get('branches',{}).items():
        require(outcome in OUTCOMES,'unknown outcome')
        put(db,'protocol_branch',id_,rev,outcome,required_text(action,'branch action'))
    for key,val in r.get('details',{}).items():
        put(db,'resource_detail',id_,rev,safe_id(key),required_text(val,key))
    for link in r.get('links',[]):
        require(set(link)=={'relation','target','rev'} and link['relation'] in RELATIONS,'unknown link or relation: '+str(link))
        put(db,'resource_link',id_,rev,link['relation'],safe_id(link['target']),link['rev'])
    if 'rule' in r:
        rule=r['rule']
        require(db.execute('SELECT 1 FROM rule_version WHERE rule_id=? AND version=? AND cited_statement_id=? AND scope=?',
                (rule['id'],rule['version'],r['source'],r['scope'])).fetchone(),'rule pin must match source and scope')
        put(db,'resource_rule',id_,rev,rule['id'],rule['version'])
    if 'calculation' in r:
        calc=r['calculation']
        require(set(calc)=={'op','output','unit','factor','inputs'} and valid(calc['factor'],'number')
                and isinstance(calc['inputs'],list) and calc['inputs'],'invalid typed calculation')
        op=calc['op']
        require(op in ('product','sum','reciprocal','availability_ratio','cyclomatic_single_graph'),'unknown calculation')
        if op=='sum':
            fields=[item['field'] for item in calc['inputs']]
            require(len(fields)==len(set(fields)) and calc['output'] not in fields,
                    'sum requires distinct input fields')
            require(calc['factor']==1 and all(item.get('unit')==calc['unit'] for item in calc['inputs']),
                    'sum requires identical input and output units without scaling')
        if op=='reciprocal':
            require(len(calc['inputs'])==1,'reciprocal requires one input')
        if op in ('availability_ratio','cyclomatic_single_graph'):
            fields=[item.get('field') for item in calc['inputs']]
            units=[item.get('unit') for item in calc['inputs']]
            require(calc['factor']==1,'formula does not take a scale factor')
            if op=='availability_ratio':
                require(fields==['mtbf','mttr'] and units in (['h','h'],['s','s'],['min','min'])
                        and calc['unit']=='1','availability needs two durations in the same time unit')
            else:
                require(fields==['edges','nodes'] and units==['count','count'] and calc['unit']=='count',
                        'graph complexity needs edge and node counts')
                require(any(c.get('field')=='connected_single_component' and c.get('type')=='boolean'
                            and c.get('op')=='eq' and c.get('value') is True for c in r.get('checks',[])),
                        'graph complexity needs an explicit single connected component')
        put(db,'resource_calculation',id_,rev,calc['op'],safe_id(calc['output']),required_text(calc['unit'],'output unit'),calc['factor'])
        for i,item in enumerate(calc['inputs'],1):
            require(set(item)=={'field','unit'},'invalid calculation input')
            put(db,'calculation_input',id_,rev,i,safe_id(item['field']),item['unit'])


def import_reviewed(db,data,review,base_hash):
    public_only(db)
    for key in ('reviewer','rights_basis','snapshot','reviewed_at','author'):
        required_text(review[key],key)
    datetime.fromisoformat(review['reviewed_at'])
    require(review['reviewer']!=review['author'],'independent reviewer required')
    require(review['input_sha256']==digest(data) and review['base_sha256']==base_hash,'reviewed input or base digest differs')
    require(review['scope']=='COMMON' and all(review.get(k) is True for k in ('content_checked','rights_checked','dependencies_checked')),'COMMON content, rights, and dependency review required')
    resources=[parse_json(line) for line in data.splitlines() if line.strip()]
    ids=[r['id'] for r in resources]
    require(resources and len(set(ids))==len(ids),'duplicate or empty resource set')
    db.executescript((ROOT/'resources.sql').read_text())
    add_time_columns(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        write(db,'publication_dates',columns=('edition_id','publication_date'),conflict='IGNORE',
              select='SELECT e.edition_id,t.publication_date FROM document_edition e LEFT JOIN edition_timing t USING(edition_id)')
        name=safe_id(review['snapshot'])
        parent=review.get('parent')
        if db.execute('SELECT 1 FROM resource_snapshot').fetchone():
            require(parent and db.execute('SELECT 1 FROM resource_snapshot WHERE snapshot_id=?',(parent,)).fetchone(),'parent snapshot required')
        put(db,'resource_snapshot',name,parent,base_hash,digest(data),review['reviewer'],review['reviewed_at'],review['rights_basis'],digest(canonical(review)))
        membership=dict(db.execute('SELECT resource_id,revision FROM snapshot_member WHERE snapshot_id=?',(parent,)))
        for r in resources:
            add_resource(db,r,review)
            membership[r['id']]=r['rev']
        for key,rev in sorted(membership.items()):
            put(db,'snapshot_member',name,key,rev)
        dangling=db.execute("""SELECT l.target_id FROM snapshot_member m JOIN resource_link l USING(resource_id,revision)
            WHERE m.snapshot_id=? AND NOT EXISTS(SELECT 1 FROM resource_revision t WHERE t.resource_id=l.target_id
            AND t.revision=l.target_revision)""",(name,)).fetchall()
        require(not dangling,'unreviewed resource dependency')
        put(db,'snapshot_export_seal',name,distribution_digest(db))
        rebuild_resource_index(db)
    return dict(snapshot=name,members=len(membership),input_records=len(resources))


def source_representation_pin(db, resource):
    details = resource['details']
    digest = details.get('source_representation_sha256') or details.get('official_pdf_sha256')
    url = details.get('source_representation_url') or details.get('official_representation_url')
    if url and not digest:
        for link in resource['links']:
            if link['relation'] == 'uses':
                props = dict(db.execute('SELECT property_name,property_value FROM resource_detail WHERE resource_id=? AND revision=?',
                                        (link['target'], link['rev'])))
                if props.get('official_representation_url') == url:
                    digest = props.get('official_pdf_sha256')
                    if digest:
                        break
    return url, digest


def verify_provenance(db, snapshot=None):
    require(db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='resource_revision'").fetchone(),
            'verify-provenance requires a resource database')
    if snapshot is None:
        resources = db.execute('SELECT resource_id,MAX(revision) FROM resource_revision GROUP BY resource_id ORDER BY resource_id')
    else:
        require(db.execute('SELECT 1 FROM resource_snapshot WHERE snapshot_id=?', (snapshot,)).fetchone(),
                'unknown resource snapshot')
        resources = db.execute('SELECT resource_id,revision FROM snapshot_member WHERE snapshot_id=? ORDER BY resource_id',
                               (snapshot,))
    checked_pins = 0
    missing = []
    for id_, rev in resources:
        resource = get(db, id_, rev)
        citation = resource['citation']
        if 'representations' in citation:
            checked_pins += 1
            continue
        url, digest = source_representation_pin(db, resource)
        if digest:
            checked_pins += 1
            missing.append(dict(id=id_, rev=rev, statement_id=citation['statement_id'],
                                edition_id=citation['edition_id'], url=url, sha256=digest,
                                reason='missing_edition_representation' if url else 'missing_representation_url'))
    return dict(snapshot=snapshot, checked_pins=checked_pins, missing=missing)


def get(db,id_,rev=None,snapshot=None):
    args=[id_]
    sql='SELECT r.* FROM resource_revision r '
    if snapshot is not None:
        sql+='JOIN snapshot_member m USING(resource_id,revision) '
    sql+='WHERE r.resource_id=?'
    if rev is not None:
        sql+=' AND r.revision=?'
        args.append(rev)
    if snapshot is not None:
        sql+=' AND m.snapshot_id=?'
        args.append(snapshot)
    row=db.execute(sql+' ORDER BY r.revision DESC LIMIT 1',args).fetchone()
    require(row is not None,'unknown resource or snapshot pin: '+id_)
    rev=row['revision']
    rec=dict(id=id_,rev=rev,kind=row['kind'],title=row['title'],goal=row['goal'],scope=row['scope'],source=row['statement_id'])
    for k in META:
        v=row['stop_condition' if k=='stop' else k]
        if v is not None:
            rec[k]=v
    rec['citation']=dict(db.execute("""SELECT DISTINCT c.statement_id,c.section_id,c.edition_id,c.document_id,
          c.issuer,c.title,c.revision,c.url,c.locator,c.publication_type,c.statement_text,c.limits,c.status,
          d.written_date,d.publication_date,d.revision_date,d.effective_date FROM citation_path c
          LEFT JOIN publication_dates d USING(edition_id) WHERE c.statement_id=?""",(rec['source'],)).fetchone())
    rec['dates']=dict(db.execute('SELECT '+','.join(DATE_FIELDS)+' FROM resource_dates WHERE resource_id=? AND revision=?',(id_,rev)).fetchone())
    def rows(t,cols,order='position'):
        return ordered(db,t,id_,rev,cols,order)
    for key,t,cols in [('steps','protocol_step','step_id AS id,action,required_input AS input,criterion,applicability AS condition'),
                       ('checklist','checklist_item','item_id AS id,action,required_input AS input,criterion,applicability AS condition,step_id AS step'),
                       ('links','resource_link','relation,target_id AS target,target_revision AS rev')]:
        rec[key]=rows(t,cols,'relation,target_id,target_revision' if key=='links' else 'position')
    rec['checks']=[]
    for c in rows('reasoning_comparison','*'):
        check=dict(field=c['field'],type=c['input_type'],op=c['operator'])
        if c['unit'] is not None:check['unit']=c['unit']
        if c['limit_field'] is not None:check['limit_field']=c['limit_field']
        for col in ('expected_text','expected_number','expected_boolean'):
            if c[col] is not None:
                check['value']=bool(c[col]) if col=='expected_boolean' else c[col]
        rec['checks'].append(check)
    for step in rec['steps']:
        step['fields']=[v[0] for v in db.execute('''SELECT DISTINCT c.field FROM step_comparison s
          JOIN reasoning_comparison c ON s.resource_id=c.resource_id AND s.revision=c.revision
          AND s.comparison_position=c.position WHERE s.resource_id=? AND s.revision=? AND s.step_id=?
          ORDER BY c.field''',(id_,rev,step['id']))]
    rec['branches']=dict((r['outcome'],r['action']) for r in rows('protocol_branch','outcome,action','outcome'))
    rec['details']=dict((r['property_name'],r['property_value']) for r in rows('resource_detail','property_name,property_value','property_name'))
    source_url,representation=source_representation_pin(db,rec)
    if representation and has_representations(db):
        original=db.execute('SELECT url,sha256,bytes,content_type,retrieved FROM source_representation '
                            'WHERE edition_id=? AND url=? AND sha256=?',
                            (rec['citation']['edition_id'],source_url,representation)).fetchone()
        if original:
            rec['citation']['representations']=[dict(original)]
            rec['citation']['section_access_url']=original['url']
    rules=rows('resource_rule','rule_id AS id,rule_version AS version','rule_id')
    if rules:rec['rule']=rules[0]
    calcs=rows('resource_calculation','operation AS op,output_field AS output,output_unit AS unit,scale_factor AS factor','operation')
    if calcs:
        rec['calculation']=dict(calcs[0],inputs=rows('calculation_input','field,unit'))
    return rec


def rebuild_resource_index(db):
    db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS resource_fts USING fts5(
      resource_id UNINDEXED,revision UNINDEXED,title,goal,scope,source_text,detail)""")
    write(db,'resource_fts',delete=True)
    write(db,'resource_fts',select="""SELECT r.resource_id,r.revision,r.title,r.goal,r.scope,s.statement_text,
       (SELECT group_concat(property_value,' ') FROM (SELECT property_value FROM resource_detail d
        WHERE d.resource_id=r.resource_id AND d.revision=r.revision ORDER BY property_name))
       FROM resource_revision r JOIN source_statement s USING(statement_id) ORDER BY r.resource_id,r.revision""")


# The field date_applicability of a reply, from the validity of harness/flags.py.
DATE_APPLICABILITY=dict(VALID='inside',EXPIRED='outside',NOT_YET_VALID='outside',NO_DATE_IN_SOURCE='unknown')


def superseded_by(db,statement):
    """The IDs of the statements that supersede one statement."""
    return [row[0] for row in db.execute("SELECT subject_id FROM statement_relationship WHERE predicate='supersedes' AND object_id=? "
                                         'ORDER BY subject_id',(statement,))]


class Hits(list):
    """The rows of a search. search names the steps that ran with the total of each one, and the place of the rows."""
    search=None


# The default count of rows that hold only some words of the request. A caller can ask for any count, and 0 gives each one.
WORD_ROWS=100


def subject_words(text):
    """The words of a text that name its subject, or all words when none does."""
    from discovery import QUESTION_WORDS
    words=list(dict.fromkeys(''.join(ch if ch.isalnum() else ' ' for ch in text.casefold()).split()))
    return [word for word in words if word not in QUESTION_WORDS] or words


def discover(db,args,all_words=True,any_word=True):
    """The resources that match the request. When no resource holds all words of a keyword search, the rows hold any subject
    word. all_words and any_word select the steps."""
    from harness.flags import unread_date, validity
    page={k:args[k] for k in ('limit','offset') if k in args}
    args={k:v for k,v in args.items() if k not in page}
    offset=page.get('offset',0)
    require(type(offset) is int and offset>=0,'offset must be a nonnegative integer')
    asked=args.get('as_of') or None
    unread=unread_date(asked)       # a date text that is no ISO date removes no row, and the search names it
    steps=[]
    term=args.get('term','').replace('\0',' ')
    keyword=args.get('method','keyword')=='keyword'
    if all_words:
        sql,values=discover_sql(dict(args,term=term))
        name='all words' if term and keyword else args['method'] if term else 'exact'
        steps.append((name,sql,values,count_limit(page.get('limit'))))
    words=subject_words(term) if keyword and any_word else []
    if words and (len(words)>1 or not all_words or words!=term.casefold().split()):
        steps.append(('any subject word',*discover_sql(dict(args,term=term),words),count_limit(page.get('limit'),WORD_ROWS)))
    why={k:v for k,v in args.items() if k!='facts'}
    hits,ran,total,limit=Hits(),[],0,None
    for name,sql,values,limit in steps:
        total=list_total(db,'SELECT count(*) FROM ('+sql+')',values) if sql else 0
        ran.append(dict(match=name,total=total,**({'words':words} if name=='any subject word' else {})))
        if total:
            break
    if not total and all_words and any_word and (args.get('goal') or args.get('scope')):
        # No resource has this goal and scope text. The rows then hold words of both texts.
        hits=by_goal_words(db,args|page)
        hits.search['steps']=ran+hits.search['steps']
        return hits
    for row in db.execute(sql+' ORDER BY '+('score,' if 'AS score' in sql else '')+'r.resource_id,r.revision LIMIT ? OFFSET ?',
                          (*values,-1 if limit is None else limit,offset)) if total else ():
        item=dict(row,match=name,selected_because=why)
        dates=dict(db.execute('SELECT applicable_from,applicable_until FROM resource_dates WHERE resource_id=? AND revision=?',(row['id'],row['rev'])).fetchone())
        if asked or any(dates.values()):        # the row keeps its place and shows its dates
            item['validity']=validity(dates,None if unread else asked)
            if asked and not unread:
                item['date_applicability']=DATE_APPLICABILITY[item['validity']['validity']]
        hits.append(item)
    following=offset+len(hits)
    hits.search=dict(steps=ran,total=total,limit=limit or 0,offset=offset,next_offset=following if hits and following<total else None,
                     **(dict(missing=[unread]) if unread else {}))
    return hits


def by_goal_words(db,args):
    """The resources with any word of the goal, the scope and the term of a request. The other filters stay."""
    words=subject_words(' '.join(args.get(k,'') for k in ('goal','scope','term')))
    hits=discover(db,{k:v for k,v in args.items() if k not in ('goal','scope','term','method')}|dict(term=' '.join(words)),all_words=False)
    for row in (*hits.search['steps'],*hits):
        row['match']='words of goal and scope'
    return hits


def discover_sql(args,any_of=None):
    """The statement of one step and its values, or None for a text without a word. any_of: one of these words is enough."""
    term=args.get('term','')
    mode=args.get('method','keyword')
    require(mode in ('keyword','phrase','exact'),'unsupported search method')
    bm=bool(term and mode!='exact')
    filters=[]
    values=[]
    sql='SELECT DISTINCT r.resource_id AS id,r.revision AS rev,r.kind,r.goal,r.scope,r.title,c.statement_id,c.edition_id,c.locator,c.url,EXISTS(SELECT 1 FROM resource_checklist ck WHERE ck.resource_id=r.resource_id AND ck.revision=r.revision) AS has_checklist'
    if bm:
        sql+=',resource_fts.rank AS score'
    sql+=' FROM resource_revision r JOIN citation_path c USING(statement_id)'
    if bm:
        sql+=' JOIN resource_fts ON resource_fts.resource_id=r.resource_id AND resource_fts.revision=r.revision'
        parts=term.split() if mode=='keyword' else [term]
        words=['"'+part.replace('"','""')+'"' for part in any_of or parts if any(ch.isalnum() for ch in part)]
        if not words:return None,[]
        filters.append('resource_fts MATCH ?')
        values.append((' OR ' if any_of else ' AND ').join(words))
    elif term:
        filters.append('(r.resource_id=? OR EXISTS(SELECT 1 FROM resource_rule pin WHERE pin.resource_id=r.resource_id AND pin.revision=r.revision AND pin.rule_id=?) OR c.statement_id=? OR c.edition_id=? OR c.document_id=? OR c.statement_id IN (SELECT statement_id FROM term_alias WHERE label=? COLLATE NOCASE))')
        values.extend([term]*6)
    if args.get('snapshot'):
        sql+=' JOIN snapshot_member m ON m.resource_id=r.resource_id AND m.revision=r.revision'
        filters.append('m.snapshot_id=?')
        values.append(args['snapshot'])
    elif args.get('history') is False:
        filters.append('r.revision=(SELECT MAX(p.revision) FROM resource_revision p WHERE p.resource_id=r.resource_id)')
    for k,col in [('kind','r.kind'),('scope','r.scope'),('goal','r.goal'),('publisher','c.issuer'),('edition','c.edition_id'),('source','c.document_id')]:
        if k=='kind' and args.get(k)=='checklist':
            filters.append('EXISTS(SELECT 1 FROM resource_checklist k WHERE k.resource_id=r.resource_id AND k.revision=r.revision)')
        elif k in args:
            filters.append(col+'=?')
            values.append(args[k])
    if args.get('subject'):
        filters.append("""c.statement_id IN (WITH RECURSIVE subjects(id) AS (
           SELECT subject_id FROM subject WHERE subject_id=? OR name=? COLLATE NOCASE
           UNION SELECT subject_id FROM subject_alias WHERE label=? COLLATE NOCASE
           UNION SELECT subject_id FROM subject JOIN subjects ON parent_subject_id=id)
           SELECT statement_id FROM statement_subject JOIN subjects ON subject_id=id)""")
        values.extend([args['subject']]*3)
    if filters:sql+=' WHERE '+' AND '.join(filters)
    return sql,values

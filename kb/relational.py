"""SQLite storage adapter. Rule execution remains in knowledge.py."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from row_write import add_time_columns, content_columns, write

ROOT = Path(__file__).resolve().parent
KINDS = dict.fromkeys(('ECSS-VCD','IAEA-GOV','NSPE-COMP'),'requirement')
KINDS.update(dict.fromkeys(('NASA-VR','ESA-CDF','FHWA-METHOD','FHWA-TRACE'),'recommendation'))
KINDS.update(dict.fromkeys(('NIST-HIST','DBP-SE'),'definition'))


def identity(prefix,*parts):
    raw=json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()
    return prefix+'-'+hashlib.sha256(raw).hexdigest()[:24]


def insert(db, table, values):
    """Reject revisions to an existing row, even if the primary key still matches.

    values: one value for each column of the table without the row time columns (row_write.TIME_COLUMNS)."""
    columns=content_columns(db,table)
    if db.execute(f'SELECT 1 FROM {table} WHERE '+ ' AND '.join(
            col+' IS ?' for col in columns),values).fetchone():
        return
    write(db,table,values,columns=columns)


# Table and its column of a kind that no source needs to state: an absent kind is null.
KIND_COLUMNS = {'source_statement': 'statement_kind', 'kb_entity': 'kind', 'kb_meaning': 'definition_kind'}


def allow_empty_kinds(db):
    """Let the columns of KIND_COLUMNS of a database of an earlier version hold null, with no default value. The step changes
    the declaration of the column only (https://www.sqlite.org/lang_altertable.html, section 8): each row, index and view
    stays. An open transaction of the caller stays open. Return the changed columns as TABLE.COLUMN."""
    changes = []
    for table, column in KIND_COLUMNS.items():
        row = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
        sql, found = re.subn(rf"\b({column}\s+TEXT)\s+NOT\s+NULL(\s+DEFAULT\s+'\w+')?", r'\1', row[0] if row else '', count=1)
        if found:
            changes.append((sql, table))
    if not changes:
        return []
    own = not db.in_transaction
    if own:
        db.execute('BEGIN IMMEDIATE')
    try:
        version = db.execute('PRAGMA main.schema_version').fetchone()[0]
        db.execute('PRAGMA writable_schema=ON')
        db.executemany("UPDATE main.sqlite_schema SET sql=? WHERE type='table' AND name=?", changes)
        db.execute(f'PRAGMA main.schema_version={version + 1}')
        db.execute('PRAGMA writable_schema=RESET')
        if any(row[3] for _, table in changes for row in db.execute(f'PRAGMA main.table_info({table})')
               if row[1] == KIND_COLUMNS[table]):
            raise ValueError('the declaration of a kind column did not change')
        if own:
            db.execute('COMMIT')
    except BaseException:
        if own and db.in_transaction:
            db.execute('ROLLBACK')
        db.execute('PRAGMA writable_schema=RESET')
        raise
    return [f'{table}.{KIND_COLUMNS[table]}' for _, table in changes]


def rebuild_index(db):
    """Refresh the derived index inside the caller's write transaction."""
    db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS statement_fts USING fts5(
        statement_id UNINDEXED, statement_text, title, scope, locator, issuer)""")
    write(db,'statement_fts',delete=True)
    write(db,'statement_fts',select="""SELECT DISTINCT statement_id, statement_text, title, scope, locator, issuer
        FROM citation_path ORDER BY statement_id""")


def build(db,seed):
    """Write the seed. related_primary and supersedes of a statement hold one statement ID or a list of IDs.

    A new statement without statement_kind in the seed and in KINDS gets a null kind. A stored statement keeps its kind.
    Result: inserted, and for these statements the key statement_kind_not_stated with their IDs and the key note."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence'").fetchone():
        raise ValueError('migrate version 0.3 into a new destination')
    db.executescript((ROOT/'schema.sql').read_text())
    add_time_columns(db)
    allow_empty_kinds(db)
    stored=dict(db.execute('SELECT statement_id,statement_kind FROM source_statement'))
    count=lambda: db.execute('SELECT (SELECT count(*) FROM source_statement)+(SELECT count(*) FROM rule_version)').fetchone()[0]
    before=count()
    with db:
        for r in seed['evidence']:
            doc=identity('doc',r['issuer'],r['title'])
            ed=identity('ed',doc,r['revision'])
            sec=identity('sec',ed,r['locator'])
            insert(db,'source_document',(doc,r['issuer'],r['title']))
            insert(db,'document_edition',(ed,doc,r['revision'],r['type'],r['url']))
            insert(db,'document_section',(sec,ed,r['locator']))
            insert(db,'source_statement',(r['id'],sec,r.get('statement_kind',KINDS.get(r['id'],stored.get(r['id']))),r['claim'],r['scope'],r['limits'],r['status'],r['acquisition'],r.get('behavior')))
            if 'receipt' in r:
                insert(db,'acquisition_receipt',(ed,*(r['receipt'][k] for k in ('url','sha256','bytes','content_type','retrieved'))))
        for r in seed['evidence']:
            for relation in ('related_primary','supersedes'):
                objects=r.get(relation,[])
                for item in [objects] if isinstance(objects,str) else objects:
                    insert(db,'statement_relationship',(r['id'],relation,item,r['scope']))
        for table in ('subject','subject_alias','statement_subject','edition_timing','edition_successor','statement_discipline'):
            for row in seed.get(table,[]):
                insert(db,table,tuple(row))
        for a in seed.get('aliases',[]):
            insert(db,'term_alias',(a['label'],a['language'],a['statement_id'],a['source_section_id']))
        for r in seed['rules']:
            row=db.execute('SELECT publication_type FROM citation_path WHERE statement_id=?',(r['citation'],)).fetchone()
            if not row or row[0] in ('enrichment','public-scope-only'):
                raise ValueError('citation cannot support an executable rule')
            insert(db,'rule_version',(r['id'],r['version'],r['scope'],r['output'],r['citation']))
            for i,predicate in enumerate(r['inputs']):
                insert(db,'rule_premise',(r['id'],r['version'],i,predicate))
        rebuild_index(db)
    result={'inserted':count()-before}
    unknown=[r['id'] for r in seed['evidence'] if 'statement_kind' not in r and r['id'] not in KINDS]
    if unknown:
        result.update(statement_kind_not_stated=unknown,note=(
            f"The seed states no statement_kind for {', '.join(unknown)}. The kind of these statements is unknown. The "
            'column source_statement.statement_kind is empty for a new statement, so a search for one kind does not give it.'))
        held=[f'{ident} ({stored[ident]})' for ident in unknown if stored.get(ident)]
        if held:
            result['note']+=f" The database holds a kind of an earlier version for {', '.join(held)}, and the seed does not state it."
    return result


def records(db,table):
    if table=='rule':
        rows=[]
        for key,v,scope,out,cite in db.execute('SELECT rule_id,version,scope,conclusion_predicate,cited_statement_id '
                                               'FROM rule_version ORDER BY rule_id,version'):
            inputs=[p for p, in db.execute('SELECT predicate FROM rule_premise WHERE rule_id=? AND version=? ORDER BY position',(key,v))]
            rows.append(dict(id=key,version=v,scope=scope,output=out,citation=cite,inputs=inputs))
        return rows
    rows=[]
    for row in db.execute('SELECT DISTINCT statement_id,issuer,title,revision,url,locator,publication_type,scope,limits,statement_text,status,acquisition,procedure_choice,edition_id FROM citation_path ORDER BY statement_id'):
        r=dict(zip(('id','issuer','title','revision','url','locator','type','scope','limits','claim','status','acquisition'),row[:12]))
        if row[12] is not None:
            r['behavior']=row[12]
        pin=db.execute('SELECT url,sha256,bytes,content_type,retrieved FROM acquisition_receipt WHERE edition_id=?',(row[13],)).fetchone()
        if pin:
            r['receipt']=dict(zip(('url','sha256','bytes','content_type','retrieved'),pin))
        relations={}
        for predicate,item in db.execute('SELECT predicate,object_id FROM statement_relationship WHERE subject_id=? '
                                         'ORDER BY predicate,object_id',(r['id'],)):
            relations.setdefault(predicate,[]).append(item)
        # The key of each predicate holds the first object. relations holds every object, when a predicate has several.
        r.update({predicate:items[0] for predicate,items in relations.items()})
        if any(len(items)>1 for items in relations.values()):
            r['relations']=relations
        rows.append(r)
    return rows


def migrate(db,source):
    with sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True) as old:
        seed={key:[json.loads(raw) for raw, in old.execute(f'SELECT record FROM {table} ORDER BY id')]
              for key,table in [('evidence','evidence'),('rules','rule')]}
    return build(db,seed)


def save_run(project,source,result):
    # A new project-local file pins the complete public rule and citation graph.
    with project.open('xb'):
        pass
    try:
        with sqlite3.connect(project) as db:
            source.backup(db)
            db.execute('PRAGMA foreign_keys=ON')
            db.executescript((ROOT/'project.sql').read_text())
            case=result['inputs']
            run=uuid4().hex
            write(db,'inference_run',(run,case.get('case'),case.get('subject'),result['snapshot_sha256']))
            for k,scope in case['scopes'].items():
                write(db,'project_applicability',(run,k,scope))
            for predicate,values in case['facts'].items():
                for i,value in enumerate(values):
                    write(db,'project_observation',(run,predicate,i,value))
            for row in result['proof']:
                rule=row['rule']
                key=(run,rule['id'],rule['version'])
                write(db,'inference_conclusion',(*key,row['applicability'],row['result']))
                for pred,state in row['premises'].items():
                    write(db,'evaluated_premise',(*key,pred,state))
        return run
    except BaseException:
        project.unlink(missing_ok=True)
        raise

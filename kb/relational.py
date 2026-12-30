"""SQLite storage adapter. Rule execution remains in knowledge.py."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from row_write import TIME_COLUMNS, add_time_columns, content_columns, value_columns, write
from database import open_database

ROOT = Path(__file__).resolve().parent
KINDS = dict.fromkeys(('ECSS-VCD','IAEA-GOV','NSPE-COMP'),'requirement')
KINDS.update(dict.fromkeys(('NASA-VR','ESA-CDF','FHWA-METHOD','FHWA-TRACE'),'recommendation'))
KINDS.update(dict.fromkeys(('NIST-HIST','DBP-SE'),'definition'))


def identity(prefix,*parts):
    raw=json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()
    return prefix+'-'+hashlib.sha256(raw).hexdigest()[:24]


def insert(db, table, values):
    """Reject revisions to an existing row, even if the primary key still matches.

    values: one value for each column of the table without the row time columns (row_write.TIME_COLUMNS). The value of
    row_write.ERROR_COLUMN can be absent."""
    columns=value_columns(db,table,values)
    if db.execute(f'SELECT 1 FROM {table} WHERE '+ ' AND '.join(
            col+' IS ?' for col in columns),values).fetchone():
        return
    write(db,table,values,columns=columns)


# Table and its column of a kind that no source needs to state: an absent kind is null.
KIND_COLUMNS = {'source_statement': 'statement_kind', 'kb_entity': 'kind', 'kb_meaning': 'definition_kind'}


def with_empty_values(sql, column):
    """The CREATE TABLE statement whose column takes an empty value and has no default value. The other words stay."""
    return re.sub(rf"\b({re.escape(column)}\s+\w+)\s+NOT\s+NULL(\s+DEFAULT\s+(?:'\w+'|\d+))?", r'\1', sql, count=1)


def allow_empty_kinds(db):
    """Let the columns of KIND_COLUMNS of a database of an earlier version hold null, with no default value. The step changes
    the declaration of the column only (https://www.sqlite.org/lang_altertable.html, section 8): each row, index and view
    stays. An open transaction of the caller stays open. Return the changed columns as TABLE.COLUMN."""
    changes = []
    for table, column in KIND_COLUMNS.items():
        row = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone()
        sql = with_empty_values(row[0], column) if row else ''
        if row and sql != row[0]:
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
        rows,premises=[],{}
        for key,v,predicate in db.execute('SELECT rule_id,version,predicate FROM rule_premise ORDER BY rule_id,version,position'):
            premises.setdefault((key,v),[]).append(predicate)
        for key,v,scope,out,cite in db.execute('SELECT rule_id,version,scope,conclusion_predicate,cited_statement_id '
                                               'FROM rule_version ORDER BY rule_id,version'):
            rows.append(dict(id=key,version=v,scope=scope,output=out,citation=cite,inputs=premises.get((key,v),[])))
        return rows
    # One statement for each table: a server answers each statement over a line.
    rows,related=[],{}
    pins={row[0]:row[1:] for row in db.execute('SELECT edition_id,url,sha256,bytes,content_type,retrieved FROM acquisition_receipt')}
    for subject,predicate,item in db.execute('SELECT subject_id,predicate,object_id FROM statement_relationship ORDER BY subject_id,predicate,object_id'):
        related.setdefault(subject,{}).setdefault(predicate,[]).append(item)
    for row in db.execute('SELECT DISTINCT statement_id,issuer,title,revision,url,locator,publication_type,scope,limits,statement_text,status,acquisition,procedure_choice,edition_id FROM citation_path ORDER BY statement_id'):
        r=dict(zip(('id','issuer','title','revision','url','locator','type','scope','limits','claim','status','acquisition'),row[:12]))
        if row[12] is not None:
            r['behavior']=row[12]
        pin=pins.get(row[13])
        if pin:
            r['receipt']=dict(zip(('url','sha256','bytes','content_type','retrieved'),pin))
        relations=related.get(r['id'],{})
        # The key of each predicate holds the first object. relations holds every object, when a predicate has several.
        r.update({predicate:items[0] for predicate,items in relations.items()})
        if any(len(items)>1 for items in relations.values()):
            r['relations']=relations
        rows.append(r)
    return rows


def migrate(db,source):
    with open_database(source.resolve(), 'ro') as old:
        seed={key:[json.loads(raw) for raw, in old.execute(f'SELECT record FROM {table} ORDER BY id')]
              for key,table in [('evidence','evidence'),('rules','rule')]}
    return build(db,seed)


def _rows(source,table,column,values):
    """The columns and the rows of a table whose column holds one of values, with the row times that the table has."""
    names=[row[1] for row in source.execute(f'PRAGMA main.table_info({table})')]
    marks=json.dumps(sorted(set(values)))
    return names,[tuple(row) for row in source.execute(
        f"SELECT {','.join(names)} FROM main.{table} WHERE {column} IN (SELECT value FROM json_each(?)) ORDER BY rowid",(marks,))]


def _copy_used_rows(db,source,result):
    """Insert the rows of the knowledge base that the result used: each rule version of the proof with its premises, each
    cited statement, each statement that withdraws one, and the document records of these statements."""
    def take(table,column,values,keep=lambda row:True):
        names,rows=_rows(source,table,column,values)
        rows=[row for row in rows if keep(dict(zip(names,row)))]
        present=set(content_columns(db,table))|set(TIME_COLUMNS)
        used=[name for name in names if name in present]
        db.executemany(f"INSERT INTO {table}({','.join(used)}) VALUES({','.join('?'*len(used))})",
                       [[value for name,value in zip(names,row) if name in present] for row in rows])
        return [dict(zip(names,row)) for row in rows]
    cited={row['rule']['citation'] for row in result['proof']}
    withdrawing={key for key, in source.execute(
        """SELECT r.subject_id FROM statement_relationship r JOIN source_statement s ON s.statement_id=r.subject_id
           WHERE r.predicate='supersedes' AND s.status='withdrawn' AND r.object_id IN (SELECT value FROM json_each(?))""",
        (json.dumps(sorted(cited)),))}
    statements=take('source_statement','statement_id',cited|withdrawing)
    editions={row['edition_id'] for row in take('document_section','section_id',[row['section_id'] for row in statements])}
    documents=[row['document_id'] for row in take('document_edition','edition_id',editions)]
    take('source_document','document_id',documents)
    take('acquisition_receipt','edition_id',editions)
    known={row['statement_id'] for row in statements}
    take('statement_relationship','subject_id',known,lambda row:row['object_id'] in known)
    rules={(row['rule']['id'],row['rule']['version']) for row in result['proof']}
    for table in ('rule_version','rule_premise'):
        take(table,'rule_id',[key for key,_ in rules],lambda row:(row['rule_id'],row['version']) in rules)


def save_run(project,source,result):
    """Write the run file project: the inputs, the results, the digest of the knowledge base file, the ID, version and SHA-256
    of each used rule, and the rows of _copy_used_rows. The file is a result and no knowledge base. Return the run ID.

    The rows go to a temporary file of the folder, and the run file gets its name when they are complete."""
    project=Path(project)
    with project.open('xb'):        # the name of the run belongs to this call
        pass
    part=project.with_name(f'.{project.name}.{uuid4().hex}.part')
    try:
        with closing(open_database(part)) as db, db:
            db.executescript((ROOT/'schema.sql').read_text())
            db.executescript((ROOT/'project.sql').read_text())
            db.execute('PRAGMA foreign_keys=OFF')
            _copy_used_rows(db,source,result)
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
                text=json.dumps(rule,sort_keys=True,ensure_ascii=False,separators=(',',':'))
                write(db,'used_rule',(*key,hashlib.sha256(text.encode()).hexdigest()))
                write(db,'inference_conclusion',(*key,row['applicability'],row['result']))
                for pred,state in row['premises'].items():
                    write(db,'evaluated_premise',(*key,pred,state))
            if db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('the run file breaks a foreign key')
        os.replace(part,project)
        return run
    except BaseException:
        project.unlink(missing_ok=True)
        raise
    finally:
        for file in (part,Path(f'{part}-journal')):
            file.unlink(missing_ok=True)

"""Query, traverse and exchange the public SQLite knowledge snapshot."""
import argparse
from collections import Counter
import datetime
import json
import math
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote

from relational import ROOT, allow_empty_kinds, insert, rebuild_index
from resource_store import BASE_TABLES as TABLES, MERGE_RECEIPT, TABLES as RESOURCE_TABLES, merge_receipt_contract, public_only, rebuild_resource_index, verify_common
from row_write import add_time_columns, content_columns

def tokens(s):
    return re.findall(r'\w+',s.casefold())


def ranking(texts,query):
    docs=[Counter(tokens(t)) for t in texts]
    df=Counter(term for doc in docs for term in doc)
    def vector(doc):
        return {k:v*(1+math.log((1+len(docs))/(1+df[k]))) for k,v in doc.items()}
    q=vector(Counter(tokens(query)))
    norm=lambda v:math.sqrt(sum(x*x for x in v.values()))
    scores=[]
    for doc in docs:
        v=vector(doc)
        scores.append(sum(x*q.get(k,0) for k,x in v.items())/(norm(q)*norm(v) or 1))
    return scores


def query(db,a):
    conditions=[];args=[]
    for key,column in [('publisher','issuer'),('edition','edition_id'),('source','document_id'),
                       ('kind','statement_kind'),('publication_type','publication_type')]:
        value=getattr(a,key)
        if value:
            conditions.append('c.'+column+'=?');args.append(value)
    if a.discipline:
        conditions.append('c.statement_id IN (SELECT statement_id FROM statement_discipline WHERE discipline=?)');args.append(a.discipline)
    if a.subject:
        conditions.append("""c.statement_id IN (WITH RECURSIVE descendants(id) AS
          (SELECT subject_id FROM subject WHERE subject_id=? OR name=? COLLATE NOCASE
           UNION SELECT subject_id FROM subject_alias WHERE label=? COLLATE NOCASE
           UNION SELECT subject_id FROM subject JOIN descendants ON parent_subject_id=id)
          SELECT statement_id FROM statement_subject JOIN descendants ON subject_id=id)""")
        args.extend([a.subject]*3)
    if a.latest or a.as_of:
        conditions.append("""NOT EXISTS (SELECT 1 FROM edition_successor x LEFT JOIN edition_timing t
        ON t.edition_id=x.next_edition_id WHERE x.previous_edition_id=c.edition_id
        AND (? IS NULL OR t.publication_date<=?))""")
        args.extend([a.as_of,a.as_of])
    if a.as_of:
        datetime.date.fromisoformat(a.as_of)
        conditions.append('(t.publication_date IS NULL OR t.publication_date<=?)');args.append(a.as_of)
    bm25 = a.method in ('keyword', 'phrase') and bool(a.term.strip())
    score_column = ', statement_fts.rank AS score' if bm25 else ''
    sql=f"""SELECT DISTINCT c.statement_id,c.document_id,c.edition_id,c.section_id,c.locator,c.url,c.issuer,
      c.revision,c.statement_kind,c.statement_text,c.scope,c.limits,c.title,t.publication_date,t.applicable_from,
      t.applicable_until{score_column} FROM citation_path c LEFT JOIN edition_timing t USING(edition_id)"""
    if bm25:
        # Quote all user text. Double quotes inside FTS5 strings are escaped by doubling.
        parts = [a.term] if a.method == 'phrase' else a.term.split()
        parts = [part for part in parts if any(ch.isalnum() for ch in part)]
        if not parts:
            return []
        expression = ' AND '.join('"' + part.replace('"', '""') + '"' for part in parts)
        sql += ' JOIN statement_fts ON statement_fts.statement_id=c.statement_id'
        conditions.append('statement_fts MATCH ?')
        args.append(expression)
    if conditions:sql+=' WHERE '+' AND '.join(conditions)
    order = 'score, c.statement_id' if bm25 else 'c.statement_id'
    rows=[dict(r) for r in db.execute(sql+' ORDER BY '+order,args)]
    texts=[' '.join(r[k] for k in ('statement_text','title','scope','locator','issuer')) for r in rows]
    scores=ranking(texts,a.term) if a.method=='vector' else []
    aliases={r[0] for r in db.execute('SELECT statement_id FROM term_alias WHERE label=? COLLATE NOCASE',(a.term,))}
    answer=[]
    for i,(r,text) in enumerate(zip(rows,texts)):
        date=a.as_of
        start=r['applicable_from'];end=r['applicable_until']
        if not date:
            # A question without a date: the dates of the edition decide nothing, and the reply names them.
            state='unknown'
            r['applicability_reason']=('the question names no date'+(f"; the edition applies from {start}" if start else '')
                                       +(f"; the edition applies until {end}" if end else ''))
        elif (start and date<start) or (end and date>end):state='not_applicable'
        elif start and a.scope==r['scope']:state='applicable'
        else:state='unknown'
        r['applicability']=state
        if a.applicability and a.applicability!=state:continue
        if a.method=='exact' and a.term and a.term not in [r[k] for k in ('statement_id','document_id','edition_id','section_id')] and r['statement_id'] not in aliases:continue
        if a.method=='vector':
            if scores[i]<=0:continue
            r['score']=scores[i]
        answer.append(r)
    if bm25:
        return answer
    return sorted(answer,key=lambda r:(-r.get('score',0),r['statement_id']))


def exchange(db):
    verify_common(db)
    extended = db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_revision'").fetchone()
    for table in TABLES + (RESOURCE_TABLES if extended else ()):
        columns=db.execute(f'PRAGMA table_info({table})').fetchall()
        if not columns and table=='source_representation':continue
        keys=[c['name'] for c in columns if c['pk']]
        # The exchange records hold the content columns: the row time columns stay out.
        for row in db.execute(f"SELECT {','.join(content_columns(db,table))} FROM {table} ORDER BY {','.join(keys)}"):
            yield table,dict(row),keys
    if merge_receipt_contract(db):
        # A merged database needs its receipt: verify_common reads it.
        for row in db.execute('SELECT * FROM kb_merge_receipt ORDER BY version'):
            yield 'kb_merge_receipt',dict(row),['version']


def require_no_copy(path,file):
    """Stop before the first byte when the records of file belong to a knowledge base that has its database file already: a file in
    a knowledge base folder of this checkout, of the data checkout, or beside path or file."""
    from mcp_catalog import launch_paths
    from one_database import file_of, neighbours
    path=path.absolute()
    if path.exists():
        return
    with file.open(encoding='utf-8') as stream:
        keys={(row['table'],row['fields'][column]) for row in map(json.loads,stream)
              for column in [dict(source_document='document_id',source_statement='statement_id').get(row.get('table'))] if column}
    try:
        data=launch_paths(None,None)[1]
    except (ValueError,OSError):        # a damaged binding: the other folders remain
        data=None
    found=keys and file_of(keys,neighbours(ROOT,*([data/'kb'] if data else []),path.parent,path.parent.parent,file.absolute().parent))
    if found:
        raise ValueError(f'{path}: the command writes no second database file of a knowledge base. The records belong to the existing file {found}')


def main():
    from collection_store import lock_option,lock_wait,name_unread,require_writer
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',type=Path,required=True,help='database file')
    sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('find');q.add_argument('term',nargs='?',default='')
    q.add_argument('--method',choices=['exact','keyword','phrase','vector'],default='keyword')
    for k in ('subject','publisher','edition','source','kind','discipline','publication-type','as-of','scope','applicability'):
        q.add_argument('--'+k)
    q.add_argument('--latest',action='store_true')
    sub.add_parser('links').add_argument('id')
    sub.add_parser('reindex')
    sub.add_parser('jsonl');sub.add_parser('triples')
    sub.add_parser('restore').add_argument('file',type=Path)
    lock_option(p)
    a=p.parse_args()
    if a.cmd in ('restore','reindex'):
        require_writer(a.db)
    else:
        name_unread(a.db)
    if a.cmd=='restore':
        from one_database import require_only
        require_only(a.db,command='kb/catalog.py --db {found} restore FILE')
        require_no_copy(a.db,a.file)
    if a.cmd in ('restore','reindex'):
        from one_database import open_writer
        db=open_writer(a.db,a.lock_seconds,create=True)
    else:
        db=sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True,timeout=lock_wait(a.lock_seconds))
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    if a.cmd!='restore' or db.execute("SELECT 1 FROM sqlite_schema WHERE type='table'").fetchone():
        public_only(db)
    if a.cmd=='find':print(json.dumps(query(db,a),indent=2,ensure_ascii=False))
    elif a.cmd=='links':
        rows=db.execute("""SELECT subject_id,predicate,object_id,x.scope,c.section_id,c.locator,c.url
          FROM statement_relationship x JOIN citation_path c ON x.object_id=c.statement_id
          WHERE ? IN (subject_id,object_id) ORDER BY subject_id,predicate,object_id""",(a.id,))
        print(json.dumps([dict(r) for r in rows],indent=2))
    elif a.cmd=='reindex':
        with db:
            db.execute('BEGIN IMMEDIATE')
            rebuild_index(db)
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_revision'").fetchone():
                rebuild_resource_index(db)
        print(json.dumps({'indexed':db.execute('SELECT count(*) FROM statement_fts').fetchone()[0]}))
    elif a.cmd=='restore':
        db.executescript((ROOT/'schema.sql').read_text())
        add_time_columns(db)
        allow_empty_kinds(db)
        with db,a.file.open() as stream:
            db.execute("BEGIN")
            db.execute("PRAGMA defer_foreign_keys=ON")
            has_resources=bool(db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_revision'").fetchone())
            for line in stream:
                row=json.loads(line);t=row['table']
                if t in RESOURCE_TABLES and not has_resources:
                    for ddl in (ROOT/'resources.sql').read_text().split(';'):
                        if ddl.strip():db.execute(ddl)
                    has_resources=True
                if t=='kb_merge_receipt':
                    if not merge_receipt_contract(db):db.execute(MERGE_RECEIPT)
                    db.execute(f"INSERT INTO kb_merge_receipt({','.join(row['fields'])}) VALUES({','.join('?'*len(row['fields']))})",
                               tuple(row['fields'].values()))
                    continue
                if t not in TABLES+RESOURCE_TABLES:raise ValueError('unknown table')
                if t=='source_representation':db.execute((ROOT/'source_representation.sql').read_text())
                cols=content_columns(db,t)
                insert(db,t,tuple(row['fields'][c] for c in cols))
            rebuild_index(db)
            if has_resources:
                verify_common(db)
                rebuild_resource_index(db)
    else:
        def iri(t,values):
            return '<urn:engineering-pilot:'+t+':'+':'.join(quote(str(v),safe='') for v in values)+'>'
        for t,row,keys in exchange(db):
            if a.cmd=='jsonl':
                print(json.dumps(dict(table=t,fields=row),sort_keys=True,ensure_ascii=False));continue
            subject=iri(t,[row[k] for k in keys])
            refs={}
            groups={}
            for f in db.execute(f'PRAGMA foreign_key_list({t})'):
                groups.setdefault((f['id'],f['table']),[]).append((f['seq'],f['from']))
            for (_,dest),fields in groups.items():
                names=[k for _,k in sorted(fields)]
                if all(row[k] is not None for k in names):
                    print(subject,iri('relation',[t,'+'.join(names)]),iri(dest,[row[k] for k in names]),'.')
            for k,v in row.items():
                if v is not None:print(subject,iri('field',[t,k]),json.dumps(str(v),ensure_ascii=False),'.')


if __name__=='__main__':
    try:
        main()
    except ValueError as exc:
        from collection_store import StoreFault
        if isinstance(exc,StoreFault):      # the writer of the collection, before or under the lock
            raise SystemExit(str(exc)) from None
        raise
    except sqlite3.OperationalError as exc:
        if 'no such module: fts5' in str(exc):
            raise SystemExit('SQLite FTS5 is required for BM25 indexing and ranked search.')
        if 'no such table: statement_fts' in str(exc):
            raise SystemExit('Missing BM25 index. Run catalog.py --db DATABASE reindex.')
        raise

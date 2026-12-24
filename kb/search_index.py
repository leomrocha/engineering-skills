"""Derived SQLite FTS5 indexes for bounded search over read-only catalog databases."""
from __future__ import annotations

import hashlib
import argparse
import difflib
import json
from contextlib import closing, contextmanager, nullcontext
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import unicodedata
from fnmatch import fnmatchcase

from catalog_ranking import UNSPACED_SCRIPT
from file_cache import file_value

INDEX_VERSION = "6"
# A search on a stale index reads the changed records again. Above this count the search scans the source instead.
CHANGED_RECORDS = 20_000
# A changed row can carry a time that is a little older than the file time of the last build.
CHANGE_MARGIN = 60
KINDS = {"statement", "passage", "fact", "resource", "media"}
FIELDS = ("identifier", "title", "body", "alias", "subject")
ANNOTATION_STATUSES = {'source_reported','measured','calculated','assumed','verified','unresolved','unknown'}


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).split())


def _cache_path(source: Path) -> Path:
    root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "engineering-skills" / "kb-search"
    digest = hashlib.sha256(str(source.resolve()).encode()).hexdigest()[:24]
    return root / (digest + ".sqlite3")


def _source_token(db: sqlite3.Connection) -> str:
    filename = db.execute("PRAGMA database_list").fetchone()[2]
    if not filename or filename == ":memory:":
        return "memory"
    path = Path(filename)
    stat = path.stat()
    wal=Path(str(path)+'-wal')
    wal_stat=wal.stat() if wal.exists() else None
    wal_token='' if wal_stat is None else f'{wal_stat.st_size}:{wal_stat.st_mtime_ns}'
    return f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{wal_token}:{db.execute('PRAGMA schema_version').fetchone()[0]}"


def _schema(db: sqlite3.Connection) -> None:
    db.executescript("""
      CREATE TABLE IF NOT EXISTS search_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS search_meta(
        rowid INTEGER PRIMARY KEY,kind TEXT NOT NULL,ident TEXT NOT NULL,revision INTEGER,
        language TEXT NOT NULL DEFAULT '',subject TEXT NOT NULL DEFAULT '',media_type TEXT NOT NULL DEFAULT '',
        annotations TEXT NOT NULL DEFAULT '');
      CREATE INDEX IF NOT EXISTS search_meta_identity ON search_meta(kind,ident,revision);
      CREATE INDEX IF NOT EXISTS search_meta_ident ON search_meta(ident,kind,revision);
      CREATE INDEX IF NOT EXISTS search_meta_language ON search_meta(language,kind);
      CREATE INDEX IF NOT EXISTS search_meta_subject ON search_meta(subject,kind);
      CREATE TABLE IF NOT EXISTS search_quantity(
        rowid INTEGER NOT NULL,name TEXT NOT NULL,value_numeric REAL,range_lower REAL,range_upper REAL,
        unit TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(rowid,name,value_numeric,range_lower,range_upper,unit,status));
      CREATE INDEX IF NOT EXISTS search_quantity_name_unit_value ON search_quantity(name,unit,value_numeric,status,rowid);
      CREATE INDEX IF NOT EXISTS search_quantity_name_unit_range ON search_quantity(name,unit,range_upper,range_lower,status,rowid);
      CREATE INDEX IF NOT EXISTS search_quantity_unit_value ON search_quantity(unit,value_numeric,name,status,rowid);
      CREATE INDEX IF NOT EXISTS search_quantity_unit_range ON search_quantity(unit,range_upper,range_lower,name,status,rowid);
      CREATE TABLE IF NOT EXISTS search_annotation_facet(
        rowid INTEGER NOT NULL,key TEXT NOT NULL,value TEXT NOT NULL,PRIMARY KEY(rowid,key,value));
      CREATE INDEX IF NOT EXISTS search_annotation_facet_lookup ON search_annotation_facet(key,value,rowid);
      CREATE TABLE IF NOT EXISTS search_refresh_seen(doc_key TEXT PRIMARY KEY);
      CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
        identifier,title,body,alias,subject,tokenize='unicode61 remove_diacritics 2');
      CREATE VIRTUAL TABLE IF NOT EXISTS search_tri USING fts5(
        identifier,title,body,alias,subject,tokenize='trigram');
      CREATE TABLE IF NOT EXISTS search_alias(alias TEXT NOT NULL,language TEXT NOT NULL,
        kind TEXT NOT NULL,ident TEXT NOT NULL,revision INTEGER,normalized TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS search_alias_exact ON search_alias(normalized,language,kind,ident);
      CREATE INDEX IF NOT EXISTS search_alias_target ON search_alias(kind,ident,revision,normalized);
      CREATE VIRTUAL TABLE IF NOT EXISTS search_vocab USING fts5vocab(search_fts,'row');
      CREATE TABLE IF NOT EXISTS search_term(term TEXT PRIMARY KEY,documents INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS search_source_row(source_table TEXT NOT NULL,value TEXT NOT NULL,time TEXT NOT NULL,
        count INTEGER NOT NULL,PRIMARY KEY(source_table,value,time)) WITHOUT ROWID;
    """)
    columns={row[1] for row in db.execute('PRAGMA table_info(search_meta)')}
    if 'media_type' not in columns:
        db.execute("ALTER TABLE search_meta ADD COLUMN media_type TEXT NOT NULL DEFAULT ''")
    if 'annotations' not in columns:
        db.execute("ALTER TABLE search_meta ADD COLUMN annotations TEXT NOT NULL DEFAULT ''")


def _documents(source: sqlite3.Connection, only: dict | None = None):
    """Yield the search document of each record. only gives the record IDs of each kind that the caller needs."""
    def chosen(kind, column):
        return '' if only is None else f' WHERE {column} IN (SELECT value FROM json_each(?)) '

    def values(kind):
        return () if only is None else (json.dumps(sorted(only.get(kind, ()))),)

    def needed(kind):
        return only is None or bool(only.get(kind))

    tables = {r[0] for r in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    empty="SELECT NULL AS statement_id,'' AS labels,'' AS languages WHERE 0"
    alias_rows=("SELECT statement_id,group_concat(label,char(31)) AS labels,"
                "group_concat(language,',') AS languages FROM (SELECT statement_id,label,language "
                "FROM term_alias ORDER BY statement_id,label,language) GROUP BY statement_id" if 'term_alias' in tables else empty)
    if {'statement_subject','subject'} <= tables:
        subject_sources="SELECT ss.statement_id,s.name AS label FROM statement_subject ss JOIN subject s USING(subject_id)"
        if 'subject_alias' in tables:
            subject_sources+=" UNION ALL SELECT ss.statement_id,a.label FROM statement_subject ss JOIN subject_alias a USING(subject_id)"
        subject_rows=("SELECT statement_id,group_concat(label,char(31)) AS labels,'' AS languages FROM ("+
                      subject_sources+") GROUP BY statement_id")
    else:
        subject_rows=empty
    def unpack_labels(value, language=''):
        return [(label,language) for label in (value or '').split(chr(31)) if label]
    if "source_statement" in tables and needed("statement"):
        query=("SELECT t.statement_id,t.statement_text,t.statement_kind,t.scope,t.limits,"
               "a.labels,a.languages,s.labels FROM source_statement t "
               "LEFT JOIN ("+alias_rows+") a USING(statement_id) LEFT JOIN ("+subject_rows+") s USING(statement_id) "+
               chosen("statement","t.statement_id")+"ORDER BY t.statement_id")
        for ident, text, statement_kind, scope, limits, alias_labels, languages, subject_labels in source.execute(query,values("statement")):
            labels=unpack_labels(alias_labels)
            subject_text=' '.join(label for label,_ in unpack_labels(subject_labels))
            yield ("statement", ident, None, ",".join(sorted({lang for lang in (languages or '').split(',') if lang})), subject_text,
                   ident, statement_kind or "", " ".join(str(v) for v in (text, scope, limits) if v),
                   " ".join(label for label, _ in labels), subject_text, labels, "")
    if "src_source_passage" in tables and needed("passage"):
        query=("SELECT p.passage_id,p.statement_id,p.locator,p.summary,a.labels,a.languages,s.labels "
               "FROM src_source_passage p LEFT JOIN ("+alias_rows+") a ON a.statement_id=p.statement_id "
               "LEFT JOIN ("+subject_rows+") s ON s.statement_id=p.statement_id "+
               chosen("passage","p.passage_id")+"ORDER BY p.passage_id")
        for ident, statement_id, locator, summary, alias_labels, languages, subject_labels in source.execute(query,values("passage")):
            labels=unpack_labels(alias_labels)
            subject_text=' '.join(label for label,_ in unpack_labels(subject_labels))
            yield ("passage", ident, None, ",".join(sorted({lang for lang in (languages or '').split(',') if lang})), subject_text,
                   ident, "", " ".join(str(v) for v in (summary,locator,statement_id) if v),
                   " ".join(label for label,_ in labels), subject_text, labels, "")
    if "kb_fact" in tables and needed("fact"):
        fact_columns={row[1] for row in source.execute('PRAGMA table_info(kb_fact)')}
        annotation_column='f.annotations' if 'annotations' in fact_columns else "''"
        parameters=values("fact")
        if not {"kb_meaning", "kb_meaning_form", "kb_lexical_form"} <= tables:
            forms=empty.replace('statement_id','entity_id')
        elif only is None:
            forms=("SELECT m.entity_id,group_concat(lf.written_form,char(31)) AS labels,"
                   "group_concat(lf.language,',') AS languages FROM kb_meaning m "
                   "JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form lf USING(form_id) GROUP BY m.entity_id")
        else:
            # The forms of the requested facts only. The order of the labels equals the order of the query for all facts,
            # and CROSS JOIN keeps the planner from a scan of every written form.
            entities=json.dumps(sorted({entity for row in source.execute(
                "SELECT subject,object FROM kb_fact"+chosen("fact","fact_id"),parameters) for entity in row if entity}))
            parameters=(entities,entities,*parameters)
            forms=("SELECT entity_id,group_concat(written_form,char(31)) AS labels,group_concat(language,',') AS languages "
                   "FROM (SELECT m.entity_id,lf.written_form,lf.language FROM kb_meaning m "
                   "CROSS JOIN kb_meaning_form mf USING(meaning_id) CROSS JOIN kb_lexical_form lf USING(form_id) "
                   "WHERE m.entity_id IN (SELECT value FROM json_each(?)) "
                   "ORDER BY m.entity_id,mf.meaning_id,mf.form_id) GROUP BY entity_id")
        query=("SELECT f.fact_id,f.subject,f.predicate,f.object,f.language,v.labels,v.languages,"
               "o.labels,o.languages,"+annotation_column+" FROM kb_fact f LEFT JOIN ("+forms+") v ON v.entity_id=f.subject "
               "LEFT JOIN ("+forms+") o ON o.entity_id=f.object "+
               chosen("fact","f.fact_id")+"ORDER BY f.fact_id")
        from annotation_schema import public_annotations
        for ident, subject, predicate, obj, lang, form_labels, form_languages, object_labels, object_languages, raw_annotations in source.execute(query,parameters):
            labels=unpack_labels(form_labels,lang or '')+unpack_labels(object_labels,lang or '')
            langs=",".join(sorted({x for values in (form_languages,object_languages)
                                   for x in (values or '').split(',') if x} | ({lang} if lang else set())))
            annotations=public_annotations(raw_annotations)
            encoded=json.dumps(annotations,ensure_ascii=False,sort_keys=True,separators=(',',':')) if annotations else ''
            annotation_text=' '.join(str(annotations[key]) for key in sorted(annotations)) if annotations else ''
            yield ("fact", ident, None, langs, subject or "", ident, "", " ".join(
                str(v) for v in (subject,predicate,obj,annotation_text) if v), " ".join(x for x,_ in labels), subject or "", labels, "", encoded)
    if "resource_revision" in tables and needed("resource"):
        details=("SELECT resource_id,revision,group_concat(property_value,' ') AS detail FROM resource_detail "
                 "GROUP BY resource_id,revision" if 'resource_detail' in tables else
                 "SELECT NULL AS resource_id,NULL AS revision,'' AS detail WHERE 0")
        query=("SELECT r.resource_id,r.revision,r.title,r.goal,r.scope,r.kind,r.statement_id,s.statement_text,"
               "a.labels,a.languages,subjects.labels,d.detail FROM resource_revision r "
               "JOIN source_statement s USING(statement_id) LEFT JOIN ("+alias_rows+") a USING(statement_id) "
               "LEFT JOIN ("+subject_rows+") subjects USING(statement_id) LEFT JOIN ("+details+") d "
               "USING(resource_id,revision) "+chosen("resource","r.resource_id")+"ORDER BY r.resource_id,r.revision")
        for ident, revision, title, goal, scope, kind, statement_id, statement, alias_labels, languages, subject_labels, detail in source.execute(query,values("resource")):
            labels=unpack_labels(alias_labels)
            subject_text=' '.join(label for label,_ in unpack_labels(subject_labels))
            yield ("resource", ident, revision, ",".join(sorted({lang for lang in (languages or '').split(',') if lang})),
                   subject_text, ident, title or "", " ".join(str(v) for v in (goal,scope,kind,statement,detail) if v),
                   " ".join(label for label,_ in labels), subject_text, labels, "")
    if {'media_reference','media_segment'} <= tables and needed('media'):
        segment_rows=("SELECT media_reference_id,group_concat(text,' ') AS segments,"
                      "group_concat(language,',') AS languages FROM media_segment GROUP BY media_reference_id")
        query=("SELECT m.media_reference_id,m.revision,m.language,m.media_type,m.title,m.provider,m.record_id,"
               "m.canonical_uri,m.media_uri,m.source_page_uri,m.creator,m.license_name,m.license_uri,m.attribution,"
               "m.locator_json,m.metadata_json,s.segments,s.languages FROM media_reference m "
               "LEFT JOIN ("+segment_rows+") s USING(media_reference_id) "+
               chosen("media","m.media_reference_id")+"ORDER BY m.media_reference_id")
        for ident,revision,language,media_type,title,provider,record_id,canonical,media_uri,page_uri,creator,license_name,license_uri,attribution,locator,metadata,segments,segment_languages in source.execute(query,values("media")):
            langs=','.join(sorted({part for value in (language,segment_languages or '') for part in (value or '').split(',') if part}))
            body=' '.join(str(v) for v in (provider,record_id,canonical,media_uri,page_uri,creator,license_name,license_uri,attribution,locator,metadata,segments) if v)
            yield ("media",ident,revision,langs,"",ident,title or "",body,"","",[],media_type or "")


def _store_annotation_index(index: sqlite3.Connection, rowid: int, kind: str, annotations: str) -> None:
    if kind!='fact': return
    try: public=json.loads(annotations) if annotations else {}
    except (TypeError,ValueError): public={}
    quantities=(list(public.get('quantities',[]))+list(public.get('dimensions',[]))+
                list(public.get('operating_conditions',[])))
    for quantity in quantities:
        raw=quantity.get('value')
        value=float(raw) if type(raw) in (int,float) else None
        bounds=quantity.get('range')
        lower=float(bounds[0]) if isinstance(bounds,list) and len(bounds)==2 else None
        upper=float(bounds[1]) if isinstance(bounds,list) and len(bounds)==2 else None
        if value is not None or lower is not None:
            index.execute('INSERT OR IGNORE INTO search_quantity(rowid,name,value_numeric,range_lower,range_upper,unit,status) VALUES(?,?,?,?,?,?,?)',
                          (rowid,str(quantity['name']).casefold(),value,lower,upper,str(quantity.get('unit','')),str(quantity.get('status',''))))
    if public.get('unit'):
        for value in public.get('numbers',[]):
            if type(value) in (int,float):
                index.execute('INSERT OR IGNORE INTO search_quantity(rowid,name,value_numeric,range_lower,range_upper,unit,status) VALUES(?,?,?,?,?,?,?)',
                              (rowid,'',float(value),None,None,str(public['unit']),''))
    facets={'verification_status':public.get('verification_status'),
            'figure_role':public.get('figure_role'),
            'figure_type':public.get('figure',{}).get('type') if isinstance(public.get('figure'),dict) else None,
            'source_scope':public.get('source_scope'),
            'evidence_role':public.get('evidence_role'),
            'unresolved':'true' if ((isinstance(public.get('unresolved'),list) and public['unresolved']) or
                                    public.get('verification_status')=='unresolved') else 'false'}
    for axis in (public.get('axis'),public.get('axis_scope')):
        if isinstance(axis,str):
            facets.setdefault('axis',[]).append(axis)
    figure=public.get('figure')
    if isinstance(figure,dict) and isinstance(figure.get('axes'),list):
        for axis in figure['axes']:
            if isinstance(axis,dict):
                facets.setdefault('axis',[]).extend(value for value in (axis.get('axis'),axis.get('label')) if isinstance(value,str))
    for key,values in facets.items():
        for value in values if isinstance(values,list) else [values]:
            if isinstance(value,str) and value:
                index.execute('INSERT OR IGNORE INTO search_annotation_facet(rowid,key,value) VALUES(?,?,?)',
                              (rowid,key,value.casefold()))


def _index_rows(index: sqlite3.Connection, rows, trigrams: bool = True) -> int:
    index.execute('DELETE FROM search_refresh_seen')
    changed = 0
    for row in rows:
        kind, ident, revision, language, subject, identifier, title, body, alias, subject_text, labels, media_type = row[:12]
        annotations=row[12] if len(row)>12 else ''
        key=(kind,ident,revision)
        doc_key=f'{kind}\x1f{ident}\x1f{revision or ""}'
        index.execute('INSERT OR IGNORE INTO search_refresh_seen VALUES(?)',(doc_key,))
        language_norm=','.join(sorted({_normalize(part) for part in language.split(',') if part}))
        subject_norm=_normalize(subject)
        fields=tuple(_normalize(str(value)) for value in (identifier,title,body,alias,subject_text))
        annotations=annotations or ''
        values=(language_norm,subject_norm,media_type or '',annotations,*fields)
        old=index.execute('SELECT m.language,m.subject,m.media_type,m.annotations,f.identifier,f.title,f.body,f.alias,f.subject '
                          'FROM search_meta m JOIN search_fts f ON f.rowid=m.rowid '
                          'WHERE m.kind=? AND m.ident=? AND m.revision IS ?',key).fetchone()
        if old is not None and tuple(old)==values:
            prior=index.execute("SELECT rowid FROM search_meta WHERE kind=? AND ident=? AND revision IS ?",key).fetchone()
            _store_annotation_index(index,prior[0],kind,annotations)
            continue
        prior=index.execute("SELECT rowid FROM search_meta WHERE kind=? AND ident=? AND revision IS ?",key).fetchone()
        if prior:
            index.execute("DELETE FROM search_quantity WHERE rowid=?",(prior[0],))
            index.execute("DELETE FROM search_annotation_facet WHERE rowid=?",(prior[0],))
            index.execute("DELETE FROM search_fts WHERE rowid=?",(prior[0],))
            index.execute("DELETE FROM search_tri WHERE rowid=?",(prior[0],))
            index.execute("DELETE FROM search_meta WHERE rowid=?",(prior[0],))
            index.execute("DELETE FROM search_alias WHERE kind=? AND ident=? AND revision IS ?",key)
        rowid=index.execute("INSERT INTO search_meta(kind,ident,revision,language,subject,media_type,annotations) VALUES(?,?,?,?,?,?,?)",
                            (kind,ident,revision,language_norm,subject_norm,media_type or '',annotations)).lastrowid
        _store_annotation_index(index,rowid,kind,annotations)
        index.execute("INSERT INTO search_fts(rowid,identifier,title,body,alias,subject) VALUES(?,?,?,?,?,?)",(rowid,*fields))
        if trigrams: index.execute("INSERT INTO search_tri(rowid,identifier,title,body,alias,subject) VALUES(?,?,?,?,?,?)",(rowid,*fields))
        for label, lang in labels:
            index.execute("INSERT INTO search_alias VALUES(?,?,?,?,?,?)",
                          (label,lang,kind,ident,revision,_normalize(label)))
        changed+=1
    stale=index.execute('SELECT rowid,kind,ident,revision FROM search_meta m WHERE NOT EXISTS '
                        '(SELECT 1 FROM search_refresh_seen s WHERE s.doc_key='
                        '(m.kind||char(31)||m.ident||char(31)||coalesce(m.revision,\'\')))')
    while batch:=stale.fetchmany(500):
        for rowid,kind,ident,revision in batch:
            index.execute('DELETE FROM search_quantity WHERE rowid=?',(rowid,))
            index.execute('DELETE FROM search_annotation_facet WHERE rowid=?',(rowid,))
            index.execute('DELETE FROM search_fts WHERE rowid=?',(rowid,))
            index.execute('DELETE FROM search_tri WHERE rowid=?',(rowid,))
            index.execute('DELETE FROM search_meta WHERE rowid=?',(rowid,))
            index.execute('DELETE FROM search_alias WHERE kind=? AND ident=? AND revision IS ?',(kind,ident,revision))
            changed+=1
    return changed


def build_index(source_path: str | Path, index_path: str | Path | None = None) -> dict:
    """Explicit offline writer for a disposable search-index sidecar."""
    source_path=Path(source_path).resolve(strict=True)
    target=Path(index_path).resolve() if index_path else _cache_path(source_path)
    target.parent.mkdir(parents=True,exist_ok=True)
    source=sqlite3.connect(source_path.as_uri()+'?mode=ro',uri=True,timeout=5)
    source.execute('PRAGMA query_only=ON')
    token=_source_token(source)
    index=sqlite3.connect(target,timeout=5)
    try:
        # A completed cache must open with mode=ro from a read-only directory.
        # WAL readers may need to create or update -shm beside the database, so
        # keep the cache in SQLite's single-file rollback-journal mode.
        mode=index.execute('PRAGMA journal_mode').fetchone()[0].casefold()
        if mode=='wal':
            checkpoint=index.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
            if checkpoint and checkpoint[0]:
                raise sqlite3.OperationalError('search cache WAL checkpoint is busy')
            mode=index.execute('PRAGMA journal_mode=DELETE').fetchone()[0].casefold()
        elif mode!='delete':
            mode=index.execute('PRAGMA journal_mode=DELETE').fetchone()[0].casefold()
        if mode!='delete':
            raise sqlite3.OperationalError('search cache could not enter DELETE journal mode')
        _schema(index)
        index.execute('BEGIN IMMEDIATE')
        state=dict(index.execute('SELECT key,value FROM search_state'))
        if state.get('version')==INDEX_VERSION and state.get('source')==token:
            index.rollback()
            index.close()
            index=None
            if any(Path(str(target)+suffix).exists() for suffix in ('-wal','-shm')):
                raise sqlite3.OperationalError('search cache retained a WAL sidecar')
            return dict(source=str(source_path),index=str(target),changed_documents=0,status='current')
        # The row times come before the documents, so a row that changes during the build differs from its stored time.
        index.execute('DELETE FROM search_source_row')
        for table,column in SOURCE_ROWS:
            index.executemany('INSERT INTO search_source_row VALUES(?,?,?,?)',
                              ((table,*row) for row in _row_times(source,table,column)))
        index.execute("INSERT OR REPLACE INTO search_state VALUES('source_rows','1')")
        changed=_index_rows(index,_documents(source))
        index.execute('DELETE FROM search_term')
        index.execute('INSERT INTO search_term SELECT term,doc FROM search_vocab')
        after=_source_token(source)
        index.execute("INSERT OR REPLACE INTO search_state VALUES('version',?)",(INDEX_VERSION,))
        index.execute("INSERT OR REPLACE INTO search_state VALUES('source',?)",
                      ((token if token==after else 'stale:'+token),))
        index.commit()
        index.close()
        index=None
        # SQLite removes these after a successful WAL checkpoint and journal
        # mode transition. Never unlink them manually: another reader may own
        # an open descriptor if migration could not acquire the required lock.
        for suffix in ('-wal','-shm'):
            if Path(str(target)+suffix).exists():
                raise sqlite3.OperationalError('search cache retained a WAL sidecar')
        return dict(source=str(source_path),index=str(target),changed_documents=changed,
                    status='ready' if token==after else 'source_changed_during_build')
    except Exception:
        if index is not None:
            index.rollback()
        raise
    finally:
        if index is not None:
            index.close()
        source.close()


def _open_index(source: sqlite3.Connection, stale: bool=False):
    """Open the search index of a source. stale=True also returns an index that is older than its source."""
    filename=source.execute("PRAGMA database_list").fetchone()[2]
    if not filename or filename==":memory:": return None,'missing'
    index=None
    try:
        target=_cache_path(Path(filename))
        if not target.is_file(): return None,'missing'
        index=sqlite3.connect(target.as_uri()+'?mode=ro',uri=True,timeout=1)
        index.execute('PRAGMA query_only=ON')
        journal_mode=index.execute('PRAGMA journal_mode').fetchone()[0].casefold()
        if journal_mode!='delete' or any(Path(str(target)+suffix).exists() for suffix in ('-wal','-shm')):
            index.close();return None,'unavailable'
        state=dict(index.execute('SELECT key,value FROM search_state'))
        if state.get('version')!=INDEX_VERSION: index.close();return None,'stale'
        if state.get('source')!=_source_token(source):
            if stale: return index,'stale'
            index.close();return None,'stale'
        return index,'ready'
    except (OSError,sqlite3.Error):
        if index is not None: index.close()
        return None,'unavailable'


def _fts_query(term: str, mode: str):
    term=term.replace('\0',' ')        # SQLite reads a query text up to its first NUL character
    if mode=='question':
        # Any subject word of a question. BM25 puts the records with more of the words first.
        from discovery import question_match
        return 'fts',question_match(None,term,set())[0]
    # The index stores normalized text. A query word needs the same form, for example without a voiced sound mark.
    raw=_normalize(term)
    if mode=='exact': return 'exact',_normalize(raw)
    if mode=='phrase':
        phrase=raw[1:-1] if len(raw)>=2 and raw[0]==raw[-1]=='"' else raw
        return 'fts','"'+phrase.replace('"','""')+'"'
    if mode=='prefix':
        words=re.findall(r"[^\W_]+",raw,re.UNICODE)
        return 'fts',' AND '.join('"'+w.replace('"','""')+'"*' for w in words)
    if mode=='wildcard':
        patterns=[part for part in raw.split() if part]
        if patterns and all(re.fullmatch(r'[^*?%_]+\*',part) for part in patterns):
            words=[part[:-1] for part in patterns]
            return 'fts',' AND '.join('"'+word.replace('"','""')+'"*' for word in words)
    # The trigram index holds runs of three characters. A shorter text needs a scan of the indexed texts.
    if mode=='substring': return ('trigram','"'+raw.replace('"','""')+'"') if len(raw)>=3 else ('scan' if raw else 'none',raw)
    if mode=='wildcard':
        runs=[run.strip() for run in re.findall(r"[^*?%_]+",raw) if run.strip()]
        longest=max(runs,key=len,default='')
        return ('trigram','"'+_normalize(longest).replace('"','""')+'"') if len(longest)>=3 else ('scan' if longest else 'none',longest)
    words=re.findall(r"[^\W_]+",raw,re.UNICODE)
    if mode=='runs':
        # Words of a script without spaces are parts of a longer run. The trigram index finds each part.
        long=[word for word in words if len(word)>=3]
        return ('trigram' if long else 'scan' if words else 'none'),' AND '.join('"'+word+'"' for word in long or words)
    # A repeated word changes no match. A long text repeats many words, and each repetition costs one more read.
    if len(term)>512: words=list(dict.fromkeys(words))
    return 'fts',' AND '.join('"'+w.replace('"','""')+'"' for w in words)


def _edit_distance_one_transposition(left: str, right: str) -> int:
    """Return optimal-string-alignment distance for one adjacent transposition."""
    if len(left) > len(right):
        left, right = right, left
    previous_previous = None
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            value = min(current[j - 1] + 1, previous[j] + 1,
                        previous[j - 1] + (a != b))
            if (previous_previous is not None and i > 1 and j > 1
                    and a == right[j - 2] and left[i - 2] == b):
                value = min(value, previous_previous[j - 2] + 1)
            current.append(value)
        previous_previous, previous = previous, current
    return previous[-1]


def _letters(word: str) -> int:
    mask = 0
    for letter in set(word):
        mask |= 1 << (ord(letter) % 61)
    return mask


def _vocabulary(index: sqlite3.Connection) -> list:
    return [(term, len(term), _letters(term)) for term, in index.execute('SELECT term FROM search_term ORDER BY term')]


def _typo_query(vocabularies, term: str, cancel_event=None) -> str:
    """Map each query word to its nearest spellings in the whole vocabularies of the indexes."""
    alternatives = []
    for word in dict.fromkeys(re.findall(r"[^\W_]+", _normalize(term), re.UNICODE)):
        if len(word) < 4:
            alternatives.append([word])
            continue
        maximum = 1 if len(word) <= 5 else 2
        letters, near = _letters(word), {}
        for vocabulary in vocabularies:
            if cancel_event is not None and cancel_event.is_set():
                return ''
            for candidate, length, mask in vocabulary:
                # One edit changes the length by one at most, and the set of letters by two at most.
                if abs(length - len(word)) <= maximum and (mask ^ letters).bit_count() <= 2 * maximum:
                    distance = _edit_distance_one_transposition(word, candidate)
                    if distance <= maximum:
                        near[candidate] = distance
        if not near:
            return ''
        minimum = min(near.values())
        alternatives.append(sorted(candidate for candidate, distance in near.items() if distance == minimum))
    return ' AND '.join('(' + ' OR '.join('"' + word.replace('"', '""') + '"' for word in words) + ')'
                        for words in alternatives)


def validate_annotation_filters(value):
    if not isinstance(value,dict): raise ValueError('annotation_filters must be an object')
    allowed={'quantity_name','unit','minimum','maximum','status','verification_status','figure_role','figure_type','axis','source_scope','unresolved','evidence_role'}
    if value.keys()-allowed: raise ValueError('unsupported annotation filter')
    text_keys={'quantity_name','unit','status','verification_status','figure_role','figure_type','axis','source_scope','evidence_role'}
    if any(not isinstance(value.get(key),str) or not value[key].strip() for key in text_keys if key in value):
        raise ValueError('annotation text filters must be nonempty strings')
    if any(value[key] not in ANNOTATION_STATUSES for key in ('status','verification_status') if key in value):
        raise ValueError('unsupported annotation status')
    import math
    for key in ('minimum','maximum'):
        bound=value.get(key)
        if key in value and (type(bound) not in (int,float) or not math.isfinite(bound)):
            raise ValueError('annotation bounds must be finite numbers')
    if 'minimum' in value and 'maximum' in value and value['minimum']>value['maximum']:
        raise ValueError('annotation minimum exceeds maximum')
    if value.keys() & {'minimum','maximum'} and not value.get('unit'):
        raise ValueError('numeric annotation bounds require an explicit unit')
    if 'unresolved' in value and type(value['unresolved']) is not bool:
        raise ValueError('unresolved must be boolean')
    return value


def _columns(db, table):
    return {row[1] for row in db.execute(f'PRAGMA table_info({table})')}


# The tables that a search document reads, each with the column that names the changed records.
SOURCE_ROWS = (('source_statement', 'statement_id'), ('src_source_passage', 'passage_id'), ('kb_fact', 'fact_id'),
               ('resource_revision', 'resource_id'), ('resource_detail', 'resource_id'),
               ('media_reference', 'media_reference_id'), ('media_segment', 'media_reference_id'),
               ('term_alias', 'statement_id'), ('statement_subject', 'statement_id'), ('subject', 'subject_id'),
               ('subject_alias', 'subject_id'), ('kb_meaning', 'entity_id'), ('kb_meaning_form', 'meaning_id'),
               ('kb_lexical_form', 'form_id'))


def _row_times(source, table, column):
    """Return (value of the column, time, count of rows) for a table with row times. A row without a time has ''."""
    if '_last_updated_at' not in _columns(source, table):
        return set()
    return {tuple(row) for row in source.execute(
        f"SELECT {column},coalesce(_last_updated_at,''),count(*) FROM {table} WHERE {column} IS NOT NULL GROUP BY 1,2")}


def _changed_values(source, tables, table, column, cutoff, built=None):
    """Return the values of a column in the rows of a table that changed after cutoff, or that carry no time.

    built holds the result of _row_times at the build. Each value with another time or another count of rows then counts
    as changed, for example after the removal of a row or after the write of a row with an earlier time.
    """
    if table not in tables:
        return set()
    if '_last_updated_at' not in _columns(source, table):
        return {row[0] for row in source.execute(f'SELECT {column} FROM {table}')} - {None}
    current = _row_times(source, table, column)
    changed = {value for value, changed_at, _ in current if not changed_at or changed_at >= cutoff}
    return changed if built is None else changed | {row[0] for row in current ^ built}


def _related(source, sql, values):
    return {row[0] for row in source.execute(sql, (json.dumps(sorted(values)),))} if values else set()


# The tables with one search document for each row, with the columns of its key.
RECORD_KEYS = {'statement': ('source_statement', 'statement_id,NULL'), 'passage': ('src_source_passage', 'passage_id,NULL'),
               'fact': ('kb_fact', 'fact_id,NULL'), 'resource': ('resource_revision', 'resource_id,revision'),
               'media': ('media_reference', 'media_reference_id,revision')}


class Changes:
    """The records that changed after the build of an index.

    memory is their index, gone holds the keys that the older index must not answer for, and count is their number.
    exact is False for an index without the row times of its build: it cannot show a removed alias, subject or written
    form, and a row that was written with an earlier time.
    """

    def __init__(self, memory, gone, count, exact):
        self.memory, self.gone, self.count, self.exact, self.lock = memory, gone, count, exact, threading.Lock()

    @contextmanager
    def reader(self, stopped=None):
        """The index in memory for one thread, or None when stopped() ends the wait.

        All requests share this connection. A progress handler needs the interpreter lock while another thread can hold it
        and wait for the connection, so two threads never use the connection at the same time."""
        while not self.lock.acquire(timeout=.05):
            if stopped is not None and stopped():
                yield None
                return
        try:
            if stopped is not None:
                self.memory.set_progress_handler(lambda: int(stopped()), 1000)
            yield self.memory
        finally:
            self.memory.set_progress_handler(None, 0)
            self.lock.release()


def _read_changes(source, index, token):
    """Index the records that changed after the build of an index, in memory.

    Return a Changes object, or None when the file is another file or when too many records changed.
    """
    parts = token.removeprefix('stale:').split(':')
    if parts[:2] != _source_token(source).split(':')[:2]:
        return None
    built = max(int(part) for part in (parts[3], parts[5] if len(parts) > 6 else '0'))
    cutoff = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(built / 1e9 - CHANGE_MARGIN))
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}

    rows = index.execute("SELECT 1 FROM search_state WHERE key='source_rows'").fetchone() is not None

    def changed(table, column):
        built = {tuple(row) for row in index.execute(
            'SELECT value,time,count FROM search_source_row WHERE source_table=?', (table,))} if rows else None
        return _changed_values(source, tables, table, column, cutoff, built)

    named = changed('term_alias', 'statement_id') | changed('statement_subject', 'statement_id')
    if 'statement_subject' in tables:
        named |= _related(source, 'SELECT statement_id FROM statement_subject WHERE subject_id IN '
                          '(SELECT value FROM json_each(?))', changed('subject', 'subject_id') | changed('subject_alias', 'subject_id'))
    only = {'statement': changed('source_statement', 'statement_id') | named,
            'passage': changed('src_source_passage', 'passage_id'), 'fact': changed('kb_fact', 'fact_id'),
            'resource': changed('resource_revision', 'resource_id') | changed('resource_detail', 'resource_id'),
            'media': changed('media_reference', 'media_reference_id') | changed('media_segment', 'media_reference_id')}
    if 'src_source_passage' in tables:
        only['passage'] |= _related(source, 'SELECT passage_id FROM src_source_passage WHERE statement_id IN '
                                    '(SELECT value FROM json_each(?))', named)
    if 'resource_revision' in tables:
        only['resource'] |= _related(source, 'SELECT resource_id FROM resource_revision WHERE statement_id IN '
                                     '(SELECT value FROM json_each(?))', only['statement'])
    if {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form', 'kb_fact'} <= tables:
        meanings = changed('kb_meaning_form', 'meaning_id') | _related(
            source, 'SELECT meaning_id FROM kb_meaning_form WHERE form_id IN (SELECT value FROM json_each(?))',
            changed('kb_lexical_form', 'form_id'))
        entities = changed('kb_meaning', 'entity_id') | _related(
            source, 'SELECT entity_id FROM kb_meaning WHERE meaning_id IN (SELECT value FROM json_each(?))', meanings)
        for column in ('subject', 'object'):
            only['fact'] |= _related(source, f'SELECT fact_id FROM kb_fact WHERE {column} IN '
                                     '(SELECT value FROM json_each(?))', entities)
    indexed = {tuple(row) for row in index.execute('SELECT kind,ident,revision FROM search_meta')}
    current = {(kind, *row) for kind, (table, columns) in RECORD_KEYS.items() if table in tables
               and (kind != 'media' or 'media_segment' in tables)
               and (kind != 'resource' or 'source_statement' in tables)
               for row in map(tuple, source.execute(f'SELECT {columns} FROM {table}'))}
    for kind, ident, _ in current - indexed:
        only[kind].add(ident)
    count = len({(kind, ident) for kind, idents in only.items() for ident in idents} | {key[:2] for key in indexed - current})
    if count > CHANGED_RECORDS:
        return None
    memory = sqlite3.connect(':memory:', check_same_thread=False)
    _schema(memory)
    # The trigrams cost most of the build time. A query for a part of a word scans these few records instead.
    _index_rows(memory, _documents(source, only), trigrams=False)
    memory.execute('INSERT INTO search_term SELECT term,doc FROM search_vocab')
    memory.commit()
    gone = (indexed - current) | {key for key in indexed if key[1] in only[key[0]]}
    return Changes(memory, frozenset(gone), count, rows)


def _open_layers(source):
    """Return the index of a source, its state and, for an older index, the changed records."""
    index, state = _open_index(source, stale=True)
    if state != 'stale' or index is None:
        return index, state, None
    try:
        row = index.execute("SELECT value FROM search_state WHERE key='source'").fetchone()
        token = row[0] if row else ''
        changes = file_value(source, 'changes ' + token, lambda db: _read_changes(db, index, token)) if token else None
    except (sqlite3.Error, ValueError, IndexError):
        changes = None
    if changes is None:
        index.close()
        return None, 'stale', None
    return index, state, changes


def read_changes(source):
    """Read the changed records of a source with an older index, so that the next query finds them in memory."""
    index = _open_layers(source)[0]
    if index is not None:
        index.close()


class Hits:
    """All matches of one query in one source, in their order. A row is (layer, row number, kind, ID, revision, score)."""

    def __init__(self, rows=(), mode='auto', term='', tokens=()):
        self.rows, self.mode, self.term, self.tokens = rows, mode, term, tokens

    def fields(self, source, rows):
        """Return the text fields and the names of the matched fields of some rows, by kind, ID and revision."""
        index, _, changes = _open_layers(source)
        if index is None:
            return {}
        literal = _normalize(self.term.replace('*', '').replace('?', ''))
        result = {}
        try:
            for layer, rowid, kind, ident, revision, _ in rows:
                if layer and changes is None:
                    continue
                with changes.reader() if layer else nullcontext(index) as texts:
                    values = texts.execute(
                        'SELECT identifier,title,body,alias,subject FROM search_fts WHERE rowid=?', (rowid,)).fetchone()
                if values is None:
                    continue
                matched = []
                for field, value in zip(FIELDS, values):
                    text = _normalize(value or '')
                    if text and (self.mode in {'substring', 'wildcard'} and literal in text
                                 or any(token in text for token in self.tokens)):
                        matched.append(field)
                result[kind, ident, revision] = dict(zip(FIELDS[1:], values[1:])), matched
        finally:
            index.close()
        return result


def _unit_forms(unit):
    """The spellings of a unit with each code point of ohm and of micro. The case stays."""
    forms=[unit]
    for pair in ('\u03a9\u2126','\u03bc\u00b5'):
        forms=[form.replace(old,new) for form in forms for old,new in (pair,pair[::-1])]
    return sorted({unit,*forms})


def _conditions(args, kinds, language, subject):
    """Return the SQL conditions on search_meta for the filters of a request, with their values."""
    filters=[]
    params=[]
    if kinds:
        filters.append('m.kind IN ('+','.join('?' for _ in kinds)+')');params.extend(kinds)
    if language: filters.append("(','||lower(m.language)||',') LIKE ?");params.append('%,'+language+',%')
    if subject: filters.append('m.subject LIKE ? COLLATE NOCASE');params.append('%'+subject+'%')
    media_types=args.get('media_types') or []
    if media_types:
        if any(value not in {'image','audio','video','document','drawing','transcript','other'} for value in media_types):
            raise ValueError('unsupported media type filter')
        filters.append("(m.kind!='media' OR m.media_type IN ("+','.join('?' for _ in media_types)+'))');params.extend(media_types)
    annotation_filters=args.get('annotation_filters') or {}
    if annotation_filters:
        filters.append("m.kind='fact'")
        for key in ('verification_status','figure_role','axis','source_scope','evidence_role'):
            if key in annotation_filters:
                filters.append("m.rowid IN (SELECT rowid FROM search_annotation_facet WHERE key=? AND value=?)")
                params.extend((key,annotation_filters[key].casefold()))
        if 'figure_type' in annotation_filters:
            filters.append("m.rowid IN (SELECT rowid FROM search_annotation_facet WHERE key='figure_type' AND value=?)")
            params.append(annotation_filters['figure_type'].casefold())
        if 'unresolved' in annotation_filters:
            filters.append("m.rowid IN (SELECT rowid FROM search_annotation_facet WHERE key='unresolved' AND value=?)")
            params.append('true' if annotation_filters['unresolved'] else 'false')
        quantity_keys={'quantity_name','unit','minimum','maximum','status'}
        if annotation_filters.keys() & quantity_keys:
            qclauses=[];qvalues=[]
            for key,column in (('quantity_name','name'),('unit','unit'),('status','status')):
                if key in annotation_filters:
                    forms=_unit_forms(annotation_filters[key]) if key=='unit' else [annotation_filters[key].casefold()]
                    qclauses.append('q.'+column+' IN ('+','.join('?' for _ in forms)+')')
                    qvalues.extend(forms)
            numeric=[];numeric_values=[]
            if 'minimum' in annotation_filters:
                numeric.append('(q.value_numeric>=? OR q.range_upper>=?)')
                numeric_values.extend((annotation_filters['minimum'],annotation_filters['minimum']))
            if 'maximum' in annotation_filters:
                numeric.append('(q.value_numeric<=? OR q.range_lower<=?)')
                numeric_values.extend((annotation_filters['maximum'],annotation_filters['maximum']))
            qclauses.extend(numeric);qvalues.extend(numeric_values)
            filters.append('m.rowid IN (SELECT q.rowid FROM search_quantity q WHERE '+' AND '.join(qclauses)+')')
            params.extend(qvalues)
    return filters,params


def _omitted_words(rows,layers,reader,changed,term,filters,params):
    """Return the subject words of a search for all words when a record holds only some of them. None: an index is absent."""
    from discovery import question_match
    match,subject,_=question_match(None,term.replace('\0',' '),set())
    if not match: return []
    known={(row[0],row[1]) for row in rows}
    sql=('SELECT m.rowid,m.kind,m.ident,m.revision FROM search_fts JOIN search_meta m ON m.rowid=search_fts.rowid '
         'WHERE search_fts MATCH ?'+''.join(' AND '+item for item in filters))
    for number in layers:
        with reader(number) as layer:
            if layer is None: return None
            for row in layer.execute(sql,(match,*params)):
                if (number,row[0]) not in known and not (
                        number==0 and changed is not None and tuple(row[1:]) in changed.gone): return subject
    return []


def match_keys(source: sqlite3.Connection, alias: str, args: dict, deadline: float | None = None, *, changes: bool = False):
    """Return every match of a query as Hits, and the state of the source. No count limits the matches.

    changes=True also answers from an index that is older than its source, together with the changed records.
    """
    started=time.monotonic()
    validate_annotation_filters(args.get('annotation_filters',{}))
    index,state,changed=_open_layers(source) if changes else (*_open_index(source),None)
    if index is None:
        return Hits(),dict(kb=alias,index=state,count=0,reason='search index is '+state)
    cancel_event=args.get('_cancel_event')
    stopped=lambda: bool((deadline is not None and time.monotonic()>deadline) or
                         (cancel_event is not None and cancel_event.is_set()))
    def failed(reason=None):
        cancelled=cancel_event is not None and cancel_event.is_set()
        return Hits(),dict(kb=alias,index='cancelled' if cancelled else 'unavailable' if reason else 'deadline-exceeded',
                           outcome='incomplete',count=0,has_more=False,
                           reason='search cancelled' if cancelled else reason or 'search deadline reached',
                           elapsed_ms=(time.monotonic()-started)*1000)
    index.set_progress_handler(lambda: int(stopped()),1000)
    def reader(number):
        return changed.reader(stopped) if number else nullcontext(index)
    layers=[0] if changed is None else [0,1]
    try:
        if stopped(): return failed()
        mode=args.get('mode','auto');term=args.get('term','')
        if mode not in {'auto','exact','phrase','prefix','substring','wildcard','typo','question','runs'}:
            raise ValueError('unsupported search mode')
        if not isinstance(term,str): raise ValueError('term must be a string')
        if mode=='auto' and term.strip().startswith('"') and term.strip().endswith('"'):
            mode='phrase'
        kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
        if kinds and any(k not in KINDS for k in kinds): raise ValueError('unsupported search kind')
        language=(args.get('language') or '').casefold();subject=args.get('subject') or ''
        if language and not re.fullmatch(r'[a-z]{2,3}(?:-[a-z0-9]{2,8})*',language):
            raise ValueError('language must be a BCP 47 language tag')
        if len(subject)>256: raise ValueError('subject must be at most 256 characters')
        channel,query=_fts_query(term,mode)
        if mode=='typo':
            vocabularies=[]
            for number in layers:
                with reader(number) as layer:
                    if layer is None: return failed()
                    vocabularies.append(file_value(layer,'search_vocabulary',_vocabulary))
            channel='fts';query=_typo_query(vocabularies,term,cancel_event)
        if stopped(): return failed()
        filters,params=_conditions(args,kinds,language,subject)
        annotation_filters=args.get('annotation_filters') or {}
        annotation_only=not term.strip() and bool(annotation_filters)
        table='search_tri' if channel=='trigram' else 'search_fts'
        ranked=False;scan=None
        if mode=='exact' and not annotation_only:
            clause=''.join(' AND '+item for item in filters)
            sql=('SELECT m.rowid,m.kind,m.ident,m.revision,1.0 FROM search_meta m WHERE m.ident=?'+clause+
                 ' UNION SELECT m.rowid,m.kind,m.ident,m.revision,1.0 FROM search_alias AS a INDEXED BY search_alias_exact '
                 'JOIN search_meta m ON m.kind=a.kind AND m.ident=a.ident AND m.revision IS a.revision '
                 'WHERE a.normalized=?'+clause)
            values=[term.strip(),*params,query,*params]
        elif annotation_only:
            sql='SELECT m.rowid,m.kind,m.ident,m.revision,0.0 FROM search_meta m'
            if filters: sql+=' WHERE '+' AND '.join(filters)
            values=params
        elif channel=='none' or not query:
            return Hits(mode=mode,term=term),dict(kb=alias,index=state,count=0,has_more=False,
                                                  elapsed_ms=(time.monotonic()-started)*1000)
        else:
            clauses=list(filters);values=list(params);patterns=[]
            if mode=='wildcard':
                terms=[t for t in re.split(r'\s+',_normalize(term)) if t]
                if not all(re.fullmatch(r'[^*?%_]+\*',part) for part in terms):
                    patterns=['%'+_literal(token).replace('*','%').replace('?','_')+'%' for token in terms]
            elif mode=='runs':
                words=re.findall(r"[^\W_]+",_normalize(term))
                patterns=['%'+_literal(word)+'%' for word in words if channel=='scan' or len(word)<3]
            elif channel=='scan':
                patterns=['%'+_literal(query)+'%']
            for pattern in patterns:
                clauses.append('('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')')
                values.extend([pattern]*len(FIELDS))
            texts=' JOIN search_fts f ON f.rowid=m.rowid' if patterns else ''
            if channel=='trigram' and changed is not None:
                part=clauses,values
                if mode=='runs':
                    known=[pattern for word in words if (pattern:='%'+_literal(word)+'%') not in patterns]
                    part=([*clauses,*['('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')']*len(known)],
                          [*values,*(pattern for pattern in known for _ in FIELDS)])
                elif not patterns:
                    part=([*clauses,'('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')'],
                          [*values,*['%'+_literal(query[1:-1].replace('""','"'))+'%']*len(FIELDS)])
                scan=('SELECT m.rowid,m.kind,m.ident,m.revision,-1.0/(1+length(f.title)+length(f.body)) FROM search_meta m '
                      'JOIN search_fts f ON f.rowid=m.rowid WHERE '+' AND '.join(part[0]),part[1])
            if channel=='scan':
                sql='SELECT m.rowid,m.kind,m.ident,m.revision,0.0 FROM search_meta m'+texts
            else:
                ranked=True;values=[query,*values]
                sql=(f'WITH hits AS (SELECT rowid,bm25({table},8.0,5.0,1.0,6.0,4.0) AS score FROM {table} '
                     f'WHERE {table} MATCH ?) SELECT m.rowid,m.kind,m.ident,m.revision,hits.score '
                     'FROM hits JOIN search_meta m ON m.rowid=hits.rowid'+texts)
            if clauses: sql+=' WHERE '+' AND '.join(clauses)
        found=[]
        for number in layers:
            with reader(number) as layer:
                if layer is None: return failed()
                rows=[(number,*row) for row in layer.execute(*(scan if number and scan else (sql,values)))]
            if number==0 and changed is not None:
                rows=[row for row in rows if tuple(row[2:5]) not in changed.gone]
            rows.sort(key=lambda row:(row[5],row[2],row[3],type(row[4]) is str,row[4] or 0))
            found.append(rows)
        if len(found)==1: rows=found[0]
        elif ranked:
            # BM25 of the changed records comes from another collection. The ranks join, not the values.
            rows=[row for _,_,row in sorted(((rank,number,row) for number,part in enumerate(found)
                                           for rank,row in enumerate(part)),key=lambda item:item[:2])]
        else:
            rows=sorted(found[0]+found[1],key=lambda row:(row[2],row[3],type(row[4]) is str,row[4] or 0))
        if mode=='auto' and channel=='fts' and UNSPACED_SCRIPT.search(term):
            # The word index keeps a run without spaces as one word, so a word inside the run needs the other index.
            runs,runs_state=match_keys(source,alias,{**args,'mode':'runs'},deadline,changes=changes)
            if runs_state['index'] not in {'ready','stale-with-changes'}: return runs,runs_state
            present={row[2:5] for row in rows}
            rows+=[row for row in runs.rows if row[2:5] not in present]
        omitted=[]
        if rows and mode=='auto' and channel=='fts':
            omitted=_omitted_words(rows,layers,reader,changed,term,filters,params)
            if omitted is None: return failed()
        tokens=(re.findall(r'"([^\"]+)"',query) if mode=='typo' else re.findall(r"[^\W_]+",term,re.UNICODE))
        result=dict(kb=alias,index='ready' if changed is None else 'stale-with-changes',count=len(rows),has_more=False,
                    elapsed_ms=(time.monotonic()-started)*1000)
        if omitted: result['subject_words_omitted']=omitted
        if changed is not None:
            result.update(outcome='complete',index_cause='stale',changed_records=changed.count,
                          changes_exact=changed.exact)
        return Hits(rows,mode,term,[value for token in tokens if (value:=_normalize(token))]),result
    except sqlite3.Error as exc:
        timed_out=deadline is not None and time.monotonic()>deadline
        return failed(None if timed_out else str(exc))
    finally:
        index.set_progress_handler(None,0)
        index.close()


def records_with(source: sqlite3.Connection, match: str):
    """Return the (kind, ID, revision) of the records that a full-text match finds, or None without a usable index."""
    index,_,changed=_open_layers(source)
    if index is None: return None
    sql=('SELECT m.kind,m.ident,m.revision FROM search_fts JOIN search_meta m ON m.rowid=search_fts.rowid '
         'WHERE search_fts MATCH ?')
    try:
        found={tuple(row) for row in index.execute(sql,(match,))}
        if changed is not None:
            with changed.reader() as layer:
                found=(found-changed.gone)|{tuple(row) for row in layer.execute(sql,(match,))}
        return found
    finally:
        index.close()


def _literal(value: str) -> str:
    return value.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')


def search(source: sqlite3.Connection, alias: str, args: dict, deadline: float | None = None):
    """Return one page of the matches with their text fields, and the state of the source."""
    limit=args.get('page_size',20);offset=args.get('offset',0)
    if type(limit) is not int or limit<1: raise ValueError('page_size must be a positive integer')
    if type(offset) is not int or not 0<=offset<2**63: raise ValueError('offset must be nonnegative')
    hits,state=match_keys(source,alias,args,deadline)
    page=hits.rows[offset:offset+limit]
    texts=hits.fields(source,page) if page else {}
    output=[]
    for _,_,kind,ident,revision,score in page:
        fields,matched=texts.get((kind,ident,revision),(dict.fromkeys(FIELDS[1:],''),[]))
        output.append(dict(kind=kind,id=ident,revision=revision,score=float(score),matches=matched,fields=fields))
    if state['index']=='ready':
        state.update(count=len(output),total=len(hits.rows),has_more=len(hits.rows)>offset+len(output))
    return output,state


def autocomplete(source: sqlite3.Connection, alias: str, term: str, limit: int | None=10, deadline: float | None=None,
                 offset: int=0):
    """Return the terms that start with the last word of term. limit=None gives all of them."""
    if limit is not None and (type(limit) is not int or limit<1): raise ValueError('limit must be a positive integer')
    if type(offset) is not int or offset<0: raise ValueError('offset must be nonnegative')
    if not isinstance(term,str): raise ValueError('term must be a string')
    index,state=_open_index(source)
    prefix=_normalize(term).split()[-1] if _normalize(term) else ''
    stopped=lambda:int(deadline is not None and time.monotonic()>deadline)
    rows=[]
    if index is None:
        tables={r[0] for r in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if prefix and 'term_alias' in tables:
            source.set_progress_handler(stopped,1000)
            try:
                rows=source.execute("SELECT label,count(*) FROM term_alias WHERE lower(label) LIKE ? ESCAPE '\\' "
                                    'GROUP BY label ORDER BY count(*) DESC,label',(_literal(prefix)+'%',)).fetchall()
            except sqlite3.Error as exc:
                return dict(kb=alias,index=state,suggestions=[],total=0,reason=str(exc))
            finally:source.set_progress_handler(None,0)
        if rows: state='bounded-readonly-fallback'
    else:
        try:
            index.set_progress_handler(stopped,1000)
            if len(prefix)>=2:
                rows=index.execute('SELECT term,documents FROM search_term WHERE term>=? AND term<? '
                                   'ORDER BY documents DESC,term',(prefix,prefix+'\U0010ffff')).fetchall()
        finally:
            index.set_progress_handler(None,0)
            index.close()
    page=rows[offset:] if limit is None else rows[offset:offset+limit]
    return dict(kb=alias,index=state,suggestions=[dict(term=r[0],documents=r[1]) for r in page],total=len(rows))


def bounded_fallback(source: sqlite3.Connection, alias: str, args: dict, deadline: float,
                     cap: int | None=None):
    """Scan the source under a SQLite deadline when it has no usable index. cap=None gives every match."""
    tables={r[0] for r in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    term=args.get('term','');mode=args.get('mode','auto')
    if not isinstance(term,str): raise ValueError('term must be a string')
    needle=_normalize(term.strip('"'))
    kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
    language=(args.get('language') or '').casefold();subject=_normalize(args.get('subject') or '')
    output=[];started=time.monotonic();cancel_event=args.get('_cancel_event')
    stopped=lambda: bool(time.monotonic()>deadline or (cancel_event is not None and cancel_event.is_set()))
    source.set_progress_handler(lambda:int(stopped()),1000)
    if stopped():
        source.set_progress_handler(None,0)
        return [],dict(kb=alias,index='bounded-readonly-fallback',outcome='incomplete',count=0,
                       elapsed_ms=(time.monotonic()-started)*1000,
                       reason='search cancelled' if cancel_event is not None and cancel_event.is_set() else 'search deadline reached')
    # Exact identifiers use primary-key lookups. Keep this fast path ahead of the bounded
    # compatibility scan so a missing sidecar can still return a directly addressable record.
    if mode=='exact' and term.strip():
        direct=[]
        def direct_subjects(statement_id):
            if not statement_id or not {'statement_subject','subject'} <= tables:return ''
            rows=source.execute('SELECT s.name FROM statement_subject ss JOIN subject s USING(subject_id) '
                                'WHERE ss.statement_id=?',(statement_id,)).fetchall()
            labels=[row[0] for row in rows]
            if 'subject_alias' in tables:
                labels.extend(row[0] for row in source.execute(
                    'SELECT a.label FROM statement_subject ss JOIN subject_alias a USING(subject_id) '
                    'WHERE ss.statement_id=?',(statement_id,)))
            return ' '.join(labels)
        def append(kind, ident, revision, title, body, alias_text='', subject_text=''):
            if kinds and kind not in kinds:return
            if subject and subject not in _normalize(subject_text):return
            direct.append(dict(kind=kind,id=ident,revision=revision,score=0.0,matches=['identifier'],
                               fields=dict(title=title,body=body,alias=alias_text,subject=subject_text)))
        try:
            if 'source_statement' in tables:
                row=source.execute("SELECT t.statement_id,t.statement_kind,t.statement_text,t.scope,t.limits,"
                    "(SELECT group_concat(label,' ') FROM term_alias WHERE statement_id=t.statement_id),"
                    "(SELECT group_concat(language,',') FROM term_alias WHERE statement_id=t.statement_id) "
                    "FROM source_statement t "
                    "WHERE t.statement_id=? COLLATE NOCASE",(term.strip(),)).fetchone()
                if row:
                    ident,kind,title,scope,limits,alias_text,languages=row
                    subject_text=direct_subjects(ident)
                    if (not language or language in {v.casefold() for v in (languages or '').split(',')}) and \
                            (not subject or subject in _normalize(subject_text or '')):
                        append('statement',ident,None,title,' '.join(str(v) for v in (ident,kind,title,scope,limits) if v),
                               alias_text or '',subject_text or '')
            if 'src_source_passage' in tables:
                row=source.execute('SELECT passage_id,statement_id,locator,summary FROM src_source_passage '
                                   'WHERE passage_id=? COLLATE NOCASE',(term.strip(),)).fetchone()
                if row:
                    ident,statement,locator,summary=row
                    subject_text=direct_subjects(statement)
                    append('passage',ident,None,'',' '.join(str(v) for v in (ident,statement,locator,summary) if v),
                           '',subject_text)
            if 'kb_fact' in tables:
                row=source.execute('SELECT fact_id,subject,predicate,object,language FROM kb_fact '
                                   'WHERE fact_id=? COLLATE NOCASE',(term.strip(),)).fetchone()
                if row:
                    ident,subj,pred,obj,lang=row
                    if not language or language in {v.casefold() for v in (lang or '').split(',')}:
                        append('fact',ident,None,'',' '.join(str(v) for v in row if v), '',subj or '')
            if 'resource_revision' in tables:
                for row in source.execute('SELECT r.resource_id,r.revision,r.title,r.goal,r.scope,r.kind,r.statement_id,s.statement_text '
                    'FROM resource_revision r JOIN source_statement s USING(statement_id) '
                    'WHERE r.resource_id=? COLLATE NOCASE ORDER BY r.revision',(term.strip(),)):
                    ident,revision,title,goal,scope,kind,statement_id,statement=row
                    subject_text=direct_subjects(statement_id)
                    append('resource',ident,revision,title or '', ' '.join(str(v) for v in
                           (ident,title,goal,scope,kind,statement) if v),'',subject_text)
            if {'media_reference','media_segment'} <= tables:
                row=source.execute('SELECT media_reference_id,revision,title,media_type,language,provider,record_id,creator,'
                    'license_name,attribution,metadata_json,EXISTS(SELECT 1 FROM media_segment s '
                    'WHERE s.media_reference_id=media_reference.media_reference_id AND s.language=?) '
                    'FROM media_reference '
                    'WHERE media_reference_id=? COLLATE NOCASE',(language,term.strip())).fetchone()
                if row:
                    ident,revision,title,media_type,lang,provider,record_id,creator,license_name,attribution,metadata,segment_language=row
                    if (not language or language in {v.casefold() for v in (lang or '').split(',')} or segment_language) and \
                            (not args.get('media_types') or media_type in args['media_types']):
                        append('media',ident,revision,title or '', ' '.join(str(v) for v in
                               (ident,title,provider,record_id,creator,license_name,attribution,metadata) if v))
            if direct:
                direct.sort(key=lambda row:(row['kind'],row['id'],row['revision'] or 0))
                return direct if cap is None else direct[:cap],dict(kb=alias,index='bounded-readonly-fallback',outcome='complete',
                    count=len(direct) if cap is None else min(len(direct),cap),has_more=cap is not None and len(direct)>cap,elapsed_ms=(time.monotonic()-started)*1000,
                    reason='index unavailable; exact identifier used primary-key lookup')
        except sqlite3.OperationalError:
            pass
    statement_subjects={}
    subject_kinds={'passage','resource'}
    need_subjects=bool(subject) and (not kinds or bool(subject_kinds.intersection(kinds)))
    if need_subjects and {'statement_subject','subject'} <= tables:
        for statement_id,labels in source.execute(
                'SELECT ss.statement_id,group_concat(s.name,\' \') FROM statement_subject ss '
                'JOIN subject s USING(subject_id) GROUP BY ss.statement_id'):
            statement_subjects[statement_id]=labels or ''
    if need_subjects and {'statement_subject','subject_alias'} <= tables:
        for statement_id,labels in source.execute(
                'SELECT ss.statement_id,group_concat(a.label,\' \') FROM statement_subject ss '
                'JOIN subject_alias a USING(subject_id) GROUP BY ss.statement_id'):
            statement_subjects[statement_id]=(statement_subjects.get(statement_id,'')+' '+(labels or '')).strip()
    question=[]
    if mode=='question':
        from discovery import question_match
        question=[_normalize(word) for word in question_match(None,term,set())[1]]
    def matches(values,ident,aliases=()):
        text=[_normalize(v) for v in values if v]
        if mode=='exact':return _normalize(ident)==needle or any(_normalize(a)==needle for a in aliases)
        if mode=='phrase':return any(needle in v for v in text)
        if mode=='prefix':
            starts=re.findall(r"[^\W_]+",needle)
            words=[word for v in text for word in re.findall(r"[^\W_]+",v)] if starts else []
            return bool(starts) and all(any(word.startswith(start) for word in words) for start in starts)
        if mode=='substring':return any(needle in v for v in text)
        if mode=='wildcard':
            parts=term.split()
            return all(any(fnmatchcase(word,_normalize(p)) for v in text
                           for word in re.findall(r"[^\W_]+",v,re.UNICODE)) for p in parts)
        if mode=='typo':
            words=[word for value in text for word in re.findall(r"[^\W_]+",value)]
            return any(difflib.SequenceMatcher(None,q,w).ratio()>=0.70
                       for q in needle.split() for w in words)
        if mode=='question':
            joined=' '.join(text)
            return any(word in joined for word in question)
        return all(q in ' '.join(text) for q in needle.split())
    docs=[]
    def found():
        return [dict(kind=kind,id=ident,revision=revision,score=0.0,matches=['bounded-scan'],
                     fields=dict(title=title,body=body,alias=alias_text,subject=subject_text))
                for kind,ident,revision,title,body,alias_text,subject_text in docs]
    try:
        if 'source_statement' in tables and (not kinds or 'statement' in kinds):
            if subject and {'statement_subject','subject'} <= tables:
                if 'subject_alias' in tables:
                    subject_rows=("SELECT ss.statement_id,s.name AS label FROM statement_subject ss "
                                  "JOIN subject s USING(subject_id) UNION ALL "
                                  "SELECT ss.statement_id,a.label FROM statement_subject ss "
                                  "JOIN subject_alias a USING(subject_id)")
                else:
                    subject_rows="SELECT ss.statement_id,s.name AS label FROM statement_subject ss JOIN subject s USING(subject_id)"
                subject_join=("LEFT JOIN (SELECT statement_id,group_concat(label,' ') AS statement_subject FROM ("+
                              subject_rows+") GROUP BY statement_id) ss USING(statement_id)")
            else:
                subject_join="LEFT JOIN (SELECT NULL AS statement_id,'' AS statement_subject) ss ON 0"
            sql=("SELECT t.statement_id,t.statement_kind,t.statement_text,t.scope,t.limits,"
                 "group_concat(a.label,' '),group_concat(a.language,','),ss.statement_subject,"
                 "group_concat(a.label,char(31)) "
                 "FROM source_statement t LEFT JOIN term_alias a USING(statement_id) "+subject_join+
                 " GROUP BY t.statement_id ORDER BY t.statement_id")
            with closing(source.execute(sql)) as cursor:
                for ident,title,text,scope,limits,alias_text,langs,subject_text,alias_terms in cursor:
                    if kinds and 'statement' not in kinds:continue
                    if language and language not in {part for part in (langs or '').casefold().split(',') if part}:continue
                    if subject and subject not in _normalize(subject_text or ''):continue
                    values=(ident,title,text,scope,limits,alias_text,subject_text)
                    if term and not matches(values,ident,(alias_terms or '').split(chr(31))):continue
                    docs.append(('statement',ident,None,title, ' '.join(str(v) for v in values if v),alias_text or '', subject_text or ''))
                    if cap is not None and len(docs)>=cap:break
        if 'src_source_passage' in tables and (cap is None or len(docs)<cap) and (not kinds or 'passage' in kinds):
            with closing(source.execute(
                    'SELECT passage_id,statement_id,locator,summary FROM src_source_passage ORDER BY passage_id')) as cursor:
                for ident,statement,locator,summary in cursor:
                    if kinds and 'passage' not in kinds:continue
                    subject_text=statement_subjects.get(statement,'')
                    if subject and subject not in _normalize(subject_text):continue
                    values=(ident,statement,locator,summary,subject_text)
                    if term and not matches(values,ident):continue
                    docs.append(('passage',ident,None,'',' '.join(str(v) for v in values if v),'',subject_text))
                    if cap is not None and len(docs)>=cap:break
        if 'kb_fact' in tables and (cap is None or len(docs)<cap) and (not kinds or 'fact' in kinds):
            # The index holds the written forms of the subject and the object of a fact. The scan reads the same forms.
            forms={}
            if (term or language) and {'kb_meaning','kb_meaning_form','kb_lexical_form'} <= tables:
                forms={entity:(labels or '',languages or '') for entity,labels,languages in source.execute(
                    "SELECT m.entity_id,group_concat(lf.written_form,char(31)),group_concat(lf.language,',') "
                    "FROM kb_meaning m JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form lf USING(form_id) "
                    "GROUP BY m.entity_id")}
            with closing(source.execute(
                    'SELECT fact_id,subject,predicate,object,language FROM kb_fact ORDER BY fact_id')) as cursor:
                for ident,subj,pred,obj,lang in cursor:
                    if kinds and 'fact' not in kinds:continue
                    named=[forms[entity] for entity in (subj,obj) if entity in forms]
                    languages=','.join([lang or '',*(row[1] for row in named)])
                    if language and language not in {part for part in languages.casefold().split(',') if part}:continue
                    if subject and subject not in _normalize(subj or ''):continue
                    values=(ident,subj,pred,obj,lang)
                    labels=[label for row in named for label in row[0].split(chr(31)) if label]
                    if term and not matches((*values,*labels),ident,labels):continue
                    docs.append(('fact',ident,None,'',' '.join(str(v) for v in values if v),' '.join(labels),subj or ''))
                    if cap is not None and len(docs)>=cap:break
        if 'resource_revision' in tables and (cap is None or len(docs)<cap) and (not kinds or 'resource' in kinds):
            with closing(source.execute(
                    'SELECT r.resource_id,r.revision,r.title,r.goal,r.scope,r.kind,r.statement_id,s.statement_text '
                    'FROM resource_revision r JOIN source_statement s USING(statement_id) '
                    'ORDER BY r.resource_id,r.revision')) as cursor:
                for ident,rev,title,goal,scope,kind,statement_id,statement in cursor:
                    if kinds and 'resource' not in kinds:continue
                    subject_text=statement_subjects.get(statement_id,'')
                    if subject and subject not in _normalize(subject_text):continue
                    values=(ident,title,goal,scope,kind,statement)
                    if term and not matches(values,ident):continue
                    docs.append(('resource',ident,rev,title,' '.join(str(v) for v in values if v),'',subject_text))
                    if cap is not None and len(docs)>=cap:break
        if {'media_reference','media_segment'} <= tables and (cap is None or len(docs)<cap) and (not kinds or 'media' in kinds):
            requested_media=args.get('media_types') or []
            sql=('SELECT m.media_reference_id,m.revision,m.title,m.media_type,m.language,m.provider,m.record_id,'
                 'm.canonical_uri,m.media_uri,m.source_page_uri,m.creator,m.license_name,m.attribution,'
                 'm.metadata_json,group_concat(s.text,\' \'),'
                 'group_concat(s.language,\',\') FROM media_reference m LEFT JOIN media_segment s '
                 'USING(media_reference_id) GROUP BY m.media_reference_id ORDER BY m.media_reference_id')
            with closing(source.execute(sql)) as cursor:
                for ident,rev,title,media_type,lang,provider,record_id,canonical_uri,media_uri,source_page_uri,creator,license_name,attribution,metadata,segments,segment_languages in cursor:
                    if kinds and 'media' not in kinds:continue
                    if requested_media and media_type not in requested_media:continue
                    available_languages={part.casefold() for value in (lang,segment_languages or '') for part in (value or '').split(',') if part}
                    if language and language not in available_languages:continue
                    values=(ident,title,provider,record_id,canonical_uri,media_uri,source_page_uri,
                            creator,license_name,attribution,metadata,segments)
                    if term and not matches(values,ident):continue
                    docs.append(('media',ident,rev,title or '', ' '.join(str(v) for v in values if v),'',''))
                    if cap is not None and len(docs)>=cap:break
        output=found()
        state='complete' if time.monotonic()<deadline else 'timed_out'
        return output,dict(kb=alias,index='bounded-readonly-fallback',outcome=state,count=len(output),has_more=cap is not None and len(output)>=cap,
                           elapsed_ms=(time.monotonic()-started)*1000,
                           reason='index unavailable; bounded scan used')
    except sqlite3.OperationalError as exc:
        output=found()
        return output,dict(kb=alias,index='bounded-readonly-fallback',outcome='incomplete',count=len(output),
                           elapsed_ms=(time.monotonic()-started)*1000,reason=str(exc))
    finally:
        source.set_progress_handler(None,0)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Build or incrementally refresh a local SQLite FTS5 search sidecar.')
    sub=parser.add_subparsers(dest='command',required=True)
    build=sub.add_parser('build',help='write the disposable sidecar from a read-only source database')
    build.add_argument('--db',required=True)
    build.add_argument('--index')
    args=parser.parse_args(argv)
    result=build_index(args.db,args.index)
    # A knowledge server skips the check of the whole file when this command already ran it on the unchanged file.
    from mcp_catalog import store_file_check
    print({**result,'file_checked':store_file_check(args.db)})


if __name__=='__main__':
    main()

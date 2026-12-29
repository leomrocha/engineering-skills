"""Derived SQLite FTS5 indexes for bounded search over read-only catalog databases."""
from __future__ import annotations

import hashlib
import argparse
import difflib
import fcntl
from array import array
from contextlib import closing, contextmanager, nullcontext
from heapq import nsmallest
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import unicodedata
import weakref
from fnmatch import fnmatchcase
from functools import cache, partial

from catalog_ranking import UNSPACED_SCRIPT, asked, quantities
from file_cache import file_value
from word_rules import WORD, _normalize

INDEX_VERSION = "6"
# The version of each index format. A build without a format keeps the format of its index file, and a new file gets 'full'.
# 'compact' holds the runs of three characters of the distinct words in place of the complete texts, and the names of the
# subjects and the objects of the facts one time for each entity.
FORMATS = {'full': INDEX_VERSION, 'compact': '7'}
VERSIONS = frozenset(FORMATS.values())
# A search on a stale index reads the changed records again. Above this count the search scans the source instead.
CHANGED_RECORDS = 20_000
# A changed row can carry a time that is a little older than the file time of the last build.
CHANGE_MARGIN = 60
KINDS = {"statement", "passage", "fact", "resource", "media"}
FIELDS = ("identifier", "title", "body", "alias", "subject")
ANNOTATION_STATUSES = {'source_reported','measured','calculated','assumed','verified','unresolved','unknown'}


def register_normalized(db):
    """Give the SQL function normalized(), the form in which the search index compares texts. NULL stays NULL."""
    try:
        db.execute("SELECT normalized('')")
        return          # SQLite refuses a new registration while a statement reads rows.
    except sqlite3.OperationalError:
        pass
    db.create_function("normalized", 1, lambda value: None if value is None else _normalize(str(value)), deterministic=True)


LANGUAGE_TAG = r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*"      # BCP 47
# The word rules of the mode auto, in their order. A match keeps the first rule that it satisfies.
TYPED, SUBJECT, BEGINNINGS, ANY = 'all typed words', 'all subject words', 'word beginnings', 'any subject word'
ANY_BEGINNING = 'beginning of any subject word'
# A longer text first looks for the beginnings of this number of its words.
FIRST_WORDS = 32


def _unspaced(word):
    """True for a word of a script without spaces. A normalized Korean syllable has several characters."""
    return bool(UNSPACED_SCRIPT.search(unicodedata.normalize('NFC', word)))


def word_steps(term: str) -> list:
    """Return the word rules of a search as (rule, groups). A record needs one word of each group.

    A group holds (word, True for each word that begins with it). Each of the last two rules, "any subject word" and
    "beginning of any subject word", gives records only when no earlier rule does. A text with a quotation mark and a text without a subject word have the rule "all typed words" only.
    """
    from discovery import QUESTION_WORDS
    typed = list(dict.fromkeys(WORD.findall(_normalize(term.replace('\0', ' ')))))
    steps = [(TYPED, [[(word, False)] for word in typed])]
    subject = [word for word in typed if word not in QUESTION_WORDS]
    if not subject or '"' in term:
        return steps
    if len(subject) < len(typed):
        steps.append((SUBJECT, [[(word, False)] for word in subject]))
    # A unit and a word that ends in a digit name another thing with one more letter or digit.
    whole = {word for *_, written in quantities(term) for word in WORD.findall(_normalize(written))}
    whole |= {word for numbers, key in asked(term) if not numbers for word in WORD.findall(_normalize(key))}
    groups = []
    for word in subject:
        if len(word) < 3 or word in whole or word[-1].isdigit() or _unspaced(word):
            groups.append([(word, False)])
        else:
            shorter = [word[:-cut] for cut in (1, 2) if len(word) - cut >= 4] if word[-1] == 's' else []
            groups.append([(word, True), *((form, False) for form in shorter)])
    if any(begins for group in groups for _, begins in group):
        steps.append((BEGINNINGS, groups))
    if len(subject) > 1:
        steps.append((ANY, [[(word, False) for word in subject]]))
        if any(begins for group in groups for _, begins in group):
            steps.append((ANY_BEGINNING, [[item for group in groups for item in group]]))
    return steps


def question_steps(term: str) -> list:
    """The word rules of the mode question: any subject word, or the typed words of a text without one, then the beginnings."""
    steps = dict(word_steps(term.replace('"', ' ')))
    rules = [(ANY, steps.get(ANY) or steps.get(SUBJECT) or steps[TYPED])]
    beginnings = steps.get(ANY_BEGINNING) or steps.get(BEGINNINGS)
    return rules + [(ANY_BEGINNING, beginnings)] if beginnings else rules


def _fts_groups(groups):
    """The full-text match of the groups of word_steps."""
    return ' AND '.join('(' + ' OR '.join(f'"{word}"' + ('*' if begins else '') for word, begins in group) + ')'
                        for group in groups)


# A question joins its words with OR. A word in more documents than COMMON_DOCUMENTS, and in COMMON_RATIO times more than the
# rarest stored word of the question, selects no document alone. It still counts in the score of each match. The argument
# common_documents of a search gives another count in the place of COMMON_DOCUMENTS, and 0 selects the documents of every word.
COMMON_DOCUMENTS, COMMON_RATIO = 100_000, 10
# The ranges of records that a search of a server collection reads after its time limit: the records of the first range, and the shares of the
# time that the complete statements and each range can use. The next range has the size for its share.
FIRST_RANGE, WHOLE_SHARE, RANGE_SHARE = 16, 0.1, 0.1


def _documents_with(index, word, begins):
    """The count of the documents with a word, or an upper limit for the words that begin with it."""
    return index.execute('SELECT coalesce(sum(documents),0) FROM search_term WHERE ' + ('term>=? AND term<?' if begins else 'term=?'),
                         (word, word + '\U0010ffff') if begins else (word,)).fetchone()[0]


def common_words(index, groups, documents=None) -> dict:
    """The common words of one group of words that any match can satisfy: {(word, begins): count of its documents}.

    documents is the count up to which no word is common, COMMON_DOCUMENTS without a value. With 0, no word is common."""
    if documents == 0 or len(groups) != 1 or len(groups[0]) < 2:
        return {}
    counts = {item: _documents_with(index, *item) for item in groups[0]}
    least = max(COMMON_DOCUMENTS if documents is None else documents, COMMON_RATIO * min(filter(None, counts.values()), default=0))
    return {item: count for item, count in counts.items() if count > least}


def _fts_rare(group, common):
    """The match of the documents with a word of the group that is not common."""
    return _fts_groups([[item for item in group if item not in common]])


def _fts_common(group, common):
    """The match of the documents with a word that is not common. bm25 gives two times the score of the match of all words:
    each word stands two times in the expression, and bm25 adds the parts of all words of a document."""
    rare = _fts_rare(group, common)
    more = _fts_groups([[item for item in common for _ in range(2)]])
    return f'{rare} AND ({rare} OR {more})'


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


def same_source(stored: str | None, token: str) -> bool:
    """True when two source tokens name one state of one file.

    The first part is the device number. A restart gives a disk another number, so it proves no change of the file.
    """
    return stored is not None and (stored == token or ':' in token and stored.split(':')[1:] == token.split(':')[1:]
                                   and not stored.startswith('stale:'))


TOKENIZER = "tokenize='unicode61 remove_diacritics 2'"


def _schema(db: sqlite3.Connection, compact: bool = False) -> None:
    # search_parts reads the words from search_term, so it holds no copy of them.
    parts = ("search_parts USING fts5(term,tokenize='trigram',content='search_term',content_rowid='rowid',detail=none,columnsize=0)"
             if compact else "search_tri USING fts5(identifier,title,body,alias,subject,tokenize='trigram')")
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
      CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
        identifier,title,body,alias,subject,""" + TOKENIZER + """);
      CREATE TABLE IF NOT EXISTS search_alias(alias TEXT NOT NULL,language TEXT NOT NULL,
        kind TEXT NOT NULL,ident TEXT NOT NULL,revision INTEGER,normalized TEXT NOT NULL);
      CREATE INDEX IF NOT EXISTS search_alias_exact ON search_alias(normalized,language,kind,ident);
      CREATE INDEX IF NOT EXISTS search_alias_target ON search_alias(kind,ident,revision,normalized);
      CREATE VIRTUAL TABLE IF NOT EXISTS search_vocab USING fts5vocab(search_fts,'row');
      CREATE TABLE IF NOT EXISTS search_term(term TEXT PRIMARY KEY,documents INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS search_source_row(source_table TEXT NOT NULL,value TEXT NOT NULL,time TEXT NOT NULL,
        count INTEGER NOT NULL,PRIMARY KEY(source_table,value,time)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS search_form_meanings(name TEXT NOT NULL,meaning_id TEXT NOT NULL,
        PRIMARY KEY(name,meaning_id)) WITHOUT ROWID;
      CREATE TABLE IF NOT EXISTS search_entity_meanings(name TEXT NOT NULL,meaning_id TEXT NOT NULL,
        PRIMARY KEY(name,meaning_id)) WITHOUT ROWID;
      CREATE VIRTUAL TABLE IF NOT EXISTS """ + parts)
    columns={row[1] for row in db.execute('PRAGMA table_info(search_meta)')}
    if 'media_type' not in columns:
        db.execute("ALTER TABLE search_meta ADD COLUMN media_type TEXT NOT NULL DEFAULT ''")
    if 'annotations' not in columns:
        db.execute("ALTER TABLE search_meta ADD COLUMN annotations TEXT NOT NULL DEFAULT ''")


def _documents(source: sqlite3.Connection, only: dict | None = None, kinds=None):
    """Yield the search document of each record. only gives the record IDs of each kind that the caller needs."""
    def chosen(kind, column):
        return '' if only is None else f' WHERE {column} IN (SELECT value FROM json_each(?)) '

    def values(kind):
        return () if only is None else (json.dumps(sorted(only.get(kind, ()))),)

    def needed(kind):
        return (not kinds or kind in kinds) and (only is None or bool(only.get(kind)))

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
        # The names of the entities stand in one part of the statement: the subject and the object of a fact read the same rows.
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
            parameters=(entities,*parameters)
            forms=("SELECT entity_id,group_concat(written_form,char(31)) AS labels,group_concat(language,',') AS languages "
                   "FROM (SELECT m.entity_id,lf.written_form,lf.language FROM kb_meaning m "
                   "CROSS JOIN kb_meaning_form mf USING(meaning_id) CROSS JOIN kb_lexical_form lf USING(form_id) "
                   "WHERE m.entity_id IN (SELECT value FROM json_each(?)) "
                   "ORDER BY m.entity_id,mf.meaning_id,mf.form_id) GROUP BY entity_id")
        query=("WITH named AS MATERIALIZED ("+forms+") SELECT f.fact_id,f.subject,f.predicate,f.object,f.language,v.labels,v.languages,"
               "o.labels,o.languages,"+annotation_column+" FROM kb_fact f LEFT JOIN named v ON v.entity_id=f.subject "
               "LEFT JOIN named o ON o.entity_id=f.object "+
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
        details=("SELECT resource_id,revision,group_concat(property_value,' ') AS detail FROM (SELECT resource_id,revision,property_value "
                 "FROM resource_detail ORDER BY resource_id,revision,property_name) GROUP BY resource_id,revision" if 'resource_detail' in tables else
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
                      "group_concat(language,',') AS languages FROM (SELECT media_reference_id,text,language FROM media_segment "
                      "ORDER BY media_reference_id,start_ms,end_ms,rowid) GROUP BY media_reference_id")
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
            # Without one of the two fields the fact states nothing about an unresolved part.
            'unresolved':None if not {'unresolved','verification_status'} & public.keys() else
                         'true' if ((isinstance(public.get('unresolved'),list) and public['unresolved']) or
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


def _delete_document(index, rowid, key, trigrams=True):
    for table in ('search_quantity','search_annotation_facet','search_fts','search_meta',*(('search_tri',) if trigrams else ())):
        index.execute(f'DELETE FROM {table} WHERE rowid=?',(rowid,))
    index.execute('DELETE FROM search_alias WHERE kind=? AND ident=? AND revision IS ?',key)


def _runs(texts):
    """The count of the runs of three characters in some texts."""
    return sum(max(0,len(text)-2) for text in texts)


class ChangedWords:
    """The words of the documents that a refresh writes or deletes. The word index of the file gives their new counts."""

    def __init__(self, index):
        self.index,self.documents,self.runs=index,0,0       # the difference in documents and in runs of three characters
        # This table has the words of the word index because it uses the same tokenizer.
        index.execute(f'CREATE VIRTUAL TABLE temp.search_changed USING fts5(text,{TOKENIZER})')
        index.execute("CREATE VIRTUAL TABLE temp.search_changed_words USING fts5vocab(temp,search_changed,'row')")

    def add(self, texts, step=1):
        """Take the texts of a document that enters the index (step 1) or leaves it (step -1)."""
        self.documents+=step
        self.runs+=step*_runs(texts)
        self.index.executemany('INSERT INTO temp.search_changed VALUES(?)',((text,) for text in texts if text))

    def store(self, compact=False):
        """Renew the rows of search_term for these words, and in a compact index their runs of three characters."""
        for (word,) in self.index.execute('SELECT term FROM temp.search_changed_words').fetchall():
            row=self.index.execute('SELECT doc FROM search_vocab WHERE term=?',(word,)).fetchone()
            known=self.index.execute('SELECT rowid FROM search_term WHERE term=?',(word,)).fetchone()
            if row and row[0]:
                self.index.execute('INSERT INTO search_term VALUES(?,?) ON CONFLICT(term) DO UPDATE SET documents=excluded.documents',(word,row[0]))
                if compact and not known:
                    self.index.execute('INSERT INTO search_parts(rowid,term) SELECT rowid,term FROM search_term WHERE term=?',(word,))
            elif known:
                if compact: self.index.execute("INSERT INTO search_parts(search_parts,rowid,term) VALUES('delete',?,?)",(known[0],word))
                self.index.execute('DELETE FROM search_term WHERE term=?',(word,))
        if compact:
            documents,runs=json.loads(self.index.execute("SELECT value FROM search_state WHERE key='runs'").fetchone()[0])
            self.index.execute("UPDATE search_state SET value=? WHERE key='runs'",(json.dumps([documents+self.documents,runs+self.runs]),))
        self.index.execute('DROP TABLE temp.search_changed_words')
        self.index.execute('DROP TABLE temp.search_changed')


def _index_rows(index: sqlite3.Connection, rows, trigrams: bool = True, only=None, words: ChangedWords | None = None, compact=False) -> int:
    """Write the documents of rows and return the count of the changes. A compact index has no trigrams of the texts.

    Without only, rows holds every document of the source, and each other document leaves the index. only gives the row numbers
    of the documents that can leave it: a refresh of the changed records reads no other document."""
    # The row numbers of the documents that rows gives. The table stays outside the index file.
    index.execute('CREATE TEMP TABLE IF NOT EXISTS search_seen(rowid INTEGER PRIMARY KEY)')
    index.execute('DELETE FROM temp.search_seen')
    changed = 0
    for row in rows:
        kind, ident, revision, language, subject, identifier, title, body, alias, subject_text, labels, media_type = row[:12]
        annotations=row[12] if len(row)>12 else ''
        key=(kind,ident,revision)
        language_norm=','.join(sorted({_normalize(part) for part in language.split(',') if part}))
        subject_norm=_normalize(subject)
        fields=tuple(_normalize(str(value)) for value in (identifier,title,body,alias,subject_text))
        annotations=annotations or ''
        values=(language_norm,subject_norm,media_type or '',annotations,*fields)
        old=index.execute('SELECT m.rowid,m.language,m.subject,m.media_type,m.annotations,f.identifier,f.title,f.body,f.alias,f.subject '
                          'FROM search_meta m JOIN search_fts f ON f.rowid=m.rowid '
                          'WHERE m.kind=? AND m.ident=? AND m.revision IS ?',key).fetchone()
        # A compact index holds the names of a fact beside its entities (_store_names).
        if compact and kind=='fact': labels=[]
        # The text of the names does not show where one name ends, so the names are compared one by one.
        if old is not None and tuple(old[1:])==values and sorted(map(tuple,labels))==sorted(index.execute(
                'SELECT alias,language FROM search_alias WHERE kind=? AND ident=? AND revision IS ?',key)):
            index.execute('INSERT OR IGNORE INTO temp.search_seen VALUES(?)',old[:1])
            # A quantity without a range holds NULL in the key of its table, so INSERT OR IGNORE would add the row again.
            for table in ('search_annotation_facet','search_quantity') if kind=='fact' else ():
                index.execute(f'DELETE FROM {table} WHERE rowid=?',old[:1])
            _store_annotation_index(index,old[0],kind,annotations)
            continue
        if old is not None:
            if words: words.add(old[5:],-1)
            _delete_document(index,old[0],key,trigrams)
        # A changed document keeps its row number, so the greatest row number stays near the count of the documents.
        rowid=index.execute("INSERT INTO search_meta(rowid,kind,ident,revision,language,subject,media_type,annotations) VALUES(?,?,?,?,?,?,?,?)",
                            (old and old[0],kind,ident,revision,language_norm,subject_norm,media_type or '',annotations)).lastrowid
        index.execute('INSERT OR IGNORE INTO temp.search_seen VALUES(?)',(rowid,))
        _store_annotation_index(index,rowid,kind,annotations)
        index.execute("INSERT INTO search_fts(rowid,identifier,title,body,alias,subject) VALUES(?,?,?,?,?,?)",(rowid,*fields))
        if trigrams: index.execute("INSERT INTO search_tri(rowid,identifier,title,body,alias,subject) VALUES(?,?,?,?,?,?)",(rowid,*fields))
        if words: words.add(fields)
        for label, lang in labels:
            index.execute("INSERT INTO search_alias VALUES(?,?,?,?,?,?)",
                          (label,lang,kind,ident,revision,_normalize(label)))
        changed+=1
    stale=index.execute('SELECT rowid,kind,ident,revision FROM search_meta WHERE rowid NOT IN (SELECT rowid FROM temp.search_seen)'+
                        ('' if only is None else ' AND rowid IN (SELECT value FROM json_each(?))'),
                        () if only is None else (json.dumps(only),))
    while batch:=stale.fetchmany(500):
        for rowid,*key in batch:
            if words: words.add(index.execute('SELECT identifier,title,body,alias,subject FROM search_fts WHERE rowid=?',(rowid,)).fetchone(),-1)
            _delete_document(index,rowid,key,trigrams)
            changed+=1
    index.execute('DROP TABLE temp.search_seen')
    return changed


def _store_names(index, source, token, compact=False):
    """Store the meanings of each written form and of each entity. The state 'names' holds the token of their source.

    A compact index also gets the written forms of each entity in search_alias, under the kind 'entity'."""
    from discovery import entity_rows, form_rows
    index.execute("DELETE FROM search_state WHERE key='names'")
    tables={row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type IN ('table','view')")}
    for table,rows in (('search_form_meanings',form_rows),('search_entity_meanings',entity_rows)):
        index.execute('DELETE FROM '+table)
        if NAME_TABLES<=tables:
            index.executemany(f'INSERT OR IGNORE INTO {table} VALUES(?,?)',map(tuple,rows(source)))
    if compact:
        index.execute("DELETE FROM search_alias WHERE kind='entity'")
        if NAME_TABLES<=tables:
            index.executemany("INSERT INTO search_alias VALUES(?,?,'entity',?,NULL,?)",((label,language,entity,_normalize(label)) for form,language,entity in
                source.execute('SELECT DISTINCT f.written_form,f.language,m.entity_id FROM kb_meaning_form mf CROSS JOIN kb_meaning m USING(meaning_id) '
                               "CROSS JOIN kb_lexical_form f USING(form_id) ORDER BY 3,1,2") for label in form.split(chr(31)) if label))
    index.execute("INSERT INTO search_state VALUES('names',?)",(token,))


def name_rows(source, name, keys, ranges=()):
    """Return the rows (key, meaning ID) of 'form_meanings' or 'entity_meanings' for some keys and for some ranges (first, end).

    None means that the index has no such rows for the present state of the source, for example an index of an earlier build.
    """
    if source.in_transaction or hasattr(source,'open_index'): return None      # a server collection has an index on its table of the forms
    index,_=_open_index(source)
    if index is None: return None
    try:
        state=dict(index.execute("SELECT key,value FROM search_state WHERE key IN ('names','source')"))
        if state.get('names')!=state['source']: return None
        rows=index.execute(f'SELECT name,meaning_id FROM search_{name} WHERE name IN (SELECT value FROM json_each(?)) '
                           'ORDER BY name,meaning_id',(json.dumps(sorted(keys)),)).fetchall()
        for borders in ranges: rows+=index.execute(f'SELECT name,meaning_id FROM search_{name} WHERE name>=? AND name<?',borders)
        return rows
    except sqlite3.Error:
        return None
    finally:
        index.close()


@cache
def _marked_letters():
    """{letter: the characters that hold it with a mark} for the scripts without spaces, without the Korean syllables."""
    found={}
    for code in range(0xE00,0x3100):
        letter=unicodedata.normalize('NFKD',chr(code))[0]
        if letter!=chr(code): found.setdefault(letter,set()).add(chr(code))
    return found


def form_meanings(source, term):
    """The IDs of the meanings that can have a written form equal to term (_normalize), or None when the index cannot tell.

    The names of the index keep the sound marks of a script without spaces, and _normalize drops them. An equal form can then
    have another name, for example in the composed and in the decomposed form of Unicode. All these names begin with one text
    up to the first letter of such a script, so the call compares the names of these ranges without their marks."""
    from discovery import _words
    letters=lambda text: ''.join(WORD.findall(_normalize(text)))
    key,plain=_words(term),' '.join(WORD.findall(_normalize(term)))
    if not key or not plain: return None
    ranges=[]
    first=next((place for place,char in enumerate(plain) if UNSPACED_SCRIPT.match(char) or '\u1100'<=char<='\u11ff'),None)
    if first is not None:
        rest=plain[first:]
        # A Korean syllable is one character or its two or three parts.
        begins={rest[0],*_marked_letters().get(rest[0],()),*(unicodedata.normalize('NFC',rest[:size])[0] for size in (2,3))}
        ranges=[(plain[:first]+char,plain[:first]+chr(ord(char)+1)) for char in sorted(begins)]
    rows=name_rows(source,'form_meanings',[key],ranges)
    if rows is None: return None
    wanted=letters(term)
    return {meaning for name,meaning in rows if meaning and (name==key or letters(name)==wanted)}


def named_keys(index, source, text) -> set:
    """The keys (kind, ID, revision) of the records with a name. text is normalized. A compact index names the entities of the
    facts, and the source gives the facts of an entity. The caller drops a fact that the index does not hold."""
    keys={tuple(row) for row in index.execute('SELECT DISTINCT kind,ident,revision FROM search_alias WHERE normalized=?',(text,))}
    entities=[ident for kind,ident,_ in keys if kind=='entity']
    if entities:
        keys={key for key in keys if key[0]!='entity'}
        values=json.dumps(sorted(entities))
        for column in ('subject','object') if 'fact_id' in _columns(source,'kb_fact') else ():
            keys.update(('fact',ident,None) for (ident,) in source.execute(
                f'SELECT fact_id FROM kb_fact WHERE {column} IN (SELECT value FROM json_each(?))',(values,)))
    return keys


# The row times cannot show this change, so each reply that rests on them names the command that finds it.
NOT_COMPARED = 'a row that a program changed without a new _last_updated_at; the argument --every-document of the command build reads it'


def _change_format(source_path, target, format, lock_seconds=None):
    """Build the other format beside the index, which answers until the new file takes its place.

    A lock file lets one build at a time do this. A build that waited finds the format of the first one and only refreshes it."""
    from collection_store import lock_wait
    with Path(str(target)+'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with closing(sqlite3.connect(target.as_uri()+'?mode=ro',uri=True,timeout=lock_wait(lock_seconds))) as index:
            held=index.execute("SELECT value FROM search_state WHERE key='version'").fetchone()
        if held and held[0]==FORMATS[format]: return build_index(source_path,target,format,lock_seconds=lock_seconds)
        other=target.with_name(target.name+'.new-format')
        other.unlink(missing_ok=True)       # the rest of a build that ended early
        try:
            result=build_index(source_path,other,format,lock_seconds=lock_seconds)
            os.replace(other,target)
        finally:
            other.unlink(missing_ok=True)
        return {**result,'index':str(target)}


def build_index(source_path: str | Path, index_path: str | Path | None = None, format: str | None = None,
                every_document: bool = False, lock_seconds: float | None = None) -> dict:
    """Explicit offline writer for a disposable search-index sidecar. format: a name of FORMATS, or None for the present format.

    every_document=True compares each document with the index, also when the row times show no change. lock_seconds: see lock_wait
    of kb/collection_store.py."""
    if format is not None and format not in FORMATS: raise ValueError('unknown index format: '+str(format))
    source_path=Path(source_path).resolve(strict=True)
    target=Path(index_path).resolve() if index_path else _cache_path(source_path)
    target.parent.mkdir(parents=True,exist_ok=True)
    from collection_store import lock_wait
    source=sqlite3.connect(source_path.as_uri()+'?mode=ro',uri=True,timeout=lock_wait(lock_seconds))
    source.execute('PRAGMA query_only=ON')
    token=_source_token(source)
    index=sqlite3.connect(target,timeout=lock_wait(lock_seconds))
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
        def stored_state():
            present=index.execute("SELECT 1 FROM sqlite_schema WHERE name='search_state'").fetchone()
            return dict(index.execute('SELECT key,value FROM search_state')) if present else {}
        held=stored_state().get('version')
        if format is None: format=next((name for name,version in FORMATS.items() if version==held),'full')
        compact,version=format=='compact',FORMATS[format]
        if held is not None and held!=version and (compact or held in VERSIONS):
            index.close()       # the two formats have different tables
            index=None
            return _change_format(source_path,target,format,lock_seconds)
        _schema(index,compact)
        index.execute('BEGIN IMMEDIATE')
        state=stored_state()
        current=not every_document and state.get('version')==version and same_source(state.get('source'),token)
        if current and same_source(state.get('names'),token):
            index.rollback()
            index.close()
            index=None
            if any(Path(str(target)+suffix).exists() for suffix in ('-wal','-shm')):
                raise sqlite3.OperationalError('search cache retained a WAL sidecar')
            return dict(source=str(source_path),index=str(target),format=format,changed_documents=0,documents_read=0,read='no document',
                        not_compared=NOT_COMPARED,status='current')
        changed=0
        reads=[0]
        def counted(documents):
            for reads[0],document in enumerate(documents,1): yield document
        found=names=None
        if not current:
            index.execute('DROP TABLE IF EXISTS search_refresh_seen')       # a work table of an earlier build
            # The row times come before the documents, so a row that changes during the build differs from its stored time.
            found=None if every_document else _refreshable(source,index,state,version)
            if found is not None:
                names=not found.names and same_source(state.get('source'),state.get('names',''))
                words=ChangedWords(index)
                changed=_index_rows(index,counted(_documents(source,found.only)),trigrams=not compact,only=list(_document_rows(index,found)),words=words,compact=compact)
                words.store(compact)
                index.executemany('DELETE FROM search_source_row WHERE source_table=? AND value=? AND time=? AND count=?',found.old_times)
                index.executemany('INSERT INTO search_source_row VALUES(?,?,?,?)',found.new_times)
            else:
                index.execute('DELETE FROM search_source_row')
                for table,column in SOURCE_ROWS:
                    index.executemany('INSERT INTO search_source_row VALUES(?,?,?,?)',
                                      ((table,*row) for row in _row_times(source,table,column)))
                index.execute("INSERT OR REPLACE INTO search_state VALUES('source_rows','1')")
                changed=_index_rows(index,counted(_documents(source)),**(dict(trigrams=False,compact=True) if compact else {}))
                index.execute('DELETE FROM search_term')
                index.execute('INSERT INTO search_term SELECT term,doc FROM search_vocab')
                if compact:
                    index.execute("INSERT INTO search_parts(search_parts) VALUES('rebuild')")
                    totals=[0,0]
                    for texts in index.execute('SELECT identifier,title,body,alias,subject FROM search_fts'):
                        totals=[totals[0]+1,totals[1]+_runs(texts)]
                    index.execute("INSERT OR REPLACE INTO search_state VALUES('runs',?)",(json.dumps(totals),))
        # The names of an index stay when no written form and no meaning changed.
        if names: index.execute("UPDATE search_state SET value=? WHERE key='names'",(token,))
        else: _store_names(index,source,token,compact)
        after=_source_token(source)
        index.execute("INSERT OR REPLACE INTO search_state VALUES('version',?)",(version,))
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
        return dict(source=str(source_path),index=str(target),format=format,changed_documents=changed,documents_read=reads[0],
                    read='no document' if current else 'every document' if found is None else 'changed records',
                    **({} if found is None and not current else {'not_compared':NOT_COMPARED}),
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
    if hasattr(source,'open_index'): return source.open_index(),'ready'        # a server collection (kb/postgres_search.py)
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
        if state.get('version') not in VERSIONS: index.close();return None,'stale'
        if not same_source(state.get('source'),_source_token(source)):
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
        groups=question_steps(term)[0][1]
        return ('fts' if groups else 'none'),_fts_groups(groups)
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


def near_terms(index: sqlite3.Connection, word: str, maximum: int, stopped=None):
    """Give (term, distance) for each term of a word index within maximum edits of a word, in the order of the terms.

    An edit inserts, removes or replaces a letter, or exchanges two adjacent letters. The terms are sorted. When a beginning
    is too far from the word, the walk continues after the last term with this beginning, so it reads a small part of a large
    vocabulary. The walk ends early when stopped() is true: the caller looks at stopped() again. The index of a server gives the
    terms that can be near, in one read."""
    if hasattr(index,'near_words'):
        for term,_ in index.near_words(word,maximum):
            if (distance:=_edit_distance_one_transposition(word,term))<=maximum: yield term,distance
        return
    size, far = len(word), maximum + 1

    def following(before, row, last):
        """The letters that can follow a beginning, or None for each letter."""
        if min(row) < maximum:
            return None
        letters = {word[at] for at in range(size) if row[at] <= maximum}
        return letters | {word[at - 1] for at in range(1, size) if word[at] == last and before[at - 1] < maximum}

    # The first len(path) letters of the last term, and for each of its beginnings a row of distances and the next letters.
    path, rows = '', [[far] * (size + 1), [min(at, far) for at in range(size + 1)]]
    nexts, bound, count = [following(*rows, '')], '', 0
    while bound is not None:
        count += 1
        if stopped is not None and count % 256 == 0 and stopped():
            return
        found = index.execute('SELECT term FROM search_term WHERE term>=? ORDER BY term LIMIT 1', (bound,)).fetchone()
        if found is None:
            return
        term, depth = found[0], 0
        while depth < len(path) and term[depth:depth + 1] == path[depth]:
            depth += 1
        del rows[depth + 2:], nexts[depth + 1:]
        while depth < len(term) and nexts[depth] != set():
            letter, last, before, row = term[depth], term[depth - 1:depth], rows[depth], rows[depth + 1]
            depth += 1
            new = [min(depth, far)] + [far] * size
            for at in range(max(1, depth - maximum), min(size, depth + maximum) + 1):
                value = min(row[at] + 1, new[at - 1] + 1, row[at - 1] + (letter != word[at - 1]))
                if at > 1 and letter == word[at - 2] and last == word[at - 1]:
                    value = min(value, before[at - 2] + 1)
                new[at] = min(value, far)
            rows.append(new)
            nexts.append(following(row, new, letter))
        path = term[:depth]
        if depth == len(term) and rows[-1][size] <= maximum:
            yield term, rows[-1][size]
        # The next beginning after this term that can still be near the word.
        after, bound = '', None
        while bound is None:
            letters = nexts[-1]
            if letters is None:
                code = ord(after) + 1 if after else 0
                code = 0xE000 if code == 0xD800 else code       # no text holds the codes between these two
                bound = path + chr(code) if code <= 0x10FFFF else None
            else:
                letter = min((letter for letter in letters if letter > after), default=None)
                bound = None if letter is None else path + letter
            if bound is None:
                if not path:
                    return
                after, path = path[-1], path[:-1]
                rows.pop()
                nexts.pop()


def _typo_query(readers, term: str, stopped) -> str | None:
    """Map each query word to its nearest spellings in the whole vocabularies of the indexes. None: stopped() ended the walk."""
    alternatives = []
    for word in dict.fromkeys(re.findall(r"[^\W_]+", _normalize(term), re.UNICODE)):
        near = {word} if len(word) < 4 else set()
        for distance in range(2 if len(word) <= 5 else 3):
            if near:
                break
            for reader in readers:
                with reader() as index:
                    if index is not None:
                        near.update(candidate for candidate, _ in near_terms(index, word, distance, stopped))
                if stopped():
                    return None
        if not near:
            return ''
        alternatives.append(sorted(near))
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
    """Yield (value of the column, time, count of rows) in this order for a table with row times. A row without a time has ''."""
    if '_last_updated_at' in _columns(source, table):
        yield from map(tuple, source.execute(f"SELECT {column},coalesce(_last_updated_at,''),count(*) FROM {table} "
                                             f"WHERE {column} IS NOT NULL GROUP BY 1,2 ORDER BY 1,2"))


def _compared(old, new, order=lambda row: row):
    """Yield (row, in old, in new) for each row of two lists in one order. The lists stay outside the memory."""
    old, new = iter(old), iter(new)
    left, right = next(old, None), next(new, None)
    while left is not None or right is not None:
        first = right is None or left is not None and order(left) <= order(right)
        second = left is None or right is not None and order(right) <= order(left)
        yield left if first else right, first, second
        if first: left = next(old, None)
        if second: right = next(new, None)


def _related(source, sql, values):
    return {row[0] for row in source.execute(sql, (json.dumps(sorted(values)),))} if values else set()


# The tables with one search document for each row, with the columns of its key.
RECORD_KEYS = {'statement': ('source_statement', 'statement_id,NULL'), 'passage': ('src_source_passage', 'passage_id,NULL'),
               'fact': ('kb_fact', 'fact_id,NULL'), 'resource': ('resource_revision', 'resource_id,revision'),
               'media': ('media_reference', 'media_reference_id,revision')}
# The tables of the written forms and their meanings.
NAME_TABLES = {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'}


class Changes:
    """The records that changed after the build of an index.

    memory is their index, gone holds the keys that the older index must not answer for, and count is their number.
    exact is False for an index without the row times of its build: it cannot show a removed alias, subject or written
    form, and a row that was written with an earlier time.
    """

    def __init__(self, memory, gone, count, exact):
        self.memory, self.gone, self.count, self.exact, self.lock = memory, gone, count, exact, threading.Lock()
        # An active reader keeps this object alive even if the cache replaces its entry.
        weakref.finalize(self, memory.close)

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


class Found:
    """The records of a source that differ from an older index.

    only: the IDs to read, by kind. removed: the keys (kind, ID, revision) that the source does not hold. names is True when a
    meaning or a written form changed. exact is False for an index without the row times of its build. old_times and new_times:
    the rows of search_source_row that go and that come."""

    def __init__(self, exact):
        self.only, self.removed, self.names, self.exact = {}, set(), False, exact
        self.old_times, self.new_times = [], []

    @property
    def count(self):
        return len({(kind, ident) for kind, idents in self.only.items() for ident in idents} | {key[:2] for key in self.removed})


def _changed_records(source, index, token) -> Found:
    """Compare a source with its older index. token names the state of the source at the build of the index."""
    parts = token.removeprefix('stale:').split(':')
    other_file = parts[1:2] != _source_token(source).split(':')[1:2]
    built = max(int(part) for part in (parts[3], parts[5] if len(parts) > 6 else '0'))
    cutoff = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(built / 1e9 - CHANGE_MARGIN))
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    found = Found(index.execute("SELECT 1 FROM search_state WHERE key='source_rows'").fetchone() is not None)

    def unproved(changed_at):
        """True for a row time that does not show an unchanged row. In another file, a time without a part of a second can
        name another write."""
        return not changed_at or changed_at >= cutoff or other_file and not re.search(r'\.\d*[1-9]', changed_at)

    def changed(table, column):
        """The values of a column in the rows of a table that changed after the build, or that carry no time. The row times of
        the build also show the removal of a row and the write of a row with an earlier time."""
        stored = index.execute('SELECT value,time,count FROM search_source_row WHERE source_table=? ORDER BY value,time',
                               (table,)) if found.exact else ()
        if table not in tables:
            return {row[0] for row in stored}
        if '_last_updated_at' not in _columns(source, table):
            return {row[0] for row in source.execute(f'SELECT {column} FROM {table}')} - {None}
        values, times = set(), _row_times(source, table, column)
        if not found.exact:
            return {value for value, changed_at, _ in times if unproved(changed_at)}
        for row, before, now in _compared(stored, times):
            if before != now:
                (found.old_times if before else found.new_times).append((table, *row))
            if before != now or unproved(row[1]):
                values.add(row[0])
        return values

    named = changed('term_alias', 'statement_id') | changed('statement_subject', 'statement_id')
    subjects = changed('subject', 'subject_id') | changed('subject_alias', 'subject_id')
    if 'statement_subject' in tables:
        named |= _related(source, 'SELECT statement_id FROM statement_subject WHERE subject_id IN '
                          '(SELECT value FROM json_each(?))', subjects)
    only = found.only = {
        'statement': changed('source_statement', 'statement_id') | named,
        'passage': changed('src_source_passage', 'passage_id'), 'fact': changed('kb_fact', 'fact_id'),
        'resource': changed('resource_revision', 'resource_id') | changed('resource_detail', 'resource_id'),
        'media': changed('media_reference', 'media_reference_id') | changed('media_segment', 'media_reference_id')}
    if 'src_source_passage' in tables:
        only['passage'] |= _related(source, 'SELECT passage_id FROM src_source_passage WHERE statement_id IN '
                                    '(SELECT value FROM json_each(?))', named)
    if 'resource_revision' in tables:
        only['resource'] |= _related(source, 'SELECT resource_id FROM resource_revision WHERE statement_id IN '
                                     '(SELECT value FROM json_each(?))', only['statement'])
    entities, meanings, forms = (changed(table, column) for table, column in SOURCE_ROWS if table in NAME_TABLES)
    found.names = bool(entities or meanings or forms)
    if NAME_TABLES | {'kb_fact'} <= tables:
        meanings |= _related(source, 'SELECT meaning_id FROM kb_meaning_form WHERE form_id IN (SELECT value FROM json_each(?))', forms)
        entities |= _related(source, 'SELECT entity_id FROM kb_meaning WHERE meaning_id IN (SELECT value FROM json_each(?))', meanings)
        for column in ('subject', 'object'):
            only['fact'] |= _related(source, f'SELECT fact_id FROM kb_fact WHERE {column} IN '
                                     '(SELECT value FROM json_each(?))', entities)
    needs = {'media': 'media_segment', 'resource': 'source_statement'}
    for kind, (table, columns) in RECORD_KEYS.items():
        ident, revision = columns.split(',')
        current = source.execute(f'SELECT {ident},{revision} FROM {table} WHERE {ident} IS NOT NULL ORDER BY 1,2') \
            if {table, needs.get(kind, table)} <= tables else ()
        stored = index.execute('SELECT ident,revision FROM search_meta WHERE kind=? ORDER BY ident,revision', (kind,))
        # SQLite orders NULL before a number and a number before a text.
        for row, before, now in _compared(map(tuple, stored), map(tuple, current),
                                          lambda row: (row[0], row[1] is not None, type(row[1]) is str, row[1] or 0)):
            if now and not before:
                only[kind].add(row[0])
            elif before and not now:
                found.removed.add((kind, *row))
    return found


def _document_rows(index, found) -> dict:
    """The documents of the index for the changed and the removed records: {row number: (kind, ID, revision)}."""
    rows = {}
    for kind, idents in found.only.items():
        idents = idents | {ident for other, ident, _ in found.removed if other == kind}
        for rowid, *key in index.execute('SELECT rowid,kind,ident,revision FROM search_meta WHERE kind=? AND ident IN '
                                         '(SELECT value FROM json_each(?))', (kind, json.dumps(sorted(idents)))):
            if key[1] in found.only[kind] or tuple(key) in found.removed:
                rows[rowid] = tuple(key)
    return rows


def _refreshable(source, index, state, version):
    """The changed records for a refresh of an index, or None when the refresh has to read every document.

    The row times prove the changes, also in a file that replaced the source at its path. Without them, or when half of the
    documents changed, the refresh reads every document."""
    if state.get('version') != version or 'source_rows' not in state:
        return None
    tables = {row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    for table, _ in SOURCE_ROWS:
        if table in tables:
            if '_last_updated_at' not in _columns(source, table) and source.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone():
                return None
        elif index.execute('SELECT 1 FROM search_source_row WHERE source_table=? LIMIT 1', (table,)).fetchone():
            return None
    try:
        found = _changed_records(source, index, state['source'])
    except (KeyError, ValueError, IndexError):      # the state names no file
        return None
    return found if 2 * found.count <= index.execute('SELECT count(*) FROM search_meta').fetchone()[0] else None


def _read_changes(source, index, token):
    """Index the records that changed after the build of an index, in memory.

    Return a Changes object, or None when the file is another file or when too many records changed.
    """
    if token.removeprefix('stale:').split(':')[1:2] != _source_token(source).split(':')[1:2]:
        return None
    found = _changed_records(source, index, token)
    if found.count > CHANGED_RECORDS:
        return None
    memory = sqlite3.connect(':memory:', check_same_thread=False)
    try:
        _schema(memory)
        # The trigrams cost most of the build time. A query for a part of a word scans these few records instead.
        _index_rows(memory, _documents(source, found.only), trigrams=False)
        memory.execute('INSERT INTO search_term SELECT term,doc FROM search_vocab')
        memory.commit()
        return Changes(memory, frozenset(_document_rows(index, found).values()), found.count, found.exact)
    except BaseException:
        memory.close()
        raise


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
    if hasattr(source, 'open_index'):       # the triggers of a server keep its index equal to its records
        return
    index = _open_layers(source)[0]
    if index is not None:
        index.close()


class Counted:
    """The row number and the score of each match of some word rules: one pass over the matches serves every page.

    A rule holds the count of its own matches, and their row numbers and scores as soon as a call needs them. 16 bytes hold
    one match. A later call adds the lists of a further rule and changes no list."""

    def __init__(self):
        self.lists = {}         # word rule -> (row numbers, scores)
        self.counts = {}        # word rule -> count of the matches that no earlier rule gives
        self.common = {}        # the common words of the rules: {word: count of its documents}
        self.more = None        # True when further records hold some of the words


class Hits:
    """All matches of one query in one source, in their order. A row is (layer, row number, kind, ID, revision, score)."""

    def __init__(self, rows=(), mode='auto', term='', tokens=(), rules=None, total=None, counted=None):
        self.total = len(rows) if total is None else total      # all matches. rows can hold the first ones only (_window)
        # The row number and the score of every match, for a call that asks for more of its rows (match_keys, _counted).
        self.counted = counted
        # rules: the word rule of each match by (kind, ID, revision). tokens: words of the query, for each rule or for all.
        self.rows, self.mode, self.term, self.tokens, self.rules = rows, mode, term, tokens, rules or {}

    def fields(self, source, rows):
        """Return the text fields and the names of the matched fields of some rows, by kind, ID and revision."""
        index, _, changes = _open_layers(source)
        if index is None:
            return {}
        literal = _normalize(self.term.replace('*', '').replace('?', ''))
        result = {}
        try:
            known = index.texts([row[1] for row in rows]) if hasattr(index, 'texts') else None      # a server gives the texts in one read
            for layer, rowid, kind, ident, revision, _ in rows:
                if layer and changes is None:
                    continue
                with changes.reader() if layer else nullcontext(index) as texts:
                    values = known.get(rowid) if known is not None else texts.execute(
                        'SELECT identifier,title,body,alias,subject FROM search_fts WHERE rowid=?', (rowid,)).fetchone()
                if values is None:
                    continue
                matched = []
                rule = self.rules.get((kind, ident, revision))
                tokens = self.tokens.get(rule, ()) if isinstance(self.tokens, dict) else self.tokens
                for field, value in zip(FIELDS, values):
                    text = _normalize(value or '')
                    if text and (self.mode in {'substring', 'wildcard'} and literal in text
                                 or any(token in text for token in tokens)):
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


def language_condition(column, language):
    """The SQL condition for a language, and its values. column holds lower-case tags with commas between them.

    "en" also takes "en-US". "und" takes a record without a recorded language.
    """
    language=language.casefold()
    condition=f"(','||coalesce({column},'')||',' LIKE ? OR ','||coalesce({column},'')||',' LIKE ?"
    return (condition+(f" OR coalesce({column},'')='')" if language=='und' else ')'),
            [f'%,{language},%',f'%,{language}-%'])


def speaks(languages, language):
    """The comparison of language_condition for a text of tags with commas between them."""
    tags=[tag for tag in (languages or '').casefold().split(',') if tag]
    return not language or language=='und' and not tags or any(
        tag==language or tag.startswith(language+'-') for tag in tags)


def _conditions(args, kinds, language, subject):
    """Return the SQL conditions on search_meta for the filters of a request, with their values."""
    filters=[]
    params=[]
    if kinds:
        filters.append('m.kind IN ('+','.join('?' for _ in kinds)+')');params.extend(kinds)
    if language:
        condition,values=language_condition("lower(m.language)",language)
        filters.append(condition);params.extend(values)
    if subject: filters.append("m.subject LIKE ? ESCAPE '\\'");params.append('%'+_literal(_normalize(subject))+'%')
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
            # An index of an earlier build holds 'false' also for a fact that records neither of the two fields.
            filters.append("(m.annotations LIKE '%\"unresolved\":%' OR m.annotations LIKE '%\"verification_status\":%')")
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


def _tokens(text):
    """The words of a text in the form and in the order of the word index."""
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute(f'CREATE VIRTUAL TABLE texts USING fts5(text,{TOKENIZER})')
        db.execute("CREATE VIRTUAL TABLE words USING fts5vocab(texts,'instance')")
        db.execute('INSERT INTO texts VALUES(?)',(text,))
        return [row[0] for row in db.execute('SELECT term FROM words ORDER BY offset')]


def _part_texts(index, part, documents):
    """Yield the row number and the texts of each document that can hold a part of a text. Some of them do not hold it.

    The part can cross a space or a punctuation mark. A word of the document then ends with its first word, the inner words
    are complete words of the document, and a word of the document begins with its last word. The rarest of these conditions
    gives the documents. A frequent part, or a part without a letter or a digit, reads the text of each document."""
    texts='SELECT rowid,identifier,title,body,alias,subject FROM search_fts '
    words=_tokens(part)
    choices=[]              # (count of the documents, matches of the word index that give them)
    if words:
        first,rest=words[0],[f'"{word}"' for word in dict.fromkeys(words[1:-1])]+[f'"{words[-1]}"*']*(len(words)>1)
        place='substr(term,-length(?))=?' if rest else 'instr(term,?) AND ?'
        values=(first,first) if rest else (first,1)
        if len(first)>=3:
            runs=' AND '.join('"'+first[at:at+3]+'"' for at in range(len(first)-2))
            place,values='rowid IN (SELECT rowid FROM search_parts WHERE search_parts MATCH ?) AND '+place,(runs,*values)
        found=index.execute('SELECT term,documents FROM search_term WHERE '+place,values).fetchall()
        choices.append((sum(count for _,count in found),[f'"{word}"' for word,_ in found]))
        for number,word in enumerate(words[1:],1):
            choices.append((_documents_with(index,word,number==len(words)-1),[' AND '.join(rest)]))
    if not choices or (choice:=min(choices,key=lambda item:item[0]))[0]>documents/3:
        yield from index.execute(texts+'WHERE '+' OR '.join(f'instr({field},?)' for field in FIELDS),[part]*len(FIELDS))
        return
    seen=set()
    for match in choice[1]:
        for row in index.execute(texts+'WHERE search_fts MATCH ?',(match,)):
            if row[0] not in seen:
                seen.add(row[0])
                yield row


FIELD_WEIGHTS = (8.0, 5.0, 1.0, 6.0, 4.0)


def part_matches(index, parts) -> dict:
    """The documents of a compact index that hold each part of a text: {row number: score}.

    The words of the index give the candidates, and their texts prove the match. The score is bm25 of an index with the runs
    of three characters of the complete texts: a text of n characters has n-2 runs."""
    count,runs=json.loads(index.execute("SELECT value FROM search_state WHERE key='runs'").fetchone()[0])
    scores=None
    for part in parts:
        found={}
        for rowid,*fields in _part_texts(index,part,count):
            weight=0.0
            for field,value in zip(fields,FIELD_WEIGHTS):
                at=field.find(part)
                while at>=0:
                    weight+=value
                    at=field.find(part,at+1)
            if weight: found[rowid]=weight,_runs(fields)
        if not found: return {}
        rarity=math.log((count-len(found)+.5)/(len(found)+.5))
        rarity=rarity if rarity>0 else 1e-6
        # The program computes bm25 of SQLite. The last digit can differ, because SQLite can join a product and a sum in one step.
        scores={rowid:(0.0 if scores is None else scores[rowid])+rarity*((weight*2.2)/(weight+1.2*(1-.75+.75*size/(runs/count))))
                for rowid,(weight,size) in found.items() if scores is None or rowid in scores}
    return {rowid:-1.0*score for rowid,score in scores.items()}


def match_order(row):
    """The place of a row (layer, row number, kind, ID, revision, score) in the order of the matches."""
    return row[5],row[2],row[3],type(row[4]) is str,row[4] or 0


def common_state(common):
    """The keys of the state for the common words of a search: {word: count of its documents}."""
    return dict(common_words=[dict(word=word,documents=count) for word,count in sorted(common.items())],count_is_minimum=True) if common else {}


def match_keys(source: sqlite3.Connection, alias: str, args: dict, deadline: float | None = None, *, changes: bool = False):
    """Return every match of a query as Hits, and the state of the source. No count limits the matches.

    changes=True also answers from an index that is older than its source, together with the changed records.
    args['_window'] asks for the first matches only, in the modes auto and question. The call then reads the row number and the
    score of each match, and the identity of the first ones. Hits.total holds the count of all matches. The reply holds more rows
    when the first ones need another way. args['_counted'] gives Hits.counted of an earlier call with the same words, filters
    and index: the call then reads no match again.
    args['_records'] holds (kind, ID) pairs. The reply then holds the matches among them, in their order. args['_any'] also gives
    the matches of some of the words. With args['_counted'], the lists of the earlier call give them.

    The state names common_words when a question also holds a rarer word: a record that holds common words only is no match.
    When no record of the filters holds a rarer word, the common words select their records.
    args['common_documents'] sets the count of records above which a word is common, and 0 gives every match.
    args['_page'] is the count of matches that the reply shows. A server collection then gives matches after the time limit too
    (found_so_far), for the time rest_seconds of its profile.
    """
    started=time.monotonic()
    validate_annotation_filters(args.get('annotation_filters',{}))
    cancel_event=args.get('_cancel_event')
    stopped=lambda: bool((deadline is not None and time.monotonic()>deadline) or
                         (cancel_event is not None and cancel_event.is_set()))
    try:
        index,state,changed=_open_layers(source) if changes else (*_open_index(source),None)
    except sqlite3.OperationalError as error:       # the time ended before a server collection of an earlier program had its word index
        if str(error)!='interrupted' or not stopped(): raise
        cancelled=cancel_event is not None and cancel_event.is_set()
        return Hits(),dict(kb=alias,index='cancelled' if cancelled else 'deadline-exceeded',outcome='incomplete',count=0,has_more=False,
                           reason='search cancelled' if cancelled else 'search deadline reached: the collection has no stored word index, and each call '
                           'makes one. The next kb/collection_load.py load gives the collection its word index',elapsed_ms=(time.monotonic()-started)*1000)
    if index is None:
        return Hits(),dict(kb=alias,index=state,count=0,reason='search index is '+state)
    rows=[];rules={};tokens={};steps=[];filters=[];params=[];filter_only=False;channel=mode=term=nearest=None
    def failed(reason=None):
        cancelled=cancel_event is not None and cancel_event.is_set()
        if not cancelled and not reason and '_page' in args and '_records' not in args and hasattr(source,'index_part'):
            return found_so_far()
        return Hits(),dict(kb=alias,index='cancelled' if cancelled else 'unavailable' if reason else 'deadline-exceeded',
                           outcome='incomplete',count=0,has_more=False,
                           reason='search cancelled' if cancelled else reason or 'search deadline reached',
                           elapsed_ms=(time.monotonic()-started)*1000)
    def found_so_far():
        """The matches that a server collection gives after the time limit, each one with the exact meaning of the mode.

        First the complete statements get a small part of the time: the index of the server finds a rare word at once. Then the search reads the
        records in ranges of their numbers, from the first one, until the page is full. Each range is a complete search in few records."""
        source.begin_rest();rest=source.rest_seconds/2;begun=time.monotonic();end=begun+rest       # the other half stays for the records of the matches
        order={rule:place for place,(rule,_) in enumerate(steps)}
        found=[(order.get(rules.get(row[2:5]),0),*row) for row in rows or ()];own,held=dict(rules),dict(tokens)
        inner={name:value for name,value in args.items() if name not in ('_page','_window','_counted')}
        if mode=='typo':        # the words of the complete collection decide which word is the nearest one
            index.set_progress_handler(lambda: int(time.monotonic()>end or cancel_event is not None and cancel_event.is_set()),1000)
            try: inner['_typo']=nearest or _typo_query([lambda: nullcontext(index)],term,lambda: time.monotonic()>end)
            except sqlite3.OperationalError as error:
                if str(error)!='interrupted': raise
            if not inner.get('_typo'): inner=None
        read=last=0;size=FIRST_RANGE;total=None        # total: the count of all matches, when the complete statements ended
        def ask(part,until,**more):
            nonlocal held,total
            with source.index_part(part): hits,state=match_keys(source,alias,{**inner,**more},until)
            if state['index']!='ready': return False
            for row in hits.rows:
                if row[2:5] not in own: own[row[2:5]]=hits.rules.get(row[2:5])
                found.append((order.get(own[row[2:5]],0),*row))
            held={**held,**hits.tokens} if isinstance(hits.tokens,dict) else held or hits.tokens
            if part is index: total=hits.total
            return True
        if inner and not found and not ask(index,min(end,begun+rest*WHOLE_SHARE),_window=args['_page']):
            index.set_progress_handler(lambda: int(time.monotonic()>end or cancel_event is not None and cancel_event.is_set()),1000)
            try: last=index.last_record()
            except sqlite3.OperationalError as error:
                if str(error)!='interrupted': raise
            while read<last and len(found)<args['_page'] and time.monotonic()<end:
                clock=time.monotonic()
                if not ask(index.part_with(read,read+size),end): break
                read+=size
                size=max(1,int(size*min(4,max(.25,rest*RANGE_SHARE/max(time.monotonic()-clock,1e-3)))))
            some={place for rule,place in order.items() if rule in (ANY,ANY_BEGINNING)}
            if mode=='auto' and any(row[0] not in some for row in found): found[:]=[row for row in found if row[0] not in some]
        found.sort(key=lambda row:(row[0],match_order(row[1:])))
        some=[rule for rule in (ANY,ANY_BEGINNING) if rule in own.values()] if mode=='auto' else []
        after=f' in the {rest:.3g} seconds after it' if rest<math.inf else ' after it'
        if total is not None: reason=f'the word search ended{after} and found {total} matches'
        else:
            reason=f'the reply holds the {len(found)} matches found until the time limit and{after}'+(f', in {min(read,last)} of {last} records' if last else '')+', and their order is incomplete'
            if some and found: reason+='. These records hold some of the words only'
            total=len(found)
        return Hits([row[1:] for row in found],mode,term,held or WORD.findall(_normalize(term)),{key:rule for key,rule in own.items() if rule},total),dict(
            kb=alias,index='deadline-exceeded',outcome='incomplete',count=total,counted=total,has_more=total>len(found),elapsed_ms=(time.monotonic()-started)*1000,
            reason=f'search deadline reached: {reason}')
    index.set_progress_handler(lambda: int(stopped()),1000)
    def reader(number):
        return changed.reader(stopped) if number else nullcontext(index)
    layers=[0] if changed is None else [0,1]
    try:
        mode=args.get('mode','auto');term=args.get('term','')
        if mode not in {'auto','exact','phrase','prefix','substring','wildcard','typo','question','runs'}:
            raise ValueError('unsupported search mode')
        if not isinstance(term,str): raise ValueError('term must be a string')
        if mode=='auto' and term.strip().startswith('"') and term.strip().endswith('"'):
            mode='phrase'
        if stopped(): return failed()
        kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
        if kinds and any(k not in KINDS for k in kinds): raise ValueError('unsupported search kind')
        language=(args.get('language') or '').casefold();subject=args.get('subject') or ''
        if language and not re.fullmatch(LANGUAGE_TAG,language):
            raise ValueError('language must be a BCP 47 language tag')
        if len(subject)>256: raise ValueError('subject must be at most 256 characters')
        steps=word_steps(term) if mode=='auto' else []
        channel,query=_fts_query(term,mode)
        if mode=='runs':
            # Words of a script without spaces are parts of a longer run. The trigram index finds each part of three
            # characters or more. The other words stay whole words.
            groups=args.get('_groups') or word_steps(term)[0][1]
            parts=[group[0][0] for group in groups if _unspaced(group[0][0])]
            spaced=[group for group in groups if not _unspaced(group[0][0])]
            long=[word for word in parts if len(word)>=3]
            channel,query=('trigram' if long else 'scan' if parts else 'none'),' AND '.join(f'"{word}"' for word in long or parts)
        if mode=='typo':
            channel='fts';query=nearest=args.get('_typo') or _typo_query([partial(reader,number) for number in layers],term,stopped)
            if query is None: return failed()
        if stopped(): return failed()
        if kinds:
            # A condition that each record satisfies costs one comparison for each match.
            others_held=False
            for number in layers:
                with reader(number) as layer:
                    if layer is None: return failed()
                    others_held=others_held or any(layer.execute('SELECT 1 FROM search_meta WHERE kind=? LIMIT 1',(kind,)).fetchone()
                                                   for kind in sorted(KINDS-set(kinds)))
            if not others_held: kinds=None
        filters,params=_conditions(args,kinds,language,subject)
        annotation_filters=args.get('annotation_filters') or {}
        filter_only=not term.strip()        # without a term, the filters alone select the records
        table='search_tri' if channel=='trigram' else 'search_fts'
        compact=(index.execute("SELECT value FROM search_state WHERE key='version'").fetchone() or ('',))[0]==FORMATS['compact']
        ranked=False;scan=None;literals=None
        if mode=='exact' and not filter_only:
            clause=''.join(' AND '+item for item in filters)
            sql=('SELECT m.rowid,m.kind,m.ident,m.revision,1.0 FROM search_meta m WHERE m.ident=?'+clause+
                 ' UNION SELECT m.rowid,m.kind,m.ident,m.revision,1.0 FROM search_alias AS a INDEXED BY search_alias_exact '
                 'JOIN search_meta m ON m.kind=a.kind AND m.ident=a.ident AND m.revision IS a.revision '
                 'WHERE a.normalized=?'+clause)
            values=[term.strip(),*params,query,*params]
            if compact:
                scan=sql,values         # the changed records have their names in the index in memory
                sql+=(" UNION SELECT m.rowid,m.kind,m.ident,m.revision,1.0 FROM json_each(?) j CROSS JOIN search_meta m "
                      "ON m.kind='fact' AND m.ident=j.value WHERE 1"+clause)
                values=[*values,json.dumps(sorted(ident for kind,ident,_ in named_keys(index,source,query) if kind=='fact')),*params]
        elif filter_only:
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
                patterns=['%'+_literal(word)+'%' for word in parts if channel=='scan' or len(word)<3]
                if spaced:
                    clauses.append('m.rowid IN (SELECT rowid FROM search_fts WHERE search_fts MATCH ?)')
                    values.append(_fts_groups(spaced))
            elif channel=='scan':
                patterns=['%'+_literal(query)+'%']
            for pattern in patterns:
                clauses.append('('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')')
                values.extend([pattern]*len(FIELDS))
            texts=' JOIN search_fts f ON f.rowid=m.rowid' if patterns else ''
            if channel=='trigram' and changed is not None:
                part=clauses,values
                if mode=='runs':
                    known=[pattern for word in parts if (pattern:='%'+_literal(word)+'%') not in patterns]
                    part=([*clauses,*['('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')']*len(known)],
                          [*values,*(pattern for pattern in known for _ in FIELDS)])
                elif not patterns:
                    part=([*clauses,'('+' OR '.join(f"f.{field} LIKE ? ESCAPE '\\'" for field in FIELDS)+')'],
                          [*values,*['%'+_literal(query[1:-1].replace('""','"'))+'%']*len(FIELDS)])
                scan=('SELECT m.rowid,m.kind,m.ident,m.revision,-1.0/(1+length(f.title)+length(f.body)) FROM search_meta m '
                      'JOIN search_fts f ON f.rowid=m.rowid WHERE '+' AND '.join(part[0]),part[1])
            if channel=='scan':
                sql='SELECT m.rowid,m.kind,m.ident,m.revision,0.0 FROM search_meta m'+texts
            elif channel=='trigram' and compact:
                # part_matches gives the score of each row number.
                ranked=True;literals=long if mode=='runs' else [query[1:-1].replace('""','"')]
                sql='SELECT m.rowid,m.kind,m.ident,m.revision,0.0 FROM json_each(?) j CROSS JOIN search_meta m ON m.rowid=j.value'+texts
            else:
                ranked=True;values=[query,*values]
                sql=(f'WITH hits AS (SELECT rowid,bm25({table},8.0,5.0,1.0,6.0,4.0) AS score FROM {table} '
                     f'WHERE {table} MATCH ?) SELECT m.rowid,m.kind,m.ident,m.revision,hits.score '
                     'FROM hits JOIN search_meta m ON m.rowid=hits.rowid'+texts)
            if clauses: sql+=' WHERE '+' AND '.join(clauses)
        def match_text(rule,groups):
            """The full-text match of a word rule. The first rule of the mode auto keeps a repeated word, which counts again in bm25."""
            return query if mode=='auto' and rule==TYPED else _fts_groups(groups)
        def common_here(groups):
            """The common words of a rule. {} when no record of the filters holds another word: each word then selects its records."""
            often=common_words(index,groups,args.get('common_documents'))
            if not often: return often
            # The chosen records are no filter of the request.
            held,values=(filters,params) if chosen is None else (filters[:-1],params[:-1])
            for number in layers:
                with reader(number) as layer:
                    if layer is None: return often      # the time ended, and the next read of this layer states it
                    for row in layer.execute('SELECT m.kind,m.ident,m.revision FROM search_fts JOIN search_meta m ON m.rowid=search_fts.rowid '
                                             'WHERE search_fts MATCH ?'+''.join(' AND '+item for item in held),(_fts_rare(groups[0],often),*values)):
                        if number or changed is None or tuple(row) not in changed.gone: return often
            return {}
        def answer(sql,values,ranked,scan=None):
            """The ordered matches of one statement in each layer, or None when the time ended."""
            found=[]
            for number in layers:
                with reader(number) as layer:
                    if layer is None: return None
                    if literals and not number:
                        scores=part_matches(index,literals)
                        rows=[(0,*row[:4],scores[row[0]]) for row in layer.execute(sql,(json.dumps(list(scores)),*values))]
                    else:
                        rows=[(number,*row) for row in layer.execute(*(scan if number and scan else (sql,values)))]
                if number==0 and changed is not None:
                    rows=[row for row in rows if tuple(row[2:5]) not in changed.gone]
                rows.sort(key=match_order)
                found.append(rows)
            if len(found)==1: return found[0]
            if ranked:
                # BM25 of the changed records comes from another collection. The ranks join, not the values.
                return [row for _,_,row in sorted(((rank,number,row) for number,part in enumerate(found)
                                                   for rank,row in enumerate(part)),key=lambda item:item[:2])]
            return sorted(found[0]+found[1],key=lambda row:(row[2],row[3],type(row[4]) is str,row[4] or 0))
        def first_matches(size,counted):
            """The first matches of the word rules: (rows, rule of each one, words of each rule). None when no rule gives a match, or
            when the usual way has to read them."""
            if changed is not None or any(len(groups)>FIRST_WORDS or any(_unspaced(word) for group in groups for word,_ in group)
                                          for _,groups in steps):
                return None
            held=' JOIN search_meta m ON m.rowid=search_fts.rowid' if filters else ''
            where=' WHERE search_fts MATCH ?'+''.join(' AND '+item for item in filters)
            rows,rules,tokens,given,used,later=[],{},{},0,None,steps       # given: count of the matches so far. used: the match of them all
            for place,(rule,groups) in enumerate(steps):
                if rule in (ANY,ANY_BEGINNING):
                    if given or mode=='auto' and annotation_filters: break
                    later=steps[place+1:]
                    often=common_here(groups)
                    counted.common.update((word,count) for (word,_),count in often.items())
                    match,used=(_fts_common(groups[0],often),_fts_rare(groups[0],often)) if often else [_fts_groups(groups)]*2
                else:
                    often,match=None,match_text(rule,groups)
                    used=match
                # Each rule accepts the matches of the rule before it, so the difference of two counts gives its own matches.
                if len(rows)<size and rule not in counted.lists:
                    earlier={ident for numbers,_ in counted.lists.values() for ident in numbers}
                    numbers,scores=array('q'),array('d')
                    for ident,score in index.execute(f'SELECT search_fts.rowid,bm25(search_fts,8.0,5.0,1.0,6.0,4.0){"/2" if often else ""} '
                                                     'FROM search_fts'+held+where,(match,*params)):
                        if ident not in earlier:
                            numbers.append(ident);scores.append(score)
                    counted.counts[rule]=len(numbers)
                    counted.lists[rule]=numbers,scores
                elif rule not in counted.counts:
                    counted.counts[rule]=index.execute('SELECT count(*) FROM search_fts'+held+where,(match,*params)).fetchone()[0]-given
                given+=counted.counts[rule]
                tokens[rule]=[word for group in groups for word,_ in group]
                wanted=size-len(rows)
                if wanted<=0 or not counted.counts[rule]: continue
                numbers,scores=counted.lists[rule]
                # The score decides first, so only the matches up to the last score of the page need their identity.
                last=nsmallest(wanted,scores)[-1] if wanted<len(scores) else math.inf
                found={ident:score for ident,score in zip(numbers,scores) if score<=last}
                part=[(0,*row,found[row[0]]) for row in index.execute(
                    'SELECT m.rowid,m.kind,m.ident,m.revision FROM json_each(?) j CROSS JOIN search_meta m ON m.rowid=j.value',
                    (json.dumps(list(found)),))]
                part.sort(key=match_order)
                for row in part[:wanted]:
                    rules[row[2:5]]=rule
                    rows.append(row)
            if not given: return None
            if counted.more is None:
                counted.more=mode=='auto' and any(
                    index.execute('SELECT 1 FROM search_fts'+held+where+' LIMIT 1',(f'({_fts_groups(groups)}) NOT ({used})',*params)).fetchone()
                    for rule,groups in later if rule in (ANY,ANY_BEGINNING))
            return rows,rules,tokens
        def known_matches(counted):
            """The matches among the chosen row numbers from the lists of an earlier pass: (rows, rule of each one). None when a rule without
            a list can hold one of them."""
            # The last condition of filters names the chosen row numbers.
            rest={row[0] for row in index.execute('SELECT m.rowid FROM json_each(?) j CROSS JOIN search_meta m ON m.rowid=j.value'+
                  (' WHERE '+' AND '.join(filters[:-1]) if filters[:-1] else ''),(params[-1],*params[:-1]))}
            rows,rules=[],{}
            for rule,groups in steps:
                if not rest or not counted.counts.get(rule): continue
                if rule not in counted.lists:
                    if index.execute('SELECT 1 FROM search_fts WHERE search_fts MATCH ? AND rowid IN (SELECT value FROM json_each(?)) LIMIT 1',
                                     (_fts_groups(groups),json.dumps(sorted(rest)))).fetchone(): return None
                    continue
                found={ident:score for ident,score in zip(*counted.lists[rule]) if ident in rest}
                rest-=found.keys()
                for row in index.execute('SELECT m.rowid,m.kind,m.ident,m.revision FROM json_each(?) j CROSS JOIN search_meta m ON m.rowid=j.value',
                                         (json.dumps(list(found)),)).fetchall():
                    rules[tuple(row[1:4])]=rule
                    rows.append((0,*row,found[row[0]]))
            order={rule:place for place,(rule,_) in enumerate(steps)}
            return sorted(rows,key=lambda row:(order[rules[row[2:5]]],match_order(row))),rules
        chosen=None
        if '_records' in args:
            chosen=[row[0] for row in index.execute('SELECT m.rowid FROM json_each(?) j CROSS JOIN search_meta m '
                    "ON m.kind=j.value->>0 AND m.ident=j.value->>1",(json.dumps(sorted(args['_records'])),))]
            if not args.get('_any'): steps=[step for step in steps if step[0] not in (ANY,ANY_BEGINNING)]
            filters.append('m.rowid IN (SELECT value FROM json_each(?))');params.append(json.dumps(chosen))
            if args.get('_counted') and changed is None:
                found=known_matches(args['_counted'])
                if found:
                    return Hits(found[0],mode,term,{},found[1]),dict(kb=alias,index='ready',count=len(found[0]),has_more=False,
                                                                     elapsed_ms=(time.monotonic()-started)*1000)
        if mode=='question': steps=question_steps(term)
        if args.get('_window') and steps and channel=='fts' and not filter_only and chosen is None:
            counted=args.get('_counted') or Counted()
            found=first_matches(args['_window'],counted)
            if found:
                rows,rules,tokens=found
                total=sum(counted.counts.values())
                return Hits(rows,mode,term,tokens,rules,total,counted),dict(
                    kb=alias,index='ready',count=total,has_more=False,elapsed_ms=(time.monotonic()-started)*1000,words=dict(counted.counts),
                    **({'subject_words_omitted':[word for word,_ in dict(steps)[ANY][0]]} if counted.more else {}),
                    **common_state(counted.common))
        # The loop over the word rules reads the matches of a question.
        rows=[] if (mode=='question' or chosen is not None) and channel=='fts' else answer(sql,values,ranked,scan)
        if rows is None: return failed()
        common={};counts={};omitted=[]        # rules: the first rule of each match
        def add(rule,new):
            """Append the matches that no earlier rule gave."""
            before=len(rows)
            for row in new:
                if row[2:5] not in rules:
                    rules[row[2:5]]=rule
                    rows.append(row)
            counts[rule]=counts.get(rule,0)+len(rows)-before
        def others(groups):
            """True when a match of the groups has no rule yet, None when the time ended."""
            query=('SELECT m.kind,m.ident,m.revision FROM search_fts JOIN search_meta m ON m.rowid=search_fts.rowid '
                   'WHERE search_fts MATCH ?'+''.join(' AND '+item for item in filters))
            for number in layers:
                with reader(number) as layer:
                    if layer is None: return None
                    for row in layer.execute(query,(_fts_groups(groups),*params)):
                        if tuple(row) not in rules and not (number==0 and changed is not None and tuple(row) in changed.gone):
                            return True
            return False
        def words(rule,groups):
            # The row numbers find a match without the score of each other match.
            if chosen is not None and not index.execute('SELECT 1 FROM search_fts WHERE search_fts MATCH ? AND rowid IN '
                                                        '(SELECT value FROM json_each(?)) LIMIT 1',(_fts_groups(groups),json.dumps(chosen))).fetchone():
                return []
            match=' WHERE '+' AND '.join(filters) if filters else ''
            often=common_here(groups) if rule in (ANY,ANY_BEGINNING) else {}
            common.update((word,count) for (word,_),count in often.items())
            match_all=_fts_common(groups[0],often) if often else match_text(rule,groups)
            return answer(f'WITH hits AS (SELECT rowid,bm25(search_fts,8.0,5.0,1.0,6.0,4.0){"/2" if often else ""} AS score FROM search_fts '
                          'WHERE search_fts MATCH ?'+(' AND +rowid IN (SELECT value FROM json_each(?))' if chosen is not None else '')+
                          ') SELECT m.rowid,m.kind,m.ident,m.revision,hits.score FROM hits JOIN search_meta m ON m.rowid=hits.rowid'+match,
                          (match_all,*([json.dumps(chosen)] if chosen is not None else []),*params),True)
        def runs(groups):
            """The matches inside a run of a script without spaces. The word index keeps such a run as one word."""
            several=len(groups)==1 and len(groups[0])>1
            gathered=[]
            for part in ([[item] for item in groups[0] if _unspaced(item[0])] if several else [groups]):
                if not any(_unspaced(group[0][0]) for group in ([part] if several else part)): continue
                found,state=match_keys(source,alias,{**args,'mode':'runs','_groups':[part] if several else part},
                                       deadline,changes=changes)
                if state['index'] not in {'ready','stale-with-changes'}: return None
                gathered+=found.rows
            return gathered
        if steps and channel=='fts' and not filter_only:
            first,rows=rows,[]
            for number,(rule,groups) in enumerate(steps):
                if stopped(): return failed()
                if rule==ANY_BEGINNING and mode=='question' and rows: break
                if rule in (ANY,ANY_BEGINNING) and mode=='auto' and (rows or annotation_filters):
                    # The records with only some of the words stay outside. The state names the words.
                    if omitted: continue
                    more=bool(rows) and others(groups)
                    inside=runs(groups) if rows and more is False else []
                    if more is None or inside is None: return failed()
                    more=more or any(row[2:5] not in rules for row in inside)
                    if more: omitted=[word for word,_ in dict(steps)[ANY][0]]
                    continue
                if rule==BEGINNINGS and len(groups)>FIRST_WORDS and not words(rule,groups[:FIRST_WORDS]):
                    if stopped(): return failed()
                    counts[rule]=0
                    continue
                new=words(rule,groups) if number or mode=='question' or chosen is not None else first
                inside=None if new is None else runs(groups)
                if inside is None: return failed()
                add(rule,new);add(rule,inside)
                tokens[rule]=[word for group in groups for word,_ in group]
        if not tokens:
            tokens=[value for token in (re.findall(r'"([^\"]+)"',query) if mode=='typo' else WORD.findall(term))
                    if (value:=_normalize(token))]
        result=dict(kb=alias,index='ready' if changed is None else 'stale-with-changes',count=len(rows),has_more=False,
                    elapsed_ms=(time.monotonic()-started)*1000)
        if counts: result['words']=counts
        if omitted: result['subject_words_omitted']=omitted
        result.update(common_state(common))
        if changed is not None:
            result.update(outcome='complete',index_cause='stale',changed_records=changed.count,
                          changes_exact=changed.exact)
        return Hits(rows,mode,term,tokens,rules),result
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
    hits,state=match_keys(source,alias,{'_window':offset+limit,**args},deadline)
    page=hits.rows[offset:offset+limit]
    texts=hits.fields(source,page) if page else {}
    output=[]
    for _,_,kind,ident,revision,score in page:
        fields,matched=texts.get((kind,ident,revision),(dict.fromkeys(FIELDS[1:],''),[]))
        output.append(dict(kind=kind,id=ident,revision=revision,score=float(score),matches=matched,fields=fields))
    if state['index']=='ready':
        state.update(count=len(output),total=hits.total,has_more=hits.total>offset+len(output))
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
    """Scan the source under a SQLite deadline when it has no usable index. cap=None gives every match.

    The scan reads the documents of the index and applies its word rules, so both give the same records."""
    term=args.get('term','');mode=args.get('mode','auto')
    if not isinstance(term,str): raise ValueError('term must be a string')
    term=term if term.strip() else ''
    needle=_normalize(term.strip('"'));started=time.monotonic();cancel_event=args.get('_cancel_event')
    if mode=='auto' and term.strip().startswith('"') and term.strip().endswith('"'): mode='phrase'
    kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
    language=(args.get('language') or '').casefold();subject=_normalize(args.get('subject') or '')
    media_types=args.get('media_types') or []
    cancelled=lambda: cancel_event is not None and cancel_event.is_set()
    stopped=lambda: bool(time.monotonic()>deadline or cancelled())
    def state(outcome,count,reason,**more):
        return dict(kb=alias,index='bounded-readonly-fallback',outcome=outcome,count=count,
                    has_more=cap is not None and count>=cap,elapsed_ms=(time.monotonic()-started)*1000,reason=reason,**more)
    if stopped():
        return [],state('incomplete',0,'search cancelled' if cancelled() else 'search deadline reached')
    steps=[] if not term else word_steps(term) if mode=='auto' else question_steps(term) if mode=='question' else []
    unknown=0
    def allowed(document):
        """Apply the filters. A record without a recorded language counts apart when a language is asked."""
        nonlocal unknown
        kind,_,_,languages,subject_text,*_,media_type=document[:12]
        if subject and subject not in _normalize(subject_text): return False
        if kind=='media' and media_types and media_type not in media_types: return False
        if speaks(languages,language): return True
        unknown+=not any(languages.split(','))
        return False
    def rule_of(texts,words):
        """The place of the first word rule that a document satisfies, or None."""
        joined=' '.join(texts)
        def holds(word,begins):
            return (word in words or begins and any(other.startswith(word) for other in words) or
                    _unspaced(word) and word in joined)
        for number,(_,groups) in enumerate(steps):
            if groups and all(any(holds(*item) for item in group) for group in groups): return number
        return None
    def matches(document):
        """0 for a match, the place of the word rule in the modes auto and question, None for no match."""
        if not term: return 0
        ident,aliases=document[1],[label for label,_ in document[10]]
        if mode=='exact':
            return 0 if _normalize(ident)==needle or any(_normalize(label)==needle for label in aliases) else None
        texts=[_normalize(str(value)) for value in document[5:10] if value]
        if mode=='substring': return 0 if any(needle in text for text in texts) else None
        words=[word for text in texts for word in WORD.findall(text)]
        if steps: return rule_of(texts,set(words))
        if mode=='phrase':
            wanted=' '+' '.join(WORD.findall(needle))+' '
            return 0 if wanted.strip() and any(wanted in ' '+' '.join(WORD.findall(text))+' ' for text in texts) else None
        if mode=='prefix':
            starts=WORD.findall(needle)
            return 0 if starts and all(any(word.startswith(start) for word in words) for start in starts) else None
        if mode=='wildcard':
            return 0 if all(any(fnmatchcase(word,_normalize(part)) for word in words) for part in term.split()) else None
        if mode=='typo':
            return 0 if any(difflib.SequenceMatcher(None,wanted,word).ratio()>=0.70
                            for wanted in needle.split() for word in words) else None
        return 0 if all(word in words for word in WORD.findall(needle)) else None
    def shown(document,place,fields=('bounded-scan',)):
        row=dict(kind=document[0],id=document[1],revision=document[2],score=float(place),matches=list(fields),
                 fields=dict(title=document[6],body=document[7],alias=document[8],subject=document[9]))
        if steps: row['words']=steps[place][0]
        return row
    docs=[]
    def result(outcome,reason):
        """The rows and the state. Each rule for some of the words gives rows only when no earlier rule does."""
        more={}
        if steps:
            counts=dict.fromkeys((rule for rule,_ in steps),0)
            for _,place in docs: counts[steps[place][0]]+=1
            for late in (ANY,ANY_BEGINNING):
                place=next((number for number,(rule,_) in enumerate(steps) if rule==late),0)
                if place and any(row[1]<place for row in docs):
                    if counts.pop(late) and mode=='auto':
                        more['subject_words_omitted']=[word for word,_ in dict(steps)[ANY][0]]
                    docs[:]=[row for row in docs if row[1]!=place]
            more['words']=counts
        if unknown: more['language_unknown']=unknown
        return [shown(*row) for row in docs],state(outcome,len(docs),reason,**more)
    source.set_progress_handler(lambda:int(stopped()),1000)
    try:
        tables={row[0] for row in source.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if mode=='exact' and term.strip():
            # An exact identifier uses a primary-key lookup, so a source without an index still gives the record at once.
            only={}
            for kind,(table,columns) in RECORD_KEYS.items():
                if table in tables and (not kinds or kind in kinds):
                    column=columns.split(',')[0]
                    only[kind]={row[0] for row in source.execute(
                        f'SELECT {column} FROM {table} WHERE {column}=? COLLATE NOCASE',(term.strip(),))}
            direct=[document for document in _documents(source,only) if allowed(document)] if any(only.values()) else []
            if direct:
                direct.sort(key=lambda document:(document[0],document[1],document[2] or 0))
                docs=[(document,0) for document in direct[:cap]]
                return ([shown(*row,('identifier',)) for row in docs],
                        dict(state('complete',len(docs),'index unavailable; exact identifier used primary-key lookup'),
                             has_more=len(direct)>len(docs)))
            unknown=0
        for document in _documents(source,kinds=kinds):
            place=matches(document)
            if place is None or not allowed(document): continue
            docs.append((document,place))
            if cap is not None and len(docs)>=cap: break
        return result('complete' if time.monotonic()<deadline else 'timed_out','index unavailable; bounded scan used')
    except sqlite3.OperationalError as exc:
        return result('incomplete','search cancelled' if cancelled() else 'search deadline reached' if stopped() else str(exc))
    finally:
        source.set_progress_handler(None,0)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Build or incrementally refresh a local SQLite FTS5 search sidecar.')
    sub=parser.add_subparsers(dest='command',required=True)
    build=sub.add_parser('build',help='write the disposable sidecar from a read-only source database')
    build.add_argument('--db',required=True)
    build.add_argument('--index')
    build.add_argument('--format',choices=FORMATS,help='compact needs fewer bytes. Without this argument, an index keeps its format and a new one gets full.')
    build.add_argument('--every-document',action='store_true',
                       help='compare each document with the index. A refresh reads the rows with a new row time only, so it misses a row that a program changed without one.')
    args=parser.parse_args(argv)
    from collection_store import name_unread
    name_unread(args.db)
    result=build_index(args.db,args.index,args.format,args.every_document)
    # A knowledge server skips the check of the whole file when this command already ran it on the unchanged file.
    from mcp_catalog import store_file_check
    print({**result,'file_checked':store_file_check(args.db)})


if __name__=='__main__':
    main()

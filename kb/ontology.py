"""Ontology layer: passages, entities, meanings, lexical forms, facts, rules, reasoning and export.

Commands (JSON output). load and reason end with a full check of the file and keep the passed check for the server
(function keep_file_check, reply key file_checked):
  init                       create the database file at --db (kb/schema.sql, the ontology tables)
                             and migrate the statement layer; --overwrite replaces the content of an existing
                             file. An existing file without --overwrite is an error, and a second knowledge base
                             file in the folder of a knowledge base is an error too
  load FILE [--per-record --error-log LOG]
                             import ontology records from a JSON file. A record that breaks a rule of its table goes in
                             with the reason in the column check_errors, and the reply names it (key incomplete).
                             --per-record: a record that no table can take writes nothing and gives one line of LOG; the
                             other records load
  correct-literal FILE       correct one exact asserted literal of one passage. The fact keeps its ID, except when another
                             passage states the earlier value: that value keeps the ID (reply key kept_fact_id)
  load-owl2rl [--valid-from DATE]  import the OWL 2 RL rules (needs the passages of kb/owl2rl.py)
  reason [--as-of DATE]      recompute the derived facts to a fixed point at the as-of date
  explain FACT_ID            derivation trace of one fact, with every passage that states an asserted step
  value-conflicts            claims that disagree on a property with one value, with their sources
  compare-choices FACT_ID    what follows from each claim of one value conflict; the person decides
  missing-premises S P O     the facts that each rule needs to conclude the triple
  answer S P O [--observations FILE] [--text]
                             why the triple holds, with every derivation, or why it does not hold (kb/explain.py)
  what-if [--add FILE] [--withdraw FACT_ID ...] [--observations FILE]
                             the conclusions and the conflicts that a change adds and removes; nothing is written
  what-changes S P O [--observations FILE] [--after N] [--seconds S]
                             the changes that give the triple another status, each one checked with the rules
  query SQL                  run one read-only SELECT
  cq FILE                    run the competency-question queries of a SQL file
  withdraw FILE              remove form attachments, occurrences, decisions or candidates, with a reason
  closure [--defects FILE]   closure check: open occurrences, untriaged candidates, entities, marked meanings, terms,
                             triage rules without valid sample, form decisions without review, shared reason texts.
                             The triage rules come from the rule file of the KB folder (triage_rules.json in the
                             folder of --db; --rules gives another file), then from kb/triage_rules.json (kb/triage.py)
  coverage [--defects FILE]  documents without recognition or term run, cited passages without summary, documents
                             without extraction record; two shares per document (document_shares)
  retag-definitions [--source-list FILE]
                             give each definition item and each example item of the tag und the language of its
                             source (the key language of the source list entry; default list: sources.jsonl in the
                             folder of --db), else the one language of the lexical forms of the current meanings of
                             its entity (function retag_definitions); one transaction that starts with BEGIN
                             IMMEDIATE; the row times stay
  list-undetermined-definitions
                             print one JSON line for each definition item of the tag und: meaning_id, entity_id,
                             value and the labels of the entity with their languages (function
                             undetermined_definitions)
  set-definition-languages --input FILE
                             give a definition item of the tag und a checked language. FILE: JSON Lines with
                             meaning_id, value (the exact @value) and language (a BCP 47 tag; und allowed). Each
                             refused line goes to stderr and to the key refused of the result (function
                             set_definition_languages), and the exit code is 1 when the command refuses a line; one
                             transaction that starts with BEGIN IMMEDIATE; the row times stay
  definition-coverage FILE   coverage check of a source definition list: each item of FILE without an entity
                             (function definition_list_coverage). FILE: a JSON list of items, or an object with the
                             key items. Item keys: item_id, and entity_id, iri or term
  verify-extraction FILE [--edition ID] [--format F] [--on DATE] [--ingestion-run ID]
                             compute text_sha256 and the span count of an extracted file, set span_count and
                             verified_on of each extraction record with that text_sha256. The workflow script runs it;
                             a checker does not run it, because it writes to the knowledge base
  structure [--declaration P] [--upper CLASS] [--defects FILE]
                             classes without superclass, entities without relation, properties without domain or
                             range, canonical forms shared in one domain, origin properties with a domain, property
                             axioms on non-properties, types from domain or range only, classes outside the upper
                             level, open superseded rules, rule filter warnings, stale OWL 2 RL rules, violations,
                             derived facts whose stored proof does not end in asserted facts (ungrounded_proof),
                             declaration predicates without the fact rdfs:subPropertyOf rdfs:isDefinedBy;
                             review lists (plural canonical forms, phrase forms).
                             Declaration predicates: rdf:type, rdfs:isDefinedBy and the key declaration of
                             the checks.json of the KB folder (--checks gives another file; --declaration gives other predicates for one run).
                             No record of the knowledge base adds a declaration predicate.
                             Without --upper: the key upper of that file
  sql-checks GROUP --defects FILE
                             run the checks of kind sql of kb/checks.json and the checks.json of the KB folder whose
                             key group is GROUP (function gate_sql): one defect list per key set, status COMPLETE or
                             INCOMPLETE. A group without a check of kind sql is an error
  export-records RECORDS OCCURRENCES  write the curated records as two load files
  counts                     row counts of the ontology tables, for a rebuild comparison
  triage-sample RULE --seed S [--size N]  reproducible sample of the strings of a triage rule of the rule file
                             of the KB folder or of kb/triage_rules.json
  triage                     write the form decisions of each triage rule with a valid sample for the untriaged
                             candidates: the rules of the rule file of the KB folder, then the rules of
                             kb/triage_rules.json (kb/triage.py)
  compare-editions OLD NEW   passage and record changes between two editions
  export-owl FILE            write the entities and facts as Turtle
  check-owl FILE             OWL 2 RL consistency check of a Turtle file (needs owlrl)
  owl2rl-seed                print the statement-layer seed records that load-owl2rl needs
  gate --out DIR [--cq-file F] [--cq-expect F] [--maps-index F] [--map-root NAME=DIR ...]
                             run the fixed check list of kb/checks.json and the checks.json of the KB folder and
                             write DIR/gate.json with the sections
                             source, open_work and derived. Each option value comes from checks.json; the input
                             paths come from the parameters. class_without_superclass and class_outside_upper are
                             open work: they fail no check.
                             Section source also holds one check per group of the checks of kind sql (gate_sql)

Every command needs --db FILE. open_db opens the file. A write command inserts new rows and keeps the values of the
existing rows; load fills the null fillable columns of an existing row (insert_or_fill). The command reports the
rows without a change (key skipped). --update lets it change existing rows: a row takes each value that the record
gives. --overwrite (init and load) replaces the complete content in one transaction on the same file: an error, a full
disk or a stopped process leaves the earlier content. The table hist_replaced_row of the same file keeps each earlier row
that the new content does not hold (kb/one_database.py), and the reply counts these rows under replaced_rows. The option
--archive stays accepted and writes no file.

As-of date: --as-of DATE (YYYY-MM-DD) before the command, else the key as_of of the checks.json of the KB folder.
The KB folder is the folder of --db. --checks FILE gives another file of the KB folder. The code reads the generic
file kb/checks.json first; a key of the KB file replaces the same key of the generic file.
The current views (current_entity, current_fact, current_meaning) and the views that read them select the records
whose validity dates hold the as-of date. Without an as-of date each record counts, also a record with an end date, and the
output of reason, closure, structure, sql-checks, cq, definition-coverage, export-owl and gate names the records with dates.
A database that stores views other than ontology.sql (a layer before the last init): a command that reads the
database with an as-of date reads the views of ontology.sql as temporary views and reports them under the key
schema_views (closure and structure: in the output; other commands: on stderr). The database file stays unchanged.

Options from checks.json: closure, coverage, structure and sql-checks read their option values from kb/checks.json and the checks.json of the KB folder: the keys as_of (the four commands), declaration and upper (structure). A file without the key declaration
or upper gives an empty list. An option of the command line gives another value for one run. Each of the four
commands prints the record 'options': status, checks_file, values (the values of the run) and nonstandard (each
value of the run that differs from the value of checks.json, with both values). status is NONSTANDARD when one value
differs, when no checks file exists or when the checks hold no key as_of, else STANDARD. The record does not
change the key 'status'
of the check.

Defect lists of closure, coverage, structure and sql-checks: the command writes every record of each list to the JSON file of
--defects FILE (required). The output prints the count of each
list and the path of the file under the key defects_file. Key 'lists' of the file: list name to records; the lists
of the key 'review' of structure get the names 'review.NAME'. A check without a date gives the key 'dated': the records
with a start or an end date, which are no defects.
"""
import argparse
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timezone
import fcntl
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

import one_database
import passages
import paths
from checks import check_warning, record_stop
from collection_store import lock_option, lock_wait
from passages import NO_DATE, check_options, spans as cut_spans, valid_as_of
from relational import allow_empty_kinds, identity, insert as insert_legacy
import reasoning
from resource_store import ONTOLOGY_TABLES, canonical, public_only
from row_write import ERROR_COLUMN, add_time_columns, all_columns, content_columns, digest_columns, has_times, utc_now, value_columns, write
import marks
from table_rules import column_of, cover_new_tables, entries_of, error_text, open_columns
import triage
from database import open_database, warn_sqlite_write

ROOT = Path(__file__).resolve().parent
NAMESPACES = {
    'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
    'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
    'owl': 'http://www.w3.org/2002/07/owl#',
    'xsd': 'http://www.w3.org/2001/XMLSchema#',
    'skos': 'http://www.w3.org/2004/02/skos/core#',
    'kb': 'urn:engineering-skills:kb:',
}
BUILTIN = ('rdf', 'rdfs', 'owl', 'xsd')
GENERAL = 'general'
KIND_CLASS = {'class': 'owl:Class', 'individual': 'owl:NamedIndividual', 'object_property': 'owl:ObjectProperty',
              'datatype_property': 'owl:DatatypeProperty', 'annotation_property': 'owl:AnnotationProperty',
              'datatype': 'rdfs:Datatype', 'concept': 'skos:Concept', 'rdf_property': 'rdf:Property'}


MODES = ('init', 'load', 'update', 'overwrite', 'read')


class OntologyConnection(one_database.OneConnection):
    """Connection of open_db. write_mode: 'load', 'update' or None (read). skipped: table name to the count of rows
    that a load skipped because a row with the same key exists. closed_statements: the stored statements with an end that
    a record without an end repeated. skipped_dates: the records whose dates a stored statement did not take, with both
    dates. row_errors: the reasons of each row that a load wrote with one (table_rules.tell). replaced_rows: after
    end_whole of mode 'overwrite', the count of the rows in hist_replaced_row for each table, else None."""
    write_mode = None
    skipped = None
    closed_statements = None
    skipped_dates = None
    row_errors = None
    replaced_rows = None


def own_connection(db):
    """True for a connection of open_db."""
    return isinstance(db, OntologyConnection)


# The key archive of the reply of an overwrite.
REPLACED_ROWS = 'no program wrote a copy: the table hist_replaced_row of the same file holds the replaced rows'


def file_digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _create_file(path, lock_seconds=None):
    """Create the database file at path from kb/schema.sql, and the ontology layer."""
    one_database.require_only(path, command='kb/ontology.py --db {found} load FILE')
    path.parent.mkdir(parents=True, exist_ok=True)
    db = open_database(str(path), factory=OntologyConnection, wait=lock_wait(lock_seconds))
    db.writes = True
    try:
        db.executescript((ROOT / 'schema.sql').read_text())
        cover_new_tables(db, new=True)
        create(db)
    except BaseException:
        db.close()
        path.unlink(missing_ok=True)
        raise
    return db


def _replace_content(db, path):
    """Start the transaction of mode 'overwrite': the earlier rows go to hist_replaced_row, and the file gets the empty tables."""
    db.begin_whole()
    first = one_database.replace_content(db, one_database.file_sha256(db, path))
    db.executescript((ROOT / 'schema.sql').read_text())
    cover_new_tables(db, new=True)
    create(db)

    def settle():
        db.replaced_rows = one_database.settle_replaced(db, first)
        if db.execute('PRAGMA main.foreign_key_check').fetchone():
            raise ValueError('foreign key check fails')
    db.before_end = settle


def open_db(path, mode='load', archive=None, lock_seconds=None):
    """Open the ontology database file at path and return a sqlite3.Connection with foreign_keys ON.

    mode 'init': create the file (kb/schema.sql, the ontology layer); ValueError when the file exists.
    mode 'load': open an existing file; inserts add new rows and skip existing rows (db.skipped counts them).
    mode 'update': open an existing file; inserts change existing rows.
    mode 'overwrite': replace the content of the file with the content of mode 'init' in one transaction on this file. The
    transaction stays open until db.end_whole(); a close before it gives the earlier content back. hist_replaced_row keeps
    each earlier row that the new content does not hold. archive: accepted without an effect, no program writes a copy.
    mode 'read': open an existing file with SQLite URI mode=ro. Persistent database writes are rejected by SQLite;
    connection-local temporary tables and views remain available. MCP and HTTP server readers additionally set
    PRAGMA query_only=ON in their server-specific openers.
    lock_seconds: the time that a call waits for the lock of another program (collection_store.lock_wait)."""
    if mode not in MODES:
        raise ValueError(f'unknown mode {mode!r}: use one of {", ".join(MODES)}')
    path = Path(path)
    from settings import require_engineering_path
    require_engineering_path(path, allow_unified=mode not in ('overwrite','init'))
    if mode == 'init':
        if path.exists():
            raise ValueError(f'{path}: the file exists; init creates a new file (--overwrite replaces it)')
        db = _create_file(path, lock_seconds)
        db.execute('PRAGMA foreign_keys=ON')
        db.write_mode = 'load'
        return db
    if not path.is_file():
        raise ValueError(f'{path}: no such file')
    if mode != 'read':
        warn_sqlite_write(path)
    db = open_database(path.resolve(), 'ro' if mode == 'read' else 'rw', factory=OntologyConnection, wait=lock_wait(lock_seconds))
    db.execute('PRAGMA foreign_keys=ON')
    db.write_mode = None if mode == 'read' else 'load' if mode == 'overwrite' else mode
    db.writes = mode != 'read'
    if mode == 'overwrite':
        try:
            _replace_content(db, path)
        except BaseException:
            db.close()
            raise
    return db


def _primary_key(db, table):
    return [r[1] for r in sorted(db.execute(f'PRAGMA table_info({table})').fetchall(), key=lambda r: r[5]) if r[5]]


def _skip(db, table):
    if db.skipped is None:
        db.skipped = {}
    db.skipped[table] = db.skipped.get(table, 0) + 1


def insert(db, table, values, defaults=()):
    """Insert a row. A plain connection keeps the rule of relational.insert. A connection of open_db in mode load
    skips a row whose key exists and counts it (db.skipped). In mode update the row with the key takes each value
    that is not None; a column with the value None keeps the stored value. defaults: the columns whose value the
    record did not give (the caller filled a default value); mode update keeps the stored value of these columns.
    A stored row with a reason in ERROR_COLUMN takes the values that it waits for (insert_or_fill)."""
    mode = getattr(db, 'write_mode', None)
    waits = mode != 'update' and table not in FILLABLE and error_list(db, table) is not None
    key = _primary_key(db, table) if waits or mode in ('load', 'update') else None
    if not key:
        return insert_legacy(db, table, values)
    columns = value_columns(db, table, values)
    where = ' AND '.join(f'{k}=?' for k in key)
    key_values = [values[columns.index(k)] for k in key]
    if waits and db.execute(f'SELECT 1 FROM {table} WHERE {where} AND {ERROR_COLUMN} IS NOT NULL', key_values).fetchone():
        return insert_or_fill(db, table, values)
    if mode not in ('load', 'update'):
        return insert_legacy(db, table, values)
    if db.execute(f'SELECT 1 FROM {table} WHERE {where}', key_values).fetchone() is None:
        write(db, table, values, columns=columns)
    elif mode == 'load':
        _skip(db, table)
    else:
        rest = [c for c in columns if c not in key and c not in defaults and values[columns.index(c)] is not None]
        if rest:
            write(db, table, changes={c: values[columns.index(c)] for c in rest}, where=where, params=key_values)


def normalize(text):
    return ' '.join(text.casefold().split())


def form_id(written, language):
    return identity('form', written, language)


def decision_key(record):
    """Key of the form decision of a load or withdraw record: document_id ('' when the record names no document),
    normalized string, language and written form."""
    return (record.get('document_id') or '', normalize(record['written_form']), record['language'], record['written_form'])


def use_as_of(db, as_of):
    """Register the SQL function as_of_date() of the connection: it returns as_of (YYYY-MM-DD). The current views
    of ontology.sql (current_entity, current_fact, current_meaning) and every view that reads them call it.
    as_of None: a question without a date. Each record then counts, the ended ones too."""
    if as_of is not None:
        valid_as_of(as_of)
    db.create_function('as_of_date', 0, lambda: as_of, deterministic=True)
    return as_of


def question_date(db):
    """The as-of date of the connection, or None for a question without a date. A connection without use_as_of gets None."""
    try:
        return db.execute('SELECT as_of_date()').fetchone()[0]
    except sqlite3.OperationalError as error:
        if 'as_of_date' in str(error):
            return use_as_of(db, None)
        raise


def stated_as_of():
    """The key as_of of the checks of this process (passages.read_checks), or None without this key."""
    path, checks = passages.read_checks()
    return passages.checks_option(path, checks, 'as_of') if checks and 'as_of' in checks else None


def dated_records(db):
    """The entities, meanings and active assertions with a start or an end date: table, ID, valid_from, valid_until, passage."""
    return db.execute("""SELECT 'kb_entity',entity_id,valid_from,valid_until,NULL FROM current_entity WHERE valid_from IS NOT NULL OR valid_until IS NOT NULL
        UNION ALL SELECT 'kb_meaning',meaning_id,valid_from,valid_until,passage_id FROM current_meaning WHERE valid_from IS NOT NULL OR valid_until IS NOT NULL
        UNION ALL SELECT 'kb_fact',fact_id,valid_from,valid_until,passage_id FROM current_assertion WHERE valid_from IS NOT NULL OR valid_until IS NOT NULL
        ORDER BY 1,2""").fetchall()


def undated_fields(db):
    """The fields of the result of a check without a date: note, and dated with each dated record that counts. Else nothing."""
    return dict(note=NO_DATE, dated=_items(dated_records(db))) if question_date(db) is None else {}


def derived_note(db):
    """What a read of the current views says about the stored conclusions of the last run, or None when nothing differs.

    count: the stored conclusions that the views leave out at the date of the connection, because the run has another
    date. state: the stored conclusions against the present assertions and rules (reasoning.changed_since_run)."""
    as_of, run = question_date(db), reasoning.last_run(db)
    if run is None:
        return dict(count=0, as_of=as_of, reason='no reasoning run is stored, so no derived fact exists')
    count = db.execute('SELECT (SELECT count(*) FROM kb_fact_trace)-(SELECT count(*) FROM current_conclusion)').fetchone()[0]
    change = reasoning.changed_since_run(db)
    if not count and change['state'] != 'stale' and (as_of == run['as_of'] or run['as_of'] is None):
        return None
    note = dict(count=count, run_as_of=run['as_of'], as_of=as_of, state=change['state'])
    if count:
        note['reason'] = 'the stored conclusions belong to the date of the run, and the views give none of them for another date'
    if change['state'] == 'stale':
        note.update(changes=change['reasons'], changed_facts=len(change['facts']))
    return note


def absent_candidate_values(data):
    """The candidates of a load without a method or without a count of occurrences: document, term and the absent keys."""
    rows = [dict(document_id=c['document_id'], term=c.get('term') or c.get('normalized'), absent=[name for name, keys in (
        ('method', ('method',)), ('count', ('count', 'occurrences'))) if all(c.get(key) is None for key in keys)])
        for c in _records(data, 'candidates') if isinstance(c, dict)]
    return [row for row in rows if row['absent']]


def unreadable_dates(data):
    """The records of a load with a date that is no calendar date YYYY-MM-DD: list, record, field and text."""
    return [dict(list=field, record=record.get(OWN_KEYS.get(field)) or record.get('rule_id') or record.get('triple'), field=name, text=record[name])
            for field in ('entities', 'meanings', 'facts', 'rules') for record in _records(data, field) if isinstance(record, dict)
            for name in ('valid_from', 'valid_until') if record.get(name) is not None and reasoning.readable(record[name]) is None]


def has_layer(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name='kb_inference_rule'").fetchone() is not None


VIEW_NAME = re.compile(r'CREATE VIEW IF NOT EXISTS (\w+)')
OLD_FACT_KEY = 'UNIQUE(subject,predicate,object,object_kind),'
# PRAGMA user_version of a database with the current ontology layer. Version 4 is the statement layer
# (schema.sql) and the ontology layer with tmp_build_form_decision.form_id. Version 5 has the own key of tmp_build_form_decision.
SCHEMA_VERSION = 5
DECISION_KEY = ('document_id', 'normalized', 'language', 'written_form')
MIGRATION_REASON = ('Occurrence of a string with a form decision and without meaning. The schema change of the '
                    'form decision key removes the lexical form of the string.')


def _columns(db, table):
    """The columns of a table without the row time columns (row_write.TIME_COLUMNS), in table order."""
    return content_columns(db, table)


def _table_sql(script, table, name=None):
    """The CREATE TABLE statement of one table of ontology.sql, with another table name when `name` is given."""
    head = f'CREATE TABLE IF NOT EXISTS {table}('
    sql = script[script.index(head):]
    sql = sql[:sql.index(';')]
    return sql.replace(head, f'CREATE TABLE {name}(', 1) if name else sql


LINK_TABLES = ('src_document_item', 'src_passage_link')
SUPPORT_TABLE = 'src_fact_passage'


def _add_tables(db, tables):
    script = (ROOT / 'ontology.sql').read_text()
    for table in tables:
        db.execute(_table_sql(script, table))
        for index in re.findall(rf'CREATE INDEX IF NOT EXISTS \w+ ON {table}\([^;]*', script):
            db.execute(index)


def add_link_tables(db):
    """Create the tables of LINK_TABLES and their indexes in a layer of an earlier version."""
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='src_passage_link'").fetchone():
        with db:
            _add_tables(db, LINK_TABLES)


def has_support_table(db):
    return db.execute(f"SELECT 1 FROM main.sqlite_schema WHERE name='{SUPPORT_TABLE}'").fetchone() is not None


def add_support_table(db):
    """Create src_fact_passage in a layer of an earlier version, or give it the key with support_key. An open transaction
    of the caller stays open."""
    keys = [row[1] for row in db.execute(f'PRAGMA main.table_info({SUPPORT_TABLE})') if row[5]]
    if 'support_key' in keys:
        return
    rows, names = [], ''
    if keys:
        columns = [row[1] for row in db.execute(f'PRAGMA main.table_info({SUPPORT_TABLE})')]
        names = ','.join(columns)
        rows = db.execute(f'SELECT {names} FROM main.{SUPPORT_TABLE} ORDER BY rowid').fetchall()
        db.execute(f'DROP TABLE main.{SUPPORT_TABLE}')
    _add_tables(db, (SUPPORT_TABLE,))
    cover_new_tables(db)
    if rows:
        db.executemany(f"INSERT INTO main.{SUPPORT_TABLE}({names}) VALUES({','.join('?' * len(columns))})", rows)


def decision_key_is_old(db):
    """True when tmp_build_form_decision still has the key form_id (a layer before `init` of schema version 5)."""
    return 'form_id' in _columns(db, 'tmp_build_form_decision')


EXTRACTION_CHECK_COLUMNS = ('verified_on', 'span_count')


def upgrade_extractions(db, script):
    """Add the columns verified_on and span_count to an src_extraction_record table without them.

    The column definitions come from ontology.sql. Each existing row gets null in both columns. Runs once.
    """
    present = _columns(db, 'src_extraction_record')
    if not present:
        return
    lines = [line.strip().rstrip(',') for line in _table_sql(script, 'src_extraction_record').splitlines()]
    for column in EXTRACTION_CHECK_COLUMNS:
        if column not in present:
            definition = next(line for line in lines if line.split(' ', 1)[0] == column)
            db.execute(f'ALTER TABLE src_extraction_record ADD COLUMN {definition}')


def upgrade_candidates(db, script):
    """Give tmp_build_term_candidate of an earlier version the nullable columns method and occurrences. Each row stays."""
    row = db.execute("SELECT sql FROM main.sqlite_schema WHERE name='tmp_build_term_candidate'").fetchone()
    if row is None or not re.search(r'occurrences\s+INTEGER\s+NOT\s+NULL', row[0]):
        return
    db.commit()
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute(_table_sql(script, 'tmp_build_term_candidate', 'candidate_upgrade'))
        moved = all_columns(db, 'tmp_build_term_candidate')
        write(db, 'candidate_upgrade', select=f'SELECT {",".join(moved)} FROM tmp_build_term_candidate', columns=moved, times=(None, None))
        db.execute('DROP TABLE tmp_build_term_candidate')
        db.execute('ALTER TABLE candidate_upgrade RENAME TO tmp_build_term_candidate')


LANGUAGE_VALUE_COLUMNS = {'kb_meaning': ('definitions', 'examples'), 'kb_fact': ('annotations',)}
# Predicates of the source triple of a definition (kb/rdfimport.py DEFINITIONS): the language of the triple gives
# the language of a definition that fill_definitions moves into the column definitions.
DEFINITION_PREDICATES = ('skos:definition', 'obo:IAO_0000115', 'rdfs:comment')
UNDETERMINED = 'und'


def upgrade_json_columns(db, script):
    """Add the JSON columns of ontology.sql to a kb_meaning table without definitions and examples, and to a kb_fact
    table without annotations. The column definitions come from ontology.sql. Each existing meaning gets '[]' in
    definitions and examples, and each existing fact gets null in annotations. fill_definitions then moves each
    definition into the column definitions. Return the added columns as TABLE.COLUMN."""
    added = []
    for table, names in LANGUAGE_VALUE_COLUMNS.items():
        present = _columns(db, table)
        if not present:
            continue
        lines = [line.strip().rstrip(',') for line in _table_sql(script, table).splitlines()]
        for column in names:
            if column not in present:
                definition = next(line for line in lines if line.split(' ', 1)[0] == column)
                db.execute(f'ALTER TABLE {table} ADD COLUMN {definition}')
                added.append(f'{table}.{column}')
    return added


# Language tags that name no language of a text: und (undetermined) and zxx (no linguistic content, for example a
# prefixed name; kb/passages.py candidate terms). Step c of DefinitionLanguages reads the other tags of the forms.
# Steps of the language order of a definition (DefinitionLanguages): b the language of the source, c the language of
# the lexical forms of the entity. Step a, the tag of the source triple, belongs to fill_definitions and
# fill_definition_languages.
SOURCE_STEP, FORMS_STEP = 'source', 'forms'


def source_list_languages(source_list):
    """The language of each source of a source list: {edition_id: TAG}. The file is the JSON Lines source list of
    kb/acquire.py (read_source_list); an entry with the key language gives the edition 'ed:' + id (the edition ID of
    kb/build.py and kb/load_sources.py) the tag of that key (acquire.language_tag, in lowercase). A missing file or
    None gives {}. A key language that is no language tag gives a warning, and the edition stays without a language here."""
    if source_list is None:
        return {}
    import acquire
    languages = {}
    for entry in acquire.read_source_list(source_list):
        if entry.get('language'):
            try:
                languages['ed:' + entry['id']] = acquire.language_tag(entry['language'])
            except ValueError as error:
                # TODO: the code after this check must handle the missing value
                check_warning(False, f"source list entry {entry['id']}: key language: {error}")
    return languages


def folder_source_languages(db):
    """source_list_languages of the file sources.jsonl in the folder of the main database file of db. A database in
    memory or a folder without sources.jsonl gives {}. create, load and init take these languages when the caller
    gives none."""
    path = next((row[2] for row in db.execute('PRAGMA database_list') if row[1] == 'main'), '')
    if not path:
        return {}
    return source_list_languages(Path(path).parent / 'sources.jsonl')


def same_tag(one, other):
    """True when the language tags one and other are equal without regard to case (BCP 47 tags are
    case-insensitive). The checks "another item holds the tag" use it; the stored case stays."""
    return one.lower() == other.lower()


class DefinitionLanguages:
    """Steps b and c of the language order of a definition (requirement Language tags: the tag of the triple, else
    the language of the source, else a sure check, else und).

    b: the language of the source of the meaning. The source is the edition of the passage of the meaning
    (kb_meaning.passage_id -> src_source_passage -> document_section -> edition_id); a meaning without a passage takes
    the editions of the passages of its form attachments (kb_meaning_form.passage_id). sources: {edition_id: TAG}
    (source_list_languages). The step gives a tag when every edition of the meaning has a language and all have the
    same tag.
    c: the language of the lexical forms of the entity: the tags of kb_lexical_form of the form attachments of every
    current meaning of the entity (kb_meaning.valid_until IS NULL: a withdrawn meaning keeps its forms, and they do
    not count), without the tag zxx. The step gives a tag when exactly one tag remains and no form of the entity has
    the tag und or no tag: such a form makes the language of the forms unsure.
    tag(meaning_id, entity_id) returns (TAG, SOURCE_STEP or FORMS_STEP), else (UNDETERMINED, None)."""

    def __init__(self, db, sources=None):
        self.sources = {}
        if sources:
            editions = {}
            for meaning, edition in db.execute(
                    'SELECT m.meaning_id,s.edition_id FROM kb_meaning m '
                    'JOIN src_source_passage p ON p.passage_id=m.passage_id '
                    'JOIN document_section s ON s.section_id=p.section_id '
                    'UNION SELECT m.meaning_id,s.edition_id FROM kb_meaning m '
                    'JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id '
                    'JOIN src_source_passage p ON p.passage_id=mf.passage_id '
                    'JOIN document_section s ON s.section_id=p.section_id WHERE m.passage_id IS NULL'):
                editions.setdefault(meaning, set()).add(edition)
            for meaning, found in editions.items():
                tags = {sources.get(edition) for edition in found}
                if None not in tags and len(tags) == 1:
                    self.sources[meaning] = tags.pop()
        forms = {}
        for entity, language in db.execute(
                'SELECT DISTINCT m.entity_id,f.language FROM kb_meaning m '
                'JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id JOIN kb_lexical_form f ON f.form_id=mf.form_id '
                "WHERE m.valid_until IS NULL AND (f.language IS NULL OR f.language<>'zxx')"):
            forms.setdefault(entity, set()).add(language or UNDETERMINED)
        # A form of unknown language (und or no tag) makes the language of the forms unsure: no tag.
        self.forms = {entity: tags.pop() for entity, tags in forms.items()
                      if len(tags) == 1 and UNDETERMINED not in tags}

    def tag(self, meaning, entity):
        if meaning in self.sources:
            return self.sources[meaning], SOURCE_STEP
        if entity in self.forms:
            return self.forms[entity], FORMS_STEP
        return UNDETERMINED, None


def fill_definitions(db, sources=None):
    """Write the column definitions of each meaning with a definition text and the value '[]' in definitions: one
    JSON-LD value {"@value": definition, "@language": TAG}. TAG, in this order: (a) the language of an asserted
    literal fact of the entity with a predicate of DEFINITION_PREDICATES and the definition text as object (the first
    tag in code-point order); (b) the language of the source of the meaning and (c) the language of the lexical forms
    of the entity (DefinitionLanguages; sources: {edition_id: TAG} of source_list_languages, or None); else 'und'. The
    step keeps the row times: it moves a stored value and changes no content. Each run
    writes only the meanings in this state, so a repeated run writes nothing. A writer other than `load` (a direct
    insert with a definition text only) leaves such a meaning; the next create writes it. Return the count of
    written meanings."""
    columns = _columns(db, 'kb_meaning')
    if 'definitions' not in columns or 'definition' not in columns:
        return 0
    timed = has_times(db, 'kb_meaning')
    rows = db.execute(
        "SELECT m.meaning_id,m.entity_id,m.definition,(SELECT min(f.language) FROM kb_fact f WHERE f.subject=m.entity_id "
        f"AND f.predicate IN ({','.join('?' for _ in DEFINITION_PREDICATES)}) AND f.object=m.definition "
        "AND f.object_kind='literal' AND f.origin='asserted' AND f.language IS NOT NULL),"
        f"{'m._last_updated_at' if timed else 'NULL'} FROM kb_meaning m "
        "WHERE m.definitions='[]' AND m.definition<>'' ORDER BY m.meaning_id", DEFINITION_PREDICATES).fetchall()
    order = DefinitionLanguages(db, sources) if rows else None
    for meaning, entity, text, language, updated in rows:
        tag = language or order.tag(meaning, entity)[0]
        changes = {'definitions': json_values([{'@value': text, '@language': tag}])}
        if timed:
            changes['_last_updated_at'] = updated
        write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(meaning,))
    return len(rows)


def fill_definition_languages(db, sources=None):
    """Add to the column definitions of each meaning the definitions in the other languages of its source triples.

    Source predicate: the first predicate of DEFINITION_PREDICATES with an asserted literal fact of the entity that
    has the definition text of the meaning as object (kb/rdfimport.py Parsed takes the first predicate with a value).
    For each language tag of the asserted literal facts of the entity with that predicate, and with no item in
    definitions, the step adds one item: the first object in code-point order. A fact without a language takes the
    tag of steps b and c of DefinitionLanguages (sources: {edition_id: TAG} of source_list_languages, or None), else
    'und'. A fact without a language whose text is the value of a stored item, of any tag, adds nothing
    (retag_definitions gives an item of the tag 'und' its tag; one item for each definition text). A tag counts as
    held without regard to case (same_tag). The stored items stay first. A meaning with no item in definitions
    stays for fill_definitions. The step keeps the row times. A repeated run writes nothing. Return the
    count of written meanings."""
    columns = _columns(db, 'kb_meaning')
    if 'definitions' not in columns or 'definition' not in columns:
        return 0
    timed = has_times(db, 'kb_meaning')
    rows = db.execute(f"SELECT meaning_id,entity_id,definition,definitions,{'_last_updated_at' if timed else 'NULL'} "
                      "FROM kb_meaning WHERE definition<>'' AND definitions<>'[]' ORDER BY meaning_id").fetchall()
    facts = {}
    for subject, predicate, text, language in db.execute(
            "SELECT subject,predicate,object,language FROM kb_fact "
            f"WHERE predicate IN ({','.join('?' for _ in DEFINITION_PREDICATES)}) AND object_kind='literal' "
            "AND origin='asserted' AND object<>'' ORDER BY subject,predicate,object", DEFINITION_PREDICATES):
        facts.setdefault((subject, predicate), []).append((text, language))
    order = None
    written = 0
    for meaning, entity, text, stored, updated in rows:
        source = next((facts[(entity, p)] for p in DEFINITION_PREDICATES
                       if any(t == text for t, _ in facts.get((entity, p), ()))), None)
        if source is None:
            continue
        values = json.loads(stored)
        tags = {v['@language'].lower() for v in values}
        held_values = {v['@value'] for v in values}
        for value, language in source:
            if language is None:
                if value in held_values:
                    continue
                if order is None:
                    order = DefinitionLanguages(db, sources)
                language = order.tag(meaning, entity)[0]
            if language.lower() not in tags:
                tags.add(language.lower())
                held_values.add(value)
                values.append({'@value': value, '@language': language})
        if len(values) == len(json.loads(stored)):
            continue
        changes = {'definitions': json_values(values)}
        if timed:
            changes['_last_updated_at'] = updated
        write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(meaning,))
        written += 1
    return written


def retag_definitions(db, sources=None, meanings=None, order=None):
    """Give each item of the tag 'und' of the columns definitions and examples the tag of steps b and c of
    DefinitionLanguages (sources: {edition_id: TAG} of source_list_languages, or None). meanings: the meaning IDs to
    read (load: the meanings of its records), or None for every meaning. The item keeps its value and its place.
    definitions: an item whose new tag another item of the meaning holds keeps 'und' (one definition for each
    language, SKOS Primer section 2.4). examples (several examples of one language): an item whose value and new tag
    another item holds keeps 'und'. A tag counts as held without regard to case (same_tag). The step keeps the row
    times and changes no other column. The caller holds the transaction. A repeated run writes nothing. Return the
    counts of the items of definitions: source (step b), forms (step c), held (the tag of another item) and
    undetermined (no step gives a tag); the same counts of the items of examples under the key examples; and meanings
    (the count of written meanings). order: an object with the method tag of DefinitionLanguages, or None."""
    counts = {SOURCE_STEP: 0, FORMS_STEP: 0, 'held': 0, 'undetermined': 0, 'meanings': 0,
              'examples': {SOURCE_STEP: 0, FORMS_STEP: 0, 'held': 0, 'undetermined': 0}}
    columns = [c for c in ('definitions', 'examples') if c in _columns(db, 'kb_meaning')]
    if not columns:
        return counts
    timed = has_times(db, 'kb_meaning')
    given = () if meanings is None else (json.dumps(sorted(set(meanings))),)
    rows = db.execute(f"SELECT m.meaning_id,m.entity_id,{','.join('m.' + c for c in columns)},"
                      f"{'m._last_updated_at' if timed else 'NULL'} FROM kb_meaning m WHERE "
                      + ('m.meaning_id IN (SELECT value FROM json_each(?)) AND ' if given else '') + '('
                      + ' OR '.join(f"EXISTS (SELECT 1 FROM json_each(m.{c}) j "
                                    "WHERE json_extract(j.value,'$.\"@language\"')=?)" for c in columns)
                      + ') ORDER BY m.meaning_id', given + (UNDETERMINED,) * len(columns)).fetchall()
    if rows and order is None:
        order = DefinitionLanguages(db, sources)
    for meaning, entity, *stored, updated in rows:
        changes = {}
        for column, text in zip(columns, stored):
            values = json.loads(text)
            tally = counts if column == 'definitions' else counts['examples']
            changed = False
            for value in values:
                if value['@language'] != UNDETERMINED:
                    continue
                tag, step = order.tag(meaning, entity)
                if step is None:
                    tally['undetermined'] += 1
                elif any(same_tag(v['@language'], tag) and (column == 'definitions' or v['@value'] == value['@value'])
                         for v in values):
                    tally['held'] += 1
                else:
                    value['@language'] = tag
                    tally[step] += 1
                    changed = True
            if changed:
                changes[column] = json_values(values)
        if not changes:
            continue
        if timed:
            changes['_last_updated_at'] = updated
        write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(meaning,))
        counts['meanings'] += 1
    return counts


def retag_definitions_command(db, source_list):
    """Command retag-definitions: retag_definitions with the languages of the source list source_list (a path, or
    None). Return the counts and the path of the source list."""
    counts = retag_definitions(db, source_list_languages(source_list))
    return dict(counts, source_list=str(source_list) if source_list is not None else None)


def undetermined_definitions(db):
    """Each item of the tag 'und' of the column definitions: a list of {meaning_id, entity_id, value, labels} in
    meaning order, with the labels of the entity (the lexical forms of the form attachments of every meaning of the
    entity: written_form, language, form_type), for a check of the language (command
    list-undetermined-definitions; set-definition-languages writes the result)."""
    labels = {}
    for entity, written, language, kind in db.execute(
            'SELECT DISTINCT m.entity_id,f.written_form,f.language,mf.form_type FROM kb_meaning m '
            'JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id JOIN kb_lexical_form f ON f.form_id=mf.form_id '
            'ORDER BY 1,2,3,4'):
        labels.setdefault(entity, []).append(dict(written_form=written, language=language, form_type=kind))
    items = []
    for meaning, entity, value in db.execute(
            "SELECT m.meaning_id,m.entity_id,json_extract(j.value,'$.\"@value\"') FROM kb_meaning m, "
            "json_each(m.definitions) j WHERE json_extract(j.value,'$.\"@language\"')=? ORDER BY m.meaning_id,j.key",
            (UNDETERMINED,)):
        items.append(dict(meaning_id=meaning, entity_id=entity, value=value, labels=labels.get(entity, [])))
    return items


def read_language_lines(path):
    """The lines of the input file of set-definition-languages: a list of (line number, parsed value or None, error
    text or None). An empty line counts as no line."""
    lines = []
    for number, line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip():
            continue
        try:
            lines.append((number, json.loads(line), None))
        except json.JSONDecodeError as error:
            lines.append((number, None, f'no JSON: {error}'))
    return lines


def set_definition_languages(db, lines):
    """Command set-definition-languages: give an item of the tag 'und' of the column definitions a checked language.

    lines: read_language_lines. Each line is a JSON object with the keys meaning_id, value (the exact @value of the
    item) and language (a BCP 47 language tag, the shape of kb/acquire.py LANGUAGE_TAG; 'und' allowed). The command
    changes only the @language of the item of that meaning with that value and the tag 'und'. It refuses a line
    without this shape, a line whose meaning has no item with that value and the tag 'und', and a line whose language
    another item of the meaning holds without regard to case (one definition for each language, same_tag). The
    command keeps the row times and changes no other column. The caller holds the transaction (main: one transaction
    that starts with BEGIN IMMEDIATE; main exits with code 1 when the result holds a refused line). A repeated run
    writes nothing.
    Return {written, unchanged, refused: [{line, reason, record}]}; unchanged counts the lines with the language
    'und'."""
    import acquire
    written, unchanged, refused = 0, 0, []
    timed = has_times(db, 'kb_meaning')
    for number, record, error in lines:
        def refuse(reason):
            refused.append(dict(line=number, reason=reason, record=record))
        if error is not None:
            refuse(error)
            continue
        if not (isinstance(record, dict) and set(record) == {'meaning_id', 'value', 'language'}
                and all(isinstance(record[k], str) and record[k] for k in record)):
            refuse('give a JSON object with the keys meaning_id, value and language, each a text')
            continue
        if not acquire.LANGUAGE_TAG.fullmatch(record['language']):
            refuse(f"language {record['language']!r}: give a BCP 47 language tag, for example fr or en-GB")
            continue
        stored = db.execute(f"SELECT definitions,{'_last_updated_at' if timed else 'NULL'} FROM kb_meaning "
                            'WHERE meaning_id=?', (record['meaning_id'],)).fetchone()
        if stored is None:
            refuse('no meaning with this meaning_id')
            continue
        values = json.loads(stored[0])
        item = next((v for v in values if v['@value'] == record['value'] and v['@language'] == UNDETERMINED), None)
        if item is None:
            tags = [v['@language'] for v in values if v['@value'] == record['value']]
            refuse(f"the tag of the item is {', '.join(tags)}, not und" if tags else
                   'the meaning has no item of definitions with this value')
            continue
        if record['language'] == UNDETERMINED:
            unchanged += 1
            continue
        if any(same_tag(v['@language'], record['language']) for v in values):
            refuse(f"another item of the meaning holds the language {record['language']}")
            continue
        item['@language'] = record['language']
        changes = {'definitions': json_values(values)}
        if timed:
            changes['_last_updated_at'] = stored[1]
        write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(record['meaning_id'],))
        written += 1
    return dict(written=written, unchanged=unchanged, refused=refused)


def definition_values(definition, definitions):
    """The definitions of a stored meaning as a list of JSON-LD language-tagged values: the column definitions; for a
    meaning with no item and a definition text other than '', one item with that text and the tag 'und'. The view
    entity_definition returns the column definitions unchanged: for such a meaning it gives []. A writer other than
    `load` (a direct insert) leaves such a meaning until the next create (fill_definitions)."""
    values = json.loads(definitions)
    if not values and definition:
        values = [{'@value': definition, '@language': UNDETERMINED}]
    return values


JSON_COLUMN_VIEWS = ('entity_definition',)


def migrate_json_columns(db, sources=None):
    """Bring the JSON columns to a database of the ontology layer and change nothing else: upgrade_json_columns,
    fill_definitions, fill_definition_languages (sources: {edition_id: TAG} of source_list_languages, or None), and
    the views of JSON_COLUMN_VIEWS again with the text of ontology.sql. create runs the same steps among the other steps of upgrade; this function serves a shipped
    database whose other differences from ontology.sql stay. One transaction. Return the added columns, the count of
    filled meanings and the count of meanings with added languages."""
    script = (ROOT / 'ontology.sql').read_text()
    db.commit()
    with db:
        db.execute('BEGIN IMMEDIATE')
        added = upgrade_json_columns(db, script)
        filled = fill_definitions(db, sources)
        languages = fill_definition_languages(db, sources)
        for name in JSON_COLUMN_VIEWS:
            start = script.index(f'CREATE VIEW IF NOT EXISTS {name} AS')
            db.execute(f'DROP VIEW IF EXISTS main.{name}')
            db.execute(script[start:script.index(';', start)])
    return dict(added=added, filled=filled, languages=languages)


def require_json_columns(db):
    """ValueError when kb_meaning or kb_fact lacks a JSON column of LANGUAGE_VALUE_COLUMNS (a layer before this
    schema): a write command (load) runs create and adds the columns."""
    for table, names in LANGUAGE_VALUE_COLUMNS.items():
        missing = [n for n in names if n not in _columns(db, table)]
        if missing:
            raise ValueError(f'{table} has no column {", ".join(missing)}: run a write command (load) to bring the '
                             'layer to the current schema')


def language_values(values, name, one_per_language=False):
    """Check a list of JSON-LD language-tagged values [{"@value": TEXT, "@language": TAG}] and return it as a list
    of dictionaries in the given order. name: the record key, for the error text. one_per_language: refuse two
    values with the same tag, without regard to case (a concept has one definition for each language, SKOS Primer section 2.4).
    ValueError for another form."""
    if not isinstance(values, list):
        raise ValueError(f'{name}: give a list of {{"@value": TEXT, "@language": TAG}}')
    out, tags = [], set()
    for value in values:
        if not (isinstance(value, dict) and set(value) == {'@value', '@language'}
                and isinstance(value['@value'], str) and value['@value']
                and isinstance(value['@language'], str) and value['@language']):
            raise ValueError(f'{name}: each item has the keys @value (a text) and @language (a language tag): {value!r}')
        if one_per_language and value['@language'].lower() in tags:
            raise ValueError(f'{name}: two values with the language {value["@language"]!r}')
        tags.add(value['@language'].lower())
        out.append({'@value': value['@value'], '@language': value['@language']})
    return out


def json_values(values):
    """The text of a JSON column of language-tagged values."""
    return json.dumps(values, ensure_ascii=False, separators=(',', ':'))


def readable_value(errors, column, value, rule, read, default=None):
    """The result of read(). With a list errors, a value that read refuses gives default, and errors gets the entry of
    table_rules.error_text for the column. errors None: the error of read stays, for a file without the column check_errors."""
    try:
        return read()
    except RECORD_ERRORS as error:
        if errors is None:
            raise
        reason = f'{error.args[0]} is missing' if isinstance(error, KeyError) else str(error)
        errors.append(dict(column=column, rule=rule, value=value, reason=reason))
        return default


def error_list(db, table):
    """An empty list for the reasons of a new row, or None for a table without the column check_errors."""
    return [] if ERROR_COLUMN in _columns(db, table) else None


def meaning_definitions(record, stored=None, errors=None):
    """The values of the columns definition, definitions and examples of a meaning record of `load`.

    Key definitions: the definitions (language_values, one for each language). Key definition: the text of the
    column definition. With both keys, a definition text other than '' is the value of one item, and that item
    comes first. With only definitions: the column definition takes the value of the first item, or ''. With only
    definition: one item with the language 'und', or no item for ''. Key examples: the examples (language_values).
    stored: the stored (definition, definitions, examples) of the meaning, or None. A record without the key
    definitions keeps the stored definitions when its definition equals the stored definition; a record without
    the key examples keeps the stored examples. A record with an empty list definitions and a definition text other
    than '' counts as a record with the key definition only. errors: see readable_value. With a list, a record without a
    definition has the text '' and gets the mark of the case definition_missing."""
    if 'definitions' in record and not record['definitions'] and record.get('definition'):
        # A record of export-records of a meaning with no item and a definition text (definition_values).
        record = {k: v for k, v in record.items() if k != 'definitions'}
    form = 'a list of {"@value": TEXT, "@language": TAG}'
    values = None
    if 'definitions' in record:
        values = readable_value(errors, 'definitions', record['definitions'], form + ', one for each language',
                                lambda: language_values(record['definitions'], 'definitions', one_per_language=True))
    if values is not None:
        text = record.get('definition')
        if text:
            first = [v for v in values if v['@value'] == text]
            if not first:
                reason = f"meaning {record.get('meaning_id')}: the definition is no value of definitions"
                if errors is None:
                    raise ValueError(reason)
                errors.append(dict(column='definition', rule='one value of definitions', value=text, reason=reason))
            values = first[:1] + [v for v in values if not first or v is not first[0]]
        else:
            text = values[0]['@value'] if values else ''
        definitions = json_values(values)
    else:
        text = record.get('definition')
        if errors is None and 'definition' not in record:
            raise ValueError(f"meaning {record.get('meaning_id')}: give definition or definitions")
        if text is None and errors is not None:
            text = stored[0] or '' if stored is not None else ''
        if stored is not None and stored[0] == text:
            definitions = stored[1] or '[]'
        else:
            definitions = json_values([{'@value': text, '@language': UNDETERMINED}] if text else [])
    examples = stored[2] or '[]' if stored is not None else '[]'
    if 'examples' in record:
        examples = readable_value(errors, 'examples', record['examples'], form,
                                  lambda: json_values(language_values(record['examples'], 'examples')), examples)
    return text, definitions, examples


def fact_annotations(record):
    """The text of the column kb_fact.annotations of a fact record of `load`: the key annotations (a JSON object)
    with sorted keys, or None."""
    value = record.get('annotations')
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"fact {record.get('triple')}: annotations is a JSON object")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def upgrade_decisions(db, script, today=None):
    """Move each form decision from the key form_id to its own key (DECISION_KEY). Runs once.

    Each decision keeps its decision and reason and gets document_id '', and the normalized string, language and
    written form of its lexical form. The lexical form of a decision leaves kb_lexical_form when no meaning uses it.
    `hist_record_withdrawal` keeps each occurrence without meaning of such a form, with the written form and the
    language. A lexical form stays when an occurrence with a meaning uses it. The step stops when the count of
    decisions changes.
    """
    if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='tmp_build_form_decision'").fetchone() or not decision_key_is_old(db):
        return None
    today = today or date.today().isoformat()
    db.commit()
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            before = db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0]
            forms_before = db.execute('SELECT count(*) FROM kb_lexical_form').fetchone()[0]
            if db.execute('SELECT 1 FROM tmp_build_form_decision d WHERE NOT EXISTS(SELECT 1 FROM kb_lexical_form f '
                          'WHERE f.form_id=d.form_id)').fetchone():
                raise ValueError('form decision upgrade: a decision has no lexical form')
            decided = {r[0] for r in db.execute(
                'SELECT d.form_id FROM tmp_build_form_decision d WHERE NOT EXISTS(SELECT 1 FROM kb_meaning_form mf '
                'WHERE mf.form_id=d.form_id)')}
            db.execute(_table_sql(script, 'tmp_build_form_decision', 'form_decision_upgrade'))
            # The rows of an earlier layer hold no row times, so the moved rows keep null in both columns.
            write(db, 'form_decision_upgrade', select="SELECT '',f.normalized,f.language,f.written_form,d.decision,d.reason "
                  'FROM tmp_build_form_decision d JOIN kb_lexical_form f USING(form_id)', times=(None, None))
            db.execute('DROP TABLE tmp_build_form_decision')
            db.execute('ALTER TABLE form_decision_upgrade RENAME TO tmp_build_form_decision')
            db.execute(_table_sql(script, 'hist_record_withdrawal'))
            columns = _columns(db, 'src_entity_occurrence')
            used, occurrences = set(), 0
            for row in db.execute('SELECT ' + ','.join('o.' + c for c in columns) + ',f.written_form,f.language '
                                  'FROM src_entity_occurrence o JOIN kb_lexical_form f '
                                  'USING(form_id) WHERE NOT EXISTS(SELECT 1 FROM kb_meaning_form mf WHERE mf.form_id=o.form_id) '
                                  'ORDER BY o.occurrence_id').fetchall():
                record = dict(zip(columns + ['written_form', 'language'], row))
                if record['meaning_id'] is not None or record['form_id'] not in decided:
                    used.add(record['form_id'])
                    continue
                text = json.dumps(record, sort_keys=True, ensure_ascii=False)
                insert(db, 'hist_record_withdrawal', (identity('wd', 'src_entity_occurrence', text, today), 'src_entity_occurrence', text,
                                                 MIGRATION_REASON, today))
                if _columns(db, 'src_occurrence_review'):
                    _withdraw_row(db, 'src_occurrence_review', 'occurrence_id=?',
                                  [record['occurrence_id']], MIGRATION_REASON, today)
                write(db, 'src_entity_occurrence', delete=True, where='occurrence_id=?', params=(record['occurrence_id'],))
                occurrences += 1
            removed = [(fid,) for fid in sorted(decided - used)]
            for key in removed:
                write(db, 'kb_lexical_form', delete=True, where='form_id=?', params=key)
            forms = len(removed)
            after = db.execute('SELECT count(*) FROM tmp_build_form_decision').fetchone()[0]
            if after != before:
                raise ValueError(f'form decision upgrade: {before} decisions before, {after} after')
            if db.execute('PRAGMA foreign_key_check').fetchall():
                raise ValueError('form decision upgrade breaks a foreign key')
    finally:
        db.execute('PRAGMA foreign_keys=ON')
    return dict(form_decision_before=before, form_decision_after=after,
                lexical_form_before=forms_before, lexical_form_after=forms_before - forms,
                lexical_form_removed=forms, entity_occurrence_withdrawn=occurrences)


# Tables and views of earlier layers that left the schema. The triage rules live in the rule file of kb/triage.py.
# No command writes a digest record into the knowledge base: the digest table of an earlier layer leaves the schema too.
REMOVED_TABLES = ('triage_assignment', 'triage_rule', 'kb_ontology_release')
REMOVED_VIEWS = ('triage_rule_unchecked', 'shared_reason')
REMOVED_REASON = ('Row of a table that left the ontology layer: the triage rules live in triage_rules.json in the '
                  'folder of the database (kb/triage.py).')
DIGEST_TABLE_REASON = 'Row of a table that left the ontology layer: no command writes a digest record into the knowledge base.'
REMOVED_REASONS = {REMOVED_TABLES[2]: DIGEST_TABLE_REASON}


def drop_removed_tables(db, script, today=None):
    """Drop the views of REMOVED_VIEWS and the tables of REMOVED_TABLES. `hist_record_withdrawal` keeps each row of a
    dropped table. The form decisions stay. Runs once. Result: table name to the count of kept rows."""
    for name in REMOVED_VIEWS:
        db.execute(f'DROP VIEW IF EXISTS main.{name}')
    present = [t for t in REMOVED_TABLES if db.execute('SELECT 1 FROM sqlite_schema WHERE name=?', (t,)).fetchone()]
    if not present:
        return {}
    today = today or date.today().isoformat()
    kept = {}
    db.commit()
    db.execute('PRAGMA foreign_keys=OFF')
    try:
        with db:
            db.execute('BEGIN IMMEDIATE')
            db.execute(_table_sql(script, 'hist_record_withdrawal'))
            for table in present:
                kept[table] = _withdraw_row(db, table, '1=1', [], REMOVED_REASONS.get(table, REMOVED_REASON), today)
                db.execute(f'DROP TABLE {table}')
    finally:
        db.execute('PRAGMA foreign_keys=ON')
    return kept


def upgrade(db, sources=None):
    """Bring an existing ontology layer to the current schema. Each step runs once. sources: {edition_id: TAG} of
    source_list_languages, or None (step 6).

    1. kb_meaning.definition_status leaves the layer, and kb_meaning gets definition_mark (a foreign key to kb_entity).
       The step runs also on a layer without definition_mark or with a definition_mark without the foreign key
       (marks_upgrade_needed).
       create then runs marks.apply: each meaning with an empty textual definition gets the mark of the case
       definition_missing (kb/marks.py), or a kb_vocabulary_gap row. No step deletes a meaning.
    2. fact identity with datatype and language: the table is rebuilt with the new unique key, and the ID of
       each fact with a datatype or a language is recomputed in fact, kb_fact_trace and kb_fact_premise.
    3. Every view of ontology.sql is created again.
    4. src_extraction_record.verified_on and span_count (null on each existing row).
    5. The tables triage_rule, triage_assignment and the digest table and the views triage_rule_unchecked and
       shared_reason leave the layer (drop_removed_tables). hist_record_withdrawal keeps each row of a dropped table.
    6. kb_meaning gets the JSON columns definitions and examples, and kb_fact gets the JSON column annotations
       (upgrade_json_columns). fill_definitions moves each definition text into the column definitions, and
       fill_definition_languages adds the definitions in the other languages of the source triples.
       retag_definitions then gives each item of the tag und of definitions and examples the tag of steps b and c
       of DefinitionLanguages. A repeated run writes nothing.
    7. tmp_build_form_decision gets its own key (see upgrade_decisions). The result gives the row counts before and after.
    8. source_statement.statement_kind, kb_entity.kind and kb_meaning.definition_kind take null (relational.allow_empty_kinds,
       which create runs).
    9. kb_reasoning_run.fact_digest (null on each existing row), and tmp_build_term_candidate takes a null method and a null
       count of occurrences (upgrade_candidates).
    create then gives each rule pin of the resource layer its record in kb_inference_rule (pinned_rule_records).
    """
    script = (ROOT / 'ontology.sql').read_text()
    if not has_layer(db):
        return None
    for name in VIEW_NAME.findall(script):
        db.execute(f'DROP VIEW IF EXISTS main.{name}')
    upgrade_marks(db)
    sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='kb_fact'").fetchone()[0]
    if OLD_FACT_KEY in sql.replace(' ', ''):
        table = script[script.index('CREATE TABLE IF NOT EXISTS kb_fact('):]
        table = table[:table.index(';')].replace('CREATE TABLE IF NOT EXISTS kb_fact(', 'CREATE TABLE fact_upgrade(')
        db.commit()
        db.execute('PRAGMA foreign_keys=OFF')
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                db.execute(table)
                # The rows keep their row times; rows of an earlier layer keep null.
                moved = all_columns(db, 'kb_fact')
                write(db, 'fact_upgrade', select=f'SELECT {",".join(moved)} FROM kb_fact', columns=moved,
                      times=(None, None))
                db.execute('DROP TABLE kb_fact')
                db.execute('ALTER TABLE fact_upgrade RENAME TO kb_fact')
                reasoning.register(db)
                changed = db.execute('SELECT fact_id,subject,predicate,object,object_kind,datatype,language FROM kb_fact '
                                     'WHERE datatype IS NOT NULL OR language IS NOT NULL').fetchall()
                for old, s, p, o, kind, datatype, language in changed:
                    new = reasoning.fact_id(s, p, o, kind, datatype, language)
                    for table_name, column in (('kb_fact', 'fact_id'), ('kb_fact_trace', 'fact_id'), ('kb_fact_premise', 'fact_id'),
                                               ('kb_fact_premise', 'premise_fact_id'),
                                               *(((SUPPORT_TABLE, 'fact_id'),) if has_support_table(db) else ())):
                        write(db, table_name, changes={column: new}, where=f'{column}=?', params=(old,),
                              times=(None, None))
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('fact upgrade breaks a foreign key')
        finally:
            db.execute('PRAGMA foreign_keys=ON')
    upgrade_extractions(db, script)
    upgrade_candidates(db, script)
    reasoning.add_run_columns(db)
    upgrade_json_columns(db, script)
    fill_definitions(db, sources)
    fill_definition_languages(db, sources)
    retag_definitions(db, sources)
    from resource_store import merge_receipt_contract
    if not merge_receipt_contract(db):
        drop_removed_tables(db, script)
    return upgrade_decisions(db, script)


def marks_upgrade_needed(db):
    """True when the table kb_meaning exists and is in one of 3 states: it holds the column definition_status, it
    holds no column definition_mark, or its column definition_mark has no foreign key to kb_entity. upgrade_marks and
    update_kbs._upgrade_marks use this condition."""
    columns = [r[1] for r in db.execute('PRAGMA main.table_info(kb_meaning)')]
    if not columns:
        return False
    if 'definition_status' in columns or 'definition_mark' not in columns:
        return True
    return not any(r[2] == 'kb_entity' and r[3] == 'definition_mark'
                   for r in db.execute('PRAGMA main.foreign_key_list(kb_meaning)'))


def upgrade_marks(db):
    """Step 1 of upgrade, for a layer in a state of marks_upgrade_needed. The step drops the view pointer_meaning and
    the column definition_status, and adds the column definition_mark with its foreign key to kb_entity. A
    definition_mark column without the foreign key (update-kbs adds a package column without it) goes and comes back
    with the key; marks.apply writes its values again. Return True when the step ran."""
    if not marks_upgrade_needed(db):
        return False
    db.commit()
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DROP VIEW IF EXISTS main.pointer_meaning')
        columns = _columns(db, 'kb_meaning')
        if 'definition_mark' in columns:
            db.execute('ALTER TABLE kb_meaning DROP COLUMN definition_mark')
        db.execute('ALTER TABLE kb_meaning ADD COLUMN definition_mark TEXT REFERENCES kb_entity')
        if 'definition_status' in columns:
            db.execute('ALTER TABLE kb_meaning DROP COLUMN definition_status')
    return True


OLD_ENTITY_KIND_CHECK = (
    "CHECK(kind IN ('class','individual','object_property','datatype_property','annotation_property','datatype','concept'))"
)
NEW_ENTITY_KIND_CHECK = OLD_ENTITY_KIND_CHECK.replace("'concept'", "'concept','rdf_property'")
# The rule without its CHECK( ): a rule that also accepts a row with a reason (table_rules.with_reasons) has the same words.
OLD_ENTITY_KINDS, NEW_ENTITY_KINDS = (rule[len('CHECK('):-1] for rule in (OLD_ENTITY_KIND_CHECK, NEW_ENTITY_KIND_CHECK))


def _entity_ddl(db):
    row = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='table' AND name='kb_entity'").fetchone()
    return row[0] if row else None


@contextmanager
def rdf_property_transaction(db, *, rollback=False):
    """Own the in-place SQLite migration and any dependent writes as one transaction."""
    if getattr(db, 'whole', False) and not rollback:
        # The transaction of the caller holds the migration, and its foreign keys are off (migrate_rdf_property_kind).
        legacy = db.execute('PRAGMA legacy_alter_table').fetchone()[0]
        db.execute('PRAGMA legacy_alter_table=ON')
        try:
            with db:
                yield
                if db.execute('PRAGMA main.foreign_key_check').fetchone():
                    raise ValueError('RDF property transaction breaks a foreign key')
        finally:
            db.execute(f'PRAGMA legacy_alter_table={legacy}')
        return
    if db.in_transaction:
        raise ValueError('RDF property migration requires a connection with no active transaction')
    foreign_keys = db.execute('PRAGMA foreign_keys').fetchone()[0]
    legacy = db.execute('PRAGMA legacy_alter_table').fetchone()[0]
    db.execute('PRAGMA foreign_keys=OFF')
    db.execute('PRAGMA legacy_alter_table=ON')
    try:
        db.execute('BEGIN IMMEDIATE')
        try:
            yield
            if db.execute('PRAGMA main.foreign_key_check').fetchone():
                raise ValueError('RDF property transaction breaks a foreign key')
            db.execute('ROLLBACK' if rollback else 'COMMIT')
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise
    finally:
        db.execute(f'PRAGMA legacy_alter_table={legacy}')
        db.execute(f'PRAGMA foreign_keys={foreign_keys}')


def migrate_rdf_property_kind(db):
    """Expand the kind CHECK in the existing database and preserve the other schema objects."""
    ddl = _entity_ddl(db)
    if ddl is None or NEW_ENTITY_KINDS in ddl:
        return False
    if not db.in_transaction or db.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise ValueError('run the RDF property migration inside rdf_property_transaction')
    if ddl.count(OLD_ENTITY_KINDS) != 1:
        raise ValueError('unsupported kb_entity kind constraint')
    target = re.sub(r'^CREATE TABLE ["\[]?kb_entity["\]]?\s*\(', 'CREATE TABLE kb_entity_kind_upgrade(', ddl, count=1)
    if target == ddl:
        raise ValueError('unsupported kb_entity declaration')
    dependents = [r[0] for r in db.execute(
        "SELECT sql FROM main.sqlite_schema WHERE tbl_name='kb_entity' AND type IN ('index','trigger') "
        "AND sql IS NOT NULL ORDER BY type,name")]
    columns = 'rowid,' + ','.join(all_columns(db, 'kb_entity'))
    db.execute(target.replace(OLD_ENTITY_KINDS, NEW_ENTITY_KINDS, 1))
    db.execute(f'INSERT INTO kb_entity_kind_upgrade({columns}) SELECT {columns} FROM kb_entity')
    before, = db.execute('SELECT count(*) FROM kb_entity').fetchone()
    after, = db.execute('SELECT count(*) FROM kb_entity_kind_upgrade').fetchone()
    if before != after or db.execute(f'SELECT {columns} FROM kb_entity EXCEPT '
                                    f'SELECT {columns} FROM kb_entity_kind_upgrade').fetchone():
        raise ValueError('the RDF property migration would alter a stored entity')
    db.execute('DROP TABLE kb_entity')
    db.execute('ALTER TABLE kb_entity_kind_upgrade RENAME TO kb_entity')
    for statement in dependents:
        db.execute(statement)
    relation = db.execute("SELECT sql FROM main.sqlite_schema WHERE type='view' AND name='relation'").fetchone()
    if relation and "'rdf_property'" not in relation[0]:
        old_filter = "p.kind IN ('object_property','datatype_property')"
        if relation[0].count(old_filter) != 1:
            raise ValueError('unsupported relation view filter')
        triggers = [r[0] for r in db.execute(
            "SELECT sql FROM main.sqlite_schema WHERE type='trigger' AND tbl_name='relation' ORDER BY name")]
        db.execute('DROP VIEW relation')
        db.execute(relation[0].replace(old_filter, "p.kind IN ('object_property','datatype_property','rdf_property')", 1))
        for trigger in triggers:
            db.execute(trigger)
    return True


def create(db, sources=None):
    """Create or upgrade the layer. Returns the row counts of the form decision upgrade when that step ran.
    sources: {edition_id: TAG} of source_list_languages for the language order of the definitions (upgrade step 6);
    None: the languages of sources.jsonl in the folder of the database file (folder_source_languages)."""
    if sources is None:
        sources = folder_source_languages(db)
    new = not has_layer(db)
    upgraded = upgrade(db, sources)
    db.executescript((ROOT / 'ontology.sql').read_text())
    if new:         # a present database gets these indexes from kb/index_structures.py DB --apply only
        import index_structures
        with db:
            index_structures.add(db)
    if NEW_ENTITY_KINDS not in _entity_ddl(db):
        with rdf_property_transaction(db):
            migrate_rdf_property_kind(db)
    # A table of a database of before the row time columns gets them (row_write.add_time_columns).
    add_time_columns(db)
    allow_empty_kinds(db)
    cover_new_tables(db)
    if db.execute('PRAGMA user_version').fetchone()[0] < SCHEMA_VERSION:
        db.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
    with db:
        _general_records(db)
    return upgraded


def _general_records(db):
    """The records that each layer holds: the namespaces, the records of pinned rules and the marks."""
    for prefix, iri in NAMESPACES.items():
        insert(db, 'kb_namespace', (prefix, iri))
    pinned_rule_records(db)
    marks.apply(db)


def _case_rule(db, rule_id, version, conclusion, cited, stored=None):
    """Write the record of a case rule of the statement layer with its passage. stored: the values condition, action, status,
    valid_from and valid_until of an earlier record of the rule."""
    if stored is None:
        premises = [p for p, in db.execute('SELECT predicate FROM rule_premise WHERE rule_id=? AND version=? ORDER BY position',
                                           (rule_id, version))]
        stored = 'All premises pass: ' + ', '.join(premises) + '.', 'Conclude ' + conclusion + '.', 'active', None, None
    condition, action, *validity = stored
    insert(db, 'kb_inference_rule', (rule_id, version, 'case', 0, 0, condition, action, conclusion, None, None, 'psg:' + cited, *validity))


def _statement_passage(db, ordinal, statement_id, section_id, locator, text):
    insert(db, 'src_source_passage', ('psg:' + statement_id, section_id, statement_id, ordinal, locator, text, None))


def pinned_rule_records(db):
    """Give each rule pin of the resource layer (resource_rule) without a record in kb_inference_rule its record and the
    passage of the cited statement. The status, the dates and the texts come from the table inference_rule of an earlier
    layer, when it holds the rule. The function adds rows only. Return the added [rule ID, version]. The caller holds the
    transaction."""
    pins = unrecorded_pins(db)
    earlier = pins and db.execute("SELECT 1 FROM main.sqlite_schema WHERE name='inference_rule'").fetchone()
    for rule_id, version in pins:
        conclusion, cited = db.execute('SELECT conclusion_predicate,cited_statement_id FROM rule_version WHERE rule_id=? AND version=?',
                                       (rule_id, version)).fetchone()
        stored = earlier and db.execute("SELECT condition,action,status,valid_from,valid_until FROM inference_rule WHERE rule_id=? "
                                        "AND version=? AND kind='case'", (rule_id, version)).fetchone()
        if not db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?', ('psg:' + cited,)).fetchone():
            _statement_passage(db, *db.execute(
                """SELECT (SELECT count(*) FROM source_statement o WHERE o.section_id=t.section_id AND o.statement_id<t.statement_id),
                   t.statement_id,t.section_id,s.locator,t.statement_text FROM source_statement t JOIN document_section s USING(section_id)
                   WHERE t.statement_id=?""", (cited,)).fetchone())
        _case_rule(db, rule_id, version, conclusion, cited, stored or None)
    return pins


def _form_type(label, used_canonical):
    if re.fullmatch(r'[A-Z0-9][A-Z0-9&/-]{0,9}', label) and any(c.isalpha() for c in label):
        return 'abbreviation'
    return 'synonym' if used_canonical else 'canonical'


def migrate(db, sources=None):
    """Copy the statement layer into the ontology layer. Repeated runs insert nothing. The definition item of the tag
    und of each meaning of a term alias takes the tag of steps b and c of DefinitionLanguages (retag_definitions, in
    the same transaction). sources: as for create."""
    if sources is None:
        sources = folder_source_languages(db)
    upgraded = create(db, sources)
    before = counts(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        sections = {}
        for statement_id, section_id, locator, text in db.execute(
                'SELECT t.statement_id,t.section_id,s.locator,t.statement_text FROM source_statement t '
                'JOIN document_section s USING(section_id) ORDER BY t.section_id,t.statement_id').fetchall():
            ordinal = sections.setdefault(section_id, [])
            _statement_passage(db, len(ordinal), statement_id, section_id, locator, text)
            ordinal.append(statement_id)
        for subject_id, name, parent in db.execute('SELECT subject_id,name,parent_subject_id FROM subject ORDER BY subject_id').fetchall():
            insert(db, 'kb_domain', (subject_id, name, parent, subject_id))
        defined = db.execute("""SELECT DISTINCT t.statement_id,t.statement_text,
              (SELECT min(subject_id) FROM statement_subject x WHERE x.statement_id=t.statement_id)
            FROM term_alias a JOIN source_statement t USING(statement_id) ORDER BY t.statement_id""").fetchall()
        if any(subject_id is None for _, _, subject_id in defined):
            # A term alias of a statement without a subject gets a meaning in the domain `general`.
            write(db, 'kb_domain', (GENERAL, 'General', None, None), conflict='IGNORE')
        for statement_id, text, subject_id in defined:
            entity = 'kb:' + statement_id
            insert(db, 'kb_entity', (entity, None, 'concept', 'active', None, None, None))
            insert(db, 'kb_meaning', ('mng:' + statement_id, entity, subject_id or GENERAL, text, 'textual', 'domain_passage',
                                   'psg:' + statement_id, None, None, None, None, None, None, None,
                                   meaning_definitions(dict(definition=text))[1], '[]'))
            canonical_languages = set()
            for label, language in db.execute('SELECT label,language FROM term_alias WHERE statement_id=? ORDER BY language,rowid',
                                              (statement_id,)).fetchall():
                fid = form_id(label, language)
                insert(db, 'kb_lexical_form', (fid, label, language, normalize(label)))
                kind = _form_type(label, language in canonical_languages)
                if kind == 'canonical':
                    canonical_languages.add(language)
                insert(db, 'kb_meaning_form', ('mng:' + statement_id, fid, kind, 'psg:' + statement_id))
        retag_definitions(db, sources, ['mng:' + statement_id for statement_id, _, _ in defined])
        for rule_id, version, conclusion, cited in db.execute(
                'SELECT rule_id,version,conclusion_predicate,cited_statement_id FROM rule_version ORDER BY rule_id,version').fetchall():
            if not db.execute('SELECT 1 FROM kb_inference_rule WHERE rule_id=? AND version=?', (rule_id, version)).fetchone():
                _case_rule(db, rule_id, version, conclusion, cited)
        marks.apply(db)
    after = counts(db)
    result = dict(inserted={k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)}, counts=after)
    if upgraded:
        result['form_decision_upgrade'] = upgraded
    return result


# Table: (key columns, columns that load can set when they are null).
FILLABLE = {'src_source_passage': (('passage_id',), ('summary', 'span_sha256')),
            'src_entity_occurrence': (('occurrence_id',), ('meaning_id',)),
            'kb_meaning': (('meaning_id',), ('definition_kind', 'valid_until')),
            'kb_entity': (('entity_id',), ('kind', 'replaced_by', 'valid_until')),
            'kb_fact': (('fact_id',), ('valid_until', 'annotations')),
            SUPPORT_TABLE: (('fact_id', 'passage_id', 'support_key'), ('valid_until', 'annotations')),
            'kb_inference_rule': (('rule_id', 'version'), ('valid_until',))}
# JSON columns of language-tagged values that take new values of an existing row (merge_language_values): column ->
# True when the column holds one value for each language.
MERGEABLE = {'kb_meaning': {'definitions': True, 'examples': False}}


def merge_language_values(old, new, one_per_language):
    """Merge the JSON texts old and new of a column of MERGEABLE. Return (merged text or None, conflict).

    The stored items stay first and in their order. one_per_language True: each item of new with a language tag
    that old holds no item for comes next; an item of new with a tag of old and another value is a conflict.
    one_per_language False: each item of new that old does not hold comes next. Tags compare without regard to case
    (same_tag). An item of new of the tag und whose value a stored item holds, of any tag, adds nothing: one item for
    each text (retag_definitions or set-definition-languages gave the stored item its tag). merged is None when new
    adds no item."""
    stored, given = json.loads(old), json.loads(new)
    texts = {v['@value'] for v in stored}
    given = [v for v in given if not (v['@language'] == UNDETERMINED and v['@value'] in texts)]
    if one_per_language:
        held = {v['@language'].lower(): v['@value'] for v in stored}
        added = [v for v in given if v['@language'].lower() not in held]
        conflict = any(held.get(v['@language'].lower(), v['@value']) != v['@value'] for v in given)
    else:
        added = [v for v in given
                 if not any(same_tag(v['@language'], w['@language']) and v['@value'] == w['@value'] for w in stored)]
        conflict = False
    return (json_values(stored + added) if added else None), conflict


def known_language_values(old, new, one_per_language):
    """The JSON text old of a column of MERGEABLE, with each item of the tag und replaced by the item of new with the
    same value and another tag (module text of kb/rdfimport.py, Language: a known tag replaces und). An und item
    whose new tag old holds already (one_per_language True: the tag; False: the item; tags compare without regard to
    case) leaves old. Return the text,
    or old when no item changes."""
    stored, given = json.loads(old), json.loads(new)
    tags = {}
    for v in given:
        if v['@language'] != UNDETERMINED:
            tags.setdefault(v['@value'], v['@language'])
    result, changed = [], False
    for v in stored:
        tag = tags.get(v['@value']) if v['@language'] == UNDETERMINED else None
        if tag is None:
            result.append(v)
            continue
        changed = True
        item = {'@value': v['@value'], '@language': tag}
        held = (any(same_tag(w['@language'], tag) for w in stored + result) if one_per_language
                else any(same_tag(w['@language'], tag) and w['@value'] == item['@value'] for w in stored + result))
        if not held:
            result.append(item)
    return json_values(result) if changed else old


def merge_meaning_values(db, record):
    """Add to the stored meaning of a meaning record of `load` the new language values of the record keys definitions
    and examples (meaning_definitions, merge_language_values). A stored item of the tag und with the value of a new
    item of another tag takes that tag (known_language_values). The other stored values stay; a definition of a
    language with a stored definition has no effect. The caller holds the transaction. Return True when the step
    writes the row."""
    stored = db.execute('SELECT definition,definitions,examples FROM kb_meaning WHERE meaning_id=?',
                        (record['meaning_id'],)).fetchone()
    if stored is None or ('definition' in record and record['definition'] != stored[0]):
        return False
    _, definitions, examples = meaning_definitions(record, stored)
    changes = {}
    for column, old, new in (('definitions', stored[1], definitions), ('examples', stored[2], examples)):
        known = known_language_values(old, new, MERGEABLE['kb_meaning'][column])
        merged, _ = merge_language_values(known, new, MERGEABLE['kb_meaning'][column])
        if merged is not None or known != old:
            changes[column] = merged if merged is not None else known
    if changes:
        write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(record['meaning_id'],))
    return bool(changes)


def insert_or_fill(db, table, values, defaults=(), counted=None):
    """Insert a row. For an existing key, set the fillable columns that are null.

    Fillable columns: src_source_passage.summary and span_sha256, src_entity_occurrence.meaning_id, definition_kind and
    valid_until of a meaning, kind, replaced_by and valid_until of an entity, valid_until and annotations of a fact and of a row of src_fact_passage, and
    kb_inference_rule.valid_until. An entity status can change
    from 'active' to 'deprecated' only. The columns of MERGEABLE (meaning.definitions and examples) take the new
    language values of the call after the stored values (merge_language_values); the stored values stay. A new
    definition of a language with a stored definition is another change.
    A column that a reason of the stored row names is fillable too (table_rules.open_columns): the row takes the value of
    the record, and row_write.write removes the reason. A record that itself has an unreadable value for a stored
    row is an error, except when the row has this reason: the stored row stays as it is.
    Another change of an existing row: a plain connection refuses it (ValueError). A connection of open_db in mode
    load keeps the stored value; it counts the row as skipped (db.skipped) when the call fills no column. Mode
    update writes the values (insert). defaults: see insert. counted: the table name for db.skipped, default table.
    """
    keys, fillable = FILLABLE.get(table) or (_primary_key(db, table), ())
    columns = value_columns(db, table, values)
    key_values = [values[columns.index(k)] for k in keys]
    where = ' AND '.join(f'{k}=?' for k in keys)
    stored = db.execute(f'SELECT {",".join(columns)} FROM {table} WHERE {where}', key_values).fetchone()
    mode = getattr(db, 'write_mode', None)
    if stored is None:
        return insert(db, table, values, defaults)
    changes, mergeable = {}, MERGEABLE.get(table, {})
    held = None if error_list(db, table) is None else db.execute(
        f'SELECT {ERROR_COLUMN} FROM {table} WHERE {where}', key_values).fetchone()[0]
    waits, held = open_columns(held, dict(zip(columns, stored))), entries_of(held)
    given = entries_of(values[columns.index(ERROR_COLUMN)]) if ERROR_COLUMN in columns else []
    if new := [entry for entry in given if entry not in held]:
        raise ValueError(new[0]['reason'])
    if mode == 'update':
        return insert(db, table, values, defaults)
    for column, old, new in zip(columns, stored, values):
        if old == new or new is None or column == ERROR_COLUMN:
            continue
        if column in mergeable:
            merged, conflict = merge_language_values(old or '[]', new, mergeable[column])
            if merged is not None:
                changes[column] = merged
            if not conflict or mode == 'load':
                continue
            raise ValueError(f'{table} {"/".join(map(str, key_values))}: column {column} holds another value for a '
                             'language of the new value; add a new record')
        if (column in fillable and old is None) or column in waits or (table == 'kb_entity' and column == 'status'
                                                    and (old, new) == ('active', 'deprecated')):
            changes[column] = new
        elif mode == 'load':
            continue
        else:
            raise ValueError(f'{table} {"/".join(map(str, key_values))}: column {column} holds a different value; '
                             'add a new record')
    if any(entry['column'] and entry['column'] not in columns and entry not in given for entry in held):
        # The record gives a readable value for a field that is no column, for example status of a fact.
        kept = [entry for entry in held if entry['column'] in columns and entry['column'] not in changes or entry in given]
        changes[ERROR_COLUMN] = error_text(kept) if kept else None
    if changes:
        write(db, table, changes=changes, where=where, params=key_values)
    elif mode == 'load':
        _skip(db, counted or table)


# Supports of a fact: the passages that state it (reasoning.fact_supports)
def _drop_trace(db, fact_id):
    """Remove the stored proof of an assertion whose dates hold the as-of date of the run: the assertion is active by
    itself, and a reader takes an assertion with a trace as inactive. The next run of reason writes a proof again."""
    row = db.execute('SELECT u.as_of,f.valid_from,f.valid_until FROM kb_fact_trace t JOIN kb_fact f USING(fact_id) '
                     'LEFT JOIN kb_reasoning_run u ON u.run_id=t.run_id WHERE t.fact_id=?', (fact_id,)).fetchone()
    if row and (not row[0] or _holds(dict(valid_from=row[1], valid_until=row[2]), row[0])):
        for table in ('kb_fact_premise', 'kb_fact_trace'):
            write(db, table, delete=True, where='fact_id=?', params=(fact_id,))


def present_day():
    """The present UTC date as YYYY-MM-DD."""
    return datetime.now(timezone.utc).date().isoformat()


def _holds(support, day):
    """True when the dates of a support hold day."""
    start, end = reasoning.readable(support['valid_from']), reasoning.readable(support['valid_until'])
    return (start is None or start <= day) and (end is None or end > day)


def _joined_dates(supports, day):
    """(valid_from, valid_until) of one interval of the supports, after the join of the intervals that overlap or touch:
    the interval that holds day, else the next one after day, else the last one. None is an open end."""
    if len(supports) == 1:
        return supports[0]['valid_from'], supports[0]['valid_until']
    joined = []
    for start, end in sorted(((reasoning.readable(s['valid_from']), reasoning.readable(s['valid_until'])) for s in supports), key=lambda i: (i[0] is not None, i[0] or '')):
        if not joined or joined[-1][1] is not None and start is not None and start > joined[-1][1]:
            joined.append([start, end])
        elif joined[-1][1] is not None:
            joined[-1][1] = None if end is None else max(joined[-1][1], end)
    return tuple(next((i for i in joined if i[1] is None or i[1] > day), joined[-1]))


def settle_fact(db, fact_id, times=None):
    """Write the passage, the dates and the annotations of an asserted fact from its supports, when a value differs.

    The dates are those of the interval of the active supports that holds the present day, else of the next one, else of
    the last one (_joined_dates). A support that holds the present day gives the passage and the annotations, and one
    that also reaches the end of the interval comes first. Without a support that holds the present day, a support that
    reaches the end gives them. Of equal supports the present passage stays.
    Without an active support the fact keeps its passage and gets the last valid_until. times: see row_write.write."""
    supports = reasoning.fact_supports(db, fact_id)
    if not supports:
        return
    active = [s for s in supports if s['status'] == 'active']
    if active:
        day = present_day()
        start, end = _joined_dates(active, day)
        keeper = min(active, key=lambda s: (not _holds(s, day), s['valid_until'] != end))
    else:
        keeper = supports[0]
        start, end = keeper['valid_from'], max((s['valid_until'] for s in supports if s['valid_until']), default=None)
    values = dict(passage_id=keeper['passage_id'], valid_from=start, valid_until=end, annotations=keeper['annotations'])
    stored = db.execute(f"SELECT {','.join(values)} FROM kb_fact WHERE fact_id=?", (fact_id,)).fetchone()
    if tuple(stored) != tuple(values.values()):
        write(db, 'kb_fact', changes=values, where='fact_id=?', params=(fact_id,), times=times)
        if active:
            _drop_trace(db, fact_id)


def settle_present(db):
    """Settle each fact with an active support that holds the present day while the support of its passage in kb_fact
    does not: the present day passed the end of one interval, or an earlier version wrote a later interval."""
    if not has_support_table(db):
        return
    holds = "{0}.status='active' AND ({0}.valid_from IS NULL OR {0}.valid_from<=:day) AND ({0}.valid_until IS NULL OR {0}.valid_until>:day)"
    for fact, in db.execute(f"""SELECT DISTINCT f.fact_id FROM {SUPPORT_TABLE} s JOIN kb_fact f USING(fact_id)
            WHERE f.origin='asserted' AND {holds.format('s')} AND NOT EXISTS(SELECT 1 FROM {SUPPORT_TABLE} p
              WHERE p.fact_id=f.fact_id AND p.passage_id=f.passage_id AND {holds.format('p')})""",
                            dict(day=present_day())).fetchall():
        settle_fact(db, fact)


def _support_row(db, fact_id, passage_id):
    """The row (status, valid_until, annotations) of the first statement of a passage in src_fact_passage, or None."""
    return db.execute(f'SELECT status,valid_until,annotations FROM {SUPPORT_TABLE} WHERE fact_id=? AND passage_id=? '
                      'ORDER BY rowid', (fact_id, passage_id)).fetchone() if has_support_table(db) else None


def held_support(db, fact_id, passage_id, valid_from=None, valid_until=None, annotations=None, exact=False, renewed=True):
    """The stored statement of a passage that a record repeats, or None: the record is then a further statement.

    A statement with another declared applicability is a further one. One with equal dates or an equal start is the stored
    one. Another one is the stored one when the intervals share a day; a withdrawn statement takes each record. exact: only
    a statement with equal dates and equal applicability is the stored one. renewed: a record with an end is a further
    statement when it holds a day that no active statement of the passage holds. A record without an end names no such day."""
    applies, found, days = reasoning.applicability(annotations), [], []
    start, end = reasoning.readable(valid_from), reasoning.readable(valid_until)
    for held in reasoning.fact_supports(db, fact_id):
        if held['passage_id'] != passage_id:
            continue
        other = reasoning.applicability(held['annotations'])
        if exact:
            if (held['valid_from'], held['valid_until'], other) == (valid_from, valid_until, applies):
                return held
            continue
        if applies and other and applies != other:
            continue
        first, last = reasoning.readable(held['valid_from']), reasoning.readable(held['valid_until'])
        if held['status'] == 'active':
            days.append((first, last))
        if held['valid_from'] == valid_from:
            found.append((0 if held['valid_until'] == valid_until else 1, held))
        elif held['status'] == 'withdrawn' or (first is None or end is None or first < end) and (
                last is None or start is None or start < last):
            found.append((2, held))
    held = min(found, key=lambda row: row[0])[1] if found else None
    if held and renewed and end and all(row['status'] == 'active' for _, row in found) and all(
            text is None or reasoning.readable(text) for text in (valid_from, held['valid_from'], held['valid_until'])):
        # An absent start is no statement on the days before the stored start.
        if reasoning.without((((start or reasoning.readable(held['valid_from'])), end),), days):
            return None
    return held


def keep_first_support(db, fact_id):
    """Write the row of src_fact_passage of the passage in kb_fact, with the row times of kb_fact, when it is absent."""
    add_support_table(db)
    columns = '_created_at,_last_updated_at' if has_times(db, 'kb_fact') else 'NULL,NULL'
    row = db.execute(f"SELECT passage_id,valid_from,valid_until,annotations,{columns} FROM kb_fact WHERE fact_id=? AND "
                     "origin='asserted'", (fact_id,)).fetchone()
    if row is None:
        raise ValueError(f'{fact_id} is no stored asserted fact')
    if _support_row(db, fact_id, row[0]) is None:
        write(db, SUPPORT_TABLE, (fact_id, row[0], 'active', *row[1:4], ''), times=row[4:])


def change_support(db, fact_id, passage_id, changes, times=None, support_key=None):
    """Write column values of one statement of a passage, then settle_fact. The only passage of a fact keeps its values in
    kb_fact. times: the row times of the row of src_fact_passage. A changed row of kb_fact gets the present time, because
    the search index finds a changed row by its time. support_key None: the first statement of reasoning.fact_supports."""
    if _support_row(db, fact_id, passage_id) is not None:
        if support_key is None:
            support_key = next(s['support_key'] for s in reasoning.fact_supports(db, fact_id) if s['passage_id'] == passage_id)
        add_support_table(db)
        write(db, SUPPORT_TABLE, changes=changes, where='fact_id=? AND passage_id=? AND support_key=?',
              params=(fact_id, passage_id, support_key), times=times)
        settle_fact(db, fact_id)
    elif not write(db, 'kb_fact', changes=changes, where="fact_id=? AND passage_id=? AND origin='asserted'",
                   params=(fact_id, passage_id)).rowcount:
        raise ValueError(f'{passage_id} is no support of the fact {fact_id}')


def add_support(db, fact_id, passage_id, valid_from=None, valid_until=None, annotations=None, status='active', times=None,
                exact=False, errors=None):
    """Store a statement of a passage for an asserted fact, then settle_fact. annotations: JSON text or None. Return True
    when the call wrote a row.

    A statement that the database holds (held_support) keeps its values: an active one takes valid_until and annotations
    when they are null, and a withdrawn one takes nothing. The first call for a fact also writes the row of the passage
    in kb_fact. times: see change_support. errors: the reasons of the new row (readable_value)."""
    held = held_support(db, fact_id, passage_id, valid_from, valid_until, annotations, exact)
    if held:
        changes = {name: value for name, value in (('valid_until', valid_until), ('annotations', annotations))
                   if held['status'] == 'active' and held[name] is None and value is not None}
        if changes:
            change_support(db, fact_id, passage_id, changes, times, held['support_key'])
        return bool(changes)
    keep_first_support(db, fact_id)
    first = _support_row(db, fact_id, passage_id) is None
    write(db, SUPPORT_TABLE, (fact_id, passage_id, status, valid_from, valid_until, annotations, '' if first else identity(
        'sup', fact_id, passage_id, valid_from or '', valid_until or '', annotations or '', status), *_given(errors)), times=times)
    settle_fact(db, fact_id)
    return True


def end_support(db, fact_id, passage_id, day, status='withdrawn'):
    """End each statement of a passage for a fact on day, then settle_fact. status withdrawn: the passage does not state
    the fact. status active: the source gives the end. Return the passage in kb_fact when the dates of the fact hold day,
    or None."""
    held = [s for s in reasoning.fact_supports(db, fact_id) if s['passage_id'] == passage_id]
    if not held:
        raise ValueError(f'{passage_id} is no support of the fact {fact_id}')
    if status == 'withdrawn':
        keep_first_support(db, fact_id)
    for support in held:
        until = min(day, support['valid_until'] or day)
        changes = dict(valid_until=until) if status == 'active' else dict(status=status, valid_until=until)
        if any(support[name] != value for name, value in changes.items()):
            change_support(db, fact_id, passage_id, changes, support_key=support['support_key'])
    supports = reasoning.fact_supports(db, fact_id)
    dates = db.execute('SELECT valid_from,valid_until FROM kb_fact WHERE fact_id=?', (fact_id,)).fetchone()
    return supports[0]['passage_id'] if supports[0]['status'] == 'active' and _holds(
        dict(zip(('valid_from', 'valid_until'), dates)), day) else None


def state_fact(db, fact_id, passage_id, valid_from=None, valid_until=None, annotations=None):
    """Make an assertion of a stored derived fact: a source states what a rule concluded."""
    write(db, 'kb_fact', changes=dict(origin='asserted', passage_id=passage_id, run_id=None, valid_from=valid_from,
                                      valid_until=valid_until, annotations=annotations),
          where="fact_id=? AND origin='derived'", params=(fact_id,))
    _drop_trace(db, fact_id)


def fact_terms(record):
    """(subject, predicate, object, object_kind, datatype, language) of a fact record. An absent part of the triple is None."""
    parts = record['triple']
    if not isinstance(parts, list) or not 0 < len(parts) < 4 or all(part is None for part in parts):
        raise ValueError('triple is no list of a subject, a predicate and an object')
    return (*parts, *[None] * (3 - len(parts)), record.get('object_kind') or 'entity', record.get('datatype'), record.get('language'))


def _load_fact(db, fact_id, terms, record):
    """Write one fact record: a new fact, a further support of a stored fact, or values of a stored support.

    A withdrawal without valid_until and without a stored date stays an error: no row can say when the passage ends."""
    passage, status, errors = record.get('passage_id'), record.get('status'), error_list(db, 'kb_fact')
    dates = record.get('valid_from'), record.get('valid_until'), readable_value(
        errors, 'annotations', record.get('annotations'), 'one JSON object', lambda: fact_annotations(record))
    if status not in (None, 'active', 'withdrawn'):
        reason = f'fact status {status!r}: use active or withdrawn'
        if errors is None:
            raise ValueError(reason)
        errors.append(dict(column='status', rule="status IN ('active','withdrawn')", value=status, reason=reason))
        status = None
    withdrawn = status == 'withdrawn'
    if withdrawn and not dates[1]:
        raise ValueError('a withdrawn fact record needs valid_until')
    row, mode = (fact_id, *terms, 'asserted', passage, None, *dates, *_given(errors)), getattr(db, 'write_mode', None)
    stored = db.execute('SELECT origin,passage_id FROM kb_fact WHERE fact_id=?', (fact_id,)).fetchone()
    if stored is None:
        insert(db, 'kb_fact', row)
        if withdrawn and passage is not None:
            end_support(db, fact_id, passage, dates[1])
        return
    if stored[0] != 'derived' and None in (passage, stored[1]):
        # Without a passage, the record or the row has no support. A passage of the record completes the row.
        insert_or_fill(db, 'kb_fact', row)
        if withdrawn and passage is not None:
            end_support(db, fact_id, passage, dates[1])
        return
    if stored[0] == 'derived':
        if passage is None or errors:
            raise ValueError(errors[0]['reason'] if errors else 'passage_id is missing')
        if not withdrawn:
            state_fact(db, fact_id, passage, *dates)
        elif mode == 'load':
            _skip(db, 'kb_fact')
        return
    repeated = held_support(db, fact_id, passage, *dates, renewed=mode != 'update')
    if repeated is None and mode != 'update' or repeated is None and not any(
            s['passage_id'] == passage for s in reasoning.fact_supports(db, fact_id)):
        add_support(db, fact_id, passage, *dates, status=status or 'active', errors=errors)
        if mode == 'update' and not withdrawn:
            write(db, 'kb_fact', changes=dict(passage_id=passage), where='fact_id=?', params=(fact_id,))
            settle_fact(db, fact_id)
        return
    if repeated and repeated['status'] == 'active' and status != 'withdrawn' and repeated['valid_until'] and dates[1] is None \
            and mode != 'update' and getattr(db, 'closed_statements', None) is not None:
        db.closed_statements.append(dict(fact_id=fact_id, passage_id=passage, valid_from=repeated['valid_from'],
                                         valid_until=repeated['valid_until']))
    other = repeated and mode != 'update' and (dates[1] or repeated['valid_until'] is None) and [name for name, date in (('valid_from', dates[0]), ('valid_until', dates[1]))
                                               if date is not None and repeated[name] != date and (name, repeated[name]) != ('valid_until', None)]
    if other and getattr(db, 'skipped_dates', None) is not None:
        db.skipped_dates.append(dict(
            fact_id=fact_id, passage_id=passage, status=repeated['status'],
            stored=dict(valid_from=repeated['valid_from'], valid_until=repeated['valid_until']),
            record=dict(valid_from=dates[0], valid_until=dates[1])))
    key = repeated['support_key'] if repeated else ''
    held = _support_row(db, fact_id, passage) and (repeated['status'] if repeated else 'active',)
    if held is None and passage == stored[1]:
        if not withdrawn:
            return insert_or_fill(db, 'kb_fact', row)
        if mode == 'load':
            return _skip(db, 'kb_fact')
        keep_first_support(db, fact_id)
        held = _support_row(db, fact_id, passage)
    if status not in (None, held[0]) and mode == 'load':
        return _skip(db, 'kb_fact')
    add_support_table(db)
    # A record without a status keeps the stored one, so a repeated load reopens no withdrawn support.
    insert_or_fill(db, SUPPORT_TABLE, (fact_id, passage, status or held[0], *dates, key, *_given(errors)),
                   () if status else ('status',), counted='kb_fact')
    if mode == 'update' and passage != stored[1] and _support_row(db, fact_id, passage)[0] == 'active':
        write(db, 'kb_fact', changes=dict(passage_id=passage), where='fact_id=?', params=(fact_id,))
    settle_fact(db, fact_id)


def _absent(record, **columns):
    """The columns whose record key is absent. columns: column name -> record key."""
    return tuple(column for column, key in columns.items() if key not in record)


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ONTOLOGY_TABLES
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (t,)).fetchone()}


def _given(errors):
    """The last value of a row: the reasons of a record with an unreadable value, or no value."""
    return (error_text(errors),) if errors else ()


def _checked_rule(db, rule):
    """reasoning.rule_record of a rule whose body a run can evaluate, or the error of its body."""
    r = reasoning.rule_record(rule)
    if r.get('body_sql') is not None:
        reasoning.validate(db, r['body_sql'])
        reasoning.check_negation(r['body_sql'], [e['negated_predicate'] for e in r.get('exceptions', [])], r.get('kind'))
    return r


def rule_exceptions(record):
    """The exceptions of a rule record as objects. A text is the description of an exception without negated_predicate."""
    given = record.get('exceptions') or []
    return [e if isinstance(e, dict) else {'description': e} for e in (given if isinstance(given, list) else [given])]


def load_rules(db, rules):
    """Insert rule records. A version with valid_from closes each earlier open version of the same rule
    (valid_until = that date). Without valid_from, `structure` lists the earlier open versions. A rule with a body that no
    run can evaluate goes in without a body, with its reason: no run evaluates it."""
    for rule in rules:
        rule = dict(rule, exceptions=rule_exceptions(rule))
        errors, pattern = error_list(db, 'kb_inference_rule'), ('body', 'head', 'negated', 'filters', 'body_pattern', 'body_sql')
        r = readable_value(errors, 'body_sql', {key: rule[key] for key in pattern if key in rule},
                           'a pattern or a SELECT that a run can evaluate', lambda: _checked_rule(db, rule),
                           {key: value for key, value in rule.items() if key not in pattern})
        insert_or_fill(db, 'kb_inference_rule', (r['rule_id'], r['version'], r.get('kind'), r.get('stratum', 0),
                                              r.get('priority', 0), r.get('condition'), r.get('action'), r.get('head_predicate'),
                                              r.get('body_pattern'), r.get('body_sql'), r.get('passage_id'),
                                              r.get('status', 'active'), r.get('valid_from'), r.get('valid_until'), *_given(errors)),
                       _absent(r, stratum='stratum', priority='priority', status='status'))
        if r.get('valid_from'):
            write(db, 'kb_inference_rule', changes={'valid_until': r['valid_from']},
                  where='rule_id=? AND version<? AND valid_until IS NULL', params=(r['rule_id'], r['version']))
        for i, e in enumerate(r['exceptions']):
            insert(db, 'kb_rule_exception', (r['rule_id'], r['version'], i, e.get('negated_predicate'), e.get('description'),
                                          e.get('passage_id')))


def _literal_correction_index(db):
    """Index every before and after typed triple of correction events once for a source load."""
    by_tuple = {}
    rows = db.execute("SELECT record FROM hist_record_withdrawal WHERE table_name='kb_fact_correction'").fetchall()
    columns = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language')
    for (text,) in rows:
        try:
            event = json.loads(text)
            old = event['fact_before']
            correction = event['correction']
            fact_id = old['fact_id']
            old_key = tuple(old[key] for key in columns)
            after_key = tuple(old[key] if key != 'object' else correction['after'] for key in columns)
            corrected_id = event.get('corrected_fact_id', fact_id)
        except (TypeError, KeyError, json.JSONDecodeError) as error:
            raise ValueError(f'kb_fact_correction history is invalid: {error}') from error
        by_tuple.setdefault(old_key, set()).add(fact_id)
        by_tuple.setdefault(after_key, set()).add(corrected_id)
    return by_tuple


# The states of src_occurrence_review. A row without a stated reason holds its state as the reason: nobody read the text.
REVIEW_STATES = ('pending_context', 'ambiguous', 'unresolved')


def _occurrence_review(db, occurrence, oid, fid):
    candidates = occurrence.get('candidate_meaning_ids')
    if candidates is None:
        return
    errors = error_list(db, 'src_occurrence_review')
    readable = isinstance(candidates, list) and all(isinstance(item, str) and item.strip() for item in candidates)
    if not readable:
        reason = 'candidate_meaning_ids must be an array of meaning identifiers'
        if errors is None:
            raise ValueError(reason)
        errors.append(dict(column='candidate_meaning_ids', rule='an array of meaning identifiers', value=candidates, reason=reason))
    candidates = sorted(set(candidates)) if readable else []
    for ident in candidates:
        if not db.execute('SELECT 1 FROM kb_meaning_form WHERE form_id=? AND meaning_id=?', (fid, ident)).fetchone():
            raise ValueError(f'unknown candidate meaning for this form: {ident}')
    state = 'unresolved' if not candidates else 'pending_context' if len(candidates) == 1 else 'ambiguous'
    reason = occurrence.get('review_reason', state)
    if not isinstance(reason, str) or not reason.strip():
        if errors is None:
            raise ValueError('review_reason must contain text')
        errors.append(dict(column='reason', rule='a text', value=reason, reason='review_reason must contain text'))
        reason = None
    row = (oid, json.dumps(candidates) if readable else None, state, reason)
    stored = db.execute('SELECT occurrence_id,candidate_meaning_ids,review_state,reason FROM src_occurrence_review '
                        'WHERE occurrence_id=?', (oid,)).fetchone()
    if stored is not None and tuple(stored) != row:
        if 'review_reason' not in occurrence:       # a repeated search gives no reason and removes none
            return _skip(db, 'src_occurrence_review') if hasattr(db, 'skipped') else None
        _withdraw_row(db, 'src_occurrence_review', 'occurrence_id=?', [oid], 'a later review of the occurrence',
                      date.today().isoformat())
    insert_legacy(db, 'src_occurrence_review', (*row, *_given(errors)))


# The lists of a load file in load order: a list comes after each list that its records name.
RECORD_LISTS = {'edition_evidence': 'src_edition_evidence', 'review_gaps': 'src_review_gap',
                'gap_resolutions': 'src_review_gap', 'namespaces': 'kb_namespace', 'passages': 'src_source_passage',
                'domains': 'kb_domain', 'entities': 'kb_entity', 'meanings': 'kb_meaning', 'forms': 'kb_meaning_form',
                'occurrences': 'src_entity_occurrence', 'facts': 'kb_fact', 'rules': 'kb_inference_rule',
                'extractions': 'src_extraction_record', 'decisions': 'tmp_build_form_decision',
                'decision_reviews': 'tmp_build_decision_review', 'edition_watch': 'src_edition_watch',
                'candidates': 'tmp_build_term_candidate'}
NO_TRIAGE_RULES = ('load takes no list triage_rules: write the triage rules into triage_rules.json in the folder of '
                   'the database and run triage')


ABSENT_KINDS = ('No record states the kind of these records, so the column stays empty. An entity without a kind has no type in the '
                'OWL export, and no check of a class or of a property reads it.')


def absent_kinds(db, records):
    """The key absent_kinds of the reply of a load, or nothing: the stored entities without a kind and the stored meanings
    without a definition_kind among the accepted records, a list of (list field, record)."""
    found = {}
    for field, table, key, column in (('entities', 'kb_entity', 'entity_id', 'kind'),
                                      ('meanings', 'kb_meaning', 'meaning_id', 'definition_kind')):
        ids = json.dumps([record[key] for name, record in records if name == field])
        rows = [r[0] for r in db.execute(f'SELECT {key} FROM {table} WHERE {key} IN (SELECT value FROM json_each(?)) '
                                         f'AND {column} IS NULL ORDER BY 1', (ids,))]
        if rows:
            found[f'{table}.{column}'] = rows
    return dict(absent_kinds=dict(note=ABSENT_KINDS, **found)) if found else {}


def _records(data, field):
    """The records of one list of a load file. namespaces is an object: each pair (prefix, IRI) counts as a record."""
    records = data.get(field, ())
    return records.items() if field == 'namespaces' and records else records


def _load_record(db, field, record, correction_index):
    """Write one record of the list field (RECORD_LISTS). The caller holds the transaction.

    A record without a needed value, or with a value that a rule of the table or this program cannot read, goes in with the
    reason in the column check_errors. An absent key, an absent reference and another record with the same key stay an error."""
    if field in ('edition_evidence', 'review_gaps'):
        table = RECORD_LISTS[field]
        if table == 'src_review_gap' and record.get('resolution') is None:
            stored = db.execute('SELECT resolution FROM src_review_gap WHERE gap_key=?', (record['gap_key'],)).fetchone()
            record = dict(record, resolution=stored and stored[0])
        insert_legacy(db, table, tuple(record.get(key) for key in _columns(db, table) if key != ERROR_COLUMN or key in record))
    elif field == 'gap_resolutions':
        key, evidence = record['gap_key'], record['resolution']
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError('resolution requires evidence')
        current = db.execute('SELECT resolution FROM src_review_gap WHERE gap_key=?', (key,)).fetchone()
        if current is None or current[0] not in (None, evidence):
            raise ValueError('unknown or conflicting review gap')
        if current[0] is None:
            write(db, 'src_review_gap', changes={'resolution': evidence}, where='gap_key=?', params=(key,))
    elif field == 'namespaces':
        insert(db, 'kb_namespace', tuple(record))
    elif field == 'passages':
        p = record
        insert_or_fill(db, 'src_source_passage', (p['passage_id'], p.get('section_id'), p.get('statement_id'),
                                                  p.get('ordinal', 0), p.get('locator'), p.get('summary'),
                                                  p.get('span_sha256')), _absent(p, ordinal='ordinal'))
    elif field == 'domains':
        d = record
        insert(db, 'kb_domain', (d['domain_id'], d.get('label'), d.get('parent_domain_id'), d.get('subject_id')))
    elif field == 'entities':
        e = record
        insert_or_fill(db, 'kb_entity', (e['entity_id'], e.get('iri'), e.get('kind'), e.get('status', 'active'),
                                         e.get('replaced_by'), e.get('valid_from'), e.get('valid_until')),
                       _absent(e, status='status') + (('kind',) if e.get('kind') is None else ()))
    elif field == 'meanings':
        m = record
        stored = db.execute('SELECT definition,definitions,examples FROM kb_meaning WHERE meaning_id=?',
                            (m['meaning_id'],)).fetchone()
        errors = error_list(db, 'kb_meaning')
        text, definitions, examples = meaning_definitions(m, stored, errors)
        insert_or_fill(db, 'kb_meaning', (m['meaning_id'], m.get('entity_id'), m.get('domain_id'), text,
                                          m.get('definition_kind'), m.get('authority'), m.get('passage_id'),
                                          m.get('reference_title'), m.get('reference_uri'), m.get('reference_edition'),
                                          m.get('reference_locator'), m.get('valid_from'), m.get('valid_until'), None,
                                          definitions, examples, *_given(errors)),
                       _absent(m, definition_kind='definition_kind') + ('definition_mark',))
    elif field == 'forms':
        f = record
        fid = form_id(f['written_form'], f.get('language'))
        insert(db, 'kb_lexical_form', (fid, f['written_form'], f.get('language'), normalize(f['written_form'])))
        insert(db, 'kb_meaning_form', (f['meaning_id'], fid, f['form_type'], f.get('passage_id')))
    elif field == 'occurrences':
        o = record
        fid = form_id(o['written_form'], o.get('language'))
        insert(db, 'kb_lexical_form', (fid, o['written_form'], o.get('language'), normalize(o['written_form'])))
        oid = o.get('occurrence_id') or identity('occ', o.get('passage_id'), fid, o.get('start_offset'))
        try:
            insert_or_fill(db, 'src_entity_occurrence', (oid, o.get('passage_id'), fid, o.get('meaning_id'),
                                                         o.get('start_offset'), o.get('end_offset'), o.get('method')))
            _occurrence_review(db, o, oid, fid)
        except ValueError as error:
            raise ValueError(f"{error}. Occurrence of '{o['written_form']}' in {o.get('passage_id')} at "
                             f"{o.get('start_offset')}: another meaning or method is stored for it. A form that is "
                             'a common phrase gives such conflicts; see the phrase_form list of structure') from error
    elif field == 'facts':
        f = record
        terms = fact_terms(f)
        corrected_ids = correction_index.get(terms, set())
        if len(corrected_ids) > 1:
            raise ValueError('fact input matches correction history of multiple fact IDs')
        if corrected_ids:
            fact_id = next(iter(corrected_ids))
            stored_id = reasoning.stored_fact_id(db, terms)
            if stored_id != fact_id:
                raise ValueError(f'fact {fact_id}: load input matches a corrected historical triple, not the current typed triple')
        else:
            fact_id = reasoning.fact_id(*terms)
        _load_fact(db, fact_id, terms, f)
    elif field == 'rules':
        load_rules(db, [record])
    elif field == 'extractions':
        x = record
        insert(db, 'src_extraction_record', (x['edition_id'], x['tool'], x.get('tool_version'), x['arguments'],
                                             x.get('heading'), x.get('text_sha256'), x.get('extracted_on'), x.get('verified_on'),
                                             x.get('span_count')))
    elif field == 'decisions':
        d = record
        key = decision_key(d)
        if key[0] and not db.execute('SELECT 1 FROM source_document WHERE document_id=?', key[:1]).fetchone():
            raise ValueError(f"decision {form_id(d['written_form'], d['language'])}: no document {key[0]}")
        errors = error_list(db, 'tmp_build_form_decision')
        if 'triage_rule_id' in d:
            reason = (f"decision {form_id(d['written_form'], d['language'])}: a decision takes no "
                      'triage_rule_id; run triage to write the decisions of a triage rule')
            if errors is None:
                raise ValueError(reason)
            errors.append(dict(column='triage_rule_id', rule='no triage_rule_id', value=d['triage_rule_id'], reason=reason))
        insert(db, 'tmp_build_form_decision', key + (d.get('decision'), d.get('reason'), *_given(errors)))
    elif field == 'decision_reviews':
        r = record
        key = decision_key(r)
        name = (form_id(r['written_form'], r['language']) + ' ' + key[0]).strip()
        if not db.execute('SELECT 1 FROM tmp_build_form_decision WHERE ' + ' AND '.join(f'{c}=?' for c in DECISION_KEY),
                          key).fetchone():
            raise ValueError(f'decision review {name}: no form decision with this key')
        reviewer = r.get('reviewer')
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError(f'decision review {name}: reviewer is missing')
        insert(db, 'tmp_build_decision_review', key + (reviewer, r.get('reviewed_on')))
    elif field == 'edition_watch':
        w = record
        insert(db, 'src_edition_watch', (w['document_id'], w.get('announcement_uri'), w.get('method'), w.get('last_checked'),
                                         w.get('last_seen_edition_id')))
    elif field == 'candidates':
        c = record
        text = normalize(c.get('term') or c['normalized'])
        write(db, 'tmp_build_term_candidate',
              (c['document_id'], text, c.get('language', UNDETERMINED), c.get('method'),
               c.get('count', c.get('occurrences')), c.get('passage_id'), c.get('noise')), conflict='REPLACE')
    else:
        raise ValueError(f'load takes no list {field}')


def incomplete_lines(db, ident, record, source_id=None, file=None):
    """The lines of the error log for the reasons that the rows of this record got (row_errors of the connection), one line for
    each reason. ident: the ID of the record. The record is in the database. row_errors is empty afterwards."""
    found = getattr(db, 'row_errors', None) or {}
    entries = [(key[0], entry) for key, errors in found.items() for entry in errors]
    if found:
        db.row_errors = {}
    return [dict(time=utc_now(), source_id=source_id, file=None if file is None else str(file), table=table,
                 record_id=ident, field=entry.get('column') or None,
                 error=f"{entry.get('reason')}: {entry.get('rule')}", record=record, waiting=False, status='incomplete')
            for table, entry in entries]


def load(db, data, sources=None):
    """Import ontology records. A plain connection skips an identical row, fills a null fillable column
    (insert_or_fill) and refuses another change of a row with an existing key. A connection of open_db in mode load
    inserts new rows, fills the null fillable columns, keeps each other stored value and counts the rows without a
    change under the key skipped. Mode update writes each value that the record gives over the stored value.

    List decision_reviews: written_form, language, optional document_id (the key of a stored form decision),
    reviewer (the agent run identifier that the workflow script records) and reviewed_on (YYYY-MM-DD).

    Column kb_meaning.definition_mark: marks.apply sets it after the records, in the same transaction. A meaning with
    the definition '' gets the term of the case definition_missing (kb/marks.py) or a kb_vocabulary_gap row. The load
    reads no record key definition_mark; the record key definition_status of a record file of an earlier layer has no
    effect.

    Meaning keys definitions and examples: lists of JSON-LD language-tagged values [{"@value": TEXT, "@language":
    TAG}], one definition for each language (meaning_definitions). A meaning record gives definition, definitions or
    both. After the records, in the same transaction, each item of the tag und of definitions and examples of the
    meanings of the records takes the tag of steps b and c of DefinitionLanguages (retag_definitions). sources:
    {edition_id: TAG} of source_list_languages; None: the languages of sources.jsonl in the folder of the database
    file (folder_source_languages). Fact key annotations: a JSON object with the data of the fact that the triple
    does not hold (fact_annotations).

    A record that breaks a rule of its table goes in with its reason (_load_record). The key incomplete names each one:
    table, record_id, field, error and record. A file without the column check_errors refuses it, and the load writes nothing.
    """
    if sources is None:
        sources = folder_source_languages(db)
    create(db, sources)
    if own_connection(db):
        db.skipped, db.closed_statements, db.skipped_dates = {}, [], []
    before, incomplete = counts(db), []
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        settle_present(db)
        correction_index = _literal_correction_index(db) if data.get('facts') else {}
        if own_connection(db):
            db.row_errors = {}
        for field in RECORD_LISTS:
            if field == 'decisions' and 'triage_rules' in data:
                raise ValueError(NO_TRIAGE_RULES)
            for record in _records(data, field):
                _load_record(db, field, record, correction_index)
                incomplete.extend(incomplete_lines(db, RecordLoader._ident(field, record), record))
        if data.get('meanings'):
            retag_definitions(db, sources, [m['meaning_id'] for m in data['meanings']])
        marks.apply(db)
    after = counts(db)
    result = dict(inserted={k: after[k] - before.get(k, 0) for k in after if after[k] != before.get(k, 0)})
    if own_connection(db) and db.write_mode is not None:
        result['skipped'] = dict(db.skipped)
        if db.closed_statements:
            result['closed_statements'] = list(db.closed_statements)
        if db.skipped_dates:
            result['skipped_dates'] = list(db.skipped_dates)
    if incomplete:
        result['incomplete'] = incomplete
    result.update(absent_kinds(db, [(field, record) for field in ('entities', 'meanings') for record in data.get(field) or ()]))
    return result


class _MeaningLanguages:
    """The tags of DefinitionLanguages for single meanings: the same steps, with one lookup by key for each meaning.
    meanings_of: a function entity ID -> the IDs of the stored meanings of the entity; None: a query."""

    def __init__(self, db, sources=None, meanings_of=None):
        self.db, self.sources = db, {} if sources is None else sources
        self.meanings_of = meanings_of or (lambda entity: [row[0] for row in db.execute(
            'SELECT meaning_id FROM kb_meaning WHERE entity_id=?', (entity,))])

    def tag(self, meaning, entity):
        editions = [row[0] for row in self.db.execute(
            'SELECT s.edition_id FROM kb_meaning m JOIN src_source_passage p ON p.passage_id=m.passage_id '
            'JOIN document_section s ON s.section_id=p.section_id WHERE m.meaning_id=? '
            'UNION SELECT s.edition_id FROM kb_meaning m JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id '
            'JOIN src_source_passage p ON p.passage_id=mf.passage_id '
            'JOIN document_section s ON s.section_id=p.section_id WHERE m.meaning_id=? AND m.passage_id IS NULL',
            (meaning, meaning))]
        tags = {self.sources.get(edition) for edition in editions}
        if len(tags) == 1 and None not in tags:
            return tags.pop(), SOURCE_STEP
        tags = {row[0] or UNDETERMINED for row in self.db.execute(
            'SELECT DISTINCT f.language FROM kb_meaning m JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id '
            'JOIN kb_lexical_form f ON f.form_id=mf.form_id WHERE m.meaning_id IN (SELECT value FROM json_each(?)) '
            "AND m.valid_until IS NULL AND (f.language IS NULL OR f.language<>'zxx')",
            (json.dumps(list(self.meanings_of(entity))),))}
        if len(tags) == 1 and UNDETERMINED not in tags:
            return tags.pop(), FORMS_STEP
        return UNDETERMINED, None


# Field of a record -> the table that holds the row with this ID.
REFERENCE_FIELDS = {'section_id': 'document_section', 'passage_id': 'src_source_passage', 'domain_id': 'kb_domain',
                    'parent_domain_id': 'kb_domain', 'entity_id': 'kb_entity', 'replaced_by': 'kb_entity',
                    'meaning_id': 'kb_meaning', 'edition_id': 'document_edition', 'document_id': 'source_document'}
OWN_KEYS = {'passages': 'passage_id', 'domains': 'domain_id', 'entities': 'entity_id', 'meanings': 'meaning_id',
            'rules': 'rule_id'}
# The errors that a wrong record can cause. Another error of SQLite (a lock, a full disk) stops the load.
RECORD_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, sqlite3.IntegrityError,
                 sqlite3.DataError, sqlite3.InterfaceError, sqlite3.ProgrammingError)


class RecordLoader:
    """Load of ontology records with one savepoint for each record (command load --per-record).

    A record that breaks a rule of its table goes in with its reason (_load_record), and each reason gives one line of the
    error log with status incomplete. A record that no table can take writes nothing and gives one line: an absent key, an absent
    reference, another stored record with the same key, or a file without the column check_errors. The other records load.
    The rules of `load` in mode load apply, with these differences:
      - A tagged definition or example takes the place of the stored `und` item with the same text.
      - A definition fills the stored definition '' of the same meaning, entity and passage: the correction of a
        refused definition arrives this way.
      - A meaning or a rule version whose ID holds another record is an error. `load` keeps the stored record and
        counts it as skipped.
      - A record that names a refused record of its file waits: the log line has waiting true.
    After the records, the language tags and the marks of the accepted records get the values that `load` gives.

    One object serves many files. create runs once. sources: as in load. meanings_of: see _MeaningLanguages."""

    def __init__(self, db, sources=None, meanings_of=None):
        self.db = db
        self.sources = folder_source_languages(db) if sources is None else sources
        create(db, self.sources)
        self.order = _MeaningLanguages(db, self.sources, meanings_of)
        self.refresh()

    def refresh(self):
        """Read the stored values that the loads share. Call it after a change of the database by another process."""
        self.corrections = _literal_correction_index(self.db)
        self.mark_terms = {case: marks.term_of(self.db, case) for case in marks.CASES}

    # One record
    def _stored(self, table, key, ident):
        return self.db.execute(f'SELECT 1 FROM {table} WHERE {key}=?', (ident,)).fetchone() is not None

    def _references(self, field, record):
        """The IDs that a record names: a list of (record field, table, key column, ID)."""
        found = []
        if not isinstance(record, dict):
            return found
        for name, table in REFERENCE_FIELDS.items():
            if name != OWN_KEYS.get(field) and isinstance(record.get(name), str):
                key = {'parent_domain_id': 'domain_id', 'replaced_by': 'entity_id'}.get(name, name)
                found.append((name, table, key, record[name]))
        terms = []
        if field == 'facts' and isinstance(record.get('triple'), list):
            terms = record['triple'][:3 if record.get('object_kind', 'entity') == 'entity' else 2]
        elif field == 'rules':
            negated = record.get('negated')
            groups = [record.get('body'), [record.get('head')]]
            if isinstance(negated, list):
                groups.extend(negated)
            terms = [term for group in groups if isinstance(group, list) for triple in group
                     if isinstance(triple, list) for term in triple[:3]]
        found.extend(('triple' if field == 'facts' else 'body', 'kb_entity', 'entity_id', term) for term in terms
                     if isinstance(term, str) and term in self.own_entities)
        return found

    def _missing(self, field, record):
        return [r for r in self._references(field, record) if not self._stored(*r[1:])]

    def _write(self, field, record):
        db = self.db
        if field != 'namespaces' and not isinstance(record, dict):
            raise ValueError('the record is no JSON object')
        if field in ('facts', 'rules'):
            missing = [r for r in self._missing(field, record) if r[1] == 'kb_entity']
            if missing:
                raise ValueError(f'the entity {missing[0][3]} is not stored')
        if getattr(db, 'write_mode', None) != 'update':
            if field == 'meanings':
                self._stored_meaning(record)
            elif field == 'rules':
                self._stored_rule(record)
        _load_record(db, field, record, self.corrections)

    def _stored_meaning(self, record):
        """Prepare the stored meaning with the ID of the record: the conflict test, the first text of a definition ''
        and the tag of an und item."""
        db = self.db
        names = ('entity_id', 'passage_id', 'definition', 'definitions', 'examples', 'valid_until')
        row = db.execute(f'SELECT {",".join(names)} FROM kb_meaning WHERE meaning_id=?', (record['meaning_id'],)).fetchone()
        if row is None:
            return
        entity, passage, definition, definitions, examples, valid_until = row
        waits = self._waits('kb_meaning', dict(zip(names, row)), 'meaning_id=?', (record['meaning_id'],))
        if any(stored != record.get(name) and name not in waits for name, stored in zip(names[:2], row)):
            raise ValueError(f"meaning_id {record['meaning_id']} is the ID of another stored meaning (entity {entity}, "
                             f'passage {passage}): give a new ID')
        text, new_definitions, new_examples = meaning_definitions(record, errors=error_list(db, 'kb_meaning'))
        definitions, examples, changes = definitions or '[]', examples or '[]', {}
        if text and not definition and definitions == '[]' and valid_until is None:
            changes.update(definition=text, definitions=new_definitions)
        for column, old, new in (('definitions', definitions, new_definitions), ('examples', examples, new_examples)):
            values, given, changed = json.loads(old), json.loads(new), False
            for item in values:
                tag = next((v['@language'] for v in given if v['@value'] == item['@value']
                            and v['@language'] != UNDETERMINED), None)
                if item['@language'] == UNDETERMINED and tag is not None and not any(
                        same_tag(v['@language'], tag) and (column == 'definitions' or v['@value'] == item['@value'])
                        for v in values):
                    item['@language'], changed = tag, True
            if changed:
                changes[column] = json_values(values)
        if changes:
            write(db, 'kb_meaning', changes=changes, where='meaning_id=?', params=(record['meaning_id'],))

    def _waits(self, table, row, where, params):
        """The columns of a stored row that a reason names: a record can complete them."""
        if error_list(self.db, table) is None:
            return set()
        return open_columns(self.db.execute(f'SELECT {ERROR_COLUMN} FROM {table} WHERE {where}', params).fetchone()[0], row)

    def _stored_rule(self, record):
        names, key = ('condition', 'action', 'passage_id'), (record['rule_id'], record['version'])
        row = self.db.execute(f'SELECT {",".join(names)} FROM kb_inference_rule WHERE rule_id=? AND version=?', key).fetchone()
        waits = () if row is None else self._waits('kb_inference_rule', dict(zip(names, row)), 'rule_id=? AND version=?', key)
        if row is not None and any(stored != record.get(name) and name not in waits for name, stored in zip(names, row)):
            raise ValueError(f"rule_id {record['rule_id']} version {record['version']} is the key of another stored "
                             'rule: give a new ID')

    def _error_field(self, field, record, error):
        """(record field or None, error text)."""
        text = str(error)
        if isinstance(error, KeyError):
            return error.args[0], f'{error.args[0]} is missing'
        if 'FOREIGN KEY' in text:
            missing = self._missing(field, record)
            if missing:
                return missing[0][0], f'{missing[0][0]} {missing[0][3]} is not stored'
        if isinstance(error, ValueError) and field in ('facts', 'rules') and text.endswith(' is not stored'):
            return ('triple' if field == 'facts' else 'body'), text
        named = re.search(r'constraint failed: (?:\w+\.)?(\w+)', text)
        named = column_of(text) or named and named[1]
        if text.startswith('NOT NULL'):
            named = text.rsplit('.', 1)[-1]
            text = f'{named} is missing'
        if named and isinstance(record, dict) and named in _columns(self.db, RECORD_LISTS[field]):
            return named, text
        return None, text

    # One file
    def load(self, data, error_log=None, source_id=None, file=None):
        """Load the records of data. Append one JSON line to error_log for each record that did not load and for each reason
        of a record that went in with one. Return loaded and stored (list name -> count; stored: the record was there and
        nothing changed), refused, waiting and incomplete (lists of the log lines) and changed_marks."""
        if not isinstance(data, dict):
            raise ValueError('the load file holds no JSON object')
        db = self.db
        if own_connection(db):
            db.skipped, db.closed_statements, db.skipped_dates, db.row_errors = {}, [], [], {}
        items, left, incomplete = [], [], []
        for field in RECORD_LISTS:
            records = data.get(field) or ()
            if not isinstance(records, dict if field == 'namespaces' else list) and records:
                left.append((field, records, ValueError(f'{field} has another form than `load` reads')))
                continue
            items.extend((field, record) for record in _records(data, field) or ())
        for field in data.keys() - RECORD_LISTS.keys():
            left.append((field, data[field], ValueError(NO_TRIAGE_RULES if field == 'triage_rules' else
                                                        f'load takes no list {field}')))
        self.own_entities = {r['entity_id'] for field, r in items if field == 'entities' and isinstance(r, dict)
                             and isinstance(r.get('entity_id'), str)}
        loaded, stored, accepted = {}, {}, []
        with db:
            db.execute('BEGIN IMMEDIATE')
            # A record can name a later record of its list: each round loads the records whose dependency now exists.
            while items:
                failed = []
                for field, record in items:
                    before = db.total_changes
                    db.execute('SAVEPOINT one_record')
                    try:
                        self._write(field, record)
                    except RECORD_ERRORS as error:
                        db.execute('ROLLBACK TO one_record')
                        failed.append((field, record, error))
                        if own_connection(db):
                            db.row_errors = {}
                    else:
                        tally = loaded if db.total_changes > before else stored
                        tally[field] = tally.get(field, 0) + 1
                        accepted.append((field, record))
                        incomplete.extend(incomplete_lines(db, self._ident(field, record), record, source_id, file))
                    db.execute('RELEASE one_record')
                if len(failed) == len(items):
                    left.extend(failed)
                    break
                items = [(field, record) for field, record, _ in failed]
            meanings = [record['meaning_id'] for field, record in accepted if field == 'meanings']
            if meanings:
                retag_definitions(db, self.sources, meanings, self.order)
            changed_marks = self._mark(accepted, meanings)
            lines = self._lines(left, source_id, file)
        if error_log is not None and lines + incomplete:
            append_lines(error_log, lines + incomplete)
        dates = {name: rows for name in ('closed_statements', 'skipped_dates') if (rows := getattr(db, name, None))}
        return dict(loaded=loaded, stored=stored, refused=[x for x in lines if not x['waiting']],
                    waiting=[x for x in lines if x['waiting']], incomplete=incomplete, changed_marks=changed_marks, **dates,
                    **absent_kinds(db, accepted))

    def _lines(self, left, source_id, file):
        refused = {record[OWN_KEYS[field]] for field, record, _ in left if field in OWN_KEYS
                   and isinstance(record, dict) and isinstance(record.get(OWN_KEYS[field]), str)}
        lines = []
        for field, record, error in left:
            name, text = self._error_field(field, record, error) if field in RECORD_LISTS else (None, str(error))
            waiting = field in RECORD_LISTS and any(r[3] in refused for r in self._missing(field, record))
            lines.append(dict(time=utc_now(), source_id=source_id, file=None if file is None else str(file),
                              table=RECORD_LISTS.get(field, field), record_id=self._ident(field, record), field=name,
                              error=text, record=record, waiting=waiting, status='waiting' if waiting else 'refused'))
        return lines

    @staticmethod
    def _ident(field, record):
        if not isinstance(record, dict):
            return record[0] if field == 'namespaces' and isinstance(record, tuple) else None
        if field in OWN_KEYS:
            return record.get(OWN_KEYS[field])
        if field == 'facts':
            return ' '.join(map(str, record['triple'])) if isinstance(record.get('triple'), list) else None
        return ' '.join(str(record[k]) for k in ('meaning_id', 'document_id', 'edition_id', 'gap_key', 'passage_id',
                                                 'written_form', 'language', 'form_type') if record.get(k)) or None

    def _mark(self, accepted, meanings):
        """marks.apply for the accepted meanings. A record that can change the term of a case gives a full run."""
        db = self.db
        if not marks.has_tables(db):
            return 0
        for case, spec in marks.CASES.items():
            labels = {normalize(label) for label in spec['labels']}
            term = self.mark_terms[case]
            if spec['table'] != 'kb_meaning' or any(
                    field == 'entities' and record['entity_id'] in spec['default_terms']
                    or field == 'forms' and normalize(record['written_form']) in labels
                    or field == 'facts' and term is not None and term in record['triple'][::2]
                    for field, record in accepted):
                result = marks.apply(db)
                self.mark_terms = {name: value['term'] for name, value in result.items()}
                return sum(value['changed'] for value in result.values())
        changed, ids = 0, json.dumps(meanings)
        for case, spec in marks.CASES.items() if meanings else ():
            table, key, column, term = spec['table'], spec['key'], spec['column'], self.mark_terms[case]
            chosen = f'{key} IN (SELECT value FROM json_each(?))'
            changed += write(db, table, changes={column: None}, params=(ids,),
                             where=f"{chosen} AND {column} IS NOT NULL AND NOT ({spec['condition']})").rowcount
            changed += write(db, table, changes={column: term}, params=(ids, term),
                             where=f"{chosen} AND ({spec['condition']}) AND {column} IS NOT ?").rowcount
            wanted = set() if term is not None else {row[0] for row in db.execute(
                f"SELECT {key} FROM {table} WHERE {chosen} AND ({spec['condition']})", (ids,))}
            held = {row[0] for row in db.execute(
                'SELECT record_id FROM kb_vocabulary_gap WHERE case_id=? AND record_table=? '
                'AND record_id IN (SELECT value FROM json_each(?))', (case, table, ids))}
            write(db, 'kb_vocabulary_gap', rows=[(case, table, ident, spec['text']) for ident in sorted(wanted - held)])
            for ident in sorted(held - wanted):
                write(db, 'kb_vocabulary_gap', delete=True, where='case_id=? AND record_table=? AND record_id=?',
                      params=(case, table, ident))
            changed += len(wanted ^ held)
        return changed


@contextmanager
def logged_write(operation, path, inputs=(), replaces=False):
    """Leave one event before a write of the database file and one after it in the bound project (harness/incidents.py,
    logged_write). The block receives a dict for its counts, or None without a bound project. A folder without the
    programs of harness/ writes with a warning and leaves no event. The key undecided gets the
    count of the occurrences that this write added to src_occurrence_review: no record chose their meaning. replaces: the
    write replaces the complete content, so each row of the table is a row of this write."""
    if str(ROOT.parent) not in sys.path:
        sys.path.append(str(ROOT.parent))
    try:
        from harness import incidents
    except ImportError as error:
        incidents = None
        print(f'WARNING: the write {operation} leaves no event, because harness/incidents.py did not load: {error}',
              file=sys.stderr)
    if incidents is None:
        yield None
        return

    def undecided():
        try:
            with closing(open_db(path, 'read')) as db:
                return db.execute('SELECT count(*) FROM src_occurrence_review').fetchone()[0]
        except (OSError, ValueError, sqlite3.Error):
            return None         # no file before an init, or no table in a layer of an earlier version

    with incidents.logged_write(operation, path, inputs) as logged:
        before = undecided() if logged is not None and not replaces else 0
        yield logged
        if logged is not None and (after := undecided()) is not None:
            logged['undecided'] = after - (before or 0)


def result_counts(result):
    """The counts of written, refused and waiting records of the result of a write command. A command without them gives none."""
    rows = next((result[key] for key in ('inserted', 'loaded', 'removed', 'added') if key in result), None)
    found = {} if rows is None else dict(written=sum(rows.values()) if isinstance(rows, dict) else len(rows))
    return dict(found, **{key: result[key] for key in ('refused', 'waiting') if type(result.get(key)) is int},
                **({'refused': len(result['refused'])} if isinstance(result.get('refused'), list) else {}))


def append_lines(path, lines):
    """Append JSON lines to a log file with one write."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as log:
        log.write(''.join(json.dumps(line, ensure_ascii=False, default=str) + '\n' for line in lines))


def load_per_record(db, data, error_log, source_id=None, file=None, sources=None):
    """Command load --per-record (RecordLoader). Return the counts and the path of the error log."""
    with db:
        settle_present(db)
    result = RecordLoader(db, sources).load(data, error_log, source_id, file)
    return dict(loaded=result['loaded'], stored=result['stored'], refused=len(result['refused']),
                waiting=len(result['waiting']), incomplete=len({json.dumps(line['record'], sort_keys=True) for line in result['incomplete']}),
                error_log=str(error_log))


CORRECT_LITERAL_KEYS = {'fact_id', 'before', 'after', 'passage_id', 'reason', 'source_evidence'}


def _literal_correction_data(data):
    if not isinstance(data, dict):
        raise ValueError('correct-literal input must be a JSON object')
    missing = CORRECT_LITERAL_KEYS.difference(data)
    extra = set(data).difference(CORRECT_LITERAL_KEYS)
    if missing or extra:
        raise ValueError(f'correct-literal input fields: missing {sorted(missing)}, unexpected {sorted(extra)}')
    for key in sorted(CORRECT_LITERAL_KEYS):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f'correct-literal {key} must be nonempty text')
    if data['before'] == data['after']:
        raise ValueError('correct-literal before and after values must differ')
    return data


def correct_asserted_literal(db, record):
    """Correct one cited asserted literal in place, retaining its fact ID and full before-state history.

    When another passage also states the earlier value, that fact keeps its value and its ID (key kept_fact_id), and the
    support of the cited passage ends. The corrected value becomes a fact of its own with the cited passage."""
    record = _literal_correction_data(record)
    if own_connection(db) and db.write_mode is None:
        raise ValueError('correct-literal requires a writable database connection')
    if db.execute('PRAGMA query_only').fetchone()[0]:
        raise ValueError('correct-literal requires a writable database connection')
    as_of = question_date(db)
    if db.in_transaction and not getattr(db, 'whole', False):
        raise ValueError('correct-literal requires a connection without an open transaction')
    db.execute('BEGIN IMMEDIATE')
    try:
        result = _correct_asserted_literal_in_transaction(db, record, as_of)
    except BaseException:
        db.rollback()
        raise
    db.commit()
    return result


def _moved_literal(db, record, history, supports):
    """The ID of the fact with the corrected value, when an earlier run of this correction moved the passage to it."""
    try:
        event = json.loads(history[1]) if history and history[0] == 'kb_fact_correction' else None
    except (TypeError, json.JSONDecodeError):
        return None
    target = event.get('corrected_fact_id') if isinstance(event, dict) and event.get('correction') == record else None
    if target is None or supports.get(record['passage_id']) != 'withdrawn':
        return None
    held = any(s['passage_id'] == record['passage_id'] for s in reasoning.fact_supports(db, target))
    return target if held else None


def _support_literal(db, fact_id, terms, passage_id, dates):
    """Give the fact of a corrected literal the cited passage: a new fact, or one more support of a stored fact."""
    stored = db.execute('SELECT origin FROM kb_fact WHERE fact_id=?', (fact_id,)).fetchone()
    if stored is None:
        write(db, 'kb_fact', (fact_id, *terms, 'asserted', passage_id, None, *dates))
    elif stored[0] == 'derived':
        state_fact(db, fact_id, passage_id, *dates)
    else:
        add_support(db, fact_id, passage_id, *dates)


def _correct_asserted_literal_in_transaction(db, record, as_of):
    fact_columns = _columns(db, 'kb_fact')
    row = db.execute(f"SELECT {','.join(fact_columns)} FROM kb_fact WHERE fact_id=?", (record['fact_id'],)).fetchone()
    if row is None:
        raise ValueError(f"fact {record['fact_id']}: no such fact")
    before = dict(zip(fact_columns, row))
    history_id = identity('wd', 'kb_fact_correction', record['fact_id'], record['before'], record['after'],
                          record['passage_id'], record['reason'], record['source_evidence'])
    history = db.execute('SELECT table_name,record,reason FROM hist_record_withdrawal WHERE withdrawal_id=?',
                         (history_id,)).fetchone()
    result = dict(fact_id=record['fact_id'], passage_id=record['passage_id'], before=record['before'], after=record['after'],
                  correction_id=history_id, as_of=as_of)
    supports = {s['passage_id']: s['status'] for s in reasoning.fact_supports(db, record['fact_id'])}
    moved = _moved_literal(db, record, history, supports)
    if moved:
        kept = {'kept_fact_id': record['fact_id']} if 'active' in supports.values() else {}
        return dict(result, status='already_corrected', fact_id=moved, **kept)
    if not db.execute('SELECT 1 FROM current_fact WHERE fact_id=?', (record['fact_id'],)).fetchone():
        raise ValueError(f"fact {record['fact_id']}: fact is not current{f' at {as_of}' if as_of else ''}")
    if before['origin'] != 'asserted' or before['object_kind'] != 'literal':
        raise ValueError(f"fact {record['fact_id']}: correction requires a current asserted literal")
    if supports.get(record['passage_id']) != 'active':
        raise ValueError(f"fact {record['fact_id']}: passage_id differs from the fact's citation")
    if not db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?', (record['passage_id'],)).fetchone():
        raise ValueError(f"passage {record['passage_id']}: no source passage")

    if before['object'] == record['after']:
        if history is None or history[0] != 'kb_fact_correction' or history[2] != record['reason']:
            raise ValueError(f"fact {record['fact_id']}: current after-value has no matching correction history")
        try:
            payload = json.loads(history[1])
        except (TypeError, json.JSONDecodeError):
            raise ValueError(f"fact {record['fact_id']}: correction history is invalid") from None
        if not isinstance(payload, dict) or not isinstance(payload.get('fact_before'), dict):
            raise ValueError(f"fact {record['fact_id']}: correction history is invalid")
        fact_before = payload['fact_before']
        if payload.get('correction') != record or fact_before.get('fact_id') != record['fact_id'] \
                or fact_before.get('object') != record['before'] or fact_before.get('passage_id') != record['passage_id']:
            raise ValueError(f"fact {record['fact_id']}: correction history does not match the requested retry")
        for column in fact_columns:
            if column not in ('object', '_last_updated_at') and before[column] != fact_before.get(column):
                raise ValueError(f"fact {record['fact_id']}: current row differs from the correction history")
        return dict(result, status='already_corrected')
    if before['object'] != record['before']:
        raise ValueError(f"fact {record['fact_id']}: stale before-value; current value differs")
    if history is not None:
        raise ValueError(f"fact {record['fact_id']}: matching correction history exists but the before-value is current")

    columns = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language')
    target = tuple(record['after'] if key == 'object' else before[key] for key in columns)
    historical_ids = _literal_correction_index(db).get(target, set())
    target_id = reasoning.stored_fact_id(db, target)
    others = [p for p, status in supports.items() if status == 'active' and p != record['passage_id']]
    # An earlier correction of another source gave the corrected value its own fact.
    joins = target_id is not None and historical_ids == {target_id} and db.execute(
        "SELECT 1 FROM hist_record_withdrawal WHERE table_name='kb_fact_correction' AND "
        "json_extract(record,'$.corrected_fact_id')=?", (target_id,)).fetchone() is not None
    own = set() if others else {record['fact_id']}
    if len(historical_ids) > 1 or (historical_ids and historical_ids != own and not joins):
        raise ValueError(f"fact {record['fact_id']}: corrected typed literal conflicts with historical fact identity")

    dependent = db.execute("""WITH RECURSIVE dependent(fact_id) AS (
          SELECT fact_id FROM kb_fact_premise WHERE premise_fact_id=?
          UNION
          SELECT p.fact_id FROM dependent d CROSS JOIN kb_fact_premise p ON p.premise_fact_id=d.fact_id)
        SELECT 1 FROM kb_fact_trace WHERE fact_id=? UNION SELECT 1 FROM dependent LIMIT 1""",
                           (record['fact_id'], record['fact_id'])).fetchone()
    if dependent and not others:
        raise ValueError(f"fact {record['fact_id']}: derived facts depend on this assertion; correction cannot proceed")

    conflict = db.execute("""SELECT fact_id FROM kb_fact WHERE subject=? AND predicate=? AND object=?
          AND object_kind='literal' AND datatype IS ? AND language IS ? AND fact_id<>? LIMIT 1""",
                          (before['subject'], before['predicate'], record['after'], before['datatype'],
                           before['language'], record['fact_id'])).fetchone()
    if conflict and not others and not joins:
        raise ValueError(f"fact {record['fact_id']}: corrected typed literal conflicts with fact {conflict[0]}")

    event = {'fact_before': before, 'correction': record}
    if others or joins:
        event['corrected_fact_id'] = result['fact_id'] = target_id or reasoning.fact_id(*target)
        if others:
            result['kept_fact_id'] = record['fact_id']
    insert(db, 'hist_record_withdrawal', (history_id, 'kb_fact_correction',
          json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(',', ':')), record['reason'],
          date.today().isoformat()))
    if 'corrected_fact_id' in event:
        for held in reasoning.fact_supports(db, record['fact_id']):
            if held['passage_id'] == record['passage_id'] and held['status'] == 'active':
                _support_literal(db, result['fact_id'], target, record['passage_id'],
                                 (held['valid_from'], held['valid_until'], held['annotations']))
        end_support(db, record['fact_id'], record['passage_id'], min(as_of or present_day(), present_day()))
        return dict(result, status='corrected')
    cursor = write(db, 'kb_fact', changes={'object': record['after']},
                   where='fact_id=? AND object=? AND passage_id=? AND origin=\'asserted\' AND object_kind=\'literal\'',
                   params=(record['fact_id'], record['before'], record['passage_id']))
    if cursor.rowcount != 1:
        raise ValueError(f"fact {record['fact_id']}: correction did not update exactly one row")
    return dict(result, status='corrected')


def _withdraw_row(db, table, where, params, reason, today):
    columns = _columns(db, table)
    rows = db.execute(f'SELECT {",".join(columns)} FROM {table} WHERE {where}', params).fetchall()
    for row in rows:
        record = dict(zip(columns, row))
        if table == 'src_entity_occurrence' and _columns(db, 'src_occurrence_review'):
            _withdraw_row(db, 'src_occurrence_review', 'occurrence_id=?',
                          [record['occurrence_id']], reason, today)
        text = json.dumps(record, sort_keys=True, ensure_ascii=False)
        insert(db, 'hist_record_withdrawal', (identity('wd', table, text, today), table, text, reason, today))
    write(db, table, delete=True, where=where, params=params)
    return len(rows)


def withdraw(db, data):
    """Remove rows of curated tables, and keep each removed row in hist_record_withdrawal.

    data: reason (required), optional date (default today), and the lists
      forms: meaning_id, written_form, language, optional form_type; removes the attachment and the occurrences
             resolved through it; "all_occurrences": true removes every occurrence of the form;
      occurrences: occurrence_id, or passage_id, written_form, language, start_offset;
      decisions: written_form, language, optional document_id (the decision of one document);
                 the decision reviews of the decision leave with it;
      candidates: document_id (optional), term.
    A lexical form without attachment and without occurrence is removed. Meanings, entities, facts and rules
    are not removed: set their valid_until with `load`.
    """
    reason = data.get('reason')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('withdraw needs a reason')
    today = data.get('date') or date.today().isoformat()
    date.fromisoformat(today)
    create(db)
    removed, touched = {}, set()

    def count(table, n):
        removed[table] = removed.get(table, 0) + n
    with db:
        db.execute('BEGIN IMMEDIATE')
        for f in data.get('forms', []):
            fid = form_id(f['written_form'], f['language'])
            touched.add(fid)
            where, params = 'meaning_id=? AND form_id=?', [f['meaning_id'], fid]
            if f.get('form_type'):
                where, params = where + ' AND form_type=?', params + [f['form_type']]
            n = _withdraw_row(db, 'kb_meaning_form', where, params, reason, today)
            if not n:
                raise ValueError(f"no form attachment {f['meaning_id']} / {f['language']}")
            count('kb_meaning_form', n)
            if f.get('all_occurrences'):
                count('src_entity_occurrence', _withdraw_row(db, 'src_entity_occurrence', 'form_id=?', [fid], reason, today))
            elif not db.execute('SELECT 1 FROM kb_meaning_form WHERE meaning_id=? AND form_id=?', (f['meaning_id'], fid)).fetchone():
                count('src_entity_occurrence', _withdraw_row(db, 'src_entity_occurrence', 'form_id=? AND meaning_id=?',
                                                         [fid, f['meaning_id']], reason, today))
                # Preserve the old review and keep surviving candidates valid for export and replay.
                reviews = db.execute(
                    'SELECT occurrence_id,candidate_meaning_ids,reason FROM src_occurrence_review '
                    'JOIN src_entity_occurrence USING(occurrence_id) WHERE form_id=?', [fid]).fetchall()
                for oid, raw, prior_reason in reviews:
                    ids = json.loads(raw)
                    if f['meaning_id'] in ids:
                        _withdraw_row(db, 'src_occurrence_review', 'occurrence_id=?', [oid], reason, today)
                        ids.remove(f['meaning_id'])
                        _occurrence_review(db, dict(candidate_meaning_ids=ids, review_reason=prior_reason), oid, fid)
        for o in data.get('occurrences', []):
            if o.get('occurrence_id'):
                where, params = 'occurrence_id=?', [o['occurrence_id']]
            else:
                fid = form_id(o['written_form'], o['language'])
                touched.add(fid)
                where, params = 'passage_id=? AND form_id=? AND start_offset IS ?', [o['passage_id'], fid, o.get('start_offset')]
            count('src_entity_occurrence', _withdraw_row(db, 'src_entity_occurrence', where, params, reason, today))
        for d in data.get('decisions', []):
            where, params = ' AND '.join(f'{c}=?' for c in DECISION_KEY), list(decision_key(d))
            reviews = _withdraw_row(db, 'tmp_build_decision_review', where, params, reason, today)
            if reviews:
                count('tmp_build_decision_review', reviews)
            count('tmp_build_form_decision', _withdraw_row(db, 'tmp_build_form_decision', where, params, reason, today))
        for c in data.get('candidates', []):
            where, params = 'normalized=?', [normalize(c['term'])]
            if c.get('document_id'):
                where, params = where + ' AND document_id=?', params + [c['document_id']]
            count('tmp_build_term_candidate', _withdraw_row(db, 'tmp_build_term_candidate', where, params, reason, today))
        for fid in sorted(touched):
            if not any(db.execute(f'SELECT 1 FROM {t} WHERE form_id=?', (fid,)).fetchone()
                       for t in ('kb_meaning_form', 'src_entity_occurrence')):
                count('kb_lexical_form', _withdraw_row(db, 'kb_lexical_form', 'form_id=?', [fid], reason, today))
        if db.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('withdrawal breaks a foreign key')
    return dict(removed={k: v for k, v in removed.items() if v}, date=today)


def owl2rl_passages(db):
    """Passage IDs of the OWL 2 RL rule tables, created from the statement-layer records of owl2rl.source_seed()."""
    import owl2rl
    out = {}
    with db:
        for number in owl2rl.TABLES:
            row = db.execute('SELECT section_id,locator FROM source_statement JOIN document_section USING(section_id) '
                             'WHERE statement_id=?', (f'W3C-OWL2-RL-T{number}',)).fetchone()
            if row is None and number == 8:
                # Earlier seeds lack the table on datatype value spaces. No executable rule uses it.
                continue
            if row is None:
                raise ValueError(f'statement W3C-OWL2-RL-T{number} is missing; import owl2rl.source_seed() first')
            existing = db.execute('SELECT passage_id FROM src_source_passage WHERE statement_id=? ORDER BY passage_id',
                                  (f'W3C-OWL2-RL-T{number}',)).fetchone()
            if existing is None:
                existing = (f'psg:W3C-OWL2-RL-T{number}',)
                insert(db, 'src_source_passage', (existing[0], row[0], f'W3C-OWL2-RL-T{number}', 0, row[1], None, None))
            out[number] = existing[0]
    return out


def _owl2rl_changes(db, passages):
    """OWL 2 RL rule records of the code whose latest stored version differs or is missing."""
    import owl2rl
    out = []
    for record in owl2rl.records(passages):
        new = reasoning.rule_record(record)
        last = db.execute('SELECT version,condition,action,head_predicate,body_sql FROM kb_inference_rule WHERE rule_id=? '
                          'ORDER BY version DESC LIMIT 1', (new['rule_id'],)).fetchone()
        if last and list(last[1:]) == [new['condition'], new['action'], new.get('head_predicate'), new['body_sql']]:
            continue
        if last:
            record['version'] = last[0] + 1
        out.append(record)
    return out


def load_owl2rl(db, valid_from=None):
    """Load the OWL 2 RL rules of the code. A changed rule gets the next version. With valid_from, the new
    version starts at that date and the earlier version ends at that date."""
    create(db)
    passages = owl2rl_passages(db)
    added = []
    with db:
        for record in _owl2rl_changes(db, passages):
            if valid_from and record['version'] > 1:
                record['valid_from'] = valid_from
            load_rules(db, [record])
            added.append(f"{record['rule_id']} v{record['version']}")
    import owl2rl
    return dict(rules=len(owl2rl.RULES), added=added)


def owl2rl_stale(db):
    """IDs of the OWL 2 RL rules of the code that the database lacks or holds in an earlier form.

    Empty when the database holds no OWL 2 RL rule. A non-empty list means: run load-owl2rl, then reason."""
    if not db.execute("SELECT 1 FROM kb_inference_rule WHERE kind='owl2rl'").fetchone():
        return []
    import owl2rl
    passages = {number: 'psg:unused' for number in owl2rl.TABLES}
    return sorted(r['rule_id'] for r in _owl2rl_changes(db, passages))


REFLEXIVE = ('rdfs:subClassOf', 'owl:equivalentClass', 'rdfs:subPropertyOf', 'owl:equivalentProperty', 'owl:sameAs')


def lint_pattern(pattern):
    """Warnings for a KB pattern rule that matches the reflexive and bottom facts of OWL 2 RL.

    1. A triple (?a P ?b) with P in REFLEXIVE, ?a and ?b different variables, the inverse triple (?b P ?a) in the
       body (a cycle check), and no filter ?a <> ?b: rules scm-cls, scm-op, scm-dp and eq-sym make P reflexive,
       so ?a = ?b matches.
    2. A body with owl:disjointWith and a variable ?c as subject of rdfs:subClassOf with no filter ?c <> owl:Nothing:
       rule scm-cls makes owl:Nothing a subclass of every class.
    """
    body = pattern.get('body', [])
    differ = set()
    for left, op, right in pattern.get('filters', []):
        if op == '<>':
            differ |= {(left, right), (right, left)}
    var = reasoning._is_var
    out = []
    for t in body:
        s, p, o = t[:3]
        if p in REFLEXIVE and var(s) and var(o) and s != o and (s, o) not in differ:
            if any(tuple(u[:3]) == (o, p, s) for u in body):
                a, b = sorted((s, o))
                out.append(f'{a} {p} {b} and its inverse: add the filter {a} <> {b}')
    if any(t[1] == 'owl:disjointWith' for t in body):
        for t in body:
            s, p = t[0], t[1]
            if p == 'rdfs:subClassOf' and var(s) and (s, 'owl:Nothing') not in differ:
                out.append(f'{s} rdfs:subClassOf: add the filter {s} <> owl:Nothing')
    return sorted(set(out))


def rule_warnings(db, as_of=None):
    """Lint the latest active version of each KB pattern rule (see lint_pattern). Default as_of: the as-of date of
    the connection (use_as_of)."""
    as_of = as_of or question_date(db)
    ended = reasoning.valid_at(as_of, 'e.') if as_of else '1'
    rows = db.execute(f"""SELECT rule_id,version,body_pattern FROM kb_inference_rule r WHERE kind='kb' AND status='active'
        AND body_pattern IS NOT NULL AND EXISTS(SELECT 1 FROM (SELECT NULL AS valid_from,r.valid_until AS valid_until) e WHERE {ended})
        AND version=(SELECT max(version) FROM kb_inference_rule v WHERE v.rule_id=r.rule_id AND v.status='active')
        ORDER BY rule_id""").fetchall()
    out = []
    for rule_id, version, pattern in rows:
        for warning in lint_pattern(json.loads(pattern)):
            out.append([rule_id, version, warning])
    return out


def query(db, sql, params=()):
    reasoning.register(db)
    cursor_rows = reasoning.run_select(db, sql, params)
    return [list(r) for r in cursor_rows]


ID = re.compile(r'[A-Za-z][\w.-]*:[^\s\'"]+')


NUMBER_WORDS = {str(n): words for n, words in enumerate((
    (), ('one', 'first'), ('two', 'second'), ('three', 'third'), ('four', 'fourth'), ('five', 'fifth'), ('six', 'sixth'),
    ('seven', 'seventh'), ('eight', 'eighth'), ('nine', 'ninth'), ('ten', 'tenth'), ('eleven', 'eleventh'),
    ('twelve', 'twelfth')))}


def _in_question(text, question):
    """True when text occurs in the question (case folded, at a word start; a plural ending may follow). A number
    from 1 to 12 also matches its cardinal or ordinal word."""
    text = ' '.join(str(text).casefold().split())
    folded = ' '.join(question.casefold().split())
    if not text:
        return False
    if re.search(r'(?<!\w)' + re.escape(text), folded):
        return True
    return any(re.search(r'\b' + w + r'\b', folded) for w in NUMBER_WORDS.get(text, ()))


def schema_values():
    """Enumeration values of the CHECK constraints of ontology.sql (for example 'asserted', 'canonical'): query
    structure, never answer content."""
    script = (ROOT / 'ontology.sql').read_text()
    values = set()
    for group in re.findall(r"IN\s*\(((?:\s*'[^']*'\s*,?)+)\)", script):
        values |= set(re.findall(r"'([^']*)'", group))
    return values


def predicate_quotes(sql):
    """Quoted literals compared with a predicate column (predicate='p', predicate IN ('p','q')): the relation that
    the query follows."""
    out = set(re.findall(r"predicate\s*(?:=|<>)\s*'((?:[^']|'')*)'", sql, re.I))
    for group in re.findall(r"predicate\s+(?:NOT\s+)?IN\s*\(([^()]*)\)", sql, re.I):
        out |= set(re.findall(r"'((?:[^']|'')*)'", group))
    return out


def _labels(db, entity_id):
    return [r[0] for r in db.execute('SELECT DISTINCT label FROM entity_label WHERE entity_id=?', (entity_id,))]


def _question_term(db, value, question):
    """A quoted value is a question term when it occurs in the question, or when it is an entity ID and one of
    its labels occurs in the question."""
    if _in_question(value, question):
        return True
    return bool(ID.fullmatch(value)) and any(_in_question(label, question) for label in _labels(db, value))


TOKEN = re.compile(r"'(?:[^']|'')*'|\w+|[(),]|\S")


def output_constants(sql):
    """Quoted literals that are whole output columns of a SELECT list (for example SELECT 'source', ...): labels
    of the result rows, not values that the query looks up."""
    tokens = TOKEN.findall(sql)
    state, out = {0: None}, set()
    depth = 0
    for i, token in enumerate(tokens):
        upper = token.upper()
        if token == '(':
            depth += 1
            state[depth] = None
        elif token == ')':
            depth = max(depth - 1, 0)
        elif upper == 'SELECT':
            state[depth] = 'select'
        elif upper == 'FROM':
            state[depth] = None
        elif token.startswith("'") and state.get(depth) == 'select':
            before = tokens[i - 1].upper() if i else ''
            after = tokens[i + 1].upper() if i + 1 < len(tokens) else ''
            if before in ('SELECT', 'DISTINCT', ',') and after in (',', 'AS', 'FROM', ''):
                out.add(token[1:-1].replace("''", "'"))
    return out


def _literals(sql):
    """Quoted literals of the SQL text, and the LIKE or GLOB patterns among them."""
    quoted = [q.replace("''", "'") for q in re.findall(r"'((?:[^']|'')*)'", sql)]
    patterns = [q.replace("''", "'") for q in re.findall(r"(?:LIKE|GLOB)\s+'((?:[^']|'')*)'", sql, re.I)]
    patterns += [q for q in quoted if '%' in q]
    return quoted, sorted(set(patterns))


def _pattern_regex(pattern):
    """Regular expression of a LIKE pattern ('%', '_') or a GLOB pattern ('*', '?'), case-insensitive."""
    wild = {'%': '.*', '_': '.', '*': '.*', '?': '.'}
    return re.compile(''.join(wild.get(c, re.escape(c)) for c in pattern), re.I | re.S)


def _definition_texts(db, entity_id):
    """The value of each definition of each current meaning of the entity (view entity_definition). A view of an
    earlier layer without the column definitions gives its column definition."""
    try:
        return [d for d, in db.execute("SELECT json_extract(v.value,'$.\"@value\"') FROM entity_definition d,"
                                       'json_each(d.definitions) v WHERE d.entity_id=?', (entity_id,))]
    except sqlite3.OperationalError as error:
        if 'definitions' not in str(error):
            raise
        return [d for d, in db.execute('SELECT definition FROM entity_definition WHERE entity_id=?', (entity_id,))]


def named_answers(db, sql, expect, terms=(), question=None):
    """Answer content that the SQL text names. Each item is an expected identifier or value.

    1. An expected identifier quoted as a literal, or a lexical form of it quoted (case folded).
    2. An expected value that is no identifier (a number, a name, a definition) quoted as a literal.
    3. A quoted literal of 4 or more characters that is part of a label of an expected identifier (a label built
       by string concatenation).
    4. A LIKE or GLOB pattern that matches an expected identifier, one of its labels or definitions, or an expected
       value.
    A quoted literal that is a whole output column of a SELECT list and no identifier is a row label and stays
    allowed (output_constants). A literal compared with the predicate column names the relation that the query
    follows and stays allowed (predicate_quotes). Allowed quotes. With a question text: a literal that occurs in the question, an entity ID with a label in the
    question, and a declared term that passes the same test. A pattern is allowed only when each of its fixed
    parts occurs in the question. Without a question text: the declared terms, as plain literals only.
    """
    quoted, patterns = _literals(sql)
    constants = {c.casefold() for c in output_constants(sql) if not ID.fullmatch(c)}
    constants |= {q.casefold() for q in predicate_quotes(sql)}
    if question is not None:
        allowed = {q.casefold() for q in quoted if _question_term(db, q, question)}
        allowed |= {str(t).casefold() for t in terms if _question_term(db, str(t), question)}
        free_patterns = {q for q in patterns if all(_in_question(part, question)
                                                    for part in re.split(r'[%_*?]+', q) if part.strip())}
    else:
        allowed = {str(t).casefold() for t in terms if not re.search(r'[%*?]', str(t))}
        free_patterns = set()
    plain = {q.casefold() for q in quoted} - allowed - constants
    checked = [_pattern_regex(q) for q in patterns if q not in free_patterns]
    values = {v for row in expect for v in row if v is not None and not isinstance(v, bool)}
    out = set()
    for value in values:
        text = str(value)
        if ID.fullmatch(text) and text.split(':', 1)[0] not in BUILTIN:
            if text.casefold() in allowed:
                continue
            labels = [n for n in _labels(db, text) if n.casefold() not in allowed]
            names = [text] + labels
            definitions = _definition_texts(db, text)
            if any(n.casefold() in plain for n in names) \
                    or any(p.fullmatch(n) for p in checked for n in names + definitions) \
                    or any(len(q) >= 4 and re.search('[A-Za-z]', q) and q in n.casefold() and q != n.casefold()
                           for q in plain for n in labels):
                out.add(text)
        elif not ID.fullmatch(text):
            folded = text.casefold()
            if folded in allowed:
                continue
            if folded in plain or any(p.fullmatch(text) for p in checked):
                out.add(text)
    return sorted(out)


def unanchored_terms(db, sql, terms, question):
    """Quoted entity IDs, labels and stored literal values that do not come from the question: the query starts
    from a chosen record or value. Literals compared with the predicate column (the relation that the query
    follows), built-in vocabulary, enumeration values of the schema and output constants are query structure and
    stay allowed. Needs a question text."""
    quoted, _ = _literals(sql)
    structure = output_constants(sql) | predicate_quotes(sql) | schema_values()
    out = set()
    for q in quoted:
        if q in structure or (ID.fullmatch(q) and q.split(':', 1)[0] in BUILTIN) or _question_term(db, q, question):
            continue
        if db.execute("SELECT 1 FROM kb_fact WHERE object=? AND object_kind='literal'", (q,)).fetchone():
            out.add(q)
            continue
        if ID.fullmatch(q):
            if db.execute('SELECT 1 FROM kb_entity WHERE entity_id=?', (q,)).fetchone():
                out.add(q)
        elif db.execute('SELECT 1 FROM entity_label WHERE label=?', (q,)).fetchone():
            out.add(q)
    return sorted(out)


def competency(db, path):
    """Run the blocks of a competency-question SQL file.

    A block starts with '-- CQ: ID'. Optional lines: '-- question: TEXT' (the question in words), '-- expect: JSON'
    (the expected rows) and '-- terms: JSON' (terms of the question that the SQL may quote).
    Status of a block with an expectation: FAIL (rows differ), LOOKUP (rows equal the expectation, but the SQL
    names answer content, see named_answers, or starts from a record that the question does not name, see
    unanchored_terms), else PASS. A block without a question line gets a note: its quotes are checked against
    the declared terms only, and the start of the query is not checked.
    """
    blocks, current = [], None
    for line in Path(path).read_text().splitlines():
        head = re.match(r'--\s*CQ:\s*(\S+)', line)
        expect = re.match(r'--\s*expect:\s*(.+)', line)
        terms = re.match(r'--\s*terms:\s*(.+)', line)
        question = re.match(r'--\s*question:\s*(.+)', line)
        if head:
            current = dict(id=head.group(1), sql=[], expect=None, terms=[], question=None)
            blocks.append(current)
        elif expect and current is not None:
            current['expect'] = json.loads(expect.group(1))
        elif terms and current is not None:
            current['terms'] = json.loads(terms.group(1))
        elif question and current is not None:
            current['question'] = question.group(1).strip()
        elif current is not None:
            current['sql'].append(line)
    results = []
    for block in blocks:
        sql = '\n'.join(block['sql']).strip().rstrip(';')
        rows = query(db, sql)
        result = dict(id=block['id'], rows=rows)
        if block['expect'] is not None:
            named = named_answers(db, sql, block['expect'], block['terms'], block['question'])
            unanchored = unanchored_terms(db, sql, block['terms'], block['question']) if block['question'] else []
            if block['question'] is None:
                result['note'] = 'no question line: the start of the query is not checked'
            else:
                invalid = [t for t in block['terms'] if not _question_term(db, str(t), block['question'])
                           and not (ID.fullmatch(str(t)) and str(t).split(':', 1)[0] in BUILTIN)]
                if invalid:
                    result['terms_not_in_question'] = invalid
            if rows != block['expect']:
                result['status'] = 'FAIL'
            elif named or unanchored:
                result['status'] = 'LOOKUP'
                if named:
                    result['named_answers'] = named
                if unanchored:
                    result['unanchored'] = unanchored
            else:
                result['status'] = 'PASS'
        results.append(result)
    return results


def _temp_supports(db):
    """Give a database without src_fact_passage an empty temporary table of this name: the views of ontology.sql read it."""
    if not has_support_table(db) and not db.execute('SELECT 1 FROM temp.sqlite_schema WHERE name=?', (SUPPORT_TABLE,)).fetchone():
        sql = _table_sql((ROOT / 'ontology.sql').read_text(), SUPPORT_TABLE).replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE', 1)
        db.execute(re.sub(r' REFERENCES \w+', '', sql))


def _temp_view(db, name):
    """Create a view of ontology.sql as a temporary view on a layer that predates it, with the views it reads.
    False if it does not apply (a table or column of the view is missing)."""
    if db.execute('SELECT 1 FROM temp.sqlite_schema WHERE name=?', (name,)).fetchone():
        return True
    script = (ROOT / 'ontology.sql').read_text()
    start = script.find(f'CREATE VIEW IF NOT EXISTS {name} AS')
    if start < 0:
        return False
    _temp_supports(db)
    sql = script[start:script.index(';', start)].replace('CREATE VIEW IF NOT EXISTS', 'CREATE TEMP VIEW', 1)
    for _ in range(5):
        try:
            db.execute(sql)
            db.execute(f'SELECT 1 FROM temp.{name} LIMIT 0')
            return True
        except sqlite3.OperationalError as error:
            db.execute(f'DROP VIEW IF EXISTS temp.{name}')
            missing = re.match(r'no such table: (?:main\.)?(\w+)', str(error))
            if not missing or missing.group(1) == name or not _temp_view(db, missing.group(1)):
                return False
    return False


def _flat(sql):
    return ' '.join(sql.replace('CREATE VIEW IF NOT EXISTS', 'CREATE VIEW', 1).split())


def schema_views(db):
    """Read the views of ontology.sql on a database that stores other views (a layer before the last `init`).

    A stale view: a view of ontology.sql that the database stores with another text (for example a view with the
    clock date('now') in place of as_of_date()). A missing view: a view of ontology.sql that the database lacks.
    The function creates each stale view, each missing view and each view that reads one of them as a temporary view
    with the text of ontology.sql, in the order of the file. A query of the connection then reads the views of
    ontology.sql; a temporary view hides the stored view of the same name. The database file stays unchanged; `init`
    stores the views. A repeated call creates nothing.
    Result: None when the stored views equal ontology.sql. Else a report: stale, missing, temporary (the views that
    the connection reads from ontology.sql), not_applied (views whose tables or columns the database lacks; the
    connection reads the stored view, when one exists).
    """
    script = (ROOT / 'ontology.sql').read_text()
    views = [(m.group(1), script[m.start():script.index(';', m.start())]) for m in VIEW_NAME.finditer(script)]
    stored = dict(db.execute("SELECT name,sql FROM main.sqlite_schema WHERE type='view'"))
    stale = [n for n, sql in views if n in stored and _flat(stored[n]) != _flat(sql)]
    missing = [n for n, _ in views if n not in stored]
    if not stale and not missing:
        return None
    _temp_supports(db)
    replaced = set(stale) | set(missing)
    while True:
        readers = {n for n, sql in views if n not in replaced and any(
            re.search(rf'\b{r}\b', sql + ' ' + stored.get(n, '')) for r in replaced)}
        if not readers:
            break
        replaced |= readers
    temporary, not_applied = [], []
    for name, sql in views:
        if name not in replaced:
            continue
        if db.execute('SELECT 1 FROM temp.sqlite_schema WHERE name=?', (name,)).fetchone() is None:
            try:
                db.execute(sql.replace('CREATE VIEW IF NOT EXISTS', 'CREATE TEMP VIEW', 1))
                db.execute(f'SELECT 1 FROM temp.{name} LIMIT 0')
            except sqlite3.OperationalError:
                db.execute(f'DROP VIEW IF EXISTS temp.{name}')
                not_applied.append(name)
                continue
        temporary.append(name)
    return dict(stale=stale, missing=missing, temporary=temporary, not_applied=not_applied,
                note='the database stores views other than ontology.sql; the connection reads the views of '
                     'ontology.sql as temporary views; init stores them')


# Structure sets that list open work. They never change a status and never fail the gate.
OPEN_WORK = ('class_without_superclass', 'class_outside_upper', 'open_list', 'unread_list', 'unchecked_restriction', 'invalid_date', 'pinned_rule_without_record')


def _report(db, checks, done, open_):
    out = {}
    for name, sql in checks.items():
        source = re.search(r'FROM (\w+)', sql).group(1)
        if db.execute('SELECT 1 FROM sqlite_schema WHERE name=?', (source,)).fetchone() is None and not _temp_view(db, source):
            out[name] = dict(count=0, items=[], note='not applicable to the schema before the upgrade')
            continue
        rows = db.execute(sql, (reasoning.VIOLATION,) if '?' in sql else ()).fetchall()
        out[name] = dict(count=len(rows), items=[list(r) for r in rows])
    out['status'] = done if all(v['count'] == 0 for k, v in out.items() if k not in OPEN_WORK) else open_
    return out


def split_defects(result, prefix=''):
    """Move the records of each defect list of a check result out of the result.

    A defect list is a value with the key 'items'. Result: (counts, lists). counts: the check result without the
    key 'items' of each list; the count and the other keys stay. lists: list name to every record of the list. A
    list inside a nested result (key 'review' of structure) gets the name 'KEY.NAME'.
    """
    counts, lists = {}, {}
    for name, value in result.items():
        if isinstance(value, dict) and 'items' in value:
            lists[prefix + name] = value['items']
            counts[name] = {k: v for k, v in value.items() if k != 'items'}
        elif isinstance(value, dict) and any(isinstance(v, dict) and 'items' in v for v in value.values()):
            counts[name], inner = split_defects(value, f'{prefix}{name}.')
            lists.update(inner)
        else:
            counts[name] = value
    return counts, lists


def write_defects(result, path, check, as_of):
    """Write every record of each defect list of a check result to the JSON file path. Result: the counts of
    split_defects with the key defects_file (the path). A record with a date is no defect: the file holds the records of
    dated under its own key dated, beside lists."""
    counts, lists = split_defects(result)
    dated = {name: lists.pop(name) for name in ('dated',) if name in lists}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(paths.dumps(dict(check=check, as_of=as_of, lists=lists, **dated), indent=1, sort_keys=True,
                               ensure_ascii=False) + '\n')
    counts['defects_file'] = str(path)
    return counts


def _items(rows):
    return dict(count=len(rows), items=[list(r) for r in rows])


def closure(db, rules=()):
    """Closure check. Every list must be empty for a closed ontology.

    The check sees only recognized occurrences. `coverage` reports the sources and passages that recognition
    and summaries do not cover yet. The check reads the entities, meanings and facts that are current at the as-of
    date of the connection (use_as_of). On a database with views other than ontology.sql, the check reads the views
    of ontology.sql (schema_views) and the key 'schema_views' reports them; the key does not change the status.
    rules: the triage rules, in order (kb/triage.py read_rule_set: the rules of the KB folder, then the generic
    rules; default: no rule). A rule decision: a form decision with the key, the decision and the reason that the
    first matching rule gives (triage.decisions).
    triage_rule_unchecked: each rule with strings and without a valid sample (triage.unchecked): rule ID, sample
    size, sample terms and the count of strings of the rule.
    decision_without_review: each form decision with no tmp_build_decision_review row, other than a rule decision.
    shared_reason: each reason text that 20 or more form decisions other than rule decisions share, with the count
    of these decisions.
    ambiguous_occurrence: the occurrences that no agent read. review.occurrence_without_choice: the occurrences that an
    agent read and that keep no meaning, each with its stored reason (src_occurrence_review). This list changes no status.
    """
    question_date(db)
    views = schema_views(db)
    out = _report(db, {
        'unresolved_occurrence': 'SELECT occurrence_id,passage_id,form_id FROM unresolved_occurrence ORDER BY 1',
        'untriaged_candidate': 'SELECT document_id,normalized,method,occurrences,noise FROM untriaged_candidate '
                               'ORDER BY noise IS NOT NULL,occurrences DESC,1,2',
        'ambiguous_occurrence': 'SELECT occurrence_id,passage_id,form_id,meanings FROM ambiguous_occurrence ORDER BY 1',
        'entity_without_definition': 'SELECT entity_id FROM entity_without_definition ORDER BY 1',
        'marked_meaning': 'SELECT meaning_id,entity_id,definition_mark FROM marked_meaning ORDER BY 1',
        'meaning_without_label': 'SELECT meaning_id FROM meaning_without_label ORDER BY 1',
        'fact_unknown_term': 'SELECT fact_id,term FROM fact_unknown_term WHERE term<>? ORDER BY 1,2',
        'decision_without_review': 'SELECT document_id,normalized,language,written_form,decision,reason '
                                   'FROM decision_without_review ORDER BY 1,2,3,4',
    }, 'CLOSED', 'OPEN')
    if _columns(db, 'src_occurrence_review'):
        out['pending_context'] = _items([list(row) for row in db.execute(
            "SELECT occurrence_id,passage_id,candidate_meaning_ids,reason FROM src_entity_occurrence "
            "JOIN src_occurrence_review USING(occurrence_id) WHERE meaning_id IS NULL AND review_state='pending_context' ORDER BY 1")])
    if 'normalized' not in _columns(db, 'tmp_build_form_decision') or 'noise' not in _columns(db, 'tmp_build_term_candidate'):
        out['triage_rule_unchecked'] = dict(count=0, items=[], note='not applicable to the schema before the upgrade')
        out['shared_reason'] = dict(count=0, items=[], note='not applicable to the schema before the upgrade')
    else:
        given = {key + value[:2] for key, value in triage.decisions(db, rules).items()}
        out['triage_rule_unchecked'] = _items(triage.unchecked(db, rules))
        if 'note' not in out['decision_without_review']:
            out['decision_without_review'] = _items([r for r in out['decision_without_review']['items']
                                                     if tuple(r) not in given])
        shared = {}
        for row in db.execute('SELECT document_id,normalized,language,written_form,decision,reason FROM tmp_build_form_decision'):
            if row not in given:
                shared[row[5]] = shared.get(row[5], 0) + 1
        out['shared_reason'] = _items(sorted(([k, v] for k, v in shared.items() if v >= 20), key=lambda r: (-r[1], r[0])))
    reasons = dict(db.execute('SELECT occurrence_id,reason FROM src_occurrence_review')) if _columns(
        db, 'src_occurrence_review') else {}
    read = {key: reason for key, reason in reasons.items() if reason not in REVIEW_STATES}
    ambiguous = out['ambiguous_occurrence'].get('items', [])
    out['ambiguous_occurrence'].update(_items([row for row in ambiguous if row[0] not in read]))
    out['status'] = 'CLOSED' if all(v['count'] == 0 for k, v in out.items() if k != 'status') else 'OPEN'
    out['review'] = dict(occurrence_without_choice=_items([[*row, read[row[0]]] for row in ambiguous if row[0] in read]))
    if views:
        out['schema_views'] = views
    return out


def coverage(db):
    """Coverage check: documents with passages and no occurrence, cited passages without summary.

    The key document_shares holds the two shares of each document (document_shares). The shares do not change the
    status.
    """
    out = _report(db, {
        'document_without_recognition': 'SELECT document_id,passages FROM document_without_recognition ORDER BY 1',
        'document_without_term_run': 'SELECT document_id,passages FROM document_without_term_run ORDER BY 1',
        'cited_passage_without_summary': 'SELECT passage_id FROM cited_passage_without_summary ORDER BY 1',
        'document_without_extraction': 'SELECT document_id,edition_id,passages FROM document_without_extraction ORDER BY 1,2',
    }, 'COVERED', 'PARTIAL')
    out['document_shares'] = document_shares(db)
    return out


def read_definition_list(path):
    """Read a source definition list file: a JSON object with the key items, or a JSON list of items."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    items = data.get('items') if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError(f'{path}: no list of items (a JSON list, or an object with the key items)')
    return items


def definition_list_coverage(db, items):
    """Coverage check of a source definition list. A source definition list is the list of the terms that one source
    defines, for example the pitfall catalogue of a tool. Each item is an object with the key item_id (the identifier
    of the item in the source) and at least one of the keys entity_id, iri and term.

    The check reads the entities and meanings that are current at the as-of date of the connection (use_as_of): the
    views current_entity and current_meaning. An item has an entity when current_entity holds its entity_id or its
    iri. An item without entity_id and without iri has an entity when a current meaning holds a lexical form with the
    normalized string of its term. An entity with valid_until on or before the as-of date gives no entity to an item.
    Key without_entity: each item without an entity, as given. Status COVERED when the list is empty, else PARTIAL.
    """
    question_date(db)
    without = []
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or not item.get('item_id'):
            raise ValueError(f'item {number} of the definition list: no item_id')
        keys = [k for k in ('entity_id', 'iri', 'term') if item.get(k)]
        if not keys:
            raise ValueError(f"item {item['item_id']} of the definition list: no entity_id, iri or term")
        if item.get('entity_id') or item.get('iri'):
            found = db.execute('SELECT 1 FROM current_entity WHERE entity_id=? OR iri=?',
                               (item.get('entity_id'), item.get('iri'))).fetchone()
        else:
            found = db.execute('SELECT 1 FROM kb_meaning_form mf JOIN kb_lexical_form f ON f.form_id=mf.form_id '
                               'JOIN current_meaning m ON m.meaning_id=mf.meaning_id WHERE f.normalized=?',
                               (normalize(item['term']),)).fetchone()
        if found is None:
            without.append(item)
    return dict(items=len(items), without_entity=dict(count=len(without), items=without),
                status='COVERED' if not without else 'PARTIAL')


def _share(part, whole):
    return round(part / whole, 4) if part is not None and whole else None


def document_shares(db):
    """Two shares for each document and edition with passages (point 15).

    span_share: spans_with_passage / spans. spans: span_count of the verified extraction record of the edition (the
    record with the last verified_on; null without a verified record). spans_with_passage: the count of distinct
    span_sha256 values of the passages of the edition. Two spans with the same text have one digest and count once.
    passage_without_occurrence_share: passages_without_occurrence / passages. passages_without_occurrence: the
    passages of the edition with no src_entity_occurrence row.
    A share is null when its divisor is null or 0.
    """
    verified = 'span_count' in _columns(db, 'src_extraction_record') and 'verified_on' in _columns(db, 'src_extraction_record')
    out = []
    for document, edition, passages, without, mapped in db.execute("""SELECT e.document_id,e.edition_id,count(*),
            sum(NOT EXISTS(SELECT 1 FROM src_entity_occurrence o WHERE o.passage_id=p.passage_id)),count(DISTINCT p.span_sha256)
            FROM src_source_passage p JOIN document_section s USING(section_id) JOIN document_edition e USING(edition_id)
            GROUP BY e.document_id,e.edition_id ORDER BY 1,2""").fetchall():
        record = (db.execute('SELECT span_count,verified_on FROM src_extraction_record WHERE edition_id=? AND verified_on '
                             'IS NOT NULL ORDER BY verified_on DESC,tool,arguments LIMIT 1', (edition,)).fetchone()
                  if verified else None)
        spans, verified_on = record or (None, None)
        out.append(dict(document_id=document, edition_id=edition, verified_on=verified_on, spans=spans,
                        spans_with_passage=mapped, span_share=_share(mapped, spans), passages=passages,
                        passages_without_occurrence=without,
                        passage_without_occurrence_share=_share(without, passages)))
    return out


def _is_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def verify_extraction(db, path, fmt=None, edition=None, on=None, ingestion_run=None):
    """Compute text_sha256 and the span count of the extracted file path and set verified_on (point 15).

    text_sha256: SHA-256 of the file bytes, as passages.py inspect computes it. The command finds each extraction
    record whose text_sha256 equals the digest of the file; --edition limits the search to one edition. For each such
    record the command counts the spans of the file with the heading expression of the record (passages.spans; fmt:
    --format, else the file extension) and sets span_count and verified_on (on, else the date of today).
    The command stops with an error when no record holds the digest of the file. With an edition, the error names
    the digests of the records of that edition. The command also stops with an error, before any change, when the
    heading expression of a record with the digest is not a regular expression.
    The workflow script runs this command. A checker does not run it: the command writes to the knowledge base that
    the checker reads.
    """
    on = on or date.today().isoformat()
    if not isinstance(on, str) or not _is_date(on):
        raise ValueError(f'verified_on {on!r} is not a date YYYY-MM-DD')
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if ingestion_run is not None:
        from ingestion import output_discrepancies

        selected = db.execute("""SELECT edition_id,heading FROM src_ingestion_run WHERE run_id=?
                                  AND output_sha256=? AND (? IS NULL OR edition_id=?)""",
                              (ingestion_run, digest, edition, edition)).fetchone()
        if selected is None:
            raise ValueError('no matching ingestion run for the edition and output digest')
        owner, heading = selected
        used_format = passages.file_format(path, fmt)
        count = len(cut_spans(path, used_format, heading)[1])
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != digest:
            raise ValueError('extraction output changed while verifying')
        updated = db.execute("""UPDATE src_ingestion_run SET span_count=?,verified_on=?,verified_format=?
                                WHERE edition_id=? AND run_id=? AND output_sha256=?""",
                             (count, on, used_format, owner, ingestion_run, digest))
        if updated.rowcount != 1:
            raise ValueError('selected ingestion run changed during verification')
        conflicts = output_discrepancies(db, owner, ingestion_run)
        return dict(file=str(path), text_sha256=digest, edition_id=owner, run_id=ingestion_run,
                    span_count=count, verified_on=on, conflicting_runs=conflicts,
                    qualification='conflicting-outputs' if conflicts else 'verified-output')
    if not {'verified_on', 'span_count'} <= set(_columns(db, 'src_extraction_record')):
        raise ValueError('src_extraction_record has no column verified_on or span_count; run init first')
    where, args = ('edition_id=?', (edition,)) if edition else ('1', ())
    rows = db.execute(f'SELECT edition_id,tool,arguments,heading,text_sha256 FROM src_extraction_record WHERE {where} '
                      'ORDER BY 1,2,3', args).fetchall()
    matched = [r for r in rows if r[4] == digest]
    if not matched:
        if edition:
            raise ValueError(f'no extraction record of edition {edition} holds the text_sha256 {digest} of {path}; '
                             f'records of the edition: {[list(r[1:3]) + [r[4]] for r in rows]}')
        raise ValueError(f'no extraction record holds the text_sha256 {digest} of {path}')
    for edition_id, tool, arguments, heading, _ in matched:
        if heading:
            try:
                re.compile(heading)
            except re.error as error:
                raise ValueError(f'extraction record {edition_id} {tool} {arguments} holds the heading expression '
                                 f'{heading!r}, which is not a regular expression: {error}') from None
    out = []
    for edition_id, tool, arguments, heading, _ in matched:
        count = len(cut_spans(path, fmt, heading)[1])
        write(db, 'src_extraction_record', changes={'span_count': count, 'verified_on': on},
              where='edition_id=? AND tool=? AND arguments=? AND text_sha256=?',
              params=(edition_id, tool, arguments, digest))
        out.append(dict(edition_id=edition_id, tool=tool, arguments=arguments, heading=heading, span_count=count,
                        verified_on=on))
    return dict(file=str(path), text_sha256=digest, verified=out)


STOP_WORDS = frozenset("""a an and are as at be been but by can do does each for from has have if in into is it its may
must no not of on or should such than that the their then there these this those to was were which with""".split())
SINGULAR_EXCEPTIONS = ('ss', 'us', 'is', 'ics', 'ous')


def _singular(text):
    """Singular of the last word of an English form, or None when the last word has no plural ending."""
    head, _, last = text.rpartition(' ')
    if len(last) < 4 or not last.endswith('s') or last.endswith(SINGULAR_EXCEPTIONS):
        return None
    if last.endswith('ies'):
        stem = [last[:-3] + 'y']
    elif last.endswith(('ches', 'shes', 'xes', 'sses')):
        stem = [last[:-2], last[:-1]]
    else:
        stem = [last[:-1]]
    return [(head + ' ' + w).strip() for w in stem]


def review_lists(db):
    """Lists for a reading by the author. They do not change the structure status.

    plural_canonical_label: an English canonical form whose last word has a plural ending, and whose singular is a
      lexical form, a string with a form decision or a term candidate.
    phrase_form: a form of 2 or more words that starts or ends with a function word (for example 'kind of'). Pattern
      recognition then matches ordinary text; record such a form under --stop-forms of find.
    """
    known = {n for n, in db.execute('SELECT normalized FROM kb_lexical_form')}
    if 'normalized' in _columns(db, 'tmp_build_form_decision'):
        known |= {n for n, in db.execute('SELECT normalized FROM tmp_build_form_decision')}
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='tmp_build_term_candidate'").fetchone():
        known |= {n for n, in db.execute('SELECT normalized FROM tmp_build_term_candidate')}
    plural = []
    for entity, label in db.execute("""SELECT DISTINCT l.entity_id,f.normalized FROM entity_label l
            JOIN kb_lexical_form f ON f.written_form=l.label AND f.language=l.language
            WHERE l.form_type='canonical' AND l.language='en' ORDER BY 1"""):
        singular = _singular(label)
        if singular and any(w in known for w in singular):
            plural.append([entity, label])
    phrases = []
    for written, language in db.execute("SELECT written_form,language FROM kb_lexical_form WHERE language<>'zxx' AND written_form IS NOT NULL "
                                        'AND form_id IN (SELECT form_id FROM kb_meaning_form) ORDER BY 1'):
        words = normalize(written).split(' ')
        if len(words) >= 2 and (words[0] in STOP_WORDS or words[-1] in STOP_WORDS):
            phrases.append([written, language])
    return dict(plural_canonical_label=dict(count=len(plural), items=plural),
                phrase_form=dict(count=len(phrases), items=phrases))


def classes_outside(db, roots):
    """Classes whose asserted superclass chain reaches none of the roots (an upper-level class)."""
    marks = ','.join('?' for _ in roots)
    return [list(r) for r in db.execute(f"""WITH RECURSIVE up(class,super) AS (
          SELECT subject,object FROM current_fact WHERE origin='asserted' AND predicate='rdfs:subClassOf' AND object_kind='entity'
          UNION SELECT up.class,f.object FROM up CROSS JOIN current_fact f ON f.subject=up.super AND f.origin='asserted'
            AND f.predicate='rdfs:subClassOf' AND f.object_kind='entity')
        SELECT e.entity_id FROM current_entity e WHERE e.kind='class' AND e.entity_id NOT IN ({marks})
          AND NOT EXISTS(SELECT 1 FROM up WHERE up.class=e.entity_id AND up.super IN ({marks})) ORDER BY 1""",
                                        list(roots) * 2)]


def rule_dates(db):
    """The rules with a date that is no calendar date: rule ID, version, field and stored text."""
    return [dict(rule_id=rule_id, version=version, field=field, text=text) for rule_id, version, *dates in db.execute(
        "SELECT rule_id,version,valid_from,valid_until FROM kb_inference_rule WHERE status='active' ORDER BY 1,2")
        for field, text in zip(('valid_from', 'valid_until'), dates) if text is not None and reasoning.readable(text) is None]


def unrecorded_pins(db):
    """The rule pins of the resource layer (resource_rule) without a record in kb_inference_rule: [rule ID, version]."""
    if not db.execute("SELECT 1 FROM main.sqlite_schema WHERE name='resource_rule'").fetchone():
        return []
    return [list(row) for row in db.execute(
        """SELECT DISTINCT p.rule_id,p.rule_version FROM resource_rule p WHERE NOT EXISTS(SELECT 1 FROM kb_inference_rule r
           WHERE r.rule_id=p.rule_id AND r.version=p.rule_version) ORDER BY 1,2""")]


def structure(db, declarations=(), upper=()):
    """Structure check: hierarchy, relations, domains and ranges, property axioms, types from domain or range
    only, rule versions and filters, OWL 2 RL rules of the code, and active inconsistencies (kb:violates).

    declarations: further predicates that declare an entity and give no domain relation. View declaration_predicate
    holds the two fixed ones, rdf:type and rdfs:isDefinedBy, and reads no table. The caller takes the further ones
    from the key declaration of checks.json (or from --declaration for one run). No record of the knowledge base adds
    a declaration predicate: neither the kind annotation_property nor a fact 'P rdfs:subPropertyOf rdfs:isDefinedBy'.
    An entity with facts of the fixed and the further predicates only is unconnected.
    The set declaration_without_isdefinedby lists each of these predicates with no current fact
    'P rdfs:subPropertyOf rdfs:isDefinedBy'. The set changes the status.
    The set entity_with_two_names lists each entity whose current meanings hold two or more names: forms of the
    language zxx with a colon and different normalized strings. The set changes the status.
    upper: upper-level classes; each class must reach one of them through asserted rdfs:subClassOf facts.
    The output key 'review' holds lists for a reading (review_lists); they do not change the status.
    The check reads the entities and facts that are current at the as-of date of the connection (use_as_of). On a
    database with views other than ontology.sql, the check reads the views of ontology.sql (schema_views) and the key
    'schema_views' reports them; the key does not change the status.
    """
    question_date(db)
    views = schema_views(db)
    checks = {
        'class_without_superclass': 'SELECT entity_id FROM class_without_superclass ORDER BY 1',
        'entity_without_relation': 'SELECT entity_id,kind FROM entity_without_relation ORDER BY 1',
        'property_without_domain': 'SELECT entity_id FROM property_without_domain ORDER BY 1',
        'property_without_range': 'SELECT entity_id FROM property_without_range ORDER BY 1',
        'shared_canonical_label': 'SELECT domain_id,normalized,language,entity_ids FROM shared_canonical_label ORDER BY 1,2',
        'superseded_rule_open': 'SELECT rule_id,version FROM superseded_rule_open ORDER BY 1,2',
        'declaration_property_with_domain': 'SELECT entity_id,predicate FROM declaration_property_with_domain ORDER BY 1,2',
        'property_axiom_on_non_property': 'SELECT subject,predicate,object,term,kind FROM property_axiom_on_non_property '
                                          'ORDER BY 1,2,3',
        'entity_with_two_names': 'SELECT entity_id,names,written_forms FROM entity_with_two_names ORDER BY 1',
        'type_from_domain_only': 'SELECT entity_id,class,rule_id FROM type_from_domain_only ORDER BY 2,1',
        'violation': 'SELECT subject,object FROM current_fact WHERE predicate=? ORDER BY 1,2',
    }
    out = _report(db, checks, 'COMPLETE', 'INCOMPLETE')
    if upper:
        outside = classes_outside(db, upper)
        out['class_outside_upper'] = dict(count=len(outside), items=outside, upper=sorted(upper))
    if declarations:
        marks = ','.join('?' for _ in declarations)
        rows = db.execute(f"""SELECT e.entity_id,e.kind FROM current_entity e WHERE NOT EXISTS(SELECT 1 FROM current_fact f
            WHERE f.origin='asserted' AND f.predicate NOT IN (SELECT predicate FROM declaration_predicate)
            AND f.predicate NOT IN ({marks})
            AND (f.subject=e.entity_id OR (f.object=e.entity_id AND f.object_kind='entity'))) ORDER BY 1""",
                          list(declarations)).fetchall()
        out['entity_without_relation'] = dict(count=len(rows), items=[list(r) for r in rows],
                                              declarations=sorted(declarations))
        bare = [[p] for p in sorted(set(declarations)) if db.execute(
            "SELECT 1 FROM current_fact WHERE subject=? AND predicate='rdfs:subPropertyOf' AND object='rdfs:isDefinedBy' "
            "AND object_kind='entity'", (p,)).fetchone() is None]
        out['declaration_without_isdefinedby'] = dict(count=len(bare), items=bare, declarations=sorted(set(declarations)))
    warnings = rule_warnings(db)
    out['rule_filter_warning'] = dict(count=len(warnings), items=warnings)
    stale = owl2rl_stale(db)
    out['owl2rl_stale'] = dict(count=len(stale), items=[[r] for r in stale])
    active = reasoning.active_records(db, question_date(db))
    for name, rows in (('open_list', active['open_lists']), ('unread_list', active['unread_lists']),
                       ('unchecked_restriction', active['unchecked_restrictions']),
                       ('invalid_date', active['invalid_dates'] + rule_dates(db)), ('pinned_rule_without_record', unrecorded_pins(db))):
        out[name] = dict(count=len(rows), items=rows)
    circular = reasoning.ungrounded(db)
    out['ungrounded_proof'] = dict(count=len(circular), items=[[fid] for fid in circular])
    checks_only = {k: v for k, v in out.items() if k != 'status' and k not in OPEN_WORK}
    out['status'] = 'COMPLETE' if all(v['count'] == 0 for v in checks_only.values()) else 'INCOMPLETE'
    out['review'] = review_lists(db)
    out.update(undated_fields(db))
    if views:
        out['schema_views'] = views
    return out


def compare_editions(db, old, new):
    """Compare the passages of two editions and list the records that cite a removed or changed passage.

    Key of a passage: its locator; the n-th passage (n > 1, by ordinal) with the same locator gets the key
    'locator #n'. A passage pair with a digest on one side only or on no side is listed in 'no_digest'.
    """
    def passages(edition):
        out, seen = {}, {}
        for pid, loc, digest, statement in db.execute(
                'SELECT p.passage_id,p.locator,p.span_sha256,p.statement_id FROM src_source_passage p JOIN document_section s USING(section_id) '
                'WHERE s.edition_id=? ORDER BY p.locator,p.ordinal,p.passage_id', (edition,)):
            seen[loc] = seen.get(loc, 0) + 1
            out[loc if seen[loc] == 1 else f'{loc} #{seen[loc]}'] = (pid, digest, statement)
        return out
    a, b = passages(old), passages(new)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    common = set(a) & set(b)
    no_digest = sorted(loc for loc in common if a[loc][1] is None or b[loc][1] is None)
    changed = sorted(loc for loc in common if loc not in no_digest and a[loc][1] != b[loc][1])
    affected_ids = [a[loc][0] for loc in removed + changed]
    affected = {}
    for table, column in (('kb_meaning', 'meaning_id'), ('kb_meaning_form', 'meaning_id'), ('kb_fact', 'fact_id'),
                          ('kb_inference_rule', 'rule_id'), ('src_entity_occurrence', 'occurrence_id')):
        rows = []
        for pid in affected_ids:
            rows += [r[0] for r in db.execute(f'SELECT {column} FROM {table} WHERE passage_id=?', (pid,))]
            if table == 'kb_fact' and has_support_table(db):
                rows += [r[0] for r in db.execute(f'SELECT fact_id FROM {SUPPORT_TABLE} WHERE passage_id=?', (pid,))]
        affected[table] = sorted(set(rows))
    old_passages = {loc: dict(passage_id=a[loc][0], statement_id=a[loc][2]) for loc in removed + changed}
    unavailable = {}
    try:
        media = set()
        for source in old_passages.values():
            media.update(row[0] for row in db.execute(
                'SELECT media_reference_id FROM media_reference WHERE passage_id=? OR source_statement_id=?',
                (source['passage_id'],source['statement_id'])))
        affected['media_reference'] = sorted(media)
    except sqlite3.Error as error:
        unavailable['media_reference'] = str(error)
    return dict(old=old, new=new, old_passages=old_passages, unavailable=unavailable,
                added=added, removed=removed, changed=changed, no_digest=no_digest,
                unchanged=len(common) - len(changed) - len(no_digest), affected=affected)


# Record files
def _record(names, row, skip_null=True):
    return {k: v for k, v in zip(names, row) if not (skip_null and v is None)}


def _selected(db, sql, params=()):
    cursor = db.execute(sql, params)
    return [c[0] for c in cursor.description], cursor.fetchall()


def _table_records(db, sql, params=(), skip_null=True):
    names, data = _selected(db, sql, params)
    return [_record(names, r, skip_null) for r in data]


def _reasons(db, table):
    """The SQL text that adds the column check_errors to a selection, for a table that has it."""
    return '' if error_list(db, table) is None else f',{ERROR_COLUMN}'


def as_given(record, errors):
    """The record with each value that load could not read, so a load of the record gives the same row and the same reason."""
    for entry in entries_of(errors):
        if entry.get('column') and entry.get('value') is not None:
            record.update(entry['value'] if entry['column'] == 'body_sql' and isinstance(entry['value'], dict) else {entry['column']: entry['value']})
    return record


def meaning_records(db, rest, params=()):
    """The records of the list meanings. rest: the SQL text after FROM kb_meaning."""
    found = _table_records(db, "SELECT meaning_id,entity_id,domain_id,definition,definitions,examples,definition_kind,authority,"
                               "passage_id,reference_title,reference_uri,reference_edition,reference_locator,valid_from,valid_until"
                               f"{_reasons(db, 'kb_meaning')} FROM kb_meaning {rest}", params)
    for meaning in found:
        meaning['definitions'] = definition_values(meaning.get('definition', ''), meaning.get('definitions', '[]'))
        examples = json.loads(meaning.pop('examples', '[]'))
        if examples:
            meaning['examples'] = examples
        as_given(meaning, meaning.pop(ERROR_COLUMN, None))
    return found


def form_records(db, rest, params=()):
    """The records of the list forms. rest: the SQL text after the join of kb_meaning_form mf and kb_lexical_form f."""
    return _table_records(db, "SELECT mf.meaning_id,f.written_form,f.language,mf.form_type,mf.passage_id FROM kb_meaning_form mf "
                              f"JOIN kb_lexical_form f USING(form_id) {rest}", params)


def fact_records(db, rest='', params=()):
    """[(fact ID, records of the list facts)] of asserted facts, one record for each supporting passage and the passage of kb_fact
    first. rest: the SQL text after the condition on the origin."""
    names, data = _selected(db, "SELECT fact_id,subject,predicate,object,object_kind,datatype,language,passage_id,valid_from,valid_until,"
                                f"annotations FROM kb_fact WHERE origin='asserted' {rest}", params)
    if not data:
        return []
    one = ('', ()) if len(data) > 1 else (' WHERE fact_id=?', (data[0][0],))
    shared = {fid for fid, in db.execute(f'SELECT DISTINCT fact_id FROM {SUPPORT_TABLE}{one[0]}', one[1])} if has_support_table(db) else ()
    reasons = {(fid, passage): text for name in ('kb_fact', *((SUPPORT_TABLE,) if has_support_table(db) else ())) if _reasons(db, name)
               for fid, passage, text in db.execute(f'SELECT fact_id,passage_id,{ERROR_COLUMN} FROM {name}{one[0]}', one[1]) if text}
    found = []
    for fact_id, *row in data:
        record, records = _record(names[4:], row[3:]), []
        for support in reasoning.fact_supports(db, fact_id) if fact_id in shared else (record,):
            support = {**{k: v for k, v in record.items() if k not in reasoning.SUPPORT_COLUMNS},
                       **{k: v for k, v in support.items() if v is not None and (k, v) != ('status', 'active')}}
            if 'annotations' in support:
                support['annotations'] = json.loads(support['annotations'])
            records.append(as_given(dict(triple=list(row[:3]), **support), reasons.get((fact_id, support.get('passage_id')))))
        found.append((fact_id, records))
    return found


def rule_records(db, rest, params=()):
    """The records of the list rules. rest: the SQL text after FROM kb_inference_rule."""
    names, data = _selected(db, "SELECT rule_id,version,kind,stratum,priority,condition,action,head_predicate,body_pattern,body_sql,"
                                f"passage_id,status,valid_from,valid_until{_reasons(db, 'kb_inference_rule')} FROM kb_inference_rule {rest}", params)
    found = []
    for row in data:
        record = _record(names, row)
        pattern = record.pop('body_pattern', None)
        if pattern:
            record.pop('body_sql', None)
            record.update(json.loads(pattern))
        exceptions = _table_records(db, 'SELECT negated_predicate,description,passage_id FROM kb_rule_exception WHERE rule_id=? AND version=? '
                                        'ORDER BY position', (record['rule_id'], record['version']))
        if exceptions:
            record['exceptions'] = exceptions
        found.append(as_given(record, record.pop(ERROR_COLUMN, None)))
    return found


def export_records(db):
    """The curated records of the layer as two load files: records (every list of `load` except occurrences)
    and occurrences. A `load` of both files into a new layer gives the same curated rows. Derived facts, traces,
    reasoning runs, OWL 2 RL rules (`load-owl2rl`) and withdrawal rows are not exported. A fact gives one record for each
    supporting passage, the passage of kb_fact first; a withdrawn support has the key status. Rows are
    sorted by key, so two exports of one state are equal byte for byte.
    """
    def rows(sql, params=()):
        return _selected(db, sql, params)

    def table(sql, params=(), skip_null=True):
        return _table_records(db, sql, params, skip_null)
    require_json_columns(db)
    out = dict(namespaces=dict(db.execute(f"SELECT prefix,iri FROM kb_namespace WHERE prefix NOT IN "
                                          f"({','.join(repr(p) for p in NAMESPACES)}) ORDER BY prefix")))
    out['passages'] = table('SELECT passage_id,section_id,statement_id,ordinal,locator,summary,span_sha256 FROM src_source_passage '
                            "WHERE statement_id IS NULL OR passage_id<>'psg:'||statement_id ORDER BY passage_id")
    out['domains'] = table('SELECT domain_id,label,parent_domain_id,subject_id FROM kb_domain '
                           'WHERE subject_id IS NULL OR subject_id<>domain_id ORDER BY domain_id')
    out['entities'] = table("SELECT entity_id,iri,kind,status,replaced_by,valid_from,valid_until FROM kb_entity "
                            "WHERE entity_id NOT IN (SELECT 'kb:'||statement_id FROM source_statement) ORDER BY entity_id")
    out['meanings'] = meaning_records(db, "WHERE meaning_id NOT IN (SELECT 'mng:'||statement_id FROM source_statement) ORDER BY meaning_id")
    out['forms'] = form_records(db, "WHERE mf.meaning_id NOT IN (SELECT 'mng:'||statement_id FROM source_statement) ORDER BY 1,2,3,4")
    out['facts'] = [record for _, records in fact_records(db, 'ORDER BY subject,predicate,object,object_kind,datatype,language') for record in records]
    out['rules'] = rule_records(db, "WHERE kind='kb' ORDER BY rule_id,version")
    out['extractions'] = table(f'SELECT {",".join(_columns(db, "src_extraction_record"))} FROM src_extraction_record '
                               'ORDER BY edition_id,tool,arguments')
    if decision_key_is_old(db):
        raise ValueError('tmp_build_form_decision has the key form_id; run init first')
    out['decisions'] = [as_given(row, row.pop(ERROR_COLUMN, None)) for row in table(
        "SELECT written_form,language,NULLIF(document_id,'') AS document_id,decision,reason" + _reasons(db, 'tmp_build_form_decision') +
        ' FROM tmp_build_form_decision ORDER BY 1,2,tmp_build_form_decision.document_id')]
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='tmp_build_decision_review'").fetchone():
        out['decision_reviews'] = table("SELECT written_form,language,NULLIF(document_id,'') AS document_id,reviewer,"
                                        'reviewed_on FROM tmp_build_decision_review ORDER BY 1,2,document_id,reviewer')
    out['edition_watch'] = table(f'SELECT {",".join(_columns(db, "src_edition_watch"))} FROM src_edition_watch '
                                 'ORDER BY document_id')
    names, data = rows('SELECT document_id,normalized,language,method,occurrences,passage_id,noise FROM tmp_build_term_candidate '
                       'ORDER BY document_id,normalized,language')
    out['candidates'] = [dict(_record(['document_id', 'term', 'language', 'method', 'count', 'passage_id', 'noise'], r))
                         for r in data]
    occurrences = table('SELECT o.occurrence_id,o.passage_id,f.written_form,f.language,o.start_offset,o.end_offset,o.method,'
                        'o.meaning_id FROM src_entity_occurrence o JOIN kb_lexical_form f USING(form_id) ORDER BY o.occurrence_id')
    if _columns(db, 'src_occurrence_review'):
        reviews = {k: given for k, *given in db.execute('SELECT occurrence_id,candidate_meaning_ids,reason' +
                                                        (_reasons(db, 'src_occurrence_review') or ',NULL') + ' FROM src_occurrence_review')}
        for row in occurrences:
            if row['occurrence_id'] in reviews:
                ids, reason, errors = reviews[row['occurrence_id']]
                review = as_given(dict(candidate_meaning_ids=json.loads(ids or '[]'), reason=reason), errors)
                row.update(candidate_meaning_ids=review['candidate_meaning_ids'], review_reason=review['reason'])
    for name, field in (('src_edition_evidence', 'edition_evidence'), ('src_review_gap', 'review_gaps')):
        if _columns(db, name):
            out[field] = table(f'SELECT {",".join(_columns(db, name))} FROM {name} ORDER BY 1,2,3')
    return {k: v for k, v in out.items() if v}, dict(occurrences=occurrences)


def counts_report(db):
    """Row counts of the ontology tables, with asserted and derived facts apart, for a rebuild comparison."""
    out = counts(db)
    for origin in ('asserted', 'derived'):
        out['fact_' + origin] = db.execute('SELECT count(*) FROM kb_fact WHERE origin=?', (origin,)).fetchone()[0]
    return out


# Turtle export
def _iri(term, prefixes):
    if term.startswith('http://') or term.startswith('https://') or term.startswith('urn:'):
        return '<' + term + '>'
    prefix, _, local = term.partition(':')
    if prefix in prefixes and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', local or '_') and not local.endswith('.'):
        return term
    if prefix in prefixes:
        return '<' + prefixes[prefix] + re.sub(r'[^A-Za-z0-9_.~:/#-]', lambda m: '%%%02X' % ord(m.group()), local) + '>'
    return '<' + NAMESPACES['kb'] + re.sub(r'[^A-Za-z0-9_.~-]', lambda m: '%%%02X' % ord(m.group()), term) + '>'


def _lit(text, datatype=None, language=None, prefixes=None):
    escaped = text.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r')
    if language:
        return f'"{escaped}"@{language}'
    if datatype:
        return f'"{escaped}"^^{_iri(datatype, prefixes)}'
    return f'"{escaped}"'


def _shacl_source_types(db, expand):
    """Return named SHACL subjects with explicit RDF vocabulary types."""
    from fact_attestations import RDF

    return {
        (expand(subject), expand(obj))
        for subject, predicate, obj in db.execute("""
            SELECT f.subject,f.predicate,f.object FROM kb_fact f
            JOIN src_source_passage p USING(passage_id)
            JOIN document_section s USING(section_id)
            JOIN document_edition e USING(edition_id)
            JOIN source_document d USING(document_id)
            WHERE f.origin='asserted' AND f.object_kind='entity'
              AND f.datatype IS NULL AND f.language IS NULL
              AND e.edition_id='ed:OC-S016-shacl' AND d.issuer='W3C'
              AND p.locator GLOB 'OC-S016-shacl.ttl:[0-9]*'
        """)
        if expand(predicate) == RDF+'type' and (expand(subject) or '').startswith('http://www.w3.org/ns/shacl#')
    }


def export_turtle(db, include_derived=False, left_out=None):
    """Turtle text of the entities, labels, definitions and facts.

    An entity with an IRI is exported under that IRI in every triple. Labels follow SKOS: per entity and
    language, one skos:prefLabel (the first canonical spelling in code-point order), the other forms as
    skos:altLabel (misspellings as skos:hiddenLabel), and no form in two label properties. An entity with one
    meaning gets skos:definition and skos:example. An entity with several meanings gets one kb:hasMeaning node per
    meaning, with skos:definition, skos:example and kb:inDomain. The definitions and the examples come from the JSON
    columns of kb_meaning (definition_values), one literal per value, with its language tag; the tag 'und' gives a
    literal without a tag. A meaning without definition gets the definition "". An entity without a kind gets no type.
    A triple with an absent term, label or word of a list stays out. The list left_out gets one row for each: the table and
    the ID of the record, and the absent part.
    """
    from fact_attestations import OCCURRENCE_PREFIX, RDF, iris as expand_iris

    require_json_columns(db)
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    lines = [f'@prefix {p}: <{i}> .' for p, i in sorted(prefixes.items())]
    iris = dict(db.execute('SELECT entity_id,iri FROM kb_entity WHERE iri IS NOT NULL'))

    def node(term):
        return _iri(iris.get(term, term), prefixes)
    triples = []

    def absent(table, record, part):
        if left_out is not None:
            left_out.append(dict(table=table, record=record, absent=part))
    expand = expand_iris(db)
    shacl_types = _shacl_source_types(db, expand)
    generic_properties = {iri for iri, kind in shacl_types if kind == RDF+'Property'}
    shacl_instances = {iri for iri, kind in shacl_types if kind in
                       ('http://www.w3.org/ns/shacl#Parameter','http://www.w3.org/ns/shacl#NodeKind')}
    for entity, kind in db.execute('SELECT entity_id,kind FROM kb_entity ORDER BY entity_id'):
        # SHACL uses RDF properties without imposing an OWL property kind.
        # Explicit OWL declarations, when present, are exported by the fact loop.
        if kind in ('object_property', 'datatype_property', 'annotation_property') and expand(entity) in generic_properties:
            continue
        if kind is None or kind == 'individual' and expand(entity) in shacl_instances:
            continue
        if kind not in KIND_CLASS:
            absent('kb_entity', entity, f'a class for the kind {kind}')
            continue
        triples.append((node(entity), 'rdf:type', _iri(KIND_CLASS[kind], prefixes)))
    labels = {}
    for entity, label, language, form_type in db.execute(
            'SELECT entity_id,label,language,form_type FROM entity_label'):
        if entity is None or label is None:
            absent('entity_label', entity or label, 'label' if label is None else 'entity')
            continue
        slot = labels.setdefault((entity, language), dict(canonical=[], alt=[], hidden=[]))
        if form_type == 'canonical':
            slot['canonical'].append(label)
        elif form_type == 'misspelling':
            slot['hidden'].append(label)
        else:
            slot['alt'].append(label)
    for (entity, language), slot in labels.items():
        used = set()
        canonical = sorted(set(slot['canonical']))
        for predicate, values in (('skos:prefLabel', canonical[:1]), ('skos:altLabel', canonical[1:] + slot['alt']),
                                  ('skos:hiddenLabel', slot['hidden'])):
            for label in values:
                if label not in used:
                    used.add(label)
                    triples.append((node(entity), predicate, _lit(label, language=language)))
    meanings = {}
    for entity, meaning, domain, definition, definitions, examples in db.execute(
            'SELECT entity_id,meaning_id,domain_id,definition,definitions,examples FROM kb_meaning ORDER BY meaning_id'):
        if entity is None:
            absent('kb_meaning', meaning, 'entity')
            continue
        meanings.setdefault(entity, []).append((meaning, domain, definition_values(definition, definitions), examples))

    def values(subject, definitions, examples):
        for predicate, items in (('skos:definition', definitions or [{'@value': '', '@language': UNDETERMINED}]),
                                 ('skos:example', json.loads(examples))):
            for item in items:
                language = None if item['@language'] == UNDETERMINED else item['@language']
                triples.append((subject, predicate, _lit(item['@value'], language=language)))
    for entity, items in meanings.items():
        if len(items) == 1:
            values(node(entity), *items[0][2:])
            continue
        for meaning, domain, definitions, examples in items:
            triples.append((node(entity), _iri('kb:hasMeaning', prefixes), _iri(meaning, prefixes)))
            values(_iri(meaning, prefixes), definitions, examples)
            if domain is None:
                absent('kb_meaning', meaning, 'domain')
            else:
                triples.append((_iri(meaning, prefixes), _iri('kb:inDomain', prefixes), _iri('kb:domain-' + domain, prefixes)))
    origins = "('asserted','derived')" if include_derived else "('asserted')"
    for fact, s, p, o, kind, datatype, language in db.execute(
            f'SELECT fact_id,subject,predicate,object,object_kind,datatype,language FROM kb_fact WHERE origin IN {origins} '
            'AND predicate IS NOT ? ORDER BY subject,predicate,object', (reasoning.VIOLATION,)):
        if None in (s, p, o, kind):
            absent('kb_fact', fact, ', '.join(name for name, term in zip(('subject', 'predicate', 'object', 'object_kind'), (s, p, o, kind)) if term is None))
            continue
        terms = (s, p, o) if kind == 'entity' else (s, p)
        if any(term.startswith(OCCURRENCE_PREFIX) for term in terms):
            continue
        obj = node(o) if kind == 'entity' else _lit(o, datatype, language, prefixes)
        triples.append((node(s), node(p), obj))
    lines += [f'{s} {p} {o} .' for s, p, o in sorted(set(triples))]
    return '\n'.join(lines) + '\n'


def check_owl(path):
    """OWL 2 RL closure of a Turtle file with owlrl. Returns the inconsistency messages."""
    try:
        import owlrl
        import rdflib
    except ImportError as error:
        raise ValueError('owlrl is not installed; pyproject.toml declares it: run uv sync') from error
    graph = rdflib.Graph()
    graph.parse(str(path), format='turtle')
    asserted = len(graph)
    owlrl.DeductiveClosure(owlrl.OWLRL_Semantics).expand(graph)
    errors = sorted(str(m) for m in graph.objects(None, rdflib.URIRef('http://www.daml.org/2002/03/agents/agent-ont#error')))
    return dict(asserted=asserted, closure=len(graph), consistent=not errors, errors=errors)


# Tables that later layer versions added. They enter the digest only when they hold rows,
# so a layer of an earlier version without these rows keeps its digest.
LATER_TABLES = ('tmp_build_form_decision', 'tmp_build_term_candidate', 'hist_record_withdrawal', 'src_extraction_record', 'tmp_build_decision_review',
                'kb_vocabulary_gap')
LATER_TABLES += ('src_occurrence_review', 'src_edition_evidence', 'src_review_gap', 'src_document_item', 'src_passage_link')
LATER_TABLES += (SUPPORT_TABLE,)


def rows_digest(db):
    state = hashlib.sha256()
    for table in ONTOLOGY_TABLES:
        if table in LATER_TABLES and not (db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone()
                                          and db.execute(f'SELECT 1 FROM {table}').fetchone()):
            continue
        # The digest covers the content columns: the row time columns and an empty ERROR_COLUMN stay out.
        cols = digest_columns(db, table)
        state.update(canonical(table) + b'\n')
        for row in db.execute(f'SELECT {",".join(cols)} FROM {table} ORDER BY ' + ','.join(cols)):
            state.update(canonical(list(row)) + b'\n')
    return state.hexdigest()


def table_digests(db):
    """SHA-256 of the rows of each table of rows_digest: table name to digest. A table of LATER_TABLES without
    rows gives no entry, as in rows_digest."""
    out = {}
    for table in ONTOLOGY_TABLES:
        if table in LATER_TABLES and not (db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone()
                                          and db.execute(f'SELECT 1 FROM {table}').fetchone()):
            continue
        state = hashlib.sha256()
        cols = digest_columns(db, table)
        for row in db.execute(f'SELECT {",".join(cols)} FROM {table} ORDER BY ' + ','.join(cols)):
            state.update(canonical(list(row)) + b'\n')
        out[table] = state.hexdigest()
    return out


# Structure sets of each section of gate. The source sets read asserted facts. The derived sets read derived facts
# or rule records.
SOURCE_STRUCTURE = ('entity_without_relation', 'property_without_domain',
                    'property_without_range', 'shared_canonical_label', 'declaration_property_with_domain',
                    'property_axiom_on_non_property', 'entity_with_two_names',
                    'declaration_without_isdefinedby')
DERIVED_STRUCTURE = ('type_from_domain_only', 'violation', 'superseded_rule_open', 'rule_filter_warning',
                     'owl2rl_stale', 'ungrounded_proof')
GATE_ERRORS = (OSError, ValueError, KeyError, TypeError, sqlite3.Error, re.error)
CQ_LEVEL = re.compile(r'^\|\s*(\w[\w.:-]*)\s*\|\s*(L\d)\s*\|', re.M)


def checks_path(checks_file, value):
    """A path of checks.json: an absolute path stays; a relative path starts at the repository root (the folder
    above kb/)."""
    if not isinstance(value, str) or not value:
        raise ValueError(f'{checks_file}: a path of checks.json is not a text')
    path = Path(value)
    return path if path.is_absolute() else ROOT.parent / path


def _checks_key(checks_file, checks, name):
    if name not in checks:
        raise ValueError(f'{checks_file}: no key {name}')
    if not isinstance(checks[name], dict):
        raise ValueError(f'{checks_file}: key {name} is not a JSON object')
    return checks[name]


def structure_sets(result, names):
    """The sets names of a structure result, and the status COMPLETE when each set is empty, else INCOMPLETE. A set
    that the result lacks gets count null and a note; it does not change the status."""
    out = {}
    for name in names:
        out[name] = result.get(name, dict(count=None, items=[], note='structure gave no such set: the key upper or '
                                                                    'declaration of checks.json is empty'))
    out['status'] = 'COMPLETE' if all(not v['count'] for v in out.values()) else 'INCOMPLETE'
    if 'schema_views' in result:
        out['schema_views'] = result['schema_views']
    return out


def cq_levels(path):
    """Level of each competency question of a questions file: question ID to L1 or L2, from each table row
    '| ID | LEVEL |'. An ID starts with a letter, a digit or _, and holds these characters, '.', ':' and '-'."""
    return dict(CQ_LEVEL.findall(Path(path).read_text()))


def cq_without_level(path):
    """The question IDs of a questions file whose row gives no level of the form of cq_levels. A table holds questions when
    the second column has the title Level or when one of its rows gives a level."""
    found = set()
    for table in re.findall(r'(?:^\|.*(?:\n|\Z))+', Path(path).read_text(), re.M):
        rows = [[cell.strip() for cell in line.split('|')[1:3]] for line in table.splitlines()]
        header = len(rows) > 1 and not rows[1][0].strip(':-')
        if header and rows[0][-1].casefold() == 'level' or CQ_LEVEL.search(table):
            found |= {row[0] for row in rows[header:] if re.fullmatch(r'\w[\w.:-]*', row[0]) and not re.fullmatch(r'L\d', row[-1])}
    return found - cq_levels(path).keys()


def cq_expect_entries(path):
    """The entries of an expectation file (a JSON list) with the key id: question ID to the entry."""
    entries = json.loads(Path(path).read_text())
    if not isinstance(entries, list):
        raise ValueError(f'{path}: the expectation file is no JSON list')
    return {entry['id']: entry for entry in entries if isinstance(entry, dict) and entry.get('id')}


def cq_expect_levels(path):
    """Level of each competency question of an expectation file (cq_expect_entries, key level): question ID to L1 or L2.
    An entry without the key level gives no level."""
    return {ident: entry['level'] for ident, entry in cq_expect_entries(path).items() if entry.get('level') in ('L1', 'L2')}


def gate_oops(db, checks):
    """oops for the gate: each check of kind oops of the checks (the pitfalls of the OOPS! catalogue that an SQL
    query detects). Result: for each pitfall ID, the rows of its query (count, items), its title and the check ID;
    status PASS when each query returns no row, else FAIL, and UNDETERMINED with a reason when the checks hold no check of
    kind oops; not_detectable: the pitfall IDs of the key oops_not_detectable. A check with the key information true states
    a correct state of a source, or repeats a set of structure: its rows stand in review and change no status."""
    out, information = {}, {}
    for check in checks.get('checks', []):
        if check.get('kind') != 'oops':
            continue
        place = information if check.get('information') else out
        place[check['pitfall']] = dict(_items(db.execute(check['sql']).fetchall()), check=check['id'],
                                       title=check.get('title'))
    if out or information:
        out['status'] = 'PASS' if all(not value['count'] for value in out.values()) else 'FAIL'
        out['review'] = information
    else:
        out.update(status='UNDETERMINED', reason='The checks hold no check of kind oops, so no pitfall check ran.')
    out['not_detectable'] = list(checks.get('oops_not_detectable', []))
    return out


def sql_groups(checks):
    """The sorted distinct values of the key group of the checks of kind sql."""
    return sorted({check['group'] for check in checks.get('checks', [])
                   if check.get('kind') == 'sql' and check.get('group')})


def gate_sql(db, checks, group):
    """Checks of kind sql of one group: each entry of checks['checks'] with the kind sql and the key group equal to
    group. Result: for the key set of each entry, the rows of its query (count, items; the item key of a row is its
    first cell), the check ID and the title; status COMPLETE when each query returns no row, else INCOMPLETE.
    ValueError when the checks hold no entry of kind sql with the group."""
    entries = [check for check in checks.get('checks', []) if check.get('kind') == 'sql' and check.get('group') == group]
    if not entries:
        raise ValueError(f'the checks hold no check of kind sql with the group {group!r}')
    out = {}
    for check in entries:
        out[check['set']] = dict(_items(db.execute(check['sql']).fetchall()), check=check['id'],
                                 title=check.get('title'))
    out['status'] = 'COMPLETE' if all(not value['count'] for value in out.values()) else 'INCOMPLETE'
    return out


def gate_cq(db, checks_file, keys, level, inputs):
    """cq for the gate: the blocks of the SQL file of the parameter --cq-file whose question has the level, by the
    questions file of the key cq.questions, and by the key level of the expectation file of the parameter --cq-expect
    (cq_expect_levels; a level of the expectation file replaces the level of the questions file). Status PASS when each block of
    the level has the status PASS, UNDETERMINED when the SQL file holds no block of the level, else FAIL. A block without an
    expectation counts as status NONE.
    no_level: each block without a level, with its status. without_block: each question of the level, or without a level
    (cq_without_level), that has no block. accepted_absence: each question without a block whose entry of the expectation
    file gives a reason in the key accepted_absence, with the reason. information is INCOMPLETE when no_level or without_block holds a row, and
    reason then names each of them. The parameter --cq-expect names the expectation file; cq of
    this code reads the expectations from the '-- expect:' lines of the SQL file, and gate reports the path only."""
    if not inputs.get('cq_file'):
        raise ValueError('no competency question file: give --cq-file')
    if 'questions' not in keys:
        raise ValueError(f'{checks_file}: no key cq.questions')
    sql_file, questions = Path(inputs['cq_file']), checks_path(checks_file, keys['questions'])
    levels, entries = cq_levels(questions), {}
    if inputs.get('cq_expect') is not None:
        entries = cq_expect_entries(inputs['cq_expect'])
        levels.update(cq_expect_levels(inputs['cq_expect']))
    by_status, not_passed, no_level, blocks, seen = {}, [], [], 0, set()
    for result in competency(db, sql_file):
        status = result.get('status', 'NONE')
        seen.add(result['id'])
        if result['id'] not in levels:
            no_level.append([result['id'], status])
            continue
        if levels[result['id']] != level:
            continue
        blocks += 1
        by_status[status] = by_status.get(status, 0) + 1
        if status != 'PASS':
            not_passed.append([result['id'], status])
    unread = sorted(q for q in levels.keys() | entries.keys() | cq_without_level(questions)
                    if q not in seen and levels.get(q, level) == level)
    absence = [[q, entries[q]['accepted_absence']] for q in unread if entries.get(q, {}).get('accepted_absence')]
    without_block = [[q] for q in unread if not entries.get(q, {}).get('accepted_absence')]
    out = dict(status='FAIL' if not_passed else 'PASS' if blocks else 'UNDETERMINED', level=level, blocks=blocks,
               by_status=by_status, not_passed=dict(count=len(not_passed), items=not_passed),
               no_level=dict(count=len(no_level), items=no_level),
               without_block=dict(count=len(without_block), items=without_block),
               accepted_absence=dict(count=len(absence), items=absence), file=str(sql_file), questions=str(questions),
               expect=None)
    reasons = [] if blocks else [f'The SQL file holds no block of the level {level}, so no question of this level was checked.']
    if no_level or without_block:
        out['information'] = 'INCOMPLETE'
        for text, rows in (('Blocks without a level', no_level), ('Questions without a block', without_block)):
            if rows:
                reasons.append(f"{text} ({len(rows)}): {', '.join(row[0] for row in rows)}.")
        reasons.append('The status does not cover them.')
    if reasons:
        out['reason'] = ' '.join(reasons)
    if inputs.get('cq_expect') is not None:
        out['expect'] = str(Path(inputs['cq_expect']))
        out['note'] = 'cq reads the expectations of the -- expect: lines of the SQL file, not the file of cq.expect'
    return out


def index_document(db, source):
    """Document ID of the entry SOURCE of the map index: the document of the passages whose ID starts with
    'psg:SOURCE:'. The map script names the passages of a source with this prefix. None when no passage has the
    prefix, or when the database holds no document tables. ValueError when the passages of the prefix belong to
    several documents."""
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {'src_source_passage', 'document_section', 'document_edition'} <= tables:
        return None
    prefix = f'psg:{source}:'
    found = [d for d, in db.execute(
        'SELECT DISTINCT e.document_id FROM src_source_passage p JOIN document_section s USING(section_id) '
        'JOIN document_edition e USING(edition_id) WHERE substr(p.passage_id,1,?)=? ORDER BY 1',
        (len(prefix), prefix))]
    if len(found) > 1:
        raise ValueError(f'the passages {prefix}* belong to several documents: {", ".join(found)}')
    return found[0] if found else None


def gate_passages(db, checks_file, inputs, check, as_of, min_words, min_share):
    """quote-check or support for each document of the map index of the parameter --maps-index. Each entry of the
    index names root (a name of the parameter --map-root NAME=FOLDER), file, format and heading; the map of document ID is the file ID.json beside the
    index. The check of entry ID reads the current definitions of the document of index_document(db, ID), also when
    the map names no passage of the database. An entry without such a document gives the documents of the passages
    that the map names (passages.definition_scope). Result: the sums of definitions, checked and skipped over the
    documents, the records of each document (the denominators, and documents: the document IDs of the database),
    the findings and the skipped definitions with the document ID. Status PARTIAL when one document is PARTIAL or
    gives an error, UNDETERMINED with a reason when the index names no document, else ALL_CHECKED."""
    if not inputs.get('maps_index') or not isinstance(inputs.get('map_roots'), dict):
        raise ValueError('no map index: give --maps-index and --map-root NAME=FOLDER')
    keys = dict(roots=inputs['map_roots'])
    index_path = Path(inputs['maps_index'])
    index = json.loads(index_path.read_text())
    documents, findings, skipped = {}, [], []
    sums = dict(definitions=0, checked=0, skipped=0)
    for document, entry in sorted(index.items()):
        try:
            if entry.get('root') not in keys['roots']:
                raise ValueError(f'root {entry.get("root")!r} of the map index is no name of --map-root')
            source = Path(keys['roots'][entry['root']]) / entry['file']
            mapping = json.loads((index_path.parent / f'{document}.json').read_text())
            document_id = index_document(db, document)
            if check == 'quote_check':
                result = passages.quote_check(source, db, mapping, entry.get('format'), entry.get('heading'), as_of,
                                              document_id)
            else:
                result = passages.support(source, db, mapping, entry.get('format'), entry.get('heading'), min_words,
                                          min_share, as_of, document_id)
        except GATE_ERRORS as error:
            documents[document] = dict(status='ERROR', error=str(error))
            continue
        documents[document] = {k: result[k] for k in ('status', 'documents', 'definitions', 'checked', 'skipped',
                                                      'skipped_by_cause', 'findings_count')}
        for key in sums:
            sums[key] += result[key]
        findings += [dict(record, document=document) for record in result['findings']]
        skipped += [dict(record, document=document) for record in result['skipped_definitions']]
    partial = any(d['status'] != 'ALL_CHECKED' for d in documents.values())
    empty = {} if documents else dict(reason='The map index names no document, so no definition was checked.')
    return dict(status='PARTIAL' if partial else 'ALL_CHECKED' if documents else 'UNDETERMINED', **empty, **sums,
                errors=sum(d['status'] == 'ERROR' for d in documents.values()), documents=documents,
                findings=dict(count=len(findings), items=findings),
                skipped_definitions=dict(count=len(skipped), items=skipped), map_index=str(index_path))


def reasoning_record(db, as_of):
    """The last row of kb_reasoning_run with the count of derived facts per rule (derived_by_rule). Null when the table
    holds no row. as_of_equal: the as-of date of the run equals the key as_of of checks.json."""
    row = db.execute('SELECT run_id,as_of,rule_digest,rounds,derived,inconsistencies FROM kb_reasoning_run '
                     'ORDER BY rowid DESC LIMIT 1').fetchone()
    if row is None:
        return None
    run = dict(zip(('run_id', 'as_of', 'rule_digest', 'rounds', 'derived', 'inconsistencies'), row))
    run['derived_by_rule'] = dict(db.execute('SELECT rule_id,count(*) FROM kb_fact_trace WHERE run_id=? GROUP BY rule_id '
                                             'ORDER BY 2 DESC,1', (run['run_id'],)).fetchall())
    run['as_of'] = run['as_of'] or None
    run['as_of_equal'] = run['as_of'] == as_of
    run['runs'] = db.execute('SELECT count(*) FROM kb_reasoning_run').fetchone()[0]
    return run


def _gate_run(section, name, func, folder, as_of):
    """Run one check of the gate. Each defect list goes to the file folder/defects/SECTION.NAME.json; the result
    keeps the counts (write_defects). An error gives status ERROR with the message."""
    try:
        result = func()
    except GATE_ERRORS as error:
        return dict(status='ERROR', error=str(error))
    return write_defects(result, folder / 'defects' / f'{section}.{name}.json', f'{section}.{name}', as_of)


def leave_out_derived(db):
    """Give the connection temporary views that hold the asserted facts only: kb_fact without the rows of origin 'derived',
    the empty tables of the reasoning runs and of their proofs, and each view of ontology.sql over them. A stored view reads
    the tables of the file and not a temporary view, so the function creates each view again. The file stays unchanged."""
    schema_views(db)
    for table, rule in (('kb_fact', "origin<>'derived'"), ('kb_fact_premise', '0'), ('kb_fact_trace', '0'), ('kb_reasoning_run', '0')):
        db.execute(f'CREATE TEMP VIEW {table} AS SELECT rowid,* FROM main.{table} WHERE {rule}')
    script = (ROOT / 'ontology.sql').read_text()
    for found in VIEW_NAME.finditer(script):
        name, sql = found[1], script[found.start():script.index(';', found.start())]
        db.execute(f'DROP VIEW IF EXISTS temp.{name}')
        try:
            db.execute(sql.replace('CREATE VIEW IF NOT EXISTS', 'CREATE TEMP VIEW', 1))
            db.execute(f'SELECT 1 FROM temp.{name} LIMIT 0')
        except sqlite3.OperationalError:        # a file of an earlier layer lacks a table or a column of this view
            db.execute(f'DROP VIEW IF EXISTS temp.{name}')


def gate(db_path, folder, inputs=None):
    """Run the fixed check list of checks.json on the database file db_path and write folder/gate.json.

    checks: the generic file kb/checks.json (passages.CHECKS_FILE), then the checks.json of the KB folder: the file of
    passages.use_checks, else checks.json in the folder of db_path (passages.kb_checks). A key of the KB file replaces
    the same key of the generic file (passages.read_checks). gate stops when the KB file is absent. gate reads every
    option value from the checks and takes no option value of the command line. Keys: as_of, declaration, upper,
    support.min_words, support.min_share (passages.checks_option), cq.questions (a path in the repository). A relative path starts at the repository root
    (checks_path). inputs: the input paths of the run, a dict with the keys cq_file, cq_expect (optional), maps_index,
    map_roots (a dict from root name to folder) and rules (the triage rule file of the knowledge base; default
    triage_rules.json in the folder of db_path; closure also applies the generic rules of kb/triage_rules.json). A
    check whose input is missing gets the status ERROR.

    Section source: the checks on the asserted facts of the database file, through temporary views (leave_out_derived):
    closure, coverage with the verified extraction records, the source sets of structure (SOURCE_STRUCTURE; a domain or a
    range that reasoning derives counts as present),
    quote_check and support for each document of the map index, and cq with the blocking level
    L1.
    Section derived: the checks on the database file: kb_reasoning_run (the identifier of the last run and
    derived_by_rule), the derived sets of structure (DERIVED_STRUCTURE), check_owl of the export with derived facts,
    cq with the blocking level L2, and the count of facts with the predicate kb:violates.
    Section oops: the checks of kind oops of the checks on the asserted facts (gate_oops), with the
    defect list of each pitfall.
    Section source also holds one check per distinct value of the key group of the checks of kind sql, in sorted
    order (sql_groups): gate_sql on the asserted facts, under the name of the group, with the defects file
    folder/defects/source.GROUP.json and one list per key set. A group with the name of another check of the section
    source gets the status ERROR with a message in place of that check.
    An error of one check gives that check the status ERROR with the message; the other checks run. The key checks
    of the output holds the path and the SHA-256 of the KB file (file, sha256) and of the generic file (generic_file,
    generic_sha256), the content of the checks after the override, and the record options: checks_file, generic_file,
    rules_file, nonstandard and status. status is NONSTANDARD when the KB file differs from the checks.json in the
    folder of db_path or the triage rule file differs from triage_rules.json in the folder of db_path; nonstandard
    then holds the file of the run and the standard file. Else status is STANDARD. The database file stays unchanged.
    Result: the content of gate.json."""
    inputs = dict(inputs or {})
    db_file = Path(db_path).resolve()
    standard_file = passages.kb_checks(db_file)
    kb_file = passages.checks_file() or standard_file
    if not kb_file.exists():
        raise ValueError(f'gate needs checks.json: {kb_file} is absent')
    checks_file, checks = passages.read_checks(kb_file)
    as_of = passages.checks_option(checks_file, checks, 'as_of') if 'as_of' in checks else None
    values = {name: passages.checks_option(checks_file, checks, name)
              for name in ('declaration', 'upper', 'min_words', 'min_share')}
    generic_file = passages.CHECKS_FILE if passages.CHECKS_FILE.exists() else None
    rules_file = triage.kb_rules_path(db_file, inputs.get('rules'))
    standard_rules = triage.kb_rules_path(db_file)
    nonstandard = {}
    if checks_file != standard_file:
        nonstandard['checks_file'] = dict(value=str(checks_file), standard=str(standard_file))
    if rules_file != standard_rules:
        nonstandard['rules_file'] = dict(value=str(rules_file), standard=str(standard_rules))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    out = dict(checks=dict(file=str(checks_file), sha256=hashlib.sha256(checks_file.read_bytes()).hexdigest(),
                           generic_file=None if generic_file is None else str(generic_file),
                           generic_sha256=None if generic_file is None
                           else hashlib.sha256(generic_file.read_bytes()).hexdigest(),
                           content=checks, db=str(db_file), as_of=as_of,
                           options=dict(status=passages.NONSTANDARD if nonstandard else passages.STANDARD,
                                        checks_file=str(checks_file),
                                        generic_file=None if generic_file is None else str(generic_file),
                                        rules_file=str(rules_file), nonstandard=nonstandard)))
    with closing(open_db(db_file, 'read')) as db, closing(open_db(db_file, 'read')) as source:
        public_only(db)
        if not has_layer(db):
            raise ValueError('no ontology layer; run init first')
        for connection in (db, source):
            use_as_of(connection, as_of)
        schema_views(db)
        leave_out_derived(source)
        run = lambda section, name, func: _gate_run(section, name, func, folder, as_of)  # noqa: E731

        def coverage_record():
            result = coverage(source)
            if set(EXTRACTION_CHECK_COLUMNS) <= set(_columns(source, 'src_extraction_record')):
                result['verified_extraction'] = dict(zip(('verified', 'editions'), source.execute(
                    'SELECT (SELECT count(DISTINCT edition_id) FROM src_extraction_record WHERE verified_on IS NOT NULL),'
                    '(SELECT count(*) FROM document_edition)').fetchone()))
            else:
                result['verified_extraction'] = dict(verified=None, editions=None,
                                                     note='src_extraction_record has no column verified_on; run init')
            return result
        def closure_record():
            rules = triage.read_rule_set(db_file, inputs.get('rules'))
            return dict(closure(source, rules.pop('rules')), triage_rules=rules)
        def structure_source():
            result = structure(source, values['declaration'], values['upper'])
            for name in ('property_without_domain', 'property_without_range'):  # db holds the derived facts too
                absent = {row[0] for row in db.execute(f'SELECT entity_id FROM {name}')}
                result[name] = _items([row for row in result[name]['items'] if row[0] in absent])
            return structure_sets(result, SOURCE_STRUCTURE)
        out['source'] = dict(
            closure=run('source', 'closure', closure_record),
            coverage=run('source', 'coverage', coverage_record),
            structure=run('source', 'structure', structure_source),
            quote_check=run('source', 'quote_check', lambda: gate_passages(
                source, checks_file, inputs, 'quote_check', as_of, None, None)),
            support=run('source', 'support', lambda: gate_passages(
                source, checks_file, inputs, 'support', as_of, values['min_words'], values['min_share'])),
            cq=run('source', 'cq', lambda: gate_cq(
                source, checks_file, _checks_key(checks_file, checks, 'cq'), 'L1', inputs)))
        for group in sql_groups(checks):
            if group in out['source']:
                out['source'][group] = dict(status='ERROR', error=f'the group {group!r} of the checks of kind sql '
                                                                  'has the name of another check of the section source')
                continue
            out['source'][group] = run('source', group, lambda group=group: gate_sql(source, checks, group))
        out['oops'] = run('oops', 'pitfalls', lambda: gate_oops(source, checks))
        def open_work_record():
            result = structure(source, values['declaration'], values['upper'])
            sets = structure_sets(result, [name for name in OPEN_WORK if name in result or name == 'class_outside_upper'])
            return {name: value for name, value in sets.items() if name in OPEN_WORK}
        out['open_work'] = run('open_work', 'structure', open_work_record)
        if as_of is None:
            out['dated'] = run('gate', 'dated', lambda: undated_fields(db))

        def owl_record():
            turtle = folder / 'gate.ttl'
            turtle.write_text(export_turtle(db, True))
            return dict(check_owl(turtle), file=str(turtle))
        try:
            last_run = reasoning_record(db, as_of)
        except sqlite3.Error as error:
            last_run = dict(status='ERROR', error=str(error))
        out['derived'] = dict(
            reasoning_run=last_run,
            structure=run('derived', 'structure', lambda: structure_sets(
                structure(db, values['declaration'], values['upper']), DERIVED_STRUCTURE)),
            check_owl=run('derived', 'check_owl', owl_record),
            cq=run('derived', 'cq', lambda: dict(gate_cq(db, checks_file, _checks_key(checks_file, checks, 'cq'), 'L2', inputs),
                                                 derived_facts=derived_note(db))),
            violates=db.execute('SELECT count(*) FROM kb_fact WHERE predicate=?', (reasoning.VIOLATION,)).fetchone()[0])
    (folder / 'gate.json').write_text(paths.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
    return out


def command_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='database file (open_db)')
    lock_option(parser)
    parser.add_argument('--wal', action='store_true',
                        help='write commands: explicitly set SQLite journal mode to WAL before writing')
    parser.add_argument('--checks', type=Path, help='checks.json of the KB folder; default: checks.json in the folder '
                                                     'of --db. The code reads kb/checks.json first')
    parser.add_argument('--rules', type=Path, help='triage rule file of the KB folder; default: triage_rules.json in '
                                                    'the folder of --db. The code also applies kb/triage_rules.json')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--update', action='store_true', help='a write command changes existing rows; default: it '
                                                            'inserts new rows and reports the skipped rows')
    mode.add_argument('--overwrite', action='store_true', help='init and load: replace the content of the file in one '
                      'transaction; hist_replaced_row keeps the earlier rows')
    parser.add_argument('--archive', type=Path, help='accepted with --overwrite and without an effect: no program writes '
                        'a copy, and hist_replaced_row of the same file keeps the replaced rows')
    parser.add_argument('--as-of', help='as-of date YYYY-MM-DD of the current views and of reason; default: key as_of '
                                        'of the checks.json of the KB folder. Without both, the command names each used '
                                        'record with a start or an end date')
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('init')
    load_file = sub.add_parser('load')
    load_file.add_argument('file', type=Path)
    load_file.add_argument('--per-record', action='store_true', help='load each record in its own savepoint: a '
                           'record that no table can take goes to --error-log, and the other records load; exit code 1 when a '
                           'record did not load')
    load_file.add_argument('--error-log', type=Path, help='with --per-record: JSON Lines file; the command appends one '
                           'line per record that did not load, and one per reason of a record that went in with a reason')
    load_file.add_argument('--source-id', help='with --per-record: the source_id of the lines of the error log')
    sub.add_parser('correct-literal').add_argument('file', type=Path,
                                                   help='JSON object with fact_id, before, after, passage_id, reason and source_evidence')
    sub.add_parser('load-owl2rl').add_argument('--valid-from', help='start date of a changed rule version')
    sub.add_parser('withdraw').add_argument('file', type=Path)
    r = sub.add_parser('reason')
    r.add_argument('--as-of', default=argparse.SUPPRESS, help='as-of date YYYY-MM-DD; same as the option before the command')
    sub.add_parser('explain').add_argument('fact_id')
    sub.add_parser('value-conflicts')
    sub.add_parser('compare-choices').add_argument('fact_id', help='violation_fact_id of value-conflicts')
    sub.add_parser('missing-premises').add_argument('triple', nargs=3, metavar=('SUBJECT', 'PREDICATE', 'OBJECT'))
    for name in ('answer', 'what-if', 'what-changes'):
        command = sub.add_parser(name)
        command.add_argument('--observations', type=Path, help='JSON file with the observations of one task (kb/consult.py)')
        if name == 'what-if':
            command.add_argument('--add', type=Path, help='JSON file with the observations to add')
            command.add_argument('--withdraw', nargs='*', default=[], metavar='FACT_ID',
                                 help='fact IDs of assertions or observations to leave out')
        else:
            command.add_argument('triple', nargs=3, metavar=('SUBJECT', 'PREDICATE', 'OBJECT'))
    sub.choices['answer'].add_argument('--text', action='store_true', help='the key text holds the answer in lines')
    sub.choices['what-changes'].add_argument('--after', type=int, default=0, help='value of next of an earlier result')
    sub.choices['what-changes'].add_argument('--seconds', type=float, help='end the search after this time; default: no end')
    sub.add_parser('query').add_argument('sql')
    sub.add_parser('cq').add_argument('file', type=Path)
    sub.add_parser('definition-coverage').add_argument('file', type=Path)
    rt = sub.add_parser('retag-definitions')
    rt.add_argument('--source-list', type=Path, help='JSON Lines source list with the key language (kb/acquire.py); '
                                                      'default: sources.jsonl in the folder of --db')
    sub.add_parser('list-undetermined-definitions')
    sl = sub.add_parser('set-definition-languages')
    sl.add_argument('--input', type=Path, required=True,
                    help='JSON Lines file: meaning_id, value (the exact @value) and language (a BCP 47 tag)')
    check_parsers = {name: sub.add_parser(name) for name in ('closure', 'coverage', 'structure', 'sql-checks')}
    check_parsers['sql-checks'].add_argument('group', help='value of the key group of the checks of kind sql')
    for name, command in check_parsers.items():
        command.add_argument('--defects', type=Path, required=True,
                             help='JSON file for every record of each defect list')
    st = check_parsers['structure']
    st.add_argument('--declaration', action='append', default=[],
                    help='predicate that declares an entity and gives no domain relation; default: key declaration '
                         'of the checks.json of the KB folder')
    st.add_argument('--upper', action='append', default=[],
                    help='upper-level class that every class must reach; default: key upper of the checks.json of '
                         'the KB folder')
    ve = sub.add_parser('verify-extraction')
    ve.add_argument('file', type=Path)
    ve.add_argument('--edition', help='edition ID of the extraction record; default: each record with the digest of FILE')
    ve.add_argument('--format', choices=('html', 'markdown', 'text', 'rdf'), help='format of FILE; default: by extension')
    ve.add_argument('--on', help='date YYYY-MM-DD for verified_on; default: today')
    ve.add_argument('--ingestion-run', help='verify only the exact independent ingestion run')
    x = sub.add_parser('export-records')
    x.add_argument('records', type=Path)
    x.add_argument('occurrences', type=Path)
    sub.add_parser('counts')
    ts = sub.add_parser('triage-sample')
    ts.add_argument('rule')
    ts.add_argument('--size', type=int, default=triage.SAMPLE_MIN)
    ts.add_argument('--seed', required=True)
    sub.add_parser('triage')
    sub.add_parser('owl2rl-seed')
    c = sub.add_parser('compare-editions')
    c.add_argument('old')
    c.add_argument('new')
    e = sub.add_parser('export-owl')
    e.add_argument('file', type=Path)
    e.add_argument('--derived', action='store_true')
    sub.add_parser('check-owl').add_argument('file', type=Path)
    ga = sub.add_parser('gate')
    ga.add_argument('--out', type=Path, help='folder of gate.json, the defect lists and the Turtle file (required)')
    ga.add_argument('--cq-file', type=Path, help='competency question SQL file')
    ga.add_argument('--cq-expect', type=Path, help='expectation file of the competency questions')
    ga.add_argument('--maps-index', type=Path, help='map index file')
    ga.add_argument('--map-root', action='append', default=[], metavar='NAME=FOLDER',
                    help='folder of one root of the map index')
    return parser, check_parsers


def query_command(args, db):
    if args.action != 'query' or args.update or args.overwrite or args.archive:
        raise ValueError('expected a read-only ontology query')
    return query(db, args.sql)


def explain_command(args, db):
    if args.action != 'explain' or args.update or args.overwrite or args.archive:
        raise ValueError('expected a read-only ontology proof query')
    result = reasoning.explain(db, args.fact_id)
    for step in result['steps']:
        supports = reasoning.fact_supports(db, step['fact_id'])
        if len(supports) > 1:
            step['supports'] = [{k: json.loads(v) if k == 'annotations' else v for k, v in s.items() if v is not None}
                                for s in supports]
        if step['fact_id'] == args.fact_id and supports:
            import explain
            documents = explain._documents(db, [s['passage_id'] for s in supports if s['status'] == 'active'])
            result.update(source_documents=len(documents), documents=documents,
                          original_documents=explain._original_documents(db, documents))
    return result


def keep_file_check(path):
    """Store the passed file check of the written database at path (mcp_catalog.store_file_check), so that the first answer
    of a server needs no full read. Call it one time at the end of a run, without an open connection. A stored check whose
    stamp differs in the device number only stays. Another change time gets a new check. A failed check is one
    line on stderr and changes no result. Return True when the store holds a passed check of the present file."""
    try:
        import mcp_catalog
        path = Path(path).resolve()
        if mcp_catalog.check_holds(mcp_catalog.read_passed_check(path), mcp_catalog.catalog_file_stamp(path), inode_time=True):
            return True
        return mcp_catalog.store_file_check(path)
    except Exception as error:
        print(json.dumps({'file_check': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        return False


def main():
    """Run one command. A write command leaves its events in the bound project (logged_write)."""
    parser, check_parsers = command_parser()
    a = parser.parse_args()
    passages.use_checks(a.checks or passages.kb_checks(a.db))
    if a.action == 'gate':
        if a.as_of is not None:
            raise ValueError('gate takes no option --as-of: the key as_of of checks.json gives the as-of date')
        if a.out is None:
            raise ValueError('gate needs --out DIR')
        roots = {}
        for item in a.map_root:
            name, sep, folder = item.partition('=')
            if not sep or not name or not folder:
                raise ValueError(f'--map-root {item!r}: use NAME=FOLDER')
            roots[name] = folder
        inputs = dict(cq_file=a.cq_file, cq_expect=a.cq_expect, maps_index=a.maps_index, map_roots=roots or None,
                      rules=a.rules)
        print(paths.dumps(gate(a.db, a.out, inputs=inputs), indent=2, sort_keys=True, ensure_ascii=False))
        return
    if a.action == 'owl2rl-seed':
        import owl2rl
        print(json.dumps(owl2rl.source_seed(), indent=2, sort_keys=True, ensure_ascii=False))
        return
    if a.action == 'check-owl':
        print(json.dumps(check_owl(a.file), indent=2, sort_keys=True))
        return
    if a.action == 'load' and a.per_record != (a.error_log is not None):
        raise ValueError('load: --per-record and --error-log FILE go together')
    if a.action == 'load' and a.source_id is not None and not a.per_record:
        raise ValueError('load: --source-id applies to --per-record')
    writes = a.action in ('init', 'load', 'correct-literal', 'load-owl2rl', 'reason', 'withdraw', 'verify-extraction', 'triage',
                          'retag-definitions', 'set-definition-languages')
    if a.wal and not writes:
        raise ValueError('--wal applies only to a write command')
    options = values = None
    if a.action in check_parsers:
        given = dict(as_of=a.as_of) if a.as_of or stated_as_of() else {}
        if a.action == 'structure':
            given.update(declaration=a.declaration or None, upper=a.upper or None)
        values, options = check_options(given)
        as_of = values.setdefault('as_of', None)
    else:
        as_of = a.as_of or stated_as_of()
    if a.overwrite and a.action not in ('init', 'load'):
        raise ValueError('--overwrite applies to init and load only')
    if a.action == 'correct-literal' and a.update:
        raise ValueError('correct-literal does not take --update')
    if a.update and not writes:
        raise ValueError(f'{a.action} writes nothing: --update applies to a write command')
    if a.action == 'init' and a.update:
        raise ValueError('init creates a new file: --update does not apply')
    if a.action == 'init':
        open_mode = 'overwrite' if a.overwrite else 'init'
    elif a.overwrite:
        open_mode = 'overwrite'
    else:
        open_mode = 'update' if a.update else 'load' if writes else 'read'
    # A command reads and parses its input file before open_db, so a wrong input file starts no transaction.
    data = None
    if a.action in ('load', 'withdraw', 'correct-literal'):
        data = json.loads(a.file.read_text())
        if not isinstance(data, dict):
            raise ValueError(f'{a.file}: not a JSON object')
    elif a.action == 'definition-coverage':
        data = read_definition_list(a.file)
    elif a.action == 'set-definition-languages':
        data = read_language_lines(a.input)
    elif a.action == 'retag-definitions':
        data = a.source_list if a.source_list is not None else Path(a.db).parent / 'sources.jsonl'
    def set_wal():
        # SQLite changes this mode outside of a transaction. A change of the writer holds the same lock file.
        with Path(str(Path(a.db).resolve()) + '.source-batch.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            journal_mode = db.execute('PRAGMA journal_mode=WAL').fetchone()[0]
        if journal_mode.casefold() != 'wal':
            # TODO: the code after this check must handle the missing value
            check_warning(False, f'could not set SQLite journal mode to WAL; SQLite returned {journal_mode!r}')
    given = {'set-definition-languages': getattr(a, 'input', None), 'retag-definitions': data}.get(a.action, getattr(a, 'file', None))
    inputs = [given] if isinstance(given, Path) and given.is_file() else []
    with (logged_write('ontology.' + a.action, a.db, inputs, a.overwrite) if writes else nullcontext()) as logged:
        db = open_db(a.db, open_mode, a.archive, a.lock_seconds)
        try:
            if a.wal and not a.overwrite:
                set_wal()
            result = _run(a, db, data, as_of, writes, values if a.action == 'structure' else None)
            if a.overwrite:
                db.end_whole()
                result.update(replaced_rows=db.replaced_rows, archive=REPLACED_ROWS)
        except BaseException as error:
            db.close()
            if not a.overwrite or not isinstance(error, Exception):
                raise
            raise ValueError(f'{error}. {a.action} wrote nothing: {a.db} holds the content of before the command') from error
        try:
            if a.wal and a.overwrite:       # SQLite changes the journal mode outside of a transaction only
                set_wal()
        finally:
            db.close()
        if logged is not None:
            logged.update(result_counts(result))
    if a.action in ('load', 'reason'):
        result['file_checked'] = keep_file_check(a.db)
    if a.action in check_parsers:
        check = f'source.{a.group}' if a.action == 'sql-checks' else a.action
        result = write_defects(result, a.defects, check, as_of)
        result['options'] = options
    if a.action == 'list-undetermined-definitions':
        for item in result:
            print(json.dumps(item, ensure_ascii=False, sort_keys=True))
        return
    if a.action == 'set-definition-languages':
        for item in result['refused']:
            print(json.dumps({'refused': item}, ensure_ascii=False, sort_keys=True), file=sys.stderr)
    print(paths.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    if a.action == 'set-definition-languages' and result['refused']:
        # The accepted lines are committed; exit code 1 tells a script that the command refused one or more lines.
        sys.exit(1)
    if a.action == 'load' and a.per_record and (result['refused'] or result['waiting']):
        sys.exit(1)


def case_command(a, db, as_of):
    """The commands of kb/explain.py on the active assertions and the observations of one task."""
    import consult
    import explain

    def rows(path):
        data = json.loads(path.read_text(encoding='utf-8')) if path else []
        return data['observations'] if isinstance(data, dict) else data

    with consult.Case(db, as_of, rows(a.observations), proofs=True) as case:
        if a.action == 'what-if':
            return explain.what_if(case, rows(a.add), a.withdraw)
        if a.action == 'what-changes':
            return explain.what_changes(case, a.triple, a.after, a.seconds)
        result = explain.answer(case, a.triple)
        return dict(result, text=explain.as_text(result)) if a.text else result


def _run(a, db, data, as_of, writes, values):
    """Run the command a.action of main on the connection db and return the result. data: the parsed input file of
    load and withdraw. Notes about the read records go to stderr as one JSON object."""
    notes = {}
    with db:
        use_as_of(db, as_of)
        public_only(db)
        if not writes and not has_layer(db):
            raise ValueError('no ontology layer; run init first')
        if not writes and a.action not in ('closure', 'structure'):
            views = schema_views(db)
            if views:
                notes['schema_views'] = views
        if a.action == 'init':
            result = migrate(db)
        elif a.action == 'load':
            result = (load_per_record(db, data, a.error_log, a.source_id, a.file) if a.per_record else load(db, data))
        elif a.action == 'load-owl2rl':
            result = load_owl2rl(db, a.valid_from)
        elif a.action == 'withdraw':
            result = withdraw(db, data)
        elif a.action == 'correct-literal':
            result = correct_asserted_literal(db, data)
        elif a.action == 'reason':
            with db:
                settle_present(db)
            result = reasoning.reason(db, as_of, leave_out_unstratified=True)
        elif a.action == 'explain':
            result = explain_command(a, db)
        elif a.action == 'value-conflicts':
            result = reasoning.stored_value_conflicts(db)
        elif a.action == 'compare-choices':
            result = reasoning.compare_choices(db, a.fact_id)
        elif a.action == 'missing-premises':
            dated = None if as_of else []
            result = reasoning.missing_premises(db, a.triple, as_of, dated=dated)
            if as_of is None:
                import consult
                notes.update(as_of=None, note=consult.date_note(None, dated), dated=dated)
        elif a.action in ('answer', 'what-if', 'what-changes'):
            result = case_command(a, db, as_of)
        elif a.action == 'query':
            result = query_command(a, db)
        elif a.action == 'cq':
            result = competency(db, a.file)
        elif a.action == 'closure':
            rules = triage.read_rule_set(a.db, a.rules)
            result = dict(closure(db, rules.pop('rules')), triage_rules=rules)
        elif a.action == 'coverage':
            result = coverage(db)
        elif a.action == 'definition-coverage':
            result = definition_list_coverage(db, data)
        elif a.action == 'retag-definitions':
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            result = retag_definitions_command(db, data)
        elif a.action == 'list-undetermined-definitions':
            result = undetermined_definitions(db)
        elif a.action == 'set-definition-languages':
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            result = set_definition_languages(db, data)
        elif a.action == 'structure':
            result = structure(db, values['declaration'], values['upper'])
        elif a.action == 'sql-checks':
            result = gate_sql(db, passages.read_checks()[1] or {}, a.group)
        elif a.action == 'verify-extraction':
            result = verify_extraction(db, a.file, a.format, a.edition, a.on, a.ingestion_run)
        elif a.action == 'export-records':
            records, occurrences = export_records(db)
            for path, data in ((a.records, records), (a.occurrences, occurrences)):
                path.write_text(paths.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + '\n')
            result = dict(records=str(a.records), occurrences=str(a.occurrences),
                          counts={k: len(v) for k, v in records.items()}, occurrence_count=len(occurrences['occurrences']))
        elif a.action == 'counts':
            result = counts_report(db)
        elif a.action == 'triage-sample':
            result = triage.sample(db, triage.read_rule_set(a.db, a.rules)['rules'], a.rule, a.size, a.seed)
        elif a.action == 'triage':
            rules = triage.read_rule_set(a.db, a.rules)['rules']
            create(db)
            result = triage.apply(db, rules)
        elif a.action == 'compare-editions':
            result = compare_editions(db, a.old, a.new)
        elif a.action == 'export-owl':
            left_out = []
            with a.file.open('x') as out:
                out.write(export_turtle(db, a.derived, left_out))
            result = dict(written=str(a.file), **({'left_out': left_out} if left_out else {}))
            untyped = [r[0] for r in db.execute('SELECT entity_id FROM kb_entity WHERE kind IS NULL ORDER BY 1')]
            if untyped:
                result['absent_kinds'] = dict(note=ABSENT_KINDS, **{'kb_entity.kind': untyped})
        else:
            raise ValueError(f'unknown command {a.action}')
        if a.action in ('query', 'cq'):
            note = derived_note(db)
            if note:
                notes['derived_facts'] = note
        if as_of is None and a.action in ('query', 'cq', 'export-owl'):
            counts_ = {}
            for table, *_ in dated_records(db):
                counts_[table] = counts_.get(table, 0) + 1
            notes.update(as_of=None, note=NO_DATE, dated=counts_)
        elif as_of is None and a.action in ('closure', 'sql-checks', 'definition-coverage'):
            result.update(undated_fields(db))
        if a.action == 'load':
            for name, rows in (('invalid_dates', unreadable_dates(data)), ('absent_values', absent_candidate_values(data))):
                if rows:
                    result[name] = rows
        if a.action in ('load', 'withdraw', 'correct-literal', 'load-owl2rl'):
            result.update(reasoning.run_note(db))
    if notes:
        print(json.dumps(notes, sort_keys=True, ensure_ascii=False), file=sys.stderr)
    return result


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)

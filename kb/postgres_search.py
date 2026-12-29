"""The word index of a server collection: its tables, its functions, its row rules and the reader that answers a full-text match.

PostgreSQL counts the words in the transaction of the records and ranks the matches with BM25, the formula of FTS5, so a collection
gives one order in a file and on a server. ServerIndex takes the statements of kb/search_index.py: the word rules and the modes have
one definition for both stores. kb/RESOURCES.md, section "Prepare the server", describes the tables.

kb_search_text holds one row for each text of a record. origin names the row of another table that gave the text, for example an
alias, so the row rule of that table hides the text too. A collection without these tables gets them as temporary tables for one call.
"""
from collections import Counter, namedtuple
from functools import cache
import json
import math
import re

from annotation_schema import public_annotations
import postgres_rules
import sqlite_forms
from store_errors import Refused
from word_rules import _normalize, folded, index_words, separators

SEARCH_TABLES = ('kb_search_text', 'kb_word', 'kb_word_record', 'kb_word_size', 'kb_vocabulary', 'kb_word_total')
PAGE_TABLES = ('kb_page', 'kb_page_word')
WORD_LENGTH = 500       # characters of a stored word: an entry of a B-tree index holds about 2,700 bytes, and a lexeme 2,046
VECTOR_LENGTH = 200_000     # characters of one text in the column words: a tsvector holds 1 MB
PAGE = 20_000
SEARCHED = {'statement': ('source_statement', 'statement_id'), 'passage': ('src_source_passage', 'passage_id'), 'fact': ('kb_fact', 'fact_id'),
            'resource': ('resource_revision', 'resource_id'), 'media': ('media_reference', 'media_reference_id')}
# A record of these kinds needs a row of a second table, as _documents of kb/search_index.py reads it.
SECOND_TABLES = {'resource': 'source_statement', 'media': 'media_segment'}
# The columns of the index document (identifier, title, body, alias, subject: 0 to 4) that a field stands in, as _documents of
# kb/search_index.py joins them, and the BM25 weight of each column.
WEIGHTS = (8, 5, 1, 6, 4)
FIELD_COLUMNS = {
    'statement': dict(statement_id=(0,), statement_kind=(1,), statement_text=(2,), scope=(2,), limits=(2,), alias=(3,), subject=(4,)),
    'passage': {'passage_id': (0,), 'summary': (2,), 'locator': (2,), 'statement.statement_id': (2,), 'statement.alias': (3,), 'statement.subject': (4,)},
    'fact': dict(fact_id=(0,), subject=(2, 4), predicate=(2,), object=(2,), annotations=(2,), alias=(3,)),
    'resource': {'resource_id': (0,), 'title': (1,), 'goal': (2,), 'scope': (2,), 'kind': (2,), 'statement.statement_text': (2,), 'detail': (2,),
                 'statement.alias': (3,), 'statement.subject': (4,)},
    'media': dict(media_reference_id=(0,), title=(1,), **dict.fromkeys(('provider', 'record_id', 'canonical_uri', 'media_uri', 'source_page_uri', 'creator',
                  'license_name', 'license_uri', 'attribution', 'locator_json', 'metadata_json', 'segment'), (2,)))}
FIELD_ROWS = ','.join(f"('{kind}','{field}',{column},{WEIGHTS[column]})" for kind, fields in FIELD_COLUMNS.items()
                      for field, columns in fields.items() for column in columns)
FIELD_COUNTS = ','.join(f"('{kind}','{field}',{len(columns)})" for kind, fields in FIELD_COLUMNS.items() for field, columns in fields.items())
LABELS = ('alias', 'statement.alias')
WHOLE_TEXTS = ('statement_text', 'summary', 'object')
# A row rule or an absent right on one of these tables hides a text.
TEXT_TABLES = ('source_statement', 'term_alias', 'statement_subject', 'subject', 'subject_alias', 'src_source_passage', 'kb_fact', 'kb_meaning',
               'kb_meaning_form', 'kb_lexical_form', 'resource_revision', 'resource_detail', 'media_reference', 'media_segment')
# revision: the number of a resource, and 0 for a record of another kind. The ID of a resource has a row for each revision.
Text = namedtuple('Text', 'kind id field text origin place revision', defaults=(0,))
TEXT_COLUMNS = Text._fields


# The texts of the records

def search_texts(run, only=None):
    """The rows of kb_search_text: the texts of the word index of a file, one row for each text and each row that gives it.

    run executes SQL of SQLite, on a file or on a server collection. only: {kind: IDs}; without it the function reads each
    record in pages. The text has the form of word_rules._normalize, and an empty text gives no row."""
    tables = {row[0] for row in run("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()}
    for kind, (table, key) in SEARCHED.items():
        if not {table, SECOND_TABLES.get(kind, table)} <= tables:
            continue
        if only is not None:
            ids = sorted(only.get(kind, ()))
            pages = (ids[place:place + PAGE] for place in range(0, len(ids), PAGE))
        else:
            pages = id_pages(run, table, key)
        for page in pages:
            yield from _texts(run, kind, table, key, json.dumps(page), tables)


def id_pages(run, table, key):
    pages = getattr(getattr(run, '__self__', None), 'key_pages', None)
    if pages is not None:
        yield from pages(table, key, PAGE)
        return
    last = ''
    while page := [row[0] for row in run(f'SELECT DISTINCT {key} FROM {table} WHERE {key}>? ORDER BY {key} LIMIT ?', (last, PAGE)).fetchall()]:
        yield page
        last = page[-1]


def _texts(run, kind, table, key, page, tables):
    chosen, found, places = f'{key} IN (SELECT value FROM json_each(?))', [], Counter()

    def add(ident, field, value, origin=None, revision=0):
        text = _normalize(str(value)) if value is not None else ''
        if text:
            places[ident, revision] += 1
            found.append(Text(kind, ident, field, text, origin, places[ident, revision], revision))

    if kind in SECOND_TABLES:
        (_resource_texts if kind == 'resource' else _media_texts)(run, page, tables, add)
        yield from found
        return

    fields = {'statement': ('statement_id', 'statement_text', 'statement_kind', 'scope', 'limits'), 'passage': ('passage_id', 'summary', 'locator', 'statement_id'),
              'fact': ('fact_id', 'subject', 'predicate', 'object')}[kind]
    noted = kind == 'fact' and 'annotations' in [row[1] for row in run('PRAGMA table_info(kb_fact)').fetchall()]
    for row in run(f"SELECT {','.join(fields)}{',annotations' if noted else ''} FROM {table} WHERE {chosen}", (page,)).fetchall():
        for field, value in zip(fields, row):
            add(row[0], 'statement.statement_id' if kind == 'passage' and field == 'statement_id' else field, value)
        notes = public_annotations(row[-1]) if noted else None
        if notes:
            add(row[0], 'annotations', ' '.join(str(notes[name]) for name in sorted(notes)))
    further = []
    if kind == 'statement' or kind == 'passage' and 'source_statement' in tables:
        # A passage is found by the names and the subjects of its statement too.
        source = f'{table} t' + (' JOIN source_statement w ON w.statement_id=t.statement_id' if kind == 'passage' else '')
        start = '' if kind == 'statement' else 'statement.'
        if 'term_alias' in tables:
            further.append((start + 'alias', 'term_alias', f'SELECT t.{key},a.label,a.statement_id,a.label FROM {source} JOIN term_alias a ON a.statement_id=t.statement_id '
                            f'WHERE t.{chosen} ORDER BY t.{key},a.label,a.language'))
        if {'statement_subject', 'subject'} <= tables:
            linked = f'{source} JOIN statement_subject x ON x.statement_id=t.statement_id JOIN subject s ON s.subject_id=x.subject_id'
            further.append((start + 'subject', 'subject', f'SELECT t.{key},s.name,x.statement_id,x.subject_id FROM {linked} WHERE t.{chosen} ORDER BY t.{key},x.subject_id'))
            if 'subject_alias' in tables:
                further.append((start + 'subject', 'subject_alias', f'SELECT t.{key},a.label,x.statement_id,x.subject_id,a.label FROM {linked} '
                                f'JOIN subject_alias a ON a.subject_id=x.subject_id WHERE t.{chosen} ORDER BY t.{key},x.subject_id,a.label'))
    elif kind == 'fact' and {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        further = [('alias', 'kb_lexical_form', f'SELECT t.fact_id,l.written_form,m.meaning_id,l.form_id FROM kb_fact t JOIN kb_meaning m ON m.entity_id=t.{side} '
                    f'JOIN kb_meaning_form f ON f.meaning_id=m.meaning_id JOIN kb_lexical_form l ON l.form_id=f.form_id WHERE t.{chosen} '
                    'ORDER BY t.fact_id,f.meaning_id,f.form_id') for side in ('subject', 'object')]
    for field, origin, query in further:
        for ident, value, *names in run(query, (page,)).fetchall():
            add(ident, field, value, [origin, *map(str, names)])
    yield from found


def _resource_texts(run, page, tables, add):
    chosen = 'r.resource_id IN (SELECT value FROM json_each(?))'
    joined = 'resource_revision r JOIN source_statement s ON s.statement_id=r.statement_id'
    for ident, revision, statement, text, *values in run('SELECT r.resource_id,r.revision,r.statement_id,s.statement_text,r.title,r.goal,r.scope,r.kind '
                                                         f'FROM {joined} WHERE {chosen}', (page,)).fetchall():
        for field, value in zip(('resource_id', 'title', 'goal', 'scope', 'kind'), (ident, *values)):
            add(ident, field, value, revision=revision)
        add(ident, 'statement.statement_text', text, ['source_statement', statement], revision)
    further = []
    if 'resource_detail' in tables:
        further.append(('detail', 'resource_detail', f'SELECT r.resource_id,r.revision,d.property_value,d.property_name FROM {joined} JOIN resource_detail d '
                        f'ON d.resource_id=r.resource_id AND d.revision=r.revision WHERE {chosen} ORDER BY r.resource_id,r.revision,d.property_name'))
    if 'term_alias' in tables:
        further.append(('statement.alias', 'term_alias', f'SELECT r.resource_id,r.revision,a.label,a.statement_id,a.label FROM {joined} JOIN term_alias a '
                        f'ON a.statement_id=r.statement_id WHERE {chosen} ORDER BY r.resource_id,r.revision,a.label,a.language'))
    if {'statement_subject', 'subject'} <= tables:
        linked = f'{joined} JOIN statement_subject x ON x.statement_id=r.statement_id JOIN subject n ON n.subject_id=x.subject_id'
        further.append(('statement.subject', 'subject', f'SELECT r.resource_id,r.revision,n.name,x.statement_id,x.subject_id FROM {linked} WHERE {chosen} '
                        'ORDER BY r.resource_id,r.revision,x.subject_id'))
        if 'subject_alias' in tables:
            further.append(('statement.subject', 'subject_alias', f'SELECT r.resource_id,r.revision,a.label,x.statement_id,x.subject_id,a.label FROM {linked} '
                            f'JOIN subject_alias a ON a.subject_id=x.subject_id WHERE {chosen} ORDER BY r.resource_id,r.revision,x.subject_id,a.label'))
    for field, origin, query in further:
        for ident, revision, value, *names in run(query, (page,)).fetchall():
            add(ident, field, value, [origin, *([ident, str(revision)] if field == 'detail' else []), *map(str, names)], revision)


def _media_texts(run, page, tables, add):
    fields = [field for field in FIELD_COLUMNS['media'] if field != 'segment']
    for row in run(f"SELECT {','.join(fields)} FROM media_reference WHERE media_reference_id IN (SELECT value FROM json_each(?))", (page,)).fetchall():
        for field, value in zip(fields, row):
            add(row[0], field, value)
    for ident, value, segment in run('SELECT media_reference_id,text,segment_id FROM media_segment WHERE media_reference_id IN (SELECT value FROM json_each(?)) '
                                     'ORDER BY media_reference_id,start_ms,end_ms,rowid', (page,)).fetchall():
        add(ident, 'segment', value, ['media_segment', str(segment)])


# The tables and the functions of a collection. {0} is the schema, and {1} its name as a text.

@cache
def separator_class():
    """The characters that stand in no word, as a class of a regular expression of PostgreSQL."""
    code = lambda number: f'\\u{number:04x}' if number < 0x10000 else f'\\U{number:08x}'
    return '[' + ''.join(code(first) if first == last else f'{code(first)}-{code(last)}' for first, last in separators()) + ']+'


@cache
def normalized_function():
    """normalized(text): _normalize of kb/word_rules.py on the server."""
    single, several, marks = folded()
    code = lambda number: f'\\u{number:04x}' if number < 0x10000 else f'\\U{number:08x}'
    text = "translate(normalize($1, NFKD), '" + ''.join(single) + "', '" + ''.join(single.values()) + "')"
    for char, small in several:
        text = f"replace({text}, '{char}', '{small}')"
    # A fold can change a mark into a letter (U+0345), so the marks go after the folds, as in _normalize.
    text = f"regexp_replace({text}, '[" + ''.join(f'{code(first)}-{code(last)}' for first, last in marks) + "]+', '', 'g')"
    space = r'[\t-\r\u1680\u001c-\u0020\u0085\u2028\u2029]+'
    return (r"""CREATE FUNCTION {0}.normalized(text) RETURNS text IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $kb$ SELECT CASE WHEN $1 ~ '^[ -~]*$'
  THEN btrim(regexp_replace(translate($1, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), ' +', ' ', 'g'), ' ')
  ELSE btrim(regexp_replace(""" + text + f", '{space}', ' ', 'g'), ' ') END $kb$;")


FUNCTIONS = """
CREATE FUNCTION {0}.kb_words(text) RETURNS text[] IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT array_remove(regexp_split_to_array($1, 'SEPARATORS'), '') $$;
CREATE FUNCTION {0}.kb_vector(text) RETURNS tsvector IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT array_to_tsvector(ARRAY(SELECT DISTINCT left(word, WORD_LENGTH) FROM unnest({0}.kb_words(left($1, VECTOR_LENGTH))) AS word)) $$;"""
TABLES = """
CREATE TABLE {0}.kb_search_text(kind text NOT NULL, id text COLLATE "C" NOT NULL, field text NOT NULL, text text COLLATE "C" NOT NULL,
  origin text[] COLLATE "C", place integer NOT NULL DEFAULT 0, revision bigint NOT NULL DEFAULT 0, text_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  words tsvector GENERATED ALWAYS AS ({0}.kb_vector(text)) STORED, tokens integer GENERATED ALWAYS AS (cardinality({0}.kb_words(text))) STORED);
CREATE TABLE {0}.kb_word_record(record bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, id text COLLATE "C" NOT NULL,
  revision bigint NOT NULL DEFAULT 0, UNIQUE(kind, id, revision));
CREATE TABLE {0}.kb_word(word text COLLATE "C" NOT NULL, record bigint NOT NULL, text_id bigint NOT NULL, weight integer NOT NULL,
  PRIMARY KEY(word, record, text_id));
CREATE TABLE {0}.kb_word_size(record bigint PRIMARY KEY, size bigint NOT NULL, runs bigint NOT NULL);
CREATE TABLE {0}.kb_vocabulary(word text COLLATE "C" PRIMARY KEY, documents bigint NOT NULL);
CREATE TABLE {0}.kb_word_total(documents bigint NOT NULL, size bigint NOT NULL, runs bigint NOT NULL);
INSERT INTO {0}.kb_word_total VALUES(0, 0, 0);"""
# The indexes of the texts. A load of a complete collection makes them after its rows.
INDEXES = dict(
    kb_search_text_record='CREATE INDEX kb_search_text_record ON {0}.kb_search_text(kind, id)',
    kb_search_text_equal='CREATE INDEX kb_search_text_equal ON {0}.kb_search_text USING hash(text)',
    kb_search_text_words='CREATE INDEX kb_search_text_words ON {0}.kb_search_text USING gin(words)',
    kb_word_record_words='CREATE INDEX kb_word_record_words ON {0}.kb_word(record)')
COUNTING = """
CREATE FUNCTION {0}.kb_count(kinds text[], ids text[]) RETURNS void LANGUAGE plpgsql AS $$
DECLARE numbers bigint[]; gone_words text[]; gone_size bigint; gone_runs bigint; gone_records bigint;
BEGIN
  -- Two writers change the counts of the same words. One after the other changes them, so no writer waits for a row of the other one in a circle.
  PERFORM pg_advisory_xact_lock(hashtextextended('engineering_skills.count', '{0}.kb_word_total'::regclass::oid::bigint));
  SELECT array_agg(r.record) INTO numbers FROM {0}.kb_word_record r JOIN unnest(kinds, ids) AS n(kind, id) ON r.kind = n.kind AND r.id = n.id;
  WITH gone AS (DELETE FROM {0}.kb_word WHERE record = ANY(numbers) RETURNING word, record)
    SELECT array_agg(word) INTO gone_words FROM (SELECT DISTINCT word, record FROM gone) AS g;
  WITH gone AS (DELETE FROM {0}.kb_word_size WHERE record = ANY(numbers) RETURNING size, runs)
    SELECT count(*), coalesce(sum(size), 0), coalesce(sum(runs), 0) INTO gone_records, gone_size, gone_runs FROM gone;
  DELETE FROM {0}.kb_word_record WHERE record = ANY(numbers);
  WITH new_record AS (INSERT INTO {0}.kb_word_record(kind, id, revision) SELECT DISTINCT t.kind, t.id, t.revision FROM unnest(kinds, ids) AS n(kind, id)
      JOIN {0}.kb_search_text t ON t.kind = n.kind AND t.id = n.id RETURNING record)
    SELECT coalesce(array_agg(record), '{{}}') INTO numbers FROM new_record;
  PERFORM {0}.kb_count_records(numbers);
  WITH change AS (SELECT word, sum(number) AS number FROM (
      SELECT word, -1 AS number FROM unnest(gone_words) AS word
      UNION ALL SELECT word, 1 FROM (SELECT DISTINCT word, record FROM {0}.kb_word WHERE record = ANY(numbers)) AS w) AS c GROUP BY word HAVING sum(number) <> 0)
    INSERT INTO {0}.kb_vocabulary(word, documents) SELECT word, number FROM change
      ON CONFLICT (word) DO UPDATE SET documents = kb_vocabulary.documents + EXCLUDED.documents;
  DELETE FROM {0}.kb_vocabulary WHERE documents <= 0 AND word = ANY(gone_words);
  UPDATE {0}.kb_word_total SET documents = documents - gone_records + s.records, size = kb_word_total.size - gone_size + s.size,
      runs = kb_word_total.runs - gone_runs + s.runs
    FROM (SELECT count(*) AS records, coalesce(sum(size), 0) AS size, coalesce(sum(runs), 0) AS runs FROM {0}.kb_word_size WHERE record = ANY(numbers)) AS s;
END $$;
CREATE FUNCTION {0}.kb_count_records(numbers bigint[]) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO {0}.kb_word(word, record, text_id, weight)
    SELECT w.word, r.record, t.text_id, count(*) * c.weight FROM {0}.kb_word_record r JOIN {0}.kb_search_text t ON t.kind = r.kind AND t.id = r.id AND t.revision = r.revision
      JOIN (SELECT kind, field, sum(weight) AS weight FROM (VALUES FIELD_ROWS) AS f(kind, field, place, weight) GROUP BY kind, field) AS c ON c.kind = t.kind AND c.field = t.field
      CROSS JOIN LATERAL (SELECT left(word, WORD_LENGTH) AS word FROM unnest({0}.kb_words(t.text)) AS word) AS w
      WHERE numbers IS NULL OR r.record = ANY(numbers) GROUP BY w.word, r.record, t.text_id, c.weight;
  INSERT INTO {0}.kb_word_size(record, size, runs) SELECT record, sum(size), sum(greatest(length - 2, 0)) FROM (
    SELECT r.record, c.place, sum(t.tokens) AS size, sum(length(t.text) + 1) - 1 AS length FROM {0}.kb_word_record r
      JOIN {0}.kb_search_text t ON t.kind = r.kind AND t.id = r.id AND t.revision = r.revision
      JOIN (VALUES FIELD_ROWS) AS c(kind, field, place, weight) ON c.kind = t.kind AND c.field = t.field
      WHERE numbers IS NULL OR r.record = ANY(numbers) GROUP BY r.record, c.place) AS s GROUP BY record;
END $$;
CREATE FUNCTION {0}.kb_count_all() RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM {0}.kb_word; DELETE FROM {0}.kb_word_size; DELETE FROM {0}.kb_word_record; DELETE FROM {0}.kb_vocabulary;
  INSERT INTO {0}.kb_word_record(kind, id, revision) SELECT kind, id, revision FROM {0}.kb_search_text GROUP BY kind, id, revision ORDER BY kind, id, revision;
  PERFORM {0}.kb_count_records(NULL);
  INSERT INTO {0}.kb_vocabulary SELECT word, count(DISTINCT record) FROM {0}.kb_word GROUP BY word;
  UPDATE {0}.kb_word_total SET documents = s.documents, size = s.size, runs = s.runs
    FROM (SELECT count(*) AS documents, coalesce(sum(size), 0) AS size, coalesce(sum(runs), 0) AS runs FROM {0}.kb_word_size) AS s;
END $$;
CREATE FUNCTION {0}.kb_count_change() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE kinds text[]; ids text[];
BEGIN
  IF TG_OP = 'INSERT' THEN SELECT array_agg(kind), array_agg(id) INTO kinds, ids FROM (SELECT DISTINCT kind, id FROM new_rows) AS c;
  ELSIF TG_OP = 'DELETE' THEN SELECT array_agg(kind), array_agg(id) INTO kinds, ids FROM (SELECT DISTINCT kind, id FROM old_rows) AS c;
  ELSE SELECT array_agg(kind), array_agg(id) INTO kinds, ids FROM (SELECT kind, id FROM old_rows UNION SELECT kind, id FROM new_rows) AS c; END IF;
  IF kinds IS NOT NULL THEN PERFORM {0}.kb_count(kinds, ids); END IF;
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.kb_count_none() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN PERFORM {0}.kb_count_all(); RETURN NULL; END $$;"""
TRIGGERS = """
CREATE TRIGGER kb_count_insert AFTER INSERT ON {0}.kb_search_text REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_count_change();
CREATE TRIGGER kb_count_update AFTER UPDATE ON {0}.kb_search_text REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_count_change();
CREATE TRIGGER kb_count_delete AFTER DELETE ON {0}.kb_search_text REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_count_change();
CREATE TRIGGER kb_count_truncate AFTER TRUNCATE ON {0}.kb_search_text FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_count_none();"""
# The row rules. kb_open() is true for a role that no row rule and no absent right limits: such a role reads the stored counts. Another role
# reads the texts and the words of its visible records only, and the program counts them.
RULES = """
CREATE FUNCTION {0}.kb_open() RETURNS boolean STABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c
  WHERE c.relnamespace = (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = {1}) AND c.relname = ANY(ARRAY[TEXT_TABLES])
    AND (c.relkind NOT IN ('r', 'p') OR row_security_active(c.oid) OR NOT has_table_privilege(c.oid, 'SELECT'))) $$;
CREATE FUNCTION {0}.kb_tables_open(names text[]) RETURNS boolean STABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c
  WHERE c.relnamespace = (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = {1}) AND c.relname = ANY(names)
    AND (c.relkind NOT IN ('r', 'p') OR row_security_active(c.oid) OR NOT has_table_privilege(c.oid, 'SELECT'))) $$;
CREATE FUNCTION {0}.kb_further_visible(kind text, id text, revision bigint) RETURNS boolean STABLE LANGUAGE plpgsql AS $$
BEGIN
  -- A row rule that names a table needs the right on it for each statement. A role without the right on one of these tables reads the other kinds.
  CASE kind
    WHEN 'resource' THEN RETURN EXISTS (SELECT 1 FROM {0}.resource_revision v JOIN {0}.source_statement s ON s.statement_id = v.statement_id WHERE v.resource_id = $2 AND v.revision = $3);
    WHEN 'media' THEN RETURN EXISTS (SELECT 1 FROM {0}.media_reference v WHERE v.media_reference_id = $2);
    WHEN 'discovery' THEN RETURN EXISTS (SELECT 1 FROM {0}.discovery_record v WHERE v.discovery_id = $2);
    ELSE RETURN false;
  END CASE;
END $$;
CREATE FUNCTION {0}.kb_origin_visible(origin text[]) RETURNS boolean STABLE LANGUAGE plpgsql AS $$
BEGIN
  -- PostgreSQL reads the statement of a branch at its first use, so a collection without a table of another branch raises no error.
  CASE origin[1]
    WHEN 'term_alias' THEN RETURN READ(term_alias source_statement) AND EXISTS (SELECT 1 FROM {0}.term_alias a JOIN {0}.source_statement s ON s.statement_id = a.statement_id
      WHERE a.statement_id = origin[2] AND a.label = origin[3]);
    WHEN 'subject' THEN RETURN READ(statement_subject source_statement subject) AND EXISTS (SELECT 1 FROM {0}.statement_subject x JOIN {0}.source_statement s ON s.statement_id = x.statement_id
      JOIN {0}.subject n ON n.subject_id = x.subject_id WHERE x.statement_id = origin[2] AND x.subject_id::text = origin[3]);
    WHEN 'subject_alias' THEN RETURN READ(statement_subject source_statement subject subject_alias) AND EXISTS (SELECT 1 FROM {0}.statement_subject x JOIN {0}.source_statement s ON s.statement_id = x.statement_id
      JOIN {0}.subject n ON n.subject_id = x.subject_id JOIN {0}.subject_alias a ON a.subject_id = x.subject_id
      WHERE x.statement_id = origin[2] AND x.subject_id::text = origin[3] AND a.label = origin[4]);
    WHEN 'kb_lexical_form' THEN RETURN READ(kb_meaning kb_meaning_form kb_lexical_form) AND EXISTS (SELECT 1 FROM {0}.kb_meaning m JOIN {0}.kb_meaning_form f ON f.meaning_id = m.meaning_id
      JOIN {0}.kb_lexical_form l ON l.form_id = f.form_id WHERE m.meaning_id = origin[2] AND l.form_id = origin[3]);
    WHEN 'source_statement' THEN RETURN READ(source_statement) AND EXISTS (SELECT 1 FROM {0}.source_statement s WHERE s.statement_id = origin[2]);
    WHEN 'resource_detail' THEN RETURN READ(resource_detail) AND EXISTS (SELECT 1 FROM {0}.resource_detail d
      WHERE d.resource_id = origin[2] AND d.revision::text = origin[3] AND d.property_name = origin[4]);
    WHEN 'media_segment' THEN RETURN READ(media_segment) AND EXISTS (SELECT 1 FROM {0}.media_segment g WHERE g.segment_id = origin[2]);
    ELSE RETURN false;
  END CASE;
EXCEPTION WHEN insufficient_privilege OR undefined_table THEN RETURN false;
END $$;"""


def words_text():
    """The word index of the records. {0} is the schema, and {1} its name as a text."""
    return '\n'.join((replaced(FUNCTIONS), normalized_function(), TABLES, *(text + ';' for text in INDEXES.values()), replaced(COUNTING), TRIGGERS, replaced(RULES)))


def schema_text():
    """The word index, the words of the rules and the words of the pages of a new collection schema."""
    import postgres_pages
    return '\n'.join((words_text(), postgres_rules.TABLES, postgres_pages.schema_text()))


def readable(table):
    """The condition that a role has the right on a complete table. A right on some of its columns shows no text of the word index."""
    return f"has_table_privilege('{{0}}.{table}'::regclass, 'SELECT')"


def replaced(text):
    text = re.sub(r'READ\(([\w ]+)\)', lambda found: ' AND '.join(map(readable, found[1].split())), text)
    for name, value in (('SEPARATORS', separator_class()), ('WORD_LENGTH', str(WORD_LENGTH)), ('VECTOR_LENGTH', str(VECTOR_LENGTH)),
                        ('FIELD_ROWS', FIELD_ROWS), ('TEXT_TABLES', ','.join(f"'{name}'" for name in TEXT_TABLES))):
        text = text.replace(name, value)
    return text


def policies(tables):
    """{table of the word index: the condition of its row rule} for a collection with the record tables tables. {0}: the schema."""
    import postgres_pages
    further = lambda table: (f"(SELECT {readable(table)}) AND CASE WHEN (SELECT {{0}}.kb_tables_open(ARRAY['{table}', 'source_statement'])) THEN true "
                             'ELSE {0}.kb_further_visible({owner}.kind, {owner}.id, {owner}.revision) END')
    seen = ' '.join(f"WHEN '{kind}' THEN " + (further(table) if kind in SECOND_TABLES else
                                              f"(SELECT {readable(table)}) AND EXISTS (SELECT 1 FROM {{0}}.{table} v WHERE v.{key} = {{owner}}.id{{limit}})")
                    for kind, (table, key) in SEARCHED.items() if {table, SECOND_TABLES.get(kind, table)} <= set(tables))
    page = (f"WHEN 'discovery' THEN {further('discovery_record')} ".replace('{owner}', 'kb_text_part')
            if 'discovery_record' in tables else '')         # a page has vectors, and its words stand in kb_page_word
    record = lambda owner, limit='': f"CASE {owner}.kind {seen.replace('{owner}', owner).replace('{limit}', limit)} ELSE false END" if seen else 'false'
    # The function reads the row of one text. A role that no rule limits on the tables of an origin needs no such read.
    names = {origin: ','.join(f"'{name}'" for name in read.split()) for origin, read in re.findall(r"WHEN '(\w+)' THEN RETURN READ\(([\w ]+)\)", RULES)}
    known = ' '.join(f"WHEN origin[1] = '{origin}' AND (SELECT {{0}}.kb_tables_open(ARRAY[{read}])) THEN true" for origin, read in names.items())
    visible = dict(
        kb_search_text=f"{record('kb_search_text')} AND CASE WHEN origin IS NULL THEN true {known} ELSE {{0}}.kb_origin_visible(origin) END",
        # OFFSET 0 keeps the test at each row. Without it PostgreSQL can read all visible records first, also for a statement on a few of them.
        kb_word_record=record('kb_word_record', ' OFFSET 0'), kb_text_part=f"CASE kb_text_part.kind {page}{seen.replace('{owner}', 'kb_text_part').replace('{limit}', '')} ELSE false END" if page or seen else 'false',
        kb_word='EXISTS (SELECT 1 FROM {0}.kb_search_text t WHERE t.text_id = kb_word.text_id)',
        kb_text_vector='EXISTS (SELECT 1 FROM {0}.kb_text_part p WHERE p.digest = kb_text_vector.digest)',
        kb_word_size='false', kb_vocabulary='false', kb_word_total='false')
    return {**{table: f'(SELECT {{0}}.kb_open()) OR {condition}' for table, condition in visible.items()},
            **{table: f'(SELECT {{0}}.kb_rules_open()) OR {condition}' for table, condition in postgres_rules.visible(tables).items()},
            **{table: f'(SELECT {{0}}.kb_pages_open()) OR {condition}' for table, condition in postgres_pages.visible(tables).items()}}


def apply_rules(session, tables):
    """Write the row rules of the texts, the words, the rules and the vectors for the present record tables of a collection."""
    from postgres_writer import form, quoted
    held = {row['name'] for row in session.run("SELECT c.relname::text AS name FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r'",
                                               [session.schema])}
    for table, condition in policies(tables).items():
        if table not in held:       # the collection of an earlier program: present_form adds the table, and then its row rule
            continue
        for text in (*(f'DROP POLICY IF EXISTS {name} ON {{0}}.{table}' for name in ('kb_visible', 'kb_insert', 'kb_update', 'kb_delete')),
                     f'ALTER TABLE {{0}}.{table} ENABLE ROW LEVEL SECURITY', f'CREATE POLICY kb_visible ON {{0}}.{table} FOR SELECT USING ({condition})',
                     f'CREATE POLICY kb_insert ON {{0}}.{table} FOR INSERT WITH CHECK (true)', f'CREATE POLICY kb_update ON {{0}}.{table} FOR UPDATE USING (true)',
                     f'CREATE POLICY kb_delete ON {{0}}.{table} FOR DELETE USING (true)'):
            session.run(form(text, quoted(session.schema)))


def fill_texts(session, rows):
    """Write all search texts of a collection, then their indexes and counts, in the transaction of the caller."""
    from postgres_writer import form, quoted
    session.run('ALTER TABLE kb_search_text DISABLE TRIGGER USER')
    session.run('TRUNCATE kb_search_text')
    for name in INDEXES:
        session.run(f'DROP INDEX {name}')
    session.parts(quoted('kb_search_text'), TEXT_COLUMNS, rows)
    for text in INDEXES.values():
        session.run(form(text, quoted(session.schema)))
    session.run('ANALYZE kb_search_text')
    session.run('SELECT kb_count_all()')
    session.run('ALTER TABLE kb_search_text ENABLE TRIGGER USER')


# The functions of a collection of an earlier program. The conditions of its tables name them.
EARLIER_FUNCTIONS = ('kb_json_valid', 'kb_json_type', 'kb_json_array_length', 'kb_json_extract', 'kb_json_inner', 'kb_json_array', 'kb_json_each', 'kb_date', 'kb_typeof')


def present_form(session, run, tables):
    """Give the collection of an earlier program the word index, the words of its rules and of its pages, and the present conditions, in the transaction of the caller.

    run executes SQL of SQLite on the records. True when a table was absent."""
    import postgres_pages
    from postgres_writer import form, quoted
    from psycopg import sql
    lacks = lambda table, column: session.one('SELECT count(*) FROM information_schema.columns WHERE table_schema=%s AND table_name=%s AND column_name=%s',
                                              [session.schema, table, column]) == 0
    words, rules, pages = lacks('kb_word_record', 'revision'), lacks('kb_rule_text', 'kind'), lacks('kb_page', 'letters')
    present_conditions(session, tables)
    renewed = not pages and postgres_pages.earlier_triggers(session)
    if renewed:
        postgres_pages.renew_resources(session, tables)
    if not words and not session.one("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname='kb_further_visible'", [session.schema]):
        session.run(form(replaced(RULES).replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION'), quoted(session.schema), sql.Literal(session.schema)))
        renewed = True
    if renewed:
        apply_rules(session, tables)
    if not (words or rules or pages):
        return False
    roles = session.run("SELECT DISTINCT CASE a.grantee WHEN 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS name FROM pg_class c JOIN pg_namespace n "
                        "ON n.oid=c.relnamespace, aclexplode(c.relacl) a WHERE n.nspname=%s AND c.relname='kb_search_text' AND a.privilege_type='SELECT' "
                        'AND a.grantee<>c.relowner', [session.schema])
    # The tables of the rules follow the word index, because their conditions name its functions.
    rules = rules or words
    new = (*(SEARCH_TABLES if words else ()), *(postgres_rules.RULE_TABLES if rules else ()), *(PAGE_TABLES if pages else ()))
    session.run(f"DROP TABLE IF EXISTS {', '.join(new)}")
    parts = [schema_text()] if words and pages else [*([words_text()] if words else [replaced(COUNTING + RULES)]), *([postgres_rules.TABLES] if rules else []),
                                                    *([postgres_pages.schema_text()] if pages else [])]
    session.run(form('\n'.join(parts).replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION'), quoted(session.schema), sql.Literal(session.schema)))
    apply_rules(session, tables)
    if words:
        fill_texts(session, search_texts(run))
    if rules:
        postgres_rules.fill_rules(session, postgres_rules.rule_texts(run))
    if pages:
        postgres_pages.fill_pages(session, tables)
    for role in roles:
        for table in new:
            session.run(form('GRANT SELECT ON {}.{} TO ' + role['name'], quoted(session.schema), quoted(table)))
    return True


def present_conditions(session, tables):
    """Write each condition that names a function of an earlier program in its present form, and drop these functions.

    The server tested each stored row with the earlier form, so NOT VALID asks for no second read of the rows."""
    from postgres_writer import constraint_names, driver, form, quoted
    from psycopg import sql
    held = [row['name'] for row in session.run('SELECT p.oid::regprocedure::text AS name FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace '
                                               'WHERE n.nspname=%s AND p.proname=ANY(%s)', [session.schema, list(EARLIER_FUNCTIONS)])]
    if not held:
        return
    named = {row['name'] for row in session.run(
        'SELECT DISTINCT c.conname::text AS name FROM pg_constraint c JOIN pg_depend d ON d.classid=%s::regclass AND d.objid=c.oid AND d.refclassid=%s::regclass '
        'JOIN pg_proc p ON p.oid=d.refobjid WHERE p.oid=ANY(%s::regprocedure[])', ['pg_constraint', 'pg_proc', held])}
    for table in tables.values():
        for name, (kind, text) in constraint_names(table).items():
            if kind == 'check' and name in named:
                place, condition = (quoted(session.schema), quoted(table['name'])), sqlite_forms.check_text(text)
                session.run(form('ALTER TABLE {}.{} DROP CONSTRAINT {}', *place, quoted(name)))
                if condition is not None:
                    session.run(form('ALTER TABLE {}.{} ADD CONSTRAINT {} CHECK ({}) NOT VALID', *place, quoted(name), sql.SQL(condition)))
    session.run('SAVEPOINT earlier_functions')
    try:
        session.send(form('DROP FUNCTION {}', sql.SQL(', '.join(held))))
    except driver().Error as error:
        if error.sqlstate != '2BP01':       # an object of another program names one of the functions, so they stay
            raise session.fault(error) from None
        session.run('ROLLBACK TO earlier_functions')
    session.run('RELEASE earlier_functions')


# Full-text matches

Phrase = namedtuple('Phrase', 'text begins first columns')
MATCH = re.compile(r'\s*(?:"((?:[^"]|"")*)"|(\{[^}]*\}|\w+)\s*:|(AND|OR|NOT)\b|([()^*]))')
COLUMNS = ('identifier', 'title', 'body', 'alias', 'subject')


def parse_match(text, names=COLUMNS):
    """(expression, [Phrase]) of a match of FTS5. An expression is the number of a phrase, or (word, expressions). NOT binds before AND, and AND before OR."""
    row, place = [], 0
    while text[place:].strip():
        found = MATCH.match(text, place)
        if found is None:
            raise Refused('the word index has no form for the match ' + text[:200])
        row.append(found.groups())
        place = found.end()
    phrases, place = [], 0

    def peek(index):
        return row[place][index] if place < len(row) else None

    def primary(columns=None):
        nonlocal place
        if peek(1):
            columns = tuple(names.index(name) for name in peek(1).strip('{}').split())
            place += 1
        if peek(3) == '(':
            place += 1
            inner = either(columns)
            if peek(3) != ')':
                raise Refused('the word index has no form for the match ' + text[:200])
            place += 1
            return inner
        first = None
        if peek(3) == '^':
            first, place = True, place + 1
        if peek(0) is None:
            raise Refused('the word index has no form for the match ' + text[:200])
        words = peek(0).replace('""', '"')
        place += 1
        begins = peek(3) == '*'
        place += begins
        phrases.append(Phrase(words, begins, bool(first), columns))
        return len(phrases) - 1

    def chain(word, inner):
        nonlocal place
        parts = [inner()]
        while peek(2) == word:
            place += 1
            parts.append(inner())
        return parts[0] if len(parts) == 1 else (word, *parts)

    def both(columns):
        return chain('AND', lambda: chain('NOT', lambda: primary(columns)))

    def either(columns=None):
        return chain('OR', lambda: both(columns))

    found = either()
    if place != len(row):
        raise Refused('the word index has no form for the match ' + text[:200])
    return found, phrases


def holds(expression, one):
    """The SQL condition of an expression. one(number) gives the condition of a phrase."""
    if isinstance(expression, int):
        return one(expression)
    word, *parts = expression
    parts = [holds(part, one) for part in parts]
    if word == 'NOT':
        return '(' + ' AND '.join([parts[0], *(f'NOT {part}' for part in parts[1:])]) + ')'
    return '(' + f' {word} '.join(parts) + ')'


def recorded(expression, sets):
    """The numbers of the records of an expression. sets holds the numbers of each phrase."""
    if isinstance(expression, int):
        return sets[expression]
    word, first, *parts = expression
    first, parts = recorded(first, sets), [recorded(part, sets) for part in parts]
    return first.union(*parts) if word == 'OR' else first.intersection(*parts) if word == 'AND' else first.difference(*parts)


END = '\U0010ffff'        # it follows each word that begins with a word


# The count of phrases of a match that each get a branch of their own in the statement.
BRANCHES = 8


# A phrase of more words is counted in the process: a pattern holds the class of the separators between two words.
PATTERN_WORDS = 8


def times(phrase, text):
    """How many times the words of a phrase stand one after the other in a text."""
    words, found = index_words(phrase.text), index_words(text)
    same = lambda at: found[at:at + len(words) - 1] == words[:-1] and (found[at + len(words) - 1].startswith(words[-1]) if phrase.begins else found[at + len(words) - 1] == words[-1])
    return sum(map(same, range(min(1, len(found) - len(words) + 1) if phrase.first else len(found) - len(words) + 1)))


class ServerIndex:
    """The word index of one call behind the methods of the index connection of kb/search_index.py.

    The statements name the tables of an index file: search_meta, search_fts, search_tri, search_term, search_alias, search_state and the two
    tables of the annotation filters. relations gives a query on the server for each name. full names the full-text tables of the statements, with
    True for the one that holds the runs of three characters. source: the query around the found records."""

    full, columns_named, source, held_records = {'search_fts': False, 'search_tri': True}, COLUMNS, '({})', 'true'

    def __init__(self, reader, place='', stored=True, numbers=None):
        """place: 'pg_temp.' for the temporary tables of a call. stored: this role reads the stored counts. numbers: the index holds the
        records after the first number up to the second one, and it gives no scores."""
        self.reader, self.place, self.stored, self.numbers, self.handler = reader, place, stored, numbers, None
        self.totals, self.facets, self.near, self.held = {}, None, None, {}
        self.translated = {}
        text, record, word = (place + name for name in ('kb_search_text', 'kb_word_record', 'kb_word'))
        if numbers is not None:
            inside = '{0}.record > %d AND {0}.record <= %d' % numbers
            text = f"(SELECT t.* FROM {record} r JOIN {text} t ON t.kind = r.kind AND t.id = r.id AND t.revision = r.revision WHERE {inside.format('r')})"
            record, word = (f"(SELECT p.* FROM {name} p WHERE {inside.format('p')})" for name in (record, word))
        self.text, self.record, self.word = text, record, word
        joined = f'FROM {record} r JOIN {text} t ON t.kind = r.kind AND t.id = r.id AND t.revision = r.revision JOIN'
        # A field in two columns of the index document counts two times. The runs of three characters of a column can go from one text into the next one.
        self.size_of = {False: f'(SELECT r.record, sum(t.tokens * c.columns) AS size {joined} (VALUES {FIELD_COUNTS}) AS c(kind, field, columns) ON c.kind = t.kind AND c.field = t.field '
                               '/*records*/ GROUP BY r.record)',
                        True: f'(SELECT record, sum(greatest(length - 2, 0)) AS size FROM (SELECT r.record, sum(length(t.text) + 1) - 1 AS length {joined} (VALUES {FIELD_ROWS}) '
                              'AS c(kind, field, place, weight) ON c.kind = t.kind AND c.field = t.field /*records*/ GROUP BY r.record, c.place) s GROUP BY record)'}
        if stored:
            self.size_of = {runs: f"(SELECT record, {'runs' if runs else 'size'} AS size FROM {place}kb_word_size)" for runs in self.size_of}
        self.vocabulary = f'(SELECT word AS term, documents FROM {place}kb_vocabulary)' if stored else (
            f'(SELECT word AS term, count(DISTINCT record) AS documents FROM {word} GROUP BY word)')
        columns = ', '.join(f"coalesce(string_agg(t.text, ' ' ORDER BY t.place, t.text_id) FILTER (WHERE c.place = {number}), '') AS {name}" for number, name in enumerate(COLUMNS))
        self.columns = (f'(SELECT r.record AS rowid, {columns} FROM {record} r JOIN {text} t ON t.kind = r.kind AND t.id = r.id AND t.revision = r.revision '
                        f'JOIN (VALUES {FIELD_ROWS}) AS c(kind, field, place, weight) ON c.kind = t.kind AND c.field = t.field /*records*/ GROUP BY r.record)')
        self.relations = dict(
            search_meta=self.meta(), search_term=self.vocabulary, search_fts=self.columns,
            search_state="(SELECT * FROM (VALUES ('version', '6'), ('source', 'server')) AS s(key, value))",
            search_alias=f"(SELECT kind, id AS ident, nullif(revision, 0) AS revision, text AS normalized FROM {text} WHERE field IN ('alias', 'statement.alias'))",
            search_quantity='(SELECT * FROM json_to_recordset(%(quantities)s::json) AS q(rowid bigint, name text, value_numeric float8, range_lower float8, '
                            'range_upper float8, unit text, status text))',
            search_annotation_facet='(SELECT * FROM json_to_recordset(%(facets)s::json) AS q(rowid bigint, key text, value text))')

    def meta(self, listed=False):
        """search_meta. The server computes a column only for a statement that names it. listed: for a filter on the language, one statement part
        reads the languages of all records, because a part for each record takes the time of the whole collection many times."""
        held, read, spoken = self.reader.fields, self.reader.relation, []
        # (kind, tables with the condition of the join, ID, revision, language) of each place of a language tag
        if 'term_alias' in held:
            spoken.append(('statement', f"{read('term_alias')} a", 'a.statement_id', '0', 'a.language'))
            if 'src_source_passage' in held:
                spoken.append(('passage', f"{read('term_alias')} a JOIN src_source_passage p ON p.statement_id = a.statement_id", 'p.passage_id', '0', 'a.language'))
            if 'resource_revision' in held:
                spoken.append(('resource', f"{read('term_alias')} a JOIN resource_revision p ON p.statement_id = a.statement_id", 'p.resource_id', 'p.revision', 'a.language'))
        if 'kb_fact' in held:
            spoken.append(('fact', 'kb_fact f', 'f.fact_id', '0', 'f.language'))
            if {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= held.keys():
                spoken += [('fact', f"kb_fact f JOIN kb_meaning m ON m.entity_id = f.{end} JOIN {read('kb_meaning_form')} x ON x.meaning_id = m.meaning_id "
                                    'JOIN kb_lexical_form l ON l.form_id = x.form_id', 'f.fact_id', '0', 'l.language') for end in ('subject', 'object')]
        media = 'NULL::text'
        if {'media_reference', 'media_segment'} <= held.keys():
            spoken += [('media', f'{table} s', 's.media_reference_id', '0', 's.language') for table in ('media_reference', 'media_segment')]
            media = "CASE r.kind WHEN 'media' THEN (SELECT m.media_type FROM media_reference m WHERE m.media_reference_id = r.id) END"
        language, joined = 'NULL::text', ''
        if spoken and listed:
            rows = ' UNION ALL '.join(f"SELECT '{kind}' AS kind, {ident} AS id, {revision}::bigint AS revision, lower({tag}) AS language FROM {tables} WHERE {tag} <> ''"
                                      for kind, tables, ident, revision, tag in spoken)
            language = 'spoken.languages'
            joined = (f" LEFT JOIN (SELECT kind, id, revision, string_agg(DISTINCT language, ',' ORDER BY language) AS languages FROM ({rows}) AS s GROUP BY kind, id, revision) AS spoken "
                      "ON spoken.kind = r.kind AND spoken.id = r.id AND spoken.revision = CASE r.kind WHEN 'resource' THEN r.revision ELSE 0 END")
        elif spoken:
            cases = {}
            for kind, tables, ident, revision, tag in spoken:
                cases.setdefault(kind, []).append(f"SELECT lower({tag}) AS language FROM {tables} WHERE {ident} = r.id AND {tag} <> ''" + (f' AND {revision} = r.revision' if revision != '0' else ''))
            language = 'CASE r.kind ' + ' '.join(f"WHEN '{kind}' THEN (SELECT string_agg(DISTINCT language, ',' ORDER BY language) FROM ({' UNION ALL '.join(queries)}) AS s)"
                                                 for kind, queries in cases.items()) + ' END'
        subject = f"(SELECT string_agg(t.text, ' ' ORDER BY t.place) FROM {self.text} t WHERE t.kind = r.kind AND t.id = r.id AND t.revision = r.revision AND t.field IN ('subject', 'statement.subject'))"
        return (f"(SELECT r.record AS rowid, r.kind, r.id AS ident, nullif(r.revision, 0) AS revision, {language} AS language, "
                f"{subject} AS subject, (SELECT a.value #>> '{{}}' FROM json_each(%(annotations)s::json) a WHERE a.key = r.record::text) AS annotations, {media} AS media_type "
                f"FROM {self.record} r{joined})")

    def last_record(self):
        """The largest number of a visible record, or 0."""
        return (self.run(f'SELECT record FROM {self.record} r ORDER BY record DESC LIMIT 1').fetchone() or (0,))[0]

    def part_with(self, first, last):
        """The index of the records after the number first up to the number last."""
        return ServerIndex(self.reader, self.place, False, (first, last))

    # The methods of a connection

    def set_progress_handler(self, handler, steps):
        self.handler = handler

    def close(self):
        self.handler = None

    def run(self, query, values=None):
        return self.reader.fetch(query, values or {}, self.handler)

    def execute(self, sql, values=()):
        if sql == 'SELECT max(rowid) FROM search_meta':     # kb/catalog_search.py asks for the number of the records
            return self.reader.rows([(self.total()[0],)], ['count'])
        values = {f'p{number}': value for number, value in enumerate(values, 1)}
        query, matches = self.translated.get(sql) or self.translate(sql)
        for number, table, scored in matches:
            found, more = self.matched(values.pop(f'p{number}'), self.full[table], scored, f'm{number}')
            query = query.replace(f'/*match {number}*/', found)
            values.update(more)
        if 'quantities)s' in query or 'facets)s' in query or '%(annotations)s' in query:
            values.update(self.annotations() if '.annotations' in sql or 'search_quantity' in sql or 'search_annotation_facet' in sql else dict(annotations='{}'))
        return self.run(query, values)

    def translate(self, sql):
        """(statement of the server, [(number of the mark, table, True for a statement with bm25)]) of a statement on an index file."""
        text = re.sub(r'\s+INDEXED BY \w+', '', sql)
        text = re.sub(r"((?:\w+\.)?rowid IN \(SELECT )value( FROM json_each)", r'\1CAST(value AS INTEGER)\2', text)
        text = re.sub(r"rowid=j\.value\b(?!->)", 'rowid=CAST(j.value AS INTEGER)', text)
        row, matches, relations = sqlite_forms.tokens(text), [], dict(self.relations)
        if 'm.language' in text:
            relations['search_meta'] = self.meta(True)
        marks, number = {}, 0
        for place, token in enumerate(row):
            if token[0] == 'mark':
                number += 1
                marks[place] = number
        out, place = [], 0
        while place < len(row):
            word = sqlite_forms.low(row, place)
            if word in self.full and sqlite_forms.low(row, place - 1) in ('from', 'join'):
                depth, ahead = 0, place + 1
                while ahead < len(row) and depth >= 0:      # the match of the same SELECT
                    if not depth and sqlite_forms.low(row, ahead) == word and sqlite_forms.low(row, ahead + 1) == 'match':
                        break
                    depth += (row[ahead][1] == '(') - (row[ahead][1] == ')')
                    ahead += 1
                if ahead < len(row) and depth >= 0:
                    mark = marks[ahead + 2]
                    if not any(mark == found[0] for found in matches):
                        matches.append((mark, word, 'bm25' in text or f'{word}.rank' in text))
                    relations[f'{word}_{mark}'] = self.source.format(f'/*match {mark}*/')
                    alias = sqlite_forms.low(row, place + 1)
                    out += [('name', f'{word}_{mark}')] + ([] if alias and alias not in sqlite_forms.KEYWORDS else [('name', 'AS'), ('name', word)])
                    place += 1
                    continue
            if word in self.full and sqlite_forms.low(row, place + 1) == 'match':
                out.append(('name', 'TRUE'))        # the match stands in its relation
                place += 3
                continue
            if word == 'bm25':
                out += [('name', sqlite_forms.low(row, place + 2)), ('sign', '.'), ('name', 'score')]
                place = sqlite_forms.closing(row, place + 1) + 1
                continue
            out.append(('mark', f'?{marks[place]}') if place in marks and row[place][1] == '?' else row[place])
            place += 1
        query = self.reader.translate(sqlite_forms.joined(out), relations)
        self.translated[sql] = query, matches
        return self.translated[sql]

    # Counts

    def total(self, runs=False):
        """(records, words) of the visible documents, or (records, runs of three characters)."""
        if runs not in self.totals:
            fields = f'(VALUES {FIELD_ROWS}) AS c(kind, field, place, weight)'
            joined = f'{self.text} t JOIN {fields} ON c.kind = t.kind AND c.field = t.field'
            if self.stored:
                query = f"SELECT documents, {'runs' if runs else 'size'} FROM {self.place}kb_word_total AS t"
            elif runs:
                query = (f'SELECT (SELECT count(*) FROM {self.record}), (SELECT sum(greatest(length - 2, 0)) FROM '
                         f'(SELECT sum(length(t.text) + 1) - 1 AS length FROM {joined} GROUP BY t.kind, t.id, t.revision, c.place) s)')
            else:
                query = f'SELECT (SELECT count(*) FROM {self.record}), (SELECT sum(t.tokens) FROM {joined})'
            self.totals[runs] = tuple(int(value or 0) for value in self.run(query).fetchone())
        return self.totals[runs]

    def annotations(self):
        """The public annotations of the facts for the filters of a request, in the forms of an index file."""
        if self.facets is None:
            from search_index import _store_annotation_index
            quantities, facets, texts = [], [], {}

            class Rows:
                def execute(self, sql, row):
                    if 'search_quantity' in sql:
                        quantities.append(dict(zip(('rowid', 'name', 'value_numeric', 'range_lower', 'range_upper', 'unit', 'status'), row)))
                    else:
                        facets.append(dict(zip(('rowid', 'key', 'value'), row)))

            rows = self.run(f"SELECT r.record, f.annotations FROM kb_fact f JOIN {self.record} r ON r.kind = 'fact' AND r.id = f.fact_id WHERE f.annotations <> ''") if (
                'annotations' in self.reader.fields.get('kb_fact', {})) else ()
            for record, raw in rows:
                notes = public_annotations(raw)
                if notes:
                    texts[record] = json.dumps(notes, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                    _store_annotation_index(Rows(), record, 'fact', texts[record])
            self.facets = dict(quantities=json.dumps(quantities), facets=json.dumps(facets), annotations=json.dumps(texts))
        return self.facets

    # Matches

    def matched(self, text, runs, scored, name):
        """(query with rowid and score, its values) of the documents of a match. runs: the match names parts of three characters or more."""
        expression, phrases = parse_match(text, self.columns_named)
        self.scored = scored = scored and self.numbers is None
        distinct, values, counted = list(dict.fromkeys(phrases)), {}, None
        numbers = [distinct.index(phrase) for phrase in phrases]
        parts, counts = [], []
        if not self.stored and not runs:
            self.hold(distinct)
        for number, phrase in enumerate(distinct):
            query, more = self.held_rows(phrase, runs, f'{name}_{number}')
            parts.append(query)
            values.update(more)
        if not self.always(expression) and all(f'{name}_{number}_r' in values for number in range(len(distinct))):
            # The process holds the numbers of the records of each phrase, so the server gets the records of the match only.
            records = recorded(expression, [set(values[f'{name}_{number}_r']) for number in numbers])
            if not scored:
                return f'SELECT u.record AS rowid, 0.0::float8 AS score FROM unnest(%({name}_r)s::bigint[]) AS u(record)', {f'{name}_r': list(records)}
            counted = {number: len(values[f'{name}_{number}_r']) for number in range(len(distinct))}
            for number in counted:
                rows = [row for row in zip(values[f'{name}_{number}_r'], values[f'{name}_{number}_w']) if row[0] in records]
                values.update(zip((f'{name}_{number}_r', f'{name}_{number}_w'), map(list, zip(*rows)) if rows else ([], [])))
        one = lambda number: f'bool_or(p.phrase = {numbers[number]})'
        condition = '' if self.always(expression) else f' HAVING {holds(expression, one)}'
        counted = counted or {number: len(values[f'{name}_{number}_r']) for number in range(len(distinct)) if f'{name}_{number}_r' in values}
        given = dict(values)
        rows = self.union(distinct, parts, runs, values, name, range(len(distinct)))
        if not scored:
            return f'SELECT p.record AS rowid, 0.0::float8 AS score FROM ({rows}) AS p GROUP BY p.record{condition}', values
        documents, size = self.total(runs)
        simple = [phrase for phrase in distinct if self.stored and self.vocabulary and not runs and not phrase.begins and not phrase.columns and not phrase.first and len(index_words(phrase.text)) == 1]
        if simple:
            stored = dict(self.run(f'SELECT term, documents FROM {self.vocabulary} AS v WHERE term = ANY(%(words)s)',
                                   dict(words=[index_words(phrase.text)[0][:WORD_LENGTH] for phrase in simple])).fetchall())
        others = [number for number, phrase in enumerate(distinct) if phrase not in simple]
        others = [number for number in others if number not in counted]
        if others:
            asked = {key: value for key, value in given.items() if any(key.startswith(f'{name}_{number}_') for number in others)}
            query = self.union(distinct, parts, runs, asked, name, others)
            counted |= dict.fromkeys(others, 0) | dict(self.run(f'SELECT phrase, count(*) FROM ({query}) AS p GROUP BY phrase', asked).fetchall())
        for number, phrase in enumerate(distinct):
            found = counted[number] if number in counted else stored.get(index_words(phrase.text)[0][:WORD_LENGTH], 0)
            rarity = math.log((documents - found + 0.5) / (found + 0.5)) if documents >= found else 0
            counts.append(rarity if rarity > 0 else 1e-6)
        values[name + '_rarity'], values[name + '_mean'] = counts, size / documents if documents else 1.0
        values[name + '_order'] = numbers
        # FTS5 adds the parts of the phrases in the order of the match, and a repeated phrase counts again.
        repeated = len(phrases) > len(distinct)
        order = f'JOIN unnest(%({name}_order)s::integer[]) WITH ORDINALITY AS o(phrase, at) ON o.phrase = p.phrase' if repeated else ''
        score = (f'(%({name}_rarity)s::float8[])[p.phrase + 1] * ((p.weight * 2.2::float8) / (p.weight + 1.2::float8 * '
                 f"(0.25::float8 + 0.75::float8 * s.size::float8 / %({name}_mean)s::float8)))")
        # Without a stored size the server computes the sizes of the found records only.
        rows = f'WITH p AS MATERIALIZED ({rows}) '
        sizes = self.size_of[bool(runs)].replace('/*records*/', 'WHERE r.record IN (SELECT record FROM p)')
        if len(distinct) == 1 and not repeated:
            return f'{rows}SELECT p.record AS rowid, -1.0::float8 * ({score}) AS score FROM p JOIN {sizes} AS s ON s.record = p.record', values
        return (f"{rows}SELECT p.record AS rowid, -1.0::float8 * sum({score} ORDER BY {'o.at' if repeated else 'p.phrase'}) AS score "
                f'FROM p {order} JOIN {sizes} AS s ON s.record = p.record GROUP BY p.record{condition}'), values

    def union(self, phrases, parts, runs, values, name, numbers):
        """The rows (phrase, record, weight) of some phrases of a match, by their numbers. PostgreSQL plans one branch for each phrase, and the time of the plan grows
        with the third power of their count. A match of more than BRANCHES phrases reads all its single words, and all its held rows, in one branch each."""
        branch = lambda number: f'SELECT {number} AS phrase, record, weight FROM ({parts[number]}) AS q{number}'
        if len(numbers) <= BRANCHES:
            return ' UNION ALL '.join(map(branch, numbers))
        held = [number for number in numbers if f'{name}_{number}_r' in values]
        words = {} if runs else {number: word for number in numbers if number not in held and (word := self.single(phrases[number]))}
        rows = [branch(number) for number in numbers if number not in held and number not in words]
        if held:
            lists = [(values.pop(f'{name}_{number}_r'), values.pop(f'{name}_{number}_w')) for number in held]
            values.update({f'{name}_hp': [number for number, (records, _) in zip(held, lists) for _ in records], f'{name}_hr': [record for records, _ in lists for record in records],
                           f'{name}_hw': [weight for _, weights in lists for weight in weights]})
            rows.append(f'SELECT phrase, record, weight FROM unnest(%({name}_hp)s::integer[], %({name}_hr)s::bigint[], %({name}_hw)s::float8[]) AS h(phrase, record, weight)')
        for begins in (False, True):
            chosen = {number: word for number, word in words.items() if bool(phrases[number].begins) == begins}
            if not chosen:
                continue
            key = f"{name}_{'b' if begins else 'e'}"
            values.update({key + 'n': list(chosen), key + 'w': list(chosen.values())}, **({key + 'h': [word + END for word in chosen.values()]} if begins else {}))
            asked = f"unnest(%({key}n)s::integer[], %({key}w)s::text[]{f', %({key}h)s::text[]' if begins else ''}) AS a(phrase, word{', high' if begins else ''})"
            # OFFSET 0 makes one index scan for each word. PostgreSQL gives a join on a range of words the time of a read of all words.
            held_words = lambda rule: f'(SELECT record, weight FROM {self.word} WHERE {self.held_records} AND {rule} OFFSET 0) AS w'
            rows.append(f'SELECT a.phrase, w.record, sum(w.weight)::float8 AS weight FROM {asked} CROSS JOIN LATERAL '
                        f"{held_words('word >= a.word AND word < a.high' if begins else 'word = a.word')} GROUP BY 1, 2")
        return ' UNION ALL '.join(rows)

    def single(self, phrase):
        """The word of a phrase of one word in each column, or None. phrase() reads such a word without the texts."""
        words = index_words(phrase.text)
        return words[0][:WORD_LENGTH] if len(words) == 1 and not phrase.first and phrase.columns is None else None

    def hold(self, phrases, key=False):
        """Read the rows of all single words of a match with one statement. Each statement of a role with a row rule reads the visible records again."""
        asked = [(phrase, word) for phrase in phrases if (phrase, key) not in self.held and (word := self.single(phrase))]
        if len(asked) < 2:
            return
        rows = self.run(f'SELECT a.number, w.record, sum(w.weight)::float8 FROM unnest(%(low)s::text[], %(high)s::text[]) WITH ORDINALITY AS a(low, high, number) CROSS JOIN LATERAL '
                        f'(SELECT record, weight FROM {self.word} WHERE {self.held_records} AND word >= a.low AND word < a.high OFFSET 0) AS w GROUP BY 1, 2',
                        dict(low=[word for _, word in asked], high=[word + (END if phrase.begins else '\x01') for phrase, word in asked])).fetchall()
        held = [([], []) for _ in asked]
        for number, record, weight in rows:
            held[number - 1][0].append(record)
            held[number - 1][1].append(weight)
        self.held.update({(phrase, key): lists for (phrase, _), lists in zip(asked, held)})

    def held_rows(self, phrase, runs, name):
        """(query with record and weight, its values) of a phrase. A role with a row rule reads the rows of each phrase once in a call, because
        PostgreSQL looks at the record of each row."""
        if (phrase, runs) not in self.held:
            query, values = (self.part if runs else self.phrase)(phrase, name)
            if not self.stored and f'{name}_r' not in values:
                rows = self.run(query, values).fetchall()
                query, values = self.listed(name, [row[0] for row in rows], [row[1] for row in rows])
            if f'{name}_r' not in values:
                return query, values
            self.held[phrase, runs] = values[f'{name}_r'], values[f'{name}_w']
        return self.listed(name, *self.held[phrase, runs])

    @staticmethod
    def always(expression):
        """True when each document with one of the phrases meets the expression."""
        return isinstance(expression, int) or expression[0] == 'OR' and all(isinstance(part, int) for part in expression[1:])

    def phrase(self, phrase, name):
        """(query with record and weight, its values) of the documents with a phrase of the word index."""
        words = [word[:WORD_LENGTH] for word in index_words(phrase.text)]
        if not words:
            return 'SELECT NULL::bigint AS record, 0::float8 AS weight WHERE false', {}
        if len(words) == 1 and not phrase.first and phrase.columns is None:
            condition, values = self.one(words[0], phrase.begins, name)
            return f'SELECT record, sum(weight)::float8 AS weight FROM {self.word} WHERE {condition} GROUP BY record', values
        gap, literal = separator_class(), lambda word: ''.join(char if char.isalnum() or ord(char) > 127 else '\\' + char for char in word)
        start = f'^(?:{gap})?' if phrase.first else f'(?:^|(?<={gap[:-1]}))'
        end = '' if phrase.begins else f'(?:$|{gap[:-1]})'
        # A stored word of WORD_LENGTH characters can have lost its end.
        text = gap.join(literal(word) + (f'{gap[:-1].replace("[", "[^", 1)}*' if len(word) == WORD_LENGTH else '') for word in words)
        count = ' + '.join(f'{WEIGHTS[place]} * regexp_count({COLUMNS[place]}, %(count)s)' for place in (phrase.columns or range(len(COLUMNS))))
        # A phrase begins in a text with its first word. It ends in this text, or the text ends with its first words and the next text of the column goes on.
        condition, values = self.one(words[0], phrase.begins and len(words) == 1, name)
        held = f'SELECT w.record FROM {self.word} w WHERE {condition}'
        if len(words) > 1:
            # The pattern of all beginnings grows with the square of the count of words: 104 million characters for 200 words.
            most = min(len(words), PATTERN_WORDS)
            starts = '|'.join(gap.join(map(literal, words[:number])) for number in range(1, most))
            held = f'SELECT w.record FROM {self.word} w JOIN {self.text} t ON t.text_id = w.text_id WHERE w.{condition} AND t.text ~ %(start)s'
            values['start'] = f'{text if most == len(words) else gap.join(map(literal, words[:most]))}|(?:{starts}){gap[:-1]}*$' if max(map(len, words)) < WORD_LENGTH else ''
        if len(words) > PATTERN_WORDS:
            rows = self.run(f'SELECT rowid, {", ".join(COLUMNS)} FROM {self.columns_of(held)} AS f', values).fetchall()
            counted = [(row[0], float(sum(WEIGHTS[place] * times(phrase, row[1 + place]) for place in (phrase.columns or range(len(COLUMNS)))))) for row in rows]
            counted = [row for row in counted if row[1]]
            return self.listed(name, [row[0] for row in counted], [row[1] for row in counted])
        rows = self.run(f"SELECT * FROM (SELECT rowid, ({count})::float8 AS weight FROM {self.columns_of(held)} AS f) AS w WHERE weight > 0",
                        dict(values, count=f'(?={start}{text}{end})')).fetchall()
        return self.listed(name, [row[0] for row in rows], [row[1] for row in rows])

    @staticmethod
    def listed(name, records, weights):
        return f'SELECT * FROM unnest(%({name}_r)s::bigint[], %({name}_w)s::float8[]) AS u(record, weight)', {f'{name}_r': records, f'{name}_w': weights}

    def columns_of(self, records):
        """The five columns of the documents that a query names. The server reads the texts of these documents only."""
        return self.columns.replace('/*records*/', f'WHERE r.record IN ({records})')

    @staticmethod
    def one(word, begins, name):
        if begins:
            return f'word >= %({name}_a)s AND word < %({name}_b)s', {f'{name}_a': word, f'{name}_b': word + END}
        return f'word = %({name}_a)s', {f'{name}_a': word}

    def part(self, phrase, name):
        """(query with record and weight, its values) of the documents that hold a part of a text, for the runs of three characters.

        A part stands in a word of the vocabulary, so the server reads the texts of the records with such a word only. A trigram index gives a
        reader nothing: LIKE is not leakproof, so PostgreSQL uses no index for it under a row rule."""
        text, like = phrase.text, lambda part: '%' + re.sub(r'([\\%_])', r'\\\1', part) + '%'
        words = index_words(text) if self.stored else ()
        values = dict(part=like(max(text.split(), key=len, default=text)),
                      count='(?=' + ''.join(char if char.isalnum() or ord(char) > 127 else '\\' + char for char in text) + ')')
        if words:       # a stored word of WORD_LENGTH characters can have lost its end
            values['word'] = like(max(words, key=len)[:WORD_LENGTH])
            held = (f'SELECT record FROM {self.word} WHERE word = ANY(ARRAY(SELECT v.word FROM {self.place}kb_vocabulary v WHERE v.word LIKE %(word)s '
                    f'OR length(v.word) = {WORD_LENGTH}))')
        else:
            held = 'SELECT r.record FROM found t JOIN {} r ON r.kind = t.kind AND r.id = t.id AND r.revision = t.revision'.format(self.record)
        if ' ' in text:         # the part can go from one text of a column into the next one
            count = ' + '.join(f'{WEIGHTS[number]} * regexp_count({column}, %(count)s)' for number, column in enumerate(COLUMNS))
            query = f'SELECT rowid AS record, ({count})::float8 AS weight FROM {self.columns_of(held)} AS f'
        else:
            query = (f'SELECT r.record, sum(c.weight * regexp_count(t.text, %(count)s))::float8 AS weight FROM {self.text if words else "found"} t '
                     f'JOIN {self.record} r ON r.kind = t.kind AND r.id = t.id AND r.revision = t.revision JOIN (VALUES {FIELD_ROWS}) AS c(kind, field, place, weight) ON c.kind = t.kind AND c.field = t.field'
                     f"{f' WHERE t.text LIKE %(part)s AND r.record IN ({held})' if words else ''} GROUP BY r.record")
        found = '' if words else f'WITH found AS MATERIALIZED (SELECT kind, id, revision, field, text FROM {self.text} WHERE text LIKE %(part)s) '
        rows = self.run(f'{found}SELECT * FROM ({query}) AS w WHERE weight > 0', values).fetchall()
        return self.listed(name, [row[0] for row in rows], [row[1] for row in rows])

    # Reads that a file answers with its own index

    def equal_texts(self, text):
        """The (kind, ID, revision) of the records with a complete text that equals a normalized text."""
        return self.run(f'SELECT kind, id, nullif(revision, 0) FROM {self.text} WHERE text = %(text)s AND field = ANY(%(fields)s)', dict(text=text, fields=list(WHOLE_TEXTS))).fetchall()

    def texts(self, records):
        """{row number: the five columns} of some documents."""
        return {row[0]: tuple(row[1:]) for row in self.run(f"SELECT * FROM {self.columns_of('SELECT unnest(%(records)s::bigint[])')} AS f", dict(records=list(records)))}

    def near_words(self, word, distance, least=1):
        """[(word, its documents)] of the words that can be within distance edits of a word and stand in least documents or more, in their
        order. kb/search_index.py computes the exact distance."""
        if self.near is None:
            self.near = self.run("SELECT quote_ident(n.nspname) FROM pg_catalog.pg_extension e JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace "
                                 "WHERE e.extname = 'fuzzystrmatch' AND has_schema_privilege(n.oid, 'USAGE')").fetchone() or ()
        values = dict(first=len(word) - distance, last=len(word) + distance, word=word, most=2 * distance, least=least)
        near = ''
        if self.near and len(word) + distance <= 255:       # the function takes 255 characters, and an exchange of two letters counts as two edits
            near = f' AND CASE WHEN length(term) <= %(last)s THEN {self.near[0]}.levenshtein_less_equal(term, %(word)s, %(most)s) <= %(most)s END'
        condition = f'length(term) BETWEEN %(first)s AND %(last)s{near}'
        if self.stored:
            query = f'SELECT term, documents FROM {self.vocabulary} AS v WHERE documents >= %(least)s AND {condition}'
        else:       # the words of the visible texts; the row rule of kb_word would look at the text of each word
            query = (f'SELECT term, count(*) AS documents FROM (SELECT DISTINCT kind, id, revision, term FROM (SELECT kind, id, revision, unnest(CASE WHEN length(text) <= {VECTOR_LENGTH} '
                     f'THEN tsvector_to_array(words) ELSE kb_words(text) END) COLLATE "C" AS term FROM {self.text}) AS v WHERE {condition}) AS v GROUP BY term HAVING count(*) >= %(least)s')
        return self.run(query + ' ORDER BY term COLLATE "C"', values).fetchall()


def fill(reader):
    """Write the visible texts of a collection without a word index into the temporary tables of this call, with their counts."""
    texts, words, records, sizes, vocabulary, number = [], [], {}, {}, Counter(), 0
    for row in search_texts(reader.execute):
        number += 1
        record = records.setdefault((row.kind, row.id, row.revision), len(records) + 1)
        found, columns = index_words(row.text), FIELD_COLUMNS[row.kind][row.field]
        texts.append((*row[:4], row.place, row.revision, number, len(found)))
        weight = sum(WEIGHTS[column] for column in columns)
        words += [(word, record, number, count * weight) for word, count in Counter(word[:WORD_LENGTH] for word in found).items()]
        size = sizes.setdefault(record, [0, Counter()])
        size[0] += len(found) * len(columns)
        for column in columns:
            size[1][column] += len(row.text) + 1
    vocabulary.update(word for word, _ in {(word, record) for word, record, *_ in words})
    sizes = [(record, size, sum(max(length - 3, 0) for length in columns.values())) for record, (size, columns) in sizes.items()]
    for table, columns, rows in (
            ('kb_search_text', 'kind,id,field,text,place,revision,text_id,tokens', texts), ('kb_word_record', 'record,kind,id,revision', [(value, *key) for key, value in records.items()]),
            ('kb_word', 'word,record,text_id,weight', words), ('kb_word_size', 'record,size,runs', sizes), ('kb_vocabulary', 'word,documents', vocabulary.items()),
            ('kb_word_total', 'documents,size,runs', [(len(records), sum(row[1] for row in sizes), sum(row[2] for row in sizes))])):
        reader.copy_rows(f'pg_temp.{table}', columns, rows)


# The word index of a call for a collection without the tables above.
TEMPORARY = """
CREATE TEMP TABLE kb_search_text(kind text, id text COLLATE "C", field text, text text COLLATE "C", place integer, revision bigint, text_id bigint, tokens integer);
CREATE INDEX ON pg_temp.kb_search_text(kind, id);
CREATE TEMP TABLE kb_word_record(record bigint PRIMARY KEY, kind text, id text COLLATE "C", revision bigint, UNIQUE(kind, id, revision));
CREATE TEMP TABLE kb_word(word text COLLATE "C", record bigint, text_id bigint, weight integer);
CREATE INDEX ON pg_temp.kb_word(word, record);
CREATE TEMP TABLE kb_word_size(record bigint PRIMARY KEY, size bigint, runs bigint);
CREATE TEMP TABLE kb_vocabulary(word text COLLATE "C" PRIMARY KEY, documents bigint);
CREATE TEMP TABLE kb_word_total(documents bigint, size bigint, runs bigint);"""


# The case of kb/consult.py: its temporary tables, and the comparison of quantities with the exact factors of kb/units.py.

@cache
def case_text():
    """The temporary objects of a case, after the table active_fact with the columns of kb_fact."""
    import units
    rows = ', '.join("('{}', '{}', {}, {}, {}, {})".format(name.replace("'", "''"), dimension, factor.numerator, factor.denominator, offset.numerator, offset.denominator)
                     for name, (dimension, factor, offset) in units.UNITS.items())
    return """
CREATE FUNCTION pg_temp.next_row() RETURNS bigint LANGUAGE sql AS $$ SELECT coalesce(max(rowid), 0) + 1 FROM pg_temp.active_fact $$;
ALTER TABLE pg_temp.active_fact ALTER COLUMN rowid SET DEFAULT pg_temp.next_row();
CREATE UNIQUE INDEX ON pg_temp.active_fact(fact_id);
CREATE INDEX ON pg_temp.active_fact(subject, predicate);
CREATE INDEX ON pg_temp.active_fact(predicate, subject);
CREATE INDEX ON pg_temp.active_fact USING hash(object);
CREATE TEMP TABLE list_gap(subject text COLLATE "C", predicate text COLLATE "C", UNIQUE(subject, predicate));
CREATE TEMP TABLE list_node(node text COLLATE "C" PRIMARY KEY);
CREATE TEMP TABLE kb_unit(name text COLLATE "C" PRIMARY KEY, dimension text COLLATE "C", top numeric, bottom numeric, offset_top numeric, offset_bottom numeric);
INSERT INTO pg_temp.kb_unit VALUES """ + rows + r""";
CREATE FUNCTION pg_temp.quantity(value text, OUT dimension text, OUT top numeric, OUT bottom numeric) STABLE LANGUAGE plpgsql AS $$
DECLARE parts text[]; unit text; number numeric; known record;
BEGIN
  parts := regexp_match(btrim(value, E' \t\n\r\f\x0b'), '^([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,4})?)(.*)$');
  IF parts IS NULL OR parts[2] ~ '^[0-9]' THEN RETURN; END IF;
  unit := btrim(parts[2], E' \t\n\r\f\x0b');
  SELECT * INTO known FROM pg_temp.kb_unit u WHERE u.name = unit;
  IF unit <> '' AND parts[2] !~ '^\s' AND NOT FOUND THEN RETURN; END IF;
  number := parts[1]::numeric;
  IF known.name IS NULL THEN dimension := unit; top := number; bottom := 1; RETURN; END IF;
  dimension := known.dimension;
  top := number * known.top * known.offset_bottom + known.offset_top * known.bottom;
  bottom := known.bottom * known.offset_bottom;
END $$;
CREATE FUNCTION pg_temp.number_test(first text, sign text, second text) RETURNS boolean STABLE LANGUAGE plpgsql AS $$
DECLARE a record; b record; x numeric; y numeric;
BEGIN
  a := pg_temp.quantity(first); b := pg_temp.quantity(second);
  IF a.top IS NULL OR b.top IS NULL OR a.dimension <> b.dimension THEN RETURN false; END IF;
  x := a.top * b.bottom; y := b.top * a.bottom;
  RETURN CASE sign WHEN '<' THEN x < y WHEN '<=' THEN x <= y WHEN '>' THEN x > y WHEN '>=' THEN x >= y WHEN '=' THEN x = y WHEN '<>' THEN x <> y END;
END $$;
CREATE FUNCTION pg_temp.same_value(first text, second text) RETURNS boolean STABLE LANGUAGE plpgsql AS $$
DECLARE a record; b record;
BEGIN
  a := pg_temp.quantity(first); b := pg_temp.quantity(second);
  IF a.top IS NULL OR b.top IS NULL THEN RETURN first IS NOT DISTINCT FROM second; END IF;
  RETURN a.dimension = b.dimension AND a.top * b.bottom = b.top * a.bottom;
END $$;"""

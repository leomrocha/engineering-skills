"""The full-text tables of the page records and of the resources of a server collection.

A file has two full-text indexes beside its word index: discovery_fts for the pages (kb/discovery.sql) and resource_fts for the resources
(kb/resource_store.py). Each one has its own columns, weights and totals. PageIndex and ResourceIndex answer their statements on a server with
the same words and the same BM25 values.

kb_page_word holds each word of a page with its places, so a phrase needs no text. kb_page holds the count of the words of a page and the
character pairs of ngram_text as one run of letters. Both tables also hold the words of a resource, with the negative number of its row. Triggers
of the record tables write them, as the triggers of kb/discovery.sql write discovery_fts. The words of a resource come from three tables, so a
role that a row rule or an absent right limits reads no stored words of a resource: ResourceIndex computes them from its visible rows. A tsvector
holds 256 places for a word and 16,383 for a text, so it does not fit here. kb/RESOURCES.md, section "Prepare the server", describes the tables.
"""
from functools import cache
import re
import sqlite3
import unicodedata

from postgres_search import END, WORD_LENGTH, ServerIndex, parse_match, readable
from word_rules import index_words

COLUMNS = ('title', 'metadata_text', 'content', 'ngram_text')
WEIGHTS = (8, 2, 1, 0.2)        # BM25 of kb/discovery.py
SHIFT = 28                      # a place holds the number of its column above this bit
RESOURCES = ('resource_revision', 'resource_detail', 'source_statement')
SOURCES = ('discovery_record', *RESOURCES)


@cache
def folds():
    """({character: small form without its diacritic}, marks that stand in no word) of the tokenizer unicode61 with remove_diacritics 2, for the
    function kb_page_words that a writer gives to a collection. A reader asks the server for the words of a text.

    FTS5 itself gives the forms, because its tables come from another Unicode version than the ones of Python and of PostgreSQL."""
    db = sqlite3.connect(':memory:')
    try:
        db.execute("CREATE VIRTUAL TABLE page USING fts5(text, tokenize='unicode61 remove_diacritics 2')")
        db.execute("CREATE VIRTUAL TABLE word USING fts5vocab(page, 'instance')")
        codes = [code for code in range(0x41, 0x1F000) if not 0xd800 <= code < 0xe000 and (
            unicodedata.category(char := chr(code))[0] == 'M' or not char == char.lower() == char.casefold() == unicodedata.normalize('NFD', char))]
        db.executemany('INSERT INTO page(rowid, text) VALUES(?, ?)', ((code, f'a{chr(code)}b') for code in codes))
        forms, found = {}, {}
        for code, term in db.execute('SELECT doc, term FROM word ORDER BY doc, offset'):
            found.setdefault(code, []).append(term)
        for code, terms in found.items():
            if len(terms) == 1 and terms[0][1:-1] != chr(code):
                forms[chr(code)] = terms[0][1:-1]
        return {char: small for char, small in forms.items() if small}, ''.join(char for char, small in forms.items() if not small)
    finally:
        db.close()


def ranges(chars):
    """The characters as the inside of a bracket expression of a regular expression."""
    parts = []
    for code in sorted(map(ord, chars)):
        if parts and code == parts[-1][1] + 1:
            parts[-1][1] = code
        else:
            parts.append([code, code])
    text = lambda code: f'\\u{code:04x}' if code < 0x10000 else f'\\U{code:08x}'
    return ''.join(text(first) + ('' if first == last else '-' + text(last)) for first, last in parts)


def letters(words):
    """The character pairs of ngram_text as one text: 'ab bc cd xy' gives 'abcd xy'. A word that is no pair stands between marks."""
    text, before = [], ''
    for word in words:
        if len(word) != 2:
            text.append(' \x01' + ''.join(char + '\x01' for char in word))
        else:
            text.append(word[1] if len(before) == 2 and before[1] == word[0] else ' ' + word)
        before = word
    return ''.join(text)


# The five texts of each resource with their words, as rebuild_resource_index of kb/resource_store.py joins them.
RESOURCE_WORDS = """SELECT -r.rowid AS record, c.number, WORDS(c.text) AS words FROM REVISION r JOIN STATEMENT s ON s.statement_id = r.statement_id
      CROSS JOIN LATERAL (VALUES (0, r.title), (1, r.goal), (2, r.scope), (3, s.statement_text), (4, (SELECT string_agg(d.property_value, ' ' ORDER BY d.property_name)
        FROM DETAIL d WHERE d.resource_id = r.resource_id AND d.revision = r.revision))) AS c(number, text)"""
RESOURCE_SIZES = "SELECT record, sum(coalesce(cardinality(words), 0)) AS size, '' AS letters FROM part GROUP BY record"
RESOURCE_PLACES = """SELECT left(w.word, WORD_LENGTH) AS word, p.record, count(*) AS weight, array_agg(((p.number << SHIFT) + w.place)::integer ORDER BY p.number, w.place) AS places
    FROM part p CROSS JOIN LATERAL unnest(p.words) WITH ORDINALITY AS w(word, place) GROUP BY 1, 2"""


def resource_words(words, revision, statement, detail):
    """RESOURCE_WORDS with the names of the function and of the three tables, or with queries that give their rows."""
    names = dict(WORDS=words, REVISION=revision, STATEMENT=statement, DETAIL=detail)
    return re.sub('|'.join(names), lambda found: names[found[0]], RESOURCE_WORDS)


TABLES = """
CREATE TABLE {0}.kb_page(record bigint PRIMARY KEY, size bigint NOT NULL, letters text COLLATE "C" NOT NULL) WITH (parallel_workers = 4);
CREATE TABLE {0}.kb_page_word(word text COLLATE "C" NOT NULL, record bigint NOT NULL, weight integer NOT NULL, places integer[] NOT NULL, PRIMARY KEY(word, record));"""
FUNCTIONS = """
CREATE FUNCTION {0}.kb_page_words(text) RETURNS text[] IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  -- translate() compares each character with its whole list, so it reads the words with such a character only.
  SELECT CASE WHEN $1 ~ '[FOLDED]' THEN ARRAY(SELECT f.word FROM (SELECT CASE WHEN w.word ~ '[FOLDED]' THEN translate(w.word, 'SINGLE', 'SMALL') ELSE w.word END AS word, w.place
      FROM unnest({0}.kb_words(lower($1 COLLATE "C"))) WITH ORDINALITY AS w(word, place)) AS f WHERE f.word <> '' ORDER BY f.place)
    ELSE {0}.kb_words(lower($1 COLLATE "C")) END $$;
CREATE FUNCTION {0}.kb_letters(words text[]) RETURNS text IMMUTABLE STRICT PARALLEL SAFE LANGUAGE sql AS $$
  SELECT coalesce(string_agg(CASE WHEN length(word) <> 2 THEN ' ' || chr(1) || regexp_replace(word, '(.)', '\\1' || chr(1), 'gs')
      WHEN length(before) = 2 AND right(before, 1) = left(word, 1) THEN right(word, 1) ELSE ' ' || word END, '' ORDER BY place), '')
    FROM (SELECT word, place, lag(word) OVER (ORDER BY place) AS before FROM unnest(words) WITH ORDINALITY AS w(word, place)) AS w $$;
CREATE FUNCTION {0}.kb_page_add(records bigint[]) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO {0}.kb_page(record, size, letters)
    SELECT r.rowid, cardinality({0}.kb_page_words(r.title)) + cardinality({0}.kb_page_words(r.metadata_text)) + cardinality({0}.kb_page_words(r.content)) + cardinality(n.words),
      {0}.kb_letters(n.words) FROM {0}.discovery_record r CROSS JOIN LATERAL (SELECT {0}.kb_page_words(r.ngram_text) AS words OFFSET 0) AS n WHERE records IS NULL OR r.rowid = ANY(records);
  INSERT INTO {0}.kb_page_word(word, record, weight, places)
    SELECT left(w.word, WORD_LENGTH), r.rowid, sum(c.weight), array_agg(((c.number << SHIFT) + w.place)::integer ORDER BY c.number, w.place) FROM {0}.discovery_record r
      CROSS JOIN LATERAL (VALUES (0, 8, r.title), (1, 2, r.metadata_text), (2, 1, r.content)) AS c(number, weight, text)
      CROSS JOIN LATERAL unnest({0}.kb_page_words(c.text)) WITH ORDINALITY AS w(word, place)
      WHERE records IS NULL OR r.rowid = ANY(records) GROUP BY 1, 2;
END $$;
CREATE FUNCTION {0}.kb_resource_add(resources text[]) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  WITH part AS MATERIALIZED (""" + resource_words('{0}.kb_page_words', '{0}.resource_revision', '{0}.source_statement', '{0}.resource_detail') + """ WHERE resources IS NULL OR r.resource_id = ANY(resources)),
    page AS (INSERT INTO {0}.kb_page(record, size, letters) """ + RESOURCE_SIZES + """)
  INSERT INTO {0}.kb_page_word(word, record, weight, places) """ + RESOURCE_PLACES + """;
END $$;
CREATE FUNCTION {0}.kb_resource_change() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE resources text[]; gone bigint[];
BEGIN
  -- new_rows holds the removed rows of a DELETE. An UPDATE can move a row to another resource, so the resource of its earlier form changes too.
  IF TG_TABLE_NAME = 'source_statement' THEN
    SELECT array_agg(DISTINCT r.resource_id) INTO resources FROM {0}.resource_revision r WHERE r.statement_id IN (SELECT statement_id FROM new_rows UNION SELECT statement_id FROM old_rows);
  ELSIF TG_OP = 'UPDATE' THEN SELECT array_agg(resource_id) INTO resources FROM (SELECT resource_id FROM new_rows UNION SELECT resource_id FROM old_rows) AS n;
  ELSE SELECT array_agg(DISTINCT n.resource_id) INTO resources FROM new_rows n; END IF;
  IF resources IS NULL THEN RETURN NULL; END IF;
  SELECT array_agg(p.record) INTO gone FROM {0}.kb_page p WHERE p.record < 0 AND (p.record IN (SELECT -r.rowid FROM {0}.resource_revision r WHERE r.resource_id = ANY(resources))
    OR NOT EXISTS (SELECT 1 FROM {0}.resource_revision r WHERE -r.rowid = p.record));
  IF gone IS NOT NULL THEN
    DELETE FROM {0}.kb_page p WHERE p.record = ANY(gone);
    DELETE FROM {0}.kb_page_word p WHERE p.record = ANY(gone);
  END IF;
  PERFORM {0}.kb_resource_add(resources);
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.kb_page_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP IN ('UPDATE', 'DELETE') THEN
    DELETE FROM {0}.kb_page p USING old_rows o WHERE p.record = o.rowid;
    DELETE FROM {0}.kb_page_word p USING (SELECT DISTINCT left(w.word, WORD_LENGTH) AS word, o.rowid FROM old_rows o
      CROSS JOIN LATERAL (VALUES (o.title), (o.metadata_text), (o.content)) AS c(text) CROSS JOIN LATERAL unnest({0}.kb_page_words(c.text)) AS w(word)) AS g
      WHERE p.word = g.word AND p.record = g.rowid;
  END IF;
  IF TG_OP IN ('INSERT', 'UPDATE') THEN PERFORM {0}.kb_page_add(ARRAY(SELECT rowid FROM new_rows)); END IF;
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.kb_page_none() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  DELETE FROM {0}.kb_page p WHERE (p.record > 0) = (TG_TABLE_NAME = 'discovery_record');
  DELETE FROM {0}.kb_page_word p WHERE (p.record > 0) = (TG_TABLE_NAME = 'discovery_record');
  RETURN NULL;
END $$;
CREATE FUNCTION {0}.kb_pages_open() RETURNS boolean STABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c
  WHERE c.relnamespace = (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = {1}) AND c.relname = ANY(ARRAY[SOURCES])
    AND (c.relkind NOT IN ('r', 'p') OR row_security_active(c.oid) OR NOT has_table_privilege(c.oid, 'SELECT'))) $$;"""
RESOURCE_TRIGGERS = ''.join(f"""
CREATE OR REPLACE TRIGGER kb_page_{event.lower()} AFTER {event} ON {{0}}.{table} REFERENCING {dict(INSERT='NEW TABLE AS new_rows', UPDATE='OLD TABLE AS old_rows NEW TABLE AS new_rows', DELETE='OLD TABLE AS new_rows')[event]} FOR EACH STATEMENT EXECUTE FUNCTION {{0}}.kb_resource_change();"""
                            for table in RESOURCES for event in ('INSERT', 'UPDATE', 'DELETE') if (table, event) not in (('source_statement', 'INSERT'), ('source_statement', 'DELETE'))) + '''
CREATE OR REPLACE TRIGGER kb_page_truncate AFTER TRUNCATE ON {0}.resource_revision FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_page_none();'''
TRIGGERS = """
CREATE OR REPLACE TRIGGER kb_page_insert AFTER INSERT ON {0}.discovery_record REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_page_change();
CREATE OR REPLACE TRIGGER kb_page_update AFTER UPDATE ON {0}.discovery_record REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_page_change();
CREATE OR REPLACE TRIGGER kb_page_delete AFTER DELETE ON {0}.discovery_record REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_page_change();
CREATE OR REPLACE TRIGGER kb_page_truncate AFTER TRUNCATE ON {0}.discovery_record FOR EACH STATEMENT EXECUTE FUNCTION {0}.kb_page_none();"""


def schema_text():
    """The tables and the functions of a new collection schema. {0} is the schema, and {1} its name as a text."""
    return TABLES + functions_text()


def functions_text():
    single, marks = folds()
    single = {char: small for char, small in single.items() if char > '\x7f'}         # lower() of the collation C gives the letters of ASCII
    text = FUNCTIONS
    for name, value in (('FOLDED', ranges(''.join(single) + marks)), ('SINGLE', ''.join(single) + marks), ('SMALL', ''.join(single.values())), ('WORD_LENGTH', str(WORD_LENGTH)), ('SHIFT', str(SHIFT)),
                        ('SOURCES', ','.join(f"'{name}'" for name in SOURCES))):
        text = text.replace(name, value)
    return text


def visible(tables):
    """{table: the condition of a row for a role that a row rule or an absent right limits}. Such a role reads the words of the visible pages and no words of
    a resource, because one row can hold words of several rows of the record tables."""
    seen = (f"(SELECT {readable('discovery_record')}) AND EXISTS (SELECT 1 FROM {{0}}.discovery_record v WHERE v.rowid = TABLE.record)" if 'discovery_record' in tables else 'false')
    return {table: f'TABLE.record > 0 AND {seen}'.replace('TABLE', table) for table in ('kb_page', 'kb_page_word')}


def fill_pages(session, tables):
    """Write the words of all pages of a collection, and then the triggers that keep them, in the transaction of the caller."""
    from postgres_writer import form, quoted
    schema, pages, resources = quoted(session.schema), 'discovery_record' in tables, set(RESOURCES) <= set(tables)
    if not pages and not resources:
        return
    session.run('TRUNCATE kb_page, kb_page_word')
    key = session.one("SELECT conname::text FROM pg_constraint WHERE conrelid='kb_page_word'::regclass AND contype='p'")
    session.run(form('ALTER TABLE {}.kb_page_word DROP CONSTRAINT {}', schema, quoted(key)))
    for held, function, triggers in ((pages, 'kb_page_add', TRIGGERS), (resources, 'kb_resource_add', RESOURCE_TRIGGERS)):
        if held:
            session.run(f'SELECT {function}(NULL)')
            session.run(form(triggers, schema))
    session.run(form('ALTER TABLE {}.kb_page_word ADD PRIMARY KEY(word, record)', schema))
    session.run('ANALYZE kb_page, kb_page_word')


def earlier_triggers(session):
    """True for a collection whose trigger leaves the words of a moved row at its earlier resource, and whose row rule shows words of hidden rows."""
    source = session.one("SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname=%s AND p.proname='kb_resource_change'", [session.schema])
    return source is not None and 'old_rows' not in source


def renew_resources(session, tables):
    """Give such a collection the present functions and triggers, and write the words of its resources again."""
    from postgres_writer import form, quoted
    from psycopg import sql
    schema = quoted(session.schema)
    session.run(form(functions_text().replace('CREATE FUNCTION', 'CREATE OR REPLACE FUNCTION'), schema, sql.Literal(session.schema)))
    if set(RESOURCES) <= set(tables):
        session.run(form(RESOURCE_TRIGGERS, schema))
        session.run('DELETE FROM kb_page WHERE record < 0')
        session.run('DELETE FROM kb_page_word WHERE record < 0')
        session.run('SELECT kb_resource_add(NULL)')


class PageIndex(ServerIndex):
    """discovery_fts of a server collection. held_records: the condition of its rows in the page tables."""

    full, columns_named, weights, held_records = {'discovery_fts': False}, COLUMNS, WEIGHTS, 'record > 0'

    def __init__(self, reader, stored):
        """stored: no row rule limits this role."""
        self.reader, self.place, self.stored, self.numbers, self.handler = reader, '', stored, None, None
        self.word, self.page = self.read_tables()
        self.totals, self.held, self.translated, self.relations, self.words = {}, {}, {}, {}, {}
        self.vocabulary, self.scored = None, True
        self.size_of = {False: f'(SELECT record, size FROM {self.page} WHERE {self.held_records})'}

    def read_tables(self):
        """(words, sizes): the names of the tables, or queries that give their rows."""
        return 'kb_page_word', 'kb_page'

    def learn(self, texts):
        """Keep the words of the texts of a match as the page index holds them. The server folds the letters, and an ASCII text needs no statement."""
        self.words.update((text, index_words(text.lower())) for text in texts if text.isascii())
        asked = [text for text in dict.fromkeys(texts) if text not in self.words]
        if asked:
            rows = self.run('SELECT kb_page_words(a.text) FROM unnest(%(texts)s::text[]) WITH ORDINALITY AS a(text, number) ORDER BY a.number', dict(texts=asked)).fetchall()
            self.words.update(zip(asked, (row[0] for row in rows)))

    def matched(self, text, runs, scored, name):
        self.learn([phrase.text for phrase in parse_match(text, self.columns_named)[1]])
        return super().matched(text, runs, scored, name)

    def total(self, runs=False):
        if runs not in self.totals:
            self.totals[runs] = tuple(int(value or 0) for value in self.run(f'SELECT count(*), sum(size) FROM {self.page} WHERE {self.held_records}').fetchone())
        return self.totals[runs]

    def held_rows(self, phrase, runs, name):
        return super().held_rows(phrase, runs or not self.scored, name)

    def single(self, phrase):
        words = self.words[phrase.text]
        return words[0][:WORD_LENGTH] if len(words) == 1 and not phrase.first and phrase.columns != (3,) else None

    def hold(self, phrases):
        super().hold(phrases, not self.scored)
        asked = [phrase for phrase in phrases if (phrase, True) not in self.held and self.columns_named is COLUMNS and phrase.columns == (3,) and self.words[phrase.text]]
        if self.scored or len(asked) < 2:
            return
        rows = self.run(f'SELECT a.number, array_agg(p.record) FROM (SELECT record, letters FROM {self.page} WHERE {self.held_records} OFFSET 0) AS p '
                        'JOIN unnest(%(texts)s::text[]) WITH ORDINALITY AS a(text, number) ON strpos(p.letters, a.text) > 0 GROUP BY 1',
                        dict(texts=[self.run_of(phrase) for phrase in asked])).fetchall()
        found = dict(rows)
        for number, phrase in enumerate(asked, 1):
            records = found.get(number, [])
            self.held[phrase, True] = records, [float(self.weights[3])] * len(records)

    def run_of(self, phrase):
        """The character pairs of a phrase of ngram_text as a part of kb_page.letters."""
        words = self.words[phrase.text]
        return letters(words)[len(words[0]) == 2:]

    def part(self, phrase, name):       # held_rows asks for an unscored match with this name
        return self.phrase(phrase, name)

    def phrase(self, phrase, name):
        """(query with record and weight, its values) of the pages with a phrase. The places of its words follow each other in one column."""
        words = [word[:WORD_LENGTH] for word in self.words[phrase.text]]
        if not words:
            return 'SELECT NULL::bigint AS record, 0::float8 AS weight WHERE false', {}
        if self.columns_named is COLUMNS and phrase.columns == (3,):
            text = self.run_of(phrase)
            count = "regexp_count(letters, %({0}_c)s)".format(name) if self.scored else '1'
            values = {f'{name}_t': text}
            if self.scored:
                values[f'{name}_c'] = '(?=' + ''.join(char if char.isalnum() or ord(char) > 127 else f'\\x{ord(char):02x}' for char in text) + ')'
            return f'SELECT record, ({self.weights[3]} * {count})::float8 AS weight FROM {self.page} WHERE {self.held_records} AND strpos(letters, %({name}_t)s) > 0', values
        values, aliases = {}, {}
        for place, word in enumerate(words[:-1] if phrase.begins else words):
            aliases.setdefault(word, (f'w{len(aliases)}', []))[1].append(place)
        if len(words) == 1 and not phrase.first:
            condition, values = self.one(words[0], phrase.begins, name)
            return f'SELECT record, sum(weight)::float8 AS weight FROM {self.word} WHERE {self.held_records} AND {condition} GROUP BY record', values
        tables, conditions = [], []
        for number, (word, (alias, places)) in enumerate(aliases.items()):
            values[f'{name}_{alias}'] = word
            own = f'{alias}.word = %({name}_{alias})s'
            tables.append(f'{self.word} {alias}' + (f' ON {alias}.record = w0.record AND {own}' if number else ''))
            if not number:
                first = f'w0.{self.held_records} AND {own}'
            conditions += [f's.place + {place} = ANY({alias}.places)' for place in places if number or place]
        if phrase.begins:
            condition, more = self.one(words[-1], True, f'{name}_z')
            values.update(more)
            if not tables:
                tables, first = [f'(SELECT record, unnest(places) AS place FROM {self.word} WHERE {self.held_records} AND {condition}) w0'], 'true'
            else:
                conditions.append(f'EXISTS (SELECT 1 FROM {self.word} z WHERE z.record = w0.record AND z.{condition.replace(" AND word", " AND z.word")} '
                                  f'AND s.place + {len(words) - 1} = ANY(z.places))')
        if phrase.first:
            conditions.append(f's.place & {2 ** SHIFT - 1} = 1')
        source = 'LATERAL (SELECT w0.place)' if len(words) == 1 and phrase.begins else 'LATERAL unnest(w0.places)'
        weight = f'CASE s.place >> {SHIFT} ' + ' '.join(f'WHEN {number} THEN {weight}' for number, weight in enumerate(self.weights)) + ' END'
        return (f"SELECT w0.record, sum({weight})::float8 AS weight FROM {' JOIN '.join(tables)} CROSS JOIN {source} AS s(place) "
                f"WHERE {' AND '.join([first, *conditions])} GROUP BY w0.record"), values


class ResourceIndex(PageIndex):
    """resource_fts of a server collection. Its records have the negative row number of resource_revision."""

    full, columns_named, weights, held_records = {'resource_fts': False}, ('title', 'goal', 'scope', 'source_text', 'detail'), (1,) * 5, 'record < 0'

    def __init__(self, reader, stored):
        super().__init__(reader, stored)
        self.source = f"(SELECT f.score AS rank, r.resource_id, r.revision FROM ({{}}) AS f JOIN {reader.relation('resource_revision', True)} r ON r.rowid = -f.rowid)"

    def read_tables(self):
        """A role with a row rule or an absent right gets the words of its visible rows. The stored words of a resource hold the words of its hidden rows too."""
        if self.stored:
            return super().read_tables()
        part = resource_words('kb_page_words', *(self.reader.relation(name, True) for name in ('resource_revision', 'source_statement', 'resource_detail')))
        return (f"(WITH part AS MATERIALIZED ({part}) {RESOURCE_PLACES.replace('WORD_LENGTH', str(WORD_LENGTH)).replace('SHIFT', str(SHIFT))})", f'(WITH part AS MATERIALIZED ({part}) {RESOURCE_SIZES})')

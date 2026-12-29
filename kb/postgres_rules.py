"""The rules that relate to the found records of a server collection: their stored word pairs, the row rules of these pairs and the comparison in SQL.

kb/rule_search.py defines the relation of a rule and a record, the words of a text and the order of the rules. For a file the process keeps the
word pairs of each rule. For a server collection the tables below hold them: kb_rule_text has one row for each text of a rule or of a statement
that states a rule, and kb_rule_pair names the texts of each pair. The writer changes both tables in the transaction of the records. A pair and
a word stand there as a number of 64 bits, the start of their SHA-256 digest. titled: the title of the document makes this statement a rule.
A reader receives the rules of its page only.
"""
from collections import Counter, defaultdict
import hashlib
import json
import math

# The relations of a rule and a record in the order of their ranks.
RELATIONS = ('stored link', 'term of the pattern', 'one passage', 'shared words', 'word of the title', 'one word')
RULE_TABLES = ('kb_rule_text', 'kb_rule_pair')
TEXT_COLUMNS = ('kind', 'id', 'version', 'origin', 'place', 'titled', 'pairs', 'words')
# A row rule or an absent right on one of these tables hides a text of a rule.
SOURCES = ('source_statement', 'document_section', 'src_source_passage', 'kb_inference_rule', 'kb_rule_exception')
PAGE = 20_000

TABLES = """
CREATE TABLE {0}.kb_rule_text(text_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, id text COLLATE "C" NOT NULL,
  version bigint NOT NULL, origin text NOT NULL, place bigint NOT NULL, titled boolean NOT NULL, pairs bigint[] NOT NULL, words bigint[] NOT NULL, UNIQUE(kind, id, version, origin, place));
CREATE TABLE {0}.kb_rule_pair(pair bigint NOT NULL, text_id bigint NOT NULL, PRIMARY KEY(pair, text_id));
CREATE INDEX kb_rule_pair_text ON {0}.kb_rule_pair(text_id);
CREATE FUNCTION {0}.kb_rules_open() RETURNS boolean STABLE PARALLEL SAFE LANGUAGE sql AS $$ SELECT NOT EXISTS (SELECT 1 FROM pg_catalog.pg_class c
  WHERE c.relnamespace = (SELECT oid FROM pg_catalog.pg_namespace WHERE nspname = {1}) AND c.relname = ANY(ARRAY[SOURCES])
    AND (c.relkind NOT IN ('r', 'p') OR row_security_active(c.oid) OR NOT has_table_privilege(c.oid, 'SELECT'))) $$;
""".replace('SOURCES', ','.join(f"'{name}'" for name in SOURCES))


def visible(tables):
    """{table: the condition of a row for a role that a row rule or an absent right limits}. A text needs its rule and the row that gave it."""
    from postgres_search import readable
    right = lambda *names: ' AND '.join(f'(SELECT {readable(name)})' for name in names)
    rule = '{0}.kb_inference_rule v WHERE v.rule_id = kb_rule_text.id AND v.version = kb_rule_text.version'
    cases = []
    if {'source_statement', 'document_section'} <= set(tables):
        cases.append(f"WHEN 'statement' THEN {right('source_statement')} AND CASE kb_rule_text.origin WHEN 'own' THEN EXISTS (SELECT 1 FROM {{0}}.source_statement v "
                     f"WHERE v.statement_id = kb_rule_text.id) ELSE {right('document_section')} AND EXISTS (SELECT 1 FROM {{0}}.source_statement v "
                     'JOIN {0}.document_section s ON s.section_id = v.section_id WHERE v.statement_id = kb_rule_text.id) END')
    if {'kb_inference_rule', 'kb_rule_exception', 'src_source_passage'} <= set(tables):
        cases.append(f"WHEN 'rule' THEN {right('kb_inference_rule')} AND CASE kb_rule_text.origin WHEN 'own' THEN EXISTS (SELECT 1 FROM {rule}) "
                     f"WHEN 'locator' THEN {right('src_source_passage')} AND EXISTS (SELECT 1 FROM {rule} AND EXISTS (SELECT 1 FROM {{0}}.src_source_passage p "
                     f"WHERE p.passage_id = v.passage_id)) ELSE {right('kb_rule_exception')} AND EXISTS (SELECT 1 FROM {rule} AND EXISTS (SELECT 1 FROM {{0}}.kb_rule_exception x "
                     'WHERE x.rule_id = v.rule_id AND x.version = v.version AND x.position = kb_rule_text.place)) END')
    return dict(kb_rule_text=f"CASE kb_rule_text.kind {' '.join(cases)} ELSE false END" if cases else 'false',
                kb_rule_pair='false')


def number(*words):
    """The number of a word or of a pair of words."""
    return int.from_bytes(hashlib.sha256('\n'.join(words).encode()).digest()[:8], 'big', signed=True)


# The texts of the rules

def rule_texts(run, only=None):
    """The rows of kb_rule_text. run executes SQL of SQLite. only: {'statement': IDs, 'rule': IDs}; without it the function reads each record in pages."""
    import rule_search as rules
    from postgres_search import id_pages
    tables = {row[0] for row in run("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()}

    def row(kind, ident, version, origin, place, texts, titled=False):
        sequences = [sequence for text in texts for sequence in rules._subject_words(text or '')]
        words = {word for sequence in sequences for word, _ in sequence}
        if words:
            yield kind, ident, version, origin, place, titled, sorted(number(*pair) for pair in rules._pairs(sequences)), sorted(map(number, words))

    def pages(kind, table, key):
        if only is None:
            return id_pages(run, table, key)
        ids = sorted(only.get(kind, ()))
        return (ids[place:place + PAGE] for place in range(0, len(ids), PAGE))

    if 'source_statement' in tables:
        for page in pages('statement', 'source_statement', 'statement_id'):
            for ident, kind, text, locator, title in run(
                    'SELECT t.statement_id,t.statement_kind,t.statement_text,s.locator,d.title FROM source_statement t LEFT JOIN document_section s ON s.section_id=t.section_id '
                    'LEFT JOIN document_edition e ON e.edition_id=s.edition_id LEFT JOIN source_document d ON d.document_id=e.document_id '
                    'WHERE t.statement_id IN (SELECT value FROM json_each(?))', (json.dumps(page),)).fetchall():
                if kind in rules.RULE_KINDS or rules.RULE_TITLE.search(title or ''):
                    yield from row('statement', ident, 0, 'own', 0, [text], kind not in rules.RULE_KINDS)
                    yield from row('statement', ident, 0, 'locator', 0, [locator], kind not in rules.RULE_KINDS)
    if {'kb_inference_rule', 'kb_rule_exception', 'src_source_passage'} <= tables:
        for page in pages('rule', 'kb_inference_rule', 'rule_id'):
            chosen = 'IN (SELECT value FROM json_each(?))'
            for ident, version, condition, action, locator in run(
                    "SELECT r.rule_id,r.version,r.condition,r.action,p.locator FROM kb_inference_rule r LEFT JOIN src_source_passage p ON p.passage_id=r.passage_id "
                    f"WHERE r.kind IN ('case','kb') AND r.rule_id {chosen}", (json.dumps(page),)).fetchall():
                yield from row('rule', ident, version, 'own', 0, [condition, action])
                yield from row('rule', ident, version, 'locator', 0, [locator])
            for ident, version, place, text in run(
                    "SELECT x.rule_id,x.version,x.position,x.description FROM kb_rule_exception x JOIN kb_inference_rule r ON r.rule_id=x.rule_id AND r.version=x.version "
                    f"WHERE r.kind IN ('case','kb') AND x.rule_id {chosen}", (json.dumps(page),)).fetchall():
                yield from row('rule', ident, version, 'exception', place, [text])


def changed_rules(db, changes):
    """{'statement': IDs, 'rule': IDs} of the rules whose texts can differ, for the rows (table, key) of kb_change."""
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()}
    values = lambda table, column: {key[column] for name, key in changes if name == table and key.get(column)}

    def linked(table, column, parent, ids):
        return {row[0] for row in db.execute(f'SELECT {column} FROM {table} WHERE {parent} IN (SELECT value FROM json_each(?))',
                                             (json.dumps(sorted(ids)),)).fetchall()} if ids and table in tables else set()
    editions = values('document_edition', 'edition_id') | linked('document_edition', 'edition_id', 'document_id', values('source_document', 'document_id'))
    sections = values('document_section', 'section_id') | linked('document_section', 'section_id', 'edition_id', editions)
    return dict(statement=values('source_statement', 'statement_id') | linked('source_statement', 'statement_id', 'section_id', sections),
                rule=values('kb_inference_rule', 'rule_id') | values('kb_rule_exception', 'rule_id') |
                linked('kb_inference_rule', 'rule_id', 'passage_id', values('src_source_passage', 'passage_id')))


PAIRS = 'INSERT INTO kb_rule_pair(pair, text_id) SELECT DISTINCT unnest(pairs), text_id FROM kb_rule_text'


def fill_rules(session, rows):
    """Write the texts of each rule in the transaction of the caller."""
    from postgres_writer import quoted
    session.run('TRUNCATE kb_rule_text, kb_rule_pair')
    session.parts(quoted('kb_rule_text'), TEXT_COLUMNS, rows)
    session.run(PAIRS + ' ORDER BY 1, 2')
    session.run('ANALYZE kb_rule_text')
    session.run('ANALYZE kb_rule_pair')


def write_changed(session, run, only):
    """Write the texts of the changed rules again, in the transaction of the caller."""
    from postgres_writer import quoted
    chosen = [[kind for kind, ids in only.items() for _ in ids], [ident for ids in only.values() for ident in ids]]
    if not chosen[0] or session.one("SELECT to_regclass(quote_ident(%s) || '.kb_rule_text')", [session.schema]) is None:
        return
    # text_id also marks the new rows: each one stands after the last row of the texts before.
    session.run('WITH gone AS (DELETE FROM kb_rule_text t USING unnest(%s::text[], %s::text[]) AS c(kind, id) WHERE t.kind = c.kind AND t.id = c.id RETURNING t.text_id) '
                'DELETE FROM kb_rule_pair p USING gone WHERE p.text_id = gone.text_id', chosen)
    session.parts(quoted('kb_rule_text'), TEXT_COLUMNS, rule_texts(run, only))
    session.run(PAIRS + ' t JOIN unnest(%s::text[], %s::text[]) AS c(kind, id) ON t.kind = c.kind AND t.id = c.id', chosen)


# The comparison with the found records

NO_RULE = 'SELECT NULL::text AS kind, NULL::text AS id, NULL::bigint AS version WHERE false'
PAIR_TEXTS = 'kb_rule_pair k JOIN kb_rule_text n ON n.text_id = k.text_id WHERE k.pair = ANY(%(keys)s)'
# A row rule holds for each row of a table. A role with a row rule reads the pairs in the rows of the texts, so PostgreSQL looks at each text one time.
SHOWN_PAIR_TEXTS = 'kb_rule_text n CROSS JOIN LATERAL unnest(n.pairs) AS k(pair) WHERE n.pairs && %(keys)s::bigint[] AND k.pair = ANY(%(keys)s)'
WORD_TEXTS = 'kb_rule_text n CROSS JOIN LATERAL unnest(n.words) AS k(pair) WHERE n.words && %(keys)s::bigint[] AND k.pair = ANY(%(keys)s)'


class Comparison:
    """The comparison of the rules of a server collection with the found records of one reply (related_rules of kb/rule_search.py).

    A rule is (kind, ID, version), and a statement has the version 0. The server compares the numbers of the words, and a record
    is its place in found."""

    def __init__(self, reader, stopped):
        self.reader, self.stopped = reader, stopped
        name = reader.relation
        source = ('LEFT JOIN {} s ON s.section_id = {{0}}.section_id LEFT JOIN {} e ON e.edition_id = s.edition_id LEFT JOIN {} d ON d.document_id = e.document_id'
                  .format(*map(name, ('document_section', 'document_edition', 'source_document'))))
        self.active = f"{name('kb_inference_rule')} r"
        # The two parts of the general rules: (kind, tables, ID, version, condition).
        self.parts = [('rule', f"{self.active} LEFT JOIN {name('src_source_passage')} p ON p.passage_id = r.passage_id {source.format('p')}",
                       'r.rule_id', 'r.version::bigint', "r.kind IN ('case', 'kb') AND r.status = 'active'"),
                      ('statement', f"{name('source_statement')} t {source.format('t')}", 't.statement_id', '0::bigint',
                       '(t.statement_kind = ANY(%(rule_kinds)s) OR d.document_id = ANY(%(rule_documents)s))')]
        from file_cache import file_value
        self.facts = file_value(reader, 'rule_facts', lambda _: self.count(), across_calls=True)
        self.values = dict(rule_kinds=self.facts['kinds'], rule_documents=self.facts['rule_documents'])
        self.total = sum(self.facts['documents'].values())
        # The writer keeps the texts of a rule with another status or without an activation. A row rule can hide the title that makes a statement a rule.
        _, tables, key, _, condition = self.parts[1]
        self.valid = ("CASE n.kind WHEN 'rule' THEN EXISTS (SELECT 1 FROM {} WHERE r.rule_id = n.id AND r.version = n.version AND r.status = 'active') ELSE {} END".format(
            self.active, f'NOT n.titled OR EXISTS (SELECT 1 FROM {tables} WHERE {key} = n.id AND {condition})' if reader.limited else 'true'))
        self.written, self.held = {}, NO_RULE

    def rows(self, query, **values):
        return [tuple(row) for row in self.reader.fetch(query, {**getattr(self, 'values', {}), **values}).fetchall()]

    def count(self):
        """The counts that each comparison needs: the rules of each document, the terms of the patterns and the rows without a kind. It holds no text of a rule."""
        from rule_search import RULE_KINDS, RULE_TITLE, _subject_words, unread_rows
        titled = [ident for ident, title in self.rows(f"SELECT document_id, title FROM {self.reader.relation('source_document')} d") if RULE_TITLE.search(title or '')]
        values = dict(rule_kinds=list(RULE_KINDS), rule_documents=titled)
        documents, titles = Counter(), defaultdict(list)
        for _, tables, _, _, condition in self.parts:
            for ident, title, rules in self.rows(f'SELECT d.document_id, d.title, count(*) FROM {tables} WHERE {condition} GROUP BY 1, 2 ORDER BY 1, 2', **values):
                documents[ident, title] += rules
        for key in documents:
            for word in {word for sequence in _subject_words(key[1] or '') for word, _ in sequence}:
                titles[word].append(key)
        patterns = self.rows(f"SELECT r.rule_id, r.version, r.body_pattern FROM {self.active} WHERE r.kind IN ('case', 'kb') AND r.status = 'active' "
                             "AND r.body_pattern <> '' ORDER BY 1, 2")
        _, tables, key, _, condition = self.parts[1]
        (without, example), = self.rows(f"SELECT count(*), min({key}) FROM {tables} WHERE coalesce(t.statement_kind, '') = '' AND ({condition}) IS NOT TRUE", **values)
        terms, unread = unread_rows([(('rule', ident, version), ident, pattern) for ident, version, pattern in patterns], without, example)
        return dict(documents=dict(documents), titles=dict(titles), kinds=list(RULE_KINDS), rule_documents=titled, terms=terms, unread=unread)

    def compared(self, asked, source, rank, written):
        """The WITH part of a statement whose table rel(rec, records, kind, id, version, rank, points, places, weights) holds the words that a record and a rule share.
        None for records without a word. source gives the numbers of the texts n in k.pair. places and weights hold the shared words.

        asked: {(number, close) of each word in their order: the places of the records with these words}. rel gives such records one time, with their count."""
        rows = [(records[0], len(records), place, key, close) for words, records in asked.items() for place, (key, close) in enumerate(words)]
        self.written, self.held = written, f'SELECT n.kind, n.id, n.version FROM {source}' if rows else NO_RULE
        if not rows:
            return None
        self.values.update(zip(('recs', 'sizes', 'places', 'numbers', 'close'), map(list, zip(*rows))), keys=sorted({row[3] for row in rows}), total=self.total)
        return f"""WITH held AS MATERIALIZED (SELECT DISTINCT k.pair, n.kind, n.id, n.version FROM {source} AND {self.valid}),
            weight AS (SELECT pair, ln(1 + %(total)s::float8 / count(*)) AS weight FROM held GROUP BY pair),
            asked AS (SELECT a.*, w.weight FROM unnest(%(recs)s::bigint[], %(sizes)s::bigint[], %(places)s::bigint[], %(numbers)s::bigint[], %(close)s::boolean[])
              AS a(rec, records, place, key, close) JOIN weight w ON w.pair = a.key),
            rel AS (SELECT a.rec, a.records, h.kind, h.id, h.version, {rank} AS rank, sum(a.weight ORDER BY a.place) AS points, array_agg(a.place ORDER BY a.place) AS places,
              array_agg(a.weight ORDER BY a.place) AS weights
              FROM held h JOIN asked a ON a.key = h.pair GROUP BY a.rec, a.records, h.kind, h.id, h.version)"""

    def related(self, found, term, shown, limit):
        import rule_search as rules
        shown = set(shown) | {('statement', record['statement_id']) for kind, _, record in found if kind == 'passage' and record.get('statement_id') and record.get('summary')}
        asked = {word for sequence in rules._subject_words(term or '') for word, _ in sequence}
        pairs, singles, titled, read = defaultdict(list), defaultdict(list), {}, 0
        written, words = {}, {}
        for rec, (kind, _, record) in enumerate(found if self.total else ()):
            if self.stopped():
                break
            read += 1
            sequences = rules.subject_of(kind, record)
            own = rules._pairs(sequences)
            pairs[tuple((number(*pair), not asked.isdisjoint(pair)) for pair in own)].append(rec)
            written[rec] = list(own.values())
            own = {item[0]: item[1] for sequence in sequences for item in sequence}
            singles[tuple((number(word), False) for word in own)].append(rec)
            words[rec] = list(own.values())
            points, shared = Counter(), defaultdict(list)
            for word, name in own.items():
                for key in self.facts['titles'].get(word, ()):
                    points[key] += math.log(1 + len(self.facts['documents']) / len(self.facts['titles'][word]))
                    shared[key].append(name)
            for key, value in points.items():
                before = titled.get(key, (0, '', 0, 0))
                titled[key] = (*((value, '; '.join(sorted(shared[key])), rec) if value > before[0] else before[:3]), before[3] + 1)
        self.values['shown'] = [f'{kind} {ident}' for kind, ident in shown]
        named, relations = self.named(found[:read]), Counter()
        self.values['named'] = [' '.join(map(str, rule)) for rule in named]
        for kind in ('rule', 'statement'):
            self.values[f'named_{kind}'], self.values[f'version_{kind}'] = [rule[1] for rule in named if rule[0] == kind], [rule[2] for rule in named if rule[0] == kind]
        cte = self.compared(pairs, SHOWN_PAIR_TEXTS if self.reader.limited else PAIR_TEXTS, 'CASE WHEN bool_or(a.close) THEN 2 ELSE 1 END', written)
        left = lambda: None if limit is None else max(0, limit - len(rows))
        rows = [row for row in self.best_of(named, pairs, cte) if row[2][:2] not in shown]
        relations.update(row[5] for row in rows)
        rows += self.first(cte, left(), relations, 'shared words')
        rows += self.of_titles(titled, left(), relations)
        if not relations:
            rows = self.first(self.compared(singles, WORD_TEXTS, '-1', words), limit, relations, 'one word')
        rows.sort(key=lambda row: (-row[0], -row[1], row[2]))
        relations = Counter({name: relations[name] for name in RELATIONS if relations[name]})
        return self.shaped(found, rows[:limit], titled), dict(
            rules=self.total, records=len(found), records_read=read if self.total else len(found), missing=[], unread=self.facts['unread'], relations=relations)

    def named(self, found):
        """{rule: {record: (rank, own points, name, reason)}} of the relations that are no shared words: one passage, a term of a pattern and a stored link."""
        from rule_search import COMMON_PREDICATES
        result, passages, statements = defaultdict(dict), defaultdict(list), defaultdict(list)
        for rec, (kind, ident, record) in enumerate(found):
            passages[ident if kind == 'passage' else record.get('passage_id')].append(rec)
            if kind in ('statement', 'passage'):
                statements[ident if kind == 'statement' else record.get('statement_id')].append(rec)
        passages.pop(None, None), statements.pop(None, None)
        # A later relation of one record and one rule replaces the earlier one, as in the comparison of a file.
        for ident, rule, version in self.rows(f"SELECT r.passage_id, r.rule_id, r.version FROM {self.active} WHERE r.passage_id = ANY(%(ids)s) AND r.kind IN ('case', 'kb') "
                                              "AND r.status = 'active'", ids=list(passages)) if passages else ():
            for rec in passages[ident]:
                result['rule', rule, version][rec] = 3, 0, 'one passage', f'The rule and the {found[rec][0]} {found[rec][1]} come from the passage {ident}.'
        for rec, (kind, ident, record) in enumerate(found):
            for name in ('subject', 'predicate', 'object') if kind == 'fact' else ():
                if name == 'predicate' and str(record.get(name)).startswith(COMMON_PREDICATES):
                    continue
                known = self.facts['terms'].get(record.get(name), ())
                for rule in known:
                    result[rule][rec] = 4, math.log(1 + self.total / len(known)), 'term of the pattern', (
                        f'The pattern of the rule reads {record[name]}, the {name} of the fact {ident}.')
        links = self.rows(f"SELECT x.subject_id, x.predicate, x.object_id FROM {self.reader.relation('statement_relationship')} x "
                          'WHERE x.subject_id = ANY(%(ids)s) OR x.object_id = ANY(%(ids)s) ORDER BY 1, 2, 3', ids=list(statements)) if statements else ()
        _, tables, key, _, condition = self.parts[1]
        general = {row[0] for row in self.rows(f'SELECT {key} FROM {tables} WHERE {key} = ANY(%(ids)s) AND {condition}',
                                               ids=list({ident for one, _, other in links for ident in (one, other)}))} if links else ()
        for one, predicate, other in links:
            for start, rule in ((one, other), (other, one)):
                for rec in statements.get(start, ()) if rule in general else ():
                    result['statement', rule, 0][rec] = 5, 0, 'stored link', f'A stored link {predicate} connects the rule and the {found[rec][0]} {found[rec][1]}.'
        return result

    def best_of(self, named, asked, cte):
        """The rows of the rules of named(). A record adds the points of its shared words, and a record with shared words only counts too."""
        same = {records[0]: records for records in asked.values()}
        shared = defaultdict(dict)
        for rec, _, kind, ident, version, rank, points, places, weights in self.rows(
                cte + " SELECT * FROM rel WHERE (kind || ' ' || id || ' ' || version) = ANY(%(named)s)") if named and cte else ():
            for each in same[rec]:
                shared[kind, ident, version][each] = rank, points, 'shared words', (places, weights)
        rows = []
        for rule, records in named.items():
            both = {rec: (rank, own + shared[rule].get(rec, (0, 0))[1], name, reason) for rec, (rank, own, name, reason) in records.items()}
            both = {**shared[rule], **both}
            rec = min(both, key=lambda rec: (-both[rec][0], -both[rec][1], rec))
            rank, points, name, reason = both[rec]
            rows.append((rank, points, rule, rec, len(both), name, reason))
        return rows

    def first(self, cte, limit, relations, name):
        """The first rules with shared words, each with its best record. relations gets the count of all of them."""
        rows = self.rows(cte + """, best AS (SELECT DISTINCT ON (kind, id, version) *, sum(records) OVER (PARTITION BY kind, id, version)::bigint AS related FROM rel
              WHERE (kind || ' ' || id) <> ALL(%(shown)s) AND (kind || ' ' || id || ' ' || version) <> ALL(%(named)s) ORDER BY kind, id, version, rank DESC, points DESC, rec),
            total AS (SELECT count(*) AS rules FROM best)
            SELECT t.rules, b.rec, b.kind, b.id, b.version, b.rank, b.points, b.places, b.weights, b.related FROM total t
              LEFT JOIN (SELECT * FROM best ORDER BY rank DESC, points DESC, kind, id, version LIMIT %(limit)s) b ON true""", limit=limit) if cte else ()
        if rows and rows[0][0]:
            relations[name] += rows[0][0]
        return [(rank, points, (kind, ident, version), rec, records, name, (places, weights)) for _, rec, kind, ident, version, rank, points, places, weights, records in rows if kind]

    def taken(self, kind):
        """The query with id and version of the rules of one kind that the reply shows or that have another relation than the title of their document."""
        shown = ("SELECT r.rule_id, r.version::bigint FROM {} WHERE 'rule ' || r.rule_id = ANY(%(shown)s)".format(self.active) if kind == 'rule' else
                 "SELECT substr(s, 11), 0 FROM unnest(%(shown)s::text[]) AS s WHERE starts_with(s, 'statement ')")
        return (f"SELECT h.id COLLATE \"C\" AS id, h.version FROM ({self.held}) AS h WHERE h.kind = '{kind}' UNION ALL {shown} "
                f"UNION ALL SELECT * FROM unnest(%(named_{kind})s::text[], %(version_{kind})s::bigint[])")

    def of_titles(self, titled, limit, relations):
        """The rules of the documents whose title shares a word with a record, without the rules that have another relation."""
        groups, rows = defaultdict(dict), []
        for (document, _), value in titled.items():
            groups[value[0]][document] = value
        count = sum(self.further({key[0] for key in titled}).values())
        if count:
            relations['word of the title'] += count
        for points in sorted(groups, reverse=True) if count else ():
            for kind, tables, key, version, condition in self.parts:
                left = None if limit is None else limit - len(rows)
                for document, ident, number_ in self.rows(
                        f'SELECT d.document_id, {key}, {version} FROM {tables} WHERE d.document_id = ANY(%(documents)s) AND {condition} '
                        f'AND NOT EXISTS (SELECT 1 FROM ({self.taken(kind)}) AS x WHERE x.id = {key} AND x.version = {version}) '
                        'ORDER BY 2, 3 LIMIT %(left)s', documents=list(groups[points]), left=left) if left is None or left > 0 else ():
                    value, words, rec, records = groups[points][document]
                    rows.append((0, value, (kind, ident, number_), rec, records, 'word of the title', words))
        return rows

    def further(self, documents):
        """{document: count of its rules without another relation that the reply does not show}."""
        result = Counter()
        for (document, _), count in self.facts['documents'].items() if documents else ():
            if document in documents:
                result[document] += count
        for kind, tables, key, version, condition in self.parts if documents else ():
            result.subtract(dict(self.rows(f'SELECT d.document_id, count(*) FROM {tables} WHERE d.document_id = ANY(%(documents)s) AND {condition} '
                                           f'AND ({key}, {version}) IN ({self.taken(kind)}) GROUP BY 1', documents=list(documents))))
        return result

    def shaped(self, found, rows, titled):
        """The complete rules of the page, with the relation and its reason."""
        import rule_search as rules
        read = lambda _, sql, values=(): self.reader.execute(sql, values).fetchall()
        chosen = ' IN (SELECT value FROM json_each(?))'
        idents = {kind: (json.dumps(sorted({row[2][1] for row in rows if row[2][0] == kind})),) for kind in ('rule', 'statement')}
        records = {('statement', row['id'], 0): row for row in rules.statement_rows(read, 't.statement_id' + chosen, idents['statement'])} if rows else {}
        records.update({('rule', row['id'], row['version']): row for row in rules.rule_rows(read, 'rule_id' + chosen, idents['rule'])} if rows else {})
        for row in records.values():
            row.pop('pattern', None)
        rules.name_replaced(self.reader, list(records.values()))
        rows = [row for row in rows if row[2] in records]       # plain SQL can delete a record and leave its words
        further = self.further({records[row[2]].get('document_id') for row in rows} - {key[0] for key in titled} - {None})
        result = []
        for rank, points, rule, rec, count, name, reason in rows:
            kind, ident, _ = found[rec]
            if name in ('shared words', 'one word'):
                words = [(-weight if name == 'shared words' else 0, self.written[rec][place]) for place, weight in zip(*reason)]
                reason = f'The rule and the {kind} {ident} share the words: {"; ".join(word for _, word in sorted(words))}.'
            elif name == 'word of the title':
                reason = f'The title of the rule document and the {kind} {ident} share the words: {reason}.'
            row = {key: item for key, item in records[rule].items() if item not in (None, '', [])}
            if further.get(row.get('document_id')):
                row['further_rules_of_document'] = further[row['document_id']]
            result.append((-rank, -points, dict(row, relation=name, reason=reason, record=dict(kind=kind, id=ident), related_records=count)))
        return result


def related_rules(reader, found, term, shown, stopped, limit):
    """The result of related_rules of kb/rule_search.py with the first rules up to limit, or None for a collection without the tables above."""
    if not set(RULE_TABLES) <= reader.fields.keys():
        return None
    return Comparison(reader, stopped).related(found, term, shown, limit)

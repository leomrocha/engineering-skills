"""Evaluation of the rules over the facts of one date. kb/reasoning.py and kb/consult.py use it.

The facts of the date are rows of the temporary table active_fact (open_facts). A row number rises with each new fact.
Evaluation keeps for each rule the last row number that the rule has read. A later evaluation of the rule joins only the
facts above that number with all facts (semi-naive evaluation), so each combination of facts is read one time.

A rule with a pattern is compiled here for each evaluation. The compiled join starts at the pattern with the fewest
facts, or at the new facts. A rule with a pattern that no fact meets does not run. A rule with a hand-written SELECT
runs again on all facts when a predicate that it reads has a new fact.

Order. Strata run in ascending order. In stratum S, the rules of every stratum up to S run until no rule adds a fact.
Of the proofs that one evaluation of one rule finds for a fact, the first in text order of the premises stays. The
result depends on the facts and the rules only, and not on the join order of the database engine.
"""
from decimal import Decimal, InvalidOperation
import json
import re
import sqlite3

from fact_attestations import OCCURRENCE_PREFIX
from relational import identity as _identity
import units

MAX_ROUNDS = 10000
MANY = 20  # a join starts at the new facts unless another pattern has this many times fewer facts
# Version of the evaluation. It enters the digest of a run (reasoning.rule_digest). A change that can give another
# conclusion or another proof raises it, so that a run of the earlier evaluation counts as stale.
EVALUATION = 2
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, 'SQLITE_RECURSIVE', 33)}
SAME = 'owl:sameAs'
VIOLATION = 'kb:violates'
# Rules that conclude an identity because a property allows one value, or because two subjects share a value.
ONE_VALUE_RULES = ('owl2rl:prp-fp', 'owl2rl:cls-maxc2', 'owl2rl:cls-maxqc3', 'owl2rl:cls-maxqc4')
SHARED_VALUE_RULES = ('owl2rl:prp-ifp', 'owl2rl:prp-key')
NUMERIC = tuple('xsd:' + name for name in (
    'decimal', 'integer', 'double', 'float', 'int', 'long', 'short', 'byte', 'nonNegativeInteger', 'positiveInteger',
    'nonPositiveInteger', 'negativeInteger', 'unsignedInt', 'unsignedLong', 'unsignedShort', 'unsignedByte')) + ('cdt:ucum',)
NUMBER = re.compile(r'\s*[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?\s*\Z')
# Tables that a rule body must read through active_fact only (validity dates apply there).
FACT_TABLES = {'kb_fact', 'kb_fact_trace', 'kb_fact_premise'}
FACT_COLUMNS = 'fact_id,subject,predicate,object,object_kind,datatype,language,origin,annotations'
# The transitive rules have a hand-written SELECT that reads all pairs. These patterns state the same conclusions.
TRANSITIVE = {
    'owl2rl:scm-sco': ([['?a', 'rdfs:subClassOf', '?b'], ['?b', 'rdfs:subClassOf', '?c']], ['?a', 'rdfs:subClassOf', '?c']),
    'owl2rl:scm-spo': ([['?a', 'rdfs:subPropertyOf', '?b'], ['?b', 'rdfs:subPropertyOf', '?c']],
                       ['?a', 'rdfs:subPropertyOf', '?c']),
    'owl2rl:prp-trp': ([['?p', 'rdf:type', 'owl:TransitiveProperty'], ['?a', '?p', '?b'], ['?b', '?p', '?c']], ['?a', '?p', '?c']),
}


def number(text):
    """The exact number of a text, or None for a text that is no finite number."""
    try:
        return Decimal(text.strip()) if NUMBER.match(text) else None
    except InvalidOperation:
        return None


def number_test(left, operator, right):
    """1 when both texts are numbers or quantities of one dimension and the comparison holds, else 0. It is exact.

    '1.2 km' is greater than '900 m'. '80 degC' has no order to '80' or to '80 kg'."""
    return int(units.compare(str(left), operator, str(right)) is True)


def fact_id(subject, predicate, obj, kind='entity', datatype=None, language=None):
    """Fact identity. Datatype and language enter the identity only when one of them is set."""
    if datatype is None and language is None:
        return _identity('fact', subject, predicate, obj, kind)
    return _identity('fact', subject, predicate, obj, kind, datatype, language)


def register(db):
    db.create_function('fact_id', -1, fact_id, deterministic=True)
    db.create_function('number_test', 3, number_test, deterministic=True)


def read_only(action, *_):
    return sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY


def rule_only(action, table, _column, _database, source):
    """Authorizer of a rule body: read-only, and the fact tables only through active_fact."""
    if action not in READ_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ and table in FACT_TABLES and source is None:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def run_rule(db, sql):
    db.set_authorizer(rule_only)
    try:
        return db.execute(sql).fetchall()
    finally:
        db.set_authorizer(None)


# Pattern compiler. A pattern is a list of triples; a term that starts with '?' is a variable.
def _is_var(term):
    return isinstance(term, str) and term.startswith('?')


def _literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def _compile(body, head, negated=(), filters=()):
    """The parts of the SELECT of a pattern: (columns, conditions). Pattern i of body has the alias t<i>.

    body: list of [s, p, o], [s, p, o, kind] or [s, p, o, literal, datatype]; head: [s, p, o] or [s, p, o, kind];
    negated: list of pattern groups; each group becomes one NOT EXISTS (an exception);
    filters: list of [left, operator, right]. '=' and '<>' compare the stored text. '<', '<=', '>' and '>=' compare
    numbers: a variable needs an object with a numeric datatype (NUMERIC), and a constant is a number or a text with a
    number and a unit of kb/units.py, for example "80 degC". Two dimensions do not compare: such a filter does not hold.
    A variable used as a subject or predicate, or as the head subject, binds only to entity objects.
    """
    if not body:
        raise ValueError('rule body needs at least one pattern')
    if not head or len(head) < 3:
        raise ValueError('rule head needs subject, predicate and object')

    def scan(patterns, prefix, scope, where):
        object_uses = []
        for j, triple in enumerate(patterns):
            if len(triple) not in (3, 4, 5):
                raise ValueError('a pattern has 3, 4 or 5 terms')
            alias = f'{prefix}{j}'
            for term, column in zip(triple[:3], ('subject', 'predicate', 'object')):
                ref = f'{alias}.{column}'
                if not _is_var(term):
                    where.append(f'{ref}={_literal(term)}')
                elif term in scope:
                    where.append(f'{ref}={scope[term][0]}')
                    if column == 'object' and scope[term][1] == 'object':
                        where.append(f'{alias}.object_kind={scope[term][2]}.object_kind')
                else:
                    scope[term] = (ref, column, alias)
                if _is_var(term) and column == 'object':
                    object_uses.append((term, alias))
                elif _is_var(term):
                    entity_vars.add(term)
            kind = triple[3] if len(triple) >= 4 else (None if _is_var(triple[2]) else 'entity')
            if kind not in (None, 'entity', 'literal'):
                raise ValueError('object kind must be entity or literal')
            if kind:
                where.append(f"{alias}.object_kind='{kind}'")
            if len(triple) == 5:
                datatype = triple[4]
                if kind != 'literal' or not isinstance(datatype, str) or not datatype.strip() or _is_var(datatype):
                    raise ValueError('typed patterns require a literal and a fixed datatype')
                where.append(f"{alias}.datatype={_literal(datatype)} AND {alias}.language IS NULL")
        return object_uses

    binding, where, entity_vars = {}, [], set()
    uses = scan(body, 't', binding, where)
    for term in head[:3]:
        if _is_var(term) and term not in binding:
            raise ValueError('unbound head variable ' + term)
    if _is_var(head[0]):
        entity_vars.add(head[0])
    if _is_var(head[1]):
        entity_vars.add(head[1])
    for left, op, right in filters:
        if op in ('<', '<=', '>', '>='):
            sides = []
            for x in (left, right):
                if _is_var(x):
                    ref, column, alias = binding[x]
                    if column != 'object':
                        raise ValueError('a numeric condition needs an object variable')
                    where.append(f"{alias}.object_kind='literal' AND {alias}.datatype IN ({','.join(map(_literal, NUMERIC))})")
                    sides.append(ref)
                elif type(x) in (int, float):
                    sides.append(_literal(repr(x)))
                elif units.known(x):
                    sides.append(_literal(x))
                else:
                    raise ValueError(f'a numeric condition needs a number, or a number with a unit of kb/units.py: {x!r}')
            where.append(f"number_test({sides[0]},'{op}',{sides[1]})")
            continue
        if op not in ('=', '<>'):
            raise ValueError('unsupported filter operator')
        terms = [binding[x][0] if _is_var(x) else _literal(x) for x in (left, right)]
        where.append(f'{terms[0]}{op}{terms[1]}')
    for term, alias in uses:
        if term in entity_vars:
            where.append(f"{alias}.object_kind='entity'")
    body_entities = set(entity_vars)
    for g, group in enumerate(negated):
        inner_scope, inner_where = dict(binding), []
        for term, alias in scan(group, f'n{g}_', inner_scope, inner_where):
            if term in entity_vars:
                inner_where.append(f"{alias}.object_kind='entity'")
        entity_vars.intersection_update(body_entities)
        tables = ','.join(f'active_fact n{g}_{j}' for j in range(len(group)))
        where.append(f'NOT EXISTS(SELECT 1 FROM {tables} WHERE {" AND ".join(inner_where) or "1"})')
    out = [binding[x][0] if _is_var(x) else _literal(x) for x in head[:3]]
    datatype = language = 'NULL'
    if len(head) == 4:
        out_kind = _literal(head[3])
    elif _is_var(head[2]):
        ref, column, alias = binding[head[2]]
        out_kind = f'{alias}.object_kind' if column == 'object' else "'entity'"
        if column == 'object':
            datatype, language = f'{alias}.datatype', f'{alias}.language'
    else:
        out_kind = "'entity'"
    premises = ','.join(f't{i}.fact_id' for i in range(len(body)))
    return (f'{out[0]} AS subject,{out[1]} AS predicate,{out[2]} AS object,{out_kind} AS object_kind,'
            f'json_array({premises}) AS premises,{datatype} AS datatype,{language} AS language', where)


def compile_pattern(body, head, negated=(), filters=()):
    """Compile triple patterns into one SELECT over active_fact. _compile describes the arguments."""
    columns, where = _compile(body, head, negated, filters)
    tables = ','.join(f'active_fact t{i}' for i in range(len(body)))
    return f'SELECT DISTINCT {columns} FROM {tables} WHERE {" AND ".join(where) or "1"}'


def stored_fact_id(db, terms):
    """Select the existing row by its typed RDF tuple, independently of its ID."""
    rows = db.execute("""SELECT fact_id FROM kb_fact
        WHERE subject=? AND predicate=? AND object=? AND object_kind=?
          AND datatype IS ? AND language IS ? LIMIT 2""", terms).fetchall()
    if len(rows) > 1:
        raise ValueError('cannot resolve a rule conclusion to one stored typed fact')
    return rows[0][0] if rows else None


def drop_facts(db):
    """Remove the temporary active_fact, which is a table (open_facts) or a view."""
    for kind, in db.execute("SELECT type FROM temp.sqlite_schema WHERE name='active_fact'").fetchall():
        db.execute(f'DROP {kind} temp.active_fact')


def open_facts(db, as_of, derived='1=0', later='1=0'):
    """Create the temporary table active_fact with the facts of the date as_of. Result: the row count before later.

    derived is the SQL condition of the derived facts to include. later is the condition of the facts that go behind the
    others, so that a rule can read them as new facts."""
    drop_facts(db)
    date = _literal(as_of)
    valid = f'(valid_from IS NULL OR valid_from<={date}) AND (valid_until IS NULL OR valid_until>{date})'
    db.execute(f"""CREATE TEMP TABLE active_fact AS SELECT * FROM main.kb_fact WHERE
        subject NOT GLOB '{OCCURRENCE_PREFIX}*' AND predicate NOT GLOB '{OCCURRENCE_PREFIX}*'
        AND (object_kind='literal' OR object NOT GLOB '{OCCURRENCE_PREFIX}*')
        AND ((origin='asserted' AND {valid}) OR (origin='derived' AND ({derived})))
        ORDER BY ({later}),fact_id""")
    db.execute('CREATE UNIQUE INDEX temp.active_fact_id ON active_fact(fact_id)')
    db.execute('CREATE INDEX temp.active_fact_terms ON active_fact(subject,predicate,object,object_kind)')
    db.execute('CREATE INDEX temp.active_fact_object ON active_fact(predicate,object,subject,object_kind)')
    db.execute('CREATE INDEX temp.active_fact_value ON active_fact(object)')
    return db.execute(f'SELECT count(*) FROM active_fact WHERE NOT ({later})').fetchone()[0]


def add_facts(db, rows):
    """Add new facts to active_fact. rows: (fact ID, subject, predicate, object, kind, datatype, language, origin, annotations)."""
    db.executemany(f'INSERT INTO temp.active_fact({FACT_COLUMNS}) VALUES(?,?,?,?,?,?,?,?,?)', rows)


def patterns_of(db, rules):
    """{(rule ID, version): pattern} of the rules that have a pattern."""
    stored = {(rule_id, version): json.loads(text) for rule_id, version, text in db.execute(
        'SELECT rule_id,version,body_pattern FROM kb_inference_rule WHERE body_pattern IS NOT NULL')}
    result = {}
    for rule_id, version, kind, *_ in rules:
        if (rule_id, version) in stored:
            result[rule_id, version] = stored[rule_id, version]
        elif kind == 'owl2rl' and rule_id in TRANSITIVE:
            body, head = TRANSITIVE[rule_id]
            result[rule_id, version] = dict(body=[[*triple, 'entity'] for triple in body], head=head, negated=[], filters=[])
    return result


class _Rule:
    """One rule with the row number up to which it has read the facts (seen)."""

    def __init__(self, rule, pattern, seen):
        self.rule_id, self.version, _, self.stratum, _, self.head_predicate, self.sql = rule
        self.seen, self.body = seen, None
        if pattern:
            self.columns, self.where = _compile(**pattern)
            self.conclusion = re.sub(r'json_array\([^()]*\) AS premises', "'[]' AS premises", self.columns)
            # A term is None for a variable.
            self.body = [tuple(None if _is_var(term) else term for term in triple[:3]) for triple in pattern['body']]
            self.names = [{term for term in triple[:3] if _is_var(term)} for triple in pattern['body']]
        else:
            fixed = re.findall(r"\bpredicate\s*=\s*'([^']+)'", self.sql)
            # Without a fixed predicate for each use of active_fact, each new fact can matter.
            mentions = len(re.findall(r'(?<!\bAS )\bpredicate\b', self.sql))
            uses = len(re.findall(r'\bactive_fact\b', self.sql))
            self.reads = set(fixed) if len(fixed) == mentions and len(fixed) >= uses else None
            self.needs = set(LIST_START.findall(self.sql))


# The list predicate at the start of a rule body that walks RDF lists (kb/owl2rl.py _members).
LIST_START = re.compile(r"FROM active_fact o WHERE o\.predicate='([^']+)'")


class Evaluation:
    """Run rules over the table active_fact to the fixed point.

    new maps the ID of each derived fact to (subject, predicate, object, kind, datatype, language, premises, rule ID,
    version, round). shared holds the held identities of SHARED_VALUE_RULES as {(x, y): (rule ID, version, premises)}.
    blocked holds the fact IDs that no rule may add. seen is the row number up to which the facts hold no new
    conclusion for a rule; read_all names the rules that read all facts. other_proof(fact ID, premises, rule ID, version)
    receives each further proof that the evaluation meets, with the premises as JSON text. While brief is true, a pattern
    rule gives each conclusion one time and without its premises, for a caller that needs no proof of these facts.
    """

    def __init__(self, db, rules, identity='hold', blocked=(), seen=0, read_all=(), other_proof=None):
        self.db, self.identity, self.blocked, self.other_proof = db, identity, blocked, other_proof
        patterns = patterns_of(db, rules)
        self.rules = [_Rule(rule, patterns.get((rule[0], rule[1])), 0 if rule[0] in read_all else seen) for rule in rules]
        self.new, self.shared, self.rounds, self.last, self.brief = {}, {}, 0, 0, False
        self.known = set()
        # ids maps the typed triple of each fact to its ID, twice holds the triples of two stored rows, and notes holds
        # the annotations of the stored rows that are not active.
        self.ids, self.twice, self.notes = {}, set(), {}
        # Fact counts and the last row number, by predicate and by predicate with object.
        self.count, self.latest = {}, {}
        for row, fid, *terms in db.execute(
                'SELECT rowid,fact_id,subject,predicate,object,object_kind,datatype,language FROM active_fact ORDER BY rowid'):
            self._note(row, fid, tuple(terms))
        # The stored conclusions give their IDs in one read. Each other conclusion takes one read (_resolve).
        for fid, note, *terms in db.execute("SELECT fact_id,annotations,subject,predicate,object,object_kind,datatype,language "
                                            "FROM main.kb_fact WHERE origin='derived'"):
            if self.ids.setdefault(tuple(terms), fid) != fid:
                self.twice.add(tuple(terms))
            if note:
                self.notes[fid] = note

    def _note(self, row, fid, terms):
        self.known.add(fid)
        self.last = row
        if self.ids.setdefault(terms, fid) != fid:
            self.twice.add(terms)
        _, predicate, obj, *_ = terms
        for key in (predicate, (predicate, obj)):
            self.count[key] = self.count.get(key, 0) + 1
            self.latest[key] = row

    def add(self, fid, terms, origin='derived', annotations=None):
        """Add one fact, for example an observation. A known fact stays as it is."""
        if fid in self.known:
            return
        add_facts(self.db, [(fid, *terms, origin, annotations)])
        self._note(self.last + 1, fid, tuple(terms))

    def _resolve(self, terms):
        """The ID of a typed triple: the ID of its stored row, else the computed ID."""
        fid = fact_id(*terms)
        if terms in self.twice and fid in self.known:
            return fid
        rows = self.db.execute('''SELECT fact_id,annotations FROM kb_fact WHERE subject=? AND predicate=? AND object=?
            AND object_kind=? AND datatype IS ? AND language IS ? LIMIT 2''', terms).fetchall()
        if len(rows) > 1:
            raise ValueError('cannot resolve a rule conclusion to one stored typed fact')
        if rows:
            # An asserted fact outside its dates keeps its annotations when a rule derives it.
            fid, self.notes[fid] = rows[0][0], rows[0][1]
        elif self.db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (fid,)).fetchone():
            raise ValueError('generated rule conclusion ID belongs to a different stored fact')
        self.ids[terms] = fid
        return fid

    def _key(self, triple):
        _, predicate, obj = triple
        return None if predicate is None else predicate if obj is None else (predicate, obj)

    def _size(self, triple):
        key = self._key(triple)
        size = len(self.known) if key is None else self.count.get(key, 0)
        return min(size, 1 + size // 100) if triple[0] is not None else size

    def _select(self, rule, start, new=None, earlier=()):
        """The SELECT that joins from pattern start to the other patterns, the patterns with bound terms first.

        Pattern new reads the new facts only, and each pattern of earlier reads the other facts, so that no combination
        of facts occurs in the SELECT of two new patterns."""
        order, rest, bound = [start], [i for i in range(len(rule.body)) if i != start], set(rule.names[start])
        while rest:
            best = min(rest, key=lambda i: (not rule.names[i] & bound, -sum(term is not None for term in rule.body[i])
                                            - len(rule.names[i] & bound), self._size(rule.body[i]), i))
            rest.remove(best)
            order.append(best)
            bound |= rule.names[best]
        tables = ' CROSS JOIN '.join(f'active_fact t{i}' for i in order)
        where = ([] if new is None else [f't{new}.rowid>?1', *(f't{i}.rowid<=?1' for i in earlier)]) + rule.where
        return f'SELECT {"DISTINCT " + rule.conclusion if self.brief else rule.columns} FROM {tables} WHERE {" AND ".join(where) or "1"}'

    def _found(self, rule):
        """The rows of one rule that use a fact above rule.seen."""
        if rule.body is None:
            if any(name not in self.count for name in rule.needs):
                return []
            if rule.seen and rule.reads is not None and all(self.latest.get(name, 0) <= rule.seen for name in rule.reads):
                return []
            return run_rule(self.db, rule.sql)
        sizes = [self._size(triple) for triple in rule.body]
        if not all(sizes):
            return []
        if not rule.seen:
            return self.db.execute(self._select(rule, sizes.index(min(sizes)))).fetchall()
        rows, earlier = [], []
        for i, triple in enumerate(rule.body):
            key = self._key(triple)
            if key is None or self.latest[key] > rule.seen:
                # A pattern with few facts, for example the declaration of a property, comes before many new facts.
                small = sizes.index(min(sizes))
                start = small if sizes[small] * MANY < min(sizes[i], self.last - rule.seen) else i
                rows += self.db.execute(self._select(rule, start, i, earlier), (rule.seen,)).fetchall()
                earlier.append(i)
        return rows

    def rows(self, rule):
        """The conclusions of one rule as {fact ID: (terms, premises as JSON text)}, the first proof in text order."""
        found, ids, head = {}, self.ids, rule.head_predicate
        for row in self._found(rule):
            premises = row[4]
            terms = row[:4] + (row[5:7] if len(row) == 7 else (None, None))
            if None in terms[:3]:
                continue
            if head is not None and terms[1] != head:
                raise ValueError(f'rule {rule.rule_id} declares head predicate {head} and derived {terms[1]}')
            fid = ids.get(terms)
            if fid is None or terms in self.twice:
                fid = self._resolve(terms)
            best = found.get(fid)
            if self.other_proof and best and best[1] != premises:
                self.other_proof(fid, max(best[1], premises), rule.rule_id, rule.version)
            if best is None or premises < best[1]:
                found[fid] = terms, premises
        return found

    def _step(self, rule, round_):
        """Run one rule and add its new conclusions. Result: their count."""
        before = self.last
        if rule.seen >= before:
            return 0
        held = self.identity == 'hold' and rule.rule_id in ONE_VALUE_RULES + SHARED_VALUE_RULES
        # The engine holds each identity of these rules, and find_value_conflicts reads their values.
        found, added = {} if held and rule.rule_id in ONE_VALUE_RULES else self.rows(rule), 0
        rule.seen = before
        batch = []
        for fid, (terms, premises) in sorted(found.items(), key=lambda item: item[1][0][:4] + (item[0],)):
            if fid in self.known:
                if self.other_proof:
                    self.other_proof(fid, premises, rule.rule_id, rule.version)
                continue
            if fid in self.blocked:
                continue
            if held and terms[1] == SAME:
                if rule.rule_id in SHARED_VALUE_RULES and terms[0] < terms[2]:
                    self.shared.setdefault((terms[0], terms[2]), (rule.rule_id, rule.version, json.loads(premises)))
                continue
            self.new[fid] = (*terms, json.loads(premises), rule.rule_id, rule.version, round_)
            batch.append((fid, *terms, 'derived', self.notes.get(fid)))
            self._note(self.last + 1, fid, terms)
            added += 1
        add_facts(self.db, batch)
        return added

    def run(self, without=()):
        """Run every stratum to its fixed point. A later call continues with the facts that add() gave.

        without holds the IDs of rules that do not run in this call."""
        for stratum in sorted({rule.stratum for rule in self.rules}):
            layer = [rule for rule in self.rules if rule.stratum <= stratum and rule.rule_id not in without]
            while True:
                self.rounds += 1
                if self.rounds > MAX_ROUNDS:
                    raise ValueError('no fixed point within the round limit')
                # A violation is a premise of few rules, so these rules run when the others add no fact.
                last = [rule for rule in layer if rule.head_predicate == VIOLATION]
                if not sum(self._step(rule, self.rounds) for rule in layer if rule.head_predicate != VIOLATION) \
                        and not sum(self._step(rule, self.rounds) for rule in last):
                    break
        return self

    def unstable(self, rule_ids):
        """The rules of rule_ids whose conclusions no longer follow, as {rule ID: count}. All facts are read again."""
        lost = {}
        for rule in self.rules:
            if rule.rule_id in rule_ids:
                seen, rule.seen = rule.seen, 0
                now = self.rows(rule)
                rule.seen = seen
                count = sum(row[7] == rule.rule_id and fid not in now for fid, row in self.new.items())
                if count:
                    lost[rule.rule_id] = count
        return lost

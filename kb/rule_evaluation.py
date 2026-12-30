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

Without a date. as_of None stands for a question without a date. Every fact and every rule takes part, the ended ones
too, and each one keeps its dates. The period of a conclusion is the common part of the dates of its premises and of its
rule, without the days on which a fact meets an exception of the rule. Premises whose dates do not meet give no conclusion, and
Evaluation.apart names them. Evaluation.limits names the facts of each exception that takes days from a proof.
"""
from datetime import date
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
EVALUATION = 4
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


def same_value(left, right):
    """1 when two texts give one number or one quantity: '5' and '5.0', '1 km' and '1000 m'."""
    return int(units.equal_values(str(left), str(right), numeric_text=True))


def register(db):
    db.create_function('fact_id', -1, fact_id, deterministic=True)
    db.create_function('number_test', 3, number_test, deterministic=True)
    db.create_function('same_value', 2, same_value, deterministic=True)


# Dates. A record holds from valid_from to the day before valid_until. A period is a tuple of such intervals, and None is
# an open end. ALWAYS is the period of a record without a date.
ALWAYS = ((None, None),)


def readable(day):
    """day when it is a calendar date YYYY-MM-DD, else None. A text such as '2026-9-1' gives no date."""
    try:
        return day if isinstance(day, str) and date.fromisoformat(day).isoformat() == day else None
    except ValueError:
        return None


def valid_at(as_of, table=''):
    """The SQL condition of the records of table that hold at the date as_of. None: each record.

    A stored text that is no calendar date decides nothing (invalid_dates names it), so no text comparison reads it."""
    if as_of is None:
        return '1'
    start, end, day = f'{table}valid_from', f'{table}valid_until', _literal(as_of)
    return (f'(({start} IS NULL OR {start}<={day} OR date({start}) IS NOT {start}) AND '
            f'({end} IS NULL OR {end}>{day} OR date({end}) IS NOT {end}))')


def common(first, second):
    """The common part of two periods. An empty tuple: the periods do not meet."""
    result = []
    for a, b in first:
        for c, d in second:
            start = max((x for x in (a, c) if x is not None), default=None)
            end = min((x for x in (b, d) if x is not None), default=None)
            if start is None or end is None or start < end:
                result.append((start, end))
    return joined(result)


def joined(intervals):
    """The intervals as a period: sorted, and joined where they overlap or touch."""
    result = []
    for start, end in sorted(set(intervals), key=lambda i: (i[0] is not None, i[0] or '')):
        if result and (result[-1][1] is None or start is None or start <= result[-1][1]):
            last = result[-1][1]
            result[-1] = result[-1][0], None if last is None or end is None else max(last, end)
        else:
            result.append((start, end))
    return tuple(result)


def without(period, other):
    """The part of period outside the period other. An empty tuple: other covers period."""
    gaps, start, open_ = [], None, True
    for first, last in joined(other):
        if first is not None:
            gaps.append((start, first))
        start, open_ = last, last is not None
    return common(period, gaps + [(start, None)] if open_ else gaps)


def has_supports(db):
    return db.execute("SELECT 1 FROM main.sqlite_schema WHERE name='src_fact_passage'").fetchone() is not None


def fact_periods(db):
    """{fact ID: period} of the assertions of active_fact with a date. A fact with several passages has the interval of each."""
    rows = {}
    for fid, start, end in db.execute("SELECT fact_id,valid_from,valid_until FROM active_fact WHERE origin='asserted' "
                                      'AND (valid_from IS NOT NULL OR valid_until IS NOT NULL)'):
        rows[fid] = [(readable(start), readable(end))]
    if has_supports(db):
        stated = {}
        for fid, start, end in db.execute(
                """SELECT s.fact_id,s.valid_from,s.valid_until FROM main.src_fact_passage s JOIN active_fact a USING(fact_id)
                   WHERE s.status='active' AND a.origin='asserted'"""):
            stated.setdefault(fid, []).append((readable(start), readable(end)))
        for fid, intervals in stated.items():
            rows[fid] = rows.get(fid, [(None, None)]) + intervals
    found = {fid: joined(intervals) for fid, intervals in rows.items()}
    return {fid: period for fid, period in found.items() if period != ALWAYS}


def invalid_dates(db, predicates=None):
    """The active assertions with a date that is no calendar date: fact ID, triple, field, stored text and passage.

    predicates: only the facts of these predicates. The date decides nothing, and the fact takes part in the rules."""
    rows = []
    for fid, *triple, start, end, passage in db.execute(
            """SELECT fact_id,subject,predicate,object,valid_from,valid_until,passage_id FROM active_fact WHERE origin='asserted'
               AND (date(valid_from) IS NOT valid_from OR date(valid_until) IS NOT valid_until) ORDER BY fact_id"""):
        if predicates is None or triple[1] in predicates:
            rows += [dict(fact_id=fid, triple=triple, field=field, text=text, passage_id=passage)
                     for field, text in (('valid_from', start), ('valid_until', end)) if text is not None and readable(text) is None]
    return rows


# The predicates of the lists of OWL 2, and the predicates of the facts of a list.
LIST_PREDICATES = ('owl:intersectionOf', 'owl:unionOf', 'owl:oneOf', 'owl:members', 'owl:distinctMembers',
                   'owl:propertyChainAxiom', 'owl:hasKey', 'owl:disjointUnionOf')
NUMBERED = 'rdf:_[0-9]*'
LIST_FACT = f"(predicate IN ('rdf:first','rdf:rest') OR predicate GLOB '{NUMBERED}')"


def list_members(list_predicate):
    """The start of a SELECT: the members of the lists that are values of list_predicate, in each of the three stored forms.

    1. A list node with rdf:first and rdf:rest. 2. A node with rdf:_1, rdf:_2 and so on. 3. The member itself as the value
    of list_predicate; the members of one subject then form one list without an order, and owner is 'direct:' and the
    subject. A walk ends at a node that it meets a second time. CROSS JOIN keeps the order of the search: from each node to its facts.
    member: c (the subject), owner (the list), ci (the member), chain (the facts of the list to the member), pos (from 0,
    null without an order), last, node. closed: owner and len of each list that shows all its members: it ends with
    rdf:nil, each position has a member, and no fact of the list is outside its dates."""
    return f"""WITH RECURSIVE walk(c,owner,node,chain,pos) AS (
  SELECT o.subject,o.fact_id,o.object,json_array(o.fact_id),0 FROM active_fact o WHERE o.predicate='{list_predicate}' AND o.object_kind='entity'
    AND EXISTS(SELECT 1 FROM active_fact x WHERE x.subject=o.object AND x.predicate IN ('rdf:first','rdf:rest'))
  UNION ALL
  SELECT w.c,w.owner,r.object,json_insert(w.chain,'$[#]',r.fact_id),w.pos+1 FROM walk w CROSS JOIN active_fact r
    ON r.subject=w.node AND r.predicate='rdf:rest' AND r.object_kind='entity'
  WHERE r.object<>'rdf:nil' AND instr(w.chain,json_quote(r.fact_id))=0),
member(c,owner,ci,chain,pos,last,node) AS (SELECT w.c,w.owner,f.object,json_insert(w.chain,'$[#]',f.fact_id),w.pos,
    EXISTS(SELECT 1 FROM active_fact e WHERE e.subject=w.node AND e.predicate='rdf:rest' AND e.object='rdf:nil'),w.node
  FROM walk w CROSS JOIN active_fact f ON f.subject=w.node AND f.predicate='rdf:first' AND f.object_kind='entity'
  UNION ALL SELECT o.subject,o.fact_id,m.object,json_array(o.fact_id,m.fact_id),CAST(substr(m.predicate,6) AS INTEGER)-1,1,o.object
    FROM active_fact o CROSS JOIN active_fact m ON m.subject=o.object AND m.predicate GLOB '{NUMBERED}' AND m.object_kind='entity'
    WHERE o.predicate='{list_predicate}' AND o.object_kind='entity'
  UNION ALL SELECT o.subject,'direct:'||o.subject,o.object,json_array(o.fact_id),NULL,1,o.subject
    FROM active_fact o WHERE o.predicate='{list_predicate}' AND o.object_kind='entity' AND o.object<>'rdf:nil'
    AND NOT EXISTS(SELECT 1 FROM temp.list_node n WHERE n.node=o.object)
    AND NOT EXISTS(SELECT 1 FROM active_fact x WHERE x.subject=o.object AND (x.predicate IN ('rdf:first','rdf:rest') OR x.predicate GLOB '{NUMBERED}'))),
closed(owner,len) AS (SELECT owner,ifnull(max(pos)+1,0) FROM member GROUP BY owner
  HAVING max(last) AND count(DISTINCT pos)=ifnull(max(pos)+1,0) AND NOT max(EXISTS(SELECT 1 FROM temp.list_gap g
    WHERE g.subject=member.node AND CASE WHEN member.pos IS NULL THEN g.predicate='{list_predicate}'
      ELSE g.predicate IN ('rdf:first','rdf:rest') OR g.predicate GLOB '{NUMBERED}' END)))
"""


# 1 when each node of the list ?1 has a next node: the walk returned to an earlier node.
LIST_CYCLE = """WITH RECURSIVE step(node) AS (SELECT ? UNION SELECT r.object FROM step CROSS JOIN active_fact r
    ON r.subject=step.node AND r.predicate='rdf:rest') SELECT count(*)=(SELECT count(*) FROM step s
    CROSS JOIN active_fact r ON r.subject=s.node AND r.predicate='rdf:rest') FROM step"""


def open_lists(db):
    """The lists of the active facts that do not show all their members: subject, list predicate, owner, members, reason.

    A rule that needs every member (cls-int1, prp-key, prp-spo2) reads no such list."""
    rows = []
    for predicate in LIST_PREDICATES:
        if not db.execute('SELECT 1 FROM active_fact WHERE predicate=? LIMIT 1', (predicate,)).fetchone():
            continue
        ordered = predicate == 'owl:propertyChainAxiom'
        for subject, owner, node, members, no_order, gap, ends in db.execute(list_members(predicate) + f"""
                , lists(c,owner,node) AS (SELECT c,owner,min(node) FROM (SELECT c,owner,node FROM walk WHERE pos=0
                    UNION ALL SELECT c,owner,node FROM member WHERE owner NOT IN (SELECT owner FROM walk)) GROUP BY c,owner)
                SELECT l.c,l.owner,l.node,(SELECT count(DISTINCT ci) FROM member m WHERE m.owner=l.owner),
                  l.owner LIKE 'direct:%',
                  EXISTS(SELECT 1 FROM temp.list_gap g WHERE g.subject IN (SELECT node FROM walk w WHERE w.owner=l.owner UNION SELECT l.node)
                    AND (g.predicate='{predicate}' AND l.owner LIKE 'direct:%' OR l.owner NOT LIKE 'direct:%'
                      AND (g.predicate IN ('rdf:first','rdf:rest') OR g.predicate GLOB '{NUMBERED}'))),
                  ifnull((SELECT max(EXISTS(SELECT 1 FROM active_fact e WHERE e.subject=w.node AND e.predicate='rdf:rest'
                    AND e.object='rdf:nil')) FROM walk w WHERE w.owner=l.owner),1)
                FROM lists l WHERE l.owner NOT IN (SELECT owner FROM closed) OR {int(ordered)} AND l.owner LIKE 'direct:%'
                ORDER BY 1,2""").fetchall():
            cycle = not ends and db.execute(LIST_CYCLE, (node,)).fetchone()[0]
            reason = ('member outside its dates' if gap else 'no order' if no_order else 'cycle' if cycle else
                      'no end' if not ends else 'position without a member')
            rows.append(dict(subject=subject, predicate=predicate, list=None if no_order else node, members=members, reason=reason))
    return rows


def unread_lists(db, rules):
    """The list predicates with active facts that no rule of rules reads: predicate, count of facts and reason."""
    read = {name for rule in rules for name in LIST_START.findall(rule[6] or '')}
    return [dict(predicate=name, facts=count, reason='no rule reads this predicate') for name, count in db.execute(
        f"SELECT predicate,count(*) FROM active_fact WHERE predicate IN ({','.join('?' * len(LIST_PREDICATES))}) "
        'GROUP BY predicate ORDER BY predicate', LIST_PREDICATES) if name not in read]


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


def numeric(value):
    """True for a constant of a filter that is a number: a JSON number, or a text with a number and a unit."""
    return type(value) in (int, float) or units.known(value)


def _literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def _compile(body, head, negated=(), filters=()):
    """The parts of the SELECT of a pattern: (columns, conditions, exceptions). Pattern i of body has the alias t<i>.

    Pattern j of the exception group g has the alias n<g>_<j>, and exceptions holds the pair (tables, condition) of each group.

    body: list of [s, p, o], [s, p, o, kind] or [s, p, o, literal, datatype]; head: [s, p, o] or [s, p, o, kind];
    negated: list of pattern groups; each group becomes one NOT EXISTS (an exception);
    filters: list of [left, operator, right]. '=' and '<>' compare the stored text, and two values that are numbers compare
    as numbers: 5 equals 5.0. A value is a number when its object has a numeric datatype, or when the constant is a JSON
    number or a number with a unit; the text constant "5" is a text. '<', '<=', '>' and '>=' compare numbers: a variable needs an object with a numeric datatype (NUMERIC), and a constant is a number or a text with a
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
        number_side = [numeric(x) if not _is_var(x) else binding[x][1] == 'object' and
                       f"ifnull({binding[x][2]}.datatype,'') IN ({','.join(map(_literal, NUMERIC))})" for x in (left, right)]
        equal = f'{terms[0]}={terms[1]}'
        if all(number_side):
            tests = [test for test in number_side if test is not True]
            equal = f"({equal} OR {' AND '.join([*tests, f'same_value({terms[0]},{terms[1]})'])})"
        where.append(equal if op == '=' else f'NOT {equal}')
    for term, alias in uses:
        if term in entity_vars:
            where.append(f"{alias}.object_kind='entity'")
    body_entities, exceptions = set(entity_vars), []
    for g, group in enumerate(negated):
        inner_scope, inner_where = dict(binding), []
        for term, alias in scan(group, f'n{g}_', inner_scope, inner_where):
            if term in entity_vars:
                inner_where.append(f"{alias}.object_kind='entity'")
        entity_vars.intersection_update(body_entities)
        tables = ','.join(f'active_fact n{g}_{j}' for j in range(len(group)))
        exceptions.append((tables, ' AND '.join(inner_where) or '1'))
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
            f'json_array({premises}) AS premises,{datatype} AS datatype,{language} AS language', where, exceptions)


def _absent(exceptions):
    """The conditions that no exception group is met."""
    return [f'NOT EXISTS(SELECT 1 FROM {tables} WHERE {condition})' for tables, condition in exceptions]


def compile_pattern(body, head, negated=(), filters=()):
    """Compile triple patterns into one SELECT over active_fact. _compile describes the arguments."""
    columns, where, exceptions = _compile(body, head, negated, filters)
    where = where + _absent(exceptions)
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
    for name in ('list_gap', 'list_node'):
        db.execute(f'DROP TABLE IF EXISTS temp.{name}')


def list_tables(db):
    """Create the empty temporary tables that list_members reads."""
    db.execute('CREATE TEMP TABLE IF NOT EXISTS list_gap(subject TEXT,predicate TEXT,PRIMARY KEY(subject,predicate)) WITHOUT ROWID')
    db.execute('CREATE TEMP TABLE IF NOT EXISTS list_node(node TEXT PRIMARY KEY) WITHOUT ROWID')


def open_facts(db, as_of, derived='1=0', later='1=0'):
    """Create the temporary table active_fact with the facts of the date as_of. Result: the row count before later.

    A fact holds at the date when kb_fact or an active passage of src_fact_passage holds then, and the row shows the
    passage, the dates and the annotations of that interval. as_of None: every fact, except one whose passages are all
    withdrawn. list_gap receives the list facts outside their dates, and list_node each node of a stored list.
    derived is the SQL condition of the derived facts to include. later is the condition of the facts that go behind the
    others, so that a rule can read them as new facts."""
    drop_facts(db)
    valid = holds = valid_at(as_of)
    supports = has_supports(db)
    if supports and as_of is None:
        holds = ("(NOT EXISTS(SELECT 1 FROM main.src_fact_passage s WHERE s.fact_id=f.fact_id AND s.passage_id=f.passage_id "
                 "AND s.status='withdrawn') OR EXISTS(SELECT 1 FROM main.src_fact_passage s WHERE s.fact_id=f.fact_id AND s.status='active'))")
    elif supports:
        interval = f"s.fact_id=f.fact_id AND s.status='active' AND {valid_at(as_of, 's.')}"
        holds = f'({valid} OR EXISTS(SELECT 1 FROM main.src_fact_passage s WHERE {interval}))'
    visible = f"""subject NOT GLOB '{OCCURRENCE_PREFIX}*' AND predicate NOT GLOB '{OCCURRENCE_PREFIX}*'
        AND (object_kind='literal' OR object NOT GLOB '{OCCURRENCE_PREFIX}*')"""
    db.execute(f"""CREATE TEMP TABLE active_fact AS SELECT * FROM main.kb_fact f WHERE {visible}
        AND ((origin='asserted' AND {holds}) OR (origin='derived' AND ({derived})))
        ORDER BY ({later}),fact_id""")
    if supports and as_of is not None:
        db.execute(f"""UPDATE temp.active_fact AS f SET (passage_id,valid_from,valid_until,annotations)=
            (SELECT s.passage_id,s.valid_from,s.valid_until,s.annotations FROM main.src_fact_passage s WHERE {interval}
             ORDER BY s.valid_from,s.passage_id LIMIT 1) WHERE origin='asserted' AND NOT ({valid})""")
    if supports:
        # A fact that its passages state for different conditions has no single condition: reasoning.statement_conditions
        # reads each one, and an empty object is a statement without conditions.
        now = f"SELECT fact_id,json_extract(annotations,'$.applicability') AS stated FROM main.src_fact_passage s WHERE status='active' AND {valid_at(as_of, 's.')}"
        db.execute(f"""UPDATE temp.active_fact AS f SET annotations=json_set(json_remove(coalesce(annotations,'{{}}'),'$.applicability'),
              '$.applicability_of_statements',(SELECT json_group_array(json(stated)) FROM (SELECT DISTINCT coalesce(stated,'{{}}') AS stated FROM ({now})
                WHERE fact_id=f.fact_id)))
            WHERE origin='asserted' AND fact_id IN (SELECT fact_id FROM ({now}) GROUP BY fact_id HAVING count(DISTINCT coalesce(stated,''))>1)""")
    list_tables(db)
    names = ','.join(map(_literal, LIST_PREDICATES))
    db.execute(f"""INSERT OR IGNORE INTO temp.list_gap SELECT subject,predicate FROM main.kb_fact f WHERE origin='asserted'
        AND (predicate IN ({names}) OR {LIST_FACT}) AND NOT {holds}""")
    db.execute(f'INSERT OR IGNORE INTO temp.list_node SELECT subject FROM main.kb_fact WHERE {LIST_FACT}')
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

    def __init__(self, rule, pattern, seen, period=ALWAYS):
        self.rule_id, self.version, _, self.stratum, _, self.head_predicate, self.sql = rule
        self.seen, self.body, self.period = seen, None, period
        if pattern:
            self.columns, self.always, self.exceptions = _compile(**pattern)
            self.where = self.always + _absent(self.exceptions)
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
            if self.needs and self.reads is None and all(list_members(name) in self.sql for name in self.needs):
                # The reader of the lists has a fixed set of predicates, so only the rest of the SQL can read any fact.
                rest = self.sql
                for name in self.needs:
                    rest = rest.replace(list_members(name), '')
                fixed = re.findall(r"\bpredicate\s*=\s*'([^']+)'", rest)
                if len(fixed) == len(re.findall(r'(?<!\bAS )\bpredicate\b', rest)) >= len(re.findall(r'\bactive_fact\b', rest)):
                    self.reads = {*fixed, *self.needs, 'rdf:first', 'rdf:rest', NUMBERED}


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

    periods and rule_periods serve a question without a date: {fact ID: period} (fact_periods) and {(rule ID, version):
    period}. periods then also receives the period of each conclusion with a date. apart holds each proof whose dates do
    not meet: {(rule ID, version, premises as JSON text): terms of the conclusion}. limits holds the exceptions that take
    days from a proof, under the same key: (terms of the conclusion, [[fact IDs of one met exception]]). Without these arguments no date counts.
    """

    def __init__(self, db, rules, identity='hold', blocked=(), seen=0, read_all=(), other_proof=None, periods=None,
                 rule_periods=None):
        self.db, self.identity, self.blocked, self.other_proof = db, identity, blocked, other_proof
        patterns = patterns_of(db, rules)
        self.periods, self.apart, self.limits, self.widened = periods or {}, {}, {}, False
        spans = rule_periods or {}
        self.dated = bool(self.periods or any(period != ALWAYS for period in spans.values()))
        self.rules = [_Rule(rule, patterns.get((rule[0], rule[1])), 0 if rule[0] in read_all else seen,
                            spans.get((rule[0], rule[1]), ALWAYS)) for rule in rules]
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
        for key in (predicate, (predicate, obj), *((NUMBERED,) if predicate[:5] == 'rdf:_' else ())):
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

    def _select(self, rule, start, new=None, earlier=(), where=None):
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
        where = ([] if new is None else [f't{new}.rowid>?1', *(f't{i}.rowid<=?1' for i in earlier)]) + (where or rule.where)
        brief = self.brief and not self.dated  # the period of a conclusion needs the premises
        return f'SELECT {"DISTINCT " + rule.conclusion if brief else rule.columns} FROM {tables} WHERE {" AND ".join(where) or "1"}'

    def _found(self, rule, where=None):
        """The rows of one rule that use a fact above rule.seen. where: other conditions than rule.where."""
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
            return self.db.execute(self._select(rule, sizes.index(min(sizes)), where=where)).fetchall()
        rows, earlier = [], []
        for i, triple in enumerate(rule.body):
            key = self._key(triple)
            if key is None or self.latest[key] > rule.seen:
                # A pattern with few facts, for example the declaration of a property, comes before many new facts.
                small = sizes.index(min(sizes))
                start = small if sizes[small] * MANY < min(sizes[i], self.last - rule.seen) else i
                rows += self.db.execute(self._select(rule, start, i, earlier, where), (rule.seen,)).fetchall()
                earlier.append(i)
        return rows

    def _dated_exceptions(self, rule):
        """The rows of one rule whose exception a fact meets, for a question without a date: the exception can hold on other
        days than the premises. _dates takes the days of the exception from the proof."""
        if not self.dated or rule.body is None or not rule.exceptions:
            return []
        return self._found(rule, [*rule.always, f"NOT ({' AND '.join(_absent(rule.exceptions))})"])

    def _met_exceptions(self, rule, premises):
        """The fact IDs of each met exception of one proof."""
        body = ' CROSS JOIN '.join(f'active_fact t{i}' for i in range(len(premises)))
        proof = [f't{i}.fact_id=?{i + 1}' for i in range(len(premises))]
        found = []
        for tables, condition in rule.exceptions:
            names = ','.join(name.split()[1] + '.fact_id' for name in tables.split(','))
            found += [json.loads(row[0]) for row in self.db.execute(
                f"SELECT json_array({names}) FROM {body} CROSS JOIN {tables.replace(',', ' CROSS JOIN ')} "
                f"WHERE {' AND '.join([*proof, *rule.always, condition])} ORDER BY 1", premises)]
        return found

    def rows(self, rule):
        """The conclusions of one rule as {fact ID: (terms, premises as JSON text)}, the first proof in text order."""
        found, ids, head = {}, self.ids, rule.head_predicate
        for row in (*self._found(rule), *self._dated_exceptions(rule)):
            premises = row[4]
            terms = row[:4] + (row[5:7] if len(row) == 7 else (None, None))
            if None in terms[:3]:
                continue
            if head is not None and terms[1] != head:
                raise ValueError(f'rule {rule.rule_id} declares head predicate {head} and derived {terms[1]}')
            fid = ids.get(terms)
            if fid is None or terms in self.twice:
                fid = self._resolve(terms)
            if self.dated and not self._dates(rule, fid, terms, premises):
                continue
            best = found.get(fid)
            if self.other_proof and best and best[1] != premises:
                self.other_proof(fid, max(best[1], premises), rule.rule_id, rule.version)
            if best is None or premises < best[1]:
                found[fid] = terms, premises
        return found

    def period(self, fid):
        """The period of a known fact (ALWAYS without a date)."""
        return self.periods.get(fid, ALWAYS)

    def _dates(self, rule, fid, terms, premises):
        """False when the dates of one proof do not meet. Else the period of the conclusion takes the period of the proof."""
        period = rule.period
        used = json.loads(premises)
        for premise in used:
            period = common(period, self.period(premise))
        key, limits = (rule.rule_id, rule.version, premises), []
        for facts in self._met_exceptions(rule, used) if period and rule.body is not None and rule.exceptions else ():
            days = ALWAYS
            for fact in facts:
                days = common(days, self.period(fact))
            if days == ALWAYS:
                return False  # the exception holds on every day, as in a question with a date
            if common(period, days):
                limits.append((facts, days))
        for _, days in limits:
            period = without(period, days)
        if limits:
            self.limits[key] = terms, [facts for facts, _ in limits]
        if not period:
            self.apart.setdefault(key, terms)
            return False
        if fid not in self.known and fid not in self.periods:
            self.periods[fid] = period
        elif (wider := joined(self.period(fid) + period)) != self.period(fid):
            self.widened = self.widened or fid in self.known
            self.periods[fid] = wider
        return True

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
                    if not self.widened:
                        break
                    # A further proof gave a known fact a longer period, so facts can meet that did not meet before.
                    self.widened = False
                    for rule in layer:
                        rule.seen = 0
        return self

    def unstable(self, rule_ids):
        """The rules of rule_ids whose conclusions no longer follow, as {rule ID: count}. All facts are read again."""
        lost = {}
        for rule in self.rules:
            if rule.rule_id in rule_ids:
                seen, rule.seen, limits = rule.seen, 0, dict(self.limits)
                now = self.rows(rule)
                rule.seen = seen
                count = sum(row[7:9] == (rule.rule_id, rule.version) and fid not in now for fid, row in self.new.items())
                count += sum(limits.get(key) != row for key, row in self.limits.items())  # a later exception takes days
                if count:
                    lost[rule.rule_id] = count
        return lost

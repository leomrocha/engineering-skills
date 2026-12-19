"""Forward-chaining SQL engine over the ontology layer.

Rules are SELECT statements over the temporary view active_fact. Each rule returns the columns
subject, predicate, object, object_kind and premises (a JSON array of fact IDs), and optionally the
columns datatype and language. The engine inserts each new row as a derived fact with its trace.
Strata run in ascending order. In stratum S, the rules of every stratum up to S run until no rule adds
a fact (fixed point), so the facts of stratum S are closed under the rules of the lower strata.
A rule exception (NOT EXISTS) may negate only a predicate that no rule of the same or a later stratum
produces (stratified negation). After the run, each rule with an exception is evaluated again; a fact
that the rule derived and no longer derives stops the run (the negated predicate appeared later).
"""
import hashlib
import json
import re
import sqlite3

from relational import identity
from fact_attestations import OCCURRENCE_PREFIX
from row_write import write

MAX_ROUNDS = 10000
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, 'SQLITE_RECURSIVE', 33)}
VIOLATION = 'kb:violates'
NEGATION = re.compile(r'\bNOT\s+EXISTS\b|\bNOT\s+IN\b|\bEXCEPT\b', re.IGNORECASE)
# Tables that a rule body must read through active_fact only (validity dates apply there).
FACT_TABLES = {'kb_fact', 'kb_fact_trace', 'kb_fact_premise'}


def fact_id(subject, predicate, obj, kind='entity', datatype=None, language=None):
    """Fact identity. Datatype and language enter the identity only when one of them is set."""
    if datatype is None and language is None:
        return identity('fact', subject, predicate, obj, kind)
    return identity('fact', subject, predicate, obj, kind, datatype, language)


def register(db):
    db.create_function('fact_id', -1, fact_id, deterministic=True)


def read_only(action, *_):
    return sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY


def rule_only(action, table, _column, _database, source):
    """Authorizer of a rule body: read-only, and the fact tables only through the view active_fact."""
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


def run_select(db, sql, params=()):
    """Run one SELECT with every write, attach and pragma denied."""
    db.set_authorizer(read_only)
    try:
        return db.execute(sql, params).fetchall()
    finally:
        db.set_authorizer(None)


def validate(db, sql):
    """Check that a rule body is one read-only SELECT over active_fact with five or seven output columns."""
    register(db)
    if ';' in sql.strip().rstrip(';'):
        raise ValueError('a rule body is one statement')
    temporary = db.execute("SELECT 1 FROM temp.sqlite_schema WHERE name='active_fact'").fetchone() is None
    if temporary:
        db.execute('CREATE TEMP VIEW active_fact AS SELECT * FROM main.kb_fact')
    try:
        cursor = db.cursor()
        db.set_authorizer(rule_only)
        try:
            cursor.execute('SELECT * FROM (' + sql + ') LIMIT 0')
        finally:
            db.set_authorizer(None)
        if len(cursor.description) not in (5, 7):
            raise ValueError('a rule body returns subject, predicate, object, object_kind and premises, '
                             'optionally followed by datatype and language')
    except sqlite3.DatabaseError as error:
        raise ValueError('invalid rule body: ' + str(error)) from error
    finally:
        if temporary:
            db.execute('DROP VIEW temp.active_fact')


# Pattern compiler. A pattern is a list of triples; a term that starts with '?' is a variable.
def _is_var(term):
    return isinstance(term, str) and term.startswith('?')


def _literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def compile_pattern(body, head, negated=(), filters=()):
    """Compile triple patterns into one SELECT over active_fact.

    body: list of [s, p, o], [s, p, o, kind] or [s, p, o, literal, datatype]; head: [s, p, o] or [s, p, o, kind];
    negated: list of pattern groups; each group becomes one NOT EXISTS (an exception);
    filters: list of [left, operator, right] with operator '=' or '<>'.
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
    tables = ','.join(f'active_fact t{i}' for i in range(len(body)))
    return (f'SELECT DISTINCT {out[0]} AS subject,{out[1]} AS predicate,{out[2]} AS object,{out_kind} AS object_kind,'
            f'json_array({premises}) AS premises,{datatype} AS datatype,{language} AS language '
            f'FROM {tables} WHERE {" AND ".join(where) or "1"}')


def rule_record(rule):
    """Normalize a rule definition. A pattern rule gets its SQL from compile_pattern."""
    record = dict(rule)
    if 'body' in record:
        pattern = dict(body=record.pop('body'), head=record.pop('head'),
                       negated=record.pop('negated', []), filters=record.pop('filters', []))
        record['body_pattern'] = json.dumps(pattern, sort_keys=True, ensure_ascii=False)
        record['body_sql'] = compile_pattern(**pattern)
        head_predicate = pattern['head'][1]
        record.setdefault('head_predicate', None if _is_var(head_predicate) else head_predicate)
        exceptions = record.setdefault('exceptions', [])
        declared = {e['negated_predicate'] for e in exceptions}
        for group in pattern['negated']:
            for triple in group:
                if _is_var(triple[1]):
                    raise ValueError('an exception must negate a named predicate')
                if triple[1] not in declared:
                    raise ValueError('undeclared exception predicate ' + triple[1])
    return record


def active_rules(db, as_of, kinds=('owl2rl', 'kb')):
    valid = "status='active' AND (valid_from IS NULL OR valid_from<=:d) AND (valid_until IS NULL OR valid_until>:d)"
    names = {f'k{i}': kind for i, kind in enumerate(kinds)}
    marks = ','.join(':' + k for k in names)
    return db.execute(f"""SELECT rule_id,version,kind,stratum,priority,head_predicate,body_sql FROM kb_inference_rule r
        WHERE kind IN ({marks}) AND {valid}
          AND version=(SELECT max(version) FROM kb_inference_rule v WHERE v.rule_id=r.rule_id AND {valid.replace('status', 'v.status')})
        ORDER BY stratum,priority,rule_id""", dict(names, d=as_of)).fetchall()


def exceptions(db, rule_id, version):
    return [r[0] for r in db.execute('SELECT negated_predicate FROM kb_rule_exception WHERE rule_id=? AND version=? '
                                     'ORDER BY position', (rule_id, version))]


def check_negation(body_sql, declared):
    """Refuse a rule body with a negation and no declared exception, or a declared predicate absent from the SQL."""
    if NEGATION.search(body_sql) and not declared:
        raise ValueError('a rule body with NOT EXISTS, NOT IN or EXCEPT must declare each negated predicate '
                         'in kb_rule_exception')
    for predicate in declared:
        if _literal(predicate) not in body_sql:
            raise ValueError('declared exception predicate ' + predicate + ' does not occur in the rule body')


def check_stratification(db, rules):
    """Refuse a rule whose exception negates a predicate produced in its own or a later stratum."""
    problems = []
    for rule_id, version, _, stratum, _, _, body in rules:
        declared = exceptions(db, rule_id, version)
        try:
            check_negation(body, declared)
        except ValueError as error:
            problems.append(f'{rule_id}: {error}')
        for negated in declared:
            for other in rules:
                if other[3] >= stratum and (other[5] is None or other[5] == negated):
                    problems.append(f'{rule_id} negates {negated}, produced by {other[0]} in stratum {other[3]}')
    if problems:
        raise ValueError('negation is not stratified: ' + '; '.join(sorted(set(problems))))


def rule_digest(db, rules):
    state = hashlib.sha256()
    for rule in rules:
        state.update(json.dumps([rule[0], rule[1], rule[3], rule[4], rule[6]]).encode() + b'\n')
    return state.hexdigest()


def clear_derived(db):
    write(db, 'kb_fact_premise', delete=True)
    write(db, 'kb_fact_trace', delete=True)
    write(db, 'kb_fact', delete=True, where="origin='derived'")
    write(db, 'kb_reasoning_run', delete=True)


ACTIVE_FACT = f"""CREATE TEMP VIEW active_fact AS SELECT * FROM main.kb_fact f
    WHERE subject NOT GLOB '{OCCURRENCE_PREFIX}*' AND predicate NOT GLOB '{OCCURRENCE_PREFIX}*'
    AND (object_kind='literal' OR object NOT GLOB '{OCCURRENCE_PREFIX}*')
    AND (origin='derived'
    OR ((valid_from IS NULL OR valid_from<=%s) AND (valid_until IS NULL OR valid_until>%s))
    OR fact_id IN (SELECT fact_id FROM main.kb_fact_trace))"""


def stored_fact_id(db, terms):
    """Select the existing row by its typed RDF tuple, independently of its ID."""
    rows = db.execute("""SELECT fact_id FROM kb_fact
        WHERE subject=? AND predicate=? AND object=? AND object_kind=?
          AND datatype IS ? AND language IS ? LIMIT 2""", terms).fetchall()
    if len(rows) > 1:
        raise ValueError('cannot resolve a rule conclusion to one stored typed fact')
    return rows[0][0] if rows else None


def _rows(db, rule_id, head_predicate, body):
    """Rows of one rule body as (fact ID, subject, predicate, object, kind, datatype, language, premises)."""
    out = []
    for row in run_rule(db, body):
        s, p, o, kind, premises = row[:5]
        datatype, language = row[5:7] if len(row) == 7 else (None, None)
        if s is None or p is None or o is None:
            continue
        if head_predicate is not None and p != head_predicate:
            raise ValueError(f'rule {rule_id} declares head predicate {head_predicate} and derived {p}')
        terms = (s, p, o, kind, datatype, language)
        fid = stored_fact_id(db, terms)
        if fid is None:
            fid = fact_id(*terms)
            if db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (fid,)).fetchone():
                raise ValueError('generated rule conclusion ID belongs to a different stored fact')
        out.append((fid, *terms, premises))
    return out


def reason(db, as_of, kinds=('owl2rl', 'kb')):
    """Recompute all derived facts for the date as_of. Returns the run summary.

    An asserted fact outside its validity dates is inactive. When a rule derives the same triple at the date,
    the existing row gets a trace and becomes active through it; its origin stays 'asserted'.
    """
    register(db)
    rules = active_rules(db, as_of, kinds)
    check_stratification(db, rules)
    digest = rule_digest(db, rules)
    run_id = identity('run', as_of, digest)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        clear_derived(db)
        write(db, 'kb_reasoning_run', (run_id, as_of, digest), columns=('run_id', 'as_of', 'rule_digest'))
        db.execute('DROP VIEW IF EXISTS temp.active_fact')
        db.execute(ACTIVE_FACT % (_literal(as_of), _literal(as_of)))
        total_rounds = 0
        for stratum in sorted({r[3] for r in rules}):
            layer = [r for r in rules if r[3] <= stratum]
            while True:
                total_rounds += 1
                if total_rounds > MAX_ROUNDS:
                    raise ValueError('no fixed point within the round limit')
                added = 0
                for rule_id, version, _kind, _stratum, _priority, head_predicate, body in layer:
                    batch = {}
                    for fid, s, p, o, kind, datatype, language, premises in _rows(db, rule_id, head_predicate, body):
                        if fid in batch or db.execute('SELECT 1 FROM active_fact WHERE fact_id=?', (fid,)).fetchone():
                            continue
                        batch[fid] = (s, p, o, kind, datatype, language, json.loads(premises))
                    for fid, (s, p, o, kind, datatype, language, _) in batch.items():
                        if not db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (fid,)).fetchone():
                            write(db, 'kb_fact', (fid, s, p, o, kind, datatype, language, 'derived', run_id),
                                  columns=('fact_id', 'subject', 'predicate', 'object', 'object_kind', 'datatype',
                                           'language', 'origin', 'run_id'))
                    for fid, (*_, premises) in batch.items():
                        write(db, 'kb_fact_trace', (fid, rule_id, version, run_id, total_rounds))
                        write(db, 'kb_fact_premise', rows=[(fid, i, premise) for i, premise in enumerate(premises)])
                    added += len(batch)
                if not added:
                    break
        check_stable(db, rules, run_id)
        missing = db.execute("""SELECT count(*) FROM kb_fact_premise p WHERE NOT EXISTS
            (SELECT 1 FROM kb_fact f WHERE f.fact_id=p.premise_fact_id)""").fetchone()[0]
        if missing:
            raise ValueError('a rule cites a premise that is not a fact')
        derived = db.execute('SELECT count(*) FROM kb_fact_trace WHERE run_id=?', (run_id,)).fetchone()[0]
        violations = db.execute('SELECT count(*) FROM active_fact WHERE predicate=?', (VIOLATION,)).fetchone()[0]
        write(db, 'kb_reasoning_run', changes={'rounds': total_rounds, 'derived': derived, 'inconsistencies': violations},
              where='run_id=?', params=(run_id,))
        by_rule = dict(db.execute('SELECT rule_id,count(*) FROM kb_fact_trace WHERE run_id=? GROUP BY rule_id ORDER BY 2 DESC,1',
                                  (run_id,)).fetchall())
        db.execute('DROP VIEW temp.active_fact')
    return dict(run_id=run_id, as_of=as_of, rules=len(rules), rounds=total_rounds, derived=derived,
                inconsistencies=violations, derived_by_rule=by_rule)


def check_stable(db, rules, run_id):
    """Evaluate each rule with an exception again. Each fact that it derived must still follow."""
    for rule_id, version, _kind, _stratum, _priority, head_predicate, body in rules:
        if not exceptions(db, rule_id, version):
            continue
        now = {row[0] for row in _rows(db, rule_id, head_predicate, body)}
        lost = [fid for fid, in db.execute('SELECT fact_id FROM kb_fact_trace WHERE run_id=? AND rule_id=? AND version=?',
                                           (run_id, rule_id, version)) if fid not in now]
        if lost:
            raise ValueError(f'negation is not stratified: {rule_id} derived {len(lost)} facts whose negated '
                             'predicate a later round produced')


def explain(db, root):
    """Return the derivation tree of one fact: each step with rule, premises and source passages.

    A breadth-first walk over kb_fact_premise visits each fact once; depth is the length of the shortest path from
    the root. The time grows with the number of distinct facts in the tree, not with the number of paths.
    """
    if not db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (root,)).fetchone():
        raise ValueError('unknown fact ' + root)
    depth, order, frontier = {root: 0}, [root], [root]
    premises_of = {}
    while frontier:
        following = []
        for fid in frontier:
            premises = [r[0] for r in db.execute('SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position',
                                                 (fid,))]
            premises_of[fid] = premises
            for premise in premises:
                if premise not in depth:
                    depth[premise] = depth[fid] + 1
                    order.append(premise)
                    following.append(premise)
        frontier = following
    steps = []
    for fid in sorted(order, key=lambda f: (depth[f], f)):
        s, p, o, kind, origin, passage, rule_id, version, rule_passage, round_ = db.execute(
            """SELECT f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,t.rule_id,t.version,r.passage_id,t.round
               FROM kb_fact f LEFT JOIN kb_fact_trace t USING(fact_id) LEFT JOIN kb_inference_rule r USING(rule_id,version)
               WHERE f.fact_id=?""", (fid,)).fetchone()
        steps.append(dict(fact_id=fid, depth=depth[fid], triple=[s, p, o], object_kind=kind, origin=origin,
                          passage_id=passage, rule=None if rule_id is None else dict(id=rule_id, version=version,
                          passage_id=rule_passage, round=round_), premises=premises_of[fid]))
    passages = sorted({x for step in steps for x in (step['passage_id'], step['rule'] and step['rule']['passage_id']) if x})
    return dict(fact_id=root, steps=steps, source_passages=passages)

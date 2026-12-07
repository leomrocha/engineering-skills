"""Forward-chaining SQL engine over the ontology layer.

Rules are SELECT statements over the temporary view active_fact. Each rule returns the columns
subject, predicate, object, object_kind and premises (a JSON array of fact IDs). The engine inserts
each new row as a derived fact with its trace, and repeats the rules of one stratum until no rule adds
a fact (fixed point). Strata run in ascending order. A rule exception (NOT EXISTS) may negate only a
predicate that no rule of the same or a later stratum produces (stratified negation).
"""
import hashlib
import json
import sqlite3

from relational import identity

MAX_ROUNDS = 10000
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, 'SQLITE_RECURSIVE', 33)}
VIOLATION = 'kb:violates'


def fact_id(subject, predicate, obj, kind='entity'):
    return identity('fact', subject, predicate, obj, kind)


def register(db):
    db.create_function('fact_id', 4, fact_id, deterministic=True)


def read_only(action, *_):
    return sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY


def run_select(db, sql, params=()):
    """Run one SELECT with every write, attach and pragma denied."""
    db.set_authorizer(read_only)
    try:
        return db.execute(sql, params).fetchall()
    finally:
        db.set_authorizer(None)


def validate(db, sql):
    """Check that a rule body is one read-only SELECT with the five output columns."""
    register(db)
    if ';' in sql.strip().rstrip(';'):
        raise ValueError('a rule body is one statement')
    temporary = db.execute("SELECT 1 FROM temp.sqlite_schema WHERE name='active_fact'").fetchone() is None
    if temporary:
        db.execute('CREATE TEMP VIEW active_fact AS SELECT * FROM main.fact')
    try:
        cursor = db.cursor()
        db.set_authorizer(read_only)
        try:
            cursor.execute('SELECT * FROM (' + sql + ') LIMIT 0')
        finally:
            db.set_authorizer(None)
        if len(cursor.description) != 5:
            raise ValueError('a rule body returns subject, predicate, object, object_kind and premises')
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

    body: list of [s, p, o] or [s, p, o, kind]; head: [s, p, o] or [s, p, o, kind];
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
            if len(triple) not in (3, 4):
                raise ValueError('a pattern has 3 or 4 terms')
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
            kind = triple[3] if len(triple) == 4 else (None if _is_var(triple[2]) else 'entity')
            if kind not in (None, 'entity', 'literal'):
                raise ValueError('object kind must be entity or literal')
            if kind:
                where.append(f"{alias}.object_kind='{kind}'")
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
    if len(head) == 4:
        out_kind = _literal(head[3])
    elif _is_var(head[2]):
        ref, column, alias = binding[head[2]]
        out_kind = f'{alias}.object_kind' if column == 'object' else "'entity'"
    else:
        out_kind = "'entity'"
    premises = ','.join(f't{i}.fact_id' for i in range(len(body)))
    tables = ','.join(f'active_fact t{i}' for i in range(len(body)))
    return (f'SELECT DISTINCT {out[0]} AS subject,{out[1]} AS predicate,{out[2]} AS object,{out_kind} AS object_kind,'
            f'json_array({premises}) AS premises FROM {tables} WHERE {" AND ".join(where) or "1"}')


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
    return db.execute(f"""SELECT rule_id,version,kind,stratum,priority,head_predicate,body_sql FROM inference_rule r
        WHERE kind IN ({marks}) AND {valid}
          AND version=(SELECT max(version) FROM inference_rule v WHERE v.rule_id=r.rule_id AND {valid.replace('status', 'v.status')})
        ORDER BY stratum,priority,rule_id""", dict(names, d=as_of)).fetchall()


def check_stratification(db, rules):
    """Refuse a rule whose exception negates a predicate produced in its own or a later stratum."""
    problems = []
    for rule_id, version, _, stratum, *_ in rules:
        for (negated,) in db.execute('SELECT negated_predicate FROM rule_exception WHERE rule_id=? AND version=?',
                                     (rule_id, version)):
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
    db.execute('DELETE FROM fact_premise')
    db.execute('DELETE FROM fact_trace')
    db.execute("DELETE FROM fact WHERE origin='derived'")
    db.execute('DELETE FROM reasoning_run')


def reason(db, as_of, kinds=('owl2rl', 'kb')):
    """Recompute all derived facts for the date as_of. Returns the run summary."""
    register(db)
    rules = active_rules(db, as_of, kinds)
    check_stratification(db, rules)
    digest = rule_digest(db, rules)
    run_id = identity('run', as_of, digest)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        clear_derived(db)
        db.execute('INSERT INTO reasoning_run(run_id,as_of,rule_digest) VALUES (?,?,?)', (run_id, as_of, digest))
        db.execute('DROP VIEW IF EXISTS temp.active_fact')
        db.execute("""CREATE TEMP VIEW active_fact AS SELECT * FROM main.fact WHERE origin='derived'
            OR ((valid_from IS NULL OR valid_from<=%s) AND (valid_until IS NULL OR valid_until>%s))""" %
                   (_literal(as_of), _literal(as_of)))
        total_rounds = 0
        for stratum in sorted({r[3] for r in rules}):
            layer = [r for r in rules if r[3] == stratum]
            while True:
                total_rounds += 1
                if total_rounds > MAX_ROUNDS:
                    raise ValueError('no fixed point within the round limit')
                added = 0
                for rule_id, version, *_rest, body in layer:
                    batch = {}
                    for s, p, o, kind, premises in run_select(db, body):
                        if s is None or p is None or o is None:
                            continue
                        fid = fact_id(s, p, o, kind)
                        if fid in batch or db.execute('SELECT 1 FROM fact WHERE fact_id=?', (fid,)).fetchone():
                            continue
                        batch[fid] = (s, p, o, kind, json.loads(premises))
                    for fid, (s, p, o, kind, _) in batch.items():
                        db.execute("""INSERT INTO fact(fact_id,subject,predicate,object,object_kind,origin,run_id)
                            VALUES (?,?,?,?,?,'derived',?)""", (fid, s, p, o, kind, run_id))
                    for fid, (*_, premises) in batch.items():
                        db.execute('INSERT INTO fact_trace VALUES (?,?,?,?,?)', (fid, rule_id, version, run_id, total_rounds))
                        db.executemany('INSERT INTO fact_premise VALUES (?,?,?)',
                                       [(fid, i, premise) for i, premise in enumerate(premises)])
                    added += len(batch)
                if not added:
                    break
        missing = db.execute("""SELECT count(*) FROM fact_premise p WHERE NOT EXISTS
            (SELECT 1 FROM fact f WHERE f.fact_id=p.premise_fact_id)""").fetchone()[0]
        if missing:
            raise ValueError('a rule cites a premise that is not a fact')
        derived = db.execute("SELECT count(*) FROM fact WHERE origin='derived'").fetchone()[0]
        violations = db.execute('SELECT count(*) FROM fact WHERE predicate=?', (VIOLATION,)).fetchone()[0]
        db.execute('UPDATE reasoning_run SET rounds=?,derived=?,inconsistencies=? WHERE run_id=?',
                   (total_rounds, derived, violations, run_id))
        db.execute('DROP VIEW temp.active_fact')
    return dict(run_id=run_id, as_of=as_of, rules=len(rules), rounds=total_rounds, derived=derived,
                inconsistencies=violations)


def explain(db, root):
    """Return the derivation tree of one fact: each step with rule, premises and source passages."""
    rows = db.execute("""WITH RECURSIVE step(fact_id,depth) AS (
          VALUES(?,0)
          UNION SELECT p.premise_fact_id,step.depth+1 FROM step JOIN fact_premise p USING(fact_id))
        SELECT f.fact_id,min(step.depth),f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,
               t.rule_id,t.version,r.passage_id,t.round
        FROM step JOIN fact f USING(fact_id) LEFT JOIN fact_trace t USING(fact_id)
        LEFT JOIN inference_rule r USING(rule_id,version) GROUP BY f.fact_id ORDER BY min(step.depth),f.fact_id""",
                      (root,)).fetchall()
    if not rows:
        raise ValueError('unknown fact ' + root)
    steps = []
    for fid, depth, s, p, o, kind, origin, passage, rule_id, version, rule_passage, round_ in rows:
        premises = [r[0] for r in db.execute('SELECT premise_fact_id FROM fact_premise WHERE fact_id=? ORDER BY position', (fid,))]
        steps.append(dict(fact_id=fid, depth=depth, triple=[s, p, o], object_kind=kind, origin=origin,
                          passage_id=passage, rule=None if rule_id is None else dict(id=rule_id, version=version,
                          passage_id=rule_passage, round=round_), premises=premises))
    passages = sorted({x for step in steps for x in (step['passage_id'], step['rule'] and step['rule']['passage_id']) if x})
    return dict(fact_id=root, steps=steps, source_passages=passages)

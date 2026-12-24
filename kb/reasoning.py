"""Forward-chaining SQL engine over the ontology layer.

Rules are SELECT statements over the temporary view active_fact. Each rule returns the columns
subject, predicate, object, object_kind and premises (a JSON array of fact IDs), and optionally the
columns datatype and language. The engine inserts each new row as a derived fact with its trace.
Strata run in ascending order. In stratum S, the rules of every stratum up to S run until no rule adds
a fact (fixed point), so the facts of stratum S are closed under the rules of the lower strata.
A rule exception (NOT EXISTS) may negate only a predicate that no rule of the same or a later stratum
produces (stratified negation). After the run, each rule with an exception is evaluated again; a fact
that the rule derived and no longer derives stops the run (the negated predicate appeared later).

Identity. An OWL 2 RL rule that allows one value concludes that two values are the same individual. The engine holds
this conclusion (identity='hold'): two names in two sources are no evidence of one thing. Two values that disagree give
a kb:violates fact whose premises are the claims, so each conclusion that uses one of them reaches the conflict. Two
subjects that share an identifying value give a kb:possibleSameAs fact. No rule copies facts across it. An asserted
owl:sameAs keeps its OWL 2 RL effect. identity='merge' gives the closure of the OWL 2 RL specification.
"""
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import sqlite3

from relational import identity as _identity
from fact_attestations import OCCURRENCE_PREFIX
from relational import identity as _identity
from row_write import write
from rule_evaluation import (  # noqa: F401  (the names of the compiler stay available here)
    NUMERIC, SAME, Evaluation, _is_var, _literal, compile_pattern, drop_facts, fact_id, number, number_test, open_facts,
    patterns_of, read_only, register, rule_only, run_rule, stored_fact_id)

MAX_ROUNDS = 10000
LIMIT_ROWS = 20
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, getattr(sqlite3, 'SQLITE_RECURSIVE', 33)}
VIOLATION = 'kb:violates'
POSSIBLE_IDENTITY = 'kb:possibleSameAs'
SAME = 'owl:sameAs'
# Rules that conclude an identity because a property allows one value, or because two subjects share a value.
ONE_VALUE_RULES = ('owl2rl:prp-fp', 'owl2rl:cls-maxc2', 'owl2rl:cls-maxqc3', 'owl2rl:cls-maxqc4')
SHARED_VALUE_RULES = ('owl2rl:prp-ifp', 'owl2rl:prp-key')
NUMERIC = tuple('xsd:' + name for name in (
    'decimal', 'integer', 'double', 'float', 'int', 'long', 'short', 'byte', 'nonNegativeInteger', 'positiveInteger',
    'nonPositiveInteger', 'negativeInteger', 'unsignedInt', 'unsignedLong', 'unsignedShort', 'unsignedByte'))
NEGATION = re.compile(r'\bNOT\s+EXISTS\b|\bNOT\s+IN\b|\bEXCEPT\b', re.IGNORECASE)
# Tables that a rule body must read through active_fact only (validity dates apply there).
FACT_TABLES = {'kb_fact', 'kb_fact_trace', 'kb_fact_premise'}


def fact_id(subject, predicate, obj, kind='entity', datatype=None, language=None):
    """Fact identity. Datatype and language enter the identity only when one of them is set."""
    if datatype is None and language is None:
        return _identity('fact', subject, predicate, obj, kind)
    return _identity('fact', subject, predicate, obj, kind, datatype, language)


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
    filters: list of [left, operator, right]. '=' and '<>' compare the stored text. '<', '<=', '>' and '>=' compare
    numbers: a variable needs an object with a numeric datatype, and a constant is a number.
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
                    sides.append(f'CAST({ref} AS REAL)')
                elif type(x) in (int, float):
                    sides.append(repr(x))
                else:
                    raise ValueError('a numeric condition needs a number')
            where.append(f'{sides[0]}{op}{sides[1]}')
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
    rules = db.execute(f"""SELECT rule_id,version,kind,stratum,priority,head_predicate,body_sql FROM kb_inference_rule r
        WHERE kind IN ({marks}) AND {valid}
          AND version=(SELECT max(version) FROM kb_inference_rule v WHERE v.rule_id=r.rule_id AND {valid.replace('status', 'v.status')})
        ORDER BY stratum,priority,rule_id""", dict(names, d=as_of)).fetchall()
    strata = run_order(db, rules)
    return sorted(((*rule[:3], strata[rule[0]], *rule[4:]) for rule in rules), key=lambda rule: (rule[3], rule[4], rule[0]))


def conclusions_and_negations(db, rules):
    """{rule ID: (conclusion, [negated])}, each as (predicate, class). None stands for any predicate or any class.

    The class is set for rdf:type with a named class in a pattern. A rule of kind owl2rl negates nothing."""
    patterns, result = patterns_of(db, rules), {}

    def term(triple):
        named = triple[1] == 'rdf:type' and not _is_var(triple[2])
        return None if _is_var(triple[1]) else triple[1], triple[2] if named else None

    for rule in rules:
        pattern = patterns.get((rule[0], rule[1]))
        declared = exceptions(db, rule[0], rule[1])
        if pattern:
            groups = [term(triple) for group in pattern.get('negated', []) for triple in group]
            negated = [pair for pair in groups if pair[0] in declared]
            negated += [(name, None) for name in declared if name not in {pair[0] for pair in negated}]
            result[rule[0]] = term(pattern['head']), negated
        else:
            result[rule[0]] = (rule[5], None), [(name, None) for name in declared]
    return result


def _produces(conclusion, negated):
    """True when a rule with this conclusion can add a fact that the negated term matches."""
    return conclusion[0] is None or conclusion[0] == negated[0] and (
        conclusion[1] is None or negated[1] is None or conclusion[1] == negated[1])


def run_order(db, rules):
    """The stratum of each rule of kind kb, raised until each negated term has all its producers in a lower stratum.

    The stored stratum is the smallest value. The author of one rule does not know the rules of the other sources. A
    rule that negates its own conclusion, directly or through other rules, has no order: it keeps its stored stratum,
    and stratification_problems names it. Result: {rule ID: stratum}.
    """
    stored = {rule[0]: rule[3] for rule in rules}
    terms = conclusions_and_negations(db, rules)
    producers = {rule[0]: [other for other, (conclusion, _) in terms.items()
                           if any(_produces(conclusion, negated) for negated in terms[rule[0]][1])]
                 for rule in rules if rule[2] == 'kb' and terms[rule[0]][1]}
    movable = set(producers)
    while True:
        strata, limit, circular = dict(stored), max(stored.values(), default=0) + len(movable) + 1, None
        changed = True
        while changed and circular is None:
            changed = False
            for rule_id in sorted(movable):
                needed = 1 + max((strata[other] for other in producers[rule_id]), default=-1)
                if needed > strata[rule_id]:
                    strata[rule_id], changed = needed, True
                    if needed > limit:
                        circular = _circular(movable, producers)
                        break
        if circular is None:
            return strata
        movable -= circular


def _circular(movable, producers):
    """The rules of movable that reach themselves through the rules that produce their negated terms."""
    result = set()
    for start in movable:
        seen, todo = set(), [other for other in producers[start] if other in movable]
        while todo:
            item = todo.pop()
            if item not in seen:
                seen.add(item)
                todo += [other for other in producers[item] if other in movable]
        if start in seen:
            result.add(start)
    return result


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
    problems = stratification_problems(db, rules)
    if problems:
        raise ValueError('negation is not stratified: ' + '; '.join(sorted({text for _, text in problems})))


def stratification_problems(db, rules):
    """The pairs (rule ID, problem) of the rules whose negation is undeclared or not stratified."""
    problems = []
    for rule_id, version, _, stratum, _, _, body in rules:
        declared = exceptions(db, rule_id, version)
        try:
            check_negation(body, declared)
        except ValueError as error:
            problems.append((rule_id, f'{rule_id}: {error}'))
        for negated in declared:
            for other in rules:
                if other[3] >= stratum and (other[5] is None or other[5] == negated):
                    problems.append((rule_id, f'{rule_id} negates {negated}, produced by {other[0]} in stratum {other[3]}'))
    return problems


def runnable_rules(db, rules):
    """Split the rules into those that can run and those that a faulty negation blocks.

    A rule of kind kb whose negation is not stratified is left out. Its conclusions are then absent for a technical
    reason, so each rule that negates one of its conclusion predicates is left out too: that absence is no evidence.
    Result: the rules, and a dict from the ID of each excluded rule to its problems.
    """
    excluded, rest = {}, list(rules)
    kind_of = {rule[0]: rule[2] for rule in rules}
    while True:
        problems = [(rule_id, text) for rule_id, text in stratification_problems(db, rest) if kind_of[rule_id] == 'kb']
        absent = {rule[5]: rule[0] for rule in rules if rule[0] in excluded}
        # A missing premise can suppress an intermediate rule even when
        # that rule is safe to run on the other available facts.
        if absent:
            dependencies = {}
            for ident, version, kind, _, _, head, _ in rest:
                row = db.execute('SELECT body_pattern FROM kb_inference_rule WHERE rule_id=? AND version=?',
                                 (ident, version)).fetchone()
                if row and row[0]:
                    dependencies[ident] = (head, [t[1] for t in json.loads(row[0])['body']])
                elif kind == 'kb':
                    dependencies[ident] = (head, ['?unknown'])
            changed = True
            while changed:
                changed = False
                for head, predicates in dependencies.values():
                    if head not in absent and any(None in absent or _is_var(p) or p in absent for p in predicates):
                        absent[head] = next(iter(absent.values()))
                        changed = True
        for rule in rest:
            problems += [(rule[0], f'{rule[0]} negates {name or negated}, which the excluded rule {source} concludes')
                         for negated in exceptions(db, rule[0], rule[1]) for name, source in absent.items()
                         if name in (None, negated)]
        if not problems:
            return rest, excluded
        for rule_id, text in problems:
            excluded.setdefault(rule_id, set()).add(text)
        rest = [rule for rule in rest if rule[0] not in excluded]


# The list predicate at the start of a rule body that walks RDF lists (kb/owl2rl.py _members).
LIST_START = re.compile(r"FROM active_fact o WHERE o\.predicate='([^']+)'")


def required_predicates(db, rules):
    """The fixed predicates that a rule body needs. Without an active fact of each one, the rule has no result."""
    needed = {}
    for rule_id, version, *_, body in rules:
        row = db.execute('SELECT body_pattern FROM kb_inference_rule WHERE rule_id=? AND version=?', (rule_id, version)).fetchone()
        pattern = json.loads(row[0]) if row and row[0] else None
        needed[rule_id] = ({triple[1] for triple in pattern['body'] if not _is_var(triple[1])} if pattern
                           else set(LIST_START.findall(body)))
    return needed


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


# Each query returns the declaration premises as a JSON array, then the subject and the property. The values follow
# from active_fact, except for cls-maxqc3, which counts the values of one class.
_RESTRICTION = """SELECT json_array(m.fact_id,q.fact_id%s,t.fact_id),t.subject,q.object%s FROM active_fact m
  JOIN active_fact q ON q.subject=m.subject AND q.predicate='owl:onProperty'%s
  JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.subject AND t.object_kind='entity'
  WHERE m.predicate='%s' AND m.object='1' AND m.datatype='xsd:nonNegativeInteger'%s"""
_ON_CLASS = " JOIN active_fact c ON c.subject=m.subject AND c.predicate='owl:onClass'"
ONE_VALUE = {
    'owl2rl:prp-fp': """SELECT DISTINCT json_array(d.fact_id),f.subject,f.predicate,NULL FROM active_fact d
        JOIN active_fact f ON f.predicate=d.subject
        WHERE d.predicate='rdf:type' AND d.object='owl:FunctionalProperty' AND d.object_kind='entity'""",
    'owl2rl:cls-maxc2': _RESTRICTION % ('', ',NULL', '', 'owl:maxCardinality', ''),
    'owl2rl:cls-maxqc3': _RESTRICTION % (',c.fact_id', ',c.object', _ON_CLASS, 'owl:maxQualifiedCardinality',
                                         " AND c.object<>'owl:Thing'"),
    'owl2rl:cls-maxqc4': _RESTRICTION % (',c.fact_id', ',NULL', _ON_CLASS, 'owl:maxQualifiedCardinality',
                                         " AND c.object='owl:Thing'"),
}
# A value that is narrower than another value agrees with it: stainless steel is a steel.
NARROWER = ('rdfs:subClassOf', 'skos:broader', 'skos:broaderTransitive', 'skos:exactMatch', 'owl:equivalentClass',
            'rdf:type', SAME)


def applicability(annotations):
    """The declared applicability of a fact: the object 'applicability' of its annotations, or an empty object."""
    value = json.loads(annotations).get('applicability') if annotations else None
    return value if isinstance(value, dict) else {}


def _number(kind, value, datatype):
    if kind != 'literal' or datatype not in NUMERIC:
        return None
    return number(value)


def _reaches(db, start, goal):
    """True when start reaches goal through NARROWER relations of the active facts."""
    marks = ','.join('?' * len(NARROWER))
    return db.execute(f"""WITH RECURSIVE up(node) AS (SELECT ? UNION
        SELECT f.object FROM up JOIN active_fact f ON f.subject=up.node AND f.predicate IN ({marks}) AND f.object_kind='entity')
        SELECT 1 FROM up WHERE node=?""", (start, *NARROWER, goal)).fetchone() is not None


def relation_of_values(db, a, b):
    """How two values of a property that allows one value relate. a and b are rows of active_fact as a dict.

    'agree'       equal numbers, one text in two languages, a stated identity, or one value narrower than the other.
    'conditions'  both facts declare an applicability, and one shared condition has two values.
    'different'   two literals, or two entities that a fact states to be different or disjoint.
    'unresolved'  two entities with no statement on their identity: two values, or two names of one thing.
    """
    left, right = applicability(a['annotations']), applicability(b['annotations'])
    if any(key in right and right[key] != value for key, value in left.items()):
        return 'conditions'
    kinds = (a['object_kind'], b['object_kind'])
    if kinds == ('literal', 'literal'):
        x, y = (_number('literal', v['object'], v['datatype']) for v in (a, b))
        if x is not None and y is not None:
            return 'agree' if x == y else 'different'
        translated = a['language'] and b['language'] and a['language'] != b['language']
        return 'agree' if a['object'] == b['object'] or translated else 'different'
    if kinds != ('entity', 'entity'):
        return 'different'
    if db.execute("""SELECT 1 FROM active_fact WHERE predicate IN ('owl:differentFrom','owl:disjointWith')
                     AND ((subject=? AND object=?) OR (subject=? AND object=?))""",
                  (a['object'], b['object'], b['object'], a['object'])).fetchone() or _all_different(db, a['object'], b['object']):
        return 'different'
    if _reaches(db, a['object'], b['object']) or _reaches(db, b['object'], a['object']):
        return 'agree'
    return 'unresolved'


def _all_different(db, x, y):
    """True when one owl:AllDifferent or owl:AllDisjointClasses list holds both entities."""
    return db.execute("""WITH RECURSIVE walk(owner,node) AS (
        SELECT f.subject,f.object FROM active_fact f JOIN active_fact d ON d.subject=f.subject AND d.predicate='rdf:type'
          AND d.object IN ('owl:AllDifferent','owl:AllDisjointClasses')
          WHERE f.predicate IN ('owl:members','owl:distinctMembers')
        UNION SELECT w.owner,r.object FROM walk w JOIN active_fact r ON r.subject=w.node AND r.predicate='rdf:rest')
        SELECT 1 FROM walk w JOIN active_fact m ON m.subject=w.node AND m.predicate='rdf:first'
        WHERE m.object IN (?,?) GROUP BY w.owner HAVING count(DISTINCT m.object)=2""", (x, y)).fetchone() is not None


def _records(cursor):
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def find_value_conflicts(db, versions):
    """The groups of values that disagree for one subject and one property that allows one value.

    versions maps the ID of each rule of the run to its version. Result rows: rule_id, version, subject, property,
    status ('conflict': at least two values cannot both hold; 'unresolved': no fact states that the values differ), premises (the declaration and the claims) and values (the claims).
    """
    found = {}
    for rule_id, sql in ONE_VALUE.items():
        if rule_id not in versions:
            continue
        for declaration, subject, predicate, of_class in db.execute(sql).fetchall():
            if (subject, predicate) in found:
                continue
            rows = _records(db.execute('SELECT * FROM active_fact WHERE subject=? AND predicate=? ORDER BY fact_id',
                                       (subject, predicate)))
            declared = json.loads(declaration)
            if of_class:
                typed = {row['object']: db.execute(
                    "SELECT fact_id FROM active_fact WHERE subject=? AND predicate='rdf:type' AND object=?",
                    (row['object'], of_class)).fetchone() for row in rows if row['object_kind'] == 'entity'}
                rows = [row for row in rows if typed.get(row['object'])]
                declared += [typed[row['object']][0] for row in rows]
            values, states = {}, set()
            for i, a in enumerate(rows):
                for b in rows[i + 1:]:
                    state = relation_of_values(db, a, b)
                    if state in ('different', 'unresolved'):
                        states.add(state)
                        values.update({a['fact_id']: a, b['fact_id']: b})
            if values:
                found[subject, predicate] = dict(
                    rule_id=rule_id, version=versions[rule_id], subject=subject, property=predicate,
                    status='conflict' if 'different' in states else 'unresolved',
                    premises=list(dict.fromkeys(declared + sorted(values))), values=list(values.values()))
    return list(found.values())


def saturate(db, rules, store, identity='hold', blocked=()):
    """Run the rules over the view active_fact to the fixed point. store(batch, round) writes the new facts.

    batch maps a fact ID to (subject, predicate, object, kind, datatype, language, premises, rule ID, version).
    blocked holds the fact IDs that no rule may add. Result: the round count and the held identities of
    SHARED_VALUE_RULES, as {(x, y): (rule ID, version, premises)}.
    """
    total_rounds, shared = 0, {}
    needed, present = required_predicates(db, rules), set()

    def can_match(rule_id):
        for predicate in needed[rule_id] - present:
            if not db.execute('SELECT 1 FROM active_fact WHERE predicate=? LIMIT 1', (predicate,)).fetchone():
                return False
            present.add(predicate)
        return True

    for stratum in sorted({r[3] for r in rules}):
        layer = [r for r in rules if r[3] <= stratum]
        while True:
            total_rounds += 1
            if total_rounds > MAX_ROUNDS:
                raise ValueError('no fixed point within the round limit')
            added = 0
            for rule_id, version, _kind, _stratum, _priority, head_predicate, body in layer:
                if not can_match(rule_id):
                    continue
                batch = {}
                for fid, s, p, o, kind, datatype, language, premises in _rows(db, rule_id, head_predicate, body):
                    if fid in batch or fid in blocked or db.execute(
                            'SELECT 1 FROM active_fact WHERE fact_id=?', (fid,)).fetchone():
                        continue
                    if identity == 'hold' and p == SAME and rule_id in ONE_VALUE_RULES + SHARED_VALUE_RULES:
                        if rule_id in SHARED_VALUE_RULES and s < o:
                            shared.setdefault((s, o), (rule_id, version, json.loads(premises)))
                        continue
                    batch[fid] = (s, p, o, kind, datatype, language, json.loads(premises), rule_id, version)
                store(batch, total_rounds)
                added += len(batch)
            if not added:
                break
    return total_rounds, shared


# Each query returns the declaration premises as a JSON array, then the subject and the property. The values follow
# from active_fact, except for cls-maxqc3, which counts the values of one class.
_RESTRICTION = """SELECT json_array(m.fact_id,q.fact_id%s,t.fact_id),t.subject,q.object%s FROM active_fact m
  JOIN active_fact q ON q.subject=m.subject AND q.predicate='owl:onProperty'%s
  JOIN active_fact t ON t.predicate='rdf:type' AND t.object=m.subject AND t.object_kind='entity'
  WHERE m.predicate='%s' AND m.object='1' AND m.datatype='xsd:nonNegativeInteger'%s"""
_ON_CLASS = " JOIN active_fact c ON c.subject=m.subject AND c.predicate='owl:onClass'"
ONE_VALUE = {
    'owl2rl:prp-fp': """SELECT DISTINCT json_array(d.fact_id),f.subject,f.predicate,NULL FROM active_fact d
        JOIN active_fact f ON f.predicate=d.subject
        WHERE d.predicate='rdf:type' AND d.object='owl:FunctionalProperty' AND d.object_kind='entity'""",
    'owl2rl:cls-maxc2': _RESTRICTION % ('', ',NULL', '', 'owl:maxCardinality', ''),
    'owl2rl:cls-maxqc3': _RESTRICTION % (',c.fact_id', ',c.object', _ON_CLASS, 'owl:maxQualifiedCardinality',
                                         " AND c.object<>'owl:Thing'"),
    'owl2rl:cls-maxqc4': _RESTRICTION % (',c.fact_id', ',NULL', _ON_CLASS, 'owl:maxQualifiedCardinality',
                                         " AND c.object='owl:Thing'"),
}
# A value that is narrower than another value agrees with it: stainless steel is a steel.
NARROWER = ('rdfs:subClassOf', 'skos:broader', 'skos:broaderTransitive', 'skos:exactMatch', 'owl:equivalentClass',
            'rdf:type', SAME)


def applicability(annotations):
    """The declared applicability of a fact: the object 'applicability' of its annotations, or an empty object."""
    value = json.loads(annotations).get('applicability') if annotations else None
    return value if isinstance(value, dict) else {}


def _number(kind, value, datatype):
    if kind != 'literal' or datatype not in NUMERIC:
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _reaches(db, start, goal):
    """True when start reaches goal through NARROWER relations of the active facts."""
    marks = ','.join('?' * len(NARROWER))
    return db.execute(f"""WITH RECURSIVE up(node) AS (SELECT ? UNION
        SELECT f.object FROM up JOIN active_fact f ON f.subject=up.node AND f.predicate IN ({marks}) AND f.object_kind='entity')
        SELECT 1 FROM up WHERE node=?""", (start, *NARROWER, goal)).fetchone() is not None


def relation_of_values(db, a, b):
    """How two values of a property that allows one value relate. a and b are rows of active_fact as a dict.

    'agree'       equal numbers, one text in two languages, a stated identity, or one value narrower than the other.
    'conditions'  both facts declare an applicability, and one shared condition has two values.
    'different'   two literals, or two entities that a fact states to be different or disjoint.
    'unresolved'  two entities with no statement on their identity: two values, or two names of one thing.
    """
    left, right = applicability(a['annotations']), applicability(b['annotations'])
    if any(key in right and right[key] != value for key, value in left.items()):
        return 'conditions'
    kinds = (a['object_kind'], b['object_kind'])
    if kinds == ('literal', 'literal'):
        x, y = (_number('literal', v['object'], v['datatype']) for v in (a, b))
        if x is not None and y is not None:
            return 'agree' if x == y else 'different'
        translated = a['language'] and b['language'] and a['language'] != b['language']
        return 'agree' if a['object'] == b['object'] or translated else 'different'
    if kinds != ('entity', 'entity'):
        return 'different'
    if db.execute("""SELECT 1 FROM active_fact WHERE predicate IN ('owl:differentFrom','owl:disjointWith')
                     AND ((subject=? AND object=?) OR (subject=? AND object=?))""",
                  (a['object'], b['object'], b['object'], a['object'])).fetchone() or _all_different(db, a['object'], b['object']):
        return 'different'
    if _reaches(db, a['object'], b['object']) or _reaches(db, b['object'], a['object']):
        return 'agree'
    return 'unresolved'


def _all_different(db, x, y):
    """True when one owl:AllDifferent or owl:AllDisjointClasses list holds both entities."""
    return db.execute("""WITH RECURSIVE walk(owner,node) AS (
        SELECT f.subject,f.object FROM active_fact f JOIN active_fact d ON d.subject=f.subject AND d.predicate='rdf:type'
          AND d.object IN ('owl:AllDifferent','owl:AllDisjointClasses')
          WHERE f.predicate IN ('owl:members','owl:distinctMembers')
        UNION SELECT w.owner,r.object FROM walk w JOIN active_fact r ON r.subject=w.node AND r.predicate='rdf:rest')
        SELECT 1 FROM walk w JOIN active_fact m ON m.subject=w.node AND m.predicate='rdf:first'
        WHERE m.object IN (?,?) GROUP BY w.owner HAVING count(DISTINCT m.object)=2""", (x, y)).fetchone() is not None


def _records(cursor):
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor]


def find_value_conflicts(db, versions):
    """The groups of values that disagree for one subject and one property that allows one value.

    versions maps the ID of each rule of the run to its version. Result rows: rule_id, version, subject, property,
    status ('conflict': at least two values cannot both hold; 'unresolved': no fact states that the values differ), premises (the declaration and the claims) and values (the claims).
    """
    found = {}
    for rule_id, sql in ONE_VALUE.items():
        if rule_id not in versions:
            continue
        for declaration, subject, predicate, of_class in db.execute(sql).fetchall():
            if (subject, predicate) in found:
                continue
            rows = _records(db.execute('SELECT * FROM active_fact WHERE subject=? AND predicate=? ORDER BY fact_id',
                                       (subject, predicate)))
            declared = json.loads(declaration)
            if of_class:
                typed = {row['object']: db.execute(
                    "SELECT fact_id FROM active_fact WHERE subject=? AND predicate='rdf:type' AND object=?",
                    (row['object'], of_class)).fetchone() for row in rows if row['object_kind'] == 'entity'}
                rows = [row for row in rows if typed.get(row['object'])]
                declared += [typed[row['object']][0] for row in rows]
            values, states = {}, set()
            for i, a in enumerate(rows):
                for b in rows[i + 1:]:
                    state = relation_of_values(db, a, b)
                    if state in ('different', 'unresolved'):
                        states.add(state)
                        values.update({a['fact_id']: a, b['fact_id']: b})
            if values:
                found[subject, predicate] = dict(
                    rule_id=rule_id, version=versions[rule_id], subject=subject, property=predicate,
                    status='conflict' if 'different' in states else 'unresolved',
                    premises=list(dict.fromkeys(declared + sorted(values))), values=list(values.values()))
    return list(found.values())


def stored_value_conflicts(db):
    """The value conflicts of the last run, each with its claims, their sources and the count of the conclusions whose
    stored proof uses the claim. It writes no row."""
    result = []
    for violation, subject, name, rule_id, annotations in db.execute(
            """SELECT f.fact_id,f.subject,f.object,t.rule_id,f.annotations FROM kb_fact f JOIN kb_fact_trace t USING(fact_id)
               WHERE f.predicate=? AND instr(f.object,t.rule_id||'#')=1 ORDER BY f.subject,f.object""", (VIOLATION,)).fetchall():
        predicate = name[len(rule_id) + 1:]
        values = _records(db.execute(
            """SELECT f.fact_id,f.object,f.object_kind,f.datatype,f.origin,f.passage_id,f.valid_from,f.valid_until,f.annotations
               FROM kb_fact_premise p JOIN kb_fact f ON f.fact_id=p.premise_fact_id
               WHERE p.fact_id=? AND f.subject=? AND f.predicate=? ORDER BY f.object""", (violation, subject, predicate)))
        for value in values:
            value['dependent_facts'] = db.execute(
                """WITH RECURSIVE use(fact_id) AS (SELECT ? UNION
                     SELECT p.fact_id FROM use JOIN kb_fact_premise p ON p.premise_fact_id=use.fact_id)
                   SELECT count(*) FROM use JOIN kb_fact f USING(fact_id) WHERE f.fact_id<>? AND f.predicate<>?""",
                (value['fact_id'], value['fact_id'], VIOLATION)).fetchone()[0]
        result.append(dict(violation_fact_id=violation, subject=subject, property=predicate, rule_id=rule_id,
                           status=json.loads(annotations or '{}').get('status'), values=values, decision='owner'))
    return result


def _trial(db, as_of, rules, without):
    """The facts that the rules derive at the date when the facts of without are absent, as {fact ID: triple}.

    The rows go to a temporary table. The knowledge base does not change, so a read-only connection is sufficient."""
    db.execute('CREATE TEMP TABLE trial_fact AS SELECT * FROM main.kb_fact WHERE 0')
    db.execute('CREATE UNIQUE INDEX temp.trial_fact_id ON trial_fact(fact_id)')
    db.execute('CREATE INDEX temp.trial_fact_terms ON trial_fact(subject,predicate)')
    db.execute('CREATE INDEX temp.trial_fact_object ON trial_fact(predicate,object)')
    hidden = ','.join(map(_literal, without)) or "''"
    date = _literal(as_of)
    db.execute(f"""CREATE TEMP VIEW active_fact AS SELECT * FROM main.kb_fact WHERE origin='asserted'
        AND subject NOT GLOB '{OCCURRENCE_PREFIX}*' AND predicate NOT GLOB '{OCCURRENCE_PREFIX}*'
        AND (object_kind='literal' OR object NOT GLOB '{OCCURRENCE_PREFIX}*')
        AND (valid_from IS NULL OR valid_from<={date}) AND (valid_until IS NULL OR valid_until>{date})
        AND fact_id NOT IN ({hidden}) UNION ALL SELECT * FROM temp.trial_fact""")
    result = {}

    def store(batch, _round):
        for fid, (s, p, o, kind, datatype, language, *_) in batch.items():
            db.execute("INSERT INTO temp.trial_fact(fact_id,subject,predicate,object,object_kind,datatype,language,origin) "
                       "VALUES(?,?,?,?,?,?,?,'derived')", (fid, s, p, o, kind, datatype, language))
            result[fid] = [s, p, o]
    try:
        saturate(db, rules, store, blocked=set(without))
    finally:
        db.execute('DROP VIEW temp.active_fact')
        db.execute('DROP TABLE temp.trial_fact')
    return result


def compare_choices(db, violation_fact_id):
    """What follows from each value of one stored value conflict, for the person who decides.

    One trial run for each value leaves out the other claims. holds_in_every_choice counts the conclusions that the
    decision does not change. only_here lists the conclusions that need this choice. The function selects no value.
    """
    register(db)
    conflict = next((row for row in stored_value_conflicts(db) if row['violation_fact_id'] == violation_fact_id), None)
    if conflict is None:
        raise ValueError('unknown value conflict ' + violation_fact_id)
    as_of = db.execute('SELECT as_of FROM kb_reasoning_run').fetchone()[0]
    rules, _ = runnable_rules(db, active_rules(db, as_of))
    claims = [value['fact_id'] for value in conflict['values']]
    outcomes = {fid: _trial(db, as_of, rules, [c for c in claims if c != fid]) for fid in claims}
    common = set.intersection(*(set(rows) for rows in outcomes.values()))
    choices = []
    for value in conflict['values']:
        others = set().union(*(rows for key, rows in outcomes.items() if key != value['fact_id']))
        only = sorted(triple for fid, triple in outcomes[value['fact_id']].items() if fid not in others)
        choices.append(dict(object=value['object'], fact_id=value['fact_id'], passage_id=value['passage_id'],
                            only_here=only[:LIMIT_ROWS], only_here_count=len(only)))
    return dict(violation_fact_id=violation_fact_id, subject=conflict['subject'], property=conflict['property'],
                status=conflict['status'], as_of=as_of, choices=choices, holds_in_every_choice=len(common), decision='owner')


def ground(triple, bound):
    return [bound.get(term, term) for term in triple[:3]] + list(triple[3:])


def unify(pattern, values, bound):
    """The variable values that make the pattern equal to the triple values, or None."""
    result = dict(bound)
    for term, value in zip(pattern[:3], values):
        if result.setdefault(term, value) != value if _is_var(term) else term != value:
            return None
    return result


def smallest_gap(db, body, bound, premises=(), limit=None):
    """The smallest set of patterns of body that no active fact meets: (missing, premises, variable values).

    bound holds the values that are known. With limit (a list of patterns), the result is None unless it is smaller."""
    def search(todo, bound, missing, premises, best):
        if best and len(missing) >= len(best[0]):
            return best
        if not todo:
            return missing, premises, bound
        # The pattern with the most bound terms comes first.
        todo = sorted(todo, key=lambda triple: sum(_is_var(term) for term in ground(triple, bound)[:3]))
        triple, rest = ground(todo[0], bound), todo[1:]
        known = [(column, term) for column, term in zip(('subject', 'predicate', 'object'), triple) if not _is_var(term)]
        if len(triple) > 3:
            known.append(('object_kind', triple[3]))
        if len(triple) > 4:
            known.append(('datatype', triple[4]))
        where = ' AND '.join(f'{column}=?' for column, _ in known) or '1'
        for row in db.execute(f'SELECT fact_id,subject,predicate,object FROM active_fact WHERE {where}',
                              [term for _, term in known]):
            extended = unify(triple, row[1:], bound)
            if extended is not None:
                best = search(rest, extended, missing, premises + [row[0]], best)
                if best and not best[0]:
                    return best
        return search(rest, bound, missing + [todo[0]], premises, best)

    start = None if limit is None else (limit, None, None)
    found = search(list(body), dict(bound), [], list(premises), start)
    return None if found is start else found


def missing_premises(db, goal, as_of, kinds=('kb',), limit=LIMIT_ROWS):
    """The rules that can conclude the goal triple, each with the smallest set of body patterns that no active fact meets.

    A row holds rule_id, version, missing (patterns, a free term starts with '?'), premises (fact IDs that exist) and
    unless (the exception groups, which this function does not evaluate). The row with the fewest missing patterns comes
    first. An empty list states that no pattern rule of kinds concludes the goal. The function writes no row.
    """
    db.execute('DROP VIEW IF EXISTS temp.active_fact')
    db.execute(ACTIVE_FACT % (_literal(as_of), _literal(as_of)))
    patterns = {(row[0], row[1]): row[2] for row in db.execute(
        'SELECT rule_id,version,body_pattern FROM kb_inference_rule WHERE body_pattern IS NOT NULL')}

    result = []
    try:
        for rule_id, version, *_ in active_rules(db, as_of, kinds):
            pattern = json.loads(patterns.get((rule_id, version)) or 'null')
            if not pattern:
                continue
            bound, unified = {}, True
            for term, value in zip(pattern['head'][:3], goal):
                unified = unified and (bound.setdefault(term, value) == value if _is_var(term) else term == value)
            if not unified:
                continue
            missing, premises, final = smallest_gap(db, pattern['body'], bound)
            result.append(dict(rule_id=rule_id, version=version, missing=[ground(triple, final) for triple in missing],
                               premises=premises, unless=[[ground(t, final) for t in group] for group in pattern['negated']]))
    finally:
        db.execute('DROP VIEW temp.active_fact')
    return sorted(result, key=lambda row: (len(row['missing']), row['rule_id']))[:limit]


def reason(db, as_of, kinds=('owl2rl', 'kb'), identity='hold', leave_out_unstratified=False):
    """Recompute all derived facts for the date as_of. Returns the run summary.

    An asserted fact outside its validity dates is inactive. When a rule derives the same triple at the date,
    the existing row gets a trace and becomes active through it; its origin stays 'asserted'.
    identity: 'hold' or 'merge' (module text). With leave_out_unstratified, a rule of kind kb whose negation is not
    stratified does not run (runnable_rules), and excluded_rules of the summary names it. Without it, such a rule stops the run.
    """
    if identity not in ('hold', 'merge'):
        raise ValueError('identity is hold or merge')
    register(db)
    rules = active_rules(db, as_of, kinds)
    digest = rule_digest(db, rules)
    excluded = {}
    if leave_out_unstratified:
        rules, excluded = runnable_rules(db, rules)
    check_stratification(db, rules)
    run_id = _identity('run', as_of, digest)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        clear_derived(db)
        write(db, 'kb_reasoning_run', (run_id, as_of, digest), columns=('run_id', 'as_of', 'rule_digest'))
        db.execute('DROP VIEW IF EXISTS temp.active_fact')
        db.execute(ACTIVE_FACT % (_literal(as_of), _literal(as_of)))

        def store(batch, round_, annotations=None):
            for fid, (s, p, o, kind, datatype, language, _premises, _rule, _version) in batch.items():
                if not db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (fid,)).fetchone():
                    write(db, 'kb_fact', (fid, s, p, o, kind, datatype, language, 'derived', run_id, annotations),
                          columns=('fact_id', 'subject', 'predicate', 'object', 'object_kind', 'datatype',
                                   'language', 'origin', 'run_id', 'annotations'))
            for fid, (*_, premises, rule_id, version) in batch.items():
                write(db, 'kb_fact_trace', (fid, rule_id, version, run_id, round_))
                write(db, 'kb_fact_premise', rows=[(fid, i, premise) for i, premise in enumerate(premises)])

        total_rounds, shared = saturate(db, rules, store, identity)
        check_stable(db, rules, run_id)
        possible = 0
        if identity == 'hold':
            for row in find_value_conflicts(db, {rule[0]: rule[1] for rule in rules}):
                name = f"{row['rule_id']}#{row['property']}"
                store({fact_id(row['subject'], VIOLATION, name, 'literal'): (
                    row['subject'], VIOLATION, name, 'literal', None, None, row['premises'], row['rule_id'], row['version'])},
                    total_rounds, json.dumps(dict(status=row['status'])))
            for (x, y), (rule_id, version, premises) in shared.items():
                if db.execute('SELECT 1 FROM active_fact WHERE subject=? AND predicate=? AND object=?', (x, SAME, y)).fetchone():
                    continue
                pair = [dict(object=term, object_kind='entity', annotations=None) for term in (x, y)]
                if relation_of_values(db, *pair) == 'different':
                    terms = (x, VIOLATION, f'{rule_id}#{y}', 'literal')
                else:
                    terms = (x, POSSIBLE_IDENTITY, y, 'entity')
                    possible += 1
                store({fact_id(*terms): (*terms, None, None, premises, rule_id, version)}, total_rounds)
        missing = db.execute("""SELECT count(*) FROM kb_fact_premise p WHERE NOT EXISTS
            (SELECT 1 FROM kb_fact f WHERE f.fact_id=p.premise_fact_id)""").fetchone()[0]
        if missing:
            raise ValueError('a rule cites a premise that is not a fact')
        violations = run.count.get(VIOLATION, 0)
        write(db, 'kb_reasoning_run', changes={'rounds': run.rounds, 'derived': len(run.new), 'inconsistencies': violations},
              where='run_id=?', params=(run_id,))
        by_rule = dict(db.execute('SELECT rule_id,count(*) FROM kb_fact_trace WHERE run_id=? GROUP BY rule_id ORDER BY 2 DESC,1',
                                  (run_id,)).fetchall())
        db.execute('DROP VIEW temp.active_fact')
    return dict(run_id=run_id, as_of=as_of, rules=len(rules), rounds=total_rounds, derived=derived,
                inconsistencies=violations, derived_by_rule=by_rule, value_conflicts=stored_value_conflicts(db),
                possible_identities=possible,
                excluded_rules=[dict(rule_id=key, problems=sorted(value)) for key, value in sorted(excluded.items())])


def _add_conflicts(db, run, rules):
    """Add the value conflicts and the possible identities to a finished run, and run the rules that read them.

    Result: {fact ID: annotations of the conflict} and the count of the possible identities. A rule that reads a
    conflict can conclude a fact that makes another conflict, so the steps repeat until no conflict is new."""
    versions = {rule[0]: rule[1] for rule in rules}
    states, possible = {}, 0

    def add(terms, premises, rule_id, version, annotations=None):
        terms = (*terms, None, None)
        fid = stored_fact_id(db, terms) or fact_id(*terms)
        if fid in run.known:
            return False
        run.add(fid, terms, annotations=annotations)
        run.new[fid] = (*terms, premises, rule_id, version, run.rounds)
        states[fid] = annotations
        return True

    while True:
        before = len(run.new)
        for row in find_value_conflicts(db, versions):
            add((row['subject'], VIOLATION, f"{row['rule_id']}#{row['property']}", 'literal'), row['premises'],
                row['rule_id'], row['version'], json.dumps(dict(status=row['status'])))
        for (x, y), (rule_id, version, premises) in sorted(run.shared.items()):
            if db.execute('SELECT 1 FROM active_fact WHERE subject=? AND predicate=? AND object=?', (x, SAME, y)).fetchone():
                continue
            pair = [dict(object=term, object_kind='entity', annotations=None) for term in (x, y)]
            if relation_of_values(db, *pair) == 'different':
                add((x, VIOLATION, f'{rule_id}#{y}', 'literal'), premises, rule_id, version)
            else:
                possible += add((x, POSSIBLE_IDENTITY, y, 'entity'), premises, rule_id, version)
        if len(run.new) == before:
            return states, possible
        run.run()


def _write_run(db, run, run_id, states):
    """Write the derived facts of a run with their traces and premises."""
    facts, traces, premises = [], [], []
    stored = {row[0] for row in db.execute('SELECT fact_id FROM kb_fact')}
    for fid, (*terms, used, rule_id, version, round_) in run.new.items():
        if fid not in stored:
            facts.append((fid, *terms, 'derived', run_id, states.get(fid)))
        traces.append((fid, rule_id, version, run_id, round_))
        premises += [(fid, position, premise) for position, premise in enumerate(used)]
    if facts:
        write(db, 'kb_fact', rows=facts, columns=('fact_id', 'subject', 'predicate', 'object', 'object_kind', 'datatype',
                                                  'language', 'origin', 'run_id', 'annotations'))
    if traces:
        write(db, 'kb_fact_trace', rows=traces)
    if premises:
        write(db, 'kb_fact_premise', rows=premises)


PROOF_TREE = """WITH RECURSIVE step(fact_id) AS (SELECT ?1
    UNION SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
"""
# The passages of the stored proof. An asserted fact with a trace is active through its rule only, so its own
# passage supports the assertion of its validity dates and not the derivation.
SUPPORT_PASSAGES = PROOF_TREE + """SELECT f.passage_id FROM step JOIN kb_fact f USING(fact_id)
    LEFT JOIN kb_fact_trace t USING(fact_id)
    WHERE f.passage_id IS NOT NULL AND (t.fact_id IS NULL OR f.origin='derived')
  UNION SELECT r.passage_id FROM step JOIN kb_fact_trace t USING(fact_id)
    JOIN kb_inference_rule r USING(rule_id,version) ORDER BY 1"""
RULE_CHANGES = PROOF_TREE + """SELECT * FROM (SELECT DISTINCT t.rule_id,t.version,
    (SELECT max(v.version) FROM kb_inference_rule v WHERE v.rule_id=t.rule_id AND v.status='active'
      AND (v.valid_from IS NULL OR v.valid_from<=?2) AND (v.valid_until IS NULL OR v.valid_until>?2)) AS selected
    FROM step JOIN kb_fact_trace t USING(fact_id)) WHERE selected IS NOT version ORDER BY 1,2"""
INACTIVE_PREMISES = PROOF_TREE + """SELECT f.fact_id,f.valid_from,f.valid_until FROM step JOIN kb_fact f USING(fact_id)
    WHERE f.origin='asserted' AND f.fact_id NOT IN (SELECT fact_id FROM kb_fact_trace)
      AND (f.valid_from>?2 OR f.valid_until<=?2) ORDER BY 1"""
DERIVED_MARKS = """
WITH RECURSIVE step(fact_id) AS (
  SELECT fact_id FROM kb_fact_trace WHERE fact_id=?
  UNION SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
SELECT DISTINCT f.fact_id,m.entity_id,m.meaning_id,m.definition_mark,g.case_id
FROM step JOIN kb_fact f USING(fact_id)
JOIN kb_meaning m ON m.entity_id IN (f.subject,f.predicate,CASE WHEN f.object_kind='entity' THEN f.object END)
LEFT JOIN kb_vocabulary_gap g ON g.record_table='kb_meaning' AND g.record_id=m.meaning_id
JOIN kb_entity e ON e.entity_id=m.entity_id
WHERE (m.definition_mark IS NOT NULL OR g.case_id IS NOT NULL)
  AND (m.valid_from IS NULL OR m.valid_from<=?2) AND (m.valid_until IS NULL OR m.valid_until>?2)
  AND (e.valid_from IS NULL OR e.valid_from<=?2) AND (e.valid_until IS NULL OR e.valid_until>?2)
ORDER BY 1,2,3,5"""
# kb_fact_trace holds one row per fact: a reader takes no count of independent proofs from it.
PROOF_SCOPE = 'one stored path; other derivations can exist'


class ProofReader:
    """Read the stored proof of a fact and the conditions that limit it. It writes no row and runs no rule."""

    def __init__(self, db):
        self.db = db
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.available = {'kb_fact', 'kb_fact_trace', 'kb_fact_premise', 'kb_inference_rule', 'kb_reasoning_run'} <= tables
        self.exceptions = 'kb_rule_exception' in tables
        self.marks = {'kb_meaning', 'kb_entity', 'kb_vocabulary_gap'} <= tables and any(
            row[1] == 'definition_mark' for row in db.execute('PRAGMA table_info(kb_meaning)'))
        self._violations = None

    def support(self, fact_id):
        """The passages of the stored proof: the premises without a trace and the rules."""
        return [row[0] for row in self.db.execute(SUPPORT_PASSAGES, (fact_id,))]

    def derivation(self, fact_id):
        """The trace of one fact with its run, ordered premises and limits, or None without a trace.

        freshness is 'stale' when a rule version or a premise date of the proof differs from the run. Else it is
        'unknown': this read does not detect a fact or a rule that a later load added.
        """
        row = self.available and self.db.execute(
            """SELECT t.rule_id,t.version,t.round,t.run_id,u.as_of,r.passage_id,f.origin FROM kb_fact_trace t
               JOIN kb_fact f USING(fact_id) LEFT JOIN kb_reasoning_run u ON u.run_id=t.run_id
               LEFT JOIN kb_inference_rule r ON r.rule_id=t.rule_id AND r.version=t.version WHERE t.fact_id=?""",
            (fact_id,)).fetchone()
        if not row:
            return None
        rule_id, version, round_, run_id, as_of, passage, origin = row
        result = dict(rule_id=rule_id, version=version, rule_passage_id=passage, run_id=run_id, as_of=as_of, round=round_,
                      premise_fact_ids=[p[0] for p in self.db.execute(
                          'SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position', (fact_id,))],
                      proof_scope=PROOF_SCOPE, freshness='unknown')
        if origin == 'asserted':
            result['assertion_active'] = False
        negated = self.exceptions and self.db.execute(
            'SELECT negated_predicate,description,passage_id FROM kb_rule_exception WHERE rule_id=? AND version=? '
            'ORDER BY position', (rule_id, version)).fetchall()
        if negated:
            result['exceptions'] = [dict(negated_predicate=r[0], description=r[1], passage_id=r[2]) for r in negated]
        result.update(self.staleness(fact_id, as_of))
        if not self.marks:
            marks = [dict(missing='completeness check', reason='meaning mark columns unavailable')]
        else:
            marks = [dict(missing='definition', premise_fact_id=r[0], entity_id=r[1], meaning_id=r[2], mark=r[3], case_id=r[4])
                     for r in self.db.execute(DERIVED_MARKS, (fact_id, as_of or ''))] if as_of else []
        if marks:
            result.update(incomplete=marks[:LIMIT_ROWS], incomplete_count=len(marks))
        return result

    def staleness(self, fact_id, as_of):
        """The stale mark of the proof of one fact against the run date, or nothing."""
        if as_of is None:
            return {}
        changes = [dict(reason='rule version differs', rule_id=r[0], version=r[1], selected_version=r[2])
                   for r in self.db.execute(RULE_CHANGES, (fact_id, as_of))]
        changes += [dict(reason='premise outside its validity dates', premise_fact_id=r[0], valid_from=r[1],
                         valid_until=r[2]) for r in self.db.execute(INACTIVE_PREMISES, (fact_id, as_of))]
        if not changes:
            return {}
        return dict(freshness='stale', mismatches=changes[:LIMIT_ROWS], mismatch_count=len(changes))

    def conflicts(self, fact_id):
        """The stored violations whose premises include the fact or a fact of its proof, with every premise of each."""
        if not self.available:
            return []
        if self._violations is None:
            self._violations = {}
            for violation, premise in self.db.execute(
                    'SELECT f.fact_id,p.premise_fact_id FROM kb_fact f JOIN kb_fact_premise p USING(fact_id) '
                    'WHERE f.predicate=? ORDER BY f.fact_id,p.position', (VIOLATION,)):
                self._violations.setdefault(violation, []).append(premise)
        if not self._violations:
            return []
        tree = {row[0] for row in self.db.execute(PROOF_TREE + 'SELECT fact_id FROM step', (fact_id,))}
        found = []
        for violation, premises in self._violations.items():
            shared = [premise for premise in premises if premise in tree]
            if shared and violation != fact_id:
                subject, rule_id, as_of = self.db.execute(
                    "SELECT f.subject,CASE WHEN instr(f.object,t.rule_id||'#')=1 THEN t.rule_id ELSE f.object END,u.as_of FROM kb_fact f LEFT JOIN kb_fact_trace t USING(fact_id) "
                    'LEFT JOIN kb_reasoning_run u ON u.run_id=t.run_id WHERE f.fact_id=?', (violation,)).fetchone()
                found.append(dict(violation_fact_id=violation, subject=subject, rule_id=rule_id,
                                  premise_fact_ids=premises, shared_premise_fact_ids=shared, as_of=as_of,
                                  freshness='unknown') | self.staleness(violation, as_of))
        return found


PROOF_TREE = """WITH RECURSIVE step(fact_id) AS (SELECT ?1
    UNION SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
"""
# The passages of the stored proof. An asserted fact with a trace is active through its rule only, so its own
# passage supports the assertion of its validity dates and not the derivation.
SUPPORT_PASSAGES = PROOF_TREE + """SELECT f.passage_id FROM step JOIN kb_fact f USING(fact_id)
    LEFT JOIN kb_fact_trace t USING(fact_id)
    WHERE f.passage_id IS NOT NULL AND (t.fact_id IS NULL OR f.origin='derived')
  UNION SELECT r.passage_id FROM step JOIN kb_fact_trace t USING(fact_id)
    JOIN kb_inference_rule r USING(rule_id,version) ORDER BY 1"""
RULE_CHANGES = PROOF_TREE + """SELECT * FROM (SELECT DISTINCT t.rule_id,t.version,
    (SELECT max(v.version) FROM kb_inference_rule v WHERE v.rule_id=t.rule_id AND v.status='active'
      AND (v.valid_from IS NULL OR v.valid_from<=?2) AND (v.valid_until IS NULL OR v.valid_until>?2)) AS selected
    FROM step JOIN kb_fact_trace t USING(fact_id)) WHERE selected IS NOT version ORDER BY 1,2"""
INACTIVE_PREMISES = PROOF_TREE + """SELECT f.fact_id,f.valid_from,f.valid_until FROM step JOIN kb_fact f USING(fact_id)
    WHERE f.origin='asserted' AND f.fact_id NOT IN (SELECT fact_id FROM kb_fact_trace)
      AND (f.valid_from>?2 OR f.valid_until<=?2) ORDER BY 1"""
DERIVED_MARKS = """
WITH RECURSIVE step(fact_id) AS (
  SELECT fact_id FROM kb_fact_trace WHERE fact_id=?
  UNION SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
SELECT DISTINCT f.fact_id,m.entity_id,m.meaning_id,m.definition_mark,g.case_id
FROM step JOIN kb_fact f USING(fact_id)
JOIN kb_meaning m ON m.entity_id IN (f.subject,f.predicate,CASE WHEN f.object_kind='entity' THEN f.object END)
LEFT JOIN kb_vocabulary_gap g ON g.record_table='kb_meaning' AND g.record_id=m.meaning_id
JOIN kb_entity e ON e.entity_id=m.entity_id
WHERE (m.definition_mark IS NOT NULL OR g.case_id IS NOT NULL)
  AND (m.valid_from IS NULL OR m.valid_from<=?2) AND (m.valid_until IS NULL OR m.valid_until>?2)
  AND (e.valid_from IS NULL OR e.valid_from<=?2) AND (e.valid_until IS NULL OR e.valid_until>?2)
ORDER BY 1,2,3,5"""
# kb_fact_trace holds one row per fact: a reader takes no count of independent proofs from it.
PROOF_SCOPE = 'one stored path; other derivations can exist'


class ProofReader:
    """Read the stored proof of a fact and the conditions that limit it. It writes no row and runs no rule."""

    def __init__(self, db):
        self.db = db
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        self.available = {'kb_fact', 'kb_fact_trace', 'kb_fact_premise', 'kb_inference_rule', 'kb_reasoning_run'} <= tables
        self.exceptions = 'kb_rule_exception' in tables
        self.marks = {'kb_meaning', 'kb_entity', 'kb_vocabulary_gap'} <= tables and any(
            row[1] == 'definition_mark' for row in db.execute('PRAGMA table_info(kb_meaning)'))
        self._violations = None

    def support(self, fact_id):
        """The passages of the stored proof: the premises without a trace and the rules."""
        return [row[0] for row in self.db.execute(SUPPORT_PASSAGES, (fact_id,))]

    def derivation(self, fact_id):
        """The trace of one fact with its run, ordered premises and limits, or None without a trace.

        freshness is 'stale' when a rule version or a premise date of the proof differs from the run. Else it is
        'unknown': this read does not detect a fact or a rule that a later load added.
        """
        row = self.available and self.db.execute(
            """SELECT t.rule_id,t.version,t.round,t.run_id,u.as_of,r.passage_id,f.origin FROM kb_fact_trace t
               JOIN kb_fact f USING(fact_id) LEFT JOIN kb_reasoning_run u ON u.run_id=t.run_id
               LEFT JOIN kb_inference_rule r ON r.rule_id=t.rule_id AND r.version=t.version WHERE t.fact_id=?""",
            (fact_id,)).fetchone()
        if not row:
            return None
        rule_id, version, round_, run_id, as_of, passage, origin = row
        result = dict(rule_id=rule_id, version=version, rule_passage_id=passage, run_id=run_id, as_of=as_of, round=round_,
                      premise_fact_ids=[p[0] for p in self.db.execute(
                          'SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position', (fact_id,))],
                      proof_scope=PROOF_SCOPE, freshness='unknown')
        if origin == 'asserted':
            result['assertion_active'] = False
        negated = self.exceptions and self.db.execute(
            'SELECT negated_predicate,description,passage_id FROM kb_rule_exception WHERE rule_id=? AND version=? '
            'ORDER BY position', (rule_id, version)).fetchall()
        if negated:
            result['exceptions'] = [dict(negated_predicate=r[0], description=r[1], passage_id=r[2]) for r in negated]
        result.update(self.staleness(fact_id, as_of))
        if not self.marks:
            marks = [dict(missing='completeness check', reason='meaning mark columns unavailable')]
        else:
            marks = [dict(missing='definition', premise_fact_id=r[0], entity_id=r[1], meaning_id=r[2], mark=r[3], case_id=r[4])
                     for r in self.db.execute(DERIVED_MARKS, (fact_id, as_of or ''))] if as_of else []
        if marks:
            result.update(incomplete=marks[:LIMIT_ROWS], incomplete_count=len(marks))
        return result

    def staleness(self, fact_id, as_of):
        """The stale mark of the proof of one fact against the run date, or nothing."""
        if as_of is None:
            return {}
        changes = [dict(reason='rule version differs', rule_id=r[0], version=r[1], selected_version=r[2])
                   for r in self.db.execute(RULE_CHANGES, (fact_id, as_of))]
        changes += [dict(reason='premise outside its validity dates', premise_fact_id=r[0], valid_from=r[1],
                         valid_until=r[2]) for r in self.db.execute(INACTIVE_PREMISES, (fact_id, as_of))]
        if not changes:
            return {}
        return dict(freshness='stale', mismatches=changes[:LIMIT_ROWS], mismatch_count=len(changes))

    def conflicts(self, fact_id):
        """The stored violations whose premises include the fact or a fact of its proof, with every premise of each."""
        if not self.available:
            return []
        if self._violations is None:
            self._violations = {}
            for violation, premise in self.db.execute(
                    'SELECT f.fact_id,p.premise_fact_id FROM kb_fact f JOIN kb_fact_premise p USING(fact_id) '
                    'WHERE f.predicate=? ORDER BY f.fact_id,p.position', (VIOLATION,)):
                self._violations.setdefault(violation, []).append(premise)
        if not self._violations:
            return []
        tree = {row[0] for row in self.db.execute(PROOF_TREE + 'SELECT fact_id FROM step', (fact_id,))}
        found = []
        for violation, premises in self._violations.items():
            shared = [premise for premise in premises if premise in tree]
            if shared and violation != fact_id:
                subject, rule_id, as_of = self.db.execute(
                    "SELECT f.subject,CASE WHEN instr(f.object,t.rule_id||'#')=1 THEN t.rule_id ELSE f.object END,u.as_of FROM kb_fact f LEFT JOIN kb_fact_trace t USING(fact_id) "
                    'LEFT JOIN kb_reasoning_run u ON u.run_id=t.run_id WHERE f.fact_id=?', (violation,)).fetchone()
                found.append(dict(violation_fact_id=violation, subject=subject, rule_id=rule_id,
                                  premise_fact_ids=premises, shared_premise_fact_ids=shared, as_of=as_of,
                                  freshness='unknown') | self.staleness(violation, as_of))
        return found


def explain(db, root):
    """Return the derivation tree of one fact: each step with rule, premises and source passages.

    source_passages supports the stored proof. historical_passages holds the passage of each asserted fact that is
    active through its trace only. derivation and conflicts give the limits (ProofReader).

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
        s, p, o, kind, origin, passage, rule_id, version, rule_passage, round_, start, end = db.execute(
            """SELECT f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,t.rule_id,t.version,r.passage_id,t.round,
                      f.valid_from,f.valid_until
               FROM kb_fact f LEFT JOIN kb_fact_trace t USING(fact_id) LEFT JOIN kb_inference_rule r USING(rule_id,version)
               WHERE f.fact_id=?""", (fid,)).fetchone()
        steps.append(dict(fact_id=fid, depth=depth[fid], triple=[s, p, o], object_kind=kind, origin=origin,
                          passage_id=passage, rule=None if rule_id is None else dict(id=rule_id, version=version,
                          passage_id=rule_passage, round=round_), premises=premises_of[fid], valid_from=start,
                          valid_until=end))
        if rule_id is not None and origin == 'asserted':
            steps[-1]['assertion_active'] = False
    historical = {step['passage_id'] for step in steps if step.get('assertion_active') is False}
    passages = {step['passage_id'] for step in steps if step.get('assertion_active') is not False}
    passages |= {step['rule']['passage_id'] for step in steps if step['rule']}
    reader = ProofReader(db)
    conflicts = reader.conflicts(root)
    return dict(fact_id=root, steps=steps, source_passages=sorted(passages - {None}),
                historical_passages=sorted(historical - {None}), derivation=reader.derivation(root),
                conflicts=conflicts[:LIMIT_ROWS], conflict_count=len(conflicts))

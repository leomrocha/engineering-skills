"""Forward-chaining SQL engine over the ontology layer.

Rules are SELECT statements over the temporary table active_fact, the facts of one date. Each rule returns the columns
subject, predicate, object, object_kind and premises (a JSON array of fact IDs), and optionally the columns datatype and
language. kb/rule_evaluation.py runs them: strata run in ascending order, and in stratum S the rules of every stratum up
to S run until no rule adds a fact (fixed point), so the facts of stratum S are closed under the rules of the lower
strata. Each new row becomes a derived fact with its trace.
A rule exception (NOT EXISTS) may negate only a predicate that no rule of the same or a later stratum produces
(stratified negation). For rdf:type with a named class, the class counts too: a rule that concludes one class can negate
another class. After the run, each rule with an exception is evaluated again; a fact that the rule derived and no longer
derives stops the run (the negated predicate appeared later).

Identity. An OWL 2 RL rule that allows one value concludes that two values are the same individual. The engine holds
this conclusion (identity='hold'): two names in two sources are no evidence of one thing. Two values that disagree give
a kb:violates fact whose premises are the claims, so each conclusion that uses one of them reaches the conflict. Two
subjects that share an identifying value give a kb:possibleSameAs fact. No rule copies facts across it. An asserted
owl:sameAs keeps its OWL 2 RL effect. identity='merge' gives the closure of the OWL 2 RL specification.
"""
import hashlib
import json
import re
import sqlite3

from fact_attestations import OCCURRENCE_PREFIX
from relational import identity as _identity
from row_write import write
from rule_evaluation import (  # noqa: F401  (the names of the compiler stay available here)
    EVALUATION, NUMERIC, SAME, SHARED_VALUE_RULES, VIOLATION, Evaluation, _is_var, _literal, compile_pattern, drop_facts,
    fact_id, number, number_test, open_facts, patterns_of, read_only, register, rule_only, run_rule, stored_fact_id)
import units

POSSIBLE_IDENTITY = 'kb:possibleSameAs'
NEGATION = re.compile(r'\bNOT\s+EXISTS\b|\bNOT\s+IN\b|\bEXCEPT\b', re.IGNORECASE)
AGGREGATE = re.compile(r'\b(count|sum|avg|total|group_concat|string_agg|json_group_array|json_group_object|min|max)\s*\(', re.IGNORECASE)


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


def _reads(db, rules):
    """{rule ID: the terms (predicate, class) that the body of the rule reads}. A SELECT without a pattern can read any term.

    A rule of kind owl2rl passes an absence on only when the knowledge base can meet its fixed patterns, for example a
    fact with rdfs:subClassOf."""
    patterns, terms = patterns_of(db, rules), conclusions_and_negations(db, rules)
    result, own = {}, [terms[rule[0]][0] for rule in rules if rule[2] == 'kb']

    def possible(term):
        sql = 'SELECT 1 FROM kb_fact WHERE predicate=?' + (' AND object=?' if term[1] else '') + ' LIMIT 1'
        return db.execute(sql, [part for part in term if part]).fetchone() or any(_produces(head, term) for head in own)

    for rule_id, version, kind, *_ in rules:
        pattern = patterns.get((rule_id, version))
        if not pattern:
            result[rule_id] = [(None, None)] if kind == 'kb' else []
            continue
        reads = [(None if _is_var(t[1]) else t[1], t[2] if t[1] == 'rdf:type' and not _is_var(t[2]) else None)
                 for t in pattern['body']]
        result[rule_id] = reads if kind == 'kb' or all(possible(term) for term in reads if term[0]) else []
    return result


def _produces(conclusion, negated):
    """True when a rule with this conclusion can add a fact that the negated term matches."""
    return conclusion[0] is None or negated[0] is None or conclusion[0] == negated[0] and (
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


def aggregates(body_sql):
    """The aggregate functions of a rule body. min and max with two arguments compare two values of one row."""
    text, found = re.sub(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"", "''", body_sql), []
    for match in AGGREGATE.finditer(text):
        name, depth, end = match[1].lower(), 1, match.end()
        arguments = 1
        while depth and end < len(text):
            depth += {'(': 1, ')': -1}.get(text[end], 0)
            arguments += text[end] == ',' and depth == 1
            end += 1
        if name not in ('min', 'max') or arguments == 1:
            found.append(name)
    return found


def check_negation(body_sql, declared, kind='kb'):
    """Refuse a rule body with a negation and no declared exception, or a declared predicate absent from the SQL.

    An aggregate of a rule of kind kb needs a declared predicate too: a later fact can change its value, so a conclusion
    can lose its support. run_order then puts the rule above each producer of that predicate. A rule of kind owl2rl
    uses aggregates to select one proof."""
    if kind == 'kb' and not declared and aggregates(body_sql):
        raise ValueError(f'a rule body with {aggregates(body_sql)[0]}() must declare each predicate that it aggregates '
                         'in kb_rule_exception')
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
    problems, terms = [], conclusions_and_negations(db, rules)
    for rule_id, version, kind, stratum, _, _, body in rules:
        try:
            check_negation(body, exceptions(db, rule_id, version), kind)
        except ValueError as error:
            problems.append((rule_id, f'{rule_id}: {error}'))
        for negated in terms[rule_id][1]:
            for other in rules:
                if other[3] >= stratum and _produces(terms[other[0]][0], negated):
                    problems.append((rule_id, f'{rule_id} negates {_name(negated)}, produced by {other[0]} in stratum {other[3]}'))
    return problems


def _name(term):
    return ' '.join(part for part in term if part) or 'any predicate'


def runnable_rules(db, rules, excluded=None):
    """Split the rules into those that can run and those that a faulty negation blocks.

    A rule of kind kb whose negation is not stratified is left out. Its conclusions are then absent for a technical
    reason, so each rule that negates one of its conclusions is left out too: that absence is no evidence.
    excluded holds the problems of rules that a run already left out. Result: the rules, and a dict from the ID of each
    excluded rule to its problems.
    """
    excluded = {rule_id: set(problems) for rule_id, problems in (excluded or {}).items()}
    rest = [rule for rule in rules if rule[0] not in excluded]
    kind_of = {rule[0]: rule[2] for rule in rules}
    terms, reads = conclusions_and_negations(db, rules), None
    while True:
        problems = [(rule_id, text) for rule_id, text in stratification_problems(db, rest) if kind_of[rule_id] == 'kb']
        absent = {rule_id: rule_id for rule_id in sorted(excluded)}
        reads = _reads(db, rules) if absent and reads is None else reads
        changed = bool(absent)
        while changed:
            # A rule that reads an absent conclusion can stay silent for the same technical reason.
            changed = False
            for rule in rest:
                source = rule[0] not in absent and reads[rule[0]] and next(
                    (absent[other] for other in absent for term in reads[rule[0]] if _produces(terms[other][0], term)), None)
                if source:
                    absent[rule[0]], changed = source, True
        for rule in rest:
            problems += [(rule[0], f'{rule[0]} negates {_name(negated)}, which the excluded rule {source} concludes')
                         for negated in terms[rule[0]][1] for other, source in absent.items()
                         if _produces(terms[other][0], negated)]
        if not problems:
            return rest, excluded
        for rule_id, text in problems:
            excluded.setdefault(rule_id, set()).add(text)
        rest = [rule for rule in rest if rule[0] not in excluded]


def rule_digest(db, rules):
    """The digest of a run: the version of the evaluation and the rules. A run of another evaluation has another digest."""
    state = hashlib.sha256(json.dumps(['evaluation', EVALUATION]).encode() + b'\n')
    for rule in rules:
        state.update(json.dumps([rule[0], rule[1], rule[3], rule[4], rule[6]]).encode() + b'\n')
    return state.hexdigest()


def grounded(leaves, premises):
    """The facts with a proof that ends in leaves. premises holds the pairs (fact ID, premises of one proof).

    A proof counts when each premise is a leaf or already has a proof. The time is linear in the premises."""
    result, users, left, todo = set(leaves), {}, [], []
    for index, (fid, used) in enumerate(premises):
        used = set(used)
        left.append([fid, len(used)])
        for premise in used:
            users.setdefault(premise, []).append(index)
        if not used and fid not in result:
            todo.append(fid)
    result.update(todo)
    todo = list(result)
    while todo:
        for index in users.get(todo.pop(), ()):
            row = left[index]
            row[1] -= 1
            if not row[1] and row[0] not in result:
                result.add(row[0])
                todo.append(row[0])
    return result


def ungrounded(db):
    """The facts whose stored proof does not end in asserted facts, for example a fact that is its own premise.

    Result: fact IDs in text order. An asserted fact with a trace needs its proof, because its own dates are not active."""
    proofs = {fid: [] for fid, in db.execute('SELECT fact_id FROM kb_fact_trace')}
    for fid, premise in db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise ORDER BY fact_id,position'):
        proofs.setdefault(fid, []).append(premise)
    leaves = {fid for fid, in db.execute("SELECT fact_id FROM kb_fact WHERE origin='asserted'")} - set(proofs)
    return sorted(set(proofs) - grounded(leaves, proofs.items()))


SUPPORT_COLUMNS = ('passage_id', 'status', 'valid_from', 'valid_until', 'annotations')


def fact_supports(db, fact_id, schema='main'):
    """The passages that state an asserted fact, as dicts of SUPPORT_COLUMNS: the passage of kb_fact first, then the
    others in the order of their insert. A derived fact gives an empty list. The passage of kb_fact without a row in
    src_fact_passage, or in a database without this table, has the status active and the dates of kb_fact."""
    stored = db.execute(f"SELECT 1 FROM {schema}.sqlite_schema WHERE name='src_fact_passage'").fetchone()
    annotations = 'annotations' if stored or any(
        row[1] == 'annotations' for row in db.execute(f'PRAGMA {schema}.table_info(kb_fact)')) else 'NULL'
    fact = db.execute(f"SELECT passage_id,'active',valid_from,valid_until,{annotations} FROM {schema}.kb_fact "
                      "WHERE fact_id=? AND origin='asserted'", (fact_id,)).fetchone()
    if fact is None:
        return []
    rows = db.execute(f"SELECT {','.join(SUPPORT_COLUMNS)} FROM {schema}.src_fact_passage WHERE fact_id=? "
                      'ORDER BY passage_id<>?,_created_at,passage_id', (fact_id, fact[0])).fetchall() if stored else []
    if not rows or rows[0][0] != fact[0]:
        rows.insert(0, fact)
    return [dict(zip(SUPPORT_COLUMNS, row)) for row in rows]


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
    return units.quantity(value)


def _reaches(db, start, goal):
    """True when start reaches goal through NARROWER relations of the active facts."""
    marks = ','.join('?' * len(NARROWER))
    return db.execute(f"""WITH RECURSIVE up(node) AS (SELECT ? UNION
        SELECT f.object FROM up JOIN active_fact f ON f.subject=up.node AND f.predicate IN ({marks}) AND f.object_kind='entity')
        SELECT 1 FROM up WHERE node=?""", (start, *NARROWER, goal)).fetchone() is not None


def relation_of_values(db, a, b):
    """How two values of a property that allows one value relate. a and b are rows of active_fact as a dict.

    'agree'       equal numbers, equal quantities (1 km and 1000 m), one text in two languages, a stated identity, or one value narrower than the other.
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


def compare_choices(db, violation_fact_id):
    """What follows from each value of one stored value conflict, for the person who decides.

    One trial for each value leaves out the other claims (explain.Case.change). holds_in_every_choice counts the conclusions that the
    decision does not change. only_here lists the conclusions that need this choice. The function selects no value.
    """
    register(db)
    conflict = next((row for row in stored_value_conflicts(db) if row['violation_fact_id'] == violation_fact_id), None)
    if conflict is None:
        raise ValueError('unknown value conflict ' + violation_fact_id)
    as_of = db.execute('SELECT as_of FROM kb_reasoning_run').fetchone()[0]
    from consult import Case
    claims = [value['fact_id'] for value in conflict['values']]
    with Case(db, as_of, proofs=True) as case:
        outcomes = {}
        for fid in claims:
            with case.change(block=[c for c in claims if c != fid]) as trial:
                outcomes[fid] = {key: list(row[:3]) for key, row in trial.derived().items()}
    common = set.intersection(*(set(rows) for rows in outcomes.values()))
    choices = []
    for value in conflict['values']:
        others = set().union(*(rows for key, rows in outcomes.items() if key != value['fact_id']))
        only = sorted(triple for fid, triple in outcomes[value['fact_id']].items() if fid not in others)
        choices.append(dict(object=value['object'], fact_id=value['fact_id'], passage_id=value['passage_id'],
                            only_here=only, only_here_count=len(only)))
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


class GapSearch:
    """The smallest set of patterns of a rule body that no fact of active_fact meets.

    todo is the set of the open patterns and bound holds the known values: {variable: (text, object kind, datatype)}.
    The search is a recursion with four steps, and each step keeps the minimum:
    1. A pattern without a fact for the known values is missing in each solution, because a further value never adds a fact.
    2. Patterns without a shared open variable and without a shared condition are independent, so their minima add up.
    3. One pattern of a connected part is met by one of its facts, or it is missing. The search tries each fact until a
       solution misses nothing, and then the case that the pattern is missing.
    4. The result of a part depends on its patterns and on the known values that they use. The search keeps it by this key,
       so many facts that lead to one value cost one search.
    The search has no limit. It reads every fact that can lower the count.
    """

    def __init__(self, db, body, filters=()):
        self.db, self.body, self.filters = db, [list(triple) for triple in body], [list(row) for row in filters]
        self.names = [{term for term in triple[:3] if _is_var(term)} for triple in self.body]
        # A term in a subject or a predicate position is an entity, as in _compile.
        self.entities = {term for triple in self.body for term in triple[:2] if _is_var(term)}
        self.near = {}
        for left, _, right in self.filters:
            if _is_var(left) and _is_var(right):
                self.near.setdefault(left, set()).add(right)
                self.near.setdefault(right, set()).add(left)
        self.found, self.counts = {}, {}
        # The conditions that two known values cannot answer: {(left, operator, right): reason}.
        self.not_comparable = {}
        if self.filters:
            register(db)

    def smallest(self, bound, premises=(), without=None, limit=None):
        """(missing patterns, premises, variable values), or None unless the count is below limit (a list of patterns).

        bound maps a variable to its text. without is the position of a pattern that a fact of premises already meets."""
        values = {term: value if isinstance(value, tuple) else (value, None, None) for term, value in bound.items()}
        if limit is not None and not limit or not self.holds(values):
            return None
        todo = tuple(i for i in range(len(self.body)) if i != without)
        if limit is not None and sum(not self._first(i, values) for i in todo) >= len(limit):
            return None
        missing, used, more = self._gap(todo, values)
        if limit is not None and len(missing) >= len(limit):
            return None
        return ([self.body[i] for i in sorted(missing)], list(premises) + [fid for _, fid in sorted(used)],
                {term: value[0] for term, value in {**values, **more}.items()})

    def holds(self, bound):
        """False when a condition whose two sides are known does not hold."""
        for left, operator, right in self.filters:
            sides = [bound.get(side) if _is_var(side) else (side, 'literal', NUMERIC[0]) for side in (left, right)]
            if None in sides:
                continue
            (a, *_), (b, *_) = sides
            if operator in ('=', '<>'):
                if (str(a) == str(b)) != (operator == '='):
                    return False
            elif any(kind is not None and (kind != 'literal' or datatype not in NUMERIC) for _, kind, datatype in sides):
                return False
            elif not number_test(a, operator, b):
                reason = units.problem(a, b)
                if reason:
                    self.not_comparable[str(a), operator, str(b)] = reason
                return False
        return True

    def _where(self, i, bound):
        """The condition of the facts that can meet pattern i, with its values."""
        triple, known = self.body[i], []
        for column, term in zip(('subject', 'predicate', 'object'), triple):
            if not _is_var(term):
                known.append((column, term))
            elif term in bound:
                known.append((column, bound[term][0]))
        term = triple[2]
        kinds = {triple[3]} if len(triple) > 3 else set() if _is_var(term) else {'entity'}
        if term in self.entities:
            kinds.add('entity')
        elif term in bound and bound[term][1]:
            kinds.add(bound[term][1])
        known += [('object_kind', kind) for kind in sorted(kinds)]
        known += [('datatype', triple[4])] if len(triple) > 4 else []
        return ' AND '.join(f'{column}=?' for column, _ in known) or '1', [value for _, value in known]

    def _facts(self, i, bound):
        """Each fact that meets pattern i, in the order of the fact IDs: (fact ID, known values)."""
        where, values = self._where(i, bound)
        triple = self.body[i]
        for fid, *row, kind, datatype in self.db.execute(
                f'SELECT fact_id,subject,predicate,object,object_kind,datatype FROM active_fact WHERE {where} '
                'ORDER BY fact_id', values):
            more, same = dict(bound), True
            for position, (term, value) in enumerate(zip(triple, row)):
                if _is_var(term):
                    earlier = more.get(term)
                    if earlier is not None and earlier[0] != value:
                        same = False
                        break
                    if earlier is None or position == 2 and earlier[1] is None:
                        more[term] = (value, kind, datatype) if position == 2 else (value, None, None)
            if same and self.holds(more):
                yield fid, more

    def _key(self, todo, bound):
        """The patterns, and the known values that they or their conditions use."""
        names = set().union(*(self.names[i] for i in todo))
        for name in [name for name in names if name not in bound]:
            names |= self.near.get(name, set())
        return todo, tuple(sorted((name, *bound[name]) for name in names if name in bound))

    def _first(self, i, bound):
        key = 'first', self._key((i,), bound)
        if key not in self.found:
            self.found[key] = next(self._facts(i, bound), None) is not None
        return self.found[key]

    def _size(self, i, bound):
        where, values = self._where(i, bound)
        key = where, *values
        if key not in self.counts:
            self.counts[key] = self.db.execute(f'SELECT count(*) FROM active_fact WHERE {where}', values).fetchone()[0]
        return self.counts[key]

    def _parts(self, todo, bound):
        """The connected parts of the patterns todo."""
        groups = []
        for i in todo:
            names = {name for name in self.names[i] if name not in bound}
            links = names.union(*(self.near.get(name, ()) for name in names))
            members = [i]
            for group in [group for group in groups if links & group[1] or names & group[2]]:
                groups.remove(group)
                members, names, links = group[0] + members, names | group[1], links | group[2]
            groups.append((members, names, links))
        return [tuple(sorted(members)) for members, _, _ in groups]

    def _gap(self, todo, bound):
        """The minimum for the patterns todo: (missing positions, ((position, fact ID), ...), new values)."""
        if not todo:
            return (), (), {}
        key = self._key(todo, bound)
        if key in self.found:
            return self.found[key]
        absent = tuple(i for i in todo if not self._first(i, bound))
        missing, used, values = absent, (), {}
        for part in self._parts([i for i in todo if i not in absent], bound):
            more = self._part(part, bound)
            missing, used, values = missing + more[0], used + more[1], {**values, **more[2]}
        self.found[key] = missing, used, values
        return self.found[key]

    def _part(self, part, bound):
        """The minimum for one connected part. Each of its patterns has a fact for the known values."""
        def free(i):
            return sum(_is_var(term) and term not in bound for term in self.body[i][:3]), not self.names[i] & bound.keys()

        fewest = min(free(i) for i in part)
        start = [i for i in part if free(i) == fewest]
        i = start[0] if len(start) == 1 else min(start, key=lambda i: (self._size(i, bound), i))
        rest, best = tuple(j for j in part if j != i), None
        for fid, more in self._facts(i, bound):
            missing, used, values = self._gap(rest, more)
            if best is None or len(missing) < len(best[0]):
                own = {name: more[name] for name in self.names[i] if name not in bound}
                best = missing, ((i, fid), *used), {**own, **values}
                if not missing:
                    return best
        missing, used, values = self._gap(rest, bound)
        return ((i, *missing), used, values) if len(missing) + 1 < len(best[0]) else best


def smallest_gap(db, body, bound, premises=(), limit=None, filters=()):
    """The smallest set of patterns of body that no active fact meets: (missing, premises, variable values).

    bound holds the values that are known. A fact whose value breaks a filter does not meet its pattern. With limit (a
    list of patterns), the result is None unless it is smaller. GapSearch describes the search, which has no limit."""
    return GapSearch(db, body, filters).smallest(bound, premises, limit=limit)


def conditions_of(pattern, missing, bound):
    """The filters that a missing fact must meet, with the known values."""
    free = {term for triple in missing for term in triple[:3] if _is_var(term)}
    return [[bound.get(left, left), operator, bound.get(right, right)] for left, operator, right in pattern.get('filters', [])
            if {left, right} & free]


def missing_premises(db, goal, as_of, kinds=('kb',), limit=None):
    """The rules that can conclude the goal triple, each with the smallest set of body patterns that no active fact meets.

    A row holds rule_id, version, missing (patterns, a free term starts with '?'), premises (fact IDs that exist) and
    unless (the exception groups, which this function does not evaluate). The row with the fewest missing patterns comes
    first. An empty list states that no pattern rule of kinds concludes the goal. The function writes no row.
    conditions holds the numeric or text conditions that a missing value must meet.
    through names, for a missing pattern that another rule can conclude, the rows of that rule: {position in missing:
    rows}. ask holds the facts to establish along the shortest way through the rules. A way that needs its
    own goal again is left out. limit gives the count of rows for a caller that wants fewer; the default gives all.
    """
    drop_facts(db)
    db.execute(ACTIVE_FACT % (_literal(as_of), _literal(as_of)))
    try:
        rules = active_rules(db, as_of, kinds)
        patterns = patterns_of(db, rules)
        rules = [(rule[0], rule[1], patterns[rule[0], rule[1]]) for rule in rules if (rule[0], rule[1]) in patterns]
        return _ways(db, rules, list(goal), (), {})[0][:limit]
    finally:
        drop_facts(db)


def _goal_key(goal):
    return tuple('?' if _is_var(term) else term for term in goal[:3])


def _ways(db, rules, goal, path, known):
    """The rows of missing_premises for one goal, and the goals of path that ended a way in them.

    path holds the goals above this one. known holds the rows that depend on no goal above them."""
    key = _goal_key(goal)
    if key in path:
        return [], {key}
    if key in known or key[1] == '?':
        return known.get(key, []), set()
    result, met = [], set()
    for rule_id, version, pattern in rules:
        bound, unified = {}, True
        for term, value in zip(pattern['head'][:3], goal):
            if not _is_var(value):
                unified = unified and (bound.setdefault(term, value) == value if _is_var(term) else term == value)
        found = smallest_gap(db, pattern['body'], bound, filters=pattern.get('filters', ())) if unified else None
        if not found:
            continue
        missing, premises, final = found
        again = {_goal_key(ground(triple, final)) for triple in missing} & {*path, key}
        if again:
            met |= again
            continue  # a rule that needs a goal above it is no way to it
        row = dict(rule_id=rule_id, version=version, missing=[ground(triple, final) for triple in missing],
                   premises=premises, unless=[[ground(t, final) for t in group] for group in pattern.get('negated', [])])
        conditions = conditions_of(pattern, missing, final)
        if conditions:
            row['conditions'] = conditions
        row['ask'] = []
        for position, triple in enumerate(row['missing']):
            ways, ends = _ways(db, rules, triple, (*path, key), known)
            met |= ends
            if ways:
                row.setdefault('through', {})[position] = ways
            row['ask'] += [item for item in (ways[0]['ask'] if ways else [triple]) if item not in row['ask']]
        result.append(row)
    result.sort(key=lambda row: (len(row['missing']), len(row['ask']), row['rule_id']))
    met.discard(key)
    if not met:
        known[key] = result
    return result, met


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
    every = active_rules(db, as_of, kinds)
    digest = rule_digest(db, every)
    rules, excluded = runnable_rules(db, every) if leave_out_unstratified else (every, {})
    check_stratification(db, rules)
    run_id = _identity('run', as_of, digest)

    def begin(rules):
        open_facts(db, as_of)
        return Evaluation(db, rules, identity)

    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('PRAGMA defer_foreign_keys=ON')
        clear_derived(db)
        write(db, 'kb_reasoning_run', (run_id, as_of, digest), columns=('run_id', 'as_of', 'rule_digest'))
        run, states, possible, rules, excluded = settle(db, every, rules, excluded, begin, leave_out_unstratified)
        _write_run(db, run, run_id, states)
        missing = db.execute("""SELECT count(*) FROM kb_fact_premise p WHERE NOT EXISTS
            (SELECT 1 FROM kb_fact f WHERE f.fact_id=p.premise_fact_id)""").fetchone()[0]
        if missing:
            raise ValueError('a rule cites a premise that is not a fact')
        violations = run.count.get(VIOLATION, 0)
        write(db, 'kb_reasoning_run', changes={'rounds': run.rounds, 'derived': len(run.new), 'inconsistencies': violations},
              where='run_id=?', params=(run_id,))
        by_rule = dict(db.execute('SELECT rule_id,count(*) FROM kb_fact_trace WHERE run_id=? GROUP BY rule_id ORDER BY 2 DESC,1',
                                  (run_id,)).fetchall())
        drop_facts(db)
    return dict(run_id=run_id, as_of=as_of, rules=len(rules), rounds=run.rounds, derived=len(run.new),
                inconsistencies=violations, derived_by_rule=by_rule, value_conflicts=stored_value_conflicts(db),
                possible_identities=possible,
                excluded_rules=[dict(rule_id=key, problems=sorted(value)) for key, value in sorted(excluded.items())])


def settle(db, every, rules, excluded, begin, leave_out=True):
    """Run the rules with the value conflicts until each conclusion of a rule with an exception still follows.

    begin(rules) gives a new Evaluation. A rule whose negated predicate appears after its conclusion is left out, and the
    run starts again. Result: the evaluation, {fact ID: annotations of the conflict}, the count of the possible
    identities, the rules that ran, and the problems of the excluded rules."""
    while True:
        run = begin(rules).run()
        states, possible = _add_conflicts(db, run, rules) if run.identity == 'hold' else ({}, 0)
        lost = run.unstable({rule[0] for rule in rules if exceptions(db, rule[0], rule[1])})
        if not lost:
            return run, states, possible, rules, excluded
        if not leave_out:
            raise ValueError('negation is not stratified: ' + '; '.join(
                f'{rule_id} derived {count} facts whose negated predicate a later round produced'
                for rule_id, count in sorted(lost.items())))
        rules, excluded = runnable_rules(db, every, excluded | {
            rule_id: {f'{rule_id}: the run produced a fact that it negates after its conclusion'} for rule_id in lost})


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
    """Write the derived facts of a run with their traces and premises. Each proof must end in facts of the start."""
    circular = set(run.new) - grounded(run.known - set(run.new), ((fid, row[6]) for fid, row in run.new.items()))
    if circular:
        first = min(circular)
        raise ValueError(f'rule {run.new[first][7]} gives the fact {first} a proof that does not end in asserted facts')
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
            result.update(incomplete=marks, incomplete_count=len(marks))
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
        return dict(freshness='stale', mismatches=changes, mismatch_count=len(changes))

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
                conflicts=conflicts, conflict_count=len(conflicts))

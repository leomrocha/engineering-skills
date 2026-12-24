"""Apply the rules of a knowledge base to the observations of one task. The knowledge base does not change.

Usage: consult.py DB OBSERVATIONS.json [--as-of DATE]
OBSERVATIONS.json is a list, or an object with the key observations. Each observation holds
  id             a text, unique in the list
  triple         [subject, predicate, object], for example ["my:outage", "rdf:type", "se:Incident"]
  kind           "entity" (default) or "literal"; a literal can hold datatype and language
  origin         for example measurement, log, engineer, document or assumption
  evidence_id    the log, the test or the document that shows the observation (required, except for an assumption)

Result (JSON):
  conclusions    what the rules conclude from the observations: triple, rule, rule text, passage of the rule, the chain
                 of rules, the observations used, the assumptions used, and unless (exceptions of the rule that nobody
                 recorded: an observation of one of them removes the conclusion)
  checks         rules that report a violation only because a fact is not recorded. This is a question, no violation.
  questions      facts that would complete a rule that the observations already meet in part, the smallest gap first
  contradictions claims that disagree on a property with one value, with an observation among them. Both stay.
  withdrawn      stored conclusions that an observation removes
  left_out       rules with a faulty negation, which did not run
A conclusion of a rule is a claim of the source of that rule. It proves nothing about the task beyond that source. The
engineer weighs it with the other claims (harness/decisions.py weigh), and the owner decides.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sys

import reasoning
from reasoning import OCCURRENCE_PREFIX, _is_var, _literal, _records

VIOLATES = 'kb:violates'
MAX_OBSERVATIONS = 200
MAX_QUESTIONS = 20
MAX_CONCLUSIONS = 200


def read_observations(rows):
    """Check the observations and return them as facts: {fact ID: (terms, observation)}."""
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_OBSERVATIONS:
        raise ValueError(f'expected 1 to {MAX_OBSERVATIONS} observations')
    facts, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'] or row['id'] in seen:
            raise ValueError('each observation needs a unique text id')
        seen.add(row['id'])
        triple, kind = row.get('triple'), row.get('kind', 'entity')
        if not isinstance(triple, list) or len(triple) != 3 or not all(isinstance(t, str) and t.strip() for t in triple):
            raise ValueError(f"observation {row['id']}: triple needs a subject, a predicate and an object as text")
        if any(_is_var(term) for term in triple[:2]) or kind == 'entity' and _is_var(triple[2]):
            raise ValueError(f"observation {row['id']}: a term starts with '?', which marks a variable")
        if kind not in ('entity', 'literal') or kind == 'entity' and (row.get('datatype') or row.get('language')):
            raise ValueError(f"observation {row['id']}: kind is entity or literal, and only a literal has a datatype or a language")
        if not isinstance(row.get('origin'), str) or row['origin'] != 'assumption' and not row.get('evidence_id'):
            raise ValueError(f"observation {row['id']}: an origin is required, and an evidence_id except for an assumption")
        terms = (*triple, kind, row.get('datatype'), row.get('language'))
        facts.setdefault(reasoning.fact_id(*terms), (terms, []))[1].append(row)
    return facts


def _open(db, as_of, rules):
    """Create the tables of the session. Result: the IDs of the stored conclusions that the session derives again.

    The stored conclusions are the start, when the last run used the same rules and date. A conclusion that depends on a
    rule with an exception is derived again, because an observation can meet that exception."""
    run = db.execute('SELECT as_of,rule_digest FROM kb_reasoning_run ORDER BY rowid DESC LIMIT 1').fetchone()
    fresh = run is not None and tuple(run) == (as_of, reasoning.rule_digest(db, rules))
    db.execute('CREATE TEMP TABLE case_fact AS SELECT * FROM main.kb_fact WHERE 0')
    db.execute('CREATE UNIQUE INDEX temp.case_fact_id ON case_fact(fact_id)')
    db.execute('CREATE INDEX temp.case_fact_terms ON case_fact(subject,predicate)')
    db.execute('CREATE INDEX temp.case_fact_object ON case_fact(predicate,object)')
    db.execute('CREATE TEMP TABLE case_again(fact_id TEXT PRIMARY KEY)')
    if fresh:
        db.execute("""INSERT INTO temp.case_again WITH RECURSIVE again(fact_id) AS (
            SELECT t.fact_id FROM main.kb_fact_trace t JOIN main.kb_rule_exception e USING(rule_id,version)
            UNION SELECT p.fact_id FROM again JOIN main.kb_fact_premise p ON p.premise_fact_id=again.fact_id)
            SELECT DISTINCT a.fact_id FROM again a JOIN main.kb_fact f USING(fact_id) WHERE f.origin='derived'""")
    date = _literal(as_of)
    derived = "origin='derived' AND fact_id NOT IN (SELECT fact_id FROM temp.case_again)" if fresh else '0'
    db.execute(f"""CREATE TEMP VIEW active_fact AS SELECT * FROM main.kb_fact WHERE
        subject NOT GLOB '{OCCURRENCE_PREFIX}*' AND predicate NOT GLOB '{OCCURRENCE_PREFIX}*'
        AND (object_kind='literal' OR object NOT GLOB '{OCCURRENCE_PREFIX}*')
        AND ({derived} OR (origin='asserted' AND (valid_from IS NULL OR valid_from<={date})
             AND (valid_until IS NULL OR valid_until>{date})))
        UNION ALL SELECT * FROM temp.case_fact""")
    return fresh, {row[0] for row in db.execute('SELECT fact_id FROM temp.case_again')}


def _add(db, fid, terms, origin):
    db.execute('INSERT INTO temp.case_fact(fact_id,subject,predicate,object,object_kind,datatype,language,origin) '
               'VALUES(?,?,?,?,?,?,?,?)', (fid, *terms, origin))


def _questions(db, rules, patterns, touched, known, things):
    """The absent facts of each rule whose body holds a fact of the case. Rows: rule_id, version, missing, met, would_conclude.

    things holds the terms of the task itself. A question asks about them, never about the stored vocabulary."""
    marks = ','.join('?' * len(touched))
    facts = db.execute(f'SELECT fact_id,subject,predicate,object FROM active_fact WHERE fact_id IN ({marks})', sorted(touched)).fetchall()
    rows = []
    for rule_id, version, *_ in rules:
        pattern = patterns.get((rule_id, version))
        if not pattern or len(pattern['body']) < 2:
            continue
        best = None
        for index, triple in enumerate(pattern['body']):
            rest = pattern['body'][:index] + pattern['body'][index + 1:]
            for fid, *values in facts:
                bound = reasoning.unify(triple, values, {})
                if bound is not None:
                    found = reasoning.smallest_gap(db, rest, bound, [fid], best and best[0])
                    best = found or best
        if best is None or not best[0]:
            continue
        missing, met, bound = best
        missing = [reasoning.ground(triple, bound)[:3] for triple in missing]
        head = reasoning.ground(pattern['head'], bound)[:3]
        if tuple(head) in known or any(not _is_var(triple[0]) and triple[0] not in things for triple in missing):
            continue
        rows.append(dict(rule_id=rule_id, version=version, missing=missing,
                         met=sorted(set(met)), would_conclude=head))
    return sorted(rows, key=lambda row: (len(row['missing']), -len(row['met']), row['rule_id']))


def consult(db, observations, as_of=None):
    """The consultation of the module text on the connection db, which can be read-only."""
    case = read_observations(observations)
    reasoning.register(db)
    as_of = as_of or (db.execute('SELECT as_of FROM kb_reasoning_run ORDER BY rowid DESC LIMIT 1').fetchone() or [None])[0]
    if as_of is None:
        raise ValueError('the knowledge base has no reasoning run: state the date with --as-of')
    every = reasoning.active_rules(db, as_of)
    rules, left_out = reasoning.runnable_rules(db, every)
    patterns = {(row[0], row[1]): json.loads(row[2]) for row in db.execute(
        "SELECT rule_id,version,body_pattern FROM kb_inference_rule WHERE kind='kb' AND body_pattern IS NOT NULL")}
    texts = {(row[0], row[1]): row[2:] for row in db.execute(
        "SELECT rule_id,version,condition,action,passage_id FROM kb_inference_rule WHERE kind IN ('kb','owl2rl')")}
    proof, terms_of = {}, {}
    db.execute('DROP VIEW IF EXISTS temp.active_fact')
    try:
        fresh, again = _open(db, as_of, every)
        own = {}
        for fid, (terms, rows) in case.items():
            stored = reasoning.stored_fact_id(db, terms)
            active = stored and db.execute('SELECT 1 FROM active_fact WHERE fact_id=?', (stored,)).fetchone()
            own[stored if active else fid] = rows
            terms_of[stored if active else fid] = terms
            if not active:
                _add(db, fid, terms, 'asserted')

        def store(batch, _round):
            for fid, (s, p, o, kind, datatype, language, premises, rule_id, version) in batch.items():
                _add(db, fid, (s, p, o, kind, datatype, language), 'derived')
                proof[fid] = (rule_id, version, premises)
                terms_of[fid] = (s, p, o, kind, datatype, language)

        reasoning.saturate(db, rules, store)
        # proof keeps the order of the derivation, so each premise comes before its conclusion.
        support = {fid: {row['id'] for row in rows} for fid, rows in own.items()}
        for fid, (_, _, premises) in proof.items():
            used = set().union(*(support.get(premise, set()) for premise in premises)) if premises else set()
            if used and fid not in support:
                support[fid] = used
        assumed = {row['id'] for rows in own.values() for row in rows if row['origin'] == 'assumption'}

        def chain(fid):
            steps, todo, seen = [], [fid], set()
            while todo:
                item = todo.pop()
                if item in seen or item not in proof:
                    continue
                seen.add(item)
                steps.append(proof[item][0])
                todo += [premise for premise in proof[item][2] if premise in support]
            return steps[::-1]

        conclusions, checks = [], []
        for fid in proof:
            if fid not in support or fid in own:
                continue
            rule_id, version, _ = proof[fid]
            condition, action, passage_id = texts[rule_id, version]
            row = dict(triple=list(terms_of[fid][:3]), rule_id=rule_id, version=version, rule_condition=condition,
                       rule_action=action, passage_id=passage_id, chain=chain(fid), observations=sorted(support[fid]),
                       assumptions=sorted(support[fid] & assumed))
            pattern = patterns.get((rule_id, version)) or {}
            if pattern.get('negated'):
                subject = reasoning.unify(pattern['head'], terms_of[fid][:3], {}) or {}
                row['unless'] = [[[subject.get(t, t) for t in triple[:3]] for triple in group] for group in pattern['negated']]
            (checks if terms_of[fid][1] == VIOLATES and row.get('unless') else conclusions).append(row)
        versions = {rule[0]: rule[1] for rule in rules}
        contradictions = [dict(subject=row['subject'], property=row['property'], status=row['status'], values=[
            dict(fact_id=value['fact_id'], value=value['object'], datatype=value['datatype'], passage_id=value['passage_id'],
                 observations=sorted(support.get(value['fact_id'], ()))) for value in row['values']])
            for row in reasoning.find_value_conflicts(db, versions)
            if any(value['fact_id'] in support for value in row['values'])]
        # Rows of the vocabulary itself (a class, a property) carry no information on the case.
        touched = {fid for fid in support if terms_of[fid][1] != VIOLATES}
        known = {tuple(terms_of[fid][:3]) for fid in support}
        named = [term for terms, _ in case.values() for term in (terms[0], *(terms[2:3] if terms[3] == 'entity' else ()))]
        things = {term for term in named if not db.execute('SELECT 1 FROM main.kb_entity WHERE entity_id=?', (term,)).fetchone()}
        questions = _questions(db, rules, patterns, touched, known, things) if touched else []
        withdrawn = [dict(fact_id=fid, triple=list(db.execute(
            'SELECT subject,predicate,object FROM main.kb_fact WHERE fact_id=?', (fid,)).fetchone())) for fid in sorted(again)
            if not db.execute('SELECT 1 FROM active_fact WHERE fact_id=?', (fid,)).fetchone()]
    finally:
        db.execute('DROP VIEW IF EXISTS temp.active_fact')
        db.execute('DROP TABLE IF EXISTS temp.case_fact')
        db.execute('DROP TABLE IF EXISTS temp.case_again')
    conclusions.sort(key=lambda row: (row['rule_id'].startswith('owl2rl:'), len(row['chain']), row['rule_id'], row['triple']))
    return dict(as_of=as_of, stored_conclusions_used=fresh, conclusions=conclusions[:MAX_CONCLUSIONS],
                conclusions_total=len(conclusions), checks=checks[:MAX_CONCLUSIONS], questions=questions[:MAX_QUESTIONS],
                questions_total=len(questions), contradictions=contradictions, withdrawn=withdrawn,
                left_out=sorted(left_out), final_decision='owner')


def main(argv=None):
    from ontology import open_db

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('db')
    parser.add_argument('observations')
    parser.add_argument('--as-of')
    a = parser.parse_args(argv)
    data = json.loads(Path(a.observations).read_text(encoding='utf-8'))
    with closing(open_db(a.db, 'read')) as db:
        result = consult(db, data['observations'] if isinstance(data, dict) else data, a.as_of)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()

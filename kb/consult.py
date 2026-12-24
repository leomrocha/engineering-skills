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
                 assumptions is empty when one proof of the conclusion needs no assumption. other_proofs counts the
                 further proofs.
  questions      facts that would complete a rule that the observations already meet in part, the smallest gap first.
                 conditions holds the numeric conditions of the absent value.
  contradictions claims that disagree on a property with one value, with an observation among them. Both stay.
  withdrawn      stored conclusions that an observation removes
  left_out       rules with a faulty negation, which did not run
  unused_fields  fields of an observation that no rule reads, for example unit: a rule compares the number as it is
A conclusion of a rule is a claim of the source of that rule. It proves nothing about the task beyond that source. The
engineer weighs it with the other claims (harness/decisions.py weigh), and the owner decides.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sys

import reasoning
from reasoning import _is_var, _literal

VIOLATES = 'kb:violates'
MAX_OBSERVATIONS = 200
MAX_QUESTIONS = 20
MAX_CONCLUSIONS = 200
FIELDS = {'id', 'triple', 'kind', 'datatype', 'language', 'origin', 'evidence_id'}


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
    """Create active_fact for the session. Result: (fresh, seen, again, full).

    The stored conclusions are the start, when the last run used the same rules and date (fresh). The facts up to row
    seen then hold no new conclusion. A fact that changed after the run comes behind them, so the rules read it as new.
    again holds the stored conclusions that the session derives again: those that depend on a rule with an exception,
    because an observation can meet that exception, and those whose premise is no longer active. full holds the IDs of
    the rules that read all facts, because they can conclude a fact of again."""
    run = db.execute('SELECT as_of,rule_digest,_created_at FROM kb_reasoning_run ORDER BY rowid DESC LIMIT 1').fetchone()
    # Without the time of the run, a change after the run stays unknown.
    fresh = run is not None and tuple(run[:2]) == (as_of, reasoning.rule_digest(db, rules)) and run[2] is not None
    db.execute('CREATE TEMP TABLE case_again(fact_id TEXT PRIMARY KEY)')
    if not fresh:
        reasoning.open_facts(db, as_of)
        return False, 0, set(), set()
    date = _literal(as_of)
    db.execute(f"""INSERT INTO temp.case_again WITH RECURSIVE again(fact_id) AS (
        SELECT t.fact_id FROM main.kb_fact_trace t JOIN main.kb_rule_exception e USING(rule_id,version)
        UNION SELECT p.fact_id FROM main.kb_fact_premise p JOIN main.kb_fact f ON f.fact_id=p.premise_fact_id
          WHERE f.origin='asserted' AND (f.valid_from>{date} OR f.valid_until<={date})
        UNION SELECT p.fact_id FROM again JOIN main.kb_fact_premise p ON p.premise_fact_id=again.fact_id)
        SELECT DISTINCT fact_id FROM again""")
    seen = reasoning.open_facts(db, as_of, 'fact_id NOT IN (SELECT fact_id FROM temp.case_again)',
                                f"origin='asserted' AND coalesce(_last_updated_at,'9')>={_literal(run[2])}")
    # An asserted fact outside its dates that a rule concludes has no row in active_fact: the rule derives it again.
    absent = db.execute("""SELECT f.fact_id,f.predicate,f.object,f.origin FROM main.kb_fact_trace t JOIN main.kb_fact f USING(fact_id)
        WHERE f.fact_id NOT IN (SELECT fact_id FROM active_fact) AND f.predicate<>?""", (VIOLATES,)).fetchall()
    terms = reasoning.conclusions_and_negations(db, rules)
    full = {rule_id for rule_id, (conclusion, negated) in terms.items() if negated or any(
        reasoning._produces(conclusion, (predicate, obj if predicate == 'rdf:type' else None)) for _, predicate, obj, _ in absent)}
    return True, seen, {row[0] for row in absent if row[3] == 'derived'}, full


def _supports(own, active, assumed, proofs):
    """The observations that each conclusion of the task needs: ({fact ID: observation IDs}, {fact ID: chosen proof}).

    own maps the ID of each observed fact to its observations, active holds the observed facts that the knowledge base
    already has, assumed holds the IDs of the assumptions, and proofs maps each derived fact to its proofs (premises,
    rule ID, version). A fact that follows without an observation is no conclusion of the task. A proof without an
    assumption comes before a proof with one."""
    support = {fid: {row['id'] for row in rows} for fid, rows in own.items()}
    measured = {fid: ids - assumed for fid, ids in support.items()}
    open_, holds, chosen = (set(proofs) | set(own)) - active, set(), {}

    def close(of_task):
        added = True
        while added:
            added = False
            for fid, rows in proofs.items():
                if fid in holds:
                    continue
                proof = next((row for row in rows if all(p in holds or p not in open_ for p in row[0])), None)
                if proof:
                    holds.add(fid)
                    chosen[fid], added = proof, True
                    if of_task:
                        support[fid] = set().union(*(measured.get(p) or support.get(p, set()) for p in proof[0]))

    close(False)
    for group in ([fid for fid in own if measured[fid]], [fid for fid in own if not measured[fid]]):
        for fid in group:
            holds.add(fid)
            chosen.pop(fid, None)
        close(True)
    return support, chosen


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
                    found = reasoning.smallest_gap(db, rest, bound, [fid], best and best[0], pattern.get('filters', ()))
                    best = found or best
        if best is None or not best[0]:
            continue
        missing, met, bound, _ = best
        conditions = reasoning.conditions_of(pattern, missing, bound)
        missing = [reasoning.ground(triple, bound)[:3] for triple in missing]
        head = reasoning.ground(pattern['head'], bound)[:3]
        if tuple(head) in known or any(not _is_var(triple[0]) and triple[0] not in things for triple in missing):
            continue
        rows.append(dict(rule_id=rule_id, version=version, missing=missing,
                         met=sorted(set(met)), would_conclude=head, **(dict(conditions=conditions) if conditions else {})))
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
    proofs, terms_of = {}, {}
    try:
        fresh, seen, again, full = _open(db, as_of, every)

        further = {}
        run = reasoning.Evaluation(db, rules, seen=seen, read_all=full, other_proof=lambda fid, *proof:
                                   further.setdefault(fid, []).append(proof))
        own, active = {}, set()
        for fid, (terms, rows) in case.items():
            fid = reasoning.stored_fact_id(db, terms) or fid
            own[fid], terms_of[fid] = rows, terms
            if fid in run.known:
                active.add(fid)
            run.add(fid, terms, 'asserted')
        for fid, row in run.run().new.items():
            terms_of[fid] = row[:6]
            proofs[fid] = [row[6:9]]
            others = ((json.loads(premises), *rule) for premises, *rule in further.get(fid, ()))
            proofs[fid] += [proof for proof in others if proof not in proofs[fid]]
        assumed = {row['id'] for rows in own.values() for row in rows if row['origin'] == 'assumption'}
        support, chosen = _supports(own, active, assumed, proofs)
        proof = {fid: (rule_id, version, premises) for fid, (premises, rule_id, version) in chosen.items()}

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
        for fid in run.new:
            if fid not in support or fid in own:
                continue
            rule_id, version, _ = proof[fid]
            condition, action, passage_id = texts[rule_id, version]
            row = dict(triple=list(terms_of[fid][:3]), rule_id=rule_id, version=version, rule_condition=condition,
                       rule_action=action, passage_id=passage_id, chain=chain(fid), observations=sorted(support[fid]),
                       assumptions=sorted(support[fid] & assumed), other_proofs=len(proofs[fid]) - 1)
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
        reasoning.drop_facts(db)
        db.execute('DROP TABLE IF EXISTS temp.case_again')
    conclusions.sort(key=lambda row: (row['rule_id'].startswith('owl2rl:'), len(row['chain']), row['rule_id'], row['triple']))
    return dict(as_of=as_of, stored_conclusions_used=fresh, conclusions=conclusions[:MAX_CONCLUSIONS],
                conclusions_total=len(conclusions), checks=checks[:MAX_CONCLUSIONS], questions=questions[:MAX_QUESTIONS],
                questions_total=len(questions), contradictions=contradictions, withdrawn=withdrawn,
                left_out=sorted(left_out), final_decision='owner', unused_fields=[
                    dict(id=row['id'], fields={key: value for key, value in row.items() if key not in FIELDS})
                    for _, rows in case.values() for row in rows if set(row) - FIELDS])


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

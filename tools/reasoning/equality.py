"""Compare the evaluation of the rules of one knowledge base with slower evaluations. Read-only.

Usage: equality.py DB [--as-of DATE] [--sets N] [--seed S] [--reference]
Without an option, the command compares the conclusions of the evaluation with the stored conclusions.
--sets N       N sets of invented observations and withdrawn assertions. The first comparison: a consultation, which runs the
               rules without an exception first, against one evaluation of all rules. The second: a change of a case that
               starts from the conclusions (consult.Case.change), against a derivation from the assertions.
--seed S       the seed that selects the sets (default 1)
--reference    a second evaluator that runs the SQL of each rule on every fact in each round. It is slow.
Result: one JSON object with kb, seed, stored, reference, sets, equal, different (set, side, fact ID, triple), cpu_full and
cpu_start (the medians in CPU seconds). Exit code 1: at least one comparison differs.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import random
import sqlite3
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'kb'))
from collection_store import name_unread
import consult
import reasoning
from rule_evaluation import ONE_VALUE_RULES


def reference(db, as_of, rules):
    """The IDs of the facts that the rules add, from the definition: each round runs the SQL of each rule on every fact."""
    held = {*ONE_VALUE_RULES, *reasoning.SHARED_VALUE_RULES}
    reasoning.open_facts(db, as_of)
    try:
        known, new = {row[0] for row in db.execute('SELECT fact_id FROM active_fact')}, set()
        for stratum in sorted({rule[3] for rule in rules}):
            while True:
                found = {}
                for rule in rules:
                    if rule[3] > stratum:
                        continue
                    for row in reasoning.run_rule(db, rule[6]):
                        terms = row[:4] + (row[5:7] if len(row) == 7 else (None, None))
                        if None in terms[:3] or rule[0] in held and terms[1] == reasoning.SAME:
                            continue
                        found[terms] = None
                rows = [(reasoning.stored_fact_id(db, terms) or reasoning.fact_id(*terms), terms) for terms in found]
                rows = [(fid, terms) for fid, terms in rows if fid not in known]
                if not rows:
                    break
                db.executemany('INSERT INTO temp.active_fact(fact_id,subject,predicate,object,object_kind,datatype,language,origin) '
                               "VALUES(?,?,?,?,?,?,?,'derived')", [(fid, *terms) for fid, terms in rows])
                known |= {fid for fid, _ in rows}
                new |= {fid for fid, _ in rows}
        return new
    finally:
        reasoning.drop_facts(db)


def full(db, as_of, observations):
    """The facts of one evaluation of all rules on the assertions and the observations: {fact ID}."""
    every = reasoning.active_rules(db, as_of)
    rules, out = reasoning.runnable_rules(db, every)

    def begin(rules):
        reasoning.open_facts(db, as_of)
        run = reasoning.Evaluation(db, rules)
        for fid, (terms, _) in observations.items():
            run.add(run.ids.get(terms) or reasoning.stored_fact_id(db, terms) or fid, terms, 'asserted')
        return run

    try:
        return set(reasoning.settle(db, every, rules, out, begin)[0].known)
    finally:
        reasoning.drop_facts(db)


def case_set(db, source, patterns, leaves):
    """Invented observations that meet the body of one rule in part or in full, and two assertions to withdraw."""
    rows = []
    for _ in range(source.randint(1, 3)):
        pattern = source.choice(patterns)
        names = {}
        for triple in [*pattern['body'], *(t for group in pattern.get('negated', ()) if source.random() < .5 for t in group)]:
            if source.random() < .8:
                kind = triple[3] if len(triple) > 3 else 'entity'
                terms = [names.setdefault(t, f'my:{t[1:]}{source.randint(1, 2)}') if t.startswith('?') else t for t in triple[:3]]
                if kind == 'literal' and triple[2].startswith('?'):
                    terms[2] = str(source.randint(0, 100))
                rows.append(dict(triple=terms, kind=kind, origin='log', evidence_id='e',
                                 **(dict(datatype='xsd:decimal') if kind == 'literal' else {})))
    rows = rows or [dict(triple=['my:a', 'rdf:type', 'owl:Thing'], origin='log', evidence_id='e')]
    return [dict(row, id=f'o{i}') for i, row in enumerate(rows)], source.sample(leaves, min(2, len(leaves)))


def compare(path, as_of=None, sets=0, seed=1, slow=False):
    different, times = [], dict(full=[], start=[])
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as db:
        def check(name, start, fresh, terms):
            for side, facts in (('start', start - fresh), ('full', fresh - start)):
                different.extend(dict(set=name, side=side, fact_id=fid, triple=list(terms(fid) or ())[:3]) for fid in sorted(facts))
            return start == fresh

        with consult.Case(db, as_of, proofs=True) as case:
            as_of = case.as_of
            stored = {row[0] for row in db.execute('SELECT fact_id FROM kb_fact_trace')}
            result = dict(kb=Path(path).parent.name, as_of=as_of, seed=seed,
                          stored=dict(facts=len(stored), equal=check('stored', set(case.run.new), stored, case.terms)))
            leaves = sorted(fid for fid in case.links()[1] if fid not in case.run.new)
        if slow:
            rules, _ = reasoning.runnable_rules(db, reasoning.active_rules(db, as_of))
            expected = reference(db, as_of, rules)
            with consult.Case(db, as_of) as case:
                result['reference'] = check('reference', set(case.run.new) - set(case.states), expected, case.terms)
        patterns = [json.loads(row[0]) for row in db.execute(
            "SELECT body_pattern FROM kb_inference_rule WHERE kind='kb' AND body_pattern IS NOT NULL ORDER BY rule_id,version")] or [
            dict(body=[['?a', 'rdf:type', 'owl:Thing'], ['?a', 'dcterms:relation', '?b']])]
        source, equal = random.Random(seed), 0
        for number in range(sets):
            rows, gone = case_set(db, source, patterns, leaves)
            observed = consult.read_observations(rows)
            clock = time.process_time()
            fresh = full(db, as_of, observed)
            times['full'].append(time.process_time() - clock)
            clock = time.process_time()
            with consult.Case(db, as_of, observed) as case:
                times['start'].append(time.process_time() - clock)
                same = check(f'{number} consultation', set(case.run.known), fresh, case.terms)
            with consult.Case(db, as_of, proofs=True) as case:
                known = []
                for way in (False, True):
                    with case.change(rows, gone, full=way) as trial:
                        known.append(set(trial.run.known))
                        names = {fid: terms for terms, fid in trial.run.ids.items()}
                same = check(f'{number} change', *known, names.get) and same
            equal += same
        result.update(sets=sets, equal=equal, different=different, **{
            f'cpu_{name}': round(statistics.median(rows), 3) for name, rows in times.items() if rows})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('db')
    parser.add_argument('--as-of')
    parser.add_argument('--sets', type=int, default=0)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--reference', action='store_true')
    a = parser.parse_args(argv)
    name_unread(a.db)
    result = compare(a.db, a.as_of, a.sets, a.seed, a.reference)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return int(bool(result['different']))


if __name__ == '__main__':
    sys.exit(main())

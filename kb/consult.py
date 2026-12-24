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
  possible_identities  two subjects that share an identifying value. No rule copies a fact from one to the other.
  contradictions claims that disagree on a property with one value, with an observation among them. Both stay.
  withdrawn      earlier conclusions the current assertions and observations no longer support. The date of the case can
                 differ from the date of the stored run, stored_as_of.
  left_out       rules with a faulty negation, which did not run
  ended          the assertions and the rules whose valid_until is not after today and that a row of this result uses: the
                 shown proof of a conclusion, a check or a possible identity, a value of a contradiction, or a met fact of
                 a question. used_by holds the triples of the conclusions and the checks. The row holds at the date as_of,
                 and an entry of ended gives no evidence today. An observation of the task supports its own fact.
  not_comparable conditions of a rule whose two values have no order, for example '80' and '80 degC', with the reason. The
                 rule gives no conclusion from them.
  unused_fields  fields of an observation that no rule reads, for example unit: a quantity is one text with the datatype
                 cdt:ucum, such as "80 degC"
A conclusion of a rule is a claim of the source of that rule. It proves nothing about the task beyond that source. The
engineer weighs it with the other claims (harness/decisions.py weigh), and the owner decides.
"""
import argparse
from contextlib import closing, contextmanager
from datetime import date
import json
from pathlib import Path
import sys

import reasoning
from reasoning import _is_var

VIOLATES = 'kb:violates'
FIELDS = {'id', 'triple', 'kind', 'datatype', 'language', 'origin', 'evidence_id'}


def read_observations(rows):
    """Check the observations and return them as facts: {fact ID: (terms, observation)}."""
    if not isinstance(rows, list) or not rows:
        raise ValueError('expected a list with at least one observation')
    facts, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id'].strip() or row['id'] in seen:
            raise ValueError('each observation needs a unique text id')
        seen.add(row['id'])
        triple, kind = row.get('triple'), row.get('kind', 'entity')
        if not isinstance(triple, list) or len(triple) != 3 or not all(isinstance(t, str) and t.strip() for t in triple):
            raise ValueError(f"observation {row['id']}: triple needs a subject, a predicate and an object as text")
        if any(_is_var(term) for term in triple[:2]) or kind == 'entity' and _is_var(triple[2]):
            raise ValueError(f"observation {row['id']}: a term starts with '?', which marks a variable")
        if kind not in ('entity', 'literal') or kind == 'entity' and (row.get('datatype') or row.get('language')):
            raise ValueError(f"observation {row['id']}: kind is entity or literal, and only a literal has a datatype or a language")
        if (not isinstance(row.get('origin'), str) or not row['origin'].strip() or
                row['origin'] != 'assumption' and (not isinstance(row.get('evidence_id'), str)
                                                    or not row['evidence_id'].strip())):
            raise ValueError(f"observation {row['id']}: an origin is required, and an evidence_id except for an assumption")
        terms = (*triple, kind, row.get('datatype'), row.get('language'))
        facts.setdefault(reasoning.fact_id(*terms), (terms, []))[1].append(row)
    return facts


def stored_run(db):
    """The date of the last stored reasoning run, or None."""
    return (db.execute('SELECT as_of FROM kb_reasoning_run ORDER BY rowid DESC LIMIT 1').fetchone() or [None])[0]


class Trial:
    """The facts after a change of a case (Case.change): run is the evaluation, and states names the conflict facts."""

    def __init__(self, db, run, states, rules):
        self.db, self.run, self.states = db, run, states
        self.conflicts = conflicts_of(db, rules)

    def derived(self):
        """{fact ID: (subject, predicate, object)} of the conclusions, without the conflict facts of the engine."""
        return {fid: terms for fid, *terms in self.db.execute(
            "SELECT fact_id,subject,predicate,object FROM active_fact WHERE origin='derived'") if fid not in self.states}

    def holds(self, triple):
        return self.db.execute('SELECT 1 FROM active_fact WHERE subject=? AND predicate=? AND object=?',
                               tuple(triple)).fetchone() is not None


def conflicts_of(db, rules):
    """{(subject, property): conflict} of the active facts."""
    return {(row['subject'], row['property']): row for row in reasoning.find_value_conflicts(db, {rule[0]: rule[1] for rule in rules})}


class Case:
    """The conclusions of one date from the active assertions and the observations of one task.

    Use it as a context manager: the facts stay in the temporary table active_fact until the exit. No stored conclusion
    enters, because a date and the rules cannot prove that a stored conclusion still holds.
    observations is a list (module text) or nothing. With proofs, the case keeps every proof that the evaluation meets:
    each combination of facts that meets a pattern rule. A hand-written SELECT gives the proofs that it selects.
    With premises, the case keeps the first proof of each conclusion that holds without an observation.
    own: {fact ID: observations}. active: the observed facts that hold without the observation. base: the conclusions
    that hold without an observation. states: {fact ID: annotations} of the facts that the engine adds for conflicts.
    """

    def __init__(self, db, as_of=None, observations=None, proofs=False, premises=False):
        from passages import valid_as_of

        self.db, self.proofs, self.premises, self.observed = db, proofs, proofs or premises, observations or {}
        if not isinstance(self.observed, dict):
            self.observed = read_observations(self.observed)
        reasoning.register(db)
        self.as_of = as_of or stored_run(db)
        if self.as_of is None:
            raise ValueError('the knowledge base has no reasoning run: state the date with --as-of')
        valid_as_of(self.as_of)
        self.every = reasoning.active_rules(db, self.as_of)
        self.start_rules, self.start_out = reasoning.runnable_rules(db, self.every)
        self.negating = {rule[0] for rule in self.every if reasoning.exceptions(db, rule[0], rule[1])}

    def __enter__(self):
        try:
            self.run, self.states, _, self.rules, self.left_out = reasoning.settle(
                self.db, self.every, self.start_rules, self.start_out, self._begin)
        except BaseException:
            reasoning.drop_facts(self.db)
            raise
        self.assumed = {row['id'] for rows in self.own.values() for row in rows if row['origin'] == 'assumption'}
        self._links = self._terms = None
        return self

    def __exit__(self, *_):
        reasoning.drop_facts(self.db)

    def _begin(self, rules):
        """The evaluation in two steps. The rules without an exception first run on the facts without the observations: an
        observation can add to these conclusions and removes none, so they are no conclusions of the task."""
        reasoning.open_facts(self.db, self.as_of)
        self.further, self.own, self.active = {}, {}, set()

        def keep(fid, *proof):
            self.further.setdefault(fid, []).append(proof)

        run = reasoning.Evaluation(self.db, rules, other_proof=keep if self.proofs else None)
        run.brief = not self.premises
        run.run(self.negating)
        run.brief, run.other_proof, self.base = False, keep, set(run.new)
        for fid, (terms, rows) in self.observed.items():
            fid = run.ids.get(terms) or reasoning.stored_fact_id(self.db, terms) or fid
            self.own[fid] = rows
            if fid in run.known:
                self.active.add(fid)
            run.add(fid, terms, 'asserted')
        return run

    def proofs_of(self, fid):
        """The proofs of one conclusion as (premises, rule ID, version), the first proof of the evaluation first."""
        first = [tuple(self.run.new[fid][6:9])] if fid in self.run.new else []
        others = {(premises, *rule) for premises, *rule in self.further.get(fid, ())}
        return first + [proof for proof in ((json.loads(premises), *rule) for premises, *rule in sorted(others)) if proof not in first]

    def terms(self, fid):
        """(subject, predicate, object, kind, datatype, language) of a fact of the case, or None. A trial changes nothing."""
        if self._terms is None:
            self._terms = {fid: terms for terms, fid in self.run.ids.items() if fid in self.run.known}
        return self._terms.get(fid)

    def conflicts(self):
        return conflicts_of(self.db, self.rules)

    def links(self):
        """The proofs of the rules without an exception: ({fact ID: [premises]}, {premise: fact IDs}). They hold as long as
        their premises hold."""
        if self._links is None:
            proofs, users = {}, {}
            for fid in {**self.run.new, **self.further}:  # an assertion can have proofs too
                if fid in self.states:
                    continue
                proofs[fid] = [premises for premises, rule_id, _ in self.proofs_of(fid) if rule_id not in self.negating]
                for premises in proofs[fid]:
                    for premise in premises:
                        users.setdefault(premise, set()).add(fid)
            self._links = proofs, users
        return self._links

    def without(self, gone):
        """The conclusions that lose every proof when the facts of gone are absent, a rule with an exception counted as no
        proof. Only the facts that use a fact of gone are read, so an independent conclusion stays as it is."""
        proofs, users = self.links()
        cone, todo = set(gone), list(gone)
        while todo:
            for user in users.get(todo.pop(), ()):
                if user not in cone:
                    cone.add(user)
                    todo.append(user)
        kept = {fid for fid in cone if (fid not in self.run.new or fid in self.own) and fid not in gone}
        rows = ((fid, [p for p in premises if p in cone]) for fid in cone if fid in proofs for premises in proofs[fid])
        return cone - reasoning.grounded(kept, rows)

    @contextmanager
    def change(self, add=None, withdraw=(), block=(), full=False):
        """A Trial: the facts when the observations add (a list) are present and the facts withdraw are no assertions.

        A withdrawn fact that a rule concludes still holds. A fact of block is absent, and no rule adds it.
        The trial starts from the conclusions that keep a proof (without), and derives the others again. With full, it
        starts from the assertions only. The two ways give the same facts. The case needs proofs=True."""
        add, gone = read_observations(add) if add else {}, {*withdraw, *block}
        if not self.proofs:
            raise ValueError('a change needs a case with proofs')
        unknown = {fid for fid in withdraw if fid not in self.run.known or fid in self.run.new and fid not in self.own}
        if unknown:
            raise ValueError('no active assertion or observation has the fact ID ' + ', '.join(sorted(unknown)))
        db, start = self.db, [not full and self.left_out == self.start_out]

        def begin(rules):
            if start.pop() if start else False:
                exceptional = {fid for fid, row in self.run.new.items() if row[7] in self.negating}
                removed = self.without(gone | set(self.states) | exceptional) | set(block)
                rows = [(fid, self.terms(fid)) for fid in removed]
                terms = [(row[1], row[2] if row[1] == 'rdf:type' else None) for _, row in rows if row]
                db.executemany('DELETE FROM temp.active_fact WHERE fact_id=?', [(fid,) for fid in removed])
                db.executemany("UPDATE temp.active_fact SET origin='derived' WHERE fact_id=?", [(fid,) for fid in gone - removed])
                patterns, heads = reasoning.patterns_of(db, rules), reasoning.conclusions_and_negations(db, rules)
                again = self.negating | set(reasoning.SHARED_VALUE_RULES) | {
                    rule[0] for rule in rules if (rule[0], rule[1]) not in patterns
                    and any(reasoning._produces(heads[rule[0]][0], term) for term in terms)}
                last = db.execute('SELECT coalesce(max(rowid),0) FROM active_fact').fetchone()[0]
                run = reasoning.Evaluation(db, rules, blocked=set(block), seen=last, read_all=again)
            else:
                reasoning.open_facts(db, self.as_of)
                db.executemany('DELETE FROM temp.active_fact WHERE fact_id=?', [(fid,) for fid in gone])
                run = reasoning.Evaluation(db, rules, blocked=set(block))
                for fid, (terms, _) in zip(self.own, self.observed.values()):
                    if fid not in gone:
                        run.add(fid, terms, 'asserted')
            for fid, (terms, _) in add.items():
                run.add(run.ids.get(terms) or reasoning.stored_fact_id(db, terms) or fid, terms, 'asserted')
            return run

        self.links()
        db.execute('SAVEPOINT trial')
        try:
            run, states, _, rules, _ = reasoning.settle(db, self.every, self.start_rules, self.start_out, begin)
            yield Trial(db, run, states, rules)
        finally:
            db.execute('ROLLBACK TO trial')
            db.execute('RELEASE trial')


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
    """(rows, not comparable). The absent facts of each rule whose body holds a fact of the case.

    Fields of a row: rule_id, version, missing, met, would_conclude. The second list names each condition of such a rule
    whose two values have no order: rule_id, version, condition, reason.

    things holds the terms of the task itself. A question asks about them, never about the stored vocabulary."""
    facts = [row for fid in sorted(touched) for row in db.execute(
        'SELECT fact_id,subject,predicate,object,object_kind,datatype FROM active_fact WHERE fact_id=?', (fid,))]
    rows, not_comparable = [], []
    for rule_id, version, *_ in rules:
        pattern = patterns.get((rule_id, version))
        if not pattern or len(pattern['body']) < 2 and not pattern.get('filters'):
            continue
        best, search = None, None
        for index, triple in enumerate(pattern['body']):
            for fid, *values, kind, datatype in facts:
                if len(triple) > 3 and triple[3] != kind or len(triple) > 4 and triple[4] != datatype:
                    continue
                bound = reasoning.unify(triple, values, {})
                if bound is not None:
                    if _is_var(triple[2]):
                        bound[triple[2]] = values[2], kind, datatype
                    search = search or reasoning.GapSearch(db, pattern['body'], pattern.get('filters', ()))
                    best = search.smallest(bound, [fid], index, best and best[0]) or best
        not_comparable += [dict(rule_id=rule_id, version=version, condition=list(condition), reason=reason)
                           for condition, reason in (search.not_comparable if search else {}).items()]
        if best is None or not best[0]:
            continue
        missing, met, bound = best
        conditions = reasoning.conditions_of(pattern, missing, bound)
        missing = [reasoning.ground(triple, bound)[:3] for triple in missing]
        head = reasoning.ground(pattern['head'], bound)[:3]
        if tuple(head) in known or any(not _is_var(triple[0]) and triple[0] not in things for triple in missing):
            continue
        rows.append(dict(rule_id=rule_id, version=version, missing=missing,
                         met=sorted(set(met)), would_conclude=head, **(dict(conditions=conditions) if conditions else {})))
    return sorted(rows, key=lambda row: (len(row['missing']), -len(row['met']), row['rule_id'])), not_comparable


def _ended_between(db, as_of, today):
    """True when an assertion or a rule of the knowledge base ended after the date as_of and not after today."""
    return any(db.execute(f'SELECT 1 FROM main.{table} WHERE valid_until>? AND valid_until<=? LIMIT 1', (as_of, today)).fetchone()
               for table in ('kb_fact', 'kb_inference_rule'))


def ended_rows(case, facts, rules, today):
    """The assertions of the fact IDs facts and the rules (rule ID, version) whose valid_until is not after today.

    An observation supports its own fact, and a rule supports its conclusion, so these facts have no row."""
    rows = []
    for fid in sorted(facts):
        if fid in case.own or fid in case.run.new:
            continue
        *triple, start, end, passage = case.db.execute(
            'SELECT subject,predicate,object,valid_from,valid_until,passage_id FROM active_fact WHERE fact_id=?', (fid,)).fetchone()
        if end and end <= today:
            rows.append(dict(fact_id=fid, triple=triple, valid_from=start, valid_until=end, passage_id=passage))
    for rule_id, version in sorted(rules):
        start, end, passage = case.db.execute(
            'SELECT valid_from,valid_until,passage_id FROM kb_inference_rule WHERE rule_id=? AND version=?', (rule_id, version)).fetchone()
        if end and end <= today:
            rows.append(dict(rule_id=rule_id, version=version, valid_from=start, valid_until=end, passage_id=passage))
    return rows


def _ended_of(case, chosen, shown, others, rules, today):
    """The key ended of a consultation. shown: {fact ID: triple} of the conclusions and the checks. others: further used
    facts. chosen: {fact ID: shown proof} of the conclusions of the task; another conclusion has its first proof."""
    users, facts, rules, todo = {}, set(), {pair: set() for pair in rules}, [*shown, *others]
    while todo:
        fid = todo.pop()
        if fid in facts:
            continue
        facts.add(fid)
        if fid in case.own or fid not in case.run.new:
            continue
        premises, rule_id, version = chosen.get(fid) or case.proofs_of(fid)[0]
        rules.setdefault((rule_id, version), set()).add(fid)
        for premise in premises:
            users.setdefault(premise, set()).add(fid)
        todo += premises
    rows = ended_rows(case, facts, rules, today)
    for row in rows:
        above, todo = set(), [row['fact_id']] if 'fact_id' in row else list(rules[row['rule_id'], row['version']])
        while todo:
            fid = todo.pop()
            if fid not in above:
                above.add(fid)
                todo += users.get(fid, ())
        row['used_by'] = sorted(shown[fid] for fid in above & shown.keys())
    return rows


def consult(db, observations, as_of=None, today=None):
    """The consultation of the module text on the connection db, which can be read-only. today is the date for the key
    ended, by default the current date."""
    observations, today = read_observations(observations), today or date.today().isoformat()
    since = _ended_between(db, as_of or stored_run(db) or today, today)
    patterns = {(row[0], row[1]): json.loads(row[2]) for row in db.execute(
        "SELECT rule_id,version,body_pattern FROM kb_inference_rule WHERE kind='kb' AND body_pattern IS NOT NULL")}
    texts = {(row[0], row[1]): row[2:] for row in db.execute(
        "SELECT rule_id,version,condition,action,passage_id FROM kb_inference_rule WHERE kind IN ('kb','owl2rl')")}
    with Case(db, as_of, observations, premises=since) as case:
        run, own, states, rules = case.run, case.own, case.states, case.rules
        terms_of = {fid: terms for fid, (terms, _) in zip(own, observations.values())}
        proofs = {fid: case.proofs_of(fid) for fid in run.new if fid not in case.base}
        terms_of.update((fid, run.new[fid][:6]) for fid in proofs)
        assumed = case.assumed
        support, chosen = _supports(own, case.active, assumed, proofs)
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

        conclusions, checks, identities, shown, others = [], [], [], {}, []
        for fid in proofs:
            if fid not in support or fid in own:
                continue
            rule_id, version, _ = proof[fid]
            if fid in states and terms_of[fid][1] == reasoning.POSSIBLE_IDENTITY:
                identities.append(dict(subjects=[terms_of[fid][0], terms_of[fid][2]], rule_id=rule_id, version=version,
                                       observations=sorted(support[fid]), assumptions=sorted(support[fid] & assumed)))
                others.append(fid)
            if states.get(fid) or fid in states and terms_of[fid][1] == reasoning.POSSIBLE_IDENTITY:
                continue  # contradictions holds the value conflicts
            condition, action, passage_id = texts[rule_id, version]
            shown[fid] = list(terms_of[fid][:3])
            row = dict(triple=list(terms_of[fid][:3]), rule_id=rule_id, version=version, rule_condition=condition,
                       rule_action=action, passage_id=passage_id, chain=chain(fid), observations=sorted(support[fid]),
                       assumptions=sorted(support[fid] & assumed), other_proofs=len(proofs[fid]) - 1)
            pattern = patterns.get((rule_id, version)) or {}
            if pattern.get('negated'):
                subject = reasoning.unify(pattern['head'], terms_of[fid][:3], {}) or {}
                row['unless'] = [[[subject.get(t, t) for t in triple[:3]] for triple in group] for group in pattern['negated']]
            (checks if terms_of[fid][1] == VIOLATES and row.get('unless') else conclusions).append(row)
        contradictions = [dict(subject=row['subject'], property=row['property'], status=row['status'], values=[
            dict(fact_id=value['fact_id'], value=value['object'], datatype=value['datatype'], passage_id=value['passage_id'],
                 observations=sorted(support.get(value['fact_id'], ()))) for value in row['values']])
            for row in case.conflicts().values()
            if any(value['fact_id'] in support for value in row['values'])]
        # Rows of the vocabulary itself (a class, a property) carry no information on the case.
        touched = {fid for fid in support if terms_of[fid][1] != VIOLATES}
        known = {tuple(terms_of[fid][:3]) for fid in support}
        named = [term for terms, _ in observations.values() for term in (terms[0], *(terms[2:3] if terms[3] == 'entity' else ()))]
        things = {term for term in named if not db.execute('SELECT 1 FROM main.kb_entity WHERE entity_id=?', (term,)).fetchone()}
        questions, not_comparable = _questions(db, rules, patterns, touched, known, things) if touched else ([], [])
        others += [value['fact_id'] for row in contradictions for value in row['values']]
        others += [fid for row in questions for fid in row['met']]
        ended = _ended_of(case, chosen, shown, others, {(row['rule_id'], row['version']) for row in questions}, today) if since else []
        stored = stored_run(db)
        # An assertion outside its dates on the day of the run was a conclusion when it has a trace.
        withdrawn = [dict(fact_id=fid, triple=triple) for fid, *triple in db.execute(
            """SELECT fact_id,subject,predicate,object FROM main.kb_fact WHERE predicate<>:v AND (origin='derived'
               OR (valid_from>:d OR valid_until<=:d) AND fact_id IN (SELECT fact_id FROM main.kb_fact_trace)) ORDER BY fact_id""",
            dict(v=VIOLATES, d=stored)) if fid not in run.known]
        as_of, left_out = case.as_of, case.left_out
    conclusions.sort(key=lambda row: (row['rule_id'].startswith('owl2rl:'), len(row['chain']), row['rule_id'], row['triple']))
    return dict(as_of=as_of, stored_as_of=stored, stored_conclusions_used=False, conclusions=conclusions,
                conclusions_total=len(conclusions), checks=checks, questions=questions,
                questions_total=len(questions), not_comparable=not_comparable, contradictions=contradictions, possible_identities=identities, withdrawn=withdrawn,
                left_out=sorted(left_out), ended=ended, final_decision='owner', unused_fields=[
                    dict(id=row['id'], fields={key: value for key, value in row.items() if key not in FIELDS})
                    for _, rows in observations.values() for row in rows if set(row) - FIELDS])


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

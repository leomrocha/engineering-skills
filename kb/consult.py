"""Apply the rules of a knowledge base to the observations of one task. The knowledge base does not change.

Usage: consult.py DB OBSERVATIONS.json [--as-of DATE]
OBSERVATIONS.json is a list, or an object with the key observations. Each observation holds
  id             a text, unique in the list
  triple         [subject, predicate, object], for example ["my:outage", "rdf:type", "se:Incident"]
  kind           "entity" (default) or "literal"; a literal can hold datatype and language
  origin         for example measurement, log, engineer, document or assumption
  evidence_id    the log, the test or the document that shows the observation (required, except for an assumption)
  applicability  optional: the conditions of the value as one object, for example {"temperature": "20 degC"}

Result (JSON):
  conclusions    what the rules conclude from the observations: triple, rule, rule text, passage of the rule, the chain
                 of rules, the observations used, the assumptions used, and unless (exceptions of the rule that nobody
                 recorded: an observation of one of them removes the conclusion)
  checks         rules that report a violation only because a fact is not recorded. This is a question, no violation.
                 assumptions is empty when one proof of the conclusion needs no assumption. other_proofs counts the
                 further proofs.
  questions      facts that would complete a rule that the observations already meet in part, the smallest gap first: one
                 row for each rule and each subject of the task that lacks a fact, so two open parts give two rows.
                 conditions holds the numeric conditions of the absent value.
  stored_open    the same rows for the subjects of the knowledge base that no observation names
  possible_identities  two subjects that share an identifying value. No rule copies a fact from one to the other.
  contradictions claims that disagree on a property with one value: an observation is among them, or the proof of a row of
                 this result reads one of them. All stay. disputed of a conclusion, a check or a question names the facts
                 in dispute that its proofs read.
  condition_differences  values and conclusions that differ and that hold for other conditions. state is DIFFERENT, or
                 UNKNOWN when one of them states no conditions. conditions of a conclusion holds the declared conditions of
                 the facts of its proof, and conditions_state MIXED says that one condition has two values there.
  date_differences  values of a property with one value whose dates do not meet, each with its periods
  withdrawn      earlier conclusions the current assertions and observations no longer support. The date of the case can
                 differ from the date of the stored run, stored_as_of.
  left_out       rules with a faulty negation, which did not run
  dated          the assertions and the rules with a start or an end date that a row of this result uses: the shown proof of a
                 conclusion, a check or a possible identity, a value of a contradiction, or a met fact of a question.
                 used_by holds the triples of the conclusions and the checks, and validity compares the dates with as_of
                 (harness/flags.py). An observation of the task supports its own fact.
  ended          the rows of dated whose valid_until is not after today, for a question with a date
  periods_apart  the proofs that give no conclusion because the dates of their facts do not meet, for a question without a
                 date. as_of is then null, and each fact and each rule counts, the ended ones too. exceptions names the
                 facts of an exception that covers each day of the proof.
  limited_by_exceptions  the conclusions of a question without a date that hold only on the days outside an exception:
                 triple, periods (the days on which the conclusion holds) and exceptions with their periods
  unread_exception_dates  the hand-written rules that read an exception with dates as a fact of every day
  invalid_dates  the used assertions with a date that is no calendar date. The date decides nothing.
  unread_observations  observations that no active rule reads: id, triple, reason and rules, the rules that read the predicate
                 with another object. An observation that a rule uses through a derived fact has no row. The absence of a
                 conclusion then says nothing about the observation. reason counts the project rules without a pattern to
                 compare. A conclusion of an owl2rl rule counts as a use.
  unread_values  observations with a value that a rule reads as a number and that is none: id, value, datatype, rules, reason
  earlier_versions  the rules that run in an earlier version, because their newer version ended or was withdrawn.
                 newer_version_ended of a conclusion names that version.
  note           the open points of the dates as text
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

sys.path.append(str(Path(__file__).resolve().parents[1]))
from harness.flags import validity
import reasoning
from reasoning import _is_var
import units

VIOLATES = 'kb:violates'
# An observation with one of these predicates states the vocabulary, for example a subclass, and names no part of a task.
VOCABULARY = {'rdfs:subClassOf', 'rdfs:subPropertyOf', 'rdfs:domain', 'rdfs:range', 'owl:equivalentClass'}
FIELDS = {'id', 'triple', 'kind', 'datatype', 'language', 'origin', 'evidence_id', 'applicability'}


def short_name(iri):
    """The short form of an IRI of the namespaces of kb/ontology.py: 'xsd:decimal'. Another text stays as it is."""
    from ontology import NAMESPACES
    return next((f'{prefix}:{iri[len(base):]}' for prefix, base in NAMESPACES.items()
                 if iri.startswith(base) and len(iri) > len(base)), iri)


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
        if not isinstance(row.get('applicability', {}), dict):
            raise ValueError(f"observation {row['id']}: applicability is an object with the conditions of the value")
        for field in ('datatype', 'language'):
            if not isinstance(row.get(field), (str, type(None))):
                raise ValueError(f"observation {row['id']}: {field} is no text")
        try:
            json.dumps(row, ensure_ascii=False).encode('utf-8')
        except UnicodeEncodeError:
            raise ValueError(f"observation {row['id']!r}: a field holds a character that UTF-8 cannot store") from None
        datatype = row.get('datatype')
        terms = (*triple, kind, short_name(datatype) if isinstance(datatype, str) else datatype, row.get('language'))
        facts.setdefault(reasoning.fact_id(*terms), (terms, []))[1].append(row)
    return facts


def stored_run(db):
    """The date of the last stored reasoning run, or None without a run or for a run without a date."""
    return (db.execute('SELECT as_of FROM kb_reasoning_run ORDER BY rowid DESC LIMIT 1').fetchone() or [None])[0] or None


def annotations_of(rows):
    """The annotations of an observed fact: the declared applicability of its observations, or None. Observations with
    different conditions give the list applicability_of_statements (reasoning.statement_conditions)."""
    stated = []
    for row in rows:
        if (row.get('applicability') or None) not in stated:
            stated.append(row.get('applicability') or None)
    if stated == [None]:
        return None
    return json.dumps(dict(applicability=stated[0]) if len(stated) == 1 else
                      dict(applicability_of_statements=[value or {} for value in stated]), ensure_ascii=False)


class Trial:
    """The facts after a change of a case (Case.change): run is the evaluation, and states names the conflict facts."""

    def __init__(self, db, run, states, rules):
        self.db, self.run, self.states = db, run, states
        self.conflicts = conflicts_of(db, rules, run.periods)

    def derived(self):
        """{fact ID: (subject, predicate, object)} of the conclusions, without the conflict facts of the engine."""
        return {fid: terms for fid, *terms in self.db.execute(
            "SELECT fact_id,subject,predicate,object FROM active_fact WHERE origin='derived'") if fid not in self.states}

    def holds(self, triple):
        return self.db.execute('SELECT 1 FROM active_fact WHERE subject=? AND predicate=? AND object=?',
                               tuple(triple)).fetchone() is not None


def conflicts_of(db, rules, periods=None, differences=None):
    """{(subject, property): conflict} of the active facts. periods, differences: see reasoning.find_value_conflicts."""
    return {(row['subject'], row['property']): row for row in reasoning.find_value_conflicts(
        db, {rule[0]: rule[1] for rule in rules}, periods, differences)}


def condition_differences(rows):
    """The conclusions with one subject and one predicate, other objects and other conditions, in the form of
    condition_differences. rows: triple, conditions and sources of each conclusion."""
    groups, found = {}, []
    for row in rows:
        groups.setdefault(tuple(row['triple'][:2]), []).append(row)
    for (subject, predicate), group in groups.items():
        differ, open_ = {}, {}
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a['triple'][2] == b['triple'][2]:
                    continue
                one, other = a.get('conditions', {}), b.get('conditions', {})
                if any(key in other and not any(units.equal_values(x, y, numeric_text=True) for x in values for y in other[key])
                       for key, values in one.items()):
                    differ.update({id(a): a, id(b): b})
                elif bool(one) != bool(other) and predicate != 'rdf:type':  # one thing can have two classes
                    open_.update({id(a): a, id(b): b})
        for state, members in (('DIFFERENT', differ), ('UNKNOWN', open_)):
            if members:
                found.append(dict(subject=subject, property=predicate, state=state, values=[
                    dict(value=row['triple'][2], conditions=row.get('conditions', {}), sources=row['sources']) for row in members.values()]))
    return found


class Case:
    """The conclusions of one date from the active assertions and the observations of one task.

    as_of None: a question without a date. Each assertion and each rule counts, the ended ones too, and run.periods holds
    the dates of the facts (kb/rule_evaluation.py).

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
        self.as_of = as_of
        if as_of is not None:
            valid_as_of(as_of)
        self.every = reasoning.active_rules(db, self.as_of)
        self.spans = reasoning.rule_periods(db) if as_of is None else {}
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
        periods = self._periods()
        self.further, self.own, self.active = {}, {}, set()

        def keep(fid, *proof):
            self.further.setdefault(fid, []).append(proof)

        run = reasoning.Evaluation(self.db, rules, other_proof=keep if self.proofs else None, periods=periods, rule_periods=self.spans)
        run.brief = not self.premises
        run.run(self.negating)
        run.brief, run.other_proof, self.base = False, keep, set(run.new)
        for fid, (terms, rows) in self.observed.items():
            fid = run.ids.get(terms) or reasoning.stored_fact_id(self.db, terms) or fid
            self.own[fid] = rows
            if fid in run.known:
                self.active.add(fid)
            run.add(fid, terms, 'asserted', annotations_of(rows))
        return run

    def _periods(self):
        return reasoning.fact_periods(self.db) if self.as_of is None else None

    def below(self, facts):
        """The fact IDs facts and each fact of their proofs, down to the assertions. The case needs proofs or premises."""
        seen, todo = set(), list(facts)
        while todo:
            fid = todo.pop()
            if fid not in seen:
                seen.add(fid)
                todo += [premise for premises, *_ in self.proofs_of(fid) for premise in premises]
        return seen

    def dated_rows(self, facts, rules=()):
        """The assertions among the fact IDs facts and the rules (rule ID, version) with a start or an end date.

        A row holds fact_id with its triple, or rule_id with its version, the stored dates, the passage and the validity for
        the date of the case. periods holds the intervals of a fact that several passages date. An observation supports its
        own fact, and a rule supports its conclusion, so these facts have no row."""
        rows = []
        for fid in sorted(facts):
            if fid in self.own or fid in self.run.new:
                continue
            *triple, start, end, passage = self.db.execute(
                'SELECT subject,predicate,object,valid_from,valid_until,passage_id FROM active_fact WHERE fact_id=?', (fid,)).fetchone()
            period = reasoning.period_field(self.run.period(fid))
            if start or end or period:
                rows.append(dict(fact_id=fid, triple=triple, valid_from=start, valid_until=end, passage_id=passage, **period))
        for rule_id, version in sorted(rules):
            start, end, passage = self.db.execute(
                'SELECT valid_from,valid_until,passage_id FROM kb_inference_rule WHERE rule_id=? AND version=?', (rule_id, version)).fetchone()
            if start or end:
                rows.append(dict(rule_id=rule_id, version=version, valid_from=start, valid_until=end, passage_id=passage))
        for row in rows:
            row['validity'] = validity(row, self.as_of)['validity']
        return rows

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

    def conflicts(self, differences=None):
        return conflicts_of(self.db, self.rules, self.run.periods, differences)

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
        db, start = self.db, [not full and self.left_out == self.start_out and not self.run.dated]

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
                run = reasoning.Evaluation(db, rules, blocked=set(block), periods=self._periods(), rule_periods=self.spans)
                for fid, (terms, rows) in zip(self.own, self.observed.values()):
                    if fid not in gone:
                        run.add(fid, terms, 'asserted', annotations_of(rows))
            for fid, (terms, rows) in add.items():
                run.add(run.ids.get(terms) or reasoning.stored_fact_id(db, terms) or fid, terms, 'asserted', annotations_of(rows))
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
    """(rows, rows on stored terms, not comparable). The absent facts of each rule whose body holds a fact of the case.

    One search for each rule and each subject of the task: a rule that is complete for one part stays open for another one.
    Fields of a row: rule_id, version, missing, met, would_conclude. A row of the second list asks about a subject of the
    knowledge base that is no term of the task. The third list names each condition of such a rule
    whose two values have no order: rule_id, version, condition, reason.

    things holds the terms of the task itself. A question asks about them."""
    facts = [row for fid in sorted(touched) for row in db.execute(
        'SELECT fact_id,subject,predicate,object,object_kind,datatype FROM active_fact WHERE fact_id=?', (fid,))]
    found, not_comparable = {}, []
    for rule_id, version, *_ in rules:
        pattern = patterns.get((rule_id, version))
        if not pattern or len(pattern['body']) < 2 and not pattern.get('filters'):
            continue
        best, search = {}, None
        for index, triple in enumerate(pattern['body']):
            for fid, *values, kind, datatype in facts:
                if len(triple) > 3 and triple[3] != kind or len(triple) > 4 and triple[4] != datatype:
                    continue
                bound = reasoning.unify(triple, values, {})
                if bound is not None:
                    subject = next((term for term in (values[0], values[2]) if term in things), values[0])
                    if _is_var(triple[2]):
                        bound[triple[2]] = values[2], kind, datatype
                    search = search or reasoning.GapSearch(db, pattern['body'], pattern.get('filters', ()))
                    earlier = best.get(subject)
                    smaller = search.smallest(bound, [fid], index, earlier and earlier[0])
                    if smaller:
                        best[subject] = smaller
        not_comparable += [dict(rule_id=rule_id, version=version, condition=list(condition), reason=reason)
                           for condition, reason in (search.not_comparable if search else {}).items()]
        for missing, met, bound in best.values():
            if not missing:
                continue
            conditions = reasoning.conditions_of(pattern, missing, bound)
            missing = [reasoning.ground(triple, bound)[:3] for triple in missing]
            head = reasoning.ground(pattern['head'], bound)[:3]
            if tuple(head) in known:
                continue
            stored = any(not _is_var(triple[0]) and triple[0] not in things for triple in missing)
            row = found.setdefault((stored, rule_id, version, json.dumps([missing, head])), dict(
                rule_id=rule_id, version=version, missing=missing, met=[], would_conclude=head,
                **(dict(conditions=conditions) if conditions else {})))
            row['met'] = sorted({*row['met'], *met})
    rows = [sorted((row for (stored, *_), row in found.items() if stored == which),
                   key=lambda row: (len(row['missing']), -len(row['met']), row['rule_id'], row['missing'])) for which in (False, True)]
    return *rows, not_comparable


def _unread_values(rules, patterns, observations):
    """The observations whose value a rule compares as a number and that hold no number: id, value, datatype, rules, reason."""
    found = {}
    for rule_id, version, *_ in rules:
        pattern = patterns.get((rule_id, version)) or {}
        numbers = {side for left, operator, right in pattern.get('filters', ()) if operator not in ('=', '<>')
                   for side in (left, right) if _is_var(side)}
        for triple in pattern.get('body', ()):
            if triple[2] not in numbers:
                continue
            for terms, rows in observations.values():
                *values, kind, datatype, _ = terms
                if kind != 'literal' or reasoning.unify(triple, values, {}) is None:
                    continue
                reason = (None if datatype in reasoning.NUMERIC and units.quantity(values[2]) is not None else
                          'the observation states no datatype, and the rule reads numbers of a numeric datatype' if datatype is None else
                          f'{datatype} is no numeric datatype' if datatype not in reasoning.NUMERIC else 'the text is no number')
                for row in rows if reason else ():
                    entry = found.setdefault(row['id'], dict(id=row['id'], value=values[2], datatype=row.get('datatype'), rules=[],
                                                             reason=reason))
                    entry['rules'] += [rule_id] if rule_id not in entry['rules'] else []
    return list(found.values())


def _unread_observations(rules, patterns, observations, used):
    """The observations that agree with no pattern of the active rules: id, triple, reason, rules. used holds the IDs of the
    observations that a derived fact uses. A negated pattern reads a fact too."""
    read, open_rules = [], 0
    for rule_id, version, *_ in rules:
        pattern = patterns.get((rule_id, version))
        open_rules += pattern is None and not rule_id.startswith('owl2rl:')
        read += [(rule_id, triple) for triple in [*pattern['body'], *(row for group in pattern.get('negated') or () for row in group)]
                 ] if pattern else []
    found = []
    for terms, rows in observations.values():
        *values, kind, datatype, _ = terms
        agrees = lambda triple: (not (len(triple) > 3 and triple[3] != kind or len(triple) > 4 and triple[4] != datatype)
                                 and reasoning.unify(triple, values, {}) is not None)
        if any(agrees(triple) for _, triple in read):
            continue
        others = sorted({rule_id for rule_id, triple in read if triple[1] == values[1]})
        reason = f'no active rule pattern reads the predicate {values[1]}'
        if others:
            reason += f' with this subject and the {kind} {values[2]}' + (f' of the datatype {datatype}' if datatype else '')
        if open_rules:
            reason += f'; {open_rules} active rules hold no pattern, so this comparison leaves them out'
        found += [dict(id=row['id'], triple=values, reason=reason, rules=others) for row in rows if row['id'] not in used]
    return found


def ended_on(rows, today):
    """The rows of dated_rows whose valid_until is a day not after today."""
    return [row for row in rows if reasoning.readable(row['valid_until']) and row['valid_until'] <= today]


def date_note(as_of, dated, apart=(), limited=(), unread=()):
    """The open points of the dates as text, or None: the question without a date, the used records with dates, and the
    proofs that lose days (reasoning.periods_apart, limited_by_exceptions, unread_exception_dates)."""
    parts = []
    if as_of is None:
        parts.append('The question names no date.')
        if dated:
            first = '; '.join(f"{' '.join(row['triple']) if 'triple' in row else row['rule_id']}: valid from {row['valid_from'] or 'no stated day'}, "
                              f"end {row['valid_until'] or 'not stated'}" for row in dated[:3])
            parts.append(f'{len(dated)} used facts and rules have a start or an end date, so their validity for this question is unknown'
                         f' ({first}{"; the list dated holds the others" if len(dated) > 3 else ""}).')
        parts += reasoning.dates_note(apart, limited) + reasoning.unread_exception_note(unread)
    return ' '.join(parts) or None


def _dated_of(case, chosen, shown, others, rules):
    """(rows, errors, used facts): the key dated of a consultation, and the errors of the used rows. shown: {fact ID: triple} of the conclusions and the checks. others: further used
    facts. chosen: {fact ID: shown proof} of the conclusions of the task; another conclusion has its first proof."""
    users, facts, rules, todo = {}, set(), {pair: set() for pair in rules}, [*shown, *others]
    while todo:
        fid = todo.pop()
        if fid in facts:
            continue
        facts.add(fid)
        if fid in case.own or fid not in case.run.new:
            continue
        # Without a date no version of a record is the valid one, so the facts of each proof count.
        proofs = case.proofs_of(fid)
        for premises, rule_id, version in proofs if case.as_of is None else [chosen.get(fid) or proofs[0]]:
            rules.setdefault((rule_id, version), set()).add(fid)
            # An exception that takes days from the proof is a used fact too.
            _, groups = case.run.limits.get((rule_id, version, json.dumps(premises, separators=(',', ':'), ensure_ascii=False)), ((), ()))
            used = [*premises, *(fact for group in groups for fact in group)]
            for premise in used:
                users.setdefault(premise, set()).add(fid)
            todo += used
    rows, errors = case.dated_rows(facts, rules), reasoning.record_errors(case.db, facts, rules)
    for row in rows + errors:
        above, todo = set(), [row['fact_id']] if 'fact_id' in row else list(rules[row['rule_id'], row['version']])
        while todo:
            fid = todo.pop()
            if fid not in above:
                above.add(fid)
                todo += users.get(fid, ())
        row['used_by'] = sorted(shown[fid] for fid in above & shown.keys())
    return rows, errors, facts


def consult(db, observations, as_of=None, today=None):
    """The consultation of the module text on the connection db, which can be read-only. today is the date for the key
    ended of a question with a date, by default the current date. It is no date of the question."""
    observations, today = read_observations(observations), today or date.today().isoformat()
    patterns = {(row[0], row[1]): json.loads(row[2]) for row in db.execute(
        "SELECT rule_id,version,body_pattern FROM kb_inference_rule WHERE kind='kb' AND body_pattern IS NOT NULL")}
    texts = {(row[0], row[1]): row[2:] for row in db.execute(
        "SELECT rule_id,version,condition,action,passage_id FROM kb_inference_rule WHERE kind IN ('kb','owl2rl')")}
    with Case(db, as_of, observations, proofs=True) as case:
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

        differences = []
        conflicts = case.conflicts(differences)
        claims = {value['fact_id'] for row in conflicts.values() for value in row['values']}
        newer = {row['rule_id']: row['newer_version'] for row in reasoning.earlier_versions(db, case.as_of, case.every)}
        conclusions, checks, identities, shown, others, reads = [], [], [], {}, [], set()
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
            below = case.below([fid])
            reads |= below
            if below & claims:
                row['disputed'] = sorted(below & claims)
            tree, todo = set(), [fid]  # the shown proof, for the conditions
            while todo:
                item = todo.pop()
                if item not in tree:
                    tree.add(item)
                    premises = chosen[item][0] if item in chosen else () if item in own else (case.proofs_of(item) or [((),)])[0][0]
                    todo += premises
            row.update(reasoning.conditions_below(db, tree))
            if rule_id in newer and version < newer[rule_id]:
                row['newer_version_ended'] = newer[rule_id]
            pattern = patterns.get((rule_id, version)) or {}
            if pattern.get('negated'):
                subject = reasoning.unify(pattern['head'], terms_of[fid][:3], {}) or {}
                row['unless'] = [[[subject.get(t, t) for t in triple[:3]] for triple in group] for group in pattern['negated']]
            (checks if terms_of[fid][1] == VIOLATES and row.get('unless') else conclusions).append(row)
        # Rows of the vocabulary itself (a class, a property) carry no information on the case.
        touched = {fid for fid in support if terms_of[fid][1] != VIOLATES}
        known = {tuple(terms_of[fid][:3]) for fid in support}
        named = [term for terms, _ in observations.values() for term in (terms[0], *(terms[2:3] if terms[3] == 'entity' else ()))]
        things = {term for term in named if not db.execute('SELECT 1 FROM main.kb_entity WHERE entity_id=?', (term,)).fetchone()}
        things |= {terms[0] for terms, _ in observations.values() if terms[1] not in VOCABULARY}
        questions, stored_open, not_comparable = _questions(db, rules, patterns, touched, known, things) if touched else ([], [], [])
        for row in questions + stored_open:
            below = case.below(row['met'])
            reads |= below
            if below & claims:
                row['disputed'] = sorted(below & claims)
        contradictions = [dict(subject=row['subject'], property=row['property'], status=row['status'], values=[
            dict(fact_id=value['fact_id'], value=value['object'], datatype=value['datatype'], passage_id=value['passage_id'],
                 observations=sorted(support.get(value['fact_id'], ()))) for value in row['values']])
            for row in conflicts.values() if any(value['fact_id'] in support or value['fact_id'] in reads for value in row['values'])]
        differences = [row for row in differences if any(
            fid in support or fid in reads for value in row['values'] for fid in value['sources'])]
        lists = reasoning.difference_lists(differences)
        lists['condition_differences'] += condition_differences([dict(row, sources=row['observations']) for row in conclusions])
        others += [value['fact_id'] for row in contradictions for value in row['values']]
        others += [fid for row in questions + stored_open for fid in row['met']]
        dated, errors, used = _dated_of(case, chosen, shown, others, {(row['rule_id'], row['version']) for row in questions + stored_open})
        apart = reasoning.periods_apart(db, run, used | set(support)) if run.apart else []
        limited = reasoning.limited_by_exceptions(db, run, used)
        unread_dates = reasoning.unread_exception_dates(db, run)
        invalid = [row for row in reasoning.invalid_dates(db) if row['fact_id'] in used and row['fact_id'] not in own]
        unread = _unread_values(rules, patterns, observations)
        unread_observations = _unread_observations(rules, patterns, observations, {
            ident for fid, idents in support.items() if fid not in own for ident in idents})
        earlier = reasoning.earlier_versions(db, case.as_of, case.every)
        stored = stored_run(db)
        # An assertion outside its dates on the day of the run was a conclusion when it has a trace.
        withdrawn = [dict(fact_id=fid, triple=triple) for fid, *triple in db.execute(
            """SELECT fact_id,subject,predicate,object FROM main.kb_fact WHERE predicate<>:v AND (origin='derived'
               OR (valid_from>:d OR valid_until<=:d) AND fact_id IN (SELECT fact_id FROM main.kb_fact_trace)) ORDER BY fact_id""",
            dict(v=VIOLATES, d=stored)) if fid not in run.known]
        as_of, left_out = case.as_of, case.left_out
    for row in conclusions + checks:
        wrong = sorted({error['record_id'] for error in errors if row['triple'] in error['used_by']})
        if wrong:
            row.update(information='INCOMPLETE', incomplete=wrong)
    conclusions.sort(key=lambda row: (row['rule_id'].startswith('owl2rl:'), len(row['chain']), row['rule_id'], row['triple']))
    return dict(as_of=as_of, stored_as_of=stored, stored_conclusions_used=False, conclusions=conclusions,
                conclusions_total=len(conclusions), **reasoning.error_fields(errors), checks=checks, questions=questions,
                questions_total=len(questions), stored_open=stored_open, **lists, unread_observations=unread_observations, unread_values=unread, not_comparable=not_comparable, contradictions=contradictions, possible_identities=identities, withdrawn=withdrawn,
                left_out=sorted(left_out), ended=ended_on(dated, today) if as_of is not None else [], dated=dated, periods_apart=apart,
                limited_by_exceptions=limited, unread_exception_dates=unread_dates, invalid_dates=invalid, earlier_versions=earlier,
                note=date_note(as_of, dated, apart, limited, unread_dates), final_decision='owner', unused_fields=[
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

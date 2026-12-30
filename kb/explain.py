"""Why a goal holds, why it does not hold, and what changes it. No function writes to the knowledge base.

Commands: ontology.py answer, what-if and what-changes. Each function reads a consult.Case with proofs=True: the active
assertions of one date, the observations of one task, and every proof that the rules give.

answer        status holds, contested or does_not_hold.
              why       every derivation of the goal that needs no circle: rule, premises, assumptions and height.
              facts     each fact below the goal, with its passage or its observations, and with its own derivations.
              claims    the values that disagree and that a derivation uses. The status is contested when no derivation
                        stays without these values.
              outside_dates  the assertions of the goal itself outside their validity dates, with dates and passage, when
                        the goal does not hold. They are no evidence at the date as_of.
              unknown_terms  the terms of the goal that no entity record, no active fact and no assertion outside its
                        validity dates holds.
              why_not   for each rule that can conclude the goal, the reasons that it gives no conclusion:
                        missing_fact, condition (a stored value breaks a condition), unread_value (a rule reads the value
                        as a number, and it is none), exception_met (a fact blocks the
                        rule) and rule_left_out (the rule did not run). ended of a missing_fact reason lists the
                        assertions outside their validity dates that match the absent fact, or a fact that a rule needs
                        to conclude it, and that meet the conditions on its value. Such an assertion is no evidence at
                        the date as_of.
              dated     the assertions and the rules of the shown derivations with a start or an end date. validity
                        compares the dates with as_of. ended holds the rows whose valid_until is not after today, for a
                        question with a date.
              as_of     null for a question without a date. Each assertion and each rule then counts, the ended ones too,
                        and note says it. A premise pair whose dates do not meet gives no derivation (periods_apart).
                        limited_by_exceptions names the conclusions that hold only outside the days of an exception.
              conditions  of a derivation: the declared conditions of the assertions below it, for each key the different
                        values. conditions_state MIXED: one condition has two values there.
              supports  of a fact: each statement of it, when several exist, with its dates and its validity (harness/flags.py). Each one
                        that holds at as_of counts as a document.
              inactive_rules  the pattern rules that can conclude the goal and that did not run because of their status,
                        dates or version. They give no conclusion and no reason.
              stored    the state of the goal in the last stored run: as_of, holds, and agrees with this answer. The
                        answer never reads it. None without a run.
              sources   for each passage of the answer: the publication (title, issuer, edition, edition_id, document_id),
                        the locators, and the statement of the knowledge base with its kind, scope and limits. statement
                        and summary are texts of the knowledge base and no quotation of the publication.
              original_documents  the count of the publications behind documents: two editions or two records of one
                        publication count once. The premises and the rule of one derivation support the goal together, so
                        the count is no count of independent proofs.
what_if       the conclusions and the conflicts that a change adds and removes.
what_changes  changes that give the goal another status, each one checked with the rules.

Height: a fact without a rule has the height 0. A conclusion has 1 plus the highest premise of its lowest derivation.
A derivation is shown when its premises hold without the conclusion, so no shown derivation proves a fact by itself.
A hand-written SELECT (OWL 2 RL rules on lists) gives the proof that it selects, and a pattern rule gives every proof.
"""
from collections import deque
from datetime import date
from itertools import product
import json
import re
import time

import consult
import lineage
import reasoning
import units
from reasoning import SAME, VIOLATION, _is_var, unify

ANY = 'case:any-'  # an invented entity that stands for a free variable in a trial


def _goal(goal):
    goal = list(goal)
    if len(goal) != 3 or not all(isinstance(term, str) and term.strip() for term in goal) or any(map(_is_var, goal)):
        raise ValueError('a goal is a subject, a predicate and an object without a variable')
    return goal


def goal_facts(case, goal):
    """The IDs of the active facts with the triple goal. Literals with several datatypes or languages give several facts."""
    return [row[0] for row in case.db.execute(
        'SELECT fact_id FROM active_fact WHERE subject=? AND predicate=? AND object=? ORDER BY fact_id', goal)]


def derivations(case, roots):
    """Every proof of the facts roots and of the facts below them: {fact ID: [(premises, rule ID, version)]}."""
    found, todo = {}, list(roots)
    while todo:
        fid = todo.pop()
        if fid not in found:
            found[fid] = case.proofs_of(fid)
            todo += [premise for premises, *_ in found[fid] for premise in premises]
    return found


def _leaf(case, fid):
    """True for a fact that holds without a rule: an active assertion or an observation."""
    return fid not in case.run.new or fid in case.own


def heights(case, proofs, gone=frozenset()):
    """({fact ID: height}, {fact ID: the premises of its lowest derivation}) for the facts of proofs without gone."""
    height, chosen, users, left = {}, {}, {}, []
    for fid, rows in proofs.items():
        for premises, *_ in rows:
            for premise in set(premises):
                users.setdefault(premise, []).append(len(left))
            left.append([fid, len(set(premises)), premises])
    todo = deque(sorted(fid for fid in proofs if _leaf(case, fid) and fid not in gone))
    height.update((fid, 0) for fid in todo)
    for fid, count, premises in left:
        if not count and fid not in height:
            height[fid], chosen[fid] = 1, premises
            todo.append(fid)
    # The queue holds the facts in ascending height, so the first complete derivation of a fact is a lowest one.
    while todo:
        fid = todo.popleft()
        for index in users.get(fid, ()):
            row = left[index]
            row[1] -= 1
            if not row[1] and row[0] not in height:
                height[row[0]], chosen[row[0]] = height[fid] + 1, row[2]
                todo.append(row[0])
    return height, chosen


def _sound(proofs, height, case, fid):
    """The proofs of one fact whose premises hold without the fact."""
    rows = [row for row in proofs[fid] if all(premise in height for premise in row[0])]
    if all(max((height[p] for p in row[0]), default=0) < height[fid] for row in rows):
        return rows
    others, _ = heights(case, {key: value for key, value in proofs.items() if key != fid}, {fid})
    return [row for row in rows if all(premise in others for premise in row[0])]


class _Texts:
    def __init__(self, case):
        self.case = case
        self.rules = {(row[0], row[1]): row[2:] for row in case.db.execute(
            "SELECT rule_id,version,condition,action,passage_id,body_pattern FROM kb_inference_rule WHERE kind IN ('kb','owl2rl')")}

    def rule(self, rule_id, version):
        condition, action, passage, _ = self.rules[rule_id, version]
        return dict(rule_id=rule_id, version=version, rule_condition=condition, rule_action=action, passage_id=passage)

    def pattern(self, rule_id, version):
        text = self.rules[rule_id, version][3]
        return json.loads(text) if text else None

    def values(self, pattern, premises):
        """The variable values of one proof of a pattern rule."""
        bound = {}
        for triple, premise in zip(pattern['body'], premises):
            bound = unify(triple, self.case.terms(premise)[:3], bound)
        return bound

    def fact(self, fid):
        subject, predicate, obj, kind, datatype, language = self.case.terms(fid)
        row = dict(triple=[subject, predicate, obj], kind=kind)
        row.update({key: value for key, value in (('datatype', datatype), ('language', language)) if value})
        if fid not in self.case.run.new and fid not in self.case.own or fid in self.case.active and fid not in self.case.run.new:
            row['passage_id'], *dates = self.case.db.execute(
                'SELECT passage_id,valid_from,valid_until FROM active_fact WHERE fact_id=?', (fid,)).fetchone()
            row.update({key: value for key, value in zip(('valid_from', 'valid_until'), dates) if value})
            supports = [s for s in reasoning.fact_supports(self.case.db, fid) if s['status'] == 'active']
            if len(supports) > 1:
                row['supports'] = [dict({key: value for key, value in s.items() if value is not None and key not in ('annotations', 'support_key')},
                                        validity=consult.validity(s, self.case.as_of)['validity'],
                                        **(dict(applicability=reasoning.applicability(s['annotations'])) if reasoning.applicability(s['annotations']) else {}))
                                   for s in supports]
        note = self.case.db.execute('SELECT annotations FROM active_fact WHERE fact_id=?', (fid,)).fetchone()
        found, _ = reasoning.conditions_of_facts(note or ())
        if found:
            row['applicability'] = {key: values[0] if len(values) == 1 else values for key, values in found.items()}
        if fid in self.case.own:
            row['observations'] = sorted(item['id'] for item in self.case.own[fid])
            row['observed'] = [dict(id=item['id'], origin=item.get('origin'), evidence_id=item.get('evidence_id'))
                               for item in sorted(self.case.own[fid], key=lambda item: item['id'])]
        return row


def _documents(db, passages):
    """The source documents of the passages, in text order."""
    return sorted({row[0] for passage in passages if passage for row in db.execute(
        """SELECT e.document_id FROM src_source_passage p JOIN document_section s USING(section_id)
           JOIN document_edition e USING(edition_id) WHERE p.passage_id=?""", (passage,))})


def _original_documents(db, documents):
    """The count of the publications behind the document IDs. A successor edition has the original of the earlier one."""
    if len(documents) < 2:
        return len(documents)
    records = [dict(zip(('document_id', 'title', 'issuer'), db.execute(
        'SELECT document_id,title,issuer FROM source_document WHERE document_id=?', (document,)).fetchone())) for document in documents]
    place, links = {document: index for index, document in enumerate(documents)}, []
    if db.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='edition_successor'").fetchone():
        # A chain of editions connects two documents when an edition between them belongs to a third document.
        root = {}

        def find(document):
            while root.get(document, document) != document:
                document = root[document]
            return document

        for one, other in db.execute("""SELECT p.document_id,n.document_id FROM edition_successor s
                JOIN document_edition p ON p.edition_id=s.previous_edition_id
                JOIN document_edition n ON n.edition_id=s.next_edition_id ORDER BY 1,2"""):
            root[find(one)] = find(other)
        chains = {}
        for document, index in place.items():
            links.append((chains.setdefault(find(document), index), index, 'successor edition'))
    return len(lineage.originals(records, [link for link in links if link[0] != link[1]]))


def _passages_of(value):
    """Every passage ID below value."""
    found, todo = set(), [value]
    while todo:
        value = todo.pop()
        if isinstance(value, dict):
            if value.get('passage_id'):
                found.add(value['passage_id'])
            todo += value.values()
        elif isinstance(value, (list, tuple)):
            todo += value
    return found


def _publications(db, passages):
    """{passage ID: the publication, the locators and the stored statement}. A row omits each absent value."""
    names = ('title', 'issuer', 'edition', 'edition_id', 'document_id', 'locator', 'section_locator', 'statement', 'statement_kind',
             'scope', 'limits', 'summary')
    found = {}
    for passage in sorted(passages):
        row = db.execute(
            """SELECT d.title,d.issuer,e.revision,e.edition_id,d.document_id,p.locator,s.locator,t.statement_text,t.statement_kind,
                      t.scope,t.limits,p.summary
               FROM src_source_passage p LEFT JOIN document_section s ON s.section_id=p.section_id
               LEFT JOIN document_edition e ON e.edition_id=s.edition_id LEFT JOIN source_document d ON d.document_id=e.document_id
               LEFT JOIN source_statement t ON t.statement_id=p.statement_id WHERE p.passage_id=?""", (passage,)).fetchone()
        if row:
            found[passage] = {name: value for name, value in zip(names, row) if value not in (None, '')}
    return found


def _claims(case, texts, facts):
    """The conflicts with a claim among facts: subject, property, status and every value with its source."""
    return [dict(subject=row['subject'], property=row['property'], status=row['status'], values=[
        dict(texts.fact(value['fact_id']), fact_id=value['fact_id']) for value in row['values']])
        for _, row in sorted(case.conflicts().items()) if any(value['fact_id'] in facts for value in row['values'])]


def why(case, goal):
    """The part of answer for a goal that holds."""
    texts, roots = _Texts(case), goal_facts(case, _goal(goal))
    proofs = derivations(case, roots)
    height, _ = heights(case, proofs)
    support, _ = consult._supports({fid: rows for fid, rows in case.own.items() if fid in proofs}, case.active, case.assumed,
                                   {fid: rows for fid, rows in proofs.items() if rows and fid in case.run.new})
    shown, todo = {}, list(roots)
    while todo:
        fid = todo.pop()
        if fid in shown:
            continue
        rows = []
        for premises, rule_id, version in _sound(proofs, height, case, fid):
            row = dict(texts.rule(rule_id, version), premises=premises, height=1 + max((height[p] for p in premises), default=0),
                       assumptions=sorted(set().union(*(support.get(p, set()) for p in premises)) & case.assumed),
                       **reasoning.conditions_below(case.db, case.below(premises)))
            pattern = texts.pattern(rule_id, version)
            if pattern and pattern.get('negated'):
                bound = texts.values(pattern, premises)
                row['unless'] = [[reasoning.ground(triple, bound)[:3] for triple in group] for group in pattern['negated']]
            rows.append(row)
            todo += premises
        rows.sort(key=lambda row: (len(row['assumptions']), row['height'], row['rule_id'], row['premises']))
        shown[fid] = dict(texts.fact(fid), height=height[fid], derivations=rows)
    claims = _claims(case, texts, shown)
    disputed = {value['fact_id'] for row in claims for value in row['values']}
    contested = disputed and not any(root in heights(case, proofs, disputed)[0] and root not in disputed for root in roots)
    passages = {row.get('passage_id') for fact in shown.values() for row in (fact, *fact['derivations'], *(
        s for s in fact.get('supports', ()) if s['validity'] not in ('EXPIRED', 'NOT_YET_VALID')))}
    documents = _documents(case.db, passages)
    return dict(status='contested' if contested else 'holds', fact_ids=roots,
                why=[dict(row, fact_id=fid) for fid in roots for row in shown[fid]['derivations']],
                facts=dict(sorted(shown.items())), source_documents=len(documents), documents=documents,
                original_documents=_original_documents(case.db, documents), claims=claims)


def _met(case, group):
    """The facts that meet every pattern of an exception group, or None."""
    found = reasoning.smallest_gap(case.db, group, {})
    return found[1] if found and not found[0] else None


def _exceptions(case, pattern, groups):
    """A reason exception_met for each exception group that the facts meet. A group with an unknown value of the body
    gives no reason, because another value decides it."""
    names = {term for triple in pattern['body'] for term in triple[:3] if _is_var(term)}
    result = []
    for group in groups:
        if any(term in names for triple in group for term in triple[:3]):
            continue
        facts = _met(case, group)
        if facts:
            result.append(dict(kind='exception_met', triples=[list(case.terms(fid)[:3]) for fid in facts], fact_ids=facts))
    return result


def _matches(case, pattern, bound):
    """The premises of each match of the body with the known values, without the exceptions."""
    head = [bound.get(term, term) for term in pattern['head'][:3]]
    sql = reasoning.compile_pattern(pattern['body'], pattern['head'], (), pattern.get('filters', ()))
    return sorted(json.loads(row[0]) for row in case.db.execute(
        f'SELECT premises FROM ({sql}) WHERE subject=? AND predicate=? AND object=?', head))


def _outside_dates(case):
    """{predicate: rows} of the assertions outside their validity dates that no rule derives again at the date of the case.
    A question without a date has none."""
    found = {}
    if case.as_of is None:
        return found
    for row in case.db.execute(
            f"""SELECT fact_id,subject,predicate,object,object_kind,datatype,valid_from,valid_until,passage_id FROM main.kb_fact
               WHERE origin='asserted' AND NOT {reasoning.valid_at(case.as_of)} ORDER BY fact_id"""):
        if row[0] not in case.run.known:
            found.setdefault(row[2], []).append(tuple(row))
    return found


def _outside_row(row):
    fid, subject, predicate, obj, _, _, start, end, passage = row
    return dict(fact_id=fid, triple=[subject, predicate, obj], valid_from=start, valid_until=end, passage_id=passage)


def _needed(patterns, triple, limits, ways):
    """The pattern triple and each missing pattern of ways, with the conditions on its variables: [(pattern, conditions)].

    A condition on a variable of a pattern also holds for the head of each rule that concludes the pattern."""
    needed, todo, seen = [(triple, limits)], [(way, triple, limits) for way in ways], set()
    while todo:
        way, above, limits = todo.pop()
        names = {term: own for term, own in zip(above[:3], patterns[way['rule_id'], way['version']]['head']) if _is_var(term)}
        limits = way.get('conditions', []) + [[names.get(left, left), operator, names.get(right, right)]
                                              for left, operator, right in limits
                                              if all(not _is_var(side) or side in names for side in (left, right))]
        key = id(way), json.dumps(limits)
        if key not in seen:
            seen.add(key)
            for position, pattern in enumerate(way['missing']):
                needed.append((pattern, limits))
                todo += [(below, pattern, limits) for below in way.get('through', {}).get(position, ())]
    return needed


def _ended(case, outside, needed):
    """The key ended of a missing_fact reason: the rows of outside that match a pattern of needed and meet its conditions."""
    found = {}
    for pattern, limits in needed:
        search = reasoning.GapSearch(case.db, [pattern], limits)
        named = not _is_var(pattern[1])
        for row in outside.get(pattern[1], ()) if named else (row for rows in outside.values() for row in rows):
            *terms, kind, datatype = row[1:6]
            if len(pattern) > 3 and pattern[3] != kind or len(pattern) > 4 and pattern[4] != datatype:
                continue
            bound = unify(pattern, terms, {})
            if bound is None:
                continue
            values = {term: (value, 'entity', None) for term, value in bound.items()}
            if _is_var(pattern[2]):
                values[pattern[2]] = terms[2], kind, datatype
            if search.holds(values):
                found[row[0]] = _outside_row(row)
    return dict(ended=[found[fid] for fid in sorted(found)]) if found else {}


def _missing(case, row, triple, outside, patterns, ways):
    """The reason for one missing pattern: a value that breaks a condition, a value that is no number, or no fact."""
    limits = [limit for limit in row.get('conditions', ()) if triple[2] in (limit[0], limit[2])]
    if limits and not any(map(_is_var, triple[:2])):
        rows = case.db.execute('SELECT fact_id,object,object_kind,datatype FROM active_fact WHERE subject=? AND predicate=? '
                               'ORDER BY fact_id', triple[:2]).fetchall()
        numbers = any(limit[1] not in ('=', '<>') for limit in limits)
        unread = {fid for fid, value, kind, datatype in rows if numbers and kind == 'literal' and (
            datatype not in reasoning.NUMERIC or units.quantity(value) is None)}
        found = [dict(fact_id=fid, value=value) for fid, value, *_ in rows if fid not in unread]
        if unread and not found:
            return dict(kind='unread_value', triple=triple[:3], limit=limits, found=[
                dict(fact_id=fid, value=value, datatype=datatype) for fid, value, _, datatype in rows if fid in unread])
        if found:
            return dict(kind='condition', triple=triple[:3], found=found, limit=limits)
    return dict(kind='missing_fact', triple=triple[:3], **(dict(limit=limits) if limits else {}),
                **_ended(case, outside, _needed(patterns, triple, row.get('conditions', []), ways)))


def _one_fact_away(case, goal):
    """The OWL 2 RL rules that need one more fact: (rule ID, version, premises, missing
    triple, conditions on its variables).

    Each match of the other patterns gives one row. Rules that read an identity stay out: they would ask, for each
    entity with an equal value, if it is the same individual."""
    patterns = reasoning.patterns_of(case.db, case.rules)
    for rule_id, version, kind, *_ in case.rules:
        pattern = patterns.get((rule_id, version))
        if kind != 'owl2rl' or not pattern or len(pattern['body']) < 2 or any(t[1] == SAME for t in pattern['body']):
            continue
        bound = unify(pattern['head'], goal, {})
        if bound is None or len(pattern['head']) > 3 and pattern['head'][3] == 'literal':
            continue
        body = [reasoning.ground(triple, bound) for triple in pattern['body']]
        for index, triple in enumerate(body):
            rest = body[:index] + body[index + 1:]
            names = {term for t in rest for term in t[:3] if _is_var(term)}
            filters = [f for f in pattern.get('filters', ()) if all(not _is_var(x) or x in names for x in (f[0], f[2]))]
            sql = reasoning.compile_pattern(rest, ['x', 'x', 'x'], (), filters)
            for premises, in case.db.execute(f'SELECT premises FROM ({sql}) ORDER BY premises').fetchall():
                premises, values = json.loads(premises), {}
                for t, premise in zip(rest, premises):
                    values = unify(t, case.terms(premise)[:3], values)
                absent = reasoning.ground(triple, values)
                if absent[1] != SAME and absent[:3] != goal:
                    yield rule_id, version, premises, absent, reasoning.conditions_of(pattern, [absent], values)


def why_not(case, goal):
    """The part of answer for a goal that does not hold. ask holds the facts to establish along the shortest way."""
    goal, texts, result, outside = _goal(goal), _Texts(case), [], _outside_dates(case)
    patterns = reasoning.patterns_of(case.db, case.rules)
    rules = [(rule[0], rule[1], patterns[rule[0], rule[1]]) for rule in case.rules
             if rule[2] == 'kb' and (rule[0], rule[1]) in patterns]
    for row in reasoning._ways(case.db, rules, goal, (), {})[0]:
        pattern = patterns[row['rule_id'], row['version']]
        known = unify(pattern['head'], goal, {})
        if row['missing']:
            reasons = [_missing(case, row, triple, outside, patterns, row.get('through', {}).get(position, ()))
                       for position, triple in enumerate(row['missing'])] + _exceptions(case, pattern, row['unless'])
        else:
            # Each match of the body is blocked by an exception.
            reasons = []
            for premises in _matches(case, pattern, known):
                values = texts.values(pattern, premises)
                groups = [[reasoning.ground(triple, values) for triple in group] for group in pattern['negated']]
                reasons += [reason for reason in _exceptions(case, pattern, groups) if reason not in reasons]
        result.append(dict(texts.rule(row['rule_id'], row['version']), reasons=reasons, premises=sorted(set(row['premises'])),
                           missing=row['missing'], ask=row['ask'], **{key: row[key] for key in ('through', 'conditions') if key in row}))
    for rule_id, version, premises, absent, limits in _one_fact_away(case, goal):
        result.append(dict(texts.rule(rule_id, version), reasons=[dict(kind='missing_fact', triple=absent[:3],
                                                                       **_ended(case, outside, [(absent, limits)]))],
                           premises=sorted(set(premises)), missing=[absent], ask=[absent]))
    versions = {rule[0]: rule for rule in case.every}
    every = reasoning.patterns_of(case.db, case.every)
    for rule_id, problems in sorted(case.left_out.items()):
        rule = versions[rule_id]
        pattern = every.get((rule_id, rule[1]))
        if unify(pattern['head'], goal, {}) is not None if pattern else rule[5] in (None, goal[1]):
            result.append(dict(texts.rule(rule_id, rule[1]), reasons=[dict(kind='rule_left_out', problems=sorted(problems))],
                               premises=[], missing=[], ask=[]))
    result.sort(key=lambda row: (row['rule_id'].startswith('owl2rl:'), len(row['reasons']), row['rule_id'], str(row['ask'])))
    dated = {term for rows in outside.values() for row in rows for term in row[1:4]}
    unknown = [term for term in dict.fromkeys(goal) if term not in dated and not any(case.db.execute(sql, (term,)).fetchone() for sql in (
        'SELECT 1 FROM main.kb_entity WHERE entity_id=?', 'SELECT 1 FROM active_fact WHERE subject=?',
        'SELECT 1 FROM active_fact WHERE predicate=?', 'SELECT 1 FROM active_fact WHERE object=?'))]
    return dict(status='does_not_hold', why_not=result, unknown_terms=unknown,
                outside_dates=[_outside_row(row) for row in outside.get(goal[1], ()) if list(row[1:4]) == goal])


def _inactive_rules(case, goal):
    """The pattern rules of kind kb that can conclude the goal and that are not active at the date of the case."""
    active = {(rule[0], rule[1]) for rule in case.every}
    return [dict(rule_id=rule_id, version=version, status=status, valid_from=start, valid_until=end, passage_id=passage)
            for rule_id, version, status, start, end, passage, pattern in case.db.execute(
                """SELECT rule_id,version,status,valid_from,valid_until,passage_id,body_pattern FROM kb_inference_rule
                   WHERE kind='kb' AND body_pattern IS NOT NULL ORDER BY rule_id,version""")
            if (rule_id, version) not in active and unify(json.loads(pattern)['head'], goal, {}) is not None]


def _stored(case, goal, holds):
    """The state of the goal in the last stored run: an assertion of its date, or a fact with a trace."""
    run = reasoning.last_run(case.db)
    if run is None:
        return None
    day, interval = run['as_of'], ''
    if reasoning.has_supports(case.db) and day:
        interval = ("OR EXISTS(SELECT 1 FROM main.src_fact_passage s WHERE s.fact_id=f.fact_id AND s.status='active' AND "
                    f"{reasoning.valid_at(day, 's.')})")
    before = case.db.execute(
        f"""SELECT 1 FROM main.kb_fact f WHERE subject=? AND predicate=? AND object=? AND (origin='derived'
           OR {reasoning.valid_at(day, 'f.')} {interval}
           OR EXISTS(SELECT 1 FROM main.kb_fact_trace t WHERE t.fact_id=f.fact_id)) LIMIT 1""", goal).fetchone() is not None
    return dict(as_of=day, holds=before, agrees=before == holds)


def answer(case, goal, today=None):
    """One answer for one goal (module text). today is the date for the key ended of a question with a date, by default the
    current date. It is no date of the question."""
    goal, today = _goal(goal), today or date.today().isoformat()
    holds = bool(goal_facts(case, goal))
    part = why(case, goal) if holds else why_not(case, goal)
    facts = part.get('facts', {})
    rules = {(row['rule_id'], row['version']) for fact in facts.values() for row in fact['derivations']}
    limited = reasoning.limited_by_exceptions(case.db, case.run, facts)
    unread = [row for row in reasoning.unread_exception_dates(case.db, case.run)
              if next(rule[5] for rule in case.every if (rule[0], rule[1]) == (row['rule_id'], row['version'])) in (None, goal[1])]
    dated = case.dated_rows(set(facts) | case.below(fact['fact_id'] for row in limited for fact in row['exceptions']), rules)
    apart = [row for row in reasoning.periods_apart(case.db, case.run) if row['triple'] == goal] if case.run.apart else []
    used = set(facts).union(*(row['premises'] for row in part.get('why_not', ())))
    result = dict(dict(goal=goal, as_of=case.as_of, why=[], why_not=[], facts={}, claims=[], outside_dates=[], source_documents=0,
                       original_documents=0, search_incomplete=False, final_decision='owner'), **part,
                  dated=dated, ended=consult.ended_on(dated, today) if case.as_of is not None else [], periods_apart=apart, limited_by_exceptions=limited,
                  unread_exception_dates=unread, invalid_dates=[row for row in reasoning.invalid_dates(case.db) if row['fact_id'] in used],
                  note=consult.date_note(case.as_of, dated, apart, limited, unread), inactive_rules=_inactive_rules(case, goal),
                  stored=_stored(case, goal, holds), **reasoning.error_fields(reasoning.record_errors(
                      case.db, used - set(case.own), rules | {(row['rule_id'], row['version']) for row in part.get('why_not', ())})))
    return dict(result, sources=_publications(case.db, _passages_of(result)))


def as_text(result):
    """The answer in lines. One line replaces consecutive OWL 2 RL steps, and the JSON form keeps each step."""
    lines, seen = [f"{' '.join(result['goal'])}: {result['status']}"], set()

    def show(fid, depth, skipped):
        fact = result['facts'][fid]
        rows = fact['derivations']
        first = rows[0] if rows and fact['height'] else None
        if first and first['rule_id'].startswith('owl2rl:'):
            for premise in first['premises']:
                show(premise, depth, skipped + 1)
            return
        steps = f' ({skipped} owl2rl steps)' if skipped else ''
        source = first['rule_id'] if first else fact.get('passage_id') or ', '.join(fact.get('observations', []))
        again = ' (shown above)' if fid in seen and first else ''
        lines.append('  ' * depth + ' '.join(fact['triple']) + f'  [{source}]' + steps + again)
        if first and fid not in seen:
            seen.add(fid)
            for premise in first['premises']:
                show(premise, depth + 1, 0)

    for fid in result.get('fact_ids', ()):
        show(fid, 1, 0)
        lines += [f"  other derivation: {row['rule_id']}" for row in result['facts'][fid]['derivations'][1:]]
        for row in result['facts'][fid]['derivations']:
            if row.get('conditions'):
                state = ', different values of one condition' if row.get('conditions_state') else ''
                lines.append(f"  conditions of {row['rule_id']}: " + '; '.join(
                    f"{key} {' | '.join(map(str, values))}" for key, values in row['conditions'].items()) + state)
    for row in result['why_not']:
        lines.append(f"  {row['rule_id']}: " + '; '.join(
            reason['kind'] + ' ' + (' '.join(reason['triple']) if 'triple' in reason else json.dumps(
                reason.get('triples', reason.get('problems')), ensure_ascii=False)) for reason in row['reasons']))
        lines += [f"    outside its dates: {' '.join(old['triple'])} [{old['passage_id']}] {old['valid_from']} to {old['valid_until']}"
                  for reason in row['reasons'] for old in reason.get('ended', ())]
    lines += [f"  outside its dates: {' '.join(old['triple'])} [{old['passage_id']}] {old['valid_from']} to {old['valid_until']}"
              for old in result.get('outside_dates', ())]
    if result.get('note'):
        lines.append('  ' + result['note'])
    for row in result.get('invalid_dates', ()):
        lines.append(f"  no calendar date: {row['field']} {row['text']} of {' '.join(row['triple'])}")
    for row in result.get('ended', ()):
        name = ' '.join(row['triple']) if 'triple' in row else f"{row['rule_id']} version {row['version']}"
        lines.append(f"  ended on {row['valid_until']}: {name}")
    for row in result.get('inactive_rules', ()):
        lines.append(f"  inactive rule: {row['rule_id']} version {row['version']}, {row['status']}, {row['valid_from']} to {row['valid_until']}")
    for row in result.get('incomplete', ()):
        lines.append(f"  error in {row['record_table']} {row['record_id']}: {row['missing']}: {row['reason']}")
    for row in result['claims']:
        lines.append(f"  {row['status']}: {row['subject']} {row['property']} = " + ' | '.join(v['triple'][2] for v in row['values']))
    for passage, row in result.get('sources', {}).items():
        edition = f"edition: {row['edition']}" if 'edition' in row else None
        lines.append(f'  source {passage}: ' + ', '.join(filter(None, (
            row.get('title'), edition, row.get('section_locator'), row.get('locator')))))
    return '\n'.join(lines)


def _difference(case, trial, add, withdraw):
    texts, base = _Texts(case), case.disputes

    def rows(facts, run, terms):
        result = []
        for fid in facts:
            row = run.new.get(fid)
            rule = dict(rule_id=row[7], version=row[8], passage_id=texts.rules[row[7], row[8]][2]) if row else {}
            subject, predicate, obj, _, datatype, language = terms(fid)
            typed = {key: value for key, value in (('datatype', datatype), ('language', language)) if value}
            result.append(dict(fact_id=fid, triple=[subject, predicate, obj], **typed, **rule))
        return sorted(result, key=lambda row: (row.get('rule_id', ''), row['triple'], row['fact_id']))

    def conflicts(one, other):
        def state(row):
            return row and (row['status'], sorted(value['fact_id'] for value in row['values']))
        return [dict(subject=key[0], property=key[1], status=row['status'], values=sorted(
            (dict(fact_id=value['fact_id'], value=value['object'], passage_id=value['passage_id']) for value in row['values']),
            key=lambda value: value['fact_id'])) for key, row in sorted(one.items()) if state(row) != state(other.get(key))]

    def own(states):
        return {fid for fid, note in states.items() if note}

    before, after = case.run.known - own(case.states), trial.run.known - own(trial.states)
    new = after - before
    names = {fid: terms for terms, fid in trial.run.ids.items() if fid in new}
    return dict(gained=rows(new - add, trial.run, names.get),
                lost=rows(before - after - withdraw, case.run, case.terms),
                conflicts_gained=conflicts(trial.conflicts, base), conflicts_lost=conflicts(base, trial.conflicts))


def what_if(case, add=(), withdraw=(), full=False):
    """What a change of the facts adds and removes. add holds observations (consult.py), and withdraw holds the fact IDs of
    active assertions or observations. A conflict with another status or another claim is in both conflict lists."""
    add, withdraw = list(add), sorted(set(withdraw))
    case.disputes = case.conflicts()
    given = {tuple(row['triple']) for row in add}
    base = {fid: case.terms(fid) for fid in withdraw}
    with case.change(add, withdraw, full=full) as trial:
        ids = {fid for terms, fid in trial.run.ids.items() if terms[:3] in given and fid not in trial.run.new}
        result = _difference(case, trial, ids, set(withdraw))
    return dict(add=[row['triple'] for row in add], withdraw=[dict(fact_id=fid, triple=list(terms[:3])) for fid, terms in base.items()],
                **result, start_from_conclusions=not full, final_decision='owner')


class _Late(Exception):
    """The time limit of what_changes ended the search inside a step."""


def _breaks(case, roots, late=lambda: False):
    """The smallest sets of assertions and observations whose absence leaves no derivation of the facts roots.

    One derivation that is left must lose one of its leaves, so each set of the search grows by each leaf of one derivation.
    The sets come in ascending size, and the search ends after the first size that has a result."""
    proofs = derivations(case, roots)
    order = {fid: (fid not in case.own, fid) for fid in proofs}
    level, seen = [frozenset()], {frozenset()}
    while level:
        found, following = [], []
        for gone in level:
            if late():
                raise _Late
            height, chosen = heights(case, proofs, gone)
            root = next((root for root in roots if root in height), None)
            if root is None:
                found.append(gone)
                continue
            leaves, todo, done = set(), [root], set()
            while todo:
                fid = todo.pop()
                if fid not in done:
                    done.add(fid)
                    if height[fid]:
                        todo += chosen[fid]
                    else:
                        leaves.add(fid)
            for leaf in sorted(leaves, key=order.get):
                larger = gone | {leaf}
                if larger not in seen:
                    seen.add(larger)
                    following.append(larger)
        yield from ((dict(withdraw=sorted(gone, key=order.get)) for gone in found))
        level = [] if found else following


def _value(name, conditions):
    """A number that meets each numeric condition of one variable, or None."""
    limits = [(operator, other) if left == name else ({'<': '>', '<=': '>=', '>': '<', '>=': '<='}.get(operator, operator), left)
              for left, operator, other in conditions if name in (left, other)]
    numbers = [reasoning.number(str(limit)) for _, limit in limits]
    if not limits or None in numbers:
        return None
    trials = sorted({n + step for n in numbers for step in (-1, 0, 1)} | {(a + b) / 2 for a in numbers for b in numbers})
    for value in trials:
        text = format(value, 'f')
        if all((reasoning.number(text) == n) == (operator == '=') if operator in ('=', '<>')
               else reasoning.number_test(text, operator, n) for (operator, _), n in zip(limits, numbers)):
            return text
    return None


def _observations(triples, conditions=()):
    """The patterns as observations of a trial. A free variable becomes an invented entity or a number that meets its conditions."""
    rows = []
    for index, triple in enumerate(triples):
        kind = triple[3] if len(triple) > 3 else 'entity'
        terms, datatype = [], triple[4] if len(triple) > 4 else None
        for term in triple[:3]:
            if _is_var(term):
                value = _value(term, conditions)
                if value is not None:
                    kind, datatype = 'literal', datatype or 'xsd:decimal'
                term = value if value is not None else ANY + re.sub(r'\W', '', term)
            terms.append(term)
        rows.append(dict(id=f'change-{index + 1}', triple=terms, kind=kind, origin='assumption',
                         **(dict(datatype=datatype) if datatype else {})))
    return rows


def _ways_out(row):
    """Each set of facts that completes a row of why_not: (triples, conditions)."""
    choices = []
    for position, triple in enumerate(row['missing']):
        ways = row.get('through', {}).get(position)
        choices.append([way for one in ways for way in _ways_out(one)] if ways else [([triple], [])])
    for picked in product(*choices):
        triples = [triple for part, _ in picked for triple in part]
        yield ([triple for i, triple in enumerate(triples) if triple not in triples[:i]],
               [*row.get('conditions', []), *(limit for _, part in picked for limit in part)])


def _candidates(case, goal, roots, late):
    """The changes to try, in a fixed order: {withdraw: fact IDs, add: patterns, conditions}."""
    texts = _Texts(case)
    if roots:
        yield from _breaks(case, roots, late)
        done = []
        for fid, rows in sorted(derivations(case, roots).items()):
            for premises, rule_id, version in rows:
                pattern = texts.pattern(rule_id, version)
                for group in (pattern or {}).get('negated', ()):
                    triples = [reasoning.ground(triple, texts.values(pattern, premises)) for triple in group]
                    if triples not in done:
                        done.append(triples)
                        yield dict(add=triples)
        return
    found = why_not(case, goal)['why_not']
    for row in found:
        blocked = [reason['fact_ids'] for reason in row['reasons'] if reason['kind'] == 'exception_met']
        if any(reason['kind'] == 'rule_left_out' for reason in row['reasons']):
            continue
        # Each met exception must lose one of its facts.
        ways = [[one for fid in facts for one in _breaks(case, [fid], late)] for facts in blocked]
        asks = list(_ways_out(row))
        for picked in product(*ways):
            gone = sorted({fid for one in picked for fid in one['withdraw']})
            for triples, conditions in asks:
                if triples or gone:
                    yield dict(add=triples, withdraw=gone, conditions=conditions)


def what_changes(case, goal, after=0, seconds=None):
    """The changes that give the goal another status. Each change in the result ran through the rules (what_if).

    A goal that holds: the smallest sets of assertions and observations to withdraw, and the facts that meet an exception.
    A goal that does not hold: the facts to add for each rule and each way through the rules, and the facts of a met
    exception to withdraw. unconfirmed holds the tried changes that leave the status as it is, for example because
    another rule gives the goal.
    seconds ends the search early. search_incomplete is then true, and a call with after=next continues the search. The
    search for the sets of facts to withdraw starts again in each call: when next equals after, the call needs more seconds.
    """
    goal = _goal(goal)
    roots, start = goal_facts(case, goal), time.monotonic()
    changes, unconfirmed, following, seen, index = [], [], None, set(), -1

    def late():
        return seconds is not None and time.monotonic() - start > seconds

    candidates = _candidates(case, goal, roots, late)
    while True:
        try:
            change = next(candidates, None)
        except _Late:
            following = max(after, index + 1)
            break
        if change is None:
            break
        index += 1
        if index > after and late():
            following = index
            break
        add, withdraw = change.get('add', []), change.get('withdraw', [])
        key = json.dumps([add, withdraw])
        if key in seen:
            continue
        seen.add(key)
        if index < after:
            continue
        tried = _observations(add, change.get('conditions', ()))
        row = dict(add=[triple[:3] for triple in add], withdraw=[
            dict(fact_id=fid, triple=list(case.terms(fid)[:3]), **(dict(observations=[o['id'] for o in case.own[fid]])
                                                                if fid in case.own else {})) for fid in withdraw])
        if any(map(_is_var, (term for triple in add for term in triple[:3]))):
            row.update(tried=[item['triple'] for item in tried], conditions=change.get('conditions', []))
        with case.change(tried, withdraw) as trial:
            holds = trial.holds(goal)
        (changes if holds != bool(roots) else unconfirmed).append(
            dict(row, result='holds' if holds else 'does_not_hold', checked=True))
    return dict(goal=goal, as_of=case.as_of, status='holds' if roots else 'does_not_hold', changes=changes,
                unconfirmed=unconfirmed, search_incomplete=following is not None, next=following, final_decision='owner')

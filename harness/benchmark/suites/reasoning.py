"""Reasoning suite: the reasoner, the consultation and the claim comparison against a small independent evaluator.

The evaluator below reads the same rows and shares no code with the product. It recomputes every pass from all facts,
converts units with fractions and uses no database. Each written case also has answers that the authors derived by hand.
"""
from fractions import Fraction
import json
import random

from harness.benchmark.model import Comparison, Failure, Observation, Score, Variant, digest
from harness.benchmark.suite import CASES, Suite
from harness.benchmark.suites import _knowledge as kb

DATA = CASES / 'reasoning/cases.json'
LITERAL = dict(datatype='xsd:decimal')
TRANSITIVE = ('rdfs:subClassOf', 'rdfs:subPropertyOf')
SCALE = {'mm': ('length', Fraction(1, 1000)), 'um': ('length', Fraction(1, 10**6)), 'in': ('length', Fraction(254, 10000)),
         'GPa': ('stress', Fraction(10**9)), 'MPa': ('stress', Fraction(10**6)), 'N': ('force', Fraction(1)),
         'K': ('temperature', Fraction(1)), 'kg': ('mass', Fraction(1)), '1': ('ratio', Fraction(1))}


# ---------------------------------------------------------------- independent evaluator

def current(row, day):
    return (row.get('valid_from') or '') <= day and (row.get('valid_until') is None or row['valid_until'] > day)


def bindings(patterns, facts, bound):
    """Every assignment of the variables that meets all patterns."""
    if not patterns:
        yield bound
        return
    for fact in facts:
        found = dict(bound)
        if all((found.setdefault(term, value) if term.startswith('?') else term) == value for term, value in zip(patterns[0][:3], fact)):
            yield from bindings(patterns[1:], facts, found)


def compare(left, operator, right):
    try:
        left, right = Fraction(str(left)), Fraction(str(right))
    except ValueError:
        return False
    return {'<': left < right, '<=': left <= right, '>': left > right, '>=': left >= right}[operator]


def evaluate(facts, rules, day):
    """Every fact that follows from the valid facts and the newest valid version of each rule."""
    known = {tuple(row[:3]) for row in facts if current(row[3] if len(row) > 3 else {}, day)}
    newest = {}
    for rule in rules:
        if current(rule, day) and rule.get('version', 1) >= newest.get(rule['rule_id'], rule).get('version', 1):
            newest[rule['rule_id']] = rule
    for stratum in sorted({rule.get('stratum', 0) for rule in newest.values()} | {0}):
        size = -1
        while size != len(known):
            size, new = len(known), set()
            for s, p, o in known:
                if (p, o) == ('rdf:type', 'owl:TransitiveProperty') or p in TRANSITIVE:
                    name = s if p == 'rdf:type' else p
                    new |= {(a, name, d) for a, q, b in known if q == name for c, r, d in known if r == name and b == c}
                if p == 'rdfs:subClassOf':
                    new |= {(a, 'rdf:type', o) for a, q, b in known if q == 'rdf:type' and b == s}
                if p == 'rdfs:subPropertyOf':
                    new |= {(a, o, b) for a, q, b in known if q == s}
                if p == 'owl:inverseOf':
                    new |= {(b, o, a) for a, q, b in known if q == s} | {(b, s, a) for a, q, b in known if q == o}
            for rule in newest.values():
                if rule.get('stratum', 0) > stratum:
                    continue
                for bound in bindings(rule['body'], sorted(known), {}):
                    if all(compare(bound.get(a, a), op, bound.get(b, b)) for a, op, b in rule.get('filters', ())) and not any(
                            next(bindings(group, sorted(known), bound), None) for group in rule.get('negated', ())):
                        new.add(tuple(bound.get(term, term) for term in rule['head'][:3]))
            known |= new
    return known


def value_conflicts(known):
    """Properties with one permitted value and two different values: (subject, property, values)."""
    single = {s for s, p, o in known if (p, o) == ('rdf:type', 'owl:FunctionalProperty')}
    rows = {}
    for s, p, o in known:
        if p in single:
            rows.setdefault((s, p), {}).setdefault(Fraction(o), o)
    return sorted([s, p, *sorted(values.values())] for (s, p), values in rows.items() if len(values) > 1)


def claim_conflicts(claims):
    """Pairs of claims with one basis whose intervals do not touch."""
    def basis(row):
        return SCALE[row['unit']][0], row['quantity'], tuple(sorted(row['applicability'].items()))

    def interval(row):
        scale = SCALE[row['unit']][1]
        middle, half = Fraction(str(row['value'])) * scale, Fraction(str(row.get('uncertainty', 0))) * scale
        return middle - half, middle + half
    pairs = []
    for place, first in enumerate(claims):
        for other in claims[place + 1:]:
            (low, high), (floor, top) = interval(first), interval(other)
            if basis(first) == basis(other) and (high < floor or top < low):
                pairs.append(sorted([first['id'], other['id']]))
    return sorted(pairs)


def random_program(seed, facts=40):
    """Random facts and rules without a contradiction in the order of the exceptions."""
    source = random.Random(seed)
    things, links = [f'x:n{n}' for n in range(9)], ['x:r0', 'x:r1', 'x:r2']
    rows = sorted({(source.choice(things), source.choice(links), source.choice(things)) for _ in range(facts)})
    rules = []
    for number in range(5):
        stratum, variables = number // 3, ['?a', '?b', '?c']
        heads = ['x:d0', 'x:d1'] if stratum == 0 else ['x:e0']
        body = [['?a', source.choice(links + ['x:d0', 'x:d1']), '?b']]
        for _ in range(source.randrange(3)):
            body.append([source.choice(['?a', '?b']), source.choice(links), source.choice(variables)])
        free = sorted({term for triple in body for term in triple if term.startswith('?')})
        rule = dict(rule_id=f'x:rule-{number}', stratum=stratum, body=body, head=[source.choice(free), source.choice(heads), source.choice(free)])
        if stratum:
            absent = source.choice(['x:d0', 'x:d1'])
            rule.update(negated=[[[source.choice(free), absent, source.choice(free)]]],
                        exceptions=[dict(negated_predicate=absent, description='Invented exception.')])
        rules.append(rule)
    return dict(facts=[list(row) for row in rows], rules=rules, compare=['x:d0', 'x:d1', 'x:e0'])


# ---------------------------------------------------------------- suite

class Reasoning(Suite):
    id = 'reasoning'
    title = 'Rules, dates, exceptions, contradictions and absent premises'
    question = 'Does the product give the conclusions, conflicts and questions that follow from the stored facts and rules, and no other?'
    variants = (Variant('evaluator', 'Independent evaluator', 'Small evaluator of the suite: every pass reads all facts.', dict(engine='evaluator')),
                Variant('product', 'Product', 'Reasoner, consultation and claim comparison of the product.', dict(engine='product')))
    comparisons = (Comparison('product-against-evaluator', question, 'evaluator', 'product',
                              ['outcome.correct_answers', 'reasoning.missed', 'reasoning.unsupported', 'time.run'], ['implementation'],
                              note='The product also stores a proof and writes a database. The evaluator does not. The times show no '
                                   'advantage of a method.'),)
    metrics = (
        kb.metric('reasoning.missed', 'Missed conclusions', 'How many facts of the reference does the result lack?', 'facts', 'count',
                  'lower', 'count of reference facts that are absent'),
        kb.metric('reasoning.unsupported', 'Unsupported conclusions', 'How many facts does the result hold that do not follow?', 'facts',
                  'count', 'lower', 'count of facts that are absent from the reference'),
        kb.metric('reasoning.valid_proofs', 'Valid proofs', 'Do the premises of each stored proof meet the rule and give the conclusion?',
                  'share (0 to 1)', 'rate', 'higher', 'valid proofs / checked proofs', 'valid proofs', 'checked proofs of the rules of the case'),
        kb.metric('reasoning.missed_conflicts', 'Missed contradictions', 'How many contradictions does the result not show?', 'conflicts',
                  'count', 'lower', 'count of expected conflicts that are absent'),
        kb.metric('reasoning.false_conflicts', 'False contradictions', 'How many reported contradictions do not exist?', 'conflicts',
                  'count', 'lower', 'count of reported conflicts that are not expected'),
        kb.metric('reasoning.order_changes', 'Changes after a new order', 'Does the order of the input change the result?', 'attempts',
                  'count', 'lower', '1 when the reversed input gives another result, else 0'))
    repetitions = {'standard': 2, 'full': 3}

    def cases(self, profile):
        data = json.loads(DATA.read_text(encoding='utf-8'))
        rows, files = [], {'benchmarks/cases/reasoning/cases.json': digest(DATA.read_bytes())}

        def add(kind, item, task, expected, scoring, names, **fields):
            quick = item['id'] in ('exception', 'claims-units', 'consult-missing-premise')
            if profile == 'quick' and not quick:
                return
            rows.append(kb.case(item['id'], item['title'], 'Compare the product with the independent answer.', task,
                                dict(kind=kind, as_of=data['as_of'], **{name: item[name] for name in names}), expected, scoring,
                                item['reason'], input_files=files, profiles=kb.ALL if quick else kb.FIXED, **fields))
        for item in data['programs']:
            add('program', item, 'Derive every fact that follows on the given date and name each contradiction.',
                {name: item[name] for name in ('holds', 'absent', 'conflicts')},
                'Every fact of "holds" is present, no fact of "absent" is present, the facts of the compared predicates equal the facts of '
                'the evaluator, each proof is valid, and the conflicts are equal.', ('facts', 'rules', 'compare'))
        for item in data['consultations']:
            add('consultation', item, 'Apply the rules to the observations. Name the conclusions, the absent premises and the assumptions.',
                {name: item[name] for name in ('conclusions', 'missing', 'assumptions')},
                'The conclusions, the absent premises and the assumptions are equal. An absent premise belongs to a rule that '
                'one known fact of the case meets in part. Two calls give one result, and the database file stays '
                'unchanged.', ('facts', 'rules', 'observations'), timeout_s=120)
        for item in data['claims']:
            add('claims', item, 'Compare the claims and name each pair that contradicts.', dict(conflicts=item['conflicts']),
                'The pairs are equal, no claim disappears, and the reversed order gives the same pairs.', ('claims',),
                domain='mechanical engineering')
        for item in data['decisions']:
            add('decision', item, 'Weigh the options with the claims.', dict(choice=item['choice'], contradictions=item['contradictions']),
                'The recommended option is equal, or none when the evidence leaves the decision open. Each contradiction is listed.',
                ('question',), domain='mechanical engineering')
        if profile != 'quick':
            for seed in range(6 if profile == 'standard' else 30):
                item = dict(random_program(seed), id=f'random-{seed:02d}', title=f'Random program {seed}',
                            reason='Random rules reach combinations that an author does not write by hand.')
                add('program', item, 'Derive every fact that follows.', dict(holds=[], absent=[], conflicts=[]),
                    'The facts of the compared predicates equal the facts of the evaluator, and each proof is valid.', ('facts', 'rules', 'compare'),
                    split='held-out', task_group='random-program')
                rows[-1].profiles = kb.FIXED if seed < 6 else kb.FULL
        return rows

    def variants_of(self, case):
        product = case.input['kind'] in ('consultation', 'decision') or case.id.startswith('random-')
        return [row for row in self.variants if row.id == 'product' or not product]

    def setup(self, ctx, case, variant):
        kb.paths()
        if variant.id == 'product' and case.input['kind'] == 'consultation':
            from ontology import open_db

            path, _ = kb.build_facts(ctx.folder / 'kb', case.input['facts'], case.input['rules'])
            return path, open_db(path, 'read')
        return None

    def run(self, ctx, case, variant, state):
        spec = case.input
        if spec['kind'] == 'claims':
            if variant.id == 'evaluator':
                pairs = [claim_conflicts(rows) for rows in (spec['claims'], spec['claims'][::-1])]
                return dict(conflicts=pairs[0], reversed=pairs[1], kept=[row['id'] for row in spec['claims']])
            from harness.reporting import compare_investigation_claims

            found = [compare_investigation_claims(rows) for rows in (spec['claims'], spec['claims'][::-1])]
            pairs = [sorted(sorted(row['claim_ids']) for row in item['disposition']['conflicts']) for item in found]
            return dict(conflicts=pairs[0], reversed=pairs[1], kept=[row['id'] for row in found[0]['typed_values']])
        if spec['kind'] == 'decision':
            from harness.decisions import weigh

            result = weigh(spec['question'])
            return dict(choice=result['recommendation']['option_id'], contradictions=len(result['contradictions']),
                        owner=result['final_decision'] == 'owner')
        if spec['kind'] == 'consultation':
            import consult

            path, db = state
            before = digest(path.read_bytes())
            results = [consult.consult(db, spec['observations'], spec['as_of']) for _ in range(2)]
            return dict(conclusions=sorted(row['triple'] for row in results[0]['conclusions']),
                        missing=sorted(triple for row in results[0]['questions'] for triple in row['missing']),
                        assumptions=sorted({name for row in results[0]['conclusions'] for name in row['assumptions']}),
                        repeatable=results[0] == results[1], unchanged=before == digest(path.read_bytes()))
        if variant.id == 'evaluator':
            known = evaluate(spec['facts'], spec['rules'], spec['as_of'])
            return dict(facts=sorted(row for row in known if row[1] in spec['compare']), conflicts=value_conflicts(known), proofs=[])
        path, summary = kb.build_facts(ctx.folder / f'kb-{ctx.phase}', spec['facts'], spec['rules'])
        db = kb.readonly(path)
        valid = "(valid_from IS NULL OR valid_from<=:d) AND (valid_until IS NULL OR valid_until>:d)"
        rows = db.execute(f"SELECT fact_id,subject,predicate,object,origin FROM kb_fact WHERE origin='derived' OR ({valid})",
                          dict(d=spec['as_of'])).fetchall()
        facts = {row[0]: list(row)[1:4] for row in rows}
        proofs = [dict(rule_id=rule, version=version, conclusion=facts[fact], premises=[
            facts.get(row[0]) for row in db.execute('SELECT premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position', (fact,))])
            for fact, rule, version in db.execute("SELECT fact_id,rule_id,version FROM kb_fact_trace WHERE rule_id LIKE 'x:%' ORDER BY fact_id").fetchall()
            if fact in facts]
        conflicts = sorted([row['subject'], row['property'], *sorted(value['object'] for value in row['values'])]
                           for row in summary['value_conflicts'])
        return dict(facts=sorted(row for row in facts.values() if row[1] in spec['compare']), conflicts=conflicts, proofs=proofs)

    def score(self, ctx, case, variant, output):
        spec, expected = case.input, case.expected
        if spec['kind'] == 'decision':
            return kb.verdict([(name, output[name] == expected[name], expected[name], output[name]) for name in ('choice', 'contradictions')]
                              + [('final decision of the owner', output['owner'], True, output['owner'])])
        if spec['kind'] == 'consultation':
            return kb.verdict([(name, output[name] == sorted(expected[name]), expected[name], output[name])
                               for name in ('conclusions', 'missing', 'assumptions')]
                              + [('two equal calls', output['repeatable'], True, output['repeatable']),
                                 ('unchanged database', output['unchanged'], True, output['unchanged'])],
                              difference(output['conclusions'], expected['conclusions']))
        missed = [row for row in expected['conflicts'] if row not in output['conflicts']]
        false = [row for row in output['conflicts'] if row not in expected['conflicts']]
        rows = [Observation('reasoning.missed_conflicts', len(missed)), Observation('reasoning.false_conflicts', len(false))]
        checks = [('contradictions', not missed and not false, expected['conflicts'], output['conflicts'])]
        if spec['kind'] == 'claims':
            same, kept = output['reversed'] == output['conflicts'], sorted(output['kept']) == sorted(row['id'] for row in spec['claims'])
            return kb.verdict([*checks, ('order of the claims', same, output['conflicts'], output['reversed']),
                               ('each claim stays', kept, [row['id'] for row in spec['claims']], output['kept'])],
                              [*rows, Observation('reasoning.order_changes', int(not same))])
        facts = {tuple(row) for row in output['facts']}
        reference = {row for row in evaluate(spec['facts'], spec['rules'], spec['as_of']) if row[1] in spec['compare']}
        rules = {(rule['rule_id'], rule.get('version', 1)): rule for rule in spec['rules']}
        wrong = [proof for proof in output['proofs'] if not proves(rules.get((proof['rule_id'], proof['version'])), proof)]
        checks += [(f'follows: {" ".join(row)}', tuple(row) in facts, True, False) for row in expected['holds']]
        checks += [(f'does not follow: {" ".join(row)}', tuple(row) not in facts, False, True) for row in expected['absent']]
        checks += [('equal to the evaluator', facts == reference, sorted(reference - facts), sorted(facts - reference))]
        if variant.id == 'product':
            checks.append(('proofs', not wrong, [], wrong))
            rows.append(kb.rate('reasoning.valid_proofs', len(output['proofs']) - len(wrong), len(output['proofs'])))
        return kb.verdict(checks, [*rows, *difference(facts, reference)])


def difference(found, reference):
    found, reference = {tuple(row) for row in found}, {tuple(row) for row in reference}
    return [Observation('reasoning.missed', len(reference - found)), Observation('reasoning.unsupported', len(found - reference))]


def proves(rule, proof):
    """True when the premises meet the body of the rule in some order and give the conclusion."""
    if rule is None or None in proof['premises']:
        return False
    return any([bound.get(term, term) for term in rule['head'][:3]] == proof['conclusion'] and all(
        compare(bound.get(a, a), op, bound.get(b, b)) for a, op, b in rule.get('filters', ()))
        for bound in bindings(rule['body'], [tuple(row) for row in proof['premises']], {}))


SUITES = [Reasoning()]

"""Score the reasoning, decision and diagnosis functions on invented cases with a known answer.

Each case is one function that returns true when the framework gives the expected behavior. An exception or an absent
function counts as a failed case. The groups are contradiction, decision, diagnosis, record, inference and control. A control
case holds a behavior that every change must keep. No case reads a shipped knowledge base or calls a language model.

    python -B benchmarks/reasoning_cases.py [--json FILE] [--compare FILE]

--compare prints each case that changed against an earlier result. Exit status 1 means that a case passed in the
earlier result and fails now.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for folder in ('', 'kb', 'tests'):
    sys.path.insert(0, str(ROOT / folder))

CASES = []


def case(group):
    def add(function):
        CASES.append((group, function.__name__, (function.__doc__ or '').strip(), function))
        return function
    return add


# Invented rows.
def claim(ident, value, unit='mm', source=None, **fields):
    return dict(id=ident, value=value, unit=unit, quantity='clearance',
                applicability=dict(scope='bearing', conditions='20 C'), impact='fit choice',
                source=dict(kb='case', kind='passage', id=source or ident, revision=1, locator='p. 1'), **fields)


def compared(*claims):
    from harness.reporting import compare_investigation_claims
    return compare_investigation_claims(list(claims))


def delivered(claims, disposition=None, **fields):
    from harness.decisions import produce_characteristic_delivery
    row = dict(id='c', subject='clearance', function='run', scope='bearing', scope_role='target', verdict='FAIL',
               evidence_status='complete', action='choose', identity='b1', conditions='20 C',
               **dict(dict(claim_ids=[c['id'] for c in claims]), **fields))
    return produce_characteristic_delivery(
        dict(claims=claims, disposition=disposition or {}), dict(characteristics=[row]))[0]


def weigh(protocols=None, **question):
    from harness.decisions import weigh as function
    return function(question, protocols=protocols)


def says(option, criterion, value, side='for', ident=None, **fields):
    return dict(id=ident or f'{option}-{criterion}-{value}', option_id=option, criterion_id=criterion, side=side,
                value=value, evidence_id=fields.pop('evidence_id', f'e-{option}-{criterion}'),
                text=f'{option} has {criterion} {value}', **fields)


def goal(ident, direction='higher', **fields):
    return dict(id=ident, kind='goal', direction=direction, **fields)


def options(*names):
    return [dict(id=name, statement=f'Use {name}') for name in names]


def planned(criteria, costs=(10, 9.99), change=None):
    from harness.planning import plan
    from test_planning import case as request, route, stage
    result = 'Order intake design'
    pins = ('e-queue', 'e-direct')
    routes = [route(name, 'concept_comparison', result, [stage(name[0], text, result, observations=[pin])])
              for name, text, pin in zip(('queue', 'direct'), ('Durable queue', 'Direct call'), pins)]
    for row, amount, pin in zip(routes, costs, pins):
        row['cost'] = dict(amount=amount, unit='day', basis='same team', source=pin)
    data = request(routes, outcome=result, criteria=criteria,
                   evidence=[dict(id=pin, revision=1, applicable=True) for pin in pins])
    if change:
        change(data)
    return plan(data)


class Base:
    """A temporary knowledge base with invented facts, after one run of the reasoner.

    A fact is subject, predicate, object, and optionally datatype (a literal), annotations and end date."""

    def __init__(self, triples, rules=(), run=True):
        import build
        import ontology
        import reasoning
        from test_reasoner import PASSAGE, load, new_kb
        self.folder = tempfile.TemporaryDirectory()
        self.path = new_kb(self.folder.name)
        rows = []
        for s, p, o, *kind in triples:
            datatype, annotations, valid_until = (*kind, None, None, None)[:3]
            row = dict(triple=[s, p, o], object_kind='literal' if datatype else 'entity', passage_id=PASSAGE)
            row.update({key: value for key, value in dict(
                datatype=datatype, annotations=annotations, valid_until=valid_until).items() if value})
            rows.append(row)
        load(self.path, dict(facts=rows, rules=[dict(dict(
            kind='kb', stratum=0, priority=50, passage_id=PASSAGE, version=1, condition='Invented condition.',
            action='Invented action.'), **rule) for rule in rules]))
        self.summary = build.run_step('reason', self.path, None, self.folder.name, None) if run else None
        self.db = ontology.open_db(self.path, 'read')
        self.reasoning = reasoning

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.db.close()
        self.folder.cleanup()

    def has(self, s, p, o):
        return bool(self.db.execute('SELECT 1 FROM kb_fact WHERE subject=? AND predicate=? AND object=?',
                                    (s, p, o)).fetchone())


DECIMAL = 'xsd:decimal'
MATERIAL = [('x:part', 'x:material', 'x:steel'), ('x:part', 'x:material', 'x:bronze'),
            ('x:steel', 'x:density', '7850', DECIMAL), ('x:bronze', 'x:density', '8800', DECIMAL)]


@case('contradiction')
def delivery_shows_both_values():
    """Two sources disagree on one value. The delivery holds both values and both sources."""
    rows = [claim('maker', 0.05), claim('handbook', 0.08)]
    text = json.dumps(delivered(rows, compared(*rows)['disposition']))
    return all(word in text for word in ('0.05', '0.08', 'maker', 'handbook'))


@case('contradiction')
def delivery_marks_the_conflict():
    """A contradiction is a conflict for the owner and not an absent observation."""
    rows = [claim('maker', 0.05), claim('handbook', 0.08)]
    record = delivered(rows, compared(*rows)['disposition'])
    return bool(record.get('conflict')) and 'Recover the observation' not in record['action']


@case('contradiction')
def equal_values_in_two_units():
    """0.05 mm and 50 um agree."""
    return compared(claim('a', 0.05), claim('b', 50, unit='um'))['disposition']['status'] == 'PASS'


@case('contradiction')
def different_values_in_two_units():
    """0.05 mm and 80 um disagree."""
    return compared(claim('a', 0.05), claim('b', 80, unit='um'))['disposition']['status'] == 'CONFLICT'


@case('contradiction')
def number_representation_is_no_conflict():
    """0.1 + 0.2 and 0.3 agree."""
    return compared(claim('a', 0.1 + 0.2), claim('b', 0.3))['disposition']['status'] == 'PASS'


@case('contradiction')
def uncertainty_explains_the_difference():
    """100 +/- 1 and 100.4 +/- 1 agree."""
    return compared(claim('a', 100, uncertainty=1), claim('b', 100.4, uncertainty=1))['disposition']['status'] == 'PASS'


@case('contradiction')
def uncertainty_does_not_hide_a_difference():
    """100 +/- 1 and 88 +/- 1 disagree."""
    return compared(claim('a', 100, uncertainty=1), claim('b', 88, uncertainty=1))['disposition']['status'] == 'CONFLICT'


MATERIAL_DECLARED = MATERIAL + [('x:material', 'rdf:type', 'owl:FunctionalProperty')]
RESTRICTION = [('x:one', 'owl:onProperty', 'x:material'), ('x:part', 'rdf:type', 'x:one')]
ONE = ('1', 'xsd:nonNegativeInteger')
SAME = 'owl:sameAs'


def no_copy(kb):
    """No density moves between the two materials and no identity exists."""
    return not (kb.has('x:steel', 'x:density', '8800') or kb.has('x:bronze', 'x:density', '7850')
                or kb.has('x:steel', SAME, 'x:bronze') or kb.has('x:bronze', SAME, 'x:steel'))


def objects(kb):
    return [sorted(v['object'] for v in row['values']) for row in kb.summary['value_conflicts']]


BOTH = [['x:bronze', 'x:steel']]


@case('contradiction')
def two_materials_stay_two_materials():
    """A part with steel and bronze gives one conflict with both claims and their passages. No density is copied."""
    with Base(MATERIAL_DECLARED) as kb:
        rows = kb.summary['value_conflicts']
        return no_copy(kb) and objects(kb) == BOTH and all(v['passage_id'] for v in rows[0]['values'])


@case('contradiction')
def at_most_one_value_restriction():
    """A class that allows one material gives the same result as a functional property."""
    with Base(MATERIAL + RESTRICTION + [('x:one', 'owl:maxCardinality', *ONE)]) as kb:
        return no_copy(kb) and objects(kb) == BOTH


@case('contradiction')
def at_most_one_value_of_a_class():
    """One value of the class Metal is allowed. Steel and bronze disagree. The coating paint is no metal."""
    rows = [(m, 'rdf:type', 'x:Metal') for m in ('x:steel', 'x:bronze')] + [('x:part', 'x:material', 'x:paint')]
    with Base(MATERIAL + RESTRICTION + rows + [('x:one', 'owl:maxQualifiedCardinality', *ONE),
                                               ('x:one', 'owl:onClass', 'x:Metal')]) as kb:
        return no_copy(kb) and objects(kb) == BOTH


@case('contradiction')
def two_numbers_for_one_property():
    """A functional property with 0.05 and 0.08 gives a conflict with both values."""
    with Base([('x:clearance', 'rdf:type', 'owl:FunctionalProperty'), ('x:b', 'x:clearance', '0.05', DECIMAL),
               ('x:b', 'x:clearance', '0.08', DECIMAL)]) as kb:
        return objects(kb) == [['0.05', '0.08']]


@case('contradiction')
def three_values_are_one_conflict():
    """Three materials of one part give one conflict with three claims."""
    with Base(MATERIAL_DECLARED + [('x:part', 'x:material', 'x:brass')]) as kb:
        return objects(kb) == [['x:brass', 'x:bronze', 'x:steel']]


@case('contradiction')
def two_conflicts_of_one_part_stay_apart():
    """A part with two materials and two clearances gives two conflicts."""
    with Base(MATERIAL_DECLARED + [
            ('x:clearance', 'rdf:type', 'owl:FunctionalProperty'), ('x:part', 'x:clearance', '1', DECIMAL),
            ('x:part', 'x:clearance', '2', DECIMAL)]) as kb:
        return sorted(row['property'] for row in kb.summary['value_conflicts']) == ['x:clearance', 'x:material']


@case('contradiction')
def value_from_a_subproperty_counts():
    """shaftMaterial is a kind of material. Its value disagrees with the direct value."""
    with Base([('x:material', 'rdf:type', 'owl:FunctionalProperty'), ('x:shaftMaterial', 'rdfs:subPropertyOf', 'x:material'),
               ('x:part', 'x:material', 'x:steel'), ('x:part', 'x:shaftMaterial', 'x:bronze')]) as kb:
        return objects(kb) == BOTH


@case('contradiction')
def stated_difference_is_a_certain_conflict():
    """Without a statement on the identity the status is unresolved. With owl:differentFrom it is conflict."""
    with Base(MATERIAL_DECLARED) as a, Base(MATERIAL_DECLARED + [('x:steel', 'owl:differentFrom', 'x:bronze')]) as b:
        return [kb.summary['value_conflicts'][0]['status'] for kb in (a, b)] == ['unresolved', 'conflict']


@case('contradiction')
def shared_serial_number_is_a_question():
    """Two pumps share an inverse functional serial number. The result is a possible identity and no merge."""
    with Base([('x:serial', 'rdf:type', 'owl:InverseFunctionalProperty'), ('x:p1', 'x:serial', 'x:n7'),
               ('x:p2', 'x:serial', 'x:n7'), ('x:p1', 'x:flow', '5', DECIMAL)]) as kb:
        return (not kb.has('x:p2', 'x:flow', '5') and kb.has('x:p1', 'kb:possibleSameAs', 'x:p2')
                and kb.summary['possible_identities'] == 1)


@case('contradiction')
def shared_serial_number_of_two_different_pumps():
    """The two pumps are stated to be different. The shared serial number is a violation."""
    with Base([('x:serial', 'rdf:type', 'owl:InverseFunctionalProperty'), ('x:p1', 'x:serial', 'x:n7'),
               ('x:p2', 'x:serial', 'x:n7'), ('x:p1', 'owl:differentFrom', 'x:p2')]) as kb:
        return kb.summary['inconsistencies'] == 1 and not kb.has('x:p1', SAME, 'x:p2')


RUST = dict(rule_id='x:rust', body=[['?x', 'x:material', 'x:steel']], head=['?x', 'x:needs', 'x:Paint'])
WEAR = dict(rule_id='x:wear', body=[['?x', 'x:material', 'x:bronze']], head=['?x', 'x:needs', 'x:Oil'])
METAL = [dict(rule_id=f'x:metal-{m}', body=[['?x', 'x:material', f'x:{m}']], head=['?x', 'x:is', 'x:Metallic'])
         for m in ('steel', 'bronze')]


@case('contradiction')
def conclusion_shows_its_contested_premise():
    """The part needs paint because it is steel. The proof of this conclusion names the conflict."""
    with Base(MATERIAL_DECLARED, [RUST]) as kb:
        fact = kb.db.execute("SELECT fact_id FROM kb_fact WHERE object='x:Paint'").fetchone()[0]
        return kb.reasoning.explain(kb.db, fact)['conflict_count'] == 1


@case('contradiction')
def unrelated_conclusion_is_not_contested():
    """The type of the part does not use the material. Its proof names no conflict."""
    with Base(MATERIAL_DECLARED + [('x:part', 'rdf:type', 'x:Pump'), ('x:Pump', 'rdfs:subClassOf', 'x:Machine')]) as kb:
        fact = kb.db.execute("SELECT fact_id FROM kb_fact WHERE subject='x:part' AND object='x:Machine'").fetchone()[0]
        return len(kb.summary['value_conflicts']) == 1 and kb.reasoning.explain(kb.db, fact)['conflict_count'] == 0


@case('contradiction')
def each_choice_shows_its_consequences():
    """Steel needs paint and bronze needs oil. Metallic holds with each choice. The owner decides."""
    with Base(MATERIAL_DECLARED, [RUST, WEAR, *METAL]) as kb:
        result = kb.reasoning.compare_choices(kb.db, kb.summary['value_conflicts'][0]['violation_fact_id'])
        only = {row['object']: row['only_here'] for row in result['choices']}
        return (only == {'x:steel': [['x:part', 'x:needs', 'x:Paint']], 'x:bronze': [['x:part', 'x:needs', 'x:Oil']]}
                and result['holds_in_every_choice'] >= 1 and result['decision'] == 'owner')


@case('contradiction')
def two_declared_conditions_are_no_conflict():
    """The part is steel in revision A and bronze in revision B. Each claim keeps its condition."""
    rows = [(*MATERIAL[0], None, dict(applicability=dict(revision='A'))),
            (*MATERIAL[1], None, dict(applicability=dict(revision='B'))), *MATERIAL_DECLARED[2:]]
    with Base(rows) as kb:
        return no_copy(kb) and objects(kb) == []


@case('contradiction')
def narrower_value_agrees():
    """Stainless steel is a steel. The two claims agree, and the engine creates no identity."""
    with Base([('x:material', 'rdf:type', 'owl:FunctionalProperty'), ('x:part', 'x:material', 'x:steel'),
               ('x:part', 'x:material', 'x:stainless'), ('x:stainless', 'rdfs:subClassOf', 'x:steel')]) as kb:
        return objects(kb) == [] and not kb.has('x:steel', SAME, 'x:stainless')


@case('control')
def stated_synonym_still_merges():
    """Steel and Stahl are stated to be the same. Facts move between the names and no conflict exists."""
    with Base([('x:material', 'rdf:type', 'owl:FunctionalProperty'), ('x:part', 'x:material', 'x:steel'),
               ('x:part', 'x:material', 'x:stahl'), ('x:steel', SAME, 'x:stahl'), MATERIAL[2]]) as kb:
        return kb.has('x:stahl', 'x:density', '7850') and kb.summary.get('value_conflicts', []) == []


@case('control')
def wrong_stated_identity_is_reported():
    """A source states that steel is bronze and another source states that they differ. A violation exists."""
    with Base(MATERIAL + [('x:steel', SAME, 'x:bronze'), ('x:steel', 'owl:differentFrom', 'x:bronze')]) as kb:
        return kb.summary['inconsistencies'] >= 1


@case('control')
def expired_value_is_no_conflict():
    """The part was bronze until 2020. Steel is the one current value."""
    rows = [MATERIAL[0], (*MATERIAL[1], None, None, '2020-01-01'), *MATERIAL_DECLARED[2:]]
    with Base(rows) as kb:
        return no_copy(kb) and kb.summary.get('value_conflicts', []) == []


@case('control')
def property_with_many_values_is_no_conflict():
    """No declaration limits the property to one value. A pump with two materials is correct."""
    with Base(MATERIAL) as kb:
        return no_copy(kb) and kb.summary.get('value_conflicts', []) == []


@case('control')
def equal_numbers_are_no_value_conflict():
    """10 and 10.0 of one functional property agree."""
    with Base([('x:size', 'rdf:type', 'owl:FunctionalProperty'), ('x:b', 'x:size', '10', DECIMAL),
               ('x:b', 'x:size', '10.0', DECIMAL)]) as kb:
        return kb.summary.get('value_conflicts', []) == []


@case('decision')
def dominant_option_is_recommended():
    """One option is better on each criterion. The result names it, its reasons and the owner."""
    result = weigh(options=options('queue', 'direct'), criteria=[goal('durability'), goal('latency', 'lower')],
                   claims=[says('queue', 'durability', 9), says('queue', 'latency', 10),
                           says('direct', 'durability', 3), says('direct', 'latency', 40)])
    row = result['recommendation']
    return row['option_id'] == 'queue' and bool(row['for']) and bool(row['reason']) and result['final_decision'] == 'owner'


@case('decision')
def trade_off_stays_open():
    """Each option is better on one criterion and no weight exists. Both options stay open."""
    result = weigh(options=options('queue', 'direct'), criteria=[goal('durability'), goal('latency', 'lower')],
                   claims=[says('queue', 'durability', 9), says('queue', 'latency', 40),
                           says('direct', 'durability', 3), says('direct', 'latency', 10)])
    return result['recommendation']['option_id'] is None and set(result['close_options']) == {'queue', 'direct'}


@case('decision')
def weights_settle_a_trade_off():
    """A weight range that favors durability gives the durable option and keeps the counter reason."""
    result = weigh(options=options('queue', 'direct'),
                   criteria=[goal('durability', weight=[0.8, 0.9]), goal('latency', 'lower', weight=[0.1, 0.2])],
                   claims=[says('queue', 'durability', 9), says('queue', 'latency', 20),
                           says('direct', 'durability', 3), says('direct', 'latency', 10)])
    row = result['recommendation']
    return row['option_id'] == 'queue' and any('latency' in json.dumps(x) for x in row['against'])


@case('decision')
def constraint_excludes_with_a_reason():
    """An option that violates a constraint stays visible with the claim that excludes it."""
    result = weigh(options=options('queue', 'direct'), criteria=[dict(id='no loss', kind='constraint'), goal('latency', 'lower')],
                   claims=[says('direct', 'no loss', None, side='against', ident='loses'), says('direct', 'latency', 1),
                           says('queue', 'latency', 30)])
    return (result['recommendation']['option_id'] == 'queue'
            and result['excluded'] == [dict(option_id='direct', excluded_by=['loses'])])


@case('decision')
def contested_constraint_excludes_nothing():
    """Two sources attack each other on a constraint. The option stays open and the conflict is listed."""
    result = weigh(options=options('queue', 'direct'), criteria=[dict(id='no loss', kind='constraint')],
                   claims=[says('direct', 'no loss', None, side='against', ident='a', attacks=['b']),
                           says('direct', 'no loss', None, side='for', ident='b', attacks=['a'])])
    return not result['excluded'] and set(result['undecided_claims']) == {'a', 'b'}


@case('decision')
def defeated_claim_stays_visible():
    """The owner confirms that an edition is superseded. The old claim stays in the result with the claim that defeats it."""
    result = weigh(options=options('x', 'y'), criteria=[goal('strength')],
                   claims=[says('x', 'strength', 1, ident='old'), says('x', 'strength', 9, ident='new', attacks=['old'], confirmed_by='owner'),
                           says('y', 'strength', 5)])
    return (result['recommendation']['option_id'] == 'x'
            and result['defeated_claims'] == [dict(claim_id='old', defeated_by=['new'])])


@case('decision')
def two_values_for_one_option_widen_the_range():
    """Sources give strength 2 and 9 for x. The result does not rank x above y with strength 5."""
    result = weigh(options=options('x', 'y'), criteria=[goal('strength')],
                   claims=[says('x', 'strength', 2), says('x', 'strength', 9), says('y', 'strength', 5)])
    return result['recommendation']['option_id'] is None and len(result['contradictions']) == 1


CLASH = dict(options=options('a', 'b'), criteria=[goal('latency', 'lower')],
             claims=[says('a', 'latency', 8, ident='low'), says('a', 'latency', 35, ident='high'), says('b', 'latency', 20)])


@case('decision')
def proposed_attack_removes_no_evidence():
    """A claim attacks another value and the owner did not confirm it. The conflict stays open."""
    claims = [dict(CLASH['claims'][0]), dict(CLASH['claims'][1], attacks=['low']), CLASH['claims'][2]]
    result = weigh(**dict(CLASH, claims=claims))
    return (result['recommendation']['option_id'] is None and len(result['contradictions']) == 1
            and result['defeated_claims'] == [])


@case('decision')
def each_side_of_a_contradiction_shows_its_effect():
    """With 8 ms option a leads and with 35 ms option b leads. The result shows both effects."""
    row, = weigh(**CLASH)['conflict_effect']
    return row['changes_recommendation'] and {s['value']: s['option_id'] for s in row['sides']} == {8: 'a', 35: 'b'}


@case('decision')
def small_loss_is_no_dominance():
    """Option a has 100 and 96, option b has 50 and 100. No weight exists. Both stay open."""
    result = weigh(options=options('a', 'b'), criteria=[goal('x'), goal('y')], claims=[
        says('a', 'x', 100), says('a', 'y', 96), says('b', 'x', 50), says('b', 'y', 100)])
    return result['recommendation']['option_id'] is None


@case('decision')
def proposed_weight_is_marked():
    """A weight without the owner as author settles the trade-off. The result shows the open state without it."""
    def result(author):
        return weigh(options=options('a', 'b'), criteria=[goal('x', weight=[0.9, 0.9], set_by=author), goal('y', weight=[0.1, 0.1], set_by=author)],
                     claims=[says('a', 'x', 9), says('a', 'y', 5), says('b', 'x', 3), says('b', 'y', 9)])
    proposed, owned = result('assistant'), result('owner')
    return (proposed['without_proposals']['option_id'] is None and 'owner did not set' in proposed['recommendation']['reason']
            and 'without_proposals' not in owned and owned['recommendation']['option_id'] == 'a')


@case('decision')
def disputed_constraint_gives_no_recommendation():
    """The best option has a disputed constraint. The result asks for a decision on the claims."""
    result = weigh(options=options('a', 'b'), criteria=[dict(id='safe', kind='constraint'), goal('x')], claims=[
        says('a', 'x', 9), says('b', 'x', 3), says('a', 'safe', None, side='against', ident='bad'),
        says('a', 'safe', None, ident='good')])
    return result['recommendation']['option_id'] is None and 'bad' in result['recommendation']['reason']


@case('decision')
def difference_inside_the_uncertainty_is_listed():
    """100 +/- 1 and 101.8 +/- 1 agree. The report still lists both values."""
    result = compared(claim('a', 100, uncertainty=1), claim('b', 101.8, uncertainty=1))['disposition']
    return result['status'] == 'PASS' and result['differences'][0]['values'] == [100, 101.8]


@case('decision')
def unknown_value_is_named():
    """An option without evidence on a criterion is no loser. The result names the absent evidence."""
    result = weigh(options=options('x', 'y'), criteria=[goal('strength')], claims=[says('x', 'strength', 9)])
    return (result['recommendation']['option_id'] is None
            and dict(option_id='y', criterion_id='strength') in result['unknown'])


@case('decision')
def small_cost_difference_does_not_decide():
    """Durability comes before cost and costs differ by 0.1 percent. The plan gives no cost recommendation."""
    return planned(['durability', 'lower_cost'])['recommendation']['route_id'] is None


@case('decision')
def open_criterion_is_named_in_the_plan():
    """The plan names the criterion that lacks evidence."""
    return 'durability' in planned(['durability', 'lower_cost'])['recommendation']['reason']


@case('decision')
def last_route_names_the_blocked_route():
    """One route remains because the other lost its evidence. The reason names the blocked route."""
    def change(data):
        data['evidence'][0]['applicable'] = False
    row = planned([], change=change)['recommendation']
    return row['route_id'] == 'direct' and 'queue' in row['reason']


@case('decision')
def duplicate_route_leaves_an_entry():
    """A route with equal stages is reported with its twin."""
    def change(data):
        data['routes'].append(dict(json.loads(json.dumps(data['routes'][0])), id='twin', rationale='Another reason'))
    return any(row['id'] == 'twin' and 'queue' in row['prerequisite'] for row in planned([], change=change)['unavailable'])


@case('control')
def cost_alone_still_decides():
    """Lower cost is the one criterion and the difference is large."""
    return planned(['lower_cost'], costs=(10, 2))['recommendation']['route_id'] == 'direct'


CAUSES = [dict(name='leak', feasible=True, reason='handles rise', claim_ids=['a']),
          dict(name='lock', reason='not examined yet')]


@case('diagnosis')
def unexamined_cause_stays_open():
    """A cause without an examination is open and not excluded."""
    record = delivered([claim('a', 1)], question_type="cause", alternatives=CAUSES)
    return ('lock' not in json.dumps(record.get('excluded_alternatives', []))
            and 'lock' in json.dumps(record.get('open_alternatives', [])))


@case('diagnosis')
def no_early_closure():
    """The examined cause gets no recommendation while another cause is open."""
    return not delivered([claim('a', 1)], question_type="cause", alternatives=CAUSES).get('recommendation')


@case('control')
def sole_examined_cause_is_recommended():
    """An observation excludes the other cause. The remaining supported cause is recommended. A stated exclusion alone keeps it open."""
    rows = [CAUSES[0], dict(name='heap', feasible=False, reason='heap is constant')]
    unsupported = delivered([claim('a', 1)], question_type="cause", alternatives=rows)
    rows[0] = dict(rows[0], claim_ids=['a', 'method'], method_claim_id='method')
    method = claim('method', 'Inspect the handle lifetime.', unit='text', use='method_only')
    stated = delivered([claim('a', 1), method], question_type="cause", alternatives=rows)
    rows[1] = dict(rows[1], claim_ids=['heap'], constraint_claim_ids=['heap'], constraint_checks=dict(heap=5),
                   constraint_rationale='A heap cause needs a growth of 5.')
    supported = delivered([claim('a', 1), method, claim('heap', 0)], claim_ids=['a'], question_type="cause", alternatives=rows)
    return (not unsupported.get('recommendation') and not stated.get('recommendation')
            and 'heap' in json.dumps(stated.get('open_alternatives', []))
            and supported['recommendation']['alternative'] == 'leak'
            and supported['excluded_alternatives'][0]['name'] == 'heap')


TESTS = [dict(id='restart', predictions=dict(leak='recovers', lock='recovers'), cost=1),
         dict(id='count handles', predictions=dict(leak='rise', lock='flat'), cost=2)]


@case('diagnosis')
def discriminating_test_comes_first():
    """A test with equal predictions for each cause separates nothing. The other test comes first."""
    from harness.decisions import next_test
    result = next_test(dict(options=options('leak', 'lock'), tests=TESTS))
    return result['test_id'] == 'count handles' and ['leak', 'lock'] in result['separates']


@case('diagnosis')
def useless_tests_are_refused():
    """No test separates the causes. The result names no test."""
    from harness.decisions import next_test
    return next_test(dict(options=options('leak', 'lock'), tests=TESTS[:1]))['test_id'] is None


def reviewed(finding, **predictions):
    """Weigh the two causes with one reading of a reviewed experiment protocol (docs/experiment-protocols.md)."""
    pin = dict(id='handles', revision=1, digest='0' * 64)
    record = dict(protocol=dict(id='handles', revision=1, question_id='q1', test_id='count handles', predictions=predictions),
                  protocol_digest=pin['digest'], stop=None, review=dict(result=finding),
                  observations=[dict(status='ADMITTED', finding=finding)])
    return weigh(id='q1', question_type='cause', options=options('leak', 'lock'), protocols={'count handles': record},
                 tests=[dict(id='count handles', predictions=predictions, protocol=pin)])


@case('diagnosis')
def observation_excludes_a_cause():
    """A reviewed reading contradicts the prediction of one cause. That cause is excluded with the test as reason."""
    result = reviewed('FAIL', leak='FAIL', lock='PASS')
    return (result['excluded'] == [dict(option_id='lock', excluded_by=['count handles'])]
            and 'other' in result['close_options'])


@case('diagnosis')
def supplied_observation_excludes_no_cause():
    """A supplied observation belongs to no reviewed protocol. Each cause stays open, and the result names the observation."""
    result = weigh(question_type='cause', options=options('leak', 'lock'), tests=TESTS,
                   observations=[dict(test_id='count handles', result='rise', origin='log', evidence_id='log')])
    return (result['excluded'] == [] and {'leak', 'lock', 'other'} == set(result['close_options'])
            and [row['evidence_id'] for row in result['observation_gaps']] == ['log'])


@case('diagnosis')
def assumption_excludes_no_cause():
    """An assumed test result is no observation. Both causes stay open and the test stays available."""
    from harness.decisions import next_test
    question = dict(question_type='cause', options=options('leak', 'lock'), tests=TESTS, observations=[
        dict(test_id='count handles', result='rise', evidence_id='note', origin='assumption')])
    result = weigh(**question)
    return (result['excluded'] == [] and result['assumed_observations'] == ['count handles']
            and next_test(question)['test_id'] == 'count handles')


@case('diagnosis')
def opinion_excludes_no_cause():
    """A claim against a cause is a reason against it. Only an observation excludes a cause."""
    result = weigh(question_type='cause', options=options('leak', 'lock'), criteria=[dict(id='fits', kind='constraint')],
                   claims=[says('leak', 'fits', None, side='against')])
    return result['excluded'] == []


@case('diagnosis')
def all_causes_excluded_leaves_other():
    """A reviewed reading contradicts each named cause. The cause is unknown and no cause is recommended."""
    result = reviewed('FAIL', leak='PASS', lock='PASS')
    return result['close_options'] == ['other'] and result['recommendation']['option_id'] is None


QUESTION = dict(id='q1', object='intake', options=options('queue', 'direct'), criteria=[goal('durability')],
                claims=[says('queue', 'durability', 9), says('direct', 'durability', 3)])
LIMIT = dict(quantity='latency', value=20, unit='ms', direction='at_most')


class Journal:
    """A temporary project journal. The confirmation in the terminal belongs to the command and not to this function."""

    def __enter__(self):
        from unittest.mock import patch
        from harness import operations
        from harness.state import Store
        self.folder = tempfile.TemporaryDirectory()
        root = Path(self.folder.name).resolve()
        self.environment = patch.dict('os.environ', XDG_STATE_HOME=str(root / 'state'))
        self.environment.start()
        self.project = root / 'project'
        (self.project / '.engineering-skills').mkdir(parents=True)
        self.operations, self.store = operations, lambda session=None: Store(self.project, session)
        self.count = 0
        return self

    def __exit__(self, *_):
        self.environment.stop()
        self.folder.cleanup()

    def record(self, action, **fields):
        self.count += 1
        event = dict(event_id=f'e{self.count}', action=action, **fields)
        return self.operations.record_conflict_decision(self.store(), event)

    def choose(self, option='queue', **fields):
        fields = dict(dict(question=QUESTION, reasons=['No order is lost.'], expected_outcome=LIMIT), **fields)
        return self.record('select_option', option_id=option, **fields)

    def observe(self, value, unit='ms', decision='e1', **fields):
        return self.record('outcome', decision_event_id=decision, evidence_id='load test',
                           observed=dict(quantity='latency', value=value, unit=unit, **fields))['result']

    def recalled(self, item='intake', session='later'):
        store = self.store(session)
        rows = self.operations.recall_projection(store, store.snapshot(), dict(object=item))['references']
        return [row for row in rows if row['reference']['kind'] == 'option-decision']


def refused(function, *arguments, **fields):
    try:
        function(*arguments, **fields)
    except ValueError:
        return True
    return False


@case('record')
def choice_without_a_reason_is_refused():
    """A choice needs a reason of the owner."""
    with Journal() as journal:
        return refused(journal.choose, reasons=[]) and not refused(journal.choose)


@case('record')
def choice_keeps_the_rejected_option():
    """The journal holds the rejected option, its claims and the reason."""
    with Journal() as journal:
        event = journal.choose(rejected=dict(direct='It loses orders at a restart.'))
        return (event['result']['rejected'][0]['option_id'] == 'direct'
                and 'It loses orders' in json.dumps(event) and 'direct-durability-3' in json.dumps(event))


@case('record')
def choice_against_the_recommendation_is_visible():
    """The owner can choose the other option. The record states the difference."""
    with Journal() as journal:
        event = journal.choose('direct')
        return (event['result']['agrees_with_recommendation'] is False
                and event['result']['weighing']['recommendation']['option_id'] == 'queue')


@case('record')
def second_choice_names_the_first():
    """A new choice for one question names the current choice. A stale choice is refused."""
    with Journal() as journal:
        journal.choose()
        return refused(journal.choose, 'direct') and not refused(journal.choose, 'direct', previous_decision_id='e1')


@case('record')
def contrary_outcome_reopens_the_choice():
    """20 ms was the limit and 0.05 s is observed. The next session sees the choice as reopened."""
    with Journal() as journal:
        journal.choose()
        result = journal.observe(0.05, 's')
        return result['result'] == 'not_met' and [r['status'] for r in journal.recalled()] == ['reopen']


@case('record')
def good_outcome_confirms_the_choice():
    """15 ms is inside the limit of 20 ms."""
    with Journal() as journal:
        journal.choose()
        return journal.observe(15)['result'] == 'met' and [r['status'] for r in journal.recalled()] == ['met']


@case('record')
def uncertain_outcome_decides_nothing():
    """21 +/- 3 ms reaches over the limit of 20 ms. The choice stays closed and the outcome is unknown."""
    with Journal() as journal:
        journal.choose()
        result = journal.observe(21, uncertainty=3)
        return result['result'] == 'unknown' and not result['reopen']


@case('record')
def open_follow_up_is_recalled():
    """A later session on the same object sees the choice with its open outcome. Another object sees nothing."""
    with Journal() as journal:
        journal.choose()
        return [r['status'] for r in journal.recalled()] == ['open'] and journal.recalled('other') == []


@case('record')
def owner_sees_the_choice_before_the_confirmation():
    """The preview names the choice, the recommendation, the reasons and the option that is not chosen."""
    from harness.decisions import choice_preview
    text = ' '.join(choice_preview(dict(question=QUESTION, option_id='direct', reasons=['It is simple.'])))
    return all(word in text for word in ('Choice: direct', 'Recommendation: queue', 'It is simple.', 'Not chosen: queue'))


@case('record')
def choice_leads_to_the_next_action():
    """An option with a route leads to that route. Another option leads to a request for a route."""
    with Journal() as journal:
        routed = dict(QUESTION, id='q2', options=[dict(QUESTION['options'][0], route_id='r1'), QUESTION['options'][1]])
        return (journal.choose()['result']['next_action']['kind'] == 'plan_route'
                and journal.choose(question=routed)['result']['next_action']['route_id'] == 'r1')


@case('record')
def choice_grants_no_stage_authority():
    """A choice that carries a stage or an authorization is refused."""
    with Journal() as journal:
        return refused(journal.choose, stage_id='s1') and refused(journal.choose, authorization_event_id='a1')


def rule(ident, body, head, **fields):
    return dict(rule_id=ident, body=body, head=head, **fields)


@case('inference')
def one_faulty_rule_does_not_stop_the_run():
    """A rule with a circular exception is left out and reported. The other rules run."""
    bad = rule('x:bad', [['?x', 'rdf:type', 'x:Pump']], ['?x', 'x:state', 'x:Idle'],
               negated=[[['?x', 'x:state', 'x:Idle']]], exceptions=[dict(
                   negated_predicate='x:state', description='The state is known.', passage_id='psg:W3C-OWL2-RL-T7')])
    good = rule('x:good', [['?x', 'rdf:type', 'x:Pump']], ['?x', 'x:needs', 'x:Seal'])
    with Base([('x:p1', 'rdf:type', 'x:Pump')], [bad, good]) as kb:
        return (kb.has('x:p1', 'x:needs', 'x:Seal') and not kb.has('x:p1', 'x:state', 'x:Idle')
                and [r['rule_id'] for r in kb.summary['excluded_rules']] == ['x:bad'])


@case('inference')
def absent_result_of_a_faulty_rule_is_no_evidence():
    """An alarm rule reads the absence of the state that the faulty rule concludes. The alarm rule is left out too."""
    def unless(ident, head, stratum):
        return rule(ident, [['?x', 'rdf:type', 'x:Pump']], head, stratum=stratum, negated=[[['?x', 'x:state', 'x:Idle']]],
                    exceptions=[dict(negated_predicate='x:state', description='The state is known.')])
    with Base([('x:p1', 'rdf:type', 'x:Pump')], [unless('x:bad', ['?x', 'x:state', 'x:Idle'], 0),
                                               unless('x:alarm-rule', ['?x', 'x:alarm', 'x:On'], 2)]) as kb:
        return (not kb.has('x:p1', 'x:alarm', 'x:On')
                and {r['rule_id'] for r in kb.summary['excluded_rules']} == {'x:bad', 'x:alarm-rule'})


HOT = rule('x:hot', [['?x', 'x:temperature', '?t', 'literal']], ['?x', 'rdf:type', 'x:Hot'], filters=[['?t', '>', 80]])


@case('inference')
def rule_compares_numbers():
    """9 is below 80 and 100 is above 80. A comparison of texts gives the opposite result."""
    with Base([('x:a', 'x:temperature', '9', DECIMAL), ('x:b', 'x:temperature', '100', DECIMAL)], [HOT]) as kb:
        return kb.has('x:b', 'rdf:type', 'x:Hot') and not kb.has('x:a', 'rdf:type', 'x:Hot')


@case('inference')
def text_is_no_number():
    """A value without a number type satisfies no numeric condition."""
    with Base([('x:a', 'x:temperature', '100 or more', 'xsd:string'), ('x:b', 'x:temperature', '100', DECIMAL)], [HOT]) as kb:
        return kb.has('x:b', 'rdf:type', 'x:Hot') and not kb.has('x:a', 'rdf:type', 'x:Hot')


SEAL = [rule('x:r1', [['?x', 'rdf:type', 'x:Pump'], ['?x', 'x:medium', 'x:Acid']], ['?x', 'x:needs', 'x:PTFE'])]


@case('inference')
def goal_names_the_missing_premise():
    """The goal does not hold. The result names the rule and the one fact that is absent."""
    with Base([('x:p1', 'rdf:type', 'x:Pump')], SEAL) as kb:
        rows = kb.reasoning.missing_premises(kb.db, ('x:p1', 'x:needs', 'x:PTFE'), '2026-06-01')
        return rows[0]['rule_id'] == 'x:r1' and rows[0]['missing'] == [['x:p1', 'x:medium', 'x:Acid']]


@case('inference')
def goal_of_no_rule_is_stated():
    """No rule concludes the goal. The result is empty."""
    with Base([('x:p1', 'rdf:type', 'x:Pump')], SEAL) as kb:
        return kb.reasoning.missing_premises(kb.db, ('x:p1', 'x:price', 'x:High'), '2026-06-01') == []


@case('control')
def subclass_inference_holds():
    """A pump is a machine."""
    with Base([('x:Pump', 'rdfs:subClassOf', 'x:Machine'), ('x:p1', 'rdf:type', 'x:Pump')]) as kb:
        return kb.has('x:p1', 'rdf:type', 'x:Machine')


def run():
    rows = []
    for group, name, statement, function in CASES:
        try:
            passed, error = bool(function()), None
        except Exception as problem:  # an absent function is a failed case
            passed, error = False, f'{type(problem).__name__}: {problem}'[:200]
        rows.append(dict(group=group, name=name, statement=statement, passed=passed, error=error))
    return rows


def main(argv=None):
    """Exit code 1 when a case fails, or when a case of the earlier file is lost or removed. Else 0."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--json', type=Path)
    parser.add_argument('--compare', type=Path)
    args = parser.parse_args(argv)
    rows = run()
    for group in dict.fromkeys(row['group'] for row in rows):
        members = [row for row in rows if row['group'] == group]
        print(f"{group}: {sum(row['passed'] for row in members)} of {len(members)}")
    print(f"total: {sum(row['passed'] for row in rows)} of {len(rows)}")
    failed = [row for row in rows if not row['passed']]
    for row in failed:
        print('failed:', row['name'], '-', row['error'] or 'wrong result')
    lost, removed = [], []
    if args.compare:
        before = {row['name']: row['passed'] for row in json.loads(args.compare.read_text())}
        lost = [row['name'] for row in failed if before.get(row['name'])]
        removed = [name for name in before if name not in {row['name'] for row in rows}]
        print('gained:', ', '.join(row['name'] for row in rows if row['passed'] and not before.get(row['name'])) or 'none')
        print('lost:', ', '.join(lost) or 'none')
        print('removed:', ', '.join(removed) or 'none')
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + '\n')
    return int(bool(failed or lost or removed))


if __name__ == '__main__':
    sys.exit(main())

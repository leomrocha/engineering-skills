"""Typed resource comparisons independent of SQLite. Unknown inputs stay explicit."""
from datetime import date
from itertools import product
import math

import units


KINDS = set('concept definition requirement recommendation assumption equation reported_result worked_example reasoning_check protocol process checklist tool material component tolerance reference'.split())
OUTCOMES = ('PASS','FAIL','UNKNOWN','CONFLICT','NOT_APPLICABLE')
BRANCHES = dict(zip(OUTCOMES, ('continue', 'correct discrepancy', 'obtain missing facts',
                              'resolve conflicting observations', 'stop outside scope')))


def valid(value, kind):
    if kind == 'number':
        return type(value) is int or type(value) is float and math.isfinite(value)
    if kind == 'text':
        return isinstance(value,str) and bool(value.strip())
    return kind == 'boolean' and type(value) is bool


def _finite(number):
    """True for an exact number that a float can hold."""
    try:
        return math.isfinite(float(number))
    except OverflowError:
        return False


def _name(value, unit):
    return f"{value} {unit}" if unit else str(value)


def read(field, kind, unit_needed, observations, reads=None):
    """The readings of one field: dict(state, values, given, issues, missing, unusable, conversions).

    values holds each different value one time, a number as its exact fraction in the unit of the check, and
    given holds the same values as the numbers of the reply. missing is true when no reading gives a value. unusable names each supplied reading that the check cannot read, with the reason.
    A reading without a value beside another reading is unusable.
    reads tells how a temperature in another unit enters: None as a point of the scale, 'difference' as a difference, and
    'open' as neither, because the resource does not state which of the two it means."""
    raw = observations.get(field)
    values, given, issues, unusable, conversions, empty = [], [], [], [], [], []
    rows = raw if isinstance(raw,list) else ([] if raw is None else [raw])
    for observation in rows:
        value, unit = (observation.get('value'), observation.get('unit')) if isinstance(observation,dict) else (observation, None)
        if value is None:
            issues.append('input missing or wrong type')
            empty.append(dict(field=field,value=None,supplied=unit,needed=unit_needed,reason='the reading states no value'))
            continue
        reason, issue, exact = None, None, None
        if not valid(value,kind):
            issue, reason = 'input missing or wrong type', f'the check reads a {kind}'
        elif unit != unit_needed:
            issue, both = 'unit missing or different', isinstance(unit,str) and isinstance(unit_needed,str)
            if unit is None:
                reason = f'the value has no unit, and the check reads {unit_needed}'
            elif unit_needed is None:
                reason = 'the check states no unit'
            elif both and reads=='open' and unit in units.DIFFERENCE and unit_needed in units.DIFFERENCE and \
                    units.UNITS[unit]!=units.UNITS[unit_needed]:
                reason = 'the resource does not state if it reads a temperature or a temperature difference'
            else:
                converted = units.convert(value,unit,unit_needed,reads=='difference') if both and kind=='number' else None
                if converted is not None and not _finite(converted):
                    reason = f'the value in {unit_needed} is too large'
                elif converted is None:
                    absent = [name for name in (unit,unit_needed) if not isinstance(name,str) or name not in units.UNITS]
                    reason = (f'the unit table does not hold {absent[0]}' if absent else
                              f'{unit} is a {units.UNITS[unit][0]}, and {unit_needed} is a {units.UNITS[unit_needed][0]}')
                else:
                    issue = None
                    scale = unit_needed in units.UNITS and units.UNITS[unit_needed][0].startswith('temperature')
                    as_ = '' if not scale else 'the temperature difference ' if reads=='difference' or \
                        units.UNITS[unit_needed][0]=='temperature difference' else 'the temperature '
                    exact, supplied = converted, _name(value,unit)
                    value = units.plain(converted)
                    conversions.append(dict(field=field,supplied=supplied,read_as=as_+_name(value,unit_needed)))
        if issue:
            issues.append(issue)
            unusable.append(dict(field=field,value=value,supplied=unit,needed=unit_needed,reason=reason))
            continue
        if exact is None:
            exact = units.exact(value) if kind=='number' else value
        if exact not in values:
            values.append(exact)
            given.append(value)
    if len(rows)>len(empty):
        unusable += empty
    state = 'CONFLICT' if len(values)>1 else 'UNKNOWN' if issues or not values else 'PASS'
    return dict(state=state,values=values,given=given,issues=issues or ([] if values else ['missing '+field]),
                missing=not values and not unusable,unusable=unusable,conversions=conversions)


def observed(field, kind, unit_needed, observations):
    """(state, value, issues) of one field."""
    found = read(field,kind,unit_needed,observations)
    return found['state'],found['given'][0] if found['state']=='PASS' else None,found['issues'] if found['state']!='PASS' else []


def temperature_fields(resource):
    """{field: 'difference' or 'open'} for each temperature that the calculation or a tolerance reads as no point.

    A product and a reciprocal with a point of a scale with an offset depend on the zero of this scale, so their input is
    a difference. A sum can hold both. An input in K is an absolute temperature. The tolerance of a deviation is a
    difference."""
    found, spec = {}, resource.get('calculation') or {}
    for row in spec.get('inputs',()):
        dimension, _, offset = units.UNITS.get(row.get('unit'),(None,0,0))
        if dimension=='temperature difference' or offset and spec['op'] in ('product','reciprocal'):
            found[row['field']] = 'difference'
        elif offset:
            found[row['field']] = 'open'
    for check in resource.get('checks',()):
        if check['op']=='abs_diff_le' and check.get('unit') in units.DIFFERENCE:
            found.setdefault(check['limit_field'],'difference')
    return found


def yyyymmdd(value):
    if len(value)!=8 or not value.isascii() or not value.isdecimal():
        return False
    try:
        date(int(value[:4]),int(value[4:6]),int(value[6:]))
        return True
    except ValueError:
        return False


NEGATIVE = 'negative tolerance'
# The condition that the inputs of a calculation do not meet when it gives no value.
UNDEFINED = dict(reciprocal='the input is not above 0',availability_ratio='an input is below 0, or the sum of the inputs is 0',
                 cyclomatic_single_graph='the inputs are no edge count and node count of one connected graph')
PREREQUISITE = 'prerequisite check did not pass'


def _outcome(check, values):
    """(outcome, reason) of one combination of readings."""
    op, v = check['op'], values[0]
    target = values[1] if len(values)>1 else check.get('value')
    if check['type']=='number' and len(values)==1 and target is not None:
        target = units.exact(target)
    if op=='abs_diff_le' and values[2]<0:
        return 'UNKNOWN',NEGATIVE
    matched={'eq':lambda:v==target,'eq_field':lambda:v==target,'ge':lambda:v>=target,
             'le':lambda:v<=target,'present':lambda:True,'yyyymmdd':lambda:yyyymmdd(v),
             'abs_diff_le':lambda:abs(v-target)<=values[2]}[op]()
    return 'PASS' if matched else 'FAIL',None


def compare(check, facts, temperatures=None):
    """The outcome of one check. A number compares by its exact decimal value.

    Different readings of one field give CONFLICT, and readings then holds the outcome of each combination and spread the
    lowest and the highest value of each field."""
    op=check['op']
    names=[check['field']]
    if op in ('eq_field','abs_diff_le'):
        names.append(check['value'])
    if op=='abs_diff_le':
        names.append(check['limit_field'])
    reads=dict(temperatures or {})
    if len(names)>1 and 'difference' in (reads.get(names[0]),reads.get(names[1])):
        for name in names[:2]:  # a difference and a point have no common zero
            reads.setdefault(name,'open')
    found=[read(n,check['type'],check.get('unit'),facts,reads.get(n)) for n in names]
    reasons=[issue for row in found for issue in row['issues']]
    states=[row['state'] for row in found]
    extra,refused={},[]
    if op=='abs_diff_le':
        refused=[dict(field=names[2],value=value,supplied=check.get('unit'),needed=check.get('unit'),reason='a tolerance is not below 0')
                 for exact,value in zip(found[2]['values'],found[2]['given']) if exact<0]
    if all(row['values'] for row in found) and not any(row['issues'] for row in found):
        rows=[]
        for pairs in product(*(zip(row['values'],row['given']) for row in found)):
            outcome,reason=_outcome(check,[pair[0] for pair in pairs])
            rows.append(dict(values={n:pair[1] for n,pair in zip(names,pairs)},unit=check.get('unit'),outcome=outcome))
            if reason and reason not in reasons:
                reasons.append(reason)
        result=rows[0]['outcome']
        if len(rows)>1:
            result='CONFLICT'
            extra=dict(readings=rows)
            if check['type']=='number':
                extra['spread']={n:dict(lowest=min(row['given']),highest=max(row['given']))
                                 for n,row in zip(names,found) if len(row['values'])>1}
            reasons.append('different readings: '+'; '.join(
                ', '.join(f"{n} {_name(v,check.get('unit'))}" for n,v in row['values'].items())+' gives '+row['outcome'] for row in rows))
    else:
        result='CONFLICT' if 'CONFLICT' in states else 'UNKNOWN'
    return dict(check=check,observations={n:facts.get(n) for n in names},outcome=result,
                missing=[n for n,row in zip(names,found) if row['missing']],reasons=reasons,
                unusable=[item for row in found for item in row['unusable']]+refused,
                conversions=[item for row in found for item in row['conversions']],**extra)


def calculate(spec,facts,temperatures=None):
    """The calculated value, from the exact decimal values of the inputs."""
    found=[read(i['field'],'number',i.get('unit'),facts,(temperatures or {}).get(i['field'])) for i in spec['inputs']]
    states=[row['state'] for row in found]
    outcome=next((s for s in ('CONFLICT','UNKNOWN') if s in states),'PASS')
    value=reason=None
    if outcome=='PASS':
        inputs=[row['values'][0] for row in found]
        factor=units.exact(spec.get('factor'))
        if spec['op']=='reciprocal':
            value=factor/inputs[0] if inputs[0]>0 else None
        elif spec['op']=='availability_ratio':
            uptime,repair=inputs
            if min(uptime,repair)>=0 and uptime+repair>0:
                value=uptime/(uptime+repair)
        elif spec['op']=='cyclomatic_single_graph':
            edges,nodes=inputs
            if nodes>=1 and edges>=nodes-1 and edges.denominator==nodes.denominator==1:
                value=edges-nodes+2
        elif spec['op']=='sum':
            value=sum(inputs)
        elif spec['op']=='product':
            value=math.prod(inputs,start=factor)
        if value is None or not _finite(value):
            reason=UNDEFINED[spec['op']] if value is None else 'the result is too large for a number of the reply'
            outcome,value='UNKNOWN',None
        else:
            # Whole inputs of a product or of a graph give a whole number, and each other result is a float.
            whole=spec['op']=='cyclomatic_single_graph' or spec['op']=='product' and all(
                type(v) is int for v in (spec['factor'],*(row['given'][0] for row in found)))
            value=int(value) if whole else float(value)
    return dict(outcome=outcome,value=value,unit=spec['unit'],output=spec['output'],
                inputs={i['field']:facts.get(i['field']) for i in spec['inputs']},
                missing=[i['field'] for i,row in zip(spec['inputs'],found) if row['missing']],
                unusable=[item for row in found for item in row['unusable']],
                conversions=[item for row in found for item in row['conversions']],**(dict(reason=reason) if reason else {}))


def _distinct(rows):
    return [row for index,row in enumerate(rows) if row not in rows[:index]]


def _undefined(answer):
    """(output, inputs as text, reason) of a calculation whose inputs give no value, or None."""
    found=answer.get('calculation') or {}
    if found.get('reason') in (None,PREREQUISITE):
        return None
    inputs=[(name,item) for name,row in found['inputs'].items() for item in (row if isinstance(row,list) else [row])]
    return found['output'],', '.join(f"{name} = {_name(*((item.get('value'),item.get('unit')) if isinstance(item,dict) else (item,None)))}"
                                     for name,item in inputs),found['reason']


def _unusable(row):
    return 'A reading without a value' if row['value'] is None else _name(row['value'],row['supplied'])


def open_items(answer):
    """The missing items of an evaluation in the form of harness/flags.py: field, and the part that it affects."""
    items=[dict(field=name,affects='the checks that read it' if name!='scope' else 'the choice of the checks')
           for name in answer['missing_facts']]
    for row in answer['unusable_facts']:
        items.append(dict(field=row['field'],affects=f"the checks that read it: {_unusable(row)} is not usable, {row['reason']}"))
    if undefined:=_undefined(answer):
        items.append(dict(field=undefined[0],affects=f"the calculated value: {undefined[1]} gives no value, {undefined[2]}"))
    items+=[dict(field='criterion for '+name,affects='the supplied fact '+name+', which no check reads') for name in answer['unmodeled_constraints']]
    items+=[dict(field='result of step '+row['id'],affects='the manual step '+row['id']) for row in answer['open_steps']]
    items+=[dict(field='result of checklist item '+key,affects='the checklist item '+key) for key in answer['open_checklist']]
    return items


def open_text(answer):
    """The missing items as sentences."""
    lines=[f'{name} is missing.' for name in answer['missing_facts']]
    lines+=[f"{row['field']} = {_name(row['value'],row['supplied'])} is not usable: {row['reason']}." if row['value'] is not None else
            f"One reading of {row['field']} states no value." for row in answer['unusable_facts']]
    if undefined:=_undefined(answer):
        lines.append(f'The calculation gives no value of {undefined[0]} from {undefined[1]}: {undefined[2]}.')
    lines+=[f'No check reads the supplied fact {name}.' for name in answer['unmodeled_constraints']]
    lines+=[f"Step {row['id']} is manual and has no recorded result." for row in answer['open_steps']]
    lines+=[f'Checklist item {key} has no recorded result.' for key in answer['open_checklist']]
    return ' '.join(lines)


def evaluate(resource, case, rule_proof=None):
    facts = case.get('facts',{})
    if not isinstance(facts,dict):
        raise ValueError('facts must be an object')
    supplied,facts=set(facts),dict(facts)
    temperatures=temperature_fields(resource)
    scope=case.get('scope')
    calculation=None
    if 'calculation' in resource and scope==resource['scope']:
        spec=resource['calculation']
        if spec['output'] in facts:
            raise ValueError('caller supplied calculated output')
        prerequisites=[]
        for check in resource.get('checks',[]):
            if spec['output'] not in (check['field'],check.get('value') if check['op'] in ('eq_field','abs_diff_le') else None,check.get('limit_field')):
                prerequisites.append(compare(check,facts,temperatures)['outcome'])
        if rule_proof:
            prerequisites.append(rule_proof['result'])
        blocking=next((s for s in ('CONFLICT','FAIL','UNKNOWN','NOT_APPLICABLE') if s in prerequisites),None)
        if blocking:
            calculation=dict(outcome=blocking,value=None,output=spec['output'],unit=spec['unit'],
                             inputs={i['field']:facts.get(i['field']) for i in spec['inputs']},missing=[],unusable=[],conversions=[],
                             reason=PREREQUISITE)
        else:
            calculation=calculate(spec,facts,temperatures)
        if calculation['outcome']=='PASS':
            facts[calculation['output']]={'value':calculation['value'],'unit':calculation['unit']}
    checks = [compare(c,facts,temperatures) for c in resource.get('checks',[])]
    results = [c['outcome'] for c in checks]
    if calculation:
        results.append(calculation['outcome'])
    if rule_proof is not None:
        results.append(rule_proof['result'])
    scope=case.get('scope')
    missing = sorted({n for c in checks for n in c['missing']} | set(calculation['missing'] if calculation else []))
    if not scope or scope=='unknown':
        result='UNKNOWN'
        missing.append('scope')
    elif scope!=resource['scope']:
        result='NOT_APPLICABLE'
    elif not results:
        result='UNKNOWN'
        missing.append('no executable criterion encoded')
    else:
        result=next((v for v in ('CONFLICT','FAIL','UNKNOWN','NOT_APPLICABLE') if v in results),'PASS')
    branches=dict(BRANCHES,**resource.get('branches',{}))
    steps=[]
    for step in resource.get('steps',[]):
        states={c['outcome'] for c in checks if c['check']['field'] in step.get('fields',[])}
        step_result=next((v for v in ('CONFLICT','FAIL','UNKNOWN') if v in states),'PASS') if states else 'MANUAL'
        if not scope or scope=='unknown':step_result='UNKNOWN'
        elif scope!=resource['scope']:step_result='NOT_APPLICABLE'
        steps.append(dict(step,outcome=step_result))
    next_step=next((s['id'] for s in steps if s['outcome'] not in ('PASS','NOT_APPLICABLE')),None)
    covered={name for c in checks for name in c['observations']} | {i['field'] for i in resource.get('calculation',{}).get('inputs',())}
    covered|=set((rule_proof or {}).get('primitive_observations',()))
    parts=[*checks,*([calculation] if calculation else [])]
    checklist=resource.get('checklist',[])
    answer=dict(id=resource['id'],rev=resource['rev'],goal=resource['goal'],scope=resource['scope'],
                selected_because='requested stable ID and record revision',source=resource['citation'],
                outcome=result,next_action=branches[result],missing_facts=missing,
                unusable_facts=_distinct([row for part in parts for row in part['unusable']]),
                conversions=_distinct([row for part in parts for row in part['conversions']]),
                unmodeled_constraints=sorted(supplied-covered),
                open_steps=[dict(id=s['id'],action=s.get('action')) for s in steps if s['outcome']=='MANUAL'],
                open_checklist=[item['id'] for item in checklist] if result!='NOT_APPLICABLE' else [],comparisons=checks,
                calculation=calculation,rule_proof=rule_proof,steps=steps,next_step=next_step,checklist=checklist,
                approval='owner decision required',provider_execution=False)
    items,text=open_items(answer),open_text(answer)
    answer.update(information='INCOMPLETE' if items else 'COMPLETE',missing=items,text=text)
    if result=='PASS' and text:
        # A result of the checks says nothing about the open items.
        answer['next_action']=' '.join([text,*([resource['branches']['PASS']] if 'PASS' in resource.get('branches',{}) else [])])
    return answer

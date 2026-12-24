"""Typed resource comparisons independent of SQLite. Unknown inputs stay explicit."""
from datetime import date
import math

import units


KINDS = set('concept definition requirement recommendation assumption equation reported_result worked_example reasoning_check protocol process checklist tool material component tolerance reference'.split())
OUTCOMES = ('PASS','FAIL','UNKNOWN','CONFLICT','NOT_APPLICABLE')
BRANCHES = dict(zip(OUTCOMES, ('continue', 'correct discrepancy', 'obtain missing facts',
                              'resolve conflicting observations', 'stop outside scope')))


def valid(value, kind):
    if kind == 'number':
        return type(value) in (float,int) and math.isfinite(value)
    if kind == 'text':
        return isinstance(value,str) and bool(value.strip())
    return kind == 'boolean' and type(value) is bool


def observed(field, kind, unit_needed, observations):
    raw = observations.get(field)
    values = raw if isinstance(raw,list) else ([] if raw is None else [raw])
    confirmed = []
    issues = []
    for observation in values:
        value = observation
        unit = None
        if isinstance(observation,dict):
            value = observation.get('value')
            unit = observation.get('unit')
        if unit != unit_needed and isinstance(unit,str) and isinstance(unit_needed,str) and kind=='number' and valid(value,kind):
            # Another unit of the same dimension: the exact value in the unit of the procedure.
            converted = units.convert(value,unit,unit_needed)
            if converted is not None and (value := units.plain(converted)) is not None:
                unit = unit_needed
        if unit != unit_needed:
            issues.append('unit missing or different')
        elif not valid(value,kind):
            issues.append('input missing or wrong type')
        elif value not in confirmed:
            confirmed.append(value)
    if len(confirmed)>1:
        return 'CONFLICT',None,issues
    if issues or not confirmed:
        return 'UNKNOWN',None,issues or ['missing '+field]
    return 'PASS',confirmed[0],[]


def yyyymmdd(value):
    if len(value)!=8 or not value.isascii() or not value.isdecimal():
        return False
    try:
        date(int(value[:4]),int(value[4:6]),int(value[6:]))
        return True
    except ValueError:
        return False


def compare(check, facts):
    op=check['op']
    names=[check['field']]
    if op in ('eq_field','abs_diff_le'):
        names.append(check['value'])
    if op=='abs_diff_le':
        names.append(check['limit_field'])
    readings=[observed(n,check['type'],check.get('unit'),facts) for n in names]
    reasons=[issue for _,_,issues in readings for issue in issues]
    states=[state for state,_,_ in readings]
    if 'CONFLICT' in states:
        result='CONFLICT'
    elif 'UNKNOWN' in states:
        result='UNKNOWN'
    else:
        v=readings[0][1]
        target=readings[1][1] if len(readings)>1 else check.get('value')
        if op=='abs_diff_le' and readings[2][1]<0:
            result='UNKNOWN'
            reasons.append('negative tolerance')
        else:
            matched={'eq':lambda:v==target,'eq_field':lambda:v==target,'ge':lambda:v>=target,
                     'le':lambda:v<=target,'present':lambda:True,'yyyymmdd':lambda:yyyymmdd(v),
                     'abs_diff_le':lambda:abs(v-target)<=readings[2][1]}[op]()
            result='PASS' if matched else 'FAIL'
    return dict(check=check,observations={n:facts.get(n) for n in names},outcome=result,
                missing=[n for n,(s,_,_) in zip(names,readings) if s=='UNKNOWN'],reasons=reasons)


def calculate(spec,facts):
    readings=[observed(i['field'],'number',i.get('unit'),facts) for i in spec['inputs']]
    states=[s for s,_,_ in readings]
    outcome=next((s for s in ('CONFLICT','UNKNOWN') if s in states),'PASS')
    value=None
    if outcome=='PASS':
        if spec['op']=='reciprocal':
            value=spec['factor']/readings[0][1] if readings[0][1]>0 else None
        elif spec['op']=='availability_ratio':
            uptime,repair=(v for _,v,_ in readings)
            scale=max(uptime,repair)
            if min(uptime,repair)>=0 and scale>0:
                total=uptime+repair
                if math.isfinite(total):
                    value=uptime/total
                else:
                    value=(uptime/scale)/((uptime/scale)+(repair/scale))
        elif spec['op']=='cyclomatic_single_graph':
            edges,nodes=(v for _,v,_ in readings)
            if nodes>=1 and edges>=nodes-1 and edges==int(edges) and nodes==int(nodes):
                value=int(edges)-int(nodes)+2
        elif spec['op']=='sum':
            try:
                value=math.fsum(v for _,v,_ in readings)
            except OverflowError:
                value=None
        elif spec['op']=='product':
            value=spec['factor']*math.prod(v for _,v,_ in readings)
        if value is None or not math.isfinite(value):
            outcome,value='UNKNOWN',None
    return dict(outcome=outcome,value=value,unit=spec['unit'],output=spec['output'],
                inputs={i['field']:facts.get(i['field']) for i in spec['inputs']},
                missing=[i['field'] for i,(s,_,_) in zip(spec['inputs'],readings) if s=='UNKNOWN'])


def evaluate(resource, case, rule_proof=None):
    facts = case.get('facts',{})
    if not isinstance(facts,dict):
        raise ValueError('facts must be an object')
    facts=dict(facts)
    scope=case.get('scope')
    calculation=None
    if 'calculation' in resource and scope==resource['scope']:
        spec=resource['calculation']
        if spec['output'] in facts:
            raise ValueError('caller supplied calculated output')
        prerequisites=[]
        for check in resource.get('checks',[]):
            if spec['output'] not in (check['field'],check.get('value') if check['op'] in ('eq_field','abs_diff_le') else None,check.get('limit_field')):
                prerequisites.append(compare(check,facts)['outcome'])
        if rule_proof:
            prerequisites.append(rule_proof['result'])
        blocking=next((s for s in ('CONFLICT','FAIL','UNKNOWN','NOT_APPLICABLE') if s in prerequisites),None)
        if blocking:
            calculation=dict(outcome=blocking,value=None,output=spec['output'],unit=spec['unit'],
                             inputs={i['field']:facts.get(i['field']) for i in spec['inputs']},missing=[],
                             reason='prerequisite check did not pass')
        else:
            calculation=calculate(spec,facts)
        if calculation['outcome']=='PASS':
            facts[calculation['output']]={'value':calculation['value'],'unit':calculation['unit']}
    checks = [compare(c,facts) for c in resource.get('checks',[])]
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
    return dict(id=resource['id'],rev=resource['rev'],goal=resource['goal'],scope=resource['scope'],
                selected_because='requested stable ID and record revision',source=resource['citation'],
                outcome=result,next_action=branches[result],missing_facts=missing,comparisons=checks,
                calculation=calculation,rule_proof=rule_proof,steps=steps,next_step=next_step,checklist=resource.get('checklist',[]),
                approval='owner decision required',provider_execution=False)

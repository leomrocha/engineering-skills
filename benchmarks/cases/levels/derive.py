"""Second derivation of the known answers of the three levels. It reads the source documents and never answers.json.

Usage: derive.py [--check]. Without an option it prints the answers. --check compares them with answers.json.
"""
from datetime import date, timedelta
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent


def text(task, name):
    return (HERE / 'documents' / task / f'{name}.md').read_text(encoding='utf-8')


def table(source, place=0):
    """The rows of one table as dictionaries."""
    blocks = re.findall(r'(?:^\|.*\n?)+', source, re.M)
    rows = [[cell.strip() for cell in line.strip('| \n').split('|')] for line in blocks[place].splitlines()]
    return [dict(zip(rows[0], row)) for row in rows[2:]]


def number(source):
    return float(re.search(r'-?\d+(?:\.\d+)?', source).group())


def find(pattern, source):
    return re.search(pattern, source, re.S).group(1)


def months_later(day, months):
    total = day.month - 1 + months
    return date(day.year + total // 12, total % 12 + 1, day.day)


def release_approval():
    task = 'release-approval'
    rules, record = text(task, 'CP-31-ed5'), text(task, 'CR-204-ed1')
    planned = date.fromisoformat(find(r'production on (\S+)\.\n', record))
    service = find(r'of the service (\w+)', record)
    level = [row for row in table(text(task, 'SR-12-ed9')) if row['Service'] == service and date.fromisoformat(row['Valid from']) <= planned][-1]['Criticality level']
    additive = 'adds the column' in record and 'alters no existing column' in record
    group = 'B' if additive and level != find(r'does not apply to a service with the criticality level (\d)', rules) else 'A'
    approvals = int(find(rf'A class {group} change needs (\d) approval', rules))
    issued = date.fromisoformat(find(r'waiver W-88 for this change on (\S+)\.\n', record))
    last = issued + timedelta(int(find(r'valid for (\d+) days', rules)) - 1)
    first_frozen = int(find(r'from the (\d+)th day', rules))

    def allowed(day):
        return group != 'A' or day.day < first_frozen or issued <= day <= last
    day = planned
    while not allowed(day):
        day += timedelta(1)
    return dict(change_class=group, approvals=approvals, may_enter_on_planned_date='yes' if allowed(planned) else 'no', first_permitted_date=day.isoformat())


def valve_retest():
    task, today = 'valve-retest', date(2026, 9, 1)
    rules, listed = text(task, 'PM-08-ed2'), text(task, 'VL-3-ed7')
    valve = next(row for row in table(listed) if row['Valve'] == 'V-17')
    medium = next(row for row in table(text(task, 'MD-2-ed3')) if row['Medium'] == valve['Medium'])['Service']
    gauge = date.fromisoformat(find(r'valve V-17 on (\S+)\.\n', listed)) <= today
    corrosive = medium == 'corrosive' and not (valve['Rupture disc at the inlet'] == 'yes' and gauge)
    pressure = number(valve['Set pressure']) * 10
    choices = [int(find(r'interval between two bench tests of a relief valve is (\d+)', rules))]
    choices += [int(find(r'corrosive service has an interval of (\d+)', rules))] * corrosive
    choices += [int(find(r'above 40 bar has an interval of (\d+)', rules))] * (pressure > 40)
    last = next(row for row in table(text(task, 'TR-55-ed1')) if row['Valve'] == 'V-17')['Date of the bench test']
    return dict(set_pressure_bar=pressure, counts_as_corrosive_service='yes' if corrosive else 'no', interval_months=min(choices),
                next_test_due=months_later(date.fromisoformat(last), min(choices)).isoformat())


def bolt_wrench():
    task = 'bolt-wrench'
    joint, register = text(task, 'JR-9-ed3'), text(task, 'WR-2-ed5')
    low, high = (float(value) for value in re.search(r'between (\d+) kN and (\d+) kN', joint).groups())
    diameter = float(find(r'nominal diameter of (\d+) mm', joint)) / 1000
    factor = next(float(row['Torque coefficient K']) for row in table(text(task, 'LB-1-ed2')) if (row['Surface of the bolt'], row['Lubricant']) == ('zinc-plated', 'M'))
    units = {name: float(value) for name, value in re.findall(r'1 (\S+) is ([\d.]+) N·m', register)} | {'N·m': 1.0}
    found = []
    for row in table(register):
        torque, unit = row['Fixed torque'].split()
        load, band = float(torque) * units[unit] / (factor * diameter) / 1000, number(row['Accuracy']) / 100
        if low <= load * (1 - band) and load * (1 + band) <= high:
            found.append(dict(wrench=row['Wrench'], preload_kN=load, lowest_preload_kN=load * (1 - band), highest_preload_kN=load * (1 + band)))
    assert len(found) == 1
    return found[0]


def cable_current():
    task = 'cable-current'
    listed, rules = text(task, 'CL-7-ed3'), text(task, 'EP-2-ed6')
    values = {name[:-4]: float(find(r'continuous current of (\d+) A', text(task, name))) for name in ('CT-5-ed2', 'LR-18-ed1')
              if 'ambient temperature of 30 °C' in text(task, name)}
    circuits = table(listed)
    circuit = next(row for row in circuits if row['Circuit'] == 'K4')
    together = sum(row['Tray'] == circuit['Tray'] for row in circuits)
    ambient = find(r'has an ambient temperature of (\d+ °C)', listed)
    factor = next(number(row['Factor on the value at 30 °C']) for row in table(rules) if row['Ambient temperature'] == ambient)
    group = {2: number(find(r'Two loaded circuits in one tray have a factor of ([\d.]+)', rules))}[together]
    current = min(values.values())
    permitted = current * factor * group
    return dict(current_at_30C_A=current, disagreeing_documents=sorted(values) if len(set(values.values())) > 1 else [], permitted_current_A=permitted,
                carries_the_load='yes' if number(circuit['Load current']) <= permitted else 'no')


def evidence_count():
    folder, found = HERE / 'documents/evidence-count', set()
    for path in folder.glob('*.md'):
        source = path.read_text(encoding='utf-8')
        if 'repeats the measurement of the document' not in source and re.search(r'measured .*Quill 3\.1\. The pool lost (?!no )', source):
            found.add(path.stem.rsplit('-ed', 1)[0])
    level = {1: 'single', 2: 'supported'}.get(len(found), 'corroborated')
    return dict(independent_sources=len(found), source_documents=sorted(found), level=level)


def joint_method():
    task = 'joint-method'
    record, rules = text(task, 'PR-6-ed2'), text(task, 'JM-1-ed3')
    panel, frame = float(find(r'thickness of ([\d.]+) mm', record)), float(find(r'thickness of ([\d.]+) in', record)) * 25.4
    step, life = int(find(r'every (\d+) years', record)), int(find(r'service life is (\d+) years', record))
    removals = len(range(step, life, step))
    warm = (float(find(r'is (\d+) °F', record)) - 32) / 1.8
    two_sides, one_metal = 'from both sides' in record, not ('aluminium' in record and 'steel' in record)
    fits = {'spot welding': one_metal and two_sides, 'clinching': two_sides, 'adhesive bond': warm <= 90 and removals == 0,
            'blind rivet': 1.5 <= panel + frame <= 5 and removals <= 2, 'blind rivet nut': frame >= 1.2}
    mass = {row['Method']: number(row['Mass for each joint']) for row in table(rules)}
    method = min((name for name, good in fits.items() if good), key=mass.get)
    return dict(method=method, removals=removals, insulating_washer='yes' if method == 'blind rivet nut' and not one_metal else 'no', mass_g=mass[method])


def change_trace():
    task = 'change-trace'
    parts = dict(re.findall(r'^## \d+ (\w+)\n\n(.+)$', text(task, 'AR-3-ed11'), re.M))
    reads, passes = {}, {'message Reading'}
    for name, body in parts.items():
        if 'removed the component' not in body:
            reads[name] = 'message Reading' if 'reads the message Reading' in body else find(r'reads the data of the component (\w+)', body)
        if 'passes the field interval_s on' in body:
            passes.add(name)
    found, frontier = set(), {'message Reading'}
    while frontier:
        frontier = {name for name, source in reads.items() if source in frontier and source in passes} - found
        found |= frontier
    tests = sorted(row['Test'] for row in table(text(task, 'TS-4-ed8')) if row['Component'] in found)
    return dict(affected_components=sorted(found), number_of_affected_components=len(found), tests=tests)


def relay_delay():
    task = 'relay-delay'
    rows = {row['Feeder']: row for row in table(text(task, 'SS-3-ed2'))}
    guide = text(task, 'SG-8-ed1')
    ratio = next(row['Ratio'] for row in table(text(task, 'CT-1-ed3')) if row['Feeder'] == 'F3')
    pointed = re.search(r'trip delay of the feeder F3 is ([\d.]+) s', guide)
    incomer = float(find(r'trip delay of the incomer is ([\d.]+) s', guide))
    return dict(pickup_current_F3_A=number(rows['F3']['Pickup setting']) * number(ratio), trip_delay_F3_s=float(pointed.group(1)) if pointed else None,
                smallest_difference_s=min(incomer - number(rows[name]['Trip delay']) for name in ('F1', 'F2', 'F4')))


def gearbox_oil():
    task = 'gearbox-oil'
    manual, order = text(task, 'GM-2-ed5'), text(task, 'PO-14-ed1')
    sizes, amounts = {row['Size']: row for row in table(manual)}, {}
    for row in table(order):
        entry = sizes[row['Size']]['Mounting position ' + row['Mounting position']]
        amounts[row['Size']] = number(entry) * int(row['Count']) if re.search(r'\d', entry) else None
    record = text(task, 'OT-6-ed1')
    rise = float(find(r'line L4 is (\d+) K', record)) - float(find(r'0 °C is (\d+) K', record)) - 70
    hours = float(find(r'after (\d+) h', manual)) / 2 ** (rise / 10) * (2 if 'uses synthetic oil' in order else 1)
    return dict(oil_size_50_total_l=amounts['50'], oil_size_63_l=amounts['63'], oil_line_total_l=None if None in amounts.values() else sum(amounts.values()), oil_change_h=hours)


def fuse_load():
    task = 'fuse-load'
    sheet, loads = text(task, 'FU-20-ed3'), text(task, 'LC-5-ed4')
    load = next(row for row in table(loads) if row['Circuit'] == 'heater H1')
    rated = next(number(row['Rated current']) for row in table(sheet) if row['Fuse'] == load['Fuse'])
    ambient = find(r'cabinet Q3 is (\d+ °C)', loads)
    factor = next(number(row['Factor on the rated current']) for row in table(sheet, 1) if row['Ambient temperature'] == ambient)
    permitted = rated * factor * float(find(r'below (\d+) %', text(task, 'ED-11-ed2'))) / 100
    current = number(load['Power']) * 1000 / number(load['Voltage'])
    return dict(rated_current_A=rated, permitted_continuous_load_A=permitted, load_A=current, excess_A=current - permitted)


def log_retention():
    task, written = 'log-retention', date(2025, 9, 15)
    policy = text(task, 'DP-4-ed3')
    start = date.fromisoformat(find(r'each record from (\S+)\. ', policy))
    source = policy if written >= start else text(task, 'DP-4-ed2')
    months = next(int(number(row['Retention time'])) for row in table(source) if row['Record'] == 'audit log')
    design = text(task, 'LS-2-ed6')
    volume, age, left = float(find(r'write ([\d.]+) GB of audit', design)), int(find(r'at the age of (\d+) days', design)), float(find(r'needs (\d+) %', design)) / 100
    storage = sum(volume * (1 if day < age else left) for day in range(months * 30))
    return dict(retention_months=months, deletion_date=months_later(written, months).isoformat(), steady_storage_GB=storage)


def motor_plate():
    row = next(row for row in table(text('motor-plate', 'ML-2-ed5')) if row['Motor'] == 'M-3')
    return dict(rated_speed_per_min=number(row['Rated speed']), rated_current_A=number(row['Rated current']))


def derive():
    return {name.replace('_', '-'): globals()[name]() for name in (
        'release_approval', 'valve_retest', 'bolt_wrench', 'cable_current', 'evidence_count', 'joint_method', 'change_trace', 'relay_delay',
        'gearbox_oil', 'fuse_load', 'log_retention', 'motor_plate')}


def differences():
    known, found = json.loads((HERE / 'answers.json').read_text(encoding='utf-8'))['answers'], derive()
    rows = [f'tasks: {sorted(known)} and {sorted(found)}'] if set(known) != set(found) else []
    for task, fields in found.items():
        for name in {**fields, **known[task]['fields']}:
            left, spec = fields.get(name), known[task]['fields'].get(name, {})
            right = sorted(spec['value']) if isinstance(spec.get('value'), list) else spec.get('value')
            if isinstance(left, float) and right is not None:
                good = abs(left - right) <= spec.get('tolerance', 0) + 1e-9
            else:
                good = left == right
            if not good or name not in fields:
                rows.append(f'{task} {name}: {left} and {right}')
    return rows


if __name__ == '__main__':
    result = differences() if '--check' in sys.argv else derive()
    print(json.dumps(result, indent=1, ensure_ascii=False))
    sys.exit(bool('--check' in sys.argv and result))

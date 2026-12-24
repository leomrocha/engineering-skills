"""Comparison of two saved runs. It executes nothing. Each refused case or metric stays visible with its reason."""
from pathlib import Path

from .model import digest
from .statistics import MIN_GROUPS, Data, bootstrap, center, change, load_inputs, success_of
from .system import fingerprint

MACHINE_KINDS = ('duration', 'cost', 'size')
MACHINE_METRICS = ('time.', 'cpu.', 'memory.', 'io.')


def depends_on_machine(spec):
    return spec['kind'] in MACHINE_KINDS or spec['id'].startswith(MACHINE_METRICS)


def open_run(folder):
    from .renderer import Run

    view = Run(folder)
    run, plan, cases, attempts, observations, definitions = load_inputs(folder)
    return dict(name=Path(folder).name, run=run, system=view.json('system') or {}, definitions=definitions,
                cases={(row['suite'], row['case']['id']): row for row in cases},
                data=Data(run, cases, attempts, observations, definitions))


def identity(side):
    run = side['run']
    return dict(name=side['name'], run_id=run['run_id'], created_utc=run['created_utc'], state=run['state'],
                revision=run['revision'], profile=run['options']['profile'], seed=run['options']['seed'],
                schema_version=run['schema_version'])


def setting_changes(left, right):
    """Conditions that make times, memory and storage values incomparable."""
    changes = []
    one, two = fingerprint(left['system']), fingerprint(right['system'])
    changes += [f'the {name.replace("_", " ")} differs' for name in one if one[name] != two[name]]
    if left['run']['options']['concurrency'] != right['run']['options']['concurrency']:
        changes.append('the concurrency differs')
    if left['run']['sample_interval_s'] != right['run']['sample_interval_s']:
        changes.append('the sample interval differs')
    return changes


def case_problem(key, left, right):
    """Reason that refuses a case, or an empty text."""
    suite = key[0]
    for side, name in ((left, 'A'), (right, 'B')):
        if key not in side['cases']:
            return f'run {name} does not hold the case'
    if left['cases'][key]['digest'] != right['cases'][key]['digest']:
        return 'the case changed: input, expected answer or rule'
    if left['run']['suites'][suite]['version'] != right['run']['suites'][suite]['version']:
        return 'the version of the suite changed: task or scorer'
    return ''


def compare_runs(first, second):
    """A is the baseline and B is the candidate."""
    left, right = open_run(first), open_run(second)
    machine = setting_changes(left, right)
    cases, excluded = [], []
    for key in sorted(set(left['cases']) | set(right['cases'])):
        reason = case_problem(key, left, right)
        (excluded.append(dict(suite=key[0], case_id=key[1], reason=reason)) if reason else cases.append(key))
    outcomes, regressions = [], []
    for suite, case in cases:
        for variant in left['cases'][suite, case]['variants']:
            pair = [success_of(side['data'], suite, variant, [case]) for side in (left, right)]
            row = dict(suite=suite, case_id=case, variant=variant, baseline_success=pair[0], candidate_success=pair[1])
            if not pair[0][1] or not pair[1][1]:
                excluded.append(dict(suite=suite, case_id=case, variant=variant, reason=f'run '
                                     f'{"A" if not pair[0][1] else "B"} holds no attempted repetition'))
                continue
            rates = [good / count for good, count in pair]
            row['effect'] = 'equal' if rates[0] == rates[1] else 'better' if rates[1] > rates[0] else 'worse'
            outcomes.append(row)
            if row['effect'] == 'worse':
                regressions.append(row)
    return dict(schema_version=1, baseline=identity(left), candidate=identity(right), machine_differences=machine,
                compared_cases=len(cases), excluded=excluded, outcomes=outcomes, regressions=regressions,
                metrics=metric_rows(left, right, cases, machine))


def metric_rows(left, right, cases, machine):
    definitions = [{row['id']: row for row in side['definitions']} for side in (left, right)]
    allowed = set(cases)
    series = {(key[0], *key[2:]) for side in (left, right) for key in side['data'].series if key[:2] in allowed}
    rows = []
    for suite, variant, metric, state, method, operation in sorted(series):
        spec, other = definitions[0].get(metric), definitions[1].get(metric)
        row = dict(suite=suite, variant=variant, metric=metric, state=state, method=method, operation=operation,
                   unit=(spec or other)['unit'], direction=(spec or other)['direction'])
        reason = ''
        if spec is None or other is None:
            reason = 'one run does not define the metric'
        elif (spec['version'], spec['formula'], spec['unit']) != (other['version'], other['formula'], other['unit']):
            reason = 'the definition of the metric changed'
        elif depends_on_machine(spec) and machine:
            reason = '; '.join(machine)
        elif depends_on_machine(spec) and len(
                {side['run']['suites'][suite]['warmups'] for side in (left, right)}) > 1:
            reason = 'the count of warm-up runs differs'
        if reason:
            rows.append(dict(row, status='refused', reason=reason))
            continue
        middle, groups, unpaired = center(spec['kind']), {}, 0
        quality = metric.startswith('outcome.') or spec['kind'] in ('rate', 'score')     # costs need a success
        for key in cases:
            if key[0] != suite:
                continue
            values = []
            for side in (left, right):
                found = side['data'].series.get((*key, variant, metric, state, method, operation), {})
                values.append([value for ident, (value, _) in found.items()
                               if quality or side['data'].by_id[ident]['status'] == 'successful'])
            if all(values):
                pair = middle(values[0]), middle(values[1])
                groups.setdefault(left['data'].groups[key], []).append((*pair, pair[1] - pair[0]))
            elif any(values):
                unpaired += 1
        if not groups:
            rows.append(dict(row, status='refused', reason='no case holds a value in both runs' if quality else
                             'no case holds a value of a successful attempt in both runs', unpaired_cases=unpaired))
            continue
        sides = [[middle([item[index] for item in items]) for items in groups.values()] for index in range(3)]
        result = change(middle(sides[0]), middle(sides[1]), spec['kind'], spec['direction'])
        result['difference'] = middle(sides[2])
        gain = result['difference'] if spec['direction'] == 'higher' else -result['difference']
        result['effect'] = 'none' if spec['direction'] == 'none' else 'equal' if gain == 0 else \
            'better' if gain > 0 else 'worse'
        interval = bootstrap(sides[2], f'{left["run"]["options"]["seed"]}:{digest(row)}', middle)
        disturbed = sum(item['disturbed'] for side in (left, right) for item in side['data'].attempts
                        if item['suite'] == suite and item['variant'] == variant)
        rows.append(dict(row, status='matched', task_groups=len(groups), unpaired_cases=unpaired, **result,
                         interval=interval, interval_reason='' if interval else
                         f'{len(groups)} task groups; the interval needs {MIN_GROUPS}', disturbed_attempts=disturbed,
                         reason='the runs are not simultaneous; other work can explain a difference of times'
                         if spec['kind'] == 'duration' else ''))
    return rows

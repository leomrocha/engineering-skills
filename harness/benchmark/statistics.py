"""Aggregates, intervals, paired comparisons, reliability and efficiency of a run.

Each function computes from saved records only. The same records and the same seed give the same result, so --verify
can repeat each calculation.

Levels: repetitions of one case show the variation of the measurement. Task groups show the variation between tasks.
An interval uses the task groups, because repetitions of one case are not independent tasks.
"""
import csv
import io
import json
import math
from pathlib import Path
import random
import statistics

from .model import ATTEMPT_STATUSES, ATTEMPTED, MISSING_STATES, RUN_FILES, Coverage, digest

MIN_GROUPS = 5          # minimum of task groups for an interval
MIN_TAIL = 20           # minimum of values for the 95th percentile
RESAMPLES = 2000
CONFIDENCE = 0.95
SUM_KINDS, MEAN_KINDS = ('count', 'cost', 'size'), ('rate', 'score')
CSV_COLUMNS = ('level', 'suite', 'comparison', 'class', 'kind', 'case_id', 'metric', 'unit', 'direction', 'state',
               'method', 'status', 'reason', 'pairs', 'baseline_variant', 'candidate_variant', 'baseline',
               'candidate', 'difference', 'percent_reduction', 'speedup', 'percentage_points', 'effect',
               'interval_low', 'interval_high', 'baseline_success', 'candidate_success', 'claim', 'claim_reason')


def percentile(values, share):
    """Linear interpolation between the closest ranks."""
    ordered = sorted(values)
    place = (len(ordered) - 1) * share
    low = math.floor(place)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (place - low)


def bootstrap(values, seed, center=statistics.median):
    """Percentile bootstrap interval of the center over independent values. None below MIN_GROUPS values."""
    if len(values) < MIN_GROUPS:
        return None
    chance = random.Random(seed)
    centers = [center(chance.choices(values, k=len(values))) for _ in range(RESAMPLES)]
    tail = (1 - CONFIDENCE) / 2
    return [percentile(centers, tail), percentile(centers, 1 - tail)]


def wilson(successes, total):
    """Wilson score interval of a share."""
    if not total:
        return None
    z = statistics.NormalDist().inv_cdf(0.5 + CONFIDENCE / 2)
    share, spread = successes / total, z * z / total
    center = (share + spread / 2) / (1 + spread)
    half = z * math.sqrt(share * (1 - share) / total + spread / (4 * total)) / (1 + spread)
    # Avoid cancellation at the two exact boundaries.
    return [0.0 if successes == 0 else max(0.0, center - half),
            1.0 if successes == total else min(1.0, center + half)]


def change(baseline, candidate, kind, direction):
    """Difference of two values with the relative figures that are valid for them."""
    row = dict(baseline=baseline, candidate=candidate, difference=candidate - baseline, percent_reduction=None,
               speedup=None, percentage_points=None)
    if kind == 'rate':
        row['percentage_points'] = 100 * (candidate - baseline)
    elif direction == 'lower' and baseline > 0:
        row['percent_reduction'] = 100 * (baseline - candidate) / baseline
    if kind == 'duration' and direction == 'lower' and baseline > 0 and candidate > 0:
        row['speedup'] = baseline / candidate
    gain = row['difference'] if direction == 'higher' else -row['difference']
    row['effect'] = 'none' if direction == 'none' else 'equal' if gain == 0 else 'better' if gain > 0 else 'worse'
    return row


def describe(values):
    """Center and spread of a list of numbers."""
    row = dict(n=len(values), median=statistics.median(values), mean=statistics.fmean(values), minimum=min(values),
               maximum=max(values), quartile_1=percentile(values, 0.25), quartile_3=percentile(values, 0.75),
               standard_deviation=statistics.stdev(values) if len(values) > 1 else None,
               percentile_95=percentile(values, 0.95) if len(values) >= MIN_TAIL else None)
    row['spread'] = row['quartile_3'] - row['quartile_1']
    return row


def operation_name(row):
    """Name of an operation without its serial number: retrieval#2 gives retrieval."""
    return row['operation'].partition('#')[0]


class Data:
    """Records of a run, joined for the calculations."""

    def __init__(self, run, cases, attempts, observations, definitions):
        self.run, self.attempts = run, attempts
        self.definitions = {row['id']: row for row in definitions}
        self.groups = {(row['suite'], row['case']['id']): row['case']['task_group'] or row['case']['id'] for row in cases}
        self.by_id = {row['id']: row for row in attempts}
        self.observations = [row for row in observations if row['attempt_id'] in self.by_id]
        self.seed = run['options']['seed']
        # One value for each attempt and series. A series never mixes states, methods or operations.
        self.series, self.missing = {}, {}
        raw = {}
        for row in self.observations + [self.success(item) for item in attempts if item['status'] in ATTEMPTED]:
            attempt = self.by_id[row['attempt_id']]
            place = (attempt['suite'], attempt['case_id'], attempt['variant'])
            if row['state'] in MISSING_STATES:
                reasons = self.missing.setdefault((*place, row['metric'], operation_name(row)), {})
                key = f'{row["state"]}: {row["reason"]}'
                reasons[key] = reasons.get(key, 0) + 1
                continue
            key = (*place, row['metric'], row['state'], row['method'], operation_name(row))
            raw.setdefault(key, {}).setdefault(row['attempt_id'], []).append(row)
        self.raw = raw
        for key, attempts_ in raw.items():
            kind = self.definitions[key[3]]['kind']
            self.series[key] = {ident: self.reduce(rows, kind) for ident, rows in attempts_.items()}

    @staticmethod
    def success(attempt):
        return dict(attempt_id=attempt['id'], metric='outcome.success', value=attempt['status'] == 'successful',
                    state='computed', reason='', method='attempt status', operation='attempt', lower_bound=False,
                    numerator=int(attempt['status'] == 'successful'), denominator=1)

    @staticmethod
    def reduce(rows, kind):
        """One value for one attempt: the sum of counts, the median of durations, the pooled share of rates."""
        values = [float(row['value']) if type(row['value']) is bool else row['value'] for row in rows]
        low = any(row['lower_bound'] for row in rows)
        if len(values) == 1:
            return values[0], low
        if kind in SUM_KINDS:
            return sum(values), low
        if kind == 'rate' and all(row['denominator'] for row in rows):
            return sum(row['numerator'] for row in rows) / sum(row['denominator'] for row in rows), low
        return (statistics.fmean(values) if kind in MEAN_KINDS else statistics.median(values)), low


def center(kind):
    return statistics.fmean if kind in MEAN_KINDS else statistics.median


def aggregates(data):
    """Rows for each case and each suite. The population successful appears only when it differs from all."""
    rows, suites, differs = [], {}, set()
    for key in sorted(data.series):
        suite, case, variant, metric, state, method, operation = key
        definition, values = data.definitions[metric], data.series[key]
        good = {ident: value for ident, value in values.items() if data.by_id[ident]['status'] == 'successful'}
        if metric.startswith('outcome.'):
            good = values
        for population, chosen in (('all', values), ('successful', good)):
            place = (suite, variant, metric, state, method, operation, population)
            if len(chosen) != len(values):
                differs.add(place)
            if not chosen:
                continue
            numbers = [value for value, _ in chosen.values()]
            pooled = [item for ident in chosen for item in data.raw[key][ident]]
            middle, low = center(definition['kind'])(numbers), sum(low for _, low in chosen.values())
            suites.setdefault(place, {}).setdefault(data.groups[suite, case], []).append((middle, low, pooled))
            if population == 'successful' and len(good) == len(values):
                continue
            row = dict(level='case', suite=suite, case_id=case, variant=variant, metric=metric, state=state,
                       method=method, operation=operation, population=population, unit=definition['unit'],
                       value=middle, **describe(numbers), lower_bounds=low,
                       missing=data.missing.get((suite, case, variant, metric, operation), {}))
            if len(pooled) > len(numbers):
                row['operations'] = describe([float(item['value']) for item in pooled])
            rows.append(row)
    for place in sorted(suites):
        suite, variant, metric, state, method, operation, population = place
        if population == 'successful' and place not in differs:
            continue
        definition, groups = data.definitions[metric], suites[place]
        middle = center(definition['kind'])
        values = [middle([value for value, _, _ in items]) for items in groups.values()]
        interval = bootstrap(values, f'{data.seed}:{digest(place)}', middle)
        row = dict(level='suite', suite=suite, case_id=None, variant=variant, metric=metric, state=state, method=method,
                   operation=operation, population=population, unit=definition['unit'], value=middle(values),
                   **describe(values), cases=sum(map(len, groups.values())),
                   lower_bounds=sum(low for items in groups.values() for _, low, _ in items), interval=interval,
                   interval_reason='' if interval else f'{len(values)} task groups; the interval needs {MIN_GROUPS}')
        pooled = [item for items in groups.values() for _, _, part in items for item in part]
        if definition['kind'] == 'rate' and all(item['denominator'] for item in pooled):
            top, bottom = sum(item['numerator'] for item in pooled), sum(item['denominator'] for item in pooled)
            row['pooled'] = dict(numerator=top, denominator=bottom, value=top / bottom)
        rows.append(row)
    return rows


def absent(data):
    """Series that hold a missing value and no number in a case."""
    numbers = {key[:4] + (key[6],) for key in data.series}
    return [dict(suite=key[0], case_id=key[1], variant=key[2], metric=key[3], operation=key[4], reasons=reasons)
            for key, reasons in sorted(data.missing.items()) if key not in numbers]


def reliability(data):
    """First attempt, after retries, at least one of k and all of k. Each share keeps its counters."""
    cells = {}
    for row in data.attempts:
        if row['status'] in ATTEMPTED:
            cells.setdefault((row['suite'], row['variant']), {}).setdefault(row['case_id'], {}).setdefault(
                row['repetition'], []).append(row)
    result = []
    for (suite, variant), cases in sorted(cells.items()):
        first = [min(tries, key=lambda row: row['attempt'])['status'] == 'successful'
                 for repetitions in cases.values() for tries in repetitions.values()]
        after = [[any(row['status'] == 'successful' for row in tries) for tries in repetitions.values()]
                 for repetitions in cases.values()]
        flat, k = [value for values in after for value in values], max(map(len, after))
        full = [values for values in after if len(values) == k]
        for metric, good, total, unit, size in (
                ('outcome.first_attempt', sum(first), len(first), 'repetitions', None),
                ('outcome.after_retries', sum(flat), len(flat), 'repetitions', None),
                ('outcome.any_of_k', sum(map(any, full)), len(full), 'cases', k),
                ('outcome.all_of_k', sum(map(all, full)), len(full), 'cases', k)):
            result.append(dict(suite=suite, variant=variant, metric=metric, numerator=good, denominator=total,
                               counted=unit, k=size, value=good / total,
                               interval=wilson(good, total) if unit == 'cases' else None,
                               interval_method='Wilson score interval over cases' if unit == 'cases' else
                               'none: repetitions of one case are not independent'))
    return result


def efficiency(data):
    """Resource use of all attempts for each verified success, with the totals."""
    result = []
    for suite, variant in sorted({(row['suite'], row['variant']) for row in data.attempts}):
        rows = [row for row in data.attempts if (row['suite'], row['variant']) == (suite, variant)
                and row['status'] in ATTEMPTED]
        if not rows:
            continue
        good, idents = sum(row['status'] == 'successful' for row in rows), {row['id'] for row in rows}

        def total(*metrics):
            found = {}
            for row in data.observations:
                if row['attempt_id'] in idents and row['metric'] in metrics and row['state'] in ('observed', 'computed'):
                    found.setdefault(row['metric'], {}).setdefault(row['attempt_id'], []).append(row['value'])
            seen = set.intersection(*(set(found.get(name, ())) for name in metrics))
            return (sum(sum(map(sum, found.get(name, {}).values())) for name in metrics) if seen == idents else None,
                    len(seen))

        for metric, names, inverse in (('efficiency.time_per_success', ('time.run',), False),
                                       ('efficiency.cpu_per_success', ('cpu.total',), False),
                                       ('efficiency.success_per_cpu', ('cpu.total',), True),
                                       ('efficiency.tokens_per_success', ('tokens.input', 'tokens.output'), False)):
            amount, count = total(*names)
            reason = (f'{len(rows) - count} of {len(rows)} attempts hold no value of {" and ".join(names)}'
                      if amount is None else 'no attempt succeeded' if not good and not inverse else
                      'the total is 0' if inverse and not amount else '')
            result.append(dict(suite=suite, variant=variant, metric=metric, total=amount, successes=good,
                               attempts=len(rows), coverage=count / len(rows), reason=reason,
                               value=None if reason else good / amount if inverse else amount / good))
    return result


def success_of(data, suite, variant, cases):
    rows = [row for row in data.attempts if row['suite'] == suite and row['variant'] == variant
            and row['case_id'] in cases and row['status'] in ATTEMPTED]
    return [sum(row['status'] == 'successful' for row in rows), len(rows)]


def comparisons(data):
    """Matched pairs of each declared comparison. A refused pair stays as a row with its reason."""
    rows = []
    final = {}
    for row in data.attempts:
        key = row['suite'], row['case_id'], row['variant'], row['repetition']
        if key not in final or row['attempt'] > final[key]['attempt']:
            final[key] = row
    for suite, declared in sorted(data.run['suites'].items()):
        for spec in declared['comparisons']:
            sides = spec['baseline'], spec['candidate']
            cases = sorted({key[1] for key in final if key[0] == suite and key[2] in sides})
            for metric in dict.fromkeys(['outcome.success', *spec['metrics']]):
                rows += compare_metric(data, suite, spec, metric, sides, cases, final)
    return rows


def compare_metric(data, suite, spec, metric, sides, cases, final):
    definition = data.definitions.get(metric)
    common = dict(suite=suite, comparison=spec['id'], kind=spec['kind'], baseline_variant=sides[0],
                  candidate_variant=sides[1], metric=metric, **{'class': spec['comparison_class']})
    if definition is None:
        return [dict(common, level='suite', status='refused', reason='the metric dictionary has no such metric')]
    common.update(unit=definition['unit'], direction=definition['direction'])
    series = sorted({key[4:] for key in data.series if key[0] == suite and key[3] == metric and key[2] in sides})
    if not series:
        reasons = sorted({reason for key, found in data.missing.items() if key[0] == suite and key[3] == metric
                          and key[2] in sides for reason in found})
        return [dict(common, level='suite', status='refused',
                     reason='no value' + (': ' + '; '.join(reasons) if reasons else ''))]
    rows = []
    quality = metric.startswith('outcome.') or definition['kind'] in MEAN_KINDS
    for state, method, operation in series:
        shape = dict(common, state=state, method=method, operation=operation)
        groups, matched = {}, []
        for case in cases:
            left, right, refused = [], [], {}
            repetitions = sorted({key[3] for key in final if key[:2] == (suite, case) and key[2] in sides})
            values = [data.series.get((suite, case, side, metric, state, method, operation), {}) for side in sides]
            for repetition in repetitions:
                attempts = [final.get((suite, case, side, repetition)) for side in sides]
                reason = pair_problem(attempts, values, sides, quality)
                if reason:
                    refused[reason] = refused.get(reason, 0) + 1
                else:
                    left.append(values[0][attempts[0]['id']][0])
                    right.append(values[1][attempts[1]['id']][0])
            row = dict(shape, level='case', case_id=case, pairs=len(left), refused_pairs=refused,
                       reason='; '.join(f'{count} pairs: {reason}' for reason, count in refused.items()),
                       baseline_success=success_of(data, suite, sides[0], [case]),
                       candidate_success=success_of(data, suite, sides[1], [case]))
            if not left:
                rows.append(dict(row, status='refused'))
                continue
            middle = center(definition['kind'])
            result = change(middle(left), middle(right), definition['kind'], definition['direction'])
            result['difference'] = middle([b - a for a, b in zip(left, right)])
            rows.append(dict(row, status='matched', **result))
            groups.setdefault(data.groups[suite, case], []).append((result['baseline'], result['candidate'],
                                                                    result['difference']))
            matched.append(case)
        if groups:
            rows.append(summary_row(data, shape, definition, groups, matched, cases, sides, suite))
    return rows


def pair_problem(attempts, values, sides, quality):
    """Reason that refuses a pair, or an empty text. Costs compare successful pairs only."""
    for attempt, found, side in zip(attempts, values, sides):
        if attempt is None:
            return f'{side} has no attempt'
        if attempt['status'] not in ATTEMPTED:
            return f'{side} is {attempt["status"]}'
        if not quality and attempt['status'] != 'successful':
            return f'{side} did not succeed ({attempt["status"]})'
        if attempt['id'] not in found:
            return f'{side} has no value of this state and method'
    return ''


def summary_row(data, shape, definition, groups, matched, cases, sides, suite):
    """Result over the task groups, with the interval of the paired difference and the check of a claim."""
    middle = center(definition['kind'])
    columns = [middle([item[index] for item in items]) for index in range(3) for items in groups.values()]
    size = len(groups)
    left, right, differences = columns[:size], columns[size:2 * size], columns[2 * size:]
    result = change(middle(left), middle(right), definition['kind'], definition['direction'])
    result['difference'] = middle(differences)
    gain = result['difference'] if definition['direction'] == 'higher' else -result['difference']
    if definition['direction'] != 'none':
        result['effect'] = 'equal' if gain == 0 else 'better' if gain > 0 else 'worse'
    interval = bootstrap(differences, f'{data.seed}:{digest([shape, matched])}', middle)
    tried = {(row['case_id'], row['variant']) for row in data.attempts if row['suite'] == suite and row['status'] in ATTEMPTED}
    shared = [case for case in cases if all((case, side) in tried for side in sides)]
    success = [success_of(data, suite, side, shared) for side in sides]     # a case without a matched pair counts too
    rates = [good / count if count else 0 for good, count in success]
    disturbed = sum(row['disturbed'] for row in data.attempts if row['suite'] == suite and row['case_id'] in matched
                    and row['variant'] in sides)
    measured = definition['kind'] == 'duration' or definition['id'].startswith('cpu.')
    problem = ('the profile quick supports no claim' if data.run['options']['profile'] == 'quick' else
               f'{size} task groups; a claim needs {MIN_GROUPS}' if interval is None else
               'the interval holds 0' if interval[0] <= 0 <= interval[1] else
               'the candidate gives fewer correct results' if rates[1] < rates[0] and result.get('effect') != 'worse' else
               f'other work disturbed {disturbed} attempts' if measured and disturbed else
               'the values are not observed' if shape['state'] in ('estimated', 'simulated') else '')
    return dict(shape, level='suite', case_id=None, status='matched', pairs=size, task_groups=size,
                reason=f'{len(matched)} of {len(cases)} cases matched', **result,
                interval_low=interval and interval[0], interval_high=interval and interval[1],
                interval_method=f'percentile bootstrap of the paired difference over task groups, {RESAMPLES} resamples'
                if interval else None, disturbed_attempts=disturbed, baseline_success=success[0],
                candidate_success=success[1], claim='not supported' if problem else 'supported', claim_reason=problem)


def coverage(plan, attempts):
    """Status of the last attempt of each planned repetition."""
    last = {}
    for row in attempts:
        key = row['suite'], row['case_id'], row['variant'], row['repetition']
        if key not in last or row['attempt'] > last[key]['attempt']:
            last[key] = row
    rows = {}
    for item in plan:
        cell = rows.setdefault(item['suite'], dict(suite=item['suite'], planned=0, reasons={},
                                                   **{status: 0 for status in ATTEMPT_STATUSES}))
        row = last.get((item['suite'], item['case_id'], item['variant'], item['repetition']))
        status, reason = (row['status'], row['reason']) if row else ('incomplete', 'no attempt')
        cell['planned'] += 1
        cell[status] += 1
        if reason:
            reasons = cell['reasons'].setdefault(status, {})
            reasons[reason] = reasons.get(reason, 0) + 1
    return [Coverage(**rows[name]) for name in sorted(rows)]


def summarize(run, plan, cases, attempts, observations, definitions):
    """Content of metrics.json."""
    data = Data(run, cases, attempts, observations, definitions)
    retries = [row for row in attempts if row['attempt'] > 1]
    return dict(
        schema_version=run['schema_version'],
        method=dict(confidence=CONFIDENCE, resamples=RESAMPLES, minimum_task_groups=MIN_GROUPS,
                    minimum_values_for_percentile_95=MIN_TAIL,
                    interval='percentile bootstrap over task groups; it assumes independent task groups',
                    spread='third quartile - first quartile',
                    order='seeded shuffle of the cases for each repetition; rotation of the variants',
                    weights='each task group has the weight 1'),
        definitions=definitions, aggregates=aggregates(data), missing=absent(data), reliability=reliability(data),
        efficiency=efficiency(data), comparisons=comparisons(data), retries=len(retries),
        coverage=[row.to_json() for row in coverage(plan, attempts)])


def comparison_csv(rows):
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, CSV_COLUMNS, extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({name: '/'.join(map(str, value)) if isinstance(value, list) else value
                         for name, value in row.items()})
    return stream.getvalue()


def load_inputs(folder):
    """Arguments of summarize from the files of a run."""
    from .runner import read_lines
    from .suite import METRICS, load_metrics

    folder = Path(folder)
    run = json.loads((folder / RUN_FILES['run']).read_text(encoding='utf-8'))
    plan = json.loads((folder / RUN_FILES['plan']).read_text(encoding='utf-8'))
    saved = folder / RUN_FILES['metrics']
    if saved.is_file():      # a saved run keeps the definitions of its time
        definitions = json.loads(saved.read_text(encoding='utf-8'))['definitions']
    else:
        core = [row.to_json() for row in load_metrics(METRICS / 'core.json')]
        known = {row['id'] for row in core}
        definitions = core + [row for item in run['suites'].values() for row in item['metrics'] if row['id'] not in known]
    return run, plan, *(read_lines(folder / RUN_FILES[name]) for name in ('cases', 'attempts', 'observations')), definitions


def write_summary(folder):
    from .runner import write, write_json

    value = summarize(*load_inputs(folder))
    write_json(Path(folder) / RUN_FILES['metrics'], value)
    write(Path(folder) / RUN_FILES['comparisons'], comparison_csv(value['comparisons']))
    return value

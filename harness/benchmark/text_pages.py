"""Text renderer of the core: the Markdown pages of a run without charts. Other renderers replace these pages."""
from .renderer import Renderer

DISCLOSURE = ('> The Engineering Skills project authors designed and maintain this benchmark to evaluate their own '
              'software. They selected the tasks, baselines and scoring methods. These results describe the versions, '
              'data, settings and hardware shown here. Other users can inspect the cases, run the benchmark and report '
              'different results.')


def show(value):
    if value is None:
        return 'not available'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    return f'{value:.4g}' if isinstance(value, float) else str(value)


def cell(value):
    return show(value).replace('|', '\\|').replace('\n', ' ')


def table(columns, rows):
    return '\n'.join(['| ' + ' | '.join(columns) + ' |', '|' + '---|' * len(columns),
                      *('| ' + ' | '.join(map(cell, row)) + ' |' for row in rows)]) + '\n'


def share(pair):
    return f'{pair[0]} of {pair[1]}' if pair else 'not available'


def relative(row):
    if row.get('speedup') is not None:
        return f'speedup {row["speedup"]:.3g}'
    if row.get('percent_reduction') is not None:
        return f'{row["percent_reduction"]:.3g}% reduction'
    if row.get('percentage_points') is not None:
        return f'{row["percentage_points"]:+.3g} percentage points'
    return 'not applicable'


def interval(row):
    return f'{row["interval_low"]:.3g} to {row["interval_high"]:.3g}' if row.get('interval_low') is not None else 'none'


def facts(value, name=''):
    """Flat rows of a nested record."""
    if isinstance(value, dict):
        return [row for key, item in value.items() for row in facts(item, f'{name}.{key}' if name else str(key))]
    if isinstance(value, list) and any(isinstance(item, dict) for item in value):
        return [row for index, item in enumerate(value, 1) for row in facts(item, f'{name} {index}')]
    return [(name, ', '.join(map(show, value)) if isinstance(value, list) else value)]


def readme(run):
    info, metrics = run.json('run'), run.json('metrics')
    revision, options = info['revision'], info['options']
    parts = ['# Benchmark run\n', DISCLOSURE + '\n']
    if options['profile'] == 'quick':
        parts.append('**The profile `quick` checks the installation. Its values support no claim about performance.**\n')
    if info['state'] != 'complete':
        parts.append(f'**This run is {info["state"]}. Continue it with `eng_sk benchmark --resume {run.folder.name}`.**\n')
    parts.append(table(('Fact', 'Value'), [
        ('Run', run.folder.name), ('State', info['state']), ('Operator role', options['role']),
        ('Profile', options['profile']), ('Seed', options['seed']), ('Start (UTC)', info['created_utc']),
        ('Package version', revision['package_version']), ('Commit', revision['commit']),
        ('Files with local changes', revision['local_changes']), ('Source digest', revision['source_digest'])]))
    counts = ('planned', 'successful', 'failed', 'error', 'timeout', 'incomplete', 'unsupported', 'excluded')
    parts += ['## Coverage\n', table(('Suite', *(name.capitalize() for name in counts)),
                                     [(row['suite'], *(row[name] for name in counts)) for row in metrics['coverage']])]
    if info['problems']:
        parts += ['Suites with a problem:\n', table(('Suite or module', 'Problem'), sorted(info['problems'].items()))]
    summary = [row for row in metrics['comparisons'] if row['level'] == 'suite']
    parts.append('## Comparisons\n')
    parts.append(table(
        ('Suite', 'Comparison', 'Metric', 'Better when', 'Baseline', 'Candidate', 'Unit', 'Paired difference', 'Relative',
         '95% interval of the difference', 'Task groups', 'Correct: baseline', 'Correct: candidate', 'Claim'),
        [(row['suite'], row['comparison'], row['metric'], row['direction'], row['baseline'], row['candidate'], row['unit'],
          row['difference'], relative(row), interval(row), row['task_groups'], share(row['baseline_success']),
          share(row['candidate_success']), row['claim'] + (f': {row["claim_reason"]}' if row['claim_reason'] else ''))
         for row in summary if row['status'] == 'matched']) if any(row['status'] == 'matched' for row in summary)
        else 'This run holds no matched comparison.\n')
    refused = [(row['suite'], row['comparison'], row['metric'], row.get('case_id') or 'all', row['reason'])
               for row in metrics['comparisons'] if row['status'] == 'refused']
    if refused:
        parts += ['Refused comparisons:\n', table(('Suite', 'Comparison', 'Metric', 'Case', 'Reason'), refused)]
    parts += ['## Reliability\n', table(
        ('Suite', 'Variant', 'Measure', 'Count', 'Of', 'Counted', 'k'),
        [(row['suite'], row['variant'], row['metric'], row['numerator'], row['denominator'], row['counted'],
          row['k'] or 'not applicable') for row in metrics['reliability']])]
    disturbed = sum(row.disturbed for row in run.attempts)
    parts.append(f'Other work on the computer could distort the times of {disturbed} of {len(run.attempts)} attempts.\n')
    if info['kb_statistics']:
        parts.append(f'Knowledge base statistics: {info["kb_statistics"]}.\n')
    names = [('failures.md', 'Failures'), ('system.md', 'Computer and instruments'), ('methodology.md', 'Method'),
             ('reproduce.md', 'Reproduction'), ('metrics.json', 'Aggregates'), ('comparisons.csv', 'Comparison rows'),
             ('observations.jsonl', 'Raw observations'), ('kb/summary.md', 'Knowledge base statistics'),
             ('BIBLIOGRAPHY.md', 'Bibliography')]
    made = {'failures.md', 'system.md', 'methodology.md', 'reproduce.md'}
    parts += ['## Files\n', ''.join(f'- [{title}]({name})\n' for name, title in names
                                    if name in made or (run.folder / name).is_file()
                                    or name == 'kb/summary.md' and run.path('kb_statistics').is_file())]
    return '\n'.join(parts)


def failures(run):
    rows, status = run.failures, {row.id: row.status for row in run.attempts}
    parts = ['# Failures\n', DISCLOSURE + '\n',
             f'{len(rows)} failure records. Attempts without a result: '
             f'{sum(value in ("incomplete", "unsupported", "excluded") for value in status.values())}.\n']
    for number, row in enumerate(rows, 1):
        parts.append(f'## {number}. {row.suite}: {row.case_id}, variant {row.variant}\n')
        parts.append(''.join(f'- {name}: {show(value)}\n' for name, value in (
            ('Kind', row.kind), ('Severity', row.severity), ('Protected state changed', row.protected_state),
            ('Summary', row.summary), ('Consequence', row.consequence or 'not stated'), ('Expected', row.expected),
            ('Observed', row.observed), ('Recovery', row.recovery or 'not stated'),
            ('Attempt', f'`{row.attempt_id}` ({status[row.attempt_id]})'), ('Reproduction', f'`{row.reproduce}`')))
            + (f'- Evidence: [{row.evidence}]({row.evidence})\n' if row.evidence else ''))
    gaps = [(row.id, row.status, row.reason) for row in run.attempts
            if row.status in ('incomplete', 'unsupported', 'excluded')]
    if gaps:
        parts += ['## Attempts without a result\n', table(('Attempt', 'State', 'Reason'), gaps)]
    return '\n'.join(parts)


def system(run):
    info = run.json('run')
    parts = ['# Computer and instruments\n', table(('Fact', 'Value'), facts(run.json('system'))),
             '## Load average\n', table(('Session start', 'Session end', 'Load before', 'Load after'), [
                 (row['started_utc'], row.get('ended_utc'), row['load'] and row['load'][0],
                  row.get('load_after') and row['load_after'][0]) for row in info['sessions']]),
             f'The runner samples the memory of a process tree each {info["sample_interval_s"]:g} s.\n']
    if info['interruptions']:
        parts += ['## Interruptions\n', table(('Attempt', 'Reason', 'Time (UTC)', 'Used seconds'), [
            (row['attempt_id'], row['reason'], row['at'], row['used_s']) for row in info['interruptions']])]
    return '\n'.join(parts)


def methodology(run):
    info, metrics = run.json('run'), run.json('metrics')
    method = metrics['method']
    parts = ['# Method\n', DISCLOSURE + '\n', '## Protocol\n', ''.join(f'- {line}\n' for line in (
        'Each attempt runs in a new process. A second process scores the saved output.',
        f'Order: {method["order"]}.',
        'Warm-up runs come before the measured run in the same process. The benchmark never clears the cache of the '
        'operating system and makes no claim on cold storage.',
        'A timeout gives a lower bound for the time and counts as no success.',
        'A comparison of costs uses the pairs in which both variants succeed. The success counts of all attempts stand '
        'beside it.',
        f'Interval: {method["interval"]}, {method["resamples"]} resamples, confidence {method["confidence"]:g}. It needs '
        f'{method["minimum_task_groups"]} task groups.',
        f'Spread: {method["spread"]}. The 95th percentile needs {method["minimum_values_for_percentile_95"]} values.',
        'Percent reduction = 100 x (baseline - candidate) / baseline, for a positive baseline and a lower-is-better '
        'metric. Speedup = baseline time / candidate time. A rate difference stands in percentage points.',
        *([] if any(row['case']['kind'] == 'human' for row in run.cases) else
          ['No person rated a result of this run, so human quality is not measured.']),
        'An attempt has the mark disturbed when the load average of one minute, minus the workers of the benchmark, is '
        'above half of the logical cores, or when attempts run at the same time.')),
        '## Suites\n', table(('Suite', 'Question', 'Version', 'Repetitions', 'Warm-up runs'), [
            (name, row['question'], row['version'], row['repetitions'], row['warmups'])
            for name, row in info['suites'].items()]),
        '## Cases\n', table(('Suite', 'Case', 'Purpose', 'Scoring', 'Kind', 'Cohort', 'Split', 'Source', 'License'), [
            (row['suite'], row['case']['id'], row['case']['purpose'], row['case']['scoring'], row['case']['kind'],
             row['case']['cohort'], row['case']['split'], row['case']['source']['title'], row['case']['source']['license'])
            for row in run.cases]), '## Metrics\n']
    for row in metrics['definitions']:
        parts.append(f'### {row["id"]}\n')
        parts.append(''.join(f'- {name.replace("_", " ").capitalize()}: {value}\n' for name, value in row.items()
                             if name != 'id' and value != ''))
    return '\n'.join(parts)


def reproduction(run):
    from .runner import reproduce

    info = run.json('run')
    command = reproduce(info['options'])
    revision = info['revision']
    return '\n'.join([
        '# Reproduction\n', f'1. Use package version {revision["package_version"]}'
        + (f' at commit `{revision["commit"]}`' if revision['commit'] else '') + '.\n'
        f'2. Compare the source digest: `{revision["source_digest"]}`. '
        f'{show(revision["local_changes"])} files had local changes.\n'
        '3. Run the command from the project folder. It needs no account, model, network or private database.\n',
        f'```sh\n{command}\n```\n', 'The equivalent command in a checkout:\n',
        f'```sh\n{command.replace("eng_sk benchmark", "uv run --offline --no-sync python -B scripts/eng_sk.py benchmark")}\n```\n',
        'Check a saved run and compare it with a second one:\n',
        f'```sh\neng_sk benchmark --verify {run.folder.name}\neng_sk benchmark --compare {run.folder.name} SECOND_RUN\n```\n',
        'Expected agreement: the outcomes of deterministic cases and all counts. Times, processor time and memory vary '
        'with the computer and its load.\n'])


class Text(Renderer):
    id, order = 'text', 0

    def render(self, run):
        if run.json('metrics') is None:     # the report renderer still writes its pages with the reason of each gap
            return {}
        pages = {'README.md': readme(run), 'failures.md': failures(run), 'system.md': system(run),
                 'methodology.md': methodology(run), 'reproduce.md': reproduction(run)}
        saved = run.json('kb_statistics')
        if saved:
            from .kb import summary
            pages['kb/summary.md'] = summary(saved)
        return pages


RENDERERS = [Text()]

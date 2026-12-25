"""Content of each page of one view (view.py). doc.py writes a page as Markdown or as HTML source of Jekyll.

No page drops a row. A missing value shows its reason. Every page carries the disclosure.
"""
import statistics

from ..model import ATTEMPTED
from ..text_pages import DISCLOSURE, facts
from ..text_pages import relative as core_relative
from . import charts
from .doc import Code, Link, Page, show
from .view import REPEATS, ROLES, largest, matched, relative_change, totals

TITLES = {'index': 'Benchmark run', 'comparison': 'Comparison', 'failures': 'Failure register',
          'kb': 'Knowledge base statistics', 'methodology': 'Methodology', 'metrics': 'Metric dictionary',
          'cases': 'Case catalog', 'system': 'Computer and instruments', 'bibliography': 'Bibliography',
          'reproduce': 'Reproduction'}
QUOTE = DISCLOSURE.removeprefix('> ')
RUNNER_METRICS = ('time.', 'cpu.', 'memory.', 'io.')
CHECKOUT = 'uv run --offline --no-sync python -B scripts/eng_sk.py benchmark'
SIGN = {'better': '+ better', 'worse': '- worse', 'equal': '= equal', 'none': 'no preferred direction'}


def relative(row):
    """The relative figure of the core. A negative reduction of a cost reads as an increase."""
    if row.get('speedup') is None and (row.get('percent_reduction') or 0) < 0:
        return f'{-row["percent_reduction"]:.3g}% increase'
    return core_relative(row)


def new(view, key, title=None):
    page = Page(key, title or TITLES[key])
    page.heading(page.title, 1)
    page.text('Run ', Code(view['name']))
    page.quote(QUOTE)
    if view['options'].get('profile') == 'quick':
        page.text('The profile quick checks the installation. Its values support no claim about performance.')
    if view['info'].get('state') not in (None, 'complete'):
        page.text(f'This run is {view["info"]["state"]}. Continue it with ', Code(f'eng_sk benchmark --resume {view["name"]}'), '.')
    return page


def case_link(suite, case):
    return Link(f'{suite}:{case}', 'cases', f'case-{suite}-{case}')


def metric_link(ident):
    return Link(ident, 'metrics', f'metric-{ident}')


def same(row, other):
    return all(row.get(name) == other.get(name) for name in ('suite', 'comparison', 'metric', 'state', 'method', 'operation'))


def supporting(view, row):
    """Every case of a suite row."""
    return [case_link(row['suite'], item['case_id']) for item in matched(view, 'case') if same(item, row)] or ['none']


def interval(row):
    if row.get('interval_low') is not None:
        return f'{show(row["interval_low"])} to {show(row["interval_high"])}'
    return 'none'


def row_text(row):
    return (f'{row["suite"]}, {row["comparison"]}, {row["metric"]} (operation {row["operation"]}): '
            f'{row["baseline_variant"]} {show(row["baseline"])} to {row["candidate_variant"]} {show(row["candidate"])} '
            f'{row["unit"]}, {relative(row)}. Class: {row["class"]}. Claim: {row["claim"]}'
            + (f' ({row["claim_reason"]})' if row.get('claim_reason') else '') + '.')


def questions(view):
    return [f'{name}: {item["question"]}' for name, item in view['suites'].items()]


def split_success(view):
    """Accepted results of the variants that are only a baseline, and of the other variants."""
    only = {(suite, ident) for suite in view['suites'] for ident, baseline in variants(view, suite) if baseline}
    text = []
    for title, chosen in (('Variants of the product and of the compared methods', False), ('Variants that are only a baseline', True)):
        states = [row['status'] for row in view['attempts'] if row['status'] in ATTEMPTED
                  and ((row['suite'], row['variant']) in only) == chosen]
        text.append(f'{title}: {states.count("successful")} of {len(states)} accepted.')
    return ' '.join(text)


def answer(view):
    count, rows = totals(view), matched(view)
    supported = [row for row in rows if row.get('claim') == 'supported']
    return (f'{count["successful"]} of {count["attempted"]} attempted executions gave an accepted result; '
            f'{count["planned"]} executions were planned. {split_success(view)} {len(supported)} of {len(rows)} comparison '
            f'rows of the suites hold a supported claim: {sum(row["effect"] == "better" for row in supported)} better and '
            f'{sum(row["effect"] == "worse" for row in supported)} worse.')


def benefit(view, effect):
    """One sentence and the supporting row for the largest benefit (better) or regression (worse)."""
    row, count, supported = largest(view, effect)
    if row is None:
        return f'No comparison row of a suite shows a {"benefit" if effect == "better" else "regression"}.', None
    change = relative_change(row)
    size = 'relative change not defined for a baseline of 0' if change is None else f'relative change {show(100 * change)} %'
    text = f'{row_text(row)} {size[0].upper()}{size[1:]}. {count} rows are {effect}; {supported} of them are supported.'
    open_rows = [item for item in matched(view) if item['effect'] == effect and item.get('claim') != 'supported'
                 and relative_change(item) is not None]
    if supported and open_rows:     # a row without a supported claim can hold a larger change, for example a time under load
        most = max(open_rows, key=relative_change)
        text += (f' Largest relative change among the rows without a supported claim: {row_text(most)} Relative change '
                 f'{show(100 * relative_change(most))} %.')
    return text, row


def trade_offs(view):
    """One line for each declared comparison: correct results beside the better and the worse metrics."""
    lines = []
    for row in matched(view):
        if row['metric'] != 'outcome.success':
            continue
        others = [item for item in matched(view) if item['suite'] == row['suite']
                  and item['comparison'] == row['comparison'] and item['metric'] != 'outcome.success']
        named = {effect: ', '.join(sorted({item['metric'] for item in others if item['effect'] == effect})) or 'none'
                 for effect in ('better', 'worse')}
        good, bad = row['baseline_success'], row['candidate_success']
        lines.append(f'{row["suite"]}, {row["comparison"]}: accepted results {row["baseline_variant"]} {good[0]} of {good[1]}, '
                     f'{row["candidate_variant"]} {bad[0]} of {bad[1]}. Better: {named["better"]}. Worse: {named["worse"]}.')
    return lines or ['No matched comparison exists, so no trade-off is measured.']


def incomplete(view):
    count = totals(view)
    lines = [f'{name}: {count[name]} of {count["planned"]} planned executions'
             for name in REPEATS[2:] if count[name]]
    refused = sum(row['status'] == 'refused' for row in view['comparisons'])
    if refused:
        lines.append(f'{refused} comparison rows are refused; the comparison page gives each reason')
    disturbed = sum(bool(row.get('disturbed')) for row in view['attempts'])
    if disturbed:
        lines.append(f'Other work on the computer disturbed {disturbed} of {len(view["attempts"])} executions. Their times '
                     'can hold the effect of that work, and a time difference with such an execution is no supported claim')
    lines += [f'Problem of {name}: {text}' for name, text in sorted(view['problems'].items())]
    if not count['planned']:
        lines.append('The run holds no planned execution')
    if view['excluded']['cases']:
        lines.append(f'This public page leaves out {view["excluded"]["suites"]} suites and {view["excluded"]["cases"]} cases '
                     'that are not public')
    if view['external'].get('status') == 'incomplete':
        lines.append(f'External comparison incomplete: {view["external"].get("reason", "no reason recorded")}')
    if not any(row['kind'] == 'human' for row in view['cases']):
        lines.append('No person rated a result, so human quality is not measured')
    return lines or ['Every planned execution has a result']


def identity(view):
    hardware, system = view['system']['hardware'], view['system']
    memory = hardware.get('memory_bytes')
    revision = view['revision']
    return [('Run', view['name']), ('Run date (UTC)', view['info'].get('created_utc')), ('State', view['info'].get('state')),
            ('Operator role', view['options'].get('role')), ('Profile', view['options'].get('profile')),
            ('Seed', view['options'].get('seed')), ('Package version', revision.get('package_version')),
            ('Commit', revision.get('commit')), ('Files with local changes', revision.get('local_changes')),
            ('System', f'{show(system.get("system"))} {show(system.get("version"))}, {show(system.get("architecture"))}'),
            ('Processor', f'{show(hardware.get("processor"))}, {show(hardware.get("logical_cores"))} logical cores'),
            ('Memory', None if memory is None else f'{memory / 2 ** 30:.1f} GiB'),
            ('Workload', f'suites: {len(view["suites"])}, cases: {len(view["cases"])}, planned executions: {totals(view)["planned"]}')]


def coverage_table(page, view):
    page.table('Coverage by suite', ['Suite', *(name.capitalize() for name in REPEATS)],
               [[row['suite'], *(row.get(name, 0) for name in REPEATS)] for row in view['coverage']],
               'the run holds no coverage record')


def front(page, view):
    """The first screen: question, answer, identity, coverage and the command."""
    page.heading('Question')
    if view['suites']:
        page.items(questions(view))
    else:
        page.text('The run holds no suite.')
    page.heading('Result')
    page.text(answer(view))
    page.text(ROLES.get(view['options'].get('role'), ROLES['not stated']))
    page.table('Run', ['Fact', 'Value'], identity(view))
    coverage_table(page, view)
    page.heading('Reproduce')
    page.command(view['command'])
    page.text(Link('All reproduction steps', 'reproduce'))


def index(view):
    page = new(view, 'index')
    front(page, view)
    for effect, title in (('better', 'Largest benefit'), ('worse', 'Largest regression')):
        page.heading(title)
        text, row = benefit(view, effect)
        page.text(text)
        if row:
            page.text('Supporting cases: ', *join(supporting(view, row)))
    page.text('Rule of selection: a supported claim comes first. Then the row with the largest value of '
              '|candidate - baseline| / |baseline|. The comparison page lists every row.')
    page.heading('Quality trade-off')
    page.items(trade_offs(view))
    page.heading('Incomplete coverage')
    page.items(incomplete(view))
    page.heading('Pages')
    page.items([Link(TITLES[key], key) for key in ('comparison', 'failures', 'kb', 'methodology', 'metrics', 'cases', 'system',
                                                  'bibliography', 'reproduce') if key != 'kb' or view['kb']])
    if not view['kb']:
        page.text(f'Knowledge base statistics: {view["kb_note"]}')
    return page


def join(parts):
    result = []
    for number, part in enumerate(parts):
        result += [', ', part] if number else [part]
    return result


# Two narrow tables show one set of rows: the values first, then the evidence of each value.
VALUE_COLUMNS = ['Metric', 'Baseline', 'Candidate', 'Unit', 'Difference', 'Relative', 'Better when', 'Effect', 'Comparison']
EVIDENCE_COLUMNS = ['Metric', 'Comparison', '95% interval of the difference', 'Pairs', 'Correct: baseline',
                    'Correct: candidate', 'Claim', 'Class', 'Operation and method']


def value_row(row):
    return [metric_link(row['metric']), f'{row["baseline_variant"]}: {show(row["baseline"])}',
            f'{row["candidate_variant"]}: {show(row["candidate"])}', row['unit'], row['difference'], relative(row),
            {'lower': 'lower', 'higher': 'higher'}.get(row['direction'], 'none'), SIGN.get(row['effect'], row['effect']),
            row['comparison']]


def cited(view, source, label=None):
    """Link of a source that the bibliography holds. Another source is text: the bibliography has no entry for it."""
    known = any(row['id'] == source for row in view['sources'])
    return Link(label or source, 'bibliography', f'source-{source}') if known else source


def evidence_row(view, row):
    definition = next((item for item in view['definitions'] if item['id'] == row['metric']), {})
    source = definition.get('source')
    good, bad = row['baseline_success'], row['candidate_success']
    return [metric_link(row['metric']), row['comparison'], interval(row), row['pairs'], f'{good[0]} of {good[1]}',
            f'{bad[0]} of {bad[1]}',
            row.get('claim', 'case value') + (f': {row["claim_reason"]}' if row.get('claim_reason') else ''),
            [row['class']] + ([cited(view, source, 'source')] if source else []),
            f'{row["operation"]}, {row["method"] or "no method"}, {row["state"]}']


def used_metrics(view):
    idents = {row['metric'] for row in view['comparisons']}
    return [row for row in view['definitions'] if row['id'] in idents]


def series(view, suite, metric, level='suite'):
    return [row for row in view['aggregates'] if row['suite'] == suite and row['metric'] == metric
            and row['level'] == level and row['population'] == 'all']


def reasons(view, suite, metric, variant):
    found = sorted({reason for row in view['missing'] if (row['suite'], row['metric'], row['variant'])
                    == (suite, metric, variant) for reason in row['reasons']})
    return '; '.join(found) or 'no attempt recorded this metric'


def variants(view, suite):
    declared = view['suites'][suite]
    left = {row['baseline'] for row in declared['comparisons']}
    return [(row['id'], row['id'] in left - {item['candidate'] for item in declared['comparisons']})
            for row in declared['variants']]


def label(view, suite, ident):
    """Title of a variant with its identifier: the direct label of a chart."""
    title = next((row.get('title') for row in view['suites'][suite]['variants'] if row['id'] == ident), None)
    return f'{title} [{ident}]' if title and title.lower() != ident else ident


def qualifier(rows):
    """Name the method and state only when one variant holds several series."""
    several = len({(row['state'], row['method'], row['operation']) for row in rows}) > 1
    return lambda row: f' [{row["operation"]}, {row["method"]}, {row["state"]}]' if several else ''


def panel(view, suite, metric, title, direction, unit):
    rows, found = series(view, suite, metric), []
    mark = qualifier(rows)
    for ident, baseline in variants(view, suite):
        values = [row for row in rows if row['variant'] == ident]
        found += [dict(label=label(view, suite, ident) + mark(row), value=row['value'], baseline=baseline,
                       note=f'{row["cases"]} cases, {row["n"]} task groups') for row in values]
        if not values:
            found.append(dict(label=label(view, suite, ident), value=None, baseline=baseline, note=reasons(view, suite, metric, ident)))
    return dict(title=title, unit=unit, direction=direction, rows=found)


def quality_panel(view, suite):
    rows = []
    for ident, baseline in variants(view, suite):
        row = next((item for item in view['reliability'] if (item['suite'], item['variant'], item['metric'])
                    == (suite, ident, 'outcome.after_retries')), None)
        rows.append(dict(label=label(view, suite, ident), baseline=baseline, value=row and row['value'],
                         note=f'{row["numerator"]} of {row["denominator"]}' if row else 'no attempted execution'))
    return dict(title='Accepted results', unit='share', direction='higher', rows=rows)


def size_panels(view, suite):
    """Corpus size of each case and the memory of each case and variant."""
    cases = [row for row in view['cases'] if row['suite'] == suite and row['size']]
    keys = sorted({key for row in cases for key, value in row['size'].items() if type(value) in (int, float)})
    panels = [dict(title=f'Corpus size: {key}', unit=key, direction='none',
                   rows=[dict(label=row['id'], value=row['size'].get(key)) for row in cases]) for key in keys]
    if panels:
        found = {(row['case_id'], row['variant']): row['value']
                 for row in series(view, suite, 'memory.peak_tree', 'case')}
        panels.append(dict(title='Peak memory of the process tree', unit='bytes', direction='lower', rows=[
            dict(label=f'{row["id"]}, {ident}', value=found.get((row['id'], ident)), baseline=baseline,
                 note='' if (row['id'], ident) in found else 'no value') for row in cases
            for ident, baseline in variants(view, suite) if ident in row['variants']]))
    return panels


def attempt_panels(view, suite):
    names = (('outcome.first_attempt', 'First attempt'), ('outcome.after_retries', 'After retries'),
             ('outcome.any_of_k', 'At least one of k'), ('outcome.all_of_k', 'All of k'))
    return [dict(title=title, unit='share', direction='higher', rows=[
        dict(label=label(view, suite, ident), baseline=baseline, value=row and row['value'],
             note=f'{row["numerator"]} of {row["denominator"]} {row["counted"]}'
             + (f', k = {row["k"]}' if row['k'] else '') if row else 'no attempted execution')
        for ident, baseline in variants(view, suite)
        for row in [next((item for item in view['reliability'] if (item['suite'], item['variant'], item['metric'])
                          == (suite, ident, metric)), None)]]) for metric, title in names]


def figure(page, drawings, name, title, panels):
    """A chart and the table behind it. Without any value the table alone states each reason."""
    if any(row['value'] is not None for panel in panels for row in panel['rows']):
        drawings[name], description = charts.bars(title, panels)
        page.chart(name, f'{title}. {description}')
    else:
        page.text(f'No chart of {title}: the run holds no value. The table gives each reason.')
    page.table(f'Values of: {title}', ['Measure', 'Label', 'Value', 'Unit', 'Note'], [
        [panel['title'], row['label'] + (' (baseline)' if row.get('baseline') else ''), row['value'], panel['unit'],
         row.get('note', '')] for panel in panels for row in panel['rows']])


def trade_off_figures(view, page, drawings):
    for suite in view['suites']:
        page.heading(f'Trade-offs of {suite}', 3)
        time = panel(view, suite, 'time.run', 'Elapsed time', 'lower', 's')
        quality = quality_panel(view, suite)
        figure(page, drawings, f'{suite}-quality-time.svg', f'{suite}: quality and time', [quality, time])
        figure(page, drawings, f'{suite}-tokens-quality.svg', f'{suite}: tokens and quality', [
            panel(view, suite, 'tokens.input', 'Input tokens', 'lower', 'tokens'),
            panel(view, suite, 'tokens.output', 'Output tokens', 'lower', 'tokens'), quality])
        figure(page, drawings, f'{suite}-cpu-time.svg', f'{suite}: processor time and elapsed time', [
            panel(view, suite, 'cpu.total', 'Processor time', 'lower', 'CPU s'), time])
        sizes = size_panels(view, suite)
        if sizes:
            figure(page, drawings, f'{suite}-memory-size.svg', f'{suite}: memory and corpus size', sizes)
        else:
            page.text(f'No chart of memory and corpus size for {suite}: no case declares a size.')
        figure(page, drawings, f'{suite}-attempts.svg', f'{suite}: success and attempts', attempt_panels(view, suite))


def distributions(view, page, drawings):
    by_id = {row['id']: row for row in view['attempts']}
    for metric, title, unit in (('time.run', 'elapsed time', 's'), ('memory.peak_tree', 'peak memory', 'bytes')):
        values = {}
        for row in view['observations']:
            attempt = by_id.get(row['attempt_id'])
            if attempt and row['metric'] == metric and type(row['value']) in (int, float):
                key = attempt['suite'], attempt['case_id'], attempt['variant'], row['state'], row['method']
                values.setdefault(key, []).append((row['value'], row['lower_bound']))
        for suite in view['suites']:
            rows = [dict(label=f'{case}, {variant} [{method}, {state}]', values=found,
                         median=statistics.median(value for value, _ in found))
                    for (name, case, variant, state, method), found in sorted(values.items()) if name == suite]
            if rows:
                name = f'{suite}-{metric.replace(".", "-")}-distribution.svg'
                drawings[name], description = charts.strips(f'{suite}: distribution of {title}', unit, 'lower', rows)
                page.chart(name, f'{suite}: distribution of {title}. {description}')
            stats = [row for row in series(view, suite, metric, 'case')]
            page.table(f'{suite}: spread of {title} for each case', [
                'Case', 'Variant', 'Method', 'n', 'Median', 'Quartile 1', 'Quartile 3', 'Minimum', 'Maximum',
                '95th percentile', 'Lower bounds'], [
                [case_link(suite, row['case_id']), row['variant'], row['method'], row['n'], row['median'],
                 row['quartile_1'], row['quartile_3'], row['minimum'], row['maximum'], row['percentile_95'],
                 row['lower_bounds']] for row in stats], 'no value')


def regressions(view, page):
    worse = [row for level in ('suite', 'case') for row in matched(view, level) if row['effect'] == 'worse']
    page.table('Regressions of suites and cases', ['Level', 'Suite', 'Case', 'Comparison', 'Metric', 'Baseline', 'Candidate',
                                                   'Unit', 'Relative'], [
        [row['level'], row['suite'], case_link(row['suite'], row['case_id']) if row['case_id'] else 'all', row['comparison'],
         metric_link(row['metric']), row['baseline'], row['candidate'], row['unit'], relative(row)] for row in worse],
        'no matched row is worse')


def refusals(view, page):
    page.table('Refused comparisons', ['Suite', 'Comparison', 'Metric', 'Case', 'Reason'], [
        [row['suite'], row['comparison'], row['metric'], row.get('case_id') or 'all', row['reason']]
        for row in view['comparisons'] if row['status'] == 'refused'], 'none')


KB_COUNTS = ('documents', 'original_digests', 'passages', 'statements', 'rules', 'word_index_bytes', 'vector_index_bytes')


def kb_rows(view):
    """(alias, state, revision, counts, ratios) of each collection, from the full result or from its projection."""
    saved = view['kb']
    if view['public']:
        return [(alias, item['state'], item.get('revision'), item.get('counts', {}), item.get('ratios', {}))
                for alias, item in saved['collections'].items()]
    rows = []
    for row in saved['collections']:
        store = saved['stores'].get(row.get('store'), {})
        rows.append((row['alias'], row['state'], store.get('revision'), store.get('metrics', {}), store.get('ratios', {})))
    return rows


def knowledge(view, page):
    if not view['kb']:
        page.text(f'Knowledge base statistics: {view["kb_note"]}')
    else:
        page.table('Collections: sources, evidence and index size', ['Collection', 'State', 'Data revision', *KB_COUNTS], [
            [alias, state, revision, *((counts.get(name) or {}).get('value') for name in KB_COUNTS)]
            for alias, state, revision, counts, _ in kb_rows(view)], 'no collection')
        page.table('Evidence coverage', ['Collection', 'Ratio', 'Numerator', 'Denominator', 'Value'], [
            [alias, name, row.get('numerator_value'), row.get('denominator_value'), row.get('value')]
            for alias, _, _, _, ratios in kb_rows(view) for name, row in ratios.items()], 'no ratio')
    success = {(row['suite'], row['case_id'], row['variant']): row['value'] for row in view['aggregates']
               if row['metric'] == 'outcome.success' and row['level'] == 'case' and row['population'] == 'all'}
    page.table('Scale and outcome', ['Case', 'Size', 'Variant', 'Share of accepted results'], [
        [case_link(row['suite'], row['id']), show(row['size']), ident, success.get((row['suite'], row['id'], ident))]
        for row in view['cases'] if row['size'] for ident in row['variants']], 'no case declares a size')
    page.text('A large knowledge base does not prove correct answers.')


def comparison(view):
    page, drawings = new(view, 'comparison'), {}
    front(page, view)
    page.heading('Main results')
    page.text('A row of a suite uses one value for each task group. A claim needs an interval without 0.')
    for suite in view['suites']:
        rows = [row for row in matched(view) if row['suite'] == suite]
        lost = sum(item[name] for item in view['coverage'] if item['suite'] == suite for name in REPEATS[2:])
        page.table(f'{suite}: values of the suite', VALUE_COLUMNS, [value_row(row) for row in rows], 'no matched comparison')
        page.table(f'{suite}: evidence of the suite values', [*EVIDENCE_COLUMNS, 'Failed or incomplete', 'Supporting cases'], [
            [*evidence_row(view, row), lost, join(supporting(view, row))] for row in rows], 'no matched comparison')
        each = [row for row in matched(view, 'case') if row['suite'] == suite]
        page.table(f'{suite}: values of each case', ['Case', *VALUE_COLUMNS],
                   [[case_link(suite, row['case_id']), *value_row(row)] for row in each], 'no matched case')
        page.table(f'{suite}: evidence of each case', ['Case', *EVIDENCE_COLUMNS],
                   [[case_link(suite, row['case_id']), *evidence_row(view, row)] for row in each], 'no matched case')
    refusals(view, page)
    page.heading('Trade-offs')
    trade_off_figures(view, page, drawings)
    page.heading('Distributions and outliers')
    distributions(view, page, drawings)
    page.heading('Failures and regressions')
    regressions(view, page)
    page.table('Failure records', ['Case', 'Variant', 'Kind', 'Severity', 'Summary', 'Recovery'], [
        [case_link(row['suite'], row['case_id']), row['variant'], row['kind'], row['severity'], row['summary'],
         row['recovery'] or 'not stated'] for row in view['failures']], 'none')
    page.text(Link('Failure register with expected and observed values', 'failures'))
    page.heading('Hardware and knowledge')
    page.table('Run and computer', ['Fact', 'Value'], identity(view))
    knowledge(view, page)
    page.heading('Methodology of these results')
    definitions = used_metrics(view)
    page.table('Measures of the comparisons', ['Metric', 'What it answers', 'Unit', 'How the benchmark collects it',
                                               'Formula', 'Missing data', 'Known bias', 'Uncertainty'], [
        [metric_link(row['id']), row['question'], row['unit'], row['collection_point'], row['formula'], row['missing_data'],
         row['known_bias'], row['uncertainty']] for row in definitions], 'no compared measure')
    example(view, page)
    page.text(Link('Complete methodology', 'methodology'), ' · ', Link('Bibliography', 'bibliography'), ' · ',
              Link('Reproduction', 'reproduce'))
    return page, drawings


def example(view, page):
    """A worked calculation with values of this run."""
    row = next((row for row in matched(view) if row.get('percent_reduction') is not None), None)
    if row:
        page.text(f'Example from this run ({row["suite"]}, {row["metric"]}): percent reduction = 100 x (baseline - candidate) '
                  f'/ baseline = 100 x ({show(row["baseline"])} - {show(row["candidate"])}) / {show(row["baseline"])} = '
                  f'{show(row["percent_reduction"])} %.'
                  + (f' Speedup = baseline / candidate = {show(row["speedup"])}.' if row.get('speedup') else ''))


def failures(view):
    page = new(view, 'failures')
    status = {row['id']: row['status'] for row in view['attempts']}
    gaps = [row for row in view['attempts'] if row['status'] in ('incomplete', 'unsupported', 'excluded')]
    page.text(f'{len(view["failures"])} failure records. {len(gaps)} executions without a result.')
    for number, row in enumerate(view['failures'], 1):
        page.heading(f'{number}. {row["suite"]}: {row["case_id"]}, variant {row["variant"]}', 2, f'failure-{number}')
        page.text('Case: ', case_link(row['suite'], row['case_id']))
        page.items([('Kind: ', row['kind']), ('Severity: ', row['severity']),
                    ('Protected state changed: ', row['protected_state']), ('Summary: ', row['summary']),
                    ('Consequence: ', row['consequence'] or 'not stated'), ('Expected: ', row['expected']),
                    ('Observed: ', row['observed']), ('Recovery: ', row['recovery'] or 'not stated'),
                    ('Execution: ', Code(row['attempt_id']), f' ({status.get(row["attempt_id"], "unknown")})'),
                    ('Reproduction: ', Code(row['reproduce']))])
    page.heading('Executions without a result')
    page.table('Unsupported, excluded and incomplete executions', ['Execution', 'State', 'Reason'],
               [[row['id'], row['status'], row['reason']] for row in gaps], 'none')
    page.heading('Regressions')
    regressions(view, page)
    page.heading('Limits and interruptions')
    page.table('Interruptions', ['Execution', 'Reason', 'Time (UTC)', 'Used seconds'], [
        [row.get('attempt_id'), row.get('reason'), row.get('at'), row.get('used_s')] for row in view['interruptions']], 'none')
    refusals(view, page)
    return page


def system(view):
    page = new(view, 'system')
    page.table('Computer, software and instruments', ['Fact', 'Value'], facts(view['system']), 'no system record')
    page.table('Load average and sessions', ['Start', 'End', 'Load before', 'Load after'], [
        [row.get('started_utc'), row.get('ended_utc'), row.get('load'), row.get('load_after')] for row in view['sessions']],
        'no session record')
    page.text(f'Source digest: {show(view["revision"].get("source_digest"))}. The runner samples the memory of a process '
              f'tree each {show(view["info"].get("sample_interval_s"))} s. The record holds no host name, user name, serial '
              'number or network address.')
    return page


def methodology(view):
    page, method = new(view, 'methodology'), view['method']
    page.heading('Protocol')
    page.items([
        'Each execution runs in a new process. A second process scores the saved output with the scorer of the suite.',
        f'Order: {method.get("order", "not recorded")}.',
        'Warm-up runs come before the measured run in the same process. The benchmark never clears the cache of the '
        'operating system and makes no claim on cold storage.',
        'A timeout gives a lower bound for the time and counts as no success.',
        'A comparison of costs uses the pairs in which both variants succeed. The success counts of all executions stand '
        'beside it.',
        f'Interval: {method.get("interval", "not recorded")}, {show(method.get("resamples"))} resamples, confidence '
        f'{show(method.get("confidence"))}, at least {show(method.get("minimum_task_groups"))} task groups.',
        f'Spread: {method.get("spread", "not recorded")}. The 95th percentile needs '
        f'{show(method.get("minimum_values_for_percentile_95"))} values.',
        'Percent reduction = 100 x (baseline - candidate) / baseline, for a positive baseline and a lower-is-better metric. '
        'Speedup = baseline time / candidate time. A rate difference stands in percentage points. No ratio has a '
        'denominator of 0.',
        'An execution has the mark disturbed when other work on the computer can distort its times. A time claim with a '
        'disturbed execution is not supported.',
        'No composite score exists. Correct results, coverage and cost stand beside each other.',
        'Deterministic software, recorded replay, local model inference, live provider use and human participation are '
        'separate kinds of cases. A replay measures the replay only.'])
    page.heading('Fair comparisons and limits')
    page.items([
        'A comparison class stands beside each number: internal, matched local run, reproduction of a published protocol, '
        'adapted workload or published context only.',
        'Two variants compare only on the same case, input revision, budget and acceptance rule. A refused pair keeps its '
        'reason.',
        'The project authors selected the cases. Selection bias and overlap with training data of a model are possible.',
        ROLES.get(view['options'].get('role'), ROLES['not stated'])])
    page.table('Suites', ['Suite', 'Question', 'Version', 'Repetitions', 'Warm-up runs'], [
        [name, row['question'], row['version'], row['repetitions'], row['warmups']] for name, row in view['suites'].items()],
        'no suite')
    page.table('Declared comparisons', ['Suite', 'Comparison', 'Question', 'Baseline', 'Candidate', 'Factors', 'Kind', 'Class',
                                        'Note'], [
        [name, row['id'], row['question'], row['baseline'], row['candidate'], row['factors'], row['kind'],
         row['comparison_class'], row['note'] or 'none'] for name, suite in view['suites'].items()
        for row in suite['comparisons']], 'no declared comparison')
    example(view, page)
    page.heading('References')
    page.text(Link('Metric dictionary', 'metrics'), ' · ', Link('Case catalog', 'cases'), ' · ',
              Link('Bibliography', 'bibliography'), ' · ', Link('Reproduction', 'reproduce'))
    return page


def metrics(view):
    page = new(view, 'metrics')
    for row in view['definitions']:
        page.heading(row['id'], 2, f'metric-{row["id"]}')
        page.items([(f'{name.replace("_", " ").capitalize()}: ', cited(view, value) if name == 'source' else value)
                    for name, value in row.items() if name != 'id' and value != ''])
    if not view['definitions']:
        page.text('The run holds no metric definition.')
    return page


def case_values(view):
    """{(suite, case): rows} of each measure of a case that no comparison holds, so that every measure has a page."""
    compared = {(row['suite'], row['case_id'], row[side], row['metric']) for row in matched(view, 'case')
                for side in ('baseline_variant', 'candidate_variant')}
    found = {}
    for row in view['aggregates']:
        if row['level'] == 'case' and row['population'] == 'all' and not row['metric'].startswith(RUNNER_METRICS) \
                and (row['suite'], row['case_id'], row['variant'], row['metric']) not in compared:
            found.setdefault((row['suite'], row['case_id']), []).append([
                metric_link(row['metric']), row['variant'], row['value'], row['unit'], row['n'], row['minimum'], row['maximum'],
                f'{row["operation"]}, {row["method"] or "no method"}, {row["state"]}'])
    return found


def cases(view):
    page, values = new(view, 'cases'), case_values(view)
    page.text(f'{len(view["cases"])} cases.')
    page.text('The comparison page holds the measures of the comparisons and the spread of the elapsed time and the peak '
              'memory. A table here holds the other measures of a case. metrics.json holds every aggregate.')
    for row in view['cases']:
        page.heading(f'{row["suite"]}: {row["id"]}', 2, f'case-{row["suite"]}-{row["id"]}')
        page.text(row['title'])
        source = row['source']
        items = [(f'{name.replace("_", " ").capitalize()}: ', show(row[name])) for name in (
            'purpose', 'task', 'scoring', 'reason', 'input', 'expected', 'required_evidence', 'permitted', 'forbidden',
            'setup', 'cleanup', 'size', 'resources', 'kind', 'cohort', 'split', 'domain', 'profiles', 'task_group',
            'timeout_s', 'input_files', 'authored_by', 'reviewed_by', 'scored_by', 'known_bias', 'variants', 'digest')
            if name in row and row[name] not in ('', [], {}, None)]
        items.append(('Source: ', Link(source.get('title', ''), url=source['url']) if source.get('url') else
                      source.get('title', 'not stated'), f', license {source.get("license")}, revision '
                      f'{source.get("revision")}'))
        page.items(items)
        rows = values.get((row['suite'], row['id']))
        if rows:
            page.table(f'Measures of {row["suite"]}:{row["id"]} without a comparison', [
                'Metric', 'Variant', 'Value', 'Unit', 'n', 'Minimum', 'Maximum', 'Operation and method'], rows)
    return page


def reproduce(view):
    page, revision = new(view, 'reproduce'), view['revision']
    command = view['command']
    page.heading('Preparation')
    page.items([('Use package version ', show(revision.get('package_version')), ', commit ', show(revision.get('commit')),
                 '.'), ('Compare the source digest: ', Code(show(revision.get('source_digest'))), f'. '
                 f'{show(revision.get("local_changes"))} files had local changes.'),
                'Use the Python, SQLite and library versions of the page Computer and instruments.',
                'The public cases need no account, model provider, network or private database.'])
    page.heading('Command')
    page.text('Installed project:')
    page.command(command)
    page.text('Checkout:')
    page.command(command.replace('eng_sk benchmark', CHECKOUT, 1))
    page.text('Check a saved run and compare it with a second run:')
    page.command(f'eng_sk benchmark --verify {view["name"]}\neng_sk benchmark --compare {view["name"]} SECOND_RUN')
    page.heading('Expected agreement and differences')
    page.text('The outcomes of deterministic cases and all counts agree. Times, processor time and memory vary with the '
              'computer and its load.')
    page.table('Prerequisites that this computer did not have', ['Execution', 'Reason'], [
        [row['id'], row['reason']] for row in view['attempts'] if row['status'] == 'unsupported'], 'none')
    page.table('Sources and licenses of the cases', ['Case', 'Source', 'License', 'Revision', 'Expected demand'], [
        [case_link(row['suite'], row['id']), row['source'].get('title'), row['source'].get('license'),
         row['source'].get('revision'), show(row['resources'])] for row in view['cases']], 'no case')
    page.heading('Report a reproduction')
    page.text('Run the command with ', Code('--role outside'), ' or ', Code('--role independent'), '. Check the run with ',
              Code('--verify'), '. Send run.json, system.json, cases.jsonl, attempts.jsonl, observations.jsonl, metrics.json '
              'and checksums.sha256, and state each difference. The command uploads nothing.')
    return page


def kb(view):
    page = new(view, 'kb')
    knowledge(view, page)
    saved = view['kb']
    if saved and view['public']:
        left = saved['suppressed']
        page.text(f'Public projection. It leaves out {left["collections"]} collections, {left["counts"]} counts, '
                  f'{left["groups"]} groups and {left["small_groups"]} small groups (limit {saved["small_group_limit"]}).')
        page.text(f'Mode: {saved["mode"]}. As-of date: {saved["as_of"] or "none"}. Observation: {saved["generated_at"]}.')
        for alias, item in saved['collections'].items():
            page.heading(alias)
            page.table(f'{alias}: counts', ['Count', 'Value', 'Status', 'Reason'], [
                [name, row.get('value'), row.get('status'), row.get('reason') or ''] for name, row in
                item.get('counts', {}).items()], f'no count, state {item["state"]}')
            page.table(f'{alias}: groups', ['Group', 'Key', 'Value', 'Suppressed small groups'], [
                [name, row['key'], row['value'], group['suppressed_groups']] for name, group in
                item.get('groups', {}).items() for row in group['rows']], 'no group')
        page.table('Definitions of the counts', ['Count', 'Definition'], [
            [name, row.get('definition')] for name, row in saved['definitions'].items()], 'none')
    return page


def bibliography(view):
    page = new(view, 'bibliography')
    external = view['external']
    if external.get('status') == 'incomplete':
        page.text(f'External comparison incomplete: {external.get("reason")} Next step: {external.get("next_step")}')
    for row in view['sources']:
        page.heading(row.get('title') or row['id'], 2, f'source-{row["id"]}')
        items = []
        for name, value in row.items():
            if name in ('title', 'local_copy_sha256') or value in (None, '', []):
                continue
            label = f'{name.replace("_", " ").capitalize()}: '
            items.append((label, Link(value, url=value) if str(value).startswith('http') else show(value)))
        page.items(items)
    if not view['sources']:
        page.text('The run holds no source register.')
    return page


def build(view):
    """Return (pages by key, charts by file name)."""
    compared, drawings = comparison(view)
    pages = {page.key: page for page in (index(view), compared, failures(view), system(view), methodology(view),
                                         metrics(view), cases(view), bibliography(view), reproduce(view))}
    if view['kb'] is not None:
        pages['kb'] = kb(view)
    return pages, drawings

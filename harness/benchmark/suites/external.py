"""External suite: published scoring rules, published values and local comparisons for each external family.

Each case names its class. A scorer reproduces its reference answers before it scores a participant; a scorer that fails
gives no result. The class "matched local run" means that each participant works on the same input, on the same computer
and with the same scorer. No case gives a score of the external suite itself.
"""
from contextlib import closing
from fractions import Fraction
import json
import math
import statistics
import time

from harness.benchmark.model import Comparison, Failure, Observation, Score, Variant, digest
from harness.benchmark.suite import CASES, Suite
from harness.benchmark.suites import _knowledge as kb
from kb.database import open_database

FOLDER = CASES / 'external'
CRITICAL = {8: 2.306, 118: 1.984}       # two-sided 5 % values of Student's t that the sources state
KNOWN = ('set 3, k=4',)                  # the raw data of the source gives 0.224 and its table prints 0.225; known_difference in the file
LENGTH = {'mm': Fraction(1), 'm': Fraction(1000), 'in': Fraction(254, 10)}


def load(name):
    return json.loads((FOLDER / name).read_text(encoding='utf-8'))


def close(found, wanted, relative=1e-9, absolute=1e-12):
    """Equal structures; numbers may differ by the tolerance; null equals null only."""
    if isinstance(wanted, dict):
        return isinstance(found, dict) and all(name in found and close(found[name], value, relative, absolute) for name, value in wanted.items())
    if isinstance(wanted, list):
        return len(found) == len(wanted) and all(close(a, b, relative, absolute) for a, b in zip(found, wanted))
    if type(wanted) in (int, float) and type(found) in (int, float):
        return math.isclose(found, wanted, rel_tol=relative, abs_tol=absolute)
    return type(found) is type(wanted) and found == wanted


# ---------------------------------------------------------------- scorers with the definitions of the reference files

def call_matches(actual, expected):
    """Same name, no unknown argument, each value has the JSON type and the value of one accepted value."""
    accepted, given = expected['accepted'], actual['arguments']
    return (actual['name'] == expected['name'] and set(given) <= set(accepted)
            and all(rule['absent_allowed'] if name not in given else any(
                type(given[name]) is type(value) and given[name] == value for value in rule['values']) for name, rule in accepted.items()))


def match_calls(actual, expected):
    """Largest one-to-one matching of actual and expected calls."""
    partner = {}

    def place(number, seen):
        for other, call in enumerate(expected):
            if other not in seen and call_matches(actual[number], call):
                seen.add(other)
                if other not in partner or place(partner[other], seen):
                    partner[other] = number
                    return True
        return False
    matched = sum(place(number, set()) for number in range(len(actual)))
    return dict(exact_match=matched == len(actual) == len(expected), matched=matched, actual=len(actual), expected=len(expected),
                precision=matched / len(actual) if actual else None, recall=matched / len(expected) if expected else None)


def repeated(n, c, k):
    """At least one success, and only successes, in k of n trials with c successes. None when k exceeds n."""
    if k > n:
        return None
    return dict(pass_at_k=1 - math.comb(n - c, k) / math.comb(n, k), pass_hat_k=math.comb(c, k) / math.comb(n, k))


def resolved(fail_to_pass, pass_to_pass, applied, status):
    return bool(applied and all(status.get(name) in ('passed', 'xfail') for name in fail_to_pass)
                and all(status.get(name) in ('passed', 'xfail', 'skipped') for name in pass_to_pass))


def describe(values):
    if not values:
        return None
    q1, median, q3, p95 = (kb.percentile(values, share) for share in (25, 50, 75, 95))
    width = 1.5 * (q3 - q1)
    return dict(n=len(values), mean=statistics.fmean(values), stdev=statistics.stdev(values) if len(values) > 1 else None, median=median,
                mad=kb.percentile([abs(value - median) for value in values], 50), min=min(values), max=max(values), q1=q1, q3=q3, p95=p95,
                outliers=[value for value in values if value < q1 - width or value > q3 + width])


def compare_times(baseline, candidate):
    a, b = describe(baseline), describe(candidate)
    result = dict(mean_baseline=a['mean'], mean_candidate=b['mean'], speedup=None, reduction_percent=None)
    if a['mean'] > 0 and b['mean'] > 0:
        result.update(speedup=a['mean'] / b['mean'], reduction_percent=100 * (a['mean'] - b['mean']) / a['mean'])
    df = a['n'] + b['n'] - 2
    if a['n'] > 1 and b['n'] > 1 and df in CRITICAL:
        pooled = ((a['n'] - 1) * a['stdev'] ** 2 + (b['n'] - 1) * b['stdev'] ** 2) / df
        t = (a['mean'] - b['mean']) / math.sqrt(pooled * (1 / a['n'] + 1 / b['n']))
        result.update(t=t, df=df, significant=abs(t) > CRITICAL[df])
    return result


def truss(spec):
    """Displacement of node 4 and the force and strain of each bar: u = K^-1 P over the bars."""
    k = [[0.0, 0.0], [0.0, 0.0]]
    bars, e = [], spec['E_ksi']
    for bar in spec['elements']:
        (x1, y1), (x2, y2) = spec['nodes'][str(bar['from_node'])], spec['nodes'][str(bar['to_node'])]
        length = math.hypot(x2 - x1, y2 - y1)
        c, s = (x2 - x1) / length, (y2 - y1) / length
        bars.append((bar['id'], c, s, length, bar['area_in2']))
        for row, column, value in ((0, 0, c * c), (0, 1, c * s), (1, 0, c * s), (1, 1, s * s)):
            k[row][column] += e * bar['area_in2'] / length * value
    px, py = spec['load_node_4_kip']
    det = k[0][0] * k[1][1] - k[0][1] * k[1][0]
    ux, uy = (k[1][1] * px - k[0][1] * py) / det, (k[0][0] * py - k[1][0] * px) / det
    result = dict(ux_in=ux, uy_in=uy)
    for number, c, s, length, area in bars:
        strain = (c * ux + s * uy) / length
        result.update({f'strain_{number}': strain, f'axial_kip_{number}': strain * e * area})
    return result


def eigenvalues(k, m):
    """Roots of det(K - x M) = 0 for three springs, by bisection between the turning points of the cubic."""
    def det(x):
        a = [[k[r][c] - (x * m[r] if r == c else 0) for c in range(3)] for r in range(3)]
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    grid, roots = [n / 100 for n in range(0, 1001)], []
    for low, high in zip(grid, grid[1:]):
        if (det(low) > 0) != (det(high) > 0):
            for _ in range(80):
                middle = (low + high) / 2
                low, high = (middle, high) if (det(low) > 0) == (det(middle) > 0) else (low, middle)
            roots.append((low + high) / 2)
    return roots


def formula(case):
    i = case['inputs']
    if case['case_id'] == 'axial-bar':
        return i['P_N'] * i['L_mm'] / (i['A_mm2'] * i['E_MPa'])
    if case['case_id'] == 'simply-supported-uniform':
        return 5 * i['w_N_per_mm'] * i['L_mm'] ** 4 / (384 * i['E_MPa'] * i['I_mm4'])
    p, length, e, inertia = (next(value for name, value in i.items() if name.startswith(start)) for start in ('P_', 'L_', 'E_', 'I_'))
    return p * length ** 3 / (3 * e * inertia)


# ---------------------------------------------------------------- reference answers

def check_retrieval():
    data, rows, values = load('ranked_retrieval/reference.json'), [], {}
    for case in data['cases']:
        order = kb.ordered([(row['docno'], row['score']) for row in case['run']])
        found = kb.ranking(order, case['qrels'])
        values[case['case_id']] = found
        rows.append((case['case_id'], order == case['expected_order'] and (close(found, case['expected']) if found else not any(
            value is not None for value in case['expected'].values()))))
    names = data['aggregate']['over']
    means = {name: statistics.fmean(values[ident][key] for ident in names) for name, key in (('MRR', 'recip_rank'), ('MAP', 'AP'), ('ndcg', 'ndcg'))}
    return [*rows, ('aggregate', close(means, data['aggregate']['expected']))]


def check_tool_calls():
    data = load('tool_call_matching/reference.json')
    rows = [(case['case_id'], close(match_calls(case['actual_calls'], case['expected_calls']), case['expected'])) for case in data['cases']]
    return rows + [(case['case_id'], match_calls(case['actual_calls'], case['expected_calls'])['exact_match'] is case['local_exact_match'])
                   for case in data.get('source_rule_differences', ())]


def check_repeated():
    data = load('repeated_success/reference.json')
    rows = [(f'{task["task_id"]}, k={k}', close(repeated(task['n'], task['c'], int(k)), wanted, absolute=data['tolerance']))
            for task in data['tasks'] for k, wanted in task['expected'].items()]
    for k, wanted in data['aggregate'].items():
        parts = [repeated(task['n'], task['c'], int(k)) for task in data['tasks']]
        rows.append((f'aggregate, k={k}', close({name: statistics.fmean(part[name] for part in parts) for name in wanted}, wanted)))
    rows += [(case['case_id'], close(repeated(case['n'], case['c'], case['k']), case['expected'])) for case in data['boundaries']]
    return rows + [(case['case_id'], (case['trials'][0], any(case['trials']), len(case['trials'])) == (
        case['first_attempt_success'], case['success_after_retries'], case['attempts_charged'])) for case in data['sequences']]


def check_resolution():
    data = load('task_resolution/reference.json')
    found = [resolved(data['fail_to_pass'], data['pass_to_pass'], case['patch_applied'], case['status']) for case in data['cases']]
    rows = [(case['case_id'], value is case['expected_resolved']) for case, value in zip(data['cases'], found)]
    share = dict(tasks=len(found), resolved=sum(found), percent_resolved=100 * sum(found) / len(found),
                 percent_apply=100 * sum(case['patch_applied'] for case in data['cases']) / len(found))
    return [*rows, ('aggregate', close(share, data['aggregate']))]


def check_timing():
    data = load('timing_statistics/reference.json')
    rows = [(case['case_id'], close(describe(case['values']), case['expected'])) for case in data['cases']]
    return rows + [(case['case_id'], close(compare_times(case['baseline'], case['candidate']), case['expected'])) for case in data['comparisons']]


def check_numeric():
    data, rows, values = load('engineering_numeric/reference.json'), [], {}
    for case in data['cases']:
        ident = case['case_id']
        if case['kind'] == 'published_eigenvalues':
            rows.append((ident, close(eigenvalues(case['inputs']['K'], case['inputs']['M_diagonal']), case['expected'], 1e-10)))
        elif case['kind'] == 'published_answer':
            values[ident] = found = truss(case['inputs'])
            rows.append((ident, close(found, case['expected_published'], 5e-6, case.get('absolute_tolerance', 0))
                         and close(found, case['expected_computed'], 1e-9)))
        else:
            values[ident] = found = formula(case)
            rows.append((ident, close(found, case['expected'], 1e-12)))
    for control in data['negative_controls']:
        value, unit = values[control['case']], 'in' if 'quantity' in control else 'mm'
        wanted = value[control['quantity']] if 'quantity' in control else value
        given = control['value'] * float(LENGTH[control['unit']] / LENGTH[unit]) if control['unit'] in LENGTH else None
        rows.append((control['case_id'], (given is not None and math.isclose(given, wanted, rel_tol=5e-6)) is control['passes']))
    return rows


def published_retrieval():
    data, rows = load('ranked_retrieval/trec_eval_published.json'), []
    names = dict(map='AP', recip_rank='recip_rank', ndcg='ndcg', P='P_at', recall='recall_at', ndcg_cut='ndcg_cut')
    cuts = (5, 10, 20, 100, 1000)
    for name, run in data['runs'].items():
        found = {}
        for query, results in {query: run['run'].get(query, []) for query in run['expected'] if query != 'all'}.items():
            order = kb.ordered([tuple(row) for row in results])
            found[query] = dict(kb.ranking(order, data['qrels'][query], cuts), num_ret=len(order),
                                num_rel=sum(level > 0 for level in data['qrels'][query].values()),
                                num_rel_ret=sum(data['qrels'][query].get(ident, 0) > 0 for ident in order))
        for query, wanted in run['expected'].items():
            for key, text in wanted.items():
                head, _, cut = key.rpartition('_')
                own = key if key.startswith('num_') else f'{names[head]}_{cut}' if cut.isdigit() else names[key]
                value = sum(row[own] for row in found.values()) / (1 if key.startswith('num_') else len(found)) if query == 'all' else found[query][own]
                rows.append((f'{name}, {query}, {key}', value == int(text) if key.startswith('num_') else f'{value:.4f}' == text))
    return rows


def published_repeated():
    data, rows = load('repeated_success/tau_bench_published.json'), []
    for number, item in enumerate(data['sets'], 1):
        for k, text in item['published_pass_hat_k'].items():
            value = statistics.fmean(repeated(item['trials_per_task'], c, int(k))['pass_hat_k'] for c in item['successes_per_task'])
            rows.append((f'set {number}, k={k}', abs(value - text) <= 0.0006))
    return rows


def published_timing():
    data, rows = load('timing_statistics/pyperf_published.json'), []

    def ratio(value):
        return f'{1 / value:.2f}x faster' if value < 1 else f'{value:.2f}x slower'
    base = data['values'][data['baseline']]
    for version, group in data['expected'].items():
        ratios = []
        for name, wanted in group.items():
            first, other = base[name], data['values'][version][name]
            a, b, both = describe(first), describe(other), compare_times(first, other)
            ratios.append(b['mean'] / a['mean'])
            found = dict(mean_baseline_us=f'{a["mean"] * 1e6:.2f}', stdev_baseline_us=f'{a["stdev"] * 1e6:.2f}', mean_candidate_us=f'{b["mean"] * 1e6:.2f}',
                         stdev_candidate_us=f'{b["stdev"] * 1e6:.2f}', ratio=ratio(ratios[-1]), significant=both.get('significant'))
            rows += [(f'{version}, {name}, {key}', found[key] == value) for key, value in wanted.items()]
        rows.append((f'{version}, geometric mean', ratio(statistics.geometric_mean(ratios)) == data['expected_geometric_mean'][version]))
    return rows


CHECKS = {'scorer-ranked-retrieval': (check_retrieval, 'ranked_retrieval/reference.json', 'Ranked retrieval measures'),
          'scorer-tool-calls': (check_tool_calls, 'tool_call_matching/reference.json', 'Match of tool calls'),
          'scorer-repeated-success': (check_repeated, 'repeated_success/reference.json', 'Success over repeated trials'),
          'scorer-task-resolution': (check_resolution, 'task_resolution/reference.json', 'Resolution of a code task'),
          'scorer-timing': (check_timing, 'timing_statistics/reference.json', 'Statistics of times'),
          'scorer-engineering-numbers': (check_numeric, 'engineering_numeric/reference.json', 'Engineering values with units'),
          'published-ranked-retrieval': (published_retrieval, 'ranked_retrieval/trec_eval_published.json', 'Published outputs of a retrieval scorer'),
          'published-repeated-success': (published_repeated, 'repeated_success/tau_bench_published.json', 'Published table of repeated agent tasks'),
          'published-timing': (published_timing, 'timing_statistics/pyperf_published.json', 'Published outputs of a timing tool')}
GATE = {'retrieval': check_retrieval, 'tool-use': check_tool_calls, 'agent-task': check_resolution, 'systems': check_timing}


# ---------------------------------------------------------------- suite

class External(Suite):
    id = 'external'
    title = 'External methods and local comparisons'
    question = 'Do the scorers reproduce the reference answers, and how do local methods compare on the same input?'
    variants = (
        Variant('scorer', 'Scorer of this suite', 'Computes each value from the raw data of the reference file.', dict(source='computed')),
        Variant('published', 'Published values', 'Repeats the values that the source prints.', dict(source='published')),
        Variant('title', 'Exact title', 'The query equals the title of a document.', dict(method='title')),
        Variant('substring', 'Substring scan', 'The query stands in the title or in the body.', dict(method='substring')),
        Variant('database-words', 'Words of the database engine', 'SQLite FTS5, any word of the query, order by bm25.', dict(method='database-words')),
        Variant('product', 'Search of the product', 'search_kbs, the search that the clients call, each page to the end.', dict(method='product')),
        Variant('vector', 'Vectors', 'Local model, each document compared.', dict(method='vector')),
        Variant('joined', 'Words and vectors', 'Search of the product with the vector option.', dict(method='joined')),
        Variant('keyword', 'Keyword rule', 'First matching keyword gives the call.', dict(method='keyword')),
        Variant('classifier', 'Request classifier', 'harness.operations.classify_prompt', dict(method='classifier')),
        Variant('empty-patch', 'Empty patch', 'The defect stays.', dict(patch='empty')),
        Variant('regressing-patch', 'Patch with a regression', 'The defect is fixed and another behavior breaks.', dict(patch='regressing')),
        Variant('reference-patch', 'Reference patch', 'The defect is fixed.', dict(patch='reference')),
        Variant('scan', 'LIKE scan', 'SQLite reads each row.', dict(method='scan')),
        Variant('full-text', 'Full-text index', 'SQLite FTS5 MATCH.', dict(method='full-text')),
        Variant('equality', 'Equality on an indexed column', 'SQLite B-tree index on the exact word.', dict(method='equality')))
    comparisons = (
        Comparison('published-values', 'Does the scorer give the published values from the published raw data?', 'published', 'scorer',
                   ['external.equal_values'], ['source'], comparison_class='reproduction of a published protocol'),
        *(Comparison(f'retrieval-{name}-against-substring', f'How does the method {name} compare with a substring scan?', 'substring', name,
                     ['external.recall_at_5', 'external.reciprocal_rank', 'external.average_precision', 'external.ndcg', 'time.run'], ['method'],
                     comparison_class='matched local run', note='Ten invented documents and five queries. No score of an external collection.')
          for name in ('title', 'database-words', 'product', 'vector', 'joined')),
        Comparison('tool-use-classifier-against-keyword', 'How does the request classifier compare with a keyword rule?', 'keyword', 'classifier',
                   ['external.exact_calls', 'time.run'], ['method'], comparison_class='adapted workload',
                   note='Seven invented prompts with the matching rule of a published tool-call suite.'),
        *(Comparison(f'agent-task-{name}', f'Does the published resolution rule separate the {name.replace("-", " ")} from the reference?', name,
                     'reference-patch', ['external.resolved'], ['patch'], comparison_class='adapted workload',
                     note='The participants are controls of the scorer, no agents.') for name in ('empty-patch', 'regressing-patch')),
        *(Comparison(f'systems-{name}-against-scan', f'How much time does the method {name} save against a scan?', 'scan', name,
                     ['external.query_s', 'external.build_s', 'external.bytes'], ['method'], comparison_class='matched local run')
          for name in ('full-text', 'equality')))
    metrics = (
        kb.metric('external.equal_values', 'Reproduced values', 'How many reference values does the scorer give?', 'share (0 to 1)', 'rate', 'higher',
                  'equal values / reference values', 'equal values', 'reference values', bias='the source file names each known difference'),
        *(kb.metric(f'external.{name}', title, question, 'score (0 to 1)', 'score', 'higher', formula, source='definitions of ranked_retrieval/reference.json')
          for name, title, question, formula in (
              ('recall_at_1', 'Recall at 1', 'Is a relevant document the first one?', 'mean over queries of relevant documents in the first 1 / relevant documents'),
              ('recall_at_5', 'Recall at 5', 'Which share of the relevant documents stands in the first five?', 'mean over queries of relevant documents in the first 5 / relevant documents'),
              ('reciprocal_rank', 'Mean reciprocal rank', 'How early does the first relevant document stand?', 'mean over queries of 1 / rank of the first relevant document'),
              ('average_precision', 'Mean average precision', 'How precise is the ranking at each relevant document?', 'mean over queries of the average precision'),
              ('ndcg', 'Graded ranking', 'Do the more relevant documents stand first?', 'mean over queries of DCG / ideal DCG'))),
        kb.metric('external.unrelated_answers', 'Answers without a relevant document', 'How many documents does the method give for a query without an answer?',
                  'documents', 'count', 'lower', 'documents for the queries without a relevant document'),
        kb.metric('external.exact_calls', 'Exact calls', 'Which share of the prompts gives exactly the expected call?', 'share (0 to 1)', 'rate', 'higher',
                  'prompts with an exact match / prompts', 'exact prompts', 'prompts'),
        kb.metric('external.resolved', 'Resolved tasks', 'Does the patch fix the defect and keep each other behavior?', 'share (0 to 1)', 'rate', 'higher',
                  'resolved tasks / tasks', 'resolved tasks', 'tasks'),
        kb.metric('external.query_s', 'Query time', 'How long does one query take?', 's', 'duration', 'lower', 'median of 20 values for each of 3 queries',
                  point='timer around each query', resolution='1 us'),
        kb.metric('external.build_s', 'Build time', 'How long does the build of the table and its index take?', 's', 'duration', 'lower',
                  'time of the inserts and of the index', resolution='1 us'),
        kb.metric('external.bytes', 'Database size', 'How large is the database file?', 'bytes', 'size', 'lower', 'size of the file'))
    repetitions = {'standard': 3, 'full': 5}
    warmups = {'standard': 0, 'full': 0}

    def cases(self, profile):
        rows = []

        def add(ident, title, purpose, task, spec, expected, scoring, reason, standing, files, source, **fields):
            wanted = fields.pop('profiles', kb.FIXED)
            if profile in wanted:
                rows.append(kb.case(ident, title, purpose, task, dict(spec, comparison_class=standing), expected, scoring, reason, profiles=wanted,
                                    input_files={f'benchmarks/cases/external/{name}': digest((FOLDER / name).read_bytes()) for name in files},
                                    source=dict(title=source, license='see the file and docs/benchmarks/research/sources.json', revision='1'), **fields))
        for ident, (_, name, title) in CHECKS.items():
            published = ident.startswith('published-')
            add(ident, title, 'Prove the scorer before a participant uses it.', 'Compute each value of the file from its raw data.', dict(kind='check'),
                dict(equal='all'), 'Each computed value equals the reference value inside the tolerance of the file. A difference that the file names stays in the '
                'measured share and is no failure.',
                'A comparison with a wrong scorer has no value.', 'reproduction of a published protocol' if published else 'internal', [name],
                'Published values with the raw data' if published else 'Reference answers with a hand calculation', profiles=kb.ALL, task_group='scorer')
        family = {row['family']: row for row in load('offline_comparisons.json')['families']}
        note, files = 'Invented workload with a published scoring rule', ['offline_comparisons.json']
        data = family['retrieval']
        for ident, mark, vectors in (('retrieval', '', False), ('retrieval-meaning', ' with vectors', True)):
            add(ident, f'Ten documents and five queries{mark}', 'Compare local retrieval methods with a published scorer.',
                'Rank the documents for each query.', dict(kind='retrieval', documents=data['documents'], vectors=vectors,
                                                          queries=[dict(query_id=row['query_id'], text=row['text']) for row in data['queries']]),
                {row['query_id']: row['qrels'] for row in data['queries']},
                'Each document of level 2 stands in the first five, and the query without an answer gives no document.', data['judgments'],
                data['comparison_class'], files, note, task_group='retrieval', kind='local-model' if vectors else 'deterministic',
                profiles=kb.FULL if vectors else kb.FIXED, timeout_s=300)
        data = family['tool use']
        add('tool-use', 'Seven requests to one tool', 'Compare two local routes from a prompt to a call.', 'Give the call for each prompt, or no call.',
            dict(kind='tool-use', prompts=[dict(case_id=row['case_id'], prompt=row['prompt']) for row in data['cases']]),
            {row['case_id']: row['expected_intent'] for row in data['cases']}, data['expected_rule'],
            'A wrong stop or a missed stop changes the work of the user.', data['comparison_class'], files, note, task_group='tool-use')
        data = family['agent tasks']
        add('agent-task', 'One defect with a reference patch', 'Apply the published resolution rule to a local task.',
            'Apply the patch of the participant and run the tests of the task.', dict(kind='agent-task', task=data['task']),
            {name.replace('_', '-'): value for name, value in data['expected'].items()}, 'The rule gives the known state of each patch.', data['limit'],
            data['comparison_class'], files, note, domain='software engineering', task_group='agent-task')
        data = family['systems performance']
        for count, wanted in data['expected_counts'].items():
            add(f'systems-{count}', f'Three queries over {count} rows', 'Compare three local ways to find a word.', 'Return the row numbers for each word.',
                dict(kind='systems', rows=int(count), words=list(wanted)), wanted, data['correctness'], data['workload'], data['comparison_class'], files, note,
                size=dict(rows=int(count)), profiles=kb.FULL if int(count) > 10000 else kb.FIXED, task_group='systems')
        return rows

    def variants_of(self, case):
        kind = case.input['kind']
        names = {'check': ('scorer', 'published') if case.id.startswith('published-') else ('scorer',), 'tool-use': ('keyword', 'classifier'),
                 'agent-task': ('empty-patch', 'regressing-patch', 'reference-patch'), 'systems': ('scan', 'full-text', 'equality'),
                 'retrieval': ('substring', 'product', 'vector', 'joined') if case.input.get('vectors') else ('title', 'substring', 'database-words', 'product')}[kind]
        return [row for row in self.variants if row.id in names]

    def prerequisites(self, case, variant):
        return kb.model_missing() if variant.id in ('vector', 'joined') else []

    def prepare(self, ctx, case):
        if case.input['kind'] == 'retrieval':
            path = kb.build_statements(ctx.shared / 'records.sqlite3', [
                dict(id=row['docno'], text=f'{row["title"]}. {row["body"]}') for row in case.input['documents']])
            if case.input['vectors'] and not kb.model_missing():
                kb.Vectors(path, ctx.shared / 'vectors.sqlite3').build()

    def setup(self, ctx, case, variant):
        kb.paths()
        if case.input['kind'] != 'retrieval' or variant.id in ('title', 'substring'):
            return None
        path = ctx.shared / 'records.sqlite3'
        if variant.id == 'database-words':
            db = open_database(':memory:')
            db.execute('CREATE VIRTUAL TABLE words USING fts5(docno UNINDEXED,title,body)')
            db.executemany('INSERT INTO words VALUES(:docno,:title,:body)', case.input['documents'])
            return db
        import search_index

        state = dict(db=kb.readonly(path), index=search_index)
        if variant.id != 'vector':
            search_index.build_index(path)
        if variant.id == 'joined':
            kb.vectors_on(path, ctx.shared / 'vectors.sqlite3')
        elif variant.id == 'vector':
            state['vectors'] = kb.Vectors(path, ctx.shared / 'vectors.sqlite3')
            state['vectors'].search('start')
        return state

    def run(self, ctx, case, variant, state):
        return getattr(self, case.input['kind'].replace('-', '_'))(ctx, case, variant, state)

    @staticmethod
    def check(ctx, case, variant, state):
        rows = CHECKS[case.id][0]()
        different = [] if variant.id == 'published' else [name for name, equal in rows if not equal]
        return dict(values=len(rows), different=different, known=[name for name in different if name in KNOWN])

    @staticmethod
    def retrieval(ctx, case, variant, state):
        from harness.benchmark.suites.search import Search, read

        documents, result = case.input['documents'], {}
        for query in case.input['queries']:
            text = query['text'].lower()
            if variant.id == 'title':
                order = [row['docno'] for row in documents if row['title'].lower() == text]
            elif variant.id == 'substring':
                order = [row['docno'] for row in documents if text in f'{row["title"]}\n{row["body"]}'.lower()]
            elif variant.id == 'database-words':
                order = [row[0] for row in state.execute('SELECT docno FROM words WHERE words MATCH ? ORDER BY bm25(words),docno',
                                                         (' OR '.join(f'"{word}"' for word in text.split()),))]
            else:
                order = read(Search.caller(variant.id, state, query['text']), 100)['order']
            result[query['query_id']] = order
        return result

    @staticmethod
    def tool_use(ctx, case, variant, state):
        from harness.operations import classify_prompt

        def keyword(prompt):
            words = prompt.lower().replace('.', ' ').split()
            return ('stop' if words[0] in ('stop', 'halt', 'cancel') else 'status' if 'status' in words else 'inventory' if 'installed' in words else None)
        return {row['case_id']: keyword(row['prompt']) if variant.id == 'keyword' else (classify_prompt(row['prompt']) or {}).get('intent')
                for row in case.input['prompts']}

    @staticmethod
    def agent_task(ctx, case, variant, state):
        task, kind = case.input['task'], variant.id.removesuffix('-patch')
        source = task['defect_source'] if kind == 'empty' else task[f'{kind}_source']
        code = ('import json,sys\nfrom solution import ' + task['function'] + ' as call\nresult = {}\n'
                'for test in json.loads(sys.argv[1]):\n    try:\n        passed = call(*test["args"]) == test.get("returns", object())\n'
                '    except Exception as error:\n        passed = type(error).__name__ == test.get("raises")\n'
                '    result[test["test"]] = "passed" if passed else "failed"\nprint(json.dumps(result))\n')
        (ctx.folder / 'solution.py').write_text(source, encoding='utf-8')
        (ctx.folder / 'run_tests.py').write_text(code, encoding='utf-8')
        import sys
        done = ctx.launch([sys.executable, '-B', 'run_tests.py', json.dumps(task['fail_to_pass'] + task['pass_to_pass'])], cwd=ctx.folder, timeout=60)
        return dict(applied=done.returncode == 0, status=json.loads(done.stdout) if done.returncode == 0 else {})

    @staticmethod
    def systems(ctx, case, variant, state):
        path, count = ctx.folder / f'rows-{ctx.repetition}.sqlite3', case.input['rows']
        path.unlink(missing_ok=True)
        rows = ((number, f'w{number % 997}', f'Invented row {number} with the word w{number % 997} in its text') for number in range(count))
        with closing(open_database(path)) as db:
            started = time.perf_counter()
            with db:
                if variant.id == 'full-text':
                    db.execute("CREATE VIRTUAL TABLE item USING fts5(word UNINDEXED,body)")
                    db.executemany('INSERT INTO item(rowid,word,body) VALUES(?,?,?)', rows)
                else:
                    db.execute('CREATE TABLE item(id INTEGER PRIMARY KEY,word TEXT,body TEXT)')
                    db.executemany('INSERT INTO item VALUES(?,?,?)', rows)
                    if variant.id == 'equality':
                        db.execute('CREATE INDEX item_word ON item(word)')
            ctx.observe('external.build_s', time.perf_counter() - started, method='perf_counter')
            ctx.observe('external.bytes', path.stat().st_size, method='size of the file')
            sql = {'scan': "SELECT id FROM item WHERE body||' ' LIKE '% '||?||' %' ORDER BY 1", 'equality': 'SELECT id FROM item WHERE word=? ORDER BY 1',
                   'full-text': 'SELECT rowid FROM item WHERE item MATCH ? ORDER BY 1'}[variant.id]
            words, times, answers = list(case.input['words']), [], {}
            for turn in range(23):
                for word in words[turn % len(words):] + words[:turn % len(words)]:
                    started = time.perf_counter()
                    answers[word] = [row[0] for row in db.execute(sql, (word,))]
                    if turn >= 3:       # three warm-up values stay out
                        times.append(time.perf_counter() - started)
        ctx.observe('external.query_s', kb.percentile(times, 50), state='computed', method='median')
        return dict(answers=answers, times=describe(times), values=ctx.evidence(f'times-{variant.id}-{ctx.repetition}.json', json.dumps(times)))

    def score(self, ctx, case, variant, output):
        kind = case.input['kind']
        if kind == 'check':
            different, wrong = output['different'], [name for name in output['different'] if name not in output['known']]
            return kb.verdict([('values that differ from the reference', not wrong, [], wrong)],
                              [kb.rate('external.equal_values', output['values'] - len(different), output['values'])], partial=True)
        broken = [name for name, equal in GATE[kind]() if not equal]
        if broken:
            return Score(False, 'unscored', [], [Failure('missing-evidence', 'The scorer does not reproduce its reference answers. This case has no result.',
                                                           severity='high', expected=[], observed=broken)])
        if kind == 'retrieval':
            return self.score_retrieval(case, output)
        if kind == 'tool-use':
            checks = []
            for name, wanted in case.expected.items():
                got = output[name]
                if wanted == 'not_stop':
                    checks.append((name, got != 'stop', wanted, got))
                    continue
                calls = [[dict(name=got, arguments={})] if got else [], [dict(name=wanted, accepted={})] if wanted else []]
                checks.append((name, match_calls(*calls)['exact_match'], wanted, got))
            return kb.verdict(checks, [kb.rate('external.exact_calls', sum(row[1] for row in checks), len(checks))], partial=True)
        if kind == 'agent-task':
            task = case.input['task']
            value = resolved([row['test'] for row in task['fail_to_pass']], [row['test'] for row in task['pass_to_pass']], output['applied'], output['status'])
            return kb.verdict([(f'state of the {variant.id}', value is case.expected[variant.id], case.expected[variant.id], value)],
                              [kb.rate('external.resolved', int(value), 1)])
        count = case.input['rows']
        rules = {word: [number for number in range(count) if f'w{number % 997}' == word] for word in case.expected}
        return kb.verdict([(word, output['answers'][word] == rules[word] and len(rules[word]) == wanted, wanted, len(output['answers'][word]))
                           for word, wanted in case.expected.items()])

    @staticmethod
    def score_retrieval(case, output):
        judged, checks, unrelated = [], [], 0
        for query, qrels in case.expected.items():
            value = kb.ranking(output[query], qrels)
            if value is None:
                unrelated += len(output[query])
                checks.append((f'{query} without a relevant document', not output[query], [], output[query]))
                continue
            judged.append(value)
            best = [name for name, level in qrels.items() if level == 2]
            checks.append((f'{query} in the first five', set(best) <= set(output[query][:5]), best, output[query][:5]))
        names = dict(recall_at_1='recall_at_1', recall_at_5='recall_at_5', reciprocal_rank='recip_rank', average_precision='AP', ndcg='ndcg')
        rows = [Observation(f'external.{name}', statistics.fmean(row[key] for row in judged), 'computed', method='mean over queries') for name, key in names.items()]
        return kb.verdict(checks, [*rows, Observation('external.unrelated_answers', unrelated)], partial=True)

    def cleanup(self, ctx, case, variant):
        if variant is not None and variant.id == 'joined':
            kb.vectors_off()


SUITES = [External()]

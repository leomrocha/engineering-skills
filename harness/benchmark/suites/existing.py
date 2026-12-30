"""Adapters for the measures that existed before this benchmark. benchmarks/existing-measures.md lists each one.

Each adapter calls the existing function and keeps its own definition, expected values and counters. The suite adds the
process isolation, the clocks and the common result model.
"""
from contextlib import closing
import importlib
import json
import os
from pathlib import Path
import sys

from harness.benchmark.model import Case, Comparison, Failure, Metric, Observation, Score, Variant
from harness.benchmark.suite import ROOT, Suite
from kb.database import open_database

ROWS = {'standard': 5000, 'full': 100000}
REVISION = '0' * 40       # phase1_replay needs a commit text; the run record holds the real revision
SOURCE = dict(license='project license', revision='files of this package version')
# code: identifier, title of kb/benchmark.py, metric kind, direction, unit, reason that a run without a model omits it
MEASURES = {
    'M1': ('m1_gate_defects', 'Defects found by gate', 'count', 'lower', 'records', ''),
    'M2': ('m2_grounding', 'Records supported by their source', 'rate', 'higher', 'share (0 to 1)',
           'the fixture has no passage map of an extracted document'),
    'M3': ('m3_coverage', 'Source terms that reach the KB', 'rate', 'higher', 'share (0 to 1)',
           'the database holds no candidate term and no source passage'),
    'M4': ('m4_structure', 'Modelling pitfalls', 'count', 'lower', 'pitfall classes', ''),
    'M5': ('m5_gold_comparison', 'Agreement with a reference ontology', 'score', 'higher', 'mean F1 (0 to 1)',
           'no reference ontology file belongs to this case'),
    'M6': ('m6_questions', 'Questions answered correctly', 'rate', 'higher', 'share (0 to 1)',
           'one model answers the questions, and this offline case starts no model'),
    'M7': ('m7_sample_check', 'Defect share in a sample', 'score', 'lower', 'upper bound of a share (0 to 1)',
           'one model checks the sample, and this offline case starts no model'),
    'M8': ('m8_reproducibility', 'Agreement of two builds', 'rate', 'higher', 'share (0 to 1)',
           'a model makes the two builds, and this offline case starts no model'),
    'M9': ('m9_variants', 'Comparison of build configurations', 'count', 'none', 'variants',
           'a model makes each build, and this offline case starts no model'),
    'M10': ('m10_seeded_defects', 'Known defects that the checks catch', 'rate', 'higher', 'share (0 to 1)', ''),
    'M11': ('m11_cost', 'Cost of the build', 'count', 'none', 'model calls',
            'the measure counts model calls of a build, and this offline case starts no model'),
}


def metric(ident, title, question, kind, direction, unit, numerator, denominator, bias, formula, point):
    return Metric(id=ident, title=title, question=question, unit=unit, kind=kind, direction=direction,
                  collection_point=point, estimator='value of the tool; median (count) or mean (share, score) over repetitions',
                  scope='one call of the existing tool', formula=formula, numerator=numerator, denominator=denominator,
                  resolution='4 decimal places in the tool' if ident.startswith('kb-measure.') else '1', uncertainty=
                  'none in the tool; repetitions show the variation', missing_data='null with the reason', known_bias=bias)


METRICS = [metric(f'kb-measure.{name}', f'{code}: {title}', f'What does the measure {code} of kb/benchmark.py give?', kind,
                  direction, unit, 'numerator of the tool', 'denominator of the tool', 'see the text of kb/benchmark.py',
                  f'function {code} of kb/benchmark.py, unchanged', 'kb/benchmark.py')
           for code, (name, title, kind, direction, unit, _) in MEASURES.items()] + [
    metric('existing.unknown_cases', 'Cases that the tool leaves unknown', 'How many cases of the tool have no input here?',
           'count', 'lower', 'cases', 'cases with the state UNKNOWN', 'not applicable',
           'the cases need private or external input', 'count', 'benchmarks/phase1_replay.py'),
    metric('existing.index_bytes', 'Size of the search index', 'How many bytes does the search index use?', 'size', 'lower',
           'bytes', 'bytes of the index file', 'not applicable', 'synthetic rows are shorter than most source statements',
           'file size', 'benchmarks/kb_search_production.py')]


def tool(name, *folders):
    """Import an existing tool from its folder."""
    for folder in ('', *folders):
        if str(ROOT / folder) not in sys.path:
            sys.path.insert(0, str(ROOT / folder))
    return importlib.import_module(name)


def case(ident, title, purpose, task, expected, scoring, reason, source, **fields):
    return Case(id=ident, title=title, purpose=purpose, task=task, input=fields.pop('input', {}), expected=expected,
                scoring=scoring, reason=reason, source=dict(title=source, **SOURCE), timeout_s=fields.pop('timeout_s', 300),
                **fields)


class Existing(Suite):
    id = 'existing-tools'
    title = 'Measures that existed before this benchmark'
    question = 'Which results do the existing measures of this project give for this version?'
    variants = (Variant('tool', 'Existing tool', 'Call the existing measure with its own scoring.'),
                Variant('scan', 'Scan', 'Production search without an index.', dict(index=False)),
                Variant('index', 'Index', 'Production search with its full-text index.', dict(index=True)))
    comparisons = (Comparison(
        'index-against-scan', 'Does the full-text index lower the query time at equal recall?', 'scan', 'index',
        ['time.operation', 'retrieval.recall', 'retrieval.precision', 'time.setup'], ['search index'],
        note='The metric time.setup holds the build of the index.'),)
    metrics = tuple(METRICS)
    repetitions = {'standard': 2, 'full': 2}
    warmups = {'standard': 0, 'full': 0}

    def cases(self, profile):
        fixed = ['standard', 'full']
        rows = [
            case('reasoning-cases', 'Reasoning, decision and diagnosis cases', 'Keep the cases of reasoning_cases.py.',
                 'Run each case of benchmarks/reasoning_cases.py.', dict(passed='every case'),
                 'Each case function returns true. A case that fails is one failure record.',
                 'The cases have a known answer and cover contradiction, comparison and decision.',
                 'benchmarks/reasoning_cases.py', profiles=fixed),
            case('phase1-replay', 'Replay of the frozen workflow cases', 'Keep the behavior checks of phase1_replay.py.',
                 'Replay each case of tests/fixtures/phase1-replay.json.', dict(state='DONE for each case with input'),
                 'Required, permitted and forbidden behavior of each case agree with its own expectation. UNKNOWN is '
                 'counted apart and is no success.', 'The cases check visible facts and effects of the launcher and hooks.',
                 'tests/fixtures/phase1-replay.json', kind='replay', profiles=fixed,
                 known_bias='A replay measures the replay. It gives no token count and no human effort.'),
            case('workflow-usage', 'Counters of workflow usage', 'Check harness/workflow_usage.py on a known sequence.',
                 'Record one failure, one retry that succeeds, one submission and one signal; read the report.',
                 dict(attempts=2, retries=1, recoveries=1, observed_s=3.5, submissions=1, interactions=1,
                      actual_tokens='UNKNOWN'),
                 'Each counter equals the known count exactly. The token count stays UNKNOWN without a usage record.',
                 'The benchmark reuses the attempt identity and token coverage of this report.',
                 'harness/workflow_usage.py', timeout_s=60, profiles=fixed),
            case('kb-measures-fixture', 'M1 to M11 on the defect fixture', 'Keep the measures of kb/benchmark.py.',
                 'Build a new database with the known defects and run kb/benchmark.py without a model.',
                 dict(required=['M1', 'M4', 'M5', 'M10'], m10=1.0, m5=1.0),
                 'M10 finds every seeded defect class. M5 gives 1.0 for the export of the same database. M1 finds a '
                 'defect. The case records the reason of each measure that needs a model or other input.',
                 'The fixture has known defects, so a wrong check is visible.', 'tests/fixtures/ontology_defects.json',
                 profiles=fixed)]
        if profile in ROWS:
            size = ROWS[profile]
            rows += [case(f'production-search-{size}', f'Production search in {size} synthetic statements',
                          'Keep the scan and index comparison of kb_search_production.py.',
                          'Answer the judged queries of the tool with a page of 10 records.',
                          dict(recall='1.0 for each query with a judged record'),
                          'Recall over the judged records of each query. Every query needs recall 1.0.',
                          'The tool uses the production search function and its fallback.',
                          'generated rows of benchmarks/kb_search_production.py', input=dict(rows=size),
                          size=dict(statements=size), profiles=[profile], timeout_s=600, task_group='production-search',
                          known_bias='The tool judges the first 10 records of a page and only named records.'),
                     case(f'search-freshness-{size}', f'Index freshness and pages in {size} synthetic statements',
                          'Keep the freshness and page checks of kb_search_production.py.',
                          'Build the index, change one statement, search, refresh and search again.',
                          dict(stale_updated=['S-BENCH-UPDATE-01'], refreshed_updated=['S-BENCH-UPDATE-01'],
                               refreshed_old_absent='S-BENCH-UPDATE-01', page_overlap=0),
                          'The search finds the changed statement before and after the refresh. The old text no longer '
                          'gives it. Two pages share no record.', 'A stale index can give a false absence.',
                          'generated rows of benchmarks/kb_search_production.py', input=dict(rows=size),
                          size=dict(statements=size), profiles=[profile], timeout_s=900)]
        if profile == 'full':
            rows.append(case(
                'kb-measures-ontology-engineering', 'M1 to M11 on the packaged ontology knowledge base',
                'Measure a packaged knowledge base with kb/benchmark.py.',
                'Run kb/benchmark.py without a model on kb/ontology-engineering/ontology.sqlite3.',
                dict(required=['M1', 'M3', 'M4', 'M10'], m10=1.0),
                'The measures without a model give a value and M10 finds every seeded defect class.',
                'A real knowledge base shows the values and the cost at its size.',
                'kb/ontology-engineering/ontology.sqlite3', profiles=['full'], timeout_s=3600,
                input=dict(database='kb/ontology-engineering/ontology.sqlite3'), task_group='kb-measures'))
        return rows

    def variants_of(self, case):
        search = case.id.startswith('production-search')
        return [row for row in self.variants if (row.id != 'tool') == search]

    def prerequisites(self, case, variant):
        needed = {'reasoning-cases': ['benchmarks/reasoning_cases.py', 'tests/test_reasoner.py', 'tests/test_planning.py'],
                  'phase1-replay': ['benchmarks/phase1_replay.py', 'tests/fixtures/phase1-replay.json'],
                  'kb-measures-fixture': ['tests/fixtures/ontology_defects.json']}.get(case.id, [])
        needed = [*needed, *([case.input['database']] if 'database' in case.input else []),
                  *(['benchmarks/kb_search_production.py'] if 'rows' in case.input else [])]
        return [f'{name} is absent from this installation' for name in needed if not (ROOT / name).is_file()]

    def prepare(self, ctx, case):
        if case.id.startswith('production-search'):
            production = tool('kb_search_production', 'benchmarks', 'kb')
            production.create_synthetic(ctx.shared / 'statements.sqlite3', case.input['rows'])
        elif case.id == 'kb-measures-fixture':
            defect_database(ctx.shared)

    def setup(self, ctx, case, variant):
        if not case.id.startswith('production-search'):
            return None
        production = tool('kb_search_production', 'benchmarks', 'kb')
        path = ctx.shared / 'statements.sqlite3'
        if variant.id == 'index':
            index = tool('search_index', 'kb')
            place = index._cache_path(path)
            place.unlink(missing_ok=True)
            with ctx.time('index-build'):
                index.build_index(path)
            ctx.observe('existing.index_bytes', place.stat().st_size, method='file size')
        return production, path

    def run(self, ctx, case, variant, state):
        if case.id == 'reasoning-cases':
            return tool('reasoning_cases', 'benchmarks').run()
        if case.id == 'phase1-replay':
            replay = tool('phase1_replay', 'benchmarks')
            cases, expected = replay.load_manifest(ROOT / 'tests/fixtures/phase1-replay.json')
            rows = [replay.replay_case(row, expected[row['case_id']], REVISION) for row in cases]
            ctx.observe('context.bytes', sum(layer['bytes'] for row in rows for layer in row['bytes_by_layer'].values()),
                        method='phase1_replay')
            ctx.observe('work.tool_calls', sum(len(row['actual_calls']) for row in rows), method='phase1_replay')
            for name in ('tokens.input', 'tokens.output'):
                ctx.missing(name, 'a replay starts no model, so no usage record exists')
            return [{name: row.get(name) for name in ('case_id', 'state', 'failure_kind', 'reason', 'scores', 'retries',
                                                      'prerequisite')} for row in rows]
        if case.id == 'workflow-usage':
            return usage_report(ctx.folder)
        if case.id.startswith('kb-measures'):
            return kb_measures(ctx, case)
        if case.id.startswith('search-freshness'):
            production = tool('kb_search_production', 'benchmarks', 'kb')
            result = production.build_and_run_synthetic(ctx.folder / 'statements.sqlite3', case.input['rows'], 1, 1, True)
            return dict(freshness=result['freshness_update'], pages=result['search']['pagination'])
        production, path = state
        with production.readonly(path) as db:
            rows = production.fallback_baseline(db, production.SYNTHETIC_CASES, 3) if variant.id == 'scan' else \
                production.query_samples(db, production.SYNTHETIC_CASES, 3)['queries']
        for row in rows:
            ctx.observe('time.operation', (row.get('latency_ms_p50') or row.get('page10_total_ms_p50')) / 1000,
                        method='median of 3 calls in kb_search_production', operation='query')
        return [dict(name=row['name'], quality=row['quality'], outcome=row.get('outcome') or row.get('source_outcome'),
                     index=row.get('index') or row.get('source_index')) for row in rows]

    def score(self, ctx, case, variant, output):
        if case.id.startswith('kb-measures'):
            return score_measures(case, output)
        if case.id.startswith('production-search'):
            return score_search(output)
        if case.id == 'reasoning-cases':
            checks = [(row['name'], row['passed'], row['error'] or 'wrong result') for row in output]
        elif case.id == 'phase1-replay':
            checks = [(row['case_id'], row['state'] == 'DONE', replay_reason(row)) for row in output
                      if row['state'] != 'UNKNOWN']
        elif case.id == 'workflow-usage':
            checks = [(name, output[name] == value, f'observed {output[name]}') for name, value in case.expected.items()]
        else:
            update, expected = output['freshness'], case.expected
            checks = [
                ('stale index', update['stale_query_ids'] == expected['stale_updated'], update['stale_query_ids']),
                ('refreshed index', update['updated_query_ids'] == expected['refreshed_updated'], update['updated_query_ids']),
                ('old text', expected['refreshed_old_absent'] not in update['old_query_ids_after_refresh'],
                 update['old_query_ids_after_refresh']),
                ('pages', output['pages']['overlap_count'] == expected['page_overlap'], output['pages'])]
        failures = [Failure('wrong-result', f'{name}: {reason}', severity='high') for name, passed, reason in checks
                    if not passed]
        good = len(checks) - len(failures)
        rows = [Observation('outcome.correct_answers', good / len(checks), 'computed', numerator=good,
                            denominator=len(checks), method='scoring of the tool')] if checks else []
        if case.id == 'phase1-replay':
            rows.append(Observation('existing.unknown_cases', len(output) - len(checks), method='phase1_replay',
                                    reason='these cases need an owner manifest or external input'))
        return Score(bool(checks) and not failures, 'wrong' if failures else 'correct', rows, failures)


def replay_reason(row):
    """Differences that the tool found: absent, forbidden and other behavior in each category."""
    if not row.get('scores'):
        return row.get('reason') or row['failure_kind']
    parts = []
    for name, value in row['scores'].items():
        other = [item for item in value['O'] if item not in value['E'] and item not in value['P']]
        for title, items in (('absent', value['missing']), ('forbidden', value['forbidden']), ('not permitted', other)):
            if items:
                parts.append(f'{name} {title}: {", ".join(items)}')
    return '; '.join(parts) or row['failure_kind']


def usage_report(folder):
    """Report of harness/workflow_usage.py after a known sequence in a new project."""
    from harness import incidents, workflow_usage
    from harness.state import Store

    project = (Path(folder) / 'project').resolve()
    for name in ('.engineering-skills', '_local'):
        (project / name).mkdir(parents=True, mode=0o700)
    os.chmod(project, 0o700)
    for name, text in (('_local/incidents.md', ''), ('.engineering-skills/capture.json', json.dumps(
            dict(enabled=True, path='_local/incidents.md')))):
        (project / name).write_text(text)
        (project / name).chmod(0o600)
    store = Store(project, session='session-a')
    common = dict(request_id='r1', goal_id='g1', goal_revision=1)
    first = incidents.emit(store, 'operation', status='FAILED', retry_of=None, elapsed_s=1.5, **common)
    incidents.emit(store, 'operation', status='VERIFIED', retry_of=first, elapsed_s=2, **common)
    incidents.emit(store, 'submission', request_id='r1', goal_id='g1')
    incidents.emit(store, 'interaction.signal', request_id='r1', goal_id='g1', signal='wrong_result', severity=2)
    value = workflow_usage.report(store, store.snapshot())
    return dict(attempts=value['operations']['attempts'], retries=value['operations']['retries'],
                recoveries=value['operations']['recoveries'], observed_s=value['operations']['observed_s'],
                submissions=value['submissions'], interactions=value['interactions']['count'],
                actual_tokens=value['dispatch_usage']['actual_tokens'])


def defect_database(folder):
    """New database with the known defects of the fixture, and its export as the reference of M5."""
    measures, ontology = tool('benchmark', 'kb'), tool('ontology', 'kb')
    fixture = json.loads((ROOT / 'tests/fixtures/ontology_defects.json').read_text(encoding='utf-8'))
    with closing(measures._defect_db('2026-12-07')) as db:
        with db:
            for record in fixture['records']:
                ontology.load(db, record['load'])
        (folder / 'reference.ttl').write_text(ontology.export_turtle(db), encoding='utf-8')
        with closing(open_database(folder / 'defects.sqlite3')) as target:
            db.backup(target)


def kb_measures(ctx, case):
    """Result entries of kb/benchmark.py. The measure keeps its own version and digest."""
    measures = tool('benchmark', 'kb')
    own = case.id == 'kb-measures-fixture'
    profile = measures.load_profile(
        name='benchmark', agents=False, as_of='2026-12-07' if own else None,
        db=str(ctx.shared / 'defects.sqlite3') if own else case.input['database'],
        gold=[str(ctx.shared / 'reference.ttl')] if own else [])
    result = measures.run(profile, ctx.folder / f'out-{ctx.phase}', 'run')
    return dict(version=result['version'], measures={code: {name: row[name] for name in (
        'value', 'numerator', 'denominator', 'digest', 'population')} for code, row in result['measures'].items()})


def score_measures(case, output):
    rows, failures, found = [], [], output['measures']
    for code, (name, _, kind, _, _, reason) in MEASURES.items():
        entry = found.get(code)
        if entry is None:
            rows.append(Observation(f'kb-measure.{name}', None, 'unavailable', reason or 'the tool gave no entry'))
            continue
        rate = kind == 'rate'
        rows.append(Observation(f'kb-measure.{name}', entry['value'], 'computed', operation='score',
                                method=f'kb/benchmark.py version {output["version"]}, digest {entry["digest"]}',
                                numerator=entry['numerator'] if rate else None,
                                denominator=entry['denominator'] if rate else None))
    for code in case.expected['required']:
        if code not in found:
            failures.append(Failure('missing-evidence', f'{code} gave no value.', severity='high'))
    for code, name in (('M10', 'm10'), ('M5', 'm5')):
        if name in case.expected and code in found and found[code]['value'] != case.expected[name]:
            failures.append(Failure('wrong-result', f'{code} differs from the known value.', severity='high',
                                    expected=case.expected[name], observed=found[code]))
    if case.id == 'kb-measures-fixture' and not found.get('M1', {}).get('value'):
        failures.append(Failure('wrong-result', 'M1 finds no defect in a database with known defects.', severity='high'))
    return Score(not failures, 'wrong' if failures else 'correct', rows, failures)


def score_search(output):
    failures, hits, relevant, judged = [], 0, 0, 0
    for row in output:
        quality = row['quality']
        if quality['recall'] is None:
            continue
        hits, relevant = hits + quality['hits_at_10'], relevant + quality['judged_relevant']
        judged += quality['hits_at_10'] + quality['false_positive_count_at_10']
        if quality['recall'] < 1:
            failures.append(Failure('missing-evidence', f'The query {row["name"]} misses a judged record.', severity='high',
                                    expected=1.0, observed=quality))
    rows = [Observation('retrieval.recall', hits / relevant, 'computed', numerator=hits, denominator=relevant,
                        method='judged records in the first 10')] if relevant else []
    if judged:
        rows.append(Observation('retrieval.precision', hits / judged, 'computed', numerator=hits, denominator=judged,
                                method='judged records in the first 10'))
    return Score(not failures, 'partial' if failures and hits else 'wrong' if failures else 'correct', rows, failures)


SUITES = [Existing()]

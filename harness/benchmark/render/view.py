"""Data of the pages, read from one saved run directory.

collect(run) gives the local view. collect(run, public=True) gives the public projection: each record holds only the
fields that this module lists, and only suites whose cases all have the cohort public. A field that no list names stays
out of the site source. The projection counts what it leaves out and names none of it.
"""
from ..model import RUN_FILES, digest

ATTEMPT = ('id suite case_id variant repetition attempt status outcome reason started_utc ended_utc order seed exit_code '
           'output_sha256 disturbed').split()
OBSERVATION = ('attempt_id metric value state reason method operation parent process numerator denominator '
               'lower_bound').split()
FAILURE = ('kind summary consequence severity protected_state expected observed recovery attempt_id suite case_id variant '
           'reproduce').split()
CASE = ('id title purpose task input expected scoring reason kind cohort split domain profiles size resources input_files '
        'required_evidence permitted forbidden setup cleanup authored_by reviewed_by scored_by known_bias timeout_s '
        'task_group').split()
CASE_SOURCE = ('title', 'license', 'revision', 'url')
SUITE = 'title question version module_digest repetitions warmups variants comparisons'.split()
RUN = 'schema_version run_id state created_utc finished_utc sample_interval_s metric_dictionary'.split()
REVISION = 'package_version commit local_changes source_digest source_files kind'.split()
OPTIONS = ('profile', 'seed', 'repetitions', 'warmups', 'concurrency', 'retries', 'role', 'kb_stats')
SYSTEM = 'system release version architecture limits clocks not_measured calibration overhead'.split()
HARDWARE = ('processor model physical_cores logical_cores performance_cores efficiency_cores memory_bytes storage '
            'accelerators power virtual_machine').split()
SOFTWARE = ('python implementation compiler uv sqlite sqlite_options lock_digest libraries locale utc_offset '
            'environment').split()
SESSION = 'started_utc ended_utc elapsed_s load load_after swap_bytes swap_bytes_after'.split()
INTERRUPTION = ('attempt_id', 'reason', 'at', 'used_s')
REPEATS = ('planned', 'successful', 'failed', 'error', 'timeout', 'incomplete', 'unsupported', 'excluded')
ROLES = {'project': 'The project ran this measurement. A project run is not an independent validation.',
         'outside': 'An outside operator reproduced this run.',
         'independent': 'An independent evaluator ran this measurement.',
         'not stated': 'The operator stated no role. Treat the run as a project run, not as an independent validation.'}


def pick(record, names):
    return {name: record[name] for name in names if name in record}


def problems_of(problems, public, known):
    """A public page names a public suite only. It counts each other module with a problem and hides its name."""
    if not public:
        return dict(problems)
    named = {name: text for name, text in problems.items() if name in known}
    if len(problems) > len(named):
        named['other modules'] = f'{len(problems) - len(named)} modules with a problem; the local report names them'
    return named


def collect(run, public=False):
    info = run.json('run') or {}
    metrics = run.json('metrics') or {}
    system = run.json('system') or {}
    cases = run.lines('cases')
    suites = info.get('suites', {})
    hidden = set()
    if public:
        hidden = {name for name, item in suites.items() if item.get('private')}
        hidden |= {row['suite'] for row in cases if row['case'].get('cohort') != 'public'}
    shown = [row for row in cases if row['suite'] not in hidden]
    attempts = [row for row in run.lines('attempts') if row['suite'] not in hidden]
    idents = {row['id'] for row in attempts} | {f'{row["suite"]}:{row["case"]["id"]}:prepare' for row in shown}
    observations = [row for row in run.lines('observations') if row['attempt_id'] in idents]
    failures = [row for row in run.lines('failures') if row['suite'] not in hidden]
    options = info.get('options', {})
    view = dict(
        public=public, name=run.folder.name, info=pick(info, RUN), revision=pick(info.get('revision', {}), REVISION),
        options=pick(options, OPTIONS),
        suites={name: pick(item, SUITE) for name, item in suites.items() if name not in hidden},
        cases=[dict(pick(row['case'], CASE), suite=row['suite'], digest=row['digest'], variants=row['variants'],
                    source=pick(row['case'].get('source', {}), CASE_SOURCE)) for row in shown],
        attempts=[pick(row, ATTEMPT) for row in attempts],
        observations=[pick(row, OBSERVATION) for row in observations],
        failures=[pick(row, FAILURE) for row in failures],
        coverage=[row for row in info.get('coverage', []) if row['suite'] not in hidden],
        problems=problems_of(info.get('problems', {}), public, set(suites) - hidden),
        interruptions=[pick(row, INTERRUPTION) for row in info.get('interruptions', []) if row.get('attempt_id') in idents],
        sessions=[pick(row, SESSION) for row in info.get('sessions', [])],
        system=dict(pick(system, SYSTEM), hardware=pick(system.get('hardware', {}), HARDWARE),
                    software=pick(system.get('software', {}), SOFTWARE)),
        definitions=metrics.get('definitions', []), method=metrics.get('method', {}),
        sources=(run.json('sources') or {}).get('sources', []),
        external=(run.json('sources') or {}).get('external_comparison', {}),
        excluded=dict(suites=len(hidden), cases=len(cases) - len(shown)) if public else dict(suites=0, cases=0))
    for name in ('aggregates', 'missing', 'reliability', 'efficiency', 'comparisons'):
        view[name] = [row for row in metrics.get(name, []) if row['suite'] not in hidden]
    used = {row['metric'] for name in ('observations', 'comparisons', 'aggregates', 'reliability', 'efficiency')
            for row in view[name]}
    if hidden:      # a definition of a private suite stays out
        view['definitions'] = [row for row in view['definitions'] if row['id'] in used]
    names = options.get('suites', []), options.get('cases', [])
    view['command'] = command(options, [name for name in names[0] if name not in hidden],
                              [name for name in names[1] if not public or any(
                                  name in (row['id'], f'{row["suite"]}:{row["id"]}') for row in view['cases'])])
    saved = run.json('kb_statistics')
    view['kb_note'] = info.get('kb_statistics') or 'This run holds no knowledge base statistics.'
    view['kb'] = None
    if saved:
        if public:
            try:
                from ..kb import module
                view['kb'] = module().public_projection(saved)
            except Exception as error:      # without the projection the statistics stay private
                view['kb_note'] = f'The public projection of the statistics failed: {type(error).__name__}.'
        else:
            view['kb'] = saved
    view['method_digest'] = digest([sorted((row['id'], row['version'], row['formula']) for row in view['definitions']),
                                    sorted((name, item.get('version')) for name, item in view['suites'].items())])
    return view


def command(options, suites, cases):
    if not options:
        return 'eng_sk benchmark'
    from ..runner import reproduce

    return reproduce(dict(options, suites=suites, cases=cases))


def relative_change(row):
    """|candidate - baseline| / |baseline|. None for a baseline of 0."""
    base = row.get('baseline')
    return abs(row['candidate'] - base) / abs(base) if base else None


def matched(view, level='suite'):
    return [row for row in view['comparisons'] if row['level'] == level and row['status'] == 'matched']


def largest(view, effect):
    """The suite row of one effect with the largest relative change. Rows with a supported claim come first."""
    rows = [row for row in matched(view) if row['effect'] == effect]
    supported = [row for row in rows if row.get('claim') == 'supported']
    pool = supported or rows
    ranked = [row for row in pool if relative_change(row) is not None]
    return (max(ranked, key=relative_change) if ranked else pool[0] if pool else None), len(rows), len(supported)


def totals(view):
    result = {name: sum(row.get(name, 0) for row in view['coverage']) for name in REPEATS}
    result['attempted'] = sum(result[name] for name in ('successful', 'failed', 'error', 'timeout'))
    return result

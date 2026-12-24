"""Verification of a saved run: schemas, digests, accounting, calculations, links and published pages."""
import json
from pathlib import Path
import re

from . import model, statistics
from .model import RUN_FILES, Attempt, Case, Failure, Metric, Observation, digest

LINK = re.compile(r'(?<!!)\[[^\]\n]*\]\(([^)\s]+)\)|!\[[^\]\n]*\]\(([^)\s]+)\)')


def lines(folder, name, problems):
    """Rows of a JSON Lines file. A row that is not JSON becomes a problem."""
    rows = []
    path = folder / RUN_FILES[name]
    if not path.is_file():
        problems.append(f'{path.name} is absent')
        return rows
    for number, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
        try:
            rows.append(json.loads(line))
        except ValueError as error:
            problems.append(f'{path.name} line {number}: {error}')
    return rows


def records(kind, rows, name, problems):
    for number, row in enumerate(rows, 1):
        try:
            kind.from_json(row)
        except (TypeError, ValueError) as error:
            problems.append(f'{name} line {number}: {error}')


def verify(folder):
    """Return dict(status, checks): each check has its name, its count and its complete list of problems."""
    folder, checks = Path(folder), []

    def check(name, count, problems):
        checks.append(dict(check=name, examined=count, problems=problems, passed=not problems))

    problems = []
    try:
        run = json.loads((folder / RUN_FILES['run']).read_text(encoding='utf-8'))
        plan = json.loads((folder / RUN_FILES['plan']).read_text(encoding='utf-8'))
        saved = json.loads((folder / RUN_FILES['metrics']).read_text(encoding='utf-8'))
        system = json.loads((folder / RUN_FILES['system']).read_text(encoding='utf-8'))
        model.need(run['schema_version'] == model.SCHEMA_VERSION, f'schema version {run["schema_version"]} is unknown')
    except (OSError, ValueError, KeyError) as error:
        check('schemas', 0, [f'{type(error).__name__}: {error}'])
        return dict(run=folder.name, status='FAILED', checks=checks)
    cases, attempts, observations, failures = (
        lines(folder, name, problems) for name in ('cases', 'attempts', 'observations', 'failures'))
    records(Case, [row.get('case') for row in cases], 'cases.jsonl', problems)
    records(Attempt, attempts, 'attempts.jsonl', problems)
    records(Observation, observations, 'observations.jsonl', problems)
    records(Failure, failures, 'failures.jsonl', problems)
    records(Metric, saved.get('definitions', []), 'metrics.json definitions', problems)
    if not isinstance(system.get('hardware'), dict):
        problems.append('system.json holds no hardware record')
    check('schemas', len(cases) + len(attempts) + len(observations) + len(failures), problems)
    if problems:
        return dict(run=folder.name, status='FAILED', checks=checks)

    problems, listed = [], {}
    path = folder / RUN_FILES['checksums']
    for line in path.read_text(encoding='utf-8').splitlines() if path.is_file() else ():
        value, _, name = line.partition('  ')
        listed[name] = value
    if not listed:
        problems.append('checksums.sha256 is absent or empty')
    present = {item.relative_to(folder).as_posix() for item in folder.rglob('*') if item.is_file()}
    present = {name for name in present if not name.startswith('.work/')} - {RUN_FILES['checksums'], 'run.lock'}
    problems += [f'{name} is absent' for name in sorted(set(listed) - present)]
    problems += [f'{name} has no digest' for name in sorted(present - set(listed))]
    problems += [f'{name} differs from its digest' for name in sorted(present & set(listed))
                 if digest((folder / name).read_bytes()) != listed[name]]
    for row in cases:
        if Case.from_json(row['case']).digest() != row['digest']:
            problems.append(f'case {row["suite"]}:{row["case"]["id"]} differs from its digest')
    for row in attempts:
        if row['output'] and (not (folder / row['output']).is_file()
                              or digest((folder / row['output']).read_bytes()) != row['output_sha256']):
            problems.append(f'the output of {row["id"]} differs from its digest')
    check('digests', len(present) + len(cases), problems)

    problems, known = [], {row['id'] for row in attempts}
    if len(known) != len(attempts):
        problems.append('attempts.jsonl holds one identifier two times')
    planned = {row['id'] for row in plan}
    problems += [f'{ident} has no attempt' for ident in sorted(planned - known)]
    problems += [f'{row["id"]} is not in the plan' for row in attempts
                 if model.attempt_id(row['suite'], row['case_id'], row['variant'], row['repetition'], 1) not in planned]
    prepared = {f'{row["suite"]}:{row["case"]["id"]}:prepare' for row in cases}
    problems += [f'an observation names the unknown attempt {ident}' for ident in
                 sorted({row['attempt_id'] for row in observations} - known - prepared)]
    problems += [f'a failure names the unknown attempt {ident}' for ident in
                 sorted({row['attempt_id'] for row in failures} - known)]
    failed = {row['attempt_id'] for row in failures}
    problems += [f'{row["id"]} is {row["status"]} and has no failure record' for row in attempts
                 if row['status'] in ('failed', 'error', 'timeout') and row['id'] not in failed]
    problems += [f'an evidence file is absent: {row["evidence"]}' for row in observations + failures
                 if row['evidence'] and not (folder / row['evidence']).exists()]
    coverage = [row.to_json() for row in statistics.coverage(plan, attempts)]
    if coverage != run['coverage']:
        problems.append('the coverage of run.json differs from the attempts')
    check('accounting', len(plan), problems)

    problems = []
    fresh = json.loads(json.dumps(statistics.summarize(run, plan, cases, attempts, observations, saved['definitions'])))
    for name in sorted(set(fresh) | set(saved)):
        if fresh.get(name) != saved.get(name):
            problems.append(f'{name} of metrics.json differs from the calculation')
    table = folder / RUN_FILES['comparisons']
    if not table.is_file() or table.read_text(encoding='utf-8') != statistics.comparison_csv(fresh['comparisons']):
        problems.append('comparisons.csv differs from the calculation')
    check('calculations', len(fresh['aggregates']) + len(fresh['comparisons']), problems)

    problems, count = [], 0
    for path in sorted(folder.rglob('*.md')):
        if '.work' in path.parts or path.name == RUN_FILES['bibliography'] or model.PUBLIC in path.relative_to(folder).parts:
            continue
        for match in LINK.finditer(path.read_text(encoding='utf-8')):
            target = (match[1] or match[2]).partition('#')[0]
            if target and not re.match(r'[a-z]+:', target):
                count += 1
                if not (path.parent / target).exists():
                    problems.append(f'{path.relative_to(folder)} links to the absent file {target}')
    check('links', count, problems)

    from .runner import build_pages
    pages, faults = build_pages(folder)
    problems = [f'renderer {name}: {reason}' for name, reason in faults.items()]
    problems += [f'{name} differs from the page that the saved evidence gives' for name, data in sorted(pages.items())
                 if not (folder / name).is_file() or (folder / name).read_bytes() != data]
    check('pages', len(pages), problems)
    return dict(run=folder.name, status='VERIFIED' if all(row['passed'] for row in checks) else 'FAILED', checks=checks)

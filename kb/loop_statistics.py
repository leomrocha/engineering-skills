"""Statistics of the iterations of the improvement loops (kb/IMPROVEMENT-LOOP.md, section "Statistics").

Command: uv run python -B kb/loop_statistics.py [--root DIR] build [--loops DIR]... [--file FILE]
Command: uv run python -B kb/loop_statistics.py [--root DIR] show [--file FILE] [--area A] [--target T] [--measure NAME] [--limit N|all]
Command: uv run python -B kb/loop_statistics.py [--root DIR] compare --file FILE
Command: uv run python -B kb/loop_statistics.py [--root DIR] wave [--file FILE] [--cutoff ISO]
Command: uv run python -B kb/loop_statistics.py [--root DIR] page [--file FILE] [--to DIR]

The files report.json and cleanup.json supply iteration rows. DreamOn supplies a cumulative JSON projection.
The SQLite file _local/improvement-statistics.sqlite3 holds their rows. An absent value stays null with its cause.
Each command prints one JSON object. Exit code 0: done. Exit code 1: incomplete, with the cause. Exit code 2: wrong input.
"""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import sys

PACKAGE = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(PACKAGE), str(PACKAGE / 'kb')) if entry not in sys.path]

import settings
from checks import record_stop
from kb.dreamon_report import REPORTS

DREAMON = REPORTS / "cumulative.json"
FILE = Path('_local/improvement-statistics.sqlite3')
PAGE_FOLDER = Path('_local/improvement-statistics')
REPORT, CLEANUP = 'report.json', 'cleanup.json'
LIMIT = 5000
VERSION = 1                                     # version of the definition of each measure that this module derives
NO_CAUSE = 'the report gives no cause'
NOT_MEASURED = 'not measured'
MOMENTS = ('before', 'after')
COMPARED = ('definition_version', 'unit', 'cases', 'conditions')
# The measures of the plan that no program of the loop records.
WITHOUT_SOURCE = (('agent_tool_calls', 'calls', 'lower'), ('answers_used', 'ratio', 'higher'), ('search_seconds', 's', 'lower'))
FINDING_STATE = {'closed': 'fixed', 'reopened': 'not fixed', 'open': 'not fixed', 'not fixed': 'not fixed'}
COLUMNS = {
    'iteration': ('iteration_id', 'loop', 'number', 'area', 'target', 'commit_id', 'started', 'ended', 'report', 'report_sha256'),
    'measure': ('iteration_id', 'name', 'moment', 'definition_version', 'value', 'unit', 'cases', 'conditions', 'better',
                'absent_cause', 'source_file', 'source_sha256'),
    'issue': ('iteration_id', 'ref', 'count_before', 'count_after', 'returns', 'state'),
    'change': ('iteration_id', 'position', 'commit_id', 'proposal', 'cause', 'test', 'result'),
    'cleanup': ('iteration_id', 'class', 'files', 'bytes', 'source_file', 'source_sha256')}
SCHEMA = """
CREATE TABLE IF NOT EXISTS iteration(iteration_id TEXT PRIMARY KEY, loop TEXT NOT NULL, number INTEGER NOT NULL, area TEXT,
  target TEXT, commit_id TEXT, started TEXT, ended TEXT, report TEXT NOT NULL, report_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS measure(iteration_id TEXT NOT NULL, name TEXT NOT NULL, moment TEXT NOT NULL,
  definition_version, value, unit TEXT, cases INTEGER, conditions TEXT, better TEXT, absent_cause TEXT, source_file TEXT NOT NULL,
  source_sha256 TEXT NOT NULL, PRIMARY KEY(iteration_id, name, moment));
CREATE TABLE IF NOT EXISTS issue(iteration_id TEXT NOT NULL, ref TEXT NOT NULL, count_before INTEGER, count_after INTEGER,
  returns INTEGER, state TEXT);
CREATE TABLE IF NOT EXISTS change(iteration_id TEXT NOT NULL, position INTEGER NOT NULL, commit_id TEXT, proposal TEXT, cause TEXT,
  test TEXT, result TEXT, PRIMARY KEY(iteration_id, position));
CREATE TABLE IF NOT EXISTS cleanup(iteration_id TEXT NOT NULL, class TEXT NOT NULL, files INTEGER, bytes INTEGER,
  source_file TEXT NOT NULL, source_sha256 TEXT NOT NULL, PRIMARY KEY(iteration_id, class));
CREATE TABLE IF NOT EXISTS dreamon_summary(
  source_file TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL, schema_version INTEGER NOT NULL, summary TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wave_event(
  source_path TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL, event TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wave_replay(
  singleton INTEGER PRIMARY KEY CHECK(singleton = 1), diagnostics TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS measure_name ON measure(name, moment);
CREATE INDEX IF NOT EXISTS issue_ref ON issue(ref);
"""


class Refused(Exception):
    """Wrong input: exit code 2."""


class Incomplete(Exception):
    """An operation without its result: exit code 1."""


def relative(root, path):
    """The path for a reply and a stored row: relative to root, with ~ for the home folder, else absolute."""
    path = Path(os.path.abspath(path))
    for base, start in ((Path(root), ''), (Path(root).resolve(), ''), (Path.home(), '~/')):
        if path.is_relative_to(base):
            return start + str(path.relative_to(base))
    return str(path)


def within(root, path):
    path = Path(path).expanduser()
    return path if path.is_absolute() else Path(root) / path


def read_object(data, name):
    try:
        value = json.loads(data)
    except (ValueError, RecursionError) as error:
        raise ValueError(f'{name} holds no JSON: {error}') from None
    if not isinstance(value, dict):
        raise ValueError(f'{name} holds no JSON object')
    return value


# The rows of one report

def whole(value):
    """An integer that a cell of SQLite holds."""
    return isinstance(value, int) and not isinstance(value, bool) and -2 ** 63 <= value < 2 ** 63


def number(value):
    return whole(value) or isinstance(value, float) and math.isfinite(value)


def row(name, moment, value, unit, cases, conditions, better, cause=None):
    return dict(name=name, moment=moment, definition_version=VERSION, value=value, unit=unit, cases=cases, conditions=conditions,
                better=better, absent_cause=None if value is not None else cause)


def without_source():
    return [row(name, 'after', None, unit, None, None, better, NOT_MEASURED) for name, unit, better in WITHOUT_SOURCE]


def derived(report):
    """The statistics of a report of kb/improve.py from its sections. A value that the sections do not hold stays null."""
    def section(value, *names):
        for name in names:
            value = value.get(name) if isinstance(value, dict) else None
        return value

    identity = section(report, 'identity') or {}
    kb = identity.get('kb')
    causes = {(item.get('step'), item.get('measure')): item.get('error')
              for item in section(report, 'missing_inputs', 'unavailable_measures') or [] if isinstance(item, dict)}
    measures = []
    sides = {moment: section(report, 'measures', moment) for moment in MOMENTS}

    def cause(moment, key):
        step = 'measure' if moment == 'before' else 'measure-after'
        return causes.get((step, key)) or causes.get((step, 'measures.json'))

    names = {}
    for moment in MOMENTS:
        for check in section(sides[moment], 'competency_queries') or {} if isinstance(
                section(sides[moment], 'competency_queries'), dict) else {}:
            names[check] = 'competency_queries'
        if isinstance(section(sides[moment], 'held_out'), dict):
            names['held_out'] = 'held_out'
    for check, key in (names or {'all': 'competency_queries'}).items():
        for moment in MOMENTS:
            found = section(sides[moment], key) if key == 'held_out' else section(sides[moment], key, check)
            found = found if isinstance(found, dict) else {}
            value = found.get('not_passed')
            measures.append(row(f'failing_questions.{check}', moment, value if number(value) else None, 'questions',
                                found.get('blocks') if whole(found.get('blocks')) else None, dict(kb=kb, check=check), 'lower',
                                cause(moment, key)))
    for moment in MOMENTS:
        tests = section(sides[moment], 'tests')
        tests = tests if isinstance(tests, dict) else {}
        counts = [tests[key] for key in ('failures', 'errors', 'unexpected_successes') if number(tests.get(key))]
        selection = identity.get('iteration_tests')
        measures.append(row('failing_tests', moment, sum(counts) if counts else None, 'tests',
                            tests.get('ran') if whole(tests.get('ran')) else None,
                            dict(tests=selection) if selection else None, 'lower', cause(moment, 'tests')))
    left = section(report, 'findings', 'not_fixed') or {}
    for moment in MOMENTS:
        value = left.get(moment)
        measures.append(row('findings_not_fixed', moment, value if number(value) else None, 'findings', 1, dict(kb=kb), 'lower',
                            'the report holds no count of the findings that are not fixed'))
    tasks = [task for task in section(report, 'tasks', 'tasks') or [] if isinstance(task, dict)]
    done = section(report, 'tasks', 'by_program')
    measures.append(row('level_1_tasks_by_program', 'after', done / len(tasks) if tasks and whole(done) else None, 'ratio', len(tasks) or None, {},
                        'higher', 'the report does not name who did each task' if tasks else 'the report lists no task'))
    issues, seen = [], set()
    for key in ('reopened', 'closed', 'opened'):
        for item in section(report, 'findings', key) or []:
            ref = f'{item.get("check")} {item.get("item")}'
            if ref not in seen:
                seen.add(ref)
                # A finding of the list reopened returned one time at least.
                returns = item.get('reopen_count', 1 if key == 'reopened' else None)
                issues.append(dict(ref=ref, count_before=None, count_after=None, returns=returns,
                                   state=FINDING_STATE.get(item.get('status'), item.get('status'))))
    changes = [dict(commit=item.get('commit'), proposal=item.get('proposal'), cause=item.get('cause'), test=None,
                    result=item.get('status')) for item in section(report, 'changes_and_proposals', 'builder_changes') or []]
    return dict(iteration=dict(area='knowledge', target=identity.get('target_name') or kb, number=identity.get('iteration'),
                               commit=identity.get('commit_at_end'), start=None, end=None),
                measure=measures + without_source(), issue=issues, change=changes)


def cell(value):
    return value if value is None or isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)


def rows_of_report(report, iteration_id=None, source=None, digest=None):
    """The rows of the tables iteration, measure, issue and change of one report.

    The key statistics gives them, else the sections of a report of an earlier version. ValueError names a wrong row."""
    try:
        statistics = report['statistics'] if 'statistics' in report else derived(report)
    except (AttributeError, TypeError) as error:
        raise ValueError(f'a section of the report has a wrong type: {error}') from None
    if not isinstance(statistics, dict):
        raise ValueError('statistics is no object')
    head = statistics.get('iteration')
    if not isinstance(head, dict) or not whole(head.get('number')):
        raise ValueError('the report holds no iteration number')
    lists = {}
    for name in ('measure', 'issue', 'change'):
        lists[name] = statistics.get(name) or []
        if not isinstance(lists[name], list) or not all(isinstance(item, dict) for item in lists[name]):
            raise ValueError(f'statistics.{name} is no list of objects')
    loop = str(Path(iteration_id).parent) if iteration_id is not None else None
    result = dict(iteration=[dict(iteration_id=iteration_id, loop=loop, number=head['number'], area=cell(head.get('area')),
                                  target=cell(head.get('target')), commit_id=cell(head.get('commit')), started=cell(head.get('start')),
                                  ended=cell(head.get('end')), report=source, report_sha256=digest)],
                  measure=[], issue=[], change=[])
    seen = set()
    for item in lists['measure']:
        name, moment, value = item.get('name'), item.get('moment'), item.get('value')
        text = f'measure {name!r}, moment {moment!r}'
        if not isinstance(name, str) or not name or moment not in MOMENTS:
            raise ValueError(f'{text}: a measure needs a name and the moment before or after')
        if (name, moment) in seen:
            raise ValueError(f'{text}: a second row with this name and moment')
        seen.add((name, moment))
        if value is not None and not number(value):
            raise ValueError(f'{text}: the value {value!r} is no number of 64 bits')
        if item.get('cases') is not None and not whole(item['cases']):
            raise ValueError(f'{text}: the count of the cases {item["cases"]!r} is no integer of 64 bits')
        if item.get('conditions') is not None and not isinstance(item['conditions'], dict):
            raise ValueError(f'{text}: the conditions are no object')
        if item.get('better') not in (None, 'lower', 'higher'):
            raise ValueError(f'{text}: better is {item["better"]!r} and not lower, higher or null')
        version = item.get('definition_version')
        if version is not None and not isinstance(version, str) and not number(version):
            raise ValueError(f'{text}: the version of the definition is no number of 64 bits and no text')
        result['measure'].append(dict(
            iteration_id=iteration_id, name=name, moment=moment, definition_version=version, value=value, unit=cell(item.get('unit')),
            cases=item.get('cases'), conditions=None if item.get('conditions') is None else cell(item['conditions']),
            better=item.get('better'), absent_cause=None if value is not None else cell(item.get('absent_cause')) or NO_CAUSE,
            source_file=source, source_sha256=digest))
    for item in lists['issue']:
        if not isinstance(item.get('ref'), str):
            raise ValueError(f'issue {item.get("ref")!r}: an issue needs the reference of its group')
        for key in ('count_before', 'count_after', 'returns'):
            if item.get(key) is not None and not whole(item[key]):
                raise ValueError(f'issue {item["ref"]!r}: {key} is no integer of 64 bits')
        result['issue'].append(dict(iteration_id=iteration_id, ref=item['ref'], count_before=item.get('count_before'),
                                    count_after=item.get('count_after'), returns=item.get('returns'), state=cell(item.get('state'))))
    for position, item in enumerate(lists['change'], 1):
        result['change'].append(dict(iteration_id=iteration_id, position=position, commit_id=cell(item.get('commit')),
                                     **{key: cell(item.get(key)) for key in ('proposal', 'cause', 'test', 'result')}))
    return encoded(result)


def encoded(tables):
    """The rows. ValueError names a text that SQLite cannot store: JSON permits one half of a surrogate pair."""
    for table, rows in tables.items():
        for item in rows:
            for key, value in item.items():
                if isinstance(value, str) and any('\ud800' <= sign <= '\udfff' for sign in value):
                    raise ValueError(f'{table}: {key} holds a text without a UTF-8 form: {ascii(value)}')
    return tables


def rows_of_cleanup(cleanup, iteration_id, source, digest):
    """The rows of the table cleanup. A cleanup.json without classes comes from an earlier version, which removed the files of
    iterations only."""
    classes = cleanup.get('classes')
    if classes is None:
        removed = cleanup.get('removed')
        if not isinstance(removed, list):
            raise ValueError('cleanup.json holds no list removed')
        classes = [{'class': 'iteration-file', 'files': len(removed), 'bytes': cleanup.get('bytes')}]
    if not isinstance(classes, list) or not all(
            isinstance(item, dict) and isinstance(item.get('class'), str)
            and all(item.get(key) is None or whole(item[key]) for key in ('files', 'bytes')) for item in classes):
        raise ValueError('cleanup.json holds a wrong list classes')
    if len({item['class'] for item in classes}) < len(classes):
        raise ValueError('cleanup.json names one class two times')
    return encoded(dict(cleanup=[{'iteration_id': iteration_id, 'class': item['class'], 'files': item.get('files'),
                                  'bytes': item.get('bytes'), 'source_file': source, 'source_sha256': digest} for item in classes]))['cleanup']


def read_report(root, path):
    """(rows, SHA-256) of one file report.json."""
    data = Path(path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    return rows_of_report(read_object(data, REPORT), relative(root, Path(path).parent), relative(root, path), digest), digest


def read_cleanup(root, path):
    data = Path(path).read_bytes()
    return rows_of_cleanup(read_object(data, CLEANUP), relative(root, Path(path).parents[1]), relative(root, path),
                           hashlib.sha256(data).hexdigest())


def read_dreamon(root):
    """Read the fixed DreamOn projection and retain only its aggregate summary."""
    path = root / DREAMON
    if path.resolve() != path:
        raise ValueError('DreamOn projection uses a symbolic link')
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError('expected a regular DreamOn projection file')
    data = path.read_bytes()
    projection = read_object(data, DREAMON)
    version = projection.get('schema_version')
    summary = projection.get('summary')
    if type(version) is not int or version != 1 or not isinstance(summary, dict) or not whole(summary.get('iterations')):
        raise ValueError('unsupported DreamOn summary schema')
    if not isinstance(summary.get('work'), dict) or set(summary['work']) != {'ordinary', 'improvement'}:
        raise ValueError('DreamOn summary lacks ordinary or improvement work')
    serialized = json.dumps(summary, allow_nan=False, ensure_ascii=True, sort_keys=True)
    return str(DREAMON), hashlib.sha256(data).hexdigest(), version, serialized


def stored_dreamon(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dreamon_summary'").fetchone():
        return None
    return db.execute('SELECT source_file, source_sha256, schema_version, summary '
                      'FROM dreamon_summary WHERE source_file = ?', (str(DREAMON),)).fetchone()


# The SQLite file

@contextmanager
def writer(path):
    """One program at a time writes the statistics."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def names(table):
    return ', '.join(COLUMNS[table])


def insert(db, table, rows):
    db.executemany(f'INSERT INTO {table}({names(table)}) VALUES({", ".join("?" * len(COLUMNS[table]))})',
                   [[item[key] for key in COLUMNS[table]] for item in rows])


def stored_rows(db, table, iteration_id):
    return [dict(zip(COLUMNS[table], values)) for values in
            db.execute(f'SELECT {names(table)} FROM {table} WHERE iteration_id = ? ORDER BY rowid', (iteration_id,))]


def store(path, iteration_id, tables):
    """Replace the rows of one iteration in the given tables in one transaction, and read them again. Result: the counts."""
    path = Path(path)
    with writer(path):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(SCHEMA)
            with db:
                for table, rows in tables.items():
                    db.execute(f'DELETE FROM {table} WHERE iteration_id = ?', (iteration_id,))
                    insert(db, table, rows)
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            for table, rows in tables.items():
                if stored_rows(db, table, iteration_id) != rows:
                    raise ValueError(f'the stored rows of the table {table} differ from the report')
    return {table: len(rows) for table, rows in tables.items()}


def loop_folders(root):
    return [Path(within(root, settings.value('IMPROVEMENT_LOOP_WORK', 'tmp/improvement-loop'))) / 'loops']


def report_files(folders):
    """The files report.json of LOOPS/*/iteration-N/, in the order of the loop and the number."""
    found = [path for folder in folders for path in Path(folder).glob(f'*/iteration-*/{REPORT}') if path.parent.name[10:].isdecimal()]
    return sorted(set(found), key=lambda path: (str(path.parents[1]), int(path.parent.name[10:])))


def stored_wave_events(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'wave_event'").fetchone():
        return []
    return [dict(path=path, digest=digest, event=json.loads(event)) for path, digest, event in
            db.execute("SELECT source_path, source_sha256, event FROM wave_event ORDER BY source_path")]


def wave_report(root, path, *, cutoff=None, since=None, scopes=None, operation=None, thread=None):
    from harness import wave_events     # The report of an iteration (derived) works in a folder without this program.

    with closing(opened(root, path)) as db:
        records = stored_wave_events(db)
        has_projection = db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'wave_replay'").fetchone()
        replay = db.execute("SELECT diagnostics FROM wave_replay WHERE singleton = 1").fetchone() if has_projection else None
    report = wave_events.summarize(records, cutoff=cutoff, since=since, scopes=scopes, operation=operation, thread=thread)
    report.setdefault("events", records)
    return dict(report, file=relative(root, path), replay=json.loads(replay[0]) if replay else None)


def build(root, folders, path):
    """Write the SQLite file again from the reports. The rows of an iteration without a readable report stay."""
    from harness import wave_events

    unreadable, tables, counts, kept = [], [], dict.fromkeys(COLUMNS, 0), []

    def fault(file, error):
        unreadable.append(dict(path=relative(root, file), reason=f'{type(error).__name__}: {error}'))

    path = Path(path)
    snapshot, retained_dreamon = None, False
    retained_wave = []
    with writer(path):
        wave, wave_faults = wave_events.replay(root)
        unreadable.extend(wave_faults)
        wave_by_path = {row['path']: row for row in wave}
        try:
            snapshot = read_dreamon(Path(root).resolve())
        except (OSError, ValueError, RecursionError) as error:
            fault(Path(root) / DREAMON, error)
        for report in report_files(folders):
            try:
                rows, _ = read_report(root, report)
            except (OSError, ValueError, TypeError, AttributeError) as error:
                fault(report, error)
                continue
            cleanup = report.parent / 'report' / CLEANUP
            try:
                if cleanup.is_file():
                    rows['cleanup'] = read_cleanup(root, cleanup)
            except (OSError, ValueError, TypeError, AttributeError) as error:
                fault(cleanup, error)
            tables.append(rows)
        known = {rows['iteration'][0]['iteration_id'] for rows in tables}
        damaged = False
        if path.is_file():
            try:
                with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
                    for (name,) in db.execute('SELECT iteration_id FROM iteration ORDER BY loop, number').fetchall():
                        old = {table: stored_rows(db, table, name) for table in COLUMNS}
                        if name not in known:
                            tables.append(old)
                            kept.append(name)
                        elif any(item['path'].startswith(name + '/report/') for item in unreadable):
                            next(rows for rows in tables if rows['iteration'][0]['iteration_id'] == name)['cleanup'] = old['cleanup']
                    if snapshot is None:
                        snapshot = stored_dreamon(db)
                        retained_dreamon = snapshot is not None
                    for row in stored_wave_events(db):
                        if row['path'] not in wave_by_path:
                            retained_wave.append(row['path'])
                            wave_by_path[row['path']] = row
            except (sqlite3.DatabaseError, ValueError) as error:
                fault(path, error)
                damaged = True
        part = path.with_name(path.name + '.part')
        part.unlink(missing_ok=True)
        fd = os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(part)) as db:
            db.executescript(SCHEMA)
            with db:
                for rows in tables:
                    for table, items in rows.items():
                        insert(db, table, items)
                        counts[table] += len(items)
                if snapshot is not None:
                    db.execute('INSERT INTO dreamon_summary VALUES(?, ?, ?, ?)', snapshot)
                db.executemany('INSERT INTO wave_event VALUES(?, ?, ?)', (
                    (row['path'], row['digest'], json.dumps(row['event'], ensure_ascii=False))
                    for row in wave_by_path.values()
                ))
                db.execute('INSERT INTO wave_replay VALUES(1, ?)', (
                    json.dumps(dict(unreadable=wave_faults, retained_without_input=retained_wave), ensure_ascii=False),
                ))
        if damaged:         # the bytes of an unreadable file stay beside the new one
            os.replace(path, path.with_name(path.name + '.unreadable'))
        os.replace(part, path)
    result = dict(file=relative(root, path), rows=counts, unreadable=unreadable, kept_without_report=kept)
    if snapshot is not None:
        result['dreamon'] = dict(source_file=snapshot[0], source_sha256=snapshot[1], retained=retained_dreamon)
    result['wave'] = dict(receipts=len(wave_by_path), retained_without_input=retained_wave)
    return result


# The comparison

def compare(before, after, pair):
    """One comparison of two rows of the table measure. A row that an iteration does not hold is None with its place."""
    sides = []
    for item in (before, after):
        sides.append(dict(iteration=item['iteration_id'], moment=item['moment'], value=item['value'], unit=item['unit'],
                          cases=item['cases'], conditions=None if item['conditions'] is None else json.loads(item['conditions']),
                          definition_version=item['definition_version'], source_file=item.get('source_file'),
                          source_sha256=item.get('source_sha256')))
    start, end = sides
    result = dict(measure=after['name'], area=after['area'], target=after['target'], pair=pair, **{'from': start, 'to': end},
                  result=None, difference=None, different=[], reason=None, assessment_version=2, change=None,
                  assessment='UNKNOWN', assessment_reason='A component observation alone cannot establish a goal benefit.')
    absent = [f'{side["iteration"]}, {side["moment"]}: {item["absent_cause"]}'
              for side, item in zip(sides, (before, after)) if side['value'] is None]
    if absent:
        return dict(result, result='not measured', reason='; '.join(absent))
    different = [key for key in COMPARED if start[key] is None or start[key] != end[key]]
    if different:
        reason = '; '.join(f'{key}: {"unknown" if None in (start[key], end[key]) else "differs"}' for key in different)
        return dict(result, result='not comparable', different=different, reason=reason)
    difference = end['value'] - start['value']
    better = after['better'] if after['better'] == before['better'] else None
    kind = ('equal' if not difference else 'changed' if better is None else
            'improvement' if (difference < 0) == (better == 'lower') else 'regression')
    return dict(result, result='changed' if difference else 'equal', difference=difference, change=difference,
                historical=dict(version=1, direction_only=kind))


def comparisons(measures):
    """The pairs before-after of each iteration, and the pair of the values after of two iterations of one loop, area and target."""
    series = {}
    for item in measures:
        series.setdefault((item['loop'], item['area'], item['target'], item['name']), {}).setdefault(
            (item['number'], item['iteration_id']), {})[item['moment']] = item
    result = []
    for rounds in series.values():
        earlier = None
        for key in sorted(rounds):
            sides = rounds[key]
            any_side = next(iter(sides.values()))
            for moment in MOMENTS:
                sides.setdefault(moment, dict(any_side, moment=moment, **dict.fromkeys((*COMPARED, 'value', 'better')),
                                              absent_cause='the report holds no row for this moment', present=False))
            result.append(compare(sides['before'], sides['after'], 'before-after'))
            if sides['after'].get('present', True):
                if earlier is not None:
                    result.append(compare(earlier, sides['after'], 'iterations'))
                if earlier is None or sides['after']['value'] is not None or earlier['value'] is None:
                    earlier = sides['after']
    return result


def opened(root, path):
    path = Path(path)
    if not path.is_file():
        raise Incomplete(f'no statistics file {relative(root, path)}. The command build writes it')
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def show(root, path, area=None, target=None, measure=None, limit=LIMIT):
    """The comparisons, the issues that returned and the removed bytes of the stored iterations."""
    def read(db, table, order):
        keys = ('loop', 'number', 'area', 'target')
        rows = db.execute(f'SELECT {", ".join("t." + key for key in COLUMNS[table])}, {", ".join("i." + key for key in keys)} '
                          f'FROM {table} t JOIN iteration i USING(iteration_id) ORDER BY i.loop, i.number, {order}')
        return [item for values in rows if (item := dict(zip((*COLUMNS[table], *keys), values)))
                and area in (None, item['area']) and target in (None, item['target'])]

    with closing(opened(root, path)) as db:
        measures = [item for item in read(db, 'measure', 't.rowid') if measure in (None, item['name'])]
        returned = [dict(iteration=item['iteration_id'], area=item['area'], target=item['target'],
                         **{key: item[key] for key in ('ref', 'count_before', 'count_after', 'returns', 'state')})
                    for item in read(db, 'issue', 't.rowid') if (item['returns'] or 0) > 0]
        cleanup = [{'iteration': item['iteration_id'], 'area': item['area'], 'target': item['target'],
                    **{key: item[key] for key in ('class', 'files', 'bytes')}} for item in read(db, 'cleanup', 't.class')]
        snapshot = stored_dreamon(db) if area is target is measure is None else None
    found = comparisons(measures)
    shown = [rows if limit is None else rows[:limit] for rows in (found, returned, cleanup)]
    options = ''.join(f' --{name} {json.dumps(value)}' for name, value in
                      (('area', area), ('target', target), ('measure', measure)) if value is not None)
    cut = any(len(part) < len(rows) for part, rows in zip(shown, (found, returned, cleanup)))
    result = dict(comparisons=shown[0], returned=shown[1], cleanup=shown[2], total=len(found), shown=len(shown[0]),
                  returned_total=len(returned), cleanup_total=len(cleanup),
                  next=f'show --file {json.dumps(relative(root, path))}{options} --limit all' if cut else None)
    if snapshot is not None:
        source, digest, version, summary = snapshot
        result['dreamon'] = dict(source_file=source, source_sha256=digest, schema_version=version,
                                 summary=json.loads(summary))
    return result


# The page

def write_page(root, path, folder):
    """One local HTML file with each measure over the iterations, the differences, the returned issues and the removed bytes."""
    from harness.benchmark.render import charts, doc

    reply = show(root, path, limit=None)
    with closing(opened(root, path)) as db:
        rows = [dict(zip((*COLUMNS['measure'], 'loop', 'number', 'area', 'target'), values)) for values in db.execute(
            f'SELECT {", ".join("m." + key for key in COLUMNS["measure"])}, loop, number, area, target FROM measure m '
            'JOIN iteration USING(iteration_id) ORDER BY area, target, name, loop, number, moment DESC')]
        iterations = db.execute('SELECT iteration_id, area, target, commit_id, started, ended FROM iteration '
                                'ORDER BY loop, number').fetchall()
    page, drawings = doc.Page('index', 'Statistics of the improvement loops'), {}
    page.heading(page.title, 1)
    page.table('Iterations', ('iteration', 'area', 'target', 'commit', 'start', 'end'), iterations)

    def table(caption, results):
        page.table(caption, ('measure', 'area', 'target', 'pair', 'from', 'to', 'Before', 'After', 'unit', 'Change', 'result', 'Assessment',
                             'reason'),
                   [[item['measure'], item['area'], item['target'], item['pair'], item['from']['iteration'], item['to']['iteration'],
                     item['from']['value'], item['to']['value'], item['to']['unit'], item['change'], item['result'], item['assessment'],
                     item['reason'] or item['assessment_reason']] for item in reply['comparisons'] if item['result'] in results])

    page.heading('Issues that returned')
    page.table('Issues that returned', ('issue', 'iteration', 'area', 'target', 'count before', 'count after', 'returns', 'state'),
               [[item[key] for key in ('ref', 'iteration', 'area', 'target', 'count_before', 'count_after', 'returns', 'state')]
                for item in reply['returned']])
    page.heading('Removed files')
    page.table('Removed files', ('iteration', 'class', 'files', 'bytes'),
               [[item[key] for key in ('iteration', 'class', 'files', 'bytes')] for item in reply['cleanup']])
    page.heading('Measures')
    series = {}
    for item in rows:
        series.setdefault((item['area'], item['target'], item['name']), []).append(item)
    for (area, target, name), items in series.items():
        title = f'{name}, {doc.show(area)}, {doc.show(target)}'
        page.heading(title, 3)
        panels = {}
        for item in items:          # one axis holds values of one definition, unit, count of cases and set of conditions
            panels.setdefault(tuple(item[key] for key in COMPARED), []).append(item)
        drawings[f'{len(drawings) + 1}'] = charts.bars(title, [dict(
            title=f'definition {doc.show(version)}, cases {doc.show(cases)}, conditions {doc.show(conditions)}', unit=doc.show(unit),
            direction=part[0]['better'], rows=[dict(label=f'{item["iteration_id"]}, {item["moment"]}', value=item['value'],
                                                    note=item['absent_cause'] or '') for item in part])
            for (version, unit, cases, conditions), part in panels.items()])
        page.chart(f'{len(drawings)}', title)
    page.heading('Each comparison')
    table('Each comparison', ('equal', 'changed', 'not comparable', 'not measured'))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / 'index.html.part'
    part.write_text(doc.local_html([page], {name: drawing for name, (drawing, _) in drawings.items()}), encoding='utf-8')
    os.replace(part, folder / 'index.html')
    return dict(page=relative(root, folder / 'index.html'))


def count(value):
    if value == 'all':
        return None
    if not value.isdecimal() or int(value) < 1:
        raise argparse.ArgumentTypeError('expected a positive number or all')
    return int(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=PACKAGE, metavar='DIR', help='repository of the loops')
    commands = parser.add_subparsers(dest='command', required=True)
    native = commands.add_parser('native-usage', help='read native response counters for explicit session turns')
    native.add_argument('--transcript', required=True, type=Path)
    native.add_argument('--session', required=True)
    native.add_argument('--turn', required=True, action='append')
    native.add_argument('--cutoff', required=True)
    recover = commands.add_parser('recover-wave', help='retry Wave receipts from an owned saved DreamOn iteration')
    recover.add_argument('--iteration', required=True)
    recover.add_argument('--session', help='original session when the iteration has one')
    commands.add_parser('compare').add_argument('--file', type=Path, required=True, metavar='FILE')
    for name in ('build', 'show', 'page', 'wave'):
        sub = commands.add_parser(name)
        sub.add_argument('--file', type=Path, default=FILE, metavar='FILE')
        if name == 'build':
            sub.add_argument('--loops', type=Path, action='append', metavar='DIR', help='folder of the loop folders')
        if name == 'show':
            sub.add_argument('--area')
            sub.add_argument('--target')
            sub.add_argument('--measure', metavar='NAME')
            sub.add_argument('--limit', type=count, default=LIMIT, metavar='N|all')
        if name == 'wave':
            sub.add_argument('--cutoff', metavar='ISO')
            sub.add_argument('--since', metavar='ISO')
            sub.add_argument('--scope', action='append', help='exact recorded scope label, repeat to include more')
            sub.add_argument('--operation', help='exact scope operation, transport caller or tool')
            sub.add_argument('--thread', help='exact recorded project thread')
        if name == 'page':
            sub.add_argument('--to', type=Path, default=PAGE_FOLDER, metavar='DIR')
    a = parser.parse_args(argv)
    code = 0
    try:
        if not a.root.is_dir():
            raise Refused(f'--root {a.root}: no folder')
        root = a.root.resolve()
        file = within(root, getattr(a, 'file', FILE))
        if a.command == 'native-usage':
            from harness import wave_events

            reply = wave_events.native_usage(root, a.transcript, a.session, a.turn, a.cutoff)
        elif a.command == 'recover-wave':
            from harness.dreamon_run import recover_wave
            from harness.state import Store

            reply = recover_wave(Store(root, a.session), a.iteration)
            if reply['status'] == 'PARTIAL':
                code = 1
        elif a.command == 'compare':
            from kb.goal_comparison import assess, markdown
            source = read_object(file.read_bytes(), str(file))
            reply = assess(source.get('before'), source.get('after'), source.get('policy'))
            reply['markdown'] = markdown(reply)
        elif a.command == 'build':
            folders = [within(root, folder) for folder in a.loops or []]
            absent = [str(folder) for folder in folders if not folder.is_dir()]
            if absent:
                raise Refused(f'--loops {", ".join(absent)}: no folder')
            reply = build(root, folders or loop_folders(root), file)
            if reply['unreadable']:
                code, reply = 1, dict(reply, cause=f'{len(reply["unreadable"])} files gave no rows; unreadable names them')
        elif a.command == 'wave':
            reply = wave_report(root, file, cutoff=a.cutoff, since=a.since, scopes=a.scope, operation=a.operation, thread=a.thread)
        elif a.command == 'show':
            reply = show(root, file, a.area, a.target, a.measure, a.limit)
        else:
            reply = write_page(root, file, within(root, a.to))
    except Refused as error:
        record_stop(error)
        code, reply = 2, dict(status='refused', cause=str(error))
    except (Incomplete, OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        code, reply = 1, dict(status='stopped', cause=str(error))
    print(json.dumps(reply, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())

"""Improvement of the engine from the issues of the project log (kb/IMPROVEMENT-LOOP.md, section "Issues of the project log").

Command: uv run python -B kb/engine_loop.py [--root DIR] findings --out DIR [--area engine|project] [--log DIR] [--targets FILE] [--limit N|all]
Command: uv run python -B kb/engine_loop.py [--root DIR] brief --out DIR --item ITEM
Command: uv run python -B kb/engine_loop.py [--root DIR] propose --out DIR --change FILE [--no-sandbox]
Command: uv run python -B kb/engine_loop.py [--root DIR] apply --out DIR --proposal FILE [--no-sandbox]
Command: uv run python -B kb/engine_loop.py [--root DIR] report --out DIR [--limit N|all]
Command: uv run python -B kb/engine_loop.py [--root DIR] end --out DIR

--root is the Git repository of the change. DIR of --out lies under tmp/ or _local/ of it, and Git ignores DIR. Each command
prints one JSON object. Exit code 0: done. Exit code 1: refused, with the key cause. Exit code 2: wrong input.

--area names what the loop improves: engine (the default) or project. DIR keeps this name, and each area has its own pointer.
findings compacts the log (skills/verified-improvement/logbook.py), reads all its groups, writes DIR/findings.jsonl and then
moves the pointer of the area (improvement or improvement-project). A stop between both writes repeats the read and changes no line. brief writes the task of the
agent text skills/knowledge-curation/agents/verified-improvement.md. propose tests a change before and after its patch and
writes a proposal. apply tests it again, commits it and appends the state fixed to the log. report shows each issue and
writes nothing. end reads the waiting entries, writes report.json and report.md of the iteration, sets its end in
DIR/iterations.jsonl and runs the cleanup (kb/loop_cleanup.py). The next findings then starts the next iteration.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import improve
import loop_custody
from checks import record_stop

PACKAGE = Path(__file__).resolve().parents[1]
LOGBOOK = PACKAGE / 'skills/verified-improvement/logbook.py'
PROMPT = PACKAGE / 'skills/knowledge-curation/agents/verified-improvement.md'
_spec = importlib.util.spec_from_file_location('project_logbook', LOGBOOK)
logbook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logbook)

READERS = dict(engine='improvement', project='improvement-project')      # the pointer of each area
LIMIT = 500
# A finding of a knowledge base loop that a program wrote into the log. No loop takes its own output back.
OWN_CASE = 'loop-finding-'
# The order of the states of several unfinished defects of one issue: the first one that occurs names the issue.
UNFINISHED = ('running', 'not fixed', 'not confirmed', 'partly fixed', 'not started')
# The state of a line that a program of an earlier version wrote without the key log_state.
STATUS_STATE = {'closed': 'fixed', 'reopened': 'not fixed', 'open': 'not fixed', 'not fixed': 'not fixed'}
CONTEXT = ('project', 'scope', 'units', 'conditions')
LINE_END = re.compile(r'(:\d+(-\d+)?|#.*)$')
# The keys of a change file that a change can leave out: the expected gain and one case against the change.
OPTIONAL_KEYS = ('expected_gain', 'against')
# The keys of a refusal that comes before the first test run and before a commit.
REFUSED = dict(propose=dict(proposal=None, before={}, after={}), apply=dict(commit=None, log_entry=None))


class Stopped(Exception):
    """A refused operation: the cause for the reply with the exit code 1."""


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


@contextmanager
def locked(out):
    """One command at a time writes DIR. A second one gets a refusal."""
    out.mkdir(parents=True, exist_ok=True)
    with (out / 'engine.lock').open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stopped(f'another command of kb/engine_loop.py writes {out}') from None
        yield


def engine_errors(data, root=None):
    """The errors of the key engine of targets.json: unique names, the kind files and paths. With root, each path is
    tracked by Git, or is present in a copy of the files without a repository."""
    entries = data.get('engine') if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        return ['the key engine is no list with a target']
    repository = root is not None and improve.git(root, 'rev-parse', '--show-toplevel').stdout.strip() == str(Path(root).resolve())
    errors, names = [], Counter(entry.get('name') for entry in entries if isinstance(entry, dict)
                                and isinstance(entry.get('name'), str))
    for index, entry in enumerate(entries):
        name = entry.get('name') if isinstance(entry, dict) else None
        if not isinstance(name, str) or not improve.TARGET_NAME.match(name):
            errors.append(f'engine[{index}]: name is no target name')
            continue
        shape = {key: value for key, value in entry.items() if key != 'name'}
        found = improve.check_kind_entry(f'engine entry {name}', shape, {'files': improve.TARGET_KINDS['files']})
        if not found and not improve.text_list(entry['paths']):
            found = [f'engine entry {name}: paths is no non-empty list of texts']
        elif not found and root is not None:
            found = [f'engine entry {name}: path {path} is no tracked path' for path in entry['paths']
                     if not (improve.tracked(root, path) if repository else (Path(root) / path).exists())]
        errors += found
    return errors + [f'engine entry {name}: the name occurs {count} times' for name, count in names.items() if count > 1]


def component_paths(component, root):
    """The paths that the component of a log entry names. A part with a space gives its first word only when that word
    holds a slash, so a sentence names no path."""
    found = []
    for part in component.replace('`', '').split(','):
        words = part.split()
        if not words or (len(words) > 1 and '/' not in words[0]):
            continue
        path = LINE_END.sub('', words[0]).removeprefix(str(root) + '/').removeprefix('./').rstrip('/')
        if path and not path.startswith('/') and '..' not in Path(path).parts:
            found.append(path)
    return found


def component_target(component, targets, folders, root):
    """The engine target with the longest path that holds the component, or None. A file of a knowledge base belongs to no
    engine target. One component gives one target at most."""
    for path in component_paths(component, root):
        if any(improve.covers(folder, path) for folder in folders):
            continue
        held = [(len(Path(place).parts), entry['name']) for entry in targets for place in entry['paths']
                if improve.covers(place, path)]
        if held:
            return max(held)[1]
    return None


def issue_state(group):
    """The present state of an issue and True when the issue returned after its last end."""
    states = [defect['state'] for defect in group['defects']]
    left = [state or 'not fixed' for state in states if state not in logbook.ENDED]
    ends = [logbook.position(step['ref']) for defect in group['defects'] for step in defect['history']
            if step['state'] in logbook.ENDED]
    returned = bool(group['returns']) and logbook.position(group['returns'][-1]['ref']) > max(ends)
    if not left:
        return ('not fixed' if returned else 'obsolete' if set(states) == {'obsolete'} else 'fixed'), returned
    if len(left) < len(states) and not returned:
        return 'partly fixed', False
    return min(left, key=UNFINISHED.index), returned


def read_groups(log):
    """Return the log ID, verified groups and the ranges that could not be verified."""
    damage = []
    try:
        for _ in range(60):  # another process can compact the log now
            compacted = logbook.compact(log)
            if compacted['state'] != 'running':
                for diagnostic in compacted.get('diagnostics', ()):
                    if diagnostic['state'] == 'pending':
                        damage.append(dict(diagnostic, state='not readable',
                                           reason='damaged segment or event: '+str(diagnostic['failures'])))
                    else:
                        damage.append(diagnostic)
                break
            time.sleep(0.5)
        else:
            damage.append(dict(state='not readable', reason='another compaction still runs; the waiting entries are absent'))
    except (OSError, ValueError, KeyError, TypeError) as error:
        damage.append(dict(state='not readable', reason=f'the compaction stopped: {error}'))
    with logbook.directory(log) as fd:
        store = logbook.load(fd)
        reply = logbook.groups_reply(store, None, 0, None)
        return store.state['id'], reply, damage + reply['damaged']


def area_of(out):
    """The area of DIR. A folder of an earlier version belongs to the area engine."""
    return (improve.stored_value(out / 'engine.json') or {}).get('area') or 'engine'


def settings_of(root, out, log=None, targets=None, area=None):
    """The log and the targets of DIR: the options, else DIR/engine.json of the last call, else the default paths."""
    stored = improve.stored_value(out / 'engine.json') or {}
    if area and (stored or iteration_lines(out) or highest_folder(out)) and area != area_of(out):
        raise improve.Refusal([f'--area {area}: {out} holds iterations of the area {area_of(out)}; name another folder'])
    log = improve.repo_path(root, log or stored.get('log') or '_local/project-log').resolve()
    targets = improve.repo_path(root, targets or stored.get('targets') or 'tools/improvement-loop/targets.json').resolve()
    if not (log / 'state.json').is_file():
        raise improve.Refusal([f'--log {log}: no project log'])
    data = improve.read_json(targets, 'targets file')
    errors = engine_errors(data)
    if errors:
        raise improve.Refusal([f'targets file {targets}: {error}' for error in errors])
    improve.write_json(out / 'engine.json', dict(
        area=area or area_of(out), log=relative(root, log), targets=relative(root, targets)))
    return log, data['engine']


def relative(root, path):
    path = Path(path)
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def import_observations(root, out, area, log, targets, findings, *, before_write=None):
    """Project exact owned observation identities into the existing ignored loop folder."""
    for name in ('engine.lock', 'engine.json', 'engine.json.part', 'findings.jsonl', 'findings.jsonl.part'):
        path = loop_custody.local_path(root, out / name)
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise Stopped(f'unsafe observation import path {name}')
    if before_write is not None:
        before_write()
    with locked(out):
        settings = dict(area=area, log=relative(root, log), targets=relative(root, targets))
        previous = improve.stored_value(out / 'engine.json')
        if previous is not None and previous != settings:
            raise Stopped('existing engine settings differ from the observation source')
        path = out / 'findings.jsonl'
        lines = improve.read_findings(path)
        held = {line['item'] for line in lines if line.get('check') == improve.LOG_CHECK}
        additions = [line for line in findings if line['item'] not in held]
        if additions:
            if previous is None:
                if before_write is not None:
                    before_write()
                improve.write_json(out / 'engine.json', settings)
            if before_write is not None:
                before_write()
            improve.write_jsonl(path, lines + additions)


def import_groups(root, out, log, targets):
    """Read all groups of the log into DIR/findings.jsonl, then move the pointer of the area. Result: the counts of the
    reply, the lines and the groups by item."""
    store, reply, damaged = read_groups(log)
    folders = improve.kb_folders(root)
    path = out / 'findings.jsonl'
    lines = improve.read_findings(path)
    known, items = {}, {}
    for line in lines:
        if line.get('check') == improve.LOG_CHECK:
            items[line['item']] = line
    for line in items.values():
        if line.get('journal_links'):
            continue  # One journal reference can hold several independent defects.
        target = items.get(line.get('joined_into'), line)
        for ref in line.get('refs') or []:
            known[line.get('log', store), ref] = target
        for case in line.get('cases') or []:
            known.setdefault((json.dumps(line.get('context'), sort_keys=True), case), target)
    counts = dict(new=0, returned=0, ended=0, skipped_own=0, without_occurrence=0)
    without, groups = [], {}
    for group in sorted(reply['groups'], key=lambda row: logbook.position(row['refs'][0])):
        cases = [defect['case'] for defect in group['defects']]
        refs = group['refs'] + group['duplicates']
        context = {key: group['context'][key] for key in CONTEXT if key in group['context']}
        keys = [(store, ref) for ref in refs] + [(json.dumps(context, sort_keys=True), case) for case in cases if case]
        same = []
        for key in keys:
            if key in known and known[key] not in same and known[key]['item'] not in groups:
                same.append(known[key])
        found = {name: component for component in group['components']
                 if (name := component_target(component, targets, folders, root))}
        if not same:
            if cases and all((case or '').startswith(OWN_CASE) for case in cases):
                counts['skipped_own'] += 1
                continue
            if not group['count']:
                counts['without_occurrence'] += 1
                continue
            if not found:
                without.append(dict(item=cases[0] or refs[0], components=group['components'], count=group['count']))
                continue
        state, returned = issue_state(group)
        ended = state in logbook.ENDED
        if ended and any(row['state'] == 'not readable' for row in damaged):
            continue  # An unreadable occurrence may reopen a case that a verified event ends.
        counts['ended'] += ended
        returns = len(group['returns'])
        if same:
            line = min(same, key=lines.index)
        elif ended:
            continue
        else:
            item = next(name for name in (cases[0], refs[0], f'{store}:{refs[0]}') if name and name not in items)
            line = dict(check=improve.LOG_CHECK, item=item, kb=None, first_iteration=None, last_iteration=None,
                        status=None, closed_by=None, targets=[], reopened_by=None, reopen_count=0)
            lines.append(line)
            items[item] = line
            counts['new'] += 1
        if returns > (line.get('reopen_count') or 0):
            counts['returned'] += 1
            last = group['returns'][-1]
            line.update(reopen_count=returns, reopened_by=dict(iteration=None, step='findings', target_name=None,
                                                               ref=last['ref'], date=last['date']))
        for name in found:
            improve.add_target(line, name)
        line.update(cause='builder', status='closed' if ended else 'reopened' if returned else 'not fixed',
                    affected=group['count'], occurrences=group['count'], first=group['first'], last=group['last'],
                    component=next(iter(found.values()), line.get('component')), components=group['components'],
                    text=group['cause'], cases=[case for case in cases if case], refs=refs, context=context, log=store,
                    log_state=state)
        groups[line['item']] = group
        for other in same:
            if other is not line:
                other.update(status='closed', joined_into=line['item'])
    improve.write_jsonl(path, lines)
    before = after = None
    reader = READERS[area_of(out)]
    with logbook.directory(log) as fd:
        entry = logbook.load(fd)
        before = after = entry.pointer(reader)
        end = reply['pointer']
        # An unreadable entry stays waiting: the pointer then names no entry that this reader did not read.
        if end and logbook.position(end) > logbook.position(before) and not any(
                row['state'] == 'not readable' and
                (not row.get('first') or logbook.position(row['first']) <= logbook.position(end))
                for row in damaged):
            logbook.action(entry, argparse.Namespace(action='advance', reader=reader, ref=end, back=False))
            after = end
    improve.write_jsonl(out / 'without-target.jsonl', without)
    return dict(pointer=dict(before=before, after=after), groups=reply['total'], **counts,
                without_target=without, damaged=damaged), lines, groups


def issues(lines):
    """The lines of the project log that stand for one issue: no line that another one took over."""
    return [line for line in lines if line.get('check') == improve.LOG_CHECK and not line.get('joined_into')]


def rank(line):
    return -(line.get('reopen_count') or 0), -(line.get('occurrences') or 0), str(line['item'])


def page(rows, limit, command):
    shown = rows if limit is None else rows[:limit]
    more = None if len(shown) == len(rows) else f'{len(shown)} of {len(rows)} rows. Next call: {command} --limit all'
    return shown, more


def find_line(lines, item):
    """The line of an issue by its item. A line that another one took over gives that one."""
    found = next((line for line in lines if line.get('check') == improve.LOG_CHECK and line['item'] == item), None)
    while found is not None and found.get('joined_into'):
        found = next((line for line in lines if line.get('check') == improve.LOG_CHECK
                      and line['item'] == found['joined_into']), None)
    return found


def unfinished_line(lines, item):
    line = find_line(lines, item)
    if line is None:
        raise Stopped(f'the item {item!r} is no issue of findings.jsonl; findings reads the log')
    if line['status'] not in improve.OPEN_STATUSES:
        raise Stopped(f'the issue {line["item"]!r} has the state {state_of(line)}, so it needs no change')
    return line


def state_of(line):
    """The state of an issue for the report. A commit without its log entry is a correction without its record."""
    if line.get('commit') and not line.get('log_entry'):
        return 'not confirmed'
    return line.get('log_state') or STATUS_STATE.get(line.get('status'), 'not fixed')


def iteration_lines(out):
    return improve.read_jsonl(out / 'iterations.jsonl')


def highest_folder(out):
    return max((int(path.name[10:]) for path in out.glob('iteration-*') if path.name[10:].isdecimal()), default=None)


def iteration_folder(out):
    """The number and the folder of the iteration without an end. A folder of an earlier version has no line, and its highest
    iteration continues."""
    lines = iteration_lines(out)
    if lines and lines[-1].get('end'):
        raise Stopped(f'iteration {lines[-1]["iteration"]} has its end; findings starts the next one')
    number = lines[-1]['iteration'] if lines else highest_folder(out) or 1
    return number, out / f'iteration-{number}'


def issue_counts(lines):
    return {str(line['item']): dict(ref=(line.get('refs') or [line['item']])[0], count=line.get('occurrences'),
                                    returns=line.get('reopen_count') or 0, state=state_of(line)) for line in issues(lines)}


def start_iteration(root, out, lines):
    """Append the line of a new iteration when the last one has its end or no line exists, and store the counts of its start."""
    path, records = out / 'iterations.jsonl', iteration_lines(out)
    if records and not records[-1].get('end'):
        return
    earlier = highest_folder(out)
    if not records and earlier is not None:         # an earlier version started this iteration and stored no start
        improve.write_jsonl(path, [dict(iteration=earlier, start=None, end=None, commit=None)])
        return
    number = (records[-1]['iteration'] if records else 0) + 1
    improve.write_json(out / f'iteration-{number}/start/issues.json', issue_counts(lines))
    head = improve.git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}').stdout.strip() or None
    improve.write_jsonl(path, [*records, dict(iteration=number, start=improve.now(), end=None, commit=head)])


def next_number(folder, pattern):
    return max((int(found.group(1)) for path in folder.glob('*') if (found := re.fullmatch(pattern, path.name))),
               default=0) + 1


def command_findings(root, out, a):
    with locked(out):
        log, targets = settings_of(root, out, a.log, a.targets, a.area)
        reply, lines, _ = import_groups(root, out, log, targets)
        if not getattr(a, 'if_needed', False) or any(row['status'] in improve.OPEN_STATUSES for row in issues(lines)):
            start_iteration(root, out, lines)
    rows = sorted((line for line in issues(lines) if line['status'] in improve.OPEN_STATUSES), key=rank)
    command = f'findings --out {relative(root, out)}'
    shown, more = page([dict(item=line['item'], status=line['status'], state=state_of(line),
                             occurrences=line.get('occurrences'), returns=line['reopen_count'], targets=line['targets'],
                             component=line.get('component'), refs=line.get('refs') or [], text=line.get('text'))
                        for line in rows], a.limit, command)
    without, rest = page(reply['without_target'], a.limit, command)
    total = len(reply['without_target'])
    return 0, dict(reply, log=relative(root, log), file=relative(root, out / 'findings.jsonl'), findings=shown,
                   total=len(rows), shown=len(shown), next=more or rest, without_target=without,
                   without_target_total=total, without_target_file=relative(root, out / 'without-target.jsonl'))


def command_brief(root, out, a):
    with locked(out):
        log, targets = settings_of(root, out)
        line = unfinished_line(improve.read_findings(out / 'findings.jsonl'), a.item)
        _, folder = iteration_folder(out)
        briefs, changes = folder / 'briefs', folder / 'changes'
        number = next((int(path.stem) for path in sorted(briefs.glob('*.json')) if not (changes / path.name).exists()
                       and (improve.stored_value(path) or {}).get('item') == line['item']),
                      None) or next_number(briefs, r'(\d+)\.json')
        entries, absent = [], []
        with logbook.directory(log) as fd:
            store = logbook.load(fd)
            for ref in line['refs']:
                try:
                    entries.append(dict(logbook.action(store, argparse.Namespace(action='original', ref=ref)), ref=ref))
                except (OSError, ValueError, KeyError, IndexError, EOFError) as error:
                    absent.append(dict(ref=ref, reason=str(error)))
        paths = [path for entry in targets if entry['name'] in line['targets'] for path in entry['paths']]
        folders = improve.kb_folders(root)
        listed = improve.git(root, 'ls-files', '--', *paths).stdout.splitlines() if paths else []
        changes.mkdir(parents=True, exist_ok=True)
        brief, change = briefs / f'{number}.json', changes / f'{number}.json'
        patch = change.with_suffix('.patch')
        improve.write_json(brief, dict(
            number=number, item=line['item'], finding=line, entries=entries, absent_entries=absent,
            components=[path for name in line['components'] for path in component_paths(name, root)], target_paths=paths,
            target_files=[name for name in listed if not any(improve.covers(place, name) for place in folders)],
            prompt=str(PROMPT), change_file=str(change), patch_file=str(patch), change_keys=improve.CHANGE_KEYS,
            optional_keys=OPTIONAL_KEYS,
            rules=['Write the change as a unified diff relative to the repository root into patch_file. Change no tracked file.',
                   'The patch holds its test. At least one test of the key tests fails before the change, and each one '
                   'passes after it.',
                   'After the change, the command runs each test of a changed test file, and each one must pass in the test '
                   'sandbox. Put the test into a file of its own when a present test of the file cannot run there.',
                   f'Write change_file last, with the keys change_keys. The key finding holds [{{"check": "{improve.LOG_CHECK}", '
                   f'"item": ITEM}}].',
                   'Add the key expected_gain: the measure that the change moves, with its value before and the expected value. Add '
                   'the key against: one case that speaks against the change. Leave out a key without a known content.',
                   f'{improve.GENERIC_RULE[0].upper()}{improve.GENERIC_RULE[1:]}.']))
    return 0, dict(status='brief', item=line['item'], brief=str(brief), prompt=str(PROMPT), change=str(change),
                   patch=str(patch), entries=len(entries), absent_entries=absent,
                   next=f'propose --out {relative(root, out)} --change {relative(root, change)}')


def read_change(root, path):
    """The change file and its patch. Refusal for a file without the keys CHANGE_KEYS."""
    try:
        path = loop_custody.local_path(root, improve.repo_path(root, path))
    except ValueError as error:
        raise improve.Refusal([str(error)]) from None
    change = improve.read_json(path, 'change file')
    errors = improve.change_errors(change)
    if not errors:
        errors = [f'{key} is no text' for key in OPTIONAL_KEYS if change.get(key) is not None
                  and not (isinstance(change[key], str) and change[key].strip())]
    if errors:
        raise improve.Refusal([f'change file {path}: {error}' for error in errors])
    if change['patch'] is None:
        raise Stopped('the change file names no patch')
    if not change['tests']:
        raise Stopped('the change names no test, so no proof exists')
    if not change['finding']:
        raise Stopped('the change names no finding')
    try:
        return change, loop_custody.sibling_patch(root, path, change['patch'])
    except ValueError as error:
        raise Stopped(str(error)) from None


def command_propose(root, out, a):
    with locked(out):
        change, patch = read_change(root, a.change)
        path = out / 'findings.jsonl'
        lines, keys, found = improve.read_findings(path), [], []
        for key in change['finding']:
            if not isinstance(key, dict) or key.get('check') != improve.LOG_CHECK:
                raise Stopped(f'the finding {json.dumps(key)} is no issue of the project log (check {improve.LOG_CHECK})')
            line = unfinished_line(lines, key.get('item'))
            if line not in found:
                found.append(line)
                keys.append(dict(kb=None, check=improve.LOG_CHECK, item=line['item'], cause='builder'))
        if error := improve.one_issue_error([line['item'] for line in found]):
            raise Stopped(error)
        text = patch.read_text(encoding='utf-8')
        files = improve.parse_patch(text)['files']
        errors = ['the patch names no file'] if not files else improve.path_errors(
            files) or loop_custody.patch_file_errors(root, patch, files)
        if errors:
            raise Stopped('; '.join(errors))
        number, folder = iteration_folder(out)
        proposals = folder / 'proposals'
        name = next_number(proposals, r'P-(\d+)\..*')
        pinned = {}
        if found[0].get('journal_links'):
            if files != [found[0]['component']]:
                raise Stopped('the patch must address only the journal component')
            head = improve.git(root, 'rev-parse', '--verify', 'HEAD').stdout.strip()
            if not head or improve.dirty_error(root, files):
                raise Stopped('the observation proposal needs a clean component and a checkpoint')
            pinned = dict(checkpoint=head, journal_links=found[0]['journal_links'])
        proof = improve.replay(root, patch, files, change['tests'], folder / 'trials' / str(name))
        reply = dict(status='refused', proposal=None, cause=proof['cause'], before=proof['before'], after=proof['after'])
        if proof['cause']:
            return 1, reply
        scope = improve.scope_check(root, files, keys, [path])
        targets = sorted({target for line in found for target in line['targets']})
        proposal = improve.write_proposal(
            proposals, name, number, dict(change, finding=[dict(check=key['check'], item=key['item']) for key in keys]),
            files, text, proof['test_result'], root, targets[0] if len(targets) == 1 else None, keys,
            replay={key: proof[key] for key in ('before', 'after', 'patch_sha256')}, blocks_apply=scope['errors'], **pinned,
            **{key: change[key] for key in OPTIONAL_KEYS if change.get(key) is not None})
        if pinned:
            return 0, dict(reply, status='proposal', proposal=str(proposal), cause=None, scope=scope['scope'],
                           blocks_apply=scope['errors'], next='/eng_sk_dreamon review')
        for line in found:
            line['cause_text'] = change['cause']
        improve.write_jsonl(path, lines)
        return 0, dict(reply, status='proposal', proposal=str(proposal), cause=None, scope=scope['scope'],
                       blocks_apply=scope['errors'],
                       next=f'apply --out {relative(root, out)} --proposal {relative(root, proposal)}')


def applied_commit(root, path, proposal, patch, files):
    """The commit of an earlier call for this proposal, or None. A patch that applies to HEAD again is not in it."""
    if improve.git(root, 'apply', '--cached', '--check', str(patch)).returncode == 0:
        return None
    others = {(improve.stored_value(name) or {}).get('commit') for name in path.parent.glob('P-*.apply.json')
              if name != path.with_suffix('.apply.json')}
    receipt = improve.stored_value(path.with_suffix('.apply.json')) or {}
    current = receipt.get('message') or improve.public_change_message(files=files)
    legacy = improve.commit_message(proposal['iteration'], files, proposal['reason'], proposal.get('round'))
    return (improve.commit_of_patch(root, patch, files, current, None, others)
            or improve.commit_of_patch(root, patch, files, improve.public_change_message(), None, others)
            or improve.commit_of_patch(root, patch, files, legacy, None, others))


def record_fixed(log, line, group, proposal, stored, commit):
    """Append the state fixed for each unfinished defect of the issue: one entry for each case, and one for the defects
    without a case. An event ID that the log holds adds nothing. Result: the references."""
    prefix = 'engine-loop-' + digest(json.dumps([stored, line['item'], commit]))[:24]
    with logbook.directory(log) as fd:
        held = {row['event_id']: ref for ref, row in logbook.load(fd).after(None)
                if str(row.get('event_id')).startswith(prefix)}
    left = [defect for defect in group['defects'] if defect['state'] not in logbook.ENDED]
    if group['returns']:
        left += [defect for defect in group['defects'] if defect['case'] == group['returns'][-1]['case'] and defect not in left]
    cases = list(dict.fromkeys(defect['case'] for defect in left or group['defects'][:1]))
    refs = []
    for case in cases:
        ident = f'{prefix}-{digest(case or "")[:8]}'
        if ident in held:
            refs.append(held[ident])
            continue
        named = dict(case=case) if case else dict(same_cause_as=line['refs'][0])
        cause = ' '.join(proposal['cause'].split())
        if len(cause) <= logbook.CANDIDATE_TEXT_LIMIT:
            named['cause'] = cause
        event = dict(line['context'], **named, event_id=ident, kind='correction', author='kb/engine_loop.py', outcome='fixed',
                     text=f'{proposal["reason"].strip()}\nCommit {commit}. Each named test passes after the change, and at '
                          f'least one fails before it: {", ".join(proposal["tests"])}.',
                     refs=dict(commit=commit, tests=proposal['tests'], proposal=stored))
        if line.get('component'):
            event['component'] = line['component']
        done = subprocess.run([sys.executable, '-B', str(LOGBOOK), str(log), 'append'], input=json.dumps(event),
                              capture_output=True, text=True)
        if done.returncode:
            raise ValueError(done.stderr.strip() or 'the log took no entry')
        refs.append(json.loads(done.stdout)['ref'])
    return refs


def command_apply(root, out, a, *, before_effect=None):
    with locked(out):
        try:
            path = loop_custody.local_path(root, improve.repo_path(root, a.proposal))
        except ValueError as error:
            raise improve.Refusal([str(error)]) from None
        if path.parent.name != 'proposals' or path.parents[2] != out:
            raise improve.Refusal([f'proposal {path}: the file lies outside {out}/iteration-N/proposals'])
        proposal = improve.read_json(path, 'proposal file')
        missing = [key for key in improve.PROPOSAL_KEYS if not isinstance(proposal, dict) or key not in proposal]
        if missing:
            raise improve.Refusal([f'proposal file {path}: key {key} missing' for key in missing])
        keys = proposal['finding_keys']
        if not isinstance(keys, list) or not keys or not all(
                isinstance(key, dict) and key.get('check') == improve.LOG_CHECK for key in keys):
            raise Stopped('the proposal names no issue of the project log')
        try:
            patch = loop_custody.sibling_patch(root, path, proposal['patch'])
        except ValueError as error:
            raise Stopped(str(error)) from None
        if any(re.fullmatch('journal-[0-9a-f]{64}', str(key.get('item'))) for key in keys):
            lines = improve.read_findings(out / 'findings.jsonl')
            if before_effect is None or len(keys) != 1:
                raise Stopped('journal corrections require the guarded DreamOn handler')
            line = unfinished_line(lines, keys[0]['item'])
            if not line.get('journal_links') or line['journal_links'] != proposal.get('journal_links'):
                raise Stopped('journal links differ from the proposal')
            return improve.apply_proposal(root, path, before_effect=before_effect)
        log, targets = settings_of(root, out)
        _, lines, groups = import_groups(root, out, log, targets)
        found = []
        for key in keys:
            line = find_line(lines, key.get('item'))
            if line is None:
                raise Stopped(f'the item {key.get("item")!r} is no issue of findings.jsonl')
            if line not in found:
                found.append(line)
        if error := improve.one_issue_error([line['item'] for line in found]):
            raise Stopped(error)
        # DreamOn checked its private receipt before reaching this path. Only
        # the standalone command may use the legacy proposal receipt lookup.
        commit = (applied_commit(root, path, proposal, patch, improve.parse_patch(
            patch.read_text(encoding='utf-8'))['files']) if before_effect is None else None)
        if commit is None:
            for line in found:
                unfinished_line(lines, line['item'])
            code, result = improve.apply_proposal(root, path, before_effect=before_effect)
            if code:
                return 1, dict(status='refused', commit=None, log_entry=None, cause=result['cause'])
            commit = result['commit']
        stored = relative(root, path)
        for line in found:
            if line.get('commit') != commit:
                line.update(commit=commit, tests=proposal['tests'], proposal=stored, log_entry=None)
        improve.write_jsonl(out / 'findings.jsonl', lines)
        refs = {}
        try:
            for line in found:
                if line['log_entry'] is None:
                    group = groups.get(line['item'])
                    if group is None:
                        raise ValueError(f'the log gives no readable entry of the issue {line["item"]!r}')
                    refs[line['item']] = record_fixed(log, line, group, proposal, stored, commit)[0]
            if refs:
                _, lines, _ = import_groups(root, out, log, targets)
        except (OSError, ValueError, KeyError) as error:
            return 1, dict(status='applied', commit=commit, log_entry=None,
                           cause=f'the commit exists and the log entry is absent: {error}. Repeat the call')
        for line in lines:
            if line['item'] in refs and line.get('check') == improve.LOG_CHECK:
                line['log_entry'] = refs[line['item']]
        improve.write_jsonl(out / 'findings.jsonl', lines)
        entries = [find_line(lines, line['item'])['log_entry'] for line in found]
        return 0, dict(status='applied', commit=commit, log_entry=entries[0], log_entries=entries, cause=None,
                       states={line['item']: state_of(find_line(lines, line['item'])) for line in found})


def command_report(root, out, a):
    path = out / 'findings.jsonl'
    if not path.is_file():
        raise improve.Refusal([f'no findings file {path}; findings writes it'])
    rows = [dict(item=line['item'], state=state_of(line), occurrences=line.get('occurrences'),
                 returns=line.get('reopen_count') or 0, targets=line['targets'], refs=line.get('refs') or [],
                 component=line.get('component'), commit=line.get('commit'), tests=line.get('tests') or [])
            for line in sorted(issues(improve.read_findings(path)), key=rank)]
    states = dict(Counter(row['state'] for row in rows))
    waiting = None
    log = improve.repo_path(root, (improve.stored_value(out / 'engine.json') or {}).get('log') or '_local/project-log')
    try:
        with logbook.directory(log.resolve()) as fd:
            store = logbook.load(fd)
            waiting = store.waiting(store.pointer(READERS[area_of(out)]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    shown, more = page(rows, a.limit, f'report --out {relative(root, out)}')
    text = [f'{len(rows)} issues: ' + (', '.join(f'{count} {state}' for state, count in states.items()) or 'none') + '.']
    text += [f'{row["item"]}: returned {row["returns"]} times after a correction, {row["occurrences"]} occurrences, '
             f'state {row["state"]}.' for row in shown if row['returns']]
    if waiting:
        text.append(f'{waiting} entries of the log wait for the command findings, and this report leaves them out.')
    elif waiting is None:
        text.append('The count of the waiting entries is absent: the program cannot read the log.')
    return 0, dict(findings=shown, states=states, total=len(rows), shown=len(shown), next=more, waiting=waiting,
                   text='\n'.join(text))


def development_measures(start, end, changes, tests):
    """Keep resource consumption separate from the effect on later use."""
    import loop_statistics
    try:
        left, right = (datetime.fromisoformat(value) for value in (start, end))
        seconds = (right - left).total_seconds() if left.tzinfo and right.tzinfo and right >= left else None
    except (ValueError, TypeError, OverflowError):
        seconds = None
    scope = dict(basis='iteration including waits', start=start, end=end)
    measures = [loop_statistics.row('development_elapsed_s', 'after', seconds, 's', 1, scope, None,
                                    'missing, invalid or reversed iteration times'),
                loop_statistics.row('applied_proposals', 'after', sum(row['result'] == 'applied' for row in changes),
                                    'proposals', len(changes), scope, None)]
    for field, unit in (('ran', 'executions'), ('passed_count', 'test IDs'), ('skipped', 'test IDs'),
                        ('elapsed_s', 's')):
        values = [value for record in tests if isinstance(record, dict)
                  and loop_statistics.number(value := record.get(field)) and value >= 0]
        total = sum(values) if values and len(values) == len(tests) else None
        measures.append(loop_statistics.row('candidate_' + field, 'after', total, unit, len(tests),
                                           dict(scope, recorded=len(values)), None,
                                           f'{len(values)} of {len(tests)} candidate runs supply {field}'))
    return measures


def engine_report(root, out, number, folder, line, lines, end):
    """The report of one iteration: its issues, its changes and the statistics (kb/loop_statistics.py)."""
    import loop_statistics
    stored = improve.stored_value(folder / 'start/issues.json')
    before, after = stored or {}, issue_counts(lines)
    log = next((item['log'] for item in issues(lines) if item.get('log')), None)
    found = {str(item['item']): item for item in issues(lines)}
    rows = [dict(item=item, ref=now['ref'], state=now['state'], count_before=before.get(item, {}).get('count'), count_after=now['count'],
                 returns=now['returns'], targets=found[item]['targets'], component=found[item].get('component'),
                 log_refs=found[item].get('refs', []), cause=found[item].get('text'),
                 commit=found[item].get('commit')) for item, now in after.items()]
    changes, tests = [], []
    for path in sorted((folder / 'proposals').glob('P-*.json')):
        proposal = improve.stored_value(path)
        if proposal is None or path.name.endswith('.apply.json'):
            continue
        name = relative(root, path)
        tests.append(proposal.get('test_result'))
        commit = next((item.get('commit') for item in found.values() if item.get('proposal') == name), None)
        changes.append(dict(commit=commit, proposal=name, cause=proposal.get('cause'), test=', '.join(proposal.get('tests') or []),
                            result='applied' if commit else 'proposal', files=proposal.get('files'),
                            reason=proposal.get('reason'), expected_gain=proposal.get('expected_gain'),
                            blocks_apply=proposal.get('blocks_apply')))
    counted = dict(repeated_issues=lambda item: (item['count'] or 0) >= improve.MIN_OCCURRENCES,
                   returned_issues=lambda item: item['returns'] > 0, findings_not_fixed=lambda item: item['state'] not in logbook.ENDED)
    measures = [loop_statistics.row(name, moment, None if values is None else sum(map(test, values.values())), 'issues', 1,
                                    dict(log=log) if log else None, 'lower', 'the iteration stored no counts at its start')
                for name, test in counted.items() for moment, values in (('before', stored), ('after', after))]
    commit = improve.git(root, 'rev-parse', '--verify', '-q', 'HEAD^{commit}').stdout.strip() or None
    measures.extend(development_measures(line.get('start'), end, changes, tests))
    return dict(
        identity=dict(area=area_of(out), iteration=number, commit_at_start=line.get('commit'), commit_at_end=commit, start=line.get('start'),
                      end=end),
        issues=rows, changes=changes,
        statistics=dict(
            iteration=dict(area=area_of(out), target=out.name, number=number, commit=commit, start=line.get('start'), end=end),
            measure=measures + [loop_statistics.row('level_1_tasks_by_program', 'after', None, 'ratio', None, None, 'higher',
                                                    loop_statistics.NOT_MEASURED)] + loop_statistics.without_source(),
            issue=[{key: item[key] for key in ('ref', 'count_before', 'count_after', 'returns', 'state')} for item in rows],
            change=changes))


def report_text(report):
    def text(value):
        return 'not measured' if value is None else improve.report_value(value)

    identity = report['identity']
    issues, changes = report['issues'], report['changes']
    implemented = sum(item['result'] == 'applied' for item in changes)
    fixed = sum(item['state'] == 'fixed' for item in issues)
    lines = [f'# DreamOn {identity["area"]} improvement · iteration {identity["iteration"]}', '',
             'This iteration checks project log issues and proposed corrections. '
             f'The log marks {fixed} of {len(issues)} issues as fixed. '
             f'DreamOn applied {implemented} of {len(changes)} proposals.', '',
             '## 1. Identity', '']
    lines += [f'- `{key}`: {text(value)}' for key, value in report['identity'].items()]
    lines += ['', '## 2. Measures', '']
    lines += [f'- `{item["name"]}`, {item["moment"]}: {text(item["value"])}' + (f' {item["unit"]}' if item['value'] is not None else
              f' ({item["absent_cause"]})') for item in report['statistics']['measure']]
    lines += ['', '## 3. Changes', '']
    for item in changes:
        result = (f'DreamOn applied the change in `{item["commit"]}`.' if item.get('commit')
                  else 'DreamOn has no application commit for this proposal.')
        lines += [f'### {item.get("reason") or item["proposal"]}', '', result, '',
                  f'- Proposal `{item["proposal"]}`', f'- Cause — {item["cause"]}',
                  f'- Test — {item["test"]}', f'- Expected effect — {item.get("expected_gain") or "not stated"}']
        lines.extend(f'- Affected file `{name}`' for name in item.get('files') or [])
        lines.extend(f'- Application limit — {reason}' for reason in item.get('blocks_apply') or [])
        lines.append('')
    if not changes:
        lines.append('The iteration contains no proposals.')
    lines += ['', '## 4. Issues', '']
    for item in issues:
        refs = item.get('log_refs') or ([item['ref']] if item.get('ref') else [])
        lines += [f'- `{item.get("component") or item["item"]}` — {item.get("cause") or item["item"]}',
                  f'  The log reports **{item["state"]}** for `{item["item"]}`. '
                  f'Occurrence count before and after — {text(item["count_before"])} → {text(item["count_after"])}. '
                  f'Return count — {item["returns"]}.']
        if refs:
            lines.append('  Project log entries — ' + ', '.join(f'`{ref}`' for ref in refs))
    if not issues:
        lines.append('The iteration contains no issues.')
    lines += ['', '## 5. Measurement coverage', '',
              'Development time includes waits. Candidate counts cover proposal tests only. '
              'An execution count can exceed the number of distinct test IDs. '
              'The report counts changes through DreamOn separately from direct development. '
              'A passing test or a smaller issue count alone cannot show a saving or establish engineering validity. '
              'This report lacks attributed host model calls, tokens, cost, CPU time, peak memory and later exposure.']
    return '\n'.join(lines) + '\n'


def command_end(root, out, a):
    # Import at the call: kb/loop_cleanup.py imports this module.
    import loop_cleanup
    if not (out / 'findings.jsonl').is_file():
        raise improve.Refusal([f'no findings file {out / "findings.jsonl"}; findings writes it'])
    loop_cleanup.read_policy(root)      # a wrong policy file stops the command before the iteration has its end
    with locked(out):
        number, folder = iteration_folder(out)
        log, targets = settings_of(root, out)
        _, lines, _ = import_groups(root, out, log, targets)
        records = iteration_lines(out) or [dict(iteration=number, start=None, end=None, commit=None)]
        end = improve.now()
        report = engine_report(root, out, number, folder, records[-1], lines, end)
        improve.write_json(folder / improve.REPORT_FILE, report)
        (folder / improve.REPORT_TEXT).write_text(report_text(report), encoding='utf-8')
        records[-1]['end'] = end
        improve.write_jsonl(out / 'iterations.jsonl', records)
        reply = loop_cleanup.end_iteration(root, out, number, log=log)
    return loop_cleanup.exit_code(reply), dict(reply, iteration=number, report=relative(root, folder / improve.REPORT_TEXT))


COMMANDS = dict(findings=command_findings, brief=command_brief, propose=command_propose, apply=command_apply,
                report=command_report, end=command_end)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=PACKAGE, metavar='DIR', help='Git repository of the change')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in COMMANDS:
        sub = commands.add_parser(name)
        sub.add_argument('--out', required=True, metavar='DIR')
        if name == 'findings':
            sub.add_argument('--if-needed', action='store_true', help='start only for an open finding')
            sub.add_argument('--area', choices=tuple(READERS), help='what the loop improves (default: the area of DIR, else engine)')
            sub.add_argument('--log', metavar='DIR', help='project log (default _local/project-log)')
            sub.add_argument('--targets', metavar='FILE', help='default tools/improvement-loop/targets.json')
        if name in ('findings', 'report'):
            sub.add_argument('--limit', type=logbook.count, default=LIMIT, metavar='N|all')
        if name == 'brief':
            sub.add_argument('--item', required=True)
        if name in ('propose', 'apply'):
            sub.add_argument('--change' if name == 'propose' else '--proposal', required=True, metavar='FILE')
            sub.add_argument(improve.NO_SANDBOX, action='store_true',
                             help='run the tests without the sandbox, with all rights of the user')
    a = parser.parse_args(argv)
    try:
        root = a.root.resolve()
        if improve.git(root, 'rev-parse', '--show-toplevel').stdout.strip() != str(root):
            raise improve.Refusal([f'--root {a.root}: no root folder of a Git repository'])
        out = improve.out_dir(root, a.out)
        with improve.child_context(sandbox=not getattr(a, 'no_sandbox', False)):
            code, reply = COMMANDS[a.command](root, out, a)
    except Stopped as stopped:
        record_stop(stopped)
        code, reply = 1, dict(REFUSED.get(a.command, {}), status='refused', cause=str(stopped))
    except improve.Refusal as refusal:
        record_stop(refusal)
        code, reply = 2, dict(REFUSED.get(a.command, {}), status='refused', cause='; '.join(refusal.messages))
    except (OSError, ValueError, KeyError, TypeError) as error:
        record_stop(error)
        code, reply = 2, dict(status='refused', cause=f'{type(error).__name__}: {error}')
    print(improve.paths.dumps(reply, ensure_ascii=False))
    return code


if __name__ == '__main__':
    sys.exit(main())

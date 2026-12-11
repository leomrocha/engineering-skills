"""Improvement loop of a knowledge base (kb/IMPROVEMENT-LOOP.md): iteration file, run configuration, state and resume.

Command: uv run python -B kb/improve.py --iteration FILE --run-config FILE --out DIR [--apply-changes]
The options --iteration, --run-config and --out have no default value.
--iteration is the iteration file (section "Iteration file and command" of kb/IMPROVEMENT-LOOP.md).
--run-config is the run configuration: the JSON object with the keys difficulty_levels, agents_per_step and
findings_per_iteration. --out is the output folder of the loop. DIR lies under tmp/ or _local/ of the repository, and
Git ignores DIR (git check-ignore). --apply-changes sets apply_changes to true for the run. Without the option, the
command takes the key APPLY_CHANGES of .env (kb/settings.py), else the value false.

The command checks the iteration file and the run configuration before it writes a file. A refused key or a refused
identifier gives the exit code 2. When DIR is valid, the command writes the refusals into DIR/refusals.json (key
refusals, a list of texts) for the report. A call that passes the checks writes DIR/refusals.json with an empty list.
A file of the knowledge base folder, DIR/state.json or .env that the command cannot read gives a refusal with the path
and the line of the file. A path of the iteration file is absolute or starts at the repository root.

Before the run, the command prints the maximum agent count and the round count of the run. The maximum agent count is
the count of iterations times the sum of the values of agents_per_step times the round count. The round count of a
step is 3: one work round, one review and one fix.

The command writes DIR/state.json after each step: the options of the run (iteration file and run configuration with
their SHA-256, apply_changes), the first iteration of the run, the current iteration, the finished steps with their
status (done, failed, not done) and their outputs. A new call with the same options resumes at the first unfinished
step. A failed step stays finished: the command retries no step. A call with other options and a finished earlier
run starts a new run: its first iteration follows the last iteration of the earlier run, and the key earlier_runs of
the state holds the earlier run. A call with other options and an unfinished earlier run gives the exit code 2.

Iteration N writes into DIR/iteration-N/, and each step into DIR/iteration-N/STEP/. A failure of one step stops no
other step: the command appends the failure to DIR/iteration-N/to-review.md at the moment of the failure, and each step
that needs the output of the failed step gets the status not done. The table STEP_FUNCTIONS holds the code of each
step. The command stops before a step without code (exit code 3); a later call resumes at this step.
"""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

import settings

ROOT = Path(__file__).resolve().parents[1]

STEPS = ('start', 'measure', 'findings', 'select', 'builder-change', 'content-change', 'measure-after', 'close',
         'report')
# Steps whose output each step needs: a step gets the status not done when one of them failed or was not done.
STEP_NEEDS = {
    'start': (),
    'measure': ('start',),
    'findings': ('measure',),
    'select': ('findings',),
    'builder-change': ('select',),
    'content-change': ('select',),
    'measure-after': ('start',),
    'close': ('findings', 'measure-after'),
    'report': (),
}
# Code of each step: a function of the step context (step_context) that returns the outputs of the step as a dict.
STEP_FUNCTIONS = {}
ROUNDS = 3
MAX_ITERATIONS = 3
OUT_FOLDERS = ('tmp', '_local')

ENTRY_REQUIRED = ('kb', 'db', 'build_out', 'input', 'target')
ENTRY_OPTIONAL = ('held_out', 'generalization')
INPUT_KINDS = {
    'sources': (('ids',), ()),
    'pages': (('id', 'pages'), ()),
    'terms': (('forms',), ()),
    'open_work': (('checks',), ('items',)),
    'questions': (('ids',), ()),
}
TARGET_KINDS = {
    'domain': (('domain_id',), ()),
    'checks': (('names',), ()),
    'questions': (('ids',), ()),
    'files': (('paths',), ()),
}
RUN_CONFIG_KEYS = ('difficulty_levels', 'agents_per_step', 'findings_per_iteration')
DIFFICULTY_LEVELS = ('1', '2', '3', '4')
CHECK_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$')
CQ_ID = re.compile(r'^\|\s*(CQ-[\w-]+)\s*\|', re.M)
STATUSES = ('done', 'failed', 'not done')


class Refusal(Exception):
    """A refused option, key or identifier. messages: the list of the refusal texts."""

    def __init__(self, messages):
        self.messages = list(messages)
        super().__init__('; '.join(self.messages))


def now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path, what):
    """The JSON value of the file path. Refusal when the file is absent or holds no JSON."""
    path = Path(path)
    if not path.is_file():
        raise Refusal([f'{what} {path}: no file'])
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        raise Refusal([f'{what} {path}: no JSON ({error})']) from None


def repo_path(root, value):
    """The path of a value of the iteration file: an absolute path stays; a relative path starts at root."""
    path = Path(value)
    return path if path.is_absolute() else Path(root) / path


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)


def out_dir(root, value):
    """The output folder DIR as an absolute path. Refusal when DIR lies outside tmp/ and _local/ of root or when Git
    does not ignore DIR (git check-ignore)."""
    root = Path(root).resolve()
    path = repo_path(root, value).resolve()
    try:
        relative = path.relative_to(root)
    except ValueError:
        raise Refusal([f'--out {value}: the folder lies outside the repository {root}']) from None
    if not relative.parts or relative.parts[0] not in OUT_FOLDERS or len(relative.parts) < 2:
        raise Refusal([f'--out {value}: the folder lies outside tmp/ and _local/ of the repository'])
    try:
        result = git(root, 'check-ignore', '-q', '--', str(relative))
    except OSError as error:
        raise Refusal([f'--out {value}: git check-ignore failed ({error})']) from None
    if result.returncode != 0:
        raise Refusal([f'--out {value}: Git does not ignore the folder (git check-ignore)'])
    return path


def apply_changes_value(option, env):
    """apply_changes: true with the option --apply-changes, else the key APPLY_CHANGES of env (true or false), else
    false. Refusal for another value of the key."""
    if option:
        return True
    text = (env.get('APPLY_CHANGES') or '').strip().lower()
    if text in ('', 'false'):
        return False
    if text == 'true':
        return True
    raise Refusal([f'.env APPLY_CHANGES={env.get("APPLY_CHANGES")}: the value is neither true nor false'])


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def text_list(value):
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) and item for item in value)


def check_run_config(config):
    """The refusal texts of the run configuration: the keys difficulty_levels (object with keys 1 to 4, each value a
    non-empty JSON object), agents_per_step (object with a step of STEPS as key and a positive integer as value) and
    findings_per_iteration (positive integer). Each key is required. Another key is refused."""
    if not isinstance(config, dict):
        return ['run configuration: no JSON object']
    errors = [f'run configuration: key {key} unknown' for key in config if key not in RUN_CONFIG_KEYS]
    errors += [f'run configuration: key {key} missing' for key in RUN_CONFIG_KEYS if key not in config]
    levels = config.get('difficulty_levels')
    if 'difficulty_levels' in config:
        if not isinstance(levels, dict) or not levels:
            errors.append('run configuration: difficulty_levels is no non-empty JSON object')
        else:
            for level, agent in levels.items():
                if level not in DIFFICULTY_LEVELS:
                    errors.append(f'run configuration: difficulty_levels key {level} is no task difficulty level 1 to 4')
                elif not isinstance(agent, dict) or not agent:
                    errors.append(f'run configuration: difficulty_levels {level} is no non-empty JSON object')
    agents = config.get('agents_per_step')
    if 'agents_per_step' in config:
        if not isinstance(agents, dict) or not agents:
            errors.append('run configuration: agents_per_step is no non-empty JSON object')
        else:
            for step, count in agents.items():
                if step not in STEPS:
                    errors.append(f'run configuration: agents_per_step key {step} is no step')
                elif not positive_int(count):
                    errors.append(f'run configuration: agents_per_step {step} is no positive integer')
    if 'findings_per_iteration' in config and not positive_int(config['findings_per_iteration']):
        errors.append('run configuration: findings_per_iteration is no positive integer')
    return errors


def json_text(text, path, what):
    """The JSON value of the text of the file path. Refusal with the path and the line when the text holds no JSON."""
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise Refusal([f'{what} {path}:{error.lineno}: no JSON ({error.msg})']) from None


def env_pairs(path):
    """The pairs of the file .env path (settings.read_env). Refusal for a line with no pair."""
    try:
        return settings.read_env(path)
    except ValueError as error:
        raise Refusal([f'.env {error}']) from None


def source_ids(kb):
    """The source identifiers of the file sources.jsonl of the knowledge base folder kb. Refusal for a line with no
    JSON."""
    path = Path(kb) / 'sources.jsonl'
    if not path.is_file():
        return set()
    ids = set()
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if line.strip():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as error:
                raise Refusal([f'sources file {path}:{number}: no JSON ({error.msg})']) from None
            if isinstance(entry, dict) and entry.get('id'):
                ids.add(entry['id'])
    return ids


def question_ids(kb, root):
    """The competency question identifiers of the questions file of the key cq.questions of the checks.json of the
    knowledge base folder kb (a relative path starts at root). Refusal when checks.json holds no JSON object."""
    checks = Path(kb) / 'checks.json'
    if not checks.is_file():
        return set()
    value = json_text(checks.read_text(encoding='utf-8'), checks, 'checks file')
    if not isinstance(value, dict):
        raise Refusal([f'checks file {checks}: no JSON object'])
    cq = value.get('cq')
    if not isinstance(cq, dict) or not isinstance(cq.get('questions'), str):
        return set()
    questions = repo_path(root, cq['questions'])
    if not questions.is_file():
        return set()
    return set(CQ_ID.findall(questions.read_text(encoding='utf-8')))


def domain_ids(db):
    """The domain identifiers of the knowledge base: the rows of kb_domain of the database db. The command opens the
    database read-only. Refusal when the database holds no table kb_domain."""
    if not Path(db).is_file():
        return set()
    try:
        with contextlib.closing(sqlite3.connect(f'{Path(db).resolve().as_uri()}?mode=ro', uri=True)) as con:
            return {row[0] for row in con.execute('SELECT domain_id FROM kb_domain')}
    except sqlite3.Error as error:
        raise Refusal([f'database {db}: no readable table kb_domain ({error})']) from None


def tracked(root, value):
    """True when Git tracks the path value of the repository root (a file or a folder with a tracked file)."""
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(Path(root).resolve())
        except ValueError:
            return False
    result = git(root, 'ls-files', '--', str(path))
    return result.returncode == 0 and bool(result.stdout.strip())


def check_kind_entry(where, entry, kinds):
    """The refusal texts of the shape of one entry of input or target: the key kind, its required keys and no other
    key."""
    if not isinstance(entry, dict):
        return [f'{where}: no JSON object']
    kind = entry.get('kind')
    if kind not in kinds:
        return [f'{where}: kind {kind} unknown']
    required, optional = kinds[kind]
    errors = [f'{where}: key {key} unknown' for key in entry if key not in ('kind', *required, *optional)]
    errors += [f'{where}: key {key} missing' for key in required if key not in entry]
    return errors


def page_item(value):
    if positive_int(value):
        return True
    return (isinstance(value, list) and len(value) == 2 and all(positive_int(item) for item in value)
            and value[0] <= value[1])


def check_input(where, entries, kb, root):
    """The refusal texts of the key input of one iteration entry."""
    if not isinstance(entries, list) or not entries:
        return [f'{where}: no non-empty list']
    errors, sources, questions = [], None, None
    for index, entry in enumerate(entries):
        at = f'{where}[{index}]'
        shape = check_kind_entry(at, entry, INPUT_KINDS)
        if shape:
            errors += shape
            continue
        kind = entry['kind']
        if kind in ('sources', 'pages') and sources is None:
            try:
                sources = source_ids(kb)
            except Refusal as refusal:
                return errors + refusal.messages
        if kind == 'sources':
            if not text_list(entry['ids']):
                errors.append(f'{at}: ids is no non-empty list of texts')
            else:
                errors += [f'{at}: source {key} not in {Path(kb) / "sources.jsonl"}' for key in entry['ids']
                           if key not in sources]
        elif kind == 'pages':
            if not isinstance(entry['id'], str) or not entry['id']:
                errors.append(f'{at}: id is no text')
            elif entry['id'] not in sources:
                errors.append(f'{at}: source {entry["id"]} not in {Path(kb) / "sources.jsonl"}')
            if not isinstance(entry['pages'], list) or not entry['pages'] or not all(
                    page_item(item) for item in entry['pages']):
                errors.append(f'{at}: pages is no non-empty list of page numbers or ranges [first, last]')
        elif kind == 'terms':
            if not text_list(entry['forms']):
                errors.append(f'{at}: forms is no non-empty list of texts')
        elif kind == 'open_work':
            if not text_list(entry['checks']):
                errors.append(f'{at}: checks is no non-empty list of texts')
            else:
                errors += [f'{at}: check {name} is no check name SECTION.NAME' for name in entry['checks']
                           if not CHECK_NAME.match(name)]
            if 'items' in entry and (not isinstance(entry['items'], list) or not entry['items']):
                errors.append(f'{at}: items is no non-empty list')
        elif kind == 'questions':
            if questions is None:
                try:
                    questions = question_ids(kb, root)
                except Refusal as refusal:
                    return errors + refusal.messages
            errors += check_questions(at, entry['ids'], questions)
    return errors


def check_questions(at, ids, questions):
    if not text_list(ids):
        return [f'{at}: ids is no non-empty list of texts']
    return [f'{at}: competency question {key} not in the questions file of the knowledge base' for key in ids
            if key not in questions]


def check_target(where, entries, kb, db, root):
    """The refusal texts of the key target of one iteration entry."""
    if not isinstance(entries, list) or not entries:
        return [f'{where}: no non-empty list']
    try:
        return target_errors(where, entries, kb, db, root)
    except Refusal as refusal:
        return refusal.messages


def target_errors(where, entries, kb, db, root):
    errors = []
    for index, entry in enumerate(entries):
        at = f'{where}[{index}]'
        shape = check_kind_entry(at, entry, TARGET_KINDS)
        if shape:
            errors += shape
            continue
        kind = entry['kind']
        if kind == 'domain':
            if not isinstance(entry['domain_id'], str) or not entry['domain_id']:
                errors.append(f'{at}: domain_id is no text')
            elif entry['domain_id'] not in domain_ids(db):
                errors.append(f'{at}: domain {entry["domain_id"]} is no kb_domain row of the knowledge base')
        elif kind == 'checks':
            if not text_list(entry['names']):
                errors.append(f'{at}: names is no non-empty list of texts')
            else:
                errors += [f'{at}: check {name} is no check name SECTION.NAME' for name in entry['names']
                           if not CHECK_NAME.match(name)]
        elif kind == 'questions':
            errors += check_questions(at, entry['ids'], question_ids(kb, root))
        elif kind == 'files':
            if not text_list(entry['paths']):
                errors.append(f'{at}: paths is no non-empty list of texts')
            else:
                errors += [f'{at}: path {path} is no tracked path' for path in entry['paths']
                           if not tracked(root, path)]
    return errors


def check_generalization(where, value, root):
    if not isinstance(value, dict):
        return [f'{where}: no JSON object']
    errors = [f'{where}: key {key} unknown' for key in value if key not in ('targets', 'out')]
    errors += [f'{where}: key {key} missing' for key in ('targets', 'out') if key not in value]
    if 'targets' in value:
        if not text_list(value['targets']):
            errors.append(f'{where}: targets is no non-empty list of texts')
        else:
            errors += [f'{where}: target {path} is no file' for path in value['targets']
                       if not repo_path(root, path).is_file()]
    if 'out' in value:
        out = value['out']
        if not isinstance(out, str) or not out or Path(out).is_absolute() or '..' in Path(out).parts:
            errors.append(f'{where}: out is no relative folder under DIR')
    return errors


def check_iteration_file(data, root):
    """The refusal texts of the iteration file: the key iterations, a list of 1 to MAX_ITERATIONS entries, each with
    the keys of ENTRY_REQUIRED and ENTRY_OPTIONAL only, and the identifiers of each input and target in the knowledge
    base folder."""
    if not isinstance(data, dict):
        return ['iteration file: no JSON object']
    errors = [f'iteration file: key {key} unknown' for key in data if key != 'iterations']
    entries = data.get('iterations')
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ITERATIONS:
        return errors + [f'iteration file: iterations is no list of 1 to {MAX_ITERATIONS} entries']
    for index, entry in enumerate(entries):
        at = f'iterations[{index}]'
        if not isinstance(entry, dict):
            errors.append(f'{at}: no JSON object')
            continue
        errors += [f'{at}: key {key} unknown' for key in entry if key not in (*ENTRY_REQUIRED, *ENTRY_OPTIONAL)]
        missing = [key for key in ENTRY_REQUIRED if key not in entry]
        errors += [f'{at}: key {key} missing' for key in missing]
        for key in ('kb', 'db', 'build_out', 'held_out'):
            if key in entry and (not isinstance(entry[key], str) or not entry[key]):
                errors.append(f'{at}: {key} is no path text')
        if any(key in missing or not isinstance(entry[key], str) or not entry[key] for key in ('kb', 'db')):
            continue
        kb, db = repo_path(root, entry['kb']), repo_path(root, entry['db'])
        if not kb.is_dir():
            errors.append(f'{at}: kb {entry["kb"]} is no folder')
            continue
        if not db.is_file():
            errors.append(f'{at}: db {entry["db"]} is no file')
        if isinstance(entry.get('held_out'), str) and entry['held_out'] and not repo_path(
                root, entry['held_out']).is_file():
            errors.append(f'{at}: held_out {entry["held_out"]} is no file')
        if 'generalization' in entry:
            errors += check_generalization(f'{at}.generalization', entry['generalization'], root)
        if 'input' in entry:
            errors += check_input(f'{at}.input', entry['input'], kb, root)
        if 'target' in entry:
            errors += check_target(f'{at}.target', entry['target'], kb, db, root)
    return errors


def max_counts(iteration_count, config):
    """The maximum agent count and the round count of a run of iteration_count iterations."""
    per_round = sum(config['agents_per_step'].values())
    return dict(agents=iteration_count * per_round * ROUNDS, rounds=ROUNDS, iterations=iteration_count,
                agents_per_round=per_round)


def options_record(iteration, run_config, apply_changes):
    return dict(iteration=str(Path(iteration).resolve()), iteration_sha256=sha256(iteration),
                run_config=str(Path(run_config).resolve()), run_config_sha256=sha256(run_config),
                apply_changes=apply_changes)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    part.write_text(json.dumps(value, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(part, path)


def new_state(options, first_iteration, earlier_runs=()):
    return dict(options=options, first_iteration=first_iteration, iteration=first_iteration, finished=[],
                complete=False, earlier_runs=list(earlier_runs))


def load_state(out, options):
    """The state of the run: the state of DIR/state.json for the same options, else a new state. Refusal for other
    options and an unfinished earlier run, and for a state file with no JSON or without the keys of new_state."""
    path = Path(out) / 'state.json'
    if not path.is_file():
        return new_state(options, 1)
    state = json_text(path.read_text(encoding='utf-8'), path, 'state file')
    if not isinstance(state, dict) or not isinstance(state.get('options'), dict) or not isinstance(
            state.get('first_iteration'), int) or not isinstance(state.get('finished'), list):
        raise Refusal([f'state file {path}: no JSON object with the keys options, first_iteration and finished'])
    if state['options'] == options:
        return state
    if not state.get('complete'):
        raise Refusal([f'{path}: an unfinished run with other options holds DIR; call the command with its options'])
    last = state['first_iteration'] + state['run_iterations'] - 1
    earlier = state.get('earlier_runs', []) + [dict(options=state['options'], first_iteration=state['first_iteration'],
                                                    last_iteration=last, finished=state['finished'])]
    return new_state(options, last + 1, earlier)


def finished_steps(state, iteration):
    return {record['step']: record for record in state['finished'] if record['iteration'] == iteration}


def append_review(path, title, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as handle:
        handle.write(f'\n### {title}\n\n{text}\n')


def step_context(root, out, state, entry, config, iteration, step, done):
    folder = Path(out) / f'iteration-{iteration}' / step
    return dict(root=Path(root), out=Path(out), iteration=iteration, entry=entry, run_config=config,
                kb_name=Path(entry['kb']).name, apply_changes=state['options']['apply_changes'], step=step,
                folder=folder, outputs={name: record['outputs'] for name, record in done.items()})


def run(root, out, state, entries, config, steps=None):
    """Run the steps of each iteration from the first unfinished step. Write DIR/state.json after each step. Return 0
    when each step of each iteration is finished, else 3 (a step without code)."""
    steps = STEP_FUNCTIONS if steps is None else steps
    out = Path(out)
    state['run_iterations'] = len(entries)
    write_json(out / 'state.json', state)
    for index, entry in enumerate(entries):
        iteration = state['first_iteration'] + index
        state['iteration'] = iteration
        done = finished_steps(state, iteration)
        review = out / f'iteration-{iteration}' / 'to-review.md'
        for step in STEPS:
            if step in done:
                continue
            failed = [need for need in STEP_NEEDS[step] if done.get(need, {}).get('status') != 'done']
            if failed:
                record = dict(iteration=iteration, step=step, status='not done', outputs={},
                              reason=f'step {", ".join(failed)} not done or failed', at=now())
            elif step not in steps:
                state['stopped_at'] = dict(iteration=iteration, step=step)
                write_json(out / 'state.json', state)
                print(f'iteration {iteration}: step {step} has no code; the run stops before the step',
                      file=sys.stderr)
                return 3
            else:
                context = step_context(root, out, state, entry, config, iteration, step, done)
                context['folder'].mkdir(parents=True, exist_ok=True)
                try:
                    outputs = steps[step](context) or {}
                    record = dict(iteration=iteration, step=step, status='done', outputs=outputs, at=now())
                except Exception as error:  # a failure of one step stops no other step
                    append_review(review, f'Step {step}: failure',
                                  f'Iteration {iteration}, step `{step}`: {type(error).__name__}: {error}')
                    record = dict(iteration=iteration, step=step, status='failed', outputs={},
                                  reason=f'{type(error).__name__}: {error}', at=now())
            state['finished'].append(record)
            state.pop('stopped_at', None)
            done[step] = record
            write_json(out / 'state.json', state)
    state['complete'] = True
    write_json(out / 'state.json', state)
    return 0


def main(argv=None, root=ROOT, steps=None, env=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--iteration', type=Path, required=True, metavar='FILE', help='iteration file')
    parser.add_argument('--run-config', type=Path, required=True, metavar='FILE', help='run configuration')
    parser.add_argument('--out', type=Path, required=True, metavar='DIR',
                        help='output folder under tmp/ or _local/ that Git ignores')
    parser.add_argument('--apply-changes', action='store_true', help='set apply_changes to true for the run')
    a = parser.parse_args(argv)
    try:
        out = out_dir(root, a.out)
    except Refusal as refusal:
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    try:
        apply_changes = apply_changes_value(a.apply_changes, env_pairs(settings.ENV_FILE) if env is None else env)
        data = read_json(a.iteration, 'iteration file')
        config = read_json(a.run_config, 'run configuration')
        errors = check_run_config(config) + check_iteration_file(data, root)
        if errors:
            raise Refusal(errors)
        state = load_state(out, options_record(a.iteration, a.run_config, apply_changes))
    except Refusal as refusal:
        write_json(out / 'refusals.json', dict(refusals=refusal.messages, at=now()))
        print('\n'.join(refusal.messages), file=sys.stderr)
        return 2
    write_json(out / 'refusals.json', dict(refusals=[], at=now()))
    counts = max_counts(len(data['iterations']), config)
    print(f'maximum agent count: {counts["agents"]} ({counts["iterations"]} iterations x {counts["agents_per_round"]} '
          f'agents per round x {counts["rounds"]} rounds); round count: {counts["rounds"]} per step '
          f'(one work round, one review, one fix)')
    return run(root, out, state, data['iterations'], config, steps)


if __name__ == '__main__':
    sys.exit(main())

"""Run kb/improve.py one time for one target and print one JSON line of the loop state and the build state.

Usage: uv run python -B TOOLS/loop_call.py TARGETS INDEX RUN LOG_PREFIX [--state-only] [--end-wait]
--end-wait writes LOOP_DIR/iteration-N/content-change/end-wait.json before the call, only when state.json holds
stopped_at.step content-change (N from stopped_at.iteration): kb/improve.py then finishes step content-change with a
build that waits, and runs steps measure-after, close and report (kb/IMPROVEMENT-LOOP.md, section "Workflow"). With another stopped_at.step,
the tool writes no file, adds the key end_wait_refused true to the output line and appends an entry to to-review.md.
INDEX is the index of the target in targets.json. RUN is the name of the run folder under the loop folder of the
knowledge base (for example round-1-target-0). The iteration file LOOP_DIR/RUN/iteration.json and the run
configuration LOOP_DIR/RUN/run-config.json come from TOOLS/iteration_file.py. The --out folder of kb/improve.py is
LOOP_DIR (one folder per knowledge base: findings.jsonl and iterations.jsonl stay across the runs).

Continued run (common.run_paths): before the call of kb/improve.py, and also with --state-only and --end-wait, the
tool reads LOOP_DIR/state.json. When the state holds complete false and the keys options.iteration and
options.run_config name 2 existing files, the tool passes these 2 paths (resolved absolute paths, the form of
options_record of kb/improve.py) to --iteration and --run-config in place of LOOP_DIR/RUN/iteration.json and
LOOP_DIR/RUN/run-config.json. load_state of kb/improve.py then continues the unfinished run and refuses no other
options with exit code 2. The tool prints one line to stderr that names the unfinished run and the unused run name
RUN, and adds the key continued_run to the output line. The tool changes no file of the state and no iteration file.
With no state file, with complete true, or when a file of the options does not exist, the tool uses the files of RUN.

Detached call: the tool starts kb/improve.py in its own session, outside the process tree of the Bash call
(common.start_or_attach), and records it in LOOP_DIR/RUN/call.json with the keys pid (the wrapper process), child_pid
and child_start (kb/improve.py), out, err, start and exit_code (null while kb/improve.py runs). With a start,
LOG_PREFIX.out and LOG_PREFIX.err receive stdout and stderr; LOG_PREFIX.out ends with the line EXIT=N. With an attach, LOG_PREFIX.err holds one line that names the record file and
the log files of the live call (keys out and err of the record), and LOG_PREFIX.out holds the line EXIT=N of the attached
call after its end. Before a start, the tool takes the lock LOOP_DIR/call.lock and reads each record
LOOP_DIR/*/call.json. It releases the lock after the start. When a record holds exit_code null and its wrapper or its
kb/improve.py is a live process, the tool starts no second kb/improve.py and attaches: it waits for the end of that
process and takes exit_code from its record. A record with exit_code null and no live process counts as ended with
exit_code -1 and the key exit_code_cause. When ps gives no answer on the host, a live pid counts as the process of the
record, and one line to stderr states it. The wait has no time limit. When the harness ends the Bash call, only the
waiting tool ends: kb/improve.py goes on, and the next call of the tool attaches to it. With a live process, --end-wait writes no file,
writes no entry into to-review.md and sets no key end_wait_refused. At its start the tool prints one line to stderr with
the pid and the record file.

Output line (the contract of the workflow script; change no key):
  exit_code   exit code of kb/improve.py from the record file (-2 with --state-only, -1 when the process ended
              without an exit code)
  exit_code_cause  only when no process recorded the exit code: the cause
  complete    true when DIR/state.json holds complete true for this run
  unfinished_steps  current iteration steps recorded as failed or not done, with the recorded reason
  iteration   the current iteration number
  loop_step   the step where kb/improve.py stopped ("" when none)
  wait        "none", "build" (step content-change waits for a build without the status complete), "builder" (open
              agent tasks of step builder-change) or "unknown"
  builder_open  count of open agent tasks of step builder-change: the lines of tasks.jsonl of the kind builder-change
              without result whose key role names writer, reviewer or fixer (role null: the change file exists)
  status, step, marker, attempt, batch_files, open_batches, open_numbers, windows, recoveries, open_work_count,
  not_finished  values of the build state (common.build_state)
  end_wait_refused  true only with --end-wait when stopped_at.step is another step than content-change and no live
              process exists
  attached    true when the tool attached to a live kb/improve.py of an earlier call, false otherwise
  continued_run  only when LOOP_DIR/state.json holds an unfinished run with 2 existing option files: the name of the
              folder of options.iteration (for example round-1-L1-target-0); the tool then does not use the run name RUN
Contract with kb/improve.py (kb/IMPROVEMENT-LOOP.md, section "Workflow"): kb/improve.py stops with
the exit code 3 and stopped_at.step content-change while the build has another status than complete, continues the
same build at the next call without a second --rerun, and finishes step content-change at end-wait.json with the keys
end_wait and open_units in its outputs. Exit codes of kb/improve.py: 0 (each step finished), 2 (refusal), 3 (a step
waits for the files of its agents)."""
from pathlib import Path
import sys

from common import HELD_OUT, ROOT, WORK, build_state, emit, identity_note, read_json, read_jsonl, \
    run_paths, start_or_attach, targets, wait_detached

path, index, run, prefix = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
data, kbs = targets(path)
kb = kbs[data['targets'][index]['kb']]
loop_dir = ROOT / kb['loop_dir']
code = -2
end_wait_refused = None
state_only = '--state-only' in sys.argv[5:]
iteration_path, run_config_path, continued_run = run_paths(kb['loop_dir'], run)
if not state_only:
    request = read_json(iteration_path)
    entries = request.get('iterations') if isinstance(request, dict) else None
    if not isinstance(entries, list) or len(entries) != 1:
        raise ValueError('the workflow requires one iteration of the selected knowledge base')
    entry = entries[0]
    for key in ('kb', 'db', 'build_out'):
        if (not isinstance(entry.get(key), str)
                or (ROOT / entry[key]).resolve() != (ROOT / kb[key]).absolute()):
            raise ValueError(f'iteration file does not use the selected {key}')
    if entry.get('held_out'):
        held = (ROOT / entry['held_out']).absolute()
        if not held.is_relative_to(HELD_OUT / kb['name']) or held != held.resolve() or held.suffix != '.sql':
            raise ValueError('held-out file outside selected knowledge base')
    if 'generalization' in entry or 'round' in request:
        raise ValueError('workflow iteration file includes an independent round or generalization request')
if continued_run is not None:
    print(f"loop_call.py: LOOP_DIR/state.json holds the unfinished run {continued_run} (complete false). The tool "
          f"continues that run with --iteration {iteration_path} and --run-config {run_config_path}, and does not use "
          f"the run name {run}.", file=sys.stderr, flush=True)


def end_wait():
    """Write end-wait.json for a loop that waits at step content-change. Else record the refusal in to-review.md."""
    global end_wait_refused
    before = read_json(loop_dir / 'state.json', {}) or {}
    before_stop = before.get('stopped_at') or {}
    if before_stop.get('step') == 'content-change':
        number = before_stop.get('iteration', before.get('iteration') or 0)
        if type(number) is not int or number < 1:
            raise ValueError('invalid iteration number in the loop state')
        wait_file = loop_dir / f'iteration-{number}' / 'content-change' / 'end-wait.json'
        if wait_file.absolute() != wait_file.resolve():
            raise ValueError('end-wait path contains a symlink')
        wait_file.parent.mkdir(parents=True, exist_ok=True)
        wait_file.write_text('{"end_wait": true, "by": "improvement loop workflow"}\n', encoding='utf-8')
    else:
        end_wait_refused = True
        review = WORK / 'to-review.md'
        review.parent.mkdir(parents=True, exist_ok=True)
        with open(review, 'a', encoding='utf-8') as handle:
            handle.write(f"\n### loop_call.py, end of wait: refused end-wait.json\n\n"
                         f"Cause: --end-wait with stopped_at.step {before_stop.get('step')!r}, not content-change. "
                         f"The tool wrote no file end-wait.json.\nFile: {loop_dir / 'state.json'}\n"
                         f"Command: loop_call.py {' '.join(sys.argv[1:])}\n")


before_start = end_wait if '--end-wait' in sys.argv[5:] else None
attached = False
cause = None
if state_only and before_start:
    before_start()
if not state_only:
    record, attached = start_or_attach(
        loop_dir, [sys.executable, '-B', 'kb/improve.py', '--iteration', iteration_path, '--run-config',
                   run_config_path, '--out', kb['loop_dir']],
        prefix + '.out', prefix + '.err', loop_dir / run / 'call.json', before_start)
    value = read_json(record, {}) or {}
    pid = value.get('pid')
    if attached:
        Path(prefix + '.err').parent.mkdir(parents=True, exist_ok=True)
        Path(prefix + '.err').write_text(
            f"loop_call.py: attached to the live kb/improve.py, wrapper pid {pid}, record file {record}. "
            f"Log files of the live call: out {value.get('out')}, err {value.get('err')}.\n", encoding='utf-8')
    print(f"loop_call.py: {'attached to' if attached else 'started'} kb/improve.py, wrapper pid {pid}, record file {record}. "
          f"A second call of the same command attaches to the live process and starts no second kb/improve.py.",
          file=sys.stderr, flush=True)
    note = identity_note(value)
    if note:
        print(f'loop_call.py: {note}.', file=sys.stderr, flush=True)
    code = wait_detached(record)
    cause = (read_json(record, {}) or {}).get('exit_code_cause')
    if cause:
        print(f'loop_call.py: {cause}. Record file {record}.', file=sys.stderr, flush=True)
    if attached:
        Path(prefix + '.out').write_text(f'EXIT={code}\n', encoding='utf-8')
state = read_json(loop_dir / 'state.json', {}) or {}
stopped = state.get('stopped_at') or {}
iteration = state.get('iteration') or 0
finished = {record.get('step') for record in state.get('finished') or [] if record.get('iteration') == iteration}
loop_step = stopped.get('step') or ''
build = build_state(kb['build_out'])
# Open agent tasks of step builder-change: lines builder-change.K of tasks.jsonl without a result and with an open role
# (kb/improve.py builder_role: writer, reviewer or fixer; null when the change file exists).
tasks = read_jsonl(loop_dir / f'iteration-{iteration}' / 'tasks.jsonl')
builder_open = sum(1 for task in tasks if task.get('kind') == 'builder-change' and task.get('result') is None
                   and task.get('role', 'writer') is not None)
complete = bool(state.get('complete'))
if complete:
    wait = 'none'
elif loop_step == 'builder-change' or ('builder-change' not in finished and builder_open):
    wait = 'builder'
elif loop_step == 'content-change' and build['status'] != 'complete':
    wait = 'build'
elif build['status'] == 'waiting' and 'content-change' not in finished:
    wait = 'build'
else:
    wait = 'unknown'
unfinished_steps = [
    {key: record.get(key, '') for key in ('step', 'status', 'reason')}
    for record in state.get('finished', [])
    if record.get('iteration') == iteration and record.get('status') in ('failed', 'not done')
]
line = dict(build, unfinished_steps=unfinished_steps, exit_code=code, complete=complete, iteration=iteration, loop_step=loop_step, wait=wait,
            builder_open=builder_open, attached=attached)
if cause:
    line['exit_code_cause'] = cause
if end_wait_refused:
    line['end_wait_refused'] = True
if continued_run is not None:
    line['continued_run'] = continued_run
emit(line)

"""Shared code of the tools of the improvement loop workflow (tools/improvement-loop/workflow.js).

Values with a default (kb/settings.py: the key of .env, else the default in this file):
  WORK        IMPROVEMENT_LOOP_WORK, default tmp/improvement-loop: the folder of the temporary outputs of the
              workflow (rounds/, probe/, logs/, test-ids/). The loop folders of targets.json lie under it too.
  RUN_CONFIG  IMPROVEMENT_LOOP_RUN_CONFIG, default tools/improvement-loop/run-config.json: the run configuration that
              each iteration copies.
  HELD_OUT    IMPROVEMENT_LOOP_HELD_OUT, default _local/held-out: the folder of the held-out competency questions
              (HELD_OUT/KB_NAME/TARGET_NAME.sql). No agent reads it.

targets.json: {"kbs": [{"name", "kb", "db", "build_out", "loop_dir", "staging", "files_dir"}],
               "targets": [{"name", "kb", "domain_id", "label"}]}
kbs[].name is the key of a knowledge base. kb is its folder (kb/NAME), db its database file, build_out the --out
folder of kb/build.py, loop_dir the --out folder of kb/improve.py, staging the staged source list (or null) and
files_dir the folder of the source files. targets[].kb names a kbs entry. domain_id is a kb_domain row or null.
Each path is relative to the repository root."""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
import settings  # noqa: E402  (kb/settings.py: .env of the repository root)
import paths  # noqa: E402  (kb/paths.py: stored paths relative to the root)

WORK = settings.path('IMPROVEMENT_LOOP_WORK', 'tmp/improvement-loop')
RUN_CONFIG = settings.path('IMPROVEMENT_LOOP_RUN_CONFIG', 'tools/improvement-loop/run-config.json')
HELD_OUT = settings.path('IMPROVEMENT_LOOP_HELD_OUT', '_local/held-out')
BUILD_STEPS = ['init', 'extract', 'plan', 'seed', 'pdf', 'pdf-stitch', 'pdf-recovery', 'pdf-assemble', 'spans',
               'load', 'verify-extraction', 'maps', 'import', 'clear-derived', 'terms', 'decision-review',
               'meanings', 'facts', 'link', 'checks', 'load-owl2rl', 'reason', 'gate']


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding='utf-8'))


def read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(paths.dumps(value, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')


def targets(path):
    data = read_json(path)
    kbs = {entry['name']: entry for entry in data['kbs']}
    return data, kbs


def run_paths(loop_dir, run):
    """The paths of --iteration and --run-config for a call of kb/improve.py with --out LOOP_DIR, and the name of the
    continued run (or None). When LOOP_DIR/state.json holds complete false and the keys options.iteration and
    options.run_config name 2 existing files, the result holds these 2 paths as resolved absolute paths (the form of
    options_record of kb/improve.py) and the name of the folder of options.iteration: load_state of kb/improve.py then
    continues the unfinished run. Else the result holds LOOP_DIR/RUN/iteration.json and LOOP_DIR/RUN/run-config.json
    relative to LOOP_DIR as given, and None. The function writes no file."""
    loop_dir = str(loop_dir)
    default = (f'{loop_dir}/{run}/iteration.json', f'{loop_dir}/{run}/run-config.json', None)
    state_file = Path(loop_dir) if Path(loop_dir).is_absolute() else ROOT / loop_dir
    state_file = state_file / 'state.json'
    try:
        state = read_json(state_file, None)
    except (OSError, ValueError):
        return default
    if not isinstance(state, dict) or state.get('complete') is not False:
        return default
    options = state.get('options')
    if not isinstance(options, dict):
        return default
    iteration, run_config = options.get('iteration'), options.get('run_config')
    if not isinstance(iteration, str) or not isinstance(run_config, str):
        return default
    iteration, run_config = (ROOT / iteration).absolute(), (ROOT / run_config).absolute()
    loop_root = (ROOT / loop_dir).absolute()
    if (iteration.name != 'iteration.json' or run_config.name != 'run-config.json'
            or iteration.parent != run_config.parent or iteration.parent.parent != loop_root
            or iteration.resolve() != iteration or run_config.resolve() != run_config):
        raise ValueError('unfinished run paths must select the iteration and configuration in one loop run folder')
    if not iteration.is_file() or not run_config.is_file():
        return default
    return str(iteration), str(run_config), iteration.parent.name


def select(path, selector):
    """The kbs entry and the target entry (or None) of a selector kb:NAME or index:I."""
    data, kbs = targets(path)
    kind, _, value = selector.partition(':')
    if kind == 'kb':
        return kbs[value], None
    target = data['targets'][int(value)]
    return kbs[target['kb']], target


def run_logged(args, out, err):
    """Run args from ROOT, write stdout to out and stderr to err, append EXIT=N to out. Return the exit code."""
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8') as stdout, open(err, 'w', encoding='utf-8') as stderr:
        code = subprocess.run(args, stdout=stdout, stderr=stderr, cwd=ROOT).returncode
    with open(out, 'a', encoding='utf-8') as stdout:
        stdout.write(f'EXIT={code}\n')
    return code


def build_state(out_dir):
    """Short values of OUT/build-state.json for the workflow script."""
    out = ROOT / out_dir
    state = read_json(out / 'build-state.json')
    if state is None:
        return dict(status='absent', step='', marker='', attempt=0, batch_files=0, open_batches=0, open_numbers=[],
                    windows=0, recoveries=0, open_work_count=0, not_finished=','.join(BUILD_STEPS))
    nxt = state.get('next') or {}
    inputs = nxt.get('inputs') or {}
    runs = [a for a in (state.get('step_checks') or {}).get('decision-review') or [] if a.get('batches')]
    attempt = runs[-1].get('attempt', 0) if runs else 0
    folder = out / 'work' / 'decision-review' / str(attempt)
    files = [p for p in folder.glob('batch-*.json') if not p.name.endswith('.out.json')] if attempt else []
    numbers = sorted(int(Path(b.get('output') or 'batch-0.out.json').name.split('.')[0].split('-')[1])
                     for b in inputs.get('batches') or [])
    finished = state.get('finished') or []
    return dict(status=state.get('status') or '', step=nxt.get('step') or '', marker=nxt.get('marker') or '',
                attempt=attempt, batch_files=len(files), open_batches=len(numbers), open_numbers=numbers,
                windows=len(inputs.get('windows') or []), recoveries=len(inputs.get('recoveries') or []),
                open_work_count=len(state.get('open_work') or []),
                not_finished=','.join(step for step in BUILD_STEPS if step not in finished))


def emit(value):
    print(paths.dumps(value, ensure_ascii=False))
    sys.stdout.flush()


# Detached calls. A detached call runs args in its own session, outside the process tree of the caller. The caller
# starts a launcher process (new session). The launcher starts the wrapper process (new session) and exits, so that
# the parent of the wrapper is the init process and not the Bash call. The wrapper writes the record file, runs args
# as its child with stdout to OUT and stderr to ERR, appends EXIT=N to OUT and writes exit_code into the record file.
# Record file (in the loop folder, never in a build folder or a database):
#   {"pid": PID OF THE WRAPPER, "out": OUT, "err": ERR, "start": ISO TIME, "exit_code": null while args run,
#    "child_pid": PID OF ARGS, "child_start": START TIME OF ARGS that ps gives, null when ps gives no answer}
# The command line of the wrapper holds the path of the record file. process_alive compares it, so that a reused pid
# of another process counts as dead. child_alive compares the start time for the same reason. A call is live while the
# wrapper or its child lives. When the wrapper ended before its child, no process records the exit code: the record then
# gets exit_code -1 and the key exit_code_cause after the end of the child. A record of an earlier version without
# child_pid follows the wrapper only. On a host where ps is absent or refused, a call with a live pid counts as live and
# identity_note states that no start time confirms the process. start_or_attach holds the lock LOOP_DIR/call.lock during
# the search for a live call and the start, so that 2 callers never start 2 calls on one loop folder.
LAUNCH_SECONDS = 60


def _write_record(record, value):
    record = Path(record)
    record.parent.mkdir(parents=True, exist_ok=True)
    part = record.with_name(record.name + '.part')
    part.write_text(paths.dumps(value, ensure_ascii=False) + '\n', encoding='utf-8')
    os.replace(part, record)


def pid_exists(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def process_text(pid, column):
    """The column of ps for the live process pid: '' when ps finds no live process, None when ps gives no answer (an
    absent program, a refused start or an unknown option)."""
    try:
        result = subprocess.run(['ps', '-ww', '-o', f'stat=,{column}=', '-p', str(pid)], capture_output=True, text=True,
                                env=dict(os.environ, LC_ALL='C', TZ='UTC'))
    except OSError:
        return None
    if result.returncode != 0:
        return None if result.stderr.strip() else ''
    state, _, text = result.stdout.strip().partition(' ')
    return '' if state.startswith('Z') else text.strip()


def process_alive(pid, record):
    """True when pid is a live wrapper process of the record file record. Without an answer of ps, a live pid counts."""
    if not pid_exists(pid):
        return False
    text = process_text(pid, 'command')
    return text is None or '_wrap' in text and str(Path(record).resolve()) in text


def process_start(pid):
    """The start time of the live process pid: '' for no live process, None when ps gives no answer."""
    return process_text(pid, 'lstart')


def child_alive(value):
    """True when the child process of the record value lives. Without a start time to compare, a live pid counts."""
    pid, start = value.get('child_pid'), value.get('child_start')
    if not pid_exists(pid):
        return False
    now = process_start(pid)
    return now != '' if start is None or now is None else now == start


def identity_note(value):
    """The text for a live call whose process identity ps does not confirm, or None."""
    if process_start(os.getpid()) is not None and value.get('child_start', '') is not None:
        return None
    return (f"ps gave no start time on this host. The pid of the record (wrapper {value.get('pid')}, command "
            f"{value.get('child_pid')}) exists, and no check shows that it is still the process of this call")


def call_status(record):
    """('live', record value) or ('ended', record value) or ('absent', None). With a dead wrapper and a live child, the
    returned value holds wrapper 'dead'. A record with exit_code null and no live process counts as ended: the function
    writes exit_code -1 and exit_code_cause into the record file."""
    value = read_json(record)
    if value is None:
        return 'absent', None
    if value.get('exit_code') is not None:
        return 'ended', value
    if process_alive(value.get('pid'), record):
        return 'live', value
    value = read_json(record) or value
    if value.get('exit_code') is None:
        if child_alive(value):
            return 'live', dict(value, wrapper='dead')
        value.update(exit_code=-1, exit_code_cause='exit code not recorded: the wrapper process of the call '
                                                   'ended without a result')
        _write_record(record, value)
    return 'ended', value


def find_live_call(loop_dir):
    """The path of the record file LOOP_DIR/*/call.json of a live detached call, or None."""
    for record in sorted(Path(loop_dir).glob('*/call.json')):
        if call_status(record)[0] == 'live':
            return record
    return None


def start_detached(args, out, err, record):
    """Start args from ROOT as a detached call. Return the record value of the started call (key pid)."""
    record = Path(record).resolve()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(err).parent.mkdir(parents=True, exist_ok=True)
    record.parent.mkdir(parents=True, exist_ok=True)
    launcher = [sys.executable, '-B', str(Path(__file__).resolve()), '_launch', str(record),
                str(Path(out).resolve()), str(Path(err).resolve()), '--', *[str(arg) for arg in args]]
    code = subprocess.run(launcher, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, start_new_session=True).returncode
    value = read_json(record)
    if code != 0 or value is None:
        raise RuntimeError(f'the launcher of the detached call ended with code {code} and record {value!r}')
    return value


def start_or_attach(loop_dir, args, out, err, record, before=None):
    """Attach to the live call of loop_dir, or start args as a detached call. Return the record file and True for an
    attach. before runs under the lock and only before a start."""
    loop_dir = Path(loop_dir)
    loop_dir.mkdir(parents=True, exist_ok=True)
    with open(loop_dir / 'call.lock', 'a', encoding='utf-8') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        live = find_live_call(loop_dir)
        if live is not None:
            return live, True
        if before is not None:
            before()
        start_detached(args, out, err, record)
        return Path(record), False


def wait_detached(record, poll=2.0):
    """Wait for the end of the detached call of the record file record, with no time limit. Return its exit code
    (-1 when the wrapper ended without an exit code)."""
    while True:
        status, value = call_status(record)
        if status != 'live':
            return value.get('exit_code') if value else -1
        time.sleep(poll)


def run_detached(args, out, err, record, poll=2.0):
    """Start args from ROOT as a detached call and wait for its end. Return the exit code."""
    start_detached(args, out, err, record)
    return wait_detached(record, poll)


def _launch(record, out, err, args):
    me = [sys.executable, '-B', str(Path(__file__).resolve())]
    wrapper = subprocess.Popen([*me, '_wrap', record, out, err, '--', *args], cwd=ROOT, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + LAUNCH_SECONDS
    while time.monotonic() < deadline:
        value = read_json(record)
        if value is not None and value.get('pid') == wrapper.pid:
            return 0
        if wrapper.poll() is not None:
            value = read_json(record)
            return 0 if value is not None and value.get('pid') == wrapper.pid else 1
        time.sleep(0.05)
    return 1


def _wrap(record, out, err, args):
    value = dict(pid=os.getpid(), out=out, err=err, start=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                 exit_code=None)
    _write_record(record, value)
    try:
        with open(out, 'w', encoding='utf-8') as stdout, open(err, 'w', encoding='utf-8') as stderr:
            child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, cwd=ROOT)
            value.update(child_pid=child.pid, child_start=process_start(child.pid))
            _write_record(record, value)
            code = child.wait()
    except OSError as error:
        with open(err, 'a', encoding='utf-8') as stderr:
            stderr.write(f'detached call: {error}\n')
        code = -1
    with open(out, 'a', encoding='utf-8') as stdout:
        stdout.write(f'EXIT={code}\n')
    value['exit_code'] = code
    _write_record(record, value)
    return 0


if __name__ == '__main__' and len(sys.argv) > 5 and sys.argv[1] in ('_launch', '_wrap') and sys.argv[5] == '--':
    sys.exit((_launch if sys.argv[1] == '_launch' else _wrap)(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[6:]))

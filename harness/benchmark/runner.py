"""Runner: plans the attempts, executes each one in its own process, scores it, records it and continues a stopped run.

An attempt line in attempts.jsonl is the record that the attempt is finished. The runner writes the observations, the
output and the failures before that line. A resumed run therefore drops the data of an unfinished attempt and never
repeats a finished one.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time

from . import instruments, model, renderer, statistics, suite as suites, system
from ..checks import check_warning, collected_warnings
from .model import RUN_FILES, Attempt, Failure, Observation, need
from .suite import ROOT

WORKER = Path(__file__).resolve().parent / 'worker.py'
INTERVAL_S = 0.02
PROCESS_S = 60.0     # shortest limit of the process start and the process end
TIMED = ('prepare', 'setup', 'warmup', 'run', 'score', 'cleanup')     # marks of the phases that the case limit covers
PROFILE_DEFAULTS = {'quick': dict(repetitions=1, warmups=0), 'standard': dict(repetitions=5, warmups=1),
                    'full': dict(repetitions=10, warmups=1)}
FINAL = ('successful', 'failed', 'error', 'timeout', 'unsupported', 'excluded')
RESEARCH = ((ROOT / 'docs/benchmarks/research/sources.json', 'sources'),
            (ROOT / 'docs/benchmarks/bibliography.md', 'bibliography'))
OPTIONAL_KINDS = ('local-model', 'live-provider', 'human')


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def write(path, data):
    """Replace a file in one step."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + '.pending')
    pending.write_bytes(data if isinstance(data, bytes) else data.encode())
    os.replace(pending, path)


def write_json(path, value):
    write(path, json.dumps(value, indent=1, ensure_ascii=False, allow_nan=False) + '\n')


def write_lines(path, rows):
    write(path, ''.join(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n' for row in rows))


def append(path, rows):
    if rows:
        with path.open('a', encoding='utf-8') as stream:
            stream.write(''.join(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n' for row in rows))
            stream.flush()
            os.fsync(stream.fileno())


def read_lines(path):
    """Rows of a JSON Lines file. A torn last line, from an interrupted write, does not count."""
    if not path.is_file():
        return []
    data = path.read_text(encoding='utf-8')
    lines = data.split('\n')
    tail = lines.pop()
    rows = [json.loads(line) for line in lines if line]
    if tail:
        try:
            rows.append(json.loads(tail))
        except ValueError:
            pass
    return rows


def slug(ident):
    return ident.replace(':', '~')


def attempt_seed(seed, suite, case_id, repetition):
    """Each variant of a case receives the same seed in the same repetition."""
    return int(model.digest([seed, suite, case_id, repetition])[:8], 16)


def module_digest(suite):
    path = sys.modules[type(suite).__module__].__file__
    return model.digest(Path(path).read_bytes())


class Clean:
    """Replace private paths in a stored value."""

    def __init__(self, folder, loaded=()):
        pairs = [(str(folder), '<run>'), (str(ROOT), '<root>'), (str(Path.home()), '~')]
        pairs += [(str(Path(item.module).parent), '<extension>') for item in loaded if item.private]
        pairs += [(os.path.realpath(old), new) for old, new in pairs]
        self.pairs = sorted({pair for pair in pairs if len(pair[0]) > 1}, key=lambda pair: -len(pair[0]))

    def __call__(self, value):
        if isinstance(value, str):
            for old, new in self.pairs:
                value = value.replace(old, new)
            return value
        if isinstance(value, dict):
            return {self(key): self(item) for key, item in value.items()}
        return [self(item) for item in value] if isinstance(value, list) else value


class Process:
    """One worker process with its time limit, memory limit and memory samples."""

    def __init__(self, control, spec, environment):
        control.mkdir(parents=True)
        (control / 'spec.json').write_text(json.dumps(spec), encoding='utf-8')
        self.control, self.stopped = control, ''
        with (control / 'log').open('wb') as log:
            self.created = time.monotonic()
            self.child = subprocess.Popen([sys.executable, str(WORKER), str(control / 'spec.json')], stdin=subprocess.DEVNULL,
                                          stdout=log, stderr=log, cwd=spec['folder'], env=environment,
                                          start_new_session=True)
        self.sampler = instruments.Sampler(self.child.pid)

    def marks(self):
        rows = []
        path = self.control / 'marks'
        for line in path.read_text().splitlines() if path.is_file() else ():
            name, _, moment = line.partition(' ')
            try:
                rows.append((name, float(moment)))
            except ValueError:
                continue
        return rows

    def stop(self, reason):
        self.stopped = reason
        for pid in instruments.tree(self.child.pid) | {self.child.pid}:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def wait(self, limit, halted, deadline=None, memory=None):
        """Sample until the end. The limit applies to each phase: setup, each warm-up run and the run.

        The start and the end of the process are no work of the case. They have the limit PROCESS_S or the limit of the
        case, the longer one, so a computer under load gives no timeout of the case.
        """
        while True:
            used = self.sampler.sample()
            try:
                self.child.wait(INTERVAL_S)
                break
            except subprocess.TimeoutExpired:
                pass
            moment = time.monotonic()
            phase, started = max(self.marks(), key=lambda row: row[1], default=('', self.created))
            self.limit = limit if phase in TIMED else max(limit, PROCESS_S)
            if halted.is_set():
                self.stop('interrupted')
            elif deadline is not None and moment > deadline:
                self.stop('the time budget of the run ended')
            elif memory and used > memory:
                self.stop('the process tree passed the memory budget')
            elif moment - started > self.limit:
                self.stop('time limit')
            if self.stopped:
                self.child.wait()
                break
        self.ended = time.monotonic()
        return self

    def result(self):
        path = self.control / 'result.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None

    def log(self):
        return (self.control / 'log').read_text(encoding='utf-8', errors='replace').strip()


@contextmanager
def locked(folder):
    """Keep a second process away from the run directory."""
    with (folder / 'run.lock').open('w') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('another process works on this run') from error
        yield


class Runner:
    def __init__(self, folder, options, loaded, problems, *, progress=None, statistics_of_kb=None):
        self.folder, self.options = Path(folder), options
        self.suites, self.problems = loaded, problems
        self.progress = progress or (lambda text: None)
        self.statistics_of_kb = statistics_of_kb    # function(run folder): text that describes the result
        self.halted, self.write_lock = threading.Event(), threading.Lock()
        self.prepare_locks, self.prepare_guard = {}, threading.Lock()
        self.work = self.folder / '.work'
        self.clean = Clean(self.folder, loaded.values())
        self.metrics = {row.id for row in suites.load_metrics(suites.METRICS / 'core.json')}
        self.metrics |= {row.id for item in loaded.values() for row in item.metrics}
        self.done = 0

    # Plan
    def value(self, item, name):
        given = self.options[name]
        own = (getattr(item, name) or {}).get(self.options['profile'])
        return given if given is not None else own if own is not None else PROFILE_DEFAULTS[self.options['profile']][name]

    def plan(self):
        """Order: the seed shuffles the cases in each repetition, and the variants rotate, so each variant stands at
        each position the same number of times when the repetitions are a multiple of the variant count."""
        self.cases, rows = {}, []
        wanted = set(self.options['cases'])
        for item in self.suites.values():
            with collected_warnings() as faults:
                cases = suites.cases_of(item, self.options['profile'])
            if faults:      # a case that load_cases left out
                self.problems[item.id] = self.clean('; '.join(dict.fromkeys(faults)))
            for case in cases:
                if not wanted or case.id in wanted or f'{item.id}:{case.id}' in wanted:
                    self.cases[item.id, case.id] = case
        found = {name for suite, case in self.cases for name in (case, f'{suite}:{case}')}
        absent = (f'the profile {self.options["profile"]} has no case {sorted(wanted - found)}; '
                  'use --list with a profile to see its cases')
        if not check_warning(wanted <= found, absent):
            self.problems['cases'] = absent
        rounds = max((self.value(item, 'repetitions') for item in self.suites.values()), default=0)
        for repetition in range(1, rounds + 1):
            keys = [key for key in self.cases if self.value(self.suites[key[0]], 'repetitions') >= repetition]
            random.Random(f'{self.options["seed"]}:{repetition}').shuffle(keys)
            for suite, case_id in keys:
                item, case = self.suites[suite], self.cases[suite, case_id]
                variants = item.variants_of(case)
                shift = (repetition - 1 + int(model.digest([suite, case_id])[:8], 16)) % max(len(variants), 1)
                for variant in variants[shift:] + variants[:shift]:
                    rows.append(dict(order=len(rows) + 1, id=model.attempt_id(suite, case_id, variant.id, repetition, 1),
                                     suite=suite, case_id=case_id, variant=variant.id, repetition=repetition,
                                     seed=attempt_seed(self.options['seed'], suite, case_id, repetition),
                                     required=case.kind not in OPTIONAL_KINDS and case.profiles != ['full']))
        return rows

    def create(self):
        """Write the files that fix the run before the first attempt."""
        self.rows = self.plan()
        need(self.rows, 'the selection holds no case')
        for name in ('attempts', 'observations', 'failures'):
            write(self.folder / RUN_FILES[name], b'')
        write_lines(self.folder / RUN_FILES['cases'], [
            dict(suite=suite, digest=case.digest(), variants=[row.id for row in self.suites[suite].variants_of(case)],
                 case=case.to_json()) for (suite, _), case in self.cases.items()])
        write_json(self.folder / RUN_FILES['plan'], self.rows)
        facts = system.record()
        write_json(self.folder / RUN_FILES['system'], facts)
        self.run = dict(
            schema_version=model.SCHEMA_VERSION, run_id=self.options['run_id'], state='running', created_utc=now(),
            finished_utc=None, revision=system.revision(), options=self.options, sample_interval_s=INTERVAL_S,
            suites={item.id: dict(
                title=item.title, question=item.question, version=item.version, private=item.private,
                module_digest=module_digest(item),
                repetitions=self.value(item, 'repetitions'), warmups=self.value(item, 'warmups'),
                variants=[row.to_json() for row in item.variants], metrics=[row.to_json() for row in item.metrics],
                comparisons=[row.to_json() for row in item.comparisons]) for item in self.suites.values()},
            metric_dictionary=model.digest((suites.METRICS / 'core.json').read_bytes()),
            problems=self.problems, interruptions=[], sessions=[], coverage=[], kb_statistics=None)
        write_json(self.folder / RUN_FILES['run'], self.run)

    def reopen(self):
        """Check that nothing changed, drop the data of unfinished attempts and keep the finished ones."""
        self.run = json.loads((self.folder / RUN_FILES['run']).read_text(encoding='utf-8'))
        need(self.run['schema_version'] == model.SCHEMA_VERSION, 'the run has another schema version')
        self.rows = json.loads((self.folder / RUN_FILES['plan']).read_text(encoding='utf-8'))
        fresh, changes = self.plan(), []
        current = system.revision()
        if current['source_digest'] != self.run['revision']['source_digest']:
            changes.append('program or case files')
        if system.fingerprint(system.record()) != system.fingerprint(json.loads(
                (self.folder / RUN_FILES['system']).read_text(encoding='utf-8'))):
            changes.append('computer or interpreter')
        saved = {(row['suite'], row['case']['id']): row['digest'] for row in read_lines(self.folder / RUN_FILES['cases'])}
        if saved != {key: case.digest() for key, case in self.cases.items()}:
            changes.append('cases')
        if {name: row['module_digest'] for name, row in self.run['suites'].items()} != {
                name: module_digest(item) for name, item in self.suites.items()}:
            changes.append('suite modules')
        if fresh != self.rows:
            changes.append('plan')
        need(not changes, f'the run cannot continue, because these inputs changed: {", ".join(changes)}. '
             'Start a new run and use --compare')
        attempts = [row for row in read_lines(self.folder / RUN_FILES['attempts']) if row['status'] in FINAL]
        kept = {row['id'] for row in attempts}
        need(len(kept) == len(attempts), 'attempts.jsonl holds one identifier two times')
        prepared = {f'{suite}:{case}:prepare' for suite, case in self.cases
                    if (self.shared(suite, case) / '.prepared').is_file()}
        write_lines(self.folder / RUN_FILES['attempts'], attempts)
        write_lines(self.folder / RUN_FILES['observations'], [
            row for row in read_lines(self.folder / RUN_FILES['observations']) if row['attempt_id'] in kept | prepared])
        write_lines(self.folder / RUN_FILES['failures'], [
            row for row in read_lines(self.folder / RUN_FILES['failures']) if row['attempt_id'] in kept])

    # Execution
    def shared(self, suite, case_id):
        return self.work / 'shared' / f'{suite}~{case_id}'

    def environment(self, folder, suite, case_id, variant):
        """User state and settings stay out of an attempt. Only the local model files of the user are visible."""
        cache = self.work / 'cache' / f'{suite}~{case_id}~{variant}'
        inner = cache / 'engineering-skills'
        inner.mkdir(parents=True, exist_ok=True)
        models = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'engineering-skills/models'
        if models.is_dir() and not (inner / 'models').is_symlink():
            try:
                (inner / 'models').symlink_to(models.resolve())
            except FileExistsError:
                pass
        environment = {name: value for name, value in os.environ.items()
                       if name not in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME', 'PYTHONPATH')}
        environment.update(
            XDG_STATE_HOME=str(folder / '.state'), XDG_CONFIG_HOME=str(folder / '.config'), XDG_CACHE_HOME=str(cache),
            PYTHONPYCACHEPREFIX=str(self.work / 'bytecode'), PYTHONHASHSEED='0', HF_HUB_OFFLINE='1',
            TRANSFORMERS_OFFLINE='1')
        return environment

    def process(self, phase, row, folder, name, *, output=None, warmups=0, limit, deadline=None):
        suite, case = self.suites[row['suite']], self.cases[row['suite'], row['case_id']]
        public = case.to_json()
        if phase in ('prepare', 'run'):
            public['expected'] = None
        spec = dict(module=suite.module, suite=suite.id, case=public, variant=row['variant'], phase=phase,
                    folder=str(folder), shared=str(self.shared(suite.id, case.id)),
                    evidence=str(self.folder / model.EVIDENCE / slug(row['id'])), seed=row['seed'],
                    repetition=row['repetition'], warmups=warmups, output=output, metrics=sorted(self.metrics))
        control = self.work / 'control' / f'{slug(row["id"])}~{name}'
        shutil.rmtree(control, ignore_errors=True)
        return Process(control, spec, self.environment(folder, suite.id, case.id, row['variant'])).wait(
            limit, self.halted, deadline, self.options['budget_memory_bytes'] if phase == 'run' else None)

    def prepare(self, row):
        """Run prepare one time for a case. Return an empty text or the reason of its failure."""
        key = row['suite'], row['case_id']
        with self.prepare_guard:
            lock = self.prepare_locks.setdefault(key, threading.Lock())
        with lock:
            shared = self.shared(*key)
            marker = shared / '.prepared'
            if marker.is_file():
                return marker.read_text()
            shutil.rmtree(shared, ignore_errors=True)
            shared.mkdir(parents=True)
            ident = f'{row["suite"]}:{row["case_id"]}:prepare'
            done = self.process('prepare', dict(row, id=ident), shared, 'prepare',
                                limit=max(600, 10 * self.cases[key].timeout_s), deadline=self.deadline)
            if done.stopped and done.stopped != 'time limit':
                return done.stopped
            result = done.result()
            reason = '' if result and not result['error'] else self.clean(
                (result or {}).get('error') or done.stopped or f'the process ended with code {done.child.returncode}')
            with self.write_lock:
                append(self.folder / RUN_FILES['observations'],
                       [dict(item, attempt_id=ident) for item in (result or {}).get('observations', [])])
            marker.write_text(reason)
            return reason

    def attempt(self, row, number=1):
        """Execute and record one attempt. Return its record, or None when the run stops before its end."""
        suite, case = self.suites[row['suite']], self.cases[row['suite'], row['case_id']]
        ident = model.attempt_id(row['suite'], row['case_id'], row['variant'], row['repetition'], number)
        row = dict(row, id=ident)
        fields = dict(id=ident, suite=row['suite'], case_id=row['case_id'], variant=row['variant'],
                      repetition=row['repetition'], attempt=number, order=row['order'], seed=row['seed'])
        observations, failures, started = [], [], now()

        def close(status, reason='', **more):
            """Write the data first and the attempt line last."""
            record = Attempt(status=status, reason=self.clean(reason), started_utc=started, ended_utc=now(),
                             **fields, **more)
            for item in observations:
                item.attempt_id = ident
            for item in failures:
                item.attempt_id, item.suite, item.case_id, item.variant = ident, suite.id, case.id, row['variant']
                item.reproduce = reproduce(self.options, suite.id, case.id)
            with self.write_lock:
                append(self.folder / RUN_FILES['observations'], [self.clean(item.to_json()) for item in observations])
                append(self.folder / RUN_FILES['failures'], [self.clean(item.to_json()) for item in failures])
                append(self.folder / RUN_FILES['attempts'], [record.to_json()])
            return record

        variant = next(item for item in suite.variants if item.id == row['variant'])
        reason = suite.excluded(case, variant)
        if reason:
            return close('excluded', reason)
        absent = suite.prerequisites(case, variant)
        if absent:
            return close('unsupported', '; '.join(absent))
        reason = self.prepare(row)
        if self.halted.is_set() or self.over():
            return None
        if reason:
            failures.append(Failure('crash', f'The preparation of the case failed: {reason}', severity='high'))
            return close('error', f'preparation: {reason}')
        folder = self.work / 'attempts' / slug(ident)
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        warmups, before = self.value(suite, 'warmups'), instruments.load()
        done = self.process('run', row, folder, 'run', warmups=warmups, limit=case.timeout_s, deadline=self.deadline)
        after, marks, result = instruments.load(), done.marks(), done.result()
        cores = os.cpu_count() or 1
        foreign = max((value[0] for value in (before, after) if value), default=0) - self.options['concurrency']
        load = dict(load_before=before, load_after=after, exit_code=done.child.returncode,
                    disturbed=foreign > cores / 2 or self.options['concurrency'] > 1 and suite.parallel_safe)
        if done.stopped and done.stopped != 'time limit':
            with self.write_lock:
                self.run['interruptions'].append(dict(attempt_id=ident, reason=done.stopped, at=now(),
                                                      used_s=done.ended - done.created))
            shutil.rmtree(folder, ignore_errors=True)
            return None
        observations += [Observation.from_json(item) for item in (result or {}).get('observations', [])]
        moments = dict(reversed(marks))      # first moment of each phase
        if 'setup' in moments:
            observations.append(Observation('time.process_start', moments['setup'] - done.created, method='monotonic',
                                            operation='process-start', process='runner'))
        ended = moments.get('exit', done.ended)
        lower = bool(done.stopped)
        observations.append(Observation('time.wait', ended - done.created, method='monotonic', operation='wait',
                                        process='runner', lower_bound=lower))
        observations += self.memory(done.sampler)
        if done.stopped or not result or result['error']:
            log = done.log()
            where = self.evidence(ident, 'worker-log.txt', self.clean(log)) if log else ''
            if done.stopped:
                phase = marks[-1][0] if marks else 'process start'
                last = marks[-1][1] if marks else done.created
                if phase == 'run':
                    observations.append(Observation('time.run', done.ended - last, method='perf_counter',
                                                    lower_bound=True))
                else:
                    observations.append(Observation('time.run', None, 'unavailable',
                                                    f'the time limit ended the phase {phase}'))
                reason, status = f'the phase {phase} passed the time limit of {done.limit:g} s', 'timeout'
                failures.append(Failure('timeout', f'The {reason}.', evidence=where))
            else:
                code = done.child.returncode
                reason, status = result['error'] if result else (
                    f'signal {-code} ended the process' + ('; the system can send it when memory ends' if code == -9
                                                           else '') if code < 0 else
                    f'the process ended with code {code} and no result'), 'error'
                failures.append(Failure('crash', reason, severity='high', evidence=where))
            self.process('cleanup', row, folder, 'cleanup', limit=case.timeout_s)
            shutil.rmtree(folder, ignore_errors=True)
            return close(status, reason, **load)
        output = self.clean(result['output'])
        place = f'{model.OUTPUTS}/{slug(ident)}.json'
        write_json(self.folder / place, output)
        load.update(output=place, output_sha256=model.digest((self.folder / place).read_bytes()))
        scored = self.process('score', row, folder, 'score', output=result['output'], limit=max(case.timeout_s, 60))
        verdict = scored.result()
        if scored.stopped == 'interrupted':
            return None
        shutil.rmtree(folder, ignore_errors=True)
        if not verdict or not verdict['score']:
            reason = 'scorer: ' + ((verdict or {}).get('error') or scored.stopped or
                                   f'the process ended with code {scored.child.returncode}')
            where = self.evidence(ident, 'scorer-log.txt', self.clean(scored.log())) if scored.log() else ''
            failures.append(Failure('scorer', reason, severity='high', evidence=where))
            return close('error', reason, **load)
        observations += [Observation.from_json(item) for item in verdict['observations'] + verdict['score']['observations']]
        if 'cleanup_s' in verdict:
            observations.append(Observation('time.cleanup', verdict['cleanup_s'], method='perf_counter',
                                            operation='cleanup'))
        failures += [Failure.from_json(item) for item in verdict['score']['failures']]
        if verdict.get('cleanup_error'):
            failures.append(Failure('cleanup', f'The cleanup failed: {verdict["cleanup_error"]}', severity='high'))
        if not verdict['score']['passed'] and not failures:
            failures.append(Failure('wrong-result', 'The scorer refused the result.', expected=case.expected,
                                    observed=output))
        return close('successful' if verdict['score']['passed'] else 'failed', outcome=verdict['score']['outcome'],
                     **load)

    @staticmethod
    def memory(sampler):
        common = dict(method=f'sample each {INTERVAL_S:g} s', operation='process-tree', process='tree')
        if not sampler.count:
            supported = instruments.MAC or instruments.LINUX
            state, reason = (('unavailable', 'the process ended before the first sample') if supported else
                             ('unsupported', 'this system has no counter for a process tree'))
            return [Observation(name, None, state, reason, operation='process-tree', process='tree')
                    for name in ('memory.peak_tree', 'memory.peak_time', 'memory.workers')]
        return [Observation('memory.peak_tree', sampler.peak, **common),
                Observation('memory.peak_time', sampler.at, **common),
                Observation('memory.samples', sampler.count, **common),
                Observation('memory.workers', sampler.processes, **common)]

    def evidence(self, ident, name, text):
        place = f'{model.EVIDENCE}/{slug(ident)}/{name}'
        write(self.folder / place, text)
        return place

    def over(self):
        return self.deadline is not None and time.monotonic() > self.deadline

    def repetition(self, row, finished):
        """Run one repetition with its retries, except the attempts that an earlier session finished."""
        for number in range(1, self.options['retries'] + 2):
            ident = model.attempt_id(row['suite'], row['case_id'], row['variant'], row['repetition'], number)
            record = finished.get(ident)
            if record is not None:
                self.done += number == 1
            else:
                if self.halted.is_set() or self.over():
                    return
                try:
                    record = self.attempt(row, number)
                except Exception as error:  # one faulty suite leaves the other attempts usable
                    with self.write_lock:
                        self.problems[row['suite']] = self.clean(f'{ident}: {type(error).__name__}: {error}')
                    self.progress(f'problem {ident}: {error}')
                    return
                if record is None:
                    return
                record = record.to_json()
                with self.write_lock:
                    self.done += number == 1
                self.progress(f'[{self.done}/{len(self.rows)}] {ident} {record["status"]}'
                              + (f': {record["reason"]}' if record['reason'] else ''))
            if record['status'] in ('successful', 'unsupported', 'excluded'):
                return

    def execute(self):
        """Run every planned attempt that has no record. Return the state of the run."""
        limit = self.options['budget_seconds']
        self.deadline = time.monotonic() + limit if limit else None
        finished = {row['id']: row for row in read_lines(self.folder / RUN_FILES['attempts'])}
        session = dict(started_utc=now(), load=instruments.load(), swap_bytes=system.swap_used(),
                       attempts_before=len(finished))
        self.run['sessions'].append(session)
        started = time.monotonic()
        together = [row for row in self.rows if self.suites[row['suite']].parallel_safe]
        alone = [row for row in self.rows if not self.suites[row['suite']].parallel_safe]
        interrupted = False
        if self.options['concurrency'] == 1:
            together, alone = self.rows, []
        previous = signal.signal(signal.SIGTERM, signal.default_int_handler) \
            if threading.current_thread() is threading.main_thread() else None
        try:
            with ThreadPoolExecutor(self.options['concurrency']) as pool:
                try:
                    for _ in pool.map(lambda row: self.repetition(row, finished), together):
                        pass
                    for row in alone:
                        pool.submit(self.repetition, row, finished).result()
                except KeyboardInterrupt:
                    self.halted.set()
                    raise
        except KeyboardInterrupt:
            interrupted = True
        finally:
            if previous is not None:
                signal.signal(signal.SIGTERM, previous)
        session.update(ended_utc=now(), elapsed_s=time.monotonic() - started, load_after=instruments.load(),
                       swap_bytes_after=system.swap_used())
        return self.finish(interrupted)

    # End of the run
    def finish(self, interrupted=False):
        attempts = read_lines(self.folder / RUN_FILES['attempts'])
        known = {row['id'] for row in attempts}
        reason = 'the user stopped the run' if interrupted else 'the budget of the run ended' if self.over() else \
            'a problem of the suite stopped the attempt'
        absent = [Attempt(id=row['id'], suite=row['suite'], case_id=row['case_id'], variant=row['variant'],
                          repetition=row['repetition'], attempt=1, order=row['order'], seed=row['seed'],
                          status='incomplete', reason=reason).to_json() for row in self.rows if row['id'] not in known]
        append(self.folder / RUN_FILES['attempts'], absent)
        last, tries = {}, {}
        for row in attempts:
            key = row['id'].rpartition(':')[0]
            tries[key] = tries.get(key, 0) + 1
            if row['attempt'] == tries[key]:
                last[key] = row['status']
        open_retries = any(status in ('failed', 'error', 'timeout') and tries[key] <= self.options['retries']
                           for key, status in last.items())
        self.run.update(state='interrupted' if interrupted else 'incomplete' if absent or open_retries else 'complete',
                        finished_utc=now(), problems=self.problems)
        coverage = statistics.coverage(self.rows, read_lines(self.folder / RUN_FILES['attempts']))
        self.run['coverage'] = [row.to_json() for row in coverage]
        if self.statistics_of_kb and self.run['state'] == 'complete' and self.run['kb_statistics'] is None:
            self.run['kb_statistics'] = self.clean(self.statistics_of_kb(self.folder))
        write_json(self.folder / RUN_FILES['run'], self.run)
        for source, name in RESEARCH:
            if source.is_file():
                write(self.folder / RUN_FILES[name], source.read_bytes())
        if self.run['state'] == 'complete':
            shutil.rmtree(self.work, ignore_errors=True)
        statistics.write_summary(self.folder)
        return self.run


def reproduce(options, suite=None, case=None):
    """Command that repeats the run or one case with the same settings."""
    parts = ['eng_sk benchmark', f'--profile {options["profile"]}', f'--seed {options["seed"]}']
    parts += [f'--suite {name}' for name in ([suite] if suite else options['suites'])]
    parts += [f'--case {name}' for name in ([case] if case else options['cases'])]
    for name in ('repetitions', 'warmups'):
        if options[name] is not None:
            parts.append(f'--{name} {options[name]}')
    for name in ('concurrency', 'retries'):
        if options[name] != {'concurrency': 1, 'retries': 0}[name]:
            parts.append(f'--{name} {options[name]}')
    return ' '.join(parts)


def new_folder(out, label):
    run_id = secrets.token_hex(4)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out.mkdir(parents=True, exist_ok=True)
    guard = out / '.gitignore'
    if not guard.exists():
        guard.write_text('*\n')          # private results stay out of every commit
    folder = out / f'{stamp}-{re.sub(r"[^A-Za-z0-9.]", "", label)}-{run_id}'
    folder.mkdir()
    return folder, run_id


def checksums(folder):
    """Digest of every file of the run, except the list itself, the lock and the work folder."""
    rows = []
    for path in sorted(folder.rglob('*')):
        name = path.relative_to(folder).as_posix()
        if path.is_file() and name not in (RUN_FILES['checksums'], 'run.lock') and not name.startswith('.work/'):
            rows.append(f'{model.digest(path.read_bytes())}  {name}\n')
    write(folder / RUN_FILES['checksums'], ''.join(rows))


def build_pages(folder):
    """Pages of each renderer from the saved run, without a write. Return ({name: bytes}, problems)."""
    from . import text_pages

    run = renderer.Run(folder)
    found, problems = renderer.discover()
    pages = {}
    for item in [*text_pages.RENDERERS, *found]:
        try:
            for name, data in item.render(run).items():
                path = Path(name)
                need(not path.is_absolute() and '..' not in path.parts, f'{name} lies outside the run')
                need(name not in RUN_FILES.values() and path.parts[0] not in (model.OUTPUTS, model.EVIDENCE, '.work'),
                     f'{name} belongs to the runner')
                pages[name] = data if isinstance(data, bytes) else data.encode()
        except Exception as error:  # one faulty renderer leaves the other pages usable
            problems[item.id] = f'{type(error).__name__}: {error}'
    return pages, problems


def render(folder):
    """Write the pages and the digests. Return (written names, problems)."""
    pages, problems = build_pages(folder)
    for name, data in pages.items():
        write(folder / name, data)
    checksums(folder)
    return sorted(pages), problems

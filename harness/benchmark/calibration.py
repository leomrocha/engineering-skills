"""Calibration of the instruments against tasks of known cost, and the measured overhead of the instruments.

The tasks run through the same worker process, sampler and counters as each benchmark attempt. system.json keeps each
measured value beside its known value. A value outside its bounds stays visible; it stops no run.
"""
import json
import math
import statistics
import subprocess
import sys
import time

from . import context, instruments, model
from .model import Case, Observation, Score, Variant
from .suite import Suite

MIB = 1024 * 1024
# task: metric, known value, lowest and highest accepted value
TASKS = {
    'empty': ('time.run', 0.0, 0.0, 0.005),
    'sleep': ('time.run', 0.2, 0.2, 0.3),
    'processor': ('cpu.total', 0.2, 0.19, 0.26),
    'child-processor': ('cpu.total', 0.2, 0.19, 0.4),
    'memory': ('memory.over_baseline', 96 * MIB, 86 * MIB, 110 * MIB),
    'child-memory': ('memory.peak_tree', 128 * MIB, 128 * MIB, 220 * MIB),
    'write': ('io.write_bytes', 16 * MIB, 16 * MIB, 20 * MIB),
    'operations': ('time.operation', 0.05, 0.05, 0.1),
}
BURN = 'import time\nend = time.process_time() + 0.2\nwhile time.process_time() < end: pass'
HOLD = f'import time\ndata = bytearray(b"x") * {128 * MIB}\ntime.sleep(0.3)'


class Calibration(Suite):
    id, title, question = 'calibration', 'Calibration', 'Do the instruments return the known cost of a task?'
    variants = (Variant('known', 'Task of known cost'),)

    def cases(self, profile):
        return [Case(id=name, title=name, purpose='Calibrate an instrument.', task=f'Do the task {name}.', input=name,
                     expected=None, scoring='The runner compares the measured value with the known value.',
                     reason='A known cost shows the error of an instrument.', timeout_s=30, profiles=list(model.PROFILES),
                     source=dict(title='Calibration tasks', license='project license', revision='1')) for name in TASKS]

    def run(self, ctx, case, variant, state):
        name = case.input
        if name == 'sleep':
            time.sleep(0.2)
        elif name == 'processor':
            exec(BURN, {})
        elif name in ('child-processor', 'child-memory'):
            subprocess.run([sys.executable, '-c', BURN if name == 'child-processor' else HOLD], check=True)
        elif name == 'memory':
            return len(bytearray(b'x') * (96 * MIB))
        elif name == 'write':
            import os
            with open(ctx.folder / 'data', 'wb') as stream:
                stream.write(os.urandom(16 * MIB))
                stream.flush()
                os.fsync(stream.fileno())
        elif name == 'operations':
            with ctx.time('outer'):
                with ctx.time('inner'):
                    time.sleep(0.05)

    def score(self, ctx, case, variant, output):
        return Score(True, 'unscored')


SUITES = [Calibration()]
SUITES[0].module, SUITES[0].private = 'harness.benchmark.calibration', False


def clock_overhead():
    """Median cost of one ctx.time block and of one memory sample, in seconds."""
    ctx = context.Context('.', '.', '.', seed=1)
    blocks, samples = [], []
    for _ in range(500):
        started = time.perf_counter()
        with ctx.time('empty'):
            pass
        blocks.append(time.perf_counter() - started)
    import os
    for _ in range(100):
        started = time.perf_counter()
        instruments.tree_memory(os.getpid())
        samples.append(time.perf_counter() - started)
    return statistics.median(blocks), statistics.median(samples)


def control_overhead(runner, repetitions):
    """Elapsed time of a minimal process alone, and of the empty task through the worker with every instrument."""
    plain, instrumented = [], []
    for index in range(repetitions):
        started = time.monotonic()
        subprocess.run([sys.executable, '-c', 'pass'], check=True)
        plain.append(time.monotonic() - started)
        rows = execute(runner, 'empty', f'control-{index}')
        instrumented.append(rows['time.wait'])
    return dict(minimal_process_s=statistics.median(plain), worker_process_s=statistics.median(instrumented),
                repetitions=repetitions, difference_s=statistics.median(instrumented) - statistics.median(plain))


def execute(runner, name, label):
    """Measure one task. Return {metric: value}; an operation metric gives its largest value."""
    suite = SUITES[0]
    case = next(item for item in suite.cases('quick') if item.id == name)
    folder = runner.work / 'attempts' / f'calibration~{label}'
    folder.mkdir(parents=True)
    spec = dict(module=suite.module, suite=suite.id, case=case.to_json(), variant='known', phase='run',
                folder=str(folder), shared=str(folder), evidence=str(folder / 'evidence'), seed=1, repetition=1,
                warmups=0, output=None, metrics=sorted(runner.metrics))
    from .runner import Process

    done = Process(runner.work / 'control' / f'calibration~{label}', spec,
                   runner.environment(folder, suite.id, name, 'known')).wait(case.timeout_s, runner.halted)
    result = done.result()
    if done.stopped or not result or result['error']:
        raise RuntimeError((result or {}).get('error') or done.stopped or 'no result')
    rows = [Observation.from_json(row) for row in result['observations']] + runner.memory(done.sampler)
    values = {'time.wait': dict(done.marks())['exit'] - done.created}
    for row in rows:
        if row.value is not None:
            values[row.metric] = max(values.get(row.metric, -math.inf), row.value)
    return values


def calibrate(runner):
    """Write calibration and overhead into system.json. The profile quick runs one task."""
    path = runner.folder / model.RUN_FILES['system']
    facts = json.loads(path.read_text(encoding='utf-8'))
    rows = []
    for name in ('empty',) if runner.options['profile'] == 'quick' else TASKS:
        metric, known, low, high = TASKS[name]
        row = dict(task=name, metric=metric, known=known, accepted=[low, high], measured=None, within=None, reason='')
        try:
            row['measured'] = execute(runner, name, name).get(metric)
            if row['measured'] is None:
                row['reason'] = 'this system gives no value'
            else:
                row['within'] = low <= row['measured'] <= high
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            row['reason'] = f'{type(error).__name__}: {error}'
        rows.append(row)
    block, sample = clock_overhead()
    from .runner import INTERVAL_S, write_json

    facts['calibration'] = rows
    facts['overhead'] = dict(timed_operation_s=block, memory_sample_s=sample, sample_share=sample / INTERVAL_S,
                             load=instruments.load(),
                             **control_overhead(runner, 1 if runner.options['profile'] == 'quick' else 5))
    write_json(path, facts)

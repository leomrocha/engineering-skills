"""Child process of the runner: python worker.py SPEC.json. One process does one phase: prepare, run or score.

The worker writes marks (phase name and monotonic time) while it works. The runner reads them to apply the time limit
and to give a lower bound after a timeout. The worker writes its result one time, at its end.
"""
import gc
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path[:] = [item for item in sys.path if item != str(Path(__file__).resolve().parent)]
from harness.benchmark import context, instruments, model, suite as suites  # noqa: E402


def stay_local(event, args):
    """Refuse a connection to another computer. Child processes do not inherit this check."""
    if event == 'socket.connect' and isinstance(args[1], tuple) and args[1]:
        host = str(args[1][0])
        if host not in ('127.0.0.1', '::1', 'localhost'):
            raise PermissionError('the offline benchmark refuses a connection to another computer')


def main(path):
    control = Path(path).parent
    spec = json.loads(Path(path).read_text(encoding='utf-8'))
    marks = (control / 'marks').open('a', encoding='utf-8')

    def mark(name):
        marks.write(f'{name} {time.monotonic()!r}\n')
        marks.flush()

    result = dict(observations=[], output=None, score=None, error='')
    ctx = None
    try:
        sys.addaudithook(stay_local)
        module = suites.load(spec['module'])
        suite = next(item for item in module.SUITES if item.id == spec['suite'])
        case = model.Case.from_json(spec['case'])
        variant = next((item for item in suite.variants if item.id == spec['variant']), None)
        ctx = context.Context(spec['folder'], spec['shared'], spec['evidence'], seed=spec['seed'],
                              repetition=spec['repetition'], phase=spec['phase'], metrics=set(spec['metrics']))

        def timed(metric, function, *args):
            started = time.perf_counter()
            value = function(*args)
            ctx.observations.append(model.Observation(metric, time.perf_counter() - started, method='perf_counter',
                                                      operation=metric.split('.')[1]))
            return value

        if spec['phase'] == 'prepare':
            mark('prepare')
            timed('time.prepare', suite.prepare, ctx, case)
        elif spec['phase'] == 'cleanup':
            pass
        elif spec['phase'] == 'score':
            mark('score')
            score = timed('time.score', suite.score, ctx, case, variant, spec['output'])
            model.need(isinstance(score, model.Score), 'score must return a Score')
            for row in score.observations:
                model.need(row.metric in ctx.metrics, f'metric {row.metric} has no entry in the metric dictionary')
                row.operation = 'score' if row.operation == 'run' else row.operation
            result['score'] = score.to_json()
        else:
            ctx.phase = 'setup'
            mark('setup')
            state = timed('time.setup', suite.setup, ctx, case, variant)
            if spec['warmups']:
                ctx.phase = 'warmup'
                started = time.perf_counter()
                for _ in range(spec['warmups']):
                    mark('warmup')
                    suite.run(ctx, case, variant, state)
                elapsed = time.perf_counter() - started
                ctx.phase, ctx.cache = 'run', 'warm'
                ctx.observations.append(model.Observation('time.warmup', elapsed, method='perf_counter',
                                                          operation='warmup'))
            ctx.phase = 'run'
            gc.collect()
            mark('run')
            with instruments.Counters() as counters:
                output = suite.run(ctx, case, variant, state)
            mark('done')
            model.encode(output)
            result['output'] = output
            ctx.observations += [
                model.Observation(metric, value, method=method, process='worker') if value is not None else
                model.Observation(metric, None, 'unsupported' if 'system' in reason else 'unavailable', reason)
                for metric, value, reason, method in counters.rows()]
    except BaseException as error:  # the runner records each failure of a suite
        import traceback
        traceback.print_exc()
        result['error'] = f'{type(error).__name__}: {error}'
    if ctx is not None:
        result['observations'] = [row.to_json() for row in ctx.observations]
    if ctx is not None and spec['phase'] in ('score', 'cleanup'):
        mark('cleanup')
        started = time.perf_counter()
        try:
            suite.cleanup(ctx, case, variant)
            result['cleanup_s'] = time.perf_counter() - started
        except Exception as error:
            result['cleanup_error'] = f'{type(error).__name__}: {error}'
    temporary = control / 'result.pending'
    temporary.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    os.replace(temporary, control / 'result.json')
    mark('exit')
    return 1 if result['error'] else 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1]))

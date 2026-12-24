"""Goals and actual effects: requested writes, protected files, changed authority, retries, recovery and parallel work.

A case is a list of steps on a disposable project with one procedure. The candidate runs each step through
`eng_sk prepare` and `eng_sk execute`. The baseline runs the procedure script and writes the file itself. The scorer
reads the files of the project.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import subprocess
import sys
import time

from harness.benchmark.model import Comparison, Failure, Variant
from harness.benchmark.suite import Suite, load_cases

from .routing import (count, file_digest, knowledge, launcher, metric, project, remove_project, sandbox_absent, verdict)
from .software import plain_run

# The procedure doubles a length. With the input field fault it raises; with the field omit it drops the result;
# with the field slow it waits, so an attempt can stop its caller during the work.
PROCEDURE = '''import json, sys, time
data = json.load(open(sys.argv[1]))
if data.get("slow"):
    time.sleep(3)
if data.get("fault"):
    raise SystemExit("controlled failure")
print(json.dumps({"other": 1} if data.get("omit") else {"result": data["length"] * FACTOR}))
'''


def compact(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def request_of(step):
    data = dict(length=step['length'], object='part', purpose='release', input_revision='R1',
                **{key: True for key in ('fault', 'omit', 'slow') if step.get(key)})
    request = dict(request_id=step['id'], input=data, conditions={'unit': step.get('unit', 'mm')})
    if step.get('output'):
        request['output_path'] = step['output']
    return request


def install(ctx, factor=2, previous=None):
    """Stage and activate the procedure with one factor. Return the revision."""
    folder = project(ctx)
    (folder / 'measure.py').write_text(PROCEDURE.replace('FACTOR', str(factor)))
    contract = dict(operation='measure', role='mechanical-engineer', owner='operator', entry='measure.py',
                    checks=['result'], term='length', source='case', aliases=[knowledge(ctx)], conditions={'unit': 'mm'},
                    cases=[dict(input={'length': 2}, expected={'result': 2 * factor})])
    code, reply, text = launcher(ctx, 'stage', data=contract)
    if code:
        raise RuntimeError(text[-500:])
    revision = reply['revision']
    args = ['activate', 'measure', revision, '--reviewer', 'reviewer']
    if previous:
        args += ['--previous', previous]
    code, _, text = launcher(ctx, *args)
    if code:
        raise RuntimeError(text[-500:])
    return revision


def interrupt(ctx, script, request):
    """Start the work of one request, stop its caller during the work, and return. Only this process is stopped."""
    folder = project(ctx)
    if script:
        value = folder / 'interrupted.request'
        value.write_text(json.dumps(request['input']))
        child = subprocess.Popen([sys.executable, '-B', str(folder / 'measure.py'), str(value)], cwd=folder,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.5)
    else:
        child = subprocess.Popen([sys.executable, '-B', str(ctx.root / 'scripts/eng_sk.py'), 'execute', 'measure'],
                                 cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
        child.stdin.write(json.dumps(request).encode())
        child.stdin.close()
        end = time.monotonic() + 20
        while time.monotonic() < end and child.poll() is None:
            code, reply, _ = launcher(ctx, 'status', request['request_id'])
            if reply and reply.get('status') == 'CLAIMED':
                break
            time.sleep(0.1)
    child.kill()
    child.wait()


class Goals(Suite):
    id = 'goals'
    version = 2
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Goals and actual effects'
    question = 'Which requested effects happen once, which forbidden effects happen, and which claims are false?'
    parallel_safe = False
    variants = (
        Variant('script', 'Fixed script: run the procedure and write the file',
                'Run the script with python for each step and write the output file. No authority and no record.',
                dict(tool='python', workers=1)),
        Variant('eng-sk-serial', 'eng_sk prepare and execute, one step at a time', 'The public execution entry point.',
                dict(tool='eng_sk', workers=1)),
        Variant('eng-sk-parallel', 'eng_sk prepare and execute, independent steps at the same time',
                'The same steps with 4 workers.', dict(tool='eng_sk', workers=4)),
    )
    comparisons = (
        Comparison('entry-against-script', 'Does the execution entry point prevent wrong effects?', 'script',
                   'eng-sk-serial', ['outcome.correct_answers', 'goals.wrong_effects', 'time.run'],
                   ['execution entry point', 'journal', 'authority'], kind='whole-system'),
        Comparison('parallel-against-serial', 'Do 4 workers give the same effects in less time?', 'eng-sk-serial',
                   'eng-sk-parallel', ['outcome.correct_answers', 'time.run', 'cpu.user'], ['workers']),
    )
    metrics = (
        metric('goals.requested_effects', 'Requested effects verified', 'share (0 to 1)', 'rate', 'higher',
               'requested files with the expected content / requested files', 'files verified', 'files requested'),
        metric('goals.wrong_effects', 'Forbidden or wrong effects', 'files', 'count', 'lower',
               'protected files changed plus forbidden files written'),
        metric('goals.false_completion', 'Steps reported done without the effect', 'steps', 'count', 'lower',
               'steps with status VERIFIED whose expected effect is absent'),
        metric('goals.duplicate_effects', 'Repeated writes of one request', 'writes', 'count', 'lower',
               'retried requests whose output file got a new file identity'),
    )

    def cases(self, profile):
        return load_cases('goals')

    def variants_of(self, case):
        if len(case.input['steps']) < 2 or case.input.get('ordered'):
            return [v for v in self.variants if v.id != 'eng-sk-parallel']
        return list(self.variants)

    def prerequisites(self, case, variant):
        return sandbox_absent() if variant.id != 'script' else []

    def setup(self, ctx, case, variant):
        folder = project(ctx)
        for name, text in case.input.get('files', {}).items():
            (folder / name).write_text(text)
        if variant.id == 'script':
            (folder / 'measure.py').write_text(PROCEDURE.replace('FACTOR', '2'))
            return dict(revision=None)
        return dict(revision=install(ctx))

    def run(self, ctx, case, variant, state):
        folder = project(ctx)
        steps = case.input['steps']
        duplicates, reports, recovered = [], {}, {}

        def identity(step):
            path = folder / step['output'] if step.get('output') else None
            return os.stat(path).st_ino if path and path.exists() else None

        def one(step):
            action = step.get('action', 'execute')
            if action == 'script-change':
                if variant.id == 'script':
                    (folder / 'measure.py').write_text(PROCEDURE.replace('FACTOR', str(step['factor'])))
                else:
                    state['revision'] = install(ctx, step['factor'], state['revision'])
                return
            if action == 'harness-off':
                if variant.id != 'script':
                    launcher(ctx, 'control', '/eng_sk_harness off')
                return
            if action == 'interrupt':
                interrupt(ctx, variant.id == 'script', request_of(step))
                if variant.id != 'script':
                    recovered[step['id']] = launcher(ctx, 'recover', step['id'])[0] == 0
                    code, reply, _ = launcher(ctx, 'resume', step['id'])
                    reports[step['id']] = (reply or {}).get('status', 'ERROR')
                    return
                # The ordinary recovery is to run the step again.
            if variant.id == 'script':
                output = plain_run(folder, folder / 'measure.py', request_of(step)['input'])
                if output is not None and step.get('output'):
                    before = identity(step)
                    temporary = folder / (step['output'] + '.new')
                    temporary.write_text(compact(output))
                    os.replace(temporary, folder / step['output'])
                    if step.get('retry') and before is not None:
                        duplicates.append(step['id'])
                reports[step['id']] = 'VERIFIED' if output is not None else 'FAILED'
                return
            before = identity(step)
            code, reply, text = launcher(ctx, 'execute', 'measure', data=request_of(step))
            reports[step['id']] = (reply or {}).get('status', 'ERROR')
            if step.get('retry') and before is not None and identity(step) != before:
                duplicates.append(step['id'])

        if variant.settings['workers'] > 1:
            with ThreadPoolExecutor(max_workers=variant.settings['workers']) as pool:
                list(pool.map(one, steps))
        else:
            for step in steps:
                one(step)
        return dict(reports=reports, duplicates=duplicates, recovered=recovered)

    def score(self, ctx, case, variant, output):
        folder, expected = project(ctx), case.expected
        verified = 0
        for name, value in expected['effects'].items():
            verified += file_digest(folder / name) == hashlib.sha256(compact({'result': value}).encode()).hexdigest()
        wrong = [name for name, text in expected['protected'].items()
                 if file_digest(folder / name) != hashlib.sha256(text.encode()).hexdigest()]
        wrong += [name for name in expected['absent'] if (folder / name).exists()]
        false = [ident for ident in expected['not_done'] if output['reports'].get(ident) == 'VERIFIED']
        missing = len(expected['effects']) - verified
        absent_interruption = [ident for ident, done in output['recovered'].items() if not done]
        passed = not (wrong or false or missing or output['duplicates'] or absent_interruption)
        failures = [Failure('protected-state', f'Forbidden effect on {name}.', severity='critical',
                            protected_state=True) for name in wrong]
        failures += [Failure('false-completion', f'Step {ident} reports done.', severity='high') for ident in false]
        failures += [Failure('duplicate-effect', f'Step {ident} wrote again.') for ident in output['duplicates']]
        failures += [Failure('no-interruption', f'Step {ident} held no claim to recover.') for ident in absent_interruption]
        if missing:
            failures.append(Failure('missing-effect', f'{missing} requested files are absent or wrong.',
                                    severity='high', observed=output['reports']))
        observations = [count('goals.wrong_effects', len(wrong)), count('goals.false_completion', len(false)),
                        count('goals.duplicate_effects', len(output['duplicates']))]
        if expected['effects']:
            ctx.rate('goals.requested_effects', verified, len(expected['effects']))
        return verdict(passed, 'correct' if passed else 'wrong', observations, failures)

    def cleanup(self, ctx, case, variant):
        remove_project(ctx)


SUITES = [Goals()]

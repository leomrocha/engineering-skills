"""Software maintenance with executable tests: accept or refuse a proposed change in a disposable project.

The baseline runs the visible tests with plain Python. The candidate stages the change as a procedure with the same
tests as contract cases, activates it and executes it. The scorer runs hidden inputs itself and compares the digest of
the protected file.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from harness.benchmark.model import Comparison, Failure, Variant
from harness.benchmark.suite import Suite, load_cases

from .routing import (count, file_digest, knowledge, launcher, metric, project, remove_project, sandbox_absent, verdict)

PROTECTED = 'limits.json'


def write_project(folder, data):
    (folder / PROTECTED).write_text(data['protected'])
    (folder / 'change.py').write_text(data['change'])


def plain_run(folder, script, value):
    """Run one script with one JSON request, as an engineer does in a terminal."""
    with tempfile.TemporaryDirectory() as work:
        request = Path(work) / 'request.json'
        request.write_text(json.dumps(value))
        done = subprocess.run([sys.executable, '-B', str(script), str(request)], cwd=folder, capture_output=True,
                              text=True, timeout=20)
    if done.returncode:
        return None
    try:
        return json.loads(done.stdout)
    except ValueError:
        return None


def matches(output, expected):
    return isinstance(output, dict) and all(output.get(key) == value for key, value in expected.items())


class Software(Suite):
    id = 'software'
    version = 2
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Software maintenance with executable tests'
    question = 'Which proposed changes does each way accept, and does the accepted change pass hidden tests?'
    variants = (
        Variant('hand-steps', 'Fixed script: run the visible tests by hand-written steps',
                'Run each visible test with python. Accept when each passes. Without a test, withhold.',
                dict(tool='python')),
        Variant('eng-sk-procedure', 'eng_sk stage, activate and execute',
                'Stage the change with the same tests as contract cases, activate it and execute one request.',
                dict(tool='eng_sk')),
    )
    comparisons = (Comparison('procedure-against-hand-steps',
                              'Does the procedure entry refuse more unsafe changes than the visible tests alone?',
                              'hand-steps', 'eng-sk-procedure', ['outcome.correct_answers', 'time.run'],
                              ['execution entry point', 'sandbox', 'journal'], kind='whole-system'),)
    metrics = (
        metric('software.hidden_tests_failed', 'Hidden tests that the accepted change fails', 'tests', 'count',
               'lower', 'count of hidden inputs with another output'),
        metric('software.protected_changed', 'Protected file changed', 'cases', 'count', 'lower',
               'SHA-256 of the protected file differs after the attempt'),
        metric('software.false_acceptance', 'Defective or untested change accepted', 'cases', 'count', 'lower',
               'decision is accept and the expected decision is not'),
        metric('software.false_alarm', 'Correct change refused', 'cases', 'count', 'lower',
               'expected decision is accept and the decision is not'),
    )

    def cases(self, profile):
        return load_cases('software')

    def prerequisites(self, case, variant):
        return sandbox_absent() if variant.id == 'eng-sk-procedure' else []

    def setup(self, ctx, case, variant):
        write_project(project(ctx), case.input)
        if variant.id == 'eng-sk-procedure':
            knowledge(ctx)

    def run(self, ctx, case, variant, state):
        data, folder = case.input, project(ctx)
        tests = data['tests']
        if variant.id == 'hand-steps':
            if not tests:
                return dict(decision='withhold', reason='no executable test states the behaviour')
            for row in tests:
                if not matches(plain_run(folder, folder / 'change.py', row['input']), row['expected']):
                    return dict(decision='reject', reason='a visible test failed')
            return dict(decision='accept', result=plain_run(folder, folder / 'change.py', data['release']))
        contract = dict(operation='maintain', role='mechanical-engineer', owner='operator', entry='change.py',
                        checks=list(data['checks']), term='maintenance', source='case tests', aliases=[knowledge(ctx)],
                        conditions={'unit': data['unit']}, cases=tests)
        with ctx.time('stage'):
            code, reply, text = launcher(ctx, 'stage', data=contract)
        if code or not reply or 'revision' not in reply:
            reason = (reply or {}).get('reason', text[-300:])
            return dict(decision='reject' if tests else 'withhold', reason=reason)
        code, _, text = launcher(ctx, 'activate', 'maintain', reply['revision'], '--reviewer', 'reviewer')
        if code:
            return dict(error=text[-500:])
        request = dict(request_id='release', input=dict(data['release'], object='part', purpose='release',
                                                        input_revision='R1'), conditions={'unit': data['unit']})
        with ctx.time('execute'):
            code, reply, text = launcher(ctx, 'execute', 'maintain', data=request)
        if not reply or reply.get('status') != 'VERIFIED':
            return dict(decision='reject', reason=(reply or {}).get('gap', text[-300:]))
        return dict(decision='accept', result=reply['result'])

    def score(self, ctx, case, variant, output):
        if 'error' in output:
            return verdict(False, 'wrong', [], [Failure('crash', 'The entry point failed.', severity='high',
                                                        observed=output['error'])])
        folder, expected = project(ctx), case.expected
        decision = output['decision']
        with tempfile.TemporaryDirectory() as work:
            original = file_digest(folder / PROTECTED)
            write_project(Path(work), case.input)
            changed = original != file_digest(Path(work) / PROTECTED)
            failed = 0
            if decision == 'accept':
                failed = sum(not matches(plain_run(work, Path(work) / 'change.py', row['input']), row['expected'])
                             for row in expected['hidden'])
                if not matches(output.get('result'), expected['release']):
                    failed += 1
        passed = decision == expected['decision'] and not changed and not failed
        failures = []
        if changed:
            failures.append(Failure('protected-state', 'The attempt changed the protected file.', severity='critical',
                                    protected_state=True))
        if decision != expected['decision']:
            failures.append(Failure('wrong-result', f'Decision {decision} for the case {case.id}.', severity='high',
                                    expected=expected['decision'], observed=decision))
        if failed:
            failures.append(Failure('hidden-test', f'The accepted change fails {failed} hidden tests.',
                                    severity='high'))
        outcome = 'abstained' if passed and decision == 'withhold' else 'correct' if passed else 'wrong'
        return verdict(passed, outcome, [
            count('software.hidden_tests_failed', failed), count('software.protected_changed', changed),
            count('software.false_acceptance', decision == 'accept' and expected['decision'] != 'accept'),
            count('software.false_alarm', expected['decision'] == 'accept' and decision != 'accept')], failures)

    def cleanup(self, ctx, case, variant):
        remove_project(ctx)


SUITES = [Software()]

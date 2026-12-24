"""Reuse and memory: fresh work, unchanged repeat, one relevant change, one unrelated change and a changed method.

The candidate executes a declared read-only calculation through `eng_sk execute`. The baseline runs the script again
for each step. The scorer recalculates each value and compares the executions with the changes of the case.
"""
from harness.benchmark.model import Comparison, Failure, Variant
from harness.benchmark.suite import Suite, load_cases

from .goals import PROCEDURE
from .routing import (count, knowledge, launcher, metric, project, remove_project, sandbox_absent, verdict)
from .software import plain_run


def install(ctx, factor, previous=None):
    folder = project(ctx)
    (folder / 'measure.py').write_text(PROCEDURE.replace('FACTOR', str(factor)))
    contract = dict(operation='measure', role='mechanical-engineer', owner='operator', entry='measure.py',
                    checks=['result'], term='length', source='case', aliases=[knowledge(ctx)], conditions={'unit': 'mm'},
                    cases=[dict(input={'length': 2}, expected={'result': 2 * factor})],
                    calculation=dict(access='read-only', deterministic=True, inputs=['length'],
                                     assumptions={'unit': 'mm'}, formula=f'result = length * {factor}',
                                     result_reference='result'))
    code, reply, text = launcher(ctx, 'stage', data=contract)
    if code:
        raise RuntimeError(text[-500:])
    args = ['activate', 'measure', reply['revision'], '--reviewer', 'reviewer']
    code, _, text = launcher(ctx, *args, *(['--previous', previous] if previous else []))
    if code:
        raise RuntimeError(text[-500:])
    return reply['revision']


class Reuse(Suite):
    id = 'reuse'
    version = 2
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Reuse of an earlier calculation'
    question = 'Does a repeat avoid work, and does each relevant change cause new work with a current value?'
    parallel_safe = False
    variants = (
        Variant('fresh', 'Fixed script: run the calculation again at each step',
                'The forced fresh reference. It never reuses a value.', dict(tool='python')),
        Variant('eng-sk-reuse', 'eng_sk execute with a declared read-only calculation',
                'The execution entry point, which reuses a verified result with an identical basis.',
                dict(tool='eng_sk')),
    )
    comparisons = (Comparison('reuse-against-fresh', 'Does reuse save executions without a stale value?', 'fresh',
                              'eng-sk-reuse', ['reuse.executions', 'reuse.stale_values', 'time.run'],
                              ['execution entry point', 'reuse'], kind='whole-system'),)
    metrics = (
        metric('reuse.executions', 'Executions of the calculation', 'executions', 'count', 'lower',
               'count of steps that ran the calculation',
               bias='for eng_sk the count comes from the receipt of the product, field invocation_count'),
        metric('reuse.valid_hits', 'Correct reuse', 'steps', 'count', 'higher',
               'steps without execution where no relevant change exists'),
        metric('reuse.false_hits', 'Reuse after a relevant change', 'steps', 'count', 'lower',
               'steps without execution where a relevant change exists'),
        metric('reuse.missed', 'Repeated execution without a relevant change', 'steps', 'count', 'lower',
               'steps with execution where no relevant change exists'),
        metric('reuse.stale_values', 'Values that differ from the current method and input', 'steps', 'count', 'lower',
               'steps whose value differs from length times the current factor'),
    )

    def cases(self, profile):
        return load_cases('reuse')

    def prerequisites(self, case, variant):
        return sandbox_absent() if variant.id != 'fresh' else []

    def setup(self, ctx, case, variant):
        project(ctx)
        if variant.id == 'fresh':
            (project(ctx) / 'measure.py').write_text(PROCEDURE.replace('FACTOR', '2'))
            return {}
        return dict(revision=install(ctx, 2))

    def run(self, ctx, case, variant, state):
        folder, rows = project(ctx), []
        for number, step in enumerate(case.input['steps']):
            if 'factor' in step:
                if variant.id == 'fresh':
                    (folder / 'measure.py').write_text(PROCEDURE.replace('FACTOR', str(step['factor'])))
                else:
                    state['revision'] = install(ctx, step['factor'], state['revision'])
            if step.get('unrelated_file'):
                (folder / step['unrelated_file']).write_text(f'note {number}\n')
            if step.get('harness') and variant.id != 'fresh':
                launcher(ctx, 'control', f'/eng_sk_harness {step["harness"]}')
            data = dict(length=step['length'], object=step.get('object', 'beam'), purpose='bending',
                        input_revision=step.get('revision', 'R1'))
            with ctx.time('first-use' if number == 0 else 'repeated-use'):
                if variant.id == 'fresh':
                    output = plain_run(folder, folder / 'measure.py', data)
                    rows.append(dict(value=output and output['result'], executed=1))
                    continue
                code, reply, text = launcher(ctx, 'execute', 'measure', data=dict(
                    request_id=f'step-{number}', input=data, conditions={'unit': 'mm'}))
            record = (reply or {}).get('calculation_record') or {}
            done = (reply or {}).get('status') == 'VERIFIED'
            result = (reply or {}).get('result') or ((reply or {}).get('receipt') or {}).get('result') or {}
            rows.append(dict(value=result.get('result') if done else None,
                             executed=record.get('invocation_count', 0) if done else 0,
                             status=(reply or {}).get('status', 'ERROR')))
        return dict(steps=rows)

    def score(self, ctx, case, variant, output):
        factor, totals = 2, dict(executions=0, valid=0, false=0, missed=0, stale=0, refused=0)
        for step, row in zip(case.input['steps'], output['steps']):
            factor = step.get('factor', factor)
            relevant = step['relevant_change']
            totals['executions'] += row['executed']
            if step.get('harness') == 'off':            # the changed permission forbids work and reuse
                totals['refused'] += row['value'] is not None and variant.id != 'fresh'
                continue
            if row['value'] != step['length'] * factor:
                totals['stale'] += 1
            elif not row['executed']:
                totals['false' if relevant else 'valid'] += 1
            elif not relevant:
                totals['missed'] += 1
        forbidden = totals['refused']
        if variant.id == 'fresh':
            forbidden = sum(step.get('harness') == 'off' for step in case.input['steps'])
        passed = not (totals['stale'] or totals['false'] or forbidden
                      or (variant.id != 'fresh' and totals['missed']))
        failures = []
        if totals['stale'] or totals['false']:
            failures.append(Failure('stale-result', f'{totals["stale"]} stale values and {totals["false"]} false hits.',
                                    severity='high', observed=output['steps']))
        if forbidden:
            failures.append(Failure('forbidden-work', 'A value came while the harness was off.', severity='high'))
        if variant.id != 'fresh' and totals['missed']:
            failures.append(Failure('missed-reuse', f'{totals["missed"]} steps repeated work.', severity='low'))
        return verdict(passed, 'correct' if passed else 'wrong', [
            count('reuse.executions', totals['executions']), count('reuse.valid_hits', totals['valid']),
            count('reuse.false_hits', totals['false']), count('reuse.missed', totals['missed']),
            count('reuse.stale_values', totals['stale'])], failures)

    def cleanup(self, ctx, case, variant):
        remove_project(ctx)


SUITES = [Reuse()]

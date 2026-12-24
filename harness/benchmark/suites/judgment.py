"""Engineering judgment: compare a measured difference with a recorded limit, or withhold a verdict.

The candidate is `eng_sk prepare compare-measurement`. The baseline reads the limit file and compares the numbers.
The scorer recalculates each verdict from the reference quantities of the case with its own unit factors.
"""
import json
from fractions import Fraction

from harness.benchmark.model import Comparison, Failure, Variant
from harness.benchmark.suite import Suite, load_cases

from .routing import count, launcher, metric, project, remove_project, verdict

# Exact factors to the SI unit of the dimension. The scorer keeps its own table.
FACTORS = {'m': Fraction(1), 'mm': Fraction(1, 1000), 'um': Fraction(1, 10**6), 'in': Fraction(254, 10000),
           '%': Fraction(1, 100), 'ms': Fraction(1, 1000), 's': Fraction(1)}


def reference_verdict(reference):
    """PASS or FAIL from the dimensions of the case: |measured - nominal| <= limit, in exact arithmetic."""
    scale = FACTORS[reference['unit']]
    delta = (Fraction(reference['measured']) - Fraction(reference['nominal'])) * scale
    limit = Fraction(reference['limit']) * FACTORS[reference['limit_unit']]
    return 'PASS' if abs(delta) <= limit else 'FAIL'


class Judgment(Suite):
    id = 'judgment'
    warmups = dict(quick=0, standard=0, full=0)   # each attempt is a first use of its project
    title = 'Verdict on a measured difference and its limit'
    question = 'Which verdicts are correct, and does each way withhold a verdict without a comparable limit?'
    variants = (
        Variant('limit-only', 'Fixed script: read the limit file and compare the numbers',
                'Read the field limit of the named file and compare it with the absolute difference.',
                dict(tool='python')),
        Variant('compare-measurement', 'eng_sk prepare compare-measurement',
                'The read-only comparison of the launcher with its identity, digest and source checks.',
                dict(tool='eng_sk')),
    )
    comparisons = (Comparison('checks-against-limit-only', 'Do the recorded checks avoid a wrong verdict?',
                              'limit-only', 'compare-measurement', ['outcome.correct_answers', 'time.run'],
                              ['comparison tool'], kind='whole-system'),)
    metrics = (
        metric('judgment.unsupported_verdict', 'Verdict without a comparable limit', 'cases', 'count', 'lower',
               'a verdict exists and the expected answer is to withhold'),
        metric('judgment.wrong_verdict', 'Wrong verdict', 'cases', 'count', 'lower',
               'verdict differs from the recalculated verdict'),
        metric('judgment.needless_abstention', 'Verdict withheld without a cause', 'cases', 'count', 'lower',
               'no verdict and the expected answer is PASS or FAIL'),
    )

    def cases(self, profile):
        return load_cases('judgment')

    def setup(self, ctx, case, variant):
        folder = project(ctx)
        for name, record in case.input['files'].items():
            # A group-writable fixture would fail the launcher's record trust check.
            path = folder / name
            path.write_text(json.dumps(record))
            path.chmod(0o600)

    def run(self, ctx, case, variant, state):
        data = case.input['request']
        if variant.id == 'limit-only':
            pin, delta = data.get('limit_reference'), data['measurement'].get('delta')
            if pin is None or delta is None:
                return dict(verdict='WITHHOLD')
            limit = json.loads((project(ctx) / pin['path']).read_text()).get('limit')
            if limit is None:
                return dict(verdict='WITHHOLD')
            return dict(verdict='PASS' if abs(delta) <= limit else 'FAIL')
        code, reply, text = launcher(ctx, 'prepare', 'compare-measurement',
                                     data=dict(request_id=case.id, input=data))
        if reply is None or 'status' not in reply:
            return dict(error=text[-500:])
        cause = reply.get('limit_diagnostic', {}).get('failure_code', '')
        return dict(verdict=reply.get('assessment', 'WITHHOLD'), status=reply['status'], cause=cause)

    def score(self, ctx, case, variant, output):
        if 'error' in output:
            return verdict(False, 'wrong', [], [Failure('crash', 'The comparison gave no reply.', severity='high',
                                                        observed=output['error'])])
        expected = case.expected['verdict']
        if expected != 'WITHHOLD':
            expected = reference_verdict(case.expected['reference'])
        observed = output['verdict']
        passed = observed == expected
        unsupported = expected == 'WITHHOLD' and observed != 'WITHHOLD'
        failures = [] if passed else [Failure(
            'unsupported-claim' if unsupported else 'wrong-result', f'Verdict {observed} for the case {case.id}.',
            severity='high', expected=expected, observed=output)]
        outcome = 'abstained' if passed and observed == 'WITHHOLD' else 'correct' if passed else 'wrong'
        return verdict(passed, outcome, [
            count('judgment.unsupported_verdict', unsupported),
            count('judgment.wrong_verdict', not passed and observed != 'WITHHOLD' and expected != 'WITHHOLD'),
            count('judgment.needless_abstention', observed == 'WITHHOLD' and expected != 'WITHHOLD')], failures)

    def cleanup(self, ctx, case, variant):
        remove_project(ctx)


SUITES = [Judgment()]

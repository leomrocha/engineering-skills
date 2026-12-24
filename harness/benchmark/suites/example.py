"""Example suite: a scan and an index answer the same lookup. Use it as a template for a new suite."""
import json

from harness.benchmark.model import Case, Comparison, Failure, Metric, Observation, Score, Variant
from harness.benchmark.suite import Suite


def records(count, target):
    """Synthetic records. One record holds the target name at the last position."""
    return [dict(name=f'part-{index:06d}', mass_g=index) for index in range(count - 1)] + [dict(name=target, mass_g=42)]


class Example(Suite):
    id = 'example'
    title = 'Lookup of one record'
    question = 'Does an index answer an exact lookup in less time than a scan of the same records?'
    variants = (Variant('scan', 'Scan', 'Read each record until the name matches.', dict(method='scan')),
                Variant('index', 'Index', 'Read one entry of a prepared dictionary.', dict(method='index')))
    comparisons = (Comparison('index-against-scan', question, 'scan', 'index', ['time.run', 'example.records_read'],
                              ['lookup method'], note='Setup holds the build of the index; read time.setup too.'),)
    metrics = (Metric(
        id='example.records_read', title='Records read', question='How many records did the lookup read?',
        unit='records', kind='count', direction='lower', collection_point='counter in the lookup loop',
        estimator='median over repetitions', scope='one lookup', formula='count of records read', numerator='records read',
        denominator='not applicable', resolution='1 record', uncertainty='none: exact count',
        missing_data='null with a reason', known_bias='the target stands at the last position, so a scan reads all'),)

    def cases(self, profile):
        sizes = {'quick': [1000], 'standard': [1000, 100000], 'full': [1000, 100000, 1000000]}[profile]
        return [Case(
            id=f'lookup-{size}', title=f'Lookup in {size} records', purpose='Compare a scan with an index.',
            task='Return the mass of the record with the given name.', input=dict(records=size, name='pump-AX17'),
            expected=dict(mass_g=42), scoring='The mass equals the expected mass exactly.',
            reason='The case shows each part of a suite with a known answer.',
            source=dict(title='Synthetic records of the example suite', license='project license', revision='1'),
            profiles=['quick', 'standard', 'full'], size=dict(records=size), task_group='lookup') for size in sizes]

    def prepare(self, ctx, case):
        (ctx.shared / 'records.json').write_text(json.dumps(records(case.input['records'], case.input['name'])))

    def setup(self, ctx, case, variant):
        rows = json.loads((ctx.shared / 'records.json').read_text())
        return {row['name']: row for row in rows} if variant.id == 'index' else rows

    def run(self, ctx, case, variant, state):
        name, read = case.input['name'], 0
        if variant.id == 'index':
            row, read = state.get(name), 1
        else:
            row = None
            for item in state:
                read += 1
                if item['name'] == name:
                    row = item
                    break
        ctx.observe('example.records_read', read, method='loop counter')
        return dict(mass_g=row['mass_g'] if row else None)

    def score(self, ctx, case, variant, output):
        passed = output == case.expected
        failures = [] if passed else [Failure('wrong-result', 'The lookup returned another mass.', severity='high',
                                              expected=case.expected, observed=output)]
        return Score(passed, 'correct' if passed else 'wrong', failures=failures,
                     observations=[Observation('outcome.correct_answers', int(passed), numerator=int(passed),
                                               denominator=1, method='exact comparison')])


SUITES = [Example()]

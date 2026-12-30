"""Show how a sentence becomes fields, records and checks, with invented software, mechanical and electrical examples.

    uv run --offline --no-sync python -B benchmarks/grammar_reading.py [--source DIRECTORY | --commit COMMIT]

Each call runs `kb/grammar.py` in a fresh process and a disposable project. No model runs. `--source` selects another
source tree. `--commit` takes the files of a commit of this repository, for example 8526389, which has no such command.
Exit code 0 means that every case gives the expected result. GBNF_VALIDATOR adds a comparison with the native recognizer.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GRAMMAR = '''root ::= "The supply voltage of " part " is at most " number " " unit "."
part ::= "the relay" | "the sensor"
number ::= [0-9]+ ("." [0-9]+)?
unit ::= [a-zA-Z]+
'''
SUPPLY = dict(format_version=1, id='supply-voltage', revision=1, components=[dict(path='supply.gbnf')], statement='claim',
              fields=dict(part=dict(rule='part', type='text', values={'the relay': 'relay_voltage', 'the sensor': 'sensor_voltage'}),
                          value=dict(rule='number', type='number'), unit=dict(rule='unit', type='unit')),
              records=[dict(rule='root', record=dict(field='$part', op='le', type='number', value='$value', unit='$unit'))])
JOINED = dict(SUPPLY, id='joined', components=[dict(path='supply.gbnf'), dict(path='other.gbnf')])
MARGIN = 'free_bytes >= 32 KiB and margin >= 0.1 1'
BAR = 'The minimum bar diameter is 8 mm.'


def run(source, project):
    def call(*args, data=None):
        done = subprocess.run([sys.executable, '-B', str(source / 'kb/grammar.py'), *map(str, args)], cwd=project, input=data, capture_output=True)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return done.stderr.decode('utf-8', 'replace').strip()

    def read(language, text):
        return call('read', '--language', language, data=text if isinstance(text, bytes) else text.encode())

    def checks(language, text, **case):
        (project / 'case.json').write_text(json.dumps(case))
        found = call('check', '--language', language, '--case', 'case.json', data=text.encode())['checks']
        return {name: found[name]['result'] for name in found}, found

    def kinds(language, text):
        return [(row['kind'], row['start']) for row in read(language, text)['problems']]

    def records(language, text):
        return [row['record'] for row in read(language, text)['records']]

    place = dict(scope='rig', statement=dict(scope='rig'))
    yield 'Mechanical: the sentence gives a dimension, a value and a unit', lambda: records('minimum-dimension-en@2', BAR), \
        [dict(field='bar_diameter', op='ge', type='number', value=8, unit='mm')]
    yield 'Mechanical: a correct sentence with a smaller measured bar', lambda: checks(
        'minimum-dimension-en@2', BAR, facts=dict(bar_diameter=dict(value=0.6, unit='cm')), **place)[0]['facts'], 'FAIL'
    yield 'Mechanical: a premise of at most 0.5 cm in the same scope', lambda: checks(
        'minimum-dimension-en@2', BAR, premises=[dict(id='P', scope='rig', record=dict(field='bar_diameter', op='le', type='number', value=0.5, unit='cm'))], **place)[0]['premises'], 'CONFLICT'
    yield 'Mechanical: the measurement is missing', lambda: 'The measurement of bar_diameter is missing.' in checks('minimum-dimension-en@2', BAR, **place)[1]['facts']['text'], True
    yield 'Software: a memory margin in KiB against a measurement in B', lambda: checks(
        'resource-check@1', MARGIN, facts=dict(free_bytes=dict(value=40000, unit='B'), margin=dict(value=0.2, unit='1')), **place)[0]['facts'], 'PASS'
    yield 'Software: a wrong value leaves the other record', lambda: [row['missing'] for row in read('resource-check@1', 'load >= 1e999 B and free <= 5 B')['records']], [['number'], []]
    yield 'Software: a range without a common value', lambda: checks('resource-check@1', 'free >= 2 KiB and free <= 1 kB')[0]['expressions'], 'FAIL'
    yield 'Electrical: a language of the project', lambda: records('supply-voltage@1', 'The supply voltage of the relay is at most 24 V.'), \
        [dict(field='relay_voltage', op='le', type='number', value=24, unit='V')]
    yield 'Electrical: a current stands in the place of a voltage', lambda: checks(
        'supply-voltage@1', 'The supply voltage of the sensor is at most 5 mA.', quantities=dict(sensor_voltage='V'))[0]['dimensions'], 'FAIL'
    yield 'Electrical: a second file gives the rule unit another definition', lambda: 'repeated_rule in other.gbnf line 1, rule unit' in str(read('joined@1', 'x')), True
    yield 'English and French give one record', lambda: records('instruction-en@1', 'Check the page.') == records('instruction-fr@1', 'Vérifier la page.') == [dict(action='check', object='page')], True
    yield 'An instruction without an authority', lambda: checks('instruction-en@1', 'Check the page.', **place)[0]['authority'], 'UNKNOWN'
    yield 'The text ends too early', lambda: kinds('instruction-en@1', 'Check the'), [('unexpected_end', 9)]
    yield 'Text follows the sentence', lambda: kinds('instruction-en@1', 'Check the page. Now'), [('trailing_text', 15)]
    yield 'A byte is no UTF-8', lambda: kinds('instruction-en@1', b'Check \xff page.'), [('invalid_encoding', 6)]
    yield 'A new revision reads more units', lambda: call('compare', '--old', 'minimum-dimension-en@1', '--new', 'minimum-dimension-en@2')['counts']['newly_accepted'], 2


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--source', type=Path, default=ROOT)
    source.add_argument('--commit')
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='grammar-reading-') as folder:
        tree, project = options.source.resolve(), Path(folder, 'project')
        if options.commit:
            tree = Path(folder, 'source')
            tree.mkdir()
            data = subprocess.run(['git', 'archive', options.commit, '--', 'kb/*.py', 'kb/controlled-language/*.gbnf', 'kb/controlled-language/*.json', 'harness'],
                                  cwd=ROOT, check=True, capture_output=True).stdout
            subprocess.run(['tar', '-x', '-C', str(tree)], input=data, check=True)
        (project / 'engineering-languages').mkdir(parents=True)
        for name, content in {'supply.gbnf': GRAMMAR, 'other.gbnf': 'unit ::= "kg"\n', 'supply.language.json': json.dumps(SUPPLY),
                              'joined.language.json': json.dumps(JOINED)}.items():
            (project / 'engineering-languages' / name).write_text(content)
        correct = total = 0
        for title, case, expected in run(tree, project):
            total += 1
            try:
                got = case()
            except (TypeError, KeyError) as error:
                got = f'no reply ({type(error).__name__})'
            correct += got == expected
            print(f"{'correct' if got == expected else 'WRONG  '}  {title}: {json.dumps(got, ensure_ascii=False)}")
        print(f'{correct} of {total} cases correct')
    return 0 if correct == total else 1


if __name__ == '__main__':
    raise SystemExit(main())

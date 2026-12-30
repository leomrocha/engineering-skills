"""The grammar reader of kb/grammar.py against the fixtures, the stored checks and, when it is present, the native program."""
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import grammar
import resource_model
from test_instruction_gbnf_native import CASES, GRAMMARS, VALIDATOR
from test_english_imperative_gbnf import expand_finite_grammar

OTHERS = ('units', 'dimensions', 'expressions', 'evidence', 'premises', 'applicability', 'authority', 'facts')
BAR = 'The minimum bar diameter is 8 mm.'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def rules(text):
    found = grammar.compose([('test.gbnf', text, None)])
    return found['rules'], [row for row in found['problems'] if row['stops']]


def quote(text):
    return json.dumps(text, ensure_ascii=False)


def written(check):
    """The text of a stored check in the language resource-check."""
    unit = check.get('unit')
    unit = unit if unit is None or not set(unit) & set(' "(),.:;?!') else quote(unit)
    after, within = f' {unit}' if unit else '', f' in {unit}' if unit else ''
    field, op, kind, value = check['field'], check['op'], check['type'], check.get('value')
    if op in ('eq', 'ge', 'le'):
        value = quote(value) if kind == 'text' else json.dumps(value)
        return f"{field} {dict(eq='=', ge='>=', le='<=')[op]} {value}{after}"
    return {'eq_field': f'{field} = field {value} as {kind}{within}', 'present': f'{field} is present as {kind}{within}',
            'yyyymmdd': f'{field} is a date in the form yyyymmdd',
            'abs_diff_le': f"{field} differs from {value} by at most {check.get('limit_field')}{within}"}[op]


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.place = Path(folder.name).resolve()

    def write(self, name, value):
        path = self.place / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else (value if isinstance(value, str) else json.dumps(value)).encode())
        return path

    def language(self, text, name='trial', revision=1, **more):
        self.write(f'{name}.gbnf', text)
        return self.write(f'{name}.language.json', dict(dict(format_version=1, id=name, revision=revision, components=[dict(path=f'{Path(name).name}.gbnf')]), **more))

    def read(self, path, text, **more):
        return grammar.reading(grammar.load(path), text if isinstance(text, bytes) else text.encode(), **more)

    def packaged(self, name):
        return grammar.usable(grammar.select(name, grammar.definitions()))

    def command(self, *args, data=None, env=None):
        return subprocess.run([sys.executable, '-B', ROOT / 'kb/grammar.py', *map(str, args)], cwd=self.place, input=data, capture_output=True,
                              env=dict({key: value for key, value in os.environ.items() if key != 'GBNF_VALIDATOR'}, **(env or {})))

    def reply(self, *args, **more):
        done = self.command(*args, **more)
        self.assertEqual((done.returncode, done.stderr), (0, b''))
        return json.loads(done.stdout)


class ParserTests(Case):
    def test_the_fixtures_keep_their_verdicts(self):
        for name, groups in CASES.items():
            found, problems = rules((GRAMMARS / name).read_text('utf-8'))
            self.assertEqual(problems, [], name)
            for accepted, texts in groups.items():
                for text in texts:
                    with self.subTest(grammar=name, text=text):
                        self.assertEqual(grammar.parse(found, text)['verdict'], 'accepted' if accepted else 'rejected')

    def test_each_fixture_is_readable_and_composes_to_its_own_text(self):
        names = sorted(path.name for path in GRAMMARS.glob('*.gbnf') if path.name[:3] in ('en-', 'fr-', 'de-'))
        self.assertEqual(len(names), 20)
        for name in names:
            text = (GRAMMARS / name).read_text('utf-8')
            found = grammar.compose([(name, text, None)])
            self.assertEqual((found['problems'], found['text']), ([], text), name)

    def test_forms_of_the_grammar_text(self):
        for text, good, bad in (
                ('root ::= "\\x41\\u00e9\\U0001F600\\n\\t\\"\\\\"', ['Aé\U0001F600\n\t"\\'], ['A']),
                ('root ::= [^a-c\\]]', ['d', 'é', '\n'], ['a', 'c', ']', '']),
                ('root ::= [a-]+', ['a-', '-'], ['b']),
                ('root ::= "a"{2} "b"{1,} "c"{0,2} "d"{1,3}', ['aabd', 'aabbccddd'], ['abd', 'aabcccd', 'aabdddd']),
                ('root ::= ("a" | "b" # note\n  | "c")? "d" |\n  "e"', ['ad', 'd', 'cd', 'e'], ['ab', '']),
                ('# note\n\nroot ::= Name-1 .\r\nName-1 ::= "x"\n', ['xy', 'xx'], ['x']),
                ('root ::= "a" | "ab"', ['a', 'ab'], ['b', 'aab']),
                ('root ::= ""', [''], ['a']),
                ('root ::= ("ab" "c"+){2}', ['abcabccc'], ['abc'])):
            found, problems = rules(text)
            self.assertEqual(problems, [], text)
            for expected, texts in (('accepted', good), ('rejected', bad)):
                for sample in texts:
                    with self.subTest(grammar=text, text=sample):
                        self.assertEqual(grammar.parse(found, sample)['verdict'], expected)
                        if VALIDATOR:
                            self.assertEqual(grammar.recognize(VALIDATOR, text, sample.encode())['verdict'], expected)

    def test_a_wrong_grammar_text_names_its_line(self):
        for text, line, words in (
                ('root ::= "a\n', 2, 'ends inside'), ('root ::= "a"\nx := "b"', 2, "'::='"), ('root ::= ("a"', 1, 'parenthesis'),
                ('root ::= "\\q"', 1, 'unknown escape'), ('root ::= "\\x4"', 1, 'hexadecimal'), ('root ::= * "a"', 1, 'needs an item'),
                ('root ::= "a"{3,1}', 1, 'below its start'), ('root ::= "a"{x}', 1, 'form {m}'), ('root ::= [z-a]', 1, 'before its start'),
                ('root ::= []', 1, 'empty character class'), ('root ::= "a" }', 1, 'no GBNF form'), ('root ::= "\\UFFFFFFFF"', 1, 'no code point'),
                ('ro_ot ::= "a"', 1, "'::='"), ('root ::= "a"\n | "b"', 2, 'rule name')):
            with self.subTest(text):
                row = grammar.read_grammar(text, 'g.gbnf')[1][0]
                self.assertEqual((row['kind'], row['file'], row['line'], row['stops']), ('grammar_syntax', 'g.gbnf', line, True))
                self.assertIn(words, row['reason'])

    def test_a_wrong_line_leaves_the_next_rule_readable(self):
        found, problems = grammar.read_grammar('root ::= x "\\q"\nx ::= "a"\ny ::= ]\nz ::= "b"\n', 'g')
        self.assertEqual(([row.name for row in found], [row['line'] for row in problems]), (['x', 'z'], [1, 3]))

    def test_problems_that_stop_a_grammar(self):
        for text, kind, rule in (
                ('x ::= "a"', 'no_root', 'root'), ('root ::= x', 'undefined_rule', 'x'), ('root ::= root "a" | "b"', 'left_recursion', 'root'),
                ('root ::= x\nx ::= "a"? y\ny ::= (x "b") | "c"', 'left_recursion', 'x'), ('root ::= ("a"?)*', 'left_recursion', 'root'),
                ('root ::= "a"\nroot ::= "b"', 'repeated_rule', 'root'), ('root ::= "a"\nroot ::= "a"', 'repeated_rule', 'root')):
            with self.subTest(text):
                self.assertIn((kind, rule), [(row['kind'], row['rule']) for row in rules(text)[1]])

    def test_the_tree_holds_named_rules_with_byte_ranges(self):
        path = self.language('root ::= part (", " part)*\npart ::= word "é"\nword ::= [a-zé]+\n')
        text = 'xéé, ab\u00e9'
        reply = self.read(path, text)
        self.assertEqual(reply['syntax'], dict(verdict='accepted', proves='the text fits this grammar, and no more'))
        raw, tree = text.encode(), reply['tree']
        self.assertEqual((tree['rule'], tree['start'], tree['end']), ('root', 0, len(raw)))
        self.assertEqual([raw[row['start']:row['end']].decode() for row in tree['children']], ['xéé', 'abé'])
        self.assertEqual([raw[row['children'][0]['start']:row['children'][0]['end']].decode() for row in tree['children']], ['xé', 'ab'])

    def test_two_readings_are_given_and_none_is_selected(self):
        first = dict(fields=dict(name=dict(rule='name', type='text'), code=dict(rule='code', type='text')),
                     records=[dict(rule='name', record=dict(name='$name')), dict(rule='code', record=dict(code='$code'))])
        path = self.language('root ::= "x " (name | code)\nname ::= [a-z]+\ncode ::= [a-z0-9]+\n', **first)
        reply = self.read(path, 'x ab')
        self.assertEqual((reply['syntax']['verdict'], reply['fields'], reply['records']), ('accepted', [], []))
        self.assertEqual([(row['stage'], row['kind']) for row in reply['problems']], [('tree', 'ambiguous')])
        self.assertCountEqual([[row['record'] for row in reading['records']] for reading in reply['readings']], [[dict(name='ab')], [dict(code='ab')]])
        self.assertEqual([row['record'] for row in self.read(path, 'x a1')['records']], [dict(code='a1')])
        checked = grammar.check(reply, {})
        self.assertEqual((checked['checks']['syntax']['result'], checked['checks']['units']['result'], checked['checks']['facts']['result']), ('PASS', 'UNKNOWN', 'UNKNOWN'))

    def test_two_derivations_with_one_tree_are_one_reading(self):
        for text, sample, ambiguous in (('root ::= "a" | "a" | [a-b]', 'a', False), ('root ::= x x\nx ::= "a"*', 'aa', True),
                                        ('root ::= x{1,3}\nx ::= "a"?', '', True), ('root ::= ("a" | "aa") ("a" | "aa")', 'aaa', False),
                                        ('root ::= x y\nx ::= "a" "b"?\ny ::= "b"? "c"', 'abc', True)):
            with self.subTest(text):
                found = grammar.parse(rules(text)[0], sample)
                self.assertEqual((found['verdict'], bool(found['ambiguous']), len(found['trees'])), ('accepted', ambiguous, 1 + ambiguous))

    def test_long_and_deep_texts(self):
        long = 'ab ' * 33333 + 'c'
        self.assertEqual(grammar.parse(rules('root ::= [a-z ]*')[0], long)['verdict'], 'accepted')
        self.assertEqual(grammar.parse(rules('root ::= ' + '(' * 2000 + '"a"' + ')' * 2000)[0], 'a')['verdict'], 'accepted')
        path = self.language('root ::= "(" root? ")"\n')
        reply = self.read(path, '(' * 2000 + ')' * 2000)
        self.assertEqual(grammar.encode(reply).count('"rule": "root"'), 2000)
        self.assertEqual(grammar.parse(rules('root ::= "a"{1000000000}')[0], 'aa')['verdict'], 'rejected')

    def test_the_time_limit_names_the_reached_byte_and_the_next_command(self):
        path = self.language('root ::= item root?\nitem ::= "a"\n')
        reply = self.read(path, 'a' * 20000, seconds=0.2)
        row = reply['problems'][0]
        self.assertEqual((reply['syntax']['verdict'], reply['tree'], row['kind']), ('not_run', None, 'time_limit'))
        self.assertTrue(0 < row['reached'] < 20000)
        self.assertIn('--seconds', row['reason'])
        self.assertEqual({row['result'] for row in grammar.check(reply, {})['checks'].values()}, {'UNDETERMINED'})
        self.assertEqual(self.read(path, 'aaa', seconds=0)['syntax']['verdict'], 'accepted')

    def test_the_json_writer_for_deep_trees_gives_the_same_json(self):
        deep = value = []
        for _ in range(60000):
            deep.append({'a "é"': [1, None, True, 'x\n'], 'b': {}})
            deep.append([])
            deep = deep[-1]
        text = grammar.encode(value)
        self.assertTrue(text.startswith('[{"a \\"é\\"": [1, null, true, "x\\n"], "b": {}}, [{'))
        self.assertTrue(text.endswith(']' * 60001))


class ProblemTests(Case):
    def one(self, name, text):
        reply = grammar.reading(self.packaged(name), text if isinstance(text, bytes) else text.encode())
        self.assertEqual(len(reply['problems']), 1, reply['problems'])
        return reply, reply['problems'][0]

    def test_syntax_problems(self):
        for name, text, kind, start, end, column, reached in (
                ('instruction-en', 'Check the', 'unexpected_end', 9, 9, 10, 9), ('instruction-en', '', 'unexpected_end', 0, 0, 1, 0),
                ('instruction-en', 'Check the page. More', 'trailing_text', 15, 20, 16, 15), ('instruction-en', 'Check the page.\n', 'trailing_text', 15, 16, 16, 15),
                ('instruction-en', 'Checks the page.', 'unexpected_text', 5, 6, 6, 5), ('instruction-fr', 'Vérifier le page.', 'unexpected_text', 13, 14, 13, 13),
                ('instruction-fr', 'Vérifier la page. Vérifier', 'trailing_text', 18, 28, 18, 18)):
            with self.subTest(text):
                reply, row = self.one(name, text)
                self.assertEqual((reply['syntax']['verdict'], reply['tree'], reply['fields'], reply['records']), ('rejected', None, [], []))
                self.assertEqual((row['stage'], row['kind'], row['start'], row['end'], row['line'], row['column'], row['reached']),
                                 ('syntax', kind, start, end, 1, column, reached))
                self.assertEqual(text.encode()[start:end].decode(), row['text'])

    def test_expected_text_is_named(self):
        self.assertEqual(self.one('instruction-en', 'Check the ')[1]['expected'], ['"denominator"', '"page"'])

    def test_a_wrong_byte_is_named(self):
        reply, row = self.one('instruction-fr', 'Vé'.encode() + b'\xff page')
        self.assertEqual((reply['syntax']['verdict'], reply['text']['content'], row['stage'], row['kind'], row['start'], row['end'], row['column']),
                         ('rejected', None, 'encoding', 'invalid_encoding', 3, 4, 3))
        self.assertIn('FF', row['reason'])
        self.assertEqual(self.one('instruction-en', b'Check \xe2\x82')[1]['start'], 6)

    def test_a_wrong_value_leaves_the_other_records(self):
        reply = grammar.reading(self.packaged('resource-check'), 'été = "x"'.encode())
        self.assertEqual(reply['syntax']['verdict'], 'rejected')
        reply, row = self.one('resource-check', 'note = "é" and\nload >= 1e999 kN and depth <= 5 mm'.replace('\n', ' '))
        self.assertEqual((row['stage'], row['kind'], row['field'], row['record'], row['text'], row['start'], row['column']), ('types', 'wrong_type', 'number', 1, '1e999', 24, 24))
        self.assertEqual([row['missing'] for row in reply['records']], [[], ['number'], []])
        self.assertEqual([row['record'].get('value') for row in reply['records']], ['é', None, 5])
        self.assertEqual({row['status'] for row in reply['records']}, {'candidate'})
        for value in ('0.12345678901234567890123', '1e-999999999', '"a\\ud800"'):
            self.assertEqual(self.one('resource-check', f'x = {value}')[1]['kind'], 'wrong_type')

    def test_values_types_and_places(self):
        path = self.language('root ::= line ("\\n" line)*\nline ::= key "=" value\nkey ::= [a-zé]+\nvalue ::= [^\\n]+\n',
                             fields=dict(key=dict(rule='key', type='text', values=dict(é='E', a='A')), value=dict(rule='value', type='number', decimal=',')),
                             records=[dict(rule='line', record=dict(key='$key', value='$value', price='$$5'))])
        reply = self.read(path, 'é=1,5\na=2.5\nb=7\na=x')
        self.assertEqual([(row['kind'], row['field'], row['record'], row['line'], row['column'], row['start']) for row in reply['problems']],
                         [('wrong_type', 'value', 1, 2, 3, 9), ('unknown_value', 'key', 2, 3, 1, 13), ('wrong_type', 'value', 3, 4, 3, 19)])
        self.assertEqual([row['record'] for row in reply['records']],
                         [dict(key='E', value=1.5, price='$5'), dict(key='A', value=None, price='$5'), dict(key=None, value=7, price='$5'), dict(key='A', value=None, price='$5')])
        for kind, good, value, bad in (('integer', '-12', -12, '1.0'), ('boolean', 'true', True, 'True'), ('string', '"a\\n"', 'a\n', 'a'), ('unit', '"kN m"', 'kN m', '"x')):
            path = self.language('root ::= .+', 'one', fields=dict(x=dict(rule='root', type=kind)))
            with self.subTest(kind):
                self.assertEqual(self.read(path, good)['fields'][0]['value'], value)
                self.assertEqual(self.read(path, bad)['problems'][0]['kind'], 'wrong_type')
        self.assertEqual(self.read(self.language('root ::= .+', 'two', fields=dict(x=dict(rule='root', type='integer'))), '9' * 5000)['problems'][0]['kind'], 'wrong_type')

    def test_a_field_with_two_texts_and_an_absent_field(self):
        path = self.language('root ::= (word " ")* number?\nword ::= [a-z]+\nnumber ::= [0-9]+\n',
                             fields=dict(word=dict(rule='word', type='text'), number=dict(rule='number', type='integer', optional=True)),
                             records=[dict(rule='root', record=dict(word='$word', number='$number', all=['$number']))])
        reply = self.read(path, 'a b 5')
        self.assertEqual([row['kind'] for row in reply['problems']], ['several_values'])
        self.assertEqual((reply['records'][0]['record'], reply['records'][0]['missing']), (dict(word=None, number=5, all=[5]), ['word']))
        reply = self.read(path, '')
        self.assertEqual((reply['problems'], reply['records'][0]['record'], reply['records'][0]['missing']), ([], dict(word=None, all=[None]), ['word']))

    def test_names(self):
        path = self.language('root ::= step ("; " step)*\nstep ::= name " = " use\nname ::= [a-z]+\nuse ::= [a-z0-9]+\n',
                             fields=dict(name=dict(rule='name', type='text'), use=dict(rule='use', type='text')),
                             records=[dict(rule='step', record=['$name', '$use'])], names=[dict(declare='name', use=['use'])])
        reply = self.read(path, 'a = b; b = a; a = b')
        self.assertEqual(reply['syntax']['verdict'], 'accepted')
        self.assertEqual([(row['stage'], row['kind'], row['start'], row['record']) for row in reply['problems']],
                         [('names', 'unknown_reference', 4, 0), ('names', 'repeated_name', 14, 2)])
        self.assertEqual([row['record'] for row in reply['records']], [['a', 'b'], ['b', 'a'], ['a', 'b']])

    def test_a_field_belongs_to_the_nearest_record_that_takes_it(self):
        path = self.language('root ::= name " (" part (", " part)* ")"\npart ::= name\nname ::= [a-z]+\n',
                             fields=dict(name=dict(rule='name', type='text')),
                             records=[dict(rule='root', record=dict(whole='$name')), dict(rule='part', record=dict(part='$name'))])
        reply = self.read(path, 'pump (seal, shaft)')
        self.assertEqual([row['record'] for row in reply['records']], [dict(whole='pump'), dict(part='seal'), dict(part='shaft')])
        self.assertEqual([row['record'] for row in reply['fields']], [0, 1, 2])


class StoredRecordTests(Case):
    def stored(self):
        for path in sorted((ROOT / 'kb/engineering/depth').glob('*/resources.jsonl')):
            for number, line in enumerate(path.read_text('utf-8').splitlines(), 1):
                if line.strip():
                    yield path.parent.name, number, json.loads(line)

    def test_each_stored_check_has_an_equal_typed_record(self):
        language, count = self.packaged('resource-check'), 0
        for folder, number, resource in self.stored():
            checks = resource.get('checks')
            if not checks:
                continue
            reply = grammar.reading(language, ' and '.join(map(written, checks)).encode())
            self.assertEqual(([row['record'] for row in reply['records']], reply['problems']), (checks, []), (folder, number))
            count += len(checks)
        self.assertGreaterEqual(count, 2991)

    def test_the_known_evaluation_gives_the_same_outcome(self):
        chosen = {'R-ECSS-SW-MEMORY-MARGIN': dict(total_bytes=(100, 'B'), free_bytes=(40, 'B'), implied_free=(41, 'B'), allowance=(2, 'B'), reported_margin=(0.4, '1')),
                  'R-E10-TRACE-ID-MATCH': dict(specification_id=('S1', None), matrix_id=('S1', None)),
                  'R-ARCH-WBDG-BUDGET': dict(budget_less_estimate=(5, 'USD')), 'R-THERM-EX-AIRSEAL': dict(annual_gas_savings=(24.16, 'million Btu/y'))}
        wrong = {'R-ECSS-SW-MEMORY-MARGIN': ('implied_free', 50), 'R-E10-TRACE-ID-MATCH': ('matrix_id', 'S2'), 'R-ARCH-WBDG-BUDGET': ('budget_less_estimate', -1),
                 'R-THERM-EX-AIRSEAL': ('annual_gas_savings', 99)}
        language, seen, outcomes = self.packaged('resource-check'), set(), set()
        for _, _, resource in self.stored():
            if resource['id'] not in chosen:
                continue
            seen.add(resource['id'])
            reply = grammar.reading(language, ' and '.join(map(written, resource['checks'])).encode())
            facts = {name: dict(value=value, unit=unit) if unit else dict(value=value) for name, (value, unit) in chosen[resource['id']].items()}
            name, value = wrong[resource['id']]
            for case_facts in (facts, dict(facts, **{name: dict(facts[name], value=value)}), {key: fact for key, fact in facts.items() if key != name}, {}):
                got = grammar.check(reply, dict(scope='s', statement=dict(scope='s'), facts=case_facts))['checks']['facts']
                known = resource_model.evaluate(dict(id='x', rev=1, goal='g', scope='s', citation=None, checks=resource['checks']), dict(scope='s', facts=case_facts))
                self.assertEqual((got['result'], got['evaluation']['comparisons']), (known['outcome'], known['comparisons']), resource['id'])
                outcomes.add(got['result'])
                for field in known['missing_facts']:
                    self.assertIn(f'The measurement of {field} is missing.', got['text'])
        self.assertEqual((seen, outcomes), (set(chosen), {'PASS', 'FAIL', 'UNKNOWN'}))

    def test_rule_filters(self):
        found, language = [], self.packaged('rule-filter')

        def collect(value):
            for key, part in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
                found.extend(part if key == 'filters' else ())
                collect(part)
        collect(json.loads((ROOT / 'benchmarks/cases/reasoning/cases.json').read_text()))
        self.assertGreaterEqual(len(found), 7)
        for row in [*found, ['?a', '<>', '?b'], ['?t', '<=', '80 degC'], ['?d', '>', '-5 delta degC'], ['?s', '=', 'a "b"']]:
            text = f"{row[0]} {row[1]} {quote(row[2]) if row[2] == 'a \"b\"' else row[2]}"
            self.assertEqual([part['record'] for part in grammar.reading(language, text.encode())['records']], [row])

    def test_two_languages_give_one_record(self):
        for english, french, record in (('Check the page.', 'Vérifier la page.', dict(action='check', object='page')),
                                        ('Read the denominator.', 'Lire le dénominateur.', dict(action='read', object='denominator'))):
            for name, text in (('instruction-en', english), ('instruction-fr', french)):
                reply = grammar.reading(self.packaged(name), text.encode())
                self.assertEqual(([row['record'] for row in reply['records']], reply['statement']), ([record], 'instruction'))
        self.assertEqual(grammar.reading(self.packaged('instruction-fr'), b'Check the page.')['syntax']['verdict'], 'rejected')


class DefinitionTests(Case):
    def test_the_packaged_languages_pass_their_own_cases(self):
        known = grammar.definitions()
        self.assertEqual(known['unreadable'], [])
        self.assertLessEqual({'instruction-en@1', 'instruction-fr@1', 'minimum-dimension-en@1', 'minimum-dimension-en@2', 'resource-check@1', 'rule-filter@1',
                              'evidence-review-en@1'}, set(known['languages']))
        for name, rows in known['languages'].items():
            reply = grammar.test(rows[0], VALIDATOR)
            self.assertEqual((len(rows), reply['passed'], reply['grammar']['usable']), (1, reply['total'], True), name)
            self.assertGreater(reply['total'], 0)
            self.assertEqual(reply['native']['state'], 'agrees' if VALIDATOR else 'did_not_run')

    def test_composition_gives_the_sentences_of_the_known_fixture(self):
        language = self.packaged('evidence-review-en')
        texts = expand_finite_grammar(GRAMMARS / 'en-evidence-review-procedure.gbnf')
        self.assertCountEqual(self.sentences(language), texts)
        for text in texts:
            self.assertEqual(grammar.reading(language, text.encode())['problems'], [])
        self.assertEqual(grammar.reading(language, texts[0].split('. ')[0].encode() + b'.')['syntax']['verdict'], 'rejected')

    def sentences(self, language):
        return expand_finite_grammar(self.write('composed.gbnf', language.grammar))

    def test_joined_components(self):
        self.write('unit.gbnf', 'unit ::= "mm" | "\\x63m"  # note\n')
        self.write('same.gbnf', 'other ::= unit\nunit ::=   "mm"\t| "cm"\n')
        self.write('wrong.gbnf', '\nunit ::= "kg"\n')
        parts = [dict(path='trial.gbnf'), dict(path='unit.gbnf')]
        path = self.language('root ::= [0-9]+ " " unit\n', components=[*parts, dict(path='same.gbnf')])
        language = grammar.load(path)
        self.assertEqual((language.shared, [row['kind'] for row in language.stopping()]), ([dict(rule='unit', files=['unit.gbnf', 'same.gbnf'])], []))
        self.assertEqual(self.read(path, '5 cm')['syntax']['verdict'], 'accepted')
        path = self.language('root ::= [0-9]+ " " unit\n', components=[*parts, dict(path='wrong.gbnf')])
        row, = grammar.load(path).stopping()
        self.assertEqual((row['kind'], row['file'], row['line'], row['rule']), ('repeated_rule', 'wrong.gbnf', 2, 'unit'))
        self.assertIn('unit.gbnf line 1', row['reason'])
        with self.assertRaisesRegex(grammar.Refusal, 'repeated_rule in wrong.gbnf line 2, rule unit: unit.gbnf line 1'):
            grammar.usable(grammar.load(path))
        path = self.language('root ::= size-unit " " size\nsize ::= "x"\n', components=[dict(path='trial.gbnf'), dict(path='wrong.gbnf', **{'as': 'size'})])
        self.assertEqual(self.read(path, 'kg x')['syntax']['verdict'], 'accepted')

    def test_problems_of_the_files_and_recovery(self):
        path = self.language('root ::= x\n', files={'trial.gbnf': '0' * 64})
        other = self.language('root ::= "b"\n', 'other')
        row = grammar.load(path).stopping()[0]
        self.assertEqual((row['kind'], row['stated'], row['present']), ('changed_file', '0' * 64, digest(b'root ::= x\n')))
        reply = self.reply('test', '--language', 'trial', '--definition', path)
        self.assertEqual((reply['grammar']['usable'], [row['kind'] for row in reply['grammar']['problems']]), (False, ['changed_file', 'undefined_rule']))
        done = self.command('read', '--language', 'trial@1', '--definition', path, '--text', 'a')
        self.assertEqual((done.returncode, done.stdout, done.stderr.count(b'\n')), (2, b'', 1))
        for words in (b'changed_file in trial.gbnf', b'undefined_rule in trial.gbnf line 1, rule x'):
            self.assertIn(words, done.stderr)
        self.assertEqual(self.reply('read', '--language', 'other@1', '--definition', path, '--definition', other, '--text', 'b')['syntax']['verdict'], 'accepted')
        path = self.language('root ::= x\nx ::= "a"\nold ::= "o"\n')
        reply = self.reply('read', '--language', 'trial@1', '--definition', path, '--text', 'a')
        self.assertEqual(reply['syntax']['verdict'], 'accepted')
        self.assertEqual([(row['kind'], row['stops']) for row in grammar.load(path).problems], [('no_digest', False), ('unused_rule', False)])
        (self.place / 'trial.gbnf').unlink()
        self.assertEqual([row['kind'] for row in grammar.load(path).stopping()], ['absent_file'])
        path = self.language('root ::= "a"\n', fields=dict(x=dict(rule='absent', type='text')))
        self.assertEqual([(row['kind'], row['rule']) for row in grammar.load(path).stopping()], [('undefined_rule', 'absent')])

    def test_a_wrong_definition_is_named_and_the_others_stay(self):
        base = dict(format_version=1, id='bad', revision=1, components=[dict(path='trial.gbnf')])
        good = self.language('root ::= "a"\n')
        for change, words in ((dict(format_version=2), 'format_version 2 is unsupported'), (dict(format_version=True), 'unsupported'), (dict(id='Bad Name'), 'id needs'),
                              (dict(revision=0), 'revision'), (dict(components=[]), 'components'), (dict(components=[dict(path='../x.gbnf')]), 'leaves the folder'),
                              (dict(components=[dict(path='/etc/hosts')]), 'leaves the folder'), (dict(layer='shell'), 'layer'), (dict(statement='order'), 'statement'),
                              (dict(fields=dict(x=dict(rule='root', type='code'))), 'type needs'), (dict(records=[dict(rule='root', record='$x')]), 'unknown field x'),
                              (dict(cases=[dict(text='a')]), 'cases[0]')):
            path = self.write('bad.language.json', dict(base, **change))
            with self.subTest(words):
                known = grammar.definitions([path, good])
                self.assertEqual(([row['path'] for row in known['unreadable']], 'trial@1' in known['languages']), ([str(path)], True))
                self.assertIn(words, known['unreadable'][0]['reason'])
        for raw, words in ((b'{"id": 1, "id": 2}', 'duplicate'), (b'\xff', 'UTF-8'), (b'[' * 100000, 'nested'), (b'[]', 'no object')):
            with self.assertRaisesRegex(ValueError, words):
                grammar.load(self.write('bad.language.json', raw))
        (self.place / 'inner').mkdir()
        (self.place / 'inner/link.gbnf').symlink_to(self.place / 'trial.gbnf')
        with self.assertRaisesRegex(ValueError, 'leaves the folder'):
            grammar.load(self.write('inner/bad.language.json', dict(base, components=[dict(path='link.gbnf')])))

    def test_a_definition_adds_no_command(self):
        path = self.language('root ::= "a"\n', run='rm', fields=dict(x=dict(rule='root', type='text', shell='ls')), records=[dict(rule='root', record='$x', exec='os')])
        language = grammar.load(path)
        self.assertEqual(language.unknown_fields, ['run', 'fields.x.shell', 'records[0].exec'])
        self.assertEqual([row['record'] for row in self.read(path, 'a')['records']], ['a'])

    def test_revisions_and_conflicts(self):
        self.language('root ::= "a"\n', 'engineering-languages/one', id='trial')
        self.language('root ::= "a"\n', 'engineering-languages/two', id='trial', revision=2)
        reply = self.reply('languages')
        rows = {f"{row['id']}@{row['revision']}": row for row in reply['languages']}
        self.assertEqual((rows['trial@1']['absent'], reply['unreadable'], reply['conflicts']), (['layer', 'tag', 'files', 'cases'], [], []))
        done = self.command('read', '--language', 'trial', '--text', 'a')
        self.assertEqual(done.returncode, 2)
        self.assertIn(b'trial@1, trial@2', done.stderr)
        self.assertIn(b'known: trial@1, trial@2', self.command('read', '--language', 'trial@3', '--text', 'a').stderr)
        other = self.language('root ::= "b"\n', 'other', id='trial')
        self.assertEqual([row['language'] for row in self.reply('languages', '--definition', other)['conflicts']], ['trial@1'])
        done = self.command('read', '--language', 'trial@1', '--text', 'a', '--definition', other)
        self.assertEqual(done.returncode, 2)
        self.assertTrue(b'one.language.json' in done.stderr and b'other.language.json' in done.stderr, done.stderr)
        self.assertEqual(self.reply('read', '--language', 'trial@2', '--text', 'a', '--definition', other)['syntax']['verdict'], 'accepted')
        copy = self.write('copy/one.language.json', (self.place / 'engineering-languages/one.language.json').read_bytes())
        self.write('copy/one.gbnf', 'root ::= "a"\n')
        self.assertEqual(self.reply('languages', '--definition', copy)['conflicts'], [])

    def test_comparison_of_two_revisions(self):
        reply = self.reply('compare', '--old', 'minimum-dimension-en@1', '--new', 'minimum-dimension-en@2')
        self.assertEqual(reply['counts'], dict(same=4, newly_accepted=2, newly_rejected=0, records_changed=0))
        texts = self.write('texts.json', [BAR, 'The minimum bar diameter is 8 cm.', 'x'])
        reply = self.reply('compare', '--old', 'minimum-dimension-en@2', '--new', 'minimum-dimension-en@1', '--texts', texts)
        self.assertEqual([row['change'] for row in reply['rows']], ['same', 'newly_rejected', 'same'])
        fields = dict(x=dict(rule='root', type='text'))
        old = self.language('root ::= "a"\n', 'old', fields=fields, records=[dict(rule='root', record=dict(a='$x', b=1))])
        new = self.language('root ::= "a"\n', 'new', fields=fields, records=[dict(rule='root', record=dict(a='$x', b=True))])
        reply = grammar.compare(grammar.load(old), grammar.load(new), ['a'])
        self.assertEqual((reply['counts']['records_changed'], reply['total']), (1, 1))

    def test_a_failed_case_is_shown(self):
        path = self.language('root ::= "a"\n', cases=[dict(text='a', accepted=True), dict(text='b', accepted=True), dict(text='a', accepted=True, records=[1])])
        reply = self.reply('test', '--language', 'trial', '--definition', path)
        self.assertEqual(([row['state'] for row in reply['cases']], reply['passed'], reply['total']), (['PASS', 'FAIL', 'FAIL'], 1, 3))


class CheckTests(Case):
    def setUp(self):
        super().setUp()
        self.note = self.write('note.txt', 'Résumé\nThe bar diameter is at least 8 mm.\n')
        self.case = dict(
            scope='footing', as_of='2018-05-01', facts=dict(bar_diameter=dict(value=1, unit='cm')), quantities=dict(bar_diameter='inch'),
            statement=dict(id='S1', scope='footing', valid_from='2015-01-01', valid_until='2020-01-01'),
            evidence=[dict(id='E1', path='note.txt', sha256=digest(self.note.read_bytes()), quote='at least 8 mm', start=29)],
            premises=[dict(id='P1', scope='footing', record=self.bound('le', 2, 'cm'))])

    @staticmethod
    def bound(op, value, unit, **more):
        return dict(dict(field='bar_diameter', op=op, type='number', value=value, unit=unit), **more)

    def checked(self, text=BAR, language='minimum-dimension-en@2', **change):
        case = {key: value for key, value in dict(self.case, **change).items() if value is not None}
        language = grammar.load(language) if isinstance(language, Path) else self.packaged(language)
        return grammar.check(grammar.reading(language, text.encode()), case, self.place)

    def result(self, name, *args, **change):
        row = self.checked(*args, **change)['checks'][name]
        return row['result'], row

    def test_a_complete_case(self):
        reply = self.checked()
        self.assertEqual({name: row['result'] for name, row in reply['checks'].items()},
                         dict(dict.fromkeys(('syntax', *OTHERS), 'PASS'), authority='NOT_APPLICABLE'))
        self.assertEqual((reply['open'], reply['checks']['applicability']['validity'][0]['validity']), ([], 'VALID'))

    def test_a_valid_sentence_can_be_false_inapplicable_or_unauthorized(self):
        false = self.checked(facts=dict(bar_diameter=dict(value=6, unit='mm')))
        self.assertEqual((false['syntax']['verdict'], false['checks']['facts']['result'], false['open']), ('accepted', 'FAIL', ['facts']))
        apart = self.checked(scope='wall')
        self.assertEqual((apart['checks']['applicability']['result'], apart['checks']['facts']['result']), ('NOT_APPLICABLE', 'NOT_APPLICABLE'))
        row = self.checked('Check the page.', 'instruction-en', authority=[dict(id='A1', kind='instruction', scope='wall')])['checks']['authority']
        self.assertEqual(row['result'], 'FAIL')
        self.assertIn('A1 (instruction, wall)', row['text'])

    def test_an_empty_case_names_each_missing_item(self):
        reply = grammar.check(grammar.reading(self.packaged('minimum-dimension-en@2'), BAR.encode()), {})
        self.assertEqual(reply['open'], ['dimensions', 'evidence', 'premises', 'applicability', 'facts'])
        for name in reply['open']:
            row = reply['checks'][name]
            self.assertEqual((row['result'], row['information']), ('UNKNOWN', 'INCOMPLETE'))
            # A person reads the missing item and its consequence in prose.
            self.assertRegex(row['text'], r'missing\..*gives? no result\.')
            self.assertNotRegex(row['text'], 'UNKNOWN|report')
        self.assertIn('The measurement of bar_diameter is missing. The comparison with 8 mm gives no result.', reply['checks']['facts']['text'])

    def test_a_rejected_text_runs_no_other_check(self):
        for text in ('The minimum bar diameter is 8.', 'x'):
            reply = self.checked(text)
            self.assertEqual({name: row['result'] for name, row in reply['checks'].items()}, dict(dict.fromkeys(OTHERS, 'UNDETERMINED'), syntax='FAIL'))

    def test_units_and_dimensions(self):
        other = 'The minimum bar diameter is 8 {}.'
        self.assertEqual(self.result('units', other.format('widget'))[0], 'UNKNOWN')
        self.assertIn('widget', self.result('units', other.format('widget'))[1]['text'])
        self.assertEqual(self.result('units', 'x = 4', 'resource-check')[0], 'UNKNOWN')
        self.assertEqual(self.result('units', 'x = "4"', 'resource-check')[0], 'NOT_APPLICABLE')
        self.assertEqual(self.result('dimensions', other.format('kg'))[0], 'FAIL')
        self.assertEqual(self.result('dimensions', other.format('widget'))[0], 'UNKNOWN')
        self.assertEqual(self.result('dimensions', other.format('widget'), quantities=dict(bar_diameter='widget'))[0], 'PASS')
        self.assertEqual(self.result('dimensions', quantities=dict(other='mm'))[0], 'UNKNOWN')
        self.assertEqual(self.result('dimensions', 'Check the page.', 'instruction-en')[0], 'NOT_APPLICABLE')
        rise = 'a differs from b by at most c in degC'
        self.assertEqual(self.result('dimensions', rise, 'resource-check', quantities=dict(a='K', b='degF', c='delta K'))[0], 'PASS')

    def test_expressions(self):
        for text, expected in (('x >= 25 mm and x <= 2 cm', 'FAIL'), ('x >= 20 mm and x <= 2 cm', 'PASS'), ('x = 1 and x = 2', 'FAIL'), ('x = "a" and x = "b"', 'FAIL'),
                               ('x >= 1 kg and x <= 2 mm', 'UNKNOWN'), ('x >= 1 mm and x <= 2', 'UNKNOWN'), ('x = " "', 'FAIL'), ('x >= 1e999 mm', 'UNKNOWN'),
                               ('a differs from b by at most c in mm', 'PASS')):
            with self.subTest(text):
                self.assertEqual(self.result('expressions', text, 'resource-check')[0], expected)
        self.assertEqual(self.result('expressions', 'a differs from b by at most c in mm', 'resource-check', facts=dict(c=dict(value=-1, unit='mm')))[0], 'FAIL')
        for text, expected in (('?t > 80 and ?t <= 80', 'FAIL'), ('?t >= 80 and ?t <= 80', 'PASS'), ('?t = 5 and ?t <> 5', 'FAIL'), ('?t < ?u', 'PASS'),
                               ('?t > 300 K and ?t < 20 degC', 'FAIL'), ('?t > 1e999999999 mm', 'UNKNOWN')):
            with self.subTest(text):
                self.assertEqual(self.result('expressions', text, 'rule-filter')[0], expected)
        path = self.language('root ::= [a-z]+', fields=dict(x=dict(rule='root', type='text')), records=[dict(rule='root', record=dict(field='x', op='ge', type='text', value='$x'))])
        reply = self.checked('warm', path, facts=dict(x=dict(value='cold')))
        self.assertEqual((reply['checks']['expressions']['result'], reply['checks']['facts']['result']), ('FAIL', 'UNKNOWN'))

    def test_evidence(self):
        good = self.case['evidence'][0]
        for change, expected, words in ((dict(sha256='0' * 64), 'FAIL', digest(self.note.read_bytes())), (dict(quote='at least 9 mm'), 'FAIL', 'at least 9 mm'),
                                        (dict(start=28), 'FAIL', 'byte 29'), (dict(start=None), 'PASS', 'byte 29'), (dict(path='absent.txt'), 'UNKNOWN', 'absent.txt'),
                                        (dict(path=None), 'UNKNOWN', 'path'), (dict(sha256=None), 'UNKNOWN', 'digest'), (dict(quote=None), 'PASS', 'quotation'),
                                        (dict(start='x'), 'UNKNOWN', 'no byte offset')):
            with self.subTest(change):
                result, row = self.result('evidence', evidence=[{key: value for key, value in dict(good, **change).items() if value is not None}])
                self.assertEqual(result, expected)
                self.assertIn(words, row['text'])
        result, row = self.result('evidence', evidence=[good, dict(good, id='E2', sha256='0' * 64)])
        self.assertEqual((result, [part['result'] for part in row['records']]), ('FAIL', ['PASS', 'FAIL']))
        self.assertEqual(self.result('evidence', evidence=[])[0], 'UNKNOWN')

    def test_premises(self):
        def premise(name, *args, scope='footing', **more):
            return dict(id=name, scope=scope, record=self.bound(*args, **more))
        result, row = self.result('premises', 'The minimum bar diameter is 25 mm.')
        self.assertEqual((result, row['records'][0]['between']), ('CONFLICT', ['record 0', 'P1']))
        self.assertTrue(all(words in row['text'] for words in ('at least 25 mm', 'P1', 'at most 2 cm')), row['text'])
        result, row = self.result('premises', premises=[premise('P2', 'le', 1, 'mm', scope='wall')])
        self.assertEqual((result, [part['id'] for part in row['not_compared']]), ('NOT_APPLICABLE', ['P2']))
        self.assertEqual(self.result('premises', premises=[premise('P3', 'le', 1, 'kg')])[0], 'UNKNOWN')
        self.assertEqual(self.result('premises', premises=[premise('P4', 'ge', 10, 'mm'), premise('P5', 'le', 9, 'mm')])[1]['records'][-1]['between'], ['P4', 'P5'])
        self.assertEqual(self.result('premises', premises=[])[0], 'NOT_APPLICABLE')
        self.assertEqual(self.result('premises', premises=None)[0], 'UNKNOWN')
        self.assertEqual(self.result('premises', statement=dict(id='S1'))[0], 'UNKNOWN')
        self.assertEqual(self.result('premises', premises=['x', premise('P6', 'le', 1, 'mm')])[0], 'CONFLICT')

    def test_applicability_and_dates(self):
        for asked, word in (('2023-01-01', 'EXPIRED'), ('2012-01-01', 'NOT_YET_VALID'), (None, 'NO_DATE_IN_QUESTION')):
            result, row = self.result('applicability', as_of=asked)
            self.assertEqual((result, row['validity'][0]['validity']), ('PASS', word))
        result, row = self.result('applicability', as_of='spring')
        self.assertEqual((result, row['information']), ('PASS', 'INCOMPLETE'))
        self.assertEqual(self.result('applicability', scope=None)[0], 'UNKNOWN')

    def test_authority(self):
        def result(*rows, kind=None, language='instruction-en', text='Check the page.', scope='footing'):
            statement = {key: value for key, value in dict(id='S', scope=scope, kind=kind).items() if value}
            return self.result('authority', text, language, statement=statement, authority=list(rows))
        good = dict(id='A1', kind='instruction', scope='footing')
        self.assertEqual(result(good)[0], 'PASS')
        self.assertEqual(result(dict(good, kind='decision'))[0], 'FAIL')
        self.assertEqual(result()[0], 'UNKNOWN')
        self.assertEqual(result(dict(id='A2', kind='instruction'))[0], 'UNKNOWN')
        self.assertEqual(result(good, scope=None)[0], 'UNKNOWN')
        self.assertEqual(result(good, kind='claim')[0], 'CONFLICT')
        old, row = result(dict(good, valid_until='2016-01-01'))
        self.assertEqual((old, row['validity'][0]['validity']), ('PASS', 'EXPIRED'))
        self.assertIn('EXPIRED', row['text'])
        self.assertEqual(result(language='resource-check', text='x = 1')[0], 'UNKNOWN')
        for kind, expected in (('observation', 'NOT_APPLICABLE'), ('inference', 'NOT_APPLICABLE'), ('decision', 'FAIL'), ('order', 'UNKNOWN')):
            self.assertEqual(result(good, kind=kind, language='resource-check', text='x = 1')[0], expected)

    def test_a_wrong_key_of_the_case_leaves_the_other_checks(self):
        reply = self.checked(facts=[1], authorty=[])
        self.assertEqual(reply['case'], dict(unusable=[dict(field='facts', reason='this key needs an object')], unknown_fields=['authorty']))
        self.assertEqual((reply['checks']['facts']['result'], reply['checks']['evidence']['result']), ('UNKNOWN', 'PASS'))

    def test_facts_that_disagree(self):
        self.assertEqual(self.result('facts', facts=dict(bar_diameter=[dict(value=6, unit='mm'), dict(value=9, unit='mm')]))[0], 'CONFLICT')
        result, row = self.result('facts', facts=dict(bar_diameter=dict(value=6, unit='kg')))
        self.assertEqual(result, 'UNKNOWN')
        self.assertIn('kg', row['text'])
        self.assertEqual(self.result('facts', 'Check the page.', 'instruction-en')[0], 'UNKNOWN')
        self.assertEqual(self.result('facts', statement=dict(id='S'))[0], 'UNKNOWN')


class CommandTests(Case):
    def test_a_project_language_in_a_fresh_process(self):
        path = self.language('root ::= "torque " number " N.m"\nnumber ::= [0-9]+\n', 'shared/torque', id='torque',
                             fields=dict(value=dict(rule='number', type='integer')), records=[dict(rule='root', record=dict(value='$value'))])
        self.write('sentence.txt', 'torque 40 N.m')
        before = sorted(self.place.rglob('*'))
        for more, data in ((('--text', 'torque 40 N.m'), None), (('--file', 'sentence.txt'), None), ((), b'torque 40 N.m')):
            reply = self.reply('read', '--language', 'torque@1', '--definition', path, *more, data=data)
            self.assertEqual(([row['record'] for row in reply['records']], reply['native']['state']), ([dict(value=40)], 'did_not_run'))
        self.assertIn('--native', reply['native']['reason'])
        self.assertEqual(reply['language']['grammar_sha256'], digest(self.reply('compose', '--language', 'torque', '--definition', path)['grammar'].encode()))
        self.write('case.json', {})
        self.assertEqual(self.reply('check', '--language', 'torque', '--definition', path, '--text', 'torque x', '--case', 'case.json')['checks']['syntax']['result'], 'FAIL')
        self.assertEqual(sorted(self.place.rglob('*')), sorted([*before, self.place / 'case.json']))

    def test_a_refusal_is_one_line(self):
        self.write('case.json', b'{"scope": 1, "scope": 2}')
        self.write('texts.json', [1])
        for args in ((), ('read',), ('parse',), ('read', '--language', 'none@1', '--text', 'a'), ('read', '--language', 'instruction-en', '--text', 'a', '--file', 'b'),
                     ('read', '--language', 'instruction-en', '--file', 'absent'), ('read', '--language', 'instruction-en', '--text', 'a', '--seconds', 'nan'),
                     ('check', '--language', 'instruction-en', '--text', 'a', '--case', 'case.json'),
                     ('compare', '--old', 'instruction-en', '--new', 'instruction-fr', '--texts', 'texts.json')):
            with self.subTest(args):
                done = self.command(*args)
                self.assertEqual((done.returncode, done.stdout, done.stderr.count(b'\n')), (2, b'', 1), done.stderr)

    def test_a_native_program_without_a_verdict(self):
        for body, words in (('echo Hello', 'gave no verdict'), ('echo broken >&2; exit 3', 'broken'), ('sleep 30', 'gave no verdict in 1 s')):
            program = self.write('native.sh', f'#!/bin/sh\n{body}\n')
            program.chmod(0o755)
            reply = self.reply('read', '--language', 'instruction-en', '--text', 'Check the page.', '--native', program, '--seconds', '1')
            self.assertEqual((reply['native']['state'], reply['native']['verdict'], reply['syntax']['verdict']), ('did_not_run', None, 'accepted'))
            self.assertIn(words, reply['native']['reason'])
        reply = self.reply('read', '--language', 'instruction-en', '--text', 'Check the page.', env=dict(GBNF_VALIDATOR='/absent/program'))
        self.assertEqual((reply['native']['state'], '/absent/program' in reply['native']['reason']), ('did_not_run', True))

    def test_a_native_program_that_disagrees(self):
        for first, said, state, byte in (('valid', '', 'differs', None), ('invalid', "Error: Unexpected character 'x' at position 1", 'differs', 1),
                                         ('invalid', "Error: Unexpected character 'x' at position 2", 'agrees', 3)):
            program = self.write('native.sh', f'#!/bin/sh\necho "Input string is {first} according to the grammar."\necho "{said}"\n')
            program.chmod(0o755)
            reply = self.reply('read', '--language', 'instruction-fr', '--text', 'Véx', '--native', program)
            self.assertEqual((reply['native']['state'], reply['native']['byte']), (state, byte))


@unittest.skipUnless(VALIDATOR, 'GBNF_VALIDATOR names no native recognizer')
class NativeTests(Case):
    def agree(self, language, text):
        reply = grammar.reading(language, text if isinstance(text, bytes) else text.encode(), VALIDATOR)
        self.assertEqual(reply['native']['state'], 'agrees', (language.name, text, reply['native'], reply['problems']))
        return reply['syntax']['verdict']

    def test_verdict_and_position_for_the_fixture_cases(self):
        for name, groups in CASES.items():
            language = grammar.load(self.language((GRAMMARS / name).read_text('utf-8')))
            for texts in groups.values():
                for text in texts:
                    self.agree(language, text)

    def test_changed_copies_of_correct_texts(self):
        draw, counts = random.Random(9), dict(accepted=0, rejected=0)
        for name in sorted(grammar.definitions()['languages']):
            language = self.packaged(name)
            texts = [case['text'] for case in language.cases if case['accepted']]
            for text in texts:
                self.assertEqual(self.agree(language, text), 'accepted')
                for _ in range(6):
                    at, char = draw.randrange(len(text)), draw.choice(text + 'é"\n5')
                    changed = draw.choice((text[:at] + text[at + 1:], text[:at] + char + text[at:], text[:at] + char + text[at + 1:]))
                    counts[self.agree(language, changed)] += 1
        self.assertGreater(min(counts.values()), 0)

    def test_a_wrong_byte_differs(self):
        reply = self.read(self.language('root ::= . "b"\n'), b'\xffb', native=VALIDATOR)
        self.assertEqual((reply['syntax']['verdict'], reply['native']['state'], reply['native']['verdict']), ('rejected', 'differs', 'accepted'))
        self.assertIn('wrong byte', reply['native']['reason'])


if __name__ == '__main__':
    unittest.main()

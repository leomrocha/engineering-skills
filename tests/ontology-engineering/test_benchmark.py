"""Example benchmark profile of the ontology KB: kb/ontology-engineering/example.json. Agent calls go to a stub."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
PROFILE = ROOT / 'kb' / 'ontology-engineering' / 'example.json'
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import benchmark  # noqa: E402

# The generic module has the file name of this one, so it is loaded by its path under another name.
_spec = importlib.util.spec_from_file_location('generic_test_benchmark', ROOT / 'tests' / 'test_benchmark.py')
_generic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_generic)
AS_OF = _generic.AS_OF
P3 = _generic.P3
Base = _generic.Base
question = _generic.question
write_docling = _generic.write_docling


class ExampleProfileTests(Base):
    def example(self):
        params = dict(source_dir=str(self.dir), maps_index=str(self.dir / 'maps' / '_index.json'),
                      extract_out=str(self.dir / 'out_extract'))
        return benchmark.load_profile(PROFILE, params, db=str(self.db), as_of=AS_OF)

    def test_locators_take_their_folder_from_the_parameters(self):
        write_docling(self.dir / 'out_extract', 'S', 'S.pdf', 'one')
        (self.dir / 'S.html').write_text('one\n')
        record = question(1)
        record['locators'] = [dict(file='{extract_out}/docling/S.json', line=2), dict(file='{source_dir}/S.html', line=1)]
        params = self.example()['params']
        self.assertTrue(benchmark.validate_question(record, params))
        record['locators'][0]['line'] = 4
        self.assertFalse(benchmark.validate_question(record, params))
        record['locators'][0]['line'] = 2
        self.assertFalse(benchmark.validate_question(record, {}))
        self.assertFalse(benchmark.validate_question(record, dict(params, extract_out=str(self.dir / 'absent'))))

    def test_expect_file_locators_name_a_parameter(self):
        expect = json.loads(
            (ROOT / 'tests' / 'ontology-engineering' / 'ontology_creation_competency_expect.json').read_text())
        files = {loc['file'] for q in expect for loc in q['locators']}
        self.assertTrue(files)
        for name in files:
            self.assertTrue(name.startswith(('{extract_out}/', '{source_dir}/')), name)

    def test_a_named_question_file_without_valid_question_stops_the_run(self):
        profile = self.example()
        with self.assertRaisesRegex(ValueError, '0 valid'):
            benchmark.run(profile, self.dir / 'out')
        qfile = self.dir / 'bad.json'
        bad = question(1)
        bad['locators'] = [dict(file='absent.txt', line=1)]
        qfile.write_text(json.dumps([bad]))
        profile['questions'] = dict(file=str(qfile))
        with self.assertRaisesRegex(ValueError, '0 valid'):
            benchmark.run(profile, self.dir / 'out')

    def test_profile_names_questions_and_variants(self):
        profile = self.example()
        self.assertEqual(profile['questions']['known'],
                         ['tests/ontology-engineering/ontology_creation_competency_expect.json'])
        self.assertTrue(profile['variants'])

    def test_profile_file_holds_no_local_path(self):
        text = (PROFILE).read_text()
        self.assertNotIn('_local/', text)
        self.assertNotIn('tmp/', text)

    def test_missing_parameter_raises(self):
        with self.assertRaises(ValueError):
            benchmark.load_profile(PROFILE, {})

    def test_run_requires_db_and_out_on_the_command_line(self):
        for argv in (['run', '--out', str(self.dir)], ['run', '--db', str(self.db)]):
            with self.assertRaises(SystemExit):
                benchmark.main(argv)

    def test_each_measure_runs_on_each_variant_and_m11_reports_the_actual_calls(self):
        qfile = self.dir / 'q.json'
        qfile.write_text(json.dumps([question(1)]))
        (self.dir / 'g.html').write_text('<html><body><h2 id="g">Node</h2><p>A node under test in the graph. '
                                         'A part of a node.</p></body></html>')
        (self.dir / 'maps').mkdir()
        (self.dir / 'maps' / '_index.json').write_text(json.dumps({'G': dict(file='g.html', format=None, heading=None)}))
        (self.dir / 'maps' / 'G.json').write_text(json.dumps({'g': P3}))
        calls, packets = [], {}

        def stub(role, packet):
            calls.append(role)
            packets[role] = packet
            result = dict(answer=dict(answers={'Q-01': 'yes'}), builder=dict(db=str(self.db)),
                          sample_checker=dict(verdicts={'mN': True})).get(role, {})
            return dict(result=result, usage=dict(input_tokens=1, output_tokens=1), model='stub')
        benchmark.ADAPTER = stub
        profile = self.example()
        profile['questions'] = dict(file=str(qfile))
        profile['gold'] = [str(self.dir / 'gold.ttl')]
        for variant in profile['variants']:
            variant['gold'] = profile['gold']
        measures = benchmark.run(profile, self.dir / 'out')['measures']
        self.assertNotIn('seeded_checker', calls)
        main = {k for k in measures if k in ('M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7')}
        self.assertTrue({'M1', 'M5', 'M6', 'M7'} <= main)
        for name, variant in measures['M9']['variants'].items():
            self.assertEqual(main, set(variant), name)
        expected = {role: calls.count(role) for role in set(calls)}
        self.assertEqual(measures['M11']['calls_by_role'], expected)
        self.assertEqual(measures['M11']['value'], len(calls))
        self.assertNotIn('planned', measures['M11'])
        for key, entry in measures.items():
            self.assertEqual(entry['code'], key)
            self.assertEqual(entry['name'], benchmark.MEASURES[key][0])
            self.assertTrue(entry['title'] and entry['description'])
        self.assertEqual(measures['M10']['model'], 'code')

    def test_tracked_benchmark_files_hold_no_local_path(self):
        files = [ROOT / 'kb' / 'benchmark.py', benchmark.CATALOGUE, benchmark.DEFECTS_FIXTURE,
                 ROOT / 'tests' / 'ontology-engineering' / 'ontology_creation_competency_expect.json',
                 PROFILE, *sorted(benchmark.BENCH_DIR.glob('*.json'))]
        for path in files:
            text = path.read_text()
            for local in ('_local/', 'tmp/'):
                self.assertNotIn(local, text, f'{path.name} holds {local}')


if __name__ == '__main__':
    unittest.main()

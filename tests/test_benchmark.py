"""Benchmark code kb/benchmark.py: runs without a model. Agent calls go to a stub."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import benchmark  # noqa: E402
import ontology  # noqa: E402
import owl2rl  # noqa: E402
import relational  # noqa: E402

AS_OF = '2026-12-07'
P3 = 'psg:TEST-OD101-S3'
NS = 'http://example.org/onto#'
GOLD = f"""@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<{NS}Node> a owl:Class ; rdfs:comment "A node under test in the graph." .
<{NS}Part> a owl:Class ; rdfs:subClassOf <{NS}Node> ; rdfs:comment "A part of a node." .
<{NS}Missing> a owl:Class .
"""


def make_db(path):
    seed = owl2rl.source_seed()
    seed['evidence'].append(dict(
        id='TEST-OD101-S3', issuer='Stanford', title='Ontology Development 101', revision='2001', type='method guide',
        url='https://protege.stanford.edu/publications/ontology_development/ontology101.pdf',
        scope='ontology development', limits='test fixture paraphrase', status='active', acquisition='local reading',
        statement_kind='recommendation', locator='Section 3', claim='An iterative process builds an ontology.'))
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys=ON')
    relational.build(db, seed)
    ontology.migrate(db)
    ontology.load_owl2rl(db)
    ontology.use_as_of(db, AS_OF)
    with db:
        db.execute("INSERT OR IGNORE INTO kb_domain VALUES ('general','General',NULL,NULL)")
        ontology.load(db, dict(
            entities=[dict(entity_id='ex:Node', iri=NS + 'Node', kind='class'),
                      dict(entity_id='ex:Part', iri=NS + 'Part', kind='class')],
            meanings=[dict(meaning_id='mN', entity_id='ex:Node', domain_id='general', authority='domain_passage',
                           definition='A node under test in the graph.', passage_id=P3),
                      dict(meaning_id='mP', entity_id='ex:Part', domain_id='general', authority='domain_passage',
                           definition='A part of a node.', passage_id=P3)],
            forms=[dict(meaning_id='mN', written_form='node', language='en', form_type='canonical'),
                   dict(meaning_id='mP', written_form='part', language='en', form_type='canonical')],
            facts=[dict(triple=['ex:Part', 'rdfs:subClassOf', 'ex:Node'], object_kind='entity', passage_id=P3)]))
    db.close()


def write_docling(out, source_id, file_name, text):
    """Write OUT/docling/SOURCE_ID.json (a title and one paragraph) and OUT/manifest.json that lists it for
    file_name. The normalized text holds 2 lines: the title and the paragraph."""
    from docling_core.types.doc import DoclingDocument
    document = DoclingDocument(name=source_id)
    document.add_title('Title')
    document.add_text(label='text', text=text)
    (out / 'docling').mkdir(parents=True, exist_ok=True)
    document.save_as_json(out / 'docling' / f'{source_id}.json')
    (out / 'manifest.json').write_text(json.dumps(dict(files=[dict(
        id=source_id, file=file_name, docling=f'docling/{source_id}.json')])))


def question(n, state_id=None):
    return dict(id=state_id or f'Q-{n:02d}', question=f'Question {n}?', level='L1', answer_kind='yes_no',
                answer='yes', locators=[dict(file='kb/benchmark.py', line=1)])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / 'kb.sqlite3'
        make_db(self.db)
        (self.dir / 'gold.ttl').write_text(GOLD)
        self.saved = benchmark.ADAPTER

    def tearDown(self):
        benchmark.ADAPTER = self.saved
        self.tmp.cleanup()

    def profile(self, **change):
        base = dict(name='t', db=str(self.db), as_of=AS_OF, agents=False, seed='s')
        base.update(change)
        return benchmark.load_profile(None, **base)

    def run_it(self, **change):
        return benchmark.run(self.profile(**change), self.dir / 'out')


class RunTests(Base):
    def test_run_without_gold_and_agents(self):
        result = self.run_it()
        measures = result['measures']
        self.assertEqual(sorted(measures), sorted({'M1', 'M3', 'M10'} | ({'M4'} if benchmark.CATALOGUE.is_file() else set())))
        self.assertEqual(measures['M10']['value'], 1.0)
        self.assertEqual(measures['M3']['denominator'], measures['M3']['terms']['total'] + measures['M3']['passages']['total'])
        for entry in measures.values():
            for key in ('value', 'numerator', 'denominator', 'population', 'seed', 'model', 'digest'):
                self.assertIn(key, entry)
        run_dir = self.dir / 'out' / 't' / result['run']
        self.assertEqual(json.loads((run_dir / 'result.json').read_text())['measures'].keys(), measures.keys())
        history = (self.dir / 'out' / 't' / 'history.jsonl').read_text().splitlines()
        self.assertEqual(len(history), 1)
        self.assertEqual(json.loads(history[0])['run'], result['run'])

    def test_run_with_gold(self):
        measures = self.run_it(gold=[str(self.dir / 'gold.ttl')])['measures']
        gold = measures['M5']
        self.assertEqual(gold['components']['terms']['gold'], 3)
        self.assertEqual(gold['components']['terms']['recall'], round(2 / 3, 4))
        self.assertEqual(gold['components']['terms']['precision'], 1.0)
        self.assertEqual(gold['components']['subclass_pairs']['f1'], 1.0)
        self.assertEqual(gold['components']['definitions']['matched'], 2)
        self.assertNotIn('M6', measures)

    def test_measures_without_inputs_have_no_entry(self):
        result = benchmark.run(benchmark.load_profile(None, name='empty', agents=False), self.dir / 'out')
        self.assertEqual(sorted(result['measures']), ['M10'])
        text = (self.dir / 'out' / 'empty' / result['run'] / 'result.json').read_text()
        self.assertNotIn('null', text)

    def test_agent_measures_use_the_stub_and_the_cost_entry_counts_calls(self):
        questions = [question(1), question(2)]
        qfile = self.dir / 'q.json'
        qfile.write_text(json.dumps(questions))
        calls = []

        def stub(role, packet):
            calls.append(role)
            self.assertIn('kb_turtle', packet)
            return dict(result=dict(answers={'Q-01': 'Yes', 'Q-02': 'no'}), usage=dict(input_tokens=5, output_tokens=2),
                        model='stub')
        benchmark.ADAPTER = stub
        profile = self.profile(agents=True)
        profile['questions'] = dict(file=str(qfile))
        measures = benchmark.run(profile, self.dir / 'out')['measures']
        self.assertEqual(calls, ['answer'])
        self.assertEqual(measures['M6']['numerator'], 1)
        self.assertEqual(measures['M6']['model'], ['stub'])
        self.assertEqual(measures['M11']['value'], 1)
        self.assertEqual(measures['M11']['input_tokens'], 5)

    def test_the_controls_of_the_fixture_load_and_give_no_gate_defect(self):
        fixture = json.loads(benchmark.DEFECTS_FIXTURE.read_text())
        db = benchmark._defect_db(AS_OF)
        before = {k: v['count'] for k, v in ontology.structure(db).items() if isinstance(v, dict) and 'count' in v}
        before_closure = {k: v['count'] for k, v in ontology.closure(db).items() if isinstance(v, dict) and 'count' in v}
        with db:
            for record in fixture['controls']:
                ontology.load(db, record['load'])
        names = [e['entity_id'] for r in fixture['controls'] for e in r['load'].get('entities', [])]
        self.assertTrue(names)
        for check, counts in ((ontology.structure, before), (ontology.closure, before_closure)):
            result = check(db)
            for key in ('property_axiom_on_non_property', 'shared_reason_text'):
                if key in counts:
                    self.assertEqual(result[key]['count'], counts[key], key)
        db.close()

    def test_m10_makes_no_agent_call(self):
        calls = []
        benchmark.ADAPTER = lambda role, packet: calls.append(role) or dict(result={}, model='stub')
        entry = benchmark.run(self.profile(agents=True), self.dir / 'out')['measures']['M10']
        self.assertEqual(calls, [])
        self.assertEqual(entry['model'], 'code')
        self.assertEqual(entry['value'], 1.0)
        self.assertNotIn('code_value', entry)

    def test_tracked_benchmark_files_hold_no_local_path(self):
        files = [ROOT / 'kb' / 'benchmark.py', benchmark.CATALOGUE, benchmark.DEFECTS_FIXTURE,
                 ROOT / 'tests' / 'ontology_creation_competency_expect.json', *sorted(benchmark.BENCH_DIR.glob('*.json'))]
        for path in files:
            text = path.read_text()
            for local in ('_local/', 'tmp/'):
                self.assertNotIn(local, text, f'{path.name} holds {local}')

    def test_target_text_reads_the_docling_file_of_the_extract_folder(self):
        target = self.dir / 'a.html'
        target.write_text('<html><body><h1>T</h1><p>from the source</p></body></html>')
        out = self.dir / 'out_extract'
        write_docling(out, 'A', 'a.html', 'from the DoclingDocument')
        self.assertIn('from the source', benchmark.target_text(target))
        self.assertIn('from the DoclingDocument', benchmark.target_text(target, str(out)))
        self.assertNotIn('from the source', benchmark.target_text(target, str(out)))

    def test_version_file_matches_the_measure_code(self):
        stored = json.loads(benchmark.VERSION_FILE.read_text())
        self.assertEqual(stored['measures'], benchmark.measure_digests())


class ExampleProfileTests(Base):
    def example(self):
        params = dict(source_dir=str(self.dir), maps_index=str(self.dir / 'maps' / '_index.json'),
                      extract_out=str(self.dir / 'out_extract'))
        return benchmark.load_profile(benchmark.BENCH_DIR / 'example.json', params, db=str(self.db), as_of=AS_OF)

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
        expect = json.loads((ROOT / 'tests' / 'ontology_creation_competency_expect.json').read_text())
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
        self.assertEqual(profile['questions']['known'], ['tests/ontology_creation_competency_expect.json'])
        self.assertTrue(profile['variants'])

    def test_profile_file_holds_no_local_path(self):
        text = (benchmark.BENCH_DIR / 'example.json').read_text()
        self.assertNotIn('_local/', text)
        self.assertNotIn('tmp/', text)

    def test_missing_parameter_raises(self):
        with self.assertRaises(ValueError):
            benchmark.load_profile(benchmark.BENCH_DIR / 'example.json', {})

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


class DrawTests(unittest.TestCase):
    def bank(self):
        return [question(n) for n in range(1, 41)]

    def test_draw_is_deterministic_and_has_20_questions(self):
        first = benchmark.draw_questions(self.bank(), 20, 'example', {})
        again = benchmark.draw_questions(list(reversed(self.bank())), 20, 'example', {})
        self.assertEqual(len(first), 20)
        self.assertEqual([q['id'] for q in first], [q['id'] for q in again])
        other = benchmark.draw_questions(self.bank(), 20, 'other', {})
        self.assertNotEqual([q['id'] for q in first], [q['id'] for q in other])

    def test_draw_skips_known_and_retired_questions(self):
        states = {f'Q-{n:02d}': 'known' for n in range(1, 11)} | {f'Q-{n:02d}': 'retired' for n in range(11, 21)}
        drawn = benchmark.draw_questions(self.bank(), 20, 'example', states)
        self.assertEqual(len(drawn), 20)
        self.assertTrue(all(int(q['id'][2:]) > 20 for q in drawn))
        self.assertEqual(len(benchmark.draw_questions(self.bank()[:5], 20, 'example', {})), 5)

    def test_upper_bound_of_the_defect_share(self):
        self.assertAlmostEqual(benchmark.clopper_pearson_upper(0, 30), 1 - 0.05 ** (1 / 30), places=3)
        self.assertEqual(benchmark.clopper_pearson_upper(30, 30), 1.0)


if __name__ == '__main__':
    unittest.main()

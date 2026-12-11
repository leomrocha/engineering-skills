"""Benchmark code kb/benchmark.py: runs without a model. Agent calls go to a stub."""
import json
from pathlib import Path
import shutil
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
        db.execute("INSERT OR IGNORE INTO kb_domain(domain_id,label,parent_domain_id,subject_id) VALUES ('general','General',NULL,NULL)")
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


class RolePromptTests(unittest.TestCase):
    def test_each_role_of_an_agent_call_has_a_prompt_file(self):
        import re
        source = (ROOT / 'kb' / 'benchmark.py').read_text(encoding='utf-8')
        called = set(re.findall(r"\.call\('([a-z_]+)'", source))
        self.assertTrue(called)
        self.assertLessEqual(called, set(benchmark.ROLES))
        for role in benchmark.ROLES:
            self.assertTrue(benchmark.ROLE_PROMPTS[role].is_file(), benchmark.ROLE_PROMPTS[role])


class DroppedQuestionTests(unittest.TestCase):
    """A question that fails a check stays out of the run, and the run names its ID and its failed check."""

    def test_dropped_questions_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            qfile = Path(d) / 'q.json'
            bad_line, bad_kind = question(2), question(3)
            bad_line['locators'] = [dict(file='kb/benchmark.py', line=10 ** 6)]
            bad_kind['answer_kind'] = 'other'
            qfile.write_text(json.dumps([question(1), bad_line, bad_kind]))
            log = benchmark.RunLog(Path(d) / 'run' / 'agent_log.jsonl')
            profile = dict(questions=dict(file=str(qfile)), params={})
            questions, description = benchmark.build_question_set(profile, [], log, False)
            self.assertEqual([q['id'] for q in questions], ['Q-01'])
            self.assertEqual(description, f'user file {qfile}; 1 of 3 valid; dropped: '
                             f'Q-02 (locator line {10 ** 6} outside kb/benchmark.py), Q-03 (question format)')
            marks = json.loads((Path(d) / 'run' / 'dropped_questions.json').read_text())
            self.assertEqual([(m['read'], [x['id'] for x in m['dropped']]) for m in marks], [(3, ['Q-02', 'Q-03'])])
            self.assertEqual(log.lines(), [])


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



class CompareTests(unittest.TestCase):
    """Command compare BEFORE AFTER: the generalization check of kb/IMPROVEMENT-LOOP.md on fixture run folders."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write_run(self, side, run, values, tests=None):
        run_dir = self.dir / side / 'p' / run
        run_dir.mkdir(parents=True)
        (run_dir / 'result.json').write_text(json.dumps(dict(run=run, measures={
            code: dict(code=code, value=value) for code, value in values.items()})))
        if tests is not None:
            (self.dir / side / 'tests.json').write_text(json.dumps(tests))

    def call(self):
        import contextlib
        import io
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = benchmark.main(['compare', str(self.dir / 'before'), str(self.dir / 'after')])
        return code, json.loads(output.getvalue())

    def test_one_measure_in_its_bad_direction_fails_the_check(self):
        before = dict(M1=4, M2=0.5, M3=0.5, M4=2, M5=0.4, M10=1.0)
        self.write_run('before', '20261201T000000', before)
        self.write_run('after', '20261202T000000', dict(before, M1=3, M3=0.4, M10=0.5))
        code, result = self.call()
        self.assertEqual(code, 1)
        self.assertEqual((result['passed'], result['worse']), (False, ['M3']))
        rows = {entry['code']: (entry['before'], entry['after'], entry['move']) for entry in result['measures']}
        self.assertEqual(rows, dict(M1=(4, 3, 'better'), M2=(0.5, 0.5, 'same'), M3=(0.5, 0.4, 'worse'),
                                    M4=(2, 2, 'same'), M5=(0.4, 0.4, 'same'), M10=(1.0, 0.5, 'not checked')))
        self.assertEqual([entry['move'] for entry in result['tests']], ['unavailable', 'unavailable'])

    def test_each_bad_direction_and_the_test_counts(self):
        for code, after in (('M1', 5), ('M2', 0.4), ('M4', 3), ('M5', 0.3)):
            with self.subTest(code=code):
                shutil.rmtree(self.dir / 'before', ignore_errors=True)
                shutil.rmtree(self.dir / 'after', ignore_errors=True)
                before = dict(M1=4, M2=0.5, M4=2, M5=0.4)
                self.write_run('before', 'r1', before)
                self.write_run('after', 'r2', dict(before, **{code: after}))
                self.assertEqual(benchmark.compare(self.dir / 'before', self.dir / 'after')['worse'], [code])
        shutil.rmtree(self.dir / 'before')
        shutil.rmtree(self.dir / 'after')
        self.write_run('before', 'r1', dict(M1=4), tests=dict(ran=10, failures=0, errors=1))
        self.write_run('after', 'r2', dict(M1=4), tests=dict(ran=10, failures=1, errors=0))
        result = benchmark.compare(self.dir / 'before', self.dir / 'after')
        self.assertEqual((result['passed'], result['worse']), (False, ['tests.failures']))
        self.assertEqual({entry['code']: entry['move'] for entry in result['tests']},
                         {'tests.failures': 'worse', 'tests.errors': 'better'})

    def test_absent_measure_is_unavailable_and_the_last_run_of_a_folder_counts(self):
        self.write_run('before', '20261201T000000', dict(M1=4, M2=0.5))
        self.write_run('after', '20261201T000000', dict(M1=9))
        self.write_run('after', '20261202T000000', dict(M1=4))
        code, result = self.call()
        self.assertEqual(code, benchmark.COMPARE_NO_RESULT)
        self.assertEqual((result['passed'], result['worse'], result['unavailable']),
                         (None, [], ['M2', 'M3', 'M4', 'M5']))
        self.assertTrue(result['after'].endswith('20261202T000000/result.json'))
        moves = {entry['code']: entry['move'] for entry in result['measures']}
        self.assertEqual(moves, dict(M1='same', M2='unavailable', M3='unavailable', M4='unavailable',
                                     M5='unavailable'))

    def test_worse_move_fails_and_each_measure_of_the_check_passes(self):
        self.write_run('before', 'r1', dict(M1=4))
        self.write_run('after', 'r2', dict(M1=5))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']),
                         (1, False, ['M1'], ['M2', 'M3', 'M4', 'M5']))
        shutil.rmtree(self.dir / 'before')
        shutil.rmtree(self.dir / 'after')
        values = dict(M1=4, M2=0.5, M3=0.5, M4=2, M5=0.4)
        self.write_run('before', 'r1', values)
        self.write_run('after', 'r2', values)
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']), (0, True, [], []))

    def test_folder_without_result_file_is_an_error(self):
        self.write_run('before', 'r1', dict(M1=4))
        (self.dir / 'after').mkdir()
        with self.assertRaises(ValueError):
            benchmark.compare(self.dir / 'before', self.dir / 'after')


if __name__ == '__main__':
    unittest.main()

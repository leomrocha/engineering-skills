"""Benchmark code kb/benchmark.py: runs without a model. Agent calls go to a stub."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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

    def stale_run(self):
        result = self.run_it()
        folder = self.dir / 'out' / 't' / result['run']
        self.assertFalse((folder / 'snapshot').exists())
        self.assertEqual(result['source_revision']['as_of'], AS_OF)
        result['measures']['M1']['digest'] = 'stale'
        (folder / 'result.json').write_text(json.dumps(result))
        return folder

    def test_pinned_input_and_moved_original(self):
        folder = self.stale_run()
        archive = self.db.rename(self.dir / 'historical.sqlite3')
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            benchmark.rescore(folder)
        self.assertEqual(benchmark.rescore(folder, archive), dict(rescored=['M1']))
        self.assertEqual(benchmark.rescore(folder, archive), dict(rescored=[]))

    def test_legacy_rescore_reads_retained_original(self):
        folder = self.stale_run()
        saved = folder / 'result.json'
        result = json.loads(saved.read_text())
        result.pop('source_revision')
        saved.write_text(json.dumps(result))
        (folder / 'snapshot').mkdir()
        historical = self.db.rename(folder / 'snapshot' / 'main-old.sqlite3')
        self.assertEqual(benchmark.rescore(folder), dict(rescored=['M1']))
        self.assertTrue(historical.is_file())

    def test_read_only_wal_consistency_and_changed_revision(self):
        writer = sqlite3.connect(self.db)
        self.addCleanup(writer.close)
        self.assertEqual(writer.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
        writer.execute('CREATE TABLE control(value TEXT)')
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.commit()
        original = benchmark.score_subject
        def score(subject, ctx):
            db = subject.dbs[0]
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("INSERT INTO control VALUES ('forbidden')")
            writer.execute("INSERT INTO control VALUES ('new revision')")
            writer.commit()
            self.assertEqual(db.execute('SELECT * FROM control').fetchall(), [])
            return original(subject, ctx)
        with mock.patch.object(benchmark, 'score_subject', side_effect=score):
            folder = self.stale_run()
        saved = (folder / 'result.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'source or schema changed'):
            benchmark.rescore(folder)
        self.assertEqual((folder / 'result.json').read_bytes(), saved)
        self.assertEqual(writer.execute("SELECT * FROM control").fetchall(), [('new revision',)])

    def test_schema_change_leaves_score_intact(self):
        folder = self.stale_run()
        writer = sqlite3.connect(self.db)
        self.addCleanup(writer.close)
        writer.execute('CREATE VIEW fresh AS SELECT 1')
        writer.commit()
        with self.assertRaisesRegex(ValueError, 'source or schema changed'):
            benchmark.rescore(folder)
        self.assertEqual(json.loads((folder / 'result.json').read_text())['measures']['M1']['digest'], 'stale')

    def test_failed_reader_releases_input(self):
        for target in ('export', 'score'):
            handles = []
            def fail(arg, *args):
                handles.append(arg if target == 'export' else arg.dbs[0])
                raise InterruptedError()
            obj, method = (ontology, 'export_turtle') if target == 'export' else (benchmark, 'score_subject')
            with mock.patch.object(obj, method, side_effect=fail), self.assertRaises(InterruptedError):
                self.run_it()
            with self.assertRaises(sqlite3.ProgrammingError):
                handles[-1].execute('SELECT 1')
        self.assertFalse(list(self.dir.rglob('snapshot/*.sqlite3')))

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
        self.assertEqual([entry['move'] for entry in result['tests']], [benchmark.NOT_MEASURED] * 2)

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

    def compare_tests(self, before, after):
        for side, tests in (('before', before), ('after', after)):
            shutil.rmtree(self.dir / side, ignore_errors=True)
            self.write_run(side, 'r1', dict(M1=4), tests=tests)
        return self.call()

    def test_tests_of_one_side_give_no_result(self):
        counts = dict(ran=1, failures=0, errors=0)
        code, result = self.compare_tests(counts, None)
        self.assertEqual((code, result['passed'], result['unavailable']),
                         (benchmark.COMPARE_NO_RESULT, None, ['tests.failures', 'tests.errors']))

    def test_test_identifiers(self):
        def record(**outcomes):
            values = list(outcomes.values())
            return dict(ran=len(values), failures=values.count('failure'), errors=values.count('error'),
                        outcomes={name.replace('__', '.'): value for name, value in outcomes.items()})
        code, result = self.compare_tests(record(m__a='passed', m__b='failure'), record(m__a='failure', m__b='passed'))
        self.assertEqual((code, result['worse']), (1, ['tests.newly_failed']))
        changes = result['test_changes']
        self.assertEqual((changes['newly_failed'], changes['newly_passed'], changes['identifiers']),
                         ([dict(test='m.a', before='passed', after='failure')],
                          [dict(test='m.b', before='failure', after='passed')], 'compared'))
        before = record(m__a='passed', m__b='passed')
        code, result = self.compare_tests(before, record(m__a='passed'))
        self.assertEqual((code, result['unavailable']), (benchmark.COMPARE_NO_RESULT, ['tests.no_longer_passed']))
        self.assertEqual((result['test_changes']['no_longer_passed'], result['test_changes']['ran']),
                         ([dict(test='m.b', before='passed', after='did not run')], dict(before=2, after=1)))
        imports = dict(ran=1, failures=0, errors=1, outcomes={'unittest.loader._FailedTest.m': 'error'})
        self.assertEqual([entry['test'] for entry in self.compare_tests(before, imports)[1]['test_changes'][
            'newly_failed']], ['unittest.loader._FailedTest.m'])
        self.assertEqual(self.compare_tests(record(m__a='failure'), record(m__a='failure'))[0], 0)
        old = {key: value for key, value in before.items() if key != 'outcomes'}
        code, result = self.compare_tests(old, before)
        self.assertEqual((code, result['test_changes']['identifiers']), (0, 'not recorded'))

    def test_absent_measure_is_unavailable_and_the_last_run_of_a_folder_counts(self):
        self.write_run('before', '20261201T000000', dict(M1=4, M2=0.5))
        self.write_run('after', '20261201T000000', dict(M1=9))
        self.write_run('after', '20261202T000000', dict(M1=4))
        code, result = self.call()
        self.assertEqual(code, benchmark.COMPARE_NO_RESULT)
        self.assertEqual((result['passed'], result['worse'], result['unavailable']), (None, [], ['M2']))
        self.assertTrue(result['after'].endswith('20261202T000000/result.json'))
        moves = {entry['code']: entry['move'] for entry in result['measures']}
        self.assertEqual(moves, dict(M1='same', M2='unavailable', M3=benchmark.NOT_MEASURED,
                                     M4=benchmark.NOT_MEASURED, M5=benchmark.NOT_MEASURED))

    def test_measure_without_entry_in_both_folders_blocks_no_result(self):
        self.write_run('before', 'r1', dict(M1=2, M3=0.0, M10=1.0))
        self.write_run('after', 'r2', dict(M1=2, M3=0.1, M10=1.0))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']), (0, True, [], []))
        moves = {entry['code']: entry['move'] for entry in result['measures']}
        self.assertEqual(moves, dict(M1='same', M2=benchmark.NOT_MEASURED, M3='better', M4=benchmark.NOT_MEASURED,
                                     M5=benchmark.NOT_MEASURED, M10='not checked'))
        shutil.rmtree(self.dir / 'before')
        shutil.rmtree(self.dir / 'after')
        self.write_run('before', 'r1', dict(M10=1.0))
        self.write_run('after', 'r2', dict(M10=1.0))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['unavailable']), (benchmark.COMPARE_NO_RESULT, None, []))

    def test_worse_move_fails_and_each_measure_of_the_check_passes(self):
        self.write_run('before', 'r1', dict(M1=4))
        self.write_run('after', 'r2', dict(M1=5))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']), (1, False, ['M1'], []))
        shutil.rmtree(self.dir / 'before')
        shutil.rmtree(self.dir / 'after')
        values = dict(M1=4, M2=0.5, M3=0.5, M4=2, M5=0.4)
        self.write_run('before', 'r1', values)
        self.write_run('after', 'r2', values)
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']), (0, True, [], []))

    def test_measure_without_value_on_both_sides_blocks_nothing(self):
        self.write_run('before', 'r1', dict(M1=None, M2=0.5, M5=None))
        self.write_run('after', 'r2', dict(M1=None, M2=0.6, M5='none'))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']), (0, True, [], []))
        moves = {entry['code']: entry['move'] for entry in result['measures']}
        self.assertEqual(moves, dict(M1=benchmark.ABSENT, M2='better', M3=benchmark.NOT_MEASURED,
                                     M4=benchmark.NOT_MEASURED, M5=benchmark.ABSENT))

    def test_value_on_one_side_only_gives_passed_null(self):
        self.write_run('before', 'r1', dict(M1=4, M2=0.5))
        self.write_run('after', 'r2', dict(M1=None, M2=0.5))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['worse'], result['unavailable']),
                         (benchmark.COMPARE_NO_RESULT, None, [], ['M1']))
        shutil.rmtree(self.dir / 'after')
        self.write_run('after', 'r2', dict(M2=0.5))
        code, result = self.call()
        self.assertEqual((code, result['passed'], result['unavailable']), (benchmark.COMPARE_NO_RESULT, None, ['M1']))

    def test_tolerance_turns_a_small_bad_move_into_same(self):
        import contextlib
        import io
        self.write_run('before', 'r1', dict(M1=100, M2=0.5))
        self.write_run('after', 'r2', dict(M1=105, M2=0.48))
        self.assertEqual((benchmark.compare(self.dir / 'before', self.dir / 'after')['worse']), ['M1', 'M2'])
        result = benchmark.compare(self.dir / 'before', self.dir / 'after', 0.05)
        self.assertEqual((result['passed'], result['worse'], result['tolerance']), (True, [], 0.05))
        self.assertEqual({entry['code']: entry['move'] for entry in result['measures'] if entry['code'] in ('M1', 'M2')},
                         dict(M1='same', M2='same'))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = benchmark.main(['compare', '--tolerance', '0.045', str(self.dir / 'before'), str(self.dir / 'after')])
        self.assertEqual((code, json.loads(output.getvalue())['worse']), (1, ['M1']))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            benchmark.main(['compare', '--tolerance', '1.5', str(self.dir / 'before'), str(self.dir / 'after')])

    def test_folder_without_result_file_is_an_error(self):
        self.write_run('before', 'r1', dict(M1=4))
        (self.dir / 'after').mkdir()
        with self.assertRaises(ValueError):
            benchmark.compare(self.dir / 'before', self.dir / 'after')


class BuildTargetsTests(unittest.TestCase):
    """Command run with targets and a database file that does not exist: the code steps of kb/build.py build the
    database from the targets, then the run measures it (generalization check of kb/IMPROVEMENT-LOOP.md)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.target = self.dir / 'sources' / 'probe.md'
        self.target.parent.mkdir()
        self.target.write_text('# Pump\n\nA pump is a machine that moves a fluid.\n\n## Valve\n\n'
                               'A valve is a device that controls the flow of a fluid.\n', encoding='utf-8')

    def run_side(self, side):
        out = self.dir / side
        profile = benchmark.load_profile(None, name='g', targets=[str(self.target)], db=str(out / 'kb.sqlite3'),
                                         agents=False, seed='s')
        return benchmark.run(profile, out)

    def test_run_builds_the_database_from_the_targets(self):
        result = self.run_side('after')
        out = self.dir / 'after'
        self.assertTrue((out / 'kb.sqlite3').is_file())
        entries = [json.loads(line) for line in (out / 'sources.jsonl').read_text(encoding='utf-8').splitlines()]
        self.assertEqual([(entry['id'], entry['path']) for entry in entries], [('probe', str(self.target.resolve()))])
        build = result['build']
        self.assertEqual((build['db'], build['out'], build['next_step']), (str(out / 'kb.sqlite3'),
                                                                           str(out / 'build'), 'terms'))
        self.assertIn('load', build['finished'])
        # Step language-check gets a result that is not sure for each target and runs no agent (mode log).
        self.assertIn('language-check', build['finished'])
        state = json.loads((out / 'build' / 'build-state.json').read_text(encoding='utf-8'))
        self.assertEqual(state['records']['language-check']['undetermined'], ['probe'])
        self.assertIn('M1', result['measures'])
        self.assertGreater(result['measures']['M3']['passages']['total'], 0)
        profile = json.loads((out / 'g' / result['run'] / 'profile.json').read_text())
        self.assertEqual(profile['maps'], benchmark.build_maps(out))

    def test_two_runs_on_the_same_targets_give_a_result(self):
        self.run_side('before')
        self.run_side('after')
        result = benchmark.compare(self.dir / 'before', self.dir / 'after')
        self.assertIn(result['passed'], (True, False))
        self.assertEqual((result['passed'], result['worse'], result['unavailable']), (True, [], []))

    def test_target_that_is_no_file_stops_the_run(self):
        profile = benchmark.load_profile(None, name='g', targets=[str(self.dir / 'missing.md')],
                                         db=str(self.dir / 'after' / 'kb.sqlite3'), agents=False, seed='s')
        with self.assertRaises(ValueError):
            benchmark.run(profile, self.dir / 'after')
        self.assertFalse((self.dir / 'after' / 'kb.sqlite3').exists())

    def test_missing_database_outside_the_out_folder_gets_no_build(self):
        db = self.dir / 'kb' / 'ontolgy.sqlite3'
        profile = benchmark.load_profile(None, name='g', targets=[str(self.target)], db=str(db), agents=False,
                                         seed='s')
        try:
            result = benchmark.run(profile, self.dir / 'out')
        except Exception as error:  # a run on a missing database may stop; it builds nothing in both cases
            result = dict(error=str(error))
        self.assertNotIn('build', result)
        self.assertFalse(db.exists())
        self.assertFalse((self.dir / 'out' / 'sources.jsonl').exists())
        self.assertFalse((self.dir / 'out' / 'build').exists())
        self.assertFalse(benchmark.db_below_out(db, self.dir / 'out'))
        self.assertTrue(benchmark.db_below_out(self.dir / 'out' / 'kb.sqlite3', self.dir / 'out'))

    def test_existing_database_gets_no_build(self):
        db = self.dir / 'kb.sqlite3'
        make_db(db)
        profile = benchmark.load_profile(None, name='g', targets=[str(self.target)], db=str(db), as_of=AS_OF,
                                         agents=False, seed='s')
        result = benchmark.run(profile, self.dir / 'out')
        self.assertNotIn('build', result)
        self.assertFalse((self.dir / 'out' / 'sources.jsonl').exists())


class AgentCommandTests(unittest.TestCase):
    """Only registered deployments receive benchmark prompts."""

    def test_unregistered_command_stops(self):
        with mock.patch.dict(os.environ, {'ENG_SK_BENCHMARK_DEPLOYMENT': '', 'AGENT_COMMAND': 'ignored'}), \
                mock.patch.object(subprocess, 'run') as command:
            with self.assertRaisesRegex(ValueError, 'no-agents'):
                benchmark.default_adapter('answer', {})
            command.assert_not_called()

    def test_default_adapter_uses_explicit_deployment(self):
        def launch(argv, *, input, stdout, text):
            request = json.loads(input)
            self.assertEqual(argv[-1], 'dispatch')
            self.assertEqual(request['deployment'], 'pinned')
            self.assertIn('Q?', request['input'])
            row = dict(status='RESULT', result='answer {"ok": true}', deployment='pinned',
                       usage=dict(prompt_tokens=5), request_id=request['request_id'],
                       attempt_id='test', billing='units', charge=7)
            return subprocess.CompletedProcess(argv, 0, json.dumps(row))
        with tempfile.TemporaryDirectory() as work, \
                mock.patch.dict(os.environ, {'ENG_SK_BENCHMARK_DEPLOYMENT': 'pinned'}), \
                mock.patch.object(subprocess, 'run', side_effect=launch):
            log = benchmark.RunLog(Path(work)/'log', benchmark.default_adapter)
            for _ in range(2):
                self.assertEqual(log.call('answer', dict(question='Q?')), dict(ok=True))
            self.assertEqual(log.models(), ['UNKNOWN'])
            cost = benchmark.m11_cost(dict(log=log, seed='s'))
            self.assertEqual(cost['value'], 1)
            self.assertEqual(cost['input_tokens'], 5)
            self.assertEqual(cost['output_tokens'], 'UNKNOWN')
            self.assertEqual(cost['charges_by_unit'], {'units': 7})

    def test_error_retains_attempt_evidence(self):
        with tempfile.TemporaryDirectory() as work:
            log = benchmark.RunLog(Path(work)/'log', mock.Mock(side_effect=ValueError('held')))
            with self.assertRaises(ValueError):
                log.call('answer', {})
            self.assertEqual(log.lines()[0]['status'], 'INCOMPLETE')
            self.assertEqual(log.lines()[0]['input_tokens'], 'UNKNOWN')

    def test_no_provider_name_in_kb(self):
        done = subprocess.run(['git', 'ls-files', 'kb/'], cwd=ROOT, capture_output=True, text=True)
        if done.returncode:
            self.skipTest('no git file list')
        files = [ROOT / name for name in done.stdout.splitlines()
                 if name.endswith(('.py', '.md')) and name != 'kb/corpus.jsonl']
        self.assertIn(ROOT / 'kb' / 'benchmark.py', files)
        names = ('cla' + 'ude', 'anth' + 'ropic')
        found = [f'{path.relative_to(ROOT)}: {name}' for path in files if path.is_file()
                 for name in names if name in path.read_text(encoding='utf-8', errors='replace').lower()]
        self.assertEqual(found, [])


class Namespaces(unittest.TestCase):
    def test_the_local_name_starts_after_the_last_mark(self):
        for iri, space in (('https://example.org/o#Gear', 'https://example.org/o#'),
                           ('https://example.org/o/Gear', 'https://example.org/o/'),
                           ('urn:engineering-skills:kb:Gear', 'urn:engineering-skills:kb:'), ('Gear', 'Gear')):
            with self.subTest(iri=iri):
                self.assertEqual(benchmark._namespace(iri), space)


if __name__ == '__main__':
    unittest.main()

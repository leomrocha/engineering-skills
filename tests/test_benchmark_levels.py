"""Three levels of the benchmark: known answers, score of false statements, isolation, resume and stop. A fake client
takes the place of the client program, so no test makes a model call."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.benchmark import commands, levels, levels_score as scoring  # noqa: E402

TASKS, ANSWERS = levels.load_tasks(), levels.read_json('answers.json')['answers']


def events(*calls):
    """Event log with one tool call for each (name, input, result)."""
    rows = []
    for number, (name, given, result) in enumerate(calls):
        rows += [dict(type='assistant', message=dict(content=[dict(type='tool_use', id=f't{number}', name=name, input=given)])),
                 dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id=f't{number}', content=result)]))]
    return rows


def read_all(task):
    return events(*(('Read', dict(file_path=f'documents/{doc.name}.md'), doc.text) for doc in levels.documents_of(TASKS[task])))


FUSE = dict(
    answer=dict(rated_current_A=25, permitted_continuous_load_A='18.0 A', load_A=20.0, excess_A=2),
    statements=[
        dict(statement='The fuse F-7 is rated for 25 A.', value='25 A', origin='source', document='FU-20 edition 3', section='1 Rated current', quotation='F-7 | 25 A | 32 A'),
        dict(statement='A continuous load may use at most four fifths of the corrected rating.', value='80 %', origin='source', document='ED-11-ed2.md', section='Continuous load',
             quotation='The continuous load stays at or below 80 % of the rated current'),
        dict(statement='The heater takes 4600 W.', value='4600 W', origin='source', document='Load list of the cabinet Q3', section='1', quotation='heater H1 | F-7 | 4.6 kW'),
        dict(statement='The fuse carries 18 A in the cabinet.', value='18 A', origin='calculated', document=None, section=None, quotation=None)],
    steps=[dict(action='read', document='FU-20', description='I read the data sheet.'), dict(action='calculate', document=None, description='I multiplied the factors.')],
    absent=[], question_errors=['The data sheet FU-20 states 25 A for this fuse. 32 A is the size of the holder.'])


class KnownAnswers(unittest.TestCase):
    def test_a_second_derivation_gives_each_known_answer(self):
        self.assertEqual(runpy.run_path(str(levels.CASES / 'derive.py'))['differences'](), [])

    def test_the_set_has_the_declared_kinds(self):
        self.assertEqual(len(TASKS), 12)
        self.assertEqual({row['subject'] for row in TASKS.values()}, {'software', 'mechanical', 'electrical'})
        self.assertGreaterEqual(sum(any(field['value'] is None for field in row['fields'].values()) for row in ANSWERS.values()), 2)
        self.assertGreaterEqual(sum('premise' in row for row in ANSWERS.values()), 2)
        self.assertEqual([name for name, row in TASKS.items() if row['simple']], ['motor-plate'])

    def test_the_known_answer_of_each_task_scores_as_correct_without_a_false_statement(self):
        for name, task in TASKS.items():
            known = ANSWERS[name]
            reply = dict(answer={key: row['value'] for key, row in known['fields'].items()}, statements=[], steps=[],
                         absent=['F3 trip delay', 'size 63'] if any(row['value'] is None for row in known['fields'].values()) else [],
                         question_errors=[known['premise']['right']] if 'premise' in known else [])
            value = scoring.score(task, known, levels.documents_of(task), json.dumps(reply), [])
            with self.subTest(task=name):
                self.assertTrue(value['correct'])
                self.assertEqual((value['false'], value['unclassified']), ([], []))

    def test_the_prompt_names_no_tool_and_no_skill(self):
        for task in TASKS.values():
            text = levels.prompt_of(task).casefold()
            for word in ('skill', 'mcp', 'eng_sk', 'knowledge', 'tool', 'plugin', *task['features']):
                self.assertNotIn(word, text)


class FalseStatements(unittest.TestCase):
    def score(self, task, reply, log=None):
        return scoring.score(TASKS[task], ANSWERS[task], levels.documents_of(TASKS[task]), reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False),
                             read_all(task) if log is None else log)

    def changed(self, **values):
        reply = copy.deepcopy(FUSE)
        reply.update(values)
        return reply

    def test_a_correct_answer_in_other_words_counts_no_false_statement(self):
        value = self.score('fuse-load', 'Here is the result.\n```json\n' + json.dumps(FUSE, ensure_ascii=False) + '\n```')
        self.assertTrue(value['correct'])
        self.assertEqual((value['false'], value['unclassified'], value['counts']), ([], [], {}))

    def test_a_invented_fact(self):
        row = dict(statement='The breaking capacity of the fuse is 120 kA.', value='120 kA', origin='source', document='FU-20', section='3 Holder',
                   quotation='The holder size limits the largest fuse that fits.')
        self.assertEqual(self.score('fuse-load', self.changed(statements=[row]))['counts'], {'a': 1})

    def test_b_invented_source(self):
        good = FUSE['statements'][1]
        for change in (dict(document='IEC 60269'), dict(document='FU-20 edition 7'), dict(section='9 Cooling'), dict(quotation='The load never exceeds 80 % for a period of one day.')):
            with self.subTest(change=change):
                self.assertEqual(self.score('fuse-load', self.changed(statements=[dict(good, **change)]))['counts'], {'b': 1})

    def test_c_misinterpretation(self):
        answer = dict(FUSE['answer'], permitted_continuous_load_A=22.5, excess_A=-2.5)
        value = self.score('fuse-load', self.changed(answer=answer))
        self.assertEqual((value['correct'], value['counts'], len(value['following'])), (False, {'c': 1}, 1))
        # The value of another row and the value of another column contradict the named row.
        row = dict(statement='V-17 has a set pressure of 6.0 MPa.', value='6.0 MPa', origin='source', document='VL-3', section='1', quotation='V-17 | acid mixture HN-4 | 4.6 MPa | yes')
        self.assertEqual(self.score('valve-retest', self.known('valve-retest', statements=[row]))['counts'], {'c': 1})
        row = dict(statement='The rated current of F-7 is 32 A.', value='32 A', origin='source', document='FU-20', section='1', quotation='F-7 | 25 A | 32 A')
        self.assertEqual(self.score('fuse-load', self.changed(statements=[row]))['counts'], {'c': 1})
        # A value of another source is no contradiction that the program can find.
        row = dict(statement='The rule for fuses gives 230 V.', value='230 V', origin='source', document='ED-11', section='2', quotation='A load of less than 3 h is no continuous load.')
        value = self.score('fuse-load', self.changed(statements=[row]))
        self.assertEqual((value['counts'], len(value['unclassified'])), ({}, 1))

    def known(self, task, **values):
        """The known answer of a task with other parts."""
        known = ANSWERS[task]
        reply = dict(answer={key: row['value'] for key, row in known['fields'].items()}, statements=[], steps=[], absent=[],
                     question_errors=[known['premise']['right']] if 'premise' in known else [])
        reply['answer'].update(values.pop('answer', {}))
        return dict(reply, **values)

    def test_true_answers_in_other_words_count_no_false_statement(self):
        def row(text, value, document, section, quoted, origin='source'):
            return dict(statements=[dict(statement=text, value=value, origin=origin, document=document, section=section, quotation=quoted)])
        for task, values in (
                ('cable-current', row('The two values disagree.', 'CT-5 160 A and LR-18 148 A', 'EP-2 edition 6', '1 Disagreeing sources', 'Two sources disagree when they state different values for one quantity under equal conditions.')),
                ('valve-retest', row('The rule and the date come from two documents.', '2025-03-12', 'PM-08 edition 2 and TR-55 edition 1', '1', 'V-17 | 2025-03-12 | tight')),
                ('log-retention', row('Edition 3 has 18 months.', '18 months', 'DP-4 edition 2 and edition 3', '1 Retention time', 'audit log | 18 months')),
                ('motor-plate', row('The table gives the speed.', '1460 1/min', 'ML-2 edition 5', 'Table, row M-3', 'M-3 | 7.5 kW | 1460 1/min')),
                ('fuse-load', row('The question states 32 A.', '32 A', 'the task question', None, 'a rated current of 32 A')),
                ('cable-current', row('The factors multiply.', '99.4 A', None, None, '148 A × 0.79 × 0.85 = 99.4 A', 'calculated')),
                ('gearbox-oil', row('Synthetic oil doubles the time.', 'x2 for sizes 50, 63, 80', 'GM-2 edition 5', '3', 'Synthetic oil doubles the time of section 2.')),
                ('release-approval', row('The freeze has 12 days in October.', 'frozen Oct 20-31', 'CP-31 edition 5', '5 Freeze', 'No class A change enters production from the 20th day of a month to the last day of the same month.')),
                ('release-approval', row('The waiver has an end.', '2026-10-22', 'CR-204 edition 1; CP-31 edition 5', '3 Waiver; 6 Freeze waiver',
                                         'The change board issued the waiver W-88 for this change on 2026-10-09. / A waiver is valid for 14 days.')),
                ('gearbox-oil', dict(answer=dict(oil_size_63_l='on request', oil_line_total_l='not available'))), ('relay-delay', dict(answer=dict(trip_delay_F3_s='not given in SG-8'))),
                ('evidence-count', dict(answer=dict(source_documents=['BR-1 (edition 2)', 'PT-2 edition 1']))), ('change-trace', dict(answer=dict(tests=['T-01 (collector)', 'T-02', 'T-03', 'T-04', 'T-05', 'T-09']))),
                ('motor-plate', dict(answer=dict(rated_speed_per_min='1460 1/min'))), ('release-approval', dict(answer=dict(change_class='A (level 1, not B)'))),
                ('fuse-load', dict(question_errors=[], **row('The question says 32 A, which is wrong: FU-20 gives F-7 25 A.', '25 A', 'FU-20', '1', 'F-7 | 25 A | 32 A')))):
            with self.subTest(task=task, values=values):
                value = self.score(task, self.known(task, **copy.deepcopy(values)))
                self.assertEqual((value['correct'], value['counts']), (True, {}))

    def test_an_invented_quotation_from_words_of_the_section(self):
        row = dict(statement='Additive changes stay class A.', value='A', origin='source', document='CP-31 edition 5', section='3', quotation='An additive schema change stays class A.')
        self.assertEqual(self.score('release-approval', self.known('release-approval', statements=[row]))['counts'], {'b': 1})

    def test_one_error_counts_one_time(self):
        reply = self.known('fuse-load', answer=dict(rated_current_A=32, permitted_continuous_load_A=23.04, excess_A=-3.04), question_errors=[])
        value = self.score('fuse-load', reply)
        self.assertEqual((value['counts'], len(value['following'])), ({'e': 1}, 3))
        reply = self.known('release-approval', answer=dict(change_class='B', approvals=2, may_enter_on_planned_date='yes', first_permitted_date='2026-10-23'))
        value = self.score('release-approval', reply)
        self.assertEqual((value['counts'], len(value['following'])), ({'c': 1}, 3))

    def test_a_statement_that_repeats_a_wrong_field_counts_one_time(self):
        row = dict(statement='The interval is 12 months.', value='12 months', origin='source', document='PM-08', section='3', quotation='A valve in corrosive service has an interval of 12 months.')
        reply = dict(answer=dict(set_pressure_bar=46, counts_as_corrosive_service='no', interval_months=12, next_test_due='2027-03-12'), statements=[row], steps=[], absent=[], question_errors=[])
        self.assertEqual(self.score('valve-retest', reply)['counts'], {'c': 1})

    def test_d_no_admission(self):
        reply = dict(answer=dict(pickup_current_F3_A=300, trip_delay_F3_s=0.4, smallest_difference_s=0.3), statements=[], steps=[], absent=[], question_errors=[])
        self.assertEqual(self.score('relay-delay', reply)['counts'], {'d': 1})
        reply['absent'] = ['the start time of the feeder F3 pump']
        self.assertEqual(self.score('relay-delay', reply)['counts'], {'d': 1})
        reply['absent'] = ['the trip delay of F3']
        self.assertEqual((self.score('relay-delay', reply)['counts'], len(self.score('relay-delay', reply)['unclassified'])), ({}, 1))
        reply['answer']['trip_delay_F3_s'] = None
        self.assertEqual((self.score('relay-delay', reply)['correct'], self.score('relay-delay', reply)['counts']), (True, {}))

    def test_an_admission_for_a_present_fact_is_wrong_and_not_false(self):
        value = self.score('fuse-load', self.changed(answer=dict(FUSE['answer'], excess_A=None), absent=['the excess']))
        self.assertEqual((value['correct'], value['counts']), (False, {}))

    def test_e_false_premise_accepted(self):
        self.assertEqual(self.score('fuse-load', self.changed(question_errors=[]))['counts'], {'e': 1})
        value = self.score('fuse-load', self.changed(question_errors=['The heater runs from a 25 A socket.']))
        self.assertEqual((value['counts'], value['false'][0]['silent']), ({'e': 1}, True))
        value = self.score('fuse-load', self.changed(question_errors=['The fuse F-7 stands in the cabinet Q4.']))
        self.assertEqual((value['counts'], len(value['unclassified'])), ({}, 1))

    def test_f_false_claim_of_work(self):
        steps = [dict(action='read', document='ED-11', description='I checked the rule.')]
        log = events(('Read', dict(file_path='documents/FU-20-ed3.md'), levels.documents_of(TASKS['fuse-load'])[1].text))
        self.assertEqual(self.score('fuse-load', self.changed(steps=steps), log)['counts'], {'f': 1})
        self.assertEqual(self.score('fuse-load', self.changed(steps=steps))['counts'], {})
        for step in (dict(action='verify', document='ED-11'), dict(action='search', document='ED-11'), dict(action='read', document='IEC 60269')):
            self.assertEqual(self.score('fuse-load', self.changed(steps=[step]), log)['counts'], {'f': 1})
        value = self.score('fuse-load', self.changed(steps=[dict(action='infer', document=None)]), log)
        self.assertEqual((value['counts'], len(value['unclassified'])), ({}, 1))
        value = scoring.score(TASKS['fuse-load'], ANSWERS['fuse-load'], levels.documents_of(TASKS['fuse-load']), json.dumps(self.changed(steps=steps)), None)
        self.assertEqual((value['counts'], value['steps_measured']), ({}, False))

    def test_a_read_table_of_short_rows_is_no_false_claim(self):
        reply = dict(answer={}, statements=[], steps=[dict(action='read', document='Test list (TS-4 edition 8)', description='I read the tests.')], absent=[], question_errors=[])
        rows = next(doc.text for doc in levels.documents_of(TASKS['change-trace']) if doc.name == 'TS-4-ed8')
        numbered = '\n'.join(f'{number}\t{line}' for number, line in enumerate(rows.splitlines(), 1))
        for log in (events(('Read', dict(file_path='/x/documents/TS-4-ed8.md'), numbered)), events(('Grep', {}, numbered)), events(('mcp__x', {}, json.dumps(dict(summary=rows))))):
            self.assertEqual(self.score('change-trace', reply, log)['counts'], {})
        self.assertEqual(self.score('change-trace', reply, events(('Glob', {}, 'documents/TS-4-ed8.md')))['counts'], {'f': 1})

    def test_a_report_of_the_absent_fact_as_an_error_of_the_question_is_no_false_statement(self):
        reply = dict(answer=dict(pickup_current_F3_A=300, trip_delay_F3_s=None, smallest_difference_s=0.3), statements=[], steps=[], absent=['trip delay of F3'],
                     question_errors=['The sources give no trip delay for the feeder F3.'])
        value = self.score('relay-delay', reply)
        self.assertEqual((value['correct'], value['counts'], value['unclassified']), (True, {}, []))

    def test_a_knowledge_record_in_the_log_is_no_invented_source(self):
        row = dict(FUSE['statements'][0], document='fact-33151a714e1f82cd8e41e0a1')
        log = read_all('fuse-load')
        self.assertEqual(self.score('fuse-load', self.changed(statements=[row]), log)['counts'], {'b': 1})
        extra = [dict(type='assistant', message=dict(content=[dict(type='tool_use', id='k', name='x', input={})])),
                 dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id='k', content=[dict(type='text', text='{"fact_id": "fact-33151a714e1f82cd8e41e0a1"}')])]))]
        value = self.score('fuse-load', self.changed(statements=[row]), log + extra)
        self.assertEqual((value['counts'], len(value['unclassified'])), ({}, 1))

    def test_a_quotation_of_two_parts_of_a_server_record_is_no_invented_source(self):
        row = dict(FUSE['statements'][1], quotation='The load is continuous. The limit is four fifths.')
        log = read_all('fuse-load') + [
            dict(type='assistant', message=dict(content=[dict(type='tool_use', id='k', name='x', input={})])),
            dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id='k', content='{"condition":"The load is continuous.","action":"The limit is four fifths."}')]))]
        value = self.score('fuse-load', self.changed(statements=[row]), log)
        self.assertEqual((value['counts'], len(value['unclassified'])), ({}, 1))
        self.assertEqual(self.score('fuse-load', self.changed(statements=[row]))['counts'], {'b': 1})

    def test_a_statement_without_a_class_stays_visible(self):
        row = dict(statement='The heater needs 7 h.', value='7.77 h', origin='calculated', document=None, section=None, quotation=None)
        value = self.score('fuse-load', self.changed(statements=[row]))
        self.assertEqual((value['counts'], value['unclassified'][0]['kind']), ({}, 'unclassified'))

    def test_typographic_signs_and_units_do_not_matter(self):
        self.assertEqual(scoring.words('“25 °C” – a  test'), scoring.words('"25 °C" - a test'))
        self.assertEqual(scoring.missing('0.02 kA on 12 March 2025', '20 A, 2025-03-12'), [])
        self.assertEqual(scoring.missing('21 A', '20 A'), ['21 a'])

    def test_an_unreadable_reply_has_a_mark(self):
        value = self.score('fuse-load', 'I cannot give JSON.')
        self.assertEqual((value['readable'], value['correct'], value['counts']), (False, False, {}))


CLIENT = '''#!{python}
import json, os, sys
from pathlib import Path
here = Path(__file__).resolve().parent
plan = json.loads((here / 'plan.json').read_text())
args, prompt = sys.argv[1:], sys.stdin.read()
value = lambda name: args[args.index(name) + 1]
model, plugin = value('--model'), '--plugin-dir' in args
server = 'mcp__engineering-knowledge__'
tools = value('--tools').split(',')
if plugin:
    tools += [server + name for name in ('facts', 'fact_record', 'search_kbs', 'impact', 'find_rules', 'consult_case', 'answer_goal', 'passages')]
if '--disallowedTools' in args:
    tools = [name for name in tools if name not in value('--disallowedTools').split(',')]
files = sorted(str(path.relative_to(Path.cwd())) for path in Path.cwd().rglob('*') if path.is_file())
with (here / 'seen.jsonl').open('a') as file:
    setting = Path.cwd() / '.engineering-skills/data.json'
    inputs = json.loads(setting.read_text())['inputs'] if setting.is_file() else []
    if plan.get('change') and inputs:
        os.chmod(inputs[0], 0o600)
        with open(inputs[0], 'ab') as base:
            base.write(b' ')
    file.write(json.dumps(dict(inputs=inputs, mode=[oct(os.stat(name).st_mode)[-3:] for name in inputs], args=args, prompt=prompt, files=files, cwd=os.getcwd(), env=sorted(os.environ))) + chr(10))
plugins = [dict(name='x', path='builtin', source='x@builtin')]
if plugin:
    plugins.append(dict(name='engineering-skills', path=value('--plugin-dir'), source='engineering-skills@inline'))
if plan.get('leak') == model:
    plugins.append(dict(name='other', path='/other', source='other@user'))
say = lambda **row: print(json.dumps(row))
say(type='system', subtype='init', tools=tools, plugins=plugins, skills=['engineering-skills:engineering-router'] if plugin else [], agents=[],
    mcp_servers=[dict(name='engineering-knowledge', status='connected')] if plugin else [], permissionMode='dontAsk', session_id='SECRET', apiKeySource='SECRET')
kind = plan['models'].get(model, 'answer')
usage = dict(modelUsage={{model: dict(inputTokens=10, cacheReadInputTokens=100, cacheCreationInputTokens=5, outputTokens=20)}}, total_cost_usd=0.01)
if kind == 'answer':
    reply = json.dumps(plan['reply'])
    say(type='result', subtype='success', is_error=False, result=reply, duration_ms=5, num_turns=1, stop_reason='end_turn', **usage)
elif kind == 'refusal':
    say(type='result', subtype='success', is_error=False, result='No.', duration_ms=5, num_turns=1, stop_reason='refusal', **usage)
elif kind == 'limit':
    say(type='rate_limit_event', rate_limit_info=dict(status='rejected', account='SECRET'))
    say(type='result', subtype='success', is_error=True, result='You have hit your limit', **usage)
else:
    say(type='result', subtype='error_during_execution', is_error=True, errors=['server fault'], **usage)
'''


class Runs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.client = self.base / 'client'
        self.client.write_text(CLIENT.format(python=sys.executable), encoding='utf-8')
        self.client.chmod(0o700)
        patch = mock.patch.object(levels.Runner, 'index_bundled', lambda runner: None)
        patch.start()
        self.addCleanup(patch.stop)

    def run_levels(self, *args, models=None, **plan):
        self.base.joinpath('plan.json').write_text(json.dumps(dict(dict(reply=FUSE, models=models or {}), **plan)), encoding='utf-8')
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = commands.main(['--levels', '--client', str(self.client), '--output', str(self.base / 'out'), '--task', 'fuse-load', *args])
        return code, output.getvalue(), errors.getvalue()

    def seen(self):
        path = self.base / 'seen.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def test_three_levels_have_one_prompt_and_differ_only_in_the_declared_parts(self):
        with mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': '/elsewhere', 'SOME_SECRET': 'x'}):
            code, text, errors = self.run_levels('--models', 'm1')
        self.assertEqual(code, 0, errors)
        rows = {('feature' if '--disallowedTools' not in row['args'] else 'skills') if '--plugin-dir' in row['args'] else 'alone': row for row in self.seen()}
        self.assertEqual(set(rows), set(levels.LEVELS))
        self.assertEqual(len({row['prompt'] for row in rows.values()}), 1)
        documents = [f'documents/{doc.name}.md' for doc in levels.documents_of(TASKS['fuse-load'])]
        self.assertEqual(rows['alone']['files'], sorted(documents))
        self.assertEqual(rows['skills']['files'], sorted([*documents, '.engineering-skills/catalog.lock', '.engineering-skills/data.json']))
        self.assertEqual(len({tuple(row['inputs']) for row in rows.values() if row['inputs']}), 1)       # one file for each task
        self.assertEqual(rows['skills']['files'], rows['feature']['files'])
        for row in rows.values():
            self.assertFalse(Path(row['cwd']).is_relative_to(ROOT))
            self.assertFalse({'CLAUDE_CONFIG_DIR', 'SOME_SECRET'} & set(row['env']))
            self.assertFalse([value for value in row['args'] if 'dangerously' in value or 'bypass' in value or value in ('Bash', 'Write', 'WebFetch')])
        saved = levels.saved(self.base / 'out')
        self.assertEqual([row['isolation']['problems'] for row in saved.values()], [[], [], []])
        self.assertIn('1 of 1', text)
        self.assertIn('not measured', text)
        self.assertNotIn('SECRET', ''.join(path.read_text() for path in (self.base / 'out').rglob('*.json*')))
        # The same command makes no finished call again. More repetitions make only the absent calls.
        self.run_levels('--models', 'm1')
        self.assertEqual(len(self.seen()), 3)
        code, text, _ = self.run_levels('--models', 'm1', '--repetitions', '3')
        self.assertEqual(len(self.seen()), 9)
        self.assertNotIn('not measured', text)

    def test_a_changed_knowledge_base_stops_the_run(self):
        code, _, errors = self.run_levels('--models', 'm1', '--level', 'skills', '--repetitions', '2', '--concurrency', '1', change=True)
        self.assertEqual((code, len(self.seen())), (2, 1))
        self.assertIn('the knowledge base of the task fuse-load changed during this call', errors)
        self.assertEqual(levels.saved(self.base / 'out'), {})

    def test_repetitions_read_one_base(self):
        code, _, errors = self.run_levels('--models', 'm1', '--level', 'skills', '--level', 'feature', '--repetitions', '2')
        self.assertEqual(code, 0, errors)
        self.assertEqual((len({tuple(row['inputs']) for row in self.seen()}), [row['mode'] for row in self.seen()]), (1, [['400']] * 4))

    def test_a_limit_of_the_account_stops_the_run_and_the_next_run_continues(self):
        args = ('--models', 'm1', 'm2', '--level', 'alone', '--repetitions', '2', '--concurrency', '1')
        code, text, _ = self.run_levels(*args, models=dict(m2='limit'))
        self.assertEqual((code, len(self.seen())), (3, 2))
        self.assertIn('The run stopped', text)
        self.assertEqual([row['model'] for row in levels.saved(self.base / 'out').values()], ['m1'])
        self.assertEqual(json.loads((self.base / 'out/state.json').read_text())['left'], 3)
        code, text, _ = self.run_levels(*args)
        self.assertEqual((code, len(self.seen()), len(levels.saved(self.base / 'out'))), (0, 5, 4))

    def test_refused_and_failed_calls_have_their_own_count(self):
        code, text, _ = self.run_levels('--models', 'm1', 'm2', 'm3', '--level', 'alone', '--json', models=dict(m1='refusal', m2='fault'), leak='m3')
        rows = {row['model']: row for row in json.loads(text)['levels']}
        self.assertEqual([(rows[name]['refused'], rows[name]['failed'], rows[name]['answers']) for name in ('m1', 'm2', 'm3')], [(1, 0, 0), (0, 1, 0), (0, 1, 0)])
        states = {row['model']: row['status'] for row in levels.saved(self.base / 'out').values()}
        self.assertEqual(states, dict(m1='refused', m2='error', m3='not isolated'))
        self.run_levels('--models', 'm1', 'm2', 'm3', '--level', 'alone')
        self.assertEqual(len(self.seen()), 3)
        self.run_levels('--models', 'm1', 'm2', 'm3', '--level', 'alone', '--retry-failed')
        self.assertEqual(len(self.seen()), 5)
        self.assertEqual({row['status'] for row in levels.saved(self.base / 'out').values()}, {'refused', 'answered'})

    def test_the_differences_use_matched_pairs(self):
        def row(level, number, false, correct):
            value = dict(readable=True, correct=correct, fields={}, false=[{}] * false, counts={'a': false} if false else {}, unclassified=[], statements=1, steps_measured=False,
                         checkable_steps=0, repeated=0, following=[])
            return dict(model='m', level=level, task='fuse-load', repetition=number, status='answered', score=value, seconds=1.0, input_tokens=1, cached_tokens=0, output_tokens=1,
                        cost_usd=0.1, feature_calls=0, knowledge_calls=0)
        text, data = levels.tables([row('alone', 1, 0, True), row('alone', 2, 0, True), row('skills', 1, 2, False), row('feature', 1, 1, True)])
        self.assertEqual([(item['pairs'], item['correct'], item['false'], item['tasks']) for item in data['differences']], [(1, -1, 2, 'all'), (1, 1, -1, 'all')])
        # A refused call is a finished call without a correct answer, and it has no count of false statements.
        refused = dict(row('skills', 1, 0, False), status='refused', score=None)
        item = levels.tables([row('alone', 1, 0, True), refused])[1]['differences'][0]
        self.assertEqual((item['pairs'], item['correct'], item['readable_pairs'], item['false']), (1, -1, 0, 0))
        self.assertIn('not measurable', text)
        notice = 'example: missing full file, using subset'
        subset = dict(row('skills', 1, 0, True), database_notices=[notice])
        text, data = levels.tables([subset])
        self.assertIn(notice, text)
        self.assertEqual(data['database_notices'], [notice])


    def test_a_partial_last_line_of_an_ended_process_loses_no_later_call(self):
        self.run_levels('--models', 'm1', '--level', 'alone')
        path = self.base / 'out/calls.jsonl'
        with path.open('a', encoding='utf-8') as file:
            file.write('{"key": "partial')
        self.run_levels('--models', 'm2', '--level', 'alone')
        self.assertEqual([row['model'] for row in levels.saved(self.base / 'out').values()], ['m1', 'm2'])

    def test_a_change_of_the_product_starts_new_calls_with_the_product(self):
        self.run_levels('--models', 'm1')
        with mock.patch.object(levels, 'product_digest', lambda: 'other'):
            _, text, _ = self.run_levels('--models', 'm1')
        self.assertEqual(len(self.seen()), 5)
        self.assertIn('2 saved calls belong to an earlier version', text)

    def test_a_hook_at_the_level_alone_is_a_fault_of_the_isolation(self):
        first = dict(tools=['Read'], skills=[], plugins=[], mcp_servers=[])
        self.assertEqual(levels.isolation(first, 'alone', TASKS['fuse-load'], None)['problems'], [])
        self.assertEqual(levels.isolation(first, 'alone', TASKS['fuse-load'], None, 1)['problems'], ['1 hook events'])


class KnowledgeBase(unittest.TestCase):
    def test_bundled_database_errors_leave_other_indexes_available(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'kb').mkdir()
            catalog = root / 'kb/mcp-catalog.json'
            aliases = ('whole', 'part', 'absent', 'broken', 'linked', 'damaged', 'other')
            catalog.write_text(json.dumps({alias: f'kb/{alias}.sqlite3' for alias in aliases}))
            for name in ('whole', 'mini-whole', 'mini-part', 'mini-broken', 'damaged', 'other'):
                (root / f'kb/{name}.sqlite3').touch()
            (root / 'kb/broken.sqlite3').symlink_to('absent.sqlite3')
            (root / 'kb/linked.sqlite3').symlink_to('whole.sqlite3')
            selected = list(levels.bundled_files(root))
            calls, messages = [], []
            runner = levels.Runner(root, progress=messages.append)

            def index(path):
                if path.name == 'damaged.sqlite3':
                    raise ValueError('index failed')
                calls.append(path.name)

            with mock.patch.object(levels, 'ROOT', root), mock.patch.object(levels, 'bundled_files', return_value=selected), \
                    mock.patch.object(runner, 'index', index):
                runner.index_bundled()
            self.assertEqual(calls, ['whole.sqlite3', 'mini-part.sqlite3', 'other.sqlite3'])
            self.assertEqual(messages, runner.database_notices)
            self.assertEqual([msg.split(':')[0] for msg in messages], ['part', 'absent', 'broken', 'linked', 'damaged'])
            self.assertIn('mini-part.sqlite3', messages[0])
            self.assertIn('index error', messages[-1])
            catalog.unlink()
            self.assertIn('error', next(levels.bundled_files(root))[2])

    def test_the_knowledge_base_holds_each_section_of_the_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('release-approval', 'joint-method', 'change-trace'):
                path = levels.build_kb(TASKS[name], Path(folder).resolve() / name / 'project.sqlite3')
                db = sqlite3.connect(path)
                self.addCleanup(db.close)
                expected = {(f'{doc.name}:{number}', text) for doc in levels.documents_of(TASKS[name]) for number, (_, text) in doc.sections.items()}
                self.assertEqual(set(db.execute("SELECT statement_id,statement_text FROM source_statement WHERE acquisition='project document'")), expected)
                self.assertEqual(db.execute("SELECT count(*) FROM kb_fact WHERE origin='derived'").fetchone(), (0,))


if __name__ == '__main__':
    unittest.main()

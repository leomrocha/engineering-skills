"""Search invented text rules for a task. Every database is new and holds invented rows."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import ontology
import rule_search
from test_ontology import AS_OF, new_db

TASK = 'We build a pump for a hospital. The motor gets hot after one hour. The bolts of the housing come loose.'


def rule(name, condition, action, source='A'):
    return dict(rule_id=name, version=1, condition=condition, action=action, passage_id='psg:' + name, locator='1',
                document_id=source, source=source, url='', condition_id=rule_search.condition_id(condition))


RULES = [
    rule('heat', 'A motor gets hot.', 'Measure the winding temperature.'),
    rule('bolt', 'The bolts of a joint come loose.', 'Check the preload.'),
    rule('bolt-lock', 'The bolts of a joint come loose.', 'Use a locking element.'),
    rule('bolt-b', 'Bolts loosen in a joint.', 'Check the preload of them.', 'B'),
    rule('paint', 'Paint peels from a wall.', 'Remove the paint.'),
    rule('general', 'Eine Maschine wird gebaut.', 'Write a risk assessment.'),
]


class Encoder:
    """One axis for each subject, so that a test states the similarity of two texts."""
    AXES = (('motor', 'hot'), ('bolt',), ('paint', 'wall'), ('maschine', 'build'))

    def texts(self, texts, task='passage'):
        rows = np.zeros((len(texts), 384), dtype=np.float32)
        for row, text in zip(rows, texts):
            for axis, words in enumerate(self.AXES):
                row[axis] = any(word in text.casefold() for word in words)
            row[9] = .1
        return rows


def vectors(rules):
    import embedding
    return tuple(embedding.cut(Encoder().texts([rule_search.rule_texts(rule)[side] for rule in rules]), 384) for side in (0, 1))


def names(result):
    return [rule['rule_id'] for entry in result['entries'] for rule in entry['rules']]


class RuleSearch(unittest.TestCase):
    def test_every_rule_is_in_the_result_and_the_matches_come_first(self):
        result = rule_search.search(RULES, TASK)
        self.assertEqual(sorted(names(result)), sorted(rule['rule_id'] for rule in RULES))
        self.assertEqual(set(names(result)[:3]), {'heat', 'bolt', 'bolt-lock'})
        self.assertIsNone(result['next_from'])
        self.assertEqual(result['rules'], dict(applies=0, open=0, not_judged=6, excluded=0, total=6))

    def test_many_rules_stay_complete(self):
        many = [rule(f'r{n:05}', f'Case {n} of a plant.', 'Act.', f's{n}') for n in range(3000)]
        first = rule_search.search(many, 'A plant.')
        self.assertEqual((len(names(first)), first['total'], first['next_from']), (1000, 3000, 1001))
        self.assertEqual(len(names(rule_search.search(many, 'A plant.', page_size=None))), 3000)
        self.assertEqual(len(names(rule_search.search(many, 'A plant.', page_size=2500))), 2500)

    def test_pages_continue_to_the_end_without_a_gap(self):
        whole, start, seen = names(rule_search.search(RULES, TASK)), 1, []
        while start:
            page = rule_search.search(RULES, TASK, start=start, page_size=2)
            seen += names(page)
            start = page['next_from']
        self.assertEqual(seen, whole)

    def test_one_answer_decides_each_rule_with_the_condition(self):
        result = rule_search.search(RULES, TASK, [
            dict(condition='the bolts of a joint come loose', answer=True, evidence='The bolts come loose.'),
            dict(condition=rule_search.condition_id('Paint peels from a wall.'), answer=False, evidence='The task has no wall.'),
            dict(condition='A motor gets hot.', answer='unknown', question='Which temperature?')])
        states = {rule['rule_id']: rule['state'] for entry in result['entries'] for rule in entry['rules']}
        self.assertEqual(states, dict(heat='open', bolt='applies', paint='excluded', general='not_judged',
                                      **{'bolt-lock': 'applies', 'bolt-b': 'not_judged'}))
        self.assertEqual(result['rules'], dict(applies=2, open=1, not_judged=2, excluded=1, total=6))
        self.assertEqual([row['question'] for row in result['questions']], ['Which temperature?'])
        excluded = rule_search.search(RULES, TASK, [
            dict(condition='Paint peels from a wall.', answer=False, evidence='No wall.')], show=['excluded'])
        self.assertEqual(excluded['entries'][0]['rules'][0]['evidence'], 'No wall.')

    def test_pages_keep_their_positions_after_an_answer(self):
        answers = [dict(condition='A motor gets hot.', answer=True, evidence='It gets hot.')]
        place = lambda result: {rule['rule_id']: entry['position'] for entry in result['entries'] for rule in entry['rules']}
        self.assertEqual(place(rule_search.search(RULES, TASK)), place(rule_search.search(RULES, TASK, answers)))

    def test_conditions_with_the_most_rules_come_first(self):
        result = rule_search.search(RULES, TASK, conditions=True)
        self.assertEqual(result['conditions'][0]['rules'], 2)
        self.assertEqual(sum(row['rules'] for row in result['conditions']), 6)
        self.assertEqual(len(result['conditions']), 5)

    def test_the_order_special_puts_a_general_condition_last_and_keeps_every_rule(self):
        rules = [rule('general', 'A team builds a pump.', 'Plan the work.')] + [
            rule(f'other-{number}', f'A team builds a pump of the type {name}.', 'Plan the work.')
            for number, name in enumerate(('alpha', 'gamma', 'delta'))] + [
            rule('special', 'The motor of a hospital pump overheats after one hour.', 'Measure the winding.')]
        answers = [dict(condition=row['condition'], answer=True, evidence='the task') for row in rules]
        special = rule_search.search(rules, 'A team builds a pump. The motor overheats.', answers, show=['applies'], order='special')
        order = [row['rules'][0]['rule_id'] for row in special['entries']]
        self.assertEqual((order[0], sorted(order)), ('special', sorted(row['rule_id'] for row in rules)))
        self.assertEqual([row['position'] for row in special['entries']], [1, 2, 3, 4, 5])
        weights = rule_search.special_first([dict(rules=[row]) for row in (rules[1], rules[0])], rules)
        self.assertEqual(weights[0]['rules'][0]['rule_id'], 'other-0')
        with self.assertRaisesRegex(ValueError, 'order'):
            rule_search.search(rules, 'A pump.', conditions=True, order='special')

    def test_faulty_answers_are_named(self):
        good = dict(condition='A motor gets hot.', answer=True, evidence='x')
        for change in (dict(answer='yes'), dict(answer=1), dict(evidence=' '), dict(condition='No such text.'), dict(answer='unknown')):
            with self.subTest(change), self.assertRaises(ValueError):
                rule_search.search(RULES, TASK, [dict(good, **change)])
        with self.assertRaises(ValueError):
            rule_search.search(RULES, TASK, [good, dict(good, answer=False)])
        for arguments in (dict(start=0), dict(page_size=0), dict(show=['other'])):
            with self.subTest(arguments), self.assertRaises(ValueError):
                rule_search.search(RULES, TASK, **arguments)
        with self.assertRaises(ValueError):
            rule_search.search(RULES, ' ')

    def test_vectors_find_a_rule_of_another_language(self):
        words = names(rule_search.search(RULES, 'We build it.'))
        both = names(rule_search.search(RULES, 'We build it.', vectors=vectors(RULES), encoder=Encoder()))
        self.assertNotEqual(words[0], 'general')
        self.assertEqual(both[0], 'general')
        self.assertEqual(sorted(both), sorted(words))

    def test_rules_of_two_sources_share_an_entry_and_rules_of_one_source_do_not(self):
        group = rule_search.same_rules(RULES, vectors(RULES))
        self.assertIn(group[3], (group[1], group[2]))
        self.assertNotEqual(group[1], group[2])
        other = [rule('a', 'Bolts loosen.', 'Wait 5 days.'), rule('b', 'Bolts loosen.', 'Wait 9 days.', 'B')]
        self.assertEqual(len(set(rule_search.same_rules(other, vectors(other)))), 2)

    def test_a_false_condition_keeps_the_rule_of_the_other_source(self):
        result = rule_search.search(RULES, TASK, [dict(condition='Bolts loosen in a joint.', answer=False, evidence='x')],
                                    vectors(RULES), Encoder(), show=['applies', 'open', 'not_judged'])
        self.assertIn('bolt', names(result))
        self.assertNotIn('bolt-b', names(result))

    def test_vector_file_adds_only_absent_texts_and_reports_a_gap(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'rules.sqlite3'
            self.assertIn('no vectors', rule_search.read_vectors('x', RULES, target))
            first = rule_search.build_vectors('x', RULES[:3], Encoder(), target)
            self.assertIn('3 rules', rule_search.read_vectors('x', RULES, target))
            second = rule_search.build_vectors('x', RULES, Encoder(), target)
            self.assertEqual((first['added'], second['added']), (5, 6))
            self.assertEqual(rule_search.build_vectors('x', RULES, Encoder(), target)['added'], 0)
            np.testing.assert_allclose(rule_search.read_vectors('x', RULES, target)[1], vectors(RULES)[1], atol=1e-3)

    def tool(self, db, **args):
        return rule_search.tool_query(db, dict(task=TASK, **args), lambda: 'revision')

    def rule_file(self, folder):
        path = Path(folder) / 'kb.sqlite3'
        db = new_db()
        ontology.load(db, dict(rules=[dict(rule_id=row['rule_id'], version=1, kind='case', condition=row['condition'], action=row['action'],
                                           passage_id='psg:TEST-OD101-S4') for row in RULES]))
        db.commit()
        out = sqlite3.connect(path)
        db.backup(out)
        out.close()
        db.close()
        return path

    def test_the_tool_pages_answers_and_orders_the_rules(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict('os.environ', XDG_CONFIG_HOME=folder):
            db = sqlite3.connect(self.rule_file(folder))
            self.addCleanup(db.close)
            whole = self.tool(db)
            self.assertEqual((whole['rules']['total'], whole['page']['has_more']), (6, False))
            self.assertIn('eng_sk vectors', whole['vectors'])
            first = self.tool(db, limit=2)
            rest = self.tool(db, limit=100, offset=first['page']['next_offset'], snapshot=first['page']['snapshot'])
            self.assertEqual(first['entries'] + rest['entries'], whole['entries'])
            with self.assertRaisesRegex(ValueError, 'stale'):
                self.tool(db, offset=2, snapshot='0' * 64)
            judged = self.tool(db, show=['applies', 'open'], order='special', answers=[
                dict(condition='A motor gets hot.', answer=True, evidence='the motor gets hot after one hour'),
                dict(condition='Paint peels from a wall.', answer='unknown', question='Does the housing have paint?')])
            self.assertEqual({row['state'] for row in judged['entries']}, {'applies', 'open'})
            self.assertEqual(judged['questions'][0]['question'], 'Does the housing have paint?')

    def test_the_tool_uses_the_loaded_model_and_names_its_absence(self):
        from harness import local_models
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict('os.environ', XDG_CONFIG_HOME=folder), \
                mock.patch.object(rule_search, 'read_vectors', lambda path, rules, name=None: vectors(rules)):
            local_models.change(vectors=True)
            db = sqlite3.connect(self.rule_file(folder))
            self.addCleanup(db.close)
            answer = lambda operation, *_, **fields: dict(state='ready', vectors=Encoder().texts(fields['texts']).tolist())
            with mock.patch.object(local_models, 'request', answer):
                self.assertEqual(self.tool(db)['vectors'], 'on')
            with mock.patch.object(local_models, 'request', lambda *_, **__: None):
                result = self.tool(db)
            self.assertIn('no answer in time', result['vectors'])
            self.assertEqual(result['rules']['total'], 6)

    def test_command_reads_the_rules_of_the_date_and_changes_nothing(self):
        db = new_db()
        row = lambda name, **fields: dict(dict(rule_id=name, version=1, kind='case', condition='A motor gets hot.',
                                               action='Act ' + name + '.', passage_id='psg:TEST-OD101-S4'), **fields)
        ontology.load(db, dict(rules=[row('now'), row('later', valid_from='2999-01-01')]))
        with tempfile.TemporaryDirectory() as folder:
            path, task = Path(folder) / 'kb.sqlite3', Path(folder) / 'task.txt'
            with sqlite3.connect(path) as copy:
                db.backup(copy)
            copy.close()
            task.write_text(TASK, encoding='utf-8')
            before = path.read_bytes()
            done = subprocess.run([sys.executable, '-B', ROOT / 'kb/rule_search.py', path, task, '--as-of', AS_OF, '--vectors', 'off'],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            result = json.loads(done.stdout)
            self.assertEqual(names(result), ['now'])
            self.assertTrue(result['entries'][0]['rules'][0]['source'])
            self.assertEqual(result['as_of'], AS_OF)
            self.assertNotIn('dated', result)
            self.assertEqual(path.read_bytes(), before)

    def test_a_request_without_a_date_gives_each_rule_with_its_dates(self):
        db = new_db()
        row = lambda name, **fields: dict(dict(rule_id=name, version=1, kind='case', condition='A motor gets hot.',
                                               action='Act ' + name + '.', passage_id='psg:TEST-OD101-S4'), **fields)
        ontology.load(db, dict(rules=[row('now'), row('ended', valid_until='2020-12-31'), row('later', valid_from='2999-01-01')]))
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict('os.environ', XDG_CONFIG_HOME=folder):
            path, task = Path(folder) / 'kb.sqlite3', Path(folder) / 'task.txt'
            with sqlite3.connect(path) as copy:
                db.backup(copy)
            self.addCleanup(copy.close)
            task.write_text(TASK, encoding='utf-8')
            done = subprocess.run([sys.executable, '-B', ROOT / 'kb/rule_search.py', path, task, '--vectors', 'off'],
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            for result in (json.loads(done.stdout), self.tool(copy)):
                self.assertIsNone(result['as_of'])
                self.assertEqual(sorted(names(result)), ['ended', 'later', 'now'])
                self.assertEqual(result['validity'], 'NO_DATE_IN_QUESTION')
                self.assertEqual({item['id']: (item['valid_from'], item['valid_until']) for item in result['dated']},
                                 {'ended': (None, '2020-12-31'), 'later': ('2999-01-01', None)})
                self.assertIn('The question gives no date. 2 of the 3 records', result['dated_text'])
                self.assertIn('ended until 2020-12-31', result['dated_text'])
                shown = {rule['rule_id']: rule for entry in result['entries'] for rule in entry['rules']}
                self.assertFalse({'valid_from', 'valid_until'} & shown['now'].keys())
            dated = self.tool(copy, as_of='2020-01-01')
            self.assertEqual((dated['as_of'], sorted(names(dated)), 'dated' in dated), ('2020-01-01', ['ended', 'now'], False))
            self.assertEqual(dated['rules_outside_date'], 1)
            self.assertIn('1 of 3 active rules are not valid on 2020-01-01', dated['rules_outside_date_text'])
            self.assertNotIn('rules_outside_date', self.tool(copy))
            done = subprocess.run([sys.executable, '-B', ROOT / 'kb/rule_search.py', path, task, '--vectors', 'off', '--as-of', '2026-01-01'],
                                  capture_output=True, text=True)
            self.assertEqual(json.loads(done.stdout)['rules_outside_date'], 2)


if __name__ == '__main__':
    unittest.main()

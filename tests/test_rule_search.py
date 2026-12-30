"""Search invented text rules for a task. Every database is new and holds invented rows."""
from contextlib import closing
import json
import os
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
import catalog_search
import mcp_catalog
import ontology
import rule_search
from file_cache import stored_path
from mcp_catalog import catalog_dispatch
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

    def test_one_read_of_the_rules_serves_each_date_until_the_file_changes(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict('os.environ', XDG_CONFIG_HOME=folder):
            path = self.rule_file(folder)
            with closing(sqlite3.connect(path)) as db:
                db.executemany('UPDATE kb_inference_rule SET valid_from=?,valid_until=? WHERE rule_id=?',
                               [('2020-01-01', '2021-01-01', 'heat'), ('', None, 'bolt'), (None, '2020-06-01', 'paint')])
                db.commit()
            db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
            self.addCleanup(db.close)
            read = []
            db.set_trace_callback(lambda sql: read.append(sql) if 'FROM kb_inference_rule' in sql else None)
            every = sorted(row['rule_id'] for row in RULES)
            self.assertEqual(sorted(names(self.tool(db))), every)
            count = len(read)
            for day, absent in (('2019-12-31', {'heat'}), ('2020-01-01', set()), ('2020-06-01', {'paint'}), ('2021-01-01', {'heat', 'paint'})):
                reply = self.tool(db, as_of=day)
                self.assertEqual((day, set(every) - set(names(reply)), reply.get('rules_outside_date', 0)), (day, absent, len(absent)))
            self.assertEqual(sorted(names(self.tool(db))), every)
            ordered, _ = catalog_search.ordered_rules(db, 'bolts', 'revision')
            self.assertEqual(sorted(row['rule_id'] for row in ordered), every)
            self.assertLessEqual({sql for sql in read[count:]}, {
                "SELECT count(*) FROM kb_inference_rule r WHERE r.kind='case' AND r.status='active'"})
            with closing(sqlite3.connect(path)) as other:
                other.execute("DELETE FROM kb_inference_rule WHERE rule_id='paint'")
                other.commit()
            self.assertNotIn('paint', [row['rule_id'] for row in rule_search.read_rules(db)])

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


class RelatedRules(unittest.TestCase):
    """A search of invented documents: one inspection record in two editions, and the documents that state rules."""
    DOCUMENTS = (('REC', 'Inspection record of the yard', ('REC-1', 'edition 1'), ('REC-2', 'edition 2')),
                 ('RUL', 'Rules for tanks', ('RUL-1', 'edition 1')), ('HB', 'Operation handbook', ('HB-1', 'edition 1')),
                 ('PA', 'Rules for paint', ('PA-1', 'edition 1')))
    STATEMENTS = (('old', 'REC-1', 'scope_description', 'Item T-9 has an outlet valve for 4 bar.'),
                  ('new', 'REC-2', 'scope_description', 'Item T-9 has an outlet valve for 5 bar.'),
                  ('valve', 'RUL-1', 'scope_description', 'Each outlet valve closes at 90 % of its nominal pressure.'),
                  ('pause', 'RUL-1', 'scope_description', 'A stop of less than 5 min is a pause.'),
                  ('sign', 'HB-1', 'requirement', 'The operator marks each outlet valve.'),
                  ('note', 'HB-1', 'reported_result', 'The operator saw one outlet valve.'),
                  ('coat', 'PA-1', 'scope_description', 'A second coat follows after 8 h.'))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / 'store.sqlite3'
        change = mock.patch.dict(os.environ, XDG_CACHE_HOME=folder.name + '/cache', XDG_CONFIG_HOME=folder.name + '/config')
        change.start()
        self.addCleanup(change.stop)
        with closing(sqlite3.connect(self.path)) as db:
            for name in ('schema.sql', 'ontology.sql', 'discovery.sql'):
                db.executescript((ROOT / 'kb' / name).read_text(encoding='utf-8'))
            for document, title, *editions in self.DOCUMENTS:
                db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES(?,'Fixture',?)", (document, title))
                for edition, revision in editions:
                    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) VALUES(?,?,?,'fixture',?)",
                               (edition, document, revision, 'urn:' + edition))
            for number, (ident, edition, kind, text) in enumerate(self.STATEMENTS):
                db.execute('INSERT INTO document_section(section_id,edition_id,locator) VALUES(?,?,?)', ('s-' + ident, edition, f'section {number}'))
                db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
                           "VALUES(?,?,?,?,'','','active','fixture')",
                           (ident, 's-' + ident, kind, text))
                db.execute('INSERT INTO src_source_passage(passage_id,section_id,statement_id,locator,summary) VALUES(?,?,?,?,?)',
                           ('p-' + ident, 's-' + ident, ident, f'section {number}', text))
            db.execute("INSERT INTO edition_successor(previous_edition_id,next_edition_id) VALUES('REC-1','REC-2')")
            db.execute("INSERT INTO edition_timing(edition_id,publication_date) VALUES('REC-2','2025-03-01')")
            db.execute("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('k','x:T-9','x:hasPart','x:valve','asserted','p-old')")
            db.execute("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,valid_from) VALUES"
                       "('leak',1,'case','An outlet valve leaks.','Close the inlet.','p-pause','2025-01-01')")
            db.execute("INSERT INTO kb_rule_exception(rule_id,version,position,negated_predicate,description) VALUES"
                       "('leak',1,0,'x:drained','The tank is empty.')")
            db.commit()

    def write(self, *statements):
        with closing(sqlite3.connect(self.path)) as db:
            for statement in statements:
                db.execute(statement)
            db.commit()

    def call(self, tool, term=None, **args):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            dispatch = catalog_dispatch({'store': {'tools': ['statements', 'statement_source', 'passages', 'passage_source', 'facts',
                                                             'fact_record']}}, None)
            args.update({'sources': ['store']} if tool == 'search_kbs' else {'kb': 'store'}, **({'term': term} if term else {}))
            return dispatch({'store': db}, tool, args)

    def test_a_found_record_shows_the_rules_of_its_subject_with_source_and_reason(self):
        reply = self.call('statements', 'T-9')
        self.assertEqual([row['statement_id'] for row in reply['result']], ['new', 'old'])
        related = reply['related_rules']
        rules = {row['id']: row for row in related['rules']}
        self.assertEqual([row['relation'] for row in related['rules']], ['shared words'] * 3)
        self.assertEqual(set(rules), {'leak', 'sign', 'valve'})
        self.assertEqual({name: rules['valve'][name] for name in ('kb', 'kind', 'text', 'source', 'edition', 'locator', 'reason', 'related_records')},
                         dict(kb='store', kind='statement', text='Each outlet valve closes at 90 % of its nominal pressure.',
                              source='Rules for tanks', edition='edition 1', locator='section 2', related_records=2,
                              reason='The rule and the statement new share the words: outlet valve.'))
        self.assertEqual({name: rules['leak'][name] for name in ('condition', 'action', 'exceptions', 'passage_id', 'valid_from')},
                         dict(condition='An outlet valve leaks.', action='Close the inlet.', exceptions=['The tank is empty.'],
                              passage_id='p-pause', valid_from='2025-01-01'))
        self.assertIn('matches of this page: 3 (shared words: 3). This reply shows 3.', related['text'])
        self.assertIn('A relation does not say that the rule applies.', related['text'])
        self.assertIn('further rules without such a relation, with the count of each document: Rules for tanks (1).', related['text'])
        self.assertEqual(related['information'], 'COMPLETE')

    def test_the_words_of_the_rule_title_relate_when_the_text_of_the_rule_shares_none(self):
        self.write("UPDATE source_statement SET statement_text='The tank T-9 is green.' WHERE statement_id IN ('new','old')")
        related = self.call('statements', 'T-9')['related_rules']
        self.assertEqual({row['id']: row['relation'] for row in related['rules']},
                         {name: 'word of the title' for name in ('valve', 'pause', 'leak')})
        self.assertEqual(related['rules'][0]['reason'],
                         'The title of the rule document and the statement new share the words: tank.')

    def test_a_stored_link_comes_first_and_reads_both_directions(self):
        for link in ("'new','explains','coat'", "'coat','explains','new'"):
            with self.subTest(link=link):
                self.write('DELETE FROM statement_relationship', 'INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) '
                           f"VALUES({link},'')")
                first = self.call('statements', 'T-9')['related_rules']['rules'][0]
                self.assertEqual((first['id'], first['relation'], first['reason']),
                                 ('coat', 'stored link', 'A stored link explains connects the rule and the statement new.'))

    def test_a_pattern_and_a_passage_relate_a_rule_to_a_fact(self):
        self.write("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,body_pattern,body_sql,head_predicate,passage_id) VALUES"
                   "('part',1,'kb','Some item.','Some result.','{\"body\":[[\"?t\",\"x:hasPart\",\"x:valve\"]]}','SELECT 1','x:r','p-coat'),"
                   "('same',1,'kb','Some item.','Some result.','{\"body\":[[\"?t\",\"rdf:type\",\"x:Other\"]]}','SELECT 1','x:r','p-old')")
        related = self.call('facts', 'x:T-9')['related_rules']
        self.assertEqual([(row['id'], row['relation']) for row in related['rules'][:2]],
                         [('part', 'term of the pattern'), ('same', 'one passage')])
        self.assertEqual(related['rules'][0]['reason'], 'The pattern of the rule reads x:valve, the object of the fact k.')

    def test_the_search_adds_the_rules_and_keeps_its_matches(self):
        for detail in ('full', 'references'):
            with self.subTest(detail=detail):
                reply = self.call('search_kbs', 'T-9', detail=detail, page_size=100)
                with mock.patch('rule_search.related_rules', side_effect=ValueError('no read')):
                    plain = self.call('search_kbs', 'T-9', detail=detail, page_size=100)
                self.assertTrue(reply['matches'])
                self.assertEqual(reply['matches'], plain['matches'])
                self.assertEqual({row['id'] for row in reply['related_rules']['rules']}, {'leak', 'sign', 'valve'})
                self.assertEqual((plain['related_rules']['information'], plain['related_rules']['gaps']),
                                 ('INCOMPLETE', [dict(kb='store', reason='no read')]))
                self.assertIn('The comparison is incomplete: store: no read.', plain['related_rules']['text'])

    def test_a_compact_reply_shows_a_linked_rule_and_the_dates_of_its_facts(self):
        self.write("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('new','explains','coat','')",
                   "UPDATE kb_fact SET valid_from='2025-02-01'")
        full = self.call('search_kbs', 'T-9', page_size=100)
        self.assertIn('coat', {row['id'] for row in full['linked']})
        self.assertNotIn('coat', {row['id'] for row in full['related_rules']['rules']})
        compact = self.call('search_kbs', 'T-9', page_size=100, detail='references')
        self.assertEqual(compact['related_rules']['rules'][0]['id'], 'coat')
        self.assertEqual({row['id']: row['metadata'].get('valid_from') for row in compact['matches'] if row['kind'] == 'fact'}, {'k': '2025-02-01'})

    def test_a_rule_among_the_matches_stands_there_only(self):
        related = self.call('search_kbs', 'outlet valve', page_size=100)
        found = {row['id'] for row in related['matches'] if row['kind'] == 'statement'}
        self.assertLessEqual({'valve', 'sign'}, found)
        self.assertFalse(found & {row['id'] for row in related['related_rules']['rules'] if row['kind'] == 'statement'})

    def test_a_caller_reads_each_rule_and_sets_the_count(self):
        whole = self.call('statements', 'T-9', related_limit=0)['related_rules']['rules']
        for tool in ('statements', 'search_kbs'):
            read, offset = [], 0
            while offset is not None:
                part = self.call(tool, 'T-9', related_limit=1, related_offset=offset)['related_rules']
                self.assertEqual((len(part['rules']), part['page']['total']), (1, len(whole)))
                read += part['rules']
                offset = part['page']['next_offset']
            self.assertEqual({row['id'] for row in read}, {row['id'] for row in whole})
        for args in (dict(related_limit=-1), dict(related_offset=-1)):
            with self.assertRaises(ValueError):
                self.call('statements', 'T-9', **args)

    def test_a_compact_reply_shows_ten_rules_and_gives_the_call_for_each_other_one(self):
        self.write(*(f"INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) VALUES('n{n}',1,'case',"
                     f"'An outlet valve has the state {n}.','Write it.','p-pause')" for n in range(60)))
        full = self.call('search_kbs', 'T-9', page_size=100)['related_rules']
        whole = self.call('search_kbs', 'T-9', page_size=100, related_limit=0)['related_rules']['rules']
        self.assertEqual((len(full['rules']), 'next_call' in full['page']), (50, False))
        for size in ({}, dict(reply_bytes=16384)):
            with self.subTest(size=size):
                reply = self.call('search_kbs', 'T-9', detail='references', page_size=100, **size)
                part = reply['related_rules']
                shown = len(part['rules'])
                self.assertEqual((part['page']['total'], part['page']['next_offset']), (len(whole), shown))
                self.assertTrue(0 < shown < 10 if size else shown == 10)
                self.assertNotIn('reason', part['rules'][0])
                self.assertIn(f'related_offset {shown}', part['text'])
                self.assertIn('related_limit 0', part['text'])
                read, calls = list(part['rules']), 0
                while 'next_call' in part['page']:
                    following = part['page']['next_call']
                    self.assertEqual(following['arguments']['snapshot'], reply['page']['snapshot'])
                    part = self.call(following['tool'], **{name: value for name, value in following['arguments'].items() if name != 'sources'})['related_rules']
                    read += part['rules']
                    calls += 1
                self.assertEqual([row['id'] for row in read], [row['id'] for row in whole])
                self.assertEqual(calls > 1, bool(size))
        self.assertEqual(len(self.call('search_kbs', 'T-9', detail='references', page_size=100, related_limit=25)['related_rules']['rules']), 25)
        self.assertEqual(len(self.call('statements', 'T-9')['related_rules']['rules']), 50)

    def test_the_rules_stand_short_beside_compact_references(self):
        long = 'Write the state into the log of the plant. ' * 9
        self.write("INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id,valid_from,valid_until) VALUES('long',1,'case',"
                   f"'An outlet valve jams.','{long}(obligation word of the source: shall)','p-pause','2025-01-01','2027-01-01')")
        ask = dict(detail='references', page_size=100)
        reply = self.call('search_kbs', 'T-9', **ask)
        part = reply['related_rules']
        rules = {row['id']: row for row in part['rules']}
        whole = self.call('search_kbs', 'T-9', **ask, related_limit=0)['related_rules']
        full = {row['id']: row for row in whole['rules']}
        self.assertEqual(set(rules), set(full))
        text = f'An outlet valve jams. {long}(obligation word of the source: shall)'
        self.assertEqual({name: rules['long'][name] for name in ('kb', 'kind', 'relation', 'text_total', 'obligation', 'valid_from', 'valid_until')},
                         dict(kb='store', kind='rule', relation='shared words', text_total=len(text), obligation='shall', valid_from='2025-01-01',
                              valid_until='2027-01-01'))
        self.assertTrue(text.startswith(rules['long']['text'].removesuffix(' …') + ' '))
        self.assertEqual((rules['leak']['text'], rules['leak']['exceptions_total']), ('An outlet valve leaks. Close the inlet.', 1))
        self.assertEqual(rules['valve']['text'], full['valve']['text'])
        self.assertFalse({'reason', 'condition', 'source'} & set(rules['long']))
        self.assertEqual((full['long']['action'], 'complete_call' in whole), (text.removeprefix('An outlet valve jams. '), False))
        self.assertIn('dated', whole)
        following = part['complete_call']
        again = self.call(following['tool'], **{name: value for name, value in following['arguments'].items() if name != 'sources'})['related_rules']
        self.assertEqual(again['rules'], [full[row['id']] for row in part['rules']])
        self.assertIn('complete_call gives their complete rows', part['text'])
        self.assertNotIn('complete_call', self.call('search_kbs', 'T-9', page_size=100)['related_rules'])

    def test_the_obligation_word_of_a_short_rule(self):
        for text, word in (('The pump shall stop.', 'shall'), ('The pump SHALL NOT start.', 'SHALL NOT'), ('Stop. (obligation word of the source: should)', 'should'),
                           ('Stop the pump.', None), ('Marshall the pumps.', None),
                           ('If the seal may exceed 80 degrees, the operator shall stop the pump.', 'shall'),
                           ('From May 2020 each pump shall have a second seal.', 'shall'), ('May 2020 is the start of the test.', None),
                           ('The report of May names the pump.', None), ('May not run dry.', 'May not'), ('The pump may run in May 2021.', 'may'),
                           ('If the pressure is above 0.5 bar and the pump must stop, the operator may open the valve.', 'may'),
                           ('The operator may open the valve when the pump must stop.', 'may'), ('The seal, which may be hot, should stay closed.', 'should'),
                           ('Stop when the seal may leak.', 'may')):
            with self.subTest(text=text):
                self.assertEqual(rule_search.short_rule(dict(kb='x', kind='statement', id='s', text=text)).get('obligation'), word)
        self.assertEqual(rule_search.short_rule(dict(id='s', condition='The pump must stop.', action='The operator may open the valve.'))['obligation'], 'may')
        self.assertEqual(rule_search.short_rule(dict(id='s', text='x' * 400))['text'], 'x' * 160 + ' …')

    def test_stored_rules_equal_the_computed_ones_and_another_state_computes_them(self):
        self.write("INSERT INTO statement_relationship(subject_id,predicate,object_id,scope) VALUES('new','explains','coat','')")
        read = lambda: closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True))  # noqa: E731
        file = stored_path(self.path, '.rules')
        with read() as db, mock.patch('rule_search.general_rules', wraps=rule_search.general_rules) as made:
            computed = rule_search.stored_general_rules(db)
            self.assertEqual((made.call_count, file.exists()), (1, False))       # a search writes no file
            self.assertTrue(rule_search.store_general_rules(db))
            made.reset_mock()
            self.assertEqual(rule_search.stored_general_rules(db), computed)
            self.assertEqual(made.call_count, 0)
            self.assertTrue(computed['links'] and computed['terms'] is not None and computed['pairs'])
            # After a restart, the unchanged file has another device number. Another change time can hide another content.
            path, rows = rule_search.file_stamp(db)
            for device, change, count in ((1, 0, 0), (0, 1, 1), (1, 1, 1)):
                other = path, tuple(row and (row[0] + device, *row[1:-1], row[-1] + change) for row in rows)
                with self.subTest(device=device, change=change), mock.patch.object(rule_search, 'file_stamp', return_value=other):
                    made.reset_mock()
                    self.assertEqual(rule_search.stored_general_rules(db), computed)
                    self.assertEqual(made.call_count, count)
            made.reset_mock()
            with mock.patch.object(rule_search, 'GENERAL_RULES_VERSION', 0):
                rule_search.stored_general_rules(db)
            good = file.read_bytes()
            for damaged in (good[:-20], good.split(b'\n')[0] + b'\nno rules', b''):
                file.write_bytes(damaged)
                self.assertEqual(rule_search.stored_general_rules(db), computed)
            self.assertEqual(made.call_count, 4)
            file.write_bytes(good)
        self.write("UPDATE source_statement SET statement_text='A pump stops.' WHERE statement_id='sign'")
        with read() as db:
            changed = rule_search.stored_general_rules(db)
        self.assertNotEqual(changed, computed)
        self.assertIn('A pump stops.', [row.get('text') for row in changed['rows']])

    def test_a_changed_rule_with_an_earlier_modification_time_gives_the_present_rule(self):
        self.assertTrue(mcp_catalog.store_file_check(self.path))
        before = self.path.stat()
        self.write("UPDATE source_statement SET statement_text=replace(statement_text,'90 %','80 %') WHERE statement_id='valve'")
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = self.path.stat()
        self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns), (before.st_ino, before.st_size, before.st_mtime_ns))
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db:
            texts = {row['id']: row.get('text') for row in rule_search.stored_general_rules(db)['rows']}
        self.assertEqual(texts['valve'], 'Each outlet valve closes at 80 % of its nominal pressure.')

    def test_a_damaged_file_with_stored_rules_computes_them_and_gets_its_check(self):
        self.assertTrue(mcp_catalog.store_file_check(self.path))
        self.assertTrue(stored_path(self.path, '.rules').exists())
        before, raw = self.path.stat(), bytearray(self.path.read_bytes())
        raw[4096:4196] = b'\xff' * 100
        with open(self.path, 'r+b') as file:
            file.write(raw)
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as db, \
                mock.patch.object(mcp_catalog, 'CHECKED_FILES', {}), mock.patch.object(mcp_catalog, 'FILE_CHECKS', mcp_catalog.FileChecks()), \
                mock.patch.object(mcp_catalog, 'capabilities', return_value=(['ontology'], ['find_rules'])), \
                mock.patch.object(rule_search, 'general_rules', return_value='computed') as made:
            mcp_catalog.checked_capabilities(db, self.path, beside=True)
            self.assertEqual((rule_search.stored_general_rules(db), made.call_count), ('computed', 1))
            mcp_catalog.FILE_CHECKS.wait([self.path])
            with self.assertRaisesRegex(ValueError, 'integrity|malformed'):
                mcp_catalog.checked_capabilities(db, self.path, beside=True)

    def test_a_small_reply_keeps_the_references_and_states_the_total(self):
        self.write(*(f"INSERT INTO kb_inference_rule(rule_id,version,kind,condition,action,passage_id) VALUES('n{n}',1,'case',"
                     f"'An outlet valve has the state {n}. {'Text. ' * 40}','Write it.','p-pause')" for n in range(40)))
        whole = self.call('search_kbs', 'T-9', detail='references', page_size=100, related_limit=0)
        small = self.call('search_kbs', 'T-9', detail='references', page_size=100, related_limit=0, reply_bytes=16384)
        references = lambda reply: [{name: row[name] for name in row if not name.startswith('excerpt')} for row in reply['matches']]  # noqa: E731
        self.assertEqual(references(small), references(whole))
        self.assertEqual(small['excerpts']['total'], len(whole['matches']))
        shown, page = small['related_rules']['rules'], small['related_rules']['page']
        self.assertTrue(0 < len(shown) < len(whole['related_rules']['rules']) == 43)
        self.assertEqual((page['total'], page['next_offset'], page['has_more']), (43, len(shown), True))
        self.assertIn(f'This reply shows {len(shown)}.', small['related_rules']['text'])

    def test_a_small_reply_leads_to_each_rule(self):
        # The references fill the size limit, and the page keeps place for one rule.
        self.write(*(f"INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) VALUES('f{n}','x:T-9','x:part{n}',"
                     "'x:outlet_valve','asserted','p-old')" for n in range(60)))
        ask = lambda size, **args: self.call('search_kbs', 'T-9', detail='references', page_size=100, reply_bytes=size, **args)  # noqa: E731
        whole = self.call('search_kbs', 'T-9', detail='references', page_size=100, reply_bytes=0)
        for size in (9000, 16384, 30000):
            with self.subTest(size=size):
                read, offset = [], 0
                while offset is not None:
                    reply = ask(size, related_offset=offset)
                    self.assertTrue(0 < len(reply['matches']) == reply['page']['next_offset'] < len(whole['matches']))
                    part = reply['related_rules']
                    self.assertTrue(part['rules'])
                    read += [row['id'] for row in part['rules']]
                    offset = part['page']['next_offset']
                self.assertEqual(sorted(read), sorted(row['id'] for row in whole['related_rules']['rules']))

    def test_a_rule_beyond_the_size_limit_is_named_with_the_limit(self):
        self.write(f"UPDATE kb_inference_rule SET action='{'Close the inlet. ' * 3000}'", 'DELETE FROM source_statement '
                   "WHERE statement_id IN ('valve','sign')")
        reply = self.call('search_kbs', 'T-9', detail='references', page_size=100, reply_bytes=16384, related_limit=1)
        self.assertTrue(reply['matches'])
        related = reply['related_rules']
        self.assertEqual((related['rules'], related['page']['total'], related['page']['has_more'], related['page']['next_offset']),
                         ([], 1, True, None))
        self.assertIn('The size limit of this reply leaves no place for a rule. The argument reply_bytes gives the limit', related['text'])
        whole = self.call('search_kbs', 'T-9', detail='references', page_size=100, reply_bytes=0)['related_rules']
        self.assertEqual(([row['id'] for row in whole['rules']], 'size limit' in whole['text']), (['leak'], False))

    def test_a_rule_with_an_unreadable_pattern_keeps_the_other_rules(self):
        for pattern in ('no JSON', '[1]', '{"body":[7]}'):
            with self.subTest(pattern=pattern):
                self.write(f"UPDATE kb_inference_rule SET body_pattern='{pattern}'")
                related = self.call('statements', 'T-9')['related_rules']
                self.assertEqual({row['id'] for row in related['rules']}, {'leak', 'sign', 'valve'})
                self.assertEqual(related['information'], 'INCOMPLETE')
                self.assertIn('store: count of rules with an unreadable pattern: 1 (for example leak).', related['text'])

    def test_a_statement_without_a_kind_is_named(self):
        self.write("UPDATE source_statement SET statement_kind=NULL WHERE statement_id IN ('sign','valve')")
        related = self.call('statements', 'T-9')['related_rules']
        # The title of the document of valve names rules, so its kind is not needed.
        self.assertEqual({row['id'] for row in related['rules']}, {'leak', 'valve'})
        self.assertEqual(related['information'], 'INCOMPLETE')
        self.assertIn('count of statements without a recorded kind: 1 (for example sign).', related['text'])

    def test_a_failed_comparison_states_no_absence(self):
        with mock.patch('rule_search.general_rules', side_effect=sqlite3.OperationalError('interrupted')):
            text = self.call('search_kbs', 'T-9', time_limit=30)['related_rules']['text']
        self.assertEqual(text, 'The comparison gave no rule with a relation to the found records. The comparison is incomplete: '
                               'store: the time limit ended the read of the rules.')

    def test_a_file_without_a_related_rule_says_so(self):
        self.write("DELETE FROM kb_rule_exception", "DELETE FROM kb_inference_rule", "UPDATE source_statement SET statement_kind='reported_result'",
                   "UPDATE source_document SET title='Notes'")
        related = self.call('statements', 'T-9')['related_rules']
        self.assertEqual((related['rules'], related['text']),
                         ([], 'No stored rule and no rule statement has a relation to the found records.'))
        self.assertNotIn('related_rules', self.call('statements', 'absent words'))
        self.assertNotIn('related_rules', self.call('statements'))

    def test_a_record_of_a_replaced_edition_names_the_later_edition_and_gets_no_end_date(self):
        later = [dict(edition_id='REC-2', edition='edition 2', publication_date='2025-03-01')]
        for tool, key, old in (('statements', 'statement_id', 'old'), ('passages', 'passage_id', 'p-old'), ('facts', 'fact_id', 'k')):
            with self.subTest(tool=tool):
                rows = {row[key]: row for row in self.call(tool)['result']}
                self.assertEqual({name: row['replaced_by_editions'] for name, row in rows.items() if 'replaced_by_editions' in row}, {old: later})
        self.assertIsNone(self.call('facts')['result'][0]['valid_until'])
        self.assertEqual(self.call('statement_source', id='old')['result']['replaced_by_editions'], later)
        self.assertEqual(self.call('passage_source', id='p-old')['result']['replaced_by_editions'], later)
        for detail, place in (('full', 'record'), ('references', 'metadata')):
            rows = {(row['kind'], row['id']): row[place] for row in self.call('search_kbs', 'T-9', detail=detail, page_size=100)['matches']}
            self.assertEqual({key for key, row in rows.items() if row.get('replaced_by_editions') == later},
                             {('statement', 'old'), ('passage', 'p-old'), ('fact', 'k')})
        self.write("DELETE FROM edition_timing")
        self.assertEqual(self.call('statement_source', id='old')['result']['replaced_by_editions'], [dict(edition_id='REC-2', edition='edition 2')])
        self.write("DROP VIEW rule_review", "DROP TABLE edition_successor")     # a file of an earlier version
        self.assertNotIn('replaced_by_editions', self.call('statement_source', id='old')['result'])


if __name__ == '__main__':
    unittest.main()

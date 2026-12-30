"""kb/check_records.py: one result per record, removal of one wrong field, waiting records, rules as kind case."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import check_records  # noqa: E402
import reasoning  # noqa: E402
from test_consult import P as STORED  # noqa: E402
from test_consult_fresh import kb as fresh_kb  # noqa: E402
from harness import checks  # noqa: E402

P = 'psg:S1:page-000001'
PAGES = {P: dict(passage_id=P, section_id='sec:S1', ordinal=1, locator='PDF physical page 1',
                 text='A gear is a toothed\nwheel that trans-\nmits torque. The ﬁt is “tight”.')}
KNOWN = {'ex:Wheel': {}, 'ex:partOf': {}}


def meaning(ident='m1', entity='ex:Gear', definition='A gear is a toothed wheel that transmits torque.', **more):
    return dict(dict(meaning_id=ident, entity_id=entity, domain_id='general', authority='domain_passage', passage_id=P,
                     definition=definition), **more)


def rule(**more):
    return dict(dict(rule_id='r1', version=1, kind='kb', condition='c', action='a', passage_id=P), **more)


def data(**lists):
    return dict(dict(entities=[dict(entity_id='ex:Gear', kind='class')], meanings=[meaning()],
                     forms=[dict(meaning_id='m1', written_form='gear', language='en', form_type='canonical')],
                     facts=[dict(triple=['ex:Gear', 'ex:partOf', 'ex:Wheel'], passage_id=P)]), **lists)


class CheckRecords(unittest.TestCase):
    def check(self, **more):
        options = more.pop('options', {})
        return check_records.check(data(**more), PAGES, KNOWN, source_id='S1', **options)

    def test_correct_file(self):
        accepted, waiting, rejected = self.check()
        self.assertEqual(check_records.count(accepted), dict(entities=1, meanings=1, forms=1, facts=1))
        self.assertEqual((waiting, rejected), ([], []))

    def test_definition_wording(self):
        for text in ('A GEAR is a toothed wheel', 'The fit is "tight"', 'wheel  that\ntransmits torque'):
            accepted, _, rejected = self.check(meanings=[meaning(definition=text)])
            self.assertEqual((accepted['meanings'][0]['definition'], rejected), (text, []))

    def test_wrong_definition_becomes_empty(self):
        items = [{'@value': 'A gear is a pump.', '@language': 'en'}]
        accepted, waiting, rejected = self.check(meanings=[meaning(definition='A gear is a pump.', definitions=items)])
        self.assertEqual(accepted['meanings'][0]['definition'], '')
        self.assertNotIn('definitions', accepted['meanings'][0])
        self.assertEqual({e['status'] for e in rejected}, {'field_removed'})
        self.assertEqual(len(accepted['forms']), 1)

    def test_a_number_keeps_its_sign_its_exponent_and_its_unit(self):
        different = (('Power 5 MW max', 'Power 5 mW max'), ('at 10³ Pa now', 'at 103 Pa now'), ('at -40 °C', '40 °C'),
                     ('set 40 °C and tem-\nperature', 'set -40 °C'), ('load 10 kN/m', 'load 10 kN'), ('5 MPa/s', '5 MPa'),
                     ('10 m s⁻¹', '10 m'), ('10 N m', '10 N'), ('5 m²', '5 m'), ('5 mΩ', '5 MΩ'), ('10 ms', '10 mS'),
                     ('load 15 MW', '5 MW'), ('flow 5 mW\npower 5 MW', 'flow 5 MW'), ('5 machines', '5 m'),
                     ('M100 bolt', 'M10'))
        equal = (('5 pumps', '5 Pumps'), ('10 µm', '10 μm'), ('-40 °C', '−40 °C'), ('pres-\nsure', 'pressure'),
                 ('5 Bar limit', '5 bar limit'), ('TABLE 2 MM SIZES', 'Table 2 mm sizes'), ('10 kN/m load', '10 kN/m'),
                 ('5 pumps/valves', '5 pumps'), ('5 mm-10 mm', '5 mm'), ('10 °C min', '10 °C'),
                 ('flow 5 mW\npower 5 MW', 'power 5 MW'), ('published 1990 in Paris', 'published 1990'),
                 ('1 000 bar', '1000 bar'), ('10 m³ tank', '10 m3 tank'), ('CO₂ gas', 'CO2 gas'), ('M10 bolt', 'M10'))
        for expected, pairs in ((False, different), (True, equal)):
            for page, wording in pairs:
                with self.subTest(page=page, wording=wording):
                    self.assertIs(check_records.holds(page, wording), expected)

    def test_a_line_end_a_dash_and_a_power_sign_change_no_number(self):
        equal = (('is 10 V\nA fuse', 'is 10 V'), ('10 N\nm of', '10 N m of'), ('In 10 min a pump', 'In 10 Min a pump'), ('5–10 mm', '5-10 mm'),
                 ('10 N m', '10 N·m'), ('10³ Pa', '10^3 Pa'), ('5 ºC', '5 °C'), ('–40 °C', '-40 °C'))
        different = (('10³ Pa', '103 Pa'), ('5 kn', '5 kN'), ('–40 °C', '40 °C'), ('2·5 mm', '25 mm'), ('10 nm', '10 N m'),
                     ('10 kN\n/m', '10 kN'), ('820.22 A maker', '820'))
        for expected, pairs in ((True, equal), (False, different)):
            for page, wording in pairs:
                with self.subTest(page=page, wording=wording):
                    self.assertIs(check_records.holds(page, wording), expected)

    def test_a_date_that_is_no_calendar_date_stays_and_is_named(self):
        fact = dict(triple=['ex:Gear', 'ex:partOf', 'ex:Wheel'], passage_id=P)
        for day, named in (('2026-02-30', 1), ('2026-02-28', 0)):
            with self.subTest(day=day):
                accepted, _, rejected = self.check(facts=[dict(fact, valid_until=day)])
                self.assertEqual(accepted['facts'][0]['valid_until'], day)
                self.assertEqual([(e['status'], e['field']) for e in rejected], [('note', 'valid_until')] * named)
                self.assertTrue(all(day in e['error'] for e in rejected))

    def test_a_definition_with_another_unit_names_both_texts_and_keeps_the_meaning(self):
        pages = {P: dict(PAGES[P], text='A drive is a motor with a power of 5 MW.')}
        given = meaning(definition='A drive is a motor with a power of 5 mW.')
        accepted, _, rejected = check_records.check(data(meanings=[given]), pages, KNOWN)
        self.assertEqual(accepted['meanings'][0]['definition'], '')
        self.assertEqual([(e['status'], e['record']['definition']) for e in rejected], [('field_removed', given['definition'])])
        self.assertIn('states "5 MW", and the record states "5 mW"', rejected[0]['error'])
        self.assertIn('stays without a definition', rejected[0]['error'])

    def test_a_definition_that_the_page_lacks_names_the_absent_text(self):
        _, _, rejected = check_records.check(data(), {P: dict(PAGES[P], text='')}, KNOWN)
        self.assertIn(f'the passage {P} does not hold the definition', rejected[0]['error'])

    def test_two_column_page(self):
        left = ['the process of', 'finding defects by', 'reading the code'] * 5
        right = ['an unrelated text', 'fills this column', 'of the same page'] * 5
        text = '\n'.join(f'{a + " and more words here":<48}{b + " with other words"}' for a, b in zip(left, right))
        pages = {P: dict(PAGES[P], text=text)}
        quote = 'the process of and more words here finding defects by and more words here'
        self.assertFalse(check_records.holds(text, quote))
        _, _, rejected = check_records.check(data(meanings=[meaning(definition=quote)]), pages, KNOWN)
        self.assertEqual(rejected, [])

    def test_dependants_of_a_refused_entity_wait(self):
        accepted, waiting, rejected = self.check(entities=[dict(entity_id='ex:Gear', kind='thing')])
        self.assertEqual(accepted, {})
        self.assertEqual([e['list'] for e in waiting], ['meanings', 'forms', 'facts'])
        self.assertEqual([(e['list'], e['field'], e['status']) for e in rejected], [('entities', 'kind', 'refused')])

    def test_an_entity_without_a_kind_enters_and_the_result_names_the_field(self):
        for given in (dict(entity_id='ex:Gear'), dict(entity_id='ex:Gear', kind='')):
            accepted, waiting, rejected = self.check(entities=[given])
            self.assertEqual((accepted['entities'][0]['kind'], waiting), (None, []))
            self.assertEqual([(e['list'], e['field'], e['status']) for e in rejected], [('entities', 'kind', 'field_removed')])

    def test_unknown_and_expected_entity(self):
        facts = [dict(triple=['ex:Wheel', 'ex:partOf', 'ex:Other'], passage_id=P)]
        _, waiting, rejected = self.check(facts=facts)
        self.assertEqual((waiting, rejected[0]['waiting_for']), ([], ['ex:Other']))
        _, waiting, rejected = self.check(facts=facts, options=dict(expected={'ex:Other'}))
        self.assertEqual((waiting[0]['waiting_for'], rejected), (['ex:Other'], []))

    def test_wrong_passage_and_repeated_key(self):
        accepted, _, rejected = self.check(meanings=[meaning(), meaning(), meaning('m2', passage_id='psg:S2:1')])
        self.assertEqual(len(accepted['meanings']), 1)
        self.assertEqual([e['record_id'] for e in rejected], ['m1', 'm2'])

    def test_malformed_records_stop_nothing(self):
        accepted, _, rejected = self.check(facts=['text', dict(triple='x'), *data()['facts']], rules={'a': 1}, other=[])
        self.assertEqual(len(accepted['facts']), 1)
        self.assertEqual(len(rejected), 4)

    def test_rule_without_body_is_a_case_rule(self):
        accepted, _, rejected = self.check(rules=[rule()])
        self.assertEqual(accepted['rules'][0]['kind'], 'case')
        self.assertEqual([e['status'] for e in rejected], ['field_changed'])

    def test_rules_as_case(self):
        given = rule(body=[['?x', 'rdf:type', 'ex:Invented']], head=['?x', 'ex:partOf', 'ex:Wheel'], stratum=1,
                     exceptions=['the gear is new', dict(negated_predicate='ex:partOf', description='d')])
        accepted, waiting, rejected = self.check(rules=[given], options=dict(rules_as_case=True))
        kept = accepted['rules'][0]
        self.assertEqual((kept['kind'], kept['condition'], kept['action']), ('case', 'c Exception: the gear is new', 'a'))
        self.assertEqual(kept['exceptions'], [dict(negated_predicate='ex:partOf', description='d')])
        self.assertFalse(set(check_records.PATTERN) & kept.keys())
        self.assertEqual((waiting, [e['status'] for e in rejected]), ([], ['field_changed']))

    def test_a_rule_with_an_incomplete_exception_is_a_case_that_no_program_applies(self):
        pattern = dict(body=[['?x', 'ex:partOf', 'ex:Wheel']], head=['?x', 'rdf:type', 'ex:Gear'],
                       negated=[[['?x', 'ex:partOf', 'ex:Gear']]], stratum=1)
        complete = dict(negated_predicate='ex:partOf', description='d')
        for given, texts, kept in (
                ([dict(description='the gear is new')], ['the gear is new'], []),
                ([dict(negated_predicate='ex:partOf')], ['{"negated_predicate": "ex:partOf"}'], []),
                ([dict(description='first'), dict(complete, passage_id='absent'), 'last'], ['first', 'last'], [complete]),
                ('the gear is new', ['the gear is new'], [])):
            with self.subTest(given=given):
                accepted, waiting, rejected = self.check(rules=[rule(**pattern, exceptions=given)])
                found, = accepted['rules']
                self.assertEqual((found['kind'], found['condition']), ('case', ' '.join(['c', *(f'Exception: {text}' for text in texts)])))
                self.assertEqual(found.get('exceptions', []), kept)
                self.assertEqual(waiting, [])
                self.assertIn('exceptions', [row['field'] for row in rejected if row['status'] == 'field_changed'])
                self.assertIsNone(reasoning.rule_record(found).get('body_sql'))
        # The complete rule gives a conclusion, and the rule with the incomplete exception gives none.
        for exceptions, conclusions in (([complete], [('ex:Axle', 'rdf:type', 'ex:Gear')]), ([dict(description='the gear is new')], [])):
            found, = self.check(rules=[rule(**pattern, exceptions=exceptions)])[0]['rules']
            db = fresh_kb([dict(triple=['ex:Axle', 'ex:partOf', 'ex:Wheel'], passage_id=STORED)], [dict(found, passage_id=STORED)])
            self.addCleanup(db.close)
            self.assertEqual(db.execute("SELECT subject,predicate,object FROM kb_fact WHERE origin='derived'").fetchall(), conclusions)

    def test_a_wrong_field_of_a_rule_breaks_no_load_of_the_other_records(self):
        pattern = dict(body=[['?x', 'ex:partOf', 'ex:Wheel']], head=['?x', 'rdf:type', 'ex:Gear'])
        case = dict(kind='case')
        exceptions = [[dict(dict(negated_predicate='ex:partOf', description='d'), **{field: value})]
                      for field in ('description', 'negated_predicate') for value in ({'@value': 'n'}, ['n'], 5, '\ud800')]
        given = [dict(pattern, exceptions=value) for value in exceptions] + [
            dict(more, **{field: value}) for more in (pattern, case) for field, value in (
                ('head_predicate', {'a': 1}), ('head_predicate', ['a']), ('body_pattern', {'a': 1}), ('exceptions', None), ('head', 5),
                ('stratum', 2 ** 70), ('version', 2 ** 70), ('condition', '\ud800'), ('valid_from', '\ud800'))]
        rules = [rule(rule_id=f'w{number}', **fields) for number, fields in enumerate(given)] + [rule(rule_id='right', **pattern)]
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            text = json.dumps(data(rules=rules, meanings=[], forms=[], facts=[])).replace(P, STORED)
            (folder / 'S1.records.json').write_text(text)
            (folder / 'p.jsonl').write_text(json.dumps(dict(PAGES[P], passage_id=STORED)) + '\n')
            (folder / 'e.jsonl').write_text(''.join(json.dumps(dict(entity_id=e)) + '\n' for e in KNOWN))
            with closing(sqlite3.connect(folder / 'k.sqlite3')) as file, closing(fresh_kb([], run=False)) as db:
                db.backup(file)
            checked = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/check_records.py'), str(folder / 'S1.records.json'),
                                      str(folder / 'p.jsonl'), '--entities', str(folder / 'e.jsonl'), '--out', str(folder)],
                                     capture_output=True, text=True)
            self.assertEqual(checked.returncode, 1, checked.stderr)
            loaded = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/ontology.py'), '--db', str(folder / 'k.sqlite3'), 'load',
                                     str(folder / 'S1.accepted.json')], capture_output=True, text=True)
            self.assertEqual(loaded.returncode, 0, loaded.stderr)
            with closing(sqlite3.connect(folder / 'k.sqlite3')) as db:
                stored = {ident: (kind, condition) for ident, kind, condition in db.execute(
                    "SELECT rule_id,kind,condition FROM kb_inference_rule WHERE kind<>'owl2rl'")}
        self.assertEqual(stored['right'], ('kb', 'c'))
        self.assertEqual(stored['w0'], ('case', 'c Exception: {"negated_predicate": "ex:partOf", "description": {"@value": "n"}}'))
        self.assertEqual(stored['w6'], ('case', 'c Exception: {"negated_predicate": 5, "description": "d"}'))
        refused = {row['record_id'].split()[0]: row['error'] for row in json.loads(checked.stdout)['errors'] if row['status'] == 'refused'}
        self.assertEqual(set(stored) | set(refused), {row['rule_id'] for row in rules})
        self.assertFalse(set(stored) & set(refused))

    def test_a_refusal_leaves_one_event_for_each_reason_without_the_values(self):
        facts = [dict(triple=['ex:Wheel', 'ex:partOf', f'ex:Private{number}'], passage_id=P) for number in range(50)]
        events = []
        with mock.patch.object(checks, '_record', lambda kind, place, reason, **fields: events.append((kind, place, reason))):
            self.check(facts=[*facts, 'text'], forms=[dict(meaning_id=f'x{n}', written_form='g', language='en', form_type='canonical') for n in range(3)])
            self.check()
        self.assertEqual([(kind, reason) for kind, _, reason in events], [
            ('check.stop', 'forms: meaning_id VALUE is in no file: the known meanings and this file do not hold it (records: 3)'),
            ('check.stop', 'facts: triple: missing entity IDs: VALUE (in no file) (records: 50)'),
            ('check.stop', 'facts: the record is no JSON object (records: 1)')])
        for _, place, _ in events:
            self.assertRegex(place, r'^kb/check_records\.py:\d+$')

    def test_command(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'S1.records.json').write_text(json.dumps(data(facts=[dict(triple=['a:b'], passage_id=P)])))
            (folder / 'p.jsonl').write_text(json.dumps(PAGES[P]) + '\n')
            (folder / 'e.jsonl').write_text(''.join(json.dumps(dict(entity_id=e)) + '\n' for e in KNOWN))
            done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/check_records.py'), str(folder / 'S1.records.json'),
                                   str(folder / 'p.jsonl'), '--entities', str(folder / 'e.jsonl'), '--out', str(folder)],
                                  capture_output=True, text=True)
            self.assertEqual((done.returncode, json.loads(done.stdout)['refused']), (1, 1), done.stderr)
            self.assertEqual(len(json.loads((folder / 'S1.rejected.json').read_text())), 1)
            self.assertIn('meanings', json.loads((folder / 'S1.accepted.json').read_text()))


if __name__ == '__main__':
    unittest.main()

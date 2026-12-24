"""kb/check_records.py: one result per record, removal of one wrong field, waiting records, rules as kind case."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import check_records  # noqa: E402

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

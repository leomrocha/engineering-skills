"""kb/curation_lines.py with invented pages."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'kb'))
import check_records  # noqa: E402
import curation_lines as cl  # noqa: E402

S = 'SE-BIB2-GEARS-HANDBOOK'
PAGES = [dict(passage_id=f'psg:{S}:page-{n:06d}', page_number=n, ordinal=n, text=t) for n, t in (
    (3, 'A gear train is a set of gears that trans-\nmits torque\nfrom one shaft to another. See page 9.'),
    (4, 'The designer should check the backlash of each gear train.\nThe controller moves the shaft.'))]


def known():
    return cl.Entities([
        dict(entity_id='se:Gear', kind='class', labels=[['gear', 'en', 'canonical']]),
        dict(entity_id='se:Controller', kind='class', labels=[['controller', 'en', 'canonical']]),
        dict(entity_id='se:DataController', kind='class', labels=[['controller', 'en', 'synonym']]),
        dict(entity_id='dcterms:hasPart', kind='rdf_property', labels=[['Has Part', 'en', 'canonical']])])


class Build(unittest.TestCase):
    def build(self, *lines, language='en'):
        return cl.build(S, lines, PAGES, known(), language, '2026-01-01')

    def test_records_of_each_line_type(self):
        data, problems = self.build(
            'F || 3 || gear train || part || gears',
            'M || 3 || gear train || || class || A gear train is ... to another. || GT = acronym; gearing = synonym',
            'R || 4 || A design has a gear train. || The designer should check the backlash.')
        self.assertEqual(problems, [])
        self.assertEqual(data['entities'], [dict(entity_id='se:GearTrain', kind='class', status='active')])
        self.assertEqual(data['meanings'][0]['definition'],
                         'A gear train is a set of gears that transmits torque from one shaft to another.')
        self.assertEqual(data['facts'][0]['triple'], ['se:GearTrain', 'dcterms:hasPart', 'se:Gear'])
        self.assertEqual([(f['written_form'], f['form_type']) for f in data['forms']],
                         [('gear train', 'canonical'), ('GT', 'acronym'), ('gearing', 'synonym')])
        self.assertEqual(data['rules'][0]['kind'], 'case')

    def test_check_records_accepts_the_result(self):
        data, _ = self.build('M || 3 || gear train || || class || A gear train is ... to another. ||',
                             'F || 3 || gear train || part || gear', 'R || 4 || A design. || Should check the backlash.')
        result = check_records.check(data, {p['passage_id']: p for p in PAGES}, known().kinds, S, rules_as_case=True)
        accepted, waiting, rejected = result
        self.assertEqual({name: len(rows) for name, rows in accepted.items() if rows},
                         dict(entities=1, meanings=1, forms=1, facts=1, rules=1))
        self.assertEqual((list(waiting), list(rejected)), ([], []))

    def test_wrong_quote_keeps_the_meaning_without_definition(self):
        data, problems = self.build('M || 3 || gear train || || class || A gear train is a kind of belt ||',
                                    'F || 3 || gear train || part || gear')
        self.assertEqual(data['meanings'][0]['definition'], '')
        self.assertIn('not on the page', problems[0]['error'])

    def test_wrong_lines_stay_out_and_good_lines_stay(self):
        data, problems = self.build('X || 3 || a', 'M || 99 || gear || || class || ||', 'F || 3 || gear || likes || gear',
                                    'F || 3 || gear || part || tooth', 'M || 4 || controller || || class || ||',
                                    'M || 4 || shaft || || class || ||', 'F || 4 || shaft || related || gear')
        self.assertEqual([p['line'] for p in problems], [1, 2, 3, 4, 5])
        self.assertIn('se:Controller, se:DataController', problems[4]['error'])
        self.assertEqual([m['entity_id'] for m in data['meanings']], ['se:Shaft'])

    def test_source_in_another_language(self):
        data, problems = self.build('M || 3 || engrenage || gear || class || A gear train is ... to another. ||', language='fr')
        self.assertEqual(problems, [])
        self.assertEqual((data['entities'], data['meanings'][0]['entity_id']), ([], 'se:Gear'))
        self.assertEqual([(f['written_form'], f['language']) for f in data['forms']], [('engrenage', 'fr'), ('gear', 'en')])

    def test_quote_ends_at_a_sentence_end(self):
        for last in ('from one shaft', 'to another. See page'):
            data, _ = self.build(f'M || 3 || gear train || || class || A gear train is ... {last} ||')
            self.assertTrue(data['meanings'][0]['definition'].endswith('from one shaft to another.'), last)

    def test_quote_keeps_its_opening_quote_mark(self):
        self.assertEqual(cl.find_quote('Gear\u201d means ... with teeth', 'The \u201cGear\u201d means a wheel with teeth. End.'),
                         '\u201cGear\u201d means a wheel with teeth.')

    def test_term_without_definition_and_link_stays_out(self):
        data, problems = self.build('M || 4 || shaft || || class || || axle = synonym')
        self.assertEqual((data['entities'], data['meanings'], data['forms']), ([], [], []))
        self.assertEqual([(p['line'], p['text']) for p in problems], [(1, 'se:Shaft')])
        self.assertIn('the term stays out of the records', problems[0]['error'])

    def test_two_definitions_and_two_kinds_of_one_term_stay_visible(self):
        pages = [dict(PAGES[0], text='The safe load is a load of 10 kN. A hook is a steel part.'),
                 dict(PAGES[1], text='The safe load is a load of 16 kN.')]
        data, problems = cl.build(S, [
            'M || 3 || safe load || || class || a load of 10 kN ||', 'M || 4 || safe load || || concept || a load of 16 kN ||',
            'M || 3 || safe load || || class || A load of 10 kN ||', 'M || 3 || hook || || class || steel part ||',
            'F || 3 || hook || part || safe load', 'M || 3 || relief valve || || class || ||'], pages, known())
        self.assertEqual([(m['entity_id'], m['definition'], m['passage_id']) for m in data['meanings']],
                         [('se:SafeLoad', 'a load of 10 kN', PAGES[0]['passage_id']),
                          ('se:SafeLoad', 'a load of 16 kN', PAGES[1]['passage_id']), ('se:Hook', '', PAGES[0]['passage_id'])])
        self.assertEqual(len({m['meaning_id'] for m in data['meanings']}), 3)
        self.assertEqual([(f['meaning_id'], f['written_form']) for f in data['forms'] if f['written_form'] == 'safe load'],
                         [(m['meaning_id'], 'safe load') for m in data['meanings'][:2]])
        self.assertEqual([(p['line'], p.get('status')) for p in problems], [(2, 'note'), (2, 'note'), (4, 'note'), (6, None)])
        text = ' '.join(p['error'] + ' ' + p['text'] for p in problems)
        for part in ('the kind concept, and se:SafeLoad has the kind class', 'another definition in line 1: both definitions stay',
                     'a load of 10 kN | a load of 16 kN', 'the quote is no definition', 'steel part', 'se:ReliefValve'):
            self.assertIn(part, text)
        accepted, waiting, rejected = check_records.check(data, {p['passage_id']: p for p in pages}, known().kinds, S)
        self.assertEqual((len(accepted['meanings']), list(waiting), list(rejected)), (3, [], []))

    def test_a_form_without_a_type_gets_a_note_and_no_guess(self):
        data, problems = self.build('M || 3 || gear train || || class || A gear train is ... to another. || RelPlan; rollout plan; GTR = Abbreviation')
        self.assertEqual([(f['written_form'], f['form_type']) for f in data['forms'][1:]],
                         [('RelPlan', 'synonym'), ('rollout plan', 'synonym'), ('GTR', 'abbreviation')])
        self.assertEqual([(p['status'], p['text']) for p in problems], [('note', 'RelPlan; rollout plan')])
        self.assertIn('states no type of these forms', problems[0]['error'])

    def test_term_with_an_acronym_stays_without_definition(self):
        data, problems = self.build('M || 4 || shaft drive unit || || class || || SDU = acronym')
        self.assertEqual([(m['entity_id'], m['definition']) for m in data['meanings']], [('se:ShaftDriveUnit', '')])
        self.assertEqual([(f['written_form'], f['form_type']) for f in data['forms']],
                         [('shaft drive unit', 'canonical'), ('SDU', 'acronym')])
        self.assertEqual(problems, [])

    def test_id_selects_one_of_several_senses(self):
        data, problems = self.build('M || 4 || controller || se:DataController || class || ||',
                                    'F || 4 || controller || part || gear')
        self.assertEqual(problems, [])
        self.assertEqual(data['meanings'][0]['entity_id'], 'se:DataController')
        self.assertEqual([f['written_form'] for f in data['forms']], ['controller'])
        self.assertEqual(data['facts'][0]['triple'][0], 'se:DataController')

    def test_a_quote_of_a_table_row_comes_from_the_layout(self):
        row = dict(PAGES[0], text='a blocked outlet\nclean the outlet line', layout_text='a blocked outlet   clean the outlet line')
        self.assertIn('Layout of the page', cl.packet(S, 'T', 'en', [row], known()))
        data, problems = cl.build(S, ['M || 3 || outlet || || class || blocked outlet clean the outlet || '], [row], known())
        self.assertEqual((data['meanings'][0]['definition'], problems), ('blocked outlet clean the outlet', []))

    def test_packet_names_terms_with_several_senses(self):
        text = cl.packet(S, 'Gears', 'en', PAGES, known())
        self.assertIn('controller: se:Controller, se:DataController', text)
        self.assertIn('=== 3 ===\nA gear train is a set of gears that transmits torque from one shaft to another.', text)


if __name__ == '__main__':
    unittest.main()

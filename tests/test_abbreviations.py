"""kb/abbreviations.py and the abbreviation links and forms of kb/ingest_loop.py, with invented pages and entities."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import abbreviations  # noqa: E402
import links  # noqa: E402
import test_ingest_loop as loops  # noqa: E402
from test_entity_links import give  # noqa: E402

pid = loops.pid


def pairs(*texts):
    return abbreviations.pairs_of_source([dict(page_number=n, text=text, passage_id=pid('S0', n)) for n, text in enumerate(texts, 1)])


class Pairs(unittest.TestCase):
    def one(self, text):
        return [(p['short'], p['long']) for p in pairs(text)]

    def test_pairs(self):
        for text, pair in {
                'We use a power control unit (PCU) here.': ('PCU', 'power control unit'),
                'the Bulk Valve Manager (BvM)': ('BvM', 'Bulk Valve Manager'),
                'the state of the valve-control unit ( VCU )': ('VCU', 'valve-control unit'),
                'The Gear\nTest Bench (GTB)': ('GTB', 'Gear Test Bench'),
                'the auto-\nmatic gear test (AGT)': ('AGT', 'automatic gear test'),
                'cost of parametric pump factor (PPF)': ('PPF', 'parametric pump factor'),
                'the notation Testing and Test Control Notation (TTCN)': ('TTCN', 'Testing and Test Control Notation'),
                'Gear test benches (GTBs)': ('GTB', 'Gear test bench'),
                "Proc. of the Pump Engineering Conference (PEC'05)": ('PEC', 'Pump Engineering Conference'),
                'two formats • International Atomic Time (IAT)': ('IAT', 'International Atomic Time'),
                'by the input/output (I/O)': ('I/O', 'input/output'),
                'le test de l’unité hydraulique (UH)': ('UH', 'unité hydraulique'),
                'un Équipement de protection individuelle (EPI)': ('EPI', 'Équipement de protection individuelle'),
                'le service de l’État régional (ER)': ('ER', 'État régional'),
                'une assistance à maîtrise d’ouvrage (AMOA)': ('AMOA', 'assistance à maîtrise d’ouvrage'),
                'der Öldruck Übersicht (ÖÜ)': ('ÖÜ', 'Öldruck Übersicht'),
                'the Gear Test Method® (GTM®)': ('GTM', 'Gear Test Method')}.items():
            with self.subTest(text):
                self.assertEqual(self.one(text), [pair])

    def test_text_without_a_pair(self):
        for text in ('the pump (see below)', 'the pump (P)', 'the pump unit (pcu)', 'if x = power control unit [y] (PXY)', 'Regulation established by (EU)',
                     'We saw a wheel (XYZ)', '(PCU)', '', 'the transient (TRANS)', 'power control and heating system (PCU)', 'the PCU power control unit PCU (PCU)',
                     'power control unit (PCU and more)', 'power control unit (ABCDEFGHIJKL)'):
            with self.subTest(text):
                self.assertEqual(self.one(text), [])

    def test_first_position_and_count(self):
        text = 'A power\n   control unit (PCU). The power control unit (PCU).'
        first, second = pairs(text + ' A pump clean unit (PCU)', 'Power Control Unit (PCU)')
        self.assertEqual((first['count'], first['key'], second['long']), (2, 'abbreviation:PCU|power control unit', 'pump clean unit'))
        self.assertEqual((text[first['start']:first['end']], first['start']), ('PCU', text.index('PCU')))

    def test_same_input_gives_the_same_pairs(self):
        texts = ['a power control unit (PCU)', 'the Gear Test Bench (GTB)']
        self.assertEqual(pairs(*texts), pairs(*texts))


class Load(loops.LoopCase):
    text = 'a gear wheel turns; the power control unit (PCU) and the oil pump (OP); an oil pump valve (OPV)'

    def setUp(self):
        super().setUp()
        self.pages('S0', loops.page('S0', 1, self.text))
        give(self, 'S0', ('ex:PowerControlUnit', 'the power control unit', [('power control unit', 'canonical', 'en')]),
             ('ex:OilPump', 'the oil pump', [('oil pump', 'canonical', 'en'), ('OP', 'acronym', 'en')]),
             ('ex:Pump', 'a gear wheel turns', [('gear wheel', 'canonical', 'en')]))
        self.run_loop()
        self.extract('S0')

    def extract(self, source):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(abbreviations.main(['--db', str(self.db_path), '--out', str(self.work), '--pages', str(self.work / 'pages'), source]), 0)

    def stored(self):
        return self.rows("SELECT exact,target_entity_id,reason FROM src_passage_link WHERE link_kind='abbreviation' ORDER BY passage_id,start_offset")

    def test_links_and_forms_load(self):
        path = self.work / 'records' / 'S0.abbreviations.records.json'
        form, = json.loads(path.read_text())['forms']
        self.assertEqual((form['written_form'], form['form_type'], form['language'], form['passage_id']), ('PCU', 'abbreviation', 'en', pid('S0')))
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.assertEqual(self.stored(), [('PCU', 'ex:PowerControlUnit', None), ('OP', 'ex:OilPump', None), ('OPV', None, 'no_entity')])
        self.assertEqual(self.rows("SELECT entity_id,written_form FROM kb_meaning JOIN kb_meaning_form USING(meaning_id) JOIN kb_lexical_form USING(form_id) "
                                   "WHERE form_type='abbreviation'"), [('ex:PowerControlUnit', 'PCU')])
        self.extract('S0')
        self.assertEqual(json.loads(path.read_text()), dict(forms=[]))

    def test_two_long_forms_of_one_entity_give_one_form(self):
        text = 'the pump station (PS) and the pumping station (PS)'
        self.pages('S1', loops.page('S1', 1, text))
        give(self, 'S1', ('ex:Station', 'the pump station', [('pump station', 'canonical', 'en'), ('pumping station', 'synonym', 'en')]))
        self.run_loop()
        self.extract('S1')
        path = self.work / 'records' / 'S1.abbreviations.records.json'
        self.assertEqual([form['written_form'] for form in json.loads(path.read_text())['forms']], ['PS'])
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.assertEqual(self.stored()[-2:], [('PS', 'ex:Station', None)] * 2)

    def test_new_entity_completes_the_link_and_the_acronym(self):
        self.run_loop()
        self.pages('S1', loops.page('S1', 1, 'the oil pump valve'))
        give(self, 'S1', ('ex:OilPumpValve', 'the oil pump valve', [('oil pump valve', 'canonical', 'en')]))
        self.run_loop()
        self.assertEqual(self.stored()[2], ('OPV', 'ex:OilPumpValve', None))

    def test_two_entities_with_the_long_form(self):
        self.pages('S1', loops.page('S1', 1, 'a box with a switch'))
        give(self, 'S1', ('ex:OtherUnit', 'a box with a switch', [('power control unit', 'canonical', 'en')]))
        self.run_loop()
        self.extract('S0')
        self.run_loop()
        self.assertEqual(self.stored()[0], ('PCU', None, 'several_entities'))

    def test_refused_form_leaves_the_link_and_gives_one_line(self):
        path = self.work / 'records' / 'S0.abbreviations.records.json'
        data = json.loads(path.read_text())
        data['forms'].append(dict(data['forms'][0], written_form='PXU', meaning_id='m:absent'))
        path.write_text(json.dumps(data))
        self.run_loop()
        self.assertEqual(len(self.stored()), 3)
        self.assertEqual(len(self.error_lines()), 1)
        self.assertIn('m:absent', json.dumps(self.error_lines()[0]))

    def test_acronym_takes_the_entity_of_its_long_form(self):
        rows = [json.loads(line) for line in (self.work / 'links' / 'S0.abbreviation_links.jsonl').read_text().splitlines()]
        import entity_links
        self.assertEqual({k: sorted(v) for k, v in entity_links.expansions_of(rows).items()}, {'PCU': ['ex:PowerControlUnit'], 'OP': ['ex:OilPump']})
        self.assertEqual(links.short_of('entity:en|OP'), 'OP')


if __name__ == '__main__':
    unittest.main()

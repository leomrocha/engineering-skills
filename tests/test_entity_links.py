"""kb/entity_links.py and the entity links of kb/ingest_loop.py, with invented pages and entities."""
from contextlib import closing
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb'), str(ROOT / 'tests')]
import entity_links  # noqa: E402
import links  # noqa: E402
import test_ingest_loop as loops  # noqa: E402

pid = loops.pid


def give(case, source, *entities):
    """Write the records of a source. entities: (entity ID, definition, [(form, form type, language)])."""
    case.give(source, dict(
        entities=[dict(entity_id=e, kind='class') for e, _, _ in entities],
        meanings=[dict(meaning_id=f'm:{source}:{e}', entity_id=e, domain_id='general', definition=d, authority='domain_passage', passage_id=pid(source)) for e, d, _ in entities],
        forms=[dict(meaning_id=f'm:{source}:{e}', written_form=form, form_type=kind, language=language)
               for e, _, forms in entities for form, kind, language in forms]), pages=False)


class EntityCase(loops.LoopCase):
    text = 'a gear wheel turns; a unit; a pump; a pump for oil; the load grows; a hall'

    def setUp(self):
        super().setUp()
        self.pages('S0', loops.page('S0', 1, self.text))
        give(self, 'S0',
             ('ex:GearWheel', 'a gear wheel turns', [('gear wheel', 'canonical', 'en'), ('Zahnrad mit Kette', 'synonym', 'de'), ('gear weel', 'misspelling', 'en')]),
             ('ex:PowerUnit', 'a unit', [('power unit', 'canonical', 'en'), ('PU', 'acronym', 'en')]),
             ('ex:PumpUnit', 'a pump', [('pump unit', 'canonical', 'en'), ('PU', 'acronym', 'en'), ('oil pump', 'synonym', 'en')]),
             ('ex:OilPump', 'a pump for oil', [('oil pump', 'canonical', 'en')]),
             ('ex:LoadLaw', 'the load grows', [('law of growing load', 'canonical', 'en'), ('growing load', 'synonym', 'en')]),
             ('ex:Hall', 'a hall', [('hall', 'canonical', 'en'), ('in part', 'synonym', 'en')]))
        self.run_loop()
        self.assertEqual(self.error_lines(), [])

    def found(self, text, source='S1', expansions=None, language='en'):
        with links.open_read(self.db_path) as db:
            forms = entity_links.Forms(db)
        line = dict(page_number=1, text=text, passage_id=pid(source), language=language)
        return entity_links.mentions([line], forms, entity_links.Matcher(forms), 'doc:' + source, expansions or {})

    def short(self, *args, **more):
        return [(row['exact'], row['target_entity_id'] or row['target_passage_id'], row['reason']) for row in self.found(*args, **more)[0]]


class Accept(EntityCase):
    def test_form_of_several_words(self):
        for text in ('The gear wheel turns.', 'GEAR WHEEL', 'The Gear  Wheel', 'a gear\n  wheel'):
            with self.subTest(text):
                (exact, entity, _), = self.short(text)
                self.assertEqual((' '.join(exact.split()).lower(), entity), ('gear wheel', 'ex:GearWheel'))

    def test_text_without_a_row(self):
        for text in ('', 'gear weel', 'a gearwheel', 'gear\n\nwheel', 'gear      wheel', 'pu and Pu'):
            with self.subTest(text):
                self.assertEqual(self.short(text), [])

    def test_offsets_name_the_text(self):
        text = 'Two  words,\n\n  one gear\n   wheel here and a power  unit'
        rows, _ = self.found(text)
        self.assertEqual([text[r['start_offset']:r['end_offset']] for r in rows], ['gear\n   wheel', 'power  unit'])
        self.assertEqual([r['exact'] for r in rows], ['gear\n   wheel', 'power  unit'])

    def test_one_row_for_each_form_of_a_passage(self):
        row, = self.found('gear wheel, Gear Wheel and gear wheel')[0]
        self.assertEqual((row['mention_count'], row['start_offset'], row['target_key']), (3, 0, 'entity:en|gear wheel'))

    def test_common_word_is_counted(self):
        rows, skipped = self.found('a hall in the hall')
        self.assertEqual((rows, dict(skipped)), ([], {'en|hall': 2}))

    def test_several_entities(self):
        row, = self.found('the oil pump')[0]
        self.assertEqual((row['status'], row['reason']), ('ambiguous', 'several_entities'))
        self.assertEqual(json.loads(row['candidates_json']), [dict(entity_id=e, key='oil pump', same_source=False) for e in ('ex:OilPump', 'ex:PumpUnit')])

    def test_acronym_needs_evidence_of_the_source(self):
        self.assertEqual(self.short('the PU'), [('PU', None, 'several_entities')])
        self.assertEqual(self.short('the PU', expansions={'PU': {'ex:PumpUnit'}}), [('PU', 'ex:PumpUnit', None)])
        self.assertEqual(self.short('the PU', source='S0'), [('PU', None, 'several_entities')])

    def test_part_of_a_longer_name_needs_evidence(self):
        self.assertEqual(self.short('a growing load and the whole or in part'),
                         [('growing load', None, 'no_source_evidence'), ('in part', None, 'no_source_evidence')])
        self.assertEqual(self.short('a growing load', source='S0')[0], ('growing load', 'ex:LoadLaw', None))

    def test_definition_of_the_same_source(self):
        rows, _ = self.found('the gear wheel and the gear wheel', source='S0')
        self.assertEqual([(r['link_kind'], r['target_key'], r['target_passage_id']) for r in rows],
                         [('entity', 'entity:en|gear wheel', None), ('definition', 'definition:ex:GearWheel', pid('S0'))])

    def test_languages(self):
        self.assertEqual(self.short('Zahnrad mit Kette', language='de-AT'), [('Zahnrad mit Kette', 'ex:GearWheel', None)])
        self.assertEqual(self.short('Zahnrad mit Kette', language='en'), [])
        self.assertEqual(self.short('gear wheel', language='qq'), [('gear wheel', 'ex:GearWheel', None)])

    def test_language_without_a_tokenizer(self):
        with links.open_read(self.db_path) as db:
            forms = entity_links.Forms(db)
        forms.entities['qq', 'gear wheel'] = {'ex:GearWheel'}
        matcher, output = entity_links.Matcher(forms), io.StringIO()
        with contextlib.redirect_stderr(output):
            self.assertEqual([m[2] for _ in range(2) for m in matcher.mentions('gear wheel', 'qq')], ['entity:qq|gear wheel'] * 2)
        self.assertEqual([json.loads(line)['tokenizer'] for line in output.getvalue().splitlines()], ['xx'])


class Load(EntityCase):
    def extract(self, source, text):
        self.pages(source, loops.page(source, 1, text))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(entity_links.main(['--db', str(self.db_path), '--out', str(self.work), '--pages', str(self.work / 'pages'), source]), 0)
        return self.work / 'links' / f'{source}.entity_links.jsonl'

    def stored(self):
        return self.rows("SELECT exact,target_entity_id,reason FROM src_passage_link WHERE link_kind='entity' ORDER BY passage_id,start_offset")

    def test_file_loads_and_a_later_meaning_gives_the_target(self):
        path = self.extract('S1', 'the oil pump and the PU of a gear wheel')
        head = json.loads(path.read_text().splitlines()[0])
        self.assertEqual((len(head['forms_sha256']), head['skipped_forms']), (64, {}))
        self.run_loop()
        self.assertEqual(self.stored(), [('oil pump', None, 'several_entities'), ('PU', None, 'several_entities'), ('gear wheel', 'ex:GearWheel', None)])
        self.pages('S1', loops.page('S1', 1, 'the oil pump and the PU of a gear wheel'))
        data = dict(entities=[], meanings=[dict(meaning_id='m:S1', entity_id='ex:PumpUnit', domain_id='general', definition='the oil pump', authority='domain_passage', passage_id=pid('S1'))],
                    forms=[dict(meaning_id='m:S1', written_form='pump unit', form_type='canonical', language='en')])
        (self.work / 'records' / 'S1.records.json').write_text(json.dumps(data))
        (self.work / 'records' / 'S1.done').touch()
        self.run_loop()
        self.assertEqual(self.error_lines(), [])
        self.assertEqual(self.stored(), [('oil pump', 'ex:PumpUnit', None), ('PU', 'ex:PumpUnit', None), ('gear wheel', 'ex:GearWheel', None)])

    def test_line_separators_inside_the_text(self):
        import abbreviations
        text = 'a pump unit\u2028 (PU)\u2028 and\x85 the PU'
        self.pages('S1', loops.page('S1', 1, text))
        with contextlib.redirect_stdout(io.StringIO()):
            abbreviations.main(['--db', str(self.db_path), '--out', str(self.work), '--pages', str(self.work / 'pages'), 'S1'])
        self.extract('S1', text)
        self.run_loop()
        self.assertEqual(self.stored(), [('pump unit', 'ex:PumpUnit', None), ('PU', 'ex:PumpUnit', None)])

    def test_unknown_entity_leaves_the_other_rows(self):
        path = self.extract('S1', 'a power unit and a gear wheel')
        path.write_text(path.read_text().replace('ex:PowerUnit', 'ex:Absent'))
        self.run_loop()
        self.assertEqual(self.stored(), [('gear wheel', 'ex:GearWheel', None)])
        self.assertEqual([('ex:Absent is not stored' in line['error'], line['table']) for line in self.error_lines()], [(True, 'src_passage_link')])

    def test_merged_entity(self):
        import merge_entities
        import ontology
        path = self.extract('S1', 'a power unit and a gear wheel')
        self.run_loop()
        with closing(ontology.open_db(self.db_path, 'load')) as db:
            merge_entities.merge_entities(db, [{'from': 'ex:PowerUnit', 'to': 'ex:PumpUnit', 'reason': 'same part'}])
        path.write_text(path.read_text() + '\n')
        self.run_loop()
        self.assertEqual(self.stored(), [('power unit', 'ex:PumpUnit', None), ('gear wheel', 'ex:GearWheel', None)])

    def test_same_input_gives_the_same_file(self):
        first = self.extract('S1', 'a power unit and a gear wheel').read_bytes()
        self.assertEqual(self.extract('S1', 'a power unit and a gear wheel').read_bytes(), first)


if __name__ == '__main__':
    unittest.main()

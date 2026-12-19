"""Check the pitfall load file without changing the source database."""
from copy import deepcopy
from contextlib import closing
import json
from pathlib import Path
import runpy
import sqlite3
import unittest

ROOT = Path(__file__).resolve().parents[2]
KB = ROOT / 'kb' / 'ontology-engineering'
IMPORTER = runpy.run_path(str(ROOT / 'src' / 'ontology-engineering' / 'oops' / 'pitfall_records.py'))
PAGE = 'OC-S035.html'


class CatalogueAnnotations(unittest.TestCase):
    def setUp(self):
        self.catalogue = json.loads((KB / 'oops_catalogue.json').read_text(encoding='utf-8'))

    def test_badges_and_citation_markers_match_the_page_entries(self):
        with closing(sqlite3.connect(f"file:{KB / 'ontology.sqlite3'}?mode=ro", uri=True)) as db:
            passages = dict(db.execute(
                "SELECT m.entity_id, m.passage_id FROM kb_meaning m JOIN src_source_passage p USING(passage_id) "
                "WHERE m.entity_id LIKE 'oc:OOPSPitfall%' AND p.section_id='sec:OC-S035'"))
        bindings = {p['id']: passages[IMPORTER['entity_id'](p['id'])] for p in self.catalogue['pitfalls']}
        data = IMPORTER['annotations'](self.catalogue, bindings)
        rows = {tuple(f['triple']): f for f in data['facts']}
        self.assertEqual(len(rows), len(data['facts']))
        self.assertEqual({e['entity_id'] for e in data['entities']}, {t[1] for t in rows})
        for pitfall in self.catalogue['pitfalls']:
            subject = IMPORTER['entity_id'](pitfall['id'])
            with self.subTest(pitfall=pitfall['id']):
                entry = {k[1:]: v for k, v in rows.items() if k[0] == subject}
                self.assertEqual({f['passage_id'] for f in entry.values()}, {passages[subject]})
                self.assertEqual([o for p, o in entry if p == 'oc:oopsImportance'], [pitfall['importance'].title()])
                self.assertEqual({o for p, o in entry if p == 'oc:oopsCitationMarker'},
                                 {f"[{ref['ref']}]" for ref in pitfall['references']})
                for (field, _), fact in entry.items():
                    key = 'importance' if field == 'oc:oopsImportance' else 'description'
                    line = pitfall['locators'][PAGE][key]['line']
                    self.assertEqual(fact['annotations']['catalogue_locator'], f'{PAGE}:{line}')
        examples = {(predicate, value) for subject, predicate, value in rows if subject.endswith('P08')}
        self.assertIn(('oc:oopsLabelExample', 'skos:prefLabel'), examples)
        self.assertNotIn(('oc:oopsDefinitionExample', 'skos:prefLabel'), examples)
        self.assertIn(('oc:oopsDefinitionExample', 'dc:description'), examples)
        self.assertIn(('oc:OOPSPitfallP36', 'oc:oopsFileExtension', '.rdfxml'), rows)
        self.assertIn(('oc:OOPSPitfallP01', 'oc:oopsElementKind', 'object property'), rows)

    def test_import_keeps_missing_and_conflicting_levels_unknown(self):
        entries = self.catalogue['pitfalls'][:4]
        self.catalogue['pitfalls'] = entries
        text, mapping = [], {}
        for pitfall in entries:
            locator = f'#/texts/{len(text)}'
            mapping[locator] = 'passage-' + pitfall['id']
            text.extend([dict(label='section_header', text=pitfall['id'] + '. ' + pitfall['title']),
                         dict(label='text', text=pitfall['texts'][PAGE]['description'])])
        load = IMPORTER['records']
        original = load(self.catalogue, {'texts': text}, mapping)[0]
        self.assertEqual(original, load(deepcopy(self.catalogue), {'texts': text}, mapping)[0])
        entries[0]['importance'] = None
        entries[1]['importance_conflict'] = {PAGE: 'MINOR', 'other': 'IMPORTANT'}
        entries[2]['locators'][PAGE].pop('importance')
        updated, items, missing = load(self.catalogue, {'texts': text}, mapping)
        self.assertEqual(len(items['items']), 4)
        self.assertEqual(missing, [])
        self.assertEqual([f['triple'] for f in updated['facts'] if f['triple'][1] == 'oc:oopsImportance'],
                         [['oc:OOPSPitfallP04', 'oc:oopsImportance', 'Minor']])
        self.assertTrue(any(f['triple'][1] == 'oc:oopsElementKind' for f in updated['facts']))
        text[-1]['text'] = 'Different description'
        updated, _, missing = load(self.catalogue, {'texts': text}, mapping)
        self.assertEqual(missing, ['P04'])
        self.assertFalse(any(f['triple'][0] == 'oc:OOPSPitfallP04' for f in updated['facts']))


if __name__ == '__main__':
    unittest.main()

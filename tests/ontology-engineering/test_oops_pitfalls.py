"""Test of the ontology engineering knowledge base: the OOPS! (OntOlogy Pitfall Scanner) pitfalls as entities.

The test reads tracked files only: kb/ontology-engineering/oops_catalogue.json and
kb/ontology-engineering/ontology.sqlite3 (read-only)."""
import json
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / 'kb' / 'ontology-engineering' / 'oops_catalogue.json'
DB = ROOT / 'kb' / 'ontology-engineering' / 'ontology.sqlite3'


class OopsPitfallEntityTests(unittest.TestCase):
    def test_each_pitfall_is_an_entity_with_a_cited_definition(self):
        """One entity per pitfall of the catalogue. Each entity has a meaning whose definition is the page text of the
        pitfall and cites a passage of the catalogue page OC-S035, and a canonical form with the title."""
        catalogue = json.loads(CATALOGUE.read_text(encoding='utf-8'))
        db = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        try:
            rows = db.execute(
                "SELECT e.entity_id, e.kind, m.definition, m.authority, m.passage_id, d.document_id, f.written_form "
                "FROM kb_entity e JOIN kb_meaning m ON m.entity_id=e.entity_id "
                "LEFT JOIN src_source_passage p ON p.passage_id=m.passage_id "
                "LEFT JOIN document_section s ON s.section_id=p.section_id "
                "LEFT JOIN document_edition d ON d.edition_id=s.edition_id "
                "LEFT JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id AND mf.form_type='canonical' "
                "LEFT JOIN kb_lexical_form f ON f.form_id=mf.form_id "
                "WHERE e.entity_id LIKE 'oc:OOPSPitfall%'").fetchall()
        finally:
            db.close()
        pitfalls = {p['id']: p for p in catalogue['pitfalls']}
        stored = {}
        for entity_id, kind, definition, authority, passage_id, document_id, title in rows:
            stored.setdefault(entity_id, []).append((kind, definition, authority, passage_id, document_id, title))
        self.assertEqual(sorted(stored), sorted(f'oc:OOPSPitfall{pid}' for pid in pitfalls))
        for pid, pitfall in pitfalls.items():
            page = pitfall['texts']['OC-S035.html']
            with self.subTest(pitfall=pid):
                self.assertEqual(stored[f'oc:OOPSPitfall{pid}'],
                                 [('concept', page['description'], 'domain_passage',
                                   stored[f'oc:OOPSPitfall{pid}'][0][3], 'doc:OC-S035', page['title'])])
                self.assertTrue(stored[f'oc:OOPSPitfall{pid}'][0][3].startswith('psg:OC-S035:'))
        # Each pitfall cites its own passage: 41 distinct passage IDs, and the passage ordinals follow the pitfall
        # order P01 to P41.
        cited = [stored[f'oc:OOPSPitfall{pid}'][0][3] for pid in sorted(pitfalls)]
        self.assertEqual(len(set(cited)), len(pitfalls))
        ordinals = [int(passage_id.rsplit(':', 1)[1]) for passage_id in cited]
        self.assertEqual(ordinals, sorted(ordinals))


if __name__ == '__main__':
    unittest.main()

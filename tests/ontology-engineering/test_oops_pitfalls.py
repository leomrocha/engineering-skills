"""Tests of the ontology engineering knowledge base: the OOPS! (OntOlogy Pitfall Scanner) pitfalls as entities, and
the script src/ontology-engineering/oops/pitfall_records.py that writes their records.

The tests read tracked files only: kb/ontology-engineering/oops_catalogue.json and
kb/ontology-engineering/ontology.sqlite3 (read-only). The script test writes its fixtures into a temporary folder:
a catalogue, a DoclingDocument extraction and a database with the passage tables. The fixtures are no copies of
source documents."""
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / 'kb' / 'ontology-engineering' / 'oops_catalogue.json'
DB = ROOT / 'kb' / 'ontology-engineering' / 'ontology.sqlite3'
SCRIPT = ROOT / 'src' / 'ontology-engineering' / 'oops' / 'pitfall_records.py'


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


def fixture_pitfall(pid, title, description, line):
    """One pitfall of a fixture catalogue, with the page text and the line of the page description."""
    return {'id': pid, 'title': title, 'description': description,
            'texts': {'OC-S035.html': {'title': title, 'description': description}},
            'locators': {'OC-S035.html': {'description': {'file': 'OC-S035.html', 'line': line}}}}


def fixture_header(index, text):
    return {'self_ref': f'#/texts/{index}', 'label': 'section_header', 'text': text}


def fixture_text(index, text):
    return {'self_ref': f'#/texts/{index}', 'label': 'text', 'text': text}


class PitfallRecordsScriptTests(unittest.TestCase):
    def test_script_writes_the_records_and_the_definition_list_of_fixture_pitfalls(self):
        """P01: the section of the extraction holds the definition, and a passage of the page names the section
        header; the meaning cites the passage. P02: the section text differs from the definition; the meaning cites
        the catalogue page as a reference with the line of the description. P03: no section and no passage. P04: no
        section and no line of the description; the reference locator names the page and the pitfall ID. The
        script reads only the passages of the page: a passage of another document with the locator of P01 gets no
        citation. A catalogue path that does not exist gives exit code 2 and a JSON error on stderr."""
        catalogue = {'pitfalls': [
            fixture_pitfall('P01', 'Fixture title one', 'Fixture title one: the first fixture definition.', 11),
            fixture_pitfall('P02', 'Fixture title two', 'Fixture title two: the second fixture definition.', 22),
            fixture_pitfall('P03', 'Fixture title three', 'Fixture title three: the third fixture definition.', 33),
            {'id': 'P04', 'title': 'Fixture title four', 'description': 'Fixture title four: the fourth definition.',
             'texts': {'OC-S035.html': {'title': 'Fixture title four',
                                        'description': 'Fixture title four: the fourth definition.'}}}]}
        extraction = {'schema_name': 'DoclingDocument', 'texts': [
            fixture_header(0, 'P01. Fixture title one'),
            fixture_text(1, 'Fixture  title one: the FIRST fixture'),
            fixture_text(2, 'definition.'),
            fixture_header(3, 'P02. Fixture title two'),
            fixture_text(4, 'Another text of the section.'),
            fixture_header(5, 'References'),
            fixture_text(6, 'Fixture title three: the third fixture definition.')]}
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            (work / 'catalogue.json').write_text(json.dumps(catalogue), encoding='utf-8')
            (work / 'extraction.json').write_text(json.dumps(extraction), encoding='utf-8')
            db = sqlite3.connect(work / 'passages.sqlite3')
            db.executescript(
                "CREATE TABLE document_edition(edition_id TEXT PRIMARY KEY, document_id TEXT);"
                "CREATE TABLE document_section(section_id TEXT PRIMARY KEY, edition_id TEXT);"
                "CREATE TABLE src_source_passage(passage_id TEXT PRIMARY KEY, section_id TEXT, locator TEXT);"
                "INSERT INTO document_edition VALUES ('ed:OC-S035', 'doc:OC-S035'), ('ed:OTHER', 'doc:OTHER');"
                "INSERT INTO document_section VALUES ('sec:OC-S035:1', 'ed:OC-S035'), ('sec:OTHER:1', 'ed:OTHER');"
                "INSERT INTO src_source_passage VALUES "
                "('psg:OC-S035:0002', 'sec:OC-S035:1', '#/texts/0'), "
                "('psg:OC-S035:0003', 'sec:OC-S035:1', '#/texts/3'), "
                "('psg:AAA:0001', 'sec:OTHER:1', '#/texts/0');")
            db.commit()
            db.close()
            before = (work / 'passages.sqlite3').read_bytes()
            run = subprocess.run(
                [sys.executable, '-B', str(SCRIPT), '--catalogue', str(work / 'catalogue.json'),
                 '--extraction', str(work / 'extraction.json'), '--db', str(work / 'passages.sqlite3'),
                 '--out', str(work / 'records.json'), '--list-out', str(work / 'list.json')],
                capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            summary = json.loads(run.stdout)
            records = json.loads((work / 'records.json').read_text(encoding='utf-8'))
            definition_list = json.loads((work / 'list.json').read_text(encoding='utf-8'))
            self.assertEqual((work / 'passages.sqlite3').read_bytes(), before)
            missing = subprocess.run([sys.executable, '-B', str(SCRIPT), '--catalogue', str(work / 'catalogue.json')],
                                     capture_output=True, text=True)
            absent = subprocess.run(
                [sys.executable, '-B', str(SCRIPT), '--catalogue', str(work / 'absent.json'),
                 '--extraction', str(work / 'extraction.json'), '--db', str(work / 'passages.sqlite3'),
                 '--out', str(work / 'absent-records.json'), '--list-out', str(work / 'absent-list.json')],
                capture_output=True, text=True)
            absent_outputs = [(work / name).exists() for name in ('absent-records.json', 'absent-list.json')]
        self.assertEqual((summary['pitfalls'], summary['without_passage']), (4, ['P02', 'P03', 'P04']))
        self.assertEqual(records['entities'], [{'entity_id': f'oc:OOPSPitfall{pid}', 'kind': 'concept'}
                                               for pid in ('P01', 'P02', 'P03', 'P04')])
        meanings = {m['entity_id']: m for m in records['meanings']}
        self.assertEqual(meanings['oc:OOPSPitfallP01'],
                         {'meaning_id': 'm-oc-oops-pitfall-p01-1', 'entity_id': 'oc:OOPSPitfallP01',
                          'domain_id': 'ontology-engineering',
                          'definition': 'Fixture title one: the first fixture definition.',
                          'authority': 'domain_passage', 'passage_id': 'psg:OC-S035:0002'})
        reference = {'authority': 'domain_reference', 'reference_title': 'OOPS! pitfall catalogue',
                     'reference_uri': 'https://oops.linkeddata.es/catalogue.jsp', 'reference_edition': 'ed:OC-S035'}
        for pid, locator in (('P02', 'OC-S035.html:22'), ('P03', 'OC-S035.html:33'), ('P04', 'OC-S035.html P04')):
            with self.subTest(pitfall=pid):
                meaning = meanings[f'oc:OOPSPitfall{pid}']
                self.assertNotIn('passage_id', meaning)
                self.assertEqual({k: meaning[k] for k in reference}, reference)
                self.assertEqual(meaning['reference_locator'], locator)
        forms = {f['meaning_id']: f for f in records['forms']}
        self.assertEqual(forms['m-oc-oops-pitfall-p01-1'],
                         {'meaning_id': 'm-oc-oops-pitfall-p01-1', 'written_form': 'Fixture title one',
                          'language': 'en', 'form_type': 'canonical', 'passage_id': 'psg:OC-S035:0002'})
        self.assertNotIn('passage_id', forms['m-oc-oops-pitfall-p02-1'])
        self.assertEqual(definition_list, {'source': 'doc:OC-S035', 'items': [
            {'item_id': pid, 'entity_id': f'oc:OOPSPitfall{pid}', 'term': f'Fixture title {word}'}
            for pid, word in (('P01', 'one'), ('P02', 'two'), ('P03', 'three'), ('P04', 'four'))]})
        # Each option is required: the script has no default path.
        self.assertEqual(missing.returncode, 2)
        self.assertIn('--extraction', missing.stderr)
        # A missing input file: exit code 2, one JSON object with the key error on stderr, and no output file.
        self.assertEqual(absent.returncode, 2, absent.stderr)
        self.assertIn('absent.json', json.loads(absent.stderr)['error'])
        self.assertEqual(absent_outputs, [False, False])


if __name__ == '__main__':
    unittest.main()

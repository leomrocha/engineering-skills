"""Tests of src/ontology-engineering/oops/: the scripts extract_oops.py and catalogue.py, and the tracked catalogue
kb/ontology-engineering/oops_catalogue.json.

The tests read tracked files only. The scripts run on the test fixtures of fixtures/oops/: small files in the form of
the OOPS! (OntOlogy Pitfall Scanner) page, Java and JSP files. The fixtures are no copies of source documents."""
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / 'kb' / 'ontology-engineering' / 'oops_catalogue.json'
SCRIPTS = ROOT / 'src' / 'ontology-engineering' / 'oops'
EXTRACT = SCRIPTS / 'extract_oops.py'
SCRIPT = SCRIPTS / 'catalogue.py'
FIXTURES = Path(__file__).resolve().parent / 'fixtures' / 'oops'


def load_script():
    spec = importlib.util.spec_from_file_location('oops_catalogue', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_scripts(work, extraction_date='2026-12-11'):
    """Run extract_oops.py and catalogue.py on the fixtures. Returns (pitfalls.json, catalogue.json) as objects."""
    pitfalls = Path(work) / 'pitfalls.json'
    out = Path(work) / 'catalogue.json'
    subprocess.run([sys.executable, '-B', str(EXTRACT), '--sources', str(FIXTURES), '--out', str(pitfalls)],
                   check=True, capture_output=True, text=True)
    subprocess.run([sys.executable, '-B', str(SCRIPT), '--html', str(FIXTURES / 'OC-S035.html'),
                    '--pitfalls', str(pitfalls), '--extraction-date', extraction_date, '--out', str(out)],
                   check=True, capture_output=True, text=True)
    return (json.loads(pitfalls.read_text(encoding='utf-8')), json.loads(out.read_text(encoding='utf-8')))


class CatalogueBuildTest(unittest.TestCase):
    def test_scripts_build_the_catalogue_of_the_fixture_files(self):
        with tempfile.TemporaryDirectory() as work:
            pitfalls, catalogue = run_scripts(work)
        self.assertEqual([p['id'] for p in pitfalls['pitfalls']], ['P02', 'P03'])
        self.assertEqual([(c['id'], c['parent']) for c in pitfalls['categories']],
                         [('N1', None), ('N2', 'N1'), ('S1', None)])
        records = {p['id']: p for p in catalogue['pitfalls']}
        self.assertEqual(sorted(records), ['P01', 'P02', 'P03'])
        self.assertEqual(records['P01']['source_files'], ['OC-S035.html'])
        self.assertEqual((records['P01']['title'], records['P01']['importance']), ('Fixture title one', 'CRITICAL'))
        self.assertEqual([r['ref'] for r in records['P01']['references']], [1])
        self.assertEqual(records['P02']['categories'], ['N1', 'N2'])
        self.assertEqual(records['P02']['importance_conflict'],
                         {'OC-S035.html': 'MINOR', 'OC-S035-oops-CheckersCatalogue.java': 'IMPORTANT'})
        self.assertEqual(records['P03']['source_files'],
                         ['OC-S035-oops-CheckersCatalogue.java', 'OC-S035-oops-catalogue.jsp'])
        self.assertEqual([(r['ref'], r['authors_year']) for r in catalogue['html_references']],
                         [(1, 'Author A (2010)')])
        self.assertEqual(catalogue['checks']['ids_in_html_only'], ['P01'])
        self.assertEqual(catalogue['checks']['ids_in_java_only'], ['P03'])
        self.assertEqual(catalogue['header']['extraction_date'], '2026-12-11')
        self.assertEqual(catalogue['generated_by'], 'src/ontology-engineering/oops/catalogue.py')
        extract_input = next(i for i in catalogue['inputs'] if i['role'] == load_script().ROLE_EXTRACT)
        self.assertEqual(extract_input['sha256'], hashlib.sha256(EXTRACT.read_bytes()).hexdigest())

    def test_tracked_file_names_its_script_and_input_roles(self):
        tracked = json.loads(CATALOGUE.read_text(encoding='utf-8'))
        self.assertEqual(tracked['generated_by'], 'src/ontology-engineering/oops/catalogue.py')
        self.assertEqual(tracked['header']['extraction_scripts'],
                         ['src/ontology-engineering/oops/extract_oops.py',
                          'src/ontology-engineering/oops/catalogue.py'])
        for item in tracked['inputs']:
            self.assertEqual(sorted(item), ['name', 'role', 'sha256'])
            self.assertTrue(item['role'])
        script = load_script()
        recorded = script.RECORDED_INPUTS
        self.assertEqual(tracked['inputs'][-len(recorded):], recorded)
        extract_input = next(i for i in tracked['inputs'] if i['role'] == script.ROLE_EXTRACT)
        self.assertEqual(extract_input['sha256'], hashlib.sha256(EXTRACT.read_bytes()).hexdigest())


class HeaderTest(unittest.TestCase):
    def test_header_sorts_pitfalls_by_licence_evidence(self):
        script = load_script()
        pitfalls = [{'id': 'P01', 'source_files': ['OC-S035.html', 'OC-S035-oops-CheckersCatalogue.java']},
                    {'id': 'P02', 'source_files': ['OC-S035.html']}]
        header = script.header(pitfalls, '2026-12-10')
        evidence = header['licence_evidence']
        self.assertEqual(evidence['pitfalls_with_text_in_a_file_with_an_apache_2_0_header'], ['P01'])
        self.assertEqual(evidence['pitfalls_with_text_in_the_page_only'], ['P02'])
        self.assertEqual(header['extraction_date'], '2026-12-10')
        self.assertEqual(list(header)[:7], ['source', 'archive_url', 'title', 'description', 'provenance_document',
                                            'wayback_machine', 'extraction_scripts'])

    def test_extraction_date_rejects_other_formats(self):
        script = load_script()
        self.assertEqual(script.iso_date('2026-12-10'), '2026-12-10')
        with self.assertRaises(ValueError):
            script.iso_date('10.12.2026')


if __name__ == '__main__':
    unittest.main()

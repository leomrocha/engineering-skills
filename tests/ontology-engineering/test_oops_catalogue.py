"""Tests of tools/oops/catalogue.py: a run of the script reproduces kb/ontology-engineering/oops_catalogue.json.

The run reads the OOPS! (OntOlogy Pitfall Scanner) source files from the folder that the environment variable
ENGINEERING_SKILLS_SOURCES names. Without the variable, the test reads the source folder of the repository."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = ROOT / 'kb' / 'ontology-engineering' / 'oops_catalogue.json'
EXTRACT = ROOT / 'tools' / 'oops' / 'extract_oops.py'
SCRIPT = ROOT / 'tools' / 'oops' / 'catalogue.py'
SOURCES = Path(os.environ.get('ENGINEERING_SKILLS_SOURCES', ROOT / '_local' / 'sources'))
SOURCE_FILES = ('OC-S035.html', 'OC-S035-oops-CheckersCatalogue.java', 'OC-S035-oops-PitfallCategory.java',
                'OC-S035-oops-catalogue.jsp')


def load_script():
    spec = importlib.util.spec_from_file_location('oops_catalogue', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CatalogueReproductionTest(unittest.TestCase):
    def test_script_output_equals_tracked_file(self):
        missing = [name for name in SOURCE_FILES if not (SOURCES / name).is_file()]
        self.assertEqual(missing, [], 'source files missing in %s; set ENGINEERING_SKILLS_SOURCES' % SOURCES)
        tracked = json.loads(CATALOGUE.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as work:
            pitfalls = Path(work) / 'pitfalls.json'
            out = Path(work) / 'catalogue.json'
            subprocess.run([sys.executable, '-B', str(EXTRACT), '--sources', str(SOURCES), '--out', str(pitfalls)],
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, '-B', str(SCRIPT), '--html', str(SOURCES / 'OC-S035.html'),
                            '--pitfalls', str(pitfalls),
                            '--extraction-date', tracked['header']['extraction_date'], '--out', str(out)],
                           check=True, capture_output=True, text=True)
            self.assertEqual(out.read_text(encoding='utf-8'), CATALOGUE.read_text(encoding='utf-8'))

    def test_tracked_file_names_its_script_and_input_roles(self):
        tracked = json.loads(CATALOGUE.read_text(encoding='utf-8'))
        self.assertEqual(tracked['generated_by'], 'tools/oops/catalogue.py')
        self.assertEqual(tracked['header']['extraction_scripts'],
                         ['tools/oops/extract_oops.py', 'tools/oops/catalogue.py'])
        for item in tracked['inputs']:
            self.assertEqual(sorted(item), ['name', 'role', 'sha256'])
            self.assertTrue(item['role'])
        recorded = load_script().RECORDED_INPUTS
        self.assertEqual(tracked['inputs'][-len(recorded):], recorded)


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

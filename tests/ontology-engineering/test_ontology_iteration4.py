"""Command gate with the checks file of the ontology KB: kb/ontology-engineering/checks.json."""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kb'))
sys.path.insert(0, str(ROOT / 'tests'))

import ontology  # noqa: E402
import passages  # noqa: E402

# The generic module has the file name of this one, so it is loaded by its path under another name.
_spec = importlib.util.spec_from_file_location('generic_test_ontology_iteration4', ROOT / 'tests' / 'test_ontology_iteration4.py')
_generic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_generic)
GateFixture = _generic.GateFixture


class GateTests(GateFixture, unittest.TestCase):
    def test_the_standard_files_give_the_status_standard(self):
        (self.folder / 'checks.json').write_text((ROOT / 'kb' / 'ontology-engineering' / 'checks.json').read_text())
        passages.use_checks(None)
        options = ontology.gate(self.db, self.out, self.inputs)['checks']['options']
        self.assertEqual((options['status'], options['nonstandard']), ('STANDARD', {}))
        self.assertEqual(options['checks_file'], str((self.folder / 'checks.json').resolve()))
        self.assertEqual(options['generic_file'], str(ROOT / 'kb' / 'checks.json'))


if __name__ == '__main__':
    unittest.main()

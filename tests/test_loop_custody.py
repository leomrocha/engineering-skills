import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import loop_custody as custody


class LoopCustodyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        self.record = self.root / 'tmp' / 'proposals' / 'P-1.json'
        self.record.parent.mkdir(parents=True)
        self.patch = self.record.with_suffix('.patch')
        self.patch.write_text('--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-old\n+new\n')

    def test_patch_spelling_and_ownership(self):
        for name in (self.patch, self.patch.relative_to(self.root), self.patch.name):
            self.assertEqual(custody.sibling_patch(self.root, self.record, str(name)), self.patch)
        for name in ('/etc/passwd', '../P-1.patch', 'P-2.patch'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                custody.sibling_patch(self.root, self.record, name)
        copy = self.root / 'patch-copy'
        self.patch.rename(copy)
        self.patch.symlink_to(copy)
        with self.assertRaises(ValueError):
            custody.sibling_patch(self.root, self.record, self.patch.name)

    def test_git_destinations_and_protected_files(self):
        self.assertEqual(custody.patch_file_errors(self.root, self.patch, ['README.md']), [])
        for path in ('innocent.md', 'kb/demo/ontology.sqlite3', '.env', 'tmp/a', '_local/b', 'AGENTS.md',
                     ':(glob)*', '.git/config', 'script[*]'):
            with self.subTest(path=path):
                self.assertTrue(custody.patch_file_errors(self.root, self.patch, [path]))

    def test_valid_project_unittest_identifiers(self):
        tests = self.root / 'tests'
        tests.mkdir()
        mod = tests / 'test_example.py'
        mod.write_text('import unittest\nclass MyTests(unittest.TestCase):\n    def test_one(self): pass\n')
        for name in ('test_example', 'tests.test_example.MyTests', 'test_example.MyTests.test_one'):
            custody.validate_test_id(self.root, name)
        for name in ('-v', 'os.path.exists', 'test_missing', 'test_example.A.method', 'test_example.call'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                custody.validate_test_id(self.root, name)
        (tests / 'test_alias.py').symlink_to(mod)
        with self.assertRaises(ValueError):
            custody.validate_test_id(self.root, 'test_alias.SomeTest')

    def test_refuse_symlink_in_destination_parent(self):
        other = self.root / 'real'
        other.mkdir()
        (self.root / 'alias').symlink_to(other, target_is_directory=True)
        with self.assertRaises(ValueError):
            custody.local_path(self.root, 'alias/record.json')


if __name__ == '__main__':
    unittest.main()

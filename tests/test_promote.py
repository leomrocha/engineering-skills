"""kb/promote.py with two databases of the old schema that hold the seed of the package and one new rule version."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import relational  # noqa: E402

SEED = json.loads((ROOT / 'kb/seed.json').read_text())


class Promote(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.selection = self.dir / 'selection.json'

    def snapshot(self, name, *rules):
        path = self.dir / name
        with closing(sqlite3.connect(path)) as db:
            relational.build(db, dict(SEED, rules=SEED['rules'] + list(rules)))
        return path

    def promote(self, path, code=0):
        done = subprocess.run([sys.executable, '-B', str(ROOT / 'kb/promote.py'), str(path), str(self.selection)],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stderr[-1500:])
        return json.loads(done.stdout.splitlines()[-1]) if not code else done.stderr

    def version_2(self, *inputs):
        method = next(r for r in SEED['rules'] if r['id'] == 'method')
        return dict(method, version=2, inputs=[*method['inputs'], *inputs])

    def test_a_rule_version_with_a_new_input_is_selected_and_named(self):
        first, second = self.snapshot('a.sqlite3'), self.snapshot('b.sqlite3', self.version_2('method_approved'))
        self.assertEqual(self.promote(first)['path'], str(first))
        reply = self.promote(second)
        self.assertEqual(reply['path'], str(second))
        changed = {row['rule']: row for row in reply['changed_rules']}
        self.assertEqual(changed['method'], dict(rule='method', version_before=1, version_after=2, new_inputs=['method_approved'],
                                                 result_before='PASS', result_after='UNKNOWN',
                                                 inputs_without_a_value=['method_approved']))
        # A rule that reads the conclusion of the changed rule is named too, with its own version.
        self.assertEqual((changed['trace']['version_before'], changed['trace']['new_inputs']), (1, []))
        selected = json.loads(self.selection.read_text())
        self.assertEqual((selected['current']['path'], selected['previous']['path']), (str(second), str(first)))

    def test_a_rule_version_with_equal_results_is_not_named(self):
        self.promote(self.snapshot('a.sqlite3'))
        self.assertNotIn('changed_rules', self.promote(self.snapshot('b.sqlite3', self.version_2())))

    def test_a_first_snapshot_and_the_same_snapshot_again(self):
        first = self.snapshot('a.sqlite3')
        for _ in range(2):
            self.assertEqual(sorted(self.promote(first)), ['path', 'sha256'])

    def test_a_snapshot_without_an_earlier_record_is_refused(self):
        self.promote(self.snapshot('b.sqlite3', self.version_2('method_approved')))
        before = self.selection.read_text()
        self.assertIn('loses or replaces', self.promote(self.snapshot('a.sqlite3'), code=1))
        self.assertEqual(self.selection.read_text(), before)


if __name__ == '__main__':
    unittest.main()

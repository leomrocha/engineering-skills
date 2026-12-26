"""The gap list of a knowledge base (kb/gaps.py) and the failing questions in an iteration file."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import gaps
import ontology
import reasoning

ENTRY = dict(name='demo', kb='kb/demo', db='kb/demo/demo.sqlite3', build_out='out', loop_dir='loop', staging=None)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf-8')


class GapTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()

    def measure(self, step, questions, tests=(), iteration=1):
        folder = self.root / 'loop' / f'iteration-{iteration}' / step
        write(folder / 'measures.json', dict(tests=dict(failed=[['failure', name] for name in tests])))
        write(folder / 'defects/source.cq.json', dict(lists=dict(not_passed=[[name, 'FAIL'] for name in questions])))

    def database(self, script=''):
        path = self.root / ENTRY['db']
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(ontology.open_db(path, 'init')) as db:
            ontology.migrate(db)
            db.commit()
        with closing(sqlite3.connect(path)) as db:
            db.executescript(script)
        return path

    def groups(self):
        return gaps.gaps(self.root, ENTRY)['groups']

    def test_newest_measure_counts_and_questions_come_first(self):
        self.database()
        self.measure('measure', ['Q1', 'Q2', 'Q3'], iteration=9)
        self.measure('measure', ['Q9'], iteration=10)
        self.measure('measure-after', ['Q2'], ['test_a.Case.test_x', 'test_a.Case.test_y'], iteration=10)
        write(self.root / 'loop/findings.jsonl', '\n'.join(json.dumps(dict(check=check, item=item, status=status)) for check, item, status in (
            ('source.closure.x', 'a', 'open'), ('source.closure.x', 'd', 'not fixed'), ('source.closure.x', 'b', 'reopened'), ('source.closure.x', 'c', 'closed'),
            ('source.cq.not_passed', 'Q2', 'open'))))
        groups = self.groups()
        self.assertEqual((groups[0]['kind'], groups[0]['items'], groups[0]['measure']),
                         ('failing_question', ['Q2'], 'iteration-10/measure-after'))
        found = {row['kind']: row for row in groups}
        self.assertEqual((found['failing_test']['count'], found['failing_test']['items']), (2, ['test_a']))
        self.assertEqual((found['open_finding']['count'], found['open_finding']['items']), (3, ['a', 'd', 'b']))
        self.assertEqual(found['stale_reasoning']['items'], ['no reasoning run'])
        self.assertTrue(all(row['closed_by'] for row in groups))

    def test_reasoning_run_with_the_present_rules_is_no_gap(self):
        path = self.database()
        with closing(ontology.open_db(path)) as db:
            reasoning.reason(db, '2026-12-24')
        self.assertEqual(self.groups(), [])

    def test_each_group_names_every_item(self):
        self.database()
        self.measure('measure', [f'Q{number:03}' for number in range(120)])
        write(self.root / 'loop/findings.jsonl', '\n'.join(
            json.dumps(dict(check='source.closure.x', item=f'i{number}', status='open')) for number in range(30)))
        found = {row['kind']: row for row in self.groups()}
        for kind, count in (('failing_question', 120), ('open_finding', 30)):
            self.assertEqual((found[kind]['count'], len(found[kind]['items'])), (count, count))

    def test_absent_database_and_damaged_file_are_no_empty_result(self):
        self.assertEqual([row['kind'] for row in self.groups()], ['unreadable'])
        self.database()
        write(self.root / 'loop/findings.jsonl', 'no json')
        self.assertIn('improvement loop', [row['items'][0] for row in self.groups() if row['kind'] == 'unreadable'])

    def test_bad_checks_leave_independent_findings_readable(self):
        path = self.database()
        self.measure('measure', ['Q'])
        with closing(ontology.open_db(path)) as db:
            reasoning.reason(db, '2026-12-24')
        for bad in ('{', [], 0, None):
            write(self.root / ENTRY['kb'] / 'checks.json', bad)
            kinds = {row['kind'] for row in self.groups()}
            self.assertTrue({'unreadable','failing_question'} <= kinds)
        for day in ('2026-12-23','2026-12-25','2027-01-01'):
            write(self.root / ENTRY['kb'] / 'checks.json', dict(as_of=day))
            self.assertIn('stale_reasoning', {row['kind'] for row in self.groups()})

    def test_command_changes_no_database(self):
        path = self.database()
        before = path.read_bytes()
        self.groups()
        self.assertEqual(path.read_bytes(), before)


class IterationFileTests(unittest.TestCase):
    def test_failing_question_becomes_an_input_and_a_target(self):
        # The command takes paths relative to the checkout. A new checkout has no work folder.
        (ROOT / 'tmp').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / 'tmp') as name:
            folder = Path(name)
            kb = folder / 'demo'
            write(kb / 'checks.json', dict(cq=dict(questions=str((kb / 'questions.md').relative_to(ROOT)))))
            write(kb / 'questions.md', '| CQ-DE-01 | a |\n| CQ-DE-02 | b |\n')
            write(kb / 'sources.jsonl', json.dumps(dict(id='S1')))
            loop = folder / 'loop'
            write(loop / 'iteration-1/measure/measures.json', dict(tests=None))
            write(loop / 'iteration-1/measure/defects/source.cq.json',
                  dict(lists=dict(not_passed=[['CQ-DE-02', 'FAIL'], ['CQ-DE-99', 'FAIL']])))
            relative = lambda path: str(path.relative_to(ROOT))
            write(folder / 'targets.json', dict(
                kbs=[dict(name='demo', kb=relative(kb), db=relative(kb / 'demo.sqlite3'), build_out=relative(folder / 'out'),
                          loop_dir=relative(loop), staging=None, files_dir='x')],
                targets=[dict(name='demo', kb='demo', domain_id=None, label='Demo')]))
            done = subprocess.run([sys.executable, '-B', 'tools/improvement-loop/iteration_file.py', str(folder / 'targets.json'), '0', 'run'],
                                  cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            entry = json.loads((loop / 'run/iteration.json').read_text(encoding='utf-8'))['iterations'][0]
            question = dict(kind='questions', ids=['CQ-DE-02'])
            self.assertIn(question, entry['input'])
            self.assertIn(question, entry['target'])


if __name__ == '__main__':
    unittest.main()

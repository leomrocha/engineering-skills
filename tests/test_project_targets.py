"""The knowledge bases of a project as targets of its improvement loop (kb/project_catalog.py project_targets), in invented projects."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))

import ontology
import project_catalog


def database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(ontology.open_db(path, 'init')) as db:
        ontology.migrate(db)
        db.commit()


class ProjectTargets(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.project = self.base / 'workshop'
        self.project.mkdir()

    def write(self, name, value):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf-8')

    def catalogue(self, entries, **data):
        self.write('catalogue.json', entries)
        self.write('.engineering-skills/data.json', dict(catalog='catalogue.json', **data))

    def found(self):
        before = sorted(str(path) for path in self.base.rglob('*'))
        reply = project_catalog.project_targets(self.project)
        self.assertEqual(sorted(str(path) for path in self.base.rglob('*')), before)
        return reply

    def names(self, reply):
        self.assertEqual([row['name'] for row in reply['kbs']], [row['name'] for row in reply['targets']])
        return [row['name'] for row in reply['kbs']], {row['name']: row['reason'] for row in reply['left_out']}

    def run_kb(self, program, *arguments, cwd=None):
        return subprocess.run([sys.executable, '-B', str(ROOT / 'kb' / program), *map(str, arguments)], cwd=cwd or self.base,
                              capture_output=True, text=True, timeout=120)

    def test_an_entry_with_a_name_of_the_package_is_left_out_with_its_reason(self):
        database(self.project / 'own.sqlite3')
        self.catalogue({'engineering': 'own.sqlite3', 'mosses': 'own.sqlite3'})
        self.assertEqual(self.names(self.found()), (['mosses'], {'engineering': 'the package owns this name'}))

    def test_three_subjects_give_one_target_each(self):
        for name in ('bearings', 'lampshades', 'mosses'):
            database(self.project / f'kb/{name}/{name}.sqlite3')
        self.write('kb/bearings/kb.json', dict(domain='bearing-seats', domain_label='Bearing seats'))
        self.write('kb/bearings/sources-staged.jsonl', {})
        self.catalogue(dict(bearings='kb/bearings/bearings.sqlite3', shades='kb/lampshades/lampshades.sqlite3'))
        reply = self.found()
        names, left = self.names(reply)
        self.assertEqual((names[:2], left), (['bearings', 'shades'], {}))
        self.assertRegex(names[2], r'^project\.mosses\.[0-9a-f]{16}$')
        self.assertEqual(reply['kbs'][0], dict(
            name='bearings', kb='kb/bearings', db='kb/bearings/bearings.sqlite3', build_out='_local/build-bearings',
            loop_dir='_local/improvement-loop/bearings', staging='kb/bearings/sources-staged.jsonl', files_dir='_local/sources/bearings'))
        self.assertEqual(reply['targets'][:2], [dict(name='bearings', kb='bearings', domain_id='bearing-seats', label='Bearing seats'),
                                                dict(name='shades', kb='shades', domain_id=None, label='shades')])

    def test_a_database_with_a_write_ahead_log_gets_no_new_file(self):
        path = self.project / 'kb/bearings/bearings.sqlite3'
        database(path)
        self.catalogue(dict(bearings='kb/bearings/bearings.sqlite3'))
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA journal_mode=wal').fetchone(), ('wal',))
        self.assertEqual(self.names(self.found()), (['bearings'], {}))
        with closing(sqlite3.connect(path)) as writer:      # another program has the file open, and its log holds the last rows
            writer.execute('CREATE TABLE note(text)')
            writer.commit()
            self.assertTrue(path.with_name(path.name + '-wal').stat().st_size)
            self.assertEqual(self.names(self.found()), (['bearings'], {}))

    def test_each_other_name_has_its_reason_and_no_foreign_file_opens(self):
        database(self.base / 'neighbour/kb/theirs.sqlite3')
        database(self.project / 'kb/own.sqlite3')
        database(self.project / 'got/copied.sqlite3')
        with closing(sqlite3.connect(self.project / 'kb/notes.sqlite3')) as db:
            db.execute('CREATE TABLE note(text)')
        (self.project / 'kb/broken.sqlite3').write_text('no database')
        (self.project / 'kb/link').symlink_to(self.base / 'neighbour/kb')
        self.catalogue({'own': 'kb/own.sqlite3', 'second': 'kb/own.sqlite3', 'theirs': '../neighbour/kb/theirs.sqlite3',
                        'linked': 'kb/link/theirs.sqlite3', 'gone': 'kb/gone.sqlite3', 'notes': 'kb/notes.sqlite3',
                        'broken': 'kb/broken.sqlite3'},
                       download_root='got', inputs=['../neighbour'])
        opened, connect = [], sqlite3.connect
        with patch.object(project_catalog.sqlite3, 'connect', side_effect=lambda name, **rest: opened.append(name) or connect(name, **rest)):
            names, left = self.names(self.found())
        self.assertEqual(names, ['own'])
        self.assertFalse([name for name in opened if 'neighbour' in name or 'theirs' in name])
        copied = next(name for name in left if name.startswith('project.copied.'))
        for name, words in {'second': 'the name own gives the same file', 'theirs': 'another project owns the file', 'linked': 'another project',
                            '../neighbour': 'another project', 'gone': 'absent', 'notes': 'no ontology tables', 'broken': 'cannot read',
                            copied: 'only downloaded'}.items():
            self.assertIn(words, left.pop(name))
        self.assertEqual(left, {})

    def test_a_project_without_a_knowledge_base_gives_empty_lists(self):
        done = self.run_kb('improve.py', '--root', self.project, 'targets')
        self.assertEqual((done.returncode, json.loads(done.stdout)), (0, dict(kbs=[], targets=[], left_out=[])), done.stderr)

    def test_a_damaged_catalogue_is_named(self):
        self.write('.engineering-skills/data.json', dict(catalog='absent.json'))
        done = self.run_kb('improve.py', '--root', self.project, 'targets')
        self.assertEqual(done.returncode, 2)
        self.assertIn('absent.json is absent', done.stderr)
        self.assertEqual(self.run_kb('gaps.py', '--project', self.project).returncode, 2)

    def test_the_gap_list_reads_the_knowledge_bases_of_the_project(self):
        for name in ('bearings', 'mosses'):
            database(self.project / f'kb/{name}/{name}.sqlite3')
        self.catalogue(dict(bearings='kb/bearings/bearings.sqlite3', mosses='kb/mosses/mosses.sqlite3', gone='kb/gone.sqlite3'))
        measure = self.project / '_local/improvement-loop/mosses/iteration-1/measure'
        self.write(str(measure / 'measures.json'), dict(tests=None))
        self.write(str(measure / 'defects/source.cq.json'), dict(lists=dict(not_passed=[['CQ-M-1', 'FAIL']])))
        for cwd in (self.base, self.project):
            done = self.run_kb('gaps.py', '--project', os.path.relpath(self.project, cwd), cwd=cwd)
            self.assertEqual(done.returncode, 0, done.stderr)
            rows = {row['kb']: [group['kind'] for group in row['groups']] for row in json.loads(done.stdout)}
            self.assertEqual(rows, dict(bearings=['stale_reasoning'], mosses=['failing_question', 'stale_reasoning']))
        one = json.loads(self.run_kb('gaps.py', '--project', self.project, '--kb', 'mosses', '--limit', 1).stdout)
        self.assertEqual([(row['kb'], len(row['groups']), row['not_listed']) for row in one], [('mosses', 1, 1)])
        gone = self.run_kb('gaps.py', '--project', self.project, '--kb', 'gone')
        self.assertEqual(gone.returncode, 2)
        self.assertIn('the file is absent', gone.stderr)
        self.assertEqual(self.run_kb('gaps.py', 'targets.json', '--project', self.project).returncode, 2)


if __name__ == '__main__':
    unittest.main()

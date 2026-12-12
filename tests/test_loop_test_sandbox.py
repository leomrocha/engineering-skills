"""Isolation checks for the opt-in Python improvement-loop test runner."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KB = Path(__file__).resolve().parents[1] / 'kb'
sys.path.insert(0, str(KB))
import improve
import loop_sandbox as sandbox


class TestSandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tree = self.root / 'tree'
        (self.tree / 'tests').mkdir(parents=True)
        (self.tree / '.git').mkdir()
        self.test_id = 'test_sample.Marker.test_example'
        self.marker = self.root / 'host-marker'
        self.output = self.root / 'result'
        # A host execution would create the marker while importing the test module.
        (self.tree / 'tests/test_sample.py').write_text(
            'from pathlib import Path\nimport unittest\n'
            f'Path({str(self.marker)!r}).write_text("imported")\n'
            'class Marker(unittest.TestCase):\n    def test_example(self):\n        pass\n')

    def test_missing_executable_never_imports_proposal(self):
        with mock.patch.object(sandbox, 'BWRAP', self.root/'absent'), mock.patch.dict(
                os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1'):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertEqual((result['sandbox_unavailable'], result['returncode'], result['ran']), (True, 126, 0))
        self.assertFalse(result['passed'])
        self.assertIn('missing executable', self.output.read_text())
        self.assertFalse(self.marker.exists())

    def test_this_hosts_namespace_probe(self):
        try:
            sandbox.available()
        except sandbox.SandboxUnavailable:
            with mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1'):
                result = improve.run_tests(self.tree, [self.test_id], self.output)
            self.assertTrue(result['sandbox_unavailable'])
            self.assertEqual(result['ran'], 0)
        else:
            # The project runtime can still refuse a sibling environment. A running
            # sandbox hides the host destination even when a test attempts to use it.
            with mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1'):
                result = improve.run_tests(self.tree, [self.test_id], self.output)
            self.assertFalse(result['passed'])
        self.assertFalse(self.marker.exists())

    def test_fixed_command_has_private_runtime_and_no_inherited_environment(self):
        base = Path(sys.base_prefix).resolve()
        with mock.patch.object(sandbox.sysconfig, 'get_path', return_value=str(base/'lib/site-packages')):
            argv = sandbox.command(['/usr/bin/bwrap'], self.tree, [self.test_id], False)
        self.assertIn('--remount-ro', argv)
        self.assertEqual(argv[argv.index('--bind')+1:argv.index('--bind')+3], [str(self.tree), '/trial'])
        self.assertEqual(argv[-1], self.test_id)
        with mock.patch.object(sandbox.subprocess, 'run') as runner:
            sandbox.invoke(argv)
        self.assertEqual(runner.call_args.kwargs['env'], sandbox.CLEAN_ENV)
        self.assertEqual(runner.call_args.kwargs['cwd'], '/')
        self.assertNotIn('shell', runner.call_args.kwargs)
        with mock.patch.object(sandbox, 'BWRAP', Path('/usr/bin/true')):
            self.assertTrue({'--clearenv','--unshare-pid','--unshare-user','--unshare-net',
                             '--disable-userns','--new-session','--cap-drop'} <= set(sandbox.namespace_args()))

    def test_snapshot_excludes_ignored_private_and_sqlite_files(self):
        repo = self.root/'source'
        repo.mkdir()
        subprocess.run(['git','init','-q',str(repo)], check=True)
        for name in ('tests/test_snapshot.py','kb/demo/ontology.sqlite3','.env','.netrc',
                     '_local/held-out/questions.sql','tmp/state.json','credentials.json','notes_private'):
            p = repo/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('sample')
        (repo/'.gitignore').write_text('notes_private\n')
        subprocess.run(['git','-C',str(repo),'add','.'], check=True)
        with sandbox.current_tree(repo) as tree:
            paths = sorted(str(p.relative_to(tree)) for p in tree.rglob('*') if p.is_file())
            self.assertEqual(paths, ['.gitignore', 'tests/test_snapshot.py'])
        self.assertTrue((repo/'kb/demo/ontology.sqlite3').is_file())

    def test_real_case_runs_normally_outside_launcher(self):
        with mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='0'):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertTrue(result['passed'])
        self.assertEqual(result['ran'], 1)
        self.assertTrue(self.marker.exists())

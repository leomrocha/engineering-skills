"""Durability and custody tests for the local workflow runner."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools/improvement-loop'))
from launcher_dispatch import Context, DispatchError, Paused, ROLE_LIMIT, Waiting


class DispatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        self.dir = self.root / 'tmp/improvement-loop/dispatch/round-1-L1'
        self.argv = ['uv', 'run', 'python', '-B', 'tools/improvement-loop/targets.py',
                     'check', 'tools/improvement-loop/targets.json']
        self.script = self.root / self.argv[4]
        self.script.parent.mkdir(parents=True)
        self.script.touch()
        for name in ('targets.json', 'run-config.json'):
            (self.script.parent / name).write_text('{}')

    def ctx(self, state=None):
        return Context(self.root, state or self.dir)

    def request(self, ctx, identifier='read'):
        with self.assertRaises(Waiting) as pause:
            ctx.call(identifier, 'level-3', 'Read the assigned input.', {'count': int})
        return json.loads(pause.exception.request.read_text())

    def test_resume_uses_identical_request_and_response(self):
        with self.ctx() as ctx:
            req = self.request(ctx)
            self.assertEqual(self.request(ctx), req)
            ctx.claim(req['id'])
        with self.ctx() as ctx:
            with self.assertRaisesRegex(DispatchError, 'already claimed'):
                ctx.claim(req['id'])
            ctx.submit(req['id'], req['fingerprint'], {'count': 1})
            ctx.submit(req['id'], req['fingerprint'], {'count': 1})
            with self.assertRaisesRegex(DispatchError, 'replace'):
                ctx.submit(req['id'], req['fingerprint'], {'count': 2})
            self.assertEqual(ctx.call(req['id'], req['role'], req['brief'], {'count': int}), {'count': 1})

    def test_invalid_response_cannot_complete_request(self):
        with self.ctx() as ctx:
            req = self.request(ctx)
            with self.assertRaisesRegex(DispatchError, 'claimed'):
                ctx.submit(req['id'], req['fingerprint'], {'count': 1})
            ctx.claim(req['id'])
            for result in ({}, {'count': False}, {'count': 0, 'command': 'git push'}):
                with self.subTest(result=result), self.assertRaises(DispatchError):
                    ctx.submit(req['id'], req['fingerprint'], result)
            with self.assertRaisesRegex(DispatchError, 'claimed'):
                ctx.submit(req['id'], '0'*64, {'count': 1})
            (self.dir / 'responses/read.json').write_text('{')
            with self.assertRaisesRegex(DispatchError, 'malformed'):
                ctx.call(req['id'], req['role'], req['brief'], {'count': int})

    def test_role_limit_and_changed_brief(self):
        with self.ctx() as ctx:
            self.request(ctx)
            with self.assertRaisesRegex(DispatchError, 'changed'):
                ctx.call('read', 'level-3', 'Changed task', {'count': int})
            with mock.patch.dict(ROLE_LIMIT, {'level-3': 1}):
                with self.assertRaisesRegex(DispatchError, 'limit'):
                    ctx.call('another', 'level-3', 'Read only', {'count': int})

    def test_fixed_result_is_reused(self):
        with self.ctx() as ctx:
            result = subprocess.CompletedProcess(self.argv, 0, '{"ok":true}\n', '')
            with mock.patch('launcher_dispatch.subprocess.run', return_value=result) as run:
                self.assertEqual(ctx.fixed('count', self.argv), {'ok': True})
                self.assertEqual(ctx.fixed('count', self.argv), {'ok': True})
                run.assert_called_once()

    def test_helper_and_target_bytes_are_pinned_across_pause(self):
        with self.ctx() as ctx:
            self.request(ctx)
        for path in (self.script, self.script.parent/'targets.json', self.script.parent/'run-config.json'):
            saved = path.read_bytes()
            path.write_bytes(saved + b' ')
            with self.ctx() as ctx, self.assertRaisesRegex(DispatchError, 'custody changed'):
                ctx.claim('read')
            path.write_bytes(saved)
        with self.ctx() as ctx:
            ctx.claim('read')

    def test_approved_commit_advances_pins_and_replay_keeps_result(self):
        # Synthetic commit helper exercises custody with a real Git parent and blob.
        helper = self.script.parent/'launcher_phase_git.py'
        helper.write_text(
            "from pathlib import Path\nimport subprocess,json\n"
            "p=Path('tools/improvement-loop/targets.py')\np.write_text('# approved change\\n')\n"
            "subprocess.run(['git','commit','-qm','fixture approval','--',str(p)],check=True)\n"
            "head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()\n"
            "print(json.dumps(dict(committed=True, hash=head)))\n")
        for args in (['config','user.name','Fixture'],['config','user.email','fixture@example.invalid'],
                     ['add','tools'],['commit','-qm','fixture baseline']):
            subprocess.run(['git',*args],cwd=self.root,check=True)
        argv = ['uv','run','python','-B','tools/improvement-loop/launcher_phase_git.py','commit','1','1','1']
        with self.ctx() as ctx, mock.patch.dict('os.environ', UV_CACHE_DIR=str(self.root/'cache')):
            result = ctx.fixed('commit-approved', argv)
            self.assertTrue(result['committed'])
        with self.ctx() as ctx:
            self.assertEqual(result, ctx.fixed('commit-approved', argv))
        # An independently modified working file receives no such authorization.
        self.script.write_text('# unreviewed\n')
        with self.ctx() as ctx, self.assertRaisesRegex(DispatchError, 'custody changed'):
            ctx.fixed('commit-approved', argv)

    def test_collection_and_iteration_files_verified_before_handoff(self):
        collection = self.root/'tmp/improvement-loop/rounds/round-1/collect.json'
        folder = self.root/'tmp/improvement-loop/loops/demo/round-1-L1-target-0'
        (self.script.parent/'targets.json').write_text(json.dumps(dict(
            targets=[dict(kb='demo')], kbs=[dict(name='demo',loop_dir='tmp/improvement-loop/loops/demo')])))
        for name in ('iteration_file', 'round_collect'):
            (self.script.parent/f'{name}.py').touch()
        for path in (collection, folder/'iteration.json', folder/'run-config.json'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{}')
        prefix = ['uv','run','python','-B']
        targets = 'tools/improvement-loop/targets.json'
        argv = prefix + ['tools/improvement-loop/iteration_file.py',targets,'0',folder.name,
                         '--add-sources','0','--pages','0','--variant','1']
        collect = prefix + ['tools/improvement-loop/round_collect.py',targets,'1']
        with self.ctx() as ctx:
            done = subprocess.CompletedProcess(argv, 0, '{}', '')
            with mock.patch('launcher_dispatch.subprocess.run', return_value=done):
                ctx.fixed('prepare', argv)
                ctx.fixed('collect', collect)
            self.request(ctx)
        for path in (collection, folder/'iteration.json', folder/'run-config.json'):
            with self.subTest(path=path.name):
                path.write_text('{"changed":true}')
                with self.ctx() as ctx, self.assertRaisesRegex(DispatchError, 'immutable helper output'):
                    ctx.claim('read')
                path.unlink()
                with self.ctx() as ctx, self.assertRaisesRegex(DispatchError, 'missing custody'):
                    ctx.claim('read')
                path.write_text('{}')

    def test_interrupted_command_stays_uncertain(self):
        with self.ctx() as ctx:
            with mock.patch('launcher_dispatch.subprocess.run', side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    ctx.fixed('count', self.argv)
        with self.ctx() as ctx:
            with mock.patch('launcher_dispatch.subprocess.run') as runner:
                with self.assertRaisesRegex(DispatchError, 'started'):
                    ctx.fixed('count', self.argv)
                runner.assert_not_called()
        with self.ctx(self.dir.parent/'other') as ctx:
            with self.assertRaisesRegex(DispatchError, 'outstanding'):
                ctx.fixed('other-count', self.argv)

    def test_stop_pauses_new_work_and_accepts_existing_claim(self):
        with self.ctx() as ctx:
            req = self.request(ctx)
            ctx.claim(req['id'])
            (self.dir / 'stop-request.json').write_text('{}')
            ctx.submit(req['id'], req['fingerprint'], {'count': 1})
            with self.assertRaises(Paused):
                ctx.call('second', 'level-3', 'Read another document.', {'count': int})
            with self.assertRaises(Paused):
                ctx.fixed('count', self.argv)
            self.assertFalse((self.dir / 'requests/second.json').exists())
            self.assertFalse((self.dir / 'operations/count.json').exists())

    def test_worktree_custody_outlives_context(self):
        with self.ctx() as ctx:
            req = self.request(ctx)
            ctx.claim(req['id'])
            with self.assertRaisesRegex(DispatchError, 'owns'):
                with self.ctx(self.dir.parent/'other'):
                    pass
        with self.ctx(self.dir.parent/'other') as ctx:
            self.request(ctx)
            with self.assertRaisesRegex(DispatchError, 'outstanding'):
                ctx.claim('read')
            with self.assertRaisesRegex(DispatchError, 'outstanding'):
                ctx.fixed('count', self.argv)
        with self.ctx() as ctx:
            ctx.submit(req['id'], req['fingerprint'], {'count': 0})
        with self.ctx(self.dir.parent/'other') as ctx:
            ctx.claim('read')

    def test_malformed_command_stays_failed_after_resume(self):
        with self.ctx() as ctx:
            with mock.patch('launcher_dispatch.subprocess.run',
                            return_value=subprocess.CompletedProcess(self.argv, 0, 'garbage', '')) as run:
                with self.assertRaisesRegex(DispatchError, 'failed'):
                    ctx.fixed('count', self.argv)
                with self.assertRaisesRegex(DispatchError, 'failed'):
                    ctx.fixed('count', self.argv)
                run.assert_called_once()

    def test_path_roles_commands_and_symlinks(self):
        with self.assertRaises(DispatchError):
            self.ctx(self.root/'kb/state')
        self.script.unlink()
        self.script.symlink_to('/bin/false')
        with self.ctx() as ctx:
            for argv in (['git', 'push'], self.argv[:-1] + ['../../.git/config'],
                         self.argv + ['--help'], self.argv):
                with self.subTest(argv=argv), self.assertRaises(DispatchError):
                    ctx.fixed('count', argv)
            with self.assertRaises(DispatchError):
                ctx.call('../read', 'level-3', 'Read', {})
            with self.assertRaisesRegex(DispatchError, 'role'):
                ctx.call('read', 'administrator', 'Read', {})
            (self.dir / 'responses' / 'read.json').symlink_to('/etc/passwd')
            with self.assertRaisesRegex(DispatchError, 'unsafe path'):
                ctx.call('read', 'level-3', 'Read', {})

    def test_reject_non_repository(self):
        folder = self.root/'not-root'
        folder.mkdir()
        with self.assertRaisesRegex(DispatchError, 'worktree root'):
            with Context(folder, folder/'tmp/improvement-loop/test'):
                pass

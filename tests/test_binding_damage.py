"""A damaged binding.json: the knowledge server of this package answers with a warning, the project runtime does not start, and the
command of the warning writes the file again. The project and its package are invented."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness.state import binding_damage  # noqa: E402
from installers.multiclient.adapter.bind_runtime import BindError, bind  # noqa: E402

ADAPTER = 'installers/multiclient/adapter/'
CALLS = [dict(id=1, method='initialize', params=dict(protocolVersion='2025-06-18')), dict(method='notifications/initialized'),
         dict(id=2, method='tools/call', params=dict(name='list_kbs', arguments={}))]
COMMAND = re.compile(r'cd \S+ && mkdir .* --runtime [^\s"]+')


def changed(**fields):
    """The binding with other fields. The value None removes a field."""
    return lambda raw: json.dumps({name: value for name, value in (json.loads(raw) | fields).items() if value is not None}).encode()


CASES = {'the file is absent': lambda raw: None, 'no program can read the file as JSON': lambda raw: raw[:100],
         'the field runtime_path has a wrong type': changed(runtime_path=5), 'the field package_version is absent': changed(package_version=None)}


class BindingDamage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        work = Path(folder.name).resolve()
        self.project, home = work / 'project', work / 'home'
        self.project.mkdir()
        home.mkdir()
        self.env = {name: value for name, value in os.environ.items() if not name.startswith(('ENGINEERING_SKILLS', 'CLAUDE'))}
        self.env |= dict(HOME=str(home), XDG_STATE_HOME=str(work / 'state'))
        self.package(work / 'package', '9.8.7')
        bind(self.project, work / 'package')
        self.binding = self.project / '.engineering-skills/binding.json'
        self.helper = self.binding.with_name('run.py')
        self.good = self.binding.read_bytes()
        data = work / 'data/kb/ontology-engineering/ontology.sqlite3'        # an invented data checkout with one empty knowledge base
        data.parent.mkdir(parents=True)
        (work / 'data/.git').mkdir()
        made = self.run_program(ROOT / 'kb/ontology.py', '--db', data, 'init')
        self.assertEqual(made.returncode, 0, made.stderr)
        self.binding.with_name('data.json').write_text(json.dumps(dict(data_root=str(work / 'data'))))

    def package(self, root, version):
        files = {name: (ROOT / name).read_bytes() for name in (ADAPTER + 'run.py', ADAPTER + 'bind_runtime.py')}
        files['kb/hello.py'] = b'print("the project runtime ran")\n'
        files['engineering-package.json'] = json.dumps(dict(version=version, files=[*files, 'engineering-package.json'])).encode()
        for name, data in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(data)

    def run_program(self, *words, text=''):
        return subprocess.run([sys.executable, '-B', *map(str, words)], cwd=self.project, env=self.env, input=text, capture_output=True, text=True, timeout=110)

    def launch(self, *words, text=''):
        return self.run_program(ROOT / 'installers/native/launch.py', *words, text=text)

    def test_the_server_answers_and_the_command_writes_the_file_again(self):
        lines = ''.join(json.dumps(dict(jsonrpc='2.0', **call)) + '\n' for call in CALLS)
        for damage, change in CASES.items():
            with self.subTest(damage=damage):
                new = change(self.good)
                self.binding.unlink() if new is None else self.binding.write_bytes(new)
                server = self.launch('mcp', text=lines)
                self.assertEqual(server.returncode, 0, server.stderr)
                reply = json.loads(server.stdout.splitlines()[-1])['result']
                self.assertFalse(reply['isError'], reply)
                self.assertEqual([row['kb'] for row in reply['structuredContent']['result'] if row['tools']], ['ontology-engineering'])
                warning, = reply['structuredContent']['warnings']
                self.assertIn(f'{self.binding}: {damage}', warning)
                stopped = self.run_program(self.helper, 'kb/hello.py')
                self.assertEqual((stopped.returncode, stopped.stdout), (3, ''))
                self.assertIn(f'{self.binding}: {damage}', stopped.stderr)
                command = COMMAND.search(warning)[0]
                stamp = lambda text: re.sub(r'replaced-\w+', 'replaced', text)
                self.assertEqual(stamp(COMMAND.search(stopped.stderr)[0]), stamp(command))
                done = subprocess.run(command, shell=True, env=self.env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(changed(installed_at=None)(self.binding.read_bytes()), changed(installed_at=None)(self.good))
                self.assertEqual(self.run_program(self.helper, 'kb/hello.py').stdout, 'the project runtime ran\n')
                self.assertEqual(binding_damage(self.binding), '')
                kept = self.project / re.search(r'mkdir (\S+)', command)[1]
                self.assertEqual({path.name: path.read_bytes() for path in kept.iterdir()},
                                 {'run.py': self.helper.read_bytes(), **({} if new is None else {'binding.json': new})})
                kept.rename(kept.with_name(f'case-{len(damage)}'))      # the next case can start in the same second

    def test_a_program_with_another_digest_and_a_hook_call_stop(self):
        self.binding.write_bytes(changed(runtime_helper_sha256='0' * 64)(self.good))
        stopped = self.launch('mcp')
        self.assertEqual((stopped.returncode, stopped.stdout), (2, ''))
        self.assertRegex(stopped.stderr, re.escape(f'{self.helper} differs from its digest in {self.binding}. ') + '.*' + COMMAND.pattern + '\n$')
        self.binding.write_bytes(b'{')
        reply = json.loads(self.launch('harness', 'hook', text=json.dumps(dict(hook_event_name='UserPromptSubmit'))).stdout)
        self.assertRegex(reply['systemMessage'], COMMAND)

    def test_the_command_chooses_no_version_among_several_runtimes(self):
        self.package(self.project / '.engineering-skills/runtime/9.8.8-0', '9.8.8')
        self.assertRegex(self.damage(changed(scope=None)), r'--runtime \S+/9\.8\.7-\w+$')     # the file names its runtime
        text = self.damage(lambda raw: raw[:100])
        self.assertTrue(text.endswith('--runtime .engineering-skills/runtime/VERSION'), text)
        self.assertIn('2 runtimes stand in', text)

    def damage(self, change):
        self.binding.write_bytes(change(self.good))
        return binding_damage(self.binding)

    def test_a_binding_that_somebody_writes_again_keeps_the_clients(self):
        self.binding.unlink()
        registry = self.binding.with_name('registry.json')
        registry.write_text(json.dumps(dict(clients={'claude-code': dict(selected_skills=['b', 'a'])})))
        bind(self.project, self.project.parent / 'package')
        found = json.loads(self.binding.read_bytes())
        self.assertEqual((found['clients'], found['selected_skills']), (['claude-code'], ['a', 'b']))
        self.binding.unlink()
        registry.write_text('{')
        with self.assertRaisesRegex(BindError, 'registry.json'):
            bind(self.project, self.project.parent / 'package')


if __name__ == '__main__':
    unittest.main()

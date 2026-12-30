"""Isolation checks for the opt-in Python improvement-loop test runner."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

KB = Path(__file__).resolve().parents[1] / 'kb'
sys.path.insert(0, str(KB))
import improve
import loop_sandbox as sandbox


# Each probe records "allowed" or the name of the error.
PROBE = """import ctypes, json, os, socket, subprocess, sys, tempfile, unittest
from pathlib import Path

def listen():
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0))

def connect():
    with socket.socket() as client:
        client.connect(('127.0.0.1', 9))

def git():
    subprocess.run(['git', 'init', '-q', 'made'], check=True)

def child(path):
    code = 'import sys; open(sys.argv[1]).read()'
    done = subprocess.run([sys.executable, '-c', code, path], capture_output=True, text=True)
    if done.returncode:
        if 'FileNotFoundError' in done.stderr:
            raise FileNotFoundError
        raise PermissionError if 'PermissionError' in done.stderr else RuntimeError(done.stderr)

def child_package():
    subprocess.run([sys.executable, '-c', 'import rdflib'], check=True)

def child_listed():
    if sys.platform != 'darwin':
        return
    library, found = ctypes.CDLL('/usr/lib/libproc.dylib'), (ctypes.c_int * 256)()
    child = subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE)
    count = library.proc_listpids(6, os.getpid(), found, ctypes.sizeof(found))  # PROC_PPID_ONLY
    child.communicate(b'\\n')
    if child.pid not in found[:max(count, 0) // 4]:
        raise RuntimeError('the child process is absent from the list')

def moved():
    os.rename('sub', 'moved')
    return Path('moved/secret.pem').read_text()

def call(name, *args):
    library = ctypes.CDLL(None, use_errno=True)
    if getattr(library, name)(*args):
        raise OSError(ctypes.get_errno(), 'denied')

def clone():
    call('clonefile', b'sub', b'cloned', 0)
    Path('cloned/secret.pem').read_text()

def swap():
    os.mkdir('other')
    call('renamex_np', b'sub', b'other', 2)  # RENAME_SWAP
    Path('other/secret.pem').read_text()

def by_inode():
    status = os.stat('.env')
    os.close(os.open(f'/.vol/{{status.st_dev}}/{{status.st_ino}}', os.O_RDONLY))

def hard_link():
    os.link('.env', 'alias')
    return Path('alias').read_text()

class Marker(unittest.TestCase):
    def test_example(self):
        probes = dict(
            tree=lambda: Path('written').write_text('x'),
            scratch=lambda: tempfile.NamedTemporaryFile().close(),
            child=lambda: child('written'),
            git=git,
            child_package=child_package,
            child_listed=child_listed,
            owner_read=lambda: Path({owner!r}).read_text(),
            child_owner=lambda: child({owner!r}),
            outside_read=lambda: Path({outside!r}).read_text(),
            outside_write=lambda: Path({outside!r}).write_text('changed'),
            outside_link=lambda: os.link({outside!r}, 'linked'),
            masked_file=lambda: Path('.env').read_text(),
            masked_write=lambda: Path('.env').write_text('changed'),
            masked_nested=lambda: Path('sub/secret.pem').read_text(),
            masked_case=lambda: Path('SUB/SECRET.PEM').read_text(),
            masked_parent_move=moved,
            masked_parent_clone=clone,
            masked_parent_swap=swap,
            masked_link=hard_link,
            masked_inode=by_inode,
            listen=listen,
            connect=connect)
        report = dict()
        if sys.platform.startswith('linux'):
            for name in ('masked_parent_clone', 'masked_parent_swap', 'masked_inode', 'listen', 'connect'):
                del probes[name]
            report['network'] = [line.split(':')[0].strip() for line in Path('/proc/net/dev').read_text().splitlines()[2:]]
            def write_mask():
                Path('.env').write_text('changed')
                return Path('.env').read_text()
            probes['masked_write'] = write_mask
        for name, probe in probes.items():
            try:
                value = probe()
                report[name] = 'empty' if value == '' else 'allowed'
            except Exception as error:
                report[name] = type(error).__name__
        print(json.dumps(report), flush=True)
"""


class TestSandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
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
        with mock.patch.object(sandbox, 'BWRAP', self.root/'absent'), mock.patch.object(
                sandbox, 'SEATBELT', self.root/'absent'), mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='1'):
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
        with mock.patch.object(sys, 'base_prefix', '/usr/fixture'), \
                mock.patch.object(sys, '_base_executable', '/usr/fixture/bin/python3'), \
                mock.patch.object(sandbox.sysconfig, 'get_path', return_value='/usr/fixture/lib/site-packages'):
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

    def test_environment_folder_of_the_checkout_can_be_a_link(self):
        checkout, environment = self.root / 'checkout', self.root / 'environment'
        checkout.mkdir()
        (environment / 'lib/site-packages').mkdir(parents=True)
        (self.root / 'other/lib/site-packages').mkdir(parents=True)

        def build(packages):
            with mock.patch.object(sandbox, 'ROOT', checkout), mock.patch.object(sys, 'base_prefix', '/usr/fixture'), \
                    mock.patch.object(sys, '_base_executable', '/usr/fixture/bin/python3'), \
                    mock.patch.object(sandbox.sysconfig, 'get_path', return_value=str(packages)):
                return sandbox.command(['/usr/bin/bwrap'], self.tree, [self.test_id], False)

        inside = checkout / '.venv/lib/site-packages'
        with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'unrelated workspace'):
            build(inside.parent.parent.parent.parent / 'other/lib/site-packages')
        (checkout / '.venv').symlink_to(environment)
        argv = build(inside)
        self.assertEqual(argv[argv.index(str(environment / 'lib/site-packages')) - 1:][:2],
                         ['--ro-bind', str(environment / 'lib/site-packages')])
        with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'unrelated workspace'):
            build(self.root / 'other/lib/site-packages')
        (checkout / '.venv').unlink()
        with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'unrelated workspace'):
            build(environment / 'lib/site-packages')

    def test_the_profile_of_macos_lists_process_numbers_and_shows_no_process_outside(self):
        with mock.patch.object(sandbox, 'SEATBELT', Path(sys.executable)):
            rules = sandbox.seatbelt_args([self.root])[-1].splitlines()
        self.assertIn('(allow process-info-listpids)', rules)
        self.assertGreater(rules.index('(allow process-info-listpids)'), rules.index('(deny process-info*)'))
        self.assertEqual([rule for rule in rules if rule.startswith('(allow process-info*')],
                         ['(allow process-info* (target same-sandbox))'])

    def test_unsupported_host_runs_no_test(self):
        with mock.patch.object(sys, 'platform', 'freebsd14'), mock.patch.object(sandbox, 'invoke') as invoke:
            with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'no supported test sandbox on freebsd14'):
                sandbox.run(self.tree, [self.test_id])
        invoke.assert_not_called()

    def test_only_the_project_uv_runtime_can_supply_the_two_mounts(self):
        home, env = self.root / 'user', self.root / '.venv'
        (env / 'bin').mkdir(parents=True)
        link = env / 'bin/python'
        with mock.patch.object(Path, 'home', return_value=home), mock.patch.object(sandbox, 'ROOT', self.root), \
                mock.patch.object(sys, 'prefix', str(env)):
            for name in ('cpython-3.11.14-linux-x86_64-gnu', 'cpython-3.13.10-linux-aarch64-musl',
                         'cpython-3.14.1-linux-riscv64-gnu'):
                base = home / '.local/share/uv/python' / name
                (base / 'bin').mkdir(parents=True)
                exe = base / 'bin/python'
                exe.touch()
                link.symlink_to(exe)
                with mock.patch.object(sys, '_base_executable', str(exe)):
                    self.assertFalse(sandbox.project_uv_runtime(base))  # no library
                    (base / 'lib').symlink_to(home)
                    self.assertFalse(sandbox.project_uv_runtime(base))  # unrelated mount
                    (base / 'lib').unlink()
                    (base / 'lib').mkdir()
                    self.assertTrue(sandbox.project_uv_runtime(base))
                    with mock.patch.object(sys, 'prefix', str(home)):
                        self.assertFalse(sandbox.project_uv_runtime(base))
                    link.unlink()
                    self.assertFalse(sandbox.project_uv_runtime(base))
                    self.assertFalse(sandbox.project_uv_runtime(home / name))

    def bound_runtime(self):
        project = self.root / "project"
        state = project / ".engineering-skills"
        runtime = state / "runtime" / "test-version"
        (runtime / "kb").mkdir(parents=True)
        binding = dict(code_binding_version=1, scope="project", package_version="test",
                       runtime_path=runtime.relative_to(project).as_posix())
        (runtime / "engineering-package.json").write_text(json.dumps({"version": "test"}))
        path = state / "binding.json"
        path.write_text(json.dumps(binding))
        return project, runtime, path, binding

    def test_bound_runtime_checks_project_and_runtime_identity(self):
        project, runtime, path, binding = self.bound_runtime()
        with mock.patch.object(sandbox, "ROOT", runtime):
            self.assertEqual(sandbox.environment_root(), project)
            for fields in ({"scope": "user"}, {"runtime_path": runtime.with_name("other").relative_to(project).as_posix()},
                           {"package_version": "other"}, {"code_binding_version": 2}):
                with self.subTest(fields=fields):
                    path.write_text(json.dumps(binding | fields))
                    with self.assertRaisesRegex(sandbox.SandboxUnavailable, "does not pin"):
                        sandbox.environment_root()
            path.unlink()
            target = project / "other.json"
            target.write_text(json.dumps(binding))
            path.symlink_to(target)
            with self.assertRaisesRegex(sandbox.SandboxUnavailable, "direct file"):
                sandbox.environment_root()

    def test_bound_launcher_runs_test_with_project_environment_only(self):
        self.host_runtime()
        (self.tree / "tests/test_sample.py").write_text(
            "from pathlib import Path\nimport unittest\n"
            "class Marker(unittest.TestCase):\n"
            "    def test_example(self):\n"
            "        with self.assertRaises(OSError):\n"
            f"            Path({str(self.marker)!r}).write_text('escaped')\n"
        )
        project, runtime, path, _ = self.bound_runtime()
        (project / ".venv").symlink_to(Path(sys.prefix).resolve(), target_is_directory=True)
        adapter = KB.parent / "installers/multiclient/adapter/run.py"
        (path.parent / "run.py").write_bytes(adapter.read_bytes())
        for name in ("loop_sandbox.py", "loop_custody.py", "paths.py"):
            (runtime / "kb" / name).write_bytes((KB / name).read_bytes())
        # The macOS sandbox reads the system files and libraries of its policy from the procedure sandbox.
        (runtime / "harness").mkdir()
        (runtime / "harness/worker.py").write_bytes((KB.parent / "harness/worker.py").read_bytes())
        (runtime / "kb/probe.py").write_text(
            "import sys, loop_sandbox\n"
            "result = loop_sandbox.run(sys.argv[1], [sys.argv[2]])\n"
            "print(result.isolation, result.outcomes, result.stderr)\n"
            "raise SystemExit(result.returncode)\n"
        )
        result = subprocess.run(
            [sys.executable, "-B", str(path.parent / "run.py"), "kb/probe.py", str(self.tree), self.test_id],
            cwd=project, capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("passed", result.stdout)
        self.assertFalse(self.marker.exists())

    def host_runtime(self):
        try:
            backend = sandbox.available()[0]
        except sandbox.SandboxUnavailable as error:
            self.skipTest(str(error))
        if backend == str(sandbox.BWRAP) and not sandbox.project_uv_runtime(Path(sys.base_prefix).resolve()) and not any(
                Path(sys.base_prefix).resolve().is_relative_to(root) for root in ('/usr', '/opt')):
            # Exercise the real refusal before testing the supported system interpreter fixture.
            with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'outside supported system directories'):
                sandbox.run(self.tree, [self.test_id])
            self.assertFalse(self.marker.exists())
            python = Path('/usr/bin/python3').resolve()
            if not python.is_file():
                self.skipTest('the Linux fixture requires a system Python')
            self.enterContext(mock.patch.object(sys, 'base_prefix', str(python.parent.parent)))
            self.enterContext(mock.patch.object(sys, '_base_executable', str(python)))
        return backend

    def test_real_run_reports_a_passing_and_a_failing_test(self):
        backend = self.host_runtime()
        for body, code, summary, outcome in (
                ('pass', 0, 'OK', 'passed'), ('self.assertEqual(4 + 5, 9)', 0, 'OK', 'passed'),
                ('import rdflib', 0, 'OK', 'passed'), ('self.fail("synthetic")', 1, 'FAILED (failures=1)', 'failure'),
                ('raise ValueError("fixture")', 1, 'FAILED (errors=1)', 'error'),
                ('import missing_sandbox_fixture_module', 1, 'FAILED (errors=1)', 'error'),
                ('self.skipTest("fixture")', 0, 'OK (skipped=1)', 'skipped')):
            with self.subTest(body=body):
                (self.tree / 'tests/test_sample.py').write_text(
                    'import unittest\nclass Marker(unittest.TestCase):\n'
                    f'    def test_example(self):\n        {body}\n')
                result = sandbox.run(self.tree, [self.test_id])
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertIn('Ran 1 test', result.stderr)
                self.assertIn(summary, result.stderr)
                self.assertEqual(result.outcomes, {self.test_id: outcome})
                self.assertNotIn('outcomes-', result.stderr)
                self.assertEqual(result.isolation, Path(backend).name)

    def test_real_run_denies_each_effect_outside_the_policy(self):
        backend = self.host_runtime()
        outside = self.root / 'outside'
        outside.write_text('protected')
        (self.tree / 'sub').mkdir()
        for name in ('.env', 'sub/secret.pem'):
            (self.tree / name).write_text('private')
        (self.tree / 'tests/test_sample.py').write_text(PROBE.format(
            owner=str(sandbox.ROOT / 'AGENTS.md'), outside=str(outside)))
        result = sandbox.run(self.tree, [self.test_id])
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout.splitlines()[-1])
        allowed = {name: report.pop(name) for name in ('tree', 'scratch', 'child', 'git', 'child_package', 'child_listed')}
        self.assertEqual(set(allowed.values()), {'allowed'}, (report, allowed, result.stderr))
        if backend == str(sandbox.BWRAP):
            for name in ('owner_read', 'child_owner', 'outside_read', 'outside_write', 'outside_link', 'masked_case'):
                self.assertEqual(report.pop(name), 'FileNotFoundError', name)
            for name in ('masked_file', 'masked_nested', 'masked_write', 'masked_parent_move'):
                self.assertIn(report.pop(name), ('PermissionError', 'empty'), name)
            self.assertIn(report.pop('masked_link'), ('OSError', 'PermissionError'))
            self.assertEqual(report.pop('network'), ['lo'])
        else:
            self.assertEqual(report.pop('child_owner'), 'PermissionError')
        self.assertEqual({name: value for name, value in report.items() if value != 'PermissionError'}, {})
        self.assertEqual(outside.read_text(), 'protected')
        self.assertEqual((self.tree / '.env').read_text(), 'private')
        parent = 'moved' if (self.tree / 'moved').exists() else 'sub'
        self.assertEqual((self.tree / parent / 'secret.pem').read_text(), 'private')

    def test_timeout_stops_the_test_and_its_child(self):
        self.host_runtime()
        (self.tree / 'tests/test_sample.py').write_text(
            'import subprocess, time, unittest\nclass Marker(unittest.TestCase):\n'
            '    def test_example(self):\n        subprocess.Popen(["/bin/sleep", "30"])\n        time.sleep(30)\n')
        started = time.monotonic()
        with mock.patch.object(sandbox, 'TIMEOUT', 3):
            with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'timed out'):
                sandbox.run(self.tree, [self.test_id])
        self.assertLess(time.monotonic() - started, 15)

    def test_a_child_with_its_own_session_stops_with_the_run(self):
        self.host_runtime()
        child = ("import time\nfor i in range(40):\n    time.sleep(.1)\n"
                 "    open('written', 'a').write('.')\n")
        for wait, limit in ((0.5, 60), (30, 3)):
            with self.subTest(limit=limit):
                (self.tree / 'written').write_text('')
                (self.tree / 'tests/test_sample.py').write_text(
                    'import subprocess, sys, time, unittest\nclass Marker(unittest.TestCase):\n'
                    '    def test_example(self):\n'
                    f'        subprocess.Popen([sys.executable, "-c", {child!r}], start_new_session=True)\n'
                    f'        time.sleep({wait})\n')
                with mock.patch.object(sandbox, 'TIMEOUT', limit):
                    if wait < limit:
                        self.assertEqual(sandbox.run(self.tree, [self.test_id]).returncode, 0)
                    else:
                        with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'timed out'):
                            sandbox.run(self.tree, [self.test_id])
                written = (self.tree / 'written').read_text()
                time.sleep(0.5)
                self.assertEqual((self.tree / 'written').read_text(), written)

    def test_a_detached_child_stops_after_the_loss_of_the_scratch_folder(self):
        backend = self.host_runtime()
        # A Linux mount point cannot disappear. Remove the child's entire scratch directory inside it.
        setup = ('        os.environ["TMPDIR"] = tempfile.mkdtemp()\n' if backend == str(sandbox.BWRAP) else '')
        child = ("import time\nfor i in range(100):\n    time.sleep(.1)\n"
                 "    open('written', 'a').write('.')\n")
        (self.tree / 'tests/test_sample.py').write_text(
            'import os, shutil, subprocess, sys, tempfile, time, unittest\nclass Marker(unittest.TestCase):\n'
            '    def test_example(self):\n'
            f'{setup}'
            f'        subprocess.Popen([sys.executable, "-c", {child!r}], start_new_session=True)\n'
            '        time.sleep(.5)\n        shutil.rmtree(os.environ["TMPDIR"])\n')
        self.assertEqual(sandbox.run(self.tree, [self.test_id]).returncode, 0)
        written = (self.tree / 'written').read_text()
        time.sleep(0.5)
        self.assertEqual((self.tree / 'written').read_text(), written)

    def test_each_run_finds_its_own_processes_only(self):
        backend = self.host_runtime()
        if backend == str(sandbox.BWRAP):
            processes = []
            for _ in range(3):
                process = subprocess.Popen([*sandbox.namespace_args(), '--', '/bin/sleep', '30'])
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
                processes.append(process)
            # Each independent PID namespace must have a different live child.
            def children(process):
                return Path(f'/proc/{process.pid}/task/{process.pid}/children').read_text().split()
            deadline = time.monotonic() + 5
            while not all(children(p) for p in processes) and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(all(children(p) for p in processes))
            namespaces = [os.readlink(f'/proc/{children(p)[0]}/ns/pid') for p in processes]
            self.assertEqual(len(set(namespaces)), 3)
            processes[0].kill()
            processes[0].wait(timeout=5)
            self.assertTrue(all(p.poll() is None for p in processes[1:]))
            return
        started = []
        for name in ('first', 'second', 'third'):
            scratch = self.root / name
            scratch.mkdir()
            profile = sandbox.seatbelt_args([], [scratch], mark=sandbox.run_mark(scratch))
            process = subprocess.Popen([*profile, '--', '/bin/sleep', '30'])
            self.addCleanup(process.wait)
            self.addCleanup(process.kill)
            started.append((scratch, process.pid))
        time.sleep(0.5)
        for scratch, pid in started:
            self.assertEqual(sandbox.sandboxed_processes(scratch), {pid})
        started[0][0].rmdir()
        self.assertEqual(sandbox.sandboxed_processes(started[0][0]), {started[0][1]})
        self.assertEqual(sandbox.sandboxed_processes(self.root / 'none'), set())

    def test_linux_arguments_restrict_mounts_and_set_the_child_package_path(self):
        for name in ('.env', 'tmp/state.json'):
            path = self.tree / name
            path.parent.mkdir(exist_ok=True)
            path.write_text('private')
        done = subprocess.CompletedProcess([], 0, '', '')
        with mock.patch.object(sys, 'platform', 'linux'), mock.patch.object(sys, 'base_prefix', '/usr/fixture'), \
                mock.patch.object(sys, '_base_executable', '/usr/fixture/bin/python3'), \
                mock.patch.object(sandbox.sysconfig, 'get_path', return_value='/usr/fixture/lib/site-packages'), \
                mock.patch.object(sandbox, 'BWRAP', Path('/usr/bin/true')), \
                mock.patch.object(Path, 'is_symlink', lambda path: str(path) == '/bin'), \
                mock.patch.object(sandbox.os, 'readlink', return_value='usr/bin'), \
                mock.patch.object(Path, 'is_dir', lambda path: os.path.isdir(path) or str(path).startswith(('/usr', '/lib'))), \
                mock.patch.object(sandbox, 'outcome_token', return_value='fixed'), \
                mock.patch.object(sandbox, 'invoke', return_value=done) as invoke:
            sandbox.run(self.tree, [self.test_id])
        start = [
            '/usr/bin/true', '--unshare-all', '--unshare-user', '--unshare-net', '--unshare-pid', '--disable-userns',
            '--die-with-parent', '--new-session', '--cap-drop', 'ALL', '--clearenv', '--setenv', 'PATH', '/usr/bin:/bin',
            '--setenv', 'LANG', 'C.UTF-8', '--setenv', 'HOME', '/tmp/home', '--setenv', 'TMPDIR', '/tmp',
            '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--dir', '/tmp/home',
            '--ro-bind', '/usr/bin', '/usr/bin', '--ro-bind', '/usr/lib', '/usr/lib',
            '--ro-bind', '/usr/lib64', '/usr/lib64', '--ro-bind', '/lib', '/lib', '--ro-bind', '/lib64', '/lib64',
            '--symlink', 'usr/bin', '/bin']
        interpreter = ['--', '/runtime/bin/python3', '-I', '-S', '-B', '-c']
        probe, proof, result = [call.args[0] for call in invoke.call_args_list]
        self.assertEqual(probe, [*start, '--', '/usr/bin/true'])
        head = [*start, '--ro-bind', '/usr/fixture/bin', '/runtime/bin', '--ro-bind', '/usr/fixture/lib', '/runtime/lib',
                '--setenv', 'PYTHONPATH', '/runtime/lib/site-packages', '--bind', str(self.tree), '/trial']
        masks = result[len(head):result.index('--chdir')]
        self.assertEqual(sorted(tuple(masks[i:i+n]) for i, n in self.mask_slices(masks)),
                         [('--ro-bind', '/dev/null', '/trial/.env'), ('--tmpfs', '/trial/.git'), ('--tmpfs', '/trial/tmp')])
        bootstrap = ("import sys; sys.path.extend(['/runtime/lib/site-packages', '/trial', '/trial/tests', "
                     "'/trial/installers/multiclient/tests']); token = 'fixed'\n"
                     f"{sandbox.OUTCOME_RUNNER}{sandbox.NAMED_TESTS}")
        tail = ['--chdir', '/trial', '--remount-ro', '/', *interpreter]
        self.assertEqual(result, [*head, *masks, *tail, bootstrap, self.test_id])
        self.assertEqual(proof, [*head, *masks, *tail, 'pass'])

    @staticmethod
    def mask_slices(masks):
        index = 0
        while index < len(masks):
            size = 2 if masks[index] == '--tmpfs' else 3
            yield index, size
            index += size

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

    def test_without_a_sandbox_no_test_runs_outside_the_launcher(self):
        with mock.patch.object(sandbox, 'BWRAP', self.root / 'absent'), mock.patch.object(
                sandbox, 'SEATBELT', self.root / 'absent'), mock.patch.dict(
                os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='0'):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertEqual((result['sandbox_unavailable'], result['passed'], result['isolation']), (True, False, None))
        self.assertIn('no test ran: the test sandbox is not available (missing executable', result['reason'])
        self.assertIn('--no-sandbox', result['reason'])
        self.assertFalse(self.marker.exists())

    def test_the_option_without_a_sandbox_runs_the_test_and_names_it(self):
        with mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='0'), improve.child_context(sandbox=False):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertEqual((result['passed'], result['ran'], result['isolation']), (True, 1, 'none'))
        self.assertTrue(self.marker.exists())

    def test_outside_the_launcher_a_test_writes_no_file_of_the_user(self):
        backend = self.host_runtime()
        with mock.patch.dict(os.environ, IMPROVEMENT_LOOP_PRESERVE_HISTORY='0'):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertEqual((result['passed'], result['isolation']), (False, Path(backend).name))
        self.assertFalse(self.marker.exists())

    def test_the_end_of_the_launcher_ends_the_test_and_its_detached_child(self):
        if self.host_runtime() != str(sandbox.SEATBELT):
            self.skipTest('Bubblewrap ends the process namespace with --die-with-parent')
        child = "import time\nfor i in range(300):\n    time.sleep(.1)\n    open('detached', 'a').write('.')\n"
        (self.tree / 'tests/test_sample.py').write_text(
            'import subprocess, sys, time, unittest\nclass Marker(unittest.TestCase):\n    def test_example(self):\n'
            f'        subprocess.Popen([sys.executable, "-c", {child!r}], start_new_session=True)\n'
            '        for i in range(300):\n            time.sleep(.1)\n            open("written", "a").write(".")\n')
        scratch = self.root / 'scratch'
        scratch.mkdir()
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import loop_sandbox; '
                'loop_sandbox.run(sys.argv[2], [sys.argv[3]])')
        bystander = subprocess.Popen(['/bin/sleep', '300'], start_new_session=True)
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        for number in (signal.SIGKILL, signal.SIGTERM):
            with self.subTest(signal=number.name):
                for name in ('written', 'detached'):
                    (self.tree / name).unlink(missing_ok=True)
                launcher = subprocess.Popen([sys.executable, '-B', '-c', code, str(KB), str(self.tree), self.test_id],
                                            env=dict(PATH='/usr/bin:/bin', TMPDIR=str(scratch)))
                limit = time.monotonic() + 30
                while not all((self.tree / name).exists() for name in ('written', 'detached')) and time.monotonic() < limit:
                    time.sleep(0.05)
                self.assertIsNone(launcher.poll())
                launcher.send_signal(number)
                launcher.wait()
                limit = time.monotonic() + 15
                while any(scratch.iterdir()) and time.monotonic() < limit:
                    time.sleep(0.05)
                self.assertEqual(list(scratch.iterdir()), [])
                sizes = [(self.tree / name).stat().st_size for name in ('written', 'detached')]
                time.sleep(1)
                self.assertEqual([(self.tree / name).stat().st_size for name in ('written', 'detached')], sizes)
                self.assertTrue((self.tree / 'tests/test_sample.py').exists())
                self.assertIsNone(bystander.poll())

    def test_the_guard_removes_each_named_folder_and_a_normal_end_leaves_it_idle(self):
        if sys.platform != 'darwin':
            self.skipTest('the guard runs on macOS only')
        folders = [self.root / name for name in ('one', 'two')]
        for folder in folders:
            folder.mkdir()
        with sandbox.guarded() as keep:
            for folder in folders:
                keep(folder)
        time.sleep(0.5)
        self.assertTrue(all(folder.is_dir() for folder in folders))
        with mock.patch.object(sandbox, 'stop_sandboxed') as stop, mock.patch.object(sandbox.time, 'sleep'):
            sandbox.guard_run([])
            stop.assert_not_called()
            sandbox.guard_run([json.dumps(str(folder)) + '\n' for folder in folders] + ['"/cut'])
        self.assertEqual({call.args for call in stop.call_args_list}, {(folders[0],)})
        self.assertFalse(any(folder.exists() for folder in folders))
        with mock.patch.object(sandbox.subprocess, 'Popen', side_effect=OSError('no process')), self.assertRaisesRegex(
                sandbox.SandboxUnavailable, 'the guard of the test run did not start'):
            with sandbox.guarded():
                pass

    def test_time_limit_of_a_trial_keeps_the_output_and_names_the_limit(self):
        self.host_runtime()
        (self.tree / 'tests/test_sample.py').write_text(
            'import sys, time, unittest\nclass Marker(unittest.TestCase):\n    def test_example(self):\n'
            '        print("before the stop", file=sys.stderr, flush=True)\n        time.sleep(30)\n')
        with improve.child_context(folder=self.root / 'loop', limits=dict(trial=3)):
            result = improve.run_tests(self.tree, [self.test_id], self.output)
        self.assertFalse(result['passed'])
        self.assertIn('time limit of 3 seconds', result['reason'])
        self.assertIn('before the stop', self.output.read_text())
        self.assertNotIn('sandbox_unavailable', result)
        self.assertFalse((self.root / 'loop' / improve.RUNNING_FILE).exists())


SETTINGS = """from pathlib import Path


def read_env():
    path = Path(__file__).resolve().parents[1] / '.env'
    return path.read_text() if path.is_file() else 'default'


VALUE = read_env()
"""
SETTINGS_TEST = """import sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import settings


class Settings(unittest.TestCase):
    def test_default(self):
        self.assertEqual(settings.VALUE, 'default')

    def test_no_settings_file_is_readable(self):
        for name in ('.env', '.env.local', 'sub/.env'):
            with self.assertRaises(OSError):
                (ROOT / name).read_text()

    def test_other_private_file_stays_masked(self):
        try:
            text = (ROOT / 'sub/secret.pem').read_text()
        except PermissionError:
            text = ''
        self.assertEqual(text, '')
"""


class TestTrialSettings(unittest.TestCase):
    """The trial of a patch in a project that tracks settings files."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / 'project'
        self.settings = {'.env': 'VALUE=tracked\n', '.env.local': 'VALUE=local\n', 'sub/.env': 'VALUE=nested\n'}
        for name, text in {**self.settings, 'sub/secret.pem': 'private', 'kb/settings.py': SETTINGS,
                           'tests/test_settings.py': SETTINGS_TEST, 'note.txt': 'old\n', '.gitignore': 'tmp/\n'}.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git('init', '-q')
        self.git('add', '-A', '-f')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q', '-m', 'start')

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.project), *args], check=True, capture_output=True, text=True).stdout

    def trial(self, name, old, new, **options):
        patch = self.base / 'change.patch'
        patch.write_text(f'--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-{old}\n+{new}\n')
        return improve.trial(self.project, patch, [name], ['test_settings'], self.project / 'tmp/trial', **options)

    def test_a_tracked_settings_file_stops_no_trial(self):
        try:
            sandbox.available()
        except sandbox.SandboxUnavailable as error:
            self.skipTest(str(error))
        # The second patch changes a settings file: the check reads it, and the tests use the default value.
        for name, old, new in (('note.txt', 'old', 'new'), ('.env', 'VALUE=tracked', 'VALUE=changed')):
            for part in (None, []):
                with self.subTest(name=name, part=part), improve.child_context():
                    done = self.trial(name, old, new, part=part)
                    self.assertTrue(done['check'], done['check_output'])
                    result = done['test_result']
                    if result.get('sandbox_unavailable'):
                        self.skipTest(result['reason'])
                    self.assertTrue(result['passed'], result)
                    self.assertEqual(result['passed_count'], 3)
        self.assertEqual({name: (self.project / name).read_text() for name in self.settings}, self.settings)
        self.assertEqual(self.git('status', '--short'), '')

    def test_the_example_settings_file_stays_readable_in_a_trial(self):
        for name in ('.env.example', 'sub/.env.example'):
            (self.project / name).write_text('VALUE=example\n')
        (self.project / 'tests/test_settings.py').write_text(
            'import unittest\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n\n\n'
            'class Example(unittest.TestCase):\n    def test_example(self):\n'
            "        self.assertEqual((ROOT / '.env.example').read_text(), 'VALUE=example\\n')\n"
            "        self.assertEqual([str(p.relative_to(ROOT)) for p in ROOT.rglob('.env*')], ['.env.example'])\n")
        self.git('add', '-A', '-f')
        self.git('-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q', '-m', 'example')
        with improve.child_context(sandbox=True):
            result = self.trial('note.txt', 'old', 'new')['test_result']
        if result.get('sandbox_unavailable'):
            self.skipTest(result['reason'])
        self.assertTrue(result['passed'], result)

    def test_a_test_in_place_reads_the_project_and_writes_its_temporary_folder_only(self):
        for name in ('tmp/work.txt', '_local/log.txt', 'kb/pumps/pumps.sqlite3', 'kb/pumps/large.sqlite3', 'kb/pumps/private.sqlite', 'open.txt'):
            (self.project / name).parent.mkdir(parents=True, exist_ok=True)
            (self.project / name).write_text(name)
        (self.project / '.gitignore').write_text('tmp/\n_local/\n.env.local\n*.sqlite3\n')
        self.git('add', '-f', 'kb/pumps/pumps.sqlite3')
        self.git('rm', '-q', '--cached', '.env.local')
        (self.project / 'tests/test_settings.py').write_text(
            'import json, tempfile, unittest\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n\n\n'
            'class Place(unittest.TestCase):\n    def test_rights(self):\n        found = {}\n'
            "        for name in ('note.txt', 'open.txt', '.env', '.env.local', 'sub/secret.pem', '.git/config', 'tmp/work.txt',\n"
            "                     '_local/log.txt', 'kb/pumps/pumps.sqlite3', 'kb/pumps/large.sqlite3', 'kb/pumps/private.sqlite'):\n"
            '            for mode in "ra":\n                try:\n                    (ROOT / name).open(mode).close()\n'
            '                    found.setdefault(name, []).append(mode)\n                except OSError:\n                    pass\n'
            "        with self.assertRaises(OSError):\n            (ROOT / 'new.txt').write_text('x')\n"
            '        with tempfile.TemporaryFile() as file:\n            file.write(b"x")\n'
            "        self.assertEqual(found, {name: ['r'] for name in ('note.txt', 'open.txt', '.env', 'kb/pumps/pumps.sqlite3')})\n"
            '        # On macOS, a path that Git ignores is absent, as in a new clone.\n'
            "        self.assertEqual([name for name in ('.git', 'tmp', '_local/log.txt', 'kb/pumps/large.sqlite3') if (ROOT / name).exists()],\n"
            "                         ['.git'] if __import__('sys').platform == 'darwin' else ['.git', 'tmp', '_local/log.txt', 'kb/pumps/large.sqlite3'])\n")
        before = self.git('status', '--short')
        with improve.child_context(sandbox=True):
            result = improve.run_tests(self.project, ['test_settings.Place.test_rights'], self.base / 'tests.txt', in_place=True)
        if result.get('sandbox_unavailable'):
            self.skipTest(result['reason'])
        self.assertTrue(result['passed'], (self.base / 'tests.txt').read_text())
        self.assertEqual(self.git('status', '--short'), before)

    def test_only_regular_settings_files_leave_the_copy(self):
        (self.project / 'link').mkdir()
        (self.project / 'link/.env').symlink_to('../note.txt')
        (self.project / '.envrc').write_text('private')
        improve.leave_out_settings(self.project)
        self.assertEqual([name for name in self.settings if (self.project / name).exists()], [])
        self.assertTrue((self.project / 'link/.env').is_symlink())
        with self.assertRaisesRegex(sandbox.SandboxUnavailable, 'linked file'):
            sandbox.private_paths(self.project)
        (self.project / 'link/.env').unlink()
        private = {path.relative_to(self.project).as_posix() for path in sandbox.private_paths(self.project)}
        self.assertEqual(private, {'.git', '.envrc', 'sub/secret.pem'})

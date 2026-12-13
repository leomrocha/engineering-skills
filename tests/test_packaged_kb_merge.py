"""Check the installed Knowledge Curation entry point with code-only delivery."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ACTION = 'tools/kb-identity/in_place.py'


class PackagedMergeTest(unittest.TestCase):
    def test_packaged_project_checks_official_checkout_and_revision(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            release = project / 'release'
            archive = project / 'runtime.zip'
            env = {k: v for k, v in os.environ.items()
                   if k not in ('PYTHONPATH', 'ENGINEERING_SKILLS_RUNTIME', 'ENGINEERING_SKILLS_BINDING')}
            builder = [sys.executable, '-B', str(ROOT/'scripts/package.py'), 'build', str(archive)]
            subprocess.run(builder, cwd=project, env=env, check=True, capture_output=True)
            with ZipFile(archive) as package:
                self.assertIn(ACTION, package.namelist())
                self.assertFalse(any(name.endswith(('.sqlite3', '.sqlite', '.db')) for name in package.namelist()))
                package.extractall(release)
            bind = project/'.engineering-skills'
            bind.mkdir()
            (bind/'run.py').write_bytes((release/'installers/multiclient/adapter/run.py').read_bytes())
            version = json.loads((release/'engineering-package.json').read_text())['version']
            (bind/'binding.json').write_text(json.dumps(dict(code_binding_version=1, package_version=version,
                                                              runtime_path='release')))
            manifest = project/'compare.json'
            manifest.write_text(json.dumps(dict(version=1, inputs=[], tables={})))
            args = [sys.executable, '-B', str(bind/'run.py'), ACTION, '--compare', str(manifest)]
            missing = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(missing.returncode, 2)
            self.assertIn('official data checkout is unavailable', missing.stderr)
            data = bind/'data.json'
            data.write_text(json.dumps({'data_root': str(project/'unavailable')}))
            unavailable = subprocess.run(args, cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(unavailable.returncode, 2)
            self.assertIn('unavailable', unavailable.stderr)
            data.write_text(json.dumps({'data_root': str(ROOT)}))
            wrong = subprocess.run([*args, '--expected-head', '0'*40], cwd=project, env=env,
                                   capture_output=True, text=True)
            self.assertEqual(wrong.returncode, 2)
            self.assertIn('revision differs', wrong.stderr)
            revision = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
            right = subprocess.run([*args, '--expected-head', revision], cwd=project, env=env, check=True,
                                   capture_output=True, text=True)
            receipt = json.loads(right.stdout)
            self.assertEqual(receipt['jobs'], [])
            self.assertIn('engineering', receipt['bindings'])
            initialize = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                          'params': {'protocolVersion': '2025-06-18'}}
            ready = {'jsonrpc': '2.0', 'method': 'notifications/initialized'}
            list_kbs = {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                        'params': {'name': 'list_kbs', 'arguments': {}}}
            command = [sys.executable, '-B', str(bind/'run.py'), 'kb/resources.py', 'mcp']
            server = subprocess.run(command, cwd=project, env=env, check=True, capture_output=True, text=True,
                                    input='\n'.join(map(json.dumps, (initialize, ready, list_kbs))) + '\n')
            rows = json.loads(server.stdout.splitlines()[1])['result']['structuredContent']['result']
            self.assertTrue(rows and all(not row.get('error') for row in rows))

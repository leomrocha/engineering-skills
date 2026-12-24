"""Check the installed Knowledge Curation entry point with code-only delivery."""
from hashlib import sha256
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
            (bind/'binding.json').write_text(json.dumps(dict(code_binding_version=1, scope='project', runtime_helper_sha256=sha256((bind/'run.py').read_bytes()).hexdigest(),
                                                              package_version=version,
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

    def test_installed_consolidation_import_and_replay_on_synthetic_data(self):
        import sqlite3
        import hashlib
        from contextlib import closing
        from test_engineering_consolidation import fixture

        with TemporaryDirectory() as directory:
            project = Path(directory)
            release = project/'release'
            archive = project/'runtime.zip'
            env = {k: v for k, v in os.environ.items()
                   if k not in ('PYTHONPATH', 'ENGINEERING_SKILLS_RUNTIME', 'ENGINEERING_SKILLS_BINDING')}
            subprocess.run([sys.executable,'-B',str(ROOT/'scripts/package.py'),'build',str(archive)],
                           cwd=project,env=env,check=True,capture_output=True)
            with ZipFile(archive) as package:
                package.extractall(release)
            bind = project/'.engineering-skills'
            bind.mkdir()
            (bind/'run.py').write_bytes((release/'installers/multiclient/adapter/run.py').read_bytes())
            version = json.loads((release/'engineering-package.json').read_text())['version']
            (bind/'binding.json').write_text(json.dumps(dict(code_binding_version=1,scope='project',runtime_helper_sha256=sha256((bind/'run.py').read_bytes()).hexdigest(),
                                                              package_version=version,
                                                              runtime_path='release')))
            checkout = project/'official-fixture'
            folder = checkout/'kb/engineering'
            folder.mkdir(parents=True)
            (bind/'data.json').write_text(json.dumps({'data_root':str(checkout)}))
            from graph_gate import CANONICAL as legacy_catalog
            # Reproduce the original official layout in this synthetic
            # transition fixture. The production layout has one Engineering name.
            for catalog in (checkout/'kb/mcp-catalog.json',release/'kb/mcp-catalog.json'):
                catalog.write_text(json.dumps(legacy_catalog))
            source,destination = (folder/'ontology.sqlite3',folder/'engineering.sqlite3')
            with closing(sqlite3.connect(destination,isolation_level=None)) as db:
                db.execute('PRAGMA foreign_keys=ON')
                fixture(db,source)
            def git(*args):
                return subprocess.run(['git', '-C', str(checkout), *args], env=env,check=True,
                                      capture_output=True,text=True).stdout.strip()
            git('init','-q')
            git('add','kb')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Synthetic KB')
            rev = git('rev-parse','HEAD')
            witness = project/'witness.json'
            witness.write_text(json.dumps(dict(facts=['a','d'],resources=[['P',1]])))
            def sha(path):
                return hashlib.sha256(path.read_bytes()).hexdigest()
            source_pin,dest_pin = sha(source),sha(destination)
            args = [sys.executable,'-B',str(bind/'run.py'),'tools/kb-identity/consolidate_engineering.py',
                    '--expected-head',rev,'--source-sha256',source_pin,'--destination-sha256',dest_pin,
                    '--witnesses',str(witness)]
            def call(*extra):
                result = subprocess.run([*args,*extra],cwd=project,env=env,capture_output=True,text=True)
                self.assertEqual(result.returncode,0,result.stderr)
                return json.loads(result.stdout)
            scan = call()
            self.assertEqual(scan['mode'],'read-only')
            self.assertEqual(sha(destination),dest_pin)
            answer = call('--apply','--plan-sha256',scan['plan_sha256'])
            self.assertEqual(answer['mode'],'applied')
            self.assertEqual(answer['ordinary_readback'],scan['ordinary_baseline'])
            applied = sha(destination)
            self.assertEqual(sha(source),source_pin)
            again = call('--apply','--plan-sha256',scan['plan_sha256'])
            self.assertEqual((again['mode'],again['writes']),('already-applied',0))
            self.assertEqual(sha(destination),applied)
            bad_pin = subprocess.run([*args,'--apply','--plan-sha256','0'*64], cwd=project, env=env,
                                     capture_output=True,text=True)
            self.assertNotEqual(bad_pin.returncode,0)
            self.assertIn('no matching successful import',bad_pin.stderr)
            self.assertEqual(sha(destination),applied)

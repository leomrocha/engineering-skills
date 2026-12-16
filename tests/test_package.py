"""Qualify package resolution and its local CAD catalogue binding in two layouts."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_FIXTURE = ROOT / 'tests/fixtures/catalogue-provider'


def invoke(root, cwd, *args, error=None):
    run = subprocess.run([sys.executable, '-B', str(root / 'scripts/package.py'), *map(str, args)],
                         cwd=cwd, capture_output=True, text=True)
    if error is not None:
        if run.returncode != 2 or error not in run.stderr:
            raise AssertionError((run.returncode, run.stderr, error))
        return
    if run.returncode:
        raise AssertionError(run.stderr)
    return json.loads(run.stdout)


def save(path, obj):
    path.write_text(json.dumps(obj))


class InstallerRecordTests(unittest.TestCase):
    """Check that the installer records state no database checksum."""

    def test_records_state_no_database_checksum(self):
        for folder in sorted((ROOT / 'installers').iterdir()):
            candidate = folder / 'CANDIDATE.json'
            contract = folder / 'DESIGN-CONTRACT.md'
            if not candidate.is_file():
                continue
            with self.subTest(installer=folder.name):
                meta = json.loads(candidate.read_text())
                self.assertEqual([k for k in meta if 'database' in k], [])
                self.assertEqual([k for k in meta.get('hash_roles', {}) if 'database' in k], [])
                lines = [line for line in contract.read_text().splitlines() if 'engineering.sqlite3' in line]
                self.assertTrue(lines)
                for line in lines:
                    self.assertIsNone(re.search('[0-9a-f]{64}', line), line)


class PackageTests(unittest.TestCase):
    def test_candidate_archive_receipt(self):
        metas=[json.loads((ROOT/'installers'/name/'CANDIDATE.json').read_text()) for name in ('codex-cli','multiclient')]
        name=metas[0]['candidate_archive']; target=self.work/name
        self.assertTrue(all(m['candidate_archive_receipt']==name+'.sha256' for m in metas))
        invoke(ROOT,self.work,'build',target)
        command=['sha256sum','-c',name+'.sha256']
        self.assertEqual(subprocess.run(command,cwd=self.work,capture_output=True).returncode,0)
        with target.open('ab') as out:
            out.write(b'changed')
        self.assertNotEqual(subprocess.run(command,cwd=self.work,capture_output=True).returncode,0)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.install = self.work / 'installed'
        self.archive = self.work / 'release.zip'
        invoke(ROOT, self.work, 'build', self.archive)
        self.manifest = json.loads((ROOT / 'engineering-package.json').read_text())
        with ZipFile(self.archive) as archive:
            self.assertEqual(sorted(archive.namelist()), sorted(self.manifest['files']))
            for name in archive.namelist():
                self.assertFalse({'_local','.git','__pycache__'}.intersection(Path(name).parts))
                self.assertNotIn(str(ROOT.parent).encode(), archive.read(name))
            archive.extractall(self.install)

    def test_all_bundled_components_and_independent_location_mappings(self):
        for entry in self.manifest['components']:
            if entry['kind'] == 'operation':
                continue
            args = ['resolve', entry['id']]
            result = invoke(self.install, self.work, *args)
            self.assertEqual(result, invoke(ROOT, self.work, *args))
            if entry['kind'] == 'profile':
                self.assertEqual(result['content'].splitlines()[0], '## ' + entry['heading'])
                shared = (self.install / 'skills/engineering-discussion/SKILL.md').read_text()
                self.assertTrue(result['content'].endswith(shared))
                role = result['content'][:-len(shared)]
                self.assertEqual(role.count('\n## '), 0)
        config = self.work / 'config.json'
        for group in ['projects','collections']:
            location = self.work / group
            location.mkdir()
            save(config, {group:{'demo': group}})
            resolved = invoke(self.install, self.work, '--config', config, 'location', group, 'demo')
            self.assertEqual(Path(resolved['path']), location)

    def test_packaged_media_and_bounded_search_modules(self):
        required = {
            'kb/catalog_ranking.py', 'kb/catalog_search.py', 'kb/search_index.py',
            'kb/media_reference.py', 'kb/media_reference.sql', 'kb/mcp_catalog.py',
        }
        self.assertTrue(required <= set(self.manifest['files']))
        result = subprocess.run(
            [sys.executable, '-B', '-c',
             'import catalog_search, media_reference, mcp_catalog, search_index'],
            cwd=self.work, env=dict(os.environ, PYTHONPATH=str(self.install / 'kb')),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_lookup_in_relocated_provider(self):
        sample = json.loads((ROOT / 'tests/fixtures/catalogue-lookup.json').read_text())
        op = json.loads((ROOT / 'contracts/catalogue-lookup.json').read_text())
        provider = self.work / 'cad-models'
        shutil.copytree(PROVIDER_FIXTURE, provider)
        sqlite3.connect(provider / 'data/catalogue.sqlite').close()
        relocated = self.work / 'external' / 'catalogue'
        for filename in [op['entry'], op['guide'], *op['data']]:
            dest = relocated / filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(provider / filename, dest)
        config = self.work / 'settings.json'
        def bind(path):
            save(config, {'providers':{'cad-models':{'path':os.path.relpath(path,config.parent),
                                                     'contracts':{'catalogue-lookup':1}}}})
        bind(provider)
        invoke(ROOT, self.work, '--config', config, 'resolve', 'catalogue-lookup',
               error='verify changed provider entry')
        installed = self.install / 'contracts/catalogue-lookup.json'
        contract = json.loads(installed.read_text())
        contract['verified_entry_sha256'] = hashlib.sha256((provider / op['entry']).read_bytes()).hexdigest()
        save(installed, contract)
        first = None
        for location in [provider, relocated]:
            bind(location)
            result = invoke(self.install, self.work, '--config', config, 'resolve', 'catalogue-lookup')
            actual = Path(result.pop('provider_root'))
            self.assertEqual(actual, location)
            if first is None:
                first = result
            self.assertEqual(first, result)
            output = subprocess.check_output([sys.executable, '-B', actual / op['entry'],
                                              '--data', actual / 'data', sample['query'], '--limit','1'],
                                             cwd=self.work, text=True)
            row, = json.loads(output)
            self.assertEqual((row['id'],row['exact']), (sample['id'],sample['exact']))
            records = json.loads((actual / 'data/catalogue.json').read_text())
            asset, = [r for r in records if r['id'] == row['id']]
            self.assertTrue(asset['package_assets'] or asset['file'])
        for mapping, diagnostic in [
            ({}, 'providers.cad-models'),
            ({'cad-models':{'path':str(relocated),'contracts':{'catalogue-lookup':2}}},
             'compatible version 1')
        ]:
            save(config, {'providers':mapping})
            invoke(self.install,self.work,'--config',config,'resolve','catalogue-lookup',error=diagnostic)
            invoke(self.install,self.work,'--config',config,'resolve','mechanical-engineer')

    def test_lookup_with_locally_verified_entry_outside_checkout(self):
        sample = json.loads((ROOT / 'tests/fixtures/catalogue-lookup.json').read_text())
        installed = self.install / 'contracts/catalogue-lookup.json'
        bundled = installed.read_bytes()
        op = json.loads(bundled)
        provider = self.work / 'provider'
        shutil.copytree(PROVIDER_FIXTURE, provider)
        sqlite3.connect(provider / 'data/catalogue.sqlite').close()
        digest = hashlib.sha256((provider / op['entry']).read_bytes()).hexdigest()
        self.assertNotEqual(digest, op['verified_entry_sha256'])
        config = self.work / 'settings.json'
        def bind(pins):
            save(config, {'providers':{'cad-models':{'path':'provider','contracts':{'catalogue-lookup':1},
                                                     'verified_entry_sha256':pins}}})
        for pins, diagnostic in [({}, 'verify changed provider entry'),
                                 ({'catalogue-lookup':'0'*64}, 'verify changed provider entry'),
                                 ({'catalogue-lookup':'x'}, 'map of SHA-256 digests')]:
            bind(pins)
            invoke(self.install, self.work, '--config', config, 'resolve', 'catalogue-lookup', error=diagnostic)
        bind({'catalogue-lookup':digest})
        result = invoke(self.install, self.work, '--config', config, 'resolve', 'catalogue-lookup')
        self.assertEqual(installed.read_bytes(), bundled)
        self.assertEqual(Path(result['provider_root']), provider)
        self.assertEqual(result['contract'], op)
        self.assertFalse(Path(result['provider_root']).is_relative_to(ROOT))
        output = subprocess.check_output([sys.executable, '-B', provider / op['entry'],
                                          '--data', provider / 'data', sample['query'], '--limit','1'],
                                         cwd=self.work, text=True)
        row, = json.loads(output)
        self.assertEqual((row['id'],row['exact']), (sample['id'],sample['exact']))

    def test_ambiguous_id_and_broken_heading(self):
        path = self.install / 'engineering-package.json'
        entry = self.manifest['components'][0]
        self.manifest['components'].append(entry)
        save(path,self.manifest)
        invoke(self.install,self.work,'resolve',entry['id'],error='ambiguous component')
        self.manifest['components'].pop()
        entry['heading'] = 'Missing section'
        save(path,self.manifest)
        invoke(self.install,self.work,'resolve',entry['id'],error='expected one heading')

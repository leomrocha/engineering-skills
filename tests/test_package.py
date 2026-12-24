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

    def test_offline_case_and_curation_modules_have_no_bundled_project_data(self):
        manifest = json.loads((ROOT / "engineering-package.json").read_text())
        for name in ("harness/requests.py", "kb/consult.py", "kb/gaps.py", "kb/ingest_loop.py",
                     "kb/pdf_pages.py", "kb/figures.py", "kb/merge_labels.py"):
            self.assertIn(name, manifest["files"])
        for prefix in ("kb/software-engineering/", "_local/", "tmp/", "tests/software-engineering/"):
            self.assertFalse(any(name.startswith(prefix) for name in manifest["files"]))

    def test_scoped_retrieval_runtime_files(self):
        manifest = json.loads((ROOT / "engineering-package.json").read_text())
        self.assertIn("harness/operations.py", manifest["files"])
        self.assertIn("harness/procedure.py", manifest["files"])
        self.assertIn("kb/mcp_catalog.py", manifest["files"])
        self.assertIn("skills/knowledge-search/SKILL.md", manifest["files"])
        self.assertTrue(all(not name.endswith((".sqlite", ".sqlite3", ".db")) for name in manifest["files"]))

    def test_review_case_propagates_only_changed_dependencies(self):
        import runpy
        review = runpy.run_path(str(ROOT / "scripts/package.py"))["review_case"]
        record = dict(case="layout", stage="review", owner="project", decision="Check entrance",
                      inputs=dict(entrance="B", fixing="A"), resources=[], prior_decisions=[
                          dict(id="entrance", revision=1, input_versions=dict(entrance="A")),
                          dict(id="layout", revision=1, input_versions={}, dependencies=dict(entrance=1)),
                          dict(id="detail", revision=1, input_versions={}, dependencies=dict(layout=1)),
                          dict(id="fixing", revision=1, input_versions=dict(fixing="A")),
                          dict(id="missing", revision=1, input_versions={}, dependencies=dict(previous=1)),
                      ])
        result = {row["id"]: row for row in review(record)["prior_decisions"]}
        self.assertEqual(result["entrance"]["changed_inputs"], ["entrance"])
        self.assertEqual(result["layout"]["changed_decisions"], ["entrance"])
        self.assertEqual(result["detail"]["changed_decisions"], ["layout"])
        self.assertEqual(result["fixing"]["disposition"], "carry")
        self.assertEqual(result["missing"]["disposition"], "reopen")
        record["prior_decisions"][0]["dependencies"] = {"detail": 2}
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            review(record)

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
            'kb/annotation_schema.py',
            'kb/discovery.py', 'kb/discovery.sql',
            'kb/ocr.py',
            'kb/media_reference.py', 'kb/media_reference.sql', 'kb/mcp_catalog.py',
            'kb/media_access.py', 'kb/local_ui.py',
            'kb/ui/app.js', 'kb/ui/index.html', 'kb/ui/style.css',
        }
        self.assertTrue(required <= set(self.manifest['files']))
        self.assertNotIn('kb/semantic_index.py', self.manifest['files'])
        result = subprocess.run(
            [sys.executable, '-B', '-c',
             'import annotation_schema, catalog_search, discovery, media_access, media_reference, mcp_catalog, ocr, search_index'],
            cwd=self.work, env=dict(os.environ, PYTHONPATH=str(self.install / 'kb')),
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_knowledge_search_curation_runtime_handoff_files(self):
        schema_rel = 'skills/knowledge-curation/agents/docling-items.json'
        self.assertIn(schema_rel, self.manifest['files'])
        installed_schema = self.install / schema_rel
        self.assertEqual(installed_schema.read_bytes(), (ROOT / schema_rel).read_bytes())
        prompt = (self.install / 'skills/knowledge-curation/agents/pdf.md').read_text(encoding='utf-8')
        self.assertIn('agents/docling-items.json', prompt)
        required = {
            'docs/kb-search-backend.md', 'docs/kb-fact-annotations.md', 'kb/SOURCE-BATCHES.md',
            'docs/kb-discovery-index.md', 'docs/kb-ocr.md', 'tests/test_ocr.py',
            'kb/build.py', 'kb/catalog_search.py', 'kb/catalog_ranking.py',
            'kb/search_index.py', 'kb/mcp_catalog.py', 'kb/local_ui.py',
            'kb/discovery.py', 'kb/discovery.sql',
            'kb/media_reference.py', 'kb/media_reference.sql', 'kb/media_access.py',
            'skills/knowledge-search/SKILL.md', 'skills/knowledge-curation/SKILL.md',
        }
        self.assertTrue(required <= set(self.manifest['files']))
        ocr_guide = (self.install / 'docs/kb-ocr.md').read_text(encoding='utf-8')
        for term in ('agent_transcription', 'offline_ocr', 'ocr_candidate', 'import-batch',
                     'DoclingDocument', 'CropBox', 'pending'):
            self.assertIn(term, ocr_guide)
        annotation_doc = self.install / 'docs/kb-fact-annotations.md'
        self.assertEqual(annotation_doc.read_bytes(), (ROOT / 'docs/kb-fact-annotations.md').read_bytes())
        component_ids = {entry['id'] for entry in self.manifest['components']}
        self.assertTrue({'knowledge-search', 'knowledge-curation'} <= component_ids)

        search = (self.install/'skills/knowledge-search/SKILL.md').read_text()
        for term in ('page_size', 'bounded-readonly-fallback', 'index_cause',
                     'missing', 'stale', 'unavailable', 'source-backed',
                     'kb/search_index.py build', 'random_graph_start', 'semantic'):
            self.assertIn(term, search)
        curation = (self.install/'skills/knowledge-curation/SKILL.md').read_text()
        for term in ('prepare-batch', 'advance-batch-pdf', 'span_count', 'import-batch',
                     'one coordinator', 'source-batch lock', 'journal mode',
                     'kb/discovery.py prepare', 'metadata_only', 'OCR'):
            self.assertIn(term, curation)
        for term in ('kinds: ["discovery"]', 'discovery_record', 'source SHA-256',
                     'native_text_verified', 'OCR', 'page_size', 'language_candidate',
                     'language_status', 'page_inventory_status', 'physical page'):
            self.assertIn(term, search)
        for term in ('page-statuses', 'page_inventory_status', 'language_candidate',
                     'language_declared', 'language_reviewed'):
            self.assertIn(term, curation)
        discovery_guide = (self.install/'docs/kb-discovery-index.md').read_text()
        for term in ('--native-page-receipts', 'prepare-many', 'import-many',
                     'physical page', 'search_discoveries', 'read-only'):
            self.assertIn(term, discovery_guide)

        project = self.work/'bound-project'
        project.mkdir()
        binder = self.install/'installers/multiclient/adapter/bind_runtime.py'
        bound = subprocess.run([sys.executable, '-B', str(binder), '--project', str(project),
                                '--runtime', str(self.install)], cwd=self.work,
                               capture_output=True, text=True)
        self.assertEqual(bound.returncode, 0, bound.stderr)
        helper = project/'.engineering-skills/run.py'
        help_result = subprocess.run([sys.executable, '-B', str(helper), 'kb/search_index.py', '--help'],
                                     cwd=self.work, capture_output=True, text=True)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('build', help_result.stdout)
        discovery_help = subprocess.run([sys.executable, '-B', str(helper), 'kb/discovery.py', '--help'],
                                        cwd=self.work, capture_output=True, text=True)
        self.assertEqual(discovery_help.returncode, 0, discovery_help.stderr)
        self.assertIn('prepare', discovery_help.stdout)
        ocr_help = subprocess.run([sys.executable, '-B', str(self.install / 'kb/ocr.py'), '--help'],
                                  cwd=self.work, capture_output=True, text=True)
        self.assertEqual(ocr_help.returncode, 0, ocr_help.stderr)
        self.assertIn('run', ocr_help.stdout)
        self.assertIn('transcribe', ocr_help.stdout)

    def test_installed_inactive_semantic_then_lexical_search_in_one_process(self):
        script = r'''import os, sqlite3, sys
from pathlib import Path
package = Path(sys.argv[1])
work = Path(sys.argv[2])
sys.path.insert(0, str(package / 'kb'))
from catalog_search import search_kbs
from mcp_catalog import catalog_dispatch, records
from search_index import build_index
source = work / 'installed-search.sqlite3'
with sqlite3.connect(source) as db:
    db.executescript((package / 'kb/schema.sql').read_text())
    db.execute("INSERT INTO source_document(document_id,issuer,title) VALUES('doc','Test','Test document')")
    db.execute("INSERT INTO document_edition(edition_id,document_id,revision,publication_type,url) "
               "VALUES('edition','doc','1','test','urn:test')")
    db.execute("INSERT INTO document_section(section_id,edition_id,locator) VALUES('section','edition','1')")
    db.execute("INSERT INTO source_statement(statement_id,section_id,statement_kind,statement_text,scope,limits,status,acquisition) "
               "VALUES('S-1','section','definition','Café bearing design','test','','active','fixture')")
build_index(source)
db = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
db.row_factory = sqlite3.Row
db.execute('PRAGMA query_only=ON')
catalog = {'fixture': {'kb': 'fixture', 'tools': ['statements', 'statement_source']}}
dispatch = catalog_dispatch(catalog, lambda db, name, args: {'result': []})
def request(mode):
    return dispatch({'fixture': db}, 'search_kbs',
                    {'sources': ['fixture'], 'term': 'bearing', 'mode': mode, 'page_size': 5})
inactive = request('semantic')
assert inactive['sources'][0]['semantic']['index'] == 'semantic-off', inactive
assert inactive['matches'] == [], inactive
assert 'semantic_index' not in sys.modules
assert not (package / 'kb/semantic_index.py').exists()
lexical = request('auto')
assert lexical['matches'][0]['id'] == 'S-1', lexical
assert lexical['sources'][0]['indexes'] == ['ready'], lexical
assert 'semantic_index' not in sys.modules
assert db.execute('PRAGMA query_only').fetchone()[0] == 1
db.close()
'''
        env = dict(os.environ, XDG_CACHE_HOME=str(self.work / 'cache'),
                   XDG_CONFIG_HOME=str(self.work / 'config'))  # the vector setting of this user stays out
        result = subprocess.run([sys.executable, '-B', '-c', script,
                                 str(self.install), str(self.work)],
                                cwd=self.work, env=env, capture_output=True, text=True)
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

    def test_package_lists_each_file_that_a_skill_page_links_to(self):
        files = set(json.loads((ROOT / 'engineering-package.json').read_text())['files'])
        pages = sorted((ROOT / 'skills').glob('*/SKILL.md'))
        self.assertTrue(pages)
        for page in pages:
            for target in re.findall(r'\]\(([^)#\s]+)', page.read_text(encoding='utf-8')):
                if re.match(r'[a-z]+:', target):
                    continue
                linked = (page.parent / target).resolve().relative_to(ROOT).as_posix()
                self.assertIn(linked, files, f'{page.relative_to(ROOT)} links to {target}')

    def test_software_engineer_profile_route_and_catalogue_row(self):
        result = invoke(self.install, self.work, 'route', 'software-engineer')
        self.assertEqual((result['role'], result['mode']), ('software-engineer', 'wait'))
        self.assertEqual(result['profile'].splitlines()[0], '## 8. Software engineer')
        self.assertNotIn('specialist', result)
        from harness.state import digest
        for mode in ('discussion','local-retrieval'):
            active = invoke(self.install, self.work, 'route', 'software-engineer', '--mode', mode)
            self.assertEqual(active['specialist']['id'], 'software-engineering')
            self.assertEqual(active['skill_digests']['software-engineering'], digest(active['specialist']['content']))
        self.assertEqual(result['profile'].count('\n## '), 0)
        catalogue = (self.install / 'profiles/README.md').read_text()
        rows = re.findall(r'^\| (\d+) \| \[', catalogue, re.M)
        self.assertEqual(rows, [str(n) for n in range(1, 14)])
        self.assertIn('| 13 | [Software engineer](disciplines.md) |', catalogue)
        profiles = [e for e in self.manifest['components'] if e['kind'] == 'profile']
        self.assertEqual(len(profiles), 13)
        for name in ('README.md', 'docs/index.md'):
            self.assertIn('[13-profile catalogue]', (ROOT / name).read_text())

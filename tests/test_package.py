"""Qualify package resolution and its local CAD catalogue binding in two layouts."""
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from phase1_wave_fixture import WAVE_ENV, file_digest, load_wave, verify_digest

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


class Phase1WaveValidationTests(unittest.TestCase):
    def test_wave_rejects_missing_relative_and_changed_archive_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / 'wave.json'
            archive = root / 'baseline.zip'
            archive.write_bytes(b'changed archive fixture')
            record = dict(version=1, source_commit='1' * 40, baseline_archive=str(archive),
                          baseline_archive_sha256='0' * 64)
            for value, data, diagnostic in (
                ('relative.json', record, 'absolute path'),
                (str(manifest), dict(record, version=True), 'manifest version 1'),
                (str(manifest), dict(record, source_commit='short'), 'full commit ID'),
                (str(manifest), dict(record, baseline_archive=str(root / 'missing.zip')), 'existing regular file'),
                (str(manifest), record, 'baseline_archive: digest differs'),
                (str(manifest), dict(record, baseline_archive_sha256=file_digest(archive)), 'candidate_archive'),
            ):
                with self.subTest(diagnostic=diagnostic), patch.dict(os.environ, {WAVE_ENV: value}):
                    save(manifest, data)
                    with self.assertRaisesRegex(ValueError, diagnostic):
                        load_wave()

    def test_wave_rejects_project_outside_private_wave_root(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as outside:
            root = Path(temporary).resolve()
            candidate = root / 'candidate.zip'
            baseline = root / 'baseline.zip'
            candidate.write_bytes(b'candidate fixture')
            baseline.write_bytes(b'baseline fixture')
            manifest = root / 'wave.json'
            save(manifest, dict(version=1, source_commit='1' * 40, baseline_archive=str(baseline),
                                baseline_archive_sha256=file_digest(baseline), candidate_archive=str(candidate),
                                candidate_archive_sha256=file_digest(candidate), candidate_runtime=str(root),
                                project=outside, home=str(root), state_root=str(root)))
            with patch.dict(os.environ, {WAVE_ENV: str(manifest)}):
                with self.assertRaisesRegex(ValueError, 'owner-private wave root'):
                    load_wave()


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


class PackageDocumentTests(unittest.TestCase):
    """The settings example, the version and the documents of a release."""

    def test_example_settings_hold_the_defaults_of_the_code(self):
        example = (ROOT / '.env.example').read_text()
        shown = dict(re.findall(r'^(?:# )?([A-Z_]+)=(.*)$', example, re.M))
        read = {}
        for path in [*sorted((ROOT / 'kb').glob('*.py')), *sorted((ROOT / 'tools').rglob('*.py'))]:
            for key, default in re.findall(r"""settings\.(?:value|path)\(["'](\w+)["'], ["']([^"']*)["']""",
                                           path.read_text(encoding='utf-8')):
                read[key] = default
        self.assertGreater(len(read), 15)
        self.assertEqual({key: shown.get(key) for key in read}, read)
        self.assertEqual(set(shown) - set(read), {'APPLY_CHANGES', 'AGENT_COMMAND'})

    def test_one_version_in_the_manifest_the_project_and_the_lock(self):
        from harness.release_checks import numeric_version, version_metadata

        manifest = json.loads((ROOT / 'engineering-package.json').read_text())
        result = version_metadata(ROOT, manifest)
        self.assertEqual(result['display_version'], result['python_version'])
        self.assertEqual(numeric_version(result['display_version']), numeric_version(result['lock_version']))
        self.assertNotEqual(numeric_version('0.6.023'), numeric_version('0.6.24'))

    def test_route_sections_read_a_root_behind_a_link_and_refuse_a_linked_source(self):
        package = runpy.run_path(str(ROOT / 'scripts/package.py'))
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary).resolve()
            real, linked = work / 'real', work / 'linked'
            real.mkdir()
            linked.symlink_to(real, target_is_directory=True)
            (real / 'SKILL.md').write_text('# Fixture\n')
            for root in (real, linked):
                self.assertEqual(package['route_path'](root, 'SKILL.md', {'SKILL.md'}).read_text(), '# Fixture\n')
            (real / 'alias.md').symlink_to(real / 'SKILL.md')
            (work / 'outside.md').write_text('# Outside\n')
            (real / 'escape.md').symlink_to(work / 'outside.md')
            for name in ('alias.md', 'escape.md', '../outside.md'):
                with self.assertRaises(ValueError):
                    package['route_path'](linked, name, {name})

    def test_release_gate_checks_notes_lock_routes_links_and_optional_binding(self):
        self.check_release_gate(linked=False)

    def test_release_gate_accepts_a_root_behind_a_link(self):
        self.check_release_gate(linked=True)

    def check_release_gate(self, *, linked):
        from installers.multiclient.adapter.bind_runtime import HELPER, bind

        package = runpy.run_path(str(ROOT / 'scripts/package.py'))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / 'project'
            root.mkdir()
            if linked:
                link = root.with_name('linked')
                link.symlink_to(root, target_is_directory=True)
                root = link
            version = '0.6.023'
            project = root / 'pyproject.toml'
            project.write_text('[project]\nname = "engineering-skills"\nversion = "0.6.023"\n')
            lock = root / 'uv.lock'
            lock.write_text('[[package]]\nname = "engineering-skills"\nversion = "0.6.23"\n')
            (root / 'README.md').write_text('# Owner opening\n')
            original_readme = (root / 'README.md').read_bytes()
            components = []
            for key in ('engineering-writing', 'engineering-controlled-language', 'engineering-discussion',
                        'software-engineering', 'knowledge-search'):
                name = f'skills/{key}/SKILL.md'
                path = root / name
                path.parent.mkdir(parents=True)
                text = '# ' + key + '\n'
                if key == 'software-engineering':
                    text += ''.join(f'\n## {part.replace("-", " ")}\nProcedure.\n'
                                    for part in package['SOFTWARE_ARCHITECTURE_SECTIONS'])
                path.write_text(text)
                component = dict(id=key, kind='skill', owner='engineering-skills', path=name)
                if key == 'engineering-writing':
                    component['on_request'] = ['engineering-controlled-language']
                components.append(component)
            section_path = 'contracts/route-sections.json'
            routes = root / section_path
            routes.parent.mkdir()
            helper = root / HELPER
            helper.parent.mkdir(parents=True)
            helper.write_bytes(b'# Fixture runtime helper\n')
            code_name = 'harness/fixture.py'
            code = root / code_name
            code.parent.mkdir()
            code.write_bytes(b'# Candidate code\n')
            manifest = dict(id='engineering-skills', version=version, components=components,
                            profile_procedure='skills/engineering-discussion/SKILL.md',
                            files=['README.md', 'CHANGELOG.md', 'engineering-package.json',
                                   section_path, HELPER, code_name, *[row['path'] for row in components]])
            routes.write_bytes(package['route_index_bytes'](package['generate_route_sections'](manifest, root)))
            manifest['route_sections'] = dict(path=section_path, sha256=hashlib.sha256(routes.read_bytes()).hexdigest())
            generated = routes.read_bytes()
            # One command renews the sections and their digest after a change of a skill.
            package_file = root / 'engineering-package.json'
            package_file.write_text(json.dumps(manifest))
            self.assertEqual(package['write_route_sections'](root)['status'], 'UNCHANGED')
            skill = root / components[-1]['path']
            earlier = skill.read_text()
            skill.write_text(earlier + '\n## Added section\n\nText.\n')
            self.assertEqual(package['write_route_sections'](root)['status'], 'CHANGED')
            package['verify_route_sections'](json.loads(package_file.read_bytes()), root=root)
            skill.write_text(earlier)
            self.assertEqual(package['write_route_sections'](root)['status'], 'CHANGED')
            self.assertEqual(routes.read_bytes(), generated)

            def candidate(notes, *, heading=version, more=''):
                (root / 'CHANGELOG.md').write_text(f'# Changelog\n\n## Unreleased\n\n## {heading}\n\n{notes}\n{more}')

            check = package['check_release']
            ordinary = '- Keep current dependent reads consistent across pages.'
            candidate(ordinary)
            verified = check(manifest, version, ordinary, root=root)
            self.assertEqual(verified['status'], 'PASS')
            self.assertEqual(verified, check(manifest, version, ordinary, root=root))
            self.assertEqual((root / 'README.md').read_bytes(), original_readme)
            omitted = dict(manifest, files=[name for name in manifest['files'] if name != 'CHANGELOG.md'])
            with self.assertRaisesRegex(ValueError, 'omits the changelog'):
                check(omitted, version, ordinary, root=root)
            with self.assertRaisesRegex(ValueError, 'differs from the approved release notes'):
                check(manifest, version, '- Different approval.', root=root)
            with self.assertRaisesRegex(ValueError, 'public package version'):
                check(manifest, '0.6.24', ordinary, root=root)
            with self.assertRaisesRegex(ValueError, 'reader upgrade action'):
                check(manifest, version, ordinary, breaking=True, root=root)
            upgrade = '### Upgrade\n\n- Send direction with the versioned request.\n\n### Breaking changes\n\n- Direction is required.'
            candidate(upgrade)
            self.assertEqual(check(manifest, version, upgrade, breaking=True, root=root)['status'], 'PASS')
            docs_only = '- Update installation instructions for approved clients.'
            candidate(docs_only)
            self.assertEqual(check(manifest, version, docs_only, root=root)['status'], 'PASS')
            private = '- Add an internal release note at tmp/owner-release.md.'
            candidate(private)
            self.assertRegex(' '.join(check(manifest, version, private, root=root)['warnings']), 'disclosure')
            candidate(ordinary, more='\n## 0.6.23\n\n- Duplicate.\n')
            with self.assertRaisesRegex(ValueError, 'repeats a release version'):
                check(manifest, version, ordinary, root=root)
            candidate(ordinary, heading='0.6.22')
            with self.assertRaisesRegex(ValueError, 'no entry'):
                check(manifest, version, ordinary, root=root)
            candidate(ordinary)
            lock.write_text(lock.read_text().replace('0.6.23', '0.6.24'))
            with self.assertRaisesRegex(ValueError, 'lock has a different release version'):
                check(manifest, version, ordinary, root=root)
            lock.write_text(lock.read_text().replace('0.6.24', '0.6.23'))
            routes.write_bytes(generated + b'\n')
            with self.assertRaisesRegex(ValueError, 'section map differs'):
                check(manifest, version, ordinary, root=root)
            routes.write_bytes(generated)
            (root / 'README.md').write_text('# Owner opening\n\n[Guide](omitted.md)\n')
            with self.assertRaisesRegex(ValueError, 'broken relative links'):
                check(manifest, version, ordinary, root=root)
            (root / 'README.md').write_bytes(original_readme)
            manifest_path = root / 'engineering-package.json'
            manifest_raw = json.dumps(manifest).encode()
            manifest_path.write_bytes(manifest_raw)
            binding = root / '.engineering-skills' / 'binding.json'
            installed = bind(root, root)
            runtime = root / installed['runtime_path']
            original_binding = binding.read_bytes()
            record = json.loads(original_binding)
            self.assertEqual(check(manifest, version, ordinary, binding=binding, root=root)['bound_runtime'], 'verified')
            binding.write_text(json.dumps(dict(record, package_version='0.6.22')))
            with self.assertRaisesRegex(ValueError, 'bound runtime release version differs'):
                check(manifest, version, ordinary, binding=binding, root=root)
            binding.write_text(json.dumps(dict(record, code_binding_version=True)))
            with self.assertRaisesRegex(ValueError, 'expected project code binding version 1'):
                check(manifest, version, ordinary, binding=binding, root=root)
            incomplete = {name: pin for name, pin in record['code_sha256'].items() if name != code_name}
            binding.write_text(json.dumps(dict(record, code_sha256=incomplete)))
            with self.assertRaisesRegex(ValueError, 'bound runtime code coverage differs'):
                check(manifest, version, ordinary, binding=binding, root=root)
            binding.write_bytes(original_binding)

            manifest_path.write_bytes(manifest_raw + b'\n')
            with self.assertRaisesRegex(ValueError, 'bound manifest digest differs'):
                check(manifest, version, ordinary, binding=binding, root=root)
            manifest_path.write_bytes(manifest_raw)
            candidate_code = code.read_bytes()
            code.write_bytes(b'# Revised candidate code at the same release version\n')
            with self.assertRaisesRegex(ValueError, 'bound code digest differs.*harness/fixture.py'):
                check(manifest, version, ordinary, binding=binding, root=root)
            code.write_bytes(candidate_code)
            (runtime / code_name).write_bytes(b'# Changed bound code\n')
            with self.assertRaisesRegex(ValueError, 'bound code bytes differ.*harness/fixture.py'):
                check(manifest, version, ordinary, binding=binding, root=root)
            (runtime / code_name).write_bytes(candidate_code)
            self.assertEqual(check(manifest, version, ordinary, binding=binding, root=root)['bound_runtime'], 'verified')

    def test_installation_documents_name_no_fixed_release(self):
        for name in ('MANUAL-VALIDATION.md', 'installers/multiclient/README.md'):
            text = (ROOT / name).read_text()
            self.assertEqual(re.findall(r'engineering-skills-\d[\w.-]*', text), [], name)
            self.assertIn('engineering-skills-VERSION.zip.sha256', text)
        manual = (ROOT / 'MANUAL-VALIDATION.md').read_text()
        self.assertRegex(manual, r'KB_TEST_DB=\S+ uv run .*scripts/run_tests\.py --fail-on-skip '
                                 r'tests/engineering/test_installed_structural_footing\.py')
        self.assertNotIn('bundled database', manual)

    def test_broken_links_names_each_absent_target(self):
        package = runpy.run_path(str(ROOT / 'scripts/package.py'))
        pages = {'docs/a.md': '[b](b.md#part) [up](../README.md) [folder](../docs) [gone](gone.md) [web](https://x.y/z.md) '
                              '`[code](none.md)` <img src="gone.svg">\n```\n[block](none.md)\n```\n', 'docs/b.md': '[top](#here)',
                 'README.md': ''}
        self.assertEqual(package['broken_links'](pages, pages.get), {'count': 2, 'items': [
            {'file': 'docs/a.md', 'link': 'gone.md'}, {'file': 'docs/a.md', 'link': 'gone.svg'}]})
        pages = {'a.md': "[r]: gone.md\n[s]: <b c.md> 'Title'\n[w]: https://x.y/z.md\n[t](b%20c.md) [u](<b c.md>) "
                         "[v](lost%20c.md) <a href='lost.html'>x</a>\n", 'b c.md': ''}
        self.assertEqual({row['link'] for row in package['broken_links'](pages, pages.get)['items']},
                         {'gone.md', 'lost%20c.md', 'lost.html'})


class PackageTests(unittest.TestCase):
    def test_candidate_archive_receipt(self):
        metas=[json.loads((ROOT/'installers'/name/'CANDIDATE.json').read_text()) for name in ('codex-cli','multiclient')]
        name=metas[0]['candidate_archive']; target=self.work/name
        self.assertTrue(all(m['candidate_archive_receipt']==name+'.sha256' for m in metas))
        if self.wave:
            self.assertEqual(self.archive.name, name)
            self.archive_copy()
        else:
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
        self.wave = load_wave()
        if self.wave:
            self.install = self.wave['candidate_runtime']
            self.archive = self.wave['candidate_archive']
            self.build = self.wave['candidate_build']
            self.addCleanup(verify_digest, self.archive, self.wave['candidate_archive_sha256'], 'candidate_archive')
        else:
            self.install = self.work / 'installed'
            self.archive = self.work / 'release.zip'
            self.build = invoke(ROOT, self.work, 'build', self.archive)
        self.manifest = json.loads((ROOT / 'engineering-package.json').read_text())
        with ZipFile(self.archive) as archive:
            self.assertEqual(sorted(archive.namelist()), sorted(self.manifest['files']))
            for name in archive.namelist():
                self.assertFalse({'_local','.git','__pycache__'}.intersection(Path(name).parts))
                self.assertNotIn(str(ROOT.parent).encode(), archive.read(name))
            if not self.wave:
                archive.extractall(self.install)

    def archive_copy(self):
        if not self.wave:
            return self.archive
        target = self.work / self.archive.name
        shutil.copyfile(self.archive, target)
        receipt = self.archive.with_name(self.archive.name + '.sha256')
        shutil.copyfile(receipt, self.work / receipt.name)
        return target

    def mutable_install(self):
        if self.wave:
            self.install = Path(shutil.copytree(self.install, self.work / 'installed'))

    def test_license_bytes_from_checkout_archive_and_relocated_builder(self):
        accepted = (ROOT / 'LICENSE').read_bytes()
        self.assertIn('LICENSE', self.manifest['files'])
        with ZipFile(self.archive) as source:
            self.assertEqual(source.read('LICENSE'), accepted)
        self.assertEqual((self.install / 'LICENSE').read_bytes(), accepted)
        relocated = self.work / 'relocated.zip'
        if self.wave:
            self.mutable_install()
            build = runpy.run_path(str(self.install / 'scripts/package.py'))['build']
            with patch.dict(build.__globals__, write_archive=lambda destination, entries: {'entries': dict(entries)}):
                prepared = build(self.manifest, relocated)
            self.assertEqual(prepared['broken_links'], {'count': 0, 'items': []})
            self.assertEqual(prepared['entries']['LICENSE'].read_bytes(), accepted)
            self.assertFalse(relocated.exists())
            return
        rebuilt = invoke(self.install, self.work, 'build', relocated)
        self.assertEqual(rebuilt['broken_links'], {'count': 0, 'items': []})
        with ZipFile(relocated) as candidate:
            self.assertEqual(candidate.read('LICENSE'), accepted)

    def test_candidate_receipt_refuses_archive_with_replaced_license_bytes(self):
        target = self.archive_copy()
        revised = target.with_suffix('.revised.zip')
        with ZipFile(self.archive) as source, ZipFile(revised, 'w') as destination:
            for name in source.namelist():
                payload = source.read(name)
                destination.writestr(name, payload + b'\nDifferent fixture license terms.\n' if name == 'LICENSE' else payload)
        with ZipFile(self.archive) as source, ZipFile(revised) as destination:
            self.assertEqual([name for name in source.namelist() if source.read(name) != destination.read(name)], ['LICENSE'])
        revised.replace(target)
        checked = subprocess.run(['sha256sum', '-c', target.name + '.sha256'],
                                 cwd=self.work, capture_output=True, text=True)
        self.assertNotEqual(checked.returncode, 0)
        self.assertIn(target.name + ': FAILED', checked.stdout)

    def test_missing_manifest_license_copy_refuses_archive_and_receipt(self):
        self.mutable_install()
        modified = dict(self.manifest, files=[name for name in self.manifest['files'] if name != 'LICENSE'])
        save(self.install / 'engineering-package.json', modified)
        output = self.work / 'omitted-license.zip'
        invoke(self.install, self.work, 'build', output, error='LICENSE: absent from files of engineering-package.json')
        self.assertFalse(output.exists())
        self.assertFalse((self.work / 'omitted-license.zip.sha256').exists())

    def test_missing_listed_license_source_refuses_archive_and_receipt(self):
        self.mutable_install()
        (self.install / 'LICENSE').unlink()
        output = self.work / 'missing-license.zip'
        invoke(self.install, self.work, 'build', output, error='controlled-language-grammars.json: LICENSE: absent.')
        self.assertFalse(output.exists())
        self.assertFalse((self.work / 'missing-license.zip.sha256').exists())

    def test_build_writes_a_receipt_and_leaves_no_local_settings_and_no_broken_link(self):
        receipt = self.archive.with_name(self.archive.name + '.sha256')
        self.assertEqual((self.build['receipt'], self.build['broken_links']), (str(receipt), {'count': 0, 'items': []}))
        self.assertEqual(receipt.read_text(), f"{file_digest(self.archive)}  {self.archive.name}\n")
        self.assertTrue((self.install / '.env.example').is_file())
        self.assertFalse([path for name in ('.env', '.env.local') for path in self.install.rglob(name)])
        # The installed copy builds a package too. A manifest with a local settings file stops the build with its name.
        self.mutable_install()
        target = self.archive_copy()
        target.unlink()
        invoke(self.install, self.work, 'build', target, error='digest receipt already exists')
        self.assertFalse(target.exists())
        for name in ('.env', 'tools/.env.local'):
            (self.install / name).write_text('KEY=private\n')
            save(self.install / 'engineering-package.json', dict(self.manifest, files=[*self.manifest['files'], name]))
            invoke(self.install, self.work, 'build', self.work / 'other.zip', error=name + '. It holds .env.example')
            self.assertFalse((self.work / 'other.zip').exists())

    def test_each_packaged_program_finds_its_local_imports(self):
        """A program below kb/ that imports a module outside the package stops at its first line in an installed copy."""
        modules = {path.stem for path in (ROOT / 'kb').glob('*.py')}
        absent = {}
        for name in self.manifest['files']:
            if re.fullmatch(r'kb/\w+\.py', name):
                for node in ast.walk(ast.parse((self.install / name).read_text(encoding='utf-8'))):
                    named = ([alias.name for alias in node.names] if isinstance(node, ast.Import) else
                             [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else [])
                    if missing := [module for module in named if module in modules and f'kb/{module}.py' not in self.manifest['files']]:
                        absent.setdefault(name, []).extend(missing)
        self.assertEqual(absent, {})

    def test_an_installed_copy_runs_one_iteration_in_the_project_of_a_user(self):
        self.mutable_install()
        def digests():
            return {str(path.relative_to(self.install)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in self.install.rglob('*') if path.is_file() and '_local' not in path.parts}

        def run(program, *arguments):
            done = subprocess.run([sys.executable, '-B', str(self.install / 'kb' / program), *map(str, arguments)], cwd=self.work,
                                  env=env, capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return done.stdout

        before = digests()
        env = {key: value for key, value in os.environ.items() if key != 'ENGINEERING_SKILLS_BINDING'}
        env.update(HOME=str(self.work), XDG_CACHE_HOME=str(self.work / 'cache'), XDG_CONFIG_HOME=str(self.work / 'config'))
        # A stored file holds `~` for the home folder and a relative path for a place below the program.
        for place, project in (('~/', self.work / 'greenhouse'), ('_local/', self.install / '_local/greenhouse')):
            with self.subTest(place):
                self.one_iteration(project, run, place)
        run('engine_loop.py', '--help')
        self.assertEqual(digests(), before)

    def one_iteration(self, project, run, place):
        folder = project / 'kb/mosses'
        folder.mkdir(parents=True)
        (project / '_local').mkdir()
        run('ontology.py', '--db', folder / 'mosses.sqlite3', 'init')
        save(folder / 'checks.json', {})
        save(folder / 'sources.jsonl', dict(id='S-1', path='s1.html'))
        (project / '.gitignore').write_text('/tmp/\n/_local/\n')
        git = ['git', '-C', str(project), '-c', 'user.name=t', '-c', 'user.email=t@example.org']
        for arguments in (['init', '-q'], ['add', '.gitignore', 'kb/mosses/checks.json', 'kb/mosses/sources.jsonl'], ['commit', '-qm', 'start']):
            subprocess.run([*git, *arguments], check=True, capture_output=True)
        entry, = json.loads(run('improve.py', '--root', project, 'targets'))['kbs']
        save(project / '_local/iteration.json', dict(iterations=[dict(
            {key: entry[key] for key in ('kb', 'db', 'build_out')}, input=[dict(kind='sources', ids=['S-1'])],
            target=[dict(kind='checks', names=['source.closure'])])]))
        config = json.loads((self.install / 'tools/improvement-loop/run-config.json').read_text())
        save(project / '_local/run.json', dict(config, iteration_tests='kb'))
        call = ('improve.py', '--root', project, '--iteration', '_local/iteration.json', '--run-config', '_local/run.json', '--out', entry['loop_dir'])
        run(*call)
        loop = project / entry['loop_dir']
        for step in ('measure', 'measure-after'):
            measured = json.loads((loop / f'iteration-1/{step}/measures.json').read_text())
            self.assertNotIn('gate', measured['errors'])
            self.assertEqual(measured['gate']['checks']['source.closure']['status'], 'CLOSED')
            self.assertTrue(measured['gate']['checks']['source.closure']['defects_file'].startswith(place))
        self.assertEqual({row['step']: row['status'] for row in json.loads((loop / 'state.json').read_text())['finished']}, dict.fromkeys((
            'start', 'measure', 'findings', 'select', 'builder-change', 'content-change', 'measure-after', 'close', 'report'), 'done'))
        self.assertEqual(json.loads((loop / 'iteration-1/report.json').read_text())['identity']['database_commit']['status'], 'not committed')
        self.assertEqual(subprocess.run([*git, 'rev-list', '--count', 'HEAD'], capture_output=True, text=True).stdout, '1\n')
        self.assertEqual([row['kb'] for row in json.loads(run('gaps.py', '--project', project))], [entry['name']])
        # A call after a stop reads the outputs of the finished steps from the state file.
        state = json.loads((loop / 'state.json').read_text())
        save(loop / 'state.json', dict(state, complete=False, finished=state['finished'][:2]))
        run(*call)
        self.assertEqual({row['status'] for row in json.loads((loop / 'state.json').read_text())['finished']}, {'done'})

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

        if self.wave:
            project = self.wave['project']
            settings = project / '.engineering-skills'
            self.assertEqual(settings.resolve(), settings)
            binding_path = settings / 'binding.json'
            self.assertEqual(binding_path.resolve(), binding_path)
            binding_bytes = binding_path.read_bytes()
            data_path = settings / 'data.json'
            self.assertFalse(data_path.is_symlink())
            data_bytes = data_path.read_bytes() if data_path.exists() else None
            binding = json.loads(binding_bytes)
            relative = Path(binding['runtime_path'])
            self.assertFalse(relative.is_absolute())
            self.assertNotIn('..', relative.parts)
            self.assertTrue(relative.is_relative_to(Path('.engineering-skills/runtime')))
            self.assertFalse((project / relative).resolve().is_relative_to(self.install))
            self.assertEqual(binding['package_version'], self.wave['candidate_build']['version'])
            interpreter = self.wave['interpreter']
            env = dict(os.environ, HOME=str(self.wave['home']), XDG_STATE_HOME=str(self.wave['state_root']))
            for name in ('PYTHONPATH', 'ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
                env.pop(name, None)
        else:
            project = self.work/'bound-project'
            project.mkdir()
            binder = self.install/'installers/multiclient/adapter/bind_runtime.py'
            bound = subprocess.run([sys.executable, '-B', str(binder), '--project', str(project),
                                    '--runtime', str(self.install)], cwd=self.work,
                                   capture_output=True, text=True)
            self.assertEqual(bound.returncode, 0, bound.stderr)
            binding = json.loads(bound.stdout)
            interpreter = sys.executable
            env = None
        helper = project/'.engineering-skills/run.py'
        def routed(detail):
            reply = subprocess.run([interpreter, '-B', str(helper), 'scripts/package.py', 'route', 'architect',
                                    '--detail', detail], cwd=project, env=env, capture_output=True, text=True)
            self.assertEqual(reply.returncode, 0, reply.stderr)
            return json.loads(reply.stdout), reply.stderr
        self.assertNotIn('runtime_state', routed('full')[0])
        changed = 'README.md'
        edited = project/binding['runtime_path']/changed
        self.assertEqual(edited.resolve(), edited)
        original = edited.read_bytes()
        if self.wave:
            self.assertEqual(hashlib.sha256(original).hexdigest(), binding['code_sha256'][changed])
        mutation = original + b'\nchanged\n'
        edited.write_bytes(mutation)
        try:
            for detail in ('full', 'compact'):
                reply, message = routed(detail)
                self.assertEqual((reply['runtime_state'], reply['runtime_changed_files']), ('MODIFIED', [changed]))
                self.assertIn('1 files of this runtime differ', reply['runtime_message'])
                self.assertIn(changed, message)
        finally:
            self.assertEqual(edited.resolve(), edited)
            verify_digest(edited, hashlib.sha256(mutation).hexdigest(), 'temporary README mutation')
            edited.write_bytes(original)
            self.assertEqual(edited.read_bytes(), original)
            if self.wave:
                self.assertEqual(binding_path.read_bytes(), binding_bytes)
                self.assertEqual(data_path.read_bytes() if data_path.exists() else None, data_bytes)
        help_result = subprocess.run([interpreter, '-B', str(helper), 'kb/search_index.py', '--help'],
                                     cwd=project, env=env, capture_output=True, text=True)
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('build', help_result.stdout)
        discovery_help = subprocess.run([interpreter, '-B', str(helper), 'kb/discovery.py', '--help'],
                                        cwd=project, env=env, capture_output=True, text=True)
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
        self.mutable_install()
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
        self.mutable_install()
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

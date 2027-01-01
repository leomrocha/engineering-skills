"""Exercise installed drafting selection with synthetic replies and no agent hooks."""
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import scripts.package as package

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / 'installers/multiclient/adapter'
SHARED = 'engineering-controlled-language'
WRITING = 'engineering-writing'
DISCUSSION = 'engineering-discussion'
FORMAT = 'engineering-format'
COLUMNS = '| Task ID | Name | What it is | Work done | Work todo | Problems | Model | Status |'
ANSWER = 'The fixture gauge indicated 8 kPa at the test port.'
CORRECTION = 'The fixture gauge indicated 9 kPa at the test port.'
WAIT = 'Mechanical engineer selected.'


def run(cwd, *args, status=0):
    env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1')
    completed = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    if completed.returncode != status:
        raise AssertionError((args, completed.returncode, completed.stdout, completed.stderr))
    return completed.stderr if status else completed.stdout


def skill_path(skill):
    return Path('skills') / skill / 'SKILL.md'


def fixture_delivery(flow, text, review):
    """Record review ownership for a fixture reply. This does not run an agent."""
    if flow:
        review(flow[0], text)
    return text


class ControlledLanguageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='controlled-language-smoke-')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()

    def verify_delivery(self, skills, text, expected):
        with patch('subprocess.Popen', side_effect=AssertionError('review started a process')), \
                patch('socket.socket', side_effect=AssertionError('review opened a socket')):
            reviews = []
            output = fixture_delivery(skills, text, lambda owner, draft: reviews.append((owner, draft)))
        self.assertEqual(output, expected)
        self.assertEqual(reviews, [(skills[0], expected)] if skills else [])

    def test_separately_copied_writing_and_discussion(self):
        for skill, draft, scope in (
                (WRITING, ANSWER, 'Answer the requested deliverable in its requested mode and scope.'),
                (DISCUSSION, CORRECTION, 'Answer in the requested mode and scope.')):
            with self.subTest(skill=skill):
                installed = self.work / skill / 'skills' / skill / 'SKILL.md'
                installed.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / skill_path(skill), installed)
                self.assertEqual(list(installed.parent.iterdir()), [installed])
                self.assertFalse((self.work / skill / 'AGENTS.md').exists())
                self.assertFalse((self.work / skill / '.engineering-skills').exists())
                self.assertFalse((installed.parent.parent / SHARED).exists())
                text = installed.read_text()
                self.assertIn('use this standalone fallback:', text)
                self.assertIn(scope, text)
                self.assertRegex(text, r'Trace (?:material )?claims to evidence at the same scope\.')
                self.assertIn('The outer ' + skill.removeprefix('engineering-').capitalize()
                              + ' skill owns the request and revision', text)
                self.assertIn('performs one bounded review of the rendered answer', text)
                self.assertIn('Match every requested deliverable to the passage that supplies it.', text)
                self.verify_delivery([skill], draft, draft)

    def test_startup_fragments_share_scope_and_fallback(self):
        fragments = [(ROOT / 'installers' / client / 'adapter/AGENTS.fragment.md').read_text()
                     for client in ('codex-cli', 'multiclient')]
        for fragment in fragments:
            self.assertIn('Summaries and other non-engineering tasks do not activate', fragment)
            self.assertIn('A role-only request waits without reviewing a deliverable.', fragment)
            self.assertIn('For answer, audit, or plan, do not write files', fragment)
            self.assertIn('Writing and role selection require no database.', fragment)
        paragraphs = [next(p for p in f.split('\n\n') if p.startswith('For engineering answers'))
                      for f in fragments]
        self.assertEqual(paragraphs[0], paragraphs[1])

    def test_route_wait_and_fallback_reconciliation(self):
        cmd = [sys.executable, '-B', ROOT / 'scripts/package.py']
        wait = json.loads(run(self.work, *cmd, 'route', 'mechanical-engineer'))
        self.assertEqual(set(wait), {'mode', 'profile', 'role'})
        self.assertEqual(wait['mode'], 'wait')
        release = self.work / 'release.zip'
        run(self.work, *cmd, 'build', release)
        local = self.work / 'runtime'
        with ZipFile(release) as archive:
            archive.extractall(local)
        writing = local / skill_path(WRITING)
        writing.write_text(writing.read_text().replace('one bounded review', 'two bounded reviews'))
        local_cmd = (sys.executable, '-B', local / 'scripts/package.py')
        # Keep the route map valid so this check reaches the standalone fallback contract.
        # The isolated runtime contains a disposable copy of the package.
        manifest_path = local / 'engineering-package.json'
        manifest = json.loads(manifest_path.read_text())
        route_index = package.route_index_bytes(package.generate_route_sections(manifest, root=local))
        (local / 'contracts/route-sections.json').write_bytes(route_index)
        manifest['route_sections']['sha256'] = hashlib.sha256(route_index).hexdigest()
        manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')
        diagnostic = run(self.work, *local_cmd, 'build', self.work / 'drifted.zip', status=2)
        self.assertIn('engineering-writing: missing standalone owner review or deliverable passage check', diagnostic)

        writing.write_text((ROOT / skill_path(WRITING)).read_text())
        original = writing.read_text()

        def refresh_local_map():
            manifest_path = local / 'engineering-package.json'
            manifest = json.loads(manifest_path.read_text())
            route_index = package.route_index_bytes(package.generate_route_sections(manifest, root=local))
            (local / 'contracts/route-sections.json').write_bytes(route_index)
            manifest['route_sections']['sha256'] = hashlib.sha256(route_index).hexdigest()
            manifest_path.write_text(json.dumps(manifest, indent=2) + '\n')

        for old, replacement in (
            ('performs one bounded review of the rendered answer', 'performs a review of the rendered answer'),
            ('Match every requested deliverable to the passage that supplies it',
             'Check the requested deliverables against the answer'),
        ):
            with self.subTest(missing=old):
                writing.write_text(original.replace(old, replacement))
                refresh_local_map()
                destination = self.work / ("drifted-" + str(len(old)) + ".zip")
                diagnostic = run(self.work, *local_cmd, 'build', destination, status=2)
                self.assertIn('engineering-writing: missing standalone owner review or deliverable passage check',
                              diagnostic)
        writing.write_text(original)

    def test_adopted_project_from_subdirectory_and_direct_format(self):
        project = self.work / 'project'
        nested = project / 'design' / 'replies'
        nested.mkdir(parents=True)
        startup = project / 'AGENTS.md'
        owner_text = '# Owner instructions\nKeep this heading.\n'
        startup.write_text(owner_text)
        runtime = ROOT

        # The owner copied the writing skill into the project before the setup.
        installed = project / '.agents/skills'
        shutil.copytree(runtime / 'skills' / WRITING, installed / WRITING)
        writing = installed / WRITING / 'SKILL.md'
        identity = writing.stat().st_ino
        stage = self.work / 'stage'
        setup = (sys.executable, '-B', ADAPTER / 'project_setup.py')
        plan = json.loads(run(project, *setup, 'stage', '--client', 'codex-cli', '--project',
                              project, '--stage-dir', stage, '--runtime', runtime,
                              '--skill', WRITING, '--skill', DISCUSSION, '--skill', FORMAT,
                              '--adopt-installed'))
        self.assertEqual(plan['adopted_paths'], [f'.agents/skills/{WRITING}'])
        result = json.loads(run(project, *setup, 'apply', '--stage-dir', stage,
                                '--approval', plan['plan_id']))
        self.assertEqual(result['status'], 'APPLIED')
        self.assertEqual(writing.stat().st_ino, identity)
        self.assertTrue(startup.read_text().startswith(owner_text))
        self.assertFalse((installed / SHARED).exists())
        self.assertFalse((project / '.codex/hooks.json').exists())
        self.assertFalse((project / '.codex/config.toml').exists())
        self.assertFalse((project / '.git/hooks').exists())
        self.assertEqual(nested.joinpath('../../AGENTS.md').resolve().parent, project.resolve())

        helper = startup.parent / '.engineering-skills/run.py'
        package = (sys.executable, '-B', helper, 'scripts/package.py')
        route = json.loads(run(nested, *package, 'route', 'mechanical-engineer',
                               '--mode', 'discussion'))
        self.assertEqual(route['procedure']['id'], DISCUSSION)
        self.assertEqual(route['procedure']['on_request'], [SHARED, WRITING])
        self.assertEqual(route['drafting'],
                         [{'id': key, 'path': str(skill_path(key))} for key in (WRITING, SHARED)])
        shared = json.loads(run(nested, *package, 'resolve', SHARED))
        self.assertEqual(shared['path'], str(skill_path(SHARED)))
        self.assertEqual(shared['content'], (runtime / skill_path(SHARED)).read_text())
        self.assertEqual(writing.read_text(), (runtime / skill_path(WRITING)).read_text())
        self.assertIn('reuse that owner', shared['content'])
        self.verify_delivery([WRITING, SHARED], ANSWER, ANSWER)
        self.verify_delivery([DISCUSSION, WRITING, SHARED], CORRECTION, CORRECTION)

        local = json.loads(run(nested, *package, 'route', 'mechanical-engineer',
                               '--mode', 'local-retrieval'))
        self.assertEqual(local['procedure']['id'], 'knowledge-search')
        self.assertEqual(local['drafting'], route['drafting'])
        wait = json.loads(run(nested, *package, 'route', 'mechanical-engineer'))
        self.assertEqual(set(wait), {'mode', 'profile', 'role'})
        self.verify_delivery([], WAIT, WAIT)

        format_instructions = (installed / FORMAT / 'SKILL.md').read_text()
        self.assertIn('A direct Format request owns one review', format_instructions)
        self.assertIn('pass the rendered output and applicable checks to the existing owner',
                      format_instructions)
        fields = dict(result='Gauge inspection complete.', component='Fixture gauge', detail='Closed',
                      classification='observed fact', conditions='8 kPa at the test port', claim='8 kPa',
                      issuer='Fixture log', locator='row 2', task_id='B3', what='Reading of one gauge',
                      action='Read gauge', todo='-', problems='-', model='Synthetic fixture', state='DONE')
        record = nested / 'record.json'
        record.write_text(json.dumps(fields))
        rendered = run(nested, sys.executable, '-B', installed / FORMAT / 'render.py',
                       'execution-status', record)
        self.assertEqual(json.loads(record.read_text()), fields)
        self.assertEqual(rendered, '# Execution Status\n\nGauge inspection complete.\n\n'
                         '1. Component and scope — Fixture gauge.\n'
                         '2. Open work and closure owner — Closed.\n'
                         '3. Evidence class — observed fact.\n'
                         '4. Conditions and units — 8 kPa at the test port.\n'
                         '5. Source claim — 8 kPa (Fixture log, row 2).\n\n'
                         f'{COLUMNS}\n|---|---|---|---|---|---|---|---|\n'
                         '| B3 | Fixture gauge | Reading of one gauge | Read gauge | - | - | Synthetic fixture | DONE |\n')
        self.verify_delivery([FORMAT, SHARED], rendered, rendered)
        self.verify_delivery([WRITING, FORMAT, SHARED], rendered, rendered)

        # A missing helper target leaves
        # text drafting intact. A missing binding then blocks the runtime itself.
        diagnostic = run(nested, sys.executable, '-B', helper, 'kb/missing-fixture.py',
                         'lookup', status=2)
        self.assertIn('runtime command missing', diagnostic)
        self.verify_delivery([WRITING, SHARED], ANSWER, ANSWER)
        (helper.parent / 'binding.json').unlink()
        diagnostic = run(nested, *package, 'resolve', SHARED, status=3)
        self.assertIn('project runtime binding unavailable', diagnostic)
        self.assertIn('use this standalone fallback:', writing.read_text())
        self.verify_delivery([WRITING], ANSWER, ANSWER)

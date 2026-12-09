"""Exercise installed drafting selection with synthetic replies and no agent hooks."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / 'installers/multiclient/adapter'
CLI = Path(os.environ.get(
    'SKILLS_CLI_PATH',
    ROOT / 'installers/multiclient/tooling/node_modules/skills/bin/cli.mjs',
)).resolve()
SHARED = 'engineering-controlled-language'
WRITING = 'engineering-writing'
DISCUSSION = 'engineering-discussion'
FORMAT = 'engineering-format'
COLUMNS = '| Vague | Nom | Tâches exécutées ici | Modèle | Statut |'
ANSWER = 'The fixture gauge indicated 8 kPa at the test port.'
CORRECTION = 'The fixture gauge indicated 9 kPa at the test port.'
WAIT = 'Mechanical engineer selected.'


def run(cwd, *args, status=0):
    env = dict(os.environ, DISABLE_TELEMETRY='1', DO_NOT_TRACK='1', npm_config_offline='true')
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
        self.work = Path(temp.name)

    def verify_delivery(self, skills, text, expected):
        with patch('subprocess.Popen', side_effect=AssertionError('review started a process')), \
                patch('socket.socket', side_effect=AssertionError('review opened a socket')):
            reviews = []
            output = fixture_delivery(skills, text, lambda owner, draft: reviews.append((owner, draft)))
        self.assertEqual(output, expected)
        self.assertEqual(reviews, [(skills[0], expected)] if skills else [])

    def test_separately_copied_writing_and_discussion(self):
        for skill, draft in ((WRITING, ANSWER), (DISCUSSION, CORRECTION)):
            with self.subTest(skill=skill):
                installed = self.work / skill / 'skills' / skill / 'SKILL.md'
                installed.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / skill_path(skill), installed)
                self.assertEqual(list(installed.parent.iterdir()), [installed])
                self.assertFalse((self.work / skill / 'AGENTS.md').exists())
                self.assertFalse((self.work / skill / '.engineering-skills').exists())
                self.assertFalse((installed.parent.parent / SHARED).exists())
                text = installed.read_text()
                self.assertIn('Otherwise use the embedded procedure below.', text)
                self.assertIn('Put the requested result or engineering judgment first.', text)
                self.assertIn('Check material claims against evidence at the same scope.', text)
                self.assertIn('Resolve the meaning and part of speech of a doubtful word', text)
                self.assertIn('The owner performs one bounded review', text)
                self.verify_delivery([skill], draft, draft)

    def test_startup_fragments_share_scope_and_fallback(self):
        fragments = [(ROOT / 'installers' / client / 'adapter/AGENTS.fragment.md').read_text()
                     for client in ('codex-cli', 'multiclient')]
        for fragment in fragments:
            self.assertIn('Summaries and other non-engineering tasks do not activate', fragment)
            self.assertIn('A role-only request waits without reviewing a deliverable.', fragment)
            self.assertIn('For answer, audit, or plan, do not write files', fragment)
            self.assertIn('Text-only skills remain available.', fragment)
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
            for path in ('scripts/package.py', 'engineering-package.json',
                         *(str(skill_path(s)) for s in (SHARED, WRITING, DISCUSSION))):
                archive.extract(path, local)
        writing = local / skill_path(WRITING)
        writing.write_text(writing.read_text().replace('one bounded review', 'two bounded reviews'))
        local_cmd = (sys.executable, '-B', local / 'scripts/package.py')
        with ZipFile(release) as archive:
            for path in archive.namelist():
                if path.startswith('profiles/'):
                    archive.extract(path, local)
        self.assertEqual(json.loads(run(self.work, *local_cmd, 'route', 'mechanical-engineer')), wait)
        diagnostic = run(self.work, *local_cmd, 'build', self.work / 'drifted.zip', status=2)
        self.assertIn('engineering-writing: drafting fallback differs', diagnostic)

    @unittest.skipUnless(CLI.is_file() and shutil.which('node'), 'requires an existing local Skills CLI')
    def test_adopted_project_from_subdirectory_and_direct_format(self):
        project = self.work / 'project'
        nested = project / 'design' / 'replies'
        nested.mkdir(parents=True)
        startup = project / 'AGENTS.md'
        owner_text = '# Owner instructions\nKeep this heading.\n'
        startup.write_text(owner_text)
        archive = self.work / 'release.zip'
        run(project, sys.executable, '-B', ROOT / 'scripts/package.py', 'build', archive)
        runtime = self.work / 'runtime'
        # Exercise the real package and installer with a reduced runtime and
        # a synthetic common database. No source corpus is needed for routing.
        with ZipFile(archive) as release:
            for path in release.namelist():
                if path in ('engineering-package.json', 'scripts/package.py') or path.startswith(
                    ('profiles/', 'skills/')
                ):
                    release.extract(path, runtime)
        database = runtime / 'kb/engineering/engineering.sqlite3'
        database.parent.mkdir()
        with sqlite3.connect(database) as connection:
            connection.execute('CREATE TABLE fixture (label TEXT)')
        connection.close()

        run(project, 'node', CLI, 'add', runtime, '--agent', 'codex', '--copy', '--yes', '--skill', WRITING)
        installed = project / '.agents/skills'
        writing = installed / WRITING / 'SKILL.md'
        identity = writing.stat().st_ino
        stage = self.work / 'stage'
        setup = (sys.executable, '-B', ADAPTER / 'project_setup.py')
        plan = json.loads(run(project, *setup, 'stage', '--client', 'codex-cli', '--project',
                              project, '--stage-dir', stage, '--cli', CLI, '--runtime', runtime,
                              '--skill', WRITING, '--skill', DISCUSSION, '--skill', FORMAT,
                              '--adopt-installed'))
        self.assertEqual(plan['adopted_paths'], [f'.agents/skills/{WRITING}'])
        result = json.loads(run(project, *setup, 'apply', '--stage-dir', stage,
                                '--approval', plan['plan_id'], '--cli', CLI))
        self.assertEqual(result['status'], 'APPLIED')
        self.assertEqual(writing.stat().st_ino, identity)
        self.assertTrue(startup.read_text().startswith(owner_text))
        self.assertFalse((installed / SHARED).exists())
        self.assertFalse((project / '.codex/hooks.json').exists())
        self.assertFalse((project / '.codex/config.toml').exists())
        self.assertFalse((project / '.git/hooks').exists())
        self.assertEqual(nested.joinpath('../../AGENTS.md').resolve().parent, project)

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
                      issuer='Fixture log', locator='row 2', wave='B3', action='Read gauge',
                      model='Synthetic fixture', state='DONE')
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
                         f'{COLUMNS}\n|---|---|---|---|---|\n'
                         '| B3 | Fixture gauge | Read gauge | Synthetic fixture | DONE |\n')
        self.verify_delivery([FORMAT, SHARED], rendered, rendered)
        self.verify_delivery([WRITING, FORMAT, SHARED], rendered, rendered)

        # The B3 package contains no private lookup. A missing helper target leaves
        # text drafting intact. A missing binding then blocks the runtime itself.
        diagnostic = run(nested, sys.executable, '-B', helper, 'kb/controlled_language.py',
                         'lookup', status=2)
        self.assertIn('runtime command missing', diagnostic)
        self.verify_delivery([WRITING, SHARED], ANSWER, ANSWER)
        (helper.parent / 'binding.json').unlink()
        diagnostic = run(nested, *package, 'resolve', SHARED, status=3)
        self.assertIn('project runtime binding unavailable', diagnostic)
        self.assertIn('embedded procedure', writing.read_text())
        self.verify_delivery([WRITING], ANSWER, ANSWER)

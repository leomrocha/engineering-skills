"""The Claude plugin holds each script that its skills name, with the modules that the script imports."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'installers/native/build.py'
FOLDERS = ('kb', 'scripts', 'tools', 'skills', 'tests', 'harness')


def named_scripts(plugin):
    """Each script path of the skill texts, relative to the plugin, with one text that names it."""
    found = {}
    for page in sorted((plugin / 'skills').rglob('*.md')):
        skill = plugin / Path(*page.relative_to(plugin).parts[:2])
        for name in re.findall(r'[\w$./"-]*[\w-]+\.py\b', page.read_text(encoding='utf-8')):
            name = name.replace('"', '')
            for prefix, folder in (('$PROJECT_ROOT/.agents/skills/', plugin / 'skills'), ('$SKILL_DIR/', skill),
                                   ('SKILL_DIR/', skill)):
                if name.startswith(prefix):
                    found[(folder / name.removeprefix(prefix)).relative_to(plugin).as_posix()] = page
            if name.split('/')[0] in FOLDERS:
                found[name] = page
    return found


class ClaudePlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.work = Path(temp.name).resolve()
        cls.reply = json.loads(subprocess.run([sys.executable, '-B', str(BUILD), 'claude', str(cls.work / 'built')],
                                              check=True, capture_output=True, text=True).stdout)
        # An installation copies the plugin folder. The checkout path stays out of each command below.
        cls.plugin = cls.work / 'home/plugins/engineering-skills'
        shutil.copytree(cls.work / 'built/plugins/engineering-skills', cls.plugin)
        cls.project = cls.work / 'project'
        cls.project.mkdir()

    def start(self, *args, data=None, code=0):
        env = {name: os.environ[name] for name in ('PATH', 'LANG', 'TMPDIR') if name in os.environ}
        env.update(HOME=str(self.work / 'home'), XDG_CACHE_HOME=str(self.work / 'cache'))
        done = subprocess.run([sys.executable, '-B', *map(str, args)], cwd=self.project, env=env, input=data or '',
                              capture_output=True, text=True)
        self.assertNotIn(str(ROOT / 'kb'), done.stderr)
        self.assertNotIn('ModuleNotFoundError', done.stderr)
        self.assertEqual(done.returncode, code, (args, done.stdout[-600:], done.stderr[-1200:]))
        return done

    def test_each_named_script_exists(self):
        named = named_scripts(self.plugin)
        self.assertGreater(len(named), 30)
        for name in ('skills/engineering-format/render.py', 'skills/verified-improvement/logbook.py',
                     'skills/knowledge-search/c4_review.py', 'skills/knowledge-curation/scripts/bind_runtime.py',
                     'skills/feature-tolerances/scripts/assess.py', 'kb/ontology.py'):
            self.assertIn(name, named)
        for name, page in named.items():
            with self.subTest(script=name):
                self.assertTrue((self.plugin / name).is_file(), f'{page} names {name}')

    def test_manifest_lists_the_files_of_the_plugin(self):
        source = json.loads((ROOT / 'engineering-package.json').read_text())
        manifest = json.loads((self.plugin / 'engineering-package.json').read_text())
        self.assertNotIn('command_skills', manifest)
        left_out = set(source['files']) - set(manifest['files'])
        self.assertEqual({Path(name).parts[1] for name in left_out}, set(source['command_skills']))
        own = {'.mcp.json', '.claude-plugin/plugin.json', 'hooks/hooks.json', 'hooks/session_start.py'}
        present = {path.relative_to(self.plugin).as_posix() for path in self.plugin.rglob('*') if path.is_file()}
        self.assertEqual(present - own, set(manifest['files']))
        self.assertFalse([name for name in present if Path(name).name in ('.env', '.env.local')
                          or name.endswith(('.sqlite3', '.db'))])
        self.assertEqual(self.reply['broken_links'], {'count': 0, 'items': []})
        # The plugin leaves out the command skills of the other client: a page names them without a link.
        page = (self.plugin / 'reference/technical.md').read_text()
        for name in re.findall(r'\[(eng_sk_\w+)\]\(', (ROOT / 'reference/technical.md').read_text()):
            self.assertIn(f'- {name}\n', page)

    def test_skill_scripts_start_from_the_plugin_folder(self):
        skills = self.plugin / 'skills'
        record = self.project / 'record.json'
        record.write_text('{"requirement": "Hold 5 kN"}')
        render = skills / 'engineering-format/render.py'
        self.assertIn('Hold 5 kN', self.start(render, 'requirement', record).stdout)
        # The report path imports harness/. A record without a report gives the open points of that module.
        self.assertIn('request holds no report section', self.start(render, 'report', record, code=1).stdout)
        for name in ('check.py', 'audit.py'):
            reply = self.start(skills / 'engineering-controlled-language' / name, data='{}', code=2).stdout
            self.assertEqual(json.loads(reply)['status'], 'error')
        self.assertIn('--db', self.start(skills / 'knowledge-search/c4_review.py', '--help').stdout)
        self.assertIn('usage', self.start(skills / 'knowledge-search/scripts/bind_runtime.py', '--help').stdout)
        self.assertIn('usage', self.start(skills / 'verified-improvement/check.py', '--help').stdout)
        self.assertIn('usage', self.start(skills / 'verified-improvement/logbook.py', '--help').stdout)
        self.assertIn('usage', self.start(skills / 'feature-tolerances/scripts/assess.py', '--help').stdout)

    def test_a_project_binds_the_plugin_folder_and_runs_the_named_commands(self):
        for skill in ('knowledge-search', 'knowledge-curation'):
            bound = json.loads(self.start(self.plugin / 'skills' / skill / 'scripts/bind_runtime.py',
                                          '--project', self.project, '--runtime', self.plugin).stdout)
        self.assertEqual((bound['status'], bound['data']['state']), ('UNCHANGED', 'none'))
        helper = self.project / '.engineering-skills/run.py'
        route = json.loads(self.start(helper, 'scripts/package.py', 'route', 'architect').stdout)
        self.assertEqual(route['mode'], 'wait')
        self.assertNotIn('runtime_state', route)
        started = 0
        for name in sorted(named_scripts(self.plugin)):
            path = self.plugin / name
            if name.startswith(('tests/', 'skills/')) or 'argparse' not in path.read_text(encoding='utf-8'):
                continue
            with self.subTest(script=name):
                self.assertIn('usage', self.start(helper, name, '--help').stdout)
                started += 1
        self.assertGreater(started, 20)


if __name__ == '__main__':
    unittest.main()

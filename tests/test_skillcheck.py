"""Commands that kb/skillcheck.py finds wrong in a skill text, and commands that it reports as not checked."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import skillcheck  # noqa: E402

OWNER = ROOT / 'skills' / 'knowledge-search' / 'SKILL.md'


class CommandCheckTests(unittest.TestCase):
    def test_finds_each_kind_of_wrong_command(self):
        for text, expected in (
                ('Run `kb/benchmark.py run --rep 2`.', ('option', 'kb/benchmark.py --rep')),
                ('Run `kb/ontology.py --db X gate && python kb/no_such_file.py run`.', ('module', 'kb/no_such_file.py')),
                ('Run `tools/improvement-loop/no_such_file.py`.', ('module', 'tools/improvement-loop/no_such_file.py')),
                ('Run:\n```sh\npython kb/no_such_file.py\n```\n', ('module', 'kb/no_such_file.py')),
                ('Run:\n```sh\npython kb/build.py \\\n  --no-such-option 1\n```\n',
                 ('option', 'kb/build.py --no-such-option')),
                ('Run `kb/benchmark.py compare --repeat 2`.', ('option', 'kb/benchmark.py --repeat')),
                ('Run `kb/ontology.py no-such-command`.', ('command', 'kb/ontology.py no-such-command')),
                ('Run `"$PROJECT_ROOT/.agents/skills/verified-improvement/no_such_file.py" --zz`.',
                 ('module', 'skills/verified-improvement/no_such_file.py')),
                ('Run `"$PACKAGE_ROOT/kb/no_such_file.py" x`.', ('module', 'kb/no_such_file.py')),
                ('Run `"$PACKAGE_ROOT/kb/build.py" --no-such-option`.', ('option', 'kb/build.py --no-such-option')),
                ('Run `installers/multiclient/adapter/no_such_file.py stage`.',
                 ('module', 'installers/multiclient/adapter/no_such_file.py')),
                ('Run `SKILL_DIR/scripts/no_such_file.py`.', ('module', 'SKILL_DIR/scripts/no_such_file.py'))):
            with self.subTest(text=text):
                self.assertEqual(skillcheck.check_text(text, skill_file=OWNER), [expected])
        for text in ('Run `uv run python -B "$PROJECT_ROOT/.engineering-skills/run.py" kb/benchmark.py run --repeat 2`.',
                     'Run `"$SKILL_DIR/scripts/bind_runtime.py" --project P --runtime R`.', 'Read `kb/NAME.py --option`.',
                     'Run `kb/build.py [--wait-for-reviewed-maps | --no-wait-for-reviewed-maps]`.',
                     'Run `kb/benchmark.py run --db X | grep --count x`.'):
            with self.subTest(text=text):
                self.assertEqual(skillcheck.check_text(text, skill_file=OWNER), [])

    def test_names_the_commands_that_it_did_not_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'kb').mkdir()
            (root / 'kb/plain.py').write_text('import sys\nprint(sys.argv)\n')
            (root / 'kb/loop.py').write_text(
                "import argparse\np = argparse.ArgumentParser()\nfor name in ('--one', '--two'):\n"
                "    p.add_argument(name)\np.add_argument('--three')\n")
            commands = {}
            text = 'Run `kb/plain.py go --fast`, `kb/loop.py --one`, `kb/loop.py --three` and `kb/loop.py --four`.'
            self.assertEqual(skillcheck.check_text(text, root, commands), [('option', 'kb/loop.py --four')])
            self.assertEqual(commands, {'kb/plain.py go --fast': False, 'kb/loop.py --one': False,
                                        'kb/loop.py --three': True, 'kb/loop.py --four': True})
            commands = {}
            text = 'Run `"$OTHER/lib/tool.py" --x`, `/opt/tool.py go` and `P/.engineering-skills/run.py kb/plain.py`.'
            self.assertEqual(skillcheck.check_text(text, root, commands), [])
            self.assertEqual(commands, {'$OTHER/lib/tool.py --x': False, '/opt/tool.py go': False, 'kb/plain.py': True})
            page = root / 'SKILL.md'
            page.write_text('Run `scripts/eng_sk.py report` and `kb/benchmark.py run --db X`.')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(skillcheck.main([str(page)]), 0)
            self.assertEqual(out.getvalue().splitlines()[-1],
                             '# 0 findings, 2 commands, 1 not checked: scripts/eng_sk.py report')


if __name__ == '__main__':
    unittest.main()

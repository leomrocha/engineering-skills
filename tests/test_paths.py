"""Tests of kb/paths.py and of the tracked files: no stored path names the folder of the machine."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import paths  # noqa: E402


class PortableTest(unittest.TestCase):
    def test_paths_inside_the_root_become_relative(self):
        root = str(paths.ROOT)
        value = dict(out=f'{root}/tmp/build-demo', here=root, command=[f'{root}/.venv/bin/python', '-B',
                     f'{root}/kb/build.py', f'out={root}/tmp/x'], text=f'cd {root} && ls',
                     other=f'{root}x/tmp', outside='/var/data/file.json', number=3, empty=None)
        self.assertEqual(paths.portable(value), dict(
            out='tmp/build-demo', here='.', command=['.venv/bin/python', '-B', 'kb/build.py', 'out=tmp/x'],
            text='cd . && ls', other=f'{root}x/tmp'.replace(paths.HOME, '~', 1) if root.startswith(paths.HOME)
            else f'{root}x/tmp', outside='/var/data/file.json', number=3, empty=None))

    def test_home_folder_becomes_tilde(self):
        self.assertEqual(paths.portable_text(f'{paths.HOME}/.local/bin/python'), '~/.local/bin/python')

    def test_local_resolves_a_relative_text_from_the_root(self):
        self.assertEqual(paths.local('tmp/build-demo'), paths.ROOT / 'tmp/build-demo')
        self.assertEqual(paths.local('/var/data'), Path('/var/data'))
        self.assertEqual(paths.local('~/project/source.pdf'), Path.home() / 'project/source.pdf')
        self.assertEqual(json.loads(paths.dumps({'a': paths.ROOT / 'kb'})), {'a': 'kb'})


class TrackedFilesTest(unittest.TestCase):
    def test_no_tracked_file_holds_the_root_or_the_home_folder(self):
        listed = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, check=True)
        names = [name for name in listed.stdout.decode().split('\0') if name]
        if not names:
            self.skipTest('no git file list')
        needles = [str(ROOT).encode()] + ([paths.HOME.encode() + b'/'] if len(paths.HOME) > 1 else [])
        found = []
        for name in names:
            path = ROOT / name
            if not path.is_file():
                continue
            data = path.read_bytes()
            if any(needle in data for needle in needles):
                found.append(name)
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()

"""Build files of the ontology of ontology creation: kb/ontology-creation/build/, maps/ and BUILD.md (point 16)."""
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
OC = ROOT / 'kb' / 'ontology-creation'
BUILD = OC / 'build'
MAPS = OC / 'maps'
SOURCE_DIR_VALUE = '/Users/lrocha/projects/engineering-skills/_local/sources/'
LOCAL_PATH = re.compile(r'/Users/|/home/|/private/|/var/folders/|[A-Za-z]:\\\\|_local/sources')
SCRIPTS_WITH_PATHS = ['bin/build.py', 'bin/classify.py', 'bin/find.py', 'bin/merge.py', 'bin/triage.py',
                      'bin/mkmaps.py', 'it3/mkmap.py', 'gen/common.py', 'it2/common.py']
SCRIPTS_WITH_COMMON = ['gen/build.py', 'gen/data_upper.py', 'gen/docs.py', 'it2/build.py', 'it2/maps.py',
                       'it2/pipeline.py']
SHELL_SCRIPTS = ['bin/run.sh', 'extract/extract.sh']


def env_without_source_dir():
    env = dict(os.environ)
    env.pop('SOURCE_DIR', None)
    return env


def build_files():
    return [p for p in sorted(BUILD.rglob('*')) if p.is_file() and '__pycache__' not in p.parts]


class BuildFileTests(unittest.TestCase):
    def test_files_exist(self):
        self.assertTrue((OC / 'BUILD.md').is_file())
        self.assertTrue((BUILD / 'paths.py').is_file())
        for rel in SCRIPTS_WITH_PATHS + SCRIPTS_WITH_COMMON + SHELL_SCRIPTS:
            self.assertTrue((BUILD / rel).is_file(), rel)

    def test_no_local_path_in_build_files_and_maps(self):
        for path in build_files() + sorted(MAPS.glob('*.json')):
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(LOCAL_PATH.search(text), f'{path.relative_to(ROOT)} holds a local path')

    def test_scripts_take_paths_from_paths_module(self):
        for rel in SCRIPTS_WITH_PATHS:
            self.assertIn('from paths import', (BUILD / rel).read_text(), rel)
        for rel in SCRIPTS_WITH_COMMON:
            self.assertRegex((BUILD / rel).read_text(), r'from common import', rel)
        for rel in SHELL_SCRIPTS:
            self.assertIn('${SOURCE_DIR:?', (BUILD / rel).read_text(), rel)

    def test_paths_stops_without_source_dir(self):
        result = subprocess.run([sys.executable, '-B', '-c', 'import paths'], cwd=BUILD, capture_output=True,
                                text=True, env=env_without_source_dir())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SOURCE_DIR', result.stderr)

    def test_shell_scripts_stop_without_source_dir(self):
        for rel in SHELL_SCRIPTS:
            result = subprocess.run(['bash', str(BUILD / rel)], capture_output=True, text=True,
                                    env=env_without_source_dir())
            self.assertNotEqual(result.returncode, 0, rel)
            self.assertIn('SOURCE_DIR', result.stderr, rel)

    def test_paths_reads_source_dir_and_finds_repository(self):
        with tempfile.TemporaryDirectory() as src, tempfile.TemporaryDirectory() as work:
            code = ('import json, paths\n'
                    'e = paths.index_entry(paths.SOURCE_DIR / "OC-S001.html")\n'
                    'w = paths.index_entry(paths.WORK_DIR / "txt" / "a.txt")\n'
                    'print(json.dumps([str(paths.REPO), str(paths.SOURCE_DIR), str(paths.WORK_DIR), '
                    'str(paths.MAP_DIR), e, w, paths.index_path(e), paths.index_path(w)]))')
            env = env_without_source_dir()
            env.update(SOURCE_DIR=src, WORK_DIR=work)
            env.pop('MAP_DIR', None)
            result = subprocess.run([sys.executable, '-B', '-c', code], cwd=BUILD, capture_output=True, text=True,
                                    env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            repo, source, work_dir, map_dir, entry, work_entry, full, work_full = json.loads(result.stdout)
            self.assertEqual(Path(repo), ROOT)
            self.assertEqual(Path(source), Path(src))
            self.assertEqual(Path(work_dir), Path(work))
            self.assertEqual(Path(map_dir), Path(work) / 'maps')
            self.assertEqual(entry, {'root': 'SOURCE_DIR', 'file': 'OC-S001.html'})
            self.assertEqual(work_entry, {'root': 'WORK_DIR', 'file': 'txt/a.txt'})
            self.assertEqual(Path(full), Path(src) / 'OC-S001.html')
            self.assertEqual(Path(work_full), Path(work) / 'txt' / 'a.txt')

    def test_map_index_names_files_relative_to_a_root(self):
        index = json.loads((MAPS / '_index.json').read_text())
        self.assertEqual(sorted(index), [f'S{n:03d}' for n in range(1, 40)])
        for sid, entry in index.items():
            self.assertIn(entry['root'], ('SOURCE_DIR', 'WORK_DIR'), sid)
            self.assertFalse(Path(entry['file']).is_absolute(), sid)
            if entry['root'] == 'SOURCE_DIR':
                self.assertTrue(entry['file'].startswith(f'OC-{sid}'), sid)
            else:
                self.assertTrue(entry['file'].startswith('txt/'), sid)

    def test_maps_cite_passages_of_the_database(self):
        db = sqlite3.connect(f'file:{OC / "ontology-creation.sqlite3"}?mode=ro', uri=True)
        try:
            known = {row[0] for row in db.execute('SELECT passage_id FROM source_passage')}
        finally:
            db.close()
        for n in range(1, 40):
            sid = f'S{n:03d}'
            mapping = json.loads((MAPS / f'{sid}.json').read_text())
            self.assertIsInstance(mapping, dict, sid)
            for key, passage_id in mapping.items():
                self.assertTrue(passage_id.startswith(f'psg:{sid}:'), (sid, key))
                self.assertIn(passage_id, known, (sid, key))

    def test_build_md_names_source_dir_and_tool_versions(self):
        text = (OC / 'BUILD.md').read_text()
        self.assertIn(f'export SOURCE_DIR={SOURCE_DIR_VALUE}', text)
        for tool in ('Python 3.', 'Poppler', 'Tesseract', 'SQLite'):
            self.assertIn(tool, text)


if __name__ == '__main__':
    unittest.main()

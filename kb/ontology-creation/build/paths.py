"""Paths of the build scripts of the ontology of ontology creation.

Each build script imports this module. The module holds no local path.

- SOURCE_DIR: folder of the source files. The variable SOURCE_DIR sets it. The build reads sources only from this
  folder and fetches no URL. Value on the build machine: see kb/ontology-creation/BUILD.md.
- WORK_DIR: folder of the work files. The variable WORK_DIR sets it. Default: tmp/build-it3 of the repository.
- MAP_DIR: folder of the passage maps that the scripts read and write. The variable MAP_DIR sets it.
  Default: WORK_DIR/maps.
- REPO: root of the repository. The module finds it above its own file: the first folder that holds kb/ontology.py.
"""
import os
import sys
from pathlib import Path


def _repo():
    for folder in Path(__file__).resolve().parents:
        if (folder / 'kb' / 'ontology.py').is_file():
            return folder
    sys.exit(f'paths.py: no folder above {__file__} holds kb/ontology.py')


def _source_dir():
    value = os.environ.get('SOURCE_DIR')
    if not value:
        sys.exit('paths.py: set the variable SOURCE_DIR to the folder of the source files (kb/ontology-creation/BUILD.md)')
    folder = Path(value)
    if not folder.is_dir():
        sys.exit(f'paths.py: SOURCE_DIR {value} is no folder')
    return folder


REPO = _repo()
KB = REPO / 'kb'
OUT = KB / 'ontology-creation'
SOURCE_DIR = _source_dir()
WORK_DIR = Path(os.environ.get('WORK_DIR') or REPO / 'tmp' / 'build-it3')
MAP_DIR = Path(os.environ.get('MAP_DIR') or WORK_DIR / 'maps')
ROOTS = {'SOURCE_DIR': SOURCE_DIR, 'WORK_DIR': WORK_DIR}


def index_path(entry):
    """Path of the file of one entry of MAP_DIR/_index.json. The entry names a root (SOURCE_DIR or WORK_DIR) and a
    file name relative to that root."""
    return str(ROOTS[entry['root']] / entry['file'])


def index_entry(path):
    """Entry fields root and file for a path below SOURCE_DIR or WORK_DIR."""
    path = Path(path).resolve()
    for root, folder in ROOTS.items():
        try:
            return {'root': root, 'file': str(path.relative_to(folder.resolve()))}
        except ValueError:
            continue
    raise ValueError(f'{path} lies outside SOURCE_DIR and WORK_DIR')

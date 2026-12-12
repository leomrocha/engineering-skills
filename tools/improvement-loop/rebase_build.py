"""Rewrite the absolute paths of a build folder that comes from another repository root.

Usage: uv run python -B tools/improvement-loop/rebase_build.py FOLDER [--old-root PATH] [--dry-run]
Rebase: the replacement of the old repository path (the base of each absolute path) with the path of this repository.
FOLDER is a build folder (BUILD_OUT) or a loop folder (tmp/improvement-loop/loops). A folder without build-state.json
needs --old-root.
kb/build.py writes absolute paths into BUILD_OUT/build-state.json and into other JSON files of the build folder (keys
db, out, source_list, cq_file, the reruns, the step checks, the records). kb/improve.py refuses a build state whose
paths name another folder. After a copy of a build folder to another computer or another clone, this command
replaces the old repository root with the root of this repository (the folder of tools/) in the text of each file
*.json and *.jsonl under BUILD_OUT. --old-root gives the old root; by default the command derives it from the key out
of build-state.json: the key out ends with the path of BUILD_OUT relative to the root. The command changes no other
text and writes a file only when its text changes. --dry-run writes no file.
Output: one JSON line with old_root, new_root, files (count of changed files) and replaced (count of replacements)."""
import argparse
import json
from pathlib import Path

from common import ROOT, emit


def old_root_of(build_out):
    state = json.loads((build_out / 'build-state.json').read_text(encoding='utf-8'))
    out = str(state.get('out') or '')
    relative = build_out.resolve().relative_to(ROOT).as_posix()
    if not out.endswith('/' + relative):
        raise SystemExit(f'build-state.json: the key out {out!r} does not end with {relative!r}: give --old-root')
    return out[:-len(relative) - 1]


def rebase(build_out, old_root=None, dry_run=False):
    build_out = Path(build_out)
    if not build_out.is_absolute():
        build_out = ROOT / build_out
    old = (old_root or old_root_of(build_out)).rstrip('/')
    new = str(ROOT)
    files = replaced = 0
    if old != new:
        for path in sorted(list(build_out.rglob('*.json')) + list(build_out.rglob('*.jsonl'))):
            text = path.read_text(encoding='utf-8')
            count = text.count(old + '/') + text.count(f'"{old}"')
            if not count:
                continue
            files += 1
            replaced += count
            if not dry_run:
                path.write_text(text.replace(old + '/', new + '/').replace(f'"{old}"', f'"{new}"'), encoding='utf-8')
    return dict(old_root=old, new_root=new, files=files, replaced=replaced)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('build_out')
    parser.add_argument('--old-root')
    parser.add_argument('--dry-run', action='store_true')
    a = parser.parse_args()
    emit(rebase(a.build_out, a.old_root, a.dry_run))

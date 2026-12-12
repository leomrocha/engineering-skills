"""Delete the logs and the test lists of the rounds older than the last KEEP rounds.

Usage: uv run python -B tools/improvement-loop/clean_rounds.py ROUND [--keep K]
The command deletes each folder WORK/logs/round-N-* and WORK/test-ids/round-N-* with N <= ROUND - K (default K 3).
WORK/rounds/ (collection, decision and report of each round) stays. WORK: common.py.
Output: one JSON line with removed (the deleted paths relative to the root) and bytes."""
import argparse
import re
import shutil

from common import ROOT, WORK, emit

ROUND_FOLDER = re.compile(r'^round-([0-9]+)-')


def clean(round_number, keep=3):
    removed, size = [], 0
    for kind in ('logs', 'test-ids'):
        folder = WORK / kind
        for path in sorted(folder.iterdir()) if folder.is_dir() else []:
            match = ROUND_FOLDER.match(path.name)
            if path.is_dir() and match and int(match.group(1)) <= round_number - keep:
                size += sum(child.stat().st_size for child in path.rglob('*') if child.is_file())
                shutil.rmtree(path)
                removed.append(str(path.relative_to(ROOT)) if ROOT in path.parents else str(path))
    return dict(removed=removed, bytes=size)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('round', type=int)
    parser.add_argument('--keep', type=int, default=3)
    a = parser.parse_args()
    emit(clean(a.round, a.keep))

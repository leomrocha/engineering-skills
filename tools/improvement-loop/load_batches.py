"""Load the output files of build step decision-review of one knowledge base, one after another.

Usage: uv run python -B TOOLS/load_batches.py TARGETS SELECTOR LOGDIR ATTEMPT N [N ...]
SELECTOR is kb:NAME or index:I (the index of a target). For each batch number N: when the file
BUILD_OUT/work/decision-review/ATTEMPT/batch-N.out.json exists, the command runs `python -B kb/ontology.py --db DB
load FILE` and writes LOGDIR/load-ATTEMPT-N.out and .err. Last line, printed and appended to
LOGDIR/load-decision-review.txt: loaded=L failed=F absent=A failed_batches= N1 N2 ..."""
from pathlib import Path
import subprocess
import sys

from common import ROOT, emit, select

kb, _ = select(sys.argv[1], sys.argv[2])
logdir, attempt, numbers = Path(sys.argv[3]), sys.argv[4], sys.argv[5:]
as_json = numbers[-1:] == ['--json']
if as_json:
    numbers = numbers[:-1]
if not attempt.isascii() or not attempt.isdecimal() or not all(n.isascii() and n.isdecimal() for n in numbers):
    sys.exit('attempt and batch numbers must be integers')
folder = ROOT / kb['build_out'] / 'work' / 'decision-review' / attempt
logdir.mkdir(parents=True, exist_ok=True)
log = logdir / 'load-decision-review.txt'
loaded = failed = absent = 0
failed_list = []
for n in numbers:
    path = folder / f'batch-{n}.out.json'
    if not path.is_file():
        absent += 1
        continue
    if path.absolute() != path.resolve():
        raise ValueError('batch output path contains a symlink')
    with open(logdir / f'load-{attempt}-{n}.out', 'w', encoding='utf-8') as out, \
            open(logdir / f'load-{attempt}-{n}.err', 'w', encoding='utf-8') as err:
        code = subprocess.run([sys.executable, '-B', 'kb/ontology.py', '--db', kb['db'], 'load', str(path)],
                              stdout=out, stderr=err, cwd=ROOT).returncode
    with open(log, 'a', encoding='utf-8') as handle:
        handle.write(f'batch {n} exit {code}\n')
    if code == 0:
        loaded += 1
    else:
        failed += 1
        failed_list.append(n)
line = f"loaded={loaded} failed={failed} absent={absent} failed_batches={''.join(' ' + n for n in failed_list)}"
with open(log, 'a', encoding='utf-8') as handle:
    handle.write(line + '\n')
if as_json:
    emit(dict(loaded=loaded, failed=failed, absent=absent, failed_batches=list(map(int, failed_list))))
else:
    print(line)

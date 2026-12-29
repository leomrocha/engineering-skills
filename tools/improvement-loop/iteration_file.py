"""Write the iteration file and the run configuration of one run of kb/improve.py for one target.

Usage: uv run python -B TOOLS/iteration_file.py TARGETS INDEX RUN [--add-sources K] [--pages P] [--variant V]
INDEX is the index of the target in targets.json. RUN is the name of the run folder (LOOP_DIR/RUN/).
Input of the iteration, by code:
  1. --add-sources K (default 0): TOOLS/promote_sources.py registers at most K staged sources of the knowledge base
     (the sources of the domain of the target first, PDF files inside --pages P pages). They give one entry of kind
     sources.
  2. One entry of kind open_work with the check names of the open_work entries of BUILD_OUT/build-state.json that hold
     the most entries, or, for a build state without such an entry, the lists of source.closure and source.structure
     of BUILD_OUT/gate.json with a count above 0 (at most 3 names; --variant shifts the choice: variant 1 takes the names 1 to 3, variant 2 the
     names 2 to 4, variant 3 the names 3 to 5).
  3. Without 1 and 2: one entry of kind sources with one source of the source list (--variant selects it).
Target of the iteration: one entry of kind domain with the domain_id of the target (or the key domain of kb.json for a
target with domain_id null) when the database holds this kb_domain row; else one entry of kind checks with the
sections source.closure, source.coverage and source.structure. When the last measure of LOOP_DIR holds failing
competency questions of the knowledge base (kb/gaps.py), one entry of kind questions names at most QUESTIONS of them in
the input and in the target (--variant shifts the choice), so that a failing question gets a finding and a task.
held_out: HELD_OUT/KB_NAME/TARGET_NAME.sql (HELD_OUT: common.py) when this file exists. The command reads only its existence.
The command writes LOOP_DIR/RUN/iteration.json and LOOP_DIR/RUN/run-config.json (a copy of RUN_CONFIG, common.py) and
checks the iteration file with kb/improve.py check_iteration_file when this function exists.
Output: one JSON line with ok, refusals, input_kinds, new_sources, target_kind, held_out, refused_sources (the staged
sources that promote_sources.py refused, with stage and error) and refused_text (the same as text)."""
import argparse
from collections import Counter
from contextlib import closing
import shutil
import sqlite3
import sys

from common import HELD_OUT, RUN_CONFIG, ROOT, emit, read_json, read_jsonl, targets, write_json
from promote_sources import promote, refused_text

sys.path.insert(0, str(ROOT / 'kb'))
from collection_store import lock_wait, name_unread  # noqa: E402
import gaps  # noqa: E402

QUESTIONS = 5

parser = argparse.ArgumentParser()
parser.add_argument('targets')
parser.add_argument('index', type=int)
parser.add_argument('run')
parser.add_argument('--add-sources', type=int, default=0)
parser.add_argument('--pages', type=int, default=0)
parser.add_argument('--variant', type=int, default=1)
a = parser.parse_args()

data, kbs = targets(a.targets)
target = data['targets'][a.index]
kb = kbs[target['kb']]
folder = ROOT / kb['kb']
shift = max(0, a.variant - 1)

new_sources, refused = [], []
if a.add_sources > 0 and kb.get('staging'):
    promotion = promote(a.targets, kb['name'], a.add_sources, a.pages, domain=target['name'])
    new_sources, refused = promotion['promoted'], promotion['refused']
inputs = []
if new_sources:
    inputs.append(dict(kind='sources', ids=new_sources))
state = read_json(ROOT / kb['build_out'] / 'build-state.json', {}) or {}
names = Counter(entry.get('check') for entry in state.get('open_work') or [] if entry.get('check'))
if not names:  # a complete build holds no open_work entry: take the lists of the last gate with a count above 0
    gate = (read_json(ROOT / kb['build_out'] / 'gate.json', {}) or {}).get('source') or {}
    for command in ('closure', 'structure'):
        for name, count in (gate.get(command) or {}).items():
            count = count.get('count') if isinstance(count, dict) else count
            if isinstance(count, int) and not isinstance(count, bool) and count > 0:
                names[f'{command}.{name}'] = count
ranked = [name for name, count in sorted(names.items(), key=lambda item: (-item[1], item[0])) if '.' in name]
checks = ranked[shift:shift + 3] or ranked[:3]
if checks:
    inputs.append(dict(kind='open_work', checks=checks))
if not inputs:
    ids = sorted(entry['id'] for entry in read_jsonl(folder / 'sources.jsonl') if entry.get('id'))
    if ids:
        inputs.append(dict(kind='sources', ids=[ids[shift % len(ids)]]))

domain_id = target.get('domain_id') or (read_json(folder / 'kb.json', {}) or {}).get('domain')
rows = set()
db = ROOT / kb['db']
if db.is_file():
    name_unread(db)
    with closing(sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=lock_wait())) as connection:
        try:
            rows = {row[0] for row in connection.execute('SELECT domain_id FROM kb_domain')}
        except sqlite3.Error:
            rows = set()
if domain_id and domain_id in rows:
    target_entries = [dict(kind='domain', domain_id=domain_id)]
else:
    target_entries = [dict(kind='checks', names=['source.closure', 'source.coverage', 'source.structure'])]

questions = []
measure = gaps.last_measure(ROOT / kb['loop_dir'])
if measure is not None:
    from improve import question_ids  # noqa: E402
    failing = [name for name in gaps.failures(measure)[0] if name in question_ids(folder, ROOT)]
    start = (shift * QUESTIONS) % len(failing) if failing else 0
    questions = (failing[start:] + failing[:start])[:QUESTIONS]
if questions:
    inputs.append(dict(kind='questions', ids=questions))
    target_entries.append(dict(kind='questions', ids=questions))

entry = dict(kb=kb['kb'], db=kb['db'], build_out=kb['build_out'], input=inputs, target=target_entries)
held = HELD_OUT / kb['name'] / f"{target['name']}.sql"
if held.is_file():
    entry['held_out'] = str(held.relative_to(ROOT)) if ROOT in held.parents else str(held)
run_dir = ROOT / kb['loop_dir'] / a.run
write_json(run_dir / 'iteration.json', dict(iterations=[entry]))
shutil.copyfile(RUN_CONFIG, run_dir / 'run-config.json')

refusals = [] if inputs else ['the knowledge base folder gives no input: no open work and no source']
try:
    import improve
    refusals += list(improve.check_iteration_file(dict(iterations=[entry]), ROOT))
except Exception as error:  # the check is a help: kb/improve.py checks the file again at its start
    refusals.append(f'check not run: {type(error).__name__}: {error}')
emit(dict(ok=bool(inputs) and not [r for r in refusals if not r.startswith('check not run')], refusals=refusals,
          input_kinds=[i['kind'] for i in inputs], new_sources=len(new_sources), target_kind=target_entries[0]['kind'],
          questions=len(questions), refused_sources=refused, refused_text=refused_text(refused),
          held_out='held_out' in entry))

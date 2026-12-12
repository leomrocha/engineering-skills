"""Print the values of one knowledge base, of the step where its build waits, and of the open tasks of the loop.

Usage: uv run python -B TOOLS/kb_info.py TARGETS SELECTOR [--batch ATTEMPT N] [--next] [--tasks]
SELECTOR is kb:NAME or index:I (the index of a target). Output: one JSON object.
  name, kb, db, build_out, source_list, domain, state_file   values of the knowledge base (absolute paths)
  target                 the target entry of index:I: name, label, domain_id (null with kb:NAME)
  loop_dir, iteration    the --out folder of kb/improve.py and its current iteration number (0 when none)
  content_items          files LOOP_DIR/iteration-N/content-change/STEP.json of the agent steps (key files of
                         content-change.json, else each *.json except content-change.json and end-wait.json): the
                         items of the input inside the target
  --batch ATTEMPT N      adds batch_input and batch_output of build step decision-review
  --next                 adds next: the key next of build-state.json (step, marker, inputs)
  --tasks                adds tasks: the lines of LOOP_DIR/iteration-N/tasks.jsonl without a result, in file order,
                         except a line of kind builder-change with role null (its change file exists). A line of
                         kind builder-change holds role (writer, reviewer or fixer), finding, files (the input files)
                         and outputs (the output paths of the role); a line of kind content-change holds file and
                         done_file"""
import json
import sys

from common import ROOT, paths, read_json, read_jsonl, select

kb, target = select(sys.argv[1], sys.argv[2])
rest = sys.argv[3:]
out = ROOT / kb['build_out']
loop = ROOT / kb['loop_dir']
state = read_json(loop / 'state.json', {}) or {}
iteration = state.get('iteration') or 0
folder = loop / f'iteration-{iteration}'
summary = read_json(folder / 'content-change' / 'content-change.json', {}) or {}
if isinstance(summary.get('files'), dict) and summary['files']:
    items = sorted(str(path) for path in summary['files'].values())
else:
    items = sorted(str(p) for p in (folder / 'content-change').glob('*.json')
                   if p.name not in ('content-change.json', 'end-wait.json'))
info = dict(name=kb['name'], kb=str(ROOT / kb['kb']), db=str(ROOT / kb['db']), build_out=str(out),
            source_list=str(ROOT / kb['kb'] / 'sources.jsonl'),
            domain=(read_json(ROOT / kb['kb'] / 'kb.json', {}) or {}).get('domain'),
            state_file=str(out / 'build-state.json'), target=target, loop_dir=str(loop), iteration=iteration,
            content_items=items)
if '--batch' in rest:
    attempt, n = rest[rest.index('--batch') + 1], rest[rest.index('--batch') + 2]
    base = out / 'work' / 'decision-review' / attempt
    info.update(batch_input=str(base / f'batch-{n}.json'), batch_output=str(base / f'batch-{n}.out.json'))
if '--next' in rest:
    info['next'] = (read_json(out / 'build-state.json', {}) or {}).get('next') or {}
if '--tasks' in rest:
    info['tasks'] = [task for task in read_jsonl(folder / 'tasks.jsonl') if task.get('result') is None
                     and not (task.get('kind') == 'builder-change' and 'role' in task and task['role'] is None)]
print(paths.dumps(info, indent=1, ensure_ascii=False))

"""Write an output file without records for each open unit of the agent step where the build waits.

Usage: uv run python -B TOOLS/empty_outputs.py TARGETS SELECTOR
SELECTOR is kb:NAME or index:I (the index of a target).
The agents of the step ran one time. The command writes an output file without records for each decision-review batch
without output file, and the marker file of the step when it does not exist. The build then records each remaining
item as open work of build-state.json and continues. The command replaces no file and deletes none. It writes nothing
for the steps pdf and pdf-recovery: a window without output stays open. It writes nothing for step maps: the step has
no marker file, and only a map file with kb:status proposed or reviewed ends the step (kb/table_import.py
map_blocks)."""
import json
from pathlib import Path
import re
import sys

from common import ROOT, emit, read_json, select


AGENT_STEPS = {'terms', 'decision-review', 'meanings', 'facts', 'link', 'checks'}


def empty_outputs(out, nxt):
    """Validate every destination before creating the first missing output."""
    step = nxt.get('step')
    if step not in AGENT_STEPS:
        return 0
    out = Path(out).absolute()
    if out != out.resolve():
        raise ValueError('build output path contains a symlink')
    outputs = []
    note = 'improvement loop workflow: the agent of this unit wrote no output file in its one run; this file holds no record'
    for batch in (nxt.get('inputs') or {}).get('batches') or []:
        path = Path(batch['output']).absolute()
        relative = path.relative_to(out)
        if (step != 'decision-review' or path != path.resolve() or
                not re.fullmatch(r'work/decision-review/[1-9][0-9]*/batch-[1-9][0-9]*[.]out[.]json', relative.as_posix())):
            raise ValueError('batch output outside the decision-review assignment')
        outputs.append((path, dict(decision_reviews=[], open_work=[], note=note)))
    if nxt.get('marker'):
        marker = Path(nxt['marker']).absolute()
        if marker != out / 'agent-done' / f'{step}.json' or marker != marker.resolve():
            raise ValueError('unexpected step marker path')
        outputs.append((marker, dict(step=step, producer='code of the improvement loop workflow', open_work=[], note=note)))
    count = 0
    for path, data in outputs:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open('x', encoding='utf-8') as handle:
                handle.write(json.dumps(data) + '\n')
        except FileExistsError:
            continue
        count += 1
    return count


if __name__ == '__main__':
    kb, _ = select(sys.argv[1], sys.argv[2])
    out = ROOT / kb['build_out']
    state = read_json(out / 'build-state.json', {}) or {}
    nxt = state.get('next') or {}
    emit({'step': nxt.get('step') or '', 'written': empty_outputs(out, nxt)})

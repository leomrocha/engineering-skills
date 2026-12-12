"""Write an output file without records for each open unit of the agent step where the build waits.

Usage: uv run python -B TOOLS/empty_outputs.py TARGETS SELECTOR
SELECTOR is kb:NAME or index:I (the index of a target).
The agents of the step ran one time. The command writes an output file without records for each decision-review batch
without output file, and the marker file of the step when it does not exist. The build then records each remaining
item as open work of build-state.json and continues. The command replaces no file and deletes none. It writes nothing
for the steps pdf and pdf-recovery: a window without output stays open."""
import json
from pathlib import Path
import sys

from common import ROOT, emit, read_json, select

kb, _ = select(sys.argv[1], sys.argv[2])
state = read_json(ROOT / kb['build_out'] / 'build-state.json', {}) or {}
nxt = state.get('next') or {}
note = 'improvement loop workflow: the agent of this unit wrote no output file in its one run; this file holds no record'
made = []
if nxt.get('step') not in ('pdf', 'pdf-recovery'):
    for batch in (nxt.get('inputs') or {}).get('batches') or []:
        path = Path(batch['output'])
        if not path.exists():
            path.write_text(json.dumps({'decision_reviews': [], 'open_work': [], 'note': note}) + '\n',
                            encoding='utf-8')
            made.append(str(path))
    marker = nxt.get('marker')
    if marker and not Path(marker).exists():
        Path(marker).parent.mkdir(parents=True, exist_ok=True)
        Path(marker).write_text(json.dumps({'step': nxt.get('step'), 'producer': 'code of the improvement loop workflow',
                                            'open_work': [], 'note': note}) + '\n', encoding='utf-8')
        made.append(marker)
emit({'step': nxt.get('step') or '', 'written': len(made)})

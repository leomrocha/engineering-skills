"""Apply one proposal of the improvement loop with kb/improve.py and record the result beside the proposal.

Usage: uv run python -B TOOLS/apply_proposal.py PROPOSAL_JSON LOG_PREFIX [--targets TARGETS]
The command runs `python -B kb/improve.py apply --proposal PROPOSAL_JSON` one time. With --targets, it adds the option
--findings LOOP_DIR/findings.jsonl for each other knowledge base of targets.json with this file: the evidence of the
rule for a generic change (kb/IMPROVEMENT-LOOP.md). kb/improve.py apply writes its result into P-K.apply.json (kb/IMPROVEMENT-LOOP.md, section
"Changes to code, skills, scripts, instructions and commands": git apply --check, the tests of the proposal, the
commit). With exit code 0 it writes P-K.applied.json beside the proposal with the commit hash of HEAD.
Output: one JSON line with applied, exit_code, hash."""
import json
from pathlib import Path
import subprocess
import sys

from common import ROOT, emit, run_logged, targets

proposal, prefix = Path(sys.argv[1]), sys.argv[2]
findings = []
if '--targets' in sys.argv[3:]:
    _, kbs = targets(sys.argv[sys.argv.index('--targets') + 1])
    own = (ROOT / proposal).resolve().parents[2] / 'findings.jsonl'
    for kb in kbs.values():
        path = (ROOT / kb['loop_dir'] / 'findings.jsonl').resolve()
        if path.is_file() and path != own:
            findings += ['--findings', str(path)]
before = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
code = run_logged([sys.executable, '-B', 'kb/improve.py', 'apply', '--proposal', str(proposal), *findings],
                  prefix + '.out', prefix + '.err')
after = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
applied = code == 0 and after != before
if applied:
    path = (ROOT / proposal).with_name((ROOT / proposal).stem + '.applied.json')
    path.write_text(json.dumps(dict(hash=after, before=before)) + '\n', encoding='utf-8')
emit(dict(applied=applied, exit_code=code, hash=after[:10] if applied else ''))

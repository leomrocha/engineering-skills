"""Collect the proposals and the builder findings of the knowledge bases for the stop at the end of a round.

Usage: uv run python -B TOOLS/round_collect.py TARGETS ROUND
For each knowledge base of targets.json, the command reads LOOP_DIR/findings.jsonl, LOOP_DIR/iterations.jsonl and each
LOOP_DIR/iteration-N/proposals/P-*.json. It writes WORK/rounds/round-ROUND/collect.json:
  proposals        each proposal file P-K.json (K a number) with kb, iteration, the proposal object, applied (true
                   when P-K.apply.json of kb/improve.py apply holds the status applied or a file P-K.applied.json of
                   TOOLS/apply_proposal.py lies beside it) and apply_status (the status of P-K.apply.json, or null)
  builder_findings each finding with the cause builder or unclassified and the status not fixed or reopened (open in a file of an earlier version)
  reopened         each finding with the status reopened
  same_check       check names with not fixed builder or unclassified findings in 2 or more knowledge bases or 2 or more
                   targets (the key targets of the finding line: the target names; else the target text of the line
                   of iterations.jsonl of last_iteration)
  reports          the report.md and to-review.md files of the iterations
Output: one JSON line with the counts."""
import json
import re
import sys

from common import WORK, ROOT, emit, read_jsonl, targets, write_json

PROPOSAL_FILE = re.compile(r'^P-\d+\.json$')
data, kbs = targets(sys.argv[1])
round_number = sys.argv[2]
proposals, builder, reopened, reports = [], [], [], []
by_check = {}
for name, kb in kbs.items():
    loop = ROOT / kb['loop_dir']
    iterations = {str(line.get('iteration')): line for line in read_jsonl(loop / 'iterations.jsonl')}
    for folder in sorted(loop.glob('iteration-*')):
        number = folder.name.split('-')[-1]
        for path in sorted((folder / 'proposals').glob('P-*.json')):
            if not PROPOSAL_FILE.match(path.name):  # P-K.apply.json and P-K.applied.json are results
                continue
            try:
                proposal = json.loads(path.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                proposal = None
            apply_file = path.with_name(path.stem + '.apply.json')
            try:
                apply_status = json.loads(apply_file.read_text(encoding='utf-8')).get('status')
            except (OSError, ValueError, AttributeError):
                apply_status = None
            proposals.append(dict(kb=name, iteration=number, file=str(path.relative_to(ROOT)), proposal=proposal,
                                  applied=apply_status == 'applied'
                                  or path.with_name(path.stem + '.applied.json').exists(),
                                  apply_status=apply_status))
        for file in ('report.md', 'to-review.md'):
            if (folder / file).is_file():
                reports.append(str((folder / file).relative_to(ROOT)))
    for finding in read_jsonl(loop / 'findings.jsonl'):
        status, cause = finding.get('status'), finding.get('cause')
        record = dict(finding, kb=name)
        if status == 'reopened':
            reopened.append(record)
        if status in ('not fixed', 'open', 'reopened') and cause in ('builder', 'unclassified'):
            builder.append(record)
            key = finding.get('key')
            check = finding.get('check') or (key[0] if isinstance(key, list) and key else str(key))
            places = [str(target) for target in finding.get('targets') or []]
            if not places:
                last = iterations.get(str(finding.get('last_iteration') or finding.get('last')), {})
                places = [str(last.get('target_name') or last.get('target'))]
            by_check.setdefault(str(check), set()).update((name, place) for place in places)
same = sorted(check for check, places in by_check.items() if len(places) >= 2)
out = WORK / 'rounds' / f'round-{round_number}' / 'collect.json'
write_json(out, dict(round=round_number, proposals=proposals, builder_findings=builder, reopened=reopened,
                     same_check=same, reports=reports))
emit(dict(proposals=len(proposals), open_proposals=sum(1 for p in proposals if not p['applied']),
          builder_findings=len(builder), reopened=len(reopened), same_check=len(same), reports=len(reports)))

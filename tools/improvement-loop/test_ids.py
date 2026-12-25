"""Run the test cases of the ID files of a folder one time and print one JSON line of counts.

Usage: uv run python -B TOOLS/test_ids.py IDS_FOLDER OUT_FILE
Each file IDS_FOLDER/*.txt holds one test ID per line (MODULE.CLASS.METHOD). OUT_FILE gets the IDs, the output of
unittest and the line EXIT=N. The key executed counts the tests with another outcome than skipped. A class that
setUpClass skips adds a skip and no test, so tests minus skips is no such count. exit_code 5 states that no
test ran; the key reason then names the cause."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from common import ROOT, WORK

sys.path.insert(0, str(ROOT / 'kb'))
import loop_sandbox
from loop_custody import local_path, test_search_roots, validate_test_id

folder, out = [local_path(ROOT, name) for name in sys.argv[1:3]]
candidate = ROOT
reviewed = None
if len(sys.argv) != 3:
    record = re.fullmatch(r'round-([1-9]\d*)-L([1-9]\d*)', out.parent.name)
    if (len(sys.argv) != 5 or sys.argv[3] != '--candidate' or sys.argv[4] not in set('1234567') or
            not record or os.environ.get('IMPROVEMENT_LOOP_PRESERVE_HISTORY') != '1'):
        raise SystemExit('invalid secured test candidate')
    from launcher_phase_git import candidate_path, reviewed_digest
    candidate = candidate_path(ROOT, *record.groups(), sys.argv[4])
    reviewed = reviewed_digest(ROOT, *record.groups(), sys.argv[4])
    if not candidate.is_dir():
        raise SystemExit('candidate worktree missing')
work = local_path(ROOT, WORK)
if not folder.is_relative_to(work / 'test-ids') or not out.is_relative_to(work / 'logs') or out.suffix != '.txt':
    raise SystemExit('test lists belong in the test-ids folder and test logs belong in the logs folder')
ids = []
for path in sorted(folder.glob('*.txt')):
    local_path(ROOT, path)
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and line not in ids:
            validate_test_id(candidate, line)
            ids.append(line)
counts = {}
ran = []
outcomes = None
code = 5
text = 'no test ID\n'
sandbox_error = None
if ids:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(p) for p in test_search_roots(ROOT)))
    if os.environ.get('IMPROVEMENT_LOOP_PRESERVE_HISTORY') == '1':
        try:
            done = loop_sandbox.run(candidate, ids, verbose=True, snapshot=True)
            text, code, outcomes = done.stdout + done.stderr, done.returncode, done.outcomes
        except loop_sandbox.SandboxUnavailable as error:
            sandbox_error = str(error)
            text, code = f'Test sandbox unavailable: {error}\n', 126
    else:
        token = loop_sandbox.outcome_token()
        runner = f'token = {token!r}\n{loop_sandbox.OUTCOME_RUNNER}{loop_sandbox.NAMED_TESTS}'
        done = subprocess.run([sys.executable, '-B', '-c', runner, '-v', *ids], capture_output=True, text=True, env=env)
        errors, outcomes = loop_sandbox.read_outcomes(done.stderr, token)
        text, code = done.stdout + errors, done.returncode
    ran = re.findall(r'^Ran ([0-9]+) tests? in ', text, re.M)
    summary = re.findall(r'^(?:OK|FAILED)(?: \(([^)]*)\))?$', text, re.M)
    counts = dict(re.findall(r'([a-z]+)=([0-9]+)', summary[-1] or '')) if summary else {}
tests, skips = int(ran[-1]) if ran else 0, int(counts.get('skipped', 0))
executed = max(tests - skips, 0) if outcomes is None else sum(value != 'skipped' for value in outcomes.values())
reason = sandbox_error
if not ids:
    reason = f'no test identifier in {sys.argv[1]}'
elif code in (0, 5) and not executed:
    code, reason = 5, f'no test ran: {tests} tests, {skips} skipped'
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text('\n'.join(ids) + '\n\n' + text + '\nEXIT=' + str(code) + '\n', encoding='utf-8')
if reviewed is not None and reviewed != reviewed_digest(ROOT, *record.groups(), sys.argv[4]):
    raise SystemExit('candidate changed during secured tests')
print(json.dumps(dict(ids=len(ids), exit_code=code, tests=tests,
                      failures=int(counts.get('failures', 0)), errors=int(counts.get('errors', 0)),
                      skips=skips, executed=executed, **({'candidate_sha256': reviewed} if reviewed else {}),
                      **({'sandbox_unavailable': True} if sandbox_error else {}),
                      **({'reason': reason} if reason else {}))))

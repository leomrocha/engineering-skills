"""Run the test cases of the ID files of a folder one time and print one JSON line of counts.

Usage: uv run python -B TOOLS/test_ids.py IDS_FOLDER OUT_FILE
Each file IDS_FOLDER/*.txt holds one test ID per line (MODULE.CLASS.METHOD). OUT_FILE gets the IDs, the output of
unittest and the line EXIT=N."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

folder, out = Path(sys.argv[1]), Path(sys.argv[2])
ids = []
for path in sorted(folder.glob('*.txt')):
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and line not in ids:
            ids.append(line)
counts = {}
ran = []
code = 0
text = 'no test ID\n'
if ids:
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        p for p in ('installers/multiclient/tests', os.environ.get('PYTHONPATH', '')) if p))
    done = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v', *ids], capture_output=True, text=True, env=env)
    text, code = done.stdout + done.stderr, done.returncode
    ran = re.findall(r'^Ran ([0-9]+) tests? in ', text, re.M)
    summary = re.findall(r'^(?:OK|FAILED)(?: \(([^)]*)\))?$', text, re.M)
    counts = dict(re.findall(r'([a-z]+)=([0-9]+)', summary[-1] or '')) if summary else {}
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text('\n'.join(ids) + '\n\n' + text + '\nEXIT=' + str(code) + '\n', encoding='utf-8')
print(json.dumps(dict(ids=len(ids), exit_code=code, tests=int(ran[-1]) if ran else 0,
                      failures=int(counts.get('failures', 0)), errors=int(counts.get('errors', 0)),
                      skips=int(counts.get('skipped', 0)))))

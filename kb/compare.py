"""Compare evidence available to the same synthetic review before and after retrieval.

Usage: uv run python -B kb/compare.py --db DATABASE
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import settings

root = Path(__file__).resolve().parents[1]
EXAMPLE = settings.path('EXAMPLE', 'kb/example.json')
parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--db', type=Path, required=True, help='database file')
db = parser.parse_args().db


def run(*args):
    return json.loads(subprocess.check_output([sys.executable,'-B',*args]))


case = json.loads(EXAMPLE.read_text())
role = run(root/'scripts/package.py','route','mechanical-engineer','--mode','local-retrieval')
proof = run(root/'kb/knowledge.py','--db',db,'infer',EXAMPLE)
hits = run(root/'kb/knowledge.py','--db',db,'search','FHWA-METHOD')
applied = [r for r in proof['proof'] if r['applicability']=='applicable']
print(json.dumps(dict(role=role['role'], procedure=role['procedure']['id'], search=hits[0]['id'],
                      fixture=dict(publisher_locators=len(case.get('citations',[])),
                                   versioned_derivations=len(case.get('proof',[])), decision='OPEN'),
                      with_kb=dict(publisher_locators=len({r['citation']['locator'] for r in applied}),
                                   versioned_derivations=len(applied),decision=proof['decision'])),indent=2))

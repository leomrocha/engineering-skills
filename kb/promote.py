"""Select a tested local snapshot; retain immutable files for rollback.

The fixed cases of tests/engineering/test_knowledge.py run with the rule versions of the previous snapshot,
or with the first version of each rule when the selection holds no snapshot (KB_TEST_RULE_VERSIONS). changed_rules of the reply names each rule whose latest version gives another result for
kb/example.json, with its new inputs. A changed rule does not stop the selection."""
from catalog import TABLES
from knowledge import infer
from relational import records
from row_write import content_columns
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import subprocess
import sys

root = Path(__file__).resolve().parents[1]


def rule_versions(db, first=False):
    """The latest version of each rule, or its first one."""
    rows = records(db, 'rule')
    return {r['id']: r['version'] for r in (reversed(rows) if first else rows)}


def changed_rules(db, before):
    """The rules whose latest version gives another result than the version in before (rule_versions) for kb/example.json:
    id, both versions, the new inputs, both results and the inputs without a value in the case."""
    case = json.loads((root/'kb/example.json').read_text())
    known = {r['id'] for r in records(db, 'rule')}
    pins = {rule: version for rule, version in before.items() if rule in known}
    earlier, latest = ({row['rule']['id']: row for row in infer(db, dict(case, **more))['proof']}
                       for more in (dict(rule_versions=pins), {}))
    changes = []
    for rule in sorted(pins):
        old, new = earlier[rule], latest[rule]
        if old['result'] != new['result']:
            changes.append(dict(rule=rule, version_before=old['rule']['version'], version_after=new['rule']['version'],
                                new_inputs=[name for name in new['rule']['inputs'] if name not in old['rule']['inputs']],
                                result_before=old['result'], result_after=new['result'],
                                inputs_without_a_value=[name for name, value in new['premises'].items() if value == 'UNKNOWN']))
    return changes


p = argparse.ArgumentParser(description=__doc__)
p.add_argument('candidate',type=Path)
p.add_argument('selection',type=Path,help='local JSON pointer, outside the distribution')
args = p.parse_args()
candidate = args.candidate.resolve(strict=True)
def receipt(path):
    return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
new = receipt(candidate)
previous, versions = None, {}
if args.selection.exists():
    previous = json.loads(args.selection.read_text())['current']
    old = Path(previous['path'])
    if receipt(old) != previous:
        sys.exit('previous snapshot changed')
    with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True) as db:
        db.execute('ATTACH DATABASE ? AS prior',(old.as_uri()+'?mode=ro',))
        for table in TABLES:
            # The check compares the content columns: the row time columns stay out.
            columns = ','.join(content_columns(db, f'prior.{table}'))
            if db.execute(f'SELECT {columns} FROM prior.{table} EXCEPT SELECT {columns} FROM main.{table}').fetchone():
                sys.exit('candidate loses or replaces existing records')
    with sqlite3.connect(old.as_uri()+'?mode=ro',uri=True) as db:
        versions = rule_versions(db)
else:
    with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True) as db:
        versions = rule_versions(db, first=True)
subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(root/'tests'),'-p','test_knowledge.py'],
               env=dict(os.environ,KB_TEST_DB=str(candidate),KB_TEST_RULE_VERSIONS=json.dumps(versions)),check=True)
with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True) as db:
    changes = changed_rules(db, versions)
if receipt(candidate)!=new:
    sys.exit('candidate changed during review')
with tempfile.NamedTemporaryFile(mode='w',dir=args.selection.parent,delete=False) as tmp:
    json.dump(dict(current=new,previous=previous),tmp,indent=2)
    tmp.flush()
    os.fsync(tmp.fileno())
os.replace(tmp.name,args.selection)
print(json.dumps(dict(new, **(dict(changed_rules=changes) if changes else {}))))

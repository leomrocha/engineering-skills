"""Select the tested content of a local database file.

A knowledge base has one database file. The selection holds its path, its SHA-256, the rule versions and a digest of each
record. So the next selection of the same file, after an import in place, checks that each earlier record still exists. No
earlier database file is necessary. An earlier selection of another file compares the two files.

The fixed cases of tests/engineering/test_knowledge.py run with the rule versions of the previous snapshot,
or with the first version of each rule when the selection holds no snapshot (KB_TEST_RULE_VERSIONS). changed_rules of the reply names each rule whose latest version gives another result for
kb/example.json, with its new inputs. A changed rule does not stop the selection."""
from catalog import TABLES
from collection_store import lock_wait, name_unread
import one_database
from knowledge import infer
from relational import records
from row_write import content_columns
import argparse
from collections import Counter
import contextlib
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


def saved_records(db):
    """The content columns of each table and the digest of each row."""
    saved = {}
    for table in TABLES:
        columns = content_columns(db, table)
        saved[table] = dict(columns=list(columns), rows=row_digests(db, table, columns))
    return saved


def row_digests(db, table, columns):
    return sorted(hashlib.sha256(one_database.row_text(columns, row).encode()).hexdigest()[:24]
                  for row in one_database.rows_of(db, f"SELECT {','.join(columns)} FROM main.{table}"))


p = argparse.ArgumentParser(description=__doc__)
p.add_argument('candidate',type=Path)
p.add_argument('selection',type=Path,help='local JSON pointer, outside the distribution')
args = p.parse_args()
name_unread(args.candidate)
candidate = args.candidate.resolve(strict=True)
def receipt(path):
    return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
new = receipt(candidate)
previous, versions = None, {}
if args.selection.exists():
    selected = json.loads(args.selection.read_text())
    previous = selected['current']
    old = Path(previous['path'])
    in_place = old == candidate and new != previous
    if in_place and 'records' not in selected:
        sys.exit('previous snapshot changed: an earlier version of this command wrote the selection, and it holds no record of the '
                 'earlier content. Move the selection file away to select the present content')
    if not in_place and receipt(old) != previous:
        sys.exit('previous snapshot changed')
if previous is not None and in_place:
    with contextlib.closing(sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True,timeout=lock_wait())) as db:
        for table, saved in selected['records'].items():
            if set(saved['columns']) - set(content_columns(db, table)) or Counter(saved['rows']) - Counter(row_digests(db, table, saved['columns'])):
                sys.exit('candidate loses or replaces existing records')
    versions = selected['rule_versions']
elif previous is not None:
    with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True,timeout=lock_wait()) as db:
        db.execute('ATTACH DATABASE ? AS prior',(old.as_uri()+'?mode=ro',))
        for table in TABLES:
            # The check compares the content columns: the row time columns stay out.
            columns = ','.join(content_columns(db, f'prior.{table}'))
            if db.execute(f'SELECT {columns} FROM prior.{table} EXCEPT SELECT {columns} FROM main.{table}').fetchone():
                sys.exit('candidate loses or replaces existing records')
    with sqlite3.connect(old.as_uri()+'?mode=ro',uri=True,timeout=lock_wait()) as db:
        versions = rule_versions(db)
else:
    with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True,timeout=lock_wait()) as db:
        versions = rule_versions(db, first=True)
subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(root/'tests'),'-p','test_knowledge.py'],
               env=dict(os.environ,KB_TEST_DB=str(candidate),KB_TEST_RULE_VERSIONS=json.dumps(versions)),check=True)
with sqlite3.connect(candidate.as_uri()+'?mode=ro',uri=True,timeout=lock_wait()) as db:
    changes = changed_rules(db, versions)
    content = dict(records=saved_records(db), rule_versions=rule_versions(db))
if receipt(candidate)!=new:
    sys.exit('candidate changed during review')
with tempfile.NamedTemporaryFile(mode='w',dir=args.selection.parent,delete=False) as tmp:
    json.dump(dict(current=new,previous=previous,**content),tmp,indent=2)
    tmp.flush()
    os.fsync(tmp.fileno())
os.replace(tmp.name,args.selection)
print(json.dumps(dict(new, **(dict(changed_rules=changes) if changes else {}))))

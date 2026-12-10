"""Select a tested local snapshot; retain immutable files for rollback."""
from catalog import TABLES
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
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('candidate',type=Path)
p.add_argument('selection',type=Path,help='local JSON pointer, outside the distribution')
args = p.parse_args()
candidate = args.candidate.resolve(strict=True)
def receipt(path):
    return dict(path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
new = receipt(candidate)
previous = None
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
subprocess.run([sys.executable,'-B','-m','unittest','discover','-s',str(root/'tests'),'-p','test_knowledge.py'],
               env=dict(os.environ,KB_TEST_DB=str(candidate)),check=True)
if receipt(candidate)!=new:
    sys.exit('candidate changed during review')
with tempfile.NamedTemporaryFile(mode='w',dir=args.selection.parent,delete=False) as tmp:
    json.dump(dict(current=new,previous=previous),tmp,indent=2)
    tmp.flush()
    os.fsync(tmp.fileno())
os.replace(tmp.name,args.selection)
print(json.dumps(new))

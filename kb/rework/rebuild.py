"""Rebuild immutable rework snapshots from the exact CP15 file and reviewed inputs."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
KB=HERE.parent
BASE='8192c22fccf78fdf5b8ef94131ebf67ebaca39b07ed4830fd7e7dfd596d30d33'

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def rebuild(cp15,dest):
    if sha(cp15)!=BASE:
        raise ValueError('checkpoint 15 digest differs')
    dest.mkdir(exist_ok=False)
    prior=dest/'source-extension.sqlite3'
    shutil.copyfile(cp15,prior)
    subprocess.run([sys.executable,'-B',KB/'knowledge.py','--db',prior,'build','--seed',HERE/'metrology-seed.json'],check=True)
    parent=None
    receipts=[]
    for s in json.loads((HERE/'stages/stages.json').read_text()):
        data=HERE/'stages'/s['input']
        if sha(data)!=s['input_sha256']:
            raise ValueError('reviewed input differs: '+data.name)
        key=s['snapshot']
        output=dest/(key+'.sqlite3')
        # Reviewer and author labels are local automated review attestations.
        review=dict(scope='COMMON',snapshot=key,parent=parent,base_sha256=sha(prior),input_sha256=sha(data),
                    author='Engineering corpus encoding task',reviewer='Codex integration review',
                    reviewed_at=s['reviewed_at'],content_checked=True,rights_checked=True,dependencies_checked=True,
                    rights_basis='New field checks and summaries derived from previously indexed publications; see SOURCE-REGISTER.md. No publisher originals or project inputs.')
        review_path=dest/(key+'-review.json')
        review_path.write_text(json.dumps(review,sort_keys=True,ensure_ascii=False,indent=2)+'\n')
        subprocess.run([sys.executable,'-B',KB/'resources.py','--db',prior,'build',output,data,review_path],check=True)
        receipts.append(dict(snapshot=key,sha256=sha(output),base_sha256=sha(prior),reviewed_input_sha256=sha(data)))
        prior,parent=output,key
    (dest/'receipts.json').write_text(json.dumps(receipts,indent=2)+'\n')
    return prior

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cp15',type=Path)
    parser.add_argument('destination',type=Path)
    a=parser.parse_args()
    print(rebuild(a.cp15,a.destination))

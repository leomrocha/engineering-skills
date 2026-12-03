"""Add a digest-reviewed source and its encoded procedures as one immutable snapshot.

Usage: python kb/rework/add_depth.py PRIOR OUTPUT RESOURCES.jsonl SEED.json REVIEW.json
The author and reviewer supply the exact review bytes. This command never approves an input.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

KB=Path(__file__).resolve().parents[1]

def run(base,destination,resources,seed,review):
    def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    receipt=json.loads(review.read_bytes())
    for label,path in [('base_sha256',base),('input_sha256',resources),('source_seed_sha256',seed)]:
        if digest(path)!=receipt[label]:raise ValueError(label+' mismatch')
    subprocess.run([sys.executable,'-B',KB/'resources.py','--db',base,'build',destination,
                    resources,review,'--source-seed',seed],check=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('base','destination','resources','seed','review'):p.add_argument(name,type=Path)
    run(**vars(p.parse_args()))

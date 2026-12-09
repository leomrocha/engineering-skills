#!/usr/bin/env python3
"""Build a deterministic private setup-candidate ZIP and file manifest."""
import hashlib,os,sys
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED,ZipInfo
ROOT=Path(__file__).resolve().parents[1]
PREFIX='engineering-skills-codex-cli-setup-candidate-0.5.23-r1/'
RECEIPTS={'REPORT.md','setup-tests.log','provider-independent-tests.log','installed-c4-tests.log','installed-building-tests.log','npm-ci.log','live-agent-status.json','live-building-brief.stderr'}
def selected():
    paths=[]
    for name in ('README.md','DESIGN-CONTRACT.md','REFERENCES.md','SKILL-DEPENDENCIES.md','CANDIDATE.json','preimplementation-skill-inventory.json','MANIFEST.sha256'):
        p=ROOT/name
        if p.is_file():paths.append(p)
    for folder in ('adapter','release/engineering-skills','tests/fixtures','tooling','tools','fixtures'):
        p=ROOT/folder
        if p.is_dir():paths.extend(q for q in p.rglob('*') if q.is_file() and not any(part=='__pycache__' for part in q.parts) and 'node_modules' not in q.parts)
    for p in (ROOT/'tests/test_setup.py',):
        if p.is_file():paths.append(p)
    for p in (ROOT/'receipts').glob('*'):
        if p.is_file() and p.name in RECEIPTS:paths.append(p)
    return sorted(set(paths),key=lambda p:p.relative_to(ROOT).as_posix())
def manifest(paths):
    lines=[]
    for p in paths:
        if p.name=='MANIFEST.sha256':continue
        rel=p.relative_to(ROOT).as_posix()
        lines.append(f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {rel}')
    data='\n'.join(lines)+'\n'
    (ROOT/'MANIFEST.sha256').write_text(data)
    return data

def build(destination):
    paths=selected();manifest(paths);paths=selected()
    out=Path(destination).resolve();out.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(out,'w',ZIP_DEFLATED,compresslevel=9) as z:
        for p in paths:
            rel=p.relative_to(ROOT).as_posix();name=PREFIX+rel
            info=ZipInfo(name,(1980,1,1,0,0,0));info.compress_type=ZIP_DEFLATED;info.external_attr=(p.stat().st_mode&0xFFFF)<<16
            z.writestr(info,p.read_bytes(),compress_type=ZIP_DEFLATED,compresslevel=9)
    print(f'{out} {out.stat().st_size} bytes {hashlib.sha256(out.read_bytes()).hexdigest()}')
if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('usage: uv run python tools/build_candidate.py OUTPUT.zip')
    build(sys.argv[1])

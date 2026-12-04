#!/usr/bin/env python3
"""Safely remove unchanged managed skills through the official skills CLI."""
import argparse,hashlib,json,os,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
MARK='<!-- Engineering Skills project setup -->'

def tree_hash(root):
    h=hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): return None
        if p.is_file():
            rel=p.relative_to(root).as_posix().encode();h.update(len(rel).to_bytes(4,'big'));h.update(rel);h.update(p.read_bytes())
    return h.hexdigest()

def main():
    p=argparse.ArgumentParser();p.add_argument('--project',required=True);p.add_argument('--cli',required=True);p.add_argument('--skill',action='append');p.add_argument('--apply',action='store_true');a=p.parse_args()
    project=Path(a.project).resolve(); binding=project/'.engineering-skills/binding.json'
    try:b=json.loads(binding.read_text())
    except (OSError,ValueError) as e:p.error(f'binding unavailable: {e}')
    runtime_rel=Path(b['runtime_path'])
    if runtime_rel.is_absolute() or '..' in runtime_rel.parts:p.error('unsafe runtime path in binding')
    runtime=(project/runtime_rel).resolve()
    if not runtime.is_relative_to(project):p.error('runtime path escapes project')
    selected=a.skill or list(b.get('selected_skills',[]))
    if set(selected)-set(b.get('selected_skills',[])):p.error('requested skill is not in this project binding')
    cli=Path(a.cli).resolve()
    if not cli.is_file():p.error(f'pinned skills CLI missing: {cli}')
    remove=[];preserve=[]
    for name in selected:
        path=project/'.agents/skills'/name;canonical=runtime/'skills'/name
        if path.is_symlink() or not path.is_dir():preserve.append((name,'missing or symlinked; no deletion'));continue
        if not canonical.is_dir() or tree_hash(path)!=tree_hash(canonical):preserve.append((name,'modified; preserved as owner data'));continue
        remove.append(name)
    print(json.dumps({'project':str(project),'remove_if_approved':remove,'preserve':preserve,'runtime_retained':str(runtime),'apply':a.apply},indent=2))
    if not a.apply:return 0
    env=dict(os.environ,DISABLE_TELEMETRY='1')
    for name in remove:
        r=subprocess.run(['node',str(cli),'remove',name,'--agent','codex','--yes'],cwd=project,env=env,text=True,capture_output=True)
        if r.returncode:
            print(f'CLI removal failed for {name}: {r.stderr}',file=sys.stderr);return r.returncode
    remaining=[name for name in b.get('selected_skills',[]) if (project/'.agents/skills'/name).exists()]
    if not remaining:
        agents=project/'AGENTS.md'
        if agents.exists() and not agents.is_symlink():
            text=agents.read_text();i=text.find(MARK)
            if i>=0:
                block=text[i:]
                fragment=(HERE/'AGENTS.fragment.md').read_text()
                expected=MARK+'\n'+fragment+'\n'
                if block==expected:
                    prefix=text[:i].rstrip('\n')
                    agents.write_text(prefix+'\n' if prefix else '')
                else:
                    print('AGENTS.md managed block was edited; preserved for owner review',file=sys.stderr)
    return 0
if __name__=='__main__':raise SystemExit(main())

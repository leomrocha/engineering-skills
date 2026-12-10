#!/usr/bin/env python3
"""Stage and apply a project-scoped Engineering Skills reference setup."""
import argparse, datetime, hashlib, json, logging, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE=Path(__file__).resolve().parent
DEFAULT_RUNTIME=HERE.parent/'release'/'engineering-skills'
FRAGMENT=(HERE/'AGENTS.fragment.md').read_text()
# DATABASE: the path of the common SQLite database file inside a runtime folder.
DATABASE='kb/engineering/engineering.sqlite3'

def log_info(message):
    log=logging.getLogger('engineering-skills.setup')
    if not log.handlers:
        handler=logging.StreamHandler(sys.stderr);handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler);log.setLevel(logging.INFO);log.propagate=False
    log.info(message)

def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def tree_digest(root):
    """Return the checksum of a runtime folder tree. The checksum leaves out the file DATABASE."""
    h=hashlib.sha256()
    for p in sorted(root.rglob('*')):
        if p.is_symlink(): raise ValueError(f'symlink in staged runtime: {p}')
        if p.is_file() and p.relative_to(root).as_posix()!=DATABASE:
            rel=p.relative_to(root).as_posix().encode(); h.update(len(rel).to_bytes(4,'big')); h.update(rel)
            with p.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def safe_tree(src,dst):
    for p in src.rglob('*'):
        if p.is_symlink(): raise ValueError(f'symlink in runtime source: {p}')
        if not p.resolve().is_relative_to(src.resolve()): raise ValueError(f'path escape: {p}')
    shutil.copytree(src,dst)

def stage(args):
    project=Path(args.project).resolve(); stage_dir=Path(args.stage_dir).resolve()
    if project==stage_dir or project in stage_dir.parents or stage_dir in project.parents:
        raise ValueError('staging directory must be outside the project tree')
    runtime=Path(args.runtime).resolve(); manifest=json.loads((runtime/'engineering-package.json').read_text())
    db=runtime/DATABASE
    if not db.is_file(): raise ValueError('runtime common database missing')
    selected=args.skill or [p.name for p in sorted((runtime/'skills').iterdir()) if (p/'SKILL.md').is_file()]
    known={p.name for p in (runtime/'skills').iterdir() if (p/'SKILL.md').is_file()}
    if set(selected)-known: raise ValueError('unknown selected skill: '+','.join(sorted(set(selected)-known)))
    if stage_dir.exists(): raise ValueError('staging directory already exists')
    stage_dir.mkdir(parents=True)
    safe_tree(runtime,stage_dir/'runtime')
    token=hashlib.sha256(os.urandom(32)).hexdigest()[:20]
    plan={'plan_id':token,'project':str(project),'runtime_relative':'.engineering-skills/runtime/'+manifest['version'],'package_version':manifest['version'],'installed_kb_sha256':digest(db),'runtime_tree_sha256':tree_digest(stage_dir/'runtime'),'selected_skills':selected,'skill_cli_version':'1.10.0','client':'codex','planned_writes':['.engineering-skills/runtime/'+manifest['version'],'.engineering-skills/binding.json','.engineering-skills/run.py','AGENTS.md','skills-lock.json']+['.agents/skills/'+name+'/' for name in selected],'stage_dir':str(stage_dir),'status':'STAGED'}
    (stage_dir/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    (stage_dir/'AGENTS.fragment.md').write_text(FRAGMENT)
    shutil.copy2(HERE/'run.py',stage_dir/'run.py')
    print(json.dumps(plan,indent=2))

def merge_agents(old,fragment):
    marker='<!-- Engineering Skills project setup -->'
    if marker in old: raise ValueError('managed AGENTS block already exists; use the explicit update workflow')
    if old and not old.endswith('\n'): old+='\n'
    return old+'\n'+marker+'\n'+fragment+'\n'

def apply(args):
    s=Path(args.stage_dir).resolve(); plan=json.loads((s/'plan.json').read_text()); project=Path(plan['project'])
    if args.approval!=plan['plan_id']: raise ValueError('approval token does not match staged plan')
    if not project.is_dir(): raise ValueError('project must already exist')
    runtime=project/plan['runtime_relative']; agents=project/'AGENTS.md'; skills=project/'.agents/skills'
    private_dir=project/'.engineering-skills'
    for path in (project/'.agents', skills, private_dir, private_dir/'runtime'):
        if path.is_symlink(): raise ValueError(f'symlink at managed path; no writes made: {path}')
    if (private_dir/'binding.json').exists() or (private_dir/'run.py').exists():
        raise ValueError('project binding/helper already exists; no writes made')
    if agents.exists() and '<!-- Engineering Skills project setup -->' in agents.read_text():
        raise ValueError('managed AGENTS block already exists; no writes made')
    if runtime.exists(): raise ValueError(f'runtime collision; no writes made: {runtime}')
    for name in plan['selected_skills']:
        target=skills/name
        if target.exists() or target.is_symlink(): raise ValueError(f'skill collision; no writes made: {target}')
    if agents.exists() and agents.is_symlink(): raise ValueError('AGENTS.md is a symlink; no writes made')
    cli=Path(args.cli).resolve()
    if not cli.is_file(): raise ValueError(f'pinned skills CLI not found: {cli}')
    source=s/'runtime'
    if tree_digest(source)!=plan['runtime_tree_sha256']:
        raise ValueError('staged runtime tree digest changed; no writes made')
    if digest(source/DATABASE)!=plan['installed_kb_sha256']: log_info('database changed since install')
    project.mkdir(parents=True,exist_ok=True)
    runtime.parent.mkdir(parents=True,exist_ok=True)
    old_agents=agents.read_text() if agents.exists() else None
    lock=project/'skills-lock.json'; old_lock=lock.read_bytes() if lock.exists() else None
    with tempfile.TemporaryDirectory(prefix='.engskill-setup-',dir=runtime.parent) as td:
        temp=Path(td)/'runtime'; safe_tree(source,temp); temp.rename(runtime)
    try:
        base=old_agents or ''
        agents.write_text(merge_agents(base,(s/'AGENTS.fragment.md').read_text()))
        cmd=['node',str(cli),'add',str(runtime)]
        for name in plan['selected_skills']: cmd.extend(['--skill',name])
        cmd.extend(['--agent','codex','--copy','--yes'])
        env=dict(os.environ,DISABLE_TELEMETRY='1')
        run=subprocess.run(cmd,cwd=project,env=env,text=True,capture_output=True)
        (s/'skills-cli.stdout').write_text(run.stdout); (s/'skills-cli.stderr').write_text(run.stderr)
        if run.returncode: raise RuntimeError(f'skills CLI failed with status {run.returncode}')
        binding={'package_version':plan['package_version'],'runtime_path':plan['runtime_relative'],'installed_kb_sha256':digest(runtime/DATABASE),'installed_at':utc_now(),'scope':'project','client':'codex','selected_skills':plan['selected_skills']}
        bd=project/'.engineering-skills'; bd.mkdir(exist_ok=True)
        (bd/'binding.json').write_text(json.dumps(binding,indent=2)+'\n')
        shutil.copy2(s/'run.py',bd/'run.py')
        plan['status']='APPLIED'; (s/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    except Exception:
        if old_agents is None: agents.unlink(missing_ok=True)
        else: agents.write_text(old_agents)
        if old_lock is None: lock.unlink(missing_ok=True)
        else: lock.write_bytes(old_lock)
        for name in plan['selected_skills']:
            target=skills/name
            if target.is_symlink(): target.unlink(missing_ok=True)
            elif target.is_dir(): shutil.rmtree(target,ignore_errors=True)
        shutil.rmtree(runtime,ignore_errors=True)
        try: skills.rmdir()
        except OSError: pass
        try: runtime.parent.rmdir()
        except OSError: pass
        try: runtime.parent.parent.rmdir()
        except OSError: pass
        raise
    print(json.dumps({'status':'APPLIED','runtime':str(runtime),'skills':plan['selected_skills'],'binding':str(project/'.engineering-skills/binding.json')},indent=2))

def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('stage'); q.add_argument('--project',required=True); q.add_argument('--stage-dir',required=True); q.add_argument('--runtime',default=str(DEFAULT_RUNTIME)); q.add_argument('--skill',action='append'); q.set_defaults(fn=stage)
    q=sub.add_parser('apply'); q.add_argument('--stage-dir',required=True); q.add_argument('--approval',required=True); q.add_argument('--cli',required=True); q.set_defaults(fn=apply)
    a=p.parse_args()
    try:a.fn(a)
    except Exception as e: print(f'setup failed: {e}',file=sys.stderr); return 2
    return 0
if __name__=='__main__': raise SystemExit(main())

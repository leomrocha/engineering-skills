#!/usr/bin/env python3
"""Run one file from the project-pinned common runtime."""
import json,os,shlex,subprocess,sys,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
BINDING=HERE/'binding.json'
BINDER='installers/multiclient/adapter/bind_runtime.py'
def damaged(reason,data=None):
    """Name the damage of the binding and the command that writes it again. harness/state.py gives the same command."""
    folder='.engineering-skills/runtime/'
    runtimes=sorted((p for p in (HERE/'runtime').glob('*') if (p/BINDER).is_file()),key=lambda p:p.stat().st_mtime)
    recorded=data.get('runtime_path') if isinstance(data,dict) else None
    proved=[p for p in runtimes if folder+p.name==recorded] or runtimes
    name=proved[0].name if len(proved)==1 else 'VERSION'
    kept='.engineering-skills/replaced-'+time.strftime('%Y%m%dT%H%M%SZ',time.gmtime())
    files=['.engineering-skills/'+p.name for p in (BINDING,HERE/'run.py') if p.is_file()]
    lines=[['cd',str(HERE.parent)],['mkdir',kept],['mv',*files,kept],
           [sys.executable,'-B',folder+name+'/'+BINDER,'--project','.','--runtime',folder+name]]
    choice='' if name!='VERSION' else f'VERSION in the command is the runtime of this project. The binding does not name it, and {len(runtimes)} runtimes stand in {HERE/"runtime"}. '
    if choice and runtimes: choice+=f'The newest one is {runtimes[-1].name}. '
    print(f'{BINDING}: {reason}. {choice}This command keeps the present files in {kept} and writes binding.json again: '+' && '.join(map(shlex.join,lines)),file=sys.stderr)
    return 3
def main(argv):
    if not argv: return 2
    if (HERE / 'update-journal.json').exists():
        print('project runtime update is interrupted; recover the reviewed update before retrieval', file=sys.stderr)
        return 3
    try:
        b=json.loads(BINDING.read_text())
    except FileNotFoundError:
        return damaged('the file is absent')
    except (OSError,ValueError,RecursionError) as e:
        return damaged(f'no program can read the file as JSON: {e}')
    if not isinstance(b,dict): return damaged('the file holds no JSON object')
    fields=dict(package_version=str,runtime_path=str,code_binding_version=int,code_sha256=dict)
    wrong=[f"the field {name} {'has a wrong type' if name in b else 'is absent'}" for name,kind in fields.items()
           if type(b.get(name,{})) is not kind]    # an earlier installer wrote no code_sha256
    if wrong: return damaged(', '.join(wrong),b)
    try:
        if b['code_binding_version'] != 1:
            raise ValueError('expected a project code binding version 1')
        rel=Path(b['runtime_path'])
        if rel.is_absolute() or '..' in rel.parts:
            print('runtime binding path is not project-relative',file=sys.stderr);return 3
        runtime=(HERE.parent/rel).resolve()
        if not runtime.is_relative_to(HERE.parent.resolve()):
            print('runtime binding escaped project root',file=sys.stderr);return 3
        manifest=json.loads((runtime/'engineering-package.json').read_text())
    except (OSError,ValueError,KeyError,TypeError) as e:
        print(f'bound runtime unavailable: {e}',file=sys.stderr);return 3
    if manifest.get('version')!=b.get('package_version'):
        print('runtime package version mismatch; retrieval blocked',file=sys.stderr);return 3
    relcmd=Path(argv[0])
    if relcmd.is_absolute() or '..' in relcmd.parts:
        print('runtime command must be a relative path without traversal',file=sys.stderr);return 2
    target=(runtime/relcmd).resolve()
    if not target.is_relative_to(runtime) or not target.is_file():
        print(f'runtime command missing or outside pinned runtime: {argv[0]}',file=sys.stderr);return 2
    env=dict(os.environ,ENGINEERING_SKILLS_RUNTIME=str(runtime),ENGINEERING_SKILLS_BINDING=str(BINDING))
    return subprocess.run([sys.executable,'-B',str(target),*argv[1:]],env=env).returncode
if __name__=='__main__': raise SystemExit(main(sys.argv[1:]))

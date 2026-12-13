#!/usr/bin/env python3
"""Run one file from the project-pinned common runtime."""
import json,os,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
BINDING=HERE/'binding.json'
def main(argv):
    if not argv: return 2
    if (HERE / 'update-journal.json').exists():
        print('project runtime update is interrupted; recover the reviewed update before retrieval', file=sys.stderr)
        return 3
    try:
        b=json.loads(BINDING.read_text())
    except (OSError,ValueError) as e:
        print(f'project runtime binding unavailable at {BINDING}: {e}',file=sys.stderr);return 3
    try:
        if not isinstance(b, dict) or b.get('code_binding_version') != 1:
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

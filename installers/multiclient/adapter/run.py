#!/usr/bin/env python3
"""Run one file from the project-pinned common runtime."""
import hashlib,json,logging,os,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
BINDING=HERE/'binding.json'
def log_info(message):
    log=logging.getLogger('engineering-skills.run')
    if not log.handlers:
        handler=logging.StreamHandler(sys.stderr);handler.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
        log.addHandler(handler);log.setLevel(logging.INFO);log.propagate=False
    log.info(message)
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
        rel=Path(b['runtime_path'])
        if rel.is_absolute() or '..' in rel.parts:
            print('runtime binding path is not project-relative',file=sys.stderr);return 3
        runtime=(HERE.parent/rel).resolve()
        if not runtime.is_relative_to(HERE.parent.resolve()):
            print('runtime binding escaped project root',file=sys.stderr);return 3
        manifest=json.loads((runtime/'engineering-package.json').read_text())
    except (OSError,ValueError,KeyError) as e:
        print(f'bound runtime unavailable: {e}',file=sys.stderr);return 3
    if manifest.get('version')!=b.get('package_version'):
        print('runtime package version mismatch; retrieval blocked',file=sys.stderr);return 3
    db=runtime/'kb/engineering/engineering.sqlite3'
    if not db.is_file():
        print(f'common knowledge database missing: {db}',file=sys.stderr);return 3
    h=hashlib.sha256()
    with db.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    # A binding written before the key installed_kb_sha256 existed holds the checksum in database_sha256.
    if h.hexdigest()!=b.get('installed_kb_sha256',b.get('database_sha256')):
        log_info('database changed since install')
    relcmd=Path(argv[0])
    if relcmd.is_absolute() or '..' in relcmd.parts:
        print('runtime command must be a relative path without traversal',file=sys.stderr);return 2
    target=(runtime/relcmd).resolve()
    if not target.is_relative_to(runtime) or not target.is_file():
        print(f'runtime command missing or outside pinned runtime: {argv[0]}',file=sys.stderr);return 2
    env=dict(os.environ,ENGINEERING_SKILLS_RUNTIME=str(runtime),ENGINEERING_SKILLS_BINDING=str(BINDING))
    return subprocess.run([sys.executable,'-B',str(target),*argv[1:]],env=env).returncode
if __name__=='__main__': raise SystemExit(main(sys.argv[1:]))

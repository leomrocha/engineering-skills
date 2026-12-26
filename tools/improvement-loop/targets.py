"""Check targets.json or print its counts.

Usage: uv run python -B TOOLS/targets.py check|count TARGETS
check prints one JSON line: ok, errors (texts), kbs, targets, engine (the count of the optional targets of the key engine,
which kb/engine_loop.py reads: unique names, the kind files and tracked paths). count prints the same line without the checks of paths."""
import sys

from common import ROOT, emit, read_json

mode, path = sys.argv[1], sys.argv[2]
data = read_json(path)
errors = []
if not isinstance(data, dict) or not isinstance(data.get('kbs'), list) or not isinstance(data.get('targets'), list):
    emit(dict(ok=False, errors=['targets.json holds no object with the lists kbs and targets'], kbs=0, targets=0))
    sys.exit(2)
names = set()
for kb in data['kbs']:
    for key in ('name', 'kb', 'db', 'build_out', 'loop_dir', 'files_dir'):
        if not isinstance(kb.get(key), str) or not kb[key]:
            errors.append(f"kbs entry {kb.get('name')}: key {key} missing")
    if 'staging' not in kb:
        errors.append(f"kbs entry {kb.get('name')}: key staging missing (a path or null)")
    for key in ('build_out', 'loop_dir'):
        if isinstance(kb.get(key), str) and not kb[key].startswith(('tmp/', '_local/')):
            errors.append(f"kbs entry {kb.get('name')}: {key} lies outside tmp/ and _local/")
    names.add(kb.get('name'))
seen = set()
for target in data['targets']:
    for key in ('name', 'kb', 'label'):
        if not isinstance(target.get(key), str) or not target[key]:
            errors.append(f"targets entry {target.get('name')}: key {key} missing")
    if 'domain_id' not in target:
        errors.append(f"targets entry {target.get('name')}: key domain_id missing (a kb_domain row or null)")
    if target.get('kb') not in names:
        errors.append(f"targets entry {target.get('name')}: kb {target.get('kb')} is no kbs entry")
    kb = next((k for k in data['kbs'] if k.get('name') == target.get('kb')), None)
    if mode == 'check' and kb and isinstance(kb.get('kb'), str) and not (ROOT / kb['kb'] / 'kb.json').is_file():
        errors.append(f"targets entry {target.get('name')}: {kb['kb']}/kb.json does not exist")
    if target.get('name') in seen:
        errors.append(f"targets entry {target.get('name')}: the name occurs 2 times")
    seen.add(target.get('name'))
if 'engine' in data:
    import engine_loop
    errors += engine_loop.engine_errors(data, ROOT if mode == 'check' else None)
engine = data.get('engine')
emit(dict(ok=not errors, errors=errors, kbs=len(data['kbs']), targets=len(data['targets']),
          engine=len(engine) if isinstance(engine, list) else 0))
sys.exit(0 if not errors else 2)

"""Write the probe set of each knowledge base: the 2 smallest HTML or Markdown source files of its source list.

Usage: uv run python -B TOOLS/probe_sets.py TARGETS
Output: WORK/probe/KB_NAME.json with the key targets (paths relative to the repository root), and one JSON line with
ok, kbs (count), files (count) and counts (the count of files per knowledge base). A probe set is the source list of the generalization check."""
import sys

from common import WORK, ROOT, emit, read_jsonl, targets, write_json

data, kbs = targets(sys.argv[1])
counts = {}
for name, kb in kbs.items():
    folder = ROOT / kb['kb']
    files = []
    for entry in read_jsonl(folder / 'sources.jsonl'):
        path = (folder / entry.get('path', '')).resolve()
        if path.is_file() and path.suffix.lower() in ('.html', '.htm', '.md') and not entry.get('status'):
            files.append((path.stat().st_size, str(path.relative_to(ROOT)) if ROOT in path.parents else str(path)))
    files.sort()
    write_json(WORK / 'probe' / f'{name}.json', dict(targets=[path for size, path in files[:2]]))
    counts[name] = min(2, len(files))
emit(dict(ok=True, kbs=len(counts), files=sum(counts.values()), counts=counts))

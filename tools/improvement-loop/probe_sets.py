"""Write the probe set of each knowledge base: the 2 smallest HTML or Markdown source files of its source list.

Usage: uv run python -B TOOLS/probe_sets.py TARGETS
Output: WORK/probe/KB_NAME.json with the keys targets (paths relative to the repository root), covered_types (per source
type with a probe: the counts probes and sources) and types_without_probe (the count of sources per type without a
probe). One JSON line with ok, kbs (count), files (count), counts (the count of files per knowledge base), coverage
(covered_types and types_without_probe per knowledge base) and coverage_text (the same as text). A source type is the
ending of the file name in the source list. A probe set is the source list of the generalization check."""
from collections import Counter
from pathlib import Path
import sys

from common import WORK, ROOT, emit, read_jsonl, targets, write_json

NO_ENDING = 'no file name ending'


def source_type(path):
    return Path(path).suffix.lower().lstrip('.') or NO_ENDING


def listed(counts):
    return ', '.join(f'{name} ({count})' for name, count in counts) or 'none'


def probe_sets(targets_path):
    data, kbs = targets(targets_path)
    counts, coverage, texts = {}, {}, []
    for name, kb in kbs.items():
        folder = ROOT / kb['kb']
        files, types = [], Counter()
        for entry in read_jsonl(folder / 'sources.jsonl'):
            if entry.get('status') or not entry.get('path'):
                continue
            path = (folder / entry['path']).resolve()
            types[source_type(path)] += 1
            if path.is_file() and path.suffix.lower() in ('.html', '.htm', '.md'):
                files.append((path.stat().st_size, str(path.relative_to(ROOT)) if ROOT in path.parents else str(path)))
        files.sort()
        chosen = [path for size, path in files[:2]]
        probes = Counter(map(source_type, chosen))
        coverage[name] = dict(
            covered_types={kind: dict(probes=probes[kind], sources=types[kind]) for kind in sorted(probes)},
            types_without_probe={kind: types[kind] for kind in sorted(types) if kind not in probes})
        texts.append(f'{name}: source types with a probe: '
                     + listed((kind, f'{probes[kind]} of {types[kind]} sources') for kind in sorted(probes))
                     + '; source types without a probe: '
                     + listed((kind, f'{count} sources') for kind, count in coverage[name]['types_without_probe'].items()))
        write_json(WORK / 'probe' / f'{name}.json', dict(targets=chosen, **coverage[name]))
        counts[name] = len(chosen)
    return dict(ok=True, kbs=len(counts), files=sum(counts.values()), counts=counts, coverage=coverage,
                coverage_text='. '.join(texts))


if __name__ == '__main__':
    emit(probe_sets(sys.argv[1]))

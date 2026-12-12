"""Download each missing source file of the knowledge bases of the target list.

Usage: uv run python -B tools/improvement-loop/fetch_sources.py [TARGETS] [--dry-run]
TARGETS: the target list, default tools/improvement-loop/targets.json. For each kbs entry, the command reads the source
list kb/NAME/sources.jsonl and the staged list of the key staging (when not null). For each entry whose file is
missing and whose download_url starts with http:// or https://, it runs `kb/acquire.py DOWNLOAD_URL --path FILE
--source-list LIST --id ID` with the keys title, publisher, edition, url and licence of the entry. kb/acquire.py
downloads only a missing file and keeps the other entries. An entry without such an address stays missing: the
output lists it. An entry with the invalid-source mark (key status) has no file to fetch. --dry-run runs no download
and lists the missing files in the key missing.
Output: one JSON line with fetched, failed, missing, without_address (lists of "LIST ID"), invalid and present
(counts)."""
import argparse
from pathlib import Path
import subprocess
import sys

from common import ROOT, emit, read_jsonl, targets

sys.path.insert(0, str(ROOT / 'kb'))
import acquire  # noqa: E402

DEFAULT_TARGETS = 'tools/improvement-loop/targets.json'


def fetch_all(targets_path, dry_run=False):
    _, kbs = targets(ROOT / targets_path)
    result = dict(fetched=[], failed=[], missing=[], without_address=[], invalid=0, present=0)
    for kb in kbs.values():
        lists = [ROOT / kb['kb'] / 'sources.jsonl'] + ([ROOT / kb['staging']] if kb.get('staging') else [])
        for source_list in lists:
            label = str(source_list.relative_to(ROOT))
            for entry in read_jsonl(source_list):
                if not entry.get('id') or not entry.get('path'):
                    continue
                if entry.get('status'):  # invalid-source mark of kb/acquire.py: no file to fetch
                    result['invalid'] += 1
                    continue
                path = acquire.entry_path(source_list, entry)
                if path.is_file():
                    result['present'] += 1
                    continue
                address = entry.get('download_url') or ''
                if not address.startswith(('http://', 'https://')):
                    result['without_address'].append(f"{label} {entry['id']}")
                    continue
                if dry_run:
                    result['missing'].append(f"{label} {entry['id']}")
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                args = [sys.executable, '-B', 'kb/acquire.py', address, '--path', str(path), '--source-list',
                        str(source_list), '--id', entry['id']]
                for key in ('title', 'publisher', 'edition', 'url', 'licence'):
                    if entry.get(key):
                        args += [f'--{key}', str(entry[key])]
                done = subprocess.run(args, capture_output=True, text=True, cwd=ROOT)
                ok = done.returncode == 0 and path.is_file()
                result['fetched' if ok else 'failed'].append(f"{label} {entry['id']}")
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('targets', nargs='?', default=DEFAULT_TARGETS)
    parser.add_argument('--dry-run', action='store_true')
    a = parser.parse_args()
    emit(fetch_all(a.targets, a.dry_run))

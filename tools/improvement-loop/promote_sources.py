"""Register staged sources in the source list of a knowledge base folder, inside a page budget.

Usage: uv run python -B TOOLS/promote_sources.py TARGETS KB_NAME --max K --pages P [--domain NAME] [--ids ID ...]
The command selects entries of the staged list that the list kb/NAME/sources.jsonl does not hold and that carry no
invalid-source mark. Order: the entries of --domain first (the file NAME-domains.json beside the staged list NAME.jsonl), then the files without pages
(not PDF), then the PDF files by ascending page count. The PDF files stay inside the budget of P pages (the first PDF
of a call enters also above the budget when the call selected no other PDF and P > 0). --ids selects these entries
only, with no budget. The command registers each selected entry with `kb/acquire.py DOWNLOAD_URL --path FILE
--source-list kb/NAME/sources.jsonl --id ID ...`: the file exists, so no network call happens.
Output: one JSON line with promoted (ids), count, pdf_pages, remaining (staged entries not registered)."""
import argparse
from pathlib import Path
import subprocess
import sys

from common import ROOT, emit, read_json, read_jsonl, targets


def pages(path):
    if path.suffix.lower() != '.pdf':
        return 0
    try:
        import pypdfium2
        return len(pypdfium2.PdfDocument(str(path)))
    except Exception:
        return 10 ** 6


def promote(targets_path, name, maximum, budget, domain=None, ids=None):
    data, kbs = targets(targets_path)
    kb = kbs[name]
    if not kb.get('staging'):
        return dict(promoted=[], count=0, pdf_pages=0, remaining=0)
    staging = ROOT / kb['staging']
    source_list = ROOT / kb['kb'] / 'sources.jsonl'
    have = {entry.get('id') for entry in read_jsonl(source_list)}
    domains = read_json(staging.with_name(staging.stem + '-domains.json'), {}) or {}
    staged = [e for e in read_jsonl(staging) if e.get('id') not in have and not e.get('status') and e.get('sha256')]
    rows = []
    for entry in staged:
        path = (staging.parent / entry['path']).resolve()
        if not (path.is_relative_to((ROOT / kb['files_dir']).resolve()) or path.is_relative_to(staging.parent.resolve())):
            raise ValueError(f'staged source {entry["id"]} lies outside the source directory')
        if path.is_file():
            rows.append((entry, path, pages(path)))
    if ids:
        chosen = [row for row in rows if row[0]['id'] in ids]
    else:
        rows.sort(key=lambda row: (domains.get(row[0]['id']) != domain if domain else False, row[2], row[0]['id']))
        chosen, used = [], 0
        for row in rows:
            if len(chosen) >= maximum:
                break
            if row[2] and used and used + row[2] > budget:
                continue
            if row[2] and not budget:
                continue
            chosen.append(row)
            used += row[2]
    promoted, pdf_pages = [], 0
    for entry, path, count in chosen:
        args = [sys.executable, '-B', 'kb/acquire.py', entry.get('download_url') or entry.get('url') or 'no address',
                '--path', str(path), '--source-list', str(source_list), '--id', entry['id']]
        for key in ('title', 'publisher', 'edition', 'url', 'licence'):
            if entry.get(key):
                args += [f'--{key}', str(entry[key])]
        if subprocess.run(args, capture_output=True, text=True, cwd=ROOT).returncode == 0:
            promoted.append(entry['id'])
            pdf_pages += count if count < 10 ** 6 else 0
    return dict(promoted=promoted, count=len(promoted), pdf_pages=pdf_pages, remaining=len(rows) - len(promoted))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('targets')
    parser.add_argument('kb')
    parser.add_argument('--max', type=int, required=True)
    parser.add_argument('--pages', type=int, required=True)
    parser.add_argument('--domain')
    parser.add_argument('--ids', nargs='*')
    a = parser.parse_args()
    emit(promote(a.targets, a.kb, a.max, a.pages, a.domain, a.ids))

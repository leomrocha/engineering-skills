"""Register staged sources in the source list of a knowledge base folder, inside a page budget.

Usage: uv run python -B TOOLS/promote_sources.py TARGETS KB_NAME --max K --pages P [--domain NAME] [--ids ID ...]
The command selects entries of the staged list that the list kb/NAME/sources.jsonl does not hold and that carry no
invalid-source mark. Order: the entries of --domain first (the file NAME-domains.json beside the staged list NAME.jsonl), then the files without pages
(not PDF), then the PDF files by ascending page count. The PDF files stay inside the budget of P pages (the first PDF
of a call enters also above the budget when the call selected no other PDF and P > 0). --ids selects these entries
only, with no budget. The command registers each selected entry with `kb/acquire.py DOWNLOAD_URL --path FILE
--source-list kb/NAME/sources.jsonl --id ID ...`: the file exists, so no network call happens.
Output: one JSON line with promoted (ids), count, pdf_pages, remaining (count of the staged entries not registered),
refused (one object per refused entry: id, path, stage and error; the stages are "file absent", "page count" and
"registration") and waiting (id and pages of each entry that waits for a later call: --max or --pages left it out).
A PDF without a readable page count enters only through --ids."""
import argparse
from pathlib import Path
import subprocess
import sys

from common import ROOT, emit, read_json, read_jsonl, targets


def pages(path):
    """The page count (0 for a file of another type, None when no code can read it) and the error text."""
    if path.suffix.lower() != '.pdf':
        return 0, None
    try:
        import pypdfium2
        return len(pypdfium2.PdfDocument(str(path))), None
    except Exception as error:
        return None, f'{type(error).__name__}: {error}'


def promote(targets_path, name, maximum, budget, domain=None, ids=None):
    data, kbs = targets(targets_path)
    kb = kbs[name]
    if not kb.get('staging'):
        return dict(promoted=[], count=0, pdf_pages=0, remaining=0, refused=[], waiting=[])
    staging = ROOT / kb['staging']
    source_list = ROOT / kb['kb'] / 'sources.jsonl'
    have = {entry.get('id') for entry in read_jsonl(source_list)}
    domains = read_json(staging.with_name(staging.stem + '-domains.json'), {}) or {}
    staged = [e for e in read_jsonl(staging) if e.get('id') not in have and not e.get('status') and e.get('sha256')]
    rows, refused = [], {}

    def refuse(entry, path, stage, error):
        refused[entry['id']] = dict(id=entry['id'], path=str(path), stage=stage, error=error)

    for entry in staged:
        path = (staging.parent / entry['path']).resolve()
        if not (path.is_relative_to((ROOT / kb['files_dir']).resolve()) or path.is_relative_to(staging.parent.resolve())):
            raise ValueError(f'staged source {entry["id"]} lies outside the source directory')
        if not path.is_file():
            refuse(entry, path, 'file absent', 'the staged list names a file that does not exist')
            continue
        count, error = pages(path)
        if error:
            refuse(entry, path, 'page count', error)
        rows.append((entry, path, count))
    if ids:
        chosen = [row for row in rows if row[0]['id'] in ids]
    else:
        rows = [row for row in rows if row[2] is not None]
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
        done = subprocess.run(args, capture_output=True, text=True, cwd=ROOT)
        if done.returncode == 0:
            promoted.append(entry['id'])
            refused.pop(entry['id'], None)
            pdf_pages += count or 0
        else:
            refuse(entry, path, 'registration', done.stderr.strip() or done.stdout.strip()
                   or f'kb/acquire.py ended with exit code {done.returncode} and no text')
    waiting = [dict(id=entry['id'], pages=count) for entry, path, count in rows
               if entry['id'] not in promoted and entry['id'] not in refused]
    return dict(promoted=promoted, count=len(promoted), pdf_pages=pdf_pages, remaining=len(staged) - len(promoted),
                refused=list(refused.values()), waiting=waiting)


def refused_text(refused):
    """The refused entries as text, "" without one."""
    if not refused:
        return ''
    return (f'{len(refused)} staged sources not registered: '
            + '; '.join(f"{row['id']}, {row['stage']}: {row['error']} ({row['path']})" for row in refused))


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

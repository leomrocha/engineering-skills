"""Copy the public projection of a verified run into docs/benchmarks/.

    python -m harness.benchmark.render.export RUN            show the checks and the files; write nothing
    python -m harness.benchmark.render.export RUN --apply    write docs/benchmarks/runs/<run name>/ and the entry page

The step refuses a run that fails verification, a run with a private case or suite, a public file with private data
and a change of an exported run. --reference makes the run the reference run of the entry page. An earlier reference
run keeps its folder and its address.
"""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys

from ...checks import record_stop
from ..model import PUBLIC, RUN_FILES, need
from ..renderer import Run
from ..suite import ROOT
from . import pages
from .doc import Link, Page, source
from .scan import scan
from .view import ROLES, collect

DOCS = ROOT / 'docs/benchmarks'
REGISTRY = 'runs.json'


class Refused(ValueError):
    """The export wrote nothing."""


def refuse(condition, message):
    if condition:
        raise Refused(message)


def private_labels(run):
    """Names of the run that must stay local: private suites and cases, and collections outside the public projection."""
    info = run.json('run')
    labels = {name for name, item in info.get('suites', {}).items() if item.get('private')}
    labels |= {row['case']['id'] for row in run.cases if row['case'].get('cohort') != 'public'}
    saved = run.json('kb_statistics')
    if saved:
        labels |= {row['alias'] for row in saved.get('collections', []) if row.get('group') != 'canonical'}
    return sorted(labels)


def read_registry(docs):
    path = docs / REGISTRY
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else dict(reference=None, runs={})


def entry_record(folder):
    view = collect(Run(folder), public=True)
    return dict(run_date=view['info'].get('created_utc'), state=view['info'].get('state'),
                profile=view['options'].get('profile'), role=view['options'].get('role'),
                version=view['revision'].get('package_version'), commit=view['revision'].get('commit'),
                method_digest=view['method_digest'], questions=pages.questions(view), result=pages.answer(view),
                benefit=pages.benefit(view, 'better')[0], regression=pages.benefit(view, 'worse')[0],
                trade_offs=pages.trade_offs(view), incomplete=pages.incomplete(view), command=view['command'])


def entry(registry):
    """Source of the entry page docs/benchmarks/index.html, from the register of exported runs."""
    page = Page('entry', 'Benchmarks')
    page.heading('Benchmarks', 1)
    page.quote(pages.QUOTE)
    reference = registry['runs'].get(registry['reference']) if registry['reference'] else None
    if reference:
        page.text('Reference run: ', Link(registry['reference'], site=f'/benchmarks/runs/{registry["reference"]}/'),
                  f', run date {reference["run_date"]}, package version {reference["version"]}, profile {reference["profile"]}. '
                  + ROLES.get(reference['role'], ROLES['not stated']))
        for key, title in (('questions', 'Question'), ('result', 'Result'), ('benefit', 'Largest benefit'),
                           ('regression', 'Largest regression'), ('trade_offs', 'Quality trade-off'),
                           ('incomplete', 'Incomplete coverage')):
            page.heading(title)
            value = reference[key]
            page.items(value) if isinstance(value, list) else page.text(value)
        base = f'/benchmarks/runs/{registry["reference"]}/'
        page.text('Supporting cases and evidence: ', Link('comparison', site=base + 'comparison/'), ' · ',
                  Link('case catalog', site=base + 'cases/'), ' · ', Link('failure register', site=base + 'failures/'))
        page.heading('Reproduce')
        page.command(reference['command'])
    else:
        page.heading('Result')
        page.text('No reference run is exported. This page shows no measured value.' if not registry['runs'] else
                  'No run is the reference run. Open a run below.')
        page.heading('Reproduce')
        page.command('eng_sk benchmark')
    page.heading('Runs')
    method = reference and reference['method_digest']
    page.table('Exported runs', ['Run', 'Run date (UTC)', 'Version', 'Profile', 'State', 'Operator role',
                                 'Method against the reference run', 'Pages'], [
        [Link(name, site=f'/benchmarks/runs/{name}/'), row['run_date'], row['version'], row['profile'], row['state'],
         row['role'], 'no reference run' if not method else 'equal' if row['method_digest'] == method else
         'differs: the values of the two runs show no trend',
         [Link(title, site=f'/benchmarks/runs/{name}/{path}') for title, path in (
             ('comparison', 'comparison/'), ('methodology', 'methodology/'), ('metrics', 'metrics/'), ('cases', 'cases/'),
             ('failures', 'failures/'), ('bibliography', 'bibliography/'), ('reproduction', 'reproduction/'))]]
        for name, row in sorted(registry['runs'].items(), reverse=True)], 'none')
    page.heading('Sources and method')
    page.items([Link('Benchmark bibliography', site='/benchmarks/bibliography.html'),
                Link('Source register', site='/benchmarks/research/sources.json'),
                Link('Metric cross-reference', site='/benchmarks/research/metric-crosswalk.json')])
    page.text('Each run holds its own methodology, metric dictionary, case catalog, failure register, knowledge base '
              'statistics, bibliography and reproduction steps.')
    return source(page, '/benchmarks/', '/benchmarks/', {})


def export(folder, docs=DOCS, apply=False, reference=False, terms=(), allow=(), names=None):
    """Return dict(run, destination, files, state). Raise Refused before any write."""
    from ..runner import build_pages
    from ..verify import verify

    folder, docs = Path(folder).resolve(), Path(docs)
    name = folder.name
    refuse(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name), f'the run folder name {name!r} is not safe for an address')
    checked = verify(folder)
    refuse(checked['status'] != 'VERIFIED', 'the run is not verified:\n' + '\n'.join(
        f'  {row["check"]}: {problem}' for row in checked['checks'] for problem in row['problems']))
    run = Run(folder)
    info = run.json('run')
    hidden = collect(run, public=True)['excluded']
    refuse(hidden['cases'] or hidden['suites'], f'the run holds {hidden["cases"]} cases and {hidden["suites"]} suites that '
           'are not public; run the benchmark again without --extension')
    built, problems = build_pages(folder)
    refuse(problems, f'a renderer failed: {problems}')
    files = {path.removeprefix(f'{PUBLIC}/'): data for path, data in built.items() if path.startswith(f'{PUBLIC}/')}
    refuse('index.html' not in files, 'the run holds no public page')
    present = {path.relative_to(folder / PUBLIC).as_posix() for path in (folder / PUBLIC).rglob('*') if path.is_file()}
    refuse(present - set(files), f'public/ holds files that no renderer made: {sorted(present - set(files))}')
    if reference:
        refuse(info['state'] != 'complete', f'a {info["state"]} run cannot be the reference run')
        refuse(info['options']['profile'] == 'quick', 'a run of the profile quick cannot be the reference run')
    destination = docs / 'runs' / name
    exists = destination.exists()
    if exists:
        old = {path.relative_to(destination).as_posix(): path.read_bytes() for path in destination.rglob('*')
               if path.is_file()}
        refuse(old != files, f'runs/{name} is exported with other content; an exported run never changes')
    registry = read_registry(docs)
    registry['runs'][name] = registry['runs'].get(name) or entry_record(folder)
    if reference:
        registry['reference'] = name
    shared = {REGISTRY: json.dumps(registry, ensure_ascii=False, indent=1, sort_keys=True) + '\n',
              'index.html': entry(registry)}
    found = scan({**{f'runs/{name}/{path}': data for path, data in files.items()}, **shared},
                 terms=[*private_labels(run), *terms], allow=allow, names=names)
    refuse(found, 'the public files hold private data:\n' + '\n'.join(
        f'  {row["file"]} line {row["line"]}: {row["kind"]}: {row["text"]}' for row in found))
    if apply:
        if not exists:
            temporary = docs / 'runs' / f'.new-{name}'
            shutil.rmtree(temporary, ignore_errors=True)
            try:
                for path, data in files.items():
                    (temporary / path).parent.mkdir(parents=True, exist_ok=True)
                    (temporary / path).write_bytes(data)
                temporary.rename(destination)
            finally:
                shutil.rmtree(temporary, ignore_errors=True)
        docs.mkdir(parents=True, exist_ok=True)
        for path, text in shared.items():
            (docs / f'.new-{path}').write_text(text, encoding='utf-8')
            (docs / f'.new-{path}').replace(docs / path)
    return dict(run=name, destination=str(destination), files={path: len(data) for path, data in sorted(files.items())},
                reference=registry['reference'], state='written' if apply else 'preview')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -m harness.benchmark.render.export', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('run', type=Path, help='folder of a saved run')
    parser.add_argument('--apply', action='store_true', help='write the files; without it the step only checks and lists')
    parser.add_argument('--reference', action='store_true', help='show this run on the entry page')
    parser.add_argument('--docs', type=Path, default=DOCS, help='folder of the public pages (default docs/benchmarks)')
    parser.add_argument('--private-term', action='append', default=[], metavar='TEXT', help='one more text to refuse')
    parser.add_argument('--allow', action='append', default=[], metavar='TEXT',
                        help='a finding that a person reviewed and accepts, for example a common word')
    args = parser.parse_args(argv)
    try:
        need((args.run / RUN_FILES['run']).is_file(), f'no run.json in {args.run}')
        result = export(args.run, args.docs, args.apply, args.reference, args.private_term, args.allow)
    except (ValueError, OSError, KeyError) as error:
        record_stop(error)
        print(f'benchmark export refused: {error}', file=sys.stderr)
        return 2
    for path, size in result['files'].items():
        print(f'  {path} ({size} bytes)')
    print(f'{result["state"]}: {len(result["files"])} files of {result["run"]}; reference run: {result["reference"] or "none"}')
    if not args.apply:
        print('No file changed. Add --apply after a review of this list.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

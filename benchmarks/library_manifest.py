"""Show how a subject library is listed, checked, resolved, packed, approved and shared, with invented libraries in disposable
projects.

    uv run --offline --no-sync python -B benchmarks/library_manifest.py [--source DIRECTORY]

Each call goes through `scripts/package.py` or `scripts/eng_sk.py` in a fresh process. `--source` selects another source
tree for a comparison. Exit code 0 means that every case gives the expected result.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
HALF = 'import json, sys\nprint(json.dumps({"shim": json.load(open(sys.argv[1]))["gap"]["value"] / 2}))\n'
CONTRACT = dict(
    operation='shim-thickness', role='mechanical-engineer', entry='half.py', dependencies=[], term='shim',
    source='Invented note 4', owner='author', conditions={}, checks=['shim'],
    cases=[dict(input={'gap': {'value': 4, 'unit': 'mm'}}, expected={'shim': 2.0})],
    definition=dict(goal='Give the shim thickness for a measured gap', effects=[],
                    inputs=[dict(name='gap', type='number', unit='mm')], outputs=[dict(name='shim', type='number', unit='mm')]))
PLATE = dict(CONTRACT, operation='plate-thickness', definition=dict(CONTRACT['definition'], interface=dict(revision=2, supports=[1, 2])))
LIBRARIES = (
    dict(format_version=1, id='joints', version='1', subjects=['mechanical engineering'],
         members=[dict(id='shim', kind='procedure', path='shim.json'), dict(id='terms', kind='terminology', path='terms.md')],
         rights=dict(license='MIT')),
    dict(format_version=1, id='imports', subjects=['software engineering'], members=[dict(id='retry', kind='rule', path='retry.md')]),
    dict(format_version=1, id='pipes', version='1', subjects=['pipe systems'], members=[dict(id='retry', kind='rule', path='retry.md')],
         requires=[dict(library='flanges', versions=['1'])]),
    dict(format_version=1, id='flanges', version='1', subjects=['pipe systems'], requires=[dict(library='plates', versions=['3'])],
         members=[dict(id='terms', kind='terminology', path='terms.md')], interfaces=[dict(id='plates/shim', revisions=[1])]),
    dict(format_version=1, id='plates', version='3', subjects=['pipe systems'], requires=[],
         members=[dict(id='shim', kind='procedure', path='plate.json')]),
    dict(format_version=1, id='cables', subjects=['electrical engineering'], members=[dict(id='drop', kind='example', path='drop.md')]))
FILES = {'half.py': HALF, 'shim.json': json.dumps(CONTRACT), 'plate.json': json.dumps(PLATE),
         'terms.md': 'Shim: a thin plate that fills a gap.\n',
         'retry.md': 'Repeat an import three times.\n', 'drop.md': 'A cable with 2 mA has a drop of 10 mV.\n'}


class Project:
    def __init__(self, place, source):
        self.source, self.folder = source, place / 'project'
        (self.folder / 'engineering-libraries').mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(place), XDG_STATE_HOME=str(place / 'state'), XDG_CONFIG_HOME=str(place / 'config'))
        for name in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME'):
            self.env.pop(name, None)
        for name, text in FILES.items():
            (self.folder / name).write_text(text)
        for row in LIBRARIES:
            (self.folder / f"engineering-libraries/{row['id']}.json").write_text(json.dumps(row))

    def call(self, script, *args, data=None):
        done = subprocess.run([sys.executable, '-B', str(self.source / 'scripts' / script), *map(str, args)], cwd=self.folder,
                              env=self.env, input=json.dumps(data), capture_output=True, text=True)
        try:
            return json.loads(done.stdout)
        except ValueError:
            return dict(refused=(done.stderr.strip().splitlines() or ['no reply'])[-1])

    def library(self, *args):
        return self.call('package.py', 'library', *args)


def states(reply):
    return {row['id']: row['state'] for row in reply.get('members', [])} or reply.get('refused')


def resolved(reply):
    """Return the result, the chosen libraries and each problem."""
    if 'flags' not in reply:
        return reply.get('refused')
    return [reply['flags']['result'], [row['id'] for row in reply['libraries']],
            [f"{row['library']}: {row['kind']}" for row in reply['problems']]]


def cases(project, place):
    """Yield (case, observed value, correct)."""
    for row in LIBRARIES:
        project.library('complete', f"engineering-libraries/{row['id']}.json", '--write')
    reply = project.library('catalogue', '--subject', 'mechanical')
    names = [row['id'] for row in reply.get('libraries', []) if row['origin'] == 'project']
    yield 'libraries of the subject mechanical', names or reply.get('refused'), names == ['joints']
    reply = project.library('show', 'imports')
    yield 'absent statements of a library', reply.get('absent', reply.get('refused')), {'version', 'rights', 'sources'} <= set(reply.get('absent', []))
    reply = project.library('build', 'joints', place / 'joints.zip')
    held = []
    if (place / 'joints.zip').exists():
        with ZipFile(place / 'joints.zip') as archive:
            held = sorted(archive.namelist())
    yield 'files of the archive of one library', held or reply.get('refused'), held == ['engineering-library.json', 'half.py', 'shim.json', 'terms.md']
    reply = project.library('check', place / 'joints.zip')
    yield 'check of the archive', reply.get('status', reply.get('refused')), reply.get('status') == 'COMPLETE'
    found = resolved(project.library('resolve', 'pipes'))
    yield 'required libraries over two levels', found, found == ['PASS', ['plates', 'flanges', 'pipes'], []]
    (project.folder / 'plate.json').write_text(json.dumps(dict(PLATE, definition=dict(
        PLATE['definition'], interface=dict(revision=2, supports=[2])))))
    project.library('complete', 'engineering-libraries/plates.json', '--write')
    found = resolved(project.library('resolve', 'pipes'))
    yield 'a changed interface with the same version', found, found == ['FAIL', ['flanges', 'pipes'], ['plates: not_met']]
    (project.folder / 'engineering-libraries/plates.json').unlink()
    found = resolved(project.library('resolve', 'pipes'))
    yield 'an absent required library', found, found == ['FAIL', ['flanges', 'pipes'], ['plates: absent']]
    (project.folder / 'terms.md').write_text('Shim: another text.\n')
    found = states(project.library('check', 'joints'))
    yield 'one changed file', found, found == dict(shim='complete', terms='changed')
    reply = project.library('build', 'joints', place / 'changed.zip')
    yield 'archive of a changed library', reply.get('refused', 'written'), 'terms.md: the file differs' in reply.get('refused', '')
    (project.folder / 'retry.md').write_text('See /Users/sample/notes.md\n')
    project.library('complete', 'engineering-libraries/imports.json', '--write')
    reply = project.library('build', 'imports', place / 'private.zip')
    yield 'archive with a private path', reply.get('refused', 'written'), 'retry.md line 1' in reply.get('refused', '')
    request = dict(request_id='r1', conditions={}, input=dict(gap=dict(value=8, unit='mm')))
    first = project.call('eng_sk.py', 'execute', 'shim-thickness', data=request).get('status')
    revision = project.call('eng_sk.py', 'stage', data=CONTRACT).get('revision')
    project.call('eng_sk.py', 'activate', 'shim-thickness', revision, '--reviewer', 'reviewer')
    last = project.call('eng_sk.py', 'execute', 'shim-thickness', data=dict(request, request_id='r2')).get('status')
    yield 'procedure before and after its approval', [first, last], first != 'VERIFIED' and last == 'VERIFIED'
    yield from shared(project, Project(place / 'second', project.source), place)


def shared(giver, taker, place):
    """Yield the cases of an exchange between two projects. The second one has an own library, file and procedure."""
    reply = giver.library('build', 'joints', place / 'shim.zip', '--member', 'shim')
    held = sorted(ZipFile(place / 'shim.zip').namelist()) if (place / 'shim.zip').exists() else []
    yield 'archive of one selected member', held or reply.get('refused'), (
        held == ['engineering-library.json', 'half.py', 'shim.json'] and reply['omitted'] == ['terms'])
    own = dict(CONTRACT, cases=[dict(CONTRACT['cases'][0], expected={'shim': 1.0})])
    (taker.folder / 'half.py').write_text(HALF.replace('/ 2', '/ 4'))
    (taker.folder / 'shim.json').write_text(json.dumps(own))
    taker.library('complete', 'engineering-libraries/joints.json', '--write')
    first = taker.call('eng_sk.py', 'stage', data=own).get('revision')
    taker.call('eng_sk.py', 'activate', 'shim-thickness', first, '--reviewer', 'reviewer')
    before = {path: path.read_bytes() for path in (place / 'second').rglob('*') if path.is_file()}
    reply = taker.library('import', place / 'shim.zip')
    kept = all(path.read_bytes() == raw for path, raw in before.items())
    found = [reply.get('state', reply.get('refused')), states(taker.library('check', 'joints')), kept]
    yield 'import beside an own library with the same ID', found, found == ['imported', dict(shim='complete', terms='complete'), True]

    def thickness(number):
        request = dict(request_id=f's{number}', conditions={}, input=dict(gap=dict(value=8, unit='mm')))
        return (taker.call('eng_sk.py', 'execute', 'shim-thickness', data=request).get('result') or {}).get('shim')

    staged = taker.library('stage', reply.get('manifest', 'joints'), 'shim')
    second, results = staged.get('revision'), [thickness(1)]
    for new, old in ((second, first), (first, second)):
        if new and old:
            taker.call('eng_sk.py', 'activate', 'shim-thickness', new, '--previous', old, '--reviewer', 'reviewer')
        results.append(thickness(len(results) + 1))
    yield 'shared procedure before and after its activation', results[:2], results[:2] == [2.0, 4.0]
    yield 'earlier procedure after the return', results[2], second is not None and results[2] == 2.0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', type=Path, default=ROOT)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='library-manifest-') as folder:
        rows, place = [], Path(folder).resolve()
        for name, observed, correct in cases(Project(place, args.source.resolve()), place):
            rows.append(correct)
            print(f"{'correct' if correct else 'WRONG  '}  {name}: {json.dumps(observed)}", flush=True)
    print(f'{sum(rows)} of {len(rows)} cases correct')
    return 0 if all(rows) else 1


if __name__ == '__main__':
    raise SystemExit(main())

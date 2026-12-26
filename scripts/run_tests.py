"""Run each test module in its own process and report each failure and each skip with its reason.

The exit code is 0 when each module ran, no test failed and each skip has a reason of PLATFORM_SKIPS. Another skip means
that a check did not run: the exit code is 1, and the report names the test and the reason. --fail-on-skip counts each skip.
With the exit code 1, one line NOT PASSED: MODULE follows the counts for each module with a problem or a counted skip.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINDING = '.engineering-skills/binding.json'
# A test of a system function that this computer cannot have. An absent tool or an absent file is no platform reason.
PLATFORM_SKIPS = (
    'logbook cleanup needs Linux file leases (F_SETLEASE)',
    'the macOS sandbox runs on macOS only',
    'no procedure sandbox on this computer',
    'no procedure sandbox on this host',
)


def modules(paths, root=ROOT):
    """The test modules of the given files and folders, or of the repository."""
    found = []
    for path in paths or [root / 'tests', *sorted((root / 'installers').glob('*/tests'))]:
        path = Path(path).resolve()
        if path.is_dir():
            found.extend(sorted(path.rglob('test_*.py')))
        elif path.is_file():
            found.append(path)
        else:
            raise ValueError(f'no test file or folder: {path}')
    return list(dict.fromkeys(found))


def run_module(path, report):
    """Child process: run one module and write its counts, problems and skips to report."""
    top = path.parent
    while (top / '__init__.py').is_file() and top.name.isidentifier():
        top = top.parent  # A module of a package can import its neighbours with a relative name.
    sys.path[0] = str(ROOT)  # As in python -m unittest from the repository root, not the folder of this script.
    sys.path.insert(0, str(path.parent))
    if top == path.parent != ROOT / 'tests' and (ROOT / 'tests' / path.name).is_file():
        # The module gets its own name, so it can import the module of tests/ with the same file name.
        spec = importlib.util.spec_from_file_location(f'{path.parent.name}_{path.stem}', path)
        module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    else:
        suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name, top_level_dir=str(top))
    result = unittest.TextTestRunner(stream=sys.stderr, verbosity=2).run(suite)
    problems = [dict(kind=kind, test=str(test), text=text) for kind, rows in
                (('FAIL', result.failures), ('ERROR', result.errors)) for test, text in rows]
    problems += [dict(kind='UNEXPECTED SUCCESS', test=str(test), text='') for test in result.unexpectedSuccesses]
    report.write_text(json.dumps(dict(ran=result.testsRun, problems=problems, skips=[
        dict(test=str(test), reason=reason) for test, reason in result.skipped])))


def temporary_folder():
    """A resolved folder outside each bound project. A test project below a bound project gives other results."""
    for name in (tempfile.gettempdir(), '/tmp', str(Path.home())):
        folder = Path(name).resolve()
        if os.access(folder, os.W_OK) and not any((parent / BINDING).exists() for parent in (folder, *folder.parents)):
            return folder
    raise ValueError('each temporary folder lies inside a bound project; TMPDIR names no other folder')


def own_cache(folder):
    """A cache folder with links to the entries of the user cache, without the folder of the shared model process.

    A server that starts with the cache of the user can end that process. The models and the indexes stay usable."""
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache').absolute()
    package = folder / 'engineering-skills'
    package.mkdir(parents=True)
    for source, target in ((base, folder), (base / package.name, package)):
        for entry in source.iterdir() if source.is_dir() else ():
            if entry not in (base / package.name, base / package.name / 'worker'):
                (target / entry.name).symlink_to(entry)
    return folder


def execute(path, work, timeout):
    """Run one module in a new process with its own state and settings."""
    started = time.monotonic()
    folder = Path(tempfile.mkdtemp(dir=work))
    report = folder / 'report.json'
    environment = {name: value for name, value in os.environ.items()
                   if name not in ('ENGINEERING_SKILLS_BINDING', 'ENGINEERING_SKILLS_RUNTIME')}
    for name in ('TMPDIR', 'XDG_STATE_HOME', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME'):
        environment[name] = str(folder / name.lower())
        Path(environment[name]).mkdir()
    environment['XDG_CACHE_HOME'] = str(own_cache(folder / 'xdg_cache_home'))
    problem = None
    with (folder / 'output.txt').open('w+', encoding='utf-8', errors='replace') as output:
        try:
            code = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--module', str(path),
                                   '--report', str(report)], cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                                  stdout=output, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            problem = dict(kind='STOPPED', test=str(path), text=f'The module did not end in {timeout:g} seconds.')
        output.seek(0)
        text = output.read()
    if report.is_file():
        row = json.loads(report.read_text())
    else:
        row = dict(ran=None, skips=[], problems=[problem or dict(
            kind='ERROR', test=str(path), text=f'The process ended with code {code} before its report.\n{text}')])
    return dict(row, module=path, seconds=time.monotonic() - started)


def database():
    """The database of the engineering knowledge tests, with a sentence for the report."""
    sys.path.insert(0, str(ROOT / 'tests'))
    try:
        import old_schema
    except ImportError as error:
        return None, f'The database of the engineering knowledge tests is unknown: {error}.'
    path = old_schema.OLD_SCHEMA_DB
    if path is None:
        return None, f'No database for the engineering knowledge tests: {old_schema.SKIP_REASON}.'
    source = 'KB_TEST_DB' if os.environ.get('KB_TEST_DB') else 'the default without KB_TEST_DB'
    return path, f'Database of the engineering knowledge tests: {path} ({source}).'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('paths', nargs='*', type=Path,
                        help='test files or folders; default: tests/ and each installers/*/tests/')
    parser.add_argument('--fail-on-skip', action='store_true', help='count each skipped test as a problem')
    parser.add_argument('--timeout', type=float, metavar='SECONDS',
                        help='stop a module after this time and name it; default: no limit')
    parser.add_argument('--jobs', type=int, default=1, help='number of modules that run at one time (default: 1)')
    parser.add_argument('--module', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--report', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.module:
        run_module(args.module, args.report)
        return 0
    try:
        selected = modules(args.paths)
        source, sentence = database()
        base = temporary_folder()
    except (OSError, ValueError) as error:
        parser.exit(2, f'tests: {error}\n')
    print(sentence, flush=True)
    before = sha256(source) if source else None
    results = []
    with tempfile.TemporaryDirectory(prefix='engineering-tests-', dir=base, ignore_cleanup_errors=True) as work, \
            ThreadPoolExecutor(max(1, args.jobs)) as pool:
        for row in pool.map(lambda path: execute(path, work, args.timeout), selected):
            results.append(row)
            ran = 'unknown' if row['ran'] is None else row['ran']
            print(f"{row['module']}: {ran} tests, {len(row['problems'])} problems, {len(row['skips'])} skips, "
                  f"{row['seconds']:.0f} s", flush=True)
    problems = [problem for row in results for problem in row['problems']]
    if source and sha256(source) != before:
        problems.append(dict(kind='ERROR', test=str(source), text='The database changed during the tests.'))
    if not sum(row['ran'] or 0 for row in results):
        problems.append(dict(kind='ERROR', test='all modules', text='No test ran.'))
    for problem in problems:
        print(f"\n{problem['kind']}: {problem['test']}\n{problem['text']}")
    skips = [skip for row in results for skip in row['skips']]
    counted = [skip for skip in skips if args.fail_on_skip or skip['reason'] not in PLATFORM_SKIPS]
    for skip in skips:
        print(f"SKIPPED{' (platform)' if skip['reason'] in PLATFORM_SKIPS else ''}: {skip['test']}: {skip['reason']}")
    unknown = [row for row in results if row['ran'] is None]
    print(f"\n{len(results)} modules, {sum(row['ran'] or 0 for row in results)} tests, {len(problems)} problems, "
          f"{len(skips)} skips, {len(unknown)} modules without a count of tests.")
    if counted:
        print(f'{len(counted)} skipped tests are checks that did not run. The exit code is 1.')
    failed = [str(row['module']) for row in results if row['problems'] or any(skip in counted for skip in row['skips'])]
    own = [problem for row in results for problem in row['problems']]
    for name in failed + [problem['test'] for problem in problems if problem not in own]:
        print(f'NOT PASSED: {name}')
    return 1 if problems or counted else 0


if __name__ == '__main__':
    raise SystemExit(main())

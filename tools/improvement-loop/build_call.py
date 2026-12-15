"""Run kb/build.py one time for one knowledge base of targets.json and print one JSON line of the build state.

Usage: uv run python -B TOOLS/build_call.py TARGETS KB_NAME LOG_PREFIX [--rerun STEP] [--state-only]
The command takes --db, --source-list and --out from the kbs entry, --max-ocr-agents 8, and --cq-file and
--cq-expect when tests/KB_NAME/ holds exactly one *competency_queries.sql and one *competency_expect.json.
The build has no user: it runs with --language-check log, and each source without a language gets a result that is
not sure (kb/build.py unsure_language_results).
It writes LOG_PREFIX.out and LOG_PREFIX.err. --state-only runs no build and prints the state."""
import sys

from common import ROOT, build_state, emit, run_logged, targets

sys.path.insert(0, str(ROOT / 'kb'))
import build  # noqa: E402

path, name, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
rest = sys.argv[4:]
data, kbs = targets(path)
kb = kbs[name]
code = None
if '--state-only' not in rest:
    args = [sys.executable, '-B', 'kb/build.py', '--db', kb['db'], '--source-list', kb['kb'] + '/sources.jsonl',
            '--out', kb['build_out'], '--max-ocr-agents', '8', '--language-check', 'log']
    build.unsure_language_results(ROOT / kb['build_out'], ROOT / kb['kb'] / 'sources.jsonl')
    tests = ROOT / 'tests' / name
    queries = sorted(tests.glob('*competency_queries.sql'))
    expect = sorted(tests.glob('*competency_expect.json'))
    if len(queries) == 1:
        args += ['--cq-file', str(queries[0].relative_to(ROOT))]
    if len(queries) == 1 and len(expect) == 1:
        args += ['--cq-expect', str(expect[0].relative_to(ROOT))]
    if '--rerun' in rest:
        args += ['--rerun', rest[rest.index('--rerun') + 1]]
    code = run_logged(args, prefix + '.out', prefix + '.err')
emit(dict(build_state(kb['build_out']), exit_code=-2 if code is None else code, wait='build', complete=False))

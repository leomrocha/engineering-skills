"""Command eng_sk benchmark. Progress goes to standard error. Standard output holds the result only."""
import argparse
import json
from pathlib import Path
import sys

from ..checks import check_warning, collected_warnings, record_stop
from ..state import project_root
from . import model, suite as suites
from .model import RUN_FILES, need

COMPLETE, FAILED, USAGE, INCOMPLETE, INTERRUPTED = 0, 1, 2, 3, 130
EPILOG = """exit codes:
  0    the work is complete and each criterion holds
  1    a criterion failed: a wrong result, a crash, a timeout, a regression or a failed verification
  2    wrong usage or unusable input
  3    required coverage is incomplete; --resume continues the run
  130  the user stopped the work; --resume continues the run

profiles:
  quick     one repetition, no warm-up run: checks the installation and supports no claim about performance (default)
  standard  5 repetitions, 1 warm-up run
  full      10 repetitions, 1 warm-up run, with scale, stress and local model cases
A suite can declare other values; --repetitions and --warmups win. --list shows the values.

--suite, --case, --seed, --repetitions, --warmups, --concurrency, --retries and the budgets apply to a new run.
--resume accepts --extension, --concurrency has the value of the run, and the budget options apply again.
--case takes CASE or SUITE:CASE. A case outside the profile is an error: name the profile that holds it.
RUN is a folder path, a folder name below the output folder, or a run identifier.
"""


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError('expected a whole number above 0')
    return value


def natural(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError('expected 0 or a whole number above 0')
    return value


def amount(text):
    value = float(text)
    if not 0 < value < float('inf'):
        raise argparse.ArgumentTypeError('expected a number above 0')
    return value


def parser():
    result = argparse.ArgumentParser(prog='eng_sk benchmark', description='Run, compare and verify the benchmark.',
                                     epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    action = result.add_mutually_exclusive_group()
    action.add_argument('--list', action='store_true', help='show suites, cases, sizes and prerequisites; start nothing')
    action.add_argument('--compare', nargs=2, metavar=('RUN_A', 'RUN_B'), help='compare two saved runs; A is the baseline')
    action.add_argument('--resume', metavar='RUN', help='check the inputs and continue unfinished work')
    action.add_argument('--render', metavar='RUN', help='write the pages of a saved run again')
    action.add_argument('--table', nargs='?', const='', metavar='RUN',
                        help='show the result table of a saved run; without RUN, of the latest run')
    action.add_argument('--verify', metavar='RUN', help='check a saved run against its raw observations')
    action.add_argument('--levels', action='store_true', help='compare a model alone, with the skills and with the tested '
                        'feature; makes model calls; see --levels --help')
    result.add_argument('--profile', choices=model.PROFILES)
    result.add_argument('--suite', action='append', default=[], metavar='NAME', help='run this suite; repeat for several')
    result.add_argument('--case', action='append', default=[], metavar='ID', help='run this case; repeat for several')
    result.add_argument('--seed', type=int, help='seed of order, samples and synthetic data (default 1)')
    result.add_argument('--repetitions', type=positive)
    result.add_argument('--warmups', type=natural, help='untimed runs before each measured run')
    result.add_argument('--concurrency', type=positive, help='attempts at the same time (default 1); above 1 the times '
                        'carry the mark disturbed')
    result.add_argument('--retries', type=natural, help='more attempts after a failed one (default 0)')
    result.add_argument('--budget-seconds', type=amount, help='stop after this time; the run stays resumable')
    result.add_argument('--budget-memory-mb', type=amount, help='stop an attempt whose process tree holds more memory')
    result.add_argument('--output', type=Path, metavar='DIR', help='folder of the runs (default _local/benchmarks)')
    result.add_argument('--extension', action='append', default=[], type=Path, metavar='DIR',
                        help='folder of private suite modules; their cases get the cohort private')
    result.add_argument('--role', choices=('project', 'outside', 'independent'),
                        help='role of the operator in the record (default: not stated)')
    result.add_argument('--kb-stats', choices=('fast', 'exact', 'none'), help='statistics of the knowledge bases after '
                        'the timed work (default none for the profile quick, else fast)')
    result.add_argument('--json', action='store_true', help='print one JSON object')
    return result


def say(text):
    print(text, file=sys.stderr, flush=True)


def find_run(value, out):
    """Folder of a run: a path, a folder name or a run identifier."""
    for path in (Path(value), out / value):
        if (path / RUN_FILES['run']).is_file():
            return path.resolve()
    found = [path.parent for path in out.glob(f'*-{value}/{RUN_FILES["run"]}')]
    need(len(found) == 1, f'{value} names no run in {out}')
    return found[0].resolve()


def select(loaded, names, problems):
    """Return the named suites, or all, and the problem of each name without a suite."""
    unknown = sorted(set(names) - set(loaded))
    check_warning(not unknown, f'unknown suites {unknown}; the suites are {sorted(loaded)}')
    return ({name: loaded[name] for name in sorted(loaded) if not names or name in names},
            {name: problems.get(name, 'no suite has this name') for name in unknown})


def listing(loaded, problems):
    """Suites with their cases in every profile. This function starts no work."""
    from .runner import PROFILE_DEFAULTS

    rows, problems = [], dict(problems)
    for item in loaded.values():
        cases = {}
        with collected_warnings() as faults:
            for profile in model.PROFILES:
                for case in suites.cases_of(item, profile):
                    cases.setdefault(case.id, (case, []))[1].append(profile)
        if faults:
            problems[item.id] = '; '.join(dict.fromkeys(faults))
        rows.append(dict(
            suite=item.id, title=item.title, question=item.question, version=item.version, private=item.private,
            parallel_safe=item.parallel_safe,
            repetitions={name: (item.repetitions or {}).get(name, values['repetitions'])
                         for name, values in PROFILE_DEFAULTS.items()},
            warmups={name: (item.warmups or {}).get(name, values['warmups']) for name, values in PROFILE_DEFAULTS.items()},
            comparisons=[row.to_json() for row in item.comparisons],
            cases=[dict(case=case.id, title=case.title, purpose=case.purpose, profiles=profiles, kind=case.kind,
                        cohort=case.cohort, domain=case.domain, size=case.size, resources=case.resources,
                        timeout_s=case.timeout_s, known_bias=case.known_bias,
                        variants=[dict(variant=variant.id, title=variant.title,
                                       missing_prerequisites=item.prerequisites(case, variant),
                                       excluded=item.excluded(case, variant)) for variant in item.variants_of(case)])
                   for case, profiles in cases.values()]))
    return dict(suites=rows, problems=problems)


def list_text(value):
    lines = []
    for item in value['suites']:
        lines += [f'{item["suite"]} (version {item["version"]}): {item["title"]}', f'  Question: {item["question"]}',
                  '  Repetitions: ' + ', '.join(f'{name} {count}' for name, count in item['repetitions'].items())]
        for case in item['cases']:
            size = ', '.join(f'{name} {amount_}' for name, amount_ in {**case['size'], **case['resources']}.items())
            lines.append(f'  {case["case"]} [{", ".join(case["profiles"])}] {case["kind"]}, {case["cohort"]}: {case["title"]}'
                         + (f' ({size})' if size else ''))
            for variant in case['variants']:
                gaps = '; '.join(variant['missing_prerequisites']) or variant['excluded']
                lines.append(f'    {variant["variant"]}: ' + (f'not available: {gaps}' if gaps else 'ready'))
    lines += [f'Problem {name}: {reason}' for name, reason in value['problems'].items()]
    return '\n'.join(lines)


def baselines_of(suite):
    """Variants that are only ever a baseline."""
    return {row['baseline'] for row in suite['comparisons']} - {row['candidate'] for row in suite['comparisons']}


def criteria(folder):
    """Failed attempts of the variants under test. A variant that is only ever a baseline sets no exit code."""
    from .runner import read_lines

    run = json.loads((folder / RUN_FILES['run']).read_text(encoding='utf-8'))
    baselines = {name: baselines_of(item) for name, item in run['suites'].items()}
    attempts, plan = read_lines(folder / RUN_FILES['attempts']), json.loads((folder / RUN_FILES['plan']).read_text())
    last = {}
    for row in attempts:
        key = row['suite'], row['case_id'], row['variant'], row['repetition']
        if key not in last or row['attempt'] > last[key]['attempt']:
            last[key] = row
    required = {(row['suite'], row['case_id'], row['variant'], row['repetition']) for row in plan if row['required']}
    failed = [row['id'] for row in last.values() if row['status'] in ('failed', 'error', 'timeout')
              and row['variant'] not in baselines[row['suite']]]
    gaps = [row['id'] for key, row in last.items() if row['status'] == 'incomplete'
            or row['status'] == 'unsupported' and key in required]
    return run, failed, gaps


def table(folder):
    """One row for each suite: the correct answers of the product and of the baseline, and the time of all attempts."""
    from datetime import datetime
    from .runner import read_lines

    run = json.loads((folder / RUN_FILES['run']).read_text(encoding='utf-8'))
    rows = {}
    for row in read_lines(folder / RUN_FILES['attempts']):
        item = rows.setdefault(row['suite'], dict(suite=row['suite'], tested=[0, 0], baseline=[0, 0], seconds=0.0))
        side = item['baseline' if row['variant'] in baselines_of(run['suites'][row['suite']]) else 'tested']
        side[0] += row['outcome'] == 'correct'
        side[1] += 1
        if row.get('started_utc') and row.get('ended_utc'):
            start, end = (datetime.fromisoformat(row[key].replace('Z', '+00:00')) for key in ('started_utc', 'ended_utc'))
            item['seconds'] += (end - start).total_seconds()
    return sorted(rows.values(), key=lambda item: item['suite'])


def table_text(rows):
    def share(pair):
        return f'{pair[0]} of {pair[1]} ({100 * pair[0] // pair[1]} %)' if pair[1] else '-'

    total = {side: [sum(row[side][n] for row in rows) for n in (0, 1)] for side in ('tested', 'baseline')}
    lines = [('Suite', 'Tested: correct', 'Baseline: correct', 'Time')]
    lines += [(row['suite'], share(row['tested']), share(row['baseline']), f'{row["seconds"]:.0f} s')
              for row in [*rows, dict(total, suite='Total', seconds=sum(row['seconds'] for row in rows))]]
    widths = [max(len(line[n]) for line in lines) for n in range(4)]
    text = ['| ' + ' | '.join(cell.ljust(width) for cell, width in zip(line, widths)) + ' |' for line in lines]
    return '\n'.join([text[0], '|' + '|'.join('-' * (width + 2) for width in widths) + '|', *text[1:]])


def show_table(args, out):
    if args.table:
        folder = find_run(args.table, out)
    else:
        found = sorted(path.parent for path in out.glob(f'*/{RUN_FILES["run"]}'))
        need(found, f'{out} holds no run')
        folder = found[-1]
    rows = table(folder)
    print(json.dumps(dict(run=folder.name, suites=rows)) if args.json else f'Run {folder.name}\n{table_text(rows)}')
    return COMPLETE


def conclude(folder, faults, as_json):
    """Print the result of a run and return its exit code."""
    from . import text_pages

    run, failed, gaps = criteria(folder)
    code = INTERRUPTED if run['state'] == 'interrupted' else INCOMPLETE if gaps or run['problems'] or faults or \
        run['state'] != 'complete' else FAILED if failed else COMPLETE
    metrics = json.loads((folder / RUN_FILES['metrics']).read_text(encoding='utf-8'))
    result = dict(run_id=run['run_id'], run=folder.name, path=str(folder), state=run['state'], exit_code=code,
                  profile=run['options']['profile'], coverage=run['coverage'], failed_attempts=failed,
                  incomplete_attempts=gaps, problems=run['problems'], page_problems=faults,
                  kb_statistics=run['kb_statistics'], report=str(folder / 'README.md'),
                  comparisons=[row for row in metrics['comparisons'] if row['level'] == 'suite'],
                  reproduce=reproduce_line(run))
    if as_json:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return code
    print(f'Run {result["run"]}: {run["state"]}, profile {result["profile"]}, exit code {code}')
    if result['profile'] == 'quick':
        print('The profile quick checks the installation. Its values support no claim about performance.')
    print(table_text(table(folder)))
    for row in result['comparisons']:
        if row['status'] == 'matched' and row['claim'] == 'supported' and row['metric'] != 'outcome.success':
            print(f'  {row["suite"]} {row["comparison"]}, {row["metric"]}: {text_pages.show(row["baseline"])} -> '
                  f'{text_pages.show(row["candidate"])} {row["unit"]}, {text_pages.relative(row)}, claim {row["claim"]}'
                  + (f' ({row["claim_reason"]})' if row['claim_reason'] else ''))
    for title, rows in (('Problem', run['problems']), ('Page problem', faults)):
        for name, reason in rows.items():
            print(f'  {title} {name}: {reason}')
    if failed:
        print(f'  {len(failed)} attempts of the variants under test failed; see failures.md')
    if gaps:
        print(f'  {len(gaps)} required attempts are incomplete; continue with: eng_sk benchmark --resume {folder.name}')
    print(f'Report: {result["report"]}\nData: {folder / RUN_FILES["metrics"]}\nReproduce: {result["reproduce"]}')
    return code


def reproduce_line(run):
    from .runner import reproduce

    return reproduce(run['options'])


def execute(runner, folder, as_json):
    from .runner import render

    runner.execute()
    pages, faults = render(folder)
    return conclude(folder, faults, as_json)


def start(args, out):
    from .runner import Runner, locked, new_folder
    from .system import revision

    loaded, problems = suites.discover(args.extension)
    chosen, unknown = select(loaded, args.suite, problems)
    options = dict(
        profile=args.profile or 'quick', suites=args.suite, cases=args.case, seed=1 if args.seed is None else args.seed,
        repetitions=args.repetitions, warmups=args.warmups, concurrency=args.concurrency or 1, retries=args.retries or 0,
        budget_seconds=args.budget_seconds,
        budget_memory_bytes=args.budget_memory_mb and int(args.budget_memory_mb * 1024 * 1024),
        role=args.role or 'not stated', kb_stats=args.kb_stats or ('none' if (args.profile or 'quick') == 'quick' else 'fast'), run_id='')
    # A named suite or case limits the scope; the faults of other modules then stay out of the result.
    problems = unknown if args.suite else problems
    probe = Runner(out, options, chosen, problems)
    need(probe.plan(), 'the selection holds no case')
    folder, options['run_id'] = new_folder(out, revision()['label'])
    runner = Runner(folder, options, chosen, problems, progress=say, statistics_of_kb=kb_function(options))
    with locked(folder):
        return begin(runner, chosen, options, args.json)


def begin(runner, chosen, options, as_json):
    runner.create()
    say(f'benchmark {runner.folder.name}: {len(runner.rows)} attempts of {len(runner.cases)} cases in {len(chosen)} suites, '
        f'profile {options["profile"]}, seed {options["seed"]}')
    for item in chosen.values():
        gaps = {gap for (name, _), case in runner.cases.items() if name == item.id for variant in item.variants_of(case)
                for gap in item.prerequisites(case, variant)}
        for gap in sorted(gaps):
            say(f'{item.id}: not available: {gap}')
    from .calibration import calibrate

    if options['profile'] != 'quick':
        say('calibration of the instruments')
    calibrate(runner)
    return execute(runner, runner.folder, as_json)


def kb_function(options):
    from .kb import collect

    return None if options['kb_stats'] == 'none' else lambda folder: collect(folder, options['kb_stats'])


def resume(args, out):
    from .runner import Runner, locked

    folder = find_run(args.resume, out)
    options = json.loads((folder / RUN_FILES['run']).read_text(encoding='utf-8'))['options']
    options.update(budget_seconds=args.budget_seconds, budget_memory_bytes=args.budget_memory_mb
                   and int(args.budget_memory_mb * 1024 * 1024))
    loaded, problems = suites.discover(args.extension)
    chosen, unknown = select(loaded, options['suites'], problems)
    runner = Runner(folder, options, chosen, unknown if options['suites'] else problems, progress=say,
                    statistics_of_kb=kb_function(options))
    with locked(folder):
        runner.reopen()
        return execute(runner, folder, args.json)


def compare(args, out):
    from . import text_pages
    from .compare import compare_runs

    value = compare_runs(*(find_run(name, out) for name in args.compare))
    code = INCOMPLETE if not value['compared_cases'] else FAILED if value['regressions'] else COMPLETE
    if args.json:
        print(json.dumps(dict(value, exit_code=code), ensure_ascii=False, allow_nan=False))
        return code
    left, right = value['baseline'], value['candidate']
    print(f'A (baseline): {left["name"]}, version {left["revision"]["package_version"]}\n'
          f'B (candidate): {right["name"]}, version {right["revision"]["package_version"]}\n'
          f'{value["compared_cases"]} cases compared, {len(value["excluded"])} refused')
    for reason in value['machine_differences']:
        print(f'  Times, memory and storage values are not comparable: {reason}')
    for row in value['excluded']:
        print(f'  Refused {row["suite"]}:{row["case_id"]} {row.get("variant", "")}: {row["reason"]}')
    for row in value['outcomes']:
        if row['effect'] != 'equal':
            print(f'  {row["effect"].upper()} {row["suite"]}:{row["case_id"]} {row["variant"]}: '
                  f'{text_pages.share(row["baseline_success"])} -> {text_pages.share(row["candidate_success"])} successful')
    for row in value['metrics']:
        name = f'{row["suite"]} {row["variant"]} {row["metric"]} ({row["operation"]})'
        if row['status'] == 'refused':
            print(f'  Refused {name}: {row["reason"]}')
        else:
            bounds = f', interval {row["interval"][0]:.3g} to {row["interval"][1]:.3g}' if row['interval'] else \
                f', no interval: {row["interval_reason"]}'
            print(f'  {name}: {text_pages.show(row["baseline"])} -> {text_pages.show(row["candidate"])} {row["unit"]}, '
                  f'{text_pages.relative(row)}, {row["effect"]}{bounds}')
    return code


def render_run(args, out):
    from .runner import locked, render

    folder = find_run(args.render, out)
    with locked(folder):
        pages, faults = render(folder)
    if args.json:
        print(json.dumps(dict(run=folder.name, path=str(folder), pages=pages, problems=faults)))
    else:
        print(f'{len(pages)} pages in {folder}')
        for name, reason in faults.items():
            print(f'  Page problem {name}: {reason}')
    return FAILED if faults else COMPLETE


def verify_run(args, out):
    from .verify import verify

    value = verify(find_run(args.verify, out))
    if args.json:
        print(json.dumps(value, ensure_ascii=False))
    else:
        print(f'{value["run"]}: {value["status"]}')
        for row in value['checks']:
            print(f'  {row["check"]}: {"passed" if row["passed"] else "failed"}, {row["examined"]} examined')
            for problem in row['problems']:
                print(f'    {problem}')
    return COMPLETE if value['status'] == 'VERIFIED' else FAILED


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if '--levels' in argv:
        from .levels import main as levels

        return levels([value for value in argv if value != '--levels'])
    options = parser()
    args = options.parse_args(argv)
    run_only = ('suite', 'case', 'seed', 'repetitions', 'warmups', 'concurrency', 'retries', 'role', 'kb_stats', 'profile')
    saved = next((name for name in ('compare', 'resume', 'render', 'table', 'verify')
                  if getattr(args, name) is not None), None)
    wrong = [name for name in run_only if saved and getattr(args, name) not in (None, [])]
    if saved and saved != 'resume':
        wrong += [name for name in ('budget_seconds', 'budget_memory_mb', 'extension') if getattr(args, name)]
    if wrong:
        options.error(f'--{saved} uses the settings of the saved run; remove ' +
                      ', '.join('--' + name.replace('_', '-') for name in wrong))
    try:
        out = (args.output or project_root() / '_local/benchmarks').expanduser().resolve()
        if args.list:
            loaded, problems = suites.discover(args.extension)
            chosen, unknown = select(loaded, args.suite, problems)
            value = listing(chosen, {**problems, **unknown})
            print(json.dumps(value, ensure_ascii=False) if args.json else list_text(value))
            return COMPLETE if not value['problems'] else INCOMPLETE
        return {None: start, 'resume': resume, 'compare': compare, 'render': render_run, 'table': show_table,
                'verify': verify_run}[saved](args, out)
    except (ValueError, OSError, KeyError, TypeError) as error:
        record_stop(error)
        print(f'eng_sk benchmark: {error}', file=sys.stderr)
        return USAGE
    except KeyboardInterrupt:
        return INTERRUPTED

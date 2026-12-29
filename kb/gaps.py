"""One ordered list of what a knowledge base lacks. The command reads and changes nothing.

Usage: gaps.py [TARGETS] [--kb NAME] [--limit N]
Usage: gaps.py --project DIR [--kb ALIAS] [--limit N]
TARGETS is the targets.json of the improvement loop (default tools/improvement-loop/targets.json). With --project, the
command takes the knowledge bases of the project DIR from its catalogue (kb/improve.py --root DIR targets shows them, and
the names that it leaves out with the reason). Result: JSON with one
entry per knowledge base and a list of gap groups, in the order of KINDS and then by count. Each group holds kind,
count, items (identifiers, at most 5) and closed_by (the type of change that can close the gap). A group holds no
source text. A source of gaps that the command cannot read is a group of the kind unreadable, never an empty result.

Kinds:
  unreadable          a source of gaps that the command could not read, with the reason
  failing_question    competency questions that fail in the last measure of the loop. measure_older_than_database
                      states that the database file changed after the measure: measure again before a change
  value_conflict      claims that disagree on a property with one value, from the last reasoning run
  stale_reasoning     the assertions, the rules, the evaluation or the date differ from those of the last run, or no run
                      exists. The items name the facts, the rules and the withdrawals with a write time after the run.
  invalid_date        assertions with a start or an end that is no calendar date, so the text decides nothing
  ungrounded_proof    derived facts whose stored proof does not end in asserted facts, for example a fact that is its own
                      premise
  faulty_rule         rules that the reasoner leaves out
  failing_test        test modules with a failure in the last measure
  open_finding        findings of the loop with the status not fixed or reopened, by check
  source_gap          source locations without a resolution (src_review_gap)
  vocabulary_gap      records without a definition or another vocabulary part, by record table
"""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

from collection_store import lock_wait, name_unread
import project_catalog
import reasoning

ROOT = Path(__file__).resolve().parents[1]
KINDS = {
    'unreadable': 'a repair of the named source of gaps',
    'failing_question': 'a source, a record, a rule or a corrected query',
    'value_conflict': 'a decision of the owner between the claims, or a further source',
    'stale_reasoning': 'a run of ontology.py reason',
    'invalid_date': 'the date of the source as YYYY-MM-DD',
    'ungrounded_proof': 'a run of ontology.py reason',
    'faulty_rule': 'a corrected rule',
    'failing_test': 'a change of code or of the test',
    'open_finding': 'a content change of the loop',
    'source_gap': 'a review of the source location',
    'vocabulary_gap': 'a definition from a source',
}


def last_measure(loop):
    """The folder of the newest measure of the loop folder: measure-after of the last iteration, else measure."""
    iterations = [path for path in Path(loop).glob('iteration-*') if path.name.rsplit('-', 1)[-1].isdigit()]
    for folder in sorted(iterations, key=lambda path: int(path.name.rsplit('-', 1)[-1]), reverse=True):
        for step in ('measure-after', 'measure'):
            if (folder / step / 'measures.json').is_file():
                return folder / step
    return None


def failures(folder):
    """The identifiers of the failing questions and the names of the failing tests of one measure folder."""
    questions, tests = set(), []
    for name in ('source.cq', 'derived.cq'):
        path = Path(folder) / 'defects' / f'{name}.json'
        if path.is_file():
            questions |= {row[0] for row in json.loads(path.read_text(encoding='utf-8'))['lists'].get('not_passed', [])}
    measured = json.loads((Path(folder) / 'measures.json').read_text(encoding='utf-8')).get('tests')
    if isinstance(measured, dict):
        tests = [name for _, name in measured.get('failed', [])]
    return sorted(questions), tests


def _loop_gaps(loop, db, add):
    folder = last_measure(loop)
    if folder is not None:
        questions, tests = failures(folder)
        older = db.is_file() and (folder / 'measures.json').stat().st_mtime < db.stat().st_mtime
        add('failing_question', len(questions), questions, measure=f'{folder.parent.name}/{folder.name}',
            measure_older_than_database=older)
        modules = Counter('.'.join(name.split('.')[:-2]) or name for name in tests)
        for module, count in modules.items():
            add('failing_test', count, [module])
    path = Path(loop) / 'findings.jsonl'
    if path.is_file():
        checks = {}
        for line in path.read_text(encoding='utf-8').splitlines():
            row = json.loads(line) if line.strip() else {}
            if row.get('status') in ('not fixed', 'open', 'reopened') and not row['check'].endswith('.cq.not_passed'):
                checks.setdefault(row['check'], []).append(row['item'])
        for check, items in checks.items():
            add('open_finding', len(items), items, check=check)


def _conflicts(db, add):
    rows = reasoning.stored_value_conflicts(db)
    add('value_conflict', len(rows), [row['violation_fact_id'] for row in rows])


def _proofs(db, add):
    rows = reasoning.ungrounded(db)
    add('ungrounded_proof', len(rows), rows)


def _reasoning(db, add, as_of):
    """as_of: the date of the knowledge base (key as_of of checks.json), or None."""
    change = reasoning.changed_since_run(db)
    run_date = change['as_of']
    if change['state'] == 'no run':
        add('stale_reasoning', 1, ['no reasoning run'])
        run_date = as_of
    elif change['state'] == 'stale' or as_of and as_of != run_date:
        items = [*change['facts'], *('{} {}'.format(*rule) for rule in change['rules']), *change['withdrawals']]
        reasons = list(change['reasons'])
        if as_of and as_of != run_date:
            reasons.append(f"the run has {f'the date {run_date}' if run_date else 'no date'}, and the knowledge base the date {as_of}")
        add('stale_reasoning', max(1, len(items)), items or reasons, reason='; '.join(reasons))
    rules = reasoning.active_rules(db, as_of or run_date, ('owl2rl', 'kb'))
    excluded = reasoning.runnable_rules(db, rules)[1]
    add('faulty_rule', len(excluded), sorted(excluded))
    invalid = db.execute("""SELECT fact_id FROM kb_fact WHERE origin='asserted' AND (date(valid_from) IS NOT valid_from
                            OR date(valid_until) IS NOT valid_until) ORDER BY 1""").fetchall()
    add('invalid_date', len(invalid), [row[0] for row in invalid])


def _tables(db, add):
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if 'src_review_gap' in tables:
        for source, count in db.execute('SELECT source_id,count(*) FROM src_review_gap WHERE resolution IS NULL '
                                        'GROUP BY source_id ORDER BY 2 DESC,1'):
            add('source_gap', count, [source])
    if 'kb_vocabulary_gap' in tables:
        for table, count in db.execute('SELECT record_table,count(*) FROM kb_vocabulary_gap GROUP BY record_table'):
            items = [row[0] for row in db.execute(
                'SELECT record_id FROM kb_vocabulary_gap WHERE record_table=? ORDER BY record_id', (table,))]
            add('vocabulary_gap', count, items, record_table=table)


def gaps(root, entry, limit=None):
    """The gap groups of one entry of the key kbs of targets.json: dict(kb, groups, not_listed). limit None gives every group."""
    root, groups = Path(root), []
    path = root / entry['db']

    def add(kind, count, items, **fields):
        if count:
            groups.append(dict(kind=kind, count=count, items=list(items), **fields, closed_by=KINDS[kind]))

    def attempt(name, function, *arguments):
        try:
            function(*arguments)
        except (sqlite3.Error, OSError, ValueError, KeyError) as error:
            add('unreadable', 1, [name], reason=f'{type(error).__name__}: {error}'[:300])

    attempt('improvement loop', _loop_gaps, root / entry['loop_dir'], path, add)
    if path.is_file():
        checks = root / entry['kb'] / 'checks.json'
        def inspect_db():
            with closing(sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True, timeout=lock_wait())) as db:
                attempt('value conflicts', _conflicts, db, add)
                attempt('gap tables', _tables, db, add)
                attempt('proofs', _proofs, db, add)
                def inspect_rules():
                    settings = json.loads(checks.read_text(encoding='utf-8')) if checks.is_file() else {}
                    if not isinstance(settings, dict):
                        raise ValueError('checks must be an object')
                    attempt('reasoning', _reasoning, db, add, settings.get('as_of'))
                attempt('checks', inspect_rules)
        attempt('database', inspect_db)
    else:
        add('unreadable', 1, ['database'], reason=f"no file {entry['db']}")
    order = list(KINDS)
    groups.sort(key=lambda row: (order.index(row['kind']), -row['count'], str(row['items'])))
    return dict(kb=entry['name'], groups=groups[:limit], not_listed=len(groups) - len(groups[:limit]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('targets', nargs='?', metavar='TARGETS', help='targets file; default tools/improvement-loop/targets.json')
    parser.add_argument('--project', type=Path, metavar='DIR', help='project whose catalogue gives the knowledge bases')
    parser.add_argument('--kb', help='name of one knowledge base of the targets file or of the project')
    parser.add_argument('--limit', type=int, help='count of groups per knowledge base; default: every group')
    a = parser.parse_args(argv)
    root, left_out = ROOT, []
    if a.project is not None:
        if a.targets is not None:
            parser.error('--project takes no TARGETS: the catalogue of the project gives them')
        try:
            root = a.project.resolve(strict=True)
            found = project_catalog.project_targets(root)
        except (OSError, ValueError) as error:
            parser.error(f'--project {a.project}: {error}')
        entries, left_out, place = found['kbs'], found['left_out'], f'the project {a.project}'
    else:
        place = a.targets or ROOT / 'tools/improvement-loop/targets.json'
        entries = json.loads(Path(place).read_text(encoding='utf-8'))['kbs']
    if a.kb:
        entries = [entry for entry in entries if entry['name'] == a.kb]
        if not entries:
            reason = next((f": {row['reason']}" for row in left_out if row['name'] == a.kb), '')
            parser.error(f'no knowledge base {a.kb} in {place}{reason}')
    for entry in entries:
        name_unread(root / entry['db'])
    json.dump([gaps(root, entry, a.limit) for entry in entries], sys.stdout, ensure_ascii=False, indent=1)
    print()


if __name__ == '__main__':
    main()

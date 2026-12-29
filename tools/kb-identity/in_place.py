"""Validate and apply a pinned identity-only plan to the four existing KB files."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kb"))

from graph_gate import CANONICAL
from preflight import hash_file, json_bytes
from committed_merge import UNIFIED_CANONICAL, bindings, canonical_targets, direct_path, inspect_file, run_comparisons
from collection_store import require_writer
from resource_store import BASE_TABLES, TABLES
from mcp_catalog import launch_paths

DIGEST = re.compile(r'[a-f0-9]{64}')
NAME = re.compile(r'[a-zA-Z_][a-zA-Z_0-9]*')
GATES = {'typed-graph', 'active-and-historical-results', 'citation-and-source-status',
         'alias-and-index', 'dynamic-rule-references', 'all-retained-dispositions'}


def name(value):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError('invalid SQLite identifier')
    return '"' + value + '"'


def row_bytes(row):
    return json_bytes([{'blob': value.hex()} if isinstance(value, bytes) else value for value in row])


def row_sha(row):
    return hashlib.sha256(row_bytes(row)).hexdigest()


def schema(db, alias):
    # Exclude virtual table shadows from row edits, while retaining all schema
    # definitions and all tables in the final verification.
    tables = {}
    ordinary = {row[1] for row in db.execute(f'PRAGMA {name(alias)}.table_list') if row[2] == 'table'}
    for table in sorted(ordinary - {'sqlite_schema', 'sqlite_sequence'}):
        info = db.execute(f'PRAGMA {name(alias)}.table_xinfo({name(table)})').fetchall()
        pk = tuple(row[1] for row in sorted(info, key=lambda item: item[5]) if row[5])
        links = defaultdict(list)
        for row in db.execute(f'PRAGMA {name(alias)}.foreign_key_list({name(table)})'):
            links[row[0]].append(row)
        tables[table] = (tuple(row[1] for row in info if row[6] == 0), pk, [
            tuple(sorted(rows, key=lambda row: row[1])) for rows in links.values()])
    return tables


def state(db, alias):
    db_schema = db.execute(f'SELECT type,name,tbl_name,sql FROM {name(alias)}.sqlite_schema ORDER BY 1,2').fetchall()
    tables = [row[1] for row in db_schema if row[0] == 'table']
    counts = {}
    for table in sorted(tables):
        # SQLite exposes the physical contents of FTS shadow tables here.
        # Include them to detect collateral writes or unexpected index deltas.
        columns = db.execute(f'PRAGMA {name(alias)}.table_xinfo({name(table)})').fetchall()
        field_count = sum(row[6] == 0 for row in columns)
        query = f'SELECT * FROM {name(alias)}.{name(table)} ORDER BY ' + ','.join(
            str(i) for i in range(1, field_count + 1))
        h = hashlib.sha256()
        count = 0
        for row in db.execute(query):
            count += 1
            h.update(row_bytes(row) + b'\n')
        counts[table] = {'rows': count, 'sha256': h.hexdigest()}
    return {'schema_sha256': row_sha(db_schema), 'tables': counts}


def target_sha(plan):
    return hashlib.sha256(json_bytes({key: value for key, value in plan.items()
                                     if key != 'approved_parity_receipts'})).hexdigest()


def verify_receipts(plan, directory):
    digest = target_sha(plan)
    for gate, expected in sorted(plan['approved_parity_receipts'].items()):
        path = directory / (gate + '.json')
        if path.is_symlink():
            raise ValueError('approval receipt must be a direct file')
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError('approval receipt does not match the pinned digest')
        receipt = json.loads(raw)
        if (receipt.get('gate'), receipt.get('target_sha256'), receipt.get('status')) != (gate, digest, 'pass'):
            raise ValueError('approval receipt does not cover this exact target')


def validate_shape(plan):
    if (plan.get('version') not in (1, 2) or plan.get('kind') != 'identity-only'
            or plan.get('unresolved_required_semantics') != []
            or set(plan.get('approved_parity_receipts', {})) != GATES
            or any(not DIGEST.fullmatch(value) for value in plan['approved_parity_receipts'].values())
            or set(plan.get('databases', {})) not in (set(CANONICAL),set(UNIFIED_CANONICAL))):
        raise ValueError('plan has unresolved semantics or incomplete approval receipts')
    targets = CANONICAL if 'engineering-resources' in plan['databases'] else UNIFIED_CANONICAL
    for alias, spec in plan['databases'].items():
        if spec['path'] != targets[alias] or not DIGEST.fullmatch(spec['sha256']):
            raise ValueError('wrong canonical path or missing file pin')
        if spec['before']['schema_sha256'] != spec['after']['schema_sha256']:
            raise ValueError('identity-only plan cannot change schema')
        if set(spec['before']['tables']) != set(spec['after']['tables']):
            raise ValueError('identity-only plan cannot add or remove tables')
        if any(initial['rows'] != spec['after']['tables'][table]['rows']
               for table, initial in spec['before']['tables'].items()):
            raise ValueError('identity-only plan cannot add or remove rows')


def selected(db, alias, table, pk, key):
    query = ' AND '.join(f'{name(col)} IS ?' for col in pk)
    return db.execute(f'SELECT * FROM {name(alias)}.{name(table)} WHERE {query}', key).fetchall()


def edits_for(db, alias, spec):
    tables = schema(db, alias)
    seen, destinations = set(), set()
    edits = []
    direct_maps = defaultdict(dict)
    for edit in spec['edits']:
        table = edit['table']
        if table not in tables:
            raise ValueError('edit names an unsupported table')
        cols, pk, links = tables[table]
        old = tuple(edit['old_key'])
        if not pk or len(old) != len(pk) or None in old or (table, old) in seen:
            raise ValueError('duplicate, missing or malformed old key')
        seen.add((table, old))
        rows = selected(db, alias, table, pk, old)
        if len(rows) != 1 or row_sha(rows[0]) != edit['old_row_sha256']:
            raise ValueError('old row hash differs')
        values = dict(zip(cols, rows[0], strict=True))
        changes = edit['set']
        # Date, revision, ordinal, language, prefix and value changes need
        # their own semantic transition. An identifier-shaped key does not
        # remove the requirement for the exact target and parity receipts.
        allowed = {field for field in set(pk) | {link[3] for group in links for link in group}
                   if field.endswith('_id')}
        if (not changes or not changes.keys() <= allowed
                or any(not isinstance(value, str) or not value or value == values[field]
                       for field, value in changes.items())):
            raise ValueError('edit changes a non-key, repeats a value or lacks a text destination')
        proposed = values | changes
        new = tuple(proposed[field] for field in pk)
        if (table, new) in destinations or (new != old and selected(db, alias, table, pk, new)):
            raise ValueError('destination key already exists or is repeated')
        destinations.add((table, new))
        if new != old:
            direct_maps[table][old] = new
        edits.append((table, pk, old, new, values, changes, links))
    for table, pk, old, new, values, changes, links in edits:
        # A change to a declared reference must follow its exact rekeyed
        # parent. Refuse alternate parents, even when they exist.
        for fields in links:
            source_cols = tuple(row[3] for row in fields)
            if not changes.keys() & set(source_cols):
                continue
            parent = fields[0][2]
            if parent not in tables:
                raise ValueError('parent schema missing for rewritten edge')
            target_cols = tuple(row[4] for row in fields)
            if target_cols != (None,) * len(fields) and target_cols != tables[parent][1]:
                raise ValueError('rewritten edge does not use the declared parent primary key')
            previous = tuple(values[col] for col in source_cols)
            new_edge = tuple(changes.get(col, values[col]) for col in source_cols)
            if direct_maps[parent].get(previous) != new_edge:
                raise ValueError('edge retargets a different parent or omits its rekey')
    edits_by_key = {(table, old): changes for table, _, old, _, _, changes, _ in edits}
    for table, (_, pk, links) in tables.items():
        for fields in links:
            parent = fields[0][2]
            targets = direct_maps.get(parent, {})
            if not targets:
                continue
            target_cols = tuple(row[4] for row in fields)
            if target_cols != (None,) * len(fields) and target_cols != tables[parent][1]:
                raise ValueError('rekeyed parent has a reference to a non-primary key')
            source_cols = tuple(row[3] for row in fields)
            pick = ','.join(name(col) for col in (*pk, *source_cols))
            for row in db.execute(f'SELECT {pick} FROM {name(alias)}.{name(table)}'):
                previous = row[len(pk):]
                new = targets.get(previous)
                if new is None:
                    continue
                edit = edits_by_key.get((table, row[:len(pk)]), {})
                if tuple(edit.get(col, original) for col, original in zip(source_cols, previous)) != new:
                    raise ValueError('identity plan omits an incoming declared reference')
    return edits


def integrity(db, alias):
    if db.execute(f'PRAGMA {name(alias)}.foreign_key_check').fetchone():
        raise ValueError('foreign key violation')
    if db.execute(f'PRAGMA {name(alias)}.integrity_check').fetchall() != [('ok',)]:
        raise ValueError('integrity check failed')


def apply_edits(db, edits, expected):
    """Apply edits inside the runner's existing transaction and verify the result."""
    db.execute('PRAGMA defer_foreign_keys=ON')
    for alias, rows in edits.items():
        for table, pk, old, _, _, changes, _ in rows:
            fields = sorted(changes)
            assign = ','.join(f'{name(col)}=?' for col in fields)
            where = ' AND '.join(f'{name(col)} IS ?' for col in pk)
            updated = db.execute(f'UPDATE {name(alias)}.{name(table)} SET {assign} WHERE {where}',
                                 (*[changes[col] for col in fields], *old))
            if updated.rowcount != 1:
                raise ValueError('preflight row changed during apply')
    for alias, wanted in expected.items():
        integrity(db, alias)
        if state(db, alias) != wanted:
            raise ValueError('target row or index state differs from approved scope')


ALIASES = {'engineering': 'main', 'engineering-resources': 'resources',
           'ontology-engineering': 'ontology', 'controlled-language': 'language'}


def _pinned_comparison(root, plan):
    job = plan['comparison']
    report = run_comparisons(root, job['manifest'])
    if hashlib.sha256(json_bytes(report)).hexdigest() != job['sha256']:
        raise ValueError('comparison receipt differs from the reviewed target')
    if (report['blocked'] or any(task['evidence_holds'] or task['counts'].get('unresolved')
                                 for task in report['jobs'])):
        raise ValueError('required input records or evidence remain unresolved')
    return report


def verify_replay_inputs(root, manifest):
    """Require the same reviewed input bytes before reporting a zero-write replay."""
    for entry in manifest['inputs']:
        observed = inspect_file(direct_path(root, entry['locator']))
        if observed.view.digest != entry['sha256']:
            raise ValueError('replay input differs from the reviewed committed SQLite file')
    for review in manifest.get('citations', ()):
        sources = [review['candidate'], review['target']]
        sources.extend(review.get('selected_proof', {}).get('leaves', {}).values())
        for source in sources:
            if (hash_file(direct_path(root, source['raw_source'])) != source['raw_sha256']
                    or hash_file(direct_path(root, source['output'])) != source['passage']['text_sha256']):
                raise ValueError('replay source artifacts differ from the reviewed bytes')


def run(root, plan, receipt_dir, *, apply=False):
    validate_shape(plan)
    verify_receipts(plan, receipt_dir)
    aliases = {label:sql for label,sql in ALIASES.items() if label in plan['databases']}
    catalog = bindings(root) if plan['version'] == 2 else None
    if catalog is not None and plan.get('bindings') != catalog:
        raise ValueError('canonical destination binding differs from the approved plan')
    paths = {alias: direct_path(root, pin['path']) for alias, pin in plan['databases'].items()}
    files = {alias: inspect_file(path) for alias, path in paths.items()}
    identities = [f.fingerprint[:2] for f in files.values()]
    if len(set(identities)) != len(paths):
        raise ValueError('canonical paths share an underlying file')
    if apply and len({dev for dev, _ in identities}) != 1:
        raise ValueError('apply requires one filesystem for the attached transaction')
    initial = all(files[owner].view.digest == pin['sha256'] for owner, pin in plan['databases'].items())
    if not initial and plan['version'] == 1:
        raise ValueError('canonical DB digest differs from pinned inventory')
    planned_edits = any(pin['edits'] for pin in plan['databases'].values())
    write = apply and initial and planned_edits
    mode = 'rw' if write else 'ro'
    if write:
        for path in paths.values():
            require_writer(path)
    uri = paths['engineering'].as_uri() + f'?mode={mode}'
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        for owner, alias in aliases.items():
            if alias != 'main':
                db.execute(f'ATTACH DATABASE ? AS {name(alias)}', (paths[owner].as_uri() + f'?mode={mode}',))
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        if not db.execute('PRAGMA foreign_keys').fetchone()[0]:
            raise ValueError('foreign key enforcement unavailable')
        if write:
            for alias in aliases.values():
                db.execute(f'PRAGMA {name(alias)}.synchronous=FULL')
        else:
            db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        try:
            for path in paths.values() if write else ():
                require_writer(path)        # again under the lock
            edits, expected = {}, {}
            if catalog is not None and bindings(root) != catalog:
                raise ValueError('canonical binding changed before execution')
            if initial and catalog is not None:
                report = _pinned_comparison(root, plan)
                compared = {job['comparison']['database']: job['comparison']['destination_digest'] for job in report['jobs']}
                edited = {owner for owner, pin in plan['databases'].items() if pin['edits']}
                if (not compared or edited - compared.keys()
                        or any(files[owner].view.digest != digest for owner, digest in compared.items())):
                    raise ValueError('comparison did not use the pinned destination bytes')
            elif not initial:
                verify_replay_inputs(root, plan['comparison']['manifest'])
            for owner, alias in aliases.items():
                pin = plan['databases'][owner]
                db.execute(f'SELECT name FROM {name(alias)}.sqlite_schema LIMIT 1').fetchone()
                files[owner].revalidate(paths[owner])
                if write and db.execute(f'PRAGMA {name(alias)}.journal_mode').fetchone()[0] != 'delete':
                    raise ValueError('apply requires rollback journaling in DELETE mode')
                integrity(db, alias)
                expected[alias] = pin['after']
                known = pin['before'] if initial else pin['after']
                if state(db, alias) != known:
                    raise ValueError('canonical schema or full row-state pin differs')
                if not initial:
                    edits[alias] = ()
                    continue
                if 'snapshot_export_seal' in pin['before']['tables'] and (
                        any(edit['table'] in set(BASE_TABLES + TABLES) for edit in pin['edits'])):
                    raise ValueError('identity-only plan cannot rewrite sealed resource data')
                edits[alias] = edits_for(db, alias, pin)
            receipt = {'rows_rekeyed_or_relinked': {alias: len(rows) for alias, rows in edits.items()},
                       'mode': ('applied' if write else 'already-applied' if apply or not initial else 'read-only-preconditions')}
            if not write or not any(edits.values()):
                if not initial:
                    for owner, snapshot in files.items():
                        snapshot.revalidate(paths[owner])
                elif apply and any(plan['databases'][owner]['before'] != plan['databases'][owner]['after']
                                   for owner in aliases):
                    raise ValueError('approved target differs but plan contains no edits')
                db.execute('ROLLBACK')
                return receipt
            apply_edits(db, edits, expected)
            if catalog is not None and bindings(root) != catalog:
                raise ValueError('canonical binding changed before commit')
            db.execute('COMMIT')
            return receipt
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise


def checked_checkout(root, revision, *, apply=False, targets=None):
    if root is None:
        raise ValueError('official data checkout is unavailable in the project binding')
    root = root.resolve(strict=True)
    if not (revision or apply):
        return root

    def git(*args):
        answer = subprocess.run(['git', '-C', str(root), *args], check=False, capture_output=True, text=True)
        if answer.returncode:
            raise ValueError('official data checkout does not provide the requested Git evidence')
        return answer.stdout.rstrip()

    if not revision or not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('apply requires a full expected official Git revision')
    if Path(git('rev-parse', '--show-toplevel')).resolve() != root or git('rev-parse', 'HEAD') != revision:
        raise ValueError('official data checkout revision differs')
    if apply:
        git('ls-files', '--error-unmatch', '--', *(targets or canonical_targets(root).values()))
    return root


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, help='direct execution data checkout')
    parser.add_argument('--expected-head', help='full Git revision of the official data checkout')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--plan', type=Path)
    source.add_argument('--compare', type=Path)
    parser.add_argument('--plan-sha256')
    parser.add_argument('--previous-comparison', type=Path)
    parser.add_argument('--previous-comparison-sha256', help='approved prior receipt digest for reuse')
    parser.add_argument('--receipt-dir', type=Path)
    parser.add_argument('--apply', action='store_true', help='commit a separately approved final plan')
    args = parser.parse_args()
    try:
        _, configured = launch_paths(None, args.checkout)
        root = checked_checkout(configured, args.expected_head, apply=args.apply)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.compare:
        if args.plan_sha256 or args.receipt_dir or args.apply:
            parser.error('--compare accepts only read-only comparison options')
        prior = args.previous_comparison.read_bytes() if args.previous_comparison else None
        if args.previous_comparison_sha256 and (prior is None
                or hashlib.sha256(prior).hexdigest() != args.previous_comparison_sha256):
            parser.error('previous comparison receipt differs from its approved digest')
        previous = json.loads(prior) if prior is not None else None
        print(json_bytes(run_comparisons(root, json.loads(args.compare.read_bytes()), previous=previous,
                                        previous_verified=bool(args.previous_comparison_sha256))).decode())
        return
    if (not args.plan_sha256 or not args.receipt_dir or args.previous_comparison
            or args.previous_comparison_sha256):
        parser.error('--plan requires --plan-sha256 and --receipt-dir')
    raw = args.plan.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.plan_sha256:
        raise ValueError('approval pin does not match the exact plan digest')
    plan = json.loads(raw)
    print(json_bytes(run(root, plan, args.receipt_dir, apply=args.apply)).decode())


if __name__ == '__main__':
    main()

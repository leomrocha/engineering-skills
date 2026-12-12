"""Validate and apply a pinned identity-only plan to the four existing KB files."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

from graph_gate import CANONICAL
from preflight import hash_file, json_bytes
from remap_review import verified_db
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kb"))
from resource_store import BASE_TABLES, TABLES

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
    if (plan.get('version') != 1 or plan.get('kind') != 'identity-only'
            or plan.get('unresolved_required_semantics') != []
            or set(plan.get('approved_parity_receipts', {})) != GATES
            or any(not DIGEST.fullmatch(value) for value in plan['approved_parity_receipts'].values())
            or set(plan.get('databases', {})) != set(CANONICAL)):
        raise ValueError('plan has unresolved semantics or incomplete approval receipts')
    for alias, spec in plan['databases'].items():
        if spec['path'] != CANONICAL[alias] or not DIGEST.fullmatch(spec['sha256']):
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


def run(root, plan, receipt_dir, *, apply=False):
    validate_shape(plan)
    verify_receipts(plan, receipt_dir)
    paths = {alias: verified_db(root, pin) for alias, pin in plan['databases'].items()}
    identities = [path.stat() for path in paths.values()]
    if len({(item.st_dev, item.st_ino) for item in identities}) != len(paths):
        raise ValueError('canonical paths share an underlying file')
    if apply and len({item.st_dev for item in identities}) != 1:
        raise ValueError('apply requires one filesystem for the attached transaction')
    aliases = {'engineering': 'main', 'engineering-resources': 'resources',
               'ontology-engineering': 'ontology', 'controlled-language': 'language'}
    mode = 'rw' if apply else 'ro'
    uri = paths['engineering'].as_uri() + f'?mode={mode}'
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        for owner, alias in aliases.items():
            if alias != 'main':
                db.execute(f'ATTACH DATABASE ? AS {name(alias)}', (paths[owner].as_uri() + f'?mode={mode}',))
        db.execute('PRAGMA temp_store=MEMORY')
        db.execute('PRAGMA foreign_keys=ON')
        if not db.execute('PRAGMA foreign_keys').fetchone()[0]:
            raise ValueError('foreign key enforcement unavailable')
        if apply:
            for alias in aliases.values():
                db.execute(f'PRAGMA {name(alias)}.synchronous=FULL')
        else:
            db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
        try:
            edits = {}
            for owner, alias in aliases.items():
                pin = plan['databases'][owner]
                if hash_file(paths[owner]) != pin['sha256']:
                    raise ValueError('canonical file changed while obtaining locks')
                if apply and db.execute(f'PRAGMA {name(alias)}.journal_mode').fetchone()[0] != 'delete':
                    raise ValueError('apply requires rollback journaling in DELETE mode')
                integrity(db, alias)
                if state(db, alias) != pin['before']:
                    raise ValueError('canonical schema or full row-state pin differs')
                if owner == 'engineering-resources' and (
                        'snapshot_export_seal' in pin['before']['tables']
                        and any(edit['table'] in set(BASE_TABLES + TABLES) for edit in pin['edits'])):
                    raise ValueError('identity-only plan cannot rewrite sealed resource data')
                edits[alias] = edits_for(db, alias, pin)
            receipt = {'rows_rekeyed_or_relinked': {alias: len(rows) for alias, rows in edits.items()},
                       'mode': 'applied' if apply else 'read-only-preconditions'}
            if not apply:
                db.execute('ROLLBACK')
                return receipt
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
            for owner, alias in aliases.items():
                integrity(db, alias)
                if state(db, alias) != plan['databases'][owner]['after']:
                    raise ValueError('target row or index state differs from approved scope')
            db.execute('COMMIT')
            return receipt
        except BaseException:
            if db.in_transaction:
                db.execute('ROLLBACK')
            raise


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--plan-sha256', required=True)
    parser.add_argument('--receipt-dir', type=Path, required=True)
    parser.add_argument('--apply', action='store_true', help='commit a separately approved final plan')
    args = parser.parse_args()
    raw = args.plan.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.plan_sha256:
        raise ValueError('approval pin does not match the exact plan digest')
    plan = json.loads(raw)
    print(json_bytes(run(args.checkout.resolve(strict=True), plan, args.receipt_dir, apply=args.apply)).decode())


if __name__ == '__main__':
    main()

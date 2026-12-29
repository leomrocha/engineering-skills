"""Verify and import the Engineering ontology into the tracked resource database."""
from argparse import ArgumentParser
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'kb'))

from committed_merge import direct_path, inspect_file, quote
from in_place import checked_checkout, integrity, row_sha, schema, state
from mcp_catalog import launch_paths
from merge_interface import committed_evidence, pending_evidence
from preflight import json_bytes
from collection_store import require_writer
from resource_store import BASE_TABLES, MERGE_RECEIPT, ONTOLOGY_TABLES, distribution_digest, verify_common
from row_write import TIME_COLUMNS


SOURCE = 'kb/engineering/ontology.sqlite3'
TARGET = 'kb/engineering/engineering.sqlite3'
CHECKPOINT_TABLE = 'kb_merge_receipt'
RECEIPT_VERSION = 'engineering-consolidation-1'
STATEMENT_INDEX = 'statement_fts'
SOURCE_ALIAS = 'incoming'


def objects(db, alias):
    return db.execute(f'SELECT type,name,tbl_name,sql FROM {alias}.sqlite_schema '
                      'WHERE sql IS NOT NULL ORDER BY rowid').fetchall()


def typed_schema(db, alias, table):
    fields = db.execute(f'PRAGMA {alias}.table_xinfo({quote(table)})').fetchall()
    links = db.execute(f'PRAGMA {alias}.foreign_key_list({quote(table)})').fetchall()
    return fields, links


def columns_sql(fields):
    return ','.join(map(quote, fields))


def joined_key(pk, left='candidate', right='existing'):
    return ' AND '.join(f'{left}.{quote(col)} IS {right}.{quote(col)}' for col in pk)


def preserved_content(db):
    return dict(state(db, 'main')['tables'])


def capture_mapping(db):
    from ingestion import EXTRACTION_TABLES

    source, dest = schema(db, SOURCE_ALIAS), schema(db, 'main')
    allowed = set(BASE_TABLES + ONTOLOGY_TABLES + EXTRACTION_TABLES)
    if source.keys() - allowed or not set(BASE_TABLES) <= source.keys() & dest.keys():
        raise ValueError('unexpected source schema or incomplete common tables')
    plans = {}
    for table, (fields, pk, _) in source.items():
        if not pk:
            raise ValueError(f'missing typed key in {table}')
        stem = f'{SOURCE_ALIAS}.{quote(table)}'
        size, = db.execute(f'SELECT count(*) FROM {stem}').fetchone()
        if table not in dest:
            plans[table] = dict(columns=fields, key=pk, layout='add ontology table', source=size, new=size, exact=0)
            continue
        if typed_schema(db, SOURCE_ALIAS, table) != typed_schema(db, 'main', table):
            raise ValueError(f'shared table changes its column or foreign-key contract: {table}')
        table_sql = quote(table)
        join = f'FROM {stem} candidate JOIN main.{table_sql} existing ON {joined_key(pk)}'
        columns = [col for col in fields if col not in TIME_COLUMNS]
        equal = ' AND '.join(f'typeof(candidate.{quote(col)})=typeof(existing.{quote(col)}) '
                             f'AND candidate.{quote(col)} IS existing.{quote(col)}' for col in columns)
        matches, = db.execute('SELECT count(*) ' + join).fetchone()
        conflicting = db.execute('SELECT ' + ','.join(f'candidate.{quote(col)}' for col in pk)
                                 + join + ' WHERE NOT (' + equal + ') LIMIT 1').fetchone()
        if conflicting:
            raise ValueError(f'same typed key requires source resolution: {table} {tuple(conflicting)!r}')
        plans[table] = dict(columns=fields, key=pk, layout='shared table', source=size,
                            new=size-matches, exact=matches)
    return plans


def ontology_objects(db, mapping):
    source_objects, dest_objects = objects(db, SOURCE_ALIAS), objects(db, 'main')
    destination = {name: sql for _,name,_,sql in dest_objects}
    names = set(destination)
    shared_views = {name:sql for kind,name,_,sql in source_objects if kind=='view' and name in names}
    rx = re.compile(r'\b(FROM|JOIN)\s+(\w+)', re.IGNORECASE)
    conflicts = {name for name,sql in shared_views.items() if sql != destination[name]}
    # Identical SQL can call a view that now has different semantics. Both
    # schemas must keep their own interpretation of each dependent view.
    while True:
        dependent = {name for name,sql in shared_views.items() if name not in conflicts
                     and any(operand in conflicts for _,operand in rx.findall(sql))}
        if not dependent:
            break
        conflicts.update(dependent)
    renamed = {name: 'legacy_' + name for name in conflicts}
    if names.intersection(renamed.values()):
        raise ValueError('legacy view names already exist')
    create = []
    for kind, name, owner, sql in source_objects:
        if name in names and name not in renamed:
            if kind != 'table' and sql != destination[name]:
                raise ValueError(f'schema object collision: {name}')
            continue
        if kind == 'table' and name in mapping and mapping[name]['layout'] == 'add ontology table':
            create.append(sql)
        elif kind in ('index', 'view') and (owner in mapping or kind == 'view'):
            create.append(sql)
        else:
            raise ValueError(f'unrecognized ontology schema object: {kind} {name}')
    if not renamed:
        return [], create
    # The original resource views retain their complete queries. Replace only
    # relation names following FROM/JOIN and declaration names in view DDL.
    replay = []
    drops = []
    for kind, name, _, sql in dest_objects:
        if kind != 'view':
            continue
        rewritten = rx.sub(lambda m: m[1]+' '+renamed.get(m[2], m[2]), sql)
        if name in renamed:
            rewritten, count = re.subn(r'^(CREATE VIEW (?:IF NOT EXISTS )?)'+name+r'\b',
                                       lambda m: m[1]+renamed[name], rewritten)
            if count != 1:
                raise ValueError(f'cannot retain the legacy view: {name}')
        if rewritten != sql:
            drops.append('DROP VIEW ' + quote(name))
            replay.append(rewritten)
    return drops, create+replay


def capture(db):
    mapping = capture_mapping(db)
    drops, create = ontology_objects(db, mapping)
    return dict(version=RECEIPT_VERSION, tables=mapping, schema_removals=drops,
                schema_additions=[row_sha([sql]) for sql in create],
                source_schema=state(db, SOURCE_ALIAS)['schema_sha256'],
                target_schema=state(db, 'main')['schema_sha256'],
                source_user_version=db.execute('PRAGMA incoming.user_version').fetchone()[0],
                target_user_version=db.execute('PRAGMA main.user_version').fetchone()[0])


def import_rows(db, mapping):
    inserted_statements = ()
    for table, plan in mapping.items():
        if not plan['new']:
            continue
        identifier = quote(table)
        fields = columns_sql(plan['columns'])
        absent = (f'NOT EXISTS(SELECT 1 FROM main.{identifier} existing WHERE {joined_key(plan["key"])})'
                  if plan['layout'] == 'shared table' else '1')
        if table == 'source_statement':
            inserted_statements = tuple(key for key, in db.execute(
                f'SELECT statement_id FROM {SOURCE_ALIAS}.{identifier} candidate WHERE {absent}'))
        done = db.execute(f'INSERT INTO main.{identifier}({fields}) SELECT {fields} '
                          f'FROM {SOURCE_ALIAS}.{identifier} candidate WHERE {absent}')
        if done.rowcount != plan['new']:
            raise ValueError(f'changed import cardinality for {table}')
    if inserted_statements:
        db.executemany('INSERT INTO statement_fts(statement_id,statement_text,title,scope,locator,issuer) '
                       'SELECT statement_id,statement_text,title,scope,locator,issuer '
                       'FROM citation_path WHERE statement_id=? AND NOT EXISTS '
                       '(SELECT 1 FROM statement_fts f WHERE f.statement_id=citation_path.statement_id)',
                       [(key,) for key in sorted(inserted_statements)])
    return inserted_statements


INDEX_FIELDS = 'statement_id,statement_text,title,scope,locator,issuer'


def index_rows(db):
    return [tuple(row) for row in db.execute('SELECT '+INDEX_FIELDS+' FROM statement_fts ORDER BY '+INDEX_FIELDS)]


def verify_index(db, inserted, baseline):
    new_keys = set(inserted)
    retained = [row for row in index_rows(db) if row[0] not in new_keys]
    if retained != baseline:
        raise ValueError('previous full-text index entries differ')
    for key in inserted:
        query = ('SELECT statement_id,statement_text,title,scope,locator,issuer FROM ')
        former = db.execute(query+'citation_path WHERE statement_id=?', (key,)).fetchall()
        after = db.execute(query+'statement_fts WHERE statement_id=?', (key,)).fetchall()
        if len(after) != 1 or former != after:
            raise ValueError(f'statement index mismatch for {key}')
        word = re.search(r'[^\W_]+', ' '.join(v for v in after[0][1:] if isinstance(v, str)))
        if word and not db.execute('SELECT 1 FROM statement_fts WHERE statement_fts MATCH ? AND statement_id=?',
                                   ('"'+word[0]+'"',key)).fetchone():
            raise ValueError(f'full-text search cannot retrieve {key}')


def verify_conservation(db, mapping, baseline_tables):
    actual = capture_mapping(db)
    for table, item in actual.items():
        if item['new'] or item['exact'] != mapping[table]['source']:
            raise ValueError(f'imported typed rows or links differ in {table}')
    final = preserved_content(db)
    for table, previous in baseline_tables.items():
        if table == STATEMENT_INDEX or table.startswith(STATEMENT_INDEX+'_'):
            continue
        step = mapping.get(table)
        if not step or not step['new']:
            if final[table] != previous:
                raise ValueError(f'prior tables changed outside import scope: {table}')
            continue
        fields = columns_sql(step['columns'])
        target = quote(table)
        # A shared-key repeat has no separate old processing timestamp requirement.
        query = (f'SELECT {fields} FROM main.{target} existing WHERE NOT EXISTS('
                 f'SELECT 1 FROM {SOURCE_ALIAS}.{target} candidate WHERE {joined_key(step["key"])})')
        retained = db.execute(query).fetchall()
        duplicates = db.execute(
            f'SELECT ' + ','.join('existing.'+quote(c) for c in step['columns'])
            + f' FROM main.{target} existing JOIN {SOURCE_ALIAS}.{target} candidate ON {joined_key(step["key"])}'
        ).fetchall()
        if len(retained) + len(duplicates) != previous['rows'] + step['new']:
            raise ValueError(f'prior records lost or multiplied in {table}')
        if not step['exact']:
            from in_place import row_bytes
            # Bind the SQLite original order explicitly instead of relying on SELECT order.
            digest = hashlib.sha256()
            select = query+' ORDER BY '+','.join(str(i) for i in range(1,len(step['columns'])+1))
            for row in db.execute(select):
                digest.update(row_bytes(row)+b'\n')
            if dict(rows=len(retained),sha256=digest.hexdigest()) != previous:
                raise ValueError(f'prior record values differ in {table}')
        else:
            raise ValueError(f'mixed new and repeated keys require a separate exact conservation mapping: {table}')
    return final


def apply_batch(db, approved, source_digest, target_digest, validate):
    """Apply inside the caller's transaction and return after all pending reads pass."""
    db.execute('PRAGMA defer_foreign_keys=ON')
    verify_common(db)
    prior_seal = distribution_digest(db)
    baseline_tables = preserved_content(db)
    baseline_index = index_rows(db)
    mapping = approved['tables']
    drops, create = ontology_objects(db, mapping)
    for sql in drops+create:
        db.execute(sql)
    target_version = max(approved['source_user_version'], approved['target_user_version'])
    db.execute(f'PRAGMA main.user_version={target_version}')
    inserted = import_rows(db, mapping)
    integrity(db, 'main')
    verify_index(db, inserted, baseline_index)
    verify_conservation(db, mapping, baseline_tables)
    db.execute(MERGE_RECEIPT)
    plan_digest = hashlib.sha256(json_bytes(approved)).hexdigest()
    db.execute('INSERT INTO kb_merge_receipt(version,source_sha256,base_sha256,plan_sha256,checks_sha256,'
               'original_distribution_sha256,current_distribution_sha256) VALUES(?,?,?,?,?,?,?)',
               (RECEIPT_VERSION, source_digest, target_digest, plan_digest, approved.get('checks_sha256'),
                prior_seal, distribution_digest(db)))
    verify_common(db)
    validate(db)
    integrity(db, 'main')


def run(root, source_pin, target_pin, *, apply=False, plan_pin=None, checks_pin=None, validate=None):
    source, target = (direct_path(root, loc) for loc in (SOURCE, TARGET))
    a, b = inspect_file(source), inspect_file(target)
    if a.view.digest != source_pin or a.fingerprint[:2] == b.fingerprint[:2]:
        raise ValueError('wrong source identity or aliased input files')
    if not apply and b.view.digest != target_pin:
        raise ValueError('destination differs from the comparison pin')
    mode = 'rw' if apply and b.view.digest == target_pin else 'ro'
    if mode == 'rw':
        require_writer(target)
    with closing(sqlite3.connect(target.as_uri()+'?mode='+mode, uri=True, isolation_level=None)) as db:
        db.execute("ATTACH DATABASE ? AS incoming", (source.as_uri()+'?mode=ro&immutable=1',))
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE' if mode == 'rw' else 'BEGIN')
        try:
            if mode == 'rw':
                require_writer(target)      # again under the lock
            a.revalidate(source)
            b.revalidate(target)
            if mode == 'ro' and apply:
                recorded = db.execute('SELECT source_sha256,base_sha256,plan_sha256,checks_sha256,content_sha256 FROM kb_merge_receipt '
                                      'WHERE version=?',(RECEIPT_VERSION,)).fetchone()
                if not recorded or tuple(recorded[:4]) != (source_pin,target_pin,plan_pin,checks_pin):
                    raise ValueError('current destination has no matching successful import')
                fingerprint = replay_digest(db)
                if fingerprint != recorded[4] or validate is None:
                    raise ValueError('current destination differs from the verified import')
                validate(db)
                a.revalidate(source)
                b.revalidate(target)
                return {'mode':'already-applied','writes':0,'content_sha256':fingerprint}
            integrity(db,'incoming')
            integrity(db,'main')
            plan = dict(capture(db), source_sha256=source_pin, destination_sha256=target_pin, checks_sha256=checks_pin)
            digest = hashlib.sha256(json_bytes(plan)).hexdigest()
            if not apply:
                a.revalidate(source)
                b.revalidate(target)
                return {'mode':'read-only','plan_sha256':digest, 'plan':plan}
            if plan_pin != digest or validate is None:
                raise ValueError('import requires the exact reviewed plan and a pending-data check')
            if db.execute('PRAGMA main.journal_mode').fetchone() != ('delete',):
                raise ValueError('consolidation requires rollback journaling')
            apply_batch(db, plan, source_pin, target_pin, validate)
            after = replay_digest(db)
            db.execute('UPDATE kb_merge_receipt SET content_sha256=? WHERE version=?',(after,RECEIPT_VERSION))
            a.revalidate(source)
            db.execute('COMMIT')
            return {'mode':'applied','content_sha256':after}
        finally:
            if db.in_transaction:
                db.execute('ROLLBACK')


def replay_digest(db):
    current = state(db, 'main')
    del current['tables'][CHECKPOINT_TABLE]
    return hashlib.sha256(json_bytes(current)).hexdigest()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path)
    parser.add_argument('--expected-head', required=True)
    parser.add_argument('--source-sha256', required=True)
    parser.add_argument('--destination-sha256', required=True)
    parser.add_argument('--witnesses',type=Path,help='JSON with facts and resources for ordinary CLI and MCP checks')
    parser.add_argument('--plan-sha256',help='approved exact plan digest')
    parser.add_argument('--apply',action='store_true')
    args = parser.parse_args()
    _, configured = launch_paths(None,args.checkout)
    root = checked_checkout(configured, args.expected_head, apply=True, targets=(SOURCE,TARGET))
    if args.apply and (args.witnesses is None or args.plan_sha256 is None):
        parser.error('apply requires reviewed plan digest and readback witnesses')
    witnesses = json.loads(args.witnesses.read_bytes()) if args.witnesses else None
    baseline = (committed_evidence(root,witnesses,merged=inspect_file(root/TARGET).view.digest!=args.destination_sha256)
                if witnesses is not None else None)
    checks = hashlib.sha256(json_bytes([witnesses,baseline])).hexdigest() if baseline is not None else None
    if not args.apply:
        answer = run(root,args.source_sha256,args.destination_sha256,checks_pin=checks)
        if baseline is not None:
            answer['ordinary_baseline'] = baseline
        print(json_bytes(answer).decode())
        return
    def validate(db):
        if pending_evidence(db,witnesses) != baseline:
            raise ValueError('pending ordinary outputs differ from the verified baseline')
    answer = run(root,args.source_sha256,args.destination_sha256,apply=True,plan_pin=args.plan_sha256,checks_pin=checks,validate=validate)
    if committed_evidence(root,witnesses,merged=True) != baseline:
        raise ValueError('postcommit ordinary readers differ; preserve destination and stop activation')
    answer['ordinary_readback'] = baseline
    print(json_bytes(answer).decode())


if __name__ == '__main__':
    main()

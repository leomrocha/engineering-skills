"""Offline evidence search, append-only import and deterministic rule replay.

Every command needs --db FILE; build also needs --seed FILE. No command has a default database file."""
from checks import record_stop
from relational import build, migrate, records, save_run
from resource_store import public_only, verify_common
from row_write import TIME_COLUMNS
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent


def load(path):
    return json.loads(path.read_text())


def search(db, term):
    rows = records(db, 'evidence')
    exact = [r for r in rows if r['id'].casefold() == term.casefold()]
    if exact:
        return exact
    aliases = {key for key, in db.execute('SELECT statement_id FROM term_alias WHERE label=? COLLATE NOCASE',(term,))}
    alias_hits = [r for r in rows if r['id'] in aliases]
    needle = term.casefold()
    text_hits = [r for r in rows if r['id'] not in aliases and needle in json.dumps(r, ensure_ascii=False).casefold()]
    return alias_hits + text_hits


def infer(db, case, *, pinned_only=False):
    evidence = {r['id']:r for r in records(db,'evidence')}
    withdrawn = {}
    for r in evidence.values():
        if r['status']=='withdrawn' and 'supersedes' in r:
            for item in r.get('relations',{}).get('supersedes',[r['supersedes']]):
                withdrawn.setdefault(item,[]).append(r['id'])
    versions = case.get('rule_versions',{})
    available = records(db,'rule')
    latest = {r['id']:r['version'] for r in available}
    if not set(versions)<=latest.keys():
        raise ValueError('unknown requested rule')
    if pinned_only:
        latest = dict(versions)
    else:
        latest.update(versions)
    pending = [r for r in available if latest.get(r['id'])==r['version']]
    if len(pending)!=len(latest):
        raise ValueError('unknown requested version')
    outputs = [r['output'] for r in pending]
    if len(set(outputs)) != len(outputs) or set(outputs).intersection(case['facts']):
        raise ValueError('ambiguous or supplied derived fact')
    facts = {}
    for key, values in case['facts'].items():
        if not isinstance(values,list) or any(type(v) is not bool for v in values):
            raise ValueError('facts require lists of Boolean observations')
        facts[key] = 'CONFLICT' if len(set(values))>1 else ('UNKNOWN' if not values else ('PASS' if values[0] else 'FAIL'))
    if any(s not in ('applicable','not_applicable','unknown','conflict') for s in case['scopes'].values()):
        raise ValueError('invalid applicability')
    proof = []
    while pending:
        outstanding = {r['output'] for r in pending}
        ready = [r for r in pending if not outstanding.intersection(r['inputs'])]
        if not ready:
            raise ValueError('cycle in inference rules')
        for r in ready:
            scope = case['scopes'].get(r['scope'],'unknown')
            inputs = {k:facts.get(k,'UNKNOWN') for k in r['inputs']}
            citation = evidence[r['citation']]
            if r['scope']=='national_oversight' and case.get('subject')=='aircraft_design':
                scope = 'not_applicable'
            if scope == 'not_applicable':
                result = 'NOT_APPLICABLE'
            elif scope == 'conflict':
                result = 'CONFLICT'
            elif scope == 'unknown' or citation['status']!='active' or citation['id'] in withdrawn:
                result = 'UNKNOWN'
            elif 'CONFLICT' in inputs.values():
                result = 'CONFLICT'
            elif 'FAIL' in inputs.values():
                result = 'FAIL'
            elif all(v=='PASS' for v in inputs.values()):
                result = 'PASS'
            else:
                result = 'UNKNOWN'
            facts[r['output']] = result
            row = dict(rule=r, applicability=scope, premises=inputs, result=result, citation=citation)
            if citation['id'] in withdrawn:
                row['reason'] = (f"The withdrawn statement {', '.join(withdrawn[citation['id']])} supersedes the cited "
                                 f"statement {citation['id']}. The validity of the citation is unknown.")
            proof.append(row)
            pending.remove(r)
    return dict(inputs=case, proof=proof, decision='OPEN')


def main():
    from collection_store import lock_option, lock_wait, name_unread, require_writer
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True, help='database file')
    sub = parser.add_subparsers(dest='action',required=True)
    sub.add_parser('build').add_argument('--seed',type=Path,required=True)
    sub.add_parser('search').add_argument('term')
    sub.add_parser('migrate-03').add_argument('old',type=Path)
    sub.add_parser('navigate').add_argument('id')
    inference=sub.add_parser('infer')
    inference.add_argument('case',type=Path)
    inference.add_argument('--project-run',type=Path,help='new file for the inputs, the results and the used rules with their citations')
    lock_option(parser)
    args = parser.parse_args()
    from settings import require_engineering_path
    require_engineering_path(args.db, allow_unified=args.action not in ('build','migrate-03'))
    if args.action in ('build','migrate-03'):
        require_writer(args.db)
        from one_database import require_only
        require_only(args.db, command='kb/knowledge.py --db {found} build --seed FILE')
    else:
        name_unread(args.db)
    if args.action in ('build','migrate-03'):
        from one_database import open_writer
        connection = open_writer(args.db, args.lock_seconds, create=True)
    else:
        connection = sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait(args.lock_seconds))
    with connection as db:
        db.execute('PRAGMA foreign_keys=ON')
        exists=db.execute("SELECT 1 FROM sqlite_schema WHERE type='table'").fetchone()
        if exists:
            public_only(db)
            if db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_snapshot'").fetchone():
                if args.action in ('build','migrate-03'):
                    raise ValueError('issued resource snapshot is immutable; build a new reviewed snapshot')
                verify_common(db)
        if args.action=='build':
            result=build(db,load(args.seed))
        elif args.action=='migrate-03':
            result=migrate(db,args.old)
        elif args.action=='navigate':
            db.row_factory=sqlite3.Row
            # The output holds the content columns of citation_path, without the row time columns.
            result=[{k:row[k] for k in row.keys() if k not in TIME_COLUMNS} for row in db.execute('SELECT * FROM citation_path WHERE ? IN (statement_id,document_id,edition_id,section_id,rule_id) ORDER BY statement_id,rule_id',(args.id,))]
        elif args.action=='search':
            result=search(db,args.term)
        else:
            result=infer(db,load(args.case))
        if args.action=='infer':
            result['snapshot_sha256']=hashlib.sha256(args.db.read_bytes()).hexdigest()
            if args.project_run:
                result['run_id']=save_run(args.project_run,db,result)
    print(json.dumps(result,indent=2,sort_keys=True))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,sqlite3.Error,KeyError,TypeError) as error:
        record_stop(error)
        print(json.dumps({'error':str(error)}),file=sys.stderr)
        sys.exit(2)

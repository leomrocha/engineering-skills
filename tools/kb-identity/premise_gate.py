"""Inventory stored premise producers and qualify exact version transitions."""
from argparse import ArgumentParser
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from zipfile import ZipFile

from preflight import fact_context, hash_file, json_bytes, read_rules
from remap_review import ivv_bindings, material, verified_db, verified_occurrences

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'kb'))
from ontology import _owl2rl_changes, owl2rl_passages
from owl2rl import transitive_sql
from reasoning import read_only, rule_record
from reasoning import ACTIVE_FACT


# Exact rule v1 bodies loaded in the three canonical ontology databases.
KNOWN = {
    'owl2rl:prp-trp': (None, '6add70841eab394605463ca2cb53c04621efc405ec45e397ad319af229769011'),
    'owl2rl:scm-sco': ('rdfs:subClassOf', '33cbbbb465a4c352a56a16a16fbf6953fdc0070e7df0fdb23dded03b783e0ee7'),
    'owl2rl:scm-spo': ('rdfs:subPropertyOf', '28c27674749d3a4b243a95063dfd914f5958775dd7e321e08b94a011086d65ff'),
}
ID_CALL = re.compile(r'\bfact_id\s*\(', re.IGNORECASE)
QUOTED = re.compile(r"'(?:''|[^'])*'")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def inventory(db):
    rows = db.execute("SELECT rule_id,version,kind,body_sql,valid_from,valid_until "
                      "FROM kb_inference_rule ORDER BY rule_id,version").fetchall()
    latest = {row[0]:row[1] for row in rows}
    dispositions = []
    for rid, version, kind, body, since, until in rows:
        if not body or not ID_CALL.search(QUOTED.sub("''", body)):
            continue
        digest = sha(body)
        row = {'rule_id': rid, 'version': version, 'sha256': digest, 'valid_from': since, 'valid_until': until}
        supported = KNOWN.get(rid)
        if kind != 'owl2rl' or supported is None or digest != supported[1]:
            row['disposition'] = 'unknown-computed-premise-producer'
        elif version == latest[rid] and until is None:
            row.update(disposition='version-upgrade-required', proposed_version=version+1,
                       proposed_body_sha256=sha(transitive_sql(supported[0])))
        else:
            row['disposition'] = 'retain-historical-rule-and-proof'
        dispositions.append(row)
    return dispositions



def dated_upgrades(db, start):
    """Build the exact loader transition plan without invoking its writer."""
    start = date.fromisoformat(start).isoformat()
    current = db.execute('SELECT max(as_of) FROM kb_reasoning_run').fetchone()[0]
    if current and start <= current:
        raise ValueError('candidate transition must follow all recorded reasoning dates')
    prior = {r['rule_id']: r for r in inventory(db) if r['disposition'] == 'version-upgrade-required'}
    db.set_authorizer(read_only)
    try:
        changes = [rule_record(r) for r in _owl2rl_changes(db, owl2rl_passages(db))]
    finally:
        db.set_authorizer(None)
    if {r['rule_id'] for r in changes} != set(prior):
        raise ValueError('actual loader changes differ from the reviewed transitions')
    plan = []
    for row in changes:
        old = prior[row['rule_id']]
        if (row['version'] != old['proposed_version'] or sha(row['body_sql']) != old['proposed_body_sha256']
                or old['valid_from'] is not None and start <= old['valid_from']):
            raise ValueError('loader transition version, body or effective date differs')
        plan.append({'rule_id': row['rule_id'], 'recorded_version': old['version'],
                     'recorded_body_sha256': old['sha256'], 'close_recorded_at': start,
                     'new_version': row['version'], 'new_body_sha256': old['proposed_body_sha256'],
                     'valid_from': start, 'source_passage_id': row['passage_id']})
    return plan

def projected_ids(archive, manifest, alias, source_proof=None):
    groups = [source for source in manifest['input_groups'].values() if source.get('canonical_bytes_for') == alias]
    if len(groups) != 1:
        raise ValueError(f'{alias} does not have one pinned archive group')
    entry = groups[0]
    tables = {table['table']: table for table in entry['tables']}
    spec = tables['kb_fact']
    context = fact_context(archive, tables)
    evidence = verified_occurrences(archive, tables, entry, source_proof, context)
    _, ivv_facts = ivv_bindings(archive, tables, entry, context)
    answer = {}
    for old, _, version, state, _ in material(archive, spec, alias, read_rules(), context,
                                               graph_bindings=evidence, ivv_facts=ivv_facts):
        if len(old) != 1 or old[0] in answer:
            raise ValueError('not one old fact key per archived input')
        answer[old[0]] = (version, state)
    return answer


def qualify_sql(db, ids):
    dates = db.execute('SELECT DISTINCT as_of FROM kb_reasoning_run ORDER BY as_of DESC LIMIT 1').fetchall()
    if len(dates) != 1:
        return {'disposition': 'missing stored reasoning date'}
    as_of = dates[0][0]
    db.create_function('proposed_version', 1, lambda old: ids[old][0], deterministic=True)
    # TEMP is an in-memory view over immutable main, not a copy of any database.
    db.execute('PRAGMA temp_store=MEMORY')
    literal = db.execute('SELECT quote(?)', (as_of,)).fetchone()[0]
    db.execute(ACTIVE_FACT.replace('VIEW active_fact AS', 'VIEW pinned_active_source AS', 1) % (literal, literal))
    db.execute("""CREATE TEMP VIEW active_fact AS
      SELECT proposed_version(fact_id) AS fact_id, subject,predicate,object,object_kind,datatype,language
      FROM pinned_active_source WHERE premise_is_eligible(fact_id)""")
    exclude_holds = False
    db.create_function('premise_is_eligible', 1,
                       lambda old: int(not exclude_holds or ids[old][1] == 'reviewable'))
    db.execute('PRAGMA query_only=ON')
    original = {key: value for key,value in ids.values()}
    facts = {row[0]:tuple(row[1:]) for row in db.execute('SELECT * FROM active_fact')}
    if len(original) != len(ids):
        raise ValueError('proposed fact-version keys collide')
    head_terms = set(facts.values())
    results = {}
    for name,(predicate,_) in sorted(KNOWN.items()):
        n=verified=unknown_heads=0
        held_choices = {}
        stream = hashlib.sha256()
        for s,p,o,kind,premises in db.execute(transitive_sql(predicate)):
            keys = json.loads(premises)
            number = 3 if predicate is None else 2
            if len(keys)!=number or not all(key in facts for key in keys):
                raise ValueError(f'{name} emitted a missing or incomplete proof')
            lhs,rhs = (facts[key] for key in keys[-2:])
            y=lhs[2]
            if lhs!=(s,p,y,'entity',None,None) or rhs!=(y,p,o,'entity',None,None):
                raise ValueError(f'{name} emitted the wrong typed edge')
            if predicate is None and facts[keys[0]]!=(p,'rdf:type','owl:TransitiveProperty','entity',None,None):
                raise ValueError(f'{name} emitted the wrong transitivity declaration')
            if (s,p,o,kind,None,None) not in head_terms:
                unknown_heads += 1
            qualified = all(original[key]=='reviewable' for key in keys)
            verified += qualified
            if not qualified:
                held_choices[(s,p,o)] = keys
            n += 1
            stream.update(json_bytes((s,p,o,kind,keys))+b'\n')
        # Run the same rule body over the restricted input. An alternate can
        # qualify premise identity without certifying the historical trace.
        exclude_holds = True
        alternate = {}
        for s,p,o,kind,premises in db.execute(transitive_sql(predicate)):
            keys = json.loads(premises)
            if (s,p,o) in held_choices:
                if any(original[key] != 'reviewable' for key in keys):
                    raise ValueError('filtered rule emitted an ineligible premise')
                alternate[(s,p,o)] = keys
        exclude_holds = False
        results[name] = {'candidate_witnesses':n, 'witnesses_with_all_reviewable_premises':verified,
                         'conclusions_absent_from_active_rows':unknown_heads, 'witness_sha256':stream.hexdigest(),
                         'held_primary_with_identity_qualified_alternate':len(alternate),
                         'alternate_witnesses': [{'prior_premises':held_choices[key], 'alternate_premises':alt}
                                                for key,alt in sorted(alternate.items())],
                         'remaining_held_premises': [keys for key,keys in sorted(held_choices.items())
                                                     if key not in alternate]}
    return {'recorded_as_of':as_of, 'visible_projected_fact_versions':len(facts), 'rules':results}


def read_inventory(root, manifest, archive=None, source_proof=None, candidate_date=None):
    owners = {}
    for alias, pin in sorted(manifest['baseline']['tracked'].items()):
        path = verified_db(root, pin)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            exists = db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='kb_inference_rule'").fetchone()
            owners[alias] = {'stored_rules':inventory(db) if exists else []}
            if exists and candidate_date is not None:
                owners[alias]['candidate_loader_transitions'] = dated_upgrades(db, candidate_date)
        if exists and archive is not None:
            proof = source_proof['databases'][alias] if source_proof is not None else None
            ids = projected_ids(archive, manifest, alias, proof)
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                db.execute('PRAGMA trusted_schema=OFF')
                owners[alias]['speculative_version_probe'] = qualify_sql(db, ids)
        verified_db(root, pin)
    return {'canonical_write_ready':False,'requires_explicit_transition_date':True,'owners':owners}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', required=True, type=Path)
    parser.add_argument('--inventory', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--archive-sha256')
    parser.add_argument('--source-proof', type=Path)
    parser.add_argument('--source-proof-sha256')
    parser.add_argument('--candidate-date', help='exercise the loader plan at a hypothetical effective date')
    args = parser.parse_args()
    manifest = json.loads(args.inventory.read_text())
    root=args.checkout.resolve(strict=True)
    proof = None
    if args.source_proof is not None:
        if args.archive is None or hash_file(args.source_proof) != args.source_proof_sha256:
            raise ValueError('source proof requires the pinned proof file and preservation archive')
        proof = json.loads(args.source_proof.read_text())
    if args.archive is not None:
        if not args.archive_sha256 or hash_file(args.archive)!=args.archive_sha256:
            raise ValueError('projection requires the pinned preservation archive')
        with ZipFile(args.archive) as archive:
            result=read_inventory(root,manifest,archive,proof,args.candidate_date)
        result['archive_sha256']=args.archive_sha256
    else:
        result=read_inventory(root,manifest,candidate_date=args.candidate_date)
    if proof is not None:
        result['source_proof_sha256']=args.source_proof_sha256
    with args.output.open('xb') as stream:
        stream.write(json_bytes(result) + b"\n")


if __name__ == '__main__':
    main()

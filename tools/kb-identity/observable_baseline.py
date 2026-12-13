"""Fingerprint existing graph and procedure behavior and find key-sensitive consumers."""
from argparse import ArgumentParser
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from in_place import row_bytes
from preflight import hash_file, json_bytes
from premise_gate import inventory
from remap_review import verified_db

import ontology
import resource_store
import resources


def observe_ontology(db, as_of):
    ontology.use_as_of(db, as_of)
    facts = {}
    for origin, count in db.execute('SELECT origin,count(*) FROM current_fact GROUP BY origin'):
        facts[origin] = count
    inactive = dict(db.execute('SELECT origin,count(*) FROM kb_fact WHERE fact_id NOT IN '
                               '(SELECT fact_id FROM current_fact) GROUP BY origin'))
    exports = {}
    for label, derived in (('asserted', False), ('asserted-and-derived', True)):
        exports[label] = sha256(ontology.export_turtle(db, derived).encode()).hexdigest()
    key_derived_iris = db.execute('SELECT count(*) FROM kb_entity WHERE iri IS NULL').fetchone()[0]
    multi_meaning_ids = db.execute('SELECT count(*) FROM kb_meaning m WHERE 1 < '
                                   '(SELECT count(*) FROM kb_meaning s WHERE s.entity_id=m.entity_id)').fetchone()[0]
    return {'date': as_of, 'current_facts_by_origin': facts, 'other_facts_by_origin': inactive,
            'turtle_sha256': exports, 'entity_iris_derived_from_current_key': key_derived_iris,
            'meaning_nodes_exported_from_current_key': multi_meaning_ids,
            'key_synthesizing_rule_versions': inventory(db),
            'stored_runs': db.execute('SELECT count(*) FROM kb_reasoning_run').fetchone()[0],
            'stored_traces': db.execute('SELECT count(*) FROM kb_fact_trace').fetchone()[0],
            'stored_premise_edges': db.execute('SELECT count(*) FROM kb_fact_premise').fetchone()[0]}


def observe_resources(db):
    db.row_factory = sqlite3.Row
    # Fingerprint the actual get contract without including any content in the receipt.
    procedures = sha256()
    kinds = Counter()
    for key, version, kind in db.execute('SELECT resource_id,revision,kind FROM resource_revision '
                                         'ORDER BY resource_id,revision'):
        record = resources.query(db, 'get', {'id': key, 'rev': version})
        procedures.update(json_bytes(record) + b'\n')
        kinds[kind] += 1
    reviewed = resource_store.distribution_digest(db)
    seals = db.execute('SELECT count(*) FROM snapshot_export_seal').fetchone()[0]
    example = db.execute('SELECT resource_id,revision FROM resource_revision ORDER BY 1,2 LIMIT 1').fetchone()
    row = db.execute('SELECT resource_id,revision,kind FROM resource_revision WHERE resource_id=? AND revision=?',
                     example).fetchone()
    return {'procedure_output_sha256': procedures.hexdigest(), 'resources_by_kind': dict(kinds),
            'reviewed_distribution_sha256': reviewed,
            'matching_current_seals': db.execute('SELECT count(*) FROM snapshot_export_seal WHERE '
                                                'canonical_rows_sha256=?', (reviewed,)).fetchone()[0],
            'stored_seals': seals,
            'seal_key_witness': {'columns_included': ['resource_id', 'revision', 'kind'],
                                 'old_row_sha256': sha256(row_bytes(row)).hexdigest(),
                                 'projected_example_sha256': sha256(row_bytes(
                                     ('example-new-id', *row[1:]))).hexdigest()},
            'stored_memberships': db.execute('SELECT count(*) FROM snapshot_member').fetchone()[0]}


def main():
    parser = ArgumentParser(description=__doc__)
    for field in ('checkout', 'inventory', 'references', 'output'):
        parser.add_argument('--' + field, type=Path, required=True)
    parser.add_argument('--references-sha256', required=True)
    args = parser.parse_args()
    if hash_file(args.references) != args.references_sha256:
        raise ValueError('reference scope differs from the verified receipt')
    references = json.loads(args.references.read_bytes())
    if hash_file(args.inventory) != references['inventory_sha256']:
        raise ValueError('inventory digest mismatch')
    manifest = json.loads(args.inventory.read_bytes())
    root = args.checkout.resolve(strict=True)
    output = {}
    for group, reference in sorted(references['groups'].items()):
        owner = manifest['input_groups'][group]['canonical_bytes_for']
        pin = manifest['baseline']['tracked'][owner]
        path = verified_db(root, pin)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            if owner == 'engineering-resources':
                result = observe_resources(db)
            else:
                result = observe_ontology(db, reference['check_date'])
            output[owner] = result | {'all_current_archive_rows': reference['row_occurrences'],
                                      'held_exact_endpoints': sum(edge['technical_target_resolves']
                                                                  for edge in reference['held_endpoints'])}
        verified_db(root, pin)
    with args.output.open('xb') as stream:
        stream.write(json_bytes(output) + b'\n')


if __name__ == '__main__':
    main()

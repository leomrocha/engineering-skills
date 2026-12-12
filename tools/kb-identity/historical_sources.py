"""Resolve historical source endpoints without promoting missing RDF evidence."""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from preflight import hash_file, json_bytes
from remap_review import verified_db


SOURCE_HOLDS = {
    'source-register-extraction-digest-mismatch': 'historical-rdf-bytes-unavailable',
    'missing-or-ambiguous-rdf-digest': 'cited-edition-has-no-exact-rdf-pin',
}


def reverse_dependents(db, seeds):
    """Return each dependent once even when the original trace contains cycles."""
    parents = defaultdict(set)
    for fact, premise in db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise'):
        parents[premise].add(fact)
    checked, pending = set(seeds), list(seeds)
    while pending:
        for fact in parents[pending.pop()]:
            if fact not in checked:
                pending.append(fact)
                checked.add(fact)
    return checked - set(seeds)


def history(db, positions, held_edges, as_of):
    fact_holds = defaultdict(list)
    for edge in held_edges:
        if edge['source_table'] == 'kb_fact' and edge['target_table'] == 'src_source_passage':
            fact_holds[edge['source_key'][0]].append(edge)
    output = defaultdict(list)
    for key, reason in sorted(positions.items()):
        row = db.execute("""
            SELECT f.origin,f.valid_from,f.valid_until,c.passage_id,c.document_id,c.edition_id,
                   c.revision,c.passage_locator
            FROM kb_fact f JOIN passage_citation c USING(passage_id) WHERE f.fact_id=?""", (key,)).fetchall()
        links = fact_holds[key]
        if len(row) != 1 or row[0][0] != 'asserted' or len(links) != 1 or not links[0]['technical_target_resolves']:
            raise ValueError('historical evidence does not have exactly one preserved typed citation')
        _, start, end, passage, document, edition, revision, locator = row[0]
        pins = [dict(tool=tool, arguments=args, recorded_sha256=sha, recorded_verified_on=verified)
                for tool, args, sha, verified in db.execute("""
                SELECT tool,arguments,text_sha256,verified_on FROM src_extraction_record
                WHERE edition_id=? ORDER BY tool,arguments""", (edition,))]
        output[reason].append({
            'legacy_fact_id': key, 'fact_version': links[0]['source_record_version'],
            'passage_record_version': links[0]['target_version'], 'passage_id': passage, 'document_id': document,
            'edition_id': edition, 'revision': revision, 'locator': locator, 'recorded_extractions': pins,
            'assertion_current_at_recorded_date': (start is None or start <= as_of) and (end is None or end > as_of),
            'current_rdf_verification': SOURCE_HOLDS[reason],
        })
    return {reason: {'technical_links': rows,
                     'stored_transitive_dependents': sorted(reverse_dependents(
                         db, {row['legacy_fact_id'] for row in rows})),
                     'qualified_active_evidence': 0, 'apply_disposition': 'hold-activation'}
            for reason, rows in sorted(output.items())}


def main():
    parser = ArgumentParser(description=__doc__)
    for field in ('checkout', 'inventory', 'graph-proof', 'references', 'output'):
        parser.add_argument('--' + field, type=Path, required=True)
    for field in ('graph-proof-sha256', 'references-sha256'):
        parser.add_argument('--' + field, required=True)
    args = parser.parse_args()

    def pinned(file, expected):
        if hash_file(file) != expected:
            raise ValueError('input digest mismatch')
        return json.loads(file.read_text())

    proof = pinned(args.graph_proof, args.graph_proof_sha256)['databases']
    references = pinned(args.references, args.references_sha256)
    if references['source_proof_sha256'] != args.graph_proof_sha256:
        raise ValueError('source proof and reference projection use different inputs')
    inventory = json.loads(args.inventory.read_text())
    if references['inventory_sha256'] != hash_file(args.inventory):
        raise ValueError('reference projection and canonical inventory differ')
    results = {}
    root = args.checkout.resolve(strict=True)
    for group, report in sorted(references['groups'].items()):
        alias = inventory['input_groups'][group]['canonical_bytes_for']
        node_graph = proof.get(alias, {}).get('pinned_source_binding', {})
        pins = inventory['baseline']['tracked'][alias]
        path = verified_db(root, pins)
        positions = {}
        for item in node_graph.get('held_positions', ()):
            if item['cause'] not in SOURCE_HOLDS:
                continue
            key = item['legacy_fact_id']
            if positions.setdefault(key, item['cause']) != item['cause']:
                raise ValueError('source slots disagree on the availability case')
        if positions:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                db.execute('PRAGMA query_only=ON')
                results[alias] = history(db, positions, report['held_endpoints'], report['check_date'])
            verified_db(root, pins)
    with args.output.open('xb') as target:
        target.write(json_bytes(results) + b'\n')


if __name__ == '__main__':
    main()

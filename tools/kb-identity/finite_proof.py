"""Check alternate finite, edition-bound proofs without rewriting historical traces."""
from argparse import ArgumentParser
from copy import deepcopy
from collections import Counter, defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from zipfile import ZipFile

from graph_gate import roots_reaching_cycle, structural_slots
from preflight import hash_file, json_bytes, rdf_term
from premise_gate import KNOWN, projected_ids, sha
from remap_review import verified_db

import owl2rl
from reasoning import NEGATION, active_rules, rule_record, run_rule


def components(edges):
    """Return actual cyclic SCCs in the stored conclusion-to-premise graph."""
    graph = {node: tuple(sorted(neighbors)) for node, neighbors in edges.items()}
    reverse = defaultdict(list)
    for node, neighbors in graph.items():
        for neighbor in neighbors:
            reverse[neighbor].append(node)
    seen, order = set(), []
    for root in sorted(graph):
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(graph[root]))]
        while stack:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                stack.pop()
                order.append(node)
            elif child not in seen:
                seen.add(child)
                stack.append((child, iter(graph.get(child, ()))))
    seen.clear()
    result = []
    for root in reversed(order):
        if root in seen:
            continue
        seen.add(root)
        group, stack = [], [root]
        while stack:
            node = stack.pop()
            group.append(node)
            for parent in reverse[node]:
                if parent not in seen:
                    seen.add(parent)
                    stack.append(parent)
        if len(group) > 1 or root in graph.get(root, ()):
            result.append(sorted(group))
    return sorted(result)


def frozen_rounds(db, asserted, facts, producers, rules, acceptable):
    """Evaluate each round over earlier grounded facts only."""
    depth = dict.fromkeys(asserted, 0)
    witnesses = {}
    by_terms = defaultdict(list)
    for key, terms in facts.items():
        by_terms[terms].append(key)
    db.create_function('grounded_fact', 1, lambda key: int(key in depth))
    db.execute('PRAGMA temp_store=MEMORY')
    db.execute('CREATE TEMP VIEW active_fact AS SELECT * FROM main.kb_fact WHERE grounded_fact(fact_id)')
    db.execute('PRAGMA query_only=ON')
    try:
        while True:
            next_round = {}
            for rule, version, body in rules:
                for row in run_rule(db, body):
                    s, p, o, kind, raw = row[:5]
                    terms = (s, p, o, kind, *(row[5:7] if len(row) == 7 else (None, None)))
                    matches = by_terms.get(terms, ())
                    if len(matches) != 1:
                        continue
                    key = matches[0]
                    if key in depth or producers.get(key) != (rule, version):
                        continue
                    premises = tuple(json.loads(raw))
                    if not premises or any(ref not in depth for ref in premises):
                        raise ValueError('rule emitted a premise outside the earlier grounded round')
                    if acceptable(key, premises):
                        candidate = (1 + max(depth[ref] for ref in premises), premises)
                        next_round[key] = min(candidate, next_round.get(key, candidate))
            if not next_round:
                return witnesses
            for key, (rank, premises) in next_round.items():
                depth[key] = rank
                witnesses[key] = (rank, premises)
    finally:
        db.execute('PRAGMA query_only=OFF')
        db.execute('DROP VIEW temp.active_fact')


def anchored_terms(facts, asserted, slots, qualified, prefixes):
    leaves = {}
    for key in asserted:
        s, p, o, kind, datatype, _ = facts[key]
        refs = [rdf_term(term, prefixes, None) for term in (s, p)]
        extra = o if kind == 'entity' else datatype
        if extra is not None:
            refs.append(rdf_term(extra, prefixes, None))
        if any(term[0] != 'iri' and term[0] != 'source-graph-node' for term in refs):
            continue
        exact = {term: qualified.get((key, slot)) for slot, term in slots[key].items()}
        if all(exact.values()):
            leaves[key] = exact
    return leaves


def replay(db, proof, ids):
    bindings = proof['pinned_source_binding']
    held = {(row['legacy_fact_id'], row['slot']) for row in bindings['held_positions']
            if row['cause'] == 'reachable-premise-cycle'}
    if not held:
        return {'cycle_positions': 0, 'recovered_positions': 0}
    dates = db.execute('SELECT run_id,as_of FROM kb_reasoning_run ORDER BY as_of,run_id').fetchall()
    if len(dates) != 1:
        raise ValueError('finite proof replay requires a single recorded reasoning run')
    run, as_of = dates[0]
    facts, asserted = {}, {}
    for key, *values in db.execute('SELECT fact_id,subject,predicate,object,object_kind,datatype,language,'
                                   'origin,passage_id,valid_from,valid_until FROM kb_fact'):
        terms, (origin, passage, since, until) = tuple(values[:6]), values[6:]
        facts[key] = terms
        if origin == 'asserted' and passage and (since is None or since <= as_of) and (until is None or until > as_of):
            asserted[key] = passage
    slots = {key: structural_slots(terms) for key, terms in facts.items()}
    edges = defaultdict(list)
    for key, ref in db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise ORDER BY fact_id,position'):
        edges[key].append(ref)
    reachable = roots_reaching_cycle(set(facts), edges)
    if any(key not in reachable for key, _ in held):
        raise ValueError('held cycle and stored premise graph disagree')
    cyclic = components(edges)
    producers = {key: (name, version) for key, name, version in db.execute(
        'SELECT fact_id,rule_id,version FROM kb_fact_trace WHERE run_id=?', (run,))}
    # Restrict to exact positive rule bodies needed for the checked cohort.
    focus = {key for key, _ in held}
    support_cone = set(focus)
    pending = list(focus)
    while pending:
        for ref in edges[pending.pop()]:
            if ref not in support_cone:
                support_cone.add(ref)
                pending.append(ref)
    relevant = {producers[key][0] for key in support_cone if key in producers}
    generated = {row['rule_id']: rule_record(row) for row in owl2rl.records(
        {number: 'unused' for number in owl2rl.TABLES})}
    rules, body_versions = [], {}
    for rid, version, _, _, _, _, body in active_rules(db, as_of, ('owl2rl',)):
        if rid not in relevant:
            continue
        expect = generated[rid]['body_sql']
        if rid in KNOWN:
            if sha(body) != KNOWN[rid][1] or version != 1:
                continue
        elif body != expect or 'body_pattern' not in generated[rid] or NEGATION.search(body):
            continue
        rules.append((rid, version, expect))
        body_versions[rid] = {'stored_version': version, 'stored_sha256': sha(body), 'replay_sha256': sha(expect)}
    qualified = {(row['legacy_fact_id'], row['slot']): row for row in bindings['qualified_positions']
                 if row['origin'] == 'asserted'}
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    locations = {key: (doc, edition, locator) for key, doc, edition, locator in db.execute(
        'SELECT c.passage_id,c.document_id,c.edition_id,p.locator FROM passage_citation c '
        'JOIN src_source_passage p ON p.passage_id=c.passage_id')}
    pins = defaultdict(set)
    for edition, digest in db.execute('SELECT edition_id,text_sha256 FROM src_extraction_record '
                                      'WHERE verified_on IS NOT NULL AND text_sha256 IS NOT NULL'):
        pins[edition].add(digest)
    supported = {key for key, passage in asserted.items() if passage in locations
                 and locations[passage][2] and len(pins[locations[passage][1]]) == 1}
    scopes = defaultdict(set)
    for key in asserted:
        for slot, term in slots[key].items():
            record = qualified.get((key, slot))
            scopes[term].add(record['occurrence_id'] if record else None)
    admissible = {term for term, occurrences in scopes.items() if len(occurrences) == 1 and None not in occurrences}
    anchors = anchored_terms(facts, supported, slots, qualified, prefixes)
    leaf_keys = {key for key in anchors if set(slots[key].values()) <= admissible
                 and ids[key][1] == 'reviewable'}

    groundable = {key for key in facts if ids[key][1] in ('reviewable', 'review-source-graph-binding')
                  and set(slots[key].values()) <= admissible}

    def acceptable(key, premises):
        # This slice proves entity-only rule applications. The pattern compiler's
        # lexical joins alone cannot witness equality of two typed literals.
        return (key in groundable and facts[key][3] == 'entity'
                and all(facts[ref][3] == 'entity' for ref in premises)
                and set(slots[key].values()) <= {term for ref in premises for term in slots[ref].values()})

    witnesses = frozen_rounds(db, leaf_keys, facts, producers, rules, acceptable)
    mapped = {}
    leaves = {key: {term: {key} for term in slots[key].values()} for key in leaf_keys}
    for key, (rank, premises) in sorted(witnesses.items(), key=lambda item: (item[1][0], item[0])):
        leaves[key] = {term: set().union(*(leaves[ref].get(term, ()) for ref in premises))
                       for term in slots[key].values()}
        if any(not support for support in leaves[key].values()):
            raise ValueError('structural term has no grounded occurrence')
        mapped[key] = {'rule_id': producers[key][0], 'recorded_version': producers[key][1],
                       'rank': rank, 'premises': list(premises),
                       'prior_premises': edges[key],
                       'premise_projections': [ids[ref] for ref in premises]}
    recovered = []
    for key, slot in sorted(held):
        if key in witnesses:
            term = slots[key][slot]
            refs = sorted(leaves[key][term])
            evidence = [anchors[ref][term] for ref in refs]
            occurrence = evidence[0]
            recovered.append({'legacy_fact_id': key, 'slot': slot, 'legacy_term': term,
                              'occurrence_id': occurrence['occurrence_id'], 'source': occurrence['source'],
                              'origin': 'derived',
                              **({'occurrence_anchor_sha256': occurrence['occurrence_anchor_sha256']}
                                 if 'occurrence_anchor_sha256' in occurrence else {}),
                              'asserted_leaf_ids': refs,
                              'premise_passages': [dict(passage_id=pid, locator=locator) for pid, locator in sorted({
                                  (row['source_passage_id'], row['source_locator']) for row in evidence})]})
    accounted = {(row['legacy_fact_id'], row['slot']) for row in recovered}
    remaining = [{'fact_id': key, 'slot': slot, 'cause': ('no-conclusive-source-occurrence'
                  if slots[key][slot] not in admissible else 'no-finite-witness-in-checked-rule-scope')}
                 for key, slot in sorted(held - accounted)]
    return {'recorded_as_of': as_of, 'cycle_positions': len(held), 'held_fact_count': len(focus),
            'stored_cycle_component_count': len(cyclic), 'stored_cycle_components': [
                {'members': group, 'outward_edges': sorted((key, ref) for key in group for ref in edges[key]
                 if ref not in set(group))} for group in cyclic],
            'grounded_asserted_count': len(leaf_keys), 'rule_bodies': body_versions,
            'recovered_positions': len(recovered), 'recovered': recovered, 'witnesses': mapped,
            'recorded_rule_digest': db.execute('SELECT rule_digest FROM kb_reasoning_run WHERE run_id=?',
                                               (run,)).fetchone()[0],
            'grounded_asserted': {key: {'passage_id': asserted[key], 'document_id': locations[asserted[key]][0],
                                       'edition_id': locations[asserted[key]][1],
                                       'locator': locations[asserted[key]][2],
                                       'verified_extraction_sha256': next(iter(pins[locations[asserted[key]][1]]))}
                                  for key in sorted(leaf_keys & {ref for row in mapped.values()
                                                                  for ref in row['premises']})},
            'remaining_by_cause': dict(Counter(row['cause'] for row in remaining)), 'remaining': remaining}


def extend_proof(archive, manifest, alias, proof, replayed, base):
    """Qualify only proofs whose premises and conclusion have exact version IDs."""
    if not replayed.get('recovered'):
        return proof
    new_proof = deepcopy(proof)
    bindings = new_proof['pinned_source_binding']
    recovered = {(row['legacy_fact_id'], row['slot']): row for row in replayed['recovered']}
    originally_held = {(row['legacy_fact_id'], row['slot']) for row in bindings['held_positions']}
    candidate_keys = {key for key, _ in recovered}
    candidate_slots = defaultdict(set)
    for key, slot in originally_held:
        candidate_slots[key].add(slot)
    ready = set(replayed['grounded_asserted'])
    available_slots = defaultdict(set)
    for key, slot in recovered:
        available_slots[key].add(slot)
    selected = set()
    for key, proof_step in sorted(replayed['witnesses'].items(), key=lambda item: (item[1]['rank'], item[0])):
        if not set(proof_step['premises']) <= ready:
            continue
        if base[key][1] == 'reviewable':
            ready.add(key)
        elif key in candidate_keys and candidate_slots[key] <= available_slots[key]:
            ready.add(key)
            selected.add(key)
    additions = {pair: row for pair, row in recovered.items() if pair[0] in selected}
    bindings['qualified_positions'] += [additions[pair] for pair in sorted(additions)]
    bindings['held_positions'] = [row for row in bindings['held_positions']
                                  if (row['legacy_fact_id'], row['slot']) not in additions]
    counts = bindings['dispositions']['derived']
    counts['qualified'] += len(additions)
    counts['reachable-premise-cycle'] -= len(additions)
    projections = projected_ids(archive, manifest, alias, new_proof)
    for key, step in replayed['witnesses'].items():
        if key not in ready or not set(step['premises']) <= ready:
            continue
        step['target_fact_version'], state = projections[key]
        step['target_premise_versions'] = [projections[ref][0] for ref in step['premises']]
        if state != 'reviewable' or any(projections[ref][1] != 'reviewable' for ref in step['premises']):
            raise ValueError('finite witness reached an unqualified version')
    if set(projections) != set(base) or len({version for version, _ in projections.values()}) != len(base):
        raise ValueError('finite proof projected an overlapping version map')
    replayed['fully_projected_positions'] = len(additions)
    replayed['fully_projected_recovered_facts'] = len(selected)
    return new_proof


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ('checkout', 'inventory', 'graph-proof', 'archive', 'output'):
        parser.add_argument('--' + name, required=True, type=Path)
    for name in ('archive-sha256', 'graph-proof-sha256'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--extended-proof', type=Path, help='write the occurrence proof with projected finite witnesses')
    args = parser.parse_args()
    if hash_file(args.archive) != args.archive_sha256 or hash_file(args.graph_proof) != args.graph_proof_sha256:
        raise ValueError('proof or archive does not match its exact expected digest')
    manifest = json.loads(args.inventory.read_text())
    proof_file = json.loads(args.graph_proof.read_text())
    proofs = proof_file['databases']
    result = {}
    with ZipFile(args.archive) as archive:
        for alias, pin in sorted(manifest['baseline']['tracked'].items()):
            path = verified_db(args.checkout, pin)
            if alias not in proofs or 'pinned_source_binding' not in proofs[alias]:
                result[alias] = {'disposition': 'no source-graph cohort'}
                continue
            ids = projected_ids(archive, manifest, alias, proofs[alias])
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                result[alias] = replay(db, proofs[alias], ids)
            if args.extended_proof is not None:
                proofs[alias] = extend_proof(archive, manifest, alias, proofs[alias], result[alias], ids)
            verified_db(args.checkout, pin)
    if args.extended_proof is not None:
        proof_file['finite_proof_input_sha256'] = args.graph_proof_sha256
        with args.extended_proof.open('xb') as stream:
            stream.write(json_bytes(proof_file) + b'\n')
    with args.output.open('xb') as stream:
        stream.write(json_bytes(result) + b'\n')


if __name__ == '__main__':
    main()

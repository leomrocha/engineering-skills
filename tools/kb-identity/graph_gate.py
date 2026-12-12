"""Qualify existing source-graph evidence and premise reachability without a write."""
from argparse import ArgumentParser
from collections import Counter, defaultdict, deque
from contextlib import closing
from pathlib import Path
import sqlite3

from preflight import hash_file, json_bytes
from reference_review import is_structural


CANONICAL = {
    'engineering': 'kb/engineering/ontology.sqlite3',
    'engineering-resources': 'kb/engineering/engineering.sqlite3',
    'ontology-engineering': 'kb/ontology-engineering/ontology.sqlite3',
    'controlled-language': 'kb/controlled-language/ontology.sqlite3',
}


def roots_reaching_cycle(fact_ids, premises):
    """Remove premise-free leaves. Roots left over can reach a directed cycle."""
    if premises.keys() - fact_ids:
        raise ValueError('unknown conclusion in premise graph')
    parents = defaultdict(set)
    remaining = {}
    for fact in fact_ids:
        edges = set(premises.get(fact, ()))
        if not edges <= fact_ids:
            raise ValueError(f'unknown premise of {fact}')
        remaining[fact] = len(edges)
        for premise in edges:
            parents[premise].add(fact)
    queue = deque(fact for fact, count in remaining.items() if not count)
    while queue:
        premise = queue.popleft()
        for parent in parents[premise]:
            remaining[parent] -= 1
            if remaining[parent] == 0:
                queue.append(parent)
    return {fact for fact, count in remaining.items() if count}


def asserted_contexts(term, root, facts, premises, passages):
    """Find asserted premise leaves carrying this term, even in a cyclic proof."""
    pending = list(premises.get(root, ()))
    visited = {root}
    sources = set()
    while pending:
        fact = pending.pop()
        if fact in visited:
            continue
        visited.add(fact)
        terms, origin, passage = facts[fact]
        if origin == 'asserted' and term in terms and passage in passages:
            sources.add(passages[passage])
        else:
            pending.extend(premises.get(fact, ()))
    return sources


def classify_nodes(facts, premises, passages, pins):
    cyclic = roots_reaching_cycle(set(facts), premises)
    direct = defaultdict(set)
    for terms, origin, passage in facts.values():
        if origin == 'asserted' and passage in passages:
            for term in terms:
                direct[term].add(passages[passage])
    node_context = Counter()
    positions = Counter()
    held = defaultdict(set)
    for fact, (terms, origin, passage) in facts.items():
        for term in terms:
            if origin == 'asserted':
                if passage in passages:
                    positions['asserted-with-edition'] += 1
                else:
                    positions['asserted-missing-edition'] += 1
                    held['asserted-missing-edition'].add(fact)
                continue
            owners = asserted_contexts(term, fact, facts, premises, passages)
            if not owners:
                status = 'no-term-bearing-asserted-leaf'
            elif len(owners) != 1:
                status = 'multiple-premise-editions'
            elif len(pins.get(next(iter(owners))[1], ())) != 1:
                status = 'missing-or-ambiguous-rdf-digest'
            elif len(direct[term]) != 1:
                status = 'multiple-direct-editions'
            elif fact in cyclic:
                status = 'cycle-despite-pinned-premise'
            else:
                status = 'candidate-pinned-premise'
            positions[status] += 1
            if status != 'candidate-pinned-premise':
                held[status].add(fact)
    for term in {term for terms, _, _ in facts.values() for term in terms}:
        context = direct[term]
        if not context:
            status = 'no-direct-edition'
        elif len(context) != 1:
            status = 'multiple-direct-editions'
        elif len(pins.get(next(iter(context))[1], ())) != 1:
            status = 'missing-or-ambiguous-rdf-digest'
        else:
            status = 'one-direct-edition-and-rdf-digest'
        node_context[status] += 1
    return {
        'facts': len(facts), 'structural_nodes': dict(node_context),
        'structural_positions': dict(positions),
        'held_legacy_fact_ids': {cause: sorted(ids) for cause, ids in held.items()},
        'roots_reaching_premise_cycle': len(cyclic),
        'direct_self_premises': sum(fact in edges for fact, edges in premises.items()),
        'unscoped_structural_facts_reaching_cycle': len(held['no-term-bearing-asserted-leaf'] & cyclic),
    }


def scan(db):
    facts = {}
    for fact, subject, predicate, obj, kind, origin, passage in db.execute(
            'SELECT fact_id,subject,predicate,object,object_kind,origin,passage_id FROM kb_fact'):
        terms = (subject, predicate, obj) if kind == 'entity' else (subject, predicate)
        facts[fact] = (tuple(term for term in terms if is_structural(term)), origin, passage)
    passages = {passage: (document, edition) for passage, document, edition in db.execute(
        'SELECT passage_id,document_id,edition_id FROM passage_citation')}
    pins = defaultdict(set)
    for edition, digest in db.execute(
            "SELECT edition_id,text_sha256 FROM src_extraction_record WHERE tool='kb/passages.py' "
            "AND arguments='cut --format rdf' AND verified_on IS NOT NULL"):
        pins[edition].add(digest)
    premises = defaultdict(set)
    for fact, premise in db.execute('SELECT fact_id,premise_fact_id FROM kb_fact_premise'):
        premises[fact].add(premise)
    return classify_nodes(facts, premises, passages, pins)


def read_checkout(checkout):
    checkout = checkout.resolve(strict=True)
    results = {}
    for alias, relative in CANONICAL.items():
        path = checkout / relative
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f'database must be a regular canonical path: {relative}')
        sidecars = [Path(str(path) + ending) for ending in ('-wal', '-journal', '-shm')]
        if any(sidecar.exists() or sidecar.is_symlink() for sidecar in sidecars):
            raise ValueError(f'live sidecar prevents immutable reading: {relative}')
        digest = hash_file(path)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('PRAGMA trusted_schema=OFF')
            if alias == 'engineering-resources':
                if not db.execute("SELECT 1 FROM sqlite_schema WHERE name='resource_revision' AND type='table'").fetchone():
                    raise ValueError(f'not an engineering-resources database: {relative}')
                classification = {'scope': 'resources-only; no ontology structural terms or premises'}
            else:
                classification = scan(db)
        if hash_file(path) != digest or any(sidecar.exists() or sidecar.is_symlink() for sidecar in sidecars):
            raise ValueError(f'canonical database or sidecar changed: {relative}')
        results[alias] = {'canonical_file': relative, 'sha256': digest, **classification}
    return {'canonical_write_ready': False, 'databases': results}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    data = read_checkout(args.checkout)
    with args.output.open('xb') as output:
        output.write(json_bytes(data) + b'\n')


if __name__ == '__main__':
    main()

"""Qualify existing source-graph evidence and premise reachability without a write."""
from argparse import ArgumentParser
from collections import Counter, defaultdict, deque
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

from preflight import hash_file, json_bytes, token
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


def asserted_leaves(term, root, facts, premises):
    """Find asserted premise leaves carrying this term, even in a cyclic proof."""
    pending = list(premises.get(root, ()))
    visited = {root}
    leaves = set()
    while pending:
        fact = pending.pop()
        if fact in visited:
            continue
        visited.add(fact)
        terms, origin, _ = facts[fact]
        if origin == 'asserted' and term in terms:
            leaves.add(fact)
        else:
            pending.extend(premises.get(fact, ()))
    return leaves


def asserted_contexts(term, root, facts, premises, passages):
    return {passages[facts[fact][2]] for fact in asserted_leaves(term, root, facts, premises)
            if facts[fact][2] in passages}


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


def structural_slots(triple):
    subject, predicate, obj, kind, _, _ = triple
    values = {'subject': subject, 'predicate': predicate}
    if kind == 'entity':
        values['object'] = obj
    return {slot: term for slot, term in values.items() if is_structural(term)}


def source_record(checkout, alias, document, edition, pins, register):
    if not edition.startswith('ed:') or document != 'doc:' + edition.removeprefix('ed:'):
        return 'unsupported-edition-registration', None
    digests = pins.get(edition, set())
    if len(digests) != 1:
        return 'missing-or-ambiguous-rdf-digest', None
    digest, = digests
    entries = [entry for entry in register.get(document.removeprefix('doc:'), []) if entry.get('path')]
    if not entries:
        return 'missing-source-registration', None
    matching = [entry for entry in entries if entry.get('sha256') == digest]
    if not matching:
        return 'source-register-extraction-digest-mismatch', None
    if len(matching) != 1:
        return 'ambiguous-source-registration', None
    base = checkout / 'kb' / alias
    path = (base / matching[0]['path']).resolve()
    if not path.is_relative_to(checkout) or not path.is_file():
        return 'missing-or-outside-checkout-source', None
    if path.suffix.lower() not in ('.rdf', '.owl', '.xml', '.ttl'):
        return 'unsupported-source-format', None
    if hash_file(path) != digest:
        return 'source-byte-digest-mismatch', None
    try:
        text = path.read_text(encoding='utf-8-sig')
    except UnicodeError:
        return 'unsupported-source-encoding', None
    # The repository importer understands internal XML entities in pinned RDF/XML.
    # Reject external entities, parameter entities and unrecognized encodings.
    if re.search(r"\b(?:SYSTEM|PUBLIC)\s+['\"]|<!ENTITY\s+%|%[\w.-]+;", text, re.IGNORECASE):
        return 'unsupported-external-graph-reference', None
    return None, (path, digest)


def named_edge_bindings(parsed, repeated_terms):
    """Single raw node per named edge and locator, with unique named incident edges."""
    from rdflib import BNode, URIRef
    from rdfimport import locator

    candidates = defaultdict(set)
    anchors = defaultdict(set)
    for subject, predicate, obj in parsed.graph:
        if not isinstance(predicate, URIRef):
            continue
        if isinstance(subject, BNode) and isinstance(obj, URIRef):
            node, direction, named = subject, 'out', obj
        elif isinstance(subject, URIRef) and isinstance(obj, BNode):
            node, direction, named = obj, 'in', subject
        else:
            continue
        if parsed.key(node) not in repeated_terms:
            continue
        anchors[node].add((direction, str(predicate), str(named)))
        triple = (parsed.key(subject), parsed.term_name(predicate), parsed.key(obj), 'entity', None, None)
        at = locator(parsed.name, parsed.line(subject))
        candidates[triple, at].add(node)
    signatures = {node: token('named-incident-edges-v1', sorted(edges)) for node, edges in anchors.items()}
    counts = Counter((parsed.key(node), signature) for node, signature in signatures.items())
    bindings = {}
    for edge, nodes in candidates.items():
        if len(nodes) == 1:
            node, = nodes
            signature = signatures[node]
            if counts[parsed.key(node), signature] == 1:
                bindings[edge] = signature
    return bindings


def load_pinned_graph(path, digest, prefixes):
    # Import only the already-installed project parser. No URI is passed as an input.
    import rdflib
    from rdflib import BNode, Literal
    from rdfimport import Parsed, locator

    def describe(parsed):
        nodes = {part for triple in parsed.graph for part in triple if isinstance(part, BNode)}
        locators = {key: locator(path.name, fact['line']) for key, fact in parsed.facts.items()}
        return nodes, Counter(parsed.key(node) for node in nodes), locators

    parsed = Parsed(path, prefixes)
    nodes, counts, locators = describe(parsed)
    repeated_terms = {term for term, count in counts.items() if count > 1}
    anchors = named_edge_bindings(parsed, repeated_terms) if repeated_terms else {}
    if parsed.format == 'xml':
        # RDF/XML passes exact character data to Literal. Disable RDFLib value normalization
        # during the independent replay. No other reader or importer uses this setting.
        normal_setting = rdflib.NORMALIZE_LITERALS
        rdflib.NORMALIZE_LITERALS = False
        try:
            exact = Parsed(path, prefixes)
            _, exact_counts, exact_locators = describe(exact)
            exact_anchors = named_edge_bindings(exact, repeated_terms) if repeated_terms else {}
        finally:
            rdflib.NORMALIZE_LITERALS = normal_setting

        def lexical_verified(term, triple, at, anchor):
            if exact_locators.get(triple) != at:
                return False
            return exact_anchors.get((triple, at)) == anchor if anchor else exact_counts[term] == 1
    else:
        # RDFLib's Turtle parser may convert unquoted numeric tokens before building a Literal.
        # Hold typed-literal occurrences and blank expressions that depend on them.
        typed_nodes = set()
        for node in nodes:
            pending = [node]
            seen = set()
            while pending:
                current = pending.pop()
                if current in seen:
                    continue
                seen.add(current)
                values = list(parsed.graph.objects(current))
                if any(isinstance(value, Literal) and value.datatype for value in values):
                    typed_nodes.add(parsed.key(node))
                    break
                pending.extend(value for value in values if isinstance(value, BNode))

        def lexical_verified(term, triple, at, anchor):
            return term not in typed_nodes and triple[4] is None
    if hash_file(path) != digest:
        raise ValueError('pinned graph changed while parsing')
    return counts, locators, lexical_verified, anchors


def qualify_asserted(checkout, alias, facts, triples, passages, locators, pins, prefixes, read_graph=load_pinned_graph):
    registry_file = checkout / 'kb' / alias / 'sources.jsonl'
    register = defaultdict(list)
    if registry_file.is_file():
        for line in registry_file.read_text().splitlines():
            if line.strip():
                entry = json.loads(line)
                register[entry['id']].append(entry)
    graph_cache = {}
    qualified, held = {}, {}
    for fid, (terms, origin, passage) in sorted(facts.items()):
        if not terms or origin != 'asserted':
            continue
        graph = passages.get(passage)
        if not graph:
            status, data = 'asserted-missing-edition', None
        else:
            if graph not in graph_cache:
                status, data = source_record(checkout, alias, *graph, pins, register)
                if data:
                    path, digest = data
                    try:
                        node_counts, replay_lines, lexical_verified, anchors = read_graph(path, digest, prefixes)
                    except Exception as error:  # parser failures hold this source graph
                        status, data = 'source-parser-' + type(error).__name__, None
                    else:
                        data = digest, node_counts, replay_lines, lexical_verified, anchors
                graph_cache[graph] = status, data
            status, data = graph_cache[graph]
        for slot, term in structural_slots(triples[fid]).items():
            if status:
                held[fid, slot] = status
                continue
            digest, node_counts, replay_lines, lexical_verified, anchors = data
            triple = triples[fid]
            at = locators.get(passage)
            anchor = anchors.get((triple, at)) if node_counts[term] > 1 else None
            if node_counts[term] != 1 and not anchor:
                held[fid, slot] = 'multiple-source-occurrences' if node_counts[term] else 'raw-source-node-not-found'
                continue
            if triple not in replay_lines:
                held[fid, slot] = 'typed-triple-not-reproduced'
                continue
            if not replay_lines[triple] or replay_lines[triple] != at:
                held[fid, slot] = 'exact-source-locator-not-reproduced'
                continue
            if not lexical_verified(term, triple, at, anchor):
                held[fid, slot] = 'typed-lexical-form-not-confirmed'
                continue
            document, edition = graph
            identity = ['pinned-source-occurrence-v1', alias, document, edition, digest, term]
            if anchor:
                identity = ['pinned-named-edge-occurrence-v1', alias, document, edition, digest, term, anchor]
            qualified[fid, slot] = {
                'legacy_term': term, 'origin': origin, 'occurrence_id': token(*identity),
                'source': {'document_id': document, 'edition_id': edition, 'sha256': digest},
                'source_passage_id': passage, 'source_locator': at,
            }
            if anchor:
                qualified[fid, slot]['occurrence_anchor_sha256'] = anchor
    return qualified, held


def qualify_derived(facts, triples, premises, qualified, held):
    cyclic = roots_reaching_cycle(set(facts), premises)
    direct = defaultdict(set)
    unresolved = set()
    for fid, (terms, origin, _) in facts.items():
        if origin != 'asserted' or not terms:
            continue
        for slot, term in structural_slots(triples[fid]).items():
            binding = qualified.get((fid, slot))
            if binding:
                direct[term].add(binding['occurrence_id'])
            else:
                unresolved.add(term)
    for fid, (terms, origin, _) in sorted(facts.items()):
        if not terms or origin != 'derived':
            continue
        for slot, term in structural_slots(triples[fid]).items():
            if fid in cyclic:
                held[fid, slot] = 'reachable-premise-cycle'
                continue
            leaves = asserted_leaves(term, fid, facts, premises)
            if not leaves:
                held[fid, slot] = 'no-term-bearing-asserted-leaf'
                continue
            if term in unresolved:
                held[fid, slot] = 'unresolved-direct-occurrence'
                continue
            if len(direct[term]) != 1:
                held[fid, slot] = 'ambiguous-direct-occurrence'
                continue
            exact = [qualified[leaf, ref_slot] for leaf in sorted(leaves)
                     for ref_slot, value in structural_slots(triples[leaf]).items() if value == term]
            if len({source['occurrence_id'] for source in exact}) != 1:
                held[fid, slot] = 'ambiguous-premise-occurrence'
                continue
            binding = {key: exact[0][key] for key in ('legacy_term', 'occurrence_id', 'source',
                                                       'occurrence_anchor_sha256') if key in exact[0]}
            qualified[fid, slot] = {
                **binding, 'origin': origin, 'asserted_leaf_ids': sorted(leaves),
                'premise_passages': [{'passage_id': pid, 'locator': line} for pid, line in sorted({
                    (entry['source_passage_id'], entry['source_locator']) for entry in exact
                })],
            }


def scan(db, checkout=None, alias=None):
    facts = {}
    triples = {}
    for fact, subject, predicate, obj, kind, datatype, language, origin, passage in db.execute(
            'SELECT fact_id,subject,predicate,object,object_kind,datatype,language,origin,passage_id FROM kb_fact'):
        triple = (subject, predicate, obj, kind, datatype, language)
        slots = structural_slots(triple)
        facts[fact] = (tuple(slots.values()), origin, passage)
        if slots:
            triples[fact] = triple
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
    result = classify_nodes(facts, premises, passages, pins)
    if checkout is None:
        return result
    locators = dict(db.execute('SELECT passage_id,locator FROM src_source_passage'))
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    qualified, held = qualify_asserted(checkout, alias, facts, triples, passages, locators, pins, prefixes)
    qualify_derived(facts, triples, premises, qualified, held)
    statuses = defaultdict(Counter)
    for entry in qualified.values():
        statuses[entry['origin']]['qualified'] += 1
    for (fid, _), cause in held.items():
        statuses[facts[fid][1]][cause] += 1
    if len(qualified) + len(held) != sum(len(facts[fid][0]) for fid in triples):
        raise ValueError('source occurrence binding did not classify every structural position')
    result['pinned_source_binding'] = {
        'dispositions': {origin: dict(counts) for origin, counts in statuses.items()},
        'qualified_positions': [{'legacy_fact_id': fid, 'slot': slot, **entry}
                                for (fid, slot), entry in sorted(qualified.items())],
        'held_positions': [{'legacy_fact_id': fid, 'slot': slot, 'cause': cause}
                           for (fid, slot), cause in sorted(held.items())],
    }
    return result


def read_checkout(checkout, verify_pinned_sources=False):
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
                classification = scan(db, checkout if verify_pinned_sources else None, alias)
        if hash_file(path) != digest or any(sidecar.exists() or sidecar.is_symlink() for sidecar in sidecars):
            raise ValueError(f'canonical database or sidecar changed: {relative}')
        results[alias] = {'canonical_file': relative, 'sha256': digest, **classification}
    return {'canonical_write_ready': False, 'databases': results}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--verify-pinned-sources', action='store_true',
                        help='replay structural evidence from exact registered local RDF bytes')
    args = parser.parse_args()
    if args.verify_pinned_sources:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'kb'))
    data = read_checkout(args.checkout, args.verify_pinned_sources)
    with args.output.open('xb') as output:
        output.write(json_bytes(data) + b'\n')


if __name__ == '__main__':
    main()

"""Side-effect-free checks for reviewed links and premise sets."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class PassageLink:
    edition_id: str
    tool: str
    tool_version: str
    arguments: str
    run_locator: str
    text_sha256: str
    passage_id: str
    span_sha256: str
    section_id: str
    source_locator: str
    start: int
    end: int


def exact_passage_link(request, verified_links):
    """Match a pin against links verified from the selected extraction's own passage map."""
    if type(request.start) is not int or type(request.end) is not int or not 0 <= request.start < request.end:
        return False
    if not all(isinstance(v, str) for k,v in vars(request).items() if k not in {'start','end'}):
        return False
    if not all((request.edition_id, request.tool, request.tool_version,
                request.run_locator, request.passage_id, request.section_id, request.source_locator)):
        return False
    if not all(re.fullmatch('[0-9a-f]{64}', v) for v in (request.text_sha256, request.span_sha256)):
        return False
    # A selected run and passage must identify one verified product. Conflicting
    # observations for that identity require review, even if one matches the pin.
    matches = {link for link in verified_links if
               (link.edition_id, link.run_locator, link.passage_id) ==
               (request.edition_id, request.run_locator, request.passage_id)}
    return matches == {request}


@dataclass(frozen=True)
class Derivation:
    conclusion: str
    premises: tuple
    rule_id: str
    version: int
    run_id: str
    round: int


def finite_proofs(verified_leaves, verified_derivations, active_rules):
    """Compute reachable facts for one scope/time from reviewed conjunctive premise sets.

    Multiple verified derivations may support one conclusion.
    The caller verifies the rule, applicability, and independent support of leaves.
    An empty premise set supplies no evidence.
    """
    from collections import defaultdict, deque
    pending = deque(set(verified_leaves))
    supported = set(pending)
    consumers = defaultdict(list)
    missing = []
    for step in verified_derivations:
        if (step.rule_id, step.version) not in active_rules:
            continue
        conclusion = step.conclusion
        required = set(step.premises)
        if not required:
            continue
        position = len(missing)
        missing.append([conclusion, len(required)])
        for premise in required:
            consumers[premise].append(position)
    while pending:
        for position in consumers[pending.popleft()]:
            missing[position][1] -= 1
            conclusion, remaining = missing[position]
            if remaining == 0 and conclusion not in supported:
                supported.add(conclusion)
                pending.append(conclusion)
    return frozenset(supported)


def selected_trace_supported(root, selected, verified_leaves, verified_derivations, active_rules):
    """Validate the selected trace for root, without substituting an alternative or direct citation.

    selected maps a conclusion to the particular stored step. Every selected
    step must match a verified derivation including ordered premises, rule version, run and round.
    Only unselected terminal premises can draw on independent leaf evidence.
    """
    if root not in selected:
        return False
    verified = set(verified_derivations)
    steps = [step for fact, step in selected.items()
             if fact == step.conclusion and step in verified]
    leaves = set(verified_leaves) - selected.keys()
    return root in finite_proofs(leaves, steps, active_rules)


def scoped_triples(source_scope, triples):
    """Keep RDFLib terms and triple direction; qualify blank nodes by their source scope.

    Supply a single parse scope shared by all triples from the same source graph.
    This read-only representation does not canonicalize parser-generated labels.
    """
    from rdflib import BNode
    if not isinstance(source_scope, str) or not source_scope:
        raise ValueError('missing source graph scope')
    return frozenset(tuple((source_scope, term) if isinstance(term, BNode) else term
                           for term in (subject, predicate, obj))
                     for subject, predicate, obj in triples)


@dataclass(frozen=True)
class CitationScope:
    claim: str
    scope: str
    applicability: str
    source_origins: frozenset


def independent_citation(existing, candidate):
    """Check disjoint verified source origins for evidence already matched to one claim and scope.

    Each argument contains the complete reviewed origins for its side. An unknown
    origin makes the result unresolved. Different editions alone do not prove independence.
    """
    left = existing.claim, existing.scope, existing.applicability
    right = candidate.claim, candidate.scope, candidate.applicability
    if left != right or not all(isinstance(v, str) and v.strip() for v in left):
        return None
    existing, candidate = existing.source_origins, candidate.source_origins
    if not existing or not candidate or not all(isinstance(o, str) and o.strip() for o in existing | candidate):
        return None
    return existing.isdisjoint(candidate)


def checked_passage(db, root, evidence):
    """Check the exact stored ingestion binding and reproduce one normalized span."""
    from committed_merge import direct_path
    from ingestion import output_discrepancies
    from passages import spans
    from preflight import hash_file

    pin = PassageLink(**evidence['passage'])
    row = db.execute("""
        SELECT p.section_id,p.locator,p.span_sha256,
               r.raw_sha256,r.tool,r.tool_version,r.arguments,r.heading,r.verified_format,d.document_id
        FROM src_passage_ingestion i JOIN src_source_passage p USING(passage_id,section_id)
        JOIN document_section s USING(section_id,edition_id)
        JOIN document_edition d USING(edition_id)
        JOIN src_ingestion_run r USING(edition_id,run_id,output_sha256)
        WHERE i.passage_id=? AND i.edition_id=? AND i.run_id=? AND i.output_sha256=?
          AND i.locator=p.locator AND i.span_sha256=p.span_sha256 AND r.verified_on IS NOT NULL
          AND r.span_count>0
    """, (pin.passage_id, pin.edition_id, pin.run_locator, pin.text_sha256)).fetchone()
    if row is None:
        raise ValueError('selected edition, run, output or passage lacks a verified binding')
    section, locator, span, raw_digest, tool, version, args, heading, fmt, document = row
    if (section, locator, span, tool, version, args) != (
            pin.section_id, pin.source_locator, pin.span_sha256, pin.tool, pin.tool_version, pin.arguments):
        raise ValueError('selected source locator, span or extraction identity differs')
    if output_discrepancies(db, pin.edition_id, pin.run_locator):
        raise ValueError('selected extraction has conflicting output bytes')
    output = direct_path(root, evidence['output'])
    raw = direct_path(root, evidence['raw_source'])
    if (raw_digest != evidence['raw_sha256'] or hash_file(output) != pin.text_sha256
            or hash_file(raw) != raw_digest):
        raise ValueError('raw-source or extracted-output digest differs')
    links = [PassageLink(pin.edition_id, tool, version, args, pin.run_locator, pin.text_sha256,
                         pin.passage_id, item['span_sha256'], section, locator, item['start'], item['end'])
             for item in spans(output, fmt, heading)[1] if locator in (item['locator'], item['key'])]
    if (not exact_passage_link(pin, links) or hash_file(output) != pin.text_sha256
            or hash_file(raw) != raw_digest):
        raise ValueError('selected extraction offsets or artifact bytes differ')
    return pin, raw, raw_digest, document


def checked_fact_source(db, root, fact_id, evidence, fact, alias):
    from fact_attestations import iris
    from mcp_catalog import records
    from preflight import hash_file
    from rdflib import Dataset, Graph, Literal, URIRef
    from rdfimport import turtle_lines, xml_lines

    pin, raw, raw_digest, document = checked_passage(db, root, evidence)
    subject, predicate, obj, kind, datatype, language, origin, passage_id = fact[:8]
    if (origin, passage_id) != ('asserted', pin.passage_id):
        found = [row for row in records(db, 'facts', {'term': fact_id}, alias=alias) if row['fact_id'] == fact_id]
        if len(found) != 1 or not any((c['edition_id'],c['run_id'],c['passage_id']) ==
                                     (pin.edition_id,pin.run_locator,pin.passage_id)
                                     for c in found[0]['direct_attestations']):
            raise ValueError('passage lacks a direct attestation of the exact fact')
    expand = iris(db)
    if not all(expand(node) for node in (subject, predicate, *([obj] if kind == 'entity' else []),
                                         *([datatype] if datatype else []))):
        raise ValueError('statement has no exact named RDF endpoints')
    if kind == 'entity':
        term = URIRef(expand(obj))
    else:
        term = Literal(obj, lang=language, datatype=URIRef(expand(datatype)) if datatype else None, normalize=False)
    triple = (URIRef(expand(subject)), URIRef(expand(predicate)), term)
    dataset = Dataset()
    base = evidence['base']
    graph = evidence['graph']
    if not isinstance(base, str) or not re.match(r'^https?://', base):
        raise ValueError('source needs a reviewed effective document base')
    fmt = evidence['format']
    if fmt not in {'turtle', 'xml', 'trig', 'nquads'} or not isinstance(graph, str):
        raise ValueError('unsupported exact RDF source graph format')
    if graph == '@default' and fmt in {'turtle', 'xml'}:
        context = Graph().parse(raw, format=fmt, publicID=base)
        lines = xml_lines(raw, base) if fmt == 'xml' else turtle_lines(raw, context)
        if pin.source_locator != f'{raw.name}:{lines.get(str(triple[0]))}':
            raise ValueError('selected raw-subject source locator differs')
    else:
        dataset.parse(raw, format=fmt, publicID=base)
        context = dataset.default_graph if graph == '@default' else dataset.graph(URIRef(graph))
        # The run-specific span and exact scoped RDF triple both need to match.
        if evidence.get('normalized_locator') != pin.source_locator:
            raise ValueError('named source graph lacks its reviewed span locator')
    if triple not in context or hash_file(raw) != raw_digest:
        raise ValueError('exact scoped RDF statement absent from the cited source graph')
    return CitationScope(evidence['claim'], evidence['scope'], evidence['applicability'],
                         frozenset(evidence['source_origins'])), (document, raw_digest)


def checked_fact(db, fact_id):
    row = db.execute("""
        SELECT subject,predicate,object,object_kind,datatype,language,origin,passage_id,valid_from,valid_until,run_id
        FROM kb_fact WHERE fact_id=?
    """, (fact_id,)).fetchone()
    if row is None:
        raise ValueError('selected fact missing')
    return row


def checked_selected_proof(db, root, alias, fact_id, review):
    """Check the stored selected trace against exact independently reviewed applications."""
    from reasoning import active_rules
    from in_place import row_sha

    root_fact = checked_fact(db, fact_id)
    if root_fact[6] != 'derived':
        raise ValueError('selected proof requires a derived conclusion')
    run = root_fact[10]
    row = db.execute('SELECT as_of,rule_digest FROM kb_reasoning_run WHERE run_id=?', (run,)).fetchone()
    if row is None or tuple(row) != (review['as_of'], review['rule_digest']):
        raise ValueError('selected reasoning run does not match the reviewed date and digest')
    date = row[0]
    active = {(rule[0], rule[1]) for rule in active_rules(db, date)}
    authorized = [Derivation(**{**step, 'premises': tuple(step['premises'])}) for step in review['steps']]
    pending = [fact_id]
    seen, leaves, selected = set(), set(), {}
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        fact = checked_fact(db, key)
        if (fact[8] is not None and date < fact[8]) or (fact[9] is not None and date >= fact[9]):
            raise ValueError('selected premise lies outside its semantic validity')
        if fact[6] == 'asserted':
            checked_fact_source(db, root, key, review['leaves'][key], fact, alias)
            leaves.add(key)
            continue
        trace = db.execute('SELECT rule_id,version,run_id,round FROM kb_fact_trace WHERE fact_id=?', (key,)).fetchone()
        if trace is None or trace[2] != run or fact[10] != run:
            raise ValueError('selected proof crosses an unqualified reasoning run')
        rule, version = trace[:2]
        rule_row = db.execute('SELECT * FROM kb_inference_rule WHERE rule_id=? AND version=?', (rule, version)).fetchone()
        if rule_row is None or row_sha(rule_row) != review['rule_rows'].get(rule, {}).get(str(version)):
            raise ValueError('selected rule version differs from its reviewed row')
        premises = db.execute('SELECT position,premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position',
                              (key,)).fetchall()
        if [p[0] for p in premises] != list(range(len(premises))):
            raise ValueError('selected proof premise positions differ')
        selected[key] = Derivation(key, tuple(p[1] for p in premises), *trace)
        pending.extend(p[1] for p in premises)
    if (any(step.round < 1 or any(p in selected and selected[p].round >= step.round for p in step.premises)
            for step in selected.values())
            or not selected_trace_supported(fact_id, selected, leaves, authorized, active)):
        raise ValueError('selected trace lacks an exact independent finite proof')


def qualified_citation_keys(candidate, target, alias, reviews, locators, root):
    from row_differences import record_order, row_difference

    accepted, held = {}, []
    for review in reviews:
        if review['database'] != alias or review['input'] not in locators:
            continue
        key = review['fact']
        try:
            left, right = checked_fact(candidate, key), checked_fact(target, key)
            columns = ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language',
                       'origin', 'valid_from', 'valid_until', 'run_id')
            if row_difference(columns, dict(zip(columns, (*left[:7], *left[8:]))),
                              dict(zip(columns, (*right[:7], *right[8:]))))[0] != 'exact repeat':
                raise ValueError('candidate fact values, scope or status differ')
            first, source = checked_fact_source(candidate, root, key, review['candidate'], left, alias)
            second, prior = checked_fact_source(target, root, key, review['target'], right, alias)
            if source[0] == prior[0] or source[1] == prior[1] or independent_citation(first, second) is not True:
                raise ValueError('citation lacks independently verified origin and matching scope')
            if right[6] == 'derived':
                checked_selected_proof(target, root, alias, key, review['selected_proof'])
                checked_selected_proof(candidate, root, alias, key, review['selected_proof'])
            accepted.setdefault(record_order(alias, 'kb_fact', (key,)), []).append(
                dict(fact=key, locator=review['input'], candidate=review['candidate']['passage'],
                     target=review['target']['passage'], candidate_graph=review['candidate']['graph'],
                     target_graph=review['target']['graph']))
        except (ValueError, KeyError, TypeError, OSError) as error:
            held.append({'fact': key, 'locator': review['input'], 'reason': str(error)})
    return {key: sorted(rows, key=lambda row: (row['locator'], row['candidate']['run_locator']))
            for key, rows in accepted.items()}, sorted(held, key=lambda row: (row['fact'], row['locator'], row['reason']))

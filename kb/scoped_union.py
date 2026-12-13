"""Read two reviewed anonymous SKOS union occurrences without exporting private IDs."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

from fact_attestations import OCCURRENCE_PREFIX, PINNED_CITATION, STANDARD_PREFIXES, SourcePin, iris


PRIVATE_UNION_PREFIX = OCCURRENCE_PREFIX + 'scoped-union:'
SKOS = 'http://www.w3.org/2004/02/skos/core#'
RDF, RDFS, OWL = (STANDARD_PREFIXES[key] for key in ('rdf', 'rdfs', 'owl'))
OWNER = SKOS + 'member'
RANGE = RDFS + 'range'
LEGACY_NODE = 'expr-d499dbf8cbd069de4ea619c9'
MEMBERS = (SKOS + 'Concept', SKOS + 'Collection')


@dataclass(frozen=True)
class ScopedUnion:
    pin: SourcePin
    edition_id: str
    members: tuple = MEMBERS

    @property
    def scope_id(self):
        # No parser node label or active fact ID enters the source identity.
        raw = json.dumps((self.pin.occurrence_id(), self.edition_id, OWNER, RANGE,
                          'anonymous-object/union-list'), separators=(',', ':')).encode()
        return sha256(raw).hexdigest()

    def triples(self):
        """Private terms encode the local graph and a reified owner edge."""
        root = PRIVATE_UNION_PREFIX + self.scope_id + '/'
        node, anchor = root + 'node', root + 'owner-edge'
        cells = [root + 'list/' + str(index) for index in range(len(self.members))]
        links = [(node, RDF+'type', OWL+'Class'), (node, OWL+'unionOf', cells[0]),
                 (anchor, RDF+'type', RDF+'Statement'), (anchor, RDF+'subject', OWNER),
                 (anchor, RDF+'predicate', RANGE), (anchor, RDF+'object', node)]
        for index, iri in enumerate(self.members):
            tail = cells[index + 1] if index + 1 < len(cells) else RDF+'nil'
            links.extend(((cells[index], RDF+'first', iri), (cells[index], RDF+'rest', tail)))
        return tuple(links)


def reviewed(title, edition, locator, digest):
    # This pin identifies the owner path, not an equivalence between anonymous nodes.
    pin = SourcePin('ontology-engineering', (('iri', OWNER), ('iri', RANGE), ('scoped', 'anonymous-object')),
                    'W3C', title, 'Recommendation 2009-08-18', SKOS.removesuffix('#'), locator, digest)
    return ScopedUnion(pin, edition)


SCOPES = (
    reviewed('OC-S013-skos-owl1-dl', 'ed:OC-S013-skos-owl1-dl', 'OC-S013-skos-owl1-dl.rdf:340',
             '6c40895054df0c6584833effc801e1cddc57a04347b617a38efa590ca78a1733'),
    reviewed('SKOS Vocabulary', 'ed:OC-S013-skos', 'OC-S013-skos.rdf:343',
             'e79633b8d0564816cee8a99f5c9acf9a0e6fc7257c7209acd684ecad53a89dd6'),
)


def ordered_source_members(graph, owner):
    """Verify the exact two-member RDF collection without using blank-node labels."""
    from rdflib import BNode, URIRef
    from rdflib.namespace import OWL, RDF, RDFS

    def one(subject, relation):
        matches = list(graph.objects(subject, relation))
        if len(matches) != 1:
            raise ValueError('expected one source graph edge')
        return matches[0]

    owner_iri = URIRef(owner)
    node = one(owner_iri, RDFS.range)
    if not isinstance(node, BNode) or one(node, RDF.type) != OWL.Class:
        raise ValueError('expected one anonymous OWL class at the reviewed owner edge')
    cell = one(node, OWL.unionOf)
    if (set(graph.predicates(node)) != {RDF.type, OWL.unionOf}
            or set(graph.subject_predicates(node)) != {(owner_iri, RDFS.range)}):
        raise ValueError('unexpected triple at the scoped class node')
    members, seen = [], {node}
    incoming = (node, OWL.unionOf)
    for _ in range(2):
        if not isinstance(cell, BNode) or cell in seen:
            raise ValueError('expected distinct anonymous list cells')
        seen.add(cell)
        if (set(graph.predicates(cell)) != {RDF.first, RDF.rest}
                or set(graph.subject_predicates(cell)) != {incoming}):
            raise ValueError('unexpected triple at the scoped list cell')
        member = one(cell, RDF.first)
        if not isinstance(member, URIRef):
            raise ValueError('expected named classes in the source list')
        members.append(str(member))
        incoming = (cell, RDF.rest)
        cell = one(cell, RDF.rest)
    if cell != RDF.nil:
        raise ValueError('expected the exact two-member source list')
    return tuple(members)


def verify_source(path, scope, prefixes):
    """Check both the raw RDF list and the current importer's source locator."""
    from rdfimport import Parsed, locator

    path = Path(path)
    original = path.read_bytes()
    if sha256(original).hexdigest() != scope.pin.sha256:
        raise ValueError('source artifact digest differs from reviewed pin')
    parsed = Parsed(path, prefixes)
    if ordered_source_members(parsed.graph, OWNER) != scope.members:
        raise ValueError('source member list differs in order or value')
    projected = {(f['subject'], f['predicate'], f['object']): locator(path.name, f['line'])
                 for f in parsed.facts.values() if f['object_kind'] == 'entity'}
    expected = (('skos:member', 'rdfs:range', LEGACY_NODE), (LEGACY_NODE, 'rdf:type', 'owl:Class'),
                (LEGACY_NODE, 'owl:unionOf', 'skos:Concept'), (LEGACY_NODE, 'owl:unionOf', 'skos:Collection'))
    if path.read_bytes() != original or any(projected.get(triple) != scope.pin.locator for triple in expected):
        raise ValueError('legacy projection or recorded source locator differs')
    return dict(occurrence_id=scope.scope_id, edition_id=scope.edition_id, raw_sha256=scope.pin.sha256,
                locator=scope.pin.locator, ordered_members=scope.members, projections=expected)


def _port(fact, expand):
    if (fact['origin'], fact['run_id'], fact['object_kind'], fact['datatype'], fact['language']) != (
            'asserted', None, 'entity', None, None):
        return None
    subject, predicate, obj = (fact[key] for key in ('subject', 'predicate', 'object'))
    if expand(subject) == OWNER and expand(predicate) == RANGE and obj == LEGACY_NODE:
        return 'owner-range'
    if subject == LEGACY_NODE and expand(predicate) == RDF+'type' and expand(obj) == OWL+'Class':
        return 'class-node'
    if subject == LEGACY_NODE and expand(predicate) == OWL+'unionOf' and expand(obj) in MEMBERS:
        return 'ordered-list-member'
    return None


def _verified_occurrence(db, scope):
    pin = scope.pin
    citations = db.execute(PINNED_CITATION, (pin.issuer, pin.title, pin.revision, pin.url, pin.locator, pin.sha256)).fetchall()
    if len(citations) != 1 or citations[0]['edition_id'] != scope.edition_id:
        return None
    source = dict(citations[0])
    expected = set(scope.triples())
    rows = db.execute("""SELECT subject,predicate,object,object_kind,datatype,language,
                          origin,passage_id,run_id,valid_from,valid_until
                          FROM kb_fact WHERE subject GLOB ? LIMIT ?""",
                      (PRIVATE_UNION_PREFIX + scope.scope_id + '/*', len(expected) + 1)).fetchall()
    state = ('entity', None, None, 'asserted', source['passage_id'], None, *pin.validity)
    if len(rows) != len(expected) or any(tuple(row[3:]) != state for row in rows):
        return None
    if {tuple(row[:3]) for row in rows} != expected:
        return None
    return dict(source, occurrence_id=scope.scope_id, raw_sha256=pin.sha256, owner_iri=OWNER,
                attachment_iri=RANGE, ordered_members=list(scope.members))


def add_scoped_union_evidence(db, records, alias, scopes=SCOPES):
    if alias != 'ontology-engineering' or not any(LEGACY_NODE in (f['subject'], f['object']) for f in records):
        return records
    from reasoning import stored_fact_id

    required = {'kb_namespace', 'kb_entity', 'src_extraction_record'}
    if not required <= {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
        return records
    expand = iris(db)
    evidence = [item for scope in scopes if (item := _verified_occurrence(db, scope))]
    trusted_legacy = next((item for item in evidence if item['edition_id'] == SCOPES[0].edition_id), None)
    if not trusted_legacy:
        return records
    for fact in records:
        if fact['passage_id'] != trusted_legacy['passage_id']:
            continue
        port = _port(fact, expand)
        if port is None:
            continue
        terms = tuple(fact[key] for key in ('subject', 'predicate', 'object', 'object_kind', 'datatype', 'language'))
        try:
            unique = stored_fact_id(db, terms) == fact['fact_id']
        except ValueError:
            unique = False
        if unique and (fact['valid_from'], fact['valid_until']) == SCOPES[0].pin.validity:
            matches = [dict(item, projection_role=port, original_passage=item['passage_id'] == fact['passage_id'])
                       for item in evidence]
            if port == 'ordered-list-member':
                for item in matches:
                    item['source_list_position'] = item['ordered_members'].index(expand(fact['object'])) + 1
            fact['scoped_source_occurrences'] = matches
    return records

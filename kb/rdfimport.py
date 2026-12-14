"""RDF import: read an RDF/XML or Turtle file and write kb_ rows that cite a src_source_passage row.

Commands (JSON output):
  count FILE...                      print the counts of one or more files
  write --db DB FILE SECTION --domain D [--base IRI] [--update]
                                     write the rows of FILE into the knowledge base DB; SECTION is the
                                     document_section row that each passage of FILE cites; D is the
                                     kb_domain row of the meanings (kb/load_sources.py seed writes it)

rdflib reads the file into triples. Own code rebuilds from the blank-node triples:
  restrictions: owl:someValuesFrom, owl:allValuesFrom, owl:hasValue, owl:hasSelf, owl:cardinality,
                owl:minCardinality, owl:maxCardinality, the qualified forms of the three cardinalities
  class expressions: owl:unionOf, owl:intersectionOf, owl:complementOf, owl:oneOf
  axioms: rdfs:subClassOf, owl:equivalentClass, owl:disjointWith, rdfs:domain, rdfs:range, owl:inverseOf,
          rdfs:subPropertyOf, owl:equivalentProperty, owl:propertyDisjointWith, owl:disjointUnionOf, owl:hasKey,
          owl:propertyChainAxiom; the blank nodes of type owl:AllDisjointClasses, owl:AllDisjointProperties and
          owl:AllDifferent
  entities: a subject with a type of KINDS, a class of a class axiom, a property of owl:onProperty; a subject with the
            type owl:Thing, a class of the file or an IRI outside the RDF, RDFS, OWL and XSD vocabularies is an individual.
            A named subject without a kind gets no kb_entity row; its type facts and annotation facts stay, the view
            fact_unknown_term lists it, and counts() lists it in subjects_without_kind.
  types: one rdf:type fact per type of an entity or of a subject without a kind
  annotations: rdfs:label, rdfs:comment, skos:definition, obo:IAO_0000115
  meanings: one meaning per entity with a definition (skos:definition, obo:IAO_0000115 or rdfs:comment), with one
            definition for each language tag of the first of these predicates with a value (key definitions; a literal
            without a tag gets 'und') and the skos:example literals (key examples); an entity
            with an rdfs:label and no definition gets a meaning with the definition '' and its labels as forms; the
            load gives it the mark of the case definition_missing (kb/marks.py). write() compares the meanings with
            the current meanings of the knowledge base in the domain: a meaning with the definition '' of an entity
            with a current meaning with a definition gives its forms to that meaning and gets no row; a meaning with a
            definition closes each current meaning with the definition '' of its entity (valid_until) and takes its
            forms

Names: each IRI of a fact subject, a fact object and an entity ID goes through compact(): a prefixed name for a
namespace of ontology.NAMESPACES, obo or (in write) kb_namespace, else the full IRI. kb_entity.iri holds the full IRI.
Base: rdflib resolves a relative IRI against the xml:base or @base of the file, else against file:///FILE (FILE is the
file name), so an IRI holds no folder of the machine. write --base sets another base.

Locator: FILE:LINE. RDF/XML: the line of the top-level element of the owning named subject (lxml gives the line;
without lxml the expat parser of the standard library gives it). Turtle: the line of the subject statement.
A blank node takes the line of the named subject that owns it. A node without a line (a blank node without a named
owner, a subject that the line scan does not find) gets the locator FILE; counts() gives the count as 'unlocated'.
An ordered list (owl:propertyChainAxiom) becomes one node with the facts rdf:_1, rdf:_2, ... per member.
"""
import argparse
from collections import defaultdict
from datetime import date
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import quote, urljoin
import xml.parsers.expat

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology
import passages
from relational import identity

try:
    from lxml import etree
except ImportError:  # the standard library gives the same lines
    etree = None

OBO = 'http://purl.obolibrary.org/obo/'
IAO_DEFINITION = URIRef(OBO + 'IAO_0000115')
PREFIXES = dict(ontology.NAMESPACES, obo=OBO)
EXTENSIONS = {'.owl': 'xml', '.rdf': 'xml', '.xml': 'xml', '.ttl': 'turtle'}

RESTRICTION_VALUES = {
    'owl:someValuesFrom': OWL.someValuesFrom, 'owl:allValuesFrom': OWL.allValuesFrom, 'owl:hasValue': OWL.hasValue,
    'owl:hasSelf': OWL.hasSelf, 'owl:cardinality': OWL.cardinality, 'owl:minCardinality': OWL.minCardinality,
    'owl:maxCardinality': OWL.maxCardinality, 'owl:qualifiedCardinality': OWL.qualifiedCardinality,
    'owl:minQualifiedCardinality': OWL.minQualifiedCardinality,
    'owl:maxQualifiedCardinality': OWL.maxQualifiedCardinality}
CLASS_EXPRESSIONS = {'union': OWL.unionOf, 'intersection': OWL.intersectionOf, 'complement': OWL.complementOf,
                     'one_of': OWL.oneOf}
AXIOMS = (RDFS.subClassOf, OWL.equivalentClass, OWL.disjointWith, RDFS.domain, RDFS.range, OWL.inverseOf,
          RDFS.subPropertyOf, OWL.equivalentProperty, OWL.propertyDisjointWith, OWL.disjointUnionOf, OWL.hasKey,
          OWL.propertyChainAxiom)
ORDERED = (OWL.propertyChainAxiom,)
GROUP_AXIOMS = (OWL.AllDisjointClasses, OWL.AllDisjointProperties, OWL.AllDifferent)
ANNOTATIONS = (RDFS.label, RDFS.comment, SKOS.definition, IAO_DEFINITION)
DEFINITIONS = (SKOS.definition, IAO_DEFINITION, RDFS.comment)
KINDS = ((OWL.Class, 'class'), (RDFS.Class, 'class'), (OWL.ObjectProperty, 'object_property'),
         (OWL.DatatypeProperty, 'datatype_property'), (OWL.AnnotationProperty, 'annotation_property'),
         (RDFS.Datatype, 'datatype'), (SKOS.Concept, 'concept'), (OWL.NamedIndividual, 'individual'),
         (OWL.SymmetricProperty, 'object_property'), (OWL.TransitiveProperty, 'object_property'),
         (OWL.InverseFunctionalProperty, 'object_property'), (OWL.AsymmetricProperty, 'object_property'),
         (OWL.ReflexiveProperty, 'object_property'), (OWL.IrreflexiveProperty, 'object_property'),
         (RDF.Property, 'rdf_property'))
CLASS_ENDPOINTS = (RDFS.subClassOf, OWL.equivalentClass, OWL.disjointWith)
VOCABULARIES = (str(RDF), str(RDFS), str(OWL), str(XSD))


def compact(iri, prefixes=None):
    """Prefixed name for a known namespace (the longest namespace IRI wins), else the full IRI."""
    iri = str(iri)
    for prefix, base in sorted((prefixes or PREFIXES).items(), key=lambda item: (-len(item[1]), item[0])):
        local = iri[len(base):]
        if iri.startswith(base) and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', local) and not local.endswith('.'):
            return f'{prefix}:{local}'
    return iri


def _format(path):
    return EXTENSIONS.get(Path(path).suffix.lower(), 'xml')


def default_base(path):
    """Base IRI of a file without xml:base or @base: file:///FILE, with no folder of the machine."""
    return 'file:///' + quote(Path(path).name)


def read_graph(path, base=None):
    """Return (graph, format). A file that fails in the format of its suffix gets the other format."""
    first = _format(path)
    for fmt in (first, 'turtle' if first == 'xml' else 'xml'):
        graph = Graph()
        try:
            graph.parse(str(path), format=fmt, publicID=base or default_base(path))
            return graph, fmt
        except Exception as error:  # rdflib raises many parser errors
            last = error
    raise ValueError(f'{path}: neither RDF/XML nor Turtle ({last})')


# ---------------------------------------------------------------- lines

RDF_NS = str(RDF)
XML_NS = 'http://www.w3.org/XML/1998/namespace'


def _xml_elements(path, document_base=None):
    """List of (depth, base, about, id, line) per element. lxml gives the line; expat is the fallback."""
    rows = []
    document_base = document_base or default_base(path)
    if etree is not None:
        def walk(element, depth, base):
            base = urljoin(base, element.get('{%s}base' % XML_NS, ''))
            rows.append((depth, base, element.get('{%s}about' % RDF_NS), element.get('{%s}ID' % RDF_NS),
                         element.sourceline))
            for child in element:
                if isinstance(child.tag, str):
                    walk(child, depth + 1, base)
        walk(etree.parse(str(path)).getroot(), 0, document_base)
        return rows
    parser = xml.parsers.expat.ParserCreate(namespace_separator=' ')
    stack = []

    def start(name, attrs):
        base = urljoin(stack[-1] if stack else document_base, attrs.get(XML_NS + ' base', ''))
        stack.append(base)
        rows.append((len(stack) - 1, base, attrs.get(RDF_NS + ' about'), attrs.get(RDF_NS + ' ID'),
                     parser.CurrentLineNumber))
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: stack.pop()
    parser.Parse(Path(path).read_bytes(), True)
    return rows


def xml_lines(path, document_base=None):
    """IRI to line. A top-level element (child of rdf:RDF) wins over a nested element. A relative IRI resolves against
    the xml:base of the element, else against document_base (the base that read_graph gives rdflib)."""
    document_base = document_base or default_base(path)
    top, nested = {}, {}
    for depth, base, about, rid, line in _xml_elements(path, document_base):
        if depth == 0:
            continue
        if about is not None:
            iri = urljoin(base, about)
        elif rid is not None:
            iri = urljoin(base, '#' + rid)
        else:
            continue
        (top if depth == 1 else nested).setdefault(iri, line)
    return {**nested, **top}


def turtle_lines(path, graph):
    """IRI to the line of the first statement that starts with the subject. A subject can use the empty prefix."""
    starts = {}
    for number, text in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        match = re.match(r'(<[^>]*>|[^\s#;,.\[\]()]*:[^\s;,.\[\]()]*)(?=\s|$)', text)
        if match:
            starts.setdefault(match.group(1), number)
    prefixes = {str(iri): prefix for prefix, iri in graph.namespaces()}
    lines = {}
    for subject in set(graph.subjects()):
        if not isinstance(subject, URIRef):
            continue
        iri = str(subject)
        forms = ['<' + iri + '>']
        for base, prefix in prefixes.items():
            if iri.startswith(base):
                forms.append(f'{prefix}:{iri[len(base):]}')
        found = [starts[f] for f in forms if f in starts]
        if found:
            lines[iri] = min(found)
    return lines


# ---------------------------------------------------------------- parse

class Parsed:
    """Result of one file: entities, expressions, facts, definitions and counts."""

    def __init__(self, path, prefixes=None, base=None):
        self.path = Path(path)
        self.name = self.path.name
        self.prefixes = dict(PREFIXES, **(prefixes or {}))
        self.graph, self.format = read_graph(path, base)
        self.lines = xml_lines(path, base) if self.format == 'xml' else turtle_lines(path, self.graph)
        self.entities = {}      # iri -> kind
        self.expressions = []   # dicts: id, kind, detail, owner, line
        self.facts = {}         # fact key -> dict
        self.definitions = {}   # iri -> (text, language)
        self.language_definitions = {}  # iri -> [{'@value': text, '@language': tag}], one value per language
        self.examples = {}      # iri -> [{'@value': text, '@language': tag}] of skos:example
        self.labels = defaultdict(list)  # iri -> [(text, language)]
        self.without_kind = set()  # IRIs of the named subjects without a kind (see _entities)
        self.memo = {}
        self.parents = {}
        self._parents()
        self._entities()
        self._expressions()
        self._axioms()
        self._annotations()

    # -- helpers
    def _parents(self):
        for s, p, o in sorted(self.graph, key=lambda t: (str(t[0]), str(t[1]), str(t[2]))):
            if isinstance(o, BNode) and isinstance(s, (URIRef, BNode)):
                self.parents.setdefault(o, s)

    def owner(self, node):
        """Named subject that owns a node, or None."""
        seen = set()
        while isinstance(node, BNode) and node not in seen:
            seen.add(node)
            node = self.parents.get(node)
        return str(node) if isinstance(node, URIRef) else None

    def line(self, node):
        """Line of a node, or None when the node has no line."""
        return self.lines.get(self.owner(node) if isinstance(node, BNode) else str(node))

    def term_name(self, iri):
        """Text of an IRI in a fact or an entity ID: a prefixed name for a known namespace, else the full IRI."""
        return compact(iri, self.prefixes)

    def members(self, head):
        items, seen = [], set()
        while head != RDF.nil and head not in seen:
            seen.add(head)
            first = self.graph.value(head, RDF.first)
            if first is None:
                break
            items.append(first)
            head = self.graph.value(head, RDF.rest)
            if head is None:
                break
        return items

    def is_list(self, node):
        return isinstance(node, BNode) and (node, RDF.first, None) in self.graph

    def key(self, node, stack=()):
        """Identity text of a node. A blank node takes a structural identity."""
        if isinstance(node, URIRef):
            return self.term_name(node)
        if isinstance(node, Literal):
            return json.dumps([str(node), str(node.datatype) if node.datatype else None, node.language])
        if node in self.memo:
            return self.memo[node]
        if node in stack:
            return identity('expr-cycle', str(node))
        stack = stack + (node,)
        if self.is_list(node):
            self.memo[node] = identity('list', [self.key(m, stack) for m in self.members(node)])
            return self.memo[node]
        parts = []
        for p, o in self.graph.predicate_objects(node):
            if p in (RDF.first, RDF.rest):
                continue
            if self.is_list(o):
                value = [self.key(m, stack) for m in self.members(o)]
                if p in (OWL.unionOf, OWL.intersectionOf, OWL.oneOf):
                    value = sorted(value)
            elif o == RDF.nil:
                value = []
            else:
                value = self.key(o, stack)
            parts.append([str(p), value])
        self.memo[node] = identity('expr', sorted(parts, key=json.dumps))
        return self.memo[node]

    def add_fact(self, subject, predicate, obj, owner_node, kind='entity', datatype=None, language=None):
        key = (subject, predicate, obj, kind, datatype, language)
        if key not in self.facts:
            self.facts[key] = dict(subject=subject, predicate=predicate, object=obj, object_kind=kind,
                                   datatype=datatype, language=language, line=self.line(owner_node))

    def term(self, node):
        """(text, kind, datatype, language) of an object."""
        if isinstance(node, Literal):
            return str(node), 'literal', (compact(node.datatype) if node.datatype else None), node.language
        return self.key(node), 'entity', None, None

    # -- entities
    def _entities(self):
        graph = self.graph
        subjects = [s for s in sorted(set(graph.subjects()), key=str)
                    if isinstance(s, URIRef) and (s, RDF.type, OWL.Ontology) not in graph]
        for subject in subjects:
            types = set(graph.objects(subject, RDF.type))
            kind = next((kind for rdf_class, kind in KINDS if rdf_class in types), None)
            if kind is not None:
                self.entities[str(subject)] = kind
        for predicate in CLASS_ENDPOINTS:
            for s, o in graph.subject_objects(predicate):
                for node in (s, o):
                    if isinstance(node, URIRef) and str(node) not in self.entities and str(node) != str(OWL.Thing):
                        self.entities[str(node)] = 'class'
        for prop in graph.objects(None, OWL.onProperty):
            if isinstance(prop, URIRef) and str(prop) not in self.entities:
                self.entities[str(prop)] = 'object_property'
        # A subject with the type owl:Thing, a class of the file or an IRI outside VOCABULARIES is an individual. Another
        # subject has no kind: it gets no kb_entity row, but its type facts and annotation facts stay, so the view
        # fact_unknown_term lists it, and counts() lists it in subjects_without_kind.
        for subject in subjects:
            if str(subject) in self.entities:
                continue
            if any(isinstance(t, URIRef) and (t == OWL.Thing or self.entities.get(str(t)) == 'class'
                                              or not str(t).startswith(VOCABULARIES))
                   for t in graph.objects(subject, RDF.type)):
                self.entities[str(subject)] = 'individual'
            else:
                self.without_kind.add(str(subject))
        for subject in subjects:
            if str(subject) in self.entities or str(subject) in self.without_kind:
                for rdf_class in sorted(graph.objects(subject, RDF.type), key=str):
                    if isinstance(rdf_class, URIRef):
                        self.add_fact(self.term_name(subject), 'rdf:type', self.term_name(rdf_class), subject)

    # -- expressions
    def _expressions(self):
        graph = self.graph
        nodes = {}
        for node in set(graph.subjects(RDF.type, OWL.Restriction)) | set(graph.subjects(OWL.onProperty, None)):
            nodes[node] = ('restriction', None)
        for kind, predicate in CLASS_EXPRESSIONS.items():
            for node in graph.subjects(predicate, None):
                nodes.setdefault(node, (kind, predicate))
        for node in sorted(nodes, key=lambda n: (self.owner(n) or '', self.key(n))):
            kind, predicate = nodes[node]
            self.expressions.append(dict(id=self.key(node), kind=kind, node=node, line=self.line(node),
                                         owner=self.owner(node)))
            if isinstance(node, URIRef) and predicate is not None:
                self.emit_named(node, predicate)
            self.emit(node)

    def emit_named(self, node, predicate):
        """Facts of a class expression predicate on a named subject, and of the blank nodes below it."""
        for o in self.graph.objects(node, predicate):
            for item in (self.members(o) if self.is_list(o) else [o]):
                if item == RDF.nil:
                    continue
                text, kind, datatype, language = self.term(item)
                self.add_fact(self.term_name(node), compact(predicate), text, node, kind, datatype, language)
                self.emit(item)

    def emit(self, node, seen=None):
        """Facts of a blank node, and of the blank nodes below it."""
        seen = seen if seen is not None else set()
        if not isinstance(node, BNode) or node in seen:
            return
        seen.add(node)
        subject = self.key(node)
        for p, o in sorted(self.graph.predicate_objects(node), key=lambda t: (str(t[0]), str(t[1]))):
            if p in (RDF.first, RDF.rest):
                continue
            predicate = self.term_name(p)
            objects = self.members(o) if self.is_list(o) else [o]
            for item in objects:
                if item == RDF.nil:
                    continue
                text, kind, datatype, language = self.term(item)
                self.add_fact(subject, predicate, text, node, kind, datatype, language)
                self.emit(item, seen)

    # -- axioms and annotations
    def _axioms(self):
        for predicate in AXIOMS:
            for s, o in self.graph.subject_objects(predicate):
                if isinstance(s, BNode) and not self.owner(s):
                    continue
                if isinstance(o, Literal):
                    continue
                if isinstance(s, URIRef) and (s, RDF.type, OWL.Ontology) in self.graph:
                    continue
                if self.is_list(o) and predicate in ORDERED:
                    self.add_fact(self.key(s), compact(predicate), self.key(o), s)
                    for number, item in enumerate(self.members(o), 1):
                        text, kind, datatype, language = self.term(item)
                        self.add_fact(self.key(o), f'rdf:_{number}', text, s, kind, datatype, language)
                        self.emit(item)
                elif self.is_list(o):
                    for item in self.members(o):
                        text, kind, datatype, language = self.term(item)
                        self.add_fact(self.key(s), compact(predicate), text, s, kind, datatype, language)
                        self.emit(item)
                else:
                    self.add_fact(self.key(s), compact(predicate), self.key(o), s)
                    self.emit(o)
                self.emit(s)
        for group in GROUP_AXIOMS:
            for node in self.graph.subjects(RDF.type, group):
                if isinstance(node, BNode):
                    self.emit(node)

    def _annotations(self):
        for predicate in ANNOTATIONS:
            for s, o in self.graph.subject_objects(predicate):
                if not (isinstance(s, URIRef) and isinstance(o, Literal)) or (
                        str(s) not in self.entities and str(s) not in self.without_kind):
                    continue
                text, kind, datatype, language = self.term(o)
                self.add_fact(self.term_name(s), compact(predicate), text, s, kind, datatype, language)
        for iri in self.entities:
            subject = URIRef(iri)
            labels = sorted((str(o), o.language or 'en') for o in self.graph.objects(subject, RDFS.label)
                            if isinstance(o, Literal))
            self.labels[iri] = labels
            for predicate in DEFINITIONS:
                texts = sorted((o for o in self.graph.objects(subject, predicate) if isinstance(o, Literal)),
                               key=lambda o: ((o.language or 'en') != 'en', str(o)))
                if texts:
                    self.definitions[iri] = (str(texts[0]), texts[0].language or 'en')
                    # One definition for each language (SKOS Primer section 2.4): the first text of the sort order of
                    # each tag. The text of self.definitions comes first. A literal without a tag gets 'und'.
                    values = {}
                    for o in texts:
                        if str(o):
                            values.setdefault(o.language or ontology.UNDETERMINED, str(o))
                    self.language_definitions[iri] = [{'@value': text, '@language': tag} for tag, text in values.items()]
                    break
            examples = sorted({(str(o), o.language or ontology.UNDETERMINED) for o in self.graph.objects(subject, SKOS.example)
                               if isinstance(o, Literal) and str(o)})
            if examples:
                self.examples[iri] = [{'@value': text, '@language': tag} for text, tag in examples]

    # -- counts
    def counts(self):
        kinds = defaultdict(int)
        for e in self.expressions:
            kinds[e['kind']] += 1
        restrictions = kinds.get('restriction', 0)
        used = {f['predicate'] for f in self.facts.values()} | {'rdf:first', 'rdf:rest'}
        unused = defaultdict(int)
        for _, p, _ in self.graph:
            if self.term_name(p) not in used:
                unused[self.term_name(p)] += 1
        return dict(file=self.name, format=self.format, triples=len(self.graph), restrictions=restrictions,
                    class_expressions=sum(kinds.values()) - restrictions, by_kind=dict(sorted(kinds.items())),
                    entities=len(self.entities), facts=len(self.facts),
                    unlocated=sum(1 for f in self.facts.values() if f['line'] is None),
                    unused_predicates=dict(sorted(unused.items())),
                    subjects_without_kind=sorted(self.without_kind))


def count(path):
    return Parsed(path).counts()


# ---------------------------------------------------------------- write

def locator(name, line):
    """FILE:LINE, or FILE for a node without a line."""
    return name if line is None else f'{name}:{line}'


def records(parsed, section_id, domain_id=ontology.GENERAL):
    """Load records for kb/ontology.py load()."""
    passages = {}

    def passage(line):
        loc = locator(parsed.name, line)
        pid = identity('psg', section_id, loc)
        passages.setdefault(pid, dict(passage_id=pid, section_id=section_id, ordinal=0, locator=loc))
        return pid

    entities = [dict(entity_id=parsed.term_name(iri), iri=iri, kind=kind) for iri, kind in sorted(parsed.entities.items())]
    facts = []
    for f in sorted(parsed.facts.values(), key=lambda f: (f['line'] or 0, f['subject'], f['predicate'], f['object'])):
        row = dict(triple=[f['subject'], f['predicate'], f['object']], passage_id=passage(f['line']))
        if f['object_kind'] != 'entity':
            row['object_kind'] = f['object_kind']
        if f['datatype']:
            row['datatype'] = f['datatype']
        if f['language']:
            row['language'] = f['language']
        facts.append(row)
    meanings, forms = [], []
    # An entity with a label and no definition gets a meaning with the definition ''. The labels stay as forms. The
    # load marks the meaning (kb/marks.py), and closure lists it in marked_meaning until a source defines it.
    labelled = {iri: (None, None) for iri, labels in parsed.labels.items() if labels and iri not in parsed.definitions}
    for iri, (text, _) in sorted({**parsed.definitions, **labelled}.items()):
        entity = parsed.term_name(iri)
        mid = identity('mean', entity, domain_id, text or '')
        line = parsed.lines.get(iri)
        meaning = dict(meaning_id=mid, entity_id=entity, domain_id=domain_id, definition=text or '',
                       definitions=parsed.language_definitions.get(iri, []), authority='domain_passage',
                       passage_id=passage(line))
        if parsed.examples.get(iri):
            meaning['examples'] = parsed.examples[iri]
        meanings.append(meaning)
        canonical_languages = set()
        for label, language in sorted(set(parsed.labels[iri]), key=lambda item: (item[1], item[0])):
            form_type = ontology._form_type(label, language in canonical_languages)
            if form_type == 'canonical':
                canonical_languages.add(language)
            forms.append(dict(meaning_id=mid, written_form=label, language=language, passage_id=passage(line),
                              form_type=form_type))
    return dict(namespaces={'obo': OBO}, passages=list(passages.values()), entities=entities, meanings=meanings,
                forms=forms, facts=facts)


def _as_of(db_path):
    """As-of date of the merge of the meanings without definition: the key as_of of the checks.json of the KB folder of db_path, else
    the date of today."""
    return passages.checks_as_of(passages.kb_checks(db_path)) or date.today().isoformat()


def _merge_empty_definitions(db, data, domain_id, as_of):
    """Compare the new meanings of data with the meanings of db that are current at as_of in domain_id.

    A meaning without definition: a meaning with no item in the column definitions and the definition '' (the rule
    of the view entity_definition). A meaning with a definition: any other meaning.
    A new meaning without definition of an entity with a current meaning with a definition gets no row: its forms go
    to each current meaning with a definition of the entity. A new meaning with a definition takes the forms of each
    current meaning without definition of its entity, and that meaning gets valid_until = as_of. A form that a meaning holds already stays as it is; a second
    canonical form of one language becomes a synonym."""
    ontology.use_as_of(db, as_of)
    current = defaultdict(list)
    for mid, entity, empty in db.execute('SELECT meaning_id,entity_id,json_array_length(definitions)=0 AND definition=\'\' FROM current_meaning '
                                         'WHERE domain_id=? ORDER BY meaning_id', (domain_id,)):
        current[entity].append((mid, bool(empty)))

    def attach(mid, labels):
        held = {r[0] for r in db.execute('SELECT form_id FROM kb_meaning_form WHERE meaning_id=?', (mid,))}
        canonical = {r[0] for r in db.execute("SELECT f.language FROM kb_meaning_form mf JOIN kb_lexical_form f "
                                              "USING(form_id) WHERE mf.meaning_id=? AND mf.form_type='canonical'", (mid,))}
        for f in data['forms']:
            if f['meaning_id'] == mid:
                held.add(ontology.form_id(f['written_form'], f['language']))
                if f['form_type'] == 'canonical':
                    canonical.add(f['language'])
        for written, language, passage_id in labels:
            if ontology.form_id(written, language) in held:
                continue
            held.add(ontology.form_id(written, language))
            form_type = ontology._form_type(written, language in canonical)
            if form_type == 'canonical':
                canonical.add(language)
            data['forms'].append(dict(meaning_id=mid, written_form=written, language=language, passage_id=passage_id,
                                      form_type=form_type))

    kept, closed = [], []
    for m in data['meanings']:
        stored = current.get(m['entity_id'], [])
        if not m['definitions']:
            defined = [mid for mid, empty in stored if not empty]
            if defined:
                labels = [(f['written_form'], f['language'], f['passage_id']) for f in data['forms']
                          if f['meaning_id'] == m['meaning_id']]
                data['forms'] = [f for f in data['forms'] if f['meaning_id'] != m['meaning_id']]
                for mid in defined:
                    attach(mid, labels)
                continue
        else:
            for mid, empty in stored:
                if empty and mid not in closed:
                    attach(m['meaning_id'], db.execute(
                        'SELECT f.written_form,f.language,mf.passage_id FROM kb_meaning_form mf JOIN kb_lexical_form f '
                        'USING(form_id) WHERE mf.meaning_id=? ORDER BY f.language,f.written_form', (mid,)).fetchall())
                    closed.append(mid)
        kept.append(m)
    for mid in closed:
        cursor = db.execute(f'SELECT {",".join(ontology.content_columns(db, "kb_meaning"))} FROM kb_meaning '
                            'WHERE meaning_id=?', (mid,))
        row = dict(zip([c[0] for c in cursor.description], cursor.fetchone()))
        for key in ('definitions', 'examples'):
            row[key] = json.loads(row[key])
        kept.append(dict(row, valid_until=as_of))
    data['meanings'] = kept


def write(db_path, source_path, section_id, domain_id=ontology.GENERAL, base=None, update=False):
    """Write the rows of one source file into the knowledge base at db_path. Return the inserted row counts.

    A fact or a meaning that the knowledge base holds keeps its stored passage: write skips it, and skips the forms of
    a skipped meaning. A meaning that the knowledge base holds takes the definitions and examples of the file in the
    languages and values that it does not hold (ontology.merge_meaning_values); the result counts these meanings under
    meanings_with_new_values. _merge_empty_definitions compares the meanings without definition and the meanings with a
    definition with the current meanings of the knowledge base. update=True lets the load change existing rows. The prefixes of kb_namespace name the IRIs
    (see compact)."""
    db = ontology.open_db(db_path, 'update' if update else 'load')
    try:
        if not db.execute('SELECT 1 FROM document_section WHERE section_id=?', (section_id,)).fetchone():
            raise ValueError(f'no document_section {section_id}: write the section row before the import')
        if not db.execute('SELECT 1 FROM kb_domain WHERE domain_id=?', (domain_id,)).fetchone():
            raise ValueError(f'no kb_domain {domain_id}: write the domain row before the import '
                             '(kb/load_sources.py seed --domain)')
        ontology.create(db)
        parsed = Parsed(source_path, dict(db.execute('SELECT prefix,iri FROM kb_namespace')), base)
        data = records(parsed, section_id, domain_id)
        stored = {r[0] for r in db.execute('SELECT fact_id FROM kb_fact')}
        from reasoning import fact_id
        data['facts'] = [f for f in data['facts'] if fact_id(
            *f['triple'], f.get('object_kind', 'entity'), f.get('datatype'), f.get('language')) not in stored]
        meanings = {r[0] for r in db.execute('SELECT meaning_id FROM kb_meaning')}
        held = [m for m in data['meanings'] if m['meaning_id'] in meanings]
        data['meanings'] = [m for m in data['meanings'] if m['meaning_id'] not in meanings]
        data['forms'] = [f for f in data['forms'] if f['meaning_id'] not in meanings]
        _merge_empty_definitions(db, data, domain_id, _as_of(db_path))
        cited ={r['passage_id'] for key in ('facts', 'meanings', 'forms') for r in data[key]}
        data['passages'] = [p for p in data['passages'] if p['passage_id'] in cited]
        result = ontology.load(db, data)
        with db:
            db.execute('BEGIN IMMEDIATE')
            languages = sum(ontology.merge_meaning_values(db, m) for m in held)
    finally:
        db.close()
    return dict(result, counts=parsed.counts(), meanings_with_new_values=languages)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    c = sub.add_parser('count')
    c.add_argument('files', nargs='+')
    w = sub.add_parser('write')
    w.add_argument('--db', required=True, help='database file made by kb/ontology.py init')
    w.add_argument('--update', action='store_true', help='change existing rows; default: insert new rows only')
    w.add_argument('file')
    w.add_argument('section')
    w.add_argument('--domain', required=True, help='kb_domain row of the meanings')
    w.add_argument('--base', help='base IRI of a file without xml:base or @base (default file:///FILE)')
    args = parser.parse_args(argv)
    if args.command == 'count':
        out = [count(f) for f in args.files]
    else:
        out = write(args.db, args.file, args.section, args.domain, args.base, args.update)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()

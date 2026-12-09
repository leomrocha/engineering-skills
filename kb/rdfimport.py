"""RDF import: read an RDF/XML or Turtle file and write kb_ rows that cite a src_source_passage row.

Commands (JSON output):
  count FILE...                      print the counts of one or more files
  write DB FILE SECTION [--domain D] write the rows of FILE into the knowledge base DB; SECTION is the
                                     document_section row that each passage of FILE cites

rdflib reads the file into triples. Own code rebuilds from the blank-node triples:
  restrictions: owl:someValuesFrom, owl:allValuesFrom, owl:hasValue, owl:hasSelf, owl:cardinality,
                owl:minCardinality, owl:maxCardinality, the qualified forms of the three cardinalities
  class expressions: owl:unionOf, owl:intersectionOf, owl:complementOf, owl:oneOf
  axioms: rdfs:subClassOf, owl:equivalentClass, owl:disjointWith, rdfs:domain, rdfs:range, owl:inverseOf,
          rdfs:subPropertyOf
  annotations: rdfs:label, rdfs:comment, skos:definition, obo:IAO_0000115

Locator: FILE:LINE. RDF/XML: the line of the top-level element of the owning named subject (lxml gives the line;
without lxml the expat parser of the standard library gives it). Turtle: the line of the subject statement.
A blank node takes the line of the named subject that owns it.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urljoin
import xml.parsers.expat

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology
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
          RDFS.subPropertyOf)
ANNOTATIONS = (RDFS.label, RDFS.comment, SKOS.definition, IAO_DEFINITION)
DEFINITIONS = (SKOS.definition, IAO_DEFINITION, RDFS.comment)
KINDS = ((OWL.Class, 'class'), (RDFS.Class, 'class'), (OWL.ObjectProperty, 'object_property'),
         (OWL.DatatypeProperty, 'datatype_property'), (OWL.AnnotationProperty, 'annotation_property'),
         (RDFS.Datatype, 'datatype'), (SKOS.Concept, 'concept'), (OWL.NamedIndividual, 'individual'))
CLASS_ENDPOINTS = (RDFS.subClassOf, OWL.equivalentClass, OWL.disjointWith)


def compact(iri):
    """Prefixed name for a known namespace, else the full IRI."""
    iri = str(iri)
    for prefix, base in PREFIXES.items():
        local = iri[len(base):]
        if iri.startswith(base) and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', local) and not local.endswith('.'):
            return f'{prefix}:{local}'
    return iri


def _format(path):
    return EXTENSIONS.get(Path(path).suffix.lower(), 'xml')


def read_graph(path):
    """Return (graph, format). A file that fails in the format of its suffix gets the other format."""
    first = _format(path)
    for fmt in (first, 'turtle' if first == 'xml' else 'xml'):
        graph = Graph()
        try:
            graph.parse(str(path), format=fmt)
            return graph, fmt
        except Exception as error:  # rdflib raises many parser errors
            last = error
    raise ValueError(f'{path}: neither RDF/XML nor Turtle ({last})')


# ---------------------------------------------------------------- lines

RDF_NS = str(RDF)
XML_NS = 'http://www.w3.org/XML/1998/namespace'


def _xml_elements(path):
    """List of (depth, base, about, id, line) per element. lxml gives the line; expat is the fallback."""
    rows = []
    if etree is not None:
        def walk(element, depth, base):
            base = element.get('{%s}base' % XML_NS, base)
            rows.append((depth, base, element.get('{%s}about' % RDF_NS), element.get('{%s}ID' % RDF_NS),
                         element.sourceline))
            for child in element:
                if isinstance(child.tag, str):
                    walk(child, depth + 1, base)
        walk(etree.parse(str(path)).getroot(), 0, '')
        return rows
    parser = xml.parsers.expat.ParserCreate(namespace_separator=' ')
    stack = []

    def start(name, attrs):
        base = attrs.get(XML_NS + ' base', stack[-1] if stack else '')
        stack.append(base)
        rows.append((len(stack) - 1, base, attrs.get(RDF_NS + ' about'), attrs.get(RDF_NS + ' ID'),
                     parser.CurrentLineNumber))
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: stack.pop()
    parser.Parse(Path(path).read_bytes(), True)
    return rows


def xml_lines(path):
    """IRI to line. A top-level element (child of rdf:RDF) wins over a nested element."""
    top, nested = {}, {}
    for depth, base, about, rid, line in _xml_elements(path):
        if depth == 0:
            continue
        if about is not None:
            iri = urljoin(base, about) if base else about
        elif rid is not None:
            iri = (base or '') + '#' + rid
        else:
            continue
        (top if depth == 1 else nested).setdefault(iri, line)
    return {**nested, **top}


def turtle_lines(path, graph):
    """IRI to the line of the first statement that starts with the subject."""
    starts = {}
    for number, text in enumerate(Path(path).read_text(encoding='utf-8').splitlines(), 1):
        match = re.match(r'(<[^>]*>|[^\s#;,.\[\]()]+:[^\s;,.\[\]()]*)\s', text)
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

    def __init__(self, path):
        self.path = Path(path)
        self.name = self.path.name
        self.graph, self.format = read_graph(path)
        self.lines = xml_lines(path) if self.format == 'xml' else turtle_lines(path, self.graph)
        self.entities = {}      # iri -> kind
        self.expressions = []   # dicts: id, kind, detail, owner, line
        self.facts = {}         # fact key -> dict
        self.definitions = {}   # iri -> (text, language)
        self.labels = defaultdict(list)  # iri -> [(text, language)]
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
        return self.lines.get(self.owner(node) if isinstance(node, BNode) else str(node), 1)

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
            return str(node)
        if isinstance(node, Literal):
            return json.dumps([str(node), str(node.datatype) if node.datatype else None, node.language])
        if node in self.memo:
            return self.memo[node]
        if node in stack:
            return identity('expr-cycle', str(node))
        stack = stack + (node,)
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
        for subject in sorted(set(graph.subjects()), key=str):
            if not isinstance(subject, URIRef) or (subject, RDF.type, OWL.Ontology) in graph:
                continue
            types = set(graph.objects(subject, RDF.type))
            for rdf_class, kind in KINDS:
                if rdf_class in types:
                    self.entities[str(subject)] = kind
                    self.add_fact(str(subject), 'rdf:type', compact(rdf_class), subject)
                    break
        for predicate in CLASS_ENDPOINTS:
            for s, o in graph.subject_objects(predicate):
                for node in (s, o):
                    if isinstance(node, URIRef) and str(node) not in self.entities and str(node) != str(OWL.Thing):
                        self.entities[str(node)] = 'class'
        for prop in graph.objects(None, OWL.onProperty):
            if isinstance(prop, URIRef) and str(prop) not in self.entities:
                self.entities[str(prop)] = 'object_property'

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
            self.emit(node)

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
            predicate = compact(p)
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
                self.add_fact(self.key(s), compact(predicate), self.key(o), s)
                self.emit(s)
                self.emit(o)

    def _annotations(self):
        for predicate in ANNOTATIONS:
            for s, o in self.graph.subject_objects(predicate):
                if not (isinstance(s, URIRef) and isinstance(o, Literal)) or str(s) not in self.entities:
                    continue
                text, kind, datatype, language = self.term(o)
                self.add_fact(str(s), compact(predicate), text, s, kind, datatype, language)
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
                    break

    # -- counts
    def counts(self):
        kinds = defaultdict(int)
        for e in self.expressions:
            kinds[e['kind']] += 1
        restrictions = kinds.get('restriction', 0)
        return dict(file=self.name, format=self.format, triples=len(self.graph), restrictions=restrictions,
                    class_expressions=sum(kinds.values()) - restrictions, by_kind=dict(sorted(kinds.items())),
                    entities=len(self.entities), facts=len(self.facts))


def count(path):
    return Parsed(path).counts()


# ---------------------------------------------------------------- write

def locator(name, line):
    return f'{name}:{line}'


def records(parsed, section_id, domain_id=ontology.GENERAL):
    """Load records for kb/ontology.py load()."""
    passages = {}

    def passage(line):
        loc = locator(parsed.name, line)
        pid = identity('psg', section_id, loc)
        passages.setdefault(pid, dict(passage_id=pid, section_id=section_id, ordinal=0, locator=loc))
        return pid

    entities = [dict(entity_id=iri, iri=iri, kind=kind) for iri, kind in sorted(parsed.entities.items())]
    facts = []
    for f in sorted(parsed.facts.values(), key=lambda f: (f['line'], f['subject'], f['predicate'], f['object'])):
        row = dict(triple=[f['subject'], f['predicate'], f['object']], passage_id=passage(f['line']))
        if f['object_kind'] != 'entity':
            row['object_kind'] = f['object_kind']
        if f['datatype']:
            row['datatype'] = f['datatype']
        if f['language']:
            row['language'] = f['language']
        facts.append(row)
    meanings, forms = [], []
    for iri, (text, _) in sorted(parsed.definitions.items()):
        mid = identity('mean', iri, domain_id, text)
        line = parsed.lines.get(iri, 1)
        meanings.append(dict(meaning_id=mid, entity_id=iri, domain_id=domain_id, definition=text,
                             authority='domain_passage', passage_id=passage(line)))
        seen = set()
        for number, (label, language) in enumerate(parsed.labels[iri]):
            if (label, language) in seen:
                continue
            seen.add((label, language))
            forms.append(dict(meaning_id=mid, written_form=label, language=language, passage_id=passage(line),
                              form_type='canonical' if number == 0 else 'synonym'))
    return dict(namespaces={'obo': OBO}, passages=list(passages.values()), entities=entities, meanings=meanings,
                forms=forms, facts=facts)


def write(db_path, source_path, section_id, domain_id=ontology.GENERAL):
    """Write the rows of one source file into the knowledge base at db_path. Return the inserted row counts."""
    parsed = Parsed(source_path)
    data = records(parsed, section_id, domain_id)
    db = sqlite3.connect(str(db_path))
    try:
        if not db.execute('SELECT 1 FROM document_section WHERE section_id=?', (section_id,)).fetchone():
            raise ValueError(f'no document_section {section_id}: write the section row before the import')
        ontology.create(db)
        stored = {r[0]: r[1] for r in db.execute('SELECT fact_id,passage_id FROM kb_fact')}
        from reasoning import fact_id
        data['facts'] = [f for f in data['facts'] if fact_id(
            *f['triple'], f.get('object_kind', 'entity'), f.get('datatype'), f.get('language')) not in stored]
        result = ontology.load(db, data)
    finally:
        db.close()
    return dict(result, counts=parsed.counts())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    c = sub.add_parser('count')
    c.add_argument('files', nargs='+')
    w = sub.add_parser('write')
    w.add_argument('db')
    w.add_argument('file')
    w.add_argument('section')
    w.add_argument('--domain', default=ontology.GENERAL)
    args = parser.parse_args(argv)
    if args.command == 'count':
        out = [count(f) for f in args.files]
    else:
        out = write(args.db, args.file, args.section, args.domain)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()

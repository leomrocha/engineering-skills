"""RDF import: read an RDF/XML, N-Triples or Turtle file and write kb_ rows that cite a src_source_passage row.

Commands (JSON output):
  count FILE...                      print the counts of one or more files
  write --db DB FILE SECTION --domain D [--base IRI] [--update] [--language TAG]
                                     write the rows of FILE into the knowledge base DB; SECTION is the
                                     document_section row that each passage of FILE cites; D is the
                                     kb_domain row of the meanings (kb/load_sources.py seed writes it);
                                     TAG is the language of the source (section Language)
  add --db DB FILE SECTION --run RUN --domain D [--predicate IRI=TYPE]... [--language TAG] [--name-facts] [--dry-run]
                                     add names (forms) or facts of chosen predicates of FILE to the entities that DB
                                     holds; default predicates: skos:prefLabel, skos:altLabel, skos:hiddenLabel
                                     (function add). write reads none of these predicates. --mappings writes one
                                     fact per SSSOM mapping node without a mapping set, with the published predicate.
  remove-added --db DB RUN           remove the records of one run of add

rdflib reads the file into triples. Formats: RDF/XML (.owl, .rdf, .xml), N-Triples (.nt), Turtle (.ttl). A file that
fails in the format of its suffix gets the other formats (read_store). An .nt file gets the format nt only: a fallback
to Turtle would load the whole file into memory. The N-Triples reader skips a byte order mark at the start of the file,
and a parse error names FILE:LINE.
Streaming: an N-Triples file streams through the W3CNTriplesParser of rdflib with a sink, and an RDF/XML file streams
through the SAX parser of rdflib with a store that receives each triple. Each triple goes to the table triple of a
TripleStore: a private temporary SQLite database that SQLite deletes when the store closes. The primary key of the table
starts with the subject, so the table groups the triples by subject; the key also removes duplicate triples. The key
holds the language tag in lowercase (RDF 1.1 compares language tags with no regard to case), and the store keeps the
tag of the first triple, as an rdflib Graph does. The subject lines go to the table subject_line of the same database.
write_rdfxml writes the RDF/XML text of a TripleStore one subject at a time. A Turtle file loads whole into one rdflib Graph: the Turtle
parser of rdflib has no streaming mode, and the machine provides the memory for the file. Parsed reads the TripleStore
and the Graph through the same methods, so the three formats of one graph give equal records.
Own code rebuilds from the blank-node triples:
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
            definition for each language tag of the first of these predicates with a value (key definitions; the
            tag of a literal follows section Language) and the skos:example literals (key examples); an entity
            with an rdfs:label and no definition gets a meaning with the definition '' and its labels as forms; the
            load gives it the mark of the case definition_missing (kb/marks.py). write() compares the meanings with
            the current meanings of the knowledge base in the domain: a meaning with the definition '' of an entity
            with a current meaning with a definition gives its forms to that meaning and gets no row; a meaning with a
            definition closes each current meaning with the definition '' of its entity (valid_until) and takes its
            forms

Language: the language tag of a label (a form), a definition and an example is the tag of the literal, else the
language of the source (write --language, Parsed language), else 'und'. kb/build.py gives the language of the source:
the key language of the source list entry, else the sure result of step language-check. The code gives no literal the
tag en by default. The text of the key definition of a meaning (the text of its identity) is the first text of the
predicate in the order: a literal with the tag of the language of the source first, then a literal without a tag
or with the tag KEY_DEFINITION_TAG (the order of the earlier imports: it keeps the meaning IDs), then the code-point
order of the text. The fact of an annotation literal (rdfs:label, rdfs:comment, skos:definition, obo:IAO_0000115) takes the
tag of the literal, else the language of the source for a text literal (no datatype or xsd:string), else no language
(as kb/table_import.py). A new language of the source replaces the tag und: write gives each held meaning the form
of the language of the source in place of the form with the same text and the tag und (the form leaves through
kb/ontology.py hist_record_withdrawal), its definitions and examples of the tag und take the known tag
(ontology.merge_meaning_values), and each current asserted fact of the section without a language closes (valid_until)
when the import gives the same triple with the language of the source.

Names: each IRI of a fact subject, a fact object and an entity ID goes through compact(): a prefixed name for a
namespace of ontology.NAMESPACES, obo or (in write) kb_namespace, else the full IRI. kb_entity.iri holds the full IRI.
Base: rdflib resolves a relative IRI against the xml:base or @base of the file, else against file:///FILE (FILE is the
file name), so an IRI holds no folder of the machine. write and add give the base of the source (source_base): the
url of the source entry (--url), else urn:engineering-skills:source:ID. A source whose stored entities have the base
file:///FILE keeps it, so a repeated import makes no second entity. --base sets another base. A relative IRI of another
file resolves against the url; without a url it keeps the form file:///OTHER.

Locator: FILE:LINE. RDF/XML: the line of the top-level element of the owning named subject (the expat parser of the
standard library reads the file as a stream and gives the line; lxml gives a line one too high after line 65536).
N-Triples: the line of the first triple of the subject. Turtle: the line of the subject statement.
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
from xml.sax.saxutils import escape, quoteattr

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS, XSD
from rdflib.parser import create_input_source
from rdflib.plugins.parsers.ntriples import ParseError, W3CNTriplesParser
from rdflib.plugins.parsers.rdfxml import create_parser

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checks import record_stop
from collection_store import StoreFault, name_unread
import ontology
import passages
import reasoning
import row_write
from relational import identity

OBO = 'http://purl.obolibrary.org/obo/'
IAO_DEFINITION = URIRef(OBO + 'IAO_0000115')
PREFIXES = dict(ontology.NAMESPACES, obo=OBO)
EXTENSIONS = {'.owl': 'xml', '.rdf': 'xml', '.xml': 'xml', '.ttl': 'turtle', '.nt': 'nt'}
STREAMED = ('nt', 'xml')  # formats that stream into a TripleStore; a Turtle file loads whole into an rdflib Graph
FALLBACK = ('xml', 'turtle')  # formats that a file gets after a failure in the format of its suffix; .nt gets none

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
# Second rank of the key definition of a meaning (Parsed.definition_order): the order of the earlier imports, which
# keeps the meaning IDs of the knowledge bases (the key definition text is part of the meaning ID). No literal gets
# this tag from it.
KEY_DEFINITION_TAG = 'en'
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


SOURCE_URN = 'urn:engineering-skills:source:'


def source_base(db, path, section_id, url=None):
    """Base IRI of a source without xml:base or @base: url (the url of the source entry), else SOURCE_URN with the ID of the
    section sec:ID. When a fact of the section names an entity with one of the bases file:///FILE, url or URN, the source
    keeps this base."""
    urn = SOURCE_URN + quote(section_id.removeprefix('sec:'))
    supports = (f' UNION ALL SELECT f.subject,s.passage_id FROM {ontology.SUPPORT_TABLE} s JOIN kb_fact f USING(fact_id)'
                if ontology._columns(db, ontology.SUPPORT_TABLE) else '')
    for base in filter(None, (default_base(path), url, urn)):
        if db.execute('SELECT 1 FROM (SELECT subject,passage_id FROM kb_fact' + supports + ') c JOIN src_source_passage p '
                      'ON p.passage_id=c.passage_id JOIN kb_entity e ON e.entity_id=c.subject WHERE p.section_id=? '
                      'AND (e.iri=? OR substr(e.iri,1,?)=?) LIMIT 1', (section_id, base, len(base) + 1, base + '#')).fetchone():
            return base
    return url or urn


def _parse_base(path, base):
    """(base for the parser, move): the parsers resolve no relative IRI against a URN. They then read the file with
    file:///FILE, and move gives each IRI of this file the URN."""
    if urljoin(base, '#x') != '#x':
        return base, str
    own = default_base(path)

    def move(iri):
        iri = str(iri)
        return base + iri[len(own):] if iri == own or iri.startswith(own + '#') else iri
    return own, move


def formats(path):
    """Formats that read_graph and read_store try, in order: the format of the suffix, then the other formats of
    FALLBACK. An .nt file gets the format nt only, so the file always streams."""
    first = _format(path)
    if first == 'nt':
        return (first,)
    return (first,) + tuple(fmt for fmt in FALLBACK if fmt != first)


def read_graph(path, base=None):
    """Return (graph, format): the whole file in one rdflib Graph. A file that fails in the format of its suffix gets
    the other formats (formats). The tools of tools/kb-identity call this function; Parsed and kb/build.py rdf_text
    read the file with read_store."""
    for fmt in formats(path):
        graph = Graph()
        try:
            graph.parse(str(path), format=fmt, publicID=base or default_base(path))
            return graph, fmt
        except Exception as error:  # rdflib raises many parser errors
            last = error
    raise ValueError(f'{path}: no format of {", ".join(formats(path))} reads the file ({last})')


def read_store(path, base=None, lines=True):
    """Return (graph, format): a TripleStore for a format of STREAMED, else an rdflib Graph. A file that fails in the
    format of its suffix gets the other formats (formats). lines: as parse_format."""
    for fmt in formats(path):
        try:
            return parse_format(path, fmt, base, lines), fmt
        except Exception as error:  # rdflib raises many parser errors
            last = error
    raise ValueError(f'{path}: no format of {", ".join(formats(path))} reads the file ({last})')


def parse_format(path, fmt, base=None, lines=True):
    """Graph of path in the format fmt. A format of STREAMED streams into a new TripleStore, with the subject lines when
    lines is true; else an rdflib Graph holds the whole file. A parse error closes the store and goes to the caller."""
    base, move = _parse_base(path, base or default_base(path))
    if fmt not in STREAMED:
        graph = Graph()
        graph.parse(str(path), format=fmt, publicID=base)
        if move is str:
            return graph
        moved = Graph()
        for prefix, namespace in graph.namespaces():
            moved.bind(prefix, move(namespace), replace=True)
        for triple in graph:
            moved.add(tuple(URIRef(move(node)) if isinstance(node, URIRef) else node for node in triple))
        return moved
    store = TripleStore(move)
    try:
        if fmt == 'nt':
            _stream_ntriples(path, store)
        else:
            source = create_input_source(source=str(path), publicID=base, format='xml')
            try:
                create_parser(source, store).parse(source)
            finally:
                source.close()
            if lines:
                for iri, line, top in xml_subject_lines(path, base):
                    store.add_line(iri, line, top)
        store.finish()
    except BaseException:
        store.close()
        raise
    return store


class _NTriplesLines(W3CNTriplesParser):
    """W3CNTriplesParser that reads one line of a text file at a time and counts the lines. The text file reads the
    line ends LF, CR LF and CR (universal newlines)."""

    number = 0

    def readline(self):
        text = self.file.readline()
        if not text:
            return None
        self.number += 1
        return text.rstrip('\r\n')


class _NTriplesSink:
    """Sink of the N-Triples parser: each triple goes to the store, with the line of its subject."""

    def __init__(self, store):
        self.store = store
        self.parser = None

    def triple(self, s, p, o):
        self.store.add((s, p, o))
        if isinstance(s, URIRef):
            self.store.add_line(str(s), self.parser.number, True)


def _stream_ntriples(path, store):
    """Stream an N-Triples file into store. The codec utf-8-sig skips a byte order mark. A parse error names
    FILE:LINE."""
    sink = _NTriplesSink(store)
    sink.parser = _NTriplesLines(sink)
    with open(path, encoding='utf-8-sig', newline=None) as handle:
        try:
            sink.parser.parse(handle)
        except ParseError as error:
            raise ParseError(f'{path}:{sink.parser.number}: {error}') from None


# ---------------------------------------------------------------- triple store

def _encode(node):
    """(kind, value, datatype, language) of a term: kind 0 IRI, 1 blank node, 2 literal; '' for no datatype and no
    language."""
    if isinstance(node, Literal):
        return 2, str(node), str(node.datatype or ''), node.language or ''
    return (1 if isinstance(node, BNode) else 0), str(node), '', ''


def _decode(kind, value, datatype='', language=''):
    if kind == 0:
        return URIRef(value)
    if kind == 1:
        return BNode(value)
    return Literal(value, lang=language or None, datatype=URIRef(datatype) if datatype else None)


class TripleStore:
    """Triples of one file in a private temporary SQLite database (the file name ''): SQLite keeps the pages in memory
    up to the cache size, writes the other pages to a temporary file and deletes the file at close. The methods follow
    the rdflib Graph methods that Parsed, kb/extract.py rdf_metadata and kb/scoped_union.py call. add() keeps the
    triples in batches of BATCH; finish() writes the last batch and the indexes of the queries. The column
    o_language_key holds the language tag in lowercase and belongs to the primary key; the column o_language holds the
    tag of the first triple."""

    BATCH = 10000
    COLUMNS = 's_kind,s,p,o_kind,o,o_datatype,o_language'

    def __init__(self, move=str):
        self.move = move        # the change of each IRI (_parse_base)
        self.db = sqlite3.connect('')
        self.db.executescript(
            'PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;'
            'CREATE TABLE triple(s_kind INTEGER, s TEXT, p TEXT, o_kind INTEGER, o TEXT, o_datatype TEXT, '
            'o_language_key TEXT, o_language TEXT, '
            'PRIMARY KEY(s_kind,s,p,o_kind,o,o_datatype,o_language_key)) WITHOUT ROWID;'
            'CREATE TABLE subject_line(iri TEXT PRIMARY KEY, top INTEGER, line INTEGER) WITHOUT ROWID;')
        self.triples_pending, self.lines_pending, self.prefixes = [], [], {}
        self.lines = _Lines(self)

    # -- writes
    def add(self, triple):
        s, p, o = triple if self.move is str else (
            URIRef(self.move(node)) if isinstance(node, URIRef) else node for node in triple)
        o = _encode(o)
        self.triples_pending.append(_encode(s)[:2] + (str(p),) + o[:3] + (o[3].lower(), o[3]))
        if len(self.triples_pending) >= self.BATCH:
            self._write_triples()

    def bind(self, prefix, namespace, override=True, replace=False):
        if override or prefix not in self.prefixes:
            self.prefixes[prefix] = self.move(namespace)

    def add_line(self, iri, line, top):
        """Line of a subject IRI. The first top line wins; a top line wins over a nested line; the first nested line
        wins over a later nested line."""
        self.lines_pending.append((self.move(iri), int(bool(top)), line))
        if len(self.lines_pending) >= self.BATCH:
            self._write_lines()

    def _write_triples(self):
        with self.db:
            self.db.executemany('INSERT OR IGNORE INTO triple(s_kind,s,p,o_kind,o,o_datatype,o_language_key,'
                                'o_language) VALUES(?,?,?,?,?,?,?,?)',
                                self.triples_pending)
        self.triples_pending = []

    def _write_lines(self):
        with self.db:
            self.db.executemany('INSERT INTO subject_line(iri,top,line) VALUES(?,?,?) ON CONFLICT(iri) DO UPDATE '
                                'SET top=excluded.top,line=excluded.line WHERE subject_line.top<excluded.top',
                                self.lines_pending)
        self.lines_pending = []

    def finish(self):
        self._write_triples()
        self._write_lines()
        with self.db:
            self.db.execute('CREATE INDEX triple_p ON triple(p,o_kind,o)')
            self.db.execute('CREATE INDEX triple_o ON triple(o_kind,o,o_datatype,o_language_key)')

    def close(self):
        self.db.close()

    # -- reads
    def _rows(self, columns, pattern, distinct=False, order=''):
        clauses, args = [], []
        s, p, o = pattern
        if s is not None:
            clauses.append('s_kind=? AND s=?')
            args += _encode(s)[:2]
        if p is not None:
            clauses.append('p=?')
            args.append(str(p))
        if o is not None:
            clauses.append('o_kind=? AND o=? AND o_datatype=? AND o_language_key=?')
            o = _encode(o)
            args += o[:3] + (o[3].lower(),)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        return self.db.execute(f'SELECT {"DISTINCT " if distinct else ""}{columns} FROM triple{where}{order}', args)

    def triples(self, pattern):
        for s_kind, s, p, o_kind, o, datatype, language in self._rows(self.COLUMNS, pattern):
            yield _decode(s_kind, s), URIRef(p), _decode(o_kind, o, datatype, language)

    def __iter__(self):
        return self.triples((None, None, None))

    def __len__(self):
        return self.db.execute('SELECT count(*) FROM triple').fetchone()[0]

    def __contains__(self, triple):
        return self._rows('1', triple).fetchone() is not None

    def subjects(self, predicate=None, object=None, unique=False):
        for kind, value in self._rows('s_kind,s', (None, predicate, object), unique):
            yield _decode(kind, value)

    def predicates(self, subject=None, object=None, unique=False):
        for (value,) in self._rows('p', (subject, None, object), unique):
            yield URIRef(value)

    def objects(self, subject=None, predicate=None, unique=False):
        for row in self._rows('o_kind,o,o_datatype,o_language', (subject, predicate, None), unique):
            yield _decode(*row)

    def subject_predicates(self, object=None, unique=False):
        for kind, value, p in self._rows('s_kind,s,p', (None, None, object), unique):
            yield _decode(kind, value), URIRef(p)

    def subject_objects(self, predicate=None, unique=False):
        for s_kind, s, *o in self._rows('s_kind,s,o_kind,o,o_datatype,o_language', (None, predicate, None), unique):
            yield _decode(s_kind, s), _decode(*o)

    def predicate_objects(self, subject=None, unique=False):
        for p, *o in self._rows('p,o_kind,o,o_datatype,o_language', (subject, None, None), unique):
            yield URIRef(p), _decode(*o)

    def value(self, subject=None, predicate=RDF.value, object=None, default=None, any=True):
        """First term of the one free position of the pattern, as rdflib Graph.value; default without a match."""
        if object is None:
            found = next(self.objects(subject, predicate), None)
        elif predicate is None:
            found = next(self.predicates(subject, object), None)
        else:
            found = next(self.subjects(predicate, object), None)
        return default if found is None else found

    def namespaces(self):
        for prefix, namespace in self.prefixes.items():
            yield prefix, URIRef(namespace)

    def blank_parents(self):
        """(subject, object) of each triple with a blank node object and an IRI or blank node subject, in the order of
        the subject text, the predicate text and the object text (Parsed._parents)."""
        for s_kind, s, o in self.db.execute('SELECT s_kind,s,o FROM triple WHERE o_kind=1 AND s_kind IN (0,1) '
                                            'ORDER BY s,p,o,s_kind'):
            yield _decode(s_kind, s), BNode(o)


def write_rdfxml(store, path):
    """Write the RDF/XML text of a TripleStore to path, one rdf:Description element per subject in the order of the
    primary key of the table triple. The function reads one triple at a time and keeps only the namespaces of the
    predicates in memory. The elements follow the rdflib serializer of format xml: rdf:nodeID for a blank node,
    rdf:resource for an IRI object, xml:lang and rdf:datatype for a literal. The function writes a temporary file and
    renames it to path, so a failure leaves no partial file."""
    names = Graph().namespace_manager
    qnames = {}
    for predicate in store.predicates(unique=True):
        prefix, namespace, local = names.compute_qname_strict(predicate)
        qnames[str(predicate)] = (prefix, namespace, f'{prefix}:{local}' if prefix else local)
    bindings = {prefix: str(namespace) for prefix, namespace, _ in qnames.values()}
    bindings['rdf'] = RDF_NS
    path = Path(path)
    partial = path.with_name(path.name + '.partial')
    try:
        with open(partial, 'w', encoding='utf-8') as out:
            out.write('<?xml version="1.0" encoding="utf-8"?>\n<rdf:RDF\n')
            for prefix, namespace in sorted(bindings.items()):
                out.write(f'   xmlns:{prefix}="{namespace}"\n' if prefix else f'   xmlns="{namespace}"\n')
            out.write('>\n')
            current = None
            for s_kind, s, p, o_kind, o, datatype, language in store.db.execute(
                    f'SELECT {store.COLUMNS} FROM triple WHERE s_kind IN (0,1) ORDER BY s_kind,s,p,o_kind,o,o_datatype,'
                    'o_language_key'):
                if (s_kind, s) != current:
                    if current is not None:
                        out.write('  </rdf:Description>\n')
                    current = (s_kind, s)
                    out.write(f'  <rdf:Description rdf:nodeID="{s}">\n' if s_kind == 1 else
                              f'  <rdf:Description rdf:about={quoteattr(s)}>\n')
                qname = qnames[p][2]
                if o_kind == 2:
                    attributes = (f' xml:lang={quoteattr(language)}' if language else '') + (
                        f' rdf:datatype={quoteattr(datatype)}' if datatype else '')
                    out.write(f'    <{qname}{attributes}>{escape(o, {chr(13): "&#13;"})}</{qname}>\n')
                elif o_kind == 1:
                    out.write(f'    <{qname} rdf:nodeID="{o}"/>\n')
                else:
                    out.write(f'    <{qname} rdf:resource={quoteattr(o)}/>\n')
            if current is not None:
                out.write('  </rdf:Description>\n')
            out.write('</rdf:RDF>\n')
        partial.replace(path)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


class _Lines:
    """Subject IRI to line, read from the table subject_line of a TripleStore."""

    def __init__(self, store):
        self.store = store

    def get(self, iri, default=None):
        row = self.store.db.execute('SELECT line FROM subject_line WHERE iri=?', (iri,)).fetchone()
        return default if row is None else row[0]

    def __getitem__(self, iri):
        line = self.get(iri)
        if line is None:
            raise KeyError(iri)
        return line

    def __contains__(self, iri):
        return self.get(iri) is not None


# ---------------------------------------------------------------- lines

RDF_NS = str(RDF)
XML_NS = 'http://www.w3.org/XML/1998/namespace'


XML_CHUNK = 1 << 20  # bytes per read of the expat parser


def _xml_elements(path, document_base=None):
    """(depth, base, about, id, line) per element, in document order. The expat parser of the standard library reads
    XML_CHUNK bytes at a time and gives the line of the start tag. lxml is not used: after line 65536, lxml sourceline
    gives a line one too high."""
    document_base = document_base or default_base(path)
    stack = []
    parser = xml.parsers.expat.ParserCreate(namespace_separator=' ')
    rows = []

    def start(name, attrs):
        base = urljoin(stack[-1] if stack else document_base, attrs.get(XML_NS + ' base', ''))
        stack.append(base)
        rows.append((len(stack) - 1, base, attrs.get(RDF_NS + ' about'), attrs.get(RDF_NS + ' ID'),
                     parser.CurrentLineNumber))
    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: stack.pop()
    with open(path, 'rb') as handle:
        while True:
            chunk = handle.read(XML_CHUNK)
            parser.Parse(chunk, not chunk)
            yield from rows
            rows.clear()
            if not chunk:
                return


def xml_subject_lines(path, document_base=None):
    """(IRI, line, top) of each element with rdf:about or rdf:ID below the root element; top is true for a top-level
    element (child of rdf:RDF). A relative IRI resolves against the xml:base of the element, else against document_base
    (the base that read_store gives rdflib)."""
    for depth, base, about, rid, line in _xml_elements(path, document_base or default_base(path)):
        if depth == 0:
            continue
        if about is not None:
            iri = urljoin(base, about)
        elif rid is not None:
            iri = urljoin(base, '#' + rid)
        else:
            continue
        yield iri, line, depth == 1


def xml_lines(path, document_base=None):
    """IRI to line. A top-level element (child of rdf:RDF) wins over a nested element (xml_subject_lines)."""
    top, nested = {}, {}
    for iri, line, is_top in xml_subject_lines(path, document_base):
        (top if is_top else nested).setdefault(iri, line)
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
    """Result of one file: entities, expressions, facts, definitions and counts. graph: a TripleStore for an N-Triples
    file and an RDF/XML file, an rdflib Graph for a Turtle file (read_store). close() closes the TripleStore.
    language: the language tag of the source, or None (module text, Language)."""

    def __init__(self, path, prefixes=None, base=None, language=None):
        self.path = Path(path)
        self.language = language.lower() if language else None
        self.name = self.path.name
        self.prefixes = dict(PREFIXES, **(prefixes or {}))
        self.graph, self.format = read_store(path, base)
        self.lines = self.graph.lines if isinstance(self.graph, TripleStore) else turtle_lines(path, self.graph)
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

    def close(self):
        """Close the TripleStore of an N-Triples file or an RDF/XML file. self.lines needs the open store."""
        if isinstance(self.graph, TripleStore):
            self.graph.close()

    # -- helpers
    def _parents(self):
        if isinstance(self.graph, TripleStore):
            pairs = self.graph.blank_parents()
        else:
            pairs = ((s, o) for s, p, o in sorted(self.graph, key=lambda t: (str(t[0]), str(t[1]), str(t[2])))
                     if isinstance(o, BNode) and isinstance(s, (URIRef, BNode)))
        for s, o in pairs:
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
                # The restriction shows a property. The file does not say if its values are entities or literals.
                self.entities[str(prop)] = 'rdf_property'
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
            if self.is_list(o) and p in ORDERED:
                self.add_ordered(subject, predicate, o, node, seen)
                continue
            objects = self.members(o) if self.is_list(o) else [o]
            for item in objects:
                if item == RDF.nil:
                    continue
                text, kind, datatype, language = self.term(item)
                self.add_fact(subject, predicate, text, node, kind, datatype, language)
                self.emit(item, seen)

    def add_ordered(self, subject, predicate, head, node, seen=None):
        """Facts of a list whose order counts: the node of the list, and rdf:_1, rdf:_2 and so on for its members."""
        self.add_fact(subject, predicate, self.key(head), node)
        for number, item in enumerate(self.members(head), 1):
            text, kind, datatype, language = self.term(item)
            self.add_fact(self.key(head), f'rdf:_{number}', text, node, kind, datatype, language)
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
                    self.add_ordered(self.key(s), compact(predicate), o, s)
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

    def tag(self, literal):
        """The language tag of a label, a definition or an example: the tag of the literal, else the language of the
        source, else 'und' (module text, Language)."""
        return literal.language or self.language or ontology.UNDETERMINED

    def definition_order(self, literal):
        """Sort key of the definition texts of one predicate (module text, Language): a literal with the tag of the
        language of the source first, then a literal without a tag or with the tag KEY_DEFINITION_TAG, then the
        code-point order of the text. The key gives no tag to a literal."""
        return self.tag(literal) != self.language, literal.language not in (None, KEY_DEFINITION_TAG), str(literal)

    def fact_language(self, literal, language):
        """The language of the fact of an annotation literal: the tag of the literal (language), else the language of
        the source for a text literal (no datatype or xsd:string), else None (module text, Language)."""
        if language or literal.datatype not in (None, XSD.string):
            return language
        return self.language

    def _annotations(self):
        for predicate in ANNOTATIONS:
            for s, o in self.graph.subject_objects(predicate):
                if not (isinstance(s, URIRef) and isinstance(o, Literal)) or (
                        str(s) not in self.entities and str(s) not in self.without_kind):
                    continue
                text, kind, datatype, language = self.term(o)
                self.add_fact(self.term_name(s), compact(predicate), text, s, kind, datatype,
                              self.fact_language(o, language))
        for iri in self.entities:
            subject = URIRef(iri)
            labels = sorted((str(o), self.tag(o)) for o in self.graph.objects(subject, RDFS.label)
                            if isinstance(o, Literal))
            self.labels[iri] = labels
            for predicate in DEFINITIONS:
                texts = sorted((o for o in self.graph.objects(subject, predicate) if isinstance(o, Literal)),
                               key=self.definition_order)
                if texts:
                    self.definitions[iri] = (str(texts[0]), self.tag(texts[0]))
                    # One definition for each language (SKOS Primer section 2.4): the first text of the sort order of
                    # each tag. The text of self.definitions comes first. The tag follows self.tag.
                    values = {}
                    for o in texts:
                        if str(o):
                            values.setdefault(self.tag(o), str(o))
                    self.language_definitions[iri] = [{'@value': text, '@language': tag} for tag, text in values.items()]
                    break
            examples = sorted({(str(o), self.tag(o)) for o in self.graph.objects(subject, SKOS.example)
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
    parsed = Parsed(path)
    try:
        return parsed.counts()
    finally:
        parsed.close()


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


def stated_as_of(db_path):
    """As-of date of the merge of the meanings without definition: the key as_of of the checks.json of the KB folder of
    db_path, or None without this key."""
    return passages.checks_as_of(passages.kb_checks(db_path))


def _as_of(db_path):
    """The date for kb/table_import.py, whose end dates need a value: stated_as_of, else the date of today."""
    return stated_as_of(db_path) or date.today().isoformat()


def _merge_empty_definitions(db, data, domain_id, as_of):
    """Compare the new meanings of data with the meanings of db that are current at as_of in domain_id.

    A meaning without definition: a meaning with no item in the column definitions and the definition '' (the rule
    of the view entity_definition). A meaning with a definition: any other meaning.
    A new meaning without definition of an entity with a current meaning with a definition gets no row: its forms go
    to each current meaning with a definition of the entity. A new meaning with a definition takes the forms of each
    current meaning without definition of its entity, and that meaning gets valid_until = as_of. A form that a meaning holds already stays as it is; a second
    canonical form of one language becomes a synonym.
    as_of None: no date. The open meanings (without valid_until) are compared, and no meaning gets an end date. Return the
    IDs of the meanings that stay open for this reason."""
    ontology.use_as_of(db, as_of)
    current = defaultdict(list)
    for mid, entity, empty in db.execute('SELECT meaning_id,entity_id,json_array_length(definitions)=0 AND definition=\'\' FROM ' + (
            'current_meaning WHERE' if as_of else 'kb_meaning WHERE valid_until IS NULL AND') + ' domain_id=? ORDER BY meaning_id', (domain_id,)):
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
    for mid in closed if as_of else ():
        cursor = db.execute(f'SELECT {",".join(ontology.content_columns(db, "kb_meaning"))} FROM kb_meaning '
                            'WHERE meaning_id=?', (mid,))
        row = dict(zip([c[0] for c in cursor.description], cursor.fetchone()))
        for key in ('definitions', 'examples'):
            row[key] = json.loads(row[key])
        kept.append(dict(row, valid_until=as_of))
    data['meanings'] = kept
    return [] if as_of else closed


def write(db_path, source_path, section_id, domain_id=ontology.GENERAL, base=None, update=False, language=None, url=None):
    """Write the rows of one source file into the knowledge base at db_path. Return the inserted row counts.
    base, or without it url and the stored identifiers (source_base), resolves the relative IRIs.
    language: the language tag of the source, or None (module text, Language).

    A fact that the knowledge base holds keeps its stored passage and takes the passage of the file as a further support
    (src_fact_passage). A meaning that the knowledge base holds keeps its stored passage: write skips it and its forms.
    Such a meaning takes the definitions and examples of the file in the languages and values that it does not hold
    (ontology.merge_meaning_values); the result counts these meanings under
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
        parsed = Parsed(source_path, dict(db.execute('SELECT prefix,iri FROM kb_namespace')),
                        base or source_base(db, source_path, section_id, url), language)
        try:
            data = records(parsed, section_id, domain_id)
            counts = parsed.counts()
        finally:
            parsed.close()
        # A fact that another passage states loads too: the passage of this source is a further support.
        stored = set(db.execute(
            f'SELECT fact_id,passage_id FROM kb_fact UNION ALL SELECT fact_id,passage_id FROM {ontology.SUPPORT_TABLE}'))
        from reasoning import fact_id
        tagged_facts = [f for f in data['facts'] if parsed.language and f.get('object_kind') == 'literal'
                        and f.get('language') == parsed.language]
        data['facts'] = [f for f in data['facts'] if (fact_id(
            *f['triple'], f.get('object_kind', 'entity'), f.get('datatype'), f.get('language')), f['passage_id']) not in stored]
        meanings = {r[0] for r in db.execute('SELECT meaning_id FROM kb_meaning')}
        held = [m for m in data['meanings'] if m['meaning_id'] in meanings]
        retag = _undetermined_forms(db, [f for f in data['forms'] if f['meaning_id'] in meanings])
        data['meanings'] = [m for m in data['meanings'] if m['meaning_id'] not in meanings]
        data['forms'] = [f for f in data['forms'] if f['meaning_id'] not in meanings]
        as_of = stated_as_of(db_path)
        left_open = _merge_empty_definitions(db, data, domain_id, as_of)
        data['forms'] += [form for form, _ in retag]
        cited ={r['passage_id'] for key in ('facts', 'meanings', 'forms') for r in data[key]}
        data['passages'] = [p for p in data['passages'] if p['passage_id'] in cited]
        result = ontology.load(db, data)
        with db:
            db.execute('BEGIN IMMEDIATE')
            languages = sum(ontology.merge_meaning_values(db, m) for m in held)
            # withdrawn_on is the day of the withdrawal itself.
            forms = _withdraw_undetermined_forms(db, retag, as_of or date.today().isoformat())
            open_facts = []
            facts = _close_untagged_facts(db, tagged_facts, section_id, as_of, open_facts)
    finally:
        db.close()
    if as_of is None:
        result.update(as_of=None, left_open=dict(meanings=left_open, facts=open_facts, reason=(
            'No date was given: checks.json holds no key as_of. These records have a replacement in this source, and no end date was stored.')))
    return dict(result, counts=counts, meanings_with_new_values=languages,
                retagged=dict(forms=forms, facts=facts))


def _undetermined_forms(db, forms):
    """The forms of held meanings (forms: form records of `records` of meanings that the knowledge base holds) with a
    tag other than und whose meaning holds the form with the same text and the tag und (module text, Language). A
    list of (form record, form_id of the und form)."""
    found = []
    for f in forms:
        if f['language'] == ontology.UNDETERMINED:
            continue
        old = ontology.form_id(f['written_form'], ontology.UNDETERMINED)
        if db.execute('SELECT 1 FROM kb_meaning_form WHERE meaning_id=? AND form_id=?',
                      (f['meaning_id'], old)).fetchone():
            found.append((f, old))
    return found


def _withdraw_undetermined_forms(db, retag, as_of):
    """Withdraw the und form of each item of retag (_undetermined_forms) from its meaning, after the load of the form
    with the known tag. The removed rows go to hist_record_withdrawal (kb/ontology.py withdraw); a lexical form without
    attachment and without occurrence leaves. The caller holds the transaction. Return the count of removed
    attachments."""
    reason = 'import with the language of the source: the form with the known tag replaces the tag und'
    count = 0
    for f, old in retag:
        count += ontology._withdraw_row(db, 'kb_meaning_form', 'meaning_id=? AND form_id=?', [f['meaning_id'], old],
                                        reason, as_of)
    for old in sorted({old for _, old in retag}):
        if not any(db.execute(f'SELECT 1 FROM {table} WHERE form_id=?', (old,)).fetchone()
                   for table in ('kb_meaning_form', 'src_entity_occurrence')):
            ontology._withdraw_row(db, 'kb_lexical_form', 'form_id=?', [old], reason, as_of)
    return count


def _close_untagged_facts(db, facts, section_id, as_of, left_open=None):
    """Close (valid_until as_of) the support of each passage of section_id for a current asserted fact without a language
    that has the triple and the datatype of a fact of facts (the literal facts with the language of the source). A fact
    that a passage of another section states stays current. The caller holds the transaction. Return the count of facts
    with a closed support. as_of None closes nothing, and left_open takes the IDs of the facts that stay open."""
    count = 0
    for f in facts:
        fact = ontology.reasoning.stored_fact_id(db, (*f['triple'], 'literal', f.get('datatype'), None))
        closed = [s['passage_id'] for s in ontology.reasoning.fact_supports(db, fact) if s['status'] == 'active'
                  and s['valid_until'] is None and db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=? AND '
                                                              'section_id=?', (s['passage_id'], section_id)).fetchone()] if fact else ()
        if closed and as_of is None:
            if left_open is not None:
                left_open.append(fact)
            continue
        for passage in closed:
            ontology.end_support(db, fact, passage, as_of, status='active')
        count += bool(closed)
    return count


# ---------------------------------------------------------------- add: further predicates of a source that is loaded

FORM_TYPES = ('canonical', 'synonym', 'abbreviation', 'acronym', 'inflection', 'variant', 'misspelling')
SSSOM = 'https://w3id.org/sssom/'
SSSOM_BASES = (SSSOM, 'http://w3id.org/sssom/')
NAME_PREDICATES = ((str(SKOS.prefLabel), 'canonical'), (str(SKOS.altLabel), 'synonym'),
                   (str(SKOS.hiddenLabel), 'misspelling'))


def run_section(section_id, run):
    """Section of the records of one run of add."""
    return f'{section_id}#add:{run}'


def _plain(text):
    return ' '.join(str(text).split())


def _predicate_values(store, path):
    """(subject, object) of a predicate, or of a path of predicates: the object of one step is the subject of the next."""
    for subject, obj in store.subject_objects(path[0]):
        ends = [obj]
        for predicate in path[1:]:
            ends = [o for node in ends for o in store.objects(node, predicate)]
        for end in ends:
            yield subject, end


def _facts_of_edition(db, subjects, edition_id):
    """IDs of the facts of the subjects that a passage of the edition states. subjects: a JSON list."""
    query = ('SELECT f.fact_id FROM kb_fact f {join} JOIN document_section s USING(section_id) '
             'WHERE f.subject IN (SELECT value FROM json_each(?)) AND s.edition_id=?')
    joins = ['JOIN src_source_passage p ON p.passage_id=f.passage_id']
    if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='src_fact_passage'").fetchone():
        joins.append('JOIN src_fact_passage x ON x.fact_id=f.fact_id JOIN src_source_passage p ON p.passage_id=x.passage_id')
    return {r[0] for join in joins for r in db.execute(query.format(join=join), (subjects, edition_id))}


def _mappings(store):
    """(subject, predicate, object, record, annotations) of each node with the SSSOM properties subject_id,
    predicate_id and object_id, with or without a mapping set node. annotations: the other literal values of the node,
    by the local name of the property."""
    for base in SSSOM_BASES:
        for record, subject in store.subject_objects(URIRef(base + 'subject_id')):
            predicate = store.value(record, URIRef(base + 'predicate_id'))
            obj = store.value(record, URIRef(base + 'object_id'))
            if predicate is None or obj is None:
                continue
            annotations = {}
            for p, o in store.predicate_objects(record):
                if isinstance(o, Literal) and str(p) != str(RDFS.label):
                    annotations[re.split(r'[#/]', str(p))[-1]] = str(o)
            yield str(subject), str(predicate), str(obj), str(record), annotations


def add(db_path, source_path, section_id, run, domain_id=ontology.GENERAL, predicates=None, base=None,
        language=None, name_facts=False, dry_run=False, mappings=False, url=None):
    """Add the values of chosen predicates of a source to the entities that the knowledge base holds. No other triple of
    the file is read, and no existing row changes.

    predicates: pairs (IRI, TYPE); IRI can be a path IRI/IRI written as a tuple. TYPE: a form type gives lexical forms
    of the literal values on the current meanings of the subject (with name_facts also the facts); 'fact' gives facts
    of the values (literal or IRI) and no form. A form type 'canonical' becomes 'synonym' when the meaning has a canonical
    form of the language; 'synonym' becomes 'abbreviation' under the rule of ontology._form_type. A meaning that holds a
    form with the same text (white space collapsed) and language takes no second form. A subject without a meaning gets
    one with the definition ''. A subject without a kb_entity row is counted and gets nothing. A fact that another
    edition states gets the passage of this source as a further support; a fact that this edition states takes no second
    one. Two mapping nodes with the same triple give two supports, each with its annotations. All records cite a
    passage of the section run_section(section_id, run), so remove_added(db_path, run) removes this run only.

    The key beside of the result lists the new records that disagree with a present one, and both stay: a preferred name
    of a meaning with another canonical form of the language, and a mapping of two entities with another mapping
    predicate. The command value-conflicts of ontology.py lists the values of a property that disagree."""
    predicates = list(predicates or (() if mappings else NAME_PREDICATES))
    for _, kind in predicates:
        if kind != 'fact' and kind not in FORM_TYPES:
            raise ValueError(f'unknown type {kind!r}: use fact or one of {", ".join(FORM_TYPES)}')
    language = language.lower() if language else None
    db = ontology.open_db(db_path, 'read' if dry_run else 'load')
    store = None
    try:
        row = db.execute('SELECT edition_id FROM document_section WHERE section_id=?', (section_id,)).fetchone()
        if not row:
            raise ValueError(f'no document_section {section_id}: load the source before add')
        section = run_section(section_id, run)
        prefixes = dict(PREFIXES, **dict(db.execute('SELECT prefix,iri FROM kb_namespace')))
        store, _ = read_store(source_path, base or source_base(db, source_path, section_id, url))
        lines = store.lines if isinstance(store, TripleStore) else turtle_lines(source_path, store)
        name = Path(source_path).name
        names, facts = defaultdict(set), []
        for path, kind in predicates:
            path = (path,) if isinstance(path, str) else tuple(path)
            path = tuple(URIRef(p) for p in path)
            predicate = compact(str(path[-1]), prefixes)
            for s, o in _predicate_values(store, path):
                if not isinstance(s, URIRef) or isinstance(o, BNode):
                    continue
                subject, line = compact(str(s), prefixes), lines.get(str(s))
                if isinstance(o, Literal):
                    tag = o.language or (language if o.datatype in (None, XSD.string) else None)
                    if kind != 'fact' and _plain(o):
                        names[subject].add((_plain(o), tag or ontology.UNDETERMINED, kind, line or 0))
                    if kind == 'fact' or name_facts:
                        facts.append((subject, predicate, str(o), 'literal',
                                      compact(str(o.datatype), prefixes) if o.datatype else None, tag, line or 0))
                elif kind == 'fact':
                    facts.append((subject, predicate, compact(str(o), prefixes), 'entity', None, None, line or 0))
        claims = []
        if mappings:
            for subject, predicate, obj, record, annotations in _mappings(store):
                claims.append((compact(subject, prefixes), compact(predicate, prefixes), compact(obj, prefixes),
                               annotations, lines.get(record) or 0))
        wanted = json.dumps(sorted(set(names) | {f[0] for f in facts} | {c[0] for c in claims}))
        present = {r[0] for r in db.execute(
            'SELECT entity_id FROM kb_entity WHERE entity_id IN (SELECT value FROM json_each(?))', (wanted,))}
        meanings = defaultdict(list)
        for mid, entity, empty in db.execute(
                "SELECT meaning_id,entity_id,json_array_length(definitions)=0 AND definition='' FROM kb_meaning "
                'WHERE valid_until IS NULL AND domain_id=? AND entity_id IN (SELECT value FROM json_each(?)) '
                'ORDER BY entity_id,meaning_id', (domain_id, json.dumps(sorted(names)))):
            meanings[entity].append((mid, bool(empty)))
        passages, data, beside = {}, dict(entities=[], meanings=[], forms=[], facts=[]), []

        def passage(line):
            loc = locator(name, line or None)
            pid = identity('psg', section, loc)
            passages.setdefault(pid, dict(passage_id=pid, section_id=section, ordinal=0, locator=loc))
            return pid

        counts = dict(names_in_file=sum(map(len, names.values())), names_held=0, names_of_absent_subjects=0,
                      facts_held=0, facts_of_absent_subjects=0, absent_subjects=len(
                          (set(names) | {f[0] for f in facts}) - present),
                      mappings_in_file=len(claims), mappings_held=0, mapping_ends_without_entity=0)
        for entity in sorted(names):
            values = names[entity]
            if entity not in present:
                counts['names_of_absent_subjects'] += len(values)
                continue
            found = meanings.get(entity, [])
            targets = [m for m, empty in found if not empty] or [m for m, _ in found]
            if not targets:
                mid = identity('mean', entity, domain_id, '')
                data['meanings'].append(dict(meaning_id=mid, entity_id=entity, domain_id=domain_id, definition='',
                                             definitions=[], authority='domain_passage',
                                             passage_id=passage(min(v[3] for v in values))))
                targets = [mid]
            for mid in targets:
                held, canonical = set(), {}
                for text, tag, kind in db.execute(
                        'SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf '
                        'JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=?', (mid,)):
                    held.add((_plain(text), tag.lower()))
                    if kind == 'canonical':
                        canonical.setdefault(tag.lower(), text)
                # A canonical name first, then the order of the text: the result does not depend on the read order.
                for text, tag, kind, line in sorted(values, key=lambda v: (v[2] != 'canonical', v[1], v[0], v[3])):
                    if (text, tag.lower()) in held:
                        counts['names_held'] += 1
                        continue
                    held.add((text, tag.lower()))
                    if kind == 'canonical' and tag.lower() in canonical:
                        beside.append(dict(entity=entity, language=tag, present=canonical[tag.lower()], added=text))
                        kind = 'synonym'
                    if kind == 'synonym':
                        kind = ontology._form_type(text, True)
                    elif kind == 'canonical':
                        canonical[tag.lower()] = text
                    data['forms'].append(dict(meaning_id=mid, written_form=text, language=tag,
                                              passage_id=passage(line), form_type=kind))
        if facts:
            stored, seen = _facts_of_edition(db, wanted, row[0]), set()
            for subject, predicate, obj, kind, datatype, tag, line in sorted(facts, key=lambda f: (f[6], f[:3], str(f[4:6]))):
                if subject not in present:
                    counts['facts_of_absent_subjects'] += 1
                    continue
                fid = reasoning.fact_id(subject, predicate, obj, kind, datatype, tag)
                if fid in stored or fid in seen:
                    counts['facts_held'] += 1
                    continue
                seen.add(fid)
                record = dict(triple=[subject, predicate, obj], passage_id=passage(line), object_kind=kind)
                if datatype:
                    record['datatype'] = datatype
                if tag:
                    record['language'] = tag
                data['facts'].append(record)
        if claims:
            ends = json.dumps(sorted({c[0] for c in claims} | {c[2] for c in claims}))
            known = {r[0] for r in db.execute(
                'SELECT entity_id FROM kb_entity WHERE entity_id IN (SELECT value FROM json_each(?))', (ends,))}
            stored, seen, pairs = _facts_of_edition(db, wanted, row[0]), set(), defaultdict(set)
            used = {c[1] for c in claims}
            for subject, predicate, obj in db.execute(
                    "SELECT subject,predicate,object FROM kb_fact WHERE object_kind='entity' AND subject IN "
                    '(SELECT value FROM json_each(?)) AND +object IN (SELECT value FROM json_each(?))', (wanted, ends)):
                if predicate in used or re.fullmatch('skos:[a-z]+Match', predicate):
                    pairs[subject, obj].add(predicate)
            for subject, predicate, obj, annotations, line in sorted(claims, key=lambda c: (c[4], c[:3])):
                counts['mapping_ends_without_entity'] += (subject not in known) + (obj not in known)
                fid = reasoning.fact_id(subject, predicate, obj, 'entity', None, None)
                statement = fid, line, json.dumps(annotations, sort_keys=True)
                if fid in stored or statement in seen:
                    counts['mappings_held'] += 1
                    continue
                seen.add(statement)
                if others := pairs[subject, obj] - {predicate}:
                    beside.append(dict(subject=subject, object=obj, present=sorted(others), added=predicate))
                pairs[subject, obj].add(predicate)
                record = dict(triple=[subject, predicate, obj], passage_id=passage(line))
                if annotations:
                    record['annotations'] = annotations
                data['facts'].append(record)
        new = {key: len(value) for key, value in data.items() if value}
        result = dict(section=section, dry_run=dry_run, records=new, counts=counts, beside=beside)
        if dry_run or not new:
            return result
        with db:
            row_write.write(db, 'document_section', (section, row[0], f'add:{run}'), conflict='IGNORE')
        data['passages'] = list(passages.values())
        loaded = ontology.load(db, data)
        return dict(result, inserted=loaded['inserted'])
    finally:
        if isinstance(store, TripleStore):
            store.close()
        db.close()


def remove_added(db_path, run, as_of=None):
    """Remove the records of one run of add: forms, facts, meanings, lexical forms without use, passages and sections.
    Each removed row goes to hist_record_withdrawal. A fact that another passage states loses the support of the run and
    stays; the key kept of the result names it. A form holds one passage: a name that a later source repeats goes with the
    run that added it, and a new add of the later source writes it again. A record of another run or section that refers
    to a removed record stops the command without a change."""
    db = ontology.open_db(db_path, 'load')
    reason, today = f'remove-added {run}', as_of or date.today().isoformat()
    removed = {}
    try:
        # The child columns of the foreign keys on passages and forms have no index: the check of the engine at each
        # deleted row would scan a child table once per row. The command checks the child tables once, before the commit.
        db.execute('PRAGMA foreign_keys=OFF')
        with db:
            db.execute('BEGIN IMMEDIATE')
            suffix = f'#add:{run}'
            sections = [r[0] for r in db.execute('SELECT section_id FROM document_section WHERE locator=?',
                                                 (f'add:{run}',)) if r[0].endswith(suffix)]
            if not sections:
                return dict(run=run, removed={}, kept=[])
            chosen = json.dumps(sections)
            db.execute('CREATE TEMP TABLE run_passage(passage_id TEXT PRIMARY KEY)')
            db.execute('INSERT INTO run_passage SELECT passage_id FROM src_source_passage '
                       'WHERE section_id IN (SELECT value FROM json_each(?))', (chosen,))
            inside = 'passage_id IN (SELECT passage_id FROM run_passage)'
            ontology.add_support_table(db)
            supported = [r[0] for r in db.execute(f'SELECT DISTINCT fact_id FROM src_fact_passage WHERE {inside}')]
            kept = []
            db.execute('CREATE TEMP TABLE run_form(form_id TEXT PRIMARY KEY)')
            db.execute(f'INSERT OR IGNORE INTO run_form SELECT form_id FROM kb_meaning_form WHERE {inside}')

            def drop(table, where, params=()):
                removed[table] = removed.get(table, 0) + ontology._withdraw_row(db, table, where, list(params), reason,
                                                                                today)
            drop('kb_meaning_form', inside)
            within = {r[0] for r in db.execute('SELECT passage_id FROM run_passage')}
            for fact in supported:
                others = [s for s in reasoning.fact_supports(db, fact) if s['passage_id'] not in within]
                if others:
                    kept.append(fact)
                    keeper = next((s for s in others if s['status'] == 'active'), others[0])
                    row_write.write(db, 'kb_fact', changes={name: keeper[name] for name in (
                        'passage_id', 'valid_from', 'valid_until', 'annotations')}, where='fact_id=?', params=(fact,))
            drop('src_fact_passage', inside)
            for fact in kept:
                ontology.settle_fact(db, fact)
            drop('kb_fact', inside)
            drop('kb_meaning', inside)
            for table in ('kb_meaning_form', 'src_entity_occurrence'):
                db.execute(f'DELETE FROM run_form WHERE form_id IN (SELECT form_id FROM {table})')
            drop('kb_lexical_form', 'form_id IN (SELECT form_id FROM run_form)')
            drop('src_source_passage', inside)
            drop('document_section', 'section_id IN (SELECT value FROM json_each(?))', (chosen,))
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            for table in ('kb_meaning', 'kb_meaning_form', 'kb_fact', 'src_fact_passage', 'src_entity_occurrence',
                          'kb_fact_premise', 'kb_fact_trace', 'src_source_passage'):
                if table in tables and db.execute(f'PRAGMA foreign_key_check({table})').fetchone():
                    raise ValueError(f'{table} refers to a record of run {run}: nothing removed')
            db.execute('DROP TABLE run_form')
            db.execute('DROP TABLE run_passage')
    finally:
        db.close()
    return dict(run=run, removed=removed, kept=kept)


def parse_predicate(text, default='fact'):
    """'IRI[/IRI...]=TYPE' of --predicate. Each IRI is a full IRI in angle brackets or without them; a path separates
    IRIs in angle brackets with '/'. Without '=TYPE' the type is fact."""
    iri, _, kind = text.rpartition('=') if '=' in text.rsplit('>', 1)[-1] else (text, '', default)
    if iri.startswith('<'):
        parts = tuple(part.strip('<>') for part in iri.split('>/<'))
    else:
        parts = (iri,)
    return parts, kind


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
    w.add_argument('--base', help='base IRI of a file without xml:base or @base (default: --url)')
    w.add_argument('--url', help='url of the source entry; without it, urn:engineering-skills:source:ID (source_base)')
    w.add_argument('--language', metavar='TAG', help='language tag of the source: the tag of a label, a definition '
                                                      'or an example without a tag; without it, und')
    a = sub.add_parser('add', help='add names or facts of chosen predicates to loaded entities')
    a.add_argument('--db', required=True)
    a.add_argument('file')
    a.add_argument('section')
    a.add_argument('--run', required=True, help='identifier of this run; remove-added takes it')
    a.add_argument('--domain', required=True)
    a.add_argument('--predicate', action='append', type=parse_predicate, metavar='IRI=TYPE',
                   help='TYPE: a form type or fact; default: the SKOS label properties')
    a.add_argument('--base')
    a.add_argument('--url')
    a.add_argument('--language', metavar='TAG')
    a.add_argument('--name-facts', action='store_true', help='write also a fact for each name')
    a.add_argument('--dry-run', action='store_true', help='print the counts and write nothing')
    a.add_argument('--mappings', action='store_true',
                   help='one fact per node with sssom:subject_id, predicate_id and object_id, with its predicate')
    r = sub.add_parser('remove-added', help='remove the records of one run of add')
    r.add_argument('--db', required=True)
    r.add_argument('run')
    args = parser.parse_args(argv)
    if args.command == 'count':
        out = [count(f) for f in args.files]
    elif args.command == 'add':
        if args.dry_run:
            name_unread(args.db)
        out = add(args.db, args.file, args.section, args.run, args.domain, args.predicate, args.base, args.language,
                  args.name_facts, args.dry_run, args.mappings, args.url)
    elif args.command == 'remove-added':
        out = remove_added(args.db, args.run)
    else:
        out = write(args.db, args.file, args.section, args.domain, args.base, args.update, args.language, args.url)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except StoreFault as error:     # the writer of the collection, before or under the lock
        record_stop(error)
        raise SystemExit(str(error)) from None

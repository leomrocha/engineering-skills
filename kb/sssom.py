"""Reader of SSSOM mapping sets (Simple Standard for Sharing Ontological Mappings): SSSOM/TSV and SSSOM/RDF.

kb/table_import.py writes one fact per mapping record with the slots of this module. kb/build.py step import calls
kb/table_import.py import_source for an SSSOM/TSV file and import_sssom_rdf for an SSSOM/RDF file.

SSSOM/TSV. kb/extract.py reads the metadata block of the file: the lines at the start of the file that start with #
and that form one YAML mapping. The row file holds the rows; the header line "metadata: JSON" of the table holds the
metadata block (table_metadata). is_mapping_table gives the schema sssom of kb/table_import.py source_schema.

SSSOM/RDF. is_mapping_set_file finds an RDF file with a node of the type sssom:MappingSet. rdf_mappings reads each
mapping node of the property sssom:mappings of each mapping set (an owl:Axiom node with owl:annotatedSource,
owl:annotatedProperty and owl:annotatedTarget). The slot of a property: the slot_uri of the LinkML schema
(MAPPING_URIS, SET_URIS, and the SSSOM 1.0.0 form of PRESTANDARD_URIS), else the local name of the namespace sssom,
else the slot_name of an extension definition, else the prefixed name of the property. The value of an enumeration
slot with an IRI gives the text of the permissible value (ENUM_MEANINGS). An IRI value gives a prefixed name
(kb/rdfimport.py compact). A literal of a slot of DOUBLE_SLOTS gives a number; another literal gives its text. The
function accepts the pre-standard forms of the section "Compatibility with pre-standard RDF representations" of the
SSSOM/RDF specification: an xsd:anyURI literal, an enumeration value as a string literal and a mapping set as a
blank node with the slot mapping_set_id. The records go into a temporary SQLite table, and Mappings reads them back
one at a time in the order of their JSON text. Mappings.other_triples counts the triples of the file outside the
mapping set nodes, the mapping nodes and the extension definition nodes: kb/rdfimport.py write reads no SSSOM/RDF
file, so kb/table_import.py import_sssom_rdf writes one line of the error document for these triples.

Slots of a mapping record (MappingSet.slots):
  - Multi-valued slot (MULTIVALUED): a sorted list of texts. A TSV value splits at each "|" without a backslash before
    it; a backslash takes the next character as it is (split_values).
  - Slot of DOUBLE_SLOTS: a number; a text that is no number stays a text.
  - Propagation: a propagatable slot of the mapping set (PROPAGATED) goes into each record when no record of the set
    holds a value in that slot (section "Propagation" of the SSSOM data model).
  - mapping_set_id: the identifier of the set, when the set gives one.
  - Each other slot and each extension slot keeps its value.

Constants. The tuples and maps from MAPPING_SLOTS to ENUM_MEANINGS and SCHEMA_PREFIXES come from the LinkML schema
of SSSOM 1.1.0a6 (sssom_schema.yaml, BSD-3-Clause): the slots of the classes mapping and mapping set, the annotation
propagated, the range double, the enumeration ranges, the slot_uri of each slot, the meaning of each permissible
value and the prefixes of the schema. BUILTIN_PREFIXES holds the table of the section "IRI prefixes" of the SSSOM
specification: a mapping set can leave these prefixes out of its curie_map.
"""
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rdfimport import compact  # noqa: E402
from database import open_database  # noqa: E402

MAPPING_SLOTS = ('record_id', 'subject_id', 'subject_label', 'subject_category', 'predicate_id', 'predicate_label',
                 'predicate_modifier', 'object_id', 'object_label', 'object_category', 'mapping_justification',
                 'author_id', 'author_label', 'reviewer_id', 'reviewer_label', 'creator_id', 'creator_label',
                 'license', 'subject_type', 'subject_source', 'subject_source_version', 'object_type',
                 'object_source', 'object_source_version', 'predicate_type', 'mapping_provider', 'mapping_source',
                 'mapping_cardinality', 'cardinality_scope', 'mapping_tool', 'mapping_tool_id',
                 'mapping_tool_version', 'mapping_date', 'publication_date', 'review_date', 'confidence',
                 'reviewer_agreement', 'curation_rule', 'curation_rule_text', 'subject_match_field',
                 'object_match_field', 'match_string', 'subject_preprocessing', 'object_preprocessing',
                 'similarity_score', 'similarity_measure', 'see_also', 'issue_tracker_item', 'derived_from', 'other',
                 'comment')
SET_SLOTS = ('sssom_version', 'curie_map', 'mappings', 'mapping_set_id', 'mapping_set_version', 'mapping_set_source',
             'mapping_set_title', 'mapping_set_description', 'mapping_set_confidence', 'creator_id', 'creator_label',
             'license', 'subject_type', 'subject_source', 'subject_source_version', 'object_type', 'object_source',
             'object_source_version', 'predicate_type', 'mapping_provider', 'cardinality_scope', 'mapping_tool',
             'mapping_tool_id', 'mapping_tool_version', 'mapping_date', 'publication_date', 'subject_match_field',
             'object_match_field', 'subject_preprocessing', 'object_preprocessing', 'similarity_measure',
             'curation_rule', 'curation_rule_text', 'see_also', 'issue_tracker', 'other', 'comment',
             'extension_definitions')
MULTIVALUED = ('author_id', 'author_label', 'cardinality_scope', 'creator_id', 'creator_label', 'curation_rule',
               'curation_rule_text', 'derived_from', 'mapping_set_source', 'match_string', 'object_match_field',
               'object_preprocessing', 'reviewer_id', 'reviewer_label', 'see_also', 'subject_match_field',
               'subject_preprocessing')
PROPAGATED = ('subject_type', 'subject_source', 'subject_source_version', 'object_type', 'object_source',
              'object_source_version', 'predicate_type', 'mapping_provider', 'cardinality_scope', 'mapping_tool',
              'mapping_tool_id', 'mapping_tool_version', 'mapping_date', 'subject_match_field', 'object_match_field',
              'subject_preprocessing', 'object_preprocessing', 'similarity_measure', 'curation_rule',
              'curation_rule_text')
DOUBLE_SLOTS = ('confidence', 'mapping_set_confidence', 'reviewer_agreement', 'similarity_score')
ENUM_SLOTS = ('mapping_cardinality', 'object_type', 'predicate_modifier', 'predicate_type', 'sssom_version',
              'subject_type')
MAPPING_URIS = {'subject_id': 'owl:annotatedSource',
                'predicate_id': 'owl:annotatedProperty',
                'object_id': 'owl:annotatedTarget',
                'author_id': 'pav:authoredBy',
                'creator_id': 'dcterms:creator',
                'license': 'dcterms:license',
                'mapping_date': 'dcterms:created',
                'publication_date': 'dcterms:issued',
                'see_also': 'rdfs:seeAlso',
                'derived_from': 'prov:wasDerivedFrom',
                'comment': 'rdfs:comment'}
SET_URIS = {'mapping_set_version': 'owl:versionInfo',
            'mapping_set_source': 'prov:wasDerivedFrom',
            'mapping_set_title': 'dcterms:title',
            'mapping_set_description': 'dcterms:description',
            'creator_id': 'dcterms:creator',
            'license': 'dcterms:license',
            'mapping_date': 'dcterms:created',
            'publication_date': 'dcterms:issued',
            'see_also': 'rdfs:seeAlso',
            'comment': 'rdfs:comment'}
ENUM_MEANINGS = {'sssom:version1.0': '1.0',
                 'sssom:version1.1': '1.1',
                 'owl:Class': 'owl class',
                 'owl:ObjectProperty': 'owl object property',
                 'owl:DataProperty': 'owl data property',
                 'owl:AnnotationProperty': 'owl annotation property',
                 'owl:NamedIndividual': 'owl named individual',
                 'skos:Concept': 'skos concept',
                 'rdfs:Resource': 'rdfs resource',
                 'rdfs:Class': 'rdfs class',
                 'rdfs:Literal': 'rdfs literal',
                 'rdfs:Datatype': 'rdfs datatype',
                 'rdf:Property': 'rdf property',
                 'sssom:ComposedEntityExpression': 'composed entity expression',
                 'sssom:NegatedPredicate': 'Not'}
BUILTIN_PREFIXES = {'linkml': 'https://w3id.org/linkml/',
                    'owl': 'http://www.w3.org/2002/07/owl#',
                    'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
                    'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
                    'semapv': 'https://w3id.org/semapv/vocab/',
                    'skos': 'http://www.w3.org/2004/02/skos/core#',
                    'sssom': 'https://w3id.org/sssom/',
                    'xsd': 'http://www.w3.org/2001/XMLSchema#'}
SCHEMA_PREFIXES = {'dcterms': 'http://purl.org/dc/terms/',
                   'linkml': 'https://w3id.org/linkml/',
                   'oboInOwl': 'http://www.geneontology.org/formats/oboInOwl#',
                   'pav': 'http://purl.org/pav/',
                   'prov': 'http://www.w3.org/ns/prov#',
                   'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
                   'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
                   'semapv': 'https://w3id.org/semapv/vocab/',
                   'skos': 'http://www.w3.org/2004/02/skos/core#',
                   'sssom': 'https://w3id.org/sssom/',
                   'xsd': 'http://www.w3.org/2001/XMLSchema#'}
# The prefix map of the names of the schema: the built-in prefixes of SSSOM and the prefixes of the LinkML schema.
PREFIXES = dict(BUILTIN_PREFIXES, **SCHEMA_PREFIXES)
# The slot_uri of a slot in the SSSOM 1.0.0 schema that the SSSOM 1.1 schema gives to no slot. The reader accepts it
# as a pre-standard form (_Reader.slot).
PRESTANDARD_URIS = {'mapping_date': 'pav:authoredOn'}
METADATA_HEADER = 'metadata: '  # header line of a table of kb/extract.py with the JSON text of the metadata block
MAPPING_SET = 'sssom:MappingSet'
MAPPINGS = 'sssom:mappings'
EXTENSION_DEFINITIONS = 'sssom:extension_definitions'
NO_TERM_FOUND = 'sssom:NoTermFound'
LITERAL_TYPE = 'rdfs literal'
NEGATED = 'Not'
# Columns of a table of mapping rows: predicate_id, one column of each side (is_mapping_table).
SUBJECT_COLUMNS = ('subject_id', 'subject_label')
OBJECT_COLUMNS = ('object_id', 'object_label')
# Keys of the metadata block that only a mapping set gives (is_mapping_table).
SET_KEYS = ('curie_map', 'mapping_set_id')
SCAN_BYTES = 1 << 20  # bytes of one read of is_mapping_set_file


def split_values(text):
    """The values of a multi-valued TSV cell: a split at each "|" without a backslash before it. A backslash takes
    the next character as it is. Empty values go away."""
    values, current, escaped = [], [], False
    for character in text:
        if escaped:
            current.append(character)
            escaped = False
        elif character == '\\':
            escaped = True
        elif character == '|':
            values.append(''.join(current))
            current = []
        else:
            current.append(character)
    if escaped:
        current.append('\\')
    values.append(''.join(current))
    return [value for value in values if value != '']


def table_metadata(entry):
    """{table: metadata} of the manifest entry entry: the JSON object of the header line "metadata: JSON" of each
    table of kb/extract.py."""
    found = {}
    for table in entry.get('table') or []:
        for line in table.get('header') or []:
            if line.startswith(METADATA_HEADER):
                try:
                    data = json.loads(line[len(METADATA_HEADER):])
                except ValueError:
                    continue
                if isinstance(data, dict):
                    found[table['table']] = data
    return found


def is_mapping_table(columns, metadata=None):
    """True for a table of SSSOM mapping rows: the column predicate_id, a column of SUBJECT_COLUMNS and a column of
    OBJECT_COLUMNS; or the column predicate_id and a metadata block with a key of SET_KEYS."""
    columns = set(columns)
    if 'predicate_id' not in columns:
        return False
    if any(name in columns for name in SUBJECT_COLUMNS) and any(name in columns for name in OBJECT_COLUMNS):
        return True
    return any(key in (metadata or {}) for key in SET_KEYS)


def expand(name, prefixes):
    """The IRI of the prefixed name name with the prefix map prefixes, else None."""
    prefix, colon, local = str(name).partition(':')
    if colon and prefix in prefixes and not local.startswith('//'):
        return prefixes[prefix] + local
    return None


def _number(value):
    """The finite number of value, else value as it is (JSON holds no NaN and no infinity)."""
    try:
        number = value if isinstance(value, (int, float)) and not isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        return value
    return number if math.isfinite(number) else value if isinstance(value, str) else str(value)


class MappingSet:
    """The rules of one mapping set (module text, Slots of a mapping record). metadata: the slots of the set. present:
    the slots that a record of the set holds. prefixes: the prefix map of the set (BUILTIN_PREFIXES, then the
    curie_map of the set)."""

    def __init__(self, metadata, present=(), prefixes=None):
        metadata = dict(metadata or {})
        curie_map = metadata.get('curie_map') if isinstance(metadata.get('curie_map'), dict) else {}
        self.prefixes = {**BUILTIN_PREFIXES, **{str(k): str(v) for k, v in curie_map.items()}, **(prefixes or {})}
        self.set_id = metadata.get('mapping_set_id')
        present = set(present)
        self.propagated = {slot: metadata[slot] for slot in PROPAGATED
                           if slot not in present and metadata.get(slot) not in (None, '', [])}

    def slots(self, values):
        """The slots of one mapping record from values ({slot: value}): the rules of the module text."""
        slots = {}
        for slot, value in list(values.items()) + [(k, v) for k, v in self.propagated.items() if k not in values]:
            if value is None or value == '' or value == []:
                continue
            if slot in MULTIVALUED:
                items = split_values(value) if isinstance(value, str) else value if isinstance(value, list) else [value]
                value = sorted({str(item) for item in items if str(item) != ''})
                if not value:
                    continue
            elif slot in DOUBLE_SLOTS:
                value = _number(value)
            elif not isinstance(value, (str, int, float, list)):
                value = str(value)
            slots[slot] = value
        if self.set_id and 'mapping_set_id' not in slots:
            slots['mapping_set_id'] = str(self.set_id)
        return slots


# ---------------------------------------------------------------- SSSOM/RDF

def _full(names, prefixes):
    """{IRI: value} of a map {value: prefixed name}."""
    return {expand(name, prefixes): value for value, name in names.items()}


def is_mapping_set_file(path):
    """True when the RDF file path holds a node of the type sssom:MappingSet. The function first looks for the IRI of
    the namespace sssom and the text MappingSet in the bytes of the file, then reads the file with kb/rdfimport.py
    read_store."""
    namespace, name = BUILTIN_PREFIXES['sssom'].encode(), b'MappingSet'
    found, tail = set(), b''
    with open(path, 'rb') as stream:
        while len(found) < 2:
            chunk = stream.read(SCAN_BYTES)
            if not chunk:
                break
            text = tail + chunk
            found |= {key for key in (namespace, name) if key in text}
            tail = text[-len(namespace):]
    if len(found) < 2:
        return False
    import rdfimport
    from rdflib import RDF, URIRef
    try:
        graph, _ = rdfimport.read_store(path, lines=False)
    except ValueError:
        return False
    try:
        return any(True for _ in graph.subjects(RDF.type, URIRef(expand(MAPPING_SET, PREFIXES))))
    finally:
        if isinstance(graph, rdfimport.TripleStore):
            graph.close()


class _Reader:
    """The slot rules of one SSSOM/RDF graph (rdf_mappings)."""

    def __init__(self, graph, prefixes):
        names = {str(prefix): str(iri) for prefix, iri in graph.namespaces() if prefix}
        self.prefixes = {**PREFIXES, **(prefixes or {}), **names}
        self.mapping_uris = {**_full(PRESTANDARD_URIS, PREFIXES), **_full(MAPPING_URIS, PREFIXES)}
        self.set_uris = {**_full(PRESTANDARD_URIS, PREFIXES), **_full(SET_URIS, PREFIXES)}
        self.enums = {expand(name, PREFIXES): text for name, text in ENUM_MEANINGS.items()}
        self.sssom = PREFIXES['sssom']
        self.extensions = {}

    def slot(self, predicate, uris):
        iri = str(predicate)
        if iri in uris:
            return uris[iri]
        if iri.startswith(self.sssom) and iri[len(self.sssom):]:
            return iri[len(self.sssom):]
        if iri in self.extensions:
            return self.extensions[iri]
        return compact(iri, self.prefixes)

    def value(self, slot, node):
        from rdflib import Literal
        if isinstance(node, Literal):
            if slot in DOUBLE_SLOTS:
                return _number(node.toPython())
            text = str(node)
            return self.enums.get(text, text) if slot in ENUM_SLOTS else text
        if slot in ENUM_SLOTS and str(node) in self.enums:
            return self.enums[str(node)]
        return compact(str(node), self.prefixes)

    def node_slots(self, graph, node, uris, skip=()):
        from rdflib import RDF
        values = {}
        for predicate, obj in graph.predicate_objects(node):
            if predicate == RDF.type or str(predicate) in skip:
                continue
            slot = self.slot(predicate, uris)
            values.setdefault(slot, []).append(self.value(slot, obj))
        slots = {}
        for slot, items in values.items():
            items = sorted(items, key=lambda item: (str(type(item)), str(item)))
            slots[slot] = items if slot in MULTIVALUED or len(items) > 1 else items[0]
        return slots


class Mappings:
    """The mapping records of one SSSOM/RDF file (rdf_mappings). Iteration gives (mapping set, values) one record at a
    time, in the order of the JSON text of values. other_triples: the count of triples of the file outside the
    mapping set nodes, the mapping nodes and the extension definition nodes. close() deletes the temporary table."""

    def __init__(self):
        self.db = open_database('')
        self.db.execute('CREATE TABLE record(ord INTEGER PRIMARY KEY, text TEXT, mapping_set INTEGER)')
        self.sets, self.other_triples = [], 0

    def add(self, rules, values):
        if not self.sets or self.sets[-1] is not rules:
            self.sets.append(rules)
        self.db.execute('INSERT INTO record(text,mapping_set) VALUES (?,?)',
                        (json.dumps(values, sort_keys=True, ensure_ascii=False), len(self.sets) - 1))

    def __len__(self):
        return self.db.execute('SELECT count(*) FROM record').fetchone()[0]

    def __iter__(self):
        for text, index in self.db.execute('SELECT text,mapping_set FROM record ORDER BY text,ord'):
            yield self.sets[index], json.loads(text)

    def close(self):
        self.db.close()


def rdf_mappings(path, prefixes=None):
    """The mapping records of the SSSOM/RDF file path (module text, SSSOM/RDF): a Mappings of (mapping set, values),
    with mapping set a MappingSet and values the slots of the record before MappingSet.slots. prefixes: more prefixes
    for the prefixed names (kb_namespace). ValueError when no format reads the file or when the file holds no node of
    the type sssom:MappingSet."""
    import rdfimport
    from rdflib import RDF, URIRef, BNode
    graph, _ = rdfimport.read_store(path, lines=False)
    result = Mappings()
    try:
        reader = _Reader(graph, prefixes)
        mapping_set = URIRef(expand(MAPPING_SET, PREFIXES))
        mappings = URIRef(expand(MAPPINGS, PREFIXES))
        definitions = URIRef(expand(EXTENSION_DEFINITIONS, PREFIXES))
        sets = sorted(set(graph.subjects(RDF.type, mapping_set)), key=str)
        if not sets:
            raise ValueError(f'{Path(path).name}: no node of the type {MAPPING_SET}')
        counted = set()

        def count(node):
            if node in counted:
                return 0
            counted.add(node)
            return sum(1 for _ in graph.predicate_objects(node))

        known = 0
        for node in sets:
            known += count(node)
            for definition in graph.objects(node, definitions):
                known += count(definition)
                slots = reader.node_slots(graph, definition, {})
                if slots.get('property') and slots.get('slot_name'):
                    reader.extensions[expand(slots['property'], reader.prefixes) or slots['property']] = \
                        str(slots['slot_name'])
        for node in sets:
            metadata = reader.node_slots(graph, node, reader.set_uris, (str(mappings), str(definitions)))
            if not isinstance(node, BNode):
                metadata['mapping_set_id'] = str(node)
            present = set()
            for item in graph.objects(node, mappings):
                present.update(reader.node_slots(graph, item, reader.mapping_uris))
            rules = MappingSet(metadata, present, reader.prefixes)
            for item in graph.objects(node, mappings):
                known += sum(1 for _ in graph.predicate_objects(item))
                slots = reader.node_slots(graph, item, reader.mapping_uris)
                if isinstance(item, URIRef):
                    slots['record_id'] = compact(str(item), reader.prefixes)
                result.add(rules, slots)
        result.other_triples = max(0, len(graph) - known)
        return result
    except BaseException:
        result.close()
        raise
    finally:
        if isinstance(graph, rdfimport.TripleStore):
            graph.close()

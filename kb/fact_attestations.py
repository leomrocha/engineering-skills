"""Return reviewed direct assertions without treating reification as a domain fact."""
from dataclasses import dataclass
import hashlib
import json

RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
STANDARD_PREFIXES = {'rdf': RDF, 'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
                     'owl': 'http://www.w3.org/2002/07/owl#', 'xsd': 'http://www.w3.org/2001/XMLSchema#'}
XSD_STRING = 'http://www.w3.org/2001/XMLSchema#string'
OCCURRENCE_PREFIX = 'urn:engineering-skills:fact-attestation:'
TRIPLE = (
    ('iri', 'http://www.w3.org/2000/01/rdf-schema#isDefinedBy'),
    ('iri', RDF + 'type'),
    ('iri', 'http://www.w3.org/2002/07/owl#AnnotationProperty'),
)


@dataclass(frozen=True)
class SourcePin:
    alias: str
    triple: tuple
    issuer: str
    title: str
    revision: str
    url: str
    locator: str
    sha256: str
    validity: tuple = (None, None)

    def occurrence_id(self):
        # Local IDs can change. The reviewed triple, source, locator and scope identify the occurrence.
        parts = (self.alias, self.triple, self.issuer, self.title, self.revision, self.url,
                 self.locator, self.sha256, self.validity)
        digest = hashlib.sha256(json.dumps(parts, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()
        return OCCURRENCE_PREFIX + digest


# Each pin follows a byte and RDF/XML locator check against the tracked source register.
REVIEWED_SOURCES = (
    SourcePin('ontology-engineering', TRIPLE, 'W3C OntoLex Community Group',
              'Lexicon Model for Ontologies - Core', 'Final Community Group Report 2016-05-10',
              'http://www.w3.org/ns/lemon/ontolex', 'OC-S015-ontolex.owl:78',
              'b4265ab8bf1fc61dc413ed3eb6c70b951cb69c76c406a6f4bfef7684acf014ee'),
    SourcePin('ontology-engineering', TRIPLE, 'W3C', 'OC-S021-prov-o', 'Recommendation 2013-04-30',
              'http://www.w3.org/ns/prov#', 'OC-S021-prov-o.owl:120',
              '02a4d7409ee3e1f697a04e4980d8d208a847cc7fa5180ca0d187540abb66919f'),
)

CITATION = """
SELECT p.passage_id, s.edition_id, p.locator, d.issuer, d.title, e.revision, e.url
FROM src_source_passage p JOIN document_section s USING(section_id)
JOIN document_edition e USING(edition_id) JOIN source_document d USING(document_id)
"""

PINNED_CITATION = CITATION + """
WHERE d.issuer=? AND d.title=? AND e.revision=? AND e.url=? AND p.locator=?
AND EXISTS (
    SELECT 1 FROM src_extraction_record x
    WHERE x.edition_id=e.edition_id AND x.tool='kb/passages.py'
      AND x.arguments='cut --format rdf' AND x.text_sha256=? AND date(x.verified_on)=x.verified_on
)
LIMIT 2
"""

OCCURRENCE_ROWS = """
SELECT predicate, object, object_kind, datatype, language, origin, run_id,
       valid_from, valid_until, passage_id
FROM kb_fact WHERE subject=? LIMIT 5
"""


def iris(db):
    prefixes = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    entities = dict(db.execute('SELECT entity_id,iri FROM kb_entity WHERE iri IS NOT NULL'))

    def expand(value):
        if not isinstance(value, str):
            return None
        if value.startswith(('http://', 'https://', 'urn:')):
            return value
        prefix, separator, local = value.partition(':')
        entity = entities.get(value)
        if separator and prefix in prefixes:
            base = prefixes[prefix]
            if prefix in STANDARD_PREFIXES and base != STANDARD_PREFIXES[prefix]:
                return None
            iri = base + local
            return iri if entity is None or entity == iri else None
        return entity

    return expand


def object_term(value, kind, datatype, language, expand):
    if kind == 'entity':
        iri = expand(value)
        return ('iri', iri) if iri and datatype is None and language is None else None
    if kind != 'literal':
        return None
    if language:
        if datatype and expand(datatype) != RDF + 'langString':
            return None
        return ('literal', value, RDF + 'langString', language.lower())
    iri = expand(datatype) if datatype else XSD_STRING
    return ('literal', value, iri, None) if iri and iri != RDF + 'langString' else None


def matches_occurrence(db, pin, passage_id, expand):
    expected = {
        RDF + 'type': ('iri', RDF + 'Statement'),
        RDF + 'subject': pin.triple[0],
        RDF + 'predicate': pin.triple[1],
        RDF + 'object': pin.triple[2],
    }
    rows = db.execute(OCCURRENCE_ROWS, (pin.occurrence_id(),)).fetchall()
    if len(rows) != 4:
        return False
    for predicate, obj, kind, datatype, language, origin, run, start, end, passage in rows:
        if (origin, run, (start, end), passage) != ('asserted', None, pin.validity, passage_id):
            return False
        term = object_term(obj, kind, datatype, language, expand)
        if term is None or expected.pop(expand(predicate), None) != term:
            return False
    return not expected


def unique_stored_proposition(db, fact):
    # Match the reasoner's exact storage lookup. A second current record with
    # the same typed tuple cannot nominate either origin through an occurrence.
    from reasoning import stored_fact_id

    terms = tuple(fact[name] for name in ('subject', 'predicate', 'object', 'object_kind',
                                          'datatype', 'language'))
    try:
        return stored_fact_id(db, terms) == fact['fact_id']
    except ValueError:
        return False


def add_attestations(db, records, alias, pins=REVIEWED_SOURCES):
    if not records:
        return records
    schema = dict(db.execute("SELECT name,type FROM sqlite_schema WHERE name IN "
                             "('kb_namespace','kb_entity','src_extraction_record','fact_source_passage')"))
    pins = [pin for pin in pins if pin.alias == alias]
    ready = bool(pins) and all(schema.get(table) == 'table'
                         for table in ('kb_namespace', 'kb_entity', 'src_extraction_record'))
    expand = iris(db) if ready else None
    for fact in records:
        direct = fact['direct_attestations'] = []
        inferred = fact['inferred_support'] = []
        if fact['origin'] == 'derived' and schema.get('fact_source_passage') == 'view':
            inferred.extend(dict(row) for row in db.execute(CITATION + """
                WHERE p.passage_id IN (SELECT passage_id FROM fact_source_passage WHERE fact_id=?)
                ORDER BY p.passage_id
                """, (fact['fact_id'],)))
        if not expand:
            continue
        asserted = fact['origin'] == 'asserted' and fact['run_id'] is None
        derived = fact['origin'] == 'derived' and fact['run_id'] is not None
        if not (asserted or derived):
            continue
        triple = (('iri', expand(fact['subject'])), ('iri', expand(fact['predicate'])),
                  object_term(fact['object'], fact['object_kind'], fact['datatype'], fact['language'], expand))
        validity = (fact['valid_from'], fact['valid_until'])
        for pin in pins:
            if (triple, validity) != (pin.triple, pin.validity):
                continue
            rows = db.execute(PINNED_CITATION,
                              (pin.issuer, pin.title, pin.revision, pin.url, pin.locator, pin.sha256)).fetchall()
            if len(rows) != 1:
                continue
            citation = dict(rows[0])
            passage = citation['passage_id']
            if asserted and passage == fact['passage_id']:
                direct.append(dict(citation, sha256=pin.sha256, primary=True))
            elif matches_occurrence(db, pin, passage, expand):
                if derived and not unique_stored_proposition(db, fact):
                    continue
                citation.update(sha256=pin.sha256, primary=False)
                if derived:
                    citation.update(evidence_role='direct-source-occurrence', occurrence_id=pin.occurrence_id())
                direct.append(citation)
    return records

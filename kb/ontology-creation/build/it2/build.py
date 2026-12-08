"""Iteration 2 records: reads the iteration 1 records.json and writes records_it2.json.

Each change is listed in the step report. Paths: SOURCE_DIR and WORK_DIR (paths.py).
"""
import copy, json, re, sys, hashlib
from collections import defaultdict, Counter
from common import *
sys.path.insert(0, str(REPO / 'kb'))
import passages as P
from pointer_defs import D as PDEF, DEPRECATED

rec = json.load(open(REPO / 'kb/ontology-creation/records.json'))
reg = register()
log = Counter()

passages = {p['passage_id']: p for p in rec['passages']}
entities = {e['entity_id']: e for e in rec['entities']}
meanings = {m['meaning_id']: m for m in rec['meanings']}
meaning_of = defaultdict(list)
for m in rec['meanings']:
    meaning_of[m['entity_id']].append(m['meaning_id'])
form_keys = {(f['meaning_id'], f['written_form'], f['language'], f['form_type']) for f in rec['forms']}
all_forms = defaultdict(set)
for f in rec['forms']:
    all_forms[(f['written_form'].lower(), f['language'])].add(f['meaning_id'])
fact_keys = {(tuple(f['triple']), f.get('object_kind', 'entity')) for f in rec['facts']}
import sqlite3
_db = sqlite3.connect(S / 'it1.sqlite3')
SECTION = {pid.split('-')[1]: sec for pid, sec in _db.execute("SELECT passage_id,section_id FROM source_passage WHERE passage_id LIKE 'psg:OC-S%'")}
MIGRATED = {pid for pid, in _db.execute("SELECT passage_id FROM source_passage WHERE statement_id IS NOT NULL")}
DOMAIN = {'S001': 'rdf', 'S002': 'rdf', 'S003': 'rdf', 'S004': 'rdf', 'S005': 'rdf', 'S006': 'owl', 'S007': 'owl',
          'S008': 'owl', 'S009': 'owl', 'S010': 'owl', 'S011': 'owl', 'S012': 'owl', 'S013': 'skos', 'S014': 'skos',
          'S015': 'ontolex', 'S016': 'shacl', 'S017': 'shacl', 'S018': 'sparql', 'S019': 'sparql', 'S020': 'rules',
          'S021': 'prov', 'S022': 'dcat', 'S023': 'dcmi', 'S024': 'ont101', 'S025': 'oe-methodology',
          'S026': 'gruninger-fox', 'S027': 'lot', 'S028': 'obo', 'S029': 'bfo', 'S030': 'bfo', 'S031': 'iao',
          'S032': 'oe-tooling', 'S033': 'oe-tooling', 'S034': 'oe-tooling', 'S035': 'oops', 'S036': 'oe-tooling',
          'S037': 'oe-tooling', 'S038': 'oe-tooling', 'S039': 'oe-tooling'}


def add_passage(p):
    if p['passage_id'] in passages:
        return
    rec['passages'].append(p)
    passages[p['passage_id']] = p
    log['passage'] += 1


def add_entity(eid, kind, **kw):
    if eid in entities:
        return False
    e = dict(entity_id=eid, kind=kind, **kw)
    rec['entities'].append(e)
    entities[eid] = e
    log['entity'] += 1
    return True


def add_meaning(mid, eid, domain, definition, passage, status=None):
    assert mid not in meanings, mid
    m = dict(authority='domain_passage', definition=definition, domain_id=domain, entity_id=eid, meaning_id=mid,
             passage_id=passage)
    if status:
        m['definition_status'] = status
    rec['meanings'].append(m)
    meanings[mid] = m
    meaning_of[eid].append(mid)
    log['meaning'] += 1


def add_form(mid, form, ftype, passage, language='en'):
    key = (mid, form, language, ftype)
    if key in form_keys:
        return
    # one form gets one type per meaning
    if any(k[0] == mid and k[1] == form and k[2] == language for k in form_keys):
        return
    form_keys.add(key)
    all_forms[(form.lower(), language)].add(mid)
    rec['forms'].append(dict(form_type=ftype, language=language, meaning_id=mid, passage_id=passage, written_form=form))
    log['form'] += 1


def add_fact(s, p, o, passage, kind='entity'):
    key = ((s, p, o), kind)
    if key in fact_keys:
        return
    fact_keys.add(key)
    rec['facts'].append(dict(object_kind=kind, passage_id=passage, triple=[s, p, o]))
    log['fact'] += 1


# 1. Pointer entries become own-word definitions. Deprecated entities for names that are no terms.
for m in rec['meanings']:
    if m.get('definition_status') == 'pointer':
        m['definition'] = PDEF[m['entity_id']]
        del m['definition_status']
        log['pointer_rewritten'] += 1
for eid, by in DEPRECATED.items():
    entities[eid]['status'] = 'deprecated'
    if by:
        entities[eid]['replaced_by'] = by

# 1b. The synonym SPARQL of the specification entity oc:spec-S018 moves to the language entity oc:Sparql (P01: one form,
# one thing per domain). Logged as a record edit of iteration 1.
before = len(rec['forms'])
rec['forms'] = [f for f in rec['forms'] if not (f['meaning_id'].startswith('mng:oc.spec-S018') and f['written_form'] == 'SPARQL')]
form_keys = {k for k in form_keys if not (k[0].startswith('mng:oc.spec-S018') and k[1] == 'SPARQL')}
log['form_removed'] += before - len(rec['forms'])

# 2. Rule oc:rule-class-cycle version 2 with the filter of the skill text (OWL 2 RL scm-cls).
v1 = next(r for r in rec['rules'] if r['rule_id'] == 'oc:rule-class-cycle')
v2 = copy.deepcopy(v1)
v2.update(version=2, filters=[['?a', '<>', '?b']])
rec['rules'].append(v2)

# 3. Passages of the PDF sources (text representations) and of the IAO resources.
for sid in ('S024', 'S025', 'S026', 'S030'):
    spans = {s['locator']: s for s in json.load(open(S / f'it2/spans/{sid}.json'))}
    for loc, pid in json.load(open(S / f'it2/maps/{sid}.json')).items():
        s = spans[loc]
        if pid in passages:
            if passages[pid].get('span_sha256') is None:
                passages[pid]['span_sha256'] = s['span_sha256']
                log['digest_filled'] += 1
        else:
            num = pid.split(':')[2]
            add_passage(dict(passage_id=pid, section_id=SECTION[sid], ordinal=300000 + s['ordinal'],
                             locator=f'Section {num}, {loc.split(" ", 1)[1].strip()}', summary=None,
                             span_sha256=s['span_sha256']))

# IAO: excluded resources (publication sections whose names belong to a clinical domain)
EXCLUDE_IAO = {'IAO_0000613', 'IAO_0000614', 'IAO_0000635', 'IAO_0000636', 'IAO_0000627', 'IAO_0000628', 'IAO_0000618',
               'IAO_0000619', 'OMO_0003010', 'IAO_0000182'}
IAO_DEF = dict(l.rstrip('\n').split('|', 1) for l in open(S / 'it2/iao_defs.txt') if l.strip())
iao = json.load(open(S / 'it2/iao.json'))
bfo = json.load(open(S / 'it2/bfo.json'))
iao_spans = {s['anchor']: s for s in json.load(open(S / 'it2/spans/S031.json')) if s['anchor']}
iao_map = json.load(open(S / 'it2/maps/S031.json'))
KIND = {'Class': 'class', 'ObjectProperty': 'object_property', 'AnnotationProperty': 'annotation_property',
        'DatatypeProperty': 'datatype_property', 'NamedIndividual': 'individual'}
OWLTYPE = {'class': 'owl:Class', 'object_property': 'owl:ObjectProperty', 'annotation_property': 'owl:AnnotationProperty',
           'datatype_property': 'owl:DatatypeProperty', 'individual': 'owl:NamedIndividual'}
NS = {'http://purl.obolibrary.org/obo/': 'obo:', 'http://www.geneontology.org/formats/oboInOwl#': 'oio:'}


def curie(iri):
    for ns, pre in NS.items():
        if iri.startswith(ns):
            return pre + iri[len(ns):]
    return None


rec['namespaces']['oio'] = 'http://www.geneontology.org/formats/oboInOwl#'
obsolete_labels = []
for r in iao:
    c = curie(r['iri'])
    local = r['iri'].rsplit('/', 1)[-1].rsplit('#', 1)[-1]
    if not c or r['type'] not in KIND or local in EXCLUDE_IAO:
        continue
    label = next((l for l, lang in r['labels'] if l), None)
    if not label:
        continue
    if r['deprecated'] or label.lower().startswith(('obsolete', 'deprecated')):
        obsolete_labels.append(label)
        continue
    pid = iao_map.get(local) or f'psg:S031:{local}'
    span = iao_spans.get(local)
    if pid not in passages:
        if span is None:
            continue
        add_passage(dict(passage_id=pid, section_id=SECTION['S031'], ordinal=300000 + span['ordinal'],
                         locator=f"{r['type']} {local} ({label})", summary=None, span_sha256=span['span_sha256']))
    kind = KIND[r['type']]
    if add_entity(c, kind):
        mid = 'mng:' + c.replace(':', '.')
        if c in IAO_DEF:
            add_meaning(mid, c, 'iao', IAO_DEF[c], pid)
        else:
            add_meaning(mid, c, 'iao', f'{label} is a {kind.replace("_", " ")} of the Information Artifact Ontology. '
                        'This pointer entry gives the source resource only. It has no own-word definition yet.', pid, 'pointer')
        add_form(mid, label, 'canonical', pid)
        add_fact(c, 'rdf:type', OWLTYPE[kind], pid)
    r['curie'], r['pid'] = c, pid

# 4. Ontology individuals for the OWL sources and guide documents.
EXTRA = [
    ('oc:BfoOntology', 'individual', 'bfo', 'psg:OC-S029', 'Basic Formal Ontology 2020 core',
     'Basic Formal Ontology 2020 is an upper-level ontology of continuants and occurrents for use by domain ontologies.', ['owl:Ontology']),
    ('oc:IaoOntology', 'individual', 'iao', 'psg:OC-S031', 'Information Artifact Ontology',
     'The Information Artifact Ontology is an OBO ontology of information content entities, such as documents, data items and identifiers, and of the metadata properties of ontology terms.', ['owl:Ontology']),
    ('oc:BfoGuide', 'individual', 'bfo', 'psg:OC-S030', 'BFO 2.0 Specification and User Guide',
     'The BFO 2.0 Specification and User Guide is the reference document that explains the categories, relations and principles of BFO 2.0.', ['obo:IAO_0000310']),
    ('oc:OopsCatalogue', 'individual', 'oops', 'psg:S035:Pitfall-Catalogue', 'OOPS! pitfall catalogue',
     'The OOPS! pitfall catalogue is the published list of modelling pitfalls of OWL ontologies with their importance levels.', ['obo:IAO_0000310']),
    ('oc:ModellingNotion', 'class', 'oe-methodology', 'psg:S024:3', 'modelling notion',
     'A modelling notion is a concept that a method or a guide uses to explain modelling decisions.', ['owl:Class']),
    ('oc:describedIn', 'object_property', 'ontology-engineering', 'psg:S024:3', 'described in',
     'An element is described in the method, guide or tool documentation whose text introduces it.', ['owl:ObjectProperty']),
    ('oc:constrains', 'object_property', 'ontology-engineering', 'psg:S024:3', 'constrains',
     'A rule, principle or step constrains the kind of element or decision to which it applies.', ['owl:ObjectProperty']),
    ('oc:rejectsLifeCycle', 'object_property', 'oe-methodology', 'psg:S025:3', 'rejects life cycle',
     'A method rejects a life-cycle model when it gives reasons against that model.', ['owl:ObjectProperty']),
    ('oc:breaksPrinciple', 'object_property', 'oe-quality', 'psg:S030:2.7', 'breaks principle',
     'An element breaks a principle when a check finds that the element does not follow the principle.', ['owl:ObjectProperty']),
    ('oc:stageInputOf', 'object_property', 'gruninger-fox', 'psg:S026:1', 'stage input of',
     'An artefact is a stage input of a step when the step works on the artefact that the preceding step produced.', ['owl:ObjectProperty']),
]
for eid, kind, dom, pid, label, definition, types in EXTRA:
    if add_entity(eid, kind):
        mid = 'mng:' + eid.replace(':', '.')
        add_meaning(mid, eid, dom, definition, pid)
        add_form(mid, label, 'canonical', pid)
        for t in types:
            add_fact(eid, 'rdf:type', t, pid)

# 5. New terms with own-word definitions.
SKIP_LOC = re.compile(r'^(\(front matter\)|abstract|status of this document|table of contents|w3c |editor|acknowledg|references|normative references|informative references|.*changes since|.*change log|.*conformance)', re.I)
_texts = {}


def source_text(sid):
    if sid not in _texts:
        args = source_args(sid, reg)
        path = args[0]
        fmt = args[args.index('--format') + 1]
        heading = args[args.index('--heading') + 1] if '--heading' in args else None
        _texts[sid] = P.spans(path, fmt, heading)
    return _texts[sid]


def locate(sid, forms):
    text, spans = source_text(sid)
    mapping = json.load(open(S / f'it2/maps/{sid}.json'))
    for form in forms:
        pat = re.compile(r'(?<![\w-])' + re.escape(form) + r'(?![\w-])', re.I)
        for s in spans:
            if SKIP_LOC.match(s['locator']):
                continue
            key = s['anchor'] or s['locator']
            if key in mapping and pat.search(text[s['start']:s['end']]):
                return mapping[key]
    return f'psg:OC-{sid}'


OVERRIDE = {'oc:PrimitiveTerm': 'psg:S030:2.3', 'oc:Elucidation': 'psg:S030:2.3', 'oc:GenusDifferentiaDefinition': 'psg:S030:2.4',
            'oc:IsAOverloading': 'psg:S030:2.5', 'oc:Universal': 'psg:S030:2.6', 'oc:Particular': 'psg:S030:2.6',
            'oc:Extension': 'psg:S030:2.6', 'oc:RigidUniversal': 'psg:S030:2.5', 'oc:NonRigidUniversal': 'psg:S030:2.5',
            'oc:Monohierarchy': 'psg:S030:2.7', 'oc:Determinable': 'psg:S030:2.8', 'oc:Determinate': 'psg:S030:2.8',
            'oc:Specialization': 'psg:S030:2.9', 'oc:RoleUniversal': 'psg:S030:2.10', 'oc:HistoricalUniversal': 'psg:S030:2.11',
            'oc:InstanceOfRelation': 'psg:S030:2.12', 'oc:BfoConformant': 'psg:S030:2.7',
            'oc:ContinuantOccurrentDichotomy': 'psg:S030:2.13', 'oc:DomainKnowledge': 'psg:S024:1', 'oc:SlotValue': 'psg:S024:3.7',
            'oc:AllowedValues': 'psg:S024:3.6', 'oc:FrameBasedSystem': 'psg:S024:2', 'oc:KnowledgeRepresentationSystem': 'psg:S024:2',
            'oc:LevelOfGenerality': 'psg:S024:4.2', 'oc:ExistingOntologies': 'psg:S024:3.2', 'oc:MetaOntology': 'psg:S025:4.4',
            'oc:OntologicalEngineering': 'psg:S025:1', 'oc:KnowledgeEngineering': 'psg:S025:1', 'oc:SoftwareEngineering': 'psg:S025:3',
            'oc:FormalLanguage': 'psg:S025:4.5', 'oc:NaturalLanguage': 'psg:S025:4.1', 'oc:SituationCalculus': 'psg:S026:6.1',
            'oc:EnterpriseModel': 'psg:S026:1', 'oc:FirstOrderLogic': 'psg:S026:4', 'oc:OntologyDevelopmentTeam': 'psg:S027:spec',
            'oc:BestPractice': 'psg:S027:pub', 'oc:OntologyExtension': 'psg:S026:2'}
TYPE = {'S024': 'oc:ModellingNotion', 'S025': 'oc:ModellingNotion', 'S026': 'oc:ModellingNotion', 'S027': 'oc:ModellingNotion',
        'S030': 'oc:ModellingNotion', 'S035': 'oc:ModellingNotion'}
DESCRIBED = {'S024': 'oc:Ontology101Method', 'S025': 'oc:Methontology', 'S026': 'oc:GruningerFoxMethod',
             'S027': 'oc:LotMethodology', 'S030': 'oc:BfoGuide', 'S035': 'oc:OopsCatalogue', 'S038': 'oc:Rdflib',
             'S039': 'oc:JenaInference'}
SPECIAL_TYPE = {'oc:Monohierarchy': 'oc:ModellingRule', 'oc:OopsScanner': 'oc:OntologyTool', 'oc:Api': 'oc:ModellingNotion'}
new_terms = []
for line in open(S / 'it2/new_terms.txt'):
    if not line.strip() or line.startswith('#'):
        continue
    eid, forms, sid, definition = [x.strip() for x in line.split(' | ')[:4]]
    forms = [f.strip() for f in forms.split(';') if f.strip()]
    new_terms.append((eid, forms, sid, definition))
    pid = OVERRIDE.get(eid) or locate(sid, forms)
    log['located_whole_document' if pid.startswith('psg:OC-') else 'located_section'] += 1
    add_entity(eid, 'individual')
    mid = 'mng:' + eid.replace(':', '.')
    add_meaning(mid, eid, 'oe-methodology' if eid == 'oc:OntologyExtension' else DOMAIN[sid], definition, pid)
    for i, f in enumerate(forms):
        ftype = 'canonical' if i == 0 else ('abbreviation' if re.fullmatch(r'[A-Z0-9+*-]{2,10}', f) else 'synonym')
        add_form(mid, f, ftype, pid)
    add_fact(eid, 'rdf:type', SPECIAL_TYPE.get(eid) or TYPE.get(sid, 'oc:LanguageFeature'), pid)
    add_fact(eid, 'rdf:type', 'owl:NamedIndividual', pid)
    if f'oc:spec-{sid}' in entities:
        add_fact(eid, 'oc:definedBy', f'oc:spec-{sid}', pid)
    elif sid in DESCRIBED:
        add_fact(eid, 'oc:describedIn', DESCRIBED[sid], pid)

# 5b. Proxy individuals of the XML Schema datatypes and facets (pattern: built-in vocabulary terms).
for line in open(S / 'it2/xsd_terms.txt'):
    local, pid, definition = line.rstrip('\n').split('|')
    eid = f'oc:xsd-{local}'
    if add_entity(eid, 'individual'):
        mid = 'mng:' + eid.replace(':', '.')
        add_meaning(mid, eid, 'rdf', definition, pid)
        add_form(mid, f'xsd:{local}', 'canonical', pid, 'zxx')
        add_fact(eid, 'rdf:type', 'oc:VocabularyTerm', pid)
        add_fact(eid, 'rdf:type', 'owl:NamedIndividual', pid)
        add_fact(eid, 'oc:prefixedName', f'xsd:{local}', pid, 'literal')
        add_fact(eid, 'oc:definedBy', 'oc:spec-' + pid.split(':')[1], pid)

# 6. Forms of existing meanings found by the statistical and parser recognition.
def first_meaning(eid):
    return sorted(meaning_of[eid])[0]


ATTACH = [('oc:DirectSubclass', 'direct subclasses', 'inflection'), ('oc:Instance', 'individual instances', 'inflection'),
          ('oc:DefaultValue', 'default values', 'inflection'), ('oc:IntermediateRepresentation', 'intermediate representations', 'inflection'),
          ('oc:KnowledgeSource', 'sources of knowledge', 'inflection'), ('oc:OntologicalCommitment', 'ontological commitments', 'inflection'),
          ('oc:LanguageTag', 'language tags', 'inflection'), ('oc:Iri', 'Internationalized Resource Identifiers', 'inflection'),
          ('oc:Uri', 'URI', 'abbreviation'), ('oc:OntologyRequirement', 'ontology requirements', 'inflection'),
          ('oc:OntologyRequirement', 'ontological requirements', 'inflection'),
          ('oc:OntologyRequirementsSpecificationDocument', 'specification document', 'synonym'),
          ('oc:Owl2El', 'EL++ Update', 'variant')]
for eid, form, ftype in ATTACH:
    if form == 'EL++ Update':
        continue
    add_form(first_meaning(eid), form, ftype, meanings[first_meaning(eid)]['passage_id'])
# alternative labels of BFO resources
for r in bfo:
    c = curie(r['iri'])
    if c in entities and meaning_of.get(c):
        for alt, lang in r['altlabels']:
            if alt and (alt.lower(), 'en') not in all_forms:
                add_form(first_meaning(c), alt, 'synonym', meanings[first_meaning(c)]['passage_id'])

# 7. Structure: superclasses, domains and ranges, links of rules and notions.
SUPER = {
    'obo:BFO_0000001': 'owl:Thing', 'oc:Reasoner': 'oc:OntologyTool', 'oc:Ontology': 'obo:IAO_0000030', 'oc:KnowledgeBase': 'obo:IAO_0000030',
    'oc:CompletenessTheorem': 'obo:IAO_0000030', 'oc:OntologyAxiom': 'obo:IAO_0000030', 'oc:Terminology': 'obo:IAO_0000030',
    'oc:OntologyRequirement': 'obo:IAO_0000033', 'oc:MotivatingScenario': 'obo:IAO_0000030',
    'oc:OntologyPurpose': 'obo:IAO_0000030', 'oc:OntologyScope': 'obo:IAO_0000030', 'oc:NamingConvention': 'obo:IAO_0000033',
    'oc:ModellingRule': 'obo:IAO_0000033', 'oc:OntologyPrinciple': 'obo:IAO_0000033', 'oc:PrincipleSet': 'obo:IAO_0000310',
    'oc:DevelopmentArtefact': 'obo:IAO_0000030', 'oc:LanguageSpecification': 'obo:IAO_0000310',
    'oc:OntologyVersion': 'obo:IAO_0000030', 'oc:DevelopmentActivityList': 'obo:IAO_0000030',
    'oc:LifeCycleModel': 'obo:IAO_0000104', 'oc:OntologyDevelopmentMethod': 'obo:IAO_0000104',
    'oc:HierarchyApproach': 'obo:IAO_0000104', 'oc:KnowledgeAcquisitionTechnique': 'obo:IAO_0000104',
    'oc:VocabularyTerm': 'obo:IAO_0000030', 'oc:FrameOfReference': 'obo:IAO_0000030', 'oc:DevelopmentGoal': 'obo:IAO_0000005',
    'oc:Pitfall': 'obo:IAO_0000030', 'oc:FrameClass': 'obo:IAO_0000030', 'oc:Slot': 'obo:IAO_0000030',
    'oc:Facet': 'obo:IAO_0000030', 'oc:SlotCardinality': 'oc:Facet', 'oc:SlotDomain': 'oc:Facet', 'oc:SlotRange': 'oc:Facet',
    'oc:SlotValueType': 'oc:Facet', 'oc:DefaultValue': 'oc:Facet', 'oc:InverseSlot': 'oc:Slot', 'oc:Instance': 'obo:IAO_0000030',
    'oc:ClassHierarchy': 'obo:IAO_0000030', 'oc:DirectSubclass': 'oc:FrameClass', 'oc:SiblingClasses': 'obo:IAO_0000030',
    'oc:MultipleInheritance': 'oc:ModellingNotion', 'oc:ImportanceLevel': 'obo:IAO_0000030', 'oc:LevelOfFormality': 'obo:IAO_0000030',
    'oc:Granularity': 'obo:IAO_0000030', 'oc:OntologicalCommitment': 'obo:IAO_0000030', 'oc:LanguageFeature': 'obo:IAO_0000030',
    'oc:ModellingNotion': 'obo:IAO_0000030', 'oc:DomainOfDiscourse': 'owl:Thing', 'oc:SpecificationProperty': 'owl:Thing',
    'oc:LifeCycleState': 'owl:Thing', 'oc:DevelopmentActivityOrStep': 'owl:Thing', 'oc:OntologyRole': 'obo:BFO_0000023',
    'oc:KnowledgeSource': 'owl:Thing', 'oc:OntologyTool': 'obo:IAO_0000010', 'oc:EnvironmentFunction': 'obo:BFO_0000034',
    'oc:ContentNegotiation': 'obo:BFO_0000015', 'oc:Sprint': 'obo:BFO_0000015',
}
for c, sup in SUPER.items():
    if c in entities:
        add_fact(c, 'rdfs:subClassOf', sup, sorted(meanings[m]['passage_id'] for m in meaning_of[c])[0])
        log['superclass'] += 1

# BFO object properties: domain and range from the OWL source; a union gives its least common BFO ancestor.
parent = {}
for r in bfo:
    if r['type'] == 'Class' and r['sub']:
        parent[curie(r['iri'])] = curie(r['sub'][0])


def chain(c):
    out = [c]
    while out[-1] in parent:
        out.append(parent[out[-1]])
    return out


def lca(members):
    chains = [chain(curie(m)) for m in members]
    for c in chains[0]:
        if all(c in ch for ch in chains):
            return c
    return 'obo:BFO_0000001'


for r in bfo + iao:
    c = curie(r['iri'])
    if c not in entities or entities[c]['kind'] != 'object_property':
        continue
    pid = sorted(meanings[m]['passage_id'] for m in meaning_of[c])[0]
    for prop, values in (('rdfs:domain', r['domain']), ('rdfs:range', r['range'])):
        for v in values:
            target = lca(v[6:].split('|')) if v.startswith('union:') else curie(v)
            if target in entities:
                add_fact(c, prop, target, pid)
    for inv in r['inverse']:
        if curie(inv) in entities:
            add_fact(c, 'owl:inverseOf', curie(inv), pid)
    for sp in r['subprop']:
        if curie(sp) in entities:
            add_fact(c, 'rdfs:subPropertyOf', curie(sp), pid)
for r in bfo + iao:
    c = curie(r['iri'])
    if c in entities and entities[c]['kind'] == 'class':
        pid = sorted(meanings[m]['passage_id'] for m in meaning_of[c])[0]
        for sup in r['sub']:
            if curie(sup) in entities:
                add_fact(c, 'rdfs:subClassOf', curie(sup), pid)
        for d in r['disjoint']:
            if curie(d) in entities:
                add_fact(c, 'owl:disjointWith', curie(d), pid)
# Every IAO and BFO element is declared in its ontology.
for r in iao:
    c = curie(r['iri'])
    if c and c.startswith(('obo:IAO_', 'obo:BFO_00001', 'oio:', 'obo:OMO_', 'obo:RO_', 'obo:OBI_', 'obo:COB_', 'obo:APOLLO', 'obo:PATO_', 'obo:UO_')) and c in entities:
        add_fact(c, 'oc:declaredIn', 'oc:IaoOntology', sorted(meanings[m]['passage_id'] for m in meaning_of[c])[0])
for r in bfo:
    c = curie(r['iri'])
    if c and c in entities:
        add_fact(c, 'oc:declaredIn', 'oc:BfoOntology', sorted(meanings[m]['passage_id'] for m in meaning_of[c])[0])

# Rules, goals, roles and notions linked to the method that states them and to what they constrain.
LINKS = [
    ('oc:OntologyDeveloper', 'oc:describedIn', 'oc:LotMethodology'), ('oc:KnowledgeEngineer', 'oc:describedIn', 'oc:Methontology'),
    ('oc:Methontology', 'oc:rejectsLifeCycle', 'oc:WaterfallLifeCycle'), ('oc:Methontology', 'oc:rejectsLifeCycle', 'oc:IncrementalLifeCycle'),
    ('oc:Concision', 'oc:describedIn', 'oc:Methontology'), ('oc:PartialCompleteness', 'oc:describedIn', 'oc:Methontology'),
    ('oc:SpecificationConsistency', 'oc:describedIn', 'oc:Methontology'), ('oc:LexicalSyntacticAnalyzer', 'oc:describedIn', 'oc:Methontology'),
    ('oc:OntologyBrowser', 'oc:describedIn', 'oc:Methontology'), ('oc:DefinitionSearcher', 'oc:describedIn', 'oc:Methontology'),
    ('oc:TopDownApproach', 'oc:describedIn', 'oc:Ontology101Method'), ('oc:BottomUpApproach', 'oc:describedIn', 'oc:Ontology101Method'),
    ('oc:ForwardChaining', 'oc:describedIn', 'oc:JenaInference'), ('oc:BackwardChaining', 'oc:describedIn', 'oc:JenaInference'),
]
for g in ('oc:GoalShareUnderstanding', 'oc:GoalReuseDomainKnowledge', 'oc:GoalExplicitAssumptions', 'oc:GoalSeparateKnowledge',
          'oc:GoalAnalyzeKnowledge'):
    LINKS.append((g, 'oc:describedIn', 'oc:Ontology101Method'))
CONSTRAINS = {
    'oc:MR101-NoSingleModel': 'oc:Ontology', 'oc:MR101-Iterative': 'oc:Ontology101Method', 'oc:MR101-NounsVerbs': 'oc:FrameClass',
    'oc:MR101-IsATest': 'oc:IsARelation', 'oc:MR101-SlotGeneralClass': 'oc:Slot', 'oc:MR101-DropSubclass': 'oc:SlotDomain',
    'oc:MR101-UseSuperclass': 'oc:SlotRange', 'oc:MR101-SingularPlural': 'oc:ClassHierarchy', 'oc:MR101-Transitive': 'oc:IsARelation',
    'oc:MR101-SiblingLevel': 'oc:SiblingClasses', 'oc:MR101-OneSubclass': 'oc:DirectSubclass', 'oc:MR101-TooManySubclasses': 'oc:DirectSubclass',
    'oc:MR101-NewClassReason': 'oc:FrameClass', 'oc:MR101-TerminologicalHierarchy': 'oc:ClassHierarchy', 'oc:MR101-ClassOrValue': 'oc:SlotValue',
    'oc:MR101-StableMembership': 'oc:Instance', 'oc:MR101-IndividualsMostSpecific': 'oc:Instance', 'oc:MR101-NaturalHierarchyClasses': 'oc:FrameClass',
    'oc:MR101-RecordDecisions': 'oc:Documentation', 'oc:MR101-NoKindWords': 'oc:NamingConvention',
    'oc:GF-ScenarioRequired': 'oc:MotivatingScenario', 'oc:GF-Stratify': 'oc:CompetencyQuestion', 'oc:GF-JustifyByQuestion': 'oc:InformalCompetencyQuestion',
    'oc:GF-TermsCoverQuestions': 'oc:Terminology', 'oc:GF-AxiomsSufficient': 'oc:OntologyAxiom', 'oc:GF-AxiomsGiveMeaning': 'oc:OntologyAxiom',
    'oc:GF-PreserveTheorems': 'oc:CompletenessTheorem', 'oc:METH-EvaluateEarly': 'oc:Evaluation', 'oc:METH-ReuseDefinitions': 'oc:Integration',
    'oc:METH-JustifyMissing': 'oc:Integration', 'oc:LOT-ValidateRequirements': 'oc:OntologyRequirement', 'oc:Monohierarchy': 'oc:ClassHierarchy',
}
STATED = {'MR101': 'oc:Ontology101Method', 'GF': 'oc:GruningerFoxMethod', 'METH': 'oc:Methontology', 'LOT': 'oc:LotMethodology'}
for r, target in CONSTRAINS.items():
    if r in entities and target in entities:
        pid = sorted(meanings[m]['passage_id'] for m in meaning_of[r])[0]
        LINKS.append((r, 'oc:constrains', target))
        pre = r.split(':')[1].split('-')[0]
        if pre in STATED:
            LINKS.append((r, 'oc:describedIn', STATED[pre]))
for s, p, o in LINKS:
    if s in entities and o in entities:
        add_fact(s, p, o, sorted(meanings[m]['passage_id'] for m in meaning_of[s])[0])

# Object properties of the oc namespace: domain and range from the classes of their asserted uses.
types = defaultdict(set)
for f in rec['facts']:
    s, p, o = f['triple']
    if p == 'rdf:type' and not o.startswith('owl:'):
        types[s].add(o)
supers = defaultdict(set)
for f in rec['facts']:
    s, p, o = f['triple']
    if p == 'rdfs:subClassOf':
        supers[s].add(o)


def closure(classes):
    out, todo = set(), list(classes)
    while todo:
        c = todo.pop()
        if c not in out:
            out.add(c)
            todo.extend(supers.get(c, ()))
    return out


def common_class(terms):
    sets = [closure(types[t]) for t in terms if types[t]]
    if not sets or len(sets) < len(terms):
        return 'owl:Thing'
    common = set.intersection(*sets)
    if not common:
        return 'owl:Thing'
    # most specific: a class none of whose subclasses is in common
    for c in sorted(common):
        if not any(c in supers.get(d, ()) for d in common if d != c):
            return c
    return 'owl:Thing'


uses = defaultdict(lambda: ([], []))
for f in rec['facts']:
    s, p, o = f['triple']
    if f.get('object_kind', 'entity') == 'entity':
        uses[p][0].append(s)
        uses[p][1].append(o)
for eid, e in list(entities.items()):
    if e['kind'] != 'object_property' or not eid.startswith('oc:'):
        continue
    have = {(t[0][1]) for t in fact_keys if t[0][0] == eid and t[0][1] in ('rdfs:domain', 'rdfs:range')}
    pid = sorted(meanings[m]['passage_id'] for m in meaning_of[eid])[0]
    subj, obj = uses.get(eid, ([], []))
    if eid in ('oc:describedIn', 'oc:constrains'):
        subj, obj = [], []
    if 'rdfs:domain' not in have:
        add_fact(eid, 'rdfs:domain', common_class(sorted(set(subj))) if subj else 'owl:Thing', pid)
    if 'rdfs:range' not in have:
        add_fact(eid, 'rdfs:range', common_class(sorted(set(obj))) if obj else 'owl:Thing', pid)


# Object properties of the imported vocabularies without a domain or range in the source: owl:Thing.
have_dr = {(k[0][0], k[0][1]) for k in fact_keys if k[0][1] in ('rdfs:domain', 'rdfs:range')}
for eid, e in entities.items():
    if e['kind'] == 'object_property' and meaning_of.get(eid):
        pid = sorted(meanings[m]['passage_id'] for m in meaning_of[eid])[0]
        for prop in ('rdfs:domain', 'rdfs:range'):
            if (eid, prop) not in have_dr:
                add_fact(eid, prop, 'owl:Thing', pid)
                log['owl_thing_' + prop] += 1

# 8. Rules of the sources.
RULES = [
    dict(rule_id='oc:rule-monohierarchy', version=1, kind='kb', stratum=1, priority=3, passage_id='psg:S030:2.7',
         condition='A class has two different asserted superclasses other than owl:Thing.',
         action='Record that the class breaks the monohierarchy principle; move one parent to an inferred link or to a role.',
         head_predicate='oc:breaksPrinciple', exceptions=[],
         body_sql="SELECT a.subject AS subject, 'oc:breaksPrinciple' AS predicate, 'oc:Monohierarchy' AS object, 'entity' AS object_kind, "
                  "json_array(a.fact_id, b.fact_id) AS premises FROM active_fact a JOIN active_fact b ON b.subject=a.subject "
                  "AND b.predicate='rdfs:subClassOf' AND b.origin='asserted' AND b.object>a.object "
                  "WHERE a.predicate='rdfs:subClassOf' AND a.origin='asserted' AND a.object<>'owl:Thing' AND b.object<>'owl:Thing' "
                  "AND a.object<>a.subject AND b.object<>b.subject "
                  "GROUP BY a.subject"),
    dict(rule_id='oc:rule-multiple-domains', version=1, kind='kb', stratum=1, priority=4,
         passage_id='psg:S035:panelsStayOpen-heading18',
         condition='A property has two different asserted domain statements.',
         action='Flag pitfall P19: the domain is the intersection of both classes; state one domain or a union class.',
         head_predicate='oc:showsPitfall', exceptions=[],
         body_sql="SELECT a.subject AS subject, 'oc:showsPitfall' AS predicate, 'oc:P19' AS object, 'entity' AS object_kind, "
                  "json_array(a.fact_id, b.fact_id) AS premises FROM active_fact a JOIN active_fact b ON b.subject=a.subject "
                  "AND b.predicate=a.predicate AND b.origin='asserted' AND b.object>a.object "
                  "WHERE a.predicate IN ('rdfs:domain','rdfs:range') AND a.origin='asserted' GROUP BY a.subject"),
    dict(rule_id='oc:rule-gf-stage-input', version=1, kind='kb', stratum=0, priority=5, passage_id='psg:S026:1',
         condition='A step of the Grüninger and Fox method produces an artefact, and another step of the method comes after it.',
         action='Derive that the artefact is an input of the later step.', exceptions=[],
         body=[['?s1', 'oc:stepOf', 'oc:GruningerFoxMethod'], ['?s1', 'oc:precedes', '?s2'], ['?s2', 'oc:stepOf', 'oc:GruningerFoxMethod'],
               ['?s1', 'oc:produces', '?a']],
         head=['?a', 'oc:stageInputOf', '?s2']),
]
for rid in ('oc:rule-disjoint-superclasses', 'oc:rule-subclass-of-two-disjoint-pitfall'):
    old = next(r for r in rec['rules'] if r['rule_id'] == rid)
    new = copy.deepcopy(old)
    new.update(version=2, filters=[['?c', '<>', 'owl:Nothing']])
    RULES.append(new)
for r in RULES:
    rec['rules'].append(r)
    log['rule'] += 1

# 9. Form decisions for parser candidates that are no terms of the KB.
parser = json.load(open(S / 'parser_terms.json'))
known_forms = {k[0] for k in all_forms}
EXCLUDED_TERMS = {'SNOMED CT'}
META = {'Additional information', 'Applications which use this media type', 'Author/Change controller', 'Authors', 'Back to Top',
        'Contact', 'Contributors', 'Contributors: (in alphabetical order', 'Editors', 'Encoding considerations', 'Errata', 'Feedback',
        'File extension(s', 'Former editors', 'Implementation report', 'Intended usage', 'Interoperability considerations',
        'Latest Recommendation', 'Latest Version', "Latest editor's draft", 'Latest published version', 'Latest version',
        'Latest version (series 2', 'Macintosh file type code(s', 'Magic number(s', 'Optional parameters',
        'Person & email address to contact for further information', 'Previous Editor', 'Previous Editors', 'Previous Recommendation',
        'Previous versions', 'Published specification', 'Register MIME', 'Required parameters', 'Restrictions on usage',
        'Security considerations', 'Subtype name', 'Test Suite', 'Test suite', 'This version', 'Type name', 'Version History',
        'Document Status', 'Repository', 'Basic conformance', 'Full conformance', 'MIME Consistency', 'Has Domain', 'Has Range',
        'Instance Of', 'Superclass Of', 'Type of Term', 'Name', 'See', 'NAMESPACE', 'Triples in Graphs', 'Triples in XML',
        'Advanced SHACL-SPARQL', 'Previous Editors'}
INDEX = {'can be qualified with', 'described with properties', 'has domain', 'has inverse', 'has range', 'has sub-properties',
         'has subclass', 'has subclasses', 'has super-properties', 'in range of', 'is subclass of', 'qualifies', 'PROV-DM term'}
SYNTAX = {'//', '@prefix pre: <http://domain/url#>', 'Default', 'Full', 'Simple'}
decisions = []
for term, sources in parser.items():
    if term.lower() in known_forms or term in EXCLUDED_TERMS:
        continue
    if term in META:
        d, reason = 'not_a_term', 'Label of document metadata, of a media type registration field or of a section heading.'
    elif term in INDEX:
        d, reason = 'not_a_term', 'Label of the cross-reference index of the source, not a term of the vocabulary.'
    elif term in SYNTAX:
        d, reason = 'out_of_scope', 'Syntax token or configuration name of one tool; the tool is cited as a reference only.'
    else:
        d, reason = 'out_of_scope', 'Key or title of a cited document, a standard, a person or an organization; the KB cites sources through its source register.'
    decisions.append(dict(written_form=term, language='en', decision=d, reason=reason))
for label in obsolete_labels:
    if label.lower() not in known_forms:
        decisions.append(dict(written_form=label, language='en', decision='out_of_scope',
                              reason='Obsolete or deprecated term of the source ontology.'))
for bad in ('xsd:xxx', 'xsd:xstrig', 'xsd:strings', 'xsd:signedInt', 'xsd:dateType', 'xsd:dateTimes', 'xsd:booleans',
            'xsd:Boolean', 'XSD:Long'):
    decisions.append(dict(written_form=bad, language='zxx', decision='not_a_term',
                          reason='Placeholder, plural or misspelled prefixed name in the source text; no XML Schema datatype has this name.'))
rec.setdefault('decisions', [])
seen = {(d['written_form'], d['language']) for d in rec['decisions']}
for d in decisions:
    if (d['written_form'], d['language']) not in seen:
        rec['decisions'].append(d)
        seen.add((d['written_form'], d['language']))
        log['decision'] += 1

# 9b. Own-word rewrites after the overlap check.
REWRITE = json.load(open(S / 'it2/rewrites.json'))
for m in rec['meanings']:
    if m['meaning_id'] in REWRITE:
        m['definition'] = REWRITE.pop(m['meaning_id'])
        log['rewrite'] += 1
assert not REWRITE, REWRITE

# 10. Summaries of cited passages: own words from the meanings that cite the passage.
cited = defaultdict(list)
for m in rec['meanings']:
    cited[m['passage_id']].append(m)
label_of = {}
for f in rec['forms']:
    if f['form_type'] == 'canonical':
        label_of.setdefault(f['meaning_id'], f['written_form'])
HAND = json.load(open(S / 'it2/summaries.json')) if (S / 'it2/summaries.json').exists() else {}
cited_any = set(cited) | {f['passage_id'] for f in rec['facts']} | {r['passage_id'] for r in rec['rules']} | {f['passage_id'] for f in rec['forms'] if f.get('passage_id')}
for pid in sorted(cited_any):
    p = passages.get(pid)
    if p is None or p.get('summary'):
        continue
    if pid in HAND:
        p['summary'] = HAND[pid]
        log['summary_hand'] += 1
        continue
    ms = [m for m in cited.get(pid, []) if m.get('definition_status') != 'pointer']
    if not ms and pid.startswith('psg:S031:') and cited.get(pid):
        m = cited[pid][0]
        p['summary'] = ('The resource declares the term ' + label_of.get(m['meaning_id'], m['entity_id']) +
                        ' with its label, its textual definition and its axioms.')
        log['summary_resource'] += 1
        continue
    if not ms:
        continue
    if len(ms) == 1:
        name = label_of.get(ms[0]['meaning_id'], ms[0]['entity_id'])
        if len(name.split()) >= 5:
            name = ms[0]['entity_id']
        p['summary'] = 'The section defines ' + name + '. ' + ms[0]['definition']
    else:
        names = [label_of.get(m['meaning_id'], m['entity_id']) if len(label_of.get(m['meaning_id'], '').split()) < 5 else m['entity_id'] for m in ms]
        p['summary'] = 'The section introduces ' + ', '.join(names[:-1]) + ' and ' + names[-1] + '.'
    log['summary_generated'] += 1

for pid, text in json.load(open(S / 'it2/summary_rewrites.json')).items():
    passages[pid]['summary'] = text
    log['summary_rewrite'] += 1

json.dump(rec, open(S / 'it2/records_it2.json', 'w'), ensure_ascii=False, indent=1, sort_keys=True)
json.dump(dict(log), sys.stdout, indent=1)

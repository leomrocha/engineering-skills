import json
from pathlib import Path
from common import E, F, manual, SOURCES, WORK_DIR

W = WORK_DIR / 'oc'
OBO = 'http://purl.obolibrary.org/obo/'
KIND = {'Class': 'class', 'ObjectProperty': 'object_property', 'DatatypeProperty': 'datatype_property',
        'AnnotationProperty': 'annotation_property', 'NamedIndividual': 'individual'}

BFO = {
    'BFO_0000001': 'An entity is anything that exists, has existed or will exist.',
    'BFO_0000002': 'A continuant is an entity that persists through time with its identity and has no temporal parts.',
    'BFO_0000003': 'An occurrent is an entity that unfolds in time, or a region of time or spacetime; it has temporal parts.',
    'BFO_0000004': 'An independent continuant is a continuant that bears dependent entities and depends on no other entity to exist.',
    'BFO_0000006': 'A spatial region is a continuant part of space of zero to three dimensions.',
    'BFO_0000008': 'A temporal region is an occurrent that is a part of time.',
    'BFO_0000009': 'A two-dimensional spatial region is a spatial region that is a surface.',
    'BFO_0000011': 'A spatiotemporal region is an occurrent that is a part of spacetime.',
    'BFO_0000015': 'A process is an occurrent that happens in time, has temporal parts and has at least one material participant.',
    'BFO_0000016': 'A disposition is a realizable entity that exists because of the physical make-up of its bearer and shows in processes under some conditions.',
    'BFO_0000017': 'A realizable entity is a specifically dependent continuant that can be realized in processes in which its bearer takes part.',
    'BFO_0000018': 'A zero-dimensional spatial region is a spatial region that is a point.',
    'BFO_0000019': 'A quality is a specifically dependent continuant that is fully present whenever its bearer exists and needs no process to be realized.',
    'BFO_0000020': 'A specifically dependent continuant is a continuant that depends on one or more specific independent continuants to exist.',
    'BFO_0000023': 'A role is a realizable entity that its bearer has because of external circumstances, not because of its physical make-up.',
    'BFO_0000024': 'A fiat object part is a material part of an object whose boundaries come from convention, not from a physical gap.',
    'BFO_0000026': 'A one-dimensional spatial region is a spatial region that is a line.',
    'BFO_0000027': 'An object aggregate is a material entity whose members are separate objects.',
    'BFO_0000028': 'A three-dimensional spatial region is a spatial region with volume.',
    'BFO_0000029': 'A site is an immaterial entity that is a three-dimensional hollow bounded by material entities.',
    'BFO_0000030': 'An object is a material entity with natural boundaries that holds together as one causal unit.',
    'BFO_0000031': 'A generically dependent continuant is a continuant that depends on some bearer and can move to another bearer by copying.',
    'BFO_0000034': 'A function is a disposition that exists because of the design or the evolution of its bearer.',
    'BFO_0000035': 'A process boundary is an occurrent without temporal parts that is a temporal boundary of a process.',
    'BFO_0000038': 'A one-dimensional temporal region is a temporal region with extension in time.',
    'BFO_0000040': 'A material entity is an independent continuant that has matter as a part whenever it exists.',
    'BFO_0000140': 'A continuant fiat boundary is an immaterial boundary of zero, one or two dimensions.',
    'BFO_0000141': 'An immaterial entity is an independent continuant that contains no matter.',
    'BFO_0000142': 'A fiat line is a one-dimensional continuant fiat boundary.',
    'BFO_0000145': 'A relational quality is a quality that has two or more bearers at the same time.',
    'BFO_0000146': 'A fiat surface is a two-dimensional continuant fiat boundary.',
    'BFO_0000147': 'A fiat point is a zero-dimensional continuant fiat boundary.',
    'BFO_0000148': 'A zero-dimensional temporal region is a temporal region without extension, made of instants.',
    'BFO_0000182': 'A history is the process that is the sum of all processes in the spatiotemporal region of one material entity or site.',
    'BFO_0000202': 'A temporal interval is a one-dimensional temporal region without gaps.',
    'BFO_0000203': 'A temporal instant is a zero-dimensional temporal region of one point in time.',
    'BFO_0000054': 'x has realization y when the process y realizes the realizable entity x.',
    'BFO_0000055': 'A process realizes a realizable entity when the process is the expression of that entity.',
    'BFO_0000056': 'A continuant participates in a process when it takes part in that process.',
    'BFO_0000057': 'A process has participant x when the continuant x takes part in it.',
    'BFO_0000058': 'A generically dependent continuant is concretized by a specifically dependent continuant that carries it.',
    'BFO_0000059': 'A specifically dependent continuant concretizes a generically dependent continuant when it carries it in a bearer.',
    'BFO_0000062': 'An occurrent is preceded by another when the other ends before it begins.',
    'BFO_0000063': 'An occurrent precedes another when it ends before the other begins.',
    'BFO_0000066': 'A process occurs in a material entity or site when it happens within it.',
    'BFO_0000084': 'A generically dependent continuant generically depends on an independent continuant that carries a copy of it.',
    'BFO_0000101': 'An independent continuant is carrier of a generically dependent continuant that depends on it.',
    'BFO_0000108': 'An entity exists at a temporal region when it exists during that region.',
    'BFO_0000115': 'An object aggregate has member part x when the object x is one of its members.',
    'BFO_0000117': 'An occurrent has occurrent part x when x is a part of it.',
    'BFO_0000121': 'An occurrent has temporal part x when x is the part of it during a part of its time.',
    'BFO_0000124': 'An independent continuant is location of another when the other is inside its region.',
    'BFO_0000127': 'A material entity is material basis of a disposition when it grounds that disposition.',
    'BFO_0000129': 'An object is member part of an object aggregate when it is one of its members.',
    'BFO_0000132': 'An occurrent is occurrent part of another when it is a part of the other.',
    'BFO_0000139': 'An occurrent is temporal part of another when it is the other during a part of its time.',
    'BFO_0000153': 'A spatiotemporal region temporally projects onto the temporal region that is its extent in time.',
    'BFO_0000171': 'An independent continuant is located in another when its region is inside the region of the other.',
    'BFO_0000176': 'A continuant is continuant part of another when it is a part of the other at some time.',
    'BFO_0000178': 'A continuant has continuant part x when x is a part of it at some time.',
    'BFO_0000183': 'A material entity or site environs a process that occurs in it.',
    'BFO_0000184': 'A history is history of the material entity or site whose processes it sums.',
    'BFO_0000185': 'A material entity or site has history x when x is the sum of its processes.',
    'BFO_0000194': 'An independent continuant is specifically depended on by a dependent continuant that needs it to exist.',
    'BFO_0000195': 'A specifically dependent continuant specifically depends on an entity that it needs to exist.',
    'BFO_0000196': 'An independent continuant is bearer of a specifically dependent continuant that inheres in it.',
    'BFO_0000197': 'A specifically dependent continuant inheres in its bearer.',
    'BFO_0000199': 'An occurrent occupies temporal region x when x is its extent in time.',
    'BFO_0000200': 'An occurrent occupies spatiotemporal region x when x is its extent in spacetime.',
    'BFO_0000210': 'An independent continuant occupies spatial region x when x is its extent in space.',
    'BFO_0000216': 'A spatiotemporal region spatially projects onto a spatial region that is its extent in space at a time.',
    'BFO_0000218': 'A disposition has material basis x when the material entity x grounds it.',
    'BFO_0000221': 'A temporal instant is first instant of a temporal region that starts with it.',
    'BFO_0000222': 'A temporal region has first instant x when it starts with the instant x.',
    'BFO_0000223': 'A temporal instant is last instant of a temporal region that ends with it.',
    'BFO_0000224': 'A temporal region has last instant x when it ends with the instant x.',
}

IAO = {
    'IAO_0000030': 'An information content entity is a generically dependent continuant that is about something.',
    'IAO_0000027': 'A data item is an information content entity that represents a measurement, observation or other fact as data.',
    'IAO_0000033': 'A directive information entity is an information content entity that says what should happen: a plan, objective or action.',
    'IAO_0000104': 'A plan specification is a directive information entity with action specifications and objectives that a process can carry out.',
    'IAO_0000005': 'An objective specification is a directive information entity that states the intended result of a process.',
    'IAO_0000007': 'An action specification is a directive information entity that describes an action to perform.',
    'IAO_0000001': 'A conditional specification is a directive information entity that states what to do when a condition holds.',
    'IAO_0000055': 'A rule is a conditional specification that holds a condition and a consequence.',
    'IAO_0000064': 'An algorithm is a plan specification that describes inputs, outputs and a finite sequence of steps to transform them.',
    'IAO_0000010': 'Software is a plan specification written as computer instructions.',
    'IAO_0000098': 'A data format specification is a directive information entity that states how data are written and read.',
    'IAO_0000300': 'A textual entity is an information content entity made of words and characters.',
    'IAO_0000310': 'A document is a collection of information content entities intended to be read together as one unit.',
    'IAO_0000314': 'A document part is an information content entity that is part of a document.',
    'IAO_0000311': 'A publication is a document that a publisher made available.',
    'IAO_0000088': 'A report is a document that gives information on a specific topic or activity.',
    'IAO_0000301': 'A citation is a textual entity that identifies a source document.',
    'IAO_0000028': 'A symbol is an information content entity that is a mark or sign with an agreed meaning.',
    'IAO_0000129': 'A version number is a symbol that identifies one version of an artefact.',
    'IAO_0020000': 'An identifier is an information content entity that names one entity and distinguishes it from others.',
    'IAO_0000578': 'A centrally registered identifier is an identifier assigned and kept by a central registry.',
    'IAO_0000102': 'Data about an ontology part is a data item that describes a class, property or other element of an ontology.',
    'IAO_0000078': 'A curation status specification states how far the definition and metadata of an ontology term are finished.',
    'IAO_0000225': 'An obsolescence reason specification states why an ontology term became obsolete.',
    'IAO_0000409': 'A denotator type states the kind of thing that an ontology term denotes, such as a universal or a defined class.',
    'IAO_8000000': 'An ontology module is a part of an ontology released or edited as one file.',
    'IAO_8000001': 'A base ontology module holds the axioms of an ontology about its own terms, without imported axioms.',
    'IAO_8000002': 'An editors ontology module is the file in which the editors change the ontology.',
    'IAO_8000003': 'A main release ontology module is the primary released file of an ontology.',
    'IAO_8000004': 'A bridge ontology module holds axioms that link the terms of two ontologies.',
    'IAO_8000005': 'An import ontology module holds the terms and axioms taken from another ontology.',
    'IAO_8000006': 'A subset ontology module holds a selection of the terms of an ontology.',
    'IAO_8000013': 'A reasoned ontology module holds the axioms inferred by a reasoner.',
    'IAO_8000014': 'A generated ontology module is produced by a program, not edited by hand.',
    'IAO_8000015': 'A template generated ontology module is produced from a table template.',
    'IAO_0000120': 'Metadata complete is a curation status: the term has all its metadata but still needs review.',
    'IAO_0000121': 'Organizational term is a curation status for a term that only groups other terms.',
    'IAO_0000122': 'Ready for release is a curation status: the term is complete and reviewed.',
    'IAO_0000123': 'Metadata incomplete is a curation status: the term misses some metadata.',
    'IAO_0000124': 'Uncurated is a curation status: nobody has worked on the term metadata.',
    'IAO_0000125': 'Pending final vetting is a curation status: the term waits for a last review.',
    'IAO_0000428': 'Requires discussion is a curation status: the term needs a decision by the editors.',
    'IAO_0000002': 'Example to be eventually removed is a curation status for a term kept only as an example.',
    'IAO_0000423': 'To be replaced with external ontology term is a curation status for a term that another ontology will provide.',
    'IAO_0000227': 'Terms merged is an obsolescence reason: the term was merged into another term.',
    'IAO_0000228': 'Term imported is an obsolescence reason: the term now comes from another ontology.',
    'IAO_0000229': 'Term split is an obsolescence reason: the term was split into several terms.',
    'IAO_0000410': 'Universal is a denotator type for a term that denotes a kind of thing in reality.',
    'IAO_0000420': 'Defined class is a denotator type for a class with necessary and sufficient conditions.',
    'IAO_0000421': 'Named class expression is a denotator type for a class name that abbreviates a class expression.',
    'IAO_0000136': 'An information content entity is about the entity that it describes or refers to.',
    'IAO_0000219': 'An information content entity denotes the entity that it names or points to.',
    'IAO_0000235': 'An entity is denoted by the information content entity that names it.',
    'IAO_0000142': 'An information content entity mentions an entity when it refers to it in passing.',
    'IAO_0000143': 'An entity is mentioned by an information content entity that refers to it.',
    'IAO_0000111': 'The editor preferred term is the label that the editors prefer for a term.',
    'IAO_0000112': 'An example of usage is a sentence that shows the use of a term.',
    'IAO_0000114': 'Has curation status links a term to its curation status.',
    'IAO_0000115': 'A definition is the textual definition of a term, in the form of necessary and sufficient conditions.',
    'IAO_0000116': 'An editor note is a note from the editors to other editors about a term.',
    'IAO_0000117': 'A term editor is the person who created or changed a term.',
    'IAO_0000118': 'An alternative label is another label of a term, such as a synonym.',
    'IAO_0000119': 'A definition source is the reference from which a definition was taken.',
    'IAO_0000231': 'Has obsolescence reason links an obsolete term to the reason of its obsolescence.',
    'IAO_0000232': 'A curator note is a note from a curator about a term.',
    'IAO_0000233': 'A term tracker item is a link to the issue that discussed a term.',
    'IAO_0000234': 'An ontology term requester is the person who asked for a new term.',
    'IAO_0000412': 'Imported from names the ontology from which a term was imported.',
    'IAO_0000600': 'An elucidation explains a primitive term that has no definition.',
    'IAO_0000589': 'An OBO foundry unique label is a label that is unique among all OBO ontologies.',
    'IAO_0006012': 'Scheduled for obsoletion on or after gives the date from which a term may become obsolete.',
    'IAO_0100001': 'Term replaced by names the term that replaces an obsolete term.',
    'IAO_0006011': 'May be identical to states that two terms may denote the same thing, pending a decision.',
    'IAO_0000700': 'Has ontology root term names a root term of an ontology.',
}

for sid, path, defs, dom in (('S029', 'bfo.json', BFO, 'bfo'), ('S031', 'iao.json', IAO, 'iao')):
    records = {r['iri'].rsplit('/', 1)[-1]: r for r in json.load(open(W / path))}
    for local, text in defs.items():
        r = records[local]
        key = f'{sid}:{local}'
        label = next((l for l, g in r['labels'] if g in (None, 'en')), local)
        manual(key, f'{r["kind"]} {local} ({label})')
        kind = KIND[r['kind']]
        facts = []
        for parent in r['sup']:
            pl = parent.rsplit('/', 1)[-1]
            if parent.startswith(OBO) and (pl in BFO or pl in IAO):
                facts.append(('rdfs:subClassOf' if kind == 'class' else 'rdfs:subPropertyOf', 'obo:' + pl))
        for inv in r['inv']:
            il = inv.rsplit('/', 1)[-1]
            if il in BFO or il in IAO:
                facts.append(('owl:inverseOf', 'obo:' + il))
        for t in r['types']:
            tl = t.rsplit('/', 1)[-1]
            if t.startswith(OBO) and tl in IAO:
                facts.append(('rdf:type', 'obo:' + tl))
            if t.endswith('#TransitiveProperty'):
                facts.append(('rdf:type', 'owl:TransitiveProperty'))
        E('obo:' + local, kind, dom, label, text, key, forms=[('obo:' + local, 'variant'), (local, 'variant', 'zxx')],
          facts=facts, iri=OBO + local)

# curation-status individuals are typed in the IAO file; obsolescence reasons and denotator types too
for local in ('IAO_0000120', 'IAO_0000121', 'IAO_0000122', 'IAO_0000123', 'IAO_0000124', 'IAO_0000125', 'IAO_0000428', 'IAO_0000002', 'IAO_0000423'):
    F('obo:' + local, 'rdf:type', 'obo:IAO_0000078', cite=f'S031:{local}')
for local in ('IAO_0000227', 'IAO_0000228', 'IAO_0000229'):
    F('obo:' + local, 'rdf:type', 'obo:IAO_0000225', cite=f'S031:{local}')
for local in ('IAO_0000410', 'IAO_0000420', 'IAO_0000421'):
    F('obo:' + local, 'rdf:type', 'obo:IAO_0000409', cite=f'S031:{local}')
F('obo:IAO_0000136', 'rdfs:domain', 'obo:IAO_0000030', cite='S031:IAO_0000136')

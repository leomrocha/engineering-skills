from common import E, F

T = 'rdf:type'
SUB = 'rdfs:subClassOf'

E('oc:VocabularyTerm', 'class', 'oe-representation', 'vocabulary term',
  'A vocabulary term is a named class, property or individual that a language specification or vocabulary defines for use in other ontologies.',
  'S001:1.4', forms=[('term', 'synonym'), ('terms', 'inflection')])
E('oc:ClassTerm', 'class', 'oe-representation', 'class term', 'A class term is a vocabulary term that names a class.', 'S005:2',
  facts=[(SUB, 'oc:VocabularyTerm')])
E('oc:PropertyTerm', 'class', 'oe-representation', 'property term', 'A property term is a vocabulary term that names a property.', 'S005:3',
  facts=[(SUB, 'oc:VocabularyTerm')])
E('oc:LanguageFeature', 'class', 'oe-representation', 'language feature',
  'A language feature is a construct, notion or mechanism that a language specification defines, other than a single vocabulary term.',
  'S006:2', forms=[('feature', 'synonym')])
E('oc:LanguageSpecification', 'class', 'oe-representation', 'language specification',
  'A language specification is a published document that defines a representation language, vocabulary or format.', 'S006:4',
  forms=[('recommendation', 'synonym'), ('standard', 'synonym')])
E('oc:OntologyTool', 'class', 'oe-tooling', 'ontology tool',
  'An ontology tool is software that edits, checks, reasons over, converts or publishes ontologies.', 'S025:4.5',
  forms=[('tool', 'synonym'), ('tools', 'inflection')])
E('oc:definedBy', 'object_property', 'oe-representation', 'defined by',
  'A vocabulary term or language feature is defined by the specification that gives its meaning.', 'S005:5.4',
  facts=[('rdfs:range', 'oc:LanguageSpecification')])
E('oc:prefixedName', 'datatype_property', 'oe-representation', 'prefixed name',
  'A prefixed name is the short written form of an IRI: a namespace prefix, a colon and a local name.', 'S004:2.4',
  forms=[('prefixed names', 'inflection'), ('CURIE', 'synonym'), ('QName', 'synonym')])
E('oc:specializes', 'object_property', 'oe-representation', 'specializes',
  'A term specializes another term when the specification states it as a subclass or sub-property of the other.', 'S005:3.4',
  facts=[(T, 'owl:TransitiveProperty'), ('owl:inverseOf', 'oc:generalizes')])
E('oc:generalizes', 'object_property', 'oe-representation', 'generalizes', 'A term generalizes another term that specializes it.', 'S005:3.4')
E('oc:hasCharacteristic', 'object_property', 'oe-representation', 'has characteristic',
  'A property term has a characteristic such as transitivity or symmetry stated by its specification.', 'S007:6.1')
E('oc:hasProfile', 'object_property', 'owl', 'has profile', 'A language has a profile when the profile is a defined syntactic subset of it.', 'S009:1',
  facts=[('owl:inverseOf', 'oc:profileOf')])
E('oc:profileOf', 'object_property', 'owl', 'profile of', 'A profile is a defined syntactic subset of a language.', 'S009:1')

SPEC = {
    'S001': ('RDF 1.1 Concepts', ['RDF Concepts'], 'rdf'), 'S002': ('RDF 1.2 Concepts', [], 'rdf'),
    'S003': ('RDF 1.1 Semantics', ['RDF Semantics'], 'rdf'), 'S004': ('Turtle', ['RDF 1.1 Turtle', 'Terse RDF Triple Language'], 'rdf'),
    'S005': ('RDF Schema', ['RDFS', 'RDF Schema 1.1'], 'rdf'), 'S006': ('OWL 2', ['OWL', 'OWL 2 Web Ontology Language'], 'owl'),
    'S007': ('OWL 2 Primer', [], 'owl'), 'S008': ('OWL 2 Structural Specification', ['OWL 2 functional-style syntax'], 'owl'),
    'S009': ('OWL 2 Profiles', [], 'owl'), 'S010': ('OWL 2 Direct Semantics', [], 'owl'),
    'S011': ('OWL 2 RDF-Based Semantics', [], 'owl'), 'S012': ('OWL 2 Mapping to RDF Graphs', [], 'owl'),
    'S013': ('SKOS Reference', ['SKOS', 'Simple Knowledge Organization System'], 'skos'), 'S014': ('SKOS Primer', [], 'skos'),
    'S015': ('OntoLex-Lemon', ['lemon', 'OntoLex'], 'ontolex'), 'S016': ('SHACL', ['Shapes Constraint Language'], 'shacl'),
    'S017': ('SHACL Advanced Features', ['SHACL-AF'], 'shacl'), 'S018': ('SPARQL 1.1 Query', ['SPARQL'], 'sparql'),
    'S019': ('SPARQL 1.1 Entailment Regimes', [], 'sparql'), 'S020': ('SWRL', ['Semantic Web Rule Language'], 'rules'),
    'S021': ('PROV-O', ['PROV Ontology'], 'prov'), 'S022': ('DCAT 3', ['DCAT', 'Data Catalog Vocabulary'], 'dcat'),
    'S023': ('DCMI Metadata Terms', ['Dublin Core', 'DCMI terms'], 'dcmi'),
}
for sid, (label, alts, dom) in SPEC.items():
    E('oc:spec-' + sid, 'individual', dom, label, f'{label} is a language specification of the Web ontology stack.', f'{sid}:Section 1' if sid == 'S023' else f'{sid}:1',
      forms=[(a, 'synonym') for a in alts], facts=[(T, 'oc:LanguageSpecification')])
F('oc:spec-S002', 'oc:revises', 'oc:spec-S001', cite='S002:1')
E('oc:revises', 'object_property', 'oe-representation', 'revises', 'A specification revises an earlier specification of the same language.', 'S002:1')


def term(sid, sec, prefixed, label, cls, definition, alts=(), facts=(), dom=None):
    prefix, local = prefixed.split(':')
    eid = f'oc:{prefix}-{local}'
    dom = dom or SPEC[sid][2]
    E(eid, 'individual', dom, label, definition, f'{sid}:{sec}',
      forms=[(prefixed, 'variant')] + [(a, 'synonym') for a in alts],
      facts=[(T, cls), ('oc:definedBy', 'oc:spec-' + sid), ('oc:prefixedName', prefixed, 'literal')] + list(facts))
    return eid


def feature(sid, sec, key, label, definition, alts=(), facts=(), dom=None):
    eid = 'oc:' + key
    E(eid, 'individual', dom or SPEC[sid][2], label, definition, f'{sid}:{sec}', forms=[(a, 'synonym') for a in alts],
      facts=[(T, 'oc:LanguageFeature'), ('oc:definedBy', 'oc:spec-' + sid)] + list(facts))
    return eid


C, P = 'oc:ClassTerm', 'oc:PropertyTerm'
spec = lambda a, b: ('oc:specializes', a)  # noqa: E731

# ---------------------------------------------------------------- RDF 1.1 / 1.2 concepts, semantics, Turtle
feature('S001', '3.1', 'RdfTriple', 'RDF triple', 'An RDF triple is a statement of a subject, a predicate and an object.', ['triple', 'triples', 'statement'])
feature('S001', '3', 'RdfGraph', 'RDF graph', 'An RDF graph is a set of RDF triples.', ['graph'])
feature('S001', '3.2', 'Iri', 'IRI', 'An IRI is a Unicode string that identifies a resource globally.', ['Internationalized Resource Identifier', 'IRIs'])
feature('S001', '3.3', 'RdfLiteral', 'literal', 'A literal is a value written as a lexical form with a datatype IRI and, for language-tagged strings, a language tag.', ['literals', 'RDF literal'])
feature('S001', '3.4', 'BlankNode', 'blank node', 'A blank node is a node of an RDF graph without an IRI; its identifier is local to one document.', ['blank nodes', 'bnode'])
feature('S001', '3.5', 'Skolemization', 'skolemization', 'Skolemization replaces blank nodes by new globally unique IRIs.', ['Skolem IRI'])
feature('S001', '4', 'RdfDataset', 'RDF dataset', 'An RDF dataset is a default graph and zero or more named graphs.', ['dataset', 'named graph'])
feature('S001', '5', 'Datatype', 'datatype', 'A datatype maps lexical forms to values.', ['datatypes'])
feature('S001', '1.4', 'RdfVocabulary', 'RDF vocabulary', 'An RDF vocabulary is a set of IRIs meant for use in RDF graphs, often sharing a namespace IRI.', ['vocabulary', 'namespace IRI'])
feature('S001', '1.7', 'Entailment', 'entailment', 'One graph entails another when every interpretation that satisfies the first also satisfies the second.', ['entails'])
feature('S001', '3.3', 'LanguageTag', 'language tag', 'A language tag gives the natural language of a string literal, following BCP 47.', ['language-tagged string'])
feature('S002', '3.6', 'TripleTerm', 'triple term', 'A triple term is an RDF triple used as the object of another triple.', ['triple terms', 'quoted triple'])
feature('S002', '1.5', 'Reifier', 'reifier', 'A reifier is a resource that stands for an occurrence of a triple term, to make statements about it.', ['reification'])
feature('S002', '3.4', 'DirectionalString', 'directional language-tagged string', 'A directional language-tagged string is a literal with a language tag and a base text direction.', ['base direction'])
feature('S002', '1.10', 'RdfVersionAnnouncement', 'RDF version announcement', 'An RDF version announcement tells a consumer which version of RDF a document uses.', ['version label'])
feature('S003', '5', 'SimpleInterpretation', 'simple interpretation', 'A simple interpretation maps IRIs and literals to resources and properties so that the truth of a graph can be decided.', ['interpretation', 'model theory'])
feature('S003', '5.2', 'SimpleEntailment', 'simple entailment', 'Simple entailment is entailment that uses only the graph structure, with blank nodes as existential variables.')
feature('S003', '8.1', 'RdfEntailment', 'RDF entailment', 'RDF entailment adds the meaning of the rdf vocabulary to simple entailment.')
feature('S003', '9.2', 'RdfsEntailment', 'RDFS entailment', 'RDFS entailment adds the meaning of the RDF Schema vocabulary, such as subclass and domain, to RDF entailment.')
feature('S003', '7.2', 'DatatypeEntailment', 'datatype entailment', 'Datatype entailment uses the value spaces of recognized datatypes.', ['D-entailment'])
feature('S003', '3', 'SemanticExtension', 'semantic extension', 'A semantic extension adds conditions on interpretations for some vocabulary, such as RDFS or OWL.')
feature('S004', '2', 'TurtleSyntax', 'Turtle syntax', 'Turtle is a compact text syntax for RDF graphs.', ['Turtle document'])
feature('S004', '2.4', 'PrefixDeclaration', 'prefix declaration', 'A prefix declaration binds a prefix label to a namespace IRI for use in prefixed names.', ['@prefix', 'PREFIX'])
feature('S004', '2.8', 'RdfCollection', 'RDF collection', 'An RDF collection is a closed list written with rdf:first and rdf:rest triples.', ['collection', 'RDF list'])

# ---------------------------------------------------------------- RDF Schema vocabulary
term('S005', '2.1', 'rdfs:Resource', 'RDFS resource', C, 'The class of everything that RDF describes.', ['resource'])
term('S005', '2.2', 'rdfs:Class', 'RDFS class', C, 'The class of all classes. A class is a set-like resource whose members are its instances.', ['class'])
term('S005', '2.3', 'rdfs:Literal', 'RDFS literal class', C, 'The class of literal values.')
term('S005', '2.4', 'rdfs:Datatype', 'RDFS datatype class', C, 'The class of datatypes; each datatype is also a subclass of rdfs:Literal.', facts=[spec('oc:rdfs-Class', 0)])
term('S005', '2.5', 'rdf:langString', 'language-tagged string datatype', C, 'The datatype of language-tagged string literals.')
term('S005', '2.6', 'rdf:HTML', 'HTML literal datatype', C, 'The datatype of HTML content as literals.')
term('S005', '2.7', 'rdf:XMLLiteral', 'XML literal datatype', C, 'The datatype of XML content as literals.')
term('S005', '2.8', 'rdf:Property', 'RDF property', C, 'The class of properties, the resources used as predicates.', ['property'])
term('S005', '3.1', 'rdfs:range', 'RDFS range', P, 'A range statement makes every value of the property an instance of the given class. It is an entailment, not a check.', ['range'])
term('S005', '3.2', 'rdfs:domain', 'RDFS domain', P, 'A domain statement makes every subject that has the property an instance of the given class. It is an entailment, not a check.', ['domain'])
term('S005', '3.3', 'rdf:type', 'RDF type', P, 'rdf:type states that a resource is an instance of a class.', ['type', 'a'])
term('S005', '3.4', 'rdfs:subClassOf', 'subclass of', P, 'A subclass statement makes every instance of the subclass an instance of the superclass. The relation is transitive.', ['subclass', 'superclass', 'subClassOf'])
term('S005', '3.5', 'rdfs:subPropertyOf', 'subproperty of', P, 'A sub-property statement makes every pair related by the sub-property also related by the super-property.', ['subproperty', 'sub-property'])
term('S005', '3.6', 'rdfs:label', 'RDFS label', P, 'rdfs:label gives a human-readable name of a resource.', ['label'])
term('S005', '3.7', 'rdfs:comment', 'RDFS comment', P, 'rdfs:comment gives a human-readable description of a resource.', ['comment'])
term('S005', '5.4.1', 'rdfs:seeAlso', 'see also', P, 'rdfs:seeAlso points to a resource with more information about the subject.')
term('S005', '5.4.2', 'rdfs:isDefinedBy', 'is defined by', P, 'rdfs:isDefinedBy points to the resource that defines the subject, such as its vocabulary.', facts=[spec('oc:rdfs-seeAlso', 0)])
term('S005', '5.1', 'rdfs:Container', 'RDFS container', C, 'The superclass of the open container classes bag, sequence and alternative.', ['container'])
term('S005', '5.2', 'rdf:List', 'RDF list class', C, 'The class of RDF lists built with rdf:first, rdf:rest and rdf:nil.')
term('S005', '5.3', 'rdf:Statement', 'RDF statement class', C, 'The class of reified statements described with rdf:subject, rdf:predicate and rdf:object.')
for t, label in (('rdf:first', 'list first'), ('rdf:rest', 'list rest')):
    term('S005', '5.2', t, label, P, f'{t} links a list node to its {"first element" if "first" in t else "remaining list"}.')
F('oc:rdfs-Datatype', 'oc:specializes', 'oc:rdfs-Class', cite='S005:2.4')
F('oc:rdfs-isDefinedBy', 'oc:specializes', 'oc:rdfs-seeAlso', cite='S005:5.4.2')

# ---------------------------------------------------------------- OWL 2
term('S008', '5.1', 'owl:Class', 'OWL class', C, 'An OWL class is a set of individuals. Classes are the main way to group individuals in OWL 2.', ['class', 'classes'], facts=[spec('oc:rdfs-Class', 0)])
term('S008', '5.3', 'owl:ObjectProperty', 'object property', C, 'An object property relates two individuals.', ['object properties'], facts=[spec('oc:rdf-Property', 0)])
term('S008', '5.4', 'owl:DatatypeProperty', 'data property', C, 'A data property relates an individual to a literal.', ['datatype property', 'data properties'], facts=[spec('oc:rdf-Property', 0)])
term('S008', '5.5', 'owl:AnnotationProperty', 'annotation property', C, 'An annotation property attaches non-logical information, such as labels and comments, to entities, axioms and ontologies.', ['annotation properties'], facts=[spec('oc:rdf-Property', 0)])
term('S008', '5.6', 'owl:NamedIndividual', 'named individual', C, 'A named individual is an individual with an IRI.', ['individual', 'individuals'])
term('S008', '3', 'owl:Ontology', 'OWL ontology', C, 'An OWL ontology is a set of axioms and annotations with an optional ontology IRI and version IRI.', ['ontology header', 'ontology'])
term('S008', '3.1', 'owl:versionIRI', 'version IRI', P, 'A version IRI identifies one version of an ontology.', ['versionIRI'])
term('S008', '3.4', 'owl:imports', 'imports', P, 'An import statement makes the axioms of another ontology part of the importing ontology.', ['import'])
term('S008', '3.5', 'owl:versionInfo', 'version info', P, 'owl:versionInfo is an annotation that gives version information of an ontology or entity.')
term('S008', '3.3', 'owl:priorVersion', 'prior version', P, 'owl:priorVersion names the previous version of an ontology.')
term('S008', '3.3', 'owl:backwardCompatibleWith', 'backward compatible with', P, 'owl:backwardCompatibleWith states that an ontology version is compatible with an earlier version.')
term('S008', '3.3', 'owl:incompatibleWith', 'incompatible with', P, 'owl:incompatibleWith states that an ontology version is not compatible with an earlier version.')
term('S008', '5.8', 'owl:deprecated', 'deprecated', P, 'owl:deprecated marks an entity as deprecated: it stays for compatibility but should not be used in new work.', ['deprecation'])
term('S008', '5.1', 'owl:Thing', 'top class', C, 'owl:Thing is the class of all individuals.', ['Thing', 'THING'])
term('S008', '5.1', 'owl:Nothing', 'bottom class', C, 'owl:Nothing is the empty class.', ['Nothing'])
feature('S008', '9.1.1', 'SubclassAxiom', 'subclass axiom', 'A subclass axiom states that one class expression is a subclass of another.', ['SubClassOf'])
term('S008', '9.1.2', 'owl:equivalentClass', 'equivalent class', P, 'An equivalent-class axiom states that class expressions have the same instances.', ['EquivalentClasses', 'equivalent classes'])
term('S008', '9.1.3', 'owl:disjointWith', 'disjoint with', P, 'A disjointness axiom states that two classes share no instance.', ['DisjointClasses', 'disjoint classes', 'disjointness'])
term('S008', '9.1.3', 'owl:AllDisjointClasses', 'all disjoint classes', C, 'owl:AllDisjointClasses states that every pair of classes of a list is disjoint.')
term('S008', '9.1.4', 'owl:disjointUnionOf', 'disjoint union of', P, 'A disjoint union axiom states that a class is the union of pairwise disjoint classes.', ['DisjointUnion'])
feature('S008', '9.2.1', 'SubPropertyAxiom', 'object subproperty axiom', 'An object sub-property axiom states that one object property implies another.', ['SubObjectPropertyOf'])
term('S008', '9.2.2', 'owl:equivalentProperty', 'equivalent property', P, 'An equivalent-property axiom states that properties relate the same pairs.', ['EquivalentObjectProperties'])
term('S008', '9.2.3', 'owl:propertyDisjointWith', 'property disjoint with', P, 'A property disjointness axiom states that two properties never relate the same pair.')
term('S008', '9.2.4', 'owl:inverseOf', 'inverse of', P, 'An inverse axiom states that one property relates y to x whenever the other relates x to y.', ['InverseObjectProperties', 'inverse properties'])
term('S008', '9.2.7', 'owl:FunctionalProperty', 'functional property', C, 'A functional property relates each individual to at most one value.', ['functional'])
term('S008', '9.2.8', 'owl:InverseFunctionalProperty', 'inverse functional property', C, 'An inverse functional property has for each value at most one subject.', ['inverse-functional'])
term('S008', '9.2.9', 'owl:ReflexiveProperty', 'reflexive property', C, 'A reflexive property relates every individual to itself.')
term('S008', '9.2.10', 'owl:IrreflexiveProperty', 'irreflexive property', C, 'An irreflexive property relates no individual to itself.')
term('S008', '9.2.11', 'owl:SymmetricProperty', 'symmetric property', C, 'A symmetric property relates y to x whenever it relates x to y.', ['symmetric'])
term('S008', '9.2.12', 'owl:AsymmetricProperty', 'asymmetric property', C, 'An asymmetric property never relates y to x when it relates x to y.')
term('S008', '9.2.13', 'owl:TransitiveProperty', 'transitive property', C, 'A transitive property relates x to z whenever it relates x to y and y to z.', ['transitive', 'transitivity'])
term('S008', '9.2.1', 'owl:propertyChainAxiom', 'property chain', P, 'A property chain axiom states that a chain of properties implies a property.', ['property chain axiom', 'property chains'])
term('S008', '9.5', 'owl:hasKey', 'key', P, 'A key axiom states that named individuals with the same values of the key properties are the same individual.', ['HasKey', 'keys'])
term('S008', '8.2.1', 'owl:someValuesFrom', 'existential restriction', P, 'An existential restriction is the class of individuals with at least one value of a property in a given class.', ['some values from', 'ObjectSomeValuesFrom', 'some'])
term('S008', '8.2.2', 'owl:allValuesFrom', 'universal restriction', P, 'A universal restriction is the class of individuals whose values of a property all lie in a given class.', ['all values from', 'ObjectAllValuesFrom', 'only'])
term('S008', '8.2.3', 'owl:hasValue', 'has value restriction', P, 'A has-value restriction is the class of individuals that have a given individual as value of a property.', ['ObjectHasValue'])
term('S008', '8.2.4', 'owl:hasSelf', 'self restriction', P, 'A self restriction is the class of individuals related to themselves by a property.', ['ObjectHasSelf'])
term('S008', '8.3', 'owl:cardinality', 'cardinality restriction', P, 'A cardinality restriction is the class of individuals with a minimum, maximum or exact number of values of a property.', ['minCardinality', 'maxCardinality', 'qualified cardinality'])
term('S008', '8.1.1', 'owl:intersectionOf', 'intersection of', P, 'An intersection class contains the individuals that are in all of the given classes.', ['ObjectIntersectionOf', 'conjunction'])
term('S008', '8.1.2', 'owl:unionOf', 'union of', P, 'A union class contains the individuals that are in at least one of the given classes.', ['ObjectUnionOf', 'disjunction'])
term('S008', '8.1.3', 'owl:complementOf', 'complement of', P, 'A complement class contains the individuals that are not in the given class.', ['ObjectComplementOf', 'negation'])
term('S008', '8.1.4', 'owl:oneOf', 'enumeration', P, 'An enumeration class contains exactly the listed individuals.', ['ObjectOneOf', 'one of'])
term('S008', '8.2', 'owl:Restriction', 'property restriction', C, 'A property restriction is an anonymous class defined by a condition on the values of a property.', ['restriction', 'restrictions'])
term('S008', '8.2', 'owl:onProperty', 'on property', P, 'owl:onProperty names the property that a restriction constrains.')
term('S008', '9.6.1', 'owl:sameAs', 'same as', P, 'A same-individual assertion states that two names denote one individual.', ['SameIndividual'])
term('S008', '9.6.2', 'owl:differentFrom', 'different from', P, 'A different-individuals assertion states that two names denote different individuals.', ['DifferentIndividuals'])
term('S008', '9.6.7', 'owl:NegativePropertyAssertion', 'negative property assertion', C, 'A negative property assertion states that a property does not relate two individuals.')
feature('S008', '9', 'OwlAxiom', 'OWL axiom', 'An OWL axiom is a statement that an ontology asserts to be true in the domain.', ['axiom', 'axioms'])
feature('S008', '8', 'ClassExpression', 'class expression', 'A class expression describes a set of individuals by conditions on their properties and classes.', ['class expressions', 'complex class'])
feature('S008', '5.8', 'EntityDeclaration', 'entity declaration', 'An entity declaration states that an IRI names a class, property, datatype or individual of the ontology.', ['declaration'])
feature('S008', '5.9', 'Punning', 'punning', 'Punning uses one IRI for entities of different kinds, such as a class and an individual; OWL 2 DL treats them as separate entities.', ['metamodeling'])
feature('S008', '3.3', 'OntologyVersioning', 'OWL ontology versioning', 'OWL ontology versioning identifies an ontology series by its ontology IRI and each version by a version IRI.', ['versioning'])
feature('S008', '11', 'GlobalRestrictions', 'global restrictions on axioms', 'The global restrictions limit the use of non-simple properties and the shape of axioms so that OWL 2 DL stays decidable.', ['simple property'])
feature('S008', '3.7', 'FunctionalSyntax', 'functional-style syntax', 'The functional-style syntax writes OWL 2 axioms as nested function terms.', ['functional syntax'])
feature('S006', '2.2', 'ManchesterSyntax', 'Manchester syntax', 'The Manchester syntax is a readable frame-based text syntax for OWL 2 ontologies.')
feature('S006', '2.2', 'OwlXmlSyntax', 'OWL/XML syntax', 'OWL/XML is an XML serialization of the OWL 2 structural specification.', ['OWL/XML'])
feature('S006', '2.2', 'RdfXmlSyntax', 'RDF/XML syntax', 'RDF/XML is the XML serialization of RDF graphs that every OWL 2 tool must accept.', ['RDF/XML'])
feature('S012', '2', 'MappingToRdf', 'mapping to RDF graphs', 'The mapping turns each OWL 2 axiom into RDF triples and parses triples back into axioms.', ['RDF mapping'])
feature('S010', '2', 'DirectSemantics', 'direct semantics', 'The direct semantics gives OWL 2 DL a model theory in the style of description logics.', ['Direct Semantics'])
feature('S011', '4', 'RdfBasedSemantics', 'RDF-based semantics', 'The RDF-based semantics extends RDF semantics to every RDF graph and defines OWL 2 Full.', ['RDF-Based Semantics'])
feature('S010', '2.5', 'Consistency', 'ontology consistency', 'An ontology is consistent when it has at least one model.', ['consistent', 'consistency', 'inconsistency', 'inconsistent'])
feature('S010', '2.5', 'Satisfiability', 'class satisfiability', 'A class is satisfiable when some model gives it at least one instance.', ['satisfiable', 'unsatisfiable class'])
feature('S010', '2.5', 'Subsumption', 'class subsumption', 'Class subsumption checks that every instance of one class is an instance of another in all models.', ['subsumption'])
feature('S010', '2.5', 'InstanceChecking', 'instance checking', 'Instance checking decides that an individual belongs to a class in all models.')
feature('S007', '10', 'Classification', 'classification', 'Classification computes the full class hierarchy that the axioms entail.', ['classify', 'automatic classification'])
feature('S007', '9', 'Owl2Dl', 'OWL 2 DL', 'OWL 2 DL is the syntactically restricted part of OWL 2 with the direct semantics, for which reasoning is decidable.', ['OWL DL'])
feature('S007', '9', 'Owl2Full', 'OWL 2 Full', 'OWL 2 Full is OWL 2 under the RDF-based semantics without syntactic restriction; reasoning is undecidable.', ['OWL Full'])
feature('S007', '2', 'OpenWorldAssumption', 'open-world assumption', 'Under the open-world assumption a fact that is not stated can still be true.', ['OWA', 'open world'])
feature('S007', '2', 'ClosedWorldAssumption', 'closed-world assumption', 'Under the closed-world assumption a fact that is not stated is false, as in a database.', ['CWA', 'closed world'])
feature('S007', '4.7', 'NoUniqueNameAssumption', 'no unique name assumption', 'OWL does not assume that different names denote different individuals; difference must be stated.', ['unique name assumption'])
feature('S007', '8.1', 'Annotation', 'annotation', 'An annotation adds non-logical information to an entity, axiom or ontology.', ['annotations'])
for key, label, sec, text in (('Owl2El', 'OWL 2 EL', '2', 'OWL 2 EL is the profile for ontologies with very many classes and properties; consistency, subsumption and instance checking run in polynomial time.'),
                              ('Owl2Ql', 'OWL 2 QL', '3', 'OWL 2 QL is the profile for large instance data; a query through the ontology is rewritten into an SQL query over a relational database.'),
                              ('Owl2Rl', 'OWL 2 RL', '4', 'OWL 2 RL is the profile for rule-based reasoning; the standard gives its semantics as first-order implications over triples, run by rule engines.')):
    feature('S009', sec, key, label, text, [label.replace(' ', '').replace('OWL2', 'OWL 2 ') + ' profile', label.split()[-1] + ' profile'],
            facts=[(T, 'oc:OwlProfile'), ('oc:profileOf', 'oc:spec-S006')])
E('oc:OwlProfile', 'class', 'owl', 'OWL 2 profile', 'An OWL 2 profile is a syntactic subset of OWL 2 that trades expressive power for efficient reasoning.', 'S009:1',
  forms=[('profile', 'synonym'), ('profiles', 'inflection')], facts=[(SUB, 'oc:LanguageFeature')])
feature('S009', '4.3', 'Owl2RlRules', 'OWL 2 RL/RDF rules', 'The OWL 2 RL/RDF rules are first-order implications over RDF triples that compute the OWL 2 RL entailments.', ['RL rules'], dom='rules')

# ---------------------------------------------------------------- SKOS and SKOS-XL
term('S013', '3.3', 'skos:Concept', 'SKOS concept', C, 'A SKOS concept is a unit of thought, an idea or meaning, in a knowledge organization system.', ['concept', 'concepts'])
term('S013', '4.3', 'skos:ConceptScheme', 'concept scheme', C, 'A concept scheme is a set of concepts with optional semantic relations, such as a thesaurus or classification.', ['concept schemes', 'thesaurus'])
term('S013', '4.3', 'skos:inScheme', 'in scheme', P, 'skos:inScheme states that a concept belongs to a concept scheme.')
term('S013', '4.3', 'skos:hasTopConcept', 'has top concept', P, 'skos:hasTopConcept names a concept at the top of a concept scheme hierarchy.', facts=[('owl:inverseOf', 'oc:skos-topConceptOf')])
term('S013', '4.3', 'skos:topConceptOf', 'top concept of', P, 'skos:topConceptOf states that a concept is a top concept of a scheme.', facts=[spec('oc:skos-inScheme', 0)])
term('S013', '5.3', 'skos:prefLabel', 'preferred label', P, 'The preferred label is the main lexical label of a resource; a resource has at most one per language tag.', ['prefLabel', 'preferred lexical label'])
term('S013', '5.3', 'skos:altLabel', 'alternative label', P, 'An alternative label is another lexical label of a resource, such as a synonym, acronym or variant.', ['altLabel'])
term('S013', '5.3', 'skos:hiddenLabel', 'hidden label', P, 'A hidden label is a lexical label for text search that is not displayed, such as a misspelling.', ['hiddenLabel'])
term('S013', '6.3', 'skos:notation', 'notation', P, 'A notation is a code string that identifies a concept in a scheme, typed with a datatype.', ['notations', 'code'])
term('S013', '7.3', 'skos:note', 'note', P, 'skos:note is the general documentation property of SKOS.', ['documentation property'])
for t, label, text in (('scopeNote', 'scope note', 'A scope note tells the intended meaning or use of a concept.'),
                       ('definition', 'SKOS definition', 'A SKOS definition gives a full explanation of the meaning of a concept.'),
                       ('example', 'example note', 'An example note gives an example of the use of a concept.'),
                       ('historyNote', 'history note', 'A history note describes past changes of the meaning or form of a concept.'),
                       ('editorialNote', 'editorial note', 'An editorial note holds information for the maintainers of a scheme.'),
                       ('changeNote', 'change note', 'A change note records a fine-grained change of a concept.')):
    term('S013', '7.3', 'skos:' + t, label, P, text, facts=[spec('oc:skos-note', 0)])
term('S013', '8.3', 'skos:semanticRelation', 'semantic relation', P, 'skos:semanticRelation links two concepts by meaning. It is the super-property of the hierarchical and associative relations.')
term('S013', '8.3', 'skos:broader', 'broader', P, 'skos:broader links a concept to a more general concept. It is not transitive.', ['broader concept'], facts=[spec('oc:skos-broaderTransitive', 0)])
term('S013', '8.3', 'skos:narrower', 'narrower', P, 'skos:narrower links a concept to a more specific concept; it is the inverse of broader.', ['narrower concept'],
     facts=[spec('oc:skos-narrowerTransitive', 0), ('owl:inverseOf', 'oc:skos-broader')])
term('S013', '8.3', 'skos:related', 'related', P, 'skos:related links two concepts by an associative, non-hierarchical relation. It is symmetric.', ['associative relation'],
     facts=[spec('oc:skos-semanticRelation', 0), ('oc:hasCharacteristic', 'oc:owl-SymmetricProperty')])
term('S013', '8.3', 'skos:broaderTransitive', 'broader transitive', P, 'skos:broaderTransitive is the transitive super-property of broader, used for the transitive closure of a hierarchy.',
     facts=[spec('oc:skos-semanticRelation', 0), ('oc:hasCharacteristic', 'oc:owl-TransitiveProperty')])
term('S013', '8.3', 'skos:narrowerTransitive', 'narrower transitive', P, 'skos:narrowerTransitive is the transitive super-property of narrower.',
     facts=[spec('oc:skos-semanticRelation', 0), ('oc:hasCharacteristic', 'oc:owl-TransitiveProperty')])
term('S013', '9.3', 'skos:Collection', 'SKOS collection', C, 'A SKOS collection is a labelled group of concepts.', ['collection'])
term('S013', '9.3', 'skos:OrderedCollection', 'ordered collection', C, 'An ordered collection is a collection whose members have an order.', facts=[spec('oc:skos-Collection', 0)])
term('S013', '9.3', 'skos:member', 'member', P, 'skos:member links a collection to a concept or collection in it.')
term('S013', '9.3', 'skos:memberList', 'member list', P, 'skos:memberList links an ordered collection to the RDF list of its members.')
term('S013', '10.3', 'skos:mappingRelation', 'mapping relation', P, 'skos:mappingRelation links concepts of different concept schemes.', facts=[spec('oc:skos-semanticRelation', 0)])
for t, label, text, extra in (('closeMatch', 'close match', 'skos:closeMatch links concepts of two schemes that are similar enough for some applications. It is not transitive.', []),
                              ('exactMatch', 'exact match', 'skos:exactMatch links concepts of two schemes with the same meaning. It is transitive.', [('oc:hasCharacteristic', 'oc:owl-TransitiveProperty')]),
                              ('broadMatch', 'broad match', 'skos:broadMatch links a concept to a more general concept of another scheme.', []),
                              ('narrowMatch', 'narrow match', 'skos:narrowMatch links a concept to a more specific concept of another scheme.', []),
                              ('relatedMatch', 'related match', 'skos:relatedMatch links associated concepts of two schemes.', [])):
    term('S013', '10.3', 'skos:' + t, label, P, text, facts=[spec('oc:skos-mappingRelation', 0)] + extra)
F('oc:skos-exactMatch', 'oc:specializes', 'oc:skos-closeMatch', cite='S013:10.3')
F('oc:skos-broadMatch', 'oc:specializes', 'oc:skos-broader', cite='S013:10.3')
F('oc:skos-narrowMatch', 'oc:specializes', 'oc:skos-narrower', cite='S013:10.3')
F('oc:skos-relatedMatch', 'oc:specializes', 'oc:skos-related', cite='S013:10.3')
F('oc:skos-broaderTransitive', 'owl:inverseOf', 'oc:skos-narrowerTransitive', cite='S013:8.3')
feature('S013', '5.4', 'SkosLabelIntegrity', 'SKOS label integrity conditions', 'A resource has at most one preferred label per language tag, and its preferred, alternative and hidden labels are pairwise disjoint.', ['S13', 'S14'])
feature('S013', '8.6.8', 'SkosHierarchyCycles', 'cycles in SKOS hierarchies', 'SKOS does not forbid cycles in the transitive broader relation; such a cycle is consistent with the data model.')
feature('S013', '1.4', 'SkosIntegrityCondition', 'integrity condition', 'An integrity condition is a statement about the SKOS data model that marks some data as inconsistent.', ['integrity conditions'])
term('S013', 'Appendix A', 'skosxl:Label', 'SKOS-XL label', C, 'A SKOS-XL label is a lexical label as a resource, so the label itself can be described.', ['label resource'])
term('S013', 'Appendix A', 'skosxl:literalForm', 'literal form', P, 'skosxl:literalForm gives the string of a SKOS-XL label.')
term('S013', 'Appendix A', 'skosxl:prefLabel', 'SKOS-XL preferred label', P, 'skosxl:prefLabel links a resource to its preferred label resource.')
term('S013', 'Appendix A', 'skosxl:altLabel', 'SKOS-XL alternative label', P, 'skosxl:altLabel links a resource to an alternative label resource.')
term('S013', 'Appendix A', 'skosxl:hiddenLabel', 'SKOS-XL hidden label', P, 'skosxl:hiddenLabel links a resource to a hidden label resource.')
term('S013', 'Appendix A', 'skosxl:labelRelation', 'label relation', P, 'skosxl:labelRelation links two label resources, for example an acronym and its full form.')
feature('S014', '5.2', 'SkosConceptVersusOwlClass', 'SKOS concept versus OWL class', 'A SKOS concept is a unit of thought in a scheme, not a class with instances; skos:broader is not a subclass relation.')

# ---------------------------------------------------------------- OntoLex-Lemon
for t, sec, label, cls, text, alts, extra in (
        ('ontolex:LexicalEntry', '3.1', 'lexical entry', C, 'A lexical entry is a word, multiword expression or affix with one part of speech, forms and senses.', ['lexical entries', 'entry'], []),
        ('ontolex:Word', '3.1', 'word', C, 'A word is a lexical entry made of one token.', [], [spec('oc:ontolex-LexicalEntry', 0)]),
        ('ontolex:MultiwordExpression', '3.1', 'multiword expression', C, 'A multiword expression is a lexical entry made of two or more words.', [], [spec('oc:ontolex-LexicalEntry', 0)]),
        ('ontolex:Affix', '3.1', 'affix', C, 'An affix is a morpheme that attaches to a word.', [], [spec('oc:ontolex-LexicalEntry', 0)]),
        ('ontolex:Form', '3.2', 'lexical form', C, 'A form is one grammatical realization of a lexical entry.', ['form', 'forms'], []),
        ('ontolex:writtenRep', '3.2', 'written representation', P, 'The written representation is the spelling of a form in a given script.', ['writtenRep'], []),
        ('ontolex:phoneticRep', '3.2', 'phonetic representation', P, 'The phonetic representation is the sound of a form in a phonetic notation.', [], []),
        ('ontolex:canonicalForm', '3.2', 'canonical form', P, 'The canonical form is the lemma form of a lexical entry.', ['lemma'], [spec('oc:ontolex-lexicalForm', 0)]),
        ('ontolex:otherForm', '3.2', 'other form', P, 'An other form is any inflected or variant form of a lexical entry.', [], [spec('oc:ontolex-lexicalForm', 0)]),
        ('ontolex:lexicalForm', '3.2', 'has lexical form', P, 'ontolex:lexicalForm links a lexical entry to one of its forms.', [], []),
        ('ontolex:denotes', '3.3', 'denotes', P, 'ontolex:denotes links a lexical entry to the ontology entity it means.', [], []),
        ('ontolex:LexicalSense', '3.4', 'lexical sense', C, 'A lexical sense is the pairing of one lexical entry with one ontology entity, with the conditions of that meaning.', ['sense', 'senses'], []),
        ('ontolex:sense', '3.4', 'has sense', P, 'ontolex:sense links a lexical entry to one of its senses.', [], []),
        ('ontolex:reference', '3.4', 'reference', P, 'ontolex:reference links a lexical sense to the ontology entity it refers to.', [], []),
        ('ontolex:usage', '3.5', 'usage', P, 'ontolex:usage gives the conditions of use of a sense, such as register or domain.', [], []),
        ('ontolex:LexicalConcept', '3.6', 'lexical concept', C, 'A lexical concept is a mental abstraction that groups senses with the same meaning across entries.', [], [spec('oc:skos-Concept', 0)]),
        ('ontolex:evokes', '3.6', 'evokes', P, 'ontolex:evokes links a lexical entry to a lexical concept that it can evoke.', [], []),
        ('ontolex:isLexicalizedSenseOf', '3.6', 'is lexicalized sense of', P, 'ontolex:isLexicalizedSenseOf links a lexical sense to the lexical concept it lexicalizes.', [], []),
        ('ontolex:ConceptSet', '3.6', 'concept set', C, 'A concept set is a set of lexical concepts.', [], [spec('oc:skos-ConceptScheme', 0)]),
        ('lime:Lexicon', '7.1', 'lexicon', C, 'A lexicon is a collection of lexical entries for one language.', ['lexicons'], []),
        ('lime:entry', '7.1', 'lexicon entry', P, 'lime:entry links a lexicon to its lexical entries.', [], []),
        ('lime:language', '7.1', 'lexicon language', P, 'lime:language gives the language of a lexicon or entry.', [], []),
        ('lime:LexicalizationSet', '7.2', 'lexicalization set', C, 'A lexicalization set describes how a lexicon covers the entities of an ontology.', [], []),
        ('synsem:SyntacticFrame', '4.1', 'syntactic frame', C, 'A syntactic frame describes the arguments that a lexical entry takes in a sentence.', ['frame'], []),
        ('synsem:OntoMap', '4.2', 'ontology mapping', C, 'An ontology mapping links the arguments of a syntactic frame to the arguments of an ontology predicate.', ['OntoMap'], []),
        ('decomp:Component', '5.2', 'component', C, 'A component is one element of a decomposed multiword expression or compound.', [], []),
        ('vartrans:LexicalRelation', '6.1', 'lexical relation', C, 'A lexical relation links two lexical entries, such as variants of each other.', [], []),
        ('vartrans:SenseRelation', '6.1', 'sense relation', C, 'A sense relation links two lexical senses, such as synonyms.', [], []),
        ('vartrans:Translation', '6.2', 'translation', C, 'A translation is a sense relation between senses of two languages with the same reference.', [], [spec('oc:vartrans-SenseRelation', 0)]),
):
    term('S015', sec, t, label, cls, text, alts, extra)
feature('S015', '2.1', 'OntoLexLayers', 'OntoLex lexicon-ontology interface', 'OntoLex-Lemon separates the lexicon (entries and forms), the senses and the ontology entities; senses join them.', ['lexicon-ontology interface'])

# ---------------------------------------------------------------- SHACL and SHACL-AF
for t, sec, label, cls, text, alts, extra in (
        ('sh:Shape', '2.1', 'shape', C, 'A shape is a set of targets and constraints that focus nodes of a data graph must meet.', ['shapes'], []),
        ('sh:NodeShape', '2.2', 'node shape', C, 'A node shape states constraints about the focus node itself.', [], [spec('oc:sh-Shape', 0)]),
        ('sh:PropertyShape', '2.3', 'property shape', C, 'A property shape states constraints about the values that a path reaches from the focus node.', [], [spec('oc:sh-Shape', 0)]),
        ('sh:path', '2.3.1', 'property path', P, 'sh:path gives the property or path whose values a property shape constrains.', ['path'], []),
        ('sh:targetClass', '2.1.3.2', 'class target', P, 'A class target selects all instances of a class as focus nodes.', [], []),
        ('sh:targetNode', '2.1.3.1', 'node target', P, 'A node target selects a given node as focus node.', [], []),
        ('sh:targetSubjectsOf', '2.1.3.4', 'subjects-of target', P, 'This target selects all subjects of triples with a given predicate.', [], []),
        ('sh:targetObjectsOf', '2.1.3.5', 'objects-of target', P, 'This target selects all objects of triples with a given predicate.', [], []),
        ('sh:severity', '2.1.4', 'severity', P, 'sh:severity sets the level of a validation result: violation, warning or info.', [], []),
        ('sh:ValidationReport', '3.6', 'validation report', C, 'A validation report is the result of a validation: a conformance flag and the validation results.', [], []),
        ('sh:ValidationResult', '3.6.2', 'validation result', C, 'A validation result describes one failed constraint: focus node, path, value, source shape and severity.', [], []),
        ('sh:conforms', '3.6.1', 'conforms', P, 'sh:conforms is true when the data graph meets all shapes of the shapes graph.', ['conformance'], []),
        ('sh:focusNode', '3.6.2.1', 'focus node', P, 'A focus node is a node of the data graph that is validated against a shape.', ['focus nodes'], []),
        ('sh:class', '4.1.1', 'class constraint', P, 'sh:class requires each value node to be an instance of a given class.', [], []),
        ('sh:datatype', '4.1.2', 'datatype constraint', P, 'sh:datatype requires each value node to be a literal of a given datatype.', [], []),
        ('sh:nodeKind', '4.1.3', 'node kind constraint', P, 'sh:nodeKind requires each value node to be an IRI, blank node or literal as given.', [], []),
        ('sh:minCount', '4.2.1', 'minimum count', P, 'sh:minCount requires at least the given number of value nodes.', [], []),
        ('sh:maxCount', '4.2.2', 'maximum count', P, 'sh:maxCount allows at most the given number of value nodes.', [], []),
        ('sh:minInclusive', '4.3.2', 'minimum inclusive', P, 'sh:minInclusive requires each value to be at least the given value.', [], []),
        ('sh:maxInclusive', '4.3.4', 'maximum inclusive', P, 'sh:maxInclusive requires each value to be at most the given value.', [], []),
        ('sh:minLength', '4.4.1', 'minimum length', P, 'sh:minLength requires a minimum string length of each value.', [], []),
        ('sh:maxLength', '4.4.2', 'maximum length', P, 'sh:maxLength sets a maximum string length of each value.', [], []),
        ('sh:pattern', '4.4.3', 'pattern constraint', P, 'sh:pattern requires each value to match a regular expression.', [], []),
        ('sh:languageIn', '4.4.4', 'language-in constraint', P, 'sh:languageIn requires each value to have one of the listed language tags.', [], []),
        ('sh:uniqueLang', '4.4.5', 'unique language', P, 'sh:uniqueLang requires at most one value per language tag.', [], []),
        ('sh:equals', '4.5.1', 'equals constraint', P, 'sh:equals requires the value set to equal the values of another property.', [], []),
        ('sh:disjoint', '4.5.2', 'disjoint constraint', P, 'sh:disjoint requires the value set to share no value with another property.', [], []),
        ('sh:lessThan', '4.5.3', 'less-than constraint', P, 'sh:lessThan requires each value to be less than each value of another property.', [], []),
        ('sh:not', '4.6.1', 'not constraint', P, 'sh:not requires the value node not to conform to a shape.', [], []),
        ('sh:and', '4.6.2', 'and constraint', P, 'sh:and requires the value node to conform to all listed shapes.', [], []),
        ('sh:or', '4.6.3', 'or constraint', P, 'sh:or requires the value node to conform to at least one listed shape.', [], []),
        ('sh:xone', '4.6.4', 'exactly-one constraint', P, 'sh:xone requires the value node to conform to exactly one listed shape.', [], []),
        ('sh:node', '4.7.1', 'node constraint', P, 'sh:node requires each value node to conform to a node shape.', [], []),
        ('sh:property', '4.7.2', 'property constraint', P, 'sh:property attaches a property shape to a shape.', [], []),
        ('sh:qualifiedValueShape', '4.7.3', 'qualified value shape', P, 'A qualified value shape counts the value nodes that conform to a shape against a minimum and maximum.', [], []),
        ('sh:closed', '4.8.1', 'closed shape', P, 'sh:closed allows on the focus node only the properties of the shape and the ignored properties.', ['closed', 'sh:ignoredProperties'], []),
        ('sh:hasValue', '4.8.2', 'has value constraint', P, 'sh:hasValue requires a given value among the value nodes.', [], []),
        ('sh:in', '4.8.3', 'in constraint', P, 'sh:in requires each value node to be one of the listed values.', [], []),
        ('sh:sparql', '5', 'SPARQL-based constraint', P, 'A SPARQL-based constraint uses a SPARQL SELECT query whose solutions are violations.', ['SPARQL-based constraints'], []),
        ('sh:Violation', '2.1.4', 'violation severity', C, 'Violation is the default and highest severity of a validation result.', [], []),
        ('sh:Warning', '2.1.4', 'warning severity', C, 'Warning is the middle severity of a validation result.', [], []),
        ('sh:Info', '2.1.4', 'info severity', C, 'Info is the lowest severity of a validation result.', [], []),
):
    term('S016', sec, t, label, cls, text, alts, extra)
feature('S016', '3.1', 'ShapesGraph', 'shapes graph', 'A shapes graph is an RDF graph that holds the shapes used for validation.')
feature('S016', '3.2', 'DataGraph', 'data graph', 'A data graph is the RDF graph that is validated against a shapes graph.')
feature('S016', '3.7', 'ValueNode', 'value node', 'A value node is a node that a constraint checks: the focus node, or the values reached by the path.', ['value nodes'])
feature('S016', '1.1', 'ConstraintComponent', 'constraint component', 'A constraint component is a kind of constraint with parameters and a validator.', ['constraint components'])
for t, sec, label, text in (('sh:rule', '8.2', 'SHACL rule', 'A SHACL rule derives new triples for the focus nodes of a shape.'),
                            ('sh:TripleRule', '8.5', 'triple rule', 'A triple rule builds one triple from node expressions for subject, predicate and object.'),
                            ('sh:SPARQLRule', '8.6', 'SPARQL rule', 'A SPARQL rule uses a SPARQL CONSTRUCT query to derive triples.'),
                            ('sh:SHACLFunction', '5', 'SHACL function', 'A SHACL function is a named function with parameters and a return type, usable in node expressions.'),
                            ('sh:target', '3', 'custom target', 'A custom target selects focus nodes with a SPARQL query or a target type.')):
    term('S017', sec, t, label, C if t[3].isupper() else P, text)
feature('S017', '6', 'NodeExpression', 'node expression', 'A node expression computes a set of nodes from a focus node, for use in rules and values.', ['node expressions'])

# ---------------------------------------------------------------- SPARQL
for key, sec, label, text, alts in (
        ('SparqlSelect', '16.1', 'SELECT query', 'A SELECT query returns the variable bindings of its solutions as a table.', ['SELECT']),
        ('SparqlConstruct', '16.2', 'CONSTRUCT query', 'A CONSTRUCT query returns an RDF graph built from a template for each solution. It can act as a rule.', ['CONSTRUCT']),
        ('SparqlAsk', '16.3', 'ASK query', 'An ASK query returns true when the pattern has at least one solution.', ['ASK']),
        ('SparqlDescribe', '16.4', 'DESCRIBE query', 'A DESCRIBE query returns an RDF graph that describes the found resources; the content depends on the service.', ['DESCRIBE']),
        ('BasicGraphPattern', '18.1.6', 'basic graph pattern', 'A basic graph pattern is a set of triple patterns that must all match.', ['BGP', 'triple pattern', 'triple patterns']),
        ('PropertyPath', '9', 'SPARQL property path', 'A property path matches a route of one or more properties between two nodes, with sequence, alternative and repetition.', ['property paths']),
        ('OptionalPattern', '6', 'optional pattern', 'An OPTIONAL pattern adds bindings when it matches and keeps the solution when it does not.', ['OPTIONAL']),
        ('UnionPattern', '7', 'union pattern', 'A UNION pattern combines the solutions of alternative patterns.', ['UNION']),
        ('Negation', '8', 'negation in SPARQL', 'SPARQL negation removes solutions with FILTER NOT EXISTS or MINUS.', ['NOT EXISTS', 'MINUS']),
        ('Filter', '17.2', 'filter', 'A FILTER keeps only the solutions for which an expression is true.', ['FILTER']),
        ('Aggregate', '11', 'aggregate', 'An aggregate computes a value over groups of solutions, such as COUNT, SUM or GROUP_CONCAT.', ['aggregates', 'GROUP BY']),
        ('SolutionModifier', '15', 'solution modifier', 'A solution modifier orders, projects, removes duplicates of or slices the solutions.', ['ORDER BY', 'LIMIT', 'DISTINCT']),
        ('Subquery', '12', 'subquery', 'A subquery is a query nested in another query.', ['subqueries']),
        ('FederatedQuery', '14', 'federated query', 'A federated query sends part of a query to another SPARQL endpoint with SERVICE.', ['SERVICE']),
        ('NamedGraphQuery', '13', 'query over named graphs', 'A query can select the default graph and named graphs of an RDF dataset with FROM and GRAPH.', ['FROM NAMED', 'GRAPH'])):
    feature('S018', sec, key, label, text, alts)
feature('S019', '1', 'EntailmentRegime', 'entailment regime', 'An entailment regime says how a SPARQL basic graph pattern is matched under an entailment relation such as RDFS or OWL 2.', ['entailment regimes'], dom='sparql')
feature('S019', '4', 'RdfsEntailmentRegime', 'RDFS entailment regime', 'Under the RDFS entailment regime, answers include the triples that RDFS entailment adds.', [], dom='sparql')
feature('S019', '7', 'OwlDirectEntailmentRegime', 'OWL 2 direct semantics entailment regime', 'Under this regime, answers are the solutions entailed under the OWL 2 direct semantics.', [], dom='sparql')

# ---------------------------------------------------------------- SWRL
for key, sec, label, text, alts in (
        ('SwrlRule', '2.1', 'SWRL rule', 'A SWRL rule is an implication from an antecedent to a consequent, both conjunctions of atoms.', ['rule', 'rules']),
        ('SwrlAntecedent', '2.1', 'rule antecedent', 'The antecedent is the body of a rule: the conditions that must hold.', ['antecedent', 'body']),
        ('SwrlConsequent', '2.1', 'rule consequent', 'The consequent is the head of a rule: the conclusions that then hold.', ['consequent', 'head']),
        ('SwrlAtom', '2.1', 'rule atom', 'An atom is a class, property, same-as, different-from or built-in condition on variables or individuals.', ['atom', 'atoms']),
        ('SwrlBuiltin', '8', 'SWRL built-in', 'A built-in is a predefined predicate for comparison, arithmetic, strings, dates, URIs or lists.', ['built-in', 'built-ins', 'builtin'])):
    feature('S020', sec, key, label, text, alts)
F('oc:SwrlAntecedent', 'oc:partOf', 'oc:SwrlRule', cite='S020:2.1')
F('oc:SwrlConsequent', 'oc:partOf', 'oc:SwrlRule', cite='S020:2.1')

# ---------------------------------------------------------------- PROV-O
for t, sec, label, cls, text, alts, extra in (
        ('prov:Entity', '3.1', 'PROV entity', C, 'A PROV entity is a physical, digital or conceptual thing with fixed aspects, such as a file or a record.', ['entity'], []),
        ('prov:Activity', '3.1', 'PROV activity', C, 'A PROV activity is something that occurs over time and acts on or with entities.', ['activity'], []),
        ('prov:Agent', '3.1', 'PROV agent', C, 'A PROV agent bears responsibility for an activity, an entity or another agent.', ['agent'], []),
        ('prov:wasGeneratedBy', '3.1', 'was generated by', P, 'An entity was generated by the activity that produced it.', [], []),
        ('prov:used', '3.1', 'used', P, 'An activity used an entity as input.', [], []),
        ('prov:wasDerivedFrom', '3.1', 'was derived from', P, 'An entity was derived from another entity when its content comes from the other.', ['derivation'], []),
        ('prov:wasAttributedTo', '3.1', 'was attributed to', P, 'An entity was attributed to the agent responsible for it.', [], []),
        ('prov:wasAssociatedWith', '3.1', 'was associated with', P, 'An activity was associated with an agent that had a role in it.', [], []),
        ('prov:actedOnBehalfOf', '3.1', 'acted on behalf of', P, 'An agent acted on behalf of another agent that delegated responsibility.', ['delegation'], []),
        ('prov:wasInformedBy', '3.1', 'was informed by', P, 'An activity was informed by another activity that generated an entity it used.', [], []),
        ('prov:startedAtTime', '3.1', 'started at time', P, 'prov:startedAtTime gives the start time of an activity.', [], []),
        ('prov:endedAtTime', '3.1', 'ended at time', P, 'prov:endedAtTime gives the end time of an activity.', [], []),
        ('prov:Plan', '3.2', 'plan', C, 'A plan is an entity that describes the steps an agent follows in an activity.', [], [spec('oc:prov-Entity', 0)]),
        ('prov:Person', '3.2', 'person', C, 'A person is an agent that is a human.', [], [spec('oc:prov-Agent', 0)]),
        ('prov:Organization', '3.2', 'organization', C, 'An organization is an agent that is a social or legal institution.', [], [spec('oc:prov-Agent', 0)]),
        ('prov:SoftwareAgent', '3.2', 'software agent', C, 'A software agent is running software that acts as an agent.', [], [spec('oc:prov-Agent', 0)]),
        ('prov:Collection', '3.2', 'PROV collection', C, 'A PROV collection is an entity that has other entities as members.', [], [spec('oc:prov-Entity', 0)]),
        ('prov:wasRevisionOf', '3.2', 'was revision of', P, 'An entity was a revision of an earlier version of the same thing.', ['revision'], [spec('oc:prov-wasDerivedFrom', 0)]),
        ('prov:hadPrimarySource', '3.2', 'had primary source', P, 'An entity had a primary source that holds first-hand content.', ['primary source'], [spec('oc:prov-wasDerivedFrom', 0)]),
        ('prov:wasQuotedFrom', '3.2', 'was quoted from', P, 'An entity was quoted from another entity whose content it repeats.', [], [spec('oc:prov-wasDerivedFrom', 0)]),
        ('prov:generatedAtTime', '3.2', 'generated at time', P, 'prov:generatedAtTime gives the time at which an entity was generated.', [], []),
        ('prov:wasInvalidatedBy', '3.2', 'was invalidated by', P, 'An entity was invalidated by the activity that ended its usability.', [], []),
        ('prov:qualifiedAssociation', '3.3', 'qualified association', P, 'A qualified association adds details, such as role and plan, to an association.', ['qualified terms'], []),
        ('prov:hadPlan', '3.3', 'had plan', P, 'prov:hadPlan names the plan that an agent followed in an association.', [], []),
        ('prov:hadRole', '3.3', 'had role', P, 'prov:hadRole names the role that an entity or agent had in an activity.', [], []),
):
    term('S021', sec, t, label, cls, text, alts, extra)

# ---------------------------------------------------------------- DCAT 3
for t, sec, label, cls, text, alts, extra in (
        ('dcat:Resource', '6.4', 'cataloged resource', C, 'A cataloged resource is any resource that a catalog lists: dataset, data service or catalog.', [], []),
        ('dcat:Catalog', '6.3', 'catalog', C, 'A catalog is a curated collection of metadata about resources.', ['data catalog'], [spec('oc:dcat-Dataset', 0)]),
        ('dcat:CatalogRecord', '6.5', 'catalog record', C, 'A catalog record describes the registration of one resource in a catalog.', [], []),
        ('dcat:Dataset', '6.6', 'DCAT dataset', C, 'A DCAT dataset is a collection of data published by one agent and available in one or more representations.', ['dataset'], [spec('oc:dcat-Resource', 0)]),
        ('dcat:DatasetSeries', '6.7', 'dataset series', C, 'A dataset series is a dataset made of separately published datasets with shared characteristics.', [], [spec('oc:dcat-Dataset', 0)]),
        ('dcat:Distribution', '6.8', 'distribution', C, 'A distribution is one accessible form of a dataset, such as a download file or an API.', ['distributions'], []),
        ('dcat:DataService', '6.9', 'data service', C, 'A data service gives access to data through an interface.', [], [spec('oc:dcat-Resource', 0)]),
        ('dcat:Relationship', '6.13', 'DCAT relationship', C, 'A DCAT relationship qualifies a relation between two resources with a role.', [], []),
        ('dcat:Role', '6.14', 'DCAT role', C, 'A DCAT role is the function of a resource or agent in a qualified relation.', [], []),
        ('spdx:Checksum', '6.17', 'checksum', C, 'A checksum is a value computed from the bytes of a file with a named algorithm, used to check its integrity.', ['checksum value'], []),
        ('dcat:distribution', '6.6.1', 'has distribution', P, 'dcat:distribution links a dataset to one of its distributions.', [], []),
        ('dcat:downloadURL', '6.8.11', 'download URL', P, 'The download URL is a direct link to a file of the distribution.', [], []),
        ('dcat:accessURL', '6.8.9', 'access URL', P, 'The access URL is a link to a page or service that gives access to the distribution.', [], []),
        ('dcat:mediaType', '6.8.16', 'media type', P, 'The media type gives the IANA media type of a distribution.', [], []),
        ('dcat:byteSize', '6.8.12', 'byte size', P, 'The byte size gives the size of a distribution in bytes.', [], []),
        ('spdx:checksum', '6.8.20', 'has checksum', P, 'spdx:checksum links a distribution to its checksum.', [], []),
        ('spdx:algorithm', '6.17.1', 'checksum algorithm', P, 'spdx:algorithm names the algorithm of a checksum.', [], []),
        ('spdx:checksumValue', '6.17.2', 'checksum value property', P, 'spdx:checksumValue gives the hexadecimal value of a checksum.', [], []),
        ('dcat:version', '6.4.28', 'version', P, 'dcat:version gives the version indicator, name or identifier of a resource.', ['version indicator'], []),
        ('dcat:previousVersion', '6.4.24', 'previous version', P, 'dcat:previousVersion links a version to the version before it.', [], []),
        ('dcat:hasVersion', '6.4.25', 'has version', P, 'dcat:hasVersion links a resource to one of its versions.', [], []),
        ('dcat:hasCurrentVersion', '6.4.26', 'current version', P, 'dcat:hasCurrentVersion links a resource to its current version.', [], []),
        ('adms:versionNotes', '6.4.29', 'version notes', P, 'Version notes describe the differences between a version and the previous one.', [], []),
        ('adms:status', '6.4.30', 'life-cycle status', P, 'adms:status gives the life-cycle status of a resource, such as completed or deprecated.', ['status'], []),
        ('dcat:first', '6.4.31', 'first in series', P, 'dcat:first names the first resource of a series.', [], []),
        ('dcat:last', '6.4.32', 'last in series', P, 'dcat:last names the last resource of a series.', [], []),
        ('dcat:prev', '6.4.33', 'previous in series', P, 'dcat:prev names the previous resource of a series.', [], []),
        ('dcat:inSeries', '6.6.3', 'in series', P, 'dcat:inSeries links a dataset to the dataset series it belongs to.', [], []),
        ('dcat:qualifiedRelation', '6.4.15', 'qualified relation', P, 'dcat:qualifiedRelation links a resource to a qualified relationship.', [], []),
        ('dcat:landingPage', '6.4.17', 'landing page', P, 'The landing page is a Web page that gives access to the resource and information about it.', [], []),
        ('dcat:keyword', '6.4.16', 'keyword', P, 'A keyword is a free-text tag of a resource.', ['tag'], []),
        ('dcat:theme', '6.4.12', 'theme', P, 'A theme is a concept from a scheme that classifies a resource.', ['category'], []),
        ('dcat:contactPoint', '6.4.3', 'contact point', P, 'The contact point gives contact information for a resource.', [], []),
        ('dcat:servesDataset', '6.9.3', 'serves dataset', P, 'dcat:servesDataset links a data service to a dataset it gives access to.', [], []),
        ('dcat:endpointURL', '6.9.1', 'endpoint URL', P, 'The endpoint URL is the root location of a data service.', [], []),
):
    term('S022', sec, t, label, cls, text, alts, extra)
feature('S022', '11', 'DcatVersioning', 'DCAT versioning', 'DCAT versioning links versions of resources with version, previous-version and has-version properties and version notes.', ['versioning'])
feature('S022', '11.3', 'ResourceLifeCycle', 'resource life cycle', 'The resource life cycle gives the status of a resource, such as under development, published or withdrawn.', [])

# ---------------------------------------------------------------- DCMI terms (terms namespace)
for local, label, text, alts in (
        ('title', 'title', 'A title is a name given to a resource.', []),
        ('creator', 'creator', 'A creator is an agent primarily responsible for making a resource.', []),
        ('contributor', 'contributor', 'A contributor is an agent that helped make a resource.', []),
        ('publisher', 'publisher', 'A publisher is an agent that makes a resource available.', []),
        ('description', 'description', 'A description is an account of a resource, such as an abstract.', []),
        ('date', 'date', 'A date is a point or period of time in the life of a resource.', []),
        ('created', 'date created', 'The date created is the creation date of a resource.', []),
        ('modified', 'date modified', 'The date modified is the date on which a resource was changed.', []),
        ('issued', 'date issued', 'The date issued is the formal issue date of a resource.', []),
        ('license', 'license', 'A license is a legal document that grants permission to do something with a resource.', ['licence']),
        ('rights', 'rights', 'Rights are information about the rights held in and over a resource.', []),
        ('rightsHolder', 'rights holder', 'A rights holder is an agent that owns or manages rights over a resource.', []),
        ('source', 'source', 'A source is a related resource from which a resource is derived.', []),
        ('identifier', 'DCMI identifier', 'An identifier is an unambiguous reference to a resource in a given context.', []),
        ('subject', 'subject', 'A subject is the topic of a resource.', []),
        ('language', 'language', 'A language is the language of a resource.', []),
        ('format', 'format', 'A format is the file format, physical medium or dimensions of a resource.', []),
        ('type', 'DCMI type', 'A type is the nature or genre of a resource.', []),
        ('relation', 'relation', 'A relation is a related resource.', []),
        ('hasVersion', 'has version (DCMI)', 'A related resource that is a version, edition or adaptation of the described resource.', []),
        ('isVersionOf', 'is version of', 'A related resource of which the described resource is a version, edition or adaptation.', []),
        ('replaces', 'replaces', 'A related resource that the described resource supplants or supersedes.', ['supersedes']),
        ('isReplacedBy', 'is replaced by', 'A related resource that supplants or supersedes the described resource.', ['superseded by']),
        ('requires', 'requires', 'A related resource that the described resource needs to support its function or coherence.', []),
        ('conformsTo', 'conforms to', 'An established standard to which the described resource conforms.', []),
        ('bibliographicCitation', 'bibliographic citation', 'A bibliographic reference for the resource.', []),
        ('provenance', 'provenance', 'A statement of changes in ownership and custody of a resource since its creation.', []),
        ('accessRights', 'access rights', 'Information about who may access the resource or its security status.', []),
        ('isPartOf', 'is part of', 'A related resource in which the described resource is included.', []),
        ('hasPart', 'has part (DCMI)', 'A related resource included in the described resource.', []),
        ('references', 'references', 'A related resource that the described resource cites or points to.', []),
        ('valid', 'date valid', 'The date or range of validity of a resource.', []),
):
    term('S023', local, 'dcterms:' + local, label, P, text, alts)
for local, label, text in (('LicenseDocument', 'license document', 'A license document grants permission to use a resource.'),
                           ('Standard', 'DCMI standard', 'A standard is a reference point against which other things are evaluated.'),
                           ('ProvenanceStatement', 'provenance statement', 'A provenance statement records changes in ownership and custody of a resource.'),
                           ('Agent', 'DCMI agent', 'An agent is a resource that acts or can act.')):
    term('S023', local, 'dcterms:' + local, label, C, text)
F('oc:dcterms-isReplacedBy', 'owl:inverseOf', 'oc:dcterms-replaces', cite='S023:isReplacedBy')
F('oc:dcterms-isVersionOf', 'owl:inverseOf', 'oc:dcterms-hasVersion', cite='S023:isVersionOf')

# ---------------------------------------------------------------- tools
TOOLS = [
    ('Protege', 'S032', 'Protégé', 'Protégé is a desktop ontology editor for OWL 2 ontologies with reasoner plug-ins.', ['Protege', 'Protégé-2000'], 'oc:OntologyEditor'),
    ('Robot', 'S033', 'ROBOT', 'ROBOT is a command-line tool for ontology release tasks such as merge, reason, report, template, extract, diff and convert.', [], 'oc:OntologyEvaluator'),
    ('Odk', 'S034', 'Ontology Development Kit', 'The Ontology Development Kit sets up an ontology repository with release workflows, imports and quality checks in a container.', ['ODK'], 'oc:AutomaticMaintainer'),
    ('OwlApi', 'S036', 'OWL API', 'The OWL API is a Java library to parse, write and change OWL 2 ontologies and to call reasoners.', [], 'oc:Translator'),
    ('Owlready2', 'S037', 'Owlready2', 'Owlready2 is a Python package for ontology-oriented programming that calls a reasoner to classify classes and find inconsistent classes.', [], 'oc:OntologyEvaluator'),
    ('Rdflib', 'S038', 'RDFLib', 'RDFLib is a Python library to parse, store, query with SPARQL and serialize RDF graphs.', [], 'oc:Translator'),
    ('JenaInference', 'S039', 'Apache Jena inference', 'Apache Jena inference provides RDFS and OWL reasoners and a generic forward and backward chaining rule engine for RDF graphs.', ['Jena'], 'oc:OntologyEvaluator'),
]
for key, sid, label, text, alts, function in TOOLS:
    E('oc:' + key, 'individual', 'oe-tooling', label, text, 'S036:OWL API main repository' if sid == 'S036' else f'{sid}:(front matter)', forms=[(a, 'synonym') for a in alts],
      facts=[(T, 'oc:OntologyTool'), ('oc:providesFunction', function)])
E('oc:providesFunction', 'object_property', 'oe-tooling', 'provides function', 'A tool provides a development environment function.', 'S025:4.5',
  facts=[('rdfs:domain', 'oc:OntologyTool'), ('rdfs:range', 'oc:EnvironmentFunction')])
E('oc:Reasoner', 'class', 'oe-tooling', 'reasoner', 'A reasoner is software that computes the entailments of an ontology and checks its consistency.', 'S037:(front matter)',
  forms=[('reasoners', 'inflection'), ('inference engine', 'synonym')])
E('oc:RuleEngine', 'class', 'rules', 'rule engine', 'A rule engine applies rules to facts by forward or backward chaining until no rule adds a fact.', 'S039:(front matter)',
  forms=[('rule engines', 'inflection')], facts=[(SUB, 'oc:Reasoner')])
E('oc:ForwardChaining', 'individual', 'rules', 'forward chaining', 'Forward chaining applies rules to known facts and adds the conclusions until a fixed point.', 'S039:(front matter)',
  forms=[('forward-chaining', 'variant')], facts=[(T, 'oc:LanguageFeature')])
E('oc:BackwardChaining', 'individual', 'rules', 'backward chaining', 'Backward chaining starts from a goal and searches rules whose conclusion matches it.', 'S039:(front matter)',
  forms=[('backward-chaining', 'variant')], facts=[(T, 'oc:LanguageFeature')])

from common import E, F, R, manual, summary

M = 'oe-methodology'
Q = 'oe-quality'
T = 'rdf:type'
SUB = 'rdfs:subClassOf'

# ---------------------------------------------------------------- passages of the PDF and single-span web sources
manual('S024:1', 'Section 1, Why develop an ontology?', 'An ontology gives a shared vocabulary of a domain with machine-readable definitions of its concepts and relations. The section lists five reasons to build one.')
manual('S024:2', 'Section 2, What is in an ontology?', 'An ontology describes classes, the slots of classes and the facets of slots. An ontology with individual instances forms a knowledge base. The section lists four practical tasks of ontology development.')
manual('S024:3', 'Section 3, A Simple Knowledge-Engineering Methodology', 'The method is iterative. Three basic rules: several valid models exist, development repeats, and concepts follow the objects and relations of the domain.')
manual('S024:3.1', 'Section 3, Step 1, Determine the domain and scope of the ontology', 'The first step fixes domain and scope with four basic questions. Competency questions sketch what a knowledge base on the ontology must answer.')
manual('S024:3.2', 'Section 3, Step 2, Consider reusing existing ontologies', 'The second step checks existing ontologies and vocabularies for reuse, import or extension.')
manual('S024:3.3', 'Section 3, Step 3, Enumerate important terms in the ontology', 'The third step lists the terms to describe or explain, without deciding yet on overlap, relations, classes or slots.')
manual('S024:3.4', 'Section 3, Step 4, Define the classes and the class hierarchy', 'The fourth step builds the class hierarchy top-down, bottom-up or by combination. A class B is a subclass of A when every instance of B is necessarily an instance of A.')
manual('S024:3.5', 'Section 3, Step 5, Define the properties of classes: slots', 'The fifth step attaches slots to classes. Slot kinds: intrinsic and extrinsic properties, parts and relations to other individuals. Subclasses inherit slots. A slot goes on the most general class whose instances have it.')
manual('S024:3.6', 'Section 3, Step 6, Define the facets of the slots', 'The sixth step sets slot facets: cardinality, value type, allowed values, domain and range. Domain and range take the most general class that still fits all values.')
manual('S024:3.7', 'Section 3, Step 7, Create instances', 'The last step creates individuals: choose a class, create the individual, fill in its slot values.')
manual('S024:4.1', 'Section 4.1, Ensuring that the class hierarchy is correct', 'The hierarchy is an is-a relation and is transitive. Singular and plural forms of one concept must not form a hierarchy. Synonyms do not make different classes. Cycles make classes equivalent and must be avoided.')
manual('S024:4.2', 'Section 4.2, Analyzing siblings in a class hierarchy', 'Siblings share one level of generality. One direct subclass hints at a modelling problem. More than about a dozen direct subclasses hints at missing intermediate classes.')
manual('S024:4.3', 'Section 4.3, Multiple inheritance', 'A class can have several superclasses and inherits slots and facets from all of them.')
manual('S024:4.4', 'Section 4.4, When to introduce a new class (or not)', 'A subclass usually adds slots, restrictions or relations. A terminological hierarchy can add classes without new properties.')
manual('S024:4.5', 'Section 4.5, A new class or a property value?', 'A distinction becomes a class when it restricts slots of other classes or when it separates different kinds. Class membership of an individual should rarely change.')
manual('S024:4.6', 'Section 4.6, An instance or a class?', 'The granularity of the application sets where classes end and individuals begin. The most specific answers of the competency questions are candidates for individuals. Concepts in a natural hierarchy are classes.')
manual('S024:4.7', 'Section 4.7, Limiting the scope', 'The ontology holds only what the application needs: at most one extra level of generalization or specialization and only the salient properties. Design decisions go into the documentation.')
manual('S024:4.8', 'Section 4.8, Disjoint subclasses', 'Disjoint classes share no instance. A declared disjointness lets a system detect a class that is a subclass of two disjoint classes.')
manual('S024:5.1', 'Section 5.1, Inverse slots', 'Two slots are inverse when the value of one implies the value of the other. A system can fill in the inverse value.')
manual('S024:5.2', 'Section 5.2, Default values', 'A default value fills a slot of new instances. It adds no restriction to the model.')
manual('S024:6', 'Section 6, What is in a name?', 'A naming convention for classes and slots must be defined and followed: capitalization, delimiters, singular or plural, prefixes and suffixes, no abbreviations.')
manual('S024:8', 'Section 8, Conclusions', 'No single correct ontology exists for a domain. The quality of an ontology shows in the applications it was designed for.')

manual('S025:2', 'Section 2, Ontology Development Process', 'The development process lists the activities of ontology building without an execution order: planning, specification, knowledge acquisition, conceptualization, formalization, integration, implementation, evaluation, documentation and maintenance.')
manual('S025:3', 'Section 3, Ontology Life Cycle', 'The life cycle orders the states specification, conceptualization, formalization, integration, implementation and maintenance. Knowledge acquisition, evaluation and documentation run during the whole life. Evolving prototypes suit ontologies better than waterfall or incremental models.')
manual('S025:4', 'Section 4, METHONTOLOGY: A Methodology to Build Ontologies from Scratch', 'A methodology gives guidelines, techniques and products for each activity. METHONTOLOGY comes from the construction of a chemicals ontology.')
manual('S025:4.1', 'Section 4.1, Specification', 'The specification document states purpose, level of formality and scope. A good specification is concise, partially complete and consistent. A glossary and concept classification trees help in a middle-out approach.')
manual('S025:4.2', 'Section 4.2, Knowledge Acquisition', 'Knowledge acquisition runs with the other activities and uses experts, books, figures, tables and other ontologies. Techniques: brainstorming, interviews, formal and informal text analysis and acquisition tools.')
manual('S025:4.3', 'Section 4.3, Conceptualization', 'Conceptualization structures the domain knowledge into a conceptual model with intermediate representations, starting from a glossary of terms.')
manual('S025:4.4', 'Section 4.4, Integration', 'Integration reuses definitions from other ontologies. The ontologist inspects meta-ontologies, selects libraries with coherent definitions, checks translators and writes an integration document.')
manual('S025:4.5', 'Section 4.5, Implementation', 'Implementation codes the ontology in a formal language. An environment provides analyzers, translators, an editor, a browser, a searcher, evaluators and a maintainer.')
manual('S025:4.6', 'Section 4.6, Evaluation', 'Evaluation is a technical judgment against a frame of reference during and between phases. It covers verification and validation. The output is an evaluation document.')
manual('S025:4.7', 'Section 4.7, Documentation', 'No agreed guidelines for ontology documentation exist. Each phase produces its own document.')

manual('S026:1', 'Section 1, Introduction, and Figure 1', 'An ontology is a formal description of entities with their properties, relations, constraints and behaviours. The procedure moves from motivating scenario to informal competency questions, terminology, formal competency questions, axioms and completeness theorems.')
manual('S026:2', 'Section 2, Motivating Scenarios', 'Motivating scenarios are story problems from the applications with intuitive solutions. Every proposal for a new or extended ontology describes its scenario and intended solutions.')
manual('S026:3', 'Section 3, Informal Competency Questions', 'Competency questions are requirements stated as questions that the ontology must answer. They should be stratified. They evaluate the ontological commitments and create none.')
manual('S026:4', 'Section 4, Specification in First-Order Logic: Terminology', 'The terminology names objects (constants and variables), attributes (unary predicates) and relations (n-ary predicates). It must allow the competency questions to be restated.')
manual('S026:5', 'Section 5, Formal Competency Questions', 'A formal competency question is an entailment or consistency problem against the axioms and ground facts. Every proposal carries a set of formal competency questions.')
manual('S026:6', 'Section 6, Specification in First-Order Logic: Axioms', 'Axioms define the terms and constrain their interpretation. They must be necessary and sufficient for the competency questions. Objects or ground terms alone do not make an ontology.')
manual('S026:7', 'Section 7, Completeness Theorems', 'A completeness theorem states the conditions under which the solutions to a competency question are complete. An extension must preserve the completeness theorems.')

manual('S027:spec', 'Activities detailed view, Ontology requirements specification', 'The requirements specification states why the ontology is built and lists its requirements as competency questions or statements, from documents and data of domain experts and users. Experts and users validate the requirements.')
manual('S027:impl', 'Activities detailed view, Ontology implementation', 'Implementation runs in sprints that follow the priority of the requirements. Each iteration delivers a new ontology version. Sub-activities: conceptualization, ontology reuse, encoding and evaluation.')
manual('S027:pub', 'Activities detailed view, Ontology publication', 'Publication makes the evaluated ontology available at its URI as human-readable documentation and as a machine-readable file through content negotiation.')
manual('S027:maint', 'Activities detailed view, Ontology maintenance', 'Maintenance adds new requirements, corrects errors and plans new iterations from proposals of domain experts.')

for n, label in ((1, 'Open'), (2, 'Common Format'), (3, 'URI/Identifier Space'), (4, 'Versioning'), (5, 'Scope'),
                 (6, 'Textual Definitions'), (7, 'Relations'), (8, 'Documentation'), (9, 'Documented Plurality of Users'),
                 (10, 'Commitment To Collaboration'), (11, 'Locus of Authority'), (12, 'Naming Conventions'),
                 (13, 'Notification of Changes'), (16, 'Maintenance'), (19, 'Term Stability'), (20, 'Responsiveness')):
    manual(f'S028:P{n}', f'Quick Summary, P{n} {label}')

# ---------------------------------------------------------------- classes of the ontology of ontology creation
E('oc:Ontology', 'class', M, 'ontology',
  'An ontology is a formal explicit description of the classes of a domain, the slots of the classes and the facets of the slots.',
  'S024:2', forms=[('ontologies', 'inflection')])
from common import MEANINGS, FORMS
MEANINGS.append(dict(meaning_id='mng:oc.Ontology-gf', entity_id='oc:Ontology', domain_id='gruninger-fox',
                     definition='An ontology is a formal description of entities with their properties, relations, constraints and behaviours, written as terminology and axioms.',
                     cite='S026:1', authority='domain_passage'))
FORMS.append(dict(meaning_id='mng:oc.Ontology-gf', written_form='ontology', language='en', form_type='canonical', cite='S026:1'))
E('oc:KnowledgeBase', 'class', M, 'knowledge base',
  'A knowledge base is an ontology together with the individual instances of its classes.', 'S024:2',
  forms=[('KB', 'abbreviation')])
E('oc:OntologyDevelopmentMethod', 'class', M, 'ontology development method',
  'An ontology development method is a set of guidelines that says which activities build an ontology, in which order, with which techniques and products.',
  'S025:4', forms=[('methodology', 'synonym'), ('method', 'synonym')])
E('oc:OntologyDevelopmentProcess', 'individual', M, 'ontology development process',
  'The ontology development process is the list of activities needed to build an ontology. It fixes no execution order.',
  'S025:2', facts=[(T, 'oc:DevelopmentActivityList')])
E('oc:DevelopmentActivityList', 'class', M, 'activity list',
  'An activity list is a set of development activities without an execution order.', 'S025:2')
E('oc:DevelopmentActivity', 'class', M, 'development activity',
  'A development activity is a task that ontology builders carry out to build or maintain an ontology.', 'S025:2',
  forms=[('activity', 'synonym'), ('activities', 'inflection')])
E('oc:SupportActivity', 'class', M, 'support activity',
  'A support activity is a development activity that runs during the whole life cycle in parallel with the life-cycle states.',
  'S025:3', facts=[(SUB, 'oc:DevelopmentActivity')])
E('oc:LifeCycleState', 'class', M, 'life-cycle state',
  'A life-cycle state is a stage through which an ontology moves during its life, from specification to maintenance.',
  'S025:3', forms=[('state', 'synonym'), ('phase', 'synonym')])
E('oc:LifeCycleModel', 'class', M, 'life-cycle model',
  'A life-cycle model is an ordering of the development states and activities that says when and how deep each activity runs.',
  'S025:3', forms=[('life cycle', 'synonym'), ('ontology life cycle', 'synonym')])
E('oc:MethodStep', 'class', M, 'method step',
  'A method step is one ordered step of an ontology development method.', 'S024:3', forms=[('step', 'synonym')])
E('oc:DevelopmentArtefact', 'class', M, 'development artefact',
  'A development artefact is a document or model that a development activity produces.', 'S025:4',
  forms=[('deliverable', 'synonym'), ('artifact', 'variant')])
E('oc:IntermediateRepresentation', 'class', M, 'intermediate representation',
  'An intermediate representation is a table, tree, diagram or dictionary that describes part of the conceptual model before formalization.',
  'S025:4.3', forms=[('IR', 'abbreviation')], facts=[(SUB, 'oc:DevelopmentArtefact')])
E('oc:KnowledgeAcquisitionTechnique', 'class', M, 'knowledge acquisition technique',
  'A knowledge acquisition technique is a way to get knowledge from experts, texts or other ontologies.', 'S025:4.2',
  forms=[('elicitation technique', 'synonym')])
E('oc:KnowledgeSource', 'class', M, 'knowledge source',
  'A knowledge source is a person or document from which ontology builders take knowledge: an expert, a book, a handbook, a figure, a table or another ontology.',
  'S025:4.2', forms=[('source of knowledge', 'synonym')])
E('oc:OntologyRole', 'class', M, 'ontology project role',
  'An ontology project role is the part that a person plays in ontology development.', 'S027:spec')
E('oc:CompetencyQuestion', 'class', M, 'competency question',
  'A competency question is a question that the ontology must be able to answer. It states a requirement and evaluates the ontology.',
  'S026:3', forms=[('CQ', 'abbreviation'), ('competency questions', 'inflection'), ('competence question', 'variant')],
  facts=[(SUB, 'oc:OntologyRequirement')])
E('oc:OntologyRequirement', 'class', M, 'ontology requirement',
  'An ontology requirement is a need that the ontology must fulfil, written as a competency question or a statement.', 'S027:spec',
  forms=[('requirement', 'synonym'), ('ontological requirement', 'synonym')])
E('oc:InformalCompetencyQuestion', 'class', M, 'informal competency question',
  'An informal competency question is a competency question written in natural language, before the ontology language exists.',
  'S026:3', facts=[(SUB, 'oc:CompetencyQuestion')])
E('oc:FormalCompetencyQuestion', 'class', M, 'formal competency question',
  'A formal competency question is a competency question written as an entailment or consistency problem over the axioms and ground facts of the ontology.',
  'S026:5', facts=[(SUB, 'oc:CompetencyQuestion')])
E('oc:MotivatingScenario', 'class', M, 'motivating scenario',
  'A motivating scenario is a story problem from an application, with intuitive solutions, that the existing ontologies do not cover.',
  'S026:2', forms=[('scenario', 'synonym')])
E('oc:Terminology', 'class', M, 'ontology terminology',
  'An ontology terminology is the set of objects, attributes and relations of an ontology, written as constants, variables and predicates.',
  'S026:4', forms=[('terminology', 'synonym')])
E('oc:OntologyAxiom', 'class', M, 'ontology axiom',
  'An ontology axiom is a logical sentence that defines a term or constrains its interpretation.', 'S026:6',
  forms=[('axiom', 'synonym'), ('axioms', 'inflection')])
E('oc:CompletenessTheorem', 'class', M, 'completeness theorem',
  'A completeness theorem states the conditions under which the solutions to a competency question are complete.', 'S026:7')
E('oc:OntologicalCommitment', 'class', M, 'ontological commitment',
  'An ontological commitment is an agreement to use a vocabulary of an ontology in a way that agrees with its axioms.', 'S026:3')
E('oc:ModellingRule', 'class', M, 'modelling rule',
  'A modelling rule is a rule of thumb that guides one modelling decision.', 'S024:3',
  forms=[('rule of thumb', 'synonym'), ('modeling rule', 'variant'), ('guideline', 'synonym')])
E('oc:DevelopmentGoal', 'class', M, 'ontology development goal',
  'An ontology development goal is a reason to build an ontology.', 'S024:1')
E('oc:SpecificationProperty', 'class', M, 'specification quality property',
  'A specification quality property is a property that a good ontology requirements specification document has.', 'S025:4.1')
E('oc:LevelOfFormality', 'class', M, 'level of formality',
  'A level of formality is the degree to which terms and meanings are written in a formal language rather than natural language.',
  'S025:4.1', forms=[('degree of formality', 'synonym'), ('formality', 'synonym')])
E('oc:EnvironmentFunction', 'class', M, 'development environment function',
  'A development environment function is a service that an ontology development environment gives to the ontology builder.', 'S025:4.5')
E('oc:HierarchyApproach', 'class', M, 'hierarchy development approach',
  'A hierarchy development approach is the order in which a modeller defines the classes of a hierarchy.', 'S024:3.4')

# ---------------------------------------------------------------- roles
E('oc:DomainExpert', 'individual', M, 'domain expert',
  'A domain expert is a person with knowledge of the domain who supplies knowledge and validates requirements and models.', 'S027:spec',
  forms=[('domain experts', 'inflection'), ('expert', 'synonym'), ('experts', 'inflection')], facts=[(T, 'oc:OntologyRole')])
E('oc:OntologyDeveloper', 'individual', M, 'ontology developer',
  'An ontology developer is a person who builds the ontology from the requirements.', 'S027:impl',
  forms=[('ontologist', 'synonym'), ('ontology development team', 'synonym'), ('ontology designer', 'synonym')],
  facts=[(T, 'oc:OntologyRole')])
E('oc:OntologyUser', 'individual', M, 'ontology user',
  'An ontology user is a person or program that uses the ontology and states needs for it.', 'S027:spec',
  forms=[('end user', 'synonym'), ('end-user', 'variant'), ('users', 'inflection')], facts=[(T, 'oc:OntologyRole')])
E('oc:KnowledgeEngineer', 'individual', M, 'knowledge engineer',
  'A knowledge engineer is a person who builds knowledge-based systems and elicits knowledge from experts.', 'S025:2',
  forms=[('KE', 'abbreviation')], facts=[(T, 'oc:OntologyRole')])

# ---------------------------------------------------------------- METHONTOLOGY activities (section 2) and states (section 3)
ACT = [
    ('Planning', 'planning', 'Planning lists the main tasks, their arrangement, their duration and the people, software and hardware they need.', 'S025:2', ['planification']),
    ('Specification', 'specification', 'Specification states why the ontology is built, its intended uses, end users, level of formality and scope, in a requirements specification document.', 'S025:4.1', ['requirements specification', 'ontology specification']),
    ('KnowledgeAcquisition', 'knowledge acquisition', 'Knowledge acquisition gets domain knowledge from experts, documents and other ontologies with elicitation techniques.', 'S025:4.2', ['acquiring knowledge']),
    ('Conceptualization', 'conceptualization', 'Conceptualization structures the domain knowledge into a conceptual model of the problem and its solution.', 'S025:4.3', ['conceptualisation']),
    ('Formalization', 'formalization', 'Formalization turns the conceptual model into a formal or semi-computable model, for example in frames or description logic.', 'S025:2', ['formalisation']),
    ('Integration', 'integration', 'Integration reuses definitions of existing ontologies and records them in an integration document.', 'S025:4.4', ['ontology integration']),
    ('Implementation', 'implementation', 'Implementation codes the ontology in a formal language with a development environment.', 'S025:4.5', ['ontology implementation']),
    ('Evaluation', 'evaluation', 'Evaluation is a technical judgment of the ontology, its software environment and documentation against a frame of reference during and between phases.', 'S025:4.6', ['ontology evaluation']),
    ('Documentation', 'documentation', 'Documentation records the ontology and the decisions of each phase so that others can reuse and share it.', 'S025:4.7', ['ontology documentation']),
    ('Maintenance', 'maintenance', 'Maintenance adds, changes and removes definitions after the ontology is in use.', 'S025:2', ['ontology maintenance']),
]
for key, label, text, cite, alts in ACT:
    E('oc:' + key, 'individual', M, label, text, cite, forms=[(a, 'synonym') for a in alts],
      facts=[(T, 'oc:DevelopmentActivity'), ('oc:activityOf', 'oc:OntologyDevelopmentProcess', None, 'S025:2')])
for key in ('KnowledgeAcquisition', 'Evaluation', 'Documentation'):
    F('oc:' + key, T, 'oc:SupportActivity', cite='S025:3')
STATES = ['Specification', 'Conceptualization', 'Formalization', 'Integration', 'Implementation', 'Maintenance']
for key in STATES:
    F('oc:' + key, T, 'oc:LifeCycleState', cite='S025:3')
F('oc:Planning', 'oc:precedes', 'oc:Specification', cite='S025:3')
for a, b in zip(STATES, STATES[1:]):
    F('oc:' + a, 'oc:precedes', 'oc:' + b, cite='S025:3')
E('oc:Methontology', 'individual', M, 'METHONTOLOGY',
  'METHONTOLOGY is an ontology development method for building ontologies from scratch, with a life cycle of evolving prototypes.',
  'S025:4', forms=[('Methontology', 'variant')], facts=[(T, 'oc:OntologyDevelopmentMethod')])
for key in ('Specification', 'KnowledgeAcquisition', 'Conceptualization', 'Integration', 'Implementation', 'Evaluation', 'Documentation'):
    F('oc:Methontology', 'oc:hasActivity', 'oc:' + key, cite='S025:4')
F('oc:Methontology', 'oc:recommendsLifeCycle', 'oc:EvolvingPrototypeLifeCycle', cite='S025:3')
E('oc:Verification', 'individual', M, 'verification',
  'Verification is the technical process that checks the correctness of an ontology, its software environment and documentation against a frame of reference, such as the requirements specification.',
  'S025:4.6', facts=[(T, 'oc:DevelopmentActivity'), ('oc:partOf', 'oc:Evaluation')])
E('oc:Validation', 'individual', M, 'validation',
  'Validation checks that an ontology, its software environment and documentation correspond to the system that they represent.',
  'S025:4.6', facts=[(T, 'oc:DevelopmentActivity'), ('oc:partOf', 'oc:Evaluation')])
E('oc:FrameOfReference', 'class', M, 'frame of reference',
  'A frame of reference is the standard, such as the requirements specification, against which an evaluation judges an ontology.', 'S025:4.6')

# life-cycle models
E('oc:WaterfallLifeCycle', 'individual', M, 'waterfall life cycle',
  'The waterfall life cycle runs the activities in sequence: an activity starts only when the previous one is complete. Terms cannot change after the specification.',
  'S025:3', forms=[('waterfall model', 'synonym')], facts=[(T, 'oc:LifeCycleModel')])
E('oc:IncrementalLifeCycle', 'individual', M, 'incremental life cycle',
  'The incremental life cycle grows the ontology in planned layers. New definitions enter only with a planned version.',
  'S025:3', forms=[('incremental model', 'synonym')], facts=[(T, 'oc:LifeCycleModel')])
E('oc:EvolvingPrototypeLifeCycle', 'individual', M, 'evolving prototype life cycle',
  'The evolving prototype life cycle lets the ontologist add, change and remove definitions at any time as the needs evolve.',
  'S025:3', forms=[('evolving prototypes', 'synonym'), ('evolving prototype', 'synonym')], facts=[(T, 'oc:LifeCycleModel')])

# specification contents and properties (4.1)
E('oc:OntologyPurpose', 'class', M, 'ontology purpose',
  'The ontology purpose states the intended uses, the scenarios of use and the end users of the ontology.', 'S025:4.1',
  forms=[('purpose', 'synonym'), ('intended use', 'synonym'), ('intended uses', 'inflection')])
E('oc:OntologyScope', 'class', M, 'ontology scope',
  'The ontology scope is the extent of the domain that the ontology covers: the terms to represent, their characteristics and their granularity.',
  'S025:4.1', forms=[('scope', 'synonym')])
E('oc:Granularity', 'class', M, 'granularity',
  'Granularity is the level of detail of the terms of an ontology. The application sets it.', 'S024:4.6',
  forms=[('level of granularity', 'synonym'), ('level of detail', 'synonym')])
E('oc:DomainOfDiscourse', 'class', M, 'domain of discourse',
  'A domain of discourse is the subject area that an ontology describes.', 'S024:2',
  forms=[('domain', 'synonym'), ('application domain', 'synonym'), ('subject area', 'synonym')])
for key, label, text in (('Concision', 'concision', 'Concision means that every term of the specification is relevant and no term is duplicated or irrelevant.'),
                         ('PartialCompleteness', 'partial completeness', 'Partial completeness concerns the coverage of the terms, the stopping point and the granularity of each term.'),
                         ('SpecificationConsistency', 'consistency of the specification', 'Consistency of the specification means that all terms and their meanings make sense in the domain.')):
    E('oc:' + key, 'individual', M, label, text, 'S025:4.1', facts=[(T, 'oc:SpecificationProperty')])
for key, label in (('HighlyInformal', 'highly informal'), ('SemiInformal', 'semi-informal'), ('SemiFormal', 'semi-formal'),
                   ('RigorouslyFormal', 'rigorously formal')):
    E('oc:' + key, 'individual', M, label, f'The {label} level codes terms and meanings in a language at the {label} end of the range from natural language to a formal language.',
      'S025:4.1', facts=[(T, 'oc:LevelOfFormality')])
F('oc:HighlyInformal', 'oc:precedes', 'oc:SemiInformal', cite='S025:4.1')
F('oc:SemiInformal', 'oc:precedes', 'oc:SemiFormal', cite='S025:4.1')
F('oc:SemiFormal', 'oc:precedes', 'oc:RigorouslyFormal', cite='S025:4.1')

# artefacts
ART = [
    ('OntologyRequirementsSpecificationDocument', 'ontology requirements specification document', 'An ontology requirements specification document records the purpose, level of formality, scope and requirements of an ontology.', 'S025:4.1', [('ORSD', 'acronym'), ('requirements specification document', 'synonym'), ('ontology specification document', 'synonym')], 'Specification'),
    ('ConceptualModel', 'conceptual model', 'A conceptual model describes the domain problem and its solution in the vocabulary of the specification.', 'S025:4.3', [], 'Conceptualization'),
    ('GlossaryOfTerms', 'glossary of terms', 'A glossary of terms lists the concepts, instances, verbs and properties of the domain with their meanings.', 'S025:4.3', [('GT', 'abbreviation'), ('glossary', 'synonym')], 'Conceptualization'),
    ('ConceptClassificationTree', 'concept classification tree', 'A concept classification tree groups related concepts in a taxonomy.', 'S025:4.3', [('concepts classification tree', 'variant')], 'Conceptualization'),
    ('VerbDiagram', 'verb diagram', 'A verb diagram groups related verbs that represent actions of the domain.', 'S025:4.3', [('verbs diagram', 'variant')], 'Conceptualization'),
    ('DataDictionary', 'data dictionary', 'A data dictionary lists the domain concepts with their meanings, attributes and instances.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfInstanceAttributes', 'table of instance attributes', 'A table of instance attributes describes attributes whose values belong to the instances of a concept.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfClassAttributes', 'table of class attributes', 'A table of class attributes describes attributes of the concept itself, not of its instances.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfConstants', 'table of constants', 'A table of constants lists domain values that never change.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfInstances', 'table of instances', 'A table of instances defines the instances of the concepts.', 'S025:4.3', [], 'Conceptualization'),
    ('AttributeClassificationTree', 'attribute classification tree', 'An attribute classification tree shows the attributes and constants used to infer a root attribute and the order of the formulas or rules to run.', 'S025:4.3', [('attributes classification tree', 'variant')], 'Conceptualization'),
    ('VerbsDictionary', 'verbs dictionary', 'A verbs dictionary states the meaning of the verbs in a declarative way.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfConditions', 'table of conditions', 'A table of conditions lists the conditions to hold before an action runs or to hold after it.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfFormulas', 'table of formulas', 'A table of formulas gathers the formulas of the domain.', 'S025:4.3', [], 'Conceptualization'),
    ('TableOfRules', 'table of rules', 'A table of rules gathers the rules of the domain.', 'S025:4.3', [], 'Conceptualization'),
    ('FormalizationDocument', 'formalization document', 'A formalization document is the output of the formalization phase.', 'S025:4.7', [], 'Formalization'),
    ('IntegrationDocument', 'integration document', 'An integration document names the meta-ontology and, for each reused term, its name in the conceptual model, the source ontology and the reused definition.', 'S025:4.4', [], 'Integration'),
    ('ImplementationDocument', 'implementation document', 'An implementation document is the output of the implementation phase.', 'S025:4.7', [], 'Implementation'),
    ('EvaluationDocument', 'evaluation document', 'An evaluation document says how the ontology was evaluated, with techniques, error kinds per activity and knowledge sources used.', 'S025:4.6', [], 'Evaluation'),
    ('FormalOntologyCode', 'implemented ontology', 'An implemented ontology is the ontology coded in a formal language.', 'S025:4.5', [('ontology code', 'synonym')], 'Implementation'),
]
for key, label, text, cite, forms, producer in ART:
    E('oc:' + key, 'individual', M, label, text, cite, forms=forms,
      facts=[(T, 'oc:IntermediateRepresentation' if cite == 'S025:4.3' and key != 'ConceptualModel' else 'oc:DevelopmentArtefact')])
    F('oc:' + producer, 'oc:produces', 'oc:' + key, cite=cite)
for key in ('GlossaryOfTerms', 'ConceptClassificationTree', 'VerbDiagram', 'DataDictionary', 'TableOfInstanceAttributes', 'TableOfClassAttributes',
            'TableOfConstants', 'TableOfInstances', 'AttributeClassificationTree', 'VerbsDictionary', 'TableOfConditions', 'TableOfFormulas', 'TableOfRules'):
    F('oc:ConceptualModel', 'oc:hasPart', 'oc:' + key, cite='S025:4.3')

# knowledge acquisition techniques
for key, label, text in (('Brainstorming', 'brainstorming', 'Brainstorming collects candidate terms in a group when the purpose of the ontology is not yet clear.'),
                         ('UnstructuredInterview', 'non-structured interview', 'A non-structured interview with experts gives a first draft of the requirements specification.'),
                         ('StructuredInterview', 'structured interview', 'A structured interview with experts gets detailed knowledge about concepts, properties and relations and evaluates the models.'),
                         ('InformalTextAnalysis', 'informal text analysis', 'Informal text analysis studies the main concepts in books and handbooks.'),
                         ('FormalTextAnalysis', 'formal text analysis', 'Formal text analysis first fixes the text structures to detect, such as definitions and affirmations, and the kind of knowledge each gives.'),
                         ('AcquisitionTool', 'knowledge acquisition tool', 'A knowledge acquisition tool is software that supports the elicitation of knowledge.'),
                         ('SimilarOntologyInspection', 'inspection of similar ontologies', 'Inspection of similar ontologies gives candidate terms for a first glossary.')):
    E('oc:' + key, 'individual', M, label, text, 'S025:4.2', facts=[(T, 'oc:KnowledgeAcquisitionTechnique'), ('oc:usedBy', 'oc:KnowledgeAcquisition')])

# environment functions (4.5)
for key, label, text in (('LexicalSyntacticAnalyzer', 'lexical and syntactic analyzer', 'A lexical and syntactic analyzer checks that the code has no lexical or syntactic error.'),
                         ('Translator', 'ontology translator', 'An ontology translator moves definitions into other target languages.'),
                         ('OntologyEditor', 'ontology editor', 'An ontology editor adds, removes and changes definitions.'),
                         ('OntologyBrowser', 'ontology browser', 'An ontology browser shows the library of ontologies and their definitions.'),
                         ('DefinitionSearcher', 'definition searcher', 'A definition searcher finds the definitions that fit a need.'),
                         ('OntologyEvaluator', 'ontology evaluator', 'An ontology evaluator detects incompleteness, inconsistency and redundant knowledge.'),
                         ('AutomaticMaintainer', 'automatic maintainer', 'An automatic maintainer manages the inclusion, removal and change of definitions.')):
    E('oc:' + key, 'individual', M, label, text, 'S025:4.5', facts=[(T, 'oc:EnvironmentFunction')])

# development goals (101 section 1)
for key, label in (('ShareUnderstanding', 'share a common understanding of information structure'),
                   ('ReuseDomainKnowledge', 'reuse domain knowledge'),
                   ('ExplicitAssumptions', 'make domain assumptions explicit'),
                   ('SeparateKnowledge', 'separate domain knowledge from operational knowledge'),
                   ('AnalyzeKnowledge', 'analyze domain knowledge')):
    E('oc:Goal' + key, 'individual', M, label, f'The goal "{label}" is one of the reasons to build an ontology.', 'S024:1',
      facts=[(T, 'oc:DevelopmentGoal')])

# ---------------------------------------------------------------- Ontology Development 101: frame model and steps
E('oc:FrameClass', 'class', M, 'class',
  'In a frame-based ontology, a class describes a concept of the domain and represents all its instances.', 'S024:2',
  forms=[('concept', 'synonym'), ('classes', 'inflection')], meaning_suffix='')
E('oc:Slot', 'class', M, 'slot',
  'A slot describes a property of a class and its instances: an intrinsic or extrinsic feature, a part or a relation to another individual.',
  'S024:2', forms=[('slots', 'inflection'), ('role', 'synonym'), ('property', 'synonym')])
E('oc:Facet', 'class', M, 'facet',
  'A facet is a restriction on a slot, such as value type, allowed values, cardinality, domain or range.', 'S024:2',
  forms=[('facets', 'inflection'), ('role restriction', 'synonym')])
E('oc:Instance', 'class', M, 'instance',
  'An instance is an individual member of a class. Individual instances are the most specific concepts of a knowledge base.',
  'S024:4.6', forms=[('individual', 'synonym'), ('individual instance', 'synonym'), ('instances', 'inflection')])
E('oc:ClassHierarchy', 'class', M, 'class hierarchy',
  'A class hierarchy arranges classes by the is-a relation from general to specific.', 'S024:4.1',
  forms=[('taxonomy', 'synonym'), ('taxonomic hierarchy', 'synonym'), ('subclass-superclass hierarchy', 'synonym')])
E('oc:IsARelation', 'object_property', M, 'is-a relation',
  'The is-a relation holds from class B to class A when every instance of B is necessarily an instance of A. B is then a kind of A.',
  'S024:4.1', forms=[('is-a', 'synonym'), ('kind-of relation', 'synonym'), ('kind of', 'synonym')])
E('oc:DirectSubclass', 'class', M, 'direct subclass',
  'A direct subclass is a subclass with no other class between it and its superclass in the hierarchy.', 'S024:4.1')
E('oc:SiblingClasses', 'class', M, 'sibling classes',
  'Sibling classes are direct subclasses of the same class.', 'S024:4.2', forms=[('siblings', 'synonym')])
E('oc:MultipleInheritance', 'class', M, 'multiple inheritance',
  'Multiple inheritance makes a class a subclass of several classes, so it inherits slots and facets from all of them.', 'S024:4.3')
E('oc:InverseSlot', 'class', M, 'inverse slot',
  'An inverse slot is a slot whose value follows from the value of another slot in the opposite direction.', 'S024:5.1',
  forms=[('inverse slots', 'inflection'), ('inverse relation', 'synonym')])
E('oc:DefaultValue', 'class', M, 'default value',
  'A default value is a slot value that a new instance receives unless the user sets another value. It adds no restriction.', 'S024:5.2')
E('oc:SlotCardinality', 'class', M, 'slot cardinality',
  'Slot cardinality is the number of values that a slot can have, as single or multiple, or as a minimum and a maximum.', 'S024:3.6',
  forms=[('cardinality', 'synonym'), ('minimum cardinality', 'synonym'), ('maximum cardinality', 'synonym')])
E('oc:SlotValueType', 'class', M, 'slot value type',
  'A slot value type is the kind of value a slot takes: string, number, Boolean, enumerated symbol or instance.', 'S024:3.6',
  forms=[('value type', 'synonym')])
E('oc:SlotDomain', 'class', M, 'domain of a slot',
  'The domain of a slot is the set of classes to which the slot is attached, or whose property the slot describes.', 'S024:3.6',
  forms=[('slot domain', 'synonym')])
E('oc:SlotRange', 'class', M, 'range of a slot',
  'The range of a slot is the set of allowed classes for the values of an instance-type slot.', 'S024:3.6',
  forms=[('range', 'synonym'), ('allowed classes', 'synonym'), ('slot range', 'synonym')])
E('oc:NamingConvention', 'class', M, 'naming convention',
  'A naming convention fixes how names of classes and slots are written: capitalization, delimiters, singular or plural, prefixes and suffixes.',
  'S024:6', forms=[('naming conventions', 'inflection')])
E('oc:TopDownApproach', 'individual', M, 'top-down development',
  'Top-down development defines the most general classes first and then specializes them.', 'S024:3.4',
  forms=[('top-down', 'synonym')], facts=[(T, 'oc:HierarchyApproach')])
E('oc:BottomUpApproach', 'individual', M, 'bottom-up development',
  'Bottom-up development defines the most specific classes first and then groups them into general classes.', 'S024:3.4',
  forms=[('bottom-up', 'synonym')], facts=[(T, 'oc:HierarchyApproach')])
E('oc:MiddleOutApproach', 'individual', M, 'combination development',
  'Combination development defines the salient classes first and then generalizes and specializes them.', 'S024:3.4',
  forms=[('middle-out', 'synonym'), ('middle-out approach', 'synonym'), ('combination approach', 'synonym')],
  facts=[(T, 'oc:HierarchyApproach'), ('oc:correspondsTo', 'oc:MiddleOutIdentification', None, 'S025:4.1')])
E('oc:MiddleOutIdentification', 'individual', M, 'middle-out identification of terms',
  'Middle-out identification of terms finds the primary concepts of the glossary first and specializes or generalizes them only when needed.',
  'S025:4.1', facts=[(T, 'oc:HierarchyApproach')])

E('oc:Ontology101Method', 'individual', M, 'Ontology Development 101 process',
  'The Ontology Development 101 process is an iterative knowledge-engineering method of seven steps for frame-based ontologies.', 'S024:3',
  forms=[('Ontology Development 101', 'synonym')], facts=[(T, 'oc:OntologyDevelopmentMethod')])
STEPS = [
    ('1', 'determine the domain and scope of the ontology', 'The first step answers which domain the ontology covers, what it is for, which questions it answers and who uses and maintains it.'),
    ('2', 'consider reusing existing ontologies', 'The second step checks existing ontologies for refinement, extension or import.'),
    ('3', 'enumerate important terms in the ontology', 'The third step writes a list of all terms to talk about, without classifying them.'),
    ('4', 'define the classes and the class hierarchy', 'The fourth step selects the terms that name independent objects as classes and arranges them by the is-a test.'),
    ('5', 'define the properties of classes', 'The fifth step attaches the remaining terms as slots to the most general class whose instances have the property.'),
    ('6', 'define the facets of the slots', 'The sixth step sets value type, allowed values, cardinality, domain and range of each slot.'),
    ('7', 'create instances', 'The seventh step creates individuals: choose a class, create the individual and fill in its slot values.'),
]
for n, label, text in STEPS:
    E(f'oc:Step101-{n}', 'individual', M, label, text, f'S024:3.{n}', forms=[(f'step {n}', 'synonym')],
      facts=[(T, 'oc:MethodStep'), ('oc:stepOf', 'oc:Ontology101Method'), ('oc:stepNumber', n, 'literal')])
for a, b in zip(range(1, 7), range(2, 8)):
    F(f'oc:Step101-{a}', 'oc:precedes', f'oc:Step101-{b}', cite='S024:3')
F('oc:Step101-2', 'oc:correspondsTo', 'oc:Integration', cite='S025:4.4')
F('oc:Step101-1', 'oc:correspondsTo', 'oc:Specification', cite='S025:4.1')
F('oc:Step101-1', 'oc:produces', 'oc:CompetencyQuestion', cite='S024:3.1')

# ---------------------------------------------------------------- Gruninger and Fox procedure
E('oc:GruningerFoxMethod', 'individual', M, 'TOVE ontology design and evaluation procedure',
  'The TOVE ontology design and evaluation procedure derives an ontology from motivating scenarios and competency questions and proves completeness theorems.',
  'S026:1', forms=[('Grüninger and Fox methodology', 'synonym'), ('TOVE methodology', 'synonym')], facts=[(T, 'oc:OntologyDevelopmentMethod')])
GF = [
    ('1', 'describe the motivating scenario', 'S026:2', 'oc:MotivatingScenario'),
    ('2', 'pose the informal competency questions', 'S026:3', 'oc:InformalCompetencyQuestion'),
    ('3', 'specify the terminology in first-order logic', 'S026:4', 'oc:Terminology'),
    ('4', 'state the formal competency questions', 'S026:5', 'oc:FormalCompetencyQuestion'),
    ('5', 'specify the axioms in first-order logic', 'S026:6', 'oc:OntologyAxiom'),
    ('6', 'prove the completeness theorems', 'S026:7', 'oc:CompletenessTheorem'),
]
for n, label, cite, output in GF:
    E(f'oc:StepGF-{n}', 'individual', M, label, f'Stage {n} of the TOVE procedure: {label}.', cite,
      facts=[(T, 'oc:MethodStep'), ('oc:stepOf', 'oc:GruningerFoxMethod'), ('oc:stepNumber', n, 'literal'), ('oc:produces', output)])
for a, b in zip(range(1, 6), range(2, 7)):
    F(f'oc:StepGF-{a}', 'oc:precedes', f'oc:StepGF-{b}', cite='S026:1')

# ---------------------------------------------------------------- LOT
E('oc:LotMethodology', 'individual', 'lot', 'LOT methodology',
  'The LOT methodology is an industrial method for building ontologies and vocabularies in four workflows.', 'S027:spec',
  forms=[('LOT', 'acronym'), ('Linked Open Terms', 'synonym')], facts=[(T, 'oc:OntologyDevelopmentMethod')])
LOT = [
    ('LotRequirementsSpecification', 'LOT ontology requirements specification', 'The LOT requirements workflow states why the ontology is built and writes and validates its requirements.', 'S027:spec', 'oc:Specification'),
    ('LotImplementation', 'LOT ontology implementation', 'The LOT implementation workflow builds the ontology in a formal language in sprints ordered by requirement priority.', 'S027:impl', 'oc:Implementation'),
    ('LotPublication', 'LOT ontology publication', 'The LOT publication workflow makes the evaluated ontology available at its URI for people and machines.', 'S027:pub', None),
    ('LotMaintenance', 'LOT ontology maintenance', 'The LOT maintenance workflow adds requirements, corrects errors and plans new iterations.', 'S027:maint', 'oc:Maintenance'),
    ('LotConceptualization', 'LOT conceptualization', 'LOT conceptualization organizes the knowledge of the requirements document into an ontology model.', 'S027:impl', 'oc:Conceptualization'),
    ('LotOntologyReuse', 'LOT ontology reuse', 'LOT ontology reuse extracts terms and synonyms from requirements and data and searches existing ontologies that fit them.', 'S027:impl', 'oc:Integration'),
    ('LotEncoding', 'LOT encoding', 'LOT encoding writes the ontology model as OWL code with metadata such as creator, title, publisher, license and version.', 'S027:impl', 'oc:Implementation'),
    ('LotEvaluation', 'LOT evaluation', 'LOT evaluation checks that the ontology has no syntactic, modelling or semantic error and fulfils its scheduled requirements.', 'S027:impl', 'oc:Evaluation'),
    ('LotDocumentation', 'LOT documentation', 'LOT documentation produces the human-readable description of classes and properties, metadata and diagrams of the release candidate.', 'S027:pub', 'oc:Documentation'),
    ('LotPublicationOnline', 'LOT online publication', 'LOT online publication puts the ontology on the Web at its namespace URI with content negotiation.', 'S027:pub', None),
]
for key, label, text, cite, corr in LOT:
    short = label.replace('LOT ', '')
    E('oc:' + key, 'individual', 'lot', label, text, cite, forms=[(short, 'synonym')],
      facts=[(T, 'oc:DevelopmentActivity')] + ([('oc:correspondsTo', corr)] if corr else []))
for key in ('LotRequirementsSpecification', 'LotImplementation', 'LotPublication', 'LotMaintenance'):
    F('oc:LotMethodology', 'oc:hasActivity', 'oc:' + key, cite='S027:spec')
for key in ('LotConceptualization', 'LotOntologyReuse', 'LotEncoding', 'LotEvaluation'):
    F('oc:' + key, 'oc:partOf', 'oc:LotImplementation', cite='S027:impl')
for key in ('LotDocumentation', 'LotPublicationOnline'):
    F('oc:' + key, 'oc:partOf', 'oc:LotPublication', cite='S027:pub')
F('oc:LotRequirementsSpecification', 'oc:produces', 'oc:OntologyRequirementsSpecificationDocument', cite='S027:spec')
F('oc:OntologyRequirementsSpecificationDocument', 'oc:validatedBy', 'oc:DomainExpert', cite='S027:spec')
F('oc:OntologyRequirementsSpecificationDocument', 'oc:validatedBy', 'oc:OntologyUser', cite='S027:spec')
F('oc:LotImplementation', 'oc:produces', 'oc:OntologyVersion', cite='S027:impl')
E('oc:OntologyVersion', 'class', M, 'ontology version',
  'An ontology version is one released state of an ontology. Each implementation iteration outputs a new one.', 'S027:impl',
  forms=[('version', 'synonym'), ('new version', 'synonym')])
E('oc:Sprint', 'class', M, 'sprint',
  'A sprint is one implementation iteration that implements part of the requirements and ends with a new ontology version.', 'S027:impl',
  forms=[('iteration', 'synonym'), ('sprints', 'inflection')])
F('oc:LotMethodology', 'oc:recommendsLifeCycle', 'oc:IterativeSprints', cite='S027:impl')
E('oc:IterativeSprints', 'individual', M, 'iterative sprint life cycle',
  'The iterative sprint life cycle implements the requirements by priority in a series of sprints, each with a new version.', 'S027:impl',
  facts=[(T, 'oc:LifeCycleModel')])
E('oc:ContentNegotiation', 'class', M, 'content negotiation',
  'Content negotiation serves the same ontology URI as HTML documentation to people and as a machine-readable file to programs.', 'S027:pub')

# ---------------------------------------------------------------- modelling rules (101, G&F, METHONTOLOGY, LOT)
RULES_TEXT = [
    ('MR101-NoSingleModel', 'no single correct model', 'S024:3', 'There is no single correct way to model a domain. The best model depends on the application and its expected extensions.'),
    ('MR101-Iterative', 'iterate the ontology', 'S024:3', 'Ontology development is iterative: build a first version, evaluate it in applications or with experts, and revise it.'),
    ('MR101-NounsVerbs', 'model domain objects and relations', 'S024:3', 'Concepts follow the physical or logical objects and the relations of the domain, usually the nouns and verbs of domain sentences.'),
    ('MR101-IsATest', 'is-a test for subclasses', 'S024:4.1', 'Make B a subclass of A only when every instance of B is necessarily an instance of A.'),
    ('MR101-SlotGeneralClass', 'attach a slot at the most general class', 'S024:3.5', 'Attach a slot to the most general class whose instances all have the property. Subclasses inherit it.'),
    ('MR101-DomainRangeGeneral', 'general but fitting domain and range', 'S024:3.6', 'Choose the most general classes for domain and range that still fit every value. Do not choose the top class.'),
    ('MR101-DropSubclass', 'drop a subclass from domain or range', 'S024:3.6', 'When a domain or range lists a class and its subclass, remove the subclass.'),
    ('MR101-UseSuperclass', 'use the superclass for all subclasses', 'S024:3.6', 'When a domain or range lists all subclasses of A but not A, list A alone. When it lists all but a few, consider A.'),
    ('MR101-SingularPlural', 'one grammatical number for class names', 'S024:4.1', 'Do not model the singular and the plural of one concept as subclass and superclass. Use one grammatical number for all class names.'),
    ('MR101-Transitive', 'subclass relation is transitive', 'S024:4.1', 'When C is a subclass of B and B is a subclass of A, C is a subclass of A.'),
    ('MR101-ConceptNotWord', 'classes are concepts, not words', 'S024:4.1', 'A class stands for a concept, not for the word that names it. Synonyms of one concept do not make different classes.'),
    ('MR101-NoCycle', 'avoid class cycles', 'S024:4.1', 'Avoid cycles in the class hierarchy. A cycle makes the classes in it equivalent.'),
    ('MR101-SiblingLevel', 'siblings share one level of generality', 'S024:4.2', 'All siblings below the root share one level of generality.'),
    ('MR101-OneSubclass', 'one direct subclass signals a problem', 'S024:4.2', 'A class with one direct subclass shows a modelling problem or an incomplete ontology.'),
    ('MR101-TooManySubclasses', 'many direct subclasses need intermediate classes', 'S024:4.2', 'A class with more than about a dozen direct subclasses may need intermediate classes.'),
    ('MR101-NewClassReason', 'a subclass says something new', 'S024:4.4', 'Introduce a subclass when it adds slots, has other restrictions or takes part in other relations than its superclass.'),
    ('MR101-TerminologicalHierarchy', 'terminological hierarchies need no new properties', 'S024:4.4', 'Classes of a terminological hierarchy can exist without new properties, for navigation and choice of generality.'),
    ('MR101-ClassOrValue', 'class or property value', 'S024:4.5', 'Model a distinction as classes when its values restrict slots of other classes or separate different kinds; otherwise use a slot value.'),
    ('MR101-StableMembership', 'stable class membership', 'S024:4.5', 'The class of an individual should rarely change. Extrinsic, changing features become slot values.'),
    ('MR101-IndividualsMostSpecific', 'individuals are the most specific concepts', 'S024:4.6', 'Individuals are the most specific concepts of the knowledge base. The most specific answers of the competency questions are candidates.'),
    ('MR101-NaturalHierarchyClasses', 'natural hierarchies are classes', 'S024:4.6', 'Concepts that form a natural hierarchy are classes, because only classes form hierarchies.'),
    ('MR101-LimitScope', 'limit the scope', 'S024:4.7', 'Specialize or generalize at most one level beyond the needs of the application, and keep only the salient properties.'),
    ('MR101-RecordDecisions', 'record design decisions', 'S024:4.7', 'Record modelling decisions in the documentation for later reusers.'),
    ('MR101-DeclareDisjoint', 'declare disjoint classes', 'S024:4.8', 'Declare classes disjoint when they cannot share instances, so a system can detect errors.'),
    ('MR101-NamingConvention', 'define and follow a naming convention', 'S024:6', 'Define one naming convention for classes and slots and follow it everywhere.'),
    ('MR101-NoKindWords', 'no kind words or abbreviations in names', 'S024:6', 'Do not add words such as class or slot to names, avoid abbreviations, and name all direct subclasses of one class alike.'),
    ('GF-ScenarioRequired', 'describe the motivating scenario', 'S026:2', 'Every proposal for a new or extended ontology describes its motivating scenario and intended solutions.'),
    ('GF-Stratify', 'stratify the competency questions', 'S026:3', 'Define competency questions in strata where higher questions use the answers of lower ones. A set of lookup questions only shows a poor design.'),
    ('GF-JustifyByQuestion', 'justify each element by a question', 'S026:3', 'Every object, attribute, relation and axiom of a proposal has an informal competency question that needs it.'),
    ('GF-TermsCoverQuestions', 'terminology covers the formal questions', 'S026:5', 'Every term of the formal competency questions belongs to the terminology of the ontology.'),
    ('GF-AxiomsSufficient', 'axioms necessary and sufficient', 'S026:6', 'The axioms must be necessary and sufficient to express the competency questions and characterize their solutions. Add objects or axioms until they are.'),
    ('GF-AxiomsGiveMeaning', 'axioms give the meaning', 'S026:6', 'A set of objects or ground terms alone is not an ontology. Axioms define the meaning of the terms.'),
    ('GF-PreserveTheorems', 'extensions preserve completeness', 'S026:7', 'Any extension of the ontology preserves its completeness theorems.'),
    ('METH-EvaluateEarly', 'evaluate early', 'S025:3', 'Do most of the evaluation in the early stages to prevent error propagation.'),
    ('METH-ReuseDefinitions', 'reuse existing definitions', 'S025:4.4', 'Inspect meta-ontologies and libraries for coherent definitions, check translators, and record the reuse in an integration document.'),
    ('METH-JustifyMissing', 'justify missing definitions', 'S025:4.4', 'When a needed term is missing in the reused ontology, justify the new definition and its benefit to the maintainer.'),
    ('LOT-ValidateRequirements', 'validate requirements with experts', 'S027:spec', 'Domain experts and users validate that the requirements are correct and complete.'),
    ('LOT-MetadataInCode', 'metadata in the ontology code', 'S027:impl', 'The ontology code holds creator, title, publisher, license and version.'),
    ('LOT-PublishAtUri', 'publish at the ontology URI', 'S027:pub', 'Publish the ontology at its URI as documentation and as a machine-readable file.'),
]
for key, label, cite, text in RULES_TEXT:
    E('oc:' + key, 'individual', M, label, text, cite, facts=[(T, 'oc:ModellingRule')])

# ---------------------------------------------------------------- OBO principles
E('oc:OntologyPrinciple', 'class', Q, 'ontology principle',
  'An ontology principle is a normative rule that an ontology community applies to its ontologies.', 'S028:quick-summary',
  forms=[('principle', 'synonym'), ('principles', 'inflection')])
OBO = [
    (1, 'Open', 'open ontology', 'The ontology is open to all, on condition of attribution and of no changed redistribution under the same name or identifiers.'),
    (2, 'Common Format', 'common format', 'The ontology is available in a common formal language and an accepted concrete syntax.'),
    (3, 'URI/Identifier Space', 'identifier space', 'Each ontology has a unique IRI in the form of an OBO permanent URL.'),
    (4, 'Versioning', 'versioning', 'The provider documents a versioning procedure, and versions are marked, stored and released.'),
    (5, 'Scope', 'clearly specified scope', 'The ontology has a clearly stated scope and its content stays in that scope.'),
    (6, 'Textual Definitions', 'textual definitions', 'Most classes, and the top-level terms in particular, have textual definitions.'),
    (7, 'Relations', 'reuse of relations', 'Existing relations are reused, and new relations are proposed to the Relations Ontology.'),
    (8, 'Documentation', 'documentation principle', 'The owners provide documentation of the life-cycle processes for users and developers.'),
    (9, 'Documented Plurality of Users', 'plurality of users', 'The developers document use by several independent people or organizations.'),
    (10, 'Commitment To Collaboration', 'collaboration', 'Development is collaborative.'),
    (11, 'Locus of Authority', 'locus of authority', 'One responsible person handles communication with the community and the Foundry and ensures feedback is addressed.'),
    (12, 'Naming Conventions', 'unique primary labels', 'Primary labels are unique within the ontology and should be unique among OBO ontologies.'),
    (13, 'Notification of Changes', 'notification of changes', 'Major changes are announced to stakeholders before release.'),
    (16, 'Maintenance', 'maintenance principle', 'The ontology follows changes in scientific consensus and responds to community requests.'),
    (19, 'Term Stability', 'term stability', 'A definition always denotes the same referents. A change of referents needs a new term with a new IRI and definition.'),
    (20, 'Responsiveness', 'responsiveness', 'Developers offer channels for community participation and respond to requests.'),
]
E('oc:OboFoundryPrinciples', 'individual', Q, 'OBO Foundry principles',
  'The OBO Foundry principles are the normative rules for ontologies of the OBO Foundry.', 'S028:quick-summary',
  facts=[(T, 'oc:PrincipleSet')])
E('oc:PrincipleSet', 'class', Q, 'principle set', 'A principle set is a published list of ontology principles.', 'S028:quick-summary')
for n, name, label, text in OBO:
    E(f'oc:OboP{n}', 'individual', 'obo', label, text, f'S028:P{n}', forms=[(f'P{n}', 'abbreviation'), (name, 'synonym')],
      facts=[(T, 'oc:OntologyPrinciple'), ('oc:memberOf', 'oc:OboFoundryPrinciples'), ('oc:principleNumber', str(n), 'literal')])
F('oc:OboP19', 'oc:correspondsTo', 'oc:MR101-ConceptNotWord', cite='S028:P19')

# ---------------------------------------------------------------- OOPS! pitfalls
E('oc:Pitfall', 'class', Q, 'pitfall',
  'A pitfall is a modelling error pattern that lowers the quality of an ontology.', 'S035:Pitfall Catalogue',
  forms=[('pitfalls', 'inflection'), ('modelling pitfall', 'synonym')])
E('oc:ImportanceLevel', 'class', Q, 'pitfall importance level',
  'A pitfall importance level states how much a pitfall harms an ontology.', 'S035:Pitfall Catalogue',
  forms=[('importance level', 'synonym'), ('severity', 'synonym')])
for key, label, text in (('Critical', 'critical', 'A critical pitfall must be corrected because it harms consistency, reasoning or applicability.'),
                         ('Important', 'important', 'An important pitfall should be corrected, though the ontology still works.'),
                         ('Minor', 'minor', 'A minor pitfall is not a real problem, but its correction makes the ontology better.')):
    E('oc:' + key, 'individual', Q, label, text, 'S035:Pitfall Catalogue', facts=[(T, 'oc:ImportanceLevel')])
F('oc:Critical', 'oc:moreSevereThan', 'oc:Important', cite='S035:Pitfall Catalogue')
F('oc:Important', 'oc:moreSevereThan', 'oc:Minor', cite='S035:Pitfall Catalogue')
PIT = [
    (1, 'creating polysemous elements', 'Critical', 'One element stands for several meanings.'),
    (2, 'creating synonyms as classes', 'Minor', 'Several classes with synonym names are declared equivalent in one namespace.'),
    (3, 'creating the relationship is instead of a built-in', 'Critical', 'A relation named is replaces subclass, type or same-as primitives.'),
    (4, 'creating unconnected ontology elements', 'Minor', 'Classes or properties have no relation to the rest of the ontology.'),
    (5, 'defining wrong inverse relationships', 'Critical', 'Two relations are declared inverse when they are not.'),
    (6, 'including cycles in a class hierarchy', 'Critical', 'A class is a direct or indirect subclass of its own subclass.'),
    (7, 'merging different concepts in the same class', 'Minor', 'A class name refers to two or more concepts.'),
    (8, 'missing annotations', 'Minor', 'An element has no label or definition for human readers.'),
    (9, 'missing domain information', 'Minor', 'The ontology lacks domain knowledge that its requirements or completeness need.'),
    (10, 'missing disjointness', 'Important', 'Classes or properties that cannot share members have no disjointness axiom.'),
    (11, 'missing domain or range in properties', 'Important', 'A property has no domain or no range.'),
    (12, 'equivalent properties not explicitly declared', 'Important', 'Duplicated relations or attributes have no equivalent-property axiom.'),
    (13, 'inverse relationships not explicitly declared', 'Minor', 'A non-symmetric relation has no declared inverse.'),
    (14, 'misusing owl:allValuesFrom', 'Critical', 'The universal restriction serves as default where the existential one is meant.'),
    (15, 'using some not in place of not some', 'Critical', 'The negation and the existential quantifier are placed in the wrong order.'),
    (16, 'using a primitive class in place of a defined one', 'Critical', 'A class has only necessary conditions where automatic classification needs necessary and sufficient ones.'),
    (17, 'overspecializing a hierarchy', 'Important', 'Leaf classes are defined that will have no instances.'),
    (18, 'overspecializing the domain or range', 'Important', 'A domain or range excludes individuals or values that belong to it.'),
    (19, 'defining multiple domains or ranges in properties', 'Critical', 'Several domain or range statements on one property act as their intersection.'),
    (20, 'misusing ontology annotations', 'Minor', 'The contents of annotation properties are swapped or misused.'),
    (21, 'using a miscellaneous class', 'Minor', 'A class only collects the instances that fit no sibling class.'),
    (22, 'using different naming conventions in the ontology', 'Minor', 'Elements follow different naming conventions.'),
    (23, 'duplicating a datatype already provided by the implementation language', 'Important', 'A class and individuals copy an existing datatype.'),
    (24, 'using recursive definitions', 'Important', 'An element appears in its own definition.'),
    (25, 'defining a relationship as inverse to itself', 'Important', 'A relation is its own inverse instead of being declared symmetric.'),
    (26, 'defining inverse relationships for a symmetric one', 'Important', 'A symmetric property has a declared inverse.'),
    (27, 'defining wrong equivalent properties', 'Critical', 'Two properties with different meanings are declared equivalent.'),
    (28, 'defining wrong symmetric relationships', 'Critical', 'A relation that is not symmetric is declared symmetric.'),
    (29, 'defining wrong transitive relationships', 'Critical', 'A relation that is not transitive is declared transitive.'),
    (30, 'equivalent classes not explicitly declared', 'Important', 'Duplicated concepts, also across reused ontologies, have no equivalent-class axiom.'),
    (31, 'defining wrong equivalent classes', 'Critical', 'Two classes are declared equivalent when they are not.'),
    (32, 'several classes with the same label', 'Minor', 'Two or more classes carry the same name label.'),
    (33, 'creating a property chain with just one property', 'Minor', 'A property chain axiom has a chain of one property.'),
    (34, 'untyped class', 'Important', 'An element is used as a class without a class declaration.'),
    (35, 'untyped property', 'Important', 'An element is used as a property without a property declaration.'),
    (36, 'URI contains file extension', 'Minor', 'An ontology URI ends with a file extension.'),
    (37, 'ontology not available on the Web', 'Critical', 'The ontology code or documentation is missing at its URI.'),
    (38, 'no OWL ontology declaration', 'Important', 'The ontology header with its metadata is not declared.'),
    (39, 'ambiguous namespace', 'Critical', 'Neither the ontology URI nor the base namespace is declared.'),
    (40, 'namespace hijacking', 'Critical', 'Terms are used in a namespace that does not define them.'),
    (41, 'no license declared', 'Important', 'The ontology metadata has no license.'),
]
for n, label, level, text in PIT:
    E(f'oc:P{n:02d}', 'individual', 'oops', label, 'The pitfall "' + label + '": ' + text, f'S035:panelsStayOpen-heading{n - 1}',
      forms=[(f'P{n:02d}', 'abbreviation')], facts=[(T, 'oc:Pitfall'), ('oc:hasImportance', 'oc:' + level)])
for pit, rule, cite in (('oc:P06', 'oc:MR101-NoCycle', 'S024:4.1'), ('oc:P02', 'oc:MR101-ConceptNotWord', 'S024:4.1'),
                        ('oc:P10', 'oc:MR101-DeclareDisjoint', 'S024:4.8'), ('oc:P22', 'oc:MR101-NamingConvention', 'S024:6'),
                        ('oc:P08', 'oc:OboP6', 'S028:P6'), ('oc:P18', 'oc:MR101-DomainRangeGeneral', 'S024:3.6'),
                        ('oc:P01', 'oc:MR101-ConceptNotWord', 'S024:4.1'), ('oc:P41', 'oc:LOT-MetadataInCode', 'S027:impl'),
                        ('oc:P37', 'oc:LOT-PublishAtUri', 'S027:pub'), ('oc:P17', 'oc:MR101-LimitScope', 'S024:4.7')):
    F(pit, 'oc:avoidedBy', rule, cite=cite)

# ---------------------------------------------------------------- relations of this ontology (declarations)
P = 'object_property'
E('oc:precedes', P, M, 'precedes', 'x precedes y when x comes before y in an order of steps, states or levels.', 'S024:3',
  facts=[(T, 'owl:TransitiveProperty'), ('owl:inverseOf', 'oc:follows')])
E('oc:follows', P, M, 'follows', 'x follows y when y precedes x.', 'S024:3')
E('oc:hasPart', P, M, 'has part', 'x has part y when y is a component of x.', 'S025:4.3', facts=[('owl:inverseOf', 'oc:partOf')])
E('oc:partOf', P, M, 'part of', 'x is part of y when x is a component of y.', 'S025:4.3', facts=[(T, 'owl:TransitiveProperty')])
E('oc:produces', P, M, 'produces', 'An activity or step produces an artefact when the artefact is its output.', 'S025:4',
  facts=[('rdfs:domain', 'oc:DevelopmentActivityOrStep')])
E('oc:DevelopmentActivityOrStep', 'class', M, 'activity or step', 'An activity or step is a development activity or a method step.', 'S025:4')
F('oc:DevelopmentActivity', SUB, 'oc:DevelopmentActivityOrStep', cite='S025:4')
F('oc:MethodStep', SUB, 'oc:DevelopmentActivityOrStep', cite='S024:3')
E('oc:hasActivity', P, M, 'has activity', 'A method has an activity when the method prescribes it.', 'S025:4',
  facts=[('rdfs:domain', 'oc:OntologyDevelopmentMethod'), ('rdfs:range', 'oc:DevelopmentActivity'), ('owl:inverseOf', 'oc:activityIn')])
E('oc:activityIn', P, M, 'activity in', 'An activity is in a method when the method prescribes it.', 'S025:4')
E('oc:activityOf', P, M, 'activity of', 'An activity is listed in an activity list.', 'S025:2', facts=[('rdfs:range', 'oc:DevelopmentActivityList')])
E('oc:stepOf', P, M, 'step of', 'A step belongs to a method.', 'S024:3',
  facts=[('rdfs:domain', 'oc:MethodStep'), ('rdfs:range', 'oc:OntologyDevelopmentMethod'), ('owl:inverseOf', 'oc:hasStep')])
E('oc:hasStep', P, M, 'has step', 'A method has a step.', 'S024:3')
E('oc:correspondsTo', P, M, 'corresponds to', 'Two activities or steps of different methods correspond when they pursue the same goal.', 'S025:4',
  facts=[(T, 'owl:SymmetricProperty')])
E('oc:usedBy', P, M, 'used by', 'A technique is used by an activity.', 'S025:4.2',
  facts=[('rdfs:domain', 'oc:KnowledgeAcquisitionTechnique'), ('owl:inverseOf', 'oc:usesTechnique')])
E('oc:usesTechnique', P, M, 'uses technique', 'An activity uses a technique.', 'S025:4.2')
E('oc:validatedBy', P, M, 'validated by', 'An artefact is validated by a role.', 'S027:spec', facts=[('rdfs:range', 'oc:OntologyRole')])
E('oc:recommendsLifeCycle', P, M, 'recommends life cycle', 'A method recommends a life-cycle model.', 'S025:3',
  facts=[('rdfs:domain', 'oc:OntologyDevelopmentMethod'), ('rdfs:range', 'oc:LifeCycleModel')])
E('oc:memberOf', P, Q, 'member of', 'A principle is a member of a principle set.', 'S028:quick-summary', facts=[('rdfs:range', 'oc:PrincipleSet')])
E('oc:hasImportance', P, Q, 'has importance', 'A pitfall has an importance level.', 'S035:Pitfall Catalogue',
  facts=[(T, 'owl:FunctionalProperty'), ('rdfs:domain', 'oc:Pitfall'), ('rdfs:range', 'oc:ImportanceLevel')])
E('oc:moreSevereThan', P, Q, 'more severe than', 'One importance level is more severe than another.', 'S035:Pitfall Catalogue',
  facts=[(T, 'owl:TransitiveProperty'), ('rdfs:domain', 'oc:ImportanceLevel'), ('rdfs:range', 'oc:ImportanceLevel')])
E('oc:avoidedBy', P, Q, 'avoided by', 'A pitfall is avoided by following a rule or principle.', 'S035:Pitfall Catalogue',
  facts=[('rdfs:domain', 'oc:Pitfall')])
E('oc:stepNumber', 'datatype_property', M, 'step number', 'The step number gives the position of a step in its method.', 'S024:3')
E('oc:principleNumber', 'datatype_property', Q, 'principle number', 'The principle number is the number of a principle in its set.', 'S028:quick-summary')

# ---------------------------------------------------------------- reasoning rules: modelling checks from the sources
R('oc:rule-class-cycle', 'S035:panelsStayOpen-heading5',
  'Two different classes are each a subclass of the other, directly or through the transitive closure.',
  'Flag a violation of pitfall P06 on both classes.',
  body=[['?a', 'rdfs:subClassOf', '?b'], ['?b', 'rdfs:subClassOf', '?a'], ['?a', 'rdf:type', 'owl:Class']],
  head=['?a', 'kb:violates', 'oc:rule-class-cycle', 'literal'], stratum=1)
R('oc:rule-disjoint-superclasses', 'S024:4.8',
  'A class is a subclass of two classes that are declared disjoint.',
  'Flag the class as unsatisfiable: it can have no instance.',
  body=[['?c', 'rdfs:subClassOf', '?a'], ['?c', 'rdfs:subClassOf', '?b'], ['?a', 'owl:disjointWith', '?b']],
  head=['?c', 'kb:violates', 'oc:rule-disjoint-superclasses', 'literal'], stratum=1)
R('oc:rule-self-inverse', 'S035:panelsStayOpen-heading24',
  'A property is declared the inverse of itself.', 'Flag pitfall P25: declare the property symmetric instead.',
  body=[['?p', 'owl:inverseOf', '?p']], head=['?p', 'oc:showsPitfall', 'oc:P25'], stratum=1)
R('oc:rule-symmetric-with-inverse', 'S035:panelsStayOpen-heading25',
  'A symmetric property has a declared inverse that is another property.', 'Flag pitfall P26.',
  body=[['?p', 'rdf:type', 'owl:SymmetricProperty'], ['?p', 'owl:inverseOf', '?q']],
  head=['?p', 'oc:showsPitfall', 'oc:P26'], stratum=1)
R('oc:rule-missing-domain', 'S035:panelsStayOpen-heading10',
  'An object property of this ontology has no domain statement.', 'Flag pitfall P11.',
  body=[['?p', 'rdf:type', 'owl:ObjectProperty'], ['?p', 'oc:declaredIn', 'oc:ThisOntology']],
  negated=[[['?p', 'rdfs:domain', '?d']]],
  exceptions=[dict(negated_predicate='rdfs:domain', description='The property has a domain statement, asserted or derived.')],
  head=['?p', 'oc:showsPitfall', 'oc:P11'], stratum=1)
R('oc:rule-missing-range', 'S035:panelsStayOpen-heading10',
  'An object property of this ontology has no range statement.', 'Flag pitfall P11.',
  body=[['?p', 'rdf:type', 'owl:ObjectProperty'], ['?p', 'oc:declaredIn', 'oc:ThisOntology']],
  negated=[[['?p', 'rdfs:range', '?d']]],
  exceptions=[dict(negated_predicate='rdfs:range', description='The property has a range statement, asserted or derived.')],
  head=['?p', 'oc:showsPitfall', 'oc:P11'], stratum=1, priority=1)
R('oc:rule-missing-inverse', 'S035:panelsStayOpen-heading12',
  'An object property of this ontology is not symmetric and has no declared inverse.', 'Flag pitfall P13.',
  body=[['?p', 'rdf:type', 'owl:ObjectProperty'], ['?p', 'oc:declaredIn', 'oc:ThisOntology']],
  negated=[[['?p', 'owl:inverseOf', '?q']], [['?r', 'owl:inverseOf', '?p']], [['?p', 'rdf:type', 'owl:SymmetricProperty']]],
  exceptions=[dict(negated_predicate='owl:inverseOf', description='An inverse is declared in either direction.'),
              dict(negated_predicate='rdf:type', description='The property is declared symmetric.')],
  head=['?p', 'oc:showsPitfall', 'oc:P13'], stratum=2)
R('oc:rule-subclass-of-two-disjoint-pitfall', 'S024:4.8',
  'A class has two superclasses that are disjoint.', 'Link the class to pitfall P10 context: the disjointness revealed an error.',
  body=[['?c', 'rdfs:subClassOf', '?a'], ['?c', 'rdfs:subClassOf', '?b'], ['?a', 'owl:disjointWith', '?b']],
  head=['?c', 'oc:showsPitfall', 'oc:P31'], stratum=1, priority=2)
E('oc:showsPitfall', P, Q, 'shows pitfall', 'An ontology element shows a pitfall when a check finds the error pattern of the pitfall on it.',
  'S035:Pitfall Catalogue', facts=[('rdfs:range', 'oc:Pitfall')])
E('oc:declaredIn', P, M, 'declared in', 'An element is declared in the ontology that defines it.', 'S035:panelsStayOpen-heading39',
  facts=[('rdfs:range', 'owl:Ontology')])
E('oc:ThisOntology', 'individual', M, 'ontology of ontology creation',
  'The ontology of ontology creation describes methods, activities, artefacts, rules, pitfalls, languages and tools for building ontologies.',
  'S024:3', facts=[(T, 'owl:Ontology')])

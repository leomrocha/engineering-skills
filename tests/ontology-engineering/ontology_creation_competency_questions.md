# Competency questions: ontology of ontology creation

These questions define the acceptance tests for an ontology of ontology creation in the SQLite knowledge base. Each later SQL test cites a question ID. The expected answers state the technical items as the sources state them.

## Sources

The source IDs are stable IDs of the local source register of the ontology work. Each row gives the title, edition and URI.

| ID | Title | Edition | URI |
|---|---|---|---|
| S005 | RDF Schema 1.1 | W3C Recommendation 2014-02-25 | https://www.w3.org/TR/rdf-schema/ |
| S007 | OWL 2 Web Ontology Language Primer (Second Edition) | W3C Recommendation 2012-12-11 | https://www.w3.org/TR/owl2-primer/ |
| S009 | OWL 2 Web Ontology Language Profiles (Second Edition) | W3C Recommendation 2012-12-11 | https://www.w3.org/TR/owl2-profiles/ |
| S013 | SKOS Simple Knowledge Organization System Reference | W3C Recommendation 2009-08-18 | https://www.w3.org/TR/skos-reference/ |
| S015 | Lexicon Model for Ontologies (OntoLex-Lemon) | W3C Final Community Group Report 2016-05-10 | https://www.w3.org/2016/05/ontolex/ |
| S016 | Shapes Constraint Language (SHACL) | W3C Recommendation 2017-07-20 | https://www.w3.org/TR/shacl/ |
| S018 | SPARQL 1.1 Query Language | W3C Recommendation 2013-03-21 | https://www.w3.org/TR/sparql11-query/ |
| S021 | PROV-O: The PROV Ontology | W3C Recommendation 2013-04-30 | https://www.w3.org/TR/prov-o/ |
| S022 | Data Catalog Vocabulary (DCAT) Version 3 | W3C Recommendation 2024-08-22 | https://www.w3.org/TR/vocab-dcat-3/ |
| S024 | Ontology Development 101: A Guide to Creating Your First Ontology (Noy, McGuinness) | Stanford, 2001 | https://protege.stanford.edu/publications/ontology_development/ontology101.pdf |
| S025 | METHONTOLOGY: From Ontological Art Towards Ontological Engineering (Fernández-López, Gómez-Pérez, Juristo) | AAAI Spring Symposium SS-97-06, 1997 | https://cdn.aaai.org/Symposia/Spring/1997/SS-97-06/SS97-06-005.pdf |
| S026 | Methodology for the Design and Evaluation of Ontologies (Grüninger, Fox) | IJCAI-95 workshop, 1995 | https://www.eil.utoronto.ca/wp-content/uploads/enterprise-modelling/papers/gruninger-ijcai95.pdf |
| S027 | LOT: Linked Open Terms methodology | web page, retrieved 2026-12-07 | https://lot.linkeddata.es/ |
| S028 | OBO Foundry Principles: Overview | web page, retrieved 2026-12-07 | https://obofoundry.org/principles/fp-000-summary.html |
| S029 | Basic Formal Ontology 2020, core | versionIRI http://purl.obolibrary.org/obo/bfo/2020/bfo-core.owl | https://purl.obolibrary.org/obo/bfo/2020/bfo-core.owl |
| S031 | Information Artifact Ontology | versionIRI http://purl.obolibrary.org/obo/iao/2026-03-30/iao.owl | https://purl.obolibrary.org/obo/iao.owl |
| S035 | OOPS! pitfall catalogue | web page, retrieved 2026-12-07 | https://oops.linkeddata.es/catalogue.jsp |

## Fields

1. **ID:** stable identifier `CQ-OC-NN`. Later phases cite it in SQL tests.
2. **Level:** `L1` is a lookup of stored records. `L2` needs the answer of another question, a join over several records, a transitive closure or a rule. Grüninger and Fox ask for this stratification (S026, section 3).
3. **Question:** the question that the ontology must answer.
4. **Expected answer:** the answer as the source states it. It is the acceptance value for the SQL query.
5. **Source:** source ID and section locator.

## Activities and life cycle

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-01 | L1 | Which activities make up the ontology development process in METHONTOLOGY? | Specification, knowledge acquisition, conceptualization, integration, implementation, evaluation and documentation. Planning and maintenance are the first and last life-cycle activities. | S025, sections 2, 3 and 4.1 to 4.7 |
| CQ-OC-02 | L1 | Which life-cycle model does METHONTOLOGY recommend, and for which reason? | Evolving prototypes. This model lets the ontologist add, change and remove definitions at any time. The waterfall model forbids change after a phase ends. The incremental model adds only planned layers. | S025, section 3 |
| CQ-OC-03 | L1 | Which activities run during the complete life cycle, in parallel with the development states? | Knowledge acquisition, evaluation and documentation. Most knowledge acquisition happens during specification and decreases later. | S025, section 3, Figure 1; section 4.2 |
| CQ-OC-04 | L1 | Which information must an ontology specification document contain? | The purpose (intended uses, scenarios of use, end users), the level of formality of the implemented ontology, and the scope (the terms to represent, their characteristics and their granularity). | S025, section 4.1 |
| CQ-OC-05 | L1 | Which intermediate representations does conceptualization produce? | A glossary of terms (concepts, instances, verbs, properties), concept classification trees, verb diagrams, a data dictionary, tables of instance attributes, class attributes, constants and instances, attribute classification trees, and tables of formulas and rules. | S025, section 4.3 |
| CQ-OC-06 | L1 | What is the difference between verification and validation of an ontology? | Verification checks the correctness of the ontology, its software environment and its documentation against a frame of reference, such as the requirements specification. Validation checks that they correspond to the system they represent. Evaluation covers both, during and between phases. | S025, section 4.6 |
| CQ-OC-07 | L1 | Which ordered steps does Ontology Development 101 give? | 1 determine domain and scope; 2 consider reuse of existing ontologies; 3 enumerate the terms; 4 define classes and the class hierarchy; 5 define the properties (slots); 6 define the facets of the slots; 7 create instances. The process is iterative. | S024, section 3 |
| CQ-OC-08 | L2 | Which activity of METHONTOLOGY corresponds to step 2 of Ontology Development 101, and what does it produce? | Integration corresponds to reuse. It inspects existing ontologies and meta-ontologies, selects definitions to reuse, and records them in an integration document. | S024, section 3, step 2; S025, section 4.4 |
| CQ-OC-09 | L1 | Which requirement artefact does the LOT methodology produce, and who validates it? | An ontology requirements specification document with requirements as competency questions or statements. Domain experts and users validate that the requirements are correct and complete. | S027, section "Ontology requirements specification" |
| CQ-OC-10 | L1 | How does the LOT methodology organise ontology implementation? | In iterations (sprints) that follow the priority of the requirements. Each iteration implements part of the requirements and outputs a new version of the ontology. Requirements can change during development. | S027, section "Ontology implementation" |

## Requirements and competency questions

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-11 | L1 | What is a competency question? | A question that the ontology must be able to answer. It states a requirement. It justifies the objects and constraints of the ontology and evaluates its expressiveness. It creates no ontological commitment by itself. | S026, section 3; S024, section 3, step 1 |
| CQ-OC-12 | L1 | In which order do the stages of the Grüninger and Fox procedure run? | Motivating scenario, informal competency questions, terminology in first-order logic, formal competency questions, axioms in first-order logic, completeness theorems. | S026, section 1 and Figure 1 |
| CQ-OC-13 | L1 | What must a proposal for a new or extended ontology describe? | The motivating scenario and the intended solutions to the problems of the scenario. These give the rationale for the objects in the ontology. | S026, section 2 |
| CQ-OC-14 | L1 | How must a set of competency questions be structured? | In strata. Higher-level questions use the answers of lower-level questions. A set with lookup questions only is a sign of a poor design. | S026, section 3 |
| CQ-OC-15 | L1 | Which questions fix the domain and scope of an ontology? | Which domain the ontology covers, what the ontology is used for, which types of questions it answers, and who uses and maintains it. | S024, section 3, step 1 |
| CQ-OC-16 | L2 | Which competency questions decide where classes end and individuals begin? | The most specific items that answer the competency questions are candidates for individuals. The granularity of the application sets this level. | S024, section 4.6; S024, section 3, step 1 |

## Classes, properties and definitions

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-17 | L1 | Which approaches exist to build a class hierarchy? | Top-down (general classes first), bottom-up (most specific classes first) and combination, also called middle-out (salient classes first, then generalise and specialise). | S024, section 3, step 4 |
| CQ-OC-18 | L1 | Which test decides that class B is a subclass of class A? | Every instance of B is necessarily an instance of A. B is a kind of A. | S024, section 3, step 4, and section 4.1; S007, section 4.2 |
| CQ-OC-19 | L1 | When must a concept be a class instead of an individual? | When the concepts form a natural hierarchy. A concept that needs subclasses or instances must be a class. | S024, section 4.6 |
| CQ-OC-20 | L2 | What does a disjointness declaration let a tool detect? | A class that is a subclass of two disjoint classes. Such a class can have no instance and shows a modelling error. | S024, section 4.8; S007, section 4.3 |
| CQ-OC-21 | L1 | Which kinds of properties can become slots of a class, and at which class must a slot be attached? | Intrinsic properties, extrinsic properties, parts, and relations to other individuals. A slot is attached at the most general class whose instances have the property. Subclasses inherit it. | S024, section 3, step 5 |
| CQ-OC-22 | L1 | What do rdfs:domain and rdfs:range state? | A domain statement makes every resource that has the property an instance of the domain class. A range statement makes every value of the property an instance of the range class. Both are entailments, not checks. | S005, sections 3.1 and 3.2 |
| CQ-OC-23 | L1 | Which OBO principle requires textual definitions, and for which terms? | Principle 6. Most classes must have a textual definition, the top-level terms in particular. | S028, quick summary, P6 |
| CQ-OC-24 | L1 | What must an ontology do when a changed definition would change the things a term denotes? | Create a new term with a new identifier and a new definition. The old term keeps its meaning. | S028, quick summary, P19 |
| CQ-OC-25 | L2 | Which upper-level split does BFO 2020 make, and where does an information content entity of IAO sit in it? | Entity splits into continuant and occurrent. An information content entity (IAO_0000030) is a subclass of generically dependent continuant (BFO_0000031), which is a subclass of continuant. | S029, classes BFO_0000001, BFO_0000002, BFO_0000003, BFO_0000031; S031, class IAO_0000030 |
| CQ-OC-26 | L1 | How does IAO link a document to the thing that the document describes? | Through the relation "is about" (IAO_0000136). Its domain is information content entity. The thing, the information about the thing and the document are separate entities. | S031, object property IAO_0000136 |

## Terms, meanings and vocabulary

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-27 | L1 | Which layers does OntoLex-Lemon separate between a written word and an ontology entity? | The lexical entry with its forms (written representations), the lexical sense, and the ontology entity that the sense refers to. A lexical concept can group senses. | S015, sections 3.1, 3.2, 3.4 and 3.6 |
| CQ-OC-28 | L1 | What is a lexical sense, and what can it carry? | The pairing of exactly one lexical entry with exactly one ontology entity. It carries the conditions under which the entry has that meaning, for example domain, register or context. | S015, section 3.4 |
| CQ-OC-29 | L1 | How many preferred labels can a SKOS resource have? | At most one preferred label for each language tag. Preferred, alternative and hidden labels are pairwise disjoint: one string cannot have two of these roles on one resource. | S013, section 5.4, conditions S13 and S14 |
| CQ-OC-30 | L1 | Which modelling pitfall arises when one element stands for several meanings, and how severe is it? | Pitfall P01, polysemous elements. The catalogue rates it critical. | S035, P01 |
| CQ-OC-31 | L2 | Which records must a term with two meanings in two domains have in the KB, to avoid pitfall P01? | One lexical entry, two lexical senses, and two ontology entities. Each sense names its domain. Each entity has its own definition and source. | S015, section 3.4; S035, P01; S028, P6 |
| CQ-OC-32 | L1 | Which pitfalls concern missing human-readable information or missing links? | P08, missing annotations (labels, definitions), rated minor. P04, unconnected elements, rated minor. P11, missing domain or range in properties, rated important. | S035, P04, P08 and P11 |

## Hierarchies, reasoning and checks

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-33 | L1 | Is skos:broader transitive? | No. skos:broader is a sub-property of skos:broaderTransitive, which is transitive. A transitive closure of the hierarchy uses skos:broaderTransitive. | S013, section 8.4, conditions S22 and S24; section 8.6.6 |
| CQ-OC-34 | L1 | What is a cycle in a class hierarchy, and how severe is it? | Class A is a direct or indirect subclass of class B, and B is a direct or indirect subclass of A. Pitfall P06, rated critical. SKOS, in contrast, accepts a cycle in skos:broaderTransitive as consistent. | S035, P06; S013, section 8.6.8 |
| CQ-OC-35 | L1 | Which OWL 2 profile is made for rule-based reasoning, and in which form does the standard give its rules? | OWL 2 RL. The standard gives the OWL 2 RL/RDF rules as first-order implications over triples. Rule engines and logic programs can execute them. The profile avoids inference of individuals that are not in the data. | S009, sections 4.1 and 4.3 |
| CQ-OC-36 | L1 | Which OWL 2 profile fits ontologies with very large numbers of classes, and which reasoning tasks stay polynomial in it? | OWL 2 EL. Consistency, class subsumption and instance checking are decidable in polynomial time. | S009, section 2 |
| CQ-OC-37 | L1 | Which OWL 2 profile lets a relational database answer queries through an ontology? | OWL 2 QL. A query is rewritten into an SQL query over the stored data. | S009, section 3 |
| CQ-OC-38 | L2 | Which assumption does OWL use for a missing fact, and which standard checks a closed set of properties? | OWL uses the open-world assumption: a missing fact can be true. A database uses the closed-world assumption. SHACL checks a closed shape with sh:closed and sh:ignoredProperties and reports each violation in a validation report. | S007, section 2; S016, sections 4.8.1 and 3.6 |
| CQ-OC-39 | L1 | Which SPARQL query form creates new triples and can serve as a rule? | CONSTRUCT. It returns a graph built from a template for each query solution. | S018, section 16.2 |

## Provenance, distribution and versions

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-40 | L2 | Which records describe the provenance and the versions of a KB record and its source file? | PROV-O: an entity (the record or file), the activity that generated it, and the agent responsible; prov:wasDerivedFrom links a record to its source. DCAT: a dataset with distributions (download URL, checksum) and version links (dcat:version, dcat:previousVersion, dcat:hasVersion). OBO: documented versioning with marked and released versions, and notice of major changes. | S021, section 3.1; S022, sections 6.8, 6.17 and 11; S028, quick summary, P4 and P13 |

## Additional questions

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-41 | L1 | How many pitfalls does the OOPS! pitfall catalogue list? | 41. | S035, lines 11, 135 |
| CQ-OC-42 | L1 | Which file extensions in an ontology URI does OOPS! pitfall P36 name? | .owl; .rdf; .ttl; .n3; .rdfxml. | S035, line 121 |
| CQ-OC-43 | L1 | Which OBO Foundry principles of the quick summary state SHOULD requirements and no MUST requirement? | P8; P9; P10; P13. | S028, lines 115, 116, 117, 120 |
| CQ-OC-44 | L1 | How many principles does the quick summary of the OBO Foundry principles list? | 16. | S028, lines 108, 123 |
| CQ-OC-45 | L1 | Which activities does the LOT methodology detail? | Ontology requirements specification; Ontology implementation; Ontology publication; Ontology maintenance. | S027, lines 14, 15, 16, 17 |
| CQ-OC-46 | L1 | Which sub-activities does the LOT ontology implementation activity include? | Conceptualization; Ontology reuse; Encoding; Evaluation. | S027, lines 61, 69, 78, 83 |
| CQ-OC-47 | L1 | Which metadata does the LOT encoding activity put into the ontology code? | creator; title; publisher; license; version. | S027, lines 81, 82 |
| CQ-OC-48 | L1 | Which levels of formality, other than semi-informal, does METHONTOLOGY take from Uschold and Grüninger for an ontology specification? | highly informal; semi-formal; rigorously formal. | S025, lines 269, 270 |
| CQ-OC-49 | L1 | Which properties must a METHONTOLOGY ontology specification document have? | concision; partial completeness; consistency. | S025, lines 271, 312, 316 |
| CQ-OC-50 | L1 | Which components must an ontology development environment provide at least, according to METHONTOLOGY? | lexical and syntactic analyzer; translators; editor; browser; searcher; evaluators; automatic maintainer. | S025, lines 414, 416, 417, 418, 425, 426, 428 |
| CQ-OC-51 | L1 | Which problem forms can a formal competency question take in the Grüninger and Fox methodology? | entailment; consistency. | S026, lines 199, 200 |
| CQ-OC-52 | L1 | Which assumptions does the Grüninger and Fox paper define to prove a restricted completeness theorem for minimum duration? | Action Occurrence Closure (AOC); Fluent Duration Closure (FDC); No Resource Interaction (NRI). | S026, lines 335, 337, 339 |
| CQ-OC-53 | L1 | Which slot value types does Ontology Development 101 list? | String; Number; Boolean; Enumerated; Instance. | S024, lines 435, 437, 440, 444, 453 |
| CQ-OC-54 | L1 | Above which number of direct subclasses does Ontology Development 101 say that additional intermediate categories may be necessary? | 12. | S024, line 660 |
| CQ-OC-55 | L1 | Which SKOS properties are direct sub-properties of skos:note? | http://www.w3.org/2004/02/skos/core#changeNote; http://www.w3.org/2004/02/skos/core#definition; http://www.w3.org/2004/02/skos/core#editorialNote; http://www.w3.org/2004/02/skos/core#example; http://www.w3.org/2004/02/skos/core#historyNote; http://www.w3.org/2004/02/skos/core#scopeNote. | S013, lines 193, 204, 215, 226, 237, 248 |
| CQ-OC-56 | L1 | Which SKOS classes does the SKOS RDF schema declare disjoint with skos:Collection? | http://www.w3.org/2004/02/skos/core#Concept; http://www.w3.org/2004/02/skos/core#ConceptScheme. | S013, lines 53, 61, 63 |
| CQ-OC-57 | L1 | Which SKOS properties does the SKOS RDF schema declare transitive? | http://www.w3.org/2004/02/skos/core#broaderTransitive; http://www.w3.org/2004/02/skos/core#narrowerTransitive; http://www.w3.org/2004/02/skos/core#exactMatch. | S013, lines 321, 337, 449, 438 |
| CQ-OC-58 | L1 | Which severity values does the SHACL vocabulary define? | http://www.w3.org/ns/shacl#Info; http://www.w3.org/ns/shacl#Violation; http://www.w3.org/ns/shacl#Warning. | S016, lines 201, 207, 213 |
| CQ-OC-59 | L1 | Which individuals does IAO type as obsolescence reason specification (IAO_0000225)? | http://purl.obolibrary.org/obo/IAO_0000103; http://purl.obolibrary.org/obo/IAO_0000226; http://purl.obolibrary.org/obo/IAO_0000227; http://purl.obolibrary.org/obo/IAO_0000228; http://purl.obolibrary.org/obo/IAO_0000229; http://purl.obolibrary.org/obo/OMO_0001000; http://purl.obolibrary.org/obo/OMO_0001002. | S031, lines 8054, 8149, 8163, 8177, 8191, 8281, 8297 |
| CQ-OC-60 | L2 | Which BFO 2020 classes are ancestors of role (BFO_0000023), direct or indirect? | http://purl.obolibrary.org/obo/BFO_0000017; http://purl.obolibrary.org/obo/BFO_0000020; http://purl.obolibrary.org/obo/BFO_0000002; http://purl.obolibrary.org/obo/BFO_0000001. | S029, lines 1176, 1120, 1163, 926 |
| CQ-OC-61 | L2 | Which BFO 2020 classes are ancestors of function (BFO_0000034), direct or indirect? | http://purl.obolibrary.org/obo/BFO_0000016; http://purl.obolibrary.org/obo/BFO_0000017; http://purl.obolibrary.org/obo/BFO_0000020; http://purl.obolibrary.org/obo/BFO_0000002; http://purl.obolibrary.org/obo/BFO_0000001. | S029, lines 1328, 1106, 1120, 1163, 926 |
| CQ-OC-62 | L2 | Which BFO 2020 classes are descendants of immaterial entity (BFO_0000141), direct or indirect? | http://purl.obolibrary.org/obo/BFO_0000006; http://purl.obolibrary.org/obo/BFO_0000029; http://purl.obolibrary.org/obo/BFO_0000140; http://purl.obolibrary.org/obo/BFO_0000009; http://purl.obolibrary.org/obo/BFO_0000018; http://purl.obolibrary.org/obo/BFO_0000026; http://purl.obolibrary.org/obo/BFO_0000028; http://purl.obolibrary.org/obo/BFO_0000142; http://purl.obolibrary.org/obo/BFO_0000146; http://purl.obolibrary.org/obo/BFO_0000147. | S029, lines 975, 1258, 1455, 1017, 1133, 1201, 1240, 1491, 1528, 1546 |
| CQ-OC-63 | L2 | Does BFO 2020 make role (BFO_0000023) disjoint with quality (BFO_0000019)? | Yes. | S029, lines 1176, 1121 |
| CQ-OC-64 | L2 | Is history (BFO_0000182) a subclass of occurrent (BFO_0000003) in BFO 2020? | Yes. | S029, lines 1582, 1068 |
| CQ-OC-65 | L2 | Which IAO and BFO classes are ancestors of journal article (IAO_0000013), direct or indirect? | http://purl.obolibrary.org/obo/IAO_0000088; http://purl.obolibrary.org/obo/IAO_0000311; http://purl.obolibrary.org/obo/IAO_0000310; http://purl.obolibrary.org/obo/IAO_0000030; http://purl.obolibrary.org/obo/BFO_0000031; http://purl.obolibrary.org/obo/BFO_0000002; http://purl.obolibrary.org/obo/BFO_0000001. | S031, lines 3970, 3971, 4483, 5236, 5211, 4167; S029, lines 1315, 926 |
| CQ-OC-66 | L2 | Which IAO object properties are sub-properties of is about (IAO_0000136), direct or indirect? | http://purl.obolibrary.org/obo/IAO_0000142; http://purl.obolibrary.org/obo/IAO_0000219; http://purl.obolibrary.org/obo/IAO_0000221; http://purl.obolibrary.org/obo/IAO_0000413; http://purl.obolibrary.org/obo/IAO_0000418. | S031, lines 1357, 1385, 1419, 1517, 1543 |
| CQ-OC-67 | L2 | Which IAO classes are descendants of subset ontology module (IAO_8000006), direct or indirect? | http://purl.obolibrary.org/obo/IAO_8000005; http://purl.obolibrary.org/obo/IAO_8000007; http://purl.obolibrary.org/obo/IAO_8000008; http://purl.obolibrary.org/obo/IAO_8000009; http://purl.obolibrary.org/obo/IAO_8000010; http://purl.obolibrary.org/obo/IAO_8000011; http://purl.obolibrary.org/obo/IAO_8000012; http://purl.obolibrary.org/obo/IAO_8000017; http://purl.obolibrary.org/obo/IAO_8000018; http://purl.obolibrary.org/obo/IAO_8000019; http://purl.obolibrary.org/obo/IAO_8000020. | S031, lines 7677, 7706, 7717, 7728, 7740, 7752, 7764, 7825, 7835, 7862, 7872 |
| CQ-OC-68 | L2 | Which curation status label does IAO give to the relation is about (IAO_0000136)? | pending final vetting. | S031, lines 1340, 8124, 8127 |
| CQ-OC-69 | L2 | Which SKOS properties are super-properties of skos:broadMatch, direct or indirect? | http://www.w3.org/2004/02/skos/core#mappingRelation; http://www.w3.org/2004/02/skos/core#broader; http://www.w3.org/2004/02/skos/core#broaderTransitive; http://www.w3.org/2004/02/skos/core#semanticRelation. | S013, lines 400, 402, 275, 319, 389 |
| CQ-OC-70 | L2 | Is skos:exactMatch a sub-property of skos:mappingRelation, direct or indirect? | Yes. | S013, lines 445, 462 |
| CQ-OC-71 | L2 | Which PROV-O starting-point object properties have the domain prov:Entity? | http://www.w3.org/ns/prov#wasAttributedTo; http://www.w3.org/ns/prov#wasDerivedFrom; http://www.w3.org/ns/prov#wasGeneratedBy. | S021, lines 836, 843, 867, 873, 917, 921 |
| CQ-OC-72 | L2 | Which PROV-O starting-point object properties have the range prov:Agent? | http://www.w3.org/ns/prov#actedOnBehalfOf; http://www.w3.org/ns/prov#wasAssociatedWith; http://www.w3.org/ns/prov#wasAttributedTo. | S021, lines 180, 182, 816, 819, 836, 841 |
| CQ-OC-73 | L2 | Which PROV-O property is the direct super-property of each of the seven starting-point object properties? | http://www.w3.org/ns/prov#wasInfluencedBy. | S021, lines 186, 800, 822, 845, 875, 924, 1017 |
| CQ-OC-74 | L2 | Which DCAT classes are subclasses of dcat:Resource, direct or indirect? | http://www.w3.org/ns/dcat#DataService; http://www.w3.org/ns/dcat#Dataset; http://www.w3.org/ns/dcat#Catalog; http://www.w3.org/ns/dcat#DatasetSeries. | S022, lines 281, 326, 199, 366 |
| CQ-OC-75 | L2 | An ontology uses transitive object properties and keys. Which of the profiles OWL 2 EL and OWL 2 QL supports both constructs? | OWL 2 EL. | S009, lines 125, 131, 241, 251, 252 |
| CQ-OC-76 | L2 | Which SHACL classes are subclasses of sh:Shape, direct or indirect? | http://www.w3.org/ns/shacl#NodeShape; http://www.w3.org/ns/shacl#PropertyShape; http://www.w3.org/ns/shacl#Parameter. | S016, lines 35, 42, 391 |
| CQ-OC-77 | L2 | Which METHONTOLOGY documents result from the activities that run during the whole life of the ontology? | knowledge acquisition document; evaluation document. | S025, lines 182, 492, 429 |
| CQ-OC-78 | L2 | Which OOPS! pitfalls cite reference [2], the Ontology Development 101 guide of Noy and McGuinness? | P02; P03; P06; P10; P18; P22. | S035, lines 18, 22, 31, 43, 67, 79, 143 |
| CQ-OC-79 | L2 | Which OOPS! pitfalls cite reference [7], Rector et al., and carry the importance Critical? | P14; P15; P16; P19. | S035, lines 54, 55, 57, 58, 60, 61, 69, 70, 158 |
| CQ-OC-80 | L2 | Which OOPS! pitfall covers requirements of the document that the LOT requirements specification produces, and which importance does OOPS! give it? | P09; Minor. | S027, line 34; S035, lines 39, 40 |

## Derived facts

The OWL 2 RL reasoner of the build (`kb/build.py` step `reason`) derives these answers. A query reads the facts with `origin` `derived`. A fact that a source states directly keeps `origin` `asserted`.

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-81 | L2 | Which super-properties of skos:broadMatch does the OWL 2 RL reasoner derive that SKOS does not state directly? | http://www.w3.org/2004/02/skos/core#broaderTransitive; http://www.w3.org/2004/02/skos/core#semanticRelation. SKOS states skos:broader and skos:mappingRelation directly. Rule scm-spo derives the other two. | S013, lines 400, 402, 275, 319, 389; S009, section 4.3, table 9, rule scm-spo |
| CQ-OC-82 | L2 | Which BFO classes does the OWL 2 RL reasoner derive as a domain of is about (IAO_0000136)? | http://purl.obolibrary.org/obo/BFO_0000031; http://purl.obolibrary.org/obo/BFO_0000002; http://purl.obolibrary.org/obo/BFO_0000001. IAO states the domain information content entity (IAO_0000030). Rule scm-dom1 derives each superclass of that domain as a domain. | S031, lines 1337, 4167; S029, lines 1315, 926; S009, section 4.3, table 9, rule scm-dom1 |

## Questions from the passages of the knowledge base

Agents of workflow plan-continue wrote these questions from the spans of the DoclingDocument files of the knowledge base. Each expected answer comes from the span text.

| ID | Level | Question | Expected answer | Source |
|---|---|---|---|---|
| CQ-OC-83 | L1 | Which node expression types does the SHACL Advanced Features document define? | Focus Node Expression; Constant Term Expression; Function Expression; Path Expression; Filter Shape Expression; Intersection Expression; Union Expression. | OC-S017, span #/texts/792 |
| CQ-OC-84 | L1 | Which rule types does the SHACL Advanced Features document define? | Triple rules; SPARQL rules. | OC-S017, span #/texts/1228 |
| CQ-OC-85 | L1 | Which execution order does a SHACL rule or shape have when sh:order is unspecified, according to the SHACL Advanced Features document? | 0. | OC-S017, span #/texts/1393 |
| CQ-OC-86 | L1 | For which properties must each triple rule of the SHACL Advanced Features document have exactly one value? | sh:subject; sh:predicate; sh:object. | OC-S017, span #/texts/1586 |
| CQ-OC-87 | L1 | Into which categories does the PROV-O ontology description group its terms? | Starting Point Terms; Expanded Terms; Qualified Terms. | OC-S021, span #/texts/377 |
| CQ-OC-88 | L1 | Which PROV-O expanded classes are subclasses of prov:Agent? | http://www.w3.org/ns/prov#Person; http://www.w3.org/ns/prov#SoftwareAgent; http://www.w3.org/ns/prov#Organization. | OC-S021, span #/texts/1450; OC-S021, span #/texts/1467; OC-S021, span #/texts/1484 |
| CQ-OC-89 | L1 | How many terms does the Dublin Core Metadata Element Set contain, according to the DCMI Metadata Terms specification? | 15. | OC-S023, span #/texts/252 |
| CQ-OC-90 | L1 | Which terms does the DCMI Type Vocabulary contain? | Collection; Dataset; Event; Image; InteractiveResource; MovingImage; PhysicalObject; Service; Software; Sound; StillImage; Text. | OC-S023, span #/texts/234 |
| CQ-OC-91 | L1 | Which OWL reasoners does Owlready2 include? | HermiT; Pellet. | OC-S037, span #/texts/34 |
| CQ-OC-92 | L1 | How many profiles of OWL 2 does the OWL 2 Profiles document describe? | 3. | OC-S009, span #/texts/173 |
| CQ-OC-93 | L1 | Which kinds of RDF term can be the subject of an RDF triple, according to RDF 1.1 Concepts and Abstract Syntax? | IRI; blank node. | OC-S001, span #/texts/558 |
| CQ-OC-94 | L1 | Which kinds of RDF term can be the object of an RDF triple, according to RDF 1.1 Concepts and Abstract Syntax? | IRI; literal; blank node. | OC-S001, span #/texts/558 |
| CQ-OC-95 | L1 | How many default graphs does an RDF dataset comprise, according to RDF 1.1 Concepts and Abstract Syntax? | 1. | OC-S001, span #/texts/893 |
| CQ-OC-96 | L1 | How many items does the parser state of Turtle contain, according to RDF 1.1 Turtle? | 5. | OC-S004, span #/texts/1505 |
| CQ-OC-97 | L1 | Which media type does RDF 1.1 Turtle give to Turtle content? | text/turtle. | OC-S004, span #/texts/674 |
| CQ-OC-98 | L1 | Which concrete syntax must all OWL 2 tools support, according to the OWL 2 Document Overview? | RDF/XML. | OC-S006-owl2-overview, span #/texts/69 |
| CQ-OC-99 | L1 | Which profiles does the OWL 2 Document Overview name as sub-languages of OWL 2? | OWL 2 EL; OWL 2 QL; OWL 2 RL. | OC-S006-owl2-overview, span #/texts/82 |
| CQ-OC-100 | L1 | How many core specification documents define the OWL 2 ontology language normatively, according to the OWL 2 Document Overview? | 5. | OC-S006-owl2-overview, span #/texts/102 |
| CQ-OC-101 | L1 | Which kinds of entities does the OWL 2 Structural Specification name? | classes; datatypes; object properties; data properties; annotation properties; named individuals. | OC-S008-owl2-syntax, span #/texts/410 |
| CQ-OC-102 | L1 | Which inference problems does the OWL 2 Direct Semantics list? | Ontology Consistency; Ontology Entailment; Ontology Equivalence; Ontology Equisatisfiability; Class Expression Satisfiability; Class Expression Subsumption; Instance Checking; Boolean Conjunctive Query Answering. | OC-S010-owl2-direct-semantics, span #/texts/198 |
| CQ-OC-103 | L1 | Which concrete syntax must all OWL 2 tools support, according to the OWL 2 Document Overview? | RDF/XML. | OC-S006, span #/texts/132 |
| CQ-OC-104 | L1 | How many core specification documents normatively define the OWL 2 ontology language, according to the documentation roadmap of the OWL 2 Document Overview? | 5. | OC-S006, span #/texts/234 |
| CQ-OC-105 | L1 | Which two semantics give meaning to OWL 2 ontologies, according to the OWL 2 Document Overview? | Direct Semantics; RDF-Based Semantics. | OC-S006, span #/texts/158 |
| CQ-OC-106 | L1 | Which two parts make up a SWRL rule axiom? | antecedent; consequent. | OC-S020, span #/texts/155 |
| CQ-OC-107 | L1 | Which forms can an atom of a SWRL rule have? | C(x); P(x,y); sameAs(x,y); differentFrom(x,y); builtIn(r,x,...). | OC-S020, span #/texts/155 |
| CQ-OC-108 | L1 | Does SWRL treat an empty consequent of a rule as trivially not holding (false)? | yes. | OC-S020, span #/texts/155 |
| CQ-OC-109 | L1 | Which items does the table of each SPARQL 1.1 entailment regime describe? | Name; IRI; Legal Graphs; Legal Queries; Illegal Handling; Entailment; Inconsistency; Query Answers. | OC-S019, span #/texts/552 |
| CQ-OC-110 | L1 | Which compliance levels can the Jena RDFSRuleReasoner work at? | Full; Default; Simple. | OC-S039, span #/texts/481 |
| CQ-OC-111 | L1 | Which values does the Jena GenericRuleReasoner parameter PROPruleMode accept? | forward; forwardRETE; backward; hybrid. | OC-S039, span #/texts/1036 |
| CQ-OC-112 | L1 | Into which two parts does ROBOT divide its code? | robot-core; robot-command. | OC-S033, span #/texts/173 |
| CQ-OC-113 | L1 | Which groups of relations does BFO 2.0 distinguish? | Instance-level relations; Type-level relations; Instance-type relations. | OC-S030, span #/texts/75; OC-S030, span #/texts/77; OC-S030, span #/texts/80; OC-S030, span #/texts/83 |
| CQ-OC-114 | L1 | How many asserted is_a parents can each node of an asserted taxonomy of universals have at most, under the BFO 2.0 monohierarchy principle? | 1. | OC-S030, span #/texts/133 |
| CQ-OC-115 | L1 | Which kinds of regions does BFO 2.0 classify as occurrents? | temporal regions; spatiotemporal regions. | OC-S030, span #/texts/203 |
| CQ-OC-116 | L1 | Which Docker images provide the Ontology Development Kit (ODK)? | obolibrary/odklite; obolibrary/odkfull. | OC-S034, span #/texts/88 |
| CQ-OC-117 | L1 | For which formats does the OWL API include read and write support? | RDF/XML; OWL/XML; Functional syntax; Manchester syntax; Turtle; OBO. | OC-S036, span #/texts/2 |
| CQ-OC-118 | L1 | For which formats does the OWL API include write support only? | KRSS; DL syntax; LaTeX. | OC-S036, span #/texts/2 |
| CQ-OC-119 | L1 | Which SKOS class and which SKOS property define an ordered collection of concepts, according to the SKOS Primer? | skos:OrderedCollection; skos:memberList. | OC-S014, span #/texts/855 |
| CQ-OC-120 | L1 | Which terms make up the RDF collection vocabulary in RDF 1.1 Semantics? | rdf:List; rdf:first; rdf:rest; rdf:nil. | OC-S003, span #/texts/1313 |
| CQ-OC-121 | L1 | Which classes of containers does the RDF container vocabulary describe in RDF 1.1 Semantics? | rdf:Seq; rdf:Bag; rdf:Alt. | OC-S003, span #/texts/1273 |
| CQ-OC-122 | L1 | Which kinds of informal competency questions does the Grüninger and Fox paper give for the activity ontology? | Temporal projection; Planning and scheduling; Execution monitoring and external events; Time-based competition. | OC-S026, span #/texts/24 |

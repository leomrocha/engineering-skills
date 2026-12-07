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

-- Competency questions CQ-OC-01 to CQ-OC-40 of tests/ontology_creation_competency_questions.md as SQL.
-- Run: python3 kb/ontology.py --db kb/ontology-creation/ontology-creation.sqlite3 cq kb/ontology-creation/competency.sql
-- Each block returns stable IDs. The '-- expect' line holds the accepted rows.

-- CQ: CQ-OC-01
-- question: Which activities make up the ontology development process in METHONTOLOGY?
-- expect: [["oc:Conceptualization"], ["oc:Documentation"], ["oc:Evaluation"], ["oc:Implementation"], ["oc:Integration"], ["oc:KnowledgeAcquisition"], ["oc:Maintenance"], ["oc:Planning"], ["oc:Specification"]]
SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity'
UNION SELECT subject FROM fact WHERE predicate='oc:precedes' AND object IN (SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity')
  AND subject NOT IN (SELECT object FROM fact WHERE predicate='oc:precedes')
UNION SELECT object FROM fact WHERE predicate='oc:precedes' AND subject IN (SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity')
  AND object NOT IN (SELECT subject FROM fact WHERE predicate='oc:precedes')
ORDER BY 1

-- CQ: CQ-OC-02
-- question: Which life-cycle model does METHONTOLOGY recommend, and for which reason?
-- expect: [["oc:EvolvingPrototypeLifeCycle", "Section 3, Ontology Life Cycle"], ["oc:IncrementalLifeCycle", null], ["oc:WaterfallLifeCycle", null]]
-- terms: ["METHONTOLOGY", "life-cycle model"]
SELECT f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.object
WHERE f.subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND f.predicate='oc:recommendsLifeCycle'
UNION ALL SELECT f.object, NULL FROM fact f WHERE f.subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND f.predicate='oc:rejectsLifeCycle'
ORDER BY 1

-- CQ: CQ-OC-03
-- question: Which activities run during the complete life cycle, in parallel with the development states?
-- expect: [["oc:Documentation"], ["oc:Evaluation"], ["oc:KnowledgeAcquisition"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:SupportActivity' ORDER BY 1

-- CQ: CQ-OC-04
-- question: Which information must an ontology specification document contain?
-- expect: [["oc:LevelOfFormality"], ["oc:OntologyPurpose"], ["oc:OntologyScope"]]
-- terms: ["ontology specification document"]
SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='ontology specification document') AND predicate='oc:statesItem' AND origin='asserted'
ORDER BY 1

-- CQ: CQ-OC-05
-- question: Which intermediate representations does conceptualization produce?
-- expect: [["oc:AttributeClassificationTree"], ["oc:ConceptClassificationTree"], ["oc:DataDictionary"], ["oc:GlossaryOfTerms"], ["oc:TableOfClassAttributes"], ["oc:TableOfConditions"], ["oc:TableOfConstants"], ["oc:TableOfFormulas"], ["oc:TableOfInstanceAttributes"], ["oc:TableOfInstances"], ["oc:TableOfRules"], ["oc:VerbDiagram"], ["oc:VerbsDictionary"]]
SELECT object FROM fact WHERE subject='oc:ConceptualModel' AND predicate='oc:hasPart' ORDER BY 1

-- CQ: CQ-OC-06
-- question: What is the difference between verification and validation of an ontology?
-- expect: [["oc:Validation", "oc:Evaluation", "Section 4.6, Evaluation"], ["oc:Verification", "oc:Evaluation", "Section 4.6, Evaluation"]]
-- terms: ["verification", "validation"]
SELECT f.subject, f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:partOf' AND f.subject IN (SELECT entity_id FROM entity_label WHERE label='verification' AND form_type='canonical' UNION SELECT entity_id FROM entity_label WHERE label='validation' AND form_type='canonical') ORDER BY 1

-- CQ: CQ-OC-07
-- question: Which ordered steps does Ontology Development 101 give?
-- expect: [["oc:Step101-1", "1"], ["oc:Step101-2", "2"], ["oc:Step101-3", "3"], ["oc:Step101-4", "4"], ["oc:Step101-5", "5"], ["oc:Step101-6", "6"], ["oc:Step101-7", "7"]]
SELECT s.subject, n.object FROM fact s JOIN fact n ON n.subject=s.subject AND n.predicate='oc:stepNumber'
WHERE s.predicate='oc:stepOf' AND s.object='oc:Ontology101Method' ORDER BY CAST(n.object AS INTEGER)

-- CQ: CQ-OC-08
-- question: Which activity of METHONTOLOGY corresponds to step 2 of Ontology Development 101, and what does it produce?
-- expect: [["oc:Integration", "oc:IntegrationDocument"]]
SELECT f.object, p.object FROM fact f JOIN fact p ON p.subject=f.object AND p.predicate='oc:produces'
WHERE f.subject='oc:Step101-2' AND f.predicate='oc:correspondsTo' ORDER BY 1, 2

-- CQ: CQ-OC-09
-- question: Which requirement artefact does the LOT methodology produce, and who validates it?
-- expect: [["oc:OntologyRequirementsSpecificationDocument", "oc:DomainExpert"], ["oc:OntologyRequirementsSpecificationDocument", "oc:OntologyUser"]]
SELECT f.object, v.object FROM fact f JOIN fact v ON v.subject=f.object AND v.predicate='oc:validatedBy'
WHERE f.subject='oc:LotRequirementsSpecification' AND f.predicate='oc:produces' ORDER BY 1, 2

-- CQ: CQ-OC-10
-- question: How does the LOT methodology organise ontology implementation?
-- expect: [["oc:IterativeSprints", "Activities detailed view, Ontology implementation"], ["oc:OntologyVersion", null]]
SELECT f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.object
WHERE f.subject='oc:LotMethodology' AND f.predicate='oc:recommendsLifeCycle'
UNION ALL SELECT object, NULL FROM fact WHERE subject='oc:LotImplementation' AND predicate='oc:produces'
ORDER BY 1

-- CQ: CQ-OC-11
-- question: What is a competency question?
-- expect: [["oc:CompetencyQuestion", "Section 3, Informal Competency Questions"], ["oc:OntologyRequirement", null]]
-- terms: ["competency question"]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id=(SELECT entity_id FROM entity_label WHERE label='competency question' AND form_type='canonical')
UNION ALL SELECT object, NULL FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='competency question' AND form_type='canonical') AND predicate='rdfs:subClassOf' AND origin='asserted'
ORDER BY 1

-- CQ: CQ-OC-12
-- question: In which order do the stages of the Grüninger and Fox procedure run?
-- expect: [["oc:StepGF-1", "oc:MotivatingScenario"], ["oc:StepGF-2", "oc:InformalCompetencyQuestion"], ["oc:StepGF-3", "oc:Terminology"], ["oc:StepGF-4", "oc:FormalCompetencyQuestion"], ["oc:StepGF-5", "oc:OntologyAxiom"], ["oc:StepGF-6", "oc:CompletenessTheorem"]]
SELECT f.subject, f.object FROM fact f WHERE f.predicate='oc:produces' AND f.subject IN
  (SELECT subject FROM fact WHERE predicate='oc:stepOf' AND object='oc:GruningerFoxMethod')
ORDER BY (SELECT count(*) FROM fact p WHERE p.predicate='oc:precedes' AND p.object=f.subject), 1

-- CQ: CQ-OC-13
-- question: What must a proposal for a new or extended ontology describe?
-- expect: [["oc:GF-ScenarioRequired", "oc:constrains", "oc:MotivatingScenario"], ["oc:GF-ScenarioRequired", "source", "Section 2, Motivating Scenarios"]]
-- terms: ["proposal", "oc:constrains"]
SELECT f.subject, f.predicate, f.object FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE d.definition LIKE '%proposal%' AND d.definition LIKE '%intended solution%' AND f.predicate='oc:constrains' AND f.origin='asserted'
UNION ALL SELECT d.entity_id, 'source', d.source_locator FROM entity_definition d
WHERE d.definition LIKE '%proposal%' AND d.definition LIKE '%intended solution%' AND d.entity_id IN (SELECT subject FROM fact WHERE predicate='oc:constrains')
ORDER BY 1, 2, 3

-- CQ: CQ-OC-14
-- question: How must a set of competency questions be structured?
-- expect: [["oc:GF-Stratify", "Section 3, Informal Competency Questions"]]
-- terms: ["competency question"]
SELECT d.entity_id, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:constrains' AND f.object=(SELECT entity_id FROM entity_label WHERE label='competency question' AND form_type='canonical') AND f.origin='asserted'
ORDER BY 1

-- CQ: CQ-OC-15
-- question: Which questions fix the domain and scope of an ontology?
-- expect: [["oc:Step101-1", "oc:CompetencyQuestion"], ["oc:Step101-1", "oc:Specification"]]
SELECT f.subject, f.object FROM fact f JOIN fact n ON n.subject=f.subject AND n.predicate='oc:stepNumber' AND n.object='1'
WHERE f.predicate IN ('oc:produces','oc:correspondsTo')
  AND f.subject IN (SELECT subject FROM fact WHERE predicate='oc:stepOf' AND object=(SELECT entity_id FROM entity_label WHERE label='Ontology Development 101 process' AND form_type='canonical'))
ORDER BY 1, 2

-- CQ: CQ-OC-16
-- question: Which competency questions decide where classes end and individuals begin?
-- expect: [["oc:Granularity", "Section 4.6, An instance or a class?"], ["oc:MR101-IndividualsMostSpecific", "Section 4.6, An instance or a class?"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('granularity','individuals are the most specific concepts') ORDER BY 1

-- CQ: CQ-OC-17
-- question: Which approaches exist to build a class hierarchy?
-- expect: [["oc:BottomUpApproach"], ["oc:MiddleOutApproach"], ["oc:MiddleOutIdentification"], ["oc:TopDownApproach"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:HierarchyApproach' ORDER BY 1

-- CQ: CQ-OC-18
-- question: Which test decides that class B is a subclass of class A?
-- expect: [["oc:MR101-IsATest", "Section 4.1, Ensuring that the class hierarchy is correct"], ["oc:SubclassAxiom", "9.1.1 Subclass Axioms"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('is-a test for subclasses','subclass axiom') ORDER BY 1

-- CQ: CQ-OC-19
-- question: When must a concept be a class instead of an individual?
-- expect: [["oc:MR101-NaturalHierarchyClasses", "Section 4.6, An instance or a class?"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label LIKE 'natural hierarch%' AND l.form_type='canonical'

-- CQ: CQ-OC-20
-- question: What does a disjointness declaration let a tool detect?
-- expect: [["oc:rule-disjoint-superclasses"], ["oc:rule-subclass-of-two-disjoint-pitfall"]]
-- terms: ["disjointness", "owl:disjointWith"]
SELECT DISTINCT rule_id FROM inference_rule WHERE kind='kb' AND body_sql LIKE '%owl:disjointWith%'
  AND (valid_until IS NULL OR valid_until > '2026-12-07')
ORDER BY 1

-- CQ: CQ-OC-21
-- question: Which kinds of properties can become slots of a class, and at which class must a slot be attached?
-- expect: [["oc:MR101-SlotGeneralClass", "Section 3, Step 5, Define the properties of classes: slots"], ["oc:Slot", "Section 2, What is in an ontology?"]]
-- terms: ["slot"]
SELECT d.entity_id, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:constrains' AND f.object=(SELECT entity_id FROM entity_label WHERE label='slot' AND form_type='canonical') AND f.origin='asserted'
UNION SELECT entity_id, source_locator FROM entity_definition WHERE entity_id=(SELECT entity_id FROM entity_label WHERE label='slot' AND form_type='canonical')
ORDER BY 1

-- CQ: CQ-OC-22
-- question: What do rdfs:domain and rdfs:range state?
-- expect: [["oc:rdfs-domain", "3.2 rdfs:domain"], ["oc:rdfs-range", "3.1 rdfs:range"]]
-- terms: ["rdfs:domain", "rdfs:range"]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('rdfs:domain','rdfs:range') ORDER BY 1

-- CQ: CQ-OC-23
-- question: Which OBO principle requires textual definitions, and for which terms?
-- expect: [["oc:OboP6"]]
SELECT subject FROM fact WHERE predicate='oc:principleNumber' AND object='6'
  AND subject IN (SELECT subject FROM fact WHERE predicate='oc:memberOf' AND object='oc:OboFoundryPrinciples')

-- CQ: CQ-OC-24
-- question: What must an ontology do when a changed definition would change the things a term denotes?
-- expect: [["oc:OboP19", "19"], ["oc:OboP19", "oc:MR101-ConceptNotWord"]]
SELECT subject, object FROM fact WHERE predicate='oc:principleNumber' AND object='19'
  AND subject IN (SELECT subject FROM fact WHERE predicate='oc:memberOf' AND object=(SELECT entity_id FROM entity_label WHERE label='OBO Foundry principles' AND form_type='canonical'))
UNION ALL SELECT f.subject, f.object FROM fact f JOIN fact n ON n.subject=f.subject AND n.predicate='oc:principleNumber' AND n.object='19'
WHERE f.predicate='oc:correspondsTo'
ORDER BY 1, 2

-- CQ: CQ-OC-25
-- question: Which upper-level split does BFO 2020 make, and where does an information content entity of IAO sit in it?
-- expect: [["superclass", "obo:BFO_0000001"], ["superclass", "obo:BFO_0000002"], ["superclass", "obo:BFO_0000031"], ["top-split", "obo:BFO_0000002"], ["top-split", "obo:BFO_0000003"]]
SELECT 'superclass', object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='information content entity' AND form_type='canonical') AND predicate='rdfs:subClassOf'
  AND object IN (SELECT entity_id FROM entity_label WHERE domain_id='bfo')
UNION SELECT 'top-split', subject FROM fact WHERE predicate='rdfs:subClassOf' AND origin='asserted'
  AND object=(SELECT entity_id FROM entity_label WHERE label='entity' AND form_type='canonical' AND domain_id='bfo')
ORDER BY 1, 2

-- CQ: CQ-OC-26
-- question: How does IAO link a document to the thing that the document describes?
-- expect: [["rdf:type", "owl:ObjectProperty"], ["rdfs:domain", "obo:IAO_0000030"]]
-- terms: ["is about", "rdf:type", "rdfs:domain"]
SELECT predicate, object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='is about' AND form_type='canonical') AND origin='asserted'
  AND (predicate LIKE '%:type' OR predicate LIKE '%:domain')
ORDER BY 1, 2

-- CQ: CQ-OC-27
-- question: Which layers does OntoLex-Lemon separate between a written word and an ontology entity?
-- expect: [["oc:ontolex-Form"], ["oc:ontolex-LexicalConcept"], ["oc:ontolex-LexicalEntry"], ["oc:ontolex-LexicalSense"], ["oc:ontolex-reference"]]
SELECT DISTINCT entity_id FROM entity_label
WHERE label IN ('ontolex:LexicalEntry','ontolex:Form','ontolex:LexicalSense','ontolex:reference','ontolex:LexicalConcept')
ORDER BY 1

-- CQ: CQ-OC-28
-- question: What is a lexical sense, and what can it carry?
-- expect: [["oc:ontolex-LexicalSense", "3.4 Lexical Sense & Reference"]]
-- terms: ["lexical sense"]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label='lexical sense'

-- CQ: CQ-OC-29
-- question: How many preferred labels can a SKOS resource have?
-- expect: [["oc:skos-altLabel", "5.3. Class & Property Definitions"], ["oc:skos-hiddenLabel", "5.3. Class & Property Definitions"], ["oc:skos-prefLabel", "5.3. Class & Property Definitions"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('skos:prefLabel','skos:altLabel','skos:hiddenLabel') ORDER BY 1

-- CQ: CQ-OC-30
-- question: Which modelling pitfall arises when one element stands for several meanings, and how severe is it?
-- expect: [["oc:P01", "oc:Critical"]]
-- terms: ["several meanings", "pitfall"]
SELECT f.subject, f.object FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:hasImportance' AND d.definition LIKE '%several meanings%'

-- CQ: CQ-OC-31
-- question: Which records must a term with two meanings in two domains have in the KB, to avoid pitfall P01?
-- expect: [["oc:Ontology", "gruninger-fox"], ["oc:Ontology", "oe-methodology"], ["oc:owl-Ontology", "owl"]]
SELECT m.entity_id, m.domain_id FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form='ontology' AND f.language='en' ORDER BY 1, 2

-- CQ: CQ-OC-32
-- question: Which pitfalls concern missing human-readable information or missing links?
-- expect: [["oc:P04", "oc:Minor"], ["oc:P08", "oc:Minor"], ["oc:P11", "oc:Important"]]
-- terms: ["missing", "link", "pitfall"]
-- The patterns paraphrase the question: missing links, missing human-readable information (labels, definitions), missing property links (domain, range).
SELECT f.subject, f.object FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:hasImportance'
  AND (d.definition LIKE '%no link%' OR d.definition LIKE '%no label or definition%' OR d.definition LIKE '%no domain or no range%')
ORDER BY 1

-- CQ: CQ-OC-33
-- question: Is skos:broader transitive?
-- expect: [["broader-is-transitive", 0], ["oc:hasCharacteristic", "oc:owl-TransitiveProperty"], ["oc:specializes", "oc:skos-broaderTransitive"], ["oc:specializes", "oc:skos-semanticRelation"]]
SELECT f.predicate, f.object FROM fact f WHERE f.subject IN ((SELECT entity_id FROM entity_label WHERE label='broader' AND form_type='canonical'), (SELECT entity_id FROM entity_label WHERE label='broader transitive' AND form_type='canonical'))
  AND f.predicate IN ((SELECT entity_id FROM entity_label WHERE label='specializes' AND form_type='canonical'), (SELECT entity_id FROM entity_label WHERE label='has characteristic' AND domain_id='oe-representation')) AND f.origin='asserted'
UNION ALL SELECT 'broader-is-transitive', count(*) FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='broader' AND form_type='canonical') AND predicate=(SELECT entity_id FROM entity_label WHERE label='has characteristic' AND domain_id='oe-representation')
  AND object=(SELECT entity_id FROM entity_label WHERE label='transitive property' AND form_type='canonical')
ORDER BY 1, 2

-- CQ: CQ-OC-34
-- question: What is a cycle in a class hierarchy, and how severe is it?
-- expect: [["oc:P06", "oc:avoidedBy", "oc:MR101-NoCycle"], ["oc:P06", "oc:hasImportance", "oc:Critical"], ["oc:rule-class-cycle", "rule", null]]
-- terms: ["class hierarchy", "cycle", "pitfall", "oc:avoidedBy", "oc:hasImportance"]
-- The pattern paraphrases a cycle: a class that is a subclass of its own subclass.
SELECT f.subject, f.predicate, f.object FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE d.definition LIKE '%subclass of its own subclass%' AND f.predicate IN ('oc:avoidedBy','oc:hasImportance') AND f.origin='asserted'
UNION ALL SELECT DISTINCT r.rule_id, 'rule', NULL FROM inference_rule r JOIN meaning m ON m.passage_id=r.passage_id JOIN entity_definition d ON d.meaning_id=m.meaning_id
WHERE d.definition LIKE '%subclass of its own subclass%' AND r.kind='kb'
ORDER BY 1, 2

-- CQ: CQ-OC-35
-- question: Which OWL 2 profile is made for rule-based reasoning, and in which form does the standard give its rules?
-- expect: [["oc:Owl2Rl", "4 OWL 2 RL"], ["oc:Owl2RlRules", "4.3 Reasoning in OWL 2 RL and RDF Graphs using Rules"]]
-- terms: ["OWL 2 profile", "rule-based", "rules"]
-- The second part takes the rule set named after the selected profile.
SELECT d.entity_id, d.source_locator FROM fact p JOIN entity_definition d ON d.entity_id=p.subject
WHERE p.predicate='oc:profileOf' AND d.definition LIKE '%rule-based%'
UNION SELECT d2.entity_id, d2.source_locator FROM fact p JOIN entity_definition d ON d.entity_id=p.subject
  JOIN entity_label l ON l.entity_id=p.subject AND l.form_type='canonical'
  JOIN entity_label l2 ON l2.label=l.label || '/RDF rules' JOIN entity_definition d2 ON d2.entity_id=l2.entity_id
WHERE p.predicate='oc:profileOf' AND d.definition LIKE '%rule-based%'
ORDER BY 1

-- CQ: CQ-OC-36
-- question: Which OWL 2 profile fits ontologies with very large numbers of classes, and which reasoning tasks stay polynomial in it?
-- expect: [["oc:Owl2El", "2 OWL 2 EL"]]
-- terms: ["OWL 2 profile", "very many classes", "polynomial"]
SELECT d.entity_id, d.source_locator FROM fact p JOIN entity_definition d ON d.entity_id=p.subject
WHERE p.predicate='oc:profileOf' AND d.definition LIKE '%very many classes%' AND d.definition LIKE '%polynomial%'

-- CQ: CQ-OC-37
-- question: Which OWL 2 profile lets a relational database answer queries through an ontology?
-- expect: [["oc:Owl2Ql", "3 OWL 2 QL"]]
-- terms: ["OWL 2 profile", "relational database", "query"]
SELECT d.entity_id, d.source_locator FROM fact p JOIN entity_definition d ON d.entity_id=p.subject
WHERE p.predicate='oc:profileOf' AND d.definition LIKE '%relational database%'

-- CQ: CQ-OC-38
-- question: Which assumption does OWL use for a missing fact, and which standard checks a closed set of properties?
-- expect: [["oc:ClosedWorldAssumption", "2 What is OWL 2?"], ["oc:OpenWorldAssumption", "2 What is OWL 2?"], ["oc:sh-ValidationReport", "3.6 Validation Report"], ["oc:sh-closed", "4.8.1 sh:closed, sh:ignoredProperties"], ["oc:sh-closed", "sh:ignoredProperties"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('open-world assumption','closed-world assumption','sh:closed','sh:ValidationReport')
UNION SELECT m.entity_id, f.written_form FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form LIKE 'sh:ignored%'
ORDER BY 1, 2

-- CQ: CQ-OC-39
-- question: Which SPARQL query form creates new triples and can serve as a rule?
-- expect: [["oc:SparqlConstruct", "16.2 CONSTRUCT"]]
-- terms: ["SPARQL", "query form", "triples", "rule"]
SELECT DISTINCT d.entity_id, d.source_locator FROM fact k JOIN entity_definition d ON d.entity_id=k.subject
WHERE k.predicate='oc:kindOf' AND k.object=(SELECT entity_id FROM entity_label WHERE label='query form' AND form_type='canonical') AND d.definition LIKE '%act as a rule%'

-- CQ: CQ-OC-40
-- question: Which records describe the provenance and the versions of a KB record and its source file?
-- expect: [["oc:OboP13"], ["oc:OboP4"], ["oc:dcat-Dataset"], ["oc:dcat-Distribution"], ["oc:dcat-downloadURL"], ["oc:dcat-hasVersion"], ["oc:dcat-previousVersion"], ["oc:dcat-version"], ["oc:prov-Activity"], ["oc:prov-Agent"], ["oc:prov-Entity"], ["oc:prov-wasAttributedTo"], ["oc:prov-wasDerivedFrom"], ["oc:prov-wasGeneratedBy"], ["oc:spdx-checksum"]]
SELECT DISTINCT entity_id FROM entity_label WHERE label IN
  ('prov:Entity','prov:Activity','prov:Agent','prov:wasGeneratedBy','prov:wasAttributedTo','prov:wasDerivedFrom',
   'dcat:Dataset','dcat:Distribution','dcat:downloadURL','spdx:checksum','dcat:version','dcat:previousVersion',
   'dcat:hasVersion')
  OR (label IN ('P4','P13') AND domain_id='obo')
ORDER BY 1

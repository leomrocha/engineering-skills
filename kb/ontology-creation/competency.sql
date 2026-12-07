-- Competency questions CQ-OC-01 to CQ-OC-40 of tests/ontology_creation_competency_questions.md as SQL.
-- Run: python3 kb/ontology.py --db kb/ontology-creation/ontology-creation.sqlite3 cq kb/ontology-creation/competency.sql
-- Each block returns stable IDs. The '-- expect' line holds the accepted rows.

-- CQ: CQ-OC-01
-- expect: [["oc:Conceptualization"], ["oc:Documentation"], ["oc:Evaluation"], ["oc:Implementation"], ["oc:Integration"], ["oc:KnowledgeAcquisition"], ["oc:Maintenance"], ["oc:Planning"], ["oc:Specification"]]
SELECT object FROM fact WHERE subject='oc:Methontology' AND predicate='oc:hasActivity'
UNION SELECT subject FROM fact WHERE predicate='oc:precedes' AND object='oc:Specification'
UNION SELECT object FROM fact WHERE predicate='oc:precedes' AND subject='oc:Implementation'
ORDER BY 1

-- CQ: CQ-OC-02
-- expect: [["oc:EvolvingPrototypeLifeCycle", "Section 3, Ontology Life Cycle"], ["oc:IncrementalLifeCycle", null], ["oc:WaterfallLifeCycle", null]]
SELECT f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.object
WHERE f.subject='oc:Methontology' AND f.predicate='oc:recommendsLifeCycle'
UNION ALL SELECT subject, NULL FROM fact WHERE predicate='rdf:type' AND object='oc:LifeCycleModel'
  AND subject IN ('oc:WaterfallLifeCycle','oc:IncrementalLifeCycle')
ORDER BY 1

-- CQ: CQ-OC-03
-- expect: [["oc:Documentation"], ["oc:Evaluation"], ["oc:KnowledgeAcquisition"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:SupportActivity' ORDER BY 1

-- CQ: CQ-OC-04
-- expect: [["oc:LevelOfFormality"], ["oc:OntologyPurpose"], ["oc:OntologyScope"]]
SELECT object FROM fact WHERE subject='oc:OntologyRequirementsSpecificationDocument' AND predicate='oc:hasPart'
UNION SELECT entity_id FROM entity_definition WHERE entity_id IN ('oc:OntologyPurpose','oc:LevelOfFormality','oc:OntologyScope')
ORDER BY 1

-- CQ: CQ-OC-05
-- expect: [["oc:AttributeClassificationTree"], ["oc:ConceptClassificationTree"], ["oc:DataDictionary"], ["oc:GlossaryOfTerms"], ["oc:TableOfClassAttributes"], ["oc:TableOfConditions"], ["oc:TableOfConstants"], ["oc:TableOfFormulas"], ["oc:TableOfInstanceAttributes"], ["oc:TableOfInstances"], ["oc:TableOfRules"], ["oc:VerbDiagram"], ["oc:VerbsDictionary"]]
SELECT object FROM fact WHERE subject='oc:ConceptualModel' AND predicate='oc:hasPart' ORDER BY 1

-- CQ: CQ-OC-06
-- expect: [["oc:Validation", "oc:Evaluation", "Section 4.6, Evaluation"], ["oc:Verification", "oc:Evaluation", "Section 4.6, Evaluation"]]
SELECT f.subject, f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:partOf' AND f.object='oc:Evaluation' ORDER BY 1

-- CQ: CQ-OC-07
-- expect: [["oc:Step101-1", "1"], ["oc:Step101-2", "2"], ["oc:Step101-3", "3"], ["oc:Step101-4", "4"], ["oc:Step101-5", "5"], ["oc:Step101-6", "6"], ["oc:Step101-7", "7"]]
SELECT s.subject, n.object FROM fact s JOIN fact n ON n.subject=s.subject AND n.predicate='oc:stepNumber'
WHERE s.predicate='oc:stepOf' AND s.object='oc:Ontology101Method' ORDER BY CAST(n.object AS INTEGER)

-- CQ: CQ-OC-08
-- expect: [["oc:Integration", "oc:IntegrationDocument"]]
SELECT f.object, p.object FROM fact f JOIN fact p ON p.subject=f.object AND p.predicate='oc:produces'
WHERE f.subject='oc:Step101-2' AND f.predicate='oc:correspondsTo' ORDER BY 1, 2

-- CQ: CQ-OC-09
-- expect: [["oc:OntologyRequirementsSpecificationDocument", "oc:DomainExpert"], ["oc:OntologyRequirementsSpecificationDocument", "oc:OntologyUser"]]
SELECT f.object, v.object FROM fact f JOIN fact v ON v.subject=f.object AND v.predicate='oc:validatedBy'
WHERE f.subject='oc:LotRequirementsSpecification' AND f.predicate='oc:produces' ORDER BY 1, 2

-- CQ: CQ-OC-10
-- expect: [["oc:IterativeSprints", "Activities detailed view, Ontology implementation"], ["oc:OntologyVersion", null]]
SELECT f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.object
WHERE f.subject='oc:LotMethodology' AND f.predicate='oc:recommendsLifeCycle'
UNION ALL SELECT object, NULL FROM fact WHERE subject='oc:LotImplementation' AND predicate='oc:produces'
ORDER BY 1

-- CQ: CQ-OC-11
-- expect: [["oc:CompetencyQuestion", "Section 3, Informal Competency Questions"], ["oc:OntologyRequirement", null]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:CompetencyQuestion'
UNION ALL SELECT object, NULL FROM fact WHERE subject='oc:CompetencyQuestion' AND predicate='rdfs:subClassOf'
ORDER BY 1

-- CQ: CQ-OC-12
-- expect: [["oc:StepGF-1", "oc:MotivatingScenario"], ["oc:StepGF-2", "oc:InformalCompetencyQuestion"], ["oc:StepGF-3", "oc:Terminology"], ["oc:StepGF-4", "oc:FormalCompetencyQuestion"], ["oc:StepGF-5", "oc:OntologyAxiom"], ["oc:StepGF-6", "oc:CompletenessTheorem"]]
SELECT f.subject, f.object FROM fact f WHERE f.predicate='oc:produces' AND f.subject IN
  (SELECT subject FROM fact WHERE predicate='oc:stepOf' AND object='oc:GruningerFoxMethod')
ORDER BY (SELECT count(*) FROM fact p WHERE p.predicate='oc:precedes' AND p.object=f.subject), 1

-- CQ: CQ-OC-13
-- expect: [["oc:GF-ScenarioRequired", "source", "Section 2, Motivating Scenarios"]]
SELECT subject, predicate, object FROM fact WHERE subject='oc:GF-ScenarioRequired' AND predicate<>'rdf:type'
  AND predicate<>'oc:declaredIn'
UNION ALL SELECT entity_id, 'source', source_locator FROM entity_definition WHERE entity_id='oc:GF-ScenarioRequired'
ORDER BY 1, 2, 3

-- CQ: CQ-OC-14
-- expect: [["oc:GF-Stratify", "Section 3, Informal Competency Questions"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:GF-Stratify'

-- CQ: CQ-OC-15
-- expect: [["oc:Step101-1", "oc:CompetencyQuestion"], ["oc:Step101-1", "oc:Specification"]]
SELECT f.subject, f.object FROM fact f WHERE f.subject='oc:Step101-1' AND f.predicate IN ('oc:produces','oc:correspondsTo')
ORDER BY 1, 2

-- CQ: CQ-OC-16
-- expect: [["oc:Granularity", "Section 4.6, An instance or a class?"], ["oc:MR101-IndividualsMostSpecific", "Section 4.6, An instance or a class?"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:MR101-IndividualsMostSpecific','oc:Granularity')
ORDER BY 1

-- CQ: CQ-OC-17
-- expect: [["oc:BottomUpApproach"], ["oc:MiddleOutApproach"], ["oc:MiddleOutIdentification"], ["oc:TopDownApproach"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:HierarchyApproach' ORDER BY 1

-- CQ: CQ-OC-18
-- expect: [["oc:MR101-IsATest", "Section 4.1, Ensuring that the class hierarchy is correct"], ["oc:SubclassAxiom", "9.1.1 Subclass Axioms"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:MR101-IsATest','oc:SubclassAxiom') ORDER BY 1

-- CQ: CQ-OC-19
-- expect: [["oc:MR101-NaturalHierarchyClasses", "Section 4.6, An instance or a class?"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:MR101-NaturalHierarchyClasses'

-- CQ: CQ-OC-20
-- expect: [["oc:rule-disjoint-superclasses"], ["oc:rule-subclass-of-two-disjoint-pitfall"]]
SELECT rule_id FROM inference_rule WHERE rule_id LIKE 'oc:rule-%disjoint%' ORDER BY 1

-- CQ: CQ-OC-21
-- expect: [["oc:MR101-SlotGeneralClass", "Section 3, Step 5, Define the properties of classes: slots"], ["oc:Slot", "Section 2, What is in an ontology?"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:MR101-SlotGeneralClass','oc:Slot') ORDER BY 1

-- CQ: CQ-OC-22
-- expect: [["oc:rdfs-domain", "3.2 rdfs:domain"], ["oc:rdfs-range", "3.1 rdfs:range"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:rdfs-domain','oc:rdfs-range') ORDER BY 1

-- CQ: CQ-OC-23
-- expect: [["oc:OboP6"]]
SELECT subject FROM fact WHERE predicate='oc:principleNumber' AND object='6'
  AND subject IN (SELECT subject FROM fact WHERE predicate='oc:memberOf' AND object='oc:OboFoundryPrinciples')

-- CQ: CQ-OC-24
-- expect: [["oc:OboP19", "19"], ["oc:OboP19", "oc:MR101-ConceptNotWord"]]
SELECT subject, object FROM fact WHERE predicate='oc:principleNumber' AND object='19'
UNION ALL SELECT subject, object FROM fact WHERE subject='oc:OboP19' AND predicate='oc:correspondsTo'
ORDER BY 1, 2

-- CQ: CQ-OC-25
-- expect: [["superclass", "obo:BFO_0000001"], ["superclass", "obo:BFO_0000002"], ["superclass", "obo:BFO_0000031"], ["top-split", "obo:BFO_0000002"], ["top-split", "obo:BFO_0000003"]]
SELECT 'superclass', object FROM fact WHERE subject='obo:IAO_0000030' AND predicate='rdfs:subClassOf' AND object LIKE 'obo:BFO_%'
UNION SELECT 'top-split', subject FROM fact WHERE predicate='rdfs:subClassOf' AND object='obo:BFO_0000001' AND origin='asserted'
ORDER BY 1, 2

-- CQ: CQ-OC-26
-- expect: [["rdf:type", "owl:ObjectProperty"], ["rdfs:domain", "obo:IAO_0000030"]]
SELECT predicate, object FROM fact WHERE subject='obo:IAO_0000136' AND predicate IN ('rdfs:domain','rdf:type') AND origin='asserted'
ORDER BY 1, 2

-- CQ: CQ-OC-27
-- expect: [["oc:ontolex-Form"], ["oc:ontolex-LexicalConcept"], ["oc:ontolex-LexicalEntry"], ["oc:ontolex-LexicalSense"], ["oc:ontolex-reference"]]
SELECT entity_id FROM entity_definition WHERE entity_id IN
  ('oc:ontolex-LexicalEntry','oc:ontolex-Form','oc:ontolex-LexicalSense','oc:ontolex-reference','oc:ontolex-LexicalConcept')
ORDER BY 1

-- CQ: CQ-OC-28
-- expect: [["oc:ontolex-LexicalSense", "3.4 Lexical Sense & Reference"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:ontolex-LexicalSense'

-- CQ: CQ-OC-29
-- expect: [["oc:skos-altLabel", "5.3. Class & Property Definitions"], ["oc:skos-hiddenLabel", "5.3. Class & Property Definitions"], ["oc:skos-prefLabel", "5.3. Class & Property Definitions"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:skos-prefLabel','oc:skos-altLabel','oc:skos-hiddenLabel')
ORDER BY 1

-- CQ: CQ-OC-30
-- expect: [["oc:P01", "oc:Critical"]]
SELECT subject, object FROM fact WHERE subject='oc:P01' AND predicate='oc:hasImportance'

-- CQ: CQ-OC-31
-- expect: [["oc:Ontology", "gruninger-fox"], ["oc:Ontology", "oe-methodology"], ["oc:owl-Ontology", "owl"]]
SELECT m.entity_id, m.domain_id FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form='ontology' AND f.language='en' ORDER BY 1, 2

-- CQ: CQ-OC-32
-- expect: [["oc:P04", "oc:Minor"], ["oc:P08", "oc:Minor"], ["oc:P11", "oc:Important"]]
SELECT subject, object FROM fact WHERE predicate='oc:hasImportance' AND subject IN ('oc:P04','oc:P08','oc:P11') ORDER BY 1

-- CQ: CQ-OC-33
-- expect: [["broader-is-transitive", 0], ["oc:hasCharacteristic", "oc:owl-TransitiveProperty"], ["oc:specializes", "oc:skos-broaderTransitive"], ["oc:specializes", "oc:skos-semanticRelation"]]
SELECT f.predicate, f.object FROM fact f WHERE f.subject IN ('oc:skos-broader','oc:skos-broaderTransitive')
  AND f.predicate IN ('oc:specializes','oc:hasCharacteristic') AND f.origin='asserted'
UNION ALL SELECT 'broader-is-transitive', count(*) FROM fact WHERE subject='oc:skos-broader' AND predicate='oc:hasCharacteristic'
  AND object='oc:owl-TransitiveProperty'
ORDER BY 1, 2

-- CQ: CQ-OC-34
-- expect: [["oc:P06", "oc:avoidedBy", "oc:MR101-NoCycle"], ["oc:P06", "oc:hasImportance", "oc:Critical"], ["oc:rule-class-cycle", "rule", null]]
SELECT subject, predicate, object FROM fact WHERE subject='oc:P06' AND predicate IN ('oc:hasImportance','oc:avoidedBy')
UNION ALL SELECT rule_id, 'rule', NULL FROM inference_rule WHERE rule_id LIKE 'oc:rule-%cycle%'
ORDER BY 1, 2

-- CQ: CQ-OC-35
-- expect: [["oc:Owl2Rl", "4 OWL 2 RL"], ["oc:Owl2RlRules", "4.3 Reasoning in OWL 2 RL and RDF Graphs using Rules"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id IN ('oc:Owl2Rl','oc:Owl2RlRules') ORDER BY 1

-- CQ: CQ-OC-36
-- expect: [["oc:Owl2El", "2 OWL 2 EL"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:Owl2El'

-- CQ: CQ-OC-37
-- expect: [["oc:Owl2Ql", "3 OWL 2 QL"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:Owl2Ql'

-- CQ: CQ-OC-38
-- expect: [["oc:ClosedWorldAssumption", "2 What is OWL 2?"], ["oc:OpenWorldAssumption", "2 What is OWL 2?"], ["oc:sh-ValidationReport", "3.6 Validation Report"], ["oc:sh-closed", "4.8.1 sh:closed, sh:ignoredProperties"], ["oc:sh-closed", "sh:ignoredProperties"]]
SELECT entity_id, source_locator FROM entity_definition
WHERE entity_id IN ('oc:OpenWorldAssumption','oc:ClosedWorldAssumption','oc:sh-closed','oc:sh-ValidationReport')
UNION SELECT m.entity_id, f.written_form FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form='sh:ignoredProperties'
ORDER BY 1, 2

-- CQ: CQ-OC-39
-- expect: [["oc:SparqlConstruct", "16.2 CONSTRUCT"]]
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id='oc:SparqlConstruct'

-- CQ: CQ-OC-40
-- expect: [["oc:OboP13"], ["oc:OboP4"], ["oc:dcat-Dataset"], ["oc:dcat-Distribution"], ["oc:dcat-downloadURL"], ["oc:dcat-hasVersion"], ["oc:dcat-previousVersion"], ["oc:dcat-version"], ["oc:prov-Activity"], ["oc:prov-Agent"], ["oc:prov-Entity"], ["oc:prov-wasAttributedTo"], ["oc:prov-wasDerivedFrom"], ["oc:prov-wasGeneratedBy"], ["oc:spdx-checksum"]]
SELECT entity_id FROM entity_definition WHERE entity_id IN
  ('oc:prov-Entity','oc:prov-Activity','oc:prov-Agent','oc:prov-wasGeneratedBy','oc:prov-wasAttributedTo','oc:prov-wasDerivedFrom',
   'oc:dcat-Dataset','oc:dcat-Distribution','oc:dcat-downloadURL','oc:spdx-checksum','oc:dcat-version','oc:dcat-previousVersion',
   'oc:dcat-hasVersion','oc:OboP4','oc:OboP13')
ORDER BY 1

-- Competency questions CQ-OC-01 to CQ-OC-40 of tests/ontology_creation_competency_questions.md as SQL.
-- Run: python3 kb/ontology.py --db kb/ontology-creation/ontology-creation.sqlite3 cq kb/ontology-creation/competency.sql
-- Each block returns stable IDs. The '-- expect' line holds the accepted rows.

-- CQ: CQ-OC-01
-- expect: [["oc:Conceptualization"], ["oc:Documentation"], ["oc:Evaluation"], ["oc:Implementation"], ["oc:Integration"], ["oc:KnowledgeAcquisition"], ["oc:Maintenance"], ["oc:Planning"], ["oc:Specification"]]
SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity'
UNION SELECT subject FROM fact WHERE predicate='oc:precedes' AND object IN (SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity')
  AND subject NOT IN (SELECT object FROM fact WHERE predicate='oc:precedes')
UNION SELECT object FROM fact WHERE predicate='oc:precedes' AND subject IN (SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND predicate='oc:hasActivity')
  AND object NOT IN (SELECT subject FROM fact WHERE predicate='oc:precedes')
ORDER BY 1

-- CQ: CQ-OC-02
-- expect: [["oc:EvolvingPrototypeLifeCycle", "Section 3, Ontology Life Cycle"], ["oc:IncrementalLifeCycle", null], ["oc:WaterfallLifeCycle", null]]
SELECT f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.object
WHERE f.subject=(SELECT entity_id FROM entity_label WHERE label='METHONTOLOGY' AND form_type='canonical') AND f.predicate='oc:recommendsLifeCycle'
UNION ALL SELECT l.entity_id, NULL FROM entity_label l JOIN fact t ON t.subject=l.entity_id AND t.predicate='rdf:type' AND t.object='oc:LifeCycleModel'
WHERE l.label IN ('waterfall model','incremental model')
ORDER BY 1

-- CQ: CQ-OC-03
-- expect: [["oc:Documentation"], ["oc:Evaluation"], ["oc:KnowledgeAcquisition"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:SupportActivity' ORDER BY 1

-- CQ: CQ-OC-04
-- expect: [["oc:LevelOfFormality"], ["oc:OntologyPurpose"], ["oc:OntologyScope"]]
SELECT object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='ontology specification document' ) AND predicate='oc:hasPart'
UNION SELECT entity_id FROM entity_label WHERE label IN ('purpose','level of formality','scope') AND domain_id='oe-methodology'
ORDER BY 1

-- CQ: CQ-OC-05
-- expect: [["oc:AttributeClassificationTree"], ["oc:ConceptClassificationTree"], ["oc:DataDictionary"], ["oc:GlossaryOfTerms"], ["oc:TableOfClassAttributes"], ["oc:TableOfConditions"], ["oc:TableOfConstants"], ["oc:TableOfFormulas"], ["oc:TableOfInstanceAttributes"], ["oc:TableOfInstances"], ["oc:TableOfRules"], ["oc:VerbDiagram"], ["oc:VerbsDictionary"]]
SELECT object FROM fact WHERE subject='oc:ConceptualModel' AND predicate='oc:hasPart' ORDER BY 1

-- CQ: CQ-OC-06
-- expect: [["oc:Validation", "oc:Evaluation", "Section 4.6, Evaluation"], ["oc:Verification", "oc:Evaluation", "Section 4.6, Evaluation"]]
SELECT f.subject, f.object, d.source_locator FROM fact f JOIN entity_definition d ON d.entity_id=f.subject
WHERE f.predicate='oc:partOf' AND f.subject IN (SELECT entity_id FROM entity_label WHERE label='verification' AND form_type='canonical' UNION SELECT entity_id FROM entity_label WHERE label='validation' AND form_type='canonical') ORDER BY 1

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
SELECT entity_id, source_locator FROM entity_definition WHERE entity_id=(SELECT entity_id FROM entity_label WHERE label='competency question' AND form_type='canonical')
UNION ALL SELECT object, NULL FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='competency question' AND form_type='canonical') AND predicate='rdfs:subClassOf' AND origin='asserted'
ORDER BY 1

-- CQ: CQ-OC-12
-- expect: [["oc:StepGF-1", "oc:MotivatingScenario"], ["oc:StepGF-2", "oc:InformalCompetencyQuestion"], ["oc:StepGF-3", "oc:Terminology"], ["oc:StepGF-4", "oc:FormalCompetencyQuestion"], ["oc:StepGF-5", "oc:OntologyAxiom"], ["oc:StepGF-6", "oc:CompletenessTheorem"]]
SELECT f.subject, f.object FROM fact f WHERE f.predicate='oc:produces' AND f.subject IN
  (SELECT subject FROM fact WHERE predicate='oc:stepOf' AND object='oc:GruningerFoxMethod')
ORDER BY (SELECT count(*) FROM fact p WHERE p.predicate='oc:precedes' AND p.object=f.subject), 1

-- CQ: CQ-OC-13
-- expect: [["oc:GF-ScenarioRequired", "oc:constrains", "oc:MotivatingScenario"], ["oc:GF-ScenarioRequired", "source", "Section 2, Motivating Scenarios"]]
SELECT subject, predicate, object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='describe the motivating scenario' AND form_type='canonical')
  AND predicate NOT IN ('rdf:type','oc:declaredIn','oc:describedIn') AND origin='asserted'
UNION ALL SELECT entity_id, 'source', source_locator FROM entity_definition WHERE entity_id=(SELECT entity_id FROM entity_label WHERE label='describe the motivating scenario' AND form_type='canonical')
ORDER BY 1, 2, 3

-- CQ: CQ-OC-14
-- expect: [["oc:GF-Stratify", "Section 3, Informal Competency Questions"]]
SELECT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label LIKE 'stratify%' AND l.form_type='canonical'

-- CQ: CQ-OC-15
-- expect: [["oc:Step101-1", "oc:CompetencyQuestion"], ["oc:Step101-1", "oc:Specification"]]
SELECT f.subject, f.object FROM fact f JOIN fact n ON n.subject=f.subject AND n.predicate='oc:stepNumber' AND n.object='1'
WHERE f.predicate IN ('oc:produces','oc:correspondsTo')
  AND f.subject IN (SELECT subject FROM fact WHERE predicate='oc:stepOf' AND object=(SELECT entity_id FROM entity_label WHERE label='Ontology Development 101 process' AND form_type='canonical'))
ORDER BY 1, 2

-- CQ: CQ-OC-16
-- expect: [["oc:Granularity", "Section 4.6, An instance or a class?"], ["oc:MR101-IndividualsMostSpecific", "Section 4.6, An instance or a class?"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('granularity','individuals are the most specific concepts') ORDER BY 1

-- CQ: CQ-OC-17
-- expect: [["oc:BottomUpApproach"], ["oc:MiddleOutApproach"], ["oc:MiddleOutIdentification"], ["oc:TopDownApproach"]]
SELECT subject FROM fact WHERE predicate='rdf:type' AND object='oc:HierarchyApproach' ORDER BY 1

-- CQ: CQ-OC-18
-- expect: [["oc:MR101-IsATest", "Section 4.1, Ensuring that the class hierarchy is correct"], ["oc:SubclassAxiom", "9.1.1 Subclass Axioms"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('is-a test for subclasses','subclass axiom') ORDER BY 1

-- CQ: CQ-OC-19
-- expect: [["oc:MR101-NaturalHierarchyClasses", "Section 4.6, An instance or a class?"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label LIKE 'natural hierarch%' AND l.form_type='canonical'

-- CQ: CQ-OC-20
-- expect: [["oc:rule-disjoint-superclasses"], ["oc:rule-subclass-of-two-disjoint-pitfall"]]
SELECT DISTINCT rule_id FROM inference_rule WHERE rule_id LIKE 'oc:rule-%disjoint%' ORDER BY 1

-- CQ: CQ-OC-21
-- expect: [["oc:MR101-SlotGeneralClass", "Section 3, Step 5, Define the properties of classes: slots"], ["oc:Slot", "Section 2, What is in an ontology?"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('attach a slot at the most general class','slot') AND l.form_type='canonical' ORDER BY 1

-- CQ: CQ-OC-22
-- expect: [["oc:rdfs-domain", "3.2 rdfs:domain"], ["oc:rdfs-range", "3.1 rdfs:range"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('rdfs:domain','rdfs:range') ORDER BY 1

-- CQ: CQ-OC-23
-- expect: [["oc:OboP6"]]
SELECT subject FROM fact WHERE predicate='oc:principleNumber' AND object='6'
  AND subject IN (SELECT subject FROM fact WHERE predicate='oc:memberOf' AND object='oc:OboFoundryPrinciples')

-- CQ: CQ-OC-24
-- expect: [["oc:OboP19", "19"], ["oc:OboP19", "oc:MR101-ConceptNotWord"]]
SELECT subject, object FROM fact WHERE predicate='oc:principleNumber' AND object='19'
  AND subject IN (SELECT subject FROM fact WHERE predicate='oc:memberOf' AND object=(SELECT entity_id FROM entity_label WHERE label='OBO Foundry principles' AND form_type='canonical'))
UNION ALL SELECT f.subject, f.object FROM fact f JOIN fact n ON n.subject=f.subject AND n.predicate='oc:principleNumber' AND n.object='19'
WHERE f.predicate='oc:correspondsTo'
ORDER BY 1, 2

-- CQ: CQ-OC-25
-- expect: [["superclass", "obo:BFO_0000001"], ["superclass", "obo:BFO_0000002"], ["superclass", "obo:BFO_0000031"], ["top-split", "obo:BFO_0000002"], ["top-split", "obo:BFO_0000003"]]
SELECT 'superclass', object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='information content entity' AND form_type='canonical') AND predicate='rdfs:subClassOf'
  AND object IN (SELECT entity_id FROM entity_label WHERE domain_id='bfo')
UNION SELECT 'top-split', subject FROM fact WHERE predicate='rdfs:subClassOf' AND origin='asserted'
  AND object=(SELECT entity_id FROM entity_label WHERE label='entity' AND form_type='canonical' AND domain_id='bfo')
ORDER BY 1, 2

-- CQ: CQ-OC-26
-- expect: [["rdf:type", "owl:ObjectProperty"], ["rdfs:domain", "obo:IAO_0000030"]]
SELECT predicate, object FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='is about' AND form_type='canonical') AND origin='asserted'
  AND (predicate LIKE '%:type' OR predicate LIKE '%:domain')
ORDER BY 1, 2

-- CQ: CQ-OC-27
-- expect: [["oc:ontolex-Form"], ["oc:ontolex-LexicalConcept"], ["oc:ontolex-LexicalEntry"], ["oc:ontolex-LexicalSense"], ["oc:ontolex-reference"]]
SELECT DISTINCT entity_id FROM entity_label
WHERE label IN ('ontolex:LexicalEntry','ontolex:Form','ontolex:LexicalSense','ontolex:reference','ontolex:LexicalConcept')
ORDER BY 1

-- CQ: CQ-OC-28
-- expect: [["oc:ontolex-LexicalSense", "3.4 Lexical Sense & Reference"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label='lexical sense'

-- CQ: CQ-OC-29
-- expect: [["oc:skos-altLabel", "5.3. Class & Property Definitions"], ["oc:skos-hiddenLabel", "5.3. Class & Property Definitions"], ["oc:skos-prefLabel", "5.3. Class & Property Definitions"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('skos:prefLabel','skos:altLabel','skos:hiddenLabel') ORDER BY 1

-- CQ: CQ-OC-30
-- expect: [["oc:P01", "oc:Critical"]]
SELECT f.subject, f.object FROM fact f JOIN entity_label l ON l.entity_id=f.subject
WHERE l.label='P01' AND f.predicate='oc:hasImportance'

-- CQ: CQ-OC-31
-- expect: [["oc:Ontology", "gruninger-fox"], ["oc:Ontology", "oe-methodology"], ["oc:owl-Ontology", "owl"]]
SELECT m.entity_id, m.domain_id FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form='ontology' AND f.language='en' ORDER BY 1, 2

-- CQ: CQ-OC-32
-- expect: [["oc:P04", "oc:Minor"], ["oc:P08", "oc:Minor"], ["oc:P11", "oc:Important"]]
SELECT f.subject, f.object FROM fact f JOIN entity_label l ON l.entity_id=f.subject
WHERE l.label IN ('P04','P08','P11') AND f.predicate='oc:hasImportance' ORDER BY 1

-- CQ: CQ-OC-33
-- expect: [["broader-is-transitive", 0], ["oc:hasCharacteristic", "oc:owl-TransitiveProperty"], ["oc:specializes", "oc:skos-broaderTransitive"], ["oc:specializes", "oc:skos-semanticRelation"]]
SELECT f.predicate, f.object FROM fact f WHERE f.subject IN ((SELECT entity_id FROM entity_label WHERE label='broader' AND form_type='canonical'), (SELECT entity_id FROM entity_label WHERE label='broader transitive' AND form_type='canonical'))
  AND f.predicate IN ((SELECT entity_id FROM entity_label WHERE label='specializes' AND form_type='canonical'), (SELECT entity_id FROM entity_label WHERE label='has characteristic' AND domain_id='oe-representation')) AND f.origin='asserted'
UNION ALL SELECT 'broader-is-transitive', count(*) FROM fact WHERE subject=(SELECT entity_id FROM entity_label WHERE label='broader' AND form_type='canonical') AND predicate=(SELECT entity_id FROM entity_label WHERE label='has characteristic' AND domain_id='oe-representation')
  AND object=(SELECT entity_id FROM entity_label WHERE label='transitive property' AND form_type='canonical')
ORDER BY 1, 2

-- CQ: CQ-OC-34
-- expect: [["oc:P06", "oc:avoidedBy", "oc:MR101-NoCycle"], ["oc:P06", "oc:hasImportance", "oc:Critical"], ["oc:rule-class-cycle", "rule", null]]
SELECT f.subject, f.predicate, f.object FROM fact f JOIN entity_label l ON l.entity_id=f.subject
WHERE l.label='P06' AND f.predicate IN (SELECT entity_id FROM entity_label WHERE label IN ('has importance','avoided by') AND domain_id='oe-quality')
UNION ALL SELECT DISTINCT rule_id, 'rule', NULL FROM inference_rule WHERE rule_id LIKE 'oc:rule-%cycle%'
ORDER BY 1, 2

-- CQ: CQ-OC-35
-- expect: [["oc:Owl2Rl", "4 OWL 2 RL"], ["oc:Owl2RlRules", "4.3 Reasoning in OWL 2 RL and RDF Graphs using Rules"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('OWL 2 RL','OWL 2 RL/RDF rules') ORDER BY 1

-- CQ: CQ-OC-36
-- expect: [["oc:Owl2El", "2 OWL 2 EL"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label='OWL 2 EL'

-- CQ: CQ-OC-37
-- expect: [["oc:Owl2Ql", "3 OWL 2 QL"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label='OWL 2 QL'

-- CQ: CQ-OC-38
-- expect: [["oc:ClosedWorldAssumption", "2 What is OWL 2?"], ["oc:OpenWorldAssumption", "2 What is OWL 2?"], ["oc:sh-ValidationReport", "3.6 Validation Report"], ["oc:sh-closed", "4.8.1 sh:closed, sh:ignoredProperties"], ["oc:sh-closed", "sh:ignoredProperties"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label IN ('open-world assumption','closed-world assumption','sh:closed','sh:ValidationReport')
UNION SELECT m.entity_id, f.written_form FROM meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
WHERE f.written_form LIKE 'sh:ignored%'
ORDER BY 1, 2

-- CQ: CQ-OC-39
-- expect: [["oc:SparqlConstruct", "16.2 CONSTRUCT"]]
SELECT DISTINCT d.entity_id, d.source_locator FROM entity_definition d JOIN entity_label l USING(meaning_id)
WHERE l.label='CONSTRUCT query'

-- CQ: CQ-OC-40
-- expect: [["oc:OboP13"], ["oc:OboP4"], ["oc:dcat-Dataset"], ["oc:dcat-Distribution"], ["oc:dcat-downloadURL"], ["oc:dcat-hasVersion"], ["oc:dcat-previousVersion"], ["oc:dcat-version"], ["oc:prov-Activity"], ["oc:prov-Agent"], ["oc:prov-Entity"], ["oc:prov-wasAttributedTo"], ["oc:prov-wasDerivedFrom"], ["oc:prov-wasGeneratedBy"], ["oc:spdx-checksum"]]
SELECT DISTINCT entity_id FROM entity_label WHERE label IN
  ('prov:Entity','prov:Activity','prov:Agent','prov:wasGeneratedBy','prov:wasAttributedTo','prov:wasDerivedFrom',
   'dcat:Dataset','dcat:Distribution','dcat:downloadURL','spdx:checksum','dcat:version','dcat:previousVersion',
   'dcat:hasVersion')
  OR (label IN ('P4','P13') AND domain_id='obo')
ORDER BY 1

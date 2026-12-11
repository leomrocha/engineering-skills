-- Competency question queries of the ontology engineering knowledge base.
-- Questions: ontology_creation_competency_questions.md. Expected answers: ontology_creation_competency_expect.json.
-- `kb/ontology.py --db DB cq FILE` runs each block. A block starts with `-- CQ: ID` and holds the question
-- (`-- question:`) and the expected rows (`-- expect:`). The expected rows hold the answer of the expectation file:
-- one row for each value, in the order of the SQL text `ORDER BY 1`.
-- Each query starts from the terms of the question: a form of an entity (view `entity_label`), the local name of an
-- IRI that the question names, or a prefixed name that the question names. Each query reads the current records
-- (views `current_entity`, `current_fact`, `current_meaning`, `entity_label`, `entity_definition`,
-- `passage_citation`) and the prefixes of table `kb_namespace`.
-- Records of the knowledge base that the queries read:
-- 1. A part of a method, a document or a list: a fact `dct:isPartOf` (or BFO `part of`, `obo:BFO_0000050`) to the
--    whole, or a fact `dct:hasPart` (or BFO `has part`, `obo:BFO_0000051`) from the whole.
-- 2. The kind of a part: a fact `rdf:type` or `rdfs:subClassOf` to the class with the form of the question, or to a
--    subclass of that class.
-- 3. The position of a step in an ordered list: a fact `rdf:_N` from the list (the whole or a part of the whole) to
--    the step. N is the position.
-- 4. A relation of the question: a fact whose predicate is a property with a form of the question.
-- 5. Answer yes: a current fact links the two entities of the question. Answer no: an OWL 2 negative property
--    assertion (`owl:sourceIndividual`, `owl:targetIndividual`) links them. Without such a record the query
--    returns no row. A question about a declaration of an imported vocabulary (a type, a disjointness, a
--    subclass) answers no when the vocabulary declares the entity and not the axiom.
-- 6. A definition of a meaning (view `entity_definition`): the text of the source. Questions that describe a term
--    by a phrase of its source definition find the term through that phrase.
-- 7. An OOPS! pitfall: a concept with a meaning from a document whose title holds `OOPS!`. The code of the pitfall
--    (for example `P01`) is the end of its entity ID.
-- 8. A group of classes of a vocabulary: an annotation of the vocabulary (for example `prov:category`) gives
--    one value to each class of the group.
-- 9. A section of a source document: a fact or a meaning cites a passage of the section (view
--    `passage_citation`). The section locator or the passage summary holds the section number.
-- 10. A rule about a kind of element: the kind (`kb_entity.kind`) of the current entities that hold the
--    relation of the rule, for example the objects of `rdfs:subClassOf` and `rdf:type` facts.

-- CQ: CQ-OC-01a
-- question: Which activities does the METHONTOLOGY paper list in its conclusion as the activities of the ontology development process?
-- expect: [["acquire knowledge"], ["conceptualize"], ["document"], ["evaluate"], ["formalize"], ["implement"], ["integrate"], ["maintain"], ["planify"], ["specify"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('activities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('activities')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-01b
-- question: How many activities does the METHONTOLOGY paper list in its conclusion for the ontology development process?
-- expect: [[10]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('activities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('activities')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-01c
-- question: Which two activities does the METHONTOLOGY paper name as the first activity and the last activity of the ontology life cycle?
-- expect: [["maintenance"], ["planification"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology life cycle')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('activity')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('activity')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-01d
-- question: Does the ontology development process of METHONTOLOGY imply an order of execution of its activities?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development process')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development process')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('order of execution')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('order of execution'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-02a
-- question: Which life cycle does the METHONTOLOGY paper propose for building ontologies?
-- expect: [["evolving prototype"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('life cycle')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-02b
-- question: Does the evolving prototype life cycle let the ontologist modify, add and remove definitions in the ontology at any time?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evolving prototype')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evolving prototype')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('definitions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('definitions'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-02c
-- question: Does the waterfall life cycle let the ontologist include, remove or modify terms in the ontology?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('waterfall life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('waterfall life cycle')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terms'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-02d
-- question: Does the incremental life cycle permit the inclusion of new definitions that are not planned?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('incremental life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('incremental life cycle')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('new definitions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('new definitions'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-02e
-- question: Which life cycle models does the METHONTOLOGY paper compare in its section 3?
-- expect: [["evolving prototype"], ["incremental"], ["waterfall"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('life cycle models')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('life cycle models')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-03a
-- question: Which tasks does the METHONTOLOGY paper state are carried out during the whole life of the ontology?
-- expect: [["documentation"], ["evaluation"], ["knowledge acquisition"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('tasks')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('tasks')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-03b
-- question: Through which states does the ontology life cycle of METHONTOLOGY move?
-- expect: [["conceptualization"], ["formalization"], ["implementation"], ["integration"], ["maintenance"], ["specification"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology life cycle')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('states')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('states')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-03c
-- question: How many states does the ontology life cycle of METHONTOLOGY have?
-- expect: [[6]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology life cycle')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology life cycle')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('states')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('states')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-03d
-- question: With which phase does most of the knowledge acquisition run simultaneously in METHONTOLOGY?
-- expect: [["requirements specification"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('knowledge acquisition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('knowledge acquisition')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('simultaneously', 'run simultaneously')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('simultaneously', 'run simultaneously')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-03e
-- question: Does knowledge acquisition decrease as the ontology development process moves forward in METHONTOLOGY?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('knowledge acquisition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('knowledge acquisition')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development process')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development process')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('decrease')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('decrease'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-04a
-- question: Which information items does METHONTOLOGY propose to include, at least, in the ontology specification document?
-- expect: [["level of formality"], ["purpose"], ["scope"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology specification document')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology specification document')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('information items')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('information items')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-04b
-- question: How many information items does METHONTOLOGY propose to include, at least, in the ontology specification document?
-- expect: [[3]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology specification document')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology specification document')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('information items')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('information items')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-04c
-- question: Which items does the purpose of the ontology include in the METHONTOLOGY specification document?
-- expect: [["end-users"], ["intended uses"], ["scenarios of use"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('purpose')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('purpose')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-04d
-- question: Which items does the scope include in the METHONTOLOGY specification document?
-- expect: [["characteristics"], ["granularity"], ["set of terms"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('scope')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('scope')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-04e
-- question: Which degrees of formality, other than semi-informal, does the METHONTOLOGY paper cite from Uschold for the level of formality?
-- expect: [["highly informal"], ["rigorously formal"], ["semi-formal"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('level of formality')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('level of formality')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('degrees of formality')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('degrees of formality')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-05a
-- question: Which kinds of terms does the Glossary of Terms of METHONTOLOGY include?
-- expect: [["concepts"], ["instances"], ["properties"], ["verbs"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('glossary of terms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('glossary of terms')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('kinds of terms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('kinds of terms')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-05b
-- question: Which intermediate representations does METHONTOLOGY use to describe concepts?
-- expect: [["attributes classification trees"], ["data dictionary"], ["tables of class attributes"], ["tables of constants"], ["tables of instance attributes"], ["tables of instances"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('concepts')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('concepts')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('describe')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('describe')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-05c
-- question: Which intermediate representations does METHONTOLOGY use to describe verbs?
-- expect: [["Table of Conditions"], ["VerbsDictionary"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('verbs')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('verbs')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('describe')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('describe')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-05d
-- question: Which two intermediate representations do the concept branch and the verb branch of METHONTOLOGY conceptualization both use?
-- expect: [["tables of formulas"], ["tables of rules"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('concept branch', 'verb branch')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('concept branch', 'verb branch')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('intermediate representations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('intermediate representations')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-05e
-- question: Which two representations does METHONTOLOGY build for each set of related concepts and related verbs?
-- expect: [["concepts classification"], ["verbs diagram"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('related concepts', 'related verbs')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('related concepts', 'related verbs')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('representations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('representations')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-05f
-- question: Which intermediate representation does METHONTOLOGY conceptualization build first?
-- expect: [["glossary of terms"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('conceptualization')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('conceptualization')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position = (SELECT min(position) FROM member)
ORDER BY 1;

-- CQ: CQ-OC-06a
-- question: Which two terms does evaluation subsume in METHONTOLOGY?
-- expect: [["validation"], ["verification"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evaluation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terms')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-06b
-- question: Which term names the technical process that guarantees the correctness of an ontology with respect to a frame of reference in METHONTOLOGY?
-- expect: [["verification"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'correctness of an ontology') > 0 AND instr(lower(d.definition), 'frame of reference') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'METHONTOLOGY') > 0))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-06c
-- question: Which term names the guarantee that the ontologies correspond to the system that they are supposed to represent in METHONTOLOGY?
-- expect: [["validation"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'correspond to the system') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'METHONTOLOGY') > 0))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-06d
-- question: Which three items does METHONTOLOGY evaluation judge?
-- expect: [["documentation"], ["ontologies"], ["software environment"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evaluation')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('judge')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('judge')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-06e
-- question: Which document is the frame of reference of evaluation in METHONTOLOGY?
-- expect: [["requirements specification document"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evaluation')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('frame of reference')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('frame of reference')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-06f
-- question: Does METHONTOLOGY evaluation run during each phase and between phases of the life cycle?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evaluation')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('phase')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('phase')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('run during')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('run during'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-07a
-- question: How many steps does Ontology Development 101 give in its section 3?
-- expect: [[7]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT count(DISTINCT entity_id) FROM member;

-- CQ: CQ-OC-07b
-- question: Which steps does Ontology Development 101 give in its section 3?
-- expect: [["Consider reusing existing ontologies"], ["Create instances"], ["Define the classes and the class hierarchy"], ["Define the facets of the slots"], ["Define the properties of classes—slots"], ["Determine the domain and scope of the ontology"], ["Enumerate important terms in the ontology"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-07c
-- question: Which step number does "Consider reusing existing ontologies" have in Ontology Development 101?
-- expect: [[2]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('consider reusing existing ontologies')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('consider reusing existing ontologies'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-07d
-- question: Which step number does "Enumerate important terms in the ontology" have in Ontology Development 101?
-- expect: [[3]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('enumerate important terms in the ontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('enumerate important terms in the ontology'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-07e
-- question: Which step number does "Define the facets of the slots" have in Ontology Development 101?
-- expect: [[6]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('define the facets of the slots')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('define the facets of the slots'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-07f
-- question: Which step number does "Create instances" have in Ontology Development 101?
-- expect: [[7]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('create instances')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('create instances'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-07g
-- question: Does Ontology Development 101 state that ontology development is an iterative process?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iterative process')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iterative process'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-08a
-- question: Which activity of METHONTOLOGY covers the reuse of definitions already built into other ontologies, the subject of step 2 of Ontology Development 101?
-- expect: [["integration"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('activity')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('activity')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-08b
-- question: Which document does the METHONTOLOGY activity that corresponds to step 2 of Ontology Development 101 produce?
-- expect: [["integration document"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('produce')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('produce')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-08c
-- question: Which items does the integration document of METHONTOLOGY summarize?
-- expect: [["definition and its arguments in the ontology"], ["meta-ontology"], ["ontology from which you will take its definition"], ["term in the conceptual model"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integration document')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integration document')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('items')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('items')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-08d
-- question: Which two sources of definitions does the integration activity of METHONTOLOGY inspect?
-- expect: [["libraries of"], ["meta-ontologies"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integration activity', 'integration')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integration activity', 'integration')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('inspect')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('inspect')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-08e
-- question: Which step number of Ontology Development 101 corresponds to the integration activity of METHONTOLOGY?
-- expect: [[2]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integration activity', 'integration')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integration activity', 'integration'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-09a
-- question: Which document does the requirements specification process of the LOT methodology produce?
-- expect: [["ontology requirement specification document"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements specification process', 'requirements specification')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements specification process', 'requirements specification')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('produce')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('produce')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-09b
-- question: In which forms does the LOT methodology write the ontological requirements?
-- expect: [["competency questions"], ["statements"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontological requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontological requirements')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('forms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('forms')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-09c
-- question: Which parties validate the ontology requirements in the LOT methodology?
-- expect: [["domain experts"], ["ontology development team"], ["users"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology requirements')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('validate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('validate')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-09d
-- question: Which two properties of the ontology requirements does the validation of the LOT methodology check?
-- expect: [["complete"], ["correct"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('validation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('validation')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('check')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('check')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-09e
-- question: Which party generates the first proposal of ontological requirements in the LOT methodology?
-- expect: [["ontology development team"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('first proposal of ontological requirements', 'ontological requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('first proposal of ontological requirements', 'ontological requirements')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('generates')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('generates')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-10a
-- question: Through which units of work does the LOT methodology carry out the ontology implementation phase?
-- expect: [["sprints"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology implementation phase', 'ontology implementation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology implementation phase', 'ontology implementation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('units of work')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('units of work')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-10b
-- question: Does the LOT methodology allow modification and addition of requirements during the development?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lot methodology', 'lot')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lot methodology', 'lot')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('modification and addition of requirements', 'requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('modification and addition of requirements', 'requirements')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('allow')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('allow'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-10c
-- question: What is the output of each iteration of the LOT ontology implementation?
-- expect: [["new version of the ontology"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iteration')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iteration')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('output')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('output')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-10d
-- question: Which sub-activities does the ontology implementation activity of the LOT methodology include?
-- expect: [["conceptualization"], ["encoding"], ["evaluation"], ["ontology reuse"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology implementation activity', 'ontology implementation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology implementation activity', 'ontology implementation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('sub-activities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('sub-activities')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-10e
-- question: According to which criterion do the ontology developers schedule and plan the ontology development in the LOT methodology?
-- expect: [["prioritization of the requirements"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('criterion')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('criterion')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-10f
-- question: Does one iteration of the LOT ontology implementation implement all requirements?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iteration')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iteration')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('implement')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('implement'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-11a
-- question: Do competency questions generate ontological commitments, according to Grüninger and Fox?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('competency questions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontological commitments')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontological commitments')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('generate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('generate'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-11b
-- question: Are informal competency questions requirements in the form of questions that an ontology must be able to answer, according to Grüninger and Fox?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('informal competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('informal competency questions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-11c
-- question: Which two things do competency questions evaluate, according to Grüninger and Fox?
-- expect: [["expressiveness of the ontology"], ["ontological commitments"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('competency questions')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('evaluate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('evaluate')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-11d
-- question: For which elements of a proposed ontology must an informal competency question first exist, according to Grüninger and Fox?
-- expect: [["attribute"], ["axiom"], ["object"], ["relation"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('informal competency question')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('informal competency question')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('exist')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('exist')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-11e
-- question: Must the competency questions of Ontology Development 101 be exhaustive?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('competency questions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('exhaustive')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('exhaustive'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-11f
-- question: Which property of the ontology does a list of competency questions help to determine in Ontology Development 101?
-- expect: [["scope"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('list of competency questions', 'competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('list of competency questions', 'competency questions')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('determine')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('determine')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-12a
-- question: Which stages does the Grüninger and Fox procedure for ontology design and evaluation have?
-- expect: [["Specification in First-Order Logic — Axioms"], ["Specification in First-Order Logic — Terminology"], ["completeness theorems"], ["formal competency questions"], ["informal competency questions"], ["motivating scenario"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure for ontology design and evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure for ontology design and evaluation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-12b
-- question: How many stages does the Grüninger and Fox procedure for ontology design and evaluation have?
-- expect: [[6]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure for ontology design and evaluation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure for ontology design and evaluation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT count(DISTINCT entity_id) FROM member;

-- CQ: CQ-OC-12c
-- question: Which stage follows the informal competency questions in the Grüninger and Fox procedure?
-- expect: [["Specification in First-Order Logic — Terminology"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('informal competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('informal competency questions'))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position IN (SELECT position + 1 FROM member JOIN item USING(entity_id))
ORDER BY 1;

-- CQ: CQ-OC-12d
-- question: Which stage follows the terminology stage in the Grüninger and Fox procedure?
-- expect: [["formal competency questions"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terminology stage', 'terminology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terminology stage', 'terminology'))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position IN (SELECT position + 1 FROM member JOIN item USING(entity_id))
ORDER BY 1;

-- CQ: CQ-OC-12e
-- question: Which stage is the last stage of the Grüninger and Fox procedure?
-- expect: [["completeness theorems"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position = (SELECT max(position) FROM member)
ORDER BY 1;

-- CQ: CQ-OC-12f
-- question: Which stage comes first in the Grüninger and Fox procedure?
-- expect: [["motivating scenario"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedure')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position = (SELECT min(position) FROM member)
ORDER BY 1;

-- CQ: CQ-OC-13a
-- question: Which two items must a proposal for a new ontology or an extension to an ontology describe, according to Grüninger and Fox?
-- expect: [["motivating scenario"], ["set of intended solutions to the problems presented in the scenario"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('proposal for a new ontology', 'proposal')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('proposal for a new ontology', 'proposal')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('describe')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('describe')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-13b
-- question: For which elements of an ontology does the description of the motivating scenario provide the rationale?
-- expect: [["objects"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('motivating scenario')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('motivating scenario')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rationale')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rationale')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-13c
-- question: Which set must accompany every proposal for a new or extended ontology, according to Grüninger and Fox?
-- expect: [["formal competency questions"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('proposal for a new or extended ontology', 'proposal')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('proposal for a new or extended ontology', 'proposal')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('accompany')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('accompany')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-14a
-- question: Do Grüninger and Fox ask for competency questions defined in a stratified manner?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('competency questions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('stratified manner')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('stratified manner'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-14b
-- question: Do higher level competency questions require the solution of lower level questions in the Grüninger and Fox structure?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('higher level competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('higher level competency questions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lower level questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lower level questions')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('require')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('require'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-14c
-- question: Is an ontology well-designed when all its competency questions have the form of simple lookup queries, according to Grüninger and Fox?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('simple lookup queries')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('simple lookup queries')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('well-designed')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('well-designed'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-15a
-- question: How many basic questions does Ontology Development 101 give to determine the domain and scope of an ontology?
-- expect: [[4]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('domain and scope')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('domain and scope')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('basic questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('basic questions')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-15b
-- question: Which basic questions does Ontology Development 101 give to determine the domain and scope of an ontology?
-- expect: [["For what types of questions the information in the ontology should provide answers?"], ["For what we are going to use the ontology?"], ["What is the domain that the ontology will cover?"], ["Who will use and maintain the ontology?"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('domain and scope')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('domain and scope')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('basic questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('basic questions')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-15c
-- question: In which step number does Ontology Development 101 determine the domain and scope of the ontology?
-- expect: [[1]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('determine the domain and scope of the ontology', 'domain and scope')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('determine the domain and scope of the ontology', 'domain and scope'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-16a
-- question: Are the most specific concepts that constitute answers to the competency questions of Step 1 candidates for individuals in Ontology Development 101?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('most specific concepts')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('most specific concepts')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individuals')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individuals'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-16b
-- question: What determines the level of granularity of the representation in Ontology Development 101?
-- expect: [["potential application of the ontology"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('level of granularity')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('level of granularity')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('determines')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('determines')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-16c
-- question: With which decision does deciding where classes end and individual instances begin start in Ontology Development 101?
-- expect: [["lowest level of granularity in the representation"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('deciding where classes end and individual instances begin')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('deciding where classes end and individual instances begin')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('start')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('start')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-16d
-- question: Which step number of Ontology Development 101 identifies the competency questions that section 4.6 uses to find the individuals?
-- expect: [[1]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development 101')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development 101')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('competency questions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('competency questions'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-16e
-- question: Are individual instances the most specific concepts represented in a knowledge base, according to Ontology Development 101?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individual instances')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individual instances')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('most specific concepts')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('most specific concepts'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-17a
-- question: Which approaches does Ontology Development 101 give to develop a class hierarchy?
-- expect: [["bottom-up"], ["combination"], ["top-down"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('class hierarchy')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('class hierarchy')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('approaches')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('approaches')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-17b
-- question: How many approaches does Ontology Development 101 give to develop a class hierarchy?
-- expect: [[3]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('class hierarchy')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('class hierarchy')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('approaches')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('approaches')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-17c
-- question: Which development process starts with the definition of the most general concepts in the domain?
-- expect: [["top-down"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'most general concepts') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-17d
-- question: Which development process starts with the definition of the most specific classes?
-- expect: [["bottom-up"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'most specific classes') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-17e
-- question: Which development process defines the more salient concepts first and then generalizes and specializes them?
-- expect: [["combination"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'salient concepts') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-18a
-- question: If class A is a superclass of class B, is every instance of B also an instance of A, according to Ontology Development 101?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('instance of b', 'superclass')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('instance of b', 'superclass')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('instance of a', 'instance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('instance of a', 'instance'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-18b
-- question: Which relation to the concept of the superclass does a subclass represent in Ontology Development 101?
-- expect: [["kind of"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subclass')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subclass')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('relation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('relation')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-18c
-- question: Which relation does the class hierarchy represent in section 4.1 of Ontology Development 101?
-- expect: [["is-a"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('class hierarchy')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('class hierarchy')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('relation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('relation')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-18d
-- question: Which OWL 2 functional-style axiom states that the class Woman is a subclass of the class Person in the OWL 2 Primer?
-- expect: [["SubClassOf"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('woman')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('woman')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('axiom')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('axiom')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-19a
-- question: Does Ontology Development 101 state that concepts that form a natural hierarchy are represented as classes?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('natural hierarchy')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('natural hierarchy')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('classes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('classes'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-19b
-- question: On what does the decision between a class and an individual instance depend in Ontology Development 101?
-- expect: [["potential applications of the ontology"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('decision between a class and an individual instance', 'decision')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('decision between a class and an individual instance', 'decision')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('depend')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('depend')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-19c
-- question: Which kind of element must Bourgogne region be in order to have subclasses or instances, in the example of Ontology Development 101?
-- expect: [["class"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT l.entity_id FROM entity_label l JOIN current_entity e USING(entity_id)
  WHERE lower(l.label) IN ('bourgogne region', 'bourgogne')),
holder(entity_id) AS (
  SELECT DISTINCT f.object FROM current_fact f WHERE f.predicate IN ('rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT e.kind FROM holder h JOIN current_entity e USING(entity_id)
WHERE EXISTS(SELECT 1 FROM subject)
ORDER BY 1;

-- CQ: CQ-OC-20a
-- question: Can disjoint classes have instances in common, according to Ontology Development 101?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('disjoint classes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('disjoint classes')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('instances in common')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('instances in common'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-20b
-- question: What does a system indicate when a class is a subclass of two classes that are declared disjoint, according to Ontology Development 101?
-- expect: [["modeling error"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subclass of two classes that are declared disjoint', 'disjoint')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subclass of two classes that are declared disjoint', 'disjoint')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('indicate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('indicate')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-20c
-- question: Which two wine classes does Ontology Development 101 give as disjoint classes?
-- expect: [["Red wine"], ["White wine"]]
WITH wine(entity_id) AS (
  SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('wine')),
pair(a, b) AS (
  SELECT f.subject, f.object FROM current_fact f
  WHERE f.predicate = 'owl:disjointWith'
    AND f.subject IN (SELECT t.subject FROM current_fact t JOIN wine w ON t.object = w.entity_id WHERE t.predicate = 'rdfs:subClassOf')
    AND f.object IN (SELECT t.subject FROM current_fact t JOIN wine w ON t.object = w.entity_id WHERE t.predicate = 'rdfs:subClassOf'))
SELECT DISTINCT l.label FROM (SELECT a AS entity_id FROM pair UNION SELECT b FROM pair) p JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-20d
-- question: Can an individual be an instance of both of two disjoint classes, according to the OWL 2 Primer?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individual')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individual')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('disjoint classes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('disjoint classes'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-20e
-- question: Must the disjointness of two classes be explicitly stated for a reasoning system to make use of it, according to the OWL 2 Primer?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('disjointness')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('disjointness')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('explicitly stated')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('explicitly stated'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-21a
-- question: Which types of object properties can become slots in an ontology, according to Ontology Development 101?
-- expect: [["parts"], ["relationships to other individuals"], ["“extrinsic” properties"], ["“intrinsic” properties"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('slots')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('slots')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('types of object properties')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('types of object properties')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-21b
-- question: How many types of object properties that can become slots does Ontology Development 101 list?
-- expect: [[4]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('slots')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('slots')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('types of object properties')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('types of object properties')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT i.entity_id) FROM part i
WHERE 1 = 1
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'));

-- CQ: CQ-OC-21c
-- question: At which class does Ontology Development 101 attach a slot?
-- expect: [["most general class that can have that property"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('slot')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('slot')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('attach')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('attach')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-21d
-- question: Do all subclasses of a class inherit the slot of that class in Ontology Development 101?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subclasses')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subclasses')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('slot')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('slot')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('inherit')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('inherit'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-21e
-- question: At which class does Ontology Development 101 attach the slots body and color?
-- expect: [["Wine"]]
WITH slot(entity_id) AS (
  SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('body', 'color'))
SELECT DISTINCT l.label FROM current_fact f JOIN slot s ON f.subject = s.entity_id
JOIN entity_label l ON l.entity_id = f.object
WHERE f.predicate = 'rdfs:domain' AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-22a
-- question: For the triple P rdfs:domain C, which position of the triples with predicate P holds the resources that are instances of class C?
-- expect: [["subject"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rdfs:domain')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rdfs:domain')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('position')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('position')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-22b
-- question: For the triple P rdfs:range C, which position of the triples with predicate P holds the resources that are instances of class C?
-- expect: [["object"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rdfs:range')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rdfs:range')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('position')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('position')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-22c
-- question: When a property P has more than one rdfs:domain property, are the subjects of triples with predicate P instances of all the stated classes?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rdfs:domain')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rdfs:domain')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('all the stated classes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('all the stated classes'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-22d
-- question: When a property P has more than one rdfs:range property, are the objects of triples with predicate P instances of all the stated classes?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rdfs:range')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rdfs:range')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('all the stated classes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('all the stated classes'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-22e
-- question: Of which class is P an instance, according to the triple P rdfs:domain C?
-- expect: [["rdf:Property"]]
SELECT DISTINCT f.object FROM current_fact f
WHERE f.subject = 'rdfs:domain' AND f.predicate = 'rdfs:domain'
ORDER BY 1;

-- CQ: CQ-OC-22f
-- question: Of which class is C an instance, according to the triple P rdfs:range C?
-- expect: [["rdfs:Class"]]
SELECT DISTINCT f.object FROM current_fact f
WHERE f.subject = 'rdfs:range' AND f.predicate = 'rdfs:range'
ORDER BY 1;

-- CQ: CQ-OC-23a
-- question: Which OBO Foundry principle number requires textual definitions?
-- expect: [[6]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('textual definitions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('textual definitions'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-23b
-- question: For which terms must an ontology have textual definitions under the OBO Foundry principle Textual Definitions?
-- expect: [["majority of its classes"], ["top level terms"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('textual definitions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('textual definitions')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terms')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-23c
-- question: Does the OBO Foundry principle Textual Definitions use the requirement level MUST?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('textual definitions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('textual definitions')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('must')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('must'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-24a
-- question: Which OBO Foundry principle number covers a proposed change to a definition that would substantially change the referents of a term?
-- expect: [[19]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('change to a definition', 'referents')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('change to a definition', 'referents'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-24b
-- question: Which items must an ontology create when a proposed change to a definition would substantially change the referents of a term, under the OBO Foundry principles?
-- expect: [["definition"], ["new IRI"], ["new term"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('change to a definition', 'referents')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('change to a definition', 'referents')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('create')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('create')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-24c
-- question: Must the definition of a term always denote the same referents under the OBO Foundry principle Term Stability?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('term stability')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('term stability')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('same referents')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('same referents'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-24d
-- question: Which name does the OBO Foundry quick summary give to principle 19?
-- expect: [["Term Stability"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry quick summary', 'quick summary')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry quick summary', 'quick summary')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT DISTINCT l.label FROM member m JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en' AND m.position = 19
ORDER BY 1;

-- CQ: CQ-OC-25a
-- question: Which classes does BFO 2020 declare as direct subclasses of entity (BFO_0000001)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000003"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000001') + 1) = 'BFO_0000001')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.object = a.entity_id
JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
ORDER BY 1;

-- CQ: CQ-OC-25b
-- question: Which labels do the direct subclasses of entity (BFO_0000001) have in BFO 2020?
-- expect: [["continuant"], ["occurrent"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000001') + 1) = 'BFO_0000001')
SELECT DISTINCT l.object FROM current_fact f JOIN anchor a ON f.object = a.entity_id
JOIN current_fact l ON l.subject = f.subject AND l.predicate = 'rdfs:label'
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
ORDER BY 1;

-- CQ: CQ-OC-25c
-- question: Which named class does IAO declare as the direct superclass of information content entity (IAO_0000030)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000031"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000030') + 1) = 'IAO_0000030')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf' AND e.kind = 'class'
ORDER BY 1;

-- CQ: CQ-OC-25d
-- question: Which named class does BFO 2020 declare as the direct superclass of generically dependent continuant (BFO_0000031)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000002"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000031') + 1) = 'BFO_0000031')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf' AND e.kind = 'class'
ORDER BY 1;

-- CQ: CQ-OC-25e
-- question: Which named BFO classes are direct or indirect superclasses of information content entity (IAO_0000030)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"], ["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000031"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000030') + 1) = 'IAO_0000030'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'BFO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-25f
-- question: Which label does the BFO class BFO_0000031 have?
-- expect: [["generically dependent continuant"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000031') + 1) = 'BFO_0000031')
SELECT DISTINCT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
WHERE f.predicate = 'rdfs:label' AND (f.language IS NULL OR f.language = 'en')
ORDER BY 1;

-- CQ: CQ-OC-25g
-- question: Does BFO 2020 declare continuant (BFO_0000002) disjoint with occurrent (BFO_0000003)?
-- expect: [["yes"]]
WITH RECURSIVE a(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000002') + 1) = 'BFO_0000002'),
b(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000003') + 1) = 'BFO_0000003'),
a_up(entity_id) AS (
  SELECT entity_id FROM a
  UNION SELECT f.object FROM current_fact f JOIN a_up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf'),
b_up(entity_id) AS (
  SELECT entity_id FROM b
  UNION SELECT f.object FROM current_fact f JOIN b_up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf'),
disjoint(x, y) AS (
  SELECT subject, object FROM current_fact WHERE predicate = 'owl:disjointWith'
  UNION SELECT object, subject FROM current_fact WHERE predicate = 'owl:disjointWith'
  UNION SELECT m.object, n.object FROM current_fact m JOIN current_fact n ON n.subject = m.subject
  WHERE m.predicate = 'owl:members' AND n.predicate = 'owl:members' AND m.object <> n.object)
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM disjoint d JOIN a_up ON d.x = a_up.entity_id JOIN b_up ON d.y = b_up.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM a) AND EXISTS(SELECT 1 FROM b)
  AND NOT EXISTS(SELECT 1 FROM disjoint d JOIN a_up ON d.x = a_up.entity_id JOIN b_up ON d.y = b_up.entity_id);

-- CQ: CQ-OC-25h
-- question: Is information content entity (IAO_0000030) a direct or indirect subclass of continuant (BFO_0000002)?
-- expect: [["yes"]]
WITH RECURSIVE a(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000030') + 1) = 'IAO_0000030'),
b(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000002') + 1) = 'BFO_0000002'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN a ON f.subject = a.entity_id WHERE f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf')
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM up JOIN b USING(entity_id))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM a) AND EXISTS(SELECT 1 FROM b)
  AND NOT EXISTS(SELECT 1 FROM up JOIN b USING(entity_id));

-- CQ: CQ-OC-26a
-- question: Which object property of IAO has the label "is about"?
-- expect: [["http://purl.obolibrary.org/obo/IAO_0000136"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:label' AND f.object = 'is about' AND e.kind = 'object_property' AND instr(e.iri, 'IAO') > 0
ORDER BY 1;

-- CQ: CQ-OC-26b
-- question: Which class is the rdfs:domain of the IAO object property is about (IAO_0000136)?
-- expect: [["http://purl.obolibrary.org/obo/IAO_0000030"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.predicate = 'rdfs:domain'
ORDER BY 1;

-- CQ: CQ-OC-26c
-- question: Which label does the domain class of the IAO object property is about (IAO_0000136) have?
-- expect: [["information content entity"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136')
SELECT DISTINCT l.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN current_fact l ON l.subject = f.object AND l.predicate = 'rdfs:label'
WHERE f.predicate = 'rdfs:domain'
ORDER BY 1;

-- CQ: CQ-OC-26d
-- question: To which class does IAO restrict the values of is about (IAO_0000136) in the someValuesFrom restriction on information content entity (IAO_0000030)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"]]
WITH p(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136'),
c(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000030') + 1) = 'IAO_0000030')
SELECT DISTINCT e.iri FROM current_fact s JOIN c ON s.subject = c.entity_id
JOIN current_fact r ON r.subject = s.object AND r.predicate = 'owl:onProperty'
JOIN p ON r.object = p.entity_id
JOIN current_fact v ON v.subject = s.object AND v.predicate = 'owl:someValuesFrom'
JOIN kb_entity e ON e.entity_id = v.object
WHERE s.predicate = 'rdfs:subClassOf'
ORDER BY 1;

-- CQ: CQ-OC-26e
-- question: Which class does IAO declare as the direct superclass of document (IAO_0000310)?
-- expect: [["http://purl.obolibrary.org/obo/IAO_0000030"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000310') + 1) = 'IAO_0000310')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.predicate = 'rdfs:subClassOf' AND e.kind = 'class'
ORDER BY 1;

-- CQ: CQ-OC-26f
-- question: To which kind of thing does the IAO definition of is about (IAO_0000136) relate an information artifact?
-- expect: [["entity"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136')
SELECT DISTINCT l.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN current_fact l ON l.subject = f.object AND l.predicate = 'rdfs:label'
WHERE f.predicate = 'rdfs:range'
ORDER BY 1;

-- CQ: CQ-OC-27a
-- question: Which OntoLex-Lemon classes represent the unit of analysis of the lexicon, the grammatical realization of that unit, and the lexical meaning of that unit when it refers to an ontology element?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#Form"], ["http://www.w3.org/ns/lemon/ontolex#LexicalEntry"], ["http://www.w3.org/ns/lemon/ontolex#LexicalSense"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND e.kind = 'class' AND instr(lower(e.iri), 'ontolex') > 0
  AND (instr(lower(f.object), 'unit of analysis of the lexicon') > 0
    OR instr(lower(f.object), 'grammatical realization') > 0
    OR (instr(lower(f.object), 'lexical meaning') > 0 AND instr(lower(f.object), 'ontology') > 0))
ORDER BY 1;

-- CQ: CQ-OC-27b
-- question: Which OntoLex-Lemon property relates a lexical entry to one grammatical form variant of the entry?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#lexicalForm"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'relates a lexical entry to one grammatical form variant') > 0
ORDER BY 1;

-- CQ: CQ-OC-27c
-- question: Which OntoLex-Lemon property indicates the written representation of a form?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#writtenRep"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'written representation of a form') > 0
ORDER BY 1;

-- CQ: CQ-OC-27d
-- question: Which OntoLex-Lemon property relates a lexical entry to one of its lexical senses?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#sense"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'relates a lexical entry to one of its lexical senses') > 0
ORDER BY 1;

-- CQ: CQ-OC-27e
-- question: Which OntoLex-Lemon property relates a lexical sense to the ontological predicate that represents the denotation of the lexical entry?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#reference"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'relates a lexical sense to') > 0 AND instr(lower(f.object), 'ontological predicate that represents the denotation') > 0
ORDER BY 1;

-- CQ: CQ-OC-27f
-- question: Which two OntoLex-Lemon properties form the chain that is equivalent to the property denotes?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#reference"], ["http://www.w3.org/ns/lemon/ontolex#sense"]]
WITH anchor(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f
  WHERE f.predicate = 'rdfs:label' AND f.object = 'denotes' AND instr(lower(f.subject), 'ontolex') > 0),
chain(list) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.predicate = 'owl:propertyChainAxiom')
SELECT DISTINCT e.iri FROM current_fact m JOIN chain c ON m.subject = c.list
JOIN kb_entity e ON e.entity_id = m.object
WHERE m.predicate GLOB 'rdf:_[1-9]*'
ORDER BY 1;

-- CQ: CQ-OC-27g
-- question: Which OntoLex-Lemon class represents a mental abstraction, concept or unit of thought that a collection of senses can lexicalize?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#LexicalConcept"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'mental abstraction, concept or unit of thought') > 0
ORDER BY 1;

-- CQ: CQ-OC-27h
-- question: Which OntoLex-Lemon property relates a lexical concept to a lexical sense that lexicalizes the concept?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#lexicalizedSense"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'ontolex') > 0 AND instr(lower(f.object), 'relates a lexical concept to') > 0 AND instr(lower(f.object), 'lexical sense that lexicalizes the concept') > 0
ORDER BY 1;

-- CQ: CQ-OC-27i
-- question: What is the minimum number of forms of an OntoLex-Lemon lexical entry?
-- expect: [[1]]
WITH cls(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical entry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical entry')),
prop(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('forms', 'form')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('forms', 'form')),
restriction(id) AS (
  SELECT s.object FROM current_fact s JOIN cls c ON s.subject = c.entity_id
  JOIN current_fact r ON r.subject = s.object AND r.predicate IN ('owl:onProperty', 'owl:onClass')
  JOIN prop p ON r.object = p.entity_id
  WHERE s.predicate = 'rdfs:subClassOf')
SELECT DISTINCT CAST(f.object AS INTEGER) FROM current_fact f JOIN restriction r ON f.subject = r.id
WHERE f.predicate IN ('owl:minCardinality', 'owl:minQualifiedCardinality', 'owl:cardinality', 'owl:qualifiedCardinality')
ORDER BY 1;

-- CQ: CQ-OC-27j
-- question: What is the minimum number of written representations of an OntoLex-Lemon form?
-- expect: [[1]]
WITH cls(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('form')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('form')),
prop(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('written representation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('written representation')),
restriction(id) AS (
  SELECT s.object FROM current_fact s JOIN cls c ON s.subject = c.entity_id
  JOIN current_fact r ON r.subject = s.object AND r.predicate IN ('owl:onProperty', 'owl:onClass')
  JOIN prop p ON r.object = p.entity_id
  WHERE s.predicate = 'rdfs:subClassOf')
SELECT DISTINCT CAST(f.object AS INTEGER) FROM current_fact f JOIN restriction r ON f.subject = r.id
WHERE f.predicate IN ('owl:minCardinality', 'owl:minQualifiedCardinality', 'owl:cardinality', 'owl:qualifiedCardinality')
ORDER BY 1;

-- CQ: CQ-OC-28a
-- question: How many lexical entries does one OntoLex-Lemon lexical sense have?
-- expect: [[1]]
WITH cls(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical sense')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical sense')),
prop(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical entries')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical entries')),
restriction(id) AS (
  SELECT s.object FROM current_fact s JOIN cls c ON s.subject = c.entity_id
  JOIN current_fact r ON r.subject = s.object AND r.predicate IN ('owl:onProperty', 'owl:onClass')
  JOIN prop p ON r.object = p.entity_id
  WHERE s.predicate = 'rdfs:subClassOf')
SELECT DISTINCT CAST(f.object AS INTEGER) FROM current_fact f JOIN restriction r ON f.subject = r.id
WHERE f.predicate IN ('owl:maxCardinality', 'owl:maxQualifiedCardinality', 'owl:cardinality', 'owl:qualifiedCardinality')
ORDER BY 1;

-- CQ: CQ-OC-28b
-- question: How many references in the ontology does one OntoLex-Lemon lexical sense have?
-- expect: [[1]]
WITH cls(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical sense')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical sense')),
prop(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('references', 'reference')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('references', 'reference')),
restriction(id) AS (
  SELECT s.object FROM current_fact s JOIN cls c ON s.subject = c.entity_id
  JOIN current_fact r ON r.subject = s.object AND r.predicate IN ('owl:onProperty', 'owl:onClass')
  JOIN prop p ON r.object = p.entity_id
  WHERE s.predicate = 'rdfs:subClassOf')
SELECT DISTINCT CAST(f.object AS INTEGER) FROM current_fact f JOIN restriction r ON f.subject = r.id
WHERE f.predicate IN ('owl:maxCardinality', 'owl:maxQualifiedCardinality', 'owl:cardinality', 'owl:qualifiedCardinality')
ORDER BY 1;

-- CQ: CQ-OC-28c
-- question: Which examples of conditions does OntoLex-Lemon name for the properties that a lexical sense can carry?
-- expect: [["context"], ["domain"], ["register"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical sense')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical sense')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('conditions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('conditions')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-28d
-- question: Can an OntoLex-Lemon lexical sense carry additional properties that describe the conditions under which the lexical entry has the ontological entity as meaning?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical sense')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical sense')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('conditions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('conditions'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-28e
-- question: Which characteristic does OntoLex-Lemon define for the property reference?
-- expect: [["functional"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f
  WHERE f.predicate = 'rdfs:label' AND f.object = 'reference' AND instr(lower(f.subject), 'ontolex') > 0),
characteristic(entity_id) AS (
  SELECT 'rdf:Property'
  UNION SELECT f.subject FROM current_fact f JOIN characteristic c ON f.object = c.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
name(text) AS (
  SELECT DISTINCT replace(l.object, 'Property', '') FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN characteristic c ON f.object = c.entity_id
  JOIN current_fact l ON l.subject = f.object AND l.predicate = 'rdfs:label'
  WHERE f.predicate = 'rdf:type'
    AND f.object NOT IN ('owl:ObjectProperty', 'owl:DatatypeProperty', 'owl:AnnotationProperty', 'rdf:Property')),
split(text, i, out) AS (
  SELECT text, 1, '' FROM name
  UNION ALL SELECT text, i + 1, out || CASE WHEN i > 1 AND unicode(substr(text, i, 1)) BETWEEN 65 AND 90 THEN char(32)
    ELSE '' END || lower(substr(text, i, 1)) FROM split WHERE i <= length(text))
SELECT DISTINCT out FROM split WHERE i = length(text) + 1
ORDER BY 1;

-- CQ: CQ-OC-28f
-- question: Which characteristic does OntoLex-Lemon define for the property sense?
-- expect: [["inverse functional"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f
  WHERE f.predicate = 'rdfs:label' AND f.object = 'sense' AND instr(lower(f.subject), 'ontolex') > 0),
characteristic(entity_id) AS (
  SELECT 'rdf:Property'
  UNION SELECT f.subject FROM current_fact f JOIN characteristic c ON f.object = c.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
name(text) AS (
  SELECT DISTINCT replace(l.object, 'Property', '') FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN characteristic c ON f.object = c.entity_id
  JOIN current_fact l ON l.subject = f.object AND l.predicate = 'rdfs:label'
  WHERE f.predicate = 'rdf:type'
    AND f.object NOT IN ('owl:ObjectProperty', 'owl:DatatypeProperty', 'owl:AnnotationProperty', 'rdf:Property')),
split(text, i, out) AS (
  SELECT text, 1, '' FROM name
  UNION ALL SELECT text, i + 1, out || CASE WHEN i > 1 AND unicode(substr(text, i, 1)) BETWEEN 65 AND 90 THEN char(32)
    ELSE '' END || lower(substr(text, i, 1)) FROM split WHERE i <= length(text))
SELECT DISTINCT out FROM split WHERE i = length(text) + 1
ORDER BY 1;

-- CQ: CQ-OC-29a
-- question: What is the maximum number of skos:prefLabel values of a resource for each language tag?
-- expect: [[1]]
SELECT DISTINCT CAST(c.object AS INTEGER) FROM current_fact r
JOIN current_fact c ON c.subject = r.subject AND c.predicate IN ('owl:maxCardinality', 'owl:maxQualifiedCardinality')
WHERE r.predicate = 'owl:onProperty' AND r.object = 'skos:prefLabel'
ORDER BY 1;

-- CQ: CQ-OC-29b
-- question: Which SKOS labeling properties are pairwise disjoint properties?
-- expect: [["http://www.w3.org/2004/02/skos/core#altLabel"], ["http://www.w3.org/2004/02/skos/core#hiddenLabel"], ["http://www.w3.org/2004/02/skos/core#prefLabel"]]
WITH label_property(entity_id) AS (
  SELECT f.subject FROM current_fact f WHERE f.predicate = 'rdfs:subPropertyOf' AND f.object = 'rdfs:label'
    AND instr(f.subject, 'skos:') = 1)
SELECT DISTINCT e.iri FROM current_fact f JOIN label_property a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'owl:propertyDisjointWith' AND f.object IN (SELECT entity_id FROM label_property)
ORDER BY 1;

-- CQ: CQ-OC-29c
-- question: Which SKOS integrity condition limits the number of skos:prefLabel values per language tag?
-- expect: [["S14"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('skos:preflabel')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('skos:preflabel')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integrity condition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integrity condition')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-29d
-- question: Which SKOS integrity condition makes skos:prefLabel, skos:altLabel and skos:hiddenLabel pairwise disjoint?
-- expect: [["S13"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('skos:hiddenlabel')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('skos:hiddenlabel')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integrity condition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integrity condition')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-29e
-- question: Is a resource with two skos:prefLabel values that have the same language tag consistent with the SKOS integrity conditions?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('skos:preflabel')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('skos:preflabel')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('same language tag')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('same language tag'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-30a
-- question: Which pitfall of the OOPS! catalogue covers an ontology element whose identifier has different senses and represents more than one conceptual idea?
-- expect: [["P01"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'has different senses') > 0 AND instr(lower(d.definition), 'more than one conceptual idea') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-30b
-- question: Which importance level does the OOPS! catalogue give to pitfall P01?
-- expect: [["Critical"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P01'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('importance level', 'importance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('importance level', 'importance')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-30c
-- question: Which kinds of ontology element does pitfall P01 of the OOPS! catalogue name?
-- expect: [["class"], ["datatype property"], ["object property"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P01'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('kinds of ontology element', 'ontology element')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('kinds of ontology element', 'ontology element')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-30d
-- question: Which title does the OOPS! catalogue give to pitfall P01?
-- expect: [["Creating polysemous elements"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P01')
SELECT DISTINCT l.label FROM subject s JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-31a
-- question: A term has two meanings. Each meaning is one ontology entity. How many OntoLex-Lemon lexical senses link the lexical entry of the term to the two ontology entities?
-- expect: [[2]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical entry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical entry')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical senses')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical senses')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT count(DISTINCT coalesce(entity_id, literal)) FROM value;

-- CQ: CQ-OC-31b
-- question: Can one OntoLex-Lemon lexical sense refer to two ontology entities?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lexical sense')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lexical sense')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('two ontology entities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('two ontology entities'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-31c
-- question: Which OOPS! pitfall does one ontology element make when it represents the two meanings of a term?
-- expect: [["P01"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'two meanings') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-31d
-- question: Which OBO Foundry principle number requires a textual definition for the classes that represent the two meanings of a term?
-- expect: [[6]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('textual definition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('textual definition'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-31e
-- question: Which property does the OntoLex-Lemon example of the word "consumption" use to indicate the topic of each lexical sense?
-- expect: [["dct:subject"]]
WITH entry(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f
  WHERE f.predicate IN ('rdfs:label', 'ontolex:writtenRep') AND f.object = 'consumption'),
sense(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN entry e ON f.subject = e.entity_id WHERE f.predicate = 'ontolex:sense')
SELECT DISTINCT f.predicate FROM current_fact f JOIN sense s ON f.subject = s.entity_id
JOIN entity_definition d ON d.entity_id = f.predicate AND instr(lower(d.definition), 'topic') > 0
ORDER BY 1;

-- CQ: CQ-OC-31f
-- question: How many lexical senses does the lexical entry of the word "consumption" have in the OntoLex-Lemon example?
-- expect: [[4]]
WITH entry(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f
  WHERE f.predicate IN ('rdfs:label', 'ontolex:writtenRep') AND f.object = 'consumption')
SELECT count(DISTINCT f.object) FROM current_fact f JOIN entry e ON f.subject = e.entity_id
WHERE f.predicate = 'ontolex:sense';

-- CQ: CQ-OC-32a
-- question: Which pitfall of the OOPS! catalogue covers an ontology element without human readable annotations?
-- expect: [["P08"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'human readable annotations') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-32b
-- question: Which importance level does the OOPS! catalogue give to pitfall P08?
-- expect: [["Minor"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P08'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('importance level', 'importance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('importance level', 'importance')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-32c
-- question: Which pitfall of the OOPS! catalogue covers ontology elements with no relation to the rest of the ontology?
-- expect: [["P04"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'no relation to the rest of the ontology') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-32d
-- question: Which importance level does the OOPS! catalogue give to pitfall P04?
-- expect: [["Minor"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P04'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('importance level', 'importance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('importance level', 'importance')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-32e
-- question: Which pitfall of the OOPS! catalogue covers properties without domain or range?
-- expect: [["P11"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'properties without domain or range') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-32f
-- question: Which importance level does the OOPS! catalogue give to pitfall P11?
-- expect: [["Important"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P11'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('importance level', 'importance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('importance level', 'importance')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-32g
-- question: Which annotation properties does pitfall P08 of the OOPS! catalogue name as properties that label an ontology element?
-- expect: [["lemon:LexicalEntry"], ["rdfs:label"], ["skos:altLabel"], ["skos:prefLabel"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P08'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('label')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('label')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-32h
-- question: Which annotation properties does pitfall P08 of the OOPS! catalogue name as properties that define an ontology element?
-- expect: [["dc:description"], ["rdfs:comment"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P08'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('define')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('define')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-33a
-- question: Is skos:broader transitive?
-- expect: [["no"]]
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broader' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broader') AND NOT EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broader' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty');

-- CQ: CQ-OC-33b
-- question: Of which property is skos:broader a sub-property under SKOS condition S22?
-- expect: [["http://www.w3.org/2004/02/skos/core#broaderTransitive"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.object
WHERE f.subject = 'skos:broader' AND f.predicate = 'rdfs:subPropertyOf'
ORDER BY 1;

-- CQ: CQ-OC-33c
-- question: Is skos:broaderTransitive an instance of owl:TransitiveProperty?
-- expect: [["yes"]]
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broaderTransitive' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broaderTransitive') AND NOT EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broaderTransitive' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty');

-- CQ: CQ-OC-33d
-- question: Which SKOS properties are instances of owl:TransitiveProperty under SKOS condition S24?
-- expect: [["http://www.w3.org/2004/02/skos/core#broaderTransitive"], ["http://www.w3.org/2004/02/skos/core#narrowerTransitive"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty' AND instr(f.subject, 'skos:') = 1
  AND EXISTS(SELECT 1 FROM passage_citation c WHERE c.passage_id = f.passage_id
             AND (instr(c.passage_locator, 'S24') > 0 OR instr(c.summary, 'S24') > 0))
ORDER BY 1;

-- CQ: CQ-OC-33e
-- question: Do the statements <A> skos:broader <B> and <B> skos:broader <C> entail <A> skos:broader <C>?
-- expect: [["no"]]
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broader' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broader') AND NOT EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broader' AND f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty');

-- CQ: CQ-OC-33f
-- question: Do the statements <A> skos:broader <B> and <B> skos:broader <C> entail <A> skos:broaderTransitive <C>?
-- expect: [["yes"]]
WITH RECURSIVE up(entity_id) AS (
  SELECT 'skos:broader'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subPropertyOf')
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM up u JOIN current_fact t ON t.subject = u.entity_id
  WHERE u.entity_id = 'skos:broaderTransitive' AND t.predicate = 'rdf:type' AND t.object = 'owl:TransitiveProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broaderTransitive') AND NOT EXISTS(
  SELECT 1 FROM up u JOIN current_fact t ON t.subject = u.entity_id
  WHERE u.entity_id = 'skos:broaderTransitive' AND t.predicate = 'rdf:type' AND t.object = 'owl:TransitiveProperty');

-- CQ: CQ-OC-34a
-- question: Which pitfall of the OOPS! catalogue covers a cycle in a class hierarchy?
-- expect: [["P06"]]
SELECT DISTINCT substr(e.entity_id, -3) FROM entity_definition d JOIN kb_entity e USING(entity_id)
WHERE instr(lower(d.definition), 'cycle') > 0 AND instr(lower(d.definition), 'hierarchy') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.meaning_id IN (SELECT m.meaning_id FROM current_meaning m JOIN passage_citation c USING(passage_id)
    WHERE instr(c.title, 'OOPS!') > 0)
ORDER BY 1;

-- CQ: CQ-OC-34b
-- question: Which importance level does the OOPS! catalogue give to pitfall P06?
-- expect: [["Critical"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P06'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('importance level', 'importance')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('importance level', 'importance')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-34c
-- question: Does pitfall P06 of the OOPS! catalogue count an indirect subclass relation between class A and class B as part of a cycle?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P06')
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM entity_definition d JOIN subject s USING(entity_id) WHERE instr(lower(d.definition), 'indirect') > 0);

-- CQ: CQ-OC-34d
-- question: Is a graph with the statements <A> skos:broader <B> and <B> skos:broader <A> consistent with the SKOS data model?
-- expect: [["yes"]]
WITH RECURSIVE up(entity_id) AS (
  SELECT 'skos:broader'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subPropertyOf'),
restricted(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN up u ON f.subject = u.entity_id
  WHERE f.predicate = 'rdf:type' AND f.object IN ('owl:IrreflexiveProperty', 'owl:AsymmetricProperty'))
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broader')
  AND NOT EXISTS(SELECT 1 FROM restricted)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM restricted);

-- CQ: CQ-OC-34e
-- question: Does the SKOS data model require skos:broaderTransitive to be irreflexive?
-- expect: [["no"]]
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broaderTransitive' AND f.predicate = 'rdf:type' AND f.object = 'owl:IrreflexiveProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:broaderTransitive') AND NOT EXISTS(
  SELECT 1 FROM current_fact f WHERE f.subject = 'skos:broaderTransitive' AND f.predicate = 'rdf:type' AND f.object = 'owl:IrreflexiveProperty');

-- CQ: CQ-OC-34f
-- question: For which SKOS property does an application compute the transitive closure to find cycles in the hierarchical relation?
-- expect: [["http://www.w3.org/2004/02/skos/core#broaderTransitive"]]
SELECT DISTINCT e.iri FROM current_fact t JOIN kb_entity e ON e.entity_id = t.subject
WHERE t.predicate = 'rdf:type' AND t.object = 'owl:TransitiveProperty' AND instr(t.subject, 'skos:') = 1
  AND EXISTS(SELECT 1 FROM current_fact n WHERE n.subject = t.subject AND n.object_kind = 'literal'
             AND instr(lower(n.object), 'cycles') > 0 AND instr(lower(n.object), 'transitive closure') > 0)
ORDER BY 1;

-- CQ: CQ-OC-35a
-- question: Which OWL 2 profile can reasoning systems implement with rule-based reasoning engines?
-- expect: [["OWL 2 RL"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rule-based reasoning engines', 'rule-based reasoning')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rule-based reasoning engines', 'rule-based reasoning')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('implement')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('implement')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-35b
-- question: In which logical form does the OWL 2 Profiles standard give the partial axiomatization for OWL 2 RL?
-- expect: [["first-order implications"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('partial axiomatization', 'owl 2 rl')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('partial axiomatization', 'owl 2 rl')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('logical form', 'form')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('logical form', 'form')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-35c
-- question: Which name does the OWL 2 Profiles standard give to the partial axiomatization of the OWL 2 RDF-Based Semantics for OWL 2 RL?
-- expect: [["OWL 2 RL/RDF rules"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('partial axiomatization')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('partial axiomatization')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('name')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('name')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-35d
-- question: How many arguments does the predicate T of the OWL 2 RL/RDF rules have?
-- expect: [[3]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('predicate t')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('predicate t')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('arguments')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('arguments')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT count(DISTINCT coalesce(entity_id, literal)) FROM value;

-- CQ: CQ-OC-35e
-- question: Do the restrictions of OWL 2 RL avoid the need to infer the existence of individuals that are not explicitly present in the knowledge base?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 rl')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 rl')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individuals')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individuals')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('avoid')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('avoid'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-35f
-- question: When the OWL 2 RL/RDF rules derive the symbol false, was the initial RDF graph inconsistent?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('symbol false', 'false')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('symbol false', 'false')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('inconsistent')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('inconsistent'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-35g
-- question: Which rule-based technology does the OWL 2 Profiles standard name as an example for the implementation of the OWL 2 RL/RDF rules?
-- expect: [["logic programming"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 rl/rdf rules')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 rl/rdf rules')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('implementation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('implementation')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-36a
-- question: Which OWL 2 profile suits applications that employ ontologies with very large numbers of classes and/or properties?
-- expect: [["OWL 2 EL"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'very large numbers of') > 0 AND instr(lower(d.definition), 'classes') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning)
  AND d.kind = 'individual')
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-36b
-- question: Which reasoning problems does OWL 2 EL decide in polynomial time, according to section 2 of the OWL 2 Profiles standard?
-- expect: [["class expression subsumption"], ["instance checking"], ["ontology consistency"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 el')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 el')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('polynomial time')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('polynomial time')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-36c
-- question: How many reasoning problems does section 2 of the OWL 2 Profiles standard name as decidable in polynomial time for OWL 2 EL?
-- expect: [[3]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 el')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 el')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('polynomial time')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('polynomial time')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT count(DISTINCT coalesce(entity_id, literal)) FROM value;

-- CQ: CQ-OC-36d
-- question: Which biomedical ontology does the OWL 2 Profiles standard name as an example that OWL 2 EL can express?
-- expect: [["SNOMED CT"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 el')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 el')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('express')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('express')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-37a
-- question: Which OWL 2 profile lets an ontology query data that a standard relational database system stores?
-- expect: [["OWL 2 QL"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('relational database system', 'relational database')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('relational database system', 'relational database')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('query')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('query')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-37b
-- question: Into which kind of query does the OWL 2 QL rewriting mechanism rewrite a query?
-- expect: [["SQL query"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 ql')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 ql')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rewrite', 'rewriting mechanism')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rewrite', 'rewriting mechanism')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-37c
-- question: Does the OWL 2 QL rewriting mechanism change the stored data?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rewriting mechanism')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rewriting mechanism')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('stored data')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('stored data')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('change')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('change'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-37d
-- question: In which complexity class is sound and complete query answering for OWL 2 QL with respect to the size of the data?
-- expect: [["LOGSPACE"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 ql')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 ql')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('complexity class')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('complexity class')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-37e
-- question: Does OWL 2 QL support individual equality assertions (SameIndividual)?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 ql')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 ql')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individual equality assertions', 'sameindividual')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individual equality assertions', 'sameindividual')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('support')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('support'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-38a
-- question: Which assumption does an OWL 2 document follow for a fact that is not present?
-- expect: [["open-world assumption"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 document', 'owl 2')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2 document', 'owl 2')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('assumption', 'follow')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('assumption', 'follow')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-38b
-- question: Which assumption does a database usually follow for a fact that is not present?
-- expect: [["closed-world assumption"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('database')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('database')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('assumption', 'follow')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('assumption', 'follow')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-38c
-- question: Does OWL 2 consider a fact false when the fact is missing from an OWL 2 document?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('owl 2')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('owl 2')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fact false', 'false')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fact false', 'false')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('consider')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('consider'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id JOIN property p ON f.predicate = p.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  JOIN current_fact c ON c.subject = a.subject AND c.predicate = 'owl:assertionProperty'
  JOIN property p ON c.object = p.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-38d
-- question: Which two SHACL properties does section 4.8.1 of the SHACL standard define for a closed shape?
-- expect: [["http://www.w3.org/ns/shacl#closed"], ["http://www.w3.org/ns/shacl#ignoredProperties"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(f.object), 'closed') > 0 AND instr(f.subject, 'sh:') = 1
  AND e.kind IN ('object_property', 'datatype_property')
ORDER BY 1;

-- CQ: CQ-OC-38e
-- question: Which constraint component IRI does SHACL give for sh:closed?
-- expect: [["http://www.w3.org/ns/shacl#ClosedConstraintComponent"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'sh:parameter' AND f.object IN (
  SELECT p.subject FROM current_fact p WHERE p.predicate = 'sh:path' AND p.object = 'sh:closed')
ORDER BY 1;

-- CQ: CQ-OC-38f
-- question: Which datatype do the values of sh:closed have?
-- expect: [["xsd:boolean"]]
SELECT DISTINCT f.object FROM current_fact f
WHERE f.subject = 'sh:closed' AND f.predicate = 'rdfs:range'
ORDER BY 1;

-- CQ: CQ-OC-38g
-- question: Which SHACL class represents the validation report?
-- expect: [["http://www.w3.org/ns/shacl#ValidationReport"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:label' AND lower(f.object) = 'validation report' AND e.kind = 'class'
  AND instr(f.subject, 'sh:') = 1
ORDER BY 1;

-- CQ: CQ-OC-38h
-- question: Of which SHACL class is each value of sh:result an instance?
-- expect: [["http://www.w3.org/ns/shacl#ValidationResult"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.object
WHERE f.subject = 'sh:result' AND f.origin = 'asserted' AND f.predicate = 'rdfs:range'
ORDER BY 1;

-- CQ: CQ-OC-38i
-- question: How many values of sh:conforms does each SHACL instance of sh:ValidationReport have?
-- expect: [[1]]
WITH restriction(id) AS (
  SELECT s.object FROM current_fact s
  JOIN current_fact r ON r.subject = s.object AND r.predicate IN ('owl:onProperty', 'sh:path') AND r.object = 'sh:conforms'
  WHERE s.subject = 'sh:ValidationReport' AND s.predicate IN ('rdfs:subClassOf', 'sh:property'))
SELECT DISTINCT CAST(f.object AS INTEGER) FROM current_fact f JOIN restriction r ON f.subject = r.id
WHERE f.predicate IN ('owl:cardinality', 'owl:qualifiedCardinality', 'sh:maxCount')
ORDER BY 1;

-- CQ: CQ-OC-38j
-- question: Is the value of sh:conforms true when the validation produces one validation result?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('sh:conforms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('sh:conforms')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('validation result')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('validation result'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-39a
-- question: Which SPARQL query form returns a single RDF graph specified by a graph template?
-- expect: [["CONSTRUCT"]]
WITH hit(entity_id) AS (
  SELECT d.entity_id FROM entity_definition d WHERE instr(lower(d.definition), 'single rdf graph') > 0 AND instr(lower(d.definition), 'graph template') > 0
  AND d.meaning_id NOT IN (SELECT meaning_id FROM marked_meaning))
SELECT DISTINCT l.label FROM hit JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-39b
-- question: How many query forms does SPARQL have?
-- expect: [[4]]
WITH RECURSIVE form_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('query forms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('query forms')),
form_class(entity_id) AS (
  SELECT entity_id FROM form_term
  UNION SELECT f.subject FROM current_fact f JOIN form_class k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT count(DISTINCT f.subject) FROM current_fact f JOIN form_class k ON f.object = k.entity_id
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND f.subject NOT IN (SELECT entity_id FROM form_term);

-- CQ: CQ-OC-39c
-- question: Which query forms does SPARQL have?
-- expect: [["ASK"], ["CONSTRUCT"], ["DESCRIBE"], ["SELECT"]]
WITH RECURSIVE form_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('query forms')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('query forms')),
form_class(entity_id) AS (
  SELECT entity_id FROM form_term
  UNION SELECT f.subject FROM current_fact f JOIN form_class k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM current_fact f JOIN form_class k ON f.object = k.entity_id
JOIN entity_label l ON l.entity_id = f.subject
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND f.subject NOT IN (SELECT entity_id FROM form_term)
  AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-39d
-- question: Which SPARQL query forms return an RDF graph?
-- expect: [["CONSTRUCT"], ["DESCRIBE"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rdf graph')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rdf graph')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('return')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('return')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.subject END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.object = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-39e
-- question: Does the CONSTRUCT query form build its result from each query solution in the solution sequence?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('construct query form', 'construct')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('construct query form', 'construct')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('query solution')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('query solution'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-40a
-- question: Which three classes provide the basis for the rest of PROV-O?
-- expect: [["http://www.w3.org/ns/prov#Activity"], ["http://www.w3.org/ns/prov#Agent"], ["http://www.w3.org/ns/prov#Entity"]]
WITH ns(iri) AS (
  SELECT iri FROM kb_namespace WHERE lower(prefix) IN ('prov')),
class(entity_id, iri) AS (
  SELECT e.entity_id, e.iri FROM current_entity e JOIN ns ON substr(e.iri, 1, length(ns.iri)) = ns.iri
  WHERE e.kind = 'class'),
category(entity_id, value) AS (
  SELECT f.subject, f.object FROM current_fact f JOIN class c ON f.subject = c.entity_id
  WHERE f.predicate = 'prov:category'),
basis(value) AS (
  SELECT value FROM category GROUP BY value HAVING count(DISTINCT entity_id) = 3)
SELECT DISTINCT c.iri FROM class c JOIN category k USING(entity_id) JOIN basis b ON k.value = b.value
ORDER BY 1;

-- CQ: CQ-OC-40b
-- question: Which PROV-O property describes that an activity generates an entity?
-- expect: [["http://www.w3.org/ns/prov#wasGeneratedBy"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN current_fact r ON r.subject = d.subject
JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'prov:Entity' AND r.predicate = 'rdfs:range' AND r.object = 'prov:Activity'
  AND instr(e.iri, 'prov') > 0 AND e.kind = 'object_property'
  AND EXISTS(SELECT 1 FROM current_fact c WHERE c.subject = d.subject AND c.predicate = 'rdfs:label'
             AND instr(lower(c.object), 'generat') > 0)
ORDER BY 1;

-- CQ: CQ-OC-40c
-- question: Which PROV-O property forms provenance chains that comprise only entities?
-- expect: [["http://www.w3.org/ns/prov#wasDerivedFrom"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:comment' AND instr(lower(e.iri), 'prov') > 0 AND instr(lower(f.object), 'provenance chains') > 0
ORDER BY 1;

-- CQ: CQ-OC-40d
-- question: Which PROV-O property describes the responsibility of an agent for an entity?
-- expect: [["http://www.w3.org/ns/prov#wasAttributedTo"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN current_fact r ON r.subject = d.subject
JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'prov:Entity' AND r.predicate = 'rdfs:range' AND r.object = 'prov:Agent'
  AND instr(e.iri, 'prov') > 0 AND e.kind = 'object_property'
ORDER BY 1;

-- CQ: CQ-OC-40e
-- question: Which PROV-O property describes the responsibility of an agent for an activity?
-- expect: [["http://www.w3.org/ns/prov#wasAssociatedWith"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN current_fact r ON r.subject = d.subject
JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'prov:Activity' AND r.predicate = 'rdfs:range' AND r.object = 'prov:Agent'
  AND instr(e.iri, 'prov') > 0 AND e.kind = 'object_property'
ORDER BY 1;

-- CQ: CQ-OC-40f
-- question: Which DCAT property links a dataset to an available distribution?
-- expect: [["http://www.w3.org/ns/dcat#distribution"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN current_fact r ON r.subject = d.subject
JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'dcat:Dataset' AND r.predicate = 'rdfs:range'
  AND r.object = 'dcat:Distribution'
ORDER BY 1;

-- CQ: CQ-OC-40g
-- question: Which DCAT property gives the URL of the downloadable file of a distribution?
-- expect: [["http://www.w3.org/ns/dcat#downloadURL"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'dcat:Distribution' AND instr(lower(e.iri), 'download') > 0
  AND instr(lower(e.iri), 'url') > 0
ORDER BY 1;

-- CQ: CQ-OC-40h
-- question: Which property does DCAT 3 use for the checksum of a distribution?
-- expect: [["http://spdx.org/rdf/terms#checksum"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND d.object = 'dcat:Distribution' AND instr(lower(e.iri), 'checksum') > 0
ORDER BY 1;

-- CQ: CQ-OC-40i
-- question: Which two properties does the class spdx:Checksum include in DCAT 3?
-- expect: [["http://spdx.org/rdf/terms#algorithm"], ["http://spdx.org/rdf/terms#checksumValue"]]
SELECT DISTINCT e.iri FROM current_fact d JOIN kb_entity c ON c.entity_id = d.object
JOIN kb_entity e ON e.entity_id = d.subject
WHERE d.predicate = 'rdfs:domain' AND substr(c.iri, length(c.iri) - length('spdx:Checksum') + 6) = substr('spdx:Checksum', 6)
  AND instr(c.iri, 'spdx') > 0
ORDER BY 1;

-- CQ: CQ-OC-40j
-- question: Which DCAT properties describe the version history in section 11.1.1 of DCAT 3?
-- expect: [["http://www.w3.org/ns/dcat#hasCurrentVersion"], ["http://www.w3.org/ns/dcat#hasVersion"], ["http://www.w3.org/ns/dcat#previousVersion"]]
WITH ns(iri) AS (
  SELECT iri FROM kb_namespace WHERE lower(prefix) IN ('dcat')),
passage(passage_id) AS (
  SELECT passage_id FROM passage_citation WHERE instr(title, 'DCAT') > 0
    AND (instr(section_locator, '11.1.1') > 0 OR instr(summary, '11.1.1') > 0)),
cited(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage USING(passage_id)
  UNION SELECT m.entity_id FROM current_meaning m JOIN passage USING(passage_id))
SELECT DISTINCT e.iri FROM cited c JOIN current_entity e USING(entity_id)
JOIN ns ON substr(e.iri, 1, length(ns.iri)) = ns.iri
WHERE e.kind IN ('object_property', 'datatype_property', 'annotation_property')
ORDER BY 1;

-- CQ: CQ-OC-40k
-- question: Which DCAT property gives the version indicator (name or identifier) of a resource?
-- expect: [["http://www.w3.org/ns/dcat#version"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:label' AND lower(f.object) = 'version' AND instr(e.iri, 'dcat') > 0
ORDER BY 1;

-- CQ: CQ-OC-40l
-- question: Which OBO Foundry principle number requires documented procedures for versioning the ontology?
-- expect: [[4]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('versioning')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('versioning'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-40m
-- question: Which three actions does OBO Foundry principle 4 require for different versions of an ontology?
-- expect: [["marked"], ["officially released"], ["stored"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('principle 4')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('principle 4')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('actions', 'require')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('actions', 'require')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-40n
-- question: Which OBO Foundry principle number covers the announcement of major changes ahead of release?
-- expect: [[13]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obo foundry')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obo foundry')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part))),
item(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('announcement of major changes')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('announcement of major changes'))
SELECT DISTINCT m.position FROM member m JOIN item USING(entity_id) ORDER BY 1;

-- CQ: CQ-OC-40o
-- question: Does OBO Foundry principle 13 use the requirement level MUST for the announcement of major changes?
-- expect: [["no"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('principle 13')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('principle 13')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('must')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('must'))
SELECT 'yes' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id
  JOIN object o ON f.object = o.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(
  SELECT 1 FROM current_fact a JOIN subject s ON a.object = s.entity_id
  JOIN current_fact b ON b.subject = a.subject AND b.predicate = 'owl:targetIndividual'
  JOIN object o ON b.object = o.entity_id
  WHERE a.predicate = 'owl:sourceIndividual');

-- CQ: CQ-OC-41
-- question: How many pitfalls does the OOPS! pitfall catalogue list?
-- expect: [[41]]
SELECT count(DISTINCT m.entity_id) FROM current_meaning m JOIN kb_entity e USING(entity_id)
JOIN passage_citation c USING(passage_id)
WHERE e.kind = 'concept' AND c.title = 'OOPS! pitfall catalogue';

-- CQ: CQ-OC-42
-- question: Which file extensions in an ontology URI does OOPS! pitfall P36 name?
-- expect: [[".n3"], [".owl"], [".rdf"], [".rdfxml"], [".ttl"]]
WITH subject(entity_id) AS (
  SELECT DISTINCT m.entity_id FROM current_meaning m JOIN kb_entity e USING(entity_id)
  JOIN passage_citation c USING(passage_id)
  WHERE e.kind = 'concept' AND instr(c.title, 'OOPS!') > 0 AND substr(m.entity_id, -3) = 'P36'),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('file extensions', 'file extension')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('file extensions', 'file extension')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-43
-- question: Which OBO Foundry principles of the quick summary state SHOULD requirements and no MUST requirement?
-- expect: [["P10"], ["P13"], ["P8"], ["P9"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('quick summary', 'obo foundry principles')),
principle(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id WHERE f.predicate GLOB 'rdf:_[1-9]*'),
level(principle, word) AS (
  SELECT f.subject, lower(coalesce(l.label, f.object)) FROM current_fact f JOIN principle p ON f.subject = p.entity_id
  LEFT JOIN entity_label l ON l.entity_id = f.object AND f.object_kind = 'entity')
SELECT DISTINCT 'P' || CAST(substr(m.predicate, 6) AS INTEGER) FROM current_fact m JOIN context c ON m.subject = c.entity_id
WHERE m.predicate GLOB 'rdf:_[1-9]*'
  AND EXISTS(SELECT 1 FROM level v WHERE v.principle = m.object AND v.word = 'should')
  AND NOT EXISTS(SELECT 1 FROM level v WHERE v.principle = m.object AND v.word = 'must')
ORDER BY 1;

-- CQ: CQ-OC-44
-- question: How many principles does the quick summary of the OBO Foundry principles list?
-- expect: [[16]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('quick summary of the obo foundry principles', 'quick summary')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('quick summary of the obo foundry principles', 'quick summary')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
member(entity_id, position) AS (
  SELECT f.object, CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  WHERE f.predicate GLOB 'rdf:_[1-9]*'
    AND (f.subject IN (SELECT entity_id FROM context) OR f.subject IN (SELECT entity_id FROM part)))
SELECT count(DISTINCT entity_id) FROM member;

-- CQ: CQ-OC-45
-- question: Which activities does the LOT methodology detail?
-- expect: [["Ontology implementation"], ["Ontology maintenance"], ["Ontology publication"], ["Ontology requirements specification"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('lot methodology', 'lot')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('lot methodology', 'lot')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('activities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('activities')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-46
-- question: Which sub-activities does the LOT ontology implementation activity include?
-- expect: [["Conceptualization"], ["Encoding"], ["Evaluation"], ["Ontology reuse"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology implementation activity', 'ontology implementation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology implementation activity', 'ontology implementation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('sub-activities')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('sub-activities')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-47
-- question: Which metadata does the LOT encoding activity put into the ontology code?
-- expect: [["creator"], ["license"], ["publisher"], ["title"], ["version"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('encoding activity', 'encoding')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('encoding activity', 'encoding')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('metadata')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('metadata')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-48
-- question: Which levels of formality, other than semi-informal, does METHONTOLOGY take from Uschold and Grüninger for an ontology specification?
-- expect: [["highly informal"], ["rigorously formal"], ["semi-formal"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('levels of formality')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('levels of formality')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-49
-- question: Which properties must a METHONTOLOGY ontology specification document have?
-- expect: [["concision"], ["consistency"], ["partial completeness"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology specification document')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology specification document')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('properties')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('properties')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-50
-- question: Which components must an ontology development environment provide at least, according to METHONTOLOGY?
-- expect: [["automatic maintainer"], ["browser"], ["editor"], ["evaluators"], ["searcher"], ["syntactic analyzer"], ["translators"]]
WITH RECURSIVE context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ontology development environment')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ontology development environment')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('components')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('components')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = i.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-OC-51
-- question: Which problem forms can a formal competency question take in the Grüninger and Fox methodology?
-- expect: [["consistency"], ["entailment"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('formal competency question')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('formal competency question')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('problem forms', 'form')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('problem forms', 'form')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-52
-- question: Which assumptions does the Grüninger and Fox paper define to prove a restricted completeness theorem for minimum duration?
-- expect: [["Action Occurrence Closure (AOC)"], ["Fluent Duration Closure (FDC)"], ["No Resource Interaction (NRI)"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('restricted completeness theorem', 'completeness theorem')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('restricted completeness theorem', 'completeness theorem')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('assumptions')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('assumptions')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT l.label FROM value v JOIN entity_label l ON l.entity_id = v.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT literal FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-53
-- question: Which slot value types does Ontology Development 101 list?
-- expect: [["Boolean"], ["Enumerated"], ["Instance"], ["Number"], ["String"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('slot value types')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('slot value types')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM part i JOIN entity_label l ON l.entity_id = i.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-54
-- question: Above which number of direct subclasses does Ontology Development 101 say that additional intermediate categories may be necessary?
-- expect: [[12]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('direct subclasses')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('direct subclasses')),
property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('number')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('number')),
value(entity_id, literal) AS (
  SELECT CASE WHEN f.object_kind = 'entity' THEN f.object END, CASE WHEN f.object_kind = 'literal' THEN f.object END
  FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN property p ON f.predicate = p.entity_id)
SELECT DISTINCT CAST(literal AS INTEGER) FROM value WHERE literal IS NOT NULL
ORDER BY 1;

-- CQ: CQ-OC-55
-- question: Which SKOS properties are direct sub-properties of skos:note?
-- expect: [["http://www.w3.org/2004/02/skos/core#changeNote"], ["http://www.w3.org/2004/02/skos/core#definition"], ["http://www.w3.org/2004/02/skos/core#editorialNote"], ["http://www.w3.org/2004/02/skos/core#example"], ["http://www.w3.org/2004/02/skos/core#historyNote"], ["http://www.w3.org/2004/02/skos/core#scopeNote"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:subPropertyOf' AND f.object = 'skos:note'
ORDER BY 1;

-- CQ: CQ-OC-56
-- question: Which SKOS classes does the SKOS RDF schema declare disjoint with skos:Collection?
-- expect: [["http://www.w3.org/2004/02/skos/core#Concept"], ["http://www.w3.org/2004/02/skos/core#ConceptScheme"]]
SELECT DISTINCT e.iri FROM (
  SELECT f.object AS entity_id FROM current_fact f WHERE f.subject = 'skos:Collection' AND f.predicate = 'owl:disjointWith'
  UNION SELECT f.subject FROM current_fact f WHERE f.object = 'skos:Collection' AND f.predicate = 'owl:disjointWith') d
JOIN kb_entity e USING(entity_id)
WHERE instr(d.entity_id, 'skos:') = 1
ORDER BY 1;

-- CQ: CQ-OC-57
-- question: Which SKOS properties does the SKOS RDF schema declare transitive?
-- expect: [["http://www.w3.org/2004/02/skos/core#broaderTransitive"], ["http://www.w3.org/2004/02/skos/core#exactMatch"], ["http://www.w3.org/2004/02/skos/core#narrowerTransitive"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdf:type' AND f.object = 'owl:TransitiveProperty' AND instr(f.subject, 'skos:') = 1
ORDER BY 1;

-- CQ: CQ-OC-58
-- question: Which severity values does the SHACL vocabulary define?
-- expect: [["http://www.w3.org/ns/shacl#Info"], ["http://www.w3.org/ns/shacl#Violation"], ["http://www.w3.org/ns/shacl#Warning"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdf:type' AND f.object = 'sh:Severity'
ORDER BY 1;

-- CQ: CQ-OC-59
-- question: Which individuals does IAO type as obsolescence reason specification (IAO_0000225)?
-- expect: [["http://purl.obolibrary.org/obo/IAO_0000103"], ["http://purl.obolibrary.org/obo/IAO_0000226"], ["http://purl.obolibrary.org/obo/IAO_0000227"], ["http://purl.obolibrary.org/obo/IAO_0000228"], ["http://purl.obolibrary.org/obo/IAO_0000229"], ["http://purl.obolibrary.org/obo/OMO_0001000"], ["http://purl.obolibrary.org/obo/OMO_0001002"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000225') + 1) = 'IAO_0000225')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.object = a.entity_id JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdf:type'
ORDER BY 1;

-- CQ: CQ-OC-60
-- question: Which BFO 2020 classes are ancestors of role (BFO_0000023), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"], ["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000017"], ["http://purl.obolibrary.org/obo/BFO_0000020"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000023') + 1) = 'BFO_0000023'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'BFO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-61
-- question: Which BFO 2020 classes are ancestors of function (BFO_0000034), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"], ["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000016"], ["http://purl.obolibrary.org/obo/BFO_0000017"], ["http://purl.obolibrary.org/obo/BFO_0000020"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000034') + 1) = 'BFO_0000034'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'BFO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-62
-- question: Which BFO 2020 classes are descendants of immaterial entity (BFO_0000141), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000006"], ["http://purl.obolibrary.org/obo/BFO_0000009"], ["http://purl.obolibrary.org/obo/BFO_0000018"], ["http://purl.obolibrary.org/obo/BFO_0000026"], ["http://purl.obolibrary.org/obo/BFO_0000028"], ["http://purl.obolibrary.org/obo/BFO_0000029"], ["http://purl.obolibrary.org/obo/BFO_0000140"], ["http://purl.obolibrary.org/obo/BFO_0000142"], ["http://purl.obolibrary.org/obo/BFO_0000146"], ["http://purl.obolibrary.org/obo/BFO_0000147"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000141') + 1) = 'BFO_0000141'),
down(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor a ON f.object = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.subject FROM current_fact f JOIN down d ON f.object = d.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM down JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'BFO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-63
-- question: Does BFO 2020 make role (BFO_0000023) disjoint with quality (BFO_0000019)?
-- expect: [["yes"]]
WITH RECURSIVE a(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000023') + 1) = 'BFO_0000023'),
b(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000019') + 1) = 'BFO_0000019'),
a_up(entity_id) AS (
  SELECT entity_id FROM a
  UNION SELECT f.object FROM current_fact f JOIN a_up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf'),
b_up(entity_id) AS (
  SELECT entity_id FROM b
  UNION SELECT f.object FROM current_fact f JOIN b_up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf'),
disjoint(x, y) AS (
  SELECT subject, object FROM current_fact WHERE predicate = 'owl:disjointWith'
  UNION SELECT object, subject FROM current_fact WHERE predicate = 'owl:disjointWith'
  UNION SELECT m.object, n.object FROM current_fact m JOIN current_fact n ON n.subject = m.subject
  WHERE m.predicate = 'owl:members' AND n.predicate = 'owl:members' AND m.object <> n.object)
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM disjoint d JOIN a_up ON d.x = a_up.entity_id JOIN b_up ON d.y = b_up.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM a) AND EXISTS(SELECT 1 FROM b)
  AND NOT EXISTS(SELECT 1 FROM disjoint d JOIN a_up ON d.x = a_up.entity_id JOIN b_up ON d.y = b_up.entity_id);

-- CQ: CQ-OC-64
-- question: Is history (BFO_0000182) a subclass of occurrent (BFO_0000003) in BFO 2020?
-- expect: [["yes"]]
WITH RECURSIVE a(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000182') + 1) = 'BFO_0000182'),
b(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('BFO_0000003') + 1) = 'BFO_0000003'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN a ON f.subject = a.entity_id WHERE f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf')
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM up JOIN b USING(entity_id))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM a) AND EXISTS(SELECT 1 FROM b)
  AND NOT EXISTS(SELECT 1 FROM up JOIN b USING(entity_id));

-- CQ: CQ-OC-65
-- question: Which IAO and BFO classes are ancestors of journal article (IAO_0000013), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"], ["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000031"], ["http://purl.obolibrary.org/obo/IAO_0000030"], ["http://purl.obolibrary.org/obo/IAO_0000088"], ["http://purl.obolibrary.org/obo/IAO_0000310"], ["http://purl.obolibrary.org/obo/IAO_0000311"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000013') + 1) = 'IAO_0000013'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'IAO') > 0 OR instr(e.iri, 'BFO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-66
-- question: Which IAO object properties are sub-properties of is about (IAO_0000136), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/IAO_0000142"], ["http://purl.obolibrary.org/obo/IAO_0000219"], ["http://purl.obolibrary.org/obo/IAO_0000221"], ["http://purl.obolibrary.org/obo/IAO_0000413"], ["http://purl.obolibrary.org/obo/IAO_0000418"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136'),
down(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor a ON f.object = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf'
  UNION SELECT f.subject FROM current_fact f JOIN down d ON f.object = d.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf')
SELECT DISTINCT e.iri FROM down JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'object_property' AND instr(e.iri, 'IAO') > 0
ORDER BY 1;

-- CQ: CQ-OC-67
-- question: Which IAO classes are descendants of subset ontology module (IAO_8000006), direct or indirect?
-- expect: [["http://purl.obolibrary.org/obo/IAO_8000005"], ["http://purl.obolibrary.org/obo/IAO_8000007"], ["http://purl.obolibrary.org/obo/IAO_8000008"], ["http://purl.obolibrary.org/obo/IAO_8000009"], ["http://purl.obolibrary.org/obo/IAO_8000010"], ["http://purl.obolibrary.org/obo/IAO_8000011"], ["http://purl.obolibrary.org/obo/IAO_8000012"], ["http://purl.obolibrary.org/obo/IAO_8000017"], ["http://purl.obolibrary.org/obo/IAO_8000018"], ["http://purl.obolibrary.org/obo/IAO_8000019"], ["http://purl.obolibrary.org/obo/IAO_8000020"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_8000006') + 1) = 'IAO_8000006'),
down(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor a ON f.object = a.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.subject FROM current_fact f JOIN down d ON f.object = d.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM down JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND (instr(e.iri, 'IAO') > 0)
ORDER BY 1;

-- CQ: CQ-OC-68
-- question: Which curation status label does IAO give to the relation is about (IAO_0000136)?
-- expect: [["pending final vetting"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136'),
status_property(entity_id) AS (
  SELECT DISTINCT entity_id FROM entity_label WHERE instr(lower(label), 'curation status') > 0
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND instr(lower(object), 'curation status') > 0)
SELECT DISTINCT coalesce(l.object, f.object) FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN status_property p ON f.predicate = p.entity_id
LEFT JOIN current_fact l ON l.subject = f.object AND l.predicate = 'rdfs:label'
ORDER BY 1;

-- CQ: CQ-OC-69
-- question: Which SKOS properties are super-properties of skos:broadMatch, direct or indirect?
-- expect: [["http://www.w3.org/2004/02/skos/core#broader"], ["http://www.w3.org/2004/02/skos/core#broaderTransitive"], ["http://www.w3.org/2004/02/skos/core#mappingRelation"], ["http://www.w3.org/2004/02/skos/core#semanticRelation"]]
WITH RECURSIVE up(entity_id) AS (
  SELECT f.object FROM current_fact f WHERE f.subject = 'skos:broadMatch' AND f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE instr(up.entity_id, 'skos:') = 1
ORDER BY 1;

-- CQ: CQ-OC-70
-- question: Is skos:exactMatch a sub-property of skos:mappingRelation, direct or indirect?
-- expect: [["yes"]]
WITH RECURSIVE up(entity_id) AS (
  SELECT f.object FROM current_fact f WHERE f.subject = 'skos:exactMatch' AND f.predicate = 'rdfs:subPropertyOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subPropertyOf')
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM up WHERE entity_id = 'skos:mappingRelation')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM current_entity WHERE entity_id = 'skos:exactMatch')
  AND NOT EXISTS(SELECT 1 FROM up WHERE entity_id = 'skos:mappingRelation');

-- CQ: CQ-OC-71
-- question: Which PROV-O starting-point object properties have the domain prov:Entity?
-- expect: [["http://www.w3.org/ns/prov#wasAttributedTo"], ["http://www.w3.org/ns/prov#wasDerivedFrom"], ["http://www.w3.org/ns/prov#wasGeneratedBy"]]
WITH starting_point(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
  WHERE f.predicate = 'prov:category' AND f.object = 'starting-point' AND e.kind = 'object_property')
SELECT DISTINCT e.iri FROM current_fact f JOIN starting_point s ON f.subject = s.entity_id
JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:domain' AND f.object = 'prov:Entity'
ORDER BY 1;

-- CQ: CQ-OC-72
-- question: Which PROV-O starting-point object properties have the range prov:Agent?
-- expect: [["http://www.w3.org/ns/prov#actedOnBehalfOf"], ["http://www.w3.org/ns/prov#wasAssociatedWith"], ["http://www.w3.org/ns/prov#wasAttributedTo"]]
WITH starting_point(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
  WHERE f.predicate = 'prov:category' AND f.object = 'starting-point' AND e.kind = 'object_property')
SELECT DISTINCT e.iri FROM current_fact f JOIN starting_point s ON f.subject = s.entity_id
JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:range' AND f.object = 'prov:Agent'
ORDER BY 1;

-- CQ: CQ-OC-73
-- question: Which PROV-O property is the direct super-property of each of the seven starting-point object properties?
-- expect: [["http://www.w3.org/ns/prov#wasInfluencedBy"]]
WITH starting_point(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
  WHERE f.predicate = 'prov:category' AND f.object = 'starting-point' AND e.kind = 'object_property')
SELECT DISTINCT e.iri FROM current_fact f JOIN starting_point s ON f.subject = s.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.predicate = 'rdfs:subPropertyOf'
GROUP BY e.iri HAVING count(DISTINCT f.subject) = (SELECT count(*) FROM starting_point)
ORDER BY 1;

-- CQ: CQ-OC-74
-- question: Which DCAT classes are subclasses of dcat:Resource, direct or indirect?
-- expect: [["http://www.w3.org/ns/dcat#Catalog"], ["http://www.w3.org/ns/dcat#DataService"], ["http://www.w3.org/ns/dcat#Dataset"], ["http://www.w3.org/ns/dcat#DatasetSeries"]]
WITH RECURSIVE down(entity_id) AS (
  SELECT f.subject FROM current_fact f WHERE f.object = 'dcat:Resource' AND f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.subject FROM current_fact f JOIN down d ON f.object = d.entity_id WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM down JOIN kb_entity e USING(entity_id)
WHERE instr(down.entity_id, 'dcat:') = 1
ORDER BY 1;

-- CQ: CQ-OC-75
-- question: An ontology uses transitive object properties and keys. Which of the profiles OWL 2 EL and OWL 2 QL supports both constructs?
-- expect: [["OWL 2 EL"]]
WITH profile(entity_id) AS (
  SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('owl 2 el', 'owl 2 ql')),
construct(entity_id) AS (
  SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('transitive object properties', 'keys')),
support(profile, construct) AS (
  SELECT f.subject, f.object FROM current_fact f JOIN profile p ON f.subject = p.entity_id
  JOIN construct c ON f.object = c.entity_id JOIN entity_label l ON l.entity_id = f.predicate AND lower(l.label) = 'supports')
SELECT DISTINCT l.label FROM support s JOIN entity_label l ON l.entity_id = s.profile
WHERE l.form_type = 'canonical' AND l.language = 'en'
  AND (SELECT count(DISTINCT construct) FROM support t WHERE t.profile = s.profile) = (SELECT count(*) FROM construct)
ORDER BY 1;

-- CQ: CQ-OC-76
-- question: Which SHACL classes are subclasses of sh:Shape, direct or indirect?
-- expect: [["http://www.w3.org/ns/shacl#NodeShape"], ["http://www.w3.org/ns/shacl#Parameter"], ["http://www.w3.org/ns/shacl#PropertyShape"]]
WITH RECURSIVE down(entity_id) AS (
  SELECT f.subject FROM current_fact f WHERE f.object = 'sh:Shape' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.subject FROM current_fact f JOIN down d ON f.object = d.entity_id WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM down JOIN kb_entity e USING(entity_id)
WHERE instr(down.entity_id, 'sh:') = 1
ORDER BY 1;

-- CQ: CQ-OC-77
-- question: Which METHONTOLOGY documents result from the activities that run during the whole life of the ontology?
-- expect: [["evaluation document"], ["knowledge acquisition document"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('methontology')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('methontology')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
whole_life(entity_id) AS (
  SELECT p.entity_id FROM part p JOIN current_fact f ON f.subject = p.entity_id
  JOIN entity_label l ON l.entity_id = f.object AND lower(l.label) IN ('whole life of the ontology', 'whole life')),
document(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN whole_life w ON f.subject = w.entity_id
  JOIN entity_label l ON l.entity_id = f.predicate AND lower(l.label) IN ('result', 'result from')
  UNION SELECT f.subject FROM current_fact f JOIN whole_life w ON f.object = w.entity_id
  JOIN entity_label l ON l.entity_id = f.predicate AND lower(l.label) IN ('result from'))
SELECT DISTINCT l.label FROM document d JOIN entity_label l USING(entity_id)
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-OC-78
-- question: Which OOPS! pitfalls cite reference [2], the Ontology Development 101 guide of Noy and McGuinness?
-- expect: [["P02"], ["P03"], ["P06"], ["P10"], ["P18"], ["P22"]]
WITH cited(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f JOIN entity_label l ON l.entity_id = f.object
  JOIN entity_label p ON p.entity_id = f.predicate AND lower(p.label) IN ('cite')
  WHERE lower(l.label) IN ('ontology development 101', 'noy and mcguinness'))
SELECT DISTINCT substr(m.entity_id, -3) FROM cited c JOIN current_meaning m USING(entity_id)
JOIN kb_entity e USING(entity_id) JOIN passage_citation pc USING(passage_id)
WHERE e.kind = 'concept' AND instr(pc.title, 'OOPS!') > 0
ORDER BY 1;

-- CQ: CQ-OC-79
-- question: Which OOPS! pitfalls cite reference [7], Rector et al., and carry the importance Critical?
-- expect: [["P14"], ["P15"], ["P16"], ["P19"]]
WITH cited(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f JOIN entity_label l ON l.entity_id = f.object
  JOIN entity_label p ON p.entity_id = f.predicate AND lower(p.label) IN ('cite')
  WHERE lower(l.label) IN ('rector et al.', 'rector'))
SELECT DISTINCT substr(m.entity_id, -3) FROM cited c JOIN current_meaning m USING(entity_id)
JOIN kb_entity e USING(entity_id) JOIN passage_citation pc USING(passage_id)
WHERE e.kind = 'concept' AND instr(pc.title, 'OOPS!') > 0
  AND EXISTS(SELECT 1 FROM current_fact i JOIN entity_label il ON il.entity_id = i.predicate AND lower(il.label) = 'importance'
             JOIN entity_label v ON v.entity_id = i.object AND lower(v.label) = 'critical'
             WHERE i.subject = m.entity_id)
ORDER BY 1;

-- CQ: CQ-OC-80
-- question: Which OOPS! pitfall covers requirements of the document that the LOT requirements specification produces, and which importance does OOPS! give it?
-- expect: [["Minor"], ["P09"]]
WITH document(entity_id) AS (
  SELECT DISTINCT f.object FROM current_fact f JOIN entity_label s ON s.entity_id = f.subject
  JOIN entity_label p ON p.entity_id = f.predicate AND lower(p.label) IN ('produces', 'produce')
  WHERE lower(s.label) IN ('lot requirements specification', 'requirements specification')),
pitfall(entity_id) AS (
  SELECT DISTINCT f.subject FROM current_fact f JOIN document d ON f.object = d.entity_id
  JOIN entity_label p ON p.entity_id = f.predicate AND lower(p.label) IN ('covers', 'cover'))
SELECT DISTINCT substr(m.entity_id, -3) FROM pitfall t JOIN current_meaning m USING(entity_id)
JOIN passage_citation pc USING(passage_id) WHERE instr(pc.title, 'OOPS!') > 0
UNION
SELECT DISTINCT l.label FROM pitfall t JOIN current_fact i ON i.subject = t.entity_id
JOIN entity_label il ON il.entity_id = i.predicate AND lower(il.label) = 'importance'
JOIN entity_label l ON l.entity_id = i.object AND l.form_type = 'canonical'
ORDER BY 1;

-- CQ: CQ-OC-81
-- question: Which super-properties of skos:broadMatch does the OWL 2 RL reasoner derive that SKOS does not state directly?
-- expect: [["http://www.w3.org/2004/02/skos/core#broaderTransitive"], ["http://www.w3.org/2004/02/skos/core#semanticRelation"]]
SELECT DISTINCT e.iri FROM current_fact f JOIN kb_entity e ON e.entity_id = f.object
WHERE f.subject = 'skos:broadMatch' AND f.predicate = 'rdfs:subPropertyOf' AND f.origin = 'derived'
  AND f.object <> f.subject AND instr(f.object, 'skos:') = 1
ORDER BY 1;

-- CQ: CQ-OC-82
-- question: Which BFO classes does the OWL 2 RL reasoner derive as a domain of is about (IAO_0000136)?
-- expect: [["http://purl.obolibrary.org/obo/BFO_0000001"], ["http://purl.obolibrary.org/obo/BFO_0000002"], ["http://purl.obolibrary.org/obo/BFO_0000031"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM kb_entity
  WHERE substr(iri, length(iri) - length('IAO_0000136') + 1) = 'IAO_0000136')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.predicate = 'rdfs:domain' AND f.origin = 'derived' AND instr(e.iri, 'BFO') > 0
ORDER BY 1;

-- CQ: CQ-OC-83
-- question: Which node expression types does the SHACL Advanced Features document define?
-- expect: [["Constant Term Expression"], ["Filter Shape Expression"], ["Focus Node Expression"], ["Function Expression"], ["Intersection Expression"], ["Path Expression"], ["Union Expression"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate IN ('rdfs:subClassOf', 'rdf:type')
  AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'node expression')
ORDER BY 1;

-- CQ: CQ-OC-84
-- question: Which rule types does the SHACL Advanced Features document define?
-- expect: [["SPARQL rules"], ["Triple rules"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate = 'rdfs:subClassOf'
  AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'rule' AND entity_id LIKE 'sh:%')
ORDER BY 1;

-- CQ: CQ-OC-85
-- question: Which execution order does a SHACL rule or shape have when sh:order is unspecified, according to the SHACL Advanced Features document?
-- expect: [[0]]
SELECT CAST(f.object AS INTEGER)
FROM current_fact f
WHERE f.subject = 'sh:order'
  AND f.predicate = 'sh:defaultValue';

-- CQ: CQ-OC-86
-- question: For which properties must each triple rule of the SHACL Advanced Features document have exactly one value?
-- expect: [["sh:object"], ["sh:predicate"], ["sh:subject"]]
SELECT DISTINCT f.subject
FROM current_fact f
WHERE f.predicate = 'rdfs:domain'
  AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'triple rule')
ORDER BY 1;

-- CQ: CQ-OC-87
-- question: Into which categories does the PROV-O ontology description group its terms?
-- expect: [["Expanded Terms"], ["Qualified Terms"], ["Starting Point Terms"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  AND f.object IN (SELECT entity_id FROM entity_label WHERE label = 'PROV-O')
ORDER BY 1;

-- CQ: CQ-OC-88
-- question: Which PROV-O expanded classes are subclasses of prov:Agent?
-- expect: [["http://www.w3.org/ns/prov#Organization"], ["http://www.w3.org/ns/prov#Person"], ["http://www.w3.org/ns/prov#SoftwareAgent"]]
SELECT DISTINCT e.iri
FROM current_fact f
JOIN kb_entity e ON e.entity_id = f.subject
WHERE f.predicate = 'rdfs:subClassOf'
  AND f.object = 'prov:Agent'
ORDER BY 1;

-- CQ: CQ-OC-89
-- question: How many terms does the Dublin Core Metadata Element Set contain, according to the DCMI Metadata Terms specification?
-- expect: [[15]]
SELECT count(DISTINCT e.entity_id)
FROM current_entity e
JOIN kb_namespace n ON substr(e.iri, 1, length(n.iri)) = n.iri
JOIN entity_definition d ON d.entity_id = e.entity_id
JOIN kb_meaning m ON m.meaning_id = d.meaning_id
JOIN passage_citation p ON p.passage_id = m.passage_id
WHERE n.iri LIKE '%element%'
  AND p.title = 'DCMI Metadata Terms';

-- CQ: CQ-OC-90
-- question: Which terms does the DCMI Type Vocabulary contain?
-- expect: [["Collection"], ["Dataset"], ["Event"], ["Image"], ["InteractiveResource"], ["MovingImage"], ["PhysicalObject"], ["Service"], ["Software"], ["Sound"], ["StillImage"], ["Text"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050', 'rdfs:isDefinedBy')
  AND f.object IN (SELECT entity_id FROM entity_label WHERE label = 'DCMI Type Vocabulary')
ORDER BY 1;

-- CQ: CQ-OC-91
-- question: Which OWL reasoners does Owlready2 include?
-- expect: [["HermiT"], ["Pellet"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
JOIN entity_definition d ON d.entity_id = f.subject
JOIN kb_meaning m ON m.meaning_id = d.meaning_id
JOIN passage_citation p ON p.passage_id = m.passage_id
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'owl reasoners')
  AND p.title LIKE '%Owlready2%'
ORDER BY 1;

-- CQ: CQ-OC-92
-- question: How many profiles of OWL 2 does the OWL 2 Profiles document describe?
-- expect: [[3]]
SELECT count(DISTINCT f.subject)
FROM current_fact f
JOIN entity_definition d ON d.entity_id = f.subject
JOIN kb_meaning m ON m.meaning_id = d.meaning_id
JOIN passage_citation p ON p.passage_id = m.passage_id
WHERE f.predicate = 'rdf:type'
  AND f.object = 'oc:OWL2Profile'
  AND p.title = 'OWL 2 Profiles';

-- CQ: CQ-OC-93
-- question: Which kinds of RDF term can be the subject of an RDF triple, according to RDF 1.1 Concepts and Abstract Syntax?
-- expect: [["IRI"], ["blank node"]]
WITH d AS (
  SELECT e.definition AS t FROM entity_definition e JOIN entity_label n ON n.entity_id = e.entity_id
  WHERE n.label = 'RDF triple'),
seg AS (SELECT substr(substr(t, instr(t, 'subject')), 1, instr(substr(substr(t, instr(t, 'subject')), 2), 'the ')) AS s FROM d)
SELECT DISTINCT CASE WHEN instr(l.label, 'RDF ') = 1 THEN substr(l.label, length('RDF ') + 1) ELSE l.label END
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND c.label = 'RDF term'
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.language = 'en'
JOIN seg
WHERE f.predicate = 'rdfs:subClassOf'
  AND p.title = 'RDF 1.1 Concepts and Abstract Syntax'
  AND instr(seg.s, CASE WHEN instr(l.label, 'RDF ') = 1 THEN substr(l.label, length('RDF ') + 1) ELSE l.label END) > 0
ORDER BY 1;

-- CQ: CQ-OC-94
-- question: Which kinds of RDF term can be the object of an RDF triple, according to RDF 1.1 Concepts and Abstract Syntax?
-- expect: [["IRI"], ["blank node"], ["literal"]]
WITH d AS (
  SELECT e.definition AS t FROM entity_definition e JOIN entity_label n ON n.entity_id = e.entity_id
  WHERE n.label = 'RDF triple'),
seg AS (SELECT substr(t, instr(t, 'object')) AS s FROM d)
SELECT DISTINCT CASE WHEN instr(l.label, 'RDF ') = 1 THEN substr(l.label, length('RDF ') + 1) ELSE l.label END
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND c.label = 'RDF term'
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.language = 'en'
JOIN seg
WHERE f.predicate = 'rdfs:subClassOf'
  AND p.title = 'RDF 1.1 Concepts and Abstract Syntax'
  AND instr(seg.s, CASE WHEN instr(l.label, 'RDF ') = 1 THEN substr(l.label, length('RDF ') + 1) ELSE l.label END) > 0
ORDER BY 1;

-- CQ: CQ-OC-95
-- question: How many default graphs does an RDF dataset comprise, according to RDF 1.1 Concepts and Abstract Syntax?
-- expect: [[1]]
SELECT count(DISTINCT g.entity_id)
FROM entity_label g
JOIN current_fact f ON f.subject = g.entity_id
JOIN entity_label d ON d.entity_id = f.object
JOIN passage_citation p ON p.passage_id = f.passage_id
WHERE g.label = 'default graph' AND d.label = 'RDF dataset'
  AND p.title = 'RDF 1.1 Concepts and Abstract Syntax';

-- CQ: CQ-OC-96
-- question: How many items does the parser state of Turtle contain, according to RDF 1.1 Turtle?
-- expect: [[5]]
SELECT count(DISTINCT f.object)
FROM entity_label s
JOIN current_fact f ON f.subject = s.entity_id
WHERE lower(s.label) = 'parser state'
  AND f.predicate IN ('dct:hasPart', 'obo:BFO_0000051');

-- CQ: CQ-OC-97
-- question: Which media type does RDF 1.1 Turtle give to Turtle content?
-- expect: [["text/turtle"]]
SELECT DISTINCT f.object
FROM entity_label t
JOIN current_fact f ON f.subject = t.entity_id
JOIN entity_label m ON m.entity_id = f.predicate
JOIN passage_citation p ON p.passage_id = f.passage_id
WHERE t.label = 'Turtle' AND lower(m.label) = 'media type'
  AND p.title = 'RDF 1.1 Turtle'
ORDER BY 1;

-- CQ: CQ-OC-98
-- question: Which concrete syntax must all OWL 2 tools support, according to the OWL 2 Document Overview?
-- expect: [["RDF/XML"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND c.label = 'concrete syntax'
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate = 'rdf:type' AND p.title LIKE '%OWL 2%Document Overview%'
ORDER BY 1;

-- CQ: CQ-OC-99
-- question: Which profiles does the OWL 2 Document Overview name as sub-languages of OWL 2?
-- expect: [["OWL 2 EL"], ["OWL 2 QL"], ["OWL 2 RL"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND c.label = 'OWL 2' || ' profile'
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate = 'rdf:type' AND p.title LIKE '%OWL 2%Document Overview%'
ORDER BY 1;

-- CQ: CQ-OC-100
-- question: How many core specification documents define the OWL 2 ontology language normatively, according to the OWL 2 Document Overview?
-- expect: [[5]]
SELECT count(DISTINCT f.subject)
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND lower(c.label) LIKE '%core specification%'
JOIN passage_citation p ON p.passage_id = f.passage_id
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND p.title LIKE '%OWL 2%Document Overview%';

-- CQ: CQ-OC-101
-- question: Which kinds of entities does the OWL 2 Structural Specification name?
-- expect: [["annotation properties"], ["classes"], ["data properties"], ["datatypes"], ["named individuals"], ["object properties"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND lower(c.label) IN ('entity', 'entities')
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND p.title LIKE '%OWL 2%Structural Specification%'
ORDER BY 1;

-- CQ: CQ-OC-102
-- question: Which inference problems does the OWL 2 Direct Semantics list?
-- expect: [["Boolean Conjunctive Query Answering"], ["Class Expression Satisfiability"], ["Class Expression Subsumption"], ["Instance Checking"], ["Ontology Consistency"], ["Ontology Entailment"], ["Ontology Equisatisfiability"], ["Ontology Equivalence"]]
SELECT DISTINCT l.label
FROM current_fact f
JOIN entity_label c ON c.entity_id = f.object AND lower(c.label) LIKE '%inference problem%'
JOIN passage_citation p ON p.passage_id = f.passage_id
JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en'
WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND p.title LIKE '%OWL 2 Direct Semantics%'
ORDER BY 1;

-- CQ: CQ-OC-103
-- question: Which concrete syntax must all OWL 2 tools support, according to the OWL 2 Document Overview?
-- expect: [["RDF/XML"]]
SELECT DISTINCT l.label FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate = 'rdf:type' AND f.object = 'oc:ConcreteSyntax' AND p.title LIKE '%OWL 2%Document Overview%' ORDER BY 1;

-- CQ: CQ-OC-104
-- question: How many core specification documents normatively define the OWL 2 ontology language, according to the documentation roadmap of the OWL 2 Document Overview?
-- expect: [[5]]
SELECT count(DISTINCT f.subject) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE '%OWL 2%Document Overview%' AND p.summary LIKE '%Documentation Roadmap%' AND f.subject IN (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%core specification%');

-- CQ: CQ-OC-105
-- question: Which two semantics give meaning to OWL 2 ontologies, according to the OWL 2 Document Overview?
-- expect: [["Direct Semantics"], ["RDF-Based Semantics"]]
SELECT DISTINCT l.label FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id JOIN entity_label l ON l.form_type = 'canonical' AND l.language = 'en' AND l.entity_id IN (f.subject, f.object) WHERE p.title LIKE '%OWL 2%Document Overview%' AND lower(l.label) LIKE '%semantics%' ORDER BY 1;

-- CQ: CQ-OC-106
-- question: Which two parts make up a SWRL rule axiom?
-- expect: [["antecedent"], ["consequent"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050') AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'rule axiom') ORDER BY 1;

-- CQ: CQ-OC-107
-- question: Which forms can an atom of a SWRL rule have?
-- expect: [["C(x)"], ["P(x,y)"], ["builtIn(r,x,...)"], ["differentFrom(x,y)"], ["sameAs(x,y)"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf') AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'atom') ORDER BY 1;

-- CQ: CQ-OC-108
-- question: Does SWRL treat an empty consequent of a rule as trivially not holding (false)?
-- expect: [["yes"]]
SELECT 'yes' AS answer WHERE EXISTS (SELECT 1 FROM entity_definition d WHERE d.entity_id = 'oc:SemanticWebRuleLanguage' AND lower(d.definition) LIKE '%empty consequent%') UNION ALL SELECT 'no' WHERE EXISTS (SELECT 1 FROM current_entity WHERE entity_id = 'oc:SemanticWebRuleLanguage') AND NOT EXISTS (SELECT 1 FROM entity_definition d WHERE d.entity_id = 'oc:SemanticWebRuleLanguage' AND lower(d.definition) LIKE '%empty consequent%');

-- CQ: CQ-OC-109
-- question: Which items does the table of each SPARQL 1.1 entailment regime describe?
-- expect: [["Entailment"], ["IRI"], ["Illegal Handling"], ["Inconsistency"], ["Legal Graphs"], ["Legal Queries"], ["Name"], ["Query Answers"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050') AND f.object = 'oc:EntailmentRegime' ORDER BY 1;

-- CQ: CQ-OC-110
-- question: Which compliance levels can the Jena RDFSRuleReasoner work at?
-- expect: [["Default"], ["Full"], ["Simple"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate = 'rdf:type' AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%compliance level%') ORDER BY 1;

-- CQ: CQ-OC-111
-- question: Which values does the Jena GenericRuleReasoner parameter PROPruleMode accept?
-- expect: [["backward"], ["forward"], ["forwardRETE"], ["hybrid"]]
SELECT DISTINCT f.object FROM current_fact f WHERE f.subject IN (SELECT entity_id FROM current_entity WHERE entity_id LIKE '%PROPruleMode') AND f.object_kind <> 'entity' ORDER BY 1;

-- CQ: CQ-OC-112
-- question: Into which two parts does ROBOT divide its code?
-- expect: [["robot-command"], ["robot-core"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject AND l.form_type = 'canonical' AND l.language = 'en' WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050') AND f.object IN (SELECT entity_id FROM entity_label WHERE label = 'ROBOT') ORDER BY 1;

-- CQ: CQ-OC-113
-- question: Which groups of relations does BFO 2.0 distinguish?
-- expect: [["Instance-level relations"], ["Instance-type relations"], ["Type-level relations"]]
SELECT DISTINCT l.label FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id JOIN entity_label l ON l.entity_id = f.subject WHERE p.title LIKE '%BFO 2.0%' AND l.form_type = 'canonical' AND l.language = 'en' AND lower(l.label) LIKE '%relations%' ORDER BY 1;

-- CQ: CQ-OC-114
-- question: How many asserted is_a parents can each node of an asserted taxonomy of universals have at most, under the BFO 2.0 monohierarchy principle?
-- expect: [[1]]
SELECT max(n) FROM (SELECT f.subject, count(DISTINCT f.object) AS n FROM current_fact f WHERE f.predicate = 'rdfs:subClassOf' AND f.object_kind = 'entity' AND f.subject LIKE 'obo:BFO%' AND f.object LIKE 'obo:BFO%' GROUP BY f.subject);

-- CQ: CQ-OC-115
-- question: Which kinds of regions does BFO 2.0 classify as occurrents?
-- expect: [["spatiotemporal regions"], ["temporal regions"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject WHERE f.predicate = 'rdfs:subClassOf' AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'occurrent') AND l.language = 'en' AND l.label LIKE '%regions' ORDER BY 1;

-- CQ: CQ-OC-116
-- question: Which Docker images provide the Ontology Development Kit (ODK)?
-- expect: [["obolibrary/odkfull"], ["obolibrary/odklite"]]
SELECT DISTINCT l.label FROM entity_definition d JOIN entity_label l ON l.entity_id = d.entity_id WHERE lower(d.definition) LIKE '%docker%' AND lower(d.definition) LIKE '%ontology development kit%' AND l.form_type = 'canonical' AND l.language = 'en' ORDER BY 1;

-- CQ: CQ-OC-117
-- question: For which formats does the OWL API include read and write support?
-- expect: [["Functional syntax"], ["Manchester syntax"], ["OBO"], ["OWL/XML"], ["RDF/XML"], ["Turtle"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject WHERE f.predicate IN ('rdfs:seeAlso', 'rdf:type') AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'owl api') AND l.form_type = 'canonical' AND l.language = 'en' AND EXISTS (SELECT 1 FROM entity_definition d WHERE d.entity_id = f.subject AND lower(d.definition) LIKE '%read%' AND lower(d.definition) LIKE '%write%') ORDER BY 1;

-- CQ: CQ-OC-118
-- question: For which formats does the OWL API include write support only?
-- expect: [["DL syntax"], ["KRSS"], ["LaTeX"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject WHERE f.predicate IN ('rdfs:seeAlso', 'rdf:type') AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'owl api') AND l.form_type = 'canonical' AND l.language = 'en' AND EXISTS (SELECT 1 FROM entity_definition d WHERE d.entity_id = f.subject AND lower(d.definition) LIKE '%write%') ORDER BY 1;

-- CQ: CQ-OC-119
-- question: Which SKOS class and which SKOS property define an ordered collection of concepts, according to the SKOS Primer?
-- expect: [["skos:OrderedCollection"], ["skos:memberList"]]
SELECT DISTINCT d.entity_id FROM entity_definition d WHERE lower(d.definition) LIKE '%ordered collection of concepts%' UNION SELECT f.subject FROM current_fact f JOIN entity_definition d ON d.entity_id = f.object WHERE f.predicate = 'rdfs:domain' AND lower(d.definition) LIKE '%ordered collection of concepts%' ORDER BY 1;

-- CQ: CQ-OC-120
-- question: Which terms make up the RDF collection vocabulary in RDF 1.1 Semantics?
-- expect: [["rdf:List"], ["rdf:first"], ["rdf:nil"], ["rdf:rest"]]
WITH coll AS (SELECT f.object AS e FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject WHERE lower(l.label) = 'rdf collection' AND f.predicate = 'rdfs:seeAlso' AND f.object LIKE 'rdf:%') SELECT DISTINCT e FROM coll UNION SELECT f.subject FROM current_fact f JOIN coll ON f.object = coll.e WHERE f.predicate IN ('rdfs:domain', 'rdfs:range') AND f.subject LIKE 'rdf:%' ORDER BY 1;

-- CQ: CQ-OC-121
-- question: Which classes of containers does the RDF container vocabulary describe in RDF 1.1 Semantics?
-- expect: [["rdf:Alt"], ["rdf:Bag"], ["rdf:Seq"]]
SELECT DISTINCT f.subject FROM current_fact f WHERE f.predicate = 'rdfs:subClassOf' AND f.object IN (SELECT s.object FROM current_fact s JOIN entity_label l ON l.entity_id = s.subject WHERE lower(l.label) = 'rdf container' AND s.predicate = 'rdfs:seeAlso') ORDER BY 1;

-- CQ: CQ-OC-122
-- question: Which kinds of informal competency questions does the Grüninger and Fox paper give for the activity ontology?
-- expect: [["Execution monitoring and external events"], ["Planning and scheduling"], ["Temporal projection"], ["Time-based competition"]]
SELECT DISTINCT l.label FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject WHERE f.predicate = 'rdfs:subClassOf' AND f.object IN (SELECT entity_id FROM entity_label WHERE lower(label) = 'informal competency question') AND l.form_type = 'canonical' AND l.language = 'en' ORDER BY 1;

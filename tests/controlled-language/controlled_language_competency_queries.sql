-- Competency queries of the controlled language knowledge base.
-- Questions: controlled_language_competency_questions.md. Expected answers: controlled_language_competency_expect.json.
-- `kb/ontology.py --db DB cq FILE` runs each block. A block starts with `-- CQ: ID` and holds the question
-- (`-- question:`) and the expected rows (`-- expect:`). The expected rows hold the answer of the expectation file:
-- one row for each value, in the order of the SQL text `ORDER BY 1`.
-- Each query starts from the terms of the question: a form of an entity (view `entity_label`), or a prefixed name
-- that the question writes (`kb_entity.entity_id`, or the namespace IRI of table `kb_namespace` and the local name).
-- Records of the knowledge base that the queries read:
-- 1. A declaration of an OntoLex-Lemon module: a fact `rdfs:domain`, `rdfs:range`, `rdfs:subClassOf`,
--    `rdfs:subPropertyOf` or `rdf:type` with origin `asserted`. A question of level L2 reads the derived facts of
--    step `reason` too.
-- 2. A part of a standard: a fact `dct:isPartOf` (or BFO `part of`, `obo:BFO_0000050`) to the whole, or a fact
--    `dct:hasPart` (or BFO `has part`, `obo:BFO_0000051`) from the whole.
-- 3. A relation of the question: a fact whose predicate has a label with a word of the question, in one of the 2
--    directions.
-- 4. Answer yes: a current fact links the two entities of the question. Answer no: the knowledge base holds the
--    entities of the question, and no current fact states the relation.

-- CQ: CQ-CL-01
-- question: Which class does the lime module of OntoLex-Lemon declare as the rdfs:domain of the property lime:entry?
-- expect: [["http://www.w3.org/ns/lemon/lime#Lexicon"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'lime'
  WHERE e.entity_id = 'lime:entry' OR e.iri = n.iri || 'entry')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:domain'
ORDER BY 1;

-- CQ: CQ-CL-02
-- question: Which class does the lime module of OntoLex-Lemon declare as the rdfs:range of the property lime:entry?
-- expect: [["http://www.w3.org/ns/lemon/ontolex#LexicalEntry"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'lime'
  WHERE e.entity_id = 'lime:entry' OR e.iri = n.iri || 'entry')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:range'
ORDER BY 1;

-- CQ: CQ-CL-03
-- question: Which datatype does the lime module of OntoLex-Lemon declare as the rdfs:range of the property lime:language?
-- expect: [["http://www.w3.org/2001/XMLSchema#language"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'lime'
  WHERE e.entity_id = 'lime:language' OR e.iri = n.iri || 'language')
-- Built-in datatypes can occur as compact references without an entity row.
SELECT DISTINCT coalesce(e.iri, n.iri || substr(f.object, instr(f.object, ':') + 1), f.object)
FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
LEFT JOIN kb_entity e ON e.entity_id = f.object
LEFT JOIN kb_namespace n ON n.prefix = substr(f.object, 1, instr(f.object, ':') - 1)
  AND instr(f.object, ':') BETWEEN 2 AND length(f.object) - 1
  AND substr(f.object, instr(f.object, ':') + 1) NOT GLOB '*[^A-Za-z0-9_.-]*'
  AND substr(f.object, -1) <> '.'
  AND f.object NOT GLOB 'urn:*'
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:range' AND f.object_kind = 'entity'
ORDER BY 1;

-- CQ: CQ-CL-04
-- question: Which named class does the lime module of OntoLex-Lemon declare as a direct superclass of lime:Lexicon?
-- expect: [["http://rdfs.org/ns/void#Dataset"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'lime'
  WHERE e.entity_id = 'lime:Lexicon' OR e.iri = n.iri || 'Lexicon')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf' AND e.kind = 'class' AND f.object <> f.subject
ORDER BY 1;

-- CQ: CQ-CL-05
-- question: Which properties with the prefix lime: does the lime module of OntoLex-Lemon declare as functional properties (owl:FunctionalProperty)?
-- expect: [["lexicon dataset"], ["reference dataset"], ["resource type"]]
WITH lime(iri) AS (SELECT iri FROM kb_namespace WHERE prefix = 'lime')
SELECT DISTINCT l.label FROM current_fact f JOIN kb_entity e ON e.entity_id = f.subject
JOIN entity_label l ON l.entity_id = f.subject
WHERE f.origin = 'asserted' AND f.predicate = 'rdf:type' AND f.object = 'owl:FunctionalProperty'
  AND (f.subject GLOB 'lime:*' OR substr(e.iri, 1, length((SELECT iri FROM lime))) = (SELECT iri FROM lime))
  AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-CL-06
-- question: Does the lime module of OntoLex-Lemon declare the property lime:entry a functional property (owl:FunctionalProperty)?
-- expect: [["no"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'lime'
  WHERE e.entity_id = 'lime:entry' OR e.iri = n.iri || 'entry')
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.predicate = 'rdf:type' AND f.object = 'owl:FunctionalProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM anchor) AND NOT EXISTS(SELECT 1 FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.predicate = 'rdf:type' AND f.object = 'owl:FunctionalProperty');

-- CQ: CQ-CL-07
-- question: Which named class does the vartrans module of OntoLex-Lemon declare as the direct superclass of vartrans:Translation?
-- expect: [["http://www.w3.org/ns/lemon/vartrans#SenseRelation"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:Translation' OR e.iri = n.iri || 'Translation')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf' AND e.kind = 'class' AND f.object <> f.subject
ORDER BY 1;

-- CQ: CQ-CL-08
-- question: Which named classes with the prefix vartrans: are direct or indirect superclasses of vartrans:TerminologicalRelation?
-- expect: [["http://www.w3.org/ns/lemon/vartrans#LexicoSemanticRelation"], ["http://www.w3.org/ns/lemon/vartrans#SenseRelation"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:TerminologicalRelation' OR e.iri = n.iri || 'TerminologicalRelation'),
vartrans(iri) AS (SELECT iri FROM kb_namespace WHERE prefix = 'vartrans'),
up(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id WHERE f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN up u ON f.subject = u.entity_id WHERE f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT e.iri FROM up JOIN kb_entity e USING(entity_id)
WHERE e.kind = 'class' AND e.entity_id NOT IN (SELECT entity_id FROM anchor)
  AND (e.entity_id GLOB 'vartrans:*' OR substr(e.iri, 1, length((SELECT iri FROM vartrans))) = (SELECT iri FROM vartrans))
ORDER BY 1;

-- CQ: CQ-CL-09
-- question: Which property does the vartrans module of OntoLex-Lemon declare as the direct super-property of vartrans:translation?
-- expect: [["http://www.w3.org/ns/lemon/vartrans#senseRel"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:translation' OR e.iri = n.iri || 'translation')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf' AND f.object <> f.subject
ORDER BY 1;

-- CQ: CQ-CL-10
-- question: Does the vartrans module of OntoLex-Lemon declare the property vartrans:translatableAs a symmetric property (owl:SymmetricProperty)?
-- expect: [["yes"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:translatableAs' OR e.iri = n.iri || 'translatableAs')
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.predicate = 'rdf:type' AND f.object = 'owl:SymmetricProperty')
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM anchor) AND NOT EXISTS(SELECT 1 FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.predicate = 'rdf:type' AND f.object = 'owl:SymmetricProperty');

-- CQ: CQ-CL-11
-- question: How many direct sub-properties of vartrans:relates does the vartrans module of OntoLex-Lemon declare?
-- expect: [[2]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:relates' OR e.iri = n.iri || 'relates')
SELECT count(DISTINCT f.subject) FROM current_fact f JOIN anchor a ON f.object = a.entity_id
WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf' AND f.subject <> f.object;

-- CQ: CQ-CL-12
-- question: Which class with the prefix vartrans: is an rdfs:domain of the property vartrans:source, through the domain of its super-property?
-- expect: [["http://www.w3.org/ns/lemon/vartrans#LexicoSemanticRelation"]]
WITH anchor(entity_id) AS (
  SELECT e.entity_id FROM kb_entity e LEFT JOIN kb_namespace n ON n.prefix = 'vartrans'
  WHERE e.entity_id = 'vartrans:source' OR e.iri = n.iri || 'source'),
vartrans(iri) AS (SELECT iri FROM kb_namespace WHERE prefix = 'vartrans')
SELECT DISTINCT e.iri FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
JOIN kb_entity e ON e.entity_id = f.object
WHERE f.predicate = 'rdfs:domain' AND e.kind = 'class'
  AND (e.entity_id GLOB 'vartrans:*' OR substr(e.iri, 1, length((SELECT iri FROM vartrans))) = (SELECT iri FROM vartrans))
ORDER BY 1;

-- CQ: CQ-CL-13
-- question: Which two parts does ASD-STE100 Simplified Technical English (STE) have?
-- expect: [["controlled dictionary"], ["writing rules"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('asd-ste100 simplified technical english', 'simplified technical english', 'asd-ste100', 'ste')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('asd-ste100 simplified technical english', 'simplified technical english', 'asd-ste100', 'ste')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM part p JOIN entity_label l ON l.entity_id = p.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-CL-14
-- question: How many parts does ASD-STE100 Simplified Technical English (STE) have?
-- expect: [[2]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('asd-ste100 simplified technical english', 'simplified technical english', 'asd-ste100', 'ste')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('asd-ste100 simplified technical english', 'simplified technical english', 'asd-ste100', 'ste')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context c ON f.object = c.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN context c ON f.subject = c.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT count(DISTINCT p.entity_id) FROM part p;

-- CQ: CQ-CL-15
-- question: Which word does STE use instead of begin, commence, initiate or originate?
-- expect: [["start"]]
WITH word(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('begin', 'commence', 'initiate', 'originate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('begin', 'commence', 'initiate', 'originate')),
context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ste')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ste'))
SELECT DISTINCT l.label FROM current_fact f JOIN word w ON f.subject = w.entity_id
JOIN entity_label l ON l.entity_id = f.object
WHERE f.object_kind = 'entity' AND f.predicate NOT IN ('rdf:type', 'rdfs:subClassOf', 'rdfs:seeAlso', 'rdfs:isDefinedBy')
  AND f.object NOT IN (SELECT entity_id FROM word) AND f.object NOT IN (SELECT entity_id FROM context)
  AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-CL-16
-- question: Which group maintains the STE standard?
-- expect: [["ASD Simplified Technical English Maintenance Group"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ste standard', 'ste')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ste standard', 'ste')),
verb(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'maintain%' OR lower(label) LIKE '% maintain%'
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND (lower(object) LIKE 'maintain%' OR lower(object) LIKE '% maintain%')),
other(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context s ON f.object = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  UNION SELECT f.object FROM current_fact f JOIN context s ON f.subject = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM other o JOIN entity_label l ON l.entity_id = o.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en' AND o.entity_id NOT IN (SELECT entity_id FROM context)
ORDER BY 1;

-- CQ: CQ-CL-17
-- question: Which association owns the ASD-STE100 standard?
-- expect: [["Aerospace, Security and Defence Industries Association of Europe"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('asd-ste100 standard', 'asd-ste100')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('asd-ste100 standard', 'asd-ste100')),
verb(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'own%' OR lower(label) LIKE '% own%'
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND (lower(object) LIKE 'own%' OR lower(object) LIKE '% own%')),
other(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context s ON f.object = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  UNION SELECT f.object FROM current_fact f JOIN context s ON f.subject = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM other o JOIN entity_label l ON l.entity_id = o.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en' AND o.entity_id NOT IN (SELECT entity_id FROM context)
ORDER BY 1;

-- CQ: CQ-CL-18
-- question: Does STE use the imperative form of the verb in procedural texts?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedural texts', 'procedural text')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedural texts', 'procedural text')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('imperative form of the verb', 'imperative form', 'imperative')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('imperative form of the verb', 'imperative form', 'imperative'))
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN object o ON f.object = o.entity_id
  UNION ALL SELECT 1 FROM current_fact f JOIN object o ON f.subject = o.entity_id JOIN subject s ON f.object = s.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM subject) AND EXISTS(SELECT 1 FROM object) AND NOT EXISTS(SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN object o ON f.object = o.entity_id
  UNION ALL SELECT 1 FROM current_fact f JOIN object o ON f.subject = o.entity_id JOIN subject s ON f.object = s.entity_id);

-- CQ: CQ-CL-19
-- question: Does STE forbid passive sentences in procedures?
-- expect: [["yes"]]
WITH subject(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('procedures', 'procedure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('procedures', 'procedure')),
object(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('passive sentences', 'passive sentence')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('passive sentences', 'passive sentence'))
SELECT 'yes' AS answer WHERE EXISTS(SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN object o ON f.object = o.entity_id
  UNION ALL SELECT 1 FROM current_fact f JOIN object o ON f.subject = o.entity_id JOIN subject s ON f.object = s.entity_id)
UNION ALL
SELECT 'no' AS answer WHERE EXISTS(SELECT 1 FROM subject) AND EXISTS(SELECT 1 FROM object) AND NOT EXISTS(SELECT 1 FROM current_fact f JOIN subject s ON f.subject = s.entity_id JOIN object o ON f.object = o.entity_id
  UNION ALL SELECT 1 FROM current_fact f JOIN object o ON f.subject = o.entity_id JOIN subject s ON f.object = s.entity_id);

-- CQ: CQ-CL-20
-- question: With which part of speech does STE approve the word check?
-- expect: [["noun"]]
WITH RECURSIVE word(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('check')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('check')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('part of speech')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('part of speech')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id WHERE f.predicate = 'rdfs:subClassOf'),
reach(entity_id, depth) AS (
  SELECT entity_id, 0 FROM word
  UNION SELECT f.object, r.depth + 1 FROM current_fact f JOIN reach r ON f.subject = r.entity_id
  WHERE f.object_kind = 'entity' AND r.depth < 2 AND f.predicate NOT IN ('rdf:type', 'rdfs:subClassOf'))
SELECT DISTINCT l.label FROM reach r JOIN entity_label l ON l.entity_id = r.entity_id
WHERE r.depth > 0 AND l.form_type = 'canonical' AND l.language = 'en'
  AND EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
             WHERE t.subject = r.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf'))
ORDER BY 1;

-- CQ: CQ-CL-21
-- question: On which dictionary does STE base its approved meanings and spelling?
-- expect: [["Merriam-Webster’s dictionary"]]
WITH context(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ste', 'approved meanings', 'approved meaning', 'spelling')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ste', 'approved meanings', 'approved meaning', 'spelling')),
verb(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'base%' OR lower(label) LIKE '% base%'
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND (lower(object) LIKE 'base%' OR lower(object) LIKE '% base%')),
kind(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('dictionary')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('dictionary')),
other(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN context s ON f.object = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  UNION SELECT f.object FROM current_fact f JOIN context s ON f.subject = s.entity_id JOIN verb v ON f.predicate = v.entity_id
  WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM other o JOIN entity_label l ON l.entity_id = o.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en' AND o.entity_id NOT IN (SELECT entity_id FROM context)
  AND (lower(l.label) LIKE '%dictionary%' OR EXISTS(SELECT 1 FROM current_fact t JOIN kind k ON t.object = k.entity_id
       WHERE t.subject = o.entity_id AND t.predicate IN ('rdf:type', 'rdfs:subClassOf')))
ORDER BY 1;

-- CQ: CQ-CL-22
-- question: Which association owns the standard that the ASD Simplified Technical English Maintenance Group maintains?
-- expect: [["Aerospace, Security and Defence Industries Association of Europe"]]
WITH group_(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('asd simplified technical english maintenance group')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('asd simplified technical english maintenance group')),
maintain(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'maintain%' OR lower(label) LIKE '% maintain%'
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND (lower(object) LIKE 'maintain%' OR lower(object) LIKE '% maintain%')),
own(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'own%' OR lower(label) LIKE '% own%'
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND (lower(object) LIKE 'own%' OR lower(object) LIKE '% own%')),
standard(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN group_ s ON f.object = s.entity_id JOIN maintain v ON f.predicate = v.entity_id
  UNION SELECT f.object FROM current_fact f JOIN group_ s ON f.subject = s.entity_id JOIN maintain v ON f.predicate = v.entity_id
  WHERE f.object_kind = 'entity'),
owner(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN standard s ON f.object = s.entity_id JOIN own v ON f.predicate = v.entity_id
  UNION SELECT f.object FROM current_fact f JOIN standard s ON f.subject = s.entity_id JOIN own v ON f.predicate = v.entity_id
  WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM owner o JOIN entity_label l ON l.entity_id = o.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en' AND o.entity_id NOT IN (SELECT entity_id FROM standard)
  AND o.entity_id NOT IN (SELECT entity_id FROM group_)
ORDER BY 1;

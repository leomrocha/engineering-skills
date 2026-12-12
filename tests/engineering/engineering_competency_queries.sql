-- Competency queries of the engineering knowledge base.
-- Questions: engineering_competency_questions.md. Expected answers: engineering_competency_expect.json.
-- `kb/ontology.py --db DB cq FILE` runs each block. A block starts with `-- CQ: ID` and holds the question
-- (`-- question:`) and the expected rows (`-- expect:`): one row for each value, in the order of `ORDER BY 1`.
-- Each query starts from the terms of the question: a form of an entity (view `entity_label`) or a value of a fact
-- `rdfs:label`. Each query reads the current records (views `current_fact`, `entity_label`, `entity_definition`).
-- Records of the knowledge base that the queries read:
-- 1. A part of a whole: a fact `dct:isPartOf` (or BFO `part of`, `obo:BFO_0000050`) to the whole, or a fact
--    `dct:hasPart` (or BFO `has part`, `obo:BFO_0000051`) from the whole.
-- 2. A member of a kind: a fact `rdf:type` or `rdfs:subClassOf` to the class with the form of the question, or to a
--    subclass of that class.
-- 3. A relation of the question: a fact whose predicate is a property with a form of the question. The object is an
--    entity or a literal value.
-- 4. A link of a member of a kind to an entity of the question: a fact in one of the 2 directions, with any predicate.
-- 5. The position of an item in an ordered list: a fact `rdf:_N` from the list to the item. N is the position.
-- 6. A code of a status: a fact `skos:notation`, or a form of the entity.
-- 7. A term that the question describes by a phrase of its definition: view `entity_definition`.
-- 8. A superclass, a domain, a range or a superproperty: an asserted fact `rdfs:subClassOf`, `rdfs:domain`,
--    `rdfs:range` or `rdfs:subPropertyOf`. An ancestor: the closure of the asserted facts `rdfs:subClassOf`.
-- 9. Answer yes: a current fact links the 2 entities of the question. Answer no: the knowledge base holds the entity
--    of the question and no fact links the 2 entities.

-- CQ: CQ-ENG-software-01
-- question: Which class sub-codes does RFC 3463 define for the enhanced mail system status codes?
-- expect: [["permanent failure"], ["persistent transient failure"], ["success"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('class sub-code')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('class sub-code')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-02
-- question: How many subject sub-codes does RFC 3463 define?
-- expect: [[8]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subject sub-code')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subject sub-code')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-software-03
-- question: Which mail system condition does the RFC 3463 status code X.2.2 name?
-- expect: [["mailbox full"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT subject FROM current_fact WHERE predicate = 'skos:notation' AND object = 'X.2.2'
  UNION SELECT entity_id FROM entity_label WHERE label = 'X.2.2')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-04
-- question: Which subject sub-code of RFC 3463 holds the detail code mailbox full?
-- expect: [["mailbox status"]]
WITH RECURSIVE step0(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('mailbox full')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('mailbox full')),
step1(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step0 p ON f.subject = p.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.subject FROM current_fact f JOIN step0 p ON f.object = p.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subject sub-code')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subject sub-code')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (
  SELECT entity_id FROM step1 INTERSECT SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-05
-- question: Which severity levels does the Syslog Protocol (RFC 5424) define?
-- expect: [["alert"], ["critical"], ["debug"], ["emergency"], ["error"], ["informational"], ["notice"], ["warning"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('severity level', 'severity')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('severity level', 'severity')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-06
-- question: Which numerical code does the Syslog Protocol (RFC 5424) give to the severity warning?
-- expect: [[4]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('warning')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('warning')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('numerical code')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('numerical code')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT CAST(v.value AS INTEGER) FROM (
  SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
  UNION SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.object_kind = 'literal' AND f.predicate IN ('skos:notation', 'rdf:value')) v
WHERE v.value GLOB '[0-9]*';

-- CQ: CQ-ENG-software-07
-- question: Which fields make up the HEADER of a syslog message in RFC 5424?
-- expect: [["APP-NAME"], ["HOSTNAME"], ["MSGID"], ["PRI"], ["PROCID"], ["TIMESTAMP"], ["VERSION"]]
WITH RECURSIVE whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('header')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('header')),
answer(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-08
-- question: Which members does RFC 9457 define for a problem details object?
-- expect: [["detail"], ["instance"], ["status"], ["title"], ["type"]]
WITH RECURSIVE whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('problem details object', 'problem details')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('problem details object', 'problem details')),
answer(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-09
-- question: Which media types does RFC 9457 use for problem details?
-- expect: [["application/problem+json"], ["application/problem+xml"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('problem details')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('problem details')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('media type')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('media type')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-software-10
-- question: Which RFC does RFC 9457 obsolete?
-- expect: [["RFC 7807"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('rfc 9457')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('rfc 9457')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('obsolete')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('obsolete')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-software-11
-- question: Which version number of Semantic Versioning 2.0.0 increments when you add functionality in a backward compatible manner?
-- expect: [["minor version"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%add functionality in a backward compatible%')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-software-12
-- question: Which role does SWE-050 of the NASA Software Engineering Handbook make responsible for the software requirements?
-- expect: [["project manager"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('swe-050')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('swe-050')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('responsible', 'role')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('responsible', 'role')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-software-13
-- question: Which kinds of software component does SWE-050 name for the software requirements?
-- expect: [["COTS"], ["GOTS"], ["MOTS"], ["OSS"], ["reused software component"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('swe-050')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('swe-050')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('software component')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('software component')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-01
-- question: Which activities make up the requirements step of the FHWA guide Systems Engineering for ITS?
-- expect: [["analyze requirements"], ["define acceptance criteria"], ["document requirements"], ["elicit requirements"], ["manage requirements"], ["validate requirements"]]
WITH RECURSIVE whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements step')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements step')),
answer(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-02
-- question: How many activities make up the requirements step of the FHWA guide Systems Engineering for ITS?
-- expect: [[6]]
WITH RECURSIVE whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements step')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements step')),
answer(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-systems-engineering-03
-- question: Which outputs does the requirements step of the FHWA guide Systems Engineering for ITS produce?
-- expect: [["system acceptance criteria"], ["system requirements document"], ["system verification plan"], ["traceability matrix"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements step')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements step')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('output', 'produce')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('output', 'produce')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-04
-- question: Which verification methods does the FHWA guide Systems Engineering for ITS name as the fundamental ways to verify a requirement?
-- expect: [["analysis"], ["demonstration"], ["inspection"], ["test"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('verification method')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('verification method')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-05
-- question: How many verification methods does the FHWA guide Systems Engineering for ITS name as the fundamental ways to verify a requirement?
-- expect: [[4]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('verification method')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('verification method')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-systems-engineering-06
-- question: Which quality attributes of good requirements does Table 5 of the FHWA guide Systems Engineering for ITS list?
-- expect: [["clear"], ["complete"], ["correct"], ["feasible"], ["necessary"], ["verifiable"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('quality attribute')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('quality attribute')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-07
-- question: Which requirement classes do the requirements developers identify when they elicit requirements, according to the FHWA guide Systems Engineering for ITS?
-- expect: [["environmental requirement"], ["maintenance requirement"], ["operational requirement"], ["performance requirement"], ["security requirement"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirement class')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirement class')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-08
-- question: Which red flag words does the FHWA guide Systems Engineering for ITS give for the quality attribute clear?
-- expect: [["and/or"], ["etc."], ["optimum"], ["real-time"], ["user friendly"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('clear')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('clear')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('red flag word')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('red flag word')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-09
-- question: Which term does EIA Standard 632 define as something that governs what, how well, and under what conditions a product will achieve a given purpose?
-- expect: [["requirement"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%governs what, how well, and under what conditions%')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-10
-- question: Which requirements management tools does the FHWA guide Systems Engineering for ITS name for large complex ITS projects?
-- expect: [["DOORS"], ["Requisite-Pro"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('requirements management tool')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('requirements management tool')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-11
-- question: Which artifacts have forward traceability from the system requirements in Table 6 of the FHWA guide Systems Engineering for ITS?
-- expect: [["high-level design modules"], ["low-level design specifications"], ["system verification tests"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('system requirements')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('system requirements')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('forward traceability')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('forward traceability')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-12
-- question: Which step follows analysis in the basic steps of requirements definition of the FHWA guide Systems Engineering for ITS?
-- expect: [["documentation"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('basic steps of requirements definition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('basic steps of requirements definition')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('analysis')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('analysis')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  JOIN item_position p ON f.predicate = 'rdf:_' || (p.n + 1))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-13
-- question: Which step comes directly before management in the basic steps of requirements definition of the FHWA guide Systems Engineering for ITS?
-- expect: [["validation"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('basic steps of requirements definition')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('basic steps of requirements definition')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('management')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('management')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  JOIN item_position p ON f.predicate = 'rdf:_' || (p.n - 1))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-systems-engineering-14
-- question: Does the FHWA Regulation require requirements for the ITS projects that the Highway Trust Fund funds?
-- expect: [["yes"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fhwa regulation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fhwa regulation')),
other(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('its project')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('its project')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('require')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('require'))
SELECT 'yes' AS answer WHERE EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS (SELECT 1 FROM anchor) AND NOT EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)));

-- CQ: CQ-ENG-mechanics-01
-- question: Which strain measures does the DAMASK 3.1.0 how-to Stress and Strain Measures compute?
-- expect: [["Euler–Almansi strain"], ["Green–Lagrange strain"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('strain measure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('strain measure')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-02
-- question: Which stress measures does the DAMASK 3.1.0 how-to Stress and Strain Measures compute?
-- expect: [["2nd Piola–Kirchhoff stress"], ["Cauchy stress"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('stress measure')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('stress measure')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-03
-- question: Which quantity does DAMASK compute from the stress and strain measures under the assumption of monotonous elastic loading?
-- expect: [["strain energy density"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%monotonous elastic loading%')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-04
-- question: How many nodes does the model of the OpenSees Example 1.1 truss example hold?
-- expect: [[4]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('node')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('node')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-mechanics-05
-- question: How many truss elements does the model of the OpenSees Example 1.1 truss example hold?
-- expect: [[3]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('truss element')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('truss element')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-mechanics-06
-- question: Which solution algorithm does the OpenSees Example 1.1 truss example use?
-- expect: [["Linear"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('solution algorithm')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('solution algorithm')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-07
-- question: Which integrator does the OpenSees Example 1.1 truss example use to advance the solution?
-- expect: [["LoadControl"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('integrator')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('integrator')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-08
-- question: Which system of equations does the OpenSees Example 1.1 truss example use?
-- expect: [["BandSPD"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('system of equations', 'system')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('system of equations', 'system')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-09
-- question: Which units does the OpenSees Example 1.1 truss example use?
-- expect: [["in"], ["kips"], ["sec"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('example 1.1', 'truss example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('example 1.1', 'truss example')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('unit')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('unit')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-10
-- question: Which peridynamics pair styles does the LAMMPS how-to Peridynamics list?
-- expect: [["peri/eps"], ["peri/lps"], ["peri/pmb"], ["peri/ves"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('pair style', 'peridynamics pair style')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('pair style', 'peridynamics pair style')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-11
-- question: Which constitutive models does the LAMMPS how-to Peridynamics describe?
-- expect: [["elastic-plastic solid model"], ["linear peridynamic solid model"], ["prototype microelastic brittle model"], ["viscoelastic solid model"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('constitutive model')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('constitutive model')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-12
-- question: Which optional LAMMPS package holds the peridynamics styles?
-- expect: [["PERI"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('peridynamics style')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('peridynamics style')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('package')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('package')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mechanics-13
-- question: Which constitutive model does the pair style of the minimal example of the LAMMPS how-to Peridynamics implement?
-- expect: [["prototype microelastic brittle model"]]
WITH RECURSIVE step0(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('minimal example')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('minimal example')),
kind1_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('pair style')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('pair style')),
kind1(entity_id) AS (
  SELECT entity_id FROM kind1_term
  UNION SELECT f.subject FROM current_fact f JOIN kind1 k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind1_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind1 k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind1_term),
step1(entity_id) AS (
  SELECT m.entity_id FROM kind1_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM step0))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM step0))),
kind2_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('constitutive model')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('constitutive model')),
kind2(entity_id) AS (
  SELECT entity_id FROM kind2_term
  UNION SELECT f.subject FROM current_fact f JOIN kind2 k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind2_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind2 k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind2_term),
step2(entity_id) AS (
  SELECT m.entity_id FROM kind2_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM step1))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM step1))),
answer(entity_id) AS (SELECT entity_id FROM step2)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-01
-- question: Which critical elements of effective aviation safety oversight does the IASA program assess?
-- expect: [["licensing, certification, authorization, and approval obligations"], ["primary aviation legislation"], ["resolution of safety concerns"], ["specific operating regulations"], ["state civil aviation system and safety oversight functions"], ["surveillance obligations"], ["technical guidance, tools and the provision of safety critical information"], ["technical personnel qualification and training"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('critical element')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('critical element')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-02
-- question: How many critical elements of effective aviation safety oversight does the ICAO Document 9734 give?
-- expect: [[8]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('critical element')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('critical element')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-aeronautics-03
-- question: Which ICAO document holds the critical elements of effective aviation safety oversight?
-- expect: [["Safety Oversight Manual"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('critical elements of effective aviation safety oversight', 'critical element')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('critical elements of effective aviation safety oversight', 'critical element')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('icao document', 'document')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('icao document', 'document')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-04
-- question: Which organization of the United Nations sets the international aviation safety standards?
-- expect: [["International Civil Aviation Organization"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('united nations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('united nations')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('organization')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('organization')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-05
-- question: Whose ability to adhere to the international safety standards does the IASA program assess?
-- expect: [["country"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iasa program')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iasa program')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('assess')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('assess')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-06
-- question: Does the IASA program assess the ability of an individual air carrier?
-- expect: [["no"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iasa program')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iasa program')),
other(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('individual air carrier', 'air carrier')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('individual air carrier', 'air carrier')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('assess')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('assess'))
SELECT 'yes' AS answer WHERE EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS (SELECT 1 FROM anchor) AND NOT EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)));

-- CQ: CQ-ENG-aeronautics-07
-- question: Which FAA division administers the IASA program?
-- expect: [["International Programs and Policy Division"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iasa program')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iasa program')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('administer')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('administer')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-08
-- question: Which FAA office supports the division that administers the IASA program?
-- expect: [["Office of International Aviation"]]
WITH RECURSIVE step0(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iasa program')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iasa program')),
relation1(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('administer')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('administer')),
step1(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step0 s ON f.subject = s.entity_id
  JOIN relation1 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN step0 s ON f.object = s.entity_id
  JOIN relation1 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'),
relation2(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('support')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('support')),
step2(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step1 s ON f.subject = s.entity_id
  JOIN relation2 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN step1 s ON f.object = s.entity_id
  JOIN relation2 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'),
answer(entity_id) AS (SELECT entity_id FROM step2)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-09
-- question: Which FAA service holds the division that administers the IASA program?
-- expect: [["Flight Standards Service"]]
WITH RECURSIVE step0(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('iasa program')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('iasa program')),
relation1(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('administer')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('administer')),
step1(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step0 s ON f.subject = s.entity_id
  JOIN relation1 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN step0 s ON f.object = s.entity_id
  JOIN relation1 r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'),
step2(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step1 p ON f.subject = p.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.subject FROM current_fact f JOIN step1 p ON f.object = p.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('service')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('service')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (
  SELECT entity_id FROM step2 INTERSECT SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-10
-- question: Which FAA organization holds the Flight Standards Service?
-- expect: [["Associate Administrator for Aviation Safety"]]
WITH RECURSIVE step0(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('flight standards service')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('flight standards service')),
step1(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN step0 p ON f.subject = p.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.subject FROM current_fact f JOIN step0 p ON f.object = p.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (SELECT entity_id FROM step1)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-11
-- question: Which ICAO convention holds the international standards and recommended practices?
-- expect: [["Chicago Convention"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('recommended practices', 'international standards')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('recommended practices', 'international standards')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('convention')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('convention')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-aeronautics-12
-- question: Which subjects of the standards and practices of the Chicago Convention does the IASA program page name?
-- expect: [["airworthiness of aircraft"], ["operation of aircraft"], ["personnel licensing"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('chicago convention')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('chicago convention')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('subject')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('subject')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-01
-- question: Which authors wrote the textbook Fundamentals of Numerical Computation?
-- expect: [["Richard J. Braun"], ["Tobin A. Driscoll"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('author', 'wrote')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('author', 'wrote')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-02
-- question: Which programming languages does the online edition of Fundamentals of Numerical Computation offer?
-- expect: [["Julia"], ["MATLAB"], ["Python"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('programming language')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('programming language')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-03
-- question: How many numbered chapters does Fundamentals of Numerical Computation hold?
-- expect: [[13]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('chapter')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('chapter')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-mathematics-04
-- question: Which chapter is chapter 6 of Fundamentals of Numerical Computation?
-- expect: [["Initial-value problems for ODEs"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  WHERE f.predicate = 'rdf:_6')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-05
-- question: Which chapter is chapter 8 of Fundamentals of Numerical Computation?
-- expect: [["Krylov methods in linear algebra"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  WHERE f.predicate = 'rdf:_8')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-06
-- question: Which chapter follows the chapter Linear systems of equations in Fundamentals of Numerical Computation?
-- expect: [["Overdetermined linear systems"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('linear systems of equations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('linear systems of equations')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  JOIN item_position p ON f.predicate = 'rdf:_' || (p.n + 1))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-07
-- question: Which chapter comes directly before the chapter Diffusion equations in Fundamentals of Numerical Computation?
-- expect: [["Boundary-value problems"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('diffusion equations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('diffusion equations')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  JOIN item_position p ON f.predicate = 'rdf:_' || (p.n - 1))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-08
-- question: Which chapter number does the chapter Roots of nonlinear equations have in Fundamentals of Numerical Computation?
-- expect: [[4]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('roots of nonlinear equations')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('roots of nonlinear equations')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_')
SELECT DISTINCT n FROM item_position;

-- CQ: CQ-ENG-mathematics-09
-- question: Which chapters lie between chapter 7 and chapter 10 of Fundamentals of Numerical Computation?
-- expect: [["Global function approximation"], ["Krylov methods in linear algebra"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'
    AND CAST(substr(f.predicate, 6) AS INTEGER) > 7
    AND CAST(substr(f.predicate, 6) AS INTEGER) < 10)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-10
-- question: Which back matter parts does Fundamentals of Numerical Computation hold?
-- expect: [["appendices"], ["glossary"], ["index"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('back matter')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('back matter')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-11
-- question: Which front matter parts does Fundamentals of Numerical Computation hold?
-- expect: [["how to use this book"], ["key language differences"], ["preface"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('front matter')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('front matter')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-mathematics-12
-- question: Does the online edition of Fundamentals of Numerical Computation offer a Python version?
-- expect: [["yes"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('fundamentals of numerical computation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('fundamentals of numerical computation')),
other(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('python')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('python'))
SELECT 'yes' AS answer WHERE EXISTS (
    SELECT 1 FROM current_fact f
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS (SELECT 1 FROM anchor) AND NOT EXISTS (
    SELECT 1 FROM current_fact f
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)));

-- CQ: CQ-ENG-physics-01
-- question: Which method does EnergyPlus 24.1 use to calculate conduction transfer functions?
-- expect: [["state space method"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('conduction transfer function', 'energyplus')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('conduction transfer function', 'energyplus')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('method')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('method')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-02
-- question: Which method did BLAST use to calculate conduction transfer functions?
-- expect: [["Laplace method"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('blast')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('blast')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('method')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('method')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-03
-- question: Which elements replace the higher order terms of a response factor solution with flux history terms, according to the EnergyPlus Engineering Reference?
-- expect: [["conduction transfer function"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%flux history terms%')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-physics-04
-- question: Which allowable choices does EnergyPlus 24.1 give for the field Number of Timesteps per Hour?
-- expect: [["1"], ["10"], ["12"], ["15"], ["2"], ["20"], ["3"], ["30"], ["4"], ["5"], ["6"], ["60"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('number of timesteps per hour')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('number of timesteps per hour')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('allowable choice')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('allowable choice')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-05
-- question: Which terrain values does EnergyPlus 24.1 accept in the field Terrain of the Building object?
-- expect: [["City"], ["Country"], ["Ocean"], ["Suburbs"], ["Urban"]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terrain value')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terrain value')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
answer(entity_id) AS (SELECT entity_id FROM kind_member)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-physics-06
-- question: Which terrain description does EnergyPlus 24.1 give for the terrain value Ocean?
-- expect: [["Ocean, Bayou flat country"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('ocean')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('ocean')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terrain description')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terrain description')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-07
-- question: Which standard defines the BESTEST validation of the Modelica Buildings library?
-- expect: [["ANSI/ASHRAE Standard 140-2007"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('bestest validation', 'bestest')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('bestest validation', 'bestest')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('standard')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('standard')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-physics-08
-- question: Which model is the basic model of the BESTEST package of the Modelica Buildings library?
-- expect: [["Case600FF"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('bestest package', 'bestest')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('bestest package', 'bestest')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('basic model')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('basic model')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-09
-- question: Which PI controller controls heating and cooling in the BESTEST models of the Modelica Buildings library?
-- expect: [["LimPID"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('bestest models', 'bestest')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('bestest models', 'bestest')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('pi controller', 'controller')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('pi controller', 'controller')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-physics-10
-- question: Which quantities does the BESTEST script of the Modelica Buildings library compare for free floating cases?
-- expect: [["annual hourly integrated maximum zone air temperature"], ["annual hourly integrated minimum zone air temperature"], ["annual mean zone air temperature"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('free floating cases', 'free floating case')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('free floating cases', 'free floating case')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('compare')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('compare')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-physics-11
-- question: Which number of states in a reference material does the constant nStaRef of the BESTEST package give?
-- expect: [[6]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('nstaref')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('nstaref')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('number of states')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('number of states')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT CAST(v.value AS INTEGER) FROM (
  SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
  UNION SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.object_kind = 'literal' AND f.predicate IN ('rdf:value')) v
WHERE v.value GLOB '[0-9]*';

-- CQ: CQ-ENG-physics-12
-- question: Does EnergyPlus scale the matrix row norm when it calculates L for the exponential matrix?
-- expect: [["no"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('energyplus')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('energyplus')),
other(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('matrix row norm')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('matrix row norm')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('scale')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('scale'))
SELECT 'yes' AS answer WHERE EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)))
UNION ALL
SELECT 'no' AS answer WHERE EXISTS (SELECT 1 FROM anchor) AND NOT EXISTS (
    SELECT 1 FROM current_fact f JOIN relation_property r ON f.predicate = r.entity_id
    WHERE (f.subject IN (SELECT entity_id FROM anchor) AND f.object IN (SELECT entity_id FROM other))
       OR (f.object IN (SELECT entity_id FROM anchor) AND f.subject IN (SELECT entity_id FROM other)));

-- CQ: CQ-ENG-architecture-and-heritage-01
-- question: Which steps make up the six-step process of architectural programming of the WBDG?
-- expect: [["determine quantitative requirements"], ["establish goals and objectives"], ["gather relevant information"], ["identify strategies"], ["research the project type"], ["summarize the program"]]
WITH RECURSIVE whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('six-step process')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('six-step process')),
answer(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-02
-- question: Which step follows establish goals and objectives in the six-step process of architectural programming of the WBDG?
-- expect: [["gather relevant information"]]
WITH RECURSIVE list_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('six-step process')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('six-step process')),
item_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('establish goals and objectives')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('establish goals and objectives')),
item_position(n) AS (
  SELECT CAST(substr(f.predicate, 6) AS INTEGER) FROM current_fact f
  JOIN list_term s ON f.subject = s.entity_id JOIN item_term i ON f.object = i.entity_id
  WHERE substr(f.predicate, 1, 5) = 'rdf:_'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN list_term s ON f.subject = s.entity_id
  JOIN item_position p ON f.predicate = 'rdf:_' || (p.n + 1))
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-03
-- question: Which categories of goals does the programmer address in the step establish goals and objectives of the WBDG six-step process?
-- expect: [["economic goals"], ["form and image goals"], ["function goals"], ["management goals"], ["organizational goals"], ["time goals"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('establish goals and objectives')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('establish goals and objectives')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('goal')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('goal')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-04
-- question: How many standards does the Secretary of the Interior's Standards and Guidelines for Architectural and Engineering Documentation give?
-- expect: [[4]]
WITH RECURSIVE kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('standard')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('standard')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
whole(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('standards and guidelines for architectural and engineering documentation')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('standards and guidelines for architectural and engineering documentation')),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN whole w ON f.object = w.entity_id
  WHERE f.predicate IN ('dct:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN whole w ON f.subject = w.entity_id
  WHERE f.predicate IN ('dct:hasPart', 'obo:BFO_0000051')),
answer(entity_id) AS (
  SELECT entity_id FROM kind_member INTERSECT SELECT entity_id FROM part)
SELECT count(DISTINCT entity_id) FROM answer;

-- CQ: CQ-ENG-architecture-and-heritage-05
-- question: Which standard for architectural and engineering documentation requires materials that are readily reproducible, durable, and in standard sizes?
-- expect: [["Standard III"]]
WITH RECURSIVE answer(entity_id) AS (
  SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%readily reproducible, durable, and in standard sizes%')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-06
-- question: Which direct superclasses does CIDOC CRM 7.1.3 give to the class Human-Made Object?
-- expect: [["Physical Human-Made Thing"], ["Physical Object"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('human-made object')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('human-made object')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-07
-- question: Which classes are ancestors of the class Human-Made Object in CIDOC CRM 7.1.3?
-- expect: [["CRM Entity"], ["Human-Made Thing"], ["Legal Object"], ["Persistent Item"], ["Physical Human-Made Thing"], ["Physical Object"], ["Physical Thing"], ["Thing"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('human-made object')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('human-made object')),
ancestor(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'
  UNION SELECT f.object FROM current_fact f JOIN ancestor x ON f.subject = x.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subClassOf'),
answer(entity_id) AS (SELECT entity_id FROM ancestor EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-08
-- question: Which class does CIDOC CRM 7.1.3 give as the domain of the property has produced?
-- expect: [["Production"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('has produced')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('has produced')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:domain')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-09
-- question: Which class does CIDOC CRM 7.1.3 give as the range of the property has produced?
-- expect: [["Physical Human-Made Thing"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('has produced')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('has produced')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:range')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-10
-- question: Which superproperties does CIDOC CRM 7.1.3 give to the property has produced?
-- expect: [["brought into existence"], ["has modified"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('has produced')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('has produced')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  WHERE f.origin = 'asserted' AND f.predicate = 'rdfs:subPropertyOf')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-11
-- question: Which establishment year does the Jamaica National Heritage Trust give for the Mona Estate?
-- expect: [[1681]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('mona estate')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('mona estate')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('establishment year', 'establish')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('establishment year', 'establish')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT CAST(v.value AS INTEGER) FROM (
  SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal') v
WHERE v.value GLOB '[0-9]*';

-- CQ: CQ-ENG-architecture-and-heritage-12
-- question: Which architectural style does Mona Great House have?
-- expect: [["Jamaican Georgian architecture"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('mona great house')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('mona great house')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('architectural style')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('architectural style')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-13
-- question: How many rooms does Mona Great House have?
-- expect: [[13]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('mona great house')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('mona great house')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('room')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('room')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT CAST(v.value AS INTEGER) FROM (
  SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal') v
WHERE v.value GLOB '[0-9]*';

-- CQ: CQ-ENG-architecture-and-heritage-14
-- question: Which railway does the VIA Rail - Canadian National Railway Station at Churchill serve as the terminus of?
-- expect: [["Hudson Bay Railway"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('via rail - canadian national railway station', 'canadian national railway station')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('via rail - canadian national railway station', 'canadian national railway station')),
relation_property(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('terminus')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('terminus')),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor s ON f.subject = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity'
  UNION SELECT f.subject FROM current_fact f JOIN anchor s ON f.object = s.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'entity')
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION
SELECT f.object AS value FROM current_fact f JOIN anchor a ON f.subject = a.entity_id
  JOIN relation_property r ON f.predicate = r.entity_id WHERE f.object_kind = 'literal'
ORDER BY 1;

-- CQ: CQ-ENG-architecture-and-heritage-15
-- question: Which act gives the heritage designation of the VIA Rail - Canadian National Railway Station at Churchill?
-- expect: [["Heritage Railway Stations Protection Act"]]
WITH RECURSIVE anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('via rail - canadian national railway station', 'canadian national railway station')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('via rail - canadian national railway station', 'canadian national railway station')),
kind_term(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) IN ('act')
  UNION SELECT subject FROM current_fact WHERE predicate = 'rdfs:label' AND lower(object) IN ('act')),
kind(entity_id) AS (
  SELECT entity_id FROM kind_term
  UNION SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate = 'rdfs:subClassOf'),
kind_member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('rdf:type', 'rdfs:subClassOf')
  EXCEPT SELECT entity_id FROM kind_term),
linked(entity_id) AS (
  SELECT m.entity_id FROM kind_member m JOIN current_fact f
    ON (f.subject = m.entity_id AND f.object IN (SELECT entity_id FROM anchor))
    OR (f.object = m.entity_id AND f.subject IN (SELECT entity_id FROM anchor))),
answer(entity_id) AS (SELECT entity_id FROM linked EXCEPT SELECT entity_id FROM anchor)
SELECT DISTINCT l.label FROM answer x JOIN entity_label l ON l.entity_id = x.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

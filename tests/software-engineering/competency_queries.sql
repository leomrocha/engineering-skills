-- Competency queries of the software engineering knowledge base.
-- Questions: competency_questions.md. Expected answers: competency_expect.json.
-- `kb/ontology.py --db DB cq FILE` runs each block. A block starts with `-- CQ: ID` and holds the question
-- (`-- question:`) and the expected rows (`-- expect:`): one row for each value, in the order of `ORDER BY 1`.
-- Each query starts from the terms of the question: a form of an entity (view `entity_label`), a relation whose
-- label holds a word of the question, a phrase of a definition (view `entity_definition`) or the title of a
-- source document (view `passage_citation`).
-- Records of the knowledge base that the queries read:
-- 1. A member of a kind: a fact `skos:broader`, `rdfs:subClassOf` or `rdf:type` to the kind.
-- 2. A part of a whole: a fact `dcterms:isPartOf` (or BFO `part of`) to the whole, or a fact `dcterms:hasPart`
--    (or BFO `has part`) from the whole.
-- 3. A relation of the question: a fact whose predicate has a label with a word of the question.
-- 4. A statement of a source: the definition of the meaning of an entity, with the source title of the meaning.
-- 5. A term that a chapter names: a fact that cites a passage of the chapter, or a definition from the chapter.

-- CQ: CQ-SE-01
-- question: How does Principles of Data Engineering define data?
-- expect: [["Data is a fragment of reality captured by process."]]
SELECT DISTINCT d.definition FROM entity_label l
JOIN entity_definition d ON d.entity_id = l.entity_id
WHERE lower(l.label) = 'data' AND length(d.definition) > 0
  AND d.source_title LIKE '%Principles of Data Engineering'
ORDER BY 1;

-- CQ: CQ-SE-02
-- question: What is the aim of data engineering?
-- expect: [["first sight, then insight"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'data engineering'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%aim%')
SELECT DISTINCT coalesce(l.label, f.object) FROM current_fact f
JOIN anchor a ON f.subject = a.entity_id
JOIN rel r ON f.predicate = r.entity_id
LEFT JOIN entity_label l ON l.entity_id = f.object AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-03
-- question: Which three characteristics make the fluid nature of data engineering?
-- expect: [["ambiguity of aim"], ["availability of easy substitutes"], ["open-endedness of the search"]]
WITH anchor AS (SELECT entity_id FROM entity_label
  WHERE lower(label) IN ('fluid nature of data engineering', 'fluid nature')),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050'))
SELECT DISTINCT l.label FROM member m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-04
-- question: What is the enemy of data engineering?
-- expect: [["shallow curation"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'data engineering'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%enemy%'),
enemy(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%the enemy of data engineering%')
SELECT DISTINCT l.label FROM enemy m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-05
-- question: Which principles of data engineering does the book state?
-- expect: [["affordance"], ["anticipate errors"], ["expressive entities"], ["illuminate ambiguity"], ["meaningful fragments"], ["proportionate change"], ["root cause"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'principle% of data engineering'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT l.label FROM member m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-06
-- question: Which principle does the part Quality & reliability of the book develop, and how does the book state that principle?
-- expect: [["Instead of stopping with what works now, anticipate errors that may occur."], ["This is a principle of data engineering: Instead of stopping with what works now, anticipate errors that may occur."], ["anticipate errors"]]
WITH part AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) = 'quality & reliability'),
rel AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
kind AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'principle%'),
principle(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
typed(entity_id) AS MATERIALIZED (
  SELECT p.entity_id FROM principle p JOIN current_fact f ON f.subject = p.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT l.label FROM typed t JOIN entity_label l ON l.entity_id = t.entity_id WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT d.definition FROM typed t JOIN entity_definition d ON d.entity_id = t.entity_id
WHERE length(d.definition) > 0
ORDER BY 1;

-- CQ: CQ-SE-07
-- question: What is a meaningful fragment?
-- expect: [["a narrow table with a specific informational purpose"]]
SELECT DISTINCT rtrim(CASE WHEN lower(d.definition) LIKE 'a ' || lower(l.label) || ' is %'
  THEN substr(d.definition, length(l.label) + 7) ELSE d.definition END, '.')
FROM entity_label l JOIN entity_definition d ON d.entity_id = l.entity_id
WHERE lower(l.label) = 'meaningful fragment' AND length(d.definition) > 0
ORDER BY 1;

-- CQ: CQ-SE-08
-- question: Which three passes does entity processing apply?
-- expect: [["filter"], ["map"], ["reduce"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'entity processing'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%appl%'),
pass(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id)
SELECT DISTINCT l.label FROM pass m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-09
-- question: Which passes apply to an immutable business entity?
-- expect: [["filter"], ["map"], ["reduce"]]
WITH anchor AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'immutable%entity'),
pattern(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.object_kind = 'entity'),
rel AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%appl%'),
pass(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN pattern x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN pattern x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN pattern x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id)
SELECT DISTINCT l.label FROM (SELECT entity_id FROM pass EXCEPT SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate = 'rdfs:subClassOf') m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-10
-- question: What is affordance?
-- expect: [["the idea that a well-designed object shows how it should be used. Its opposite is a technical manual, and it is always contextual to the user."]]
SELECT DISTINCT CASE
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  WHEN lower(d.definition) LIKE 'a ' || lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 7)
  ELSE d.definition END
FROM entity_label l JOIN entity_definition d ON d.entity_id = l.entity_id
WHERE lower(l.label) = 'affordance' AND length(d.definition) > 0
ORDER BY 1;

-- CQ: CQ-SE-11
-- question: Which three planning artefacts does the chapter Anticipating questions name?
-- expect: [["chronological bus"], ["cumulative information diagram"], ["linear process diagram"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'planning artefact%'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Anticipating questions%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Anticipating questions%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Anticipating questions%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-12
-- question: Which three kinds of fault does the chapter Fault tolerance name?
-- expect: [["existence fault"], ["stability fault"], ["uniqueness fault"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'fault'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Fault tolerance%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Fault tolerance%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Fault tolerance%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-13
-- question: What does a test detect, and what does a monitored assumption detect?
-- expect: [["changes that make the logic unsafe"], ["failures in implemented logic"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) IN ('test', 'monitored assumption')),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%detect%')
SELECT DISTINCT coalesce(l.label, f.object) FROM current_fact f
JOIN anchor a ON f.subject = a.entity_id
JOIN rel r ON f.predicate = r.entity_id
LEFT JOIN entity_label l ON l.entity_id = f.object AND l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-14
-- question: Which steps make the standard load pattern?
-- expect: [["apply"], ["check"], ["stage"]]
WITH anchor(entity_id) AS (
  SELECT entity_id FROM entity_label WHERE lower(label) = 'standard load pattern'
  UNION SELECT entity_id FROM entity_definition WHERE lower(definition) LIKE '%the standard load pattern%'),
step(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050'))
SELECT DISTINCT l.label FROM step m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-15
-- question: Which principle does the part Efficient & stable pipeline of the book develop, and how does the essay Towards a theory of data engineering state it?
-- expect: [["When little changes in business reality, little should change in the data pipeline."], ["proportionate change"]]
WITH part AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) = 'efficient & stable pipeline'),
rel AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
kind AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'principle%'),
principle(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
typed(entity_id) AS MATERIALIZED (
  SELECT p.entity_id FROM principle p JOIN current_fact f ON f.subject = p.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT l.label FROM typed t JOIN entity_label l ON l.entity_id = t.entity_id WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT d.definition FROM typed t JOIN entity_definition d ON d.entity_id = t.entity_id
WHERE length(d.definition) > 0 AND d.source_title LIKE 'Towards a theory of data engineering%'
ORDER BY 1;

-- CQ: CQ-SE-16
-- question: Which four steps of troubleshooting does the chapter When things go wrong name?
-- expect: [["canvass the symptoms"], ["check the final effect"], ["diagnose the root cause"], ["identify the trigger"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'troubleshooting'),
step(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'When things go wrong%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'When things go wrong%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'When things go wrong%'),
answer AS (SELECT entity_id FROM step INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-17
-- question: Which seven engagement principles does the chapter Working with stakeholders name?
-- expect: [["Anchor a vision"], ["Design for workflows"], ["Focus on trust"], ["Gather around the solution"], ["Lead by listening"], ["Own the business intent"], ["Spot the 20%"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'engagement principle%'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Working with stakeholders%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Working with stakeholders%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Working with stakeholders%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-18
-- question: Which aspect of quality of the closing essay Hallmarks of quality holds anticipating errors, and which part of the book develops the principle anticipate errors?
-- expect: [["Quality & reliability"], ["error handling"]]
WITH principle AS MATERIALIZED (SELECT entity_id FROM entity_label
  WHERE lower(label) IN ('anticipating errors', 'anticipate errors')),
kind AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'aspect%of quality'),
holder(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN principle x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.object FROM current_fact f JOIN principle x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
aspect(entity_id) AS MATERIALIZED (
  SELECT h.entity_id FROM holder h JOIN current_fact f ON f.subject = h.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
rel AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
part(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN principle x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.object FROM current_fact f JOIN principle x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
answer AS MATERIALIZED (SELECT entity_id FROM aspect UNION SELECT entity_id FROM part),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT l.label FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title LIKE 'Closing essay: Hallmarks of quality%' OR d.source_title LIKE 'The principles of data engineering%')
ORDER BY 1;

-- CQ: CQ-SE-19
-- question: In which four sheets does the data engineering contract set out its specification?
-- expect: [["Files"], ["Pipelines"], ["Tables"], ["Tests and assumptions"]]
WITH RECURSIVE anchor AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) = 'data engineering contract'),
part(entity_id) AS MATERIALIZED (
  SELECT entity_id FROM anchor
  UNION
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION
  SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
kind AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) = 'sheet'),
sheet(entity_id) AS MATERIALIZED (
  SELECT p.entity_id FROM part p JOIN current_fact f ON f.subject = p.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT l.label FROM sheet m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-20
-- question: Which expectation of the data engineering contract does no tool of the survey provide?
-- expect: [["Abort when changed rows exceed a threshold"]]
WITH RECURSIVE anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'data engineering contract'),
part(entity_id) AS (
  SELECT entity_id FROM anchor
  UNION
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION
  SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
kind AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'expectation'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%provide%'),
expectation(entity_id) AS (
  SELECT p.entity_id FROM part p JOIN current_fact f ON f.subject = p.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
answer AS (
  SELECT e.entity_id FROM expectation e WHERE NOT EXISTS (
    SELECT 1 FROM current_fact f JOIN rel r ON f.predicate = r.entity_id WHERE f.object = e.entity_id))
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-21
-- question: Which three statements does the essay Towards a theory of data engineering give as statements about data engineering, not about a technology?
-- expect: [["A primary key holds the relationship between a data record and business reality."], ["Development is a shadow of production."], ["When little changes in business reality, little should change in the data pipeline."]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'statement%about data engineering'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type'))
SELECT DISTINCT d.definition FROM member m JOIN entity_definition d ON d.entity_id = m.entity_id
WHERE length(d.definition) > 0 AND d.source_title LIKE 'Towards a theory of data engineering%'
ORDER BY 1;

-- CQ: CQ-SE-22
-- question: Which Kimball subsystem does the data engineering contract name as the source of the expectation "Write only the rows that changed", and which tool of the survey provides that expectation in full?
-- expect: [["Oracle"], ["change data capture"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'write only the rows that changed'),
src AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%source%'),
full_rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%provide%full%'),
answer(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN src r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id JOIN full_rel r ON f.predicate = r.entity_id)
SELECT max(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
GROUP BY lower(l.label)
ORDER BY 1;

-- CQ: CQ-SE-23
-- question: Which sources in Kimball does the data engineering contract give for the expectations that dbt provides in full?
-- expect: [["job scheduler"], ["lineage and dependency"], ["problem escalation"], ["quality screen"]]
WITH anchor AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) = 'dbt'),
src AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%source%'),
full_rel AS MATERIALIZED (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%provide%full%'),
expectation(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN full_rel r ON f.predicate = r.entity_id),
answer(entity_id) AS MATERIALIZED (
  SELECT f.object FROM current_fact f JOIN expectation x ON f.subject = x.entity_id JOIN src r ON f.predicate = r.entity_id)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-24
-- question: Which statement of the essay Towards a theory of data engineering does the chapter CI/CD name as the principle of CI/CD in data engineering, and over which three items does the chapter state it?
-- expect: [["fidelity of code"], ["fidelity of data"], ["fidelity of environments"], ["fidelity of infrastructure"]]
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'ci/cd'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%principle%'),
statement(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
item(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN statement x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN statement x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
answer AS (SELECT entity_id FROM statement UNION SELECT entity_id FROM item)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-25
-- question: How does the course Requirements Engineering I, chapter 1, define requirements engineering?
-- expect: [["the systematic and disciplined approach to the specification and management of requirements with the goal of understanding the stakeholders’ desires and needs and minimizing the risk of delivering a system that does not meet these desires and needs"]]
SELECT DISTINCT lower(trim(CASE
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  WHEN lower(d.definition) LIKE lower(l.label) || ' means %' THEN substr(d.definition, length(l.label) + 8)
  ELSE d.definition END, ' .“”"'))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('requirements engineering') AND length(d.definition) > 0
  AND d.source_title LIKE 'Requirements Engineering I, chapter 1%'
ORDER BY 1;

-- CQ: CQ-SE-26
-- question: Which eight steps does the Quality Attribute Workshop (QAW) have in the report Quality Attribute Workshops (QAWs), Third Edition?
-- expect: [["architectural plan presentation"], ["business/mission presentation"], ["identification of architectural drivers"], ["qaw presentation and introductions"], ["scenario brainstorming"], ["scenario consolidation"], ["scenario prioritization"], ["scenario refinement"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('quality attribute workshop', 'qaw')),
member(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Quality Attribute Workshops (QAWs), Third Edition%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Quality Attribute Workshops (QAWs), Third Edition%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Quality Attribute Workshops (QAWs), Third Edition%'),
step_kind AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) = 'qaw step'),
step(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN step_kind x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
answer AS (SELECT entity_id FROM step INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT lower(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-27
-- question: Which five views does The 4+1 View Model of Software Architecture have?
-- expect: [["development view"], ["logical view"], ["physical view"], ["process view"], ["scenario"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE '4+1 view model%'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE '%The 4+1 View Model of Software Architecture%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE '%The 4+1 View Model of Software Architecture%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE '%The 4+1 View Model of Software Architecture%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT lower(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-28
-- question: Which three components does the model of software architecture in Foundations for the Study of Software Architecture have?
-- expect: [["architectural element"], ["architectural form"], ["rationale"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('software architecture', 'model of software architecture')),
member(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Foundations for the Study of Software Architecture%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Foundations for the Study of Software Architecture%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Foundations for the Study of Software Architecture%'),
required AS (SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE f.predicate = 'dcterms:requires' AND p.title LIKE 'Foundations for the Study of Software Architecture%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named EXCEPT SELECT object FROM required),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title LIKE 'Foundations for the Study of Software Architecture%')
ORDER BY 1;

-- CQ: CQ-SE-29
-- question: How does the report Use of the Architecture Tradeoff Analysis Method (ATAM) in the Acquisition of Software-Intensive Systems define a sensitivity point?
-- expect: [["properties of one or more components (and/or component relationships) that are critical for achieving a particular quality attribute response"]]
SELECT DISTINCT lower(trim(CASE
  WHEN lower(substr(d.definition, 1, instr(d.definition || ' (i.e.', ' (i.e.') - 1)) LIKE lower(l.label) || ' is %' THEN substr(substr(d.definition, 1, instr(d.definition || ' (i.e.', ' (i.e.') - 1), length(l.label) + 5)
  WHEN lower(substr(d.definition, 1, instr(d.definition || ' (i.e.', ' (i.e.') - 1)) LIKE lower(l.label) || ' means %' THEN substr(substr(d.definition, 1, instr(d.definition || ' (i.e.', ' (i.e.') - 1), length(l.label) + 8)
  ELSE substr(d.definition, 1, instr(d.definition || ' (i.e.', ' (i.e.') - 1) END, ' .“”"'))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('sensitivity point') AND length(d.definition) > 0
  AND d.source_title LIKE 'Use of the Architecture Tradeoff Analysis Method (ATAM) in the Acquisition of Software-Intensive Systems%'
ORDER BY 1;

-- CQ: CQ-SE-30
-- question: NIST SP 500-235 defines cyclomatic complexity for each module with a formula over the control flow graph. Which formula is it?
-- expect: [["e - n + 2"]]
WITH stated(text) AS (
  SELECT lower(d.definition) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
  WHERE lower(l.label) = 'cyclomatic complexity' AND d.source_title LIKE '%NIST SP 500-235%'
  UNION SELECT lower(f.object) FROM current_fact f JOIN entity_label l ON l.entity_id = f.subject
  JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE lower(l.label) = 'cyclomatic complexity' AND f.object_kind = 'literal' AND p.title LIKE '%NIST SP 500-235%'),
tail(text) AS (SELECT CASE WHEN instr(text, ' to be ') > 0 THEN substr(text, instr(text, ' to be ') + 7) ELSE text END FROM stated)
SELECT DISTINCT trim(substr(text, 1, instr(text || ',', ',') - 1), ' .') FROM tail WHERE length(text) > 0
ORDER BY 1;

-- CQ: CQ-SE-31
-- question: How does the guidance Computer Software Assurance for Production and Quality Management System Software define error guessing?
-- expect: [["a test design technique in which test cases are derived on the basis of the tester’s knowledge of past failures or general knowledge of failure modes"]]
SELECT DISTINCT lower(trim(CASE
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  WHEN lower(d.definition) LIKE lower(l.label) || ' means %' THEN substr(d.definition, length(l.label) + 8)
  ELSE d.definition END, ' .“”"'))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('error guessing') AND length(d.definition) > 0
  AND d.source_title LIKE 'Computer Software Assurance for Production and Quality Management System Software%'
ORDER BY 1;

-- CQ: CQ-SE-32
-- question: Which code coverage criterion does NPR 7150.2D set for the test coverage of safety-critical software components?
-- expect: [["modified condition/decision coverage"]]
WITH said(text) AS MATERIALIZED (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE '%NPR 7150.2D%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE '%NPR 7150.2D%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE '%NPR 7150.2D%'),
criterion AS MATERIALIZED (SELECT DISTINCT entity_id, lower(label) AS label FROM entity_label WHERE entity_id IN (
  SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%coverage%'
  AND lower(label) NOT IN ('coverage', 'code coverage', 'test coverage', 'coverage criterion', 'code coverage criterion'))),
answer AS MATERIALIZED (SELECT DISTINCT c.entity_id FROM criterion c JOIN said s ON instr(s.text, c.label) > 0
  WHERE s.text LIKE '%safety-critical%' AND s.text LIKE '%coverage%'),
pick AS (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND d.source_title LIKE '%NPR 7150.2D%' AND lower(l.label) NOT IN ('coverage', 'code coverage', 'test coverage', 'coverage criterion', 'code coverage criterion')
ORDER BY 1;

-- CQ: CQ-SE-33
-- question: Which eight laws of software evolution does Metrics and Laws of Software Evolution - The Nineties View list?
-- expect: [["conservation of familiarity"], ["conservation of organisational stability"], ["continuing change"], ["continuing growth"], ["declining quality"], ["feedback system"], ["increasing complexity"], ["self regulation"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE 'law%of software evolution'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Metrics and Laws of Software Evolution - The Nineties View%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Metrics and Laws of Software Evolution - The Nineties View%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Metrics and Laws of Software Evolution - The Nineties View%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT replace(lower(l.label), 'law of ', '') FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-34
-- question: Which three kinds of version control system does the section About Version Control of Pro Git describe?
-- expect: [["centralized version control system"], ["distributed version control system"], ["local version control system"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('version control system')),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Pro Git%About Version Control'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Pro Git%About Version Control' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Pro Git%About Version Control'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title LIKE 'Pro Git%About Version Control')
ORDER BY 1;

-- CQ: CQ-SE-35
-- question: Which five Scrum values does The 2020 Scrum Guide name?
-- expect: [["commitment"], ["courage"], ["focus"], ["openness"], ["respect"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE 'scrum value%'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
pillar AS (SELECT f.subject FROM current_fact f JOIN entity_label l ON l.entity_id = f.object
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type') AND lower(l.label) = 'scrum pillar'),
pick AS MATERIALIZED (SELECT entity_id FROM member EXCEPT SELECT subject FROM pillar),
name(entity_id, label, editions) AS MATERIALIZED (
  SELECT l.entity_id, lower(l.label), count(DISTINCT d.source_title) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
  WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en' AND d.source_title LIKE 'The 2020 Scrum Guide%'
  GROUP BY l.entity_id, lower(l.label))
SELECT DISTINCT label FROM name n
WHERE editions > 3 AND editions = (SELECT max(editions) FROM name m WHERE m.entity_id = n.entity_id)
ORDER BY 1;

-- CQ: CQ-SE-36
-- question: Which four metrics are the four keys of DORA in the Accelerate State of DevOps Report 2024?
-- expect: [["change fail rate"], ["change lead time"], ["deployment frequency"], ["failed deployment recovery time"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE '%four keys%'),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Accelerate State of DevOps Report 2024%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Accelerate State of DevOps Report 2024%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Accelerate State of DevOps Report 2024%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title = 'Accelerate State of DevOps Report 2024')
ORDER BY 1;

-- CQ: CQ-SE-37
-- question: Which four practice groups does the Secure Software Development Framework (SSDF) Version 1.1 of NIST SP 800-218 have, and which code does each group have?
-- expect: [["po: prepare the organization"], ["ps: protect the software"], ["pw: produce well-secured software"], ["rv: respond to vulnerabilities"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('secure software development framework', 'ssdf', 'practice group')),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE '%NIST SP 800-218%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE '%NIST SP 800-218%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE '%NIST SP 800-218%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT lower(c.label) || ': ' || lower(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
JOIN entity_label c ON c.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en' AND length(c.label) = 2 AND c.label = upper(c.label)
ORDER BY 1;

-- CQ: CQ-SE-38
-- question: Which seven privacy threat categories does the acronym LINDDUN hold in Privacy Threats in Software Architectures?
-- expect: [["content unawareness"], ["detectability"], ["disclosure of information"], ["identifiability"], ["linkability"], ["non-repudiation"], ["policy and consent non-compliance"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('linddun')),
member(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
kind AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE 'privacy threat%'),
threat(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Privacy Threats in Software Architectures%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Privacy Threats in Software Architectures%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Privacy Threats in Software Architectures%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM threat INTERSECT SELECT entity_id FROM named),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title LIKE 'Privacy Threats in Software Architectures%')
ORDER BY 1;

-- CQ: CQ-SE-39
-- question: How does NASA-STD-8739.8B define software safety?
-- expect: [["the aspects of software engineering, system safety, and software assurance, that provide a systematic approach to identifying, analyzing, tracking, mitigating, and controlling hazards and hazardous functions of a system where software may contribute either to the hazard(s) or to its detection, mitigation or control, to ensure safe operation of the system"]]
SELECT DISTINCT lower(trim(CASE
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  WHEN lower(d.definition) LIKE lower(l.label) || ' means %' THEN substr(d.definition, length(l.label) + 8)
  ELSE d.definition END, ' .“”"'))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('software safety') AND length(d.definition) > 0
  AND d.source_title LIKE '%NASA-STD-8739.8B%'
ORDER BY 1;

-- CQ: CQ-SE-40
-- question: Which three common windowing patterns does The Dataflow Model describe?
-- expect: [["fixed window"], ["session window"], ["sliding window"]]
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE d.source_title LIKE 'The Dataflow Model%' AND length(d.definition) > 0
  AND l.form_type = 'canonical' AND l.language = 'en' AND lower(l.label) LIKE '% window'
ORDER BY 1;

-- CQ: CQ-SE-41
-- question: Which three properties does a transaction have in The Transaction Concept: Virtues and Limitations?
-- expect: [["atomicity"], ["consistency"], ["durability"]]
WITH kind AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE '%propert%' AND lower(label) LIKE '%transaction%'),
property(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN kind x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'The Transaction Concept: Virtues and Limitations%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'The Transaction Concept: Virtues and Limitations%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'The Transaction Concept: Virtues and Limitations%'),
answer AS (SELECT entity_id FROM property INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT max(lower(l.label)) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
GROUP BY m.entity_id
ORDER BY 1;

-- CQ: CQ-SE-42
-- question: How does Regulation (EU) 2016/679 (GDPR) define pseudonymisation?
-- expect: [["the processing of personal data in such a manner that the personal data can no longer be attributed to a specific data subject without the use of additional information, provided that such additional information is kept separately and is subject to technical and organisational measures to ensure that the personal data are not attributed to an identified or identifiable natural person"]]
SELECT DISTINCT lower(trim(CASE
  WHEN instr(lower(d.definition), ' means ') BETWEEN 1 AND length(l.label) + 3 THEN substr(d.definition, instr(lower(d.definition), ' means ') + 7)
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  ELSE d.definition END, ' .“”"'''))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('pseudonymisation') AND length(d.definition) > 0
  AND d.source_title LIKE 'Regulation (EU) 2016/679%'
ORDER BY 1;

-- CQ: CQ-SE-43
-- question: How does the FDA guidance General Principles of Software Validation define software validation?
-- expect: [["confirmation by examination and provision of objective evidence that software specifications conform to user needs and intended uses, and that the particular requirements implemented through software can be consistently fulfilled"]]
SELECT DISTINCT lower(trim(CASE
  WHEN lower(d.definition) LIKE lower(l.label) || ' is %' THEN substr(d.definition, length(l.label) + 5)
  WHEN lower(d.definition) LIKE lower(l.label) || ' means %' THEN substr(d.definition, length(l.label) + 8)
  ELSE d.definition END, ' .“”"'))
FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) IN ('software validation') AND length(d.definition) > 0
  AND d.source_title LIKE 'General Principles of Software Validation%'
ORDER BY 1;

-- CQ: CQ-SE-44
-- question: Which six process capability levels does the Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1 have?
-- expect: [["established process"], ["incomplete process"], ["innovating process"], ["managed process"], ["performed process"], ["predictable process"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('capability level', 'process capability level')),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate = 'dcterms:relation'
  UNION SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%'),
answer AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named),
pick AS MATERIALIZED (SELECT DISTINCT entity_id FROM answer)
SELECT DISTINCT lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE l.entity_id IN (SELECT entity_id FROM pick) AND l.form_type = 'canonical' AND l.language = 'en'
  AND (d.source_title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%') AND (lower(l.label) LIKE '% process' AND lower(l.label) NOT LIKE 'level %')
ORDER BY 1;

-- CQ: CQ-SE-45
-- question: Which commitment belongs to each Scrum artifact in The 2020 Scrum Guide?
-- expect: [["increment: definition of done"], ["product backlog: product goal"], ["sprint backlog: sprint goal"]]
WITH artifact_kind AS MATERIALIZED (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('scrum artifact')),
commitment_kind AS MATERIALIZED (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE '%commitment%'),
artifact(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN artifact_kind x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
commitment(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN commitment_kind x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'The 2020 Scrum Guide%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'The 2020 Scrum Guide%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'The 2020 Scrum Guide%'),
link(artifact_id, commitment_id, predicate) AS MATERIALIZED (
  SELECT f.subject, f.object, f.predicate FROM current_fact f JOIN artifact x ON x.entity_id = f.subject JOIN commitment y ON y.entity_id = f.object
  UNION SELECT f.object, f.subject, f.predicate FROM current_fact f JOIN artifact x ON x.entity_id = f.object JOIN commitment y ON y.entity_id = f.subject),
pair(artifact_id, commitment_id) AS MATERIALIZED (
  SELECT DISTINCT artifact_id, commitment_id FROM link k WHERE predicate <> 'dcterms:relation'
    OR NOT EXISTS (SELECT 1 FROM link s WHERE s.commitment_id = k.commitment_id AND s.predicate <> 'dcterms:relation')),
name(entity_id, label) AS MATERIALIZED (
  SELECT entity_id, label FROM entity_label WHERE form_type = 'canonical' AND language = 'en'
  AND entity_id IN (SELECT artifact_id FROM pair UNION SELECT commitment_id FROM pair)
  AND meaning_id IN (SELECT meaning_id FROM entity_definition WHERE source_title = 'The 2020 Scrum Guide'))
SELECT DISTINCT lower(a.label) || ': ' || lower(c.label) FROM pair
JOIN name a ON a.entity_id = pair.artifact_id
JOIN name c ON c.entity_id = pair.commitment_id
WHERE pair.artifact_id IN (SELECT entity_id FROM named) AND pair.commitment_id IN (SELECT entity_id FROM named)
ORDER BY 1;

-- CQ: CQ-SE-46
-- question: Which three levels does the measurement model of The Goal Question Metric Approach have, and which item does each level hold?
-- expect: [["conceptual level: goal"], ["operational level: question"], ["quantitative level: metric"]]
WITH name(entity_id, label) AS MATERIALIZED (
  SELECT DISTINCT l.entity_id, lower(l.label) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
  WHERE d.source_title LIKE 'The Goal Question Metric Approach%' AND l.form_type = 'canonical' AND l.language = 'en'),
level AS MATERIALIZED (SELECT entity_id, label FROM name WHERE label LIKE '% level' AND label <> 'goal question metric level'),
item AS MATERIALIZED (SELECT entity_id, label FROM name WHERE label IN ('goal', 'question', 'metric')),
pair(level_label, item_label) AS (
  SELECT a.label, c.label FROM level a JOIN item c ON c.entity_id = a.entity_id
  UNION SELECT a.label, c.label FROM level a JOIN current_fact f ON f.subject = a.entity_id JOIN item c ON c.entity_id = f.object
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051'))
SELECT DISTINCT level_label || ': ' || item_label FROM pair
ORDER BY 1;

-- CQ: CQ-SE-47
-- question: Which of the major version, the minor version and the patch version does Semantic Versioning 2.0.0 increment for an incompatible API change, for added functionality in a backward compatible manner, and for a backward compatible bug fix?
-- expect: [["bug fix: patch version"], ["functionality: minor version"], ["incompatible api change: major version"]]
WITH phrase(phrase, word) AS MATERIALIZED (SELECT 'incompatible api change', 'incompatible%change' UNION ALL SELECT 'functionality', 'functionality' UNION ALL SELECT 'bug fix', 'bug fix'),
choice AS MATERIALIZED (SELECT 'major version' AS choice UNION ALL SELECT 'minor version' UNION ALL SELECT 'patch version')
SELECT DISTINCT phrase.phrase || ': ' || choice.choice FROM kb_inference_rule r
JOIN passage_citation p ON p.passage_id = r.passage_id
JOIN choice ON lower(r.action) LIKE 'increment the ' || choice.choice || '%'
JOIN phrase ON lower(r.condition) LIKE '%' || phrase.word || '%'
WHERE r.status = 'active' AND p.title LIKE 'Semantic Versioning 2.0.0%'
ORDER BY 1;

-- CQ: CQ-SE-48
-- question: Into which class (class I, class IIa, class IIb or class III) does Rule 11 in MDCG 2019-11 put software for decisions that may cause death, and into which class for decisions that may cause a surgical intervention?
-- expect: [["death: class iii"], ["surgical intervention: class iib"]]
WITH phrase AS MATERIALIZED (SELECT 'death' AS phrase UNION ALL SELECT 'surgical intervention'),
choice AS MATERIALIZED (SELECT 'class i' AS choice UNION ALL SELECT 'class iia' UNION ALL SELECT 'class iib' UNION ALL SELECT 'class iii')
SELECT DISTINCT phrase.phrase || ': ' || choice.choice FROM kb_inference_rule r
JOIN passage_citation p ON p.passage_id = r.passage_id
JOIN phrase ON lower(r.condition) LIKE '%may cause%' || phrase.phrase || '%'
JOIN choice ON instr(' ' || replace(replace(lower(r.action), ',', ' '), '.', ' ') || ' ', ' ' || choice.choice || ' ') > 0
WHERE r.status = 'active' AND p.title LIKE 'MDCG 2019-11%'
ORDER BY 1;

-- CQ: CQ-SE-49
-- question: Within how many hours or days must a manufacturer submit the early warning, the vulnerability notification and the final report on an actively exploited vulnerability under Regulation (EU) 2024/2847 (Cyber Resilience Act)?
-- expect: [["14 days"], ["24 hours"], ["72 hours"]]
WITH RECURSIVE said(text) AS (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE 'Regulation (EU) 2024/2847%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE 'Regulation (EU) 2024/2847%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE 'Regulation (EU) 2024/2847%'),
chosen AS (SELECT text FROM said WHERE text LIKE '%actively exploited vulnerabilit%'),
word(rest, previous, item) AS (
  SELECT replace(replace(replace(replace(replace(text, '-', ' '), ',', ' '), '.', ' '), ';', ' '), ')', ' ') || ' ', '', '' FROM chosen
  UNION
  SELECT substr(rest, instr(rest, ' ') + 1), CASE WHEN item = '' THEN previous ELSE item END, substr(rest, 1, instr(rest, ' ') - 1)
  FROM word WHERE rest <> '')
SELECT DISTINCT previous || ' ' || rtrim(item, 's') || 's' FROM word
WHERE rtrim(item, 's') IN ('hour', 'day') AND CAST(previous AS INTEGER) > 0
ORDER BY 1;

-- CQ: CQ-SE-50
-- question: Which process attributes does the Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1 assign to capability level 1 (performed process) and to capability level 2 (managed process)?
-- expect: [["managed process: performance management process attribute"], ["managed process: work product management process attribute"], ["performed process: process performance process attribute"]]
WITH named(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Automotive SPICE Process Assessment / Reference Model (PAM) version 4.1%'),
level AS MATERIALIZED (SELECT DISTINCT l.entity_id FROM entity_label l JOIN named n ON n.entity_id = l.entity_id
  WHERE lower(l.label) IN ('performed process', 'managed process', 'capability level 1', 'capability level 2')),
attribute AS MATERIALIZED (SELECT DISTINCT l.entity_id FROM entity_label l JOIN named n ON n.entity_id = l.entity_id
  WHERE lower(l.label) LIKE '% process attribute'),
pair(level_id, attribute_id) AS MATERIALIZED (
  SELECT f.subject, f.object FROM current_fact f JOIN level x ON x.entity_id = f.subject JOIN attribute y ON y.entity_id = f.object
  UNION SELECT f.object, f.subject FROM current_fact f JOIN level x ON x.entity_id = f.object JOIN attribute y ON y.entity_id = f.subject),
name(entity_id, label) AS MATERIALIZED (
  SELECT entity_id, label FROM entity_label WHERE form_type = 'canonical' AND language = 'en'
  AND entity_id IN (SELECT level_id FROM pair UNION SELECT attribute_id FROM pair))
SELECT DISTINCT lower(a.label) || ': ' || lower(c.label) FROM pair
JOIN name a ON a.entity_id = pair.level_id
JOIN name c ON c.entity_id = pair.attribute_id
ORDER BY 1;

-- CQ: CQ-SE-51
-- question: Which ERTMS/ETCS application levels does SUBSET-026 System Requirements Specification define, and which of them runs on a line that a Radio Block Centre controls?
-- expect: [["ertms/etcs level 0"], ["ertms/etcs level 1"], ["ertms/etcs level 2"], ["ertms/etcs level ntc"], ["radio block centre: ertms/etcs level 2"]]
WITH anchor AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('ertms/etcs application level', 'application level')),
member(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN anchor x ON f.object = x.entity_id WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'SUBSET-026 System Requirements Specification%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'SUBSET-026 System Requirements Specification%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'SUBSET-026 System Requirements Specification%'),
level AS (SELECT entity_id FROM member INTERSECT SELECT entity_id FROM named),
centre AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) IN ('radio block centre')),
pair(level_id, centre_id) AS (
  SELECT f.subject, f.object FROM current_fact f JOIN level x ON x.entity_id = f.subject JOIN centre y ON y.entity_id = f.object
  UNION SELECT f.object, f.subject FROM current_fact f JOIN level x ON x.entity_id = f.object JOIN centre y ON y.entity_id = f.subject)
SELECT DISTINCT replace(lower(l.label), 'application level', 'level') FROM level m JOIN entity_label l ON l.entity_id = m.entity_id WHERE l.form_type = 'canonical' AND l.language = 'en'
UNION SELECT 'radio block centre: ' || replace(lower(l.label), 'application level', 'level') FROM pair m
JOIN entity_label l ON l.entity_id = m.level_id WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-52
-- question: Which hash tree does Dynamo: Amazon's Highly Available Key-value Store use to find inconsistencies between replicas, and which technique keeps read and write operations available during temporary failures?
-- expect: [["hinted handoff"], ["merkle tree"]]
WITH named(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Dynamo: Amazon''s Highly Available Key-value Store%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Dynamo: Amazon''s Highly Available Key-value Store%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Dynamo: Amazon''s Highly Available Key-value Store%'),
tree AS (SELECT DISTINCT entity_id FROM entity_definition WHERE lower(definition) LIKE '%hash tree%'
  UNION SELECT f.subject FROM current_fact f JOIN entity_label l ON l.entity_id = f.object
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type') AND lower(l.label) = 'hash tree'),
failure AS (SELECT DISTINCT entity_id FROM entity_label WHERE lower(label) LIKE '%temporary%failure%'),
technique AS (SELECT DISTINCT entity_id FROM entity_definition WHERE lower(definition) LIKE '%temporary%failure%'
  AND source_title LIKE 'Dynamo: Amazon''s Highly Available Key-value Store%'
  UNION SELECT f.subject FROM current_fact f JOIN failure x ON f.object = x.entity_id
  UNION SELECT f.object FROM current_fact f JOIN failure x ON f.subject = x.entity_id WHERE f.object_kind = 'entity'),
answer AS (SELECT entity_id FROM (SELECT entity_id FROM tree UNION SELECT entity_id FROM technique) INTERSECT SELECT entity_id FROM named)
SELECT DISTINCT lower(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-53
-- question: How does ECSS-Q-ST-80C Rev.2 define critical software, and which category (category A, category B, category C or category D) does it give to software involved in category I functions when no compensating provisions exist?
-- expect: [["category a"], ["software of criticality category a, b or c"]]
WITH said(text) AS MATERIALIZED (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE 'ECSS-Q-ST-80C Rev.2%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE 'ECSS-Q-ST-80C Rev.2%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE 'ECSS-Q-ST-80C Rev.2%'),
choice AS MATERIALIZED (SELECT 'category a' AS choice UNION ALL SELECT 'category b' UNION ALL SELECT 'category c' UNION ALL SELECT 'category d')
SELECT DISTINCT lower(trim(d.definition, ' .')) FROM entity_label l JOIN entity_definition d ON d.meaning_id = l.meaning_id
WHERE lower(l.label) = 'critical software' AND length(d.definition) > 0 AND d.source_title LIKE 'ECSS-Q-ST-80C Rev.2%'
UNION SELECT choice.choice FROM said s JOIN choice ON instr(' ' || replace(replace(replace(replace(replace(replace(s.text, ',', ' '), '.', ' '), ';', ' '), ':', ' '), '(', ' '), ')', ' ') || ' ', ' ' || choice.choice || ' ') > 0
WHERE s.text LIKE '%category i functions%' AND s.text LIKE '%no compensating provisions%'
ORDER BY 1;

-- CQ: CQ-SE-54
-- question: Which dependency type of Resilient Distributed Datasets allows pipelined execution on one cluster node and a more efficient recovery after a node failure?
-- expect: [["narrow dependency"]]
WITH named(entity_id) AS MATERIALIZED (
  SELECT f.subject FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id WHERE p.title LIKE 'Resilient Distributed Datasets%'
  UNION SELECT f.object FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  WHERE p.title LIKE 'Resilient Distributed Datasets%' AND f.object_kind = 'entity'
  UNION SELECT entity_id FROM entity_definition WHERE source_title LIKE 'Resilient Distributed Datasets%'),
said(text) AS MATERIALIZED (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE 'Resilient Distributed Datasets%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE 'Resilient Distributed Datasets%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE 'Resilient Distributed Datasets%'),
dependency AS MATERIALIZED (SELECT DISTINCT l.entity_id, lower(l.label) AS label FROM entity_label l JOIN named n ON n.entity_id = l.entity_id
  WHERE lower(l.label) LIKE '% dependency'),
answer AS MATERIALIZED (SELECT DISTINCT d.entity_id FROM dependency d JOIN said s ON instr(s.text, d.label) > 0 WHERE s.text LIKE '%pipelined%'
  UNION SELECT d.entity_id FROM dependency d JOIN current_fact f ON f.subject = d.entity_id JOIN entity_label l ON l.entity_id = f.object
  WHERE lower(l.label) LIKE '%pipelined execution%')
SELECT DISTINCT lower(l.label) FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-55
-- question: In Applying "Design by Contract", which party, the client or the supplier, has the bug at a precondition violation, and which party at a postcondition violation?
-- expect: [["postcondition violation: supplier"], ["precondition violation: client"]]
WITH said(text) AS MATERIALIZED (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE 'Applying "Design by Contract"%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE 'Applying "Design by Contract"%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE 'Applying "Design by Contract"%'),
phrase AS MATERIALIZED (SELECT 'precondition violation' AS phrase UNION ALL SELECT 'postcondition violation'),
choice AS MATERIALIZED (SELECT 'client' AS choice UNION ALL SELECT 'supplier')
SELECT DISTINCT phrase.phrase || ': ' || choice.choice FROM said s
JOIN phrase ON instr(s.text, phrase.phrase) > 0
JOIN choice ON instr(' ' || replace(replace(replace(replace(replace(replace(s.text, ',', ' '), '.', ' '), ';', ' '), ':', ' '), '(', ' '), ')', ' ') || ' ', ' ' || choice.choice || ' ') > 0
ORDER BY 1;

-- CQ: CQ-SE-56
-- question: Which original limit of cyclomatic complexity does NIST SP 500-235 state, and which value does NPR 7150.2D set for safety-critical software components?
-- expect: [["nist sp 500-235: 10"], ["npr 7150.2d: 15"]]
WITH RECURSIVE nist(text) AS (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE '%NIST SP 500-235%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE '%NIST SP 500-235%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE '%NIST SP 500-235%'),
nasa(text) AS (
  SELECT lower(r.condition || ' ' || r.action) FROM kb_inference_rule r JOIN passage_citation p ON p.passage_id = r.passage_id
  WHERE r.status = 'active' AND p.title LIKE '%NPR 7150.2D%'
  UNION SELECT lower(l.label || ' ' || d.definition) FROM entity_definition d JOIN entity_label l ON l.meaning_id = d.meaning_id
  WHERE d.source_title LIKE '%NPR 7150.2D%'
  UNION SELECT lower(l.label || ' ' || f.object) FROM current_fact f JOIN passage_citation p ON p.passage_id = f.passage_id
  JOIN entity_label l ON l.entity_id = f.subject WHERE f.object_kind = 'literal' AND p.title LIKE '%NPR 7150.2D%'),
nist_limit(text) AS (SELECT substr(text, instr(text, 'original limit'), 60) FROM nist
  WHERE text LIKE '%complexity%' AND text LIKE '%original limit%'),
nasa_limit(text) AS (SELECT text FROM nasa WHERE text LIKE '%cyclomatic complexity%' AND text LIKE '%safety-critical%'),
nist_word(rest, previous, item) AS (
  SELECT replace(replace(replace(replace(replace(text, '-', ' '), ',', ' '), '.', ' '), ';', ' '), ')', ' ') || ' ', '', '' FROM nist_limit
  UNION
  SELECT substr(rest, instr(rest, ' ') + 1), CASE WHEN item = '' THEN previous ELSE item END, substr(rest, 1, instr(rest, ' ') - 1)
  FROM nist_word WHERE rest <> ''),
nasa_word(rest, previous, item) AS (
  SELECT replace(replace(replace(replace(replace(replace(text, '(swe-', ' swe '), '-', ' '), ',', ' '), '.', ' '), ';', ' '), ')', ' ') || ' ', '', '' FROM nasa_limit
  UNION
  SELECT substr(rest, instr(rest, ' ') + 1), CASE WHEN item = '' THEN previous ELSE item END, substr(rest, 1, instr(rest, ' ') - 1)
  FROM nasa_word WHERE rest <> '')
SELECT DISTINCT 'nist sp 500-235: ' || item FROM nist_word WHERE item = CAST(CAST(item AS INTEGER) AS TEXT)
UNION SELECT DISTINCT 'npr 7150.2d: ' || item FROM nasa_word WHERE item = CAST(CAST(item AS INTEGER) AS TEXT) AND previous NOT IN ('swe', 'npr')
ORDER BY 1;

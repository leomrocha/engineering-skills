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
WITH part AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'quality & reliability'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
kind AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'principle%'),
principle(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
typed(entity_id) AS (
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
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'immutable%entity'),
pattern(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id WHERE f.object_kind = 'entity'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%appl%'),
pass(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN pattern x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.subject FROM current_fact f JOIN pattern x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')
  UNION SELECT f.object FROM current_fact f JOIN pattern x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id)
SELECT DISTINCT l.label FROM pass m JOIN entity_label l ON l.entity_id = m.entity_id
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
WITH part AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'efficient & stable pipeline'),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
kind AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'principle%'),
principle(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
typed(entity_id) AS (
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
WITH principle AS (SELECT entity_id FROM entity_label
  WHERE lower(label) IN ('anticipating errors', 'anticipate errors')),
kind AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE 'aspect%of quality'),
holder(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN principle x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION SELECT f.object FROM current_fact f JOIN principle x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
aspect(entity_id) AS (
  SELECT h.entity_id FROM holder h JOIN current_fact f ON f.subject = h.entity_id JOIN kind k ON f.object = k.entity_id
  WHERE f.predicate IN ('skos:broader', 'rdfs:subClassOf', 'rdf:type')),
rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%develop%'),
part(entity_id) AS (
  SELECT f.subject FROM current_fact f JOIN principle x ON f.object = x.entity_id JOIN rel r ON f.predicate = r.entity_id
  UNION SELECT f.object FROM current_fact f JOIN principle x ON f.subject = x.entity_id JOIN rel r ON f.predicate = r.entity_id),
answer AS (SELECT entity_id FROM aspect UNION SELECT entity_id FROM part)
SELECT DISTINCT l.label FROM answer m JOIN entity_label l ON l.entity_id = m.entity_id
WHERE l.form_type = 'canonical' AND l.language = 'en'
ORDER BY 1;

-- CQ: CQ-SE-19
-- question: In which four sheets does the data engineering contract set out its specification?
-- expect: [["Files"], ["Pipelines"], ["Tables"], ["Tests and assumptions"]]
WITH RECURSIVE anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'data engineering contract'),
part(entity_id) AS (
  SELECT entity_id FROM anchor
  UNION
  SELECT f.object FROM current_fact f JOIN part x ON f.subject = x.entity_id
  WHERE f.predicate IN ('dcterms:hasPart', 'obo:BFO_0000051')
  UNION
  SELECT f.subject FROM current_fact f JOIN part x ON f.object = x.entity_id
  WHERE f.predicate IN ('dcterms:isPartOf', 'obo:BFO_0000050')),
kind AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'sheet'),
sheet(entity_id) AS (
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
WITH anchor AS (SELECT entity_id FROM entity_label WHERE lower(label) = 'dbt'),
src AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%source%'),
full_rel AS (SELECT entity_id FROM entity_label WHERE lower(label) LIKE '%provide%full%'),
expectation(entity_id) AS (
  SELECT f.object FROM current_fact f JOIN anchor x ON f.subject = x.entity_id JOIN full_rel r ON f.predicate = r.entity_id),
answer(entity_id) AS (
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

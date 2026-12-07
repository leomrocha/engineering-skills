-- Ontology layer. It extends the statement layer (schema.sql).
-- A passage cites a document_section. Each record of this layer cites a passage or a dated general reference.
-- The resource-layer seal (snapshot_export_seal) does not cover these tables. ontology_release seals them.
CREATE TABLE IF NOT EXISTS namespace(prefix TEXT PRIMARY KEY,iri TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS source_passage(
  passage_id TEXT PRIMARY KEY,
  section_id TEXT NOT NULL REFERENCES document_section,
  statement_id TEXT REFERENCES source_statement,
  ordinal INTEGER NOT NULL DEFAULT 0,
  locator TEXT NOT NULL,
  summary TEXT,
  span_sha256 TEXT CHECK(span_sha256 IS NULL OR length(span_sha256)=64),
  UNIQUE(section_id,ordinal,locator));
CREATE TABLE IF NOT EXISTS domain(
  domain_id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  parent_domain_id TEXT REFERENCES domain,
  subject_id TEXT REFERENCES subject);
CREATE TABLE IF NOT EXISTS entity(
  entity_id TEXT PRIMARY KEY,
  iri TEXT UNIQUE,
  kind TEXT NOT NULL CHECK(kind IN ('class','individual','object_property','datatype_property','annotation_property','datatype','concept')),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','deprecated')),
  replaced_by TEXT REFERENCES entity,
  valid_from TEXT,
  valid_until TEXT);
CREATE TABLE IF NOT EXISTS meaning(
  meaning_id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES entity,
  domain_id TEXT NOT NULL REFERENCES domain,
  definition TEXT NOT NULL,
  definition_kind TEXT NOT NULL DEFAULT 'textual' CHECK(definition_kind IN ('textual','logical')),
  authority TEXT NOT NULL CHECK(authority IN ('domain_passage','domain_reference','general_reference')),
  passage_id TEXT REFERENCES source_passage,
  reference_title TEXT,
  reference_uri TEXT,
  reference_edition TEXT,
  reference_locator TEXT,
  valid_from TEXT,
  valid_until TEXT,
  definition_status TEXT NOT NULL DEFAULT 'defined' CHECK(definition_status IN ('defined','pointer')),
  CHECK(passage_id IS NOT NULL OR (reference_title IS NOT NULL AND reference_uri IS NOT NULL AND reference_edition IS NOT NULL AND reference_locator IS NOT NULL)));
CREATE TABLE IF NOT EXISTS lexical_form(
  form_id TEXT PRIMARY KEY,
  written_form TEXT NOT NULL,
  language TEXT NOT NULL,
  normalized TEXT NOT NULL,
  UNIQUE(written_form,language));
CREATE TABLE IF NOT EXISTS meaning_form(
  meaning_id TEXT NOT NULL REFERENCES meaning,
  form_id TEXT NOT NULL REFERENCES lexical_form,
  form_type TEXT NOT NULL CHECK(form_type IN ('canonical','synonym','abbreviation','acronym','inflection','variant','misspelling')),
  passage_id TEXT REFERENCES source_passage,
  PRIMARY KEY(meaning_id,form_id,form_type));
CREATE TABLE IF NOT EXISTS entity_occurrence(
  occurrence_id TEXT PRIMARY KEY,
  passage_id TEXT NOT NULL REFERENCES source_passage,
  form_id TEXT NOT NULL REFERENCES lexical_form,
  meaning_id TEXT REFERENCES meaning,
  start_offset INTEGER,
  end_offset INTEGER,
  method TEXT NOT NULL CHECK(method IN ('parser','pattern','statistical','language_model','manual')),
  UNIQUE(passage_id,form_id,start_offset));
CREATE TABLE IF NOT EXISTS reasoning_run(
  run_id TEXT PRIMARY KEY,
  as_of TEXT NOT NULL,
  rule_digest TEXT NOT NULL,
  rounds INTEGER NOT NULL DEFAULT 0,
  derived INTEGER NOT NULL DEFAULT 0,
  inconsistencies INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS fact(
  fact_id TEXT PRIMARY KEY,
  subject TEXT NOT NULL,
  predicate TEXT NOT NULL,
  object TEXT NOT NULL,
  object_kind TEXT NOT NULL DEFAULT 'entity' CHECK(object_kind IN ('entity','literal')),
  datatype TEXT,
  language TEXT,
  origin TEXT NOT NULL CHECK(origin IN ('asserted','derived')),
  passage_id TEXT REFERENCES source_passage,
  run_id TEXT REFERENCES reasoning_run,
  valid_from TEXT,
  valid_until TEXT,
  UNIQUE(subject,predicate,object,object_kind,datatype,language),
  CHECK((origin='asserted' AND passage_id IS NOT NULL AND run_id IS NULL) OR (origin='derived' AND run_id IS NOT NULL)));
CREATE INDEX IF NOT EXISTS fact_predicate_object ON fact(predicate,object);
CREATE INDEX IF NOT EXISTS fact_object ON fact(object);
CREATE TABLE IF NOT EXISTS inference_rule(
  rule_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('owl2rl','kb','case')),
  stratum INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0,
  condition TEXT NOT NULL,
  action TEXT NOT NULL,
  head_predicate TEXT,
  body_pattern TEXT,
  body_sql TEXT,
  passage_id TEXT NOT NULL REFERENCES source_passage,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','withdrawn')),
  valid_from TEXT,
  valid_until TEXT,
  PRIMARY KEY(rule_id,version),
  CHECK((kind='case' AND body_sql IS NULL) OR (kind<>'case' AND body_sql IS NOT NULL)));
CREATE TABLE IF NOT EXISTS rule_exception(
  rule_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  position INTEGER NOT NULL,
  negated_predicate TEXT NOT NULL,
  description TEXT NOT NULL,
  passage_id TEXT REFERENCES source_passage,
  PRIMARY KEY(rule_id,version,position),
  FOREIGN KEY(rule_id,version) REFERENCES inference_rule);
CREATE TABLE IF NOT EXISTS fact_trace(
  fact_id TEXT PRIMARY KEY REFERENCES fact,
  rule_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  run_id TEXT NOT NULL REFERENCES reasoning_run,
  round INTEGER NOT NULL,
  FOREIGN KEY(rule_id,version) REFERENCES inference_rule);
CREATE TABLE IF NOT EXISTS fact_premise(
  fact_id TEXT NOT NULL REFERENCES fact_trace,
  position INTEGER NOT NULL,
  premise_fact_id TEXT NOT NULL REFERENCES fact,
  PRIMARY KEY(fact_id,position));
CREATE TABLE IF NOT EXISTS edition_watch(
  document_id TEXT PRIMARY KEY REFERENCES source_document,
  announcement_uri TEXT NOT NULL,
  method TEXT NOT NULL,
  last_checked TEXT,
  last_seen_edition_id TEXT REFERENCES document_edition);
-- A recognition candidate that is no term of the KB. Its occurrences leave the closure check.
CREATE TABLE IF NOT EXISTS form_decision(
  form_id TEXT PRIMARY KEY REFERENCES lexical_form,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term','out_of_scope')),
  reason TEXT NOT NULL);
-- Candidate terms of one recognition run (kb/passages.py terms) per document. The closure check lists each
-- candidate whose normalized form has no meaning and no form decision.
CREATE TABLE IF NOT EXISTS term_candidate(
  document_id TEXT NOT NULL REFERENCES source_document,
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  method TEXT NOT NULL CHECK(method IN ('parser','pattern','statistical','language_model','manual')),
  occurrences INTEGER NOT NULL DEFAULT 1,
  passage_id TEXT REFERENCES source_passage,
  noise TEXT,
  PRIMARY KEY(document_id,normalized,language));
-- A candidate string that must not enter the KB (protected content or content outside the KB scope).
-- Only the SHA-256 of the normalized string is stored; the string itself is not stored.
CREATE TABLE IF NOT EXISTS excluded_form(
  term_sha256 TEXT PRIMARY KEY CHECK(length(term_sha256)=64),
  decision TEXT NOT NULL CHECK(decision IN ('protected','out_of_scope')),
  reason TEXT NOT NULL);
-- One removed row of a curated table, with the reason. The removed row is kept as JSON.
CREATE TABLE IF NOT EXISTS record_withdrawal(
  withdrawal_id TEXT PRIMARY KEY,
  table_name TEXT NOT NULL,
  record TEXT NOT NULL,
  reason TEXT NOT NULL,
  withdrawn_on TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ontology_release(
  release_id TEXT PRIMARY KEY,
  rows_sha256 TEXT NOT NULL,
  author TEXT NOT NULL,
  reviewer TEXT NOT NULL,
  reviewed_at TEXT NOT NULL,
  CHECK(author<>reviewer));
-- A meaning is current when today is inside its validity dates. A replaced meaning gets valid_until.
CREATE VIEW IF NOT EXISTS current_meaning AS
  SELECT m.* FROM meaning m WHERE (m.valid_from IS NULL OR m.valid_from<=date('now'))
    AND (m.valid_until IS NULL OR m.valid_until>date('now'));
-- Read interface for competency questions.
CREATE VIEW IF NOT EXISTS passage_citation AS
  SELECT p.passage_id,p.locator AS passage_locator,p.summary,p.statement_id,s.section_id,s.locator AS section_locator,
         e.edition_id,e.revision,e.url,d.document_id,d.issuer,d.title
  FROM source_passage p JOIN document_section s USING(section_id) JOIN document_edition e USING(edition_id) JOIN source_document d USING(document_id);
CREATE VIEW IF NOT EXISTS entity_label AS
  SELECT m.entity_id,m.meaning_id,m.domain_id,f.written_form AS label,f.language,mf.form_type
  FROM current_meaning m JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id);
CREATE VIEW IF NOT EXISTS entity_definition AS
  SELECT m.entity_id,e.kind,m.meaning_id,m.domain_id,m.definition,m.definition_kind,m.authority,
         COALESCE(c.title,m.reference_title) AS source_title,COALESCE(c.url,m.reference_uri) AS source_uri,
         COALESCE(c.revision,m.reference_edition) AS source_edition,COALESCE(c.passage_locator,m.reference_locator) AS source_locator
  FROM current_meaning m JOIN entity e USING(entity_id) LEFT JOIN passage_citation c USING(passage_id);
CREATE VIEW IF NOT EXISTS relation AS
  SELECT f.* FROM fact f JOIN entity p ON p.entity_id=f.predicate WHERE p.kind IN ('object_property','datatype_property');
CREATE VIEW IF NOT EXISTS fact_explanation AS
  WITH RECURSIVE step(root_id,fact_id,depth) AS (
    SELECT fact_id,fact_id,0 FROM fact
    UNION
    SELECT step.root_id,premise.premise_fact_id,step.depth+1 FROM step JOIN fact_premise premise USING(fact_id))
  SELECT step.root_id,step.depth,f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,
         t.rule_id,t.version,r.passage_id AS rule_passage_id
  FROM step JOIN fact f USING(fact_id) LEFT JOIN fact_trace t USING(fact_id) LEFT JOIN inference_rule r USING(rule_id,version);
CREATE VIEW IF NOT EXISTS fact_source_passage AS
  SELECT DISTINCT root_id AS fact_id,passage_id FROM fact_explanation WHERE passage_id IS NOT NULL
  UNION SELECT DISTINCT root_id,rule_passage_id FROM fact_explanation WHERE rule_passage_id IS NOT NULL;
CREATE VIEW IF NOT EXISTS unresolved_occurrence AS
  SELECT o.* FROM entity_occurrence o WHERE o.meaning_id IS NULL
    AND NOT EXISTS(SELECT 1 FROM meaning_form mf WHERE mf.form_id=o.form_id)
    AND NOT EXISTS(SELECT 1 FROM form_decision d WHERE d.form_id=o.form_id);
CREATE VIEW IF NOT EXISTS ambiguous_occurrence AS
  SELECT o.occurrence_id,o.passage_id,o.form_id,count(DISTINCT mf.meaning_id) AS meanings FROM entity_occurrence o
  JOIN meaning_form mf USING(form_id) JOIN current_meaning m ON m.meaning_id=mf.meaning_id
  WHERE o.meaning_id IS NULL GROUP BY o.occurrence_id HAVING count(DISTINCT mf.meaning_id)>1;
CREATE VIEW IF NOT EXISTS entity_without_definition AS
  SELECT e.* FROM entity e WHERE e.status='active' AND (e.valid_until IS NULL OR e.valid_until>date('now'))
    AND NOT EXISTS(SELECT 1 FROM current_meaning m WHERE m.entity_id=e.entity_id);
CREATE VIEW IF NOT EXISTS pointer_meaning AS
  SELECT m.* FROM current_meaning m WHERE m.definition_status='pointer';
CREATE VIEW IF NOT EXISTS meaning_without_label AS
  SELECT m.* FROM current_meaning m WHERE NOT EXISTS(SELECT 1 FROM meaning_form mf WHERE mf.meaning_id=m.meaning_id AND mf.form_type='canonical');
-- One canonical form of two entities in one domain: pattern recognition cannot resolve its occurrences.
CREATE VIEW IF NOT EXISTS shared_canonical_label AS
  SELECT m.domain_id,f.normalized,f.language,count(DISTINCT m.entity_id) AS entities,group_concat(DISTINCT m.entity_id) AS entity_ids
  FROM current_meaning m JOIN meaning_form mf ON mf.meaning_id=m.meaning_id AND mf.form_type='canonical'
  JOIN lexical_form f ON f.form_id=mf.form_id GROUP BY m.domain_id,f.normalized,f.language HAVING count(DISTINCT m.entity_id)>1;
-- A candidate term without a meaning and without a form decision for its normalized form.
CREATE VIEW IF NOT EXISTS untriaged_candidate AS
  SELECT c.* FROM term_candidate c WHERE NOT EXISTS(SELECT 1 FROM lexical_form f WHERE f.normalized=c.normalized AND (
    EXISTS(SELECT 1 FROM meaning_form mf WHERE mf.form_id=f.form_id)
    OR EXISTS(SELECT 1 FROM form_decision d WHERE d.form_id=f.form_id)));
CREATE VIEW IF NOT EXISTS fact_unknown_term AS
  SELECT f.fact_id,t.term FROM fact f JOIN (SELECT fact_id,subject AS term FROM fact UNION SELECT fact_id,predicate FROM fact
    UNION SELECT fact_id,object FROM fact WHERE object_kind='entity') t USING(fact_id)
  WHERE NOT EXISTS(SELECT 1 FROM entity e WHERE e.entity_id=t.term)
    AND substr(t.term,1,instr(t.term,':')-1) NOT IN ('rdf','rdfs','owl','xsd','kb');
-- Coverage: documents with passages and no recognition result; cited passages without own-word summary.
CREATE VIEW IF NOT EXISTS document_without_recognition AS
  SELECT e.document_id,count(*) AS passages FROM source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) GROUP BY e.document_id
  HAVING sum(EXISTS(SELECT 1 FROM entity_occurrence o WHERE o.passage_id=p.passage_id))=0;
CREATE VIEW IF NOT EXISTS document_without_term_run AS
  SELECT e.document_id,count(*) AS passages FROM source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) WHERE NOT EXISTS(SELECT 1 FROM term_candidate c WHERE c.document_id=e.document_id)
  GROUP BY e.document_id;
CREATE VIEW IF NOT EXISTS cited_passage_without_summary AS
  SELECT p.passage_id FROM source_passage p WHERE (p.summary IS NULL OR trim(p.summary)='') AND (
    EXISTS(SELECT 1 FROM meaning m WHERE m.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM meaning_form f WHERE f.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM fact f WHERE f.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM inference_rule r WHERE r.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM rule_exception x WHERE x.passage_id=p.passage_id));
-- Structure: classes without an asserted superclass, entities with no asserted fact other than a type,
-- object properties without domain or range.
CREATE VIEW IF NOT EXISTS class_without_superclass AS
  SELECT e.entity_id FROM entity e WHERE e.kind='class' AND NOT EXISTS(SELECT 1 FROM fact f WHERE f.origin='asserted'
    AND f.subject=e.entity_id AND f.predicate='rdfs:subClassOf' AND f.object<>e.entity_id);
-- Predicates that declare or describe an entity and give no domain relation: rdf:type, rdfs:isDefinedBy,
-- each annotation property, and each property with a fact 'rdfs:subPropertyOf rdfs:isDefinedBy'.
CREATE VIEW IF NOT EXISTS declaration_predicate AS
  SELECT 'rdf:type' AS predicate UNION SELECT 'rdfs:isDefinedBy'
  UNION SELECT entity_id FROM entity WHERE kind='annotation_property'
  UNION SELECT subject FROM fact WHERE predicate='rdfs:subPropertyOf' AND object='rdfs:isDefinedBy' AND object_kind='entity';
CREATE VIEW IF NOT EXISTS entity_without_relation AS
  SELECT e.entity_id,e.kind FROM entity e WHERE NOT EXISTS(SELECT 1 FROM fact f WHERE f.origin='asserted'
    AND f.predicate NOT IN (SELECT predicate FROM declaration_predicate)
    AND (f.subject=e.entity_id OR (f.object=e.entity_id AND f.object_kind='entity')));
CREATE VIEW IF NOT EXISTS property_without_domain AS
  SELECT e.entity_id,e.kind FROM entity e WHERE e.kind IN ('object_property','datatype_property')
    AND NOT EXISTS(SELECT 1 FROM fact f WHERE f.subject=e.entity_id AND f.predicate='rdfs:domain');
CREATE VIEW IF NOT EXISTS property_without_range AS
  SELECT e.entity_id,e.kind FROM entity e WHERE e.kind IN ('object_property','datatype_property')
    AND NOT EXISTS(SELECT 1 FROM fact f WHERE f.subject=e.entity_id AND f.predicate='rdfs:range');
-- An earlier version of a reasoning rule that stays active with no end date while a later version exists.
-- Case rules keep their versions in the statement layer (rule_version) and are left out.
CREATE VIEW IF NOT EXISTS superseded_rule_open AS
  SELECT r.rule_id,r.version FROM inference_rule r WHERE r.kind IN ('owl2rl','kb') AND r.status='active' AND r.valid_until IS NULL
    AND EXISTS(SELECT 1 FROM inference_rule n WHERE n.rule_id=r.rule_id AND n.version>r.version);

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
-- The key uses the term_candidate columns document_id, normalized and language, and the written form.
-- document_id '' gives the decision to the string in each document. lexical_form holds no row for a decision.
CREATE TABLE IF NOT EXISTS form_decision(
  document_id TEXT NOT NULL DEFAULT '',
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  written_form TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term','out_of_scope')),
  reason TEXT NOT NULL,
  PRIMARY KEY(document_id,normalized,language,written_form));
CREATE INDEX IF NOT EXISTS form_decision_normalized ON form_decision(normalized,language);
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
-- The text extraction of one edition: tool, version, arguments, heading expression and digest of the text.
-- A later extraction with the same tool and arguments must give the same text_sha256.
-- verified_on: the date of the check that computed text_sha256 and span_count from the extracted file.
-- span_count: the count of spans in the extracted file. Both stay null until that check runs.
CREATE TABLE IF NOT EXISTS extraction_record(
  edition_id TEXT NOT NULL REFERENCES document_edition,
  tool TEXT NOT NULL,
  tool_version TEXT NOT NULL,
  arguments TEXT NOT NULL,
  heading TEXT,
  text_sha256 TEXT NOT NULL CHECK(length(text_sha256)=64),
  extracted_on TEXT NOT NULL,
  verified_on TEXT CHECK(verified_on IS date(verified_on)),
  span_count INTEGER CHECK(span_count IS NULL OR (typeof(span_count)='integer' AND span_count>=0)),
  PRIMARY KEY(edition_id,tool,arguments));
-- A bulk triage rule: one test that gives the same form decision to many candidates. The rule is valid only
-- after a sample of its decided strings was read: sample_size strings, sample_terms of them terms of the KB subject.
-- The sample fields stay null until the sample is read; `load` sets them once.
CREATE TABLE IF NOT EXISTS triage_rule(
  triage_rule_id TEXT PRIMARY KEY,
  test TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term','out_of_scope')),
  sample_seed TEXT,
  sample_size INTEGER CHECK(sample_size IS NULL OR sample_size>=0),
  sample_terms INTEGER CHECK(sample_terms IS NULL OR (sample_terms>=0 AND sample_terms<=sample_size)),
  checked_on TEXT);
-- A form decision that a triage rule gave. A form decision without this row was read one by one.
CREATE TABLE IF NOT EXISTS triage_assignment(
  document_id TEXT NOT NULL,
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  written_form TEXT NOT NULL,
  triage_rule_id TEXT NOT NULL REFERENCES triage_rule,
  PRIMARY KEY(document_id,normalized,language,written_form),
  FOREIGN KEY(document_id,normalized,language,written_form) REFERENCES form_decision);
-- One reader read one form decision. The first four columns are the key of form_decision. reviewer holds the
-- agent run identifier that the workflow script records. reviewed_on holds the date YYYY-MM-DD of the reading.
CREATE TABLE IF NOT EXISTS decision_review(
  document_id TEXT NOT NULL,
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  written_form TEXT NOT NULL,
  reviewer TEXT NOT NULL CHECK(trim(reviewer)<>''),
  reviewed_on TEXT NOT NULL CHECK(reviewed_on IS date(reviewed_on)),
  PRIMARY KEY(document_id,normalized,language,written_form,reviewer),
  FOREIGN KEY(document_id,normalized,language,written_form) REFERENCES form_decision);
CREATE TABLE IF NOT EXISTS ontology_release(
  release_id TEXT PRIMARY KEY,
  rows_sha256 TEXT NOT NULL,
  author TEXT NOT NULL,
  reviewer TEXT NOT NULL,
  reviewed_at TEXT NOT NULL,
  CHECK(author<>reviewer));
-- Current views. A record is current when the as-of date is inside its validity dates (valid_from, valid_until).
-- A replaced record gets valid_until. as_of_date() is a function of the connection: ontology.py registers it with
-- the key as_of of checks.json in the folder of the database, or with --as-of DATE. A connection without the
-- function cannot read these views or the views that read them.
CREATE VIEW IF NOT EXISTS current_entity AS
  SELECT e.* FROM entity e WHERE (e.valid_from IS NULL OR e.valid_from<=as_of_date())
    AND (e.valid_until IS NULL OR e.valid_until>as_of_date());
CREATE VIEW IF NOT EXISTS current_fact AS
  SELECT f.* FROM fact f WHERE (f.valid_from IS NULL OR f.valid_from<=as_of_date())
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date());
-- A meaning is current when it and its entity are current.
CREATE VIEW IF NOT EXISTS current_meaning AS
  SELECT m.* FROM meaning m JOIN current_entity e USING(entity_id)
  WHERE (m.valid_from IS NULL OR m.valid_from<=as_of_date()) AND (m.valid_until IS NULL OR m.valid_until>as_of_date());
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
  SELECT f.* FROM current_fact f JOIN current_entity p ON p.entity_id=f.predicate
  WHERE p.kind IN ('object_property','datatype_property');
-- Each fact of the derivation tree of a root fact, once. The recursion keeps no depth, so a fact reached through
-- many paths is visited once. `ontology.py explain` gives the depth of each step.
CREATE VIEW IF NOT EXISTS fact_explanation AS
  WITH RECURSIVE step(root_id,fact_id) AS (
    SELECT fact_id,fact_id FROM fact
    UNION
    SELECT step.root_id,premise.premise_fact_id FROM step JOIN fact_premise premise USING(fact_id))
  SELECT step.root_id,f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,
         t.rule_id,t.version,r.passage_id AS rule_passage_id
  FROM step JOIN fact f USING(fact_id) LEFT JOIN fact_trace t USING(fact_id) LEFT JOIN inference_rule r USING(rule_id,version);
CREATE VIEW IF NOT EXISTS fact_source_passage AS
  SELECT DISTINCT root_id AS fact_id,passage_id FROM fact_explanation WHERE passage_id IS NOT NULL
  UNION SELECT DISTINCT root_id,rule_passage_id FROM fact_explanation WHERE rule_passage_id IS NOT NULL;
CREATE VIEW IF NOT EXISTS unresolved_occurrence AS
  SELECT o.* FROM entity_occurrence o WHERE o.meaning_id IS NULL
    AND NOT EXISTS(SELECT 1 FROM meaning_form mf WHERE mf.form_id=o.form_id)
    AND NOT EXISTS(SELECT 1 FROM lexical_form f JOIN form_decision d ON d.normalized=f.normalized AND d.language=f.language
      WHERE f.form_id=o.form_id AND (d.document_id='' OR d.document_id=(SELECT c.document_id FROM passage_citation c
        WHERE c.passage_id=o.passage_id)));
CREATE VIEW IF NOT EXISTS ambiguous_occurrence AS
  SELECT o.occurrence_id,o.passage_id,o.form_id,count(DISTINCT mf.meaning_id) AS meanings FROM entity_occurrence o
  JOIN meaning_form mf USING(form_id) JOIN current_meaning m ON m.meaning_id=mf.meaning_id
  WHERE o.meaning_id IS NULL GROUP BY o.occurrence_id HAVING count(DISTINCT mf.meaning_id)>1;
CREATE VIEW IF NOT EXISTS entity_without_definition AS
  SELECT e.* FROM current_entity e WHERE e.status='active'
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
-- A candidate term without a meaning and without a form decision for its normalized form and its language.
-- A form decision with document_id '' decides the string in each document.
CREATE VIEW IF NOT EXISTS untriaged_candidate AS
  SELECT c.* FROM term_candidate c WHERE NOT EXISTS(SELECT 1 FROM lexical_form f JOIN meaning_form mf USING(form_id)
      WHERE f.normalized=c.normalized)
    AND NOT EXISTS(SELECT 1 FROM form_decision d WHERE d.normalized=c.normalized AND d.language=c.language
      AND d.document_id IN ('',c.document_id));
CREATE VIEW IF NOT EXISTS fact_unknown_term AS
  SELECT t.fact_id,t.term FROM (SELECT fact_id,subject AS term FROM current_fact UNION SELECT fact_id,predicate FROM current_fact
    UNION SELECT fact_id,object FROM current_fact WHERE object_kind='entity') t
  WHERE NOT EXISTS(SELECT 1 FROM entity e WHERE e.entity_id=t.term)
    AND substr(t.term,1,instr(t.term,':')-1) NOT IN ('rdf','rdfs','owl','xsd','kb');
-- Coverage: documents with passages and no recognition result; cited passages without summary.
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
-- object properties without domain or range. The structure views read the current views.
CREATE VIEW IF NOT EXISTS class_without_superclass AS
  SELECT e.entity_id FROM current_entity e WHERE e.kind='class' AND NOT EXISTS(SELECT 1 FROM current_fact f WHERE f.origin='asserted'
    AND f.subject=e.entity_id AND f.predicate='rdfs:subClassOf' AND f.object<>e.entity_id);
-- Predicates that declare an entity and give no domain relation: the two fixed names rdf:type and
-- rdfs:isDefinedBy. The view reads no table: no record of the knowledge base adds a declaration predicate.
-- structure adds the predicates of the key declaration of checks.json (or of --declaration for one run).
CREATE VIEW IF NOT EXISTS declaration_predicate AS
  SELECT 'rdf:type' AS predicate UNION SELECT 'rdfs:isDefinedBy';
CREATE VIEW IF NOT EXISTS entity_without_relation AS
  SELECT e.entity_id,e.kind FROM current_entity e WHERE NOT EXISTS(SELECT 1 FROM current_fact f WHERE f.origin='asserted'
    AND f.predicate NOT IN (SELECT predicate FROM declaration_predicate)
    AND (f.subject=e.entity_id OR (f.object=e.entity_id AND f.object_kind='entity')));
CREATE VIEW IF NOT EXISTS property_without_domain AS
  SELECT e.entity_id,e.kind FROM current_entity e WHERE e.kind IN ('object_property','datatype_property')
    AND NOT EXISTS(SELECT 1 FROM current_fact f WHERE f.subject=e.entity_id AND f.predicate='rdfs:domain');
CREATE VIEW IF NOT EXISTS property_without_range AS
  SELECT e.entity_id,e.kind FROM current_entity e WHERE e.kind IN ('object_property','datatype_property')
    AND NOT EXISTS(SELECT 1 FROM current_fact f WHERE f.subject=e.entity_id AND f.predicate='rdfs:range');
-- An earlier version of a reasoning rule that stays active with no end date while a later version exists.
-- Case rules keep their versions in the statement layer (rule_version) and are left out.
CREATE VIEW IF NOT EXISTS superseded_rule_open AS
  SELECT r.rule_id,r.version FROM inference_rule r WHERE r.kind IN ('owl2rl','kb') AND r.status='active' AND r.valid_until IS NULL
    AND EXISTS(SELECT 1 FROM inference_rule n WHERE n.rule_id=r.rule_id AND n.version>r.version);
-- A bulk triage rule with decisions and without a valid sample: no sample, fewer strings read than
-- min(decided strings, 100), or a sample that held a term of the KB subject.
CREATE VIEW IF NOT EXISTS triage_rule_unchecked AS
  SELECT r.triage_rule_id,r.sample_size,r.sample_terms,count(a.normalized) AS decided FROM triage_rule r
  JOIN triage_assignment a USING(triage_rule_id) GROUP BY r.triage_rule_id
  HAVING r.sample_size IS NULL OR r.sample_terms IS NULL OR r.sample_terms>0 OR r.sample_size<min(count(a.normalized),100);
-- A form decision that no triage rule gave and that no reader read: no triage_assignment row and no
-- decision_review row.
CREATE VIEW IF NOT EXISTS decision_without_review AS
  SELECT d.document_id,d.normalized,d.language,d.written_form,d.decision,d.reason FROM form_decision d
  WHERE NOT EXISTS(SELECT 1 FROM triage_assignment a WHERE a.document_id=d.document_id AND a.normalized=d.normalized
      AND a.language=d.language AND a.written_form=d.written_form)
    AND NOT EXISTS(SELECT 1 FROM decision_review r WHERE r.document_id=d.document_id AND r.normalized=d.normalized
      AND r.language=d.language AND r.written_form=d.written_form);
-- A reason text that 20 or more form decisions without triage_assignment row share: a bulk decision with no
-- triage rule record.
CREATE VIEW IF NOT EXISTS shared_reason AS
  SELECT d.reason,count(*) AS decisions FROM form_decision d
  WHERE NOT EXISTS(SELECT 1 FROM triage_assignment a WHERE a.document_id=d.document_id AND a.normalized=d.normalized
      AND a.language=d.language AND a.written_form=d.written_form)
  GROUP BY d.reason HAVING count(*)>=20;
-- A document whose passages carry span digests and whose edition has no extraction record.
CREATE VIEW IF NOT EXISTS document_without_extraction AS
  SELECT e.document_id,e.edition_id,count(*) AS passages FROM source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) WHERE p.span_sha256 IS NOT NULL
    AND NOT EXISTS(SELECT 1 FROM extraction_record x WHERE x.edition_id=e.edition_id)
  GROUP BY e.document_id,e.edition_id;
-- A property that only states origin (a sub-property of rdfs:isDefinedBy) and has a domain or a range:
-- rules prp-dom and prp-rng then type every subject and object of each declaration fact.
CREATE VIEW IF NOT EXISTS declaration_property_with_domain AS
  SELECT DISTINCT f.subject AS entity_id,f.predicate FROM current_fact f
  WHERE f.predicate IN ('rdfs:domain','rdfs:range') AND f.origin='asserted' AND EXISTS(SELECT 1 FROM current_fact s
    WHERE s.subject=f.subject AND s.predicate='rdfs:subPropertyOf' AND s.object='rdfs:isDefinedBy' AND s.object_kind='entity');
-- A property axiom whose subject (or object, for axioms between two properties) is an entity of a kind
-- other than a property.
CREATE VIEW IF NOT EXISTS property_axiom_on_non_property AS
  SELECT f.fact_id,f.subject,f.predicate,f.object,e.entity_id AS term,e.kind FROM current_fact f
  JOIN current_entity e ON e.entity_id=f.subject OR (e.entity_id=f.object AND f.object_kind='entity'
    AND f.predicate IN ('owl:inverseOf','rdfs:subPropertyOf','owl:equivalentProperty','owl:propertyDisjointWith'))
  WHERE f.origin='asserted' AND f.predicate IN ('owl:inverseOf','rdfs:subPropertyOf','owl:equivalentProperty',
    'owl:propertyDisjointWith','rdfs:domain','rdfs:range')
    AND e.kind NOT IN ('object_property','datatype_property','annotation_property');
-- An entity whose current meanings hold two or more names: forms of the language zxx with a colon (a prefixed name
-- or an IRI) and different normalized strings. Two names in one entity show one entity for two things, or a
-- misspelled name.
CREATE VIEW IF NOT EXISTS entity_with_two_names AS
  SELECT n.entity_id,count(*) AS names,group_concat(n.written_form,' | ') AS written_forms
  FROM (SELECT m.entity_id,f.normalized,min(f.written_form) AS written_form FROM current_meaning m
      JOIN meaning_form mf USING(meaning_id) JOIN lexical_form f USING(form_id)
      WHERE f.language='zxx' AND instr(f.written_form,':')>0 GROUP BY m.entity_id,f.normalized ORDER BY 1,3) n
  GROUP BY n.entity_id HAVING count(*)>1;
-- A type that only rules prp-dom or prp-rng give: no asserted type of the entity is the class or a subclass of it.
CREATE VIEW IF NOT EXISTS type_from_domain_only AS
  SELECT f.subject AS entity_id,f.object AS class,t.rule_id FROM current_fact f JOIN fact_trace t USING(fact_id)
  WHERE f.predicate='rdf:type' AND f.origin='derived' AND t.rule_id IN ('owl2rl:prp-dom','owl2rl:prp-rng')
    AND f.object NOT IN ('owl:Thing','rdfs:Resource')
    AND NOT EXISTS(SELECT 1 FROM current_fact a WHERE a.subject=f.subject AND a.predicate='rdf:type' AND a.origin='asserted'
      AND (a.object=f.object OR EXISTS(SELECT 1 FROM current_fact c WHERE c.subject=a.object AND c.predicate='rdfs:subClassOf'
        AND c.object=f.object)));

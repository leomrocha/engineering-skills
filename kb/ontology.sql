-- Ontology layer. It extends the statement layer (schema.sql).
-- A passage cites a document_section. Each record of this layer cites a passage or a dated general reference.
CREATE TABLE IF NOT EXISTS kb_namespace(prefix TEXT PRIMARY KEY,iri TEXT NOT NULL UNIQUE,_created_at TEXT,_last_updated_at TEXT);
CREATE TABLE IF NOT EXISTS src_source_passage(
  passage_id TEXT PRIMARY KEY,
  section_id TEXT NOT NULL REFERENCES document_section,
  statement_id TEXT REFERENCES source_statement,
  ordinal INTEGER NOT NULL DEFAULT 0,
  locator TEXT NOT NULL,
  summary TEXT,
  span_sha256 TEXT CHECK(span_sha256 IS NULL OR length(span_sha256)=64),
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(section_id,ordinal,locator));
-- An item of a document: a caption, a heading, an equation or an entry of the reference list, with its place.
-- origin: page_text (kb/links.py) or docling. text_sha256: the digest of the text of the passage that gave the item.
CREATE TABLE IF NOT EXISTS src_document_item(
  item_id TEXT PRIMARY KEY,
  edition_id TEXT NOT NULL REFERENCES document_edition,
  kind TEXT NOT NULL CHECK(kind IN ('section','figure','table','equation','reference')),
  number TEXT,
  title TEXT,
  level INTEGER,
  parent_item_id TEXT REFERENCES src_document_item,
  passage_id TEXT REFERENCES src_source_passage,
  page_number INTEGER,
  bbox_json TEXT CHECK(bbox_json IS NULL OR json_valid(bbox_json)),
  self_ref TEXT,
  docling_sha256 TEXT CHECK(docling_sha256 IS NULL OR length(docling_sha256)=64),
  origin TEXT NOT NULL CHECK(origin IN ('page_text','docling')),
  method TEXT NOT NULL,
  method_version TEXT NOT NULL,
  text_sha256 TEXT NOT NULL CHECK(length(text_sha256)=64),
  _created_at TEXT,
  _last_updated_at TEXT);
CREATE INDEX IF NOT EXISTS src_document_item_number ON src_document_item(edition_id,kind,number);
CREATE INDEX IF NOT EXISTS src_document_item_parent ON src_document_item(parent_item_id) WHERE parent_item_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS src_document_item_passage ON src_document_item(passage_id);
-- A mention in the text of a passage and its target. Offsets count characters of the text with the digest text_sha256.
-- A mention without one target has status ambiguous (candidates_json) or open, with a reason (kb/links.py).
CREATE TABLE IF NOT EXISTS src_passage_link(
  link_id TEXT PRIMARY KEY,
  passage_id TEXT NOT NULL REFERENCES src_source_passage,
  link_kind TEXT NOT NULL CHECK(link_kind IN ('figure','table','section','equation','reference','standard','abbreviation','definition','entity')),
  start_offset INTEGER NOT NULL CHECK(start_offset>=0),
  end_offset INTEGER NOT NULL CHECK(end_offset>start_offset),
  exact TEXT NOT NULL,
  prefix TEXT NOT NULL,
  suffix TEXT NOT NULL,
  text_sha256 TEXT NOT NULL CHECK(length(text_sha256)=64),
  mention_count INTEGER NOT NULL DEFAULT 1 CHECK(mention_count>0),
  target_key TEXT NOT NULL,
  target_item_id TEXT REFERENCES src_document_item,
  target_document_id TEXT REFERENCES source_document,
  target_entity_id TEXT REFERENCES kb_entity,
  target_passage_id TEXT REFERENCES src_source_passage,
  status TEXT NOT NULL CHECK(status IN ('resolved','ambiguous','open')),
  candidates_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(candidates_json)),
  reason TEXT,
  method TEXT NOT NULL,
  method_version TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(passage_id,link_kind,start_offset,target_key),
  CHECK((status='resolved')=((target_item_id IS NOT NULL)+(target_document_id IS NOT NULL)+(target_entity_id IS NOT NULL)
        +(target_passage_id IS NOT NULL)=1)),
  CHECK(status<>'open' OR reason IS NOT NULL));
CREATE INDEX IF NOT EXISTS src_passage_link_open ON src_passage_link(link_kind,target_key) WHERE status<>'resolved';
CREATE INDEX IF NOT EXISTS src_passage_link_item ON src_passage_link(target_item_id) WHERE target_item_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS src_passage_link_entity ON src_passage_link(target_entity_id) WHERE target_entity_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS kb_domain(
  domain_id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  parent_domain_id TEXT REFERENCES kb_domain,
  subject_id TEXT REFERENCES subject,
  _created_at TEXT,
  _last_updated_at TEXT);
CREATE TABLE IF NOT EXISTS kb_entity(
  entity_id TEXT PRIMARY KEY,
  iri TEXT UNIQUE,
  -- Null when no source states the kind of the entity.
  kind TEXT CHECK(kind IN ('class','individual','object_property','datatype_property','annotation_property','datatype','concept','rdf_property')),
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','deprecated')),
  replaced_by TEXT REFERENCES kb_entity,
  valid_from TEXT,
  valid_until TEXT,
  _created_at TEXT,
  _last_updated_at TEXT);
CREATE TABLE IF NOT EXISTS kb_meaning(
  meaning_id TEXT PRIMARY KEY,
  entity_id TEXT NOT NULL REFERENCES kb_entity,
  domain_id TEXT NOT NULL REFERENCES kb_domain,
  definition TEXT NOT NULL,
  -- Null when no record states the kind of the definition.
  definition_kind TEXT CHECK(definition_kind IN ('textual','logical')),
  authority TEXT NOT NULL CHECK(authority IN ('domain_passage','domain_reference','general_reference')),
  passage_id TEXT REFERENCES src_source_passage,
  reference_title TEXT,
  reference_uri TEXT,
  reference_edition TEXT,
  reference_locator TEXT,
  valid_from TEXT,
  valid_until TEXT,
  -- Mark of a known unknown of the meaning (kb/marks.py): the term entity of the case. Code sets it.
  definition_mark TEXT REFERENCES kb_entity,
  -- Every definition of the meaning (skos:definition), one for each language, as JSON-LD language-tagged values:
  -- [{"@value": "...", "@language": "fr"}]. The column definition holds the value of the first item, or ''.
  definitions TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(definitions) AND json_type(definitions)='array'),
  -- Every example of the meaning (skos:example), in the form of the column definitions.
  examples TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(examples) AND json_type(examples)='array'),
  _created_at TEXT,
  _last_updated_at TEXT,
  CHECK(passage_id IS NOT NULL OR (reference_title IS NOT NULL AND reference_uri IS NOT NULL AND reference_edition IS NOT NULL AND reference_locator IS NOT NULL)));
-- A case of a known unknown for which the knowledge base holds no term (kb/marks.py). Code writes and deletes the rows.
CREATE TABLE IF NOT EXISTS kb_vocabulary_gap(
  case_id TEXT NOT NULL,
  record_table TEXT NOT NULL,
  record_id TEXT NOT NULL,
  case_text TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(case_id,record_table,record_id));
CREATE TABLE IF NOT EXISTS kb_lexical_form(
  form_id TEXT PRIMARY KEY,
  written_form TEXT NOT NULL,
  language TEXT NOT NULL,
  normalized TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(written_form,language));
CREATE TABLE IF NOT EXISTS kb_meaning_form(
  meaning_id TEXT NOT NULL REFERENCES kb_meaning,
  form_id TEXT NOT NULL REFERENCES kb_lexical_form,
  form_type TEXT NOT NULL CHECK(form_type IN ('canonical','synonym','abbreviation','acronym','inflection','variant','misspelling')),
  passage_id TEXT REFERENCES src_source_passage,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(meaning_id,form_id,form_type));
CREATE TABLE IF NOT EXISTS src_entity_occurrence(
  occurrence_id TEXT PRIMARY KEY,
  passage_id TEXT NOT NULL REFERENCES src_source_passage,
  form_id TEXT NOT NULL REFERENCES kb_lexical_form,
  meaning_id TEXT REFERENCES kb_meaning,
  start_offset INTEGER,
  end_offset INTEGER,
  method TEXT NOT NULL CHECK(method IN ('parser','pattern','statistical','language_model','manual')),
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(passage_id,form_id,start_offset));
-- A reviewer can assign a meaning without deleting the original candidate evidence.
CREATE TABLE IF NOT EXISTS src_occurrence_review(
  occurrence_id TEXT PRIMARY KEY REFERENCES src_entity_occurrence ON DELETE CASCADE,
  candidate_meaning_ids TEXT NOT NULL CHECK(json_valid(candidate_meaning_ids) AND json_type(candidate_meaning_ids)='array'),
  review_state TEXT NOT NULL CHECK(review_state IN ('pending_context','ambiguous','unresolved')),
  reason TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT);
CREATE TABLE IF NOT EXISTS src_edition_evidence(
  edition_id TEXT NOT NULL REFERENCES document_edition,
  source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
  registration_sha256 TEXT NOT NULL CHECK(length(registration_sha256)=64),
  language TEXT NOT NULL,
  rights_json TEXT NOT NULL CHECK(json_valid(rights_json)),
  acquisition_json TEXT NOT NULL CHECK(json_valid(acquisition_json)),
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(edition_id,registration_sha256));
CREATE TABLE IF NOT EXISTS src_review_gap(
  gap_key TEXT PRIMARY KEY,
  edition_id TEXT NOT NULL REFERENCES document_edition,
  source_id TEXT NOT NULL,
  source_sha256 TEXT NOT NULL CHECK(length(source_sha256)=64),
  review_sha256 TEXT NOT NULL CHECK(length(review_sha256)=64),
  ordinal INTEGER NOT NULL,
  gap_id TEXT,
  locator TEXT,
  finding_json TEXT NOT NULL CHECK(json_valid(finding_json)),
  resolution TEXT,
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(edition_id,source_sha256,review_sha256,ordinal));
-- as_of is the empty text for a run without a date.
CREATE TABLE IF NOT EXISTS kb_reasoning_run(
  run_id TEXT PRIMARY KEY,
  as_of TEXT NOT NULL,
  rule_digest TEXT NOT NULL,
  rounds INTEGER NOT NULL DEFAULT 0,
  derived INTEGER NOT NULL DEFAULT 0,
  inconsistencies INTEGER NOT NULL DEFAULT 0,
  -- The digest of the assertions that the run read (kb/reasoning.py fact_digest). Null for a run of an earlier version.
  fact_digest TEXT,
  _created_at TEXT,
  _last_updated_at TEXT);
CREATE TABLE IF NOT EXISTS kb_fact(
  fact_id TEXT PRIMARY KEY,
  subject TEXT NOT NULL,
  predicate TEXT NOT NULL,
  object TEXT NOT NULL,
  object_kind TEXT NOT NULL DEFAULT 'entity' CHECK(object_kind IN ('entity','literal')),
  datatype TEXT,
  language TEXT,
  origin TEXT NOT NULL CHECK(origin IN ('asserted','derived')),
  passage_id TEXT REFERENCES src_source_passage,
  run_id TEXT REFERENCES kb_reasoning_run,
  valid_from TEXT,
  valid_until TEXT,
  -- The data of the fact that the triple does not hold, as one JSON object, or null. Example: the SSSOM slots
  -- mapping_justification, confidence, author_id and mapping_date of a mapping.
  annotations TEXT CHECK(annotations IS NULL OR (json_valid(annotations) AND json_type(annotations)='object')),
  _created_at TEXT,
  _last_updated_at TEXT,
  UNIQUE(subject,predicate,object,object_kind,datatype,language),
  CHECK((origin='asserted' AND passage_id IS NOT NULL AND run_id IS NULL) OR (origin='derived' AND run_id IS NOT NULL)));
CREATE INDEX IF NOT EXISTS kb_fact_predicate_object ON kb_fact(predicate,object);
CREATE INDEX IF NOT EXISTS kb_fact_object ON kb_fact(object);
-- The passages that state an asserted fact, when the passage of kb_fact does not tell all: a second passage or an ended one.
-- The passage of kb_fact without a row here is a support too, with the dates and the annotations of kb_fact.
-- status withdrawn: a correction says that the passage does not state the fact. valid_until: the source gives an end.
-- ontology.settle_fact writes the passage, the dates and the annotations of kb_fact from these rows.
CREATE TABLE IF NOT EXISTS src_fact_passage(
  fact_id TEXT NOT NULL REFERENCES kb_fact,
  passage_id TEXT NOT NULL REFERENCES src_source_passage,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','withdrawn')),
  valid_from TEXT,
  valid_until TEXT,
  annotations TEXT CHECK(annotations IS NULL OR (json_valid(annotations) AND json_type(annotations)='object')),
  support_key TEXT NOT NULL DEFAULT '',
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(fact_id,passage_id,support_key));
CREATE INDEX IF NOT EXISTS src_fact_passage_passage ON src_fact_passage(passage_id);
CREATE TABLE IF NOT EXISTS kb_inference_rule(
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
  passage_id TEXT NOT NULL REFERENCES src_source_passage,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','withdrawn')),
  valid_from TEXT,
  valid_until TEXT,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(rule_id,version),
  CHECK((kind='case' AND body_sql IS NULL) OR (kind<>'case' AND body_sql IS NOT NULL)));
CREATE TABLE IF NOT EXISTS kb_rule_exception(
  rule_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  position INTEGER NOT NULL,
  negated_predicate TEXT NOT NULL,
  description TEXT NOT NULL,
  passage_id TEXT REFERENCES src_source_passage,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(rule_id,version,position),
  FOREIGN KEY(rule_id,version) REFERENCES kb_inference_rule);
CREATE TABLE IF NOT EXISTS kb_fact_trace(
  fact_id TEXT PRIMARY KEY REFERENCES kb_fact,
  rule_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  run_id TEXT NOT NULL REFERENCES kb_reasoning_run,
  round INTEGER NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT,
  FOREIGN KEY(rule_id,version) REFERENCES kb_inference_rule);
CREATE TABLE IF NOT EXISTS kb_fact_premise(
  fact_id TEXT NOT NULL REFERENCES kb_fact_trace,
  position INTEGER NOT NULL,
  premise_fact_id TEXT NOT NULL REFERENCES kb_fact,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(fact_id,position));
CREATE TABLE IF NOT EXISTS src_edition_watch(
  document_id TEXT PRIMARY KEY REFERENCES source_document,
  announcement_uri TEXT NOT NULL,
  method TEXT NOT NULL,
  last_checked TEXT,
  last_seen_edition_id TEXT REFERENCES document_edition,
  _created_at TEXT,
  _last_updated_at TEXT);
-- A recognition candidate that is no term of the KB. Its occurrences leave the closure check.
-- The key uses the tmp_build_term_candidate columns document_id, normalized and language, and the written form.
-- document_id '' gives the decision to the string in each document. kb_lexical_form holds no row for a decision.
CREATE TABLE IF NOT EXISTS tmp_build_form_decision(
  document_id TEXT NOT NULL DEFAULT '',
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  written_form TEXT NOT NULL,
  decision TEXT NOT NULL CHECK(decision IN ('not_a_term')),
  reason TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(document_id,normalized,language,written_form));
CREATE INDEX IF NOT EXISTS tmp_build_form_decision_normalized ON tmp_build_form_decision(normalized,language);
-- Candidate terms of one recognition run (kb/passages.py terms) per document. The closure check lists each
-- candidate whose normalized form has no meaning and no form decision. method and occurrences are null when the record
-- states none.
CREATE TABLE IF NOT EXISTS tmp_build_term_candidate(
  document_id TEXT NOT NULL REFERENCES source_document,
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  method TEXT CHECK(method IN ('parser','pattern','statistical','language_model','manual')),
  occurrences INTEGER,
  passage_id TEXT REFERENCES src_source_passage,
  noise TEXT,
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(document_id,normalized,language));
-- One removed row of a curated table, with the reason. The removed row is kept as JSON.
CREATE TABLE IF NOT EXISTS hist_record_withdrawal(
  withdrawal_id TEXT PRIMARY KEY,
  table_name TEXT NOT NULL,
  record TEXT NOT NULL,
  reason TEXT NOT NULL,
  withdrawn_on TEXT NOT NULL,
  _created_at TEXT,
  _last_updated_at TEXT);
-- The text extraction of one edition: tool, version, arguments, heading expression and digest of the text.
-- A later extraction with the same tool and arguments must give the same text_sha256.
-- verified_on: the date of the check that computed text_sha256 and span_count from the extracted file.
-- span_count: the count of spans in the extracted file. Both stay null until that check runs.
CREATE TABLE IF NOT EXISTS src_extraction_record(
  edition_id TEXT NOT NULL REFERENCES document_edition,
  tool TEXT NOT NULL,
  tool_version TEXT NOT NULL,
  arguments TEXT NOT NULL,
  heading TEXT,
  text_sha256 TEXT NOT NULL CHECK(length(text_sha256)=64),
  extracted_on TEXT NOT NULL,
  verified_on TEXT CHECK(verified_on IS date(verified_on)),
  span_count INTEGER CHECK(span_count IS NULL OR (typeof(span_count)='integer' AND span_count>=0)),
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(edition_id,tool,arguments));
-- One reader read one form decision. The first four columns are the key of tmp_build_form_decision. reviewer holds the
-- agent run identifier that the workflow script records. reviewed_on holds the date YYYY-MM-DD of the reading.
CREATE TABLE IF NOT EXISTS tmp_build_decision_review(
  document_id TEXT NOT NULL,
  normalized TEXT NOT NULL,
  language TEXT NOT NULL,
  written_form TEXT NOT NULL,
  reviewer TEXT NOT NULL CHECK(trim(reviewer)<>''),
  reviewed_on TEXT NOT NULL CHECK(reviewed_on IS date(reviewed_on)),
  _created_at TEXT,
  _last_updated_at TEXT,
  PRIMARY KEY(document_id,normalized,language,written_form,reviewer),
  FOREIGN KEY(document_id,normalized,language,written_form) REFERENCES tmp_build_form_decision);
-- Current views. A record is current when the as-of date is inside its validity dates (valid_from, valid_until).
-- A replaced record gets valid_until. as_of_date() is a function of the connection: ontology.py registers it with
-- the key as_of of checks.json in the folder of the database, or with --as-of DATE. as_of_date() NULL is a question
-- without a date: each record counts, the ended ones too. A text that is no calendar date decides nothing. A connection
-- without the function cannot read these views or the views that read them.
CREATE VIEW IF NOT EXISTS current_entity AS
  SELECT e.* FROM kb_entity e WHERE (as_of_date() IS NULL OR (e.valid_from IS NULL OR e.valid_from<=as_of_date() OR date(e.valid_from) IS NOT e.valid_from)
    AND (e.valid_until IS NULL OR e.valid_until>as_of_date() OR date(e.valid_until) IS NOT e.valid_until));
-- An assertion is current when kb_fact or an active passage of src_fact_passage holds the date. The row then shows the
-- passage, the dates and the annotations of that interval.
CREATE VIEW IF NOT EXISTS current_assertion AS
  SELECT f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.datatype,f.language,f.origin,
         CASE WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until)) THEN f.passage_id ELSE (SELECT x.passage_id FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)) ORDER BY x.valid_from,x.passage_id,x.rowid LIMIT 1) END AS passage_id,f.run_id,
         CASE WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until)) THEN f.valid_from ELSE (SELECT x.valid_from FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)) ORDER BY x.valid_from,x.passage_id,x.rowid LIMIT 1) END AS valid_from,
         CASE WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until)) THEN f.valid_until ELSE (SELECT x.valid_until FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)) ORDER BY x.valid_from,x.passage_id,x.rowid LIMIT 1) END AS valid_until,
         CASE WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until)) THEN f.annotations ELSE (SELECT x.annotations FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)) ORDER BY x.valid_from,x.passage_id,x.rowid LIMIT 1) END AS annotations,
         f._created_at,f._last_updated_at
  FROM kb_fact f WHERE (f.origin='asserted' AND ((as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) OR EXISTS(SELECT 1 FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)))));
-- The conclusions of the last run that the date can read: those of a run with the same date, those of a run without a date
-- whose period holds the date, and all of them for a question without a date.
CREATE VIEW IF NOT EXISTS current_conclusion AS
  SELECT t.fact_id,t.run_id FROM kb_fact_trace t JOIN kb_fact f USING(fact_id) JOIN kb_reasoning_run u USING(run_id)
  WHERE u.rowid=(SELECT max(rowid) FROM kb_reasoning_run) AND (as_of_date() IS NULL OR u.as_of=as_of_date()
    OR u.as_of='' AND f.origin='derived' AND CASE WHEN json_type(f.annotations,'$.periods')='array'
      THEN EXISTS(SELECT 1 FROM json_each(f.annotations,'$.periods') p WHERE COALESCE(json_extract(p.value,'$[0]')<=as_of_date(),1)
        AND COALESCE(json_extract(p.value,'$[1]')>as_of_date(),1))
      ELSE COALESCE(f.valid_from<=as_of_date(),1) AND COALESCE(f.valid_until>as_of_date(),1) END);
-- current_fact also gives an assertion outside its validity dates that a trace of the last run supports. That row
-- shows the derivation: origin 'derived', the run_id of the trace, and null for the passage, the dates and the
-- annotations of the assertion. kb_fact keeps the assertion. The row needs each premise of the proof at as_of_date().
-- The view has one table in FROM, so that SQLite can use the index of a joined column.
CREATE VIEW IF NOT EXISTS current_fact AS
  SELECT f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.datatype,f.language,
         CASE WHEN f.origin<>'asserted' THEN 'derived' WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) OR EXISTS(SELECT 1 FROM current_assertion a WHERE a.fact_id=f.fact_id) THEN 'asserted' ELSE 'derived' END AS origin,
         CASE WHEN f.origin<>'asserted' THEN NULL WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) THEN f.passage_id ELSE (SELECT a.passage_id FROM current_assertion a WHERE a.fact_id=f.fact_id) END AS passage_id,
         CASE WHEN f.origin='asserted' AND ((as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) OR EXISTS(SELECT 1 FROM current_assertion a WHERE a.fact_id=f.fact_id)) THEN f.run_id ELSE (SELECT t.run_id FROM kb_fact_trace t WHERE t.fact_id=f.fact_id) END AS run_id,
         CASE WHEN f.origin<>'asserted' THEN f.valid_from WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) THEN f.valid_from ELSE (SELECT a.valid_from FROM current_assertion a WHERE a.fact_id=f.fact_id) END AS valid_from,
         CASE WHEN f.origin<>'asserted' THEN f.valid_until WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) THEN f.valid_until ELSE (SELECT a.valid_until FROM current_assertion a WHERE a.fact_id=f.fact_id) END AS valid_until,
         CASE WHEN f.origin<>'asserted' THEN f.annotations WHEN (as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) THEN f.annotations ELSE (SELECT a.annotations FROM current_assertion a WHERE a.fact_id=f.fact_id) END AS annotations,
         f._created_at,f._last_updated_at
  FROM kb_fact f WHERE (f.origin='asserted' AND ((as_of_date() IS NULL OR (f.valid_from IS NULL OR f.valid_from<=as_of_date() OR date(f.valid_from) IS NOT f.valid_from)
    AND (f.valid_until IS NULL OR f.valid_until>as_of_date() OR date(f.valid_until) IS NOT f.valid_until))
    AND NOT (as_of_date() IS NULL AND EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='withdrawn')
      AND NOT EXISTS(SELECT 1 FROM src_fact_passage w WHERE w.fact_id=f.fact_id AND w.status='active')) OR EXISTS(SELECT 1 FROM src_fact_passage x WHERE x.fact_id=f.fact_id AND x.status='active' AND (as_of_date() IS NULL OR (x.valid_from IS NULL OR x.valid_from<=as_of_date() OR date(x.valid_from) IS NOT x.valid_from)
    AND (x.valid_until IS NULL OR x.valid_until>as_of_date() OR date(x.valid_until) IS NOT x.valid_until)))))
    OR (EXISTS(SELECT 1 FROM current_conclusion c WHERE c.fact_id=f.fact_id)
    -- No premise of the proof is outside its dates without a trace of its own. The first test runs one time for each
    -- query: it finds no such assertion at all in most databases, and no row then needs the walk through its proof.
    AND (NOT EXISTS(SELECT 1 FROM kb_fact y WHERE y.origin='asserted'
        AND NOT EXISTS(SELECT 1 FROM current_assertion a WHERE a.fact_id=y.fact_id)
        AND NOT EXISTS(SELECT 1 FROM kb_fact_trace t WHERE t.fact_id=y.fact_id)
        AND EXISTS(SELECT 1 FROM kb_fact_premise p WHERE p.premise_fact_id=y.fact_id))
      OR NOT EXISTS(WITH RECURSIVE proof(fact_id) AS (
        SELECT f.fact_id
        UNION
        SELECT p.premise_fact_id FROM proof JOIN kb_fact_premise p USING(fact_id)
        WHERE NOT EXISTS(SELECT 1 FROM current_assertion y WHERE y.fact_id=proof.fact_id))
      SELECT 1 FROM proof WHERE NOT EXISTS(SELECT 1 FROM current_assertion y WHERE y.fact_id=proof.fact_id)
        AND NOT EXISTS(SELECT 1 FROM kb_fact_trace t WHERE t.fact_id=proof.fact_id))));
-- A meaning is current when it and its entity are current.
CREATE VIEW IF NOT EXISTS current_meaning AS
  SELECT m.* FROM kb_meaning m JOIN current_entity e USING(entity_id)
  WHERE (as_of_date() IS NULL OR (m.valid_from IS NULL OR m.valid_from<=as_of_date() OR date(m.valid_from) IS NOT m.valid_from)
    AND (m.valid_until IS NULL OR m.valid_until>as_of_date() OR date(m.valid_until) IS NOT m.valid_until));
-- Read interface for competency questions.
CREATE VIEW IF NOT EXISTS passage_citation AS
  SELECT p.passage_id,p.locator AS passage_locator,p.summary,p.statement_id,s.section_id,s.locator AS section_locator,
         e.edition_id,e.revision,e.url,d.document_id,d.issuer,d.title
  FROM src_source_passage p JOIN document_section s USING(section_id) JOIN document_edition e USING(edition_id) JOIN source_document d USING(document_id);
CREATE VIEW IF NOT EXISTS entity_label AS
  SELECT m.entity_id,m.meaning_id,m.domain_id,f.written_form AS label,f.language,mf.form_type
  FROM current_meaning m JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form f USING(form_id);
-- definition: the value of the first item of definitions; for a meaning with no item, the column definition (a writer
-- other than kb/ontology.py load can leave definitions empty until the next upgrade, fill_definitions).
-- definitions and examples: the JSON columns of kb_meaning. The view reads the source of one passage by its keys.
CREATE VIEW IF NOT EXISTS entity_definition AS
  SELECT m.entity_id,e.kind,m.meaning_id,m.domain_id,COALESCE(json_extract(m.definitions,'$[0]."@value"'),m.definition) AS definition,
         m.definition_kind,m.authority,
         COALESCE(d.title,m.reference_title) AS source_title,COALESCE(CASE WHEN d.document_id IS NOT NULL THEN n.url END,m.reference_uri) AS source_uri,
         COALESCE(CASE WHEN d.document_id IS NOT NULL THEN n.revision END,m.reference_edition) AS source_edition,
         COALESCE(CASE WHEN d.document_id IS NOT NULL THEN p.locator END,m.reference_locator) AS source_locator,
         m.definitions,m.examples
  FROM current_meaning m JOIN kb_entity e USING(entity_id) LEFT JOIN src_source_passage p ON p.passage_id=m.passage_id
  LEFT JOIN document_section s ON s.section_id=p.section_id LEFT JOIN document_edition n ON n.edition_id=s.edition_id
  LEFT JOIN source_document d ON d.document_id=n.document_id;
CREATE VIEW IF NOT EXISTS relation AS
  SELECT f.* FROM current_fact f JOIN current_entity p ON p.entity_id=f.predicate
  WHERE p.kind IN ('object_property','datatype_property','rdf_property');
-- Each fact of the derivation tree of a root fact, once. The recursion keeps no depth, so a fact reached through
-- many paths is visited once. `ontology.py explain` gives the depth of each step.
-- The view starts a recursion for each root fact, so a query for one root fact reads its own tree only.
CREATE VIEW IF NOT EXISTS fact_explanation AS
  SELECT root.fact_id AS root_id,f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.origin,f.passage_id,
         t.rule_id,t.version,r.passage_id AS rule_passage_id
  FROM kb_fact root CROSS JOIN json_each((
    WITH RECURSIVE step(fact_id) AS (
      SELECT root.fact_id
      UNION
      SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
    SELECT json_group_array(step.fact_id) FROM step)) tree
  CROSS JOIN kb_fact f ON f.fact_id=tree.value LEFT JOIN kb_fact_trace t ON t.fact_id=f.fact_id
  LEFT JOIN kb_inference_rule r ON r.rule_id=t.rule_id AND r.version=t.version;
-- The passages that support a fact: its assertions and rules. An asserted fact with a trace that is outside its
-- validity dates is active through its rule only, so its own passage is history: kb_fact.passage_id and
-- fact_explanation keep it.
CREATE VIEW IF NOT EXISTS fact_source_passage AS
  SELECT DISTINCT root_id AS fact_id,passage_id FROM fact_explanation e WHERE passage_id IS NOT NULL
    AND (rule_id IS NULL OR origin='derived' OR EXISTS(SELECT 1 FROM current_assertion a WHERE a.fact_id=e.fact_id))
  UNION SELECT DISTINCT root_id,rule_passage_id FROM fact_explanation WHERE rule_passage_id IS NOT NULL;
CREATE VIEW IF NOT EXISTS unresolved_occurrence AS
  SELECT o.* FROM src_entity_occurrence o WHERE o.meaning_id IS NULL
    AND NOT EXISTS(SELECT 1 FROM kb_meaning_form mf WHERE mf.form_id=o.form_id)
    AND NOT EXISTS(SELECT 1 FROM kb_lexical_form f JOIN tmp_build_form_decision d ON d.normalized=f.normalized AND d.language=f.language
      WHERE f.form_id=o.form_id AND (d.document_id='' OR d.document_id=(SELECT c.document_id FROM passage_citation c
        WHERE c.passage_id=o.passage_id)));
CREATE VIEW IF NOT EXISTS ambiguous_occurrence AS
  SELECT o.occurrence_id,o.passage_id,o.form_id,count(DISTINCT mf.meaning_id) AS meanings FROM src_entity_occurrence o
  JOIN kb_meaning_form mf USING(form_id) JOIN current_meaning m ON m.meaning_id=mf.meaning_id
  WHERE o.meaning_id IS NULL GROUP BY o.occurrence_id HAVING count(DISTINCT mf.meaning_id)>1;
CREATE VIEW IF NOT EXISTS entity_without_definition AS
  SELECT e.* FROM current_entity e WHERE e.status='active'
    AND NOT EXISTS(SELECT 1 FROM current_meaning m WHERE m.entity_id=e.entity_id);
-- A current meaning with a mark of a known unknown, or with a vocabulary gap row (kb/marks.py).
CREATE VIEW IF NOT EXISTS marked_meaning AS
  SELECT m.* FROM current_meaning m WHERE m.definition_mark IS NOT NULL
    OR EXISTS(SELECT 1 FROM kb_vocabulary_gap g WHERE g.record_table='kb_meaning' AND g.record_id=m.meaning_id);
-- A derived fact (a fact with a kb_fact_trace row) that depends on an incomplete record: a term of the fact or of a
-- fact of its derivation tree (the subject, the predicate, or the object of kind entity) has a marked meaning
-- (view marked_meaning, kb/marks.py). One row for each derived fact, fact of the tree, term and meaning.
-- definition_mark: the mark of the meaning (the term entity of the case), or null when a kb_vocabulary_gap row
-- names the case (case_id).
CREATE VIEW IF NOT EXISTS derived_fact_mark AS
  SELECT DISTINCT root.fact_id AS fact_id,f.fact_id AS premise_fact_id,m.entity_id,m.meaning_id,m.definition_mark,
         g.case_id
  FROM kb_fact_trace root CROSS JOIN json_each((
    WITH RECURSIVE step(fact_id) AS (
      SELECT root.fact_id
      UNION
      SELECT premise.premise_fact_id FROM step JOIN kb_fact_premise premise USING(fact_id))
    SELECT json_group_array(step.fact_id) FROM step)) tree
  CROSS JOIN kb_fact f ON f.fact_id=tree.value
  CROSS JOIN json_each(json_array(f.subject,f.predicate,CASE WHEN f.object_kind='entity' THEN f.object END)) term
  CROSS JOIN marked_meaning m ON m.entity_id=term.value
  LEFT JOIN kb_vocabulary_gap g ON g.record_table='kb_meaning' AND g.record_id=m.meaning_id;
CREATE VIEW IF NOT EXISTS meaning_without_label AS
  SELECT m.* FROM current_meaning m WHERE NOT EXISTS(SELECT 1 FROM kb_meaning_form mf WHERE mf.meaning_id=m.meaning_id AND mf.form_type='canonical');
-- One canonical form of two entities in one domain: pattern recognition cannot resolve its occurrences.
CREATE VIEW IF NOT EXISTS shared_canonical_label AS
  SELECT m.domain_id,f.normalized,f.language,count(DISTINCT m.entity_id) AS entities,group_concat(DISTINCT m.entity_id) AS entity_ids
  FROM current_meaning m JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id AND mf.form_type='canonical'
  JOIN kb_lexical_form f ON f.form_id=mf.form_id GROUP BY m.domain_id,f.normalized,f.language HAVING count(DISTINCT m.entity_id)>1;
-- A candidate term without a meaning and without a form decision for its normalized form and its language.
-- A form decision with document_id '' decides the string in each document.
CREATE VIEW IF NOT EXISTS untriaged_candidate AS
  SELECT c.* FROM tmp_build_term_candidate c WHERE NOT EXISTS(SELECT 1 FROM kb_lexical_form f JOIN kb_meaning_form mf USING(form_id)
      WHERE f.normalized=c.normalized)
    AND NOT EXISTS(SELECT 1 FROM tmp_build_form_decision d WHERE d.normalized=c.normalized AND d.language=c.language
      AND d.document_id IN ('',c.document_id));
-- A lexical node (lexical entry, form, lexical sense, translation node of OntoLex-Lemon) is a fact subject without a
-- kb_entity row. The view excepts a term with an asserted rdf:type fact of a lexical class.
CREATE VIEW IF NOT EXISTS fact_unknown_term AS
  SELECT t.fact_id,t.term FROM (SELECT fact_id,subject AS term FROM current_fact UNION SELECT fact_id,predicate FROM current_fact
    UNION SELECT fact_id,object FROM current_fact WHERE object_kind='entity') t
  WHERE NOT EXISTS(SELECT 1 FROM kb_entity e WHERE e.entity_id=t.term)
    AND substr(t.term,1,instr(t.term,':')-1) NOT IN ('rdf','rdfs','owl','xsd','kb')
    AND NOT EXISTS(SELECT 1 FROM current_fact y WHERE y.subject=t.term AND y.predicate='rdf:type' AND y.origin='asserted'
      AND y.object IN ('ontolex:LexicalEntry','ontolex:Word','ontolex:MultiWordExpression','ontolex:Affix','ontolex:Form','ontolex:LexicalSense','vartrans:Translation'));
-- Coverage: documents with passages and no recognition result; cited passages without summary.
CREATE VIEW IF NOT EXISTS document_without_recognition AS
  SELECT e.document_id,count(*) AS passages FROM src_source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) GROUP BY e.document_id
  HAVING sum(EXISTS(SELECT 1 FROM src_entity_occurrence o WHERE o.passage_id=p.passage_id))=0;
CREATE VIEW IF NOT EXISTS document_without_term_run AS
  SELECT e.document_id,count(*) AS passages FROM src_source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) WHERE NOT EXISTS(SELECT 1 FROM tmp_build_term_candidate c WHERE c.document_id=e.document_id)
  GROUP BY e.document_id;
CREATE VIEW IF NOT EXISTS cited_passage_without_summary AS
  SELECT p.passage_id FROM src_source_passage p WHERE (p.summary IS NULL OR trim(p.summary)='') AND (
    EXISTS(SELECT 1 FROM kb_meaning m WHERE m.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM kb_meaning_form f WHERE f.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM kb_fact f WHERE f.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM kb_inference_rule r WHERE r.passage_id=p.passage_id)
    OR EXISTS(SELECT 1 FROM kb_rule_exception x WHERE x.passage_id=p.passage_id));
-- Structure: classes without an asserted superclass, entities with no asserted fact other than a type,
-- object properties without domain or range. The structure views read the current views.
CREATE VIEW IF NOT EXISTS class_without_superclass AS
  SELECT e.entity_id FROM current_entity e WHERE e.kind='class' AND NOT EXISTS(SELECT 1 FROM current_assertion f WHERE f.subject=e.entity_id AND f.predicate='rdfs:subClassOf' AND f.object<>e.entity_id);
-- Predicates that declare an entity and give no domain relation: the two fixed names rdf:type and
-- rdfs:isDefinedBy. The view reads no table: no record of the knowledge base adds a declaration predicate.
-- structure adds the predicates of the key declaration of checks.json (or of --declaration for one run).
CREATE VIEW IF NOT EXISTS declaration_predicate AS
  SELECT 'rdf:type' AS predicate UNION SELECT 'rdfs:isDefinedBy';
CREATE VIEW IF NOT EXISTS entity_without_relation AS
  SELECT e.entity_id,e.kind FROM current_entity e WHERE NOT EXISTS(SELECT 1 FROM current_assertion f WHERE f.predicate NOT IN (SELECT predicate FROM declaration_predicate)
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
  SELECT r.rule_id,r.version FROM kb_inference_rule r WHERE r.kind IN ('owl2rl','kb') AND r.status='active' AND r.valid_until IS NULL
    AND EXISTS(SELECT 1 FROM kb_inference_rule n WHERE n.rule_id=r.rule_id AND n.version>r.version);
-- A form decision that no reader read: no tmp_build_decision_review row. closure leaves out the decisions that the triage
-- rules of kb/triage.py give.
CREATE VIEW IF NOT EXISTS decision_without_review AS
  SELECT d.document_id,d.normalized,d.language,d.written_form,d.decision,d.reason FROM tmp_build_form_decision d
  WHERE NOT EXISTS(SELECT 1 FROM tmp_build_decision_review r WHERE r.document_id=d.document_id AND r.normalized=d.normalized
      AND r.language=d.language AND r.written_form=d.written_form);
-- A document whose passages carry span digests and whose edition has no extraction record.
CREATE VIEW IF NOT EXISTS document_without_extraction AS
  SELECT e.document_id,e.edition_id,count(*) AS passages FROM src_source_passage p JOIN document_section s USING(section_id)
  JOIN document_edition e USING(edition_id) WHERE p.span_sha256 IS NOT NULL
    AND NOT EXISTS(SELECT 1 FROM src_extraction_record x WHERE x.edition_id=e.edition_id)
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
      JOIN kb_meaning_form mf USING(meaning_id) JOIN kb_lexical_form f USING(form_id)
      WHERE f.language='zxx' AND instr(f.written_form,':')>0 GROUP BY m.entity_id,f.normalized ORDER BY 1,3) n
  GROUP BY n.entity_id HAVING count(*)>1;
-- A type that only rules prp-dom or prp-rng give: no asserted type of the entity is the class or a subclass of it, and
-- kb_entity.kind does not state the class. Each OWL property kind also states rdf:Property.
CREATE VIEW IF NOT EXISTS type_from_domain_only AS
  SELECT f.subject AS entity_id,f.object AS class,t.rule_id FROM current_fact f JOIN kb_fact_trace t USING(fact_id)
  WHERE f.predicate='rdf:type' AND f.origin='derived' AND t.rule_id IN ('owl2rl:prp-dom','owl2rl:prp-rng')
    AND f.object NOT IN ('owl:Thing','rdfs:Resource')
    AND NOT EXISTS(SELECT 1 FROM current_fact a WHERE a.subject=f.subject AND a.predicate='rdf:type' AND a.origin='asserted'
      AND (a.object=f.object OR EXISTS(SELECT 1 FROM current_fact c WHERE c.subject=a.object AND c.predicate='rdfs:subClassOf'
        AND c.object=f.object)))
    AND NOT EXISTS(SELECT 1 FROM kb_entity e WHERE e.entity_id=f.subject AND (
      (e.kind='class' AND f.object IN ('owl:Class','rdfs:Class'))
      OR (e.kind='individual' AND f.object='owl:NamedIndividual')
      OR (e.kind='object_property' AND f.object IN ('owl:ObjectProperty','rdf:Property'))
      OR (e.kind='datatype_property' AND f.object IN ('owl:DatatypeProperty','rdf:Property'))
      OR (e.kind='annotation_property' AND f.object IN ('owl:AnnotationProperty','rdf:Property'))
      OR (e.kind='datatype' AND f.object='rdfs:Datatype')
      OR (e.kind='concept' AND f.object='skos:Concept')
      OR (e.kind='rdf_property' AND f.object='rdf:Property')));

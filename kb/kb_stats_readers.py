"""Read-only readers of kb/kb_stats.py: metric definitions, one observation of a SQLite store, its indexes.

A metric is one entry of METRICS: its group, definition, relation, filter and distinct key. {name} in a relation is a
table of the store. An ontology table also has the name of the earlier ontology layer: the reader takes the earlier name
when the store lacks the present one. A store without the relation gives the status unavailable with a reason code.

Each statement is its own short read. A store in WAL mode gives a private look only when SQLite can read it without
a new -wal or -shm file. The process of the caller must hold no open connection to an observed store: a close of the
header file drops the POSIX file locks of the process.
"""
from collections import namedtuple
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

from collection_store import open_collection
import mcp_catalog
import search_index
from harness import local_models
from resource_store import REMOVED_ONTOLOGY_TABLES

HEADER = b'SQLite format 3\0'
APPROXIMATE_BYTES = 2 << 30     # fast mode reads the highest rowid instead of a row count above this file size
BUSY_SECONDS = 1.0
WRITER_WAIT = 2.0
EARLIER = {prefix + name: name for prefix in ('kb_', 'src_', 'tmp_build_', 'hist_') for name in REMOVED_ONTOLOGY_TABLES}
SIDE_SUFFIXES = ('-journal', '-wal', '-shm')

# Reason code -> text. A result carries the code, and a public result carries no other text of a reason.
REASONS = {
    'missing': 'the file is absent',
    'unreadable': 'the operating system refuses the read',
    'not_regular': 'the path is no regular file, or it uses a symbolic link',
    'refused': 'the catalog refuses the path',
    'denied': 'the private store has no current project authorization',
    'not_a_database': 'the file is no SQLite database',
    'empty_file': 'the file has no content',
    'corrupt': 'SQLite reports damaged content',
    'locked': 'a writer holds the store',
    'writer_active': 'a writer started a change during the read',
    'changed': 'the revision changed during the observation',
    'journal': 'committed content waits in a write-ahead log that SQLite can read only with a new file beside the store',
    'unknown_schema': 'no reader knows the schema',
    'no_relation': 'the store has no table or column for this count',
    'needs_exact': 'fast mode reads row counts only; exact mode gives this count',
    'no_date_in_question': 'the request gives no date (--as-of), and this count needs one',
    'budget': 'the time budget ended; run the store again with a larger --seconds or without it',
    'interrupted': 'the operator stopped the observation',
    'no_record': 'the store holds no record that gives this value',
    'not_recorded': 'no table records this property',
    'no_index': 'the index file is absent',
    'vector_definition': 'the vector model that kb.json or the settings name has a fault; kb/vector_index.py models --db PATH names it',
    'unsupported': 'the SQLite library lacks the function that this count needs',
    'adapter': 'the catalog has no query adapter for this file format',
    'read_error': 'SQLite refuses the statement',
}

# The reasons of a project with a storage setting. The result of another project does not hold them.
COPY_REASONS = {
    'server_copy': 'the collection comes from PostgreSQL, and this count needs a file',
    'no_copy': 'no copy of the collection answers; the key copy names the cause',
}

GROUPS = {'identity': 'Identity and status', 'storage': 'Storage', 'sources': 'Sources', 'knowledge': 'Knowledge',
          'quality': 'Coverage and quality', 'search': 'Search and NLP'}
Metric = namedtuple('Metric', 'id group definition relation where key distinct by value')
METRICS = []


def metric(id, group, definition, relation, where='', key='', *, distinct=False, by=None, value=None):
    """distinct: count the different values of key; else each row has one key. by: one count for each value of by."""
    METRICS.append(Metric(id, group, definition, relation, where, key, distinct, by, value))


LIFECYCLE = ("CASE WHEN valid_until<=:as_of THEN 'ended' WHEN valid_from>:as_of THEN 'future' ELSE 'current' END")
PASSAGE_EDITION = '{src_source_passage} p JOIN {document_section} s USING(section_id)'

# Sources
metric('documents', 'sources', 'Works: registered source documents.', '{source_document}', key='document_id')
metric('issuers', 'sources', 'Different issuer texts of the documents.', '{source_document}', key='issuer', distinct=True)
metric('editions', 'sources', 'Registered editions of the documents.', '{document_edition}', key='edition_id')
metric('documents_with_several_editions', 'sources', 'Documents with two or more editions.',
       '(SELECT document_id FROM {document_edition} GROUP BY document_id HAVING count(*)>1)', key='document_id')
metric('editions_by_publication_type', 'sources', 'Editions for each publication type.', '{document_edition}',
       key='edition_id', by='publication_type')
metric('editions_by_language', 'sources', 'Editions for each language of the edition evidence. An edition with two '
       'languages counts in both.', '{src_edition_evidence}', key='edition_id', distinct=True, by='language')
metric('editions_by_publication_year', 'sources', 'Editions for each year of the publication date.',
       '{publication_dates}', 'publication_date IS NOT NULL', 'edition_id', by='substr(publication_date,1,4)')
metric('editions_with_publication_date', 'sources', 'Editions with a recorded publication date.',
       '{publication_dates}', "publication_date IS NOT NULL AND publication_date<>''", 'edition_id')
metric('editions_with_url', 'sources', 'Editions with a recorded address. The tool opens no address.',
       '{document_edition}', "trim(url)<>''", 'edition_id')
metric('sections', 'sources', 'Registered sections of the editions.', '{document_section}', key='section_id')
metric('passages', 'sources', 'Registered source passages. Embeddings and index parts are no passages.',
       '{src_source_passage}', key='passage_id')
metric('original_digests', 'sources', 'Distinct originals: different SHA-256 values of source bytes in the receipt, '
       'representation, edition evidence and discovery tables.', '{originals}', key='sha256', distinct=True)
metric('editions_with_original_digest', 'sources', 'Editions with at least one SHA-256 of source bytes.',
       '{originals}', 'edition_id IN (SELECT edition_id FROM {document_edition})', 'edition_id', distinct=True)
metric('acquisition_receipts', 'sources', 'Editions with an acquisition receipt.', '{acquisition_receipt}', key='edition_id')
metric('receipts_by_content_type', 'sources', 'Acquisition receipts for each content type.', '{acquisition_receipt}',
       key='edition_id', by='content_type')
metric('editions_with_rights', 'sources', 'Editions with rights data. The count does not judge the rights.',
       '{src_edition_evidence}', "rights_json NOT IN ('{{}}','')", 'edition_id', distinct=True)
metric('extracted_editions', 'sources', 'Editions with a text extraction record.', '{src_extraction_record}',
       key='edition_id', distinct=True)
metric('discovery_sources', 'sources', 'Source editions of the discovery table.', '{discovery_source}',
       key='source_id, edition_id')
metric('discovery_sources_by_kind', 'sources', 'Discovery source editions for each source kind.', '{discovery_source}',
       key='source_id, edition_id', by='source_kind')
metric('discovery_pages', 'sources', 'Physical pages: different page numbers of each discovery source edition.',
       '(SELECT DISTINCT source_id,edition_id,page_number FROM {discovery_record} WHERE page_number IS NOT NULL)',
       key='source_id, edition_id, page_number')
metric('discovery_rows', 'sources', 'Discovery records of a table row.', '{discovery_record}',
       "row_locator IS NOT NULL AND row_locator<>''", 'discovery_id')
metric('media_by_type', 'sources', 'Media references for each media type. The type image includes figures.',
       '{media_reference}', key='media_reference_id', by='media_type')
metric('media_with_local_file', 'sources', 'Media references that name a local file or an extracted image file.',
       '{media_reference}', "local_path IS NOT NULL OR json_extract(metadata_json,'$.image_file') IS NOT NULL",
       'media_reference_id')
metric('media_with_license', 'sources', 'Media references with a license text. The text can state that no license is known.',
       '{media_reference}', "trim(coalesce(license_name,''))<>''", 'media_reference_id')
metric('media_segments_by_type', 'sources', 'Text segments of media for each segment type.', '{media_segment}',
       key='segment_id', by='segment_type')
metric('figures', 'sources', 'Media references with a figure segment.', '{media_segment}', "segment_type='figure'",
       'media_reference_id', distinct=True)
metric('cited_passages', 'sources', 'Passages that a meaning, a form, a fact, a rule or an exception cites.',
       '{cited}', key='passage_id', distinct=True)
metric('cited_statements', 'sources', 'Source statements that a rule version or a resource revision cites.',
       '{cited_statements}', key='statement_id', distinct=True)

# Knowledge
metric('entities', 'knowledge', 'Entities of the ontology layer.', '{kb_entity}', key='entity_id')
metric('entities_by_kind', 'knowledge', 'Entities for each kind. The kinds class and concept hold the concepts.',
       '{kb_entity}', key='entity_id', by='kind')
metric('concepts', 'knowledge', 'Entities of the kinds class and concept.', '{kb_entity}', "kind IN ('class','concept')",
       'entity_id')
metric('meanings', 'knowledge', 'Meanings of entities. One entity can have several meanings.', '{kb_meaning}', key='meaning_id')
metric('definitions', 'knowledge', 'Meanings with a definition text.', '{kb_meaning}', "trim(definition)<>''", 'meaning_id')
metric('definition_statements', 'knowledge', 'Source statements of the kind definition.', '{source_statement}',
       "statement_kind='definition'", 'statement_id')
metric('lexical_forms', 'knowledge', 'Written forms, one for each text and language.', '{kb_lexical_form}', key='form_id')
metric('terms', 'knowledge', 'Different pairs of normalized text and language of the written forms.',
       '(SELECT DISTINCT normalized,language FROM {kb_lexical_form})', key='normalized, language')
metric('forms_by_language', 'knowledge', 'Written forms for each language tag.', '{kb_lexical_form}', key='form_id',
       by='language')
metric('meaning_forms_by_type', 'knowledge', 'Links of a meaning to a written form for each form type.',
       '{kb_meaning_form}', key='meaning_id, form_id, form_type', by='form_type')
metric('aliases', 'knowledge', 'Links of a meaning to a written form of a type other than canonical.',
       '{kb_meaning_form}', "form_type<>'canonical'", 'meaning_id, form_id, form_type')
metric('statement_aliases', 'knowledge', 'Alias labels of source statements.', '{term_alias}',
       key='label, language, statement_id')
metric('statements', 'knowledge', 'Source statements.', '{source_statement}', key='statement_id')
metric('statements_by_kind', 'knowledge', 'Source statements for each kind.', '{source_statement}', key='statement_id',
       by='statement_kind')
metric('facts', 'knowledge', 'Stored facts, asserted and inferred.', '{kb_fact}', key='fact_id')
metric('facts_by_origin', 'knowledge', 'Stored facts for each origin. A derived fact comes from a rule.', '{kb_fact}',
       key='fact_id', by='origin')
metric('relations', 'knowledge', 'Facts whose object is an entity.', '{kb_fact}', "object_kind='entity'", 'fact_id')
metric('relation_types', 'knowledge', 'Different predicates of the facts whose object is an entity.', '{kb_fact}',
       "object_kind='entity'", 'predicate', distinct=True)
metric('facts_by_predicate', 'knowledge', 'Stored facts for each predicate.', '{kb_fact}', key='fact_id', by='predicate')
metric('statement_relations_by_predicate', 'knowledge', 'Links between source statements for each predicate.',
       '{statement_relationship}', key='subject_id, predicate, object_id', by='predicate')
metric('rules', 'knowledge', 'Versions of inference and case rules.', '{kb_inference_rule}', key='rule_id, version')
metric('rule_identities', 'knowledge', 'Different inference and case rules, without their versions.',
       '{kb_inference_rule}', key='rule_id', distinct=True)
metric('rules_by_kind', 'knowledge', 'Rule versions for each kind.', '{kb_inference_rule}', key='rule_id, version', by='kind')
metric('rule_versions', 'knowledge', 'Rule versions of the statement layer.', '{rule_version}', key='rule_id, version')
metric('rule_premises', 'knowledge', 'Premises of the rule versions of the statement layer.', '{rule_premise}',
       key='rule_id, version, position')
metric('rule_exceptions', 'knowledge', 'Exceptions of the inference and case rules.', '{kb_rule_exception}',
       key='rule_id, version, position')
metric('proofs', 'knowledge', 'Facts with a stored proof step.', '{kb_fact_trace}', key='fact_id')
metric('proof_links', 'knowledge', 'Links of a proof step to a premise fact.', '{kb_fact_premise}', key='fact_id, position')
metric('resource_revisions', 'knowledge', 'Revisions of engineering resources.', '{resource_revision}',
       key='resource_id, revision')
metric('resources', 'knowledge', 'Different engineering resources, without their revisions.', '{resource_revision}',
       key='resource_id', distinct=True)
LATEST = ('(SELECT r.* FROM {resource_revision} r WHERE r.revision=(SELECT max(x.revision) FROM {resource_revision} x '
          'WHERE x.resource_id=r.resource_id))')
metric('resources_by_kind', 'knowledge', 'Resources for each kind of the highest revision. The kind protocol holds the '
       'procedures and methods.', LATEST, key='resource_id', by='kind')
metric('procedures', 'knowledge', 'Resources of the kinds protocol and process in the highest revision.', LATEST,
       "kind IN ('protocol','process')", 'resource_id')
metric('procedure_steps', 'knowledge', 'Steps of all protocol revisions.', '{protocol_step}',
       key='resource_id, revision, position')
metric('checklists', 'knowledge', 'Resources with a checklist, without their revisions.', '{resource_checklist}',
       key='resource_id', distinct=True)
metric('checklist_items', 'knowledge', 'Items of all checklist revisions.', '{checklist_item}',
       key='resource_id, revision, position')
metric('calculations', 'knowledge', 'Resources with a calculation, without their revisions.', '{resource_calculation}',
       key='resource_id', distinct=True)
metric('resource_links_by_relation', 'knowledge', 'Links between resource revisions for each relation.',
       '{resource_link}', key='resource_id, revision, relation, target_id, target_revision', by='relation')
metric('resource_snapshots', 'knowledge', 'Reviewed snapshots of the resources.', '{resource_snapshot}', key='snapshot_id')
metric('reviewed_decisions', 'knowledge', 'Form decisions with at least one recorded reading.',
       '(SELECT DISTINCT document_id,normalized,language,written_form FROM {tmp_build_decision_review})',
       key='document_id, normalized, language, written_form')
metric('form_decisions', 'knowledge', 'Decisions on written forms of the term recognition.', '{tmp_build_form_decision}',
       key='document_id, normalized, language, written_form')

# Coverage and quality
metric('entities_by_domain', 'quality', 'Entities for each domain label of their meanings. An entity of two domains '
       'counts in both.', '{kb_meaning} m JOIN {kb_domain} d USING(domain_id)', key='m.entity_id', distinct=True, by='d.label')
metric('statements_by_subject', 'quality', 'Source statements for each subject. A statement of two subjects counts in both.',
       '{statement_subject} t JOIN {subject} s USING(subject_id)', key='t.statement_id', by='s.name')
metric('statements_by_discipline', 'quality', 'Source statements for each discipline.', '{statement_discipline}',
       key='statement_id', by='discipline')
metric('passages_by_edition', 'quality', 'Passages for each edition with at least one passage.', PASSAGE_EDITION,
       key='p.passage_id', by='s.edition_id')
metric('editions_with_passage', 'quality', 'Editions with at least one passage.', PASSAGE_EDITION, key='s.edition_id',
       distinct=True)
metric('entities_by_status', 'quality', 'Entities for each lifecycle status.', '{kb_entity}', key='entity_id', by='status')
metric('statements_by_status', 'quality', 'Source statements for each lifecycle status.', '{source_statement}',
       key='statement_id', by='status')
metric('rules_by_status', 'quality', 'Rule versions for each lifecycle status.', '{kb_inference_rule}',
       key='rule_id, version', by='status')
metric('facts_by_validity', 'quality', 'Facts for each state of their validity dates on the as-of date.', '{kb_fact}',
       key='fact_id', by=LIFECYCLE)
metric('stale_facts', 'quality', 'Facts whose validity ended on or before the as-of date.', '{kb_fact}',
       'valid_until<=:as_of', 'fact_id')
metric('facts_with_start_date', 'quality', 'Facts with a recorded start date of their validity.', '{kb_fact}',
       "coalesce(valid_from,'')<>''", 'fact_id')
metric('facts_with_end_date', 'quality', 'Facts with a recorded end date of their validity.', '{kb_fact}',
       "coalesce(valid_until,'')<>''", 'fact_id')
metric('facts_without_dates', 'quality', 'Facts without a start date and without an end date.', '{kb_fact}',
       "coalesce(valid_from,'')='' AND coalesce(valid_until,'')=''", 'fact_id')
metric('superseded_editions', 'quality', 'Editions with a recorded successor.', '{edition_successor}',
       key='previous_edition_id', distinct=True)
metric('withdrawals_by_table', 'quality', 'Removed records that the history table keeps, for each table.',
       '{hist_record_withdrawal}', key='withdrawal_id', by='table_name')
metric('resources_reviewed', 'quality', 'Resource revisions with a review date.', '{resource_dates}',
       "reviewed_at IS NOT NULL AND reviewed_at<>''", 'resource_id, revision')
metric('facts_with_evidence', 'quality', 'Facts with a passage, or with a stored proof step.', '{kb_fact} f',
       'f.passage_id IS NOT NULL OR EXISTS(SELECT 1 FROM {kb_fact_trace} t WHERE t.fact_id=f.fact_id)', 'fact_id')
metric('unsupported_facts', 'quality', 'Facts without a passage and without a stored proof step.', '{kb_fact} f',
       'f.passage_id IS NULL AND NOT EXISTS(SELECT 1 FROM {kb_fact_trace} t WHERE t.fact_id=f.fact_id)', 'fact_id')
metric('meanings_with_passage', 'quality', 'Meanings that cite a passage.', '{kb_meaning}', 'passage_id IS NOT NULL',
       'meaning_id')
metric('unsupported_meanings', 'quality', 'Meanings without a passage and without a reference address.', '{kb_meaning}',
       "passage_id IS NULL AND trim(coalesce(reference_uri,''))=''", 'meaning_id')
metric('passages_without_locator', 'quality', 'Passages with an empty locator.', '{src_source_passage}',
       "trim(coalesce(locator,''))=''", 'passage_id')
metric('passages_with_digest', 'quality', 'Passages with the SHA-256 of their text.', '{src_source_passage}',
       'span_sha256 IS NOT NULL', 'passage_id')
metric('cited_passages_without_summary', 'quality', 'Cited passages with an empty summary.', '{src_source_passage}',
       "trim(coalesce(summary,''))='' AND passage_id IN (SELECT passage_id FROM {cited})", 'passage_id')
metric('entities_without_meaning', 'quality', 'Active entities without a meaning.', '{kb_entity} e',
       "e.status='active' AND e.entity_id NOT IN (SELECT entity_id FROM {kb_meaning})", 'entity_id')
metric('marked_meanings', 'quality', 'Meanings with a mark of an incomplete definition or with a vocabulary gap.',
       '{kb_meaning} m', "m.definition_mark IS NOT NULL OR m.meaning_id IN (SELECT record_id FROM {kb_vocabulary_gap} "
       "WHERE record_table='kb_meaning')", 'meaning_id')
SURPLUS = 'coalesce(sum(copies-1),0)'
# Counted table, key, equal value and filter of each count of duplicates. kb/duplicate_content.py reads the examples with them.
DUPLICATES = {
    'duplicate_passages': ('{src_source_passage}', 'passage_id', 'span_sha256', 'span_sha256 IS NOT NULL'),
    'duplicate_statements': ('{source_statement}', 'statement_id', 'statement_text', ''),
    'duplicate_documents': ('{source_document}', 'document_id', 'lower(trim(issuer)),lower(trim(title))', ''),
}


def duplicate_metric(id, definition, key):
    """The records after the first one for each equal value."""
    table, _, group, where = DUPLICATES[id]
    metric(id, 'quality', definition, f'(SELECT count(*) AS copies FROM {table}' + (f' WHERE {where}' if where else '') +
           f' GROUP BY {group} HAVING count(*)>1)', key=key, value=SURPLUS)


duplicate_metric('duplicate_passages', 'Surplus passages: for each text digest, the passages after the first one.', 'span_sha256')
duplicate_metric('duplicate_statements', 'Surplus statements: for each exact text, the statements after the first one.', 'statement_text')
duplicate_metric('duplicate_documents', 'Surplus documents: for each pair of issuer and title without letter case, the documents after '
                 'the first one.', 'issuer, title')
metric('originals_of_several_editions', 'quality', 'Source digests that two or more editions share.',
       '(SELECT sha256 FROM {originals} GROUP BY sha256 HAVING count(DISTINCT edition_id)>1)', key='sha256')
metric('orphan_references', 'quality', 'Rows whose foreign key names an absent row, for each table. SQLite finds them '
       'with PRAGMA foreign_key_check.', 'PRAGMA foreign_key_check', key='table, rowid, foreign key', by='table')
metric('facts_with_unknown_subject', 'quality', 'Facts whose subject has no entity row. A lexical node can be such a subject.',
       '{kb_fact} f', 'NOT EXISTS(SELECT 1 FROM {kb_entity} e WHERE e.entity_id=f.subject)', 'fact_id')
metric('contradicting_statements', 'quality', 'Statement links with the predicate contradicts.', '{statement_relationship}',
       "predicate='contradicts'", 'subject_id, predicate, object_id')
metric('contradicting_resources', 'quality', 'Resource links with the relation contradicts.', '{resource_link}',
       "relation='contradicts'", 'resource_id, revision, relation, target_id, target_revision')
metric('constraint_violations', 'quality', 'Facts with the predicate kb:violates, which the reasoning run writes.',
       '{kb_fact}', "predicate='kb:violates'", 'fact_id')
metric('run_inconsistencies', 'quality', 'Inconsistencies that the last reasoning run recorded.',
       '(SELECT inconsistencies FROM {kb_reasoning_run} ORDER BY rowid DESC LIMIT 1)', key='run_id',
       value='max(inconsistencies)')
metric('open_review_gaps', 'quality', 'Findings of a source review without a resolution.', '{src_review_gap}',
       "trim(coalesce(resolution,''))=''", 'gap_key')
metric('vocabulary_gaps', 'quality', 'Recorded cases for which the store holds no term.', '{kb_vocabulary_gap}',
       key='case_id, record_table, record_id')
metric('occurrences', 'quality', 'Recognized occurrences of a written form in a passage.', '{src_entity_occurrence}',
       key='occurrence_id')
metric('occurrences_without_meaning', 'quality', 'Recognized occurrences without an assigned meaning.',
       '{src_entity_occurrence}', 'meaning_id IS NULL', 'occurrence_id')
metric('occurrence_reviews_by_state', 'quality', 'Occurrences in review for each review state.', '{src_occurrence_review}',
       key='occurrence_id', by='review_state')
metric('undecided_candidates', 'quality', 'Term candidates without a meaning for the normalized text and without a form '
       'decision for the text and the language.', '{tmp_build_term_candidate} c', 'c.normalized NOT IN (SELECT f.normalized '
       'FROM {kb_lexical_form} f JOIN {kb_meaning_form} mf USING(form_id)) AND NOT EXISTS(SELECT 1 FROM '
       "{tmp_build_form_decision} d WHERE d.normalized=c.normalized AND d.language=c.language AND d.document_id IN "
       "('',c.document_id))", 'document_id, normalized, language')
metric('discovery_sources_by_status', 'quality', 'Discovery source editions for each status. partial and failed state an '
       'incomplete extraction.', '{discovery_source}', key='source_id, edition_id', by='discovery_status')
metric('discovery_records_by_status', 'quality', 'Discovery records for each status.', '{discovery_record}',
       key='discovery_id', by='discovery_status')
metric('discovery_records_by_text_status', 'quality', 'Discovery records for each origin of their text.',
       '{discovery_record}', key='discovery_id', by='text_status')
metric('discovery_records_by_ocr_status', 'quality', 'Discovery records for each state of the character recognition.',
       '{discovery_record}', key='discovery_id', by='ocr_status')
metric('discovery_records_by_language', 'quality', 'Discovery records for each language tag. The empty tag states no '
       'recorded language.', '{discovery_record}', key='discovery_id', by='language')

# Private project store: record counts only, no content.
metric('private_records', 'knowledge', 'Different private records, without their revisions.', '{private_record}',
       key='record_id', distinct=True)
metric('private_revisions', 'knowledge', 'Revisions of private records.', '{private_record}', key='record_id, revision')

# Records that the search programs read, for each record kind.
ELIGIBLE = {
    'statement': ('{source_statement}', ''),
    'passage': ('{src_source_passage}', ''),
    'fact': ('{kb_fact}', ''),
    'resource': ('{resource_revision} r JOIN {source_statement} s USING(statement_id)', ''),
    'media': ('{media_reference}', ''),
    'discovery': ('{discovery_record}', "discovery_status<>'excluded'"),
}
FULL_TEXT = {'statement_fts': 'statement', 'resource_fts': 'resource', 'discovery_fts': 'discovery'}
# Properties of the requirements that no table records. The result names them instead of a zero.
ABSENT = (
    ('source_tables', 'sources', 'Tables of the sources.'),
    ('formulas', 'sources', 'Formulas of the sources.'),
    ('accessible_originals', 'sources', 'Originals that the computer can open.'),
    ('missing_originals', 'sources', 'Registered originals without an accessible file.'),
    ('original_bytes', 'storage', 'Bytes of the originals and of the derived image files.'),
)
# Counts that code gives, with the interface, the filter and the distinct key.
CODED = {
    'table_rows': ('storage', 'Rows of each logical table. Fast mode gives the highest rowid of a store above 2 GiB.',
                   'each table of sqlite_schema', 'no internal table of a full-text index', 'rowid or primary key'),
    'internal_rows': ('storage', 'Rows of each internal table of a full-text index. These rows are no records.',
                      'each shadow table', 'internal tables of a full-text index', 'rowid'),
    'tables': ('storage', 'Logical tables.', 'PRAGMA table_list', 'types table and virtual', 'name'),
    'internal_tables': ('storage', 'Internal tables of the full-text indexes.', 'PRAGMA table_list', 'type shadow', 'name'),
    'indexes': ('storage', 'B-tree indexes, with the indexes of unique constraints.', 'sqlite_schema', "type='index'", 'name'),
    'views': ('storage', 'Views.', 'sqlite_schema', "type='view'", 'name'),
    'main_bytes': ('storage', 'Bytes of the database file.', 'file metadata', '', 'physical file'),
    'journal_bytes': ('storage', 'Bytes of the journal, write-ahead log and shared memory files.', 'file metadata',
                      'suffixes -journal, -wal, -shm', 'physical file'),
    'page_size': ('storage', 'Bytes of one page.', 'database header', '', 'store'),
    'pages': ('storage', 'Pages of the database file.', 'database header', '', 'page number'),
    'free_pages': ('storage', 'Pages without content.', 'database header', '', 'page number'),
    'physical_bytes': ('storage', 'Page bytes for each use: record tables, B-tree indexes, full-text internals.',
                       'dbstat', '', 'page number'),
    'eligible_records': ('search', 'Records that the search programs read, for each kind.', 'ELIGIBLE relations',
                         'discovery records without the status excluded', 'record key'),
    'store_full_text_records': ('search', 'Records of each full-text index inside the store.', 'document size tables',
                                '', 'rowid'),
    'word_index_records': ('search', 'Records of the word index for each kind.', 'search_meta', '', 'kind, ident, revision'),
    'word_index_bytes': ('search', 'Bytes of the word index file.', 'file metadata', '', 'physical file'),
    'word_index_terms': ('search', 'Different terms of the word index.', 'search_term', '', 'term'),
    'vector_index_bytes': ('search', 'Bytes of the vector file.', 'file metadata', '', 'physical file'),
    'vector_parts': ('search', 'Text and picture parts for each kind. One record can have several parts.', 'record_part',
                     '', 'kind, id, revision, part'),
    'vector_records': ('search', 'Records with at least one part for each kind.', 'record_part', '', 'kind, id, revision'),
    'vector_texts': ('search', 'Different part contents. Equal contents share one embedding.', 'record_part', '', 'digest'),
    'embeddings': ('search', 'Embeddings for each model and size. Several embeddings of one passage are no several passages.',
                   'embedding', '', 'model, size, digest'),
    'missing_embeddings': ('search', 'Part contents without an embedding for each model and size of the file.',
                           'record_part, embedding', '', 'digest'),
    'embedding_bytes': ('search', 'Bytes of the vector values for each model and size.', 'embedding', '',
                        'model, size, digest'),
    'competency_questions': ('knowledge', 'Questions of the question file that checks.json beside the store names.',
                             'question file', 'rows with an ID and a level', 'question ID'),
}
RATIOS = {
    'original_digest_coverage': ('editions_with_original_digest', 'editions'),
    'rights_coverage': ('editions_with_rights', 'editions'),
    'publication_date_coverage': ('editions_with_publication_date', 'editions'),
    'edition_passage_coverage': ('editions_with_passage', 'editions'),
    'fact_evidence_coverage': ('facts_with_evidence', 'facts'),
    'meaning_passage_coverage': ('meanings_with_passage', 'meanings'),
    'passage_digest_coverage': ('passages_with_digest', 'passages'),
    'passage_citation_coverage': ('cited_passages', 'passages'),
    'word_index_coverage': ('word_index_records', 'eligible_records', 'the kinds of the word index'),
    'store_full_text_coverage': ('store_full_text_records', 'eligible_records', 'the kinds of the full-text indexes'),
    'vector_index_coverage': ('vector_records', 'eligible_records'),
}


def definitions():
    """Definition, source relation, filter and distinct key of each count."""
    result = {}
    for item in METRICS:
        result[item.id] = dict(group=item.group, definition=item.definition, relation=item.relation.replace('{{', '{'),
                               filter=item.where.replace('{{', '{').replace('}}', '}') or None, distinct_key=item.key,
                               by=item.by)
    for name, (group, text, relation, where, key) in CODED.items():
        result[name] = dict(group=group, definition=text, relation=relation, filter=where or None, distinct_key=key, by=None)
    for name, group, text in ABSENT:
        result[name] = dict(group=group, definition=text, relation=None, filter=None, distinct_key=None, by=None)
    return result


class StoreError(Exception):
    def __init__(self, code):
        super().__init__({**REASONS, **COPY_REASONS}[code])
        self.code = code


def unavailable(code, revision=None):
    return dict(value=None, status='unavailable', reason=code, revision=revision)


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def read_header(path):
    """The fields of the 100-byte database header. The read takes no SQLite lock."""
    try:
        with open(path, 'rb') as source:
            raw = source.read(100)
    except FileNotFoundError:
        raise StoreError('missing') from None
    except OSError:
        raise StoreError('unreadable') from None
    if not raw:
        raise StoreError('empty_file')
    if len(raw) < 100 or not raw.startswith(HEADER):
        raise StoreError('not_a_database')

    def number(offset, size=4):
        return int.from_bytes(raw[offset:offset + size], 'big')
    return dict(page_size=65536 if number(16, 2) == 1 else number(16, 2), wal=raw[18] == 2 or raw[19] == 2,
                change_counter=number(24), pages=number(28), free_pages=number(36), schema_cookie=number(40),
                user_version=number(60), application_id=number(68), last_writer=number(96))


def side_files(path):
    """Size and time of each journal file beside the store."""
    result = {}
    for suffix in SIDE_SUFFIXES:
        try:
            row = os.stat(str(path) + suffix)
        except OSError:
            continue
        result[suffix] = [row.st_size, row.st_mtime_ns]
    return result


def fingerprint(path, header=None):
    """State of a store without a read of its content: header counters, file metadata and journal files.

    An open WAL connection keeps a lock for its whole life, and a close of the header file would drop it. The caller
    then gives the header of the earlier read, and the write-ahead log shows each commit.
    """
    header = header or read_header(path)
    row = os.stat(path)
    sides = side_files(path)
    parts = [row.st_size, header['change_counter'], header['schema_cookie'], sides.get('-wal'),
             row.st_mtime_ns if header['wal'] else None]
    revision = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]
    return dict(revision=revision, bytes=row.st_size, mtime_ns=row.st_mtime_ns, file=[row.st_dev, row.st_ino],
                header=header, sides=sides)


def file_digest(path):
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def error_code(error):
    text = str(error).lower()
    if 'locked' in text or 'busy' in text:
        return 'locked'
    if 'interrupted' in text:
        return 'interrupted'
    if 'not a database' in text or 'encrypted' in text:
        return 'not_a_database'
    if 'malformed json' in text:
        return 'read_error'
    if 'malformed' in text or 'corrupt' in text:
        return 'corrupt'
    if 'no such table' in text or 'no such column' in text:
        return 'no_relation'
    if 'no such function' in text or 'no such module' in text:
        return 'unsupported'
    if 'unable to open' in text or 'readonly' in text or 'disk i/o' in text:
        return 'unreadable'
    return 'read_error'


PENDING_BYTE = 0x40000000       # a SQLite writer locks this byte while it waits for the readers


def writer_waits(descriptor):
    """True when another process waits for the end of the reads of a file in rollback mode."""
    try:
        import fcntl
        if sys.platform == 'darwin':
            found = struct.unpack('qqihh', fcntl.fcntl(descriptor, fcntl.F_GETLK, struct.pack(
                'qqihh', PENDING_BYTE, 1, 0, fcntl.F_RDLCK, 0)))[3]
        elif sys.platform == 'linux':
            found = struct.unpack('hhqqi4x', fcntl.fcntl(descriptor, fcntl.F_GETLK, struct.pack(
                'hhqqi4x', fcntl.F_RDLCK, 0, PENDING_BYTE, 1, 0)))[0]
        else:
            return False
    except (ImportError, OSError):
        return False
    return found != fcntl.F_UNLCK


class Reader:
    """One read-only connection. Each statement ends its read transaction, so a writer can commit between two of them."""

    def __init__(self, path, *, as_of, deadline=None):
        self.path, self.deadline, self.as_of = Path(path), deadline, as_of
        self.code = self.descriptor = None
        options = ''
        if read_header(path)['wal']:
            sides = side_files(path)
            if sides.get('-wal', [0])[0] == 0 and '-shm' not in sides:
                options = '&immutable=1'       # the main file holds all content, and SQLite writes no side file
            elif '-shm' in sides and '-wal' in sides:
                options = '&readonly_shm=1'
            else:
                raise StoreError('journal')
        try:
            self.db = open_collection(self.path, 'statistics', options=options, timeout=BUSY_SECONDS)
        except sqlite3.Error as error:
            raise StoreError(error_code(error)) from None
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute('PRAGMA query_only=ON')
            self.db.execute('PRAGMA trusted_schema=OFF')
            self.db.create_function('as_of_date', 0, lambda: as_of, deterministic=True)
            self.journal = str(path) + '-journal'
            self.descriptor = os.open(path, os.O_RDONLY)
            self.db.set_progress_handler(self.watch, 200000)
            self.types = {row['name']: row['type'] for row in self.rows('PRAGMA main.table_list')
                          if not row['name'].startswith('sqlite_')}
        except BaseException:
            self.close()
            raise

    def watch(self):
        if self.deadline is not None and time.monotonic() > self.deadline:
            self.code = 'budget'
        elif writer_waits(self.descriptor) or not self.had_journal and os.path.exists(self.journal):
            self.code = 'writer_active'     # the statement ends, so that the writer can commit
        return self.code is not None

    def rows(self, sql, values=None):
        """Every row of one statement. A writer that starts during the read stops it; the read repeats after the commit."""
        for attempt in range(3):
            if self.deadline is not None and time.monotonic() > self.deadline:
                raise StoreError('budget')
            self.code = None
            self.had_journal = os.path.exists(self.journal)
            try:
                return self.db.execute(sql, values or {}).fetchall()
            except sqlite3.Error as error:
                code = self.code or error_code(error)
                if code != 'writer_active' or attempt == 2:
                    raise StoreError(code) from None
                end = time.monotonic() + WRITER_WAIT
                time.sleep(0.05)
                while time.monotonic() < end and (os.path.exists(self.journal) or writer_waits(self.descriptor)):
                    time.sleep(0.05)
            except UnicodeDecodeError:
                raise StoreError('corrupt') from None

    def table(self, name):
        if name in self.types:
            return quoted(name)
        if EARLIER.get(name) in self.types:
            return quoted(EARLIER[name])
        raise StoreError('no_relation')

    def union(self, parts):
        """One relation from the parts whose tables the store holds."""
        found = []
        for name, sql in parts:
            try:
                found.append(sql.format(self.table(name)))
            except StoreError:
                continue
        if not found:
            raise StoreError('no_relation')
        return '(' + ' UNION '.join(found) + ')'

    def expand(self, text):
        special = {
            'originals': (('acquisition_receipt', 'SELECT edition_id,sha256 FROM {}'),
                          ('source_representation', 'SELECT edition_id,sha256 FROM {}'),
                          ('src_edition_evidence', 'SELECT edition_id,source_sha256 AS sha256 FROM {}'),
                          ('discovery_source', 'SELECT edition_id,source_sha256 AS sha256 FROM {} '
                                               'WHERE source_sha256 IS NOT NULL')),
            'cited': tuple((name, 'SELECT passage_id FROM {} WHERE passage_id IS NOT NULL') for name in
                           ('kb_meaning', 'kb_meaning_form', 'kb_fact', 'kb_inference_rule', 'kb_rule_exception')),
            'cited_statements': (('rule_version', 'SELECT cited_statement_id AS statement_id FROM {}'),
                                 ('resource_revision', 'SELECT statement_id FROM {} WHERE statement_id IS NOT NULL')),
        }

        def name(match):
            key = match.group(1)
            return self.union(special[key]) if key in special else self.table(key)
        return re.sub(r'\{([a-z_0-9]+)\}', name, text).replace('{{', '{').replace('}}', '}')

    def close(self):
        self.db.close()
        if self.descriptor is not None:     # after the connection, because this close drops the locks of the process
            os.close(self.descriptor)
            self.descriptor = None


def groups(rows):
    return [dict(key=row[0], value=row[1]) for row in rows]


def total(record, keys=None):
    if record is None:
        return None
    return (sum(row['value'] for row in record['rows'] if keys is None or row['key'] in keys) if 'rows' in record
            else record['value'])


def plain(item):
    """A row count of one table: fast mode gives it."""
    return (not item.where and not item.distinct and not item.by and not item.value
            and re.fullmatch(r'\{(?!originals|cited)[a-z_0-9]+\}', item.relation) is not None)


def row_count(reader, name, approximate):
    if approximate and reader.types.get(name) == 'table':
        try:
            found = reader.rows(f'SELECT max(rowid) FROM {quoted(name)}')[0][0]
            return dict(value=found or 0, status='approximate', method='highest rowid')
        except StoreError as error:
            if error.code != 'no_relation':     # a table without a rowid
                raise
    return dict(value=reader.rows(f'SELECT count(*) FROM {quoted(name)}')[0][0], status='exact')


def read_metric(reader, item, mode, approximate):
    if item.id == 'orphan_references':
        if mode != 'exact':
            raise StoreError('needs_exact')
        found = {}
        for row in reader.rows('PRAGMA foreign_key_check'):
            found[row[0]] = found.get(row[0], 0) + 1
        return dict(rows=[dict(key=key, value=found[key]) for key in sorted(found)], status='exact')
    relation, where = reader.expand(item.relation), reader.expand(item.where)
    if reader.as_of is None and ':as_of' in item.where + (item.by or ''):
        raise StoreError('no_date_in_question')
    if plain(item):
        return row_count(reader, relation.strip('"').replace('""', '"'), approximate and mode == 'fast')
    if mode != 'exact':
        raise StoreError('needs_exact')
    count = item.value or (f'count(DISTINCT {item.key})' if item.distinct else 'count(*)')
    values = {name: reader.as_of for name in ('as_of',) if ':as_of' in relation + where + (item.by or '')}
    tail = f' FROM {relation}' + (f' WHERE {where}' if where else '')
    if item.by:
        return dict(rows=groups(reader.rows(f'SELECT {item.by},{count}{tail} GROUP BY 1 ORDER BY 2 DESC,1', values)),
                    status='exact')
    value = reader.rows(f'SELECT {count}{tail}', values)[0][0]
    if value is None:
        raise StoreError('no_record')
    return dict(value=value, status='exact')


def table_rows(reader, internal, approximate):
    result = []
    states = set()
    for name, kind in sorted(reader.types.items()):
        if kind == 'view' or (kind == 'shadow') != internal:
            continue
        if kind == 'virtual' and name + '_docsize' in reader.types:
            record = row_count(reader, name + '_docsize', False)
        else:
            record = row_count(reader, name, approximate)
        states.add(record['status'])
        result.append(dict(key=name, value=record['value']))
    return dict(rows=result, status='approximate' if 'approximate' in states else 'exact',
                **({'method': 'highest rowid of a rowid table'} if 'approximate' in states else {}))


def physical_bytes(reader):
    names = {row['name']: (row['type'], row['tbl_name']) for row in reader.rows('SELECT name,type,tbl_name FROM sqlite_schema')}
    found = {}
    for name, size in reader.rows('SELECT name,sum(pgsize) FROM dbstat GROUP BY name'):
        kind, table = names.get(name, ('table', name))
        use = ('full_text_internal' if reader.types.get(table) == 'shadow' else
               'schema' if name.startswith('sqlite_') and name not in names else 'index' if kind == 'index' else 'record_table')
        found[use] = found.get(use, 0) + size
    return dict(rows=[dict(key=key, value=found[key]) for key in sorted(found)], status='exact')


def eligible(reader):
    rows = []
    for kind, (relation, where) in ELIGIBLE.items():
        try:
            sql = f'SELECT count(*) FROM {reader.expand(relation)}' + (f' WHERE {where}' if where else '')
        except StoreError:
            continue
        rows.append(dict(key=kind, value=reader.rows(sql)[0][0]))
    if not rows:
        raise StoreError('no_relation')
    return dict(rows=rows, status='exact')


def store_full_text(reader):
    rows = [dict(key=name, value=reader.rows(f'SELECT count(*) FROM {quoted(name + "_docsize")}')[0][0])
            for name in FULL_TEXT if name + '_docsize' in reader.types]
    if not rows:
        raise StoreError('no_relation')
    return dict(rows=rows, status='exact')


def competency_questions(path):
    checks = Path(path).with_name('checks.json')
    try:
        value = json.loads(checks.read_text(encoding='utf-8'))['cq']['questions']
    except (OSError, ValueError, KeyError, TypeError):
        raise StoreError('not_recorded') from None
    from ontology import checks_path, cq_levels
    try:
        return dict(value=len(cq_levels(checks_path(checks, value))), status='exact')
    except (OSError, ValueError):
        raise StoreError('missing') from None


def schema_state(reader):
    """Name the schema: private, knowledge_base, earlier_schema or unknown."""
    names = {name for name, kind in reader.types.items() if kind == 'table'}
    if names == {'private_record', 'private_reference'}:
        return 'private', ['private'], ['private_records'], None
    if not {'source_document', 'source_statement'} & names:
        return 'unknown', [], [], None
    try:
        layers, tools = mcp_catalog.capabilities(reader.db, file_checked=True)
        return 'knowledge_base', layers, tools, None
    except (ValueError, sqlite3.Error) as error:
        return 'earlier_schema', [], [], str(error)


def index_file(path, source_path, read):
    """Observe one index file of a store: its state, its counts and the proof that the file stayed unchanged."""
    result = dict(state='missing', reason='no_index', metrics={})
    try:
        if not path.is_file():
            return result
        before = fingerprint(path)
        result.update(bytes=before['bytes'], built_at=utc(before['mtime_ns'] / 1e9), revision=before['revision'])
        read(result)
        after = fingerprint(path)
        result['unchanged'] = after == before
        if not result['unchanged']:
            result.update(state='changing', reason='changed')
    except StoreError as error:
        result.update(state='unavailable', reason=error.code)
    except OSError:
        result.update(state='unavailable', reason='unreadable')
    return result


def utc(seconds):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(seconds))


def word_index(source, token, mode, as_of, deadline):
    path = search_index._cache_path(Path(source))

    def read(result):
        with closing(Reader(path, as_of=as_of, deadline=deadline)) as reader:
            state = dict(tuple(row) for row in reader.rows('SELECT key,value FROM search_state'))
            ready = state.get('version') == search_index.INDEX_VERSION and token is not None and search_index.same_source(state.get('source'), token)
            result.update(state='ready' if ready else 'stale', version=state.get('version'),
                          reader_version=search_index.INDEX_VERSION, reason=None)
            counts = result['metrics']
            counts['word_index_records'] = dict(rows=groups(reader.rows(
                'SELECT kind,count(*) FROM search_meta GROUP BY kind ORDER BY kind')), status='exact')
            counts['word_index_terms'] = dict(value=reader.rows('SELECT count(*) FROM search_term')[0][0], status='exact')
    return index_file(path, source, read)


def vector_set(key, value, state, token):
    """One set of vectors from its mark. The key is NAME@COMMIT, or sha256:<32> for the choice of a project."""
    key, _, size = key.removeprefix('ready:').rpartition(':')
    name, _, revision = key.rpartition('@')
    if not name:
        name, revision = json.loads(state.get(f'definition_text:{key}', '{}')).get('name', ''), key
    return dict(model=name, model_revision=revision, size=int(size), state='ready' if token is not None and search_index.same_source(value, token) else 'stale')


def vector_index(source, token, mode, as_of, deadline):
    try:
        path = Path(local_models.vector_model(local_models.settings(), source)['index'])
    except ValueError:
        return dict(state='unavailable', reason='vector_definition', metrics={})

    def read(result):
        with closing(Reader(path, as_of=as_of, deadline=deadline)) as reader:
            state = dict(tuple(row) for row in reader.rows('SELECT key,value FROM vector_state'))
            sets = [vector_set(key, value, state, token) for key, value in sorted(state.items()) if key.startswith('ready:')]
            result.update(version=state.get('version'), sets=sets, reason=None,
                          state='ready' if sets and all(item['state'] == 'ready' for item in sets) else
                          'stale' if sets else 'incomplete')
            if mode != 'exact':
                return
            counts = result['metrics']
            counts['vector_parts'] = dict(rows=groups(reader.rows(
                'SELECT kind,count(*) FROM record_part GROUP BY kind ORDER BY kind')), status='exact')
            counts['vector_records'] = dict(rows=groups(reader.rows(
                'SELECT kind,count(*) FROM (SELECT DISTINCT kind,id,revision FROM record_part) GROUP BY kind ORDER BY kind')),
                status='exact')
            counts['vector_texts'] = dict(value=reader.rows('SELECT count(DISTINCT digest) FROM record_part')[0][0],
                                          status='exact')
            found = reader.rows('SELECT model,size,count(*) FROM embedding GROUP BY model,size ORDER BY model,size')
            names = [f'{row[0]}:{row[1]}' for row in found]
            counts['embeddings'] = dict(rows=[dict(key=name, value=row[2]) for name, row in zip(names, found)], status='exact')
            counts['embedding_bytes'] = dict(rows=[dict(key=name, value=2 * row[1] * row[2])
                                                   for name, row in zip(names, found)], status='exact')
            counts['missing_embeddings'] = dict(rows=[dict(key=name, value=reader.rows(
                'SELECT count(*) FROM (SELECT DISTINCT digest FROM record_part) p WHERE NOT EXISTS(SELECT 1 FROM embedding e '
                'WHERE e.model=:model AND e.size=:size AND e.digest=p.digest)', dict(model=row[0], size=row[1]))[0][0])
                for name, row in zip(names, found)], status='exact')
    return index_file(path, source, read)


def storage_metrics(state):
    header = state['header']
    revision = state['revision']
    values = dict(main_bytes=state['bytes'], journal_bytes=sum(row[0] for row in state['sides'].values()),
                  page_size=header['page_size'], pages=header['pages'], free_pages=header['free_pages'])
    return {name: dict(value=value, status='exact', revision=revision) for name, value in values.items()}


def coded_readers(path, mode, approximate):
    def exact(call):
        def run(reader):
            if mode != 'exact':
                raise StoreError('needs_exact')
            return call(reader)
        return run

    def kinds(*names):
        return lambda reader: dict(value=sum(kind in names for kind in reader.types.values()), status='exact')
    return {
        'tables': kinds('table', 'virtual'), 'internal_tables': kinds('shadow'), 'views': kinds('view'),
        'indexes': lambda reader: dict(value=reader.rows("SELECT count(*) FROM sqlite_schema WHERE type='index'")[0][0],
                                       status='exact'),
        'table_rows': lambda reader: table_rows(reader, False, approximate and mode == 'fast'),
        'internal_rows': exact(lambda reader: table_rows(reader, True, False)),
        'physical_bytes': exact(physical_bytes),
        'eligible_records': eligible if not approximate or mode == 'exact' else exact(eligible),
        'store_full_text_records': store_full_text,
        'competency_questions': lambda reader: competency_questions(path),
    }


SEMANTIC = {'eligible_records', 'store_full_text_records', 'competency_questions'}
STOPS = {'locked', 'budget', 'not_a_database', 'unreadable', 'missing'}


def observe(path, *, mode='fast', as_of, deadline=None, digest=False, private=False, progress=None):
    """One observation of a store. The result is partial when a count failed or the revision changed twice."""
    started = time.monotonic()
    result = dict(state='partial', reason=None, consistent=False, observed_at=utc(time.time()), revision=None, schema=None,
                  schema_state=None, layers=[], tools=[], layers_error=None, identity={}, metrics={}, indexes={}, proof={}, originals=None)
    metrics = result['metrics']
    first = last = None
    try:
        first = fingerprint(path)
        before = file_digest(path) if digest else None
        result['identity'] = dict(user_version=first['header']['user_version'],
                                  schema_cookie=first['header']['schema_cookie'],
                                  last_writer_version=first['header']['last_writer'],
                                  journal_mode='wal' if first['header']['wal'] else 'rollback',
                                  modified_at=utc(first['mtime_ns'] / 1e9))
        result['revision'] = first['revision']
        metrics.update(storage_metrics(first))
        for attempt in range(2):        # a store that changed gives a second read of the counts of the earlier revision
            result['reason'] = None
            observe_once(path, result, mode, as_of, deadline, private, progress)
            last = fingerprint(path)
            metrics.update(storage_metrics(last))
            stale = [name for name, record in metrics.items() if record.get('revision') != last['revision']]
            result['consistent'] = not stale
            result['revision'] = last['revision']
            if not stale and result['reason'] is None or result['reason'] not in (None, 'locked'):
                break
        if not result['consistent'] and result['reason'] is None:
            result['reason'] = 'changed'
        index_state(path, result, mode, as_of, deadline)
        if digest:
            result['proof']['sha256_unchanged'] = file_digest(path) == before
            result['proof']['sha256'] = before
    except StoreError as error:
        result['reason'] = error.code
    except OSError:
        result['reason'] = 'missing' if not os.path.exists(path) else 'unreadable'
    if first is not None:
        try:
            last = fingerprint(path)
        except (StoreError, OSError):
            last = None
        fields = ('bytes', 'mtime_ns', 'file', 'header', 'sides')
        result['proof'].update(method='header change counter, schema cookie, file size, file time and journal files',
                               unchanged=last is not None and all(first[name] == last[name] for name in fields),
                               bytes_before=first['bytes'], bytes_after=last and last['bytes'],
                               change_counter_before=first['header']['change_counter'],
                               change_counter_after=last and last['header']['change_counter'],
                               journal_files_before=sorted(first['sides']), journal_files_after=last and sorted(last['sides']))
    code = result['reason'] or 'no_relation'
    for name in definitions():
        metrics.setdefault(name, unavailable(code, result['revision']))
    for name, _, _ in ABSENT:
        metrics[name] = unavailable('not_recorded', result['revision'])
    result['ratios'] = ratios(metrics)
    if result['reason'] is None and result['consistent']:
        broken = [record['reason'] for record in metrics.values() if record.get('reason') in
                  ('corrupt', 'read_error', 'writer_active', 'locked', 'budget')]
        result['reason'] = broken[0] if broken else 'unknown_schema' if result['schema_state'] == 'unknown' else None
        result['state'] = 'partial' if result['reason'] else 'complete'
    result['seconds'] = round(time.monotonic() - started, 3)
    return result


def observe_once(path, result, mode, as_of, deadline, private, progress):
    metrics = result['metrics']
    header = read_header(path)
    known_header = header if header['wal'] else None
    try:
        reader = Reader(path, as_of=as_of, deadline=deadline)
    except StoreError as error:
        result['reason'] = error.code
        return
    with closing(reader):
        state, result['layers'], result['tools'], result['layers_error'] = schema_state(reader)
        result['schema_state'] = state
        if state == 'private' and not private:
            result['reason'] = 'denied'
            for name in definitions():      # the counts of a refused store stay out of the result
                if name not in ('main_bytes', 'journal_bytes', 'page_size', 'pages', 'free_pages'):
                    metrics[name] = unavailable('denied', result['revision'])
            return
        try:
            result['schema'] = {name: [row['name'] for row in reader.rows(f'PRAGMA table_xinfo({quoted(name)})')]
                                for name, kind in sorted(reader.types.items()) if kind in ('table', 'virtual')}
        except StoreError as error:
            result['reason'] = error.code
            return
        size = os.stat(path).st_size
        work = dict(coded_readers(path, mode, size > APPROXIMATE_BYTES))
        for item in METRICS:
            work[item.id] = lambda reader, item=item: read_metric(reader, item, mode, size > APPROXIMATE_BYTES)
        for name, call in work.items():
            revision = fingerprint(path, known_header)['revision']
            known = metrics.get(name)
            if known is not None and known['revision'] == revision and known.get('reason') not in (
                    'locked', 'writer_active', 'budget'):
                continue
            if progress:
                progress(name)
            if state == 'unknown' and (name in SEMANTIC or name in {item.id for item in METRICS}):
                metrics[name] = unavailable('unknown_schema', revision)
                continue
            try:
                record = call(reader)
            except StoreError as error:
                record = unavailable(error.code)
                if error.code in STOPS and name != 'competency_questions':
                    result['reason'] = error.code
            after = fingerprint(path, known_header)['revision']
            # A count that ran across a commit belongs to no single revision.
            record['revision'] = revision if after == revision else None
            metrics[name] = record
            if result['reason'] is not None:
                return
        if mode == 'exact' and state != 'unknown':
            try:
                result['originals'] = {row[0] for row in reader.rows(
                    'SELECT DISTINCT sha256 FROM ' + reader.expand('{originals}')) if row[0]}
            except StoreError:
                result['originals'] = None


def index_state(path, result, mode, as_of, deadline):
    if result['schema_state'] in (None, 'unknown', 'private') or result['reason'] == 'denied':
        return
    try:
        with closing(Reader(path, as_of=as_of, deadline=deadline)) as reader:
            token = search_index._source_token(reader.db)
    except (StoreError, sqlite3.Error, OSError):
        token = None
    metrics = result['metrics']
    for name, read in (('word', word_index), ('vector', vector_index)):
        found = result['indexes'][name] = read(path, token, mode, as_of, deadline)
        if found.get('bytes') is not None:
            metrics[f'{name}_index_bytes'] = dict(value=found['bytes'], status='exact', revision=found['revision'],
                                                  revision_of=f'{name} index')
        counts = found.pop('metrics')
        names = [key for key, row in CODED.items() if row[0] == 'search' and key.startswith(
            ('word_',) if name == 'word' else ('vector_', 'embedding', 'missing_embeddings'))]
        for key in names:
            if key in counts:
                metrics[key] = dict(counts[key], revision=found['revision'], revision_of=f'{name} index')
            elif key not in metrics or metrics[key]['status'] == 'unavailable':
                code = found['reason'] or 'needs_exact'
                metrics[key] = dict(unavailable(code, found.get('revision')), revision_of=f'{name} index')


def ratios(metrics):
    """Each ratio with its two counts. A zero or absent denominator gives null."""
    result = {}
    for name, (upper, lower, *scope) in RATIOS.items():
        # The word index leaves discovery records to the full-text index of the store.
        keys = {'word_index_coverage': ELIGIBLE.keys() - {'discovery'}, 'store_full_text_coverage': {
            FULL_TEXT[row['key']] for row in metrics.get(upper, {}).get('rows', []) if row['key'] in FULL_TEXT}}.get(name)
        numerator, denominator = total(metrics.get(upper)), total(metrics.get(lower), keys)
        value = reason = None
        if numerator is None or denominator is None:
            reason = 'a count is unavailable'
        elif denominator == 0:
            reason = 'the denominator is 0'
        else:
            value = numerator / denominator
        result[name] = dict(value=value, numerator=upper, denominator=lower, scope=scope[0] if scope else None,
                            numerator_value=numerator,
                            denominator_value=denominator, reason=reason,
                            status='unavailable' if value is None else 'approximate' if 'approximate' in (
                                metrics[upper]['status'], metrics[lower]['status']) else 'exact')
    return result


def regular(path):
    """The reason code of a path that the catalog rules refuse, or None."""
    try:
        row = os.lstat(path)
    except FileNotFoundError:
        return 'missing'
    except OSError:
        return 'unreadable'
    if not stat.S_ISREG(row.st_mode) or Path(path).absolute() != Path(path).resolve():
        return 'not_regular'
    return None

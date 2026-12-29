"""Serve only the named SQLite files in the operator's MCP catalog."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager, suppress
import gc
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time

from collection_store import Attempt, Storage, StoreFault, is_sample, open_collection, refusal_cause, storage_file
import excerpts
from external_sources import registered_sources
from fact_attestations import OCCURRENCE_PREFIX, add_attestations
from annotation_schema import (PUBLIC_COMMON_ANNOTATION_KEYS, PUBLIC_LEGACY_ANNOTATION_KEYS,
                                public_annotations, validate_annotation_fields)
from file_cache import file_value, kept_keys, list_rows, list_total, same_file, store, stored_path
from provider_live import ENDPOINT, SharedQuota, authorize, dbpedia_resource, query as query_live, read_policy
import settings
from resource_mcp import (ARGUMENTS, ARRAY_SHAPES, CASE_TOOLS, FIELD_TYPES, SCHEMAS, DamagedFile, PackageFiles, TOOL_ARGUMENTS, CASE_LIMIT, case_query, case_tables, serve,
                          validate_arguments)
from resource_store import BASE_TABLES, public_only, read_json, verify_common
from knowledge_contract import IMPACT_DIRECTION, IMPACT_FRONTIER_FIELDS
import rule_search
from search_index import LANGUAGE_TAG, _normalize, form_meanings, language_condition, register_normalized
from project_catalog import authorized_private, discovery, locator, project_binding, read_project_data, source_name
from one_database import project_graph_path

PACKAGE = Path(__file__).resolve().parents[1]
CANONICAL_FILE = PACKAGE / 'kb/mcp-catalog.json'

STATEMENTS = """
SELECT t.statement_id, t.statement_text, t.statement_kind, t.status, t.scope, t.limits,
       s.section_id, s.locator, e.edition_id, e.revision, e.url, d.document_id, d.issuer, d.title
FROM source_statement t LEFT JOIN document_section s USING(section_id)
LEFT JOIN document_edition e USING(edition_id) LEFT JOIN source_document d USING(document_id)"""

PASSAGES = """
SELECT p.passage_id, p.statement_id, p.locator, p.summary, p.span_sha256, s.section_id,
       s.locator AS section_locator, e.edition_id, e.revision, e.url, d.document_id, d.issuer, d.title
FROM src_source_passage p LEFT JOIN document_section s USING(section_id)
LEFT JOIN document_edition e USING(edition_id) LEFT JOIN source_document d USING(document_id)"""

FACTS = """
SELECT fact_id, subject, predicate, object, object_kind, datatype, language, origin,
       passage_id, run_id, valid_from, valid_until FROM kb_fact"""

FACTS_WITH_ANNOTATIONS = """
SELECT fact_id, subject, predicate, object, object_kind, datatype, language, origin,
       passage_id, run_id, valid_from, valid_until, annotations FROM kb_fact"""

# The entities with a written form that holds a text. The subject and the object of a fact read one result.
FORM_ENTITIES = """
WITH named_form(form_id) AS MATERIALIZED (
    SELECT form_id FROM kb_lexical_form WHERE instr(normalized(written_form),?)>0
)
SELECT DISTINCT m.entity_id FROM kb_meaning_form mf CROSS JOIN kb_meaning m USING(meaning_id)
WHERE mf.form_id IN (SELECT form_id FROM named_form)"""
NAMED_ENTITIES = """
WITH named_entity(entity_id) AS MATERIALIZED (SELECT value FROM json_each(?))"""


class NamedEntities:
    """The entities with a written form that holds a text, as one JSON text. len gives their count for kept_keys."""

    def __init__(self, rows):
        self.count, self.text = len(rows), json.dumps([row[0] for row in rows])

    def __len__(self):
        return self.count


def named_entities(db, term, clock=None):
    """NamedEntities of a normalized text. One read of the written forms serves each page and the count of a list of facts."""
    before = clock and clock.fetched

    def make():
        rows = clock.fetch(db, FORM_ENTITIES, (term,)) if clock else db.execute(FORM_ENTITIES, (term,)).fetchall()
        return None if clock and clock.ended else NamedEntities(rows)
    found = kept_keys(db, ('entities of a written form', term), make)
    if clock:
        clock.fetched = before      # the count of these entities is no count of the list
    return (found or NamedEntities(())).text


FACT_SUBJECT_FORM = 'subject IN (SELECT entity_id FROM named_entity)'
FACT_OBJECT_FORM = "object_kind='entity' AND object IN (SELECT entity_id FROM named_entity)"

SUBJECT_FORM_COLUMNS = {
    'kb_meaning': {'meaning_id', 'entity_id'},
    'kb_meaning_form': {'meaning_id', 'form_id'},
    'kb_lexical_form': {'form_id', 'written_form'},
}


# Only these fixed projections and filters can reach SQLite.
SEARCH = {
    'statements': (STATEMENTS, 't.statement_id', ('t.statement_id', 't.statement_text')),
    'passages': (PASSAGES, 'p.passage_id', ('p.passage_id', 'p.summary', 'p.locator')),
    'facts': (FACTS, 'fact_id', ('fact_id', 'subject', 'predicate', 'object')),
}
# The table of each list. The other tables of its projection add no row and remove no row.
LIST_TABLES = {'statements': ' FROM source_statement t', 'passages': ' FROM src_source_passage p', 'facts': ' FROM kb_fact'}
SOURCES = {'statement_source': 'statements', 'passage_source': 'passages'}
SEARCH_DESCRIPTIONS = {
    'statements': ('Return the source statements of the selected KB whose ID or text contains term or whose term '
                   'alias equals term, case ignored, each with its section, edition and document. Call it to read statement text by a literal substring. Call '
                   'statement_source for one statement by exact ID; recovery stands in a reply without a row, as in search_kbs; call search_kbs for a ranked search over aliases.'),
    'passages': ('Return the source passages of the selected KB whose ID, summary or locator contains term, each with '
                 'its section, edition, document and ingestion evidence. Call it to find a passage by a literal '
                 'substring. recovery stands in a reply without a row, as in search_kbs. Call passage_source for one passage by exact ID; call search_kbs for a ranked search.'),
}
CATALOG_TOOLS = {
    'list_kbs': ('Return each configured KB alias with its availability, layers, supported tools and error. Call it '
                 'first and pass one returned alias as kb or in sources. Use detail references for a bounded inventory; '
                 'changed_during_call names a file that changed while the call read it.',
                 'detail aliases limit offset snapshot reply_bytes', ''),
    'search_kbs': ('Return ranked matches from the selected local aliases, one state per source in sources before '
                   'matches, the linked records and the outcome. Call it for a question with no known record ID. '
                   'A reply holds 1000 matches by default; page_size sets another count, and 0 gives every match. page.total '
                   'counts matches in the reported coverage. Use the returned page.next_offset with page.snapshot. If '
                   'page.continuation is unavailable, inspect the gaps and restart the original query. Read index, reason and action of each '
                   'source state. words of a source state gives each word rule that ran with its count of records: all typed words, '
                   'all subject words, word beginnings, any subject word, beginning of any subject word, and the rules of the pages. '
                   'subject_words_omitted names the words to search one by one when records with only some of '
                   'them exist. common_words names the words that select no record alone, because very many records hold them, and '
                   'count_is_minimum then marks the count; common_documents 0 gives every match. A language also takes its regions (en finds en-US); language_unknown counts the matches '
                   'without a recorded language, which the language und selects. kinds ["rule"] gives every active text rule in the reading order for term; '
                   'rules in a source state counts the rules that another search leaves out. A page match (kind discovery) gives source_id, title, page_number, locator, excerpt and '
                   'the passage_id of a stored page passage. Mode auto also searches the other forms of the entity of '
                   'the term and names them in added_forms; mode phrase searches the typed text only. '
                   'With detail references, excerpt gives the text of a match around the words of term; excerpt_total counts the '
                   'characters of a longer text, excerpt_size sets another length, and excerpts counts the texts that the size limit left out. '
                   'absent_words stands before matches and names each word of term that no searched source holds, with the similar '
                   'stored word in suggestion, its count and its call. '
                   'word_coverage says that no match of the page holds each subject word of term. '
                   'A word that no configured source holds gets the nearest stored word: corrected in the source state names it, '
                   'match_explanation.corrected marks its matches, and mode phrase searches the typed text only. '
                   'related_rules gives the stored rules, requirements, recommendations and definitions that relate to the found records '
                   'and stand outside the matches, each with its source and the reason of the relation. With detail references they stand '
                   'short, and complete_call gives their complete rows. '
                   'replaced_by_editions names the recorded later editions of the source of a record; it is no end date of the record. '
                   'recovery stands in a reply without a match, when each match holds a corrected word, and when each match is only a link between two concepts. causes names '
                   'what each source lacks. records holds what the other written forms, the linked concepts, the text without the '
                   'filters and the passages of the entity give, each with its step, its basis and its limit. A record of recovery is '
                   'no match, and an empty search states nothing about the content of a publication. '
                   'Call search_autocomplete for term suggestions; call the source tools for one exact ID.',
                   'sources term access public_query dbpedia_resource page_size offset snapshot mode kind kinds language subject media_types annotation_filters source_id edition_id source_kind discovery_status text_status detail link_offset time_limit reply_bytes excerpt_size vector_limit vector_models role_text common_documents related_limit related_offset recovery_limit recovery_offset', ''),
    'search_autocomplete': ('Return indexed token-prefix suggestions with document counts from the selected local '
                            'sources. Call it to complete a partial term. Call search_kbs with the selected term. '
                            'Continue with page.next_offset and page.snapshot.',
                            'sources term limit offset snapshot', 'term'),
    **{name: (description, 'kb '+keys+(' source_revision' if name in {'get','source','evaluate','discover','select'} else ''), 'kb '+required)
       for name, (description, keys, required) in SCHEMAS.items()},
    **{name: (description, 'kb ' + keys, 'kb ' + required) for name, (description, keys, required) in {**CASE_TOOLS, **rule_search.TOOLS}.items()},
    **{name: (SEARCH_DESCRIPTIONS.get(name, ''), 'kb term limit offset related_limit related_offset recovery_limit recovery_offset', 'kb') for name in SEARCH},
    'facts': ('Return the stored facts of the selected KB whose ID, subject, predicate, object, subject form or '
              'object form contains term, with public annotations, attestations, the stored derivation and its conflicts. Call it to read facts by a literal substring. '
              'recovery stands in a reply without a row, as in search_kbs. '
              'Call meanings for the definitions of a written form; call passage_source for the passage of a fact.',
              'kb term limit offset related_limit related_offset recovery_limit recovery_offset time_limit', 'kb'),
    'meanings': ('Return the ontology meanings of one exact written form with definitions, domains, forms and '
                 'citations. Supply as_of (YYYY-MM-DD) to filter by validity. recovery stands in a reply without a meaning, as in search_kbs. '
                 'Call it to define a term. Call facts for '
                 'the facts about the entity of a meaning.', 'kb term language as_of limit offset recovery_limit recovery_offset time_limit', 'kb term'),
    'fact_record': ('Read one fact by exact ID and optional catalog source revision. derivation gives the rule, run '
                    'date, premises and limits of the one stored proof. origin and the validity dates describe the '
                    'stored assertion. conflicts lists the violations that use a fact of the proof.',
                    'kb id source_revision', 'kb id'),
    'private_record_exact': ('Read one project-authorized private record by exact ID and revision.',
                             'kb id revision source_revision', 'kb id revision'),
    'private_records': ('Return the project-authorized private records that contain term, with their stored resource '
                        'links. Call it on a private alias of list_kbs. Call get for a linked common resource.',
                        'kb term limit offset', 'kb'),
    'media_record': ('Return one reference-only media record with its provenance and text segments. Call it with a '
                     'media ID from search_kbs. Call statement_source or passage_source for a linked source.',
                     'kb id source_revision', 'kb id'),
    'discovery_record': ('Return the source discovery metadata and bounded page or row evidence of one source ID. '
                         'Call it with a source_id from a search_kbs discovery match. Call search_kbs with kinds '
                         '["discovery"] to find a source ID. evidence_truncated or metadata_truncated marks a short form: '
                         'pass evidence_offset 0, then next_evidence_offset or next_metadata_offset, and join the parts '
                         'to get the stored JSON text.',
                         'kb source_id edition_id page limit offset text_offset evidence_offset evidence_limit record_limit record_id source_revision', 'kb source_id'),
    'statement_source': ('Return one source statement with its section, edition, document and citation by exact ID. '
                         'Call it to cite a statement ID. Call statements for a substring search.', 'kb id source_revision', 'kb id'),
    'passage_source': ('Return one source passage with its section, edition, document, digest and ingestion evidence '
                       'by exact ID. Call it to cite a passage ID. Call passages for a substring search.', 'kb id source_revision', 'kb id'),
    'impact': ('List the records that depend on one record of the selected KB through stored links, level by level, '
               'to the last level. kind is statement, passage, fact, resource or media. relations selects '
               'the link names; the default set is depends_on, uses, verifies, applies_to and the evidence links. '
               'Only explicit relations include statement predicates and media. Replay request for the same scope. '
               'depth limits the levels. Continue with page.next_offset and page.snapshot until has_more is false; '
               'total counts all dependents. Call it after a change of a record. Call '
               'search_kbs to find the record ID first.',
               'kb kind id rev relations depth limit offset snapshot detail reply_bytes as_of direction frontier after nodes work '
               'examined milliseconds database_work path_work path_targets', 'kb kind id'),
}
# The impact tool takes a list of link names and an integer depth.
FIELD_TYPES.setdefault('relations', ('array', list))
FIELD_TYPES.setdefault('depth', ('integer', int))
FIELD_TYPES['frontier'] = ('boolean', bool)
for field in ('nodes', 'work', 'examined', 'milliseconds', 'database_work', 'path_work'):
    FIELD_TYPES[field] = ('integer', int)
FIELD_TYPES['path_targets'] = ('array', list)
ARRAY_SHAPES['path_targets'] = {'items': {'type': 'string'}}
FIELD_TYPES.setdefault('answers', ('array', list))
FIELD_TYPES.setdefault('show', ('array', list))
ARRAY_SHAPES.update(rule_search.SHAPES)
FIELD_TYPES.setdefault('aliases', ('array', list))
FIELD_TYPES.setdefault('revision', ('integer', int))
FIELD_TYPES.setdefault('link_offset', ('integer', int))
FIELD_TYPES.setdefault('text_offset', ('integer', int))
FIELD_TYPES.setdefault('evidence_offset', ('integer', int))
FIELD_TYPES.setdefault('evidence_limit', ('integer', int))
FIELD_TYPES.setdefault('record_limit', ('integer', int))
FIELD_TYPES.setdefault('vector_limit', ('integer', int))
FIELD_TYPES.setdefault('vector_models', ('array', list))
ARRAY_SHAPES['vector_models'] = {'items': {'type': 'string'}}
FIELD_TYPES.setdefault('role_text', ('integer', int))
FIELD_TYPES.setdefault('common_documents', ('integer', int))
FIELD_TYPES.setdefault('related_limit', ('integer', int))
FIELD_TYPES.setdefault('related_offset', ('integer', int))
FIELD_TYPES.setdefault('recovery_limit', ('integer', int))
FIELD_TYPES.setdefault('recovery_offset', ('integer', int))
ARGUMENTS.update({
    'detail': 'Output detail: full or references. Default full preserves the existing response. '
              'Example: "references".',
    'aliases': 'Exact aliases for compact inventory. Omit to inventory the configured selection. '
               'Example: ["engineering"].',
    'source_revision': 'Token of the file state of the source (device, inode, size and times), returned with a compact '
                       'reference. It is no digest of the content; record_sha256 of a reply is the digest of the record, and '
                       'record_state names a superseding statement, a later edition or an applicability date. '
                       'Example: "c606f9db31175aedbe82e3e6e443a11c69f937e5d15e5a840129de545a2a9596".',
    'record_id': 'Discovery record ID from a search_kbs discovery match, exact match. '
                 'Example: "disc:000077ee7021dc3bb3a6a8f31f9a044e385f9999fecc0fb292d8441c757e58e9".',
    'revision': 'Revision number of a private record. Example: 1.',
    'kb': 'KB alias from list_kbs. Example: "engineering".',
    'sources': 'KB aliases to search; an empty or missing list selects every alias. Example: ["engineering"].',
    'access': 'Provider access: local, external or live. Example: "local".',
    'public_query': 'Public search words for an external provider; requires access external or live. '
                    'Example: "ball bearing".',
    'dbpedia_resource': 'Public DBpedia resource name; requires access live and dbpedia in sources. '
                        'Example: "Ball_bearing".',
    'page_size': 'Count of matches per page, with no upper limit; 0 gives every match. Default 1000, or 100 with detail '
                 'references. Example: 10.',
    'time_limit': 'Seconds for the search of the sources; 0 means no limit. Default 30, with 6 for each of several sources, and no limit '
                  'for a source list without page_size and detail references. A state with the reason '
                  '"search deadline reached" can have more matches than the reply counts. Example: 120.',
    'vector_limit': 'Count of the nearest records that the vectors of one source give, from 1 with no upper limit. '
                    'Default 500000. The state semantic of the source gives count and total. Example: 2000000.',
    'vector_models': 'Further vector models beside the model of the knowledge base; the search joins their orders. ["all"] takes each '
                     'further model of the source, and a name takes this model. Without it the model of the knowledge base answers '
                     'alone. Example: ["all"].',
    'related_limit': f'Count of the general rules in related_rules, with no upper limit; 0 gives each one. Default {rule_search.RELATED}, '
                     f'or {rule_search.RELATED_REFERENCES} short rows for search_kbs with detail references, where a count gives complete rows. '
                     'Example: 200.',
    'related_offset': 'Offset in the general rules of the same page; take it from related_rules.page.next_offset. Example: 50.',
    'recovery_limit': 'Count of the records, and of the documents of each cause, in recovery, with no upper limit; 0 gives each one. '
                      'Default 1000; search_kbs with detail references gives the count of the documents until a call names this argument. '
                      'Example: 200.',
    'recovery_offset': 'Offset in the records and the documents of recovery; take it from recovery.page.next_offset or from '
                       'next_offset of a cause. Example: 1000.',
    'role_text': 'Count of characters up to which the search reads the text of a page record for its role, a contents page or an '
                 'index page; 0 reads each text. Default 1000000. page_role_missing in a record names a longer text. '
                 'Example: 30000000.',
    'common_documents': 'Count of records above which a word of a question selects no record alone, when also more than ten times '
                        'as many records hold it as the rarest word; 0 gives every match. Default 100000. Example: 0.',
    'reply_bytes': 'Size limit of a compact reply in bytes; 0 means no limit. A larger page ends earlier and '
                   'page.next_offset leads on. Example: 500000.',
    'excerpt_size': f'Count of characters of the text excerpt of each match with detail references; 0 gives the complete text. '
                    f'Default {excerpts.EXCERPT}. Example: 1000.',
    'mode': 'Search mode: auto, exact, phrase, prefix, substring, wildcard, typo, hybrid or semantic. Leave it out for a question. Example: "auto".',
    'kinds': 'Record kinds: statement, passage, fact, resource, private, media or discovery; or rule alone. '
             'Example: ["passage"].',
    'language': 'BCP 47 language tag; it also takes the regions of the language, and "und" takes the records without a '
                'recorded language. Example: "en".',
    'media_types': 'Media types: image, audio, video, document, drawing, transcript or other. Example: ["drawing"].',
    'annotation_filters': 'Filters on public fact annotations. '
                          'Example: {"quantity_name": "width", "unit": "mm", "minimum": 25}.',
    'source_id': 'Discovery source ID. Example: "doc:OC-S024".',
    'edition_id': 'Edition ID of the discovery source. Example: "ed-77c03d3f587b97b31348706e".',
    'source_kind': 'Discovery source kind: pdf, image, structured, text or metadata. Example: "pdf".',
    'discovery_status': 'Discovery status: ready, partial, failed or excluded. Example: "ready".',
    'text_status': 'Text status of a discovery record. Example: "native_text_verified".',
    'page': 'Physical page number of the source. Example: 12.',
    'relations': 'Link names to follow. Example: ["uses", "depends_on"].',
    'depth': 'Maximum count of link levels, from 1. Example: 2.',
})
LIST_ARGUMENTS = {
    'limit': 'Count of rows per page. Without it, or with 0, the reply holds every row. page.total counts all. Example: 200.',
    'offset': 'Row offset of the page; take it from page.next_offset. Example: 200.',
}
LIST_TIME = {'time_limit': 'Seconds for the rows of the list; 0 means no limit. Default 30. At the limit the reply gives the rows read so far, '
                           'incomplete with the reason, and page.next_call. Example: 120.'}
TOOL_ARGUMENTS.update({
    'find_rules': rule_search.ARGUMENTS,
    'search_kbs': {
        'term': 'Search text; without a text the filters alone select the records. Example: "reuse".',
        'kind': 'One record kind: statement, passage, fact, resource, private, media, discovery or rule. Example: "passage".',
        'offset': 'Match offset of the page, from 0 with no upper limit; take it from page.next_offset, with '
                  'page.snapshot in snapshot. Example: 10.',
        'link_offset': 'Link offset for the linked records of the same page; take it from link_page.next_offset. '
                       'Example: 200.',
        'snapshot': 'Search snapshot token from page.snapshot of the earlier page; a 64-character hexadecimal text. '
                    'Example: the page.snapshot value of the first page.',
        'subject': 'Subject name, at most 256 characters. Example: "Software engineering".',
        'sources': 'KB aliases to search. With detail full, an empty or missing list selects every alias. Detail references '
                   'searches the named aliases only, each one time: a call without a name searches nothing, and its reply gives '
                   'every alias and the next call. Example: ["engineering"].',
    },
    'search_autocomplete': {
        'term': 'Partial term of at least 2 characters. Example: "bea".',
        'limit': 'Count of suggestions per page; 0 gives every one. Default 100. Example: 10.',
        'offset': 'Suggestion offset of the page; take it from page.next_offset. Example: 10.',
        'snapshot': 'Token from page.snapshot of the earlier page. A changed source refuses it. '
                    'Example: the page.snapshot value of the first page.',
    },
    'statements': {'term': 'Literal substring of the statement ID or text, or exact term alias of the statement, '
                           'case and accents ignored. Example: "modularity".', **LIST_ARGUMENTS},
    'passages': {'term': 'Literal substring of the passage ID, summary or locator, case and accents ignored. '
                         'Example: "OC-S024".', **LIST_ARGUMENTS},
    'facts': {'term': 'Literal substring of the fact ID, subject, predicate, object, subject form or object form, '
                      'case and accents ignored. A complete fact ID gives this fact first. Example: "bearing".', **LIST_ARGUMENTS,
              'limit': f'Count of facts per page; 0 gives every one. Default {CASE_LIMIT}. page.total counts all, and page.next_call gives '
                       'the next page. Example: 20.', **LIST_TIME},
    'meanings': {'term': 'Exact written form, case and accents ignored, or a complete meaning ID. Example: "ontology".', **LIST_ARGUMENTS, **LIST_TIME,
                 'limit': 'Count of meanings per page; 0 gives every one. Default 1000. page.total counts all. Example: 20.'},
    'private_records': {'term': 'Literal substring of the record ID or content, case and accents ignored. '
                                'Example: "pump".', **LIST_ARGUMENTS},
    'media_record': {'id': 'Media reference ID. Example: the id value of a search_kbs match with kind media.'},
    'statement_source': {'id': 'Statement ID. Example: "ESA-AD-DETAIL-MODULARITY-IMPACT".'},
    'passage_source': {'id': 'Passage ID. Example: "psg:OC-S024:layout-239-249".'},
    'discovery_record': {'limit': 'Count of characters of each text and of each short evidence text; 0 gives the complete '
                                  'text. Default 1000, and 10000 for the text of a page or of one record. content_length '
                                  'counts the complete text. Example: 5000.',
                         'offset': 'Record offset; take it from next_offset. Example: 100.',
                         'text_offset': 'Character offset in the text of each record; take it from next_text_offset. '
                                        'Example: 1000.',
                         'evidence_offset': 'Character offset in the stored JSON text of the evidence and of the source '
                                            'metadata; take it from next_evidence_offset or next_metadata_offset. '
                                            'Example: 0.',
                         'evidence_limit': 'Count of characters of one evidence or metadata part. Default 160000; 0 '
                                           'gives all. Example: 500000.',
                         'record_limit': 'Count of records per page. Default 1000; 0 gives all. Example: 20.'},
    'impact': {
        'direction': IMPACT_DIRECTION['description'],
        **{key: spec['description'] for key, spec in IMPACT_FRONTIER_FIELDS.items()},
        'kind': 'Record kind: statement, passage, fact, resource or media. Example: "resource".',
        'id': 'Record ID. Example: "R-SEH-CHANGE-IMPACT".',
        'rev': 'Resource revision. Example: 1.',
        'as_of': 'Date in the form YYYY-MM-DD: a dependent that ended before it gets valid_until_passed. Without a date the '
                 'reply gives the start and end dates in dated. Example: "2026-12-20".',
        'limit': 'Count of dependents per page; 0 gives every one. Default 80, or 100 with detail references. Example: 80.',
        'snapshot': 'Continuation from page.snapshot. Example: "92ce...".',
        'offset': 'Dependent offset of the page; take it from page.next_offset. Example: 80.',
    },
})


# File path -> stamp, layers and tools of the last file that passed capabilities in this process.
# ('passed', file path) -> stamp of the last file version that passed check_file.
CHECKED_FILES = {}
FILE_CHECK_VERSION = 1      # a change of check_file gets a new number
SEAL_CHECK_VERSION = 1      # a change of verify_common, distribution_digest or their tables gets a new number


def _table_names(db):
    return frozenset(row['name'] for row in db.execute('PRAGMA main.table_list') if row['type'] == 'table')


MEANING_COLUMNS = {      # the columns that meanings() reads
    'kb_meaning': set('meaning_id entity_id domain_id definitions definition definition_kind authority valid_from valid_until passage_id '
                      'reference_title reference_uri reference_edition reference_locator'.split()),
    'kb_meaning_form': {'meaning_id', 'form_id', 'form_type'},
    'kb_lexical_form': {'form_id', 'written_form', 'language'},
    'kb_domain': {'domain_id', 'label'},
}


def table_names(db):
    # SQLite reads every view for this list, so each record of a page would pay for it again.
    return file_value(db, 'table_names', _table_names)


def has_subject_forms(db):
    tables = table_names(db)
    return all(table in tables and required <= {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
               for table, required in SUBJECT_FORM_COLUMNS.items())


def public_fact_annotations(value):
    """Return the fixed common annotation projection; unknown keys stay private."""
    return public_annotations(value)


def check_file(db, *, foreign_keys=True):
    """Read the whole file: the foreign keys and the SQLite integrity."""
    db.execute('PRAGMA mmap_size=4294967296')      # the check reads each page once: a mapped file saves the copies
    if foreign_keys and db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('broken source or KB reference')
    if db.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok':
        raise ValueError('SQLite integrity check failed')


def capabilities(db, *, file_checked=False, sealed=False):
    """Return the layers and the tools of a database. file_checked: this file already passed check_file. sealed: this
    file already passed verify_common."""
    tables = table_names(db)
    if not set(BASE_TABLES) <= tables:
        raise ValueError('unsupported schema: missing common statement tables')
    public_only(db)
    ops = ['statements', 'statement_source']
    layers = ['statements']
    if {'src_source_passage', 'kb_fact', 'kb_entity'} & tables:
        if not {'src_source_passage', 'kb_fact', 'kb_entity'} <= tables:
            raise ValueError('incomplete ontology schema')
        layers.append('ontology')
        ops.extend(('facts', 'passages', 'passage_source'))
        if case_tables(tables):
            ops.extend(CASE_TOOLS)
            if db.execute("SELECT 1 FROM kb_inference_rule WHERE kind='case' LIMIT 1").fetchone():
                ops.extend(rule_search.TOOLS)
        if has_subject_forms(db) and 'kb_domain' in tables:
            try:
                # Earlier schemas can support facts while lacking definition or citation fields.
                meanings(db, {'term': 'probe'}, probe=True)
            except sqlite3.OperationalError:
                pass
            else:
                ops.append('meanings')
    if {'resource_revision', 'snapshot_member', 'resource_snapshot'} & tables:
        if 'resource_revision' not in tables:
            raise ValueError('incomplete resource schema')
        verify_common(db, sealed=sealed)
        db.execute('SELECT resource_id, revision FROM resource_fts LIMIT 0')
        db.execute('SELECT statement_id, locator FROM citation_path LIMIT 0')
        ops.extend(SCHEMAS)
        layers.append('resources')
    for name in ops:
        if name in SEARCH:
            db.execute(SEARCH[name][0] + ' LIMIT 0')
    if 'media_reference' in tables or 'media_segment' in tables:
        if not {'media_reference','media_segment'} <= tables:
            raise ValueError('incomplete media reference schema')
        db.execute('SELECT media_reference_id FROM media_reference LIMIT 0')
        db.execute('SELECT segment_id FROM media_segment LIMIT 0')
        ops.append('media_record')
        layers.append('media')
    if {'discovery_source', 'discovery_record'} <= tables:
        db.execute('SELECT source_id,edition_id,source_sha256 FROM discovery_source LIMIT 0')
        db.execute('SELECT discovery_id,source_id,edition_id,locator,page_number FROM discovery_record LIMIT 0')
        ops.append('discovery_record')
        layers.append('discovery')
    if not file_checked:
        check_file(db, foreign_keys='resources' not in layers)
    return layers, ops


def passage_with_evidence(db, row):
    from ingestion import passage_evidence

    evidence = passage_evidence(db, row['passage_id'])
    if evidence:
        row['ingestion_outputs'] = evidence
    digests = {item['raw_sha256'] for item in evidence if item.get('raw_sha256')}
    if not digests and row.get('edition_id') and db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='acquisition_receipt'").fetchone():
        digests.update(item[0] for item in db.execute(
            'SELECT sha256 FROM acquisition_receipt WHERE edition_id=?', (row['edition_id'],)))
    row['source_digest'] = next(iter(digests)) if len(digests) == 1 else None
    return row


# A list of facts gives at most this count of different written forms for an entity object, each with one source.
FACT_OBJECT_FORMS = 5


def short_object_forms(entity):
    """Keep one record for each written form and language, at most FACT_OBJECT_FORMS for each form type.

    forms_total counts the stored records, and more names the calls that return all of them.
    """
    result = dict(entity_id=entity['entity_id'])
    total = kept = 0
    for name in ('canonical_forms', 'aliases'):
        first = {}
        for form in entity[name]:
            first.setdefault((form['written_form'].casefold(), form['language']), form)
        result[name] = list(first.values())[:FACT_OBJECT_FORMS]
        total += len(entity[name])
        kept += len(result[name])
    if kept < total:
        result.update(forms_total=total, more='fact_record with the fact ID returns every form with its source')
    return result


def fact_object_forms(db, entity_ids):
    """Return source-linked forms for entity objects on fact records."""
    if not {'kb_meaning','kb_meaning_form','kb_lexical_form'} <= table_names(db):
        return {}
    evidence_tables={'src_source_passage','document_section','document_edition','source_document'}
    evidence_available=evidence_tables <= table_names(db)
    from discovery import entity_meanings, stored_meanings

    result={}
    known=stored_meanings(db,entity_meanings,set(entity_ids))
    ids=[meaning for entity in sorted(set(entity_ids)) for meaning in known.get(entity,())]
    # One entity can cover two parts of the list, so the rows of an entity stay in the order of the meaning IDs.
    for offset in range(0,len(ids),500):
        chunk=ids[offset:offset+500]
        placeholders=','.join('?' for _ in chunk)
        citation=("LEFT JOIN src_source_passage p ON p.passage_id=mf.passage_id "
                  "LEFT JOIN document_section s USING(section_id) LEFT JOIN document_edition e USING(edition_id) "
                  "LEFT JOIN source_document d USING(document_id)" if evidence_available else "")
        evidence=("p.passage_id,p.locator,s.locator AS section_locator,e.edition_id,e.revision,e.url,"
                  "d.document_id,d.issuer,d.title" if evidence_available else
                  "NULL AS passage_id,NULL AS locator,NULL AS section_locator,NULL AS edition_id,NULL AS revision,"
                  "NULL AS url,NULL AS document_id,NULL AS issuer,NULL AS title")
        meaning_evidence=("(SELECT json_object('source_type','passage','passage_id',p.passage_id,'locator',p.locator,"
                          "'section_locator',s.locator,'edition_id',e.edition_id,'revision',e.revision,'url',e.url,"
                          "'document_id',d.document_id,'issuer',d.issuer,'title',d.title) FROM src_source_passage p "
                          "LEFT JOIN document_section s USING(section_id) LEFT JOIN document_edition e USING(edition_id) "
                          "LEFT JOIN source_document d USING(document_id) WHERE p.passage_id=m.passage_id)"
                          if evidence_available else "NULL")
        query=f"""SELECT m.entity_id,m.meaning_id,{meaning_evidence} AS meaning_evidence,m.authority,m.reference_title,m.reference_uri,
                         m.reference_edition,m.reference_locator,mf.form_type,lf.written_form,lf.language,
                         {evidence}
                  FROM kb_meaning m CROSS JOIN kb_meaning_form mf USING(meaning_id)
                  CROSS JOIN kb_lexical_form lf USING(form_id) {citation}
                  WHERE m.meaning_id IN ({placeholders})
                  ORDER BY m.entity_id,m.meaning_id,lf.language,lf.written_form,mf.form_type"""
        for row in db.execute(query,chunk):
            entity_id=row['entity_id']
            forms=result.setdefault(entity_id,[])
            form=dict(meaning_id=row['meaning_id'],written_form=row['written_form'],
                      language=row['language'],form_type=row['form_type'],evidence=None)
            passage_id=row['passage_id']
            if passage_id:
                evidence={'source_type':'passage','passage_id':passage_id}
                evidence.update({key:row[key] for key in ('locator','section_locator','edition_id','revision','url',
                                                          'document_id','issuer','title') if row[key] is not None})
                form['evidence']=evidence
            elif row['reference_uri']:
                form['evidence']={'source_type':'reference','authority':row['authority'],
                    'title':row['reference_title'],'url':row['reference_uri'],
                    'edition':row['reference_edition'],'locator':row['reference_locator']}
            if not passage_id and row['meaning_evidence']:
                # The form names no passage. The passage of its meaning can hold another written form.
                form['meaning_evidence']={key:value for key,value in json.loads(row['meaning_evidence']).items()
                                          if value is not None}
            forms.append(form)
    return {entity_id:{'entity_id':entity_id,
            'canonical_forms':[form for form in forms if form['form_type']=='canonical'],
            'aliases':[form for form in forms if form['form_type']!='canonical']}
            for entity_id,forms in result.items() if forms}


def statements_with_meanings(db, rows):
    if not {'kb_meaning', 'kb_entity', 'src_source_passage'} <= table_names(db):
        return rows
    texts=sorted({row['statement_text'] for row in rows if row['statement_kind'] == 'definition'})
    if not texts:
        return rows
    # No index holds the definition of a meaning, so one read of the table serves every statement of the page.
    known={}
    for meaning in db.execute("""
            SELECT m.meaning_id,e.entity_id,e.iri,e.kind,m.domain_id,m.authority,
                   m.passage_id,m.definition,m.definitions,m.examples,m.valid_from,m.valid_until,p.statement_id
            FROM kb_meaning m CROSS JOIN kb_entity e USING(entity_id)
            CROSS JOIN src_source_passage p ON p.passage_id=m.passage_id
            WHERE m.definition IN (SELECT value FROM json_each(?)) ORDER BY m.meaning_id
        """,(json.dumps(texts),)):
        meaning=dict(meaning)
        known.setdefault((meaning.pop('statement_id'),meaning['definition']),[]).append(meaning)
    for row in rows:
        meanings=row['statement_kind'] == 'definition' and known.get((row['statement_id'],row['statement_text']))
        if meanings:
            row['ontology_meanings']=[]
            for meaning in meanings:
                item=dict(meaning)
                item['forms']=[dict(form) for form in db.execute("""
                  SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf
                  JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=? ORDER BY f.language,f.written_form,mf.form_type
                """,(item['meaning_id'],))]
                row['ontology_meanings'].append(item)
    return rows


def list_page(args, rows, count, default=None):
    """The place of the rows in the complete list, and the offset of the rest. count() gives the number of all rows."""
    offset, limit = args.get('offset', 0), settings.count_limit(args.get('limit'), default)
    total = len(rows) if not offset and (limit is None or len(rows) < limit) else count()
    shown = max(0, total - offset) if limit is None else max(0, min(limit, total - offset))
    more = offset + shown < total
    return dict(offset=offset, limit=limit or 0, total=total, has_more=more, next_offset=offset + shown if more else None)


def list_range(args, default=None):
    """The SQL values of LIMIT and OFFSET. -1 reads every row."""
    limit, offset = settings.count_limit(args.get('limit'), default), args.get('offset', 0)
    if limit is not None and limit >= 2**63 or type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError('expected a limit below 2**63 and a nonnegative offset below 2**63')
    return -1 if limit is None else limit, offset


# The time of a list of facts or meanings without time_limit, in seconds, and the rows that get their details in one step.
LIST_SECONDS, LIST_STEP = 30, 10


class ListTime:
    """The time limit of one list. ended is True when the limit left out rows, and fetched counts the rows of a complete read."""

    def __init__(self, seconds=None):
        seconds = LIST_SECONDS if seconds is None else seconds
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not 0 <= seconds < float('inf'):
            raise ValueError('time_limit must be a number of seconds from 0; 0 means no limit')
        self.seconds, self.end = seconds, time.monotonic() + seconds if seconds else None
        self.ended, self.fetched = False, None
        self.by_key = False     # the rows come from a key, so the list starts again at the same offset

    def over(self):
        return self.end is not None and time.monotonic() >= self.end

    def fetch(self, db, sql, params):
        """The rows that the query gives before the end of the time."""
        rows = []
        db.set_progress_handler(lambda: int(self.over()), 1000)
        try:
            for row in db.execute(sql, params):
                rows.append(row)
            self.fetched = len(rows)
        except sqlite3.OperationalError as error:
            if 'interrupted' not in str(error):
                raise
            self.ended = True
        finally:
            db.set_progress_handler(None, 0)
        return rows

    def detailed(self, rows, step):
        """step(part) for the rows, part by part, up to the end of the time. The first part always runs."""
        done = []
        for start in range(0, len(rows), LIST_STEP):
            if done and self.over():
                self.ended = True
                break
            done += step(rows[start:start + LIST_STEP])
        return done

    def page(self, tool, args, rows, count):
        """The keys page and incomplete of the reply. The page of a complete list equals the one of list_page."""
        offset, limit = args.get('offset', 0), settings.count_limit(args.get('limit'), CASE_LIMIT)
        if not self.ended:
            page = list_page(args, rows, lambda: self.counted(count), CASE_LIMIT)
            if not self.ended:
                return dict(page=following_call(tool, args, page))
        first = not offset and self.fetched is not None and (limit is None or self.fetched < limit)
        page = dict(offset=offset, limit=limit or 0, total=self.fetched if first else None, has_more=True,
                    next_offset=offset + (0 if self.by_key else len(rows)))
        reason = (f'time limit of {self.seconds:g} s reached: this reply gives {len(rows)} rows, and '
                  + (f'the list has {page["total"]}. ' if first else 'the count of all rows is unknown. ')
                  + ('next_call gives the rows after them.' if rows and not self.by_key else
                     ('These rows hold term as their key, and other rows can exist. ' if rows else 'Rows can exist. ')
                     + 'next_call reads the list without a time limit, and search_kbs reads the word index of the source.'))
        page = following_call(tool, args, page, **({} if rows and not self.by_key else {'time_limit': 0}))
        return dict(page=page, incomplete=reason)

    def counted(self, count):
        """The count of all rows, or 0 with ended when the time ended the count."""
        db, sql, params = count()
        return list_total(db, sql, params, lambda *query: self.fetch(db, *query)) or 0


def following_call(tool, args, page, **more):
    """The page with the call for the rows after it."""
    if not page['has_more']:
        return page
    return dict(page, next_call=dict(tool=tool, arguments={**{name: value for name, value in args.items() if not name.startswith('_')},
                                                          'offset': page['next_offset'], **more}))


def meanings(db, args, *, probe=False, count=False, clock=None):
    """One result per meaning, including historical records unless the caller supplies a date. A meaning ID also selects its meaning.

    count=True gives their number. clock (ListTime) limits the time; count=True then gives the arguments of ListTime.fetch."""
    term = args['term'].strip()
    if not term:
        raise ValueError('meanings requires a nonempty written form')
    limit, offset = list_range(args, CASE_LIMIT)
    register_normalized(db)
    exact = db.execute('SELECT 1 FROM kb_meaning WHERE meaning_id=?', (term,)).fetchone() if not probe else None
    filters = ['(normalized(f.written_form) = ? OR m.meaning_id = ?)' if exact else 'normalized(f.written_form) = ?']
    params = [_normalize(term), term] if exact else [_normalize(term)]
    if 'language' in args:
        if not re.fullmatch(LANGUAGE_TAG, args['language']):
            raise ValueError('language must be a BCP 47 language tag')
        condition, values = language_condition('f.language', args['language'])
        filters.append(condition)
        params.extend(values)
    if 'as_of' in args:
        from passages import current_filter
        condition, dates = current_filter(db, args['as_of'])
        if condition:
            filters.append(condition)
            params.extend(dates)
    # The word index gives the meanings whose written form can be equal, so the comparison of the texts reads these meanings
    # only. Without the index, or for a text without a word, it reads every written form.
    held = form_meanings(db, term) if not probe else None
    tables = """kb_lexical_form f JOIN kb_meaning_form mf USING(form_id)
        JOIN kb_meaning m USING(meaning_id)"""
    if held is not None:
        tables = """kb_meaning m CROSS JOIN kb_meaning_form mf USING(meaning_id)
        CROSS JOIN kb_lexical_form f USING(form_id)"""
        filters.append('m.meaning_id IN (SELECT value FROM json_each(?))')
        params.append(json.dumps(sorted(held | ({term} if exact else set()))))
    query = """
        SELECT DISTINCT m.meaning_id, m.entity_id, m.domain_id, d.label AS domain,
               COALESCE(json_extract(m.definitions,'$[0]."@value"'), m.definition) AS definition,
               m.definitions, m.definition_kind, m.authority, m.valid_from, m.valid_until,
               m.passage_id, NULL AS edition_id, m.reference_title AS source_title, m.reference_uri AS source_uri,
               m.reference_edition AS source_edition, m.reference_locator AS source_locator
        FROM """ + tables + """ JOIN kb_domain d USING(domain_id)
        WHERE """ + ' AND '.join(filters) + ' ORDER BY m.meaning_id LIMIT ? OFFSET ?'
    # In a join, SQLite computes the complete view before it looks for the passages of the meanings.
    citation = 'SELECT edition_id,title,url,revision,passage_locator FROM passage_citation WHERE passage_id=?'
    forms = """SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf
               JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=?
               ORDER BY f.language,f.written_form,mf.form_type"""
    if count:
        counting = db, 'SELECT count(*) FROM (' + query + ')', (*params, -1, 0)
        return counting if clock else list_total(*counting)
    if probe:
        db.execute(query, (*params, 0, 0))
        db.execute(forms + ' LIMIT 0', ('',))
        db.execute(citation + ' LIMIT 0', ('',))
        return

    def detailed(rows):
        result = []
        for row in rows:
            row = dict(row)
            cited = db.execute(citation, (row['passage_id'],)).fetchone() if row['passage_id'] else None
            if cited:
                row['edition_id'] = cited['edition_id']
                for name, column in (('source_title', 'title'), ('source_uri', 'url'), ('source_edition', 'revision'), ('source_locator', 'passage_locator')):
                    row[name] = row[name] if cited[column] is None else cited[column]
            result.append(dict(row, definitions=json.loads(row['definitions']),
                               forms=[dict(form) for form in db.execute(forms, (row['meaning_id'],))]))
        return result
    if clock is None:
        return detailed(db.execute(query, (*params, limit, offset)))
    rows = clock.fetch(db, query, (*params, limit, offset))
    if clock.ended and not rows and not offset:
        # The comparison of every written form took the time. The keys give the equal form or the meaning with this ID at once.
        clock.by_key = True
        rows = db.execute(query.replace(filters[0], 'm.meaning_id = ?' if exact else 'f.written_form = ?', 1),
                          (term, *params[1 + bool(exact):], limit, 0)).fetchall()
    return clock.detailed(rows, detailed)


def records(db, name, args, *, alias=None, exact_id=None, annotation_extensions=None, count=False, clock=None):
    """The records of a list tool, or one record of a source tool. count=True gives the number of records of the list.

    clock (ListTime) limits the time of the list facts; count=True then gives the arguments of ListTime.fetch."""
    search = SOURCES.get(name, name)
    sql, key, fields = SEARCH[search]
    fact_annotations_available = False
    if search == 'facts':
        fact_columns = {row['name'] for row in db.execute('PRAGMA table_info(kb_fact)')}
        fact_annotations_available = 'annotations' in fact_columns
        if fact_annotations_available:
            sql = FACTS_WITH_ANNOTATIONS
    if name in SOURCES:
        row = db.execute(sql + ' WHERE ' + key + '=?', (args['id'],)).fetchone()
        earlier = row is None and search == 'passages' and 'source_passage' in table_names(db)
        if earlier:
            # The rules of an earlier builder cite this table. Both tables have the same columns.
            row = db.execute(sql.replace('src_source_passage', 'source_passage') + ' WHERE ' + key + '=?', (args['id'],)).fetchone()
        if row is None:
            raise ValueError('unknown source ID')
        result = dict(row, stored_in='source_passage') if earlier else dict(row)
        if search == 'passages':
            return rule_search.name_replaced(db, [passage_with_evidence(db, result)])[0]
        return rule_search.name_replaced(db, statements_with_meanings(db, [result]))[0]
    limits = list_range(args, CASE_LIMIT if clock else None)
    term, plain = args.get('term', ''), sql
    params, filters, first, first_params = [], [], '', []
    if exact_id is not None:
        filters.append(key + '=?')
        params.append(exact_id)
    if term:
        register_normalized(db)
        matches = [f'instr(normalized({field}),?)>0' for field in fields]
        if search == 'facts' and has_subject_forms(db):
            matches.append(FACT_SUBJECT_FORM)
            matches.append(FACT_OBJECT_FORM)
            first, first_params = NAMED_ENTITIES, [named_entities(db, _normalize(term), clock)]
        if search == 'statements' and 'term_alias' in table_names(db):
            matches.append('EXISTS (SELECT 1 FROM term_alias a WHERE a.statement_id=t.statement_id '
                           'AND normalized(a.label)=?)')
        filters.append('(' + ' OR '.join(matches) + ')')
        params.extend([_normalize(term)] * sum(match.count('?') for match in matches))
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    def detailed_facts(result):
        """The facts with their public annotations, object forms, attestations, proof and conflicts."""
        from scoped_union import add_scoped_union_evidence

        object_entities={}
        for fact in result:
            if fact_annotations_available:
                annotations = public_annotations(fact.pop('annotations', None), annotation_extensions)
                if annotations is not None:
                    fact['annotations'] = annotations
            if fact.get('object_kind')=='entity':
                object_entities.setdefault(fact['object'],None)
            # A server can lack the rule of the file that forbids an absent value.
            if (any((fact[key] or '').startswith(OCCURRENCE_PREFIX) for key in ('subject', 'predicate'))
                    or fact['object_kind']=='entity' and (fact['object'] or '').startswith(OCCURRENCE_PREFIX)):
                fact['record_role'] = 'source-evidence-occurrence'
        object_forms=fact_object_forms(db,object_entities)
        if exact_id is None:
            object_forms={entity:short_object_forms(forms) for entity,forms in object_forms.items()}
        for fact in result:
            forms=object_forms.get(fact.get('object'))
            if forms:
                fact['object_entity']=forms
        return rule_search.name_replaced(db, add_scoped_union_evidence(db, add_attestations(db, result, alias), alias))

    if count:
        counting = db, first + 'SELECT count(*)' + LIST_TABLES[search] + where, (*first_params, *params)
        return counting if clock else list_total(*counting)
    read = (lambda *query: clock.fetch(db, *query)) if clock else None
    page = lambda where, values, limit, offset: [] if clock and clock.ended or not limit else list_rows(
        db, sql, LIST_TABLES[search], (key,), where, values, limit, offset, first=first, first_values=first_params, read=read)
    named = clock and term and db.execute('SELECT 1 FROM kb_fact WHERE fact_id=?', (term,)).fetchone()
    if named:       # the fact with this ID comes first, and then each fact with a text that holds the ID
        limit, offset = limits
        rows = [] if offset or not limit else clock.fetch(db, sql + f' WHERE {key}=?', (term,))
        rows += page(f'{where} AND {key}<>?', [*params, term], limit if limit < 0 else limit - len(rows), max(0, offset - 1))
        clock.fetched = None if clock.ended else len(rows)
        clock.by_key = clock.ended and len(rows) == 1 and not offset
    else:
        rows = page(where, params, *limits)
    if named and clock.ended and not rows and not limits[1]:
        clock.by_key, rows = True, db.execute(plain + f' WHERE {key}=?', (term,)).fetchall()
    result = [dict(row) for row in rows]
    if search == 'passages':
        return rule_search.name_replaced(db, [passage_with_evidence(db, row) for row in result])
    if search == 'statements':
        return rule_search.name_replaced(db, statements_with_meanings(db, result))
    if name == 'facts':
        return clock.detailed(result, detailed_facts) if clock else detailed_facts(result)
    return result


def related_to(db, alias, name, rows, args):
    """The key related_rules of a list of statements, passages or facts. A list without a term and an empty list have none."""
    if not args.get('term') or not rows:
        return {}
    kind, key = {'statements': ('statement', 'statement_id'), 'passages': ('passage', 'passage_id'), 'facts': ('fact', 'fact_id')}[name]
    found = [(kind, row[key], row) for row in rows]
    try:
        part = rule_search.related_rules(db, found, args['term'], [(kind, ident) for kind, ident, _ in found], limit=rule_search.related_first(args))
    except (sqlite3.Error, ValueError) as error:
        part = str(error)
    return {'related_rules': rule_search.related_reply([(alias, part)], args)}


def catalog_file(config):
    """The name of a catalogue file for a refusal: the path in the package, or the file name without a host path."""
    return ('the package file ' + config.relative_to(PACKAGE).as_posix() if config.is_relative_to(PACKAGE) else 'the catalogue file ' + config.name)


def catalog_entries(config):
    """The JSON value of a catalogue file. A refusal names the file and the setting that selects it."""
    own = config == CANONICAL_FILE
    try:
        return read_json(config, catalog_file(config))
    except OSError as error:
        if own:
            raise
        raise ValueError(f"{catalog_file(config)} {'is absent' if isinstance(error, FileNotFoundError) else 'gives no content'}. The option "
                         '--config of the server, the key catalog of .engineering-skills/data.json or the key MCP_CATALOG of '
                         '.env.local names it') from None
    except ValueError as error:
        raise (DamagedFile if own else ValueError)(str(error)) from None


def read_config(config):
    try:
        return config_paths(catalog_entries(config))
    except ValueError as error:
        name = catalog_file(config)
        raise type(error)(str(error) if str(error).startswith(name) else f'{name}: {error}') from None


def config_paths(entries):
    if not isinstance(entries, dict) or not entries:
        raise ValueError('MCP config requires an object of KB aliases and files')
    if len({name.casefold() for name in entries}) != len(entries):
        raise ValueError('duplicate KB aliases differ only in case')
    paths = {}
    for alias, value in entries.items():
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias):
            raise ValueError('invalid KB alias: '+alias)
        filename = value.get('path') if isinstance(value, dict) else value
        if isinstance(value, dict):
            if value.keys() - {'path', 'annotation_extensions'}:
                raise ValueError('invalid catalog entry fields for '+alias)
            _validate_annotation_extensions(value.get('annotation_extensions', {}), alias)
        if not isinstance(filename, str) or not filename or '\x00' in filename:
            raise ValueError('invalid file for '+alias)
        paths[alias] = filename
    return paths


def _validate_annotation_extensions(extensions, alias):
    if not isinstance(extensions, dict):
        raise ValueError('annotation_extensions for '+alias+' must be an object')
    for key, spec in extensions.items():
        if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,79}', key)
                or key in PUBLIC_COMMON_ANNOTATION_KEYS or key in PUBLIC_LEGACY_ANNOTATION_KEYS
                or key.startswith('mapping_')):
            raise ValueError('invalid alias extension key for '+alias)
        if (not isinstance(spec, dict) or spec.keys() != {'type', 'visible'}
                or not isinstance(spec['type'], str)
                or spec['type'] not in {'string', 'number', 'boolean', 'string_list'}
                or type(spec['visible']) is not bool):
            raise ValueError('alias annotation extension requires type and explicit visibility: '+key)


def read_annotation_extensions(config):
    if not config:
        return {}
    entries = catalog_entries(config)
    return {alias: value.get('annotation_extensions', {}) for alias, value in entries.items()
            if isinstance(value, dict)}


SUBSET = ('{file} is a subset of the complete knowledge base, which this checkout does not have. An empty result does '
          'not show that the complete knowledge base has no record.')
SAMPLE = ('{file} is a sample file: it holds a part of the records of a complete knowledge base. An empty result does not show '
          'that the complete knowledge base has no record.')


def mini_file(path):
    """The subset database that Git holds beside a complete database: mini-ontology.sqlite3 for ontology.sqlite3."""
    return path.with_name('mini-' + path.name)


def installed_file(path):
    """The complete database at path, or its subset when nothing exists at path. A damaged complete file stays selected."""
    return mini_file(path) if not os.path.lexists(path) and mini_file(path).is_file() else path


def catalog_metadata(config, data_root=None, *, project=None, compact=False, storage=None):
    """The aliases, files and discovered files of a project. storage gets the route of each alias (collection_store.Storage)."""
    storage = Storage(project) if storage is None else storage
    canonical = read_config(CANONICAL_FILE)
    extra = read_config(config) if config else {}
    extensions = read_annotation_extensions(config)
    if (set(canonical) | {'engineering-resources'}) & {alias.casefold() for alias in extra}:
        raise ValueError('project catalog cannot redefine a canonical or retired KB alias')
    complete = [data_root / rel for rel in canonical.values()] if data_root else []
    paths = {name: installed_file(data_root / rel) if data_root else None for name, rel in canonical.items()}
    unused = {mini_file(path) for path in complete if installed_file(path) == path}
    extra = {name: rel for name, rel in extra.items() if not project_graph_path(config.parent / rel)}
    paths.update({name: config.parent / rel for name, rel in extra.items()})
    discoveries = {}
    settings_record = {}
    if project is not None:
        settings_record = read_project_data(project_binding(project))
        for path,group,error in discovery(project,settings_record,inspect_headers=not compact):
            if path in unused:      # the complete database of this subset is the source of the alias
                continue
            alias = source_name(project,path)
            prior = discoveries.get(alias)
            if prior and prior[0] != path:
                raise ValueError('ambiguous discovered source identity')
            discoveries[alias] = path,group,error
        paths.update({alias: row[0] for alias,row in discoveries.items()})
    if storage:
        storage.plan([*canonical, *extra], paths, discoveries,
                     {name: data_root / rel for name, rel in canonical.items()} if data_root else {})
        for alias, route in list(storage.routes.items()):
            places = (paths.get(alias), route.file, route.offline_copy)
            if any(path is not None and project_graph_path(path) for path in places):
                storage.routes.pop(alias)
                paths.pop(alias, None)
                discoveries.pop(alias, None)
    return canonical, paths, extensions, discoveries, settings_record


def passed_check_file(path):
    """The file of the user cache that keeps the stamp of the last passed check_file of one database file."""
    return stored_path(path, '.json')


def passed_seal_file(path):
    """The file beside passed_check_file for verify_common. Earlier servers compare the content of passed_check_file for
    equality, so the seal has its own file."""
    return stored_path(path, '.seal.json')


def _stored_check(file):
    try:
        return json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def read_passed_check(path):
    return _stored_check(passed_check_file(path))


def passed_check(stamp, version=FILE_CHECK_VERSION):
    # JSON keeps the tuples of a stamp as lists.
    return dict(version=version, stamp=json.loads(json.dumps(stamp)))


def check_holds(stored, stamp, version=FILE_CHECK_VERSION, *, inode_time=False):
    """True when a stored passed check belongs to the present file (file_cache.same_file).

    With inode_time=True the check proves the present content: only the device number can differ. Without it, the change time
    can differ too. A new right or a new name moves it, and so does a write whose program sets the modification time back.
    A server then answers and lets FILE_CHECKS run check_file beside the answers (checked_capabilities). The seal check and a command
    that states a passed check use inode_time=True."""
    return isinstance(stored, dict) and stored.get('version') == version and same_file(stored.get('stamp'), stamp, inode_time=inode_time)


def seal_passes(db):
    """True for a file with reviewed resources whose content passes verify_common."""
    if 'resource_revision' not in table_names(db):
        return False
    try:
        verify_common(db)
    except (ValueError, sqlite3.Error):
        return False        # the call of the server gives the reason
    return True


def store_file_check(path):
    """Run check_file and keep the passed check for each later server process. Return True when the file stayed unchanged.

    The call also keeps a passed seal check and the general rules of the file (rule_search.store_general_rules).

    kb/search_index.py build calls this function. A server only reads the result: an answer writes no file.
    """
    path = Path(path).resolve()
    stamp = catalog_file_stamp(path)
    with closing(open_collection(path, 'check')) as db:
        check_file(db)
        sealed = seal_passes(db)
        rule_search.store_general_rules(db)
    if catalog_file_stamp(path) != stamp:
        return False
    if sealed:
        store(passed_seal_file(path), json.dumps(passed_check(stamp, SEAL_CHECK_VERSION)).encode())
    store(passed_check_file(path), json.dumps(passed_check(stamp)).encode())
    return True


class FileCheckRunning(ValueError):
    """The first check of a file still runs, so the file gives no answer to this call."""


class FileChecks:
    """Run check_file for changed files on one thread beside the answers of the server.

    A file that passed once and changed later is a file of a running load. Its schema gets a check in the call, and the
    full read runs here. A failed read refuses the next call, and a file with a failed check waits for its new check.
    The first check of a file also runs here for a search with a time limit, and the search waits for a part of its time.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.running = {}      # file path -> thread
        self.failed = {}       # file path -> reason of the last failed check
        self.started = {}      # file path -> start time of the last check
        self.schemas = {}      # file path -> stamp, layers and tools of a file whose first check runs
        self.refused = set()   # the file paths whose check failed: a stored check of an earlier content serves them no more
        self.earlier = {}      # file path -> stamp of a file that passed its first check and changed during the check

    def start(self, path, foreign_keys):
        with self.lock:
            thread = self.running.get(str(path))
            if thread is not None and thread.is_alive():
                return thread
            thread = threading.Thread(target=self.run, args=(path, foreign_keys), daemon=True,
                                      name='knowledge-base-file-check')
            self.running[str(path)] = thread
            self.started[str(path)] = time.monotonic()
            thread.start()
            return thread

    def run(self, path, foreign_keys):
        stamp = catalog_file_stamp(path)
        reason = None
        try:
            with closing(open_collection(path, 'check')) as db:
                check_file(db, foreign_keys=foreign_keys)
        except sqlite3.OperationalError:
            return      # a locked or replaced file: the next call starts a new check
        except (ValueError, OSError, sqlite3.Error) as error:
            reason = str(error)
        with self.lock:
            if reason is not None:
                self.failed[str(path)] = reason
                self.earlier.pop(str(path), None)       # the present content failed, so an earlier check proves nothing
            elif catalog_file_stamp(path) == stamp:
                CHECKED_FILES['passed', str(path)] = stamp
            else:
                self.earlier[str(path)] = stamp

    def runs(self, path):
        thread = self.running.get(str(path))
        return thread is not None and thread.is_alive()

    def wait(self, paths, until=None):
        """Wait for the running checks of paths, at most to the time until."""
        for path in paths:
            thread = self.running.get(str(path))
            if thread is not None:
                thread.join(None if until is None else max(0, until - time.monotonic()))


FILE_CHECKS = FileChecks()


def file_identity(stamp):
    """Device and inode of the database file of a stamp, or None for an absent file."""
    return list(stamp[0][:2]) if stamp and stamp[0] else None


def passed_before(stored, stamp):
    """True when a stored passed check names an earlier content of the same file. The device number is no part of the comparison."""
    try:
        return stored['version'] == FILE_CHECK_VERSION and stored['stamp'][0][1] == stamp[0][1]
    except (TypeError, LookupError):
        return False


def checked_capabilities(db, path, *, wait=True, beside=False):
    """Return capabilities(db), and keep the result of one file until its stamp changes.

    check_file reads the whole file: on a file of 1 GB it takes 5 seconds from the memory cache and up to one minute
    from the disk. The call runs check_file for a file without an earlier passed check. For a changed file with an
    earlier passed check of the same inode, FILE_CHECKS runs it beside the answers. The schema checks run in the call.
    With wait false, FILE_CHECKS runs the first check too, and the call raises FileCheckRunning until the check passed.

    A stored passed check has three states. Each field except the device number is equal: no check runs. Inode, size and
    modification time are equal and the change time differs: a call with beside true answers, and FILE_CHECKS runs the check
    beside the answers. Another content of the same inode: a call with wait false answers beside the check. After a failed
    check, a stored check of the last two states serves the file no more.
    beside is for a process that serves later calls: the next call gets the refusal. A one-time command ends with its reply,
    so it runs the check in the call.
    """
    name = str(path)
    if wait and FILE_CHECKS.runs(path) and name not in CHECKED_FILES:
        FILE_CHECKS.wait([path])        # the first check of a search with a time limit serves this call too
    stamp = catalog_file_stamp(path)
    known = CHECKED_FILES.get(name)
    failed = FILE_CHECKS.failed.pop(name, None)
    if failed is not None:
        CHECKED_FILES.pop(name, None)
        CHECKED_FILES.pop(('passed', name), None)
        FILE_CHECKS.refused.add(name)
        raise ValueError(failed)
    if known is not None and known[0] == stamp:
        if CHECKED_FILES.get(('passed', name)) != stamp:
            FILE_CHECKS.start(path, 'resources' not in known[1])
        return list(known[1]), list(known[2])
    stored = read_passed_check(path)
    if check_holds(stored, stamp, inode_time=True):
        CHECKED_FILES['passed', name] = stamp
    before = known[0] if known is not None else FILE_CHECKS.earlier.get(name)
    earlier = before is not None and file_identity(before) == file_identity(stamp) is not None or (
        name not in FILE_CHECKS.refused and (beside and check_holds(stored, stamp) or not wait and passed_before(stored, stamp)))
    # A changed file has another stamp, so its reviewed content gets the complete check in this call.
    sealed = dict(sealed=True) if check_holds(_stored_check(passed_seal_file(path)), stamp, SEAL_CHECK_VERSION, inode_time=True) else {}
    passed = earlier or CHECKED_FILES.get(('passed', name)) == stamp
    schema = FILE_CHECKS.schemas.pop(name, None)
    if schema is None or schema[0] != stamp:
        schema = stamp, *capabilities(db, file_checked=passed or not wait, **sealed)
    elif not passed and wait:
        check_file(db, foreign_keys='resources' not in schema[1])
    _, layers, ops = schema
    if not passed and not wait:
        FILE_CHECKS.schemas[name] = schema
        FILE_CHECKS.start(path, 'resources' not in layers)
        size = path.stat().st_size
        raise FileCheckRunning(f'the first check of this file reads the whole file ({size / 1e9:.1f} GB) and still runs after '
                               f'{time.monotonic() - FILE_CHECKS.started[name]:.0f} seconds; the file gives no answer before the check passes')
    if catalog_file_stamp(path) == stamp:
        CHECKED_FILES[name] = stamp, tuple(layers), tuple(ops)
        if not earlier:
            CHECKED_FILES['passed', name] = stamp
    if CHECKED_FILES.get(('passed', name)) != stamp:
        FILE_CHECKS.start(path, 'resources' not in layers)
    return layers, ops


def open_catalog(config, stack, data_root=None, *, project=None, access=None, selected=None, metadata=None, storage=None, opened=None,
                 wait=True, beside=False, parts=True):
    """Open each selected alias. Return {alias: description} and {alias: SQLite connection}.

    storage is the Storage object that catalog_metadata planned. With selected None, an alias with a server route stays for
    the call that needs it. opened holds the descriptions of the files that another call of this function already opened.
    A server collection stands in the description as _server, and its connection is the ServerReader of kb/postgres_store.py.
    With wait false, a file whose first check runs has the key _checking with the path in its description, and no connection.
    beside: see checked_capabilities. parts: also open the server collection of each alias with the route parallel (kb/parallel_read.py)."""
    if metadata is None:
        storage = Storage(project) if storage is None else storage
        metadata = catalog_metadata(config, data_root, project=project, compact=selected is not None, storage=storage)
    canonical, paths, extensions, discoveries, _ = metadata
    catalog = {}
    connections = {}
    samples = [mini_file(data_root / rel) for rel in canonical.values()] if data_root else []
    identities = {row['_identity']: alias for alias, row in (opened or {}).items() if '_identity' in row}
    for alias, path in paths.items():
        if selected is not None and alias not in selected:
            continue
        if path is not None and project_graph_path(path):
            continue
        info = catalog[alias] = {'kb': alias}
        if alias in extensions:
            info['_annotation_extensions'] = extensions[alias]
        copy = None
        try:
            if storage:
                remote = not storage.routes[alias].local
                info['_remote'] = remote
                if remote and selected is None:
                    continue
                copy = info['_copy'] = storage.resolve(alias, path)
                if copy.server is not None:
                    stack.callback(copy.server.close)
                    info.update(layers=list(copy.server.layers), tools=copy.server.tools, _server=copy.server, _opened=True)
                    connections[alias] = copy.server.copy(path)
                    continue
                if copy.fault is not None:
                    raise copy.fault
                path = copy.path
            if path is not None and project_graph_path(path):
                catalog.pop(alias, None)
                continue
            if alias in discoveries:
                _,group,error = discoveries[alias]
                info.update(group=group,locations=[locator(project,path)])
                if error:
                    raise ValueError(error)
            if path is None:
                raise ValueError('project has no designated canonical data root')
            offline = copy is not None and copy.name == 'offline_copy'
            if alias in canonical and not offline and not (data_root / '.git').exists():
                raise ValueError('designated data root lacks a Git checkout marker')
            if not path.is_file():
                raise ValueError('missing file or not a regular file')
            if path.absolute() != path.resolve():
                raise ValueError('use a direct file path without symbolic links or ..')
            file_stat = path.stat()
            identity = (file_stat.st_dev, file_stat.st_ino)
            existing = identities.get(identity)
            if existing is not None:
                if alias in discoveries and existing in catalog:
                    catalog[existing].setdefault('locations',[])
                    ref = locator(project,path)
                    if ref not in catalog[existing]['locations']:
                        catalog[existing]['locations'].append(ref)
                    del catalog[alias]
                    continue
                raise ValueError('file is already designated by another alias')
            with ExitStack() as opening:
                db = opening.enter_context(closing(open_collection(path)))
                if offline and not copy.unchanged():
                    storage.attempt.replaced = True
                    raise ValueError('a refresh replaced the offline copy during the opening: repeat the call')
                if selected is not None:
                    info['_opened'] = True
                if {'private_record','private_reference'} == {n for n in table_names(db) if not n.startswith('sqlite_')}:
                    if access is None or not authorized_private(project,path):
                        info['_availability'] = 'denied'
                        raise ValueError('private database requires current project authorization')
                    layers,ops = ['private'],['private_records']
                    access[alias] = (project,path,identity)
                else:
                    layers, ops = checked_capabilities(db, path, wait=wait, beside=beside)
                if alias in canonical:
                    expected = {'resources'} if alias == 'engineering-resources' else {'ontology'}
                    if alias == 'engineering' and 'engineering-resources' not in canonical:
                        expected.add('resources')
                    if not expected.issubset(layers):
                        raise ValueError('expected ' + ' and '.join(sorted(expected)) + ' schema, found ' + ', '.join(layers))
                db.commit()
                stack.enter_context(opening.pop_all())
            connections[alias] = db
            identities[identity] = alias
            info.update(layers=layers, tools=ops, _identity=identity)
            if alias in canonical and not offline and path == mini_file(data_root / canonical[alias]):
                info['subset'] = SUBSET.format(file=path.relative_to(data_root).as_posix())
            elif is_sample(path, samples):
                name = path.relative_to(project).as_posix() if project is not None and path.is_relative_to(project) else path.name
                info['subset'] = SAMPLE.format(file=name)
        except OSError as exc:
            info.update(error='cannot access designated KB file', tools=[])
            if copy is not None:
                copy.refuse(info['error'], refusal_cause(exc))
        except FileCheckRunning as exc:
            info.update(error=str(exc), tools=[], _checking=path)
        except (ValueError, sqlite3.Error) as exc:
            info.update(error=str(exc), tools=[])
            if copy is not None and copy.fault is None:
                if copy.name == 'offline_copy':     # the server gives no answer, and the file does not pass
                    info['error'] = f'{copy.reason.partition(". The offline")[0]}. Offline copy: {exc}'
                copy.refuse(info['error'], refusal_cause(exc, info.get('_availability') == 'denied'))
    if storage and parts and any(storage.routes[alias].route == 'parallel' for alias in catalog):
        import parallel_read
        parallel_read.server_parts(storage, catalog, selected, stack)
    return catalog, connections



def open_until(until, stack, data_root, *, selected, metadata, opened=None, **given):
    """open_catalog for a call that waits for the first check of its files, at most to the time until (None: to the end)."""
    entries, readers = open_catalog(None, stack, data_root, selected=selected, metadata=metadata, opened=opened, wait=until is None, **given)
    running = {alias: row['_checking'] for alias, row in entries.items() if '_checking' in row}
    if running:
        FILE_CHECKS.wait(running.values(), until)
        entries = {alias: row for alias, row in entries.items() if alias not in running}
        again, more = open_catalog(None, stack, data_root, selected=set(running), metadata=metadata, opened={**(opened or {}), **entries},
                                   wait=False, **given)
        entries.update(again)
        readers.update(more)
    return {alias: entries[alias] for alias in metadata[1] if alias in entries}, readers


def catalog_file_stamp(path):
    """Fingerprint a configured location without opening a reader or following its final symlink."""
    if path is None:
        return None
    stamps = []
    for location in (path, Path(str(path) + '-wal')):
        try:
            row = location.lstat()
        except OSError:
            stamps.append(None)
        else:
            stamps.append((row.st_dev, row.st_ino, row.st_mode, row.st_size, row.st_mtime_ns, row.st_ctime_ns))
    return stamps

def compact_inventory_selection(args, names, stamp):
    from catalog_search import INVENTORY_DEFAULT, _token

    limit, offset = settings.count_limit(args.get('limit'), INVENTORY_DEFAULT), args.get('offset', 0)
    if type(offset) is not int or not 0 <= offset:
        raise ValueError('compact inventory offset must be a nonnegative integer')
    aliases = args.get('aliases', [])
    if (type(aliases) is not list or any(not isinstance(alias, str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias) for alias in aliases)):
        raise ValueError('inventory aliases must be exact catalog alias names')
    selected = sorted(set(aliases) if aliases else names)
    snapshot = _token(['inventory-references', selected, limit, stamp])
    if (offset or 'snapshot' in args) and args.get('snapshot') != snapshot:
        raise ValueError('inventory snapshot mismatch, restart at offset 0 without snapshot')
    if offset > len(selected):
        raise ValueError('inventory offset exceeds the authorized selection')
    end = len(selected) if limit is None else offset + limit
    return selected[offset:end], len(selected), dict(
        offset=offset, limit=limit or 0, snapshot=snapshot, has_more=end < len(selected),
        next_offset=None,
    )


def unavailable_action(reason):
    """The next step for the cause that a configured source gives."""
    text = reason.casefold()
    for causes, action in ((('locked', 'busy'), 'repeat the call after the writer of the file ends'),
                           (('malformed', 'not a database', 'integrity', 'encrypted'), 'restore the file from its source: its content is damaged'),
                           (('schema', 'no such table', 'no such column'), 'load the file again with the present builder: its tables differ'),
                           (('missing file', 'cannot access', 'unable to open', 'data root'), 'restore the configured local file')):
        if any(cause in text for cause in causes):
            return action
    return 'correct the cause that reason names'


def published_copy(info, databases):
    """The keys on the copy for the reply about one alias: copy for a project with a storage setting, and subset for a sample file."""
    copy, named = (info or {}).get('_copy'), {'subset': info['subset']} if 'subset' in (info or {}) else {}
    if copy is None:
        return named
    if '_server_part' in info:
        named['server_copy'] = info['_server_part']['_copy'].public(getattr(info['_server_part'].get('_db'), 'token', None))
    db = databases.get(info['kb'])
    if db is None:
        return {'copy': copy.public(), **named}
    from catalog_search import catalog_revision
    try:
        return {'copy': copy.public(catalog_revision(db, info)[0]), **named}
    except ValueError:
        return {'copy': copy.public(), **named}     # another file replaced the open one


def storage_report(config, data_root, project, *, kb=None, check=False, profile=None):
    """The storage settings of a project and the copy of each alias. Without check the call opens no connection.

    check opens each selected collection as a call of the server does, and servers gives the state of the database of each profile
    (kb/server_admin.py). profile: only the database of this profile, also without a route."""
    storage = Storage(project, report=True)
    storage.test_now = check
    if profile is not None:
        from server_admin import server_report
        return dict(settings=str(storage_file(project)) if storage.text is not None else None, collections=[], servers=[server_report(profile, storage.profiles)])
    configured, official = launch_paths(config, data_root)
    metadata = catalog_metadata(configured, official, project=project, compact=True, storage=storage)
    paths = metadata[1]
    if check and storage.needs_list(None if kb is None else [kb], paths):
        storage.list_all(paths)
    if kb is not None and kb not in paths:
        raise ValueError('unknown KB alias: ' + kb + ''.join('; ' + text for text in storage.unlisted))
    rows = []
    with ExitStack() as stack:
        chosen = [alias for alias in paths if kb in (None, alias)]
        copies = {}
        if check:
            opened, connections = open_catalog(None, stack, official, project=project, access={}, selected=set(chosen),
                                               metadata=metadata, storage=storage)
            copies = {alias: published_copy(opened[alias], connections)['copy'] for alias in opened}
        for alias in chosen:
            route = storage.routes[alias]
            if alias in copies:
                public, passed_over = copies[alias], opened[alias]['_copy'].passed_over
            elif not check:
                copy = storage.resolve(alias, paths[alias], connect=False)
                if route.local and (paths[alias] is None or not paths[alias].is_file()):
                    copy.refuse('missing file or not a regular file' if paths[alias] else 'project has no designated canonical data root', 'absent')
                public, passed_over = copy.public(), copy.passed_over
            else:
                continue        # the file of another alias
            rows.append(dict(kb=alias, collection=route.collection, route=route.route, profile=route.profile, source=route.source,
                             copy=public, passed_over=passed_over, **({'state': storage.report_state(alias)} if route.profile else {})))
    text = storage.settings.get('all_from')
    named = sorted({row['profile'] for row in rows if row['profile']}) if check else []
    if named:
        from server_admin import server_report
    return dict(settings=str(storage_file(project)) if storage.text is not None else None, collections=rows,
                **({'servers': [server_report(name, storage.profiles) for name in named]} if named else {}), **({'all_from': text, 'listed': check} if text else {}))


def accept_server(config, data_root, project, kb, *, save=False):
    """Take the present server of an alias as the known one (kb/resources.py storage accept)."""
    storage = Storage(project, report=True)
    paths = catalog_metadata(*launch_paths(config, data_root), project=project, compact=True, storage=storage)[1]
    if storage.needs_list([kb], paths):
        storage.list_all(paths)
    if kb not in storage.routes:
        raise ValueError('unknown KB alias: ' + kb)
    return storage.accept(kb, save=save)


def compact_inventory_result(catalog, databases, aliases, total, page, wire_limit=None, changing=(), changed=(), later=()):
    """The compact list of the aliases. changing names the files that changed in each probe, changed the files that changed
    during this call, and later the files of an earlier page that changed after it."""
    from catalog_search import TOOLS, catalog_revision, compact_page, impact_kinds

    rows, changing = [], set(changing)
    for alias in aliases:
        info, revision = catalog.get(alias), None
        if alias in databases:
            try:
                revision, _ = catalog_revision(databases[alias], info)
            except ValueError:
                changing.add(alias)     # another file replaced the open one
        if alias in changing:
            rows.append(dict(kb=alias, availability='changed', kinds=[], tools=[], revision=None,
                             reason='the file changed during each of two probes, so this row gives no revision and no record kinds',
                             action='repeat the call for this alias after the writer of the file ends', **published_copy(info, {})))
        elif alias in databases:
            tools = list(info.get('tools', []))
            if 'facts' in tools:
                tools.append('fact_record')
            if 'private_records' in tools:
                tools.append('private_record_exact')
            kinds = [TOOLS[tool] for tool in tools if tool in TOOLS]
            kinds.extend(kind for tool, kind in (('media_record', 'media'), ('discovery_record', 'discovery'))
                         if tool in tools)
            rows.append(dict(kb=alias, availability='available', kinds=sorted(set(kinds)), tools=tools,
                             revision=revision, impact_kinds=impact_kinds(info), **published_copy(info, databases)))
        else:
            status = 'absent' if info is None else info.get('_availability', 'unavailable')
            reason = 'unknown KB alias' if info is None else info.get('error', 'the source is unavailable')
            action = {'absent': 'check the exact alias', 'denied': 'obtain current project authorization',
                      'unavailable': unavailable_action(reason)}[status]
            rows.append(dict(kb=alias, availability=status, kinds=[], tools=[], revision=None, reason=reason, action=action,
                             **published_copy(info, databases)))
    base = dict(detail='references', outcome='complete', page=page, coverage=dict(
        requested=total, probed=len(aliases), available=sum(row['availability']=='available' for row in rows),
        opened=sum(bool(catalog.get(alias, {}).get('_opened', alias in databases)) for alias in aliases),
    ))
    changed = sorted({*changed, *changing})
    base.update(**({'changed_during_call': changed} if changed else {}), **({'changed_after_an_earlier_page': sorted(later)} if later else {}))
    return compact_page(base, rows, 'aliases', wire_limit=wire_limit, diagnostic_tool='list_kbs')


def launch_paths(config, data_root):
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if binding:
        if config is not None or data_root is not None:
            raise ValueError('bound launcher uses project data.json for catalog configuration')
        owner_file = Path(binding).parent / 'data.json'
        spec = read_project_data(owner_file)
        project = owner_file.parent.parent
        return (project / spec['catalog'] if 'catalog' in spec else None,
                project / spec['data_root'] if 'data_root' in spec else None)
    setting = settings.value('MCP_CATALOG', '')
    return config or (settings.path('MCP_CATALOG', setting) if setting else None), data_root or settings.ROOT


PRIVATE_TABLE = ' FROM private_record'
PRIVATE_WHERE = ' WHERE (instr(normalized(record_id),?)>0 OR instr(normalized(content),?)>0) '
PRIVATE_TERM = PRIVATE_TABLE + PRIVATE_WHERE


def private_records(db, args):
    """The private records that hold the term, with their stored references."""
    term = _normalize(args.get('term', ''))
    register_normalized(db)
    rows = list_rows(db, 'SELECT record_id,revision,access_scope,kind,content' + PRIVATE_TABLE, PRIVATE_TABLE, ('record_id', 'revision'),
                     PRIVATE_WHERE, (term, term), *list_range(args))
    results = []
    for row in rows:
        result = dict(row)
        result['references'] = [dict(ref) for ref in db.execute(
            'SELECT resource_id,resource_revision,snapshot FROM private_reference '
            'WHERE record_id=? AND revision=? ORDER BY resource_id,resource_revision',
            (row['record_id'],row['revision']))]
        results.append(result)
    return results


def private_candidates(db, term, limit):
    """Return bounded private-record identities without hydrating stored references."""
    term = _normalize(term)
    register_normalized(db)
    rows = db.execute('SELECT record_id,revision,kind' + PRIVATE_TERM + 'ORDER BY record_id,revision LIMIT ?', (term, term, limit))
    return [dict(row) for row in rows]


def exact_record(tool, args, result):
    """The kind, the ID and the revision of the record that an exact read returns, or None for another call."""
    if tool == 'get' and isinstance(result, dict) and type(result.get('rev')) is int:
        return 'resource', args['id'], result['rev']
    if tool == 'discovery_record':
        return ('discovery', args['record_id'], None) if 'record_id' in args else None
    kinds = dict(statement_source='statement', passage_source='passage', fact_record='fact', media_record='media',
                 private_record_exact='private')
    return (kinds[tool], args['id'], args.get('revision')) if tool in kinds else None


def catalog_dispatch(catalog, resource_query, access=None, providers=None, observe=None, *, cursor_store=None):
    parts = {info['_server_part']['kb']: info['_server_part'] for info in catalog.values() if '_server_part' in info}
    if parts:       # an alias with the route parallel has two stores
        import parallel_read
        catalog = {**catalog, **parts}
    def read_records(db, name, args, *, alias=None, **kwargs):
        allowed = catalog.get(alias, {}).get('_annotation_extensions', {})
        return records(db, name, args, alias=alias, annotation_extensions=allowed, **kwargs)

    def published(alias, info, databases):
        from catalog_search import impact_kinds
        public = {key:value for key,value in info.items() if not key.startswith('_')}
        public.update(published_copy(info, databases))
        if 'copy' in public:
            public['passed_over'] = info['_copy'].passed_over
        kinds = impact_kinds(info) if alias in databases else []
        if kinds:
            public['tools'] = list(dict.fromkeys([*info['tools'], 'impact']))
            public['impact_kinds'] = kinds
        return public

    def recovered(databases, alias, name, args, page):
        """The key recovery of a list tool that gives no row for a text."""
        from search_recovery import needed, page_of
        page_of(args)
        if not needed(args.get('term'), [], page['total']):
            return {}
        from catalog_search import LINK_SECONDS, TOOLS, recover_search
        kinds = [TOOLS[name]] if name in TOOLS else []
        return {'recovery': recover_search(databases, catalog, dict(args, kinds=kinds), dispatch, read_records,
                                           [dict(kb=alias, outcome='complete_no_match')], [], LINK_SECONDS, name)}

    def dispatch(databases, name, args):
        if name == 'list_kbs' and args.get('detail') == 'references':
            validate_arguments(name, args, CATALOG_TOOLS)
            stamp = [(alias, str(catalog[alias].get('_identity')), catalog[alias].get('error'),
                      catalog[alias].get('tools')) for alias in sorted(catalog)]
            aliases, total, page = compact_inventory_selection(args, catalog, stamp)
            from catalog_search import INVENTORY_WIRE_LIMIT, reply_bytes
            return compact_inventory_result(catalog, databases, aliases, total, page, reply_bytes(args, INVENTORY_WIRE_LIMIT))
        if name == 'list_kbs' and set(args) - {'detail'}:
            raise ValueError('inventory paging requires detail=references')
        if name == 'list_kbs' and args.get('detail', 'full') != 'full':
            raise ValueError('unsupported inventory detail')
        pin = args.get('source_revision')
        if pin is not None:
            from catalog_search import catalog_revision, record_digest, record_state
            alias = args['kb']
            if (not re.fullmatch(r'[0-9a-f]{64}', pin) or alias not in databases
                    or catalog_revision(databases[alias], catalog[alias])[0] != pin):
                raise ValueError('source revision changed, repeat the exact lookup under current access')
            result = execute(databases, name, {key: value for key, value in args.items() if key != 'source_revision'})
            if catalog_revision(databases[alias], catalog[alias])[0] != pin:
                raise ValueError('source revision changed during expansion, repeat the exact lookup')
            reply = dict(result, source_revision=pin)
            record = exact_record(name, args, result.get('result'))
            if record:
                reply['record_sha256'] = record_digest(databases[alias], *record)
                state = record_state(databases[alias], *record)
                if state:
                    reply['record_state'] = state
            return reply
        return execute(databases, name, args)

    def execute(databases, name, args):
        if name == 'list_kbs':
            return [published(key, info, databases) for key, info in catalog.items()] + [dict(kb=name, access='local', edition=item['edition'], tools=['search_kbs'])
                                             for name, item in (providers or {}).items()]
        if name == 'search_kbs':
            from catalog_search import search_kbs
            if args.get('detail') != 'references':
                authorize(args)
            return search_kbs(databases, catalog, args, dispatch, read_records, providers, observe)
        if name == 'search_autocomplete':
            from search_index import autocomplete
            limit,offset=settings.count_limit(args.get('limit'),100),args.get('offset',0)
            if offset<0:
                raise ValueError('offset must be nonnegative')
            names=args.get('sources') or [a for a in catalog if a in databases or catalog[a].get('_remote')]
            counts={};states=[]
            deadline=time.monotonic()+2
            from catalog_search import SNAPSHOT_MISMATCH, _token, catalog_revision
            versions=lambda: [(kb,*(catalog_revision(databases[kb],catalog.get(kb,{}),cache=True) if kb in databases
                                    else (None,None))) for kb in names]
            before=versions()
            for kb in names:
                if kb not in databases:
                    states.append(dict(kb=kb,outcome='unavailable',reason=catalog.get(kb,{}).get('error','unknown KB')))
                    continue
                try:
                    response=autocomplete(databases[kb],kb,args['term'],None,deadline)
                    for row in response['suggestions']:
                        counts[row['term'],args.get('_owners',{}).get(kb,kb)]=max(counts.get((row['term'],args.get('_owners',{}).get(kb,kb)),0),row['documents'])
                    states.append(dict(kb=kb,outcome='complete' if response['index']=='ready' else 'incomplete',
                                       index='postgresql' if '_server' in catalog.get(kb,{}) else response['index'],
                                       **({'reason':response['reason']} if 'reason' in response else {})))
                except (OSError,ValueError,sqlite3.Error) as exc:
                    states.append(dict(kb=kb,outcome='incomplete',reason=str(exc)))
            terms={}
            for (term,_),documents in counts.items():
                terms[term]=terms.get(term,0)+documents
            ordered=sorted(terms.items(),key=lambda row:(-row[1],row[0]))
            following=len(ordered) if limit is None else offset+limit
            # A limit of time gives another list in another call, so its pages have no snapshot.
            stable=all('reason' not in row or row['outcome']=='unavailable' for row in states)
            snapshot=(_token(['autocomplete',args['term'],names,before,states])
                      if stable and before==versions() and all(row[1] for row in before if row[0] in databases) else None)
            if 'snapshot' in args and (not snapshot or args['snapshot']!=snapshot):
                raise ValueError(SNAPSHOT_MISMATCH)
            for state in states:
                state.update(published_copy(catalog.get(state['kb']),databases))
            return dict(suggestions=[dict(term=term,documents=count) for term,count in ordered[offset:following]],
                        sources=states,page=dict(offset=offset,limit=limit or 0,total=len(ordered),snapshot=snapshot,
                                                 has_more=following<len(ordered),
                                                 next_offset=following if following<len(ordered) else None))
        alias = args['kb']
        if alias not in catalog:
            available = sorted(name for name, entry in catalog.items() if 'error' not in entry or '_unopened' in entry)
            raise ValueError('unknown KB alias: ' + str(alias) + '; available aliases: ' + (', '.join(available) or 'none'))
        info = catalog[alias]
        if 'error' in info:
            raise ValueError(alias + ': ' + info['error'])
        if '_server' in info:
            if name not in info['_server'].supported:
                raise ValueError(f'{alias} does not support {name}: the copy postgresql gives ' + ', '.join(info['_server'].supported) +
                                 '. The route sqlite and an offline copy give the other tools')
            try:
                if name in SEARCH and args.get('term'):
                    info['_server'].searchable()
                return served(name, answer(databases, name, args, alias, info), databases[alias], args)
            except StoreFault as fault:
                raise ValueError(f'{alias}: {fault}') from None
        return answer(databases, name, args, alias, info)

    def served(name, reply, db, args):
        """The reply of a server collection. Each list and each exact read also names the revision."""
        from catalog_search import record_digest
        if name in SEARCH or name in SOURCES or name == 'fact_record':
            reply.setdefault('revision', db.token)
        record = exact_record(name, args, reply.get('result'))
        return dict(reply, record_sha256=record_digest(db, *record)) if record else reply

    def answer(databases, name, args, alias, info):
        """The reply of a tool that reads one source."""
        if name == 'impact':
            if 'impact' not in published(alias, info, databases).get('tools', ()):
                raise ValueError(alias + ' does not support impact')
            from catalog_search import impact
            wrap = lambda value: {'kb': alias, 'result': value, **published_copy(info, databases)}
            return wrap(impact(databases, catalog, dispatch, read_records, args, observe, wrap=wrap, cursor_store=cursor_store))
        exact_fact = name == 'fact_record' and 'facts' in info['tools']
        if name not in info['tools'] and not exact_fact and not (
            name in {'private_candidates','private_record_exact'} and 'private_records' in info['tools']
        ):
            raise ValueError(alias + ' does not support ' + name)
        params = {key: value for key, value in args.items() if key != 'kb'}
        db = databases[alias]
        if exact_fact:
            found = read_records(db, 'facts', {}, alias=alias, exact_id=params['id'])
            if len(found) != 1:
                raise ValueError('exact fact identity unavailable or ambiguous')
            return {'kb': alias, 'result': found[0]}
        if name == 'meanings':
            clock = ListTime(params.pop('time_limit', None))
            result = meanings(db, params, clock=clock)
            page = clock.page(name, args, result, lambda: meanings(db, params, count=True, clock=clock))
            return {'kb': alias, 'result': result, **page, **({} if clock.ended else recovered(databases, alias, name, params, page['page']))}
        if name == 'media_record':
            from catalog_search import media_record
            return {'kb':alias,'result':media_record(db,params['id'])}
        if name == 'discovery_record':
            from discovery import EVIDENCE_PART, RECORD_PAGE, get_discovery
            result = get_discovery(db, params['source_id'], params.get('edition_id'), params.get('page'),
                                   params.get('limit'), params.get('offset', 0), params.get('record_id'),
                                   params.get('text_offset', 0), params.get('evidence_offset'),
                                   params.get('evidence_limit', EVIDENCE_PART), params.get('record_limit', RECORD_PAGE))
            if 'record_id' in params and len(result['records']) != 1:
                raise ValueError(result.get('reason') or 'exact discovery record unavailable or ambiguous for this source and page')
            return {'kb': alias, 'result': result}
        if name == 'private_records':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            term = _normalize(params.get('term',''))
            result = private_records(db, params)
            return {'kb':alias,'result':result,'page':list_page(params, result, lambda: db.execute(
                'SELECT count(*)' + PRIVATE_TERM, (term, term)).fetchone()[0])}
        if name == 'private_candidates':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            return {'kb':alias,'result':private_candidates(db,params.get('term',''),params['limit'])}
        if name == 'private_record_exact':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            rows = db.execute('SELECT record_id,revision,access_scope,kind,content FROM private_record '
                              'WHERE record_id=? AND revision=?', (params['id'],params['revision'])).fetchall()
            if len(rows) != 1:
                raise ValueError('exact private record identity unavailable or ambiguous')
            record = dict(rows[0])
            record['references'] = [dict(ref) for ref in db.execute(
                'SELECT resource_id,resource_revision,snapshot FROM private_reference '
                'WHERE record_id=? AND revision=? ORDER BY resource_id,resource_revision',
                (record['record_id'],record['revision']))]
            return {'kb':alias,'result':record}
        if name in rule_search.TOOLS:
            from catalog_search import catalog_revision
            return {'kb': alias, 'result': rule_search.tool_query(db, params, lambda: catalog_revision(db, info)[0])}
        if name in CASE_TOOLS:
            from catalog_search import catalog_revision
            return {'kb': alias, 'result': case_query(db, name, params, lambda: catalog_revision(db, info)[0])}
        if name in {'facts', 'passages', 'passage_source'}:
            from catalog_search import catalog_revision
            revision, _ = catalog_revision(db, info)
            clock = {'clock': ListTime(params.pop('time_limit', None))} if name == 'facts' else {}
            result = read_records(db, name, params, alias=alias, **clock)
            count = lambda: read_records(db, name, params, alias=alias, count=True, **clock)
            page = {} if name in SOURCES else clock['clock'].page(name, args, result, count) if clock else {'page': list_page(params, result, count)}
            if name in SEARCH:
                page.update(related_to(db, alias, name, result, params))
                if 'incomplete' not in page:
                    page.update(recovered(databases, alias, name, params, page['page']))
            if catalog_revision(db, info)[0] != revision:
                raise ValueError('catalog changed during query, retry the same operation')
            return {'kb': alias, 'result': result, **page, 'revision': revision, 'cache_identity': None,
                    'query': {'tool': name, **{k:v for k,v in args.items() if not k.startswith('_')}}}
        result = resource_query(db, name, params) if name in SCHEMAS else read_records(db, name, params, alias=alias)
        reply = {'kb': alias, 'result': result}
        search = getattr(result, 'search', None)
        if search:
            reply['search'] = search
            if search['next_offset'] is not None:
                search['next_call'] = dict(tool=name, arguments=dict(args, offset=search['next_offset']))
        if name in SEARCH:
            reply['page'] = list_page(params, result, lambda: read_records(db, name, params, alias=alias, count=True))
            reply.update(related_to(db, alias, name, result, params))
            reply.update(recovered(databases, alias, name, params, reply['page']))
        return reply
    if parts:
        from catalog_search import catalog_revision
        return parallel_read.Joined(dispatch, catalog, lambda db, info: catalog_revision(db, info)[0])
    return dispatch


@contextmanager
def coordinator(config, resource_query, data_root=None, *, project=None, session_id=None, enforce_mcp=False, warm_models=True):
    """Keep the catalog and its SQLite readers on one owning thread."""
    launch_paths(config, data_root)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from harness import components, policy
    from harness.state import Store, project_root

    project = project_root() if project is None else Path(project).resolve()
    store = Store(project, session=session_id)

    def compact_permission():
        state = store.snapshot()
        effective = policy.resolve(store, state)
        if 'local' not in effective['locations'] or (
            enforce_mcp and not components.effective(store, state, 'mcp', components.KNOWLEDGE)
        ):
            raise ValueError('local catalog access is disallowed by current policy')
        return [effective['locations'], effective['rule_files']]

    with ExitStack() as workspace, ThreadPoolExecutor(max_workers=2) as outbound:
        session = workspace.enter_context(ExitStack())
        opened_stamps = {}
        def refresh(configured, official):
            """Close every reader and read the catalogue again. No file is open after this call."""
            nonlocal session
            session.close()
            opened_stamps.clear()
            plan = Storage(project)
            return {}, {}, {}, catalog_metadata(configured, official, project=project, storage=plan), plan, set()
        catalog, connections, access, metadata, storage, tried = None, None, None, None, None, None

        def open_files(aliases, until):
            """Open the files of aliases (None: each one) that no earlier call opened, and keep them for the next calls.

            Return the rows of the files whose first check still runs at the time until."""
            nonlocal catalog
            paths = metadata[1]
            local = [alias for alias in paths if not storage or storage.routes[alias].local]
            wanted = [alias for alias in local if alias not in tried]
            if aliases is not None:
                wanted = with_same_file({alias: paths[alias] for alias in wanted}, aliases)
            running = {}
            if wanted:
                before = {alias: catalog_file_stamp(paths[alias]) for alias in wanted}
                entries, readers = open_until(until, session, launch_paths(config, data_root)[1], project=project, access=access,
                                              selected=set(wanted), metadata=metadata, storage=storage, opened=catalog, beside=enforce_mcp, parts=False)
                running = {alias: row for alias, row in entries.items() if '_checking' in row}
                known = {**catalog, **entries}
                catalog = {alias: known[alias] for alias in paths if alias in known and alias not in running}
                connections.update(readers)
                tried.update(set(wanted) - set(running))
                opened_stamps.update((alias, before[alias]) for alias in wanted if alias not in running)
            # A private record can name a resource of each other file.
            if aliases is not None and any('private_records' in catalog.get(alias, {}).get('tools', ()) for alias in aliases):
                running |= open_files(None, until)
            return running

        def closed_file(alias, path):
            """The row of a file that stays closed in this call."""
            row = dict(kb=alias, tools=[], error='this call opens no file that it does not name')
            return dict(row, _unopened=True) if path is not None and path.is_file() else row

        @contextmanager
        def current(aliases, *, again=False, until=None, attempt=None):
            """The catalogue for one call: the files and the server collections of aliases (None: each one).

            A file stays open for the next calls. A changed storage.json closes the files. Each call opens its server
            collections itself and closes them. until is the last time for the wait for a file check (None: no limit).
            attempt is the run of the call."""
            nonlocal catalog, connections, access, metadata, storage, tried
            # A writer can add a layer after the first query. Reuse readers only while
            # the requested local files and their write-ahead logs retain their stamps.
            if (catalog is None or again or Storage(project).text != storage.text
                    or any(catalog_file_stamp(metadata[1][alias]) != opened_stamps[alias]
                           for alias in (opened_stamps if aliases is None else aliases) if alias in opened_stamps)):
                configured, official = launch_paths(config, data_root)
                catalog = connections = access = metadata = storage = tried = None      # refresh closes the readers, also when it fails
                catalog, connections, access, metadata, storage, tried = refresh(configured, official)
            running = open_files(aliases, until)
            entries = {alias: catalog.get(alias) or running.get(alias) or closed_file(alias, path) for alias, path in metadata[1].items()
                       if alias in catalog or alias not in tried}
            if not storage:
                yield entries, connections, access
                return
            plan, paths = storage.for_call(attempt), dict(metadata[1])
            if plan.needs_list(aliases, paths):
                plan.list_all(paths)
            wanted = {alias for alias, route in plan.routes.items() if not route.local and (aliases is None or alias in aliases)}
            with ExitStack() as temporary:
                served, readers = open_catalog(None, temporary, launch_paths(config, data_root)[1], project=project, access={},
                                               selected=wanted, metadata=(metadata[0], paths, *metadata[2:]), storage=plan, opened=catalog)
                skipped = {} if aliases is None else {alias: dict(kb=alias, tools=[], _unopened=True, error='this call opens no copy of the collection')
                                                      for alias, route in storage.routes.items() if not route.local and alias not in served}
                entries.update(skipped, **served, **unlisted(plan, aliases, paths))
                if any(route.route == 'parallel' for route in plan.routes.values()):
                    import parallel_read
                    parallel_read.server_parts(plan, entries, aliases, temporary)
                yield entries, {**connections, **readers}, access

        def unlisted(plan, aliases, paths):
            """A row for each unknown alias of a call when the list of a server profile is unavailable."""
            return {alias: dict(kb=alias, tools=[], error='unknown KB alias; ' + '; '.join(plan.unlisted))
                    for alias in aliases or () if plan.unlisted and alias not in paths}

        inventory_snapshots = {}
        from harness import local_models
        # The process of the optional local models loads its parts now, so that the first search finds them loaded.
        def local_files():
            plan = Storage(project)
            files = catalog_metadata(*launch_paths(config, data_root), project=project, compact=True, storage=plan)[1]
            return [path for alias, path in files.items() if not plan or plan.routes[alias].local]
        if warm_models and os.environ.get("ENGINEERING_SKILLS_EVIDENCE_READ") != "1":
            local_models.warm(local_files)

        def word_files(paths, plan):
            """The configured local files whose word index can say that a word has a correct spelling. The search opens none of them."""
            return {alias: path for alias, path in paths.items() if path is not None and (not plan or plan.routes[alias].local)}

        def compact_dispatch(name, args, observe, started, until, attempt):
            from catalog_search import compact_search_sources, compact_search_scope_gap

            validate_arguments(name, args, CATALOG_TOOLS)
            permitted = compact_permission()
            configured, official = launch_paths(config, data_root)
            plan = Storage(project)
            plan.attempt = attempt
            metadata = catalog_metadata(configured, official, project=project, compact=True, storage=plan)
            asked = called_aliases(name, args)
            if plan.needs_list(asked, metadata[1]):
                plan.list_all(metadata[1])
            if name == 'search_kbs' and compact_search_sources(args) is None:
                return compact_search_scope_gap(args, metadata[1])
            _, paths, extensions, discoveries, settings_record = metadata
            if name == 'list_kbs':
                from catalog_search import _token

                requested = set(args.get('aliases', []))
                names = sorted(requested or paths)
                stamp = [
                    permitted, settings_record,
                    [(alias, str(paths.get(alias)), extensions.get(alias),
                      discoveries.get(alias, (None, None, None))[1:]) for alias in names],
                ]
                if plan:
                    stamp.append([plan.identity, [plan.routes[alias].stamp() for alias in names if alias in plan.routes]])
                supplied = args.get('snapshot')
                receipt = inventory_snapshots.get(supplied)
                if supplied is not None and receipt is None:
                    raise ValueError('inventory snapshot mismatch, restart at offset 0 without snapshot')
                checked_args = dict(args, snapshot=receipt['metadata']) if receipt else args
                selected, total, page = compact_inventory_selection(checked_args, paths, stamp)
                seen = {} if receipt is None else receipt['observed']
                later = [alias for alias, prior in seen.items() if catalog_file_stamp(paths.get(alias)) != prior]
                opening = {alias: catalog_file_stamp(paths.get(alias)) for alias in selected}
                metadata_pin = page['snapshot']
                page['snapshot'] = supplied or _token([metadata_pin, opening])
            elif name == 'search_kbs':
                selected = args['sources']
            else:
                selected = [args['kb']]
            with ExitStack() as temporary:
                scoped_access = {}
                scoped_catalog, scoped_readers = open_until(until, temporary, official, project=project, access=scoped_access,
                                                            selected=set(selected), metadata=metadata, storage=plan, beside=enforce_mcp)
                scoped_catalog.update(unlisted(plan, selected, paths))
                if compact_permission() != permitted:
                    raise ValueError('catalog permissions changed during lookup, restart under current access')
                if name == 'list_kbs':
                    moved = lambda stamps: [alias for alias, before in stamps.items() if catalog_file_stamp(paths.get(alias)) != before]
                    changed = moved(opening)
                    changing = []
                    if changed:
                        # One file that a writer changes leaves the rows of the other files valid: probe this file one more time.
                        again = {alias: catalog_file_stamp(paths.get(alias)) for alias in changed}
                        opening.update(again)
                        entries, readers = open_until(until, temporary, official, project=project, access=scoped_access,
                                                      selected=set(changed), metadata=metadata, storage=plan, beside=enforce_mcp)
                        scoped_catalog.update(entries)
                        scoped_readers = {**{alias: db for alias, db in scoped_readers.items() if alias not in again}, **readers}
                        if compact_permission() != permitted:
                            raise ValueError('catalog permissions changed during lookup, restart under current access')
                        changing = moved(again)
                    inventory_snapshots[page['snapshot']] = dict(metadata=metadata_pin, observed={**opening, **seen})
                    if len(inventory_snapshots) > 16:
                        del inventory_snapshots[next(iter(inventory_snapshots))]
                    from catalog_search import INVENTORY_WIRE_LIMIT, reply_bytes
                    return compact_inventory_result(scoped_catalog, scoped_readers, selected, total, page,
                                                    reply_bytes(args, INVENTORY_WIRE_LIMIT), changing, changed, later)
                if name == 'search_kbs':
                    for alias in selected:
                        if alias not in scoped_catalog:
                            scoped_catalog[alias] = dict(kb=alias, _availability='absent',
                                                         error='unknown KB alias', tools=[])
                operation = catalog_dispatch(scoped_catalog, resource_query, scoped_access, observe=observe, cursor_store=store)
                given = waited(name, args, started, until, attempt)
                result = operation(scoped_readers, name, dict(given, _files=word_files(paths, plan)) if name == 'search_kbs' else given)
                if 'kb' in args and isinstance(result, dict):
                    result.update(published_copy(scoped_catalog.get(args['kb']), scoped_readers))
                if compact_permission() != permitted:
                    raise ValueError('catalog permissions changed during lookup, restart under current access')
                return result

        def last_wait(name, args, started):
            """The end of the wait of a search for the first check of its files, or None for a wait without a limit.

            Only a process that serves more calls has a limit: its next call uses the check that still runs. The search of
            the sources keeps SOURCE_SECONDS, or half of a short time limit."""
            from catalog_search import SOURCE_SECONDS, search_seconds
            seconds = search_seconds(args) if name == 'search_kbs' and enforce_mcp else None
            return None if seconds is None else started + max(seconds / 2, seconds - SOURCE_SECONDS)

        def waited(name, args, started, until, attempt):
            """The arguments of a search with the end of its time, when the wait for a file check or an earlier run took a part of the time."""
            from catalog_search import search_seconds
            if attempt.number > 1 and name == 'search_kbs':
                seconds = search_seconds(args)
                return args if seconds is None else dict(args, _until=started + seconds)
            if until is None or time.monotonic() - started < 1:
                return args
            return dict(args, _until=started + search_seconds(args))

        def dispatch(_, name, args, observe=None):
            """The reply of one call. A lost line of a server collection drops the complete result, and the call runs again."""
            started, attempt = time.monotonic(), Attempt(use_of(name))
            while True:
                result = fault = None
                try:
                    result = one_run(name, args, observe, started, attempt)
                except (ValueError, OSError, sqlite3.Error) as error:
                    fault = error
                following = attempt.next()
                if following is None:
                    if fault is not None:
                        raise fault
                    return result
                attempt = following

        def one_run(name, args, observe, started, attempt):
            until = last_wait(name, args, started)
            compact = name in {'list_kbs', 'search_kbs', 'impact'} and args.get('detail') == 'references'
            if compact or 'source_revision' in args:
                return compact_dispatch(name, args, observe, started, until, attempt)
            with current(called_aliases(name, args), again=name == 'list_kbs', until=until, attempt=attempt) as (entries, readers, permitted):
                given = waited(name, args, started, until, attempt)
                if name == 'search_kbs':
                    given = dict(given, _files=word_files(metadata[1], storage))
                result = full_dispatch(entries, readers, permitted, name, given, observe, attempt)
                if 'kb' in args and isinstance(result, dict):
                    result.update(published_copy(entries.get(args['kb']), readers))
                return result

        def full_dispatch(catalog, connections, access, name, args, observe, attempt):
            providers = registered_sources(project, read_project_data(project_binding(project)).get('providers', {}))
            operation = catalog_dispatch(catalog, resource_query, access, providers, observe, cursor_store=store)
            if name in LOCAL_VIEWS:
                for alias in [args['kb']] if 'kb' in args else args.get('sources') or []:
                    if '_server' in catalog.get(alias, {}):
                        return operation(connections, name, dict(args, kb=alias))       # the refusal names the tools that work
            if name in {'graph_neighbors', 'random_graph_start'}:
                from catalog_search import graph_neighbors, random_graph_start
                function = graph_neighbors if name == 'graph_neighbors' else random_graph_start
                return function(connections, catalog, operation, records, args, observe) if name == 'graph_neighbors' else function(
                    connections, catalog, operation, records, args)
            if name in ('browse','open_record'):
                from catalog_ranking import browse, PROJECTIONS
                from catalog_search import open_record, TOOLS
                alias = args['kb']
                if alias not in connections:
                    raise ValueError(catalog.get(alias,{}).get('error','Unknown catalog'))
                kinds = [TOOLS[t] for t in catalog[alias]['tools'] if t in TOOLS]
                if 'media_record' in catalog[alias]['tools']:
                    kinds.append('media')
                if name == 'browse':
                    return browse(connections[alias],alias,kinds,args)
                if args['kind'] not in kinds or (args['kind'] not in PROJECTIONS and args['kind']!='media'):
                    raise ValueError('Record type unavailable')
                return open_record(connections,operation,records,args,observe)
            if name == 'search_kbs':
                mode, phrase = authorize(args)
                if mode != 'local':
                    live = list(dict.fromkeys(name for name in args['sources'] if name in ENDPOINT
                                              and (mode == 'live' or name not in providers)))
                    if live:
                        result = operation(connections, name, args)
                        if attempt.next() is not None:
                            return result       # the call runs again, so this run asks no provider
                        return outbound.submit(complete_external, result, live, phrase, dbpedia_resource(args), observe, args.get('term',''))
            return operation(connections, name, args)

        def proof(alias, identifier):
            with current([alias], attempt=Attempt('reasoning')) as (entries, readers, _):
                return proof_of(entries, readers, alias, identifier)

        def proof_of(catalog, connections, alias, identifier):
            from reasoning import explain

            if 'facts' not in catalog.get(alias, {}).get('tools', ()) or alias not in connections:
                raise ValueError('No fact reader for this catalog')
            trace = explain(connections[alias], identifier)
            trace['citations'] = []
            for passage in trace['source_passages']:
                try:
                    row = records(connections[alias], 'passage_source', {'id': passage})
                except (ValueError, sqlite3.Error) as exc:
                    row = dict(passage_id=passage, error=str(exc))
                trace['citations'].append(row)
            return trace

        yield dispatch, proof


def with_same_file(paths, aliases):
    """The keys of paths that aliases names, and each key whose path leads to the file of a named one.

    A file has one alias, and the check for this needs both aliases of a call. It reads the file state only."""
    states = {}
    for alias, path in paths.items():
        with suppress(OSError):
            state = path.stat() if path is not None else None
            states[alias] = state and (state.st_dev, state.st_ino)
    named = {states.get(alias) for alias in aliases} - {None}
    return [alias for alias in paths if alias in aliases or states.get(alias) in named]


# The operations of the local interface that read a file only.
LOCAL_VIEWS = {'graph_neighbors', 'random_graph_start', 'browse', 'open_record'}


RECORD_TOOLS = {'statement_source', 'passage_source', 'fact_record', 'get', 'source', 'discovery_record', 'media_record',
                'private_record_exact', 'open_record'}
REASONING_TOOLS = {'answer_goal', 'consult_case', 'find_rules', 'impact', 'evaluate', 'select', 'discover'}


def use_of(name):
    """The use of an offline copy that a tool makes: storage.json can permit another age for each."""
    return 'record' if name in RECORD_TOOLS else 'reasoning' if name in REASONING_TOOLS else 'search'


def called_aliases(name, args):
    """The aliases that a call names, or None for each one."""
    if 'kb' in args:
        return [args['kb']]
    names = args.get('aliases') if name == 'list_kbs' else args.get('sources')
    return [alias for alias in names if isinstance(alias, str)] if isinstance(names, list) and names else None


# The modules that a call of the server loads. serve_catalog loads them before the first request, so that an update of the
# package files changes no running server. A module that does not load refuses only the calls that need it: the call loads it
# again, and its reply gives the error.
CALL_MODULES = ('collection_store', 'harness.local_models', 'harness.vector_models', 'harness.policy', 'harness.flags', 'catalog_search', 'catalog_ranking',
                'search_recovery', 'discovery', 'passages', 'ingestion', 'scoped_union', 'consult', 'explain', 'reasoning', 'lineage',
                'embedding', 'vector_index', 'ontology', 'publication')


def serve_knowledge(open_dispatch, schemas=SCHEMAS, *, session=None, package=None):
    """Own a lazy reader on the serving thread for each permitted connection interval."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from harness import components, incidents
    from harness.state import Store

    store = Store(session=session)
    if package is not None:
        package.project = store.project
    handler = None
    with ExitStack() as reader:
        def enabled():
            nonlocal handler
            allowed = components.effective(store, store.snapshot(), "mcp", components.KNOWLEDGE)
            if not allowed and handler is not None:
                reader.close()
                handler = None
            return allowed

        def dispatch(db, name, args):
            nonlocal handler
            if name == 'meanings' and args.get('definition_source') == 'contract':
                from harness import policy
                from vocabulary_projection import lookup

                def permitted():
                    return policy.resolve(store, store.snapshot())
                before = permitted()
                if 'local' not in before['locations']:
                    raise ValueError('local catalogue access is disallowed by current policy')
                if handler is None:
                    handler = reader.enter_context(open_dispatch(store.project))
                result = lookup(args, lambda request: handler(db, 'meanings', dict(request)))
                if permitted() != before or not enabled():
                    raise ValueError('catalog permissions changed during vocabulary lookup')
                return result
            if handler is None:
                handler = reader.enter_context(open_dispatch(store.project))
            return incidents.observed(store, name, lambda: handler(db, name, args), args)

        import knowledge_contract

        negotiation = knowledge_contract if schemas is CATALOG_TOOLS else None
        try:
            from harness.boundary import Boundary
        except ImportError:
            boundary = None
            print("Knowledge MCP cannot record transport measurements. Check the runtime package.", file=sys.stderr)
        else:
            boundary = Boundary.mcp_connection(store, "knowledge")
        serve(None, dispatch, schemas=schemas, enabled=enabled, package=package, negotiation=negotiation,
              boundary=boundary)


# A search builds some 100,000 tuples and dicts that live until its reply. With the default thresholds the collector of Python
# reads them again many times during one search. These thresholds keep the collection of cycles and start it less often.
COLLECTOR_THRESHOLDS = 50_000, 20, 10


def serve_catalog(config, resource_query, data_root=None, *, session=None):
    package = PackageFiles()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    for module in CALL_MODULES:
        with suppress(Exception):
            importlib.import_module(module)
    gc.freeze()         # the loaded modules stay until the end of the process
    gc.set_threshold(*COLLECTOR_THRESHOLDS)

    @contextmanager
    def open_dispatch(project):
        with coordinator(config, resource_query, data_root, project=project, session_id=session,
                         enforce_mcp=True) as (dispatch, _):
            yield dispatch

    serve_knowledge(open_dispatch, schemas=CATALOG_TOOLS, session=session, package=package)


def complete_external(result, live, phrase, resource, observe=None, term=None):
    try:
        policy, directory = read_policy()
    except (OSError, ValueError, OverflowError) as exc:
        policy = None
        reason = (str(exc) if type(exc) is ValueError
                  else 'shared outbound call policy is unavailable or invalid')
    quota = SharedQuota(policy, directory) if policy is not None else None
    local = result['sources']
    for alias in live:
        if observe:
            observe('Provider lookup', kb=alias)
        if quota is None:
            state, rows = dict(kb=alias, access='live', queried=False, attempted=False, match_count=0,
                               outbound_attempts=0, outcome='unavailable',
                               reason=reason), []
        else:
            state, rows = query_live(alias, phrase, quota, resource=resource if alias == 'dbpedia' else None)
        if observe:
            observe('Provider outcome', **state)
        result['sources'] = [state if item['kb'] == alias else item for item in result['sources']]
        result['page']['total'] += len(rows) - next((item.get('match_count', 0) for item in local if item['kb'] == alias), 0)
        result['matches'] = [row for row in result['matches'] if row['kb'] != alias]
        result['matches'].extend(dict(kb=alias, kind='provider_record', record=row,
                                      source_url=state.get('used_endpoint'), retrieved_at=state.get('retrieved_at')) for row in rows)
    recovery = result.pop('recovery', None)
    if recovery and all(row.get('match_explanation', {}).get('corrected') for row in result['matches']):
        from search_recovery import with_live_states
        result['recovery'] = with_live_states(recovery, [item for item in result['sources'] if item['kb'] in live])
    if term is not None:
        from catalog_ranking import rank
        rank(result['matches'], term or phrase)
    complete = (all(s['outcome'].startswith('complete') for s in result['sources'])
                and all(link['outcome'] == 'resolved' for link in result['links']))
    result['outcome'] = 'complete' if complete else 'incomplete'
    return result

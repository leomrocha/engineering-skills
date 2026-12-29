"""Prepare acquisition evidence and search it from an in-file SQLite FTS5 index.

Preparation writes a resumable batch outside the knowledge base. ``import-batch`` is an explicit offline writer;
catalog servers use only :func:`search_discoveries` and :func:`get_discovery` on their existing read-only connection.
Discovery rows preserve source evidence and never create ontology facts.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import acquire  # noqa: E402
from catalog_ranking import UNSPACED_SCRIPT  # noqa: E402
from collection_store import lock_wait, name_unread, require_writer  # noqa: E402
from file_cache import file_value, list_rows, list_total  # noqa: E402
from settings import count_limit  # noqa: E402

SCHEMA = Path(__file__).with_name('discovery.sql')
SCHEMA_VERSION = 1
TEXT_STATES = {'metadata_only', 'extracted_text', 'native_text_candidate', 'native_text_verified', 'short_text_review',
               'decode_review', 'damaged', 'no_native_text', 'ocr_pending', 'ocr_candidate', 'ocr_complete',
               'ocr_failed'}
OCR_STATES = {'not_applicable', 'pending', 'complete', 'failed'}
DISCOVERY_STATES = {'ready', 'partial', 'failed', 'excluded'}
SEARCH_LIMIT = 100
# A catalog search reads the rows of its page and of the pages before it in one call.
EXCERPT_LIMIT = 600
# A record with more characters is a file and no page: the search reads no page role from it. 0 reads each record.
ROLE_TEXT = 1_000_000
# A page of a text source holds at most this count of characters. A longer part of the source gives several pages.
PAGE_TEXT = 20_000
# A text file is a data table when this share of its lines has one count of separators or one length.
TABLE_LINES, TABLE_SHARE, TABLE_WIDTH = 20, 0.9, 40
TABLE_BYTES = 8_000_000     # the check reads this count of bytes from the start of the file
# The search for the excerpt of a long text reads one part after the other. Two parts share PART_OVERLAP characters.
EXCERPT_PART, PART_OVERLAP = 1_000_000, 10_000


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _digest(path):
    return acquire.sha256_file(path)


def _stable_id(source_id, edition_id, locator):
    value = '\0'.join((source_id, edition_id, locator)).encode('utf-8')
    return 'disc:' + hashlib.sha256(value).hexdigest()


def _metadata_text(metadata):
    return ' '.join(str(metadata.get(key, '')).strip() for key in
                    ('title', 'publisher', 'edition', 'url', 'download_url', 'licence', 'language') if metadata.get(key))


def _ngram_text(value):
    """Return searchable Unicode bigrams for substring matches, including two-character CJK terms."""
    normalized = unicodedata.normalize('NFKC', str(value)).casefold()
    runs, current = [], []
    for char in normalized:
        if char.isalnum():
            current.append(char)
        elif current:
            runs.append(''.join(current))
            current = []
    if current:
        runs.append(''.join(current))
    return ' '.join(run[i:i + 2] for run in runs for i in range(len(run) - 1))


JSON_ENTRIES = 1000


def _bounded_json(value, limit=EXCERPT_LIMIT, depth=0):
    if depth > 8:
        return '[depth limit]'
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, list):
        rest = [f'[{len(value) - JSON_ENTRIES} more entries]'] if len(value) > JSON_ENTRIES else []
        return [_bounded_json(item, limit, depth + 1) for item in value[:JSON_ENTRIES]] + rest
    if isinstance(value, dict):
        return {str(key): _bounded_json(item, limit, depth + 1)
                for key, item in list(value.items())[:JSON_ENTRIES]}
    return value


EVIDENCE_PART = 160_000
RECORD_TEXT = 1000              # characters of each text in a list of the records of a source
ONE_RECORD_TEXT = 10_000        # characters of the text when the request names a page or a record
RECORD_PAGE = 1000


def _shortened(value, limit=EXCERPT_LIMIT):
    """Return the short form of a stored JSON value, and True when the short form leaves something out."""
    short = _bounded_json(value, limit)
    return short, _json(short) != _json(value)


def _json_part(stored, offset, limit):
    """Return the characters of a stored JSON text from an offset, and the offset of the next part or None."""
    end = offset + limit
    return stored[offset:end], end if end < len(stored) else None


def _verified_evidence(evidence):
    return isinstance(evidence, dict) and bool(evidence) and (bool(evidence.get('review')) or
                               evidence.get('verified_against_rendered_page') is True or
                               evidence.get('review_scope') == 'native_text_verified')


def _source_entry(entry):
    """Derivative locations do not identify a source edition."""
    return {key: value for key, value in entry.items() if key != 'extraction'}


def _merge_evidence(previous, incoming, path=''):
    """Preserve prior declarations, including duplicates. Reject ambiguous replacements."""
    if not isinstance(previous, dict) or not isinstance(incoming, dict):
        raise ValueError(f'{path or "evidence"} must be an object')
    result = dict(previous)
    for key, value in incoming.items():
        field = f'{path}.{key}' if path else key
        old = previous.get(key)
        if key not in previous or _json(old) == _json(value):
            result[key] = value
        elif field in ('last_import_window', 'pdf_coverage', 'native_page_payload', 'page_status_inventory'):
            # These records describe the last window. Preserve earlier versions with their source.
            snapshots = result.setdefault('window_history', {})
            if not isinstance(snapshots, dict):
                raise ValueError('invalid discovery window history')
            snapshots.setdefault(key, {})[hashlib.sha256(_json(old).encode()).hexdigest()] = old
            result[key] = value
        elif isinstance(value, dict) and isinstance(old, dict):
            result[key] = _merge_evidence(old, value, field)
        elif isinstance(old, list) and isinstance(value, list) and field in (
                'source_review_gaps', 'evidence_gaps', 'acquisition_attempts', 'failed_registrations', 'unresolved_aliases', 'reviewed_aliases'):
            from collections import Counter
            retained = Counter(map(_json, old))
            combined = list(old)
            for record in value:
                identity = _json(record)
                if retained[identity]:
                    retained[identity] -= 1
                else:
                    combined.append(record)
            result[key] = combined
        else:
            raise ValueError(f'conflicting discovery evidence at {field}')
    return result


def _entry_digest(entry):
    return hashlib.sha256(_json(entry).encode('utf-8')).hexdigest()


def _checked_selection_digest(item):
    entry = item.get('entry')
    if not isinstance(entry, dict) or _entry_digest(entry) != item.get('entry_sha256'):
        raise ValueError('selected entry differs from its stored SHA-256')
    return _entry_digest(_source_entry(entry))


def _archive_identity(previous, incoming, manifest):
    """Reconcile only an exactly reproducible legacy entry with extraction:null."""
    before, after = previous.get('source_entry_sha256'), incoming.get('source_entry_sha256')
    entry = manifest.get('archive_registration')
    if before and after and before != after and entry:
        canonical = _entry_digest(entry)
        legacy = _entry_digest(dict(entry, extraction=None))
        if (entry.get('archive') and 'extraction' not in entry and entry.get('id') == manifest['source_id']
                and entry.get('sha256') == manifest['source_sha256'] and manifest['source_sha256']
                and after == manifest['source_entry_sha256'] and {before, after} == {canonical, legacy}):
            history = {'source_entry_history': {legacy: {'extraction': None}}}
            previous = _merge_evidence(previous, history)
            previous['source_entry_sha256'] = canonical
            incoming = dict(incoming, source_entry_sha256=canonical)
    return previous, incoming


def _merge_source_evidence(previous, incoming, digest):
    """Retain prior failed extraction evidence when a fallback recovers the same source."""
    prior = previous.get('extraction', {})
    current = incoming.get('extraction', {})
    if isinstance(current, dict) and isinstance(prior, dict):
        member = (prior.get('extraction_class') == 'unsupported' and current.get('method') == 'utf8-lines'
                  and prior.get('source_sha256') == digest)
        html = (prior.get('reason') == 'source extraction produced no manifest entry'
                and current.get('method') == 'passages.normalize_html')
        if (digest and prior.get('method') == 'kb/extract.py' and prior.get('status') == 'partial'
                and current.get('source_sha256') == digest and (member or html)):
            # Reject conflicting declarations even when changing reader.
            for field in prior.keys() & current.keys() - {'method', 'reason', 'status', 'extraction_class'}:
                if prior[field] != current[field]:
                    raise ValueError(f'conflicting discovery evidence at extraction.{field}')
            key = hashlib.sha256(_json(prior).encode()).hexdigest()
            previous = _merge_evidence(previous, {'extraction_history': {key: prior}})
            previous.pop('extraction')
    result = _merge_evidence(previous, incoming)
    archive = result.get('archive_member_provenance', {})
    extraction = result.get('extraction', {})
    if isinstance(archive, dict) and isinstance(extraction, dict):
        for old, new in (('archive_source_id', 'archive'), ('archive_member_path', 'member_path'),
                         ('archive_sha256', 'archive_sha256'), ('archive_member_sha256', 'member_sha256'),
                         ('repository_tag', 'tag'), ('repository_commit', 'commit')):
            if old in archive and new in extraction and archive[old] != extraction[new]:
                raise ValueError(f'conflicting archive provenance at {old}')
    return result


def _aliases(content, evidence):
    aliases = evidence.get('reviewed_aliases', [])
    if not isinstance(aliases, list):
        raise ValueError('reviewed_aliases must be a list')
    labels = []
    for alias in aliases:
        if not isinstance(alias, dict) or set(alias) != {'written', 'equivalent', 'start', 'review'}:
            raise ValueError('a reviewed alias needs written, equivalent, start and review')
        if not all(isinstance(alias[key], str) and alias[key].strip() for key in ('written', 'equivalent', 'review')):
            raise ValueError('an alias needs a source spelling, equivalent and review evidence')
        start = alias['start']
        if type(start) is not int or start < 0 or not content.startswith(alias['written'], start):
            raise ValueError('reviewed alias does not identify its original text')
        labels.append(alias['equivalent'])
    return ' '.join(labels)


def _review_rows(evidence):
    """Use a content key and repetition ordinal to distinguish repeated declarations from retries."""
    for field in ('source_review_gaps', 'evidence_gaps', 'unresolved_aliases'):
        items = evidence.get(field, [])
        if not isinstance(items, list):
            raise ValueError(f'{field} must be a list')
        seen = {}
        for gap in items:
            text = _json(gap)
            key = hashlib.sha256(text.encode()).hexdigest()
            seen[key] = seen.get(key, 0) + 1
            yield {'locator': f'{field} {key} {seen[key]}', 'discovery_status': 'partial',
                   'text_status': 'metadata_only', 'ocr_status': 'not_applicable',
                   'content': text, 'evidence': {'type': field, 'declaration': gap, 'state': 'open'}}


def prepare_batch(source_list, source_id, out, *, edition_id=None, page_records=None, source_kind=None,
                  text_status=None, ocr_status=None, evidence=None, discovery_status=None,
                  _entry=None, _entry_sha256=None, _source_sha256=None):
    """Write one source's metadata and optional page/row evidence without touching a database or source bytes.

    ``page_records`` is JSON Lines. Each item requires ``locator`` and may contain ``page_number``,
    ``row_locator``, ``content``, ``language``, ``text_status``, ``ocr_status`` and an ``evidence`` object.
    ``native_text_verified`` requires a nonempty evidence object; a character count never changes the status.
    """
    source_list = Path(source_list).resolve(strict=True)
    if _entry is None:
        entries = [entry for entry in acquire.read_source_list(source_list) if entry['id'] == source_id]
        if len(entries) != 1:
            raise ValueError(f'source ID {source_id!r} must occur exactly once in the source list')
        entry = entries[0]
    else:
        entry = _entry
        if entry.get('id') != source_id:
            raise ValueError('selected source entry does not match source_id')
    entry_sha256 = _entry_sha256 or hashlib.sha256(_json(_source_entry(entry)).encode('utf-8')).hexdigest()
    discovery_status = discovery_status or ('failed' if entry.get('status') == acquire.INVALID_SOURCE else 'ready')
    if discovery_status not in DISCOVERY_STATES:
        raise ValueError('unsupported discovery status')
    source_path = acquire.entry_path(source_list, entry).resolve(strict=False)
    kind = source_kind or registered_kind(entry)
    uri = entry.get('download_url')
    embedded = kind == 'image' and isinstance(uri, str) and uri.lower().startswith('data:image/')
    if discovery_status == 'failed':
        digest = None
    elif embedded and entry.get('file_sha256'):
        import base64

        parent = source_path.read_bytes()
        parent_digest = hashlib.sha256(parent).hexdigest()
        if parent_digest != entry['file_sha256']:
            raise ValueError('inline image parent SHA-256 differs from registered file')
        offset = parent.find(uri.encode('utf-8'))
        if offset < 0:
            raise ValueError('registered inline image absent from parent')
        header, separator, encoded = uri.partition(',')
        if not separator or not header.lower().endswith(';base64') or not encoded:
            raise ValueError('inline image requires a nonempty base64 payload')
        data = base64.b64decode(encoded, validate=True)
        digest = hashlib.sha256(data).hexdigest()
        if entry.get('sha256') != digest:
            raise ValueError('registered source SHA-256 differs from inline image bytes')
        if entry.get('bytes') is not None and entry['bytes'] != len(data):
            raise ValueError('registered inline image byte count differs')
        evidence = _merge_evidence(evidence or {}, dict(inline_image=dict(
            parent_sha256=parent_digest, uri_byte_offset=offset, bytes=len(data))))
    else:
        source_path = source_path.resolve(strict=True)
        digest = _source_sha256 or _digest(source_path)
        if entry.get('sha256') and entry['sha256'] != digest:
            raise ValueError('registered source SHA-256 differs from source bytes')
    edition = str(edition_id if edition_id is not None else 'ed:' + source_id)
    if not edition.strip():
        raise ValueError('edition_id must not be empty')
    metadata = {k: entry[k] for k in ('title', 'publisher', 'edition', 'url', 'download_url', 'licence', 'language')
                if entry.get(k) is not None}
    if embedded:
        metadata.pop('download_url', None)
    if text_status is None:
        text_status = 'metadata_only'
    if ocr_status is None:
        ocr_status = 'pending' if kind in {'image', 'pdf'} else 'not_applicable'
    if text_status not in TEXT_STATES or ocr_status not in OCR_STATES:
        raise ValueError('unsupported text or OCR status')
    if text_status == 'native_text_verified' and not _verified_evidence(evidence or {}):
        raise ValueError('verified source text needs explicit review evidence')
    if evidence is not None and not isinstance(evidence, dict):
        raise ValueError('source evidence must be a JSON object')
    if discovery_status == 'failed' and page_records:
        raise ValueError('failed source records cannot include searchable page content')
    batch = Path(out).absolute()
    if batch.is_symlink():
        raise ValueError('batch output cannot be a symbolic link')
    batch.mkdir(parents=True, exist_ok=True)
    manifest_path = batch / 'discovery-batch.json'
    identity = {'schema': 'engineering-skills-discovery-batch/1', 'source_id': source_id,
                'edition_id': edition, 'source_sha256': digest, 'source_kind': kind,
                'metadata': metadata, 'discovery_status': discovery_status, 'text_status': text_status,
                'ocr_status': ocr_status,
                'evidence': ({'acquisition_status': entry.get('status'),
                              'reason': entry.get('reason'),
                              'partial_sha256': entry.get('sha256'),
                              'partial_bytes': entry.get('bytes')}
                             if discovery_status == 'failed' else {}) | (evidence or {}),
                'source_entry_sha256': entry_sha256}
    # Keep the registration in the local batch only. The database receives the two hashes.
    if entry.get('archive') and entry.get('sha256') and not Path(entry['path']).is_absolute():
        identity['archive_registration'] = _source_entry(entry)
    if discovery_status == 'failed':
        attempt = identity['evidence']
        identity['evidence'] = {'acquisition_attempts': [attempt]}
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding='utf-8'))
        for key in ('schema', 'source_id', 'edition_id', 'source_sha256', 'source_kind', 'source_entry_sha256'):
            if old.get(key) != identity.get(key):
                raise ValueError(f'existing discovery batch differs at {key}')
        # Preserve stable identity and merge newly measured page coverage into earlier evidence.
        identity = {**old, **identity,
                    'metadata': {**old.get('metadata', {}), **identity.get('metadata', {})},
                    'evidence': _merge_source_evidence(old.get('evidence', {}), identity.get('evidence', {}), digest)}
    rows_path = batch / 'discovery-records.jsonl'
    rows = {}
    if rows_path.exists():
        for row in _read_jsonl(rows_path):
            rows[row['locator']] = row
    page_rows = _read_jsonl(page_records) if page_records else []
    # Keep one searchable metadata row even when no text extraction is available.
    meta_locator = 'source metadata'
    if discovery_status == 'failed':
        meta_locator = 'failed acquisition ' + hashlib.sha256(_json(attempt).encode()).hexdigest()
    else:
        page_rows.extend(_review_rows(identity['evidence']))
    if meta_locator not in rows:
        declared_language = str(metadata.get('language') or '')
        rows[meta_locator] = {'discovery_id': _stable_id(source_id, edition, meta_locator), 'source_id': source_id,
                              'edition_id': edition, 'source_sha256': digest, 'kind': 'discovery',
                              'source_kind': kind, 'locator': meta_locator, 'page_number': None,
                              'row_locator': None, 'language': declared_language,
                              'language_candidate': '', 'language_reviewed': '',
                              'language_declared': declared_language,
                              'language_status': 'declared' if declared_language else 'undetermined',
                              'title': metadata.get('title', ''), 'source_title': metadata.get('title', ''),
                              'metadata_text': _metadata_text(metadata),
                              'content': '', 'ngram_text': _ngram_text(_metadata_text(metadata)),
                              'discovery_status': discovery_status,
                              'text_status': 'metadata_only', 'ocr_status': ocr_status,
                              'evidence': {'edition_label_missing': not bool(metadata.get('edition'))}}
    if discovery_status == 'failed':
        meta = rows[meta_locator]
        meta['evidence'] = attempt
        meta['metadata_text'] = _metadata_text(metadata) + ' ' + source_id + ' ' + _json(attempt)
        meta['ngram_text'] = _ngram_text(meta['metadata_text'])
    for row in page_rows:
        locator = row.get('locator')
        if not isinstance(locator, str) or not locator.strip():
            raise ValueError('each discovery record needs a nonempty locator')
        status = row.get('text_status', text_status)
        if 'text_status' not in row and status == 'metadata_only' and row.get('content'):
            status = 'extracted_text'
        row_ocr = row.get('ocr_status', ocr_status)
        if status not in TEXT_STATES or row_ocr not in OCR_STATES:
            raise ValueError(f'{locator}: unsupported text or OCR status')
        row_evidence = row.get('evidence', {})
        if not isinstance(row_evidence, dict):
            raise ValueError(f'{locator}: evidence must be a JSON object')
        if status == 'native_text_verified' and not _verified_evidence(row_evidence):
            raise ValueError(f'{locator}: verified native text needs explicit review evidence')
        content = row.get('content', '')
        if not isinstance(content, str):
            raise ValueError(f'{locator}: content must be text')
        aliases = _aliases(content, row_evidence)
        number = row.get('page_number')
        if number is not None and (type(number) is not int or number < 1):
            raise ValueError(f'{locator}: page_number must be a positive physical page number')
        declared_language = str(row.get('language_declared') or metadata.get('language') or '')
        candidate_language = str(row.get('language_candidate') or row.get('language') or '')
        reviewed_language = str(row.get('language_reviewed') or '')
        language_status = row.get('language_status') or ('reviewed' if reviewed_language else
                                                           'declared' if declared_language else
                                                           'candidate' if candidate_language else 'undetermined')
        if language_status not in {'reviewed', 'declared', 'candidate', 'undetermined'}:
            raise ValueError(f'{locator}: unsupported language provenance status')
        language = str(row.get('language') or '')
        if language_status == 'candidate':
            language = ''
        elif language_status == 'declared':
            language = declared_language
        elif language_status == 'reviewed':
            language = reviewed_language
        record = {'discovery_id': _stable_id(source_id, edition, locator), 'source_id': source_id,
                  'edition_id': edition, 'source_sha256': digest, 'kind': 'discovery', 'source_kind': kind,
                  'locator': locator, 'page_number': number, 'row_locator': row.get('row_locator'),
                  'language': language, 'language_candidate': candidate_language,
                  'language_reviewed': reviewed_language, 'language_declared': declared_language,
                  'language_status': language_status, 'title': '',
                  'source_title': metadata.get('title', ''), 'metadata_text': aliases, 'content': content,
                  'ngram_text': _ngram_text(content + ' ' + aliases),
                  'discovery_status': row.get('discovery_status', 'ready'), 'text_status': status,
                  'ocr_status': row_ocr, 'evidence': row_evidence}
        if record['discovery_status'] not in DISCOVERY_STATES:
            raise ValueError(f'{locator}: unsupported discovery status')
        previous = rows.get(locator)
        if previous is not None and (previous.get('source_sha256') != record['source_sha256'] or
                                     previous.get('content') != record['content']):
            # Widening may append pages. Existing locator content remains stable for citations.
            raise ValueError(f'{locator}: retry conflicts with previously prepared evidence')
        if previous:
            record['evidence'] = _merge_evidence(previous.get('evidence', {}), row_evidence)
            record['metadata_text'] = _aliases(content, record['evidence'])
            record['ngram_text'] = _ngram_text(content + ' ' + record['metadata_text'])
        rows[locator] = record
    if identity['text_status'] == 'metadata_only' and any(
            row['text_status'] == 'extracted_text' and row['content'].strip() for row in rows.values()):
        identity['text_status'] = 'extracted_text'
    identity['record_count'] = len(rows)
    row_text = ''.join(_json(rows[k]) + '\n' for k in sorted(rows))
    _atomic_write(rows_path, row_text)
    identity['records_sha256'] = hashlib.sha256(row_text.encode('utf-8')).hexdigest()
    identity['record_count'] = len(rows)
    _atomic_write(manifest_path, _json(identity) + '\n')
    return {'batch': str(batch), 'source_id': source_id, 'edition_id': edition,
            'source_sha256': digest, 'records': len(rows), 'status': 'prepared'}


def _read_register(source_list):
    """Read source-list rows once, preserving duplicate rows for conflict review."""
    source_list = Path(source_list).resolve(strict=True)
    rows = []
    with source_list.open(encoding='utf-8') as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f'{source_list} line {number}: {error}') from error
            if not isinstance(entry, dict):
                raise ValueError(f'{source_list} line {number}: each source row must be an object')
            inventory_status = None
            if 'id' not in entry and {'source_id', 'registered', 'absolute_source_path'} <= set(entry):
                original = entry
                registered = entry['registered']
                if not isinstance(registered, dict):
                    raise ValueError(f'{source_list} line {number}: registered metadata must be an object')
                entry = dict(registered)
                entry['id'] = original['source_id']
                entry['path'] = original['absolute_source_path']
                inventory_status = original.get('status')
                entry['inventory_status'] = inventory_status
                entry['inventory_register_rows'] = original.get('register_rows')
                if inventory_status == 'excluded_response':
                    entry['status'] = acquire.INVALID_SOURCE
                    entry['reason'] = registered.get('transfer_error') or registered.get('status') or 'excluded response'
                elif inventory_status == 'catalogue_reference_only':
                    entry['status'] = 'verified-source'
                elif inventory_status == 'existing_curated_source':
                    entry['status'] = 'existing-curated-source'
            if not entry.get('id') or not entry.get('path'):
                raise ValueError(f'{source_list} line {number}: each source needs id and path')
            entry = _source_entry(entry)
            canonical = _json(entry)
            rows.append({'entry': entry, 'line': number, 'inventory_status': inventory_status,
                         'entry_sha256': hashlib.sha256(canonical.encode('utf-8')).hexdigest()})
    return rows


def _edition_id(entry, repeated=False):
    source_id = str(entry['id'])
    if not repeated:
        return 'ed:' + source_id
    label = str(entry.get('edition') or '').strip()
    digest = str(entry.get('sha256') or 'no-digest')
    label_hash = hashlib.sha256(label.encode('utf-8')).hexdigest()[:12] if label else 'label-missing'
    digest_hash = digest[:16] if len(digest) == 64 else 'no-digest'
    return f'ed:{source_id}:{label_hash}:{digest_hash}'


def _register_selection(rows, offset, limit, source_kinds=None):
    groups = {}
    for row in rows:
        entry = row['entry']
        groups.setdefault(str(entry['id']), []).append(row)
    candidates, conflicts = [], []
    by_digest = {}
    for row in rows:
        digest = row['entry'].get('sha256')
        if digest and row['entry'].get('status') != acquire.INVALID_SOURCE:
            by_digest.setdefault(digest, set()).add(str(row['entry']['id']))
    for source_id, group in groups.items():
        by_semantic_row = {}
        for row in group:
            entry = row['entry']
            key = (str(entry.get('edition') or ''), str(entry.get('path')), str(entry.get('sha256') or ''))
            prior = by_semantic_row.get(key)
            if prior is not None:
                if prior['entry'] != entry:
                    conflicts.append({'source_id': source_id, 'status': 'conflict',
                                      'reason': 'duplicate source identity has conflicting metadata',
                                      'entry_sha256': [prior['entry_sha256'], row['entry_sha256']]})
                continue
            by_semantic_row[key] = row
        distinct = list(by_semantic_row.values())
        if any(c['source_id'] == source_id for c in conflicts):
            continue
        editions = {}
        for row in distinct:
            key = (str(row['entry'].get('edition') or ''), str(row['entry'].get('sha256') or ''))
            if key in editions and editions[key]['entry'] != row['entry']:
                conflicts.append({'source_id': source_id, 'status': 'conflict',
                                  'reason': 'same edition and digest have conflicting acquisition metadata',
                                  'entry_sha256': [editions[key]['entry_sha256'], row['entry_sha256']]})
                break
            editions[key] = row
        if any(c['source_id'] == source_id for c in conflicts):
            continue
        # Two rows without edition labels and with identical bytes cannot prove distinct editions.
        if len(distinct) > 1 and any(not str(r['entry'].get('edition') or '').strip() for r in distinct):
            conflicts.append({'source_id': source_id, 'status': 'conflict',
                              'reason': 'repeated source ID has an edition with no label'})
            continue
        for row in distinct:
            kind = registered_kind(row['entry'], row.get('inventory_status'))
            if row.get('inventory_status') == 'existing_curated_source':
                conflicts.append({'source_id': source_id, 'status': 'skipped',
                                  'reason': 'source already has a curated source identity'})
                continue
            if source_kinds and kind not in source_kinds:
                continue
            row = dict(row, source_kind=kind, edition_id=_edition_id(row['entry'], repeated=len(distinct) > 1))
            matching = by_digest.get(row['entry'].get('sha256'), set()) - {source_id}
            if matching:
                row['unresolved_aliases'] = sorted(matching)
            candidates.append(row)
    candidates.sort(key=lambda row: (row['line'], row['entry']['id'], row['edition_id']))
    return candidates[offset:offset + limit], conflicts


def _bind_archive_parents(rows, items):
    """Pin only portable archive provenance. A parent can fall outside the selected window."""
    wanted = {str(item['entry']['archive']) for item in items if item['entry'].get('archive')}
    if not wanted:
        return
    parents = {}
    for row in rows:
        entry = row['entry']
        if str(entry['id']) not in wanted:
            continue
        pin = {key: entry[key] for key in ('sha256', 'edition', 'tag', 'commit', 'repository_tag',
                                           'repository_commit', 'status') if entry.get(key)}
        parents.setdefault(str(entry['id']), {})[_json(pin)] = pin
    for item in items:
        archive = item['entry'].get('archive')
        if not archive:
            continue
        choices = parents.get(str(archive), {})
        pins = [choices[key] for key in sorted(choices)]
        if 'archive_parents' in item and item['archive_parents'] != pins:
            raise ValueError(f'archive parent {archive} changed or disappeared since selection')
        item['archive_parents'] = pins


def _member_evidence(item, digest):
    """Resolve the member and repository pins for both line and derivative readers."""
    entry = item['entry']
    parents = item.get('archive_parents', [])
    if len(parents) > 1:
        raise ValueError('conflicting archive parent registrations')
    parent = parents[0] if parents else {}
    if parent.get('status') == acquire.INVALID_SOURCE:
        raise ValueError('invalid archive parent registration')
    proof = {}

    def pin(key, value):
        if value is None or value == '':
            return
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'invalid archive {key}')
        if key.endswith('_sha256') and not re.fullmatch(r'[0-9a-f]{64}', value):
            raise ValueError(f'invalid archive {key}')
        if proof.setdefault(key, value) != value:
            raise ValueError(f'conflicting archive {key}')

    pin('archive', entry.get('archive'))
    for alias in ('member_path', 'member', 'archive_member'):
        pin('member_path', entry.get(alias))
    pin('archive_sha256', parent.get('sha256'))
    pin('archive_sha256', entry.get('archive_sha256'))
    pin('member_sha256', digest)
    for alias in ('member_sha256', 'archive_member_sha256', 'sha256'):
        pin('member_sha256', entry.get(alias))
    for source in (parent, entry):
        for key in ('tag', 'commit'):
            pin(key, source.get(key))
            pin(key, source.get('repository_' + key))
        # Recognize the explicit Git edition syntax. Do not infer a revision from a file name.
        match = re.search(r'\bGit tag ([^\s;]+) (?:peeled )?commit ([0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?)\b',
                          str(source.get('edition', '')))
        if match:
            pin('tag', match[1])
            pin('commit', match[2])
    return proof


def _verify_resume_rows(source_list, selection):
    # Retain the original receipt key but compare the register without derivative pointers.
    expected = {_checked_selection_digest(item) for item in selection.get('items', [])}
    found = set()
    rows = _read_register(source_list)
    _bind_archive_parents(rows, selection['items'])
    for row in rows:
        if row['entry_sha256'] in expected:
            found.add(row['entry_sha256'])
    missing = expected - found
    if missing:
        raise ValueError(f'{len(missing)} selected source-list rows changed or disappeared; unrelated appended rows remain allowed')


def _read_page_statuses(path):
    if not path:
        return {}
    states = {}
    for row in _read_jsonl(path):
        source_id = row.get('source_id')
        values = row.get('page_states')
        if not source_id or not isinstance(values, list):
            raise ValueError(f'{path}: each page-status row needs source_id and page_states')
        if len(values) != row.get('expected_physical_pages'):
            raise ValueError(f'{source_id}: page-state count differs from expected physical pages')
        if source_id in states:
            raise ValueError(f'{source_id}: duplicate page-status row')
        states[source_id] = row
    return states


def _read_language_overrides(path):
    if not path:
        return {}
    rows = {}
    for row in _read_jsonl(path):
        required = ('source_id', 'source_sha256', 'page_number', 'native_extraction_sha256', 'observed_page_language')
        if any(row.get(key) is None for key in required):
            raise ValueError(f'{path}: each reviewed language override needs {", ".join(required)}')
        if (len(str(row['source_sha256'])) != 64 or len(str(row['native_extraction_sha256'])) != 64 or
                type(row['page_number']) is not int or row['page_number'] < 1):
            raise ValueError(f'{path}: language override needs SHA-256 values and a positive physical page')
        key = (row['source_id'], row['source_sha256'], row['page_number'], row['native_extraction_sha256'])
        if key in rows:
            raise ValueError(f'{path}: duplicate exact language override for {key[0]} page {key[2]}')
        rows[key] = row
    return rows


def _apply_page_language(row, source_id, source_sha256, declared_language, overrides):
    candidate = str(row.get('language_candidate') or '')
    evidence = row.setdefault('evidence', {})
    extraction_sha256 = evidence.get('native_extraction_sha256')
    key = (source_id, source_sha256, row.get('page_number'), extraction_sha256)
    override = overrides.get(key) if extraction_sha256 else None
    declared = str(declared_language or '')
    if override:
        reviewed = str(override['observed_page_language'])
        row.update(language=reviewed, language_candidate=candidate, language_reviewed=reviewed,
                   language_declared=declared, language_status='reviewed')
        evidence['language_review'] = {'observed_page_language': reviewed,
                                       'registry_language': override.get('registry_language'),
                                       'heuristic_candidate': override.get('heuristic_candidate'),
                                       'notes': override.get('notes'),
                                       'override_entry_sha256': hashlib.sha256(_json(override).encode()).hexdigest()}
    elif declared:
        row.update(language=declared, language_candidate=candidate, language_reviewed='',
                   language_declared=declared, language_status='declared')
    else:
        row.update(language='', language_candidate=candidate, language_reviewed='',
                   language_declared='', language_status='candidate' if candidate else 'undetermined')
    nearby = [item for override_key, item in overrides.items()
              if override_key[0] == source_id and override_key[2] == row.get('page_number')]
    if nearby and not override:
        evidence['language_review'] = {'status': 'not_applied',
                                       'reason': 'source digest or extraction digest did not match the page'}


def _read_native_payload(path, source_id, source_sha256, page_range, expected_payload_sha256=None,
                         page_status=None):
    if not path or not Path(path).is_file():
        return {}
    first, last = page_range
    rows = {}
    raw_payload = Path(path).read_bytes()
    actual_payload_sha256 = hashlib.sha256(raw_payload).hexdigest()
    if expected_payload_sha256 and actual_payload_sha256 != expected_payload_sha256:
        raise ValueError(f'{source_id}: native payload SHA-256 differs from its receipt')
    with io.StringIO(raw_payload.decode('utf-8')) as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            page = row.get('page_number')
            evidence = row.get('evidence') or {}
            if type(page) is not int or page < 1:
                raise ValueError(f'{path} line {line_number}: page_number must be a positive physical page')
            if evidence.get('source_sha256') != source_sha256:
                raise ValueError(f'{source_id} physical page {page}: payload source SHA-256 differs')
            if first <= page <= last:
                if page in rows:
                    raise ValueError(f'{source_id} physical page {page}: duplicate native payload row')
                content = row.get('content', row.get('text', ''))
                if not isinstance(content, str):
                    raise ValueError(f'{source_id} physical page {page}: payload content must be text')
                content_sha256 = hashlib.sha256(content.encode('utf-8')).hexdigest()
                status = row.get('text_status', 'native_text_candidate')
                if status not in TEXT_STATES:
                    raise ValueError(f'{source_id} physical page {page}: unsupported payload status {status!r}')
                raw_extraction_sha256 = evidence.get('native_extraction_sha256')
                if raw_extraction_sha256 != content_sha256:
                    supplied_state = page_status[page - 1] if page_status else None
                    intentionally_unindexed = (not content and status == supplied_state and
                                               status in {'short_text_review', 'no_native_text', 'decode_review'} and
                                               bool(expected_payload_sha256) and
                                               isinstance(raw_extraction_sha256, str) and
                                               len(raw_extraction_sha256) == 64)
                    if not intentionally_unindexed:
                        raise ValueError(f'{source_id} physical page {page}: native extraction digest differs from UTF-8 content')
                    evidence = {**evidence, 'payload_content_sha256': content_sha256,
                                'payload_content_omitted': True,
                                'native_extraction_sha256': raw_extraction_sha256}
                rows[page] = {'locator': f'PDF physical page {page}', 'page_number': page,
                              'content': content, 'language': row.get('language', ''),
                              'language_candidate': row.get('language_candidate') or row.get('language', ''),
                              'text_status': status, 'ocr_status': row.get('ocr_status', 'pending'),
                              'evidence': {**evidence, 'payload_locator': row.get('locator'),
                                           'payload_status': status,
                                           'payload_sha256': actual_payload_sha256}}
    return rows


def _range_page_text(source_path, first, last, pdftotext, seconds=1200):
    """The text of a page range. seconds: the time limit of pdftotext, and 0 sets no limit."""
    output = subprocess.run([pdftotext, '-layout', '-f', str(first), '-l', str(last), str(source_path), '-'],
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=seconds or None)
    if output.returncode:
        raise RuntimeError(output.stderr.strip()[:300] or 'pdftotext returned an error for the selected range')
    pages = output.stdout.split('\f')
    if len(pages) == last - first + 2 and not pages[-1].strip():
        pages.pop()
    if len(pages) != last - first + 1:
        raise RuntimeError(f'pdftotext returned {len(pages)} page segments for {last - first + 1} selected pages')
    return {page: pages[page - first].strip() for page in range(first, last + 1)}


def _single_page_text(source_path, page, pdftotext, seconds=300):
    """The text of one page. seconds: the time limit of pdftotext, and 0 sets no limit."""
    output = subprocess.run([pdftotext, '-layout', '-f', str(page), '-l', str(page), str(source_path), '-'],
                            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=seconds or None)
    if output.returncode:
        raise RuntimeError(output.stderr.strip()[:300] or f'pdftotext failed on physical page {page}')
    return output.stdout.strip()


def _pdf_records(source_path, page_range, language='', page_status=None, payload_path=None,
                 source_id=None, source_sha256=None, language_overrides=None,
                 expected_payload_sha256=None, seconds=300):
    pdfinfo = shutil.which('pdfinfo')
    pdftotext = shutil.which('pdftotext')
    if not pdfinfo or not pdftotext:
        raise RuntimeError('PDF text extraction requires existing pdfinfo and pdftotext commands')
    info = subprocess.run([pdfinfo, str(source_path)], capture_output=True, text=True, timeout=seconds or None)
    match = re.search(r'^Pages:\s+(\d+)\s*$', info.stdout, re.MULTILINE)
    if info.returncode or not match:
        raise RuntimeError('pdfinfo could not read the PDF page count')
    first, last = page_range
    total = int(match.group(1))
    if last > total:
        raise ValueError(f'PDF page range ends at {last}, after physical page count {total}')
    page_status = page_status or []
    payloads = _read_native_payload(payload_path, source_id, source_sha256, (first, last),
                                    expected_payload_sha256, page_status)
    missing = [page for page in range(first, last + 1) if page not in payloads]
    texts, range_error = {}, None
    if missing:
        # One range invocation supplies all missing pages; per-page calls recover a failed range only.
        try:
            first_missing, last_missing = min(missing), max(missing)
            texts.update(_range_page_text(source_path, first_missing, last_missing, pdftotext))
        except (OSError, subprocess.TimeoutExpired, RuntimeError) as error:
            range_error = f'{type(error).__name__}: {error}'
            for page in missing:
                try:
                    texts[page] = _single_page_text(source_path, page, pdftotext)
                except (OSError, subprocess.TimeoutExpired, RuntimeError) as page_error:
                    texts[page] = None
                    texts[f'{page}:error'] = f'{type(page_error).__name__}: {page_error}'
    rows = []
    for page in range(first, last + 1):
        supplied_state = page_status[page - 1] if page_status else None
        if supplied_state is not None and supplied_state not in TEXT_STATES:
            raise ValueError(f'page {page}: unsupported supplied text status {supplied_state!r}')
        if page in payloads:
            row = payloads[page]
            if supplied_state is not None:
                row['text_status'] = supplied_state
                row['evidence']['page_inventory_status'] = supplied_state
            row['language_candidate'] = row.get('language_candidate') or row.get('language', '')
            row['language'] = row.get('language') or language
            if row['text_status'] == 'native_text_verified' and not _verified_evidence(row['evidence']):
                raise ValueError(f'page {page}: verified payload status has no review evidence')
            _apply_page_language(row, source_id, source_sha256, language, language_overrides or {})
            rows.append(row)
            continue
        text = texts.get(page)
        if text is None:
            rows.append({'locator': f'PDF physical page {page}', 'page_number': page, 'content': '',
                         'language': language, 'text_status': 'decode_review', 'ocr_status': 'pending',
                         'discovery_status': 'partial',
                         'evidence': {'method': 'pdftotext -layout', 'physical_page': page,
                                      'range_error': range_error, 'error': texts.get(f'{page}:error')}})
            continue
        state = supplied_state or ('native_text_candidate' if text else 'no_native_text')
        if state == 'native_text_verified':
            raise ValueError(f'page {page}: page-status inventory cannot certify native text')
        native_sha = hashlib.sha256(text.encode('utf-8')).hexdigest()
        rows.append({'locator': f'PDF physical page {page}', 'page_number': page,
                     'content': text, 'language': language, 'text_status': state,
                     'ocr_status': 'pending',
                     'evidence': {'method': 'pdftotext -layout', 'physical_page': page,
                                  'page_count': total, 'classification': 'text output presence only',
                                  'source_sha256': source_sha256,
                                  'native_extraction_sha256': native_sha,
                                  'page_inventory_status': state,
                                  'text_status_discrepancy': bool(text) != (state != 'no_native_text')}})
        _apply_page_language(rows[-1], source_id, source_sha256, language, language_overrides or {})
    return rows, {'selected': [first, last], 'total_pages': total,
                  'payload_pages': sorted(payloads), 'fallback_pages': missing}


def _parse_pages(value):
    match = re.fullmatch(r'\s*(\d+)\s*-\s*(\d+)\s*', str(value or ''))
    if not match:
        raise ValueError('PDF page range must use inclusive START-END physical page numbers')
    first, last = map(int, match.groups())
    if first < 1 or last < first:
        raise ValueError('PDF page range must start at 1 or later and end at or after its start')
    return first, last


def table_shape(path):
    """Return the shape of a text file that holds a data table, or '' for reading text.

    The lines of a table have the same count of one separator (at least two), or the same length without a separator.
    """
    with open(path, 'rb') as file:
        data = file.read(TABLE_BYTES)
        if file.read(1):        # the last line can be a part of a line
            data = data[:data.rfind(b'\n') + 1]
    lines = [line for line in data.splitlines() if line.strip()]
    if len(lines) < TABLE_LINES:
        return ''
    for separator, name in ((b'\t', 'a tab'), (b'|', '"|"'), (b';', '";"')):
        count, share = Counter(line.count(separator) for line in lines).most_common(1)[0]
        if count >= 2 and share >= TABLE_SHARE * len(lines):
            return f'{len(lines):,} lines read, with {count + 1} columns, separated by {name}'
    # Two lengths of a table without separators differ when a text has characters of several bytes.
    width, share = Counter(map(len, lines)).most_common(1)[0]
    if width >= TABLE_WIDTH and share >= TABLE_SHARE * len(lines):
        return f'{len(lines):,} lines read, with {width} bytes each'
    return ''


def page_parts(text, limit=PAGE_TEXT):
    """Yield the parts of a text, each with at most limit characters, cut after a line, else after a space."""
    start = 0
    while len(text) - start > limit:
        cut = max(text.rfind('\n', start, start + limit), -1) + 1
        if cut <= start:
            cut = text.rfind(' ', start, start + limit) + 1
        if cut <= start:
            cut = start + limit
        yield text[start:cut]
        start = cut
    yield text[start:]


CODE_MEMBER_SUFFIXES = {'.py', '.js', '.ts', '.tsx', '.sh', '.bash', '.sql',
                        '.go', '.rs', '.c', '.cpp', '.h', '.java'}


def _code_member_records(path, proof):
    """Project-extractor output is a discovery observation, with no executable or ontology authority."""
    from project_extract import extract

    member = proof.get('member_path')
    if not member or Path(member).suffix.lower() not in CODE_MEMBER_SUFFIXES:
        return []
    parts = member.split('/')
    if any(part in ('', '.', '..') for part in parts) or any(c in member for c in '\\\r\n'):
        raise ValueError('repository member path must be a relative POSIX path')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != proof['member_sha256']:
        raise ValueError('repository member changed during extraction')
    revision = proof.get('commit')
    provenance = dict(proof, repository_revision=revision, source_sha256=proof['member_sha256'])
    rows = []

    def add(kind, observation, *, gap=False):
        location = observation['location']
        first, stop = location['start_byte'], location['end_byte']
        if not 0 <= first <= stop <= len(data):
            raise ValueError(f'{member}: source-code offset lies outside the pinned member')
        line = f"{member}:{location['start_line']}-{location['end_line']}"
        identity = hashlib.sha256(_json([kind, location, observation.get('key'),
                                        observation.get('reason')]).encode()).hexdigest()
        if gap:
            content = observation['reason']
        else:
            try:
                content = data[first:stop].decode('utf-8')
            except UnicodeDecodeError:
                add('code-gap', dict(observation, reason='typed span is not UTF-8'), gap=True)
                return
        rows.append(dict(locator=f'{line}, {kind} {identity}', row_locator=line, content=content,
                         text_status='metadata_only' if gap else 'extracted_text',
                         discovery_status='partial' if gap else 'ready',
                         evidence=dict(provenance, type=kind, observation=observation)))

    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?', revision):
        add('code-gap', dict(reason='typed source-code intake requires a pinned repository commit',
                             location=dict(path=member, start_line=1, end_line=1, start_byte=0, end_byte=0)), gap=True)
        return rows
    result = extract(member, data)
    provenance.update(language=result['language'], parser=result['parser'], parser_version=result['parser_version'])
    for row in result['records']:
        if row['kind'] in {'code-definition', 'python-definition', 'python-import'}:
            kind = 'code-import' if row['kind'] == 'python-import' else 'code-declaration'
            add(kind, row)
            if kind == 'code-import':
                add('code-gap', dict(row, reason='Python import target has no verified source resolution'), gap=True)
    for row in result['links']:
        if row['relation'] == 'imports':
            add('code-import', row)
            add('code-gap', dict(row, reason='relative import target has no verified source resolution'), gap=True)
    for row in result['gaps']:
        if row['reason'] == 'module import has no local resolved file':
            add('code-import', row)
        add('code-gap', row, gap=True)
    return rows


def _extract_records(entry, source_list, batch, source_kind):
    """Reuse the installed extraction pipeline for text and structured sources; images stay metadata-only."""
    if source_kind == 'image':
        return None, {'method': 'metadata-only', 'ocr_status': 'pending'}
    batch.mkdir(parents=True, exist_ok=True)
    one_list = batch / 'input-source.jsonl'
    one_entry = dict(entry)
    source_path = acquire.entry_path(source_list, entry).resolve(strict=True)
    if source_path.suffix.lower() == '.rst':
        import text_passages
        data = source_path.read_bytes()
        evidence = {'method': 'text_passages.markup_parts', 'source_sha256': hashlib.sha256(data).hexdigest()}
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            return [], {**evidence, 'status': 'partial', 'reason': 'RST source is not UTF-8'}
        if '\x00' in text:
            return [], {**evidence, 'status': 'partial', 'reason': 'binary data in RST source'}
        sections = text_passages.numbered(entry['id'], text_passages.markup_parts(text, 'rst'))
        if not sections:
            return [], {**evidence, 'status': 'partial', 'reason': 'no RST text passage'}
        rows = []
        for section in sections:
            parts = list(page_parts(section['text']))
            for n, part in enumerate(parts, 1):
                rows.append(dict(locator=f"RST {section['ordinal']}, part {n}: {section['locator']}",
                                 content=part, text_status='extracted_text', ocr_status='not_applicable',
                                 language=entry.get('language', ''),
                                 evidence=dict(evidence, heading=section['locator'], part=n, parts=len(parts),
                                               passage_id=section['passage_id'], span_sha256=section['sha256'])))
        return rows, evidence
    # Read source-code members as data only. Preserve the archive identity supplied by the register.
    if source_path.suffix.lower() in ({'.yaml', '.yml', '.example', '.toml', '.ini', '.lock', '.cfg'} | CODE_MEMBER_SUFFIXES) or (
            not source_path.suffix and any(key in entry for key in ('archive_member', 'archive_path', 'member_path',
                                                                   'archive_sha256', 'archive'))):
        data = source_path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        member = entry.get('member_path') or entry.get('archive_member') or entry.get('member') or source_path.name
        evidence = {'method': 'utf8-lines', 'source_sha256': digest, 'member_path': member,
                    **{k: entry[k] for k in ('archive', 'archive_sha256', 'member_sha256', 'tag', 'commit',
                                              'repository_tag', 'repository_commit') if k in entry}}
        if entry.get('member_sha256') and entry['member_sha256'] != digest:
            raise ValueError('archive member digest differs from its bytes')
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            return [], {**evidence, 'status': 'partial', 'reason': 'member is not UTF-8'}
        if '\x00' in text or not text.strip():
            return [], {**evidence, 'status': 'partial', 'reason': 'binary or empty member'}
        return [{'locator': f'{member}:{number}', 'row_locator': f'{member}:{number}',
                 'content': line, 'text_status': 'extracted_text', 'evidence': evidence}
                for number, line in enumerate(text.splitlines(), 1) if line.strip()], evidence
    # The key "data_table": false of the source list says that the file is reading text.
    if (entry.get('data_table') is not False and source_path.suffix.lower() in {'.txt', '.text', '.dat', '.tab', '.tabs'}
            and (shape := table_shape(source_path))):
        return None, {'method': 'table-shape', 'status': 'partial', 'source_sha256': _digest(source_path),
                      'reason': f'this file is a data table ({shape}), so it gives no text page; load its rows with '
                                'kb/table_import.py, or set "data_table": false in its line of the source list when it '
                                'is reading text'}
    one_entry['path'] = str(source_path)
    one_entry.pop('extraction', None)
    _atomic_write(one_list, _json(one_entry) + '\n')
    out = batch / 'extraction'
    try:
        import extract
        import passages
        extract.main(one_list, out)
        manifest = extract.read_manifest(out)
        extracted = next((item for item in manifest.get('files', []) if item.get('id') == entry['id']), None)
        if extracted is None:
            reason = manifest.get('not_read', {}).get(str(entry['id'])) or 'source extraction produced no manifest entry'
            evidence = dict(method='kb/extract.py', status='partial', reason=reason)
            if source_path.suffix.lower() not in {'.html', '.htm'} or not reason.startswith('conversion failed:'):
                return None, evidence
            data = source_path.read_bytes()
            evidence.update(method='passages.normalize_html', source_sha256=hashlib.sha256(data).hexdigest(),
                            primary='kb/extract.py', parser='html.parser.HTMLParser')
            try:
                source = data.decode('utf-8-sig')
            except UnicodeDecodeError:
                return None, dict(evidence, recovery='Review source encoding before extracting HTML text.')
            parser = passages.BodyText()
            text, _ = passages.normalize_html(source, parser=parser)
            evidence.update(html_lang=parser.language, text_sha256=hashlib.sha256(text.encode()).hexdigest())
            if not text.strip():
                return None, dict(evidence, recovery='Inspect the saved HTML for static body text.')
            rows = [dict(locator=f'HTML body, part {n}', content=part,
                         language_candidate=parser.language, discovery_status='partial',
                         text_status='extracted_text', ocr_status='not_applicable',
                         evidence=dict(evidence, span_sha256=hashlib.sha256(part.encode()).hexdigest()))
                    for n, part in enumerate(page_parts(text), 1)]
            return rows, evidence
        evidence = {'method': 'kb/extract.py', 'extraction_class': extracted.get('class'),
                    'source_sha256': extracted.get('source_sha256')}
        if extracted.get('rows'):
            rows_path = out / extracted['rows']
            evidence['rows_sha256'] = extracted.get('rows_sha256')
            page_rows = []
            for row in _read_jsonl(rows_path):
                columns = row.get('columns', [])
                text = ' '.join(f'{name}: {value}' for name, value in columns)
                table = row.get('table', '')
                locator = str(row.get('locator') or f'{table} row')
                page_rows.append({'locator': locator, 'row_locator': locator, 'content':
                                  ' '.join(part for part in (table, locator, text) if part),
                                  'language': entry.get('language', ''), 'text_status': 'extracted_text',
                                  'ocr_status': 'not_applicable', 'evidence': evidence})
            return page_rows, evidence
        if extracted.get('docling'):
            from load_sources import cut_text
            docling_path = out / extracted['docling']
            digest, _, _, spans, normalized = cut_text(docling_path)
            evidence['docling_sha256'] = digest
            if source_path.suffix.lower() in {'.html', '.htm'}:
                parser = passages.BodyText()
                with source_path.open(encoding='utf-8-sig', errors='replace') as stream:
                    while chunk := stream.read(4096):
                        parser.feed(chunk)
                        if parser.language or parser.parts:
                            break
                evidence.update(parser='Docling', html_lang=parser.language,
                                text_sha256=hashlib.sha256(normalized.encode()).hexdigest())
            page_rows = []
            for span in spans:
                page = span.get('page')
                locator = f'PDF physical page {page}' if source_kind == 'pdf' and type(page) is int else span['locator']
                content = normalized[span['start']:span['end']]
                # A physical page stays one record.
                parts = [content] if type(page) is int else list(page_parts(content))
                for number, part in enumerate(parts, 1):
                    place = {'part': number, 'parts': len(parts)} if len(parts) > 1 else {}
                    page_rows.append({'locator': f'{locator}, part {number}' if place else locator,
                                      'page_number': page if type(page) is int else None,
                                      'content': part, 'language': evidence.get('html_lang', entry.get('language', '')),
                                      'text_status': 'native_text_candidate' if source_kind == 'pdf' else 'extracted_text',
                                      'ocr_status': 'pending' if source_kind == 'pdf' else 'not_applicable',
                                      'evidence': {**evidence, 'span_sha256': span['span_sha256'], **place}})
            return page_rows, evidence
        return None, {**evidence, 'status': 'partial',
                      'reason': extracted.get('class_reason') or 'source reader produced metadata without searchable text'}
    except Exception as error:
        return None, {'method': 'kb/extract.py', 'status': 'partial',
                      'reason': f'{type(error).__name__}: {error}'}


def _read_native_payload_receipts(path):
    if not path:
        return {}
    receipts = {}
    for row in _read_jsonl(path):
        source_id, digest = row.get('source_id'), row.get('payload_sha256')
        if not source_id or not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError(f'{path}: each payload receipt needs source_id and payload_sha256')
        if source_id in receipts:
            raise ValueError(f'{path}: duplicate payload receipt for {source_id}')
        receipts[source_id] = row
    return receipts


def prepare_many(source_list, out, *, limit=100, offset=0, source_kinds=None,
                 pdf_pages=None, page_statuses=None, native_page_payloads=None,
                 native_page_receipts=None,
                 language_overrides=None, resume=False):
    """Prepare one bounded, resumable selection from a source list; appended unrelated rows do not invalidate it."""
    source_list = Path(source_list).resolve(strict=True)
    out = Path(out).absolute()
    if not 1 <= limit <= 1000 or offset < 0:
        raise ValueError('limit must be 1..1000 and offset must be nonnegative')
    manifest_path = out / 'discovery-selection.json'
    if resume:
        if not manifest_path.is_file():
            raise ValueError('resume requires an existing discovery-selection.json')
        selection = json.loads(manifest_path.read_text(encoding='utf-8'))
        _verify_resume_rows(source_list, selection)
        items = selection['items']
    else:
        if manifest_path.exists():
            raise ValueError('selection already exists; use --resume or choose another output directory')
        rows = _read_register(source_list)
        items, conflicts = _register_selection(rows, offset, limit, set(source_kinds or []))
        _bind_archive_parents(rows, items)
        selection = {'schema': 'engineering-skills-discovery-selection/1', 'source_list': str(source_list),
                     'offset': offset, 'limit': limit, 'source_kinds': sorted(source_kinds or []),
                     'items': items, 'conflicts': conflicts, 'prepared': {}}
        out.mkdir(parents=True, exist_ok=True)
        _atomic_write(manifest_path, _json(selection) + '\n')
    results = []
    page_inventory = _read_page_statuses(page_statuses)
    payload_receipts = _read_native_payload_receipts(native_page_receipts)
    language_review = _read_language_overrides(language_overrides)
    for item in items:
        entry, source_id, kind = item['entry'], str(item['entry']['id']), item['source_kind']
        name = hashlib.sha256((source_id + '\0' + item['edition_id']).encode()).hexdigest()[:24]
        batch = out / 'sources' / name
        page_file = None
        source_digest = None
        extraction = None
        source_path = acquire.entry_path(source_list, entry).resolve(strict=False)
        try:
            generated_evidence = {'source_entry_sha256': item['entry_sha256'],
                                  'source_id': source_id, 'edition_label_missing': not bool(entry.get('edition'))}
            if item.get('unresolved_aliases'):
                generated_evidence['unresolved_aliases'] = item['unresolved_aliases']
            if item.get('inventory_status'):
                generated_evidence['inventory_status'] = item['inventory_status']
                generated_evidence['inventory_register_rows'] = entry.get('inventory_register_rows')
            is_failed = entry.get('status') == acquire.INVALID_SOURCE or item.get('inventory_status') == 'excluded_response'
            if not source_path.is_file() and not is_failed:
                is_failed = True
                generated_evidence['reason'] = 'registered source file is missing'
            if is_failed:
                page_rows, coverage = None, None
                status, source_text_status, source_ocr_status = 'failed', 'metadata_only', 'pending'
                generated_evidence.setdefault('reason', entry.get('reason') or 'invalid acquisition response')
            elif kind == 'pdf' and pdf_pages:
                first, last = _parse_pages(pdf_pages)
                if last - first + 1 > 100:
                    raise ValueError('one PDF selection may contain at most 100 physical pages')
                source_digest = _digest(source_path)
                if entry.get('sha256') and entry['sha256'] != source_digest:
                    raise ValueError('registered source SHA-256 differs from source bytes')
                coverage_row = page_inventory.get(source_id)
                page_states = None
                if coverage_row:
                    expected = entry.get('sha256')
                    if coverage_row.get('registered_sha256') != expected:
                        raise ValueError('page-status SHA-256 differs from selected source edition')
                    if last > len(coverage_row['page_states']):
                        raise ValueError('PDF page range exceeds supplied page-status coverage')
                    page_states = coverage_row['page_states']
                    generated_evidence['page_status_inventory'] = {
                        'registered_sha256': coverage_row.get('registered_sha256'),
                        'expected_physical_pages': coverage_row.get('expected_physical_pages'),
                        'returned_pages': coverage_row.get('returned_pages'),
                        'status': coverage_row.get('status'),
                        'diagnostic_count': coverage_row.get('diagnostic_count'),
                        'seconds': coverage_row.get('seconds')}
                payload_path = None
                expected_payload_sha256 = None
                if native_page_payloads and re.fullmatch(r'[A-Za-z0-9._:-]{1,180}', source_id):
                    candidate = Path(native_page_payloads) / f'{source_id}.jsonl'
                    if candidate.is_symlink():
                        raise ValueError(f'{source_id}: native page payload must not be a symbolic link')
                    if candidate.is_file():
                        payload_path = candidate
                        receipt = payload_receipts.get(source_id)
                        expected_payload_sha256 = receipt.get('payload_sha256') if receipt else None
                        if receipt and receipt.get('source_sha256') != source_digest:
                            raise ValueError(f'{source_id}: native payload receipt source digest differs')
                        if receipt:
                            generated_evidence['native_page_payload'] = {
                                'sha256': expected_payload_sha256,
                                'receipt_sha256': hashlib.sha256(_json(receipt).encode('utf-8')).hexdigest(),
                                'receipt_status': receipt.get('status')}
                        else:
                            generated_evidence['native_page_payload'] = {'sha256': _digest(candidate)}
                page_rows, coverage = _pdf_records(source_path, (first, last), entry.get('language', ''),
                                                   page_states, payload_path, source_id, source_digest,
                                                   language_review, expected_payload_sha256)
                page_file = batch / 'generated-pages.jsonl'
                batch.mkdir(parents=True, exist_ok=True)
                _atomic_write(page_file, ''.join(_json(row) + '\n' for row in page_rows))
                generated_evidence.update({'pdf_coverage': coverage, 'extractor': 'pdftotext -layout'})
                status = 'partial' if any(r.get('discovery_status') == 'partial' for r in page_rows) else 'ready'
                source_text_status = ('extracted_text' if any(r.get('content') for r in page_rows)
                                      else 'no_native_text')
                source_ocr_status = 'pending'
            elif kind == 'pdf':
                page_rows = None
                status, source_text_status, source_ocr_status = 'ready', 'metadata_only', 'pending'
                generated_evidence['reason'] = 'PDF extraction needs an explicit bounded --pdf-pages range'
            elif kind in {'image', 'metadata'}:
                page_rows, extraction = None, {'method': 'metadata-only',
                                                'ocr_status': 'pending' if kind == 'image' else 'not_applicable'}
                generated_evidence['extraction'] = extraction
                status, source_text_status = 'ready', 'metadata_only'
                source_ocr_status = 'pending' if kind == 'image' else 'not_applicable'
            else:
                page_rows, extraction = _extract_records(entry, source_list, batch, kind)
                if any(entry.get(key) for key in ('archive', 'archive_sha256', 'member', 'member_path',
                                                   'archive_member', 'member_sha256', 'archive_member_sha256')):
                    digest = extraction.get('source_sha256') or _digest(source_path)
                    proof = _member_evidence(item, digest)
                    extraction = _merge_evidence(extraction, proof)
                    for row in page_rows or ():
                        row['evidence'] = _merge_evidence(row.get('evidence', {}), proof)
                    typed = _code_member_records(source_path, proof)
                    if typed:
                        page_rows = [*(page_rows or ()), *typed]
                        if any(row['discovery_status'] == 'partial' for row in typed):
                            extraction['status'] = 'partial'
                generated_evidence.update({'extraction': extraction})
                status = 'partial' if extraction.get('status') == 'partial' else 'ready'
                source_text_status = ('extracted_text' if any(r.get('text_status') != 'metadata_only' and r.get('content', '').strip()
                                             for r in page_rows or ())
                                      else 'metadata_only')
                source_ocr_status = 'pending' if kind in {'image', 'pdf'} else 'not_applicable'
                if page_rows:
                    page_file = batch / 'generated-pages.jsonl'
                    batch.mkdir(parents=True, exist_ok=True)
                    _atomic_write(page_file, ''.join(_json(row) + '\n' for row in page_rows))
            result = prepare_batch(source_list, source_id, batch, edition_id=item['edition_id'],
                                   page_records=page_file, source_kind=kind, text_status=source_text_status,
                                   ocr_status=source_ocr_status, evidence=generated_evidence,
                                   discovery_status=status, _entry=entry,
                                   _entry_sha256=item['entry_sha256'],
                                   _source_sha256=(source_digest if kind == 'pdf' and pdf_pages else
                                                   (extraction.get('source_sha256') if kind not in {'pdf','image','metadata'}
                                                    and extraction else None)))
            if page_file:
                page_file.unlink(missing_ok=True)
            item_status = result['status']
            item_result = {**result, 'selection_status': item_status}
        except Exception as error:
            item_result = {'source_id': source_id, 'edition_id': item['edition_id'],
                           'selection_status': 'failed', 'reason': f'{type(error).__name__}: {error}'}
        selection.setdefault('prepared', {})[item['entry_sha256']] = item_result
        results.append(item_result)
        _atomic_write(manifest_path, _json(selection) + '\n')
    return {'selection': str(manifest_path), 'selected': len(items),
            'prepared': sum(row.get('selection_status') == 'prepared' for row in results),
            'failed': sum(row.get('selection_status') == 'failed' for row in results),
            'conflicts': selection.get('conflicts', []), 'items': results}


def _read_jsonl(path):
    if path is None:
        return []
    result = []
    with Path(path).open(encoding='utf-8') as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError(f'{path} line {number}: expected a JSON object')
                result.append(value)
    return result


def _atomic_write(path, text):
    path = Path(path)
    temp = path.with_name('.' + path.name + '.tmp')
    temp.write_text(text, encoding='utf-8')
    os.replace(temp, path)


IMAGE_FORMATS = frozenset({'jpg', 'jpeg', 'png', 'tif', 'tiff', 'bmp', 'webp', 'gif', 'svg'})


def registered_kind(entry, inventory_status=None):
    """Classify the registered asset, including an image embedded in a parent file."""
    return _source_kind(entry.get('path') or '', entry.get('media_type'),
                        inventory_status or entry.get('inventory_status'),
                        asset_type=entry.get('asset_type'), file_format=entry.get('file_format'))


def _source_kind(path, media_type=None, inventory_status=None, *, asset_type=None, file_format=None):
    if inventory_status == 'catalogue_reference_only':
        return 'metadata'
    asset = str(asset_type or '').strip().lower()
    if asset in {'image', 'pdf'}:
        return asset
    mime = str(media_type or '').partition(';')[0].strip().lower()
    if mime.startswith('image/'):
        return 'image'
    if mime == 'application/pdf':
        return 'pdf'
    fmt = str(file_format or '').strip().lower().lstrip('.')
    if fmt in IMAGE_FORMATS:
        return 'image'
    if fmt == 'pdf':
        return 'pdf'
    raw_path = str(path)
    suffix = Path(raw_path).suffix.lower()
    if suffix == '.part':
        suffix = Path(raw_path[:-5]).suffix.lower()
    if suffix == '.pdf':
        return 'pdf'
    if suffix[1:] in IMAGE_FORMATS:
        return 'image'
    if suffix in {'.csv', '.tsv', '.xlsx', '.xls', '.parquet', '.tabs', '.xml', '.json', '.sqlite', '.sqlite3', '.db'}:
        return 'structured'
    return 'text'


def _install_schema(db):
    has_records = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_record'").fetchone()
    has_fts = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='discovery_fts'").fetchone()
    rebuild = not has_fts
    if has_records and 'ngram_text' not in {row[1] for row in db.execute('PRAGMA table_info(discovery_record)')}:
        for trigger in ('discovery_record_ai', 'discovery_record_ad', 'discovery_record_au'):
            db.execute(f'DROP TRIGGER IF EXISTS {trigger}')
        db.execute('DROP TABLE IF EXISTS discovery_fts')
        db.execute("ALTER TABLE discovery_record ADD COLUMN ngram_text TEXT NOT NULL DEFAULT ''")
        for rowid, title, metadata_text, content in db.execute(
                'SELECT rowid,title,metadata_text,content FROM discovery_record').fetchall():
            db.execute('UPDATE discovery_record SET ngram_text=? WHERE rowid=?',
                       (_ngram_text(' '.join((title, metadata_text, content))), rowid))
        rebuild = True
    if has_records and 'source_title' not in {row[1] for row in db.execute('PRAGMA table_info(discovery_record)')}:
        db.execute("ALTER TABLE discovery_record ADD COLUMN source_title TEXT NOT NULL DEFAULT ''")
    if has_records:
        present = {row[1] for row in db.execute('PRAGMA table_info(discovery_record)')}
        for column, default in (('language_candidate', "''"), ('language_reviewed', "''"),
                                ('language_declared', "''"), ('language_status', "'undetermined'")):
            if column not in present:
                db.execute(f'ALTER TABLE discovery_record ADD COLUMN {column} TEXT NOT NULL DEFAULT {default}')
    db.executescript(SCHEMA.read_text(encoding='utf-8'))
    if rebuild and db.execute('SELECT EXISTS(SELECT 1 FROM discovery_record)').fetchone()[0]:
        db.execute("INSERT INTO discovery_fts(discovery_fts) VALUES('rebuild')")


def _prepare_import(db, db_path):
    """Register the as-of function before DDL when the target schema has dependent views."""
    has_as_of_views = db.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='view' AND instr(lower(sql),'as_of_date') > 0 LIMIT 1"
    ).fetchone()
    if has_as_of_views:
        import ontology
        import passages

        checks_path = passages.kb_checks(db_path)
        try:
            ontology.use_as_of(db, passages.checks_as_of(checks_path))
        except ValueError as error:
            detail = str(error)
            raise ValueError(detail if str(checks_path) in detail else f'{checks_path}: {detail}') from error
    db.execute('PRAGMA foreign_keys=ON')
    _install_schema(db)


def _allow_failed_metadata(db):
    """Upgrade a legacy NOT NULL digest only on the first failed-source import.

    Keep rowids so the external-content index remains valid. Preserve installed indexes
    and triggers. The caller encloses the migration and failed metadata in one transaction.
    """
    if not any(row[1] == 'source_sha256' and row[3] for row in db.execute('PRAGMA table_info(discovery_record)')):
        return
    # SQLite can cascade DROP TABLE to dependent rows. Refuse an unknown dependency.
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if db.execute("SELECT 1 FROM pragma_foreign_key_list(?) WHERE \"table\"='discovery_record' COLLATE NOCASE",
                      (name,)).fetchone():
            raise ValueError(f'cannot migrate discovery_record while {name} references its rows')
    definitions = list(db.execute("SELECT sql FROM sqlite_master WHERE tbl_name='discovery_record' "
                                  "AND type IN ('trigger','index') AND sql IS NOT NULL"))
    schema = SCHEMA.read_text(encoding='utf-8')
    start = schema.index('CREATE TABLE IF NOT EXISTS discovery_record (')
    ddl = schema[start:schema.index(';', start)].replace('IF NOT EXISTS discovery_record', 'discovery_record_upgrade')
    db.execute(ddl)
    new = [r[1] for r in db.execute('PRAGMA table_info(discovery_record_upgrade)')]
    if set(new) != {r[1] for r in db.execute('PRAGMA table_info(discovery_record)')}:
        raise ValueError('unexpected discovery columns, cannot migrate source evidence')
    columns = ','.join(new)
    db.execute(f'INSERT INTO discovery_record_upgrade(rowid,{columns}) SELECT rowid,{columns} FROM discovery_record')
    db.execute('DROP TABLE discovery_record')
    db.execute('ALTER TABLE discovery_record_upgrade RENAME TO discovery_record')
    for (sql,) in definitions:
        db.execute(sql)
    db.execute("INSERT INTO discovery_fts(discovery_fts,rank) VALUES('integrity-check',1)")


def _removal_dependencies(db, pair):
    """Count matching foreign keys outside the discovery tables that the command owns."""
    def quoted(name):
        return '"' + name.replace('"', '""') + '"'

    joins = {}
    primary = {"discovery_source": ("source_id", "edition_id"), "discovery_record": ("discovery_id",)}
    for table, ident, seq, target, from_col, to_col in db.execute(
        """SELECT m.name, f.id, f.seq, lower(f."table"), f."from", f."to"
           FROM sqlite_master AS m JOIN pragma_foreign_key_list(m.name) AS f
           WHERE m.type='table' AND lower(m.name) NOT IN ('discovery_source', 'discovery_record')
             AND lower(f."table") IN ('discovery_source', 'discovery_record')
           ORDER BY m.name, f.id, f.seq"""
    ):
        if to_col is None and not 0 <= seq < len(primary[target]):
            raise ValueError("unsupported dependency key on discovery table")
        field = to_col or primary[target][seq]
        joins.setdefault((table, ident, target), []).append(f"parent.{quoted(field)} = +child.{quoted(from_col)}")
    dependencies = []
    for (table, ident, target), keys in joins.items():
        count, = db.execute(
            f"SELECT count(*) FROM {quoted(table)} AS child WHERE EXISTS "
            f"(SELECT 1 FROM {quoted(target)} AS parent WHERE parent.source_id=? AND parent.edition_id=? "
            f"AND {' AND '.join(keys)})", pair
        ).fetchone()
        if count:
            dependencies.append(dict(table=table, foreign_key=ident, target=target, rows=count))
    return dependencies


def remove_source(db_path, source_id, edition_id, *, confirm=None):
    """Preview an exact edition. A writer must present the preview fingerprint."""
    path = Path(db_path).resolve(strict=True)
    if not source_id.strip() or not edition_id.strip():
        raise ValueError('removal requires exact source and edition identifiers')
    mode = 'ro' if confirm is None else 'rw'
    from contextlib import ExitStack
    with ExitStack() as stack:
        if confirm is not None:
            require_writer(path)     # before the lock file
            fd = os.open(str(path) + '.source-batch.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            require_writer(path)     # a change of the writer holds the same lock
        db = stack.enter_context(closing(sqlite3.connect(f'{path.as_uri()}?mode={mode}', uri=True, timeout=lock_wait())))
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN' if confirm is None else 'BEGIN IMMEDIATE')
        where = 'WHERE source_id=? AND edition_id=?'
        pair = (source_id, edition_id)
        source = db.execute('SELECT * FROM discovery_source ' + where, pair).fetchone()
        digest = hashlib.sha256(_json([str(path), pair, source]).encode())
        count = 0
        kinds = Counter()
        aliases = set()
        records = []
        used_terms = set()
        unreadable_alias_records = 0
        cursor = db.execute('SELECT * FROM discovery_record ' + where + ' ORDER BY discovery_id', pair)
        columns = [item[0] for item in cursor.description]
        for row in cursor:
            digest.update(_json(row).encode())
            record = dict(zip(columns, row))
            kinds[record["kind"]] += 1
            detail = {key: record[key] for key in ("discovery_id", "locator", "page_number", "row_locator")}
            detail["reviewed_aliases"] = None
            records.append(detail)
            try:
                evidence = json.loads(record["evidence_json"])
                review = evidence.get("reviewed_aliases", []) if isinstance(evidence, dict) else None
                if not isinstance(review, list) or not all(isinstance(item, dict)
                                                           and isinstance(item.get("equivalent"), str) for item in review):
                    raise ValueError("invalid reviewed aliases")
                aliases.update(alias["equivalent"] for alias in review)
                detail["reviewed_aliases"] = review
                used_terms.update(a["written"] for a in review if isinstance(a.get("written"), str))
            except (TypeError, ValueError, RecursionError):
                unreadable_alias_records += 1
            count += 1
        dependents = _removal_dependencies(db, pair)
        if dependents:
            digest.update(_json(dependents).encode())
        result = dict(source_id=source_id, edition_id=edition_id, source_rows=int(source is not None),
                      record_rows=count, preview=digest.hexdigest(), removed=0,
                      affected_indexes=["discovery_fts"] if count else [],
                      records=records, used_terms=sorted(used_terms),
                      record_kinds=dict(kinds), reviewed_search_aliases=sorted(aliases),
                      unreadable_alias_records=unreadable_alias_records, dependent_tables=dependents)
        if confirm is None:
            return dict(result, outcome='preview')
        if not source and count == 0:
            return dict(result, outcome='already_absent')
        if confirm != result['preview']:
            raise ValueError('removal preview is stale or names another target')
        if dependents:
            raise ValueError('selected edition has dependent rows outside discovery')
        if db.execute('DELETE FROM discovery_source ' + where, pair).rowcount != 1 or db.execute(
                'SELECT 1 FROM discovery_source ' + where, pair).fetchone():
            raise ValueError('selected source row was not removed')
        if db.execute('SELECT 1 FROM discovery_record ' + where, pair).fetchone():
            raise ValueError('dependent discovery records remain')
        if db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('removal violates foreign keys')
        db.execute("INSERT INTO discovery_fts(discovery_fts,rank) VALUES('integrity-check',1)")
        db.commit()
        return dict(result, outcome='removed', removed=count)


def _validated_batch(root):
    root = Path(root).resolve(strict=True)
    manifest = json.loads((root / 'discovery-batch.json').read_text(encoding='utf-8'))
    if manifest.get('schema') != 'engineering-skills-discovery-batch/1':
        raise ValueError('unsupported discovery batch schema')
    rows_path = root / 'discovery-records.jsonl'
    row_bytes = rows_path.read_bytes()
    if hashlib.sha256(row_bytes).hexdigest() != manifest.get('records_sha256'):
        raise ValueError('discovery record JSONL digest differs from batch manifest')
    rows = [json.loads(line) for line in row_bytes.decode('utf-8').split('\n') if line.strip()]
    if len(rows) != manifest.get('record_count'):
        raise ValueError('discovery record count differs from batch manifest')
    if any(row.get('source_id') != manifest['source_id'] or row.get('edition_id') != manifest['edition_id'] or
           row.get('source_sha256') != manifest['source_sha256'] for row in rows):
        raise ValueError('discovery records do not match source identity and digest')
    for row in rows:
        if row.get('evidence', {}).get('reviewed_aliases'):
            labels = _aliases(row.get('content', ''), row['evidence'])
            if labels != row.get('metadata_text'):
                raise ValueError('reviewed alias index differs from its stored spelling')
        if row.get('discovery_id') != _stable_id(row['source_id'], row['edition_id'], row['locator']):
            raise ValueError('discovery ID differs from source, edition and locator')
    return manifest, rows


def _validated_ocr_completion(root):
    """Validate an OCR or reviewer-transcription completion folder without opening the KB database."""
    from docling_core.types.doc import DoclingDocument

    root = Path(root).resolve(strict=True)
    path = root / 'ocr-completion.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError('OCR completion folder needs a regular ocr-completion.json')
    try:
        result = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f'OCR completion JSON is invalid: {error}') from error
    required = {'schema', 'status', 'source_id', 'edition_id', 'source_sha256', 'discovery_id', 'locator',
                'page_number', 'expected_record_sha256', 'method', 'language_candidate', 'text_status',
                'ocr_status', 'content', 'content_sha256', 'page_payload_sha256', 'image_sha256', 'model',
                'image_file', 'docling_file', 'docling_sha256', 'raw_file', 'raw_sha256',
                'completion_payload_sha256'}
    if not isinstance(result, dict) or result.get('schema') != 'engineering-skills-discovery-ocr-completion/1':
        raise ValueError('unsupported OCR completion schema')
    missing = required - set(result)
    if missing:
        raise ValueError('OCR completion misses keys: ' + ', '.join(sorted(missing)))
    expected_hash = hashlib.sha256(_json({key: value for key, value in result.items()
                                          if key != 'completion_payload_sha256'}).encode('utf-8')).hexdigest()
    if result['completion_payload_sha256'] != expected_hash:
        raise ValueError('OCR completion payload digest differs')
    if result['method'] not in {'offline_ocr', 'agent_transcription'}:
        raise ValueError('unsupported OCR completion method')
    if result['status'] not in {'candidate', 'pending'}:
        raise ValueError('unsupported OCR completion state')
    if result['text_status'] not in TEXT_STATES or result['ocr_status'] not in OCR_STATES:
        raise ValueError('unsupported OCR completion text or OCR status')
    if (type(result['page_number']) is not int or result['page_number'] < 1 or
            result['locator'] != f"PDF physical page {result['page_number']}"):
        raise ValueError('OCR completion physical page locator is invalid')
    for key in ('source_sha256', 'expected_record_sha256', 'content_sha256', 'page_payload_sha256',
                'docling_sha256', 'raw_sha256'):
        value = result[key]
        if not isinstance(value, str) or len(value) != 64 or any(char not in '0123456789abcdef' for char in value):
            raise ValueError(f'OCR completion {key} is not a lowercase SHA-256 digest')
    if not isinstance(result['content'], str):
        raise ValueError('OCR completion content must be text')
    if result['content_sha256'] != hashlib.sha256(result['content'].encode('utf-8')).hexdigest():
        raise ValueError('OCR completion text digest differs')
    if result['status'] == 'candidate':
        if not result['content'].strip() or result['text_status'] != 'ocr_candidate' or result['ocr_status'] != 'complete':
            raise ValueError('candidate OCR completion needs nonempty text and candidate/complete states')
        if result['language_candidate'] not in {'ja', 'fr', 'en'}:
            raise ValueError('candidate OCR completion language is unsupported')
    elif result['content'] or result['ocr_status'] != 'pending':
        raise ValueError('blank OCR completion must retain an empty pending page')
    if not isinstance(result['model'], dict):
        raise ValueError('OCR model provenance must be an object')
    if result['method'] == 'offline_ocr':
        if not result['image_sha256'] or result['image_sha256'] != result['page_payload_sha256']:
            raise ValueError('offline OCR completion needs the rendered page digest')
        if result['status'] == 'candidate' and not all(
                result['model'].get(key) for key in ('id', 'detector_sha256', 'recognizer_sha256')):
            raise ValueError('offline OCR candidate needs model and weight digests')
    elif result['image_sha256'] is not None or result['model']:
        raise ValueError('agent transcription cannot claim an OCR image or model')

    def batch_file(name, digest, label):
        if not isinstance(name, str) or not name:
            raise ValueError(f'OCR {label} file locator is invalid')
        original_path = root / name
        file_path = original_path.resolve(strict=True)
        if original_path.is_symlink() or not file_path.is_relative_to(root) or not file_path.is_file():
            raise ValueError(f'OCR {label} file must stay inside the completion folder')
        if hashlib.sha256(file_path.read_bytes()).hexdigest() != digest:
            raise ValueError(f'OCR {label} file digest differs')
        return file_path

    raw_path = batch_file(result['raw_file'], result['raw_sha256'], 'raw evidence')
    docling_path = batch_file(result['docling_file'], result['docling_sha256'], 'DoclingDocument')
    if result['method'] == 'offline_ocr':
        batch_file(result['image_file'], result['image_sha256'], 'rendered page image')
    elif result['image_file'] is not None:
        raise ValueError('agent transcription cannot name an OCR image file')
    try:
        document = DoclingDocument.model_validate_json(docling_path.read_text(encoding='utf-8'))
    except Exception as error:
        raise ValueError(f'OCR DoclingDocument validation failed: {error}') from error
    if document.name != result['source_id']:
        raise ValueError('OCR DoclingDocument source ID differs')
    if document.origin.binary_hash != int(result['source_sha256'][:16], 16):
        raise ValueError('OCR DoclingDocument source digest differs')
    if result['page_number'] not in document.pages:
        raise ValueError('OCR DoclingDocument omits the physical source page')
    text_items = []
    for item in document.texts:
        if not item.prov or item.prov[0].page_no != result['page_number']:
            raise ValueError('OCR DoclingDocument text provenance has another physical page')
        meta = item.meta.model_dump(mode='json', exclude_none=True) if item.meta else {}
        if meta.get('pdf__method') != result['method']:
            raise ValueError('OCR DoclingDocument method provenance differs')
        if meta.get('pdf__source_sha256') != result['source_sha256']:
            raise ValueError('OCR DoclingDocument source provenance differs')
        text_items.append(item.text)
    document_text = '\n'.join(text_items)
    if document_text != result['content']:
        raise ValueError('OCR completion text differs from DoclingDocument text items')
    if result['status'] == 'pending' and document.texts:
        raise ValueError('blank OCR completion DoclingDocument contains text')
    return result


def _record_snapshot(row):
    fields = ('discovery_id', 'source_id', 'edition_id', 'source_sha256', 'locator', 'page_number', 'content',
              'text_status', 'ocr_status', 'evidence_json', 'language', 'language_candidate', 'language_reviewed',
              'language_declared', 'language_status')
    values = {field: row[field] for field in fields}
    return hashlib.sha256(_json(values).encode('utf-8')).hexdigest()


def _import_ocr_completion(db, result):
    """Apply one exact pending-to-candidate transition; discovery FTS triggers update in this transaction."""
    db.row_factory = sqlite3.Row
    db.execute('BEGIN IMMEDIATE')
    try:
        prior = db.execute('SELECT * FROM discovery_record WHERE discovery_id=?',
                           (result['discovery_id'],)).fetchone()
        if prior is None:
            raise ValueError('OCR completion discovery page does not exist')
        if (prior['source_id'], prior['edition_id'], prior['source_sha256'], prior['locator'], prior['page_number']) != (
                result['source_id'], result['edition_id'], result['source_sha256'], result['locator'],
                result['page_number']):
            raise ValueError('OCR completion source or physical page identity differs')
        prior_evidence = json.loads(prior['evidence_json'])
        old_completion = prior_evidence.get('ocr_completion', {})
        if (result['status'] == 'candidate' and
                old_completion.get('completion_payload_sha256') == result['completion_payload_sha256'] and
                prior['content'] == result['content'] and prior['text_status'] == 'ocr_candidate' and
                prior['ocr_status'] == 'complete' and
                prior['language_candidate'] == result['language_candidate']):
            db.commit()
            return {'discovery_id': result['discovery_id'], 'index': 'ready', 'outcome': 'complete',
                    'text_status': 'ocr_candidate', 'ocr_status': 'complete', 'retry': True}
        if result['status'] == 'pending':
            if _record_snapshot(prior) != result['expected_record_sha256']:
                raise ValueError('blank OCR result is stale against the current discovery page evidence')
            if prior['ocr_status'] != 'pending' or prior['content'].strip():
                raise ValueError('blank OCR result requires an empty pending discovery page')
            db.commit()
            return {'discovery_id': result['discovery_id'], 'index': 'pending', 'outcome': 'pending',
                    'text_status': prior['text_status'], 'ocr_status': prior['ocr_status'], 'retry': False}
        if _record_snapshot(prior) != result['expected_record_sha256']:
            raise ValueError('OCR completion is stale against the current discovery page evidence')
        if prior['ocr_status'] != 'pending' or prior['content'].strip() or prior['text_status'] not in {
                'metadata_only', 'no_native_text', 'ocr_pending', 'ocr_failed'}:
            raise ValueError('OCR completion requires an empty pending discovery page')
        prior_evidence['ocr_completion'] = {
            'method': result['method'], 'language_candidate': result['language_candidate'],
            'page_payload_sha256': result['page_payload_sha256'],
            'image_sha256': result['image_sha256'], 'raw_sha256': result['raw_sha256'],
            'docling_sha256': result['docling_sha256'],
            'completion_payload_sha256': result['completion_payload_sha256'],
            'model': result['model']}
        language_status = prior['language_status']
        if language_status in {'undetermined', 'candidate'}:
            language_status = 'candidate'
        db.execute('''UPDATE discovery_record SET content=?,ngram_text=?,text_status='ocr_candidate',
                      ocr_status='complete',language_candidate=?,language_status=?,evidence_json=?
                      WHERE discovery_id=?''', (result['content'], _ngram_text(result['content']),
                      result['language_candidate'], language_status, _json(prior_evidence), result['discovery_id']))
        page_states = dict(db.execute('''SELECT ocr_status,count(*) FROM discovery_record
                                         WHERE source_id=? AND edition_id=? AND page_number IS NOT NULL
                                         GROUP BY ocr_status''', (result['source_id'], result['edition_id'])).fetchall())
        source_ocr_status = ('pending' if page_states.get('pending', 0) else
                             'failed' if page_states.get('failed', 0) else 'complete')
        source_text_status = db.execute('''SELECT text_status FROM discovery_source
                                           WHERE source_id=? AND edition_id=? AND source_sha256=?''',
                                        (result['source_id'], result['edition_id'],
                                         result['source_sha256'])).fetchone()
        if source_text_status is None:
            raise ValueError('OCR completion source row does not match the page identity')
        source_text_status = source_text_status[0]
        if source_text_status in {'metadata_only', 'no_native_text', 'ocr_pending', 'ocr_failed'}:
            source_text_status = 'ocr_candidate'
        db.execute('''UPDATE discovery_source SET text_status=?,ocr_status=?,updated_at=?
                      WHERE source_id=? AND edition_id=? AND source_sha256=?''',
                   (source_text_status, source_ocr_status, datetime.now(timezone.utc).isoformat(),
                    result['source_id'], result['edition_id'], result['source_sha256']))
        if db.execute('SELECT changes()').fetchone()[0] != 1:
            raise ValueError('OCR completion source row does not match the page identity')
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {'discovery_id': result['discovery_id'], 'index': 'ready', 'outcome': 'complete',
            'text_status': 'ocr_candidate', 'ocr_status': 'complete', 'retry': False}


def _import_validated_batch(db, manifest, rows):
    db.execute('BEGIN IMMEDIATE')
    try:
        now = datetime.now(timezone.utc).isoformat()
        if manifest['discovery_status'] == 'failed':
            if manifest['source_sha256'] is not None or any(
                    row.get('content') or row.get('discovery_status') != 'failed' or
                    row.get('text_status') != 'metadata_only' for row in rows):
                raise ValueError('failed acquisitions permit only metadata without a source digest')
            _allow_failed_metadata(db)
        metadata = _json(manifest.get('metadata', {}))
        source_evidence = manifest.get('evidence', {})
        pdf_coverage = source_evidence.get('pdf_coverage', {}) if isinstance(source_evidence, dict) else {}
        selected_pages = pdf_coverage.get('selected') if isinstance(pdf_coverage, dict) else None
        total_pages = pdf_coverage.get('total_pages') if isinstance(pdf_coverage, dict) else None
        if (isinstance(selected_pages, list) and len(selected_pages) == 2 and
                all(type(page) is int and page >= 1 for page in selected_pages) and
                selected_pages[1] >= selected_pages[0] and
                type(total_pages) is int and total_pages >= selected_pages[1]):
            source_evidence = dict(source_evidence)
            source_evidence['last_import_window'] = {
                'first_physical_page': selected_pages[0],
                'last_physical_page': selected_pages[1],
                'total_physical_pages': total_pages,
            }
            source_evidence['cumulative_coverage_authority'] = {
                'record_table': 'discovery_record',
                'page_field': 'page_number',
                'scope': 'all imported physical page records for this source edition',
            }
        prior_source = db.execute(
            'SELECT evidence_json,metadata_json,text_status,source_sha256,discovery_status,source_kind,ocr_status '
            'FROM discovery_source WHERE source_id=? AND edition_id=?',
            (manifest['source_id'], manifest['edition_id'])).fetchone()
        source_text_status = manifest['text_status']
        title = manifest.get('metadata', {}).get('title', '')
        digest, status = manifest['source_sha256'], manifest['discovery_status']
        kind, ocr = manifest['source_kind'], manifest['ocr_status']
        if digest is None and status != 'failed':
            raise ValueError('only failed acquisitions may omit the source digest')
        if prior_source:
            previous_digest = prior_source[3]
            if previous_digest is not None and digest is not None and previous_digest != digest:
                raise ValueError('source ID and edition already name another digest; register another edition')
            if previous_digest is None and prior_source[4] != 'failed' and digest is not None:
                raise ValueError('cannot replace a non-failed source with unknown digest')
            previous, source_evidence = _archive_identity(json.loads(prior_source[0]), source_evidence, manifest)
            source_evidence = _merge_source_evidence(previous, source_evidence, digest)
            old, new = json.loads(prior_source[1]), json.loads(metadata)
            if previous_digest is None or digest is None:
                # The verified registration takes precedence. Preserve failed metadata independently.
                if old != new:
                    attempt = old if previous_digest is None else new
                    source_evidence = _merge_evidence(source_evidence, {'failed_registrations': [attempt]})
                metadata = _json({**new, **old} if previous_digest is not None else {**old, **new})
                if previous_digest is not None:
                    digest, status, kind, ocr = prior_source[3:]
            else:
                metadata = _json(_merge_evidence(old, new, 'metadata'))
            title = json.loads(metadata).get('title', '')
            if source_text_status == 'metadata_only':
                source_text_status = prior_source[2]
        evidence = _json(source_evidence)
        values = (manifest['source_id'], manifest['edition_id'], digest, kind, title, metadata,
                  status, source_text_status, ocr, evidence, now)
        db.execute('''INSERT INTO discovery_source VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(source_id,edition_id) DO UPDATE SET
                source_sha256=excluded.source_sha256,source_kind=excluded.source_kind,
                title=excluded.title,metadata_json=excluded.metadata_json,
                discovery_status=excluded.discovery_status,text_status=excluded.text_status,
                ocr_status=excluded.ocr_status,evidence_json=excluded.evidence_json,updated_at=excluded.updated_at''', values)
        for row in rows:
            prior = db.execute('SELECT source_sha256,locator,content,text_status,evidence_json FROM discovery_record '
                                   'WHERE discovery_id=?', (row['discovery_id'],)).fetchone()
            if prior and row['locator'] != 'source metadata':
                prior_evidence = json.loads(prior[4])
                incoming = row.get('evidence', {})
                pins = {'archive', 'archive_sha256', 'member_sha256', 'member_path', 'tag', 'commit'}
                if (row['source_sha256'] and incoming.get('member_sha256') == row['source_sha256']
                        and incoming.get('member_path')
                        and prior_evidence.keys() - pins == incoming.keys() - pins):
                    merged = _merge_evidence(prior_evidence, incoming)
                    row = dict(row, evidence=merged)
                    prior = (*prior[:4], _json(merged))
                if 'reviewed_aliases' in row.get('evidence', {}) or 'reviewed_aliases' in prior_evidence:
                    merged = _merge_evidence(prior_evidence, row.get('evidence', {}))
                    labels = _aliases(row['content'], merged)
                    row = dict(row, evidence=merged, metadata_text=labels,
                               ngram_text=_ngram_text(row['content'] + ' ' + labels))
                    prior = (*prior[:4], _json(merged))
            row_values = (row['discovery_id'], row['source_id'], row['edition_id'], row['source_sha256'],
                              row['kind'], row['source_kind'], row['locator'], row['page_number'], row['row_locator'],
                              row['language'], row['language_candidate'], row['language_reviewed'],
                              row['language_declared'], row['language_status'],
                              row['title'], row.get('source_title', row['title']),
                              row['metadata_text'], row['content'], row['ngram_text'],
                              row['discovery_status'], row['text_status'], row['ocr_status'],
                              _json(row.get('evidence', {})), now)
            if prior and (prior[0] != row['source_sha256'] or prior[1] != row['locator'] or
                              prior[2] != row['content'] or prior[3] != row['text_status'] or
                              prior[4] != _json(row.get('evidence', {}))):
                raise ValueError(f"stable discovery record {row['discovery_id']} conflicts with stored evidence")
            db.execute('''INSERT INTO discovery_record VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(discovery_id) DO UPDATE SET
                    language=excluded.language,language_candidate=excluded.language_candidate,
                    language_reviewed=excluded.language_reviewed,language_declared=excluded.language_declared,
                    language_status=excluded.language_status,title=excluded.title,source_title=excluded.source_title,
                    metadata_text=excluded.metadata_text,ngram_text=excluded.ngram_text,
                    discovery_status=excluded.discovery_status,ocr_status=excluded.ocr_status,
                    evidence_json=excluded.evidence_json''', row_values)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {'source_id': manifest['source_id'], 'edition_id': manifest['edition_id'],
            'records': len(rows), 'index': 'ready', 'outcome': 'complete'}


def import_batch(db_path, batch):
    """Explicit offline, single-writer, atomic import into the canonical database file."""
    db_path = Path(db_path).resolve(strict=True)
    require_writer(db_path)
    batch = Path(batch).resolve(strict=True)
    completion = _validated_ocr_completion(batch) if (batch / 'ocr-completion.json').is_file() else None
    manifest, rows = (None, None) if completion else _validated_batch(batch)
    lock_path = Path(str(db_path) + '.source-batch.lock')
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require_writer(db_path)      # before the schema step, which writes too
        with closing(sqlite3.connect(db_path, timeout=lock_wait())) as db:
            _prepare_import(db, db_path)
            if completion:
                return _import_ocr_completion(db, completion)
            return _import_validated_batch(db, manifest, rows)


def _receipt_issue(db, receipt, manifest, rows):
    key = receipt['source_id'], receipt['edition_id']
    if key != (manifest['source_id'], manifest['edition_id']):
        return 'target_invalid', 'batch identity differs from receipt'
    source = db.execute('SELECT source_sha256 FROM discovery_source WHERE source_id=? AND edition_id=?',
                        key).fetchone()
    if not source:
        return 'target_missing', 'source edition absent'
    if manifest['source_sha256'] is not None and source[0] != manifest['source_sha256']:
        return 'target_invalid', 'source digest differs from batch'
    prior_ids = set(receipt.get('record_ids', ()))
    if prior_ids.difference(row['discovery_id'] for row in rows):
        return 'target_invalid', 'new batch omits previously imported records'
    for row in rows:
        if prior_ids and row['discovery_id'] not in prior_ids:
            continue
        stored = db.execute('SELECT source_sha256,locator,content,text_status FROM discovery_record '
                            'WHERE discovery_id=? AND source_id=? AND edition_id=?',
                            (row['discovery_id'], *key)).fetchone()
        if not stored:
            return 'target_missing', 'record absent: ' + row['discovery_id']
        if (stored[:2] != (row['source_sha256'], row['locator']) or
                (stored[2] != row['content'] and stored[3] != 'ocr_candidate')):
            return 'target_invalid', 'record differs: ' + row['discovery_id']
    return None


def import_many(db_path, selection_path, *, limit=100, restore_missing=False):
    path = Path(selection_path).resolve(strict=True)
    fd = os.open(str(path) + '.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return _import_selection(db_path, path, limit=limit, restore_missing=restore_missing)
    finally:
        os.close(fd)


def _import_selection(db_path, selection_path, *, limit=100, restore_missing=False):
    """Import up to ``limit`` prepared sources, once under the canonical source-batch lock."""
    if type(limit) is not int or not 1 <= limit <= 1000:
        raise ValueError('import limit must be from 1 to 1000')
    db_path = Path(db_path).resolve(strict=True)
    require_writer(db_path)
    selection_path = Path(selection_path).resolve(strict=True)
    selection = json.loads(selection_path.read_text(encoding='utf-8'))
    if selection.get('schema') != 'engineering-skills-discovery-selection/1':
        raise ValueError('unsupported discovery selection schema')
    for item in selection.get('items', []):
        # A standalone index can use opaque keys and only an ID. Full register rows must match.
        if 'source_list' in selection or set(item.get('entry', {})) != {'id'}:
            _checked_selection_digest(item)
    prepared = selection.get('prepared', {})
    candidates = [(item, prepared.get(item['entry_sha256'], {})) for item in selection.get('items', [])]
    results, attempted = [], 0
    lock_path = Path(str(db_path) + '.source-batch.lock')
    with lock_path.open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require_writer(db_path)      # one refusal of the command, not one failure for each source
        meta = db_path.stat()
        target = hashlib.sha256(_json([str(db_path), meta.st_dev, meta.st_ino]).encode()).hexdigest()
        # Detect a new file at the same destination without sharing receipts across different paths.
        path_key = hashlib.sha256(str(db_path).encode()).hexdigest()
        paths = selection.setdefault('target_paths', {})
        targets = selection.setdefault('imports_by_target', {})
        imported = targets.setdefault(target, dict(targets.get(paths.get(path_key), {})))
        paths[path_key] = target
        with closing(sqlite3.connect(db_path, timeout=lock_wait())) as db:
            _prepare_import(db, db_path)
            for item, result in candidates:
                if result.get('selection_status') != 'prepared':
                    continue
                key = item['entry_sha256']
                receipt = imported.get(key, {})
                completed = receipt.get('selection_status') == 'imported'
                if not completed and attempted >= limit:
                    continue
                try:
                    batch_sha = _digest(Path(result['batch']) / 'discovery-batch.json')
                    manifest, rows = _validated_batch(result['batch'])
                    if (manifest['source_id'] != item['entry']['id'] or manifest['edition_id'] != item['edition_id']
                            or ('source_list' in selection and manifest['source_entry_sha256'] != key)):
                        raise ValueError('batch differs from selected source identity')
                    if completed:
                        problem = _receipt_issue(db, receipt, manifest, rows)
                        if problem and not (restore_missing and problem[0] == 'target_missing'):
                            results.append(dict(receipt, selection_status=problem[0], reason=problem[1]))
                            continue
                        if not problem and receipt.get('batch_sha256') == batch_sha:
                            continue
                    if attempted >= limit:
                        continue
                    output = _import_validated_batch(db, manifest, rows)
                    output.update(selection_status='imported', batch_sha256=batch_sha,
                                  record_ids=[row['discovery_id'] for row in rows])
                except Exception as error:
                    output = {'source_id': item['entry']['id'], 'edition_id': item['edition_id'],
                              'selection_status': 'failed',
                              'reason': f'{type(error).__name__}: {error}'}
                attempted += 1
                if not completed or output['selection_status'] == 'imported':
                    imported[key] = output
                selection['imported'] = imported
                results.append(output)
                _atomic_write(selection_path, _json(selection) + '\n')
    return {'selection': str(selection_path), 'attempted': attempted,
            'imported': sum(row['selection_status'] == 'imported' for row in results),
            'failed': sum(row['selection_status'] == 'failed' for row in results),
            'target_missing': sum(row['selection_status'] == 'target_missing' for row in results),
            'target_invalid': sum(row['selection_status'] == 'target_invalid' for row in results),
            'items': results}


# A word inside a run of UNSPACED_SCRIPT matches only through ngram_text.
WORD_COLUMNS = '{title metadata_text content}'
BM25 = 'bm25(discovery_fts,8.0,2.0,1.0,0.2,0.0,0.0)'
# One full-text match holds this count of added forms. Further forms get their own match.
ADDED_FORMS = 40
# Result tiers. A tier number divided by 4 is the lower bound of the score of its rows.
# A contents or index page has a quarter of that score, so it follows each other row.
EXACT_TIER, TYPED_TIER, FORM_TIER, SUBSTRING_TIER, QUESTION_TIER = 4, 3, 2, 1, 0
# The word rule of a page, beside its tier.
RECORD_RULE, TYPED_RULE, FORM_RULE, SUBJECT_RULE, PART_RULE, ANY_RULE = (
    'record or source ID', 'typed text', 'other written form', 'subject words together', 'part of a word', 'any subject word')
ANY_BEGINNING_RULE = 'beginning of any subject word'
# A search with fewer rows than QUESTION_ROWS adds every row with any subject word of the question. Another search names
# the words in subject_words_omitted when a row holds only some of them.
QUESTION_ROWS = 10
# A longer query first looks for a page with this number of its first words.
LONG_QUERY_WORDS = 32
EXCERPT_WINDOW = 400

LEADER = re.compile(r'(?:[.\u2024\uff0e\u30fb\u00b7_][ \u00a0]?){5,}|\u2026{2,}')
END_NUMBER = re.compile(r'(?<![^\s.\u2026\u00b7])(\d{1,4}|[ivxlc]{1,7})$', re.I)
GAP_NUMBER = re.compile(r'(?<=\s\s)(?:\d{1,4}|[ivxlc]{1,7})$', re.I)
INDEX_ENTRY = re.compile(r'(?<=\w),[ ]\d{1,4}(?:[-\u2013]\d{1,4})?(?:,[ ]\d{1,4}(?:[-\u2013]\d{1,4})?)*'
                         r',?(?=[ ]{2,}|\s*$)', re.M)
CONTENTS_HEADING = re.compile(
    r'(?:[\divx.]+\s+)?(?:table of contents|(?:brief |detailed )?contents|list of (?:figures|tables)|figures|tables|sommaire|'
    r'table des mati[e\u00e8]res|inhalt|inhaltsverzeichnis|inhalts\u00fcbersicht|abbildungsverzeichnis|tabellenverzeichnis|'
    r'[i\u00ed]ndice(?: (?:general|geral|de contenidos?))?|contenidos?|tabla de contenidos?|sum[a\u00e1]rio|conte[u\u00fa]do|'
    r'sommario|inhoud|inhoudsopgave|spis tre[s\u015b]ci|obsah|sis[a\u00e4]llys|\u0441\u043e\u0434\u0435\u0440\u0436\u0430\u043d\u0438\u0435|'
    r'\u043e\u0433\u043b\u0430\u0432\u043b\u0435\u043d\u0438\u0435|\u76ee\s*\u6b21|\u76ee\s*\u5f55)', re.I)
INDEX_HEADING = re.compile(r'(?:subject |author |general )?index|stichwortverzeichnis|sachregister|'
                           r'[i\u00ed]ndice (?:remissivo|alfab[e\u00e9]tico|anal[i\u00ed]tico)|\u7d22\s*\u5f15', re.I)


def listing_role(content):
    """Return 'contents' for a contents page, 'index' for an index page and '' for other text.

    Marks of a contents page: lines with dot leaders, lines that end in an ascending page number, and a contents
    heading above short lines. Mark of an index page: entries that end in page numbers after a comma.
    """
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if not lines:
        return ''
    heading = next((line for line in lines[:8] if CONTENTS_HEADING.fullmatch(line.rstrip(' :'))), None)
    index_heading = any(INDEX_HEADING.fullmatch(re.sub(r'^\d+\s+|[\W\d]+$', '', line)) for line in lines[:4])
    leaders = sum(bool(LEADER.search(line)) for line in lines)
    if leaders >= 3 and leaders >= 0.3 * len(lines) or heading and leaders and leaders >= 0.2 * len(lines):
        return 'contents'
    entries = len(INDEX_ENTRY.findall(content))
    if entries >= 15 and entries >= 0.5 * len(lines) or index_heading and entries >= 4:
        return 'index'
    numbered = [line for line in lines if (END_NUMBER if heading else GAP_NUMBER).search(line)
                and any(char.isalpha() for char in line[:-4])]
    values = [int(found.group(1)) for line in numbered if (found := END_NUMBER.search(line)) and found.group(1).isdigit()]
    ascending = sum(a <= b for a, b in zip(values, values[1:]))
    if (len(numbered) >= (3 if heading else 8) and len(numbered) >= (0.3 if heading else 0.6) * len(lines)
            and len(values) > 1 and values[0] < values[-1] and ascending >= 0.85 * (len(values) - 1)):
        return 'contents'
    if heading and len(lines) >= 4:
        long_lines = sum(len(re.sub(r'\s+', ' ', line)) > 90 or line.endswith(('.', ';', '\u3002')) for line in lines)
        if long_lines <= 0.1 * len(lines):
            return 'contents'
    return ''


class _Folds(dict):
    """Cache per code point: the casefold form of the character without diacritics."""
    def __missing__(self, code):
        char = chr(code)
        # The sound mark of a Japanese character changes the word. A diacritic of another script does not.
        if UNSPACED_SCRIPT.match(char):
            value = unicodedata.normalize('NFKC', char).casefold()
        else:
            value = ''.join(part for part in unicodedata.normalize('NFKD', char).casefold()
                            if not unicodedata.combining(part))
        self[code] = value
        return value


FOLDS = _Folds()


class _ByteFolds(dict):
    """The same form for the UTF-8 bytes of a character outside ASCII."""
    def __missing__(self, raw):
        value = self[raw] = FOLDS[ord(raw.decode('utf-8', 'surrogatepass'))].encode('utf-8', 'surrogatepass')
        return value


BYTE_FOLDS = _ByteFolds()
OUTSIDE_ASCII = re.compile(rb'[\xc2-\xf4][\x80-\xbf]+')
FOLD_BYTES = 100_000    # characters; a longer text with few characters outside ASCII takes the form of its bytes


def _fold(text):
    """Return the text in casefold without diacritics."""
    if text.isascii():
        return text.lower()
    if len(text) > FOLD_BYTES:
        raw = text.encode('utf-8', 'surrogatepass')
        if len(raw) < 1.2 * len(text):
            return OUTSIDE_ASCII.sub(lambda match: BYTE_FOLDS[match[0]], raw.lower()).decode('utf-8', 'surrogatepass')
    return text.translate(FOLDS)


def _folded(text):
    """Return the text in casefold without diacritics, and the position in the text of each returned character."""
    folded = _fold(text)
    if text.isascii() or all(len(FOLDS[ord(char)]) == 1 for char in set(text)):
        return folded, range(len(text))
    return folded, [position for position, char in enumerate(text) for _ in FOLDS[ord(char)]]


def _words(text):
    """Return the words of a text as the full-text tokenizer compares them, joined by one space."""
    return ' '.join(re.findall(r'[^\W_]+', _fold(text)))


def _word_pattern(text, *, prefix=False, substring=False):
    """Return a pattern that finds the words of text in folded text, or None for a text without a word."""
    words = _words(text).split()
    if not words:
        return None
    if substring:
        return re.compile(r'[\W_]*'.join(''.join(words)))
    # The pattern starts with the first word itself: re then reads a long text with its search for a fixed text.
    first = words[0] + r'(?<![^\W_]' + words[0] + ')'
    return re.compile(r'[\W_]+'.join([first, *words[1:]]) + ('' if prefix else r'(?![^\W_])'))


def _uppercase_form(form):
    """A short uppercase form (IT, CI, SOLID) needs a comparison with case: the full-text index ignores case."""
    return len(form) <= 6 and form.isascii() and form.isupper()


def _match_query(query):
    """Return the word match and the substring match of a query. The substring match is '' for one character."""
    query = str(query or '').strip()
    if not query:
        return '', ''
    if re.fullmatch(r'disc:[0-9a-f]{64}', query):
        return '"' + query + '"', ''
    # Treat ordinary input as a phrase, and allow only an explicit final * for prefix queries.
    prefix = query.endswith('*') and not query.endswith('**')
    body = query[:-1].strip() if prefix else query
    # The match stands between quotation marks, so a quotation mark of the text becomes a space.
    # SQLite reads the match up to its first NUL character.
    body = body.replace('"', ' ').replace('\0', ' ').strip()
    if not any(char.isalnum() for char in body):
        raise ValueError('query must be plain text with an optional final prefix *')
    ngrams = _ngram_text(body)
    return f'{WORD_COLUMNS} : "{body}"' + ('*' if prefix else ''), f'ngram_text : "{ngrams}"' if ngrams else ''


def form_rows(db):
    """Yield (words, meaning ID) for each written form. The ID is '' for a form without a meaning."""
    last = words = None
    for form_id, written, meaning in db.execute(
            'SELECT f.form_id,f.written_form,mf.meaning_id FROM kb_lexical_form f '
            'LEFT JOIN kb_meaning_form mf ON mf.form_id=f.form_id WHERE f.written_form IS NOT NULL'):
        if (form_id, written) != last:
            last, words = (form_id, written), _words(written)
        if words:
            yield words, meaning or ''


def entity_rows(db):
    """Yield (entity ID, meaning ID) for each meaning."""
    yield from db.execute('SELECT entity_id,meaning_id FROM kb_meaning WHERE entity_id IS NOT NULL AND meaning_id IS NOT NULL '
                          'ORDER BY entity_id,meaning_id')


def _grouped(rows):
    result = {}
    for key, meaning in rows:
        result.setdefault(key, []).append(meaning)
    return result


def _table_values(db, table, key, value, change=str):
    """Return the values of one column for each key: change(text of the other column).

    The table is read one time for each process and each state of the file. A time limit can stop the reading. The rows that
    it gave stay, and the next call for the same state of the file continues after them.
    """
    name, new = f'{table} by {key}', lambda _: {}
    kept = file_value(db, name, new)        # 'complete': the values, 'open': the values and the last row that was read
    if 'complete' in kept:
        return kept['complete']
    # A view and a table without row numbers give no place to continue at.
    numbered = db.execute("SELECT 1 FROM sqlite_schema WHERE name=? AND type='table' AND sql NOT LIKE '%WITHOUT%ROWID%'",
                          (table,)).fetchone()
    number, order = ('rowid', ' ORDER BY rowid') if numbered else ('NULL', '')
    known, last = first = kept.pop('open', None) or ({}, None)      # no other call has this part now
    try:
        for row, text, item in db.execute(f'SELECT {number},{key},{value} FROM {table}'
                                          + (' WHERE rowid>?' if last is not None else '') + order,
                                          () if last is None else (last,)):
            if text is not None and item is not None and (text := change(text)):
                known.setdefault(text, []).append(item)
            last = row
    except sqlite3.OperationalError:
        if last is not None:
            other = kept.get('open')
            if other is None or other[1] < last:
                kept['open'] = known, last
        raise
    if first[1] is not None and file_value(db, name, new) is not kept:
        return _table_values(db, table, key, value, change)     # the file changed between the two parts
    kept['complete'] = known
    return known


def form_meanings(db, keys):
    """Return the meaning IDs of the word sequences that are stored written forms. The ID is '' for a form without a meaning."""
    forms = _table_values(db, 'kb_lexical_form', 'written_form', 'form_id', _words)
    # The table has no index on form_id.
    meanings = _table_values(db, 'kb_meaning_form', 'form_id', 'meaning_id')
    return {key: sorted({meaning for form in forms[key] for meaning in meanings.get(form, ('',))})
            for key in keys if key in forms}


def entity_meanings(db, keys=None):
    """Return the meaning IDs of the entities, or of each entity without keys. The table has no index on entity_id."""
    known = _table_values(db, 'kb_meaning', 'entity_id', 'meaning_id')
    return {key: sorted(known[key]) for key in (known if keys is None else keys) if key in known}


def stored_meanings(db, read, keys):
    """Return the meaning IDs of the keys that are stored. read is form_meanings or entity_meanings.

    The word index holds the same rows with an index on the key. Without them, read(db, keys) uses the source tables.
    """
    from search_index import name_rows
    found = name_rows(db, read.__name__, keys)
    return read(db, keys) if found is None else _grouped(found)


def form_entities(db, query, tables, as_of=None):
    """Return the entity IDs of the meanings that have the query as a written form."""
    wanted = _words(query)
    if not wanted or not {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        return []
    from passages import current_filter
    condition, dates = current_filter(db, as_of) if as_of else ('', ())
    current = ' AND ' + condition if condition else ''
    meanings = sorted(set(stored_meanings(db, form_meanings, [wanted]).get(wanted, ())) - {''})
    return [row[0] for row in db.execute(
        f'SELECT DISTINCT m.entity_id FROM kb_meaning m '
        f'WHERE m.meaning_id IN (SELECT value FROM json_each(?)){current} ORDER BY m.entity_id',
        (json.dumps(meanings), *dates))] if meanings else []


def expand_query(db, query, tables, as_of=None, *, entities=None):
    """Return, per entity, the other written forms of the meanings that have the query as a form.

    The comparison ignores case, diacritics and the characters between words. Each item holds entity_id, label (the
    canonical form) and forms (form, language, form_type). as_of selects the meanings that are current on a date. Without a
    date every meaning counts. A form then shows the validity dates that its meaning and its entity have in common.
    With entities, a list of entity IDs, the reply holds every form of these entities, and query is not in use.
    """
    if entities is None:
        entities = form_entities(db, query, tables, as_of)
        wanted = _words(query)
    else:
        wanted = None
    if not entities or not {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        return []
    from passages import current_filter
    condition, dates = current_filter(db, as_of) if as_of else ('', ())
    period = []
    for alias, table in (('m', 'kb_meaning'), ('e', 'kb_entity')):
        known = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
        period += [f'{alias}.{name}' if name in known and not as_of else 'NULL' for name in ('valid_from', 'valid_until')]
    entity_row = 'LEFT JOIN kb_entity e ON e.entity_id=m.entity_id' if period[2:] != ['NULL', 'NULL'] else ''
    current = ' AND ' + condition if condition else ''
    by_entity = stored_meanings(db, entity_meanings, entities)
    meanings = [meaning for entity in entities for meaning in by_entity.get(entity, ())]
    found = {entity: [] for entity in entities}
    for entity, form, language, form_type, start, end, entity_start, entity_end in db.execute(
            f"""SELECT * FROM (SELECT DISTINCT m.entity_id,f.written_form,f.language,mf.form_type,{','.join(period)} FROM kb_meaning m
                CROSS JOIN kb_meaning_form mf USING(meaning_id) CROSS JOIN kb_lexical_form f USING(form_id) {entity_row}
                WHERE m.meaning_id IN (SELECT value FROM json_each(?)) AND mf.form_type<>'misspelling'{current}) q
                ORDER BY CASE q.form_type WHEN 'canonical' THEN 0 WHEN 'abbreviation' THEN 1 WHEN 'acronym' THEN 1
                         WHEN 'synonym' THEN 2 ELSE 3 END, q.language<>'en', q.written_form, q.language""",
            (json.dumps(meanings), *dates)):
        start = max(filter(None, (start, entity_start)), default=None)
        end = min(filter(None, (end, entity_end)), default=None)
        found[entity].append({'form': form, 'language': language, 'form_type': form_type,
                              **{name: value for name, value in (('valid_from', start), ('valid_until', end)) if value}})
    groups = []
    for entity, forms in found.items():
        seen, added = {} if wanted is None else {wanted: None}, []
        for item in forms:
            words = _words(item['form'])
            if words and words not in seen:
                seen[words] = item
                added.append(item)
            elif words and seen[words] and not {'valid_from', 'valid_until'} & item.keys():
                # Another meaning without dates gives the same form.
                seen[words].pop('valid_from', None), seen[words].pop('valid_until', None)
        if added:
            groups.append({'entity_id': entity, 'label': forms[0]['form'], 'forms': added})
    return groups


# Words of a question that name no subject. They occur on most pages and say nothing about the answer.
QUESTION_WORDS = frozenset("""
a about after all an and any are as at be been before being between both but by can could did do does doing done during
each for from get had has have having how i if in into is it its just like many may me might more most much must my need
no not of off on once one only or our out over should show so some such than that the their them then there these they
this those through to under until up use used using was we were what when where which while who whom whose why will with
within without would you your
ai alors apres au aucun aussi autre aux avant avec avoir c ce cela ces cet cette ceux chaque comme comment d dans de des
donc dont du elle elles en encore entre es est et etait etre eu fait faire faut il ils j je l la le les leur leurs lors
lorsque lui m mais meme mes moins mon n ne nos notre nous on ont ou par parce pas pendant peut peuvent plus plusieurs
pour pourquoi puis qu quand que quel quelle quelles quels qui quoi s sa sans se ses si son sont sous sur t ta te tous
tout toute toutes un une utilise utiliser vers voir vos votre vous y
""".split())
LONG_TEXT = 40      # words; a longer text compares no run that is longer than the longest stored name


def word_runs(db, sequence, table, column):
    """Return the runs of the words, up to the length of the longest name in the column of the table."""
    longest = len(sequence) if len(sequence) <= LONG_TEXT else file_value(db, f'longest name of {table}', lambda db: max(
        (len(_words(name).split()) for name, in db.execute(f'SELECT {column} FROM {table}') if name), default=0))
    return {' '.join(sequence[start:end]) for start in range(len(sequence))
            for end in range(start + 1, min(len(sequence), start + longest) + 1)}


def form_runs(db, query, tables):
    """Return the runs of words of a text that are stored written forms, the longest first and each one time.

    A word in a run of several words gives no shorter run. A run of question words only gives none."""
    sequence = _words(query).split()
    if not sequence or not {'kb_meaning', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        return []
    stored = stored_meanings(db, form_meanings, word_runs(db, sequence, 'kb_lexical_form', 'written_form'))
    runs, taken = [], set()
    for length in sorted({len(run.split()) for run in stored}, reverse=True):
        for start in range(len(sequence) - length + 1):
            run = sequence[start:start + length]
            if ' '.join(run) not in stored or all(word in QUESTION_WORDS for word in run):
                continue
            places = set(range(start, start + length))
            if places & taken:
                continue
            if length > 1:
                taken |= places
            runs.append(' '.join(run))
    return list(dict.fromkeys(runs))


def question_match(db, query, tables, as_of=None):
    """Return a full-text match for any subject word of a question, the subject words and the added written forms.

    A run of words of the question that is a stored written form adds the other forms of the same entity, for example the
    English form of a French term. The match is '' for a text without a subject word.
    """
    sequence = _words(query).split()
    subject = [word for word in dict.fromkeys(sequence) if word not in QUESTION_WORDS]
    if not subject:
        return '', subject, []
    added = [item['form'] for run in form_runs(db, query, tables) for group in expand_query(db, run, tables, as_of)
             for item in group['forms'] if not _uppercase_form(item['form'])]
    forms = []
    for form in added:
        words = _words(form)
        if words and words not in subject and words not in forms:
            forms.append(words)
    return ' OR '.join(f'"{words}"' for words in [*subject, *forms]), subject, forms


def _form_matches(groups):
    """Return the full-text matches for the added forms of the groups, and the uppercase forms."""
    distinct = {}
    for group in groups:
        for item in group['forms']:
            distinct.setdefault(_words(item['form']), item['form'])
    plain, uppercase = [], []
    for form in distinct.values():
        if _uppercase_form(form):
            uppercase.append(form)
            continue
        plain.append(f'{WORD_COLUMNS} : "{_words(form)}"')
        ngrams = _ngram_text(form) if UNSPACED_SCRIPT.search(form) else ''
        if ngrams:
            plain.append(f'ngram_text : "{ngrams}"')
    return [' OR '.join(f'({match})' for match in plain[start:start + ADDED_FORMS])
            for start in range(0, len(plain), ADDED_FORMS)], uppercase


def _form_in(form, text, folded):
    """True when the text holds the form: with case for an uppercase form, as a substring for an unspaced script."""
    if _uppercase_form(form):
        return re.search(r'(?<![^\W_])' + re.escape(form) + r'(?![^\W_])', text) is not None
    if UNSPACED_SCRIPT.search(form):
        pattern = _word_pattern(form, substring=True)
    else:       # the test of the single words needs less time than the pattern in a long text
        pattern = _word_pattern(form) if all(word in folded for word in _words(form).split()) else None
    return pattern is not None and pattern.search(folded) is not None


def _around(content, patterns):
    """Return the text around the match that _excerpt shows of a long text, and True when text stands before it.

    Without a match in a part, the text is the first part. A match of more than PART_OVERLAP characters is not found."""
    patterns, found = [pattern for pattern in patterns if pattern], {}
    for begin in range(0, len(content), EXCERPT_PART - PART_OVERLAP):
        folded, positions = _folded(content[begin:begin + EXCERPT_PART])
        last = begin + EXCERPT_PART >= len(content)
        for place, pattern in enumerate(patterns):
            # The next part and the part before it show a match at the edge with its neighbor characters.
            if place not in found and (match := pattern.search(folded, 1 if begin else 0)) and match.end() and (
                    last or match.end() < len(folded)):
                found[place] = begin + positions[match.start()], begin + positions[match.end() - 1] + 1
        if last or 0 in found:
            break
    if not found:
        return content[:EXCERPT_PART], False
    first, last = found[min(found)]
    space = re.compile(r'\s').search(content, max(0, first - PART_OVERLAP), first) if first > PART_OVERLAP else None
    start = space.end() if space else max(0, first - PART_OVERLAP)
    return content[start:last + PART_OVERLAP], start > 0


def _excerpt(content, patterns):
    """Return the text around the first match of the first pattern that matches, on at most EXCERPT_LIMIT characters."""
    if len(content) <= EXCERPT_LIMIT:
        return content
    before = False
    if len(content) > EXCERPT_PART:
        content, before = _around(content, patterns)
    content = re.sub(r'\s*\n\s*', '\n', re.sub(r'[^\S\n]{2,}', ' ', content)).strip()
    folded, positions = _folded(content)
    found = next((match for pattern in patterns if pattern and (match := pattern.search(folded))), None)
    if found is None or found.end() == 0:
        return content[:EXCERPT_LIMIT]
    first, last = positions[found.start()], positions[found.end() - 1] + 1
    start = max(0, min(first - EXCERPT_WINDOW // 3, len(content) - EXCERPT_WINDOW))
    end = min(len(content), max(start + EXCERPT_WINDOW, min(last, start + EXCERPT_LIMIT)))
    if start:
        space = re.search(r'\s', content[start:first])
        start += space.end() if space else 0
    if end < len(content):
        space = content.rfind(' ', last, end)
        end = space if space > last else end
    return ('\u2026 ' if start or before else '') + content[start:end].strip() + (' \u2026' if end < len(content) else '')


def _score(tier, rank):
    """Return a score above 0 and below 1. A higher tier wins, then the higher BM25 relevance (the lower rank)."""
    return 1.0 if tier == EXACT_TIER else (tier + min(0.999999, max(1e-9, abs(rank) / (1.0 + abs(rank))))) / 4


def _guarded(db, args, deadline, offset, work):
    """Run work(stopped) with the time limit and the cancel event of a request. work returns a value and a state."""
    cancel_event = args.get('_cancel_event')
    cancelled = lambda: cancel_event is not None and cancel_event.is_set()
    stopped = lambda: (deadline is not None and time.monotonic() >= deadline) or cancelled()
    failure = lambda index, reason: (None, {'index': index, 'count': 0, 'has_more': False, 'offset': offset,
                                            'outcome': 'incomplete', 'reason': reason})
    if cancelled():
        return failure('cancelled', 'search cancelled')
    try:
        if deadline is not None or cancel_event is not None:
            db.set_progress_handler(lambda: int(stopped()), 1000)
        value, state = work(stopped)
        return failure('cancelled', 'search cancelled') if cancelled() else (value, state)
    except sqlite3.OperationalError as error:
        reason = str(error)
        if cancelled():
            return failure('cancelled', 'search cancelled')
        if 'interrupted' in reason.lower():
            return failure('deadline-exceeded', 'search deadline reached')
        return failure('unavailable', reason)
    finally:
        if deadline is not None or cancel_event is not None:
            db.set_progress_handler(None, 0)


def _record_filter(args):
    """Return the SQL condition on discovery_record r for the filters of a request, with its values."""
    # The status index answers this filter. The column itself follows the page text in each row.
    filters = ["r.rowid NOT IN (SELECT rowid FROM discovery_record WHERE discovery_status='excluded')"]
    params = []
    for key, column in (('source_id', 'r.source_id'), ('edition_id', 'r.edition_id'),
                        ('kind', 'r.kind'), ('source_kind', 'r.source_kind'),
                        ('discovery_status', 'r.discovery_status'), ('text_status', 'r.text_status')):
        value = args.get(key)
        if value is not None:
            filters.append(f'{column}=?')
            params.append(str(value))
    if args.get('language') is not None:
        from search_index import language_condition
        condition, values = language_condition('lower(r.language)', str(args['language']))
        filters.append(condition)
        params += values
    return ' AND '.join(filters), params


SHARED_DIGESTS = 'SELECT source_sha256 FROM discovery_source WHERE source_sha256 IS NOT NULL GROUP BY source_sha256 HAVING count(DISTINCT source_id)>1'


def _shared_digests(db):
    return {row[0] for row in db.execute(SHARED_DIGESTS)}


def _page_keys(db):
    where, _ = _record_filter({})
    shared = _shared_digests(db)
    return {ident: (rowid, source, (digest, locator) if digest in shared else None)
            for ident, rowid, source, digest, locator in db.execute(
                'SELECT r.discovery_id,r.rowid,r.source_id,r.source_sha256,r.locator FROM discovery_record r '
                f'WHERE {where}')}


def page_keys(db, args):
    """Return, for each record that passes the filters, its row number, its source ID and the key of its copies.

    The key is None for a record without a copy in another source.
    """
    known = file_value(db, 'page_keys', _page_keys)
    where, params = _record_filter(args)
    if not params:
        return known
    return {row[0]: known[row[0]] for row in db.execute(
        f'SELECT r.discovery_id FROM discovery_record r WHERE {where}', params) if row[0] in known}


def match_discoveries(db, args, deadline=None, *, catalog_order=False):
    """Return every matching record in its order, and the state. No count limits the records.

    The value holds rows, a list of (row number, score, discovery ID), and the parts that describe_discoveries needs.
    A contents page keeps its place in rows: page_roles names it, and the caller moves it. The reading of the other written
    forms gets half of the time that is left, so the rows of the typed words stay when it needs more.
    """
    query = str(args.get('query', args.get('term', ''))).strip()

    def work(stopped):
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        if not {'discovery_record', 'discovery_fts'} <= tables:
            return None, {'index': 'missing', 'count': 0, 'has_more': False, 'offset': 0,
                          'outcome': 'unavailable', 'reason': 'discovery index tables are absent'}
        from search_index import ANY_BEGINNING, _fts_groups, word_steps
        words, substring = _match_query(query)
        typed = [word for word in query.split() if re.search(r'[^\W_]', word)]
        first_words = _match_query(' '.join(typed[:LONG_QUERY_WORDS]).rstrip('*')) if len(typed) > LONG_QUERY_WORDS else None
        where, params = _record_filter(args)
        fields = 'r.rowid,r.source_id,r.source_sha256,r.locator,r.discovery_id'

        def matching(match, rank=BM25, condition='', values=()):
            return db.execute(f"""SELECT {rank},{fields} FROM discovery_fts
                CROSS JOIN discovery_record r ON r.rowid=discovery_fts.rowid
                WHERE discovery_fts MATCH ? AND {where}{condition}""", (match, *params, *values))

        found = {}      # row number -> score, source ID, file digest, locator, discovery ID

        def possible(place):
            # A page with the whole text holds its first words. FTS5 reads the pages of each word of a phrase, so a long
            # text without such a page needs no comparison.
            return first_words is None or not first_words[place] or next(matching(first_words[place], '0.0'), None) is not None

        unread = []     # texts whose other written forms the time limit left out

        def other_forms(text):
            if not automatic or unread:
                return []
            try:
                if deadline is not None:
                    now = time.monotonic()
                    end = now + max(0, deadline - now) / 2
                    db.set_progress_handler(lambda: int(stopped() or time.monotonic() >= end), 1000)
                return expand_query(db, text, tables)
            except sqlite3.OperationalError as error:
                if stopped() or 'interrupted' not in str(error).lower():
                    raise
                unread.append(text)
                return []
            finally:
                if deadline is not None:
                    db.set_progress_handler(lambda: int(stopped()), 1000)

        rules = {}      # row number -> name of the rule that gave the score
        counts = {}     # rule -> 0 for each rule that ran

        def keep(rows, tier, rule):
            counts.setdefault(rule, 0)
            for rank, rowid, *identity in rows:
                score = _score(tier, rank)
                if rowid not in found or score > found[rowid][0]:
                    found[rowid] = (score, *identity)
                    rules[rowid] = rule

        for row in db.execute(f"""SELECT {fields} FROM discovery_record r
                WHERE (r.discovery_id=? OR (r.source_id=? AND r.locator='source metadata')) AND {where}""",
                              (query, query, *params)):
            found[row[0]] = (_score(EXACT_TIER, 0.0), *row[1:])
            rules[row[0]] = RECORD_RULE
        if not query:       # without a text, the filters alone select the records
            found.update((row[0], (0.0, *row[1:])) for row in db.execute(f'SELECT {fields} FROM discovery_record r WHERE {where}', params))
        automatic = args.get('mode', 'auto') == 'auto' and not query.endswith('*')

        def search_text(text, words, substring, tier, rule):
            """Find a text, its other written forms and the text as a part of a word. Return the groups of the forms."""
            if words:
                keep(matching(words), tier, rule)
            unspaced = bool(UNSPACED_SCRIPT.search(text))
            if substring and unspaced:
                keep(matching(substring), tier, rule)
            groups = other_forms(text)
            plain, uppercase = _form_matches(groups)
            for match in plain:
                keep(matching(match), FORM_TIER, FORM_RULE)
            for form in uppercase:
                keep(matching(f'{WORD_COLUMNS} : "{_words(form)}"',
                              condition=' AND (instr(r.content,?)>0 OR instr(r.title,?)>0)', values=(form, form)),
                     FORM_TIER, FORM_RULE)
            if substring and not unspaced:
                # BM25 of a run of character pairs is the most expensive step. It serves one word with few results.
                ranked = len(found) < SEARCH_LIMIT and ' ' not in text
                keep(matching(substring, BM25 if ranked else '0.0'), SUBSTRING_TIER, PART_RULE)
            return groups

        groups = search_text(query, words if possible(0) else '', substring if possible(1) else '', TYPED_TIER, TYPED_RULE)
        question = []
        omitted = []
        if automatic:
            match, subject, _ = question_match(db, query, set())
            if subject and len(subject) < len(set(_words(query).split())) and '"' not in query:
                # The words of a question that name no subject stand on few pages beside the subject.
                together = ' '.join(subject)
                parts = _match_query(together)
                if first_words is not None:
                    first = _match_query(' '.join(subject[:LONG_QUERY_WORDS]))
                    parts = [part if part and first[place] and next(matching(first[place], '0.0'), None) else ''
                             for place, part in enumerate(parts)]
                known = {group['entity_id'] for group in groups}
                groups += [group for group in search_text(together, *parts, FORM_TIER, SUBJECT_RULE)
                           if group['entity_id'] not in known]
            beginnings = _fts_groups(dict(word_steps(query.replace('"', ' '))).get(ANY_BEGINNING, ()))
            if match and len(found) < QUESTION_ROWS and (len(subject) > 1 or '"' in query):
                question = subject
                keep(matching(f'{WORD_COLUMNS} : ({match})'), QUESTION_TIER, ANY_RULE)
                if beginnings and not found:
                    keep(matching(f'{WORD_COLUMNS} : ({beginnings})'), QUESTION_TIER, ANY_BEGINNING_RULE)
            if len(subject) > 1 and (beginnings or not question) and any(
                    row[1] not in found for row in matching(f'{WORD_COLUMNS} : ({beginnings or match})', '0.0')):
                omitted = subject

        order = ((lambda rowid: (-found[rowid][0], found[rowid][4])) if catalog_order else
                 (lambda rowid: (-found[rowid][0], found[rowid][1], found[rowid][3], found[rowid][4])))
        # One source of each group with the same file digest gives the row of one locator.
        shared = _shared_digests(db)
        first_source, rows = {}, []
        for rowid in sorted(found, key=order):
            score, source, digest, locator, ident = found[rowid]
            if (digest not in shared or first_source.setdefault((digest, locator), source) == source
                    or score == 1.0):
                rows.append((rowid, score, ident))
        for rowid, _, _ in rows:
            if rowid in rules:
                counts[rules[rowid]] = counts.get(rules[rowid], 0) + 1
        state = {'index': 'ready', 'count': len(rows), 'has_more': False, 'offset': 0, 'outcome': 'complete',
                 **({'words': counts} if query else {})}
        if question:
            state['subject_words'] = question
        if omitted:
            state['subject_words_omitted'] = omitted
        if groups:
            state['added_forms'] = groups
        if unread:
            state.update(outcome='incomplete', reason=(
                'the time limit ended the reading of the stored written forms, so this result holds no page that has only '
                f'another written form of "{unread[0]}"; the word index of this source has no current table of these forms; '
                'the next search of the same process continues this reading while the file of the source stays the same'))
        return dict(rows=rows, groups=groups, question=question, query=query, rules=rules), state

    try:
        return _guarded(db, args, deadline, 0, work)
    except ValueError as error:
        return None, {'index': 'ready', 'count': 0, 'has_more': False, 'offset': 0,
                      'outcome': 'incomplete', 'reason': str(error)}


def page_roles(db, rowids, limit=ROLE_TEXT):
    """Return the role of each record: 'contents', 'index' or ''. The call reads the text of the records.

    A record with more than limit characters gets the role '' without a read of its text. 0 or None means no limit.
    """
    result, limit = {}, count_limit(limit)
    # octet_length() takes the size from the head of the row. One character has 1 to 4 bytes in UTF-8.
    small = ('1' if limit is None else f'octet_length(content)<={4 * limit}' if sqlite3.sqlite_version_info >= (3, 43)
             else f'length(content)<={limit}')
    for start in range(0, len(rowids), 200):
        for rowid, content in db.execute(
                f'SELECT rowid,CASE WHEN {small} THEN content END FROM discovery_record '
                'WHERE rowid IN (SELECT value FROM json_each(?))', (json.dumps(rowids[start:start + 200]),)):
            result[rowid] = listing_role(content) if content and (limit is None or len(content) <= limit) else ''
    return result


def describe_discoveries(db, match, chosen):
    """Return the public row of each chosen record. chosen holds (row number, score, role)."""
    query, groups = match['query'], match['groups']
    question = match['question'] or question_match(db, query, set())[1]
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
    shared = _shared_digests(db)
    typed = query.rstrip('*').strip()
    typed_patterns = [_word_pattern(typed, prefix=query.endswith('*'), substring=bool(UNSPACED_SCRIPT.search(query)))]
    question_patterns = [_word_pattern(word) for word in sorted(question, key=lambda word: (-len(word), word))]
    output = []
    for rowid, score, role in chosen:
        cursor = db.execute('SELECT r.* FROM discovery_record r WHERE r.rowid=?', (rowid,))
        names = [column[0] for column in cursor.description]
        found = cursor.fetchone()
        if found is None:
            continue
        row = dict(zip(names, found))
        for name in ('rowid', 'ngram_text'):
            row.pop(name, None)
        content, metadata_text = row.pop('content') or '', row.pop('metadata_text') or ''
        row['score'] = score
        row['matches'] = {'method': 'sqlite-fts5-bm25', 'fields': ['title', 'metadata_text', 'content', 'ngram_text']}
        record_title = row.get('title', '')
        row['title'] = row.pop('source_title', record_title)
        text = '\n'.join((record_title, metadata_text, content))
        folded = _fold(text) if groups else ''
        added = [{'entity_id': group['entity_id'], 'label': group['label'], 'form': item['form'],
                  'language': item['language'], **{name: item[name] for name in ('valid_from', 'valid_until') if name in item}}
                 for group in groups for item in group['forms']
                 if _form_in(item['form'], text, folded)]
        if added:
            row['added_forms'] = added
        form_patterns = [_word_pattern(item['form'], substring=bool(UNSPACED_SCRIPT.search(item['form'])))
                         for item in added]
        row['excerpt'] = _excerpt(content or row['title'] or metadata_text,
                                  [*typed_patterns, *form_patterns, _word_pattern(typed, substring=True),
                                   *question_patterns])
        role_limit = count_limit(match.get('role_text', ROLE_TEXT))
        if role:
            row['page_role'] = role
        elif role_limit is not None and len(content) > role_limit:
            row['page_role_missing'] = (f'the text has {len(content):,} characters, and the search reads the role of a contents '
                                        f'page or an index page from texts of up to {role_limit:,} characters; '
                                        'the place of this record in the order uses no role')
        if row['source_sha256'] in shared:
            others = [other[0] for other in db.execute(
                """SELECT DISTINCT s.source_id FROM discovery_source s JOIN discovery_record o
                   ON o.source_id=s.source_id AND o.edition_id=s.edition_id AND o.locator=? AND o.page_number IS ?
                   WHERE s.source_sha256=? AND s.source_id<>? AND o.source_sha256=s.source_sha256
                     AND o.rowid NOT IN (SELECT rowid FROM discovery_record WHERE discovery_status='excluded')
                   ORDER BY 1""", (row['locator'], row['page_number'], row['source_sha256'], row['source_id']))]
            if others:
                row['other_source_ids'] = others
        if row['page_number'] is not None and 'src_source_passage' in tables:
            passage = f"psg:{row['source_id']}:page-{row['page_number']:06d}"
            if db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?', (passage,)).fetchone():
                row['passage_id'] = passage
        row['evidence'], shortened = _shortened(json.loads(row.pop('evidence_json')))
        if shortened:
            row['evidence_truncated'] = True
        output.append(row)
    return output


def search_discoveries(db, args, deadline=None, *, catalog_order=False):
    """Search indexed acquisition evidence on the caller's existing SQLite connection.

    Order of the rows: exact discovery ID or source ID, rows with the typed words, rows with an added form of the same
    entity, rows with the typed text inside a longer word, rows with any subject word of a question, contents and index
    pages. Rows of several sources with one
    source_sha256 and one locator give one row, and other_source_ids names the other sources.
    mode: 'auto' (default) adds the other forms and the subject words; each other mode searches the typed text only.
    page_size sets the count of the rows of one page. offset has no upper limit, and state['count'] counts all rows.
    role_text sets the longest text, in characters, that gives a page role (default ROLE_TEXT, 0 for no limit).
    """
    page_size = args.get('page_size', args.get('limit', 10))
    offset = args.get('offset', 0)
    if type(page_size) is not int or page_size < 1:
        raise ValueError('page_size must be a positive integer')
    if type(offset) is not int or offset < 0:
        raise ValueError('offset must be a nonnegative integer')
    role_text = args.get('role_text', ROLE_TEXT)
    match, state = match_discoveries(db, args, deadline, catalog_order=catalog_order)
    state['offset'] = offset
    if match is None or not match['rows']:
        return [], state
    match['role_text'] = role_text

    def work(stopped):
        # Read page texts in their order until the requested page is full. Contents and index pages go to the end.
        rows, selected, listings, position, needed = match['rows'], [], [], 0, offset + page_size
        while position < len(rows) and len(selected) < needed:
            if stopped():
                raise sqlite3.OperationalError('interrupted')
            batch = rows[position:position + max(10, min(200, needed - len(selected)))]
            position += len(batch)
            roles = page_roles(db, [row[0] for row in batch], role_text)
            for rowid, score, _ in batch:
                role = '' if score == 1.0 else roles.get(rowid, '')
                (listings if role else selected).append((rowid, score / 4 if role else score, role))
        output = describe_discoveries(db, match, (selected + listings)[offset:needed])
        return output, dict(state, has_more=offset + page_size < len(rows))

    output, state = _guarded(db, args, deadline, offset, work)
    return output or [], state


def get_discovery(db, source_id, edition_id=None, page=None, limit=None, offset=0, record_id=None, text_offset=0,
                  evidence_offset=None, evidence_limit=EVIDENCE_PART, record_limit=RECORD_PAGE):
    """Return source metadata and one page of ``record_limit`` records, with ``limit`` characters of the text of each one.

    offset counts records and text_offset counts characters. total and next_offset lead to the other records, and
    next_text_offset of a record leads to the rest of its text. evidence and metadata are short forms. When one leaves
    something out, evidence_offset=0 gives the stored JSON text in parts of evidence_limit characters, and
    next_evidence_offset or next_metadata_offset leads to the next part. The limits have no upper bound, and 0 means no
    limit. content_length counts the characters of the complete text.
    """
    for name, value in (('offset', offset), ('text_offset', text_offset),
                        ('evidence_offset', 0 if evidence_offset is None else evidence_offset)):
        if type(value) is not int or value < 0:
            raise ValueError(name + ' must be a nonnegative integer')
    complete = 2**62
    excerpt = count_limit(limit, RECORD_TEXT) or complete
    limit = count_limit(limit, RECORD_TEXT if page is None and record_id is None else ONE_RECORD_TEXT) or complete
    evidence_limit, record_limit = (count_limit(value) or complete for value in (evidence_limit, record_limit))
    where, params = ['source_id=?'], [source_id]
    if edition_id is not None:
        where.append('edition_id=?')
        params.append(edition_id)
    sources = [dict(row) for row in db.execute('SELECT * FROM discovery_source WHERE ' + ' AND '.join(where) +
                                               ' ORDER BY edition_id', params)]
    if not sources:
        return {'source_id': source_id, 'records': [], 'status': 'missing'}
    if len(sources) > 1 and edition_id is None:
        return {'source_id': source_id, 'editions': sources, 'records': [], 'status': 'edition-required'}
    selected = sources[0]
    record_where, record_params = ['source_id=?', 'edition_id=?'], [source_id, selected['edition_id']]
    if page is not None:
        if type(page) is not int or not 1 <= page < 2**63:
            raise ValueError('page must be a positive physical page number of at most 64 bits')
        record_where.append('page_number=?')
        record_params.append(page)
    if record_id is not None:
        record_where.append('discovery_id=?')
        record_params.append(record_id)
    total = list_total(db, 'SELECT count(*) FROM discovery_record WHERE ' + ' AND '.join(record_where), record_params)
    records = []

    def shorten(row, name):
        """Replace the stored JSON of a field with its short form. Return the fields that lead to the complete text."""
        stored, fields = row.pop(name + '_json'), {}
        row[name], shortened = _shortened(json.loads(stored), excerpt)
        if shortened:
            fields = {name + '_truncated': True, f'next_{name}_offset': 0}
        if evidence_offset is not None:
            fields[name + '_part'], fields[f'next_{name}_offset'] = _json_part(stored, evidence_offset, evidence_limit)
        row.update(fields)
        return fields

    for row in list_rows(db, 'SELECT * FROM discovery_record', ' FROM discovery_record', ('page_number', 'locator', 'discovery_id'),
                         ' WHERE ' + ' AND '.join(record_where), record_params, min(record_limit, complete), min(offset, complete)):
        value = dict(row)
        shorten(value, 'evidence')
        value.pop('ngram_text', None)
        value.pop('metadata_text', None)
        content = value.get('content', '')
        end = text_offset + limit
        value['content_length'] = len(content)
        value['content_truncated'] = len(content) > end
        if len(content) > end:
            value['next_text_offset'] = end
        value['content'] = content[text_offset:end]
        records.append(value)
    has_more = offset + len(records) < total
    absent = {}
    if not total and (record_id is not None or page is not None):
        name = f'record {record_id}' if record_id is not None else f'page {page}'
        absent = {'status': 'record-missing', 'reason': (
            f'this edition of the source is present and holds no {name}; a new load can give other records, for example '
            'the parts of a long text; the call without record_id and page lists the present records')}
        if hasattr(db, 'open_index'):       # a role of the readers has no right on the list of the refused records
            absent['reason'] += ('. This copy is on a PostgreSQL server, which refuses a record with a NUL character at the load, so the file of the collection '
                                 'can hold the record. The route sqlite reads the file, and the owner of the collection reads the refused records with kb/collection_load.py status')
    parts = {**shorten(selected, 'metadata'), **shorten(selected, 'evidence')}
    return {**parts,
            'source_id': source_id, 'edition_id': selected['edition_id'], 'source_sha256': selected['source_sha256'],
            'source_kind': selected['source_kind'], 'discovery_status': selected['discovery_status'],
            'text_status': selected['text_status'], 'ocr_status': selected['ocr_status'],
            'metadata': selected['metadata'], 'evidence': selected['evidence'], 'records': records,
            'status': selected['discovery_status'], 'has_more': has_more, 'total': total,
            'next_offset': offset + len(records) if has_more else None, **absent}


def _evidence_object(value):
    try:
        evidence = json.loads(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f'expected inline JSON object: {error}') from error
    if not isinstance(evidence, dict):
        raise argparse.ArgumentTypeError('expected inline JSON object')
    return evidence


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare', help='prepare a resumable source discovery batch')
    prepare.add_argument('--source-list', required=True)
    prepare.add_argument('--source-id', required=True)
    prepare.add_argument('--out', required=True)
    prepare.add_argument('--page-records', help='JSONL page or row evidence to include')
    prepare.add_argument('--source-kind')
    prepare.add_argument('--text-status', choices=sorted(TEXT_STATES), default='metadata_only')
    prepare.add_argument('--ocr-status', choices=sorted(OCR_STATES))
    prepare.add_argument('--discovery-status', choices=sorted(DISCOVERY_STATES))
    prepare.add_argument('--evidence-json', metavar='OBJECT', type=_evidence_object,
                         help='inline JSON object, e.g. \'{"review":"page 1"}\'')
    many = commands.add_parser('prepare-many', help='prepare a bounded, resumable source-list selection')
    many.add_argument('--source-list', required=True)
    many.add_argument('--out', required=True)
    many.add_argument('--limit', type=int, default=100)
    many.add_argument('--offset', type=int, default=0, help='skip this many eligible sources after filtering by kind')
    many.add_argument('--source-kind', action='append', choices=('pdf', 'image', 'metadata', 'structured', 'text'))
    many.add_argument('--pdf-pages', help='extract this inclusive physical page range for each selected PDF')
    many.add_argument('--page-statuses', help='JSONL per-source page_states inventory')
    many.add_argument('--native-page-payloads', help='directory of existing per-source native-text JSONL payloads')
    many.add_argument('--native-page-receipts', help='JSONL trusted whole-payload SHA-256 receipts')
    many.add_argument('--language-overrides', help='JSONL page language reviews keyed by exact source and extraction digests')
    many.add_argument('--resume', action='store_true')
    imp = commands.add_parser('import-batch', help='transactionally import a prepared batch into its canonical KB')
    imp.add_argument('--db', required=True)
    imp.add_argument('--batch', required=True)
    imp_many = commands.add_parser('import-many', help='import a bounded prepared selection under one writer lock')
    imp_many.add_argument('--db', required=True)
    imp_many.add_argument('--selection', required=True)
    imp_many.add_argument('--limit', type=int, default=100)
    imp_many.add_argument('--restore-missing', action='store_true',
                          help='restore absent editions or records from previously imported batches')
    remove = commands.add_parser('remove-source', help='preview exact edition removal, or apply a preview')
    remove.add_argument('--db', required=True)
    remove.add_argument('--source-id', required=True)
    remove.add_argument('--edition-id', required=True)
    remove.add_argument('--confirm', metavar='PREVIEW_SHA256', help='apply the exact preview to this database')
    args = parser.parse_args(argv)
    try:
        if args.command == 'prepare':
            evidence = args.evidence_json or {}
            result = prepare_batch(args.source_list, args.source_id, args.out,
                                   page_records=args.page_records, source_kind=args.source_kind,
                                   text_status=args.text_status, ocr_status=args.ocr_status, evidence=evidence,
                                   discovery_status=args.discovery_status)
        elif args.command == 'prepare-many':
            result = prepare_many(args.source_list, args.out, limit=args.limit, offset=args.offset,
                                  source_kinds=args.source_kind, pdf_pages=args.pdf_pages,
                                  page_statuses=args.page_statuses,
                                  native_page_payloads=args.native_page_payloads,
                                  native_page_receipts=args.native_page_receipts,
                                  language_overrides=args.language_overrides, resume=args.resume)
        elif args.command == 'remove-source':
            if args.confirm is None:
                name_unread(args.db)
            result = remove_source(args.db, args.source_id, args.edition_id, confirm=args.confirm)
        elif args.command == 'import-batch':
            result = import_batch(args.db, args.batch)
        else:
            result = import_many(args.db, args.selection, limit=args.limit, restore_missing=args.restore_missing)
        print(_json(result))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f'discovery: {error}\n')


if __name__ == '__main__':
    main()

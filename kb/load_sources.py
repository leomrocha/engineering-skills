"""Load sources and prepare independently resumable one-source batches.

Input: --source-list FILE (the JSON Lines source list of kb/acquire.py), --out DIR (the output folder of
kb/extract.py: manifest.json, docling/) and --db FILE. The command reads the metadata of each source (title,
publisher, edition, URL) from the entry of the source list; a field that the entry leaves empty comes from the
manifest of kb/extract.py. It reads no register file and no path outside the source list, its files, --out and the
file kb.json in the folder of --db.
The legacy source-list command reads no separate register file or path outside its source list, its files, --out and
the file kb.json in the folder of --db. Each entry becomes a source document and an edition, also an entry without a
DoclingDocument. The batch commands separately copy the supplied full source register into a batch directory; they
write no database during preparation, inspection or readiness review. See kb/SOURCE-BATCHES.md.

Steps (all run by default, in this order):
  spans       Cut each DoclingDocument file of OUT/docling into spans with kb/passages.py (format docling).
              Write, for each file, a span map (OUT/spans/NAME.spans.json: locator, anchor, key, offsets, normalized
              line range, page, SHA-256 per span) and a passage map (OUT/spans/maps/ID.json: span key -> passage ID;
              ID: the id of the entry of the source list). The locator of a span is the value of the meta key
              `source__locator` of its section header when the header holds it (a DoclingDocument file of a
              database source of an earlier version of kb/extract.py holds the key, for example
              `part {"part_id":7}`; kb/extract.py now writes a row file for a database source), else the
              document item reference of the header plus the page (for example `#/texts/12 p.3`); the anchor is the reference. Write the map index OUT/spans/maps/_index.json: ID -> root, file, format, heading, text, text_sha256 and
              span_count. root is MAP_ROOT (`out`), the name of the --out folder; file is the DoclingDocument file
              relative to that folder (docling/NAME). kb/ontology.py gate reads this index with the parameters
              --maps-index OUT/spans/maps/_index.json and --map-root out=OUT. The files hold offsets and digests, no
              text.
  seed        Write the kb_domain row of --domain (label from --domain-label, no parent) and kb_namespace rows
              from the prefixes that the .ttl, .owl and .rdf files of the source list declare. A row of table
              kb_domain whose chain of parent_domain_id ends at the row of --domain is a sub-domain of the
              knowledge base: it does not stop the step. The step stops when table kb_domain holds another row with
              another domain_id; --add-domain lets it add the row. The code that reads the chain ends on a cycle
              (sub_domains). Without --domain, the step takes the keys domain and domain_label of the file
              kb.json in the folder of --db (the KB folder).
  load        Insert source_document, document_edition, document_section and src_source_passage rows from
              the source list and the span maps. One document (`doc:ID`) and one edition (`ed:ID`) per entry. One
              section per DoclingDocument file. One passage per span, with the SHA-256 of the span and no summary.
              The passage ID comes from the ordinal of the span. A title, a publisher or an edition that no input
              states gets the value `unknown`, and the key not_stated of the result names the sources. When the database
              holds a value that this input does not state, the value stays, also in MODE update: the key kept of the
              result gives the stored title, publisher, edition or url of each such source. The key missing says both in
              words.
              The first load of a source with passages writes its row of src_edition_evidence with the SHA-256 of the
              file. The step refuses a source and writes none of its rows in two cases:
                - a stored passage of the same ID holds another span SHA-256: the span map then gives that ID to
                  another text (for example after a new assembly of the DoclingDocument file of a PDF from the
                  agent outputs, kb/extract.py assemble).
                - its file has another SHA-256 than the stored edition (without a stored SHA-256: another stated
                  edition), and the source has new passages or lacks stored ones. With a stored SHA-256, another
                  stated edition with equal passages is refused too.
              Each refused source gives an entry of the key refused and one line of OUT/errors.jsonl with step load
              and record null. The other sources load. New passages of a stored edition without a stored SHA-256
              load, and another file with equal passages changes no passage; the key notes, OUT/errors.jsonl and src_edition_evidence.acquisition_json name the unknown (the last one for new passages only).

The database opens with ontology.open_db(DB, MODE). MODE `load` (default) needs an existing ontology database.
MODE `init` creates it. This command never creates, moves or deletes a database file itself.
The rows follow MODE (ontology.insert): `load` inserts new rows, keeps each existing row and reports the count of
kept rows per table under the key skipped; `update` writes the values of the source list over the existing rows. A value
that the source list does not state replaces no stored value.
The steps seed and load run in one transaction: an error outside a source leaves the rows of the database unchanged.

Command: uv run python -B kb/load_sources.py --source-list FILE --out DIR --db FILE [--mode MODE] [--domain ID]
         [--domain-label TEXT] [--add-domain] [--archive DIR] [STEP ...]
The output is one JSON object with the row counts per table.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

import acquire  # noqa: E402
import error_document  # noqa: E402
from checks import record_stop  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
import paths  # noqa: E402
from ontology import insert, insert_or_fill  # noqa: E402
from row_write import ERROR_COLUMN  # noqa: E402

KB_FILE = 'kb.json'
# Name of the root of the map index (step spans): the --out folder. kb/ontology.py gate takes --map-root out=OUT.
MAP_ROOT = 'out'
MAP_INDEX = 'spans/maps/_index.json'
UNKNOWN = 'unknown'
REFUSALS = 'complete_with_refusals'  # status of a batch whose import left out records
TABLES = ('source_document', 'document_edition', 'document_section', 'src_source_passage', 'kb_namespace', 'kb_domain')


def _batch_root(batch):
    raw = Path(batch)
    if raw.is_symlink():
        raise ValueError('batch path must not be a symbolic link')
    root = raw.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('batch path must name a directory')
    return root


def _batch_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + '\n'
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, prefix='.batch-', delete=False) as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def _batch_manifest(root):
    path = root / 'batch.json'
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'{path}: batch manifest is missing or unsafe')
    manifest = json.loads(path.read_text(encoding='utf-8'))
    if manifest.get('schema') != 'engineering-skills-source-batch/1':
        raise ValueError('unsupported source batch schema')
    if manifest.get('status') not in ('preparing', 'awaiting-pdf', 'prepared', 'ready', 'importing', 'complete',
                                      REFUSALS):
        raise ValueError('batch manifest has an unsupported status')
    if manifest.get('phase') not in ('preparing', 'pdf', 'prepared', 'source-loaded', 'records-loaded', 'complete'):
        raise ValueError('batch manifest has an unsupported import phase')
    for key in ('source_list', 'source_register', 'out', 'records', 'media', 'review'):
        rel = Path(manifest[key])
        if rel.is_absolute() or '..' in rel.parts:
            raise ValueError(f'batch manifest {key} path must stay inside the batch directory')
        target = root / rel
        if target.is_symlink() or not target.resolve(strict=False).is_relative_to(root):
            raise ValueError(f'batch manifest {key} path escapes the batch directory')
    return manifest


def _batch_source(root, manifest):
    register = root / manifest['source_register']
    if register.is_symlink() or not register.is_file() or acquire.sha256_file(register) != manifest['source_register_sha256']:
        raise ValueError('copied source register changed after preparation')
    source_list = root / manifest['source_list']
    entries = acquire.read_source_list(source_list)
    if len(entries) != 1 or entries[0]['id'] != manifest['source_id']:
        raise ValueError('batch source list must contain exactly its recorded source ID')
    source_path = acquire.entry_path(source_list, entries[0]).resolve(strict=True)
    digest = acquire.sha256_file(source_path)
    if digest != manifest['source_sha256']:
        raise ValueError('source bytes differ from the batch source digest')
    if entries[0].get('edition') != manifest['edition']:
        raise ValueError('source edition differs from the batch manifest')
    return source_list, entries, digest


def _batch_output_hashes(out, extracted):
    out = Path(out).resolve(strict=True)
    candidates = [out / 'manifest.json', out / MAP_INDEX]
    spans = out / 'spans'
    if spans.is_dir():
        candidates.extend(path for path in spans.rglob('*') if path.is_file())
    pdf = out / 'pdf'
    if pdf.is_dir():
        candidates.extend(path for path in pdf.rglob('*') if path.is_file())
    for key in ('docling', 'rows'):
        if extracted.get(key):
            candidates.append(out / extracted[key])
    hashes = {}
    for path in candidates:
        relative = path.relative_to(out)
        if path.is_symlink() or not path.resolve(strict=False).is_relative_to(out):
            raise ValueError(f'batch output {relative} escapes the batch or uses a symbolic link')
        hashes[relative.as_posix()] = acquire.sha256_file(path)
    return hashes


def parse_pdf_pages(value):
    """Parse one inclusive physical page range written START-END."""
    match = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", str(value or ""))
    if not match:
        raise ValueError("PDF pages must use one inclusive physical page range, for example 94-96")
    first, last = map(int, match.groups())
    if first < 1 or last < first:
        raise ValueError("PDF page range must start at page 1 or later and end at or after its start")
    return first, last


def _page_ranges(pages):
    values = sorted(set(pages))
    ranges = []
    for page in values:
        if ranges and page == ranges[-1][1] + 1:
            ranges[-1][1] = page
        else:
            ranges.append([page, page])
    return ranges


def _converted_entry(out, source_id):
    """The manifest entry of a PDF whose document comes from the local conversion (extract.converted_pdf), or None."""
    import extract
    return next((entry for entry in extract.read_manifest(out)['files']
                 if entry['id'] == source_id and extract.converted_pdf(entry)), None)


def _pdf_pages(out, source_id):
    """Page sets of one PDF from its plan, progress and accepted outputs. blank: pages that an output lists in
    empty_pages and that hold no item. errors: page -> reported defects of a failed or not found page.
    The conversion of a converted PDF read each page: blank then holds the pages without an item in the document."""
    import extract
    entry = _converted_entry(out, source_id)
    if entry:
        total = set(range(1, entry['pdf']['pages'] + 1))
        document = extract.read_json(Path(out) / entry['docling'])
        filled = {prov['page_no'] for kind in extract.ITEM_LISTS for item in document.get(kind, [])
                  for prov in item.get('prov') or []}
        return {'total': total, 'selected': total, 'inspected': total, 'unreadable': set(), 'deferred': set(),
                'pending': set(), 'blank': total - filled, 'errors': {}}
    folder = extract.pdf_folder(out, source_id)
    plan = extract.read_json(folder / "plan.json")
    progress = extract.read_progress(folder, plan)
    total = set(range(1, plan["pages"] + 1))
    selected = {page for first, last in (plan.get("page_ranges") or [[1, plan["pages"]]])
                for page in range(first, last + 1)}
    inspected, unreadable, empty, filled, errors = set(), set(), set(), set(), {}
    for part in plan["sequences"]:
        state = progress["sequences"][str(part["sequence"])]
        for row in state.get("failed_pages", []):
            unreadable.add(row["page"])
            errors.setdefault(row["page"], []).extend(row.get("defects", []))
        for accepted in state.get("accepted", []):
            output = extract.read_output(accepted)
            pages = {page for kind in extract.ITEM_LISTS for item in output.get(kind, [])
                     for page in extract.item_pages(item)}
            filled.update(pages)
            empty.update(page for page in output.get("empty_pages", []) if type(page) is int)
            pages.update(page for page in output.get("empty_pages", []) if type(page) is int)
            end_page = output.get("end", {}).get("page")
            start_page = accepted.get("start_page")
            if type(start_page) is int and type(end_page) is int:
                pages.update(range(start_page, end_page + 1))
            inspected.update(pages & selected)
    recovery = extract.recovery_state(out, source_id)
    if recovery and not recovery.get("defects"):
        recovery_input = extract.recovery_input(out, source_id)
        recovered = extract.recovery_to_original(extract.read_json(recovery["output"]), recovery_input)
        recovered_pages = {page for kind in extract.ITEM_LISTS for item in recovered.get(kind, [])
                           for page in extract.item_pages(item)}
        filled.update(recovered_pages)
        empty.update(page for page in recovered.get("empty_pages", []) if type(page) is int)
        recovered_pages.update(page for page in recovered.get("empty_pages", []) if type(page) is int)
        for point in recovered.get("not_found", []):
            errors.setdefault(point.get("page"), []).append(point.get("description"))
        inspected.update(recovered_pages & selected)
        unreadable.difference_update(recovered_pages)
    return {"total": total, "selected": selected, "inspected": inspected, "unreadable": unreadable & selected,
            "deferred": total - selected, "pending": selected - inspected - unreadable,
            "blank": (empty - filled) & selected, "errors": errors}


def pdf_coverage(out, source_id):
    """Return selected, inspected, unreadable, deferred and pending physical page ranges for one PDF."""
    pages = _pdf_pages(out, source_id)
    return {"status": "PARTIAL" if pages["deferred"] or pages["unreadable"] or pages["pending"] else "COMPLETE",
            "total_pages": len(pages["total"]),
            **{key: _page_ranges(pages[key]) for key in
               ("selected", "inspected", "unreadable", "deferred", "pending")}}


def _unresolved_subjects(records):
    """Occurrences whose meaning the curator left open, with their candidates."""
    return [{key: row.get(key) for key in
             ('passage_id', 'written_form', 'start_offset', 'candidate_meaning_ids', 'review_reason')}
            for row in records.get('occurrences', [])
            if row.get('candidate_meaning_ids') is not None and not row.get('meaning_id')]


def _record_counts(records):
    facts = records.get('facts', [])
    literal = sum(fact.get('object_kind') == 'literal' for fact in facts)
    return {'literal_facts': literal, 'relation_facts': len(facts) - literal,
            'facts_without_passage': sum(not fact.get('passage_id') for fact in facts),
            'rules': len(records.get('rules', []))}


def _page_stages(out, manifest, records, media_rows, recovery_rejected):
    """Give each physical PDF page one stage, from the page plan, the span maps and the batch records. No file holds
    the stages. Returns ({stage: {pages, action}}, [{page, defects}] of the unreadable pages)."""
    source_id, phase = manifest['source_id'], manifest['phase']
    pages = _pdf_pages(out, source_id)
    on_page = {}

    def place(passage_id, page):
        on_page.setdefault(page, set()).add(passage_id)

    if (out / MAP_INDEX).is_file():
        for passage_id, span in _batch_span_rows(out, source_id).items():
            for page in span.get('physical_pages') or [span.get('page')]:
                place(passage_id, page)
    for row in records.get('passages', []):
        match = re.fullmatch(r'PDF physical page ([1-9][0-9]*)', str(row.get('locator')))
        if match:
            place(row.get('passage_id'), int(match.group(1)))
    cited = {row.get('passage_id') for field in ('facts', 'occurrences', 'forms', 'meanings', 'rules')
             for row in records.get(field, [])} | {row.get('passage_id') for row in media_rows}
    unresolved = {row['passage_id'] for row in _unresolved_subjects(records)}
    stages = {}
    for page in sorted(pages['total']):
        passages_here = on_page.get(page, set())
        if page in pages['deferred']:
            stage = 'deferred'
        elif page in pages['pending']:
            stage = 'pending'
        elif passages_here:
            stage = ('subject_unresolved' if passages_here & unresolved else
                     'cited' if passages_here & cited else 'passage_not_cited')
        elif page in pages['unreadable']:
            stage = 'unreadable'
        elif page in pages['blank']:
            stage = 'blank'
        else:
            stage = 'awaiting_assembly' if phase == 'pdf' else 'without_passage'
        stages.setdefault(stage, []).append(page)
    actions = {'deferred': 'extend-batch-pdf', 'pending': 'advance-batch-pdf',
               'awaiting_assembly': 'advance-batch-pdf',
               'unreadable': ('retry-batch-pdf-recovery' if recovery_rejected else
                              'advance-batch-pdf' if phase == 'pdf' else 'add a reviewed passage to records.json'),
               'without_passage': 'add a reviewed passage to records.json',
               'subject_unresolved': 'set meaning_id in records.json when the source identifies the subject'}
    editable = manifest['status'] in ('awaiting-pdf', 'prepared')
    errors = [{'page': page, 'defects': pages['errors'].get(page, [])} for page in stages.get('unreadable', [])]
    return ({stage: {'pages': _page_ranges(found), 'action': actions.get(stage) if editable else None}
             for stage, found in stages.items()}, errors)


def _record_defects(records, source_id, passage_ids=None):
    """The records that no import of this batch can load: a list as _check_record_keys gives it. A record is no JSON object,
    or it cites a passage of another source. passage_ids: the passages of the source that the batch and the destination
    hold, or None. With them, a record that cites another passage of the source is in the list too."""
    refused = []
    for field in ontology.RECORD_LISTS:
        for index, record in enumerate(records.get(field, []) if field != 'namespaces' else ()):
            name = text = None
            if not isinstance(record, dict):
                text = 'the record is no JSON object'
            elif field in ('passages', 'meanings', 'forms', 'occurrences', 'facts'):
                passage = record.get('passage_id')
                if passage is not None and not str(passage).startswith(f'psg:{source_id}:'):
                    text = f'the record cites a passage outside the source of the batch: {passage}'
                elif passage_ids is not None and passage is not None and passage not in passage_ids:
                    text = f'passage_id {passage} is not stored'
                name = 'passage_id' if text else None
            if text:
                refused.append(dict(list=field, index=index, record_id=ontology.RecordLoader._ident(field, record),
                                    field=name, error=text, waiting=text.endswith('is not stored')))
    return refused


def _without(records, refused):
    """records without the records of refused. The other records stay the same objects."""
    left = {(row['list'], row['index']) for row in refused}
    return {field: [row for index, row in enumerate(rows) if (field, index) not in left]
            if field in ontology.RECORD_LISTS and field != 'namespaces' else rows for field, rows in records.items()}


def _check_record_keys(records, refused=()):
    """(refused, incomplete): the records that lack a key which ontology.load needs, and the records that go in with a reason
    in the column check_errors, because they break a rule of one row. Both are lists of {list, index, record_id, field,
    error, waiting}. Each record runs through the loader on a new empty database. Other errors depend on rows of the
    destination, and the import reports them. refused: records that are in such a list already."""
    skip = {(row['list'], row['index']) for row in refused}
    refused, incomplete = [], []
    with tempfile.TemporaryDirectory() as folder:
        db = ontology.open_db(Path(folder) / 'check.sqlite3', 'init')
        try:
            ontology.create(db, {})
            for field in ontology.RECORD_LISTS:
                if field == 'namespaces':
                    continue
                for index, record in enumerate(records.get(field, [])):
                    if (field, index) in skip:
                        continue
                    name, db.row_errors = None, {}
                    try:
                        with db:
                            db.execute('BEGIN IMMEDIATE')
                            db.execute('PRAGMA defer_foreign_keys=ON')
                            ontology._load_record(db, field, dict(record), {})
                            db.rollback()
                        incomplete.extend(dict(list=field, index=index, waiting=False, **{key: line[key] for key in ('record_id', 'field', 'error')})
                                          for line in ontology.incomplete_lines(db, ontology.RecordLoader._ident(field, record), record))
                        continue
                    except KeyError as error:
                        name, text = error.args[0], f'the record lacks the key {error}'
                    except sqlite3.IntegrityError as error:
                        if not str(error).startswith(('CHECK constraint', 'NOT NULL constraint')):
                            continue
                        text = str(error)
                    except (*ontology.RECORD_ERRORS, sqlite3.Error):
                        continue
                    refused.append(dict(list=field, index=index, record_id=ontology.RecordLoader._ident(field, record),
                                        field=name, error=text, waiting=False))
        finally:
            db.close()
    return refused, incomplete


def _refusal_text(refused):
    """The refused records in words: the first ones with their error, and the count."""
    shown = '; '.join(f"{'media.jsonl' if row['list'] == 'media' else 'records.' + row['list']}[{row['index']}]"
                      f"{' ' + str(row['record_id']) if row['record_id'] else ''}: {row['error']}" for row in refused[:20])
    more = f'; the key refused_records holds each of the {len(refused)} records' if len(refused) > 20 else ''
    return f'{len(refused)} records stay out of the database. The other records load. {shown}{more}'


def _digest(field, record):
    return field + ':' + hashlib.sha256(_canonical_json(record).encode()).hexdigest()


def _digests(records):
    return {_digest(field, record) for field in ontology.RECORD_LISTS for record in ontology._records(records, field)}


def _loaded_inputs(inputs, loaded):
    """inputs with the records and media references whose digest is in loaded. loaded None: all of them."""
    if loaded is None:
        return inputs
    loaded = set(loaded)
    source, spans, section, data, media, media_root = inputs
    chosen = {field: type(rows)(row for row in ontology._records(data, field) if _digest(field, row) in loaded)
              for field, rows in data.items() if field in ontology.RECORD_LISTS}
    return source, spans, section, chosen, [row for row in media if _digest('media', row) in loaded], media_root


def _unsupported_errors(entry):
    """Derive the same file-level diagnostic as the extraction error log, including for prior batches."""
    if not entry or entry.get('class') != 'unsupported':
        return []
    import extract
    return [{'step': 'extract', 'source': entry['id'], 'record': record, 'reason': reason}
            for record, reason in extract.entry_errors(entry) if record is None]


def _original_locations(root, manifest, entry, source_path):
    import source_locations
    if not entry or not entry.get('docling') or source_path.suffix.lower() not in source_locations.SUFFIXES:
        return
    out = root / manifest['out']
    document = out / entry['docling']
    data = source_locations.inventory(source_path, entry['id'], entry['source_sha256'],
                                      json.loads(document.read_text(encoding='utf-8')))
    span_path = out / 'spans' / (document.name + '.spans.json')
    record = json.loads(span_path.read_text(encoding='utf-8'))
    source_locations.attach_spans(data, record)
    _batch_write(span_path, record)
    target = out / 'spans' / 'source-locations.json'
    _batch_write(target, data)
    manifest['source_locations'] = dict(path=target.relative_to(root).as_posix(), sha256=acquire.sha256_file(target),
                                        items=len(data['items']), gaps=len(data['gaps']))
    if data['gaps']:
        path = root / manifest['review']
        review = json.loads(path.read_text(encoding='utf-8'))
        gaps = review.setdefault('evidence_gaps', [])
        gap = {'source_id': entry['id'], 'source_location_gaps': data['gaps']}
        if gap not in gaps:
            gaps.append(gap)
            _batch_write(path, review)


def _record_unsupported(root, manifest, entry):
    errors = _unsupported_errors(entry)
    if not errors:
        return
    path = root / manifest['review']
    review = json.loads(path.read_text(encoding='utf-8'))
    gaps = review.setdefault('evidence_gaps', [])
    for error in errors:
        if error not in gaps:
            gaps.append(error)
    _batch_write(path, review)
    # Keep the preparation phase available for metadata-only review.
    manifest['extraction_status'] = 'unsupported'


def _record_pdf_review(root, manifest, gaps):
    """Write the gaps and the page coverage of the PDF document into review.json. mark_batch_ready needs both."""
    path, source_id = root / manifest['review'], manifest['source_id']
    review = json.loads(path.read_text(encoding='utf-8'))
    record = {'source_id': source_id, 'pdf_gaps': gaps}
    if gaps and record not in review.setdefault('evidence_gaps', []):
        review['evidence_gaps'].append(record)
    review['pdf_coverage'] = pdf_coverage(root / manifest['out'], source_id)
    _batch_write(path, review)


def _no_text_errors(out, entry):
    """The cause of a converted PDF whose document holds no text and no table, in the form of the extraction errors.
    The span map of such a document has one span without a word."""
    import extract
    if not entry.get('pdf') or not extract.converted_pdf(entry):
        return []
    document = extract.read_json(Path(out) / entry['docling'])
    if document.get('tables') or any((item.get('text') or '').strip() for item in document.get('texts', [])):
        return []
    pages, ocr = entry['pdf']['pages'], entry['conversion'].get('ocr_pages') or []
    return [{'step': 'extract', 'source': entry['id'], 'record': None, 'reason':
             f'the conversion of {pages} pages gave no text ({len(ocr)} pages read with OCR). For an agent reading of the '
             f'page images, prepare another batch with --pdf-pages 1-{pages}'}]


def _selected_extraction(extraction, batch, reason=None):
    rows = [item for item in extraction.get('files', []) if item.get('id') == batch['source_id']]
    if len(rows) != 1 or rows[0].get('source_sha256') != batch['source_sha256']:
        raise ValueError(reason or 'batch extraction manifest must contain the selected source ID and digest')
    return rows[0]


def _empty_prepared_batch(root, batch):
    """Retry only an untouched, failed conversion from an earlier launcher."""
    if (batch['phase'] != 'prepared' or batch['status'] != 'prepared' or 'artifact_sha256' in batch
            or batch.get('prepared_source_sha256') != batch['source_sha256']):
        return False
    out = root / batch['out']
    index = out / MAP_INDEX
    extraction = out / 'manifest.json'
    if (extraction.is_symlink() or not extraction.is_file() or
            json.loads(extraction.read_text(encoding='utf-8')).get('files') != []):
        return False
    _batch_source(root, batch)
    if any(not (root / batch[key]).is_file() for key in ('records', 'media', 'review')):
        raise ValueError('incomplete batch artifacts prevent retry')
    return (index.is_file() and not index.is_symlink()
            and acquire.sha256_file(index) == batch.get('span_index_sha256')
            and json.loads(index.read_text(encoding='utf-8')) == {}
            and json.loads((root / batch['records']).read_text(encoding='utf-8')) == {}
            and not (root / batch['media']).read_bytes()
            and json.loads((root / batch['review']).read_text(encoding='utf-8')) ==
            {'language_tags': {}, 'evidence_gaps': [], 'conflicts': []}
            and not (out / 'pdf').exists())


def prepare_batch(source_list, source_id, out, kb_revision, pdf_pages=None):
    """Prepare one independently resumable source batch; never write to the source register or a KB database."""
    source_list = Path(source_list).resolve(strict=True)
    root = Path(out).absolute()
    if root.exists() and root.is_symlink():
        raise ValueError('batch output directory must not be a symbolic link')
    root.mkdir(parents=True, exist_ok=True)
    # Relative source paths must start in the real folder: a symbolic link in a parent changes the meaning of '..'.
    root = root.resolve()
    for relative in ('source-register.jsonl', 'source.jsonl', 'batch.json', 'records.json', 'media.jsonl',
                     'review.json', 'out'):
        candidate = root / relative
        if candidate.is_symlink() or not candidate.resolve(strict=False).is_relative_to(root.resolve()):
            raise ValueError(f'batch artifact {relative} must stay inside the batch directory and avoid symbolic links')
    entries = acquire.read_source_list(source_list)
    selected = [entry for entry in entries if entry['id'] == source_id]
    if len(selected) != 1:
        raise ValueError(f'source ID {source_id!r} must occur exactly once in the source register')
    entry = selected[0]
    source_path = acquire.entry_path(source_list, entry).resolve(strict=True)
    source_digest = acquire.sha256_file(source_path)
    if entry.get('sha256') and entry['sha256'] != source_digest:
        raise ValueError('source register SHA-256 differs from source bytes')
    if not isinstance(kb_revision, str) or not kb_revision.strip() or len(kb_revision) > 512:
        raise ValueError('kb_revision must be the supplied nonempty KB revision identifier')
    original_bytes = source_list.read_bytes()
    register = root / 'source-register.jsonl'
    if register.exists() and register.read_bytes() != original_bytes:
        raise ValueError('existing batch source register differs; preserve it and use another batch directory')
    if not register.exists():
        register.write_bytes(original_bytes)
    rel_source = os.path.relpath(source_path, root)
    one_entry = dict(entry, path=rel_source)
    registered_extraction = entry.get('extraction')
    original_extraction = (source_list.parent / registered_extraction).resolve(strict=False) if registered_extraction else None
    if original_extraction is not None and original_extraction.is_file():
        one_entry['extraction'] = os.path.relpath(original_extraction, root)
    one_source_list = root / 'source.jsonl'
    source_text = json.dumps(one_entry, ensure_ascii=False) + '\n'
    if one_source_list.exists() and one_source_list.read_text(encoding='utf-8') != source_text:
        raise ValueError('existing one-source register differs from this source; preserve it and use another batch')
    if not one_source_list.exists():
        one_source_list.write_text(source_text, encoding='utf-8')
    manifest_path = root / 'batch.json'
    manifest = None
    if manifest_path.exists():
        manifest = _batch_manifest(root)
        identity = (manifest.get('source_id'), manifest.get('edition'), manifest.get('source_sha256'),
                    manifest.get('kb_revision'))
        requested = (source_id, entry.get('edition'), source_digest, kb_revision)
        if identity != requested:
            raise ValueError('existing batch identity differs from the requested source or KB revision')
    else:
        manifest = {'schema': 'engineering-skills-source-batch/1', 'status': 'preparing',
                    'phase': 'preparing', 'source_id': source_id, 'edition': entry.get('edition'),
                    'source_sha256': source_digest, 'kb_revision': kb_revision,
                    'source_list': 'source.jsonl', 'source_register': 'source-register.jsonl',
                    'out': 'out', 'records': 'records.json', 'media': 'media.jsonl', 'review': 'review.json',
                    'source_register_sha256': hashlib.sha256(original_bytes).hexdigest()}
        if pdf_pages:
            manifest['pdf_pages'] = pdf_pages
        _batch_write(manifest_path, manifest)
    if _empty_prepared_batch(root, manifest):
        manifest.update(status='preparing', phase='preparing')
        manifest.pop('span_index_sha256', None)
        manifest.pop('prepared_source_sha256', None)
        _batch_write(manifest_path, manifest)
    if manifest.get('phase') == 'preparing':
        # An interrupted preparation keeps its page selection when the rerun omits it.
        pdf_pages = pdf_pages or manifest.get('pdf_pages')
    out_dir = root / manifest['out']
    records_path, media_path, review_path = (root / manifest[key] for key in ('records', 'media', 'review'))
    if not records_path.exists():
        _batch_write(records_path, {})
    if not media_path.exists():
        media_path.write_text('', encoding='utf-8')
    if not review_path.exists():
        _batch_write(review_path, {'language_tags': {}, 'evidence_gaps': [], 'conflicts': []})
    if manifest.get('phase') == 'pdf' and manifest.get('status') == 'awaiting-pdf':
        if pdf_pages:
            first, last = parse_pdf_pages(pdf_pages)
            import extract
            current = extract.read_json(extract.pdf_folder(root / manifest['out'], source_id) / 'plan.json')
            if current.get('page_ranges') != [[first, last]]:
                raise ValueError('finish the current PDF selection and use extend-batch-pdf to widen its page range')
        return inspect_batch(root)
    if manifest.get('phase') != 'preparing' and manifest.get('status') in ('prepared', 'ready', 'importing', 'complete',
                                                                           REFUSALS):
        if pdf_pages:
            first, last = parse_pdf_pages(pdf_pages)
            import extract
            plan_path = extract.pdf_folder(root / manifest['out'], source_id) / 'plan.json'
            current = extract.read_json(plan_path) if plan_path.is_file() else {}
            if current.get('page_ranges') != [[first, last]]:
                raise ValueError('use extend-batch-pdf to widen a prepared PDF page selection')
        current_batch = inspect_batch(root)
        if manifest['status'] == 'prepared' and current_batch.get('extraction_status') == 'unsupported':
            entry = next(item for item in read_manifest(out_dir)['files'] if item['id'] == source_id)
            _record_unsupported(root, manifest, entry)
            _batch_write(manifest_path, manifest)
        return current_batch
    import extract
    extraction_manifest = out_dir / 'manifest.json'
    if not extraction_manifest.exists() and original_extraction is not None and original_extraction.is_file():
        kind = extract.entry_class(source_path)
        if kind == 'docling':
            target = out_dir / 'docling' / f'{source_id}.json'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original_extraction.read_bytes())
            file_record = {'id': source_id, 'file': source_path.name, 'class': 'docling',
                           'source_sha256': source_digest, 'metadata': {key: entry.get(key) for key in
                           ('title', 'publisher', 'edition', 'url', 'download_url', 'licence') if entry.get(key)},
                           'docling': f'docling/{source_id}.json',
                           'docling_sha256': acquire.sha256_file(target)}
            if source_path.suffix.lower() == '.pdf':
                file_record['pdf'] = extract.pdf_record(source_path)
                file_record['pdf_gaps'] = {}
                file_record['conversion'] = {'status': 'complete', 'failed_pages': [], 'ocr_pages': [],
                                             'notes': ['document of the key extraction of the source list']}
            _batch_write(extraction_manifest, {'files': [file_record]})
    # A page selection needs the windows. The windows also take a PDF without a complete conversion.
    extract.main(one_source_list, out_dir, pdf_route='windows' if pdf_pages else extract.default_pdf_route())
    extraction = extract.read_manifest(out_dir)
    reason = next((row.get('reason') for row in reversed(extract.check_log(out_dir))
                   if row.get('id') == source_id and row.get('run') == extraction.get('run')
                   and row.get('status') == acquire.INVALID_SOURCE), None)
    extracted = _selected_extraction(extraction, manifest, reason)
    if pdf_pages and (not extracted or not extracted.get('pdf')):
        raise ValueError('--pdf-pages requires a PDF source')
    if extracted and extracted.get('pdf') and (pdf_pages or not extracted.get('docling')):
        selected_pages = [parse_pdf_pages(pdf_pages)] if pdf_pages else None
        if selected_pages:
            if selected_pages[0][1] > extracted['pdf']['pages']:
                raise ValueError(f"PDF page range ends after the source's last physical page {extracted['pdf']['pages']}")
            extraction_manifest = extract.read_manifest(out_dir)
            selected_entry = next(item for item in extraction_manifest['files'] if item['id'] == source_id)
            selected_entry['pdf_page_selection'] = True
            selected_entry['docling'] = None
            for key in ('docling_sha256', 'pdf_gaps', 'pdf_content', 'conversion'):
                selected_entry.pop(key, None)
            extract.write_json(out_dir / 'manifest.json', extraction_manifest, 2)
        extract.plan(out_dir, page_ranges=selected_pages)
        windows = extract.open_windows(out_dir)
        manifest['status'] = 'awaiting-pdf'
        manifest['phase'] = 'pdf'
        manifest['prepared_source_sha256'] = source_digest
        _batch_write(manifest_path, manifest)
        return inspect_batch(root) | {'pdf_windows': windows}
    # Structured sources produce rows and have no Docling spans. Text sources and converted PDFs produce span files here.
    if extracted and extracted.get('pdf'):
        extract.plan(out_dir)
    try:
        index = write_spans(out_dir)
    except (OSError, KeyError) as error:
        raise ValueError(f'source extraction has no complete span map: {error}') from error
    _record_unsupported(root, manifest, extracted)
    _original_locations(root, manifest, extracted, source_path)
    if extracted and extracted.get('pdf'):
        _record_pdf_review(root, manifest, extracted.get('pdf_gaps'))
    manifest['status'] = 'prepared'
    manifest['phase'] = 'prepared'
    manifest['prepared_source_sha256'] = source_digest
    manifest['span_index_sha256'] = acquire.sha256_file(out_dir / MAP_INDEX)
    _batch_write(manifest_path, manifest)
    return inspect_batch(root)


def _refused_records(manifest):
    """The recorded refusal of records of the pinned records.json by an import, or None. The key records of the refusal
    holds each refused record. A receipt of an earlier version has no such key: that import loaded no record."""
    pinned = manifest.get('artifact_sha256', {}).get('records')
    for target in manifest.get('import_paths', {}).values():
        refusal = manifest['import_targets'][target].get('records_refused')
        if refusal and refusal['records_sha256'] == pinned:
            return refusal
    return None


def _check_correction(manifest, records):
    """Refuse corrected records that change or lack a record which a destination holds."""
    states = [manifest['import_targets'][target] for target in manifest.get('import_paths', {}).values()]
    if not any(state.get('records_refused') for state in states):
        raise ValueError('no import recorded a refusal of the reviewed records: run import-batch with the reviewed '
                         'records.json before a correction')
    given = _digests(records)
    for state in states:
        if 'loaded_records' in state:
            held = {digest for digest in state['loaded_records'] if digest.split(':')[0] not in
                    ('edition_evidence', 'review_gaps', 'media')}
            if held - given:
                lists = ', '.join(sorted({digest.split(':')[0] for digest in held - given}))
                raise ValueError(f'the corrected records.json changes or lacks {len(held - given)} records that a '
                                 f'destination holds, of the lists {lists}. A correction changes the refused records '
                                 'only. A separate batch can hold another version of a loaded record.')
        elif state['phase'] != 'source-loaded':
            raise ValueError('another destination holds the reviewed records: prepare a separate batch for the correction')
        elif not state.get('records_refused'):
            raise ValueError('no import recorded a refusal of the reviewed records in one destination: run '
                             'import-batch with the reviewed records.json before a correction')


def inspect_batch(batch, *, corrected=False):
    """Read and validate a batch manifest and its worker artifacts without writing any file or database.
    corrected: mark_batch_ready reads corrected records, so the pinned digest of records.json does not apply."""
    root = _batch_root(batch)
    manifest = _batch_manifest(root)
    _batch_source(root, manifest)
    if manifest['phase'] == 'preparing':
        raise ValueError('batch preparation did not finish: run prepare-batch again with the same source list, '
                         'source ID, KB revision and batch directory')
    for key in ('records', 'review'):
        path = root / manifest[key]
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'batch artifact {key} is missing or unsafe')
        value = json.loads(path.read_text(encoding='utf-8'))
        if key == 'records':
            records = value
            if not isinstance(records, dict):
                raise ValueError('records artifact must contain an ontology.load JSON object')
    media = root / manifest['media']
    if media.is_symlink() or not media.is_file():
        raise ValueError('batch media artifact is missing or unsafe')
    media_rows = [json.loads(line) for line in media.read_text(encoding='utf-8').splitlines() if line.strip()]
    for key in ('records', 'media', 'review'):
        expected = manifest.get('artifact_sha256', {}).get(key)
        if corrected and key == 'records':
            continue
        if expected and acquire.sha256_file(root / manifest[key]) != expected:
            raise ValueError(f'batch artifact {key} changed after coordinator review')
    out = root / manifest['out']
    extraction_path = out / 'manifest.json'
    if extraction_path.is_symlink() or not extraction_path.is_file():
        raise ValueError('batch extraction manifest is missing or unsafe')
    extraction_manifest = json.loads(extraction_path.read_text(encoding='utf-8'))
    extracted = _selected_extraction(extraction_manifest, manifest)
    for path_key, digest_key in (('docling', 'docling_sha256'), ('rows', 'rows_sha256')):
        rel = extracted.get(path_key)
        if not rel:
            continue
        rel_path = Path(rel)
        artifact = out / rel_path
        if (rel_path.is_absolute() or '..' in rel_path.parts or artifact.is_symlink() or
                not artifact.resolve(strict=False).is_relative_to(out.resolve()) or not artifact.is_file()):
            raise ValueError(f'extraction {path_key} path is missing or escapes the batch')
        expected = extracted.get(digest_key)
        if not expected or acquire.sha256_file(artifact) != expected:
            raise ValueError(f'extraction {path_key} digest does not match the manifest')
    span_index = out / MAP_INDEX
    if span_index.is_file():
        if span_index.is_symlink():
            raise ValueError('batch span index is unsafe')
        if manifest.get('span_index_sha256') and acquire.sha256_file(span_index) != manifest['span_index_sha256']:
            raise ValueError('batch span index changed after preparation')
        index = json.loads(span_index.read_text(encoding='utf-8'))
        span_count = sum(item.get('span_count', 0) for item in index.values())
    elif manifest.get('phase') == 'pdf':
        index, span_count = {}, 0
    else:
        raise ValueError('batch span index is missing or unsafe')
    expected_output = manifest.get('output_sha256')
    if expected_output and _batch_output_hashes(out, extracted) != expected_output:
        raise ValueError('batch extraction or span files changed after coordinator review')
    _validate_record_shape(records)
    pdf_entry = extracted if extracted.get('pdf') else None
    pdf_windows = []
    pdf_progress = None
    if pdf_entry:
        import extract
        pdf_windows = [{**window, 'output_exists': Path(window['output']).is_file()}
                       for window in extract.next_windows(out)]
        plan_path = extract.pdf_folder(out, manifest['source_id']) / 'plan.json'
        if plan_path.is_file():
            plan = extract.read_json(plan_path)
            progress = extract.read_progress(plan_path.parent, plan)
            pdf_progress = {'sequences': len(plan['sequences']),
                            'ended_sequences': sum(state['ended'] for state in progress['sequences'].values()),
                            'failed_pages': sum(len(state['failed_pages']) for state in progress['sequences'].values()),
                            'recovery': progress.get('recovery')}
    projection_passages = _validate_source_projection(records, root, manifest)
    _ensure_projection_passages(records, projection_passages)
    annotation_warnings = _annotation_warnings(records)
    coverage = pdf_coverage(out, manifest['source_id']) if pdf_entry and (extract.pdf_folder(out, manifest['source_id']) / 'plan.json').is_file() else None
    has_catalog_preflight = 'catalog_preflight' in manifest
    catalog_checks = manifest.get('catalog_preflight', {'passage_ids': [], 'source_statement_ids': []})
    catalog_required = bool(catalog_checks.get('passage_ids') or catalog_checks.get('source_statement_ids'))
    catalog_verified = manifest.get('phase') in ('source-loaded', 'records-loaded', 'complete')
    catalog_status = ('verified' if catalog_verified else
                      'required_before_import' if catalog_required else
                      'not_required' if has_catalog_preflight else 'not_recorded')
    result = {'batch': str(root), 'status': manifest['status'], 'phase': manifest['phase'],
            'source_id': manifest['source_id'], 'edition': manifest['edition'],
            'source_sha256': manifest['source_sha256'], 'kb_revision': manifest['kb_revision'],
            'source_register_sha256': manifest['source_register_sha256'],
            'extraction': {'class': extracted.get('class'), 'file': extracted.get('file'),
                           'source_sha256': extracted.get('source_sha256'),
                           'docling': extracted.get('docling'), 'docling_sha256': extracted.get('docling_sha256'),
                           'rows': extracted.get('rows'), 'rows_sha256': extracted.get('rows_sha256'),
                           'pdf_gaps': extracted.get('pdf_gaps')},
            'span_count': span_count, 'records': manifest['records'], 'media_rows': len(media_rows),
            'annotation_warnings': annotation_warnings,
            'catalog_preflight': {'status': catalog_status, **catalog_checks},
            'review': manifest['review'], 'extraction_errors': extraction_manifest.get('errors', []),
            'pdf_windows': pdf_windows, 'pdf_progress': pdf_progress, 'pdf_coverage': coverage}
    if extracted.get('class') == 'unsupported':
        result['extraction_status'] = 'unsupported'
        result['extraction_errors'] = result['extraction_errors'] + _unsupported_errors(extracted)
    no_text = _no_text_errors(out, extracted)
    if no_text:
        result['extraction_status'] = 'unavailable'
        result['extraction_errors'] = result['extraction_errors'] + no_text
    if pdf_entry:
        result['semantic_classification'] = 'unverified'
    if 'source_locations' in manifest:
        locations = out / 'spans' / 'source-locations.json'
        if (locations.is_symlink() or not locations.is_file() or not locations.resolve().is_relative_to(root)
                or acquire.sha256_file(locations) != manifest['source_locations']['sha256']):
            raise ValueError('original source locations changed after preparation')
        result['source_locations'] = manifest['source_locations']
    if extracted.get('source_gaps'):
        result['extraction_status'] = 'partial' if span_count or extracted.get('rows') else 'unavailable'
        result['extraction_errors'] = result['extraction_errors'] + [
            {'step': 'extract', 'source': extracted['id'], 'record': None, 'reason': gap}
            for gap in extracted['source_gaps']]
    rejected_recovery = (pdf_progress or {}).get('recovery') or {}
    retry_state = manifest.get('pdf_recovery_retry') or {}
    if (manifest.get('phase') == 'prepared' and manifest.get('status') == 'prepared' and
            (rejected_recovery.get('defects') or retry_state.get('status') == 'pending')):
        result['pdf_recovery_errors'] = rejected_recovery.get('defects', [])
        result['pdf_recovery_retry'] = 'retry-batch-pdf-recovery'
    result['next_action'] = {'awaiting-pdf': 'advance-batch-pdf', 'ready': 'import-batch',
                             'importing': 'import-batch'}.get(manifest['status'])
    if manifest['status'] == 'prepared':
        result['next_action'] = 'prepare-batch' if no_text else result.get('pdf_recovery_retry') or 'mark-batch-ready'
    refused = _refused_records(manifest)
    if refused:
        result['records_error'] = refused['error']
        result['refused_records'] = refused.get('records', [])
        result['next_action'] = 'mark-batch-ready'
    elif manifest.get('refused_records') and manifest['status'] in ('ready', 'importing'):
        result['records_error'] = _refusal_text(manifest['refused_records'])
        result['refused_records'] = manifest['refused_records']
    defects = _record_defects(records, manifest['source_id'])
    if defects and manifest['status'] in ('awaiting-pdf', 'prepared'):
        result['records_error'], result['refused_records'] = _refusal_text(defects), defects
    if manifest.get('incomplete_records'):
        result['incomplete_records'] = manifest['incomplete_records']
    records = _without(records, defects)
    result['record_counts'] = _record_counts(records)
    result['unresolved_subjects'] = _unresolved_subjects(records)
    if coverage:
        result['page_stages'], result['page_errors'] = _page_stages(
            out, manifest, records, media_rows, bool(result.get('pdf_recovery_retry')))
    return result


def advance_batch_pdf(batch):
    """Advance the existing PDF window, recovery, assembly and span workflow for one worker batch."""
    root = _batch_root(batch)
    manifest = _batch_manifest(root)
    if manifest.get('phase') != 'pdf' or manifest.get('status') != 'awaiting-pdf':
        raise ValueError('batch is not waiting for PDF window extraction')
    _batch_source(root, manifest)
    import extract
    out = root / manifest['out']
    source_id = manifest['source_id']
    for window in extract.next_windows(out):
        if Path(window['output']).is_file():
            extract.record_result(window, extract.check_output(window))
    windows = extract.open_windows(out)
    if windows:
        return inspect_batch(root) | {'pdf_windows': windows}
    folder = extract.pdf_folder(out, source_id)
    plan = extract.read_json(folder / 'plan.json')
    progress = extract.read_progress(folder, plan)
    if not all(state['ended'] for state in progress['sequences'].values()):
        return inspect_batch(root)
    prior_manifest = extract.read_manifest(out)
    prior_entry = next((entry for entry in prior_manifest['files'] if entry['id'] == source_id), {})
    prior_gaps = prior_entry.get('pdf_gaps')
    extract.stitch(out, source_id)
    recovery = extract.recovery_input(out, source_id)
    recovered = extract.recovery_state(out, source_id)
    if recovery and recovered is None:
        if Path(recovery['output']).is_file():
            extract.check_recovery(out, source_id)
            recovered = extract.recovery_state(out, source_id)
        else:
            recovery = extract.open_recovery(out, source_id)
            if recovery:
                return inspect_batch(root) | {'pdf_recovery': recovery}
    recovery_defects = recovered.get('defects') if recovery and recovered else None
    gaps = extract.assemble(out, source_id)
    index = write_spans(out, preserve_pdf_spans=bool(recovery and recovered and not recovery_defects))
    span_count = sum(item.get('span_count', 0) for item in index.values())
    if span_count <= 0:
        raise ValueError('PDF assembly produced no passage spans; batch remains resumable and cannot become ready')
    if recovery and recovered and not recovery_defects and prior_gaps:
        review_path = root / manifest['review']
        review = json.loads(review_path.read_text(encoding='utf-8'))
        prior_record = {'source_id': source_id, 'pdf_gaps': prior_gaps}
        review['evidence_gaps'] = [item for item in review.get('evidence_gaps', []) if item != prior_record]
        _batch_write(review_path, review)
    _record_pdf_review(root, manifest, gaps)
    manifest['status'] = 'prepared'
    manifest['phase'] = 'prepared'
    manifest.pop('pdf_recovery_retry', None)
    manifest['span_index_sha256'] = acquire.sha256_file(out / MAP_INDEX)
    _batch_write(root / 'batch.json', manifest)
    result = inspect_batch(root)
    if recovery_defects:
        result['pdf_recovery_errors'] = recovery_defects
        result['pdf_recovery_retry'] = 'retry-batch-pdf-recovery'
    return result


def retry_batch_pdf_recovery(batch):
    """Rebuild the recovery context and recheck a corrected artifact before a PDF batch becomes ready."""
    root = _batch_root(batch)
    manifest = _batch_manifest(root)
    phase, status = manifest.get('phase'), manifest.get('status')
    if not ((phase == 'pdf' and status == 'awaiting-pdf') or
            (phase == 'prepared' and status == 'prepared')):
        raise ValueError('PDF recovery retry requires a waiting or prepared batch that is not ready')
    _batch_source(root, manifest)
    import extract
    out = root / manifest['out']
    source_id = manifest['source_id']
    previous = extract.recovery_state(out, source_id)
    retry_state = manifest.get('pdf_recovery_retry') or {}
    if not ((previous and previous.get('defects')) or retry_state.get('status') == 'pending'):
        raise ValueError('PDF recovery retry requires a rejected recovery artifact')
    recovery = extract.recovery_input(out, source_id)
    if recovery is None or not Path(recovery['output']).is_file():
        raise ValueError('rejected PDF recovery artifact is unavailable')
    folder = extract.pdf_folder(out, source_id)
    progress = extract.read_progress(folder, extract.read_json(folder / 'plan.json'))
    if previous:
        history = progress.setdefault('recovery_attempts', [])
        if previous not in history:
            history.append(previous)
    progress.pop('recovery_cuts', None)
    extract.write_json(folder / 'progress.json', progress)
    manifest['pdf_recovery_retry'] = {'status': 'pending', 'from_phase': phase}
    _batch_write(root / 'batch.json', manifest)
    refreshed = extract.open_recovery(out, source_id)
    if refreshed is None:
        raise ValueError('PDF recovery input is no longer available')
    defects = extract.check_recovery(out, source_id)
    if defects:
        manifest['pdf_recovery_retry'] = {'status': 'rejected', 'from_phase': phase}
        _batch_write(root / 'batch.json', manifest)
        return inspect_batch(root) | {'pdf_recovery_errors': defects}
    if phase == 'prepared':
        manifest['status'] = 'awaiting-pdf'
        manifest['phase'] = 'pdf'
        _batch_write(root / 'batch.json', manifest)
    return advance_batch_pdf(root)


def extend_batch_pdf(batch, pages):
    """Widen a completed selected PDF range and return new worker windows without replacing prior progress."""
    root = _batch_root(batch)
    manifest = _batch_manifest(root)
    if manifest.get('phase') != 'prepared' or manifest.get('status') != 'prepared':
        raise ValueError('finish the current batch before widening its selected PDF range')
    first, last = parse_pdf_pages(pages)
    _batch_source(root, manifest)
    out = root / manifest['out']
    extraction_path = out / 'manifest.json'
    extraction_manifest = json.loads(extraction_path.read_text(encoding='utf-8'))
    selected = [item for item in extraction_manifest.get('files', []) if item.get('id') == manifest['source_id']]
    if len(selected) != 1 or not selected[0].get('pdf'):
        raise ValueError('batch must contain exactly one selected PDF source')
    if not selected[0].get('pdf_page_selection'):
        raise ValueError('prepare the PDF batch with --pdf-pages before widening its range')
    import extract
    extract.extend_page_selection(out, manifest['source_id'], first, last)
    manifest.pop('output_sha256', None)
    manifest.pop('artifact_sha256', None)
    manifest['status'] = 'awaiting-pdf'
    manifest['phase'] = 'pdf'
    _batch_write(root / 'batch.json', manifest)
    windows = extract.open_windows(out)
    return inspect_batch(root) | {'pdf_windows': windows}


def _batch_span_rows(out, source_id):
    """The accepted local spans of one source, keyed by stable passage ID."""
    rows = {}
    for text in source_texts(out):
        if text['source'] != source_id:
            continue
        path = Path(out) / 'spans' / f"{text['text']}.spans.json"
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(Path(out).resolve()):
            raise ValueError('source span file is missing or unsafe')
        record = json.loads(path.read_text(encoding='utf-8'))
        if record.get('source') != source_id or record.get('text_sha256') != text['text_sha256']:
            raise ValueError('source span file identity differs from the extraction manifest')
        for span in record.get('spans', []):
            passage_id = span.get('passage_id')
            if not isinstance(passage_id, str) or not passage_id or passage_id in rows:
                raise ValueError('source span map has a missing or duplicate passage ID')
            rows[passage_id] = span
    return rows


def _selected_pdf_pages(coverage):
    if not coverage:
        return None
    return {page for first, last in coverage['selected'] for page in range(first, last + 1)}


def _validate_manual_passages(records, source_id, span_rows, coverage=None, db=None):
    """Validate additive passage identities against this source and its selected page range."""
    manual = records.get('passages', [])
    if not isinstance(manual, list):
        raise ValueError('records.passages must be a list')
    prefix = f'psg:{source_id}:'
    selected_pages = _selected_pdf_pages(coverage)
    seen = set()
    composite = set()
    expected = {}
    for row in manual:
        allowed = {'passage_id', 'section_id', 'statement_id', 'ordinal', 'locator', 'summary', 'span_sha256'}
        if not isinstance(row, dict) or row.keys() - allowed:
            raise ValueError('manual passage has unknown fields or is not an object')
        passage_id, section_id, locator = row.get('passage_id'), row.get('section_id'), row.get('locator')
        if not isinstance(passage_id, str) or not passage_id.startswith(prefix) or passage_id in span_rows:
            raise ValueError('manual passage ID must be new and use the selected source prefix')
        if passage_id in seen:
            raise ValueError(f'manual passage ID is duplicated: {passage_id}')
        seen.add(passage_id)
        if section_id != 'sec:' + source_id:
            raise ValueError('manual passage must cite the selected source section')
        if not isinstance(locator, str) or not locator.strip() or len(locator) > 1024:
            raise ValueError('manual passage needs a bounded nonempty locator')
        ordinal = row.get('ordinal', 0)
        if type(ordinal) is not int or ordinal < 0:
            raise ValueError('manual passage ordinal must be a nonnegative integer')
        identity = (section_id, ordinal, locator)
        if identity in composite:
            raise ValueError('manual passages repeat a section, ordinal and locator identity')
        composite.add(identity)
        digest = row.get('span_sha256')
        if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('manual passage span_sha256 must contain 64 lowercase hexadecimal characters')
        summary = row.get('summary')
        if summary is not None and (not isinstance(summary, str) or len(summary) > 200000 or '\x00' in summary):
            raise ValueError('manual passage summary must be bounded text')
        page_match = re.fullmatch(r'PDF physical page ([1-9][0-9]*)', locator)
        if coverage is not None:
            if page_match is None or int(page_match.group(1)) not in selected_pages:
                raise ValueError('manual PDF passage locator must name a selected physical page')
        wanted = (section_id, row.get('statement_id'), ordinal, locator, summary, digest)
        expected[passage_id] = wanted
        if db is not None:
            old = db.execute('SELECT section_id,statement_id,ordinal,locator,summary,span_sha256 '
                             'FROM src_source_passage WHERE passage_id=?', (passage_id,)).fetchone()
            if old:
                stable = (old[0], old[1], old[2], old[3])
                if stable != wanted[:4] or any(old[index] is not None and wanted[index] is not None
                                               and old[index] != wanted[index] for index in (4, 5)):
                    raise ValueError(f'manual passage {passage_id} conflicts with its stored identity')
            old_identity = db.execute('SELECT passage_id FROM src_source_passage '
                                      'WHERE section_id=? AND ordinal=? AND locator=?', identity).fetchone()
            if old_identity and old_identity[0] != passage_id:
                raise ValueError('manual passage section, ordinal and locator conflict with a stored passage')
    return expected


def _read_media_rows(path):
    try:
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f'media artifact is invalid JSON Lines: {error}') from error


def _validate_record_shape(data):
    allowed = {'namespaces','passages','domains','entities','meanings','forms','occurrences','facts','rules',
               'extractions','decisions','decision_reviews','edition_watch','candidates','source_projection'}
    if not isinstance(data, dict) or data.keys() - allowed:
        raise ValueError('records artifact must use the ontology.load fields')
    if not isinstance(data.get('namespaces', {}), dict):
        raise ValueError('records.namespaces must be an object')
    for field in allowed - {'namespaces'}:
        if field == 'source_projection':
            continue
        rows = data.get(field, [])
        if not isinstance(rows, list):
            raise ValueError(f'records.{field} must be a list of objects')


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _json_pointer_value(document, pointer):
    """Resolve one RFC 6901 JSON Pointer against a parsed JSON document."""
    if not isinstance(pointer, str) or not pointer.startswith('/') or len(pointer) > 1010:
        raise ValueError('source projection pointer must be a bounded RFC 6901 path starting with /')
    current = document
    for raw in pointer[1:].split('/'):
        if re.search(r'~(?![01])', raw):
            raise ValueError('source projection pointer has invalid RFC 6901 escaping')
        token = raw.replace('~1', '/').replace('~0', '~')
        if isinstance(current, dict):
            if token not in current:
                raise ValueError(f'source projection pointer does not exist: {pointer}')
            current = current[token]
        elif isinstance(current, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', token) or int(token) >= len(current):
                raise ValueError(f'source projection pointer has an invalid array index: {pointer}')
            current = current[int(token)]
        else:
            raise ValueError(f'source projection pointer crosses a scalar value: {pointer}')
    return current


def _projection_rows(projection, source_id, source_path, source_sha256):
    if not isinstance(projection, dict) or set(projection) != {'source_sha256', 'projection_sha256', 'rows'}:
        raise ValueError('records.source_projection needs source_sha256, projection_sha256 and rows')
    if projection['source_sha256'] != source_sha256:
        raise ValueError('source projection source digest differs from the original source')
    rows = projection['rows']
    if not isinstance(rows, list) or not rows:
        raise ValueError('source projection rows must be a nonempty ordered list')
    canonical = _canonical_json(rows).encode('utf-8')
    expected_projection_sha256 = hashlib.sha256(canonical).hexdigest()
    if projection['projection_sha256'] != expected_projection_sha256:
        raise ValueError('source projection digest differs from its ordered pointer rows')
    def unique_object(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError(f'JSON source repeats object key {key!r}')
            value[key] = item
        return value

    def invalid_constant(name):
        raise ValueError(f'JSON source contains invalid numeric constant {name}')

    try:
        source_bytes = Path(source_path).read_bytes()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f'JSON Pointer projections require a readable JSON source: {error}') from error
    if hashlib.sha256(source_bytes).hexdigest() != source_sha256:
        raise ValueError('JSON source bytes differ from the batch source digest during pointer validation')
    try:
        source_text = source_bytes.decode('utf-8-sig')
        document = json.loads(source_text, object_pairs_hook=unique_object, parse_constant=invalid_constant)
    except UnicodeDecodeError as error:
        raise ValueError(f'JSON Pointer projections require UTF-8 source bytes: {error}') from error
    except json.JSONDecodeError as error:
        raise ValueError(f'JSON Pointer projections require valid JSON source bytes: {error}') from error
    seen = set()
    result = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'pointer', 'value'}:
            raise ValueError('each source projection row needs exactly pointer and value')
        pointer = row['pointer']
        if pointer in seen:
            raise ValueError(f'source projection repeats JSON Pointer {pointer!r}')
        seen.add(pointer)
        actual = _json_pointer_value(document, pointer)
        if _canonical_json(actual) != _canonical_json(row['value']):
            raise ValueError(f'source projection value differs from original at JSON Pointer {pointer}')
        value_text = _canonical_json(actual)
        if len(value_text) > 200000:
            raise ValueError(f'source projection value exceeds 200000 characters at JSON Pointer {pointer}')
        pointer_hash = hashlib.sha256(pointer.encode('utf-8')).hexdigest()
        result.append({'passage_id': f"psg:{source_id}:json-pointer-{pointer_hash[:24]}",
                       'locator': f'JSON Pointer {pointer}', 'summary': f'JSON value: {value_text}',
                       'span_sha256': hashlib.sha256(value_text.encode('utf-8')).hexdigest(),
                       'ordinal': int(pointer_hash[:15], 16)})
    return result


def _validate_source_projection(records, root, manifest):
    if 'source_locations' in manifest:
        prefix = f"psg:{manifest['source_id']}:original-"
        selection = records.get('source_projection')
        keys = selection.get('location_keys', []) if isinstance(selection, dict) else []
        if not isinstance(keys, list):
            raise ValueError('location_keys must be a list')
        selected = {prefix + key for key in keys if isinstance(key, str)}
        for row in records.get('passages', []):
            passage_id = row.get('passage_id') if isinstance(row, dict) else None
            if isinstance(passage_id, str) and passage_id.startswith(prefix) and passage_id not in selected:
                raise ValueError(f'original passage lacks a current reviewed selection: {passage_id}')
    if 'source_projection' not in records:
        return []
    source_list = root / manifest['source_list']
    entries = acquire.read_source_list(source_list)
    entry = entries[0]
    source_path = acquire.entry_path(source_list, entry).resolve(strict=True)
    selection = records['source_projection']
    if isinstance(selection, dict) and 'location_keys' in selection:
        import source_locations
        if 'source_locations' not in manifest or acquire.sha256_file(source_path) != manifest['source_sha256']:
            raise ValueError('original location projection requires a matching prepared source')
        # Regenerate candidate text from the source rather than trusting editable review artifacts.
        original = source_locations.inventory(source_path, manifest['source_id'], manifest['source_sha256'], {})
        return source_locations.reviewed_passages(original, selection)
    rows = _projection_rows(records['source_projection'], manifest['source_id'], source_path,
                            manifest['source_sha256'])
    return [{**row, 'section_id': 'sec:' + manifest['source_id']} for row in rows]


def _ensure_projection_passages(records, projected):
    if not projected:
        return
    passages = records.setdefault('passages', [])
    if not isinstance(passages, list):
        raise ValueError('records.passages must be a list')
    existing = {row.get('passage_id'): row for row in passages if isinstance(row, dict)}
    for row in projected:
        previous = existing.get(row['passage_id'])
        if previous is not None and previous != row:
            raise ValueError(f"projected passage {row['passage_id']} conflicts with records.passages")
        if previous is None:
            passages.append(row)


def _check_source_wording(out, source, records, review, spans, projected=(), manual=None):
    """Check cited extracted text before sealing or importing a reviewed batch."""
    normalized = None
    originals = {}
    for item in projected:
        text = item['summary']
        if item['locator'].startswith('JSON Pointer '):
            encoded = text.removeprefix('JSON value: ')
            value = json.loads(encoded)
            text = value if isinstance(value, str) else encoded
        originals[item['passage_id']] = text
    for field in ('forms', 'meanings', 'facts'):
        for index, row in enumerate(records.get(field, ())):
            if not isinstance(row, dict):
                continue
            pid = row.get('passage_id')
            values = _wording_values(field, row)
            if not values or field == 'facts' and pid is None:      # the row gets the reason that it cites no passage
                continue
            drawing = False
            if isinstance(pid, str) and pid in originals:
                text = originals[pid]
            elif isinstance(pid, str) and pid in (manual or {}):
                _, _, _, locator, text, pinned = manual[pid]
                if (not text or not re.fullmatch(r'PDF physical page [1-9][0-9]*', locator)
                        or hashlib.sha256(text.encode()).hexdigest() != pinned):
                    raise ValueError(f'source wording needs a pinned manual page summary for {pid}')
                drawing = True
            elif isinstance(pid, str) and pid in spans:
                if normalized is None:
                    entry = next(item for item in source_texts(out) if item['source'] == source)
                    digest, _, _, _, normalized = cut_text(entry['path'])
                    if digest != entry['text_sha256']:
                        raise ValueError('source wording extraction digest differs from the manifest')
                span = spans[pid]
                text = normalized[span['start']:span['end']]
                if hashlib.sha256(text.encode()).hexdigest() != span['span_sha256']:
                    raise ValueError(f'source wording span digest differs for {pid}')
            else:
                raise ValueError(f'source wording requires an extracted or projected passage for {field}[{index}]: {pid}')
            if not drawing:
                if field == 'forms' and _exact_label(text, values[0]):
                    continue
                if field == 'meanings' and all(value in text for value in values):
                    continue
                if field == 'facts' and _whole_claim(text, values[0]):
                    continue
            key = _digest(field, row)
            decision = review.get('wording_reviews', {}).get(key)
            if isinstance(decision, dict):
                quote, reason = decision.get('quote'), decision.get('reason')
                if (isinstance(quote, str) and quote.strip() and _whole_claim(text, quote)
                        and isinstance(reason, str) and reason.strip()
                        and (field != 'forms' or _exact_label(quote, values[0]))
                        and (field != 'facts' or drawing or _claim_match(quote, values[0], whole=False))):
                    continue
            raise ValueError(f'source wording needs review for {field}[{index}] at {pid} ({key}). '
                             'Check the label or complete claim against the cited text.')


def _wording_values(field, row):
    if field == 'forms' and row.get('form_type') in ('canonical', 'variant'):
        values = [row.get('written_form')]
    elif field == 'meanings' and row.get('authority') == 'domain_passage':
        try:
            _, definitions, _ = ontology.meaning_definitions(row)
        except (ValueError, KeyError, TypeError):
            return []  # The ontology loader reports malformed records individually.
        values = [item['@value'] for item in json.loads(definitions)]
    elif (field == 'facts' and row.get('object_kind') == 'literal'
          and (row.get('datatype') == 'rdf:langString' or row.get('language') and not row.get('datatype'))
          and isinstance(row.get('triple'), list) and len(row['triple']) == 3):
        values = [row['triple'][2]]
    else:
        return []
    return [value for value in values if isinstance(value, str) and value.strip()]


def _exact_label(text, value):
    if passages.JAPANESE_RUN.search(value):
        return value in text
    return re.search(r'(?<!\w)' + re.escape(value) + r'(?!\w)', text) is not None


def _whole_claim(text, value):
    """Match complete sentences and lines without splitting decimal numbers."""
    return _claim_match(text, value, whole=True)


def _claim_match(text, value, *, whole):
    for match in re.finditer(re.escape(value), text):
        start, end = match.span()
        if (start and value[0].isdigit() and (text[start - 1].isdigit()
                or start >= 2 and text[start - 1] in '.,' and text[start - 2].isdigit())
                or end < len(text) and text[end].isdigit() and (value[-1].isdigit() or value.endswith(('.', ',')))
                or end + 1 < len(text) and value[-1].isdigit() and text[end] in '.,' and text[end + 1].isdigit()):
            continue
        if not whole:
            return True
        before = text[:start].rstrip(' \t')
        after = text[end:].lstrip(' \t')
        if (not before or before[-1] in '\n。！？.!?') and (
                not after or after[0] == '\n' or value[-1] in '。！？.!?'):
            return True
    return False


def _annotation_warnings(records):
    import annotation_schema
    warnings = []
    for index, fact in enumerate(records.get('facts', [])):
        if not isinstance(fact, dict) or 'annotations' not in fact:
            continue
        fields = annotation_schema.validate_annotation_fields(fact['annotations'])
        if fields:
            warnings.append({'fact_index': index, 'invalid_fields': fields})
    return warnings


def _validate_batch_media(rows, source_id, allowed_passages=None, media_root=None, db=None):
    """Apply the media writer's normalizer before source or ontology rows can commit."""
    import media_reference
    allowed_passages = allowed_passages or set()
    references = {}
    segments = {}
    catalog_checks = {'passage_ids': set(), 'source_statement_ids': set()}
    tables = ({row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
              if db is not None else set())
    for row in rows:
        normalized = media_reference.normalize(row, media_root)
        reference_key = (normalized['provider'], normalized['record_id'], normalized['revision'])
        base = {key: value for key, value in normalized.items() if key != 'segments'}
        previous = references.get(reference_key)
        if previous is not None and previous != base:
            raise ValueError('media batch repeats an identity with different metadata')
        references[reference_key] = base
        if 'media_reference' in tables:
            columns = tuple(base)
            current = db.execute('SELECT ' + ','.join(columns) + ' FROM media_reference '
                                 'WHERE provider=? AND record_id=? AND revision=?', reference_key).fetchone()
            if current is not None and dict(zip(columns, current)) != base:
                raise ValueError('media identity conflicts with a stored media reference')
        passage_id = normalized['passage_id']
        if passage_id is not None:
            if not passage_id.startswith(f'psg:{source_id}:'):
                raise ValueError('media passage_id must use the selected source prefix')
            if passage_id not in allowed_passages:
                if db is None:
                    catalog_checks['passage_ids'].add(passage_id)
                elif not db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?', (passage_id,)).fetchone():
                    raise ValueError('media passage_id must identify a stored or prepared source passage')
        statement_id = normalized['source_statement_id']
        if statement_id is not None:
            if db is None:
                catalog_checks['source_statement_ids'].add(statement_id)
            elif not db.execute('SELECT 1 FROM source_statement WHERE statement_id=?', (statement_id,)).fetchone():
                raise ValueError('media source_statement_id must identify a stored source statement')
        for segment in normalized['segments']:
            old_segment = segments.get(segment['segment_id'])
            if old_segment is not None and old_segment != segment:
                raise ValueError('media batch repeats a segment ID with different metadata')
            segments[segment['segment_id']] = segment
            if 'media_segment' in tables:
                columns = tuple(segment) + ('media_reference_id',)
                values = {**segment, 'media_reference_id': base['media_reference_id']}
                current = db.execute('SELECT ' + ','.join(columns) + ' FROM media_segment WHERE segment_id=?',
                                     (segment['segment_id'],)).fetchone()
                if current is not None and dict(zip(columns, current)) != values:
                    raise ValueError('media segment ID conflicts with a stored media segment')
    return {key: sorted(values) for key, values in catalog_checks.items()}


def mark_batch_ready(batch, media_root=None):
    """Pin the reviewed artifacts of a prepared batch. In phase source-loaded, accept a corrected records.json after
    the loader refused the pinned records: the source, the spans, media.jsonl and review.json keep their pins."""
    root = _batch_root(batch)
    with _import_lock(root):
        return _mark_batch_ready(root, media_root)


def _mark_batch_ready(root, media_root):
    manifest = _batch_manifest(root)
    _batch_source(root, manifest)
    corrected = manifest.get('phase') == 'source-loaded' or bool(_refused_records(manifest))
    if manifest.get('phase') != 'prepared' and not corrected:
        raise ValueError('batch extraction must finish before curator review')
    records = json.loads((root / manifest['records']).read_text(encoding='utf-8'))
    review = json.loads((root / manifest['review']).read_text(encoding='utf-8'))
    if not isinstance(records, dict) or not isinstance(review, dict):
        raise ValueError('records and review artifacts must contain JSON objects')
    if (set(review) - {'language_tags', 'evidence_gaps', 'conflicts', 'pdf_coverage', 'wording_reviews'} or
            not isinstance(review.get('wording_reviews', {}), dict) or
            not isinstance(review.get('language_tags', {}), dict) or
            not isinstance(review.get('evidence_gaps', []), list) or
            not isinstance(review.get('conflicts', []), list)):
        raise ValueError('review artifact needs language_tags, evidence_gaps and conflicts with matching JSON types')
    for language in review.get('language_tags', {}).values():
        acquire.language_tag(language)
    _validate_record_shape(records)
    projected = _validate_source_projection(records, root, manifest)
    before_projection_passages = len(records.get('passages', []))
    _ensure_projection_passages(records, projected)
    _validate_record_shape(records)
    if corrected:
        _check_correction(manifest, records)
    refused_records = _record_defects(records, manifest['source_id'])
    usable = _without(records, refused_records)
    lacking, incomplete_records = _check_record_keys(records, refused_records)
    refused_records += lacking
    if refused_records and len(refused_records) == sum(len(records.get(field, ())) for field in ontology.RECORD_LISTS):
        raise ValueError(f'records.json holds no record that the import can load. {_refusal_text(refused_records)}')
    inspect_batch(root, corrected=corrected)
    out = root / manifest['out']
    extraction_manifest = json.loads((out / 'manifest.json').read_text(encoding='utf-8'))
    selected = [item for item in extraction_manifest.get('files', []) if item.get('id') == manifest['source_id']]
    if len(selected) != 1:
        raise ValueError('batch extraction manifest must contain exactly the selected source ID')
    if any(error not in review.get('evidence_gaps', []) for error in _unsupported_errors(selected[0])):
        raise ValueError('unsupported extraction must stay in review.json before readiness')
    if 'source_locations' in manifest:
        original = json.loads((out / 'spans' / 'source-locations.json').read_text(encoding='utf-8'))
        gap = {'source_id': manifest['source_id'], 'source_location_gaps': original['gaps']}
        if original['gaps'] and gap not in review.get('evidence_gaps', []):
            raise ValueError('source location gaps must stay in review.json before readiness')
    coverage = None
    if selected[0].get('pdf'):
        docling = selected[0].get('docling')
        if not docling or not (out / docling).is_file() or not (out / MAP_INDEX).is_file():
            raise ValueError('PDF batch needs completed window extraction, assembly and a passage span map before readiness')
        index = json.loads((out / MAP_INDEX).read_text(encoding='utf-8'))
        if sum(item.get('span_count', 0) for item in index.values()) <= 0:
            raise ValueError('PDF batch needs at least one source passage span before readiness')
        no_text = _no_text_errors(out, selected[0])
        if no_text:
            raise ValueError(no_text[0]['reason'])
        coverage = pdf_coverage(out, manifest['source_id'])
        if review.get('pdf_coverage') != coverage or coverage['pending']:
            raise ValueError('PDF page coverage needs inspection and review before readiness')
        pdf_gaps = selected[0].get('pdf_gaps')
        if pdf_gaps:
            gap_record = {'source_id': manifest['source_id'], 'pdf_gaps': pdf_gaps}
            if gap_record not in review.get('evidence_gaps', []):
                raise ValueError('PDF recovery gaps must stay in review.json before readiness')
        import extract
        if (extract.pdf_folder(out, manifest['source_id']) / extract.WINDOW_DIR).exists():
            raise ValueError('PDF batch still contains unprocessed temporary window files')
    span_rows = _batch_span_rows(out, manifest['source_id'])
    manual_passages = _validate_manual_passages(usable, manifest['source_id'], span_rows, coverage)
    available_passages = set(span_rows) | set(manual_passages)
    local = _without(records, _record_defects(records, manifest['source_id'], available_passages))
    _check_source_wording(out, manifest['source_id'], local, review, span_rows, projected,
                          manual_passages if coverage else None)
    media_rows = _read_media_rows(root / manifest['media'])
    catalog_checks = _validate_batch_media(media_rows, manifest['source_id'],
                                           allowed_passages=available_passages, media_root=media_root)
    manifest['catalog_preflight'] = catalog_checks
    if len(records.get('passages', [])) != before_projection_passages:
        _batch_write(root / manifest['records'], records)
    refused = manifest.get('artifact_sha256', {}).get('records')
    manifest['artifact_sha256'] = {key: acquire.sha256_file(root / manifest[key])
                                   for key in ('records', 'media', 'review')}
    accepted = manifest['artifact_sha256']['records']
    if corrected and accepted != refused:
        manifest.setdefault('record_corrections', []).append({'refused_sha256': refused, 'records_sha256': accepted})
    manifest['output_sha256'] = _batch_output_hashes(out, selected[0])
    manifest['refused_records'] = refused_records
    manifest['incomplete_records'] = incomplete_records
    if corrected:
        manifest.update(status='importing', phase='source-loaded')
    else:
        manifest['status'] = 'ready'
    _batch_write(root / 'batch.json', manifest)
    return inspect_batch(root)


def preflight_batch_source(db, out, entries):
    """Reject changes to stable source identity rows before the idempotent loader skips existing keys."""
    files = {e['id']: e for e in read_manifest(out)['files']}
    text_by_source = {t['source']: t for t in source_texts(out)}
    for entry in entries:
        source_id = entry['id']
        metadata = dict((files.get(source_id) or {}).get('metadata') or {})
        metadata.update({k: v for k, v in entry.items() if v})
        document, edition = 'doc:' + source_id, 'ed:' + source_id
        # None: the batch does not state the value, so no stored value disagrees with it. No input states a publication type.
        wanted_document = (metadata.get('publisher') or None, metadata.get('title') or None)
        wanted_edition = (document, metadata.get('edition') or None, None,
                          metadata.get('download_url') or metadata.get('url') or None)
        for table, key, wanted in (('source_document', 'document_id', wanted_document),
                                   ('document_edition', 'edition_id', wanted_edition)):
            row = db.execute(f'SELECT * FROM {table} WHERE {key}=?', (document if table == 'source_document' else edition,)).fetchone()
            if row:
                names = [column[1] for column in db.execute(f'PRAGMA table_info({table})')]
                comparable = tuple(row[names.index(column)] for column in
                                   (('issuer', 'title') if table == 'source_document' else
                                    ('document_id', 'revision', 'publication_type', 'url')))
                if any(new is not None and new != old for old, new in zip(comparable, wanted)):
                    raise ValueError(f'{table} identity {document if table == "source_document" else edition} conflicts with stored metadata')
        text = text_by_source.get(source_id)
        if text:
            section = 'sec:' + source_id
            existing = db.execute('SELECT edition_id,locator FROM document_section WHERE section_id=?', (section,)).fetchone()
            if existing and tuple(existing) != (edition, 'whole document'):
                raise ValueError(f'document_section identity {section} conflicts with stored metadata')
            record = json.loads((Path(out) / 'spans' / f"{text['text']}.spans.json").read_text())
            for span in record['spans']:
                old = db.execute('SELECT section_id,ordinal,locator,span_sha256 FROM src_source_passage WHERE passage_id=?',
                                 (span['passage_id'],)).fetchone()
                wanted = (section, span['ordinal'], span['locator'], span['span_sha256'])
                if old and tuple(old) != wanted:
                    raise ValueError(f"passage {span['passage_id']} conflicts with stored source evidence")


def _review_records(manifest, review, entry):
    """Retain the review digest and each source-local finding, including repeated declarations."""
    review_hash = manifest['artifact_sha256']['review']
    source = manifest['source_id']
    edition = 'ed:' + source
    gaps = []
    for position, finding in enumerate(review.get('evidence_gaps', [])):
        fields = finding if isinstance(finding, dict) else {}
        if fields.get('source_id', source) != source or fields.get('source_sha256', manifest['source_sha256']) != manifest['source_sha256']:
            raise ValueError('review gap source or digest differs from the batch')
        locator = fields.get('source_locator', fields.get('locator', fields.get('page')))
        if locator is not None and not isinstance(locator, str):
            locator = _canonical_json(locator)
        gaps.append(dict(gap_key=ontology.identity('gap', source, manifest['source_sha256'], review_hash, str(position)),
                         edition_id=edition, source_id=source, source_sha256=manifest['source_sha256'],
                         review_sha256=review_hash, ordinal=position, gap_id=fields.get('gap_id'),
                         locator=locator, finding_json=_canonical_json(finding)))
    rights = {key: entry[key] for key in ('licence', 'license', 'rights', 'rights_notice', 'rights_locator',
                                         'rights_notice_locator', 'license_url') if entry.get(key)}
    acquisition = {key: entry[key] for key in ('url', 'download_url', 'retrieved', 'retrieved_at', 'bytes',
                                               'media_type', 'status', 'acquisition', 'acquisition_gap',
                                               'acquisition_receipt') if entry.get(key) is not None}
    evidence = dict(edition_id=edition, source_sha256=manifest['source_sha256'],
                    registration_sha256=manifest['source_register_sha256'],
                    language=entry.get('language') or review.get('language_tags', {}).get(source) or 'und',
                    rights_json=_canonical_json(rights or {'status': 'unknown'}),
                    acquisition_json=_canonical_json(acquisition or {'status': 'unknown'}))
    return dict(review_gaps=gaps, edition_evidence=[evidence])


def _keep_stored_evidence(db, records):
    """Put the stored src_edition_evidence row of the source list in the place of the row of the batch, when both rows
    hold one file digest. Returns {column: {stored, batch}} of the columns with two values."""
    evidence, = records['edition_evidence']
    columns = ontology._columns(db, 'src_edition_evidence')
    row = db.execute(f"SELECT {','.join(columns)} FROM src_edition_evidence WHERE edition_id=? AND "
                     'registration_sha256=? AND source_sha256=?',
                     [evidence[k] for k in ('edition_id', 'registration_sha256', 'source_sha256')]).fetchone(
                     ) if columns else None
    if not row:
        return {}
    stored = dict(zip(columns, row))
    records['edition_evidence'] = [stored]
    return {k: dict(stored=stored[k], batch=evidence[k]) for k in columns if k in evidence and stored[k] != evidence[k]}


def _target_key(manifest, db_path):
    path = db_path.resolve()
    identity = [str(path)]
    if path.exists():
        stat = path.stat()
        identity.extend([stat.st_dev, stat.st_ino])
    evidence = {k: manifest.get(k) for k in ('source_id', 'source_sha256', 'source_register_sha256',
                                             'edition', 'output_sha256', 'artifact_sha256', 'kb_revision')}
    return hashlib.sha256(_canonical_json([identity, evidence]).encode()).hexdigest()


def _contributions(db, phase, source, spans, section, data, media, media_root):
    """Enumerate the reviewed batch only. Do not compare other rows in the destination."""
    yield 'source_document', ('doc:' + source,)
    yield 'document_edition', ('ed:' + source,)
    if section:
        yield 'document_section', ('sec:' + source,)
    for pid in spans:
        yield 'src_source_passage', (pid,)
    if phase == 'source-loaded':
        return
    for field, table, keys in (
            ('passages', 'src_source_passage', ('passage_id',)),
            ('domains', 'kb_domain', ('domain_id',)),
            ('entities', 'kb_entity', ('entity_id',)),
            ('meanings', 'kb_meaning', ('meaning_id',)),
            ('extractions', 'src_extraction_record', ('edition_id', 'tool', 'arguments')),
            ('edition_watch', 'src_edition_watch', ('document_id',)),
            ('edition_evidence', 'src_edition_evidence', ('edition_id', 'registration_sha256')),
            ('review_gaps', 'src_review_gap', ('gap_key',))):
        for row in data.get(field, []):
            yield table, tuple(row[key] for key in keys)
    for prefix in data.get('namespaces', {}):
        yield 'kb_namespace', (prefix,)
    for row in data.get('forms', []):
        fid = ontology.form_id(row['written_form'], row.get('language'))
        yield 'kb_lexical_form', (fid,)
        yield 'kb_meaning_form', (row['meaning_id'], fid, row['form_type'])
    for row in data.get('occurrences', []):
        fid = ontology.form_id(row['written_form'], row.get('language'))
        oid = row.get('occurrence_id') or ontology.identity('occ', row.get('passage_id'), fid, row.get('start_offset'))
        yield 'kb_lexical_form', (fid,)
        yield 'src_entity_occurrence', (oid,)
        if row.get('candidate_meaning_ids') is not None:
            yield 'src_occurrence_review', (oid,)
    corrections = (ontology._literal_correction_index(db) if data.get('facts') and
                   ontology._columns(db, 'hist_record_withdrawal') else {})
    for row in data.get('facts', []):
        terms = ontology.fact_terms(row)
        # A reviewed literal correction retains the original identifier.
        ids = corrections.get(terms, set())
        if len(ids) > 1:
            raise ValueError('target_invalid: a fact matches multiple correction histories')
        yield 'kb_fact', (next(iter(ids)) if ids else ontology.reasoning.fact_id(*terms),)
    for row in data.get('rules', []):
        key = row['rule_id'], row['version']
        yield 'kb_inference_rule', key
        for index, _ in enumerate(ontology.rule_exceptions(row)):
            yield 'kb_rule_exception', (*key, index)
    for row in data.get('decisions', []):
        yield 'tmp_build_form_decision', ontology.decision_key(row)
    for row in data.get('decision_reviews', []):
        yield 'tmp_build_decision_review', (*ontology.decision_key(row), row['reviewer'])
    for row in data.get('candidates', []):
        term = ontology.normalize(row.get('term') or row['normalized'])
        yield 'tmp_build_term_candidate', (row['document_id'], term, row.get('language', ontology.UNDETERMINED))
    if phase == 'complete':
        import media_reference
        for item in media:
            row = media_reference.normalize(item, media_root)
            yield 'media_reference', (row['media_reference_id'],)
            for segment in row['segments']:
                yield 'media_segment', (segment['segment_id'],)


def _stated_fact(db, columns, row, passages):
    """The kb_fact row as the batch stated it: with the passage, the dates and the annotations of each support of the
    batch. A row with one passage keeps the form of a receipt without supports. None: a passage is no support. Without a
    passage in the batch, the row itself."""
    if not passages:
        return row
    supports = {s['passage_id']: s for s in ontology.reasoning.fact_supports(db, row[columns.index('fact_id')])}
    if not all(passage in supports for passage in passages):
        return None
    rows = [[supports[p].get(column, value) if column != 'status' else value for column, value in zip(columns, row)]
            for p in passages]
    return rows[0] if len(rows) == 1 else rows


def _verify_contributions(db, phase, inputs, saved=None, restore_missing=False):
    """Check all saved contributions before any replay. A conflict always prevents restoration.

    Another source can state a fact of the batch too: the check reads the support of the batch only. A row with a reason in
    check_errors gets no digest, because a later record can complete it."""
    if phase not in ('source-loaded', 'records-loaded', 'complete'):
        raise ValueError('target_invalid: unknown saved import phase')
    queries, hashes, missing, passages = {}, {}, [], {}
    contributions = list(_contributions(db, phase, *inputs))
    # _contributions gives one key for each fact record, in the order of the records.
    for (_, key), record in zip((c for c in contributions if c[0] == 'kb_fact'), inputs[3].get('facts', [])):
        if record.get('passage_id') not in (*passages.setdefault(key, []), None):
            passages[key].append(record['passage_id'])
    for table, key in contributions:
        source_span = table == 'src_source_passage' and key[0] in inputs[1]
        query_key = table, source_span
        if query_key not in queries:
            keys = ontology._primary_key(db, table)
            columns = ontology._columns(db, table)
            # Later review can resolve gaps and enrich extracted passages.
            if table == 'src_review_gap' and 'resolution' in columns:
                columns.remove('resolution')
            if source_span:
                columns = ['passage_id', 'section_id', 'ordinal', 'locator', 'span_sha256']
            columns.sort(key=ERROR_COLUMN.__eq__)       # last, so that an empty value can stay out
            queries[query_key] = columns, ('SELECT ' + ','.join(columns) + ' FROM ' + table + ' WHERE ' +
                                           ' AND '.join(k + '=?' for k in keys)) if keys else None
        columns, query = queries[query_key]
        row = db.execute(query, key).fetchone() if query else None
        if row is not None and columns[-1] == ERROR_COLUMN and row[-1] is None:     # a file keeps its digests when it gets this column
            row = row[:-1]
        elif row is not None and columns[-1] == ERROR_COLUMN:
            continue
        ident = hashlib.sha256(_canonical_json([table, key]).encode()).hexdigest()
        if row is not None and table == 'kb_fact':
            row = _stated_fact(db, columns, row, passages[key])
        if row is None:
            missing.append(table)
            continue
        hashes[ident] = hashlib.sha256(_canonical_json(list(row)).encode()).hexdigest()
        if saved is not None and saved.get(ident, hashes[ident]) != hashes[ident]:
            raise ValueError(f'target_invalid: {phase} contribution in {table} conflicts with stored metadata')
    if missing and not restore_missing:
        names = ', '.join(sorted(set(missing)))
        raise ValueError(f'target_missing: {phase} lacks {names}. Use --restore-missing to restore absent rows.')
    return None if missing else hashes


def _save_import_phase(root, manifest, target, destination, db, inputs, loaded=None, refused=()):
    """loaded: the digests of the records and media references that this import wrote or found. refused: the records
    that it left out."""
    hashes = _verify_contributions(db, manifest['phase'], _loaded_inputs(inputs, loaded))
    manifest.setdefault('import_paths', {})[destination] = target
    manifest.setdefault('import_targets', {})[target] = {
        'phase': manifest['phase'], 'status': manifest['status'], 'contributions': hashes}
    if loaded is not None:
        manifest['import_targets'][target]['loaded_records'] = sorted(loaded)
    if refused:
        manifest['import_targets'][target]['records_refused'] = {
            'records_sha256': manifest['artifact_sha256']['records'], 'error': _refusal_text(refused), 'records': refused}
    _batch_write(root / 'batch.json', manifest)


@contextmanager
def _import_lock(root):
    """Hold the lock of the batch manifest. An import and a readiness step of one batch do not overlap."""
    fd = os.open(root / 'import.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def import_batch(batch, db_path, kb_revision, media_root=None, *, restore_missing=False):
    """Serialize shared manifest progress even when destinations use separate writer locks."""
    root = _batch_root(batch)
    with _import_lock(root), ontology.logged_write('load_sources.import_batch', db_path, [root / 'batch.json']) as logged:
        result = _import_target(root, db_path, kb_revision, media_root, restore_missing=restore_missing)
        if logged is not None:
            receipt = _batch_manifest(root).get('import_targets', {}).get(result['import_target'], {})
            refused = (receipt.get('records_refused') or {}).get('records', [])
            waiting = sum(bool(row.get('waiting')) for row in refused)
            logged.update(written=len(receipt.get('loaded_records') or ()), refused=len(refused) - waiting, waiting=waiting)
        return result


def _import_target(batch, db_path, kb_revision, media_root=None, *, restore_missing=False):
    """Import one reviewed batch sequentially. Each committed phase resumes idempotently after interruption."""
    root = _batch_root(batch)
    manifest = _batch_manifest(root)
    if manifest.get('status') not in ('ready', 'importing', 'complete', REFUSALS):
        raise ValueError('batch must pass read-only review and be marked ready before import')
    if kb_revision != manifest.get('kb_revision'):
        raise ValueError('coordinator KB revision does not match the batch provenance')
    db_path = Path(db_path).resolve()
    lock_path = Path(str(db_path) + '.source-batch.lock')
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        manifest = _batch_manifest(root)
        if (manifest.get('status') not in ('ready', 'importing', 'complete', REFUSALS)
                or manifest.get('kb_revision') != kb_revision):
            raise ValueError('batch state or coordinator revision changed before import')
        source_list, entries, digest = _batch_source(root, manifest)
        out = root / manifest['out']
        records = json.loads((root / manifest['records']).read_text(encoding='utf-8'))
        if not isinstance(records, dict):
            raise ValueError('records artifact must contain an ontology.load JSON object')
        # Verify every worker and curator artifact immediately before opening the canonical writer. This check also
        # runs on retries after a committed phase, so the accepted batch cannot change between phases.
        inspect_batch(root)
        projected = _validate_source_projection(records, root, manifest)
        _ensure_projection_passages(records, projected)
        target = _target_key(manifest, db_path)
        destination = hashlib.sha256(str(db_path).encode()).hexdigest()
        previous = manifest.get('import_paths', {}).get(destination, target)
        state = manifest.get('import_targets', {}).get(previous, {})
        manifest['phase'] = state.get('phase', 'prepared')
        manifest['status'] = state.get('status', 'ready')
        review = json.loads((root / manifest['review']).read_text(encoding='utf-8'))
        span_rows = _batch_span_rows(out, entries[0]['id'])
        usable = _without(records, _record_defects(records, entries[0]['id']))
        provenance = _review_records(manifest, review, entries[0])
        ontology_records = {key: value for key, value in records.items() if key != 'source_projection'}
        ontology_records.update(provenance)
        source_load, evidence_differs = None, {}
        try:
            db = ontology.open_db(db_path, 'load')
        except ValueError as error:
            if state and not db_path.exists():
                raise ValueError('target_missing: initialize the destination before restoring this batch') from error
            raise
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                if state and not ontology._columns(db, 'source_document'):
                    raise ValueError('target_missing: initialize the destination before restoring this batch')
                extracted = next(item for item in read_manifest(out)['files'] if item['id'] == entries[0]['id'])
                coverage = pdf_coverage(out, entries[0]['id']) if extracted.get('pdf') else None
                media_rows = _read_media_rows(root / manifest['media'])
                section = records.get('source_projection') or any(
                    text['source'] == entries[0]['id'] for text in source_texts(out))
                inputs = (entries[0]['id'], span_rows, section, ontology_records, media_rows, media_root)
                if state:
                    saved = state.get('contributions')
                    if not saved and not restore_missing:
                        raise ValueError('target_invalid: legacy receipt lacks contribution hashes. '
                                         'Use --restore-missing to reapply the reviewed batch.')
                    receipt = _verify_contributions(db, manifest['phase'],
                                                    _loaded_inputs(inputs, state.get('loaded_records')), saved,
                                                    restore_missing)
                    if receipt is None or not saved:
                        manifest.update(phase='prepared', status='ready')
                    elif (state.get('records_refused')
                          or 'loaded_records' in state and _digests(records) - set(state['loaded_records'])):
                        # Each record that the destination does not hold gets an attempt. The loaded records stay equal.
                        manifest.update(phase='source-loaded', status='importing')
                manual_passages = _validate_manual_passages(usable, entries[0]['id'], span_rows, coverage, db)
                planned_passages = set(span_rows) | set(manual_passages)
                defects = _batch_record_defects(records, db, entries[0]['id'], planned_passages)
                _check_source_wording(out, entries[0]['id'], _without(records, defects), review,
                                      span_rows, projected, manual_passages if coverage else None)
                _validate_batch_media(media_rows, entries[0]['id'], planned_passages, media_root, db)
                preflight_batch_source(db, out, entries)
                if manifest['phase'] == 'prepared':
                    source_load = load(db, out, entries, stop_on_error=True)
                    if records.get('source_projection'):
                        insert(db, 'document_section', ('sec:' + entries[0]['id'], 'ed:' + entries[0]['id'],
                                                         'whole document'))
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('source batch violates foreign keys')
            if manifest['phase'] in ('prepared', 'ready'):
                manifest['phase'] = 'source-loaded'
                manifest['status'] = 'importing'
                _save_import_phase(root, manifest, target, destination, db, inputs)
            if manifest['phase'] == 'source-loaded':
                db.write_mode = None
                source_language = entries[0].get('language') or review.get('language_tags', {}).get(entries[0]['id']) or 'und'
                sources = {'ed:' + entries[0]['id']: source_language}
                if state.get('records_refused'):
                    # This attempt can commit the records, so the receipt drops the earlier refusal first.
                    _save_import_phase(root, manifest, target, destination, db, inputs)
                evidence_differs = _keep_stored_evidence(db, ontology_records)
                report = ontology.RecordLoader(db, sources).load(_without(ontology_records, defects), source_id=entries[0]['id'])
                defective = {(row['list'], row['index']): row for row in defects}
                # The loader keeps the record objects. A pair of namespaces is a new object: its prefix is the key.
                left = {line['record_id'] if line['table'] == 'kb_namespace' else id(line['record']): line
                        for line in report['refused'] + report['waiting']}
                loaded, refused = [], []
                for field in ontology.RECORD_LISTS:
                    for index, record in enumerate(ontology._records(ontology_records, field) or ()):
                        line = left.get(record[0] if field == 'namespaces' else id(record))
                        if (field, index) in defective:
                            refused.append(defective[field, index])
                        elif line is None:
                            loaded.append(_digest(field, record))
                        else:
                            refused.append(dict(list=field, index=index, record_id=line['record_id'],
                                                field=line['field'], error=line['error'], waiting=line['waiting']))
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('ontology records violate foreign keys')
                manifest['phase'] = 'records-loaded'
                _save_import_phase(root, manifest, target, destination, db, inputs, loaded, refused)
            if manifest['phase'] == 'records-loaded':
                import media_reference
                receipt = manifest['import_targets'][manifest['import_paths'][destination]]
                loaded = receipt.get('loaded_records')
                refused = [row for row in (receipt.get('records_refused') or {}).get('records', [])
                           if row['list'] != 'media']
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    for index, media in enumerate(media_rows):
                        if media.get('passage_id') and not db.execute('SELECT 1 FROM src_source_passage WHERE passage_id=?',
                                                                       (media['passage_id'],)).fetchone():
                            refused.append(dict(
                                list='media', index=index, record_id=media.get('record_id'), field='passage_id',
                                waiting=True, error=f"passage_id {media['passage_id']} is not stored"))
                            continue
                        media_reference.add_reference(db, media, media_root)
                        if loaded is not None:
                            loaded.append(_digest('media', media))
                    if db.execute('PRAGMA foreign_key_check').fetchall():
                        raise ValueError('media references violate foreign keys')
                manifest['phase'] = 'complete'
                manifest['status'] = REFUSALS if refused else 'complete'
                _save_import_phase(root, manifest, target, destination, db, inputs, loaded, refused)
            result = inspect_batch(root)
            result.update(status=manifest['status'], phase=manifest['phase'], import_target=target,
                          review_gap_count=len(provenance['review_gaps']))
            if evidence_differs:
                result['evidence_differs'] = evidence_differs
            if source_load:
                result.update({k: source_load[k] for k in ('notes', 'not_stated', 'kept', 'missing') if source_load[k]})
            return result
        finally:
            db.close()
    finally:
        os.close(lock_fd)


def _batch_record_defects(data, db, source_id, planned_passage_ids=()):
    """_record_defects with the passages of the source that the destination db or the batch holds."""
    _validate_record_shape(data)
    lower = 'psg:' + source_id + ':'
    upper = lower[:-1] + ';'
    passage_ids = {row[0] for row in db.execute(
        'SELECT passage_id FROM src_source_passage WHERE passage_id>=? AND passage_id<?', (lower, upper))}
    return _record_defects(data, source_id, passage_ids.union(planned_passage_ids))


def read_manifest(out):
    return json.loads((Path(out) / 'manifest.json').read_text())


def source_texts(out, manifest=None):
    """The DoclingDocument files of the manifest: dicts with source (the entry id), file (the file name of the
    source), text (the file name of the DoclingDocument file), path, text_sha256, key. key is ''. manifest: the content
    of manifest.json that the caller read."""
    texts = []
    for entry in (manifest or read_manifest(out))['files']:
        if entry.get('docling'):
            texts.append(dict(source=entry['id'], file=entry['file'], text=Path(entry['docling']).name,
                              path=Path(out) / entry['docling'], text_sha256=entry['docling_sha256'], key=''))
    return texts


def passage_id(source, key, ordinal):
    return f"psg:{source}:{key + ':' if key else ''}{ordinal + 1:04d}"


def cut_text(path):
    """Spans of one DoclingDocument file with the normalized line range and the page of each span.
    Returns (file SHA-256, format, heading, spans, normalized text)."""
    path = Path(path)
    text, cut = passages.spans(path, 'docling')
    out = []
    for item in cut:
        first = text.count('\n', 0, item['start'])
        last = text.count('\n', 0, item['end']) - 1
        # Source preflight includes the historical locator in passage identity. Keep
        # that field stable while exposing the exact physical locator separately.
        locator = '(front matter)' if item['key'] == '(front matter)' else item['locator']
        out.append(dict(ordinal=item['ordinal'], level=item['level'], locator=locator,
                        anchor=item['anchor'], key=item['key'], start=item['start'], end=item['end'],
                        norm_first_line=first + 1, norm_last_line=last + 1, page=item.get('page'),
                        span_sha256=item['span_sha256']))
        for field in ('physical_pages', 'physical_locator', 'page_review'):
            if field in item:
                out[-1][field] = item[field]
    return acquire.sha256_file(path), 'docling', None, out, text


def _selected_pdf_span_key(item, original_sha256, anchors, repetitions, selection):
    """Use physical provenance and exact text to identify new spans across selection workspaces."""
    locator = item.get('physical_locator') or [item['locator'], selection]
    coordinate = anchors.get(item['anchor'])
    signed = [original_sha256, locator, coordinate, item['span_sha256']]
    physical_key = hashlib.sha256(json.dumps(signed, sort_keys=True).encode()).hexdigest()
    occurrence = repetitions.get(physical_key, 0) + 1
    repetitions[physical_key] = occurrence
    return hashlib.sha256(f'{physical_key}:{occurrence}'.encode()).hexdigest()


def _selected_pdf_ordinal(key):
    # Reserve a disjoint range from old page-local ordinals and retain a signed SQLite integer.
    return (1 << 61) + (int(key[:16], 16) >> 3)


def write_spans(out, preserve_pdf_spans=False):
    """Step spans. Returns the map index (source ID -> summary), which the step writes to OUT/spans/maps/_index.json
    (MAP_INDEX) in the format of kb/ontology.py gate."""
    out = Path(out)
    spans_dir, maps_dir = out / 'spans', out / 'spans' / 'maps'
    maps_dir.mkdir(parents=True, exist_ok=True)
    index, manifest, sources = {}, read_manifest(out), {}
    for candidate in manifest['files']:
        sources.setdefault(candidate['id'], candidate)
    for entry in source_texts(out, manifest):
        digest, fmt, heading, cut, normalized = cut_text(entry['path'])
        if digest != entry['text_sha256']:
            raise ValueError(f"{entry['path']}: SHA-256 {digest} differs from manifest.json {entry['text_sha256']}")
        source = sources.get(entry['source'], {})
        pdf_source = bool(source.get('pdf'))
        if not normalized.strip() and Path(source.get('file', '')).suffix.lower() in {'.tex', '.bbl'}:
            cut = []
        if pdf_source:
            for item in cut:
                if not item.get('physical_pages'):
                    item['page_review'] = 'no page provenance'
        page_scoped = bool(source.get('pdf_page_selection'))
        preserve_previous = page_scoped or (pdf_source and preserve_pdf_spans)
        anchors = {}
        if page_scoped:
            extraction = json.loads(entry['path'].read_text(encoding='utf-8'))
            for row in extraction.get('texts', []):
                if row.get('prov'):
                    anchors[row.get('self_ref')] = [(p.get('page_no'), p.get('bbox')) for p in row['prov']]
        selection = None
        if page_scoped and any(not item.get('physical_locator') for item in cut):
            import extract
            plan_path = extract.pdf_folder(out, entry['source']) / 'plan.json'
            if plan_path.is_symlink() or not plan_path.is_file():
                raise ValueError(f'{plan_path}: selected PDF has no page-range plan')
            selection = extract.read_json(plan_path).get('page_ranges')
            if (not isinstance(selection, list) or not selection or any(
                    not isinstance(bounds, list) or len(bounds) != 2 or any(
                        type(page) is not int or page < 1 for page in bounds) or bounds[1] < bounds[0]
                    for bounds in selection)):
                raise ValueError(f'{plan_path}: selected PDF needs valid inclusive page ranges')
        span_path = spans_dir / f"{entry['text']}.spans.json"
        prior_record = json.loads(span_path.read_text(encoding='utf-8')) \
            if preserve_previous and span_path.is_file() else None
        prior = prior_record.get('spans', []) if prior_record else []
        if prior_record and (prior_record.get('source') != entry['source'] or prior_record.get('text') != entry['text']
                             or prior_record.get('format') != fmt or not isinstance(prior, list)):
            raise ValueError(f'{span_path}: prior PDF spans identify another source or extraction')
        if prior_record and prior_record.get('source_sha256') not in (None, source.get('source_sha256')):
            raise ValueError(f'{span_path}: prior PDF spans belong to a different source digest')
        if pdf_source:
            prior_ids, page_ordinals_seen = set(), set()
            for old in prior:
                if not isinstance(old, dict):
                    raise ValueError(f'{span_path}: prior PDF span is not an object')
                passage_id_value = old.get('passage_id')
                if not isinstance(passage_id_value, str) or not passage_id_value.startswith(f"psg:{entry['source']}:"):
                    raise ValueError(f'{span_path}: prior PDF passage ID belongs to another source')
                if passage_id_value in prior_ids:
                    raise ValueError(f'{span_path}: prior PDF span map repeats a passage ID')
                prior_ids.add(passage_id_value)
                if type(old.get('ordinal')) is not int or old['ordinal'] < 0:
                    raise ValueError(f'{span_path}: prior PDF span has an invalid ordinal')
                page = old.get('page')
                stable_pdf = re.fullmatch(r'psg:' + re.escape(entry['source']) + r':pdf-span-([0-9a-f]{64})',
                                          passage_id_value) if page_scoped else None
                if stable_pdf and old['ordinal'] != _selected_pdf_ordinal(stable_pdf.group(1)):
                    raise ValueError(f'{span_path}: prior PDF passage has an inconsistent stable ordinal')
                if page is not None and page_scoped and not stable_pdf:
                    match = re.fullmatch(r'psg:' + re.escape(entry['source']) +
                                         r':pdf-page-([0-9]{4,}):([0-9]{4,})', passage_id_value)
                    if (type(page) is not int or page < 1 or old.get('locator') != f'PDF physical page {page}' or
                            not match or int(match.group(1)) != page or
                            old['ordinal'] != page * 1_000_000 + int(match.group(2))):
                        raise ValueError(f'{span_path}: prior PDF passage identity conflicts with its physical page')
                    ordinal_key = (page, int(match.group(2)))
                    if ordinal_key in page_ordinals_seen:
                        raise ValueError(f'{span_path}: prior PDF page repeats a passage ordinal')
                    page_ordinals_seen.add(ordinal_key)
                if not re.fullmatch(r'[0-9a-f]{64}', old.get('span_sha256', '')):
                    raise ValueError(f'{span_path}: prior PDF span has an invalid digest')
                old.setdefault('document_sha256', prior_record.get('text_sha256'))
        prior_by_content = {}
        for item in prior:
            if item.get('span_sha256'):
                prior_by_content.setdefault((item.get('page'), item['span_sha256']), []).append(item)
        repetitions = {}
        known_ids = {item['passage_id'] for item in prior if item.get('passage_id')}
        known_locations = {(item['ordinal'], item['locator']) for item in prior
                           if type(item.get('ordinal')) is int and isinstance(item.get('locator'), str)}
        merged = []
        current_mapping = {}
        matched_prior_ids = set()
        for item in cut:
            if preserve_previous:
                page = item.get('page')
                if page_scoped and type(page) is int:
                    item['locator'] = f"PDF physical page {page}"
                stable_id = None
                if page_scoped:
                    stable_key = _selected_pdf_span_key(item, source.get('source_sha256'), anchors, repetitions, selection)
                    stable_id = f"psg:{entry['source']}:pdf-span-{stable_key}"
                matches = prior_by_content.get((page, item['span_sha256']), [])
                old = next((candidate for candidate in matches if candidate['passage_id'] == stable_id), None)
                if old is None:
                    legacy = [candidate for candidate in matches if ':pdf-span-' not in candidate['passage_id']]
                    old = next((candidate for candidate in legacy if candidate.get('key') == item.get('key')), None)
                    if old is None and legacy:
                        old = legacy[0]
                if old is not None:
                    matches.remove(old)
                if old is not None:
                    # Preserve the identity while refreshing document offsets after earlier pages are added.
                    item['passage_id'] = old['passage_id']
                    item['ordinal'] = old['ordinal']
                    matched_prior_ids.add(old['passage_id'])
                else:
                    if page_scoped:
                        item['ordinal'] = _selected_pdf_ordinal(stable_key)
                        item['passage_id'] = stable_id
                        coordinate = (item['ordinal'], item['locator'])
                        if coordinate in known_locations:
                            raise ValueError(f'{span_path}: stable PDF passage ordinal collides with existing evidence')
                        known_locations.add(coordinate)
                    else:
                        item_ordinal = item['ordinal']
                        item_id = passage_id(entry['source'], entry['key'], item_ordinal)
                        while item_id in known_ids:
                            item_ordinal += 1
                            item_id = passage_id(entry['source'], entry['key'], item_ordinal)
                        item['ordinal'], item['passage_id'] = item_ordinal, item_id
                    if item['passage_id'] in known_ids:
                        raise ValueError(f'{span_path}: new PDF span collides with an existing passage ID')
                    known_ids.add(item['passage_id'])
                merged.append(item)
                current_mapping[item['key']] = item['passage_id']
            else:
                item['passage_id'] = passage_id(entry['source'], entry['key'], item['ordinal'])
                merged.append(item)
                current_mapping[item['key']] = item['passage_id']
            item['document_sha256'] = digest
        if preserve_previous:
            merged.extend(item for item in prior if item.get('passage_id') not in matched_prior_ids)
            cut = merged
        record = dict(source=entry['source'], file=entry['file'], text=entry['text'], format=fmt, heading=heading,
                      source_sha256=source.get('source_sha256'), text_sha256=digest, span_count=len(cut), spans=cut)
        span_path.write_text(paths.dumps(record, indent=1, ensure_ascii=False) + '\n')
        mapping = current_mapping if preserve_previous else {item['key']: item['passage_id'] for item in cut}
        (maps_dir / f"{entry['source']}.json").write_text(paths.dumps(mapping, indent=1, ensure_ascii=False) + '\n')
        index[entry['source']] = dict(root=MAP_ROOT, file=f"docling/{entry['text']}", format=fmt, heading=heading,
                                      text=entry['text'], text_sha256=digest, span_count=len(cut))
    (out / MAP_INDEX).write_text(paths.dumps(index, indent=1, sort_keys=True) + '\n')
    return index


TURTLE_PREFIX = re.compile(r'(?im)^\s*(?:@prefix|prefix)\s+([A-Za-z0-9_.-]*):\s*<([^>]*)>')
XML_ENTITY = re.compile(r'<!ENTITY\s+([A-Za-z0-9_.-]+)\s+["\']([^"\']*)["\']')
XML_PREFIX = re.compile(r'xmlns:([A-Za-z0-9_.-]+)\s*=\s*["\']([^"\']+)["\']')
SKIPPED_PREFIXES = {'', 'xml', 'xmlns'}


def declared_prefixes(paths):
    """Prefix declarations of the .ttl, .owl and .rdf files in paths: list of (file name, prefix, iri), in the order
    of the file names."""
    out = []
    for path in sorted((Path(p) for p in paths), key=lambda p: p.name):
        suffix = path.suffix.lower()
        if suffix not in ('.ttl', '.owl', '.rdf') or not path.is_file():
            continue
        text = path.read_text(encoding='utf-8', errors='replace')
        pattern = TURTLE_PREFIX if suffix == '.ttl' else XML_PREFIX
        entities = dict(XML_ENTITY.findall(text)) if suffix != '.ttl' else {}
        for prefix, iri in pattern.findall(text):
            iri = re.sub(r'&([A-Za-z0-9_.-]+);', lambda m: entities.get(m.group(1), m.group(0)), iri).strip()
            if prefix not in SKIPPED_PREFIXES and iri and '&' not in iri:
                out.append((path.name, prefix, iri))
    return out


def _stated_domain(db_path, domain=None, label=None):
    """The domain and its label for step seed: (domain, label). The file KB_FILE in the folder of db_path holds the
    keys domain and domain_label of the knowledge base. domain replaces the key domain. label replaces the key
    domain_label. Without label, the label is the key domain_label when domain equals the key domain, else None.
    ValueError when domain is None and the file holds no key domain."""
    path = Path(db_path).parent / KB_FILE
    values = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    if domain is None:
        domain = values.get('domain')
        if domain is None:
            raise ValueError(f'step seed needs --domain or the key domain of {path}')
    if label is None and domain == values.get('domain'):
        label = values.get('domain_label')
    return domain, label or None


def kb_domain(db_path, domain=None, label=None):
    """The domain and its label of _stated_domain. A domain without a stated label has its ID as the label."""
    domain, label = _stated_domain(db_path, domain, label)
    return domain, label or domain


def sub_domains(db, domain):
    """The domain_id of each kb_domain row whose chain of parent_domain_id ends at the row of domain: the sub-domains
    of domain. The walk of a chain ends at a row without a parent, at domain or at a row that the chain holds already
    (a cycle)."""
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM kb_domain'))
    found = set()
    for start in parents:
        seen, current = set(), start
        while current is not None and current != domain and current not in seen:
            seen.add(current)
            current = parents.get(current)
        if current == domain and start != domain:
            found.add(start)
    return found


def seed(db, paths, domain, label=None, add_domain=False):
    """Step seed. Returns the report: domain, namespaces added, prefixes skipped with the reason. The caller holds
    the transaction. A kb_domain row whose chain of parent_domain_id ends at the row of domain is a sub-domain
    (sub_domains) and does not stop the step. ValueError when kb_domain holds another row with another domain_id,
    unless add_domain. label None: no input states a label. A new row then takes the domain ID, and a stored label stays."""
    subs = sub_domains(db, domain)
    others = [d for d, in db.execute('SELECT domain_id FROM kb_domain WHERE domain_id<>? ORDER BY 1', (domain,))
              if d not in subs]
    if others and not add_domain:
        raise ValueError(f"kb_domain holds the domain {', '.join(others)}; --add-domain adds the domain {domain}")
    stored = dict(db.execute('SELECT prefix,iri FROM kb_namespace'))
    by_iri = {iri: prefix for prefix, iri in stored.items()}
    skipped, added = [], []
    for file, prefix, iri in declared_prefixes(paths):
        if prefix in stored and stored[prefix] == iri:
            continue
        if prefix in stored:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'prefix holds {stored[prefix]}'))
        elif iri in by_iri:
            skipped.append(dict(file=file, prefix=prefix, iri=iri, reason=f'IRI holds prefix {by_iri[iri]}'))
        else:
            stored[prefix], by_iri[iri] = iri, prefix
            added.append(prefix)
    insert(db, 'kb_domain', (domain, label or domain, None, None), () if label else ('label',))
    for prefix in added:
        insert(db, 'kb_namespace', (prefix, stored[prefix]))
    return dict(domain=domain, namespaces_added=sorted(added), namespaces_skipped=skipped)


def _edition_digests(db, edition):
    """The file SHA-256 values that the database holds for the edition."""
    return [row[0] for row in db.execute('SELECT DISTINCT source_sha256 FROM src_edition_evidence WHERE edition_id=? '
                                         'AND source_sha256 IS NOT NULL ORDER BY 1', (edition,))
            ] if ontology._columns(db, 'src_edition_evidence') else []


def _edition_check(db, edition, revision, digest, spans):
    """(error, note) of the passages spans of a source whose edition is stored.

    error: the stored edition is another file than the new one, and the passages or the stated revisions differ. digest
    is absent from the stored digests of src_edition_evidence, or the database holds no digest, the two stated revisions
    differ and the passages differ.
    note: another file gives the same passages, or the database holds passages of the edition and no digest, so their
    file is unknown."""
    stored = db.execute('SELECT revision FROM document_edition WHERE edition_id=?', (edition,)).fetchone()
    if not stored:
        return None, None
    held = {row[0] for row in db.execute('SELECT p.passage_id FROM src_source_passage p JOIN document_section s '
                                         'USING(section_id) WHERE s.edition_id=?', (edition,))}
    new = [span['passage_id'] for span in spans if span['passage_id'] not in held]
    missing = held - {span['passage_id'] for span in spans}
    revised = UNKNOWN not in (stored[0], revision) and stored[0] != revision
    digests = _edition_digests(db, edition)
    if digests and digest:
        other = bool(held) and digest not in digests
        differs = new or missing or revised
    else:
        other, differs = revised, new or missing
    if other and differs:
        passages_text = '; '.join(
            f'{len(ids)} passages {text}, for example {min(ids)}' for ids, text in (
                (new, 'of the source are absent from the database'),
                (missing, 'of the database are absent from the source')) if ids) or 'the passages are equal'
        return (f"the database holds edition {edition} with revision {stored[0]} and file SHA-256 "
                f"{', '.join(digests) or 'not recorded'}. The source has revision {revision}, file SHA-256 "
                f"{digest or 'not recorded'}: {passages_text}. {REFUSED_SOURCE}"), None
    if other and digests and digest:
        return None, (f"the passages of the source are equal to the passages of edition {edition}. The database holds the "
                      f"file SHA-256 {', '.join(digests)} for them, and the file of the source has {digest}.")
    if new and held and not (digests and digest):
        return None, (f'{len(new)} new passages entered under edition {edition} with revision {stored[0]}. The database '
                      f'held {len(held)} passages of this edition and no file SHA-256 for them. It is unknown if the '
                      'earlier and the new passages come from one file.')
    return None, None


REFUSED_SOURCE = ('The load wrote no row of this source, so no citation names the edition of another file. An entry '
                  'with a new source ID gives the file an edition of its own.')


def _other_text(db, edition, digest):
    """The text on the file of a source whose passages have another text than the passages of the stored edition."""
    digests = _edition_digests(db, edition)
    if digest and digest in digests:
        return (f'The file is the same file: the database holds its SHA-256 {digest} for edition {edition}. The present '
                'reader or the stated encoding reads another text from it. The load wrote no row of this source, and the '
                'database keeps the earlier text. An entry with a new source ID gives the present text an edition of its '
                'own.')
    if not (digest and digests):
        return (f'It is unknown if the stored text comes from this file: the database holds the file SHA-256 '
                f"{', '.join(digests) or 'not recorded'} for edition {edition}, and the source has "
                f"{digest or 'not recorded'}. {REFUSED_SOURCE}")
    return REFUSED_SOURCE


def _load_source(db, out, item, file, text, registration):
    """Write the rows of one source. Returns (names of the metadata that the source does not state, {name: stored value}
    of the values that the source does not state and the database holds, note or None)."""
    name = item['id']
    meta = dict(file.get('metadata') or {})
    meta.update({k: v for k, v in item.items() if v})
    document, edition = 'doc:' + name, 'ed:' + name
    revision, digest = meta.get('edition') or UNKNOWN, file.get('source_sha256')
    record, note = None, None
    if text:
        record = json.loads((out / 'spans' / f"{text['text']}.spans.json").read_text())
        if record['text_sha256'] != text['text_sha256']:
            raise ValueError(f"{text['text']}: the span map is stale. It belongs to another text of the source. Step "
                             'spans writes the span map of the present text.')
        for span in record['spans']:
            stored = db.execute('SELECT span_sha256 FROM src_source_passage WHERE passage_id=?',
                                (span['passage_id'],)).fetchone()
            if stored and stored[0] and stored[0] != span['span_sha256']:
                raise ValueError(f"passage {span['passage_id']}: the database holds span SHA-256 {stored[0]}, the span "
                                 f"map gives {span['span_sha256']}; the span map gives this passage ID to another text. "
                                 + _other_text(db, edition, digest))
        error, note = _edition_check(db, edition, revision, digest, record['spans'])
        if error:
            raise ValueError(error)
    absent = [key for key in ('title', 'publisher', 'edition') if not meta.get(key)]
    url = meta.get('download_url') or meta.get('url')
    defaults = [column for key, column in (('publisher', 'issuer'), ('title', 'title')) if key in absent]
    insert(db, 'source_document', (document, meta.get('publisher') or UNKNOWN, meta.get('title') or UNKNOWN), defaults)
    # No input states a publication type.
    insert(db, 'document_edition', (edition, document, revision, 'unclassified', url or ''),
           ['publication_type', *(['revision'] if 'edition' in absent else []), *([] if url else ['url'])])
    stored = dict(zip(('title', 'publisher', 'edition', 'url'), db.execute(
        'SELECT d.title,d.issuer,e.revision,e.url FROM source_document d JOIN document_edition e USING(document_id) '
        'WHERE e.edition_id=?', (edition,)).fetchone()))
    kept = {key: stored[key] for key in absent + ([] if url else ['url']) if stored[key] not in (UNKNOWN, '')}
    if record:
        section = 'sec:' + name
        insert(db, 'document_section', (section, edition, 'whole document'))
        for span in record['spans']:
            insert_or_fill(db, 'src_source_passage', (span['passage_id'], section, None, span['ordinal'],
                                                      span['locator'], None, span['span_sha256']))
        columns = ontology._columns(db, 'src_edition_evidence')
        if registration and digest and columns and not db.execute('SELECT 1 FROM src_edition_evidence WHERE edition_id=?',
                                                      (edition,)).fetchone():
            evidence, = _review_records(dict(source_id=name, source_sha256=digest, artifact_sha256={'review': None},
                                             source_register_sha256=registration), {}, item)['edition_evidence']
            if note:
                evidence['acquisition_json'] = _canonical_json(
                    dict(json.loads(evidence['acquisition_json']), earlier_passages=note))
            insert(db, 'src_edition_evidence', tuple(evidence[column] for column in columns if column != ERROR_COLUMN))
    return absent, kept, note


def _missing_text(not_stated, kept):
    """One sentence group for each value that the input of a source does not state: the sources and the column value."""
    def names(values):
        rest = len(values) - 100
        return ', '.join(values[:100]) + (f' and {rest} more (keys not_stated and kept)' if rest > 0 else '')

    lines = []
    for key in ('title', 'publisher', 'edition', 'url'):
        stored = kept.get(key, {})
        new = [name for name in not_stated.get(key, ()) if name not in stored]
        if stored:
            lines.append(f'The input states no {key} for {len(stored)} sources, and the database keeps the stored value: '
                         + names([f'{name} ({value})' for name, value in stored.items()]) + '.')
        same = [name for name, value in stored.items() if key == 'title' and value == name]
        if same:
            lines.append(f'The stored title of {len(same)} sources equals the source ID: {names(same)}. An earlier version '
                         'wrote the source ID as the title of a source without a title. The database does not record if a '
                         'source stated this title.')
        if new:
            lines.append(f'No input states the {key} of {len(new)} sources, and the column holds {UNKNOWN}: {names(new)}.')
    return ' '.join(lines)


def load(db, out, entries, registration=None, stop_on_error=False):
    """Step load. Each source has its own savepoint. The caller holds the transaction.

    registration: the SHA-256 of the source list, or None. With a value, the first load of a source with passages
    writes its row of src_edition_evidence.
    stop_on_error: an error of a source raises. Without it, the other sources load.
    Result: passages_inserted; refused: [{source, reason}], a source without a written row; notes: [{source, edition,
    note}]; not_stated: {title, publisher or edition: [source ID]}, the sources whose input states no value; kept: {title,
    publisher, edition or url: {source ID: stored value}}, the stored values that the input does not state. Without a
    stored value the column holds UNKNOWN. missing: the same in words (_missing_text)."""
    out = Path(out)
    files = {e['id']: e for e in read_manifest(out)['files']}
    texts = {t['source']: t for t in source_texts(out)}
    before = db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0]
    refused, notes, not_stated, kept = [], [], {}, {}
    for item in entries:
        name = item['id']
        skipped = dict(getattr(db, 'skipped', None) or {})
        db.execute('SAVEPOINT one_source')
        try:
            absent, held, note = _load_source(db, out, item, files.get(name) or {}, texts.get(name), registration)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.IntegrityError) as error:
            if stop_on_error:
                raise
            db.execute('ROLLBACK TO one_source')
            if hasattr(db, 'skipped'):
                db.skipped = skipped
            refused.append(dict(source=name, reason=str(error) if isinstance(error, ValueError) else
                                f'{type(error).__name__}: {error}'))
        else:
            for key in absent:
                not_stated.setdefault(key, []).append(name)
            for key, value in held.items():
                kept.setdefault(key, {})[name] = value
            if note:
                notes.append(dict(source=name, edition='ed:' + name, note=note))
        db.execute('RELEASE one_source')
    return dict(passages_inserted=db.execute('SELECT count(*) FROM src_source_passage').fetchone()[0] - before,
                refused=refused, notes=notes, not_stated=not_stated, kept=kept,
                missing=_missing_text(not_stated, kept))


def counts(db):
    return {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLES}


def run(out, source_list, db_path, steps, mode='load', domain=None, domain_label=None, archive=None,
        add_domain=False, connect=None):
    """Run the steps. seed and load run in one transaction of the connection of ontology.open_db(db_path, mode). With mode
    overwrite the replacement of the content is in the same transaction, so an error leaves the earlier content.
    connect: a function that opens another store in place of the file; db_path then gives the folder of kb.json only.
    Step seed takes the domain and its label from _stated_domain(db_path, domain, domain_label). Step load writes one line
    of OUT/errors.jsonl for each refused source and each note (load). A write of a file leaves one event before it and one
    after it in the bound project (ontology.logged_write). The connection of `connect` keeps its own record of the operation."""
    if connect or not {'seed', 'load'} & set(steps):
        return _run_steps(out, source_list, db_path, steps, mode, domain, domain_label, archive, add_domain, connect)
    inputs = [source_list, *([Path(out) / 'manifest.json'] if 'load' in steps else [])]
    with ontology.logged_write('load_sources.' + '+'.join(step for step in ('seed', 'load') if step in steps), db_path, inputs) as logged:
        result = _run_steps(out, source_list, db_path, steps, mode, domain, domain_label, archive, add_domain, connect)
        if logged is not None and 'load' in steps:
            logged.update(written=result['passages_inserted'], refused=len(result.get('refused', ())))
        return result


def _run_steps(out, source_list, db_path, steps, mode, domain, domain_label, archive, add_domain, connect):
    result = {}
    if 'seed' in steps:
        domain, domain_label = _stated_domain(db_path, domain, domain_label)
    entries = acquire.read_source_list(source_list)
    if 'spans' in steps:
        index = write_spans(out)
        result['spans'] = dict(texts=len(index), spans=sum(v['span_count'] for v in index.values()))
    if 'seed' in steps or 'load' in steps:
        db = connect() if connect else ontology.open_db(db_path, mode, archive)
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                if 'seed' in steps:
                    result['seed'] = seed(db, [acquire.entry_path(source_list, e) for e in entries], domain,
                                          domain_label, add_domain)
                if 'load' in steps:
                    loaded = load(db, out, entries, acquire.sha256_file(source_list))
                    result.update({k: v for k, v in loaded.items() if v or k == 'passages_inserted'})
                if db.execute('PRAGMA foreign_key_check').fetchall():
                    raise ValueError('foreign key check fails')
            if mode == 'overwrite' and not connect:
                db.end_whole()
                result.update(replaced_rows=db.replaced_rows, archive=ontology.REPLACED_ROWS)
            if 'load' in steps:
                error_document.clear(out, 'load')
                for row in loaded['refused']:
                    error_document.append(out, 'load', row['source'], [(None, row['reason'])])
                for row in loaded['notes']:
                    error_document.append(out, 'load', row['source'], [(row['edition'], row['note'])])
            result['skipped'] = dict(db.skipped or {})
            result['rows'] = counts(db)
        finally:
            db.close()
    result['database'] = str(db_path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--source-list', type=Path, required=True, metavar='FILE')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--mode', choices=['init', 'load', 'update', 'overwrite'], default='load')
    parser.add_argument('--domain', help='kb_domain row of step seed; default: the key domain of kb.json in the '
                                         'folder of --db')
    parser.add_argument('--domain-label')
    parser.add_argument('--add-domain', action='store_true',
                        help='add the row of --domain to a database that holds another domain')
    parser.add_argument('--archive', type=Path, help='accepted with MODE overwrite and without an effect: no program writes a copy, and '
                        'hist_replaced_row of the same file keeps the replaced rows')
    parser.add_argument('steps', nargs='*', choices=['spans', 'seed', 'load'])
    a = parser.parse_args()
    steps = a.steps or ['spans', 'seed', 'load']
    print(paths.dumps(run(a.out, a.source_list, a.db, steps, a.mode, a.domain, a.domain_label, a.archive, a.add_domain),
                     indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)

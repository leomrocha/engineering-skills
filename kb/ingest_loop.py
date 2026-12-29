"""Load the files of parallel workers into one knowledge base. This process is the only writer of the database.

Work directory --work (the worker files and the state):
  pages/ID.jsonl             input: the passages of source ID, one JSON object per line: passage_id, section_id, ordinal,
                             locator, text; optional page_number, sha256, page_kind, read_by, text_changed, method (the
                             reader of the text; without it the record names no reader), layout_text (the text of a
                             page before its reading order) and PAGE_FIELDS (they go into evidence_json). The loop asks
                             the database for the stored pages: the key in_discovery has no effect
  records/ID.records.json    input: the ontology records of source ID (the form of `kb/ontology.py load`)
  records/ID.done            input: marker, the records file is complete
  records/ID.abbreviations.records.json  input: proposed forms of source ID (kb/abbreviations.py)
  items/ID.items.jsonl       input: captions and headings of source ID (kb/links.py), rows of src_document_item
  items/ID.docling.items.jsonl  input: items of the converted document (kb/document_items.py)
  links/ID.links.jsonl       input: mentions of figures, tables, sections and standards (kb/links.py)
  links/ID.entity_links.jsonl        input: mentions of entities (kb/entity_links.py)
  links/ID.abbreviation_links.jsonl  input: abbreviations with a long form (kb/abbreviations.py)
                             The rows of the three link files are rows of src_passage_link
  entities.jsonl             input and output: entity IDs for the workers. The file can list entities that the database
                             does not hold yet. The loop appends each stored entity that the file does not list
  checked/ID.*.json          output: the accepted, waiting and rejected records (kb/check_records.py)
  checked/ID.loading.json    state: the records of a load that did not reach the end of its correction
  checked/ID.earlier.json    state: the records of an earlier file that the database holds and the accepted records lack
  loaded/ID.json             output and state: the counts and the digest of each loaded input file
  loaded/unidentified/       receipts of an earlier version that name no database and have no proof of this one
  unclear.jsonl              output: entities with an equal label and no decision (kb/merge_labels.py)
  links.pending              state: the loop has links without a target to read again
  logs/pipeline.jsonl        output: one line per source and part, with start, end, seconds and counts
  STOP                       input: the loop ends after the current source and removes the file

--media DIR holds ID.media.jsonl: one media reference per line, in the form of kb/media_reference.py add_reference.
--languages FILE holds a JSON list of {source_id, language}: detected languages of sources without a registered one.

Order for one source: document, edition, section and evidence rows; passages; discovery rows of the pages that the
database does not hold; then the records: check, merge of labels, load of each record in its own savepoint; then the media
references, the items, the links and the proposed forms. The loop takes sources with finished records first, then the pages of the other sources, then media files.
Each part goes in the order of the source IDs, so that equal files give equal rows: the first source ID keeps a record
ID that two files share. This rule does not cover files that arrive during a run.
A file loads again only when its digest changes: a corrected records file or a pages file with new scan text.
A page with an equal text takes the changed fields of its line into evidence_json (count evidence_updated). A page in
reading order keeps its layout text under previous_content. A page with page_layout table takes its layout text back.
A corrected records file replaces its earlier records. The loop compares the file with checked/ID.accepted.json,
checked/ID.earlier.json and checked/ID.loading.json. After the load of a corrected record, the earlier one ends:
  rule      another text for the rule: the corrected rule gets the next free version, and each earlier version of this source
            that the file lacks gets the status withdrawn and valid_until.
  fact      a new fact with the subject, the predicate and the passage of a fact that the file lacks, or the same fact with
            another passage: the support of the earlier passage ends (src_fact_passage, status withdrawn). The fact gets
            valid_until when no other passage supports it. It stays current while the dates of a passage of another
            source or of another passage of this source hold the present day, and the log names that passage (note). The
            log also names a passage that states the fact from a later day (note). hist_record_withdrawal keeps
            each changed row. A new fact from another passage can be a statement of its own: both facts stay, and the log
            names the earlier one (note). A later file that holds an ended fact makes it current again.
  meaning   another definition or passage for the same meaning and entity: the earlier row goes to hist_record_withdrawal,
            and the meaning takes the corrected definition and passage.
  form      a new written form with the meaning, the language and the form type of a form that the file lacks: the earlier
            row of kb_meaning_form goes to hist_record_withdrawal.
A record without a corrected one stays, and the log names it (note). A corrected record that does not load ends nothing. The
loop changes no derived fact: the log names the need for a new run of `kb/ontology.py reason`.
Each rule loads as kind case: its condition and its action, without a pattern (check_records.py --rules-as-case).

One wrong record stops no other record. A record that names an entity of another records file waits until that file
loads. The error log --error-log gets one JSON line per record that did not load, with the keys of `kb/ontology.py load
--per-record`: time, source_id, file, table, record_id, field, error, record, waiting, status. status: refused, waiting,
field_removed, source_failed, note (a stored passage has another text than the pages file, and the stored text stays; a stored
record that a corrected file lacks stays), replaced (a corrected record took the place of the record), or loaded (a record
that waited before and is now in the database). An error of a whole
source gives one line, and the next source continues.

A row of an items or a link file loads only when its text_sha256 is the digest of the stored passage. The header of the
file names the passages that the method read: the stored rows of this method that the file no longer holds go to
hist_record_withdrawal. A new text of a passage moves its rows there too. A link to an item or a document that the
database does not hold loads as open, with the reason target_absent. When the queue is empty, the loop looks for the
targets of the open and ambiguous links by their target_key (kb/links.py complete) and reads no text.

The loop holds the lock file DB.source-batch.lock during the work on one source and releases it after each source.

  ingest_loop.py --db FILE --work DIR --source-list FILE [FILE ...] --error-log FILE [--media DIR]
                 [--languages FILE] [--parts PART ...] [--hold FILE] [--once]
"""
import argparse
from collections import Counter
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acquire  # noqa: E402
import check_records  # noqa: E402
from collection_store import StoreFault, both_stores, lock_option  # noqa: E402
import discovery  # noqa: E402
import links  # noqa: E402
import export_entities  # noqa: E402
import load_sources  # noqa: E402
import media_reference  # noqa: E402
import merge_labels  # noqa: E402
import page_columns  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
from resource_store import public_only  # noqa: E402
from row_write import write  # noqa: E402

PASSAGE_BATCH = 1000    # rows of one transaction: a reader waits for one commit only
DISCOVERY_BATCH = 100
MEDIA_BATCH = 50
SHORT_TEXT = 30         # a stored page with fewer characters takes the text of a scan
OPEN = ('waiting', 'refused')
READINGS = {'agent': 'agent reading of the page image', 'ocr': 'optical character recognition of the page image'}
OCR_FIELDS = ('ocr_confidence', 'ocr_state', 'ocr_language', 'ocr_language_absent', 'ocr_text')
PAGE_FIELDS = ('error', *OCR_FIELDS, 'docling_sha256', 'text_state', 'word_share', 'missing_words', 'added_lines',
               'unit_candidates', 'page_layout', 'pdf_identity')
CORRECTED = 'A corrected records file of the source replaced the record.'
LIST_OF = {table: name for name, table in ontology.RECORD_LISTS.items() if table != 'src_review_gap'}


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def signature(path):
    """Time and size of a file, or None without the file. A new signature leads to a new digest."""
    try:
        stat = os.stat(path)
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def is_busy(error):
    name = getattr(error, 'sqlite_errorname', None) or ''
    return isinstance(error, sqlite3.OperationalError) and name.startswith(('SQLITE_BUSY', 'SQLITE_LOCKED'))


def fact_terms(fact):
    """The columns that identify a fact: subject, predicate, object, object_kind, datatype and language."""
    return (*fact['triple'], fact.get('object_kind') or 'entity', fact.get('datatype'), fact.get('language'))


def rule_text(rule):
    return rule['condition'], rule['action'], rule['passage_id']


def record_key(name, record):
    """The key of a record. Each passage that states a fact gives one record."""
    return (*fact_terms(record), record['passage_id']) if name == 'facts' else check_records.record_id(name, record)


def is_reordered(line):
    """True for a page whose text follows the columns (kb/page_columns.py). The text replaces the stored layout text."""
    return line.get('read_by') == page_columns.READING_ORDER


def is_table(line):
    """True for a page with a table that lost its rows in reading order and has its layout text again."""
    return line.get('page_layout') == 'table' and not is_reordered(line) and not is_scan(line)


def evidence_changes(old, line):
    """The evidence of a stored page after the fields of a line with the equal text. An absent field changes nothing."""
    new = {k: line[k] for k in ('page_kind', *PAGE_FIELDS) if line.get(k) is not None}
    if 'page_reading' not in old and 'reading_sha256' not in old and not old.get('method') and line.get('method') and not is_scan(line):
        new['method'] = line['method']      # an earlier line named no reader of this text
    if 'page_reading' in old:       # the fields of an image reading belong to the reading
        new['page_reading'] = {**old['page_reading'], **{k: new.pop(k) for k in PAGE_FIELDS if k in new}}
    elif is_reordered(line) and line.get('layout_text'):
        new.update(previous_content=line['layout_text'], layout_sha256=hashlib.sha256(line['layout_text'].encode()).hexdigest())
    return {**old, **new}


def is_scan(line):
    """True for a page whose text comes from its image. The text can replace a stored page without text."""
    return line.get('read_by') in READINGS or line.get('text_changed') is True


PARTS = ('records', 'pages', 'media', 'items', 'docling_items', 'links', 'entity_links', 'abbreviation_links', 'forms')
LINK_BATCH = 1000


class Known(dict):
    """The records of the earlier loads of a source: list name -> records. pages: the passages whose rules belong to the
    source. rules_of: rule ID without the end --SOURCE -> the rules."""
    def __init__(self, source_id, parts, pages):
        super().__init__()
        self.end, self.pages, self.rules_of = '--' + source_id.lower(), pages, {}
        for part in parts:
            for name, rows in part.items():
                self.setdefault(name, []).extend(rows)
        for rule in self.get('rules', ()):
            self.rules_of.setdefault(self.base(rule['rule_id']), []).append(rule)

    def base(self, rule_id):
        return rule_id.removesuffix(self.end)


class Loop:
    def __init__(self, db_path, work, source_lists, error_log, media=None, media_root=None, languages=None,
                 parts=None, hold=None, server=None, lock_seconds=None, both=None):
        """server: the connection of a server collection (postgres_writer.ServerConnection). db_path then names a file that does
        not exist, in the folder with kb.json and checks.json of the collection. lock_seconds: the wait for the lock of another
        program on the file (collection_store.lock_wait). both: parallel_store.Feed, for a loop that writes the file and the server."""
        self.server, self.both = server, None
        self.parts, self.hold = set(parts or PARTS), Path(hold) if hold else None
        self.db_path, self.work = Path(db_path).resolve(), Path(work)
        self.source_lists, self.error_log = [Path(p) for p in source_lists], Path(error_log)
        self.media_root, self.language_file = media_root, Path(languages) if languages else None
        for name in ('pages', 'records', 'checked', 'loaded', 'logs', 'items', 'links'):
            (self.work / name).mkdir(parents=True, exist_ok=True)
        self.files = {'records': (self.work / 'records', '.records.json'), 'pages': (self.work / 'pages', '.jsonl')}
        if media:
            self.files['media'] = (Path(media), '.media.jsonl')
        self.files.update(items=(self.work / 'items', '.items.jsonl'),
                          docling_items=(self.work / 'items', '.docling.items.jsonl'), links=(self.work / 'links', '.links.jsonl'),
                          entity_links=(self.work / 'links', '.entity_links.jsonl'),
                          abbreviation_links=(self.work / 'links', '.abbreviation_links.jsonl'),
                          forms=(self.work / 'records', '.abbreviations.records.json'))
        self.links_pending, self.links_held = self.work / 'links.pending', None
        if server is not None:
            place = server.identity()
        else:
            stat = self.db_path.stat()
            place = f'{self.db_path}:{stat.st_dev}:{stat.st_ino}'
        self.target = hashlib.sha256(place.encode()).hexdigest()
        self.pending_held = set()
        self.seen = {}        # (part, source ID) -> signature of the input files of the last run
        self.state = {}       # source ID -> content of loaded/ID.json
        unidentified = {}     # source ID -> receipt of an earlier version, which names no database
        self.merged = {}      # entity ID of a records file -> the stored entity that took its place
        for path in (self.work / 'loaded').glob('*.json'):
            state = json.loads(path.read_text(encoding='utf-8'))
            if not state.get('target'):
                unidentified[path.stem] = state
                continue
            if state['target'] != self.target:
                raise ValueError('the work folder has receipts for a different database; use a separate work folder')
            self.state[path.stem] = state
            self.merged.update((state.get('records') or {}).get('merged') or {})
        self.unclear = self.work / 'unclear.jsonl'
        self.unclear_known = merge_labels.unclear_keys(self.unclear)
        self.languages, self.lists_seen, self.loader = {}, None, None
        self.entity_file, self.listed, self.listed_seen = self.work / 'entities.jsonl', set(), None
        self.db = ontology.open_db(self.db_path, 'load', lock_seconds=lock_seconds) if server is None else server
        self.db.execute('PRAGMA cache_size=-65536')
        try:
            as_of = passages.checks_as_of(passages.kb_checks(self.db_path))
        except ValueError:  # the file holds a value that is no date
            as_of = None
        if as_of:
            ontology.use_as_of(self.db, as_of)
        with self.lock():
            if server is not None:
                with self.db:
                    self.db.update_layer()
                    self.db.update_layer(discovery.SCHEMA.read_text(encoding='utf-8'))
            else:
                if not self.db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_record'").fetchone():
                    discovery._install_schema(self.db)
                ontology.add_link_tables(self.db)
                public_only(self.db)
                if both is not None:
                    ontology.create(self.db)
                    both.start(self.db)
        self.both = both
        with self.lock():
            with self.db:
                ontology.settle_present(self.db)
            self.read_lists()
            self.identify_receipts(unidentified)
            self.loader = ontology.RecordLoader(self.db, self.languages, lambda e: self.meanings_of.get(e, ()))
            self.read_database()
            self.list_entities(export_entities.entity_lines(self.db))
        self.read_waiting()

    def identify_receipts(self, receipts):
        """Give the receipts of an earlier version the identity of this database.

        The proof is the source in the database: its section has a passage, and its stored digest is that of the source
        list. A part whose file is unchanged stays loaded. A receipt without the proof moves to loaded/unidentified/,
        and its files load again."""
        for source_id, state in sorted(receipts.items()):
            entry, path = self.sources.get(source_id), self.work / 'loaded' / (source_id + '.json')
            stored = self.db.execute('SELECT source_sha256 FROM discovery_source WHERE source_id=?', (source_id,)).fetchall()
            passage = self.db.execute('SELECT 1 FROM src_source_passage WHERE section_id=? LIMIT 1', ('sec:' + source_id,)).fetchone()
            if not (entry and entry.get('sha256') and passage and (entry['sha256'],) in stored):
                aside = path.parent / 'unidentified'
                aside.mkdir(exist_ok=True)
                os.replace(path, aside / path.name)
                self.log_error(source_id, path, 'the receipt names no database, and this database does not hold the source '
                               'with the digest of the source list: the files of the source load again', status='receipt_set_aside')
                continue
            state.update(source_id=source_id, target=self.target)
            for part, done in state.items():
                if part in PARTS and part in self.files and isinstance(done, dict) and 'dependencies' not in done:
                    file = self.path(part, source_id)
                    if file.is_file() and done.get('sha256') == digest(file):
                        done['dependencies'] = self.dependencies(part, source_id)
            self.state[source_id] = state
            self.merged.update((state.get('records') or {}).get('merged') or {})
            self.save(source_id)

    def dependencies(self, part, source_id):
        """The inputs that a loaded part depends on: the source entry, its language and the digest of its page file."""
        page_path = self.path('pages', source_id)
        return dict(source=self.sources.get(source_id), language=self.languages.get('ed:' + source_id),
                    pages=digest(page_path) if part != 'pages' and page_path.exists() else None)

    # Shared state
    @contextmanager
    def lock(self):
        if self.server is not None:
            with self.server.held():
                yield
            return
        handle = os.open(str(self.db_path) + '.source-batch.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.db.ask_writer()
            with nullcontext() if self.both is None else self.both.unit(self.db):
                yield
        finally:
            os.close(handle)

    def read_database(self):
        """Read the IDs, labels and definitions once. The loop then keeps them current by itself."""
        db = self.db
        self.data_version = db.execute('PRAGMA data_version').fetchone()[0]
        self.index = merge_labels.EntityIndex(
            (dict(entity_id=e, iri=i, kind=k) for e, i, k in db.execute('SELECT entity_id,iri,kind FROM kb_entity')),
            merge_labels.stored_definitions(db))
        for entity, form, language in db.execute(
                'SELECT DISTINCT m.entity_id,f.written_form,f.language FROM kb_meaning m '
                'JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id JOIN kb_lexical_form f ON f.form_id=mf.form_id '
                'WHERE m.valid_until IS NULL'):
            self.index.label(entity, form, language)
        # An entity that kb/merge_entities.py merged into another one: old ID -> ID of the active entity.
        self.replaced = dict(db.execute('SELECT entity_id,replaced_by FROM kb_entity WHERE replaced_by IS NOT NULL'))
        self.meanings_of, self.entity_of = {}, {}
        for meaning, entity in db.execute('SELECT meaning_id,entity_id FROM kb_meaning'):
            self.meanings_of.setdefault(entity, []).append(meaning)
            self.entity_of[meaning] = entity
        self.domains = {row[0] for row in db.execute('SELECT domain_id FROM kb_domain')}
        self.loader.refresh()

    def refresh(self):
        """Read the state again when another process changed the database or a shared file."""
        if self.db.execute('PRAGMA data_version').fetchone()[0] != self.data_version:
            self.read_database()
        self.read_lists()
        self.read_entity_file()

    def read_entity_file(self):
        """Read the entity IDs of entities.jsonl when another process changed the file."""
        mark = signature(self.entity_file)
        if mark != self.listed_seen:
            self.listed = set(check_records.read_entities(self.entity_file)) if mark else set()
            self.listed_seen = mark

    def list_entities(self, lines):
        """Append the entities that entities.jsonl does not list."""
        self.read_entity_file()
        lines = [line for line in lines if line['entity_id'] not in self.listed]
        if lines:
            ontology.append_lines(self.entity_file, lines)
            self.listed.update(line['entity_id'] for line in lines)
            self.listed_seen = signature(self.entity_file)

    def read_lists(self):
        """Read the source lists when one is new or changed. The first entry of an ID counts."""
        marks = [signature(path) for path in (*self.source_lists, *([self.language_file] if self.language_file else []))]
        if marks == self.lists_seen:
            return
        self.sources, self.registration = {}, {}
        self.languages.clear()
        for path in self.source_lists:
            for entry in acquire.read_source_list(path):
                if entry['id'] in self.sources:
                    continue
                self.sources[entry['id']] = entry
                self.registration[entry['id']] = str(path)
                if entry.get('language'):
                    self.add_language(entry['id'], entry['language'], path)
        if self.language_file and self.language_file.is_file():
            for line in json.loads(self.language_file.read_text(encoding='utf-8')):
                if line.get('language') and 'ed:' + line['source_id'] not in self.languages:
                    self.add_language(line['source_id'], line['language'], self.language_file)
        self.list_digests = {str(path): digest(path) for path in self.source_lists if path.is_file()}
        self.lists_seen = marks
        self.seen.clear()

    def add_language(self, source_id, language, path):
        try:
            self.languages['ed:' + source_id] = acquire.language_tag(language)
        except ValueError as error:
            self.log_error(source_id, path, error, field='language', record=language, status='field_removed')

    # Logs
    def log_error(self, source_id, file, error, table=None, record_id=None, field=None, record=None, waiting=False,
                  status='refused'):
        text = str(error) if isinstance(error, (str, ValueError)) else f'{type(error).__name__}: {error}'
        ontology.append_lines(self.error_log, [dict(
            time=now(), source_id=source_id, file=None if file is None else str(file), table=table, record_id=record_id,
            field=field, error=text, record=record, waiting=waiting, status=status)])

    def log_entries(self, source_id, file, entries):
        """Write the waiting and rejected entries of the check to the error log."""
        lines = [dict(time=now(), source_id=source_id, file=str(file), table=e['table'], record_id=e['record_id'],
                      field=e['field'], error=e['error'], record=e['record'], waiting=e['status'] == 'waiting',
                      status=e['status']) for e in entries if e['status'] in check_records.ERRORS]
        if lines:
            ontology.append_lines(self.error_log, lines)

    def path(self, part, source_id):
        folder, end = self.files[part]
        return folder / (source_id + end)

    # Queue
    def held(self):
        """The source IDs of the hold file. The loop reads the file before each round."""
        if not self.hold or not self.hold.is_file():
            return set()
        names = json.loads(self.hold.read_text(encoding='utf-8'))
        if not isinstance(names, list):
            raise ValueError(f'{self.hold}: the hold file is a JSON list of source IDs')
        return set(names)

    def due(self):
        """The list of (part, source ID, key): the finished records first, then pages, then media references."""
        self.read_lists()
        found = {}
        for part, (folder, end) in self.files.items():
            found[part], marked = {}, set()
            if not folder.is_dir():
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name.startswith('.'):
                        continue
                    if part == 'items' and entry.name.endswith('.docling.items.jsonl'):
                        continue
                    if entry.name.endswith(end):
                        stat = entry.stat()
                        found[part][entry.name[:-len(end)]] = (stat.st_mtime_ns, stat.st_size)
                    elif part == 'records' and entry.name.endswith('.done'):
                        marked.add(entry.name[:-5])
            if part == 'records':
                # A marker without a records file gives one error line. A records file without a marker waits.
                found[part] = {name: found[part].get(name) for name in marked}
        order, held = [], self.held()
        for source in self.pending_held - held:
            self.seen.pop(('records', source), None)
        self.pending_held &= held
        for part in self.files:
            if part not in self.parts:
                continue
            for name, sign in sorted(found[part].items(), key=lambda item: item[0]):
                if name in held:
                    continue
                # New pages can hold the passage that a failed records file or media file needs.
                key = sign if part == 'pages' else (sign, found['pages'].get(name))
                if self.seen.get((part, name), 0) != key:
                    order.append((part, name, key))
        return order

    # One source
    def run_part(self, part, source_id, key):
        """Load one part of a source. The rows of its pages come first."""
        if source_id in self.held():
            return
        path = self.path(part, source_id)
        if part != 'pages':
            pages_key = signature(self.path('pages', source_id))
            if pages_key and self.seen.get(('pages', source_id), 0) != pages_key:
                self.run_part('pages', source_id, pages_key)
                if ('pages', source_id) not in self.seen:
                    return            # another process holds the database: the next round takes the source again
        start, clock, counts, status = now(), time.perf_counter(), {}, 'loaded'
        try:
            with self.lock():
                self.refresh()
                dependencies = self.dependencies(part, source_id)
                done = (self.state.get(source_id) or {}).get(part)
                if (done and path.is_file() and done.get('sha256') == digest(path)
                        and done.get('dependencies') == dependencies and not any(
                            ident in self.index.kinds or ident in self.entity_of
                            for row in self.waiting.get(source_id, ()) for ident in row['waiting_for'])):
                    self.seen[part, source_id] = key
                    return
                if part != 'pages' and dependencies['pages']:
                    receipt = self.state.get(source_id, {}).get('pages', {})
                    if receipt.get('sha256') != dependencies['pages'] or receipt.get('dependencies', {}).get('source') != dependencies['source']:
                        raise ValueError('the current pages lack a matching source receipt')
                counts = getattr(self, 'load_' + part)(source_id, path)
            if counts is not None:
                self.state.setdefault(source_id, dict(source_id=source_id, target=self.target))[part] = dict(
                    counts, dependencies=dependencies, time=now(), seconds=round(time.perf_counter() - clock, 3))
                self.save(source_id)
                if counts.get('open_targets') or part in ('items', 'docling_items', 'records', 'pages', 'forms'):
                    self.links_pending.touch()
                    self.links_held = None
            self.seen[part, source_id] = key
            if counts is None:        # the source of the media file has no passage: new pages start a new run
                return
        except Exception as error:
            if self.db.in_transaction:
                self.db.rollback()
            if isinstance(error, StoreFault):       # another writer, or no answer of the server: no fault of this file
                raise
            if is_busy(error):
                status = 'busy'
                self.seen.pop((part, source_id), None)
            else:
                status = 'failed'
                self.seen[part, source_id] = key
                self.log_error(source_id, path, error, status='source_failed', field=part,
                               record=traceback.format_exc().splitlines()[-6:])
                self.read_database()
            counts = dict(error=f'{type(error).__name__}: {error}')
        ontology.append_lines(self.work / 'logs/pipeline.jsonl', [dict(
            source_id=source_id, stage='load-' + part, status=status, start=start, end=now(),
            seconds=round(time.perf_counter() - clock, 3), **{k: v for k, v in counts.items() if k != 'sha256'})])

    def save(self, source_id):
        check_records.write_json(self.work / 'loaded' / (source_id + '.json'), self.state[source_id])

    # Source rows
    def source_rows(self, source_id, section_ids):
        """Write the document, edition, section and evidence rows that are absent. The values are those of
        kb/load_sources.py load for the same source list entry. Return the edition ID."""
        db, entry = self.db, self.sources.get(source_id, {})
        found = db.execute("SELECT edition_id,source_sha256,metadata_json FROM discovery_source WHERE source_id=? "
                           "ORDER BY edition_id<>'ed:'||source_id,edition_id LIMIT 1", (source_id,)).fetchone()
        if found and entry.get('sha256') and found[1] != entry['sha256']:
            raise ValueError(f'{source_id}: the registered digest differs from the stored edition')
        edition = found[0] if found else 'ed:' + source_id
        meta = dict(json.loads(found[2]) if found else {})
        meta.update({k: v for k, v in entry.items() if v})
        document = 'doc:' + source_id
        if 'ed:' + source_id in self.languages:
            self.languages[edition] = self.languages['ed:' + source_id]
        with db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM document_edition WHERE edition_id=?', (edition,)).fetchone():
                if not meta:
                    raise ValueError(f'source {source_id} is in no source list and has no discovery_source row')
                ontology.insert(db, 'source_document', (document, meta.get('publisher') or load_sources.UNKNOWN,
                                                        meta.get('title') or load_sources.UNKNOWN))
                ontology.insert(db, 'document_edition', (edition, document, meta.get('edition') or load_sources.UNKNOWN,
                                                         'unclassified', meta.get('download_url') or meta.get('url') or ''))
            for section in section_ids:
                ontology.insert(db, 'document_section', (section, edition, 'whole document'))
            sha256 = entry.get('sha256') or (found[1] if found else None)
            registration = self.list_digests.get(self.registration.get(source_id))
            if sha256 and registration and not db.execute('SELECT 1 FROM src_edition_evidence WHERE edition_id=?',
                                                          (edition,)).fetchone():
                evidence, = load_sources._review_records(
                    dict(source_id=source_id, source_sha256=sha256, source_register_sha256=registration,
                         artifact_sha256={'review': None}), {}, entry)['edition_evidence']
                evidence['edition_id'] = edition
                write(db, 'src_edition_evidence', list(evidence.values()), columns=list(evidence))
        return edition

    def source_kind(self, source_id):
        """The kind of the source file from its source list entry, and the kind of the stored source without an entry."""
        entry = self.sources.get(source_id)
        if entry and any(entry.get(key) for key in ('path', 'media_type', 'asset_type', 'file_format')):
            return discovery.registered_kind(entry)
        row = self.db.execute('SELECT source_kind FROM discovery_source WHERE source_id=? LIMIT 1', (source_id,)).fetchone()
        return row[0] if row else ''

    def read_pages(self, source_id, path, log=False):
        """passage_id -> line of the pages file. log: write one error line for each wrong line of the file."""
        pages, kind = {}, self.source_kind(source_id)
        with open(path, encoding='utf-8') as lines:
            for number, text in enumerate(lines, 1):
                if not text.strip():
                    continue
                try:
                    line = json.loads(text)
                    page = line.get('page_number')
                    line.setdefault('section_id', 'sec:' + source_id)
                    if page is not None:
                        line.setdefault('ordinal', page)
                        line.setdefault('locator', f"{'PDF physical page' if kind == 'pdf' else 'page'} {page}")
                        line.setdefault('passage_id', f'psg:{source_id}:page-{page:06d}')
                    line.setdefault('text', '')
                    if not (all(isinstance(line[k], str) for k in ('passage_id', 'section_id', 'locator', 'text'))
                            and line['locator'] and type(line['ordinal']) is int):
                        raise ValueError('passage_id, section_id, locator and text are texts, and ordinal is an integer')
                    actual = hashlib.sha256(line['text'].encode()).hexdigest()
                    if line.get('sha256', actual) != actual:
                        raise ValueError('page text digest differs')
                    expected = self.sources.get(source_id, {}).get('sha256')
                    if expected and line.get('source_sha256', expected) != expected:
                        raise ValueError('page source digest differs')
                    line['sha256'] = actual
                    if line['passage_id'] in pages:
                        raise ValueError(f"a second line has the passage_id {line['passage_id']}")
                    pages[line['passage_id']] = line
                except (ValueError, KeyError, TypeError, AttributeError) as error:
                    if log:
                        self.log_error(source_id, path, f'line {number}: {type(error).__name__}: {error}',
                                       'src_source_passage', record=text[:500])
        return pages

    def load_pages(self, source_id, path):
        counts = dict(sha256=digest(path), passages=0, passages_added=0, discovery_added=0, scans_added=0,
                      evidence_updated=0)
        pages = self.read_pages(source_id, path, log=True)
        if pages:
            edition = self.source_rows(source_id, sorted({line['section_id'] for line in pages.values()}))
            counts.update(self.load_discovery(source_id, edition, pages))
            unnamed = sum(type(line.get('page_number')) is int and not line.get('method') and not is_scan(line)
                          and not is_reordered(line) for line in pages.values())
            counts.update(dict(pages_without_method=unnamed) if unnamed else {})
            counts.update(passages=len(pages), passages_added=self.load_passages(source_id, path, pages))
        return counts

    def load_passages(self, source_id, path, pages):
        db, stored, places = self.db, {}, {}
        for section in {line['section_id'] for line in pages.values()}:
            for ident, ordinal, locator, sha in db.execute(
                    'SELECT passage_id,ordinal,locator,span_sha256 FROM src_source_passage WHERE section_id=?', (section,)):
                stored[ident] = sha
                places[section, ordinal, locator] = ident
        rows, scans = [], []
        for ident, line in pages.items():
            place = line['section_id'], line['ordinal'], line['locator']
            if ident in stored:
                if stored[ident] == line['sha256']:
                    continue
                if (is_scan(line) or is_reordered(line) or is_table(line)) and self.is_page_text(source_id, line):
                    scans.append((ident, line['sha256']))
                elif stored[ident]:
                    self.log_error(source_id, path, 'the stored passage has another text; the stored text stays',
                                   'src_source_passage', ident, 'text', dict(
                                       {k: v for k, v in line.items() if k != 'text'}, stored_sha256=stored[ident]),
                                   status='note')
            elif place in places:
                self.log_error(source_id, path, f'the passage {places[place]} holds the same section, ordinal and locator',
                               'src_source_passage', ident, 'locator', {k: v for k, v in line.items() if k != 'text'})
            else:
                places[place] = ident
                rows.append((ident, line['section_id'], None, line['ordinal'], line['locator'], None, line['sha256']))
        for first in range(0, len(rows), PASSAGE_BATCH):
            with db:
                write(db, 'src_source_passage', rows=rows[first:first + PASSAGE_BATCH])
        if scans:
            with db:
                for ident, sha in scans:
                    write(db, 'src_source_passage', changes={'span_sha256': sha}, where='passage_id=?', params=(ident,))
                    for table in ontology.LINK_TABLES:
                        self.withdraw(table, 'passage_id=? AND text_sha256<>?', (ident, sha), 'The text of the passage changed.')
        return len(rows)

    def is_page_text(self, source_id, line):
        """True when discovery_record holds the text of the line, or no text of the page."""
        rows = self.db.execute('SELECT content FROM discovery_record WHERE source_id=? AND page_number=?',
                               (source_id, line.get('page_number'))).fetchall()
        return not rows or (line['text'],) in rows

    def load_discovery(self, source_id, edition, pages):
        """Write the discovery_record rows of the pages that the database does not hold, the better text of stored pages
        and the changed evidence of pages with an equal text. The triggers of discovery_record keep discovery_fts current.
        Return the counts."""
        numbered = [line for line in pages.values() if type(line.get('page_number')) is int]
        db, entry = self.db, self.sources.get(source_id, {})
        stored = {}         # page number -> {locator: (discovery ID, text, evidence)}
        for number, locator, *row in db.execute(
                'SELECT page_number,locator,discovery_id,content,evidence_json FROM discovery_record WHERE source_id=? AND '
                'edition_id=? AND page_number IS NOT NULL', (source_id, edition)):
            stored.setdefault(number, {})[locator] = row
        source = db.execute('SELECT source_sha256,source_kind,title,metadata_json FROM discovery_source WHERE source_id=? '
                            'AND edition_id=?', (source_id, edition)).fetchone()
        kind = source[1] if source else self.source_kind(source_id)
        absent = [line for line in numbered if line['page_number'] not in stored]
        if source is None and absent:
            meta = {k: entry[k] for k in ('title', 'publisher', 'edition', 'url', 'download_url', 'licence', 'language')
                    if entry.get(k) is not None}
            source = (entry.get('sha256'), kind, meta.get('title', ''), discovery._json(meta))
            if not source[0]:
                raise ValueError(f'source {source_id}: the source list gives no sha256 for discovery_source')
            text_status = 'extracted_text' if any(line['text'].strip() for line in numbered) else 'no_native_text'
            with db:
                db.execute('INSERT INTO discovery_source(source_id,edition_id,source_sha256,source_kind,title,metadata_json,'
                           'discovery_status,text_status,ocr_status,evidence_json,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                           (source_id, edition, *source, 'ready', text_status, 'pending', '{}', now()))
        if source is None:
            return dict(discovery_added=0, scans_added=0, evidence_updated=0)
        sha256, kind, title, metadata = source
        declared = str(json.loads(metadata).get('language') or entry.get('language') or '')
        # A language that code detected is a candidate, and no declaration of the source.
        candidate = '' if declared else self.languages.get(edition, '')
        status = 'declared' if declared else 'candidate' if candidate else 'undetermined'
        columns = ('discovery_id', 'source_id', 'edition_id', 'source_sha256', 'kind', 'source_kind', 'locator',
                   'page_number', 'language', 'language_candidate', 'language_declared', 'language_status', 'title',
                   'source_title', 'metadata_text', 'content', 'ngram_text', 'discovery_status', 'text_status',
                   'ocr_status', 'evidence_json', 'created_at')

        def result(line):
            """text_status, ocr_status and the evidence of the text of a page."""
            evidence = {'physical_page': line['page_number'], 'page_kind': line.get('page_kind'), 'source_sha256': sha256,
                        **{k: line[k] for k in PAGE_FIELDS if line.get(k) is not None}}
            if is_reordered(line) and line.get('layout_text'):
                evidence.update(previous_content=line['layout_text'],
                                layout_sha256=hashlib.sha256(line['layout_text'].encode()).hexdigest())
            if is_scan(line):
                return 'ocr_candidate', 'complete', dict(evidence, reading_sha256=line['sha256'], method=READINGS.get(
                    line.get('read_by'), 'reading of the page image'))
            return ('native_text_candidate' if line['text'] else 'no_native_text'), 'pending', dict(
                evidence, method='pdftotext' if is_reordered(line) else line.get('method'),
                page_count=len(numbered),
                classification='text output presence only', native_extraction_sha256=line['sha256'])

        rows, updates, same = [], [], []
        for line in absent:
            locator = f"PDF physical page {line['page_number']}" if kind == 'pdf' else line['locator']
            text_status, ocr_status, evidence = result(line)
            rows.append((discovery._stable_id(source_id, edition, locator), source_id, edition, sha256, 'discovery', kind,
                         locator, line['page_number'], declared, candidate, declared, status, '', title, '', line['text'],
                         discovery._ngram_text(line['text']), 'ready', text_status, ocr_status, discovery._json(evidence), now()))
        for line in numbered:
            records = stored.get(line['page_number'], {})
            record = records.get(f"PDF physical page {line['page_number']}") or (
                next(iter(records.values())) if len(records) == 1 else None)
            if record is None:
                continue
            ident, content, old = record
            old = json.loads(old or '{}')
            if content == line['text']:
                evidence = evidence_changes(old, line)
                if evidence != old:
                    same.append((discovery._json(evidence), ident))
                continue
            if not line['text'].strip():
                continue
            reading = 'page_reading' in old or 'reading_sha256' in old
            # Three stored texts can change: a short one, an earlier reading of the page image, and the text of a page
            # that now has its reading order, or its layout text again. Other text of the PDF file stays.
            if is_reordered(line) and not reading:
                text_status, ocr_status, evidence = result(line)
                before = {} if 'previous_content' in evidence else {
                    k: old[k] for k in ('previous_content', 'layout_sha256') if k in old} if 'layout_sha256' in old else dict(
                    previous_content=content, layout_sha256=hashlib.sha256(content.encode()).hexdigest())
                evidence.update(before)
            elif is_table(line) and not reading and 'layout_sha256' in old:
                text_status, ocr_status, evidence = result(line)
                evidence['previous_content'] = content
            elif is_scan(line) and (len(content.strip()) < SHORT_TEXT or 'reading_sha256' in old.get('page_reading', old)):
                text_status, ocr_status, evidence = result(line)
                evidence = dict(old, page_reading=evidence, previous_content=old.get('previous_content', content))
            else:
                continue
            updates.append((line['text'], discovery._ngram_text(line['text']), text_status, ocr_status,
                            discovery._json(evidence), ident))
        sql = f"INSERT INTO discovery_record({','.join(columns)}) VALUES({','.join('?' * len(columns))})"
        for first in range(0, len(rows), DISCOVERY_BATCH):
            with db:
                db.executemany(sql, rows[first:first + DISCOVERY_BATCH])
        for first in range(0, len(updates), DISCOVERY_BATCH):
            with db:
                db.executemany('UPDATE discovery_record SET content=?,ngram_text=?,text_status=?,ocr_status=?,'
                               'evidence_json=? WHERE discovery_id=?', updates[first:first + DISCOVERY_BATCH])
        for first in range(0, len(same), DISCOVERY_BATCH):
            with db:
                db.executemany('UPDATE discovery_record SET evidence_json=? WHERE discovery_id=?',
                               same[first:first + DISCOVERY_BATCH])
        return dict(discovery_added=len(rows), scans_added=len(updates), evidence_updated=len(same))

    # Records
    def load_records(self, source_id, path):
        if not path.is_file():
            raise ValueError('the marker .done exists, and the records file does not')
        page_file = self.path('pages', source_id)
        if not page_file.is_file():
            raise ValueError(f'no pages file {page_file}: the check of the records needs the text of the passages')
        if 'pages' not in self.state.get(source_id, {}):
            raise ValueError('the pages file of the source did not load')
        sha256 = digest(path)
        data, error = check_records.read_records(path)
        if error:
            raise ValueError(error)
        before = self.state[source_id].get('records') or {}
        pages = self.read_pages(source_id, page_file)
        known, begun = self.known_records(source_id, pages, bool(before))
        result = self.load_data(source_id, path, data, pages, before.get('renamed'), known, begun)
        waiting, rejected = result['waiting'], result['rejected']
        known = self.known_after(source_id, known, begun, result['accepted'])
        replaced = self.replace_corrected(source_id, path, result['accepted'], known, waiting + rejected)
        check_records.write_results(self.work / 'checked', source_id, result['accepted'], waiting, rejected)
        self.loading_file(source_id).unlink(missing_ok=True)
        self.log_entries(source_id, path, waiting + rejected)
        self.waiting.pop(source_id, None)
        self.keep_waiting(source_id, waiting + rejected)
        counts = dict(sha256=sha256, loaded=result['loaded'], stored=result['stored'],
                      merged={**before.get('merged', {}), **result['merged']}, renamed=result['renamed'],
                      unclear=result['unclear'], replaced=replaced, **self.tally(waiting, rejected))
        self.after_source(result['new_ids'])
        return counts

    @staticmethod
    def tally(waiting, rejected):
        states = Counter(entry['status'] for entry in rejected)
        return dict(waiting=len(waiting), refused=states['refused'], fields_removed=states['field_removed'],
                    rules_as_case=sum(e['status'] == 'field_changed' and e['field'] == 'kind' for e in rejected))

    def aliases(self):
        """Entity ID of a records file -> the stored entity that took its place."""
        kinds = self.index.kinds
        return {**{new: old for new, old in self.merged.items() if new not in kinds and old in kinds}, **self.replaced}

    def load_data(self, source_id, file, data, pages, renamed=None, known=None, begun=None):
        """Check, merge and load records. known, begun: known_records of the source; known is None for a first load, and
        begun is None for records without a correction. Return the accepted data, the entries that did not load and the
        counts."""
        kinds, aliases = self.index.kinds, self.aliases()
        if aliases and isinstance(data, dict):
            data = {name: [merge_labels.rewrite(name, row, aliases) for row in rows if not (
                        name == 'entities' and isinstance(row, dict) and row.get('entity_id') in aliases)]
                    if isinstance(rows, list) else rows for name, rows in data.items()}
        accepted, waiting, rejected = check_records.check(
            data, pages, kinds, source_id=source_id, meanings=self.entity_of, domains=self.domains, expected=self.listed,
            rules_as_case=True)
        accepted, mapping, unclear = merge_labels.merge(accepted, self.index, source_id)
        if begun:
            known = Known(source_id, [known or {}, begun], known.pages if known is not None else {})
        meanings, rules, moved = self.new_keys(source_id, accepted, renamed or {}, known)
        if meanings or rules:
            accepted = {name: rows if name == 'namespaces' else
                        [merge_labels.rewrite(name, row, (), meanings, rules) for row in rows]
                        for name, rows in accepted.items()}
        for entry in waiting + rejected:
            entry['record'] = merge_labels.rewrite(entry['list'], entry['record'], mapping, meanings, rules)
            entry['waiting_for'] = [meanings.get(i, mapping.get(i, i)) for i in entry['waiting_for']]
        if begun is not None:
            # A run that stops after this load names its records here: the next run can end them.
            check_records.write_json(self.loading_file(source_id), {
                name: [*begun.get(name, ()), *accepted.get(name, ())] for name in ('meanings', 'forms', 'facts', 'rules')})
        self.move_meanings(moved)
        result = self.loader.load(accepted, None, source_id, file)
        lines = result['refused'] + result['waiting']
        for line in lines:
            ident = line['error'].removesuffix(' is not stored').rsplit(' ', 1)[-1]
            entry = dict(list=LIST_OF.get(line['table'], line['table']), index=None,
                         waiting_for=[ident] if line['error'].endswith(' is not stored') else [],
                         **{k: line[k] for k in ('table', 'record_id', 'field', 'error', 'status', 'record')})
            (waiting if line['waiting'] else rejected).append(entry)
        merge_labels.append_unclear(self.unclear, unclear, self.unclear_known)
        self.merged.update(mapping)
        new_ids = self.remember(accepted, {(line['table'], line['record_id']) for line in lines}) | mapping.keys()
        return dict(accepted=accepted, waiting=waiting, rejected=rejected, new_ids=new_ids, loaded=result['loaded'],
                    stored=result['stored'], merged=mapping, renamed=dict(meanings, **rules), unclear=len(unclear))

    def new_keys(self, source_id, data, renamed, known=None):
        """Give a new ID to a meaning or a rule whose ID is the key of another stored record: two curators can use one
        ID for two records. Return both mappings old ID -> new ID, and the pairs (meaning ID, passage) of the meanings of an
        earlier load whose passage the file corrects: they keep their ID. With the known records of an earlier load, a rule
        gets its key from rule_keys."""
        meanings, rules, moved, end = {}, {}, [], '--' + source_id.lower()
        own = {(m['meaning_id'], m['entity_id'], m.get('passage_id')) for m in (known or {}).get('meanings', ())}

        def stored_meaning(ident):
            return self.db.execute('SELECT entity_id,passage_id FROM kb_meaning WHERE meaning_id=?', (ident,)).fetchone()
        for m in data.get('meanings', ()):
            ident, place = m['meaning_id'], (m['entity_id'], m.get('passage_id'))

            def is_moved(name, stored):
                return bool(stored and stored != place and stored[0] == place[0] and (name, *stored) in own and self.db.execute(
                    'SELECT 1 FROM src_source_passage WHERE passage_id=?', place[1:]).fetchone())
            stored = stored_meaning(ident)
            if not ident.endswith(end) and (ident in renamed or stored and stored != place and not is_moved(ident, stored)):
                meanings[ident] = ident = ident + end
                stored = stored_meaning(ident)
            if is_moved(ident, stored):
                moved.append((ident, place[1]))
        if known is not None:
            return meanings, self.rule_keys(data, known), moved
        for r in data.get('rules', ()):
            ident = r['rule_id']
            stored = self.db.execute('SELECT condition,action,passage_id FROM kb_inference_rule WHERE rule_id=? AND '
                                     'version=?', (ident, r['version'])).fetchone()
            if not ident.endswith(end) and (ident in renamed or stored and stored != (
                    r['condition'], r['action'], r['passage_id'])):
                rules[ident] = ident + end
        return meanings, rules, moved

    def move_meanings(self, moved):
        """Write the corrected passage into the stored meanings: the loader then finds each meaning under its ID."""
        if moved:
            with self.db:
                for ident, passage in moved:
                    self.keep_history('kb_meaning', self.stored_row('kb_meaning', 'meaning_id=?', (ident,)), self.last_day())
                    write(self.db, 'kb_meaning', changes=dict(passage_id=passage), where='meaning_id=?', params=(ident,))

    # Corrected records
    def loading_file(self, source_id):
        return self.work / 'checked' / f'{source_id}.loading.json'

    def known_records(self, source_id, pages, loaded):
        """(known, begun) with the entity IDs of the database. known: the records of the earlier loads of a source, or None
        without the accepted records of a load: the loop then ends no record of these loads. begun: the stored records of a
        load that stopped before the end of its correction. loaded: False without a receipt of the records file."""
        aliases = self.aliases()

        def read(part):
            return {name: [merge_labels.rewrite(name, row, aliases) for row in rows]
                    for name, rows in (self.read_checked(source_id, part) or {}).items() if isinstance(rows, list)}
        known = None
        if loaded and (self.work / 'checked' / f'{source_id}.accepted.json').is_file():
            known = Known(source_id, [read('accepted'), read('earlier')], pages)
        begun = {name: [row for row in rows if self.is_stored(name, row)] for name, rows in read('loading').items()}
        return known, {name: rows for name, rows in begun.items() if rows}

    def known_after(self, source_id, known, begun, accepted):
        """The known records with those records of a stopped load that the accepted records lack. A record that both hold is a
        new record of this load."""
        def content(name, record):
            if name == 'rules':
                return record['rule_id'], record['version'], rule_text(record)
            return record_key(name, record), record.get('passage_id')
        rest = {}
        for name, rows in begun.items():
            held = {content(name, row) for row in accepted.get(name, ())} if name != 'meanings' else ()
            rest[name] = [row for row in rows if content(name, row) not in held]
        if known is None and not any(rest.values()):
            return None
        return Known(source_id, [known or {}, rest], known.pages if known is not None else {})

    def own_rules(self, ident, known):
        """The stored versions of a rule: (rows of this source, rule ID for a new version). A row has rule_id, version, text
        and current. An ID with the end --SOURCE belongs to the same rule. When another source holds a version of the ID,
        a new version takes the ID with that end."""
        base, end = known.base(ident), known.end
        keys = {(r['rule_id'], r['version']) for r in known.rules_of.get(base, ())}
        rows = [dict(rule_id=i, version=v, text=(c, a, p), current=s == 'active' and until is None,
                     own=(i, v) in keys or p in known.pages)
                for i, v, c, a, p, s, until in self.db.execute(
                    'SELECT rule_id,version,condition,action,passage_id,status,valid_until FROM kb_inference_rule '
                    'WHERE rule_id IN (?,?) ORDER BY rule_id,version', (base, base + end))]
        foreign = any(row['rule_id'] == base and not row['own'] for row in rows)
        return [row for row in rows if row['own']], base + end if foreign or ident != base else ident

    def rule_keys(self, data, known):
        """Write the rule ID and the version of the database into each rule of a file that loads again. A rule with the text
        of an earlier load keeps its key. A corrected rule takes the next free version. Return the mapping of the IDs."""
        names, used, highest, rules = {}, set(), {}, []
        for r in data.get('rules', ()):
            ident = r['rule_id']
            rows, new_id = self.own_rules(ident, known)
            same = [(k['rule_id'], k['version']) for k in known.rules_of.get(known.base(ident), ()) if rule_text(k) == rule_text(r)]
            # A run that stopped before the end of the correction stored the corrected version already.
            same = same or [(row['rule_id'], row['version']) for row in rows if row['current'] and row['text'] == rule_text(r)]
            same = [key for key in same if key not in used]
            if same:
                key = max(same, key=lambda k: (k[1] == r['version'], k[1]))
            else:
                last = max((v for v in (highest.get(new_id), self.db.execute(
                    'SELECT max(version) FROM kb_inference_rule WHERE rule_id=?', (new_id,)).fetchone()[0]) if v is not None),
                    default=None)
                key = new_id, r['version'] if last is None or r['version'] > last else last + 1
            used.add(key)
            highest[key[0]] = max(key[1], highest.get(key[0], key[1]))
            if key[0] != ident:
                names[ident] = key[0]
            rules.append(dict(r, rule_id=key[0], version=key[1]))
        if rules:
            data['rules'] = rules
        return names

    def stored_support(self, fact):
        """(fact ID, support) of the assertion with the terms and the passage of a fact, or (None, None)."""
        ident = ontology.reasoning.stored_fact_id(self.db, fact_terms(fact))
        return next(((ident, s) for s in ontology.reasoning.fact_supports(self.db, ident)
                     if s['passage_id'] == fact['passage_id']), (None, None)) if ident else (None, None)

    def is_stored(self, name, record):
        """True when the database holds the record of an earlier load as a current record."""
        if name == 'facts':
            _, support = self.stored_support(record)
            return support is not None and (support['status'], support['valid_until']) == ('active', None)
        if name == 'rules':
            return self.db.execute("SELECT condition,action,passage_id FROM kb_inference_rule WHERE rule_id=? AND version=? AND "
                                   "status='active' AND valid_until IS NULL", (record['rule_id'], record['version'])
                                   ).fetchone() == rule_text(record)
        if name == 'meanings':
            return self.db.execute('SELECT entity_id,passage_id FROM kb_meaning WHERE meaning_id=? AND valid_until IS NULL',
                                   (record['meaning_id'],)).fetchone() == (record['entity_id'], record.get('passage_id'))
        return name == 'forms' and self.db.execute(
            'SELECT 1 FROM kb_meaning_form WHERE meaning_id=? AND form_id=? AND form_type=?', (
                record['meaning_id'], ontology.form_id(record['written_form'], record['language']), record['form_type'])
        ).fetchone() is not None

    def replace_corrected(self, source_id, path, accepted, known, open_entries, held=()):
        """End the earlier records that a corrected record of this load replaces. Write checked/ID.earlier.json: the known
        records that the database still holds and the accepted records lack. held: further records of the current file (a
        retry loads a part of the file). Return the count of the replaced records."""
        self.reopen_facts(source_id, path, accepted)
        if known is None:
            (self.work / 'checked' / f'{source_id}.earlier.json').unlink(missing_ok=True)
            return 0
        listed = {}     # every record of the current file, with the records that did not load
        for name, record in [(n, r) for data in (accepted, *held) for n, rows in data.items() if isinstance(rows, list)
                             for r in rows] + [(e['list'], e['record']) for e in open_entries]:
            try:
                listed.setdefault(name, {})[record_key(name, record)] = record
            except (KeyError, TypeError, AttributeError):    # a refused record without the fields of its key
                continue
        for entry in open_entries:
            # A fact that did not load with its new passage still stands in the file: its earlier passage stays.
            if entry['list'] == 'facts' and entry['status'] in OPEN:
                try:
                    listed.setdefault('facts', {})[fact_terms(entry['record'])] = entry['record']
                except (KeyError, TypeError, AttributeError):
                    continue
        steps = [*self.rule_steps(accepted, known, listed), *self.fact_steps(source_id, accepted, known, listed),
                 *self.meaning_steps(accepted, known), *self.form_steps(accepted, known, listed)]
        lines, failed = [], []
        if steps:
            # No index holds these columns: one read serves every step.
            self.used_rules = set(self.db.execute('SELECT DISTINCT rule_id,version FROM kb_fact_trace'))
            self.used_facts = {ident for ident, in self.db.execute('SELECT DISTINCT premise_fact_id FROM kb_fact_premise')}
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                for table, ident, step in steps:
                    self.db.execute('SAVEPOINT one_correction')
                    try:
                        lines.extend((table, ident, *line) for line in step())
                    except ontology.RECORD_ERRORS as error:
                        self.db.execute('ROLLBACK TO one_correction')
                        failed.append((table, ident, error))
                    self.db.execute('RELEASE one_correction')
        for table, ident, status, text in lines:
            self.log_error(source_id, path, text, table, ident, status=status)
        for table, ident, error in failed:
            self.log_error(source_id, path, error, table, ident)
        earlier, before = {}, self.read_checked(source_id, 'earlier') or {}
        for name in ('meanings', 'forms', 'facts', 'rules'):
            loaded = {record_key(name, r) for data in (accepted, *held) for r in data.get(name, ())}
            noted = {record_key(name, r) for r in before.get(name, ())}
            for record in known.get(name, ()):
                key = record_key(name, record)
                if key in loaded or not self.is_stored(name, record):
                    continue
                loaded.add(key)
                earlier.setdefault(name, []).append(record)
                if key not in listed.get(name, {}) and key not in noted:
                    self.log_error(source_id, path, 'the records file no longer holds this record; the stored record stays',
                                   ontology.RECORD_LISTS[name], check_records.record_id(name, record), record=record, status='note')
        check_records.write_json(self.work / 'checked' / f'{source_id}.earlier.json', earlier)
        return len({line[:2] for line in lines if line[2] == 'replaced'})

    def last_day(self):
        """The day of the correction for valid_until: today, or the as-of date of the database when it is earlier, so that
        the record is not current at that date."""
        today = ontology.present_day()
        return min(today, ontology.question_date(self.db) or today)

    def keep_history(self, table, row, day):
        text = json.dumps(row, sort_keys=True, ensure_ascii=False)
        ontology.insert(self.db, 'hist_record_withdrawal', (ontology.identity('wd', table, text, day), table, text, CORRECTED, day))

    def stored_row(self, table, where, params):
        cursor = self.db.execute(f'SELECT * FROM {table} WHERE {where}', params)
        names = [column[0] for column in cursor.description]
        return {k: v for k, v in zip(names, cursor.fetchone() or ()) if k not in ('_created_at', '_last_updated_at')}

    def rule_steps(self, accepted, known, listed):
        texts = {}
        before = {(r['rule_id'], r['version']) for r in known.get('rules', ())}
        for r in listed.get('rules', {}).values():
            # A refused rule can lack each field. Without its ID and its text it protects no stored rule.
            if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ('rule_id', 'condition', 'action', 'passage_id')):
                texts.setdefault(known.base(r['rule_id']), set()).add(rule_text(r))
        for r in accepted.get('rules', ()):
            if (r['rule_id'], r['version']) in before or not self.is_stored('rules', r):
                continue
            for row in self.own_rules(r['rule_id'], known)[0]:
                if row['current'] and row['text'] not in texts[known.base(r['rule_id'])]:
                    yield 'kb_inference_rule', f"{row['rule_id']} v{row['version']}", (
                        lambda row=row, r=r: self.end_rule(row, r))

    def end_rule(self, row, new):
        key = row['rule_id'], row['version']
        if not write(self.db, 'kb_inference_rule', changes=dict(status='withdrawn', valid_until=self.last_day()),
                     where="rule_id=? AND version=? AND status='active'", params=key).rowcount:
            return
        yield 'replaced', f"the corrected rule {new['rule_id']} v{new['version']} takes the place of this rule"
        if key in self.used_rules:
            yield 'note', 'derived facts used the replaced rule: run kb/ontology.py reason again'

    def fact_steps(self, source_id, accepted, known, listed):
        before = {record_key('facts', f): f for f in known.get('facts', ())}
        now_listed, new, moved, ended = listed.get('facts', {}), {}, {}, []
        for f in accepted.get('facts', ()):
            if record_key('facts', f) not in before and self.is_stored('facts', f):
                new[(*f['triple'][:2], f['passage_id'])] = f
                moved[fact_terms(f)] = f
        for key, f in before.items():
            corrected = moved.get(fact_terms(f)) or new.get((*f['triple'][:2], f['passage_id']))
            if corrected and key not in now_listed and fact_terms(f) not in now_listed and self.is_stored('facts', f):
                ended.append((f, corrected))
        others = self.other_holders(source_id, [f for f, _ in ended]) if ended else {}
        for f, corrected in ended:
            yield 'kb_fact', check_records.record_id('facts', f), (
                lambda f=f, corrected=corrected: self.end_fact(f, corrected, others.get(fact_terms(f), ())))

    def end_fact(self, fact, corrected, others):
        """End the support of the passage of an earlier fact. The fact ends when no other support is current."""
        (ident, _), day, passage = self.stored_support(fact), self.last_day(), fact['passage_id']
        for _, other in others:         # a work folder of an earlier version holds supports that the database lacks
            ontology.add_support(self.db, ident, other['passage_id'], other.get('valid_from'), other.get('valid_until'),
                                 ontology.fact_annotations(other))

        def rows():
            # A passage can hold several statements of the fact, and each one has its row.
            keys = [row[0] for row in self.db.execute(f'SELECT rowid FROM {ontology.SUPPORT_TABLE} WHERE fact_id=? AND passage_id=? '
                                                      'ORDER BY rowid', (ident, passage))]
            return {('kb_fact', None): self.stored_row('kb_fact', 'fact_id=?', (ident,)),
                    **{(ontology.SUPPORT_TABLE, key): self.stored_row(ontology.SUPPORT_TABLE, 'rowid=?', (key,)) for key in keys}}
        earlier = rows()
        keeper = ontology.end_support(self.db, ident, passage, day)
        for place, row in rows().items():
            if earlier.get(place) and earlier[place] != row:
                self.keep_history(place[0], earlier[place], day)
        if keeper and fact_terms(corrected) == fact_terms(fact):
            yield 'replaced', 'the corrected passage takes the place of the earlier one'
        elif keeper:
            source = next((f'the records file of {name} holds this fact' for name, other in others
                           if other['passage_id'] == keeper), 'another passage states this fact')
            yield 'note', f'{source}: it stays with the passage {keeper}'
        else:
            yield 'replaced', f"the corrected fact {check_records.record_id('facts', corrected)} takes the place of this fact"
            later = min(((s['valid_from'], s['passage_id']) for s in ontology.reasoning.fact_supports(self.db, ident)
                         if s['status'] == 'active' and s['valid_from'] and s['valid_from'] > day
                         and (s['valid_until'] is None or s['valid_until'] > s['valid_from'])), default=None)
            if later:
                yield 'note', f'the passage {later[1]} states this fact from {later[0]}'
            if ident in self.used_facts:
                yield 'note', 'derived facts used the replaced fact: run kb/ontology.py reason again'

    def other_holders(self, source_id, facts):
        """Terms of a fact -> [(source ID, fact)] of the other loaded records files that hold it."""
        found, aliases, wanted = {}, self.aliases(), {fact_terms(f) for f in facts}
        for other in sorted(name for name, state in self.state.items() if state.get('records') and name != source_id):
            path = self.work / 'checked' / f'{other}.accepted.json'
            for fact in json.loads(path.read_text(encoding='utf-8')).get('facts', ()) if path.is_file() else ():
                fact = merge_labels.rewrite('facts', fact, aliases)
                if fact_terms(fact) in wanted and fact.get('status') != 'withdrawn' and self.db.execute(
                        'SELECT 1 FROM src_source_passage WHERE passage_id=?', (fact['passage_id'],)).fetchone():
                    found.setdefault(fact_terms(fact), []).append((other, fact))
        return found

    def reopen_facts(self, source_id, path, accepted):
        """Make a support of this load current again when an earlier correction of a records file ended it."""
        ended = []
        for fact in accepted.get('facts', ()):
            ident, support = self.stored_support(fact)
            if support and support['valid_until'] is not None and not fact.get('valid_until') and fact.get('status') != 'withdrawn':
                ended.append((ident, support))
        if not ended:
            return
        corrected = {(json.loads(record)['fact_id'], json.loads(record)['passage_id'], day) for record, day in self.db.execute(
            'SELECT record,withdrawn_on FROM hist_record_withdrawal WHERE table_name IN (?,?) AND reason=?',
            ('kb_fact', ontology.SUPPORT_TABLE, CORRECTED))}
        with self.db:
            for ident, support in ended:
                if (ident, support['passage_id'], support['valid_until']) in corrected:
                    # Only a row of src_fact_passage has a status: a correction of an earlier version changed kb_fact alone.
                    changes = dict(valid_until=None, **({'status': 'active'} if support['status'] == 'withdrawn' else {}))
                    ontology.change_support(self.db, ident, support['passage_id'], changes)

    def meaning_steps(self, accepted, known):
        before = {}
        for m in known.get('meanings', ()):
            before.setdefault((m['meaning_id'], m['entity_id']), []).append(m)
        for m in accepted.get('meanings', ()):
            old = before.get((m['meaning_id'], m['entity_id']), ())
            given = json.loads(ontology.meaning_definitions(m)[1])
            gone = {v['@value'] for o in old for v in json.loads(ontology.meaning_definitions(o)[1])} - {v['@value'] for v in given}
            if old and any(o.get('passage_id') != m.get('passage_id') for o in old) and self.is_stored('meanings', m):
                yield 'kb_meaning', m['meaning_id'], lambda: [
                    ('replaced', 'the corrected passage takes the place of the earlier passage')]
            if given and gone:
                yield 'kb_meaning', m['meaning_id'], (lambda m=m, given=given, gone=gone: self.redefine(m, given, gone))

    def form_steps(self, accepted, known, listed):
        before, new = {record_key('forms', f): f for f in known.get('forms', ())}, {}
        for f in accepted.get('forms', ()):
            if record_key('forms', f) not in before and self.is_stored('forms', f):
                new[f['meaning_id'], f['language'], f['form_type']] = f
        for key, f in before.items():
            corrected = new.get((f['meaning_id'], f['language'], f['form_type']))
            if corrected and key not in listed.get('forms', {}) and self.is_stored('forms', f):
                yield 'kb_meaning_form', key, (lambda f=f, corrected=corrected: self.end_form(f, corrected))

    def end_form(self, form, corrected):
        where = 'meaning_id=? AND form_id=? AND form_type=?'
        params = form['meaning_id'], ontology.form_id(form['written_form'], form['language']), form['form_type']
        row = dict(self.stored_row('kb_meaning_form', where, params), written_form=form['written_form'], language=form['language'])
        self.keep_history('kb_meaning_form', row, self.last_day())
        write(self.db, 'kb_meaning_form', delete=True, where=where, params=params)
        entity = self.entity_of.get(form['meaning_id'])
        if not self.db.execute('SELECT 1 FROM kb_meaning_form JOIN kb_meaning USING(meaning_id) WHERE entity_id=? AND form_id=? '
                               'AND valid_until IS NULL', (entity, params[1])).fetchone():
            self.index.labels.get((merge_labels.normalize(form['written_form']), form['language'].lower()), set()).discard(entity)
        yield 'replaced', f"the corrected form {corrected['written_form']} takes the place of this form"

    def redefine(self, meaning, given, gone):
        """Write the corrected definitions of a meaning. gone: the definition texts of the earlier file that the file lacks."""
        ident = meaning['meaning_id']
        row = self.stored_row('kb_meaning', 'meaning_id=?', (ident,))
        stored = json.loads(row['definitions'])
        if row['valid_until'] is not None or row['definition'] not in gone and not any(v['@value'] in gone for v in stored):
            return
        values = {v['@value'] for v in given}
        tags = {v['@value']: v['@language'] for v in stored if v['@language'] != ontology.UNDETERMINED}
        given = [dict(v, **{'@language': tags.get(v['@value'], v['@language'])}) for v in given]
        held = {v['@language'].lower() for v in given}
        kept = [v for v in stored if v['@value'] not in gone | values and v['@language'].lower() not in held]
        self.keep_history('kb_meaning', dict(row, definitions=ontology.json_values(
            [v for v in stored if v['@value'] not in values])), self.last_day())
        write(self.db, 'kb_meaning', changes=dict(definition=given[0]['@value'], definitions=ontology.json_values(given + kept)),
              where='meaning_id=?', params=(ident,))
        ontology.retag_definitions(self.db, self.loader.sources, [ident], self.loader.order)
        entity = meaning['entity_id']
        self.index.definitions[entity] = {merge_labels.normalize(text) for text, in self.db.execute(
            'SELECT definition FROM kb_meaning WHERE entity_id=:e AND valid_until IS NULL UNION SELECT json_extract(j.value,'
            "'$.\"@value\"') FROM kb_meaning m,json_each(m.definitions) j WHERE m.entity_id=:e AND m.valid_until IS NULL",
            dict(e=entity)) if text}
        yield 'replaced', 'the corrected definition takes the place of the earlier definition'

    def remember(self, data, lost):
        """Add the loaded records to the state in memory and the new entities to entities.jsonl. Return the new IDs."""
        new, lines, labels = set(), [], {}
        for m in data.get('meanings', ()):
            if ('kb_meaning', m['meaning_id']) in lost:
                continue
            if m['meaning_id'] not in self.entity_of:
                self.entity_of[m['meaning_id']] = m['entity_id']
                self.meanings_of.setdefault(m['entity_id'], []).append(m['meaning_id'])
                new.add(m['meaning_id'])
            for text in merge_labels.definitions_of(m):
                self.index.define(m['entity_id'], text)
        for f in data.get('forms', ()):
            entity = self.entity_of.get(f['meaning_id'])
            if entity:
                self.index.label(entity, f['written_form'], f['language'])
                labels.setdefault(entity, set()).add((f['written_form'], f['language'], f['form_type']))
        for e in data.get('entities', ()):
            ident = e['entity_id']
            if ('kb_entity', ident) in lost or ident in self.index.kinds:
                continue
            self.index.add(ident, e['kind'], e.get('iri'))
            new.add(ident)
            if e.get('status', 'active') == 'active':
                lines.append(dict(entity_id=ident, iri=e.get('iri'), kind=e['kind'],
                                  labels=[list(x) for x in sorted(labels.get(ident, ()))]))
        for d in data.get('domains', ()):
            if ('kb_domain', d['domain_id']) not in lost and d['domain_id'] not in self.domains:
                self.domains.add(d['domain_id'])
                new.add(d['domain_id'])
        self.list_entities(lines)
        return new

    # Records that wait for a missing ID
    def read_waiting(self):
        """Read the open entries of an earlier run."""
        self.waiting, self.wanted = {}, {}
        for source_id, state in self.state.items():
            counts = state.get('records') or {}
            if counts.get('waiting') or counts.get('refused'):
                self.keep_waiting(source_id, self.read_checked(source_id, 'waiting') +
                                  self.read_checked(source_id, 'rejected'))

    def read_checked(self, source_id, part):
        path = self.work / 'checked' / f'{source_id}.{part}.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []

    def keep_waiting(self, source_id, entries):
        """Keep the entries that name a missing ID. wanted: missing ID -> the sources that need it."""
        entries = [entry for entry in entries if entry['waiting_for'] and entry['status'] in OPEN]
        if entries:
            self.waiting[source_id] = entries
        for ident in {ident for entry in entries for ident in entry['waiting_for']}:
            self.wanted.setdefault(ident, set()).add(source_id)

    def after_source(self, new_ids):
        """Load the waiting records whose missing ID now exists. A retry can add further IDs."""
        while new_ids:
            sources = {s for ident in new_ids for s in self.wanted.pop(ident, ())} & self.waiting.keys()
            new_ids = set()
            for source_id in sorted(sources):
                if source_id in self.held():
                    self.pending_held.add(source_id)
                    continue
                entries = self.waiting.pop(source_id)
                try:
                    new_ids |= self.retry(source_id, entries)
                except (ValueError, KeyError, TypeError, OSError) as error:
                    self.keep_waiting(source_id, entries)
                    self.log_error(source_id, self.path('records', source_id), error, status='source_failed',
                                   field='retry')

    def retry(self, source_id, entries):
        path, data = self.path('records', source_id), {}
        for entry in entries:
            data.setdefault(entry['list'], []).append(entry['record'])
        pages = self.read_pages(source_id, self.path('pages', source_id))
        known, begun = self.known_records(source_id, pages, True)
        result = self.load_data(source_id, path, data, pages, None, known, begun)
        known = self.known_after(source_id, known, begun, result['accepted'])

        def key(entry):
            return entry['table'], entry['record_id']
        still_open = {key(e) for e in result['waiting'] + result['rejected'] if e['status'] in OPEN}
        for entry in entries:
            if key(entry) not in still_open:
                self.log_error(source_id, path, 'the missing ID exists now', entry['table'], entry['record_id'],
                               status='loaded')
        retried = {key(e) for e in entries}
        parts = {}
        for part in ('waiting', 'rejected'):
            parts[part] = [e for e in self.read_checked(source_id, part)
                           if not (e['waiting_for'] and e['status'] in OPEN and key(e) in retried)] + result[part]
        # The accepted records of a retry belong to the current file: a later correction compares with them.
        accepted = self.read_checked(source_id, 'accepted') or {}
        replaced = self.replace_corrected(source_id, path, result['accepted'], known, parts['waiting'] + parts['rejected'], (accepted,))
        for name, rows in result['accepted'].items():
            if isinstance(rows, list):
                keys = {record_key(name, row) for row in rows}
                accepted[name] = [row for row in accepted.get(name, ()) if record_key(name, row) not in keys] + rows
        check_records.write_results(self.work / 'checked', source_id, accepted, parts['waiting'], parts['rejected'])
        self.loading_file(source_id).unlink(missing_ok=True)
        self.keep_waiting(source_id, result['waiting'] + result['rejected'])
        state = (self.state.get(source_id) or {}).get('records')
        if state:
            state.update(self.tally(parts['waiting'], parts['rejected']))
            state['loaded'] = dict(Counter(state['loaded']) + Counter(result['loaded']))
            state['replaced'] = state.get('replaced', 0) + replaced
            state['merged'].update(result['merged'])
            state['renamed'].update(result['renamed'])
            self.save(source_id)
        return result['new_ids']

    # Media references
    def load_media(self, source_id, path):
        db = self.db
        if not db.execute('SELECT 1 FROM src_source_passage WHERE section_id=? LIMIT 1', ('sec:' + source_id,)).fetchone():
            return None
        sha256, counts = digest(path), Counter()
        with open(path, encoding='utf-8') as file:
            lines = [(number, text) for number, text in enumerate(file, 1) if text.strip()]
        for first in range(0, len(lines), MEDIA_BATCH):
            errors = []
            with db:
                db.execute('BEGIN IMMEDIATE')
                for number, text in lines[first:first + MEDIA_BATCH]:
                    record = text[:500]
                    db.execute('SAVEPOINT one_reference')
                    try:
                        record = json.loads(text)
                        done = media_reference.add_reference(db, record, self.media_root)
                        counts['stored' if done['idempotent'] else 'loaded'] += 1
                        counts['segments'] += done['segments']
                    except ontology.RECORD_ERRORS as error:
                        db.execute('ROLLBACK TO one_reference')
                        errors.append((number, record, error))
                    db.execute('RELEASE one_reference')
            for number, record, error in errors:
                counts['refused'] += 1
                self.log_error(source_id, path, f'line {number}: {error}', 'media_reference',
                               record.get('record_id') if isinstance(record, dict) else None, record=record)
        return dict(sha256=sha256, **{k: counts[k] for k in ('loaded', 'stored', 'segments', 'refused')})

    # Items and links
    def withdraw(self, table, where, params, reason):
        """Move rows of an item or a link table to hist_record_withdrawal. A link to a withdrawn item gets open."""
        db, today = self.db, datetime.now(timezone.utc).date().isoformat()
        columns = links.ITEM_COLUMNS if table == 'src_document_item' else links.LINK_COLUMNS
        rows = db.execute(f"SELECT {','.join(columns)} FROM {table} WHERE {where} ORDER BY 1", params).fetchall()
        for row in rows:
            text = json.dumps(dict(zip(columns, row)), sort_keys=True, ensure_ascii=False)
            ontology.insert(db, 'hist_record_withdrawal', (ontology.identity('wd', table, text, today), table, text, reason, today))
            if table == 'src_document_item':
                write(db, 'src_passage_link', changes=dict(target_item_id=None, status='open', reason='target_absent',
                                                           candidates_json='[]'), where='target_item_id=?', params=row[:1])
                write(db, table, changes=dict(parent_item_id=None), where='parent_item_id=?', params=row[:1])
        for row in rows:
            write(db, table, delete=True, where=f'{columns[0]}=?', params=row[:1])
        return len(rows)

    def read_rows(self, source_id, path, table):
        """The header of an items or a link file, and its rows as (line number, row)."""
        head, rows = {}, []
        with open(path, encoding='utf-8') as lines:
            for number, text in enumerate(lines, 1):
                if not text.strip():
                    continue
                try:
                    row = json.loads(text)
                    if not isinstance(row, dict):
                        raise ValueError('a line is one JSON object')
                    if row.get('header'):
                        head = row
                    else:
                        rows.append((number, row))
                except ValueError as error:
                    self.log_error(source_id, path, f'line {number}: {error}', table, record=text.rstrip('\n'))
        return head, rows

    def load_rows(self, source_id, path, table, change=None):
        """Load the rows of one items or link file, each in its own savepoint. change: function of a row before its load."""
        db, columns = self.db, links.ITEM_COLUMNS if table == 'src_document_item' else links.LINK_COLUMNS
        known = {ident: (sha, edition) for ident, sha, edition in db.execute(
            'SELECT passage_id,span_sha256,edition_id FROM src_source_passage JOIN document_section USING(section_id) '
            'JOIN document_edition USING(edition_id) WHERE document_id=?', ('doc:' + source_id,))}
        if not known:
            return None
        counts, key = Counter(), columns[0]
        head, rows = self.read_rows(source_id, path, table)
        names = {str(row.get(key)) for _, row in rows}
        for first in range(0, len(rows), LINK_BATCH):
            errors = []
            with db:
                db.execute('BEGIN IMMEDIATE')
                for number, record in rows[first:first + LINK_BATCH]:
                    db.execute('SAVEPOINT one_row')
                    try:
                        sha, edition = known.get(record.get('passage_id'), (None, None))
                        if edition is None:
                            raise ValueError(f"{record.get('passage_id')} is no passage of the source")
                        if record.get('text_sha256') != sha:
                            raise ValueError('the stored passage has another text')
                        if record.get('edition_id', edition) != edition:
                            raise ValueError(f'the passage belongs to the edition {edition}')
                        counts[self.load_row(table, columns, change(record) if change else record)] += 1
                    except ontology.RECORD_ERRORS as error:
                        db.execute('ROLLBACK TO one_row')
                        errors.append((number, record, error))
                    db.execute('RELEASE one_row')
            for number, record, error in errors:
                counts['refused'] += 1
                self.log_error(source_id, path, f'line {number}: {error}', table, record.get(key), record=record)
        with db:
            for passage, sha in sorted((head.get('pages') or {}).items()):
                if known.get(passage, (None,))[0] == sha:
                    absent = [ident for ident, in db.execute(f'SELECT {key} FROM {table} WHERE passage_id=? '
                                                             "AND (method=? OR substr(method,1,length(?)+1)=?||':')",
                                                             (passage, *[head['method']] * 3)) if ident not in names]
                    for ident in absent:
                        counts['withdrawn'] += self.withdraw(table, f'{key}=?', (ident,), 'A later run of the method gives no such row.')
        return dict(sha256=digest(path), method_version=head.get('method_version'), skipped_forms=head.get('skipped_forms'),
                    **{k: counts[k] for k in ('loaded', 'changed', 'stored', 'refused', 'withdrawn')})

    def load_row(self, table, columns, row):
        """Insert or change one row. Return loaded, changed or stored."""
        unknown = row.keys() - set(columns)
        if unknown:
            raise ValueError(f'unknown fields: {sorted(unknown)}')
        row = {name: row.get(name) for name in columns}
        stored = self.db.execute(f"SELECT {','.join(columns)} FROM {table} WHERE {columns[0]}=?", (row[columns[0]],)).fetchone()
        if stored is None:
            write(self.db, table, list(row.values()), columns=columns)
            return 'loaded'
        changes = {name: value for (name, value), old in zip(row.items(), stored) if value != old}
        if changes:
            write(self.db, table, changes=changes, where=f'{columns[0]}=?', params=(row[columns[0]],))
        return 'changed' if changes else 'stored'

    def load_items(self, source_id, path):
        parents = {}

        def without_parent(row):
            # The parent can follow in the file: its ID enters after all rows.
            if row.get('parent_item_id'):
                parents[row['item_id']] = row
            old = self.db.execute('SELECT parent_item_id FROM src_document_item WHERE item_id=?', (row.get('item_id'),)).fetchone()
            return dict(row, parent_item_id=old[0] if old else None)
        counts = self.load_rows(source_id, path, 'src_document_item', without_parent)
        if counts is not None:
            stored = {ident for ident, in self.db.execute(
                'SELECT item_id FROM src_document_item JOIN document_edition USING(edition_id) WHERE document_id=?', ('doc:' + source_id,))}
            with self.db:
                for ident, row in parents.items():
                    parent = row['parent_item_id']
                    if parent in stored and ident in stored:
                        write(self.db, 'src_document_item', changes=dict(parent_item_id=parent), where='item_id=? AND parent_item_id IS NOT ?',
                              params=(ident, parent))
            for ident, row in parents.items():
                if row['parent_item_id'] not in stored:
                    self.log_error(source_id, path, f"the parent {row['parent_item_id']} is not stored", 'src_document_item',
                                   ident, 'parent_item_id', row, status='field_removed')
        return counts

    load_docling_items = load_items

    def load_links(self, source_id, path):
        entities, tables = dict(self.replaced), dict(target_item_id=('src_document_item', 'item_id'),
                                                     target_document_id=('source_document', 'document_id'),
                                                     target_entity_id=('kb_entity', 'entity_id'),
                                                     target_passage_id=('src_source_passage', 'passage_id'))
        entities.update((new, old) for new, old in self.merged.items() if new not in self.index.kinds)

        def with_target(row):
            if row.get('target_entity_id') in entities:
                row = dict(row, target_entity_id=entities[row['target_entity_id']])
            for name, (table, key) in tables.items():
                ident = row.get(name)
                if ident and not self.db.execute(f'SELECT 1 FROM {table} WHERE {key}=?', (ident,)).fetchone():
                    if row['link_kind'] == 'entity':
                        raise ValueError(f'{ident} is not stored')
                    return dict(row, **{name: None}, status='open', reason='target_absent', candidates_json=json.dumps([{key: ident}]))
            return row
        counts = self.load_rows(source_id, path, 'src_passage_link', with_target)
        if counts is not None:
            counts['open_targets'] = self.db.execute(
                "SELECT count(*) FROM src_passage_link WHERE status<>'resolved' AND passage_id IN (SELECT passage_id FROM "
                'src_source_passage JOIN document_section USING(section_id) JOIN document_edition USING(edition_id) '
                'WHERE document_id=?)', ('doc:' + source_id,)).fetchone()[0]
        return counts

    load_entity_links = load_abbreviation_links = load_links

    def load_forms(self, source_id, path):
        """Load the proposed forms of kb/abbreviations.py. A form that does not load goes to the error log."""
        page_file = self.path('pages', source_id)
        data, error = check_records.read_records(path)
        if error:
            raise ValueError(error)
        result = self.load_data(source_id, path, data, self.read_pages(source_id, page_file) if page_file.is_file() else {})
        self.log_entries(source_id, path, result['waiting'] + result['rejected'])
        self.after_source(result['new_ids'])
        return dict(sha256=digest(path), loaded=result['loaded'], stored=result['stored'],
                    **self.tally(result['waiting'], result['rejected']))

    def complete_links(self):
        """Look for the targets of the links without one. The rows of a held source wait."""
        held = {'doc:' + name for name in self.held()}
        if not self.links_pending.exists() or self.links_held == held:
            return
        start, clock, counts = now(), time.perf_counter(), Counter()
        with self.lock():
            rows = list(links.complete(self.db, held))
            for first in range(0, len(rows), LINK_BATCH):
                with self.db:
                    self.db.execute('BEGIN IMMEDIATE')
                    for row in rows[first:first + LINK_BATCH]:
                        ident = row.pop('link_id')
                        write(self.db, 'src_passage_link', changes=row, where='link_id=?', params=(ident,))
                        counts[row['status']] += 1
        self.links_held = held
        if not held:
            self.links_pending.unlink()
        ontology.append_lines(self.work / 'logs/pipeline.jsonl', [dict(
            source_id=None, stage='complete-links', status='loaded', start=start, end=now(),
            seconds=round(time.perf_counter() - clock, 3), **counts)])

    # The loop
    def run(self, once=False, poll=5.0, rescan=2.0):
        """Load until the file STOP exists, or, with once, until no input is left. Return the counts of the run."""
        clock, done, stop = time.perf_counter(), Counter(), self.work / 'STOP'
        while not stop.exists():
            order, scanned = self.due(), time.perf_counter()
            if not order:
                try:
                    self.complete_links()
                except sqlite3.OperationalError as error:
                    if not is_busy(error):
                        raise
                if once:
                    break
                time.sleep(poll)
            for part, source_id, key in order:
                # Records that arrive during the run go before the pages that wait.
                if stop.exists() or part != 'records' and time.perf_counter() - scanned > rescan:
                    break
                if self.seen.get((part, source_id), 0) != key:
                    self.run_part(part, source_id, key)
                    done[part] += 1
        stop.unlink(missing_ok=True)
        unnamed = sum((state.get('pages') or {}).get('pages_without_method', 0) for state in self.state.values())
        return dict(files=dict(done), seconds=round(time.perf_counter() - clock, 3), sources=len(self.state),
                    waiting_sources=len(self.waiting), **(dict(missing=[
                        f'{unnamed} pages name no reader of their text (key method). The evidence of their records names none. '
                        'loaded/ID.json gives the count of each source.']) if unnamed else {}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    place = parser.add_mutually_exclusive_group(required=True)
    place.add_argument('--db', type=Path, help='existing knowledge base')
    place.add_argument('--kb', metavar='ALIAS', help='knowledge base of the catalogue: the loop writes into its present writer: a file, the server, or both')
    parser.add_argument('--profile', help='with --kb: name of a server profile; default: the profile of the route')
    parser.add_argument('--collection', help='with --kb: ID of the collection on the server')
    parser.add_argument('--config', type=Path, help='with --kb: JSON object mapping KB aliases to database files')
    parser.add_argument('--data-root', type=Path, help='with --kb: checkout with the canonical kb/ databases')
    parser.add_argument('--work', type=Path, required=True, help='work directory')
    parser.add_argument('--source-list', type=Path, nargs='+', required=True, help='source lists (JSON Lines)')
    parser.add_argument('--error-log', type=Path, required=True, help='JSON Lines file; the loop appends')
    parser.add_argument('--languages', type=Path, help='detected languages, a JSON list of {source_id, language}')
    parser.add_argument('--media', type=Path, help='folder of the files ID.media.jsonl')
    parser.add_argument('--media-root', type=Path, help='root folder of the key local_path of a media reference')
    parser.add_argument('--parts', nargs='+', choices=PARTS, default=list(PARTS),
                        help='parts that this run loads (default: all)')
    parser.add_argument('--hold', type=Path, help='JSON list of source IDs that stay out of this run')
    parser.add_argument('--once', action='store_true', help='end when no input is left')
    parser.add_argument('--poll', type=float, default=5.0, help='seconds between two looks at an empty queue')
    lock_option(parser)
    args = parser.parse_args(argv)
    for path in args.source_list:
        if not path.is_file():
            raise ValueError(f'{path}: no such source list')
    args.work.mkdir(parents=True, exist_ok=True)
    own = os.open(args.work / 'ingest_loop.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(own, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError(f'another ingest loop runs on {args.work}') from None
    with store_of(args) as (path, server, both):
        loop = Loop(path, args.work, args.source_list, args.error_log, args.media, args.media_root, args.languages,
                    args.parts, args.hold, server, args.lock_seconds, both)
        print(json.dumps(dict(started=now(), pid=os.getpid(), entities=len(loop.index.kinds))), flush=True)
        try:
            result = loop.run(args.once, args.poll)
            if server is not None:
                result.update(copy='postgresql', revision=server.session.one('SELECT revision FROM kb_state'))
            if both is not None:
                result.update(both.reply())
        finally:
            loop.db.close()
            os.close(own)
    print(json.dumps(result if server is not None else dict(result, file_checked=ontology.keep_file_check(path))), flush=True)
    return 0


@contextmanager
def store_of(args):
    """(database file, None, None), or (a path in the folder with the side files, connection, None) for a collection of the server, or
    (database file, None, Feed) for a collection with the route parallel."""
    if args.db is not None:
        yield args.db, None, None
        return
    import collection_load
    target = collection_load.Target(args)
    if target.route.route == 'parallel':
        import parallel_store
        with both_stores(target.file()):
            yield target.file(), None, parallel_store.Feed(target)
        return
    with collection_load.server_writer(target) as found:
        if found is not None:
            passages.use_checks(passages.kb_checks(found[1]))
        yield (target.file(), None, None) if found is None else (found[1], found[0], None)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)

"""Name each cause of a search without a match, and search again through the stored forms, links and passages of the term.

search_kbs and the list tools of kb/mcp_catalog.py call recover() for a request that found no record. Each step uses the
present search (catalog_search.search_bounded) with other arguments. The module holds no index and writes nothing. A
recovered record is no match of the request: it has the step that found it, the stored form or link, and its limit.
"""
from contextlib import closing, contextmanager
from itertools import chain
import json
import re
import shlex
import sqlite3
import time

from catalog_ranking import UNSPACED_SCRIPT
from discovery import QUESTION_WORDS, _uppercase_form, _words, expand_query, form_entities, form_runs, word_runs
from external_sources import PROVIDERS
from file_cache import file_value
import search_index
from search_index import VERSIONS, _cache_path, _edit_distance_one_transposition, _letters, _normalize, register_normalized
from settings import count_limit

ERRORS = (OSError, ValueError, KeyError, sqlite3.Error)
RECOVERY = 1_000        # records, and documents of each cause, in one reply
# The order of the steps. A concept can have many links, so the step `linked concepts` runs last.
STEPS = ('written forms', 'other filters', 'original passages', 'linked concepts')
# The links that one stored fact gives between two concepts, the closest first.
LINKS = ('owl:sameAs', 'skos:exactMatch', 'owl:equivalentClass', 'skos:closeMatch', 'skos:broader', 'rdfs:subClassOf',
         'skos:broadMatch', 'skos:narrower', 'skos:narrowMatch', 'skos:related', 'skos:relatedMatch')
# Each class has a link to these classes, so the link says nothing about the term.
EVERY_CLASS = {'owl:Thing', 'owl:Nothing', 'rdfs:Resource', 'rdfs:Class', 'owl:Class'}
FILTERS = ('language', 'subject', 'kinds', 'kind', 'media_types', 'annotation_filters', 'source_id', 'edition_id', 'source_kind',
           'discovery_status', 'text_status')
# States of catalog_search that say: the source does not support an argument of the request.
UNSUPPORTED = {'kind-unsupported', 'unsupported-mode', 'discovery-unavailable', 'discovery-filter-unsupported',
               'annotation-filter-unsupported', 'media-annotation-filter-unsupported', 'private-annotation-filter-unsupported',
               'private-filter-unsupported', 'private-semantic-unsupported', 'semantic-filter-unsupported', 'semantic-off'}
WITHOUT_TEXT = ('metadata_only', 'no_native_text', 'ocr_pending', 'ocr_failed', 'damaged')
NO_MATCH = 'The record is no match of the request. Open it and compare it with the question.'
LINKED = 'The record is about the linked concept. No stored record extends it to the concept of the request.'
SHORTENED = ('The size limit of this reply leaves out a part of recovery. The argument reply_bytes gives the limit, and '
             'reply_bytes 0 sets no limit.')
LONG_TERM = 4096        # characters, as MAX_HOOK_BYTES of harness/operations.py


def page_of(args):
    """The count of the records of a reply, None for each one, and the offset."""
    try:
        limit = count_limit(args.get('recovery_limit'), RECOVERY)
    except ValueError:
        raise ValueError('recovery_limit must be 0 for every record or a positive integer') from None
    offset = args.get('recovery_offset', 0)
    if type(offset) is not int or offset < 0:
        raise ValueError('recovery_offset must be a nonnegative integer')
    return limit, offset


def needed(term, matches, total, only_links=lambda: False):
    """True for a search text without a match, and when every match of the request is a link between two concepts.

    matches holds one page. only_links() reads the matches of the other pages, when this page has nothing else than links."""
    if not (isinstance(term, str) and term.strip()):
        return False
    if not all(row['kind'] == 'fact' and row['record'].get('predicate') in LINKS for row in matches):
        return False
    return not total or total == len(matches) or only_links()


def all_links(databases, identities):
    """True when each of these identities is a stored link between two concepts."""
    facts = {}
    for alias, kind, ident, _ in identities:
        if kind != 'fact':
            return False
        facts.setdefault(alias, set()).add(ident)
    return all(alias in databases and databases[alias].execute(
        'SELECT count(*) FROM kb_fact WHERE fact_id IN (SELECT value FROM json_each(?)) AND predicate IN (SELECT value FROM json_each(?))',
        (json.dumps(sorted(ids)), json.dumps(LINKS))).fetchone()[0] == len(ids) for alias, ids in facts.items())


def supported_kinds(info):
    """The record kinds that the tools of one source can search."""
    tools = info.get('tools', ())
    names = dict(statements='statement', passages='passage', facts='fact', discover='resource', private_records='private',
                 media_record='media', discovery_record='discovery')
    return {kind for tool, kind in names.items() if tool in tools}


def state_causes(state):
    """The causes that the state of one source gives."""
    alias, reason = state['kb'], state.get('reason')
    row = lambda cause, text: dict(kb=alias, cause=cause, reason=text)
    if state.get('outcome') == 'unavailable':
        return [row('catalogue-unavailable', reason or 'the source did not open')]
    found = []
    names = {*state.get('indexes', ()), *filter(None, (state.get('index'),))}
    if state.get('kinds_not_supported'):
        found.append(row('unsupported-argument', 'the source holds no records of the kinds ' + ', '.join(state['kinds_not_supported'])))
    elif names & UNSUPPORTED:
        found.append(row('unsupported-argument', reason or ', '.join(sorted(names & UNSUPPORTED))))
    if state.get('filters_not_applied'):
        found.append(row('unsupported-argument', 'the local edition ignores ' + ', '.join(state['filters_not_applied'])))
    faults = names - UNSUPPORTED - {'ready', 'mixed', 'complete', 'stale-with-changes', 'bounded-private-scan', 'bounded-readonly-fallback'}
    if state.get('index_cause') or state.get('outcome') == 'incomplete' and (faults or not found):
        found.append(row('indexing-incomplete', reason or 'the search index is ' + str(state.get('index_cause') or ', '.join(sorted(faults)))))
    return found


def server_stop(state):
    """The reason of a server that ended the search of its collection, or None. A further search of the same collection meets the same limit."""
    return state.get('reason') if state.get('cause') in ('server', 'outage') else None


def shown_text(term):
    """The text of the request, or its length for a text that does not fit in a command."""
    return term if len(term) <= LONG_TERM else f'the typed text ({len(term)} characters)'


RARE = 2                # a stored word is a possible typing error when its nearest word stands in this many times more records
ERROR_RATE = 10         # a word of another source is a typing error when the similar word stands in this many times more records
DOUBLED, VOWELS = re.compile(r'(.)\1+'), re.compile('[aeiou]')


def correctable(typed):
    """The normalized form of a word that can get a correction, or None."""
    word = _normalize(typed)
    return None if len(word) < 4 or word in QUESTION_WORDS or not word.isalpha() or UNSPACED_SCRIPT.search(word) else word


def _stored(source, layers, word, stopped, complete=False):
    """The count of the indexed records and of the pages with a word, or None after an interruption.

    The count is 1 at least for a word that begins a longer indexed word, because the search gives the records of the longer
    word. complete=True leaves this rule out and counts each page."""
    index, changes = layers
    count = 0
    for number in (0, 1) if changes is not None else (0,):
        with changes.reader(stopped) if number else _same(index) as layer:
            if layer is None:
                return None
            row = layer.execute('SELECT documents FROM search_term WHERE term=?', (word,)).fetchone()
            count += row[0] if row else 0
            if not complete and layer.execute('SELECT 1 FROM search_term WHERE term>? AND term<? LIMIT 1',
                                              (word, word + '\U0010ffff')).fetchone():
                count = count or 1
    if 'discovery_fts' in _tables(source) and (complete or not count):
        count += source.execute('SELECT count(*) FROM (SELECT 1 FROM discovery_fts WHERE discovery_fts MATCH ? LIMIT ?)',
                                (f'"{word}"', -1 if complete else 1)).fetchone()[0]
    return count


def holds_word(source, word, stopped):
    """True when a source holds a word or a longer word that begins with it. None: no ready search index, or an interruption."""
    index, _, changes = search_index._open_layers(source)
    if index is None:
        return None
    try:
        index.set_progress_handler(lambda: int(stopped()), 1000)
        count = _stored(source, (index, changes), _normalize(word), stopped)
        return None if count is None else count > 0
    finally:
        index.close()


def indexed_records(files, words, stopped=lambda: False):
    """Give (alias, the count of the indexed records of each word) for each file of files (alias -> path).

    The function reads the word index of each file and opens no knowledge base. A file without an index of the present
    version gives no answer. The word index holds no private record."""
    for alias, path in files.items():
        if stopped():
            return
        try:
            index = _cache_path(path)
            if not path.is_file() or not index.is_file() or any(index.with_name(index.name + end).exists() for end in ('-wal', '-shm')):
                continue
            with closing(sqlite3.connect(index.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
                if (db.execute("SELECT value FROM search_state WHERE key='version'").fetchone() or (None,))[0] not in VERSIONS:
                    continue
                counts = [(db.execute('SELECT documents FROM search_term WHERE term=?', (_normalize(word),)).fetchone() or (0,))[0]
                          for word in words]
        except (OSError, sqlite3.Error):
            continue
        yield alias, counts


def spelled(files, word, stopped=lambda: False):
    """The first alias of files (alias -> path) whose word index holds a word, or None."""
    return next((alias for alias, (count,) in indexed_records(files, [word], stopped) if count), None)


def slip(typed, word):
    """True when two words differ as a typing error differs from its word: the first and the last letter are equal, and one
    inner letter is added, left out or exchanged with the next one, or the consonants without their doubles are equal."""
    typed, word = _normalize(typed), _normalize(word)
    if typed == word or not typed or not word or (typed[0], typed[-1]) != (word[0], word[-1]):
        return False
    if _edit_distance_one_transposition(typed, word) == 1 and (len(typed) != len(word) or sorted(typed) == sorted(word)):
        return True
    return len({DOUBLED.sub(r'\1', VOWELS.sub('', text)) for text in (typed, word)}) == 1


def typing_error(files, typed, word, stopped=lambda: False):
    """True when a stored word is a typing error of a similar word: slip() holds, and the indexes of files hold the similar
    word in ERROR_RATE times more records. A small count alone proves no error, because a rare word has a small count also."""
    if not slip(typed, word):
        return False
    counts = [counts for _, counts in indexed_records(files, [typed, word], stopped)]
    return not stopped() and sum(row[1] for row in counts) >= ERROR_RATE * max(1, sum(row[0] for row in counts))


def corrected_words(source, term, stopped, stored=False, elsewhere=lambda word, similar: False):
    """The nearest words of the word index for the words of a text that the source does not hold.

    The mode typo has the same rule: one edit for a word of four or five letters, and two edits for a longer word. The most
    frequent word of the smallest distance comes first. stored=True also corrects a stored word when its nearest word stands
    in RARE times more records. A word that this source lacks stays as typed when elsewhere(word, nearest word) finds
    it in another source. Return (corrected text, used word by typed word, other words of the same distance by typed word), or
    None when stopped() ended the search."""
    index, _, changes = search_index._open_layers(source)
    if index is None:
        return term, {}, {}
    used, others = {}, {}
    try:
        index.set_progress_handler(lambda: int(stopped()), 1000)
        for typed in dict.fromkeys(re.findall(r'[^\W_]+', term)):
            word = correctable(typed)
            if stopped():
                return None
            if word is None:
                continue
            count = _stored(source, (index, changes), word, stopped, stored)
            if count is None:
                return None
            if count and not stored:
                continue
            most, letters, near = 1 if len(word) <= 5 else 2, _letters(word), []
            least = RARE * count or 1
            for candidate, documents in index.near_words(word, most, least) if hasattr(index, 'near_words') else index.execute(
                    'SELECT term,documents FROM search_term WHERE length(term) BETWEEN ? AND ? AND documents>=?',
                    (len(word) - most, len(word) + most, least)):
                if candidate != word and candidate.isalpha() and (_letters(candidate) ^ letters).bit_count() <= 2 * most:
                    distance = _edit_distance_one_transposition(word, candidate)
                    if distance <= most:
                        near.append((distance, -documents, candidate))
            near.sort()
            if near and (count or not elsewhere(typed, near[0][2])):
                used[typed] = near[0][2]
                same = [candidate for distance, _, candidate in near[1:] if distance == near[0][0]]
                if same:
                    others[typed] = same
        return re.sub(r'[^\W_]+', lambda found: used.get(found[0], found[0]), term), used, others
    finally:
        index.close()


@contextmanager
def _same(connection):
    yield connection


def _tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type IN ('table','view')")}


def _inner_runs(db, term, tables):
    """The stored forms inside a text of a script without spaces, for example 継手 in 継手の芯出し, the longest first."""
    if not UNSPACED_SCRIPT.search(term) or 'kb_lexical_form' not in tables:
        return []
    register_normalized(db)
    text, runs = _normalize(term), []
    for form, in db.execute('SELECT DISTINCT normalized(written_form) AS form FROM kb_lexical_form '
                            'WHERE length(written_form)>1 AND instr(?,normalized(written_form))>0 ORDER BY length(form) DESC,form', (text,)):
        if UNSPACED_SCRIPT.search(form) and form in text:
            text = text.replace(form, ' ')
            runs.append(form)
    return runs


def _aliases(db, term, tables):
    """[(typed alias, other alias)] of the statements that have the term, or a run of its words, as an alias."""
    if 'term_alias' not in tables:
        return []
    words = _normalize(term).split()
    runs = {run for run in word_runs(db, words, 'term_alias', 'label') if not set(run.split()) <= QUESTION_WORDS}
    register_normalized(db)
    return [tuple(row) for row in db.execute(
        'SELECT DISTINCT a.label,b.label FROM term_alias a JOIN term_alias b USING(statement_id) '
        'WHERE normalized(a.label) IN (SELECT value FROM json_each(?)) AND normalized(b.label)<>normalized(a.label) '
        'ORDER BY 1,2', (json.dumps(sorted(runs)),))]


class _Concepts:
    """The stored entities of a term in one source: the typed run of each one, and the other written forms."""

    def __init__(self, db, term):
        tables = _tables(db)
        self.runs = {}          # entity ID -> the typed text
        self.forms = []         # (form, typed text, entity ID)
        if 'kb_entity' in tables and db.execute('SELECT 1 FROM kb_entity WHERE entity_id=?', (term.strip(),)).fetchone():
            self.runs[term.strip()] = term.strip()
            self.forms += [(row['form'], term.strip(), group['entity_id'])
                           for group in expand_query(db, '', tables, entities=[term.strip()]) for row in group['forms']]
        for run in dict.fromkeys([*form_runs(db, term, tables), *_inner_runs(db, term, tables)]):
            for entity in form_entities(db, run, tables):
                self.runs.setdefault(entity, run)
            self.forms += [(row['form'], run, group['entity_id']) for group in expand_query(db, run, tables) for row in group['forms']]
        self.forms += [(other, typed, None) for typed, other in _aliases(db, term, tables)]
        # Each match of an uppercase form needs a read of its record, so these forms come last.
        self.forms.sort(key=lambda row: _uppercase_form(row[0]))
        self.tables = tables


def _links(db, concepts):
    """[(link, linked entity, its forms)] of the entities that one stored fact connects with an entity of the term."""
    if 'kb_fact' not in concepts.tables or not concepts.runs:
        return []
    known, asked = {row[1] for row in db.execute('PRAGMA table_info(kb_fact)')}, json.dumps(sorted(concepts.runs))
    dates = [name if name in known else f'NULL AS {name}' for name in ('valid_from', 'valid_until')]
    supports = {row[1] for row in db.execute('PRAGMA table_info(src_fact_passage)')} if 'src_fact_passage' in concepts.tables else set()
    active = ("(SELECT min(s.status) FROM src_fact_passage s WHERE s.fact_id=f.fact_id)" if 'status' in supports else 'NULL')
    rows = {}
    for side in ('subject', 'object'):
        for row in db.execute(
                f"SELECT fact_id,subject,predicate,object,passage_id,{','.join(dates)},{active} FROM kb_fact f "
                f"WHERE f.{side} IN (SELECT value FROM json_each(?)) AND f.object_kind='entity' "
                'AND f.predicate IN (SELECT value FROM json_each(?))', (asked, json.dumps(LINKS))):
            link = dict(zip(('fact_id', 'subject', 'predicate', 'object', 'passage_id', 'valid_from', 'valid_until', 'status'), row))
            other = link['object' if side == 'subject' else 'subject']
            if other in concepts.runs or other in EVERY_CLASS:
                continue
            if link['status'] != 'withdrawn':       # min gives active when one passage still states the fact
                del link['status']
            rows.setdefault(link['fact_id'], ({name: value for name, value in link.items() if value is not None or name == 'passage_id'}, other))
    ordered = sorted(rows.values(), key=lambda row: (LINKS.index(row[0]['predicate']), row[0]['fact_id']))
    groups = {row['entity_id']: [form['form'] for form in row['forms']] for row in expand_query(
        db, '', concepts.tables, entities=sorted({other for _, other in ordered}))}
    return [(link, other, groups.get(other, [])) for link, other in ordered]


def _passages(db, concepts):
    """[(passage ID, basis)] of the stored occurrences of the forms of the entities, and of the passages of their meanings."""
    tables, found = concepts.tables, {}
    if not concepts.runs or not {'kb_meaning', 'src_source_passage'} <= tables:
        return []
    asked = json.dumps(sorted(concepts.runs))
    meanings = {row[0]: row[1:] for row in db.execute(
        'SELECT meaning_id,entity_id,passage_id FROM kb_meaning WHERE entity_id IN (SELECT value FROM json_each(?)) ORDER BY meaning_id', (asked,))}
    for entity, passage in meanings.values():
        if passage:
            found.setdefault(passage, f'the passage of the stored definition of {entity}')
    if {'src_entity_occurrence', 'kb_meaning_form', 'kb_lexical_form'} <= tables:
        ids = json.dumps(sorted(meanings))
        for passage, form in db.execute(
                'SELECT o.passage_id,f.written_form FROM src_entity_occurrence o JOIN kb_lexical_form f USING(form_id) '
                'WHERE o.meaning_id IN (SELECT value FROM json_each(?1)) OR o.meaning_id IS NULL AND o.form_id IN ('
                'SELECT form_id FROM kb_meaning_form WHERE meaning_id IN (SELECT value FROM json_each(?1))) ORDER BY o.passage_id,f.written_form', (ids,)):
            found.setdefault(passage, f'a stored occurrence of the written form "{form}" in the passage')
    return list(found.items())


def _pages_without_text(db):
    """{(source ID, edition ID): count} of the pages that the source holds without their text."""
    return {(row[0], row[1]): row[2] for row in db.execute(
        "SELECT source_id,edition_id,count(*) FROM discovery_record WHERE text_status IN (SELECT value FROM json_each(?)) "
        "AND page_number IS NOT NULL AND discovery_status<>'failed' AND content='' GROUP BY 1,2", (json.dumps(WITHOUT_TEXT),))}


def _documents(db, alias, args, tables):
    """(documents without their original, documents with an original and without a text) of the source."""
    if 'discovery_source' not in tables:
        return [], []
    pages = file_value(db, 'pages without text', _pages_without_text) if 'discovery_record' in tables else {}
    absent, failed = [], []
    for row in db.execute('SELECT source_id,edition_id,title,discovery_status,text_status,ocr_status,source_sha256 IS NULL,source_kind '
                          'FROM discovery_source ORDER BY source_id,edition_id'):
        document = dict(zip(('source_id', 'edition_id', 'title', 'discovery_status', 'text_status', 'ocr_status'), row))
        if any(args.get(name) and args[name] != value for name, value in (
                ('source_id', row[0]), ('edition_id', row[1]), ('source_kind', row[7]))) or document['discovery_status'] == 'excluded':
            continue
        document['expand'] = dict(tool='discovery_record', arguments=dict(kb=alias, source_id=row[0], edition_id=row[1]))
        if row[6] and document['discovery_status'] == 'failed':
            absent.append(document)
            continue
        # A ready document without text recognition and with metadata only, for example a data table, holds no text to extract.
        no_text = document['text_status'] in WITHOUT_TEXT and (
            document['text_status'] != 'metadata_only' or document['ocr_status'] in ('pending', 'failed')
            or document['discovery_status'] != 'ready')
        if no_text or document['ocr_status'] == 'failed' or document['discovery_status'] == 'failed' or row[:2] in pages:
            if row[:2] in pages:
                document['pages_without_text'] = pages[row[:2]]
            failed.append(document)
    return absent, failed


class _Search:
    """The steps for the sources of one request."""

    def __init__(self, databases, catalog, args, run, read, deadline, stopped, known):
        self.databases, self.catalog, self.args, self.run, self.read = databases, catalog, args, run, read
        self.deadline, self.cancelled = deadline, stopped
        self.known = set(known)
        self.steps, self.records = [], []
        self.ended = {}         # {alias: the reason of the server that ended a search of this source}

    def stopped(self):
        return self.cancelled() or time.monotonic() >= self.deadline

    def fault(self, error=None):
        if self.cancelled():
            return 'the caller cancelled the search'
        if error is None or isinstance(error, sqlite3.OperationalError) and str(error) == 'interrupted':
            return 'the time limit ended this step; search_kbs with one source and time_limit 0 has no time limit'
        return str(error)

    @contextmanager
    def limited(self, db):
        if self.stopped():
            raise sqlite3.OperationalError('interrupted')
        db.set_progress_handler(lambda: int(self.stopped()), 1000)
        try:
            yield
        finally:
            db.set_progress_handler(None, 0)

    def find(self, alias, text, mode, filters):
        """The identities that the present search gives for one text. An incomplete search gives its reason too.

        After a search that the server ended, the steps start no further search of this source."""
        if alias in self.ended:
            raise ValueError(self.ended[alias])
        found = self.run(dict(filters, term=text, sources=[alias], mode=mode, _seconds=max(0, self.deadline - time.monotonic())))
        state = found['sources'][0]
        if server_stop(state):
            self.ended[alias] = server_stop(state)
            if not found['identities']:
                raise ValueError(self.ended[alias])
        reasons = [row['reason'] for row in state_causes(state) if row['cause'] in ('indexing-incomplete', 'catalogue-unavailable')
                   and state['outcome'] in ('incomplete', 'unavailable')]
        return found['identities'], self.fault() if reasons and self.stopped() else '; '.join(reasons)

    def holds(self, key, form, entities):
        """An uppercase form such as FEM or IT needs its case in the record: the index ignores case."""
        alias, kind, ident, _ = key
        if kind == 'discovery':
            row = self.databases[alias].execute('SELECT title,content FROM discovery_record WHERE discovery_id=?', (ident,)).fetchone()
            text = ' '.join(map(str, row or ()))
        else:
            record = self.read(key)
            if kind == 'fact' and entities & {record['subject'], record['object']}:
                return True
            text = json.dumps(record, ensure_ascii=False, default=str)
        return re.search(rf'(?<![^\W_]){re.escape(form)}(?![^\W_])', text) is not None

    @contextmanager
    def part(self):
        """Half of the time that is left, so that no step takes the time of the later steps."""
        end = self.deadline
        self.deadline = min(end, time.monotonic() + max(0, end - time.monotonic()) / 2)
        try:
            yield
        finally:
            self.deadline = end

    def step(self, alias, name, terms, rows, reasons=(), forms=()):
        """Add the records of one step. rows is an iterable of (identity, basis, limit, further fields).

        rows can add to the lists terms and reasons while the step reads it. forms holds the forms that the step has to search,
        so that a step that stopped gives their count."""
        own, earlier, faults = set(), set(), []
        try:
            for key, basis, limit, more in rows:
                if key in own:
                    continue
                if key in self.known:
                    earlier.add(key)
                    continue
                self.known.add(key)
                own.add(key)
                self.records.append((STEPS.index(name), dict(kb=key[0], kind=key[1], id=key[2], step=name, basis=basis, limit=limit, **more), key))
        except ERRORS as error:
            faults = [self.fault(error)]
        reason = '; '.join(dict.fromkeys([*filter(None, reasons), *faults]))
        terms, texts = list(dict.fromkeys(terms)), len({_words(row[0]) for row in forms}) + (name == 'other filters')
        self.steps.append(dict(kb=alias, step=name, terms=terms, **(dict(terms_total=texts) if forms and len(terms) < texts else {}), total=len(own),
                               **(dict(already_found=len(earlier)) if earlier else {}), **(dict(reason=reason) if reason else {})))

    def by_forms(self, alias, forms, filters, note, terms, reasons):
        """The rows of a search for each form. forms holds (form, entity IDs, basis, limit, further fields).

        note tells in the basis which filters the search leaves out. The rows add to terms and reasons."""
        searched = set()
        for form, entities, basis, limit, more in forms:
            if self.stopped():
                raise sqlite3.OperationalError('interrupted')
            if _words(form) in searched:
                continue
            searched.add(_words(form))
            terms.append(form)
            # A text without spaces has no word that is equal to the form.
            keys, reason = self.find(alias, form, 'substring' if UNSPACED_SCRIPT.search(form) and len(form) > 1 else 'phrase', filters)
            reasons.extend([reason] if reason else [])
            for key in keys:
                if not _uppercase_form(form) or self.holds(key, form, entities):
                    yield key, basis + note, limit, more

    def typed(self, alias, basis, reasons):
        """The rows of a search for the typed text without a filter."""
        try:
            keys, reason = self.find(alias, self.args['term'], 'auto', {})
        except ERRORS as error:
            keys, reason = [], self.fault(error)
        reasons.extend([reason] if reason else [])
        for key in keys:
            yield key, basis, NO_MATCH, {}

    def source(self, alias, dropped, filters, tool):
        """Run the steps for one source, and return the causes that its document states give.

        dropped names the filters that the step `other filters` leaves out. This step and `linked concepts` search each form
        without the filters too: a record can stand behind another form and a filter."""
        db, info, term = self.databases[alias], self.catalog.get(alias, {}), self.args['term']
        kinds, supported = filters.get('kinds'), supported_kinds(info)
        kept, note = dict(filters), ''
        if kinds:
            kept['kinds'] = [kind for kind in kinds if kind in supported]
            if not kept['kinds']:       # the source holds no such record, so each kind counts
                del kept['kinds']
                note = ', found without kinds of the request'
        without = ', found in every record kind' if tool else ', found without ' + ', '.join(name for name in dropped if name != 'mode') + ' of the request'
        concepts, fault, own = None, None, []
        try:
            with self.part(), self.limited(db):
                concepts = _Concepts(db, term)
        except ERRORS as error:
            fault = self.fault(error)
        if concepts is None:
            self.step(alias, STEPS[0], [], (), [fault])
        else:
            own = [(form, {entity}, f'"{form}" is ' + (f'another written form of "{typed}" ({entity})' if entity else f'another alias of "{typed}"'),
                    NO_MATCH, {}) for form, typed, entity in concepts.forms]
            terms, reasons = [], []
            with self.part():
                self.step(alias, STEPS[0], terms, self.by_forms(alias, own, kept, note, terms, reasons), reasons, own)
        if dropped:
            basis = (f'the words of the typed text in every record kind; {tool} compares the whole text' if tool else
                     'the typed text without ' + ', '.join(dropped) + ' of the request')
            terms, reasons = [shown_text(term)], []
            with self.part():
                self.step(alias, STEPS[1], terms, chain(
                    self.typed(alias, basis, reasons), self.by_forms(alias, own if kept else [], {}, without, terms, reasons)), reasons, own if kept else [])
        rows, reasons = [], [fault]
        if concepts is not None and 'passage' in supported:
            try:
                with self.part(), self.limited(db):
                    rows = _passages(db, concepts)
            except ERRORS as error:
                reasons = [self.fault(error)]
        self.step(alias, STEPS[2], concepts.runs.values() if concepts else [], (
            ((alias, 'passage', passage, None), basis, NO_MATCH, {}) for passage, basis in rows), reasons)
        with self.part():
            causes = self.documents(alias)
        links, reasons = [], [fault]
        if concepts is not None:
            try:
                with self.part(), self.limited(db):
                    links = _links(db, concepts)
            except ERRORS as error:
                reasons = [self.fault(error)]
        forms = [(form, {other}, f"\"{form}\" is a written form of {other}, and the stored fact {link['subject']} {link['predicate']} "
                                 f"{link['object']} connects it with the concept of the request", LINKED, dict(link=link))
                 for link, other, written in links for form in written]
        terms = []
        self.step(alias, STEPS[3], terms, chain(self.by_forms(alias, forms, kept, note, terms, reasons),
                                                self.by_forms(alias, forms if kept else [], {}, without, terms, reasons)), reasons, forms)
        return causes

    def documents(self, alias):
        """The causes that the passages and the document states of one source give."""
        causes, db = [], self.databases[alias]
        try:
            with self.limited(db):
                tables = _tables(db)
                if 'src_source_passage' in tables:
                    empty, total = db.execute("SELECT sum(trim(coalesce(summary,''))=''),count(*) FROM src_source_passage").fetchone()
                    if empty:
                        causes.append(dict(kb=alias, cause='indexing-incomplete', count=empty,
                                           reason=f'{empty} of {total} passages hold no text, so the search reads their locator only'))
                for cause, reason, documents in zip(('original-absent', 'extraction-failed'), (
                        'the source names documents without an original file, so the search reads no text of them',
                        'the source holds the original of documents, and the text of the document or of some pages is absent'),
                        _documents(db, alias, self.args, tables)):
                    if documents:
                        causes.append(dict(kb=alias, cause=cause, reason=reason, total=len(documents), documents=documents))
        except ERRORS as error:
            causes.append(dict(kb=alias, cause='indexing-incomplete', reason='the read of the document states: ' + self.fault(error)))
        return causes


def _expand(databases, row, key):
    """The row with the call that opens its record."""
    from catalog_search import reference_row
    record = {}
    if row['kind'] == 'discovery':
        found = databases[row['kb']].execute('SELECT source_id,edition_id,page_number FROM discovery_record WHERE discovery_id=?', (row['id'],)).fetchone()
        record = dict(zip(('source_id', 'edition_id', 'page_number'), found)) if found else {}
    return dict(row, expand=reference_row(dict(kb=row['kb'], kind=row['kind'], id=row['id'], revision=key[3], record=record))['expand'])


def recover(databases, catalog, args, states, known, run, read, *, seconds, cancelled=lambda: False, tool=None):
    """The key recovery of a reply without a match.

    args holds term and the arguments of the request, states the state of each source, and known the identities of the link
    facts that the request found. run(args) gives the identities of a search, and read(key) one record. tool names a list
    tool: it compares a literal text, so the step `other filters` searches the words of the text in every record kind.
    """
    limit, offset = page_of(args)
    dropped = [name for name in FILTERS if args.get(name)]
    if args.get('mode') and args['mode'] != 'auto':
        dropped.append('mode')
    filters = {name: args[name] for name in FILTERS if args.get(name)}
    if filters.get('kind') and not filters.get('kinds'):
        filters['kinds'] = [filters['kind']]
    filters.pop('kind', None)
    search = _Search(databases, catalog, args, run, read, time.monotonic() + seconds, cancelled, known)
    if tool:
        dropped, filters = [tool], {name: value for name, value in filters.items() if name == 'kinds'}
    causes, end = [], search.deadline
    for place, state in enumerate(states):
        alias = state['kb']
        search.deadline = min(end, time.monotonic() + max(0, end - time.monotonic()) / (len(states) - place))
        own = state_causes(state)
        causes += own
        if alias not in databases:
            if not own and alias in PROVIDERS:
                causes.append(dict(kb=alias, cause='insufficient-evidence', reason='the local edition holds no record with the text'))
            elif not own and catalog.get(alias, {}).get('_server') is not None:
                causes.append(dict(kb=alias, cause='insufficient-evidence', reason=(
                    'the PostgreSQL copy holds no record with the words; the further steps of recovery read local files only')))
            continue
        if server_stop(state):
            causes.append(dict(kb=alias, cause='indexing-incomplete', reason=(
                'the server ended the search of this source, so recovery starts no further search of it. Name fewer kinds in the request, or set a larger statement_seconds in the profile')))
            continue
        first, count = len(search.steps), len(search.records)
        absent_kinds = sorted(set(filters.get('kinds', ())) - supported_kinds(catalog.get(alias, {})))
        if absent_kinds and not any(row['cause'] == 'unsupported-argument' for row in own):
            causes.append(dict(kb=alias, cause='unsupported-argument', reason='the source holds no records of the kinds ' + ', '.join(absent_kinds)))
        stated = search.source(alias, dropped, filters, tool)
        steps = search.steps[first:]
        if len(search.records) > count or any(step.get('already_found') for step in steps):
            found = '; '.join(f"{step['step']}: {step['total']}" for step in steps if step['total'])
            if found:
                causes.append(dict(kb=alias, cause='ranking-miss', reason='the source holds records that the typed request did not find (' + found + ')'))
        late = list(dict.fromkeys(step['reason'] for step in steps if step.get('reason')))
        if late:
            causes.append(dict(kb=alias, cause='indexing-incomplete', reason='; '.join(late)))
        causes += stated
        if not any(row['kb'] == alias for row in causes):
            causes.append(dict(kb=alias, cause='insufficient-evidence', reason='each step read this source completely and found no record'))
    rows = sorted(search.records, key=lambda row: row[0])       # the sort keeps the order of each step
    shown = []
    for _, row, key in rows[offset:None if limit is None else offset + limit]:
        try:
            shown.append(_expand(databases, row, key))
        except ERRORS:
            shown.append(row)       # the record keeps its identity
    term = args['term'].strip()
    result = dict(causes=causes, steps=search.steps, records=shown,
                  earlier_work='eng_sk recall ' + (
                      '- --source tasks --source documents' if shown_text(term) != term or '\0' in term else
                      f'--source tasks --source documents -- {shlex.quote(term)}' if term.startswith('-') else
                      f'{shlex.quote(term)} --source tasks --source documents'),
                  page=dict(total=len(rows), offset=offset, limit=limit or 0), links_only=bool(known))
    return recovery_page(result, None)


def recovery_page(recovery, count):
    """The recovery with its counts, its text and at most count records, documents of each cause and texts of each step.

    None gives all of the page. A list without a place has no next offset: the same request would repeat this reply."""
    state = recovery['page']
    offset, limit, total = state['offset'], state['limit'], state['total']
    links_only = recovery.pop('links_only', None)
    causes, left_out = [], False
    for row in recovery['causes']:
        if 'documents' in row:
            # The rows of an earlier call of this function are one page already.
            rows = row['documents'] if 'documents_offset' in row else row['documents'][offset:offset + limit if limit else None]
            rows = rows[:count]
            following = offset + len(rows)
            row = {**{name: value for name, value in row.items() if name != 'next_offset'}, 'documents': rows, 'documents_offset': offset,
                   **(dict(next_offset=following) if rows and following < row['total'] else {})}
            left_out |= not rows and following < row['total']
        causes.append(row)
    steps = []
    for row in recovery['steps']:
        if len(row['terms'][:count]) < len(row['terms']):
            row, left_out = dict(row, terms=row['terms'][:count], terms_total=row.get('terms_total', len(row['terms']))), True
        steps.append(row)
    records = recovery['records'][:count]
    more = offset + len(records) < total
    text = recovery.get('text')
    if links_only is not None:
        text = (('Each match of the request is a link between two concepts. ' if links_only else 'The request found no record. ')
                + (f'Other steps found {total} records, and none of them is a match of the request. ' if total else 'No other step found a record. ')
                + 'causes names what each source lacks. A search without a match gives information on the stored records only: it states nothing '
                  'about the content of a publication.')
    incomplete = any(row['cause'] not in ('ranking-miss', 'insufficient-evidence') for row in causes)
    return dict(recovery, text=text, causes=causes, steps=steps, records=records, information='INCOMPLETE' if incomplete else 'COMPLETE',
                **(dict(shortened=SHORTENED) if left_out or more and not records else {}),
                page=dict(total=total, offset=offset, limit=limit, has_more=more, next_offset=offset + len(records) if more and records else None))


ACTIONS = {'original-absent': 'Add the original file of a document and load it again.',
           'extraction-failed': 'Run the text extraction or the text recognition for a document and load it again.'}


def counted_causes(recovery, call):
    """The recovery with the count of the documents of each cause in place of the documents. call is the request of the caller.

    next_call of a cause gives its documents, and recovery_offset leads to the rest."""
    causes = []
    for row in recovery['causes']:
        if 'documents' in row:
            row = {name: value for name, value in row.items() if name not in ('documents', 'documents_offset', 'next_offset')}
            row.update(count=row['total'], action=ACTIONS.get(row['cause'], ''), next_call=dict(call, arguments=dict(call['arguments'], recovery_limit=RECOVERY)))
        causes.append(row)
    return dict(recovery, causes=causes)


def short_forms(recovery):
    """The recovery for a reply without a place for its texts, the longest form first: the counts of the causes and of the records."""
    page = recovery_page(recovery, 0)
    counts = dict(shortened=SHORTENED, information=page['information'], page=page['page'])
    causes = [{name: row[name] for name in ('kb', 'cause', 'count', 'total') if name in row} for row in page['causes']]
    return [dict(counts, text='An empty search states nothing about the content of a publication.', causes=causes), counts,
            dict(shortened='reply_bytes 0 gives recovery')]


def largest(recovery):
    """The count of the longest list of a recovery page."""
    return max([len(recovery['records']), *(len(row['terms']) for row in recovery['steps']), *(len(row.get('documents', ())) for row in recovery['causes'])])


def with_live_states(recovery, states):
    """The recovery after a call to live providers. states holds the states of these providers."""
    if 'causes' not in recovery:        # the size limit left the counts only
        return recovery
    names = {state['kb'] for state in states}
    causes = [row for row in recovery['causes'] if row['kb'] not in names]
    for state in states:
        causes += state_causes(state) or [dict(kb=state['kb'], cause='insufficient-evidence', reason='the provider gave no record')]
    recovery = dict(recovery, causes=causes)
    return recovery_page(recovery, None) if 'steps' in recovery else recovery

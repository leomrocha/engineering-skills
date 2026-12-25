"""The short text of each reference of a compact search reply. kb/catalog_search.py calls add_excerpts() for the shown references."""
import re
import sqlite3

from catalog_ranking import UNSPACED_SCRIPT
from discovery import EXCERPT_PART, QUESTION_WORDS, _around, _folded, _word_pattern, _words
from settings import count_limit

EXCERPT = 240                   # characters of one text
EXCERPT_BYTES = 40_960          # bytes that the texts can add to a reply without reply_bytes
COUNT_BYTES = 200               # bytes of the smallest form of the key excerpts in the two representations of a reply
CUT = '\u2026'


def excerpt_size(args):
    """The count of characters of each text, or None for the complete text."""
    try:
        return count_limit(args.get('excerpt_size'), EXCERPT)
    except ValueError:
        raise ValueError('excerpt_size must be 0 for the complete text or a positive integer') from None


def _patterns(term):
    """The patterns of a request in the order of the choice: the typed text, each word, then each beginning of a word."""
    term = term.replace('"', ' ').replace('*', ' ').replace('?', ' ')
    words = [word for word in dict.fromkeys(_words(term).split()) if word not in QUESTION_WORDS]
    words.sort(key=lambda word: -len(word))
    inside = bool(UNSPACED_SCRIPT.search(term))
    return [pattern for pattern in (
        _word_pattern(term, substring=inside), *(_word_pattern(word, substring=inside) for word in words),
        *(_word_pattern(word, prefix=True) for word in words)) if pattern]


def cut(text, patterns, size):
    """A part of a text on at most size characters between the signs of a cut, around the first pattern that the text holds."""
    if size is None or len(text) <= size:
        return text
    before = False
    if len(text) > EXCERPT_PART:
        text, before = _around(text, patterns)
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) <= size and not before:
        return text
    folded, positions = _folded(text)
    found = next((match for pattern in patterns if (match := pattern.search(folded)) and match.end()), None)
    first = positions[found.start()] if found else 0
    last = min(first + size, positions[found.end() - 1] + 1) if found else 0
    start = max(0, min(max(first - size // 3, last - size), len(text) - size))
    if start:
        space = text.find(' ', start, first)
        start = space + 1 if space >= 0 else start
    end = min(len(text), start + size)
    if end < len(text) and text[end] != ' ':
        space = text.rfind(' ', max(last, start + 1), end)
        end = space if space > 0 else end
    return (CUT + ' ' if start or before else '') + text[start:end].strip() + (' ' + CUT if end < len(text) else '')


class _Pages:
    """The page records of the passages. Most passages of a document store no text beside their page record."""

    def __init__(self, databases):
        self.databases, self.sources = databases, {}

    def text(self, alias, kind, ident):
        """The complete text of one page record."""
        row = self.databases[alias].execute('SELECT content FROM discovery_record WHERE discovery_id=?', (ident,)).fetchone()
        return row[0] if row else ''

    def of_passage(self, alias, edition, locator):
        """(ID, text) of the only page record of a passage, or None without one single record."""
        db, key = self.databases[alias], (alias, edition)
        if key not in self.sources:
            held = db.execute("SELECT 1 FROM sqlite_schema WHERE name='discovery_source'").fetchone()
            # The index of the page records begins with source_id.
            self.sources[key] = [row[0] for row in db.execute(
                'SELECT source_id FROM discovery_source WHERE edition_id=?', (edition,))] if held else []
        found = [row for source in self.sources[key] for row in db.execute(
            "SELECT discovery_id,content FROM discovery_record WHERE source_id=? AND edition_id=? AND locator=? "
            "AND discovery_status<>'excluded' LIMIT 2", (source, edition, locator))]
        return tuple(found[0]) if len(found) == 1 and found[0][1] else None


def _text(hit, pages):
    """(text, ID of the page record that gives it or None) of one match. A resource and a rule hold their text in metadata."""
    kind, record, local = hit['kind'], hit.get('record') or {}, hit['kb'] in pages.databases
    if kind == 'statement':
        return record.get('statement_text'), None
    if kind == 'fact':
        return ' '.join(str(record[name]) for name in ('subject', 'predicate', 'object') if record.get(name) is not None), None
    if kind == 'private':
        return record.get('content'), None
    if kind == 'media':
        return '\n'.join(row['text'] for row in record.get('segments', ()) if row.get('text')) or record.get('title'), None
    if kind == 'discovery':
        return (pages.text(hit['kb'], kind, hit['id']) if local else record.get('content')) or record.get('excerpt'), None
    if kind == 'passage':
        if record.get('summary') or not local:
            return record.get('summary'), None
        citation = record.get('citation') or {}
        edition, locator = (record.get(name) or citation.get(name) for name in ('edition_id', 'locator'))
        page = pages.of_passage(hit['kb'], edition, locator) if edition and locator else None
        return (page[1], page[0]) if page else (None, None)
    return None, None


def reference_texts(databases, hits, args):
    """The keys of the text of each match: excerpt, excerpt_total of a cut text, and excerpt_from of a page record."""
    size, pages, patterns, result = excerpt_size(args), _Pages(databases), {}, []
    for hit in hits:
        term = (hit.get('match_explanation') or {}).get('corrected') or args.get('term') or ''
        if term not in patterns:
            patterns[term] = _patterns(term)
        try:
            text, page = _text(hit, pages)
        except sqlite3.Error:
            text, page = None, None         # the reference keeps its exact read
        if not text or not text.strip():
            result.append({})
            continue
        short = cut(text, patterns[term], size)
        result.append({'excerpt': short, **({'excerpt_total': len(text)} if short != text else {}),
                       **({'excerpt_from': page} if page else {})})
    return result


def add_excerpts(reply, databases, hits, args, wire_limit, compact=None):
    """Add the texts to the first references of a compact reply, as many as its size allows.

    The reply already has its references, so a text takes no place of a reference. Without reply_bytes the texts can use
    EXCERPT_BYTES above the limit of the references. excerpts names the references whose text the size leaves out. compact(limit)
    gives the reply of another size: a reply without a place for this key leaves its last related rule or its last reference to
    the next page."""
    from resource_mcp import result_bytes
    rows = reply['matches']
    if not rows:
        return reply
    texts = reference_texts(databases, hits[:len(rows)], args)
    total = sum(map(bool, texts))
    if wire_limit is not None and args.get('reply_bytes') is None:
        wire_limit += EXCERPT_BYTES
    snapshot = reply['page'].get('snapshot')
    call = dict(tool='search_kbs', arguments={**{name: value for name, value in args.items() if not name.startswith('_')},
                                              **({'snapshot': snapshot} if snapshot else {}), 'reply_bytes': 0})

    def part(count, following=True):
        shown = sum(map(bool, texts[:count]))
        rest = {} if shown == total else dict(excerpts=dict(shown=shown, total=total, **(dict(next_call=call) if following else {})))
        return dict(reply, matches=[{**row, **text} for row, text in zip(rows, texts[:count])] + rows[count:], **rest)

    fits = lambda value: wire_limit is None or result_bytes(value) <= wire_limit
    if fits(part(len(rows))):
        return part(len(rows))
    least, most = 0, len(rows)
    while most - least > 1:
        middle = (least + most) // 2
        least, most = (middle, most) if fits(part(middle)) else (least, middle)
    for value in (part(least), part(0, False)):
        if fits(value):
            return value
    given = reply
    if compact and wire_limit > COUNT_BYTES:
        reply = compact(wire_limit - COUNT_BYTES)
        rows, texts = reply['matches'], texts[:len(reply['matches'])]
        total = sum(map(bool, texts))
        if rows and fits(part(0, False)):
            return part(0, False)
    return given

"""Cut a source representation into passage spans and find lexical forms in the spans.

The cut output holds offsets, headings and SHA-256 digests. The list-items command also returns list text.

Commands (JSON output):
  list-items FILE [--query TEXT]
      Search printed list markers and item text in Docling JSON. The docling-list-v1 projection links
      each item to its source anchor and physical pages. start, end and passage_offset refer to the
      original normalized text. The projection preserves every original span key, offset and digest.
  terms FILE [--format F] [--min-count N] [--max-words N] [--names] [--db DB] [--document DOC] [--map MAP]
      List candidate terms of FILE for named entity recognition. Method 'parser': HTML <dfn>, <dt> and <abbr title>
      elements, and RDF/XML labels (rdfs:label, skos:prefLabel, skos:altLabel). Method 'statistical': word
      sequences of 1 to --max-words words (default 4, range 1 to 32, one word only with a hyphen) that occur at least N times (default 3), with no
      stop word at either end. Method 'japanese-ngram': overlapping 2-to-6-character Japanese-script candidates
      in spans tagged ja that occur at least N times. Candidates keep the language of their Docling span. This
      method does not segment Japanese text into lexical words. With --db, terms that are lexical forms of DB are left out.
      With --db, a form decision of DB removes a term with the same normalized string and the same language, when
      the decision names no document or names DOC. Without --document, only a decision that names no document
      removes a term.
      Fields: term, language, method, count, spans (number of spans that hold the term), ordinal, locator,
      anchor and key of the span of the definition markup (parser) or of the span with the most occurrences
      (statistical; first such span on a tie),
      noise (null, 'url' or 'identifier_part'; a word before ': <' is a prefix declaration and counts as an
      identifier part), alone (statistical terms: occurrences that are not inside a longer candidate; 0 for a pure
      fragment), listing (true when the span of the term is front matter, a table of contents, an index or a
      reference list; the placement chooses such a span only when no other span holds the term).
      A bracket at either end of a term is removed only when it has no partner inside the term.
      --names adds capitalized name candidates, including single occurrences. Review name_candidate in context.
      Standard error reports recognition limits. Order: noise last, parser first, then by spans and count.
      With --document, the output is {"candidates": [...]} for `ontology.py load`, with document_id and, with
      --map, the passage_id of the span.
  quote-check FILE --db DB --map MAP [--format F] [--heading REGEX] [--as-of DATE] [--document ID]
      Source-text check. For each current meaning with a definition that cites a mapped passage, test that the
      definition occurs in the text of a span of the passage. Both texts are compared after the normalization of the
      span digest (white space runs collapse to one space) and case folding. A meaning with an empty definition
      enters no count. Key findings lists each meaning whose definition is not found.
      Fields: meaning_id, passage_id, key (first span of the passage), spans (number of spans compared).
  support FILE --db DB --map MAP [--format F] [--heading REGEX] [--min-words N] [--min-share S] [--as-of DATE]
          [--document ID]
      Citation check. For each current meaning that cites a mapped passage, report the span when it holds fewer than N
      length units after its heading line (default 25; Latin word tokens and Japanese-script characters), when it is a listing (front matter, table of contents, index,
      references), when it holds none of the forms of the meaning, or when it holds less than the share S
      (default 0.3) of the content words of the definition. Key findings lists these records.
      Fields: meaning_id, passage_id, key, words, form_found, listing, content_share.
  Counts of quote-check and support: definitions (current meanings that cite a passage of the document), checked
      and skipped, and skipped_by_cause. The check reads a definition when a span of FILE maps to its passage. The check
      skips each other definition: cause no_digest when its passage has a null span_sha256, else cause no_map_entry.
      Key skipped_definitions lists each skipped definition with its cause. Status: PARTIAL when skipped is above 0,
      else ALL_CHECKED. The document is --document ID, else each document of the passages that MAP names.
  cut FILE [--format F] [--heading REGEX]
      List the spans of FILE. A span starts at a heading and ends before the next heading.
      Fields: ordinal, level, locator (heading text), anchor (HTML id or null), key, start, end, span_sha256 and
      language when Docling metadata supplies source__language.
      key is the anchor, else the locator; the n-th span (n > 1) with the same locator and no anchor has the key
      'LOCATOR #n', as in `ontology.py compare-editions`.
  map FILE --prefix PREFIX [--format F] [--heading REGEX]
      A map skeleton: one entry per span, from the span key to PREFIX plus a passage name made of the key.
      Edit the passage names, then create the passages.
  inspect FILE [--format F] [--heading REGEX]
      Quality of a text extraction: text_sha256 (SHA-256 of the file bytes, for the extraction record), span
      count, duplicate locators, numbered headings out of order, share of
      lines of 1 or 2 characters, share of characters outside letters, digits, space and common punctuation,
      count of lines that end with a hyphen.
  find FILE --db DB --map MAP [--format F] [--heading REGEX] [--min-length N] [--domain D] [--first]
            [--candidates REGEX] [--terms TERMS] [--language L] [--stop-forms FILE] [--auto-resolve] [--resolve FILE] [--as-of DATE]
      Pattern named entity recognition. Find each lexical form of DB in each span of FILE.
      MAP is a JSON object from span key, anchor or locator to passage ID. Spans without a passage are skipped.
      Only current meanings count.
      --stop-forms reads a JSON list of written forms that are not matched as known forms in this source (common
      words). --resolve reads a JSON object from written form to meaning ID; it resolves that form in this source.
      The output is a JSON object {"occurrences": [...]} for `ontology.py load`. Offsets are relative to the span.
      Review each matched_text in context. candidate_meaning_ids lists lexical matches. Add meaning_id only to
      individual occurrences that the context supports. --auto-resolve or --resolve FILE uses the legacy rules.
      A form with exactly one meaning then gets that meaning ID. A form with several meanings gets the only meaning
      in domain D, else in the nearest ancestor of D that holds exactly one of them. When no meaning is in D or
      its ancestors, the meaning whose domain is nearest to D in the domain tree (fewest edges) resolves.
      Otherwise (two meanings in one domain, or a tie in distance) the occurrence stays without meaning.
      --first keeps the first occurrence of each form per span. --candidates adds a pattern for candidate terms,
      such as prefixed names; a candidate that is no lexical form of DB becomes an occurrence without meaning
      (language zxx, method pattern). --terms reads the output of `terms`; each term that is no lexical form of DB
      becomes an occurrence without meaning, with the method and language of the term (a term without a language
      takes --language; without --language, und).

Language: --language TAG of terms and find gives the language tag of the source text, for example the key language
of the document entry of kb/build.py step terms. Without --language, a term without a tag of the source markup gets
the tag und (UNDETERMINED). The code gives no term the tag en by default.

Formats:
  html      headings h1 to h6 start spans; script and style are skipped
  markdown  lines that start with '#' start spans
  text      lines that match --heading start spans (default: a numbered heading such as '4.3 Title')
  rdf       RDF/XML (.owl, .rdf): one span per top-level resource with rdf:about; locator is the IRI, anchor is
            the local name; the span text is the literal values of the resource
  docling   DoclingDocument JSON (.json, written by kb/extract.py): a section header or a title starts a span.
            anchor is the document item reference of the header (for example '#/texts/12'); locator is that
            reference plus ' p.N' with the page N. Each span of the output also holds `page`. When the header
            item holds the meta key source__locator (LOCATOR_META) with a non-empty string, that string is the
            locator; anchor, page and key stay the document item reference (a DoclingDocument file of a database
            source of an earlier version of kb/extract.py holds the key; kb/extract.py now writes a row file for a
            database source). A text item with that meta key (a paragraph of a .txt file, locator "line N")
            starts a span of level 1 with that locator.
PDF and scanned sources: kb/extract.py converts them to DoclingDocument JSON; use the docling format.

Normalized text: one line per block element (HTML line breaks outside <pre> count as spaces), runs of white
space collapsed to one space, empty lines removed.
The span digest is the SHA-256 of the UTF-8 bytes of the normalized span text. Two representations
with the same normalized span text have the same digest, so `ontology.py compare-editions` can compare them.

As-of date of quote-check, support and find: a meaning is current when the as-of date is inside the validity dates
(valid_from, valid_until) of the meaning and of its entity, as in view current_meaning of ontology.sql. The date is the key as_of of the checks.json of the KB folder (the folder of --db; option --checks gives another file). --as-of DATE gives another
date. Without a date each meaning counts, also a meaning with an end date. The output then holds note, a sentence that says so, and
dated, the meanings and entities of the output with a start or an end date (undated_fields).

Options from checks.json: terms, quote-check and support read their option values from the generic file kb/checks.json,
then from the checks.json of the KB folder (the folder of --db; option --checks gives another file). A key of the KB file
replaces the same key of the generic file.
Keys: as_of (quote-check, support), terms.min_count (terms --min-count), support.min_words and
support.min_share (support --min-words, --min-share). A file without the key of --min-count, --min-words or
--min-share gives the value 3, 25 or 0.3. An option of the command line gives another value for one run.
Each of the three commands prints the record 'options': status, checks_file, values (the values of the run) and
nonstandard (each value of the run that differs from the value of checks.json, with both values). status is
NONSTANDARD when one value differs, when no checks file exists, or when the checks hold no as_of for a command that
reads as_of, else STANDARD. A checks file without the key as_of stops no command. terms without --db reads the generic file and the file of --checks. quote-check and support print the record under the key 'options' of the output. terms prints it as
one JSON line on stderr, because its output is a list or a load file.

A command with --db opens the file read-only with ontology.open_db.
"""
import argparse
from contextlib import closing
from datetime import date
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET

import settings
from checks import check_warning, record_stop

# Language tag of a text without a known language (BCP 47 'und', undetermined; kb/ontology.py UNDETERMINED).
UNDETERMINED = 'und'
RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
LABELS = {'{http://www.w3.org/2000/01/rdf-schema#}label', '{http://www.w3.org/2004/02/skos/core#}prefLabel',
          '{http://www.w3.org/2004/02/skos/core#}altLabel'}
STOP = set("""a an and are as at be been but by can do does each for from has have if in into is it its may must no not
of on one or other shall should so such than that the their then there these this those to two was were what when where
which while who will with within without would we you our also more most only same some any all both between""".split())
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*")
JAPANESE_RUN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
JAPANESE_CHAR = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

BLOCK = {'p', 'li', 'tr', 'dt', 'dd', 'br', 'div', 'pre', 'section', 'table', 'ul', 'ol', 'dl', 'blockquote',
         'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'td', 'th', 'caption', 'figcaption'}
HEADINGS = {'h1': 1, 'h2': 2, 'h3': 3, 'h4': 4, 'h5': 5, 'h6': 6}
NUMBERED = r'^(\d+(\.\d+)*\.?)\s+[A-Z]\S*'
# Item meta key of a title or section header of a DoclingDocument: the locator of the span of the header.
LOCATOR_META = 'source__locator'
SKIPPED = {'script', 'style'}


class _Html(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.marks, self.skip, self.heading, self.pending, self.pre = [], [], 0, None, None, 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in SKIPPED:
            self.skip += 1
        if tag == 'pre':
            self.pre += 1
        if tag in BLOCK:
            self.parts.append('\n')
        if tag == 'section' and attrs.get('id'):
            self.pending = attrs['id']
        if tag in HEADINGS and not self.skip:
            self.heading = dict(level=HEADINGS[tag], anchor=attrs.get('id') or self.pending)
            self.parts.append('\x00')
        elif self.heading is not None and self.heading['anchor'] is None and attrs.get('id'):
            self.heading['anchor'] = attrs['id']

    def handle_endtag(self, tag):
        if tag in SKIPPED and self.skip:
            self.skip -= 1
        if tag == 'pre' and self.pre:
            self.pre -= 1
        if tag in HEADINGS and self.heading is not None:
            self.marks.append(self.heading)
            self.heading = None
        if tag in BLOCK:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data if self.pre else re.sub(r'\s+', ' ', data))
            if data.strip() and self.heading is None:
                self.pending = None


def _lines(raw):
    out = []
    for line in raw.split('\n'):
        line = ' '.join(line.split())
        if line:
            out.append(line)
    return out


class BodyText(_Html):
    """Exclude non-body and hidden subtrees when recovering static HTML search text."""
    def __init__(self):
        super().__init__()
        self.language = ""
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "html" and not self.language:
            self.language = (values.get("lang") or "").strip()
        if tag in {"head", "title", "template", "script", "style", "noscript"} or (
                "hidden" in values and tag not in {"area", "base", "br", "col", "embed", "hr", "img",
                                                  "input", "link", "meta", "param", "source", "track", "wbr"}):
            self.hidden.append(tag)
        elif self.hidden and tag == self.hidden[-1]:
            self.hidden.append(tag)
        elif not self.hidden:
            super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
        else:
            super().handle_endtag(tag)

    def handle_data(self, data):
        if not self.hidden:
            super().handle_data(data)


def normalize_html(source, *, parser=None):
    """Return (text, heading marks). A mark has level, anchor and the line number of the heading."""
    if parser is None:
        parser = _Html()
    parser.feed(source)
    parser.close()
    raw = ''.join(parser.parts)
    lines, marks, count = [], [], 0
    for segment in raw.split('\x00'):
        if count:
            mark = parser.marks[count - 1] if count - 1 < len(parser.marks) else dict(level=6, anchor=None)
            marks.append(dict(level=mark['level'], anchor=mark['anchor'], line=len(lines)))
        lines += _lines(segment)
        count += 1
    return '\n'.join(lines) + '\n', marks


def normalize_lines(source, pattern):
    lines = _lines(source)
    marks = []
    for position, line in enumerate(lines):
        match = re.match(pattern, line)
        if match:
            number = match.group(1) if match.groups() else None
            if line.startswith('#'):
                level = len(line) - len(line.lstrip('#'))
            elif number and re.fullmatch(r'\d+(\.\d+)*\.?', number):
                level = number.rstrip('.').count('.') + 1
            else:
                level = 1
            marks.append(dict(level=level, anchor=None, line=position))
    return '\n'.join(lines) + '\n', marks


def _rdf_resources(source):
    """Top-level resources of an RDF/XML document: (IRI, [(tag, language, text), ...])."""
    root = ET.fromstring(source)
    out = []
    for element in root:
        about = element.get(RDF + 'about')
        if not about:
            continue
        values = [(child.tag, child.get(XML_LANG), ' '.join(child.text.split())) for child in element.iter()
                  if child is not element and child.text and child.text.strip()]
        out.append((about, values))
    return out


def normalize_rdf(source):
    lines, marks = [], []
    for about, values in _rdf_resources(source):
        body = _lines('\n'.join(text for _, _, text in values))
        if not body:
            continue
        local = re.split(r'[#/]', about.rstrip('/#'))[-1]
        marks.append(dict(level=1, anchor=local, line=len(lines), locator=about))
        lines += [about] + body
    return '\n'.join(lines) + '\n', marks


def _docling_items(source):
    """Items of a DoclingDocument JSON text in span order: list of (item, page). The order is the reading order of
    the document, then by page: an item without a page takes the page of the item before it, and the items of one
    page keep their reading order."""
    from docling_core.types.doc import DoclingDocument, TableItem
    document = DoclingDocument.model_validate_json(source)
    items, page = [], 0
    for item, _ in document.iterate_items():
        if not isinstance(item, TableItem) and not getattr(item, 'text', None):
            continue
        if item.prov:
            page = item.prov[0].page_no
        items.append((page, len(items), item))
    items.sort(key=lambda entry: entry[:2])
    return [(item, page) for page, _, item in items]


def _printed_page(items):
    """(text, heading marks) of a saved page that holds one preformatted text, for example an RFC in HTML, or None.

    Docling gives such a page as code items without a header and without a page, and cuts a line at each link. The
    joined items give the printed lines again. A numbered line without indent starts a span: a table of contents and
    a list of an RFC have an indent."""
    if len(items) < 2 or any(item.label.value != 'code' or item.prov for item, _ in items):
        return None
    lines, marks = [], []
    for line in ''.join(item.text for item, _ in items).split('\n'):
        words = ' '.join(line.split())
        if not words:
            continue
        if number := re.match(NUMBERED, line):
            marks.append(dict(level=number[1].rstrip('.').count('.') + 1, anchor=None, line=len(lines)))
        lines.append(words)
    return ('\n'.join(lines) + '\n', marks) if marks else None


def normalize_docling(source, *, coverage=None, list_items=None):
    """Return (text, heading marks) of a DoclingDocument JSON text. One line per item (a table gives one line per
    row, cells joined by ' | '). A title starts a span of level 1; a section header of Docling level L starts a span of level L + 1. A mark has level, anchor (the document
    item reference, for example '#/texts/12'), line, locator (the reference plus ' p.N' with the page N, when the
    item has a page) and page. A header with a non-empty string in the meta key LOCATOR_META takes that string as
    locator. A text item with a non-empty string in the meta key LOCATOR_META (a paragraph of a .txt file) starts a
    span of level 1 with that string as locator."""
    from docling_core.types.doc import TableItem
    lines, marks = [], []
    items = _docling_items(source)
    printed = _printed_page(items)
    if printed is not None:
        return printed
    for item, page in items:
        if isinstance(item, TableItem):
            body = _lines('\n'.join(' | '.join(' '.join(cell.text.split()) for cell in row)
                                    for row in item.data.grid))
        else:
            body = _lines(item.text) if item.label.value not in ('section_header', 'title') else \
                [' '.join(item.text.split())] if ' '.join(item.text.split()) else []
        if not body:
            continue
        locator = getattr(item.meta, LOCATOR_META, None) if getattr(item, 'meta', None) is not None else None
        locator = locator if isinstance(locator, str) and locator.strip() else None
        language = getattr(item.meta, 'source__language', None) if getattr(item, 'meta', None) is not None else None
        language = language.strip() if isinstance(language, str) and language.strip() else None
        if item.label.value in ('section_header', 'title'):
            level = 1 if item.label.value == 'title' else max(int(getattr(item, 'level', 1) or 1), 1) + 1
            locator = locator or (f'{item.self_ref} p.{page}' if page else item.self_ref)
            marks.append(dict(level=level, anchor=item.self_ref, line=len(lines), page=page or None,
                              locator=locator, language=language))
        elif locator and not isinstance(item, TableItem):
            # A text item with a locator (a paragraph of a .txt file, kb/extract.py text_document) starts a span.
            marks.append(dict(level=1, anchor=item.self_ref, line=len(lines), page=page or None, locator=locator,
                              language=language))
        if list_items is not None and item.label.value == 'list_item' and item.marker:
            list_items.append(dict(anchor=item.self_ref, pages=sorted({p.page_no for p in item.prov}),
                                   marker=item.marker, first_line=len(lines), line_count=len(body)))
        if coverage is not None:
            # Heading indices start at one. Index zero covers text before the first heading.
            pages = coverage.setdefault(len(marks), set())
            pages.update(prov.page_no for prov in item.prov)
            if not item.prov:
                pages.add(None)
        lines += body
    return '\n'.join(lines) + '\n', marks


def file_format(path, fmt=None):
    return fmt or {'.html': 'html', '.htm': 'html', '.md': 'markdown', '.owl': 'rdf', '.rdf': 'rdf',
                   '.json': 'docling'}.get(Path(path).suffix.lower(), 'text')


def spans(path, fmt=None, heading=None):
    """Spans of a file. The first span (before the first heading) has the locator '(front matter)'."""
    text, out, _ = _spans(path, fmt, heading)
    return text, out


def _spans(path, fmt=None, heading=None, *, list_items=None):
    """spans() plus, for each span, the index of its heading mark (0 = front matter)."""
    source = Path(path).read_text(encoding='utf-8', errors='replace')
    fmt = file_format(path, fmt)
    coverage = {}
    if fmt == 'rdf':
        text, marks = normalize_rdf(source)
    elif fmt == 'docling':
        text, marks = normalize_docling(source, coverage=coverage, list_items=list_items)
    elif fmt == 'html':
        text, marks = normalize_html(source)
    elif fmt == 'markdown':
        text, marks = normalize_lines(source, heading or r'^#+\s')
    elif fmt == 'text':
        text, marks = normalize_lines(source, heading or NUMBERED)
    else:
        raise ValueError('unknown format ' + fmt)
    lines = text.split('\n')
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    bounds = [dict(level=0, anchor=None, line=0, front=True)] + marks
    out, bound_of, seen = [], [], {}
    for i, mark in enumerate(bounds):
        start = starts[mark['line']]
        end = starts[bounds[i + 1]['line']] if i + 1 < len(bounds) else len(text)
        if end <= start:
            continue
        span = text[start:end]
        locator = '(front matter)' if mark.get('front') else mark.get('locator') or span.split('\n', 1)[0].lstrip('#').strip()
        seen[locator] = seen.get(locator, 0) + 1
        key = mark['anchor'] or (locator if seen[locator] == 1 else f'{locator} #{seen[locator]}')
        out.append(dict(ordinal=len(out), level=mark['level'], locator=locator, anchor=mark['anchor'], key=key,
                        start=start, end=end, span_sha256=hashlib.sha256(span.encode()).hexdigest()))
        if mark.get('page'):
            out[-1]['page'] = mark['page']
        pages = coverage.get(i, set())
        physical = sorted(pages - {None})
        if physical:
            # Keep the original heading page and key for existing selection-scoped IDs.
            label = 'PDF physical page' if len(physical) == 1 else 'PDF physical pages'
            out[-1]['physical_pages'] = physical
            out[-1]['physical_locator'] = label + ' ' + ', '.join(map(str, physical))
            if mark.get('front'):
                out[-1]['locator'] = out[-1]['physical_locator']
        if None in pages and (physical or mark.get('page')):
            out[-1]['page_review'] = 'item without page provenance'
        if mark.get('language'):
            out[-1]['language'] = mark['language']
        bound_of.append(i)
    if list_items is not None:
        span_index = 0
        for row in list_items:
            first = row.pop('first_line')
            start = starts[first]
            end = starts[first + row.pop('line_count')] - 1
            while out[span_index]['end'] <= start:
                span_index += 1
            span = out[span_index]
            printed = text[start:end]
            marker = row['marker']
            if printed != marker and not printed.startswith((marker + ' ', marker + '\n')):
                printed = marker + ' ' + printed
            row.update(key=span['key'], span_sha256=span['span_sha256'],
                       start=start, end=end, passage_offset=start-span['start'],
                       content=printed, projection='docling-list-v1')
    return text, out, bound_of


def item_index(path):
    """Project list markers for retrieval. Offsets and hashes name the legacy unprefixed text."""
    items = []
    _spans(path, 'docling', list_items=items)
    return items


def passage_of(mapping, item):
    """Passage ID of a span: by key (anchor, or 'LOCATOR #n' for a repeated locator), then anchor, then locator."""
    for key in (item.get('key'), item['anchor'], item['locator']):
        if key and key in mapping:
            return mapping[key]
    return None


class _Terms(HTMLParser):
    """Collect the text of <dfn>, <dt> and the title of <abbr> elements, each with the number of headings
    before it (the heading mark index of normalize_html)."""
    TAGS = ('dfn', 'dt')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.buffer, self.found, self.headings, self.skip = 0, [], [], 0, 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIPPED:
            self.skip += 1
        if tag in HEADINGS and not self.skip:
            self.headings += 1
        if tag == 'abbr' and dict(attrs).get('title'):
            self.found.append((dict(attrs)['title'], self.headings))
        if tag in self.TAGS:
            self.depth += 1
            if self.depth == 1:
                self.buffer = []

    def handle_endtag(self, tag):
        if tag in SKIPPED and self.skip:
            self.skip -= 1
        if tag in self.TAGS and self.depth:
            self.depth -= 1
            if not self.depth:
                self.found.append((''.join(self.buffer), self.headings))

    def handle_data(self, data):
        if self.depth:
            self.buffer.append(data)


def _clean(term):
    """Term without surrounding white space and punctuation. A bracket at an end is removed only when it has no
    partner inside the term: 'has axiom(fol)' keeps its closing parenthesis."""
    term = ' '.join(term.split()).strip(' .,:;"\'')
    while term:
        before = term
        for opening, closing in ('()', '[]'):
            inner = term[1:-1]
            if term.startswith(opening) and term.endswith(closing) and inner.count(opening) == inner.count(closing) \
                    and (opening not in inner or inner.index(opening) < inner.index(closing)):
                term = inner
            if term.endswith(closing) and term.count(opening) < term.count(closing):
                term = term[:-1]
            if term.startswith(opening) and term.count(opening) > term.count(closing):
                term = term[1:]
        term = term.strip(' .,:;"\'')
        if term == before:
            break
    return term


# A prefix declaration such as 'PREFIX ex: <http://...>' or '@prefix ex: <...>': the word before ':' is a prefix.
PREFIX_DECLARATION = re.compile(r':\s*<')
URL_WORDS = {'http', 'https', 'www', 'html', 'htm', 'php', 'jsp', 'aspx', 'com', 'org', 'net', 'edu', 'gov'}
IDENTIFIER_MARKS = ':/#_=?&'


def _grams(text, longest=4):
    """Word sequences of 1 to `longest` words, case folded: key -> dict(count, adjacent, first, offsets).

    adjacent counts the occurrences that are part of an identifier: an identifier mark (one of IDENTIFIER_MARKS) or
    a dot between the sequence and a letter or digit, or a separator without white space between two words of
    the sequence (a prefixed name such as 'ex:name', a URL or a path).
    """
    grams = {}
    offset = 0
    for line in text.split('\n'):
        matches = list(WORD.finditer(line))
        for size in range(1, longest + 1):
            for i in range(len(matches) - size + 1):
                gram = [m.group() for m in matches[i:i + size]]
                first, last = gram[0].casefold(), gram[-1].casefold()
                if first in STOP or last in STOP or (size == 1 and '-' not in gram[0]):
                    continue
                if any(len(w) < 2 for w in gram):
                    continue
                start, end = matches[i].start(), matches[i + size - 1].end()
                before, after = line[max(start - 2, 0):start], line[end:end + 2]
                inside = [line[matches[k].end():matches[k + 1].start()] for k in range(i, i + size - 1)]
                adjacent = (len(before) == 2 and before[1] in IDENTIFIER_MARKS + '.' and before[0].isalnum()) \
                    or (len(after) == 2 and after[0] in IDENTIFIER_MARKS + '.' and after[1].isalnum()) \
                    or any(sep and not any(c.isspace() for c in sep) for sep in inside) \
                    or PREFIX_DECLARATION.match(line, end) is not None
                key = ' '.join(w.casefold() for w in gram)
                item = grams.setdefault(key, dict(count=0, adjacent=0, offsets=[], ends=[]))
                item['count'] += 1
                item['adjacent'] += bool(adjacent)
                item['offsets'].append(offset + start)
                item['ends'].append(offset + end)
        offset += len(line) + 1
    return grams


def _japanese_grams(text, longest=6):
    """Overlapping 2-to-`longest` character candidates from Japanese-script runs, with text offsets."""
    grams = {}
    for run in JAPANESE_RUN.finditer(text):
        value = run.group()
        for size in range(2, min(longest, len(value)) + 1):
            for start in range(len(value) - size + 1):
                term = value[start:start + size]
                item = grams.setdefault(term, dict(count=0, offsets=[]))
                item['count'] += 1
                item['offsets'].append(run.start() + start)
    return grams


def _language_base(language):
    return (language or UNDETERMINED).replace('_', '-').split('-', 1)[0].casefold()


def _support_word_count(text):
    """Count Latin words and Japanese-script characters for span-length checks."""
    return len(_words(text)) + sum(1 for char in text if JAPANESE_CHAR.fullmatch(char))


def _form_in_text(text, form):
    """Match an English word form by word boundary and a Japanese-script form by exact substring."""
    if JAPANESE_RUN.search(form):
        return form in text
    words = _words(form)
    return bool(words) and ' ' + ' '.join(words) + ' ' in ' ' + ' '.join(_words(text)) + ' '


def ngrams(text, min_count=3, longest=4):
    """Word sequences of 1 to `longest` words that occur at least min_count times, case folded.

    A one-word candidate needs a hyphen. No sequence starts or ends with a stop word or crosses a line.
    """
    return {k: v['count'] for k, v in _grams(text, longest).items() if v['count'] >= min_count}


def noise(term, count=0, adjacent=0):
    """'url' when a word of the term is a URL part, 'identifier_part' when most occurrences touch an identifier
    mark (a part of a prefixed name or of a URL), else None. A noise term is a candidate for a form decision."""
    if any(w.casefold() in URL_WORDS for w in WORD.findall(term)):
        return 'url'
    if count and adjacent * 2 > count:
        return 'identifier_part'
    return None


def normalize(text):
    """Case folded text with white space runs collapsed (same as ontology.normalize)."""
    return ' '.join(text.casefold().split())


def _name_candidates(text, longest):
    """Yield capitalized name candidates, including acronyms and intervening particles."""
    word = re.compile(r"[^\W\d_][^\W_]*(?:[-’'][^\W_]+)*")
    joiners = {'of', 'and', 'the', 'de', 'du', 'von', 'van', 'la'}
    start = end = None
    size = 0
    for match in word.finditer(text):
        token = match.group()
        capital = token[0].isupper()
        if start is not None and (size >= longest or not text[end:match.start()].isspace()
                                  or '\n' in text[end:match.start()] or not (capital or token in joiners)):
            yield start, text[start:last_capital]
            start = None
            size = 0
        if start is None:
            if not capital:
                continue
            start = match.start()
        end = match.end()
        if capital:
            last_capital = end
        size += 1
    if start is not None:
        yield start, text[start:last_capital]


def terms(path, fmt=None, min_count=3, db=None, language=UNDETERMINED, heading=None, document=None,
          max_words=4, names=False):
    """Candidate terms of a file (see the module documentation).

    A form decision of db removes a term with the same normalized string and the same language, when the decision
    has document_id '' or document_id document. Without document, only a decision with document_id '' removes a term.
    """
    import bisect
    fmt = file_format(path, fmt)
    source = Path(path).read_text(encoding='utf-8', errors='replace')
    text, items, bound_of = _spans(path, fmt, heading)
    starts = [i['start'] for i in items]
    by_bound = {b: n for n, b in enumerate(bound_of)}
    by_anchor = {i['locator']: n for n, i in enumerate(items)}
    found = {}

    def place(item, n):
        if n is not None and 0 <= n < len(items):
            span = items[n]
            item.update(ordinal=span['ordinal'], locator=span['locator'], anchor=span['anchor'], key=span['key'])

    def add(term, lang, method, count=1, span=None):
        term = _clean(term)
        if len(term) < 2:
            return None
        key = (term.casefold(), lang)
        item = found.setdefault(key, dict(term=term, language=lang, method=method, count=0, spans=0, alone=None, ordinal=None,
                                          locator=None, anchor=None, key=None, noise=None, listing=False))
        item['count'] += count
        if method == 'parser' and (item['method'] != 'parser' or item['ordinal'] is None):
            item['method'] = 'parser'
            place(item, span)
        return item
    if fmt == 'html':
        parser = _Terms()
        parser.feed(source)
        for term, mark in parser.found:
            n = by_bound.get(mark)
            while n is None and mark > 0:
                mark -= 1
                n = by_bound.get(mark)
            add(term, language, 'parser', span=n)
    if fmt == 'rdf':
        for about, values in _rdf_resources(source):
            for tag, lang, value in values:
                if tag in LABELS:
                    add(value, lang or language, 'parser', span=by_anchor.get(about))
    if not 1 <= max_words <= 32:
        # TODO: the code after this check must handle the missing value
        check_warning(False, 'max_words must be between 1 and 32')
    grams = _grams(text, max_words)
    japanese_grams = _japanese_grams(text)
    listing = {n for n, span in enumerate(items) if is_listing(text[span['start']:span['end']], span['locator'])}
    term_stats = {}
    for source, method in ((grams, 'statistical'), (japanese_grams, 'japanese-ngram')):
        for gram, data in source.items():
            by_language = {}
            for offset in data['offsets']:
                n = bisect.bisect_right(starts, offset) - 1
                if not 0 <= n < len(items):
                    continue
                lang = items[n].get('language') or language or UNDETERMINED
                japanese = _language_base(lang) == 'ja'
                if (method == 'japanese-ngram') != japanese:
                    continue
                key = (n, lang)
                by_language.setdefault(key, []).append(offset)
            offsets_by_language = {}
            for (n, lang), offsets in by_language.items():
                offsets_by_language.setdefault(lang, []).extend((n, offset) for offset in offsets)
            for lang, values in offsets_by_language.items():
                if len(values) < min_count:
                    continue
                item = add(gram, lang, method, len(values))
                if item and item['ordinal'] is None:
                    per_span = {}
                    for n, _ in values:
                        per_span[n] = per_span.get(n, 0) + 1
                    place(item, min(per_span, key=lambda n: (n in listing, -per_span[n], n)))
                stat = term_stats.setdefault((gram.casefold(), lang), dict(offsets=set(), spans=set(), count=0))
                stat['offsets'].update(offset for _, offset in values)
                stat['spans'].update(n for n, _ in values)
                stat['count'] += len(values)
    if names:
        # Keep names as review candidates even when they occur only once. Never count the same
        # occurrence twice when the statistical or markup pass already recorded the term.
        name_spans = {}
        for offset, value in _name_candidates(text, max_words):
            n = bisect.bisect_right(starts, offset) - 1
            if n < 0 or offset + len(value) > items[n]['end']:
                continue
            lang = items[n].get('language') or language or UNDETERMINED
            key = (value.casefold(), lang)
            candidate = found.get(key)
            if candidate is None or candidate['method'] == 'pattern':
                candidate = add(value, lang, 'pattern')
                if candidate:
                    if candidate['ordinal'] is None:
                        place(candidate, n)
                    name_spans.setdefault(key, set()).add(n)
                    candidate['spans'] = len(name_spans[key])
            if candidate:
                candidate['name_candidate'] = True
                if candidate['method'] == 'statistical':
                    candidate['term'] = value
    alone = _alone(grams, min_count)
    for item in found.values():
        stat = term_stats.get((item['term'].casefold(), item['language']))
        data = grams.get(item['term'].casefold())
        if stat:
            item['spans'] = len(stat['spans'])
            item['alone'] = alone.get(item['term'].casefold(), 0) if item['method'] != 'japanese-ngram' else None
        item['noise'] = noise(item['term'], data['count'] if data else 0, data['adjacent'] if data else 0)
        item['listing'] = item['ordinal'] is not None and item['ordinal'] in listing
    known, decided = set(), set()
    if db is not None:
        known = {(w.casefold()) for w, in db.execute('SELECT written_form FROM kb_lexical_form')}
        if db.execute("SELECT 1 FROM pragma_table_info('tmp_build_form_decision') WHERE name='written_form'").fetchone():
            decided = set(db.execute("SELECT normalized,language FROM tmp_build_form_decision WHERE document_id IN ('',?)",
                                     (document or '',)))
    out = [item for item in found.values() if item['term'].casefold() not in known
           and (normalize(item['term']), item['language']) not in decided]
    return sorted(out, key=lambda t: (t['noise'] is not None, t['method'] != 'parser', -t['spans'], -t['count'],
                                      t['term'].casefold()))


LISTING_LOCATORS = ('(front matter)', 'contents', 'table of contents', 'index', 'references', 'bibliography')


def is_listing(span_text, locator):
    """True for a span that lists titles and gives no statement: front matter, a table of contents, an index or a
    reference list (by its locator), or a span of 5 or more lines in which half the lines end with a page number."""
    if locator.casefold().strip() in LISTING_LOCATORS:
        return True
    lines = [line for line in span_text.split('\n')[1:] if line.strip()]
    return len(lines) >= 5 and sum(bool(re.search(r'(\.{2,}|\s)\d{1,4}$', line)) for line in lines) * 2 >= len(lines)


def _alone(grams, min_count):
    """For each word sequence with at least min_count occurrences: the number of its occurrences that are not
    inside an occurrence of a longer such sequence. A fragment of a longer term has 0; a term that is also used
    on its own keeps a count."""
    import bisect
    cover = {}
    for data in grams.values():
        if data['count'] >= min_count:
            for start, end in zip(data['offsets'], data['ends']):
                cover.setdefault(start, set()).add(end)
    keys = sorted(cover)
    out = {}
    for gram, data in grams.items():
        if data['count'] < min_count:
            continue
        free = 0
        for start, end in zip(data['offsets'], data['ends']):
            i = bisect.bisect_right(keys, start) - 1
            inside = False
            while i >= 0 and start - keys[i] <= 200 and not inside:
                inside = any(e >= end and (keys[i], e) != (start, end) for e in cover[keys[i]])
                i -= 1
            free += not inside
        out[gram] = free
    return out


def candidates(found, document_id, mapping=None):
    """Load records ({"candidates": [...]}) of terms() output for one document."""
    out = []
    for t in found:
        record = dict(document_id=document_id, term=t['term'], language=t['language'], method=t['method'],
                      count=t['count'], noise=t['noise'])
        if mapping and t.get('key') is not None:
            passage = passage_of(mapping, t)
            if passage:
                record['passage_id'] = passage
        out.append(record)
    return dict(candidates=out)


def _words(text):
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", text.casefold())


CHECKS_FILE = settings.path('CHECKS_FILE', 'kb/checks.json')
_checks_file = [None]


def kb_checks(db):
    """The checks.json of the KB folder of the database file db: the file checks.json in the folder of db. None when
    db is None."""
    return None if db is None else Path(db).resolve().parent / 'checks.json'


def checks_file():
    """The path of the checks.json of the KB folder that the later calls read (the file of use_checks), or None."""
    return _checks_file[0]


def use_checks(path):
    """Read the checks.json of the KB folder from path in the later calls of this process. path None: the later calls
    read the generic file kb/checks.json only."""
    _checks_file[0] = None if path is None else Path(path).resolve()


def valid_as_of(value):
    """The as-of date as YYYY-MM-DD. ValueError for another form."""
    try:
        if isinstance(value, str) and date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f'as-of date {value!r} is not a date YYYY-MM-DD')


def checks_as_of(kb=None):
    """The key as_of of the checks of read_checks(kb). None when no checks file exists, or when the checks hold no key
    as_of. ValueError when the value is no date."""
    path, checks = read_checks(kb)
    if checks is None or 'as_of' not in checks:
        return None
    return checks_option(path, checks, 'as_of')


# Options of the checks: option name -> key path in checks.json.
OPTION_KEYS = {'as_of': ('as_of',), 'declaration': ('declaration',), 'upper': ('upper',),
               'min_count': ('terms', 'min_count'), 'min_words': ('support', 'min_words'),
               'min_share': ('support', 'min_share')}
# Value of an option when checks.json holds no key for it. The key as_of has no such value.
OPTION_DEFAULTS = {'declaration': [], 'upper': [], 'min_count': 3, 'min_words': 25, 'min_share': 0.3}
STANDARD, NONSTANDARD = 'STANDARD', 'NONSTANDARD'


def _read_object(path):
    checks = json.loads(path.read_text())
    if not isinstance(checks, dict):
        raise ValueError(f'{path}: not a JSON object')
    return checks


def read_checks(kb=None):
    """The checks of a run: (path, content). The code reads the generic file kb/checks.json (CHECKS_FILE), then the
    checks.json of the KB folder (kb, else the file of use_checks). A key of the KB file replaces the same key of the
    generic file. path: the KB file when it exists, else the generic file. (None, None) when neither file exists.
    ValueError when a file holds another value than a JSON object."""
    kb = _checks_file[0] if kb is None else Path(kb).resolve()
    path = checks = None
    for file in (CHECKS_FILE, kb):
        if file is not None and file.exists():
            path, checks = file, {**(checks or {}), **_read_object(file)}
    return path, checks


def _option_value(name, value, where):
    """The value of one option in the form that the checks compare. ValueError for a value of another type."""
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if name == 'as_of':
        return valid_as_of(value)
    if name in ('declaration', 'upper'):
        if not isinstance(value, (list, tuple)) or not all(isinstance(p, str) and p.strip() for p in value):
            raise ValueError(f'{where}{name} is not a list of ' + ('predicates' if name == 'declaration' else 'classes'))
        return sorted(set(value))
    if name in ('min_count', 'min_words'):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f'{where}{name} is not an integer of 0 or more')
        return value
    if not number or not 0 <= value <= 1:
        raise ValueError(f'{where}{name} is not a number from 0 to 1')
    return value


def checks_option(path, checks, name):
    """The value of one option in checks.json (path, content of read_checks). A file without the key gives the
    value of OPTION_DEFAULTS. ValueError when the file holds no key as_of, or a value of another type."""
    keys, node = OPTION_KEYS[name], checks
    for key in keys[:-1]:
        node = node.get(key, {})
        if not isinstance(node, dict):
            raise ValueError(f'{path}: key {key} is not a JSON object')
    if keys[-1] not in node:
        if name == 'as_of':
            raise ValueError(f'{path}: no key as_of')
        return _option_value(name, OPTION_DEFAULTS[name], '')
    return _option_value(name, node[keys[-1]], f'{path}: key ')


def check_options(given):
    """Option values of one check run and their comparison with the checks of read_checks (the generic file
    kb/checks.json, then the checks.json of the KB folder of use_checks).

    given: option name (a key of OPTION_KEYS) -> the value of the command line, or None when the command line
    gives no value. Result: (values, record). values: option name -> the value of the run: the value of the command
    line, else the value of the checks (checks_option), else the value of OPTION_DEFAULTS (as_of: None).
    record: status (NONSTANDARD when no checks file exists, when the checks give no as_of for an option as_of of the
    run, or when one value of the run differs from the value of the checks, else STANDARD), checks_file
    (the KB file when it exists, else the generic file, else None), values, and nonstandard (option name -> value of
    the run and value of the checks, for each value that differs). Two lists are equal when they hold the same
    members."""
    path, checks = read_checks()
    values, differ, absent = {}, {}, checks is None
    for name, value in given.items():
        known = checks is not None and (name != 'as_of' or 'as_of' in checks)
        standard = checks_option(path, checks, name) if known else OPTION_DEFAULTS.get(name)
        values[name] = standard if value is None else _option_value(name, value, 'option ')
        if known and values[name] != standard:
            differ[name] = dict(value=values[name], checks=standard)
        absent = absent or not known
    status = NONSTANDARD if absent or differ else STANDARD
    return values, dict(status=status, checks_file=None if path is None else str(path), values=dict(values),
                        nonstandard=differ)


def _dated(db, table, alias, as_of):
    """Condition and parameters: the as-of date is inside the validity columns of table (alias. prefix)."""
    columns = [r[1] for r in db.execute(f'PRAGMA table_info({table})')]
    sql = {'valid_from': f'({alias}.valid_from IS NULL OR {alias}.valid_from<=?)',
           'valid_until': f'({alias}.valid_until IS NULL OR {alias}.valid_until>?)'}
    dated = [c for c in sql if c in columns]
    return [sql[c] for c in dated], [as_of] * len(dated)


def current_filter(db, as_of):
    """SQL condition and parameters for the meanings (alias m) that are current at the as-of date, as view
    current_meaning of ontology.sql: the date is inside the validity dates of the meaning and of its entity. A table
    without validity columns gives no condition. as_of None, a question without a date, gives no condition: each meaning
    counts, the ended ones too (undated_fields)."""
    meaning_columns = [r[1] for r in db.execute('PRAGMA table_info(kb_meaning)')]
    if as_of is None or not {'valid_from', 'valid_until'} & set(meaning_columns):
        return '', ()
    valid_as_of(as_of)
    conditions, dates = _dated(db, 'kb_meaning', 'm', as_of)
    entity, entity_dates = _dated(db, 'kb_entity', 'e', as_of)
    if entity and 'entity_id' in meaning_columns:
        conditions.append('EXISTS(SELECT 1 FROM kb_entity e WHERE e.entity_id=m.entity_id AND ' + ' AND '.join(entity) + ')')
        dates += entity_dates
    return ' AND '.join(conditions), tuple(dates)


NO_DATE = ('No date was given. Each record counts, also a record with an end date, so the validity of the records in dated is '
           'unknown for this question.')


def undated_fields(db, as_of, meanings):
    """The fields of the output of a check without a date: note, and dated with the meanings of the output (IDs) and their
    entities that have a start or an end date, as [table, ID, valid_from, valid_until]. Nothing for a check with a date."""
    if as_of is not None:
        return {}
    rows, ids = [], json.dumps(sorted(set(meanings)))
    chosen = 'meaning_id IN (SELECT value FROM json_each(?))'
    columns = {table: [row[1] for row in db.execute(f'PRAGMA table_info({table})')] for table in ('kb_entity', 'kb_meaning')}
    for table, key, condition in (('kb_entity', 'entity_id', f'entity_id IN (SELECT entity_id FROM kb_meaning WHERE {chosen})'),
                                  ('kb_meaning', 'meaning_id', chosen)):
        dates = [name if name in columns[table] else 'NULL' for name in ('valid_from', 'valid_until')]
        if dates != ['NULL', 'NULL'] and (table == 'kb_meaning' or 'entity_id' in columns['kb_meaning']):
            rows += db.execute(f"SELECT '{table}',{key},{','.join(dates)} FROM {table} WHERE {condition} AND "
                               f"coalesce({','.join(dates)}) IS NOT NULL ORDER BY 2", (ids,)).fetchall()
    return dict(note=NO_DATE, dated=dict(count=len(rows), items=[list(row) for row in rows]))


SKIP_CAUSES = ('no_map_entry', 'no_digest')


def definition_scope(db, mapping, document=None):
    """The documents of one check run and the passage IDs of these documents: (documents, passage IDs).

    document: a document ID. Without it, the documents are the documents of the passages that the map names.
    The passage IDs of the map then count too. A database without the tables src_source_passage, document_section and
    document_edition gives no document: the passage IDs are then the passage IDs of the map. ValueError for an unknown document, for a document ID on such
    a database, and when the map names no passage of the database and no document ID is given.
    """
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    mapped = {v for v in mapping.values() if isinstance(v, str)}
    if not {'src_source_passage', 'document_section', 'document_edition'} <= tables:
        if document:
            raise ValueError('the database holds no document tables: --document needs src_source_passage, '
                             'document_section and document_edition')
        return [], mapped
    rows = db.execute('SELECT p.passage_id,e.document_id FROM src_source_passage p JOIN document_section s USING(section_id) '
                      'JOIN document_edition e USING(edition_id)').fetchall()
    if document:
        documents = {document}
        if not db.execute('SELECT 1 FROM document_edition WHERE document_id=?', (document,)).fetchone():
            raise ValueError(f'document {document!r} has no edition in the database')
    else:
        documents = {d for passage, d in rows if passage in mapped}
        if not documents:
            raise ValueError('the map names no passage of the database: give --document ID')
    return sorted(documents), {passage for passage, d in rows if d in documents} | (set() if document else mapped)


def _definitions(db, mapping, items, as_of, document, need_text):
    """The current meanings of the documents of a check run, split into checked and skipped.

    Returns (documents, spans by passage, meanings by passage, skipped records). The check reads a meaning when a span
    of the file maps to its passage. The check skips each other meaning: cause no_digest when its passage has a null
    span_sha256, else cause no_map_entry. need_text: leave out each meaning with an empty definition.
    """
    documents, scope = definition_scope(db, mapping, document)
    condition, dates = current_filter(db, as_of)
    current = f' AND {condition}' if condition else ''
    columns = [r[1] for r in db.execute('PRAGMA table_info(kb_meaning)')]
    # The first value of the column definitions: the definition that the cited passage gives. A meaning with no item
    # in definitions gives the column definition (the rule of the view entity_definition). A layer without the column
    # definitions gives the column definition.
    definition_column = ('COALESCE(json_extract(m.definitions,\'$[0]."@value"\'),m.definition,\'\')' if 'definitions' in columns
                         else 'm.definition' if 'definition' in columns else "''")
    by_passage = {}
    for item in items:
        passage = passage_of(mapping, item)
        if passage:
            by_passage.setdefault(passage, []).append(item)
    passage_columns = [r[1] for r in db.execute('PRAGMA table_info(src_source_passage)')]
    no_digest = ({p for p, in db.execute('SELECT passage_id FROM src_source_passage WHERE span_sha256 IS NULL')}
                 if 'span_sha256' in passage_columns else set())
    meanings, skipped = {}, []
    for meaning, definition, passage in db.execute(f'SELECT m.meaning_id,{definition_column},m.passage_id FROM kb_meaning m '
                                                   f'WHERE m.passage_id IS NOT NULL{current} ORDER BY 1', dates):
        if passage not in scope or (need_text and not normalize(definition or '')):
            continue
        if passage in by_passage:
            meanings.setdefault(passage, []).append((meaning, definition))
        else:
            skipped.append(dict(meaning_id=meaning, passage_id=passage,
                                cause='no_digest' if passage in no_digest else 'no_map_entry'))
    return documents, by_passage, meanings, skipped


def _read_meanings(meanings, skipped):
    return [ident for rows in meanings.values() for ident, _ in rows] + [row['meaning_id'] for row in skipped]


def _check_result(documents, meanings, skipped, findings):
    """Result of quote_check and support: the counts, the status and the records."""
    checked = sum(len(v) for v in meanings.values())
    return dict(status='PARTIAL' if skipped else 'ALL_CHECKED', documents=documents,
                definitions=checked + len(skipped), checked=checked, skipped=len(skipped),
                skipped_by_cause={c: sum(r['cause'] == c for r in skipped) for c in SKIP_CAUSES},
                findings_count=len(findings), findings=findings, skipped_definitions=skipped)


def quote_check(path, db, mapping, fmt=None, heading=None, as_of=None, document=None):
    """Current meanings whose definition is not found in the text of a span of their cited passage.

    The definition and the span text are compared after normalize (white space runs collapse to one space, case
    folded). A meaning with an empty definition is no definition: it enters no count. A passage that several span
    keys map to is found when one of its spans holds the definition. as_of: the date of current_filter.

    Result: status, documents, definitions (the count of definitions of the documents of definition_scope), checked,
    skipped, skipped_by_cause (no_map_entry, no_digest), findings_count, findings (one record per definition that
    is not found) and skipped_definitions (one record per skipped definition, with its cause). Status PARTIAL when
    skipped is above 0, else ALL_CHECKED. Without a date: also the keys of undated_fields.
    """
    text, items = spans(path, fmt, heading)
    documents, by_passage, meanings, skipped = _definitions(db, mapping, items, as_of, document, True)
    out = []
    for passage, rows in meanings.items():
        texts = [(item['key'], normalize(text[item['start']:item['end']])) for item in by_passage[passage]]
        for meaning, definition in rows:
            if not any(normalize(definition) in span for _, span in texts):
                out.append(dict(meaning_id=meaning, passage_id=passage, key=texts[0][0], spans=len(texts)))
    return dict(_check_result(documents, meanings, skipped, sorted(out, key=lambda r: r['meaning_id'])),
                **undated_fields(db, as_of, _read_meanings(meanings, skipped)))


CONTENT_STOP = frozenset("""a an and any are as at be been but by can do does each either for from has have if in into
is it its may more most must no not of on one or other same should so some such than that the their them then there
these they this those to two used uses using was were what when where which while who with without""".split())


def content_share(definition, span_words):
    """Share of the content words of a definition (no stop word, 3 or more letters) that occur in the span, also as
    a prefix of 5 letters (plural, verb form)."""
    words = [w for w in _words(definition) if len(w) >= 3 and w not in CONTENT_STOP]
    if not words:
        return 1.0
    stems = {w[:5] for w in span_words}
    return round(sum(w in span_words or w[:5] in stems for w in words) / len(words), 2)


def support(path, db, mapping, fmt=None, heading=None, min_words=25, min_share=0.3, as_of=None, document=None):
    """Meanings whose cited span cannot support the definition: a short span (a title, a heading or a navigation
    block), a listing span (front matter, table of contents, index, references), a span without a form of the
    meaning, or a span that holds less than min_share of the content words of the definition.

    A listed meaning needs a passage that states its claim, or a check by hand that the span holds it. The share is
    a word test: a span can name every word and still not state the claim, so the check finds only a part of the
    unsupported citations. Only current meanings count; as_of: the date of current_filter.

    Result: the keys of quote_check. definitions counts each current meaning of the documents of definition_scope.
    findings holds one record per meaning and span that fails a test.
    """
    text, items = spans(path, fmt, heading)
    documents, by_passage, meanings, skipped = _definitions(db, mapping, items, as_of, document, False)
    out = []
    for item in items:
        passage = passage_of(mapping, item)
        if passage not in meanings:
            continue
        raw = text[item['start']:item['end']]
        body = raw.split('\n', 1)[1] if '\n' in raw else ''
        words = _support_word_count(body)
        span_words = set(_words(raw))
        listing = is_listing(raw, item['locator'])
        for meaning, definition in meanings[passage]:
            forms = db.execute('SELECT f.written_form,f.language FROM kb_meaning_form mf '
                               'JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=?', (meaning,)).fetchall()
            source_language = item.get('language')
            forms = [(form, form_language) for form, form_language in forms if not source_language or
                     _language_base(source_language) == 'und' or not form_language or
                     _language_base(form_language) == 'und' or
                     _language_base(source_language) == _language_base(form_language)]
            found = any(_form_in_text(raw, form) for form, _ in forms)
            share = content_share(definition, span_words)
            if words < min_words or listing or (forms and not found) or share < min_share:
                out.append(dict(meaning_id=meaning, passage_id=passage, key=item['key'], words=words, form_found=found,
                                listing=listing, content_share=share))
    return dict(_check_result(documents, meanings, skipped, out),
                **undated_fields(db, as_of, _read_meanings(meanings, skipped)))


def inspect(path, fmt=None, heading=None):
    """Quality figures of a text extraction (see the module documentation)."""
    text, items = spans(path, fmt, heading)
    text_sha256 = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    lines = text.split('\n')[:-1]
    counts = {}
    for item in items:
        counts[item['locator']] = counts.get(item['locator'], 0) + 1
    numbers, disorder = [], []
    for item in items:
        match = re.match(r'(\d+(?:\.\d+)*)\.?\s', item['locator'] + ' ')
        if match:
            number = tuple(int(x) for x in match.group(1).split('.'))
            if numbers and number <= numbers[-1]:
                disorder.append(item['locator'][:40])
            numbers.append(number)
    chars = text.replace('\n', '')
    odd = sum(1 for c in chars if not (c.isalnum() or c.isspace() or c in '.,;:()[]-\'"/%&+*=<>?!#@_'))
    return dict(text_sha256=text_sha256, spans=len(items), duplicate_locators=sorted([k, v] for k, v in counts.items() if v > 1),
                numbered_out_of_order=disorder[:50], numbered_out_of_order_count=len(disorder),
                short_line_share=round(sum(1 for line in lines if len(line) <= 2) / max(len(lines), 1), 4),
                odd_character_share=round(odd / max(len(chars), 1), 4),
                hyphen_line_ends=sum(1 for line in lines if line.endswith('-')))


def _forms(db, min_length, as_of=None):
    """Map each casefolded written form to its forms: (written, language, [(meaning_id, domain_id), ...]).
    Only meanings that are current at as_of count (current_filter)."""
    index = {}
    condition, dates = current_filter(db, as_of)
    current = f'WHERE {condition}' if condition else ''
    for written, language, meaning, domain in db.execute(f"""SELECT f.written_form,f.language,mf.meaning_id,m.domain_id
            FROM kb_lexical_form f JOIN kb_meaning_form mf USING(form_id) JOIN kb_meaning m USING(meaning_id) {current}
            ORDER BY f.written_form,f.language,mf.meaning_id""", dates):
        if len(written) < min_length:
            continue
        forms = index.setdefault(written.casefold(), {})
        meanings = forms.setdefault((written, language), [])
        if (meaning, domain) not in meanings:
            meanings.append((meaning, domain))
    return index


def _ancestors(db, domain):
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM kb_domain'))
    return _chain(parents, domain)


def _chain(parents, domain):
    chain = []
    while domain and domain not in chain:
        chain.append(domain)
        domain = parents.get(domain)
    return chain


def _distance(parents, chain, domain):
    """Number of edges between the passage domain (chain[0]) and domain in the domain tree, or None."""
    other = _chain(parents, domain)
    for up, node in enumerate(chain):
        if node in other:
            return up + other.index(node)
    return None


def resolve(meanings, chain, parents=None):
    """One meaning ID, or None.

    1. A single meaning resolves.
    2. Several meanings resolve to the only meaning in the passage domain, else in its nearest ancestor domain
       that holds exactly one of them. Two or more meanings in that domain give None.
    3. When no meaning is in the passage domain or its ancestors and parents (domain -> parent map) is given,
       the meaning whose domain is nearest to the passage domain in the domain tree resolves. A tie gives None.
    """
    if len(meanings) == 1:
        return meanings[0][0]
    for domain in chain:
        hits = [m for m, d in meanings if d == domain]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    if not parents or not chain:
        return None
    ranked = sorted((_distance(parents, chain, d), m) for m, d in meanings if _distance(parents, chain, d) is not None)
    if not ranked or (len(ranked) > 1 and ranked[0][0] == ranked[1][0]):
        return None
    return ranked[0][1]


def find(path, db, mapping, fmt=None, heading=None, min_length=3, domain=None, first=False, candidates=None,
         candidate_terms=(), language=UNDETERMINED, stop_forms=(), resolutions=None, as_of=None, review=False):
    """Occurrences of the lexical forms of db in the mapped spans of path.

    domain: domain ID of the passages; it resolves a form with several meanings (see resolve).
    first: keep only the first occurrence of each written form in each span.
    candidates: regular expression of candidate terms; a match that is no known form becomes an
    occurrence without meaning (language 'zxx'), so the closure check lists it.
    candidate_terms: output of terms(); a term that is no known form becomes an occurrence without meaning,
    with the method and language of the term.
    stop_forms: written forms that are not matched as known forms in this source (common words).
    resolutions: written form -> meaning ID; the meaning of that form in this source.
    review: leave meaning_id absent and give candidate_meaning_ids for contextual review.
    The Python API keeps automatic resolution for existing callers. The CLI defaults to review.
    as_of: only the meanings that are current at this date count (current_filter). Without a date each meaning counts, and
    the keys of undated_fields name the found meanings with dates.
    A span without a passage in mapping gets no occurrence: the key unmapped_spans lists each such span that holds a
    match (key, locator, the written forms found), so the caller can give the span a passage or record open work.
    """
    if review and resolutions:
        raise ValueError('review requires per-occurrence decisions, not form-wide resolutions')
    text, items = spans(path, fmt, heading)
    index = _forms(db, min_length, as_of)
    for form in stop_forms:
        index.pop(form.casefold(), None)
    resolutions = {k.casefold(): v for k, v in (resolutions or {}).items()}
    extra = {}
    for item in candidate_terms:
        key = item['term'].casefold()
        if key not in index and len(item['term']) >= min_length:
            extra[key] = (item['term'], item.get('language') or language, item.get('method', 'parser'))
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM kb_domain'))
    chain = _chain(parents, domain) if domain else []
    parts = [re.escape(f) for f in sorted(set(index) | set(extra), key=lambda f: (-len(f), f))]
    if candidates:
        parts.append('(?:' + candidates + ')')
    if not parts:
        return dict(occurrences=[], unmapped_spans=[])
    pattern = re.compile(r'(?<![\w:/#-])(' + '|'.join(parts) + r')(?![\w-])', re.IGNORECASE)
    out, unmapped = [], []
    for item in items:
        passage = passage_of(mapping, item)
        span = text[item['start']:item['end']]
        if not passage:
            found = sorted({match.group(1) for match in pattern.finditer(span)})
            if found:
                unmapped.append(dict(key=item['key'], locator=item['locator'], forms=found))
            continue
        seen = set()
        for match in pattern.finditer(span):
            found = match.group(1)
            forms = index.get(found.casefold())
            method = 'pattern'
            if forms is None and found.casefold() in extra:
                written, lang, method = extra[found.casefold()]
                forms = {(written, lang): []}
            elif forms is None:
                forms = {(found, 'zxx'): []}
            for (written, lang), meanings in forms.items():
                if first and (written, lang) in seen:
                    continue
                seen.add((written, lang))
                record = dict(passage_id=passage, written_form=written, language=lang, start_offset=match.start(),
                              end_offset=match.end(), method=method)
                if review:
                    record['candidate_meaning_ids'] = [ident for ident, _ in meanings]
                    record['matched_text'] = found
                else:
                    meaning = resolutions.get(found.casefold()) or (resolve(meanings, chain, parents) if meanings else None)
                    if meaning:
                        record['meaning_id'] = meaning
                out.append(record)
    used = [ident for row in out for ident in row.get('candidate_meaning_ids', ()) or [row.get('meaning_id')] if ident]
    return dict(occurrences=out, unmapped_spans=unmapped, **undated_fields(db, as_of, used))


# Options of each check command of this module that checks.json holds.
CHECK_OPTIONS = {'terms': ('min_count',), 'quote-check': ('as_of',), 'support': ('as_of', 'min_words', 'min_share')}


def _open_read(path):
    """The database file of --db, read-only, through ontology.open_db. ontology imports this module, so the import is
    here."""
    import ontology
    return closing(ontology.open_db(path, 'read'))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--checks', type=Path, help='checks.json of the KB folder; default: checks.json in the folder '
                                                     'of --db. The code reads kb/checks.json first')
    sub = parser.add_subparsers(dest='action', required=True)
    search = sub.add_parser('list-items', help='search printed markers and item text with legacy passage offsets')
    search.add_argument('file', type=Path, help='Docling JSON file')
    search.add_argument('--query', help='case-insensitive substring including any printed marker')
    for name in ('terms', 'cut', 'find', 'quote-check', 'support', 'map', 'inspect'):
        command = sub.add_parser(name)
        command.add_argument('file', type=Path)
        command.add_argument('--format', choices=['html', 'markdown', 'text', 'rdf', 'docling'])
        command.add_argument('--heading', help='regular expression for a heading line (text and markdown formats)')
        if name == 'terms':
            command.add_argument('--min-count', type=int, help='default: key terms.min_count of kb/checks.json, '
                                                               'else 3')
            command.add_argument('--max-words', type=int, default=4,
                                 help='maximum words per statistical or name candidate (1 to 32, default 4)')
            command.add_argument('--names', action='store_true',
                                 help='also retain capitalized name candidates including singletons for review')
            command.add_argument('--db', type=Path)
            command.add_argument('--language', default=UNDETERMINED, metavar='TAG',
                                 help='language tag of the source text; default: und (section Language)')
            command.add_argument('--document', help='document ID: output load records {"candidates": [...]}')
            command.add_argument('--map', type=Path, help='span key to passage ID, for the passage of each candidate')
        if name in ('quote-check', 'support', 'find'):
            command.add_argument('--as-of', help='as-of date YYYY-MM-DD; default: key as_of of the checks.json of '
                                                  'the KB folder')
        if name in ('quote-check', 'support'):
            command.add_argument('--document', help='document ID; default: each document of the passages of --map')
        if name == 'quote-check':
            command.add_argument('--db', type=Path, required=True)
            command.add_argument('--map', type=Path, required=True)
        if name == 'support':
            command.add_argument('--db', type=Path, required=True)
            command.add_argument('--map', type=Path, required=True)
            command.add_argument('--min-words', type=int, help='default: key support.min_words of kb/checks.json, '
                                                               'else 25')
            command.add_argument('--min-share', type=float, help='default: key support.min_share of kb/checks.json, '
                                                                 'else 0.3')
        if name == 'map':
            command.add_argument('--prefix', required=True)
        if name == 'find':
            command.add_argument('--db', type=Path, required=True)
            command.add_argument('--map', type=Path, required=True)
            command.add_argument('--min-length', type=int, default=3)
            command.add_argument('--domain', help='domain ID of the passages, to resolve forms with several meanings')
            command.add_argument('--first', action='store_true', help='keep the first occurrence of each form per span')
            command.add_argument('--candidates', help='regular expression of candidate terms without a lexical form')
            command.add_argument('--terms', type=Path, help='JSON output of the terms command')
            command.add_argument('--language', default=UNDETERMINED, metavar='TAG',
                                 help='language of a candidate term without language; default: und')
            command.add_argument('--stop-forms', type=Path, help='JSON list of forms not matched in this source')
            command.add_argument('--auto-resolve', action='store_true',
                                 help='use legacy automatic meaning assignment instead of contextual review')
            command.add_argument('--resolve', type=Path,
                                 help='legacy automatic assignment with form-wide overrides from a JSON object')
    a = parser.parse_args()
    if getattr(a, 'db', None):
        from collection_store import name_unread
        name_unread(a.db)
    use_checks(a.checks or kb_checks(getattr(a, 'db', None)))
    as_of = (a.as_of or checks_as_of()) if a.action == 'find' else None
    options = None
    if a.action in CHECK_OPTIONS:
        values, options = check_options({name: getattr(a, name) for name in CHECK_OPTIONS[a.action]})
        as_of = values.get('as_of')
    if a.action == 'list-items':
        query = ' '.join((a.query or '').casefold().split())
        result = [row for row in item_index(a.file) if query in ' '.join(row['content'].casefold().split())]
    elif a.action == 'cut':
        result = spans(a.file, a.format, a.heading)[1]
    elif a.action == 'map':
        result = {i['key']: a.prefix + re.sub(r'[^A-Za-z0-9.]+', '-', i['key']).strip('-') for i in spans(a.file, a.format, a.heading)[1]}
    elif a.action == 'inspect':
        result = inspect(a.file, a.format, a.heading)
    elif a.action == 'quote-check':
        with _open_read(a.db) as db:
            result = quote_check(a.file, db, json.loads(a.map.read_text()), a.format, a.heading, as_of, a.document)
        result['options'] = options
    elif a.action == 'support':
        with _open_read(a.db) as db:
            result = support(a.file, db, json.loads(a.map.read_text()), a.format, a.heading, values['min_words'],
                             values['min_share'], as_of, a.document)
        result['options'] = options
    elif a.action == 'terms':
        extra = dict(max_words=a.max_words, names=a.names)
        if a.db:
            with _open_read(a.db) as db:
                result = terms(a.file, a.format, values['min_count'], db, a.language, a.heading, a.document, **extra)
        else:
            result = terms(a.file, a.format, values['min_count'], None, a.language, a.heading, **extra)
        coverage = dict(**extra, min_count=values['min_count'], japanese_max_characters=6,
                        statistical_offset_limit_per_term=None, exhaustive=False)
        print(json.dumps(dict(options=options, scope=coverage)), file=sys.stderr)
        if a.document:
            result = candidates(result, a.document, json.loads(a.map.read_text()) if a.map else None)
    else:
        candidate_terms = json.loads(a.terms.read_text()) if a.terms else ()
        stop_forms = json.loads(a.stop_forms.read_text()) if a.stop_forms else ()
        resolutions = json.loads(a.resolve.read_text()) if a.resolve else None
        with _open_read(a.db) as db:
            result = find(a.file, db, json.loads(a.map.read_text()), a.format, a.heading, a.min_length, a.domain,
                          a.first, a.candidates, candidate_terms, a.language, stop_forms, resolutions, as_of,
                          review=not (a.auto_resolve or a.resolve))
    print(json.dumps(result, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error, re.error, ET.ParseError) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)

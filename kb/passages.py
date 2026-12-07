"""Cut a source representation into passage spans and find lexical forms in the spans.

The output holds offsets, headings and SHA-256 digests. It holds no source text.

Commands (JSON output):
  terms FILE [--format F] [--min-count N] [--db DB]
      List candidate terms of FILE for named entity recognition. Method 'parser': HTML <dfn>, <dt> and <abbr title>
      elements, and RDF/XML labels (rdfs:label, skos:prefLabel, skos:altLabel). Method 'statistical': word
      sequences of 1 to 4 words (one word only with a hyphen) that occur at least N times (default 3), with no
      stop word at either end. With --db, terms that are lexical forms of DB are left out.
      Fields: term, language, method, count.
  overlap FILE --db DB --map MAP [--format F] [--heading REGEX] [--min-words N]
      Own-word check. For each record that cites a mapped passage (meaning definition, passage summary, rule
      condition and action, exception description), give the longest run of words that the record shares with
      the span. Runs of at least N words (default 8) are listed. Words are compared case-folded, without
      punctuation. The output holds record IDs and run lengths only.
  cut FILE [--format F] [--heading REGEX]
      List the spans of FILE. A span starts at a heading and ends before the next heading.
      Fields: ordinal, level, locator (heading text), anchor (HTML id or null), start, end, span_sha256.
  find FILE --db DB --map MAP [--format F] [--heading REGEX] [--min-length N] [--domain D] [--first]
            [--candidates REGEX] [--terms TERMS] [--language L]
      Pattern named entity recognition. Find each lexical form of DB in each span of FILE.
      MAP is a JSON object from span anchor or locator to passage ID. Spans without a passage are skipped.
      The output is a JSON object {"occurrences": [...]} for `ontology.py load`. Offsets are relative to the span.
      A form with exactly one meaning gets that meaning ID. A form with several meanings gets the only meaning
      in domain D, else in the nearest ancestor of D that holds exactly one of them. When no meaning is in D or
      its ancestors, the meaning whose domain is nearest to D in the domain tree (fewest edges) resolves.
      Otherwise (two meanings in one domain, or a tie in distance) the occurrence stays without meaning.
      --first keeps the first occurrence of each form per span. --candidates adds a pattern for candidate terms,
      such as prefixed names; a candidate that is no lexical form of DB becomes an occurrence without meaning
      (language zxx, method pattern). --terms reads the output of `terms`; each term that is no lexical form of DB
      becomes an occurrence without meaning, with the method and language of the term (default --language en).

Formats:
  html      headings h1 to h6 start spans; script and style are skipped
  markdown  lines that start with '#' start spans
  text      lines that match --heading start spans (default: a numbered heading such as '4.3 Title')
  rdf       RDF/XML (.owl, .rdf): one span per top-level resource with rdf:about; locator is the IRI, anchor is
            the local name; the span text is the literal values of the resource
PDF and scanned sources: convert them to text with a declared external tool first (for example pdftotext of
Poppler, and tesseract for a scan), into a local file outside the repository, then use the text format.

Normalized text: one line per block element (HTML line breaks outside <pre> count as spaces), runs of white
space collapsed to one space, empty lines removed.
The span digest is the SHA-256 of the UTF-8 bytes of the normalized span text. Two representations
with the same normalized span text have the same digest, so `ontology.py compare-editions` can compare them.
"""
import argparse
from html.parser import HTMLParser
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET

RDF = '{http://www.w3.org/1999/02/22-rdf-syntax-ns#}'
XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'
LABELS = {'{http://www.w3.org/2000/01/rdf-schema#}label', '{http://www.w3.org/2004/02/skos/core#}prefLabel',
          '{http://www.w3.org/2004/02/skos/core#}altLabel'}
STOP = set("""a an and are as at be been but by can do does each for from has have if in into is it its may must no not
of on one or other shall should so such than that the their then there these this those to two was were what when where
which while who will with within without would we you our also more most only same some any all both between""".split())
WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*")

BLOCK = {'p', 'li', 'tr', 'dt', 'dd', 'br', 'div', 'pre', 'section', 'table', 'ul', 'ol', 'dl', 'blockquote',
         'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'td', 'th', 'caption', 'figcaption'}
HEADINGS = {'h1': 1, 'h2': 2, 'h3': 3, 'h4': 4, 'h5': 5, 'h6': 6}
NUMBERED = r'^(\d+(\.\d+)*\.?)\s+[A-Z]\S*'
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


def normalize_html(source):
    """Return (text, heading marks). A mark has level, anchor and the line number of the heading."""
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


def file_format(path, fmt=None):
    return fmt or {'.html': 'html', '.htm': 'html', '.md': 'markdown', '.owl': 'rdf', '.rdf': 'rdf'}.get(
        Path(path).suffix.lower(), 'text')


def spans(path, fmt=None, heading=None):
    """Spans of a file. The first span (before the first heading) has the locator '(front matter)'."""
    source = Path(path).read_text(encoding='utf-8', errors='replace')
    fmt = file_format(path, fmt)
    if fmt == 'rdf':
        text, marks = normalize_rdf(source)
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
    out = []
    for i, mark in enumerate(bounds):
        start = starts[mark['line']]
        end = starts[bounds[i + 1]['line']] if i + 1 < len(bounds) else len(text)
        if end <= start:
            continue
        span = text[start:end]
        locator = '(front matter)' if mark.get('front') else mark.get('locator') or span.split('\n', 1)[0].lstrip('#').strip()
        out.append(dict(ordinal=len(out), level=mark['level'], locator=locator, anchor=mark['anchor'], start=start,
                        end=end, span_sha256=hashlib.sha256(span.encode()).hexdigest()))
    return text, out


class _Terms(HTMLParser):
    """Collect the text of <dfn>, <dt> and the title of <abbr> elements."""
    TAGS = ('dfn', 'dt')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.buffer, self.found = 0, [], []

    def handle_starttag(self, tag, attrs):
        if tag == 'abbr' and dict(attrs).get('title'):
            self.found.append(dict(attrs)['title'])
        if tag in self.TAGS:
            self.depth += 1
            if self.depth == 1:
                self.buffer = []

    def handle_endtag(self, tag):
        if tag in self.TAGS and self.depth:
            self.depth -= 1
            if not self.depth:
                self.found.append(''.join(self.buffer))

    def handle_data(self, data):
        if self.depth:
            self.buffer.append(data)


def _clean(term):
    return ' '.join(term.split()).strip(' .,:;()[]"\'')


def ngrams(text, min_count=3, longest=4):
    """Word sequences of 1 to `longest` words that occur at least min_count times, case folded.

    A one-word candidate needs a hyphen. No sequence starts or ends with a stop word or crosses a line.
    """
    counts = {}
    for line in text.split('\n'):
        words = WORD.findall(line)
        for size in range(1, longest + 1):
            for i in range(len(words) - size + 1):
                gram = words[i:i + size]
                first, last = gram[0].casefold(), gram[-1].casefold()
                if first in STOP or last in STOP or (size == 1 and '-' not in gram[0]):
                    continue
                if any(len(w) < 2 for w in gram):
                    continue
                key = ' '.join(w.casefold() for w in gram)
                counts[key] = counts.get(key, 0) + 1
    return {k: v for k, v in counts.items() if v >= min_count}


def terms(path, fmt=None, min_count=3, db=None, language='en'):
    """Candidate terms of a file (see the module documentation)."""
    fmt = file_format(path, fmt)
    source = Path(path).read_text(encoding='utf-8', errors='replace')
    found = {}

    def add(term, lang, method, count=1):
        term = _clean(term)
        if len(term) < 2:
            return
        key = (term.casefold(), lang)
        item = found.setdefault(key, dict(term=term, language=lang, method=method, count=0))
        item['count'] += count
        if method == 'parser':
            item['method'] = 'parser'
    if fmt == 'html':
        parser = _Terms()
        parser.feed(source)
        for term in parser.found:
            add(term, language, 'parser')
    if fmt == 'rdf':
        for _, values in _rdf_resources(source):
            for tag, lang, text in values:
                if tag in LABELS:
                    add(text, lang or language, 'parser')
    text = spans(path, fmt)[0]
    for gram, count in ngrams(text, min_count).items():
        add(gram, language, 'statistical', count)
    known = set()
    if db is not None:
        known = {(w.casefold()) for w, in db.execute('SELECT written_form FROM lexical_form')}
    out = [item for item in found.values() if item['term'].casefold() not in known]
    return sorted(out, key=lambda t: (t['method'], -t['count'], t['term'].casefold()))


def _words(text):
    return re.findall(r"[a-z0-9]+(?:['-][a-z0-9]+)*", text.casefold())


def longest_run(a, b):
    """Length of the longest common run of words of the word lists a and b."""
    best, previous = 0, [0] * (len(b) + 1)
    for x in a:
        current = [0] * (len(b) + 1)
        for j, y in enumerate(b, 1):
            if x == y:
                current[j] = previous[j - 1] + 1
                best = max(best, current[j])
        previous = current
    return best


RECORD_TEXTS = (
    ("SELECT 'meaning',meaning_id,definition FROM meaning WHERE passage_id=?"),
    ("SELECT 'passage',passage_id,summary FROM source_passage WHERE passage_id=? AND summary IS NOT NULL"),
    ("SELECT 'rule',rule_id||' v'||version,condition||' '||action FROM inference_rule WHERE passage_id=?"),
    ("SELECT 'exception',rule_id||' v'||version||' #'||position,description FROM rule_exception WHERE passage_id=?"),
)


def overlap(path, db, mapping, fmt=None, heading=None, min_words=8):
    """Records whose text shares a run of at least min_words words with the span of their passage."""
    text, items = spans(path, fmt, heading)
    out = []
    for item in items:
        passage = (mapping.get(item['anchor']) if item['anchor'] else None) or mapping.get(item['locator'])
        if not passage:
            continue
        span = _words(text[item['start']:item['end']])
        grams = {tuple(span[i:i + min_words]) for i in range(len(span) - min_words + 1)}
        for sql in RECORD_TEXTS:
            for kind, record, value in db.execute(sql, (passage,)):
                words = _words(value or '')
                if any(tuple(words[i:i + min_words]) in grams for i in range(len(words) - min_words + 1)):
                    out.append(dict(kind=kind, record=record, passage_id=passage, words=longest_run(words, span)))
    return sorted(out, key=lambda r: (-r['words'], r['record']))


def _forms(db, min_length):
    """Map each casefolded written form to its forms: (written, language, [(meaning_id, domain_id), ...])."""
    index = {}
    for written, language, meaning, domain in db.execute("""SELECT f.written_form,f.language,mf.meaning_id,m.domain_id
            FROM lexical_form f JOIN meaning_form mf USING(form_id) JOIN meaning m USING(meaning_id)
            ORDER BY f.written_form,f.language,mf.meaning_id"""):
        if len(written) < min_length:
            continue
        forms = index.setdefault(written.casefold(), {})
        meanings = forms.setdefault((written, language), [])
        if (meaning, domain) not in meanings:
            meanings.append((meaning, domain))
    return index


def _ancestors(db, domain):
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM domain'))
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
         candidate_terms=(), language='en'):
    """Occurrences of the lexical forms of db in the mapped spans of path.

    domain: domain ID of the passages; it resolves a form with several meanings (see resolve).
    first: keep only the first occurrence of each written form in each span.
    candidates: regular expression of candidate terms; a match that is no known form becomes an
    occurrence without meaning (language 'zxx'), so the closure check lists it.
    candidate_terms: output of terms(); a term that is no known form becomes an occurrence without meaning,
    with the method and language of the term.
    """
    text, items = spans(path, fmt, heading)
    index = _forms(db, min_length)
    extra = {}
    for item in candidate_terms:
        key = item['term'].casefold()
        if key not in index and len(item['term']) >= min_length:
            extra[key] = (item['term'], item.get('language') or language, item.get('method', 'parser'))
    parents = dict(db.execute('SELECT domain_id,parent_domain_id FROM domain'))
    chain = _chain(parents, domain) if domain else []
    parts = [re.escape(f) for f in sorted(set(index) | set(extra), key=lambda f: (-len(f), f))]
    if candidates:
        parts.append('(?:' + candidates + ')')
    if not parts:
        return dict(occurrences=[])
    pattern = re.compile(r'(?<![\w:/#-])(' + '|'.join(parts) + r')(?![\w-])', re.IGNORECASE)
    out = []
    for item in items:
        passage = mapping.get(item['anchor']) if item['anchor'] else None
        passage = passage or mapping.get(item['locator'])
        if not passage:
            continue
        span = text[item['start']:item['end']]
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
                meaning = resolve(meanings, chain, parents) if meanings else None
                if meaning:
                    record['meaning_id'] = meaning
                out.append(record)
    return dict(occurrences=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('terms', 'cut', 'find', 'overlap'):
        command = sub.add_parser(name)
        command.add_argument('file', type=Path)
        command.add_argument('--format', choices=['html', 'markdown', 'text', 'rdf'])
        command.add_argument('--heading', help='regular expression for a heading line (text and markdown formats)')
        if name == 'terms':
            command.add_argument('--min-count', type=int, default=3)
            command.add_argument('--db', type=Path)
            command.add_argument('--language', default='en')
        if name == 'overlap':
            command.add_argument('--db', type=Path, required=True)
            command.add_argument('--map', type=Path, required=True)
            command.add_argument('--min-words', type=int, default=8)
        if name == 'find':
            command.add_argument('--db', type=Path, required=True)
            command.add_argument('--map', type=Path, required=True)
            command.add_argument('--min-length', type=int, default=3)
            command.add_argument('--domain', help='domain ID of the passages, to resolve forms with several meanings')
            command.add_argument('--first', action='store_true', help='keep the first occurrence of each form per span')
            command.add_argument('--candidates', help='regular expression of candidate terms without a lexical form')
            command.add_argument('--terms', type=Path, help='JSON output of the terms command')
            command.add_argument('--language', default='en', help='language of a candidate term without language')
    a = parser.parse_args()
    if a.action == 'cut':
        result = spans(a.file, a.format, a.heading)[1]
    elif a.action == 'overlap':
        with sqlite3.connect(a.db.resolve().as_uri() + '?mode=ro', uri=True) as db:
            result = overlap(a.file, db, json.loads(a.map.read_text()), a.format, a.heading, a.min_words)
    elif a.action == 'terms':
        if a.db:
            with sqlite3.connect(a.db.resolve().as_uri() + '?mode=ro', uri=True) as db:
                result = terms(a.file, a.format, a.min_count, db, a.language)
        else:
            result = terms(a.file, a.format, a.min_count, None, a.language)
    else:
        candidate_terms = json.loads(a.terms.read_text()) if a.terms else ()
        with sqlite3.connect(a.db.resolve().as_uri() + '?mode=ro', uri=True) as db:
            result = find(a.file, db, json.loads(a.map.read_text()), a.format, a.heading, a.min_length, a.domain,
                          a.first, a.candidates, candidate_terms, a.language)
    print(json.dumps(result, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, sqlite3.Error, re.error, ET.ParseError) as error:
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)

"""Passages of the sources that the extraction step does not cut: text markup, JSON, Turtle, ZIP and legal acts.

Commands (each prints one JSON object):
  convert --source-list FILE... --out DIR [--id ID...] [--skip FILE] [--skip-list FILE] [--work DIR]
      Read each entry of the source lists (JSON Lines: id, path relative to the list file, sha256) and write
      DIR/pages/ID.jsonl. --id limits the entries. --skip names a JSON object {ID: reason}: these sources get no file.
      --skip-list writes every skipped source and every skipped ZIP member with the reason. --work is the parent of the
      extraction directories of ZIP files (required for a ZIP file).
  act ID DOCLING --out DIR
      Cut the DoclingDocument file DOCLING of an EU legal act and write DIR/pages/ID.jsonl.
  cite RECORDS PAGES --out FILE [--assign FILE] [--done FILE]
      Rewrite the passage of each meaning, form, fact and rule of a load file to a passage of PAGES, and leave out each
      passage row that PAGES does not hold. --assign names a
      JSON object {key: passage_id}; the key is a meaning_id, a rule_id or "SUBJECT PREDICATE OBJECT". The command
      writes FILE (and the empty file --done) only when it finds a passage for each record.
  queue PAGES_DIR --out DIR --records DIR [--id ID...] [--max-sources N] [--max-chars N]
      Write DIR/NNNN.json: lists of source IDs for the readers. A source with RECORDS/ID.done gets no place. A source
      above --max-chars gets its own list.

Line of a pages file: passage_id, section_id (sec:ID), ordinal, locator, text, sha256 (SHA-256 of the UTF-8 text).

Formats:
  .rst .Rmd .md .asc .adoc .org   one passage per heading; the text is the unchanged source text from the heading to the
            next heading; the locator is the heading path with ' > '. Text before the first heading has the locator
            '(front matter)'; the command leaves it out when it holds only metadata. A repeated path gets ' #2', ' #3'.
  .json     an entity answer (key entities with labels, descriptions, aliases, sitelinks): one passage per entity and
            key, one line per language. Any other JSON: one passage per string of at least 8 words. The locator is the
            JSON Pointer (RFC 6901). The claims of an entity answer hold identifiers and no text; they give no passage.
  .ttl      one passage per subject with a text or a typed link. The passage ID and the locator FILE:LINE follow the rule
            of kb/rdfimport.py (records), and the ordinal is 0 as there, so both imports name one row. A subject that
            has only untyped page links gives no passage. A redirect gives a line in the passage of its target.
  .zip      the command lists the members first and refuses the file when a member has an absolute path, a '..' part, a
            link, a repeated name or encryption, or when the total size passes the limit. It extracts into a new empty
            directory and converts each member with text. A PDF member gives one passage per page with the locator
            'MEMBER, PDF physical page N'.
  legal act one passage per article (art-003), group of 10 recitals (rec-010, the last recital of the group), chapter
            heading (chp-03, chp-03-sec-01) and annex (annex-01; numbered headings of an annex: annex-01-sec-01; its
            appendix: annex-01-app-01), with the title (title-001) and the signatures and notes (notes-001). Ordinals
            start at 1001. The passages together hold the full text of the act.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
from urllib.parse import unquote
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

FRONT = '(front matter)'
MARKUP = {'.rst': 'rst', '.rmd': 'markdown', '.md': 'markdown', '.asc': 'asciidoc', '.adoc': 'asciidoc', '.org': 'org'}
MIN_WORDS = 8
MAX_ZIP_BYTES = 1 << 30
RECITALS = 10
FIRST_ACT_ORDINAL = 1001
TEXT_PREDICATES = ('label', 'abstract', 'comment', 'description')
# Page administration of an encyclopedia extract: no statement about the subject.
UNTYPED = {'wikiPageWikiLink', 'wikiPageExternalLink', 'wikiPageUsesTemplate', 'wikiPageRedirects', 'wikiPageID',
           'wikiPageRevisionID', 'wikiPageLength', 'wikiPageDisambiguates', 'wasDerivedFrom', 'isPrimaryTopicOf',
           'primaryTopic', 'depiction', 'thumbnail', 'bot', 'fixAttempted', 'dupe', 'auto', 'date', 'd'}


class SourceError(Exception):
    """The source cannot give passages. The text names the reason."""


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def passage(source_id, suffix, ordinal, locator, text, passage_id=None):
    return dict(passage_id=passage_id or f'psg:{source_id}:{suffix}', section_id='sec:' + source_id, ordinal=ordinal,
                locator=locator, text=text, sha256=digest(text))


def numbered(source_id, parts):
    """parts: (locator, text) in source order."""
    return [passage(source_id, f'{n:04d}', n, locator, text) for n, (locator, text) in enumerate(parts, 1)]


# ---------------------------------------------------------------- text markup

def _markdown_headings(lines):
    fence, start = None, 0
    if lines and lines[0].strip() == '---':
        start = next((i + 1 for i, line in enumerate(lines[1:], 1) if line.strip() in ('---', '...')), 0)
    for i in range(start, len(lines)):
        mark = re.match(r' {0,3}(`{3,}|~{3,})(.*)$', lines[i])
        if mark:
            if fence is None:
                fence = mark.group(1)
            elif mark.group(1).startswith(fence) and not mark.group(2).strip():
                fence = None
            continue
        match = fence is None and re.match(r'(#{1,6})\s+(.*?)\s*#*\s*$', lines[i])
        if match:
            title = re.sub(r'\s*\{[^{}]*\}$', '', match.group(2))
            yield i, len(match.group(1)), title


def _asciidoc_headings(lines):
    block = None
    for i, line in enumerate(lines):
        if re.fullmatch(r'(-{4,}|\.{4,}|/{4,}|\+{4,})\s*', line):
            block = line.strip() if block is None else None if line.strip() == block else block
            continue
        match = block is None and re.match(r'(={1,6})\s+(\S.*?)\s*$', line)
        if match:
            yield i, len(match.group(1)), match.group(2)


def _org_headings(lines):
    block = None
    for i, line in enumerate(lines):
        begin = re.match(r'\s*#\+(begin|end)_(\w+)', line, re.I)
        if begin:
            block = begin.group(2).lower() if begin.group(1).lower() == 'begin' else None
            continue
        match = block is None and re.match(r'(\*+)\s+(\S.*?)\s*$', line)
        if match:
            yield i, len(match.group(1)), re.sub(r'\s+:[\w@:]+:$', '', match.group(2))


def _rst_headings(lines):
    """A title with an underline, and with an optional overline. The order of the styles gives the levels."""
    styles, i = [], 0
    adornment = re.compile(r'([!-/:-@[-`{-~])\1+\s*$')
    while i < len(lines) - 1:
        title, under = lines[i], lines[i + 1]
        over = i > 0 and bool(adornment.match(lines[i - 1])) and lines[i - 1].rstrip() == under.rstrip()
        if (adornment.match(under) and title.strip() and not adornment.match(title)
                and (over or (not title[0].isspace() and (i == 0 or not lines[i - 1].strip())))
                and len(under.rstrip()) >= len(title.strip())):
            style = (under[0], over)
            if style not in styles:
                styles.append(style)
            yield i - 1 if over else i, styles.index(style) + 1, title.strip()
            i += 2
            continue
        i += 1


HEADING_READERS = dict(rst=_rst_headings, markdown=_markdown_headings, asciidoc=_asciidoc_headings, org=_org_headings)


def _only_metadata(text, kind):
    """True when the text before the first heading holds no sentence of the source."""
    if kind == 'markdown':
        text = re.sub(r'\A---\n.*?\n(---|\.\.\.)\s*(\n|\Z)', '', text, flags=re.S)
        text = re.sub(r'^(`{3,})\{[^\n]*\n.*?^\1[ \t]*$', '', text, flags=re.S | re.M)
        text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    elif kind == 'rst':
        if re.search(r'^\.\. (?:note|warning|important|tip|caution|admonition|code-block|math)::', text, re.M | re.I):
            return False
        text = re.sub(r'^\.\. [^\n]*(\n([ \t]+[^\n]*|[ \t]*))*', '', text, flags=re.M)
    elif kind == 'asciidoc':
        text = re.sub(r'^(\[.*\]|:[\w-]+:.*|//.*)$', '', text, flags=re.M)
    else:
        text = re.sub(r'^#\+?.*$', '', text, flags=re.M)
    return not text.strip()


def markup_parts(text, kind):
    lines = text.replace('\r\n', '\n').split('\n')
    marks = list(HEADING_READERS[kind](lines))
    parts, path, seen = [], [], defaultdict(int)
    front = '\n'.join(lines[:marks[0][0] if marks else len(lines)]).strip('\n')
    if front.strip() and not _only_metadata(front, kind):
        parts.append((FRONT, front))
    for n, (line, level, title) in enumerate(marks):
        path = [item for item in path if item[0] < level] + [(level, title)]
        end = marks[n + 1][0] if n + 1 < len(marks) else len(lines)
        locator = ' > '.join(item[1] for item in path)
        seen[locator] += 1
        if seen[locator] > 1:
            locator += f' #{seen[locator]}'
        parts.append((locator, '\n'.join(lines[line:end]).strip('\n')))
    return parts


# ---------------------------------------------------------------- JSON

def pointer(*parts):
    return ''.join('/' + str(part).replace('~', '~0').replace('/', '~1') for part in parts)


def _strings(value, path=()):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, path + (index,))
    elif isinstance(value, str) and len(value.split()) >= MIN_WORDS:
        yield pointer(*path), value


def _entity_parts(entities):
    for name, entity in entities.items():
        for key, word in (('labels', 'label'), ('descriptions', 'description')):
            rows = [f"{word} ({item['language']}): {item['value']}" for _, item in sorted((entity.get(key) or {}).items())]
            if rows:
                yield pointer('entities', name, key), '\n'.join(rows)
        rows = [f"alias ({item['language']}): {item['value']}" for _, items in sorted((entity.get('aliases') or {}).items())
                for item in items]
        if rows:
            yield pointer('entities', name, 'aliases'), '\n'.join(rows)
        rows = [f"page title ({site}): {item['title']}" for site, item in sorted((entity.get('sitelinks') or {}).items())]
        if rows:
            yield pointer('entities', name, 'sitelinks'), '\n'.join(rows)


def json_parts(text):
    data = json.loads(text)
    entities = data.get('entities') if isinstance(data, dict) else None
    if isinstance(entities, dict) and entities and all(isinstance(e, dict) and 'labels' in e for e in entities.values()):
        return list(_entity_parts(entities))
    return list(_strings(data))


# ---------------------------------------------------------------- Turtle

def _local(iri):
    return re.split(r'[/#]', str(iri).rstrip('/'))[-1]


def _name(node, compact):
    """A readable name of a node: the local name of an IRI of a resource, else the prefixed name, else the text."""
    from rdflib import URIRef
    if not isinstance(node, URIRef):
        return ' '.join(str(node).split())
    match = re.fullmatch(r'https?://(?:([a-z-]+)\.)?dbpedia\.org/(?:resource|page)/(.+)', str(node))
    if match:
        name = unquote(match.group(2)).replace('_', ' ')
        return f'{name} ({match.group(1)})' if match.group(1) else name
    return unquote(compact(str(node)))


def turtle_passages(source_id, path):
    from rdflib import Graph, Literal, URIRef
    import rdfimport
    from relational import identity
    path = Path(path)
    graph = Graph().parse(str(path), format='turtle')
    lines = rdfimport.turtle_lines(path, graph)
    prefixes = {prefix: str(iri) for prefix, iri in graph.namespaces() if prefix}

    def compact(iri):
        return rdfimport.compact(iri, prefixes)

    section = 'sec:' + source_id
    redirects = defaultdict(set)
    for subject, predicate, target in graph:
        if _local(predicate) == 'wikiPageRedirects':
            redirects[target].add(subject)
    out, counts = [], defaultdict(int)
    for subject in sorted({s for s in graph.subjects() if isinstance(s, URIRef)}, key=lambda s: (lines.get(str(s)) or 0, str(s))):
        texts, links = defaultdict(set), defaultdict(set)
        for predicate, value in graph.predicate_objects(subject):
            local = _local(predicate)
            if local in TEXT_PREDICATES and isinstance(value, Literal):
                texts[local].add((value.language or 'und', ' '.join(str(value).split())))
            elif local not in UNTYPED:
                links[compact(str(predicate))].add(_name(value, compact))
        if not texts and not links and not redirects[subject]:
            counts['redirect' if any(subject in names for names in redirects.values()) else 'untyped_links_only'] += 1
            continue
        rows = [f'subject: {_name(subject, compact)}', f'IRI: {subject}']
        for local in TEXT_PREDICATES:
            rows += [f'{local} ({language}): {text}' for language, text in sorted(texts[local])]
        rows += ['redirect from: ' + name for name in sorted(_name(s, compact) for s in redirects[subject])]
        for predicate, values in sorted(links.items()):
            rows += [f'{predicate}: {value}' for value in sorted(values)]
        line = lines.get(str(subject))
        locator = rdfimport.locator(path.name, line)
        if line is None:
            locator += f'#{subject}'
        out.append(passage(source_id, None, 0, locator, '\n'.join(rows), identity('psg', section, locator)))
    return out, dict(counts)


# ---------------------------------------------------------------- ZIP

def check_members(infos, limit=MAX_ZIP_BYTES):
    seen, total = set(), 0
    for info in infos:
        name = info.filename.replace('\\', '/')
        path = PurePosixPath(name)
        mode = info.external_attr >> 16
        if not name or path.is_absolute() or re.match(r'[A-Za-z]:', name):
            raise SourceError(f'ZIP member with an absolute path: {info.filename!r}')
        if '..' in path.parts:
            raise SourceError(f"ZIP member with a '..' part: {info.filename!r}")
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise SourceError(f'ZIP member is a link or a special file: {info.filename!r}')
        if info.flag_bits & 1:
            raise SourceError(f'ZIP member with encryption: {info.filename!r}')
        if name.casefold() in seen:
            raise SourceError(f'repeated ZIP member: {info.filename!r}')
        seen.add(name.casefold())
        total += info.file_size
    if total > limit:
        raise SourceError(f'ZIP members hold {total} bytes, the limit is {limit}')


def extract_zip(path, work, label):
    """Extract into a new empty directory below work. Returns the directory and the member names."""
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        check_members(infos)
        Path(work).mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=f'zip-{label}-', dir=work))
        archive.extractall(folder)
    return folder, [info.filename for info in infos if not info.is_dir()]


def pdf_parts(path):
    """(page number, text) of each page with text, and the numbers of the pages without text."""
    import pypdfium2
    parts, empty = [], []
    document = pypdfium2.PdfDocument(str(path))
    try:
        for index in range(len(document)):
            page = document[index]
            view = page.get_textpage()
            text = view.get_text_bounded().replace('\r\n', '\n').replace('\ufffe', '-').strip()
            view.close()
            page.close()
            if text:
                parts.append((index + 1, text))
            else:
                empty.append(index + 1)
    finally:
        document.close()
    return parts, empty


def _natural(name):
    return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', name)]


def zip_parts(path, work, label):
    folder, names = extract_zip(path, work, label)
    parts, skipped, members = [], [], []
    for name in sorted(names, key=_natural):
        file, suffix = folder / name, Path(name).suffix.lower()
        try:
            if suffix == '.pdf':
                pages, empty = pdf_parts(file)
                found = [(f'{name}, PDF physical page {number}', text) for number, text in pages]
                members.append(dict(member=name, passages=len(found), pages_without_text=empty))
            elif suffix in MARKUP or suffix in ('.json', '.txt'):
                found = [(f'{name}, {locator}', text) for locator, text in file_parts(file)]
                members.append(dict(member=name, passages=len(found)))
            else:
                raise SourceError(f'no reader for the suffix {suffix or "(none)"}')
            if not found:
                raise SourceError('no text')
            parts += found
        except Exception as error:  # one unreadable member stops no other member
            skipped.append(dict(member=name, reason=str(error) or repr(error)))
    return parts, dict(directory=str(folder), members=members, skipped_members=skipped)


# ---------------------------------------------------------------- one source

def file_parts(path):
    path = Path(path)
    suffix, text = path.suffix.lower(), path.read_text(encoding='utf-8-sig')
    if suffix in MARKUP:
        return markup_parts(text, MARKUP[suffix])
    if suffix == '.json':
        return json_parts(text)
    return [(FRONT, text)] if text.strip() else []


def convert(source_id, path, work=None):
    """Passages of one source file and the details of the conversion."""
    suffix = Path(path).suffix.lower()
    if suffix == '.ttl':
        found, details = turtle_passages(source_id, path)
    elif suffix == '.zip':
        if work is None:
            raise SourceError('a ZIP file needs --work')
        parts, details = zip_parts(path, work, source_id)
        found = numbered(source_id, parts)
    elif suffix in MARKUP or suffix in ('.json', '.txt'):
        found, details = numbered(source_id, file_parts(path)), {}
    else:
        raise SourceError(f'no reader for the suffix {suffix or "(none)"}')
    if not found:
        raise SourceError('the file holds no text passage')
    return found, details


def _replace(path, text):
    """Write a file in one step: a reader never sees a part of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    with os.fdopen(handle, 'w', encoding='utf-8') as file:
        file.write(text)
    os.chmod(name, 0o644)
    os.replace(name, path)


def write_pages(out, source_id, found):
    ids = [p['passage_id'] for p in found]
    if len(set(ids)) != len(ids):
        raise SourceError('two passages have one ID')
    path = Path(out) / 'pages' / (source_id + '.jsonl')
    _replace(path, ''.join(json.dumps(p, ensure_ascii=False) + '\n' for p in found))
    return path


def read_pages(path):
    # Not splitlines(): JSON text can hold U+2028 without an escape.
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').split('\n') if line.strip()]


def source_entries(lists, ids=None):
    entries = {}
    for name in lists:
        name = Path(name)
        for line in name.read_text(encoding='utf-8').split('\n'):
            if line.strip():
                entry = json.loads(line)
                if ids is None or entry['id'] in ids:
                    entries.setdefault(entry['id'], dict(entry, file=name.resolve().parent / entry['path']))
    return entries


def convert_all(lists, out, ids=None, skip=None, work=None):
    entries, skip = source_entries(lists, ids), skip or {}
    result = dict(converted=[], skipped=[], errors=[], absent=sorted(set(ids or []) - set(entries)))
    for source_id, entry in sorted(entries.items()):
        if source_id in skip:
            result['skipped'].append(dict(source_id=source_id, reason=skip[source_id]))
            continue
        try:
            data = entry['file'].read_bytes()
            if entry.get('sha256') and hashlib.sha256(data).hexdigest() != entry['sha256']:
                raise SourceError('the digest of the file differs from the source list')
            found, details = convert(source_id, entry['file'], work)
            write_pages(out, source_id, found)
        except Exception as error:  # one wrong source stops no other source
            result['errors'].append(dict(source_id=source_id, error=f'{type(error).__name__}: {error}'))
            continue
        result['converted'].append(dict(source_id=source_id, format=entry['file'].suffix, passages=len(found),
                                        characters=sum(len(p['text']) for p in found), **details))
        for member in details.get('skipped_members', []):
            result['skipped'].append(dict(source_id=source_id, **member))
    return result


# ---------------------------------------------------------------- legal acts

def roman(text):
    values = dict(I=1, V=5, X=10, L=50, C=100)
    numbers = [values[c] for c in text]
    return sum(-n if n < following else n for n, following in zip(numbers, numbers[1:] + [0]))


def _title(lines, i):
    return lines[i + 1].strip() if i + 1 < len(lines) else ''


def act_passages(source_id, text):
    """Cut the text of an act. A heading counts only when its number follows the number before it, so a heading in a
    quoted amendment or in a correlation table cuts nothing."""
    lines = text.split('\n')
    cuts = [(0, 'title-001', 'Title and preamble')]
    state, recital, group, article, chapter, section, annex, point = 'title', 0, 0, 0, 0, 0, 0, 0
    recitals = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if state == 'title' and line == 'Whereas:':
            state = 'recitals'
            continue
        if state == 'recitals':
            match = re.match(r'\((\d+)\) \| ', line)
            if match and int(match.group(1)) == recital + 1:
                recital += 1
                recitals.append((i, recital))
                continue
        if state in ('title', 'recitals') and re.match(r'(HAVE|HAS) (ADOPTED|DECIDED)\b', line):
            state = 'body'
            continue
        if state == 'body':
            match = re.fullmatch(r'(?:Article (\d+)|Sole Article)', line)
            if match and int(match.group(1) or 1) == article + 1:
                article += 1
                cuts.append((i, f'art-{article:03d}', line))
                continue
            match = re.fullmatch(r'CHAPTER ([IVXLC]+)', line)
            if match and roman(match.group(1)) == chapter + 1:
                chapter, section = chapter + 1, 0
                cuts.append((i, f'chp-{chapter:02d}', f'Chapter {match.group(1)}'))
                chapter_name = match.group(1)
                continue
            match = re.fullmatch(r'SECTION (\d+)', line, re.I)
            if match and chapter and int(match.group(1)) == section + 1:
                section += 1
                cuts.append((i, f'chp-{chapter:02d}-sec-{section:02d}', f'Chapter {chapter_name}, Section {section}'))
                continue
            if re.match(r'Done at \w', line) and article:
                state = 'end'
                cuts.append((i, 'notes-001', 'Signatures and notes'))
                continue
        if state in ('end', 'annex'):
            match = re.fullmatch(r'ANNEX(?: ([IVXLC]+))?', line)
            if match and (roman(match.group(1)) if match.group(1) else 1) == annex + 1:
                state, annex, point = 'annex', annex + 1, 0
                annex_name = 'Annex ' + match.group(1) if match.group(1) else 'Annex'
                cuts.append((i, f'annex-{annex:02d}', annex_name))
                continue
        if state == 'annex':
            # A numbered heading: a short line without a table cell.
            match = re.fullmatch(r'(\d+)\. ([^|]{3,80}[^|;:,])', line)
            if match and int(match.group(1)) == point + 1:
                point += 1
                cuts.append((i, f'annex-{annex:02d}-sec-{point:02d}', f'{annex_name}, {line}'))
            elif line == 'Appendix':
                cuts.append((i, f'annex-{annex:02d}-app-01', f'{annex_name}, Appendix'))
    if not article:
        raise SourceError('the text holds no article heading')
    for start in range(0, len(recitals), RECITALS):
        block = recitals[start:start + RECITALS]
        first, last = block[0][1], block[-1][1]
        cuts.append((block[0][0], f'rec-{last:03d}', f'Recitals {first} to {last}' if first < last else f'Recital {first}'))
    cuts.sort()
    out = []
    for n, (start, suffix, locator) in enumerate(cuts):
        end = cuts[n + 1][0] if n + 1 < len(cuts) else len(lines)
        out.append(passage(source_id, suffix, FIRST_ACT_ORDINAL + n, locator, '\n'.join(lines[start:end]).strip('\n')))
    return out


def act_text(docling):
    import passages
    text, _ = passages.spans(str(docling), 'docling')
    return text


# ---------------------------------------------------------------- records

def _flat(text):
    return ' '.join(text.split())


def _holds(text, form):
    return re.search(r'(?<!\w)' + re.escape(_flat(form)) + r'(?!\w)', text, re.I) is not None


def cite(data, pages, assign=None):
    """Move each record of a load file to the passage that supports it. Returns the new data, the checks and the
    records without a passage."""
    assign, texts = assign or {}, {p['passage_id']: _flat(p['text']) for p in pages}
    data = json.loads(json.dumps(data))
    forms, home, open_records, checks = defaultdict(list), {}, [], defaultdict(int)
    unknown = sorted(set(assign.values()) - set(texts))
    if unknown:
        raise SourceError(f'--assign names passages that the pages file does not hold: {unknown}')
    used = set()

    def assigned(key):
        if key in assign:
            used.add(key)
        return assign.get(key)

    entity_of = {m['meaning_id']: m['entity_id'] for m in data.get('meanings', [])}
    for form in data.get('forms', []):
        forms[entity_of.get(form['meaning_id'])].append(form['written_form'])
    for meaning in data.get('meanings', []):
        wanted, target = _flat(meaning.get('definition') or ''), assigned(meaning['meaning_id'])
        found = [pid for pid, text in texts.items() if wanted and wanted in text]
        if wanted and (target or (found[0] if found else None)) in found:
            meaning['passage_id'] = target or found[0]
            checks['definitions_in_passage'] += 1
            checks['definitions_in_several_passages'] += len(found) > 1 and not target
        elif not wanted and target:
            meaning['passage_id'] = target
            checks['meanings_without_definition'] += 1
        else:
            open_records.append(dict(record=meaning['meaning_id'], reason='no passage holds the definition'))
            continue
        home[meaning['entity_id']] = meaning['passage_id']
    for form in data.get('forms', []):
        if form.get('passage_id'):
            form['passage_id'] = home.get(entity_of.get(form['meaning_id']), form['passage_id'])
            if form['passage_id'] not in texts:
                open_records.append(dict(record=form['written_form'], reason='no passage for the form'))
    for fact in data.get('facts', []):
        subject, _, target = fact['triple']
        key = ' '.join(fact['triple'])
        chosen = assigned(key)
        if chosen is None and subject in home and any(_holds(texts[home[subject]], f) for f in forms[target]):
            chosen = home[subject]
            checks['facts_by_definition_passage'] += 1
        elif chosen:
            checks['facts_by_assignment'] += 1
        if chosen:
            fact['passage_id'] = chosen
        else:
            open_records.append(dict(record=key, reason='the definition passage of the subject does not name the object'))
    for rule in data.get('rules', []):
        chosen = assigned(rule['rule_id'])
        if chosen:
            rule['passage_id'] = chosen
            checks['rules_by_assignment'] += 1
        else:
            open_records.append(dict(record=rule['rule_id'], reason='no assigned passage'))
    # A passage row of the old cut is no passage of the pages file. No record cites it now.
    kept = [row for row in data.get('passages', []) if row['passage_id'] in texts]
    if len(kept) < len(data.get('passages', [])):
        checks['old_passage_rows_left_out'] = len(data['passages']) - len(kept)
        data['passages'] = kept
    return data, dict(checks), open_records, sorted(set(assign) - used)


# ---------------------------------------------------------------- queue

def queue(pages, records, ids=None, max_sources=8, max_chars=300_000):
    sizes = {}
    for file in sorted(Path(pages).glob('*.jsonl')):
        if (ids is None or file.stem in ids) and not (Path(records) / (file.stem + '.done')).exists():
            sizes[file.stem] = sum(len(p['text']) for p in read_pages(file))
    runs, current, total = [], [], 0
    for source_id, size in sizes.items():
        if not size:
            continue
        if current and (len(current) == max_sources or total + size > max_chars):
            runs.append(current)
            current, total = [], 0
        current.append(source_id)
        total += size
    return runs + ([current] if current else []), sizes


# ---------------------------------------------------------------- command line

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('convert')
    command.add_argument('--source-list', nargs='+', required=True)
    command.add_argument('--out', required=True)
    command.add_argument('--id', nargs='+')
    command.add_argument('--skip')
    command.add_argument('--skip-list')
    command.add_argument('--work')
    command = commands.add_parser('act')
    command.add_argument('source_id')
    command.add_argument('docling')
    command.add_argument('--out', required=True)
    command = commands.add_parser('cite')
    command.add_argument('records')
    command.add_argument('pages')
    command.add_argument('--out', required=True)
    command.add_argument('--assign')
    command.add_argument('--done')
    command = commands.add_parser('queue')
    command.add_argument('pages')
    command.add_argument('--out', required=True)
    command.add_argument('--records', required=True)
    command.add_argument('--id', nargs='+')
    command.add_argument('--max-sources', type=int, default=8)
    command.add_argument('--max-chars', type=int, default=300_000)
    args = parser.parse_args(argv)
    failed = False
    if args.command == 'convert':
        skip = json.loads(Path(args.skip).read_text(encoding='utf-8')) if args.skip else None
        result = convert_all(args.source_list, args.out, args.id, skip, args.work)
        if args.skip_list:
            _replace(args.skip_list, json.dumps(result['skipped'], ensure_ascii=False, indent=1) + '\n')
        failed = bool(result['errors'] or result['absent'])
    elif args.command == 'act':
        found = act_passages(args.source_id, act_text(args.docling))
        result = dict(source_id=args.source_id, file=str(write_pages(args.out, args.source_id, found)), passages=len(found),
                      locators=[p['locator'] for p in found])
    elif args.command == 'cite':
        assign = json.loads(Path(args.assign).read_text(encoding='utf-8')) if args.assign else None
        data, checks, open_records, unused = cite(json.loads(Path(args.records).read_text(encoding='utf-8')),
                                                  read_pages(args.pages), assign)
        result = dict(checks=checks, open=open_records, unused_assignments=unused)
        failed = bool(open_records)
        if not failed:
            _replace(args.out, json.dumps(data, ensure_ascii=False, indent=1) + '\n')
            if args.done:
                _replace(args.done, '')
    else:
        runs, sizes = queue(args.pages, args.records, args.id, args.max_sources, args.max_chars)
        for number, run in enumerate(runs):
            _replace(Path(args.out) / f'{number:04d}.json', json.dumps(run, indent=1) + '\n')
        result = dict(runs=[dict(file=f'{n:04d}.json', sources=len(run), characters=sum(sizes[s] for s in run))
                            for n, run in enumerate(runs)])
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())

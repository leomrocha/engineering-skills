"""Read literal LaTeX and BibTeX-generated bibliography entries without executing TeX.

This is a lexical inventory. It neither expands macros nor follows inputs, images or links.
Each item points into the supplied file. The source remains authoritative for typesetting.
"""
from bisect import bisect_right
import hashlib
from pathlib import Path
import re


TOKEN = re.compile(
    r'\\begin\{(?P<env>(?:equation|align|gather|multline|eqnarray|displaymath|math|verbatim|lstlisting)\*?)\}'
    r'|\\verb(?![A-Za-z])\*?(?P<verb>[^\s])'
    r'|(?P<delimiter>\$\$?|\\[\[\]()])'
    r'|\\(?P<command>(?:sub)*section|chapter|title|(?:[pt]|auto|text|par)?cite[pt]?|includegraphics|'
    r'bibitem|bibliography|input|include|write|openin|openout|read|newcommand|renewcommand|def)(?![A-Za-z])'
    r'|(?P<escape>\\.)|(?P<comment>%[^\n]*)')
CLOSE = {'$': '$', '$$': '$$', r'\[': r'\]', r'\(': r'\)'}
ARGUMENT = re.compile(r'\*?\s*(?:\[[^\]\n]*\]\s*)*\{')
BIB_END = re.compile(r'(?m)^[ \t]*\\(?:bibitem\b|end\{thebibliography\})')
UNEXPANDED = {'input', 'include', 'write', 'openin', 'openout', 'read', 'newcommand', 'renewcommand', 'def'}


def _argument_end(text, start):
    """Match nested groups without treating escaped braces as delimiters."""
    depth = 1
    for m in re.compile(r'\\.|%[^\n]*|[{}]').finditer(text, start):
        if m[0] == '{':
            depth += 1
        elif m[0] == '}':
            depth -= 1
            if depth == 0:
                return m.end()
    return None


def extract(path, source_id, digest):
    """Return a Docling document and original file coordinates for review."""
    from docling_core.types.doc import DocItemLabel, DoclingDocument
    from docling_core.types.doc.document import BaseMeta, DocumentOrigin, FloatingMeta

    path = Path(path)
    fmt = path.suffix.lower().lstrip('.')
    if fmt not in {'tex', 'bbl'}:
        raise ValueError('expected .tex or .bbl')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('TeX source digest changed')
    doc = DoclingDocument(name=source_id, origin=DocumentOrigin(
        mimetype='text/plain',
        binary_hash=int(digest[:16], 16), filename=path.name))
    items, gaps = [], []
    result = dict(format=fmt, items=items, gaps=gaps)
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        gaps.append(f'byte {exc.start}: source requires encoding review')
        return doc, result
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    starts = [0] + [m.end() for m in re.finditer('\n', text)]

    def emit(kind, start, end, **fields):
        value = text[start:end]
        start += len(value) - len(value.lstrip())
        value = value.strip()
        if not value:
            return
        first = bisect_right(starts, start)
        last = bisect_right(starts, start + len(value) - 1)
        locator = f'line {first}' if first == last else f'lines {first}–{last}'
        if start != starts[first - 1]:
            locator += f', column {start - starts[first - 1] + 1}'
        if kind == 'heading':
            node = doc.add_heading(text=value)
        else:
            label = {'equation': DocItemLabel.FORMULA, 'bibliography': DocItemLabel.REFERENCE,
                     'code': DocItemLabel.CODE}.get(kind, DocItemLabel.TEXT)
            node = doc.add_text(label=label, text=value)
        metadata = {'source__locator': locator, 'source__kind': kind}
        metadata.update({'source__' + key: field for key, field in fields.items()})
        node.meta = (FloatingMeta if kind == 'code' else BaseMeta).model_validate(metadata)
        items.append(dict(kind=kind, locator=locator, node=node.self_ref, text=value, **fields))

    def gap(offset, reason):
        gaps.append(f'line {bisect_right(starts, offset)}: {reason}')

    cursor = pending = 0
    while match := TOKEN.search(text, cursor):
        start, cursor = match.span()
        if match['escape']:
            continue
        emit('text', pending, start)
        if match['comment']:
            pending = cursor
            continue
        command, delimiter, env = match['command'], match['delimiter'], match['env']
        fields = {}
        if match['verb']:
            kind = 'code'
            stop = text.find('\n', cursor)
            stop = stop if stop >= 0 else len(text)
            end = text.find(match['verb'], cursor, stop)
            if end < 0:
                gap(start, 'unclosed verbatim command')
                cursor = stop
            else:
                cursor = end + 1
        elif env or delimiter:
            closing = '\\end{' + env + '}' if env else CLOSE.get(delimiter)
            kind = 'code' if env and env.rstrip('*') in {'verbatim', 'lstlisting'} else 'equation'
            end = None
            if closing:
                if env:
                    # A comment can contain an apparent closing command.
                    pattern = re.compile(re.escape(closing) + r'|\\.|%[^\n]*')
                    for part in pattern.finditer(text, cursor):
                        if part[0] == closing:
                            end = part.end()
                            break
                else:
                    for part in TOKEN.finditer(text, cursor):
                        if part['delimiter'] == closing:
                            end = part.end()
                            break
                        if part['env'] or part['delimiter']:
                            break
            if end is None:
                gap(start, 'unmatched delimiter ' + match[0])
                kind = 'text'
            else:
                cursor = end
        elif command in UNEXPANDED:
            gap(start, 'no expansion of ' + match[0])
            cursor = text.find('\n', cursor)
            if cursor < 0:
                cursor = len(text)
            kind = 'code'
        else:
            arg = ARGUMENT.match(text, cursor)
            end = _argument_end(text, arg.end()) if arg else None
            if end is None:
                gap(start, 'missing or malformed argument for ' + match[0])
                kind = 'text'
            else:
                value = text[arg.end():end - 1]
                cursor = end
                if command == 'includegraphics':
                    kind = 'figure'
                    fields['asset'] = value
                elif command == 'bibitem':
                    kind = 'bibliography'
                    fields['citation_key'] = value
                    boundary = BIB_END.search(text, cursor)
                    cursor = boundary.start() if boundary else len(text)
                elif command == 'bibliography':
                    kind = 'bibliography_reference'
                    fields['bibliography'] = value
                elif 'cite' in command:
                    kind = 'citation'
                    fields['citation_keys'] = [key.strip() for key in value.split(',')]
                else:
                    kind = 'heading'
        if kind not in {'text', 'code'}:
            for nested in TOKEN.finditer(text, match.end(), cursor):
                if nested['command'] or nested['env'] or (nested['delimiter'] and kind != 'equation'):
                    gap(nested.start(), 'review nested syntax in ' + kind)
                    break
        emit(kind, start, cursor, **fields)
        pending = cursor
    emit('text', pending, len(text))
    if not items:
        gaps.append('no source text')
    return doc, result

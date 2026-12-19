"""Original source coordinates and optional reviewed passages for one source batch.

The inventory preserves the source representation beside Docling. A location key
identifies a candidate, not an assertion that the two representations agree.
"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

import passages

SUFFIXES = {'.md', '.htm', '.html', '.tex', '.bbl'}


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _normalized(text):
    return ' '.join(text.split())


def _html(path):
    from bs4 import BeautifulSoup
    source = path.read_text(encoding='utf-8', errors='replace')
    tree = BeautifulSoup(source, 'html.parser')
    ids = Counter(node.get('id') for node in tree.find_all(id=True))
    text, spans = passages.spans(path, 'html')
    items, gaps = [], []
    interfaces = {'dialog', 'form', 'nav', 'footer'}
    surrounding = set()
    heading_id = None
    for tag in tree.find_all(interfaces | set(passages.HEADINGS)):
        if tag.name in interfaces:
            if heading_id:
                surrounding.add(heading_id)
        else:
            section = tag.find_parent('section', id=True)
            heading_id = tag.get('id') or (section.get('id') if section else None)
    for span in spans:
        anchor = span['anchor']
        body = text[span['start']:span['end']]
        loc = '#' + anchor if anchor else f"unanchored span {span['ordinal']}"
        entry = dict(kind='section', locator=loc, anchor=anchor, text=body,
                     heading=body.split('\n', 1)[0], direct_key=span['key'])
        node = tree.find(id=anchor) if anchor else None
        if not anchor or ids[anchor] != 1:
            entry['unresolved'] = 'missing or repeated HTML anchor'
        elif node.find_parent(interfaces) or node.name in interfaces or anchor in surrounding:
            entry['unresolved'] = 'site interface'
        items.append(entry)
    for node in tree.find_all('p', id=True):
        anchor = node['id']
        paragraph = dict(kind='paragraph', locator='#' + anchor, anchor=anchor,
                         text=node.get_text(' ', strip=True))
        if not anchor or ids[anchor] != 1:
            paragraph['unresolved'] = 'missing or repeated HTML anchor'
        elif node.find_parent(interfaces):
            paragraph['unresolved'] = 'site interface'
        items.append(paragraph)
    for node in tree.find_all(['math', 'figure', 'img']):
        if node.name == 'img' and node.find_parent('figure'):
            continue
        anchor = node.get('id')
        loc = '#' + anchor if anchor and ids[anchor] == 1 else f"line {node.sourceline}"
        if node.name == 'math':
            tex = node.find('annotation', encoding='application/x-tex')
            formula = node.get('alttext') or (tex.get_text() if tex else str(node))
            entry = dict(kind='equation', locator=loc, text=formula, anchor=anchor)
            if node.find_parent(interfaces):
                entry['unresolved'] = 'site interface'
            items.append(entry)
        else:
            images = node.find_all('img') if node.name == 'figure' else [node]
            caption = node.find('figcaption')
            for image in images or [node]:
                entry = dict(kind='figure' if node.name == 'figure' else 'image',
                             locator=loc, anchor=anchor, asset=image.get('src'),
                             asset_id=image.get('id'), text=caption.get_text(' ', strip=True)
                             if caption else image.get('alt', ''))
                if node.find_parent(['dialog', 'form', 'nav', 'header', 'footer']):
                    entry['unresolved'] = 'site interface'
                items.append(entry)
    return dict(format='html', items=items, gaps=gaps)


def _line(first, last):
    return f'line {first}' if first == last else f'lines {first}-{last}'


def _markdown(path):
    from markdown_it import MarkdownIt
    source = path.read_text(encoding='utf-8-sig', errors='replace')
    lines = source.split('\n')
    tokens = MarkdownIt('commonmark').enable('table').parse(source)
    items, gaps = [], []
    headings = [(tok.map[0], tokens[i+1].content) for i, tok in enumerate(tokens) if tok.type == 'heading_open']
    if not headings or headings[0][0]:
        headings.insert(0, (0, ''))
    for i, (start, title) in enumerate(headings):
        stop = headings[i+1][0] if i+1 < len(headings) else len(lines)
        while stop > start and not lines[stop-1].strip():
            stop -= 1
        if stop > start:
            items.append(dict(kind='section', locator=_line(start+1, stop), heading=title,
                              text='\n'.join(lines[start:stop])))
    table = row = None
    cell_offsets = []
    for tok in tokens:
        if tok.type == 'table_open':
            first, last = tok.map
            table = dict(kind='table', locator=_line(first+1, last), text='\n'.join(lines[first:last]))
            items.append(table)
            row_index = 0
        elif tok.type == 'table_close':
            table = None
        elif tok.type == 'tr_open':
            row_index += 1
            column = 0
            first, last = tok.map
            source_row = lines[first]
            ends = [i for i, char in enumerate(source_row)
                    if char == '|' and (i == 0 or source_row[i-1] != '\\')]
            boundaries = [-1, *ends, len(source_row)]
            cell_offsets = [(a + 1, b) for a, b in zip(boundaries, boundaries[1:])]
            if source_row.lstrip().startswith('|'):
                cell_offsets.pop(0)
            if ends and ends[-1] == len(source_row.rstrip()) - 1:
                cell_offsets.pop()
            row = dict(kind='row', table=table['locator'], row=row_index, locator=_line(first+1, last),
                       text='\n'.join(lines[first:last]))
            items.append(row)
        elif tok.type == 'tr_close':
            row = None
        elif tok.type == 'inline':
            line = row['locator'] if row else _line(tok.map[0]+1, tok.map[1])
            if row:
                column += 1
                items.append(dict(kind='cell', table=table['locator'], row=row_index, column=column,
                                  locator=f'{line}, column {column}', text=tok.content,
                                  line_charspan=cell_offsets[column-1] if column <= len(cell_offsets) else None))
            for child in tok.children or []:
                if child.type == 'image':
                    items.append(dict(kind='figure', locator=line, asset=child.attrGet('src'), text=child.content))
                elif child.type == 'html_inline' and re.search(r'<img\b', child.content, re.I):
                    gaps.append(f'{line}: inline HTML image requires review')
        elif tok.type == 'html_block' and re.search(r'<img\b', tok.content, re.I):
            gaps.append(f'line {tok.map[0]+1}: HTML image requires review')
    return dict(format='markdown', items=items, gaps=gaps)


def _link_tables(items, doc, gaps):
    """Match by dimensions and cell values. Do not equate unrelated tables by order."""
    tables = [item for item in items if item['kind'] == 'table']
    cells = defaultdict(dict)
    for item in items:
        if item['kind'] == 'cell':
            cells[item['table']][item['row'], item['column']] = _normalized(item['text'].replace(chr(96), ''))
    matches = {}
    for table in tables:
        candidates = []
        for candidate in doc.get('tables', []):
            grid = candidate['data']['table_cells']
            values = {(cell['start_row_offset_idx']+1, cell['start_col_offset_idx']+1):
                      _normalized(cell['text']) for cell in grid}
            if values and values == cells[table['locator']]:
                candidates.append(candidate['self_ref'])
        if len(candidates) == 1:
            matches[table['locator']] = candidates[0]
    counts = Counter(matches.values())
    for item in items:
        if item['kind'] in {'table', 'row', 'cell'}:
            node = matches.get(item.get('table', item['locator']))
            if node and counts[node] == 1:
                item['node'] = node
            elif item['kind'] == 'table':
                gaps.append(f"{item['locator']}: no unique Docling table match")
    for table in doc.get('tables', []):
        if counts[table['self_ref']] != 1:
            gaps.append(f"{table['self_ref']}: no unique original table match")


def _link_sections(items, doc, gaps):
    headings = defaultdict(list)
    for node in doc.get('texts', []):
        if node['label'] in {'section_header', 'title'} and node.get('content_layer') != 'furniture':
            headings[_normalized(node['text'])].append(node['self_ref'])
    counts = Counter(_normalized(item['heading']) for item in items if item['kind'] == 'section')
    for item in items:
        if item['kind'] == 'section':
            heading = _normalized(item['heading'])
            if heading and counts[heading] == 1 and len(headings[heading]) == 1:
                item['node'] = headings[heading][0]
            else:
                gaps.append(f"{item['locator']}: no unique Docling heading match")


def _asset_status(path, asset):
    if not asset:
        return 'missing asset reference'
    try:
        uri = urlsplit(asset)
        relative = Path(unquote(uri.path))
        if uri.scheme or uri.netloc or relative.is_absolute() or '..' in relative.parts:
            return 'external asset requires review'
        candidate = path.parent / relative
        if candidate.resolve().is_relative_to(path.parent.resolve()) and candidate.is_file():
            return 'available'
    except (OSError, ValueError, RuntimeError):
        pass
    return 'asset unavailable'


def inventory(path, source_id, digest, document):
    """Keep provenance independent of any database, import order or local checkout path."""
    path = Path(path)
    if path.suffix.lower() in {'.tex', '.bbl'}:
        import tex_source
        _, result = tex_source.extract(path, source_id, digest)
    elif path.suffix.lower() == '.md':
        result = _markdown(path)
        _link_tables(result['items'], document, result['gaps'])
    elif path.suffix.lower() in {'.html', '.htm'}:
        result = _html(path)
    else:
        raise ValueError('unsupported original source locations format')
    if result['format'] in {'html', 'markdown'}:
        _link_sections(result['items'], document, result['gaps'])
    result.update(source_id=source_id, source_sha256=digest, file=path.name)
    seen = set()
    for item in result['items']:
        if re.search(r'data:[^\s,]*,', item['text'], re.I):
            item['text'] = '[inline data omitted]'
            item['unresolved'] = 'inline data requires review'
        if item['kind'] in {'figure', 'image'}:
            asset = item.get('asset')
            if asset and asset.lower().startswith('data:'):
                item['asset'] = None
                item['unresolved'] = 'inline image requires review'
            item['asset_status'] = _asset_status(path, item.get('asset'))
            if item['asset_status'] != 'available':
                result['gaps'].append(f"{item['locator']}: {item['asset_status']}")
        identity = [result['format'], item['kind'], item['locator'], item.get('asset'), item.get('text')]
        item['key'] = _digest(json.dumps(identity, ensure_ascii=False))[:24]
        item['passage_id'] = f"psg:{source_id}:original-{item['key']}"
        if item['key'] in seen:
            item['unresolved'] = 'duplicate source identity'
        seen.add(item['key'])
        if item.get('unresolved'):
            result['gaps'].append(f"{item['locator']}: {item['unresolved']}")
    return result


def attach_spans(data, record):
    """Keep the original derivative identity. Link only matching Docling nodes."""
    nodes = defaultdict(list)
    for item in data['items']:
        if item.get('node'):
            nodes[item['node']].append(item)
    for span in record['spans']:
        matches = nodes[span['anchor']]
        if len(matches) == 1 and not matches[0].get('unresolved'):
            match = matches[0]
            span['original_locator'] = match['locator']
            span['original_key'] = match['key']
            match['docling_passage_id'] = span['passage_id']
        else:
            span['original_locator'] = None
            data['gaps'].append(f"{span['key']}: original locator unavailable")


def reviewed_passages(data, selection):
    """Convert explicit selections only. Preserve existing Docling identities and ordinals."""
    keys = selection.get('location_keys')
    if (set(selection) != {'source_sha256', 'location_keys'} or selection['source_sha256'] != data['source_sha256']
            or not isinstance(keys, list) or not keys or not all(isinstance(key, str) for key in keys)
            or len(keys) != len(set(keys))):
        raise ValueError('source locations require the original source digest and distinct reviewed location_keys')
    index = {item['key']: item for item in data['items']}
    rows = []
    for key in keys:
        item = index.get(key)
        if not item or item.get('unresolved'):
            raise ValueError(f'unknown or unresolved original location {key}')
        summary = item['text']
        if item.get('asset'):
            summary += '\n' + item['asset']
        rows.append(dict(passage_id=item['passage_id'], ordinal=int(key[:15], 16),
                         section_id=f"sec:{data['source_id']}", locator=f"{data['format']} {item['locator']}",
                         summary=summary, span_sha256=_digest(summary)))
    return rows

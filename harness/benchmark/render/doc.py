"""Page content as blocks, with a writer for Markdown, for the HTML source of the Jekyll site and for one local HTML file.

Each writer reads the same blocks, so a Markdown report and its site page show the same values. Every text is data:
each writer escapes it. Only a Link, a Code and a Chart carry markup.
"""
from dataclasses import dataclass
import html
import re


@dataclass
class Link:
    text: str
    page: str = ''      # key of a page of the same run
    anchor: str = ''
    url: str = ''       # external address
    file: str = ''      # file of the same page set, for example a data file
    site: str = ''      # site path, for example /benchmarks/


@dataclass
class Code:
    text: str


class Page:
    def __init__(self, key, title):
        self.key, self.title, self.blocks = key, title, []

    def heading(self, text, level=2, anchor=''):
        self.blocks.append(('heading', level, anchor, text))

    def text(self, *parts):
        self.blocks.append(('text', parts))

    def quote(self, text):
        self.blocks.append(('quote', text))

    def items(self, rows):
        """One list. A row is one part or a sequence of parts."""
        rows = [row if isinstance(row, (list, tuple)) else (row,) for row in rows]
        if rows:
            self.blocks.append(('items', rows))

    def table(self, caption, columns, rows, empty='No row.'):
        rows = [list(row) for row in rows]
        if rows:
            self.blocks.append(('table', caption, list(columns), rows))
        else:
            self.text(f'{caption}: {empty}')

    def command(self, text):
        self.blocks.append(('command', text))

    def chart(self, name, alt):
        self.blocks.append(('chart', name, alt))


def show(value):
    """Text of one value. None is a missing value and never becomes 0."""
    if value is None:
        return 'not available'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))      # a count or a size keeps each digit
        return f'{value:.4g}'
    if isinstance(value, (list, tuple)):
        return ', '.join(map(show, value)) if value else 'none'
    if isinstance(value, dict):
        return '; '.join(f'{key}: {show(item)}' for key, item in value.items()) if value else 'none'
    return str(value)


def clean(value):
    """One line without control characters. XML and HTML refuse these characters."""
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', '\ufffd', show(value))


def escape(value):
    """HTML text. Braces become entities, so Liquid never reads data as a tag."""
    return html.escape(clean(value), quote=True).replace('{', '&#123;').replace('}', '&#125;')


def markdown_text(value):
    text = ' '.join(clean(value).split('\n'))
    text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return re.sub(r'([\\`*\[\]|])', r'\\\1', text)


def anchored(anchor):
    return re.sub(r'[^a-z0-9_.-]+', '-', anchor.lower())


# Markdown

def markdown(page, files):
    """files: page key to file name, relative to the run directory."""
    here = files[page.key]
    up = '../' * here.count('/')

    def part(value):
        if isinstance(value, Code):
            return f'`{clean(value.text).replace("`", chr(39)).replace("|", chr(92) + "|")}`'
        if not isinstance(value, Link):
            return markdown_text(value)
        anchor = f'#{anchored(value.anchor)}' if value.anchor else ''
        if value.url:
            target = value.url.replace(' ', '%20').replace('(', '%28').replace(')', '%29')
        elif value.page:
            if value.page not in files:
                return markdown_text(value.text)
            target = up + files[value.page] + anchor
        elif value.file:
            target = up + value.file
        else:                       # a site page has no file in a run directory
            return markdown_text(value.text)
        return f'[{markdown_text(value.text)}]({target})'

    def cell(value):
        return ' '.join(part(item) for item in value) if isinstance(value, list) else part(value)

    lines = []
    for block in page.blocks:
        kind = block[0]
        if kind == 'heading':
            _, level, anchor, text = block
            if anchor:
                lines.append(f'<a id="{anchored(anchor)}"></a>\n')
            lines.append('#' * level + ' ' + markdown_text(text))
        elif kind == 'text':
            lines.append(''.join(map(part, block[1])))
        elif kind == 'quote':
            lines.append('> ' + markdown_text(block[1]))
        elif kind == 'items':
            lines.append('\n'.join('- ' + ''.join(map(part, row)) for row in block[1]))
        elif kind == 'table':
            _, caption, columns, rows = block
            lines.append('\n'.join([f'**{markdown_text(caption)}**', '',
                                    '| ' + ' | '.join(map(markdown_text, columns)) + ' |', '|' + '---|' * len(columns),
                                    *('| ' + ' | '.join(map(cell, row)) + ' |' for row in rows)]))
        elif kind == 'command':
            lines.append(f'```sh\n{block[1]}\n```')
        elif kind == 'chart':
            lines.append(f'![{markdown_text(block[2])}]({up}charts/{block[1]})')
    return '\n\n'.join(lines) + '\n'


# HTML source of Jekyll

def relative(path):
    return "{{ '" + path + "' | relative_url }}"


def html_blocks(page, address, site, names, image, navigation=()):
    """HTML of the blocks of one page. address: path of a file of the page set to a link. site: site path to a link, or None.
    names: page key to path. image: (name, alternative text) to the markup of a chart."""
    def part(value):
        if isinstance(value, Code):
            return f'<code>{escape(value.text)}</code>'
        if not isinstance(value, Link):
            return f'<bdi>{escape(value)}</bdi>'
        anchor = f'#{anchored(value.anchor)}' if value.anchor else ''
        if value.url:
            if not re.match(r'https?://', value.url):
                return f'<bdi>{escape(value.text)}</bdi>'
            target = escape(value.url)
        elif value.page:
            if value.page not in names:
                return f'<bdi>{escape(value.text)}</bdi>'
            target = address(names[value.page]) + anchor
        elif value.file:
            target = address(value.file)
        elif site is None:          # a local page has no site
            return f'<bdi>{escape(value.text)}</bdi>'
        else:
            target = site(value.site) + anchor
        return f'<a href="{target}"><bdi>{escape(value.text)}</bdi></a>'

    def cell(value):
        return ' '.join(part(item) for item in value) if isinstance(value, list) else part(value)

    out = []
    if navigation:
        out.append('<p class="pages">' + ' · '.join(map(part, navigation)) + '</p>')
    for block in page.blocks:
        kind = block[0]
        if kind == 'heading':
            _, level, anchor, text = block
            ident = f' id="{anchored(anchor)}"' if anchor else ''
            out.append(f'<h{level}{ident}><bdi>{escape(text)}</bdi></h{level}>')
        elif kind == 'text':
            out.append('<p>' + ''.join(map(part, block[1])) + '</p>')
        elif kind == 'quote':
            out.append(f'<blockquote><p>{escape(block[1])}</p></blockquote>')
        elif kind == 'items':
            out.append('<ul>\n' + '\n'.join('<li>' + ''.join(map(part, row)) + '</li>' for row in block[1]) + '\n</ul>')
        elif kind == 'table':
            _, caption, columns, rows = block
            head = ''.join(f'<th scope="col">{escape(name)}</th>' for name in columns)
            body = '\n'.join('<tr>' + ''.join(f'<td>{cell(value)}</td>' for value in row) + '</tr>' for row in rows)
            out.append(f'<div class="table" role="region" tabindex="0" aria-label="{escape(caption)}">\n<table>\n'
                       f'<caption>{escape(caption)}</caption>\n<thead><tr>{head}</tr></thead>\n<tbody>\n{body}\n'
                       '</tbody>\n</table>\n</div>')
        elif kind == 'command':
            out.append(f'<pre tabindex="0"><code>{escape(block[1])}</code></pre>')
        elif kind == 'chart':
            out.append(image(block[1], block[2]))
    return '\n'.join(out) + '\n'


def source(page, permalink, base, names, navigation=()):
    """Front matter and HTML. base: site path of the page set. names: page key to path below base."""
    def address(path):
        return relative(base + path)

    def image(name, text):
        target = address(f'charts/{name}')
        return f'<p><a href="{target}"><img src="{target}" alt="{escape(text)}"></a></p>'

    body = html_blocks(page, address, relative, names, image, navigation)
    title = ' '.join(clean(page.title).split()).replace('\\', '\\\\').replace('"', '\\"').replace('{', '(').replace('}', ')')
    return f'---\nlayout: default\ntitle: "{title}"\npermalink: {permalink}\n---\n' + body


# One local HTML file

STYLE = ('body{font-family:sans-serif;margin:1rem auto;max-width:75rem;padding:0 1rem;color:#111;background:#fff}'
         'table{border-collapse:collapse}caption{text-align:left;font-weight:bold}'
         'th,td{border:1px solid #888;padding:.25rem .5rem;text-align:left;vertical-align:top}.table{overflow-x:auto}'
         'svg{max-width:100%;height:auto}')


def local_html(pages, drawings):
    """One HTML document that needs no network and no other file. drawings: name of a chart block to its SVG text."""
    numbers = {name: number for number, name in enumerate(drawings, 1)}

    def image(name, text):
        if name not in drawings:
            return f'<p>{escape(text)}: not available</p>'
        drawing = drawings[name]
        for ident in ('t', 'd', 'hatch'):       # an ID names one element of the document
            drawing = drawing.replace(f' id="{ident}"', f' id="{ident}-{numbers[name]}"')
        drawing = drawing.replace(' aria-labelledby="t d"', ' aria-labelledby="t-{0} d-{0}"'.format(numbers[name]))
        return f'<div>{drawing.replace("url(#hatch)", f"url(#hatch-{numbers[name]})")}</div>'

    names = {page.key: '#' + anchored(f'page-{page.key}') for page in pages}
    body = ''.join(f'<section id="{names[page.key][1:]}">\n'
                   + html_blocks(page, lambda path: escape(path), None, names, image) + '</section>\n' for page in pages)
    return ('<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{escape(pages[0].title)}</title>\n<style>{STYLE}</style>\n</head>\n<body>\n{body}</body>\n</html>\n')

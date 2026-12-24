"""SVG charts in plain Python. Every chart carries a title, a description with its values and direct labels.

A bar starts at 0 and the axis is linear. A value never depends on color: each bar has its number, a baseline bar has
a hatch and the word "baseline", and a missing value has its reason as text.
"""
import textwrap

from .doc import clean, escape, show

WIDTH, BAR, LINE = 400, 250, 16
ISOLATE, END = '\u2068', '\u2069'      # a right-to-left label keeps its own direction


def wrap(text):
    """Every line of a long label. Nothing is cut."""
    return textwrap.wrap(clean(text), 54, break_long_words=True, break_on_hyphens=True) or ['']


class Drawing:
    def __init__(self):
        self.y, self.parts = 8, []

    def text(self, value, x=8, bold=False, size=12):
        for line in wrap(value):
            self.y += LINE
            weight = ' font-weight="bold"' if bold else ''
            self.parts.append(f'<text x="{x}" y="{self.y}" font-size="{size}"{weight}>{ISOLATE}{escape(line)}{END}</text>')

    def add(self, markup):
        self.parts.append(markup)

    def svg(self, title, description):
        height = self.y + 12
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}" '
                f'role="img" aria-labelledby="t d" font-family="sans-serif" fill="#111111">\n'
                f'<title id="t">{escape(title)}</title>\n<desc id="d">{escape(description)}</desc>\n'
                '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                '<rect width="6" height="6" fill="#ffffff"/><rect width="3" height="6" fill="#333333"/></pattern></defs>\n'
                f'<rect width="{WIDTH}" height="{height}" fill="#ffffff"/>\n' + '\n'.join(self.parts) + '\n</svg>\n')


def scale(values):
    """Linear scale that holds 0. Return (low, high, position function)."""
    low, high = min([0, *values]), max([0, *values])
    span = (high - low) or 1
    return low, high, lambda value: 8 + BAR * (value - low) / span


def axis(drawing, low, high, position, unit, top):
    bottom = drawing.y + 4
    drawing.add(f'<line x1="{position(0):.1f}" y1="{top}" x2="{position(0):.1f}" y2="{bottom}" stroke="#111111"/>')
    drawing.add(f'<line x1="8" y1="{bottom}" x2="{8 + BAR}" y2="{bottom}" stroke="#111111"/>')
    drawing.y = bottom
    drawing.text(f'Linear axis from {show(low)} to {show(high)} {unit}', size=11)


def better(direction):
    return {'lower': 'lower is better', 'higher': 'higher is better'}.get(direction, 'no preferred direction')


def bars(title, panels):
    """panels: dict(title, unit, direction, rows=[dict(label, value, note, baseline)]). Return (svg, description)."""
    drawing, words = Drawing(), []
    drawing.text(title, bold=True, size=13)
    for panel in panels:
        drawing.y += 8
        heading = f'{panel["title"]} ({panel["unit"]}), {better(panel["direction"])}'
        drawing.text(heading, bold=True)
        numbers = [row['value'] for row in panel['rows'] if row['value'] is not None]
        low, high, position = scale(numbers)
        top = drawing.y + 2
        for row in panel['rows']:
            label = row['label'] + (' (baseline)' if row.get('baseline') else '')
            drawing.text(label)
            value, note = row['value'], row.get('note', '')
            if value is None:
                drawing.text(f'not available: {note}' if note else 'not available', x=16)
                words.append(f'{heading}: {label}: not available')
                continue
            start, end = sorted((position(0), position(value)))
            fill = 'url(#hatch)' if row.get('baseline') else '#1f5f8b'
            drawing.add(f'<rect x="{start:.1f}" y="{drawing.y + 4}" width="{end - start:.1f}" height="11" fill="{fill}" '
                        'stroke="#111111"/>')
            drawing.y += LINE
            amount = f'{show(value)} {panel["unit"]}' + (f', {note}' if note else '')
            drawing.text(amount, x=16, size=11)
            words.append(f'{heading}: {label}: {amount}')
        if numbers:
            axis(drawing, low, high, position, panel['unit'], top)
        else:
            drawing.text('No value, so no axis', size=11)
    description = '; '.join(words)
    return drawing.svg(title, description), description


def strips(title, unit, direction, rows):
    """Distribution: each value is one mark. rows: dict(label, values=[(number, lower_bound)], median)."""
    drawing, words = Drawing(), []
    drawing.text(title, bold=True, size=13)
    drawing.text(f'{unit}, {better(direction)}. A circle is one attempt, a line is the median, a triangle is a lower bound '
                 'after a timeout.', size=11)
    low, high, position = scale([value for row in rows for value, _ in row['values']])
    top = drawing.y + 2
    for row in rows:
        drawing.text(row['label'])
        middle = drawing.y + 9
        for value, bound in row['values']:
            x = position(value)
            drawing.add(f'<path d="M{x - 4:.1f} {middle - 5}l9 5l-9 5z" fill="#111111"/>' if bound else
                        f'<circle cx="{x:.1f}" cy="{middle}" r="3" fill="none" stroke="#1f5f8b" stroke-width="1.5"/>')
        x = position(row['median'])
        drawing.add(f'<line x1="{x:.1f}" y1="{middle - 8}" x2="{x:.1f}" y2="{middle + 8}" stroke="#111111" stroke-width="2"/>')
        drawing.y += 20
        numbers = [value for value, _ in row['values']]
        summary = (f'{len(numbers)} values, minimum {show(min(numbers))}, median {show(row["median"])}, '
                   f'maximum {show(max(numbers))} {unit}')
        drawing.text(summary, x=16, size=11)
        words.append(f'{row["label"]}: {summary}')
    axis(drawing, low, high, position, unit, top)
    description = '; '.join(words)
    return drawing.svg(title, description), description

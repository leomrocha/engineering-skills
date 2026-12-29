"""Read-only catalog projections, common BM25 reranking of direct matches, joined ranks and the quantities of a text."""
import functools
import math
import re
import unicodedata

from file_cache import list_rows, list_total, ordered_rows
from units import exact

# These fixed projections also drive the zero-term catalog browser. Never accept SQL
# fragments from a client. Full records still come from the catalog's exact readers.
PROJECTIONS = {
    'resource': ('resource_revision', 'resource_id,revision,title,goal,scope,kind',
                 'title COLLATE NOCASE,resource_id,revision'),
    'statement': ('source_statement','statement_id,NULL,statement_text','statement_id'),
    'passage': ('src_source_passage','passage_id,NULL,summary,locator','passage_id'),
    'fact': ('kb_fact','fact_id,NULL,subject,predicate,object','subject,predicate,object,fact_id'),
    'media': ('media_reference','media_reference_id,revision,title,media_type,language,provider,record_id',
              'title COLLATE NOCASE,provider,record_id,revision'),
}
KEYED = ('statement','passage','fact')      # the order of these kinds is a unique key of stored columns
FIELDS = ('title','goal','scope','summary','statement_text','subject','predicate','object',
          'content','wikitext','label','locator','description','abstract')


def joined_points(lists, base):
    """The points of each key from (weight, ordered keys) lists: the sum of weight / (base + place). The first place is 0.

    The lists can have scores of different scales, because only the places count. A key counts once in each list.
    """
    points = {}
    for weight, keys in lists:
        seen = set()
        for place, key in enumerate(keys):
            if key not in seen:
                seen.add(key)
                points[key] = points.get(key, 0) + weight / (base + place)
    return points


def joined_lists(lists):
    """Each key of ordered lists one time, by its first place in one of them. An equal place gives the key of the earlier list first.

    The lists are the orders of two stores of one knowledge base. The sum of joined_points would put each record that both stores hold
    before the first record of one store."""
    lists, found = [list(keys) for keys in lists], {}
    for place in range(max(map(len, lists), default=0)):
        for keys in lists:
            if place < len(keys):
                found.setdefault(keys[place])
    return list(found)


class StorePair:
    """The rankings of the file and of the server collection of one alias as one ranking for the page of catalog_search.search_bounded."""

    def __init__(self, alias, part, first, second):
        self.names, self.rankings = (alias, part), (first, second)
        rows = [ranking.final for ranking in self.rankings]
        self.row = {row[4]: (row, name) for name, own in reversed(list(zip(self.names, rows))) for row in own}
        leading = joined_lists([[row[4] for row in own[:ranking.first]] for own, ranking in zip(rows, self.rankings)])
        order = dict.fromkeys([*leading, *joined_lists([[row[4] for row in own] for own in rows])])
        self.final, self.first = [self.row[key][0] for key in order], len(leading)
        held = [{row[4] for row in ranking.order} for ranking in self.rankings]
        self.exact = not any(ranking.beyond for ranking in self.rankings)      # else a record of both stores can count two times
        self.total = sum(map(len, self.rankings)) - len(held[0] & held[1])

    def __len__(self):
        return self.total

    def holder(self, key):
        """The alias of the store whose record the page shows: the file for a record of both."""
        return self.row[key][1]


def sentence_points(texts, base=20):
    """The points of each key for a task with several sentences.

    texts holds the lists of joined_points for the whole task, then for each sentence. A key keeps the points of its best
    text plus half of its points for the whole task. docs/kb-vector-search.md gives the measurement of the base.
    """
    parts = [joined_points(lists, base) for lists in texts]
    return {key: max(part.get(key, 0) for part in parts) + .5 * parts[0].get(key, 0)
            for key in dict.fromkeys(key for part in parts for key in part)}


PREFIXES = {'P': 'peta', 'T': 'tera', 'G': 'giga', 'M': 'mega', 'k': 'kilo', 'h': 'hecto', 'd': 'deci', 'c': 'centi',
            'm': 'milli', 'μ': 'micro', 'n': 'nano', 'p': 'pico', 'f': 'femto', '': ''}
# Symbol, full name and prefixes of each unit. '-' is the symbol without a prefix. A symbol with two meanings has both names.
UNIT_ROWS = """
m metre - k d c m μ n|g gram - k m μ n p|s second - m μ n p f|A ampere - M k m μ n p|K kelvin - m|mol mole - k m μ n p
cd candela -|Hz hertz - m k M G T|N newton - k M m μ|Pa pascal - h k M G m|J joule - k M G m μ|W watt - k M G T m μ n
V volt - k M m μ n|C coulomb_or_degree_Celsius -|C coulomb m μ n p|F farad_or_degree_Fahrenheit -|F farad m μ n p f
Ω ohm - k M G m μ|S siemens - k m μ n p|Wb weber - m|T tesla - m μ n|H henry - m μ n|lm lumen -|lx lux -|Bq becquerel - k M G
Gy gray - m c μ|Sv sievert - m μ|L litre - m d c μ n|eV electronvolt - k M G m|bar bar - m|bit bit - k M G T
b bit_or_base k M G T|B byte - k M G T P|Wh watt_hour - k M G T m|VA volt_ampere - k M|var var - k M|M molar m μ n p
Ah ampere_hour - m k|rad radian - m|cal calorie - k|bps bit_per_second - k M G T|Bps byte_per_second - k M G T
N·m newton_metre - k M m|N·mm newton_millimetre -|min minute -|h hour -|d day -|t tonne -|dB decibel -|dBm decibel_milliwatt -|inch inch -|ft foot -
yd yard -|lb pound -|oz ounce -|psi pound_per_square_inch -|ksi kilopound_per_square_inch -|rpm revolution_per_minute -|atm atmosphere -
mmHg millimetre_of_mercury -|ppm part_per_million -|ppb part_per_billion -|% percent -|‰ per_mille -|° degree -
°C degree_Celsius -|°F degree_Fahrenheit -|KiB kibibyte -|MiB mebibyte -|GiB gibibyte -|TiB tebibyte -
"""
UNIT_NAMES = {(prefix.strip('-') + symbol): PREFIXES[prefix.strip('-')] + name.replace('_', ' ')
              for row in UNIT_ROWS.replace('\n', '|').strip('|').split('|')
              for symbol, name, *prefixes in [row.split()] for prefix in prefixes}
# Other spellings of one symbol. The litre has two symbols, and the letter u stands for the micro sign.
UNIT_ALIASES = {'degC': '°C', 'degF': '°F', 'Cel': '°C', 'inches': 'inch', 'N.m': 'N·m', 'kN.m': 'kN·m', 'N.mm': 'N·mm'}
for _symbol in list(UNIT_NAMES):
    if _symbol.endswith('L'):
        UNIT_ALIASES[_symbol[:-1] + 'l'] = _symbol
    if _symbol.endswith('Ω'):
        UNIT_ALIASES.update({_symbol[:-1] + word: _symbol for word in ('ohm', 'ohms', 'Ohm', 'Ohms')})
    if _symbol.endswith('N·m'):
        UNIT_ALIASES[_symbol[:-3] + 'Nm'] = _symbol
UNIT_ALIASES.update({'u' + _name[1:]: UNIT_ALIASES.get(_name, _name) for _name in [*UNIT_NAMES, *UNIT_ALIASES] if _name[0] == 'μ'})
# Every symbol in one case, for the question "is this a unit in another case?".
FOLDED_UNITS = {}
for _name in [*UNIT_NAMES, *UNIT_ALIASES]:
    FOLDED_UNITS.setdefault(_name.casefold(), set()).add(UNIT_ALIASES.get(_name, _name))
# One key for the spellings of a unit without its case: 'kohm' gives 'kω', and 'uf' gives 'μf'.
FOLDED_ALIASES = {_name.casefold(): _symbol.casefold() for _name, _symbol in UNIT_ALIASES.items()
                  if _name.casefold() != _symbol.casefold() and 'N·m' not in _symbol}

# Scripts that write words without spaces. The unicode61 tokenizer keeps such a run as one token.
UNSPACED = '\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff'
UNSPACED_SCRIPT = re.compile(f'[{UNSPACED}]')
# A letter or a digit before or after a quantity makes it a part of a word. Scripts without spaces are no such letter.
BEFORE, AFTER = rf'(?<![^\W{UNSPACED}])', rf'(?![^\W{UNSPACED}])'
SIGN = r'(?:[+-]|(?:minus|moins)\s{1,3})?'
NUMBER = r"(?:\d{1,3}(?:[ '’,.]\d{3}){1,5}(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)?|[.,]\d+)(?:[eE][+-]?\d{1,3})?"
ATOM = r'(?:[kMm]?N m\b|°\s?[CFcf](?![A-Za-z])|[A-Za-zΩωμ°]{1,12}|[%‰])(?:\^?-?[1-4])?'
QUANTITY = re.compile(
    rf'(?<!\d[.,]){BEFORE}(?P<sign>{SIGN}){BEFORE}(?P<number>{NUMBER})'
    rf'(?:\s?(?:-|~|\.{{2,3}}|\bto\b|à|bis\b)\s?(?P<last>[+-]?{NUMBER}))?'
    rf'(?:\s?(?:±|\+/-)\s?{NUMBER})?[ -]{{0,3}}(?P<unit>{ATOM}(?:\s?[/·⋅*]\s?{ATOM}){{0,3}}){AFTER}', re.I)


class _Characters(dict):
    """Cache per code point for str.translate: the NFKC form. A dash and a minus sign become a hyphen, a decimal digit its
    ASCII digit."""
    def __missing__(self, code):
        value = {0x2010: '-', 0x2011: '-', 0x2012: '-', 0x2013: '-', 0x2014: '-', 0x2212: '-', 0x066b: '.'}.get(code) or ''.join(
            str(unicodedata.decimal(part, part)) for part in unicodedata.normalize('NFKC', chr(code)))
        self[code] = value
        return value


CHARACTERS = _Characters()


def _plain(text):
    """The text with compatible characters. Each character gives one character or more."""
    return text if text.isascii() else text.translate(CHARACTERS)


def _written(text, plain, start, end):
    """The part of the text that gives plain[start:end]."""
    if len(plain) == len(text):
        return text[start:end]
    places = [position for position, char in enumerate(text) for _ in CHARACTERS[ord(char)]]
    return text[places[start]:places[end - 1] + 1]


def unit_key(text):
    """One spelling for each unit symbol, with its case: the two code points of ohm and of micro agree, mΩ and MΩ differ."""
    text = re.sub(r'\s', '', _plain(text))
    parts = re.split(r'([/·⋅*])', text)
    for number, part in enumerate(parts):
        if number % 2:
            parts[number] = '/' if part == '/' else '·'
        else:
            symbol, power = re.fullmatch(r'(.*?)(\^?-?\d*)', part, re.S).groups()
            parts[number] = UNIT_ALIASES.get(symbol, symbol) + power.lstrip('^')
    return ''.join(parts)


@functools.lru_cache(maxsize=4096)
def _fold(key):
    parts = re.split('([/·])', key.casefold().replace('n·m', 'nm'))
    for number in range(0, len(parts), 2):
        symbol, power = re.fullmatch(r'(.*?)(-?\d*)', parts[number], re.S).groups()
        parts[number] = FOLDED_ALIASES.get(symbol, symbol) + power
    return ''.join(parts)


def _atoms(key):
    return [re.fullmatch(r'(.*?)(-?\d*)', part, re.S).groups() for part in re.split('[/·]', key.replace('N·m', 'Nm'))]


SPELLINGS = {}
for _name in [*UNIT_NAMES, *UNIT_ALIASES]:
    SPELLINGS.setdefault(_fold(_name), set()).add(_name)


def unit_spellings(key):
    """For each symbol of a unit key: its spellings in every case and its power."""
    return [(sorted(SPELLINGS.get(_fold(symbol), {symbol})), power) for symbol, power in _atoms(_fold(key))]


def unit_name(key):
    """The full name of a unit key, or None for a symbol that the table does not hold in this case."""
    if key in UNIT_NAMES:
        return UNIT_NAMES[key]
    names = []
    for symbol, power in _atoms(key):
        name = UNIT_NAMES.get(UNIT_ALIASES.get(symbol, symbol))
        if name is None or power not in ('', '2', '3'):
            return None
        names.append({'': '', '2': 'square ', '3': 'cubic '}[power] + name)
    marks = [' per ' if mark == '/' else ' ' for mark in re.findall('[/·]', key.replace('N·m', 'Nm'))]
    return ''.join(part for pair in zip(names, [*marks, '']) for part in pair)


def _known_in_a_case(key):
    return all(symbol.casefold() in FOLDED_UNITS for symbol, _ in _atoms(key))


def _values(written):
    """The exact values that a written number can have. '1,250' is 1.25 or 1250, and '3 200' is 3200 or the number 200."""
    body, exponent = re.fullmatch(r'(.*?)([eE][+-]?\d+)?', re.sub(r'(?i)^(?:minus|moins)\s*', '-', written), re.S).groups()
    sign, body = (body[0] if body[:1] == '-' else ''), body.lstrip('+-')
    marks = re.findall(r'[.,]', body)
    joined = re.sub(r"[ '’]", '', body)
    if len(marks) > 1:
        # The last mark is the decimal mark when it differs from the marks before it.
        head, mark, tail = joined.rpartition(marks[-1])
        texts = [re.sub('[.,]', '', head) + ('.' + tail if mark not in head else tail)]
    else:
        texts = [joined.replace(',', '.')]
        if re.fullmatch(r'\d{1,3},\d{3}', joined):
            texts.append(joined.replace(',', ''))
    if ' ' in body:
        texts.append(body.rsplit(' ', 1)[1].replace(',', '.'))
    return [value for text in texts if len(text) <= 400 and (value := exact(sign + text + (exponent or ''))) is not None]


def _scan(plain, near):
    if near is None:
        yield from QUANTITY.finditer(plain)
        return
    for place in near.finditer(plain):
        for found in QUANTITY.finditer(plain, max(0, place.start() - 40), place.start() + 140):
            if found.start() <= place.start() < found.end():
                yield found
                break


def _read(text, near=None):
    """Yield (written first number with its sign, written last number of a range or None, unit key, text as written).

    near is a pattern without a width that matches before digits. The reader then compares only the quantities that hold a match of it."""
    plain = _plain(text)
    for found in _scan(plain, near):
        key, end = unit_key(found['unit']), found.end()
        while not _known_in_a_case(key) and re.search('[/·]', key):
            # '5 mm/side': the part after the last mark names no unit.
            cut = max(found['unit'].rfind(mark, 0, end - found.start('unit')) for mark in '/·⋅*')
            end = found.start('unit') + len(found['unit'][:cut].rstrip())
            key = unit_key(plain[found.start('unit'):end])
        if _known_in_a_case(key):
            yield found['sign'] + found['number'], found['last'], key, _written(text, plain, found.start(), end)


@functools.lru_cache(maxsize=256)
def _digits(numbers):
    """A pattern for the first digits of the numbers, with or without marks between the digits."""
    whole = {str(abs(int(number[0] if isinstance(number, tuple) else number))) for number in numbers}
    parts = ["[ ,.'’]?".join(digits) + r'(?!\d)' for digits in sorted(whole)]
    # '.5' has no whole part, and '5e3' has other digits than 5000.
    return re.compile(r'(?<!\d)(?=' + '|'.join([*parts, r'[.,]\d', r'\d+(?:[.,]\d+)?e[+-]?\d']) + ')', re.I)


def quantities(text, near=None):
    """Every quantity of a text as (number, unit key, text as written). The number of a range is a pair.

    The number is an exact fraction with its sign. A written number with two readings gives two rows. near: see _read.
    """
    return [(number, key, written) for first, last, key, written in _read(text, near)
            for number in ([(low, high) for low in _values(first) for high in _values(last)] if last else _values(first))]


def annotation_texts(annotations):
    """The quantities of the annotations of a fact, each one as a text."""
    if not isinstance(annotations, dict):
        return []
    rows = [row for name in ('quantities', 'dimensions', 'operating_conditions') for row in annotations.get(name) or ()
            if isinstance(row, dict) and isinstance(row.get('unit'), str)]
    texts = [f"{row['value']} {row['unit']}" for row in rows if type(row.get('value')) in (int, float)]
    texts += ['{} to {} {}'.format(*row['range'], row['unit']) for row in rows
              if isinstance(row.get('range'), list) and len(row['range']) == 2]
    if isinstance(annotations.get('unit'), str):
        texts += [f"{value} {annotations['unit']}" for value in annotations.get('numbers') or () if type(value) in (int, float)]
    return texts


def named_quantities(texts):
    """The quantities of the texts with a known unit: symbol, full name and the text as written, each one once."""
    rows = {}
    for text in texts:
        for _, _, key, written in _read(text):
            if name := unit_name(key):
                rows.setdefault((key, written), dict(symbol=key, name=name, text=written))
    return list(rows.values())


# A symbol without a number counts in a request only when it has a known neighbor in another case, such as mΩ and MΩ.
SYMBOL = re.compile(rf'{BEFORE}[A-Za-zΩωμ·]{{2,6}}{AFTER}')


def asked(term):
    """The quantities of a request: (numbers, unit key). numbers is empty for a unit symbol without a number."""
    rows, rest = {}, _plain(term)
    for number, key, written in quantities(term):
        rows.setdefault((key, written), []).append(number)
        rest = rest.replace(_plain(written), ' ')
    result = [(tuple(numbers), key) for (key, _), numbers in rows.items()]
    for found in SYMBOL.finditer(rest):
        key = unit_key(found[0])
        if key in UNIT_NAMES and len(FOLDED_UNITS[_fold(key)]) > 1:
            result.append(((), key))
    return list(dict.fromkeys(result))


def _described(key):
    return f'{key} ({unit_name(key) or "no known unit in this case"})'


def judge(asked, text):
    """Return the count of the asked quantities that a text holds exactly, and the warnings.

    A warning names each quantity with the asked number and the asked symbol in another case. No unit is converted.
    """
    count, warnings = 0, []
    for numbers, key in asked:
        found = quantities(text, _digits(numbers) if numbers else None)
        same = [(other, written) for number, other, written in found
                if (not numbers or number in numbers) and _fold(other) == _fold(key)]
        if not numbers:
            plain = _plain(text)
            same += [(other, _written(text, plain, *hit.span())) for hit in SYMBOL.finditer(plain)
                     if (other := unit_key(hit[0])) in UNIT_NAMES and _fold(other) == _fold(key)]
        count += any(other == key for other, _ in same)
        others = [(other, written) for other, written in same if other != key]
        for other, written in others if numbers else {other: (other, written) for other, written in reversed(others)}.values():
            warnings.append(f'The record has "{written}" with the unit {_described(other)}. The request has the unit '
                            f'{_described(key)}. ' + ('These are two units.' if unit_name(other) and unit_name(key) else
                                                      'The symbols differ in case. Confirm the unit in the source.'))
    return count, list(dict.fromkeys(warnings))


def explain(item, wanted, texts):
    """Return the count of the exact quantities of a match, and the entries of its match_explanation."""
    count, warnings = judge(wanted, '\n'.join(texts))
    named = named_quantities(texts) if item['kind'] == 'fact' else []
    return count, dict(([('warnings', warnings)] if warnings else []) + ([('quantities', named)] if named else []))


def fragments(term):
    return list(dict.fromkeys(term.casefold().split()))


def rank(matches, term):
    """One direct-hit corpus per query across sources. No per-index score mixing. Exact quantities of the term come first.

    Return {id(match): count of its exact quantities}."""
    parts = fragments(term)
    if not parts or not matches:
        return {}
    lengths, frequencies = [], []
    df = [0] * len(parts)
    wanted, exact_count = asked(term), {}
    for item in matches:
        row = item['record']
        text = ' '.join(str(row[k]) for k in FIELDS if row.get(k))
        if item['kind'] == 'resource':
            text += ' ' + str(row.get('citation', {}).get('statement_text',''))
            text += ' ' + ' '.join(str(v) for k,v in row.get('details', {}).items()
                                   if not k.endswith(('_sha256','_url')))
        text += ' ' + str(item.get('id',''))
        if wanted or item['kind'] == 'fact':
            texts = [text, *annotation_texts(row.get('annotations'))]
            count, notes = explain(item, wanted, texts)
            exact_count[id(item)] = count
            if notes:
                item['match_explanation'] = {**item.get('match_explanation', {}), **notes}
        text = text.casefold()
        lengths.append(max(1,len(re.findall(r'\w+',text))))
        counts = [text.count(part) for part in parts]
        frequencies.append(counts)
        for i,tf in enumerate(counts):
            df[i] += int(tf > 0)
    n = len(matches)
    average = sum(lengths)/n
    idf = [math.log1p((n - hits + .5)/(hits + .5)) for hits in df]
    for item, length, counts in zip(matches,lengths,frequencies):
        norm = 1.2 * (.25 + .75 * length / average)
        item['bm25'] = sum(weight * count * 2.2 / (count + norm)
                           for weight,count in zip(idf,counts))
    matches.sort(key=lambda r: (-exact_count.get(id(r), 0), -r['bm25'],r['kb'],r['kind'],str(r.get('id','')),
                                r.get('revision') or 0))
    return exact_count


def browse(db, alias, kinds, args):
    """Page display fields without hydrating every record and its entire closure."""
    counts = {kind:list_total(db,f'SELECT count(*) FROM {table}',())
              for kind,(table,_,_) in PROJECTIONS.items() if kind in kinds}
    kind = args.get('kind') or next((k for k,v in counts.items() if v), None)
    start = args.get('offset',0)
    if not 0 <= start < 2**63:
        raise ValueError('Expected a nonnegative page offset')
    result = dict(kb=alias, counts=counts, kind=kind, offset=start, rows=[])
    if not kind:
        return result
    if kind not in counts:
        raise ValueError('Record type unavailable')
    table,fields,order = PROJECTIONS[kind]
    if kind == 'resource':
        order = 'EXISTS (SELECT 1 FROM resource_link l WHERE l.resource_id=resource_revision.resource_id AND l.revision=resource_revision.revision) DESC,'+order
    fields = fields.split(',')
    select = f"SELECT {','.join(fields)} FROM {table}"
    if kind in KEYED:
        key = order.split(',')
        places = [fields.index(name) for name in key]
        rows = list_rows(db,select,f' FROM {table}',key,limit=30,offset=start,place=lambda row:[row[place] for place in places])
    else:
        key = ('resource_id','revision') if kind == 'resource' else ('media_reference_id',)
        rows = ordered_rows(db,','.join(f'{table}.{name}' if name != 'NULL' else name for name in fields),table,
                            [f'{table}.{name}' for name in key],order,limit=30,offset=start)
    for row in rows:
        record = dict(zip(fields[2:],row[2:]))
        if kind == 'fact':
            record['object_kind'] = 'entity' if str(row[4]).startswith(('http:','https:')) else 'literal'
        result['rows'].append(dict(kb=alias,kind=kind,id=row[0],revision=row[1],record=record))
    return result

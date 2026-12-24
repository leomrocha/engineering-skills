"""Exact conversion and comparison of quantities. One table serves the reports, the decisions and the rules.

UNITS holds for each unit name (dimension, factor, offset): value in the base unit = value * factor + offset. Each
factor is a definition and no measurement, so it is an exact fraction. A name keeps its case: mW is no MW.
A unit that the table does not hold is a dimension of its own. A quantity of another dimension gives no comparison.

A temperature is a point on a scale, so degC and degF have an offset. A temperature difference is another dimension with
the units 'delta K', 'delta degC' and 'delta degF': a rise of 10 degC is 18 degF. The two dimensions do not compare.
"""
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import operator
import re

# Source of each group of factors.
SOURCES = {
    'SI': 'BIPM, The International System of Units (SI Brochure), 9th edition: SI prefixes, table 8 for min, h, d and t, '
          'and degree Celsius',
    'yard': 'International yard and pound agreement, 1959: 1 yd = 0.9144 m and 1 lb = 0.45359237 kg',
    'bar': 'ISO 80000-4: 1 bar = 100 kPa',
    'fahrenheit': 'NIST SP 811, B.8: T/K = (t/degF + 459.67) / 1.8',
    'information': 'IEC 80000-13: 1 byte = 8 bit in this table, and the binary prefixes Ki, Mi, Gi, Ti',
    'ratio': 'ISO 80000-1: 1 % = 0.01',
}
PREFIX = {'': 1, 'T': 10**12, 'G': 10**9, 'M': 10**6, 'k': 1000, 'd': Fraction(1, 10), 'c': Fraction(1, 100),
          'm': Fraction(1, 1000), 'u': Fraction(1, 10**6), 'n': Fraction(1, 10**9), 'p': Fraction(1, 10**12)}
UNITS, SOURCE_OF = {}, {}


def _add(source, dimension, factors, offset=0):
    for name, factor in factors.items():
        UNITS[name] = dimension, Fraction(factor), Fraction(offset)
        SOURCE_OF[name] = source


def _prefixed(dimension, symbol, prefixes, factor=1, source='SI'):
    _add(source, dimension, {prefix + symbol: PREFIX[prefix] * Fraction(factor) for prefix in prefixes})


_prefixed('length', 'm', ['', 'k', 'd', 'c', 'm', 'u', 'n'])
_prefixed('mass', 'g', ['k', '', 'm', 'u'], Fraction(1, 1000))
_prefixed('time', 's', ['', 'm', 'u', 'n', 'p'])
_prefixed('frequency', 'Hz', ['', 'k', 'M', 'G', 'T'])
_prefixed('force', 'N', ['', 'm', 'k', 'M'])
_prefixed('pressure', 'Pa', ['', 'k', 'M', 'G'])
_prefixed('energy', 'J', ['', 'm', 'k', 'M', 'G'])
_prefixed('power', 'W', ['', 'u', 'm', 'k', 'M', 'G'])
_prefixed('voltage', 'V', ['', 'u', 'm', 'k', 'M'])
_prefixed('current', 'A', ['', 'n', 'u', 'm', 'k'])
_prefixed('information', 'bit', ['', 'k', 'M', 'G', 'T'])
_prefixed('information', 'B', ['', 'k', 'M', 'G', 'T'], 8, 'information')
_prefixed('data rate', 'bit/s', ['', 'k', 'M', 'G', 'T'])
_prefixed('data rate', 'B/s', ['', 'k', 'M', 'G', 'T'], 8, 'information')
_add('information', 'information', {f'{p}iB': 8 * 1024**n for n, p in enumerate('KMGT', 1)})
_add('information', 'information', {f'{p}ibit': 1024**n for n, p in enumerate('KMGT', 1)})
_add('SI', 'mass', {'t': 1000})
_add('SI', 'time', {'min': 60, 'h': 3600, 'd': 86400})
_add('SI', 'energy', {'Wh': 3600, 'kWh': 3600000, 'MWh': 3600000000})
_add('yard', 'length', {'inch': '0.0254', 'ft': '0.3048', 'yd': '0.9144'})
_add('yard', 'mass', {'lb': '0.45359237'})
_add('bar', 'pressure', {'bar': 100000, 'mbar': 100})
_add('SI', 'temperature', {'K': 1})
_add('SI', 'temperature', {'degC': 1}, '273.15')
_add('fahrenheit', 'temperature', {'degF': Fraction(5, 9)}, Fraction(45967, 180))
_add('SI', 'temperature difference', {'delta K': 1, 'delta degC': 1})
_add('fahrenheit', 'temperature difference', {'delta degF': Fraction(5, 9)})
_add('ratio', 'ratio', {'%': Fraction(1, 100), '1': 1})
# Other spellings of a name above. The names in brackets, Cel and By are codes of UCUM.
ALIASES = {'°C': 'degC', 'Cel': 'degC', '℃': 'degC', '°F': 'degF', 'delta °C': 'delta degC', 'delta °F': 'delta degF', '[degF]': 'degF', '℉': 'degF', '[in_i]': 'inch',
           '[ft_i]': 'ft', '[yd_i]': 'yd', '[lb_av]': 'lb', 'kBy': 'kB', 'MBy': 'MB', 'GBy': 'GB', 'By': 'B',
           'KiBy': 'KiB', 'MiBy': 'MiB', 'GiBy': 'GiB'}
# The micro sign and the Greek letter mu both stand for the prefix u.
ALIASES.update({sign + name[1:]: name for name in list(UNITS) if name[0] == 'u' for sign in 'µμ'})
for _name, _target in ALIASES.items():
    UNITS[_name], SOURCE_OF[_name] = UNITS[_target], SOURCE_OF[_target]

NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
COMPARE = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge, '=': operator.eq, '<>': operator.ne}


def exact(value):
    """The exact fraction of a number or of a text with one number, or None. A float counts as its shortest decimal text."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal, Fraction)):
        return None
    if isinstance(value, (int, Fraction)):
        return Fraction(value)
    text = str(value).strip()
    if not NUMBER.fullmatch(text):
        return None
    try:
        return Fraction(Decimal(text))
    except (InvalidOperation, OverflowError):
        return None


def base(value, unit=None):
    """(dimension, exact value in the base unit), or None for a value that is no number. Without a unit the dimension is ''."""
    number = exact(value)
    if number is None:
        return None
    if unit is None or not unit.strip():
        return '', number
    dimension, factor, offset = UNITS.get(unit.strip(), (unit.strip(), Fraction(1), Fraction(0)))
    return dimension, number * factor + offset


def quantity(text):
    """The base value of a text such as '80 degC' or '12', or None for another text."""
    text = str(text).strip()
    found = NUMBER.match(text)
    if not found:
        return None
    unit = text[found.end():]
    # '3rd' is no quantity: a unit follows a space, or the table holds it.
    if unit and not unit[0].isspace() and unit not in UNITS:
        return None
    return base(found.group(), unit)


def known(text):
    """True for a text with a number and a unit of the table."""
    found = NUMBER.match(text.strip()) if isinstance(text, str) else None
    return found is not None and text.strip()[found.end():].strip() in UNITS


def compare(left, sign, right):
    """True or False, or None when one side is no quantity or the dimensions differ. The comparison is exact."""
    a, b = quantity(left), quantity(right)
    if a is None or b is None or a[0] != b[0]:
        return None
    return COMPARE[sign](a[1], b[1])


def problem(left, right):
    """The reason why compare gives None for two texts, or None when they compare."""
    a, b = quantity(left), quantity(right)
    for text, side in ((left, a), (right, b)):
        if side is None:
            return f'{text!r} is no quantity'
    if a[0] == b[0]:
        return None
    return f'{left!r} has the dimension {a[0] or "none"!r}, and {right!r} has the dimension {b[0] or "none"!r}'


def convert(value, unit, target):
    """The exact value in the target unit, or None when no conversion exists."""
    if unit == target:
        return exact(value)
    if unit not in UNITS or target not in UNITS or UNITS[unit][0] != UNITS[target][0]:
        return None
    number = base(value, unit)
    return None if number is None else (number[1] - UNITS[target][2]) / UNITS[target][1]


def plain(number):
    """An exact fraction as int, or as the nearest float. None when it is too large for a float."""
    if number.denominator == 1:
        return int(number)
    try:
        return float(number)
    except OverflowError:
        return None

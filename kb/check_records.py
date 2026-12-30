"""Check the ontology records of one source before the load.

Each record gets its own result: one wrong record stops no other record.

  accepted   the record is correct, or it is correct without its wrong fields (each removed field is reported)
  waiting    the record is correct, and it depends on a refused record of the same file or on an entity of another
             records file that is not loaded (only kb/ingest_loop.py knows the loaded files)
  rejected   the record is wrong, or it names an ID that no file holds

Tests of a record:
  1. Format: the required fields, their types and the values that kb/ontology.sql allows.
  2. The cited passage is in the pages file of the source.
  3. The definition occurs in the text of the cited passage: in the text of the pages file, in the reading order of a
     page with two text columns (kb/pdf_pages.py reading_text), or in the page without repeated headers and footers
     (kb/select_passages.py clean_pages). The comparison ignores white space, letter case, the form of quotation marks,
     ligatures and a hyphen at a line end. Each number of the definition has the sign, the digits, the exponent and the
     unit of the number at the same place of the passage: 5 mW is no 5 MW, 103 Pa is no 10³ Pa, and 10 kN is no 10 kN/m.
     The error names both texts.
  4. Each entity ID is in entities.jsonl or in the same file. The prefixes rdf, rdfs, owl, xsd and kb need no entry.
  5. No key occurs twice in the file. The key of a fact is its triple and its passage: each passage is a support.

A wrong field goes away when the record is valid without it. Example: a definition that the passage does not hold
becomes "", and the meaning stays accepted.

Input: RECORDS is one JSON object in the form of `kb/ontology.py load`. PAGES is JSON Lines with passage_id,
section_id, ordinal, locator and text, optional page_number. ENTITIES is JSON Lines with entity_id, iri, kind and labels.

Output in the folder --out: NAME.accepted.json (the input of `load`), NAME.waiting.json and NAME.rejected.json (lists of
{list, table, index, record_id, field, error, waiting_for, status, record}). status: "refused", "waiting",
"field_removed" (the record without the field is in NAME.accepted.json), "field_changed" (no error: a rule without a
body, or each rule with --rules-as-case, gets the kind case) or "note" (no error: the list problems, and a date that is no
calendar date, which stays in the record). The command prints the counts, each error and each note on a date.
Exit code: 0 without an error, 1 with an error, 2 when the command cannot run.

  check_records.py RECORDS PAGES --entities ENTITIES [--out DIR] [--source-id ID] [--rules-as-case]
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reasoning  # noqa: E402
import units  # noqa: E402
from checks import record_stop  # noqa: E402

TABLES = {'namespaces': 'kb_namespace', 'passages': 'src_source_passage', 'domains': 'kb_domain',
          'entities': 'kb_entity', 'meanings': 'kb_meaning', 'forms': 'kb_meaning_form',
          'occurrences': 'src_entity_occurrence', 'facts': 'kb_fact', 'rules': 'kb_inference_rule',
          'extractions': 'src_extraction_record', 'decisions': 'tmp_build_form_decision',
          'decision_reviews': 'tmp_build_decision_review', 'edition_watch': 'src_edition_watch',
          'candidates': 'tmp_build_term_candidate'}
KINDS = ('class', 'individual', 'object_property', 'datatype_property', 'annotation_property', 'datatype', 'concept',
         'rdf_property')
FORM_TYPES = ('canonical', 'synonym', 'abbreviation', 'acronym', 'inflection', 'variant', 'misspelling')
AUTHORITIES = ('domain_passage', 'domain_reference', 'general_reference')
REFERENCE = ('reference_title', 'reference_uri', 'reference_edition', 'reference_locator')
RULE_KINDS = ('owl2rl', 'kb', 'case')
NO_ENTRY = ('rdf', 'rdfs', 'owl', 'xsd', 'kb')
PATTERN = ('body', 'head', 'negated', 'filters', 'body_pattern', 'body_sql', 'head_predicate')
UNDETERMINED = 'und'
INTEGERS = range(-2 ** 63, 2 ** 63)  # the integers that a column of the database can hold
ERRORS = ('refused', 'waiting', 'field_removed')  # the other values of status report no error
TERM = re.compile(r'[A-Za-z][\w.-]*:\S+')
QUOTES = str.maketrans({'‘': "'", '’': "'", '‚': "'", '“': '"', '”': '"', '„': '"', '\u00ad': None, '‐': '-', '‑': '-',
                        '−': '-', '–': '-', '·': None, '⋅': None, '^': None})     # numbers() compares the signs, the products and the powers
DEGREE = str.maketrans('º˚', '°°')
LETTER_HYPHEN = re.compile(r'(?<=[^\W\d_])[-‐‑]\s*(?=[^\W\d_])')
RAISED = '⁰¹²³⁴-⁹'
NUMBER = re.compile(r'(?<![^\W_])(?P<sign>(?<![\w)])[-−‑–])?(?P<digits>\d{1,3}(?:\s\d{3})+(?!\d)|\d+(?:[.,]\d+)*)'
                    rf'(?:\^(?P<power>[-−]?\d+)|(?P<raised>[⁺⁻]?[{RAISED}]+))?')
UNIT_WORD = re.compile(rf'(?P<join>\s*[/·⋅*]\s*|\s*)(?P<word>%|°\s?[A-Za-z]?|[^\W\d_{RAISED}]+)'
                       rf'(?P<power>\^?[-−]?\d+(?![\d.,]*\d)|[⁺⁻]?[{RAISED}]+)?')
PREFIXED = frozenset('m g t l L s Hz N Pa J W V A K B bit bar Wh'.split())    # units of units.UNITS with a prefix: no 'Min' as mega-inch
SYMBOLS = frozenset('S H F T Ω ohm mol Sv Gy Bq Wb eV b'.split())     # base units outside units.UNITS, read with a prefix
PRODUCTS = (('N', 'm'), ('V', 'A'), ('W', 'h'), ('A', 'h'), ('Pa', 's'), ('W', 's'), ('J', 's'))    # "10 N m" is one unit
LINE_HYPHEN = re.compile(r'[-\u00ad‐‑]\s*\n')
MAIN_KEY = {'passages': 'passage_id', 'domains': 'domain_id', 'entities': 'entity_id', 'meanings': 'meaning_id',
            'rules': 'rule_id'}


class RecordError(ValueError):
    """A defect of one record. field: the wrong field. waiting_for: the IDs that no file and no accepted record holds."""

    def __init__(self, message, field=None, waiting_for=()):
        super().__init__(message)
        self.field = field
        self.waiting_for = list(waiting_for)


def unwritable(value):
    """True for a value with a character that UTF-8 cannot store: one half of a surrogate pair."""
    try:
        json.dumps(value, ensure_ascii=False).encode('utf-8')
    except UnicodeEncodeError:
        return True
    return False


def json_text(value, indent=1):
    """The value as JSON for a UTF-8 file. A value that UTF-8 cannot store gets the escapes of JSON."""
    text = json.dumps(value, ensure_ascii=False, indent=indent)
    try:
        text.encode('utf-8')
    except UnicodeEncodeError:
        return json.dumps(value, indent=indent)
    return text


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def complete_exception(exception):
    return isinstance(exception, dict) and is_text(exception.get('negated_predicate')) and is_text(exception.get('description'))


def without_values(error):
    """The text of an error without the values of the record, so that equal errors of many records have one text."""
    text = str(error)
    for ident in sorted(error.waiting_for, key=len, reverse=True):
        text = re.sub(rf'(?<!\w){re.escape(ident)}(?!\w)', 'VALUE', text)
    text = TERM.sub('VALUE', re.sub(r"'[^']*'|\"[^\"]*\"|\b\d[\w.-]*", 'VALUE', text))
    return re.sub(r'(VALUE(?: \([a-z ]+\))?)(?:, VALUE(?: \([a-z ]+\))?)+', r'\1', text)


def folded(text, joined):
    """(the text for a comparison of wording, the position in text of each of its characters): no white space, one letter
    case, one form of quotation marks. joined: without each hyphen between two letters."""
    letters, places = [], []
    skip = {found.start() for found in LETTER_HYPHEN.finditer(text)} if joined else ()
    for position, char in enumerate(text):
        if position not in skip:
            for letter in unicodedata.normalize('NFKC', char.translate(QUOTES)).casefold():
                if not letter.isspace():
                    letters.append(letter)
                    places.append(position)
    return ''.join(letters), places


def places_of(text, wording):
    """Each place (start, end) of the text that holds the letters and the digits of the wording."""
    for joined in (False, True) if LINE_HYPHEN.search(text) else (False,):
        (page, at), (wanted, _) = folded(text, joined), folded(wording, joined)
        start = page.find(wanted) if wanted else -1
        while start >= 0:
            yield at[start], at[start + len(wanted) - 1] + 1
            start = page.find(wanted, start + 1)


def plain(text):
    return unicodedata.normalize('NFKC', text or '').replace('−', '-').replace('‑', '-').replace('^', '').replace(' ', '')


def unit_of(word):
    """The unit that a word names, or None. A word outside units.UNITS can be a prefix and a symbol of SYMBOLS."""
    if word in units.UNITS:
        return units.UNITS[word]
    if word == 'kn':        # knot, and no kN
        return 'speed', word
    prefix = 'u' if word[:1] == 'μ' else word[:1]
    if prefix in units.PREFIX and (word[1:] in SYMBOLS or word[1:] in PREFIXED):
        return units.UNITS.get(prefix + word[1:]) or (word[1:], units.PREFIX[prefix])
    return None


def unit_after(text, at):
    """[(join, word, exponent, open)] of the complete unit expression that starts at the position, such as kN/m or m s⁻¹.
    open: a line end without a product sign stands before the word, so the word can start the next line of the text."""
    found = []
    while part := UNIT_WORD.match(text, at):
        join, word, power, end = part['join'].strip(), plain(part['word']), plain(part['power']), part.end()
        after = UNIT_WORD.match(text, end)
        if power.startswith('-') and not found and after and unit_of(plain(after['word'])):
            power, end = '', part.end('word')      # "5 mm-10 mm" is a range
        if found:
            before = found[-1][1]
            if join and not (unit_of(before) or unit_of(word)) or not join and not (
                    power and unit_of(word) or unit_of(before) and any(
                        word == last and before.endswith(first) for first, last in PRODUCTS)):
                break
        found.append(('/' if join == '/' else '·' if found else '', word, power, bool(found) and not join and '\n' in part['join']))
        at = end
        if word == '%':
            break
    return found


def numbers(text):
    """[(start, end, end with the unit, (sign, digits, exponent), unit expression)] of each number of the text."""
    result = []
    for found in NUMBER.finditer(text):
        after = unit_after(text, found.end())
        result.append((found.start('digits'), found.end('digits'),
                       (bool(found['sign']), ''.join(found['digits'].split()), plain(found['power'] or found['raised'])), after))
    return result


def same_unit(page, wanted):
    """True when two words name one unit. Two spellings of a word that names no unit are equal."""
    first, second = unit_of(page), unit_of(wanted)
    if first is None or second is None:
        return page.casefold() == wanted.casefold()
    return page == wanted or first == second


def readings(unit):
    """The unit expression, and the part of it before each word that can start the next line of the text."""
    return [unit, *(unit[:place] for place, part in enumerate(unit) if part[3])]


def same_number(page, wanted):
    return page[2] == wanted[2] and any(_same_units(a, b) for a in readings(page[3]) for b in readings(wanted[3]))


def _same_units(first, second):
    if not second:              # the wording ends at the number: it states no unit
        return True
    if not any(unit_of(part[1]) for part in first + second):
        return not first or first[0][2] == second[0][2]
    return len(first) == len(second) and all(
        a[0] == b[0] and a[2] == b[2] and same_unit(a[1], b[1]) for a, b in zip(first, second))


def differences(text, wording):
    """For each place of the text that holds the letters and the digits of the wording: None when each number there has the
    sign, the exponent and the unit of the wording, else (number of the text, number of the wording)."""
    text, wording = (unicodedata.normalize('NFC', value) for value in (text, wording))
    text, wording = text.translate(DEGREE), wording.translate(DEGREE)
    wanted, page = numbers(wording), None
    for start, end in places_of(text, wording):
        page = numbers(text) if page is None else page
        if text[end - 1:end + 1].isdecimal() and end < len(text) or start and text[start - 1:start + 1].isdecimal():
            around = re.search(r'\S*$', text[:start])[0] + text[start:end] + re.match(r'\S*', text[end:])[0]
            yield ' '.join(around.split())[-80:], ' '.join(wording.split())[-80:]     # the place cuts a number
            continue
        found = [number for number in page if number[0] < end and number[1] > start]
        wrong = next(((a, b) for a, b in zip(found, wanted) if not same_number(a, b)), None)
        yield (tuple(map(shown, wrong)) if wrong else None) if len(found) == len(wanted) else (
            ', '.join(map(shown, found)) or 'no number', ', '.join(map(shown, wanted)) or 'no number')


def shown(number):
    """A number with its sign, its exponent and its unit, for a message."""
    sign, digits, power = number[2]
    unit = ''.join(f"{join if join != '·' else ' '}{word}{'^' + power if power else ''}" for join, word, power, _ in number[3][:4])
    return f"{'-' if sign else ''}{digits}{'^' + power if power else ''}{' ' + unit if unit else ''}"


def holds(text, wording):
    """True when text holds the wording, with the same numbers and units."""
    return any(found is None for found in differences(text, wording))


def read_jsonl(path):
    """The JSON objects of a JSON Lines file. An empty line counts as no line."""
    with open(path, encoding='utf-8') as lines:
        return [json.loads(line) for line in lines if line.strip()]


def read_pages(path):
    """passage_id -> page line of a pages file."""
    return {line['passage_id']: line for line in read_jsonl(path)}


def read_entities(path):
    """entity_id -> line of entities.jsonl. The last line of an entity counts: a writer may append a newer line."""
    return {line['entity_id']: line for line in read_jsonl(path)}


def write_json(path, value):
    """Write a JSON file through a rename: a reader sees the old file or the whole new file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f'.{path.name}.{os.getpid()}.part')
    part.write_text(json_text(value) + '\n', encoding='utf-8')
    os.replace(part, path)


def record_id(name, record):
    """The key of a record for a message and for the test on repeated keys."""
    if not isinstance(record, dict):
        return None
    try:
        if name == 'rules':
            return f"{record.get('rule_id')} v{record.get('version', 1)}"
        if name in MAIN_KEY:
            return record.get(MAIN_KEY[name])
        if name == 'forms':
            return ' | '.join(str(record.get(k)) for k in ('meaning_id', 'written_form', 'language', 'form_type'))
        if name == 'facts':
            terms = [str(t) for t in record['triple']]
            return ' | '.join(terms + [str(record[k]) for k in ('object_kind', 'datatype', 'language')
                                       if record.get(k) not in (None, 'entity')])
        if name == 'occurrences':
            return record.get('occurrence_id') or ' | '.join(
                str(record.get(k)) for k in ('passage_id', 'written_form', 'language', 'start_offset'))
    except (KeyError, TypeError):
        pass
    return None


def rule_terms(rule):
    """The entity IDs that a pattern rule names: each fixed term PREFIX:NAME of its triples that is no literal."""
    groups = [rule.get('body') or [], [rule['head']] if rule.get('head') else [], *(rule.get('negated') or [])]
    terms = []
    for group in groups:
        for triple in group:
            fixed = triple[:2] if len(triple) > 3 and triple[3] == 'literal' else triple[:3]
            terms.extend(t for t in fixed if isinstance(t, str) and TERM.fullmatch(t))
    return terms


def needs_entry(term):
    return term.split(':', 1)[0] not in NO_ENTRY


class Checker:
    """The state of the check of one file. entities, meanings, domains: containers of the known IDs (`in` only);
    domains None: the domain ID gets no test. expected: entity IDs that another records file declares; a record that
    names one of them waits. rules_as_case: store each rule as kind case, without its pattern."""

    def __init__(self, pages, entities, source_id=None, meanings=(), domains=None, expected=(),
                 rules_as_case=False):
        self.rules_as_case = rules_as_case
        self.pages, self.entities, self.source_id, self.expected = pages, entities, source_id, expected
        self.meanings, self.domains = meanings, domains
        self.clean = None
        self.accepted, self.waiting, self.rejected = {}, [], []
        self.stops = {}         # (list, field, text without values) of each refusal: [the first error, the count]
        self.own = {'entities': set(), 'meanings': set(), 'domains': set()}
        self.refused = {'entities': set(), 'meanings': set(), 'domains': set()}
        self.removed, self.changed, self.noted = [], [], []

    # Tests of one field
    def text(self, record, field):
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            raise RecordError(f'{field} is missing or is no text', field)
        return value

    def choice(self, record, field, allowed, required=True):
        if field not in record and not required:
            return
        if record.get(field) in allowed and isinstance(record.get(field), str):
            return
        message = f'{field} {record.get(field)!r}: use one of {", ".join(allowed)}'
        if required:
            raise RecordError(message, field)
        self.remove(record, field, message)

    def remove(self, record, field, message, value=None, keep=False):
        """Take a wrong field out of the record, or give it value when keep is true."""
        self.removed.append((field, message))
        if keep:
            record[field] = value
        else:
            record.pop(field, None)

    def optional_text(self, record, *fields):
        for field in fields:
            if record.get(field) is not None and (not isinstance(record[field], str) or not record[field].strip()):
                self.remove(record, field, f'{field} is no text')

    def dates(self, record):
        """Name each date of the record that is no calendar date. The record keeps the text, and the date decides nothing."""
        self.optional_text(record, 'valid_from', 'valid_until')
        for field in ('valid_from', 'valid_until'):
            if record.get(field) is not None and reasoning.readable(record[field]) is None:
                self.noted.append((field, f'{field} {record[field]!r} is no calendar date YYYY-MM-DD, so it decides nothing'))

    def passage(self, record, required=True):
        """Test the field passage_id. Return true when the record cites a passage of the source."""
        value = record.get('passage_id')
        if value is None and not required:
            return False
        if isinstance(value, str) and value in self.pages:
            return True
        message = 'passage_id is missing' if value is None else f'passage_id {value!r} is no passage of the source'
        if required:
            raise RecordError(message, 'passage_id')
        self.remove(record, 'passage_id', message)
        return False

    def known(self, name, ident, field):
        """Test an ID of the list name (entities, meanings, domains)."""
        if not isinstance(ident, str) or not ident:
            raise RecordError(f'{field} is missing or is no text', field)
        stored = getattr(self, name)
        if ident in self.own[name] or stored is None or ident in stored:
            return
        if ident in self.refused[name]:
            raise RecordError(f'{field} {ident} is a refused record of this file', field, [ident])
        if name == 'entities' and ident in self.expected:
            raise RecordError(f'{field} {ident} is an entity of another records file that is not loaded', field, [ident])
        raise RecordError(f'{field} {ident} is in no file: the known {name} and this file do not hold it', field, [ident])

    def quoted(self, passage_id, wording):
        """None when the passage holds the wording in one of the texts that a curator can read, else the cause."""
        found = []
        for text in self.texts(passage_id):
            found += differences(text, wording)
            if None in found:
                return None
        if not found:
            return f'the passage {passage_id} does not hold the definition'
        return f'the passage {passage_id} states "{found[0][0]}", and the record states "{found[0][1]}"'

    def texts(self, passage_id):
        """The texts of a passage that a curator can read."""
        import pdf_pages
        text = self.pages[passage_id].get('text') or ''
        yield text
        columns, count, _ = pdf_pages.reading_text(text)
        if count > 1:
            yield columns
        if self.clean is None:
            import select_passages
            rows = [page for page in self.pages.values() if page.get('text')]
            self.clean = {row['passage_id']: clean for row, clean, *_ in select_passages.clean_pages(rows)}
        yield self.clean.get(passage_id, '')

    # Tests of one record
    def check_passages(self, record):
        ident = self.text(record, 'passage_id')
        page = self.pages.get(ident)
        if page is None:
            raise RecordError(f'passage_id {ident!r} is no passage of the source', 'passage_id')
        # The pages file holds the place of a passage.
        for field in ('section_id', 'ordinal', 'locator'):
            if page.get(field) is None:
                continue
            if field in record and record[field] != page[field]:
                self.removed.append((field, f'{field} {record[field]!r} differs from the pages file: {page[field]!r}'))
            record[field] = page[field]
        self.text(record, 'section_id')
        self.text(record, 'locator')
        if type(record.get('ordinal', 0)) is not int:
            self.remove(record, 'ordinal', 'ordinal is no integer')
        self.optional_text(record, 'summary', 'span_sha256')
        if record.get('span_sha256') and not re.fullmatch('[0-9a-f]{64}', record['span_sha256']):
            self.remove(record, 'span_sha256', 'span_sha256 is no SHA-256 digest')

    def check_domains(self, record):
        self.text(record, 'domain_id')
        self.text(record, 'label')
        if record.get('parent_domain_id') is not None:
            self.known('domains', record['parent_domain_id'], 'parent_domain_id')

    def check_entities(self, record):
        ident = self.text(record, 'entity_id')
        if any(c.isspace() for c in ident):
            raise RecordError(f'entity_id {ident!r} holds white space', 'entity_id')
        if record.get('kind') in (None, ''):
            self.remove(record, 'kind', 'kind is missing', None, keep=True)
        else:
            self.choice(record, 'kind', KINDS)
        self.choice(record, 'status', ('active', 'deprecated'), required=False)
        self.optional_text(record, 'iri', 'replaced_by')
        self.dates(record)
        if record.get('replaced_by') is not None:
            named = record['replaced_by']
            if named not in self.entities and named not in self.named:
                self.remove(record, 'replaced_by', f'replaced_by {named} is in no file')

    def check_meanings(self, record):
        self.text(record, 'meaning_id')
        self.choice(record, 'definition_kind', ('textual', 'logical'), required=False)
        self.optional_text(record, *REFERENCE)
        self.dates(record)
        reference = all(record.get(field) for field in REFERENCE)
        cited = self.passage(record, required=not reference)
        if 'authority' not in record:
            raise RecordError(f'authority is missing: use one of {", ".join(AUTHORITIES)}', 'authority')
        self.choice(record, 'authority', AUTHORITIES)
        self.definition(record, record['passage_id'] if cited else None)
        self.known('domains', record.get('domain_id'), 'domain_id')
        self.known('entities', record.get('entity_id'), 'entity_id')

    def language_items(self, record, field, passage_id):
        """Test definitions or examples. Keep each correct item. passage_id: the passage that holds each text."""
        if field not in record:
            return
        given = record[field]
        if not isinstance(given, list):
            self.remove(record, field, f'{field} is no list')
            return
        kept, tags = [], set()
        for item in given:
            if not (isinstance(item, dict) and set(item) == {'@value', '@language'}
                    and all(isinstance(v, str) and v.strip() for v in item.values())):
                self.removed.append((field, f'{field}: an item needs the texts @value and @language: {item!r}'))
            elif field == 'definitions' and item['@language'].lower() in tags:
                self.removed.append((field, f"{field}: a second item has the language {item['@language']}"))
            elif passage_id is not None and (cause := self.quoted(passage_id, item['@value'])):
                self.removed.append((field, f"{field}: {cause}: {item['@value']!r}"))
            else:
                tags.add(item['@language'].lower())
                kept.append(item)
        if kept:
            record[field] = kept
        else:
            record.pop(field)

    def definition(self, record, passage_id):
        given = record.get('definition')
        if 'definition' not in record and 'definitions' not in record:
            self.remove(record, 'definition', 'definition is missing', '', keep=True)
        elif given is not None and not isinstance(given, str):
            self.remove(record, 'definition', 'definition is no text', '', keep=True)
        elif given and given.strip() and passage_id is not None and (cause := self.quoted(passage_id, given)):
            self.remove(record, 'definition', f'{cause}. The meaning stays without a definition', '', keep=True)
        elif given is None or not given.strip():
            record['definition'] = ''
        self.language_items(record, 'definitions', passage_id)
        self.language_items(record, 'examples', passage_id)
        items = record.get('definitions') or []
        if items and not record['definition']:
            record['definition'] = items[0]['@value']
        elif items and all(item['@value'] != record['definition'] for item in items):
            # `load` needs the text of definition in the list. The correct texts of both fields stay.
            items.insert(0, {'@value': record['definition'], '@language': UNDETERMINED})

    def check_forms(self, record):
        self.text(record, 'written_form')
        self.text(record, 'language')
        self.choice(record, 'form_type', FORM_TYPES)
        self.passage(record, required=False)
        self.known('meanings', record.get('meaning_id'), 'meaning_id')

    def check_occurrences(self, record):
        for field in ('written_form', 'language', 'method'):
            self.text(record, field)
        self.passage(record)
        if record.get('meaning_id') is not None:
            self.known('meanings', record['meaning_id'], 'meaning_id')

    def check_facts(self, record):
        triple = record.get('triple')
        if not (isinstance(triple, list) and len(triple) == 3 and all(isinstance(t, str) and t.strip() for t in triple)):
            raise RecordError('triple is no list of three texts', 'triple')
        self.choice(record, 'object_kind', ('entity', 'literal'), required='object_kind' in record)
        self.optional_text(record, 'datatype', 'language')
        self.dates(record)
        self.choice(record, 'status', ('active', 'withdrawn'), required=False)
        if record.get('annotations') is not None and not isinstance(record['annotations'], dict):
            self.remove(record, 'annotations', 'annotations is no JSON object')
        self.passage(record)
        self.terms(triple if record.get('object_kind', 'entity') == 'entity' else triple[:2], 'triple')

    def terms(self, terms, field):
        """Test every entity ID of a fact or a rule. The error names each ID that is missing."""
        missing = []
        for term in dict.fromkeys(terms):
            if term in self.own['entities'] or term in self.entities or (':' in term and not needs_entry(term)):
                continue
            missing.append(term)
        if missing:
            state = {term: 'refused in this file' if term in self.refused['entities'] else
                     'of another records file that is not loaded' if term in self.expected else 'in no file'
                     for term in missing}
            raise RecordError(f'{field}: missing entity IDs: ' + ', '.join(f'{t} ({state[t]})' for t in missing), field,
                              missing)

    def check_rules(self, record):
        self.text(record, 'rule_id')
        self.choice(record, 'kind', RULE_KINDS)
        self.text(record, 'condition')
        self.text(record, 'action')
        if 'version' not in record:
            record['version'] = 1
        for field in ('version', 'stratum', 'priority'):
            if field in record and type(record[field]) is not int:
                if field == 'version':
                    raise RecordError('version is no integer', field)
                self.remove(record, field, f'{field} is no integer')
            elif field in record and record[field] not in INTEGERS:
                if field == 'version':
                    raise RecordError('version is an integer that the database cannot store', field)
                self.remove(record, field, f'{field} is an integer that the database cannot store')
        # Without head_predicate, the pattern gives it. Only a pattern in the form body gives body_pattern again.
        self.optional_text(record, 'head_predicate', 'body_pattern')
        self.choice(record, 'status', ('active', 'withdrawn'), required=False)
        self.dates(record)
        self.passage(record)
        if self.rules_as_case:
            self.as_case(record)
        given = record.get('exceptions')
        if not given:
            record.pop('exceptions', None)
            given = []
        if not isinstance(given, list):
            given = record['exceptions'] = [given]
            self.changed.append(('exceptions', 'exceptions is no list: its value becomes the only exception'))
        for exception in given:
            if isinstance(exception, dict) and exception.get('passage_id') not in (None, *self.pages):
                self.removed.append(('exceptions', f"passage_id {exception['passage_id']!r} is no passage of the source"))
                exception.pop('passage_id')
        if not all(map(complete_exception, given)):
            # The rule keeps the exception in its condition. No program applies the rule without the exception.
            self.changed.append(('exceptions', 'an exception needs negated_predicate and description as text, so it goes into the condition'))
            self.as_case(record)
        if record['kind'] == 'kb' and 'body' not in record and not record.get('body_sql'):
            # The schema stores a rule with a condition and an action, and without a pattern, as kind case.
            record['kind'] = 'case'
            self.changed.append(('kind', 'a rule without a body gets the kind case'))
        try:
            compiled = reasoning.rule_record(record)
            if (compiled.get('body_sql') is None) != (record['kind'] == 'case'):
                raise ValueError('a rule of kind case has no body, and each other rule has a body')
            if compiled.get('body_sql') is not None:
                reasoning.check_negation(compiled['body_sql'],
                                         [e['negated_predicate'] for e in compiled.get('exceptions') or []])
                if '\0' in compiled['body_sql']:
                    raise ValueError('the body holds a null character')
            terms = rule_terms(record)
        except (KeyError, TypeError, IndexError, AttributeError, ValueError) as error:
            raise RecordError(f'body: {type(error).__name__}: {error}', 'body') from error
        self.terms([t for t in terms if needs_entry(t)], 'body')

    def as_case(self, record):
        """Keep the condition and the action of a rule, and drop its pattern: kind case. The text of an exception
        without a negated predicate goes into the condition. Another incomplete exception goes there as its complete JSON."""
        if record['kind'] == 'case' and not any(record.get(field) for field in PATTERN):
            before = None
        else:
            before = record['kind']
        for field in PATTERN:
            record.pop(field, None)
        record['kind'] = 'case'
        kept, texts = [], []
        exceptions = record.pop('exceptions', None) or []
        for exception in exceptions if isinstance(exceptions, list) else [exceptions]:
            if complete_exception(exception):
                kept.append(exception)
                continue
            text = exception
            if isinstance(exception, dict) and exception.get('negated_predicate') in (None, ''):
                text = exception.get('description')
            texts.append(text.strip() if is_text(text) else json.dumps(exception, ensure_ascii=False))
        if kept:
            record['exceptions'] = kept
        if texts:
            record['condition'] = ' '.join([record['condition'].rstrip()] + [f'Exception: {text}' for text in texts])
        if before is not None:
            self.changed.append(('kind', f'the rule of kind {before} loads as kind case, without a pattern'))

    # The file
    def note(self, name, index, record, status, field, error, waiting_for=()):
        entry = dict(list=name, table=TABLES[name], index=index, record_id=record_id(name, record), field=field,
                     error=error, waiting_for=list(waiting_for), status=status, record=record)
        (self.waiting if status == 'waiting' else self.rejected).append(entry)
        if status == 'refused':
            stopped = sys.exc_info()[1]
            if not isinstance(stopped, RecordError):
                try:
                    raise RecordError(error, field)     # record_stop takes the place from the traceback
                except RecordError as raised:
                    stopped = raised
            self.stops.setdefault((name, field, without_values(stopped)), [stopped, 0])[1] += 1

    def record_stops(self):
        """One event for each different reason of a refusal, with the count of its records and without their values."""
        for (name, _, reason), (error, number) in self.stops.items():
            record_stop(RecordError(f'{name}: {reason} (records: {number})').with_traceback(error.__traceback__))
        self.stops = {}

    def check_list(self, name, rows):
        test = getattr(self, f'check_{name}', None)
        seen = set()
        for index, given in enumerate(rows):
            if not isinstance(given, dict):
                self.note(name, index, given, 'refused', None, 'the record is no JSON object')
                continue
            record = json.loads(json.dumps(given))
            self.removed, self.changed, self.noted = [], [], []
            key = record_id(name, record)
            key = (key, str(record.get('passage_id'))) if name == 'facts' and key is not None else key
            try:
                if unwritable(record):
                    raise RecordError('the record holds a character that UTF-8 cannot store')
                if test is not None:
                    test(record)
                if key is not None and key in seen:
                    raise RecordError('repeated key: an earlier record of this file has the same key',
                                      MAIN_KEY.get(name))
            except RecordError as error:
                own = {i for ids in self.refused.values() for i in ids}
                # One missing ID that no file declares is an error of the record.
                waits = bool(error.waiting_for) and all(i in own or i in self.expected for i in error.waiting_for)
                self.note(name, index, given, 'waiting' if waits else 'refused', error.field, str(error),
                          error.waiting_for)
                if name in self.refused and isinstance(given.get(MAIN_KEY[name]), str) and key not in seen:
                    self.refused[name].add(given[MAIN_KEY[name]])
                continue
            seen.add(key)
            for field, message in self.removed:
                self.note(name, index, given, 'field_removed', field, message)
            for field, message in self.changed:
                self.note(name, index, given, 'field_changed', field, message)
            for field, message in self.noted:
                self.note(name, index, given, 'note', field, message)
            if name in self.own:
                self.own[name].add(record[MAIN_KEY[name]])
                self.refused[name].discard(record[MAIN_KEY[name]])
            self.accepted.setdefault(name, []).append(record)

    def run(self, data):
        if not isinstance(data, dict):
            self.rejected.append(dict(list=None, table=None, index=None, record_id=None, field=None, waiting_for=[],
                                      error='the file holds no JSON object', status='refused', record=None))
            return self
        self.named = {e['entity_id'] for e in data.get('entities') or [] if isinstance(e, dict)
                      and isinstance(e.get('entity_id'), str)} if isinstance(data.get('entities'), list) else set()
        for name in data:
            if name not in TABLES:
                if name == 'problems':  # the notes of the curator about the source
                    status, error = 'note', 'notes of the curator'
                else:
                    status, error = 'refused', f'{name} is no list of `load`'
                self.rejected.append(dict(list=name, table=None, index=None, record_id=None, field=name, waiting_for=[],
                                          error=error, status=status, record=data[name]))
        for name in TABLES:
            rows = data.get(name)
            if rows is None:
                continue
            if name == 'namespaces':
                pairs = rows.items() if isinstance(rows, dict) else []
                if not isinstance(rows, dict):
                    self.note(name, None, rows, 'refused', None, 'namespaces is no JSON object')
                for prefix, iri in pairs:
                    if isinstance(iri, str) and iri.strip() and prefix:
                        self.accepted.setdefault(name, {})[prefix] = iri
                    else:
                        self.note(name, None, {prefix: iri}, 'refused', None, 'a namespace needs a prefix and an IRI')
            elif not isinstance(rows, list):
                self.note(name, None, rows, 'refused', None, f'{name} is no list')
            else:
                self.check_list(name, rows)
        return self


def check(data, pages, entities, source_id=None, meanings=(), domains=None, expected=(), rules_as_case=False):
    """Check the records data (the object of `load`). pages: read_pages. entities: a container of the known entity IDs.
    meanings, domains, expected, rules_as_case: see Checker. Return (accepted, waiting, rejected)."""
    checker = Checker(pages, entities, source_id, meanings, domains, expected, rules_as_case).run(data)
    checker.record_stops()
    return checker.accepted, checker.waiting, checker.rejected


def read_records(path):
    """The value of a records file, or None with the text of the JSON error."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8')), None
    except ValueError as error:
        return None, f'the file is no JSON: {error}'


def check_file(records, pages, entities, **known):
    """check for a records file. A file that is no JSON gives one rejected entry."""
    data, error = read_records(records)
    if error is not None:
        return {}, [], [dict(list=None, table=None, index=None, record_id=None, field=None, waiting_for=[], error=error,
                             status='refused', record=None)]
    return check(data, pages, entities, **known)


def write_results(out, name, accepted, waiting, rejected):
    """Write the three result files. Return their paths."""
    files = {}
    for part, value in (('accepted', accepted), ('waiting', waiting), ('rejected', rejected)):
        files[part] = Path(out) / f'{name}.{part}.json'
        write_json(files[part], value)
    return files


def count(accepted):
    return {name: len(rows) for name, rows in accepted.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('records', type=Path, help='records file of one source')
    parser.add_argument('pages', type=Path, help='pages file of the same source')
    parser.add_argument('--entities', type=Path, required=True, help='entities.jsonl')
    parser.add_argument('--out', type=Path, help='folder of the result files; without it, the command writes no file')
    parser.add_argument('--source-id', help='source ID; default: the name of the records file before .records.json')
    parser.add_argument('--domain', action='append', help='a known domain ID; repeat the option. Without it, the '
                                                          'command does not test domain_id')
    parser.add_argument('--rules-as-case', action='store_true', help='keep the condition, the action and the exceptions '
                        'of each rule, drop its pattern and set the kind case')
    args = parser.parse_args(argv)
    name = args.source_id or re.sub(r'(\.records)?\.json$', '', args.records.name)
    if not args.records.is_file():
        raise ValueError(f'{args.records}: no such file')
    accepted, waiting, rejected = check_file(args.records, read_pages(args.pages), read_entities(args.entities),
                                             source_id=name, domains=set(args.domain) if args.domain else None,
                                             rules_as_case=args.rules_as_case)
    errors = [e for e in rejected + waiting if e['status'] in ERRORS]
    result = dict(source_id=name, accepted=count(accepted), waiting=len(waiting),
                  refused=sum(e['status'] == 'refused' for e in rejected),
                  fields_removed=sum(e['status'] == 'field_removed' for e in rejected),
                  fields_changed=sum(e['status'] == 'field_changed' for e in rejected),
                  errors=[{k: e[k] for k in ('list', 'index', 'record_id', 'field', 'status', 'error')}
                          for e in errors],
                  notes=[{k: e[k] for k in ('list', 'index', 'record_id', 'field', 'error')}
                         for e in rejected if e['status'] == 'note' and e['index'] is not None])
    if args.out:
        result['files'] = {k: str(v) for k, v in write_results(args.out, name, accepted, waiting, rejected).items()}
    print(json_text(result))
    return 1 if errors else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)

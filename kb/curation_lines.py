"""Prepare short reading files for curators and build record files from their short lines.

packet   writes one text file per source: the selected pages and the known entities whose label occurs with several senses.
compile  reads the line file of a curator and writes ID.records.json in the form that kb/check_records.py accepts.

A curator writes one line per finding. The fields stand between ' || ':

  M || page || term || English term || kind || quote || other forms
  F || page || subject || predicate || object
  R || page || condition || action

- layout: a page that can be a table or two columns of text stands two times in the reading file, in the order of the
  columns and with the rows of the page. A quote can come from both.
- page: the page number or, for a source without pages, the ordinal of the passage.
- term: the canonical form as the source prints it, singular. English term: only for a source in another language, or
  the ID of the stored entity when the term has several stored senses.
- kind: class, concept or individual. An entity that exists keeps its stored kind.
- quote: the exact words of the definition. 'first words ... last words' takes the whole span between them.
  An empty quote gives a meaning without definition; it stays only when an F line links the term or a form of the line has
  two capital letters or more and fewer than 9 characters. Two different definitions of a term give two meanings.
- other forms: the other forms of the source, separated by ';'. 'GT = acronym' states the type of a form: synonym,
  abbreviation, acronym, inflection, variant or misspelling. A form without a type becomes a synonym with a note.
- subject and object: an English term or an entity ID such as se:DataController.
- predicate: subclass, broader, part, requires, type or related.

The script builds each ID, copies each quote from the page text, and links a term to the stored entity with the same label.
A line that it cannot use goes to the problem list with its number, and all other lines stay. An entry with the status
`note` belongs to a line whose records stay: it names a second definition, another kind, a text that is no definition or a
form without a type.
"""
import argparse
from collections import defaultdict
import itertools
import json
from pathlib import Path
import re
import sys
import unicodedata

from checks import record_stop

PREDICATES = {'subclass': 'rdfs:subClassOf', 'broader': 'skos:broader', 'part': 'dcterms:hasPart',
              'requires': 'dcterms:requires', 'type': 'rdf:type', 'related': 'dcterms:relation'}
KINDS = ('class', 'concept', 'individual')
OTHER_FORMS = 'synonym', 'abbreviation', 'acronym', 'inflection', 'variant', 'misspelling'
FIELDS = {'M': 7, 'F': 5, 'R': 4}
LONGEST_QUOTE = 700
LONGEST_REST = 250       # characters that complete the last sentence of a quote
MOST_SENSES = 25
LONGEST_LINE = 1500


def fold(text):
    """The comparison key of a label: no case, no diacritics, single spaces."""
    text = unicodedata.normalize('NFKD', str(text)).casefold()
    text = ''.join(c for c in text if not unicodedata.combining(c))
    return ' '.join(re.sub(r'[-_/\s]+', ' ', text).split())


def singular(key):
    if len(key) > 4 and key.endswith('ies'):
        return key[:-3] + 'y'
    if len(key) > 3 and key.endswith('s') and not key.endswith(('ss', 'us', 'is')):
        return key[:-1]
    return key


def entity_name(term):
    """'fault-tree analysis' -> 'FaultTreeAnalysis'; 'MC/DC' -> 'MCDC'."""
    text = ''.join(c for c in unicodedata.normalize('NFKD', term) if not unicodedata.combining(c))
    return ''.join(w[0].upper() + w[1:] for w in re.findall(r'[A-Za-z0-9]+', text))


def slug(text):
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c))
    return '-'.join(re.findall(r'[a-z0-9]+', text.lower()))


def source_key(source_id):
    return slug(re.sub(r'^SE-BIB\d*-', '', source_id))


class Entities:
    """The stored entities by ID and by label. The labels of the vocabularies take no part."""

    def __init__(self, rows=()):
        self.kinds, self.labels, self.names = {}, defaultdict(set), {}
        for row in rows:
            self.add(row['entity_id'], row['kind'], [label[0] for label in row.get('labels', ())])

    def add(self, ident, kind, labels):
        self.kinds.setdefault(ident, kind)
        if ident.startswith('se:') and kind in KINDS:
            self.names.setdefault(ident.casefold(), ident)
            for label in labels:
                self.labels[fold(label)].add(ident)

    def find(self, term):
        """The entity IDs of a term: the ID itself, an equal label, or the ID that the term gives."""
        if term in self.kinds:
            return {term}
        key = fold(term)
        found = self.labels.get(key) or self.labels.get(singular(key))
        if found:
            return set(found)
        named = self.names.get('se:' + entity_name(term).casefold())
        return {named} if named else set()


def read_jsonl(path):
    with open(path, encoding='utf-8') as lines:
        return [json.loads(line) for line in lines if line.strip()]


def number(row):
    return row.get('page_number') or row['ordinal']


def read_selection(selection, pages, source_id):
    """(title, language, passages) of a source: its selection file, or all its passages."""
    path = Path(selection) / f'{source_id}.json'
    if path.is_file():
        data = json.loads(path.read_text(encoding='utf-8'))
        if data['passages']:
            return data.get('title') or source_id, data.get('language') or 'und', data['passages']
    return source_id, 'und', read_jsonl(Path(pages) / f'{source_id}.jsonl')


def join_lines(text):
    """The text with the line ends inside a sentence removed. A line has at most LONGEST_LINE characters."""
    result = []
    for line in (re.sub(r'\s+', ' ', line).strip() for line in text.split('\n')):
        if not line:
            continue
        if result and line[0].islower() and result[-1][-1] not in '.:;' and len(result[-1]) + len(line) < LONGEST_LINE:
            result[-1] = result[-1][:-1] + line if result[-1].endswith('-') else result[-1] + ' ' + line
        else:
            result.append(line)
    return '\n'.join(part[k:k + LONGEST_LINE] for part in result for k in range(0, len(part), LONGEST_LINE))


def packet(source_id, title, language, passages, entities):
    """The reading file of a source."""
    text = ' ' + fold(' '.join(row['text'] for row in passages)) + ' '
    senses = sorted((label, sorted(ids)) for label, ids in entities.labels.items()
                    if len(ids) > 1 and len(label) > 2 and f' {label} ' in text)
    lines = [f'SOURCE {source_id}', f'TITLE {title}', f'LANGUAGE {language}']
    if senses:
        lines.append('TERMS WITH SEVERAL STORED SENSES (write the ID that fits, or a more exact term):')
        lines += [f'  {label}: {", ".join(ids)}' for label, ids in senses[:MOST_SENSES]]
    for row in passages:
        lines.append(f'=== {number(row)} ===\n' + join_lines(row['text']))
        if row.get('layout_text'):
            lines.append('Layout of the page (its columns can be the columns of one table):\n' + row['layout_text'])
    return '\n'.join(lines) + '\n'


def pattern(words):
    """A pattern for words that allows line ends, a hyphen at a line end and other quote marks between them."""
    parts = []
    for word in words.split():
        chars = [r'[\'\u2018\u2019]' if c in "'\u2018\u2019" else r'["\u201c\u201d]' if c in '"\u201c\u201d' else re.escape(c)
                 for c in word]
        parts.append(r'(?:-\s*\n\s*)?'.join(chars))
    return r'\s+'.join(parts)


def find_quote(quote, text):
    """The exact span of the page for a quote, with single spaces, or None."""
    quote = quote.strip().strip('"\u201c\u201d')
    ends = [part.strip() for part in re.split(r'\s*(?:\.\.\.|\u2026)\s*', quote)]
    span = len(ends) == 2 and all(ends)
    if span:
        found = re.search(pattern(ends[0]) + r'(.{0,%d}?)' % LONGEST_QUOTE + pattern(ends[1]), text, re.S | re.I)
    else:
        found = re.search(pattern(quote), text, re.S | re.I)
    if not found:
        return None
    words = found[0]
    if span and not re.search(r'[.;:!?)\]"\u201d]\s*$', words):
        # The last words of the curator stand in the middle of a sentence: end the quote at a sentence end.
        cut = re.match(r'(.{40,}[.;])\s+\S+(?:\s+\S+){0,3}\s*$', words, re.S)
        rest = re.match(r'[^.;\n]*(?:\n(?!\s*\n)[^.;\n]*){0,3}[.;](?=\s|$)', text[found.end():])
        words = cut[1] if cut else words + rest[0] if rest and len(rest[0]) <= LONGEST_REST else words
    words = re.sub(r'\s+', ' ', re.sub(r'(?<=[a-z])-\s*\n\s*(?=[a-z])', '', words)).strip()
    before = text[max(0, found.start() - 1):found.start()]
    if before in ('"', '\u201c') and (words.count('"') % 2 or words.count('\u201d') > words.count('\u201c')):
        words = before + words          # the quote starts inside a pair of quote marks
    return words


def build(source_id, lines, passages, entities, language='und', valid_from=None):
    """(records, problems) of the lines of one source."""
    pages = {number(row): row for row in passages}
    key, own = source_key(source_id), {}
    data = dict(entities=[], meanings=[], forms=[], facts=[], rules=[])
    problems, meanings, forms, facts, rules = [], defaultdict(list), set(), set(), {}
    kinds, line_of, short = dict(entities.kinds), {}, set()     # line_of: meaning ID -> line number

    def note(line, error, text):
        problems.append(dict(line=line, status='note', error=error, text=text[:LONGEST_LINE]))

    def resolve(term, kind=None):
        """The ID of a term. A term without an entity gives a new entity when its line states a kind."""
        named = own.get(fold(term)) or own.get(singular(fold(term)))
        if named:
            return named
        found = entities.find(term)
        if len(found) > 1:
            raise ValueError(f'"{term}" has several stored senses: {", ".join(sorted(found))}')
        if found:
            return found.pop()
        if kind is None:
            raise ValueError(f'"{term}" has no M line and no stored entity')
        name = entity_name(term)
        if not name:
            raise ValueError(f'"{term}" needs an English term')
        ident = term if term.startswith('se:') else 'se:' + name
        if not any(row['entity_id'] == ident for row in data['entities']):
            data['entities'].append(dict(entity_id=ident, kind=kind, status='active'))
        return ident

    parsed = []
    for count, line in enumerate(lines, 1):
        if not line.strip() or line.startswith('#'):
            continue
        cells = [cell.strip() for cell in line.strip().split('||')]
        letter = cells[0]
        try:
            if letter not in FIELDS:
                raise ValueError('the line starts with M, F or R')
            if len(cells) > FIELDS[letter] or len(cells) < FIELDS[letter] - (letter == 'M'):
                raise ValueError(f'{letter} has {FIELDS[letter]} fields, found {len(cells)}')
            page = int(re.sub(r'\D', '', cells[1]) or -1)
            if page not in pages:
                raise ValueError(f'page {cells[1]} is not in the reading file')
            parsed.append((count, letter, pages[page], cells[2:]))
        except ValueError as error:
            problems.append(dict(line=count, error=str(error), text=line.strip()[:200]))
    # The M lines come first: they declare the entities that the facts use.
    for count, letter, row, cells in sorted(parsed, key=lambda item: item[1] != 'M'):
        ident = row['passage_id']
        try:
            if letter == 'M':
                term, english, kind, quote, *more = cells
                if term in entities.kinds and english:
                    term, english = english, term          # the ID stands in the term field
                stored = english if english in entities.kinds else None
                if kind not in KINDS:
                    raise ValueError(f'the kind is class, concept or individual, found "{kind}"')
                entity = stored or resolve(english or term, kind)
                if stored:
                    english = ''
                if kinds.setdefault(entity, kind) not in (None, kind):
                    note(count, f'the line gives the kind {kind}, and {entity} has the kind {kinds[entity]}: the first kind stays',
                         ' || '.join(cells))
                definition = (find_quote(quote, row['text']) or row.get('layout_text')
                              and find_quote(quote, row['layout_text']) or None) if quote else ''
                if definition and (definition.endswith(',') or len(definition.split()) < 3 and language != 'ja'):
                    note(count, 'the quote is no definition (fewer than 3 words or a comma at its end): the term stays without it',
                         quote)
                    definition = ''
                if definition is None:
                    problems.append(dict(line=count, error='the quote is not on the page: the term stays without a definition',
                                         text=quote[:200]))
                    definition = ''
                for label in filter(None, (term, english)):
                    own.setdefault(fold(label), entity)
                name = f'm-se-{slug(entity.split(":", 1)[1]) if not english and not slug(term) else slug(english or term)}-{key}'
                same = [m for m in meanings[entity] if not definition or fold(m['definition']) in ('', fold(definition))]
                known = same[0] if same else None
                if known is None:
                    if meanings[entity]:
                        first = meanings[entity][0]
                        note(count, f"{entity} has another definition in line {line_of[first['meaning_id']]}: both definitions stay",
                             f"{first['definition']} | {definition}")
                    name = next(ident for ident in (name if n == 1 else f'{name}-{n}' for n in itertools.count(1))
                                if ident not in line_of)
                    known = dict(
                        meaning_id=name, entity_id=entity, domain_id='software-engineering', definition=definition,
                        definition_kind='textual', authority='domain_passage', passage_id=ident)
                    line_of[name] = count
                    meanings[entity].append(known)
                    data['meanings'].append(known)
                elif definition and not known['definition']:
                    known.update(definition=definition, passage_id=ident)
                written = [(term, language, 'canonical')]
                if english and fold(english) != fold(term):
                    written.append((english, 'en', 'canonical'))
                untyped = []
                for form in filter(None, (part.strip() for part in (more[0] if more else '').split(';'))):
                    stated = re.fullmatch(rf"(.*\S)\s*=\s*({'|'.join(OTHER_FORMS)})", form, re.I)
                    form = stated[1] if stated else form
                    if not stated:
                        untyped.append(form)
                    if len(form) < 9 and sum(c.isupper() for c in form) > 1:
                        short.add(known['meaning_id'])
                    written.append((form, language, stated[2].lower() if stated else 'synonym'))
                if untyped:
                    note(count, 'the line states no type of these forms: each one is stored as synonym', '; '.join(untyped))
                for form, tongue, form_type in written:
                    if form_type == 'canonical' and (known['meaning_id'], tongue) in forms:
                        form_type = 'synonym'
                    if (known['meaning_id'], fold(form), tongue) in forms:
                        continue
                    forms |= {(known['meaning_id'], fold(form), tongue)} | (
                        {(known['meaning_id'], tongue)} if form_type == 'canonical' else set())
                    data['forms'].append(dict(meaning_id=known['meaning_id'], written_form=form, language=tongue,
                                              form_type=form_type))
            elif letter == 'F':
                if cells[1] not in PREDICATES:
                    raise ValueError(f'the predicate is one of {", ".join(PREDICATES)}, found "{cells[1]}"')
                triple = resolve(cells[0]), PREDICATES[cells[1]], resolve(cells[2])
                if triple[0] == triple[2]:
                    raise ValueError('subject and object are the same entity')
                if triple not in facts:
                    facts.add(triple)
                    data['facts'].append(dict(triple=list(triple), object_kind='entity', passage_id=ident))
            else:
                if not all(cells):
                    raise ValueError('a rule needs a condition and an action')
                name = 'rule-se-' + '-'.join(slug(cells[1]).split('-')[:7]) + '-' + key
                rules[name] = rules.get(name, 0) + 1
                data['rules'].append(dict(
                    rule_id=name if rules[name] == 1 else f'{name}-{rules[name]}', version=1, kind='case', stratum=0,
                    priority=0, condition=cells[0], action=cells[1], passage_id=ident,
                    **(dict(valid_from=valid_from) if valid_from else {})))
        except ValueError as error:
            problems.append(dict(line=count, error=str(error), text=' || '.join(cells)[:200]))
    # A term without a definition stays only when a fact links it or the page gives a short form with capital letters.
    linked = {term for fact in data['facts'] for term in (fact['triple'][0], fact['triple'][2])}
    loose = {m['meaning_id'] for m in data['meanings']
             if not m['definition'] and m['entity_id'] not in linked and m['meaning_id'] not in short}
    for meaning in data['meanings']:
        if meaning['meaning_id'] in loose:
            problems.append(dict(line=line_of[meaning['meaning_id']], error='no definition, no fact and no short form with '
                                 'capital letters: the term stays out of the records', text=meaning['entity_id']))
    data['meanings'] = [m for m in data['meanings'] if m['meaning_id'] not in loose]
    data['forms'] = [f for f in data['forms'] if f['meaning_id'] not in loose]
    used = linked | {m['entity_id'] for m in data['meanings']}
    data['entities'] = [e for e in data['entities'] if e['entity_id'] in used]
    return data, sorted(problems, key=lambda p: p['line'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=('packet', 'compile'))
    parser.add_argument('source', nargs='+', help='source IDs')
    parser.add_argument('--selection', type=Path, required=True, help='folder of the selection files')
    parser.add_argument('--pages', type=Path, required=True, help='folder of the page files')
    parser.add_argument('--entities', type=Path, required=True, help='entities.jsonl')
    parser.add_argument('--packets', type=Path, help='packet: output folder')
    parser.add_argument('--lines', type=Path, help='compile: folder of the files ID.txt')
    parser.add_argument('--records', type=Path, help='compile: output folder')
    parser.add_argument('--valid-from', help='compile: date of the rules, YYYY-MM-DD')
    parser.add_argument('--done', action='store_true', help='compile: write the marker ID.done')
    args = parser.parse_args(argv)
    if args.action == 'packet' and not args.packets or args.action == 'compile' and not (args.lines and args.records):
        parser.error('packet needs --packets; compile needs --lines and --records')
    entities = Entities(read_jsonl(args.entities))
    for source_id in args.source:
        title, language, passages = read_selection(args.selection, args.pages, source_id)
        if args.action == 'packet':
            args.packets.mkdir(parents=True, exist_ok=True)
            text = packet(source_id, title, language, passages, entities)
            (args.packets / f'{source_id}.txt').write_text(text, encoding='utf-8')
            print(json.dumps(dict(source_id=source_id, characters=len(text))))
            continue
        lines = (args.lines / f'{source_id}.txt').read_text(encoding='utf-8').splitlines()
        data, problems = build(source_id, lines, passages, entities, language, args.valid_from)
        args.records.mkdir(parents=True, exist_ok=True)
        path = args.records / f'{source_id}.records.json'
        part = path.with_suffix('.part')
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        part.replace(path)
        if args.done:
            (args.records / f'{source_id}.done').touch()
        print(json.dumps(dict(source_id=source_id, **{name: len(rows) for name, rows in data.items()},
                              with_definition=sum(bool(m['definition']) for m in data['meanings']),
                              notes=sum(p.get('status') == 'note' for p in problems), problems=problems),
                         ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)

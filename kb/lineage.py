"""Kinds of a statement, and the original publications behind a list of source records. No function reads a file.

A second edition, a copy or a reprint repeats its original. It gives no independent support for a statement.
"""
import re
import unicodedata

# Kind of a statement: the label that a report shows.
KINDS = {'observation': 'Observation', 'measurement': 'Measurement', 'assumption': 'Assumption', 'calculation': 'Calculation',
         'inference': 'Inference', 'rationale': 'Rationale', 'recommendation': 'Recommendation',
         'owner_decision': 'Owner decision', 'effect': 'Effect', 'source': 'Source claim', 'quotation': 'Quotation',
         'paraphrase': 'Paraphrase', 'translation': 'Translation'}
# The author of the record made these statements from other statements. They are no source of a fact.
NO_SOURCE = {'assumption', 'inference', 'rationale', 'recommendation', 'calculation', 'owner_decision'}
NOT_STATED = {'unknown', 'none', 'n/a', 'not stated'}

# Words of an edition mark in the text form of _plain: small letters, and NFKC turns the sign of 2.ª into a letter.
EDITION = (r'(?:edition|edn|ed|édition|éd|edici[oó]n|edizione|edi[cç][aã]o|auflage|aufl|ausgabe|uitgave|druk|'
           r'utgave|upplaga|wydanie|издание|изд)\b\.?')
ORDINAL = (r'(?:\d+(?:[.-]?(?:[a-zè]{1,3}|°|е|ое)\.?|\.)|\d{4}|first|second|third|fourth|fifth|sixth|seventh|'
           r'eighth|ninth|tenth|eleventh|twelfth|'
           r'(?:twen|thir|for|fif)ty-(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)|'
           r'zweite|dritte|vierte|fünfte|deuxième|troisième|quatrième|segunda|tercera|'
           r'cuarta|terceira|quarta|seconda|terza|второе|третье)')
CHANGED = (r'(?:revised|new|updated|enlarged|expanded|corrected|extended|neue|überarbeitete|erweiterte|aktualisierte|verbesserte|'
           r'korrigierte|revue|corrigée|augmentée|revisada|ampliada|actualizada|riveduta|aggiornata|ampliata|revista|'
           r'and|und|et|y|e)')
YEAR = r'(?:,?\s+\(?\d{4}\)?)?'
SPACE = r'[\s,;:(\[\u2013\u2014-]+'
# A mark that names an edition. A year after the colon in the number of a standard is one too.
MARK = re.compile(
    rf'(?:(?<=\d):\d{{4}}|{SPACE}(?:{ORDINAL},?\s*(?:{CHANGED},?\s+){{0,4}}{EDITION}|{CHANGED}\s+{EDITION}|\d+/e'
    rf'|{EDITION}\s*(?:\d+(?:\.\d+)*(?:-?[a-zе]{{1,2}})?|[ivxl]+|[a-z]\d{{0,2}})'
    r'|(?:revision|version|rev\.?)(?:\s+(?:\d+(?:\.\d+)*[a-z]?|[a-z]\d{0,2})|\d+(?:\.\d+)*[a-z]?)|rev\.[a-z])'
    rf'{YEAR}|{SPACE}?(?:第\s*[\d一二三四五六七八九十]+\s*版|修订版|改訂版|제?\s*\d+\s*판))\s*[)\]]?$')
# The end of a title that can be an edition mark or a part of the name, such as V8, (2024) or "student edition".
OPEN_MARK = re.compile(
    rf'(?:(?<=\d)-(?:19|20)\d\d|{SPACE}(?:v(?:er)?\.?\s?\d+(?:\.\d+)*|issue\s+\d+|\d{{1,2}}e|(?:revision|version)\s+[ivxl]+){YEAR}'
    rf'|\s*[(\[]\s*(?:19|20)\d\d|\s*[,;:(\[\u2013\u2014]\s*(?:[^\s\d,;:()\[\]]+\s+){{1,5}}{EDITION}{YEAR}'
    rf'|{SPACE}(?:{ORDINAL}|\d+)\s+(?:[^\s\d,;:()\[\]]+\s+){{0,4}}{EDITION}{YEAR})\s*[)\]]?$')
# The number of a part belongs to the name, also before an edition mark.
PART_NUMBER = re.compile(r'\b(part|volume|vol|book|teil|band|tome|partie|parte|том|часть)\.?\s+(\d+|[ivxl]+)\b\.?')
MARK_LENGTH = 160  # A mark is shorter. The search reads this part at the end of the title only.
# Records of one kind with several IDs in one publication.
PARTS = {'passage', 'statement', 'section', 'media', 'resource', 'discovery'}
# The edition field of a test record names one run, and two runs are no two editions.
RUN = re.compile(r'\b(?:run|test|trial|sample|specimen|batch|lot)\b')


def kind(value):
    """The known kind of a text such as 'Owner-decision', or None."""
    if not isinstance(value, str):
        return None
    name = re.sub(r'[\s_-]+', '_', value.strip().lower())
    name = 'source' if name == 'source_claim' else name
    return name if name in KINDS else None


def _plain(value):
    """The text for a comparison, or '' for a value that is no text."""
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split()) if isinstance(value, str) else ''


def _ident(value):
    """An identifier with its letter case, or '' for a value that is no text and no integer."""
    return str(value).strip() if isinstance(value, (str, int)) and not isinstance(value, bool) else ''


def _texts(value):
    return [text for text in map(_plain, value if isinstance(value, (list, tuple)) else [value]) if text]


def _without(title, *marks):
    while True:
        end = title.rstrip(' .,;:')
        cut = max(0, len(end) - MARK_LENGTH)
        for mark in marks:
            shorter = (end[:cut] + mark.sub('', end[cut:])).rstrip(' .,;:-\u2013\u2014([')
            if shorter and shorter != end:
                break
        else:
            return title
        title = shorter


def title_key(value, exact=False):
    """The title for a comparison: without letter case, repeated spaces and the edition marks at its end.

    With exact, an end that can also be a part of the name stays, such as V8, (2024) or "student edition"."""
    return _without(PART_NUMBER.sub(r'\1_\2', _plain(value)), *([MARK] if exact else [MARK, OPEN_MARK]))


def _record(source):
    """The fields of one source record. The original that a passage names in provision_pin comes first.

    publication holds the document_id, title and issuer that a reader found beside a pin."""
    source = source if isinstance(source, dict) else {}
    if isinstance(source.get('publication'), dict):
        source = {**source['publication'], **source}
    pin = source.get('provision_pin')
    return {**source, **{key: value for key, value in pin.items() if value not in (None, '')}} if isinstance(pin, dict) else source


def states_publication(source):
    """True when a source record names a publication or its original. An ID of a record alone names none."""
    record = _record(source)
    return bool(_ident(record.get('document_id')) or _ident(record.get('sha256')) or _plain(record.get('title'))
                or _texts(record.get('derived_from')))


def states_identity(source):
    """True when a source record holds a field that can connect it with another record."""
    record = _record(source)
    return bool(_ident(record.get('id')) or states_publication(source))


def originals(sources, links=()):
    """Group source records by their original publication: [{members, reasons, uncertain}], in the order of the records.

    members holds positions in sources. Records share an original when they have the same kb, kind and id, the same
    document_id or sha256, the same title with a shared issuer or author, or when derived_from (a text or a list) names
    the original. links holds further pairs: (position, position, reason).
    uncertain is true when the records leave the identity open. Such records count once:
    - the same title without an issuer or author to compare
    - titles that agree only without an end that can be a part of the name (OPEN_MARK)
    - the same title and issuer or author, but another document_id, another id without another edition, or another test run
    - a name in derived_from that several publications have.
    A record with several originals joins the first one that the list holds, and these originals stay separate.
    """
    records = [_record(source) for source in sources]
    # root connects the records that count once. sure connects them without the doubtful pairs.
    root, sure, reasons = list(range(len(records))), list(range(len(records))), {}

    def find(index, tree=root):
        while tree[index] != index:
            tree[index] = tree[tree[index]]
            index = tree[index]
        return index

    def join(one, other, reason, unclear=False):
        if not unclear:
            low, high = sorted((find(one, sure), find(other, sure)))
            sure[high] = low
        low, high = sorted((find(one), find(other)))
        notes = reasons.setdefault(low, [])
        if low != high:
            root[high] = low
            notes += [note for note in reasons.pop(high, []) if note not in notes]
        if reason not in notes:
            notes.append(reason)

    first, names, open_names, titles, exact, parties, named = {}, {}, {}, {}, [], [], {}
    for index, record in enumerate(records):
        title, ident, document = title_key(record.get('title')), _ident(record.get('id')), _ident(record.get('document_id'))
        exact.append(title_key(record.get('title'), True))
        place = [_ident(record.get(key)) for key in ('kb', 'kind')]
        party = {key: {part.strip() for text in _texts(record.get(key)) for part in text.split(';')} - {'', *NOT_STATED}
                 for key in ('issuer', 'author')}
        parties.append(party)
        keys = [('same record', ('id', *place, ident))] if ident else []
        keys += [(f'same {key}', (key, _ident(record.get(key)).lower() if key == 'sha256' else document))
                 for key in ('document_id', 'sha256') if _ident(record.get(key))]
        for reason, key in keys:
            if key in first:
                join(first[key], index, reason)
            first.setdefault(key, index)
        if title:
            titles.setdefault(title, []).append(index)
            open_names.setdefault(title, []).append(index)
            for key in party:
                for name in sorted(party[key]):
                    named.setdefault((key, title, name), []).append(index)
        for name in {_plain(ident), _plain(document), _plain(':'.join((*place, ident))) if ident else '', exact[-1]} - {''}:
            names.setdefault(name, []).append(index)
    for one, other, reason in links:
        join(one, other, reason)

    def differing(rows):
        """True when records with one title and one issuer or author state that they can be different publications."""
        documents, runs, idents = set(), set(), {}
        for row in rows:
            record, group = records[row], find(row, sure)
            edition = tuple(_plain(str(record.get(key) or '')) for key in ('edition', 'revision'))
            if _ident(record.get('document_id')):
                documents.add(group)
            if RUN.search(edition[0]):
                runs.add(edition[0])
            if _ident(record.get('id')) and _plain(record.get('kind')) not in PARTS:
                mark = (*(_ident(record.get(key)) for key in ('kb', 'kind')), _plain(record.get('title')), edition)
                idents.setdefault(mark, set()).add(group)
        return (len({exact[row] for row in rows}) > 1 or len(documents) > 1 or len(runs) > 1
                or any(len(groups) > 1 for groups in idents.values()))

    unclear = {key: differing(rows) for key, rows in named.items() if len(rows) > 1}
    for (key, title, name), rows in named.items():
        for row in rows[1:]:
            join(rows[0], row, f'same title and {key}', unclear[key, title, name])

    # Records with one original come first, so a record with several originals finds the group of each original.
    shared, reason = {}, 'derived from the same original'
    derived = [(index, _texts(record.get('derived_from'))) for index, record in enumerate(records)]
    for index, origin in sorted(derived, key=lambda row: len(row[1]) > 1):
        found = [(names.get(name) or names.get(title_key(name, True)), open_names.get(title_key(name), ())) for name in origin]
        targets = [([row for row in stated or other if row != index], not stated) for stated, other in found]
        target, doubt = next((pair for pair in targets if pair[0]), (None, False))
        known = next(((shared[title_key(name)], title_key(name, True)) for name in origin if title_key(name) in shared), None)
        if target:
            groups = {find(row) for row in target}
            if find(index) not in groups or len(groups) == 1:
                join(target[0], index, reason, doubt or len(groups) > 1)
        elif known is not None:
            join(known[0][0], index, reason, known[0][1] != known[1])
        for name in origin:
            shared.setdefault(title_key(name), (index, title_key(name, True)))

    def differ(one, other):
        both = [key for key in ('issuer', 'author') if parties[one][key] and parties[other][key]]
        return bool(both) and not any(parties[one][key] & parties[other][key] for key in both)

    # Records of one title without a field to compare form one group, unless this joins two publications that differ.
    for rows in titles.values():
        groups = {}
        for row in rows:
            groups.setdefault(find(row), []).append(row)
        merged = []
        for members in groups.values():
            place = next((other for other in merged if not any(differ(a, b) for a in other for b in members)), None)
            if place is None:
                merged.append(members)
            else:
                join(place[0], members[0], 'same title, and a record lacks an issuer or author to compare', True)
                place += members

    result = {}
    for index in range(len(records)):
        result.setdefault(find(index), []).append(index)
    return [dict(members=members, reasons=reasons.get(group, []), uncertain=len({find(row, sure) for row in members}) > 1)
            for group, members in result.items()]

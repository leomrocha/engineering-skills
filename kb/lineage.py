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

ORDINAL = (r'(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|'
           r'revised|new|updated)')
# An edition mark follows a space, a comma or an opening bracket. A year after the number of a standard is one too.
MARK = re.compile(
    rf'(?:(?<=\d):\d{{4}}|[\s,(\[]+(?:{ORDINAL}\s+(?:edition|ed\.?)'
    r'|(?:edition|revision|version|ed\.|rev\.?)(?:\s+(?:\d+(?:\.\d+)*[a-z]?|[a-z]\d{0,2})|\d+(?:\.\d+)*[a-z]?)'
    r'|rev\.[a-z]|v(?:er)?\.?\s?\d+(?:\.\d+)*)(?:,?\s+\(?\d{4}\)?)?)\s*[)\]]?$')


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


def title_key(value):
    """The title for a comparison: without letter case, repeated spaces and the edition marks at its end."""
    title = _plain(value)
    while True:
        shorter = MARK.sub('', title.rstrip(' .,;:')).rstrip(' .,;:-\u2013\u2014([')
        if not shorter or shorter == title:
            return title
        title = shorter


def _record(source):
    """The fields of one source record. The original that a passage names in provision_pin comes first."""
    source = source if isinstance(source, dict) else {}
    pin = source.get('provision_pin')
    return {**source, **{key: value for key, value in pin.items() if value not in (None, '')}} if isinstance(pin, dict) else source


def states_identity(source):
    """True when a source record holds a field that can connect it with another record."""
    record = _record(source)
    return bool(any(_ident(record.get(key)) for key in ('id', 'document_id', 'sha256')) or _plain(record.get('title'))
                or _texts(record.get('derived_from')))


def originals(sources, links=()):
    """Group source records by their original publication: [{members, reasons, uncertain}], in the order of the records.

    members holds positions in sources. Records share an original when they have the same kb, kind and id, the same
    document_id or sha256, the same title with a shared issuer or author, or when derived_from (a text or a list) names
    the original. links holds further pairs: (position, position, reason).
    uncertain is true when the records leave the identity open: the same title without an issuer or author to compare, or
    a name in derived_from that several publications have. Such records count once. A record with several originals joins
    the first one that the list holds, and these originals stay separate.
    """
    records = [_record(source) for source in sources]
    root, reasons, uncertain = list(range(len(records))), {}, set()

    def find(index):
        while root[index] != index:
            root[index] = root[root[index]]
            index = root[index]
        return index

    def join(one, other, reason, unclear=False):
        low, high = sorted((find(one), find(other)))
        notes = reasons.setdefault(low, [])
        if low != high:
            root[high] = low
            notes += [note for note in reasons.pop(high, []) if note not in notes]
            if high in uncertain:
                uncertain.discard(high)
                uncertain.add(low)
        if reason not in notes:
            notes.append(reason)
        if unclear:
            uncertain.add(low)

    first, names, titles, parties = {}, {}, {}, []
    for index, record in enumerate(records):
        title, ident, document = title_key(record.get('title')), _ident(record.get('id')), _ident(record.get('document_id'))
        place = [_ident(record.get(key)) for key in ('kb', 'kind')]
        party = {key: {part.strip() for text in _texts(record.get(key)) for part in text.split(';')} - {'', *NOT_STATED}
                 for key in ('issuer', 'author')}
        parties.append(party)
        keys = [('same record', ('id', *place, ident))] if ident else []
        keys += [(f'same {key}', (key, _ident(record.get(key)).lower() if key == 'sha256' else document))
                 for key in ('document_id', 'sha256') if _ident(record.get(key))]
        keys += [(f'same title and {key}', ('title', title, name)) for key in party for name in sorted(party[key]) if title]
        for reason, key in keys:
            if key in first:
                join(first[key], index, reason)
            first.setdefault(key, index)
        if title:
            titles.setdefault(title, []).append(index)
        for name in {_plain(ident), _plain(document), _plain(':'.join((*place, ident))) if ident else '', title} - {''}:
            names.setdefault(name, []).append(index)
    for one, other, reason in links:
        join(one, other, reason)

    # Records with one original come first, so a record with several originals finds the group of each original.
    shared, reason = {}, 'derived from the same original'
    derived = [(index, _texts(record.get('derived_from'))) for index, record in enumerate(records)]
    for index, origin in sorted(derived, key=lambda row: len(row[1]) > 1):
        targets = [[row for row in names.get(name) or names.get(title_key(name), ()) if row != index] for name in origin]
        target = next((rows for rows in targets if rows), None)
        known = next((shared[title_key(name)] for name in origin if title_key(name) in shared), None)
        if target:
            groups = {find(row) for row in target}
            if find(index) not in groups:
                join(target[0], index, reason, len(groups) > 1)
        elif known is not None:
            join(known, index, reason)
        for name in origin:
            shared.setdefault(title_key(name), index)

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
    return [dict(members=members, reasons=reasons.get(group, []), uncertain=group in uncertain)
            for group, members in result.items()]

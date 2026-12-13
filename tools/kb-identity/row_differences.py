"""Compare complete rows without changing their fields or assigning revision authority."""
import json
from math import isnan
from struct import pack
from row_write import TIME_COLUMNS


def row_difference(columns, before, after):
    """Return (status, changed fields) for records already matched by type, key and version.

    columns is the complete schema shared by both sides, verified by the adapter.
    Any unmapped field, non-SQLite scalar, or non-processing difference needs review.
    """
    expected = set(columns)
    if not expected or set(before) != expected or set(after) != expected:
        return 'unresolved', tuple(sorted((expected ^ set(before)) | (expected ^ set(after))))
    scalars = (type(None), int, float, str, bytes)
    if any(type(v) not in scalars for row in (before, after) for v in row.values()):
        raise ValueError('expected original SQLite scalar values')
    changed = tuple(sorted(k for k in expected if _cell(before[k]) != _cell(after[k])))
    if not changed:
        return 'exact repeat', changed
    if set(changed) <= set(TIME_COLUMNS):
        return 'processing-only change', changed
    return 'unresolved', changed


def _cell(value):
    """Lossless JSON cell, including the sign of zero; the tag supplies the storage class."""
    kind = type(value)
    if value is None:
        return ('null', None)
    if kind is int and -(2**63) <= value < 2**63:
        return ('integer', str(value))
    if kind is float and not isnan(value):
        return ('real', pack('>d', value).hex())
    if kind is str:
        return ('text', value)
    if kind is bytes:
        return ('blob', value.hex())
    raise ValueError('expected an observed SQLite storage class')


def record_order(database, table, key, version=()):
    """Deterministic storage-class and encoded-value order for comparison receipts."""
    if not all(type(name) is str and name for name in (database, table)):
        raise ValueError('missing typed record target')
    return database, table, tuple(map(_cell, key)), tuple(map(_cell, version))


def record_receipt(records):
    """Encode (database, table, key, version, field mapping) rows into canonical JSON bytes.

    Call separately for each comparison side. Conflicting rows on one side stop
    publication. A difference between sides remains available to row_difference.
    """
    rows = {}
    for database, table, key, version, fields in records:
        identity = record_order(database, table, key, version)
        if not all(type(name) is str for name in fields):
            raise ValueError('expected SQLite column names')
        values = tuple((name, _cell(fields[name])) for name in sorted(fields))
        if identity in rows and rows[identity] != values:
            raise ValueError(f'conflicting rows for typed key and version {identity!r}')
        rows[identity] = values
    return json.dumps(sorted(rows.items()), separators=(',', ':'), ensure_ascii=True).encode('ascii')

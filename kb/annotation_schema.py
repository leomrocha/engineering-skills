"""Versioned public engineering annotation validation and projection."""
from __future__ import annotations

import json

# Version 1 common fact annotations use closed field shapes. Unknown producer fields
# remain private unless one exact alias explicitly configures an extension.
ANNOTATION_SCHEMA_VERSION = 1
PUBLIC_COMMON_ANNOTATION_KEYS = {
    'schema_version', 'quantities', 'ratio', 'numbers', 'unit', 'evidence_role', 'source__locator',
    'source', 'dimensions', 'coordinates', 'reference_frame', 'orientation', 'datum', 'edition', 'page',
    'figure', 'figure_role', 'axis', 'axis_scope', 'source_scope', 'table', 'passage', 'media',
    'operating_conditions', 'verification_status', 'unresolved', 'applicability', 'exceptions',
    'validity_period', 'source__language', 'source_evidence',
}
PUBLIC_LEGACY_ANNOTATION_KEYS = {
    'confidence', 'mapping_date', 'mapping_justification', 'printed_scale', 'printed_values',
    'punctuation_review', 'source_id', 'span_language', 'unit_status', 'view',
}
ANNOTATION_STATUS = {'source_reported', 'measured', 'calculated', 'assumed', 'verified', 'unresolved', 'unknown'}
VERSIONED_ANNOTATION_FIELDS = {
    'quantities', 'ratio', 'numbers', 'unit', 'evidence_role', 'source__locator', 'source', 'dimensions',
    'coordinates', 'reference_frame', 'orientation', 'datum', 'edition', 'page', 'figure', 'figure_role',
    'axis', 'axis_scope', 'source_scope', 'table', 'passage', 'media', 'operating_conditions',
    'verification_status', 'unresolved', 'applicability', 'exceptions', 'validity_period', 'source__language', 'source_evidence',
}


def _annotation_text(value):
    return isinstance(value, str) and bool(value.strip())


def _annotation_number(value):
    import math
    if type(value) not in (int,float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _annotation_object(value, required=(), optional=()):
    return (isinstance(value, dict) and set(required) <= value.keys()
            and value.keys() <= set(required) | set(optional))


def _annotation_ratio(value):
    if isinstance(value, list) and len(value) == 2:
        numerator, denominator = value
    elif _annotation_object(value, ('numerator', 'denominator'), ('dimension', 'status')):
        numerator, denominator = value['numerator'], value['denominator']
    else:
        return False
    return (_annotation_number(numerator) and _annotation_number(denominator) and denominator != 0 and
            ('dimension' not in value or _annotation_text(value['dimension'])) and
            ('status' not in value or isinstance(value['status'], str) and value['status'] in ANNOTATION_STATUS))


def _annotation_locator(value):
    keys = ('source_id', 'document_id', 'edition', 'page', 'physical_page', 'printed_page', 'secondary_printed_page', 'figure', 'table',
            'passage', 'passage_locator', 'locator', 'coordinate_origin', 'bbox')
    if not _annotation_object(value, (), keys) or not value:
        return False
    for key, item in value.items():
        if key == 'bbox':
            if (not _annotation_object(item, ('l', 't', 'r', 'b', 'coord_origin')) or
                    not all(_annotation_number(item[axis]) for axis in ('l', 't', 'r', 'b')) or
                    not _annotation_text(item['coord_origin'])):
                return False
        elif key in {'page', 'physical_page', 'printed_page', 'figure', 'table'}:
            if not (type(item) is int and item >= 0 or _annotation_text(item)):
                return False
        elif key == 'secondary_printed_page':
            if item is not None and not (type(item) is int and item >= 0 or _annotation_text(item)):
                return False
        elif not _annotation_text(item):
            return False
    return True


def _annotation_quantity(value):
    fields = ('value', 'unit', 'status', 'range', 'ratio', 'tolerance', 'uncertainty', 'evidence_role', 'source__locator')
    if not _annotation_object(value, ('name',), fields) or not _annotation_text(value['name']):
        return False
    if 'value' in value and not (_annotation_text(value['value']) or _annotation_number(value['value'])):
        return False
    if 'unit' in value and not _annotation_text(value['unit']):
        return False
    if 'status' in value and (not isinstance(value['status'], str) or value['status'] not in ANNOTATION_STATUS):
        return False
    if 'range' in value and (not isinstance(value['range'], list) or len(value['range']) != 2
                             or not all(_annotation_number(v) for v in value['range'])
                             or value['range'][0] > value['range'][1]):
        return False
    if 'ratio' in value and not _annotation_ratio(value['ratio']):
        return False
    for key in ('tolerance', 'uncertainty'):
        if key in value and not (_annotation_number(value[key]) or
                _annotation_object(value[key], ('value',), ('unit',)) and _annotation_number(value[key]['value'])
                and ('unit' not in value[key] or _annotation_text(value[key]['unit']))):
            return False
    if 'evidence_role' in value and not _annotation_text(value['evidence_role']):
        return False
    return 'source__locator' not in value or _annotation_locator(value['source__locator'])


def _annotation_records(value, required, optional=(), validators=None):
    if not isinstance(value, list):
        return False
    validators = validators or {}
    return all(_annotation_object(item, required, optional) and
               all(validators.get(key, _annotation_text)(item[key]) for key in item) for item in value)


def _source_evidence(value):
    required = ('source_id', 'passage_id')
    optional = ('candidate_passage_locator', 'physical_pdf_page', 'printed_page', 'docling_text',
                'representation', 'cited_reference_as_printed', 'cited_reference_resolved', 'attribution_note')
    if not _annotation_object(value, required, optional):
        return False
    for name, field in value.items():
        if name == 'physical_pdf_page':
            if type(field) is not int or field < 1:
                return False
        elif name == 'printed_page' and type(field) is int and field >= 0:
            continue
        elif name == 'cited_reference_resolved':
            if type(field) is not bool:
                return False
        elif not _annotation_text(field):
            return False
    return True


def _coordinate(value):
    return _annotation_records([value], ('axis', 'value'), ('unit', 'reference_frame', 'datum', 'status'),
                               {'value': lambda v: _annotation_text(v) or _annotation_number(v)})


# Lists whose entries stand alone: one entry with an invalid form takes no other entry out of the reply.
ENTRY_VALIDATORS = {'quantities': _annotation_quantity, 'dimensions': _annotation_quantity, 'coordinates': _coordinate}


def _invalid_entries(key, entries):
    """The positions of the entries of a field of ENTRY_VALIDATORS that have no valid form."""
    return [position for position, entry in enumerate(entries) if not ENTRY_VALIDATORS[key](entry)]


def _public_names(annotations):
    """annotations with the public name of each key kb:NAME that an earlier table import stored, for example unit for
    kb:unit. A key that the record holds under its public name keeps that value."""
    names = {key: key.removeprefix('kb:') for key in annotations}
    return {**{name: annotations[key] for key, name in names.items()
               if name != key and name in PUBLIC_COMMON_ANNOTATION_KEYS | PUBLIC_LEGACY_ANNOTATION_KEYS},
            **annotations}


def public_annotations(value, extensions=None):
    """Return versioned common fields and explicitly visible alias extensions. A stored key kb:NAME of a common field
    gives the field NAME (_public_names). annotations_withheld gives, for each field of quantities, dimensions and
    coordinates with an entry of an invalid form, a sentence with the count and the positions of the entries that the reply
    leaves out."""
    if not value:
        return None
    try:
        annotations = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None
    if not isinstance(annotations, dict):
        return None
    annotations = _public_names(annotations)
    validators = {
        'schema_version': lambda x: type(x) is int and x == ANNOTATION_SCHEMA_VERSION,
        'quantities': lambda x: isinstance(x, list),
        'ratio': _annotation_ratio,
        'numbers': lambda x: isinstance(x, list) and bool(x) and all(_annotation_number(v) for v in x),
        'unit': _annotation_text,
        'source__locator': _annotation_locator,
        'source_evidence': _source_evidence,
        'source': lambda x: _annotation_locator(x) or _annotation_records(x, ('source_id',),
            ('edition', 'page', 'figure', 'table', 'passage', 'evidence_role', 'locator'),
            {'source_id': _annotation_text, 'edition': _annotation_text,
             'page': lambda v: _annotation_text(v) or type(v) is int and v >= 0,
             'figure': lambda v: _annotation_text(v) or type(v) is int and v >= 0,
             'table': lambda v: _annotation_text(v) or type(v) is int and v >= 0,
             'passage': _annotation_text, 'evidence_role': _annotation_text, 'locator': _annotation_text}),
        'dimensions': lambda x: isinstance(x, list),
        'coordinates': lambda x: isinstance(x, list),
        'reference_frame': lambda x: _annotation_text(x) or _annotation_object(x, ('name',), ('description',)) and
            _annotation_text(x['name']) and ('description' not in x or _annotation_text(x['description'])),
        'orientation': lambda x: _annotation_text(x) or _annotation_object(x, ('value',), ('unit', 'reference_frame')) and
            (_annotation_text(x['value']) or _annotation_number(x['value'])) and
            ('unit' not in x or _annotation_text(x['unit'])) and
            ('reference_frame' not in x or _annotation_text(x['reference_frame'])),
        'datum': lambda x: _annotation_text(x) or _annotation_object(x, ('name',), ('description', 'reference_frame')) and
            _annotation_text(x['name']) and ('description' not in x or _annotation_text(x['description'])) and
            ('reference_frame' not in x or _annotation_text(x['reference_frame'])),
        'edition': _annotation_text,
        'page': lambda x: _annotation_text(x) or type(x) is int and x >= 0,
        'figure': lambda x: _annotation_text(x) or type(x) is int and x >= 0 or
            _annotation_object(x, (), ('number', 'type', 'caption', 'axes', 'scale', 'legend', 'reference_lines')) and bool(x) and all(
                (k == 'axes' and isinstance(v, list) and all(_annotation_text(n) or
                    _annotation_object(n, ('axis', 'label'), ('unit', 'scale')) and
                    _annotation_text(n['axis']) and _annotation_text(n['label']) and
                    ('unit' not in n or _annotation_text(n['unit'])) and
                    ('scale' not in n or _annotation_text(n['scale'])) for n in v)) or
                (k == 'number' and (type(v) is int and v >= 0 or _annotation_text(v))) or
                (k in {'type','caption','scale'} and _annotation_text(v)) or
                (k in {'legend','reference_lines'} and (_annotation_text(v) or
                    isinstance(v, list) and all(_annotation_text(n) for n in v))) for k,v in x.items()),
        'figure_role': _annotation_text,
        'source_scope': _annotation_text,
        'axis': _annotation_text,
        'axis_scope': _annotation_text,
        'source__language': _annotation_text,
        'table': lambda x: _annotation_text(x) or type(x) is int and x >= 0,
        'passage': _annotation_text,
        'evidence_role': _annotation_text,
        'media': lambda x: _annotation_records(x, ('reference_id',),
            ('region', 'timestamp', 'description', 'kind', 'locator'), {'reference_id': _annotation_text, 'region': _annotation_text,
             'timestamp': lambda v: _annotation_number(v) or _annotation_text(v), 'description': _annotation_text,
             'kind': _annotation_text, 'locator': _annotation_locator}),
        'operating_conditions': lambda x: _annotation_records(x, ('name', 'value'),
            ('unit', 'status', 'evidence_role', 'source__locator'), {'value': lambda v: _annotation_text(v) or _annotation_number(v),
             'unit': _annotation_text, 'status': lambda v: isinstance(v, str) and v in ANNOTATION_STATUS, 'evidence_role': _annotation_text,
             'source__locator': _annotation_locator}),
        'verification_status': lambda x: isinstance(x, str) and x in ANNOTATION_STATUS,
        'unresolved': lambda x: isinstance(x, list) and all(_annotation_text(v) for v in x),
        'applicability': lambda x: _annotation_object(x, (), ('constraints', 'exceptions', 'valid_from', 'valid_until'))
            and bool(x) and all((k in {'constraints','exceptions'} and isinstance(v,list) and all(_annotation_text(n) for n in v))
                                or (k in {'valid_from','valid_until'} and _annotation_text(v)) for k,v in x.items()),
        'exceptions': lambda x: isinstance(x, list) and all(_annotation_text(v) for v in x),
        'validity_period': lambda x: _annotation_object(x, (), ('valid_from','valid_until')) and bool(x)
            and all(_annotation_text(v) for v in x.values()),
    }
    result, withheld = {}, {}
    for key in PUBLIC_LEGACY_ANNOTATION_KEYS:
        if key not in annotations:
            continue
        item = annotations[key]
        if key == 'printed_values':
            valid = isinstance(item, list) and all(isinstance(v, str) for v in item)
        elif key == 'punctuation_review':
            valid = isinstance(item, list)
            if valid:
                item = [{name: review[name] for name in ('location','readable_digits','unresolved')
                         if name in review and isinstance(review[name], str)} for review in item if isinstance(review, dict)]
        elif key == 'confidence':
            valid = _annotation_number(item)
        else:
            validator = validators.get(key)
            valid = validator(item) if validator else isinstance(item, str)
        if valid:
            result[key] = item
    schema_valid = ('schema_version' not in annotations or validators['schema_version'](annotations['schema_version']))
    for key, validator in validators.items():
        if key in VERSIONED_ANNOTATION_FIELDS and not schema_valid:
            continue
        if key in annotations and key not in result and validator(annotations[key]):
            found = annotations[key]
            if key in ENTRY_VALIDATORS:
                invalid = _invalid_entries(key, found)
                if invalid:
                    withheld[key] = (f'{len(invalid)} of {len(found)} entries of {key} have no valid form, so this reply does '
                                     f"not hold them: {', '.join(f'{key}[{position}]' for position in invalid)}.")
                    found = [entry for position, entry in enumerate(found) if position not in invalid]
                    if not found:
                        continue
            result[key] = found
    for key, spec in (extensions or {}).items():
        if not (isinstance(spec, dict) and spec.get('visible') is True and key in annotations):
            continue
        kind = spec.get('type')
        valid = {'string': _annotation_text, 'number': _annotation_number,
                 'boolean': lambda x: type(x) is bool,
                 'string_list': lambda x: isinstance(x,list) and all(_annotation_text(v) for v in x)}.get(kind)
        if valid and valid(annotations[key]):
            result[key] = annotations[key]
    if withheld:
        result['annotations_withheld'] = withheld
    versioned = VERSIONED_ANNOTATION_FIELDS & result.keys()
    if versioned:
        result['schema_version'] = ANNOTATION_SCHEMA_VERSION
    return result or None


def validate_annotation_fields(value):
    """Return invalid declared common fields for curation review using the API validators. An invalid entry of quantities,
    dimensions or coordinates has its position: ``quantities[1]``."""
    try:
        annotations = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return ['annotations']
    if not isinstance(annotations, dict):
        return ['annotations']
    annotations = _public_names(annotations)
    projected = public_annotations(annotations)
    projected = projected or {}
    declared = set(PUBLIC_COMMON_ANNOTATION_KEYS) | PUBLIC_LEGACY_ANNOTATION_KEYS
    invalid = [key for key in declared if key in annotations and key not in projected
               and key not in projected.get('annotations_withheld', {})]
    invalid += [f'{key}[{position}]' for key in projected.get('annotations_withheld', {})
                for position in _invalid_entries(key, annotations[key])]
    return sorted(invalid)

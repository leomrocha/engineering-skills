"""Definitions of the vector models: the registry of the package, and the choice of the project that owns a knowledge base.

kb/vector-models.json is the registry. A project names its own choice in the key `vectors` of the file kb.json beside
the database: the path of a definition file. A definition file describes one model completely, or it names a model of
the registry with other sizes. resolve() gives one record for each form, and each program reads the record only:

- name, definition: the name of the model and the fields of its definition
- digest: SHA-256 of the fields that change a vector
- key: the name of the vectors in a vector file, NAME@COMMIT for the registry and sha256:<32> for a definition file
- label: the name that a search shows
- folder: the folder of the model files; base: the folder of the definition file
- size, full_size: the first size of a search, and the second size or None

This module reads files only. It downloads nothing and needs the standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / 'kb/vector-models.json'
# Length of one text part in characters without another value in the definition.
PART_CHARACTERS = 1200
POOLINGS = ('cls', 'mean')
# The fields that change a vector, with the value of an absent field.
VECTOR_FIELDS = dict(type=None, pooling=None, max_tokens=None, lowercase=False, part_characters=PART_CHARACTERS,
                     query_prefix='', passage_prefix='', dense=None, weights=None, tensor=None, tokenizer=None,
                     unknown=None, image_side=None)
NEEDED = ('version', 'name', 'repository', 'commit', 'license', 'languages', 'type', 'sizes', 'size', 'files')
OPTIONAL = ('full_size', 'part_characters', 'lowercase', 'query_prefix', 'passage_prefix')
# The fields of each type: necessary, optional.
TYPES = {'static': (('weights', 'tensor', 'tokenizer'), ('unknown',)),
         'transformer': (('pooling', 'max_tokens'), ('dense',)),
         'image_text': (('image_side',), ())}
FILE_ENDINGS = ('.json', '.safetensors', '.txt', '.model', '.jinja')
NAME, REPOSITORY = re.compile(r'[a-z0-9-]{1,64}'), re.compile(r'[A-Za-z0-9_][\w.-]*/[A-Za-z0-9_][\w.-]*', re.ASCII)
COMMIT, SHA256 = re.compile(r'[0-9a-f]{40}'), re.compile(r'[0-9a-f]{64}')


def cache_folder():
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    return base / 'engineering-skills'


def registry():
    return json.loads(REGISTRY.read_text(encoding='utf-8'))


def _need(condition, text):
    if not condition:
        raise ValueError(text)


def _fields(value, needed, optional, place=''):
    _need(isinstance(value, dict), f'{place or "the file"} holds no JSON object')
    for name in needed:
        _need(name in value, f'the field {place}{name} is absent')
    for name in value:
        _need(name in needed or name in optional, f'{place}{name} is no field of this definition')


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _whole(value, least=1):
    return type(value) is int and value >= least


def _sizes(value, sizes):
    size, full = value['size'], value.get('full_size')
    _need(size in sizes and type(size) is int, f'size {size!r} is not in sizes')
    _need(full is None or type(full) is int and full in sizes and full > size,
          f'full_size {full!r} is not null and no larger size of sizes')


def _files(rows):
    _need(isinstance(rows, list) and rows, 'files names no file')
    seen = set()
    for number, row in enumerate(rows):
        place = f'files[{number}].'
        _fields(row, ('path', 'bytes', 'sha256'), ('repository', 'commit', 'local'), place)
        path = row['path']
        _need(isinstance(path, str) and path, f'{place}path is no text')
        parts = path.split('/')
        _need('..' not in parts and parts[0], f'{place}path "{path}" leaves the model folder')
        _need(all(part != '.' and re.fullmatch(r'[A-Za-z0-9._-]+', part) for part in parts),
              f'{place}path "{path}" has an empty part or another character than letters, digits, ".", "_", "-" and "/"')
        _need(path.endswith(FILE_ENDINGS), f'{place}path "{path}" ends with none of ' + ', '.join(FILE_ENDINGS))
        _need(path.casefold() not in seen, f'{place}path "{path}" stands twice')
        seen.add(path.casefold())
        _need(_whole(row['bytes']), f'{place}bytes is no positive whole number')
        _need(_matches(SHA256, row['sha256']), f'{place}sha256 has no 64 hexadecimal characters')
        _need(type(row.get('local', False)) is bool, f'{place}local is not true or false')
        _need(('repository' in row) == ('commit' in row), f'{place}repository and {place}commit belong together')
        _need('repository' not in row or _matches(REPOSITORY, row['repository']), f'{place}repository is not OWNER/NAME')
        _need('commit' not in row or _matches(COMMIT, row['commit']), f'{place}commit has no 40 hexadecimal characters')


def check(value):
    """Return a complete definition when each field is correct. ValueError names the first fault."""
    _need(isinstance(value, dict), 'the file holds no JSON object')
    _need('type' in value, 'the field type is absent')
    kind = value['type']
    _need(isinstance(kind, str) and kind in TYPES, f'type {kind!r} is none of ' + ', '.join(TYPES))
    needed, optional = TYPES[kind]
    _fields(value, NEEDED + needed, OPTIONAL + optional)
    _need(value['version'] == 1 and type(value['version']) is int, 'version is not 1')
    _need(_matches(NAME, value['name']), 'name has another character than a-z, 0-9 and "-", or more than 64 characters')
    _need(_matches(REPOSITORY, value['repository']), 'repository is not OWNER/NAME')
    _need(_matches(COMMIT, value['commit']), 'commit has no 40 hexadecimal characters')
    for name in ('license', 'languages', 'query_prefix', 'passage_prefix', 'tensor', 'unknown'):
        _need(name not in value or isinstance(value[name], str), f'{name} is no text')
    sizes = value['sizes']
    _need(isinstance(sizes, list) and sizes and all(map(_whole, sizes)) and sizes == sorted(set(sizes)),
          'sizes is no list of ascending positive whole numbers')
    _sizes(value, sizes)
    _need('pooling' not in value or value['pooling'] in POOLINGS,
          f"pooling {value.get('pooling')!r} is none of " + ', '.join(POOLINGS))
    for name in ('max_tokens', 'image_side'):
        _need(name not in value or _whole(value[name]), f'{name} is no positive whole number')
    _need(type(value.get('lowercase', False)) is bool, 'lowercase is not true or false')
    _need(_whole(value.get('part_characters', PART_CHARACTERS), 40), 'part_characters is no whole number from 40')
    _files(value['files'])
    paths = [row['path'] for row in value['files']]
    for name in ('weights', 'tokenizer', 'dense'):
        _need(name not in value or value[name] in paths, f'{name} names no file of files')
    return value


def _record(name, definition, key, folder, *, own=False, base=None, size=None, full_size=None):
    fields = {field: definition.get(field, default) for field, default in VECTOR_FIELDS.items()}
    fields['files'] = sorted([row['path'], row['sha256']] for row in definition['files'])
    digest = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    return dict(name=name, definition=definition, digest=digest, key=f'sha256:{digest[:32]}' if own else key,
                label=f'{name}#{digest[:12]}' if own else name, folder=str(cache_folder() / 'models' / folder),
                base=base, size=size, full_size=full_size)


def _registered(name, **options):
    models = registry()['models']
    if name not in models:
        raise ValueError(f'unknown vector model {name}; known models: ' + ', '.join(sorted(models)))
    spec = models[name]
    return _record(name, spec, f"{name}@{spec['commit']}", name,
                   **{'size': spec['size'], 'full_size': spec['full_size'], **options})


def _defined(value, base=None):
    """The record of the content of a definition file, complete or in the short form."""
    if isinstance(value, dict) and 'model' in value:
        _fields(value, ('version', 'model'), ('size', 'full_size'))
        _need(value['version'] == 1 and type(value['version']) is int, 'version is not 1')
        _need(isinstance(value['model'], str), 'model is no text')
        spec = _registered(value['model'])
        sizes = dict(size=value.get('size', spec['size']))
        full = spec['full_size']
        # The larger size of the registry stands only when the size of the choice stays below it.
        sizes['full_size'] = value['full_size'] if 'full_size' in value else (
            full if full and _whole(sizes['size']) and full > sizes['size'] else None)
        _sizes(sizes, spec['definition']['sizes'])
        return _registered(value['model'], own=True, base=base, **sizes)
    check(value)
    files = json.dumps(sorted([row['path'], row['bytes'], row['sha256']] for row in value['files']))
    return _record(value['name'], value, None, 'files-' + hashlib.sha256(files.encode()).hexdigest()[:32], own=True,
                   base=base, size=value['size'], full_size=value.get('full_size'))


def resolve(model):
    """The record of a registry name, of the path of a definition file (*.json), of a definition or of a record."""
    if isinstance(model, dict):
        return model if 'digest' in model else _defined(model)
    if not isinstance(model, Path) and not str(model).endswith('.json'):
        return _registered(model)
    path = Path(model)
    try:
        _need(path.is_file() and not path.is_symlink(), 'it is no regular file')
        return _defined(json.loads(path.read_text(encoding='utf-8')), str(path.resolve().parent))
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f'the vector definition {path} has a fault: {error}') from error


def missing_files(model):
    """The files of a model that are absent or unreadable, or have another size than the definition states."""
    record = resolve(model)
    folder = Path(record['folder'])
    return [row['path'] for row in record['definition']['files']
            if not os.path.isfile(folder / row['path']) or os.path.getsize(folder / row['path']) != row['bytes']]


def declared(source):
    """The record of the choice in kb.json beside a knowledge base file, or None without a choice.

    ValueError gives the fault of a choice. Another model never takes the place of a faulty choice."""
    source = Path(source).resolve()
    place = source.with_name('kb.json')
    try:
        value = json.loads(place.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f'the file {place} has a fault: {error}') from error
    if not isinstance(value, dict) or 'vectors' not in value:
        return None
    name = value['vectors']
    if isinstance(name, dict):
        for key in name:
            _need(key and '/' not in key and '\\' not in key, f'the key "{key}" of vectors in {place} is no file name')
        if source.name not in name:
            return None
        name = name[source.name]
    _need(isinstance(name, str) and name, f'the key vectors of {place} names no definition file')
    _need(not Path(name).is_absolute(), f'kb.json names the vector definition {name}, and the path is not relative')
    path = place.parent / name
    try:
        found = path.is_symlink() or path.exists()
    except OSError:
        found = True        # resolve() names the fault of a path that the program cannot read
    _need(found, f'kb.json names the vector definition {name}, and this file does not exist')
    return resolve(path)

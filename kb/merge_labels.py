"""Map the new entities of a load file to the stored entities with the same meaning, before the load.

A new entity is an entity record whose ID the knowledge base does not hold. The new entity is a stored entity in two
cases, and the command then writes the stored ID at each use in the file:
  1. Both have the same IRI.
  2. Exactly one stored entity has a label with the same text and language and a definition with the same text. White
     space and letter case do not count.

An entity record whose ID is stored names the stored entity. The stored kind stays.

These cases go to the file --unclear, one JSON line per case, and change no ID:
  equal_label     a new entity and a stored entity have an equal label in one language, and no equal definition
  several_equal   more than one stored entity has an equal label and an equal definition
  different_kind  a record gives another kind than the stored entity

  merge_labels.py RECORDS --entities entities.jsonl [--db FILE] --out FILE --unclear unclear.jsonl [--source-id ID]

--db names the knowledge base with the stored definitions, opened read-only. Without it, only case 1 applies.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import sys

from checks import record_stop

GENERIC_FORMS = ('inflection', 'misspelling')


def normalize(text):
    return ' '.join(text.casefold().split())


class EntityIndex:
    """The stored entities by label and by IRI, with their definitions."""

    def __init__(self, lines=(), definitions=()):
        self.kinds, self.iris, self.labels, self.definitions = {}, {}, {}, {}
        for line in lines:
            self.add(line['entity_id'], line['kind'], line.get('iri'), line.get('labels') or ())
        for entity, text in definitions:
            self.define(entity, text)

    def add(self, entity, kind, iri=None, labels=()):
        self.kinds.setdefault(entity, kind)
        if iri:
            self.iris.setdefault(iri, entity)
        for form, language, *_ in labels:
            self.label(entity, form, language)

    def label(self, entity, form, language):
        self.labels.setdefault((normalize(form), language.lower()), set()).add(entity)

    def define(self, entity, text):
        if text:
            self.definitions.setdefault(entity, set()).add(normalize(text))


def definitions_of(record):
    """The definition texts of a meaning record."""
    texts = [record.get('definition')] + [item.get('@value') for item in record.get('definitions') or ()]
    return {normalize(text) for text in texts if text}


def rename(value, names):
    return names.get(value, value) if isinstance(value, str) else value


def rewrite(name, record, entities=(), meanings=(), rules=()):
    """Write the new IDs into one record of the list name. entities, meanings, rules: old ID -> new ID."""
    entities, meanings, rules = dict(entities), dict(meanings), dict(rules)
    if not isinstance(record, dict):
        return record
    record = dict(record)
    for field, names in (('entity_id', entities), ('replaced_by', entities), ('meaning_id', meanings),
                         ('rule_id', rules)):
        if field in record:
            record[field] = rename(record[field], names)
    if isinstance(record.get('candidate_meaning_ids'), list):
        record['candidate_meaning_ids'] = [rename(x, meanings) for x in record['candidate_meaning_ids']]
    if not entities:
        return record

    def triple(terms):
        if not isinstance(terms, list):
            return terms
        count = 2 if len(terms) > 3 and terms[3] == 'literal' else 3
        return [rename(term, entities) for term in terms[:count]] + terms[count:]

    if name == 'facts' and isinstance(record.get('triple'), list):
        literal = record.get('object_kind') == 'literal'
        record['triple'] = [term if literal and i == 2 else rename(term, entities)
                            for i, term in enumerate(record['triple'])]
    elif name == 'rules':
        if isinstance(record.get('body'), list):
            record['body'] = [triple(t) for t in record['body']]
        if 'head' in record:
            record['head'] = triple(record['head'])
        if isinstance(record.get('negated'), list):
            record['negated'] = [[triple(t) for t in group] if isinstance(group, list) else group
                                 for group in record['negated']]
        if isinstance(record.get('exceptions'), list):
            record['exceptions'] = [dict(e, negated_predicate=rename(e.get('negated_predicate'), entities))
                                    if isinstance(e, dict) else e for e in record['exceptions']]
        if isinstance(record.get('body_sql'), str):
            record['body_sql'] = re.sub(r"'([^']+)'", lambda m: f"'{entities.get(m[1], m[1])}'", record['body_sql'])
    return record


def merge(data, index, source_id=None, fixed=()):
    """Map the new entities of the load file data. index: EntityIndex. fixed: a mapping of an earlier run of the same
    file, which stays. Return (new data, mapping new ID -> stored ID, unclear cases)."""
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    mapping = {new: old for new, old in dict(fixed).items() if old in index.kinds and new not in index.kinds}
    labels, texts, unclear = {}, {}, []
    entity_of = {}
    for meaning in data.get('meanings') or ():
        entity_of[meaning['meaning_id']] = meaning['entity_id']
        texts.setdefault(meaning['entity_id'], set()).update(definitions_of(meaning))
    for form in data.get('forms') or ():
        if form['meaning_id'] in entity_of and form['form_type'] not in GENERIC_FORMS:
            labels.setdefault(entity_of[form['meaning_id']], {})[
                (normalize(form['written_form']), form['language'].lower())] = form['written_form']

    def note(case, entity, stored, **more):
        unclear.append(dict(time=now, source_id=source_id, case=case, entity_id=entity, stored_entity_ids=stored, **more))

    entities = []
    for record in data.get('entities') or ():
        entity, kind = record['entity_id'], record['kind']
        if entity in index.kinds:
            if index.kinds[entity] is not None and index.kinds[entity] != kind:
                note('different_kind', entity, [entity], kind=kind, stored_kind=index.kinds[entity])
                record = dict(record, kind=index.kinds[entity])
            entities.append(record)
            continue
        target = mapping.get(entity) or index.iris.get(record.get('iri'))
        if target is None:
            found = {}
            for key, form in labels.get(entity, {}).items():
                for stored in index.labels.get(key, ()):
                    found.setdefault(stored, []).append([form, key[1]])
            equal = sorted(s for s in found if texts.get(entity, set()) & index.definitions.get(s, set()))
            if len(equal) == 1:
                target = equal[0]
            elif found:
                note('several_equal' if equal else 'equal_label', entity, equal or sorted(found),
                     labels=sorted({tuple(x) for s in (equal or found) for x in found[s]}),
                     definitions=sorted(texts.get(entity, ())),
                     stored_definitions={s: sorted(index.definitions.get(s, ())) for s in (equal or sorted(found))})
        if target is None:
            entities.append(record)
            continue
        mapping[entity] = target
        if index.kinds[target] is None:
            if kind is not None:        # the stored entity has no recorded kind, and the new record states one
                entities.append(dict(entity_id=target, kind=kind))
        elif index.kinds[target] != kind:
            note('different_kind', entity, [target], kind=kind, stored_kind=index.kinds[target], merged=True)
    result = dict(data)
    if 'entities' in data:
        result['entities'] = entities
    if mapping:
        for name, records in result.items():
            if isinstance(records, list):
                result[name] = [rewrite(name, record, mapping) for record in records]
    return result, mapping, unclear


def append_unclear(path, cases, known):
    """Append the cases that the file does not hold. known: the set of the keys of the file; the function adds to it."""
    lines = []
    for case in cases:
        key = unclear_key(case)
        if key not in known:
            known.add(key)
            lines.append(json.dumps(case, ensure_ascii=False) + '\n')
    if lines:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as out:
            out.write(''.join(lines))
    return len(lines)


def unclear_key(case):
    return case.get('case'), case.get('source_id'), case.get('entity_id'), tuple(case.get('stored_entity_ids') or ())


def unclear_keys(path):
    path = Path(path)
    if not path.is_file():
        return set()
    with path.open(encoding='utf-8') as lines:
        return {unclear_key(json.loads(line)) for line in lines if line.strip()}


def stored_definitions(db):
    """Pairs (entity ID, definition text) of the open meanings."""
    yield from db.execute("SELECT entity_id,definition FROM kb_meaning WHERE valid_until IS NULL AND definition<>''")
    yield from db.execute("SELECT m.entity_id,json_extract(j.value,'$.\"@value\"') FROM kb_meaning m,"
                          "json_each(m.definitions) j WHERE m.valid_until IS NULL")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('records', type=Path, help='load file, for example NAME.accepted.json of check_records.py')
    parser.add_argument('--entities', type=Path, required=True, help='entities.jsonl')
    parser.add_argument('--db', type=Path, help='knowledge base with the stored definitions')
    parser.add_argument('--out', type=Path, required=True, help='new load file')
    parser.add_argument('--unclear', type=Path, required=True, help='JSON Lines file of the cases without a decision')
    parser.add_argument('--source-id')
    args = parser.parse_args(argv)
    from check_records import read_entities, write_json
    definitions = ()
    if args.db:
        from collection_store import lock_wait, name_unread
        name_unread(args.db)
        with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait())) as db:
            definitions = list(stored_definitions(db))
    index = EntityIndex(read_entities(args.entities).values(), definitions)
    data, mapping, unclear = merge(json.loads(args.records.read_text(encoding='utf-8')), index, args.source_id)
    write_json(args.out, data)
    added = append_unclear(args.unclear, unclear, unclear_keys(args.unclear))
    print(json.dumps(dict(merged=mapping, unclear=len(unclear), unclear_added=added, out=str(args.out)),
                     ensure_ascii=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': f'{type(error).__name__}: {error}'}), file=sys.stderr)
        sys.exit(2)

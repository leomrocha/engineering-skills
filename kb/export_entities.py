"""Write the entities of a knowledge base as JSON Lines, for actors that read files and no database.

One line per active entity, in ID order: {"entity_id": ID, "iri": IRI or null, "kind": KIND, "labels": [[form, language,
form_type], ...]}. The labels are the lexical forms of the open meanings of the entity. The command opens the database
read-only. It writes a temporary file and renames it, so a reader sees the old file or the whole new file.

  export_entities.py --db FILE --out entities.jsonl
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys

from checks import record_stop


def entity_lines(db):
    """The lines of entities.jsonl from an open connection."""
    labels = {}
    for entity, *label in db.execute(
            'SELECT DISTINCT m.entity_id,f.written_form,f.language,mf.form_type FROM kb_meaning m '
            'JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id JOIN kb_lexical_form f ON f.form_id=mf.form_id '
            'WHERE m.valid_until IS NULL ORDER BY 1,2,3,4'):
        labels.setdefault(entity, []).append(label)
    return [dict(entity_id=entity, iri=iri, kind=kind, labels=labels.get(entity, [])) for entity, iri, kind in
            db.execute("SELECT entity_id,iri,kind FROM kb_entity WHERE status='active' ORDER BY entity_id")]


def write_lines(path, lines):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f'.{path.name}.{os.getpid()}.part')
    part.write_text(''.join(json.dumps(line, ensure_ascii=False) + '\n' for line in lines), encoding='utf-8')
    os.replace(part, path)


def main(argv=None):
    from collection_store import lock_wait, name_unread

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', type=Path, required=True, help='knowledge base, opened read-only')
    parser.add_argument('--out', type=Path, required=True, help='JSON Lines file')
    args = parser.parse_args(argv)
    name_unread(args.db)
    with closing(sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True, timeout=lock_wait())) as db:
        lines = entity_lines(db)
    write_lines(args.out, lines)
    print(json.dumps(dict(entities=len(lines), out=str(args.out))))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as error:
        record_stop(error)
        print(json.dumps({'error': str(error)}), file=sys.stderr)
        sys.exit(2)

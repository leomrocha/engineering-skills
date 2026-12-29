"""Rows and bytes of each table and index of one knowledge base file, and the content that the file holds more than one time.

.venv/bin/python kb/duplicate_content.py FILE [--examples N|all] [--json]

The report reads. It merges and deletes no record. PARTS holds the definition of each count. A record counts when another
place of the file holds the same content for the same subject. The same text of another language, of another entity or of
another edition is no second copy. docs/kb-stats.md describes the options and the result.
"""
import argparse
from collections import namedtuple
from contextlib import closing
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [entry for entry in (str(ROOT), str(ROOT / 'kb')) if entry not in sys.path]

import kb_stats_readers as readers
from checks import record_stop

FORMAT, VERSION = 'duplicate-content', 1
EXAMPLES = 100
PREFIXES = {'rdf': 'http://www.w3.org/1999/02/22-rdf-syntax-ns#', 'rdfs': 'http://www.w3.org/2000/01/rdf-schema#',
            'owl': 'http://www.w3.org/2002/07/owl#', 'skos': 'http://www.w3.org/2004/02/skos/core#',
            'obo': 'http://purl.obolibrary.org/obo/'}
# The types that kb_entity.kind repeats. A type such as owl:TransitiveProperty states more than the kind.
TYPES = {'owl:Class': 'class', 'rdfs:Class': 'class', 'owl:ObjectProperty': 'object_property',
         'owl:DatatypeProperty': 'datatype_property', 'owl:AnnotationProperty': 'annotation_property',
         'rdfs:Datatype': 'datatype', 'skos:Concept': 'concept', 'owl:NamedIndividual': 'individual',
         'rdf:Property': 'rdf_property'}
NAMES = {'label': ('rdfs:label', 'skos:prefLabel', 'skos:altLabel', 'skos:hiddenLabel'),
         'definition': ('skos:definition', 'obo:IAO_0000115', 'rdfs:comment'), 'type': ('rdf:type',)}
KINDS = {
    'label_facts': 'Label facts that also stand in kb_meaning_form',
    'definitions': 'Definitions in kb_fact, kb_meaning.definition and kb_meaning.definitions',
    'type_facts': 'Type facts that repeat kb_entity.kind',
    'passages_of_one_place': 'Passages of one place',
    'section_texts': 'Repeated texts of section_id',
    'meanings_without_content': 'Meanings without content',
    'earlier_tables': 'Tables of an earlier generation',
    'files_of_one_edition': 'Source files of one edition',
}
Part = namedtuple('Part', 'id kind definition sql bytes row_of')
PARTS = []
TEXT = 'length(CAST({} AS BLOB))'
# The file of a locator FILE:LINE of an imported RDF file.
FILE = ("CASE WHEN rtrim(p.locator,'0123456789') LIKE '%:' THEN substr(rtrim(p.locator,'0123456789'),1,"
        "length(rtrim(p.locator,'0123456789'))-1) ELSE p.locator END")
RDF_FILE = ' OR '.join(f"lower({{0}}) LIKE '%{end}'" for end in ('.owl', '.rdf', '.xml', '.ttl', '.nt'))


def part(id, kind, definition, sql, bytes=None, row_of=None):
    """sql gives the columns record (identifier), also (JSON list of the identifiers with the same content), surplus (count of the
    second copies) and bytes. bytes names the repeated text. row_of: a second copy is one row of this table."""
    PARTS.append(Part(id, kind, definition, sql, bytes, row_of))


part('label_facts', 'label_facts', 'Literal facts with a label predicate whose text and language stand in a written form of a '
     'meaning of the subject.',
     'WITH held AS MATERIALIZED (SELECT m.entity_id,l.written_form,lower(l.language) AS language,min(m.meaning_id) AS meaning '
     'FROM {kb_meaning_form} mf CROSS JOIN {kb_meaning} m ON m.meaning_id=mf.meaning_id CROSS JOIN {kb_lexical_form} l '
     'ON l.form_id=mf.form_id GROUP BY 1,2,3) SELECT f.fact_id AS record,json_array(h.meaning) AS also,1 AS surplus,'
     + TEXT.format('f.object') + " AS bytes FROM {kb_fact} f JOIN held h ON h.entity_id=f.subject AND h.written_form=f.object "
     "AND h.language=lower(coalesce(nullif(f.language,''),'und')) WHERE f.object_kind='literal' "
     'AND f.predicate IN (SELECT value FROM json_each(:label))', 'object of the fact', 'kb_fact')
part('definition_facts', 'definitions', 'Literal facts with a definition predicate whose text and language stand in '
     'kb_meaning.definitions of the subject, or whose text stands in kb_meaning.definition of a meaning without a list.',
     "WITH held AS MATERIALIZED (SELECT m.entity_id,m.meaning_id,json_extract(i.value,'$.\"@value\"') AS text,"
     "lower(json_extract(i.value,'$.\"@language\"')) AS language FROM {kb_meaning} m,json_each(m.definitions) i UNION ALL "
     "SELECT entity_id,meaning_id,definition,NULL FROM {kb_meaning} WHERE definition<>'' AND json_array_length(definitions)=0) "
     'SELECT f.fact_id AS record,json_array(min(h.meaning_id)) AS also,1 AS surplus,' + TEXT.format('f.object') + ' AS bytes '
     'FROM {kb_fact} f JOIN held h ON h.entity_id=f.subject AND h.text=f.object AND '
     "(h.language IS NULL OR h.language=lower(coalesce(nullif(f.language,''),'und'))) WHERE f.object_kind='literal' "
     'AND f.predicate IN (SELECT value FROM json_each(:definition)) GROUP BY f.fact_id', 'object of the fact', 'kb_fact')
part('definition_columns', 'definitions', 'Meanings whose column definition holds the text of an item of the column definitions.',
     'SELECT m.meaning_id AS record,json_array(m.entity_id) AS also,1 AS surplus,' + TEXT.format('m.definition') + ' AS bytes '
     "FROM {kb_meaning} m WHERE m.definition<>'' AND EXISTS(SELECT 1 FROM json_each(m.definitions) i "
     "WHERE json_extract(i.value,'$.\"@value\"')=m.definition)", 'column definition')
part('type_facts', 'type_facts', 'Type facts whose class states the kind of the subject in kb_entity. The kind class names no '
     'difference between owl:Class and rdfs:Class.',
     "SELECT f.fact_id AS record,json_array(e.entity_id) AS also,1 AS surplus," + TEXT.format('f.subject||f.predicate||f.object')
     + " AS bytes FROM {kb_fact} f JOIN json_each(:types) t ON f.object=t.value->>0 JOIN {kb_entity} e ON e.entity_id=f.subject "
     "AND e.kind=t.value->>1 WHERE f.object_kind='entity' AND f.predicate IN (SELECT value FROM json_each(:type))",
     'subject, predicate and object of the fact', 'kb_fact')
part('passages_of_one_place', 'passages_of_one_place', 'Passages with the edition and the locator of another passage and without '
     'a text of their own: for each place, the passages after the count of its different texts (span_sha256, else summary).',
     'SELECT min(p.passage_id) AS record,json_group_array(p.passage_id) AS also,'
     "count(*)-max(1,count(DISTINCT coalesce(p.span_sha256,nullif(p.summary,'')))) AS surplus,"
     "(count(*)-max(1,count(DISTINCT coalesce(p.span_sha256,nullif(p.summary,'')))))*" + TEXT.format('p.locator') + ' AS bytes '
     'FROM {src_source_passage} p JOIN {document_section} s ON s.section_id=p.section_id GROUP BY s.edition_id,p.locator '
     'HAVING surplus>0', 'column locator', 'src_source_passage')
part('texts_of_one_place', 'passages_of_one_place', 'Different texts after the first one at one edition and locator. These passages '
     'are no second copy.',
     'SELECT min(p.passage_id) AS record,json_group_array(p.passage_id) AS also,'
     "count(DISTINCT coalesce(p.span_sha256,nullif(p.summary,'')))-1 AS surplus,NULL AS bytes "
     'FROM {src_source_passage} p JOIN {document_section} s ON s.section_id=p.section_id GROUP BY s.edition_id,p.locator '
     'HAVING surplus>0')
part('section_texts', 'section_texts', 'Passages that repeat the text of section_id: for each section, the passages after the '
     'first one. Each index with this column holds the text one more time.',
     "SELECT section_id AS record,'[]' AS also,count(*)-1 AS surplus,(count(*)-1)*" + TEXT.format('section_id') + ' AS bytes '
     'FROM {src_source_passage} GROUP BY section_id HAVING count(*)>1', 'column section_id')
part('meanings_without_content', 'meanings_without_content', 'Meanings without a definition and without an example. Such a row '
     'joins the written forms to the entity.',
     "SELECT meaning_id AS record,json_array(entity_id) AS also,1 AS surplus,NULL AS bytes FROM {kb_meaning} WHERE definition='' "
     'AND json_array_length(definitions)=0 AND json_array_length(examples)=0', None, 'kb_meaning')
part('files_of_one_edition', 'files_of_one_edition', 'RDF files after the first one that the locators of one edition name. The '
     'files can state different facts.',
     'SELECT edition_id AS record,json_group_array(file) AS also,count(*)-1 AS surplus,NULL AS bytes FROM (SELECT DISTINCT '
     's.edition_id,' + FILE + ' AS file FROM {src_source_passage} p JOIN {document_section} s ON s.section_id=p.section_id) '
     'WHERE ' + RDF_FILE.format('file') + ' GROUP BY edition_id HAVING count(*)>1')
part('digests_of_one_edition', 'files_of_one_edition', 'Different SHA-256 values of source bytes after the first one for one edition.',
     'SELECT edition_id AS record,json_group_array(sha256) AS also,count(*)-1 AS surplus,NULL AS bytes FROM (SELECT DISTINCT '
     'edition_id,sha256 FROM {originals}) GROUP BY edition_id HAVING count(*)>1')
part('facts_of_two_files', 'files_of_one_edition', 'Facts that two RDF files of one edition state: for each fact and edition, '
     'the files after the first one.',
     'SELECT fact_id AS record,json_group_array(file) AS also,count(*)-1 AS surplus,NULL AS bytes FROM (SELECT DISTINCT '
     'x.fact_id,s.edition_id,' + FILE + ' AS file FROM (SELECT fact_id,passage_id FROM {kb_fact} WHERE passage_id IS NOT NULL UNION '
     'SELECT fact_id,passage_id FROM {src_fact_passage}) x JOIN {src_source_passage} p ON p.passage_id=x.passage_id '
     'JOIN {document_section} s ON s.section_id=p.section_id) WHERE ' + RDF_FILE.format('file') +
     ' GROUP BY fact_id,edition_id HAVING count(*)>1')


def written_names(reader, name):
    """Each form in which the store can write a name PREFIX:LOCAL: the full IRI and the prefixes of its namespaces."""
    prefix, _, local = name.partition(':')
    iri = PREFIXES[prefix] + local
    try:
        bases = [tuple(row) for row in reader.rows(reader.expand('SELECT prefix,iri FROM {kb_namespace}'))]
    except readers.StoreError as error:
        if error.code != 'no_relation':
            raise
        bases = []
    return sorted({name, iri, *(f'{own}:{iri[len(base):]}' for own, base in bases if base and iri.startswith(base))})


def structures(reader):
    """Rows and bytes of each table and index from one read of the pages. An index entry counts as a row of the index."""
    names = {row['name']: (row['type'], row['tbl_name']) for row in reader.rows('SELECT name,type,tbl_name FROM sqlite_schema')}
    without_rowid = {row['name'] for row in reader.rows('PRAGMA main.table_list') if row['wr']}
    found = {}
    for row in reader.rows('SELECT name,pagetype,sum(ncell) AS cells,sum(pgsize) AS bytes FROM dbstat GROUP BY name,pagetype'):
        kind, table = names.get(row['name'], ('table', row['name']))
        item = found.setdefault(row['name'], dict(name=row['name'], type=kind, table=table, rows=0, bytes=0))
        item['bytes'] += row['bytes']
        # The inner pages of a table with row numbers hold no row. The inner pages of each other tree hold entries.
        if row['pagetype'] == 'leaf' or kind == 'index' or row['name'] in without_rowid:
            item['rows'] += row['cells'] or 0
    return sorted(found.values(), key=lambda item: (-item['bytes'], item['name']))


def examples_of(rows):
    """The rows of a part as dictionaries. also names the other places of the content."""
    return [dict(record=row['record'], also=sorted(value for value in json.loads(row['also']) if value != row['record'])) for row in rows]


def limited(examples):
    return '' if examples is None else f' LIMIT {int(examples)}'


def row_bytes(tables, name, count):
    """The bytes of count rows with their index entries at the mean size of the table. A calculated value."""
    if name is None:
        return None
    rows = next((item['rows'] for item in tables if item['name'] == name), 0)
    return round(count * sum(item['bytes'] for item in tables if item['table'] == name) / rows) if rows else 0


def read_part(reader, item, values, tables, examples):
    body = reader.expand(item.sql)
    count, size, groups = reader.rows(f'SELECT coalesce(sum(surplus),0),sum(bytes),count(*) FROM ({body})', values)[0]
    rows = reader.rows(f'SELECT record,also FROM ({body}) ORDER BY record{limited(examples)}', values)
    table = item.row_of and reader.table(item.row_of).strip('"')
    return dict(count=count, text_bytes=(size or 0) if item.bytes else None, row_bytes_calculated=row_bytes(tables, table, count),
                examples=examples_of(rows), examples_total=groups)


def read_earlier(reader, tables, examples):
    """The tables that the ontology layer replaced and that stand beside the present ones. A row is a second copy when the
    present table holds the same values in the columns of both tables. The time columns do not count."""
    details, found, count, size = [], [], 0, 0
    pairs = {earlier: present for present, earlier in readers.EARLIER.items() if present in reader.types}
    if not pairs:
        raise readers.StoreError('no_relation')
    for earlier in sorted(name for name in readers.EARLIER.values() if reader.types.get(name) == 'table'):
        present = pairs.get(earlier)
        if any(item['table'] == earlier for item in details):
            continue
        columns = {name: [row['name'] for row in reader.rows(f'PRAGMA main.table_info({readers.quoted(name)})')] if name else []
                   for name in (earlier, present)}
        shared = [name for name in columns[earlier] if name in columns[present] and name not in ('_created_at', '_last_updated_at')]
        stored = sum(item['bytes'] for item in tables if item['table'] == earlier)
        rows = next((item['rows'] for item in tables if item['name'] == earlier), 0)
        repeated = 0
        if shared:
            names = ','.join(map(readers.quoted, shared))
            both = f'SELECT {names} FROM {readers.quoted(earlier)} INTERSECT SELECT {names} FROM {readers.quoted(present)}'
            repeated = reader.rows(f'SELECT count(*) FROM ({both})')[0][0]
            key = [row['name'] for row in reader.rows(f'PRAGMA main.table_info({readers.quoted(earlier)})') if row['pk']] or shared[:1]
            left = None if examples is None else examples - len(found)
            if repeated and left != 0 and set(key) <= set(shared):
                found += [dict(record=[earlier, *row], also=[present]) for row in reader.rows(
                    f'SELECT {",".join(map(readers.quoted, key))} FROM ({both}) ORDER BY {",".join(map(readers.quoted, key))}{limited(left)}')]
        details.append(dict(table=earlier, present=present, rows=rows, bytes=stored, repeated_rows=repeated,
                            own_rows=rows - repeated, compared_columns=shared))
        count += repeated
        size += stored
    return dict(count=count, text_bytes=None, table_bytes=size, tables=details, examples=found, examples_total=count)


EARLIER_TEXT = 'Rows of a replaced table with the values of a row of the present table, in the columns of both tables.'


def read_shared(reader, name, examples):
    """A count of kb_stats with its examples: the records of each group with one text."""
    table, key, group, where = readers.DUPLICATES[name]
    metric = next(item for item in readers.METRICS if item.id == name)
    count = readers.read_metric(reader, metric, 'exact', False)['value']
    body = (f'SELECT min({key}) AS record,json_group_array({key}) AS also FROM {reader.expand(table)}'
            + (f' WHERE {where}' if where else '') + f' GROUP BY {group} HAVING count(*)>1')
    rows = reader.rows(f'SELECT * FROM ({body}) ORDER BY record{limited(examples)}')
    total = reader.rows(f'SELECT count(*) FROM ({body})')[0][0]
    return dict(id=name, definition=metric.definition, count=count, examples=examples_of(rows), examples_total=total)


def report(path, examples=EXAMPLES):
    """The report of one file. examples: the count of examples for each part, or None for all.

    A part that the store cannot answer has count None and a reason. The other parts continue."""
    path = Path(path).resolve()
    before = readers.fingerprint(path)
    with closing(readers.Reader(path, as_of=None)) as reader:
        tables = structures(reader)
        values = {name: json.dumps(sorted({form for value in group for form in written_names(reader, value)}))
                  for name, group in NAMES.items()}
        values['types'] = json.dumps([[form, kind] for value, kind in TYPES.items() for form in written_names(reader, value)])

        def attempt(call, *given):
            try:
                return call(reader, *given)
            except readers.StoreError as error:
                return dict(count=None, reason=error.code, text=str(error), examples=[], examples_total=None)
        kinds = [dict(id=kind, title=title, parts=[
            dict(id=item.id, definition=item.definition, text_of=item.bytes, **attempt(read_part, item, values, tables, examples))
            for item in PARTS if item.kind == kind]) for kind, title in KINDS.items()]
        next(kind for kind in kinds if kind['id'] == 'earlier_tables')['parts'].append(
            dict(id='earlier_tables', definition=EARLIER_TEXT, text_of=None, **attempt(read_earlier, tables, examples)))
        shared = [dict(id=name, **{key: value for key, value in attempt(read_shared, name, examples).items() if key != 'id'})
                  for name in readers.DUPLICATES]
    after = readers.fingerprint(path)
    return dict(format=FORMAT, version=VERSION, path=str(path), bytes=before['bytes'], revision=before['revision'],
                unchanged=before['revision'] == after['revision'], tables=tables, kinds=kinds, shared=shared)


def text(result):
    """The report for a reader."""
    def size(value):
        return 'none' if value is None else f'{value:,}'

    def shown(item):
        lines = [f"- `{item['id']}`: {size(item['count'])}" + (f" ({item['text']})" if item['count'] is None else '')]
        if item['count'] is None:
            return lines
        lines.append(f"  - {item['definition']}")
        if item.get('text_bytes') is not None:
            lines.append(f"  - Bytes of the repeated text ({item['text_of']}): {item['text_bytes']:,}")
        if item.get('row_bytes_calculated') is not None:
            lines.append(f"  - Bytes of these rows with their index entries, calculated from the mean row: {item['row_bytes_calculated']:,}")
        for row in item.get('tables', ()):
            lines.append(f"  - `{row['table']}` " + (f"beside `{row['present']}`" if row['present'] else 'without a present table') + f": {row['rows']:,} rows, {row['bytes']:,} bytes, "
                         f"{row['repeated_rows']:,} repeated rows, {row['own_rows']:,} rows with other content")
        for row in item['examples']:
            record = ' '.join(map(str, row['record'])) if isinstance(row['record'], list) else row['record']
            lines.append(f'  - Example: `{record}`' + (f", also `{'`, `'.join(map(str, row['also']))}`" if row['also'] else ''))
        if item['examples_total'] > len(item['examples']):
            lines.append(f"  - {len(item['examples']):,} of {item['examples_total']:,} examples. `--examples all` gives each one.")
        return lines
    lines = [f"# Repeated content of `{result['path']}`", '', f"- File: {result['bytes']:,} bytes, revision `{result['revision']}`.",
             f"- State of the file during the read: {'equal' if result['unchanged'] else 'another program changed it'}.", '',
             '## Tables and indexes', '']
    lines += [f"- {item['type']} `{item['name']}`: {item['rows']:,} rows, {item['bytes']:,} bytes"
              + (f" (table `{item['table']}`)" if item['type'] == 'index' else '') for item in result['tables']]
    for kind in result['kinds']:
        lines += ['', f"## {kind['title']}", '', *(line for item in kind['parts'] for line in shown(item))]
    lines += ['', '## Counts of kb-stats', '', *(line for item in result['shared'] for line in shown(item))]
    return '\n'.join(lines) + '\n'


def example_count(value):
    """100 or another count of examples, or None for all."""
    if value == 'all':
        return None
    if not value.isdecimal():
        raise argparse.ArgumentTypeError('a count or all')
    return int(value)


def main(argv=None):
    parser = argparse.ArgumentParser(description='State the rows and bytes of each table and index of one knowledge base file, and the '
                                                 'content that stands in more than one place. The command changes nothing.')
    parser.add_argument('file', metavar='FILE')
    parser.add_argument('--examples', type=example_count, default=EXAMPLES, metavar='N|all', help=f'examples for each count (default {EXAMPLES})')
    parser.add_argument('--json', action='store_true', help='print the complete result as JSON')
    args = parser.parse_args(argv)
    try:
        result = report(args.file, args.examples)
    except (readers.StoreError, OSError) as error:
        record_stop(error)
        print(f'duplicate_content: {error}', file=sys.stderr)
        return 3
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=1) + '\n' if args.json else text(result))
    open_parts = [part for kind in result['kinds'] for part in kind['parts'] if part['count'] is None and part['reason'] != 'no_relation']
    return 3 if open_parts or not result['unchanged'] else 0


if __name__ == '__main__':
    raise SystemExit(main())

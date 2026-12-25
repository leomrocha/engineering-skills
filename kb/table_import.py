"""Code import of a table source and of a database source into an ontology knowledge base.

Docling reads no structured source. kb/extract.py writes the row file OUT/rows/ID.jsonl of each table source and of
each database source (write_row_file): one JSON line per row with the table name, the row locator and the columns
with a value. This module reads the row file and writes entities, meanings, lexical forms and facts with
kb/ontology.py load. Each row becomes one passage of the section sec:ID (locator: the row locator), and each record of
the row cites that passage. kb/build.py step import calls import_source after the code import of the RDF sources.

Memory. import_source streams the row file (kb/extract.py read_row_file). The records of the rows go into temporary
tables of the database connection (Staging): passages, entities, facts and the words (label, definition, example) of
each entity. Then the pages of BATCH_ROWS records go to kb/ontology.py load. The meanings come from the words of each
entity, BATCH_ROWS entities per page.

New import. A changed source edition, a changed map or --rerun import gives a new import of the source. The import
applies the rules of kb/rdfimport.py write: a fact that the knowledge base holds keeps its stored passage, and a passage
of sec:ID becomes a further support (src_fact_passage) when no open support of the fact is in this section; a meaning
that the knowledge base holds takes the new definitions and examples (ontology.merge_meaning_values) and the new forms;
a meaning without definition of an entity with a current meaning with a definition gives its forms to that meaning
(kb/rdfimport.py _merge_empty_definitions). Before the load, close_stale sets valid_until (the key as_of of the
checks.json of the KB folder) on each open support of sec:ID of an asserted fact and on each current meaning that cites a passage
of sec:ID, when the new import gives the record no more. Without the key as_of no record gets an end date: these
records stay open, and the result (left_open) and one line of the error document name them (open_stale). A fact with an open support of another section stays
current. After the load, withdraw_stale_forms withdraws each form of a current meaning that cites a passage of sec:ID and that the new import gives no more (kb/ontology.py withdraw). An entity stays. A current
asserted fact of a passage of sec:ID with other annotations than the new import takes the annotations of the new
import (update_annotations), and the error document gets one line with the earlier annotations of the fact.

Schema of a source (source_schema):
  claml    a ClaML file (.xml). Tables Class, Modifier and ModifierClass of kb/extract.py.
  tabs     a .tabs file. A block with the column Code gives one entity per row.
  sssom    a .csv or .tsv table of SSSOM mapping rows (kb/sssom.py is_mapping_table: the column predicate_id and a
           column of each side, or a metadata block of a mapping set), or an RDF file with a node of the type
           sssom:MappingSet (kb/sssom.py is_mapping_set_file; kb/build.py import_entries, import_sssom_rdf).
  map      a CSV, TSV, XLSX, XLS, Parquet, generic JSON or SQLite source: the publisher names the columns. The map
           file KB/maps/ID.csvw.json gives the field of each column (KB: the folder of the database file).
  knowledge_base
           a SQLite file of an engineering-skills knowledge base (kb/extract.py KB_TABLES and is_knowledge_base; the
           manifest key knowledge_base). The import reads it as it is: no import and no merge.
The code gives the fields of the formats with a fixed schema (claml, tabs, sssom); these formats need no map.

Map file. One JSON file per source, tracked in git. The file follows the metadata format of CSV on the Web (CSVW,
W3C Recommendation 2015-12-17, https://www.w3.org/TR/tabular-metadata/) and adds the keys of the prefixes dc and kb:
  @context          ["http://www.w3.org/ns/csvw", {"dc": "http://purl.org/dc/terms/", "kb": KB_IRI}]
  url               the file name of the source
  dc:created        the date YYYY-MM-DD of the first version of the map
  dc:modified       the date YYYY-MM-DD of the last change of the map
  dc:creator        agent or user
  kb:status         proposed, reviewed or rejected
  kb:source_sha256  the SHA-256 of the source edition (the key source_sha256 of manifest.json)
  tables            one entry per table of the row file: url (the table name of the row file) and tableSchema.
  tableSchema       columns (a list), aboutUrl (optional URI template of the entity of a row, for example
                    "icd:{code}") and kb:kind (optional kind of the kb_entity row; section Missing information).
  column            titles (the column name of the row file, a text or a list of texts), name (optional name of the
                    column in a URI template; default: the first title), kb:field, and the CSVW keys propertyUrl,
                    valueUrl, lang and datatype where the field uses them.
Field (kb:field) of a column:
  code        the code of the row. A table with a field other than ignore has one code column. The entity of the
              row: aboutUrl with the values of the row, else ID:CODE.
  label       a lexical form of the meaning of the entity. The first label of a language is canonical.
  definition  a definition of the meaning. A meaning has one definition for each language. Rows with different
              definitions of one language give one meaning for each of them (Staging.meanings), and the error document
              names the texts and the rows.
  example     an example of the meaning (skos:example).
  parent      the code of a parent entity: the fact [ENTITY, propertyUrl, PARENT]. PARENT: valueUrl with the values
              of the row, else the entity rule of the code with the parent code. Without propertyUrl the predicate is
              kb:parent: the source names a parent and states no relation (section Missing information).
  fact        the fact [ENTITY, propertyUrl, VALUE]. With valueUrl the object is an entity: valueUrl with the values
              of the row. Else the object is a literal with the datatype of the column and the tag of lang.
  annotation  one key of the JSON column kb_fact.annotations of each fact of the row: propertyUrl, else the title. A
              propertyUrl kb:NAME with a public key NAME of kb/annotation_schema.py gives the key NAME (annotation_key).
  ignore      no record.
An IRI of aboutUrl, propertyUrl or valueUrl becomes a prefixed name for a namespace of kb_namespace or of
kb/ontology.py NAMESPACES (kb/rdfimport.py compact). A column of a row without a column of the map gives no record
and one line of the error document for its table.

Missing information. The import keeps each present value and names each absent one: one line of the error document and
one row of src_review_gap of the edition (finding_json: step import, gap_id and reason). A later import that gives the
absent value sets the column resolution of the row. Values of gap_id:
  row_without_record     a row that gives no record, for example a row without a code. Its passage holds the text of
                         the row (row_text) in the column summary, so a search finds it.
  value_without_record   a parent column or a fact column whose template has no value. The other columns of the row
                         give their records.
  columns_without_rule   the columns of a table with a value and without a column of the map, with their counts.
  parent_without_relation  a parent column without propertyUrl.
  entity_without_kind    the entities without a kind: a .tabs source, no kb:kind in the map, or no subject_type or
                         object_type that ENTITY_KINDS holds. A stored entity keeps its kind, and the column kb_entity.kind of a new
                         entity stays empty.
  annotation_of_repeated_title  annotation columns whose title the table repeats. No fact takes their values, because
                         the table states no column that each of them describes.
  annotation_not_public  an annotation key that the public reply does not show.

SSSOM mapping record (mapping_record). Each mapping record of an SSSOM/TSV row or of an SSSOM/RDF mapping node gives
one fact. The slots of the record follow kb/sssom.py MappingSet.slots (multi-valued slots, numbers, propagation of
the slots of the mapping set, mapping_set_id).
  direct mapping  the fact [subject_id, predicate_id, object_id]. The JSON column kb_fact.annotations holds each
                  other slot of the record, without subject_label and object_label.
  other record    a negated mapping (predicate_modifier Not): the fact [subject_id, kb:sssom_mapping, object_id].
                  A literal mapping (subject_type or object_type rdfs literal) and a mapping with sssom:NoTermFound
                  on one side: the fact [ENTITY, kb:sssom_mapping, TEXT] with the entity of the other side as the
                  subject and a literal object: the label of the literal side (else its ID), or the text
                  sssom:NoTermFound with no language. The annotations also hold predicate_id and the ID and the label
                  of the literal side. The SSSOM/RDF specification gives no direct triple [subject_id, predicate_id,
                  object_id] for these records: a direct triple of a negated mapping states the opposite of the
                  record, and the reasoning steps would use it.
  entities        the entity of each side with an ID other than sssom:NoTermFound: its prefixed name; kb_entity.iri
                  gets the IRI of the prefix map of the set (curie_map, the built-in prefixes of SSSOM). Kind:
                  subject_type or object_type (ENTITY_KINDS; without one, section Missing information).
                  subject_label and object_label become lexical forms of the meaning of the entity, with the language rule below.
  repeated triple two records of the import that give one fact (for example two records of one pair with two
                  record_id values, or two negated mappings of one pair): kb_fact holds one fact per triple, and its
                  annotations hold the JSON object {"records": [ANNOTATIONS, ...]} with the annotations of each record,
                  in the order of their JSON text (merge_annotations).
  errors          a record without predicate_id, without the ID of an entity side or without a text of a literal side,
                  and a record with no entity on either side, fails (section Missing information, row_without_record).

Language of a label, a definition and an example: the lang of the map column (or the tag of the column name of a
fixed schema), else the key language of the entry of the source list, else und. The code never sets en as a
default.

Map status (map_status): missing (no map file), invalid: REASON (the file breaks a rule of read_map), stale (the key
kb:source_sha256 differs from the SHA-256 of the source edition), or the value of kb:status. The import runs on a map
with the status proposed or reviewed. A map with another status gives no import: one line in the error document. The
map of a generic JSON source is case by case: the import of a JSON source (JSON_SUFFIXES) runs only on a map with the
status reviewed, for each value of the option --wait-for-reviewed-maps of kb/build.py (import_statuses, map_blocks).

Error document: OUT/errors.jsonl of kb/error_document.py, one JSON object per line with the keys step, source,
record, reason and time (append_errors). A new import of a source first removes the lines of step import of that
source (clear_errors), so the file holds the lines of the newest import of each source. The import writes one line
per row that fails: a table of the row file without a table of the map, a column of the map that the table does not
hold, a row without a value of the code column, a URI template without a
value, an SSSOM record that fails (SSSOM mapping record, errors). The import also writes one line per fact that takes
other annotations (New import) and one line for the triples of an SSSOM/RDF file outside its mapping sets
(import_sssom_rdf). The other rows of the source go into the knowledge base.
"""
from collections import OrderedDict
from contextlib import closing
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import annotation_schema  # noqa: E402
import error_document  # noqa: E402
import extract  # noqa: E402
import ontology  # noqa: E402
import passages  # noqa: E402
from rdfimport import compact  # noqa: E402
import sssom  # noqa: E402
from rdfimport import _merge_empty_definitions  # noqa: E402
from reasoning import fact_id  # noqa: E402
from relational import identity  # noqa: E402
import row_write  # noqa: E402

KB_IRI = ontology.NAMESPACES['kb']
CONTEXT = ['http://www.w3.org/ns/csvw', {'dc': 'http://purl.org/dc/terms/', 'kb': KB_IRI}]
MAPS_DIR = 'maps'
MAP_SUFFIX = '.csvw.json'
STATUSES = ('proposed', 'reviewed', 'rejected')
IMPORT_STATUSES = ('proposed', 'reviewed')
CREATORS = ('agent', 'user')
FIELDS = ('code', 'label', 'definition', 'example', 'parent', 'fact', 'annotation', 'ignore')
# Suffixes of a table source or a database source with publisher columns: the import needs a map file.
MAP_SUFFIXES = ('.csv', '.tsv', '.xlsx', '.xls', '.parquet', '.json') + extract.DATABASE_SUFFIXES
# Suffixes of a generic JSON source: the import needs a map with the status reviewed.
JSON_SUFFIXES = ('.json',)
SSSOM_COLUMNS = ('subject_id', 'predicate_id', 'object_id')
SSSOM_RECORD = 'kb:sssom_mapping'  # predicate of a mapping record without a direct triple (module text, SSSOM)
SSSOM_LABELS = ('subject_label', 'object_label')
RECORDS = 'records'  # key of the annotations of a fact of two or more records (merge_annotations)
# Kind of the kb_entity row of an SSSOM side by its subject_type or object_type; another type gives no kind.
ENTITY_KINDS = {'owl class': 'class', 'rdfs class': 'class', 'owl object property': 'object_property',
                'owl data property': 'datatype_property', 'owl annotation property': 'annotation_property',
                'owl named individual': 'individual', 'skos concept': 'concept', 'rdfs datatype': 'datatype',
                'rdf property': 'rdf_property'}
ERRORS_FILE = error_document.ERRORS_FILE
# The functions of the error document (kb/error_document.py) under the names of this module.
append_errors = error_document.append
clear_errors = error_document.clear
read_errors = error_document.read
SAMPLE_ROWS = 5  # rows of each table in the input of the map agent (map_input)
BATCH_ROWS = 10000  # records of one kb/ontology.py load call of import_source (module text, Memory)
SECTION_LOCATOR = 'whole document'
TEMPLATE = re.compile(r'\{([^{}]+)\}')
REPEATED_TITLE = re.compile(r' \(column \d+\)$')  # end of a repeated column title (kb/extract.py _distinct_names)
PARENT = 'kb:parent'  # predicate of a parent column without propertyUrl
PUBLIC_ANNOTATIONS = annotation_schema.PUBLIC_COMMON_ANNOTATION_KEYS | annotation_schema.PUBLIC_LEGACY_ANNOTATION_KEYS
ROW_EFFECT = ('The row gives a passage with its text, and no entity, label, definition or fact')


class RowError(ValueError):
    """A row that the import cannot read: the text is the reason of the line of the error document."""


def slug(text):
    """The text in lower case with each run of other characters than letters and digits as one underscore."""
    return re.sub(r'[^A-Za-z0-9]+', '_', str(text)).strip('_').lower() or 'value'


def declared_columns(entry):
    """{table: [column]} of the manifest entry entry: the columns of the key database, or the header line
    "columns: ..." of the key table."""
    columns = {}
    for table in (entry.get('database') or {}).get('tables') or []:
        columns[table['table']] = list(table.get('columns') or [])
    for table in entry.get('table') or []:
        if table.get('columns') is not None:
            columns[table['table']] = list(table['columns'])
            continue
        for line in table.get('header') or []:
            if line.startswith('columns: '):
                columns[table['table']] = line[len('columns: '):].split(', ')
    return columns


def repeated_titles(columns):
    """The names of columns whose title the source repeats: "unit" and "unit (column 5)" (kb/extract.py
    _distinct_names)."""
    pairs = [(REPEATED_TITLE.sub('', name), name) for name in columns if REPEATED_TITLE.search(name)]
    return {name for pair in pairs if pair[0] in columns for name in pair}


def row_tables(out, entry, samples=0):
    """{table: dict(columns, rows, sample)} of the row file of the manifest entry entry: the columns of
    declared_columns, then each other column of a row in the order of the file; the row count; the first samples
    rows (locator and columns)."""
    tables = OrderedDict()
    for table, columns in declared_columns(entry).items():
        tables[table] = dict(columns=list(columns), rows=0, sample=[])
    for row in extract.read_row_file(Path(out) / entry['rows']):
        table = tables.setdefault(row['table'], dict(columns=[], rows=0, sample=[]))
        table['rows'] += 1
        for column, _ in row['columns']:
            if column not in table['columns']:
                table['columns'].append(column)
        if len(table['sample']) < samples:
            table['sample'].append(dict(locator=row['locator'], columns=row['columns']))
    return tables


def source_schema(out, entry, source):
    """The schema of the structured source of the manifest entry entry (module text): claml, tabs, sssom, map
    or knowledge_base. None for an RDF source or a source of another class. source: the path of the source file."""
    if not extract.row_entry(entry):
        return None
    suffix = Path(entry['file']).suffix.lower()
    if suffix == '.xml':
        return 'claml'
    if entry.get('knowledge_base') is True:
        return 'knowledge_base'
    if suffix == '.tabs':
        return 'tabs'
    if suffix in extract.DATABASE_SUFFIXES and source is not None and extract.is_knowledge_base(source):
        return 'knowledge_base'
    if suffix in ('.csv', '.tsv'):
        metadata = sssom.table_metadata(entry)
        tables = declared_columns(entry)
        if tables and all(sssom.is_mapping_table(columns, metadata.get(table)) for table, columns in tables.items()):
            return 'sssom'
    return 'map'


def map_path(kb_folder, source_id):
    """The map file KB/maps/ID.csvw.json."""
    return Path(kb_folder) / MAPS_DIR / f'{source_id}{MAP_SUFFIX}'


def _titles(column):
    titles = column.get('titles')
    return [titles] if isinstance(titles, str) else list(titles) if isinstance(titles, list) else []


def read_map(path):
    """The JSON object of the map file path after the checks of the module text. ValueError with the reason for a
    file that breaks a rule."""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(f'no JSON: {error}') from None
    if not isinstance(data, dict):
        raise ValueError('no JSON object')
    if data.get('kb:status') not in STATUSES:
        raise ValueError(f"kb:status {data.get('kb:status')!r}: give one of {', '.join(STATUSES)}")
    if data.get('dc:creator') not in CREATORS:
        raise ValueError(f"dc:creator {data.get('dc:creator')!r}: give one of {', '.join(CREATORS)}")
    for key in ('dc:created', 'dc:modified', 'kb:source_sha256'):
        if not isinstance(data.get(key), str) or not data[key]:
            raise ValueError(f'no {key}')
    tables = data.get('tables')
    if not isinstance(tables, list):
        raise ValueError('no list tables')
    for table in tables:
        if not isinstance(table, dict) or not isinstance(table.get('url'), str):
            raise ValueError('a table without url')
        schema = table.get('tableSchema')
        if not isinstance(schema, dict) or not isinstance(schema.get('columns'), list):
            raise ValueError(f"table {table['url']}: no tableSchema with a list columns")
        kind = schema.get('kb:kind')
        if kind is not None and kind not in ontology.KIND_CLASS:
            raise ValueError(f"table {table['url']}: kb:kind {kind!r}: give one of {', '.join(ontology.KIND_CLASS)}")
        codes = 0
        for column in schema['columns']:
            if not isinstance(column, dict) or not _titles(column) \
                    or not all(isinstance(title, str) and title for title in _titles(column)):
                raise ValueError(f"table {table['url']}: a column without titles")
            field = column.get('kb:field')
            if field not in FIELDS:
                raise ValueError(f"table {table['url']}, column {_titles(column)[0]}: kb:field {field!r}: give one "
                                 f"of {', '.join(FIELDS)}")
            codes += field == 'code'
            if field == 'fact' and not column.get('propertyUrl'):
                raise ValueError(f"table {table['url']}, column {_titles(column)[0]}: a fact column without "
                                 'propertyUrl')
        used = any(column['kb:field'] != 'ignore' for column in schema['columns'])
        if used and codes != 1:
            raise ValueError(f"table {table['url']}: {codes} code columns; a table with a field other than ignore "
                             'has one code column')
    return data


def map_status(kb_folder, entry):
    """(status, map) of the manifest entry entry (module text, Map status). map: the JSON object, or None."""
    path = map_path(kb_folder, entry['id'])
    if not path.is_file():
        return 'missing', None
    try:
        data = read_map(path)
    except (OSError, ValueError) as error:
        return f'invalid: {error}', None
    if data['kb:source_sha256'] != entry.get('source_sha256'):
        return 'stale', data
    return data['kb:status'], data


def import_statuses(entry):
    """The map statuses of an import of the manifest entry entry: reviewed for a JSON source (JSON_SUFFIXES), else
    IMPORT_STATUSES."""
    return ('reviewed',) if Path(entry['file']).suffix.lower() in JSON_SUFFIXES else IMPORT_STATUSES


def map_blocks(entry, status, wait):
    """True when the map status status (map_status) of the manifest entry entry stops the import: a status outside
    import_statuses, or with wait true a status other than reviewed."""
    return status not in import_statuses(entry) or (wait and status != 'reviewed')


def map_input(out, entry, kb_folder, status):
    """The input of the map agent for the manifest entry entry: id, file, source_sha256, map (the path of the map
    file), status (map_status) and tables (row_tables with SAMPLE_ROWS rows per table)."""
    tables = row_tables(out, entry, SAMPLE_ROWS)
    return dict(id=entry['id'], file=entry['file'], source_sha256=entry.get('source_sha256'),
                map=str(map_path(kb_folder, entry['id'])), status=status,
                tables=[dict(table=name, **value) for name, value in tables.items()])


def map_digest(kb_folder, source_id):
    """The SHA-256 of the map file of source_id."""
    return extract.sha256_file(map_path(kb_folder, source_id))


# ---------------------------------------------------------------- rows

def _locator_keys(row):
    """The JSON object of the row locator TABLE {JSON}."""
    text = row['locator'][len(row['table']) + 1:]
    try:
        keys = json.loads(text)
    except ValueError:
        return {}
    return keys if isinstance(keys, dict) else {}


def row_text(columns):
    """The text "COLUMN: VALUE; ..." of the pairs columns of one row, in the order of the row file."""
    return '; '.join(f'{column}: {value}' for column, value in columns)


def annotation_key(name):
    """The key of the column kb_fact.annotations for the prefixed name name: kb:NAME of a public key NAME gives
    NAME."""
    return name[3:] if name.startswith('kb:') and name[3:] in PUBLIC_ANNOTATIONS else name


def _record(entity, kind, iri=None):
    """kind: None when the source states no kind of the entity."""
    return dict(entity=entity, iri=iri, kind=kind, labels=[], definitions=[], examples=[], facts=[],
                annotations={}, extra=[], errors=[])


def _literal(record, predicate, value, language=None, datatype=None):
    record['facts'].append(dict(triple=[record['entity'], predicate, value], object_kind='literal',
                                datatype=datatype, language=language))


def _link(record, predicate, entity):
    record['facts'].append(dict(triple=[record['entity'], predicate, entity], object_kind='entity',
                                datatype=None, language=None))


NOTES = {
    'columns_without_rule': 'columns without a rule in the map: {names}. These values are in no record',
    'parent_without_relation': 'parent columns without propertyUrl in the map: {names}. The relation is unknown: the '
                               'facts of these columns hold the predicate ' + PARENT + ', and no fact states a subclass',
    'annotation_of_repeated_title': 'annotation columns whose title the table repeats: {names}. The table states no '
                                    'column that each of them describes, so no fact holds their values',
    'annotation_not_public': 'annotation keys or values that the public reply does not show: {names}. The column '
                             'kb_fact.annotations holds them'}


class Rules:
    """The prefixes of the names of a source: kb_namespace and kb/ontology.py NAMESPACES."""

    def __init__(self, source_id, language, prefixes):
        self.source_id = source_id
        self.language = language or ontology.UNDETERMINED
        self.literal_language = language
        self.prefixes = dict(ontology.NAMESPACES, **prefixes)
        self.mapping_sets = {}  # {table: kb/sssom.py MappingSet} of an SSSOM/TSV source
        self.notes = OrderedDict()  # {(gap_id, table, name): [count of values, first locator]} of the module text

    def note(self, gap_id, table, name, locator):
        self.notes.setdefault((gap_id, table, name), [0, locator])[0] += 1

    def gaps(self):
        """The gaps of the notes as (gap_id, locator, reason), one for each table and kind of note."""
        tables = OrderedDict()
        for (gap_id, table, name), (count, locator) in self.notes.items():
            tables.setdefault((gap_id, table), []).append(f'{name} ({count} values, first row {locator})')
        for (gap_id, table), names in tables.items():
            yield gap_id, f'table {table}', NOTES[gap_id].format(names=', '.join(names))

    def name(self, value):
        """(entity_id, iri) of a name: an IRI gets its prefixed name and keeps the IRI; another text is the
        name."""
        if re.match(r'[A-Za-z][A-Za-z0-9+.-]*://', value):
            return compact(value, self.prefixes), value
        return value, None

    def code_entity(self, code):
        return f'{self.source_id}:{code}'


def claml_record(rules, row, columns):
    """The record of one row of a ClaML table (module text, schema claml)."""
    table, keys = row['table'], _locator_keys(row)
    sid = rules.source_id
    if table == 'Class':
        entity = rules.code_entity(keys.get('code'))
    elif table == 'Modifier':
        entity = f'{sid}:modifier:{keys.get("code")}'
    elif table == 'ModifierClass':
        entity = f'{sid}:modifier:{keys.get("modifier")}:{keys.get("code")}'
    else:
        return None
    if keys.get('code') is None:
        raise RowError('no code in the row locator')
    record = _record(entity, 'class')
    preferred = []
    for column, value in row['columns']:
        if column == 'SuperClass':
            _link(record, 'rdfs:subClassOf', rules.code_entity(value) if table == 'Class' else
                  f'{sid}:modifier:{value}')
        elif column == 'SubClass':
            continue
        elif column in ('ModifiedBy', 'ExcludeModifier'):
            _link(record, 'kb:claml_' + slug(column), f'{sid}:modifier:{value}')
        elif column in ('kind', 'usage'):
            _literal(record, 'kb:claml_' + column, value)
        elif column.startswith('Meta '):
            _literal(record, 'kb:claml_meta_' + slug(column[5:]), value)
        elif column.startswith('Rubric '):
            match = re.fullmatch(r'Rubric (\S+)(?: \((.+)\))?', column)
            kind, tag = (match.group(1), match.group(2)) if match else (column[7:], None)
            language = tag or rules.language
            if kind == 'preferred':
                preferred.append((value, language))
            elif kind == 'preferredLong':
                record['labels'].append((value, language))
            elif kind == 'definition':
                record['definitions'].append((value, language))
            else:
                _literal(record, 'kb:claml_rubric_' + slug(kind), value, tag or rules.literal_language)
    record['labels'] = preferred + record['labels']
    return record


def tabs_record(rules, row, columns):
    """The record of one row of a .tabs block (module text, schema tabs). A block without the column Code gives no
    record."""
    if extract.TABS_CODE_COLUMN not in columns:
        return None
    values = dict(row['columns'])
    code = values.get(extract.TABS_CODE_COLUMN)
    if not code:
        raise RowError(f'no value of the column {extract.TABS_CODE_COLUMN}')
    record = _record(rules.code_entity(code), None)
    for column, value in row['columns']:
        if column == extract.TABS_CODE_COLUMN:
            continue
        if column.casefold().startswith('libell'):
            record['labels'].append((value.strip(), rules.language))
        else:
            _literal(record, 'kb:tabs_' + slug(column), value)
    return record


def _side(rules, mapping_set, slots, side):
    """(entity, iri, text) of the side side (subject or object) of an SSSOM mapping record: entity and iri for a side
    with an ID, text for a literal side (its label, else its ID) and for the side sssom:NoTermFound (the text
    sssom:NoTermFound). RowError for a side without a value."""
    if slots.get(f'{side}_type') == sssom.LITERAL_TYPE:
        text = slots.get(f'{side}_label') or slots.get(f'{side}_id')
        if not text:
            raise RowError(f'no value of the column {side}_label')
        return None, None, str(text)
    value = slots.get(f'{side}_id')
    if not value:
        raise RowError(f'no value of the column {side}_id')
    if str(value) == sssom.NO_TERM_FOUND:
        return None, None, sssom.NO_TERM_FOUND
    entity, iri = rules.name(str(value))
    return entity, iri or sssom.expand(entity, mapping_set.prefixes), None


def mapping_record(rules, mapping_set, values):
    """The record of one SSSOM mapping record (module text, SSSOM mapping record). values: the slots of the TSV row
    or of the RDF mapping node before kb/sssom.py MappingSet.slots."""
    slots = mapping_set.slots(values)
    if not slots.get('predicate_id'):
        raise RowError('no value of the column predicate_id')
    subject, subject_iri, subject_text = _side(rules, mapping_set, slots, 'subject')
    other, other_iri, other_text = _side(rules, mapping_set, slots, 'object')
    if subject is None and other is None:
        raise RowError('a mapping with a literal or sssom:NoTermFound on each side: no entity for the fact')
    predicate = rules.name(str(slots['predicate_id']))[0]
    annotations = {key: value for key, value in slots.items() if key not in SSSOM_COLUMNS + SSSOM_LABELS}
    records = []
    for entity, iri, side in ((subject, subject_iri, 'subject'), (other, other_iri, 'object')):
        if entity is None:
            continue
        record = _record(entity, ENTITY_KINDS.get(slots.get(f'{side}_type')), iri)
        if slots.get(f'{side}_label'):
            record['labels'].append((str(slots[f'{side}_label']), rules.language))
        records.append(record)
    record = records[0]
    record['extra'] = records[1:]
    direct = subject_text is None and other_text is None and slots.get('predicate_modifier') != sssom.NEGATED
    if direct:
        _link(record, predicate, other)
    else:
        annotations['predicate_id'] = predicate
        literal = subject_text if subject_text is not None else other_text
        if literal is None:
            _link(record, SSSOM_RECORD, other)
        else:
            side = 'subject' if subject_text is not None else 'object'
            for key in (f'{side}_id', f'{side}_label'):
                if slots.get(key):
                    annotations[key] = slots[key]
            no_term = slots.get(f'{side}_type') != sssom.LITERAL_TYPE
            _literal(record, SSSOM_RECORD, literal, None if no_term else rules.literal_language)
    record['annotations'] = annotations
    return record


def sssom_record(rules, row, columns):
    """The record of one SSSOM/TSV mapping row (mapping_record) with the mapping set of the table of the row."""
    values = OrderedDict()
    for column, value in row['columns']:
        values.setdefault(column, value)
    mapping_set = rules.mapping_sets.get(row['table']) or sssom.MappingSet({})
    return mapping_record(rules, mapping_set, values)


FIXED = {'claml': claml_record, 'tabs': tabs_record, 'sssom': sssom_record}


def expand(template, values):
    """The URI template template with the value of each column name of values. RowError for a name without a
    value."""
    def value(match):
        name = match.group(1)
        if not values.get(name):
            raise RowError(f'template {template}: no value of the column {name}')
        return quote(values[name], safe="-._~:/#@!$&'()*+,;=")
    return TEMPLATE.sub(value, template)


def _datatype(column):
    datatype = column.get('datatype')
    if isinstance(datatype, dict):
        datatype = datatype.get('base')
    if not datatype or datatype == 'string':
        return None
    return datatype if ':' in datatype else f'xsd:{datatype}'


class MapRules:
    """The rules of the map file of one source for one table (module text, Map file)."""

    def __init__(self, table):
        schema = table['tableSchema']
        self.about = schema.get('aboutUrl')
        self.name = table['url']
        self.kind = schema.get('kb:kind')
        self.columns = {}
        self.names = {}
        self.code = None
        self.repeated = set()  # titles of the columns whose title the table repeats (repeated_titles)
        for column in schema['columns']:
            titles = _titles(column)
            for title in titles:
                self.columns.setdefault(title, column)
            self.names[column.get('name') or titles[0]] = titles
            if column['kb:field'] == 'code':
                self.code = column
        self.used = any(column['kb:field'] != 'ignore' for column in schema['columns'])

    def wrong_columns(self, known):
        """The titles of the columns of the map of each column that is not in known (a list of names)."""
        return [_titles(column)[0] for column in {id(c): c for c in self.columns.values()}.values()
                if not any(title in known for title in _titles(column))]

    def record(self, rules, row):
        if not self.used:
            return None
        by_title = OrderedDict()
        for column, value in row['columns']:
            by_title.setdefault(column, value)
        values = {name: next((by_title[t] for t in titles if by_title.get(t)), None)
                  for name, titles in self.names.items()}
        code = next((by_title[t] for t in _titles(self.code) if by_title.get(t)), None)
        if not code:
            raise RowError(f'no value of the code column {_titles(self.code)[0]}')
        entity, iri = rules.name(expand(self.about, values)) if self.about else (rules.code_entity(code), None)
        record = _record(entity, self.kind, iri)
        for title, value in by_title.items():
            column = self.columns.get(title)
            if column is None:
                if value:
                    rules.note('columns_without_rule', self.name, title, row['locator'])
                continue
            try:
                self._column(rules, record, column, title, value, values, row['locator'])
            except RowError as error:
                record['errors'].append(f'column {title}: {error}. The value "{value}" of the column gives no fact, and '
                                        'the other columns of the row give their records')
        return record

    def _column(self, rules, record, column, title, value, values, locator):
        """Write the value of one column of the row into record. RowError for a template without a value."""
        field = column['kb:field']
        language = column.get('lang') or rules.language
        if field == 'label':
            record['labels'].append((value, language))
        elif field == 'definition':
            record['definitions'].append((value, language))
        elif field == 'example':
            record['examples'].append((value, language))
        elif field == 'parent':
            if column.get('valueUrl'):
                parent = rules.name(expand(column['valueUrl'], values))[0]
            elif self.about:
                name = column.get('name') or _titles(column)[0]
                code_name = self.code.get('name') or _titles(self.code)[0]
                parent = rules.name(expand(self.about, dict(values, **{code_name: value, name: value})))[0]
            else:
                parent = rules.code_entity(value)
            if not column.get('propertyUrl'):
                rules.note('parent_without_relation', self.name, title, locator)
            _link(record, rules.name(column.get('propertyUrl') or PARENT)[0], parent)
        elif field == 'fact':
            predicate = rules.name(column['propertyUrl'])[0]
            if column.get('valueUrl'):
                _link(record, predicate, rules.name(expand(column['valueUrl'], values))[0])
            else:
                datatype = _datatype(column)
                _literal(record, predicate, value, None if datatype else
                         column.get('lang') or rules.literal_language, datatype)
        elif field == 'annotation' and title in self.repeated:
            rules.note('annotation_of_repeated_title', self.name, title, locator)
        elif field == 'annotation':
            name = rules.name(column['propertyUrl'])[0] if column.get('propertyUrl') else title
            key = annotation_key(name)
            if record['annotations'].get(key, value) != value:
                key = name if name not in record['annotations'] else title
            record['annotations'][key] = value
            if key not in PUBLIC_ANNOTATIONS or not annotation_schema.public_annotations({key: value}):
                rules.note('annotation_not_public', self.name, key, locator)


STAGING = (
    'CREATE TEMP TABLE import_passage(ord INTEGER PRIMARY KEY, passage_id TEXT UNIQUE, locator TEXT, summary TEXT)',
    'CREATE TEMP TABLE import_gap(ord INTEGER PRIMARY KEY, gap_key TEXT UNIQUE, gap_id TEXT, locator TEXT, reason TEXT)',
    'CREATE TEMP TABLE import_entity(ord INTEGER PRIMARY KEY, entity_id TEXT UNIQUE, iri TEXT, kind TEXT)',
    'CREATE TEMP TABLE import_fact(ord INTEGER PRIMARY KEY, fact_id TEXT UNIQUE, record TEXT)',
    'CREATE TEMP TABLE import_word(ord INTEGER PRIMARY KEY, entity_id TEXT, field TEXT, text TEXT, language TEXT, '
    'passage_id TEXT)',
    'CREATE INDEX temp.import_word_entity ON import_word(entity_id, ord)',
    'CREATE TEMP TABLE import_meaning(meaning_id TEXT PRIMARY KEY)',
    'CREATE TEMP TABLE import_form(meaning_id TEXT, form_id TEXT, PRIMARY KEY(meaning_id, form_id))')


def merge_annotations(stored, given):
    """The annotations of one fact of two records of one import (module text, SSSOM mapping record, repeated triple):
    the annotations of one record when both records give equal annotations, else {"records": [ANNOTATIONS, ...]} with
    each distinct annotations object of stored and given in the order of its JSON text."""
    items = []
    for value in (stored, given):
        if isinstance(value, dict) and list(value) == [RECORDS] and isinstance(value[RECORDS], list):
            items += value[RECORDS]
        elif value:
            items.append(value)
    unique = {json.dumps(item, ensure_ascii=False, sort_keys=True): item for item in items}
    if len(unique) == 1:
        return next(iter(unique.values()))
    return {RECORDS: [unique[key] for key in sorted(unique)]} if unique else None


class Staging:
    """The records of the rows of one source in temporary tables of the connection (module text, Memory): one
    passage per row, one entity per entity name, the words (label, definition, example) of each entity and the facts.
    The pages of BATCH_ROWS records go to kb/ontology.py load."""

    def __init__(self, connection, section_id, domain_id):
        self.db, self.section_id, self.domain_id = connection, section_id, domain_id
        for sql in STAGING:
            connection.execute(sql)

    def passage(self, locator, summary=None):
        pid = identity('psg', self.section_id, locator)
        self.db.execute('INSERT OR IGNORE INTO import_passage(passage_id,locator,summary) VALUES (?,?,?)',
                        (pid, locator, summary))
        return pid

    def add(self, record, passage_id):
        """Stage record and its extra records. A fact of an earlier record of the import takes the annotations of
        both records (merge_annotations)."""
        entity = record['entity']
        self.db.execute('INSERT OR IGNORE INTO import_entity(entity_id,iri,kind) VALUES (?,?,?)',
                        (entity, record['iri'], record['kind']))
        for column in ('iri', 'kind'):
            if record[column]:
                self.db.execute(f'UPDATE import_entity SET {column}=? WHERE entity_id=? AND {column} IS NULL',
                                (record[column], entity))
        words = [('label', text, language) for text, language in record['labels']]
        words += [('definition', text, language) for text, language in record['definitions']]
        words += [('example', text, language) for text, language in record['examples']]
        self.db.executemany('INSERT INTO import_word(entity_id,field,text,language,passage_id) VALUES (?,?,?,?,?)',
                            [(entity, field, text, language, passage_id) for field, text, language in words])
        for fact in record['facts']:
            row = dict(triple=fact['triple'], passage_id=passage_id, object_kind=fact['object_kind'])
            for name in ('datatype', 'language'):
                if fact[name]:
                    row[name] = fact[name]
            if record['annotations']:
                row['annotations'] = dict(record['annotations'])
            fid = fact_id(*fact['triple'], fact['object_kind'], fact['datatype'], fact['language'])
            cursor = self.db.execute('INSERT OR IGNORE INTO import_fact(fact_id,record) VALUES (?,?)',
                                     (fid, json.dumps(row, ensure_ascii=False)))
            if cursor.rowcount == 0 and row.get('annotations'):
                stored = json.loads(self.db.execute('SELECT record FROM import_fact WHERE fact_id=?',
                                                    (fid,)).fetchone()[0])
                merged = merge_annotations(stored.get('annotations'), row['annotations'])
                if merged != stored.get('annotations'):
                    stored['annotations'] = merged
                    self.db.execute('UPDATE import_fact SET record=? WHERE fact_id=?',
                                    (json.dumps(stored, ensure_ascii=False), fid))
        for other in record['extra']:
            self.add(other, passage_id)

    def pages(self, table, columns):
        """The rows of the temporary table table, BATCH_ROWS rows per page, in the order of the import."""
        last = 0
        while True:
            rows = self.db.execute(f'SELECT ord,{columns} FROM {table} WHERE ord>? ORDER BY ord LIMIT ?',
                                   (last, BATCH_ROWS)).fetchall()
            if not rows:
                return
            last = rows[-1][0]
            yield [row[1:] for row in rows]

    def meanings(self, entity):
        """(meanings, forms, disagreements) of the words of entity. An entity with a label, a definition or an example
        has one meaning, and one more meaning for each row whose definition of a language differs from the definition
        of the earlier rows. Each meaning has the labels of the entity. An example goes to the meaning of its row, else
        to the first meaning. disagreements: (language, text, passage ID, first text, first passage ID) of each
        definition that differs from the first definition of its language."""
        groups, first_of, labels, examples, first = [], OrderedDict(), [], [], None
        rows = OrderedDict()  # passage ID -> one {language: text} for each position of a language in the row
        for field, text, language, passage_id in self.db.execute(
                'SELECT field,text,language,passage_id FROM import_word WHERE entity_id=? ORDER BY ord', (entity,)):
            first = first or passage_id
            if field == 'definition':
                sets = rows.setdefault(passage_id, [])
                target = next((s for s in sets if s.get(language, text) == text), None)
                if target is None:
                    target = {}
                    sets.append(target)
                target[language] = text
                first_of.setdefault(language, (text, passage_id))
            elif field == 'label':
                labels.append((text, language, passage_id))
            else:
                examples.append((text, language, passage_id))
        disagreements, seen_texts = [], set()
        for passage_id, sets in rows.items():
            for texts in sets:
                group = next((g for g in groups if all(g['texts'].get(lang, (text,))[0] == text
                                                       for lang, text in texts.items())), None)
                if group is None:
                    group = dict(texts=OrderedDict(), rows=set())
                    groups.append(group)
                group['rows'].add(passage_id)
                for language, text in texts.items():
                    group['texts'].setdefault(language, (text, passage_id))
                    if text != first_of[language][0] and (language, text) not in seen_texts:
                        seen_texts.add((language, text))
                        disagreements.append((language, text, passage_id, *first_of[language]))
        groups = groups or [dict(texts={}, rows=set())]
        meanings, forms, ids = [], [], set()
        for number, group in enumerate(groups):
            values = [{'@value': text, '@language': language} for language, (text, _) in group['texts'].items()]
            text = values[0]['@value'] if values else ''
            passage = next(iter(group['texts'].values()))[1] if values else first
            mid = identity('mean', entity, self.domain_id, text)
            if mid in ids:  # an earlier meaning starts with the same text in another language
                mid = identity('mean', entity, self.domain_id, *(part for v in values for part in v.values()))
            ids.add(mid)
            meaning = dict(meaning_id=mid, entity_id=entity, domain_id=self.domain_id, definition=text,
                           definitions=values, authority='domain_passage', passage_id=passage)
            own = OrderedDict(((value, language), None) for value, language, row in examples if row in group['rows'] or
                              number == 0 and not any(row in g['rows'] for g in groups))
            if own:
                meaning['examples'] = [{'@value': value, '@language': language} for value, language in own]
            meanings.append(meaning)
            canonical, seen = set(), set()
            for written, language, passage_id in labels:
                if (written, language) in seen:
                    continue
                seen.add((written, language))
                form_type = ontology._form_type(written, language in canonical)
                if form_type == 'canonical':
                    canonical.add(language)
                forms.append(dict(meaning_id=mid, written_form=written, language=language, passage_id=passage_id,
                                  form_type=form_type))
        return meanings, forms, disagreements

    def meaning_pages(self, disagreements=None):
        """Pages of (meanings, forms) of the entities with words, BATCH_ROWS entities per page. disagreements: a list
        that takes (locator, reason) of each definition that differs from an earlier definition of its entity."""
        for page in self.pages('import_entity', 'entity_id'):
            entities = [entity for entity, in page if self.db.execute(
                'SELECT 1 FROM import_word WHERE entity_id=? LIMIT 1', (entity,)).fetchone()]
            meanings, forms = [], []
            for entity in entities:
                given, entity_forms, differ = self.meanings(entity)
                meanings += given
                forms += entity_forms
                if disagreements is not None:
                    for language, text, passage, first, first_passage in differ:
                        where, first_where = (self.db.execute('SELECT locator FROM import_passage WHERE passage_id=?',
                                                              (p,)).fetchone()[0] for p in (passage, first_passage))
                        disagreements.append((where, f'two definitions of {entity} in the language {language} disagree: '
                                                     f'"{first}" from {first_where}, "{text}" from {where}. The '
                                                     'knowledge base holds one meaning for each definition'))
            yield meanings, forms


def _import_gaps(db, edition):
    """The rows of src_review_gap of edition that a code import wrote: (gap_key, gap_id, locator, resolution)."""
    if not ontology._columns(db, 'src_review_gap'):
        return []
    return db.execute("SELECT gap_key,gap_id,locator,resolution FROM src_review_gap WHERE edition_id=? AND "
                      "json_extract(finding_json,'$.step')='import'", (edition,)).fetchall()


def write_gaps(db, edition, source_id, source_sha256, review_sha256, totals):
    """Write the staged gaps (import_gap) as rows of src_review_gap, and set the resolution of each stored gap of a
    code import of the edition that this import gives no more. A gap that comes back is open again. Result: the count
    of the staged gaps."""
    stored = {key: resolution for key, _, _, resolution in _import_gaps(db, edition)}
    count = db.execute('SELECT count(*) FROM import_gap').fetchone()[0]
    ordinal = (db.execute('SELECT max(ordinal) FROM src_review_gap WHERE edition_id=? AND source_sha256=? AND '
                          'review_sha256=?', (edition, source_sha256, review_sha256)).fetchone()[0] if stored else None)
    ordinal, last = -1 if ordinal is None else ordinal, 0
    while rows := db.execute('SELECT ord,gap_key,gap_id,locator,reason FROM import_gap WHERE ord>? ORDER BY ord LIMIT ?',
                             (last, BATCH_ROWS)).fetchall():
        last, gaps = rows[-1][0], []
        for _, key, gap_id, locator, reason in rows:
            if key not in stored:
                ordinal += 1
                gaps.append(dict(gap_key=key, edition_id=edition, source_id=source_id, source_sha256=source_sha256,
                                 review_sha256=review_sha256, ordinal=ordinal, gap_id=gap_id, locator=locator,
                                 finding_json=json.dumps(dict(step='import', gap_id=gap_id, reason=reason),
                                                         ensure_ascii=False)))
        _load(db, dict(review_gaps=gaps), totals)
    given = {key for key, in db.execute('SELECT gap_key FROM import_gap')}
    text = f'a later import of the source gives no such gap: source SHA-256 {source_sha256}, rules SHA-256 {review_sha256}'
    changes = [(key, None if key in given else text) for key, resolution in stored.items()
               if (resolution is None) != (key in given)]
    if changes:
        db.commit()
        with db:
            db.execute('BEGIN IMMEDIATE')
            for key, resolution in changes:
                row_write.write(db, 'src_review_gap', changes=dict(resolution=resolution), where='gap_key=?', params=(key,))
    return count


def _content(db, table, where, params):
    """The first BATCH_ROWS rows of table that match where, as dicts of the content columns. kb_fact gives one row for
    each open support of an asserted fact."""
    if table == 'kb_fact':
        cursor = db.execute(f'SELECT * FROM {OPEN_SUPPORTS} WHERE {where} LIMIT {BATCH_ROWS}', params)
    else:
        cursor = db.execute(f'SELECT {",".join(ontology.content_columns(db, table))} FROM {table} WHERE {where} '
                            f'LIMIT {BATCH_ROWS}', params)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _load(db, data, totals):
    """kb/ontology.py load of data after the commit of the temporary tables; adds the inserted counts to totals."""
    db.commit()
    for table, count in ontology.load(db, data).get('inserted', {}).items():
        totals[table] = totals.get(table, 0) + count


SECTION_PASSAGES = 'SELECT passage_id FROM src_source_passage WHERE section_id=?'
# The open supports of the asserted facts, one row for each passage that states a fact, with the columns of kb_fact.
OPEN_SUPPORTS = f"""(SELECT f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.datatype,f.language,f.passage_id,
      f.valid_from,f.valid_until,f.annotations FROM kb_fact f WHERE f.origin='asserted' AND f.valid_until IS NULL
      AND NOT EXISTS(SELECT 1 FROM {ontology.SUPPORT_TABLE} s WHERE s.fact_id=f.fact_id AND s.passage_id=f.passage_id)
    UNION ALL SELECT f.fact_id,f.subject,f.predicate,f.object,f.object_kind,f.datatype,f.language,s.passage_id,
      s.valid_from,s.valid_until,s.annotations FROM {ontology.SUPPORT_TABLE} s JOIN kb_fact f USING(fact_id)
      WHERE s.status='active' AND s.valid_until IS NULL)"""
STALE_FACTS = (f"passage_id IN ({SECTION_PASSAGES}) AND fact_id NOT IN (SELECT fact_id FROM temp.import_fact)")
STALE_MEANINGS = (f'valid_until IS NULL AND passage_id IN ({SECTION_PASSAGES}) '
                  'AND meaning_id NOT IN (SELECT meaning_id FROM temp.import_meaning)')


def _closed_fact(row, as_of):
    record = dict(triple=[row['subject'], row['predicate'], row['object']], object_kind=row['object_kind'],
                  passage_id=row['passage_id'], valid_from=row['valid_from'], valid_until=as_of)
    for name in ('datatype', 'language'):
        if row[name]:
            record[name] = row[name]
    if row.get('annotations'):
        record['annotations'] = json.loads(row['annotations'])
    return record


def _closed_meaning(row, as_of):
    for key in ('definitions', 'examples'):
        row[key] = json.loads(row[key])
    return dict(row, valid_until=as_of)


def stated_as_of(db_path):
    """The key as_of of the checks.json of the KB folder of db_path, or None without this key."""
    path, checks = passages.read_checks(passages.kb_checks(db_path))
    return passages.checks_option(path, checks, 'as_of') if checks and 'as_of' in checks else None


def open_stale(db, section_id):
    """The records that close_stale ends at a date: (fact IDs, meaning IDs), sorted."""
    return tuple([key for key, in db.execute(f'SELECT DISTINCT {key} FROM {table} WHERE {where} ORDER BY 1', (section_id,))]
                 for table, key, where in ((OPEN_SUPPORTS, 'fact_id', STALE_FACTS), ('kb_meaning', 'meaning_id', STALE_MEANINGS)))


def close_stale(db, section_id, as_of, totals):
    """Set valid_until = as_of on each current asserted fact and each current meaning that cites a passage of
    section_id and that the new import gives no more (module text, New import), BATCH_ROWS rows per load. A fact that a
    passage of another section states stays current: the close ends the support of section_id only. Result:
    (facts, meanings), the counts of closed rows."""
    counts = []
    for table, where, closed in (('kb_fact', STALE_FACTS, _closed_fact), ('kb_meaning', STALE_MEANINGS,
                                                                          _closed_meaning)):
        count = 0
        while True:
            rows = _content(db, table, where, (section_id,))
            if not rows:
                break
            key = 'fact_id' if table == 'kb_fact' else 'meaning_id'
            _load(db, {'facts' if table == 'kb_fact' else 'meanings': [closed(row, as_of) for row in rows]}, totals)
            left = (any(s['passage_id'] == rows[0]['passage_id'] and s['valid_until'] is None
                        for s in ontology.reasoning.fact_supports(db, rows[0][key])) if table == 'kb_fact' else
                    db.execute(f'SELECT valid_until FROM {table} WHERE {key}=?', (rows[0][key],)).fetchone()[0] is None)
            if left:
                raise ValueError(f'{table} {rows[0][key]}: the load set no valid_until')
            count += len(rows)
        counts.append(count)
    return tuple(counts)


def _held_forms(db, forms, held):
    """The forms of data for the held meanings held without the forms that a meaning holds already; a second
    canonical form of one language becomes a synonym."""
    kept, canonical = [], {}
    for form in forms:
        mid = form['meaning_id']
        if mid not in held:
            kept.append(form)
            continue
        if mid not in canonical:
            canonical[mid] = {language for language, in db.execute(
                "SELECT f.language FROM kb_meaning_form mf JOIN kb_lexical_form f USING(form_id) "
                "WHERE mf.meaning_id=? AND mf.form_type='canonical'", (mid,))}
        if db.execute('SELECT 1 FROM kb_meaning_form WHERE meaning_id=? AND form_id=?',
                      (mid, ontology.form_id(form['written_form'], form['language']))).fetchone():
            continue
        form_type = ontology._form_type(form['written_form'], form['language'] in canonical[mid])
        if form_type == 'canonical':
            canonical[mid].add(form['language'])
        kept.append(dict(form, form_type=form_type))
    return kept


def withdraw_stale_forms(db, section_id, dated=True):
    """Withdraw each form of a current meaning that cites a passage of section_id and that the new import gives no
    more (module text, New import), BATCH_ROWS forms per call of kb/ontology.py withdraw. Result: the count of
    withdrawn forms."""
    count = 0
    while True:
        rows = db.execute(
            'SELECT mf.meaning_id,f.written_form,f.language FROM kb_meaning_form mf JOIN kb_lexical_form f '
            f'USING(form_id) JOIN current_meaning m USING(meaning_id) WHERE mf.passage_id IN ({SECTION_PASSAGES}) '
            # A meaning that has an end date, or that stays open without a date (open_stale), keeps its forms.
            f'{"" if dated else "AND m.meaning_id IN (SELECT meaning_id FROM temp.import_meaning) "}'
            'AND NOT EXISTS(SELECT 1 FROM temp.import_form i WHERE i.meaning_id=mf.meaning_id AND '
            f'i.form_id=mf.form_id) ORDER BY 1,2,3 LIMIT {BATCH_ROWS}', (section_id,)).fetchall()
        if not rows:
            return count
        db.commit()
        ontology.withdraw(db, dict(reason=f'code import of {section_id}: the new import gives no such form',
                                   forms=[dict(meaning_id=m, written_form=w, language=lang) for m, w, lang in rows]))
        count += len(rows)


def import_source(db_path, out, entry, source_entry, kb_folder, domain_id, schema):
    """Import the row file of the manifest entry entry into the database db_path (module text). source_entry: the
    entry of the source list (key language). schema: the result of source_schema (a fixed schema or map). The
    caller writes the section row sec:ID. Result: dict(rows, failed, failed_values, entities, meanings, forms, facts,
    inserted, closed, changed_annotations, disagreements, gaps): failed counts the rows without a record,
    failed_values the values without a record, disagreements the definitions that differ from an earlier one, and gaps
    the rows of src_review_gap of this import. ValueError for a map with a status that blocks the import (map_blocks) or another source_sha256: no row
    goes into the database. The lines of the error document of an earlier import of the source go away first."""
    source_id = entry['id']
    clear_errors(out, 'import', source_id)
    language = source_entry.get('language') if isinstance(source_entry.get('language'), str) else None
    tables = row_tables(out, entry)
    table_rules, failed_tables = {}, {}
    if schema == 'map':
        status, data = map_status(kb_folder, entry)
        if map_blocks(entry, status, False):
            raise ValueError(f'map {map_path(kb_folder, source_id)}: status {status}; the import needs the status '
                             + ' or '.join(import_statuses(entry)))
        for table in data['tables']:
            table_rules[table['url']] = MapRules(table)
        for name, table in tables.items():
            rule = table_rules.get(name)
            if rule is None:
                failed_tables[name] = f'table {name}: the map holds no table {name}'
                continue
            rule.repeated = repeated_titles(table['columns'])
            wrong = rule.wrong_columns(table['columns'])
            if wrong:
                failed_tables[name] = f"table {name}: the table holds no column {', '.join(wrong)} of the map"

    def records(rules):
        if schema == 'sssom':
            metadata, filled = sssom.table_metadata(entry), filled_columns(out, entry)
            rules.mapping_sets = {name: sssom.MappingSet(metadata.get(name), filled.get(name, ()))
                                  for name in tables}
        for row in extract.read_row_file(Path(out) / entry['rows']):
            if row['table'] in failed_tables:
                yield row['locator'], RowError(failed_tables[row['table']]), row['columns']
                continue
            try:
                if schema == 'map':
                    record = table_rules[row['table']].record(rules, row)
                else:
                    record = FIXED[schema](rules, row, tables[row['table']]['columns'])
            except RowError as error:
                record = error
            yield row['locator'], record, row['columns']

    review = map_path(kb_folder, source_id) if schema == 'map' else Path(__file__)
    return _import(db_path, out, entry, language, domain_id, records, extract.sha256_file(review),
                   [name for name, rule in table_rules.items() if rule.used and rule.kind is None])


def filled_columns(out, entry):
    """{table: set of the columns with a value in a row} of the row file of the manifest entry entry."""
    filled = {}
    for row in extract.read_row_file(Path(out) / entry['rows']):
        filled.setdefault(row['table'], set()).update(column for column, _ in row['columns'])
    return filled


def rdf_locator(path, number):
    """The passage locator FILE {"mapping":N} of the mapping record number N (from 1) of an SSSOM/RDF file."""
    return f'{Path(path).name} {json.dumps(dict(mapping=number), separators=(",", ":"))}'


def import_sssom_rdf(db_path, out, entry, source_entry, source_path, domain_id):
    """Import the SSSOM/RDF file source_path of the manifest entry entry into the database db_path: one fact per
    mapping record (mapping_record, kb/sssom.py rdf_mappings). Passage locator: rdf_locator, in the order of
    rdf_mappings. The other arguments and the result: as import_source, with the key skipped_triples (kb/sssom.py
    Mappings.other_triples). A file with skipped triples gives one line of the error document. ValueError when no
    format reads the file or when the file holds no mapping set: no row goes into the database."""
    clear_errors(out, 'import', entry['id'])
    language = source_entry.get('language') if isinstance(source_entry.get('language'), str) else None
    with closing(ontology.open_db(db_path, 'read')) as connection:
        prefixes = dict(connection.execute('SELECT prefix,iri FROM kb_namespace'))
    mappings = sssom.rdf_mappings(source_path, dict(ontology.NAMESPACES, **prefixes))

    def records(rules):
        for number, (mapping_set, values) in enumerate(mappings, 1):
            try:
                record = mapping_record(rules, mapping_set, values)
            except RowError as error:
                record = error
            yield rdf_locator(source_path, number), record, [
                (key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str))
                for key, value in values.items()]

    try:
        result = _import(db_path, out, entry, language, domain_id, records, extract.sha256_file(Path(__file__)))
    finally:
        mappings.close()
    result['skipped_triples'] = mappings.other_triples
    if mappings.other_triples:
        append_errors(out, 'import', entry['id'], [(
            Path(source_path).name, f'{mappings.other_triples} triples outside the SSSOM mapping set nodes, the '
            'mapping nodes and the extension definition nodes: step import reads only the mapping records of an '
            'SSSOM/RDF file, and kb/rdfimport.py write reads no such file')])
    return result


def _import(db_path, out, entry, language, domain_id, records, review_sha256, tables_without_kind=()):
    """The load of the records of one source (module text, Memory, New import and Missing information).
    records(rules): an iterator of (locator, record, columns), with record a record dict, None (no record) or a
    RowError, and columns the (column, value) pairs of the row. review_sha256: the SHA-256 of the rules of the import
    (the map file, else this module). tables_without_kind: the tables of the map without kb:kind. Result: as
    import_source."""
    source_id = entry['id']
    section_id = 'sec:' + source_id
    as_of = stated_as_of(db_path)
    totals, failed, failed_values = {}, 0, 0
    with closing(ontology.open_db(db_path, 'load')) as connection:
        prefixes = dict(connection.execute('SELECT prefix,iri FROM kb_namespace'))
        edition = connection.execute('SELECT edition_id FROM document_section WHERE section_id=?',
                                     (section_id,)).fetchone()
        if not edition:
            raise ValueError(f'no document_section {section_id}: write the section row before the import')
        edition = edition[0]
        ontology.add_support_table(connection)
        rules = Rules(source_id, language, prefixes)
        staging = Staging(connection, section_id, domain_id)
        failures, count = [], 0
        # The passages whose summary an earlier import wrote: the summary follows the present text of the row.
        texts = {locator for _, gap_id, locator, _ in _import_gaps(connection, edition) if gap_id == 'row_without_record'}

        def gap(gap_id, locator, reason):
            failures.append((locator, reason))
            connection.execute('INSERT OR IGNORE INTO import_gap(gap_key,gap_id,locator,reason) VALUES (?,?,?,?)', (
                identity('gap', source_id, entry['source_sha256'], review_sha256, gap_id, locator, reason), gap_id,
                locator, reason))

        for locator, record, columns in records(rules):
            count += 1
            if isinstance(record, RowError):
                failed += 1
                staging.passage(locator, row_text(columns))
                gap('row_without_record', locator, f'{record}. {ROW_EFFECT}')
            elif record is not None:
                staging.add(record, staging.passage(locator, row_text(columns) if locator in texts else None))
                for reason in record['errors']:
                    failed_values += 1
                    gap('value_without_record', locator, reason)
            if len(failures) >= BATCH_ROWS:
                append_errors(out, 'import', source_id, failures)
                failures.clear()
        for gap_id, locator, reason in rules.gaps():
            gap(gap_id, locator, reason)
        # A stored entity keeps its kind. The column of a new entity stays empty. An import of an earlier version stored
        # class for an entity without a kind.
        without = list(connection.execute(
            'SELECT i.entity_id,k.kind FROM import_entity i LEFT JOIN kb_entity k USING(entity_id) WHERE i.kind IS NULL '
            "AND (k.kind IS NULL OR k.kind='class') ORDER BY i.ord"))
        unknown = [entity for entity, _ in without]
        earlier = sum(kind is not None for _, kind in without)
        if unknown:
            cause = (f"the map states no kb:kind for {', '.join(tables_without_kind)}" if tables_without_kind else
                     'a .tabs source states no kind' if Path(entry['file']).suffix.lower() == '.tabs' else
                     'the source states no subject_type or object_type that gives a kind')
            gap('entity_without_kind', 'kb_entity.kind',
                f'this source gives no kind for {len(unknown)} entities, for example {unknown[0]}: {cause}. The '
                f'column kb_entity.kind is empty for {len(unknown) - earlier} of them'
                + (f'. It holds class for {earlier} of them from an earlier load, and the database does not show if a '
                   'source states class, so their kind is unknown' if earlier else ''))
        append_errors(out, 'import', source_id, failures)
        # The meaning IDs of the new import, then the records of an earlier import that the new import gives no more.
        ontology.use_as_of(connection, as_of)
        meanings_given = forms_given = 0
        for meanings, _ in staging.meaning_pages():
            connection.executemany('INSERT OR IGNORE INTO import_meaning VALUES (?)', [(m['meaning_id'],)
                                                                                       for m in meanings])
        left_facts, left_meanings = ([], []) if as_of else open_stale(connection, section_id)
        closed = close_stale(connection, section_id, as_of, totals) if as_of else (0, 0)
        for page in staging.pages('import_passage', 'passage_id,locator,summary'):
            _load(connection, dict(passages=[dict(passage_id=pid, section_id=section_id, ordinal=0, locator=locator,
                                                  summary=summary) for pid, locator, summary in page]), totals)
        if texts:
            changed = connection.execute(
                'SELECT i.summary,i.passage_id FROM import_passage i JOIN src_source_passage p USING(passage_id) '
                'WHERE i.summary IS NOT NULL AND p.summary<>i.summary').fetchall()
            connection.commit()
            with connection:
                connection.execute('BEGIN IMMEDIATE')
                for summary, pid in changed:
                    row_write.write(connection, 'src_source_passage', changes=dict(summary=summary),
                                    where='passage_id=?', params=(pid,))
        for page in staging.pages('import_entity', 'entity_id,iri,kind'):
            _load(connection, dict(entities=[dict(entity_id=e, iri=iri, kind=kind) for e, iri, kind in page]), totals)
        changed = []
        for page in staging.pages('import_fact', 'fact_id,record'):
            # A fact that only another section states loads too: the row of this source is a further support.
            stored = {f for f, in connection.execute(
                f"SELECT fact_id FROM {OPEN_SUPPORTS} WHERE fact_id IN ({','.join('?' * len(page))}) "
                f'AND passage_id IN ({SECTION_PASSAGES})', [f for f, _ in page] + [section_id])}
            _load(connection, dict(facts=[json.loads(record) for f, record in page if f not in stored]), totals)
            changed += update_annotations(connection, section_id, [(f, json.loads(record)) for f, record in page
                                                                   if f in stored])
        failed_changes = append_errors(out, 'import', source_id, changed)
        disagreements = []
        for meanings, forms in staging.meaning_pages(disagreements):
            meanings_given += len(meanings)
            forms_given += len(forms)
            ids = [m['meaning_id'] for m in meanings]
            stored = {m for m, in connection.execute(
                f"SELECT meaning_id FROM kb_meaning WHERE meaning_id IN ({','.join('?' * len(ids))})", ids)}
            held = [m for m in meanings if m['meaning_id'] in stored]
            data = dict(meanings=[m for m in meanings if m['meaning_id'] not in stored],
                        forms=_held_forms(connection, forms, stored))
            left_meanings += _merge_empty_definitions(connection, data, domain_id, as_of) or []
            connection.executemany('INSERT OR IGNORE INTO import_form VALUES (?,?)',
                                   [(f['meaning_id'], ontology.form_id(f['written_form'], f['language']))
                                    for f in forms + data['forms']])
            _load(connection, data, totals)
            with connection:
                connection.execute('BEGIN IMMEDIATE')
                for meaning in held:
                    ontology.merge_meaning_values(connection, meaning)
        withdrawn = withdraw_stale_forms(connection, section_id, as_of is not None)
        left_meanings = sorted(set(left_meanings))
        left_open = None
        if left_facts or left_meanings:
            left_open = dict(facts=left_facts, meanings=left_meanings, reason=(
                f'No date was given: checks.json holds no key as_of. The present text of the source gives {len(left_facts)} '
                f'facts and {len(left_meanings)} meanings of an earlier import no more. No end date was stored, and these '
                'records stay open'))
            append_errors(out, 'import', source_id, [(section_id, left_open['reason'] + ': ' + ', '.join(
                left_facts + left_meanings))])
        append_errors(out, 'import', source_id, disagreements)
        gaps = write_gaps(connection, edition, source_id, entry['source_sha256'], review_sha256, totals)
        entities = connection.execute('SELECT count(*) FROM import_entity').fetchone()[0]
        facts = connection.execute('SELECT count(*) FROM import_fact').fetchone()[0]
    return dict(rows=count, failed=failed, failed_values=failed_values, entities=entities, meanings=meanings_given, forms=forms_given, facts=facts,
                inserted=totals, closed=dict(facts=closed[0], meanings=closed[1], forms=withdrawn),
                changed_annotations=failed_changes, disagreements=len(disagreements), gaps=gaps,
                **({} if as_of else dict(as_of=None)), **({'left_open': left_open} if left_open else {}))


def update_annotations(db, section_id, facts):
    """Give the annotations of the new import to each current asserted fact of facts ((fact_id, fact record)) that
    cites a passage of section_id and that holds other annotations (module text, New import). Result: one
    (locator, reason) of the error document per changed fact, with the earlier annotations."""
    if not facts:
        return []
    records = dict(facts)
    rows = db.execute(
        f"SELECT f.fact_id,f.subject,f.predicate,f.object,f.annotations,p.locator,f.passage_id FROM {OPEN_SUPPORTS} f "
        f"JOIN src_source_passage p USING(passage_id) WHERE f.fact_id IN ({','.join('?' * len(records))}) "
        f"AND p.section_id=?",
        list(records) + [section_id]).fetchall()
    changes = []
    for fid, subject, predicate, obj, old, locator, passage in rows:
        new = ontology.fact_annotations(records[fid])
        if new is None or new == old:
            continue
        changes.append((fid, passage, new, locator, f'fact {subject} {predicate} {obj}: the new import gives other '
                                           f'annotations; the fact takes the new annotations. Earlier annotations: '
                                           f'{old}'))
    if changes:
        db.commit()
        with db:
            db.execute('BEGIN IMMEDIATE')
            for fid, passage, new, _, _ in changes:
                ontology.change_support(db, fid, passage, {'annotations': new})
    return [(locator, reason) for *_, locator, reason in changes]


def link_candidates(db_path, sections):
    """The link candidates of step link of kb/build.py: each pair of an entity of a meaning that cites a passage of
    one of the sections sections and another entity whose current meaning holds a lexical form with the same
    normalized text, without a current fact between the two entities. Result: a list of dict(entity_id, section_id,
    written_form, language, normalized, other_entity_id, other_written_form, other_language), sorted."""
    sections = sorted(set(sections))
    if not sections:
        return []
    with closing(ontology.open_db(db_path, 'read')) as connection:
        connection.execute('CREATE TEMP TABLE link_section(section_id TEXT PRIMARY KEY)')
        connection.executemany('INSERT INTO link_section VALUES (?)', [(s,) for s in sections])
        connection.execute(
            'CREATE TEMP TABLE link_form AS SELECT m.entity_id,p.section_id,f.written_form,f.language,f.normalized '
            'FROM kb_meaning m JOIN kb_meaning_form mf ON mf.meaning_id=m.meaning_id '
            'JOIN kb_lexical_form f ON f.form_id=mf.form_id '
            'LEFT JOIN src_source_passage p ON p.passage_id=m.passage_id WHERE m.valid_until IS NULL')
        connection.execute('CREATE INDEX temp.link_form_normalized ON link_form(normalized)')
        rows = connection.execute(
            'SELECT DISTINCT a.entity_id,a.section_id,a.written_form,a.language,a.normalized,b.entity_id,'
            'b.written_form,b.language FROM link_form a JOIN link_section s ON s.section_id=a.section_id '
            'JOIN link_form b ON b.normalized=a.normalized AND b.entity_id<>a.entity_id '
            "WHERE a.normalized<>'' AND NOT EXISTS(SELECT 1 FROM kb_fact f WHERE f.valid_until IS NULL AND "
            "f.object_kind='entity' AND ((f.subject=a.entity_id AND f.object=b.entity_id) OR "
            '(f.subject=b.entity_id AND f.object=a.entity_id))) ORDER BY 1,6,3,4,7,8').fetchall()
    names = ('entity_id', 'section_id', 'written_form', 'language', 'normalized', 'other_entity_id',
             'other_written_form', 'other_language')
    return [dict(zip(names, row)) for row in rows]

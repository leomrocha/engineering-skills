"""Serve only the named SQLite files in the operator's MCP catalog."""
from contextlib import ExitStack, closing
import os
from pathlib import Path
import re
import sqlite3

from fact_attestations import OCCURRENCE_PREFIX, add_attestations
import settings
from resource_mcp import SCHEMAS, serve
from resource_store import BASE_TABLES, dbopen, parse_json, public_only, verify_common

STATEMENTS = """
SELECT t.statement_id, t.statement_text, t.statement_kind, t.status, t.scope, t.limits,
       s.section_id, s.locator, e.edition_id, e.revision, e.url, d.document_id, d.issuer, d.title
FROM source_statement t LEFT JOIN document_section s USING(section_id)
LEFT JOIN document_edition e USING(edition_id) LEFT JOIN source_document d USING(document_id)"""

PASSAGES = """
SELECT p.passage_id, p.statement_id, p.locator, p.summary, p.span_sha256, s.section_id,
       s.locator AS section_locator, e.edition_id, e.revision, e.url, d.document_id, d.issuer, d.title
FROM src_source_passage p LEFT JOIN document_section s USING(section_id)
LEFT JOIN document_edition e USING(edition_id) LEFT JOIN source_document d USING(document_id)"""

FACTS = """
SELECT fact_id, subject, predicate, object, object_kind, datatype, language, origin,
       passage_id, run_id, valid_from, valid_until FROM kb_fact"""

FACT_SUBJECT_FORM = """
subject IN (
    SELECT m.entity_id FROM kb_meaning m
    JOIN kb_meaning_form mf USING(meaning_id)
    JOIN kb_lexical_form lf USING(form_id)
    WHERE instr(lower(lf.written_form),lower(?))>0
)"""

SUBJECT_FORM_COLUMNS = {
    'kb_meaning': {'meaning_id', 'entity_id'},
    'kb_meaning_form': {'meaning_id', 'form_id'},
    'kb_lexical_form': {'form_id', 'written_form'},
}

# Only these fixed projections and filters can reach SQLite.
SEARCH = {
    'statements': (STATEMENTS, 't.statement_id', ('t.statement_id', 't.statement_text')),
    'passages': (PASSAGES, 'p.passage_id', ('p.passage_id', 'p.summary', 'p.locator')),
    'facts': (FACTS, 'fact_id', ('fact_id', 'subject', 'predicate', 'object')),
}
SOURCES = {'statement_source': 'statements', 'passage_source': 'passages'}
CATALOG_TOOLS = {
    'list_kbs': ('List configured KB aliases, availability and supported tools.', '', ''),
    **{name: (description, 'kb '+keys, 'kb '+required)
       for name, (description, keys, required) in SCHEMAS.items()},
    **{name: ('Search '+name+' by literal substring in the selected KB.', 'kb term limit offset', 'kb') for name in SEARCH},
    'facts': ('Search stored fact terms and subject forms by literal substring.', 'kb term limit offset', 'kb'),
    **{name: ('Read the source record and citation by exact ID in the selected KB.', 'kb id', 'kb id') for name in SOURCES},
}


def table_names(db):
    return {row['name'] for row in db.execute('PRAGMA main.table_list') if row['type'] == 'table'}


def has_subject_forms(db):
    tables = table_names(db)
    return all(table in tables and required <= {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
               for table, required in SUBJECT_FORM_COLUMNS.items())


def capabilities(db):
    tables = table_names(db)
    if not set(BASE_TABLES) <= tables:
        raise ValueError('unsupported schema: missing common statement tables')
    public_only(db)
    ops = ['statements', 'statement_source']
    layers = ['statements']
    if {'src_source_passage', 'kb_fact', 'kb_entity'} & tables:
        if not {'src_source_passage', 'kb_fact', 'kb_entity'} <= tables:
            raise ValueError('incomplete ontology schema')
        layers.append('ontology')
        ops.extend(('facts', 'passages', 'passage_source'))
    if {'resource_revision', 'snapshot_member', 'resource_snapshot'} & tables:
        if 'resource_revision' not in tables:
            raise ValueError('incomplete resource schema')
        verify_common(db)
        db.execute('SELECT resource_id, revision FROM resource_fts LIMIT 0')
        db.execute('SELECT statement_id, locator FROM citation_path LIMIT 0')
        ops.extend(SCHEMAS)
        layers.append('resources')
    for name in ops:
        if name in SEARCH:
            db.execute(SEARCH[name][0] + ' LIMIT 0')
    if 'resources' not in layers and db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('broken source or KB reference')
    if db.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok':
        raise ValueError('SQLite integrity check failed')
    return layers, ops


def passage_with_evidence(db, row):
    from ingestion import passage_evidence

    evidence = passage_evidence(db, row['passage_id'])
    if evidence:
        row['ingestion_outputs'] = evidence
    return row


def statements_with_meanings(db, rows):
    if not {'kb_meaning', 'kb_entity', 'src_source_passage'} <= table_names(db):
        return rows
    for row in rows:
        if row['statement_kind'] != 'definition':
            continue
        linked = db.execute("""
            SELECT m.meaning_id,e.entity_id,e.iri,e.kind,m.domain_id,m.authority,
                   m.passage_id,m.valid_from,m.valid_until
            FROM kb_meaning m JOIN kb_entity e USING(entity_id)
            JOIN src_source_passage p USING(passage_id)
            WHERE m.meaning_id=? AND p.statement_id=? AND m.definition=?
        """, (row['statement_id'], row['statement_id'], row['statement_text'])).fetchone()
        if linked is not None:
            row['ontology_meaning'] = dict(linked)
    return rows


def records(db, name, args, *, alias=None):
    search = SOURCES.get(name, name)
    sql, key, fields = SEARCH[search]
    if name in SOURCES:
        row = db.execute(sql + ' WHERE ' + key + '=?', (args['id'],)).fetchone()
        if row is None:
            raise ValueError('unknown source ID')
        result = dict(row)
        if search == 'passages':
            return passage_with_evidence(db, result)
        return statements_with_meanings(db, [result])[0]
    limit = args.get('limit', 20)
    offset = args.get('offset', 0)
    if not 1 <= limit <= 100 or offset < 0 or offset > 2**63-1:
        raise ValueError('expected limit 1..100 and nonnegative SQLite offset')
    term = args.get('term', '')
    params, filters = [], []
    if search == 'facts':
        filters.extend(('subject NOT GLOB ?', 'predicate NOT GLOB ?',
                        "(object_kind='literal' OR object NOT GLOB ?)"))
        params.extend([OCCURRENCE_PREFIX + '*'] * 3)
    if term:
        matches = [f'instr(lower({field}),lower(?))>0' for field in fields]
        if search == 'facts' and has_subject_forms(db):
            matches.append(FACT_SUBJECT_FORM)
        if search == 'statements' and 'term_alias' in table_names(db):
            matches.append('EXISTS (SELECT 1 FROM term_alias a WHERE a.statement_id=t.statement_id '
                           'AND a.label=? COLLATE NOCASE)')
        filters.append('(' + ' OR '.join(matches) + ')')
        params.extend([term] * len(matches))
    if filters:
        sql += ' WHERE ' + ' AND '.join(filters)
    rows = db.execute(sql + ' ORDER BY ' + key + ' LIMIT ? OFFSET ?', (*params, limit, offset))
    result = [dict(row) for row in rows]
    if search == 'passages':
        return [passage_with_evidence(db, row) for row in result]
    if search == 'statements':
        return statements_with_meanings(db, result)
    if name == 'facts':
        from scoped_union import add_scoped_union_evidence

        return add_scoped_union_evidence(db, add_attestations(db, result, alias), alias)
    return result


def read_config(config):
    entries = parse_json(config.read_text(encoding='utf-8'))
    if not isinstance(entries, dict) or not entries:
        raise ValueError('MCP config requires an object of KB aliases and files')
    if len({name.casefold() for name in entries}) != len(entries):
        raise ValueError('duplicate KB aliases differ only in case')
    for alias, filename in entries.items():
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias):
            raise ValueError('invalid KB alias: '+alias)
        if not isinstance(filename, str) or not filename or '\x00' in filename:
            raise ValueError('invalid file for '+alias)
    return entries


CANONICAL_FILE = Path(__file__).with_name('mcp-catalog.json')


def open_catalog(config, stack, data_root=None):
    canonical = read_config(CANONICAL_FILE)
    extra = read_config(config) if config else {}
    if (set(canonical) | {'engineering-resources'}) & {alias.casefold() for alias in extra}:
        raise ValueError('project catalog cannot redefine a canonical or retired KB alias')
    paths = {name: data_root / rel if data_root else None for name, rel in canonical.items()}
    paths.update({name: config.parent / rel for name, rel in extra.items()})
    catalog = {}
    connections = {}
    identities = set()
    for alias, path in paths.items():
        info = catalog[alias] = {'kb': alias}
        try:
            if path is None:
                raise ValueError('project has no designated canonical data root')
            if alias in canonical and not (data_root / '.git').exists():
                raise ValueError('designated data root lacks a Git checkout marker')
            if not path.is_file():
                raise ValueError('missing file or not a regular file')
            if path.absolute() != path.resolve():
                raise ValueError('use a direct file path without symbolic links or ..')
            file_stat = path.stat()
            identity = (file_stat.st_dev, file_stat.st_ino)
            if identity in identities:
                raise ValueError('file is already designated by another alias')
            identities.add(identity)
            with ExitStack() as opening:
                db = opening.enter_context(closing(dbopen(path)))
                db.execute('PRAGMA query_only=ON')
                db.execute('PRAGMA trusted_schema=OFF')
                db.execute('BEGIN')
                layers, ops = capabilities(db)
                if alias in canonical:
                    expected = {'resources'} if alias == 'engineering-resources' else {'ontology'}
                    if alias == 'engineering' and 'engineering-resources' not in canonical:
                        expected.add('resources')
                    if not expected.issubset(layers):
                        raise ValueError('expected ' + ' and '.join(sorted(expected)) + ' schema, found ' + ', '.join(layers))
                stack.enter_context(opening.pop_all())
            connections[alias] = db
            info.update(layers=layers, tools=ops)
        except OSError:
            info.update(error='cannot access designated KB file', tools=[])
        except (ValueError, sqlite3.Error) as exc:
            info.update(error=str(exc), tools=[])
    return catalog, connections


def launch_paths(config, data_root):
    binding = os.environ.get('ENGINEERING_SKILLS_BINDING')
    if binding:
        if config is not None or data_root is not None:
            raise ValueError('bound launcher uses project data.json for catalog configuration')
        owner_file = Path(binding).parent / 'data.json'
        if not owner_file.exists() and not owner_file.is_symlink():
            return None, None
        if owner_file.is_symlink() or not owner_file.is_file():
            raise ValueError('project data.json must be a regular file')
        spec = parse_json(owner_file.read_text(encoding='utf-8'))
        if not isinstance(spec, dict) or spec.keys() - {'data_root', 'catalog'}:
            raise ValueError('invalid project data.json fields')
        if any(not isinstance(v, str) or not v.strip() for v in spec.values()):
            raise ValueError('project data.json requires nonempty paths')
        project = owner_file.parent.parent
        return (project / spec['catalog'] if 'catalog' in spec else None,
                project / spec['data_root'] if 'data_root' in spec else None)
    setting = settings.value('MCP_CATALOG', '')
    return config or (settings.path('MCP_CATALOG', setting) if setting else None), data_root or settings.ROOT


def catalog_dispatch(catalog, resource_query):
    def dispatch(databases, name, args):
        if name == 'list_kbs':
            return list(catalog.values())
        alias = args['kb']
        if alias not in catalog:
            raise ValueError('unknown KB alias')
        info = catalog[alias]
        if 'error' in info:
            raise ValueError(alias + ': ' + info['error'])
        if name not in info['tools']:
            raise ValueError(alias + ' does not support ' + name)
        params = {key: value for key, value in args.items() if key != 'kb'}
        db = databases[alias]
        result = resource_query(db, name, params) if name in SCHEMAS else records(db, name, params, alias=alias)
        return {'kb': alias, 'result': result}
    return dispatch


def serve_catalog(config, resource_query, data_root=None):
    config, data_root = launch_paths(config, data_root)
    with ExitStack() as stack:
        catalog, connections = open_catalog(config, stack, data_root)
        serve(connections, catalog_dispatch(catalog, resource_query), schemas=CATALOG_TOOLS)

"""Serve only the named SQLite files in the operator's MCP catalog."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

from external_sources import registered_sources
from fact_attestations import OCCURRENCE_PREFIX, add_attestations
from annotation_schema import (PUBLIC_COMMON_ANNOTATION_KEYS, PUBLIC_LEGACY_ANNOTATION_KEYS,
                                public_annotations, validate_annotation_fields)
from provider_live import ENDPOINT, SharedQuota, authorize, dbpedia_resource, query as query_live, read_policy
import settings
from resource_mcp import SCHEMAS, serve
from resource_store import BASE_TABLES, dbopen, parse_json, public_only, verify_common
from project_catalog import authorized_private, discovery, locator, project_binding, read_project_data, source_name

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

FACTS_WITH_ANNOTATIONS = """
SELECT fact_id, subject, predicate, object, object_kind, datatype, language, origin,
       passage_id, run_id, valid_from, valid_until, annotations FROM kb_fact"""

FACT_SUBJECT_FORM = """
subject IN (
    SELECT m.entity_id FROM kb_meaning m
    JOIN kb_meaning_form mf USING(meaning_id)
    JOIN kb_lexical_form lf USING(form_id)
    WHERE instr(lower(lf.written_form),lower(?))>0
)"""

FACT_OBJECT_FORM = """
object_kind='entity' AND object IN (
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
    'search_kbs': ('Search local sources. Add page_size for indexed bounded search; omit it for exhaustive compatibility search. Continue bounded searches with page.next_offset and page.snapshot.',
                   'sources term access public_query dbpedia_resource page_size offset snapshot mode kind kinds language subject media_types annotation_filters source_id edition_id source_kind discovery_status text_status', ''),
    'search_autocomplete': ('Return indexed token-prefix suggestions from selected local sources.', 'sources term limit', 'term'),
    **{name: (description, 'kb '+keys, 'kb '+required)
       for name, (description, keys, required) in SCHEMAS.items()},
    **{name: ('Search '+name+' by literal substring in the selected KB.', 'kb term limit offset', 'kb') for name in SEARCH},
    'facts': ('Search stored fact terms and subject forms by literal substring.', 'kb term limit offset', 'kb'),
    'meanings': ('Read ontology definitions, domains and citations by exact written form. '
                 'Supply as_of (YYYY-MM-DD) to filter by validity.', 'kb term language as_of limit offset', 'kb term'),
    'private_records': ('Find project-authorized private records and their stored resource links.', 'kb term', 'kb'),
    'media_record': ('Read one reference-only media record, provenance and text segments.', 'kb id', 'kb id'),
    'discovery_record': ('Read source discovery metadata and bounded page or row evidence by source ID.',
                         'kb source_id edition_id page limit', 'kb source_id'),
    **{name: ('Read the source record and citation by exact ID in the selected KB.', 'kb id', 'kb id') for name in SOURCES},
}


def table_names(db):
    return {row['name'] for row in db.execute('PRAGMA main.table_list') if row['type'] == 'table'}


def has_subject_forms(db):
    tables = table_names(db)
    return all(table in tables and required <= {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
               for table, required in SUBJECT_FORM_COLUMNS.items())


def public_fact_annotations(value):
    """Return the fixed common annotation projection; unknown keys stay private."""
    return public_annotations(value)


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
        if has_subject_forms(db) and 'kb_domain' in tables:
            try:
                # Earlier schemas can support facts while lacking definition or citation fields.
                meanings(db, {'term': 'probe'}, probe=True)
            except sqlite3.OperationalError:
                pass
            else:
                ops.append('meanings')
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
    if 'media_reference' in tables or 'media_segment' in tables:
        if not {'media_reference','media_segment'} <= tables:
            raise ValueError('incomplete media reference schema')
        db.execute('SELECT media_reference_id FROM media_reference LIMIT 0')
        db.execute('SELECT segment_id FROM media_segment LIMIT 0')
        ops.append('media_record')
        layers.append('media')
    if {'discovery_source', 'discovery_record'} <= tables:
        db.execute('SELECT source_id,edition_id,source_sha256 FROM discovery_source LIMIT 0')
        db.execute('SELECT discovery_id,source_id,edition_id,locator,page_number FROM discovery_record LIMIT 0')
        ops.append('discovery_record')
        layers.append('discovery')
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
    digests = {item['raw_sha256'] for item in evidence if item.get('raw_sha256')}
    if not digests and row.get('edition_id') and db.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='acquisition_receipt'").fetchone():
        digests.update(item[0] for item in db.execute(
            'SELECT sha256 FROM acquisition_receipt WHERE edition_id=?', (row['edition_id'],)))
    row['source_digest'] = next(iter(digests)) if len(digests) == 1 else None
    return row


def fact_object_forms(db, entity_ids):
    """Return source-linked forms for entity objects on fact records."""
    if not {'kb_meaning','kb_meaning_form','kb_lexical_form'} <= table_names(db):
        return {}
    evidence_tables={'src_source_passage','document_section','document_edition','source_document'}
    evidence_available=evidence_tables <= table_names(db)
    result={}
    ids=sorted(set(entity_ids))
    for offset in range(0,len(ids),500):
        chunk=ids[offset:offset+500]
        placeholders=','.join('?' for _ in chunk)
        citation=("LEFT JOIN src_source_passage p ON p.passage_id=COALESCE(mf.passage_id,m.passage_id) "
                  "LEFT JOIN document_section s USING(section_id) LEFT JOIN document_edition e USING(edition_id) "
                  "LEFT JOIN source_document d USING(document_id)" if evidence_available else "")
        evidence=("p.passage_id,p.locator,s.locator AS section_locator,e.edition_id,e.revision,e.url,"
                  "d.document_id,d.issuer,d.title" if evidence_available else
                  "NULL AS passage_id,NULL AS locator,NULL AS section_locator,NULL AS edition_id,NULL AS revision,"
                  "NULL AS url,NULL AS document_id,NULL AS issuer,NULL AS title")
        query=f"""SELECT m.entity_id,m.meaning_id,m.authority,m.reference_title,m.reference_uri,
                         m.reference_edition,m.reference_locator,mf.form_type,lf.written_form,lf.language,
                         {evidence}
                  FROM kb_meaning m JOIN kb_meaning_form mf USING(meaning_id)
                  JOIN kb_lexical_form lf USING(form_id) {citation}
                  WHERE m.entity_id IN ({placeholders})
                  ORDER BY m.entity_id,m.meaning_id,lf.language,lf.written_form,mf.form_type"""
        for row in db.execute(query,chunk):
            entity_id=row['entity_id']
            forms=result.setdefault(entity_id,[])
            form=dict(meaning_id=row['meaning_id'],written_form=row['written_form'],
                      language=row['language'],form_type=row['form_type'],evidence=None)
            passage_id=row['passage_id']
            if passage_id:
                evidence={'source_type':'passage','passage_id':passage_id}
                evidence.update({key:row[key] for key in ('locator','section_locator','edition_id','revision','url',
                                                          'document_id','issuer','title') if row[key] is not None})
                form['evidence']=evidence
            elif row['reference_uri']:
                form['evidence']={'source_type':'reference','authority':row['authority'],
                    'title':row['reference_title'],'url':row['reference_uri'],
                    'edition':row['reference_edition'],'locator':row['reference_locator']}
            forms.append(form)
    return {entity_id:{'entity_id':entity_id,
            'canonical_forms':[form for form in forms if form['form_type']=='canonical'],
            'aliases':[form for form in forms if form['form_type']!='canonical']}
            for entity_id,forms in result.items() if forms}


def statements_with_meanings(db, rows):
    if not {'kb_meaning', 'kb_entity', 'src_source_passage'} <= table_names(db):
        return rows
    for row in rows:
        if row['statement_kind'] != 'definition':
            continue
        meanings=db.execute("""
            SELECT m.meaning_id,e.entity_id,e.iri,e.kind,m.domain_id,m.authority,
                   m.passage_id,m.definition,m.definitions,m.examples,m.valid_from,m.valid_until
            FROM kb_meaning m JOIN kb_entity e USING(entity_id)
            JOIN src_source_passage p ON p.passage_id=m.passage_id
            WHERE p.statement_id=? AND m.definition=? ORDER BY m.meaning_id
        """,(row['statement_id'],row['statement_text'])).fetchall()
        if meanings:
            row['ontology_meanings']=[]
            for meaning in meanings:
                item=dict(meaning)
                item['forms']=[dict(form) for form in db.execute("""
                  SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf
                  JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=? ORDER BY f.language,f.written_form,mf.form_type
                """,(item['meaning_id'],))]
                row['ontology_meanings'].append(item)
    return rows


def meanings(db, args, *, probe=False):
    """One result per meaning, including historical records unless the caller supplies a date."""
    term = args['term'].strip()
    if not term:
        raise ValueError('meanings requires a nonempty written form')
    limit, offset = args.get('limit', 20), args.get('offset', 0)
    if not 1 <= limit <= 100 or not 0 <= offset < 2**63:
        raise ValueError('expected limit from 1 to 100 and a nonnegative offset')
    filters = ['f.written_form = ? COLLATE NOCASE']
    params = [term]
    if 'language' in args:
        filters.append('f.language = ? COLLATE NOCASE')
        params.append(args['language'])
    if 'as_of' in args:
        from passages import current_filter
        condition, dates = current_filter(db, args['as_of'])
        if condition:
            filters.append(condition)
            params.extend(dates)
    query = """
        SELECT DISTINCT m.meaning_id, m.entity_id, m.domain_id, d.label AS domain,
               COALESCE(json_extract(m.definitions,'$[0]."@value"'), m.definition) AS definition,
               m.definitions, m.definition_kind, m.authority, m.valid_from, m.valid_until,
               m.passage_id, c.edition_id, COALESCE(c.title,m.reference_title) AS source_title,
               COALESCE(c.url,m.reference_uri) AS source_uri,
               COALESCE(c.revision,m.reference_edition) AS source_edition,
               COALESCE(c.passage_locator,m.reference_locator) AS source_locator
        FROM kb_lexical_form f JOIN kb_meaning_form mf USING(form_id)
        JOIN kb_meaning m USING(meaning_id) JOIN kb_domain d USING(domain_id)
        LEFT JOIN passage_citation c ON c.passage_id=m.passage_id
        WHERE """ + ' AND '.join(filters) + ' ORDER BY m.meaning_id LIMIT ? OFFSET ?'
    forms = """SELECT f.written_form,f.language,mf.form_type FROM kb_meaning_form mf
               JOIN kb_lexical_form f USING(form_id) WHERE mf.meaning_id=?
               ORDER BY f.language,f.written_form,mf.form_type"""
    if probe:
        db.execute(query, (*params, 0, 0))
        db.execute(forms + ' LIMIT 0', ('',))
        return
    results = []
    for row in db.execute(query, (*params, limit, offset)):
        item = dict(row)
        item['definitions'] = json.loads(item['definitions'])
        item['forms'] = [dict(form) for form in db.execute(forms, (item['meaning_id'],))]
        results.append(item)
    return results


def records(db, name, args, *, alias=None, exact_id=None, annotation_extensions=None):
    search = SOURCES.get(name, name)
    sql, key, fields = SEARCH[search]
    fact_annotations_available = False
    if search == 'facts':
        fact_columns = {row['name'] for row in db.execute('PRAGMA table_info(kb_fact)')}
        fact_annotations_available = 'annotations' in fact_columns
        if fact_annotations_available:
            sql = FACTS_WITH_ANNOTATIONS
    if name in SOURCES:
        row = db.execute(sql + ' WHERE ' + key + '=?', (args['id'],)).fetchone()
        if row is None:
            raise ValueError('unknown source ID')
        result = dict(row)
        if search == 'passages':
            return passage_with_evidence(db, result)
        return statements_with_meanings(db, [result])[0]
    limit = args.get('limit')
    offset = args.get('offset', 0)
    if ((limit is not None and not 1 <= limit <= 2**63-1) or not 0 <= offset <= 2**63-1):
        raise ValueError('expected a positive SQLite limit and a nonnegative offset')
    term = args.get('term', '')
    params, filters = [], []
    if exact_id is not None:
        filters.append(key + '=?')
        params.append(exact_id)
    if term:
        matches = [f'instr(lower({field}),lower(?))>0' for field in fields]
        if search == 'facts' and has_subject_forms(db):
            matches.append(FACT_SUBJECT_FORM)
            matches.append(FACT_OBJECT_FORM)
        if search == 'statements' and 'term_alias' in table_names(db):
            matches.append('EXISTS (SELECT 1 FROM term_alias a WHERE a.statement_id=t.statement_id '
                           'AND a.label=? COLLATE NOCASE)')
        filters.append('(' + ' OR '.join(matches) + ')')
        params.extend([term] * len(matches))
    if filters:
        sql += ' WHERE ' + ' AND '.join(filters)
    tail = ''
    if limit is not None or offset:
        tail = ' LIMIT ? OFFSET ?'
        params.extend([limit if limit is not None else -1, offset])
    rows = db.execute(sql + ' ORDER BY ' + key + tail, params)
    result = [dict(row) for row in rows]
    if search == 'passages':
        return [passage_with_evidence(db, row) for row in result]
    if search == 'statements':
        return statements_with_meanings(db, result)
    if name == 'facts':
        from scoped_union import add_scoped_union_evidence

        object_entities={}
        for fact in result:
            if fact_annotations_available:
                annotations = public_annotations(fact.pop('annotations', None), annotation_extensions)
                if annotations is not None:
                    fact['annotations'] = annotations
            if fact.get('object_kind')=='entity':
                object_entities.setdefault(fact['object'],None)
            if (fact['subject'].startswith(OCCURRENCE_PREFIX) or fact['predicate'].startswith(OCCURRENCE_PREFIX)
                    or fact['object_kind']=='entity' and fact['object'].startswith(OCCURRENCE_PREFIX)):
                fact['record_role'] = 'source-evidence-occurrence'
        object_forms=fact_object_forms(db,object_entities)
        for fact in result:
            forms=object_forms.get(fact.get('object'))
            if forms:
                fact['object_entity']=forms
        return add_scoped_union_evidence(db, add_attestations(db, result, alias), alias)
    return result


def read_config(config):
    entries = parse_json(config.read_text(encoding='utf-8'))
    if not isinstance(entries, dict) or not entries:
        raise ValueError('MCP config requires an object of KB aliases and files')
    if len({name.casefold() for name in entries}) != len(entries):
        raise ValueError('duplicate KB aliases differ only in case')
    paths = {}
    for alias, value in entries.items():
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias):
            raise ValueError('invalid KB alias: '+alias)
        filename = value.get('path') if isinstance(value, dict) else value
        if isinstance(value, dict):
            if value.keys() - {'path', 'annotation_extensions'}:
                raise ValueError('invalid catalog entry fields for '+alias)
            _validate_annotation_extensions(value.get('annotation_extensions', {}), alias)
        if not isinstance(filename, str) or not filename or '\x00' in filename:
            raise ValueError('invalid file for '+alias)
        paths[alias] = filename
    return paths


def _validate_annotation_extensions(extensions, alias):
    if not isinstance(extensions, dict):
        raise ValueError('annotation_extensions for '+alias+' must be an object')
    for key, spec in extensions.items():
        if (not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{0,79}', key)
                or key in PUBLIC_COMMON_ANNOTATION_KEYS or key in PUBLIC_LEGACY_ANNOTATION_KEYS
                or key.startswith('mapping_')):
            raise ValueError('invalid alias extension key for '+alias)
        if (not isinstance(spec, dict) or spec.keys() != {'type', 'visible'}
                or not isinstance(spec['type'], str)
                or spec['type'] not in {'string', 'number', 'boolean', 'string_list'}
                or type(spec['visible']) is not bool):
            raise ValueError('alias annotation extension requires type and explicit visibility: '+key)


def read_annotation_extensions(config):
    if not config:
        return {}
    entries = parse_json(config.read_text(encoding='utf-8'))
    return {alias: value.get('annotation_extensions', {}) for alias, value in entries.items()
            if isinstance(value, dict)}


CANONICAL_FILE = Path(__file__).with_name('mcp-catalog.json')


def open_catalog(config, stack, data_root=None, *, project=None, access=None):
    canonical = read_config(CANONICAL_FILE)
    extra = read_config(config) if config else {}
    extensions = read_annotation_extensions(config)
    if (set(canonical) | {'engineering-resources'}) & {alias.casefold() for alias in extra}:
        raise ValueError('project catalog cannot redefine a canonical or retired KB alias')
    paths = {name: data_root / rel if data_root else None for name, rel in canonical.items()}
    paths.update({name: config.parent / rel for name, rel in extra.items()})
    discoveries = {}
    if project is not None:
        settings_record = read_project_data(project_binding(project))
        for path,group,error in discovery(project,settings_record):
            alias = source_name(project,path)
            prior = discoveries.get(alias)
            if prior and prior[0] != path:
                raise ValueError('ambiguous discovered source identity')
            discoveries[alias] = path,group,error
        paths.update({alias: row[0] for alias,row in discoveries.items()})
    catalog = {}
    connections = {}
    identities = {}
    for alias, path in paths.items():
        info = catalog[alias] = {'kb': alias}
        if alias in extensions:
            info['_annotation_extensions'] = extensions[alias]
        try:
            if alias in discoveries:
                _,group,error = discoveries[alias]
                info.update(group=group,locations=[locator(project,path)])
                if error:
                    raise ValueError(error)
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
            existing = identities.get(identity)
            if existing is not None:
                if alias in discoveries:
                    catalog[existing].setdefault('locations',[])
                    ref = locator(project,path)
                    if ref not in catalog[existing]['locations']:
                        catalog[existing]['locations'].append(ref)
                    del catalog[alias]
                    continue
                raise ValueError('file is already designated by another alias')
            with ExitStack() as opening:
                db = opening.enter_context(closing(dbopen(path)))
                db.execute('PRAGMA query_only=ON')
                db.execute('PRAGMA trusted_schema=OFF')
                if {'private_record','private_reference'} == {n for n in table_names(db) if not n.startswith('sqlite_')}:
                    if access is None or not authorized_private(project,path):
                        raise ValueError('private database requires current project authorization')
                    layers,ops = ['private'],['private_records']
                    access[alias] = (project,path,identity)
                else:
                    layers, ops = capabilities(db)
                if alias in canonical:
                    expected = {'resources'} if alias == 'engineering-resources' else {'ontology'}
                    if alias == 'engineering' and 'engineering-resources' not in canonical:
                        expected.add('resources')
                    if not expected.issubset(layers):
                        raise ValueError('expected ' + ' and '.join(sorted(expected)) + ' schema, found ' + ', '.join(layers))
                db.commit()
                stack.enter_context(opening.pop_all())
            connections[alias] = db
            identities[identity] = alias
            info.update(layers=layers, tools=ops, _identity=identity)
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
        spec = read_project_data(owner_file)
        project = owner_file.parent.parent
        return (project / spec['catalog'] if 'catalog' in spec else None,
                project / spec['data_root'] if 'data_root' in spec else None)
    setting = settings.value('MCP_CATALOG', '')
    return config or (settings.path('MCP_CATALOG', setting) if setting else None), data_root or settings.ROOT


def private_records(db, term):
    rows = db.execute(
        'SELECT record_id,revision,access_scope,kind,content FROM private_record '
        'WHERE instr(lower(record_id),lower(?))>0 OR instr(lower(content),lower(?))>0 '
        'ORDER BY record_id,revision',(term,term))
    results = []
    for row in rows:
        result = dict(row)
        result['references'] = [dict(ref) for ref in db.execute(
            'SELECT resource_id,resource_revision,snapshot FROM private_reference '
            'WHERE record_id=? AND revision=? ORDER BY resource_id,resource_revision',
            (row['record_id'],row['revision']))]
        results.append(result)
    return results


def private_candidates(db, term, limit):
    """Return bounded private-record identities without hydrating stored references."""
    rows = db.execute(
        'SELECT record_id,revision,kind FROM private_record '
        'WHERE instr(lower(record_id),lower(?))>0 OR instr(lower(content),lower(?))>0 '
        'ORDER BY record_id,revision LIMIT ?', (term, term, limit))
    return [dict(row) for row in rows]


def catalog_dispatch(catalog, resource_query, access=None, providers=None, observe=None):
    def read_records(db, name, args, *, alias=None, **kwargs):
        allowed = catalog.get(alias, {}).get('_annotation_extensions', {})
        return records(db, name, args, alias=alias, annotation_extensions=allowed, **kwargs)

    def dispatch(databases, name, args):
        if name == 'list_kbs':
            return [{key:value for key,value in info.items() if not key.startswith('_')} for info in catalog.values()] + [dict(kb=name, access='local', edition=item['edition'], tools=['search_kbs'])
                                             for name, item in (providers or {}).items()]
        if name == 'search_kbs':
            from catalog_search import search_kbs
            authorize(args)
            return search_kbs(databases, catalog, args, dispatch, read_records, providers, observe)
        if name == 'search_autocomplete':
            from search_index import autocomplete
            names=args.get('sources') or [a for a in catalog if a in databases]
            result=[];states=[]
            deadline=time.monotonic()+2
            for kb in names:
                if kb not in databases:
                    states.append(dict(kb=kb,outcome='unavailable',reason=catalog.get(kb,{}).get('error','unknown KB')))
                    continue
                try:
                    response=autocomplete(databases[kb],kb,args['term'],args.get('limit',10),deadline)
                    result.extend(response['suggestions'])
                    states.append(dict(kb=kb,outcome='complete' if response['index']=='ready' else 'incomplete',
                                       index=response['index']))
                except (OSError,ValueError,sqlite3.Error) as exc:
                    states.append(dict(kb=kb,outcome='incomplete',reason=str(exc)))
            unique={r['term']:r for r in sorted(result,key=lambda r:(-r['documents'],r['term']))}
            return dict(suggestions=list(unique.values())[:args.get('limit',10)],sources=states)
        alias = args['kb']
        if alias not in catalog:
            raise ValueError('unknown KB alias')
        info = catalog[alias]
        if 'error' in info:
            raise ValueError(alias + ': ' + info['error'])
        if name not in info['tools'] and not (name in {'private_candidates','private_record_exact'} and 'private_records' in info['tools']):
            raise ValueError(alias + ' does not support ' + name)
        params = {key: value for key, value in args.items() if key != 'kb'}
        db = databases[alias]
        if name == 'meanings':
            return {'kb': alias, 'result': meanings(db, params)}
        if name == 'media_record':
            from catalog_search import media_record
            return {'kb':alias,'result':media_record(db,params['id'])}
        if name == 'discovery_record':
            from discovery import get_discovery
            return {'kb':alias,'result':get_discovery(
                db, params['source_id'], params.get('edition_id'), params.get('page'), params.get('limit', 100))}
        if name == 'private_records':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            result = private_records(db, params.get('term',''))
            return {'kb':alias,'result':result}
        if name == 'private_candidates':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            return {'kb':alias,'result':private_candidates(db,params.get('term',''),params['limit'])}
        if name == 'private_record_exact':
            project,path,identity = access[alias]
            try:
                current = path.stat()
                permitted = identity == (current.st_dev,current.st_ino) and authorized_private(project,path)
            except (OSError,ValueError):
                permitted = False
            if not permitted:
                raise ValueError('private source access has changed')
            rows = db.execute('SELECT record_id,revision,access_scope,kind,content FROM private_record '
                              'WHERE record_id=? AND revision=?', (params['id'],params['revision'])).fetchall()
            if len(rows) != 1:
                raise ValueError('exact private record identity unavailable or ambiguous')
            record = dict(rows[0])
            record['references'] = [dict(ref) for ref in db.execute(
                'SELECT resource_id,resource_revision,snapshot FROM private_reference '
                'WHERE record_id=? AND revision=? ORDER BY resource_id,resource_revision',
                (record['record_id'],record['revision']))]
            return {'kb':alias,'result':record}
        if name in {'facts', 'passages', 'passage_source'}:
            from catalog_search import catalog_revision
            revision, _ = catalog_revision(db, info)
            result = read_records(db, name, params, alias=alias)
            if catalog_revision(db, info)[0] != revision:
                raise ValueError('catalog changed during query, retry the same operation')
            return {'kb': alias, 'result': result, 'revision': revision, 'cache_identity': None,
                    'query': {'tool': name, **{k:v for k,v in args.items() if not k.startswith('_')}}}
        result = resource_query(db, name, params) if name in SCHEMAS else read_records(db, name, params, alias=alias)
        return {'kb': alias, 'result': result}
    return dispatch


@contextmanager
def coordinator(config, resource_query, data_root=None, *, project=None):
    """Keep the catalog and its SQLite readers on one owning thread."""
    initial_config, initial_root = launch_paths(config, data_root)
    if project is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from harness.state import project_root

        project = project_root()
    with ExitStack() as workspace, ThreadPoolExecutor(max_workers=2) as outbound:
        session = workspace.enter_context(ExitStack())
        def refresh(configured, official):
            nonlocal session
            session.close()
            active_access = {}
            entries, readers = open_catalog(configured, session, official, project=project, access=active_access)
            return entries, readers, active_access
        catalog, connections, access = refresh(initial_config, initial_root)

        def dispatch(_, name, args, observe=None):
            nonlocal catalog, connections, access
            if name == 'list_kbs':
                configured, official = launch_paths(config, data_root)
                catalog, connections, access = refresh(configured, official)
            providers = registered_sources(project, read_project_data(project_binding(project)).get('providers', {}))
            operation = catalog_dispatch(catalog, resource_query, access, providers, observe)
            if name in {'graph_neighbors', 'random_graph_start'}:
                from catalog_search import graph_neighbors, random_graph_start
                function = graph_neighbors if name == 'graph_neighbors' else random_graph_start
                return function(connections, catalog, operation, records, args, observe) if name == 'graph_neighbors' else function(
                    connections, catalog, operation, records, args)
            if name in ('browse','open_record'):
                from catalog_ranking import browse, PROJECTIONS
                from catalog_search import open_record, TOOLS
                alias = args['kb']
                if alias not in connections:
                    raise ValueError(catalog.get(alias,{}).get('error','Unknown catalog'))
                kinds = [TOOLS[t] for t in catalog[alias]['tools'] if t in TOOLS]
                if 'media_record' in catalog[alias]['tools']:
                    kinds.append('media')
                if name == 'browse':
                    return browse(connections[alias],alias,kinds,args)
                if args['kind'] not in kinds or (args['kind'] not in PROJECTIONS and args['kind']!='media'):
                    raise ValueError('Record type unavailable')
                return open_record(connections,operation,records,args,observe)
            if name == 'search_kbs':
                mode, phrase = authorize(args)
                if mode != 'local':
                    live = list(dict.fromkeys(name for name in args['sources'] if name in ENDPOINT
                                              and (mode == 'live' or name not in providers)))
                    if live:
                        result = operation(connections, name, args)
                        return outbound.submit(complete_external, result, live, phrase, dbpedia_resource(args), observe, args.get('term',''))
            return operation(connections, name, args)

        def proof(alias, identifier):
            from reasoning import explain

            if 'facts' not in catalog.get(alias, {}).get('tools', ()):
                raise ValueError('No fact reader for this catalog')
            trace = explain(connections[alias], identifier)
            trace['citations'] = []
            for passage in trace['source_passages']:
                try:
                    row = records(connections[alias], 'passage_source', {'id': passage})
                except (ValueError, sqlite3.Error) as exc:
                    row = dict(passage_id=passage, error=str(exc))
                trace['citations'].append(row)
            return trace

        yield dispatch, proof


def serve_knowledge(open_dispatch, schemas=SCHEMAS, *, session=None):
    """Own a lazy reader on the serving thread for each permitted connection interval."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from harness import components
    from harness.state import Store

    store = Store(session=session)
    handler = None
    with ExitStack() as reader:
        def enabled():
            nonlocal handler
            allowed = components.effective(store, store.snapshot(), "mcp", components.KNOWLEDGE)
            if not allowed and handler is not None:
                reader.close()
                handler = None
            return allowed

        def dispatch(db, name, args):
            nonlocal handler
            if handler is None:
                handler = reader.enter_context(open_dispatch(store.project))
            return handler(db, name, args)

        serve(None, dispatch, schemas=schemas, enabled=enabled)


def serve_catalog(config, resource_query, data_root=None, *, session=None):
    @contextmanager
    def open_dispatch(project):
        with coordinator(config, resource_query, data_root, project=project) as (dispatch, _):
            yield dispatch

    serve_knowledge(open_dispatch, schemas=CATALOG_TOOLS, session=session)


def complete_external(result, live, phrase, resource, observe=None, term=None):
    try:
        policy, directory = read_policy()
    except (OSError, ValueError, OverflowError) as exc:
        policy = None
        reason = (str(exc) if type(exc) is ValueError
                  else 'shared outbound call policy is unavailable or invalid')
    quota = SharedQuota(policy, directory) if policy is not None else None
    for alias in live:
        if observe:
            observe('Provider lookup', kb=alias)
        if quota is None:
            state, rows = dict(kb=alias, access='live', queried=False, attempted=False, match_count=0,
                               outbound_attempts=0, outcome='unavailable',
                               reason=reason), []
        else:
            state, rows = query_live(alias, phrase, quota, resource=resource if alias == 'dbpedia' else None)
        if observe:
            observe('Provider outcome', **state)
        result['sources'] = [state if item['kb'] == alias else item for item in result['sources']]
        result['matches'] = [row for row in result['matches'] if row['kb'] != alias]
        result['matches'].extend(dict(kb=alias, kind='provider_record', record=row,
                                      source_url=state.get('used_endpoint'), retrieved_at=state.get('retrieved_at')) for row in rows)
    if term is not None:
        from catalog_ranking import rank
        rank(result['matches'], term or phrase)
    complete = (all(s['outcome'].startswith('complete') for s in result['sources'])
                and all(link['outcome'] == 'resolved' for link in result['links']))
    result['outcome'] = 'complete' if complete else 'incomplete'
    return result

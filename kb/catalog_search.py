"""Search selected local catalogs and follow exact stored links in one request."""
from collections import deque
from contextlib import contextmanager
from itertools import islice
import json
import hashlib
from pathlib import Path
import sqlite3
import sys
import time
import re
import secrets

from catalog_ranking import candidates as partial_candidates, rank
from external_sources import PROVIDERS, query_edition
from reasoning import DERIVED_MARKS, ProofReader
from resource_store import RELATIONS

ERRORS = (OSError, ValueError, KeyError, sqlite3.Error)
TOOLS = {'statements':'statement','passages':'passage','facts':'fact','discover':'resource','private_records':'private'}
ID = {'statement':'statement_id','passage':'passage_id','fact':'fact_id','resource':'id','private':'record_id',
      'media':'media_reference_id'}
# A search_kbs call with no source list gives the source search SEARCH_SECONDS in total. Each local source gets an
# equal part of the time that remains, and at most SOURCE_SECONDS when the call selects several sources, so that one
# source without a search index leaves time for the records and links of the others. The link search then gets
# LINK_SECONDS. A call with a source list and no page size has no limit.
SEARCH_SECONDS = 30
SOURCE_SECONDS = 6
LINK_SECONDS = 10


def node(alias, kind, record):
    revision = record['rev'] if kind=='resource' else record.get('revision') if kind=='private' else None
    return alias,kind,record[ID[kind]],revision


def shaped(key, record):
    return dict(kb=key[0],kind=key[1],id=key[2],revision=key[3],record=record)


def targets(db, key, record):
    alias, kind, identifier, revision = key
    if kind=='resource':
        yield 'source-statement',(alias,'statement',record['source'],None)
        for link in record['links']:
            yield link['relation'],(alias,'resource',link['target'],link['rev'])
    elif kind=='fact':
        if record.get('passage_id'):
            yield 'asserted-passage',(alias,'passage',record['passage_id'],None)
        for field in ('direct_attestations','inferred_support'):
            for cite in record.get(field, ()):
                yield field,(alias,'passage',cite['passage_id'],None)
        # An asserted fact outside its dates can hold a trace: its premises come from the trace, not from its origin.
        if db.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='kb_fact_premise'").fetchone():
            for position, premise in db.execute(
                    'SELECT position,premise_fact_id FROM kb_fact_premise WHERE fact_id=? ORDER BY position',(identifier,)):
                yield f'proof-premise-{position}',(alias,'fact',premise,None)
    elif kind=='passage' and record.get('statement_id'):
        yield 'source-statement',(alias,'statement',record['statement_id'],None)
    elif kind=='statement':
        for predicate, target in db.execute(
                'SELECT predicate,object_id FROM statement_relationship WHERE subject_id=? ORDER BY predicate,object_id',(identifier,)):
            yield predicate,(alias,'statement',target,None)
    elif kind=='media':
        if record.get('source_statement_id'):
            yield 'media-source-statement',(alias,'statement',record['source_statement_id'],None)
        if record.get('passage_id'):
            yield 'media-source-passage',(alias,'passage',record['passage_id'],None)


def private_targets(key, record, resource_sources, databases):
    for edge in record.get('references',()):
        ident,revision,snapshot = edge['resource_id'],edge['resource_revision'],edge['snapshot']
        candidates = [alias for alias in resource_sources if databases[alias].execute(
            'SELECT 1 FROM snapshot_member WHERE snapshot_id=? AND resource_id=? AND revision=?',
            (snapshot,ident,revision)).fetchone()]
        if len(candidates) == 1:
            yield 'pinned-private-reference',(candidates[0],'resource',ident,revision),None
        else:
            reason = 'resource snapshot has no available target' if not candidates else 'resource snapshot has multiple targets'
            yield 'pinned-private-reference',(None,'resource',ident,revision),reason


def resolve(key, databases, dispatch, records):
    alias,kind,ident,revision = key
    if kind=='fact':
        values = records(databases[alias],'facts',{},alias=alias,exact_id=ident)
        if len(values)!=1:
            raise ValueError('exact fact identity unavailable or ambiguous')
        return values[0]
    if kind=='private':
        return dispatch(databases,'private_record_exact',dict(kb=alias,id=ident,revision=revision))['result']
    tool = {'statement':'statement_source','passage':'passage_source','resource':'get','media':'media_record'}[kind]
    args = dict(kb=alias,id=ident)
    if revision is not None:
        args['rev'] = revision
    return dispatch(databases,tool,args)['result']


def _token(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _file_revision(path, expected=None):
    stat = path.stat()
    if expected is not None and (stat.st_dev, stat.st_ino) != expected:
        raise ValueError('catalog file replaced, refresh list_kbs and restart the query')
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def catalog_revision(db, info, *, cache=False):
    """Fingerprint file metadata and the WAL, without opening a persistent read transaction."""
    try:
        filename = db.execute('PRAGMA database_list').fetchone()[2]
        if not filename:
            return None, None
        path = Path(filename)
        source = _file_revision(path, info.get('_identity'))
        try:
            wal = _file_revision(Path(filename + '-wal'))
        except FileNotFoundError:
            wal = None
    except (OSError, sqlite3.Error):
        return None, None
    revision = _token([source, wal])
    identity = None
    if cache:
        from search_index import INDEX_VERSION, _cache_path
        try:
            identity = _token([INDEX_VERSION, _file_revision(_cache_path(path))])
        except OSError:
            pass
    return revision, identity


def _page_receipt(result, databases, catalog, args, before):
    query = {key: value for key, value in args.items() if not key.startswith('_') and key not in ('snapshot', 'offset')}
    versions = []
    stable = result['outcome'] == 'complete'
    for state in result['sources']:
        alias = state['kb']
        revision, identity = before.get(alias, (None, None))
        indexed = state.pop('_used_sidecar', False)
        if alias in databases:
            try:
                after, current_cache = catalog_revision(databases[alias], catalog.get(alias, {}), cache=indexed)
            except ValueError:
                after = current_cache = None
            if revision != after or (indexed and identity != current_cache):
                state.update(outcome='incomplete', reason='source or cache changed during search, restart at offset 0')
                result['outcome'] = 'incomplete'
                revision = identity = None
        state.update(revision=revision, cache_identity=identity if indexed else None)
        if revision is None or (indexed and identity is None):
            stable = False
        version = (alias, revision, state['cache_identity'], state.get('indexes'), state.get('index_cause'))
        semantic = state.get('semantic')
        # A page of the joined search continues only with the same vectors.
        versions.append(version if semantic is None else (*version, [semantic.get(key) for key in (
            'index', 'model', 'size', 'full_size', 'source')]))
    snapshot = _token([query, versions]) if stable and versions else None
    if 'snapshot' in args and (not snapshot or args['snapshot'] != snapshot):
        raise ValueError('search snapshot mismatch or unavailable, restart at offset 0 without snapshot')
    result['page']['snapshot'] = snapshot
    result['query'] = {**query, 'offset': result['page']['offset']}
    return result


REFERENCE_LIMIT = 20
REFERENCE_DEFAULT = 10
SEARCH_WIRE_LIMIT = 16_384
INVENTORY_WIRE_LIMIT = 8_192
COMPACT_ALIAS_LIMIT = 8
SEARCH_OFFSET_LIMIT = 400
EXACT_REFERENCE_TOOLS = {
    'resource': 'get', 'statement': 'statement_source', 'passage': 'passage_source',
    'media': 'media_record', 'discovery': 'discovery_record', 'private': 'private_record_exact',
    'fact': 'fact_record',
}
REFERENCE_FIELDS = (
    'title', 'goal', 'scope', 'locator', 'edition_id', 'source_id', 'document_id',
    'statement_id', 'passage_id', 'status', 'valid_from', 'valid_until', 'span_sha256',
    'missing_definitions', 'language', 'source_revision', 'publication_date', 'page_number', 'source_kind',
    'other_source_ids', 'page_role',
)
SOURCE_STATE_FIELDS = (
    'kb', 'outcome', 'availability', 'access', 'attempted', 'queried', 'match_count', 'count',
    'has_more', 'index', 'indexes', 'index_cause', 'revision', 'cache_identity', 'action',
)


def compact_search_sources(args):
    aliases = args.get('sources')
    if (type(aliases) is not list or not 1 <= len(aliases) <= COMPACT_ALIAS_LIMIT
            or any(not isinstance(alias, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', alias)
                   for alias in aliases) or len(aliases) != len(set(aliases))):
        return None
    if args.get('access', 'local') != 'local' or args.get('public_query') or args.get('dbpedia_resource'):
        return None
    return aliases


def compact_search_scope_gap(args):
    aliases = args.get('sources')
    exact = [alias for alias in aliases[:64] if isinstance(alias, str) and len(alias) <= 80] if isinstance(aliases, list) else []
    return dict(detail='references', outcome='incomplete', sources=[], matches=[], selected=[],
                requested_count=len(aliases) if isinstance(aliases, list) else 0,
                diagnostic='explicit-local-alias-selection-required',
                next_lookup=dict(tool='list_kbs', arguments=dict(detail='references', aliases=exact)),
                page=dict(offset=args.get('offset', 0), page_size=args.get('page_size', REFERENCE_DEFAULT),
                          snapshot=None, next_offset=None, has_more=False))


def reference_row(hit, versions=None):
    kind = hit['kind']
    record = hit.get('record') or {}
    citation = record.get('citation') or {}
    reference = {name: hit[name] for name in ('kb', 'kind', 'id', 'revision')}
    metadata = {name: record[name] for name in REFERENCE_FIELDS if record.get(name) is not None}
    if kind == 'resource' and record.get('kind'):
        metadata['kind'] = record['kind']
    for name in ('edition_id', 'locator', 'status', 'document_id', 'statement_id', 'publication_date'):
        if citation.get(name) is not None:
            metadata[name] = citation[name]
    if kind == 'fact':
        proof = record.get('derivation')
        if proof:
            metadata['derivation'] = {name: proof[name] for name in (
                'rule_id', 'version', 'as_of', 'freshness', 'assertion_active', 'incomplete_count') if name in proof}
        if record.get('conflict_count'):
            metadata['conflict_count'] = record['conflict_count']
    if metadata:
        reference['metadata'] = metadata
    if versions is not None:
        reference['source_revision'] = versions.get(hit['kb'])
    for name in ('bm25', 'rank_score', 'match_explanation', 'depth', 'path', 'incomplete',
                 'path_incomplete', 'valid_until_passed'):
        if name in hit:
            reference[name] = hit[name]
    tool = EXACT_REFERENCE_TOOLS[kind]
    arguments = dict(kb=hit['kb'], id=hit['id'])
    if kind == 'discovery':
        arguments = dict(kb=hit['kb'], source_id=record.get('source_id') or hit['id'])
        if metadata.get('edition_id'):
            arguments['edition_id'] = metadata['edition_id']
        if type(metadata.get('page_number')) is int and metadata['page_number'] > 0:
            arguments['page'] = metadata['page_number']
        arguments.update(record_id=hit['id'], limit=1000)
    if kind in {'resource', 'private'} and hit['revision'] is not None:
        arguments['rev' if kind == 'resource' else 'revision'] = hit['revision']
    if reference.get('source_revision'):
        arguments['source_revision'] = reference['source_revision']
    reference['expand'] = dict(tool=tool, arguments=arguments)
    return reference


def reference_state(state):
    row = {name: state[name] for name in SOURCE_STATE_FIELDS if name in state}
    if state.get('reason') and not state.get('outcome', '').startswith('complete'):
        row['reason'] = state.get('availability', 'source-read-incomplete')
    if state.get('semantic'):
        row['semantic'] = state['semantic']['index']
    return row


def compact_page(base, rows, key, *, wire_limit, offset_limit=None, allow_continue=True,
                 diagnostic_tool=None, wrap=None):
    """Emit the longest entire prefix permitted by the final serialized tool result."""
    from resource_mcp import result_bytes

    def measured(value):
        return result_bytes(wrap(value) if wrap else value)

    prior = base['page']
    offset = prior['offset']
    for count in range(len(rows), -1, -1):
        more = count < len(rows) or prior.get('has_more', False)
        after = offset + count
        at_end = more and offset_limit is not None and (offset >= offset_limit or after > offset_limit)
        response = dict(base, **{key: rows[:count]})
        response['page'] = dict(prior, has_more=more, next_offset=(
            after if count and more and allow_continue and not at_end else None
        ))
        if at_end:
            response['diagnostic'] = 'offset-limit'
            response['next_lookup'] = dict(action='narrow authorized query', tool=diagnostic_tool)
        elif more and not allow_continue:
            response['next_lookup'] = dict(action='restart at offset 0 after repairing source coverage',
                                           tool=diagnostic_tool)
        if count == 0 and rows:
            break
        if measured(response) <= wire_limit:
            return response
    item = rows[0] if rows else {}
    if measured(dict(base, **{key: []})) > wire_limit and base.get('root'):
        item = base['root']
    lookup = item.get('expand') or dict(tool=diagnostic_tool, arguments={})
    locator = {name: item[name] for name in ('kb', 'kind', 'id', 'revision') if name in item}
    diagnostic = dict(detail='references', outcome='incomplete', diagnostic='reference-envelope-limit',
                      blocked_reference=locator, next_lookup=lookup, **{key: []},
                      page=dict(prior, has_more=False, next_offset=None, snapshot=None))
    if measured(diagnostic) <= wire_limit:
        return diagnostic
    diagnostic.update(blocked_reference={'identity_sha256': _token(locator)},
                      next_lookup=dict(tool=diagnostic_tool, action='narrow query or use the known exact identity'))
    return diagnostic


def compact_search_result(result):
    states = result['sources']
    versions = {row['kb']: row.get('revision') for row in states}
    rows = [reference_row(hit, versions) for hit in result['matches']]
    clean = result['outcome'] == 'complete' and result['page'].get('snapshot') is not None
    result.update(detail='references', sources=[reference_state(row) for row in states],
                  linked=[], links=[], link_expansion='deferred')
    if not clean:
        result['page']['snapshot'] = None
    if result.get('gaps'):
        result['gaps'] = [{k: row[k] for k in ('kb', 'kind', 'id') if k in row} for row in result['gaps']]
    return compact_page(result, rows, 'matches', wire_limit=SEARCH_WIRE_LIMIT,
                        offset_limit=SEARCH_OFFSET_LIMIT, allow_continue=clean, diagnostic_tool='search_kbs')


def search_kbs(databases, catalog, args, dispatch, records, providers=None, observe=None):
    """Search the selected sources, or every catalog source and provider when the request names no source.

    With no source list, a SQLite progress handler stops a query after the time limit. The source state then holds
    a gap with the reason of the time limit, and search_kbs returns the reply with the outcome incomplete.
    A call with a source list runs every query to the end.
    """
    compact = args.get('detail') == 'references'
    if args.get('detail', 'full') not in {'full', 'references'}:
        raise ValueError('unsupported search detail')
    if compact:
        if compact_search_sources(args) is None:
            return compact_search_scope_gap(args)
        args = dict(args, page_size=args.get('page_size', REFERENCE_DEFAULT))
        if type(args['page_size']) is not int or not 1 <= args['page_size'] <= REFERENCE_LIMIT:
            raise ValueError(f'compact page_size must be from 1 to {REFERENCE_LIMIT}')
        if args.get('offset') and 'snapshot' not in args:
            raise ValueError('compact continuation requires a search snapshot, restart at offset 0')
        providers = None
    deadline = [None]

    def expired():
        return deadline[0] is not None and time.monotonic() > deadline[0]

    if 'page_size' in args:
        selected = args.get('sources') or list(catalog)
        before = {}
        for alias in selected:
            if alias not in databases:
                continue
            try:
                before[alias] = catalog_revision(databases[alias], catalog.get(alias, {}), cache=True)
            except ValueError as exc:
                # A reader still refers to the previous file. Keep independent aliases available.
                databases = {name: db for name, db in databases.items() if name != alias}
                catalog = {**catalog, alias: {'error': str(exc)}}
        result = search_bounded(databases,catalog,args,dispatch,records,providers,observe)
        result = _page_receipt(result, databases, catalog, args, before)
        return compact_search_result(result) if compact else result
    if 'snapshot' in args:
        raise ValueError('search snapshot requires page_size')
    if args.get('annotation_filters'):
        raise ValueError('structured annotation filters require page_size')
    if args.get('mode') in {'semantic','hybrid'}:
        raise ValueError('semantic and hybrid modes require page_size')
    if args.get('sources'):
        result=search_within_limit(databases, catalog, args, dispatch, records, providers, observe, deadline, expired)
        return add_media_matches(result,databases,catalog,args)
    connections = list({id(db): db for db in databases.values()}.values())
    for db in connections:
        db.set_progress_handler(expired, 1000)
    try:
        result=search_within_limit(databases, catalog, args, dispatch, records, providers, observe, deadline, expired)
    finally:
        for db in connections:
            db.set_progress_handler(None, 0)
    return add_media_matches(result,databases,catalog,args)


def add_media_matches(result,databases,catalog,args):
    """Append indexed reference-only media metadata to ordinary local search results."""
    if args.get('annotation_filters'):
        return result
    selected=set(args.get('sources') or catalog)
    requested=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
    if requested is not None and 'media' not in requested:
        return result
    media_types=args.get('media_types')
    for alias in selected:
        if alias not in databases or 'media_record' not in catalog.get(alias,{}).get('tools',[]):
            continue
        for record in search_media(databases[alias],args.get('term',''),media_types,args.get('language'),
                                   args.get('page_size',30),args.get('offset',0)):
            shaped_row={'kb':alias,'kind':'media','id':record['media_reference_id'],'revision':None,'record':record}
            result['matches'].append(shaped_row)
    rank(result.get('matches',[]),args.get('term',''))
    return result


def search_media(db,term='',media_types=None,language=None,limit=30,offset=0):
    if not isinstance(term,str) or len(term)>512:
        raise ValueError('term must be a string of at most 512 characters')
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('media result limit must be from 1 to 100')
    if type(offset) is not int or not 0<=offset<=400:
        raise ValueError('media result offset must be from 0 to 400')
    if media_types is not None and (not isinstance(media_types,list) or any(t not in
            {'image','audio','video','document','drawing','transcript','other'} for t in media_types)):
        raise ValueError('unsupported media type filter')
    if language is not None and (not isinstance(language,str) or len(language)>63 or
            not re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*',language)):
        raise ValueError('language must be a BCP 47 language tag')
    filters=[];params=[]
    if media_types:
        filters.append('m.media_type IN ('+','.join('?' for _ in media_types)+')');params.extend(media_types)
    if language:
        filters.append('(m.language=? OR EXISTS (SELECT 1 FROM media_segment s WHERE s.media_reference_id=m.media_reference_id AND s.language=?))')
        params.extend([language,language])
    if term:
        fields=('m.title','m.provider','m.record_id','m.revision','m.canonical_uri','m.media_uri',
                'm.source_page_uri','m.mime_type','m.language','m.creator','m.license_name','m.license_uri',
                'm.attribution','m.locator_json','m.metadata_json')
        matches=' OR '.join('instr(lower('+field+'),lower(?))>0' for field in fields)
        filters.append('('+matches+' OR EXISTS (SELECT 1 FROM media_segment s '
          'WHERE s.media_reference_id=m.media_reference_id AND instr(lower(s.text),lower(?))>0))')
        params.extend([term]*(len(fields)+1))
    where=' WHERE '+' AND '.join(filters) if filters else ''
    params.extend([limit,offset])
    return [dict(row) for row in db.execute('SELECT m.* FROM media_reference m'+where+
            ' ORDER BY m.title COLLATE NOCASE,m.provider,m.record_id,m.revision LIMIT ? OFFSET ?',params)]


def media_record(db,identifier):
    row=db.execute('SELECT * FROM media_reference WHERE media_reference_id=?',(identifier,)).fetchone()
    if row is None:
        raise ValueError('unknown media reference ID')
    record=dict(row)
    record['locator']=json.loads(record.pop('locator_json'))
    record['metadata']=json.loads(record.pop('metadata_json'))
    record['segments']=[dict(segment) for segment in db.execute(
        'SELECT * FROM media_segment WHERE media_reference_id=? ORDER BY COALESCE(page_number,0),COALESCE(start_ms,0),segment_id',
        (identifier,))]
    for segment in record['segments']:
        segment['region']=json.loads(segment.pop('region_json')) if segment['region_json'] else None
    return record


INDEX_BUILD = ('uv run --offline --no-sync python -B "$PROJECT_ROOT/.engineering-skills/run.py" '
               'kb/search_index.py build --db "$KB_PATH"')
INDEX_ACTIONS = {
    'cancelled': 'Repeat the same query.',
    'deadline-exceeded': 'Repeat the query with one alias in sources, or follow page.next_offset.',
    'discovery-unavailable': 'Select a source with discovery records from list_kbs.',
    'semantic-unavailable': 'Repeat the query with mode auto, exact, phrase, prefix, substring, wildcard or typo.',
    'semantic-off': 'The operator runs "eng_sk /eng_sk_vectors on". Until then, repeat the query with mode auto.',
    'semantic-loading': 'Repeat the same query. The local model process keeps the model after the first load.',
    'semantic-missing': ('Build the vectors offline after authorization: kb/vector_index.py build --db "$KB_PATH". '
                         'Until then, repeat the query with mode auto.'),
    'semantic-filter-unsupported': 'Repeat the query with no language, subject and annotation filter, or with mode auto.',
    'private-semantic-unsupported': 'Repeat the query with mode auto, exact, phrase, prefix, substring, wildcard or typo.',
    'unsupported-mode': 'Repeat the discovery query with mode auto, exact, phrase, substring or prefix.',
    'annotation-filter-unsupported': 'Repeat the query with kinds ["fact"] for annotation_filters.',
    'media-annotation-filter-unsupported': 'Repeat the query with kinds ["fact"] for annotation_filters.',
    'private-annotation-filter-unsupported': 'Repeat the query with no annotation_filters to read private records.',
    'private-filter-unsupported': 'Repeat the query with no language and no subject to read private records.',
    'bounded-private-scan': 'Follow page.next_offset with the same page.snapshot while has_more is true.',
}


def index_action(state):
    """Return the next step for a source state whose index differs from ready, or None."""
    index = state.get('index')
    if index is None or index == 'ready':
        return None
    causes = state.get('index_causes') or ([state['index_cause']] if state.get('index_cause') else [])
    unbuilt = {'missing', 'stale', 'unavailable'}
    if index in {'missing', 'stale'} or set(causes) & unbuilt or set(state.get('indexes', [])) & unbuilt:
        return ('Build the search index file offline after authorization, then repeat the query: ' + INDEX_BUILD +
                ' with $KB_PATH set to the SQLite file of the alias ' + str(state.get('kb')) +
                '. The MCP server builds no file.')
    for value in [index, *state.get('indexes', [])]:
        if value in INDEX_ACTIONS:
            return INDEX_ACTIONS[value]
    return 'Read reason, correct the cause that reason names, and repeat the query.'


# Weight of a rank of the word search beside the weight 1 of a vector rank. docs/kb-vector-search.md gives the measurement.
WORD_WEIGHT = 0.3
# The time that one source waits for the vectors. A search during the load of a model gives the rows of the word search.
VECTOR_SECONDS = 1.0


def option_settings():
    """The module harness/local_models.py. A caller can run this file with only the folder kb/ on its path."""
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.append(root)
    from harness import local_models
    return local_models


def vectors_wanted(term):
    """True for a query without a mode when vector search is ON and the query has three words or more."""
    local_models = option_settings()

    return len(re.findall(r'[^\W_]+', term)) >= 3 and local_models.settings()['vectors']


def vector_search(db, text, kinds, limit):
    """Return record keys by similarity and the state of the vector index. The resident process holds the vectors."""
    local_models = option_settings()
    from search_index import _source_token

    settings = local_models.settings()
    if not settings['vectors']:
        return [], dict(index='semantic-off', outcome='incomplete', reason='vector search is OFF')
    filename = db.execute('PRAGMA database_list').fetchone()[2]
    if not filename:
        return [], dict(index='semantic-missing', outcome='incomplete', reason='the source has no file')
    model, size, full_size, path = local_models.vector_choice(settings, filename)
    state = dict(model=model, size=size, full_size=full_size)
    if not path.is_file():
        return [], dict(state, index='semantic-missing', outcome='incomplete', reason='the source has no vector index')
    try:
        answer = local_models.request('search', VECTOR_SECONDS, wait=True, index=str(path), model=model, size=size,
                                      full_size=full_size, text=text, kinds=kinds, limit=limit)
    except ValueError as error:
        return [], dict(state, index='semantic-unavailable', outcome='incomplete', reason=str(error))
    if answer is None:
        return [], dict(state, index='semantic-loading', outcome='incomplete',
                        reason='the local model process loads the model or the vectors')
    state.update(index='ready', outcome='complete', count=len(answer['records']), source=answer['source'])
    if answer['source'] != _source_token(db):
        state['behind'] = 'the source changed after the vector build; records without a vector come from the word search'
    return answer['records'], state


def vector_candidates(db, args, term, kinds, limit, word_rows, stop):
    """Join the records by similarity with the records of the word search. Word rows may be empty."""
    if any(args.get(key) for key in ('language', 'subject', 'annotation_filters')):
        return word_rows, dict(index='semantic-filter-unsupported', outcome='incomplete',
                               reason='language, subject and annotation filters apply to the word search')
    found, state = vector_search(db, term, kinds, limit)
    if state['outcome'] != 'complete':
        return word_rows, state
    rows, points = {}, {}
    # The two word indexes give scores of different scales, so each one has its own ranks.
    for pages_only in (False, True):
        order = sorted((row for row in word_rows if (row['kind'] == 'discovery') is pages_only),
                       key=lambda row: (row['score'], row['kind'], str(row['id']), row.get('revision') or 0))
        for rank, row in enumerate(order, 1):
            key = row['kind'], row['id'], row.get('revision')
            rows[key], points[key] = row, WORD_WEIGHT / (60 + rank)
    pages = {}
    for rank, (kind, ident, revision, similarity) in enumerate(found, 1):
        key = kind, ident, revision
        points[key] = points.get(key, 0) + 1 / (60 + rank)
        if key in rows:
            rows[key]['_similarity'] = similarity
        elif kind == 'discovery':
            pages[ident] = similarity
        else:
            rows[key] = dict(kind=kind, id=ident, revision=revision, matches=[], _index='vector', _similarity=similarity,
                             fields={'title': '', 'body': '', 'alias': '', 'subject': ''})
    if pages:
        from discovery import CATALOG_LIMIT, search_discoveries

        filters = {key: args[key] for key in ('source_id', 'edition_id', 'source_kind', 'discovery_status',
                                              'text_status') if key in args}
        hits, _ = search_discoveries(db, {**filters, 'query': term, 'ranked_ids': pages, 'mode': 'phrase',
                                          'page_size': min(CATALOG_LIMIT, len(pages))}, stop, catalog_order=True)
        for hit in hits:
            hit.pop('score')
            hit['matches'] = []
            rows['discovery', hit['discovery_id'], None] = dict(
                kind='discovery', id=hit['discovery_id'], revision=None, matches=[], _index='vector',
                _similarity=pages[hit['discovery_id']], _discovery_record=hit,
                fields={'title': hit.get('title', ''), 'body': hit.get('excerpt', ''), 'alias': '', 'subject': ''})
    for key, row in rows.items():
        # A contents page or an index page keeps a quarter of its points, as in the word search.
        share = 0.25 if row.get('_discovery_record', {}).get('page_role') else 1
        if '_similarity' not in row:
            row['_bm25'] = row['score']
        row['score'] = -points[key] * share
    return sorted(rows.values(), key=lambda row: (row['score'], row['kind'], str(row['id']), row.get('revision') or 0)), state


def search_bounded(databases,catalog,args,dispatch,records,providers,observe):
    """Search with a bounded page, then hydrate and expand only that page."""
    from search_index import MAX_PAGE, bounded_fallback, search as indexed_search, validate_annotation_filters

    page_size=args['page_size'];offset=args.get('offset',0)
    if type(page_size) is not int or not 1<=page_size<=100:
        raise ValueError('page_size must be an integer from 1 to 100')
    if type(offset) is not int or not 0<=offset<=400:
        raise ValueError('offset must be an integer from 0 to 400')
    term=args.get('term','')
    if not isinstance(term,str) or len(term)>512:
        raise ValueError('term must be a string of at most 512 characters')
    mode=args.get('mode') or ('hybrid' if vectors_wanted(term) else 'auto')
    if mode not in {'auto','exact','phrase','prefix','substring','wildcard','typo','semantic','hybrid'}:
        raise ValueError('unsupported search mode')
    requested_kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
    if requested_kinds and any(kind not in {'statement','passage','fact','resource','private','media','discovery'} for kind in requested_kinds):
        raise ValueError('unsupported search kind')
    annotation_filters=validate_annotation_filters(args.get('annotation_filters',{}))
    if annotation_filters and requested_kinds and 'fact' not in requested_kinds:
        raise ValueError('structured annotation filters require fact records')
    language=args.get('language')
    if language is not None and (not isinstance(language,str) or len(language)>63 or
            not re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*',language)):
        raise ValueError('language must be a BCP 47 language tag')
    if args.get('subject') is not None and (not isinstance(args['subject'],str) or len(args['subject'])>256):
        raise ValueError('subject must be a string of at most 256 characters')
    media_types=args.get('media_types') or []
    if not isinstance(media_types,list) or any(t not in {'image','audio','video','document','drawing','transcript','other'} for t in media_types):
        raise ValueError('unsupported media type filter')
    requested=list(args.get('sources',[]))
    selected=requested or list(catalog)
    deadline=time.monotonic()+SEARCH_SECONDS
    cancel_event=args.get('_cancel_event')
    def stopped():
        return time.monotonic()>=deadline or (cancel_event is not None and cancel_event.is_set())
    used_sidecar = set()
    source_deadline=[deadline]
    def source_stopped():
        return stopped() or time.monotonic()>=source_deadline[0]
    def indexed_with_fallback(db,alias,local_args,question=False):
        # A question has words that no record holds together. The joined search takes any subject word at once; the mode
        # auto takes any subject word when no record holds all words.
        rows,index_state=([],None) if question else indexed_search(db,alias,local_args,source_deadline[0])
        if question or (not rows and index_state.get('index')=='ready' and local_args.get('mode','auto')=='auto'
                        and not local_args.get('annotation_filters') and '"' not in term):
            found,question_state=indexed_search(db,alias,{**local_args,'mode':'question'},source_deadline[0])
            if question or found:
                rows,index_state=found,dict(question_state,words='any subject word')
        if index_state.get('index') == 'ready':
            used_sidecar.add(alias)
        if index_state.get('index') not in {'ready','cancelled','deadline-exceeded'}:
            cause=index_state.get('index','unavailable')
            if local_args.get('annotation_filters'):
                return [],dict(kb=alias,index=cause,outcome='incomplete',count=0,has_more=False,
                               reason='structured annotation filters require a ready search index')
            rows,fallback_state=bounded_fallback(db,alias,local_args,source_deadline[0],cap=per_source)
            fallback_reason=fallback_state.get('reason')
            fallback_state['index_cause']=cause
            fallback_state['reason']=f'search index is {cause}; bounded read-only fallback used'
            if fallback_reason:
                fallback_state['fallback_reason']=fallback_reason
            index_state=fallback_state
        return rows,index_state
    per_source=min(MAX_PAGE,offset+page_size+1)
    candidates=[];states=[]
    for alias in selected:
        info=catalog.get(alias,{})
        if alias not in databases:
            state = dict(kb=alias, outcome='unavailable', match_count=0,
                         reason=info.get('error', 'unknown KB alias'))
            if args.get('detail') == 'references':
                state['availability'] = info.get('_availability', 'unavailable' if info else 'absent')
            states.append(state)
            continue
        db=databases[alias]
        if stopped():
            states.append(dict(kb=alias,outcome='incomplete',match_count=0,
                               reason='search cancelled' if cancel_event is not None and cancel_event.is_set() else 'search deadline reached'))
            continue
        if not requested and len(selected)>1:
            source_deadline[0]=min(deadline,time.monotonic()+SOURCE_SECONDS)
        supported={kind for op,kind in TOOLS.items() if op in info.get('tools',[]) and kind in {'statement','passage','fact','resource'}}
        if 'media_record' in info.get('tools',[]):supported.add('media')
        if 'discovery_record' in info.get('tools',[]):supported.add('discovery')
        discovery_requested = 'discovery' in supported and (requested_kinds is None or 'discovery' in requested_kinds)
        media_requested = 'media' in supported and (requested_kinds is None or 'media' in requested_kinds)
        local_args={**args,'page_size':per_source,'offset':0,'kinds':sorted(supported-{'discovery'})}
        if requested_kinds is not None:
            local_args['kinds']=sorted((supported-{'discovery'}).intersection(requested_kinds))
        try:
            rows=[];discovery_candidates=[];private_rows=[];index_states=[];more_flags=[];index_outcomes=[];index_causes=[];fallback_reasons=[]
            discovery_state=None
            if requested_kinds is not None and 'discovery' in requested_kinds and not discovery_requested:
                discovery_state=dict(index='discovery-unavailable',outcome='incomplete',count=0,has_more=False,
                                     reason='discovery records are unavailable for this source')
                index_states.append('discovery-unavailable');more_flags.append(False);index_outcomes.append('incomplete')
            elif discovery_requested and args.get('annotation_filters'):
                discovery_state=dict(index='annotation-filter-unsupported',outcome='incomplete',count=0,has_more=False,
                                     reason='structured annotation filters apply to fact records')
                index_states.append('annotation-filter-unsupported');more_flags.append(False);index_outcomes.append('incomplete')
            elif discovery_requested and mode != 'semantic':
                from discovery import search_discoveries
                query_args={key:args[key] for key in ('source_id','edition_id','source_kind','language',
                    'discovery_status','text_status') if key in args}
                discovery_query=term
                if mode=='prefix' and discovery_query and not discovery_query.endswith('*'):
                    discovery_query+='*'
                wildcard_supported=(mode=='wildcard' and discovery_query.endswith('*') and
                    discovery_query.count('*')==1 and '?' not in discovery_query)
                discovery_mode_supported=mode in {'auto','phrase','exact','prefix','substring','hybrid'} or wildcard_supported
                malformed_wildcard = ('?' in discovery_query or
                    ('*' in discovery_query and mode not in {'prefix','wildcard'}))
                if malformed_wildcard:
                    discovery_mode_supported=False
                if not discovery_mode_supported:
                    discovery_state=dict(index='unsupported-mode',outcome='incomplete',count=0,has_more=False,
                        reason='discovery search accepts plain text for automatic, exact, phrase and substring queries; prefix or one terminal wildcard is supported')
                    index_states.append('unsupported-mode');more_flags.append(False);index_outcomes.append('incomplete')
                else:
                    query_args.update(query=discovery_query,mode='auto' if mode=='hybrid' else mode)
                    try:
                        discovery_rows,discovery_state=search_discoveries(db,{**query_args,'page_size':per_source},
                                                                          source_deadline[0],catalog_order=True)
                    except ValueError as error:
                        discovery_rows=[]
                        discovery_state=dict(index='unavailable',outcome='incomplete',count=0,has_more=False,
                                             reason=str(error))
                    if cancel_event is not None and cancel_event.is_set():
                        discovery_state.update(index='cancelled',outcome='incomplete',reason='search cancelled')
                    # Relevance rises with the rank of search_discoveries, so the candidate score keeps that order.
                    for hit in discovery_rows:
                        hit['relevance']=hit.pop('score',0.0)
                        fields=hit.get('matches',{}).get('fields',[])
                        hit['matches']=fields or ['discovery FTS5']
                        discovery_candidates.append(dict(kind='discovery',id=hit['discovery_id'],revision=None,
                            score=-float(hit['relevance']),matches=hit['matches'],
                            fields={'title':hit.get('title',''),'body':hit.get('excerpt',''),
                                    'alias':'','subject':''},_index='discovery-fts5',
                            _discovery_record=hit))
                    index_states.append('ready' if discovery_state.get('index')=='ready'
                                        else discovery_state.get('index','unavailable'))
                    more_flags.append(discovery_state.get('has_more',False))
                    index_outcomes.append(discovery_state.get('outcome','incomplete'))
            private_requested='private_records' in info.get('tools',[]) and (requested_kinds is None or 'private' in requested_kinds)
            if private_requested and local_args.get('annotation_filters'):
                index_states.append('private-annotation-filter-unsupported');index_outcomes.append('incomplete');more_flags.append(False)
            elif private_requested and mode=='semantic':
                index_states.append('private-semantic-unsupported');index_outcomes.append('incomplete');more_flags.append(False)
            elif private_requested and (args.get('language') or args.get('subject')):
                index_states.append('private-filter-unsupported');index_outcomes.append('incomplete');more_flags.append(False)
            elif private_requested:
                private_args={**local_args,'limit':per_source+1}
                db.set_progress_handler(lambda:int(source_stopped()),1000)
                try:
                    found_private=dispatch(databases,'private_candidates',{**private_args,'kb':alias})['result']
                finally:
                    db.set_progress_handler(None,0)
                private_more=len(found_private)>per_source
                private_rows.extend(dict(kind='private',id=r['record_id'],revision=r['revision'],score=0.0,_index='bounded-private-scan',
                                 matches=['bounded-private-scan'],fields={'title':'','body':'','alias':'','subject':''})
                            for r in found_private[:per_source])
                index_states.append('bounded-private-scan');more_flags.append(private_more);index_outcomes.append('complete')
            if args.get('annotation_filters') and media_requested:
                index_states.append('media-annotation-filter-unsupported');index_outcomes.append('incomplete');more_flags.append(False)
            if mode in {'semantic','hybrid'}:
                lexical_rows=[];lexical_state=dict(kb=alias,index='skipped',count=0,has_more=False)
                if mode=='hybrid' and local_args['kinds']:
                    lexical_rows,lexical_state=indexed_with_fallback(db,alias,{**local_args,'mode':'auto'},question=len(term.split())>=3)
                    if lexical_state.get('index_cause'):
                        index_causes.append(lexical_state['index_cause'])
                        if lexical_state.get('fallback_reason'):
                            fallback_reasons.append(lexical_state['fallback_reason'])
                    index_states.append(lexical_state.get('index','unavailable'))
                    more_flags.append(lexical_state.get('has_more',False))
                    index_outcomes.append(lexical_state.get('outcome','complete'))
                vector_kinds=local_args['kinds']+(['discovery'] if discovery_requested else [])
                word_rows=lexical_rows+discovery_candidates
                rows,semantic_state=vector_candidates(db,args,term,vector_kinds,per_source,word_rows,source_deadline[0])
                rows=rows+private_rows;discovery_candidates=[]
                semantic_state['kb']=alias
                if semantic_state['outcome']=='complete':
                    index_states.append('ready');index_outcomes.append('complete')
                    more_flags.append(semantic_state['count']>=per_source)
                else:
                    for row in lexical_rows:row['_index']='hybrid-lexical-fallback'
                    # A query that names no mode gets the word search. The state semantic keeps the reason.
                    if args.get('mode'):
                        index_states.append(semantic_state['index']);index_outcomes.append('incomplete')
            elif local_args['kinds']:
                indexed_rows,index_state=indexed_with_fallback(db,alias,local_args) if local_args['kinds'] else ([],dict(index='ready',outcome='complete',has_more=False))
                if index_state.get('index_cause'):
                    index_causes.append(index_state['index_cause'])
                    if index_state.get('fallback_reason'):
                        fallback_reasons.append(index_state['fallback_reason'])
                for row in indexed_rows:
                    row['_index']=index_state.get('index')
                rows.extend(indexed_rows)
                if local_args['kinds']:
                    index_states.append(index_state.get('index','unavailable'))
                    more_flags.append(index_state.get('has_more',False))
                    index_outcomes.append(index_state.get('outcome','complete'))
                rows.extend(private_rows)
            else:
                rows.extend(private_rows)
            rows.extend(discovery_candidates)
            state=dict(kb=alias,index=index_states[0] if len(set(index_states))<=1 and index_states else 'mixed' if index_states else 'ready',
                       outcome='incomplete' if 'incomplete' in index_outcomes or 'timed_out' in index_outcomes else 'complete',
                       has_more=any(more_flags),indexes=index_states)
            if discovery_state is not None:
                state['discovery']=discovery_state
                if discovery_state.get('outcome')=='incomplete' and discovery_state.get('reason'):
                    state['reason']=discovery_state['reason']
            if len(index_causes)==1:
                state['index_cause']=index_causes[0]
            elif index_causes:
                state['index_causes']=index_causes
            if mode in {'semantic','hybrid'}:
                state['semantic']=semantic_state
                if mode=='hybrid':state['lexical']=lexical_state
            if 'bounded-private-scan' in index_states:
                state['reason']='private record content uses a bounded read-only scan'
            if 'private-filter-unsupported' in index_states:
                state['reason']='language and subject filters are unavailable for private records'
            if 'private-annotation-filter-unsupported' in index_states:
                state['reason']='structured annotation filters are unavailable for private records'
            if 'annotation-filter-unsupported' in index_states or 'media-annotation-filter-unsupported' in index_states:
                state['reason']='structured annotation filters apply to fact records'
            if 'private-semantic-unsupported' in index_states:
                state['reason']='private record content does not support semantic retrieval'
            if mode in {'semantic','hybrid'} and semantic_state['index'] in index_states and semantic_state['index']!='ready':
                state['reason']=semantic_state['reason']
            if 'cancelled' in index_states:
                state['reason']='search cancelled'
            if 'deadline-exceeded' in index_states:
                state['reason']='search deadline reached'
            if index_causes:
                causes=', '.join(dict.fromkeys(index_causes))
                state['reason']=f'search index is {causes}; bounded read-only fallback used'
                if fallback_reasons:
                    state['fallback_reason']='; '.join(dict.fromkeys(fallback_reasons))
            state.update(access='local',attempted=True,queried=True,match_count=len(rows), _used_sidecar=alias in used_sidecar)
            state['outcome']='incomplete' if state.get('outcome') in ('incomplete','timed_out') else 'complete_with_results' if rows else 'complete_no_match'
            states.append(state)
            rows.sort(key=lambda row:(row['score'],row['kind'],str(row['id']),row.get('revision') or 0))
            for rank,row in enumerate(rows,1):
                row['_kb']=alias;row['_local_rank']=rank
                candidates.append(row)
        except (OSError,ValueError,KeyError,sqlite3.Error) as exc:
            states.append(dict(kb=alias,access='local',attempted=True,queried=True,match_count=0,
                               outcome='incomplete',index='unavailable',reason=str(exc)))
    # Rank fusion combines source-local BM25 ranks without comparing BM25 magnitudes from different corpora.
    for item in candidates:
        item['_rrf']=1.0/(60+item['_local_rank'])
    candidates.sort(key=lambda r:(-r['_rrf'],r['score'],r['_kb'],r['kind'],str(r['id']),r['revision'] or 0))
    has_more=len(candidates)>offset+page_size or any(s.get('has_more') for s in states)
    page=candidates[offset:offset+page_size]
    known={};matches=[];hydrate_gaps=[]
    for candidate in page:
        key=(candidate['_kb'],candidate['kind'],candidate['id'],candidate.get('revision'))
        try:
            connections=list({id(db):db for db in databases.values()}.values())
            for connection in connections:
                connection.set_progress_handler(lambda:int(stopped()),1000)
            if key[1]=='discovery':
                record=candidate['_discovery_record']
            else:
                record=resolve(key,databases,dispatch,records)
            for connection in connections:
                connection.set_progress_handler(None,0)
            item=shaped(key,record)
            if key[1] != 'discovery' and candidate.get('_index') != 'vector':
                item['bm25']=candidate.get('_bm25', candidate['score'])
            if '_similarity' in candidate:
                item['similarity']=candidate['_similarity']
            item['rank_score']=candidate['_rrf']
            matched_fields=candidate.get('matches',[])
            if isinstance(matched_fields,dict):
                matched_fields=matched_fields.get('fields',[])
            item['match_explanation']={'mode':mode,'matched_fields':matched_fields,
                                       'method':('bounded authorized private scan' if candidate.get('_index')=='bounded-private-scan' else
                                                 'vector similarity' if candidate.get('_index')=='vector' else
                                                 'vector similarity and word search' if '_similarity' in candidate else
                                                 'same-file discovery FTS5' if candidate.get('_index')=='discovery-fts5' else
                                                 'lexical fallback; semantic unavailable' if candidate.get('_index')=='hybrid-lexical-fallback' else
                                                 'exact identifier or alias' if args.get('mode')=='exact' else
                                                 'SQLite FTS5 BM25' if candidate.get('_index')=='ready' else
                                                 'bounded read-only fallback'),
                                       'source_rank':candidate['_local_rank']}
            if key[1]=='discovery' and record.get('added_forms'):
                item['match_explanation']['added_forms']=record['added_forms']
            matches.append(item);known[key]=record
        except ERRORS as exc:
            for connection in locals().get('connections',[]):
                connection.set_progress_handler(None,0)
            hydrate_gaps.append(dict(kb=key[0],kind=key[1],id=key[2],reason=str(exc)))
    resource_sources=[alias for alias,info in catalog.items() if alias in databases and 'get' in info.get('tools',[])]
    if cancel_event is not None and cancel_event.is_set():
        linked,links=[],[dict(outcome='incomplete',reason='search cancelled')]
    elif args.get('detail') == 'references':
        linked, links = [], []
    else:
        linked,links=expand(databases,dispatch,records,resource_sources,known,observe,max_nodes=200,
                            max_edges=500,deadline=deadline,cancel_event=cancel_event)
    complete=not (cancel_event is not None and cancel_event.is_set()) and all(s['outcome'].startswith('complete') for s in states) and not hydrate_gaps and all(
        edge['outcome']=='resolved' for edge in links)
    for state in states:
        action=index_action(state)
        if action:
            state['action']=action
    result=dict(requested=requested,selected=selected,sources=states,matches=matches,linked=linked,links=links,
                skipped=[],outcome='complete' if complete else 'incomplete',
                page=dict(offset=offset,page_size=page_size,has_more=has_more,
                          next_offset=offset+len(page) if has_more else None))
    if hydrate_gaps: result['gaps']=hydrate_gaps
    return result


def interrupted(error):
    return isinstance(error, sqlite3.OperationalError) and str(error) == 'interrupted'


def search_within_limit(databases, catalog, args, dispatch, records, providers, observe, deadline, expired):
    requested = list(args.get('sources', []))
    limited = not requested
    providers = providers or {}
    selected = requested or [*catalog, *providers]
    term = args.get('term','')
    limit_reason = f'time limit of {SEARCH_SECONDS} s reached'
    search_end = time.monotonic() + SEARCH_SECONDS
    remaining = [alias for alias in selected if alias not in PROVIDERS and alias in databases]
    known, matches, states = {}, [], []
    resource_sources = [alias for alias, info in catalog.items() if alias in databases and 'get' in info['tools']]
    for alias in selected:
        if alias in PROVIDERS:
            if args.get('access') == 'live':
                states.append(dict(kb=alias, outcome='unavailable', match_count=0))
                continue
            if observe:
                observe('Local edition lookup', kb=alias)
            state, rows = query_edition(alias, providers.get(alias), term)
            states.append(state)
            if observe:
                observe('Local edition outcome', **state)
            for row in rows:
                matches.append(dict(kb=alias, kind='provider_record', record=row, edition=state['edition']))
            continue
        state = dict(kb=alias,access='local',attempted=True,queried=False,limits={},match_count=0)
        states.append(state)
        info = catalog.get(alias, {})
        if alias not in databases:
            state.update(outcome='unavailable',reason=info.get('error','unknown KB alias'))
            if observe:
                observe('Catalog unavailable', **state)
            continue
        if observe:
            observe('Catalog search', kb=alias)
        if limited:
            now = time.monotonic()
            share = max(0, search_end - now) / max(1, len(remaining))
            limit_reason = f'time limit of {SEARCH_SECONDS} s reached'
            if len(selected) > 1 and share > SOURCE_SECONDS:
                share = SOURCE_SECONDS
                limit_reason = f'time limit of {SOURCE_SECONDS} s for one of several sources reached'
            deadline[0] = now + share
            remaining.remove(alias)
        gaps = []
        for op, kind in TOOLS.items():
            if op not in info['tools']:
                continue
            state['queried'] = True
            try:
                params = dict(kb=alias,term=term)
                if kind=='resource':
                    params['history'] = True
                candidates = dispatch(databases,op,params)['result']
                if kind=='resource' and term:
                    exact = dispatch(databases,op,{**params,'method':'exact'})['result']
                    candidates = list({(row['id'],row['rev']):row for row in candidates+exact}.values())
                for candidate in candidates:
                    key = node(alias,kind,candidate)
                    if kind=='resource':
                        candidate = resolve(key,databases,dispatch,records)
                    matches.append(shaped(key,candidate))
                    state['match_count'] += 1
                    if key not in known:
                        known[key] = candidate
                # Preserve all legacy hits even when an optional projection fails.
                if term and kind != 'private':
                    seen = {node(alias,kind,c) for c in candidates}
                    for ident, rev in partial_candidates(databases[alias],kind,term):
                        key = alias,kind,ident,rev
                        if key in seen:
                            continue
                        try:
                            candidate = resolve(key,databases,dispatch,records)
                        except ERRORS as problem:
                            gaps.append(dict(record_type=kind,reason=limit_reason if interrupted(problem) else str(problem)))
                            continue
                        matches.append(shaped(key,candidate))
                        state['match_count'] += 1
                        if key not in known:
                            known[key] = candidate
            except ERRORS as error:
                gaps.append(dict(record_type=kind,reason=limit_reason if interrupted(error) else str(error)))
        state['outcome'] = 'incomplete' if gaps else 'complete_with_results' if state['match_count'] else 'complete_no_match'
        if gaps:
            state['gaps'] = gaps
        if observe:
            observe('Catalog outcome', **state)
    rank(matches, term)
    if limited:
        deadline[0] = time.monotonic() + LINK_SECONDS
    expanded, links = expand(databases,dispatch,records,resource_sources,known,observe)
    if limited:
        for link in links:
            if link.get('reason') == 'interrupted':
                link['reason'] = f'time limit of {LINK_SECONDS} s reached'
    complete = (all(s['outcome'].startswith('complete') for s in states)
                and all(link['outcome']=='resolved' for link in links))
    return dict(requested=requested, selected=selected, sources=states, matches=matches, linked=expanded, links=links,
                skipped=[], outcome='complete' if complete else 'incomplete')


def expand(databases,dispatch,records,resource_sources,known,observe,max_nodes=None,max_edges=None,deadline=None,cancel_event=None):
    queue, links = deque(known), []
    if observe and queue:
        observe('Follow stored links', origins=len(queue))
    expanded = []
    while queue:
        if (deadline is not None and time.monotonic()>=deadline) or (cancel_event is not None and cancel_event.is_set()):
            links.append(dict(outcome='incomplete',reason='search cancelled' if cancel_event is not None and cancel_event.is_set()
                              else 'interactive request deadline reached'))
            break
        if max_nodes is not None and len(known)>=max_nodes:
            links.append(dict(outcome='incomplete',reason='interactive link expansion limit reached'))
            break
        key = queue.popleft()
        record = known[key]
        connections=list({id(db):db for db in databases.values()}.values())
        if deadline is not None or cancel_event is not None:
            for connection in connections:
                connection.set_progress_handler(lambda:int((deadline is not None and time.monotonic()>=deadline) or
                                                             (cancel_event is not None and cancel_event.is_set())),1000)
        try:
            if key[1]=='private':
                edges = private_targets(key,record,resource_sources,databases)
            else:
                edges = ((relation,target,None) for relation,target in targets(databases[key[0]],key,record))
            for relation,target,error in edges:
                if max_edges is not None and len(links)>=max_edges:
                    links.append(dict(outcome='incomplete',reason='interactive link edge limit reached'))
                    return expanded,links
                link = dict(source=key,relation=relation,target=target)
                links.append(link)
                if error:
                    link.update(outcome='unavailable',reason=error)
                    continue
                try:
                    if target not in known:
                        known[target] = resolve(target,databases,dispatch,records)
                        expanded.append(shaped(target,known[target]))
                        queue.append(target)
                    link['outcome'] = 'resolved'
                except ERRORS as problem:
                    link.update(outcome='unavailable',reason=str(problem))
        except ERRORS as problem:
            links.append(dict(source=key,outcome='incomplete',reason=str(problem)))
        finally:
            if deadline is not None or cancel_event is not None:
                for connection in connections:
                    connection.set_progress_handler(None,0)
    return expanded, links


def open_record(databases,dispatch,records,args,observe):
    alias,kind = args['kb'],args['kind']
    key = alias,kind,args['id'],args.get('rev')
    if observe:
        observe('Exact record lookup',kb=alias)
    row = resolve(key,databases,dispatch,records)
    key = node(alias,kind,row)
    expanded, links = expand(databases,dispatch,records,[],{key:row},observe)
    return dict(requested=[alias],selected=[alias],matches=[shaped(key,row)],linked=expanded,links=links,
                sources=[dict(kb=alias,match_count=1,outcome='complete_with_results')],
                outcome='complete' if all(e['outcome']=='resolved' for e in links) else 'incomplete')


def graph_neighbors(databases, catalog, dispatch, records, args, observe=None):
    """Read one bounded, directed neighborhood without retaining a SQLite transaction."""
    alias, kind, ident = args['kb'], args['kind'], args['id']
    if alias not in catalog or alias not in databases:
        raise ValueError('unknown or unavailable KB alias')
    if kind not in {'statement', 'passage', 'fact', 'resource', 'private','media'}:
        raise ValueError('unsupported graph node kind')
    direction = args.get('direction', 'both')
    if direction not in {'both', 'incoming', 'outgoing'}:
        raise ValueError('direction must be both, incoming or outgoing')
    limit = args.get('limit', 80)
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('limit must be an integer from 1 to 200')
    offset = args.get('offset', 0)
    if type(offset) is not int or not 0 <= offset <= 10000:
        raise ValueError('offset must be an integer from 0 to 10000')
    available={TOOLS[tool] for tool in catalog[alias]['tools'] if tool in TOOLS}
    if 'media_record' in catalog[alias]['tools']:
        available.add('media')
    if kind not in {'private'} and kind not in available:
        raise ValueError('record type unavailable in selected KB')
    key = alias, kind, ident, args.get('rev')
    root = resolve(key, databases, dispatch, records)
    db = databases[alias]
    outgoing, incoming_candidates = [], []
    fetch_limit = offset + limit + 1
    if direction in {'both', 'outgoing'}:
        if kind == 'private':
            resource_sources=[name for name,info in catalog.items() if name in databases and 'get' in info['tools']]
            outgoing.extend((relation,key,target,error) for relation,target,error in
                            islice(private_targets(key,root,resource_sources,databases),fetch_limit))
        else:
            outgoing.extend((relation,key,target,None) for relation,target in
                            islice(targets(db,key,root),fetch_limit))
    if direction in {'both', 'incoming'}:
        tables = {r['name'] for r in db.execute('PRAGMA main.table_list') if r['type'] == 'table'}
        incoming = []
        if kind == 'media':
            incoming.extend((r[0],'statement',None,'media-source-statement') for r in db.execute(
                'SELECT source_statement_id FROM media_reference WHERE media_reference_id=? '
                'AND source_statement_id IS NOT NULL ORDER BY source_statement_id LIMIT ?', (ident,fetch_limit)))
            incoming.extend((r[0],'passage',None,'media-source-passage') for r in db.execute(
                'SELECT passage_id FROM media_reference WHERE media_reference_id=? AND passage_id IS NOT NULL '
                'ORDER BY passage_id LIMIT ?', (ident,fetch_limit)))
        elif kind == 'statement':
            if 'statement_relationship' in tables:
                incoming.extend((r[0], 'statement', None, r[1]) for r in db.execute(
                    'SELECT subject_id,predicate FROM statement_relationship WHERE object_id=? ORDER BY subject_id,predicate LIMIT ?',
                    (ident, fetch_limit)))
            if 'src_source_passage' in tables:
                incoming.extend((r[0], 'passage', None, 'source-statement') for r in db.execute(
                    'SELECT passage_id FROM src_source_passage WHERE statement_id=? ORDER BY passage_id LIMIT ?',
                    (ident, fetch_limit)))
            if 'resource_revision' in tables:
                incoming.extend((r[0], 'resource', r[1], 'source-statement') for r in db.execute(
                    'SELECT resource_id,revision FROM resource_revision WHERE statement_id=? '
                    'ORDER BY resource_id,revision DESC LIMIT ?', (ident, fetch_limit)))
            if 'media_reference' in tables:
                incoming.extend((r[0],'media',None,'media-source-statement') for r in db.execute(
                    'SELECT media_reference_id FROM media_reference WHERE source_statement_id=? ORDER BY media_reference_id LIMIT ?',
                    (ident,fetch_limit)))
        elif kind == 'resource' and 'resource_link' in tables:
            incoming.extend((r[0], 'resource', r[1], r[2]) for r in db.execute(
                'SELECT resource_id,revision,relation FROM resource_link WHERE target_id=? AND target_revision=? '
                    'ORDER BY resource_id,revision LIMIT ?', (ident, key[3], fetch_limit)))
        elif kind == 'passage' and 'kb_fact' in tables:
            incoming.extend((r[0], 'fact', None, 'asserted-passage') for r in db.execute(
                    'SELECT fact_id FROM kb_fact WHERE passage_id=? ORDER BY fact_id LIMIT ?', (ident, fetch_limit)))
        if kind == 'passage' and 'media_reference' in tables:
            incoming.extend((r[0],'media',None,'media-source-passage') for r in db.execute(
                'SELECT media_reference_id FROM media_reference WHERE passage_id=? ORDER BY media_reference_id LIMIT ?',
                (ident,fetch_limit)))
        elif kind == 'fact' and 'kb_fact_premise' in tables:
            incoming.extend((r[0], 'fact', None, 'proof-premise-' + str(r[1])) for r in db.execute(
                'SELECT fact_id,position FROM kb_fact_premise WHERE premise_fact_id=? ORDER BY fact_id,position LIMIT ?',
                (ident, fetch_limit)))
        incoming_candidates.extend((relation, (alias, source_kind, source_id, revision), key, None)
                                   for source_id, source_kind, revision, relation in incoming)
    incoming_candidates.sort(key=lambda item: (item[1], item[0]))
    # Interleave directions so a high-degree outgoing branch cannot starve
    # incoming neighbors from the first page.
    candidates=[]
    for index in range(max(len(outgoing),len(incoming_candidates))):
        if index < len(outgoing): candidates.append(outgoing[index])
        if index < len(incoming_candidates): candidates.append(incoming_candidates[index])
    unique=[];seen_candidates=set()
    for item in candidates:
        edge_key=item[1],item[0],item[2]
        if edge_key not in seen_candidates:
            seen_candidates.add(edge_key);unique.append(item)
    page_candidates=unique[offset:offset+limit]
    has_more=len(unique)>offset+limit
    next_offset=offset+len(page_candidates)
    continuation_available=has_more and next_offset<=10000
    seen_edges, nodes, links = set(), [], []
    for relation, source, target, error in page_candidates:
        edge_key = source, relation, target
        if edge_key in seen_edges:
            continue
        seen_edges.add(edge_key)
        if target == key:
            neighbor = source
        else:
            neighbor = target
        if neighbor == key:
            continue
        link = dict(source=source, relation=relation, target=target,
                    outcome='unavailable' if error else 'resolved')
        links.append(link)
        if error:
            link['reason']=error
            continue
        if any((n['kb'], n['kind'], n['id'], n.get('revision')) == neighbor for n in nodes):
            continue
        try:
            row = resolve(neighbor, databases, dispatch, records)
        except ERRORS as exc:
            link.update(outcome='unavailable', reason=str(exc))
            continue
        nodes.append(shaped(neighbor, row))
    if observe:
        observe('Read graph neighbors', kb=alias, kind=kind, direction=direction, nodes=len(nodes), edges=len(links))
    complete=all(edge['outcome'] == 'resolved' for edge in links) and not has_more
    if has_more and not continuation_available:
        reason='neighbor offset limit reached; remaining records cannot be requested'
    elif has_more:
        reason='more neighbors remain; request the next offset'
    else:
        reason=None
    return dict(root=shaped(key, root), neighbors=nodes, links=links,
                page=dict(offset=offset,limit=limit,next_offset=next_offset if continuation_available else None,
                          has_more=continuation_available),
                outcome='complete' if complete else 'incomplete', **({'reason':reason} if reason else {}))


# Link names of the impact query. A dependent stores a link to the record that it depends on.
# `proof-premise-N` names the premise links of every position N.
IMPACT_EVIDENCE = ('source-statement', 'asserted-passage', 'direct_attestations', 'inferred_support', 'proof-premise-N')
IMPACT_DEFAULT = ('depends_on', 'uses', 'verifies', 'applies_to') + IMPACT_EVIDENCE
IMPACT_NAMES = frozenset(RELATIONS) | set(IMPACT_EVIDENCE) | {'media-source-statement', 'media-source-passage'}
IMPACT_NODES = 200
IMPACT_EDGES = 500
IMPACT_TABLES = {'statement': 'source_statement', 'passage': 'src_source_passage', 'fact': 'kb_fact',
                 'resource': 'resource_revision', 'media': 'media_reference'}


def _impact_relations(db, tables, value):
    """Return the selected link names and the flag for the predicates of statement_relationship."""
    if value is None:
        return sorted(IMPACT_DEFAULT), False
    if type(value) is not list or not value or any(type(item) is not str or not item for item in value):
        raise ValueError('relations must be a nonempty list of link names')
    predicates = set()
    if 'statement_relationship' in tables:
        predicates = {row[0] for row in db.execute('SELECT DISTINCT predicate FROM statement_relationship')}
    unknown = sorted(set(value) - IMPACT_NAMES - predicates)
    if unknown:
        raise ValueError('unknown link names ' + ', '.join(unknown) + '; accepted names: '
                         + ', '.join(sorted(IMPACT_NAMES | predicates)))
    return sorted(set(value)), True


def _incoming(db, tables, key, selected, predicates):
    """Yield (relation, dependent key, confirm) for each stored link of a selected name to key, in a fixed order.

    The SQL reads every selected link with no row limit: the caller counts the links and applies the limits.
    """
    alias, kind, ident, revision = key
    if kind == 'statement':
        if 'source-statement' in selected and 'src_source_passage' in tables:
            yield from (('source-statement', (alias, 'passage', r[0], None), False) for r in db.execute(
                'SELECT passage_id FROM src_source_passage WHERE statement_id=? ORDER BY passage_id', (ident,)))
        if 'source-statement' in selected and 'resource_revision' in tables:
            yield from (('source-statement', (alias, 'resource', r[0], r[1]), False) for r in db.execute(
                'SELECT resource_id,revision FROM resource_revision WHERE statement_id=? ORDER BY resource_id,revision',
                (ident,)))
        if predicates and 'statement_relationship' in tables:
            yield from ((r[1], (alias, 'statement', r[0], None), False) for r in db.execute(
                'SELECT subject_id,predicate FROM statement_relationship WHERE object_id=? '
                'AND predicate IN (SELECT value FROM json_each(?)) ORDER BY subject_id,predicate',
                (ident, json.dumps(list(selected)))))
        if 'media-source-statement' in selected and 'media_reference' in tables:
            yield from (('media-source-statement', (alias, 'media', r[0], None), False) for r in db.execute(
                'SELECT media_reference_id FROM media_reference WHERE source_statement_id=? ORDER BY media_reference_id',
                (ident,)))
    elif kind == 'passage':
        if 'kb_fact' in tables and {'asserted-passage', 'direct_attestations'} & set(selected):
            if 'asserted-passage' in selected:
                for row in db.execute('SELECT fact_id FROM kb_fact WHERE passage_id=? ORDER BY fact_id', (ident,)):
                    yield 'asserted-passage', (alias, 'fact', row[0], None), False
            if 'direct_attestations' in selected:
                from fact_attestations import OCCURRENCE_PREFIX
                params = (ident, ident, len(OCCURRENCE_PREFIX), OCCURRENCE_PREFIX,
                          len(OCCURRENCE_PREFIX), OCCURRENCE_PREFIX)
                for row in db.execute(
                        'SELECT fact_id FROM kb_fact WHERE passage_id=? UNION '
                        'SELECT f.fact_id FROM kb_fact f WHERE f.subject IN ('
                        'SELECT o.object FROM kb_fact o WHERE o.passage_id=? AND substr(o.subject,1,?)=?) '
                        'AND substr(f.subject,1,?)<>? ORDER BY fact_id', params):
                    yield 'direct_attestations', (alias, 'fact', row[0], None), True
        if 'inferred_support' in selected and db.execute(
                "SELECT 1 FROM sqlite_schema WHERE type='view' AND name='fact_source_passage'").fetchone():
            yield from (('inferred_support', (alias, 'fact', r[0], None), True) for r in db.execute(
                'SELECT fact_id FROM fact_source_passage WHERE passage_id=? ORDER BY fact_id', (ident,)))
        if 'media-source-passage' in selected and 'media_reference' in tables:
            yield from (('media-source-passage', (alias, 'media', r[0], None), False) for r in db.execute(
                'SELECT media_reference_id FROM media_reference WHERE passage_id=? ORDER BY media_reference_id',
                (ident,)))
    elif kind == 'resource' and 'resource_link' in tables:
        yield from ((r[2], (alias, 'resource', r[0], r[1]), False) for r in db.execute(
            'SELECT resource_id,revision,relation FROM resource_link WHERE target_id=? AND target_revision=? '
            'AND relation IN (SELECT value FROM json_each(?)) ORDER BY resource_id,revision,relation',
            (ident, revision, json.dumps(list(selected)))))
    elif kind == 'fact' and 'proof-premise-N' in selected and 'kb_fact_premise' in tables:
        yield from ((f'proof-premise-{r[1]}', (alias, 'fact', r[0], None), False) for r in db.execute(
            'SELECT fact_id,position FROM kb_fact_premise WHERE premise_fact_id=? ORDER BY fact_id,position',
            (ident,)))


def _confirmed(relation, record, key):
    """Check that a computed attestation link of record names the passage of key."""
    return any(cite.get('passage_id') == key[2] for cite in record.get(relation, ()))


class _Reader:
    """Read the fields of each dependent that the traversal needs, with one read per record."""

    def __init__(self, databases, dispatch, records, db, tables, today):
        self.today = today
        self.failures = []
        self.databases, self.dispatch, self.records, self.db, self.tables = databases, dispatch, records, db, tables
        self.full, self.marks = {}, {}
        columns = {r[1] for r in db.execute('PRAGMA table_info(kb_fact)')} if 'kb_fact' in tables else set()
        self.status = 'annotations' if 'annotations' in columns else 'NULL'
        self.derived = {'kb_fact_trace', 'kb_fact_premise'} <= tables
        self.proof = ProofReader(db) if 'kb_fact' in tables else None

    def record(self, key):
        if key not in self.full:
            self.full[key] = resolve(key, self.databases, self.dispatch, self.records)
        return self.full[key]

    def fields(self, key):
        """Return origin, verification status and end of validity. A fact needs no full record read."""
        if key[1] != 'fact':
            record = self.record(key)
            return dict(origin=record.get('origin'),
                        verification_status=(record.get('annotations') or {}).get('verification_status'),
                        end=_validity_end(key[1], record))
        rows = self.db.execute(f'SELECT origin,valid_until,{self.status} FROM kb_fact WHERE fact_id=?',
                               (key[2],)).fetchall()
        if len(rows) != 1:
            raise ValueError('exact fact identity unavailable or ambiguous')
        from annotation_schema import public_annotations
        annotations = public_annotations(rows[0][2]) or {}
        return dict(origin=rows[0][0], verification_status=annotations.get('verification_status'), end=rows[0][1])

    def confirmed(self, relation, source, target, fields):
        if relation == 'inferred_support':
            if fields['origin'] != 'derived' and not (self.proof.available and self.db.execute(
                    'SELECT 1 FROM kb_fact_trace WHERE fact_id=?', (source[2],)).fetchone()):
                return False
            return not self.proof.available or target[2] in self.proof.support(source[2])
        # Rejecting an attestation must not retain an unbounded set of candidates.
        record = resolve(source, self.databases, self.dispatch, self.records)
        return _confirmed(relation, record, target)

    def incomplete(self, key):
        """Return the marks of the known unknowns of one record, with the name of the missing part."""
        if key in self.marks:
            return self.marks[key]
        alias, kind, ident, _ = key
        try:
            marks = self.read_marks(kind, ident)
        except ERRORS as error:
            marks = [dict(missing='completeness check', reason=str(error)[:512])]
            self.failures.append(key)
        self.marks[key] = marks
        return marks

    def read_marks(self, kind, ident):
        marks = []
        if 'kb_vocabulary_gap' in self.tables and kind in IMPACT_TABLES:
            marks += [dict(missing=r[0], case_text=r[1]) for r in self.db.execute(
                'SELECT case_id,case_text FROM kb_vocabulary_gap WHERE record_table=? AND record_id=? ORDER BY case_id',
                (IMPACT_TABLES[kind], ident))]
        if kind == 'fact' and not self.derived:
            raise ValueError('fact trace or premise table unavailable')
        if kind == 'fact':
            marks += [dict(missing='definition', premise_fact_id=r[0], entity_id=r[1], meaning_id=r[2], mark=r[3],
                           case_id=r[4]) for r in self.db.execute(DERIVED_MARKS, (ident, self.today))]
        return marks


def _further(reader, target, selected, predicates, visited):
    """Check for one dependent of target outside the visited records."""
    for relation, source, confirm in _incoming(reader.db, reader.tables, target, selected, predicates):
        if source in visited:
            continue
        try:
            if not confirm or reader.confirmed(relation, source, target, reader.fields(source)):
                return True
        except ERRORS:
            return True
    return False


def _validity_end(kind, record):
    if kind == 'fact':
        return record.get('valid_until')
    if kind == 'resource':
        return (record.get('dates') or {}).get('applicable_until')
    return None


def impact_kinds(info):
    if 'error' in info:
        return []
    tools = info.get('tools', ())
    kinds = {TOOLS[tool] for tool in tools if tool in TOOLS} & IMPACT_TABLES.keys()
    if 'media_record' in tools:
        kinds.add('media')
    return sorted(kinds)


@contextmanager
def _as_of_date(db, day):
    """The view fact_source_passage calls as_of_date(). Register it with the date of the request on a connection
    without it, and remove it at the end. After the removal, a call of the function raises OperationalError."""
    try:
        db.execute('SELECT as_of_date()')
    except sqlite3.OperationalError:
        pass  # No function: never registered, or removed by an earlier request.
    else:
        yield
        return
    db.create_function('as_of_date', 0, lambda: day, deterministic=True)
    try:
        yield
    finally:
        db.create_function('as_of_date', 0, None)


def impact(databases, catalog, dispatch, records, args, observe=None, *, max_nodes=IMPACT_NODES,
           max_edges=IMPACT_EDGES, today=None, wrap=None):
    """List the records that depend on one record through stored links, level by level, read-only."""
    from datetime import date

    from mcp_catalog import CATALOG_TOOLS
    from resource_mcp import validate_arguments
    validate_arguments('impact', args, CATALOG_TOOLS)
    alias, kind, ident = args['kb'], args['kind'], args['id']
    if alias not in catalog or alias not in databases:
        raise ValueError('unknown or unavailable KB alias')
    if kind == 'private':
        raise ValueError('impact reads no private record; use the command private-impact')
    if kind not in IMPACT_TABLES:
        raise ValueError('kind must be one of ' + ', '.join(sorted(IMPACT_TABLES)))
    available = impact_kinds(catalog[alias])
    if 'rev' in args and (kind != 'resource' or type(args['rev']) is not int or args['rev'] < 1):
        raise ValueError('rev requires a resource and a positive integer revision')
    if kind not in available:
        raise ValueError('record type unavailable in selected KB')
    depth = args.get('depth')
    if depth is not None and (type(depth) is not int or depth < 1):
        raise ValueError('depth must be a positive integer')
    compact = args.get('detail') == 'references'
    maximum = REFERENCE_LIMIT if compact else IMPACT_NODES
    limit = args.get('limit', REFERENCE_DEFAULT if compact else 80)
    if type(limit) is not int or not 1 <= limit <= maximum:
        raise ValueError(f'limit must be an integer from 1 to {maximum}')
    if compact and kind == 'resource' and 'rev' not in args:
        raise ValueError('compact resource impact requires the exact root revision')
    if compact:
        args = dict(args, limit=limit)
    offset = args.get('offset', 0)
    if type(offset) is not int or not 0 <= offset <= IMPACT_NODES:
        raise ValueError(f'offset must be an integer from 0 to {IMPACT_NODES}')
    db = databases[alias]
    before, _ = catalog_revision(db, catalog[alias])
    if before is None and db.execute('PRAGMA database_list').fetchone()[2]:
        raise ValueError('database revision unavailable, restart impact')
    tables = {r['name'] for r in db.execute('PRAGMA main.table_list') if r['type'] == 'table'}
    selected, predicates = _impact_relations(db, tables, args.get('relations'))
    today = today or (date.fromisoformat(args['as_of']).isoformat() if 'as_of' in args else date.today().isoformat())
    with _as_of_date(db, today):
        result = _impact_levels(databases, dispatch, records, db, tables, args, selected, predicates, depth, limit,
                                offset, max_nodes, max_edges, today, observe)
    if before != catalog_revision(db, catalog[alias])[0]:
        raise ValueError('database changed, restart impact')
    if compact:
        versions = {alias: before}
        rows = [reference_row(row, versions) for row in result['dependents']]
        result.update(detail='references', root=reference_row(result['root'], versions), dependents=[])
        return compact_page(result, rows, 'dependents', wire_limit=SEARCH_WIRE_LIMIT,
                            offset_limit=IMPACT_NODES, diagnostic_tool='impact', wrap=wrap)
    return result


def _impact_levels(databases, dispatch, records, db, tables, args, selected, predicates, depth, limit, offset,
                   max_nodes, max_edges, today, observe):
    alias, kind, ident = args['kb'], args['kind'], args['id']
    reader = _Reader(databases, dispatch, records, db, tables, today)
    root_record = resolve((alias, kind, ident, args.get('rev')), databases, dispatch, records)
    root = node(alias, kind, root_record)
    visited = {root: []}
    dependents, unavailable, reasons = [], [], []
    edges = 0
    level, current = 0, [root]
    stop = False
    while current and not stop:
        if depth is not None and level == depth:
            if any(_further(reader, item, selected, predicates, visited) for item in current):
                reasons.append('depth limit')
            break
        level += 1
        following = []
        for target in current:
            if stop:
                break
            for relation, source, confirm in _incoming(db, tables, target, selected, predicates):
                if source == target:
                    continue
                # A computed attestation link counts only after the fact record confirms it.
                try:
                    fields = reader.fields(source)
                    if confirm and not reader.confirmed(relation, source, target, fields):
                        continue
                except ERRORS as problem:
                    if source not in visited and len(unavailable) < max_edges:
                        unavailable.append(dict(source=source, relation=relation, target=target, reason=str(problem)))
                    continue
                if edges >= max_edges:
                    reasons.append(f'edge limit of {max_edges} reached')
                    stop = True
                    break
                edges += 1
                if source in visited:
                    continue
                if len(dependents) >= max_nodes:
                    reasons.append(f'node limit of {max_nodes} reached')
                    stop = True
                    break
                link = dict(source=source, relation=relation, target=target)
                for name in ('origin', 'verification_status'):
                    if fields[name] is not None:
                        link[name] = fields[name]
                visited[source] = visited[target] + [link]
                dependents.append((source, level, fields['end']))
                following.append(source)
        current = following
    page = []
    for source, level, end in dependents[offset:offset + limit]:
        path = visited[source]
        try:
            entry = dict(shaped(source, reader.record(source)), depth=level, path=path)
        except ERRORS as problem:
            unavailable.append(dict(source=source, relation=path[-1]['relation'], target=path[-1]['target'],
                                    reason=str(problem)))
            entry = dict(kb=source[0], kind=source[1], id=source[2], revision=source[3], record=None, depth=level,
                         path=path)
        marks = reader.incomplete(source)
        if marks:
            entry['incomplete'] = marks
        on_path = [dict(kb=step['target'][0], kind=step['target'][1], id=step['target'][2],
                        revision=step['target'][3], incomplete=reader.incomplete(step['target'])) for step in path]
        on_path = [item for item in on_path if item['incomplete']]
        if on_path:
            entry['path_incomplete'] = on_path
        if end and (str(end)[:10] < today or (source[1] == 'fact' and str(end)[:10] == today)):
            entry['valid_until_passed'] = end
        page.append(entry)
    if unavailable:
        reasons.append('unavailable dependent records')
    more = len(dependents) > offset + limit
    if more:
        reasons.append('more dependents remain; request the next offset')
    root_entry = shaped(root, root_record)
    root_marks = reader.incomplete(root)
    if root_marks:
        root_entry['incomplete'] = root_marks
    if reader.failures:
        reasons.append('completeness check failed')
    request = {k:v for k,v in args.items() if k not in ('snapshot', 'offset')}
    if kind == 'resource':
        request['rev'] = root[3]
    revision, _ = catalog_revision(db, {})
    if revision is None:
        revision = _token([(key, visited[key]) for key in visited])
    snapshot = _token([revision, request, today, max_nodes, max_edges])
    if (offset or 'snapshot' in args) and args.get('snapshot') != snapshot:
        raise ValueError('missing or stale impact snapshot, restart at offset 0 without snapshot')
    scope = {'resource': sorted(set(selected) & set(RELATIONS)),
             'statement': sorted(set(selected) & {'source-statement', 'media-source-statement'}),
             'passage': sorted(set(selected) & {'asserted-passage', 'direct_attestations', 'inferred_support',
                                                'media-source-passage'}),
             'fact': sorted(set(selected) & {'proof-premise-N'}), 'media': []}
    if 'media_reference' not in tables and {'media-source-passage', 'media-source-statement'} & set(selected):
        reasons.append('media_reference unavailable')
        for record_kind in ('statement', 'passage'):
            scope[record_kind] = [item for item in scope[record_kind] if not item.startswith('media-source-')]
    if predicates and 'statement_relationship' in tables:
        names = db.execute('SELECT DISTINCT predicate FROM statement_relationship '
                           'WHERE predicate IN (SELECT value FROM json_each(?))', (json.dumps(selected),))
        scope['statement'] = sorted(set(scope['statement']) | {row[0] for row in names})
    if observe:
        observe('Read impact', kb=alias, kind=kind, dependents=len(dependents), edges=edges)
    return dict(root=root_entry, request=request, scope=scope, as_of=today,
                total_complete=not any(not r.startswith('more dependents') for r in reasons), relations=selected, statement_predicates=predicates, depth=depth,
                limits=dict(nodes=max_nodes, edges=max_edges), dependents=page, unavailable=unavailable,
                total=len(dependents), page=dict(offset=offset, limit=limit, snapshot=snapshot,
                                                 next_offset=offset + len(page) if more else None, has_more=more),
                outcome='incomplete' if reasons else 'complete', reasons=list(dict.fromkeys(reasons)))


def random_graph_start(databases, catalog, dispatch, records, args):
    """Select one random catalog record with optional source, type and subject filters."""
    sources = args.get('sources') or [alias for alias in catalog if alias in databases]
    kinds = args.get('kinds') or ['statement', 'passage', 'fact', 'resource']
    if not sources or any(alias not in catalog or alias not in databases for alias in sources):
        raise ValueError('sources must name available local catalogs')
    if any(kind not in {'statement', 'passage', 'fact', 'resource'} for kind in kinds):
        raise ValueError('unsupported random graph node kind')
    subject = args.get('subject')
    if subject is not None and (not subject.strip() or len(subject) > 256):
        raise ValueError('subject must contain 1 to 256 characters')
    candidates = []
    for alias in sources:
        db = databases[alias]
        tables = {r['name'] for r in db.execute('PRAGMA main.table_list') if r['type'] == 'table'}
        for kind in kinds:
            if kind == 'statement' and 'statements' in catalog[alias]['tools']:
                sql = 'SELECT t.statement_id,NULL FROM source_statement t'
                where = ''
                params = []
                if subject is not None:
                    if 'statement_subject' not in tables:
                        continue
                    where = ' WHERE EXISTS (SELECT 1 FROM statement_subject ss WHERE ss.statement_id=t.statement_id AND ss.subject_id=?)'
                    params.append(subject)
                row = db.execute(sql + where + ' ORDER BY random() LIMIT 1', params).fetchone()
            elif kind == 'passage' and 'passages' in catalog[alias]['tools']:
                sql = 'SELECT p.passage_id,NULL FROM src_source_passage p'
                where = ''
                params = []
                if subject is not None:
                    if 'statement_subject' not in tables:
                        continue
                    where = ' JOIN statement_subject ss ON ss.statement_id=p.statement_id WHERE ss.subject_id=?'
                    params.append(subject)
                row = db.execute(sql + where + ' ORDER BY random() LIMIT 1', params).fetchone()
            elif kind == 'fact' and 'facts' in catalog[alias]['tools']:
                row = db.execute('SELECT fact_id,NULL FROM kb_fact WHERE subject=? ORDER BY random() LIMIT 1', (subject,)).fetchone() if subject is not None else db.execute(
                    'SELECT fact_id,NULL FROM kb_fact ORDER BY random() LIMIT 1').fetchone()
            elif kind == 'resource' and 'get' in catalog[alias]['tools']:
                sql = 'SELECT r.resource_id,r.revision FROM resource_revision r'
                where = ''
                params = []
                if subject is not None:
                    if 'statement_subject' not in tables:
                        continue
                    where = ' JOIN statement_subject ss ON ss.statement_id=r.statement_id WHERE ss.subject_id=?'
                    params.append(subject)
                row = db.execute(sql + where + ' ORDER BY random() LIMIT 1', params).fetchone()
            else:
                continue
            if row is not None:
                candidates.append((alias, kind, row[0], row[1]))
    if not candidates:
        return dict(outcome='complete_no_match', selected=None)
    key = secrets.choice(candidates)
    record = resolve(key, databases, dispatch, records)
    return dict(outcome='complete_with_results', selected=shaped(key, record))

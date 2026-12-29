"""Search selected local catalogs and follow exact stored links in one request."""
from array import array
from base64 import b64decode
from collections import OrderedDict, deque
from contextlib import closing, contextmanager, nullcontext, suppress
from decimal import Decimal
from fractions import Fraction
from collections import namedtuple
from functools import partial
from heapq import heappop, heappush
from itertools import islice
import json
import hashlib
import math
from pathlib import Path
import sqlite3
import sys
import threading
import time
import re
import secrets
import shlex
import unicodedata

from catalog_ranking import (StorePair, UNSPACED_SCRIPT, annotation_texts, asked, explain, joined_points, rank, unit_spellings)
import excerpts
from external_sources import PROVIDERS, query_edition
from file_cache import file_value, ordered_rows
from reasoning import DERIVED_MARKS, ProofReader
from resource_store import RELATIONS
from search_index import LANGUAGE_TAG, WORD, _cache_path, _normalize, language_condition, register_normalized
import search_index
import search_recovery
from settings import count_limit

ERRORS = (OSError, ValueError, KeyError, sqlite3.Error)
TOOLS = {'statements':'statement','passages':'passage','facts':'fact','discover':'resource','private_records':'private'}
ID = {'statement':'statement_id','passage':'passage_id','fact':'fact_id','resource':'id','private':'record_id',
      'media':'media_reference_id'}
# A search_kbs call has SEARCH_SECONDS for the source search, or the seconds of its argument time_limit. When the call
# selects several sources, each one gets SOURCE_SECONDS, so that one source without a search index leaves time for the
# others. The records and the links of the page then get LINK_SECONDS. A call with a source list and without page_size,
# and a call with time_limit 0, have no limit.
SEARCH_SECONDS = 30
SOURCE_SECONDS = 6
LINK_SECONDS = 10
# Links in one reply of a search with pages. link_page.next_offset leads to the next links.
LINK_PAGE = 200


def node(alias, kind, record):
    revision = record['rev'] if kind=='resource' else record.get('revision') if kind=='private' else None
    return alias,kind,record[ID[kind]],revision


def shaped(key, record):
    return dict(kb=key[0],kind=key[1],id=key[2],revision=key[3],record=record)


def _tables(db):
    return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}


def facts_of_passage(db, tables, passage):
    """The IDs of the facts that a passage states: the passage of kb_fact, or a further active passage of src_fact_passage."""
    further = (" UNION SELECT fact_id FROM src_fact_passage WHERE passage_id=?1 AND status='active'"
               if 'src_fact_passage' in tables else '')
    return db.execute(f'SELECT fact_id FROM kb_fact WHERE passage_id=?1{further} ORDER BY fact_id', (passage,))


def targets(db, key, record):
    alias, kind, identifier, revision = key
    if kind=='resource':
        yield 'source-statement',(alias,'statement',record['source'],None)
        for link in record['links']:
            yield link['relation'],(alias,'resource',link['target'],link['rev'])
    elif kind=='fact':
        if record.get('passage_id'):
            yield 'asserted-passage',(alias,'passage',record['passage_id'],None)
        if 'src_fact_passage' in _tables(db):
            for passage, in db.execute("SELECT DISTINCT passage_id FROM src_fact_passage WHERE fact_id=? AND status='active' "
                                       'AND passage_id IS NOT ? ORDER BY passage_id',(identifier,record.get('passage_id'))):
                yield 'asserted-passage',(alias,'passage',passage,None)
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


def file_token(path, expected=None):
    """The revision that the catalogue gives for a file and its write-ahead log. expected is the known device and inode."""
    source = _file_revision(path, expected)
    try:
        wal = _file_revision(Path(str(path) + '-wal'))
    except FileNotFoundError:
        wal = None
    return _token([source, wal])


def catalog_revision(db, info, *, cache=False):
    """Fingerprint file metadata and the WAL, without opening a persistent read transaction. A server collection has the token of its revision."""
    if hasattr(db, 'token'):
        return db.token, None
    try:
        filename = db.execute('PRAGMA database_list').fetchone()[2]
        if not filename:
            return None, None
        path = Path(filename)
        revision = file_token(path, info.get('_identity'))
    except (OSError, sqlite3.Error):
        return None, None
    identity = None
    if cache:
        from search_index import INDEX_VERSION, _cache_path
        try:
            identity = _token([INDEX_VERSION, _file_revision(_cache_path(path))])
        except OSError:
            pass
    return revision, identity


SNAPSHOT_MISMATCH = 'search snapshot mismatch or unavailable, restart at offset 0 without snapshot'


def _page_receipt(result, databases, catalog, args, before):
    query = {key: value for key, value in args.items() if not key.startswith('_') and key not in (
        'snapshot', 'offset', 'link_offset', 'related_offset', 'recovery_offset')}
    versions = []
    stable = True
    for state in result['sources']:
        alias = state['kb']
        revision, identity = before.get(alias, (None, None))
        indexed = state.pop('_used_sidecar', False)
        # A mode that a record type does not support gives the same reply again. A time limit does not.
        # A page over two stores continues with the file while the server is away. Its return changes the snapshot (kb/parallel_read.py).
        away = alias in (args.get('_pairs') or {}).values() and alias not in databases
        stable = (state.pop('_repeatable', False) or away) and stable
        info = catalog.get(alias, {})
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
        if revision is None and not away or (indexed and identity is None):
            stable = False
        version = (alias, revision, state['cache_identity'], state.get('indexes'), state.get('index_cause'),
                   *([state['corrected'].get('searched')] if state.get('corrected') else []),
                   *([['common words', *(row['word'] for row in state['common_words'])]] if state.get('common_words') else []),
                   *([info['_copy'].identity()] if info.get('_copy') else []))
        semantic = state.get('semantic')
        # A page of the joined search continues only with the same vectors.
        used = [semantic, *state.get('further_vectors', ())] if semantic is not None else []
        versions.append((*version, *([row.get(key) for key in ('index', 'model', 'size', 'full_size', 'source', *(
            ['weight'] if number else []))] for number, row in enumerate(used))))
    term = query.get('term')
    # The order of these requests depends on the source text, so a page of an earlier order does not continue.
    order = [MATCH_ORDER, *([EXACT_ORDER] if isinstance(term, str) and exact_first(term) else [])]
    asked_for = {key: value for key, value in query.items() if key not in ('reply_bytes', 'excerpt_size', 'time_limit', 'related_limit', 'recovery_limit')}
    snapshot = _token([asked_for, versions, *order]) if stable and versions else None
    if 'snapshot' in args and (not snapshot or args['snapshot'] != snapshot):
        raise ValueError(SNAPSHOT_MISMATCH)
    result['page']['snapshot'] = snapshot
    if args.get('offset'):
        result['page'].update(order='checked') if 'snapshot' in args else result['page'].update(
            order='not checked', order_reason='The request has an offset and no snapshot. A change of a source after the '
                                              'earlier page can repeat or leave out a match.')
    result['query'] = {**query, 'offset': result['page']['offset']}
    if args.get('link_offset'):
        result['query']['link_offset'] = args['link_offset']
    if args.get('related_offset'):
        result['query']['related_offset'] = args['related_offset']
    if args.get('recovery_offset'):
        result['query']['recovery_offset'] = args['recovery_offset']
    return result


# Default counts and sizes of a reply. A caller can ask for any other value, and 0 gives everything.
SEARCH_DEFAULT = 1_000          # matches of a full reply
REFERENCE_DEFAULT = 100         # matches of a compact reply
INVENTORY_DEFAULT = 80          # aliases of a compact inventory
SEARCH_WIRE_LIMIT = 163_840     # bytes of a compact reply
INVENTORY_WIRE_LIMIT = 81_920
# A serialized reference has more bytes than this in the two representations of a reply.
SMALLEST_REFERENCE = 300
EXACT_REFERENCE_TOOLS = {
    'resource': 'get', 'statement': 'statement_source', 'passage': 'passage_source',
    'media': 'media_record', 'discovery': 'discovery_record', 'private': 'private_record_exact',
    'fact': 'fact_record', 'rule': 'passage_source',
}
REFERENCE_FIELDS = (
    'title', 'goal', 'scope', 'locator', 'edition_id', 'source_id', 'document_id',
    'statement_id', 'passage_id', 'status', 'valid_from', 'valid_until', 'span_sha256',
    'missing_definitions', 'language', 'source_revision', 'publication_date', 'page_number', 'source_kind',
    'other_source_ids', 'page_role', 'page_role_missing', 'replaced_by_editions',
)
SOURCE_STATE_FIELDS = (
    'kb', 'outcome', 'availability', 'access', 'attempted', 'queried', 'match_count', 'count',
    'has_more', 'index', 'indexes', 'index_cause', 'changed_records', 'revision', 'cache_identity', 'action',
    'words', 'subject_words_omitted', 'common_words', 'count_is_minimum', 'language_unknown', 'rules', 'vectors', 'reason', 'fallback_reason', 'corrected',
    'filters_not_applied', 'kinds_not_supported', 'absent_fields', 'copy', 'subset', 'cause',
)
ALIAS = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}')


def compact_search_sources(args):
    aliases, parts = args.get('sources'), set((args.get('_pairs') or {}).values())      # the server parts of kb/parallel_read.py
    if (type(aliases) is not list or not aliases
            or any(not isinstance(alias, str) or not ALIAS.fullmatch(alias) and alias not in parts for alias in aliases)
            or len(aliases) != len(set(aliases))):
        return None
    if args.get('access', 'local') != 'local' or args.get('public_query') or args.get('dbpedia_resource'):
        return None
    return aliases


PROVIDER_ARGUMENTS = ('access', 'public_query', 'dbpedia_resource')


def compact_scope_reason(args):
    """The causes for which compact_search_sources gives no source list."""
    aliases, causes = args.get('sources'), []
    if not aliases:
        causes.append('detail references searches the named sources only, and this call names none; detail full searches '
                      'every alias without a list')
    elif not isinstance(aliases, list):
        causes.append('sources must be a list of aliases')
    else:
        invalid = [alias for alias in aliases if not isinstance(alias, str) or not ALIAS.fullmatch(alias)]
        repeated = [alias for alias in dict.fromkeys(map(str, aliases)) if aliases.count(alias) > 1]
        if invalid:
            causes.append('sources holds a text that is no alias: ' + ', '.join(map(str, invalid)))
        if repeated:
            causes.append('sources names an alias more than one time: ' + ', '.join(repeated))
    if args.get('access', 'local') != 'local' or args.get('public_query') or args.get('dbpedia_resource'):
        causes.append('detail references asks no external provider; a call with detail full and '
                      + ', '.join(name for name in PROVIDER_ARGUMENTS if args.get(name)) + ' asks it')
    return '; '.join(causes)


def compact_search_scope_gap(args, names):
    """The reply to a compact search without an exact list of local sources. names holds each alias of the catalog.

    The reply opens no database: a compact call reads only the sources that its caller names. A reply above the size limit
    shows the first aliases, aliases_total counts all of them, and next_lookup lists them. next_call then searches the first
    aliases only, and reason states this."""
    from resource_mcp import result_bytes

    whole, wire_limit = _scope_gap(args, list(names)), reply_bytes(args, SEARCH_WIRE_LIMIT)
    if wire_limit is None or result_bytes(whole) <= wire_limit:
        return whole
    low, high = 0, max(len(whole['aliases']), len(whole['next_call']['arguments']['sources'])) - 1
    while low < high:
        middle = (low + high + 1) // 2
        low, high = (middle, high) if result_bytes(_scope_gap_part(whole, middle)) <= wire_limit else (low, middle - 1)
    part = _scope_gap_part(whole, low)
    if low < 1 or result_bytes(part) > wire_limit:
        # The text of the request alone fills the reply, so the reply repeats no part of it.
        part = _scope_gap_part(whole, 0)
        part.pop('next_call')
        part.update(reason=(
            'the source list of the request is absent or invalid, and the size limit of this reply leaves no place for the '
            'cause and the next call. The argument reply_bytes gives the limit, and reply_bytes 0 sets no limit'))
    return part


def _scope_gap_part(whole, count):
    """The reply of _scope_gap with the first aliases only."""
    searched, call = whole['next_call']['arguments']['sources'], whole['next_call']
    return dict(whole, aliases=whole['aliases'][:count], aliases_total=len(whole['aliases']),
                reason=whole['reason'] + (
                    f". The size limit of this reply leaves place for {min(count, len(whole['aliases']))} of {len(whole['aliases'])} aliases, "
                    f'and next_call searches {min(count, len(searched))} of {len(searched)}. next_lookup lists every alias, and '
                    'reply_bytes 0 sets no limit'),
                next_call=dict(call, arguments=dict(call['arguments'], sources=searched[:count])),
                next_lookup=dict(tool='list_kbs', arguments=dict(detail='references')))


def _scope_gap(args, names):
    aliases = args.get('sources')
    exact = list(dict.fromkeys(alias for alias in aliases if isinstance(alias, str) and ALIAS.fullmatch(alias))
                 ) if isinstance(aliases, list) else []
    following = dict(diagnostic='explicit-local-alias-selection-required',
                     reason=compact_scope_reason(args), aliases=list(names),
                     next_call=dict(tool='search_kbs', arguments={
                         **{name: value for name, value in args.items()
                            if name not in PROVIDER_ARGUMENTS and not name.startswith('_')}, 'sources': exact or list(names)}),
                     next_lookup=dict(tool='list_kbs', arguments=dict(detail='references', aliases=exact)))
    return dict(detail='references', outcome='incomplete', sources=[], matches=[], selected=[],
                requested_count=len(aliases) if isinstance(aliases, list) else 0, **following,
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
    if kind == 'rule':
        metadata.update((name, record[name]) for name in ('condition', 'action', 'source') if record.get(name) is not None)
    if metadata:
        reference['metadata'] = metadata
    if versions is not None:
        reference['source_revision'] = versions.get(hit['kb'])
    for name in ('store', 'result', 'columns', 'versions', 'source_passages', 'record_sha256', 'record_state', 'bm25', 'rank_score', 'match_explanation', 'depth', 'path', 'incomplete',
                 'path_incomplete', 'valid_until_passed', 'valid_from', 'valid_until'):
        if name in hit:
            reference[name] = hit[name]
    if kind == 'rule' and not record.get('passage_id'):
        return reference        # The reference holds the complete rule, and the rule names no passage.
    tool = EXACT_REFERENCE_TOOLS[kind]
    arguments = dict(kb=hit['kb'], id=record['passage_id'] if kind == 'rule' else hit['id'])
    if kind == 'discovery':
        arguments = dict(kb=hit['kb'], source_id=record.get('source_id') or hit['id'])
        if metadata.get('edition_id'):
            arguments['edition_id'] = metadata['edition_id']
        if type(metadata.get('page_number')) is int and metadata['page_number'] > 0:
            arguments['page'] = metadata['page_number']
        arguments.update(record_id=hit['id'])
    if kind in {'resource', 'private'} and hit['revision'] is not None:
        arguments['rev' if kind == 'resource' else 'revision'] = hit['revision']
    if reference.get('source_revision'):
        arguments['source_revision'] = reference['source_revision']
    reference['expand'] = dict(tool=tool, arguments=arguments)
    return reference


def reference_state(state):
    row = {name: state[name] for name in SOURCE_STATE_FIELDS if name in state}
    if state.get('semantic'):
        row['semantic'] = state['semantic']['index']
    if 'further_vectors' in state:
        row['further_vectors'] = [{name: item[name] for name in ('model', 'index', 'reason') if name in item}
                                  for item in state['further_vectors']]
    return row


def shown_dates(result, rows):
    """Take the validity of the complete page out of a result. Return the function for the validity of its shown references."""
    from rule_search import dated_fields
    if not [result.pop(name) for name in ('validity', 'dated', 'dated_text') if name in result]:
        return None
    records = [{'id': row['id'], **{name: row.get(name) or row.get('metadata', {}).get(name)
                                    for name in ('valid_from', 'valid_until')}} for row in rows]
    return lambda count: dated_fields(records[:count])


def compact_page(base, rows, key, *, wire_limit, diagnostic_tool=None, wrap=None, dates=None):
    """Emit the longest entire prefix permitted by the final serialized tool result.

    dates gives the fields about the validity dates of the first references, for a reply that shows this number of them."""
    from resource_mcp import result_bytes

    def measured(value):
        return result_bytes(wrap(value) if wrap else value)

    search = diagnostic_tool == 'search_kbs'
    offsets = base.get('_match_offsets')
    if offsets is not None:
        base = {name: value for name, value in base.items() if name != '_match_offsets'}
    prior = base['page']
    offset = prior['offset']

    def reply(count):
        trimmed = count < len(rows)
        more = trimmed or prior.get('has_more', False)
        following = offset + count if count and more else None
        if search and not trimmed:
            following = prior.get('next_offset') if more else None
        elif offsets is not None and count and more:
            following = offsets[count - 1] + 1
        page = dict(prior, has_more=more, next_offset=following)
        continuation_gap = search and more and (not prior.get('snapshot') or following is None or following <= offset)
        if continuation_gap:
            page.update(continuation='unavailable', reason='restart at offset 0 with the same query after resolving the source or page gap')
        status = {'outcome': 'incomplete'} if continuation_gap else {}
        return dict(base, **(dates(count) if dates else {}), **{key: rows[:count]},
                    page=page) | status

    def fits(count):
        return wire_limit is None or measured(reply(count)) <= wire_limit

    if fits(len(rows)):
        return reply(len(rows))
    # The size grows with the count, so halving finds the longest prefix.
    least, most = 0, len(rows)
    while most - least > 1:
        middle = (least + most) // 2
        least, most = (middle, most) if fits(middle) else (least, middle)
    if least:
        return reply(least)
    item = rows[0] if rows else {}
    if measured(dict(base, **{key: []})) > wire_limit and base.get('root'):
        item = base['root']
    lookup = item.get('expand') or dict(tool=diagnostic_tool, arguments={})
    locator = {name: item[name] for name in ('kb', 'kind', 'id', 'revision') if name in item}
    diagnostic = dict(detail='references', outcome='incomplete', diagnostic='reference-envelope-limit',
                      blocked_reference=locator, next_lookup=lookup, **{key: []},
                      page=dict(prior, has_more=False, next_offset=None, snapshot=None))
    if rows and prior.get('snapshot') and (len(rows) > 1 or prior.get('has_more')):
        # The blocked reference has its own lookup. The page continues with the reference after it.
        following = offsets[0] + 1 if offsets is not None else offset + 1
        diagnostic['page'] = dict(prior, has_more=True, next_offset=following)
    if search and not prior.get('snapshot') and (len(rows) > 1 or prior.get('has_more')):
        diagnostic['page'].update(has_more=True, continuation='unavailable')
    if measured(diagnostic) <= wire_limit:
        return diagnostic
    if search:
        # A caller cannot skip the blocked rank when the reply could not carry its exact lookup.
        diagnostic['page'].update(next_offset=None, continuation='unavailable')
    diagnostic.update(blocked_reference={'identity_sha256': _token(locator)},
                      next_lookup=dict(tool=diagnostic_tool, action=('retry the same page with a larger reply_bytes'
                                       if search else 'narrow query or use the known exact identity')))
    return diagnostic


def reply_bytes(args, default):
    """The size limit of a compact reply that a request asks for, or None for no limit."""
    try:
        return count_limit(args.get('reply_bytes'), default)
    except ValueError:
        raise ValueError('reply_bytes must be 0 for no limit or a positive integer') from None


def related_state(state, args, snapshot):
    """The state for related_page of a part of the related rules, with the call that gives the rules after this part.

    A request without related_limit gets short rows, and complete_call gives the complete rows of the part."""
    call = lambda **more: dict(tool='search_kbs', arguments={**{name: value for name, value in args.items() if not name.startswith('_')},
                                                             **({'snapshot': snapshot} if snapshot else {}), **more})
    return dict({name: value for name, value in state.items() if name not in ('has_more', 'next_offset')}, next_call=call(related_limit=0),
                **({} if args.get('related_limit') is not None else {'complete_call': call()}))


def compact_related(result, rows, related, wire_limit, dates, args):
    """The compact page with the references, and as many related rules as its size leaves place for beside them.

    The page keeps place for one rule, so that a caller reaches each rule by its offset. The references that this place takes
    stand on the next page. Without place for a rule, the text names the size limit."""
    from resource_mcp import result_bytes
    from rule_search import related_page
    state = related_state(related['page'], args, result['page'].get('snapshot'))
    part = lambda count: related_page(related['rules'][:count], state, related.get('gaps', []))
    page = lambda base: compact_page(base, rows, 'matches', wire_limit=wire_limit, diagnostic_tool='search_kbs', dates=dates)
    first = min(1, len(related['rules']))
    for least in range(first, -1, -1):
        reply = page(dict(result, related_rules=part(least)))
        if 'related_rules' in reply:
            break
    else:
        return page(result)         # the size limit has no place beside one reference
    most = len(related['rules']) + 1 if least == first else first
    while most - least > 1:
        middle = (least + most) // 2
        fits = wire_limit is None or result_bytes(dict(reply, related_rules=part(middle))) <= wire_limit
        least, most = (middle, most) if fits else (least, middle)
    return dict(reply, related_rules=part(least))


def compact_recovery(result, rows, recovery, wire_limit, dates, related=None, args=None):
    """As much of the recovery as the size of the compact reply leaves place for beside the references, or None without a place.

    The search texts, the records and the documents become fewer first. Then the reasons and the steps go, and the causes last.
    The page keeps place for one related rule."""
    from resource_mcp import result_bytes
    from rule_search import related_page
    from search_recovery import largest, recovery_page, short_forms
    part = lambda count: recovery_page(recovery, count)
    first = [dict(result, related_rules=related_page(
        related['rules'][:1], related_state(related['page'], args or {}, result['page'].get('snapshot')), related.get('gaps', [])))] if related else []
    for base in (*first, result):
        for place, form in enumerate((part(1), part(0), *short_forms(recovery))):
            reply = compact_page(dict(base, recovery=form), rows, 'matches', wire_limit=wire_limit, diagnostic_tool='search_kbs', dates=dates)
            if 'recovery' not in reply:
                continue
            if place:
                return form
            least, most = 1, largest(recovery) + 1
            while most - least > 1:
                middle = (least + most) // 2
                fits = wire_limit is None or result_bytes(dict(reply, recovery=part(middle))) <= wire_limit
                least, most = (middle, most) if fits else (least, middle)
            return part(least)
    return None


def compact_search_result(result, wire_limit=SEARCH_WIRE_LIMIT, args=None):
    """The compact form of a search result. args is the request of the caller, for the calls that continue the result."""
    states = result['sources']
    versions = {row['kb']: row.get('revision') for row in states}
    rows = [reference_row(hit, versions) for hit in result['matches']]
    result.update(detail='references', sources=[reference_state(row) for row in states],
                  linked=[], links=[], link_expansion='deferred')
    result.pop('link_page', None)
    if result.get('absent_words') and wire_limit is not None:
        # The statements take at most half of the reply, so that the matches keep a place.
        from resource_mcp import result_bytes
        words = result['absent_words']
        least, most = 0, len(words) + 1
        while most - least > 1:
            middle = (least + most) // 2
            least, most = (middle, most) if result_bytes(words[:middle]) <= wire_limit / 2 else (least, middle)
        if least < len(words):
            result.update(absent_words=words[:least], absent_words_total=len(words))
    if result.get('gaps'):
        result['gaps'] = [{k: row[k] for k in ('kb', 'kind', 'id', 'offset', 'reason') if k in row} for row in result['gaps']]
    related, recovery, dates = result.pop('related_rules', None), result.pop('recovery', None), shown_dates(result, rows)
    if recovery and not ({'recovery_limit', 'recovery_offset', 'source_id', 'edition_id'} & {
            name for name, value in (args or {}).items() if value is not None}):
        recovery = search_recovery.counted_causes(recovery, dict(tool='search_kbs', arguments={
            name: value for name, value in (args or {}).items() if name not in PLACES and not name.startswith('_')}))
    if recovery:
        recovery = compact_recovery(result, rows, recovery, wire_limit, dates, related, args)
        if recovery:
            result['recovery'] = recovery
    if related:
        return compact_related(result, rows, related, wire_limit, dates, args or {})
    return compact_page(result, rows, 'matches', wire_limit=wire_limit, diagnostic_tool='search_kbs',
                        dates=dates)


def kinds_of(args):
    kinds = args.get('kinds') or [args.get('kind')]
    return kinds if isinstance(kinds, list) else []


def count_rules(db):
    """Return the count of the rules that rule_search.read_rules gives, and None when the source cannot give it."""
    try:
        if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='kb_inference_rule'").fetchone():
            return 0
        return db.execute("SELECT count(*) FROM kb_inference_rule WHERE kind='case' AND status='active'").fetchone()[0]
    except sqlite3.Error:
        return None


def ordered_rules(db, term, revision):
    """Every active rule in the reading order for a term, and 'on' or the reason why the order uses words only.

    The rules, the vectors and the encoder are those of find_rules. Vector search is OFF until the user turns it on.
    """
    import rule_search
    settings = option_settings().settings()
    file = db.execute('PRAGMA database_list').fetchone()[2]
    if count_rules(db) == 0:
        return [], 'no rules'
    if not settings['vectors'] or not revision or not file or not term.strip():
        rules = rule_search.read_rules(db)
        return [rules[number] for number in rule_search.reading_order(rules, term)], (
            'vector search is OFF' if not settings['vectors'] else rule_search.COPY_VECTORS if hasattr(db, 'open_index') else 'the request or the source gives no vector order')
    name = rule_search.choice(file)
    rules, vectors, _ = rule_search._prepared(db, file, revision, None, name)
    reason = vectors if isinstance(vectors, str) else 'on'
    if reason == 'on':
        try:
            encoder = rule_search._LoadedModel(name)
            return [rules[number] for number in rule_search.reading_order(rules, term, vectors, encoder)], reason
        except (ImportError, OSError, ValueError) as error:
            reason = f'{type(error).__name__}: {error}'
    return [rules[number] for number in rule_search.reading_order(rules, term)], reason


def search_rules(databases, catalog, args, dispatch, records, providers, observe):
    """Page through every active text rule of the selected sources, in the reading order of kb/rule_search.py for the term."""
    if kinds_of(args) != ['rule'] or args.get('kind') not in {None, 'rule'}:
        raise ValueError('kind rule needs a search without another kind')
    filters = sorted({'mode', 'language', 'subject', 'media_types', 'annotation_filters', 'source_id', 'edition_id',
                      'source_kind', 'discovery_status', 'text_status', 'link_offset', 'vector_limit',
                      'vector_models'} & {key for key in args if args[key]})
    if filters:
        raise ValueError('kind rule does not support ' + ', '.join(filters))
    offset, term = args.get('offset', 0), args.get('term', '')
    if type(offset) is not int or offset < 0:
        raise ValueError('offset must be a nonnegative integer')
    if not isinstance(term, str):
        raise ValueError('term must be a string')
    size = args['page_size'] or 2**63
    from rule_search import dated_fields
    states, ranked = [], []
    selected = args.get('sources') or list(catalog)
    kept = {}
    for alias in selected:
        info = catalog.get(alias, {})
        if alias not in databases:
            state = closed_state(alias, info)
            if state['outcome'] == 'unavailable':
                state['availability'] = info.get('_availability', 'unavailable' if info else 'absent')
            states.append({**state, **({'action': index_action(state)} if 'index' in state else {})})
            continue
        state = dict(kb=alias, access='local', attempted=True, queried=True, index='text rules', indexes=['text rules'])
        try:
            revision, _ = catalog_revision(databases[alias], info)
            stamp = _vector_stamp(databases[alias])
            key = _token(['text rules', alias, revision, term, stamp])
            keep = revision and getattr(databases[alias], 'keep', True)
            ordered = _known_ranking(key) if keep else None
            if ordered is None:
                ordered, vectors = ordered_rules(databases[alias], term, revision)
                before, stamp = stamp, _vector_stamp(databases[alias])
                if keep and stamp == before and vectors in ('on', 'no rules', 'vector search is OFF'):
                    kept[key] = ordered, vectors
            else:
                ordered, vectors = ordered
            # The snapshot holds indexes, so a page of another definition of a project does not continue.
            used = f' with {stamp[0]}' if stamp and '#' in stamp[0] else ''
            state.update(vectors=vectors, indexes=[*state['indexes'], 'vectors on' + used if vectors == 'on' else 'words only'])
            ranked += [(place, alias, rule) for place, rule in enumerate(ordered, 1)]
            state.update(outcome='complete_with_results' if ordered else 'complete_no_match', match_count=len(ordered),
                         rules=len(ordered), _repeatable=True)
        except sqlite3.Error as error:
            state.update(outcome='incomplete', match_count=0, reason=str(error))
        states.append(state)
    _keep_rankings(kept)
    ranked.sort(key=lambda row: (row[0], row[1]))
    wanted = asked(term)
    notes = [explain(dict(kind='rule'), wanted, [rule['condition'], rule['action']])[1] for _, _, rule in ranked[offset:offset + size]]
    matches = [dict(shaped((alias, 'rule', rule['rule_id'], rule['version']),
                           {key: rule[key] for key in ('condition', 'action', 'passage_id', 'locator', 'source',
                                                    'valid_from', 'valid_until') if key in rule}),
                    record_sha256=record_digest(databases[alias], 'rule', rule['rule_id'], rule['version']),
                    rank_score=1.0 / (RANK_BASE + place),
                    match_explanation=dict(mode='auto', matched_fields=['condition', 'action'],
                                           method='reading order of the text rules', source_rank=place, **note))
               for (place, alias, rule), note in zip(ranked[offset:offset + size], notes)]
    more = offset + len(matches) < len(ranked)
    for row in matches:
        validity = record_state(databases[row['kb']], 'rule', row['id'], row['revision'])
        if validity:
            row['record_state'] = validity
    dates = dated_fields([dict(row['record'], id=row['id']) for row in matches])
    for state in states:
        state['has_more'] = more and any(alias == state['kb'] for _, alias, _ in ranked[offset + size:])
    return dict(requested=args['_requested'], selected=selected, sources=states, matches=matches, **dates, linked=[], links=[],
                link_page=dict(offset=0, limit=LINK_PAGE, has_more=False, next_offset=None), skipped=[],
                outcome='complete' if all(row['outcome'].startswith('complete') for row in states) else 'incomplete',
                page=dict(offset=offset, page_size=args['page_size'], total=len(ranked), has_more=more,
                          next_offset=offset + len(matches) if more else None))


def search_seconds(args):
    """The time limit of a search in seconds, or None for a search without a limit."""
    seconds = args.get('time_limit')
    if seconds is None:
        return SEARCH_SECONDS if 'page_size' in args or args.get('detail') == 'references' or not args.get('sources') else None
    if type(seconds) not in {int, float} or not 0 <= seconds < math.inf:
        raise ValueError('time_limit must be 0 for no limit or a count of seconds')
    return seconds or None


def closed_state(alias, info):
    """The state of a source without an open reader."""
    if '_checking' in info:
        return dict(kb=alias, outcome='incomplete', index='file-check-running', match_count=0, reason=info['error'])
    return dict(kb=alias, outcome='unavailable', match_count=0, reason=info.get('error', 'unknown KB alias'))


def search_kbs(databases, catalog, args, dispatch, records, providers=None, observe=None):
    """Search the selected sources, or every catalog source and provider when the request names no source.

    A request without page_size reads SEARCH_DEFAULT matches and all their links, and page gives the total and the way to
    the rest. page_size 0 reads every match. A SQLite progress handler stops a source at its time limit, and the state of
    the source then names the found matches. A request with a source list and without page_size has no time limit.
    """
    compact = args.get('detail') == 'references'
    if args.get('detail', 'full') not in {'full', 'references'}:
        raise ValueError('unsupported search detail')
    paged = 'page_size' in args
    try:
        size = count_limit(args.get('page_size'), REFERENCE_DEFAULT if compact else SEARCH_DEFAULT)
    except ValueError:
        raise ValueError('page_size must be 0 for every match or a positive integer') from None
    seconds, limit = args.get('time_limit'), search_seconds(args)
    if limit is not None and '_until' in args:
        limit = max(0, min(limit, args['_until'] - time.monotonic()))
    wire_limit, asked = reply_bytes(args, SEARCH_WIRE_LIMIT), args
    search_recovery.page_of(args)
    excerpts.excerpt_size(args)
    if compact and compact_search_sources(args) is None:
        return compact_search_scope_gap(args, catalog)
    args = dict(args, page_size=size or 0, _requested=list(args.get('sources') or []))
    args['_seconds'] = limit
    args['_all_links'] = not paged or not size
    if compact:
        providers = None
        if wire_limit is not None:
            # The size limit leaves no place for more references, so the server reads no further record.
            args['_rows'] = min(size or 2**63, wire_limit // SMALLEST_REFERENCE + 1)
    providers = providers or {}
    if providers and not paged and not args['_requested']:
        # A continuation names page_size, so the request names the sources that this reply searched.
        args['sources'] = [*catalog, *(name for name in providers if name not in catalog)]
    selected = args.get('sources') or list(catalog)
    before = {}
    for alias in selected:
        if alias in PROVIDERS and alias not in catalog:
            try:
                before[alias] = _token(_file_revision(providers[alias]['path'])), None
            except (KeyError, OSError):
                pass
        elif alias in databases:
            try:
                before[alias] = catalog_revision(databases[alias], catalog.get(alias, {}), cache=True)
            except ValueError as exc:
                # A reader still refers to the previous file. Keep independent aliases available.
                databases = {name: db for name, db in databases.items() if name != alias}
                catalog = {**catalog, alias: {'error': str(exc)}}
    args['_versions'] = before
    rules, started = 'rule' in kinds_of(args), time.monotonic()
    result = (search_rules if rules else search_bounded)(databases, catalog, args, dispatch, records, providers, observe)
    # Only local facts can be concept links. Provider records have no catalog ID.
    known = [(row['kb'], row['kind'], row['id'], row.get('revision'))
             for row in result['matches'] if row['kind'] == 'fact']

    def only_links():
        """Read the identities of the matches on every page. A reply of a provider has no identity here."""
        nonlocal known
        left = args['_seconds'] and max(0, args['_seconds'] - (time.monotonic() - started))
        known = search_bounded(databases, catalog, {**args, '_identities': True, '_seconds': left}, dispatch, records, None, None)['identities']
        return len(known) == result['page']['total'] and search_recovery.all_links(databases, known)

    # The first page names what each source lacks for the typed words when each match holds a corrected word.
    fixed = sum(state.get('corrected', {}).get('matches', 0) for state in result['sources'])
    fixed = (args.get('mode') != 'typo' and fixed == result['page']['total'] > 0
             and (not args.get('offset') or 'recovery_offset' in args))
    if not rules and (fixed or search_recovery.needed(args.get('term'), result['matches'], result['page']['total'], only_links)):
        # The steps get the time that the request has left. A request without a time limit gets LINK_SECONDS, and
        # time_limit sets another time or no limit.
        left = LINK_SECONDS if args['_seconds'] is None else max(0, args['_seconds'] - (time.monotonic() - started))
        left = math.inf if seconds == 0 else left if seconds else min(left, LINK_SECONDS)
        result['recovery'] = recover_search(databases, catalog, args, dispatch, records, result['sources'],
                                            [] if fixed else known, left)
        if fixed:
            result['recovery']['text'] = 'Each match of this reply holds a corrected word of the request. ' + result['recovery']['text']
    if not args['_requested'] and 'sources' not in args:
        result['skipped'] = [dict(kb=name, reason='a request with page_size and without a source list searches the catalog '
                                                  'aliases; sources names a provider') for name in providers if name not in catalog]
    if result.get('absent_words'):
        result['absent_words'] = [absent_word(row, asked, result['matches']) for row in result['absent_words']]
    from mcp_catalog import published_copy
    for state in result['sources']:
        state.update(published_copy(catalog.get(state['kb']), databases))
    result = _page_receipt(result, databases, catalog, args, before)
    if not compact:
        return result
    return excerpts.add_excerpts(compact_search_result(dict(result), wire_limit, asked), databases, result['matches'], asked, wire_limit,
                                 lambda limit: compact_search_result(dict(result), limit, asked))


# The arguments that name a place in one reply. A call with another search text starts at the first match.
PLACES = ('offset', 'snapshot', 'link_offset', 'related_offset', 'recovery_offset')


def absent_word(row, args, matches):
    """The statement on one word of the request that no searched source holds, with the call for its similar word."""
    word, similar = row['word'], row.get('suggestion')
    text = f"No record of {', '.join(row['sources'])} holds the word \"{word}\"."
    if row['spelled_in']:
        text += f" The source {', '.join(row['spelled_in'])} holds it."
    if row.get('typing_error_in'):
        text += (f" The source {', '.join(row['typing_error_in'])} holds it, but the configured sources hold the similar word at least "
                 f"{search_recovery.ERROR_RATE} times as often, so the word counts as a typing error.")
    if similar:
        text += f" The similar word \"{similar['word']}\" gives {similar['documents']} matches, and next_call searches it."
        similar = dict(similar, next_call=dict(tool='search_kbs', arguments={**{
            name: value for name, value in args.items() if name not in PLACES and not name.startswith('_') and (name, value) != ('mode', 'typo')},
            'term': similar['word']}))
    if any(match.get('match_explanation', {}).get('corrected') for match in matches):
        text += ' A match with match_explanation.corrected holds the corrected text and not the typed text.'
    return dict(word=word, sources=row['sources'], text=text, spelled_in=row['spelled_in'],
                **{name: row[name] for name in ('typing_error_in',) if name in row}, **({'suggestion': similar} if similar else {}))


def recover_search(databases, catalog, args, dispatch, records, states, known, seconds, tool=None):
    """The key recovery of a reply without a match: kb/search_recovery.py with the present search."""
    cancel_event = args.get('_cancel_event')
    base = dict(page_size=0, _identities=True, _typed=True, _cancel_event=cancel_event)       # recovery names the step of each record
    return search_recovery.recover(
        databases, catalog, args, states, known,
        lambda more: search_bounded(databases, catalog, {**base, **more}, dispatch, records, None, None),
        lambda key: resolve(key, databases, dispatch, records), seconds=seconds, tool=tool,
        cancelled=lambda: cancel_event is not None and cancel_event.is_set())


# The arguments of a search that the text comparison in a local provider edition does not use.
PROVIDER_IGNORES = ('mode', 'kind', 'kinds', 'language', 'subject', 'media_types', 'annotation_filters', 'source_id', 'edition_id',
                    'source_kind', 'discovery_status', 'text_status', 'vector_models')


def provider_matches(alias, item, args, observe, stopped):
    """Read the registered edition of one provider. Return its state and its matches."""
    if args.get('access') == 'live':
        return dict(kb=alias, outcome='unavailable', match_count=0), []     # complete_external reads the live provider
    if observe:
        observe('Local edition lookup', kb=alias)
    cancel_event = args.get('_cancel_event')
    state, rows = query_edition(alias, item, args.get('term', ''), lambda: (
        'search cancelled' if cancel_event is not None and cancel_event.is_set() else
        'search deadline reached' if stopped() else None))
    if observe:
        observe('Local edition outcome', **state)
    ignored = sorted(name for name in PROVIDER_IGNORES if args.get(name) and (name, args[name]) != ('mode', 'auto'))
    if ignored and state.get('queried'):
        state.update(filters_not_applied=ignored, reason='; '.join(filter(None, (state.get('reason'), (
            'the search of a local edition compares text only, so its matches ignore ' + ', '.join(ignored))))))
    matches = [dict(kb=alias, kind='provider_record', record=row, edition=state['edition']) for row in rows]
    rank(matches, args.get('term', ''))
    return dict(state, _repeatable=state['outcome'].startswith('complete')), matches


# The fields of a record that its digest covers, as (table, key column, columns). A date of a row and a derived field stay out.
DIGEST_FIELDS = {
    'statement': ('source_statement', 'statement_id', 'statement_kind statement_text scope limits status section_id'),
    'passage': ('src_source_passage', 'passage_id', 'statement_id locator summary span_sha256 section_id'),
    'fact': ('kb_fact', 'fact_id', 'subject predicate object object_kind datatype language origin passage_id valid_from '
                                   'valid_until annotations'),
    'media': ('media_reference', 'media_reference_id', 'provider record_id revision canonical_uri media_uri source_page_uri '
              'media_type mime_type title language duration_ms creator license_name license_uri attribution observed_at '
              'source_statement_id passage_id local_path locator_json metadata_json'),
    'discovery': ('discovery_record', 'discovery_id', 'source_id edition_id source_sha256 title content locator page_number'),
    'private': ('private_record', 'record_id', 'access_scope kind content'),
    'rule': ('kb_inference_rule', 'rule_id', 'kind condition action passage_id status valid_from valid_until'),
}


def stored_rows(db, table, key, columns, value, version=None):
    """The rows of a table with one key value. A table or a column that an earlier database does not have counts as empty."""
    known = file_value(db, 'columns of ' + table, lambda source: frozenset(
        row[1] for row in source.execute(f'PRAGMA table_info({table})')))
    if key not in known:
        return []
    fields = ','.join(name if name in known else 'NULL' for name in columns.split())
    sql, params = f'SELECT {fields} FROM {table} WHERE {key}=?', [value]
    if version is not None:
        sql, params = sql + ' AND ' + version[0] + '=?', [*params, version[1]]
    return [dict(zip(columns.split(), row)) for row in db.execute(sql, params)]


# The columns that lead from a record to its statement, its passage, its section or its edition.
STATE_LINKS = {
    'statement': ('source_statement', 'statement_id', 'statement_id section_id'),
    'passage': ('src_source_passage', 'passage_id', 'statement_id section_id'),
    'resource': ('resource_revision', 'resource_id', 'statement_id'),
    'fact': ('kb_fact', 'fact_id', 'passage_id'),
    'rule': ('kb_inference_rule', 'rule_id', 'passage_id'),
    'media': ('media_reference', 'media_reference_id', 'source_statement_id passage_id'),
    'discovery': ('discovery_record', 'discovery_id', 'edition_id'),
}


def record_state(db, kind, ident, revision=None):
    """What other rows of the file state on the validity of one record. An empty object: they state nothing.

    superseded_by: the statements that supersede its statement. replaced_by_editions: the later editions of its source.
    edition_applicable_from and edition_applicable_until: the dates of its edition. record_digest covers none of these."""
    def first(table, key, columns, value, version=None):
        return next(iter(stored_rows(db, table, key, columns, value, version)), {}) if value else {}

    superseded, editions = file_value(db, 'record states', _record_states)
    if kind not in STATE_LINKS or not superseded and not editions:
        return {}
    version = {'resource': ('revision', revision), 'rule': ('version', revision)}.get(kind)
    row = first(*STATE_LINKS[kind], ident, version)
    if not row and kind == 'passage':
        row = first('source_passage', *STATE_LINKS[kind][1:], ident)
    if row.get('passage_id'):
        row = {**row, **(first(*STATE_LINKS['passage'], row['passage_id'])
                         or first('source_passage', *STATE_LINKS['passage'][1:], row['passage_id']))}
    statement = row.get('statement_id') or row.get('source_statement_id')
    section = row.get('section_id') or first('source_statement', 'statement_id', 'section_id', statement).get('section_id')
    edition = row.get('edition_id') or first('document_section', 'section_id', 'edition_id', section).get('edition_id')
    later = superseded.get(statement)
    return {**({'superseded_by': later} if later else {}), **editions.get(edition, {})}


def _record_states(db):
    """The statements that supersede each statement, and the later editions and the dates of each edition."""
    superseded, editions = {}, {}
    for row in stored_rows(db, 'statement_relationship', 'predicate', 'subject_id object_id', 'supersedes'):
        superseded.setdefault(row['object_id'], set()).add(row['subject_id'])
    def holds(table, *names):
        return set(names) <= {row[1] for row in db.execute(f'PRAGMA table_info({table})')}

    if holds('edition_successor', 'previous_edition_id', 'next_edition_id'):
        for edition, later in db.execute('SELECT previous_edition_id,next_edition_id FROM edition_successor ORDER BY 1,2'):
            editions.setdefault(edition, {}).setdefault('replaced_by_editions', []).append(later)
    if holds('edition_timing', 'edition_id', 'applicable_from', 'applicable_until'):
        for edition, *dates in db.execute('SELECT edition_id,applicable_from,applicable_until FROM edition_timing'):
            for name, value in zip(('edition_applicable_from', 'edition_applicable_until'), dates):
                if value:
                    editions.setdefault(edition, {})[name] = value
    return {key: sorted(later) for key, later in superseded.items() if key}, {key: row for key, row in editions.items() if key}


def record_digest(db, kind, ident, revision=None, rows=None):
    """The SHA-256 of the stored content of one record, or None for an absent record.

    A copy of the file, a change of another record and another query leave it equal. rows reads another store than db, with
    the arguments of stored_rows after db."""
    if rows is None:
        def rows(table, key, columns, value, version=None):
            return stored_rows(db, table, key, columns, value, version)

    if kind == 'resource':
        found = rows('resource_revision', 'resource_id', 'content_sha256', ident, ('revision', revision))
        return found[0]['content_sha256'] if found else None
    table, key, columns = DIGEST_FIELDS[kind]
    version = {'private': ('revision', revision), 'rule': ('version', revision)}.get(kind)
    found = rows(table, key, columns, ident, version)
    if not found and kind == 'passage':
        found = rows('source_passage', key, columns, ident)
    if not found:
        return None
    content = [kind, found[0]]
    if found[0].get('section_id'):
        for section in rows('document_section', 'section_id', 'locator edition_id', found[0].pop('section_id')):
            content += [section, *rows('document_edition', 'edition_id', 'document_id revision url', section['edition_id'])]
    if kind == 'media':
        content.append(sorted(map(_token, rows('media_segment', 'media_reference_id', 'segment_type language start_ms end_ms '
                                               'page_number region_json text source_locator attribution', ident))))
    if kind == 'private':
        content.append(sorted(map(_token, rows('private_reference', 'record_id', 'resource_id resource_revision snapshot',
                                               ident, version))))
    return _token(content)


def unsupported(text, argument, values, accepted):
    """The refusal of a value of an argument: the text, the argument, the value and the accepted values."""
    return ValueError(f"{text}: {argument} holds {', '.join(map(repr, values))}; accepted values: {', '.join(accepted)}")


SEARCH_KINDS = ('statement', 'passage', 'fact', 'resource', 'private', 'media', 'discovery')
SEARCH_MODES = ('auto', 'exact', 'phrase', 'prefix', 'substring', 'wildcard', 'typo', 'semantic', 'hybrid')
MEDIA_TYPES = ('image', 'audio', 'video', 'document', 'drawing', 'transcript', 'other')


def checked_media_types(value):
    if not isinstance(value, list):
        raise ValueError('unsupported media type filter: media_types must be a list')
    wrong = [item for item in value if item not in MEDIA_TYPES]
    if wrong:
        raise unsupported('unsupported media type filter', 'media_types', wrong, MEDIA_TYPES)


def checked_annotation_filters(value):
    """validate_annotation_filters of kb/search_index.py. The refusal of an unknown key names the argument and the key."""
    from search_index import validate_annotation_filters

    def unknown(key):
        try:
            validate_annotation_filters({key: None})
        except ValueError as error:
            return str(error) == 'unsupported annotation filter'

    try:
        return validate_annotation_filters(value)
    except ValueError as error:
        names = [str(key) for key in value if unknown(key)] if isinstance(value, dict) else []
        raise ValueError(f"{error}: annotation_filters holds the unknown key {', '.join(names)}" if names else str(error)) from None


def search_media(db,term='',media_types=None,language=None,limit=None,offset=0):
    """Return the media records that hold a text, in the order of the title. limit=None gives all of them."""
    if not isinstance(term,str):
        raise ValueError('term must be a string')
    limit=count_limit(limit)
    if type(offset) is not int or offset<0:
        raise ValueError('media result offset must be a nonnegative integer')
    if media_types is not None:
        checked_media_types(media_types)
    if language is not None and (not isinstance(language,str) or len(language)>63 or
            not re.fullmatch(LANGUAGE_TAG,language)):
        raise ValueError('language must be a BCP 47 language tag')
    filters=[];params=[]
    if media_types:
        filters.append('m.media_type IN ('+','.join('?' for _ in media_types)+')');params.extend(media_types)
    if language:
        spoken,values=language_condition('m.language',language)
        segment,more=language_condition('s.language',language)
        filters.append(f'({spoken} OR EXISTS (SELECT 1 FROM media_segment s WHERE s.media_reference_id=m.media_reference_id AND {segment}))')
        params+=[*values,*more]
    if term:
        fields=('m.title','m.provider','m.record_id','m.revision','m.canonical_uri','m.media_uri',
                'm.source_page_uri','m.mime_type','m.language','m.creator','m.license_name','m.license_uri',
                'm.attribution','m.locator_json','m.metadata_json')
        register_normalized(db)
        matches=' OR '.join('instr(normalized('+field+'),?)>0' for field in fields)
        filters.append('('+matches+' OR EXISTS (SELECT 1 FROM media_segment s '
          'WHERE s.media_reference_id=m.media_reference_id AND instr(normalized(s.text),?)>0))')
        params.extend([_normalize(term)]*(len(fields)+1))
    where=' WHERE '+' AND '.join(filters) if filters else ''
    return [dict(row) for row in ordered_rows(db,'m.*','media_reference m',('m.media_reference_id',),
            'm.title COLLATE NOCASE,m.provider,m.record_id,m.revision,m.media_reference_id',where,params,-1 if limit is None else limit,offset)]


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
    'kind-unsupported': 'Select a source that holds the record kind: list_kbs with detail references gives the kinds of each source.',
    'cancelled': 'Repeat the same query.',
    'file-check-running': ('Repeat the same call: it uses the check that still runs. The same call with "time_limit": 0 waits for '
                           'the end of the check. kb/search_index.py build --db "$KB_PATH" stores the passed check for each '
                           'later server process.'),
    'exact-order-incomplete': 'Repeat the query with one alias in sources and with one record kind in kinds.',
    'postgresql': None,                 # reason names the cause and the value that a server collection does not support
    'deadline-exceeded': None,          # search_bounded names the found matches and the query without a time limit
    'discovery-unavailable': 'Select a source with discovery records from list_kbs.',
    'semantic-unavailable': 'Repeat the query with mode auto, exact, phrase, prefix, substring, wildcard or typo.',
    'semantic-off': 'The operator runs "eng_sk /eng_sk_vectors on". Until then, repeat the query with mode auto.',
    'semantic-loading': ('Repeat the same query. The local model process keeps the model after the first load. '
                         'When the state stays, repeat the query with mode auto.'),
    'semantic-missing': ('Build the vectors offline after authorization: kb/vector_index.py build --db "$KB_PATH". '
                         'Until then, repeat the query with mode auto.'),
    'semantic-definition': ('Correct the definition that reason names, in the project of the knowledge base. '
                            'Until then, repeat the query with mode auto.'),
    'semantic-files': ('Download the model files after authorization: kb/vector_index.py get-model --db "$KB_PATH". '
                       'Until then, repeat the query with mode auto.'),
    'semantic-filter-unsupported': 'Repeat the query with no language, subject and annotation filter, or with mode auto.',
    'vector-models-incomplete': ('Read index and reason of each model in semantic and further_vectors of this state. '
                                 'For semantic-loading, repeat the same query.'),
    'private-semantic-unsupported': 'Repeat the query with mode auto, exact, phrase, prefix, substring, wildcard or typo.',
    'discovery-filter-unsupported': 'Repeat the query with no subject to read page records.',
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
    if index is None or index == 'ready' or index == 'postgresql' and not state.get('reason'):
        return None
    if index == 'stale-with-changes':
        return ('No step is necessary for this query. The offline build makes the index current: ' + INDEX_BUILD)
    causes = state.get('index_causes') or ([state['index_cause']] if state.get('index_cause') else [])
    unbuilt = {'missing', 'unavailable'} if 'stale-with-changes' in state.get('indexes', []) else {
        'missing', 'stale', 'unavailable'}
    if index in {'missing', 'stale'} or set(causes) & unbuilt or set(state.get('indexes', [])) & unbuilt:
        return ('Build the search index file offline after authorization, then repeat the query: ' + INDEX_BUILD +
                ' with $KB_PATH set to the SQLite file of the alias ' + str(state.get('kb')) +
                '. The MCP server builds no file.')
    known = [INDEX_ACTIONS[value] for value in [index, *state.get('indexes', [])] if value in INDEX_ACTIONS]
    if known:
        return next(filter(None, known), None)      # the state postgresql names no action, and a further state can name one
    return 'Read reason, correct the cause that reason names, and repeat the query.'


# Weight of a rank of the word search beside the weight 1 of a vector rank. docs/kb-vector-search.md gives the measurement.
WORD_WEIGHT = 0.3
# The weight for one identifier or code. The words keep their order, and the records that only the vectors find follow.
CODE_WEIGHT = 1e12
# The time that one source waits for the load of a model or of its vectors, and for the comparison of loaded vectors.
# A search during a load gives the rows of the word search.
VECTOR_SECONDS, COMPARE_SECONDS = 1.0, 3.0
# The default count of the nearest records that the vectors of one source give. vector_limit asks for another count.
VECTOR_ROWS = 500_000
# A reply names the further vector models when no word match stands in this count of the first records of the vectors.
# No measurement supports the value.
NEAREST_CHECK = 10


def option_settings():
    """The module harness/local_models.py. A caller can run this file with only the folder kb/ on its path."""
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.append(root)
    from harness import local_models
    return local_models


def source_path(db):
    """The path of a source, which can have a kb.json beside it: its file, or the place of a server collection in the catalogue."""
    return str(db.place or '') if hasattr(db, 'place') else db.execute('PRAGMA database_list').fetchone()[2]


def default_mode(db, term, further=False):
    """The mode of one source for a query without a mode, and the weight of its words beside the vectors.

    With vector search ON, a query of three words or more uses the vectors. A source whose project names a model uses them
    for each query, except for one or two words in quotation marks. One identifier or code, for example PX20.7 or
    r-change-impact, then keeps the order of its word matches. further is True for a query that names further vector models:
    each query with a word then uses the vectors, and with vector search OFF the state of the source says so.
    """
    local_models, words = option_settings(), len(re.findall(r'[^\W_]+', term))
    if not words or not further and not local_models.settings()['vectors']:
        return 'auto', WORD_WEIGHT
    filename = source_path(db)
    try:
        own = further or bool(filename) and local_models.declared(filename) is not None
    except ValueError:
        own = True          # vector_search gives the fault
    text = term.strip()
    if not further and words < 3 and (not own or len(text) > 1 and text[0] == text[-1] == '"'):
        return 'auto', WORD_WEIGHT
    code = own and len(text.split()) == 1 and (re.search(r'[\d:_]|[^\W_][-/.][^\W_]', text) or text.isupper())
    return 'hybrid', CODE_WEIGHT if code else WORD_WEIGHT


def _vector_records(db):
    return [(kind, ident, revision or None) for kind, ident, revision in db.execute(
        'SELECT DISTINCT kind,id,revision FROM record_part ORDER BY kind,id,revision')]


def _file_kinds(path, kinds):
    """The kinds of a list that have a row in a vector file. One read for each kind, because the table can be large."""
    try:
        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True, timeout=1)) as index:
            return {kind for kind in kinds if index.execute('SELECT 1 FROM record_part WHERE kind=? LIMIT 1', (kind,)).fetchone()}
    except (sqlite3.Error, ValueError):
        return set()


def vector_file(db):
    """The path of the vectors of the model of the knowledge base, or an empty text after a fault of its definition."""
    local_models = option_settings()
    try:
        return local_models.vector_model(local_models.settings(), db.execute('PRAGMA database_list').fetchone()[2])['index']
    except ValueError:
        return ''


def further_models(db, names):
    """The rows of local_models.further_models for one source, or None with vector search OFF or without a file."""
    local_models = option_settings()
    settings, filename = local_models.settings(), source_path(db)
    if settings['vectors'] and hasattr(db, 'nearest'):
        return [dict(model=name, index='semantic-missing', reason='the copy postgresql takes the vectors of one model, the model of the knowledge base')
                for name in dict.fromkeys(names)]
    return local_models.further_models(settings, filename, names) if settings['vectors'] and filename else None


def ready_further_models(db, kinds):
    """The names of the further models that can answer for one of the kinds, when kb.json names at least one of them."""
    local_models = option_settings()
    filename = source_path(db)
    if not kinds or not filename or hasattr(db, 'nearest') or not local_models.settings()['vectors'] or not local_models.further(filename):
        return []
    ready = lambda rows: [row['model'] for row in rows if 'digest' in row and local_models.vectors_ready(row)
                          and _file_kinds(row['index'], kinds)]
    names = ready(further_models(db, ['all']))
    named = ready(local_models.declared_models(local_models.settings(), filename))
    return names if set(names) & set(named) else []


# The word order that a server joins with its vectors: the ordered keys of the records, the ordered IDs of the pages, the weight, the base of the
# places, the count of exact quantities and the level of a name by key, and the count of the first rows that the reply needs (None: each one).
ServerWords = namedtuple('ServerWords', 'keys pages weight base exact named rows')
# rows: (key, points, count, level, similarity, place in the vector order, row number of a page) in their order; total: all matches; first: those with
# an exact quantity. rows also holds the first NEAREST_CHECK records of the vector order, at the end when they come later.
ServerOrder = namedtuple('ServerOrder', 'rows shown total first')


def vector_search(db, text, kinds, limit=VECTOR_ROWS, seconds=math.inf, time_limit=None, *, model=None, words=None):
    """Return the nearest records of the kinds by similarity, at most limit, and the state of the vector index.

    The resident process compares the vectors. It answers with record numbers of the vector file, so that the reply for
    all records stays small. The value is a list of (kind, ID, revision, similarity). seconds is the time that the caller
    has for the answer. The wait never exceeds COMPARE_SECONDS. time_limit is the time limit of the source, for the reason
    of a call that the word search leaves no time. model is a row of local_models.further_models with a record; without it
    the model of the knowledge base answers. words is a ServerWords: a server then joins the order of the words in its statement and returns
    a ServerOrder.
    """
    local_models = option_settings()
    from file_cache import file_value
    from search_index import _source_token, same_source

    settings = local_models.settings()
    if not settings['vectors']:
        return [], dict(index='semantic-off', outcome='incomplete', reason='vector search is OFF')
    filename, server = source_path(db), hasattr(db, 'nearest')
    if not filename and not server:
        return [], dict(index='semantic-missing', outcome='incomplete', reason='the source has no file')
    try:
        record = model or local_models.vector_model(settings, filename or 'collection.sqlite3')
    except ValueError as error:
        return [], dict(index='semantic-definition', outcome='incomplete', reason=f'{error}.')
    path, full_size = Path(record['index']), record['full_size']
    command = lambda reason: local_models.with_model(reason, model) if model else reason
    state = dict(model=record['model'], size=record['size'], full_size=full_size)
    absent = local_models.missing_files(record)
    if absent:
        wanted = shlex.quote(model['named']) if model else '--db "$KB_PATH"'
        return [], dict(state, index='semantic-files', outcome='incomplete', reason=(
            f"the model {record['name']} has no local file {', '.join(absent)}. Download it: "
            f'kb/vector_index.py get-model {wanted}.'))
    if server:
        try:
            found, more = db.nearest(record, text, kinds, limit, max(0, min(COMPARE_SECONDS, seconds)), words)
        except ValueError as error:
            cause = getattr(error, 'cause', None)
            if cause == 'outage':
                raise
            return [], dict(state, index=cause if str(cause).startswith('semantic-') else 'semantic-unavailable', outcome='incomplete', reason=str(error))
        return found, dict(state, index='ready', outcome='complete', **more)
    if not path.is_file():
        return [], dict(state, index='semantic-missing', outcome='incomplete',
                        reason=command('the source has no vector index'))
    seconds = max(0, min(COMPARE_SECONDS, seconds))
    try:
        answer = local_models.request('search', seconds, wait=True, loading=VECTOR_SECONDS, missing=True,
                                      index=str(path), model=record, size=record['size'], full_size=full_size, text=text,
                                      kinds=kinds, limit=limit, numbers=True)
        if answer is not None and answer.get('state') == 'missing':
            return [], dict(state, index='semantic-missing', outcome='incomplete', reason=command(answer['reason']))
        if answer is not None:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as index:
                names = file_value(index, 'vector_records', _vector_records)
            if len(names) != answer['known']:
                answer = None       # a build replaced the vectors between the two reads
    except (ValueError, sqlite3.Error) as error:
        return [], dict(state, index='semantic-unavailable', outcome='incomplete', reason=str(error))
    if answer is None and seconds < 0.01:
        used = '' if time_limit is None else f' of {round(time_limit, 2):g} seconds'
        return [], dict(state, index='semantic-loading', outcome='incomplete', reason=(
            f'the word search{" and the other models" if model else ""} used the time limit{used} of this source, so the vectors gave no rank. The argument time_limit '
            'gives the seconds for the search of all sources, and time_limit 0 sets no limit'))
    if answer is None:
        return [], dict(state, index='semantic-loading', outcome='incomplete',
                        reason=('the local model process loads the model or the vectors, or the comparison needs more than '
                                f'{seconds:.2g} seconds'))
    numbers, similarities = array('i'), array('f')
    numbers.frombytes(b64decode(answer['numbers']))
    similarities.frombytes(b64decode(answer['similarities']))
    state.update(index='ready', outcome='complete', count=len(numbers), total=answer['total'], source=answer['source'],
                 full_size=answer['full_size'])
    if full_size and not answer['full_size']:
        state['full_size_loading'] = full_size
    if not same_source(answer['source'], _source_token(db)):
        state['behind'] = 'the source changed after the vector build; records without a vector come from the word search'
    return [(*names[number], similarity) for number, similarity in zip(numbers, similarities)], state


# The version of the order that puts the matches with an exact quantity or with the typed sound marks first.
EXACT_ORDER = 'exact order 2'
# A change of the levels of Ranking gets a new number, so that no page of an earlier order continues.
MATCH_ORDER = 'match order 3'
SUPERSCRIPTS = str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹')
# Kana, Thai, Lao, Burmese and Khmer have marks that change the word. The word index removes them, so the source text decides.
SOUND_MARKS = re.compile('[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff]')


def exact_first(term):
    """The quantities of a request and its runs with sound marks, or None when no source text changes the order."""
    wanted = asked(term)
    marked = [run for run in re.findall(f'{UNSPACED_SCRIPT.pattern}+', unicodedata.normalize('NFKC', term)) if SOUND_MARKS.search(run)]
    return (wanted, marked) if wanted or marked else None


def _number_words(value):
    """The words that the index can hold for a number: words of a separate number, and words that a unit can follow."""
    value = Decimal(value.numerator) / Decimal(value.denominator)
    whole, _, rest = format(value, 'f').partition('.')
    words, ends = {whole}, {rest or whole}
    if len(whole) > 3:                      # '1 250' and '1,250,000'
        words.add(whole[:(len(whole) - 1) % 3 + 1])
        ends.add(whole[-3:])
    if value:                               # '.5', '5e3', '1e-3' and '1.5e3'
        words |= {rest} - {''} if whole == '0' else set()
        first, power = format(value, 'e').split('e')
        first, _, last = first.partition('.')
        last, power = last.rstrip('0'), str(abs(int(power)))
        words |= {first if last else whole}
        if power != '0':
            words |= {(last or first) + 'e' + power, (last or first) + 'e'}
            ends |= {(last or first) + 'e' + power, power}
    return words, ends


def quantity_match(wanted, term='', units=True):
    """A full-text match for the records that can hold an asked quantity: its number and its unit, apart or as one word.

    The match finds more records than the exact ones, because the source text decides. units=False compares the numbers only.
    """
    from search_index import _normalize
    typed = {word for text in (term, _normalize(term)) for word in re.findall(r'[^\W_]+', text) if word[0].isdigit()}
    quoted = lambda words: ' OR '.join(f'"{word}"' for word in sorted(words))
    parts = []
    for numbers, key in wanted:
        # Each symbol of the unit is one word with its power, or the words of one spelling.
        symbols = []
        for spellings, power in unit_spellings(key):
            symbols.append([words for name in spellings for words in [re.findall(r'[^\W_]+', _normalize(name))]])
            symbols[-1] += [[*words[:-1], words[-1] + form] for words in symbols[-1] if words and power.isdigit()
                            for form in (power, power.translate(SUPERSCRIPTS))]
        unit = ' AND '.join('(' + ' OR '.join(sorted({'(' + ' AND '.join(f'"{word}"' for word in words) + ')'
                                                      for words in symbol})) + ')' for symbol in symbols if all(symbol))
        values = [abs(value) for number in numbers for value in (number if isinstance(number, tuple) else (number,))]
        pairs = [_number_words(value) for value in values if value < 10 ** 40]
        if not pairs:
            if unit:
                parts.append(f'({unit})')
            continue
        apart = quoted(typed.union(*(words for words, _ in pairs)))
        parts.append(f'(({apart}) AND {unit})' if units and unit else f'({apart})')
        # '7MΩ' is one word of the index. '2.4bar' has the words 2 and 4bar.
        joined = {end + words[0] for _, ends in pairs for end in ends for words in symbols[0] if words}
        joined |= {word for word in typed if not word.isdigit()}
        if joined:
            parts.append(f'({quoted(joined)})')
    return ' OR '.join(parts)


def _texts(value):
    """Every text inside a record."""
    if isinstance(value, str):
        return [value]
    parts = value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ()
    return [text for part in parts for text in _texts(part)]


def exact_matches(db, term, exact, lexical, match, vectors):
    """Read the source text of the matches that can hold an asked quantity or a typed run.

    Return for each of them the count of the exact quantities and the entries of its match_explanation.
    """
    from discovery import TYPED_TIER, WORD_COLUMNS
    from search_index import _documents
    wanted, marked = exact
    query = quantity_match(wanted, term)
    found = search_index.records_with(db, query) if query else None
    found = found and {record_key(*key) for key in found}
    keys = {key for key, _, _ in lexical if marked or found is None or key in found}
    if found and isinstance(vectors, set):         # the kinds of a server, whose vector order holds each record
        keys |= {key for key in found if key[0] in vectors}
    elif found:
        keys |= {key for kind, ident, revision, _ in vectors or () if (key := record_key(kind, ident, revision)) in found}
    result, only = {}, {}
    for kind, ident, _ in keys:
        only.setdefault(kind, set()).add(ident)
    for row in _documents(db, only) if only else ():
        key = record_key(*row[:3])
        if key in keys:
            texts = ['\n'.join((row[6], row[7], *(label for label, _ in row[10])))]
            texts += annotation_texts(json.loads(row[12]) if len(row) > 12 and row[12] else None)
            count, notes = explain(dict(kind=key[0]), wanted, texts)
            holds = bool(marked) and all(run in unicodedata.normalize('NFKC', texts[0]) for run in marked)
            result[key] = count + holds, notes
    pages = {rowid: (ident, score) for rowid, score, ident in match['rows']} if match else {}
    if query and pages:
        # The tokenizer of the pages drops a sign such as '℃' and keeps the wide digits, so only the numbers select the pages.
        query = quantity_match(wanted, term, units=False)
        numbers = pages.keys() & {row[0] for row in db.execute(
            'SELECT rowid FROM discovery_fts WHERE discovery_fts MATCH ?', (f'{WORD_COLUMNS} : ({query})',))}
        for rowid, *texts in db.execute(
                'SELECT rowid,title,metadata_text,content FROM discovery_record WHERE rowid IN (SELECT value FROM json_each(?))',
                (json.dumps(sorted(numbers)),)):
            result['discovery', pages[rowid][0], None] = explain(dict(kind='discovery'), wanted, [text for text in texts if text])
    if marked:
        # The page search keeps the sound marks, so each row of the typed words holds them.
        for ident, score in pages.values():
            count, notes = result.get(('discovery', ident, None), (0, {}))
            result['discovery', ident, None] = count + (score >= TYPED_TIER / 4), notes
    return result


# The rank of a match gives 1/(RANK_BASE+rank) points, so lists with values of different scales join.
RANK_BASE = 60
FIRST_MATCHES = 1_000     # a list of word matches first reads the identity of this number of them, or of all matches of a longer page
# States of a source that repeat for the same query and the same files.
REPEATABLE = {'kind-unsupported', 'unsupported-mode', 'discovery-unavailable', 'discovery-filter-unsupported', 'annotation-filter-unsupported',
              'media-annotation-filter-unsupported', 'private-annotation-filter-unsupported', 'private-filter-unsupported',
              'private-semantic-unsupported', 'semantic-off', 'semantic-missing', 'semantic-definition',
              'semantic-files', 'semantic-filter-unsupported', 'missing',
              # The version of the source holds the state of each model, so a page continues while these states stay.
              'vector-models-incomplete'}


class Ranking:
    """The complete order of the matches of one source.

    keys holds (kind, ID, revision) in the order of the points. The role of a page needs its text, so the class reads
    the roles only as far as a caller asks. A contents page or an index page then gets a quarter of its points.
    exact holds (count, entries of match_explanation) by key. A match with a higher count of exact quantities comes first.
    named holds (level, text of match_explanation) by key of the records that the request names. The first of them with the
    highest level comes before the other matches with the same count, and the others win a tie.
    share(db, keys) gives the part of the request words that each match holds. It decides the other ties, also as far as a
    caller asks. Without it, the kind and the ID decide.
    """

    def __init__(self, points, pages, private=(), exact=None, named=None, share=None, order=None):
        self.explained, self.named, self.share, self.settled = exact or {}, named or {}, share, 0
        count = lambda key: self.explained.get(key, (0,))[0]
        level = lambda key: self.named.get(key, (0,))[0]
        place = lambda key, value: (((-count(key) if self.explained else 0), -value, -level(key)), key[0], str(key[1]), key[2] or 0, key)
        self.order = sorted([place(key, value) for key, value in points.items()]) if order is None else order       # a server gives the complete order
        chosen = [row for row in self.order if row[4] in self.named] if self.named and order is None else ()
        if chosen:
            best = min(chosen, key=lambda row: (row[0][0], row[0][2], row))
            self.order.remove(best)
            self.order.append(place(best[4], max(points.values()) + 1))
            self.order.sort()
        self.first = sum(row[0][0] < 0 for row in self.order) if self.explained else 0      # the matches with an exact quantity
        self.short = False          # the first rows of a server order end before the last asked place
        self.order += [((0, 0.0, 0), 'private', str(key[1]), key[2] or 0, key) for key in private]
        self.pages = pages          # discovery ID -> (row number, score)
        self.position, self.later, self.final, self.roles = 0, [], [], {}
        self.words, self.similarity, self.hits, self.match, self.index = {}, {}, None, None, None
        self.word_rules = {}        # key -> the word rule of the match
        self.beyond = 0             # the word matches after the last one of the order. Another search reads them for a later page
        self.corrected = ()         # the keys of the matches of the corrected text
        # A search with further models: (label, similarity by key in the order of the model) of each answering model, and
        # the place of each word match in its list.
        self.models, self.word_places = [], {}
        self.little = None          # (reason, kinds) of a search that finds little with the model of the knowledge base
        self.lock = threading.Lock()

    def __len__(self):
        return len(self.order) + self.beyond

    def reaches(self, count):
        """True when the order holds each of the first count places."""
        return not self.beyond or count <= len(self.order)

    def movable(self, row):
        return row[1] == 'discovery' and self.pages[row[4][1]][1] != 1.0

    def settle(self, db, count):
        """Put the matches with equal points in the order of their share, to the end of the tie that holds the place count."""
        start = end = self.settled
        while end < len(self.order) and (end < count or end > start and self.order[end][0] == self.order[end - 1][0]):
            end += 1
        rows = self.order[start:end]
        tied = [row[4] for row, *near in zip(rows, [None, *rows], [*rows[1:], None]) if any(other and other[0] == row[0] for other in near)]
        if tied:
            share = self.share(db, tied)        # an interruption here leaves the ranking as it is
            self.order[start:end] = sorted(rows, key=lambda row: (row[0], -share.get(row[4], 0), row[1:4]))
        self.settled = end

    def advance(self, db, count):
        """Fix the first count places."""
        from discovery import ROLE_TEXT, page_roles
        with self.lock:
            count = min(count, len(self.order))
            while len(self.final) < count:
                if self.share and self.settled <= self.position < len(self.order):
                    self.settle(db, self.position + max(20, min(200, count - len(self.final))))
                row = self.order[self.position] if self.position < len(self.order) else None
                if self.short is None and (row is None or self.settled == len(self.order) and self.share):
                    self.short = True
                    return
                if row is None or self.later and self.later[0] < row:
                    self.final.append(heappop(self.later))
                    continue
                if self.movable(row):
                    rowid = self.pages[row[4][1]][0]
                    if rowid not in self.roles:
                        ahead = self.order[self.position:self.position + max(20, min(200, count - len(self.final)))]
                        rowids = [self.pages[item[4][1]][0] for item in ahead if self.movable(item)]
                        found = page_roles(db, rowids, (self.match or {}).get('role_text', ROLE_TEXT))      # an interruption here leaves the ranking as it is
                        self.roles.update(dict.fromkeys(rowids, '') | found)
                    if self.roles[rowid]:
                        heappush(self.later, ((row[0][0], row[0][1] * 0.25, *row[0][2:]), *row[1:]))
                        self.position += 1
                        continue
                self.final.append(row)
                self.position += 1


# The last complete orders, so that the next page of a query needs no new search.
RANKINGS = OrderedDict()
RANKING_ROWS = 1_500_000
_RANKING_LOCK = threading.Lock()


def _known_ranking(key):
    with _RANKING_LOCK:
        if key in RANKINGS:
            RANKINGS.move_to_end(key)
            return RANKINGS[key]
    return None


def _keep_rankings(kept):
    """Keep every order of one search. The limits remove orders of earlier searches only, the oldest first."""
    with _RANKING_LOCK:
        for key, value in kept.items():
            RANKINGS[key] = value
            RANKINGS.move_to_end(key)
        while len(RANKINGS) > len(kept) and (
                len(RANKINGS) > 16 or sum(
                    len(row[0]) * max(1, len(getattr(row[0], 'models', ()))) for row in RANKINGS.values()) > RANKING_ROWS):
            RANKINGS.popitem(last=False)


def _vector_stamp(db, names=()):
    """The model, its absent files and the vector file that a ranking with vectors depends on. names adds further models."""
    local_models = option_settings()
    settings = local_models.settings()
    filename = db.execute('PRAGMA database_list').fetchone()[2]
    if not settings['vectors'] or not filename:
        return None
    def stamp(record):
        path = Path(record['index'])
        return [record['model'], record['digest'], record['size'], record['full_size'],
                _file_revision(path) if path.is_file() else None, local_models.missing_files(record)]
    try:
        result = stamp(local_models.vector_model(settings, filename))
    except ValueError as error:
        result = ['error', str(error)]
    return result + [[*stamp(row), row['weight']] if 'digest' in row else [row['model'], row['reason']]
                     for row in (local_models.further_models(settings, filename, names) if names else ())]


def record_key(kind, ident, revision):
    """The identity of a match. A media record has one identity for its text and for its picture."""
    return kind, ident, None if kind == 'media' else revision


NAME, TEXT = 'name equals the request', 'text equals the request'


def named_records(db, term, stopped=lambda: False):
    """The records whose name or complete text equals the request: {key: (level, text of match_explanation)}.

    Level 2: the name of a statement, a passage or a resource, a name of the subject of a fact, and an equal text. Level 1:
    another name of a fact, and the title of a figure. The names come from the search index, and the texts from the source.
    """
    from discovery import form_entities
    from search_index import named_keys
    text = _normalize(term.replace('\0', ' ').strip().strip('"'))
    words = WORD.findall(text)
    index, _, changes = search_index._open_layers(db) if words else (None, None, None)
    if index is None:
        return {}
    # The phrase of one frequent word stands in many texts, so a text with one word has to begin with it.
    phrase = '{title body} : ' + ('^' if len(words) == 1 else '') + '"' + ' '.join(words) + '"'
    named, found = set(), {}
    try:
        index.set_progress_handler(lambda: int(stopped()), 1000)
        for number in (0, 1) if changes is not None else (0,):
            with changes.reader(stopped) if number else nullcontext(index) as layer:
                if layer is None:
                    raise sqlite3.OperationalError('interrupted')
                gone = changes.gone if changes is not None and not number else ()
                named.update(row for row in named_keys(layer, db, text) if row not in gone)
                for row in layer.execute('SELECT m.kind,m.ident,m.revision FROM search_fts JOIN search_meta m ON m.rowid=search_fts.rowid '
                                         'WHERE search_fts MATCH ?', (phrase,)):
                    if tuple(row) not in gone:
                        found.setdefault(row[0], set()).add(row[1])
    finally:
        index.close()
    register_normalized(db)
    tables, result = _tables(db), {}
    if len(words) == 1 and 'kb_fact' in tables:
        written = ' '.join(term.split()).strip('"')
        found['fact'] = {row[0] for row in db.execute('SELECT fact_id FROM kb_fact WHERE object IN (SELECT value FROM json_each(?))', (
            json.dumps(sorted({written, written.lower(), written.capitalize()})),))}
    for kind, (table, key, column, level) in dict(
            statement=('source_statement', 'statement_id', 'statement_text', 2), passage=('src_source_passage', 'passage_id', 'summary', 2),
            fact=('kb_fact', 'fact_id', 'object', 2), media=('media_reference', 'media_reference_id', 'title', 1)).items():
        if found.get(kind) and table in tables:
            literal = " AND object_kind='literal'" if kind == 'fact' else ''
            for ident, in db.execute(f'SELECT {key} FROM {table} WHERE {key} IN (SELECT value FROM json_each(?)) AND normalized({column})=?{literal}',
                                     (json.dumps(sorted(found[kind])), text)):
                result[kind, ident, None] = level, TEXT
    if found.get('resource') and 'resource_revision' in tables:
        for ident, revision, name in db.execute(
                'SELECT resource_id,revision,normalized(title)=?1 FROM resource_revision LEFT JOIN source_statement USING(statement_id) '
                'WHERE resource_id IN (SELECT value FROM json_each(?2)) AND (normalized(title)=?1 OR normalized(statement_text)=?1)',
                (text, json.dumps(sorted(found['resource'])))):
            result['resource', ident, revision] = 2, NAME if name else TEXT
    facts = [ident for kind, ident, _ in named if kind == 'fact']
    entities = form_entities(db, text, tables) if facts else ()
    subjects = {row[0] for row in db.execute(
        'SELECT fact_id FROM kb_fact WHERE fact_id IN (SELECT value FROM json_each(?)) AND subject IN (SELECT value FROM json_each(?))',
        (json.dumps(facts), json.dumps(sorted(entities))))} if entities else set()
    for kind, ident, revision in named:
        level = 2 if kind != 'fact' or ident in subjects else 1
        if level > result.get(record_key(kind, ident, revision), (0,))[0]:
            result[record_key(kind, ident, revision)] = level, NAME
    return result


def written_words(text):
    """The words of a text. A word in a script without spaces keeps its marks, because WORD ends at such a mark."""
    text = ''.join(char if not UNSPACED_SCRIPT.match(char) or char.isalnum() or unicodedata.category(char)[0] == 'M' else ' '
                   for char in text)
    return re.findall(f'(?:[^\\W_]|{UNSPACED_SCRIPT.pattern})+', text)


def request_words(term):
    """The words of a request that name its subject, each one time. A question word names none."""
    from discovery import QUESTION_WORDS
    return [word for word in dict.fromkeys(written_words(_normalize(term.replace('\0', ' ')))) if word not in QUESTION_WORDS]


def held_words(words, text):
    """The words that a text holds: each one that begins a word of the text. A plural also counts for its singular. A word in a
    script without spaces counts at each place of the text."""
    whole = _normalize(text)
    text = ' ' + ' '.join(WORD.findall(whole))
    return [word for word in words if ' ' + word in text or UNSPACED_SCRIPT.search(word) and word in whole
            or len(word) > 4 and word[-1] == 's' and ' ' + word[:-1] + ' ' in text + ' ']


def match_texts(ranking, db, keys):
    """The indexed texts of the matches of one source: {key: text}. A match that only the vectors found, and a match of the
    bounded fallback, has no text here."""
    hits = {key: ranking.words[key][1] for key in keys if key[0] != 'discovery' and key in ranking.words} if ranking.hits is not None else {}
    texts = {record_key(*key): ' '.join((*fields.values(), str(key[1])))
             for key, (fields, _) in ranking.hits.fields(db, hits.values()).items()} if hits else {}
    pages = {ranking.pages[key[1]][0]: key for key in keys if key[0] == 'discovery'}
    for rowid, *fields in db.execute('SELECT rowid,title,metadata_text,content FROM discovery_record WHERE rowid IN (SELECT value FROM json_each(?))',
                                     (json.dumps(sorted(pages)),)) if pages else ():
        texts[pages[rowid]] = ' '.join(filter(None, fields))
    return texts


def request_share(term):
    """The function share(ranking, db, keys) for the words of a request, or None for a request without a subject word.

    The share of a match is the sum of the weights of the request words that it holds. A rare word has a greater weight. A
    figure has the share 0, because its text is a short caption."""
    words = request_words(term)
    if not words:
        return None

    def share(ranking, db, keys):
        weights = word_weights(db, words)
        return {key: sum(weights[word] for word in held_words(words, text))
                for key, text in match_texts(ranking, db, keys).items() if key[0] != 'media'}
    return share


def word_coverage(term, matches, texts):
    """The statement for a page whose matches hold only a part of the request, or None.

    texts holds the text of each match. The function names the held words, as the request writes them without its case,
    in match_explanation.words_held. A request with
    fewer than three subject words, and a page with a match of each word, a corrected match or no word match, has no statement."""
    from search_index import ANY, ANY_BEGINNING
    words = request_words(term)
    notes = [match.get('match_explanation', {}) for match in matches]
    if len(words) < 3 or not matches or any(note.get('corrected') or note.get('words') not in (None, ANY, ANY_BEGINNING) for note in notes):
        return None
    typed = {_normalize(word): word.lower() for word in written_words(unicodedata.normalize('NFC', term))}
    held = [[typed.get(word, word) for word in held_words(words, text)] for text in texts]
    most = max(held, key=len)
    if len(most) == len(words):
        return None
    for note, own in zip(notes, held):
        note['words_held'] = own
    return dict(held=len(most), asked=len(words), text=(
        f'No match of this page holds each subject word of the request. The match with the most words holds {len(most)} of {len(words)}'
        + (f": {', '.join(most)}" if most else '') + '. A match can have another subject. match_explanation.words_held names the words of each match. '
        'A search with two or three words of the subject finds the records on it.'))


def word_weights(db, words):
    """The inverse document frequency of each word in the word index. A word that the index lacks has the greatest weight."""
    index, _, _ = search_index._open_layers(db)
    if index is None:
        return dict.fromkeys(words, 1.0)
    try:
        count = index.execute('SELECT max(rowid) FROM search_meta').fetchone()[0] or 1
        known = {word: index.execute('SELECT documents FROM search_term WHERE term=?', (word,)).fetchone() for word in words}
        return {word: math.log1p((max(0, count - (row[0] if row else 0)) + .5) / ((row[0] if row else 0) + .5)) for word, row in known.items()}
    finally:
        index.close()


def rank_source(db, lexical, match, vectors, filters, private, weight, exact=None, models=(), first=None, named=None, share=None):
    """Join the ordered lists of one source. Each list has its own ranks, because the scales of the scores differ.

    lexical holds (key, score, detail), match the pages of the word search, vectors (kind, ID, revision, similarity) or
    None. weight is the weight of a word rank beside the weight 1 of a vector rank. exact comes from exact_matches.

    first holds the place, 0 or 1, of the keys that come before each other match without an exact quantity: 1 for a match of a
    corrected text, 0 for a match of a stored word that this text replaces.

    models holds (label, weight, kinds, vectors) of each answering model of a search with further models, the model of the
    knowledge base first. The models that hold vectors of one kind share the weight 1 in the ratio of their weights. Only
    the places count, because the similarities of two models have no common scale.

    named comes from named_records and share from request_share. Without them, the order holds the points, the kind and the ID.
    """
    pages, words, copies = {}, {}, {}
    if isinstance(vectors, ServerOrder):
        for key, score, detail in lexical:
            words.setdefault(key, (score, detail))
        pages = {ident: (rowid, score) for rowid, score, ident in match['rows']} if match else {}
        for key, *_, number in vectors.rows:
            if number is not None:
                pages.setdefault(key[1], (number, 0.0))
        order = [((-count, -points, -level), key[0], str(key[1]), key[2] or 0, key) for key, points, count, level, *_ in vectors.rows[:vectors.shown]]
        ranking = Ranking({}, pages, private, exact, named, share and (lambda source, keys: share(ranking, source, keys)), order)
        ranking.words, ranking.first, ranking.beyond = words, vectors.first, vectors.total - vectors.shown
        ranking.short = None if ranking.beyond else False
        ranking.similarity = {row[0]: row[4] for row in sorted((row for row in vectors.rows if row[5] is not None), key=lambda row: row[5])}
        return ranking
    answers = models or ([(None, 1, None, vectors)] if vectors is not None else [])
    for key, score, detail in lexical:
        words.setdefault(key, (score, detail))
    known = None
    if answers and (match and match['rows'] or any(row[0] == 'discovery' for *_, rows in answers for row in rows)):
        from discovery import page_keys
        known = page_keys(db, filters)
    for rowid, score, ident in match['rows'] if match else ():
        pages[ident] = rowid, score
        if known is not None and ident in known and known[ident][2] is not None:
            copies.setdefault(known[ident][2], ident)
    lists = [(weight, [key for key, _, _ in lexical]), (weight, [('discovery', ident, None) for ident in pages])]
    points, places = joined_points(lists, RANK_BASE + 1), {}
    if models:
        for _, keys in lists:
            for place, key in enumerate(keys, 1):
                places.setdefault(key, place)
    totals = {}
    for _, value, kinds, _ in answers:
        for kind in kinds or ():
            totals[kind] = totals.get(kind, 0) + Fraction(value)        # a sum of floats can exceed the largest float
    found = []          # (label, similarity by key) of each answering model
    for label, value, _, rows in answers:
        similarity = {}
        for kind, ident, revision, near in rows:
            if kind == 'discovery':
                page = known.get(ident)
                if page is None:
                    continue            # removed, excluded, or outside the filters
                if page[2] is not None:
                    ident = copies.setdefault(page[2], ident)
                    key = kind, ident, None
                    page = known[ident]
                else:
                    key = kind, ident, revision
                if ident not in pages:
                    pages[ident] = page[0], 0.0
            else:
                key = record_key(kind, ident, revision)
            if key not in similarity:
                similarity[key] = round(near, 6)
        shares = {kind: float(Fraction(value) / total) for kind, total in totals.items()}       # one answering model has the share 1
        for place, key in enumerate(similarity, RANK_BASE + 1):
            points[key] = points.get(key, 0) + shares.get(key[0], 1) / place
        found.append((label, similarity))
    if first:
        # The places change and the values stay, so the order across several sources compares the same values as before.
        # The small part keeps two equal values in the new order.
        values = sorted(points.values(), reverse=True)
        order = sorted(points, key=lambda key: (first.get(key, 2), -points[key], key[0], str(key[1]), key[2] or 0))
        points = {key: value - place * 1e-15 for place, (key, value) in enumerate(zip(order, values))}
    named = {key: value for key, value in (named or {}).items() if key in points}
    ranking = Ranking(points, pages, private, exact, named, share and (lambda source, keys: share(ranking, source, keys)))
    ranking.words, ranking.word_places = words, places
    # A record that only a further model finds has no similarity of the model of the knowledge base.
    ranking.similarity = found[0][1] if vectors is not None else {}
    ranking.models = found if models else []
    return ranking


def search_bounded(databases,catalog,args,dispatch,records,providers,observe):
    """Order every match, then read the records and the links of one page only."""
    from discovery import QUESTION_WORDS, describe_discoveries, match_discoveries
    from search_index import ANY, ANY_BEGINNING, bounded_fallback, read_changes

    page_size=args['page_size'];offset=args.get('offset',0);link_offset=args.get('link_offset',0)
    count=min(args.get('_rows',2**63),page_size or 2**63)       # matches of this reply; page_size 0 asks for each one
    for name,value in (('offset',offset),('link_offset',link_offset)):
        if type(value) is not int or value<0:
            raise ValueError(name+' must be a nonnegative integer')
    term=args.get('term','')
    if not isinstance(term,str):
        raise ValueError('term must be a string')
    mode=args.get('mode') or 'auto'       # default_mode gives the mode of each source for a query without a mode
    if mode not in SEARCH_MODES:
        raise unsupported('unsupported search mode','mode',[mode],SEARCH_MODES)
    requested_kinds=args.get('kinds') or ([args['kind']] if args.get('kind') else None)
    wrong=[kind for kind in requested_kinds or () if kind not in SEARCH_KINDS]
    if wrong:
        raise unsupported('unsupported search kind','kinds' if args.get('kinds') else 'kind',wrong,(*SEARCH_KINDS,'rule (alone)'))
    annotation_filters=checked_annotation_filters(args.get('annotation_filters',{}))
    if annotation_filters and requested_kinds and 'fact' not in requested_kinds:
        raise ValueError('structured annotation filters require fact records')
    language=args.get('language')
    if language is not None and (not isinstance(language,str) or len(language)>63 or
            not re.fullmatch(LANGUAGE_TAG,language)):
        raise ValueError('language must be a BCP 47 language tag')
    if args.get('subject') is not None and (not isinstance(args['subject'],str) or len(args['subject'])>256):
        raise ValueError('subject must be a string of at most 256 characters')
    vector_limit=args.get('vector_limit',VECTOR_ROWS)
    if type(vector_limit) is not int or vector_limit<1:
        raise ValueError('vector_limit must be a positive integer')
    vector_models=args.get('vector_models') or []
    if type(vector_models) is not list or any(not isinstance(name,str) or not name for name in vector_models):
        raise ValueError('vector_models must contain nonempty strings')
    if vector_models and args.get('mode') not in {None,'','semantic','hybrid'}:
        raise ValueError('vector_models needs mode hybrid, mode semantic or no mode')
    if 'role_text' in args:
        try:
            count_limit(args['role_text'])
        except ValueError:
            raise ValueError('role_text must be 0 for no limit or a positive integer') from None
    if 'common_documents' in args and (type(args['common_documents']) is not int or args['common_documents']<0):
        raise ValueError('common_documents must be 0 for every match or a positive integer')
    media_types=args.get('media_types') or []
    checked_media_types(media_types)
    requested=args.get('_requested',list(args.get('sources') or []))
    selected=list(args.get('sources') or catalog)
    seconds=args.get('_seconds',SEARCH_SECONDS)
    deadline=math.inf if seconds is None else time.monotonic()+seconds
    cancel_event=args.get('_cancel_event')
    def cancelled():
        return cancel_event is not None and cancel_event.is_set()
    def stopped():
        return time.monotonic()>=deadline or cancelled()
    source_deadline,source_seconds=[deadline],[seconds]
    def source_stopped():
        return stopped() or time.monotonic()>=source_deadline[0]
    @contextmanager
    def limited(connections,stop):
        for connection in connections:
            connection.set_progress_handler(lambda:int(stop()),1000)
        try:
            yield
        finally:
            for connection in connections:
                connection.set_progress_handler(None,0)

    def word_matches(db,alias,local_args,question=False):
        """Return the ordered word matches, the Hits object of an index and the state."""
        # A question has words that no record holds together. The joined search takes any subject word at once; the mode
        # auto takes any subject word when no earlier word rule finds a record.
        if question: local_args={**local_args,'mode':'question'}
        hits,state=search_index.match_keys(db,alias,local_args,source_deadline[0],changes=True)
        if state.get('index') not in {'ready','stale-with-changes','cancelled','deadline-exceeded'}:
            cause=state.get('index','unavailable')
            if local_args.get('annotation_filters'):
                return [],None,dict(kb=alias,index=cause,outcome='incomplete',count=0,has_more=False,
                                    reason='structured annotation filters require a ready search index'),{}
            rows,fallback=bounded_fallback(db,alias,local_args,source_deadline[0])
            if fallback.get('reason'):
                fallback['fallback_reason']=fallback['reason']
            fallback.update(index_cause=cause,reason=f'search index is {cause}; bounded read-only fallback used')
            rows.sort(key=lambda row:(row['score'],row['kind'],str(row['id']),row.get('revision') or 0))
            word_rules={record_key(row['kind'],row['id'],row.get('revision')):row['words'] for row in rows if 'words' in row}
            return ([(record_key(row['kind'],row['id'],row.get('revision')),row['score'],row['matches']) for row in rows],
                    None,fallback,word_rules)
        if language and language.casefold()!='und' and state.get('index') in {'ready','stale-with-changes'}:
            unknown,_=search_index.match_keys(db,alias,{**local_args,'language':'und','_counted':None},source_deadline[0],changes=True)
            if unknown.total: state['language_unknown']=unknown.total
        return ([(record_key(*row[2:5]),row[5],row) for row in hits.rows],hits,state,
                {record_key(*key):rule for key,rule in hits.rules.items()})

    files=args.get('_files') or {}      # alias -> file of each configured local source
    word_holders={}         # (alias, word) -> the answer of word_held
    spellings={}            # word -> the alias of a configured source that holds it, or None
    def spelled(word,late):
        if word not in spellings: spellings[word]=search_recovery.spelled({alias:path for alias,path in files.items() if alias not in selected},word,late)
        return spellings[word]
    typing_errors={}        # (word, similar word) -> True when the configured sources hold the word as a typing error
    def typing_error(word,other,late):
        if (word,other) not in typing_errors: typing_errors[word,other]=search_recovery.typing_error(files,word,other,late)
        return typing_errors[word,other]
    def word_held(other,word,late,step_end):
        """True when a searched source holds a word, False when it does not, and None without a complete answer."""
        info=catalog.get(other,{});ask=dict(term=word,mode='auto',_cancel_event=cancel_event)
        if other in PROVIDERS and other not in catalog:
            state,rows=provider_matches(other,(providers or {}).get(other),{**ask,'access':args.get('access')},None,late)
            return bool(rows) or (None if state['outcome']=='incomplete' else False)
        if other not in databases: return False         # this reply does not search the source
        with limited([databases[other]],late):
            if 'private_records' in info.get('tools',[]):
                return bool(dispatch(databases,'private_candidates',{'term':word,'kb':other,'limit':1})['result'])
            held=search_recovery.holds_word(databases[other],word,late)
        if held is None and not late():
            kinds=sorted(search_recovery.supported_kinds(info)-{'discovery','private'})
            rows,state=bounded_fallback(databases[other],other,dict(ask,kinds=kinds),step_end) if kinds else ([],dict(outcome='complete'))
            held=bool(rows) or (False if state['outcome'].startswith('complete') else None)
            if not held and 'discovery_record' in info.get('tools',[]):
                found,state=match_discoveries(databases[other],{'query':word,'mode':'auto','_cancel_event':cancel_event},step_end,catalog_order=True)
                held=bool(found and found['rows']) or (held if state['outcome']=='complete' else None)
        return held

    def other_versions(alias):
        """The other sources of the request with their versions. A correction depends on their words, and on the word index of
        each configured file."""
        return [*([other,args.get('_versions',{}).get(other)] for other in selected if other!=alias),
                *([other,_file_revision(index) if (index:=_cache_path(path)).is_file() else None] for other,path in files.items())]

    def search_source(db,alias,info,earlier=None,window=None):
        """Return the ranking and the state of one source. A list of word matches alone can hold its first ones only. earlier is
        the ranking of these first matches: its Hits.counted then gives the next ones without a new read of the matches."""
        supported={kind for op,kind in TOOLS.items() if op in info.get('tools',[]) and kind in {'statement','passage','fact','resource'}}
        if 'media_record' in info.get('tools',[]):supported.add('media')
        pages_known='discovery_record' in info.get('tools',[])
        wants=lambda kind:requested_kinds is None or kind in requested_kinds
        word_kinds=sorted(kind for kind in supported if wants(kind))
        local_args={**args,'kinds':word_kinds}
        for name in ('kind','offset','page_size'):
            local_args.pop(name,None)
        parts=[]                # (index name, outcome) of each part of the search
        causes=[];fallback_reasons=[];reasons={}
        def skip(index,reason):
            parts.append((index,'incomplete'));reasons[index]=reason
        unsupported=sorted(set(requested_kinds or ())-search_recovery.supported_kinds(info))
        if unsupported and '_server' in info:
            skip('kind-unsupported','the copy postgresql gives no records of the kinds '+', '.join(unsupported)+
                 '. The route sqlite and an offline copy search them')
        elif unsupported and set(unsupported)==set(requested_kinds):
            # A source without page records has its own state for the kind discovery.
            if unsupported!=['discovery']: skip('kind-unsupported','the source holds no records of the kinds '+', '.join(unsupported))
        else: unsupported=[]
        filters={key:args[key] for key in ('source_id','edition_id','source_kind','language','discovery_status','text_status')
                 if key in args}
        match=discovery_state=None
        if not pages_known and requested_kinds is not None and 'discovery' in requested_kinds:
            discovery_state=dict(index='discovery-unavailable',outcome='incomplete',count=0,
                                 reason='discovery records are unavailable for this source')
        elif pages_known and wants('discovery') and annotation_filters:
            discovery_state=dict(index='annotation-filter-unsupported',outcome='incomplete',count=0,
                                 reason='structured annotation filters apply to fact records')
        elif pages_known and wants('discovery') and args.get('subject'):
            discovery_state=dict(index='discovery-filter-unsupported',outcome='incomplete',count=0,
                                 reason='page records hold no subject, so the subject filter leaves them out')
        elif pages_known and wants('discovery') and mode!='semantic':
            query=term.strip();page_mode='auto' if mode=='hybrid' else mode
            if mode=='prefix' and query and not query.endswith('*'):
                query+='*'
            if mode=='auto' and len(query)>1 and query[0]==query[-1]=='"':
                page_mode='phrase'
            if mode=='typo' or mode=='wildcard' and ('?' in query or query.count('*')!=1 or not query.endswith('*')):
                discovery_state=dict(index='unsupported-mode',outcome='incomplete',count=0,
                    reason='discovery search accepts plain text for automatic, exact, phrase and substring queries; prefix or one terminal wildcard is supported')
            else:
                if mode not in {'prefix','wildcard'}:
                    query=query.rstrip('* ') or query
                page_args={**filters,'query':query,'mode':page_mode,'_cancel_event':cancel_event}
                match,discovery_state=match_discoveries(db,page_args,source_deadline[0],catalog_order=True)
                if language and language.casefold()!='und' and match is not None:
                    unknown,_=match_discoveries(db,{**page_args,'language':'und'},source_deadline[0],catalog_order=True)
                    if unknown and unknown['rows']: discovery_state['language_unknown']=len(unknown['rows'])
        if discovery_state is not None:
            parts.append((discovery_state.get('index','unavailable'),
                          'complete' if discovery_state.get('outcome')=='complete' else 'incomplete'))
        private=[]
        if 'private_records' in info.get('tools',[]) and wants('private'):
            if annotation_filters:
                skip('private-annotation-filter-unsupported','structured annotation filters are unavailable for private records')
            elif mode=='semantic':
                skip('private-semantic-unsupported','private record content does not support semantic retrieval')
            elif args.get('language') or args.get('subject'):
                skip('private-filter-unsupported','language and subject filters are unavailable for private records')
            else:
                with limited([db],source_stopped):
                    rows=dispatch(databases,'private_candidates',{**local_args,'kb':alias,'limit':2**63-1})['result']
                private=[('private',row['record_id'],row['revision']) for row in rows]
                parts.append(('bounded-private-scan','complete'))
                reasons['bounded-private-scan']='private record content uses a bounded read-only scan'
        if annotation_filters and 'media' in word_kinds:
            skip('media-annotation-filter-unsupported','structured annotation filters apply to fact records')
        lexical,hits,lexical_state,word_rules=[],None,dict(kb=alias,index='skipped',count=0,has_more=False),{}
        corrected,fixed=None,None       # the state of the correction, and the matches of the corrected text
        compared=False                  # True when the reply depends on the words of the other sources
        similar={}                      # typed word with a correct spelling -> the nearest word of this source
        def whole(rules):
            """The keys of the word rules that say: the record holds each word of the text."""
            return {key for key,rule in rules.items() if rule not in {ANY,ANY_BEGINNING}}
        def correct():
            """Search the nearest stored words for the words of the request that the source does not hold."""
            nonlocal corrected,fixed
            if getattr(db,'partial',None): return           # an unfinished count proves no absent word
            if '"' in term or not term.strip() or args.get('_typed') or whole(word_rules) or match and whole(match['rules']):
                return
            now=time.monotonic();step_end=now+max(0,source_deadline[0]-now)/4
            late=lambda:source_stopped() or time.monotonic()>=step_end
            partly,absent,unsure=None,{},[]
            def searched_elsewhere(word):
                """True when another searched source holds the word or gives no complete answer."""
                nonlocal compared
                compared=True
                silent=[]
                for other in selected:
                    if other==alias: continue
                    if word_holders.get((other,word)) is None:
                        try: word_holders[other,word]=word_held(other,word,late,step_end)
                        except (OSError,ValueError,KeyError,sqlite3.Error): word_holders[other,word]=None
                    if word_holders[other,word]: return True
                    if word_holders[other,word] is None: silent.append((other,word))
                unsure.extend(silent)
                return bool(silent)
            def elsewhere(word,other):
                """True when another source holds the word and not as a typing error of the similar word other. The mode typo asks for
                similar words, so it reads the searched sources only."""
                if searched_elsewhere(word): return True
                if mode=='typo' or not spelled(word,late) or typing_error(word,other,late): return False
                similar[word]=other
                return True
            def undecided():
                """The state of a request whose words another searched source did not judge."""
                other,word=unsure[0]
                return dict(typed=term,matches=0,_stopped=True,reason=(
                    f'the source {other} gave no complete answer for the word "{word}", so no word gets a correction; '
                    f'sources ["{alias}"] searches this source alone'))
            for stored in (False,True):
                # A second word can be a rare stored word, but only a text with an absent word gets this step.
                try:
                    with limited([db],late):
                        found=search_recovery.corrected_words(db,term,late,stored,elsewhere)
                except sqlite3.OperationalError as error:
                    if not interrupted(error): raise
                    found=None
                if found is None:
                    corrected=corrected or dict(typed=term,matches=0)
                    corrected.update(_stopped=True,reason='the time limit ended the comparison of the typed words with the stored words')
                    break
                if unsure:
                    corrected=undecided()
                    return
                text,used,others=found
                if not used or corrected and text==corrected['searched']: break
                rows,own_hits,own_state,rules=(word_matches(db,alias,{**local_args,'term':text,'mode':'auto'}) if word_kinds else
                                               ([],None,{},{}))
                own_match,page_state=None,{}
                if pages_known and wants('discovery') and not annotation_filters and not args.get('subject'):
                    own_match,page_state=match_discoveries(db,{**filters,'query':text,'mode':'auto','_cancel_event':cancel_event},
                                                           source_deadline[0],catalog_order=True)
                page_rows=own_match['rows'] if own_match else []
                full,full_pages=whole(rules),whole(own_match['rules']) if own_match else ()
                answer=dict(typed=term,searched=text,words=used,**(dict(alternatives=others) if others else {}),matches=0)
                for part in (own_state,page_state):
                    if part.get('outcome','complete')!='complete' and part.get('reason'):
                        answer.update(reason=part['reason'],_stopped=True)
                keep,pages=[row for row in rows if row[0] in full],[row for row in page_rows if row[0] in full_pages]
                value=lambda keep,pages:(dict(answer,matches=len({row[0] for row in keep})+len(pages)),
                                         (keep,own_hits,rules,pages,own_match,page_state,held))
                held=set()          # the matches of the stored words that the corrected text replaces
                if not stored: absent=used
                for word in used.keys()-absent.keys():
                    if word_kinds: held|={row[0] for row in word_matches(db,alias,{**local_args,'term':word,'mode':'auto'})[0]}
                    if page_state:
                        typed_pages,_=match_discoveries(db,{**filters,'query':word,'mode':'auto','_cancel_event':cancel_event},
                                                        source_deadline[0],catalog_order=True)
                        held|={('discovery',row[2],None) for row in (typed_pages or {}).get('rows',())}
                if keep or pages:
                    corrected,fixed=value(keep,pages)
                    return
                corrected=corrected or answer
                partly=partly or value(rows,page_rows)
            # Records with some of the corrected words follow only when the typed text gives no record at all.
            if partly and mode!='typo' and not lexical and not (match and match['rows']) and (partly[1][0] or partly[1][3]) and not any(
                    searched_elsewhere(word) for word in dict.fromkeys(re.findall(r'[^\W_]+',term)) if _normalize(word) not in QUESTION_WORDS):
                corrected,fixed=partly
            elif unsure: corrected=undecided()
        def join():
            """Put the matches of the corrected text before the other matches of the typed text. Return the places of rank_source."""
            nonlocal lexical,hits,word_rules,match,discovery_state
            keep,own_hits,rules,pages,own_match,page_state,held=fixed
            keys={row[0] for row in keep}|{('discovery',row[2],None) for row in pages}
            if keep:
                lexical=keep+[row for row in lexical if row[0] not in keys]
                word_rules={**word_rules,**{key:rule for key,rule in rules.items() if key in keys}}
                if hits is None: hits=own_hits
                else:
                    typed,new=(value if isinstance(value,dict) else {None:value} for value in (hits.tokens,own_hits.tokens))
                    hits=type(hits)(hits.rows,'auto',own_hits.term,
                              {name:[*typed.get(name,typed.get(None,())),*new.get(name,())] for name in {None,*typed,*new}},
                              {**hits.rules,**own_hits.rules})
            if pages:
                chosen={row[0] for row in pages}
                before=match or dict(rows=[],rules={})
                match={**own_match,'rows':pages+[row for row in before['rows'] if row[0] not in chosen],
                       'rules':{**before['rules'],**{row:rule for row,rule in own_match['rules'].items() if row in chosen}}}
                if discovery_state is not None and discovery_state.get('index')=='unsupported-mode':
                    # The pages have an answer now: the search of the corrected text in the mode auto.
                    parts[:]=[part for part in parts if part[0]!='unsupported-mode']
                    named={rule for row,rule in own_match['rules'].items() if row in chosen}
                    discovery_state=dict(page_state,count=len(pages),
                                         words={rule:count for rule,count in page_state.get('words',{}).items() if rule in named})
                    parts.append((page_state.get('index','unavailable'),'complete' if page_state.get('outcome')=='complete' else 'incomplete'))
            return {**dict.fromkeys(held,0),**dict.fromkeys(keys,1)}
        if mode=='typo': correct()
        if word_kinds and mode!='semantic':
            word_args={**local_args,'mode':'auto' if mode=='hybrid' else mode,'_page':offset+count}
            if mode=='auto' and offset+count<2**62 and not args.get('_identities') and not exact_first(term) and not (match and match['rows']):
                # No other list joins the word matches, so their order is the order of the reply.
                # Each longer list holds two times the matches of the list before it, so a walk through all pages stays short.
                word_args['_window']=max(FIRST_MATCHES,offset+count,2*len(earlier.order) if earlier else 0)
                # The row numbers of an earlier collection change with each call, so only the index of a file serves the next call.
                if earlier and earlier.hits is not None and not hasattr(db,'open_index'): word_args['_counted']=getattr(earlier.hits,'counted',None)
            lexical,hits,lexical_state,word_rules=word_matches(db,alias,word_args,mode=='hybrid' and len(term.split())>=3)
            if lexical_state.get('index_cause'):
                causes.append(lexical_state['index_cause'])
                if lexical_state.get('fallback_reason'):
                    fallback_reasons.append(lexical_state['fallback_reason'])
            parts.append((lexical_state.get('index','unavailable'),
                          'complete' if lexical_state.get('outcome','complete')=='complete' else 'incomplete'))
        if lexical_state.get('counted') is not None:
            # The reply holds the matches that the server found up to the time limit. Their order and their records have some more time.
            source_deadline[0]=max(source_deadline[0],time.monotonic()+db.rest_seconds/2)
            reasons['deadline-exceeded']=lexical_state['reason']
        if mode in {'auto','hybrid'} and (not word_kinds or lexical_state.get('index') in {'ready','stale-with-changes'}): correct()
        first=join() if fixed else {};joined=None
        vectors=semantic_state=further=None;answers=[];vector_kinds=[]
        def first_records(near):
            """The matches with an exact quantity, and those that the request names. They come first."""
            exact=named=None
            if exact_first(term) and (lexical or near or match and match['rows']):
                # The order without the source text stays when this step reaches its part of the time.
                step_end=time.monotonic()+max(0,source_deadline[0]-time.monotonic())/2
                db.set_progress_handler(lambda:int(source_stopped() or time.monotonic()>=step_end),1000)
                try:
                    exact=exact_matches(db,term,exact_first(term),lexical,match,near)
                except sqlite3.OperationalError as error:
                    if not interrupted(error):
                        raise
                    skip('exact-order-incomplete','the time limit ended the comparison of the quantities with the source text')
                db.set_progress_handler(lambda:int(source_stopped()),1000)
            if earlier and earlier.beyond:
                named=earlier.named         # the same request on the same files
            elif term.strip() and not first and (lexical or near):
                step_end=time.monotonic()+max(0,source_deadline[0]-time.monotonic())/2
                late=lambda:source_stopped() or time.monotonic()>=step_end
                db.set_progress_handler(lambda:int(late()),1000)
                try:
                    named=named_records(db,term,late)
                except sqlite3.OperationalError as error:
                    if not interrupted(error):
                        raise
                    skip('name-order-incomplete','the time limit ended the comparison of the request with the names and the texts of the records')
                db.set_progress_handler(lambda:int(source_stopped()),1000)
            return exact,named
        if mode in {'semantic','hybrid'}:
            if language or args.get('subject') or annotation_filters:
                semantic_state=dict(index='semantic-filter-unsupported',outcome='incomplete',
                                    reason='language, subject and annotation filters apply to the word search')
            else:
                vector_kinds=word_kinds+(['discovery'] if pages_known and wants('discovery') else [])
                # The ranking of the word matches keeps the other half of the time.
                left=(source_deadline[0]-time.monotonic())/2
                step_end=time.monotonic()+left
                further=further_models(db,vector_models) if vector_models else None
                # A model without its files or its vectors takes no part of the time.
                waiting=[row for row in further or () if 'digest' in row and option_settings().vectors_ready(row)]
                words=None
                if hasattr(db,'nearest') and not (db.limited or vector_models or first or filters):
                    # A server joins the two orders in one statement, so it needs the first records before the vectors.
                    with limited([db],source_stopped): joined=first_records(set(vector_kinds))
                    left=(source_deadline[0]-time.monotonic())/2
                    keys=lambda found,number:{key:value[number] if type(value) is tuple else value for key,value in (found or {}).items()}
                    words=ServerWords([key for key,_,_ in lexical],[ident for _,_,ident in match['rows']] if match else [],weight,RANK_BASE,
                                      keys(joined[0],0),keys(joined[1],0),None if args.get('_identities') or offset+count>=2**62 else window or max(FIRST_MATCHES,2*(offset+count)))
                found,semantic_state=vector_search(db,term,vector_kinds,vector_limit,left/(1+len(waiting)),source_seconds[0],**(dict(words=words) if words else {}))
                if semantic_state['outcome']=='complete':
                    vectors=found
            if mode=='hybrid' and semantic_state['index'] in {'semantic-definition','semantic-files'}:
                semantic_state['reason']+=' The word search answers.'
            semantic_state['kb']=alias
            if further is not None:
                states=[semantic_state]
                if vectors is not None:
                    index=vector_file(db)
                    answers.append((semantic_state['model'],1,_file_kinds(index,vector_kinds)|{row[0] for row in vectors},vectors))
                for row in further:
                    if 'digest' in row:
                        # A model that needs less time leaves the rest to the next ones.
                        left=0 if cancelled() else (step_end-time.monotonic())/max(1,len(waiting))
                        waiting=[other for other in waiting if other is not row]
                        found,own=vector_search(db,term,vector_kinds,vector_limit,left,source_seconds[0],model=row)
                        if own['outcome']=='complete':
                            answers.append((row['model'],row['weight'],
                                            _file_kinds(row['index'],vector_kinds)|{item[0] for item in found},found))
                        own['weight']=row['weight']
                    else:
                        own=dict(model=row['model'],index=row['index'],outcome='incomplete',reason=row['reason'])
                    states.append(own)
                held=set().union(*(kinds for _,_,kinds,_ in answers))
                for own,(_,_,kinds,_) in zip([own for own in states if own['outcome']=='complete'],answers):
                    if held-kinds:
                        own['kinds_without_vectors']=sorted(held-kinds)
                further=states[1:]
                absent=[own for own in states if own['outcome']!='complete']
                if absent:
                    skip('vector-models-incomplete','; '.join(
                        f"{own.get('model','the model of the knowledge base')}: {own['reason'].rstrip('.')}" for own in absent))
                else:
                    parts.append(('ready','complete'))
            elif vectors is not None:
                parts.append(('ready','complete'))
            elif args.get('mode') or vector_models:
                # A query that names no mode gets the word search. The state semantic keeps the reason.
                skip(semantic_state['index'],semantic_state['reason'])
        with limited([db],source_stopped):
            if joined is None: exact,named=first_records([row for *_,rows in answers for row in rows] if answers else vectors)
            else: exact,named=joined
            if hits is not None and hits.total>len(hits.rows) and named:
                # The record that the request names comes first, and it can stand after the first matches.
                shown={row[0] for row in lexical}
                for level in sorted({level for level,_ in named.values()},reverse=True):
                    keys={key for key,(own,_) in named.items() if own==level}
                    if keys&shown: break
                    found,state=search_index.match_keys(db,alias,{
                        **word_args,'_window':None,'_counted':getattr(hits,'counted',None),'_any':bool({ANY,ANY_BEGINNING}&set(hits.rules.values())),'_records':[[kind,str(ident)] for kind,ident,_ in keys]},source_deadline[0],changes=True)
                    if state.get('index')!='ready': raise sqlite3.OperationalError('interrupted')
                    row=next((row for row in found.rows if record_key(*row[2:5]) in keys),None)
                    if row:
                        key=record_key(*row[2:5])
                        lexical.append((key,row[5],row));hits.rows.append(row)
                        hits.rules[row[2:5]]=word_rules[key]=found.rules[row[2:5]]
                        break
            ranking=rank_source(db,lexical,match,vectors,filters,private,weight if mode in {'semantic','hybrid'} else 1,
                                exact,answers,first,named,request_share(term))
        if not vector_models and args.get('mode') in {None,'','hybrid'} and re.search(r'[^\W_]',term) and not (
                language or args.get('subject') or annotation_filters):
            # The reply names the further models when the search finds little without them.
            by_word=lambda key:key in ranking.words or key[0]=='discovery' and ranking.pages[key[1]][1]>0
            words_found=bool(lexical or match and match['rows'])
            nearest=list(islice(ranking.similarity,NEAREST_CHECK))
            reason=None
            if semantic_state is None:
                reason=None if args.get('mode') or len(ranking) else 'The word search has no match.'
            elif vectors is None:
                if semantic_state['index'] in {'semantic-missing','semantic-files','semantic-definition','semantic-unavailable'}:
                    reason=f"The model {semantic_state.get('model','of the knowledge base')} gives no order."
            elif not nearest:
                reason=None if words_found else f"The model {semantic_state.get('model')} gives no record, and the word search has no match."
            elif not (words_found if weight==CODE_WEIGHT else any(map(by_word,nearest))):
                reason=f"None of the first {len(nearest)} records of {semantic_state.get('model')} holds a word of the query."
            if reason:
                ranking.little=reason,vector_kinds or word_kinds+(['discovery'] if pages_known and wants('discovery') else [])
        if hits is not None and ranking.short is False: ranking.beyond=hits.total-len(hits.rows)
        ranking.hits,ranking.match=hits,match or dict(rows=[],groups=[],question=[],query=term.strip(),rules={})
        if 'role_text' in args:ranking.match['role_text']=args['role_text']
        ranking.word_rules=word_rules
        ranking.index='hybrid-lexical-fallback' if semantic_state is not None and vectors is None and not answers else lexical_state.get('index')
        if hasattr(db,'open_index'):
            parts=[('postgresql' if name=='ready' else name,outcome) for name,outcome in parts]
            if ranking.index=='ready': ranking.index='postgresql'
        names=[name for name,_ in parts]
        state=dict(kb=alias,index=names[0] if len(set(names))==1 else 'mixed' if names else 'ready',indexes=names)
        if unsupported:
            state['kinds_not_supported']=unsupported
        if discovery_state is not None:
            state['discovery']=discovery_state
            if discovery_state.get('outcome')!='complete' and discovery_state.get('reason'):
                state['reason']=discovery_state['reason']
        if len(causes)==1:
            state['index_cause']=causes[0]
        if semantic_state is not None:
            state['semantic']=semantic_state
            if further is not None:state['further_vectors']=further
            if mode=='hybrid':state['lexical']=lexical_state
        complete=all(outcome=='complete' for _,outcome in parts)
        if reasons:
            state['reason']='; '.join(dict.fromkeys(filter(None,(
                state.get('reason'),*(reason for name,reason in reasons.items() if complete or (name,'incomplete') in parts)))))
        if 'cancelled' in names:
            state['reason']='search cancelled'
        if 'deadline-exceeded' in names:
            state['reason']=reasons.get('deadline-exceeded') or 'search deadline reached'
        # The cause of an incomplete part stands before the text on the index.
        cause='' if complete or not state.get('reason') else state['reason']+'; '
        if 'stale-with-changes' in names:
            state['reason']=cause+(f"the search index is older than the source; {lexical_state['changed_records']} changed records "
                             'come from the source'+('' if lexical_state['changes_exact'] else
                             '. A removed alias, subject or written form, and a row that was written with an earlier time, '
                             'stay as they were until the next build'))
        elif causes:
            state['reason']=cause+f'search index is {causes[0]}; bounded read-only fallback used'
            if fallback_reasons:
                state['fallback_reason']=fallback_reasons[0]
        omitted=list(dict.fromkeys([*(discovery_state or {}).get('subject_words_omitted',()),
                                    *lexical_state.get('subject_words_omitted',())]))
        if omitted:
            state['subject_words_omitted']=omitted
        if lexical_state.get('common_words'):
            state.update(common_words=lexical_state['common_words'],count_is_minimum=True)
        word_counts={}
        for part in (lexical_state,discovery_state or {}):
            for rule,held in part.get('words',{}).items(): word_counts[rule]=word_counts.get(rule,0)+held
        if word_counts:
            state['words']=word_counts
        unknown=sum(part.get('language_unknown',0) for part in (lexical_state,discovery_state or {}))
        if unknown:
            state['language_unknown']=unknown
        unread=sorted(kind for kind in info['_server'].unread_kinds if wants(kind)) if '_server' in info and not unsupported else []
        if unread:
            # The collection holds records that no tool of the server reads.
            pages='discovery' in unread and sorted(filters.keys()-{'language'})
            if pages or not len(ranking): complete=False
            state.update(kinds_not_supported=unread,reason='; '.join(filter(None,(state.get('reason'),
                'the copy postgresql gives no records of the kinds '+', '.join(unread)+(', so '+', '.join(pages)+' selects no record' if pages else '')+
                '. The route sqlite and an offline copy search them'))))
        denied=sorted(kind for kind in info['_server'].denied_kinds if wants(kind)) if '_server' in info and not unsupported else []
        if denied:
            # A role gets the other kinds. The reply tells which kinds stay unread, and no count of them.
            pages='discovery' in denied and sorted(filters.keys()-{'language'})
            if pages or not len(ranking): complete=False
            state.update(kinds_not_supported=sorted({*state.get('kinds_not_supported',()),*denied}),reason='; '.join(filter(None,(state.get('reason'),
                'the role of the profile has no right to read the kinds '+', '.join(denied)+(', so '+', '.join(pages)+' selects no record' if pages else '')))))
        if '_server' in info and wants('resource') and 'resource_detail' in info['_server'].hidden and not unsupported:
            state['reason']='; '.join(filter(None,(state.get('reason'),'the role of the profile has no right to read resource_detail, so the search reads no words of a resource detail')))
        rules=count_rules(db)
        if rules!=0:
            state['rules']=rules
        late_words=False
        if corrected:
            late_words=corrected.pop('_stopped',False)
            state['corrected']=corrected;ranking.corrected={key for key,place in first.items() if place}
        nearest_words={**((corrected or {}).get('words') or {}),**{word:other for word,other in similar.items() if other}}
        if nearest_words: state['_similar']=nearest_words
        state.update(access='local',attempted=True,queried=True,match_count=len(ranking),
                     outcome='incomplete' if not complete else 'complete_with_results' if len(ranking) else 'complete_no_match',
                     _compared=compared,
                     _used_sidecar=lexical_state.get('index') in {'ready','stale-with-changes'} and not hasattr(db,'open_index'),
                     _repeatable=not late_words and all(outcome=='complete' or name in REPEATABLE for name,outcome in parts))
        return ranking,state

    def report(name,state):
        if observe:
            observe(name,**{key:state[key] for key in ('kb','access','attempted','queried','match_count','outcome','index','words',
                                                       'reason') if key in state})
    rankings={};states=[];provider_rows=[];modes={};kept={}
    for place,alias in enumerate(selected):
        info=catalog.get(alias,{})
        if deadline<math.inf and len(selected)>1:
            left=deadline-time.monotonic()
            source_deadline[0]=min(deadline,time.monotonic()+(SOURCE_SECONDS if args.get('time_limit') is None else
                                                              max(SOURCE_SECONDS,left/(len(selected)-place))))
            source_seconds[0]=max(0,source_deadline[0]-time.monotonic())
        if alias in PROVIDERS and alias not in catalog:
            state,found=provider_matches(alias,(providers or {}).get(alias),args,observe,source_stopped)
            states.append(state);provider_rows+=found
            continue
        if alias not in databases:
            state = closed_state(alias, info)
            if args.get('detail') == 'references' and state['outcome'] == 'unavailable':
                state['availability'] = info.get('_availability', 'unavailable' if info else 'absent')
            states.append(state)
            report('Catalog unavailable',state)
            continue
        if observe:
            observe('Catalog search',kb=alias)
        db=databases[alias]
        mode,weight=(args['mode'],WORD_WEIGHT) if args.get('mode') else default_mode(db,term,bool(vector_models))       # search_source reads both
        modes[alias]=mode
        if stopped():
            states.append(dict(kb=alias,outcome='incomplete',match_count=0,
                               reason='search cancelled' if cancelled() else 'search deadline reached',
                               index='cancelled' if cancelled() else 'deadline-exceeded'))
            report('Catalog outcome',states[-1])
            continue
        if len(selected)>1:
            # The first query after a change of a file reads the changed records. The next queries reuse them, so the
            # time limit of one source starts after this step.
            share=source_deadline[0]-time.monotonic()
            read_changes(db)
            source_deadline[0]=min(deadline,time.monotonic()+share)
        server=info.get('_server')
        try:
            if server is not None:
                if term.strip(): server.searchable()
                if deadline<math.inf and len(selected)>1:
                    # The rest of a slow source leaves the next ones their time: it is a part of the time that no source has, or a third of its own time.
                    left=max(0,source_deadline[0]-time.monotonic());others=len(selected)-place
                    db.rest_most=max(left/3,(deadline-time.monotonic()-left*others)/others)
                # The reader stops a statement at the time limit. The server stops it later, also for a reader that ended. The search asks for its rest itself.
                left=source_deadline[0]-time.monotonic()+db.rest_seconds/10
                if left<math.inf: server.session.within(left)
            key=stamp=None
            private_source='private_records' in info.get('tools',[])
            revision,_=catalog_revision(db,info)
            # A row rule can change without a new revision, and the vectors of a server can change too.
            passing=server is not None and (not db.keep or mode in {'semantic','hybrid'})
            if revision is not None and not private_source and not passing:     # each read of a private record checks its access again
                _,sidecar=catalog_revision(db,info,cache=True)
                stamp=_vector_stamp(db,vector_models) if mode in {'semantic','hybrid'} else None
                key=_token([alias,revision,sorted(info.get('tools',[])),mode,sidecar,stamp,*(['typed words'] if args.get('_typed') else []),
                            {name:value for name,value in args.items() if not name.startswith('_') and name not in
                             ('page_size','offset','link_offset','snapshot','detail','sources','time_limit','reply_bytes','excerpt_size',
                              'related_limit','related_offset','recovery_limit','recovery_offset')}])
            joined=key and _token([key,other_versions(alias)])
            known_order=_known_ranking(key) or _known_ranking(joined)
            ranking,state=(known_order if known_order and known_order[0].reaches(offset+count) else
                           search_source(db,alias,info,known_order and known_order[0]))
            if not args.get('_identities'):
                with limited([db],source_stopped):
                    ranking.advance(db,min(len(ranking),offset+count))
                    while ranking.short:        # moved contents pages leave too few rows of the server
                        ranking,state=search_source(db,alias,info,None,4*len(ranking.order))
                        ranking.advance(db,min(len(ranking),offset+count))
            if key is not None and state['_repeatable'] and not any(
                    'full_size_loading' in row or row.get('index') in {'semantic-loading','semantic-unavailable'}
                    for row in (state.get('semantic') or {},*state.get('further_vectors',()))) and (
                    stamp is None or stamp==_vector_stamp(db,vector_models)):
                kept[joined if state['_compared'] else key]=ranking,state
            rankings[alias]=ranking;states.append({name:value for name,value in state.items() if name!='_compared'})
        except (OSError,ValueError,KeyError,sqlite3.Error) as exc:
            cause=getattr(exc,'cause',None)
            late=interrupted(exc) or cause=='server' and source_stopped()
            index=('cancelled' if cancelled() else 'deadline-exceeded') if late else 'unavailable' if server is None else 'postgresql'
            states.append(dict(kb=alias,access='local',attempted=True,queried=True,match_count=0,outcome='incomplete',index=index,
                               **({'indexes':[index]} if server is not None else {}),
                               reason=('search cancelled' if cancelled() else 'search deadline reached') if late else str(exc),
                               **({'cause':cause} if cause else {})))
        if server is not None and server.session.lost is None and source_deadline[0]<math.inf:
            with suppress(ValueError):      # an outage of the profile: each later read of this source reports its own gap
                server.session.within()     # the records and the links of the page have their own time
        report('Catalog outcome',states[-1])
    _keep_rankings(kept)
    pairs={alias:part for alias,part in (args.get('_pairs') or {}).items() if alias in rankings and part in rankings}      # kb/parallel_read.py
    if args.get('_identities'):         # search_recovery needs no record: it opens the records of its own page
        twice={(part,row[4]) for alias,part in pairs.items() for row in rankings[alias].order}
        return dict(sources=states,identities=[(alias,*row[4]) for alias,ranking in rankings.items() for row in ranking.order if (alias,row[4]) not in twice])
    if deadline<math.inf:
        deadline=time.monotonic()+LINK_SECONDS          # the records and the links of the page have their own time
    similar={}
    for state in states:
        for word,other in state.pop('_similar',{}).items(): similar.setdefault(word,{})[state['kb']]=other
    def absent_words():
        """The words of the request that no searched source holds, each with a similar word of these sources."""
        if mode not in {'auto','hybrid','typo'} or not term.strip() or any(
                rule not in {ANY,ANY_BEGINNING} for ranking in rankings.values() for rule in getattr(ranking,'word_rules',{}).values()) and not similar:
            return []
        now=time.monotonic();step_end=now+(SOURCE_SECONDS if deadline==math.inf else max(0,deadline-now))/4
        late=lambda:stopped() or time.monotonic()>=step_end
        result=[]
        for word in dict.fromkeys(WORD.findall(term.replace('\0',' '))):
            if _normalize(word) in QUESTION_WORDS or UNSPACED_SCRIPT.search(word): continue
            for alias in selected:
                if word_holders.get((alias,word)) is None:
                    try: word_holders[alias,word]=word_held(alias,word,late,step_end)
                    except (OSError,ValueError,KeyError,sqlite3.Error): word_holders[alias,word]=None
                if word_holders[alias,word] is not False: break         # the source holds the word, or it gave no complete answer
            else:
                row=dict(word=word,sources=[alias for alias in selected if alias in rankings or alias in PROVIDERS],spelled_in=list(filter(None,[spelled(word,late)])))
                if not row['sources']: continue
                counts={}
                for other in dict.fromkeys(similar.get(word,{}).values()):
                    left=max(0,step_end-time.monotonic())
                    found=search_bounded(databases,catalog,{**{name:value for name,value in args.items() if name not in (
                        'offset','link_offset','role_text')},'term':other,'mode':'auto','_identities':True,'_typed':True,'_seconds':left},
                        dispatch,records,None,None)
                    counts[other]=len(found['identities'])
                if counts:
                    best=max(counts,key=lambda other:(counts[other],other))
                    row['suggestion']=dict(word=best,documents=counts[best])
                    if row['spelled_in'] and typing_error(word,best,late): row.update(spelled_in=[],typing_error_in=row['spelled_in'])
                result.append(row)
        return result
    absent=absent_words()
    # The place in each source gives the order across the sources. The scores of two sources have no common scale.
    lists={alias:StorePair(alias,pairs[alias],ranking,rankings[pairs[alias]]) if alias in pairs else ranking
           for alias,ranking in rankings.items() if alias not in pairs.values()}
    local=sum(map(len,lists.values()));total=local+len(provider_rows)       # the provider records stand last
    # The matches with an exact quantity of all sources come before the other matches of all sources.
    end=min(local,offset+count)
    page=[];seen=0;read=dict.fromkeys(lists,0)
    for limits in ({alias:ranking.first for alias,ranking in lists.items()},{alias:min(len(ranking),len(ranking.final)) if alias in pairs else len(ranking) for alias,ranking in lists.items()}):
        while seen<end:
            row=sorted((lists[alias].final[place][0],alias,*lists[alias].final[place][1:],place+1)
                       for alias,place in read.items() if place<limits[alias])
            if not row:break
            for number,item in enumerate(row[:end-seen],seen):
                if number>=offset:page.append((lists[item[1]].holder(item[5]) if item[1] in pairs else item[1],item[5],item[6]))
                read[item[1]]=item[6]
            seen+=len(row)
    provider_page=provider_rows[max(0,offset-local):max(0,offset+count-local)]
    shown=len(page)+len(provider_page)
    has_more=total>offset+shown
    texts={};rows={}
    connections=list({id(db):db for db in databases.values()}.values())
    known={};matches=[];hydrate_gaps=[];wanted=asked(term)
    match_offsets=[]
    model_places={}         # the places of the records of this page in the list of each model
    for alias,ranking in rankings.items():
        own={key for name,key,_ in page if name==alias} if ranking.models else ()
        model_places[alias]=[{key:place for place,key in enumerate(similarity,1) if key in own} for _,similarity in ranking.models]
    with limited(connections,stopped):
        for alias,ranking in rankings.items():
            own=[key for name,key,_ in page if name==alias]
            try:
                if ranking.hits is not None:
                    found=[ranking.words[key][1] for key in own if key in ranking.words]
                    texts[alias]={record_key(*key):value for key,value in ranking.hits.fields(databases[alias],found).items()}
                chosen=[(*ranking.pages[key[1]],ranking.roles.get(ranking.pages[key[1]][0],'')) for key in own
                        if key[0]=='discovery']
                chosen=[(rowid,score/4 if role else score,role) for rowid,score,role in chosen]
                rows[alias]={row['discovery_id']:row for row in describe_discoveries(databases[alias],ranking.match,chosen)}
            except sqlite3.Error:
                continue        # each row below then reports its own gap
        # A server reads the records of the page side by side.
        ready={}
        for alias in rankings:
            keys=[(alias,*key) for name,key,_ in page if name==alias]
            if keys and hasattr(databases[alias],'together'):
                def one(key):
                    record=None if key[1]=='discovery' else resolve(key,databases,dispatch,records)
                    return record,record_digest(databases[alias],*key[1:]),record_state(databases[alias],*key[1:])
                databases[alias].together([partial(file_value,databases[alias],'record states',_record_states)])        # one read for all records
                ready.update((key,value) for key,(value,error) in zip(keys,databases[alias].together([partial(one,key) for key in keys])) if error is None)
        for place,(alias,(kind,ident,revision),local_rank) in enumerate(page,offset):
            ranking=rankings[alias];found=(kind,ident,revision);key=(alias,*found)
            mode=modes[alias]
            near=[dict(model=label,place=places[found],similarity=similarity[found])
                  for (label,similarity),places in zip(ranking.models,model_places.get(alias,())) if found in places]
            try:
                matched=[]
                if kind=='discovery':
                    record=rows.get(alias,{}).get(ident)
                    if record is None:
                        raise ValueError('interrupted' if stopped() else 'the page record is unavailable')
                    record['relevance']=record.pop('score')
                    matched=record['matches']=record['matches'].get('fields') or ['discovery FTS5']
                else:
                    record=ready[key][0] if key in ready else resolve(key,databases,dispatch,records)
                    if kind=='media':
                        key=(alias,kind,ident,record.get('revision'))
                word=ranking.words.get(found)
                if word is not None:
                    matched=word[1] if ranking.hits is None else texts.get(alias,{}).get(found,(None,[]))[1]
                elif kind=='private':
                    matched=['bounded-private-scan']
                item=shaped(key,record)
                if word is not None:
                    item['bm25']=float(word[0])
                elif kind=='private':
                    item['bm25']=0.0
                by_word=word is not None or kind=='discovery' and ranking.pages[ident][1]>0
                by_vector=bool(near) or found in ranking.similarity
                if found in ranking.similarity:
                    item['similarity']=ranking.similarity[found]
                if by_vector and kind=='discovery' and not by_word:
                    matched=record['matches']=[]
                item['rank_score']=1.0/(RANK_BASE+local_rank)
                item['match_explanation']={'mode':mode,'matched_fields':matched,
                                           'method':('bounded authorized private scan' if kind=='private' else
                                                     'vector similarity and word search' if by_vector and by_word else
                                                     'vector similarity' if by_vector else
                                                     'same-file discovery FTS5' if kind=='discovery' else
                                                     'lexical fallback; semantic unavailable' if ranking.index=='hybrid-lexical-fallback' else
                                                     'exact identifier or alias' if mode=='exact' else
                                                     'SQLite FTS5 BM25' if ranking.index in {'ready','stale-with-changes'} else
                                                     'PostgreSQL BM25' if ranking.index=='postgresql' else
                                                     'bounded read-only fallback'),
                                           'source_rank':local_rank}
                if ranking.models:
                    item['match_explanation']['vectors']=near
                    if found in ranking.word_places:
                        item['match_explanation']['word_place']=ranking.word_places[found]
                word_rule=(ranking.word_rules.get(found) if kind!='discovery' else
                           ranking.match.get('rules',{}).get(ranking.pages[ident][0]))
                if word_rule:
                    item['match_explanation']['words']=word_rule
                notes=ranking.explained.get(found,(0,None))[1]
                if notes is None and (wanted or kind=='fact'):
                    parts=[record.get(name) for name in ('subject','predicate','object')] if kind=='fact' else _texts(record)
                    notes=explain(item,wanted,[*map(str,parts),*annotation_texts(record.get('annotations'))])[1]
                item['match_explanation'].update(notes or {})
                if found in ranking.named:
                    item['match_explanation']['request']=ranking.named[found][1]
                if found in ranking.corrected:
                    item['match_explanation']['corrected']=next(row['corrected']['searched'] for row in states if row['kb']==alias)
                if kind=='discovery' and record.get('added_forms'):
                    item['match_explanation']['added_forms']=record['added_forms']
                read_before=ready.get((alias,kind,ident,revision))
                item['record_sha256']=read_before[1] if read_before else record_digest(databases[alias],kind,ident,revision)
                validity=read_before[2] if read_before else record_state(databases[alias],kind,ident,revision)
                if validity:
                    item['record_state']=validity
                pair=next(((own,part) for own,part in pairs.items() if alias in (own,part)),None)
                if pair:
                    from parallel_read import match_store
                    match_store(item,key,pair,databases,lambda other:resolve(other,databases,dispatch,records),args.get('detail')=='references')
                matches.append(item);known[key]=record
                match_offsets.append(place)
            except ERRORS as exc:
                hydrate_gaps.append(dict(kb=alias,kind=kind,id=ident,offset=place,reason=str(exc)))
    texts_held=[]
    try:
        with limited(connections,stopped):
            found={alias:match_texts(ranking,databases[alias],[key for name,key,_ in page if name==alias])
                   for alias,ranking in rankings.items()} if len(request_words(term))>2 else {}
        texts_held=[found.get(row['kb'],{}).get(record_key(row['kind'],row['id'],row['revision'])) or ' '.join(_texts(row['record'])) for row in matches]
    except sqlite3.Error:
        pass            # the time limit ended the read, so the reply has no statement on the words
    coverage=word_coverage(term,matches,texts_held) if texts_held and not provider_page else None
    matches+=provider_page
    resource_sources=[alias for alias,info in catalog.items() if alias in databases and 'get' in info.get('tools',[])]
    link_count=None if args.get('_all_links') else LINK_PAGE
    link_page=dict(offset=link_offset,limit=link_count,has_more=False,next_offset=None)
    if cancelled():
        linked,links=[],[dict(outcome='incomplete',reason='search cancelled')]
    elif args.get('detail') == 'references':
        linked, links = [], []
    else:
        linked,links,link_page=expand(databases,dispatch,records,resource_sources,known,observe,start=link_offset,
                                      limit=link_count,deadline=deadline,cancel_event=cancel_event)
    related=[]
    from rule_search import related_first,related_reply,related_rules
    for alias in rankings:
        found=[(key[1],key[2],record) for key,record in known.items() if key[0]==alias and key[1]!='private']
        if found:
            seen_here=[(kind,ident) for kind,ident,_ in found]
            if args.get('detail')!='references':        # a compact reply shows no linked record
                seen_here+=[(row['kind'],row['id']) for row in linked if row['kb']==alias]
            try:
                with limited([databases[alias]],stopped):
                    related.append((alias,related_rules(databases[alias],found,term,seen_here,stopped,related_first(args))))
            except ERRORS as error:
                related.append((alias,'the time limit ended the read of the rules' if interrupted(error) else str(error)))
        if related and alias in pairs.values() and not isinstance(related[-1][1],str):
            # Both stores can hold a rule: the reply shows it one time.
            from parallel_read import further_rules
            related[-1]=alias,further_rules(related[-1][1],[part for name,part in related[:-1] if pairs.get(name)==alias])
    interrupted_page=stopped() and bool(hydrate_gaps)
    complete=not cancelled() and all(s['outcome'].startswith('complete') for s in states) and not hydrate_gaps and all(
        edge['outcome']=='resolved' for edge in links)
    for state in states:
        if state['kb'] in rankings:
            own=next((alias for alias,part in pairs.items() if part==state['kb']),state['kb'])
            state['has_more']=has_more and read[own]<len(lists[own])
            if state['kb'] in pairs: state['joint_count']=len(lists[own])       # Joined.searched takes it
            if interrupted_page:
                state['_repeatable']=False
        action=index_action(state)
        if state.get('index')=='deadline-exceeded' or 'search deadline reached' in f"{state.get('reason')} {state.get('fallback_reason')}":
            action=' '.join(filter(None,(action,f"The time limit ended the search of this source after {state.get('match_count',0)} "
                                                f"matches. The same query with sources [\"{state['kb']}\"] and time_limit 0 has no "
                                                'time limit.')))
        if state.get('corrected',{}).get('matches'):
            action=' '.join(filter(None,(action,f"This source holds no record with each typed word. {state['corrected']['matches']} matches come from the text of "
                                                'corrected.searched, and match_explanation.corrected marks them. The same query '
                                                'with mode phrase searches the typed text only.')))
        if state.get('subject_words_omitted'):
            action=' '.join(filter(None,(action,'Records that hold only some of the subject words are outside this result. '
                                                'A call for each word of subject_words_omitted finds them.')))
        if state.get('common_words'):
            action=' '.join(filter(None,(action,'The count is a minimum. A record that holds of the subject words only '+' or '.join(
                f"{row['word']} (in {row['documents']} records)" for row in state['common_words'])+' is outside this result, because '
                'these words stand in very many records. The same query with "common_documents": 0 gives every match.')))
        semantic=state.get('semantic') or {}
        if semantic.get('count',0)<semantic.get('total',0):
            action=' '.join(filter(None,(action,f"The vectors give the {semantic['count']} nearest of {semantic['total']} records. "
                                                f"Repeat the query with \"vector_limit\": {semantic['total']} for every record.")))
        for row in state.get('further_vectors',()):
            if row.get('count',0)<row.get('total',0):
                action=' '.join(filter(None,(action,f"The vectors of {row['model']} give the {row['count']} nearest of {row['total']} "
                                                    f"records. Repeat the query with \"vector_limit\": {row['total']} for every record.")))
        if 'all' in vector_models and state.get('further_vectors')==[]:
            action=' '.join(filter(None,(action,'This source has no further vector model.',
                                         f"The model {semantic['model']} gave the vector order." if semantic.get('index')=='ready' else None)))
        little=rankings[state['kb']].little if state['kb'] in rankings else None
        ready=ready_further_models(databases[state['kb']],little[1]) if little else []
        if ready:
            action=' '.join(filter(None,(action,f'{little[0]} The same query with "vector_models": ["all"] also uses {", ".join(ready)}.')))
        if state.get('language_unknown'):
            action=' '.join(filter(None,(action,f"{state['language_unknown']} further matches record no language. "
                                                'The language "und" selects them.')))
        if action:
            state['action']=action
    result=dict(**({'absent_words':absent} if absent else {}),**({'word_coverage':coverage} if coverage else {}),requested=requested,selected=selected,sources=states,matches=matches,linked=linked,links=links,
                link_page=link_page,skipped=[],outcome='complete' if complete else 'incomplete',
                page=dict(offset=offset,page_size=page_size,total=total,has_more=has_more,
                          next_offset=offset+shown if has_more else None,
                          **({'total_is_maximum':True} if any(not lists[alias].exact for alias in pairs) else {})))
    if hydrate_gaps: result['gaps']=hydrate_gaps
    if hydrate_gaps and args.get('detail')=='references':
        match_offsets.extend(range(offset+len(page),offset+shown))
        result['_match_offsets']=match_offsets
    if related: result['related_rules']=related_reply(related,args)
    return result


def interrupted(error):
    return isinstance(error, sqlite3.OperationalError) and str(error) == 'interrupted'


def expand(databases,dispatch,records,resource_sources,known,observe,*,start=0,limit=None,deadline=None,cancel_event=None):
    """Follow the stored links of the known records, level by level.

    Return the linked records, the links and the page of the links. start and limit select one page of the links, and
    the records are those that the links of the page reach first. The order repeats for the same known records.
    """
    known=dict(known);queue, links = deque(known), []
    if observe and queue:
        observe('Follow stored links', origins=len(queue))
    expanded, gaps = [], []
    end=None if limit is None else start+limit
    ready_targets,ready_records={},{}
    def read_ahead(origins):
        """Read the links of the queued records of a server, and then the records at their ends, side by side. A read that fails runs again at its place."""
        left=math.inf if end is None else end-len(links)
        for alias,db in databases.items():
            if not hasattr(db,'together'): continue
            keys=[key for key in origins if key[0]==alias and key[1]!='private' and key not in ready_targets]
            found=db.together([partial(lambda key:list(targets(db,key,known[key])),key) for key in keys])
            ready_targets.update((key,value) for key,(value,error) in zip(keys,found) if error is None)
        reached=[target for key in origins for _,target in ready_targets.get(key,())]
        reached=reached if left==math.inf else reached[:left]
        for alias,db in databases.items():
            if not hasattr(db,'together'): continue
            keys=[key for key in dict.fromkeys(reached) if key[0]==alias and key not in known and key not in ready_records]
            found=db.together([partial(resolve,key,databases,dispatch,records) for key in keys])
            ready_records.update((key,value) for key,(value,error) in zip(keys,found) if error is None)
    served=any(hasattr(db,'together') for db in databases.values())
    def stopped():
        return (deadline is not None and time.monotonic()>=deadline) or (cancel_event is not None and cancel_event.is_set())
    def result(has_more):
        found=links[start:end]
        page=dict(offset=start,limit=limit,has_more=has_more,next_offset=start+len(found) if has_more else None)
        return [row for number,row in expanded if start<=number and (end is None or number<end)],found+gaps,page
    while queue:
        if stopped():
            gaps.append(dict(outcome='incomplete',reason='search cancelled' if cancel_event is not None and cancel_event.is_set()
                             else 'interactive request deadline reached, continue with link_page.next_offset'))
            return result(True)
        key = queue.popleft()
        record = known[key]
        connections=list({id(db):db for db in databases.values()}.values())
        if deadline is not None or cancel_event is not None:
            for connection in connections:
                connection.set_progress_handler(lambda:int(stopped()),1000)
        try:
            if served and key[1]!='private' and key not in ready_targets:
                read_ahead([key,*queue])
            if key[1]=='private':
                edges = private_targets(key,record,resource_sources,databases)
            else:
                edges = ((relation,target,None) for relation,target in
                         (ready_targets[key] if key in ready_targets else targets(databases.get(key[0]),key,record)))
            for relation,target,error in edges:
                if end is not None and len(links)>=end:
                    return result(True)
                link = dict(source=key,relation=relation,target=target)
                links.append(link)
                if error:
                    link.update(outcome='unavailable',reason=error)
                    continue
                try:
                    if target not in known:
                        known[target] = ready_records.pop(target) if target in ready_records else resolve(target,databases,dispatch,records)
                        expanded.append((len(links)-1,shaped(target,known[target])))
                        queue.append(target)
                    link['outcome'] = 'resolved'
                except ERRORS as problem:
                    if interrupted(problem) and stopped():
                        links.pop()     # the next page starts at this link
                        raise
                    link.update(outcome='unavailable',reason=str(problem))
        except ERRORS as problem:
            if interrupted(problem) and stopped():
                queue.appendleft(key)
                continue                # the start of the loop reports the stop
            links.append(dict(source=key,outcome='incomplete',reason=str(problem)))
        finally:
            if deadline is not None or cancel_event is not None:
                for connection in connections:
                    connection.set_progress_handler(None,0)
    return result(False)


def open_record(databases,dispatch,records,args,observe):
    alias,kind = args['kb'],args['kind']
    key = alias,kind,args['id'],args.get('rev')
    if observe:
        observe('Exact record lookup',kb=alias)
    row = resolve(key,databases,dispatch,records)
    key = node(alias,kind,row)
    expanded, links, _ = expand(databases,dispatch,records,[],{key:row},observe)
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
    limit = count_limit(args.get('limit'), 80)
    limit = 2**63 if limit is None else limit
    offset = args.get('offset', 0)
    if type(offset) is not int or offset < 0:
        raise ValueError('offset must be a nonnegative integer')
    available={TOOLS[tool] for tool in catalog[alias]['tools'] if tool in TOOLS}
    if 'media_record' in catalog[alias]['tools']:
        available.add('media')
    if kind not in {'private'} and kind not in available:
        raise ValueError('record type unavailable in selected KB')
    key = alias, kind, ident, args.get('rev')
    root = resolve(key, databases, dispatch, records)
    db = databases[alias]
    outgoing, incoming_candidates = [], []
    if direction in {'both', 'outgoing'}:
        if kind == 'private':
            resource_sources=[name for name,info in catalog.items() if name in databases and 'get' in info['tools']]
            outgoing.extend((relation,key,target,error) for relation,target,error in
                            private_targets(key,root,resource_sources,databases))
        else:
            outgoing.extend((relation,key,target,None) for relation,target in
                            targets(db,key,root))
    if direction in {'both', 'incoming'}:
        tables = {r['name'] for r in db.execute('PRAGMA main.table_list') if r['type'] == 'table'}
        incoming = []
        if kind == 'media':
            incoming.extend((r[0],'statement',None,'media-source-statement') for r in db.execute(
                'SELECT source_statement_id FROM media_reference WHERE media_reference_id=? '
                'AND source_statement_id IS NOT NULL ORDER BY source_statement_id', (ident,)))
            incoming.extend((r[0],'passage',None,'media-source-passage') for r in db.execute(
                'SELECT passage_id FROM media_reference WHERE media_reference_id=? AND passage_id IS NOT NULL '
                'ORDER BY passage_id', (ident,)))
        elif kind == 'statement':
            if 'statement_relationship' in tables:
                incoming.extend((r[0], 'statement', None, r[1]) for r in db.execute(
                    'SELECT subject_id,predicate FROM statement_relationship WHERE object_id=? ORDER BY subject_id,predicate',
                    (ident,)))
            if 'src_source_passage' in tables:
                incoming.extend((r[0], 'passage', None, 'source-statement') for r in db.execute(
                    'SELECT passage_id FROM src_source_passage WHERE statement_id=? ORDER BY passage_id',
                    (ident,)))
            if 'resource_revision' in tables:
                incoming.extend((r[0], 'resource', r[1], 'source-statement') for r in db.execute(
                    'SELECT resource_id,revision FROM resource_revision WHERE statement_id=? '
                    'ORDER BY resource_id,revision DESC', (ident,)))
            if 'media_reference' in tables:
                incoming.extend((r[0],'media',None,'media-source-statement') for r in db.execute(
                    'SELECT media_reference_id FROM media_reference WHERE source_statement_id=? ORDER BY media_reference_id',
                    (ident,)))
        elif kind == 'resource' and 'resource_link' in tables:
            incoming.extend((r[0], 'resource', r[1], r[2]) for r in db.execute(
                'SELECT resource_id,revision,relation FROM resource_link WHERE target_id=? AND target_revision=? '
                    'ORDER BY resource_id,revision', (ident, key[3])))
        elif kind == 'passage' and 'kb_fact' in tables:
            incoming.extend((r[0], 'fact', None, 'asserted-passage') for r in facts_of_passage(db, tables, ident))
        if kind == 'passage' and 'media_reference' in tables:
            incoming.extend((r[0],'media',None,'media-source-passage') for r in db.execute(
                'SELECT media_reference_id FROM media_reference WHERE passage_id=? ORDER BY media_reference_id',
                (ident,)))
        elif kind == 'fact' and 'kb_fact_premise' in tables:
            incoming.extend((r[0], 'fact', None, 'proof-premise-' + str(r[1])) for r in db.execute(
                'SELECT fact_id,position FROM kb_fact_premise WHERE premise_fact_id=? ORDER BY fact_id,position',
                (ident,)))
        incoming_candidates.extend((relation, (alias, source_kind, source_id, revision), key, None)
                                   for source_id, source_kind, revision, relation in incoming)
    incoming_candidates.sort(key=lambda item: (item[1][:3], item[1][3] or 0, item[0]))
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
    if has_more:
        reason='more neighbors remain; request the next offset'
    else:
        reason=None
    return dict(root=shaped(key, root), neighbors=nodes, links=links,
                page=dict(offset=offset,limit=0 if limit==2**63 else limit,next_offset=next_offset if has_more else None,
                          has_more=has_more,total=len(unique)),
                outcome='complete' if complete else 'incomplete', **({'reason':reason} if reason else {}))


# Link names of the impact query. A dependent stores a link to the record that it depends on.
# `proof-premise-N` names the premise links of every position N.
IMPACT_EVIDENCE = ('source-statement', 'asserted-passage', 'direct_attestations', 'inferred_support', 'proof-premise-N')
IMPACT_DEFAULT = ('depends_on', 'uses', 'verifies', 'applies_to') + IMPACT_EVIDENCE
IMPACT_NAMES = frozenset(RELATIONS) | set(IMPACT_EVIDENCE) | {'media-source-statement', 'media-source-passage'}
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


def _facts_of_proofs(tables):
    """The SQL for each fact whose stored proof can name one passage: through a fact, a rule or a premise.

    It reads tables only. The view fact_source_passage calls the function as_of_date(), and SQLite refuses a function of the
    connection in a view while trusted_schema is OFF. ProofReader.support decides for each fact of the result. CROSS JOIN keeps the
    order of the recursion without planner statistics: from each fact to the facts that use it."""
    rules = ('' if 'kb_inference_rule' not in tables else
             'UNION SELECT t.fact_id FROM kb_inference_rule r JOIN kb_fact_trace t USING(rule_id,version) WHERE r.passage_id=?1 ')
    return ('WITH RECURSIVE uses(fact_id) AS (SELECT fact_id FROM kb_fact WHERE passage_id=?1 ' + rules +
            'UNION SELECT p.fact_id FROM uses CROSS JOIN kb_fact_premise p ON p.premise_fact_id=uses.fact_id) '
            'SELECT fact_id FROM uses ORDER BY fact_id')


def _incoming_queries(tables, key, selected, predicates):
    """Describe each indexed reverse-link query in legacy order with a stable row identity."""
    _, kind, ident, revision = key
    if kind == 'statement':
        if 'source-statement' in selected and 'src_source_passage' in tables:
            yield 'source-statement', 'passage', False, (
                'SELECT passage_id AS ident, 0 AS revision, \'\' AS variant FROM src_source_passage WHERE statement_id=?', (ident,))
        if 'source-statement' in selected and 'resource_revision' in tables:
            yield 'source-statement', 'resource', False, (
                "SELECT resource_id AS ident, revision, '' AS variant FROM resource_revision WHERE statement_id=?", (ident,))
        if predicates and 'statement_relationship' in tables:
            yield None, 'statement', False, (
                'SELECT subject_id AS ident, 0 AS revision, predicate AS variant FROM statement_relationship '
                'WHERE object_id=? AND predicate IN (SELECT value FROM json_each(?))', (ident, json.dumps(list(selected))))
        if 'media-source-statement' in selected and 'media_reference' in tables:
            yield 'media-source-statement', 'media', False, (
                "SELECT media_reference_id AS ident, 0 AS revision, '' AS variant FROM media_reference WHERE source_statement_id=?",
                (ident,))
    elif kind == 'passage':
        if 'kb_fact' in tables and 'asserted-passage' in selected:
            further = (" UNION SELECT fact_id,0,'' FROM src_fact_passage WHERE passage_id=?1 AND status='active'"
                       if 'src_fact_passage' in tables else '')
            yield 'asserted-passage', 'fact', False, (
                "SELECT fact_id AS ident,0 AS revision,'' AS variant FROM kb_fact WHERE passage_id=?1" + further, (ident,))
        if 'kb_fact' in tables and 'direct_attestations' in selected:
            from fact_attestations import OCCURRENCE_PREFIX
            yield 'direct_attestations', 'fact', True, (
                "SELECT fact_id AS ident,0 AS revision,'' AS variant FROM kb_fact WHERE passage_id=? UNION "
                "SELECT f.fact_id,0,'' FROM kb_fact f WHERE f.subject IN ("
                'SELECT o.object FROM kb_fact o WHERE o.passage_id=? AND substr(o.subject,1,?)=?) '
                'AND substr(f.subject,1,?)<>?',
                (ident, ident, len(OCCURRENCE_PREFIX), OCCURRENCE_PREFIX, len(OCCURRENCE_PREFIX), OCCURRENCE_PREFIX))
        if 'inferred_support' in selected and {'kb_fact', 'kb_fact_trace', 'kb_fact_premise'} <= tables:
            yield 'inferred_support', 'fact', True, (
                "SELECT fact_id AS ident,0 AS revision,'' AS variant FROM (" + _facts_of_proofs(tables) + ')', (ident,))
        if 'media-source-passage' in selected and 'media_reference' in tables:
            yield 'media-source-passage', 'media', False, (
                "SELECT media_reference_id AS ident,0 AS revision,'' AS variant FROM media_reference WHERE passage_id=?",
                (ident,))
    elif kind == 'resource' and 'resource_link' in tables:
        yield None, 'resource', False, (
            'SELECT resource_id AS ident,revision,relation AS variant FROM resource_link '
            'WHERE target_id=? AND target_revision=? AND relation IN (SELECT value FROM json_each(?))',
            (ident, revision, json.dumps(list(selected))))
    elif kind == 'fact' and 'proof-premise-N' in selected and 'kb_fact_premise' in tables:
        yield 'proof-premise-N', 'fact', False, (
            'SELECT fact_id AS ident,0 AS revision,position AS variant FROM kb_fact_premise WHERE premise_fact_id=?',
            (ident,))


def _outgoing_queries(reader, key, selected, predicates, computed):
    """Describe verified forward links using the same stable lane and row identities as reverse links."""
    _, kind, ident, revision = key
    tables = reader.tables
    if kind == 'statement' and predicates and 'statement_relationship' in tables:
        yield None, 'statement', False, (
            'SELECT object_id AS ident,0 AS revision,predicate AS variant FROM statement_relationship '
            'WHERE subject_id=? AND predicate IN (SELECT value FROM json_each(?))', (ident, json.dumps(list(selected))))
    elif kind == 'resource':
        if 'source-statement' in selected:
            yield 'source-statement', 'statement', False, (
                "SELECT statement_id AS ident,0 AS revision,'' AS variant FROM resource_revision "
                'WHERE resource_id=? AND revision=?', (ident, revision))
        if 'resource_link' in tables:
            yield None, 'resource', False, (
                'SELECT target_id AS ident,target_revision AS revision,relation AS variant FROM resource_link '
                'WHERE resource_id=? AND revision=? AND relation IN (SELECT value FROM json_each(?))',
                (ident, revision, json.dumps(list(selected))))
    elif kind == 'fact':
        if 'asserted-passage' in selected:
            extra = (" UNION SELECT passage_id,0,'' FROM src_fact_passage WHERE fact_id=?1 AND status='active'"
                     if 'src_fact_passage' in tables else '')
            yield 'asserted-passage', 'passage', False, (
                "SELECT passage_id AS ident,0 AS revision,'' AS variant FROM kb_fact "
                'WHERE fact_id=?1 AND passage_id IS NOT NULL' + extra, (ident,))
        for relation in ('direct_attestations', 'inferred_support'):
            if relation in selected:
                if relation not in computed:
                    computed[relation] = sorted({row['passage_id'] for row in reader.record(key).get(relation, ())})
                yield relation, 'passage', False, computed[relation]
        if 'proof-premise-N' in selected and 'kb_fact_premise' in tables:
            yield 'proof-premise-N', 'fact', False, (
                'SELECT premise_fact_id AS ident,0 AS revision,position AS variant FROM kb_fact_premise WHERE fact_id=?',
                (ident,))
    elif kind in {'media', 'passage'}:
        record = reader.record(key)
        for relation, far_kind, field in (
                (('source-statement', 'statement', 'statement_id'),) if kind == 'passage' else (
                    ('media-source-statement', 'statement', 'source_statement_id'),
                    ('media-source-passage', 'passage', 'passage_id'))):
            if relation in selected and record.get(field):
                yield relation, far_kind, False, [record[field]]


def _impact_rows(db, alias, sources, position=None):
    """Read the next keyset row without replaying earlier endpoints of the current node."""
    from bisect import bisect_right

    offset, after = position if position is not None else (0, None)
    for lane, (relation, kind, confirm, source) in enumerate(sources):
        if lane < offset:
            continue
        key = after if offset == lane else None
        if isinstance(source, list):
            index = bisect_right(source, key[0]) if key is not None else 0
            rows = [(source[index], 0, '')] if index < len(source) else []
        else:
            sql, params = source
            if key is not None:
                sql = 'SELECT * FROM (' + sql + ') WHERE (ident,revision,variant)>(?,?,?)'
                if '?1' in sql:
                    # The compound query intentionally shares its first bound parameter.
                    sql = sql.replace('>(?,?,?)', '>(?2,?3,?4)')
                params = (*params, *key)
            sql += ' ORDER BY ident,revision,variant'
            if position is not None:
                sql += ' LIMIT 1'
            rows = db.execute(sql, params)
        for row in rows:
            ident, revision, variant = row
            name = f'proof-premise-{variant}' if relation == 'proof-premise-N' else relation or variant
            item = (name, (alias, kind, ident, revision if kind == 'resource' else None), confirm)
            if position is None:
                yield item
            else:
                yield [lane, list(row)], item
                return


def _incoming(db, tables, key, selected, predicates, position=None):
    yield from _impact_rows(db, key[0], _incoming_queries(tables, key, selected, predicates), position)


def _confirmed(relation, record, key):
    """Check that a computed attestation link of record names the passage of key."""
    return any(cite.get('passage_id') == key[2] for cite in record.get(relation, ()))


# The marks of every meaning: DERIVED_MARKS without its conditions on the date.
EVERY_DERIVED_MARK = '\n'.join(line for line in DERIVED_MARKS.splitlines() if '?2' not in line)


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
        """Return origin, verification status and the dates of validity. A fact needs no full record read."""
        if key[1] != 'fact':
            record = self.record(key)
            start, end = _validity(key[1], record)
            return dict(origin=record.get('origin'),
                        verification_status=(record.get('annotations') or {}).get('verification_status'),
                        start=start, end=end)
        rows = self.db.execute(f'SELECT origin,valid_from,valid_until,{self.status} FROM kb_fact WHERE fact_id=?',
                               (key[2],)).fetchall()
        if len(rows) != 1:
            raise ValueError('exact fact identity unavailable or ambiguous')
        from annotation_schema import public_annotations
        annotations = public_annotations(rows[0][3]) or {}
        return dict(origin=rows[0][0], verification_status=annotations.get('verification_status'),
                    start=rows[0][1], end=rows[0][2])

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
                           case_id=r[4]) for r in (
                self.db.execute(DERIVED_MARKS, (ident, self.today)) if self.today else
                self.db.execute(EVERY_DERIVED_MARK, (ident,)))]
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


def _validity(kind, record):
    """The first and the last date that a record stores. The end of a fact is the first day without validity."""
    if kind == 'fact':
        return record.get('valid_from'), record.get('valid_until')
    if kind == 'resource':
        dates = record.get('dates') or {}
        return dates.get('applicable_from'), dates.get('applicable_until')
    return None, None


def impact_kinds(info):
    if 'error' in info:
        return []
    tools = info.get('tools', ())
    kinds = {TOOLS[tool] for tool in tools if tool in TOOLS} & IMPACT_TABLES.keys()
    if 'media_record' in tools:
        kinds.add('media')
    return sorted(kinds)


def impact(databases, catalog, dispatch, records, args, observe=None, *, max_nodes=None,
           max_edges=None, today=None, wrap=None, cursor_store=None):
    """List the records that depend on one record through stored links, level by level, read-only.

    A request without a date gets no date. The reply then gives the validity dates of the dependents of the page.
    The traversal reads every dependent. max_nodes and max_edges stop it early for a caller that asks for this.
    """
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
    limit = count_limit(args.get('limit'), REFERENCE_DEFAULT if compact else 80) or 0       # 0: every dependent
    wire_limit = reply_bytes(args, SEARCH_WIRE_LIMIT)
    if compact and kind == 'resource' and 'rev' not in args:
        raise ValueError('compact resource impact requires the exact root revision')
    if compact:
        args = dict(args, limit=limit)
    offset = args.get('offset', 0)
    if type(offset) is not int or offset < 0:
        raise ValueError('offset must be a nonnegative integer')
    db = databases[alias]
    before, _ = catalog_revision(db, catalog[alias])
    if before is None and db.execute('PRAGMA database_list').fetchone()[2]:
        raise ValueError('database revision unavailable, restart impact')
    tables = {r['name'] for r in db.execute('PRAGMA main.table_list') if r['type'] == 'table'}
    selected, predicates = _impact_relations(db, tables, args.get('relations'))
    if 'as_of' in args and not today:
        try:
            today = date.fromisoformat(args['as_of']).isoformat()
        except (TypeError, ValueError):
            raise ValueError(f"as_of must be a date in the form YYYY-MM-DD, for example 2026-12-20; the call gives {args['as_of']!r}") from None
    if args.get('frontier') is True:
        return _impact_frontier(databases, catalog, dispatch, records, db, tables, args, selected, predicates,
                                before, today, cursor_store=cursor_store)
    result = _impact_levels(databases, dispatch, records, db, tables, args, selected, predicates, depth, limit,
                            offset, max_nodes, max_edges, today, observe)
    if before != catalog_revision(db, catalog[alias])[0]:
        raise ValueError('database changed, restart impact')
    if compact:
        versions = {alias: before}
        rows = [reference_row(row, versions) for row in result['dependents']]
        result.update(detail='references', root=reference_row(result['root'], versions), dependents=[])
        return compact_page(result, rows, 'dependents', wire_limit=wire_limit,
                            diagnostic_tool='impact', wrap=wrap, dates=shown_dates(result, rows))
    return result


def _impact_frontier(databases, catalog, dispatch, records, db, tables, args, selected, predicates, revision, today,
                     *, cursor_store=None):
    """Continue a bounded verified traversal of exactly one admitted local catalogue."""
    from harness import policy, project_inventory as traversal
    from harness.state import Store, digest, require

    require(isinstance(db, sqlite3.Connection) or hasattr(db, 'open_index'), 'private impact frontier requires a local SQLite catalogue or a server collection')
    store = cursor_store or Store()

    def access():
        current = policy.resolve(store, store.snapshot())
        require('local' in current['locations'], 'local catalogue access is disallowed by current policy')
        return digest([store.actor, store.key, store.session,
                       {name: value for name, value in current.items() if name not in {'revision', 'generation'}}])

    binding = access()
    alias, kind, ident = args['kb'], args['kind'], args['id']
    direction, depth = args.get('direction', 'reverse'), args.get('depth') or 2**63 - 1
    edge_limit, work = args.get('limit') or 80, args.get('work', 200)
    traversal._trace_limits(direction, depth, edge_limit, work, list(selected))
    options = traversal._traversal_options(args.get('nodes'), args.get('examined'), args.get('reply_bytes', SEARCH_WIRE_LIMIT),
                                           args.get('milliseconds', 2000), args.get('path_targets', []),
                                           args.get('path_work', 200), args.get('database_work'))
    reader = _Reader(databases, dispatch, records, db, tables, today)
    root_record = reader.record((alias, kind, ident, args.get('rev')))
    root = node(alias, kind, root_record)
    def key(ref):
        return json.dumps(ref, ensure_ascii=True, separators=(',', ':'))

    anchor = key(root)
    snapshot = revision if revision is not None else digest(['in-memory SQLite', id(db), db.total_changes])
    query = ['knowledge-impact', anchor, direction, depth, list(selected), today, options['path_targets']]
    partial = (traversal._resume(store, args['after'], binding, snapshot, query) if args.get('after')
               else dict(queue=[[anchor, 0, '']], visited=[anchor], spent=0, anchor=anchor))
    computed = dict(partial.get("computed_targets", {}))
    unavailable = 0

    def resolve(value):
        exact = tuple(json.loads(value))
        row = reader.record(exact)
        match = shaped(exact, row)
        ref = dict(kb=exact[0], kind=exact[1], id=exact[2], revision=exact[3],
                   source_revision=snapshot, digest=record_digest(db, exact[1], exact[2], exact[3]))
        from knowledge_contract import with_pinned_expand
        return with_pinned_expand(dict(reference_row(match, {alias: snapshot}), reference=ref))

    def options_at(current, position):
        offset = json.loads(position) if position else (0, None)
        if direction == 'reverse':
            return next(_incoming(db, tables, current, selected, predicates, offset), None)
        current_key = key(current)
        sources = _outgoing_queries(reader, current, selected, predicates, computed.setdefault(current_key, {}))
        row = next(_impact_rows(db, current[0], sources, offset), None)
        if row is None:
            computed.pop(current_key, None)
        return row

    def neighbors(current_key, position):
        nonlocal unavailable
        current = tuple(json.loads(current_key))
        item = options_at(current, position)
        if item is None:
            return None
        new_position, (relation, endpoint, confirm) = item
        next_position = key(new_position)
        name = 'proof-premise-N' if relation.startswith('proof-premise-') else relation
        if name not in selected or endpoint == current:
            return next_position, None, None, True
        source, target = (current, endpoint) if direction == 'forward' else (endpoint, current)
        try:
            reader.record(endpoint)
            fields = reader.fields(source)
            if confirm and relation == 'inferred_support' and not reader.proof.available:
                unavailable += 1
                return next_position, None, None, True
            if confirm and not reader.confirmed(relation, source, target, fields):
                return next_position, None, None, True
        except ERRORS:
            if monitor.reason:
                raise
            unavailable += 1
            return next_position, None, None, True
        link = dict(source=list(source), relation=relation, target=list(target))
        link.update({name: fields[name] for name in ('origin', 'verification_status') if fields[name] is not None})
        edge_id = digest([snapshot, link])
        ref = dict(kb=alias, kind='impact-edge', id=edge_id, source_revision=snapshot, digest=edge_id)
        return next_position, dict(link, reference=ref, disposition='verified', path_edge=link), key(endpoint), True

    with traversal.TraversalWork(options['database_work'], options['milliseconds']).observe(db) as monitor:
        result, remaining = traversal._bounded_trace(
            partial, neighbors, resolve, filters=(), depth=depth, limit=edge_limit, work=work,
            candidates=False, monitor=monitor, legacy_paths=True, **options)
    if hasattr(db, 'open_index'):
        result['coverage']['database_work']['unit'] = 'PostgreSQL statements: at most 100 for each statement and for each step of its running time'
    require(binding == access() and revision == catalog_revision(db, catalog[alias])[0],
            'catalogue revision or access changed, restart impact')
    accumulated = partial.get('unavailable', 0) + unavailable
    missing_producers = sorted(set(selected) & {'media-source-passage', 'media-source-statement'}) if (
        'media_reference' not in tables) else []
    result.update(frontier=True, direction=direction, snapshot=snapshot, as_of=today, relations=list(selected),
                  root=resolve(anchor), dependents=result.pop('nodes'), total_complete=not remaining and accumulated == 0 and not missing_producers,
                  total=result['coverage']['visited'] - 1, unavailable_candidates=accumulated,
                  outcome='incomplete' if remaining or accumulated or missing_producers else 'complete')
    if missing_producers:
        result['unavailable_relationship_producers'] = missing_producers
    result['page'] = dict(has_more=bool(remaining), coverage='paged' if remaining else
                          'incomplete' if accumulated or missing_producers else 'complete')
    if remaining:
        remaining['unavailable'] = accumulated
        remaining['computed_targets'] = {key: value for key, value in computed.items() if value}
        try:
            handle = traversal._cursor(store, binding, snapshot, query, remaining)
            result['coverage']['cursor'] = traversal._cursor_details(store, handle)
        except (OSError, ValueError):
            result.update(limit_reason='cursor-storage', recovery='Restart the same scoped read when storage is available.')
            result['page']['coverage'] = 'incomplete'
        else:
            result['next'] = dict(tool='impact', arguments=dict(args, operation_version='1', after=handle))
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
                    if source not in visited:
                        unavailable.append(dict(source=source, relation=relation, target=target, reason=str(problem)))
                    continue
                if max_edges is not None and edges >= max_edges:
                    reasons.append(f'edge limit of {max_edges} reached')
                    stop = True
                    break
                edges += 1
                if source in visited:
                    continue
                if max_nodes is not None and len(dependents) >= max_nodes:
                    reasons.append(f'node limit of {max_nodes} reached')
                    stop = True
                    break
                link = dict(source=source, relation=relation, target=target)
                for name in ('origin', 'verification_status'):
                    if fields[name] is not None:
                        link[name] = fields[name]
                visited[source] = visited[target] + [link]
                dependents.append((source, level, fields['start'], fields['end']))
                following.append(source)
        current = following
    page = []
    last = offset + limit if limit else len(dependents)
    for source, level, start, end in dependents[offset:last]:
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
        if today is None:
            entry.update({name: value for name, value in (('valid_from', start), ('valid_until', end)) if value})
        elif end and (str(end)[:10] < today or (source[1] == 'fact' and str(end)[:10] == today)):
            entry['valid_until_passed'] = end
        page.append(entry)
    if unavailable:
        reasons.append('unavailable dependent records')
    more = len(dependents) > last
    if more:
        reasons.append('more dependents remain; request the next offset')
    root_entry = shaped(root, root_record)
    root_marks = reader.incomplete(root)
    if root_marks:
        root_entry['incomplete'] = root_marks
    if reader.failures:
        reasons.append('completeness check failed')
    request = {k:v for k,v in args.items() if k not in ('snapshot', 'offset', 'reply_bytes')}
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
    from rule_search import dated_fields
    return dict(root=root_entry, request=request, scope=scope, as_of=today, **dated_fields(page, today),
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

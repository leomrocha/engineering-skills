"""Search selected local catalogs and follow exact stored links in one request."""
from collections import deque
import sqlite3
import time

from catalog_ranking import candidates as partial_candidates, rank
from external_sources import PROVIDERS, query_edition

ERRORS = (OSError, ValueError, KeyError, sqlite3.Error)
TOOLS = {'statements':'statement','passages':'passage','facts':'fact','discover':'resource','private_records':'private'}
ID = {'statement':'statement_id','passage':'passage_id','fact':'fact_id','resource':'id','private':'record_id'}
# A search_kbs call with no source list gives the source search SEARCH_SECONDS in total. Each local source gets an
# equal part of the time that remains. The link search then gets LINK_SECONDS. A call with a source list has no limit.
SEARCH_SECONDS = 30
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
        if record['origin']=='derived' and db.execute(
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
    tool = {'statement':'statement_source','passage':'passage_source','resource':'get'}[kind]
    args = dict(kb=alias,id=ident)
    if revision is not None:
        args['rev'] = revision
    return dispatch(databases,tool,args)['result']


def search_kbs(databases, catalog, args, dispatch, records, providers=None, observe=None):
    """Search the selected sources, or every catalog source and provider when the request names no source.

    With no source list, a SQLite progress handler stops a query after the time limit. The source state then holds
    a gap with the reason of the time limit, and search_kbs returns the reply with the outcome incomplete.
    A call with a source list runs every query to the end.
    """
    deadline = [None]

    def expired():
        return deadline[0] is not None and time.monotonic() > deadline[0]

    if args.get('sources'):
        return search_within_limit(databases, catalog, args, dispatch, records, providers, observe, deadline, expired)
    connections = list({id(db): db for db in databases.values()}.values())
    for db in connections:
        db.set_progress_handler(expired, 1000)
    try:
        return search_within_limit(databases, catalog, args, dispatch, records, providers, observe, deadline, expired)
    finally:
        for db in connections:
            db.set_progress_handler(None, 0)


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
            deadline[0] = now + max(0, search_end - now) / max(1, len(remaining))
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


def expand(databases,dispatch,records,resource_sources,known,observe):
    queue, links = deque(known), []
    if observe and queue:
        observe('Follow stored links', origins=len(queue))
    expanded = []
    while queue:
        key = queue.popleft()
        record = known[key]
        try:
            if key[1]=='private':
                edges = private_targets(key,record,resource_sources,databases)
            else:
                edges = ((relation,target,None) for relation,target in targets(databases[key[0]],key,record))
            for relation,target,error in edges:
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

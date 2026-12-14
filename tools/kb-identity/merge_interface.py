"""Run ordinary CLI handlers and MCP framing against pending Engineering rows."""
from io import StringIO
import json
import re
import sqlite3

import ontology
from mcp_catalog import CATALOG_TOOLS, capabilities, catalog_dispatch
from resource_mcp import VERSION, serve
import resources


def messages(calls):
    yield dict(jsonrpc='2.0', id=1, method='initialize',
               params=dict(protocolVersion=VERSION,clientInfo=dict(name='Engineering merge verifier',version='1'),
                           capabilities={}))
    yield dict(jsonrpc='2.0', method='notifications/initialized', params={})
    yield dict(jsonrpc='2.0', id=2, method='tools/list', params={})
    for sequence, (name, kwargs) in enumerate(calls,3):
        yield dict(jsonrpc='2.0',id=sequence,method='tools/call',params=dict(name=name,arguments=kwargs))


def decode_replies(raw, expected):
    replies = [json.loads(line) for line in raw.splitlines()]
    if ([r.get('id') for r in replies] != list(range(1, expected+3))
            or replies[0]['result']['protocolVersion'] != VERSION
            or not replies[1]['result'].get('tools')):
        raise ValueError('unexpected MCP transaction verification lifecycle')
    result = []
    for reply in replies[2:]:
        answer = reply.get('result', {})
        if answer.get('isError') is not False:
            raise ValueError('pending MCP call failed: '+str(answer.get('content', reply)))
        value = answer['structuredContent']['result']
        if json.loads(answer['content'][0]['text']) != value:
            raise ValueError('MCP text and structured evidence differ')
        result.append(value)
    return result


def passage_calls(facts, alias):
    return [('passage_source', {'kb':alias,'id':row['passage_id']})
            for row in facts if row['origin']=='asserted' and row['passage_id']]


def checked_citations(answers):
    citations = [answer['result'] for answer in answers]
    if not citations or any(not (r.get('edition_id') and r.get('locator') and r.get('passage_id')) for r in citations):
        raise ValueError('asserted witness has no exact source edition or passage locator')
    return citations


def pending_evidence(db, witnesses):
    """Use the ordinary parsers, handlers and MCP dispatch while SQLite denies writes."""
    fact_ids = witnesses['facts']
    protocols = witnesses['resources']
    if (len(fact_ids) < 2 or not protocols or any(not re.fullmatch(r'[A-Za-z0-9:_-]+', f) for f in fact_ids)):
        raise ValueError('select asserted, derived and resource witnesses')
    if not db.in_transaction:
        raise ValueError('pending verification requires an active transaction')
    layers, tools = capabilities_with_rows(db)
    if not {'ontology','resources'} <= set(layers):
        raise ValueError('pending target does not expose both Engineering layers')
    alias = 'engineering'
    catalog = {alias: dict(kb=alias, layers=layers, tools=tools)}
    calls = [('facts', {'kb':alias,'term':fid}) for fid in fact_ids]
    calls.extend((name, {'kb':alias,'id':rid,'rev':rev}) for rid,rev in protocols for name in ('get','source'))
    counts = db.total_changes
    previous_mode = db.execute('PRAGMA query_only').fetchone()[0]
    previous_rows = db.row_factory
    db.execute('PRAGMA query_only=ON')
    db.row_factory = sqlite3.Row
    try:
        def call_many(requests):
            inbound = StringIO('\n'.join(map(json.dumps,messages(requests)))+'\n')
            outbound = StringIO()
            serve({alias:db}, catalog_dispatch(catalog,resources.query), inbound, outbound, CATALOG_TOOLS)
            return decode_replies(outbound.getvalue(),len(requests))
        answers = call_many(calls)
        facts = [next((row for row in answer['result'] if row['fact_id']==key), None)
                 for key,answer in zip(fact_ids,answers)]
        if (None in facts or {'asserted','derived'} - {row['origin'] for row in facts}
                or any(not row.get('passage_id') for row in facts if row['origin']=='asserted')
                or any(not row.get('inferred_support') for row in facts if row['origin']=='derived')):
            raise ValueError('pending fact provenance is incomplete')
        sql = 'SELECT fact_id,origin,passage_id,run_id FROM kb_fact WHERE fact_id IN (' + ','.join(
            "'"+key+"'" for key in fact_ids) + ') ORDER BY fact_id'
        parser,_ = ontology.command_parser()
        options = parser.parse_args(['--db','engineering.sqlite3','query',sql])
        cli_facts = ontology.query_command(options,db)
        if cli_facts != sorted([row[k] for k in ('fact_id','origin','passage_id','run_id')] for row in facts):
            raise ValueError('ontology CLI and MCP fact results differ')
        resource_hits = []
        for (rid,rev), got, citation in zip(protocols,answers[len(facts)::2],answers[len(facts)+1::2]):
            args = ['--db','engineering.sqlite3','get']
            options = resources.command_parser(args).parse_args(args)
            cli = resources.query_command(options,db,json.dumps(dict(id=rid,rev=rev)))
            if cli != got['result'] or cli['citation'] != citation['result']['citation']:
                raise ValueError('resource CLI and MCP results or source citations differ')
            resource_hits.append(cli)
        if not any(row.get('steps') and row.get('checklist') for row in resource_hits):
            raise ValueError('pending verification requires a resource with ordered steps and a checklist')
        proofs = [ontology.explain_command(parser.parse_args(
            ['--db','engineering.sqlite3','explain',row['fact_id']]),db) for row in facts if row['origin']=='derived']
        citations = checked_citations(call_many(passage_calls(facts,alias)))
        if db.total_changes != counts or not db.in_transaction:
            raise ValueError('read verification changed the pending transaction')
        return {'facts': facts, 'resources': resource_hits, 'direct_citations':citations, 'ordered_proofs':proofs}
    finally:
        db.row_factory = previous_rows
        db.execute(f'PRAGMA query_only={previous_mode}')


def capabilities_with_rows(db):
    previous = db.row_factory
    db.row_factory = sqlite3.Row
    try:
        return capabilities(db)
    finally:
        db.row_factory = previous


def committed_evidence(root, witnesses, *, merged=False):
    """Open fresh ordinary CLI and MCP processes against the committed files."""
    from pathlib import Path
    import subprocess
    import sys

    runtime = Path(__file__).resolve().parents[2]
    executable = [sys.executable,'-B']
    facts = witnesses['facts']
    protocols = witnesses['resources']
    if (len(facts) < 2 or not protocols or any(not re.fullmatch(r'[A-Za-z0-9:_-]+', f) for f in facts)):
        raise ValueError('select asserted, derived and resource witnesses')
    resource_alias = 'engineering-resources'
    config = json.loads((root/'kb/mcp-catalog.json').read_text())
    if resource_alias not in config:
        resource_alias = 'engineering'
    ontology_alias = resource_alias if merged else 'engineering'
    target = root/config[resource_alias]

    def response(path, args, request=''):
        process = subprocess.run([*executable,str(runtime/path),*map(str,args)], cwd=root, input=request,
                                 capture_output=True,text=True,check=True,timeout=30)
        return process.stdout

    calls = [('facts', dict(kb=ontology_alias,term=fid)) for fid in facts]
    calls.extend((name, {'kb':resource_alias,'id':rid,'rev':rev})
                 for rid,rev in protocols for name in ('get','source'))
    # This direct child is the ordinary server pointed at the validated checkout.
    # Remove project launcher variables only for this explicit checkout invocation.
    import os
    env = {k:v for k,v in os.environ.items() if k not in ('ENGINEERING_SKILLS_RUNTIME','ENGINEERING_SKILLS_BINDING')}
    def call_many(requests):
        rpc = '\n'.join(map(json.dumps,messages(requests)))+'\n'
        process = subprocess.run([*executable,str(runtime/'kb/resources.py'),'mcp','--data-root',str(root)],
                                 cwd=root,env=env,input=rpc,capture_output=True,text=True,check=True,timeout=30)
        return decode_replies(process.stdout,len(requests))
    answers = call_many(calls)
    results = [next((row for row in answer['result'] if row['fact_id']==key), None)
               for key,answer in zip(facts,answers)]
    if None in results:
        raise ValueError('ordinary MCP did not return the selected fact')
    loaded = []
    for (rid,rev), got, citation in zip(protocols,answers[len(facts)::2],answers[len(facts)+1::2]):
        cli = json.loads(response('kb/resources.py',['--db',target,'get'],json.dumps(dict(id=rid,rev=rev))))
        if (cli != got['result'] or cli['citation'] != citation['result']['citation']):
            raise ValueError('committed resource CLI and MCP results differ')
        loaded.append(cli)
    sql = 'SELECT fact_id,origin,passage_id,run_id FROM kb_fact WHERE fact_id IN (' + ','.join(
        "'"+key+"'" for key in facts) + ') ORDER BY fact_id'
    command = ['--db',root/config[ontology_alias],'query',sql]
    cli = json.loads(response('kb/ontology.py',command))
    if cli != sorted([row[k] for k in ('fact_id','origin','passage_id','run_id')] for row in results):
        raise ValueError('committed ontology CLI and MCP results differ')
    proofs = [json.loads(response('kb/ontology.py',['--db',root/config[ontology_alias],'explain',row['fact_id']]))
              for row in results if row['origin']=='derived']
    citations = checked_citations(call_many(passage_calls(results,ontology_alias)))
    return dict(facts=results, resources=loaded, direct_citations=citations, ordered_proofs=proofs)

"""MCP tools over newline-delimited JSON-RPC on stdin/stdout."""
from concurrent.futures import Future
import json
import sqlite3
import sys
from threading import Lock

from resource_store import parse_json

VERSION='2025-06-18'
SCHEMAS={
    'discover':('Return the resource rows (ID, revision, kind, goal, scope, title, source statement, edition and locator) '
                'that match a text, an ID, a kind, a subject, a source or an edition. Call it to find candidate methods. '
                'Call select to compare candidates against a goal, a scope and facts; call get to read one resource.',
                'term method kind goal scope publisher edition source subject snapshot history as_of',''),
    'select':('Return each candidate resource for one kind, goal and scope with its evaluation against the supplied '
              'facts. Call it to choose a method for a stated goal. Call discover for candidates with no evaluation; '
              'call evaluate for one known resource ID.',
              'kind goal scope facts term method publisher edition source subject snapshot history as_of','kind goal scope'),
    'get':('Return one encoded resource with its goal, scope, steps, checklist and source pins. Call it with a known '
           'resource ID. Call source for the indexed paraphrase and the locator of its source statement; call evaluate '
           'to test facts against it.',
           'id rev snapshot','id'),
    'evaluate':('Evaluate the typed conditions of one resource against the supplied facts in memory. Return the '
                'outcome, each comparison, the missing facts and the next action. Call it with a known resource ID and '
                'scope. Call select to compare several candidates.',
                'id rev snapshot scope facts as_of','id'),
    'source':('Return the indexed paraphrase, the exact locator and the publication URL of the source statement of one '
              'resource. Call it with a known resource ID. Call get for the steps and the checklist of the resource.',
              'id rev snapshot','id')
}


FIELD_TYPES = {'rev': ('integer', int), 'limit': ('integer', int), 'offset': ('integer', int),
               'page': ('integer', int),
               'page_size': ('integer', int), 'facts': ('object', dict), 'history': ('boolean', bool),
               'sources': ('array', list), 'aliases': ('array', list), 'kinds': ('array', list), 'media_types': ('array', list),
               'annotation_filters': ('object', dict)}
TEXT = ('string', str)


# Description of each argument with one example value. TOOL_ARGUMENTS replaces the text for one tool.
ARGUMENTS = {
    'term': 'Search text. Example: "change impact".',
    'method': 'Text match of term: keyword, phrase or exact. Example: "exact".',
    'kind': 'Resource kind. Example: "protocol".',
    'goal': 'Goal text of a resource, exact match. Example: "Review impact before a baseline requirement change".',
    'scope': 'Scope text of a resource, exact match. Example: "baselined requirement change impact review".',
    'publisher': 'Issuer of the source document. Example: "NASA".',
    'edition': 'Edition ID of the source document. Example: "ed-77c03d3f587b97b31348706e".',
    'source': 'Document ID of the source. Example: "doc-cacb209bedba9bca24a25638".',
    'subject': 'Subject name, subject ID or subject alias. Example: "Software engineering".',
    'snapshot': 'Resource snapshot ID that pins each revision. Example: "building-thermal-01".',
    'history': 'false returns only the last revision of each resource. Example: false.',
    'as_of': 'Date in the form YYYY-MM-DD for the validity check. Example: "2026-12-20".',
    'facts': 'Typed observations by field name; a value or an object with value and unit. '
             'Example: {"available": true, "width": {"value": 25, "unit": "mm"}}.',
    'id': 'Resource ID. Example: "R-SEH-CHANGE-IMPACT".',
    'rev': 'Resource revision. Example: 1.',
    'limit': 'Maximum count of returned rows. Example: 20.',
    'offset': 'Count of rows to skip before the first returned row. Example: 0.',
}
TOOL_ARGUMENTS = {}


def argument_description(tool, key):
    return TOOL_ARGUMENTS.get(tool, {}).get(key, ARGUMENTS.get(key))


def tools_list(schemas=SCHEMAS):
    result=[]
    for name,(description,keys,required) in schemas.items():
        props={k:{'type':FIELD_TYPES.get(k, TEXT)[0]} for k in keys.split()}
        for key in ('sources','aliases','kinds','media_types','relations'):
            if key in props:
                props[key]['items']={'type':'string'}
        if 'detail' in props:
            props['detail']['enum'] = ['full', 'references']
        for key,prop in props.items():
            text=argument_description(name,key)
            if text:
                prop['description']=text
        result.append(dict(name=name,description=description,inputSchema=dict(type='object',properties=props,
                          additionalProperties=False,required=required.split()),
                          annotations=dict(readOnlyHint=True,openWorldHint=False)))
    return result


def validate_arguments(name, args, schemas):
    _, keys, required = schemas[name]
    accepted = 'accepted arguments: ' + (', '.join(keys.split()) or 'none')
    if required.split():
        accepted += '; required arguments: ' + ', '.join(required.split())
    if not isinstance(args, dict):
        raise ValueError('missing or unknown query input for ' + name + ': arguments must be an object; ' + accepted)
    unknown = sorted(args.keys() - keys.split())
    missing = [key for key in required.split() if key not in args]
    if unknown or missing:
        found = (['unknown argument: ' + ', '.join(unknown)] if unknown else []) + (
            ['missing argument: ' + ', '.join(missing)] if missing else [])
        raise ValueError('missing or unknown query input for ' + name + ': ' + '; '.join(found) + '; ' + accepted)
    for key, value in args.items():
        expected = FIELD_TYPES.get(key, TEXT)[1]
        if type(value) is not expected:
            raise ValueError('invalid type for ' + key)
        if key in {'sources','aliases','kinds'} and any(type(item) is not str or not item.strip() for item in value):
            raise ValueError(key+' must contain nonempty strings')
        if key == 'detail' and value not in {'full', 'references'}:
            raise ValueError('unsupported detail; use full or references')


def tool_result(data):
    return dict(content=[dict(type='text',text=json.dumps(data,ensure_ascii=False,allow_nan=False))],
                structuredContent={'result':data},isError=False)


def result_bytes(data):
    """Measure the result exactly as the JSON-RPC writer serializes both representations."""
    return len(json.dumps(tool_result(data), ensure_ascii=False, allow_nan=False).encode("utf-8"))


def tool_error(exc):
    return dict(content=[dict(type='text',text=str(exc))],isError=True)


def serve(db,query,instream=None,outstream=None,schemas=SCHEMAS,*,enabled=None):
    inp=instream or sys.stdin
    out=outstream or sys.stdout
    write_lock=Lock()

    def send(message):
        with write_lock:
            print(json.dumps(message,ensure_ascii=False,allow_nan=False),file=out,flush=True)

    def send_future(future, ident):
        try:
            response = tool_result(future.result())
        except (OSError, ValueError, TypeError, KeyError, OverflowError, sqlite3.Error) as exc:
            response = tool_error(exc)
        send(dict(jsonrpc='2.0',id=ident,result=response))

    initialized=False
    ready=False
    for line in inp:
        request=None
        ident=None
        try:
            request=parse_json(line)
            if not isinstance(request,dict) or request.get('jsonrpc')!='2.0' or not isinstance(request.get('method'),str):
                raise ValueError('invalid JSON-RPC request')
            method=request['method']
            params=request.get('params',{})
            if 'id' not in request:
                if method=='notifications/initialized' and initialized:
                    ready=True
                continue
            ident=request['id']
            if (type(ident) not in (str,int)) or not isinstance(params,dict):
                raise ValueError('invalid id or parameters')
            if method=='initialize':
                if initialized or not isinstance(params.get('protocolVersion'),str):
                    raise ValueError('invalid initialize parameters or duplicate initialize')
                initialized=True
                response=dict(protocolVersion=VERSION,capabilities={'tools':{}},
                              serverInfo=dict(name='engineering-resource-reader',version='1'))
            elif method=='ping':
                response={}
            elif not ready:
                raise ValueError('initialize and notify initialized before using tools')
            elif method=='tools/list':
                response=dict(tools=tools_list(schemas) if enabled is None or enabled() else [])
            elif method=='tools/call':
                name=params.get('name')
                if name not in schemas:raise ValueError('unknown tool')
                try:
                    if enabled is not None and not enabled():
                        raise ValueError('engineering-knowledge MCP is disabled')
                    args=params.get('arguments',{})
                    validate_arguments(name,args,schemas)
                    data=query(db,name,args)
                    if isinstance(data, Future):
                        data.add_done_callback(lambda finished, ident=ident: send_future(finished, ident))
                        continue
                    response=tool_result(data)
                except (OSError,ValueError,TypeError,KeyError,OverflowError,sqlite3.Error) as exc:
                    response=tool_error(exc)
            else:
                raise LookupError('method not found')
            msg=dict(jsonrpc='2.0',id=ident,result=response)
        except (OSError,ValueError,KeyError,TypeError,LookupError) as exc:
            code=-32700 if request is None else (-32601 if type(exc) is LookupError else -32602)
            msg=dict(jsonrpc='2.0',id=ident,error=dict(code=code,message=str(exc)))
        send(msg)

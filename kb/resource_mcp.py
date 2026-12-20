"""MCP tools over newline-delimited JSON-RPC on stdin/stdout."""
from concurrent.futures import Future
import json
import sqlite3
import sys
from threading import Lock

from resource_store import parse_json

VERSION='2025-06-18'
SCHEMAS={
    'discover':('Discover common resources by text, ID, kind, subject, source, or edition.',
                'term method kind goal scope publisher edition source subject snapshot history as_of',''),
    'select':('Compare candidates against the requested goal, scope and typed observations.',
              'kind goal scope facts term method publisher edition source subject snapshot history as_of','kind goal scope'),
    'get':('Read an encoded common resource, steps, checklist and source pins.',
           'id rev snapshot','id'),
    'evaluate':('Evaluate typed conditions for a common resource in memory.',
                'id rev snapshot scope facts as_of','id'),
    'source':('Return the indexed paraphrase, exact locator and original publication URL.',
              'id rev snapshot','id')
}


FIELD_TYPES = {'rev': ('integer', int), 'limit': ('integer', int), 'offset': ('integer', int),
               'page': ('integer', int),
               'page_size': ('integer', int), 'facts': ('object', dict), 'history': ('boolean', bool),
               'sources': ('array', list), 'kinds': ('array', list), 'media_types': ('array', list),
               'annotation_filters': ('object', dict)}
TEXT = ('string', str)


def tools_list(schemas=SCHEMAS):
    result=[]
    for name,(description,keys,required) in schemas.items():
        props={k:{'type':FIELD_TYPES.get(k, TEXT)[0]} for k in keys.split()}
        for key in ('sources','kinds','media_types'):
            if key in props:
                props[key]['items']={'type':'string'}
        result.append(dict(name=name,description=description,inputSchema=dict(type='object',properties=props,
                          additionalProperties=False,required=required.split()),
                          annotations=dict(readOnlyHint=True,openWorldHint=False)))
    return result


def validate_arguments(name, args, schemas):
    _, keys, required = schemas[name]
    if not isinstance(args, dict) or args.keys() - keys.split() or set(required.split()) - args.keys():
        raise ValueError('missing or unknown query input')
    for key, value in args.items():
        expected = FIELD_TYPES.get(key, TEXT)[1]
        if type(value) is not expected:
            raise ValueError('invalid type for ' + key)
        if key in {'sources','kinds'} and any(type(item) is not str or not item.strip() for item in value):
            raise ValueError(key+' must contain nonempty strings')


def tool_result(data):
    return dict(content=[dict(type='text',text=json.dumps(data,ensure_ascii=False,allow_nan=False))],
                structuredContent={'result':data},isError=False)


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

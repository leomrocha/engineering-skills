"""Serve the catalog, browser and in-process tool journal on one loopback port."""
import argparse
import asyncio
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
from hashlib import sha256
import os
from pathlib import Path
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Route
import uvicorn

from mcp_catalog import CATALOG_TOOLS, coordinator
from resource_mcp import tool_error, tool_result, tools_list, validate_arguments
from resources import query

ASSETS = Path(__file__).with_name('ui')
BROWSER_TOOLS = {**CATALOG_TOOLS,
                 'browse': ('Browse a local catalog', 'kb kind offset', 'kb'),
                 'open_record': ('Read a record and its links', 'kb kind id rev', 'kb kind id'),
                 'graph_neighbors': ('Read a bounded incoming and outgoing graph neighborhood',
                                     'kb kind id rev direction limit offset', 'kb kind id'),
                 'random_graph_start': ('Select a random local graph origin by source, node type or subject',
                                        'sources kinds subject', ''),
                 'proof': ('Inspect stored proof', 'kb id', 'kb id')}


class Journal:
    """Keep active calls and the last 50 completions. Never serialize a database."""
    def __init__(self):
        self.lock = Lock()
        self.entries = {}
        self.completed = deque()
        self.replies = OrderedDict()
        self.size = 0

    def begin(self, origin, tool, args, rpc_id, session=None):
        key = uuid4().hex
        with self.lock:
            self.entries[key] = dict(id=key, origin=origin, tool=tool, args=args, rpc_id=rpc_id, session=session,
                                     started=datetime.now(timezone.utc).isoformat(),
                                     events=[], outcome='running', retained=False)
        return key

    def event(self, key, event):
        with self.lock:
            self.entries[key]['events'].append(event)

    def finish(self, key, event, reply, outcome, size):
        with self.lock:
            row = self.entries[key]
            row['events'].append(event)
            row.update(outcome=outcome, retained=True)
            self.completed.append(key)
            self.replies[key] = reply, size
            self.size += size
            while len(self.completed) > 50 or self.size > 32 * 1024 * 1024:
                if self.replies:
                    old, (_, count) = self.replies.popitem(last=False)
                    self.size -= count
                    self.entries[old]['retained'] = False
                if len(self.completed) > 50:
                    del self.entries[self.completed.popleft()]

    def snapshot(self):
        with self.lock:
            return [dict(row, events=list(row['events'])) for row in reversed(self.entries.values())]


class LocalOnly:
    def __init__(self, app, hosts, origins):
        self.app, self.hosts, self.origins = app, hosts, origins

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if (headers.getlist('host') not in [[host] for host in self.hosts]
                or headers.getlist('origin') not in [[], *[[url] for url in self.origins]]):
            return await PlainTextResponse('Invalid host or origin', 403)(scope, receive, send)

        async def protected(message):
            if message['type'] == 'http.response.start':
                message['headers'].extend([
                    (b'cache-control', b'no-store'), (b'x-content-type-options', b'nosniff'),
                    (b'referrer-policy', b'no-referrer'),
                    (b'content-security-policy', b"default-src 'self'; object-src 'none'; "
                     # The page shows a PDF of /media in a frame. No other response stands in a frame.
                     b"frame-ancestors " + (b"'self'" if scope['path'] == '/media' else b"'none'") +
                     b"; base-uri 'none'; form-action 'self'")])
            await send(message)
        await self.app(scope, receive, protected)


def application(port,media_root=None):
    hosts = [f'127.0.0.1:{port}', f'localhost:{port}']
    origins = ['http://' + host for host in hosts]
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=hosts, allowed_origins=origins)
    server = Server('engineering-resource-reader', version='1')
    manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True,
                                           security_settings=security)
    sessions = StreamableHTTPSessionManager(server, json_response=True, security_settings=security,
                                            session_idle_timeout=1800)
    journal = Journal()
    pending = set()
    media_root_path=None
    if media_root is not None:
        media_root_path=Path(media_root)
        if media_root_path.is_symlink() or not media_root_path.is_dir():
            raise ValueError('media root must be a direct existing directory')
        media_root_path=media_root_path.resolve(strict=True)

    @asynccontextmanager
    async def lifespan(app):
        # No cursor crosses a thread boundary, even on list_kbs refresh or shutdown.
        with ThreadPoolExecutor(max_workers=1) as pool:
            loop = asyncio.get_running_loop()
            app.state.run = lambda fn: loop.run_in_executor(pool, fn)
            catalog = coordinator(None, query)
            app.state.dispatch, app.state.proof = await app.state.run(catalog.__enter__)
            try:
                async with manager.run(), sessions.run():
                    yield
            finally:
                await asyncio.gather(*pending, return_exceptions=True)
                await app.state.run(lambda: catalog.__exit__(None, None, None))

    async def execute(origin, name, args, rpc_id, session, cancel_event):
        key = journal.begin(origin, name, args, rpc_id, session)
        start = monotonic()

        def event(label, **fields):
            return dict(label=label, utc=datetime.now(timezone.utc).isoformat(), ms=round((monotonic() - start) * 1000, 2), **fields)

        def observe(label, **fields):
            journal.event(key, event(label, **fields))

        def dispatch():
            schemas = BROWSER_TOOLS if origin == 'Browser' else CATALOG_TOOLS
            if name not in schemas:
                raise ValueError('Unknown tool')
            validate_arguments(name, args, schemas)
            observe('Read stored proof' if name == 'proof' else 'Dispatch query', kb=args.get('kb'))
            if name == 'proof':
                return app.state.proof(args['kb'], args['id'])
            query_args=args
            if cancel_event is not None:
                query_args={**args,'_cancel_event':cancel_event}
            return app.state.dispatch(None, name, query_args, observe)

        observe('Request received')
        try:
            value = await app.state.run(dispatch)
            if isinstance(value, Future):
                value = await asyncio.wrap_future(value)
            reply = await asyncio.to_thread(tool_result, value)
            outcome = value['outcome'] if name in ('search_kbs','open_record','graph_neighbors','random_graph_start') else 'complete'
            final = event('Reply ready', outcome=outcome)
            if name == 'search_kbs':
                final.update(matches=len(value['matches']), links=len(value['links']),
                             gaps=sum(edge['outcome'] != 'resolved' for edge in value['links']))
        except Exception as exc:
            reply, outcome = tool_error(exc), 'error'
            final = event('Query failed', reason=str(exc))
        size = len(reply['content'][0]['text'].encode())
        journal.finish(key, final, reply, outcome, size)
        return dict(id=key, reply=reply)

    async def call(origin, name, args, rpc_id=None, session=None):
        cancel_event=Event() if name=='search_kbs' else None
        task = asyncio.create_task(execute(origin, name, args, rpc_id, session, cancel_event))
        pending.add(task)
        task.add_done_callback(pending.discard)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if cancel_event is not None:
                cancel_event.set()
            raise

    @server.list_tools()
    async def tools():
        return [types.Tool(**tool) for tool in tools_list(CATALOG_TOOLS)]

    @server.call_tool(validate_input=False)
    async def invoke(name, arguments):
        context = server.request_context
        token = context.request.headers.get('mcp-session-id') if context.request else None
        # Never expose a transport token through the browser's inspection API.
        session = sha256(token.encode()).hexdigest()[:16] if token else None
        result = await call('MCP', name, arguments, context.request_id, session)
        return types.CallToolResult(**result['reply'])

    class Transport:
        async def __call__(self, scope, receive, send):
            # Support existing stateless calls as well as SDK-negotiated sessions.
            if Headers(scope=scope).get('mcp-session-id'):
                return await sessions.handle_request(scope, receive, send)
            if scope['method'] == 'POST':
                chunks = bytearray()
                while True:
                    message = await receive()
                    if message['type'] == 'http.disconnect':
                        return
                    chunks.extend(message.get('body', b''))
                    if len(chunks) > manager.max_request_body_size:
                        return await PlainTextResponse('Request too large',413)(scope,receive,send)
                    if not message.get('more_body'):
                        break
                try:
                    payload = json.loads(chunks)
                except (ValueError, UnicodeError):
                    payload = None
                initial = isinstance(payload,dict) and payload.get('method') == 'initialize'
                body = bytes(chunks)

                async def replay_body():
                    nonlocal body
                    if body is None:
                        return await receive()
                    data, body = body, None
                    return dict(type='http.request',body=data,more_body=False)

                transport = sessions if initial else manager
                return await transport.handle_request(scope, replay_body, send)
            return await manager.handle_request(scope, receive, send)

    async def browser(request):
        if request.headers.get('content-type', '').split(';')[0] != 'application/json':
            return PlainTextResponse('Expected application/json', 415)
        try:
            body = await request.json()
            if (not isinstance(body, dict) or not isinstance(body.get('name'), str)
                    or not isinstance(body.get('arguments', {}), dict)):
                raise ValueError
        except (ValueError, UnicodeError):
            return PlainTextResponse('Invalid tool request', 400)
        name=body['name'];args=body.get('arguments',{})
        if name=='search_kbs':
            task=asyncio.create_task(call('Browser',name,args))
            while not task.done():
                done,_=await asyncio.wait((task,),timeout=.05)
                if done:
                    break
                if await request.is_disconnected():
                    task.cancel()
                    return PlainTextResponse('',status_code=499)
            result=await task
        else:
            result=await call('Browser',name,args)
        return await asyncio.to_thread(JSONResponse, result)

    async def activity(request):
        return JSONResponse(journal.snapshot())

    async def retained(request):
        key = request.path_params['key']
        with journal.lock:
            stored = journal.replies.get(key)
        if stored is None:
            return PlainTextResponse('Original reply unavailable', 404)
        return await asyncio.to_thread(JSONResponse, stored[0])

    async def media_asset(request):
        if media_root_path is None:
            return PlainTextResponse('Local media preview is not configured',404)
        from media_reference import safe_relative_path
        from media_access import byte_range,open_scoped_media
        alias=request.query_params.get('kb','');identifier=request.query_params.get('id','')
        try:
            value=await app.state.run(lambda:app.state.dispatch(None,'media_record',{'kb':alias,'id':identifier}))
            record=value['result']
            relative=safe_relative_path(record.get('local_path'),media_root_path)
            if not relative: return PlainTextResponse('This record has no local media reference',404)
            mime=record['mime_type'].split(';',1)[0].strip().lower()
            if not (mime.startswith(('image/','audio/','video/')) or mime=='application/pdf'):
                return PlainTextResponse('This media type cannot render in the local preview',415)
            fd,size=open_scoped_media(media_root_path,relative)
            requested=request.headers.get('range')
            headers={'Accept-Ranges':'bytes','Content-Type':mime,'Content-Disposition':'inline',
                     'X-Content-Type-Options':'nosniff'}
            try:status,start,end,content_range=byte_range(size,requested)
            except ValueError:
                os.close(fd);return PlainTextResponse('Invalid byte range',416,headers={'Content-Range':f'bytes */{size}'})
            if content_range:headers['Content-Range']=content_range
            length=max(0,end-start+1);headers['Content-Length']=str(length)
            os.lseek(fd,start,os.SEEK_SET)
            async def stream():
                try:
                    remaining=length
                    while remaining:
                        chunk=os.read(fd,min(1024*256,remaining))
                        if not chunk: break
                        remaining-=len(chunk);yield chunk
                finally:
                    os.close(fd)
            return StreamingResponse(stream(),status_code=status,headers=headers)
        except (ValueError,KeyError,OSError) as exc:
            return PlainTextResponse('Local media unavailable: '+str(exc),404)

    async def asset(request):
        return FileResponse(ASSETS / (request.url.path[1:] or 'index.html'))

    app = Starlette(lifespan=lifespan, routes=[
        Route('/mcp', Transport()),
        Route('/api/call', browser, methods=['POST']),
        Route('/api/activity', activity),
        Route('/api/replies/{key}', retained),
        Route('/media',media_asset),
        *[Route(path, asset) for path in ('/', '/app.js', '/style.css')],
    ])
    return LocalOnly(app, hosts, origins)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--media-root',type=Path,help='Explicit directory for contained local media references')
    options = parser.parse_args()
    uvicorn.run(application(options.port,options.media_root), host='127.0.0.1', port=options.port,
                proxy_headers=False, access_log=False)

"""MCP adapter for requests already prepared by a trusted local operator."""

import json
import sys
from . import operations
from .policy import resolve
from .state import require


def serve(store):
    tools = []
    for action in ("inspect", "execute", "status", "cancel", "resume"):
        args = {} if action == "inspect" else {"request_id": {"type": "string"}}
        tools.append(
            dict(
                name="eng_sk_" + action,
                description="Engineering job " + action + " in the operator journal.",
                inputSchema=dict(
                    type="object",
                    properties=args,
                    required=list(args),
                    additionalProperties=False,
                ),
                annotations=dict(
                    readOnlyHint=action in ("status", "inspect"), openWorldHint=False
                ),
            )
        )
    initialized = ready = False
    for line in sys.stdin:
        ident = None
        try:
            event = json.loads(line)
            require(
                type(event) is dict and event.get("jsonrpc") == "2.0", "invalid request"
            )
            method = event["method"]
            if "id" not in event:
                if method == "notifications/initialized" and initialized:
                    ready = True
                continue
            ident = event["id"]
            if method == "initialize":
                initialized = True
                result = dict(
                    protocolVersion="2025-06-18",
                    capabilities={"tools": {}},
                    serverInfo={"name": "engineering-actions", "version": "1"},
                )
            elif method == "ping":
                result = {}
            elif not ready:
                raise ValueError("initialize first")
            elif method == "tools/list":
                result = dict(tools=tools)
            elif method == "tools/call":
                name = event["params"]["name"]
                args = event["params"].get("arguments", {})
                require(name in [t["name"] for t in tools], "unknown operation")
                action = name.removeprefix("eng_sk_")
                if action == "inspect":
                    require(args == {}, "unexpected arguments")
                    with store.transaction() as state:
                        value = dict(
                            policy=resolve(store, state), active=state["active"]
                        )
                else:
                    require(set(args) == {"request_id"}, "supply request_id only")
                    key = args["request_id"]
                    if action in ("execute", "resume"):
                        value = operations.run(store, key, resume=action == "resume")
                    else:
                        value = operations.job_action(store, action, key)
                result = dict(
                    content=[dict(type="text", text=json.dumps(value))],
                    structuredContent=value,
                    isError=value.get("status") in {"FAILED", "BLOCKED", "QUARANTINED"},
                )
            else:
                raise ValueError("unknown method")
            response = dict(jsonrpc="2.0", id=ident, result=result)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            response = dict(
                jsonrpc="2.0", id=ident, error=dict(code=-32602, message=str(exc))
            )
        print(json.dumps(response), flush=True)
